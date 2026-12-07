import math

import numpy as np
import pytest
from numpy.typing import NDArray
from shapely.affinity import rotate
from shapely.geometry import Point as ShapelyPoint
from shapely.geometry import Polygon, box

from sprinkler_placement.domain import (
    CORNER_ARC_ALLOWANCE_RAD,
    Blocker,
    Point,
    SprinklerType,
)
from sprinkler_placement.garden import Garden, Obstacle, ObstacleCategory
from sprinkler_placement.legality import StreamLegality

QUARTER = SprinklerType("quarter-1.5", 1.5, math.pi / 2, cost=4)
THREE_QUARTERS = SprinklerType("three-quarters-1.5", 1.5, 3 * math.pi / 2, cost=4)
FULL = SprinklerType("full-1.5", 1.5, math.tau, cost=4)
# A bed one metre square; the head stands a metre to the left of its lower-left corner.
BED = box(4, 2, 5, 3)
HEAD = Point(3.0, 2.0)
# One centimetre across a 1.5 m throw.
ONE_CENTIMETRE = math.degrees(0.01 / 1.5)


def _legality(category: ObstacleCategory = ObstacleCategory.BED) -> StreamLegality:
    return StreamLegality(Garden(box(0, 0, 8, 6), (Obstacle(BED, category),)))


def _point(x: float, y: float) -> ShapelyPoint:
    return ShapelyPoint(x, y)


def _orientations(*degrees: float) -> NDArray[np.float64]:
    return np.radians(np.array(degrees, dtype=np.float64))


class TestWhichStreamsAreLegal:
    def test_a_stream_resting_on_an_obstacle_border_is_legal(self) -> None:
        # Facing -45°, the upper flank runs along the bed's lower border.
        verdict = _legality().judge(HEAD, QUARTER, _orientations(-45))

        assert verdict.legal.tolist() == [True]

    def test_a_stream_turned_into_an_obstacle_is_illegal(self) -> None:
        verdict = _legality().judge(HEAD, QUARTER, _orientations(-45, -44, 135))

        assert verdict.legal.tolist() == [True, False, True]

    def test_a_stream_reaching_only_an_obstacle_corner_is_judged_by_the_corner(self) -> None:
        touching = SprinklerType("full-1", 1.0, math.tau, cost=4)
        entering = SprinklerType("full-1.05", 1.05, math.tau, cost=4)
        legality = _legality()

        assert legality.judge(HEAD, touching, _orientations(0)).legal.tolist() == [True]
        assert legality.judge(HEAD, entering, _orientations(0)).legal.tolist() == [False]

    def test_an_obstacle_wholly_inside_a_stream_is_illegal(self) -> None:
        # The bed touches neither flank nor the arc, so only its being inside tells.
        inside = StreamLegality(
            Garden(box(0, 0, 8, 6), (Obstacle(box(3.5, 1.9, 3.7, 2.1), ObstacleCategory.BED),))
        )

        assert inside.judge(HEAD, QUARTER, _orientations(0)).legal.tolist() == [False]
        assert inside.judge(HEAD, QUARTER, _orientations(180)).legal.tolist() == [True]

    def test_a_stream_may_not_start_off_the_lawn(self) -> None:
        # A head on the parcel edge, facing out, crosses no outline, yet wets the outside.
        legality = _legality()

        verdict = legality.judge(Point(0.0, 3.0), QUARTER, _orientations(180, 0))

        assert verdict.legal.tolist() == [False, True]
        assert verdict.wetted_blockers() == frozenset({Blocker.PARCEL_EDGE})


class TestDiagonalEdges:
    """A flank laid along an edge that follows no raster line."""

    def test_a_flank_along_the_parcel_edge_is_legal(self) -> None:
        # The parcel's lower-right edge runs along y = x; the lawn lies above it.
        legality = StreamLegality(Garden(Polygon([(0, 0), (10, 10), (0, 10)])))

        along = legality.judge(Point(4, 4), QUARTER, _orientations(90))
        across = legality.judge(Point(4, 4), QUARTER, _orientations(90 - ONE_CENTIMETRE))

        assert along.legal.tolist() == [True]
        assert across.legal.tolist() == [False]

    def test_the_arc_is_judged_exactly_not_as_a_polygon(self) -> None:
        # An edge 1.499 m from the head cuts a 1.5 m arc's bulge, which a coarse
        # polygon drawn inside the arc would miss.
        legality = StreamLegality(Garden(box(-5, -5, 5, 1.499)))

        verdict = legality.judge(Point(0, 0), QUARTER, _orientations(90))

        assert verdict.legal.tolist() == [False]


