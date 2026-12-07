"""Zoning: cut the heads a layout places into zones, each on one valve.

A zone's heads share one operating point, so one pressure; stand in areas joined one to the next
by seams; keep the highest square-spacing rate within 1.5 times the lowest; and draw at most the
zone's share of the supply's flow. What a zone's heads share is a pipe, so they need not
stand within reach of each other. Within those rules zoning seeks the fewest zones,
then the most balanced flows, by cutting the heads into strips, the way
Hunter's design guide does: order them by a walk from neighbour to neighbour along each area's
rows, as a lateral pipe would run, then cut the order into consecutive runs. It never moves, adds
or removes a head.
"""

from __future__ import annotations

import math
from collections.abc import Sequence
from dataclasses import dataclass

from shapely.geometry import MultiPoint, Polygon
from shapely.geometry import Point as ShapelyPoint
from shapely.geometry.base import BaseGeometry

from sprinkler_placement.area_outline import shared_seam
from sprinkler_placement.domain import Area, CoveragePolicy, OperatingPoint, Placement, Point
from sprinkler_placement.supply import SupplyLimits

# The highest square-spacing rate in a zone over the lowest. The smallest round ratio that lets
# through what Hunter calls matched and rejects what it zones apart.
MATCHED_RATE_RATIO = 1.5

# Slack for comparing sums of flows and published rates with a limit.
_TOLERANCE = 1e-9
# A head stands in the nearest area; any area at most this much further away counts as also holding it.
_ON_AREA_M = 1e-3
# The walk's own assumptions, chosen by benchmark, not taken from a source.
# A step back along the row by at most this share of a head's throw still counts as forward: the
# heads of one row do not stand on a ruled line.
BACK_SLACK = 0.25
# A step across the rows costs this many times a step along them. One, a step across dear as a step
# along, made the fewest zones of 0, 1, 3 and 6 on the gardens it was tried on.
ACROSS_WEIGHT = 1.0
# The pseudo-area of heads no area holds is never next to another.
_NO_PIECE = -1


@dataclass(frozen=True, slots=True)
class Zone:
    """A set of heads on one valve, all of one operating point.

    ``head_indices`` index the placements zoned, ascending. ``number`` counts the zones from 1 by
    the distance of their centroid from the source, nearest first, the order of the valves in the
    manifold. The precipitation rates are the lowest and highest square-spacing rate among the
    heads, ``None`` when none states one.
    """

    number: int
    operating_point: OperatingPoint
    head_indices: tuple[int, ...]
    flow_lpm: float
    precip_square_min_mmh: float | None
    precip_square_max_mmh: float | None


@dataclass(frozen=True, slots=True)
class _Anchor:
    """The seam an area is walked from or towards: where its walk must start, or end."""

    seam: BaseGeometry
    entered: bool


@dataclass(frozen=True, slots=True)
class _Head:
    """A head as zoning sees it: where it stands, what it draws and the area it stands in."""

    index: int
    x: float
    y: float
    throw_m: float
    flow_lpm: float
    rate_mmh: float | None
    area: int


def zone_heads(
    placements: Sequence[Placement],
    areas: Sequence[Area],
    limits: SupplyLimits,
    source: Point,
    policy: CoveragePolicy = CoveragePolicy(),
) -> tuple[Zone, ...]:
    """Cut the heads into zones the supply can run, numbered from ``source`` outward.

    ``areas`` are those placement planned; a head belongs to the area it stands in, preferring
    one of its own operating point where a seam makes it stand in two. Heads without areas are
    taken to stand in one. A head that states no flow draws nothing, and one drawing more than a
    zone may stands in a zone of its own. ``policy`` gives the head-to-head reach the walk steps
    by; it orders the heads and never cuts them.
    """
    if not placements:
        return ()
    outlines, pieces, heads = _scene(placements, areas)
    seams = _seams(outlines, pieces)
    cut: list[tuple[OperatingPoint, list[_Head]]] = []
    for operating_point, of_point in _by_operating_point(placements, heads):
        for component in _components(sorted({head.area for head in of_point}), seams):
            ordered = _walk(component, [head for head in of_point if head.area in component], outlines, seams, policy)
            for rate_class in _rate_classes(ordered):
                cut.extend((operating_point, run) for run in _runs(rate_class, seams, limits.zone_flow_lpm))
    return _numbered(cut, source)


