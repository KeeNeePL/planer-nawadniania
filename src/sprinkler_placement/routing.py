"""Routing: lay each zone's pipe from the manifold, in trenches the zones share where they can.

Every zone's valve sits in one manifold at the source. Each zone's pipe is a tree grown greedily on
the cell grid: starting at the manifold, the nearest unconnected head is joined to the tree built so
far by a shortest path searched from the whole tree at once (the Takahashi-Matsuyama heuristic,
within twice the optimal tree), so branch points fall wherever the paths meet. Zones are routed one
at a time, largest first, and a cell an earlier zone dug costs a fraction of a fresh one, so later
zones seek the trenches already open.

The search shapes the trenches as well as their length. A turn costs as much as a stretch of trench
and doubling back is forbidden. A trench carries a few pipes at most, and keeps clear of buildings.
At the end the network is pulled taut once, as trenches, so that zones sharing a trench stay
together. It never moves a head or changes a zone.
"""

from __future__ import annotations

import heapq
import math
from collections import Counter, defaultdict, deque
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from typing import cast

import numpy as np
import shapely
from shapely.geometry import LineString
from shapely.geometry import Point as ShapelyPoint
from shapely.geometry.base import BaseGeometry

from sprinkler_placement.domain import CellKind, Placement, Point
from sprinkler_placement.garden import Garden, ObstacleCategory
from sprinkler_placement.grid import GardenGrid
from sprinkler_placement.surface import STRAIGHTENING_TOLERANCE_M
from sprinkler_placement.zoning import Zone

_HARDSCAPE_MULTIPLIER = cast(float, CellKind.HARDSCAPE.dig_cost_multiplier)

# The eight ways to step between cells, as (row, column) offsets, 45 degrees apart and in order,
# so the turn between two steps is the distance round the ring. A ninth state is "no direction yet".
_DIRECTIONS = ((0, 1), (1, 1), (1, 0), (1, -1), (0, -1), (-1, -1), (-1, 0), (-1, 1))
_NO_DIRECTION = len(_DIRECTIONS)
_STATES = _NO_DIRECTION + 1
# Turns of more than two steps round the ring (90 degrees) double back, and are not allowed.
_MAX_TURN_STEPS = 2

# A cell exactly the clearance away, as a building drawn along the cell grid leaves it, is open.
_CLEARANCE_SLACK_M = 1e-9
# Slack for comparing the cost of a straight line with the path it replaces.
_COST_SLACK_M = 1e-9
# How far from a head a pipe may come to it: past the clearance ring and two cells more.
_ACCESS_CELLS_BEYOND_CLEARANCE = 2
# Spurs from a head to the cells that could carry its pipe are tried nearest first, this many at most.
_ACCESS_CANDIDATES = 4
# A spur costs a little more than the same length of trench, so a pipe that can run on to a head's
# own cell does, instead of ending a cell short and leaving a spur there.
_SPUR_COST_FACTOR = 1.001
# Lengths below this are noise.
_LENGTH_EPS_M = 1e-6
# A turn of up to this many degrees is the pipe bent, with no fitting; a sharper one takes a 90 degree elbow.
_BENT_MAX_DEG = 67.5
_MAX_TURN_DEG = 90.0 + 1e-6


@dataclass(frozen=True, slots=True)
class RoutingParameters:
    """What routing assumes, every figure of it tunable.

    ``pipes_per_trench`` is how many zones' pipes one cell may carry; a cell within
    ``manifold_radius_m`` of the source is exempt, because every zone's pipe leaves there anyway.
    A turn of 45 or 90 degrees costs ``turn_45_cost_m`` or ``turn_90_cost_m`` of fresh lawn trench.
    A cell an earlier zone dug costs ``trench_discount`` of a fresh one. Lawn and beds dig at
    one, hardscape at ``hardscape_multiplier``, and buildings are impassable, with
    ``building_clearance_m`` of ground around them closed to digging.
    """

    cell_size_m: float = 0.5
    pipes_per_trench: int = 3
    manifold_radius_m: float = 1.0
    turn_45_cost_m: float = 0.5
    turn_90_cost_m: float = 1.0
    trench_discount: float = 0.2
    hardscape_multiplier: float = _HARDSCAPE_MULTIPLIER
    building_clearance_m: float = 0.5

    def __post_init__(self) -> None:
        if not (math.isfinite(self.cell_size_m) and self.cell_size_m > 0):
            raise ValueError("cell_size_m must be positive")
        if self.pipes_per_trench < 1:
            raise ValueError("pipes_per_trench must be at least 1")
        for name in ("manifold_radius_m", "turn_45_cost_m", "turn_90_cost_m", "building_clearance_m"):
            if not (math.isfinite(getattr(self, name)) and getattr(self, name) >= 0):
                raise ValueError(f"{name} must be non-negative")
        if not 0 < self.trench_discount <= 1:
            raise ValueError("trench_discount must be in the interval (0, 1]")
        if not (math.isfinite(self.hardscape_multiplier) and self.hardscape_multiplier > 0):
            raise ValueError("hardscape_multiplier must be positive")

    def dig_multiplier(self, kind: CellKind) -> float | None:
        """Return how much dearer a trench is on this kind of cell, or ``None`` where it may not run."""
        if kind is CellKind.HARDSCAPE:
            return self.hardscape_multiplier
        return kind.dig_cost_multiplier


