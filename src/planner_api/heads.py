"""Heads the owner edits: finding what a head throws and draws from the nozzle and arc they left it at."""

from __future__ import annotations

import math
from collections.abc import Sequence
from dataclasses import dataclass, replace

from planner_api.layout import Head
from sprinkler_placement.domain import Configuration, Placement, Point, SprinklerType
from sprinkler_placement.nozzle import Nozzle

# An arc this close to a published one is that one: the owner's figure went through a rounding.
_ARC_SNAP_DEG = 0.05
# A throw this close to an end of the adjustment range is at it: the plan stores throws as it set them,
# and a figure may have gone through a rounding on its way back.
_THROW_TOLERANCE_M = 1e-6


class UnknownNozzleError(LookupError):
    """No sprinkler type of the catalog is this nozzle at this pressure."""


class ArcUnavailableError(ValueError):
    """The nozzle publishes nothing at this arc: it is outside the span of its rows."""


class ThrowOutOfRangeError(ValueError):
    """The throw is outside what the nozzle can be set to: from its catalog throw down by its radius reduction."""


@dataclass(frozen=True, slots=True)
class HeadSpec:
    """A head as the owner leaves it: where it stands, its nozzle and pressure, where it points and how wide.

    ``throw_m`` is the throw the head is set to; ``None`` is the nozzle's catalog throw at the arc.
    """

    id: str
    x: float
    y: float
    nozzle_id: str
    pressure_bar: float | None
    orientation_deg: float
    arc_deg: float
    throw_m: float | None = None


def spec_of(head: Head) -> HeadSpec:
    return HeadSpec(
        head.id, head.x, head.y, head.nozzle_id, head.pressure_bar, head.orientation_deg, head.arc_deg, head.throw_m
    )


def nozzle_of(sprinkler_types: Sequence[SprinklerType], nozzle_id: str, pressure_bar: float | None) -> Nozzle:
    """Return the nozzle of the catalog with this id (its SKU, or its type id for a type without one)
    at this pressure; ``UnknownNozzleError`` when there is none."""
    rows = [
        sprinkler
        for sprinkler in sprinkler_types
        if (sprinkler.sku or sprinkler.type_id) == nozzle_id and sprinkler.pressure_bar == pressure_bar
    ]
    if not rows:
        raise UnknownNozzleError(nozzle_id)
    return Nozzle(tuple(sorted(rows, key=lambda row: row.arc_rad)))


def placement_of(spec: HeadSpec, sprinkler_types: Sequence[SprinklerType]) -> Placement:
    """Return the head as a placement: its nozzle set to its arc, throwing and drawing what the
    manufacturer publishes for it, turned down to the throw it is set to.

    Raises ``UnknownNozzleError``, ``ArcUnavailableError`` or ``ThrowOutOfRangeError``.
    """
    nozzle = nozzle_of(sprinkler_types, spec.nozzle_id, spec.pressure_bar)
    sprinkler = _published_near(nozzle, spec.arc_deg) or nozzle.at(math.radians(spec.arc_deg))
    if sprinkler is None:
        raise ArcUnavailableError(f"{spec.nozzle_id} has no setting at {spec.arc_deg}°")
    if spec.throw_m is not None:
        sprinkler = _set_to_throw(sprinkler, spec.throw_m)
    return Placement(Configuration(sprinkler, math.radians(spec.orientation_deg)), Point(spec.x, spec.y))


def _set_to_throw(sprinkler: SprinklerType, throw_m: float) -> SprinklerType:
    """Return the sprinkler set to the throw: itself at its catalog throw, else a copy with only the throw
    changed. Only a nozzle with a radius reduction can be set below its catalog throw, and by no more than that.

    Raises ``ThrowOutOfRangeError`` for a throw outside that range; it is refused, not clamped.
    """
    longest = sprinkler.radius_m
    shortest = longest * (1 - (sprinkler.radius_reduction_max or 0.0))
    if not shortest - _THROW_TOLERANCE_M <= throw_m <= longest + _THROW_TOLERANCE_M:
        raise ThrowOutOfRangeError(f"{sprinkler.sku or sprinkler.type_id} cannot be set to {throw_m} m")
    if abs(throw_m - longest) <= _THROW_TOLERANCE_M:
        return sprinkler
    return replace(sprinkler, radius_m=throw_m)


def _published_near(nozzle: Nozzle, arc_deg: float) -> SprinklerType | None:
    return next((row for row in nozzle.rows if abs(math.degrees(row.arc_rad) - arc_deg) <= _ARC_SNAP_DEG), None)
