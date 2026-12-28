"""End-to-end simulation: many corps members signing up, entering sizes, matching and
swapping through the real HTTP app, checked against an independent oracle.

    # 1. start a throwaway server that keys rate limits on a per-user fake IP
    TRUST_FLY_CLIENT_IP=true uv run uvicorn app.main:app --port 8803
    # 2. run the simulation against it (local only; it reads the local DB for the oracle)
    uv run python -m scripts.simulate --base-url http://127.0.0.1:8803 --users 90

Every user it creates has an email like sim-<run>-<n>@example.com and is deleted at the
end (also when a check fails). It refuses to run against anything but localhost.

The oracle re-implements the matching rules from CLAUDE.md on purpose, instead of
calling app.domain.matching, so a bug there can't hide itself.
"""

import argparse
import random
import re
import sys
import threading
import time
import uuid
from collections import defaultdict
from dataclasses import dataclass, field
from urllib.parse import urlsplit

import httpx
from sqlalchemy import delete, func
from sqlmodel import Session, col, select

from app.db import engine
from app.domain.kit import Item
from app.domain.sizes import SIZE_LABELS
from app.models import Camp, Cohort, Event, Kit, LoginSession, User

PASSWORD = "simulated camp kit"
TOLERANCE = {  # written out independently of app.domain.sizes
    Item.khaki_trousers: 0,
    Item.khaki_jacket: 0,
    Item.crested_vest: 0,
    Item.jungle_boots: 1,
    Item.canvas_shoes: 1,
}
MAX_SHOWN = 10
CONTACT_RE = re.compile(r'href="/me/contact/(\d+)"')
ARTICLE_RE = re.compile(r'<article class="card" aria-labelledby="kit-(\w+)">(.*?)</article>', re.S)
PHONE_DIGITS_RE = re.compile(r"(?<!\d)(?:\+?234|0)[789]\d{9}(?!\d)")


@dataclass
class SimUser:
    n: int
    email: str
    phone: str
    camp_id: int
    cohort_id: int
    ip: str
    sizes: dict[Item, int]
    cookie: str = ""
    user_id: int = 0


@dataclass
class Report:
    checks: int = 0
    failures: list[str] = field(default_factory=list)

    def check(self, ok: bool, message: str) -> None:
        self.checks += 1
        if not ok:
            self.failures.append(message)


# --- HTTP helpers -----------------------------------------------------------


class App:
    def __init__(self, base_url: str) -> None:
        self.base_url = base_url
        self.http = httpx.Client(base_url=base_url, follow_redirects=False, timeout=30)

    def headers(self, user: SimUser, *, post: bool = False) -> dict[str, str]:
        headers = {"fly-client-ip": user.ip}
        if user.cookie:
            headers["cookie"] = f"kitswap_session={user.cookie}"
        if post:
            headers["origin"] = self.base_url
        return headers

    def post(self, user: SimUser, path: str, data: dict[str, str]) -> httpx.Response:
        return self.http.post(path, data=data, headers=self.headers(user, post=True))

    def get(self, user: SimUser, path: str) -> httpx.Response:
        return self.http.get(path, headers=self.headers(user))


def session_cookie(response: httpx.Response) -> str:
    # The cookie is Secure, so httpx won't store it over http; read it ourselves.
    for header in response.headers.get_list("set-cookie"):
        if header.startswith("kitswap_session="):
            return header.split(";", 1)[0].split("=", 1)[1]
    return ""


# --- Oracle -------------------------------------------------------------------


@dataclass(frozen=True)
class KitRow:
    kit_id: int
    user_id: int
    camp_id: int
    cohort_id: int
    item: Item
    actual: int
    received: int | None
    status: str


def load_kits(session: Session, user_ids: list[int]) -> list[KitRow]:
    rows = session.exec(
        select(Kit, User)
        .join(User, col(Kit.user_id) == col(User.id))
        .where(col(User.id).in_(user_ids))
    ).all()
    return [
        KitRow(k.id or 0, u.id or 0, u.camp_id, u.cohort_id, k.item, k.actual_size,
               k.received_size, k.status.value)
        for k, u in rows
    ]  # fmt: skip


