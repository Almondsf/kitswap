from datetime import date

import pytest

from app.domain.cohorts import InvalidCohort, cohort_name, validate_camp_dates


@pytest.mark.parametrize(
    ("year", "batch", "stream", "expected"),
    [
        (2026, "A", 1, "2026 Batch A Stream 1"),
        (2026, "c", 2, "2026 Batch C Stream 2"),
        (2027, " b ", 1, "2027 Batch B Stream 1"),
    ],
)
def test_cohort_name_follows_the_nysc_pattern(
    year: int, batch: str, stream: int, expected: str
) -> None:
    assert cohort_name(year, batch, stream) == expected


@pytest.mark.parametrize(
    ("year", "batch", "stream"),
    [
        (2026, "D", 1),
        (2026, "AB", 1),
        (2026, "", 1),
        (2026, "A", 0),
        (2026, "A", 3),
        (1999, "A", 1),
    ],
)
def test_invalid_parts_are_rejected(year: int, batch: str, stream: int) -> None:
    with pytest.raises(InvalidCohort):
        cohort_name(year, batch, stream)


def test_camp_must_end_after_it_starts() -> None:
    validate_camp_dates(date(2027, 1, 14), date(2027, 2, 3))
    with pytest.raises(InvalidCohort):
        validate_camp_dates(date(2027, 2, 3), date(2027, 1, 14))
