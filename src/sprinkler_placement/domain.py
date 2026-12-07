"""Domain objects shared by geometry and optimization modules."""

from __future__ import annotations

import math
from dataclasses import dataclass
from enum import Enum, IntEnum
from typing import Protocol

from shapely.geometry import Polygon


@dataclass(frozen=True, slots=True)
class Point:
    """A point in world coordinates, measured in meters."""

    x: float
    y: float

    def distance_to(self, other: Point) -> float:
        """Return the Euclidean distance to another point."""
        return math.hypot(self.x - other.x, self.y - other.y)


class CellKind(IntEnum):
    """What one raster cell holds: lawn, or one kind of obstacle.

    Every obstacle carries two independent properties, whether spray may reach
    it and whether a trench may run through it. ``OUTSIDE`` is the world
    beyond the trimmed parcel.
    """

    LAWN = 1
    BED = 2
    HARDSCAPE = 3
    BUILDING = 4
    OUTSIDE = 5

    @property
    def allows_spray(self) -> bool:
        """Whether water may land on this cell."""
        return self is CellKind.LAWN

    @property
    def allows_digging(self) -> bool:
        """Whether a trench may cross this cell."""
        return self in {CellKind.LAWN, CellKind.BED, CellKind.HARDSCAPE}

    @property
    def dig_cost_multiplier(self) -> float | None:
        """Return how much dearer a trench is here, or ``None`` where forbidden."""
        return _DIG_COST_MULTIPLIERS.get(self)

    @property
    def label(self) -> str:
        """Return a human-readable name for reports."""
        return "outside the parcel" if self is CellKind.OUTSIDE else self.name.lower()


class Blocker(IntEnum):
    """A shape in the way of a stream: the ground it would wet beyond the lawn.

    Named as the owner drew the garden, not as the raster sees it: the parcel
    edge and cut-away ground are both raster ``OUTSIDE``, but are different
    shapes to the owner.
    """

    PARCEL_EDGE = 1
    CUT_AWAY_GROUND = 2
    BED = 3
    HARDSCAPE = 4
    BUILDING = 5

    @property
    def label(self) -> str:
        """Return the shape in words, as it follows "blocked by"."""
        return _BLOCKER_LABELS[self]


_BLOCKER_LABELS = {
    Blocker.PARCEL_EDGE: "the parcel edge",
    Blocker.CUT_AWAY_GROUND: "cut-away ground",
    Blocker.BED: "a bed",
    Blocker.HARDSCAPE: "hardscape",
    Blocker.BUILDING: "a building",
}


# Routing is the only consumer. The hardscape figure prices lifting
# and relaying paving against open ground: KNR labour norms put it at about
# 2-3x a lawn trench.
_DIG_COST_MULTIPLIERS = {
    CellKind.LAWN: 1.0,
    CellKind.BED: 1.0,
    CellKind.HARDSCAPE: 3.0,
}


class Relaxation(str, Enum):
    """One rung of the relaxation ladder: a rule a plan may give up."""

    OVERLAP_TARGET = "overlap target"
    SPACING = "head-to-head spacing"
    ABANDONED_LAWN = "abandoned lawn"


RELAXATION_LADDER: tuple[Relaxation, ...] = (
    Relaxation.OVERLAP_TARGET,
    Relaxation.SPACING,
    Relaxation.ABANDONED_LAWN,
)


# How precisely a head can be set out on the ground: 2 cm. Our own assumption, with no source of its
# own. A plan keeps positions to the millimetre, and an installer pegging heads out
# with a tape and a string line cannot do better than a centimetre or two; the evaluation forgives
# the same 2 cm (``evaluation.EVALUATION_SLACK_M``) and the corner allowance takes it as the reach of a head on
# a vertex. It is the one tolerance head-to-head spacing is judged to, in placement, the clean-up and
# validation alike: two heads this far past head-to-head reach still partner. A sourced allowance of
# 10% of the spacing (Texas 30 TAC section 344.62, Rain Bird p. 43) is not adopted: on the gardens
# it was tried on, it saved one head in one plan and cost another plan more.
SETTING_OUT_SLACK_M = 0.02