@dataclass(frozen=True, slots=True)
class TrenchSegment:
    """A straight stretch of trench, with the zones whose pipes lie in it.

    ``zones`` are zone numbers, ascending. ``is_lead`` marks the short stretch from the source to the
    trench, or from the trench to a head: it pays no turn cost and, being where a pipe must reach
    a wall or a tap, is not held to the clearance from buildings. ``crosses_hardscape`` says the
    segment runs over paving.
    """

    start: Point
    end: Point
    zones: tuple[int, ...]
    is_lead: bool = False
    crosses_hardscape: bool = False

    @property
    def length_m(self) -> float:
        """Return how long the segment is."""
        return self.start.distance_to(self.end)


@dataclass(frozen=True, slots=True)
class Fittings:
    """The fittings a pipe implies.

    Each branch point is a tee and each head gets a connector. A turn of up to 67.5 degrees is the
    pipe bent and takes no fitting; a sharper turn takes one 90 degree elbow.
    """

    tees: int = 0
    elbows: int = 0
    connectors: int = 0

    def __add__(self, other: Fittings) -> Fittings:
        return Fittings(self.tees + other.tees, self.elbows + other.elbows, self.connectors + other.connectors)


@dataclass(frozen=True, slots=True)
class ZonePipe:
    """One zone's pipe: the segments it runs along and the fittings it needs."""

    zone_number: int
    segments: tuple[TrenchSegment, ...]
    fittings: Fittings

    @property
    def length_m(self) -> float:
        """Return how much pipe the zone needs."""
        return sum(segment.length_m for segment in self.segments)


@dataclass(frozen=True, slots=True)
class UnconnectedHead:
    """A head no legal pipe reaches: walled off by buildings or the clearance around them."""

    zone_number: int
    head_index: int


@dataclass(frozen=True, slots=True)
class OverCapacity:
    """A stretch of trench carrying more pipes than a trench should: a warning, never a refusal."""

    segment: TrenchSegment
    pipes: int


@dataclass(frozen=True, slots=True)
class TrenchNetwork:
    """The trenches of a garden and the pipe each zone lays in them.

    ``segments`` are the trench network, every stretch once however many pipes it carries.
    ``pipes`` hold each zone's pipe, in zone order. ``unconnected`` names the heads no pipe could
    reach. ``over_capacity`` warns where a trench carries more pipes than the plan wanted.
    """

    segments: tuple[TrenchSegment, ...]
    pipes: tuple[ZonePipe, ...]
    unconnected: tuple[UnconnectedHead, ...] = ()
    over_capacity: tuple[OverCapacity, ...] = ()

    @property
    def fittings(self) -> Fittings:
        """Return the fittings of every zone's pipe."""
        return sum((pipe.fittings for pipe in self.pipes), Fittings())


ROUTING_DEFAULTS = RoutingParameters()


def route_pipes(
    placements: Sequence[Placement],
    zones: Sequence[Zone],
    garden: Garden,
    source: Point,
    parameters: RoutingParameters = ROUTING_DEFAULTS,
) -> TrenchNetwork:
    """Lay every zone's pipe from the manifold at ``source``, over the cell grid of the garden, straightened as placement straightens it.

    Zones are routed largest first, then by flow and number, so the same input routes the same way
    twice. A head the pipes cannot reach is named in ``unconnected`` and left out; a trench that
    had to carry more pipes than ``parameters`` allow is warned about in ``over_capacity``.
    """
    ground = _Ground(garden.straightened(STRAIGHTENING_TOLERANCE_M), parameters)
    ordered = sorted(zones, key=lambda zone: (-len(zone.head_indices), -zone.flow_lpm, zone.number))
    starts = ground.access(source)
    if not starts:
        return _network_without_pipes(ordered)
    start, _ = min(starts, key=lambda candidate: (candidate[1], candidate[0]))
    reachable = ground.reachable_from(start)
    router = _Router(ground, parameters)
    at_manifold = ground.within(source, parameters.manifold_radius_m)
    counts = np.zeros(ground.width * ground.height, dtype=np.int32)
    trees: dict[int, _ZoneTree] = {}
    unconnected: list[UnconnectedHead] = []
    for zone in ordered:
        wanted: dict[int, list[tuple[int, float]]] = {}
        for head_index in zone.head_indices:
            accesses = [
                (cell, lead_m * ground.multiplier[cell] * _SPUR_COST_FACTOR)
                for cell, lead_m in ground.access(placements[head_index].point)
                if cell in reachable
            ]
            if accesses:
                wanted[head_index] = accesses
            else:
                unconnected.append(UnconnectedHead(zone.number, head_index))
        tree = _route_zone(zone.number, wanted, start, counts, at_manifold, ground, router, parameters, unconnected)
        trees[zone.number] = tree
        counts[list(tree.cells)] += 1
    network = _taut_network(trees, placements, ground, start, source, parameters, at_manifold)
    return TrenchNetwork(
        network.segments,
        network.pipes,
        tuple(sorted(unconnected, key=lambda head: (head.zone_number, head.head_index))),
        network.over_capacity,
    )


