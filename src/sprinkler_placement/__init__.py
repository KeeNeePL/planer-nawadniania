"""Cost-optimal sprinkler placement on real garden parcels.

``PlacementPlanner`` is the entry point: it takes a ``Garden`` in world
coordinates, a sprinkler catalog and a ``CoveragePolicy``, and returns a
validated ``Solution``. A ``Garden`` is built in code or read from JSON by ``persistence``.
"""

from sprinkler_placement.catalog import (
    DEFAULT_MANUFACTURER,
    CatalogError,
    SprinklerCatalog,
    offered,
)
from sprinkler_placement.domain import (
    RELAXATION_LADDER,
    Area,
    Blocker,
    CellKind,
    Configuration,
    CoveragePolicy,
    OperatingPoint,
    Placement,
    Point,
    Relaxation,
    Solution,
    SolverStatus,
    SprinklerType,
    WateredCell,
)
from sprinkler_placement.garden import (
    Garden,
    GardenIssue,
    IssueKind,
    Obstacle,
    ObstacleCategory,
    Outline,
    ShapeRef,
)
from sprinkler_placement.persistence import (
    GardenFormatError,
    garden_from_json,
    garden_to_json,
)
from sprinkler_placement.planner import (
    PlacementPlanner,
    PlanValidationError,
    UnplannableGardenError,
)

__all__ = [
    "RELAXATION_LADDER",
    "Area",
    "Blocker",
    "CellKind",
    "Configuration",
    "CatalogError",
    "CoveragePolicy",
    "DEFAULT_MANUFACTURER",
    "Garden",
    "GardenFormatError",
    "GardenIssue",
    "IssueKind",
    "Obstacle",
    "ObstacleCategory",
    "OperatingPoint",
    "Outline",
    "Placement",
    "PlacementPlanner",
    "PlanValidationError",
    "Point",
    "Relaxation",
    "ShapeRef",
    "Solution",
    "SolverStatus",
    "SprinklerCatalog",
    "SprinklerType",
    "UnplannableGardenError",
    "WateredCell",
    "garden_from_json",
    "garden_to_json",
    "offered",
]
