"""reports and hidden accounts

- report: one row per (reporter, reported) pair, with a reason (report_reason enum).
  Cascades with either user.
- user.hidden_at: set when an account collects enough reports; hidden accounts are
  left out of matching and can't open WhatsApp chats. Nullable, no backfill.
- event_type gains 'reported' (not detected by autogenerate). The downgrade rebuilds
  the type, refusing if any event uses the value.

Additive only: new table, a nullable column without a default (metadata-only), an
enum value. Brief locks; safe to run while the app is live.

Revision ID: 3c9e020089f3
Revises: edd6483e9264
Create Date: 2026-12-28 18:43:48.843045

"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

# revision identifiers, used by Alembic.
revision: str = "3c9e020089f3"
down_revision: str | Sequence[str] | None = "edd6483e9264"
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
    "swap_reopened",
)
NEW_EVENT_TYPE = "reported"


def upgrade() -> None:
    op.create_table(
        "report",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("reporter_user_id", sa.Integer(), nullable=False),
        sa.Column("reported_user_id", sa.Integer(), nullable=False),
        sa.Column(
            "reason",
            sa.Enum("wrong_number", "abusive", "fake", name="report_reason"),
            nullable=False,
        ),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(
            ["reported_user_id"],
            ["user.id"],
            name=op.f("fk_report_reported_user_id_user"),
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["reporter_user_id"],
            ["user.id"],
            name=op.f("fk_report_reporter_user_id_user"),
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_report")),
        sa.UniqueConstraint(
            "reporter_user_id",
            "reported_user_id",
            name="uq_report_reporter_user_id_reported_user_id",
        ),
    )
    op.create_index(op.f("ix_report_reported_user_id"), "report", ["reported_user_id"])
    op.create_index(op.f("ix_report_reporter_user_id"), "report", ["reporter_user_id"])
    op.add_column("user", sa.Column("hidden_at", sa.DateTime(timezone=True), nullable=True))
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

    op.drop_column("user", "hidden_at")
    op.drop_index(op.f("ix_report_reporter_user_id"), table_name="report")
    op.drop_index(op.f("ix_report_reported_user_id"), table_name="report")
    op.drop_table("report")
    op.execute(sa.text("DROP TYPE report_reason"))
