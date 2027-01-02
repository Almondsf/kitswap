"""one-off payments

- payment: one row per Paystack checkout attempt (reference unique, amount in kobo,
  status pending/paid/failed). Cascades with the user.
- user.paid_at: set when a payment succeeds; unlocks matching while payments are on.
- site_settings: single admin-editable row (payments_enabled, match_price_naira), seeded
  with payments off at ₦300.
- event_type gains 'paid' (not detected by autogenerate). The downgrade rebuilds the
  type, refusing if any event uses the value, and drops payment_status.

Additive only (new table, nullable column, enum value): brief locks, safe while live.

Revision ID: 786fa612d147
Revises: 3c9e020089f3
Create Date: 2026-12-29

"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

# revision identifiers, used by Alembic.
revision: str = "786fa612d147"
down_revision: str | Sequence[str] | None = "3c9e020089f3"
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
    "reported",
)
NEW_EVENT_TYPE = "paid"


def upgrade() -> None:
    op.create_table(
        "payment",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("user_id", sa.Integer(), nullable=False),
        sa.Column("reference", sa.String(length=64), nullable=False),
        sa.Column("amount_kobo", sa.Integer(), nullable=False),
        sa.Column("currency", sa.String(length=3), nullable=False),
        sa.Column(
            "status",
            sa.Enum("pending", "paid", "failed", name="payment_status"),
            server_default="pending",
            nullable=False,
        ),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("paid_at", sa.DateTime(timezone=True), nullable=True),
        sa.ForeignKeyConstraint(
            ["user_id"], ["user.id"], name=op.f("fk_payment_user_id_user"), ondelete="CASCADE"
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_payment")),
        sa.UniqueConstraint("reference", name=op.f("uq_payment_reference")),
    )
    op.create_index(op.f("ix_payment_user_id"), "payment", ["user_id"])
    op.add_column("user", sa.Column("paid_at", sa.DateTime(timezone=True), nullable=True))
    op.create_table(
        "site_settings",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("payments_enabled", sa.Boolean(), server_default="false", nullable=False),
        sa.Column("match_price_naira", sa.Integer(), server_default="300", nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.CheckConstraint("id = 1", name=op.f("ck_site_settings_single_row")),
        sa.CheckConstraint("match_price_naira > 0", name=op.f("ck_site_settings_price_positive")),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_site_settings")),
    )
    op.execute(sa.text("INSERT INTO site_settings (id, updated_at) VALUES (1, now())"))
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

    op.drop_table("site_settings")
    op.drop_column("user", "paid_at")
    op.drop_index(op.f("ix_payment_user_id"), table_name="payment")
    op.drop_table("payment")
    op.execute(sa.text("DROP TYPE payment_status"))
