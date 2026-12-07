"""Routing lays each zone's pipe from the manifold in shared trenches.

Every test hands routing zones of hand-placed heads on a garden a few metres across and judges the
network it returns, recomputing geometry from the segments rather than looking at how it was found.
Heads and the source stand on cell centres (0.25 + 0.5 n) unless a test is about something else.
"""

from __future__ import annotations

import math
import random
from collections import defaultdict
from collections.abc import Sequence

import pytest
from shapely.geometry import LineString, Polygon, box

from sprinkler_placement.domain import Configuration, OperatingPoint, Placement, Point, SprinklerType
from sprinkler_placement.garden import Garden, Obstacle, ObstacleCategory
from sprinkler_placement.routing import (
    Fittings,
    RoutingParameters,
    TrenchNetwork,
    TrenchSegment,
    fittings_of,
    route_pipes,
)
from sprinkler_placement.zoning import Zone
from tests.sprinkler_placement.helpers import pipe_of, trench_length_m

CLEARANCE_M = 0.5
POINT = OperatingPoint("f", 2.5)
SPRINKLER = SprinklerType("f@2.5", 3.0, math.tau, cost=100, family="f", pressure_bar=2.5, flow_lpm=2.0)


def _head(x: float, y: float) -> Placement:
    return Placement(Configuration(SPRINKLER, 0.0), Point(x, y))


def _garden(
    width: float = 10.0,
    height: float = 6.0,
    *,
    buildings: Sequence[Polygon] = (),
    hardscape: Sequence[Polygon] = (),
    beds: Sequence[Polygon] = (),
) -> Garden:
    obstacles = (
        *(Obstacle(outline, ObstacleCategory.BUILDING) for outline in buildings),
        *(Obstacle(outline, ObstacleCategory.HARDSCAPE) for outline in hardscape),
        *(Obstacle(outline, ObstacleCategory.BED) for outline in beds),
    )
    return Garden(parcel=box(0, 0, width, height), obstacles=obstacles)


def _zones(*heads_per_zone: Sequence[int]) -> list[Zone]:
    """Zones numbered from 1, each holding the heads at these indices."""
    return [Zone(number, POINT, tuple(indices), 2.0 * len(indices), None, None) for number, indices in enumerate(heads_per_zone, 1)]


def _route(
    heads: Sequence[tuple[float, float]],
    zones: Sequence[Sequence[int]],
    garden: Garden | None = None,
    source: tuple[float, float] = (0.25, 3.25),
    **parameters: float,
) -> TrenchNetwork:
    placements = [_head(x, y) for x, y in heads]
    return route_pipes(
        placements, _zones(*zones), garden or _garden(), Point(*source), RoutingParameters(**parameters)  # type: ignore[arg-type]
    )


def _line(segment: TrenchSegment) -> LineString:
    return LineString([(segment.start.x, segment.start.y), (segment.end.x, segment.end.y)])


def _key(point: Point) -> tuple[float, float]:
    return round(point.x, 6), round(point.y, 6)


def _reaches(network: TrenchNetwork, zone: int, target: tuple[float, float], source: tuple[float, float]) -> bool:
    """Whether the zone's pipe is one run of segments from the source to the target."""
    joined: dict[tuple[float, float], set[tuple[float, float]]] = defaultdict(set)
    for segment in pipe_of(network, zone).segments:
        joined[_key(segment.start)].add(_key(segment.end))
        joined[_key(segment.end)].add(_key(segment.start))
    wanted = (round(target[0], 6), round(target[1], 6))
    reached = {(round(source[0], 6), round(source[1], 6))}
    frontier = list(reached)
    while frontier:
        for neighbour in joined[frontier.pop()] - reached:
            reached.add(neighbour)
            frontier.append(neighbour)
    return wanted in reached


def _turns_deg(network: TrenchNetwork) -> list[float]:
    """The turn at every node a pipe runs on through, apart from the spurs to the source and heads."""
    turns: list[float] = []
    for pipe in network.pipes:
        around: dict[tuple[float, float], list[tuple[Point, bool]]] = defaultdict(list)
        for segment in pipe.segments:
            around[_key(segment.start)].append((segment.end, segment.is_lead))
            around[_key(segment.end)].append((segment.start, segment.is_lead))
        for node, neighbours in around.items():
            if len(neighbours) != 2 or any(lead for _, lead in neighbours):
                continue
            (first, _), (second, _) = neighbours
            arrive = math.atan2(node[1] - first.y, node[0] - first.x)
            leave = math.atan2(second.y - node[1], second.x - node[0])
            turn = abs(leave - arrive) % math.tau
            turns.append(math.degrees(min(turn, math.tau - turn)))
    return turns


