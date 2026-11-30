---
name: htmx-page
description: Build or change a server-rendered page or HTMX fragment. Use when adding a route that returns HTML, a form, or a partial update like the "Fits / Got size" kit rows.
---

# Page or HTMX fragment

## Structure
- Full pages: `templates/pages/<name>.html`, extending `base.html`.
- Fragments: `templates/partials/<name>.html`. Pages include the same partial, so there is one source of markup.
- A route that serves both checks the `HX-Request` header: return the partial for HTMX, the full page otherwise.

## Forms
- Write the plain form first: `method="post"`, server-side validation, redirect on success (POST → redirect → GET), re-render with errors on failure.
- Then enhance with `hx-post`, `hx-target`, `hx-swap="outerHTML"`. The page must work with JavaScript disabled.
- Validate with a Pydantic model or `Form()` parameters. Never trust client-side checks.
- Show errors next to the field in plain language ("Pick your shoe size").
- Add CSRF protection to every state-changing form (double-submit cookie or SameSite + Origin check middleware). Don't skip it because there are no passwords.

## Constraints (from CLAUDE.md)
- Page under 30 KB gzipped, excluding htmx. No new JS libraries, fonts or images.
- Mobile-first, single column, tap targets ≥ 44px, body text ≥ 16px.
- Use semantic HTML: `<label for>` on every input, `<button>` for actions, `<a>` for navigation.
- Size dropdowns render labels from `app/domain/sizes.py`; the submitted value is the integer ordinal.
- Escape everything. Never mark user input `|safe`.

## Check before finishing
1. Load the page in the dev server at a 360px-wide viewport.
2. Submit each form with JS disabled and with it enabled.
3. Throttle to "Slow 3G" in DevTools. It should be usable within a few seconds.
4. Check the gzipped size: `curl -s -H 'Accept-Encoding: gzip' <url> | wc -c`.
