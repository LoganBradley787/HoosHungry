# HoosHungry

HoosHungry is a dining app for the University of Virginia. It shows the menus,
with nutrition and allergens where the location lists them, of every food
location on Grounds; an Open Now page with every location's hours today;
daily and weekly meal plans with nutrition totals; ratings and favorites; and
an optional AI chat assistant, CavBot, that answers questions about the day's
menus. It runs locally on your own machine. It is not hosted anywhere.

| | |
| --- | --- |
| ![Open Now page](docs/screenshots/open-now.png) | ![Menu page with the location picker](docs/screenshots/menu-picker.png) |
| ![Item details](docs/screenshots/item-details.png) | ![Daily meal plan](docs/screenshots/plan.png) |
| ![CavBot reply](docs/screenshots/cavbot.png) | |

## Prerequisites

- [uv](https://docs.astral.sh/uv/getting-started/installation/), which
  installs a suitable Python (3.10 or newer) by itself.
- [Node.js](https://nodejs.org/) 20.19 or newer, or 22.12 or newer (Vite 7
  needs one of these). Node 24 works.

## Run it

From the repository root, in PowerShell, Terminal or any shell:

```
npm start
```

On the first run this takes a minute or two. It:

1. checks the Node version, that `uv` is installed and that the two ports are
   free;
2. installs the backend's Python packages (`uv sync`) and, if
   `frontend/node_modules` is missing, the frontend's (`npm install`);
3. creates or updates the local database (`manage.py migrate`);
4. loads today's hours and menus for every location from the dining site,
   unless today's are already loaded (about 65 requests, about a minute);
5. starts the backend and the frontend and prints the address to open,
   http://127.0.0.1:5899 by default.

Press Ctrl+C to stop both.

The ports are 8765 (backend) and 5899 (frontend) unless you set
`BACKEND_PORT` and `FRONTEND_PORT`:

```
# PowerShell
$env:BACKEND_PORT=8785; $env:FRONTEND_PORT=5919; npm start
# macOS, Linux
BACKEND_PORT=8785 FRONTEND_PORT=5919 npm start
```

## Reloading menus

Menus are stored per day. `npm start` loads them when today's are missing, so
starting the app on a new day loads that day's. To load them again while the
app is running (for example after a failed load), run in a second terminal:

```
npm run load-menus
```

`backend/README.md` lists the loader's other options (one location, another
date, hours only).

## The chat assistant (optional)

CavBot calls the Anthropic API and needs your own API key. Without one the
chat page answers every message with "Sorry, I encountered an error. Please
try again." (the backend's log says `ANTHROPIC_API_KEY` is not set) and
everything else works. To enable
it, copy `backend/.env.example` to `backend/.env` and set the key there:

```
ANTHROPIC_API_KEY=your-key
```

Then restart `npm start`. `backend/.env` is ignored by git; never commit it.

## Where the data comes from

Hours, menus, nutrition and allergens come from UVA's public dining site,
[virginia.mydininghub.com](https://virginia.mydininghub.com). The backend
fetches them at most once per run or day and stores them in a local SQLite
database (`backend/db.sqlite3`). Accounts, plans and ratings stay in that
database on your machine. This app is not affiliated with UVA or its dining
contractor.

## Troubleshooting

- **Port already in use.** `npm start` stops with a message naming the port.
  Stop what uses it, or pick other ports with `BACKEND_PORT` and
  `FRONTEND_PORT` as above.
- **Menu load failed.** If the dining site cannot be reached, `npm start`
  says so and starts the app anyway with only what was loaded before (on a
  first run, nothing: Open Now says "No locations to show yet"). Run
  `npm run load-menus` once you are online.
- **Certificate errors from `uv`.** Some antivirus products intercept HTTPS;
  set `UV_SYSTEM_CERTS=1` (uv then trusts the system's certificate store) and
  run `npm start` again.

## Project layout

- `backend/`: Django REST API, menu loader and tests. See `backend/README.md`.
- `frontend/`: React, TypeScript and Vite web client. See
  `frontend/README.md`.
- `scripts/start.mjs`: the script behind `npm start`.

Tests and builds:

```
cd backend && uv run python manage.py test
cd frontend && npx tsc -b && npm run build
```

## Credits

TODO(Logan): credit sentence. Draft: "I made this with Ishan Ajwani (https://github.com/IshanA2007). It stopped working, and I fixed it over winter break 2026."
