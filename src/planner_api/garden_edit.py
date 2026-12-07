"""Turning the shapes the UI draws into a garden, and a garden back into shapes.

The UI shows everything that is not lawn as shapes of four kinds. Three are
obstacles. The fourth, "Poza ogrodem" (``outside``), is ground cut away from
the parcel: the model holds it as the trimmed parcel, so on save those shapes
become *parcel minus their union*, and on read the cut-away ground is split
into its connected parts, one shape each. Overlapping cut-away shapes
therefore merge once the garden is reopened.
"""

from __future__ import annotations

from dataclasses import dataclass, replace

from shapely import make_valid
from shapely.geometry import MultiPolygon, Polygon
from shapely.geometry.base import BaseGeometry
from shapely.ops import unary_union

from sprinkler_placement.domain import Point
from sprinkler_placement.garden import Garden, IssueKind, Obstacle, ObstacleCategory

OUTSIDE = "outside"
_SLIVER_M2 = 1e-6


@dataclass(frozen=True, slots=True)
class UiShape:
    """One shape as the UI draws it: an open ring in the garden's plane."""

    id: str
    ring: list[tuple[float, float]]
    category: str
    source_id: str | None


@dataclass(frozen=True, slots=True)
class CheckedIssue:
    """A problem with the garden, with the id of the shape it concerns when it is one."""

    kind: str
    shape_id: str | None
    blocking: bool
    text: str


@dataclass(frozen=True, slots=True)
class GardenFindings:
    """What validating a garden found, and how much lawn it leaves."""

    issues: list[CheckedIssue]
    lawn_area_m2: float


def garden_with_shapes(garden: Garden, shapes: list[UiShape], source: tuple[float, float] | None) -> Garden:
    """Return the garden holding exactly these shapes and this source, on its own parcel."""
    obstacles = tuple(
        Obstacle(Polygon(shape.ring), ObstacleCategory(shape.category), shape.source_id)
        for shape in shapes
        if shape.category != OUTSIDE
    )
    cut_away = [_usable(Polygon(shape.ring)) for shape in shapes if shape.category == OUTSIDE]
    return replace(
        garden,
        obstacles=obstacles,
        source=None if source is None else Point(*source),
        trimmed_parcel=_trimmed(garden.parcel, cut_away),
    )


def shape_views(garden: Garden) -> list[UiShape]:
    """Return the garden's obstacles, then its cut-away ground, as shapes with stable positional ids."""
    views = [
        UiShape(f"s{index}", _ring(obstacle.outline), obstacle.category.value, obstacle.source_id)
        for index, obstacle in enumerate(garden.obstacles)
    ]
    for part in _cut_away_parts(garden):
        views.append(UiShape(f"s{len(views)}", _ring(part), OUTSIDE, None))
    return views


def check_garden(garden: Garden, shapes: list[UiShape]) -> GardenFindings:
    """Validate a garden whose shapes are ``shapes``, as shapes of the UI.

    Cut-away shapes are checked here, since the garden only holds their result.
    """
    obstacle_ids = [shape.id for shape in shapes if shape.category != OUTSIDE]
    issues = [
        CheckedIssue(
            kind=issue.kind.name.lower(),
            shape_id=obstacle_ids[issue.shape] if isinstance(issue.shape, int) else None,
            blocking=issue.blocks_planning,
            text=_TEXTS[issue.kind],
        )
        for issue in garden.validate()
    ]
    for shape in shapes:
        if shape.category == OUTSIDE and not Polygon(shape.ring).is_valid:
            issues.append(
                CheckedIssue(IssueKind.SELF_INTERSECTING.name.lower(), shape.id, True, _SELF_INTERSECTING)
            )
    return GardenFindings(issues=issues, lawn_area_m2=garden.lawn_area_m2)


def _trimmed(parcel: Polygon, cut_away: list[BaseGeometry]) -> Polygon | MultiPolygon | None:
    if not cut_away:
        return None
    kept = _usable(parcel).difference(unary_union(cut_away))
    parts = _polygons(kept)
    return parts[0] if len(parts) == 1 else MultiPolygon(parts)


def _cut_away_parts(garden: Garden) -> list[Polygon]:
    if garden.trimmed_parcel is None:
        return []
    return list(_polygons(_usable(garden.parcel).difference(garden.trimmed_parcel)))


def _usable(polygon: Polygon) -> BaseGeometry:
    return polygon if polygon.is_valid else make_valid(polygon)


def _polygons(geometry: BaseGeometry) -> tuple[Polygon, ...]:
    if isinstance(geometry, Polygon):
        return () if geometry.area <= _SLIVER_M2 else (geometry,)
    return tuple(part for member in getattr(geometry, "geoms", ()) for part in _polygons(member))


def _ring(polygon: Polygon) -> list[tuple[float, float]]:
    return [(float(x), float(y)) for x, y in polygon.exterior.coords[:-1]]


_SELF_INTERSECTING = "Kształt przecina sam siebie. Popraw jego punkty albo go usuń."

_TEXTS = {
    IssueKind.SELF_INTERSECTING: _SELF_INTERSECTING,
    IssueKind.OBSTACLE_OUTSIDE_PARCEL: "Kształt leży poza działką, więc nic nie zmienia.",
    IssueKind.SOURCE_OUTSIDE_PARCEL: "Ujęcie wody leży poza działką. Przestaw je na działkę.",
    IssueKind.NO_LAWN: "Nie zostaje żaden trawnik do podlewania.",
    IssueKind.CONFLICTING_OVERLAP: "Kształt częściowo przykrywa inny, o ostrzejszych zasadach. Wygrywa ten ostrzejszy.",
}


