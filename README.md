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
| `/join` | Sign up: phone, camp, batch, real sizes (any item may be skipped, at least one required) |
| `/u/{token}` | The user's own page; the token is their login, also kept in a cookie |
| `POST /u/{token}/recovery-code` | Shows a fresh one-time recovery code and a WhatsApp self-send button |
| `/recover` | Phone + recovery code issues a new link; the old one stops working |

## Check (all must pass before a change is done)

```bash
uv run ruff check --fix . && uv run ruff format .
uv run pyright
uv run pytest   # reads .env.test, not .env; wipes and rebuilds the local *_test DB
uv run pip-audit  # known vulnerabilities in installed dependencies
```

## Upgrading dependencies

`uv.lock` is the single source of truth. To upgrade deliberately:
`uv lock --upgrade && uv sync --locked`, then run the checks above and `pip-audit`.
