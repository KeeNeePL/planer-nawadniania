"""A head the owner adds by hand: where they click, with the widest arc that is legal there.

It reuses what placement does for an edge head: a nozzle is set to the widest arc it can be set
to that keeps its stream inside the lawn, a published arc or any arc between its published ones
(``Nozzle.settings``), and nozzles of equal arc rank cheaper first. Nothing blocks: where no setting
is legal the head is added anyway with the narrowest arc, and the owner is warned.
"""

from __future__ import annotations

import math
from collections.abc import Sequence

import numpy as np

from sprinkler_placement.domain import (
    Area,
    Configuration,
    OperatingPoint,
    Placement,
    Point,
    SprinklerType,
)
from sprinkler_placement.garden import Garden
from sprinkler_placement.legality import StreamLegality
from sprinkler_placement.nozzle import nozzles_of, setting_order
from sprinkler_placement.surface import localised
from sprinkler_placement.zoning import area_at

# A part-circle head is aimed in steps of this many degrees, as the planner offers them.
_ORIENTATION_STEP_DEG = 15.0


def operating_point_at(
    point: Point, areas: Sequence[Area], heads: Sequence[Placement], sprinkler_types: Sequence[SprinklerType]
) -> OperatingPoint:
    """Return the operating point of the area ``point`` lands on, or of the nearest area.

    Without areas, the nearest head's, and without heads
    the first of ``sprinkler_types``.
    """
    area = area_at(point, areas)
    if area is not None:
        return area.operating_point
    if heads:
        nearest = min(heads, key=lambda head: head.point.distance_to(point))
        return nearest.configuration.sprinkler_type.operating_point
    return sprinkler_types[0].operating_point


def new_head(
    garden: Garden, point: Point, operating_point: OperatingPoint, sprinkler_types: Sequence[SprinklerType]
) -> Placement:
    """Return a head at ``point`` of the operating point, with the widest legal arc, aimed at the lawn's middle.

    Raises ``ValueError`` when none of ``sprinkler_types`` has the operating point.
    """
    of_point = [sprinkler for sprinkler in sprinkler_types if sprinkler.operating_point == operating_point]
    if not of_point:
        raise ValueError(f"no sprinkler type has the operating point {operating_point}")
    settings = sorted(
        {setting.type_id: setting for nozzle in nozzles_of(of_point) for setting in nozzle.settings(math.tau)}.values(),
        key=setting_order,
    )
    local, minimum_x, minimum_y = localised(garden)
    spot = Point(point.x - minimum_x, point.y - minimum_y)
    centre = local.lawn.centroid if not local.lawn.is_empty else local.parcel.centroid
    inward = math.atan2(centre.y - spot.y, centre.x - spot.x)
    legality = StreamLegality(local)
    for setting in settings:
        orientation = _legal_orientation(legality, spot, setting, inward)
        if orientation is not None:
            return Placement(Configuration(setting, orientation), point)
    narrowest = settings[-1]
    return Placement(Configuration(narrowest, 0.0 if narrowest.is_full_circle else inward), point)


def _legal_orientation(legality: StreamLegality, spot: Point, setting: SprinklerType, inward: float) -> float | None:
    """Return the legal orientation of the setting nearest ``inward``, or ``None`` if none is legal."""
    if setting.is_full_circle:
        return 0.0 if legality.judge(spot, setting, np.zeros(1)).legal[0] else None
    steps = int(360 / _ORIENTATION_STEP_DEG)
    orientations = np.radians(np.arange(steps) * _ORIENTATION_STEP_DEG)
    legal = legality.judge(spot, setting, orientations).legal
    if not legal.any():
        return None
    spread = np.abs((orientations - inward + math.pi) % math.tau - math.pi)
    spread[~legal] = math.inf
    return float(orientations[int(np.argmin(spread))])
