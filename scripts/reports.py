"""Review reported accounts (ids and counts only; no phone numbers or emails).

    uv run python -m scripts.reports                 # list reported accounts
    uv run python -m scripts.reports --unhide 123    # restore an account after review

On Fly:  fly ssh console -C "python -m scripts.reports"
"""

import argparse

from sqlmodel import Session

from app.db import engine
from app.domain.errors import NoLongerAMatch
from app.services.moderation import HIDE_AFTER_REPORTS, list_reported_users, unhide_user


def main() -> None:
    parser = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawTextHelpFormatter
    )
    parser.add_argument("--unhide", type=int, metavar="USER_ID", help="restore this account")
    args = parser.parse_args()
    with Session(engine) as session:
        if args.unhide is not None:
            try:
                cleared = unhide_user(session, args.unhide)
            except NoLongerAMatch:
                parser.error(f"no user with id {args.unhide}")
            print(f"User {args.unhide} restored; {cleared} report(s) cleared.")
            return
        entries = list_reported_users(session)
    if not entries:
        print("No reports.")
        return
    print(f"Accounts are hidden after {HIDE_AFTER_REPORTS} reports from different people.\n")
    print(f"{'user_id':>8}  {'reports':>7}  {'hidden':>6}  {'last report (UTC)':<17}  reasons")
    for entry in entries:
        reasons = ", ".join(f"{name}: {n}" for name, n in sorted(entry.reasons.items()))
        when = entry.last_report_at.strftime("%Y-%m-%d %H:%M")
        hidden = "yes" if entry.hidden else "no"
        print(f"{entry.user_id:>8}  {entry.report_count:>7}  {hidden:>6}  {when:<17}  {reasons}")


if __name__ == "__main__":
    main()
