"""hash user tokens and add recovery

- user.token (plaintext) is replaced by user.token_hash (HMAC-SHA256, keyed with
  SECRET_KEY). A plaintext token cannot be hashed inside SQL without putting the
  key in the migration, so existing rows cannot be converted. Both directions
  therefore refuse to run unless the user table is empty. There is no deployment
  yet, so it is empty everywhere this has to run.
- user.recovery_code_hash: HMAC of the current one-time recovery code (nullable).
- unique (cohort_id, phone): one phone per cohort, enforced by the database.
- event_type gains 'recovered' and 'recovery_failed'. Postgres cannot drop enum
  values, so the downgrade rebuilds the type, and it refuses if any event uses them.

Locks: brief ACCESS EXCLUSIVE on "user" and "event" (empty or tiny tables).
Safe while the app is live only before launch; the code and schema must ship together.

Revision ID: 624055e0dabd
Revises: 3f9c2a1d7b04
Create Date: 2026-12-23 19:15:44.924437

"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

# revision identifiers, used by Alembic.
revision: str = "624055e0dabd"
down_revision: str | Sequence[str] | None = "3f9c2a1d7b04"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

OLD_EVENT_TYPES = ("signup", "received", "match_shown", "wa_click", "swapped")
NEW_EVENT_TYPES = ("recovered", "recovery_failed")


def _refuse_unless_no_users(direction: str) -> None:
    user_count = op.get_bind().execute(sa.text('SELECT count(*) FROM "user"')).scalar_one()
    if user_count:
        raise RuntimeError(
            f"Refusing to {direction}: the user table has {user_count} row(s), and tokens "
            "cannot be converted between plaintext and HMAC inside SQL. Write a data "
            "migration (re-issue tokens) before running this."
        )


def upgrade() -> None:
    _refuse_unless_no_users("upgrade")
    op.drop_constraint(op.f("uq_user_token"), "user", type_="unique")
    op.drop_column("user", "token")
    op.add_column("user", sa.Column("token_hash", sa.String(length=64), nullable=False))
    op.add_column("user", sa.Column("recovery_code_hash", sa.String(length=64), nullable=True))
    op.create_unique_constraint(op.f("uq_user_token_hash"), "user", ["token_hash"])
    op.create_unique_constraint("uq_user_cohort_id_phone", "user", ["cohort_id", "phone"])

    # Not detected by autogenerate. Safe in a transaction on PostgreSQL 12+,
    # as long as the new values are not used in the same transaction.
    for value in NEW_EVENT_TYPES:
        op.execute(sa.text(f"ALTER TYPE event_type ADD VALUE IF NOT EXISTS '{value}'"))


def downgrade() -> None:
    _refuse_unless_no_users("downgrade")
    used = (
        op.get_bind()
        .execute(
            sa.text("SELECT count(*) FROM event WHERE type::text = ANY(:types)"),
            {"types": list(NEW_EVENT_TYPES)},
        )
        .scalar_one()
    )
    if used:
        raise RuntimeError(
            f"Refusing to downgrade: {used} event row(s) use {', '.join(NEW_EVENT_TYPES)}."
        )
    # Rebuild event_type without the new values (Postgres cannot drop enum values).
    old_values = ", ".join(f"'{value}'" for value in OLD_EVENT_TYPES)
    op.execute(sa.text("ALTER TYPE event_type RENAME TO event_type_old"))
    op.execute(sa.text(f"CREATE TYPE event_type AS ENUM ({old_values})"))
    op.execute(
        sa.text("ALTER TABLE event ALTER COLUMN type TYPE event_type USING type::text::event_type")
    )
    op.execute(sa.text("DROP TYPE event_type_old"))

    op.drop_constraint("uq_user_cohort_id_phone", "user", type_="unique")
    op.drop_constraint(op.f("uq_user_token_hash"), "user", type_="unique")
    op.drop_column("user", "recovery_code_hash")
    op.drop_column("user", "token_hash")
    op.add_column("user", sa.Column("token", sa.String(length=64), nullable=False))
    op.create_unique_constraint(op.f("uq_user_token"), "user", ["token"])
