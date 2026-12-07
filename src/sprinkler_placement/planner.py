"""The placement pipeline behind one entry point, in world terms."""

from __future__ import annotations

from dataclasses import dataclass

import numpy as np
from numpy.typing import NDArray
from shapely.affinity import translate
from shapely.geometry import Polygon

from sprinkler_placement.area_division import divide_into_areas
from sprinkler_placement.candidates import OrientationSet
from sprinkler_placement.construction import PlacementConstruction
from sprinkler_placement.domain import (
    Area,
    CoveragePolicy,
    Placement,
    Point,
    Solution,
    SolverStatus,
    SprinklerType,
    StopSignal,
)
from sprinkler_placement.garden import Garden, GardenIssue, Outline, ShapeRef
from sprinkler_placement.grid import GardenGrid
from sprinkler_placement.lawn_pieces import LawnPieces
from sprinkler_placement.legality import StreamLegality
from sprinkler_placement.supply import SupplyLimits, SupplyShortfall
from sprinkler_placement.surface import Surface
from sprinkler_placement.validation import SolutionValidator


class PlanValidationError(RuntimeError):
    """The construction returned a plan that breaks a rule it was never allowed to relax."""


class UnplannableGardenError(ValueError):
    """The garden has a problem that stops it from being planned."""

    def __init__(self, issues: tuple[GardenIssue, ...]) -> None:
        self.issues = issues
        details = "; ".join(
            issue.kind.value
            if issue.shape is None
            else f"{_shape_name(issue.shape)}: {issue.kind.value}"
            for issue in issues
        )
        super().__init__(f"the garden cannot be planned: {details}")


class SupplyTooWeakError(ValueError):
    """No sprinkler type of the catalog can run on the supply."""

    def __init__(self, shortfall: SupplyShortfall) -> None:
        self.shortfall = shortfall
        super().__init__(f"the supply is too weak for the catalog: {shortfall.kind}")


def _shape_name(shape: ShapeRef) -> str:
    return shape.value if isinstance(shape, Outline) else f"obstacle {shape}"


@dataclass(frozen=True, slots=True)
class _Scene:
    """What the construction works from, in local coordinates, plus the shift back to the world.

    ``overlap_targets`` is indexed like the lawn cells of the raster.
    """

    grid: GardenGrid
    lawn: LawnPieces
    legality: StreamLegality
    overlap_targets: NDArray[np.int64]
    policy: CoveragePolicy
    sprinkler_types: tuple[SprinklerType, ...]
    minimum_x: float
    minimum_y: float

    @property
    def lawn_cell_count(self) -> int:
        return int(self.overlap_targets.shape[0])


@dataclass(frozen=True, slots=True)
class _DividedArea:
    """An area of a lawn piece: its outline, in the planner's frame, and the piece's number."""

    piece: int
    outline: Polygon


class PlacementPlanner:
    """Turn a garden and a sprinkler catalog into a validated placement plan.

    ``cell_size_m`` is the coverage raster resolution; it trades accuracy for solve time.
    The construction places the heads the way an installer does and ends by itself.
    The construction's sites inside the lawn stand on rows spaced by the throws of each area's
    operating point and aligned with the area's edge heads. The constants ``DRY_TOLERANCE``,
    ``SMALL_AREA_M2`` of ``construction`` fix the share of an area's lawn
    an operating point may leave dry beyond the fewest any leaves and the size under which an
    area keeps to its neighbours' operating points.
    """

    def __init__(self, cell_size_m: float = 0.5) -> None:
        if cell_size_m <= 0:
            raise ValueError("cell_size_m must be positive")
        self._cell_size_m = cell_size_m
        self._orientations = OrientationSet()

    def plan(
        self,
        garden: Garden,
        sprinkler_types: tuple[SprinklerType, ...],
        policy: CoveragePolicy = CoveragePolicy(),
        stop: StopSignal | None = None,
        supply: SupplyLimits | None = None,
    ) -> Solution:
        """Place heads on the garden's lawn under ``policy``.

        A garden whose validation finds a blocking issue is refused with
        ``UnplannableGardenError``.

        Given a ``supply``, only the sprinkler types it can run are offered: none above its
        pressure, none drawing more than half a zone's flow. When none of
        ``sprinkler_types`` runs on it, the plan is refused with ``SupplyTooWeakError``.
        Without a supply, every type is offered.

        The plan comes from the construction and is one ``FEASIBLE`` layout. ``stop``, once set,
        ends the search for a better (nozzle family, pressure) pair in each area after the first
        pair it has tried. A layout over the abandoned-lawn allowance is returned as ``UNKNOWN`` without
        heads.
        """
        if not sprinkler_types:
            raise ValueError("the sprinkler catalog must not be empty")
        blocking = garden.blocking_issues()
        if blocking:
            raise UnplannableGardenError(blocking)
        if supply is not None:
            shortfall = supply.shortfall(sprinkler_types)
            if shortfall is not None:
                raise SupplyTooWeakError(shortfall)
            sprinkler_types = supply.runnable(sprinkler_types)
        surface = Surface.of(garden, self._cell_size_m, policy)
        scene = self._scene(surface, sprinkler_types, policy)
        return self._plan_with_construction(scene, stop)

    def _scene(
        self,
        surface: Surface,
        sprinkler_types: tuple[SprinklerType, ...],
        policy: CoveragePolicy,
    ) -> _Scene:
        """Build what the construction works from."""
        return _Scene(
            surface.grid,
            surface.lawn,
            surface.legality,
            surface.overlap_targets,
            policy,
            sprinkler_types,
            surface.minimum_x,
            surface.minimum_y,
        )

    def _plan_with_construction(self, shared: _Scene, stop: StopSignal | None) -> Solution:
        """Build the layout the way an installer does: edges first, then the middle.

        The construction judges legality and coverage only where it looks. It ends by itself.
        """
        lawn_x, lawn_y = shared.grid.lawn_centres()
        construction = PlacementConstruction(
            shared.legality,
            shared.policy,
            self._orientations,
            lawn_x,
            lawn_y,
            shared.overlap_targets,
        )
        divided = [
            _DividedArea(piece, area)
            for piece, polygon in enumerate(shared.lawn.polygons, start=1)
            for area in divide_into_areas(polygon)
        ]
        built = construction.build(
            [divided_area.outline for divided_area in divided],
            shared.lawn.polygons,
            shared.sprinkler_types,
            stop,
        )
        report = SolutionValidator().validate(
            built.placements,
            shared.grid,
            shared.lawn,
            shared.legality,
            shared.policy,
            shared.overlap_targets,
        )
        if len(report.abandoned_cells) > shared.policy.abandoned_allowance(
            shared.lawn_cell_count
        ):
            return Solution(SolverStatus.UNKNOWN)
        if not report.is_valid:
            raise PlanValidationError(
                "plan breaks a hard rule: "
                f"wetted {[blocker.label for blocker in report.wetted_blockers]}, "
                f"crowded pairs {report.crowded_pairs[:5]}"
            )
        areas = tuple(
            Area(
                translate(divided[chosen.area].outline, shared.minimum_x, shared.minimum_y),
                divided[chosen.area].piece,
                chosen.operating_point,
            )
            for chosen in built.areas
        )
        world_placements = tuple(
            Placement(
                placement.configuration,
                Point(placement.point.x + shared.minimum_x, placement.point.y + shared.minimum_y),
            )
            for placement in built.placements
        )
        return Solution(SolverStatus.FEASIBLE, world_placements, areas)
