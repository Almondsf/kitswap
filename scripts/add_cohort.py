"""Add a real NYSC batch/stream, or correct its camp dates (safe to re-run).

    uv run python -m scripts.add_cohort 2027 A 1 2027-01-14 2027-02-03

Arguments: YEAR BATCH(A|B|C) STREAM(1|2) CAMP_STARTS CAMP_ENDS (dates as YYYY-MM-DD).
"""

import argparse
from datetime import date

from sqlmodel import Session

from app.db import engine
from app.domain.cohorts import InvalidCohort
from app.services.seed import add_cohort


def main() -> None:
    parser = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawTextHelpFormatter
    )
    parser.add_argument("year", type=int)
    parser.add_argument("batch", help="A, B or C")
    parser.add_argument("stream", type=int, help="1 or 2")
    parser.add_argument("camp_starts", type=date.fromisoformat, help="YYYY-MM-DD")
    parser.add_argument("camp_ends", type=date.fromisoformat, help="YYYY-MM-DD")
    args = parser.parse_args()
    try:
        with Session(engine) as session:
            cohort_id, name = add_cohort(
                session, args.year, args.batch, args.stream, args.camp_starts, args.camp_ends
            )
    except InvalidCohort as error:
        parser.error(str(error))
    print(f"Saved {name} (id {cohort_id}): camp {args.camp_starts} to {args.camp_ends}.")


if __name__ == "__main__":
    main()
