"""The outline of an area's lawn: its corners, its edge runs and the mounting sites along them.

An area's ring is lawn outline except where it runs along a seam. A seam has no
corners and no edge run, so the outline of an area is the ring cut into chains at the seams.
A run is never cut at a seam, though: it goes between the corners of the *lawn* (the
``lawn_rings``), so the mounting sites of an edge are spaced between the lawn's own corners
whichever area they fall in, and a seam that meets an edge in the middle sets no site.
Of that run an area is responsible for the stretch its chain covers, and for the stretch up to
a head an earlier area has left standing on the run, which it takes as a fixed point (the
``standing`` heads). Nothing here knows about sprinklers.
"""

from __future__ import annotations

import math
from collections.abc import Mapping, Sequence
from dataclasses import dataclass

import numpy as np
import shapely
from numpy.typing import NDArray
from shapely.geometry import Polygon
from shapely.geometry.polygon import orient
from shapely.strtree import STRtree

from sprinkler_placement.domain import Point

# Two areas share a seam when their outlines are this close along at least SEAM_MIN_M: a corner or
# a rounding gap is no seam. Survey coordinates and clipped cuts differ by about this much.
SEAM_TOUCH_M = 0.01
SEAM_MIN_M = 0.5
# A vertex where the outline turns by more than this is a corner.
_CORNER_TURN_RAD = math.radians(20.0)
_TOLERANCE = 1e-9
# Two points this close are one vertex.
_SAME_POINT_M = 1e-6
# A point this close to a seam lies on it.
_ON_SEAM_M = 1e-6
# A point this close to a ring lies on it: the vertices of an area's outline come from the
# lawn's, give or take what the division's geometry operations leave.
_ON_RING_M = 1e-5


@dataclass(frozen=True, slots=True)
class Position:
    """A mounting site on the outline: its point, the angle of lawn around it, the way to aim in."""

    point: Point
    free_rad: float
    aim_rad: float


@dataclass(frozen=True, slots=True)
class Slot:
    """A mounting site along a run; ``corner`` names the corner standing there, if any.

    ``gap`` is the distance to its nearer neighbour along the run: the spacing of the run where
    sites stand evenly. A site that is ``planned`` is the area's to settle: one that lies on a
    stretch of the run another area plans, or at a corner of the lawn the area's outline does not
    have, is only there to space its neighbours from. ``at`` is its distance from the start of
    the run. ``straight_m`` is how far the outline runs on straight from the site, either way
    along the run: the distance to the nearest vertex of the run that is not one of its ends.
    """

    position: Position
    corner: int | None
    gap: float
    planned: bool = True
    at: float = 0.0
    straight_m: float = math.inf


@dataclass(frozen=True, slots=True)
class Corner:
    """A vertex of the outline that turns sharply enough to take a head of its own."""

    position: Position

    @property
    def free_rad(self) -> float:
        return self.position.free_rad


class Ring:
    """One closed outline, oriented to keep the lawn on the left of every edge.

    ``bearings`` give vertices the heading (of the edge leaving it) and the turn they have
    instead of the ring's own, which is how a vertex takes the bearing of the true outline.
    """

    def __init__(
        self,
        coordinates: NDArray[np.float64],
        bearings: Mapping[int, tuple[float, float]] | None = None,
    ) -> None:
        points = coordinates[:-1]
        steps = np.roll(points, -1, axis=0) - points
        keep = np.hypot(steps[:, 0], steps[:, 1]) > _TOLERANCE
        self.points = points[keep]
        steps = np.roll(self.points, -1, axis=0) - self.points
        self.lengths: NDArray[np.float64] = np.hypot(steps[:, 0], steps[:, 1])
        self.angles: NDArray[np.float64] = np.arctan2(steps[:, 1], steps[:, 0])
        # The turn at vertex i, left positive, from the edge arriving to the edge leaving.
        self.turns: NDArray[np.float64] = (
            self.angles - np.roll(self.angles, 1) + math.pi
        ) % math.tau - math.pi
        for vertex, (heading, turn) in (bearings or {}).items():
            self.angles[vertex] = heading
            self.turns[vertex] = turn
        for array in (self.points, self.lengths, self.angles, self.turns):
            array.flags.writeable = False

    def position_at_vertex(self, vertex: int) -> Position:
        """Return the vertex with the lawn angle around it, and the bisector of that angle."""
        free = math.pi - float(self.turns[vertex])
        point = self.points[vertex]
        return Position(
            Point(float(point[0]), float(point[1])),
            free,
            float(self.angles[vertex]) + free / 2,
        )


