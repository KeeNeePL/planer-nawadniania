import pytest
from shapely.affinity import rotate
from shapely.geometry import Polygon, box
from shapely.geometry import Point as ShapelyPoint
from shapely.ops import unary_union

from sprinkler_placement.domain import Point
from sprinkler_placement.garden import (
    Garden,
    GardenIssue,
    IssueKind,
    Obstacle,
    ObstacleCategory,
    Outline,
)

PARCEL = box(0, 0, 10, 8)
BOWTIE = Polygon([(1, 1), (3, 3), (3, 1), (1, 3)])


def _vertices(polygon: Polygon) -> list[tuple[float, float]]:
    return [*polygon.exterior.coords, *(c for ring in polygon.interiors for c in ring.coords)]


def _kinds(garden: Garden) -> set[IssueKind]:
    return {issue.kind for issue in garden.validate()}


class TestLawn:
    def test_is_the_parcel_less_its_obstacles(self) -> None:
        house = Obstacle(box(2, 2, 6, 5), ObstacleCategory.BUILDING)

        assert Garden(PARCEL, (house,)).lawn_area_m2 == pytest.approx(80 - 12)

    def test_is_confined_to_the_trimmed_parcel(self) -> None:
        garden = Garden(PARCEL, trimmed_parcel=box(0, 0, 10, 4))

        assert garden.lawn_area_m2 == pytest.approx(40)

    def test_front_and_back_split_by_the_house_are_two_lawns(self) -> None:
        house = Obstacle(box(0, 3, 10, 5), ObstacleCategory.BUILDING)

        assert len(Garden(PARCEL, (house,)).lawn_polygons) == 2

class TestLawnCleaning:
    def test_shapes_drawn_apart_by_a_hair_leave_no_spike_in_the_lawn_outline(self) -> None:
        # A hair of lawn between two walls would otherwise run through the building as a spike.
        walls = (
            Obstacle(box(2, 2, 4, 5), ObstacleCategory.BUILDING),
            Obstacle(box(4 + 1e-9, 2, 6, 5), ObstacleCategory.HARDSCAPE),
        )

        (lawn,) = Garden(PARCEL, walls).lawn_polygons

        (hole,) = lawn.interiors
        assert {(round(x, 6), round(y, 6)) for x, y in hole.coords} == {
            (2, 2), (6, 2), (6, 5), (2, 5)
        }

    def test_shapes_sharing_a_wall_and_the_parcel_line_leave_no_spike(self) -> None:
        # A strip drawn along the house walls and out to the parcel line, in rotated coordinates
        # so the shared edges are not exact in floating point.
        house = Obstacle(rotate(box(3, 2, 7, 6), 23, origin=(0, 0)), ObstacleCategory.BUILDING)
        strip = Obstacle(rotate(box(7, 3, 10, 5), 23, origin=(0, 0)), ObstacleCategory.HARDSCAPE)
        garden = Garden(rotate(box(0, 0, 10, 8), 23, origin=(0, 0)), (house, strip))

        (lawn,) = garden.lawn_polygons

        shapes = unary_union([house.outline, strip.outline])
        assert all(not shapes.buffer(-1e-3).intersects(ShapelyPoint(x, y)) for x, y in _vertices(lawn))

    def test_lawn_below_rounding_noise_is_dropped(self) -> None:
        # The beds leave a 5 cm square of lawn in the corner, 25 cm2.
        beds = (
            Obstacle(box(0.05, 0, 10, 8), ObstacleCategory.BED),
            Obstacle(box(0, 0.05, 0.05, 8), ObstacleCategory.BED),
        )

        garden = Garden(PARCEL, beds)

        assert garden.lawn_polygons == ()
        assert garden.lawn_area_m2 == 0

    def test_a_sharp_real_corner_stays_where_it_is(self) -> None:
        # The lawn is a wedge whose tip, at (10, 0), opens under six degrees.
        bed = Obstacle(Polygon([(0, 1), (10, 0), (10, 8), (0, 8)]), ObstacleCategory.BED)

        (wedge,) = Garden(PARCEL, (bed,)).lawn_polygons

        tip = max(wedge.exterior.coords)
        assert tip == pytest.approx((10, 0), abs=1e-6)
        assert wedge.area == pytest.approx(5, abs=1e-6)


