---
name: ship-check
description: Final quality gate before reporting a task as done or committing. Runs lint, types, tests and a self-review against the project rules.
---

# Ship check

## 1. Automated checks (all must pass)
```bash
uv run ruff check --fix . && uv run ruff format .
uv run pyright
uv run pytest
```
If anything fails, fix it and rerun. Don't report done with failures, and don't silence a check (`# type: ignore`, `noqa`, skipped tests) without saying why.

## 2. Review the diff
Run `git diff` and check each item:

**Correctness**
- [ ] Matching stays scoped to the same camp **and** cohort.
- [ ] Matches are mutual and respect `SIZE_TOLERANCE`; `fits`, `swapped` and the user's own rows are excluded.
- [ ] Sizes are stored as integer ordinals.
- [ ] Edge cases handled: no matches, user with no open items, expired cohort, invalid token.

**Privacy and security**
- [ ] No phone number or token in logs, error messages or URLs other than `/u/{token}`.
- [ ] Phone numbers only reach users who match them.
- [ ] No raw SQL built with string formatting.
- [ ] State-changing forms have CSRF protection; new public endpoints are rate-limited.

**Structure**
- [ ] Routes are thin; logic lives in services and `domain/`.
- [ ] Config only via `app/config.py`.
- [ ] Schema change ⇒ migration reviewed per `db-migration`.
- [ ] User-visible actions emit an `Event`.

**Tests**
- [ ] New behaviour has tests; bug fixes have a regression test.
- [ ] Tests assert behaviour, not implementation details.

**Frontend (if templates changed)**
- [ ] Works without JS; within the page-size budget.

## 3. Report
In a few lines: what changed, how it was verified, and anything a reviewer should look at. Mention leftovers or TODOs explicitly.