# How much narrower than a nozzle's narrowest arc a corner of the lawn may be and still take that
# nozzle: the stream then crosses each edge by at most R sin(deficit / 2), about
# 0.28 m at the 10.7 m of an MP3500. Our own assumption: no source gives such an allowance.
CORNER_ARC_ALLOWANCE_RAD = math.radians(3.0)


@dataclass(frozen=True, slots=True)
class CoveragePolicy:
    """The watering rules a plan is held to, and the order they give way in.

    Every lawn cell centre needs ``overlap_target`` streams, edges included.
    Every head needs another head within ``head_to_head_factor`` of
    the smaller throw (give or take ``SETTING_OUT_SLACK_M``), unless it is the only
    head in its connected lawn region, and no two heads may sit closer than
    ``min_separation_factor`` of the smaller throw. ``None`` or zero disables a spacing rule.
    ``slack_m`` is how far a spacing rule may be missed and still count as kept: placement allows
    none, while judging heads an owner left or a plan stored rounded allows a little (``evaluation.py``).

    When a garden cannot meet every rule, rules are given up in
    ``relaxation_order``, earliest first; each rung outweighs everything
    below it combined. ``max_abandoned_fraction`` caps the lawn a plan may
    leave dry, and a plan that would need more is reported ``UNKNOWN``.
    Obstacles, the parcel edge and minimum separation are never relaxed.
    """

    overlap_target: int = 2
    head_to_head_factor: float | None = 1.0
    min_separation_factor: float = 0.5
    max_abandoned_fraction: float = 1.0
    relaxation_order: tuple[Relaxation, ...] = RELAXATION_LADDER
    slack_m: float = 0.0

    def __post_init__(self) -> None:
        if self.overlap_target < 1:
            raise ValueError("overlap_target must be at least 1")
        if self.min_separation_factor < 0:
            raise ValueError("min_separation_factor must be non-negative")
        if self.head_to_head_factor is not None and (
            self.head_to_head_factor <= self.min_separation_factor
        ):
            raise ValueError(
                "head_to_head_factor must exceed min_separation_factor"
            )
        if not 0.0 <= self.max_abandoned_fraction <= 1.0:
            raise ValueError("max_abandoned_fraction must be within [0, 1]")
        if sorted(self.relaxation_order) != sorted(RELAXATION_LADDER):
            raise ValueError("relaxation_order must name every rung exactly once")
        if self.slack_m < 0:
            raise ValueError("slack_m must be non-negative")

    def abandoned_allowance(self, lawn_cell_count: int) -> int:
        """Return how many lawn cells the plan may abandon."""
        return int(self.max_abandoned_fraction * lawn_cell_count)

    def heads_are_too_close(
        self, distance_m: float, first_radius_m: float, second_radius_m: float
    ) -> bool:
        """Whether two heads break minimum separation."""
        limit_m = self.min_separation_factor * min(first_radius_m, second_radius_m)
        return distance_m < limit_m - self.slack_m

    def heads_top_each_other_up(
        self, distance_m: float, first_radius_m: float, second_radius_m: float
    ) -> bool:
        """Whether two heads are close enough to count as head-to-head."""
        reach_m = self.head_to_head_reach_m(min(first_radius_m, second_radius_m))
        return reach_m is None or distance_m <= reach_m

    @property
    def head_to_head_slack_m(self) -> float:
        """How far past ``head_to_head_factor`` of the smaller throw two heads may stand and still
        count as head-to-head: the setting-out slack, or ``slack_m`` if that is more."""
        return max(SETTING_OUT_SLACK_M, self.slack_m)

    def head_to_head_reach_m(self, throw_m: float) -> float | None:
        """How far from a head a partner may stand, the smaller throw of the two being
        ``throw_m``; ``None`` without a head-to-head rule."""
        if self.head_to_head_factor is None:
            return None
        return self.head_to_head_factor * throw_m + self.head_to_head_slack_m


