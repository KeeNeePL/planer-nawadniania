"""A garden described the way its owner sees it: a parcel with obstacles on it."""

from __future__ import annotations

import math
from dataclasses import dataclass, replace
from enum import Enum

from shapely import affinity, make_valid
from shapely.geometry import MultiPolygon, Polygon
from shapely.geometry import Point as ShapelyPoint
from shapely.geometry.base import BaseGeometry
from shapely.ops import unary_union

from sprinkler_placement.domain import Blocker, CellKind, Point


class ObstacleCategory(str, Enum):
    """What an obstacle is, which fixes whether it may be sprayed or dug."""

    BED = "bed"
    HARDSCAPE = "hardscape"
    BUILDING = "building"

    @property
    def cell_kind(self) -> CellKind:
        """Return the raster cell kind this obstacle becomes."""
        return CellKind[self.name]

    @property
    def blocker(self) -> Blocker:
        """Return what a stream wetting this obstacle is blocked by."""
        return Blocker[self.name]

    @property
    def allows_spray(self) -> bool:
        """Whether water may land on this obstacle."""
        return self.cell_kind.allows_spray

    @property
    def allows_digging(self) -> bool:
        """Whether a trench may cross this obstacle."""
        return self.cell_kind.allows_digging

    @property
    def severity(self) -> int:
        """Return how restrictive this category is; where obstacles overlap,
        the most severe decides, so a shed drawn on a bed is not diggable."""
        return _SEVERITY[self]


_SEVERITY = {
    ObstacleCategory.BED: 0,
    ObstacleCategory.HARDSCAPE: 1,
    ObstacleCategory.BUILDING: 2,
}


class Outline(str, Enum):
    """A garden outline that is not an obstacle."""

    PARCEL = "parcel"
    TRIMMED_PARCEL = "trimmed parcel"


type ShapeRef = Outline | int
"""A shape within a garden: one of its outlines, or an obstacle by index."""


class IssueKind(str, Enum):
    """Something about a garden the planner cannot interpret or should flag."""

    SELF_INTERSECTING = "shape crosses itself or encloses no area"
    OBSTACLE_OUTSIDE_PARCEL = "obstacle lies wholly outside the parcel"
    SOURCE_OUTSIDE_PARCEL = "source lies outside the parcel"
    NO_LAWN = "no lawn is left to water"
    CONFLICTING_OVERLAP = "obstacle is partly overridden by a more severe one"

    @property
    def blocks_planning(self) -> bool:
        """Whether a garden with this issue cannot be planned."""
        return self not in _WARNINGS


_WARNINGS = frozenset(
    {IssueKind.OBSTACLE_OUTSIDE_PARCEL, IssueKind.CONFLICTING_OVERLAP}
)
_NEGLIGIBLE_AREA_M2 = 1e-9
# Lawn, or a gap between lawn, narrower than twice this is overlay noise.
_CLEANING_TOLERANCE_M = 1e-3
# Lawn pieces smaller than this are rounding noise.
_NOISE_AREA_M2 = 1e-2
# Corners sharper than this ratio of the offset are cut when cleaning, far sharper than any
# real lawn corner.
_MITRE_LIMIT = 100.0


@dataclass(frozen=True, slots=True)
class GardenIssue:
    """One problem found by validating a garden, and the shapes it concerns.

    ``other`` names a second shape where the problem lies between two, such
    as the obstacle that overrides ``shape`` where they overlap.
    """

    kind: IssueKind
    shape: ShapeRef | None = None
    other: ShapeRef | None = None

    @property
    def blocks_planning(self) -> bool:
        """Whether this issue stops the garden from being planned."""
        return self.kind.blocks_planning


@dataclass(frozen=True, slots=True)
class Obstacle:
    """A region of the parcel that is not lawn, drawn by the owner or imported.

    ``source_id`` is set on an imported obstacle to the id of what it was
    imported from, and survives every edit but deleting the obstacle.
    """

    outline: Polygon
    category: ObstacleCategory
    source_id: str | None = None

    def __post_init__(self) -> None:
        _require_polygon(self.outline, "obstacle outline")