def is_match(mine: KitRow, theirs: KitRow) -> bool:
    if mine.user_id == theirs.user_id or mine.item != theirs.item:
        return False
    if (mine.camp_id, mine.cohort_id) != (theirs.camp_id, theirs.cohort_id):
        return False
    if mine.status != "open" or theirs.status != "open":
        return False
    if mine.received is None or theirs.received is None:
        return False
    tolerance = TOLERANCE[mine.item]
    fits_me = abs(theirs.received - mine.actual) <= tolerance
    fits_them = abs(mine.received - theirs.actual) <= tolerance
    return fits_me and fits_them


def distance(mine: KitRow, theirs: KitRow) -> int:
    assert mine.received is not None and theirs.received is not None
    return abs(theirs.received - mine.actual) + abs(mine.received - theirs.actual)


def expected_matches(kits: list[KitRow]) -> dict[int, list[KitRow]]:
    """my kit id -> matching kits, in the order the app must show them."""
    result: dict[int, list[KitRow]] = {}
    for mine in kits:
        found = [theirs for theirs in kits if is_match(mine, theirs)]
        found.sort(key=lambda theirs: (distance(mine, theirs), theirs.kit_id))
        result[mine.kit_id] = found
    return result


# --- Phases -----------------------------------------------------------------------


def make_users(count: int, run: str, camp_ids: list[int], cohort_ids: list[int]) -> list[SimUser]:
    rng = random.Random(run)
    users = []
    for n in range(count):
        items = [item for item in Item if rng.random() < 0.75] or [Item.jungle_boots]
        users.append(SimUser(
            n=n,
            email=f"sim-{run}-{n}@example.com",
            phone=f"0703{rng.randrange(10**7):07d}",
            camp_id=rng.choice(camp_ids),
            cohort_id=rng.choice(cohort_ids),
            ip=f"10.{n // 250}.{n % 250}.{rng.randrange(1, 250)}",
            sizes={item: rng.randrange(2, len(SIZE_LABELS[item]) - 2) for item in items},
        ))  # fmt: skip
    return users


def sign_up(app: App, users: list[SimUser], report: Report) -> None:
    for user in users:
        form = {"phone": user.phone, "email": user.email, "password": PASSWORD,
                "camp_id": str(user.camp_id), "cohort_id": str(user.cohort_id)}  # fmt: skip
        form.update({f"size_{item.value}": str(size) for item, size in user.sizes.items()})
        response = app.post(user, "/join", form)
        user.cookie = session_cookie(response)
        report.check(response.status_code == 303 and bool(user.cookie),
                     f"signup {user.n}: status {response.status_code}")  # fmt: skip


def enter_received_sizes(app: App, users: list[SimUser], run: str, report: Report) -> None:
    rng = random.Random(run + "received")
    for user in users:
        for item, actual in user.sizes.items():
            roll = rng.random()
            if roll < 0.4:
                response = app.post(user, f"/me/kits/{item.value}/fits", {})
            else:
                offset = rng.choice([-3, -2, -1, 1, 2, 3])
                given = min(max(actual + offset, 0), len(SIZE_LABELS[item]) - 1)
                response = app.post(
                    user, f"/me/kits/{item.value}/received", {"received_size": str(given)}
                )
            report.check(
                response.status_code == 303,
                f"received {user.n}/{item.value}: {response.status_code}",
            )


def check_pages(
    app: App, users: list[SimUser], label: str, report: Report
) -> dict[int, list[KitRow]]:
    """Every user's page must show exactly the oracle's matches, in order, and no phones."""
    with Session(engine) as session:
        kits = load_kits(session, [u.user_id for u in users])
    expected = expected_matches(kits)
    kits_by_user: dict[int, dict[str, KitRow]] = defaultdict(dict)
    for kit in kits:
        kits_by_user[kit.user_id][kit.item.value] = kit
    for user in users:
        page = app.get(user, "/me")
        report.check(page.status_code == 200, f"[{label}] /me for {user.n}: {page.status_code}")
        report.check(
            not PHONE_DIGITS_RE.search(page.text), f"[{label}] phone number visible to {user.n}"
        )
        shown = {
            item: [int(i) for i in CONTACT_RE.findall(body)]
            for item, body in ARTICLE_RE.findall(page.text)
        }
        for item_value, mine in kits_by_user[user.user_id].items():
            want = [k.kit_id for k in expected[mine.kit_id]][:MAX_SHOWN]
            got = shown.get(item_value, [])
            report.check(
                got == want, f"[{label}] user {user.n} {item_value}: shown {got}, expected {want}"
            )
    return expected


