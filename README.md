# KitSwap

Matches NYSC corps members in the same orientation camp and cohort who received
wrong-size kit, so they can swap. See `CLAUDE.md` for product rules and conventions.

## Prerequisites (Windows, Git Bash)

- Python 3.12
- [uv](https://docs.astral.sh/uv/):
  `powershell -ExecutionPolicy ByPass -c "irm https://astral.sh/uv/install.ps1 | iex"`
  then reopen Git Bash (it installs to `~/.local/bin`).
- PostgreSQL 16+ running locally (developed against 18).

### Create the databases (once)

Git Bash can hang on psql's password prompt, so pass the password via `PGPASSWORD`
(or prefix each command with `winpty`).

```bash
export PGPASSWORD='<postgres superuser password>'
psql -U postgres -h localhost -c "CREATE ROLE kitswap LOGIN PASSWORD 'kitswap';"
createdb -U postgres -h localhost -O kitswap kitswap
createdb -U postgres -h localhost -O kitswap kitswap_test
unset PGPASSWORD
```

## Setup

```bash
cp .env.example .env          # then set SECRET_KEY (32+ chars, see the comment in the file)
uv sync --locked              # install exactly what uv.lock pins
uv run alembic upgrade head
uv run python -m scripts.seed # idempotent: 37 camps + an active "TEST Cohort"
```

## Run

```bash
uv run fastapi dev app/main.py
# then open http://127.0.0.1:8000/join  (use 127.0.0.1: on Windows, `localhost`
# may resolve to IPv6 ::1, which the dev server doesn't listen on)
curl 127.0.0.1:8000/health
```

## Pages

| URL | What it does |
|---|---|
| `/join` | Sign up: phone, email, password, camp, batch, real sizes (skip any item, at least one required). Logs you in. |
| `/login`, `POST /logout` | Email + password login; the session cookie lasts 30 days |
| `/me` | Your kit page (login required): enter the size you were given or tap "It fits", see matches in your camp and batch/stream, chat on WhatsApp, mark "We swapped" (or reopen), add a skipped item |
| `/forgot-password` | Emails a single-use reset link (1 hour). In dev without SMTP, the email is printed in the server console. |
| `/reset-password?token=…` | Choose a new password; logs out every other device |

## Adding a real batch/stream

NYSC runs Batches A, B and C each year, each in Stream 1 and Stream 2. Add each one once its camp dates are announced (re-running with new dates corrects them):

```bash
uv run python -m scripts.add_cohort 2027 A 1 2027-01-14 2027-02-03   # "2027 Batch A Stream 1"
```

The seed only creates `TEST Batch Stream 1/2` for development.

## Daily phone-number deletion

Phone numbers are deleted 30 full days after a batch/stream's camp ends (accounts, emails,
kits and history are kept). Schedule this once a day on the server:

```bash
uv run python -m scripts.purge_phones --dry-run   # see how many would be cleared
uv run python -m scripts.purge_phones             # clear them (safe to re-run)
```

- Linux (cron): `15 3 * * * cd /path/to/kitswap && uv run python -m scripts.purge_phones`
- Windows: Task Scheduler, daily, action `uv`, arguments `run python -m scripts.purge_phones`,
  "Start in" set to the project folder.

## Email (Brevo)

1. Create a free account at brevo.com and verify a sender under **Senders & IP**.
2. Under **SMTP & API**, create an SMTP key.
3. In `.env`: `SMTP_HOST=smtp-relay.brevo.com`, `SMTP_PORT=587`, `SMTP_USER` (your Brevo SMTP login), `SMTP_PASSWORD` (the key), `EMAIL_FROM` (the verified sender address) and optionally `EMAIL_FROM_NAME`.

## Check (all must pass before a change is done)

```bash
uv run ruff check --fix . && uv run ruff format .
uv run pyright
uv run pytest   # reads .env.test, not .env; wipes and rebuilds the local *_test DB
uv run pip-audit  # known vulnerabilities in installed dependencies
```

