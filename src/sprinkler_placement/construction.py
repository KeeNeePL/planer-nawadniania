"""The greedy placement construction: heads along every lawn outline, then the middle.

Placement here follows installers' practice.
Each *area* of lawn takes one nozzle family at one pressure, an *operating point*.
Areas are planned one after another, largest first. Heads stand first at
every corner of the area's lawn outline and along every edge run, spaced evenly or, next to a
convex corner, from the corner so that a half circle at full throw fits, each aimed
inward: a corner head with the widest arc that fits, an edge head opened to the whole free angle
of its site, a half circle on a straight edge, or none at all; along a curve, the widest arc that
fits. Either is turned down below its catalog throw where its nozzle has
a radius reduction and the stream would otherwise cross the outline; a seam between
areas is lawn, so it has no corners, no edge run and no heads of its own, and an edge run goes
between the corners of the lawn, not of the area, shared by the areas that meet it. The lawn still
short of its streams, counting those of the heads of areas planned before, is then filled from the middle, one head at a time,
growing inward from the heads already placed, neighbours' included. Each head of the fill
is then set to the widest sprinkler type of its operating point, at its throw, that is legal
and still reaches every cell it reached. A clean-up pass (``cleanup``) then removes the heads
no rule needs, inside every attempt at an operating point and once more over the whole
layout; a head at a corner always stays. Legality
and coverage are judged only for the mounting sites the construction considers.
"""

from __future__ import annotations

import heapq
import math
from collections.abc import Sequence
from dataclasses import dataclass, field, replace
from typing import NamedTuple

import numpy as np
import shapely
from numpy.typing import NDArray
from scipy.spatial import cKDTree
from shapely.geometry import Polygon
from shapely.strtree import STRtree

from sprinkler_placement.area_outline import (
    Outline,
    Position,
    Run,
    Slot,
    corner_key,
    lawn_rings,
    seams_of,
    shared_seam,
)
from sprinkler_placement.candidates import OrientationSet, throw_row_sites
from sprinkler_placement.cleanup import StandingHead, redundant_heads
from sprinkler_placement.domain import (
    CORNER_ARC_ALLOWANCE_RAD,
    Configuration,
    CoveragePolicy,
    OperatingPoint,
    Placement,
    Point,
    SprinklerType,
    StopSignal,
)
from sprinkler_placement.geometry import SectorGeometry
from sprinkler_placement.lawn_pieces import LawnPieces
from sprinkler_placement.legality import StreamLegality
from sprinkler_placement.nozzle import Nozzle, nozzles_of, setting_order

_TOLERANCE = 1e-9
# Two heads this close stand on one spot: a head stands where a run's mounting site is.
_SAME_SPOT_M = 1e-6
# The spacing between edge heads when the policy has no head-to-head rule to name it.
_DEFAULT_HEAD_TO_HEAD = 1.0
# An operating point qualifies for an area if it leaves at most the fewest dry cells any leaves
# plus this fraction of the area's lawn cells. Our own assumption, chosen by benchmark: of 1, 2, 3
# and 5%, the smallest that costs no extra heads.
DRY_TOLERANCE = 0.03

# An area under this many m2 is small: it takes an operating point one of the areas it touches
# has taken, unless none of those waters it within the dry tolerance. Our own
# assumption, with no source of its own, chosen by benchmark.
SMALL_AREA_M2 = 50.0
# Decimals that make two points, or two angles, one key of a legality verdict.
_KEY_DECIMALS = 9
_KEY_ANGLE_DECIMALS = 12
# Decimals that make two catalog throws one throw when types are grouped by it.
_THROW_DECIMALS = 6
# Decimals of an area's size (m2) below which two areas are equally large.
_AREA_DECIMALS = 6
# What a legality verdict depends on, see ``PlacementConstruction._verdict_key``.
type _VerdictKey = tuple[float, float, str, float, float, float]
# A head turned down is set to a whole number of these metres: a millimetre keeps a turned-down
# head within the tolerance of head-to-head reach of the gap it was set to.
_TURN_DOWN_STEP_M = 0.001
# A half circle at full throw stands this much farther from a corner than it needs to. Our own
# assumption: it keeps the half circle clear of the next edge when positions are rounded
# to the millimetre, and at a tenth of the setting-out slack it costs no head-to-head.
_CLEARANCE_MARGIN_M = 0.002
# A site moved towards a neighbour stands this share of the setting-out slack inside
# head-to-head of it, so that it partners it whatever rounding the positions take. Our own
# assumption: half the slack, with no source.
_MOVED_SITE_SLACK_SHARE = 0.5
# Decimals of the lawn (m2) a run's heads water at which two spacings water equally much.
_WATERED_DECIMALS = 6


@dataclass(frozen=True, slots=True)
class ChosenOperatingPoint:
    """The operating point one input area took: its index in the areas given to ``build``."""

    area: int
    operating_point: OperatingPoint


@dataclass(frozen=True, slots=True)
class Constructed:
    """What the construction placed, in the frame of its inputs.

    ``areas`` says, for each area that held lawn, which of the input areas it was and the
    operating point it took.
    """

    placements: tuple[Placement, ...]
    areas: tuple[ChosenOperatingPoint, ...] = ()


