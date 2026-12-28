"""NYSC cohort naming. Pure: no I/O.

NYSC runs Batches A, B and C each year, each in two streams that go to camp on
different dates. A cohort is one batch + stream, e.g. "2026 Batch A Stream 1".
Matching never crosses cohorts, so Stream 1 and Stream 2 never match each other.
"""

from datetime import date

BATCHES = ("A", "B", "C")
STREAMS = (1, 2)
FIRST_YEAR = 2020


class InvalidCohort(ValueError):
    """Admin input error (scripts only); never shown to corps members."""


def cohort_name(year: int, batch: str, stream: int) -> str:
    letter = batch.strip().upper()
    if letter not in BATCHES:
        raise InvalidCohort(f"batch must be one of {', '.join(BATCHES)}")
    if stream not in STREAMS:
        raise InvalidCohort("stream must be 1 or 2")
    if year < FIRST_YEAR:
        raise InvalidCohort(f"year must be {FIRST_YEAR} or later")
    return f"{year} Batch {letter} Stream {stream}"


def validate_camp_dates(camp_starts: date, camp_ends: date) -> None:
    if camp_ends <= camp_starts:
        raise InvalidCohort("camp must end after it starts")
