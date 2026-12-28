# KitSwap

Web app that matches NYSC corps members in the same orientation camp and cohort who received wrong-size kit items, so they can swap. Users pre-sign up with their real sizes after the call-up letter (about 3 days before camp), enter received sizes in camp, and see matches with a WhatsApp contact button.

<!-- Rename "KitSwap" throughout once the product name is final. -->

## Stack
- Python 3.12, FastAPI, SQLModel (sync sessions), PostgreSQL 16, Alembic
- Server-rendered Jinja2 templates + HTMX. **No SPA, no React, no build step.**
- uv for dependencies, ruff for lint/format, pyright for types, pytest for tests
- Sync DB access is deliberate: load is small and spiky, and sync SQLModel is simpler and less error-prone than async. Don't convert to async without asking.

## Commands
- Install: `uv sync`
- Run dev server: `uv run fastapi dev app/main.py`
- Lint + format: `uv run ruff check --fix . && uv run ruff format .`
- Types: `uv run pyright`
- Tests: `uv run pytest` (needs `TEST_DATABASE_URL` pointing at a separate local Postgres DB)
- New migration: `uv run alembic revision --autogenerate -m "<message>"`; apply: `uv run alembic upgrade head`
- Seed camps and a cohort: `uv run python -m scripts.seed`

A change is done only when ruff, pyright and pytest all pass.

## Layout
```
app/
  main.py          # app factory, router registration, middleware
  config.py        # pydantic-settings; all env vars live here
  db.py            # engine, get_session dependency
  models/          # SQLModel tables only, no logic
  domain/          # pure Python: sizes.py, matching.py. No DB, no FastAPI imports
  services/        # use cases (signup, kits, matches, events); take a Session, return models/DTOs
  routes/          # thin HTTP layer: parse input, call a service, render a template
  templates/       # base.html, pages/, partials/ (HTMX fragments)
  static/          # app.css, vendored htmx.min.js
migrations/        # Alembic
scripts/           # seed and maintenance scripts
tests/unit/        # domain logic, no DB
tests/integration/ # services and routes against real Postgres
```

## Layering rules
- Routes contain no business logic and no queries. They call one service function.
- Services never import from `routes/` or FastAPI request objects.
- `domain/` has no I/O, so it's unit-testable without fixtures.
- Put config in `app/config.py`. Never read `os.environ` anywhere else.

## Domain rules (do not change without asking)
- Items are exactly: `khaki_trousers`, `khaki_jacket`, `crested_vest`, `jungle_boots`, `canvas_shoes`.
- Sizes are stored as **integer ordinals** per item. Display labels come from the per-item maps in `app/domain/sizes.py`. Never store size strings.
- Matching is always scoped to the same `camp_id` **and** `cohort_id`.
- A kit row needs a swap when `received_size != actual_size`; its status becomes `open`.
- A match is mutual: their received ≈ my actual **and** my received ≈ their actual, within the item's tolerance (`SIZE_TOLERANCE` in `sizes.py`: boots/shoes 1, clothing 0).
- Sort exact matches first. No reservation or locking: the first person to mark "swapped" wins.
- Kit status values: `pending | fits | open | swapped`.
- Do not collect platoon, name, email or state code. Phone, camp, cohort and sizes only.
- At signup any item may be skipped (no kit row), but at least one item is required.

## Identity and privacy
- No user-chosen passwords, no OTP. Identity is a random `token` (`secrets.token_urlsafe(16)`) in the URL `/u/{token}` and in a long-lived HttpOnly, Secure, SameSite=Lax cookie. The database stores only an HMAC-SHA256 of the token (keyed with `SECRET_KEY`), never the token.
- Recovery: a system-generated, one-time recovery code (`KS-XXXX-XXXX`, stored only as an HMAC) plus the phone number issues a new token and invalidates the old one. 5 failed attempts per account per hour lock recovery. Failure messages never reveal whether a phone number exists.
- One phone number per cohort. A duplicate signup is rejected without revealing or reusing the existing account.
- Normalise phone numbers to E.164 (`+234…`) on input with the `phonenumbers` library.
- Show a phone number only to a user who matches it and has an open item themselves. No listing or search endpoints that expose phone numbers.
- **Never log phone numbers or tokens.** Log user IDs.
- Rate-limit match and join endpoints (slowapi).
- Phone numbers are purged 30 days after the cohort's `camp_ends`.

## Frontend constraints
Users are on cheap Android phones, poor camp networks, paid phone charging.
- Budget: each page under 30 KB gzipped, excluding vendored htmx. No web fonts, no images except an inline SVG logo, no CSS framework.
- Every form must work with HTMX disabled (plain POST + redirect). HTMX is progressive enhancement.
- Mobile-first, single column, tap targets ≥ 44px, body text ≥ 16px.
- WhatsApp contact uses `https://wa.me/<digits>?text=<urlencoded message>`.

## Code conventions
- Type-annotate everything. No `Any` unless unavoidable, with a comment.
- Store and compare times in UTC (`datetime.now(UTC)`). Convert to Africa/Lagos only in templates.
- Use SQLAlchemy/SQLModel expressions; raw SQL only through `text()` with bound parameters, never f-strings.
- Raise domain exceptions in services; map them to HTTP responses in routes.
- Every user-visible action writes an `Event` row (`signup`, `received`, `match_shown`, `wa_click`, `swapped`, `recovered`, `recovery_failed`). Metrics depend on it.
- Keep functions short and names explicit. No clever one-liners in matching code.

## Testing
- Matching logic needs unit tests for: exact match, tolerance edge (±1 ok, ±2 not), one-sided fit (not a match), different camp, different cohort, `swapped` and `fits` excluded, self excluded, ordering.
- Integration tests use a real Postgres test DB with a per-test transaction rollback. **Never use SQLite**: the schema uses JSONB.
- Bug fix ⇒ write a failing test first.

## Working style
- For anything touching more than one layer, use the `feature-workflow` skill.
- Schema changes go through the `db-migration` skill.
- New pages or HTMX fragments follow the `htmx-page` skill.
- Run `ship-check` before saying a task is finished.
- Follow `docs/engineering-practices.md`. This file wins on conflicts.
- When a requirement is ambiguous, ask instead of guessing. Explain non-obvious design decisions in one or two sentences in the PR/summary: the owner wants the reasoning, not just the code.