class PlacementConstruction:
    """Place heads on a list of areas, one operating point per area.

    ``lawn_x``/``lawn_y`` are the lawn cell centres with the streams each needs
    in ``overlap_targets``. Both are shared by every area and assigned to the area they fall in.
    Each attempt at an operating point of the middle fill builds its own sites
    on rows offset inward from the area's outline by the spacing of each of its throws
    (``throw_row_sites``). Seams are offset like any other edge of the area, so they seed rows.
    The rows are aligned with the attempt's edge heads: along a row offset from the outline,
    sites stand opposite them. ``DRY_TOLERANCE`` is the share of an area's lawn cells an
    operating point may leave dry beyond the fewest any leaves and still qualify for the area.
    ``SMALL_AREA_M2`` is the size under which an area is small and keeps to
    the operating points of its neighbours where one of them waters it within the dry
    tolerance.

    A corner narrower than a nozzle's narrowest arc by no more than ``CORNER_ARC_ALLOWANCE_RAD``
    takes that nozzle at its narrowest arc, on the vertex, aimed along the bisector. Its
    stream crosses the outline by the allowance the legality judge gives such a corner.
    """

    def __init__(
        self,
        legality: StreamLegality,
        policy: CoveragePolicy,
        orientations: OrientationSet,
        lawn_x: NDArray[np.float64],
        lawn_y: NDArray[np.float64],
        overlap_targets: NDArray[np.int64],
    ) -> None:
        self._legality = legality
        self._policy = policy
        self._orientations = orientations
        self._lawn_x = lawn_x
        self._lawn_y = lawn_y
        self._targets = overlap_targets
        self._judged: dict[_VerdictKey, bool] = {}
        self._turned_down: dict[tuple[_VerdictKey, float], SprinklerType | None] = {}
        self._earlier_heads: tuple[_Head, ...] = ()
        self._earlier_columns = _HeadColumns.of(())
        # The sharper corners of the lawn that areas planned later settle: a corner head leaves
        # them the room they need (``_corner_heads``).
        self._reserved: tuple[Position, ...] = ()
        self._cell_tree = cKDTree(np.column_stack((lawn_x, lawn_y)))
        self._reach: dict[_Head, NDArray[np.int64]] = {}
        self._region: dict[Point, int] = {}
        self._pieces = LawnPieces(())
        self._planned = np.zeros(lawn_x.size, dtype=bool)
        self._stop: StopSignal | None = None

    def build(
        self,
        areas: Sequence[Polygon],
        pieces: Sequence[Polygon],
        sprinkler_types: Sequence[SprinklerType],
        stop: StopSignal | None = None,
    ) -> Constructed:
        """Place the heads of every area.

        ``areas`` tile the lawn ``pieces``: where two areas meet, along a seam, there is no
        outline. Areas are planned largest first, ties broken by where they lie, and each
        one sees the heads of those before it.

        ``stop`` cuts the search for a better operating point short: once it is set, an area
        keeps the best operating point it has tried by then, and always tries at least one;
        it also ends the clean-up pass, which keeps the heads removed by then.
        """
        self._stop = stop
        self._pieces = LawnPieces(tuple(pieces))
        self._region = {}
        self._planned = np.zeros(self._lawn_x.size, dtype=bool)
        operating_points = _operating_points(sprinkler_types)
        cell_owner = _owners(areas, self._lawn_x, self._lawn_y)
        winning: list[_Head] = []
        chosen: list[ChosenOperatingPoint] = []
        taken: dict[int, _OperatingPoint] = {}
        # Minimum separation holds across areas too, seams included.
        self._earlier_heads = ()
        self._earlier_columns = _HeadColumns.of(())
        seams = seams_of(areas)
        true_outline = lawn_rings(pieces)
        settled: set[tuple[float, float]] = set()
        for index in _planning_order(areas):
            polygon = areas[index]
            cells = np.flatnonzero(cell_owner == index)
            if cells.size == 0:
                continue
            self._planned[cells] = True
            area = _Area(
                polygon,
                cells,
                self._lawn_x[cells],
                self._lawn_y[cells],
                self._targets[cells],
                self._earlier_heads,
                self._earlier_columns,
            )
            outline = Outline(
                polygon, seams[index], true_outline, [head.point for head in area.earlier_heads]
            )
            self._reserved = tuple(
                corner for corner in outline.other_corners() if corner_key(corner) not in settled
            )
            settled.update(corner_key(corner.position) for corner in outline.corners)
            neighbours_took = (
                _neighbours_took(areas, index, taken)
                if polygon.area < SMALL_AREA_M2
                else ()
            )
            winner = self._best_attempt(area, outline, operating_points, stop, neighbours_took)
            taken[index] = winner.operating_point
            chosen.append(ChosenOperatingPoint(index, winner.operating_point.family_and_pressure))
            self._earlier_heads += winner.heads
            self._earlier_columns = _HeadColumns.of(self._earlier_heads)
            winning.extend(winner.heads)
        # Every area is planned, so the whole lawn is judged now, neighbours' water included.
        self._planned[:] = True
        placements: list[Placement] = []
        for head in self._clean_up((), winning):
            placements.append(
                Placement(Configuration(head.sprinkler, head.orientation_rad), head.point)
            )
        return Constructed(
            tuple(placements),
            tuple(sorted(chosen, key=lambda choice: choice.area)),
        )

    def _best_attempt(
        self,
        area: _Area,
        outline: Outline,
        operating_points: Sequence[_OperatingPoint],
        stop: StopSignal | None,
        neighbours_took: Sequence[_OperatingPoint],
    ) -> _Attempt:
        """Try each operating point on the area; keep the one with the fewest heads that waters it
        within the dry tolerance, a share of the area's lawn cells, as well as the best does.

        Cells are judged with the streams the heads of earlier areas already give them. A small
        area is given ``neighbours_took``, the operating points the areas it touches took: of the
        operating points that qualify, it keeps one of those if any qualifies, since a point of
        its own would need a zone of its own.
        """
        streams_from_earlier = self._streams_from_earlier(area)
        attempts: list[_Attempt] = []
        for operating_point in operating_points:
            attempts.append(self._attempt(area, outline, operating_point, streams_from_earlier))
            if stop is not None and stop.is_set():
                break
        allowed = min(attempt.dry for attempt in attempts) + DRY_TOLERANCE * area.cells.size
        qualifying = [attempt for attempt in attempts if attempt.dry <= allowed]
        shared = [a for a in qualifying if a.operating_point in neighbours_took]
        return min(shared or qualifying, key=lambda attempt: (len(attempt.heads), attempt.cost))

    @staticmethod
    def _streams_from_earlier(area: _Area) -> NDArray[np.int64]:
        """Return, for each cell of the area, the streams the heads of earlier areas give it."""
        streams = np.zeros(area.cells.size, dtype=np.int64)
        for head in area.earlier_heads:
            streams[_reached(area, head)] += 1
        return streams

    def _attempt(
        self,
        area: _Area,
        outline: Outline,
        operating_point: _OperatingPoint,
        streams_from_earlier: NDArray[np.int64],
    ) -> _Attempt:
        heads = self._edge_plan(outline, operating_point)
        streams = streams_from_earlier.copy()
        for head in heads:
            streams[_reached(area, head)] += 1
        sites = throw_row_sites(
            area.polygon,
            operating_point.throws,
            _spacing_factor(self._policy),
            [head.point for head in heads],
        )
        fill = _Fill(
            area,
            operating_point,
            heads,
            streams,
            self._policy,
            self._orientations,
            self._legality,
            sites,
        )
        filled = fill.run()
        # The pass never leaves a cell drier, so the cells left dry are the fill's.
        dry = int((fill.streams == 0).sum())
        filled = self._clean_up(area.earlier_heads, filled)
        cost = sum(head.sprinkler.cost for head in filled)
        return _Attempt(tuple(filled), dry, cost, operating_point)

    # -- the clean-up pass ----------------------------------------------------------

    def _clean_up(self, fixed: Sequence[_Head], heads: Sequence[_Head]) -> list[_Head]:
        """Return ``heads`` without those no rule needs, judged among ``fixed`` and each other.

        The lawn judged is that of the areas planned so far. A corner head always stays.
        """
        if not heads:
            return list(heads)
        standing = [self._standing(head, removable=False) for head in fixed]
        standing += [self._standing(head, removable=not head.corner) for head in heads]
        gone = {
            index - len(fixed)
            for index in redundant_heads(standing, self._targets, self._policy, self._stop)
        }
        return [head for index, head in enumerate(heads) if index not in gone]

    def _standing(self, head: _Head, removable: bool) -> StandingHead:
        reached = self._reach_of(head)
        if head.point not in self._region:
            self._region[head.point] = self._pieces.region_at(head.point)
        return StandingHead(
            head.point,
            head.sprinkler.radius_m,
            self._region[head.point],
            reached[self._planned[reached]],
            removable,
        )

    def _reach_of(self, head: _Head) -> NDArray[np.int64]:
        """Return the cells of the whole lawn the head's stream reaches."""
        if head not in self._reach:
            self._reach[head] = _reach(self._cell_tree, self._lawn_x, self._lawn_y, head)
        return self._reach[head]

    # -- the edge phase -------------------------------------------------------------

    def _edge_plan(self, outline: Outline, operating_point: _OperatingPoint) -> list[_Head]:
        """Return the heads on the corners and edge runs of the outline."""
        plans = [self._best_plan(run, operating_point) for run in outline.runs]
        slots_at_corner: dict[int, list[Slot]] = {}
        for plan in plans:
            for slot in plan.slots:
                if slot.corner is not None:
                    slots_at_corner.setdefault(slot.corner, []).append(slot)

        placed: list[_Head] = []
        # The sharper corner chooses first, so of two corners too close for both it keeps its
        # head: the other has no throw left that keeps minimum separation. A sharper corner of
        # an area planned later is given room as well (``_takes_room_of_sharper_corner``).
        sharpest_first = sorted(
            range(len(outline.corners)), key=lambda c: (outline.corners[c].free_rad, c)
        )
        for corner in sharpest_first:
            if corner not in slots_at_corner:
                continue
            head = self._corner_head(
                outline.corners[corner].position, slots_at_corner[corner], operating_point, placed
            )
            if head is not None:
                placed.append(head)
        for plan in plans:
            for slot, head in zip(plan.slots, plan.heads, strict=True):
                if slot.corner is None and head is not None and not self._crowds(head, placed):
                    placed.append(head)
        return placed

    def _corner_head(
        self,
        position: Position,
        slots: Sequence[Slot],
        operating_point: _OperatingPoint,
        placed: Sequence[_Head],
    ) -> _Head | None:
        """Return the head for a corner: the throws the runs through it accept first, then one
        that opens to the whole corner, then the longest.

        A throw both runs accept is best, then one that one run accepts; of those, a nozzle whose
        setting opens to the corner's whole free angle beats a longer throw that cannot: at
        a reflex corner the longer one would leave part of the corner to other heads. A corner is
        not left empty for want of either, since spacing is given up before lawn; only minimum
        separation, which is never broken, and legality can keep it bare.

        When no head that a run accepts is legal here, the corner falls back to the longest legal
        head of any throw, a turned-down one too: the turn-down floor, the reach to the
        neighbour, only rules out a head when another that does reach exists.
        """
        accepting = {
            throw: sum(self._accepts(throw, slot.gap) for slot in slots)
            for throw in operating_point.throws
        }
        nearest_gap = min(slot.gap for slot in slots)
        for count in sorted(set(accepting.values()) - {0}, reverse=True):
            best = self._corner_head_reaching(
                position,
                [t for t in accepting if accepting[t] == count],
                operating_point,
                nearest_gap,
                placed,
            )
            if best is not None:
                return best
        return self._longest_corner_head(position, list(accepting), operating_point, placed)

    def _corner_head_reaching(
        self,
        position: Position,
        throws: Sequence[float],
        operating_point: _OperatingPoint,
        gap: float,
        placed: Sequence[_Head],
    ) -> _Head | None:
        """Return the corner head among ``throws`` that opens to the whole corner before one that
        cannot, and of those the one of the longest catalog throw, or ``None``.

        A head is turned down no further than reaches ``gap``.
        """
        heads = self._corner_heads(position, throws, operating_point, gap, placed)
        return _preferred_corner_head(position, heads)

    def _longest_corner_head(
        self,
        position: Position,
        throws: Sequence[float],
        operating_point: _OperatingPoint,
        placed: Sequence[_Head],
    ) -> _Head | None:
        """Return the corner head among ``throws`` that opens to the whole corner before one that
        cannot, and of those the one with the longest throw it ends up with, or ``None``.

        A head is turned down as far as its radius reduction allows.
        """
        heads = self._corner_heads(position, throws, operating_point, None, placed)
        return _preferred_corner_head(
            position, [(head.sprinkler.radius_m, head) for _, head in heads]
        )

    def _corner_heads(
        self,
        position: Position,
        throws: Sequence[float],
        operating_point: _OperatingPoint,
        gap: float | None,
        placed: Sequence[_Head],
    ) -> list[tuple[float, _Head]]:
        """Return, longest catalog throw first, the legal corner head of each of ``throws`` that
        keeps minimum separation, with its catalog throw."""
        found = []
        for throw in sorted(throws, reverse=True):
            head = self._head_at(position, throw, operating_point, gap, corner=True)
            if (
                head is not None
                and not self._crowds(head, placed)
                and not self._takes_room_of_sharper_corner(position, head, operating_point)
            ):
                found.append((throw, head))
        return found

    def _takes_room_of_sharper_corner(
        self, position: Position, head: _Head, operating_point: _OperatingPoint
    ) -> bool:
        """Whether the head stands so near a sharper corner of the lawn, one an area planned later
        settles, that even the shortest throw of the operating point could not stand there.

        Of two corners too close for both, the sharper keeps its head whichever area is planned
        first, and a later area cannot take a head back from an earlier one.
        """
        separation = self._policy.min_separation_factor
        shortest = operating_point.throws[-1]
        return any(
            corner.free_rad < position.free_rad - _TOLERANCE
            and math.hypot(corner.point.x - head.point.x, corner.point.y - head.point.y)
            < separation * min(head.sprinkler.radius_m, shortest)
            for corner in self._reserved
        )

    def _best_plan(self, run: Run, operating_point: _OperatingPoint) -> _RunPlan:
        """Try the run at every throw of the operating point, spaced evenly and, where a corner
        asks for it, spaced from the corner; keep the best."""
        best: _RunPlan | None = None
        for throw in operating_point.throws:
            for slots in self._spacings(run, throw):
                plan = self._plan_run(slots, operating_point)
                moved = self._with_the_awkward_site_moved(run, plan, operating_point)
                for candidate in (plan, *moved):
                    if best is None or candidate.score < best.score:
                        best = candidate
        assert best is not None
        return best

    def _with_the_awkward_site_moved(
        self, run: Run, plan: _RunPlan, operating_point: _OperatingPoint
    ) -> list[_RunPlan]:
        """Return the plans that fill the one empty site of ``plan`` by moving it, the rest of the
        run as it was.

        A site no throw its gap accepts is legal at (a building a few metres in front of it) leaves
        the plan with an empty site, and an empty site is the first thing a run is judged by, so
        the whole run would fall back to a smaller throw. The site is moved towards a neighbour
        instead, to where a head of a throw ``t`` partners it, and the plan judged again with
        the sites as they now stand: the neighbours keep the throw the run was spaced for, and the
        moved site takes the largest throw that is legal where it now stands.

        Only a run the area plans wholly is repaired, and only into a plan with a head at every
        site. Another run plan may put sites where another area plans or leave a corner to
        the other runs through it, and so show fewer heads without placing fewer: a plan is
        compared with the plans of the other throws only if it settles the same sites.
        """
        if (
            len(plan.empty) != 1
            or any(plan.standing)
            or not all(slot.planned for slot in plan.slots)
        ):
            return []
        (awkward,) = plan.empty
        at = [slot.at for slot in plan.slots]
        factor = _spacing_factor(self._policy)
        moved_plans: list[_RunPlan] = []
        for neighbour in (awkward - 1, awkward + 1):
            if not 0 <= neighbour < len(at):
                continue
            for throw in operating_point.throws:
                # Where a head of this throw is head-to-head with the neighbour, give or take half
                # the slack, so that it partners it whatever the neighbour's throw.
                reach = (
                    factor * throw + _MOVED_SITE_SLACK_SHARE * self._policy.head_to_head_slack_m
                )
                if reach >= abs(at[awkward] - at[neighbour]) - _TOLERANCE:
                    continue
                if not self._accepts(throw, reach):
                    continue
                moved = list(at)
                moved[awkward] = at[neighbour] + math.copysign(reach, at[awkward] - at[neighbour])
                candidate = self._plan_run(run.slots_at(moved), operating_point)
                if all(head is not None for head in candidate.heads):
                    moved_plans.append(candidate)
        return moved_plans

    def _spacings(self, run: Run, throw: float) -> list[list[Slot]]:
        """Return the ways to space ``run`` for ``throw``: evenly, and spaced from its corners.

        Evenly puts ``ceil(L / (factor * throw))`` equal gaps along the run, so the mounting site
        next to a corner stands closer than a throw to it. A half circle at full throw there
        would cross the next edge. The second spacing keeps the sites next to a corner far
        enough from it for that, and spreads the rest evenly (``_spaced_from_corners``).
        """
        factor = _spacing_factor(self._policy)
        gaps = max(1, math.ceil(run.length / (factor * throw) - _TOLERANCE))
        spacings = [run.slots(gaps)]
        distances = self._spaced_from_corners(run, throw)
        if distances is not None and not (
            len(distances) == gaps + 1
            and np.allclose(
                distances, [run.length * i / gaps for i in range(gaps + 1)], rtol=0.0, atol=_TOLERANCE
            )
        ):
            spacings.append(run.slots_at(distances))
        return spacings

    def _spaced_from_corners(self, run: Run, throw: float) -> list[float] | None:
        """Return the distances along an open run of the mounting sites, ends included, that keep
        the first site from a convex corner far enough for a half circle at full throw.

        A site next to a convex corner of free angle theta stands at least ``R / sin(theta)``
        from it for theta up to 90°, and ``R`` beyond, plus 2 mm: nearer, a half circle at
        full throw crosses the next edge. A seam end, a reflex corner and a straight vertex set
        no minimum. With ``S`` the head-to-head reach, every gap between two sites stays within
        ``S``, and so does the gap at an end, with one exception. Next to a corner sharper than a
        right angle whose minimum is beyond ``S`` (below about 85° at a head-to-head factor of
        1), the site stands at the minimum, so that the edge has a half circle next to the corner
        at all, and the corner head need not reach it.

        With ``L`` the run less what such ends stand beyond ``S``, the run takes
        ``k = max(1, ceil(L / S) - 1)`` interior sites. The outer two stand at the larger of the
        minimum and the even share from their ends, and the rest are spread evenly between them.
        The share is what the gaps at such ends leave of the run, over the other gaps:
        ``L / (k + 1)`` where there is no such end.

        Returns ``None`` where there is no such spacing: a closed run, a minimum beyond ``S`` at
        an end that is no such corner, minimums that together exceed the run, or interior sites
        closer than minimum separation.
        """
        if run.closed:
            return None
        length = run.length
        reach = _spacing_factor(self._policy) * throw + self._policy.head_to_head_slack_m
        angles = run.corner_angles()
        minimum = [_corner_clearance(angle, throw) for angle in angles]
        # How far the site next to each end may stand from it: beyond the reach only next to a
        # corner sharper than a right angle.
        outer = [
            max(reach, clearance) if angle is not None and angle < math.pi / 2 else reach
            for angle, clearance in zip(angles, minimum)
        ]
        if any(clearance > most for clearance, most in zip(minimum, outer)) or sum(minimum) > length:
            return None
        # The ends whose site stands at the minimum, beyond the reach.
        pinned = [clearance for clearance in minimum if clearance > reach]
        beyond = sum(pinned) - reach * len(pinned)
        interior = max(1, math.ceil((length - beyond) / reach - _TOLERANCE) - 1)
        if interior == 1:
            low, high = max(minimum[0], length - outer[1]), min(length - minimum[1], outer[0])
            if low > high + _TOLERANCE:
                return None
            sites = [min(max(length / 2, low), high)]
        else:
            share = (length - sum(pinned)) / (interior + 1 - len(pinned))
            first = max(minimum[0], share)
            last = length - max(minimum[1], share)
            step = (last - first) / (interior - 1)
            if step < self._policy.min_separation_factor * throw:
                return None
            sites = [first + step * index for index in range(interior)]
        distances = [0.0, *sites, length]
        gaps = np.diff(distances)
        if (
            gaps[0] > outer[0] + _TOLERANCE
            or gaps[-1] > outer[1] + _TOLERANCE
            or max(gaps[1:-1], default=0.0) > reach + _TOLERANCE
        ):
            return None
        return distances

    def _plan_run(self, slots: list[Slot], operating_point: _OperatingPoint) -> _RunPlan:
        """Judge a head at each mounting site of a run spaced as ``slots`` say.

        A site takes the largest throw of the operating point that its gap accepts and whose
        stream is legal there, or stays empty. Off the corners only a head that opens to the whole
        free angle of the site counts, a half circle on a straight edge, unless the
        outline bends within its throw: along a curve the widest arc that fits follows it.
        """
        heads: list[_Head | None] = []
        standing: list[bool] = []
        for slot in slots:
            # A head of an earlier area already standing here is this run's head at the slot.
            standing.append(self._head_stands_at(slot.position.point))
            accepted = [t for t in operating_point.throws if self._accepts(t, slot.gap)]
            heads.append(
                None
                # A site only there to space its neighbours from is another area's to settle.
                if standing[-1] or not slot.planned
                else next(
                    (
                        head
                        for t in accepted
                        if (
                            head := self._head_at(
                                slot.position,
                                t,
                                operating_point,
                                slot.gap,
                                corner=slot.corner is not None,
                                whole_angle=slot.corner is None
                                and t <= slot.straight_m + _TOLERANCE,
                            )
                        )
                    ),
                    None,
                )
            )
        placed = [head for head in heads if head is not None]
        # A corner is settled between the runs through it, so only the other mounting sites
        # can count as empty for the run.
        empty_at = tuple(
            index
            for index, (slot, head, there) in enumerate(zip(slots, heads, standing))
            if head is None and not there and slot.corner is None and slot.planned
        )
        # What the heads off the corners water, as arc times throw squared: more is better.
        watered = sum(
            head.sprinkler.arc_rad * head.sprinkler.radius_m**2
            for slot, head in zip(slots, heads)
            if head is not None and slot.corner is None
        )
        cost = sum(head.sprinkler.cost for head in placed)
        score = (len(empty_at), len(placed), -round(watered, _WATERED_DECIMALS), cost)
        return _RunPlan(slots, heads, score, empty_at, tuple(standing))

    def _accepts(self, throw: float, gap: float) -> bool:
        """Whether a head of this throw keeps the spacing sandwich across a gap.

        Head-to-head spacing needs ``gap <= factor * throw`` (give or take the setting-out
        slack) and minimum separation ``gap >= 0.5 * throw``, which turned around bound the throw
        for a given gap.
        """
        factor = _spacing_factor(self._policy)
        if throw < gap / factor * (1 - _TOLERANCE) - self._policy.head_to_head_slack_m:
            return False
        separation = self._policy.min_separation_factor
        return separation <= 0 or throw <= gap / separation * (1 + _TOLERANCE)

    def _head_at(
        self,
        position: Position,
        throw: float,
        operating_point: _OperatingPoint,
        gap: float | None,
        corner: bool = False,
        whole_angle: bool = False,
    ) -> _Head | None:
        """Return the widest arc at ``throw`` that fits the lawn at ``position``, aimed inward.

        Each nozzle is set to the widest arc it can be set to that fits and keeps its stream
        legal: a published arc, or for an adjustable nozzle any arc between its published ones
        (``Nozzle``). It throws what that arc gives, so it offers ``throw`` only if that is the
        throw of this setting: a throw is offered only at the arcs that reach it, and MP2000 at
        3.0 bar, which throws 6.4 m at 90° and 6.1 m from 180°, is not opened to 180° at 6.4 m.
        Of the nozzles that do, the widest arc wins.

        A nozzle with a radius reduction whose stream would cross the outline at its catalog throw
        is turned down instead (``_widest_legal_head``), but not below the reach that ``gap`` to a
        neighbour in the run needs. Such a head still belongs to the catalog throw it was turned
        down from, here and in the run's spacing.

        At a ``corner`` a nozzle whose narrowest arc is wider than the corner by no more than the
        allowance is offered at that arc (``settings_for``). With ``whole_angle`` a nozzle
        is offered only opened to the whole free angle, a half circle on a straight edge:
        where no such head is legal at ``throw`` there is none, not a narrower arc
        aimed inward.
        """
        allowance = CORNER_ARC_ALLOWANCE_RAD if corner else 0.0
        offered = operating_point.settings_for(position.free_rad, allowance)
        if whole_angle:
            offered = tuple(
                whole
                for settings in offered
                if (whole := _opened_to_whole_angle(settings, position.free_rad))
            )
        found = (
            self._widest_legal_head(position, settings, gap)
            for settings in offered
            if any(_throw_key(setting) == throw for setting in settings)
        )
        heads = [head for setting, head in filter(None, found) if _throw_key(setting) == throw]
        return min(heads, key=lambda head: setting_order(head.sprinkler), default=None)

    def _widest_legal_head(
        self, position: Position, settings: Sequence[SprinklerType], gap: float | None = None
    ) -> tuple[SprinklerType, _Head] | None:
        """Return the first of the settings, widest arc first, that has a legal stream at
        ``position`` aimed inward, with the head it makes.

        A setting is taken at its catalog throw if that is legal; failing that, one whose family
        has a radius reduction is turned down to the longest throw that is (``_turn_down``).
        """
        for setting in settings:
            orientation = 0.0 if setting.is_full_circle else position.aim_rad
            if self._is_legal(position.point, setting, orientation):
                return setting, _Head(position.point, setting, orientation)
            turned_down = self._turn_down(position.point, setting, orientation, gap)
            if turned_down is not None:
                return setting, _Head(position.point, turned_down, orientation)
        return None

    def _turn_down(
        self, point: Point, sprinkler: SprinklerType, orientation: float, gap: float | None
    ) -> SprinklerType | None:
        """Return the sprinkler turned down to the longest legal throw its radius reduction allows,
        or ``None`` if it has none or even the shortest throw is illegal.

        The throw is a whole number of ``_TURN_DOWN_STEP_M``, rounded down so it never passes the
        legal limit, and no shorter than ``(1 - radius_reduction_max)`` of the catalog throw nor
        than the reach ``gap`` to a neighbour needs. A shorter stream is a part of a longer one,
        so legality only falls as the throw grows and the longest legal throw is found by halving
        the range. Only the throw changes: the type, cost, flow and rates stay the catalog row's.
        """
        reduction = sprinkler.radius_reduction_max
        if not reduction:
            return None
        needed = (
            0.0
            if gap is None
            else min(gap / _spacing_factor(self._policy), sprinkler.radius_m) - _TURN_DOWN_STEP_M
        )
        key = (self._verdict_key(point, sprinkler, orientation), round(needed, _KEY_DECIMALS))
        if key not in self._turned_down:
            self._turned_down[key] = self._longest_legal_throw(
                point, sprinkler, orientation, max((1 - reduction) * sprinkler.radius_m, needed)
            )
        return self._turned_down[key]

    def _longest_legal_throw(
        self, point: Point, sprinkler: SprinklerType, orientation: float, shortest_m: float
    ) -> SprinklerType | None:
        """Return the sprinkler set to the longest legal throw of at least ``shortest_m``, or ``None``.

        Its catalog throw is known to be illegal.
        """
        steps_per_m = 1 / _TURN_DOWN_STEP_M
        shortest = math.ceil(shortest_m * steps_per_m - _TOLERANCE)
        # The catalog throw is illegal already, so the longest to try is the step below it.
        longest = math.ceil(sprinkler.radius_m * steps_per_m - _TOLERANCE) - 1

        def set_to(step: int) -> SprinklerType:
            return replace(sprinkler, radius_m=round(step * _TURN_DOWN_STEP_M, _KEY_DECIMALS))

        if shortest > longest or not self._is_legal(point, set_to(shortest), orientation):
            return None
        while shortest < longest:
            middle = (shortest + longest + 1) // 2
            if self._is_legal(point, set_to(middle), orientation):
                shortest = middle
            else:
                longest = middle - 1
        return set_to(shortest)

    def _is_legal(self, point: Point, sprinkler: SprinklerType, orientation: float) -> bool:
        key = self._verdict_key(point, sprinkler, orientation)
        if key not in self._judged:
            verdict = self._legality.judge(point, sprinkler, np.array([orientation]))
            self._judged[key] = bool(verdict.legal[0])
        return self._judged[key]

    @staticmethod
    def _verdict_key(
        point: Point, sprinkler: SprinklerType, orientation: float
    ) -> _VerdictKey:
        """What a legality verdict depends on: where the stream stands, its arc, aim and throw.

        The throw is part of it because a head turned down shares its row's type id and arc with
        the head at the catalog throw, and the shorter stream may be legal where the longer is not.
        """
        return (
            round(point.x, _KEY_DECIMALS),
            round(point.y, _KEY_DECIMALS),
            sprinkler.type_id,
            round(sprinkler.arc_rad, _KEY_ANGLE_DECIMALS),
            round(orientation, _KEY_ANGLE_DECIMALS),
            round(sprinkler.radius_m, _KEY_DECIMALS),
        )

    def _head_stands_at(self, point: Point) -> bool:
        """Whether a head of an earlier area already stands exactly at the point.

        A run slot taken by a neighbour's head is that run's head there, whichever run of
        which area it is: it is not placed twice, nor counted as an empty site.
        """
        distance, _ = self._earlier_columns.from_point(point.x, point.y, 0.0)
        return bool((distance <= _SAME_SPOT_M).any())

    def _crowds(self, head: _Head, placed: Sequence[_Head]) -> bool:
        """Whether the head breaks minimum separation with any head already placed, in this
        area or in an earlier one, or stands on the very spot of one (one mounting site, one
        head)."""
        separation = self._policy.min_separation_factor
        for columns in (_HeadColumns.of(placed), self._earlier_columns):
            distance, shared_throw = columns.from_point(
                head.point.x, head.point.y, head.sprinkler.radius_m
            )
            if ((distance <= _SAME_SPOT_M) | (distance < separation * shared_throw)).any():
                return True
        return False


