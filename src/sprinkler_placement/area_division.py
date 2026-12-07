"""Divide a lawn piece into areas: near-rectangles cut at the outline's inner corners.

What an irrigation designer does by hand: from every inner corner of the lawn, a building's
corner or a notch in the boundary, extend the two edges that meet there into the lawn until
they hit its boundary or an earlier cut. The cuts slice the lawn into cells; neighbouring
cells are then glued back together, biggest result first, while what they make stays close
to a rectangle. The areas tile the piece: nothing is lost between them, nothing is in two.
Nothing here knows about sprinklers.
"""

from __future__ import annotations

import math

import shapely
from shapely.geometry import LineString, Polygon
from shapely.geometry.polygon import orient
from shapely.ops import polygonize, unary_union

# The outline is smoothed by this much before corners are looked for, so a jagged building
# outline does not cut the lawn at every jog.
_SMOOTHING_M = 0.75
# A corner turns inward by more than this, with an edge at least ``_MIN_EDGE_M`` long on both
# sides, so the bends of a round bed are not corners.
_CORNER_TURN_DEG = 20.0
_MIN_EDGE_M = 2.0
# Two cells glue while their union fills at least this much of its smallest enclosing rectangle.
_MIN_RECTANGULARITY = 0.85
# An area under this goes to the neighbour it shares most border with.
_MIN_AREA_M2 = 20.0
# Borders this close touch: a cut stops this short of a barrier, cells this close are neighbours.
# Not the seam test of ``area_outline.shared_seam`` (1 cm), which judges finished areas.
_TOUCH_M = 0.05
# Leftover of the cutting below this is rounding noise, not lawn.
_NEGLIGIBLE_M2 = 1e-9


def divide_into_areas(piece: Polygon) -> list[Polygon]:
    """Return the areas a straightened lawn piece is divided into, largest first.

    The areas are polygons that tile ``piece`` exactly. A piece without an inner corner, or
    one whose cells all glue back together, is returned whole as the one area.
    """
    simple = orient(piece.simplify(_SMOOTHING_M, preserve_topology=True), 1.0)
    cuts = _cuts(simple)
    if not cuts:
        return [piece]
    areas = _absorb_small(_glued(_cells(simple, cuts, piece)))
    if len(areas) == 1:
        return [piece]
    return sorted(areas, key=lambda area: (-round(area.area, 6), area.bounds))


def _cuts(simple: Polygon) -> list[LineString]:
    """Extend both edges at each inner corner into the lawn, longest edge first.

    A cut stops at the boundary or at the first cut already made, so the cuts do not cross
    each other into a mesh.
    """
    extensions = sorted(
        (
            (start, corner)
            for previous, corner, following in _inner_corners(simple)
            for start in (previous, following)
        ),
        key=lambda extension: -math.dist(*extension),
    )
    cuts: list[LineString] = []
    for start, corner in extensions:
        cut = _cut(simple, start, corner, cuts)
        if cut is not None:
            cuts.append(cut)
    return cuts


def _cells(simple: Polygon, cuts: list[LineString], piece: Polygon) -> list[Polygon]:
    """Return the cells the cuts slice the piece into, clipped to the true piece.

    Whatever of the piece the smoothed outline missed becomes cells of its own, so the cells
    tile the piece; the gluing and absorbing steps tidy them.
    """
    faces = [
        face
        for face in polygonize(unary_union([simple.exterior, *simple.interiors, *cuts]))
        if simple.contains(face.representative_point())
    ]
    cells = [part for face in faces for part in _polygons(face.intersection(piece))]
    return cells + _polygons(piece.difference(unary_union(cells)))


def _inner_corners(polygon: Polygon):
    """Yield ``(previous, corner, next)`` for each real corner where the lawn turns inward.

    ``polygon`` is oriented so the lawn lies left of every ring, holes included, so an
    inward corner is a right turn.
    """
    for ring in (polygon.exterior, *polygon.interiors):
        points = list(ring.coords)[:-1]
        for index, corner in enumerate(points):
            previous, following = points[index - 1], points[(index + 1) % len(points)]
            if min(math.dist(previous, corner), math.dist(corner, following)) < _MIN_EDGE_M:
                continue
            incoming = (corner[0] - previous[0], corner[1] - previous[1])
            outgoing = (following[0] - corner[0], following[1] - corner[1])
            cross = incoming[0] * outgoing[1] - incoming[1] * outgoing[0]
            dot = incoming[0] * outgoing[0] + incoming[1] * outgoing[1]
            if math.degrees(math.atan2(-cross, dot)) > _CORNER_TURN_DEG:
                yield previous, corner, following