def area_at(point: Point, areas: Sequence[Area]) -> Area | None:
    """Return the area a head at ``point`` belongs to: the one it stands in, or the nearest, as a
    head moved off the lawn does; ``None`` without areas."""
    spot = ShapelyPoint(point.x, point.y)
    return min(areas, key=lambda area: area.outline.distance(spot), default=None)


def heads_joined_by_seams(heads: Sequence[tuple[Point, OperatingPoint]], areas: Sequence[Area]) -> bool:
    """Return whether the areas these heads stand in are joined one to the next by seams.

    Each head is its position and its operating point, which settles the area it stands in where a seam
    makes it stand in two, as zoning settles it. The areas between those the heads stand in do not join
    them, and areas of two lawn pieces never are joined. Without ``areas``, or with fewer than two heads,
    there is nothing to be apart, so the answer is yes.
    """
    if not areas or len(heads) < 2:
        return True
    outlines = [area.outline for area in areas]
    holding = {_area_of(point, operating_point, outlines, areas) for point, operating_point in heads}
    return _joined_by_seams(holding, _seams(outlines, [area.piece for area in areas]))


# --- the scene: which area each head stands in, and which areas share a seam ---------------------


def _scene(
    placements: Sequence[Placement], areas: Sequence[Area]
) -> tuple[list[BaseGeometry], list[int], list[_Head]]:
    """Return the outlines and piece numbers of the areas, and the heads, each with its area."""
    outlines: list[BaseGeometry] = [area.outline for area in areas]
    pieces = [area.piece for area in areas]
    if not areas:
        outlines.append(MultiPoint([(p.point.x, p.point.y) for p in placements]).convex_hull)
        pieces.append(_NO_PIECE)
    heads = []
    for index, placement in enumerate(placements):
        sprinkler = placement.configuration.sprinkler_type
        standing = _area_of(placement.point, sprinkler.operating_point, outlines, areas)
        heads.append(
            _Head(
                index,
                placement.point.x,
                placement.point.y,
                placement.throw_m,
                sprinkler.flow_lpm or 0.0,
                sprinkler.precip_square_mmh,
                standing,
            )
        )
    return outlines, pieces, heads


def _area_of(point: Point, own: OperatingPoint, outlines: Sequence[BaseGeometry], areas: Sequence[Area]) -> int:
    """Return the area a head stands in: the nearest, or of its operating point among equally near."""
    if not areas:
        return 0
    spot = ShapelyPoint(point.x, point.y)
    distances = [outline.distance(spot) for outline in outlines]
    nearest = min(distances)
    holding = [index for index, distance in enumerate(distances) if distance <= nearest + _ON_AREA_M]
    return next((index for index in holding if areas[index].operating_point == own), holding[0])


def _seams(outlines: Sequence[BaseGeometry], pieces: Sequence[int]) -> dict[tuple[int, int], BaseGeometry]:
    """Return the seam between each two areas of one lawn piece whose borders run together.

    Keyed by the pair, lower index first. The value is the stretch of the second area's border
    that lies along the first.
    """
    seams: dict[tuple[int, int], BaseGeometry] = {}
    for first in range(len(outlines)):
        for second in range(first + 1, len(outlines)):
            if pieces[first] != pieces[second] or pieces[first] == _NO_PIECE:
                continue
            shared = shared_seam(outlines[first], outlines[second])
            if shared is not None:
                seams[(first, second)] = shared
    return seams


def _neighbours(area: int, among: Sequence[int], seams: dict[tuple[int, int], BaseGeometry]) -> list[int]:
    return [other for other in among if other != area and (min(area, other), max(area, other)) in seams]


def _components(nodes: Sequence[int], seams: dict[tuple[int, int], BaseGeometry]) -> list[set[int]]:
    """Return the sets of areas joined one to the next by seams, in the order of their first area."""
    left = list(nodes)
    components = []
    while left:
        component = {left[0]}
        frontier = [left[0]]
        while frontier:
            current = frontier.pop()
            for other in _neighbours(current, nodes, seams):
                if other not in component:
                    component.add(other)
                    frontier.append(other)
        components.append(component)
        left = [node for node in left if node not in component]
    return components


