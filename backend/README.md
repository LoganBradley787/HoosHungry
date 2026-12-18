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

`npm start` in the repository root does all of this and starts the frontend
too (see the root `README.md`). To run the backend on its own, use these
commands; they are the same on Windows (PowerShell), macOS and Linux. Run them
from this `backend` folder.

```
uv sync
uv run python manage.py migrate
uv run python manage.py scrape_menus --all-locations
uv run python manage.py runserver 127.0.0.1:8765
```

- `scrape_menus --all-locations` loads today's hours for every location and
  the menus of those that have one; plain `scrape_menus` loads only the three
  dining halls (`ohill`, `newcomb`, `runk`). Data is stored per day, so run it
  again each day. "Today" is the date in Charlottesville.
- The API is then at `http://127.0.0.1:8765`, the port the frontend expects
  in development. Try `http://127.0.0.1:8765/api/locations/` or
  `http://127.0.0.1:8765/api/available_periods/?hall=ohill`.

`scrape_menus` options:

| Option | What it does |
| --- | --- |
| `--all-locations` | Load every location on the dining site: the hours of all of them (one request), a check of each for a menu (one request each), and the menus of those that have one. Locations new on the site are added. Cannot be combined with `--hall`. |
| `--hall <key>` | Load one location: `ohill`, `newcomb`, `runk`, or the site's url key of any other location (the `key` values that `/api/locations/` returns). |
| `--hours-only` | Load hours only, without the menu check. Menus and menu flags already stored are left alone. |
| `--date YYYY-MM-DD` | First date to load (default: today). |
| `--days N` | Number of consecutive dates to load, starting at `--date` (default: 1). |
| `--max-requests N` | Stop sending requests to the dining site after N. The command prints how many it made. |
| `--pause SECONDS` | Wait between requests to the dining site (default: 1). |

Whether a location has a menu comes from the site: its own details must list
at least one meal period. A location the site marks inactive
(`hasActiveMenus: false`, as between terms) still counts, so it stays on the
Menu page, which shows "No menu posted today" on days without one. The result
is stored as the location's `has_menu`, which decides whether the Menu page
lists it. The `has_menu` values in `api/locations.json` are only defaults, used for a
location whose check failed or was skipped before it was ever stored; a failed
check otherwise keeps the stored value. The other values in that file (kind,
display name, order, 24-hour flag, menu links) stay as written.

With `--all-locations` the site's list of locations is the source: a location
the file does not know is added (key = its url key, kind `other`, name,
address and description from the site), and one that left the site keeps its
row. The command ends with which locations gained or lost a menu since the
last load, any new or missing locations, and the number of requests (about
65 for one day in December 2026).

Locations without a menu get hours only. A location that is closed on the
date is stored as closed, with no menu.
- If HTTPS is intercepted on your machine (some antivirus products do this)
  and `uv` fails with a certificate error, set `UV_SYSTEM_CERTS=1`.
- In local development the API accepts requests from a frontend on any
  `localhost` or `127.0.0.1` port. Production mode allows only the origins
  listed in `config/settings.py` and `CORS_ALLOWED_ORIGINS`.

## Tests

```
uv run python manage.py test
```

Tests use a temporary database and make no network requests.

## CavBot

The chat endpoint calls the Anthropic API. Set `ANTHROPIC_API_KEY` (in the
environment, or in a `.env` file in this folder: copy `.env.example` to `.env`
and fill in the key) to enable it; without a key
the endpoint answers `503` with an explanatory error and the rest of the app
works. `CAVBOT_MODEL` selects the model (default `claude-haiku-5-5`).

## Production settings

Setting any of `SECRET_KEY`, `DATABASE_URL` or `ALLOWED_HOSTS` switches the
app to production mode: `SECRET_KEY` becomes required, `DEBUG` defaults to
off, and the daily menu load (`scrape_menus --all-locations`) at midnight
Eastern starts inside the web process (`ENABLE_SCHEDULER`). For Postgres, install the driver with
`uv sync --extra postgres`. See `.env.example` for all variables.
