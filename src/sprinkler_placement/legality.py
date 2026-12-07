"""Whether a head's stream stays inside the true lawn, judged exactly."""

from __future__ import annotations

import math
from collections.abc import Sequence
from dataclasses import dataclass, replace

import numpy as np
import shapely
from numpy.typing import NDArray
from shapely.geometry.base import BaseGeometry
from shapely.geometry.polygon import orient

from sprinkler_placement.domain import (
    CORNER_ARC_ALLOWANCE_RAD,
    SETTING_OUT_SLACK_M,
    Blocker,
    Point,
    SprinklerType,
)
from sprinkler_placement.garden import Garden


@dataclass(frozen=True, slots=True)
class StreamVerdict:
    """What each of a head's judged orientations would wet.

    ``wetted`` is an orientations-by-blockers mask over ``blockers``, the
    shapes whose ground water must not reach; an orientation is legal when it
    wets none of them. ``wetted_blockers`` answers for all judged orientations
    together, so judge only those asked about.
    """

    wetted: NDArray[np.bool_]
    blockers: tuple[Blocker, ...]

    @property
    def legal(self) -> NDArray[np.bool_]:
        """Return, per orientation, whether its stream wets nothing it must not."""
        return ~self.wetted.any(axis=1)

    def wetted_blockers(self) -> frozenset[Blocker]:
        """Return the shapes whose ground any judged orientation wets."""
        return frozenset(
            blocker
            for blocker, wet in zip(self.blockers, self.wetted.any(axis=0), strict=True)
            if wet
        )


class _Ground:
    """The ground of one shape water must not reach, as the outline of its region.

    A stream wets the region exactly when the region's outline passes through
    the stream's interior, or when no outline does and the stream lies wholly
    inside it. The stream is connected, so one point inside it tells which.
    """

    def __init__(self, blocker: Blocker, region: BaseGeometry, *, complement: bool) -> None:
        self.blocker = blocker
        self._region = region
        self._complement = complement
        polygons = [
            part for part in shapely.get_parts(region) if part.geom_type == "Polygon"
        ]
        starts: list[NDArray[np.float64]] = []
        ends: list[NDArray[np.float64]] = []
        for ring in shapely.get_rings(polygons):
            coordinates = shapely.get_coordinates(ring)
            starts.append(coordinates[:-1])
            ends.append(coordinates[1:])
        start = np.concatenate(starts) if starts else np.zeros((0, 2))
        end = np.concatenate(ends) if ends else np.zeros((0, 2))
        keep = np.hypot(*(end - start).T) > 0.0
        self._start = start[keep]
        self._end = end[keep]
        self._origin: Point | None = None
        self._distances = np.zeros(0)
        self._origin_inside = False

    def is_wetted(
        self,
        origin: Point,
        sprinkler: SprinklerType,
        orientations_rad: NDArray[np.float64],
    ) -> NDArray[np.bool_]:
        """Return, per orientation, whether its stream wets this ground."""
        self._measure_from(origin)
        near = self._distances <= sprinkler.radius_m
        if not near.any():
            # Nothing is within reach, so every orientation lies wholly on one side.
            return np.full(len(orientations_rad), self._origin_inside ^ self._complement)
        wetted = _outline_enters_stream(
            origin, sprinkler, orientations_rad, self._start[near], self._end[near]
        )
        undecided = ~wetted
        if undecided.any():
            wetted[undecided] = self._stream_lies_within(
                origin, sprinkler, orientations_rad[undecided]
            )
        return wetted

    def _measure_from(self, origin: Point) -> None:
        """Take each segment's distance from ``origin``, once for all the types tried there."""
        if origin == self._origin:
            return
        self._origin = origin
        origin_xy = np.array([origin.x, origin.y])
        step = self._end - self._start
        offset = origin_xy - self._start
        along = np.clip((offset * step).sum(axis=1) / (step * step).sum(axis=1), 0.0, 1.0)
        self._distances = np.hypot(*(offset - along[:, None] * step).T)
        self._origin_inside = bool(shapely.contains_xy(self._region, origin.x, origin.y))

    def _stream_lies_within(
        self,
        origin: Point,
        sprinkler: SprinklerType,
        orientations_rad: NDArray[np.float64],
    ) -> NDArray[np.bool_]:
        """Return whether the stream's interior is inside, given no outline enters it."""
        reach = 0.0 if sprinkler.is_full_circle else sprinkler.radius_m / 2
        inside = shapely.contains_xy(
            self._region,
            origin.x + reach * np.cos(orientations_rad),
            origin.y + reach * np.sin(orientations_rad),
        )
        return ~inside if self._complement else inside


