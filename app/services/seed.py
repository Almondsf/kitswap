"""Idempotent reference data: the 37 orientation camps and a test cohort."""

from dataclasses import dataclass
from datetime import date, timedelta

from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlmodel import Session, select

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

TEST_COHORT_NAME = "TEST Cohort"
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


def _upsert_test_cohort(session: Session, today: date) -> None:
    statement = pg_insert(Cohort).values(
        name=TEST_COHORT_NAME, camp_starts=today, camp_ends=today + TEST_COHORT_LENGTH
    )
    # Refresh the dates on every run so the test cohort is always active.
    statement = statement.on_conflict_do_update(
        index_elements=["name"],
        set_={
            "camp_starts": statement.excluded.camp_starts,
            "camp_ends": statement.excluded.camp_ends,
        },
    )
    session.exec(statement)


def seed_reference_data(session: Session, today: date) -> SeedResult:
    _upsert_camps(session)
    _upsert_test_cohort(session, today)
    session.commit()
    camp_count = len(session.exec(select(Camp.id)).all())
    cohort = session.exec(select(Cohort).where(Cohort.name == TEST_COHORT_NAME)).one()
    if cohort.id is None:
        raise RuntimeError("test cohort has no id after commit")
    return SeedResult(camp_count=camp_count, test_cohort_id=cohort.id)
