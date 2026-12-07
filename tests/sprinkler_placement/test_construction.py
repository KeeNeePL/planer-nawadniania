"""The default planner builds the layout the way an installer does, through ``plan`` alone.

Corners first, then the edge runs between them, then the middle; what is judged is what the plan exposes:
where heads stand, their arc and throw, and what the evaluation says about them.
"""

import math
from dataclasses import replace

import pytest
from shapely.affinity import rotate
from shapely.geometry import Point, Polygon, box
from shapely.ops import unary_union

from sprinkler_placement.construction import DRY_TOLERANCE
from sprinkler_placement.domain import (
    SETTING_OUT_SLACK_M,
    CoveragePolicy,
    Placement,
    Solution,
    SprinklerType,
)
from sprinkler_placement.evaluation import FindingKind
from sprinkler_placement.garden import Garden, Obstacle, ObstacleCategory
from sprinkler_placement.nozzle import nozzles_of
from tests.sprinkler_placement.helpers import (
    QUARTER_TURN,
    ROTORS,
    angular_distance,
    dry_area_m2,
    dry_cells,
    family,
    graded,
    heads_at,
    hunter_rows,
    judged,
    partnered,
    plan,
    rotated_garden,
    spill_m2,
    unpartnered_heads,
)


def _on_the_bottom(solution: Solution) -> list[Placement]:
    """The heads standing on y = 0, left to right."""
    return sorted(
        (head for head in solution.placements if head.point.y < 1e-6), key=lambda head: head.point.x
    )


def _wetting(solution: Solution, garden: Garden) -> list[object]:
    """The heads the evaluation finds wetting beyond the lawn, judged apart from the planner."""
    findings = judged(garden, solution).findings
    return [finding for finding in findings if finding.kind is FindingKind.WETS_BLOCKER]


class TestCornersAndEdges:
    def test_stands_a_quarter_arc_in_each_corner_aimed_along_the_bisector(self) -> None:
        solution = plan(box(0, 0, 6, 4))

        for corner in ((0, 0), (6, 0), (6, 4), (0, 4)):
            (head,) = heads_at(solution, *corner)
            assert head.arc_rad == pytest.approx(QUARTER_TURN)
        assert angular_distance(heads_at(solution, 0, 0)[0].orientation_rad, math.pi / 4) < 1e-9
        assert angular_distance(heads_at(solution, 6, 4)[0].orientation_rad, 5 * math.pi / 4) < 1e-9

    def test_spaces_half_circle_heads_a_throw_apart_along_a_long_side(self) -> None:
        solution = plan(box(0, 0, 24, 10), family("rotor", 6.0, cost=10))

        along_the_bottom = _on_the_bottom(solution)
        xs = [head.point.x for head in along_the_bottom]
        gaps = [later - earlier for earlier, later in zip(xs, xs[1:])]
        assert xs[0] == pytest.approx(0.0)
        assert xs[-1] == pytest.approx(24.0)
        assert max(gaps) - min(gaps) < 1e-6
        assert 0.5 * 6.0 <= min(gaps) and max(gaps) <= 1.0 * 6.0
        # A half circle fits wherever a full throw clears both corners.
        middle = [head for head in along_the_bottom if 6.0 <= head.point.x <= 18.0]
        assert middle
        assert all(math.isclose(head.arc_rad, math.pi) for head in middle)
        assert all(angular_distance(head.orientation_rad, math.pi / 2) < 1e-9 for head in middle)

    def test_a_run_that_fits_whole_gaps_exactly_gets_no_extra_gap(self) -> None:
        # 10 m is exactly two gaps of 5 m, one throw each, so the bottom needs one head between its corners.
        solution = plan(box(0, 0, 10, 12), family("rotor", 5.0, cost=10))

        assert [round(head.point.x, 6) for head in _on_the_bottom(solution)] == [0.0, 5.0, 10.0]

    def test_a_sharp_corner_pushes_the_next_head_out_to_where_its_half_circle_fits(self) -> None:
        # A parallelogram with 60° corners: a half circle at 6 m next to one stands 6 / sin 60° from it.
        turn = math.radians(60)
        slant = (10 * math.cos(turn), 10 * math.sin(turn))
        garden = Garden(Polygon([(0, 0), (24, 0), (24 + slant[0], slant[1]), (slant[0], slant[1])]), ())

        solution = plan(garden, family("rotor", 6.0, cost=10))

        bottom = [head for head in _on_the_bottom(solution) if head.point.x > 1e-6]
        assert bottom[0].point.x == pytest.approx(6.0 / math.sin(turn), abs=SETTING_OUT_SLACK_M)
        assert all(math.isclose(head.arc_rad, math.pi) for head in bottom[:-1])
        assert spill_m2(solution, garden) < 1e-6

    def test_every_edge_head_off_the_corners_is_a_half_circle_even_beside_acute_corners(self) -> None:
        # Spaced for a long throw, a site next to such a corner had room for a quarter circle aimed inward.
        kite = Garden(Polygon([(0, 0), (15, -4), (20, 0), (15, 12)]), ())

        solution = plan(kite, family("rotor", 6.0, cost=10))

        corners = [Point(xy) for xy in kite.parcel.exterior.coords]
        on_an_edge = [
            head
            for head in solution.placements
            if kite.lawn.boundary.distance(Point(head.point.x, head.point.y)) < 1e-3
            and all(Point(head.point.x, head.point.y).distance(corner) > 1e-3 for corner in corners)
        ]
        assert on_an_edge
        assert all(math.isclose(head.arc_rad, math.pi) for head in on_an_edge)


