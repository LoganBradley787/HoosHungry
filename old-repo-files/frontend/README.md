# Hoos Hungry (frontend)

Hoos Hungry is a dining app for UVA students. This repository is the web frontend: a React and TypeScript app that shows the day's dining hall menus and nutrition, lets a student build meal plans, save favorites, rate dishes, track calories, and chat with an assistant about the menu. It talks to the [Hoos Hungry backend](https://github.com/IshanA2007/HoosHungryBackend).

The app lives under `HoosHungry/hooshungry/`.

## What it does

- Browses menus and nutrition for the UVA dining halls by meal period
- Builds daily and weekly meal plans and tracks calories against a goal
- Saves favorite items and rates dishes
- Chats with CavBot, the assistant, about the day's menu and a plan
- Signs users in and keeps their profile and goals

## Tech

- React, TypeScript, and Vite
- Tailwind CSS for styling
- react-router-dom for routing
- A small typed API layer under `src/api/` that wraps the backend endpoints, with React hooks in `src/hooks/` for menus, plans, ratings, favorites, and the chat

## How it is organized

Under `HoosHungry/hooshungry/src/`:

- `api/` holds the typed client and the endpoint modules (account, plan, ratings, favorites, prompt)
- `hooks/` holds the data hooks (`useMenuData`, `useDailyPlan`, `useCalorieTrend`, `useChat`, and so on)
- `contexts/` holds auth state
- `styles/` holds the CSS

## Running it locally

1. `cd HoosHungry/hooshungry`
2. `npm install`
3. Set `VITE_API_BASE` to your backend URL. The `.env.production` file shows the deployed value; for local work, run a copy of the backend from the [HoosHungryBackend](https://github.com/IshanA2007/HoosHungryBackend) repo and point at it.
4. `npm run dev`