def lawn_rings(pieces: Sequence[Polygon]) -> list[Ring]:
    """Return the shell and holes of every piece as rings, the lawn on the left of each."""
    oriented = [orient(piece, 1.0) for piece in pieces]
    return [
        Ring(np.asarray(ring.coords))
        for piece in oriented
        for ring in (piece.exterior, *piece.interiors)
    ]


def corner_key(position: Position) -> tuple[float, float]:
    """Name the corner a position stands at, so that the same corner of the lawn seen from two areas
    has one key."""
    return (round(position.point.x, 6), round(position.point.y, 6))


def shared_seam(first: shapely.Geometry, second: shapely.Geometry) -> shapely.Geometry | None:
    """Return the stretch of ``second``'s border that lies along ``first``, or ``None`` if the two
    areas do not share a seam (they are further apart than ``SEAM_TOUCH_M``, or run together for
    less than ``SEAM_MIN_M``)."""
    if first.distance(second) > SEAM_TOUCH_M:
        return None
    shared = second.boundary.intersection(first.buffer(SEAM_TOUCH_M))
    return shared if shared.length >= SEAM_MIN_M else None


def seams_of(areas: Sequence[Polygon]) -> list[shapely.Geometry | None]:
    """Return, per area, the boundary it shares with other areas: its seams, if it has any."""
    tree = STRtree(list(areas))
    seams: list[shapely.Geometry | None] = []
    for index, area in enumerate(areas):
        neighbours = [
            areas[other].boundary
            for other in sorted(int(i) for i in tree.query(area))
            if other != index
        ]
        seams.append(shapely.union_all(neighbours) if neighbours else None)
    return seams


