"""A canned plan: a 14 m x 6 m lawn with invented nozzles and heads placed by hand, so that no test solves anything."""

from __future__ import annotations

import math
from datetime import UTC, datetime

from fastapi.testclient import TestClient
from shapely.geometry import box

from planner_api.app import create_app
from planner_api.jobs import SolveJobs
from planner_api.layout import head_of, layout_area_of, layout_with, zones_of
from planner_api.store import LayerStates, PlanAddress, PlanStore, StoredLayers, StoredPlan
from planner_api.supply import known_supply
from sprinkler_placement.domain import Area, Configuration, OperatingPoint, Placement, Point, SprinklerType
from sprinkler_placement.evaluation import evaluate
from sprinkler_placement.garden import Garden
from sprinkler_placement.zoning import zone_heads
from tests.planner_api.fakes import FOUND, FakeLookup

ORIGIN_X, ORIGIN_Y = 500_000.0, 300_000.0
SPRAY = OperatingPoint("spray", 2.0)
ROTOR = OperatingPoint("rotor", 3.0)

# SPRAY-F is fixed at 360°; SPRAY-A is adjustable, published at 90°, 180° and 270°;
# BIG is a rotor that throws 8 m but draws 12 l/min.
TYPES = (
    SprinklerType("spray-f", 3.0, math.tau, 500, "acme", "SPRAY-F", "spray", 2.0, 1.0, 10.0, 11.5),
    *(
        SprinklerType(f"spray-a@{arc}", throw, math.radians(arc), 400 + arc, "acme", "SPRAY-A", "spray", 2.0, flow, 10.0, 11.5)
        for arc, throw, flow in ((90, 3.4, 0.5), (180, 3.2, 1.0), (270, 3.0, 1.5))
    ),
    SprinklerType("big", 8.0, math.tau, 900, "acme", "BIG", "rotor", 3.0, 12.0, 8.0, 9.0),
)
SPRAY_F, BIG = TYPES[0], TYPES[-1]

# TURN is a rotor that throws 4 m at 90° and may be turned down by a quarter, to 3 m.
TURNABLE = SprinklerType(
    "turn@90", 4.0, math.radians(90), 900, "acme", "TURN", "spray", 2.0, 1.2, 10.0, 11.5, radius_reduction_max=0.25
)

GARDEN = Garden(parcel=box(ORIGIN_X, ORIGIN_Y, ORIGIN_X + 14, ORIGIN_Y + 6), source=Point(ORIGIN_X + 1, ORIGIN_Y + 1))
AREA = Area(box(ORIGIN_X, ORIGIN_Y, ORIGIN_X + 14, ORIGIN_Y + 6), 1, SPRAY)


def at(x: float, y: float) -> Point:
    return Point(ORIGIN_X + x, ORIGIN_Y + y)


def head(x: float, y: float, sprinkler: SprinklerType = SPRAY_F) -> Placement:
    return Placement(Configuration(sprinkler, 0.0), at(x, y))


def three_heads(states: LayerStates = LayerStates(), stale: bool = False) -> StoredLayers:
    """Three sprays 3 m apart, which zoning puts in one zone."""
    return layers_of([head(3, 3), head(6, 3), head(9, 3)], states, stale)


def layers_of(placements: list[Placement], states: LayerStates = LayerStates(), stale: bool = False) -> StoredLayers:
    ids = [f"h{n}" for n in range(1, len(placements) + 1)]
    supply = known_supply(35, 2.5)
    zones = zone_heads(placements, [AREA], supply.limits(), GARDEN.source)  # type: ignore[arg-type]
    return StoredLayers(
        layout_with(
            [head_of(head_id, placement) for head_id, placement in zip(ids, placements)],
            evaluate(GARDEN, placements, 0.5),
            zones_of(zones, ids),
            supply.limits().zone_flow_lpm,
            [layout_area_of(AREA)],
        ),
        stale=stale,
        states=states,
    )


def plan_of(layers: StoredLayers | None, garden: Garden = GARDEN) -> StoredPlan:
    return StoredPlan(
        id="p1",
        name="Ogród",
        address=PlanAddress("x", "x"),
        garden=garden,
        import_notice=None,
        step="plan",
        updated_at=datetime(2026, 11, 2, 12, 0, tzinfo=UTC),
        supply=known_supply(35, 2.5),
        layers=layers,
    )


def head_body(head_id: str, x: float, y: float, nozzle: str = "SPRAY-F", arc: float = 360.0, **more: object) -> dict:
    """A head as the editor sends it, at (x, y) metres from the lawn's corner."""
    return {
        "id": head_id,
        "x": ORIGIN_X + x,
        "y": ORIGIN_Y + y,
        "nozzleId": nozzle,
        "pressureBar": 2.0,
        "orientationDeg": 0.0,
        "arcDeg": arc,
        **more,
    }


def app_over(store: PlanStore, jobs: SolveJobs, *, types: tuple[SprinklerType, ...] = TYPES, **app_options: object) -> TestClient:
    """An app over a store that already holds plans."""
    return TestClient(
        create_app(store=store, lookup=FakeLookup({"x": FOUND}), jobs=jobs, sprinkler_types=types, **app_options)  # type: ignore[arg-type]
    )


def client_for(
    store: PlanStore,
    jobs: SolveJobs,
    layers: StoredLayers | None,
    *,
    garden: Garden = GARDEN,
    **app_options: object,
) -> TestClient:
    """An app over a store holding the canned plan ``p1`` with these layers."""
    store.save(plan_of(layers, garden))
    return app_over(store, jobs, **app_options)  # type: ignore[arg-type]