# Contact is judged to this slack, in metres and radians, so a stream resting
# on an outline stays legal despite the rounding in the outline's coordinates.
_SLACK = 1e-9
# A head stands at a corner when it is this close to its vertex, in metres: a plan keeps positions to
# the millimetre, and an owner cannot set a head out to better than the setting-out slack.
_CORNER_REACH_M = SETTING_OUT_SLACK_M
# A head is aimed along a corner's bisector to this slack, in radians: a plan keeps angles to a
# tenth of a degree.
_AIM_SLACK_RAD = math.radians(0.1) + _SLACK


@dataclass(frozen=True, slots=True)
class _Corners:
    """The corners of the lawn: vertices where it opens by less than a straight angle.

    ``free`` is the angle the lawn opens there and ``aim`` the direction of its bisector, into the lawn.
    """

    x: NDArray[np.float64]
    y: NDArray[np.float64]
    free: NDArray[np.float64]
    aim: NDArray[np.float64]

    @classmethod
    def of(cls, polygons: Sequence[BaseGeometry]) -> _Corners:
        columns: list[NDArray[np.float64]] = []
        for polygon in polygons:
            # Wound so that the lawn is on the left of every ring, holes included.
            oriented = orient(polygon, 1.0)
            for ring in (oriented.exterior, *oriented.interiors):
                points = shapely.get_coordinates(ring)[:-1]
                before = points - np.roll(points, 1, axis=0)
                after = np.roll(points, -1, axis=0) - points
                before_length = np.hypot(*before.T)
                after_length = np.hypot(*after.T)
                valid = (before_length > 0.0) & (after_length > 0.0)
                with np.errstate(divide="ignore", invalid="ignore"):
                    turn = np.arctan2(
                        before[:, 0] * after[:, 1] - before[:, 1] * after[:, 0],
                        (before * after).sum(axis=1),
                    )
                    back = -before / before_length[:, None]
                    forward = after / after_length[:, None]
                    bisector = np.arctan2(*(back + forward).T[::-1])
                columns.append(
                    np.column_stack((points[:, 0], points[:, 1], math.pi - turn, bisector))[
                        valid & (turn > 0.0)
                    ]
                )
        corners = np.concatenate(columns) if columns else np.zeros((0, 4))
        return cls(*corners.T)

    def at(self, origin: Point) -> tuple[float, float] | None:
        """Return the free angle and aim of the corner a head at ``origin`` stands on, if any."""
        if not self.x.size:
            return None
        distance = np.hypot(self.x - origin.x, self.y - origin.y)
        nearest = int(np.argmin(distance))
        if distance[nearest] > _CORNER_REACH_M:
            return None
        return float(self.free[nearest]), float(self.aim[nearest])


class StreamLegality:
    """Judge streams against the true lawn: the trimmed parcel less every obstacle.

    A stream may touch the lawn's outline but never cross it. The ground of each
    shape beyond the outline is judged on its own, so a verdict can say which
    shapes a stream would cross: the parcel edge, cut-away ground, or an obstacle.

    One exception is made for a corner narrower than the nozzle's narrowest arc by no more than
    ``CORNER_ARC_ALLOWANCE_RAD``. A head on its vertex, aimed along its bisector,
    is judged as if set to the corner's angle: the real stream crosses each edge by up to
    ``R sin(deficit / 2)``, which is allowed, and ``beyond_outline_m2`` measures it.

    ``corners_from`` is the judge whose corners to take, for a garden that is another's lawn grown or
    shrunk by a slack: growing a lawn can fuse or bend its corners, which then are no longer the ones
    a head was placed on.

    It remembers the origin it last judged from, which makes judging every
    type at one site cheap. That makes an instance single-threaded: share it
    between callers that judge one after another, not at once.
    """

    def __init__(self, garden: Garden, corners_from: StreamLegality | None = None) -> None:
        grounds = [_Ground(Blocker.PARCEL_EDGE, garden.parcel_region, complement=True)]
        cut_away = garden.cut_away_ground
        if not cut_away.is_empty:
            grounds.append(_Ground(Blocker.CUT_AWAY_GROUND, cut_away, complement=False))
        grounds.extend(
            _Ground(category.blocker, region, complement=False)
            for category, region in sorted(
                garden.obstacle_ground.items(), key=lambda item: item[0].severity
            )
            if not region.is_empty
        )
        self._grounds = tuple(grounds)
        self._corners: _Corners = (
            _Corners.of(garden.lawn_polygons) if corners_from is None else corners_from._corners
        )

    def judge(
        self,
        origin: Point,
        sprinkler: SprinklerType,
        orientations_rad: NDArray[np.float64],
    ) -> StreamVerdict:
        """Return what a head at ``origin`` would wet in each orientation."""
        narrowed, at_corner = self._cornered(origin, sprinkler, orientations_rad)
        columns = []
        for ground in self._grounds:
            wetted = ground.is_wetted(origin, sprinkler, orientations_rad)
            if narrowed is not None:
                wetted[at_corner] = ground.is_wetted(origin, narrowed, orientations_rad[at_corner])
            columns.append(wetted)
        return StreamVerdict(np.column_stack(columns), tuple(ground.blocker for ground in self._grounds))

    def beyond_outline_m2(
        self, origin: Point, sprinkler: SprinklerType, orientation_rad: float
    ) -> float:
        """Return the area a head waters beyond the outline by the corner allowance: the two slivers
        between the corner's edges and the flanks of the real stream, ``R² (arc - corner) / 2``."""
        narrowed, at_corner = self._cornered(origin, sprinkler, np.array([orientation_rad]))
        if narrowed is None or not at_corner[0]:
            return 0.0
        return 0.5 * sprinkler.radius_m**2 * (sprinkler.arc_rad - narrowed.arc_rad)

    def _cornered(
        self, origin: Point, sprinkler: SprinklerType, orientations_rad: NDArray[np.float64]
    ) -> tuple[SprinklerType | None, NDArray[np.bool_]]:
        """Return the sprinkler as the corner allowance models it, set to the corner's angle, and which
        orientations it applies to: those along the bisector. ``None`` when the head is on no corner
        that its arc is wider than by the allowance or less."""
        none = np.zeros(len(orientations_rad), dtype=np.bool_)
        if sprinkler.is_full_circle:
            return None, none
        corner = self._corners.at(origin)
        if corner is None:
            return None, none
        free, aim = corner
        deficit = sprinkler.arc_rad - free
        if not _SLACK < deficit <= CORNER_ARC_ALLOWANCE_RAD + _SLACK:
            return None, none
        spread = np.abs((orientations_rad - aim + math.pi) % math.tau - math.pi)
        return replace(sprinkler, arc_rad=free), spread <= _AIM_SLACK_RAD