def _by_operating_point(
    placements: Sequence[Placement], heads: Sequence[_Head]
) -> list[tuple[OperatingPoint, list[_Head]]]:
    by_point: dict[OperatingPoint, list[_Head]] = {}
    for head in heads:
        point = placements[head.index].configuration.sprinkler_type.operating_point
        by_point.setdefault(point, []).append(head)
    return sorted(by_point.items(), key=lambda item: (item[0].family, item[0].pressure_bar or 0.0))


# --- the walk: heads in pipe order across a chain of areas ---------------------------------------


def _walk(
    component: set[int],
    heads: Sequence[_Head],
    outlines: Sequence[BaseGeometry],
    seams: dict[tuple[int, int], BaseGeometry],
    policy: CoveragePolicy,
) -> list[_Head]:
    """Return the heads in the order a strip cut takes them.

    Areas follow one another along their seams, each walked away from the seam it was entered by;
    the first is walked towards its first seam. Where the chain branches the walk goes down one
    branch and back, so heads either side of the jump are not neighbours, and the cut must not span it.
    """
    by_area: dict[int, list[_Head]] = {}
    for head in heads:
        by_area.setdefault(head.area, []).append(head)
    members = sorted(component)

    def seam_between(first: int, second: int) -> BaseGeometry:
        return seams[(min(first, second), max(first, second))]

    def centre(area: int) -> tuple[float, float]:
        middle = outlines[area].centroid
        return (middle.x, middle.y)

    def children(area: int, visited: set[int]) -> list[int]:
        return sorted((other for other in _neighbours(area, members, seams) if other not in visited), key=centre)

    leaves = [area for area in members if len(_neighbours(area, members, seams)) == 1]
    start = min(leaves or members, key=centre)
    ordered: list[_Head] = []
    visited: set[int] = set()

    def visit(area: int, entered_from: int | None) -> None:
        visited.add(area)
        if entered_from is not None:
            anchor: _Anchor | None = _Anchor(seam_between(entered_from, area), entered=True)
        else:
            first_child = children(area, visited)
            anchor = _Anchor(seam_between(area, first_child[0]), entered=False) if first_child else None
        ordered.extend(_neighbour_walk(by_area[area], outlines[area], anchor, policy))
        for child in children(area, visited):
            if child not in visited:
                visit(child, area)

    visit(start, None)
    return ordered


def _neighbour_walk(
    heads: Sequence[_Head], outline: BaseGeometry, anchor: _Anchor | None, policy: CoveragePolicy
) -> list[_Head]:
    """Return an area's heads in the order a lateral pipe would reach them, neighbour to neighbour.

    The rows run along the area's long axis. The walk starts at the head nearest the seam the area
    was entered by, or at the head farthest from the seam it is left by; an area with no seam starts
    at the low end of its axis. Each step goes to the nearest unvisited head within the policy's
    head-to-head reach that does not lie behind along the row (``BACK_SLACK``), costing the distance
    along plus ``ACROSS_WEIGHT`` times the distance across. With none ahead it turns into the next
    row and comes back along it, a snake. At a dead end it goes on from the newest head walked that
    still has an unvisited neighbour in reach, as a pipe branches at a tee. Where no head walked has
    one it jumps to the nearest unvisited head, and the cut will cut there.
    """
    along = _long_axis(outline, heads)
    across = (-along[1], along[0])
    middle = outline.centroid

    def project(x: float, y: float) -> tuple[float, float]:
        return (x * along[0] + y * along[1], x * across[0] + y * across[1])

    position = {head.index: project(head.x, head.y) for head in heads}
    centre = project(middle.x, middle.y)

    def gap(first: _Head, second: _Head) -> float:
        return math.hypot(first.x - second.x, first.y - second.y)

    neighbours: dict[int, list[_Head]] = {head.index: [] for head in heads}
    for number, first in enumerate(heads):
        for second in heads[number + 1 :]:
            reach = policy.head_to_head_reach_m(min(first.throw_m, second.throw_m))
            if reach is None or gap(first, second) <= reach:
                neighbours[first.index].append(second)
                neighbours[second.index].append(first)

    if anchor is not None:
        seam = anchor.seam.centroid

        def nearness(head: _Head) -> tuple[float, int]:
            return (math.hypot(head.x - seam.x, head.y - seam.y), head.index)

        start = min(heads, key=nearness) if anchor.entered else max(heads, key=nearness)
    else:
        start = min(heads, key=lambda head: (position[head.index], head.index))

    def towards_centre(head: _Head, axis: int) -> float:
        return 1.0 if centre[axis] >= position[head.index][axis] else -1.0

    # The row runs from the start towards the far end of the area, and the snake moves from row to
    # row across it, away from the start's side.
    forward = towards_centre(start, 0)
    sideways = towards_centre(start, 1)
    ordered = [start]
    left = {head.index: head for head in heads if head.index != start.index}
    current = start
    while left:
        base = next((head for head in reversed(ordered) if any(n.index in left for n in neighbours[head.index])), None)
        if base is None:
            current = min(left.values(), key=lambda head: (gap(current, head), head.index))
            forward = towards_centre(current, 0)
        else:
            near = [head for head in neighbours[base.index] if head.index in left]
            here = position[base.index]
            slack = BACK_SLACK * base.throw_m

            def step(head: _Head) -> tuple[float, float]:
                return ((position[head.index][0] - here[0]) * forward, (position[head.index][1] - here[1]) * sideways)

            ahead = [head for head in near if step(head)[0] > -slack]
            if ahead:
                current = min(ahead, key=lambda head: (abs(step(head)[0]) + ACROSS_WEIGHT * abs(step(head)[1]), head.index))
            else:
                # The end of the row: into the next one, onwards across the area where there is one.
                onwards = [head for head in near if step(head)[1] > 0] or near
                current = min(onwards, key=lambda head: (gap(base, head), head.index))
                forward = -forward
        ordered.append(current)
        del left[current.index]
    return ordered


