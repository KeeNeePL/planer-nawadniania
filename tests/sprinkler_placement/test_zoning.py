"""Zoning cuts the heads of each operating point into zones within the supply.

Every test hands zoning hand-built heads with stated flows and rates, and judges the zones
against the zoning rules with checks written apart from the stage: one operating point, matched
rates, the flow limit, and areas joined one to the next by seams.
"""

from __future__ import annotations

import math
from collections.abc import Sequence

import pytest
from shapely.geometry import Point as ShapelyPoint
from shapely.geometry import Polygon, box

from sprinkler_placement.catalog import DEFAULT_MANUFACTURER, SprinklerCatalog, offered
from sprinkler_placement.domain import (
    Area,
    Configuration,
    OperatingPoint,
    Placement,
    Point,
    SprinklerType,
)
from sprinkler_placement.garden import Garden
from sprinkler_placement.planner import PlacementPlanner
from sprinkler_placement.supply import SupplyLimits
from sprinkler_placement.zoning import (
    MATCHED_RATE_RATIO,
    Zone,
    heads_joined_by_seams,
    zone_heads,
)

# Zones draw 15 l/min at most, a head 7.5.
SUPPLY = SupplyLimits(flow_lpm=15, pressure_bar=3.0)
SOURCE = Point(-5.0, 0.0)


def _head(
    x: float,
    y: float,
    *,
    flow: float = 2.0,
    rate: float | None = 10.0,
    family: str = "f",
    bar: float = 2.5,
    throw: float = 3.0,
) -> Placement:
    sprinkler = SprinklerType(
        f"{family}@{bar}",
        throw,
        math.tau,
        cost=100,
        family=family,
        pressure_bar=bar,
        flow_lpm=flow,
        precip_square_mmh=rate,
    )
    return Placement(Configuration(sprinkler, 0.0), Point(x, y))


def _area(outline: Polygon, *, family: str = "f", bar: float = 2.5, piece: int = 1) -> Area:
    return Area(outline, piece, OperatingPoint(family, bar))


def _row(xs: Sequence[float], y: float = 1.0, **kwargs: float | str | None) -> list[Placement]:
    return [_head(x, y, **kwargs) for x in xs]  # type: ignore[arg-type]


def _members(zone: Zone, heads: Sequence[Placement]) -> list[Placement]:
    return [heads[index] for index in zone.head_indices]


def _flows(zones: Sequence[Zone]) -> list[float]:
    return sorted(round(zone.flow_lpm, 6) for zone in zones)


def _point(head: Placement) -> ShapelyPoint:
    return ShapelyPoint(head.point.x, head.point.y)


def _area_of(head: Placement, areas: Sequence[Area]) -> int:
    return min(range(len(areas)), key=lambda index: areas[index].outline.distance(_point(head)))


def _joined_by_seams(zone_areas: set[int], areas: Sequence[Area]) -> bool:
    """Whether the areas are linked one to the next along borders, not corners, within a piece."""
    if len(zone_areas) <= 1:
        return True
    reached = {min(zone_areas)}
    frontier = list(reached)
    while frontier:
        current = frontier.pop()
        for other in zone_areas - reached:
            first, second = areas[current], areas[other]
            if first.piece != second.piece:
                continue
            border = first.outline.boundary.intersection(second.outline.boundary)
            if border.length >= 0.5:
                reached.add(other)
                frontier.append(other)
    return reached == zone_areas


