"""The planner divides every lawn piece into areas at its inner corners, through ``plan``."""

import math
from itertools import combinations

import pytest
from shapely.geometry import LineString, Point, Polygon, box
from shapely.ops import unary_union

from sprinkler_placement import planner as planner_module
from sprinkler_placement.domain import CoveragePolicy, Solution
from sprinkler_placement.garden import Garden, Obstacle, ObstacleCategory
from tests.sprinkler_placement.helpers import (
    angular_distance,
    dry_cells,
    family,
    graded,
    heads_at,
    plan,
)

# Legs of 10 m: the three cells the cuts make are 100 m2 each, two of them glue into a rectangle.
L_SHAPE = Polygon([(0, 0), (20, 0), (20, 10), (10, 10), (10, 20), (0, 20)])


def _tiles(solution: Solution, lawn, off_by_m2: float = 1e-6) -> bool:
    """Whether the reported areas cover the lawn once, measured apart from the planner.

    The planner straightens the outline of a curved lawn first, so ``off_by_m2`` allows for it.
    """
    areas = [area.outline for area in solution.areas]
    union = unary_union(areas)
    return (
        math.isclose(sum(area.area for area in areas), union.area, rel_tol=1e-9)
        and union.symmetric_difference(lawn).area <= off_by_m2
    )


def _handed_over(monkeypatch, garden: Garden, areas: list[Polygon], **kwargs) -> Solution:
    """Plan the garden with the lawn divided into exactly these areas."""
    monkeypatch.setattr(planner_module, "divide_into_areas", lambda piece: areas)
    return plan(garden, **kwargs)


def _area_at(solution: Solution, x: float, y: float):
    (found,) = [a for a in solution.areas if a.outline.buffer(1e-6).contains(Point(x, y))]
    return found


class TestAnLShapedLawn:
    def test_gives_two_areas_that_sum_to_the_lawn_cut_on_a_line_from_the_inner_corner(self) -> None:
        solution = plan(Garden(L_SHAPE, ()))

        assert len(solution.areas) == 2
        assert _tiles(solution, L_SHAPE)
        assert {area.piece for area in solution.areas} == {1}
        assert not dry_cells(L_SHAPE, solution)
        first, second = (area.outline for area in solution.areas)
        seam = first.intersection(second)
        assert isinstance(seam, LineString)
        assert seam.length == pytest.approx(10.0)
        xs, ys = {round(x, 6) for x, _ in seam.coords}, {round(y, 6) for _, y in seam.coords}
        # Both edges meeting at the inner corner (10, 10) point into the lawn along its seam.
        assert xs == {10.0} or ys == {10.0}
        assert seam.distance(Point(10, 10)) < 1e-6

    def test_the_seam_lets_streams_through_so_the_division_costs_few_heads_and_no_dry_lawn(
        self, monkeypatch
    ) -> None:
        garden = Garden(L_SHAPE, ())
        seam = LineString([(0, 10), (10, 10)])

        solution = plan(garden)
        monkeypatch.setattr(planner_module, "divide_into_areas", lambda piece: [piece])
        whole = plan(garden)

        # A double row of heads along the seam would add about a fifth.
        assert len(solution.placements) <= 1.1 * len(whole.placements)
        dry = {(a.centre.x, a.centre.y) for a in dry_cells(garden, solution)}
        assert dry <= {(a.centre.x, a.centre.y) for a in dry_cells(garden, whole)}
        assert not [
            p
            for p in solution.placements
            if seam.distance(Point(p.point.x, p.point.y)) < 1e-6 and 1e-6 < p.point.x < 10 - 1e-6
        ]

    def test_the_seam_meets_the_outline_in_no_corner_but_the_lawns_own(self) -> None:
        solution = plan(Garden(L_SHAPE, ()))

        # The outline runs straight through (0, 10): a half circle faces the lawn, not a quarter.
        (middle,) = heads_at(solution, 0, 10)
        assert middle.arc_rad == pytest.approx(math.pi)
        assert angular_distance(middle.orientation_rad, 0.0) < 1e-9
        # The lawn turns inward at (10, 10): three quarters of a circle face it, aimed along the bisector.
        (inner,) = heads_at(solution, 10, 10)
        assert inner.arc_rad == pytest.approx(3 * math.pi / 2)
        assert angular_distance(inner.orientation_rad, 5 * math.pi / 4) < 1e-9

    def test_keeps_minimum_separation_between_heads_across_the_seam(self) -> None:
        policy = CoveragePolicy()

        solution = plan(Garden(L_SHAPE, ()), policy=policy)

        for first, second in combinations(solution.placements, 2):
            assert not policy.heads_are_too_close(
                first.point.distance_to(second.point), first.throw_m, second.throw_m
            )