# -- value types ------------------------------------------------------------------


@dataclass(frozen=True, slots=True)
class _Head:
    """One head the construction has decided on.

    A ``corner`` head stands at a corner of the lawn outline and is never cleaned up.
    """

    point: Point
    sprinkler: SprinklerType
    orientation_rad: float
    corner: bool = False


class _HeadColumns(NamedTuple):
    """The position and throw of a set of heads, one array each, for spacing checks."""

    x: NDArray[np.float64]
    y: NDArray[np.float64]
    throw: NDArray[np.float64]

    @classmethod
    def of(cls, heads: Sequence[_Head]) -> _HeadColumns:
        columns = np.array(
            [(head.point.x, head.point.y, head.sprinkler.radius_m) for head in heads]
        ).reshape(-1, 3)
        return cls(*columns.T)

    def from_point(
        self, x: float, y: float, throw: float
    ) -> tuple[NDArray[np.float64], NDArray[np.float64]]:
        """Return each head's distance from a head of this throw at (x, y), and the throw the
        pair is judged by: the shorter of the two."""
        return np.hypot(self.x - x, self.y - y), np.minimum(self.throw, throw)


@dataclass(frozen=True, slots=True)
class _RunPlan:
    """A run spaced for one throw, with the head found at each slot (``None``: empty).

    The score is empty mounting sites off the corners, then heads, then minus the lawn the heads
    off the corners water (their arc times throw squared), then cost; smaller is better.
    ``empty`` says which slots those empty sites are, ``standing`` which slots a head of an
    earlier area already stands at.
    """

    slots: list[Slot]
    heads: list[_Head | None]
    score: tuple[int, int, float, int]
    empty: tuple[int, ...]
    standing: tuple[bool, ...]