def _broken_rules(
    zones: Sequence[Zone], heads: Sequence[Placement], areas: Sequence[Area], limits: SupplyLimits = SUPPLY
) -> list[str]:
    """Return every zoning rule the zones break; empty when they keep all of them."""
    broken = []
    zoned = sorted(index for zone in zones for index in zone.head_indices)
    if zoned != list(range(len(heads))):
        broken.append("a head is in no zone or in several")
    for zone in zones:
        members = _members(zone, heads)
        label = f"zone {zone.number}"
        if len({(m.configuration.sprinkler_type.family, m.configuration.sprinkler_type.pressure_bar) for m in members}) > 1:
            broken.append(f"{label}: more than one operating point")
        rates = [m.configuration.sprinkler_type.precip_square_mmh for m in members]
        if all(rate is not None for rate in rates) and max(rates) > MATCHED_RATE_RATIO * min(rates) + 1e-9:  # type: ignore[type-var,operator]
            broken.append(f"{label}: rates spread more than {MATCHED_RATE_RATIO}x")
        flow = sum(m.configuration.sprinkler_type.flow_lpm or 0.0 for m in members)
        if flow > limits.zone_flow_lpm + 1e-9:
            broken.append(f"{label}: draws {flow} l/min")
        if not _joined_by_seams({_area_of(m, areas) for m in members}, areas):
            broken.append(f"{label}: areas not joined by seams")
    return broken


def _zone(heads: list[Placement], areas: list[Area], source: Point = SOURCE) -> tuple[Zone, ...]:
    return zone_heads(heads, areas, SUPPLY, source)


class TestTheFlowLimit:
    def test_heads_drawing_exactly_the_limit_are_one_zone(self) -> None:
        heads = _row([1, 3, 5, 7, 9, 11], flow=2.5)
        areas = [_area(box(0, 0, 12, 2))]

        zones = _zone(heads, areas)

        assert [zone.flow_lpm for zone in zones] == [pytest.approx(15.0)]
        assert _broken_rules(zones, heads, areas) == []

    def test_heads_drawing_over_the_limit_need_the_next_whole_number_of_zones(self) -> None:
        heads = _row([1, 3, 5, 7, 9, 11], flow=2.6)  # 15.6 l/min against 15
        areas = [_area(box(0, 0, 12, 2))]

        zones = _zone(heads, areas)

        assert len(zones) == 2
        assert _broken_rules(zones, heads, areas) == []

    def test_flows_that_do_not_divide_evenly_are_cut_to_the_smallest_largest_zone(self) -> None:
        # 21 l/min in seven equal heads: 12 + 9 beats 15 + 6.
        heads = _row([1, 3, 5, 7, 9, 11, 13], flow=3.0)
        areas = [_area(box(0, 0, 14, 2))]

        zones = _zone(heads, areas)

        assert _flows(zones) == [pytest.approx(9.0), pytest.approx(12.0)]
        assert _broken_rules(zones, heads, areas) == []

    def test_flows_are_made_even_among_the_cuts_that_keep_the_largest_zone_smallest(self) -> None:
        # 31 l/min in seven heads, three zones, none over 12. 12 + 8 + 11 is evener than 12 + 12 + 7.
        flows = [4, 4, 4, 4, 4, 4, 7]
        heads = [_head(1 + 2 * n, 1.0, flow=flow) for n, flow in enumerate(flows)]

        zones = _zone(heads, [_area(box(0, 0, 14, 2))])

        assert _flows(zones) == [pytest.approx(8.0), pytest.approx(11.0), pytest.approx(12.0)]

    def test_a_head_drawing_more_than_the_limit_stands_alone_rather_than_vanishing(self) -> None:
        heads = [_head(1, 1, flow=20.0), *_row([3, 5], flow=2.0)]

        zones = _zone(heads, [_area(box(0, 0, 6, 2))])

        assert sorted(zone.head_indices for zone in zones) == [(0,), (1, 2)]

class TestOneOperatingPointPerZone:
    def test_heads_of_two_families_never_share_a_zone(self) -> None:
        heads = [_head(0.5 + n, 1.0, family="ab"[n % 2]) for n in range(12)]
        areas = [_area(box(0, 0, 12, 2))]

        zones = _zone(heads, areas)

        assert len(zones) == 2
        assert {zone.operating_point.family for zone in zones} == {"a", "b"}
        assert _broken_rules(zones, heads, areas) == []

    def test_heads_of_one_family_at_two_pressures_never_share_a_zone(self) -> None:
        heads = [*_row([1, 3, 5], bar=2.5), *_row([7, 9, 11], bar=3.0)]

        zones = _zone(heads, [_area(box(0, 0, 12, 2))])

        assert sorted((zone.operating_point.pressure_bar, zone.head_indices) for zone in zones) == [
            (2.5, (0, 1, 2)),
            (3.0, (3, 4, 5)),
        ]