class TestEdgeHeadsTurnedDown:
    """A half circle whose full throw would cross the outline is turned down, by a nozzle that can be."""

    THROW = 6.0
    REDUCTION = 0.25

    @classmethod
    def _rotator(cls, reduction: float | None = REDUCTION) -> tuple[SprinklerType, ...]:
        """One nozzle family at the single throw of 6 m, at a quarter, half and full circle."""
        return tuple(
            SprinklerType(
                f"turn-down-{arc:.3f}",
                cls.THROW,
                arc,
                cost=10,
                family="turn-down",
                pressure_bar=3.0,
                flow_lpm=2.0,
                precip_square_mmh=15.0,
                precip_triangular_mmh=13.0,
                radius_reduction_max=reduction,
            )
            for arc in (math.pi / 2, math.pi, math.tau)
        )

    def test_a_throw_from_the_corners_a_half_circle_keeps_its_full_throw(self) -> None:
        solution = plan(box(0, 0, 20, 14), self._rotator())

        for x in (6.002, 20 - 6.002):
            (head,) = heads_at(solution, x, 0)
            assert math.degrees(head.arc_rad) == pytest.approx(180.0)
            assert head.throw_m == self.THROW

    def test_nearer_a_half_circle_is_turned_down_to_the_gap_and_stays_the_same_catalog_row(self) -> None:
        garden = Garden(box(0, 0, 11, 20), ())

        solution = plan(garden, self._rotator())

        (head,) = heads_at(solution, 5.5, 0)
        assert math.degrees(head.arc_rad) == pytest.approx(180.0)
        assert head.throw_m == pytest.approx(5.5, abs=1e-3)
        row = next(row for row in self._rotator() if math.isclose(row.arc_rad, head.arc_rad))
        assert head.configuration.sprinkler_type == replace(row, radius_m=head.throw_m)
        assert spill_m2(solution, garden) < 1e-6

    def test_no_head_is_turned_down_by_more_than_the_reduction_and_no_narrower_arc_stands_in(self) -> None:
        # Three gaps of 4.27 m on the 12.8 m wall: a half circle would have to be turned down 29 %.
        for outline in (
            box(0, 0, 20, 14),
            box(0, 0, 12.8, 9.6),
            Polygon([(0, 0), (20, 0), (20, 8), (9, 8), (9, 16), (0, 16)]),
        ):
            solution = plan(outline, self._rotator())

            assert all(
                (1 - self.REDUCTION) * self.THROW - 1e-9 <= head.throw_m <= self.THROW + 1e-9
                for head in solution.placements
            )
        narrow = plan(box(0, 0, 12.8, 9.6), self._rotator())
        assert heads_at(narrow, 12.8 / 3, 0) == []
        assert all(
            math.isclose(head.arc_rad, math.pi)
            for head in narrow.placements
            if head.point.y == 0 and 0 < head.point.x < 12.8
        )

    @pytest.mark.parametrize("reduction", [None, 0.0])
    def test_a_nozzle_with_no_reduction_keeps_its_catalog_throw(self, reduction: float | None) -> None:
        solution = plan(box(0, 0, 20, 14), self._rotator(reduction))

        assert {head.throw_m for head in solution.placements} == {self.THROW}

    def test_a_turned_down_head_keeps_its_partner(self) -> None:
        garden = Garden(box(0, 0, 19, 14), (Obstacle(box(8, 4.5, 11, 7.5), ObstacleCategory.BED),))

        solution = plan(garden, self._rotator())

        assert solution.has_solution
        assert any(head.throw_m < self.THROW for head in solution.placements)
        assert not unpartnered_heads(garden, solution)

    def test_a_corner_no_throw_can_bring_to_its_neighbour_takes_the_longest_legal_head_turned_down(
        self,
    ) -> None:
        # A lawn round a building, with a strip 5.5 m wide between it and the fence above its inner corner:
        # no stream from the corner may be longer than that, and MP3000-210 cannot be turned down below 6.8.
        garden = Garden(Polygon([(0, 0), (12, 0), (12, 12), (30, 12), (30, 17.5), (0, 17.5)]), ())
        rows = tuple(row for row in hunter_rows(pressure_bar=3.5) if row.family == "mp-rotator")

        solution = plan(garden, rows)

        (head,) = heads_at(solution, 12, 12)
        assert math.degrees(head.arc_rad) == pytest.approx(270.0)
        assert head.throw_m == pytest.approx(5.5, abs=1e-3)
        assert spill_m2(solution, garden) < 1e-6
        assert dry_area_m2(garden, solution) == 0


