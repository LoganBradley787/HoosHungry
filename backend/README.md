# HoosHungry backend

`npm start` in the repository root sets this up and runs it. To run it alone, from this folder:

```
uv sync
uv run python manage.py migrate
uv run python manage.py scrape_menus --all-locations
uv run python manage.py runserver 127.0.0.1:8765
```

If `uv` fails with a certificate error, set `UV_SYSTEM_CERTS=1`.

`scrape_menus` loads today's menus for the three dining halls. Options:

- `--all-locations`: every location
- `--hall <key>`: one location, such as `ohill`
- `--hours-only`: hours without menus
- `--date YYYY-MM-DD` and `--days N`: other dates

Tests: `uv run python manage.py test`