@dataclass(frozen=True, slots=True)
class Garden:
    """A description of one garden: its parcel, lawn, obstacles and source.

    Coordinates are any metric plane, such as EPSG:2180 for a Polish parcel.
    ``trimmed_parcel``, when set, is the part of the parcel the owner wants
    watered, in one piece or several; the rest of the parcel is left out as
    though it were beyond the fence. Everything inside the trimmed parcel and outside every obstacle is
    lawn. ``source`` is where water enters the garden, once it is placed.
    ``crs`` names the plane, such as ``"EPSG:2180"``, when it is known, and
    ``lookup_id`` the recorded address lookup the garden was built from.

    A garden may hold shapes the planner cannot interpret, so that it can be
    edited through them; ``validate`` says what is wrong with it.
    """

    parcel: Polygon
    obstacles: tuple[Obstacle, ...] = ()
    source: Point | None = None
    trimmed_parcel: Polygon | MultiPolygon | None = None
    crs: str | None = None
    lookup_id: int | None = None

    def __post_init__(self) -> None:
        _require_polygon(self.parcel, "parcel")
        if self.trimmed_parcel is not None:
            _require_area(self.trimmed_parcel, "trimmed parcel")

    def outline(self, shape: ShapeRef) -> Polygon:
        """Return the polygon of one shape in the garden.

        The trimmed parcel is the whole parcel until the owner trims it.
        """
        if shape is Outline.PARCEL:
            return self.parcel
        if shape is Outline.TRIMMED_PARCEL:
            trimmed = self.parcel if self.trimmed_parcel is None else self.trimmed_parcel
            if not isinstance(trimmed, Polygon):
                raise ValueError("the trimmed parcel has several parts, so it has no single outline")
            return trimmed
        return self.obstacles[shape].outline

    def vertices(self, shape: ShapeRef) -> tuple[Point, ...]:
        """Return the corners of a shape's outer ring, each listed once."""
        coordinates = self.outline(shape).exterior.coords[:-1]
        return tuple(Point(float(x), float(y)) for x, y in coordinates)

    def validate(self) -> tuple[GardenIssue, ...]:
        """Return every problem with this garden, in a stable order."""
        issues: list[GardenIssue] = []
        shapes: list[ShapeRef] = [Outline.PARCEL]
        if isinstance(self.trimmed_parcel, Polygon):
            shapes.append(Outline.TRIMMED_PARCEL)
        elif self.trimmed_parcel is not None and not self.trimmed_parcel.is_valid:
            issues.append(GardenIssue(IssueKind.SELF_INTERSECTING, Outline.TRIMMED_PARCEL))
        shapes.extend(range(len(self.obstacles)))
        for shape in shapes:
            if not self.outline(shape).is_valid:
                issues.append(GardenIssue(IssueKind.SELF_INTERSECTING, shape))
        for index, obstacle in enumerate(self.obstacles):
            if _is_valid(obstacle.outline, self.parcel) and not _interiors_meet(
                obstacle.outline, self.parcel
            ):
                issues.append(GardenIssue(IssueKind.OBSTACLE_OUTSIDE_PARCEL, index))
        if self.source is not None and not self.parcel.covers(
            ShapelyPoint(self.source.x, self.source.y)
        ):
            issues.append(GardenIssue(IssueKind.SOURCE_OUTSIDE_PARCEL))
        issues.extend(self._conflicting_overlaps())
        if self.lawn_area_m2 <= _NEGLIGIBLE_AREA_M2:
            issues.append(GardenIssue(IssueKind.NO_LAWN))
        return tuple(issues)

    def _conflicting_overlaps(self) -> list[GardenIssue]:
        issues: list[GardenIssue] = []
        for index, obstacle in enumerate(self.obstacles):
            for other_index, other in enumerate(self.obstacles):
                if (
                    other.category.severity > obstacle.category.severity
                    and _is_valid(obstacle.outline, other.outline)
                    and _interiors_meet(obstacle.outline, other.outline)
                ):
                    issues.append(
                        GardenIssue(IssueKind.CONFLICTING_OVERLAP, index, other_index)
                    )
        return issues

    def blocking_issues(self) -> tuple[GardenIssue, ...]:
        """Return the problems that stop this garden from being planned."""
        return tuple(issue for issue in self.validate() if issue.blocks_planning)

    @property
    def parcel_region(self) -> BaseGeometry:
        """Return the whole parcel as a region, fence to fence."""
        return _repaired(self.parcel)

    @property
    def kept_parcel(self) -> BaseGeometry:
        """Return the parcel as trimmed: the region the lawn lies within."""
        parcel = self.parcel_region
        if self.trimmed_parcel is None:
            return parcel
        return parcel.intersection(_repaired(self.trimmed_parcel))

    @property
    def cut_away_ground(self) -> BaseGeometry:
        """Return the part of the parcel the owner trimmed away."""
        return self.parcel_region.difference(self.kept_parcel)

    @property
    def lawn(self) -> BaseGeometry:
        """Return the region to be watered, cleaned of what overlaying the shapes leaves behind:
        spikes and slits of no width and pieces below rounding noise."""
        if not self.obstacles:
            return self.kept_parcel if self.trimmed_parcel is None else _cleaned(self.kept_parcel)
        return _cleaned(
            self.kept_parcel.difference(
                unary_union([_repaired(obstacle.outline) for obstacle in self.obstacles])
            )
        )

    @property
    def obstacle_ground(self) -> dict[ObstacleCategory, BaseGeometry]:
        """Return, per category, the ground it decides inside the trimmed parcel.

        Where obstacles overlap the most severe category decides, so a shed
        drawn on a bed leaves the bed only what the shed does not cover.
        """
        kept = self.kept_parcel
        ground: dict[ObstacleCategory, BaseGeometry] = {}
        more_severe: BaseGeometry | None = None
        for category in sorted(ObstacleCategory, key=lambda c: -c.severity):
            outlines = [
                _repaired(obstacle.outline)
                for obstacle in self.obstacles
                if obstacle.category is category
            ]
            if not outlines:
                continue
            decided = unary_union(outlines).intersection(kept)
            if more_severe is not None:
                decided = decided.difference(more_severe)
            ground[category] = decided
            more_severe = decided if more_severe is None else more_severe.union(decided)
        return ground

    @property
    def lawn_area_m2(self) -> float:
        """Return how much lawn there is to water."""
        return float(self.lawn.area)

    @property
    def lawn_polygons(self) -> tuple[Polygon, ...]:
        """Return the lawn as separate polygons, one per connected piece."""
        return _polygons(self.lawn)

    def translated(self, x_offset: float, y_offset: float) -> Garden:
        """Return the same garden shifted by a vector, without its CRS or
        lookup id: the shifted coordinates lie in neither."""
        return Garden(
            parcel=affinity.translate(self.parcel, x_offset, y_offset),
            obstacles=tuple(
                Obstacle(
                    affinity.translate(obstacle.outline, x_offset, y_offset),
                    obstacle.category,
                )
                for obstacle in self.obstacles
            ),
            source=(
                None
                if self.source is None
                else Point(self.source.x + x_offset, self.source.y + y_offset)
            ),
            trimmed_parcel=(
                None
                if self.trimmed_parcel is None
                else affinity.translate(self.trimmed_parcel, x_offset, y_offset)
            ),
        )

    def straightened(self, tolerance_m: float) -> Garden:
        """Return the same garden with nearly-straight vertices dropped.

        A vertex goes when it lies within ``tolerance_m`` of the line through
        its neighbours, as survey polygons often bend by a few centimetres
        where nothing really turns. Applies to the parcel, every part of the
        trimmed parcel and every obstacle outline.
        """
        return replace(
            self,
            parcel=_straightened(self.parcel, tolerance_m),
            obstacles=tuple(
                replace(obstacle, outline=_straightened(obstacle.outline, tolerance_m))
                for obstacle in self.obstacles
            ),
            trimmed_parcel=(
                None
                if self.trimmed_parcel is None
                else _straightened_area(self.trimmed_parcel, tolerance_m)
            ),
        )


