"""``PlacementPlanner.plan``: what a plan of a small garden promises, whichever rule built it."""

import math
import threading

import pytest
from shapely.geometry import Point, Polygon, box

from sprinkler_placement.catalog import SprinklerCatalog, offered
from sprinkler_placement.domain import (
    RELAXATION_LADDER,
    CoveragePolicy,
    Relaxation,
    Solution,
    SolverStatus,
    SprinklerType,
)
from sprinkler_placement.garden import Garden, Obstacle, ObstacleCategory
from sprinkler_placement.planner import (
    PlacementPlanner,
    SupplyTooWeakError,
    UnplannableGardenError,
)
from sprinkler_placement.supply import SupplyLimits, SupplyShortfall
from tests.sprinkler_placement.helpers import (
    dry_cells,
    judged,
    sector,
    underserved_cells,
    unpartnered_heads,
)

QUARTER = SprinklerType("quarter-2", 2.0, math.pi / 2, cost=4)
HALF = SprinklerType("half-2", 2.0, math.pi, cost=6)
FULL = SprinklerType("full-2", 2.0, math.tau, cost=10)
CATALOG = (QUARTER, HALF, FULL)
SHORT_CATALOG = (
    SprinklerType("quarter-1", 1.0, math.pi / 2, cost=2),
    SprinklerType("half-1", 1.0, math.pi, cost=3),
    SprinklerType("full-1", 1.0, math.tau, cost=5),
)
# One head reaches every cell centre of a 1 m parcel, but a second would break minimum separation.
TINY = SprinklerType("tiny", 0.45, math.tau, cost=1)


def _plan(
    parcel: Polygon,
    policy: CoveragePolicy = CoveragePolicy(),
    catalog: tuple[SprinklerType, ...] = CATALOG,
    obstacles: tuple[Obstacle, ...] = (),
    trimmed_parcel: Polygon | None = None,
    stop: threading.Event | None = None,
) -> Solution:
    planner = PlacementPlanner(cell_size_m=0.5)
    return planner.plan(
        Garden(parcel, obstacles, trimmed_parcel=trimmed_parcel), catalog, policy, stop=stop
    )


def _garden(parcel: Polygon, obstacles: tuple[Obstacle, ...] = (), trimmed_parcel: Polygon | None = None) -> Garden:
    return Garden(parcel, obstacles, trimmed_parcel=trimmed_parcel)


class TestTheLayout:
    def test_waters_every_cell_of_a_rectangle_and_plans_it_the_same_each_time(self) -> None:
        solution = _plan(box(0, 0, 4, 3))

        assert solution.status is SolverStatus.FEASIBLE
        assert solution.placements
        assert not dry_cells(box(0, 0, 4, 3), solution)
        assert _plan(box(0, 0, 4, 3)).placements == solution.placements

    def test_a_stop_signal_set_beforehand_still_ends_in_a_layout(self) -> None:
        stop = threading.Event()
        stop.set()

        solution = _plan(box(0, 0, 4, 3), stop=stop)

        assert solution.has_solution
        assert not dry_cells(box(0, 0, 4, 3), solution)

    def test_reports_placements_in_the_parcel_coordinates(self) -> None:
        # EPSG:2180 survey coordinates of a Polish parcel are six digits long.
        parcel = box(512_340.0, 301_120.0, 512_344.0, 301_123.0)

        solution = _plan(parcel)

        assert solution.placements
        for placement in solution.placements:
            assert parcel.buffer(1e-6).contains(Point(placement.point.x, placement.point.y))
        assert all(parcel.contains(Point(c.centre.x, c.centre.y)) for c in judged(parcel, solution).lawn)