class Run:
    """The stretch of one ring between two corners, or a whole ring without any.

    Where a run is cut from the lawn's own outline it may go beyond what the area is to plan:
    ``territory`` gives the stretches of it, as distances from its start, whose mounting sites
    the area settles. Its ends are corners of the lawn (``start_free``/``end_free`` give the angle
    of lawn around one, whether or not the outline of the area has it as a ``Corner``), heads an
    earlier area left standing, or none of these where a whole ring has no corner.
    """

    def __init__(
        self,
        ring: Ring,
        vertices: list[int],
        closed: bool,
        start_corner: int | None,
        end_corner: int | None,
        start_free: float | None = None,
        end_free: float | None = None,
        territory: Sequence[tuple[float, float]] | None = None,
    ) -> None:
        self._ring = ring
        self._vertices = vertices
        self._closed = closed
        self._start_corner = start_corner
        self._end_corner = end_corner
        self._start_free = start_free
        self._end_free = end_free
        self._territory = None if territory is None else tuple(territory)
        steps = ring.lengths[vertices[:-1]]
        self._cumulative = np.concatenate(([0.0], np.cumsum(steps)))
        self.length = float(self._cumulative[-1])
        # Where the run bends between its ends: a whole ring without a corner bends at every
        # vertex, its start included.
        inner = range(len(vertices) - 1) if closed and start_corner is None else range(1, len(vertices) - 1)
        self._bends = np.array(
            [self._cumulative[i] for i in inner if abs(ring.turns[vertices[i]]) > _TOLERANCE]
        )

    def slots(self, gaps: int) -> list[Slot]:
        """Return the mounting sites that cut the run into ``gaps`` equal gaps.

        A closed run has as many sites as gaps; its first is its corner, if it has one.
        """
        count = gaps if self._closed else gaps + 1
        gap = self.length / gaps
        slots: list[Slot] = []
        for index in range(count):
            corner, lawn_corner = None, False
            if index == 0:
                corner, lawn_corner = self._start_corner, self._start_free is not None
            elif index == gaps:
                corner, lawn_corner = self._end_corner, self._end_free is not None
            slots.append(self._slot(self.length * index / gaps, corner, lawn_corner, gap))
        return slots

    @property
    def closed(self) -> bool:
        """Whether the run is a whole ring, going on from its end to its start."""
        return self._closed

    def corner_angles(self) -> tuple[float | None, float | None]:
        """Return the angle of lawn around the corner each end of the run stands at.

        An end that is no corner of the lawn, a head left standing or the start of a whole ring,
        has ``None``.
        """
        return self._start_free, self._end_free

    def slots_at(self, distances: Sequence[float]) -> list[Slot]:
        """Return the mounting sites at ``distances`` along an open run, nearest its start first.

        The run's two ends are sites as well, so the first distance is 0 and the last the length
        of the run. A site's ``gap`` is the distance to its nearer neighbour along the run.
        """
        slots: list[Slot] = []
        last = len(distances) - 1
        for index, distance in enumerate(distances):
            neighbours = [
                abs(distance - distances[other]) for other in (index - 1, index + 1) if 0 <= other <= last
            ]
            corner, lawn_corner = None, False
            if index == 0:
                corner, lawn_corner = self._start_corner, self._start_free is not None
            elif index == last:
                corner, lawn_corner = self._end_corner, self._end_free is not None
            slots.append(self._slot(distance, corner, lawn_corner, min(neighbours)))
        return slots

    def _slot(self, distance: float, corner: int | None, lawn_corner: bool, gap: float) -> Slot:
        """Return the site at ``distance``: the area settles it when it is a corner of the area's
        outline, or no corner of the lawn and in its territory."""
        planned = corner is not None or (not lawn_corner and self._in_territory(distance))
        return Slot(
            self._position_at(distance), corner, gap, planned, distance, self._straight_from(distance)
        )

    def _straight_from(self, distance: float) -> float:
        """Return how far the run goes on straight from ``distance``, either way."""
        if self._bends.size == 0:
            return math.inf
        apart = np.abs(self._bends - distance)
        if self._closed:
            apart = np.minimum(apart, self.length - apart)
        return float(apart.min())

    def _in_territory(self, distance: float) -> bool:
        if self._territory is None:
            return True
        return any(low - _TOLERANCE <= distance <= high + _TOLERANCE for low, high in self._territory)

    def _position_at(self, distance: float) -> Position:
        ring, cumulative, vertices = self._ring, self._cumulative, self._vertices
        segment = int(np.searchsorted(cumulative, distance, side="right")) - 1
        segment = min(max(segment, 0), len(vertices) - 2)
        for index in (segment, segment + 1):
            if abs(distance - cumulative[index]) <= _TOLERANCE:
                return ring.position_at_vertex(vertices[index])
        start = ring.points[vertices[segment]]
        along = (distance - cumulative[segment]) / (cumulative[segment + 1] - cumulative[segment])
        end = ring.points[vertices[segment + 1]]
        point = start + along * (end - start)
        heading = float(ring.angles[vertices[segment]])
        return Position(Point(float(point[0]), float(point[1])), math.pi, heading + math.pi / 2)


@dataclass(frozen=True, slots=True)
class _Fixed:
    """A vertex of a lawn ring that ends the runs on either side of it: a corner of the lawn, a
    head an earlier area left standing, or both."""

    vertex: int
    corner: bool
    standing: bool


