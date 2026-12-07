import math

import pytest
from shapely.geometry import Polygon, box

from sprinkler_placement.domain import Blocker, Configuration, Placement, Point, SprinklerType
from sprinkler_placement.evaluation import FindingKind, HeadFinding, evaluate
from sprinkler_placement.garden import Garden, Obstacle, ObstacleCategory

CIRCLE = SprinklerType("circle-3", 3.0, math.tau, cost=500)
QUARTER = SprinklerType("quarter-3", 3.0, math.pi / 2, cost=300)

# 14 m × 6 m, far from the origin like a real survey so the local frame is exercised.
ORIGIN_X, ORIGIN_Y = 500_000.0, 300_000.0
GARDEN = Garden(parcel=box(ORIGIN_X, ORIGIN_Y, ORIGIN_X + 14, ORIGIN_Y + 6))


def _head(x: float, y: float, sprinkler: SprinklerType = CIRCLE, orientation_rad: float = 0.0) -> Placement:
    return Placement(Configuration(sprinkler, orientation_rad), Point(ORIGIN_X + x, ORIGIN_Y + y))


class TestWatering:
    def test_a_lawn_with_no_heads_is_dry_throughout(self) -> None:
        result = evaluate(GARDEN, [], cell_size_m=1.0)

        assert result.dry_area_m2 == pytest.approx(84)
        assert result.once_area_m2 == 0
        assert result.cost == 0

    def test_counts_the_streams_reaching_each_cell(self) -> None:
        # Two full circles at the middle of the lawn, a metre apart: the cells under both get two streams.
        result = evaluate(GARDEN, [_head(3.5, 3.5), _head(4.5, 3.5)], cell_size_m=1.0)

        by_centre = {(cell.centre.x - ORIGIN_X, cell.centre.y - ORIGIN_Y): cell.streams for cell in result.lawn}
        assert by_centre[(3.5, 3.5)] == 2
        assert by_centre[(0.5, 0.5)] == 0

    def test_adds_up_what_the_heads_cost(self) -> None:
        result = evaluate(GARDEN, [_head(2, 3), _head(6, 3, QUARTER)], cell_size_m=1.0)

        assert result.cost == 800


class TestFindings:
    def test_a_head_with_a_partner_in_reach_has_no_findings(self) -> None:
        result = evaluate(GARDEN, [_head(3, 3), _head(6, 3)], cell_size_m=1.0)

        assert result.findings == ()

    def test_a_head_without_a_partner_within_the_throw_is_named(self) -> None:
        # 7 m apart, throw 3 m.
        result = evaluate(GARDEN, [_head(3, 3), _head(10, 3)], cell_size_m=1.0)

        assert result.findings == (
            HeadFinding(0, FindingKind.NO_PARTNER),
            HeadFinding(1, FindingKind.NO_PARTNER),
        )

    def test_a_head_alone_on_its_lawn_piece_needs_no_partner(self) -> None:
        result = evaluate(GARDEN, [_head(5, 3)], cell_size_m=1.0)

        assert result.findings == ()

    def test_two_heads_closer_than_half_a_throw_are_a_crowded_pair_named_from_each_side(self) -> None:
        result = evaluate(GARDEN, [_head(4, 3), _head(5, 3)], cell_size_m=1.0)

        assert result.findings == (
            HeadFinding(0, FindingKind.CROWDED, other=1),
            HeadFinding(1, FindingKind.CROWDED, other=0),
        )

    def test_a_stream_crossing_the_lawn_outline_names_the_blocker(self) -> None:
        # A full circle of 3 m one metre from the parcel's left edge.
        result = evaluate(GARDEN, [_head(1, 3), _head(4, 3)], cell_size_m=1.0)

        assert result.findings == (HeadFinding(0, FindingKind.WETS_BLOCKER, blockers=(Blocker.PARCEL_EDGE,)),)

    def test_every_blocker_a_stream_crosses_is_named(self) -> None:
        garden = Garden(
            parcel=GARDEN.parcel,
            obstacles=(Obstacle(box(ORIGIN_X + 3.5, ORIGIN_Y + 2, ORIGIN_X + 5, ORIGIN_Y + 4), ObstacleCategory.BED),),
        )

        result = evaluate(garden, [_head(2, 5)], cell_size_m=1.0)

        crossing = [finding for finding in result.findings if finding.kind is FindingKind.WETS_BLOCKER]
        assert [finding.blockers for finding in crossing] == [(Blocker.PARCEL_EDGE, Blocker.BED)]

