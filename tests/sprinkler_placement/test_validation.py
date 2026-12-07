import math

import numpy as np
from shapely.affinity import rotate
from shapely.geometry import Point as ShapelyPoint
from shapely.geometry import Polygon, box

from sprinkler_placement.domain import (
    Blocker,
    Configuration,
    CoveragePolicy,
    Placement,
    Point,
    SprinklerType,
)
from sprinkler_placement.garden import Garden
from sprinkler_placement.grid import GardenGrid
from sprinkler_placement.lawn_pieces import LawnPieces
from sprinkler_placement.legality import StreamLegality
from sprinkler_placement.validation import SolutionValidator, ValidationReport

QUARTER = SprinklerType("quarter-1.5", 1.5, math.pi / 2, cost=4)
# One centimetre across a 1.5 m throw.
ONE_CENTIMETRE = 0.01 / 1.5


def _validate(
    garden: Garden, *placements: Placement, policy: CoveragePolicy = CoveragePolicy()
) -> ValidationReport:
    grid = GardenGrid.from_garden(garden, 0.5)
    lawn_cells = len(grid.lawn_centres()[0])
    return SolutionValidator().validate(
        placements,
        grid,
        LawnPieces(garden.lawn_polygons),
        StreamLegality(garden),
        policy,
        np.zeros(lawn_cells, dtype=np.int64),
    )


def _head(x: float, y: float, orientation_rad: float) -> Placement:
    return Placement(Configuration(QUARTER, orientation_rad), Point(x, y))


class TestWettingOutsideTheTrueLawn:
    # The parcel's lower-right edge runs along y = x, off the raster's lines.
    GARDEN = Garden(Polygon([(0, 0), (10, 10), (0, 10)]))

    def test_accepts_a_stream_that_only_touches_the_outline(self) -> None:
        report = _validate(self.GARDEN, _head(4, 4, math.pi / 2))

        assert report.is_valid
        assert report.wetted_blockers == ()

    def test_rejects_a_stream_that_crosses_the_outline(self) -> None:
        report = _validate(self.GARDEN, _head(4, 4, math.pi / 2 - ONE_CENTIMETRE))

        assert not report.is_valid
        assert report.wetted_blockers == (Blocker.PARCEL_EDGE,)

    def test_rejects_a_stream_past_an_edge_the_raster_overhangs(self) -> None:
        # The edge at y = 5.2 splits a raster row, whose cells count as lawn by their centres.
        garden = Garden(box(0, 0, 8, 5.2))

        report = _validate(garden, _head(4, 4.0, math.pi / 2))

        assert report.wetted_blockers == (Blocker.PARCEL_EDGE,)


class TestHeadToHeadAtTheLimit:
    def test_a_full_circle_one_throw_in_opposite_an_edge_head_partners_it(self) -> None:
        # The installer's layout: a half circle on the edge, a full circle one throw in.
        half = SprinklerType("half-4", 4.0, math.pi, cost=4)
        full = SprinklerType("full-4", 4.0, math.tau, cost=4)
        garden = Garden(rotate(box(0, 0, 12, 10), 23, origin=(0, 0)), ())
        edge = Point(*rotate(ShapelyPoint(6, 0), 23, origin=(0, 0)).coords[0])
        inward = math.radians(23 + 90)
        inside = Point(edge.x + 4.0 * math.cos(inward), edge.y + 4.0 * math.sin(inward))

        report = _validate(
            garden,
            Placement(Configuration(half, inward), edge),
            Placement(Configuration(full, 0.0), inside),
            policy=CoveragePolicy(head_to_head_factor=1.0),
        )

        assert report.is_valid
        assert report.unpartnered_heads == ()
