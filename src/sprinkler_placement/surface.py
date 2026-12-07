"""The ground a layout is judged on: the garden, rasterised, in the frame placement works in."""

from __future__ import annotations

from dataclasses import dataclass

import numpy as np
from numpy.typing import NDArray

from sprinkler_placement.domain import CoveragePolicy
from sprinkler_placement.garden import Garden
from sprinkler_placement.grid import GardenGrid
from sprinkler_placement.lawn_pieces import LawnPieces
from sprinkler_placement.legality import StreamLegality

# A real survey kink measured 5.6 cm off the line through its neighbours.
STRAIGHTENING_TOLERANCE_M = 0.10


def localised(garden: Garden) -> tuple[Garden, float, float]:
    """Return the garden shifted near the origin and straightened, with the shift back to the world.

    Working near the origin costs real survey coordinates no precision; straightening takes out the
    slight bends surveys leave in straight edges.
    """
    minimum_x, minimum_y, _, _ = garden.parcel.bounds
    local = garden.translated(-minimum_x, -minimum_y).straightened(STRAIGHTENING_TOLERANCE_M)
    return local, minimum_x, minimum_y


@dataclass(frozen=True, slots=True)
class Surface:
    """A garden made ready to be planned on or judged (``localised``), rasterised.

    ``minimum_x`` and ``minimum_y`` are the shift back to the world. ``overlap_targets`` is indexed
    like the lawn cells of the raster.
    """

    grid: GardenGrid
    lawn: LawnPieces
    legality: StreamLegality
    overlap_targets: NDArray[np.int64]
    minimum_x: float
    minimum_y: float

    @classmethod
    def of(cls, garden: Garden, cell_size_m: float, policy: CoveragePolicy) -> Surface:
        local, minimum_x, minimum_y = localised(garden)
        grid = GardenGrid.from_garden(local, cell_size_m)
        lawn_rows, _ = grid.lawn_cell_indices()
        return cls(
            grid,
            LawnPieces(local.lawn_polygons),
            StreamLegality(local),
            np.full(lawn_rows.shape, policy.overlap_target, dtype=np.int64),
            minimum_x,
            minimum_y,
        )