def _cut(polygon: Polygon, start, corner, cuts: list[LineString]) -> LineString | None:
    """Extend the edge from ``start`` through ``corner`` into the lawn, up to the boundary or a cut."""
    direction = (corner[0] - start[0], corner[1] - start[1])
    length = math.hypot(*direction)
    if length == 0:
        return None
    reach = math.dist(polygon.bounds[:2], polygon.bounds[2:]) * 2
    end = (corner[0] + direction[0] / length * reach, corner[1] + direction[1] / length * reach)
    ray = LineString([corner, end])
    ahead = sorted(
        distance
        for barrier in (polygon.boundary, *cuts)
        for distance in _distances_along(ray, ray.intersection(barrier))
        if distance > _TOUCH_M
    )
    if not ahead or not polygon.contains(ray.interpolate(ahead[0] / 2)):
        return None
    # Overshoot the barrier a little: a cut that stops a rounding error short of it
    # dangles, and polygonize ignores it.
    return LineString([corner, ray.interpolate(ahead[0] + _TOUCH_M).coords[0]])


def _distances_along(ray: LineString, hits) -> list[float]:
    """Return how far along ``ray`` each point or line of ``hits`` begins."""
    distances = []
    for hit in shapely.get_parts(hits):
        if hit.is_empty:
            continue
        if hit.geom_type == "Point":
            distances.append(ray.project(hit))
        elif hit.geom_type == "LineString":
            distances.append(min(ray.project(shapely.Point(point)) for point in hit.coords))
    return distances


def _glued(cells: list[Polygon]) -> list[Polygon]:
    """Merge neighbouring cells, biggest union first, while the union stays near-rectangular."""
    areas = list(cells)
    while True:
        best: tuple[float, int, int, Polygon] | None = None
        for first in range(len(areas)):
            for second in range(first + 1, len(areas)):
                union = _joined(areas[first], areas[second])
                if union is None or _rectangularity(union) < _MIN_RECTANGULARITY:
                    continue
                if best is None or union.area > best[0]:
                    best = (union.area, first, second, union)
        if best is None:
            return areas
        _, first, second, union = best
        areas = [a for i, a in enumerate(areas) if i not in (first, second)] + [union]


def _absorb_small(areas: list[Polygon]) -> list[Polygon]:
    """Give each area under the minimum to the neighbour it shares most border with."""
    areas = list(areas)
    while True:
        small = sorted(
            (index for index, area in enumerate(areas) if area.area < _MIN_AREA_M2),
            key=lambda index: (areas[index].area, areas[index].bounds),
        )
        for index in small:
            neighbours = [
                (_shared_border(areas[index], areas[other]), -other, other)
                for other in range(len(areas))
                if other != index and _joined(areas[index], areas[other]) is not None
            ]
            border, _, neighbour = max(neighbours, default=(0.0, 0, -1))
            if border > 0:
                merged = _joined(areas[index], areas[neighbour])
                areas = [a for i, a in enumerate(areas) if i not in (index, neighbour)]
                areas.append(merged)
                break
        else:
            return areas


def _joined(first: Polygon, second: Polygon) -> Polygon | None:
    """Return the two cells as one polygon, or ``None`` if they only touch at a point."""
    union = unary_union([first, second])
    return union if isinstance(union, Polygon) else None


def _rectangularity(shape: Polygon) -> float:
    """Return how much of its smallest enclosing rectangle the shape fills, 0..1."""
    box = shape.minimum_rotated_rectangle
    return shape.area / box.area if box.area > 0 else 0.0


def _shared_border(first: Polygon, second: Polygon) -> float:
    return first.boundary.intersection(second.buffer(_TOUCH_M)).length


def _polygons(shape) -> list[Polygon]:
    """Return the polygons of a shape that hold more than rounding noise."""
    return [
        part
        for part in shapely.get_parts(shape)
        if isinstance(part, Polygon) and part.area > _NEGLIGIBLE_M2
    ]
