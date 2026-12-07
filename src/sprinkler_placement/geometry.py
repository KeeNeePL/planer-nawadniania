"""Where a head's stream lands: which points it covers."""

from __future__ import annotations

import math

import numpy as np
from numpy.typing import NDArray

from sprinkler_placement.domain import Point, SprinklerType


class SectorGeometry:
    """Where a stream lands: which points it covers."""

    TOLERANCE = 1e-12

    @classmethod
    def covered_coordinates_mask(
        cls,
        origin: Point,
        sprinkler: SprinklerType,
        orientations_rad: NDArray[np.float64],
        target_x: NDArray[np.float64],
        target_y: NDArray[np.float64],
    ) -> NDArray[np.bool_]:
        """Return an orientations-by-targets mask of covered points."""
        delta_x = target_x - origin.x
        delta_y = target_y - origin.y
        squared = delta_x * delta_x + delta_y * delta_y
        in_range = squared <= sprinkler.radius_m * sprinkler.radius_m + cls.TOLERANCE
        if sprinkler.is_full_circle:
            return np.broadcast_to(
                in_range, (len(orientations_rad), len(target_x))
            ).copy()
        at_origin = squared <= cls.TOLERANCE
        in_arc = _angular_offset(
            np.arctan2(delta_y, delta_x)[None, :], orientations_rad[:, None]
        ) <= sprinkler.arc_rad / 2 + cls.TOLERANCE
        return in_range[None, :] & (in_arc | at_origin[None, :])


def _angular_offset(
    first: NDArray[np.float64], second: NDArray[np.float64]
) -> NDArray[np.float64]:
    """Return the unsigned smallest angle between two angle arrays."""
    return np.abs((first - second + math.pi) % math.tau - math.pi)
