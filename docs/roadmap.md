# KitSwap roadmap

What's left between the test site (`https://kitswap.fly.dev`) and a real launch, plus
ideas parked for later. Update this file as items are done or decided.

## Built and live (test)

Sign-up, email + password login and reset, entering given sizes, matching (same camp,
batch and stream), WhatsApp contact, swaps and reopen, phone deletion 30 days after
camp, redesign with dark mode, SEO and link-preview image. Covered by the test suite
and `scripts/simulate.py`.

## Before real users

1. **Real batches and dates.** Add each NYSC batch/stream when its camp dates are
   announced: `fly ssh console -C "python -m scripts.add_cohort 2027 A 1 2027-01-14 2027-02-03"`.
   Until then sign-up only offers the TEST batches.
2. **Real camp names** (optional): currently each camp is listed by state name.
3. **Abuse protection** (fake accounts using other people's numbers, collecting phone
   numbers, fake swaps):
   - Done: daily limit of 10 WhatsApp reveals per account; "Report this person" on each
     match (reported pairs no longer see each other; 2 reports hide an account; review
     with `fly ssh console -C "python -m scripts.reports"`).
   - Email verification before the WhatsApp button works (sent via Brevo; block
     disposable-email domains). Sign-up itself stays instant.
4. **Custom domain + Cloudflare** (free plan), done together:
   - Owner: buy the domain (e.g. `kitswap.ng` / `kitswap.com.ng`), add it to Cloudflare.
   - Fly: certificate for the domain (`fly certs add`), Cloudflare SSL mode
     "Full (strict)".
   - App: trust `CF-Connecting-IP` for rate limiting **only** when the request comes
     from Cloudflare's published IP ranges (otherwise attackers could bypass Cloudflare
     via `kitswap.fly.dev` and spoof their IP); update `PUBLIC_BASE_URL`.
   - Keep link previews working: Cloudflare bot settings must allow WhatsApp,
     facebookexternalhit, Twitterbot, etc.
   - Gains: flood/DDoS absorption, bot filtering, a free edge rate-limit rule, and
     faster loads in Nigeria (Lagos edge, cached CSS/favicon/preview image).
5. **Production mode.** Shared rate-limit storage (Redis, e.g. Upstash free tier) and
   `ENV=prod`. This also turns on search-engine indexing.

## Payments and admin

- One-off payment to get matched (Paystack), default ₦300, switched on/off and priced in
  `/admin`. Before switching on: Paystack account + `PAYSTACK_SECRET_KEY`, test in test
  mode, then live keys after Paystack business verification. Add a refund line.
- `/admin` behind `ADMIN_PASSWORD`.

## Decisions pending

- **Email retention:** emails are kept indefinitely (phones are deleted after camp).
  Option: delete inactive accounts after ~12 months.
- **Stronger disclaimer** (optional): "KitSwap is an independent project. It is not
  affiliated with, endorsed by, or operated by the National Youth Service Corps (NYSC)."
  Current footer: "Not affiliated with NYSC." Owner chose to leave it for now.

## Later, only if needed

- **Phone verification** (WhatsApp/SMS code): the only real fix for fake numbers, but
  costs per message and conflicts with the current no-OTP rule in CLAUDE.md.
- **Cloudflare Turnstile** CAPTCHA on sign-up: needs JavaScript, so optional only.
- **HTMX** for in-place updates: not needed now; actions already return to the item's
  card (`/me#kit-<item>`). Revisit if users find the app clunky.
- **Terms and privacy page.**
- **More machines / HA** (paid Fly plan) once traffic justifies it.