class TestTheGardenItIsGiven:
    def test_waters_only_the_parcel_as_trimmed(self) -> None:
        parcel, kept = box(0, 0, 8, 3), box(0, 0, 4, 3)
        planner = PlacementPlanner(cell_size_m=0.5)

        solution = planner.plan(Garden(parcel, trimmed_parcel=kept), CATALOG)

        assert solution.has_solution
        evaluation = judged(Garden(parcel, trimmed_parcel=kept), solution)
        assert all(kept.contains(Point(c.centre.x, c.centre.y)) for c in evaluation.lawn)
        assert sum(sector(p).intersection(box(4, 0, 8, 3)).area for p in solution.placements) < 1e-6

    def test_plans_a_survey_kink_as_a_straight_edge(self) -> None:
        # The bottom edge bends 5 cm at x = 4, as surveyed boundaries often do; a kept kink would be a
        # corner, offering heads aimed along its two edges.
        kinked = _plan(Polygon([(0, 0), (4, 0.05), (8, 0), (8, 3), (0, 3)]))
        straight = _plan(box(0, 0, 8, 3))

        def stands(solution: Solution) -> list[tuple[float, ...]]:
            return sorted(
                (round(p.point.x, 6), round(p.point.y, 6), round(p.arc_rad, 6), round(p.orientation_rad, 6))
                for p in solution.placements
            )

        assert stands(kinked) == stands(straight)

    def test_no_stream_reaches_an_obstacle_of_any_category(self) -> None:
        obstacles = (
            Obstacle(box(1.0, 1.0, 2.0, 2.0), ObstacleCategory.BED),
            Obstacle(box(3.0, 1.0, 4.0, 2.0), ObstacleCategory.HARDSCAPE),
            Obstacle(box(5.0, 1.0, 6.0, 2.0), ObstacleCategory.BUILDING),
        )

        solution = _plan(box(0, 0, 7, 4), obstacles=obstacles)

        assert solution.has_solution
        lawn = judged(_garden(box(0, 0, 7, 4), obstacles), solution).lawn
        for obstacle in obstacles:
            assert sum(sector(p).intersection(obstacle.outline).area for p in solution.placements) < 1e-6
            assert not any(obstacle.outline.contains(Point(cell.centre.x, cell.centre.y)) for cell in lawn)

    def test_refuses_a_garden_it_cannot_interpret(self) -> None:
        bowtie = Polygon([(1, 1), (3, 3), (3, 1), (1, 3)])
        garden = Garden(box(0, 0, 6, 4), (Obstacle(bowtie, ObstacleCategory.BED),))

        with pytest.raises(UnplannableGardenError, match="crosses itself"):
            PlacementPlanner().plan(garden, CATALOG)


class TestTheRules:
    def test_every_cell_gets_two_streams_and_no_two_heads_crowd_or_stand_alone(self) -> None:
        solution = _plan(box(0, 0, 4, 4), catalog=SHORT_CATALOG)
        heads = solution.placements

        evaluation = judged(box(0, 0, 4, 4), solution)
        assert all(cell.streams >= 2 for cell in evaluation.lawn)
        assert not underserved_cells(box(0, 0, 4, 4), solution)
        assert len(heads) > 1
        policy = CoveragePolicy()
        for index, head in enumerate(heads):
            distances = [
                (math.dist((head.point.x, head.point.y), (other.point.x, other.point.y)), other)
                for other_index, other in enumerate(heads)
                if other_index != index
            ]
            # Minimum separation is half the smaller throw; every head has a partner within head-to-head.
            assert all(d >= 0.5 * min(head.throw_m, other.throw_m) for d, other in distances)
            assert any(
                policy.heads_top_each_other_up(d, head.throw_m, other.throw_m) for d, other in distances
            )
        assert not unpartnered_heads(box(0, 0, 4, 4), solution)

    def test_reports_an_edge_cell_that_gets_only_one_stream(self) -> None:
        solution = _plan(box(0, 0, 1, 1), catalog=(TINY,))

        assert len(solution.placements) == 1
        assert not dry_cells(box(0, 0, 1, 1), solution)
        evaluation = judged(box(0, 0, 1, 1), solution)
        assert {cell.centre for cell in underserved_cells(box(0, 0, 1, 1), solution)} == {
            cell.centre for cell in evaluation.lawn
        }

    def test_gives_up_the_rules_in_the_order_of_the_ladder(self) -> None:
        assert RELAXATION_LADDER == (
            Relaxation.OVERLAP_TARGET,
            Relaxation.SPACING,
            Relaxation.ABANDONED_LAWN,
        )
        # Only two heads 1 m apart can water this lawn, too far apart to top each other up. With
        # abandoned lawn first on the ladder, the plan leaves lawn dry instead of giving up spacing.
        policy = CoveragePolicy(
            overlap_target=1,
            relaxation_order=(
                Relaxation.ABANDONED_LAWN,
                Relaxation.OVERLAP_TARGET,
                Relaxation.SPACING,
            ),
        )

        solution = _plan(box(0, 0, 1, 2), policy, catalog=(TINY,))

        assert dry_cells(box(0, 0, 1, 2), solution, policy)
        assert not underserved_cells(box(0, 0, 1, 2), solution, policy)
        assert not unpartnered_heads(box(0, 0, 1, 2), solution, policy)


def _ring() -> Obstacle:
    """A building ring thicker than any throw, round a 1 m courtyard of lawn."""
    ring = Polygon(box(2, 2, 8, 8).exterior.coords, [list(box(4, 4, 5, 5).exterior.coords)])
    return Obstacle(ring, ObstacleCategory.BUILDING)


