# Hoos Hungry (backend)

Hoos Hungry is a dining app for UVA students. This repository is the backend: a Django REST API that scrapes the university dining hall menus, stores their nutrition data, serves menus and meal plans to the app, and answers food questions through an AI assistant. It pairs with the [Hoos Hungry frontend](https://github.com/IshanA2007/hooshungry).

The Django project lives under `HoosHungryBackend/hooshungrybackend/`.

## What it does

- Scrapes menus and nutrition for the UVA dining halls (Observatory Hill, Newcomb, and Runk) from their CampusDish pages and imports them into the database
- Refreshes those menus on a schedule through a background scheduler, so the app always has current data
- Serves menus, meal plans, favorites, and ratings over a REST API with token authentication
- Handles accounts, user profiles, calorie and macro goals, and premium access
- Includes CavBot, a chat assistant built on the Anthropic API that answers questions about the day's menu and a user's plan

## API surface

- `api/` for menu data (`menu_info/`, `available_periods/`)
- `accounts/` for auth and profiles (`register/`, `login/`, `user/`, `profile/`, `favorites/`, `ratings/`)
- `api/plan/` for meal plans (`week/`, `daily/`, `add-item/`, `goals/`, `history/`)
- `api/prompt/` for the assistant (`chat/`, `history/`)

## How it is organized

The project is split into focused Django apps:

- `api` holds the menu models, the CampusDish scrapers, and the importers that turn scraped pages into structured menu and nutrition records
- `accounts` handles users, profiles, favorites, and premium status
- `plans` handles daily and weekly meal plans and goal tracking
- `prompt` holds the CavBot chat views and message history
- `config` holds settings, URLs, and the scheduler that runs the menu scrape on a cron trigger

Menu scraping can also be run by hand with the `scrape_menus` management command, and premium access can be granted with `set_premium`. Tests for the importers and models live under `api/tests/`.

## Running it locally

1. Install dependencies from `pyproject.toml` (the project uses Poetry).
2. Set the required environment variables: `SECRET_KEY`, `DATABASE_URL`, and `ANTHROPIC_API_KEY`. Nothing sensitive is committed to the repo; secrets are read from the environment.
3. Apply migrations with `python manage.py migrate`.
4. Populate menus with `python manage.py scrape_menus`.
5. Run the server with `python manage.py runserver`.

A `Dockerfile` and `Procfile` are included for container and platform deploys.

## Tech

- Python, Django, and Django REST Framework
- APScheduler for the scheduled menu scrape
- Requests and BeautifulSoup for scraping CampusDish
- The Anthropic API for the CavBot assistant
- Token authentication through DRF's authtoken