class Outline:
    """The corners and edge runs of an area's lawn outline: its shell and the rim of every hole.

    Where the area's ring runs along a seam it is not outline: the ring is cut into chains of
    outline. A chain lies on a ring of the true outline of the lawn, and the runs are those of
    that ring, between its corners: a chain ends where a seam begins, and that end is
    a corner only if the lawn turns sharply there (an L's inner corner), never a mounting site of
    its own. Of each run the area plans the stretch its chain covers, and the stretch between the
    chain and a head of an earlier area on the run (``standing``), which is a fixed point of the
    run's spacing: the earlier area has left that stretch for it. The corners are those of the
    lawn that lie on a chain, the ends of a chain included, whichever area is seen.
    """

    def __init__(
        self,
        polygon: Polygon,
        seam: shapely.Geometry | None,
        true_outline: Sequence[Ring],
        standing: Sequence[Point],
    ) -> None:
        oriented = orient(polygon, sign=1.0)
        self.corners: list[Corner] = []
        self.runs: list[Run] = []
        self._lawn = [ring for ring in true_outline if len(ring.points) >= 3]
        self._lines = [shapely.LinearRing(np.vstack((ring.points, ring.points[:1]))) for ring in self._lawn]
        self._standing = np.array([(point.x, point.y) for point in standing], dtype=np.float64).reshape(-1, 2)
        for ring_coordinates in (oriented.exterior, *oriented.interiors):
            coordinates = _noded_at(seam, np.asarray(ring_coordinates.coords))
            ring = Ring(coordinates)
            if len(ring.points) < 3:
                continue
            on_seam = _on_seam(ring, seam)
            if not on_seam.any():
                self._add_runs(ring, list(range(len(ring.points))), closed=True)
            elif not on_seam.all():
                for chain in _chains(on_seam):
                    if not self._add_chain(ring, chain):
                        # Not on the lawn's outline: plan the chain on its own, seam ends straight.
                        straight = {
                            chain[0]: (float(ring.angles[chain[0]]), 0.0),
                            chain[-1]: (float(ring.angles[chain[-2]]), 0.0),
                        }
                        self._add_runs(Ring(coordinates, straight), chain, closed=False)

    def other_corners(self) -> list[Position]:
        """Return the corners of the lawn that are not corners of this outline: those another
        area plans."""
        own = {corner_key(corner.position) for corner in self.corners}
        return [
            position
            for ring in self._lawn
            for vertex in range(len(ring.points))
            if abs(ring.turns[vertex]) > _CORNER_TURN_RAD
            and corner_key(position := ring.position_at_vertex(vertex)) not in own
        ]

    # -- a chain of outline, planned on the lawn's own ring ----------------------------------

    def _add_chain(self, ring: Ring, chain: list[int]) -> bool:
        """Add the corners and runs of a chain of the area's outline, cut from the lawn's ring it
        lies on; return whether there is such a ring."""
        start = shapely.Point(ring.points[chain[0]])
        length = float(ring.lengths[chain[:-1]].sum())
        distances = [float(shapely.distance(line, start)) for line in self._lines]
        if not distances or min(distances) > _ON_RING_M:
            return False
        which = int(np.argmin(distances))
        lawn, line = self._lawn[which], self._lines[which]
        first = float(line.project(start))
        chain_span = (first, first + length)
        if (
            float(shapely.distance(line, shapely.Point(ring.points[chain[-1]]))) > _ON_RING_M
            or length >= line.length
        ):
            return False
        noded, fixed = self._fix_points(lawn, line)
        perimeter = float(line.length)
        along = np.concatenate(([0.0], np.cumsum(noded.lengths)))
        corner_ids: dict[int, int] = {}

        def in_chain(vertex: int) -> bool:
            return any(
                chain_span[0] - _ON_RING_M <= along[vertex] + shift * perimeter <= chain_span[1] + _ON_RING_M
                for shift in (-1, 0, 1)
            )

        def corner_of(point: _Fixed) -> int | None:
            if not (point.corner and in_chain(point.vertex)):
                return None
            if point.vertex not in corner_ids:
                corner_ids[point.vertex] = len(self.corners)
                self.corners.append(Corner(noded.position_at_vertex(point.vertex)))
            return corner_ids[point.vertex]

        def free_of(point: _Fixed) -> float | None:
            return noded.position_at_vertex(point.vertex).free_rad if point.corner else None

        count = len(noded.points)
        closed = len(fixed) <= 1
        if closed:
            # One corner or standing head ends and starts the run; with none, the ring is one
            # closed run from its first vertex.
            only = fixed[0] if fixed else _Fixed(0, False, False)
            pairs = [(only, only)]
        else:
            pairs = list(zip(fixed, [*fixed[1:], fixed[0]]))
        for here, there in pairs:
            path = [here.vertex]
            while True:
                path.append((path[-1] + 1) % count)
                if path[-1] == there.vertex:
                    break
            begins = float(along[here.vertex])
            span = float(sum(noded.lengths[path[:-1]]))
            territory = _territory(chain_span, begins, span, perimeter)
            if not territory:
                continue
            if here.standing:
                territory[0] = (0.0, territory[0][1])
            if there.standing:
                territory[-1] = (territory[-1][0], span)
            self.runs.append(
                Run(
                    noded,
                    path,
                    closed,
                    corner_of(here),
                    corner_of(there),
                    free_of(here),
                    free_of(there),
                    territory,
                )
            )
        return True

    def _fix_points(self, lawn: Ring, line: shapely.LinearRing) -> tuple[Ring, list[_Fixed]]:
        """Return the lawn ring with a vertex added wherever a head stands on it, and the vertices
        that end its runs, in order: its corners and those heads."""
        perimeter = float(line.length)
        if len(self._standing):
            near = self._standing[
                np.asarray(shapely.distance(shapely.points(self._standing), line)) <= _ON_RING_M
            ]
        else:
            near = self._standing
        heads = (
            np.sort(np.asarray(shapely.line_locate_point(line, shapely.points(near)), dtype=np.float64))
            if len(near)
            else np.zeros(0)
        )
        vertices = np.concatenate(([0.0], np.cumsum(lawn.lengths)))[:-1]
        # A head at a vertex, or at the ring's start, adds none.
        added = [
            float(d)
            for d in heads
            if np.abs(vertices - d).min() > _SAME_POINT_M and abs(perimeter - d) > _SAME_POINT_M
        ]
        added = sorted(set(round(d, 9) for d in added))
        if added:
            points = np.vstack((lawn.points, shapely.get_coordinates(shapely.line_interpolate_point(line, added))))
            order = np.argsort(np.concatenate((vertices, added)), kind="stable")
            points = points[order]
            noded = Ring(np.vstack((points, points[:1])))
        else:
            noded = lawn
        along = np.concatenate(([0.0], np.cumsum(noded.lengths)))[:-1]
        standing: set[int] = set()
        for d in heads:
            gap = np.abs(along - d)
            gap = np.minimum(gap, perimeter - gap)
            standing.add(int(np.argmin(gap)))
        corners = {v for v in range(len(noded.points)) if abs(noded.turns[v]) > _CORNER_TURN_RAD}
        fixed = [_Fixed(v, v in corners, v in standing) for v in sorted(corners | standing)]
        return noded, fixed

    # -- a ring planned on its own: no seam touches it -----------------------------------------

    def _add_runs(self, ring: Ring, vertices: list[int], closed: bool) -> None:
        """Add the corners and runs of a stretch of the ring: all of it if ``closed``."""
        count = len(ring.points)
        corner_vertices = [v for v in vertices if abs(ring.turns[v]) > _CORNER_TURN_RAD]
        if not corner_vertices:
            if closed:
                self.runs.append(Run(ring, [*range(count), 0], True, None, None))
            else:
                self.runs.append(Run(ring, vertices, False, None, None))
            return
        corner_ids = {}
        for vertex in corner_vertices:
            corner_ids[vertex] = len(self.corners)
            self.corners.append(Corner(ring.position_at_vertex(vertex)))
        free = {v: ring.position_at_vertex(v).free_rad for v in corner_vertices}
        if closed:
            for start, end in zip(corner_vertices, [*corner_vertices[1:], corner_vertices[0]]):
                path = [start]
                while True:
                    path.append((path[-1] + 1) % count)
                    if path[-1] == end:
                        break
                self.runs.append(
                    Run(
                        ring,
                        path,
                        len(corner_vertices) == 1,
                        corner_ids[start],
                        corner_ids[end],
                        free[start],
                        free[end],
                    )
                )
            return
        # An open stretch whose lawn outline cannot be found: a run from its first end to the first
        # corner, between corners, and from the last corner to its other end.
        inside = [v for v in corner_vertices if v not in (vertices[0], vertices[-1])]
        breaks = [vertices[0], *inside, vertices[-1]]
        for start, end in zip(breaks, breaks[1:]):
            path = vertices[vertices.index(start) : vertices.index(end) + 1]
            self.runs.append(
                Run(
                    ring,
                    path,
                    False,
                    corner_ids.get(start),
                    corner_ids.get(end),
                    free.get(start),
                    free.get(end),
                )
            )