def _straightened_area(
    area: Polygon | MultiPolygon, tolerance_m: float
) -> Polygon | MultiPolygon:
    """Return a polygon or each part of several, straightened."""
    if isinstance(area, MultiPolygon):
        return MultiPolygon([_straightened(part, tolerance_m) for part in area.geoms])
    return _straightened(area, tolerance_m)


def _straightened(polygon: Polygon, tolerance_m: float) -> Polygon:
    """Return a polygon without vertices within ``tolerance_m`` of their
    neighbours' line, or the polygon itself where that would spoil it."""
    shell, *holes = (
        _straightened_ring(list(ring.coords)[:-1], tolerance_m)
        for ring in (polygon.exterior, *polygon.interiors)
    )
    straightened = Polygon(shell, holes)
    return straightened if straightened.is_valid else polygon


def _straightened_ring(
    ring: list[tuple[float, float]], tolerance_m: float
) -> list[tuple[float, float]]:
    """Drop the straightest vertex while it is within tolerance, then look again,
    since each removal changes its neighbours' lines."""
    ring = list(ring)
    while len(ring) > 3:
        offsets = [
            _distance_off_line(ring[index - 1], ring[index], ring[(index + 1) % len(ring)])
            for index in range(len(ring))
        ]
        straightest = min(range(len(ring)), key=offsets.__getitem__)
        if offsets[straightest] > tolerance_m:
            break
        del ring[straightest]
    return ring