def _taut_network(
    trees: Mapping[int, _ZoneTree],
    placements: Sequence[Placement],
    ground: _Ground,
    start: int,
    source: Point,
    parameters: RoutingParameters,
    at_manifold: np.ndarray,
) -> _Assembled:
    """Assemble the network with its trenches pulled taut, keeping every pipe from doubling back.

    Pulling each chain taut on its own can leave a pipe turning too sharply where two chains meet,
    though every turn of the grid path was within 90 degrees. Where it does, the cells at the turn
    and the steps either side of it keep their grid path, and the network is pulled taut again; a
    network that cannot be repaired this way is left as the grid paths run.
    """
    pinned: set[int] = set()
    exempt = at_manifold.tolist()
    while True:
        assembled = _assemble(trees, placements, ground, start, source, parameters, exempt, pinned, taut=True)
        if not assembled.doubled_back:
            return assembled
        if assembled.doubled_back <= pinned:
            return _assemble(trees, placements, ground, start, source, parameters, exempt, pinned, taut=False)
        pinned |= assembled.doubled_back


def _network_without_pipes(zones: Sequence[Zone]) -> TrenchNetwork:
    """Return the network of a source no pipe can leave: every head is unconnected."""
    return TrenchNetwork(
        (),
        tuple(ZonePipe(zone.number, (), Fittings()) for zone in sorted(zones, key=lambda zone: zone.number)),
        tuple(
            UnconnectedHead(zone.number, head_index)
            for zone in sorted(zones, key=lambda zone: zone.number)
            for head_index in zone.head_indices
        ),
    )


# --- the ground: which cells a trench may use, and at what price -------------------------------------