def _territory(
    chain: tuple[float, float], begins: float, span: float, perimeter: float
) -> list[tuple[float, float]]:
    """Return the stretches of a run that a chain covers, as distances from the run's start.

    The run starts ``begins`` along its ring and is ``span`` long; the chain goes from ``chain[0]``
    to ``chain[1]`` along the same ring, which has the length ``perimeter`` and may be walked
    round once more than the chain's own numbers say.
    """
    stretches: list[tuple[float, float]] = []
    for shift in (-1, 0, 1):
        low = max(begins, chain[0] + shift * perimeter)
        high = min(begins + span, chain[1] + shift * perimeter)
        if high - low > _ON_RING_M:
            stretches.append((low - begins, high - begins))
    return stretches


def _chains(on_seam: NDArray[np.bool_]) -> list[list[int]]:
    """Return the maximal stretches of outline in a ring, as vertex indices in order.

    ``on_seam`` says, per edge (vertex to the next), whether it lies along a seam. A stretch
    starts at the vertex a seam edge arrives at and ends at the vertex the next one leaves.
    """
    count = len(on_seam)
    first = next(i for i in range(count) if on_seam[i - 1] and not on_seam[i])
    chains: list[list[int]] = []
    index = first
    while len(chains) == 0 or index != first:
        chain = [index]
        while not on_seam[chain[-1]]:
            chain.append((chain[-1] + 1) % count)
        chains.append(chain)
        index = chain[-1]
        while on_seam[index]:
            index = (index + 1) % count
    return chains