class TestStreamsStayInTheLawn:
    def test_in_an_l_shape_the_reflex_corner_takes_a_wider_than_half_circle_arc(self) -> None:
        garden = Garden(Polygon([(0, 0), (8, 0), (8, 4), (4, 4), (4, 8), (0, 8)]), ())

        solution = plan(garden)

        assert spill_m2(solution, garden) < 1e-6
        (reflex,) = heads_at(solution, 4, 4)
        assert reflex.arc_rad > math.pi + 1e-9
        assert not dry_cells(garden, solution)

    def test_in_a_rotated_garden_the_corner_heads_follow_the_true_edges_and_spare_a_shed(self) -> None:
        shed = Obstacle(rotate(box(2.0, 1.5, 4.0, 3.0), 23, origin=(0, 0)), ObstacleCategory.BUILDING)
        garden = rotated_garden(shed)

        solution = plan(garden)

        assert solution.has_solution
        assert spill_m2(solution, garden) < 1e-6
        assert not dry_cells(garden, solution)
        for x, y in list(garden.parcel.exterior.coords)[:-1]:
            (head,) = heads_at(solution, x, y)
            assert head.arc_rad == pytest.approx(QUARTER_TURN)
            # The garden is turned 23 degrees, so every bisector is 68 degrees plus a right angle.
            assert min(angular_distance(head.orientation_rad, math.radians(68 + 90 * k)) for k in range(4)) < 1e-9

    def test_lawn_beside_a_bed_is_watered_up_to_it(self) -> None:
        bed = box(5.0, 2.0, 7.0, 5.0)
        garden = Garden(box(0, 0, 12, 8), (Obstacle(bed, ObstacleCategory.BED),))

        solution = plan(garden)

        beside_the_bed = [
            cell
            for cell in judged(garden, solution).lawn
            if bed.buffer(0.6).contains(Point(cell.centre.x, cell.centre.y))
        ]
        assert beside_the_bed
        assert all(cell.streams >= 1 for cell in beside_the_bed)
        assert spill_m2(solution, garden) < 1e-6
        assert not dry_cells(garden, solution)

    def test_a_many_vertex_outline_gets_evenly_spaced_legal_heads_and_no_corner_heads(self) -> None:
        sides, radius = 36, 12.0
        disc = Polygon(
            [
                (radius * math.cos(math.tau * k / sides), radius * math.sin(math.tau * k / sides))
                for k in range(sides)
            ]
        )
        garden = Garden(disc, ()).translated(-disc.bounds[0], -disc.bounds[1])

        solution = plan(garden, family("rotor", 4.0, cost=10))

        assert spill_m2(solution, garden) < 1e-6
        on_the_edge = sorted(
            math.atan2(p.point.y - radius, p.point.x - radius)
            for p in solution.placements
            if math.hypot(p.point.x - radius, p.point.y - radius) > radius - 0.1
        )
        # Every vertex turns 10 degrees, so none is a corner: heads ignore the vertices.
        assert 4 <= len(on_the_edge) < sides
        gaps = [later - earlier for earlier, later in zip(on_the_edge, on_the_edge[1:])]
        gaps.append(on_the_edge[0] + math.tau - on_the_edge[-1])
        assert max(gaps) - min(gaps) < math.radians(0.5)