class TestWhatTheRoundingOfAStoredHeadDoesNotBreak:
    """A plan keeps positions to the millimetre and angles to a tenth of a degree, so a head that stood
    exactly on a rule when it was placed may be a hair off it when judged again."""

    def test_a_stream_flush_along_the_outline_may_be_turned_a_twentieth_of_a_degree_into_it(self) -> None:
        # A half circle along the bottom edge, its flank on the edge, turned a hair towards it.
        turned = _head(7, 0, SprinklerType("half-3", 3.0, math.pi, cost=400), math.pi / 2 - math.radians(0.05))

        result = evaluate(GARDEN, [turned, _head(10, 3)], cell_size_m=1.0)

        assert [f for f in result.findings if f.kind is FindingKind.WETS_BLOCKER and f.head == 0] == []

    def test_partners_a_millimetre_and_a_half_out_of_reach_are_still_partners(self) -> None:
        result = evaluate(GARDEN, [_head(4, 3), _head(7.0015, 3)], cell_size_m=1.0)

        assert result.findings == ()

    def test_heads_a_millimetre_and_a_half_inside_minimum_separation_are_not_crowded(self) -> None:
        # Minimum separation is half the throw: 1.5 m.
        result = evaluate(GARDEN, [_head(4, 3), _head(5.4985, 3)], cell_size_m=1.0)

        assert [f for f in result.findings if f.kind is FindingKind.CROWDED] == []


class TestTheCornerHeadOfANarrowCorner:
    """A head on a corner a few degrees narrower than its nozzle's narrowest arc is no finding, and the
    area its stream crosses beyond the outline is reported."""

    NINETY = SprinklerType(
        "ninety", 7.0, math.pi / 2, cost=10, sku="ninety", family="rotor", pressure_bar=3.0,
        arc_max_rad=math.pi,
    )

    @staticmethod
    def _corner_at(degrees: float, side: float = 12.0) -> Garden:
        turn = math.radians(degrees)
        return Garden(
            Polygon([(0, 0), (side, 0), (side, side), (side * math.cos(turn), side * math.sin(turn))]), ()
        )

    def _head(self, corner_deg: float, aim_deg: float | None = None, at: Point = Point(0.0, 0.0)) -> Placement:
        aim = corner_deg / 2 if aim_deg is None else aim_deg
        return Placement(Configuration(self.NINETY, math.radians(aim)), at)

    def test_the_head_is_no_finding_and_its_area_beyond_the_outline_is_reported(self) -> None:
        result = evaluate(self._corner_at(87.3), [self._head(87.3)], cell_size_m=0.5)

        assert [f for f in result.findings if f.kind is FindingKind.WETS_BLOCKER] == []
        assert result.beyond_outline_area_m2 == pytest.approx(0.5 * 7.0**2 * math.radians(2.7))

    def test_the_head_survives_the_rounding_a_plan_stores(self) -> None:
        rounded = self._head(87.3, aim_deg=round(87.3 / 2, 1), at=Point(0.001, -0.001))

        result = evaluate(self._corner_at(87.3), [rounded], cell_size_m=0.5)

        assert [f for f in result.findings if f.kind is FindingKind.WETS_BLOCKER] == []

    def test_a_misaimed_head_is_still_found_wetting_and_a_right_angle_has_nothing_beyond(self) -> None:
        misaimed = evaluate(self._corner_at(87.3), [self._head(87.3, aim_deg=87.3 / 2 + 1.0)], cell_size_m=0.5)
        right = evaluate(self._corner_at(90.0), [self._head(90.0)], cell_size_m=0.5)

        assert [f for f in misaimed.findings if f.kind is FindingKind.WETS_BLOCKER]
        assert right.beyond_outline_area_m2 == 0.0