def _noded_at(
    seam: shapely.Geometry | None, coordinates: NDArray[np.float64]
) -> NDArray[np.float64]:
    """Return the ring's coordinates with a vertex added wherever a seam begins or ends mid-edge.

    Then every edge lies wholly along a seam or wholly off it, whatever the division did to
    the vertices of the areas that meet there.
    """
    if seam is None:
        return coordinates
    line = shapely.LinearRing(coordinates)
    ends = np.unique(np.round(shapely.get_coordinates(seam), 9), axis=0)
    ends = ends[shapely.distance(shapely.points(ends), line) <= _ON_SEAM_M]
    vertices = coordinates[:-1]
    if not len(ends) or not len(vertices):
        return coordinates
    apart = np.hypot(*(ends[:, None, :] - vertices[None, :, :]).transpose(2, 0, 1)).min(axis=1)
    ends = ends[apart > _SAME_POINT_M]
    if not len(ends):
        return coordinates
    along = [line.project(shapely.Point(end)) for end in ends]
    walked = np.concatenate(([0.0], np.cumsum(np.hypot(*np.diff(coordinates, axis=0).T))))[:-1]
    order = np.argsort(np.concatenate((walked, along)), kind="stable")
    merged = np.concatenate((vertices, ends))[order]
    return np.vstack((merged, merged[:1]))


def _on_seam(ring: Ring, seam: shapely.Geometry | None) -> NDArray[np.bool_]:
    """Return, per edge of the ring (vertex to the next), whether it lies along a seam.

    The ring is noded at the seams' ends, so an edge is on a seam or off it, never part of
    each, and its middle tells which.
    """
    count = len(ring.points)
    if seam is None:
        return np.zeros(count, dtype=bool)
    middles = (ring.points + np.roll(ring.points, -1, axis=0)) / 2
    return np.asarray(shapely.distance(shapely.points(middles), seam) <= _ON_SEAM_M)
