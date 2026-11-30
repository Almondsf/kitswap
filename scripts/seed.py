"""Seed camps and a test cohort. Safe to run repeatedly: uv run python -m scripts.seed"""

from datetime import UTC, datetime

from sqlmodel import Session

from app.db import engine
from app.services.seed import seed_reference_data


def main() -> None:
    with Session(engine) as session:
        result = seed_reference_data(session, today=datetime.now(UTC).date())
    print(f"Seeded {result.camp_count} camps; test cohort id {result.test_cohort_id}.")


if __name__ == "__main__":
    main()
