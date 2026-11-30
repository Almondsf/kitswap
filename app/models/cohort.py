from datetime import date

from sqlmodel import Field, SQLModel


class Cohort(SQLModel, table=True):
    """A national batch/stream (e.g. "2026 Batch C Stream I"), shared by all camps.

    camp_starts/camp_ends are calendar dates, not instants. Phone numbers are purged
    30 days after camp_ends.
    """

    id: int | None = Field(default=None, primary_key=True)
    name: str = Field(unique=True, max_length=80)
    camp_starts: date
    camp_ends: date
