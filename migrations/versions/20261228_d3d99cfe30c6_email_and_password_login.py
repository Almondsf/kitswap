"""email and password login

Replaces the personal-link login and recovery codes with email + password:
- user: drop token_hash and recovery_code_hash; add email (unique) and password_hash
  (Argon2id). Existing users would have no email or password to fill these with,
  so both directions refuse to run unless the user table is empty. There is no
  deployment yet, so it is empty everywhere this has to run.
- new tables login_session and password_reset (token HMACs only, cascade on user).
- event_type: remove recovered / recovery_failed; add login, login_failed,
  password_reset_requested, password_reset. Postgres cannot drop enum values, so
  the type is rebuilt; it refuses if any event uses a value being removed.

Locks: brief ACCESS EXCLUSIVE on "user" and "event" (empty or tiny tables).
Safe while live only before launch; code and schema must ship together.

Revision ID: d3d99cfe30c6
Revises: 624055e0dabd
Create Date: 2026-12-28 14:57:53.163492

"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

# revision identifiers, used by Alembic.
revision: str = "d3d99cfe30c6"
down_revision: str | Sequence[str] | None = "624055e0dabd"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

BASE_EVENT_TYPES = ("signup", "received", "match_shown", "wa_click", "swapped")
RECOVERY_EVENT_TYPES = ("recovered", "recovery_failed")
LOGIN_EVENT_TYPES = ("login", "login_failed", "password_reset_requested", "password_reset")


def _refuse_unless_no_users(direction: str) -> None:
    user_count = op.get_bind().execute(sa.text('SELECT count(*) FROM "user"')).scalar_one()
    if user_count:
        raise RuntimeError(
            f"Refusing to {direction}: the user table has {user_count} row(s) and the "
            "login columns cannot be converted. Write a data migration first."
        )


def _rebuild_event_type(keep: Sequence[str], removing: Sequence[str]) -> None:
    """Recreate event_type with exactly `keep`, refusing if `removing` is in use."""
    used = (
        op.get_bind()
        .execute(
            sa.text("SELECT count(*) FROM event WHERE type::text = ANY(:types)"),
            {"types": list(removing)},
        )
        .scalar_one()
    )
    if used:
        raise RuntimeError(f"Refusing to migrate: {used} event row(s) use {', '.join(removing)}.")
    values = ", ".join(f"'{value}'" for value in keep)  # constants above, not input
    op.execute(sa.text("ALTER TYPE event_type RENAME TO event_type_old"))
    op.execute(sa.text(f"CREATE TYPE event_type AS ENUM ({values})"))
    op.execute(
        sa.text("ALTER TABLE event ALTER COLUMN type TYPE event_type USING type::text::event_type")
    )
    op.execute(sa.text("DROP TYPE event_type_old"))


def upgrade() -> None:
    _refuse_unless_no_users("upgrade")

    op.drop_constraint(op.f("uq_user_token_hash"), "user", type_="unique")
    op.drop_column("user", "recovery_code_hash")
    op.drop_column("user", "token_hash")
    op.add_column("user", sa.Column("email", sa.String(length=254), nullable=False))
    op.add_column("user", sa.Column("password_hash", sa.String(length=255), nullable=False))
    op.create_unique_constraint(op.f("uq_user_email"), "user", ["email"])

    op.create_table(
        "login_session",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("user_id", sa.Integer(), nullable=False),
        sa.Column("token_hash", sa.String(length=64), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(
            ["user_id"], ["user.id"], name=op.f("fk_login_session_user_id_user"), ondelete="CASCADE"
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_login_session")),
        sa.UniqueConstraint("token_hash", name=op.f("uq_login_session_token_hash")),
    )
    op.create_index(op.f("ix_login_session_user_id"), "login_session", ["user_id"])

    op.create_table(
        "password_reset",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("user_id", sa.Integer(), nullable=False),
        sa.Column("token_hash", sa.String(length=64), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("used_at", sa.DateTime(timezone=True), nullable=True),
        sa.ForeignKeyConstraint(
            ["user_id"],
            ["user.id"],
            name=op.f("fk_password_reset_user_id_user"),
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_password_reset")),
        sa.UniqueConstraint("token_hash", name=op.f("uq_password_reset_token_hash")),
    )
    op.create_index(op.f("ix_password_reset_user_id"), "password_reset", ["user_id"])

    _rebuild_event_type(BASE_EVENT_TYPES + LOGIN_EVENT_TYPES, removing=RECOVERY_EVENT_TYPES)


def downgrade() -> None:
    _refuse_unless_no_users("downgrade")
    _rebuild_event_type(BASE_EVENT_TYPES + RECOVERY_EVENT_TYPES, removing=LOGIN_EVENT_TYPES)

    op.drop_index(op.f("ix_password_reset_user_id"), table_name="password_reset")
    op.drop_table("password_reset")
    op.drop_index(op.f("ix_login_session_user_id"), table_name="login_session")
    op.drop_table("login_session")

    op.drop_constraint(op.f("uq_user_email"), "user", type_="unique")
    op.drop_column("user", "password_hash")
    op.drop_column("user", "email")
    op.add_column("user", sa.Column("token_hash", sa.String(length=64), nullable=False))
    op.add_column("user", sa.Column("recovery_code_hash", sa.String(length=64), nullable=True))
    op.create_unique_constraint(op.f("uq_user_token_hash"), "user", ["token_hash"])