@dataclass(frozen=True, slots=True)
class _Attempt:
    """One area planned with one operating point, and the lawn cells it leaves dry."""

    heads: tuple[_Head, ...]
    dry: int
    cost: int
    operating_point: _OperatingPoint


@dataclass(frozen=True, slots=True)
class _OperatingPoint:
    """The sprinkler types of one (nozzle family, pressure) pair."""

    types: tuple[SprinklerType, ...]
    throws: tuple[float, ...]
    nozzles: tuple[Nozzle, ...] = field(repr=False)
    _settings: dict[tuple[float, float], tuple[tuple[SprinklerType, ...], ...]] = field(
        default_factory=dict, repr=False, compare=False
    )

    @property
    def family_and_pressure(self) -> OperatingPoint:
        """Name the family and pressure every type of the group shares."""
        first = self.types[0]
        return OperatingPoint(first.family, first.pressure_bar)

    def settings_for(
        self, free_rad: float, arc_allowance_rad: float
    ) -> tuple[tuple[SprinklerType, ...], ...]:
        """Return each nozzle's settings that fit ``free_rad`` of lawn, widest arc first, a nozzle
        within ``arc_allowance_rad`` of fitting being offered at its narrowest arc
        (``Nozzle.settings``)."""
        key = (round(free_rad, _KEY_ANGLE_DECIMALS), arc_allowance_rad)
        if key not in self._settings:
            settings_of = (
                tuple(nozzle.settings(free_rad, arc_allowance_rad)) for nozzle in self.nozzles
            )
            self._settings[key] = tuple(settings for settings in settings_of if settings)
        return self._settings[key]


