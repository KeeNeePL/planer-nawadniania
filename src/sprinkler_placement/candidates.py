"""Mounting-site generation and the orientations offered at each site."""

from __future__ import annotations

import math
from collections.abc import Iterator, Sequence
from dataclasses import dataclass

import numpy as np
import shapely
from numpy.typing import NDArray
from shapely.geometry import MultiPolygon, Polygon
from shapely.geometry.polygon import orient

from sprinkler_placement.domain import Point, SprinklerType


# The step of the global lattice of orientations offered at every site.
_LATTICE_STEP_DEG = 15.0
# Interior sites of different throws closer than this are one site.
_NEAR_DUPLICATE_M = 0.25
# A point this close to a row's depth from the area's outline, or to a side of the row, lies on it.
_ON_ROW_M = 1e-6


@dataclass(frozen=True, slots=True)
class MountingSite:
    """A point at which a head may be installed."""

    point: Point


class OrientationSet:
    """The directions a part-circle head may be aimed in at a site: a global lattice."""

    def __init__(self) -> None:
        self._lattice = np.radians(np.arange(0.0, 360.0, _LATTICE_STEP_DEG))

    def for_site(self, sprinkler: SprinklerType) -> NDArray[np.float64]:
        """Return the distinct orientations offered at a site for one type."""
        if sprinkler.is_full_circle:
            return np.zeros(1)
        return self._lattice


def _sides(
    vertices: NDArray[np.float64],
) -> tuple[NDArray[np.float64], NDArray[np.float64], NDArray[np.float64]]:
    """Return a ring's vertices without those that repeat the next, and the length and unit
    direction of the side leaving each."""
    directions = np.roll(vertices, -1, axis=0) - vertices
    lengths = np.hypot(directions[:, 0], directions[:, 1])
    keep = lengths > 1e-9
    return vertices[keep], lengths[keep], directions[keep] / lengths[keep][:, None]


def _along(
    start: NDArray[np.float64], tangent: NDArray[np.float64], length: float, spacing_m: float
) -> list[NDArray[np.float64]]:
    """Return the points every ``spacing_m`` along a side from its start, none nearer than half
    a spacing to its end."""
    points: list[NDArray[np.float64]] = []
    along = spacing_m
    while length - along >= spacing_m / 2:
        points.append(start + along * tangent)
        along += spacing_m
    return points


def throw_row_sites(
    area: Polygon,
    throws: Sequence[float],
    head_to_head_factor: float,
    edge_heads: Sequence[Point],
) -> list[Point]:
    """Return the interior sites of an area for the throws of one operating point.

    For each throw the area's outline is offset inward by 1, 2, … times
    ``head_to_head_factor`` × the throw, and sites stand at the corners and every such spacing
    along the sides of each offset ring: a row falls where an installer puts the next row of
    heads of that throw, whatever the throw. The area's sites are those of every throw,
    longest first; a site nearer than ``_NEAR_DUPLICATE_M`` to one already kept is dropped,
    which spares nothing of the other throws' rows.

    The rows are aligned with the ``edge_heads`` of an attempt: along a side of a row that
    stands opposite edge heads, the sites stand opposite them instead of every spacing from the
    row's corner. A side with no edge head opposite, such as one offset from a seam, is spaced
    from the row's corner.
    """
    kept = _SiteIndex(_NEAR_DUPLICATE_M)
    sites: list[Point] = []
    for throw in sorted(throws, reverse=True):
        rows = _aligned_rows(area, head_to_head_factor * throw, edge_heads)
        sites.extend(site.point for site in _new_sites(rows, kept))
    return sites


