"""Delete phone numbers 30 days after each batch/stream's camp ends. Run daily.

    uv run python -m scripts.purge_phones            # clear them
    uv run python -m scripts.purge_phones --dry-run  # only count them

Safe to run any number of times; prints a count only, never numbers.
"""

import argparse
from datetime import UTC, datetime

from sqlmodel import Session

from app.db import engine
from app.services.retention import purge_expired_phones


def main() -> None:
    parser = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawTextHelpFormatter
    )
    parser.add_argument("--dry-run", action="store_true", help="count only, change nothing")
    args = parser.parse_args()
    today = datetime.now(UTC).date()
    with Session(engine) as session:
        count = purge_expired_phones(session, today, dry_run=args.dry_run)
    verb = "Would clear" if args.dry_run else "Cleared"
    print(f"{verb} {count} phone number(s) from cohorts whose camp ended over 30 days ago.")


if __name__ == "__main__":
    main()