def _corner_clearance(free_rad: float | None, throw: float) -> float:
    """How far from a convex corner of the lawn the nearest mounting site must stand for a half
    circle at full throw to stay inside the lawn: ``throw / sin(angle)`` up to a right angle and
    ``throw`` beyond it, and 2 mm more. No distance (0) for an end that is no convex corner."""
    if free_rad is None or free_rad >= math.pi - _TOLERANCE:
        return 0.0
    return throw / math.sin(min(free_rad, math.pi / 2)) + _CLEARANCE_MARGIN_M


def _opened_to_whole_angle(
    settings: Sequence[SprinklerType], free_rad: float
) -> tuple[SprinklerType, ...]:
    """Return those of a nozzle's settings that open to the whole free angle of an edge site."""
    return tuple(setting for setting in settings if setting.arc_rad >= free_rad - _TOLERANCE)


def _spacing_factor(policy: CoveragePolicy) -> float:
    """The head-to-head factor edge heads are spaced by: the policy's, or the default."""
    return policy.head_to_head_factor or _DEFAULT_HEAD_TO_HEAD


def _preferred_corner_head(
    position: Position, candidates: Sequence[tuple[float, _Head]]
) -> _Head | None:
    """Return, of the corner heads given with the throw to rank them by, the one that opens to the
    whole corner before one that cannot, and of those the one with the longest throw (the first
    of equals), as a corner head; ``None`` if there is none."""
    if not candidates:
        return None
    _, head = min(
        candidates,
        key=lambda c: (c[1].sprinkler.arc_rad < position.free_rad - _TOLERANCE, -c[0]),
    )
    return replace(head, corner=True)