class TestOneOperatingPointPerPiece:
    SPRAY = family("spray", 1.2, cost=3)
    # A wall splits the lawn in a strip too narrow for rotors and an open lawn 7 m across.
    WALL = Obstacle(box(0, 1.5, 16, 3.0), ObstacleCategory.BUILDING)

    def test_every_piece_takes_one_family_and_two_pieces_may_differ(self) -> None:
        rotor = graded("rotor", (4.0, 6.0), cost=20)
        garden = Garden(box(0, 0, 16, 10), (self.WALL,))
        strip, open_lawn = box(0, 0, 16, 1.5), box(0, 3.0, 16, 10)

        solution = plan(garden, self.SPRAY + rotor)

        families = {}
        for name, piece in (("strip", strip), ("open", open_lawn)):
            on_piece = {
                p.configuration.sprinkler_type.family
                for p in solution.placements
                if piece.buffer(1e-6).contains(Point(p.point.x, p.point.y))
            }
            assert len(on_piece) == 1
            families[name] = on_piece.pop()
        assert families == {"strip": "spray", "open": "rotor"}

    def test_pressures_of_one_family_are_told_apart(self) -> None:
        low = graded("rotor", (2.0, 3.0), cost=10, pressure=2.0)
        high = graded("rotor", (4.0, 6.0), cost=14, pressure=3.0)

        solution = plan(box(0, 0, 12, 9), low + high)

        assert len({p.configuration.sprinkler_type.pressure_bar for p in solution.placements}) == 1


class TestFewerHeadsBeforeLowerCost:
    def test_prefers_a_dearer_layout_with_fewer_heads(self) -> None:
        many_cheap = graded("spray", (1.5, 2.0, 3.0), cost=1)
        few_dear = graded("rotor", (3.0, 4.0, 5.0, 6.0), cost=100)
        garden = Garden(box(0, 0, 20, 12), ())

        cheap_only = plan(garden, many_cheap)
        both = plan(garden, many_cheap + few_dear)

        assert not dry_cells(garden, cheap_only) and not dry_cells(garden, both)
        assert len(both.placements) < len(cheap_only.placements)
        assert judged(garden, both).cost > judged(garden, cheap_only).cost
        assert {p.configuration.sprinkler_type.family for p in both.placements} == {"rotor"}


class TestOperatingPointByFewestHeadsWithinTolerance:
    """Heads decide among the operating points that leave nearly the fewest cells dry."""

    SPRAYS = graded("spray", (1.0, 1.5, 2.0, 3.0), cost=3)
    ROTORS = graded("rotor", (4.0, 5.0), cost=10)

    @staticmethod
    def _lawn_with_a_nook(side: float) -> Garden:
        """A 20 x 12 m lawn with a square nook that only small throws fit into."""
        return Garden(unary_union([box(0, 0, 20, 12), box(8, 12, 8 + side, 12 + side)]), ())

    @staticmethod
    def _families(solution: Solution) -> set[str | None]:
        return {p.configuration.sprinkler_type.family for p in solution.placements}

    def test_rotors_win_when_they_leave_at_most_one_percent_more_cells_dry(self) -> None:
        garden = self._lawn_with_a_nook(1.0)
        sprays_alone = plan(garden, self.SPRAYS)
        rotors_alone = plan(garden, self.ROTORS)
        extra_dry = len(dry_cells(garden, rotors_alone)) - len(dry_cells(garden, sprays_alone))
        assert 0 < extra_dry <= DRY_TOLERANCE * len(judged(garden, sprays_alone).lawn)

        both = plan(garden, self.SPRAYS + self.ROTORS)

        assert self._families(both) == {"rotor"}
        assert len(both.placements) < len(sprays_alone.placements)

    def test_sprays_win_when_the_rotors_leave_more_than_the_tolerance_more_cells_dry(self) -> None:
        garden = self._lawn_with_a_nook(3.0)
        sprays_alone = plan(garden, self.SPRAYS)
        rotors_alone = plan(garden, self.ROTORS)
        assert len(dry_cells(garden, rotors_alone)) - len(dry_cells(garden, sprays_alone)) > DRY_TOLERANCE * len(
            judged(garden, sprays_alone).lawn
        )

        both = plan(garden, self.SPRAYS + self.ROTORS)

        assert self._families(both) == {"spray"}

    def test_of_two_qualifying_operating_points_with_equal_heads_the_cheaper_wins(self) -> None:
        dear = graded("dear", (4.0, 5.0), cost=30)
        cheap = graded("cheap", (4.0, 5.0), cost=10)
        garden = Garden(box(0, 0, 14, 9), ())

        dear_first = plan(garden, dear + cheap)
        cheap_first = plan(garden, cheap + dear)

        for solution in (dear_first, cheap_first):
            assert self._families(solution) == {"cheap"}
        assert [p.point for p in dear_first.placements] == [p.point for p in cheap_first.placements]