def check_contacts(
    app: App, users: list[SimUser], expected: dict[int, list[KitRow]], report: Report
) -> None:
    """WhatsApp buttons go to the right number; non-matches are refused."""
    phone_of = {u.user_id: u.phone for u in users}
    by_user = {u.user_id: u for u in users}
    with Session(engine) as session:
        kits = load_kits(session, list(by_user))
    tried = 0
    for mine in kits:
        for theirs in expected.get(mine.kit_id, [])[:2]:
            response = app.get(by_user[mine.user_id], f"/me/contact/{theirs.kit_id}")
            digits = "234" + phone_of[theirs.user_id][1:]
            ok = response.status_code == 303 and response.headers.get("location", "").startswith(
                f"https://wa.me/{digits}?text="
            )
            report.check(ok, f"contact {mine.kit_id}->{theirs.kit_id}: {response.status_code}")
            tried += 1
    strangers = [k for k in kits if k.status != "open"][:20]
    for kit in strangers:
        asker = next(u for u in users if u.user_id != kit.user_id)
        response = app.get(asker, f"/me/contact/{kit.kit_id}")
        redirected_to_whatsapp = "wa.me" in response.headers.get("location", "")
        report.check(response.status_code == 400 and not redirected_to_whatsapp,
                     f"contact to non-match {kit.kit_id} was not refused")  # fmt: skip
    print(f"  WhatsApp redirects checked: {tried} matches, {len(strangers)} non-matches")


def race_for_one_kit(
    app: App, users: list[SimUser], expected: dict[int, list[KitRow]], report: Report
) -> None:
    """Several people mark 'We swapped' with the same person at the same instant."""
    with Session(engine) as session:
        kits = load_kits(session, [u.user_id for u in users])
    suitors: dict[int, list[KitRow]] = defaultdict(list)
    for mine in kits:
        for theirs in expected.get(mine.kit_id, []):
            suitors[theirs.kit_id].append(mine)
    target, contenders = max(suitors.items(), key=lambda pair: len(pair[1]), default=(0, []))
    if len(contenders) < 2:
        print("  race: no kit with 2+ suitors in this run (try more --users)")
        return
    by_user = {u.user_id: u for u in users}
    barrier = threading.Barrier(len(contenders))
    statuses: list[int] = []

    def swap(mine: KitRow) -> None:
        user = by_user[mine.user_id]
        barrier.wait()
        response = app.post(
            user, f"/me/kits/{mine.item.value}/swapped", {"their_kit_id": str(target)}
        )
        statuses.append(response.status_code)

    threads = [threading.Thread(target=swap, args=(c,)) for c in contenders]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join(timeout=60)
    winners = statuses.count(303)
    report.check(
        winners == 1, f"race on kit {target}: {winners} winners from {len(contenders)} ({statuses})"
    )
    with Session(engine) as session:
        swapped_with_target = session.exec(
            select(func.count())
            .select_from(Kit)
            .where(col(Kit.id).in_([c.kit_id for c in contenders]), Kit.status == "swapped")
        ).one()
    report.check(
        swapped_with_target == 1, f"race: {swapped_with_target} contender kits ended up swapped"
    )
    print(f"  race: {len(contenders)} people grabbed kit {target} at once -> {winners} winner")


def swap_some_pairs(app: App, users: list[SimUser], expected: dict[int, list[KitRow]],
                    run: str, report: Report) -> tuple[SimUser, Item] | None:  # fmt: skip
    rng = random.Random(run + "swaps")
    by_user = {u.user_id: u for u in users}
    with Session(engine) as session:
        kits = [k for k in load_kits(session, list(by_user)) if k.status == "open"]
    rng.shuffle(kits)
    done, taken, last = 0, set(), None
    for mine in kits:
        if mine.kit_id in taken or done >= 8:
            continue
        partner = next((t for t in expected.get(mine.kit_id, []) if t.kit_id not in taken), None)
        if partner is None:
            continue
        user = by_user[mine.user_id]
        response = app.post(
            user, f"/me/kits/{mine.item.value}/swapped", {"their_kit_id": str(partner.kit_id)}
        )
        if response.status_code == 303:
            taken.update({mine.kit_id, partner.kit_id})
            done += 1
            last = (by_user[partner.user_id], mine.item)
    report.check(done > 0, "no swaps could be made")
    print(f"  swaps made: {done}")
    return last