## Deploying a test (staging) copy to Fly.io + Neon

The app runs on Fly.io (sleeps when idle) with a free Neon Postgres database.
`ENV=staging` keeps every production safeguard except it allows in-memory rate limits,
which is fine for a single machine. `fly.toml` holds no secrets.

1. **Neon:** the project is linked (`neon.ts`, Frankfurt). `neon env pull` / `neon deploy`
   write `DATABASE_URL` (pooled, `-pooler`, used by the app) and `DATABASE_URL_UNPOOLED`
   (direct, used by Alembic migrations) into **`.env.neon`** (gitignored), never `.env`:
   local development always uses the Postgres on your PC. Neon's `postgresql://` URLs work as-is.
2. **Fly app:** pick a name, then put it and the region (`lhr` for London, `fra` for
   Frankfurt, matching Neon) into `fly.toml` in place of the `REPLACE_WITH_...` values:
   ```bash
   fly apps create <app-name>
   ```
3. **Secrets** (never in git; typed into your own terminal):
   ```bash
   fly secrets set DATABASE_URL='<pooled url from .env.neon>' DATABASE_URL_UNPOOLED='<direct url from .env.neon>' \
     SECRET_KEY="$(python -c 'import secrets; print(secrets.token_urlsafe(32))')" \
     SMTP_USER='<brevo smtp login>' SMTP_PASSWORD='<brevo smtp key>' EMAIL_FROM='<verified sender>' \
     --stage
   ```
4. **Deploy** (builds remotely; the app runs `alembic upgrade head` on startup, then serves.
   `--ha=false` keeps it to one machine, which in-memory rate limits and the free plan need):
   ```bash
   fly deploy --ha=false
   ```
5. **Reference data**, once:
   ```bash
   fly ssh console -C "python -m scripts.seed"
   fly ssh console -C "python -m scripts.add_cohort 2027 A 1 2027-01-14 2027-02-03"
   ```
6. **Phone deletion:** on Fly the app runs it in the background every time it starts
   (`PURGE_PHONES_ON_STARTUP=true` in `fly.toml`); it wakes whenever someone visits.
   On a plan with spare machines, a daily scheduled machine is more predictable
   (note the `--` before the command, or flyctl reads `-m` as its own flag):
   ```bash
   fly machine run <image> -a kitswap --name phone-purge --schedule daily --region fra \
     --vm-memory 256 --env ENV=staging --env SMTP_HOST=smtp-relay.brevo.com \
     --env PUBLIC_BASE_URL=https://kitswap.fly.dev -- python -m scripts.purge_phones
   ```
   After a deploy that changes the purge code, point it at the new image:
   `fly machine update <phone-purge machine id> --image <image from fly releases --image>`.

The free plan allows 3 machines per organisation, shared by all your apps.

## Admin

`/admin` shows users, payments and revenue, chats and swaps by batch and camp, and lets you
switch payments on/off and set the price, add or re-date batches, rename camps, restore
reported accounts, and look up an account to fix a payment. Set a 12+ character
`ADMIN_PASSWORD` (locally in `.env`, on Fly with `fly secrets set ADMIN_PASSWORD=...`);
without it the admin pages don't exist.

## Simulation (many users, end to end)

Plays a crowd of corps members through the real HTTP app (sign up, enter given sizes,
match, WhatsApp redirects, a concurrent swap race, swaps and a reopen) and checks every
page against an independent re-implementation of the matching rules. Local only; it
deletes its users afterwards.

```bash
TRUST_FLY_CLIENT_IP=true uv run uvicorn app.main:app --port 8803   # one terminal
uv run python -m scripts.simulate --users 90                        # another
```

## Upgrading dependencies

`uv.lock` is the single source of truth. To upgrade deliberately:
`uv lock --upgrade && uv sync --locked`, then run the checks above and `pip-audit`.