class TestAreasJoinedBySeams:
    def test_areas_sharing_a_border_share_a_zone(self) -> None:
        heads = [*_row([1, 3, 5, 7, 9], flow=1.4), *_row([11, 13, 15, 17, 19], flow=1.4)]
        areas = [_area(box(0, 0, 10, 4)), _area(box(10, 0, 20, 4))]

        zones = _zone(heads, areas)

        assert len(zones) == 1
        assert _broken_rules(zones, heads, areas) == []

    def test_areas_a_little_apart_do_not_share_one_though_their_heads_reach(self) -> None:
        heads = [*_row([1, 3, 5, 7, 9], flow=1.4), *_row([11, 13, 15, 17, 19], flow=1.4)]
        areas = [_area(box(0, 0, 10, 4)), _area(box(10.5, 0, 20.5, 4))]

        zones = _zone(heads, areas)

        assert len(zones) == 2
        assert _broken_rules(zones, heads, areas) == []

    def test_areas_touching_at_a_corner_are_not_joined(self) -> None:
        heads = [*_row([7, 8.5, 9.5], y=3.0), *_row([10.5, 11.5, 13], y=5.0)]
        areas = [_area(box(0, 0, 10, 4)), _area(box(10, 4, 20, 8))]

        zones = _zone(heads, areas)

        assert len(zones) == 2

    def test_lawn_pieces_never_share_a_zone(self) -> None:
        heads = [*_row([1, 3, 5], flow=1.0), *_row([7, 9, 11], flow=1.0)]
        areas = [_area(box(0, 0, 6, 4), piece=1), _area(box(6, 0, 12, 4), piece=2)]

        zones = _zone(heads, areas)

        assert len(zones) == 2

    def test_areas_of_other_operating_points_between_two_do_not_join_them(self) -> None:
        heads = [*_row([1, 3, 5], family="a"), *_row([7, 9, 11], family="b"), *_row([13, 15, 17], family="a")]
        areas = [
            _area(box(0, 0, 6, 4), family="a"),
            _area(box(6, 0, 12, 4), family="b"),
            _area(box(12, 0, 18, 4), family="a"),
        ]

        zones = _zone(heads, areas)

        assert len(zones) == 3
        assert _broken_rules(zones, heads, areas) == []


class TestAreasOfOneZone:
    def test_heads_of_two_joined_areas_out_of_each_others_reach_share_a_zone(self) -> None:
        heads = [*_row([1, 3], flow=1.0), *_row([17, 19], flow=1.0)]
        areas = [_area(box(0, 0, 10, 4)), _area(box(10, 0, 20, 4))]

        zones = _zone(heads, areas)

        assert [zone.head_indices for zone in zones] == [(0, 1, 2, 3)]

    def test_a_run_may_not_leave_out_the_area_that_joins_the_two_it_holds(self) -> None:
        # Walked from the west: the west area, the middle one, then the east. The middle one's heads
        # have a rate of their own, so the low-rate class holds west and east heads only, and a zone of
        # those would not be joined by seams.
        heads = [*_row([1, 3], flow=1.0), *_row([11, 13], flow=1.0, rate=30.0), *_row([21, 23], flow=1.0)]
        areas = [_area(box(0, 0, 10, 4)), _area(box(10, 0, 20, 4)), _area(box(20, 0, 30, 4))]

        zones = _zone(heads, areas)

        assert sorted(zone.head_indices for zone in zones) == [(0, 1), (2, 3), (4, 5)]
        assert _broken_rules(zones, heads, areas) == []