class TestValidation:
    def test_flags_an_obstacle_that_crosses_itself(self) -> None:
        garden = Garden(PARCEL, (Obstacle(BOWTIE, ObstacleCategory.BED),))

        assert garden.validate() == (
            GardenIssue(IssueKind.SELF_INTERSECTING, shape=0),
        )
        assert garden.blocking_issues()

    def test_warns_about_an_obstacle_dragged_off_the_parcel(self) -> None:
        stray = Obstacle(box(12, 1, 14, 3), ObstacleCategory.HARDSCAPE)
        garden = Garden(PARCEL, (stray,))

        (issue,) = garden.validate()

        assert issue == GardenIssue(IssueKind.OBSTACLE_OUTSIDE_PARCEL, shape=0)
        assert not issue.blocks_planning
        assert not garden.blocking_issues()

    def test_refuses_a_source_outside_the_parcel(self) -> None:
        garden = Garden(PARCEL, source=Point(11, 4))

        assert garden.validate() == (GardenIssue(IssueKind.SOURCE_OUTSIDE_PARCEL),)
        assert garden.blocking_issues()

    def test_refuses_a_garden_whose_obstacles_cover_all_the_lawn(self) -> None:
        paving = Obstacle(box(-1, -1, 11, 9), ObstacleCategory.HARDSCAPE)

        assert _kinds(Garden(PARCEL, (paving,))) == {IssueKind.NO_LAWN}
        assert Garden(PARCEL, (paving,)).blocking_issues()

    def test_warns_that_a_shed_on_a_bed_overrides_the_bed(self) -> None:
        bed = Obstacle(box(1, 1, 5, 5), ObstacleCategory.BED)
        shed = Obstacle(box(3, 3, 4, 4), ObstacleCategory.BUILDING)

        (issue,) = Garden(PARCEL, (shed, bed)).validate()

        assert issue == GardenIssue(IssueKind.CONFLICTING_OVERLAP, shape=1, other=0)
        assert not issue.blocks_planning

def _bent(kink_m: float, height_m: float) -> Polygon:
    """A 10 m wide rectangle whose bottom edge bends by ``kink_m`` at x = 5."""
    return Polygon([(0, 0), (5, kink_m), (10, 0), (10, height_m), (0, height_m)])


def _with_shape(shape: Outline | int, polygon: Polygon) -> Garden:
    if shape is Outline.PARCEL:
        return Garden(polygon)
    if shape is Outline.TRIMMED_PARCEL:
        return Garden(box(-1, -1, 11, 9), trimmed_parcel=polygon)
    return Garden(box(-1, -1, 11, 9), (Obstacle(polygon, ObstacleCategory.BED, "bed-1"),))


def _corners(garden: Garden, shape: Outline | int) -> set[tuple[float, float]]:
    return {(vertex.x, vertex.y) for vertex in garden.vertices(shape)}


class TestStraightening:
    @pytest.mark.parametrize("shape", [Outline.PARCEL, Outline.TRIMMED_PARCEL, 0])
    def test_removes_a_kink_of_five_centimetres(self, shape: Outline | int) -> None:
        garden = _with_shape(shape, _bent(0.05, 4))

        straightened = garden.straightened(0.1)

        assert _corners(straightened, shape) == {(0, 0), (10, 0), (10, 4), (0, 4)}

    def test_keeps_a_kink_of_twenty_centimetres(self) -> None:
        garden = Garden(_bent(0.2, 8))

        assert (5, 0.2) in _corners(garden.straightened(0.1), Outline.PARCEL)

    def test_keeps_real_corners(self) -> None:
        l_shape = Polygon([(0, 0), (6, 0), (6, 3), (3, 3), (3, 6), (0, 6)])

        straightened = Garden(l_shape).straightened(0.1)

        assert _corners(straightened, Outline.PARCEL) == set(l_shape.exterior.coords)
