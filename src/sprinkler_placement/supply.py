"""What a supply lets placement offer: its pressure, and the flow a zone and a head may draw.

Placement never tries an operating point above the supply's pressure, with no
margin for losses. A zone draws a share of the supply's flow, all of it unless the
supply is a connection to the mains, and a head drawing more than half a zone is
never placed. Zoning reads the zone's flow from ``SupplyLimits`` too
(``zoning.zone_heads``).
"""

from __future__ import annotations

import math
from collections.abc import Sequence
from dataclasses import dataclass, replace
from typing import Literal

from sprinkler_placement.domain import SprinklerType
from sprinkler_placement.nozzle import NozzleKey, nozzle_key

# The share of the supply's flow a zone may draw. Only a water meter has a margin on its flow, so
# only a connection to the mains lowers it (``MAINS_ZONE_FLOW_FRACTION``).
ZONE_FLOW_FRACTION = 1.0
# Of a zone's flow: a bigger head would have to stand alone on a valve of its own (Rain Bird, p. 48).
# The half itself is our own choice.
HEAD_FLOW_FRACTION = 0.5
# Slack for comparing a published figure with a limit worked out from the owner's.
_TOLERANCE = 1e-9

type ShortfallKind = Literal["pressure_too_low", "flow_too_low"]
@dataclass(frozen=True, slots=True)
class SupplyShortfall:
    """Why no sprinkler type of a catalog can run on a supply.

    ``needed`` is, for ``pressure_too_low``, the lowest pressure in bar at which any type
    runs, and for ``flow_too_low`` the smallest supply flow in l/min on which a type at or
    below the supply's pressure could run.
    """

    kind: ShortfallKind
    needed: float


@dataclass(frozen=True, slots=True)
class SupplyLimits:
    """The flow and pressure at the source, with the shares of flow a zone and a head may draw.

    ``zone_flow_fraction`` is the share of the supply's flow one zone may draw, and
    ``head_flow_fraction`` the share of a zone's flow one head may draw.
    """

    flow_lpm: float
    pressure_bar: float
    zone_flow_fraction: float = ZONE_FLOW_FRACTION
    head_flow_fraction: float = HEAD_FLOW_FRACTION

    def __post_init__(self) -> None:
        if not (math.isfinite(self.flow_lpm) and self.flow_lpm > 0):
            raise ValueError("flow_lpm must be positive")
        if not (math.isfinite(self.pressure_bar) and self.pressure_bar > 0):
            raise ValueError("pressure_bar must be positive")
        for name in ("zone_flow_fraction", "head_flow_fraction"):
            if not 0 < getattr(self, name) <= 1:
                raise ValueError(f"{name} must be in the interval (0, 1]")

    @property
    def zone_flow_lpm(self) -> float:
        """The most one zone may draw."""
        return self.zone_flow_fraction * self.flow_lpm

    @property
    def head_flow_lpm(self) -> float:
        """The most one head may draw."""
        return self.head_flow_fraction * self.zone_flow_lpm

    def runs(self, sprinkler: SprinklerType) -> bool:
        """Whether placement may offer the type: its pressure and its flow fit.

        A type that states no pressure or no flow has nothing to rule it out on.
        """
        return self._within_pressure(sprinkler) and (
            sprinkler.flow_lpm is None or sprinkler.flow_lpm <= self.head_flow_lpm + _TOLERANCE
        )

    def runnable(self, sprinkler_types: Sequence[SprinklerType]) -> tuple[SprinklerType, ...]:
        """Return the types that run, in the order given.

        An adjustable nozzle with a row that does not run is not opened wider than the widest row
        that does: set between published arcs it draws more than the narrower row's flow,
        which may be over the head limit.
        """
        kept = tuple(sprinkler for sprinkler in sprinkler_types if self.runs(sprinkler))
        widest: dict[NozzleKey, float] = {}
        for sprinkler in kept:
            key = nozzle_key(sprinkler)
            widest[key] = max(widest.get(key, 0.0), sprinkler.arc_rad)
        cut = {nozzle_key(sprinkler) for sprinkler in sprinkler_types if not self.runs(sprinkler)}
        return tuple(
            replace(sprinkler, arc_max_rad=widest[key])
            if (key := nozzle_key(sprinkler)) in cut
            and sprinkler.arc_max_rad is not None
            and sprinkler.arc_max_rad > widest[key] + _TOLERANCE
            else sprinkler
            for sprinkler in kept
        )

    def shortfall(self, sprinkler_types: Sequence[SprinklerType]) -> SupplyShortfall | None:
        """Say why no type runs, or ``None`` while at least one does."""
        if not sprinkler_types:
            raise ValueError("the sprinkler catalog must not be empty")
        if self.runnable(sprinkler_types):
            return None
        under_pressure = [sprinkler for sprinkler in sprinkler_types if self._within_pressure(sprinkler)]
        if not under_pressure:
            return SupplyShortfall(
                "pressure_too_low",
                min(sprinkler.pressure_bar for sprinkler in sprinkler_types if sprinkler.pressure_bar is not None),
            )
        smallest_head = min(sprinkler.flow_lpm for sprinkler in under_pressure if sprinkler.flow_lpm is not None)
        return SupplyShortfall(
            "flow_too_low", smallest_head / (self.zone_flow_fraction * self.head_flow_fraction)
        )

    def _within_pressure(self, sprinkler: SprinklerType) -> bool:
        return sprinkler.pressure_bar is None or sprinkler.pressure_bar <= self.pressure_bar + _TOLERANCE