def _pipes_per_cell(network: TrenchNetwork, cell_m: float = 0.5) -> dict[tuple[int, int], set[int]]:
    """Which zones' pipes pass through each cell, by sampling the segments every 5 cm."""
    carried: dict[tuple[int, int], set[int]] = defaultdict(set)
    for segment in network.segments:
        line = _line(segment)
        for step in range(int(line.length / 0.05) + 1):
            at = line.interpolate(min(step * 0.05, line.length))
            carried[(math.floor(at.x / cell_m), math.floor(at.y / cell_m))].update(segment.zones)
    return carried


# --- every head is reached -------------------------------------------------------------------------


def test_every_head_of_every_zone_is_joined_to_the_manifold() -> None:
    heads = [(8.25, 1.25), (8.25, 4.75), (6.75, 3.25), (9.25, 2.25), (5.25, 5.25), (7.75, 0.75)]
    network = _route(heads, [[0, 1, 2], [3, 4, 5]])
    for zone, indices in ((1, [0, 1, 2]), (2, [3, 4, 5])):
        for index in indices:
            assert _reaches(network, zone, heads[index], (0.25, 3.25))
    assert network.unconnected == ()


def test_a_zone_with_no_heads_has_an_empty_pipe() -> None:
    network = _route([(8.25, 3.25)], [[0], []])
    assert pipe_of(network, 2).segments == ()
    assert pipe_of(network, 2).fittings == Fittings()


# --- obstacles -------------------------------------------------------------------------------------


def test_no_trench_touches_a_building_or_comes_within_the_clearance() -> None:
    house = box(4.0, 1.0, 6.0, 5.0)
    heads = [(8.25, 1.25), (8.25, 4.75), (8.25, 3.25)]
    network = _route(heads, [[0, 1], [2]], _garden(buildings=[house]))
    assert network.segments
    for segment in network.segments:
        assert not _line(segment).intersects(house)
        if not segment.is_lead:
            assert _line(segment).distance(house) >= CLEARANCE_M - 1e-6


def test_hardscape_is_crossed_when_the_way_round_is_much_longer() -> None:
    drive = box(4.0, 0.0, 5.0, 6.0)
    network = _route([(8.25, 3.25)], [[0]], _garden(hardscape=[drive]))
    assert network.unconnected == ()
    assert any(segment.crosses_hardscape for segment in network.segments)


def test_hardscape_is_avoided_when_the_way_round_is_short() -> None:
    patch = box(4.0, 3.5, 5.0, 6.0)
    network = _route(
        [(8.25, 4.25)], [[0]], _garden(hardscape=[patch]), source=(0.25, 4.25), turn_45_cost_m=0.0, turn_90_cost_m=0.0
    )
    assert not any(segment.crosses_hardscape for segment in network.segments)


def test_beds_dig_like_lawn() -> None:
    bed = box(4.0, 0.0, 5.0, 6.0)
    network = _route([(8.25, 3.25)], [[0]], _garden(beds=[bed]))
    assert trench_length_m(network) == pytest.approx(8.0, abs=0.05)


def test_a_head_walled_off_by_buildings_is_reported_by_name() -> None:
    courtyard = Polygon(box(6.0, 1.0, 9.0, 5.0).exterior.coords, [box(7.0, 2.0, 8.0, 4.0).exterior.coords])
    network = _route([(7.5, 3.0), (3.25, 3.25)], [[0, 1]], _garden(buildings=[courtyard]))
    assert [(head.zone_number, head.head_index) for head in network.unconnected] == [(1, 0)]
    assert _reaches(network, 1, (3.25, 3.25), (0.25, 3.25))
    assert pipe_of(network, 1).fittings.connectors == 1


def test_a_source_walled_in_leaves_every_head_unconnected() -> None:
    courtyard = Polygon(box(0.0, 1.0, 3.0, 5.0).exterior.coords, [box(1.0, 2.0, 2.0, 4.0).exterior.coords])
    network = _route([(8.25, 3.25), (8.25, 1.25)], [[0], [1]], _garden(buildings=[courtyard]), source=(1.5, 3.0))
    assert sorted((head.zone_number, head.head_index) for head in network.unconnected) == [(1, 0), (2, 1)]
    assert network.segments == ()


# --- the shape of the trenches -----------------------------------------------------------------------