def _distance_off_line(
    before: tuple[float, float], vertex: tuple[float, float], after: tuple[float, float]
) -> float:
    """Return how far a vertex lies from the line through its neighbours."""
    span = math.dist(before, after)
    if span == 0:
        return math.dist(before, vertex)
    cross = (after[0] - before[0]) * (vertex[1] - before[1]) - (after[1] - before[1]) * (
        vertex[0] - before[0]
    )
    return abs(cross) / span


def _require_polygon(polygon: Polygon, name: str) -> None:
    if not isinstance(polygon, Polygon) or polygon.is_empty:
        raise ValueError(f"{name} must be a non-empty polygon")


def _require_area(shape: BaseGeometry, name: str) -> None:
    """Require polygons; several parts may be none at all, when everything is trimmed away."""
    if not isinstance(shape, Polygon | MultiPolygon) or (isinstance(shape, Polygon) and shape.is_empty):
        raise ValueError(f"{name} must be a polygon or polygons")


def _is_valid(*polygons: BaseGeometry) -> bool:
    return all(polygon.is_valid for polygon in polygons)


def _interiors_meet(first: BaseGeometry, second: BaseGeometry) -> bool:
    """Whether two shapes share area, not merely an edge or a corner."""
    return first.relate_pattern(second, "T********")


def _repaired(polygon: Polygon) -> BaseGeometry:
    """Return a shape usable in overlays, even while it crosses itself."""
    return polygon if polygon.is_valid else make_valid(polygon)


def _cleaned(lawn: BaseGeometry) -> BaseGeometry:
    """Return the lawn without spikes, slits and pieces that are only rounding noise.

    Shapes sharing an edge, or snapped a hair apart, leave outlines running out along the
    seam and straight back. Lawn narrower than twice ``_CLEANING_TOLERANCE_M`` is opened away and
    gaps that narrow are closed; anything wider, corners included, comes back where it was.
    """
    opened = _offset(_offset(lawn, -_CLEANING_TOLERANCE_M), _CLEANING_TOLERANCE_M)
    closed = _offset(_offset(opened, _CLEANING_TOLERANCE_M), -_CLEANING_TOLERANCE_M)
    pieces = [piece for piece in _polygons(closed) if piece.area >= _NOISE_AREA_M2]
    return unary_union(pieces) if pieces else Polygon()


def _offset(geometry: BaseGeometry, distance: float) -> BaseGeometry:
    """Grow or shrink a region by a distance, keeping its corners sharp."""
    return geometry.buffer(distance, join_style="mitre", mitre_limit=_MITRE_LIMIT)


def _polygons(geometry: BaseGeometry) -> tuple[Polygon, ...]:
    if isinstance(geometry, Polygon):
        return () if geometry.is_empty else (geometry,)
    if isinstance(geometry, MultiPolygon):
        return tuple(geometry.geoms)
    return tuple(
        polygon
        for part in getattr(geometry, "geoms", ())
        for polygon in _polygons(part)
    )
