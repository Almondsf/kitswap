"""record swap partner

- kit.swapped_with_user_id: nullable FK to user (ON DELETE SET NULL). Additive and
  nullable, so existing rows are untouched and no backfill is needed.
- event_type gains 'swap_reopened' (not detected by autogenerate). The downgrade
  rebuilds the type, refusing if any event uses the value.

Locks: brief ACCESS EXCLUSIVE on kit (adding a nullable column with no default is
metadata-only in Postgres) and on event for the downgrade's type rebuild. Safe to
run while the app is live.

Revision ID: edd6483e9264
Revises: d3d99cfe30c6
Create Date: 2026-12-28

"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

# revision identifiers, used by Alembic.
revision: str = "edd6483e9264"
down_revision: str | Sequence[str] | None = "d3d99cfe30c6"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

PREVIOUS_EVENT_TYPES = (
    "signup",
    "received",
    "match_shown",
    "wa_click",
    "swapped",
    "login",
    "login_failed",
    "password_reset_requested",
    "password_reset",
)
NEW_EVENT_TYPE = "swap_reopened"


def upgrade() -> None:
    op.add_column("kit", sa.Column("swapped_with_user_id", sa.Integer(), nullable=True))
    op.create_foreign_key(
        op.f("fk_kit_swapped_with_user_id_user"),
        "kit",
        "user",
        ["swapped_with_user_id"],
        ["id"],
        ondelete="SET NULL",
    )
    # Safe in a transaction on PostgreSQL 12+ (the value is not used here).
    op.execute(sa.text(f"ALTER TYPE event_type ADD VALUE IF NOT EXISTS '{NEW_EVENT_TYPE}'"))


def downgrade() -> None:
    used = (
        op.get_bind()
        .execute(sa.text("SELECT count(*) FROM event WHERE type::text = :t"), {"t": NEW_EVENT_TYPE})
        .scalar_one()
    )
    if used:
        raise RuntimeError(f"Refusing to downgrade: {used} event row(s) use {NEW_EVENT_TYPE}.")
    values = ", ".join(f"'{value}'" for value in PREVIOUS_EVENT_TYPES)  # constants, not input
    op.execute(sa.text("ALTER TYPE event_type RENAME TO event_type_old"))
    op.execute(sa.text(f"CREATE TYPE event_type AS ENUM ({values})"))
    op.execute(
        sa.text("ALTER TABLE event ALTER COLUMN type TYPE event_type USING type::text::event_type")
    )
    op.execute(sa.text("DROP TYPE event_type_old"))

    op.drop_constraint(op.f("fk_kit_swapped_with_user_id_user"), "kit", type_="foreignkey")
    op.drop_column("kit", "swapped_with_user_id")