def test_no_trench_doubles_back() -> None:
    wall = box(4.0, 0.0, 5.0, 4.5)
    heads = [(8.25, 0.75), (2.25, 0.75), (8.25, 5.25), (6.25, 5.75)]
    network = _route(heads, [[0, 1], [2, 3]], _garden(buildings=[wall]))
    assert network.unconnected == ()
    assert all(turn <= 90.0 + 1e-6 for turn in _turns_deg(network))


def test_a_branch_leaving_a_trench_at_a_tee_is_not_charged_as_a_turn() -> None:
    heads = [(8.25, 0.75), (8.25, 3.25), (8.25, 5.75)]
    network = _route(heads, [[0, 1, 2]], turn_90_cost_m=3.0)
    assert trench_length_m(network) == pytest.approx(8.0 + 2.5 + 2.5, abs=0.05)
    assert pipe_of(network, 1).fittings == Fittings(tees=1, elbows=0, connectors=3)


def test_a_corner_the_garden_forces_turns_the_pipe_a_quarter_turn_in_elbows() -> None:
    parcel = Polygon([(0, 0), (10, 0), (10, 2), (2, 2), (2, 8), (0, 8)])
    network = _route([(1.25, 7.25)], [[0]], Garden(parcel=parcel), source=(9.25, 1.25))
    assert network.unconnected == ()
    fittings = pipe_of(network, 1).fittings
    # One sharp turn, which takes an elbow, or two gentle ones where that digs less, the pipe bent there.
    assert fittings.tees == 0
    assert fittings.elbows == sum(turn > 67.5 for turn in _turns_deg(network))
    assert sum(_turns_deg(network)) == pytest.approx(90.0, abs=15.0)
    assert all(_line(segment).within(parcel) for segment in network.segments)


def _turning_pipe(turn_deg: float) -> list[TrenchSegment]:
    """A pipe from the manifold at the origin: a spur, a trench that turns by ``turn_deg`` halfway, a spur to a head."""
    bend = Point(3.0, 0.0)
    end = Point(bend.x + 2.0 * math.cos(math.radians(turn_deg)), 2.0 * math.sin(math.radians(turn_deg)))
    head = Point(end.x + 0.5 * math.cos(math.radians(turn_deg)), end.y + 0.5 * math.sin(math.radians(turn_deg)))
    return [
        TrenchSegment(Point(0.0, 0.0), Point(1.0, 0.0), (1,), is_lead=True),
        TrenchSegment(Point(1.0, 0.0), bend, (1,)),
        TrenchSegment(bend, end, (1,)),
        TrenchSegment(end, head, (1,), is_lead=True),
    ]


@pytest.mark.parametrize("turn_deg", [22.5, 45.0, 67.5])
def test_a_gentle_turn_is_the_pipe_bent_and_takes_no_fitting(turn_deg: float) -> None:
    assert fittings_of(_turning_pipe(turn_deg), Point(0.0, 0.0), 1) == Fittings(connectors=1)


@pytest.mark.parametrize("turn_deg", [70.0, 90.0])
def test_a_sharp_turn_takes_a_90_degree_elbow(turn_deg: float) -> None:
    assert fittings_of(_turning_pipe(turn_deg), Point(0.0, 0.0), 1) == Fittings(elbows=1, connectors=1)


# --- sharing trenches --------------------------------------------------------------------------------


def test_zones_that_run_the_same_way_share_a_trench() -> None:
    heads = [(9.25, 1.25), (9.25, 4.75)]
    shared = _route(heads, [[0], [1]])
    alone = _route(heads, [[0], [1]], trench_discount=1.0)
    assert trench_length_m(shared) < trench_length_m(alone) - 2.0
    assert any(segment.zones == (1, 2) and segment.length_m > 5.0 for segment in shared.segments)


# --- how many pipes a trench carries ------------------------------------------------------------------


def test_the_fourth_zone_digs_its_own_trench_when_there_is_room() -> None:
    heads = [(9.25, 1.75), (9.25, 2.75), (9.25, 3.75), (9.25, 4.75)]
    network = _route(heads, [[0], [1], [2], [3]], source=(0.25, 3.25))
    assert network.over_capacity == ()
    manifold = Point(0.25, 3.25)
    for (column, row), zones in _pipes_per_cell(network).items():
        centre = Point((column + 0.5) * 0.5, (row + 0.5) * 0.5)
        if centre.distance_to(manifold) > 1.0 + 0.5:
            assert len(zones) <= 3