class TestTheMiddle:
    # A bed in the middle of a wide lawn, so heads in the middle stand beside it as well as far from it.
    WIDE_WITH_A_BED = Garden(box(0, 0, 36, 28), (Obstacle(box(14, 10, 20, 16), ObstacleCategory.BED),))
    ONE_FAMILY = graded("rotor", (3.0, 4.5, 6.0), cost=10)

    def test_every_head_off_the_outline_is_a_full_circle_of_the_catalog_and_no_stream_leaves_the_lawn(
        self,
    ) -> None:
        garden = self.WIDE_WITH_A_BED

        solution = plan(garden, self.ONE_FAMILY)

        middle = [
            p
            for p in solution.placements
            if garden.lawn.boundary.distance(Point(p.point.x, p.point.y)) > 1e-3
        ]
        assert middle
        for head in middle:
            assert math.isclose(head.arc_rad, math.tau)
            assert head.configuration.sprinkler_type in self.ONE_FAMILY
        assert spill_m2(solution, garden) < 1e-6

    def test_a_pocket_beside_big_edge_heads_is_closed_by_a_smaller_full_circle_reported_without_a_partner(
        self,
    ) -> None:
        # On a 20 x 11 m lawn the edge heads throw 5 to 6 m and a 1.5 m full circle stands 5 m in from the
        # left wall: no head-to-head partner by its own, shorter, throw, but one within the longer.
        garden = Garden(box(0, 0, 20, 11), ())

        solution = plan(garden)

        heads = solution.placements
        lacking = [
            head
            for index, head in enumerate(heads)
            if not any(partnered(head, other) for other_index, other in enumerate(heads) if other_index != index)
        ]
        assert lacking
        for head in lacking:
            assert math.isclose(head.arc_rad, math.tau)
            assert garden.lawn.boundary.distance(Point(head.point.x, head.point.y)) > 1e-3
            assert any(
                other is not head
                and head.point.distance_to(other.point)
                <= CoveragePolicy().head_to_head_reach_m(max(head.throw_m, other.throw_m))
                for other in heads
            )
        assert {(round(head.point.x, 3), round(head.point.y, 3)) for head in unpartnered_heads(garden, solution)} == {
            (round(head.point.x, 3), round(head.point.y, 3)) for head in lacking
        }
        assert not dry_cells(garden, solution)

    def test_a_head_alone_in_its_piece_needs_no_partner(self) -> None:
        pop_up = family("pop-up", 1.0, cost=5, arcs=(math.tau,))

        # The one row, 1 m in, is a 0.2 m square: its corners are too close for two heads.
        solution = plan(box(0, 0, 2.2, 2.2), pop_up)

        assert len(solution.placements) == 1
        assert not unpartnered_heads(box(0, 0, 2.2, 2.2), solution)

    def test_an_operating_point_with_no_full_circle_places_no_middle_head(self) -> None:
        garden = Garden(box(0, 0, 24, 10), ())
        parts = family("rotor", 6.0, cost=10, arcs=(QUARTER_TURN, math.pi, 3 * QUARTER_TURN))

        solution = plan(garden, parts)

        assert solution.placements
        assert all(
            garden.lawn.boundary.distance(Point(p.point.x, p.point.y)) < 1e-3 for p in solution.placements
        )

    def test_a_catalog_of_full_circles_only_starts_from_one_free_head(self) -> None:
        full_only = family("pop-up", 3.0, cost=5, arcs=(math.tau,))
        garden = Garden(box(0, 0, 12, 12), ())

        solution = plan(garden, full_only)

        assert solution.has_solution
        assert len(solution.placements) > 1
        assert spill_m2(solution, garden) < 1e-6
        evaluation = judged(garden, solution)
        assert len(evaluation.dry_cells) < 0.5 * len(evaluation.lawn)


class TestEachPositionTakesItsOwnThrow:
    def test_an_obstacle_near_one_position_of_a_run_moves_only_that_head(self) -> None:
        # Four gaps of 6 m along the bottom; a bed 5.7 m out stops a 6 m stream at x = 12. The head there
        # stands 5.51 m from its right neighbour instead, where 6 m is legal; the others keep their place.
        catalog = graded("rotor", (5.5, 6.0), cost=10)
        bed = Obstacle(box(9.0, 5.7, 10.2, 6.5), ObstacleCategory.BED)
        garden = Garden(box(0, 0, 24, 14), (bed,))

        solution = plan(garden, catalog)

        along_the_bottom = _on_the_bottom(solution)
        assert [round(head.point.x, 2) for head in along_the_bottom] == [0.0, 6.0, 12.49, 18.0, 24.0]
        assert [head.throw_m for head in along_the_bottom] == [6.0] * 5
        for head in along_the_bottom:
            assert any(partnered(head, other) for other in along_the_bottom if other is not head)
        assert spill_m2(solution, garden) < 1e-6
        assert not unpartnered_heads(garden, solution)