class TestWhenTheLawnIsDivided:
    def test_a_rectangle_is_one_area_whose_outline_is_the_lawn(self) -> None:
        lawn = box(0, 0, 24, 10)

        solution = plan(lawn)

        assert len(solution.areas) == 1
        assert solution.areas[0].outline.symmetric_difference(lawn).area < 1e-6
        assert solution.areas[0].piece == 1

    def test_a_large_round_bed_is_not_cut_into_a_wedge_per_bend(self) -> None:
        bend_count = 64
        bed = Point(15, 12).buffer(3.0, bend_count // 4)
        garden = Garden(box(0, 0, 30, 24), (Obstacle(bed, ObstacleCategory.BED),))

        solution = plan(garden)

        assert len(solution.areas) <= bend_count // 8
        assert _tiles(solution, garden.lawn, off_by_m2=1.0)

    def test_a_lawn_around_a_building_has_one_area_per_side(self) -> None:
        building = Obstacle(box(5, 4, 11, 10), ObstacleCategory.BUILDING)
        garden = Garden(box(0, 0, 16, 14), (building,))

        solution = plan(garden)

        assert len(solution.areas) == 4
        assert _tiles(solution, garden.lawn)
        sides = [(2, 7), (14, 7), (8, 2), (8, 12)]
        assert len({id(_area_at(solution, *side)) for side in sides}) == 4

    def test_a_side_under_20_square_metres_joins_its_neighbour(self) -> None:
        building = Obstacle(box(5, 4, 11, 10), ObstacleCategory.BUILDING)
        garden = Garden(box(0, 0, 16, 13), (building,))  # the strip above the building is 18 m2

        solution = plan(garden)

        assert len(solution.areas) == 3
        assert all(area.outline.area >= 20.0 for area in solution.areas)
        assert _tiles(solution, garden.lawn)

    def test_each_area_names_the_lawn_piece_it_is_part_of(self) -> None:
        # A wall splits the lawn in two pieces: an L below it and a strip above it.
        buildings = (
            Obstacle(box(0, 12, 24, 13), ObstacleCategory.BUILDING),
            Obstacle(box(12, 6, 24, 12), ObstacleCategory.BUILDING),
        )
        garden = Garden(box(0, 0, 24, 16), buildings)
        pieces = garden.lawn_polygons
        assert len(pieces) == 2

        solution = plan(garden)

        assert len(solution.areas) == 3
        assert _tiles(solution, garden.lawn)
        for area in solution.areas:
            assert pieces[area.piece - 1].buffer(1e-6).contains(area.outline)
        in_the_l = {_area_at(solution, 3, 9).piece, _area_at(solution, 3, 3).piece}
        assert len(in_the_l) == 1
        assert _area_at(solution, 12, 14.5).piece not in in_the_l

    def test_planning_order_does_not_depend_on_how_the_areas_are_handed_over(self, monkeypatch) -> None:
        small, large = box(0, 0, 4, 8), box(4, 0, 20, 8)
        garden = Garden(box(0, 0, 20, 8), ())

        small_first = _handed_over(monkeypatch, garden, [small, large])
        large_first = _handed_over(monkeypatch, garden, [large, small])

        assert small_first.placements == large_first.placements
        assert {(a.outline.wkt, a.operating_point) for a in small_first.areas} == {
            (a.outline.wkt, a.operating_point) for a in large_first.areas
        }


class TestAnOperatingPointPerArea:
    def test_each_area_takes_the_family_that_suits_it_and_its_heads_carry_it(self) -> None:
        lawn = Polygon(
            [(0, 0), (20, 0), (20, 8.5), (40, 8.5), (40, 10), (20, 10), (20, 20), (0, 20)]
        )
        spray = family("spray", 1.2, cost=3, pressure=2.0)
        rotor = graded("rotor", (4.0, 6.0), cost=20, pressure=3.0)

        solution = plan(Garden(lawn, ()), spray + rotor)

        assert len(solution.areas) == 2
        wide, strip = _area_at(solution, 10, 10), _area_at(solution, 30, 9.25)
        assert (wide.operating_point.family, wide.operating_point.pressure_bar) == ("rotor", 3.0)
        assert (strip.operating_point.family, strip.operating_point.pressure_bar) == ("spray", 2.0)
        # Heads well inside one area carry that area's family and pressure.
        for area, inside in ((wide, box(0, 0, 19, 20)), (strip, box(21, 0, 40, 20))):
            operating_points = {
                (p.configuration.sprinkler_type.family, p.configuration.sprinkler_type.pressure_bar)
                for p in solution.placements
                if inside.contains(Point(p.point.x, p.point.y))
            }
            assert operating_points == {(area.operating_point.family, area.operating_point.pressure_bar)}


class TestASmallAreaBesideALargerOne:
    """A small area takes an operating point of an area it touches, if one waters it."""

    ROTORS = graded("rotor", (3.0, 6.0), cost=10)
    SPRAYS = graded("spray", (2.0, 3.0, 4.0), cost=3)
    # A 14 x 14 m square and, beside it, a 3 x 7 m strip of 21 m2: rotors and sprays both water it, the
    # rotors with one head fewer. Planned on its own the square takes sprays, so the strip's own family
    # is the rotor, the neighbour's the spray.
    SQUARE, STRIP = box(0, 0, 14, 14), box(14, 0, 17, 7)

    def _planned(self, monkeypatch, strip: Polygon = STRIP) -> Solution:
        garden = Garden(unary_union([self.SQUARE, strip]), ())
        return _handed_over(
            monkeypatch, garden, [self.SQUARE, strip], catalog=self.ROTORS + self.SPRAYS
        )

    def test_takes_the_operating_point_of_the_larger_area_it_touches(self, monkeypatch) -> None:
        solution = self._planned(monkeypatch)

        assert _area_at(solution, 15.5, 3.5).operating_point == _area_at(solution, 7, 7).operating_point
        assert {p.configuration.sprinkler_type.family for p in solution.placements} == {"spray"}
        assert not dry_cells(Garden(unary_union([self.SQUARE, self.STRIP]), ()), solution)

    def test_keeps_a_family_of_its_own_when_the_neighbours_leave_it_dry_beyond_the_tolerance(
        self, monkeypatch
    ) -> None:
        # 2 m wide and running on 6 m beyond the square: there no rotor of 3 m or more has a legal half
        # circle along it, a 2 m spray does.
        solution = self._planned(monkeypatch, strip=box(14, 0, 16, 20))

        assert _area_at(solution, 7, 7).operating_point.family == "rotor"
        assert _area_at(solution, 15, 10).operating_point.family == "spray"
        assert not dry_cells(Garden(unary_union([self.SQUARE, box(14, 0, 16, 20)]), ()), solution)
