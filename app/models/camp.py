from sqlmodel import Field, SQLModel


class Camp(SQLModel, table=True):
    """One NYSC orientation camp per state (36 states + FCT)."""

    id: int | None = Field(default=None, primary_key=True)
    state: str = Field(unique=True, max_length=40)
    name: str = Field(max_length=120)