@dataclass(frozen=True, slots=True)
class SprinklerType:
    """One nozzle at one arc and one pressure.

    ``cost`` is in grosze (PLN including VAT). The product fields default to empty so a
    bare type with a throw, an arc and a cost can still be built for fixtures.
    ``arc_max_rad`` is the widest arc the nozzle can be set to, equal to ``arc_rad`` when it
    is fixed. ``offered`` says whether new plans may use the type.
    """

    type_id: str
    radius_m: float
    arc_rad: float
    cost: int
    manufacturer: str = ""
    sku: str = ""
    family: str = ""
    pressure_bar: float | None = None
    flow_lpm: float | None = None
    precip_square_mmh: float | None = None
    precip_triangular_mmh: float | None = None
    arc_max_rad: float | None = None
    radius_reduction_max: float | None = None
    offered: bool = True

    def __post_init__(self) -> None:
        if not self.type_id:
            raise ValueError("type_id must not be empty")
        if self.radius_m <= 0:
            raise ValueError("radius_m must be positive")
        if not 0 < self.arc_rad <= math.tau:
            raise ValueError("arc_rad must be in the interval (0, 2π]")
        if self.cost < 0:
            raise ValueError("cost must be non-negative")

    @property
    def is_full_circle(self) -> bool:
        """Whether the head waters in every direction."""
        return math.isclose(self.arc_rad, math.tau)

    @property
    def operating_point(self) -> OperatingPoint:
        """The family and pressure the type belongs to."""
        return OperatingPoint(self.family, self.pressure_bar)


@dataclass(frozen=True, slots=True)
class Configuration:
    """One sprinkler type and the direction its arc is aimed in."""

    sprinkler_type: SprinklerType
    orientation_rad: float

    @property
    def type_id(self) -> str:
        """Return the selected sprinkler type identifier."""
        return self.sprinkler_type.type_id


@dataclass(frozen=True, slots=True)
class Placement:
    """A selected sprinkler configuration at a world-coordinate point."""

    configuration: Configuration
    point: Point

    @property
    def throw_m(self) -> float:
        """Return the head's throw."""
        return self.configuration.sprinkler_type.radius_m

    @property
    def arc_rad(self) -> float:
        """Return the head's arc."""
        return self.configuration.sprinkler_type.arc_rad

    @property
    def orientation_rad(self) -> float:
        """Return the direction the arc is aimed in."""
        return self.configuration.orientation_rad


class StopSignal(Protocol):
    """Anything a caller can set to end the search, such as ``threading.Event``."""

    def is_set(self) -> bool: ...


class SolverStatus(str, Enum):
    """How planning ended: with a layout, or without one."""

    FEASIBLE = "feasible"
    # The layout would leave more lawn dry than the policy allows, so no heads are returned.
    UNKNOWN = "unknown"


@dataclass(frozen=True, slots=True)
class WateredCell:
    """How one lawn cell centre fares under the plan."""

    centre: Point
    streams: int
    overlap_target: int


@dataclass(frozen=True, slots=True)
class OperatingPoint:
    """A nozzle family at one pressure: what an area's heads all come from."""

    family: str
    pressure_bar: float | None


@dataclass(frozen=True, slots=True)
class Area:
    """A part of a lawn piece that was planned on its own, in world coordinates.

    ``piece`` counts the lawn pieces from 1. ``operating_point`` is the family and pressure
    every head standing in the area carries.
    """

    outline: Polygon
    piece: int
    operating_point: OperatingPoint


@dataclass(frozen=True, slots=True)
class Solution:
    """A placement plan in world terms: the heads, and the areas they were planned in.

    ``areas`` names the areas the construction planned and the operating point each took; it is
    empty when no layout was built. How the heads water the lawn is judged by ``evaluate``.
    """

    status: SolverStatus
    placements: tuple[Placement, ...] = ()
    areas: tuple[Area, ...] = ()

    @property
    def has_solution(self) -> bool:
        """Whether planning returned a layout."""
        return self.status is SolverStatus.FEASIBLE