class _Ground:
    """The garden as routing sees it: per cell, whether a trench may run there and its dig cost.

    Cells are indexed ``row * width + column``. A cell is closed to digging when it holds a
    building or lies beyond the trimmed parcel, and when any part of it is nearer a building than
    the clearance, so a line drawn between centres of open cells keeps the clearance everywhere.
    """

    def __init__(self, garden: Garden, parameters: RoutingParameters) -> None:
        grid = GardenGrid.from_garden(garden, parameters.cell_size_m)
        self.cell_m = grid.cell_size_m
        self.origin = grid.origin
        self.height, self.width = grid.shape
        kinds = grid.cells
        multiplier = np.zeros(kinds.shape, dtype=np.float64)
        for kind in (CellKind.LAWN, CellKind.BED, CellKind.HARDSCAPE):
            multiplier[kinds == kind] = parameters.dig_multiplier(kind) or 0.0
        blocked = multiplier == 0.0
        self.buildings = _union(
            [obstacle.outline for obstacle in garden.obstacles if obstacle.category is ObstacleCategory.BUILDING]
        )
        if not self.buildings.is_empty and parameters.building_clearance_m > 0:
            blocked |= self._within_clearance(parameters.building_clearance_m)
        self.hardscape = garden.obstacle_ground.get(ObstacleCategory.HARDSCAPE)
        self.blocked: list[bool] = blocked.ravel().tolist()
        self.multiplier: list[float] = multiplier.ravel().tolist()
        self.multiplier_array = multiplier.ravel()
        self.access_radius_m = parameters.building_clearance_m + _ACCESS_CELLS_BEYOND_CLEARANCE * self.cell_m

    def _within_clearance(self, clearance_m: float) -> np.ndarray:
        """Return which cells have a part nearer than ``clearance_m`` to a building."""
        min_x, min_y, max_x, max_y = self.buildings.bounds
        first_row = max(0, math.floor((min_y - clearance_m - self.origin.y) / self.cell_m))
        last_row = min(self.height - 1, math.floor((max_y + clearance_m - self.origin.y) / self.cell_m))
        first_column = max(0, math.floor((min_x - clearance_m - self.origin.x) / self.cell_m))
        last_column = min(self.width - 1, math.floor((max_x + clearance_m - self.origin.x) / self.cell_m))
        close = np.zeros((self.height, self.width), dtype=np.bool_)
        if first_row > last_row or first_column > last_column:
            return close
        rows, columns = np.meshgrid(
            np.arange(first_row, last_row + 1), np.arange(first_column, last_column + 1), indexing="ij"
        )
        left = self.origin.x + columns * self.cell_m
        bottom = self.origin.y + rows * self.cell_m
        squares = shapely.box(left, bottom, left + self.cell_m, bottom + self.cell_m)
        close[first_row : last_row + 1, first_column : last_column + 1] = (
            shapely.distance(squares, self.buildings) < clearance_m - _CLEARANCE_SLACK_M
        )
        return close

    def within(self, point: Point, radius_m: float) -> np.ndarray:
        """Return, for every cell, whether its centre is within ``radius_m`` of ``point``."""
        rows, columns = np.divmod(np.arange(self.width * self.height), self.width)
        x = self.origin.x + (columns + 0.5) * self.cell_m
        y = self.origin.y + (rows + 0.5) * self.cell_m
        return np.hypot(x - point.x, y - point.y) <= radius_m

    def cell_at(self, point: Point) -> int:
        """Return the cell a point falls in."""
        row = math.floor((point.y - self.origin.y) / self.cell_m)
        column = math.floor((point.x - self.origin.x) / self.cell_m)
        return row * self.width + column

    def centre(self, cell: int) -> Point:
        """Return the centre of a cell."""
        row, column = divmod(cell, self.width)
        return Point(self.origin.x + (column + 0.5) * self.cell_m, self.origin.y + (row + 0.5) * self.cell_m)

    def access(self, point: Point) -> list[tuple[int, float]]:
        """Return the open cells a pipe could reach ``point`` from, nearest first, with the spur's length.

        The spur from the cell's centre to the point must not cross a building. A point on open
        ground has its own cell first; one against a wall has to be reached from a cell further off.
        """
        reach = math.ceil(self.access_radius_m / self.cell_m)
        row = math.floor((point.y - self.origin.y) / self.cell_m)
        column = math.floor((point.x - self.origin.x) / self.cell_m)
        candidates: list[tuple[float, int]] = []
        for near_row in range(max(0, row - reach), min(self.height, row + reach + 1)):
            for near_column in range(max(0, column - reach), min(self.width, column + reach + 1)):
                cell = near_row * self.width + near_column
                if self.blocked[cell]:
                    continue
                distance = point.distance_to(self.centre(cell))
                if distance <= self.access_radius_m:
                    candidates.append((distance, cell))
        accesses: list[tuple[int, float]] = []
        for distance, cell in sorted(candidates):
            if self._spur_is_clear(self.centre(cell), point):
                accesses.append((cell, distance))
                if len(accesses) == _ACCESS_CANDIDATES:
                    break
        return accesses

    def _spur_is_clear(self, start: Point, end: Point) -> bool:
        if self.buildings.is_empty or start.distance_to(end) < _LENGTH_EPS_M:
            return True
        spur = LineString([(start.x, start.y), (end.x, end.y)])
        return float(spur.intersection(self.buildings).length) < _LENGTH_EPS_M

    def reachable_from(self, start: int) -> set[int]:
        """Return the open cells joined to ``start`` by steps a trench may take."""
        reached = {start}
        frontier = deque([start])
        while frontier:
            cell = frontier.popleft()
            for row_step, column_step in _DIRECTIONS:
                neighbour = cell + row_step * self.width + column_step
                if neighbour in reached or self.blocked[neighbour] or not self.can_step(cell, row_step, column_step):
                    continue
                reached.add(neighbour)
                frontier.append(neighbour)
        return reached

    def can_step(self, cell: int, row_step: int, column_step: int) -> bool:
        """Whether a step is not a diagonal squeezed between two closed cells, a gap of no width."""
        if row_step == 0 or column_step == 0:
            return True
        return not (self.blocked[cell + row_step * self.width] and self.blocked[cell + column_step])


def _union(outlines: Sequence[BaseGeometry]) -> BaseGeometry:
    """Return the shapes as one region, each repaired first."""
    return shapely.union_all([shapely.make_valid(outline) for outline in outlines])


# --- growing one zone's tree ---------------------------------------------------------------------


@dataclass(slots=True)
class _ZoneTree:
    """One zone's tree on the grid: the cells and steps it uses, and where each head's spur starts."""

    zone_number: int
    cells: set[int]
    edges: set[tuple[int, int]]
    leads: list[tuple[int, int]]


