"""The lawn's connected pieces, as drawn, and which one a point stands on."""

from __future__ import annotations

from shapely.geometry import Point as ShapelyPoint
from shapely.geometry import Polygon
from shapely.strtree import STRtree

from sprinkler_placement.domain import Point


class LawnPieces:
    """Name each connected piece of the true lawn and say which one a point is on.

    A head on the lawn's outline can lie in a raster cell that is not lawn, so
    its piece is told from the drawn lawn, not from the raster.
    """

    def __init__(self, polygons: tuple[Polygon, ...]) -> None:
        self.polygons = polygons
        self._tree = STRtree(polygons) if polygons else None

    def region_at(self, point: Point) -> int:
        """Return the piece a point stands on, counted from 1; 0 when there is no lawn.

        A point off the lawn belongs to the nearest piece.
        """
        if self._tree is None:
            return 0
        return int(self._tree.nearest(ShapelyPoint(point.x, point.y))) + 1
