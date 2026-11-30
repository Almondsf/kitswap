# Engineering practices

Practices KitSwap follows on top of CLAUDE.md. **CLAUDE.md wins on any conflict.**

## Apply now

| Practice | How it applies to KitSwap |
|---|---|
| Fail-fast settings | `app/config.py` rejects insecure configuration at boot. `secret_key` must be at least 32 characters. In `prod`, `memory://` rate-limit storage and a configured test database are refused. A misconfigured deploy crashes rather than running insecurely. |
| Test DB guard by identity | The integration fixture drops the schema, so it only accepts a local host and a database name ending in `_test`. |
| Tests don't read the developer's `.env` | Tests load `.env.test` only, so local `.env` edits can't change test results. Its `DATABASE_URL` is deliberately unreachable. |
| Locked dependencies | `uv.lock` is the single source of truth. Install with `uv sync --locked` and run `pip-audit` before shipping. |
| Real-Postgres concurrency tests | Races ("first person to mark swapped wins", duplicate signups) are tested with two concurrent sessions: exactly one succeeds, and the other gets a clean domain error. |
| Invariants in the database | Mark swaps with a conditional `UPDATE … WHERE status = 'open'` and check the row count. Use unique constraints for one-row-per-item and one-phone-per-cohort. The database is the referee, with no locks held across requests. |
| Central redaction | One logging filter masks phone numbers and tokens. Never log SQL bound parameters, because they contain personal data. |
| Never echo driver errors | Scripts and startup logs print the database as host/db only (`url.render_as_string(hide_password=True)`), never a raw exception message, since those can contain the URL and password. |
| Background jobs own their session | The 30-day phone purge opens its own `Session(engine)` per run and logs counts and user IDs only. |
| Conventional commits | `feat(scope): …` / `fix(scope): …` on feature branches, merged by PR. Messages say what changed and why. |

## Apply at deployment time

| Practice | Note |
|---|---|
| Separate migration role from the runtime role | The runtime role gets DML only, and DDL needs the migration role. Add `alembic_database_url` to `app/config.py`. |
| Serialized migration runner | Take a Postgres advisory lock with a `lock_timeout` so concurrent releases can't migrate at the same time. Print the target DB without the password. |
| Schema-status check | A read-only command that reports whether the database is behind the code's Alembic head. |
| Multi-stage Docker | Separate `test` and `runtime` stages, digest-pinned base images, a non-root user, and a `.dockerignore` that excludes secrets and tests. |
| CI pipeline | Disposable Postgres → migrate → pytest → ruff → pyright → `pip-audit` → build. |
| Proxy-aware client IPs | **Important for rate limits:** camp users are likely to share a few mobile-carrier NAT IPs. Pure per-IP limits could block a whole camp, so key `/join` limits on IP + phone hash and match limits on user ID. Keep limits generous, and trust forwarded headers only from known proxies. |

## Patterns we deliberately avoid

- Async engines and sessions. KitSwap is sync by design.
- Raising HTTP exceptions inside services. Services raise domain exceptions, and routes map them to HTTP responses.
- Reading environment variables outside `app/config.py`, including in migrations and scripts.
- A narrowed lint rule set or skipping type checks in CI.
- f-string log messages that interpolate request data. Use `logger.info("… %s", user_id)` and log IDs only.
- Large fleets of in-process background tasks. Prefer a scheduled script that calls a service.

## Docs habit

Record non-obvious decisions in PR summaries, and give each subsystem that has an
operating contract (purge job, rate limits) a short doc in this folder.