def _long_axis(outline: BaseGeometry, heads: Sequence[_Head]) -> tuple[float, float]:
    """Return the unit vector along the longer side of the area's minimum rotated rectangle.

    Its sign is the one pointing right, or up when it is vertical. An outline with no area to
    speak of takes the longer side of the box around its heads.
    """
    axis: tuple[float, float] | None = None
    if isinstance(outline, Polygon) and outline.area > _TOLERANCE:
        corners = list(outline.minimum_rotated_rectangle.exterior.coords)
        first = (corners[1][0] - corners[0][0], corners[1][1] - corners[0][1])
        second = (corners[2][0] - corners[1][0], corners[2][1] - corners[1][1])
        longer = first if math.hypot(*first) >= math.hypot(*second) else second
        length = math.hypot(*longer)
        axis = (longer[0] / length, longer[1] / length) if length > _TOLERANCE else None
    if axis is None:
        spread_x = max(head.x for head in heads) - min(head.x for head in heads)
        spread_y = max(head.y for head in heads) - min(head.y for head in heads)
        axis = (1.0, 0.0) if spread_x >= spread_y else (0.0, 1.0)
    if axis[0] < -_TOLERANCE or (abs(axis[0]) <= _TOLERANCE and axis[1] < 0):
        axis = (-axis[0], -axis[1])
    return axis


# --- the rules of a zone, applied to the walk ------------------------------------------------------


def _rate_classes(ordered: Sequence[_Head]) -> list[list[_Head]]:
    """Split heads by precipitation rate: each class has its highest rate within the ratio of its lowest.

    Classes start from the lowest rate, which makes the fewest. Heads that state no rate are a class
    of their own. The walk's order is kept within each class.
    """
    rates = sorted({head.rate_mmh for head in ordered if head.rate_mmh is not None})
    ceilings: list[float] = []
    for rate in rates:
        if not ceilings or rate > ceilings[-1] + _TOLERANCE:
            ceilings.append(rate * MATCHED_RATE_RATIO + _TOLERANCE)
    classes: list[list[_Head]] = [[] for _ in ceilings]
    unrated: list[_Head] = []
    for head in ordered:
        if head.rate_mmh is None:
            unrated.append(head)
            continue
        classes[next(n for n, ceiling in enumerate(ceilings) if head.rate_mmh <= ceiling)].append(head)
    return [rate_class for rate_class in (*classes, unrated) if rate_class]