class TestJogsAndCorners:
    @staticmethod
    def _stepped(jog: float) -> Garden:
        """A lawn whose bottom edge steps up by ``jog`` at x = 10, as around a chimney."""
        return Garden(Polygon([(0, 0), (10, 0), (10, jog), (20, jog), (20, 10), (0, 10)]), ())

    def test_a_short_jog_keeps_a_head_only_at_the_sharper_of_its_two_corners(self) -> None:
        solution = plan(self._stepped(0.5))

        assert len(heads_at(solution, 10, 0)) == 1
        assert heads_at(solution, 10, 0.5) == []

    def test_a_longer_jog_keeps_both_corners_with_heads_that_do_not_crowd(self) -> None:
        garden = self._stepped(1.0)

        solution = plan(garden)

        (sharp,), (reflex,) = heads_at(solution, 10, 0), heads_at(solution, 10, 1.0)
        assert sharp.point.distance_to(reflex.point) >= 0.5 * min(sharp.throw_m, reflex.throw_m) - 1e-9
        assert spill_m2(solution, garden) < 1e-6

    def test_a_corner_between_runs_needing_different_throws_is_never_left_empty(self) -> None:
        # The short side only suits small throws, the long one only large ones.
        catalog = graded("rotor", (3.0, 6.0), cost=10)
        outline = Polygon([(0, 0), (24, 0), (24, 3.5), (18.5, 3.5), (18.5, 12), (0, 12)])
        garden = Garden(outline, ())

        solution = plan(garden, catalog)

        for corner in outline.exterior.coords[:-1]:
            assert len(heads_at(solution, *corner)) == 1, corner
        assert spill_m2(solution, garden) < 1e-6
        heads = solution.placements
        for index, head in enumerate(heads):
            for other in heads[index + 1 :]:
                assert head.point.distance_to(other.point) >= 0.5 * min(head.throw_m, other.throw_m) - 1e-9

    def test_a_corner_whose_runs_share_no_throw_keeps_its_head_and_reports_the_spacing_given_up(
        self,
    ) -> None:
        catalog = graded("rotor", (3.0, 6.0), cost=10)
        garden = Garden(Polygon([(0, 0), (10, 0), (10, 4.5), (5.5, 4.5), (5.5, 6), (0, 6)]), ())

        solution = plan(garden, catalog)

        assert len(heads_at(solution, 0, 6)) == 1
        without_partner = unpartnered_heads(garden, solution)
        assert (0.0, 6.0) in [(head.point.x, head.point.y) for head in without_partner]
        assert spill_m2(solution, garden) < 1e-6

    def test_of_two_corners_too_close_for_both_the_sharper_keeps_its_head(self) -> None:
        # A 5 x 2 m notch cut from the bottom left of a 24 x 20 m lawn: its convex corner (5, 0) and its
        # reflex corner (5, 2) lie 2 m apart, in two areas, and minimum separation allows one head.
        rows = tuple(row for row in hunter_rows(pressure_bar=3.5) if row.family == "mp-rotator")
        garden = Garden(
            Polygon([(5, 0), (24, 0), (24, 20), (0, 20), (0, 2), (5, 2)]), ()
        )

        solution = plan(garden, rows)

        (sharper,) = heads_at(solution, 5, 0)
        assert math.degrees(sharper.arc_rad) == pytest.approx(90.0)
        assert heads_at(solution, 5, 2) == []
        assert all(len(heads_at(solution, x, y)) == 1 for x, y in [(0, 2), (0, 20), (24, 0), (24, 20)])

    def test_an_edge_cut_by_a_seam_is_spaced_as_one_edge_between_the_lawns_corners(self) -> None:
        # An L-shaped lawn: the seam from its inner corner (15, 15) meets the 30 m left edge at (0, 15),
        # in the middle of a gap, and the two areas share that edge.
        garden = Garden(Polygon([(0, 0), (30, 0), (30, 15), (15, 15), (15, 30), (0, 30)]), ())

        solution = plan(garden, family("rotor", 6.0, cost=10))

        left_edge = sorted(p.point.y for p in solution.placements if abs(p.point.x) < 1e-6)
        assert heads_at(solution, 0, 15) == []
        gaps = [later - earlier for earlier, later in zip(left_edge, left_edge[1:])]
        assert left_edge[0] == pytest.approx(0.0) and left_edge[-1] == pytest.approx(30.0)
        assert max(gaps) - min(gaps) < 1e-6


