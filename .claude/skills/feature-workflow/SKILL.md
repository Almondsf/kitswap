---
name: feature-workflow
description: Plan, test and implement a feature that touches more than one layer (model, service, route, template). Use when adding or changing user-facing behaviour or matching logic.
---

# Feature workflow

## 1. Understand
- Restate the feature in 2–3 sentences, including which domain rules in CLAUDE.md it touches.
- List open questions. If any would change the schema or the matching rules, stop and ask before coding.

## 2. Plan
Write a short plan before editing anything:
- Files to create or change, grouped by layer: `models/` → `domain/` → `services/` → `routes/` → `templates/`.
- Whether a migration is needed (if yes, follow the `db-migration` skill).
- Which `Event` types the feature emits.
- Tests to write (unit for `domain/`, integration for services/routes).
- One sentence on any trade-off you chose and why.

For changes touching more than 3 files, show the plan and wait for approval.

## 3. Test first
- Write the failing tests for the core behaviour first, starting with `domain/` logic.
- Run `uv run pytest <path> -x` and confirm they fail for the right reason.

## 4. Implement, inside out
1. Model and migration
2. Pure domain functions
3. Service function (takes `Session`, returns data, raises domain exceptions)
4. Route (thin: validate → call service → render or redirect)
5. Template / HTMX partial (see `htmx-page` skill)

Keep each step small enough that the tests pass before moving to the next.

## 5. Verify
- Run the `ship-check` skill.
- For UI changes, start the dev server and load the page. Check it works with JavaScript disabled.

## 6. Summarise
Report: what changed (by file), the tests added, any decision a reviewer should know about, and anything left undone. No step-by-step narration.