def reopen(app: App, who: tuple[SimUser, Item] | None, report: Report) -> None:
    if who is None:
        return
    user, item = who
    response = app.post(user, f"/me/kits/{item.value}/reopen", {})
    report.check(response.status_code == 303, f"reopen by {user.n}: {response.status_code}")
    print(f"  reopened: user {user.n}'s {item.value} (the other side of a swap)")


# --- Setup and cleanup ---------------------------------------------------------------


def reference_ids(session: Session) -> tuple[list[int], list[int]]:
    camps = [c.id for c in session.exec(select(Camp).order_by(col(Camp.id))).all() if c.id][:3]
    cohorts = [
        c.id
        for c in session.exec(
            select(Cohort).where(col(Cohort.name).like("TEST Batch Stream %"))
        ).all()
        if c.id
    ]
    if len(camps) < 3 or not cohorts:
        sys.exit("Run `uv run python -m scripts.seed` first (needs camps and TEST cohorts).")
    return camps, cohorts


def resolve_user_ids(users: list[SimUser]) -> None:
    with Session(engine) as session:
        ids = dict(
            session.exec(
                select(User.email, User.id).where(col(User.email).in_([u.email for u in users]))
            ).all()
        )
    for user in users:
        user.user_id = ids.get(user.email) or 0


def clean_up(run: str) -> int:
    with Session(engine) as session:
        ids = session.exec(select(User.id).where(col(User.email).like(f"sim-{run}-%"))).all()
        session.exec(delete(Event).where(col(Event.user_id).in_(ids)))
        session.exec(delete(LoginSession).where(col(LoginSession.user_id).in_(ids)))
        session.exec(delete(User).where(col(User.id).in_(ids)))
        session.commit()
        return len(ids)


def main() -> None:
    parser = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawTextHelpFormatter
    )
    parser.add_argument("--base-url", default="http://127.0.0.1:8803")
    parser.add_argument("--users", type=int, default=90)
    args = parser.parse_args()
    if urlsplit(args.base_url).hostname not in {"127.0.0.1", "localhost"}:
        sys.exit("Refusing: the simulation only runs against a local server.")

    run = uuid.uuid4().hex[:6]
    app, report = App(args.base_url), Report()
    with Session(engine) as session:
        camp_ids, cohort_ids = reference_ids(session)
    users = make_users(args.users, run, camp_ids, cohort_ids)
    started = time.perf_counter()
    print(
        f"Simulation run {run}: {len(users)} users, "
        f"{len(camp_ids)} camps, {len(cohort_ids)} streams"
    )
    try:
        sign_up(app, users, report)
        resolve_user_ids(users)
        print(f"  signed up: {sum(1 for u in users if u.user_id)} / {len(users)}")
        enter_received_sizes(app, users, run, report)
        expected = check_pages(app, users, "after sizes", report)
        pairs = sum(len(v) for v in expected.values()) // 2
        print(f"  pages checked: {len(users)} (oracle found {pairs} mutual match pairs)")
        check_contacts(app, users, expected, report)
        race_for_one_kit(app, users, expected, report)
        expected = check_pages(app, users, "after race", report)
        last = swap_some_pairs(app, users, expected, run, report)
        check_pages(app, users, "after swaps", report)
        reopen(app, last, report)
        check_pages(app, users, "after reopen", report)
    finally:
        removed = clean_up(run)
        print(f"  cleaned up {removed} simulated users")

    elapsed = time.perf_counter() - started
    print(f"\n{report.checks} checks in {elapsed:.1f}s: {len(report.failures)} failed")
    for failure in report.failures[:25]:
        print("  FAIL", failure)
    sys.exit(1 if report.failures else 0)


if __name__ == "__main__":
    main()
