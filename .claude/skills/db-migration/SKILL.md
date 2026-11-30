---
name: db-migration
description: Change the database schema safely with SQLModel and Alembic. Use for any new table, column, index, constraint, or type change.
---

# Database migration

## 1. Edit the model
- Change the SQLModel class in `app/models/`.
- New non-nullable column on an existing table: give it a `server_default`, or add it nullable, backfill, then make it non-nullable in a second migration.
- Add indexes for every column used in a `WHERE` on hot paths. Matching uses `kit(item, status)` and `user(camp_id, cohort_id)`.

## 2. Generate
```bash
uv run alembic revision --autogenerate -m "<imperative description>"
```

## 3. Review the generated file (autogenerate is often wrong)
Check every line:
- Enum changes: Alembic does not detect Postgres enum value additions. Write `op.execute("ALTER TYPE ... ADD VALUE ...")` manually.
- Renames show up as drop + add. Replace with `op.alter_column(..., new_column_name=...)` so data is kept.
- `sqlmodel.sql.sqltypes.AutoString` must be imported, or replaced with `sa.String()`.
- `downgrade()` must actually reverse `upgrade()`.
- No data-destroying operation (drop column/table) without explicit approval.

## 4. Test both directions
```bash
uv run alembic upgrade head
uv run alembic downgrade -1
uv run alembic upgrade head
```
Then run `uv run pytest`.

## 5. Report
State what the migration does, whether it locks or rewrites a large table, and whether it is safe to run while the app is live.
