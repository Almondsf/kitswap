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
- Matching is always scoped to the same `camp_id` **and** `cohort_id`. A cohort is one NYSC batch + stream, named `"<year> Batch <A|B|C> Stream <1|2>"` (`app/domain/cohorts.py`); Stream 1 and Stream 2 never match. Add real cohorts with `uv run python -m scripts.add_cohort YEAR BATCH STREAM START END`.
- A kit row needs a swap when `received_size != actual_size`; its status becomes `open`.
- A match is mutual: their received ≈ my actual **and** my received ≈ their actual, within the item's tolerance (`SIZE_TOLERANCE` in `sizes.py`: boots/shoes 1, clothing 0).
- Sort exact matches first. No reservation: the first person to mark "swapped" wins. Marking swapped closes **both** kits (each records `swapped_with_user_id`); either person can reopen, which reopens both. Both kit rows are locked in id order and re-checked, so concurrent swaps for one person have exactly one winner.
- Kit status values: `pending | fits | open | swapped`.
- Do not collect platoon, name or state code. Phone, email, camp, cohort and sizes only.
- At signup any item may be skipped (no kit row), but at least one item is required.

## Identity and privacy
- Login is email + password; no OTP. Passwords: 8-128 characters, no composition rules, stored only as Argon2id hashes (`app/domain/passwords.py`). Emails are lower-cased and unique.
- A login creates a session: a random token in an HttpOnly, Secure, SameSite=Lax cookie (`kitswap_session`, 30 days). The database stores only an HMAC-SHA256 of it (keyed with `SECRET_KEY`), so sessions can be revoked (logout, password reset).
- 5 failed logins per account in 15 minutes lock that account for 15 minutes. Login failures never reveal whether an email has an account; neither does "forgot password".
- Password reset: an emailed single-use link, valid 1 hour, stored only as an HMAC. Requesting one cancels older links; at most 3 per account per hour. Resetting ends every session. Emails are sent via SMTP (Brevo) as a background task after the response.
- One phone number per cohort and one account per email. A duplicate signup is rejected without revealing or reusing the existing account.
- Normalise phone numbers to E.164 (`+234…`) on input with the `phonenumbers` library.
- Show a phone number only to a user who matches it and has an open item themselves. No listing or search endpoints that expose phone numbers. Phone numbers never appear in HTML: the WhatsApp button points at `/me/contact/{kit_id}`, which re-checks the match, records `wa_click`, and redirects to `wa.me`.
- **Never log phone numbers, emails, passwords or tokens.** Log user IDs. `app/logging_setup.py` redacts them from all log output as a backstop.
- Rate-limit match, join, login and password-reset endpoints (slowapi).
- Payment: sign-up and entering sizes are free; when payments are on (admin setting in `site_settings`, default off, ₦300) only users with `paid_at` are in the matching pool or can open chats. Unpaid users see how many matches wait, never who. One-off via Paystack; confirmed only by asking Paystack (verify API: status, amount, currency), from both the callback and the signed webhook (`/webhooks/paystack`, exempt from the Origin check). Never store card or bank details.
- Admin: `/admin` (app/routes/admin.py) behind `ADMIN_PASSWORD` (404 when unset); stateless signed cookie, 12 h, path /admin, SameSite=Strict; changing the password logs every admin out. Shows counts, ids and emails (payment support), never phone numbers.
- Abuse limits: a user may open WhatsApp chats with at most 10 different people per rolling 24 hours (`CONTACTS_PER_DAY`, counted from `wa_click` events). Users can report a current match (wrong number, abusive, fake); after that neither sees the other. An account reported by 2 different people is hidden (`user.hidden_at`): left out of matching and unable to open chats, until reviewed with `scripts/reports.py`.
- Phone numbers are purged 30 full days after the cohort's `camp_ends` by `scripts/purge_phones` (`app/services/retention.py`), run daily, or by the app itself at startup when `PURGE_PHONES_ON_STARTUP` is set (Fly). Only `user.phone` is cleared; accounts, emails, kits and events are kept.

## Frontend constraints
Users are on cheap Android phones, poor camp networks, paid phone charging.
- Budget: each page under 30 KB gzipped, excluding vendored htmx. No web fonts, no images except an inline SVG logo, no CSS framework. One exception: `app/static/og-image.png` (link previews only; never loaded by pages; keep it under 300 KB; source in `design/og-image.html`).
- Every form must work with HTMX disabled (plain POST + redirect). HTMX is progressive enhancement.
- Mobile-first, single column, tap targets ≥ 44px, body text ≥ 16px.
- WhatsApp contact uses `https://wa.me/<digits>?text=<urlencoded message>`.

## Code conventions
- Type-annotate everything. No `Any` unless unavoidable, with a comment.
- Store and compare times in UTC (`datetime.now(UTC)`). Convert to Africa/Lagos only in templates.
- Use SQLAlchemy/SQLModel expressions; raw SQL only through `text()` with bound parameters, never f-strings.
- Raise domain exceptions in services; map them to HTTP responses in routes.
- Every user-visible action writes an `Event` row (`signup`, `received`, `match_shown`, `wa_click`, `swapped`, `swap_reopened`, `reported`, `paid`, `login`, `login_failed`, `password_reset_requested`, `password_reset`). Metrics depend on it.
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