def _throw_key(sprinkler: SprinklerType) -> float:
    """The throw that groups a type with the others of its operating point that share it."""
    return round(sprinkler.radius_m, _THROW_DECIMALS)


def _operating_points(sprinkler_types: Sequence[SprinklerType]) -> list[_OperatingPoint]:
    """Group types by (family, pressure), in the order the catalog first names them."""
    groups: dict[tuple[str, float | None], list[SprinklerType]] = {}
    for sprinkler in sprinkler_types:
        groups.setdefault((sprinkler.family, sprinkler.pressure_bar), []).append(sprinkler)
    points: list[_OperatingPoint] = []
    for members in groups.values():
        throws = sorted({_throw_key(sprinkler) for sprinkler in members}, reverse=True)
        points.append(_OperatingPoint(tuple(members), tuple(throws), nozzles_of(members)))
    return points


@dataclass(frozen=True, slots=True)
class _Area:
    """One area: its outline and the lawn cells in it.

    ``cells`` index the shared lawn arrays; the other arrays are the area's own.
    ``earlier_heads`` are the heads of the areas planned before it, ``earlier_columns`` the
    same for spacing checks.
    """

    polygon: Polygon
    cells: NDArray[np.int64]
    cell_x: NDArray[np.float64]
    cell_y: NDArray[np.float64]
    targets: NDArray[np.int64]
    earlier_heads: tuple[_Head, ...]
    earlier_columns: _HeadColumns
    cell_tree: cKDTree = field(init=False)

    def __post_init__(self) -> None:
        object.__setattr__(self, "cell_tree", cKDTree(np.column_stack((self.cell_x, self.cell_y))))


