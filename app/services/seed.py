"""Reference data: the 37 orientation camps, dev test cohorts, and real cohorts."""

from dataclasses import dataclass
from datetime import date, timedelta

from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlmodel import Session, col, select

from app.domain.cohorts import cohort_name, validate_camp_dates
from app.models import Camp, Cohort

# 36 states + FCT, one orientation camp each.
# TODO(confirm camp names): `name` is the state name for every camp until the owner
# confirms each camp's actual name/location (several camps have moved over the years).
# Re-running the seed updates names in place, keyed on state.
STATES: tuple[str, ...] = (
    "Abia", "Adamawa", "Akwa Ibom", "Anambra", "Bauchi", "Bayelsa", "Benue", "Borno",
    "Cross River", "Delta", "Ebonyi", "Edo", "Ekiti", "Enugu", "FCT", "Gombe", "Imo",
    "Jigawa", "Kaduna", "Kano", "Katsina", "Kebbi", "Kogi", "Kwara", "Lagos", "Nasarawa",
    "Niger", "Ogun", "Ondo", "Osun", "Oyo", "Plateau", "Rivers", "Sokoto", "Taraba",
    "Yobe", "Zamfara",
)  # fmt: skip

# Dev/test only: clearly not a real NYSC batch. Real ones are added with
# `python -m scripts.add_cohort YEAR BATCH STREAM START END`.
TEST_COHORT_NAMES = ("TEST Batch Stream 1", "TEST Batch Stream 2")
TEST_COHORT_NAME = TEST_COHORT_NAMES[0]
TEST_COHORT_LENGTH = timedelta(days=21)


@dataclass(frozen=True)
class SeedResult:
    camp_count: int
    test_cohort_id: int


def _upsert_camps(session: Session) -> None:
    rows = [{"state": state, "name": state} for state in STATES]
    statement = pg_insert(Camp).values(rows)
    statement = statement.on_conflict_do_update(
        index_elements=["state"], set_={"name": statement.excluded.name}
    )
    session.exec(statement)


def upsert_cohort(session: Session, name: str, camp_starts: date, camp_ends: date) -> int:
    """Create the cohort, or update its dates if it exists. Caller commits."""
    statement = pg_insert(Cohort).values(name=name, camp_starts=camp_starts, camp_ends=camp_ends)
    statement = statement.on_conflict_do_update(
        index_elements=["name"],
        set_={
            "camp_starts": statement.excluded.camp_starts,
            "camp_ends": statement.excluded.camp_ends,
        },
    ).returning(col(Cohort.id))
    return session.exec(statement).scalar_one()


def add_cohort(
    session: Session, year: int, batch: str, stream: int, camp_starts: date, camp_ends: date
) -> tuple[int, str]:
    """Add (or re-date) a real NYSC cohort such as "2027 Batch A Stream 1"."""
    name = cohort_name(year, batch, stream)
    validate_camp_dates(camp_starts, camp_ends)
    cohort_id = upsert_cohort(session, name, camp_starts, camp_ends)
    session.commit()
    return cohort_id, name


def seed_reference_data(session: Session, today: date) -> SeedResult:
    _upsert_camps(session)
    # Refreshed on every run so the test cohorts are always open for sign-up.
    for name in TEST_COHORT_NAMES:
        upsert_cohort(session, name, today, today + TEST_COHORT_LENGTH)
    session.commit()
    camp_count = len(session.exec(select(Camp.id)).all())
    cohort = session.exec(select(Cohort).where(Cohort.name == TEST_COHORT_NAME)).one()
    if cohort.id is None:
        raise RuntimeError("test cohort has no id after commit")
    return SeedResult(camp_count=camp_count, test_cohort_id=cohort.id)