class TestAdjustableNozzles:
    @staticmethod
    def _adjustable(low_deg: float, high_deg: float, throw: float = 5.0) -> tuple[SprinklerType, ...]:
        """A nozzle published at the two limits of its arc range, and so set anywhere between."""
        return tuple(
            SprinklerType(
                f"adjustable@{degrees:g}",
                throw,
                math.radians(degrees),
                cost=10,
                sku="adjustable",
                family="rotor",
                pressure_bar=2.0,
                flow_lpm=degrees / 30,
                arc_max_rad=math.radians(high_deg),
            )
            for degrees in (low_deg, high_deg)
        )

    @staticmethod
    def _corner_at(degrees: float, side: float = 12.0) -> Garden:
        """A quadrilateral whose corner at the origin opens ``degrees``."""
        turn = math.radians(degrees)
        return Garden(
            Polygon([(0, 0), (side, 0), (side, side), (side * math.cos(turn), side * math.sin(turn))]), ()
        )

    def test_a_corner_head_takes_the_whole_angle_when_the_nozzle_can_be_set_to_it(self) -> None:
        nozzle = self._adjustable(60, 240)

        solution = plan(self._corner_at(100), nozzle)

        (corner,) = heads_at(solution, 0, 0)
        assert math.degrees(corner.arc_rad) == pytest.approx(100.0)
        assert angular_distance(corner.orientation_rad, math.radians(50)) < 1e-6
        # It is the nozzle at that arc: the same product, the flow interpolated between its two rows.
        sprinkler = corner.configuration.sprinkler_type
        assert (sprinkler.sku, sprinkler.cost) == ("adjustable", nozzle[0].cost)
        assert sprinkler.flow_lpm == pytest.approx(2 + 6 * 40 / 180)

    def test_a_corner_wider_than_the_range_takes_the_widest_setting(self) -> None:
        solution = plan(self._corner_at(100), self._adjustable(60, 95))

        (corner,) = heads_at(solution, 0, 0)
        assert math.degrees(corner.arc_rad) == pytest.approx(95.0)

    def test_a_corner_narrower_than_the_range_falls_back_to_a_published_arc(self) -> None:
        # The nozzle cannot be set below 100 degrees, so the 90-degree row is not one it can do.
        fixed = SprinklerType("fixed-90", 5.0, QUARTER_TURN, cost=10, family="rotor", pressure_bar=2.0)

        solution = plan(self._corner_at(95), (fixed, *self._adjustable(100, 240)))

        (corner,) = heads_at(solution, 0, 0)
        assert math.degrees(corner.arc_rad) == pytest.approx(90.0)

    def test_a_corner_narrower_than_every_published_arc_gets_no_head_of_the_nozzle(self) -> None:
        solution = plan(self._corner_at(40), self._adjustable(60, 240))

        assert not heads_at(solution, 0, 0)

    def test_a_fixed_nozzle_still_rounds_down_to_its_published_arc(self) -> None:
        solution = plan(self._corner_at(100), family("rotor", 5.0, cost=10))

        (corner,) = heads_at(solution, 0, 0)
        assert math.degrees(corner.arc_rad) == pytest.approx(90.0)

    def test_a_spike_in_the_lawn_gets_no_corner_head(self) -> None:
        # The tip of a zero-width slit between two walls is not a corner to water.
        walls = (
            Obstacle(box(4, 3, 8, 6), ObstacleCategory.BUILDING),
            Obstacle(box(8 + 1e-9, 3, 12, 6), ObstacleCategory.BUILDING),
        )

        solution = plan(Garden(box(0, 0, 16, 10), walls), self._adjustable(45, 240))

        assert solution.placements
        assert all(math.degrees(head.arc_rad) > 1.0 for head in solution.placements)
        assert not heads_at(solution, 8, 3) and not heads_at(solution, 8, 6)

    def test_a_reflex_corner_takes_the_nozzle_that_opens_to_all_of_it_before_a_longer_throw_that_cannot(
        self,
    ) -> None:
        # MP3500-90 throws 10.7 m but opens to 210°; MP3000-210 throws 9.1 m and opens to 270°.
        garden = Garden(Polygon([(0, 0), (30, 0), (30, 15), (15, 15), (15, 30), (0, 30)]), ())
        rows = tuple(row for row in hunter_rows(pressure_bar=3.5) if row.family == "mp-rotator")

        solution = plan(garden, rows)

        (reflex,) = heads_at(solution, 15, 15)
        assert math.degrees(reflex.arc_rad) == pytest.approx(270.0)
        assert reflex.throw_m == pytest.approx(9.1)
        assert dry_area_m2(garden, solution) == 0
        assert _wetting(solution, garden) == []

    def test_every_head_throws_and_draws_what_its_nozzle_publishes_at_the_arc_it_is_set_to(self) -> None:
        # MP2000-90 at 3.0 bar throws 6.4 m at 90° and 6.1 m at 180°. Corners of 135° and 100° make
        # heads set between the published rows.
        outline = Polygon([(0, 0), (22, 0), (22, 16), (8, 16), (-2.0837, 11.8171)])
        rows = hunter_rows("MP2000-90", "MP2000-210", "MP2000-360", pressure_bar=3.0)

        solution = plan(Garden(outline, ()), rows)

        assert solution.placements
        assert any(
            all(not math.isclose(head.arc_rad, row.arc_rad) for row in rows) for head in solution.placements
        ), "the garden is meant to need an arc between two published ones"
        for head in solution.placements:
            sprinkler = head.configuration.sprinkler_type
            (nozzle,) = (
                n for n in nozzles_of(rows) if (n.sku, n.pressure_bar) == (sprinkler.sku, sprinkler.pressure_bar)
            )
            published = nozzle.at(head.arc_rad)
            assert published is not None
            assert replace(published, radius_m=sprinkler.radius_m) == sprinkler
            # Turned down by no more than the nozzle's radius reduction, never beyond its published throw.
            assert (1 - (published.radius_reduction_max or 0.0)) * published.radius_m - 1e-9 <= sprinkler.radius_m
            assert sprinkler.radius_m <= published.radius_m
        # A straight edge is lined with half circles at the throw published for 180°, not 6.4 m.
        halves = [h for h in solution.placements if math.isclose(h.arc_rad, math.pi)]
        assert halves
        assert max(h.throw_m for h in halves) == 6.1


