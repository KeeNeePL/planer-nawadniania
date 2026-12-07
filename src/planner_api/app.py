"""The FastAPI app: the planner's routes, and the built frontend beside them."""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from pathlib import Path

from fastapi import FastAPI
from fastapi.staticfiles import StaticFiles

from planner_api.jobs import SolveJobs, catalog_sprinkler_types, offered_sprinkler_types
from planner_api.lookup import AddressLookup
from planner_api.routes import catalog, layers, plans
from planner_api.routes import jobs as jobs_routes
from planner_api.store import PlanStore
from planner_api.supply import PumpPreset, load_pump_presets
from sprinkler_placement.catalog import CATALOG_ROOT
from sprinkler_placement.domain import SprinklerType
from sprinkler_placement.price_table import PriceEntry, load_price_table


def create_app(
    *,
    store: PlanStore,
    lookup: AddressLookup,
    pump_presets: Sequence[PumpPreset] | None = None,
    sprinkler_types: Sequence[SprinklerType] | None = None,
    catalog_types: Sequence[SprinklerType] | None = None,
    prices: Mapping[str, PriceEntry] | None = None,
    jobs: SolveJobs | None = None,
    frontend: Path | None = None,
) -> FastAPI:
    """Return the app over these dependencies.

    ``pump_presets`` are offered for the supply; the data file's, when not given.
    ``sprinkler_types`` are what a supply is judged against, as the types new plans may use;
    those the jobs' manufacturer offers, when not given.
    ``catalog_types`` are every type of the jobs' manufacturer, offered or not, which heads already in a
    plan resolve against; ``sprinkler_types`` when those are given, else the manufacturer's whole catalog.
    ``prices`` are the shop's prices by nozzle SKU, for the shopping list; the jobs' manufacturer's price
    table, when not given.
    ``jobs`` runs the solves; a test passes one with another runner or a short cap.
    ``frontend`` is the built web app's directory, served at ``/`` so one
    server runs everything; in development Vite serves it instead.
    """
    app = FastAPI(title="Planer nawadniania")
    app.state.store = store
    app.state.lookup = lookup
    app.state.pumps = load_pump_presets() if pump_presets is None else tuple(pump_presets)
    app.state.jobs = SolveJobs() if jobs is None else jobs
    app.state.sprinkler_types = (
        offered_sprinkler_types(app.state.jobs.settings) if sprinkler_types is None else tuple(sprinkler_types)
    )
    app.state.catalog_types = (
        (catalog_sprinkler_types(app.state.jobs.settings) if sprinkler_types is None else tuple(sprinkler_types))
        if catalog_types is None
        else tuple(catalog_types)
    )
    app.state.prices = (
        load_price_table(CATALOG_ROOT / app.state.jobs.settings.manufacturer).prices if prices is None else dict(prices)
    )
    app.include_router(plans.router)
    app.include_router(layers.router)
    app.include_router(jobs_routes.router)
    app.include_router(catalog.router)
    if frontend is not None:
        app.mount("/", StaticFiles(directory=frontend, html=True), name="frontend")
    return app