class TestMatchedPrecipitation:
    def test_rates_exactly_one_and_a_half_times_apart_share_a_zone(self) -> None:
        heads = [*_row([1, 3, 5], rate=10.0), *_row([7, 9, 11], rate=15.0)]

        assert len(_zone(heads, [_area(box(0, 0, 12, 2))])) == 1

    def test_a_spread_over_one_and_a_half_splits_the_zone(self) -> None:
        heads = [*_row([1, 3, 5], rate=10.0), *_row([7, 9, 11], rate=15.1)]
        areas = [_area(box(0, 0, 12, 2))]

        zones = _zone(heads, areas)

        assert len(zones) == 2
        assert _broken_rules(zones, heads, areas) == []

    def test_rates_in_one_class_stay_together_whatever_the_order_of_the_walk(self) -> None:
        # Close pairs 10/20 side by side: each class is a row of its own.
        low = [_head(1 + 2 * n, 1.0, rate=10.0) for n in range(4)]
        high = [_head(1 + 2 * n, 2.5, rate=20.0) for n in range(4)]
        areas = [_area(box(0, 0, 9, 3.5))]

        zones = _zone(low + high, areas)

        assert len(zones) == 2
        assert sorted(zone.head_indices for zone in zones) == [(0, 1, 2, 3), (4, 5, 6, 7)]

class TestTheStrips:
    def test_a_block_of_heads_is_cut_into_blocks_not_into_rows_across_it(self) -> None:
        # Two rows of four, 24 l/min: two zones. Cut along the long way each takes one row of
        # four, a thin strip; strips cross the block, so each zone is a half of it.
        heads = [_head(1 + 2 * column, 1 + 2 * row, flow=3.0) for column in range(4) for row in range(2)]
        areas = [_area(box(0, 0, 8, 4))]

        zones = _zone(heads, areas)

        halves = sorted(sorted(round(head.point.x) for head in _members(zone, heads)) for zone in zones)
        assert halves == [[1, 1, 3, 3], [5, 5, 7, 7]]

    def test_the_long_axis_of_a_rotated_area_is_followed(self) -> None:
        # A long strip at 45 degrees, heads every 2 m along it, 3 l/min each: three zones of
        # consecutive heads, none leaping over the others.
        heads = [_head(1 + 1.4142 * n, 1 + 1.4142 * n, flow=3.0, throw=3.0) for n in range(12)]
        strip = Polygon([(0, 0.5), (0.5, 0), (17.5, 16.5), (17, 17)])
        areas = [_area(strip)]

        zones = _zone(heads, areas)

        assert len(zones) == 3
        assert sorted(zone.head_indices for zone in zones) == [(0, 1, 2, 3), (4, 5, 6, 7), (8, 9, 10, 11)]

    def test_the_second_area_of_a_chain_is_walked_away_from_the_seam_it_was_entered_by(self) -> None:
        # Walked from its far end the second area would put its last heads beside the first area's,
        # and a cut into two could not keep the areas of both zones joined by seams.
        heads = [*_row([1, 3, 5], flow=3.0), *_row([17, 15, 13, 11, 9, 7], flow=3.0)]
        areas = [_area(box(0, 0, 6, 2)), _area(box(6, 0, 18, 2))]

        zones = _zone(heads, areas)

        assert len(zones) == 2
        assert _broken_rules(zones, heads, areas) == []
        for zone in zones:
            xs = sorted(head.point.x for head in _members(zone, heads))
            assert xs == [xs[0] + 2 * n for n in range(len(xs))]


    def test_the_first_area_is_walked_towards_its_seam_and_the_next_away_from_it(self) -> None:
        # A tall area stands on a wide one, and zoning starts at the tall one. Walked towards the seam,
        # its last two heads join the wide area's three in one zone: 30 l/min, two zones. Walked the
        # other way the tall area's near end would be cut off from the wide one by a jump.
        tall = [_head(2, y, flow=3.0, throw=4.0) for y in range(12, 26, 2)]
        wide = [_head(x, 9, flow=3.0, throw=4.0) for x in (1, 3, 5)]
        areas = [_area(box(0, 10, 4, 26)), _area(box(0, 0, 10, 10))]

        zones = _zone(tall + wide, areas)

        assert len(zones) == 2
        assert _broken_rules(zones, tall + wide, areas) == []