def _owners(
    areas: Sequence[Polygon], x: NDArray[np.float64], y: NDArray[np.float64]
) -> NDArray[np.int64]:
    """Return, per point, the index of the area it stands in or, off the lawn, nearest to."""
    if x.size == 0 or not areas:
        return np.zeros(x.size, dtype=np.int64)
    tree = STRtree(list(areas))
    return np.asarray(tree.nearest(shapely.points(x, y)), dtype=np.int64)


def _neighbours_took(
    areas: Sequence[Polygon], index: int, taken: dict[int, _OperatingPoint]
) -> tuple[_OperatingPoint, ...]:
    """Return the operating points the areas planned so far that share a seam with area ``index``
    took, in the order of those areas."""
    area = areas[index]
    return tuple(
        point
        for other, point in sorted(taken.items())
        if shared_seam(area, areas[other]) is not None
    )


def _planning_order(areas: Sequence[Polygon]) -> list[int]:
    """Return the indices of the areas largest first; of equal size the one lying further
    left, then lower, then in the order given, so the order never depends on the input's."""
    return sorted(
        range(len(areas)),
        key=lambda i: (-round(areas[i].area, _AREA_DECIMALS), areas[i].bounds, i),
    )


def _legal_orientations_at(
    legality: StreamLegality,
    orientations: OrientationSet,
    point: Point,
    sprinkler: SprinklerType,
) -> NDArray[np.float64]:
    """Return the orientations an interior site offers for the type whose stream is legal there."""
    offered = orientations.for_site(sprinkler)
    return offered[legality.judge(point, sprinkler, offered).legal]


def _reached(area: _Area, head: _Head) -> NDArray[np.int64]:
    """Return the area's cells (as positions in the area) the head's stream reaches."""
    return _reach(area.cell_tree, area.cell_x, area.cell_y, head)


def _reach(
    tree: cKDTree, x: NDArray[np.float64], y: NDArray[np.float64], head: _Head
) -> NDArray[np.int64]:
    """Return which of the cells at (x, y), indexed by ``tree``, the head's stream reaches."""
    near = np.array(
        tree.query_ball_point((head.point.x, head.point.y), head.sprinkler.radius_m + _TOLERANCE),
        dtype=np.int64,
    )
    if near.size == 0:
        return near
    covered = SectorGeometry.covered_coordinates_mask(
        head.point, head.sprinkler, np.array([head.orientation_rad]), x[near], y[near]
    )[0]
    return near[covered]


# -- the middle fill ----------------------------------------------------------------------