def _outline_enters_stream(
    origin: Point,
    sprinkler: SprinklerType,
    orientations_rad: NDArray[np.float64],
    start: NDArray[np.float64],
    end: NDArray[np.float64],
) -> NDArray[np.bool_]:
    """Return, per orientation, whether any segment passes through the stream's interior.

    The interior is the open disc cut by the two flanks. A segment meets it
    when some point of the segment does, and the part of a segment inside is
    open, so it is enough to test the middle of every stretch between the
    places the segment meets the circle or a flank's line, or passes the apex.
    """
    count = len(orientations_rad)
    if len(start) == 0:
        return np.zeros(count, dtype=np.bool_)
    radius = sprinkler.radius_m
    full = sprinkler.is_full_circle
    half_arc = math.inf if full else sprinkler.arc_rad / 2

    offset_x = start[:, 0] - origin.x
    offset_y = start[:, 1] - origin.y
    step_x = end[:, 0] - start[:, 0]
    step_y = end[:, 1] - start[:, 1]
    squared_step = step_x * step_x + step_y * step_y
    along = offset_x * step_x + offset_y * step_y
    discriminant = along * along - squared_step * (
        offset_x * offset_x + offset_y * offset_y - radius * radius
    )
    root = np.sqrt(np.maximum(discriminant, 0.0))

    parameters = np.empty((5 if full else 7, count, len(start)))
    parameters[0] = 0.0
    parameters[1] = 1.0
    parameters[2] = (-along - root) / squared_step
    parameters[3] = (-along + root) / squared_step
    # Where a segment passes the apex, so that even a full circle, which has no
    # flank to mark it, gets a stretch on each side of it.
    parameters[4] = -along / squared_step
    if not full:
        for index, side in ((5, -1.0), (6, 1.0)):
            direction = orientations_rad + side * half_arc
            flank_x = np.cos(direction)[:, None]
            flank_y = np.sin(direction)[:, None]
            with np.errstate(divide="ignore", invalid="ignore"):
                parameters[index] = -(offset_x * flank_y - offset_y * flank_x) / (
                    step_x * flank_y - step_y * flank_x
                )
    # A flank parallel to a segment never meets it; its undefined stop sorts
    # last and gives middles that are undefined, which are never inside.
    np.clip(parameters, 0.0, 1.0, out=parameters)
    parameters.sort(axis=0)
    middles = (parameters[:-1] + parameters[1:]) / 2

    delta_x = offset_x + middles * step_x
    delta_y = offset_y + middles * step_y
    distance = np.hypot(delta_x, delta_y)
    inside = (distance > _SLACK) & (distance < radius - _SLACK)
    if not full:
        angle = np.arctan2(delta_y, delta_x)
        spread = np.abs((angle - orientations_rad[:, None] + math.pi) % math.tau - math.pi)
        inside &= spread < half_arc - _SLACK
    return inside.any(axis=(0, 2))