class TestTheNeighbourWalk:
    """Within an area the walk steps from head to head as a lateral pipe would."""

    def test_a_jump_inside_an_area_is_no_cut_where_the_flow_lets_the_zone_go_on(self) -> None:
        heads = _row([1, 3, 13, 15], flow=2.0)
        areas = [_area(box(0, 0, 16, 2))]

        zones = _zone(heads, areas)

        assert [zone.head_indices for zone in zones] == [(0, 1, 2, 3)]

    def test_heads_of_several_throws_are_walked_as_neighbours_not_across_the_area(self) -> None:
        # Seven heads, 21 l/min, two zones of at most 15. Columns half the smallest throw wide held one
        # or two heads each and crossed the area between the large heads at its two edges, cutting
        # the layout into four; walked as neighbours the large heads stand together and it is two.
        throws = {(1, 1): 6.0, (1, 7): 3.0, (3, 1): 3.0, (3, 7): 3.0, (5, 7): 3.0, (7, 1): 6.0, (7, 7): 6.0}
        heads = [_head(x, y, flow=3.0, throw=throw) for (x, y), throw in throws.items()]
        areas = [_area(box(0, 0, 18, 10))]

        zones = _zone(heads, areas)

        assert len(zones) == 2
        assert _broken_rules(zones, heads, areas) == []


class TestABranchingChain:
    """A plus of four areas around a middle one: the walk leaves the middle one by three ways.

    A hundred heads of 3.5 l/min, four to a zone: a cut every fourth head would straddle the jump
    from one arm to the next.
    """

    @staticmethod
    def _plus() -> tuple[list[Placement], list[Area]]:
        arms = {
            "middle": box(10, 0, 20, 10),
            "west": box(0, 0, 10, 10),
            "east": box(20, 0, 30, 10),
            "north": box(10, 10, 20, 20),
        }
        areas = [_area(outline) for outline in arms.values()]
        heads = [
            _head(x, y, flow=3.5)
            for outline in arms.values()
            for x in range(int(outline.bounds[0]) + 1, int(outline.bounds[2]), 2)
            for y in range(int(outline.bounds[1]) + 1, int(outline.bounds[3]), 2)
        ]
        return heads, areas

    def test_every_zone_keeps_its_areas_joined_by_seams_where_the_walk_backtracks(self) -> None:
        heads, areas = self._plus()

        zones = _zone(heads, areas)

        assert _broken_rules(zones, heads, areas) == []

    def test_the_zones_are_few_for_the_flow(self) -> None:
        heads, areas = self._plus()
        flow = sum(head.configuration.sprinkler_type.flow_lpm or 0 for head in heads)

        zones = _zone(heads, areas)

        assert len(zones) <= math.ceil(flow / SUPPLY.zone_flow_lpm) + len(areas)  # at worst one cut per area


class TestNumbering:
    def test_zones_are_numbered_from_the_source_outward(self) -> None:
        # Three far-apart sets of heads, listed far one first.
        heads = [*_row([41, 43], flow=1.0), *_row([21, 23], flow=1.0), *_row([1, 3], flow=1.0)]
        areas = [_area(box(40, 0, 45, 2)), _area(box(20, 0, 25, 2)), _area(box(0, 0, 5, 2))]

        zones = _zone(heads, areas, source=Point(-5.0, 1.0))

        assert [zone.number for zone in zones] == [1, 2, 3]
        assert [zone.head_indices for zone in zones] == [(4, 5), (2, 3), (0, 1)]

    def test_the_source_decides_which_end_is_first(self) -> None:
        heads = [*_row([1, 3], flow=1.0), *_row([41, 43], flow=1.0)]
        areas = [_area(box(0, 0, 5, 2)), _area(box(40, 0, 45, 2))]

        zones = _zone(heads, areas, source=Point(50.0, 1.0))

        assert [zone.head_indices for zone in zones] == [(2, 3), (0, 1)]

