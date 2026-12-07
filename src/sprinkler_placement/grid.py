"""The coverage raster: a garden rasterised into lawn and obstacle cells."""

from __future__ import annotations

import math

import numpy as np
import shapely
from numpy.typing import NDArray

from sprinkler_placement.domain import CellKind, Point
from sprinkler_placement.garden import Garden


class GardenGrid:
    """A square-cell raster over a garden, with its lower-left corner at ``origin``.

    Row ``r`` spans ``origin.y + r * cell`` to ``origin.y + (r + 1) * cell``.
    """

    def __init__(
        self,
        cells: NDArray[np.integer],
        cell_size_m: float,
        origin: Point = Point(0.0, 0.0),
    ) -> None:
        if cells.ndim != 2 or cells.size == 0:
            raise ValueError("cells must be a non-empty two-dimensional array")
        if cell_size_m <= 0:
            raise ValueError("cell_size_m must be positive")
        normalized = np.asarray(cells, dtype=np.int8)
        if not set(np.unique(normalized)).issubset({int(kind) for kind in CellKind}):
            raise ValueError("cells contain an unknown CellKind value")
        self._cells: NDArray[np.int8] = normalized.copy()
        self._cell_size_m = float(cell_size_m)
        self._origin = origin

    @classmethod
    def from_garden(cls, garden: Garden, cell_size_m: float) -> GardenGrid:
        """Rasterise a garden by where each cell centre falls.

        The raster frame keeps a ring of cells beyond the parcel, so every
        lawn cell has neighbours. The parcel the owner trimmed away is
        ``OUTSIDE`` too. Where obstacles overlap, the most severe category
        decides the cell. The raster says where coverage is counted and
        where heads may stand; it does not judge whether a stream is legal.
        """
        if cell_size_m <= 0:
            raise ValueError("cell_size_m must be positive")
        minimum_x, minimum_y, maximum_x, maximum_y = garden.parcel.bounds
        origin = Point(minimum_x - cell_size_m, minimum_y - cell_size_m)
        width = math.ceil((maximum_x - minimum_x) / cell_size_m - 1e-9) + 2
        height = math.ceil((maximum_y - minimum_y) / cell_size_m - 1e-9) + 2
        rows, columns = np.indices((height, width))
        centre_x = origin.x + (columns + 0.5) * cell_size_m
        centre_y = origin.y + (rows + 0.5) * cell_size_m

        cells = np.full((height, width), CellKind.OUTSIDE, dtype=np.int8)
        cells[shapely.contains_xy(garden.kept_parcel, centre_x, centre_y)] = CellKind.LAWN
        by_severity = sorted(garden.obstacles, key=lambda o: o.category.severity)
        for obstacle in by_severity:
            covered = shapely.contains_xy(obstacle.outline, centre_x, centre_y)
            cells[covered & (cells != CellKind.OUTSIDE)] = obstacle.category.cell_kind
        return cls(cells, cell_size_m, origin)

    @property
    def cells(self) -> NDArray[np.int8]:
        """Return a defensive copy of the cell-kind raster."""
        return self._cells.copy()

    @property
    def cell_size_m(self) -> float:
        """Return the square cell side length in meters."""
        return self._cell_size_m

    @property
    def origin(self) -> Point:
        """Return the lower-left corner of the raster frame."""
        return self._origin

    @property
    def shape(self) -> tuple[int, int]:
        """Return grid shape as ``(height, width)``."""
        height, width = self._cells.shape
        return int(height), int(width)

    @property
    def lawn_mask(self) -> NDArray[np.bool_]:
        """Return which cells are lawn."""
        return self._cells == CellKind.LAWN

    def lawn_cell_indices(self) -> tuple[NDArray[np.intp], NDArray[np.intp]]:
        """Return row and column arrays of every lawn cell, row-major."""
        rows, columns = np.nonzero(self.lawn_mask)
        return rows, columns

    def centres(
        self, rows: NDArray[np.intp], columns: NDArray[np.intp]
    ) -> tuple[NDArray[np.float64], NDArray[np.float64]]:
        """Return the centre coordinates of the given cells."""
        return (
            (self._origin.x + (columns + 0.5) * self._cell_size_m).astype(np.float64),
            (self._origin.y + (rows + 0.5) * self._cell_size_m).astype(np.float64),
        )

    def lawn_centres(self) -> tuple[NDArray[np.float64], NDArray[np.float64]]:
        """Return centre coordinates of every lawn cell, row-major."""
        return self.centres(*self.lawn_cell_indices())
