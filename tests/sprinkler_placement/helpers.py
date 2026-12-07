"""Small readings of a plan and the fixtures that the tests of the planning steps share."""

from __future__ import annotations

import math
import threading

from shapely.affinity import rotate
from shapely.geometry import Point, Polygon, box

from sprinkler_placement.catalog import SprinklerCatalog, offered
from sprinkler_placement.domain import (
    SETTING_OUT_SLACK_M,
    CoveragePolicy,
    Placement,
    Solution,
    SprinklerType,
    WateredCell,
)
from sprinkler_placement.evaluation import Evaluation, FindingKind, evaluate
from sprinkler_placement.garden import Garden, Obstacle
from sprinkler_placement.planner import PlacementPlanner
from sprinkler_placement.routing import TrenchNetwork, ZonePipe

QUARTER_TURN = math.pi / 2
THREE_QUARTER_TURN = 3 * math.pi / 2
# The coverage raster ``plan`` and ``judged`` both use.
CELL_SIZE_M = 0.5


def angular_distance(first_rad: float, second_rad: float) -> float:
    """Return the smallest unsigned distance between two angles."""
    difference = abs((first_rad - second_rad) % math.tau)
    return min(difference, math.tau - difference)


def judged(
    garden: Garden | Polygon, solution: Solution, policy: CoveragePolicy = CoveragePolicy()
) -> Evaluation:
    """The app's own verdict on a plan's heads, on the raster ``plan`` used."""
    if isinstance(garden, Polygon):
        garden = Garden(garden, ())
    return evaluate(garden, solution.placements, CELL_SIZE_M, policy)


def dry_cells(
    garden: Garden | Polygon, solution: Solution, policy: CoveragePolicy = CoveragePolicy()
) -> tuple[WateredCell, ...]:
    """Return the lawn cells no stream reaches."""
    return judged(garden, solution, policy).dry_cells


def dry_area_m2(
    garden: Garden | Polygon, solution: Solution, policy: CoveragePolicy = CoveragePolicy()
) -> float:
    """Return how much lawn the plan leaves dry."""
    return judged(garden, solution, policy).dry_area_m2


def underserved_cells(
    garden: Garden | Polygon, solution: Solution, policy: CoveragePolicy = CoveragePolicy()
) -> tuple[WateredCell, ...]:
    """Return the watered lawn cells that get fewer streams than the policy asks for."""
    return tuple(
        cell
        for cell in judged(garden, solution, policy).lawn
        if 0 < cell.streams < cell.overlap_target
    )


def unpartnered_heads(
    garden: Garden | Polygon, solution: Solution, policy: CoveragePolicy = CoveragePolicy()
) -> tuple[Placement, ...]:
    """Return the heads the evaluation finds without a head-to-head partner."""
    findings = judged(garden, solution, policy).findings
    return tuple(
        solution.placements[finding.head]
        for finding in findings
        if finding.kind is FindingKind.NO_PARTNER
    )


def trench_length_m(network: TrenchNetwork) -> float:
    """Return how much trench is dug."""
    return sum(segment.length_m for segment in network.segments)


def pipe_of(network: TrenchNetwork, zone_number: int) -> ZonePipe:
    """Return one zone's pipe."""
    return next(pipe for pipe in network.pipes if pipe.zone_number == zone_number)


def family(
    name: str,
    throw: float,
    cost: int,
    arcs: tuple[float, ...] = (QUARTER_TURN, math.pi, THREE_QUARTER_TURN, math.tau),
    pressure: float | None = None,
) -> tuple[SprinklerType, ...]:
    """One nozzle family at one throw, offered at several arcs."""
    return tuple(
        SprinklerType(
            f"{name}-{pressure}-{throw:g}-{arc:.3f}",
            throw,
            arc,
            cost=cost,
            family=name,
            pressure_bar=pressure,
        )
        for arc in arcs
    )


def graded(
    name: str, throws: tuple[float, ...], cost: int, pressure: float | None = None
) -> tuple[SprinklerType, ...]:
    """A family with several throws, each offered at four arcs."""
    return tuple(
        sprinkler
        for throw in throws
        for sprinkler in family(name, throw, cost=cost, pressure=pressure)
    )


# Throws from 1.5 m to 6 m, so a head beside a corner or an obstacle can shrink.
ROTORS = graded("rotor", (1.5, 2.0, 3.0, 4.0, 5.0, 6.0), cost=10)


def plan(
    garden: Garden | Polygon,
    catalog: tuple[SprinklerType, ...] = ROTORS,
    policy: CoveragePolicy = CoveragePolicy(),
    stop: threading.Event | None = None,
) -> Solution:
    """Plan with the default planner on a small raster."""
    if isinstance(garden, Polygon):
        garden = Garden(garden, ())
    return PlacementPlanner(cell_size_m=CELL_SIZE_M).plan(garden, catalog, policy, stop=stop)


def hunter_rows(*skus: str, pressure_bar: float) -> tuple[SprinklerType, ...]:
    """The offered rows of Hunter nozzles at one pressure, as the catalog publishes them."""
    return tuple(
        row
        for row in offered(SprinklerCatalog().load("hunter"))
        if row.pressure_bar == pressure_bar and (not skus or row.sku in skus)
    )


def sector(placement: Placement, resolution: int = 64) -> Polygon:
    """Draw a head's stream as a polygon, independently of the planner."""
    centre = placement.point
    throw = placement.throw_m
    if math.isclose(placement.arc_rad, math.tau):
        return Point(centre.x, centre.y).buffer(throw, resolution)
    start = placement.orientation_rad - placement.arc_rad / 2
    steps = [start + placement.arc_rad * i / resolution for i in range(resolution + 1)]
    return Polygon(
        [(centre.x, centre.y)]
        + [(centre.x + throw * math.cos(a), centre.y + throw * math.sin(a)) for a in steps]
    )


def spill_m2(solution: Solution, garden: Garden) -> float:
    """How much water lands beyond the true lawn, measured apart from the planner."""
    return sum(
        sector(placement).difference(garden.lawn.buffer(1e-6)).area
        for placement in solution.placements
    )


def heads_at(solution: Solution, x: float, y: float) -> list[Placement]:
    """The heads standing at a point."""
    return [
        placement
        for placement in solution.placements
        if math.hypot(placement.point.x - x, placement.point.y - y) < 1e-6
    ]


def partnered(head: Placement, other: Placement, policy: CoveragePolicy = CoveragePolicy()) -> bool:
    """Whether two heads are head-to-head partners under the policy, measured apart from it."""
    assert policy.head_to_head_factor is not None
    reach = policy.head_to_head_factor * min(head.throw_m, other.throw_m)
    return head.point.distance_to(other.point) <= reach + SETTING_OUT_SLACK_M


def rotated_garden(*obstacles: Obstacle) -> Garden:
    """Return an 8 × 5 m garden turned 23°, shifted to the origin."""
    parcel = rotate(box(0, 0, 8, 5), 23, origin=(0, 0))
    return Garden(parcel, obstacles).translated(-parcel.bounds[0], -parcel.bounds[1])