class TestACornerNarrowerThanTheNarrowestArc:
    """A corner just narrower than a nozzle's narrowest arc takes that nozzle as it is: the head stands on
    the vertex, aimed along the bisector, and its stream crosses each edge by a few centimetres, which the
    legality judge allows for a deficit of 3° or less."""

    @staticmethod
    def _ninety_nozzle() -> tuple[SprinklerType, ...]:
        """A nozzle that opens from 90° to 180° and never narrower, at one throw."""
        return tuple(
            SprinklerType(
                f"ninety@{degrees}",
                7.0,
                math.radians(degrees),
                cost=10,
                sku="ninety",
                family="rotor",
                pressure_bar=3.0,
                flow_lpm=degrees / 30,
                arc_max_rad=math.radians(180),
            )
            for degrees in (90, 180)
        )

    @staticmethod
    def _corner_at(degrees: float, side: float = 12.0) -> Garden:
        turn = math.radians(degrees)
        return Garden(
            Polygon([(0, 0), (side, 0), (side, side), (side * math.cos(turn), side * math.sin(turn))]), ()
        )

    def test_takes_the_90_degree_row_on_the_vertex_aimed_along_the_bisector(self) -> None:
        garden = self._corner_at(87.3)

        solution = plan(garden, self._ninety_nozzle())

        (head,) = heads_at(solution, 0, 0)
        assert head.arc_rad == pytest.approx(math.radians(90))
        assert head.configuration.sprinkler_type == self._ninety_nozzle()[0]
        assert head.orientation_rad == pytest.approx(math.radians(87.3) / 2, abs=1e-9)
        evaluation = judged(garden, solution)
        assert _wetting(solution, garden) == []
        assert evaluation.beyond_outline_area_m2 >= 0.5 * 7.0**2 * math.radians(90 - 87.3) - 1e-9

    def test_a_deficit_over_the_allowance_is_planned_as_it_was(self) -> None:
        # The allowance is 3°; a corner of 86° has no head of the nozzle on its vertex.
        solution = plan(self._corner_at(86.0), self._ninety_nozzle())

        assert not heads_at(solution, 0, 0)

    def test_a_45_degree_corner_takes_the_narrow_nozzle_as_before(self) -> None:
        narrow = tuple(
            SprinklerType(
                f"narrow@{degrees}",
                3.5,
                math.radians(degrees),
                cost=10,
                sku="narrow",
                family="rotor",
                pressure_bar=3.0,
                flow_lpm=degrees / 30,
                arc_max_rad=math.radians(105),
            )
            for degrees in (45, 105)
        )

        solution = plan(self._corner_at(45), self._ninety_nozzle() + narrow)

        (head,) = heads_at(solution, 0, 0)
        assert head.configuration.sprinkler_type.sku == "narrow"


class TestTheCleanUpPass:
    def test_keeps_a_head_at_every_corner(self) -> None:
        garden = Garden(Polygon([(0, 0), (24, 0), (24, 8), (10, 8), (10, 20), (0, 20)]), ())

        solution = plan(garden)

        for x, y in garden.lawn.exterior.coords:
            assert heads_at(solution, x, y), (x, y)
        assert spill_m2(solution, garden) < 1e-6