class TestTheStageLeavesTheHeadsAlone:
    def test_without_heads_there_are_no_zones(self) -> None:
        assert _zone([], [_area(box(0, 0, 6, 2))]) == ()

    def test_heads_without_areas_are_zoned_as_if_they_stood_in_one(self) -> None:
        heads = _row([1, 3, 5, 7, 9, 11, 13], flow=3.0)

        zones = _zone(heads, [])

        assert len(zones) == 2
        assert _broken_rules(zones, heads, [_area(box(0, 0, 14, 2))]) == []

    def test_a_head_on_the_seam_joins_the_area_of_its_own_operating_point(self) -> None:
        # A head at a shared corner stands in both areas; it counts for the one it matches.
        heads = [*_row([1, 3, 5], family="a"), _head(6, 1, family="b"), *_row([8, 10], family="b")]
        areas = [_area(box(0, 0, 6, 2), family="a"), _area(box(6, 0, 12, 2), family="b")]

        zones = _zone(heads, areas)

        assert sorted(zone.head_indices for zone in zones) == [(0, 1, 2), (3, 4, 5)]
        assert _broken_rules(zones, heads, areas) == []


class TestHeadsJoinedBySeams:
    """The public question the plan check asks of a zone an owner edited: do its heads stand on areas joined by seams?"""

    @staticmethod
    def _joined(heads: Sequence[Placement], areas: Sequence[Area]) -> bool:
        return heads_joined_by_seams([(head.point, head.configuration.sprinkler_type.operating_point) for head in heads], areas)

    def test_heads_of_areas_sharing_a_border_are_joined(self) -> None:
        areas = [_area(box(0, 0, 10, 4)), _area(box(10, 0, 20, 4))]

        assert self._joined([*_row([1]), *_row([19])], areas)

    def test_areas_a_little_apart_are_not_joined(self) -> None:
        areas = [_area(box(0, 0, 10, 4)), _area(box(10.5, 0, 20.5, 4))]

        assert not self._joined([*_row([1]), *_row([19])], areas)

    def test_heads_joined_only_through_an_area_none_of_them_stands_on_are_not_joined(self) -> None:
        # The way zoning reads it: the areas between are not the zone's, so they do not carry the pipe.
        areas = [_area(box(0, 0, 6, 4)), _area(box(6, 0, 12, 4)), _area(box(12, 0, 18, 4))]

        assert not self._joined([*_row([1]), *_row([17])], areas)

    def test_a_head_on_a_seam_stands_in_the_area_of_its_operating_point(self) -> None:
        # The head stands equally near both areas. It belongs to the one of its own operating point, as it
        # does for zoning, so it is joined to the head of that area's neighbour but not to a head across a gap.
        areas = [_area(box(0, 0, 10, 4), family="a"), _area(box(10, 0, 20, 4), family="b"), _area(box(20.5, 0, 30, 4), family="b")]
        on_the_seam = _head(10, 2, family="b")

        assert self._joined([on_the_seam, _head(15, 2, family="b")], areas)
        assert not self._joined([on_the_seam, _head(25, 2, family="b")], areas)
        assert self._joined([_head(10, 2, family="a"), _head(5, 2, family="a")], areas)

    def test_without_areas_nothing_is_to_judge(self) -> None:
        assert self._joined([*_row([1]), *_row([100])], [])


class TestTheZonesOfAPlan:
    """Zoning what the placement planner really lays out: every zone keeps the rules."""

    # An L of two legs 8 m wide, so that the areas have seams to join.
    L_SHAPE = Polygon([(0, 0), (20, 0), (20, 8), (8, 8), (8, 18), (0, 18)])

    @pytest.mark.parametrize("flow_lpm", [20])
    def test_every_zone_keeps_all_the_rules(self, flow_lpm: int) -> None:
        limits = SupplyLimits(flow_lpm=flow_lpm, pressure_bar=3.0)
        catalog = offered(SprinklerCatalog().load(DEFAULT_MANUFACTURER))
        solution = PlacementPlanner(cell_size_m=1.0).plan(
            Garden(self.L_SHAPE, ()), catalog, supply=limits
        )

        zones = zone_heads(solution.placements, solution.areas, limits, Point(0.0, 0.0))

        assert solution.placements
        assert _broken_rules(zones, solution.placements, solution.areas, limits) == []
        for zone in zones:
            assert heads_joined_by_seams(
                [
                    (
                        solution.placements[index].point,
                        solution.placements[index].configuration.sprinkler_type.operating_point,
                    )
                    for index in zone.head_indices
                ],
                solution.areas,
            )