class TestEdgesAtAnyAngle:
    @pytest.mark.parametrize("angle_deg", [23.0, 89.9])
    def test_a_flank_along_an_edge_is_legal_and_one_centimetre_across_is_not(
        self, angle_deg: float
    ) -> None:
        # The lawn's lower edge, turned about the origin; the head stands mid-edge.
        garden = Garden(rotate(box(-5, 0, 5, 6), angle_deg, origin=(0, 0)))
        head = Point(*rotate(_point(0, 0), angle_deg, origin=(0, 0)).coords[0])
        along = math.radians(angle_deg)

        # Facing along the edge with the lawn on the left: a half circle.
        half = SprinklerType("half-1.5", 1.5, math.pi, cost=4)
        legal = StreamLegality(garden).judge(head, half, np.array([along + math.pi / 2]))
        turned = StreamLegality(garden).judge(
            head, half, np.array([along + math.pi / 2 - 0.01 / 1.5])
        )

        assert legal.legal.tolist() == [True]
        assert turned.legal.tolist() == [False]

class TestWideArcs:
    def test_judges_an_arc_wider_than_a_half_circle(self) -> None:
        # The bed lies at 0° to 45° from the head; facing west the stream spans 45° to 315°.
        legality = _legality()

        verdict = legality.judge(HEAD, THREE_QUARTERS, _orientations(180, 179, 181))

        assert verdict.legal.tolist() == [True, False, True]

class TestTheTrueLawn:
    def test_a_stream_may_not_wet_past_a_parcel_edge_off_the_raster(self) -> None:
        # The edge cuts through the middle of what a 0.5 m raster calls lawn.
        edge = Polygon([(0, 0), (8, 0), (8, 5.2), (0, 5.2)])
        legality = StreamLegality(Garden(edge))

        verdict = legality.judge(Point(4, 4.0), FULL, _orientations(0))

        assert verdict.legal.tolist() == [False]
        assert verdict.wetted_blockers() == frozenset({Blocker.PARCEL_EDGE})

class TestWhatAStreamWets:
    @pytest.mark.parametrize("category", list(ObstacleCategory))
    def test_every_obstacle_category_is_named_by_its_blocker(
        self, category: ObstacleCategory
    ) -> None:
        verdict = _legality(category).judge(HEAD, QUARTER, _orientations(0))

        assert verdict.wetted_blockers() == frozenset({category.blocker})


class TestWhichOutlineIsCrossed:
    """Ground beyond the lawn is named by the shape it belongs to."""

    # A 10 m parcel trimmed to a 4 m square in its middle: the fence is 3 m from the lawn.
    TRIMMED = Garden(box(0, 0, 10, 10), trimmed_parcel=box(3, 3, 7, 7))

    def test_a_stream_into_cut_away_ground_names_cut_away_ground(self) -> None:
        verdict = StreamLegality(self.TRIMMED).judge(Point(4, 5), QUARTER, _orientations(180))

        assert verdict.wetted_blockers() == frozenset({Blocker.CUT_AWAY_GROUND})

class TestTheCornerAllowance:
    """A head on the vertex of a corner narrower than its nozzle's narrowest arc, aimed along the bisector,
    is legal for a deficit of up to a few degrees; its stream crosses each edge by ``R sin(deficit / 2)``."""

    NINETY = SprinklerType(
        "ninety@90", 7.0, math.pi / 2, cost=10, sku="ninety", family="rotor", pressure_bar=3.0,
        arc_max_rad=math.pi,
    )

    @staticmethod
    def _corner_at(degrees: float, side: float = 12.0) -> Garden:
        """A quadrilateral whose corner at the origin opens ``degrees``."""
        turn = math.radians(degrees)
        return Garden(
            Polygon([(0, 0), (side, 0), (side, side), (side * math.cos(turn), side * math.sin(turn))]), ()
        )

    def _wets(self, corner_deg: float, at: Point = Point(0.0, 0.0), aim_deg: float | None = None) -> bool:
        aim = corner_deg / 2 if aim_deg is None else aim_deg
        verdict = StreamLegality(self._corner_at(corner_deg)).judge(
            at, self.NINETY, np.array([math.radians(aim)])
        )
        return not bool(verdict.legal[0])

    def test_a_90_degree_head_on_an_87_3_degree_corner_aimed_along_the_bisector_is_legal(self) -> None:
        assert not self._wets(87.3)

    def test_the_same_head_off_the_bisector_or_off_the_vertex_is_not(self) -> None:
        assert self._wets(87.3, aim_deg=87.3 / 2 + 1.0)
        assert self._wets(87.3, at=Point(1.0, 0.0))

    def test_a_deficit_over_the_allowance_is_not_legal_and_one_under_it_is(self) -> None:
        allowance = math.degrees(CORNER_ARC_ALLOWANCE_RAD)

        assert self._wets(90 - allowance - 0.1)
        assert not self._wets(90 - allowance + 0.1)

    def test_the_stream_beyond_the_outline_is_half_the_throw_squared_times_the_deficit(self) -> None:
        legality = StreamLegality(self._corner_at(87.3))

        beyond = legality.beyond_outline_m2(Point(0.0, 0.0), self.NINETY, math.radians(87.3 / 2))

        assert beyond == pytest.approx(0.5 * 7.0**2 * math.radians(90 - 87.3))