def test_a_passage_too_narrow_to_split_still_carries_the_zone_and_warns() -> None:
    walls = [box(5.0, 0.0, 7.0, 2.0), box(5.0, 3.5, 7.0, 6.0)]
    heads = [(9.25, 1.25), (9.25, 2.25), (9.25, 3.25), (9.25, 4.25)]
    network = _route(heads, [[0], [1], [2], [3]], _garden(12.0, 6.0, buildings=walls), source=(0.25, 2.75))
    assert network.unconnected == ()
    for zone, head in enumerate(heads, 1):
        assert _reaches(network, zone, head, (0.25, 2.75))
    assert network.over_capacity
    assert all(warning.pipes == 4 and len(warning.segment.zones) == 4 for warning in network.over_capacity)


def test_the_limit_is_waived_at_the_manifold() -> None:
    heads = [(2.25, 1.25), (2.25, 2.25), (2.25, 3.25), (2.25, 4.25), (2.25, 5.25)]
    network = _route(heads, [[0], [1], [2], [3], [4]], source=(0.25, 3.25), manifold_radius_m=1.0)
    assert network.unconnected == ()
    assert network.over_capacity == ()
    assert max(len(zones) for zones in _pipes_per_cell(network).values()) == 5


# --- determinism and parameters ------------------------------------------------------------------------


def test_zones_are_routed_in_the_same_way_in_whatever_order_they_are_given() -> None:
    heads = [(8.25, 1.25), (8.25, 4.75), (2.25, 5.25), (7.25, 3.25), (9.25, 5.25), (5.25, 0.75)]
    placements = [_head(x, y) for x, y in heads]
    zones = _zones([0, 1, 2], [3, 4], [5])
    garden, source = _garden(buildings=[box(4.0, 1.0, 6.0, 4.0)]), Point(0.25, 3.25)
    forward = route_pipes(placements, zones, garden, source)
    assert route_pipes(placements, list(reversed(zones)), garden, source) == forward


def test_a_source_against_a_wall_is_reached_across_the_clearance() -> None:
    house = box(4.0, 1.0, 6.0, 5.0)
    network = _route([(8.25, 3.25), (8.25, 1.25)], [[0], [1]], _garden(buildings=[house]), source=(3.9, 3.0))
    assert network.unconnected == ()
    assert any(segment.is_lead for segment in network.segments)
    assert not any(_line(segment).intersects(house) for segment in network.segments)


def _random_garden(seed: int) -> tuple[Garden, tuple[float, float], list[tuple[float, float]], list[list[int]]]:
    """A garden with a few obstacles, a source, and heads dealt among a few zones, all from the seed."""
    rng = random.Random(seed)
    width, height = rng.choice([8.0, 12.0]), rng.choice([6.0, 10.0])
    obstacles = []
    for _ in range(rng.randint(0, 4)):
        x, y = rng.uniform(0, width - 2), rng.uniform(0, height - 2)
        outline = box(x, y, x + rng.uniform(1, 4), y + rng.uniform(1, 4))
        category = rng.choice([ObstacleCategory.BUILDING, ObstacleCategory.BUILDING, ObstacleCategory.HARDSCAPE])
        obstacles.append(Obstacle(outline, category))
    garden = Garden(parcel=box(0, 0, width, height), obstacles=tuple(obstacles))
    heads = [(rng.uniform(0.3, width - 0.3), rng.uniform(0.3, height - 0.3)) for _ in range(rng.randint(3, 14))]
    zones: list[list[int]] = [[] for _ in range(rng.randint(1, 4))]
    for index in range(len(heads)):
        rng.choice(zones).append(index)
    return garden, (rng.uniform(0.2, width - 0.2), rng.uniform(0.2, height - 0.2)), heads, zones


@pytest.mark.parametrize("seed", range(6))
def test_the_hard_rules_hold_on_random_gardens(seed: int) -> None:
    garden, source, heads, zones = _random_garden(seed)
    network = _route(heads, zones, garden, source, pipes_per_trench=random.Random(seed).choice([1, 2, 3]))
    buildings = [obstacle.outline for obstacle in garden.obstacles if obstacle.category is ObstacleCategory.BUILDING]
    unconnected = {(head.zone_number, head.head_index) for head in network.unconnected}
    for number, indices in enumerate(zones, 1):
        for index in indices:
            assert (number, index) in unconnected or _reaches(network, number, heads[index], source)
    for segment in network.segments:
        assert _line(segment).within(garden.parcel.buffer(1e-6))
        for building in buildings:
            assert not _line(segment).intersects(building)
            if not segment.is_lead:
                assert _line(segment).distance(building) >= CLEARANCE_M - 1e-6
    assert all(turn <= 90.0 + 1e-6 for turn in _turns_deg(network))
