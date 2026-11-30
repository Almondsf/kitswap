"""create initial schema

Hand-written (no database was available to autogenerate against).
tests/integration/test_migrations.py compares the migrated schema with the SQLModel
metadata on every test run, so drift between this file and app/models fails the suite.

Revision ID: 3f9c2a1d7b04
Revises:
Create Date: 2026-11-26 00:00:00.000000

"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

# revision identifiers, used by Alembic.
revision: str = "3f9c2a1d7b04"
down_revision: str | Sequence[str] | None = None
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

KIT_ITEMS = ("khaki_trousers", "khaki_jacket", "crested_vest", "jungle_boots", "canvas_shoes")
KIT_STATUSES = ("pending", "fits", "open", "swapped")
EVENT_TYPES = ("signup", "received", "match_shown", "wa_click", "swapped")


def upgrade() -> None:
    op.create_table(
        "camp",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("state", sa.String(length=40), nullable=False),
        sa.Column("name", sa.String(length=120), nullable=False),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_camp")),
        sa.UniqueConstraint("state", name=op.f("uq_camp_state")),
    )
    op.create_table(
        "cohort",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("name", sa.String(length=80), nullable=False),
        sa.Column("camp_starts", sa.Date(), nullable=False),
        sa.Column("camp_ends", sa.Date(), nullable=False),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_cohort")),
        sa.UniqueConstraint("name", name=op.f("uq_cohort_name")),
    )
    op.create_table(
        "user",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("token", sa.String(length=64), nullable=False),
        sa.Column("phone", sa.String(length=20), nullable=True),
        sa.Column("camp_id", sa.Integer(), nullable=False),
        sa.Column("cohort_id", sa.Integer(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(["camp_id"], ["camp.id"], name=op.f("fk_user_camp_id_camp")),
        sa.ForeignKeyConstraint(
            ["cohort_id"], ["cohort.id"], name=op.f("fk_user_cohort_id_cohort")
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_user")),
        sa.UniqueConstraint("token", name=op.f("uq_user_token")),
    )
    op.create_index("ix_user_camp_id_cohort_id", "user", ["camp_id", "cohort_id"])

    op.create_table(
        "kit",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("user_id", sa.Integer(), nullable=False),
        sa.Column("item", sa.Enum(*KIT_ITEMS, name="kit_item"), nullable=False),
        sa.Column("actual_size", sa.Integer(), nullable=False),
        sa.Column("received_size", sa.Integer(), nullable=True),
        sa.Column(
            "status",
            sa.Enum(*KIT_STATUSES, name="kit_status"),
            server_default="pending",
            nullable=False,
        ),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.CheckConstraint("actual_size >= 0", name=op.f("ck_kit_actual_size_non_negative")),
        sa.CheckConstraint("received_size >= 0", name=op.f("ck_kit_received_size_non_negative")),
        sa.ForeignKeyConstraint(
            ["user_id"], ["user.id"], name=op.f("fk_kit_user_id_user"), ondelete="CASCADE"
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_kit")),
        sa.UniqueConstraint("user_id", "item", name="uq_kit_user_id_item"),
    )
    op.create_index("ix_kit_item_status", "kit", ["item", "status"])

    op.create_table(
        "event",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("user_id", sa.Integer(), nullable=True),
        sa.Column("type", sa.Enum(*EVENT_TYPES, name="event_type"), nullable=False),
        sa.Column(
            "payload",
            postgresql.JSONB(astext_type=sa.Text()),
            server_default=sa.text("'{}'::jsonb"),
            nullable=False,
        ),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(
            ["user_id"], ["user.id"], name=op.f("fk_event_user_id_user"), ondelete="SET NULL"
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_event")),
    )
    op.create_index("ix_event_type_created_at", "event", ["type", "created_at"])
    op.create_index(op.f("ix_event_user_id"), "event", ["user_id"])


def downgrade() -> None:
    op.drop_index(op.f("ix_event_user_id"), table_name="event")
    op.drop_index("ix_event_type_created_at", table_name="event")
    op.drop_table("event")
    op.drop_index("ix_kit_item_status", table_name="kit")
    op.drop_table("kit")
    op.drop_index("ix_user_camp_id_cohort_id", table_name="user")
    op.drop_table("user")
    op.drop_table("cohort")
    op.drop_table("camp")
    # drop_table does not drop the Postgres enum types create_table made.
    op.execute("DROP TYPE event_type")
    op.execute("DROP TYPE kit_status")
    op.execute("DROP TYPE kit_item")