def _aligned_rows(
    area: Polygon, spacing_m: float, edge_heads: Sequence[Point]
) -> Iterator[MountingSite]:
    """Yield the sites of rows ``spacing_m`` apart in the area, aligned with the edge heads.

    Row k lies k spacings from the area's outline and keeps its corners.
    Each edge head is moved inward along the outline's normal onto every row: to the point of
    the row nearest the head, kept where it is just k spacings from the head, that is where no
    other stretch of the area's outline, or seam, comes nearer. The sites every spacing from the
    row's corners stay where no moved head stands on the same side of the row nearer than a
    spacing: a stretch offset from a seam, or from an edge run that took no head, has no edge
    head to stand opposite.
    """
    heads = shapely.points(np.array([(head.x, head.y) for head in edge_heads]).reshape(-1, 2))
    for depth, pieces in _offset_rings((area,), spacing_m):
        opposite = np.zeros((0, 2))
        if len(heads):
            to_row = shapely.shortest_line(heads, MultiPolygon(pieces).boundary)
            ends = shapely.get_coordinates(to_row).reshape(-1, 2, 2)[:, 1]
            opposite = ends[shapely.length(to_row) <= depth + _ON_ROW_M]
        for piece in pieces:
            # A vertex the row runs straight through is no corner of it.
            oriented = orient(piece.simplify(_ON_ROW_M), sign=1.0)
            for ring in (oriented.exterior, *oriented.interiors):
                vertices, lengths, tangents = _sides(np.asarray(ring.coords)[:-1])
                # Start from the lowest, then leftmost, vertex: the order of the sites, which
                # breaks the fill's ties, then follows the row and not how the area was drawn.
                first = int(np.lexsort((vertices[:, 0], vertices[:, 1]))[0])
                vertices, lengths, tangents = (
                    np.roll(array, -first, axis=0) for array in (vertices, lengths, tangents)
                )
                for i in range(len(vertices)):
                    yield _interior_site(vertices[i])
                    moved = _along_side(opposite, vertices[i], tangents[i], lengths[i])
                    for point in _along(vertices[i], tangents[i], lengths[i], spacing_m):
                        from_start = float((point - vertices[i]) @ tangents[i])
                        if not (np.abs(moved - from_start) < spacing_m - _ON_ROW_M).any():
                            yield _interior_site(point)
        yield from (_interior_site(point) for point in opposite)


def _along_side(
    points: NDArray[np.float64],
    start: NDArray[np.float64],
    tangent: NDArray[np.float64],
    length: float,
) -> NDArray[np.float64]:
    """Return how far along the side leaving ``start`` each of the points on it stands."""
    offset = points - start
    along = offset @ tangent
    across = offset[:, 0] * tangent[1] - offset[:, 1] * tangent[0]
    within = (along >= -_ON_ROW_M) & (along <= length + _ON_ROW_M)
    on_side = within & (np.abs(across) <= _ON_ROW_M)
    return np.asarray(along[on_side])


def _interior_site(coordinates: NDArray[np.float64]) -> MountingSite:
    return MountingSite(Point(float(coordinates[0]), float(coordinates[1])))


def _offset_rings(
    polygons: Sequence[Polygon], spacing_m: float
) -> Iterator[tuple[float, tuple[Polygon, ...]]]:
    """Yield the depth of each row ``spacing_m`` apart and what the polygons offset inward by
    it leave, the nearest row first, until the offset leaves nothing."""
    step = 1
    while True:
        depth = step * spacing_m
        pieces = tuple(
            part
            for polygon in polygons
            for part in _parts(polygon.buffer(-depth, join_style="mitre"))
        )
        if not pieces:
            return
        yield depth, pieces
        step += 1


def _new_sites(sites: Iterator[MountingSite], kept: _SiteIndex) -> list[MountingSite]:
    """Return the sites that are not crowded by one already in ``kept``, adding them to it."""
    fresh: list[MountingSite] = []
    for site in sites:
        if kept.crowded(site.point):
            continue
        kept.add(site.point)
        fresh.append(site)
    return fresh


def _parts(shape: Polygon | MultiPolygon) -> list[Polygon]:
    """Return the polygons of an offset result, none when nothing is left."""
    return [part for part in getattr(shape, "geoms", [shape]) if not part.is_empty]


class _SiteIndex:
    """Points kept so far, bucketed so that those within ``radius`` of a point are cheap to find."""

    def __init__(self, radius: float) -> None:
        self._radius = radius
        self._buckets: dict[tuple[int, int], list[Point]] = {}

    def add(self, point: Point) -> None:
        self._buckets.setdefault(self._bucket(point), []).append(point)

    def crowded(self, point: Point) -> bool:
        column, row = self._bucket(point)
        return any(
            math.hypot(other.x - point.x, other.y - point.y) < self._radius
            for neighbour_column in (column - 1, column, column + 1)
            for neighbour_row in (row - 1, row, row + 1)
            for other in self._buckets.get((neighbour_column, neighbour_row), ())
        )

    def _bucket(self, point: Point) -> tuple[int, int]:
        return math.floor(point.x / self._radius), math.floor(point.y / self._radius)