def _route_zone(
    zone_number: int,
    wanted: dict[int, list[tuple[int, float]]],
    start: int,
    counts: np.ndarray,
    at_manifold: np.ndarray,
    ground: _Ground,
    router: _Router,
    parameters: RoutingParameters,
    unconnected: list[UnconnectedHead],
) -> _ZoneTree:
    """Connect a zone's heads to the manifold one by one, the nearest first, and return its tree."""
    dug = counts > 0
    dig = (ground.multiplier_array * np.where(dug, parameters.trench_discount, 1.0)).tolist()
    full = (counts >= parameters.pipes_per_trench) & ~at_manifold
    strict_blocked = (np.array(ground.blocked) | full).tolist()
    tree = _ZoneTree(zone_number, {start}, set(), [])
    dig[start] = 0.0
    remaining = dict(wanted)
    leads: dict[int, int] = {}
    while remaining:
        found = router.grow(tree.cells, remaining, strict_blocked, dig)
        if found is None:
            # No head is reachable within the limit: route past it, and let the warning say so.
            found = router.grow(tree.cells, remaining, ground.blocked, dig)
        if found is None:
            unconnected.extend(UnconnectedHead(zone_number, head) for head in sorted(remaining))
            break
        head, path = found
        for cell, following in zip(path, path[1:], strict=False):
            tree.edges.add((min(cell, following), max(cell, following)))
        for cell in path:
            tree.cells.add(cell)
            dig[cell] = 0.0
        leads[head] = path[-1]
        del remaining[head]
    tree.leads = sorted(leads.items())
    return tree


