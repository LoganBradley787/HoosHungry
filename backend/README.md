# HoosHungry backend

Django 5 + Django REST Framework API for HoosHungry, a UVA dining app. It
serves dining hall menus, user accounts, weekly meal plans, favorites and
ratings, and the CavBot chat assistant to the React frontend in `../frontend`.

| App | What it does | URL prefix |
| --- | --- | --- |
| `api` | Menus loaded from the UVA dining site | `/api/` |
| `accounts` | Register, log in, profile, favorites, ratings | `/accounts/` |
| `plans` | Weekly and daily meal plans, goals, history | `/api/plan/` |
| `prompt` | CavBot chat assistant | `/api/prompt/` |

## Requirements

- [uv](https://docs.astral.sh/uv/). It installs a suitable Python (3.10 or
  newer) by itself.

No environment variables are needed for local development: with none set the
app uses SQLite (`db.sqlite3`, not committed), `DEBUG` on, and a
development-only secret key. `.env.example` lists every variable the backend
reads.

## Install, load menus, run

The commands are the same on Windows (PowerShell), macOS and Linux. Run them
from this `backend` folder.

```
uv sync
uv run python manage.py migrate
uv run python manage.py scrape_menus
uv run python manage.py runserver 127.0.0.1:8765
```

- `scrape_menus` loads today's menus for all three halls (`ohill`, `newcomb`,
  `runk`). Menus are stored per day, so run it again each day. Options:
  `--hall ohill`, `--date YYYY-MM-DD`, `--days N`.
- The API is then at `http://127.0.0.1:8765`, the port the frontend expects
  in development. Try `http://127.0.0.1:8765/api/available_periods/?hall=ohill`.
- If HTTPS is intercepted on your machine (some antivirus products do this)
  and `uv sync` fails with a certificate error, use `uv sync --system-certs`.

## Tests

```
uv run python manage.py test
```

Tests use a temporary database and make no network requests.

## CavBot

The chat endpoint calls the Anthropic API. Set `ANTHROPIC_API_KEY` (in the
environment or in a `.env` file in this folder) to enable it; without a key
the endpoint answers `503` with an explanatory error and the rest of the app
works. `CAVBOT_MODEL` selects the model (default `claude-haiku-5-5`).

## Production settings

Setting any of `SECRET_KEY`, `DATABASE_URL` or `ALLOWED_HOSTS` switches the
app to production mode: `SECRET_KEY` becomes required, `DEBUG` defaults to
off, and the daily menu load at midnight Eastern starts inside the web
process (`ENABLE_SCHEDULER`). For Postgres, install the driver with
`uv sync --extra postgres`. See `.env.example` for all variables.
