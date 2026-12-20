# HoosHungry

The ultimate UVA dining companion. It's got menus. It's got hours. And of course, it's got a chatbot. For budgetary reasons, you gotta run it locally (but trust me it works)

| | |
| --- | --- |
| ![Open Now page](docs/screenshots/open-now.png) | ![Menu page with the location picker](docs/screenshots/menu-picker.png) |
| ![Item details](docs/screenshots/item-details.png) | ![Daily meal plan](docs/screenshots/plan.png) |
| ![CavBot reply](docs/screenshots/cavbot.png) | |

## Run it
Paste the link into Claude Code and ask it to set it up for you. Or, to do it the slow way:

You need [uv](https://docs.astral.sh/uv/) and [Node](https://nodejs.org/) 22.12+.

```
npm start
```

Then open http://127.0.0.1:5899. The first run takes a minute or two
while it loads today's menus.

## CavBot (optional)

To use the Intelligent AI Assistant, copy `backend/.env.example` to `backend/.env` and add
an Anthropic API key.

## How it works

The backend uses Django (with a SQLite database), and the frontend is React. Menus come from
[UVA's dining site](https://virginia.mydininghub.com) and are saved locally.

This is not affiliated with UVA Dining in any way, it just takes the data and formats it in a cooler way.
