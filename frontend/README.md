# HoosHungry frontend

The web client for HoosHungry, a UVA dining app: browse dining hall menus,
build a daily meal plan with nutrition totals, save favorites, rate items and
chat with the CavBot assistant. Built with React 19, TypeScript, Vite and
Tailwind CSS 4. It talks to the Django API in `../backend`.

## Requirements

- Node.js 20.19+ or 22.12+ (required by Vite 7)
- The backend running locally (see `../backend/README.md`)

`npm start` in the repository root installs and starts the backend and this
frontend together; the commands below are for working on the frontend alone.

## Commands

Run these from the `frontend/` directory.

| Command | What it does |
| --- | --- |
| `npm install` | Install dependencies |
| `npm run dev` | Start the dev server at http://127.0.0.1:5899 |
| `npm run build` | Type-check and build for production into `dist/` |
| `npm run preview` | Serve the production build locally |
| `npm run lint` | Run ESLint |

## Environment

The app reads one variable:

| Variable | Meaning |
| --- | --- |
| `VITE_API_BASE` | Base URL of the backend, with no trailing slash and no `/api` suffix |

- `.env.development` sets it to `http://127.0.0.1:8765` for `npm run dev`, so
  local development needs no setup.
- `.env.production` holds a placeholder. Set the real backend URL there (or in
  the host's environment settings) before building for deployment.
- To use a different address locally, copy `.env.example` to `.env.local` and
  edit it. `.env.local` is not committed.

The dev server uses port 5899 and fails rather than picking another port if it
is taken. `npm start` in the repository root runs it on `FRONTEND_PORT` instead
when that is set, and points `VITE_API_BASE` at `BACKEND_PORT`.
