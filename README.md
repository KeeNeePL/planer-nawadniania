# Watering Optimization

A web planner that turns a Polish address into a garden irrigation plan someone can build:
sprinkler heads with their nozzles, arcs and directions, valve zones, a pipe for each zone,
and a priced shopping list. It runs on localhost for one user, in Polish, on a desktop
browser, and walks the owner through one step rail:
**Adres → Ogród → Zasilanie → Plan → Rury → Zakupy**.

| Path | What it holds |
|---|---|
| `src/sprinkler_placement/` | The planning module: the garden, the nozzle catalog and prices, placement, zoning, pipe routing and the plan check. |
| `src/cadastral_lookup/` | Address to parcel and its buildings, utility map and aerial photo, from the GUGiK services. |
| `src/planner_api/` | FastAPI server: the plan store (`data/plans/`), solve jobs, the lookup stages, hand edits, warnings and the shopping list. It serves the built frontend. |
| `frontend/` | React + TypeScript + Vite single-page app, with Leaflet and Leaflet-Geoman for the map. |
| `data/` | Hunter's nozzle tables and shop prices (`catalog/hunter/`) and the pump presets. |

## Setup

```powershell
.\.venv\Scripts\python.exe -m pip install -e ".[test]"
```

The planner also needs Node.js and npm; `python -m planner_api` runs `npm install` in
`frontend/` the first time.

## Run

```powershell
.\.venv\Scripts\python.exe -m planner_api
```

This builds the frontend, starts the server on <http://127.0.0.1:8000> and opens the
browser. `--dev` serves the app through Vite with hot reload, proxying `/api` to the server.
`--no-browser`, `--port`, `--plans` (default `data/plans/`) and `--lookups-db` (default
`data/lookups.db`) do what they say.

```powershell
.\.venv\Scripts\python.exe -m sprinkler_placement.price_refresh hunter
```

refreshes `data/catalog/hunter/prices.csv` from gardeno.net; review the diff before
committing it.

## Tests

```powershell
.\.venv\Scripts\python.exe -m pytest -m "not integration"
```

Tests marked `integration` call live GUGiK services. Frontend checks, from `frontend/`:

```powershell
npm run typecheck
npm test            # Vitest: logic and components against a fake API client
```