class _Fill:
    """Fill the demand the edge heads leave, growing inward from the heads placed.

    Each step places the (site, type, orientation) that closes the most of the remaining
    demand, with cost breaking ties. Gains only fall as heads are placed, so candidates
    wait in a heap with the last gain they were known to have, and a candidate is
    re-judged only when it reaches the top.

    ``sites`` are the mounting sites the fill chooses among.

    The fill places full circles only, as an installer does in the middle of a lawn:
    it chooses among the full-circle types of the operating point, and places none where the
    operating point has none. A full circle stands at least its throw from the outline, so beside
    an edge head it would fit only in a 2 cm band if it had to stand within head-to-head reach of
    the shorter throw. The fill therefore counts a candidate as partnered within head-to-head
    reach of the longer of its own throw and the placed head's; minimum separation is still
    judged on the shorter (our own assumption). Clean-up and validation judge by the shorter.

    The ``streams`` argument is how many streams the edge heads put on each cell of the area.
    The fill copies it; the ``streams`` attribute counts the streams of the layout ``run``
    returns, once it has run.
    """

    def __init__(
        self,
        area: _Area,
        operating_point: _OperatingPoint,
        heads: list[_Head],
        streams: NDArray[np.int64],
        policy: CoveragePolicy,
        orientations: OrientationSet,
        legality: StreamLegality,
        sites: list[Point],
    ) -> None:
        self._area = area
        self._types = tuple(t for t in operating_point.types if t.is_full_circle)
        self._heads = list(heads)
        self.streams = streams.copy()
        self._demand = np.maximum(area.targets - self.streams, 0)
        self._max_throw = max((t.radius_m for t in self._types), default=0.0)
        self._separation = policy.min_separation_factor
        self._policy = policy
        self._partner = policy.head_to_head_factor
        self._orientations = orientations
        self._legality = legality
        points = np.array([(site.x, site.y) for site in sites]).reshape(-1, 2)
        self._site_x = points[:, 0]
        self._site_y = points[:, 1]
        self._site_tree = cKDTree(points)
        self._n_sites = len(sites)
        self._used: set[int] = set()
        self._near: dict[int, NDArray[np.int64]] = {}
        self._legal: dict[tuple[int, int], NDArray[np.float64]] = {}
        self._known: set[tuple[int, int]] = set()
        self._parked: dict[tuple[int, int], int] = {}
        self._heap: list[tuple[int, int, int, int]] = []

    def run(self) -> list[_Head]:
        if not self._n_sites or not self._types:
            return self._heads
        # The fill grows from the heads of earlier areas as well as from its own. An area
        # none of them reach, and with no head of its own, may start anywhere.
        for head in (*self._area.earlier_heads, *self._heads):
            self._activate(head)
        if not self._heads and not self._heap:
            self._activate_all()
        while self._heap:
            negative_gain, _, site, kind = heapq.heappop(self._heap)
            key = (site, kind)
            if site in self._used:
                continue
            sprinkler = self._types[kind]
            eligible = self._eligibility(site, sprinkler)
            if eligible is False:
                continue  # crowds a head for good
            if eligible is None:
                self._parked[key] = -negative_gain
                continue
            gain, orientation = self._gain(site, kind)
            if gain <= 0:
                continue
            if gain < -negative_gain:
                heapq.heappush(self._heap, (-gain, sprinkler.cost, site, kind))
                continue
            self._place(site, kind, orientation)
        return self._heads

    # -- candidates ---------------------------------------------------------------------

    def _activate_all(self) -> None:
        for site in range(self._n_sites):
            self._offer(site)

    def _activate(self, head: _Head) -> None:
        """Offer the sites a new head makes reachable: within head-to-head reach of it, which
        is that of the longer of its throw and the longest throw the fill offers."""
        reach = self._policy.head_to_head_reach_m(max(head.sprinkler.radius_m, self._max_throw))
        if reach is None:
            reach = self._max_throw
        for site in self._site_tree.query_ball_point(
            (head.point.x, head.point.y), reach + _TOLERANCE
        ):
            self._offer(int(site))

    def _offer(self, site: int) -> None:
        if site in self._used:
            return
        for kind, sprinkler in enumerate(self._types):
            key = (site, kind)
            if key in self._parked:
                gain = self._parked.pop(key)
            elif key not in self._known:
                self._known.add(key)
                gain, _ = self._gain(site, kind)
            else:
                continue
            if gain > 0:
                heapq.heappush(self._heap, (-gain, sprinkler.cost, site, kind))

    def _eligibility(self, site: int, sprinkler: SprinklerType) -> bool | None:
        """Return ``False`` if the site crowds a head, ``None`` if it has no partner yet.

        Heads of earlier areas crowd and partner like the area's own.
        """
        x, y = self._site_x[site], self._site_y[site]
        crowds_earlier, partnered_earlier = self._spacing_to(
            self._area.earlier_columns, x, y, sprinkler
        )
        if crowds_earlier:
            return False
        if not self._heads:
            return True
        crowds_own, partnered_own = self._spacing_to(
            _HeadColumns.of(self._heads), x, y, sprinkler
        )
        if crowds_own:
            return False
        if self._partner is not None and not (partnered_own or partnered_earlier):
            return None
        return True

    def _spacing_to(
        self, heads: _HeadColumns, x: float, y: float, sprinkler: SprinklerType
    ) -> tuple[bool, bool]:
        """Whether a head of this sprinkler at (x, y) is nearer to any of the heads than
        minimum separation allows (judged on the shorter throw of the pair), and whether any is
        within head-to-head reach of it, judged on the longer throw of the pair (the fill's own
        rule; ``CoveragePolicy.heads_top_each_other_up`` judges the shorter)."""
        distance, throw = heads.from_point(x, y, sprinkler.radius_m)
        crowds = bool((distance < self._separation * throw).any())
        longer = np.maximum(heads.throw, sprinkler.radius_m)
        partnered = self._partner is not None and bool(
            (distance <= self._partner * longer + self._policy.head_to_head_slack_m).any()
        )
        return crowds, partnered

    def _gain(self, site: int, kind: int) -> tuple[int, int]:
        """Return the demand a head of this kind at the site closes at its best aim."""
        sprinkler = self._types[kind]
        orientations = self._legal_orientations(site, kind)
        if orientations.size == 0:
            return 0, 0
        cells = self._cells_near(site)
        x, y = self._site_x[site], self._site_y[site]
        within = cells[
            np.hypot(self._area.cell_x[cells] - x, self._area.cell_y[cells] - y)
            <= sprinkler.radius_m + _TOLERANCE
        ]
        wanted = self._demand[within] > 0
        if not wanted.any():
            return 0, 0
        cover = SectorGeometry.covered_coordinates_mask(
            Point(float(x), float(y)),
            sprinkler,
            orientations,
            self._area.cell_x[within],
            self._area.cell_y[within],
        )
        gains = (cover & wanted).sum(axis=1)
        best = int(np.argmax(gains))
        return int(gains[best]), best

    def _legal_orientations(self, site: int, kind: int) -> NDArray[np.float64]:
        key = (site, kind)
        if key not in self._legal:
            point = Point(float(self._site_x[site]), float(self._site_y[site]))
            self._legal[key] = _legal_orientations_at(
                self._legality, self._orientations, point, self._types[kind]
            )
        return self._legal[key]

    def _cells_near(self, site: int) -> NDArray[np.int64]:
        if site not in self._near:
            self._near[site] = np.array(
                sorted(
                    self._area.cell_tree.query_ball_point(
                        (self._site_x[site], self._site_y[site]), self._max_throw + _TOLERANCE
                    )
                ),
                dtype=np.int64,
            )
        return self._near[site]

    def _place(self, site: int, kind: int, orientation_index: int) -> None:
        sprinkler = self._types[kind]
        orientation = float(self._legal_orientations(site, kind)[orientation_index])
        head = _Head(
            Point(float(self._site_x[site]), float(self._site_y[site])),
            sprinkler,
            orientation,
        )
        self._used.add(site)
        self._heads.append(head)
        reached = _reached(self._area, head)
        self.streams[reached] += 1
        self._demand[reached] = np.maximum(self._demand[reached] - 1, 0)
        self._activate(head)
