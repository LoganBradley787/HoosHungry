# HoosHungry

A dining app for the University of Virginia. It shows the hours of every food
location on Grounds, the menus of the locations that publish one (with
nutrition and allergens where the location lists them), and lets a signed-in
user rate items, save favorites, build a daily meal plan and ask the CavBot
chat assistant about the day's menus.

The hours and menus come from UVA's dining site. The backend loads them into
its own database with a command (below); the app shows whatever was last
loaded.

- `backend/`: Django REST API. See `backend/README.md`.
- `frontend/`: React, TypeScript and Vite web client. See `frontend/README.md`.

## Run it locally

Backend, from `backend/` (needs [uv](https://docs.astral.sh/uv/)):

```
uv sync
uv run python manage.py migrate
uv run python manage.py scrape_menus --all-locations
uv run python manage.py runserver 127.0.0.1:8765
```

Frontend, from `frontend/` (needs Node.js 20.19 or newer):

```
npm install
npm run dev
```

The app is then at http://127.0.0.1:5899 and expects the backend at
http://127.0.0.1:8765.

## Loading menus

Data is stored per day, so the load has to be run again each day.

- `scrape_menus` loads today's hours and menus for the three dining halls.
- `scrape_menus --all-locations` loads today's hours for every location and
  the menus of every location that publishes one.
- `--hall <key>` loads one location, `--date YYYY-MM-DD` another day and
  `--hours-only` hours without menus. `backend/README.md` lists all options.

## What needs an API key

Only the CavBot chat assistant. It calls the Anthropic API and needs
`ANTHROPIC_API_KEY` set in the environment or in `backend/.env`. Without a key
the chat endpoint answers with an error and everything else works.

## Tests

```
cd backend && uv run python manage.py test
cd frontend && npx tsc -b && npm run build
```