def _runs(
    heads: Sequence[_Head], seams: dict[tuple[int, int], BaseGeometry], limit_lpm: float
) -> list[list[_Head]]:
    """Cut a rate class, in walk order, into consecutive runs: as few as can each draw at most the limit,
    then the largest as small as it can be, then the flows as even as they can be.

    The areas of a run's heads must be joined one to the next by seams. A head that draws more than the
    limit is a run of its own.
    This is the linear partition problem (Skiena, Algorithm Design Manual, 8.5), solved exactly for the
    order given, by three passes over the runs that are allowed.
    """
    count = len(heads)
    allowed = _allowed_runs(heads, seams, limit_lpm)
    fewest = [math.inf] * (count + 1)
    fewest[0] = 0
    for start in range(count):
        for end, _ in allowed[start]:
            fewest[end + 1] = min(fewest[end + 1], fewest[start] + 1)
    runs = int(fewest[count])

    largest = [math.inf] * (count + 1)
    largest[0] = 0.0
    for _ in range(runs):
        following = [math.inf] * (count + 1)
        for start in range(count):
            if largest[start] == math.inf:
                continue
            for end, flow in allowed[start]:
                following[end + 1] = min(following[end + 1], max(largest[start], flow))
        largest = following
    cap = largest[count] + _TOLERANCE

    squares = [math.inf] * (count + 1)
    squares[0] = 0.0
    came_from: list[list[int]] = []
    for _ in range(runs):
        following = [math.inf] * (count + 1)
        parents = [-1] * (count + 1)
        for start in range(count):
            if squares[start] == math.inf:
                continue
            for end, flow in allowed[start]:
                if flow <= cap and squares[start] + flow * flow < following[end + 1]:
                    following[end + 1] = squares[start] + flow * flow
                    parents[end + 1] = start
        squares = following
        came_from.append(parents)
    cuts = [count]
    for parents in reversed(came_from):
        cuts.append(parents[cuts[-1]])
    cuts.reverse()
    return [list(heads[start:end]) for start, end in zip(cuts, cuts[1:])]


def _allowed_runs(
    heads: Sequence[_Head], seams: dict[tuple[int, int], BaseGeometry], limit_lpm: float
) -> list[list[tuple[int, float]]]:
    """Return, for each start, the ends of the runs that may begin there, with each run's flow.

    A run may begin at a head and end at another when all its heads draw within the limit and the
    areas they stand in are joined one to the next by seams, through areas that hold a head of the run.
    Where the walk of a branching chain backtracks, a run holding heads of two arms but none
    of the area between them is therefore not allowed. Growing a run only adds flow, but may join or
    split its areas, so every end is tried until the flow passes the limit.
    """
    allowed: list[list[tuple[int, float]]] = []
    for start in range(len(heads)):
        flow = 0.0
        areas: set[int] = set()
        joined = True
        ends: list[tuple[int, float]] = []
        for end in range(start, len(heads)):
            flow += heads[end].flow_lpm
            if end > start and flow > limit_lpm + _TOLERANCE:
                break
            if heads[end].area not in areas:
                areas.add(heads[end].area)
                joined = _joined_by_seams(areas, seams)
            if end == start or joined:
                ends.append((end, flow))
        allowed.append(ends)
    return allowed


def _joined_by_seams(areas: set[int], seams: dict[tuple[int, int], BaseGeometry]) -> bool:
    """Whether the areas are joined one to the next by seams, each reached from the others through areas of the set."""
    return len(_components(sorted(areas), seams)) == 1


# --- the result -------------------------------------------------------------------------------------


def _numbered(cut: Sequence[tuple[OperatingPoint, Sequence[_Head]]], source: Point) -> tuple[Zone, ...]:
    """Return the runs as zones, numbered by the distance of their centroid from the source."""
    centroids = [
        (sum(head.x for head in run) / len(run), sum(head.y for head in run) / len(run)) for _, run in cut
    ]
    order = sorted(
        range(len(cut)),
        key=lambda n: (round(math.hypot(centroids[n][0] - source.x, centroids[n][1] - source.y), 6), centroids[n]),
    )
    zones = []
    for number, n in enumerate(order, start=1):
        operating_point, run = cut[n]
        rates = [head.rate_mmh for head in run if head.rate_mmh is not None]
        zones.append(
            Zone(
                number,
                operating_point,
                tuple(sorted(head.index for head in run)),
                sum(head.flow_lpm for head in run),
                min(rates, default=None),
                max(rates, default=None),
            )
        )
    return tuple(zones)
