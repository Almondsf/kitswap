"""Shared column helpers and the metadata naming convention.

The naming convention gives every constraint and index a deterministic name, so later
migrations can drop or alter them by name. It must be set before any table is defined;
app/models/__init__.py imports this module first, and Python always runs the package
__init__ before any submodule.
"""

from datetime import UTC, datetime

from sqlmodel import SQLModel

SQLModel.metadata.naming_convention = {
    "ix": "ix_%(table_name)s_%(column_0_N_name)s",
    "uq": "uq_%(table_name)s_%(column_0_N_name)s",
    "ck": "ck_%(table_name)s_%(constraint_name)s",
    "fk": "fk_%(table_name)s_%(column_0_name)s_%(referred_table_name)s",
    "pk": "pk_%(table_name)s",
}


def utc_now() -> datetime:
    return datetime.now(UTC)