class TestAbandonedLawn:
    @pytest.mark.parametrize(
        ("parcel", "options"),
        [
            pytest.param(box(0, 0, 1, 1), {}, id="parcel edge"),
            pytest.param(
                box(0, 0, 4, 4),
                {"obstacles": (Obstacle(box(0, 0.5, 4, 4), ObstacleCategory.BED),)},
                id="bed beside a strip of lawn",
            ),
            pytest.param(box(0, 0, 10, 10), {"obstacles": (_ring(),)}, id="building ring"),
            pytest.param(box(0, 0, 10, 10), {"trimmed_parcel": box(4, 4, 5, 5)}, id="cut-away ground"),
        ],
    )
    def test_leaves_dry_the_lawn_no_legal_stream_can_reach(
        self, parcel: Polygon, options: dict
    ) -> None:
        solution = _plan(parcel, **options)

        assert solution.has_solution
        assert dry_cells(_garden(parcel, **options), solution)

    def test_the_cap_turns_too_much_abandoned_lawn_into_no_plan(self) -> None:
        solution = _plan(box(0, 0, 1, 1), CoveragePolicy(max_abandoned_fraction=0.5))

        assert solution.status is SolverStatus.UNKNOWN
        assert not solution.placements
        assert solution.areas == ()


def _family(
    name: str, throw: float, pressure_bar: float, flow_lpm: float, cost: int = 10
) -> tuple[SprinklerType, ...]:
    """A nozzle family at one pressure, with a quarter, half and full circle at one throw."""
    return tuple(
        SprinklerType(
            f"{name}-{arc:.2f}", throw, arc, cost=cost, family=name, pressure_bar=pressure_bar, flow_lpm=flow_lpm
        )
        for arc in (math.pi / 2, math.pi, math.tau)
    )


class TestWithASupply:
    """Placement offers only what the supply can run."""

    GARDEN = Garden(box(0, 0, 24, 16), ())
    # The long throw at a high pressure and flow wins on head count; the short one is the fallback.
    LONG = _family("long", 6.0, pressure_bar=3.5, flow_lpm=12.0)
    SHORT = _family("short", 3.0, pressure_bar=2.0, flow_lpm=4.0)

    @classmethod
    def _plan(cls, supply: SupplyLimits | None) -> Solution:
        planner = PlacementPlanner(cell_size_m=0.5)
        return planner.plan(cls.GARDEN, (*cls.LONG, *cls.SHORT), supply=supply)

    @staticmethod
    def _families(solution: Solution) -> set[str | None]:
        return {p.configuration.sprinkler_type.family for p in solution.placements}

    def test_the_long_throw_wins_unless_the_supply_cannot_run_it(self) -> None:
        assert self._families(self._plan(None)) == {"long"}
        # A supply that rules nothing out changes nothing.
        assert self._plan(SupplyLimits(flow_lpm=1000, pressure_bar=25)).placements == self._plan(None).placements

        by_pressure = self._plan(SupplyLimits(flow_lpm=60, pressure_bar=2.5))
        # 20 l/min: a zone draws 20, a head 10 at most; the long type draws 12.
        by_flow = self._plan(SupplyLimits(flow_lpm=20, pressure_bar=4.0))

        for solution in (by_pressure, by_flow):
            assert solution.placements
            assert self._families(solution) == {"short"}
            assert all(area.operating_point.pressure_bar <= 2.5 for area in solution.areas)

    def test_a_supply_below_every_type_is_refused_with_what_it_lacks(self) -> None:
        with pytest.raises(SupplyTooWeakError) as pressure:
            self._plan(SupplyLimits(flow_lpm=60, pressure_bar=1.5))
        with pytest.raises(SupplyTooWeakError) as flow:
            self._plan(SupplyLimits(flow_lpm=6, pressure_bar=4.0))

        assert pressure.value.shortfall == SupplyShortfall("pressure_too_low", needed=2.0)
        assert flow.value.shortfall == SupplyShortfall("flow_too_low", needed=pytest.approx(4 / 0.5))

    def test_a_garden_that_cannot_be_planned_is_refused_for_that_first(self) -> None:
        bowtie = Polygon([(1, 1), (3, 3), (3, 1), (1, 3)])
        garden = Garden(box(0, 0, 6, 4), (Obstacle(bowtie, ObstacleCategory.BED),))

        with pytest.raises(UnplannableGardenError):
            PlacementPlanner().plan(garden, self.SHORT, supply=SupplyLimits(flow_lpm=60, pressure_bar=0.5))

    def test_the_real_catalog_plans_a_garden_within_a_weak_supply(self) -> None:
        supply = SupplyLimits(flow_lpm=15, pressure_bar=2.5)
        catalog = offered(SprinklerCatalog().load())
        planner = PlacementPlanner(cell_size_m=0.5)

        solution = planner.plan(Garden(box(0, 0, 16, 10), ()), catalog, supply=supply)

        assert solution.placements
        assert all(p.configuration.sprinkler_type.pressure_bar <= 2.5 for p in solution.placements)
        assert all(p.configuration.sprinkler_type.flow_lpm <= 7.5 for p in solution.placements)