class _Router:
    """The shortest-path search that grows a tree: Dijkstra over a cell and the direction it was entered in."""

    def __init__(self, ground: _Ground, parameters: RoutingParameters) -> None:
        turn_cost = [0.0, parameters.turn_45_cost_m, parameters.turn_90_cost_m]
        # For each direction a cell was entered in, the steps that may follow it, as (step, offset to the
        # next cell, cost of the turn, half the step's length, offsets of the two cells a diagonal step
        # squeezes between). A step along a row or column squeezes between the cell and itself, open by
        # the time the search stands in it.
        self._moves: list[list[tuple[int, int, float, float, int, int]]] = []
        for direction in range(_STATES):
            moves = []
            for step, (row_step, column_step) in enumerate(_DIRECTIONS):
                bend = 0
                if direction != _NO_DIRECTION:
                    bend = min((step - direction) % len(_DIRECTIONS), (direction - step) % len(_DIRECTIONS))
                    if bend > _MAX_TURN_STEPS:
                        continue
                diagonal = bool(row_step and column_step)
                moves.append(
                    (
                        step,
                        row_step * ground.width + column_step,
                        turn_cost[bend],
                        0.5 * ground.cell_m * (math.sqrt(2) if diagonal else 1.0),
                        row_step * ground.width if diagonal else 0,
                        column_step if diagonal else 0,
                    )
                )
            self._moves.append(moves)

    def grow(
        self,
        tree: set[int],
        wanted: Mapping[int, Sequence[tuple[int, float]]],
        blocked: Sequence[bool],
        dig: Sequence[float],
    ) -> tuple[int, list[int]] | None:
        """Find the cheapest path from any cell of ``tree`` to any head still wanted.

        Returns the head and the cells to it, starting in the tree, or ``None`` when no head can be
        reached. A branch leaves the tree in any direction without a turn; after that every change
        of direction costs, and one of more than 90 degrees is not allowed. A head costs its spur
        on top of the path to the cell it is reached from, and a spur pays no turn.
        """
        heads_at: dict[int, list[tuple[int, float]]] = {}
        for head, accesses in sorted(wanted.items()):
            for cell, spur_cost in accesses:
                heads_at.setdefault(cell, []).append((head, spur_cost))
        best: dict[int, float] = {}
        parent: dict[int, int] = {}
        heap: list[tuple[float, int, int]] = []
        sequence = 0
        for cell in sorted(tree):
            key = cell * _STATES + _NO_DIRECTION
            best[key] = 0.0
            heap.append((0.0, sequence, key))
            sequence += 1
        heapq.heapify(heap)
        spurs: list[tuple[int, int]] = []
        spurred: set[int] = set()
        while heap:
            cost, _, key = heapq.heappop(heap)
            if key < 0:
                head, arrived = spurs[-key - 1]
                return head, self._cells(parent, arrived)
            if cost > best[key]:
                continue
            cell, direction = divmod(key, _STATES)
            if cell in heads_at and cell not in spurred:
                spurred.add(cell)
                for head, spur_cost in heads_at[cell]:
                    spurs.append((head, key))
                    heapq.heappush(heap, (cost + spur_cost, sequence, -len(spurs)))
                    sequence += 1
            here = dig[cell]
            for step, offset, turn, half_step_m, side, other_side in self._moves[direction]:
                neighbour = cell + offset
                if blocked[neighbour] or neighbour in tree or (blocked[cell + side] and blocked[cell + other_side]):
                    continue
                new_cost = cost + turn + half_step_m * (here + dig[neighbour])
                new_key = neighbour * _STATES + step
                if new_cost < best.get(new_key, math.inf):
                    best[new_key] = new_cost
                    parent[new_key] = key
                    heapq.heappush(heap, (new_cost, sequence, new_key))
                    sequence += 1
        return None

    @staticmethod
    def _cells(parent: dict[int, int], key: int) -> list[int]:
        cells = [key // _STATES]
        while key in parent:
            key = parent[key]
            cells.append(key // _STATES)
        cells.reverse()
        return cells


# --- the network: pull the trenches taut, then read each zone's pipe off them --------------------


@dataclass(frozen=True, slots=True)
class _Assembled:
    """The network, and the cells where pulling taut made a pipe turn by more than 90 degrees."""

    segments: tuple[TrenchSegment, ...]
    pipes: tuple[ZonePipe, ...]
    over_capacity: tuple[OverCapacity, ...]
    doubled_back: frozenset[int] = frozenset()


def _assemble(
    trees: Mapping[int, _ZoneTree],
    placements: Sequence[Placement],
    ground: _Ground,
    start: int,
    source: Point,
    parameters: RoutingParameters,
    at_manifold: Sequence[bool],
    pinned: set[int],
    *,
    taut: bool,
) -> _Assembled:
    """Turn the zones' trees into trench segments and pipes, pulling the trenches taut if ``taut``."""
    edge_zones: dict[tuple[int, int], set[int]] = defaultdict(set)
    terminals = {start}
    for number, tree in trees.items():
        for edge in tree.edges:
            edge_zones[edge].add(number)
        terminals.update(cell for _, cell in tree.leads)
    pieces: dict[tuple[tuple[float, float], tuple[float, float]], _Piece] = {}

    def add(first: Point, second: Point, zones: set[int], *, lead: bool) -> None:
        if first.distance_to(second) < _LENGTH_EPS_M or not zones:
            return
        key = _segment_key(first, second)
        if key in pieces:
            piece = pieces[key]
            piece.zones |= zones
            piece.lead = piece.lead and lead
        else:
            pieces[key] = _Piece(first, second, set(zones), lead)

    chains = _chains({edge: frozenset(numbers) for edge, numbers in edge_zones.items()}, terminals)
    usage: dict[int, Counter[int]] = defaultdict(Counter)
    for cells, zones in chains:
        for cell in set(cells):
            usage[cell].update(zones)
    for cells, zones in chains:
        if taut:
            vertices = _pulled_taut(cells, zones, ground, parameters, usage, at_manifold, pinned)
        else:
            vertices = _without_collinear(cells, ground)
        points = [ground.centre(cell) for cell in vertices]
        for first, second in zip(points, points[1:], strict=False):
            add(first, second, set(zones), lead=False)
    connected = {number for number, tree in trees.items() if tree.leads}
    add(source, ground.centre(start), connected, lead=True)
    for number, tree in trees.items():
        for head, cell in tree.leads:
            add(ground.centre(cell), placements[head].point, {number}, lead=True)

    hardscape = ground.hardscape
    segments = tuple(
        TrenchSegment(
            piece.start,
            piece.end,
            tuple(sorted(piece.zones)),
            piece.lead,
            hardscape is not None
            and not hardscape.is_empty
            and _length_within(piece.start, piece.end, hardscape) > _LENGTH_EPS_M,
        )
        for piece in sorted(
            pieces.values(), key=lambda piece: (piece.start.x, piece.start.y, piece.end.x, piece.end.y)
        )
    )
    pipes = tuple(
        ZonePipe(number, laid, fittings_of(laid, source, len(trees[number].leads)))
        for number in sorted(trees)
        for laid in [tuple(segment for segment in segments if number in segment.zones)]
    )
    doubled_back = frozenset(
        ground.cell_at(Point(*node)) for pipe in pipes for node in _doubling_nodes(pipe.segments)
    )
    return _Assembled(segments, pipes, _over_capacity(segments, source, parameters), doubled_back)


@dataclass(slots=True)
class _Piece:
    start: Point
    end: Point
    zones: set[int]
    lead: bool


def _segment_key(first: Point, second: Point) -> tuple[tuple[float, float], tuple[float, float]]:
    ends = sorted([(round(first.x, 6), round(first.y, 6)), (round(second.x, 6), round(second.y, 6))])
    return ends[0], ends[1]


def _length_within(start: Point, end: Point, region: BaseGeometry) -> float:
    return float(LineString([(start.x, start.y), (end.x, end.y)]).intersection(region).length)


def _chains(
    edge_zones: Mapping[tuple[int, int], frozenset[int]], terminals: set[int]
) -> list[tuple[list[int], frozenset[int]]]:
    """Split the trench network into chains: runs of cells between the nodes where it forks, ends,
    or changes the zones it carries, each chain carrying one set of zones all along."""
    adjacency: dict[int, list[int]] = defaultdict(list)
    for first, second in edge_zones:
        adjacency[first].append(second)
        adjacency[second].append(first)
    for neighbours in adjacency.values():
        neighbours.sort()

    def zones_between(first: int, second: int) -> frozenset[int]:
        return edge_zones[(min(first, second), max(first, second))]

    def is_node(cell: int) -> bool:
        neighbours = adjacency[cell]
        return (
            cell in terminals
            or len(neighbours) != 2
            or zones_between(cell, neighbours[0]) != zones_between(cell, neighbours[1])
        )

    walked: set[tuple[int, int]] = set()
    chains: list[tuple[list[int], frozenset[int]]] = []
    for node in sorted(adjacency):
        if not is_node(node):
            continue
        for neighbour in adjacency[node]:
            if (min(node, neighbour), max(node, neighbour)) in walked:
                continue
            cells = [node, neighbour]
            walked.add((min(node, neighbour), max(node, neighbour)))
            while not is_node(cells[-1]):
                following = next(other for other in adjacency[cells[-1]] if other != cells[-2])
                walked.add((min(cells[-1], following), max(cells[-1], following)))
                cells.append(following)
            chains.append((cells, zones_between(node, neighbour)))
    return chains


def _without_collinear(cells: list[int], ground: _Ground) -> list[int]:
    """Drop the cells a chain runs straight through."""
    kept = [cells[0]]
    for index in range(1, len(cells) - 1):
        if _step(cells[index - 1], cells[index], ground) != _step(cells[index], cells[index + 1], ground):
            kept.append(cells[index])
    kept.append(cells[-1])
    return kept


def _step(first: int, second: int, ground: _Ground) -> tuple[int, int]:
    """Return the rows and columns from one cell to another."""
    first_row, first_column = divmod(first, ground.width)
    second_row, second_column = divmod(second, ground.width)
    return second_row - first_row, second_column - first_column


def _pulled_taut(
    cells: list[int],
    zones: frozenset[int],
    ground: _Ground,
    parameters: RoutingParameters,
    usage: dict[int, Counter[int]],
    at_manifold: Sequence[bool],
    pinned: set[int],
) -> list[int]:
    """Pull a chain taut: replace runs of its steps by one straight line wherever the line is legal.

    A line is legal when every cell it runs through for any length is open to digging, none is
    dearer than the dearest cell of the run it replaces, and it costs no more than that run. A
    line also may not turn more than 90 degrees from the one before, nor run through a cell that
    other chains have filled to the limit, unless the chain was in that cell already. ``usage``
    holds the zones in each cell, and is brought up to date with the lines chosen. A cell in
    ``pinned`` keeps the steps into and out of it as the grid path ran.
    """
    if len(cells) < 3:
        return cells
    multiplier = ground.multiplier
    own = set(cells)
    fixed = {
        neighbour
        for index, cell in enumerate(cells)
        if cell in pinned
        for neighbour in (index - 1, index, index + 1)
    }
    for cell in own:
        usage[cell].subtract(zones)
    cost_to = [0.0]
    for first, second in zip(cells, cells[1:], strict=False):
        row_step, column_step = _step(first, second, ground)
        length = ground.cell_m * math.hypot(row_step, column_step)
        cost_to.append(cost_to[-1] + length * (multiplier[first] + multiplier[second]) * 0.5)

    def holds_more_than_allowed(cell: int) -> bool:
        if at_manifold[cell] or cell in own:
            return False
        others = {zone for zone, pipes in usage[cell].items() if pipes > 0}
        return len(others | zones) > parameters.pipes_per_trench

    kept = [cells[0]]
    anchor = 0
    previous: tuple[int, int] | None = None
    while anchor < len(cells) - 1:
        reach = anchor + 1
        dearest = max(multiplier[cells[anchor]], multiplier[cells[reach]])
        for candidate in range(anchor + 2, len(cells)):
            if candidate - 1 in fixed:
                break
            dearest = max(dearest, multiplier[cells[candidate]])
            direction = _step(cells[anchor], cells[candidate], ground)
            if previous is not None and previous[0] * direction[0] + previous[1] * direction[1] < 0:
                break
            crossed = _line_cells(cells[anchor], cells[candidate], ground)
            if any(
                ground.blocked[cell] or multiplier[cell] > dearest or holds_more_than_allowed(cell)
                for cell, _ in crossed
            ):
                break
            line_cost = sum(share * multiplier[cell] for cell, share in crossed) * ground.cell_m
            if line_cost > cost_to[candidate] - cost_to[anchor] + _COST_SLACK_M:
                break
            reach = candidate
        previous = _step(cells[anchor], cells[reach], ground)
        kept.append(cells[reach])
        anchor = reach
    laid = {cell for first, second in zip(kept, kept[1:], strict=False) for cell, _ in _line_cells(first, second, ground)}
    for cell in laid:
        usage[cell].update(zones)
    return kept


def _line_cells(first: int, second: int, ground: _Ground) -> list[tuple[int, float]]:
    """Return the cells the straight line between two cell centres runs through for any length, each
    with the length of the line in it in cells.

    A line through the corner where four cells meet runs through two of them and only touches the
    other two, which a trench there does not dig. Done on integers, so that corners are exact.
    """
    row, column = divmod(first, ground.width)
    end_row, end_column = divmod(second, ground.width)
    rows, columns = end_row - row, end_column - column
    length = math.hypot(rows, columns)
    row_step = 1 if rows > 0 else -1
    column_step = 1 if columns > 0 else -1
    rows, columns = abs(rows), abs(columns)
    crossed: list[tuple[int, float]] = []
    row_done = column_done = 0
    at = 0.0
    while row_done < rows or column_done < columns:
        next_row = math.inf if row_done == rows else (2 * row_done + 1) / (2 * rows)
        next_column = math.inf if column_done == columns else (2 * column_done + 1) / (2 * columns)
        if rows and columns and row_done < rows and column_done < columns:
            row_key, column_key = (2 * row_done + 1) * columns, (2 * column_done + 1) * rows
            move_row, move_column = row_key <= column_key, column_key <= row_key
        else:
            move_row, move_column = next_row < next_column, next_column < next_row
        until = min(next_row, next_column)
        crossed.append((row * ground.width + column, (until - at) * length))
        at = until
        if move_row:
            row += row_step
            row_done += 1
        if move_column:
            column += column_step
            column_done += 1
    crossed.append((row * ground.width + column, (1.0 - at) * length))
    return crossed


def fittings_of(segments: Sequence[TrenchSegment], source: Point, connectors: int) -> Fittings:
    """Count the fittings a pipe made of these segments needs: a tee at each fork, an elbow at each sharp turn.

    A gentle turn is the pipe bent. A spur to a head pays no turn cost, and the head's connector ends
    it, so a bend between a spur and the trench is not counted as an elbow.
    """
    around = _joined(segments)
    manifold = (round(source.x, 6), round(source.y, 6))
    tees = elbows = 0
    for node, neighbours in around.items():
        if node == manifold:
            continue
        if len(neighbours) >= 3:
            tees += len(neighbours) - 2
        elif len(neighbours) == 2 and not any(lead for _, lead in neighbours):
            if _turn_deg(node, neighbours[0][0], neighbours[1][0]) > _BENT_MAX_DEG:
                elbows += 1
    return Fittings(tees, elbows, connectors)


def _joined(
    segments: Sequence[TrenchSegment],
) -> dict[tuple[float, float], list[tuple[tuple[float, float], bool]]]:
    """Return, for every end of a segment, the far ends of the segments meeting there, with whether
    each is a spur."""
    neighbours: dict[tuple[float, float], list[tuple[tuple[float, float], bool]]] = defaultdict(list)
    for segment in segments:
        first = (round(segment.start.x, 6), round(segment.start.y, 6))
        second = (round(segment.end.x, 6), round(segment.end.y, 6))
        neighbours[first].append((second, segment.is_lead))
        neighbours[second].append((first, segment.is_lead))
    return neighbours


def _turn_deg(node: tuple[float, float], first: tuple[float, float], second: tuple[float, float]) -> float:
    """Return how far a pipe through ``node`` from ``first`` to ``second`` turns, in degrees."""
    arrive = math.atan2(node[1] - first[1], node[0] - first[0])
    leave = math.atan2(second[1] - node[1], second[0] - node[0])
    turn = abs(leave - arrive) % math.tau
    return math.degrees(min(turn, math.tau - turn))


def _doubling_nodes(segments: Sequence[TrenchSegment]) -> list[tuple[float, float]]:
    """Return where a pipe turns by more than 90 degrees as it runs on through a trench."""
    return [
        node
        for node, neighbours in _joined(segments).items()
        if len(neighbours) == 2
        and not any(lead for _, lead in neighbours)
        and _turn_deg(node, neighbours[0][0], neighbours[1][0]) > _MAX_TURN_DEG
    ]


def _over_capacity(
    segments: Sequence[TrenchSegment], source: Point, parameters: RoutingParameters
) -> tuple[OverCapacity, ...]:
    """Warn of every stretch of trench carrying more pipes than allowed, beyond the manifold's radius."""
    manifold = ShapelyPoint(source.x, source.y).buffer(parameters.manifold_radius_m)
    return tuple(
        OverCapacity(segment, len(segment.zones))
        for segment in segments
        if len(segment.zones) > parameters.pipes_per_trench
        and _length_outside(segment, manifold) > _LENGTH_EPS_M
    )


def _length_outside(segment: TrenchSegment, region: BaseGeometry) -> float:
    line = LineString([(segment.start.x, segment.start.y), (segment.end.x, segment.end.y)])
    return float(line.difference(region).length)
