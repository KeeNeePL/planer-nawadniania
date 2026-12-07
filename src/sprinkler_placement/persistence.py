"""Gardens as JSON.

A saved garden is its polygons and its source, never a raster: the raster is
derived on demand, so a change of cell size never invalidates a stored
garden. Polygons are stored as GeoJSON polygon coordinates, closed rings with
the outer ring first, in the garden's own metric plane, which version 2
names in ``crs``. Version 1 files, from before the CRS and the lookup id were
stored, still load.
"""

from __future__ import annotations

import json
import re
from typing import Any

from shapely.geometry import MultiPolygon, Polygon

from sprinkler_placement.domain import Point
from sprinkler_placement.garden import Garden, Obstacle, ObstacleCategory

_FORMAT = "watering-optimization/garden"
_VERSION = 2
# Version 3 is written only for a trimmed parcel in several parts, which version 2 cannot hold:
# an older reader then refuses the file instead of dropping the trim.
_MULTI_PART_VERSION = 3
_READABLE_VERSIONS = frozenset({1, _VERSION, _MULTI_PART_VERSION})

type _Rings = list[list[list[float]]]

# Indented JSON puts each coordinate on its own line; keep pairs together.
_COORDINATE_PAIR = re.compile(r"\[\s+(-?[0-9][0-9.eE+-]*),\s+(-?[0-9][0-9.eE+-]*)\s+\]")


class GardenFormatError(ValueError):
    """The text or file does not hold a garden this version can read."""


def garden_to_json(garden: Garden) -> str:
    """Return a garden as JSON text that reloads without loss."""
    document = {
        "format": _FORMAT,
        "version": _MULTI_PART_VERSION if isinstance(garden.trimmed_parcel, MultiPolygon) else _VERSION,
        "crs": garden.crs,
        "lookup_id": garden.lookup_id,
        "parcel": _rings(garden.parcel),
        "trimmed_parcel": (
            _rings(garden.trimmed_parcel) if isinstance(garden.trimmed_parcel, Polygon) else None
        ),
        **(
            {"trimmed_parcel_parts": [_rings(part) for part in garden.trimmed_parcel.geoms]}
            if isinstance(garden.trimmed_parcel, MultiPolygon)
            else {}
        ),
        "obstacles": [
            {
                "category": obstacle.category.value,
                "outline": _rings(obstacle.outline),
                **({} if obstacle.source_id is None else {"source_id": obstacle.source_id}),
            }
            for obstacle in garden.obstacles
        ],
        "source": None if garden.source is None else [garden.source.x, garden.source.y],
    }
    text = json.dumps(document, indent=2)
    return _COORDINATE_PAIR.sub(lambda pair: f"[{pair[1]}, {pair[2]}]", text)


def garden_from_json(text: str) -> Garden:
    """Rebuild a garden from JSON written by ``garden_to_json``."""
    try:
        document = json.loads(text)
    except json.JSONDecodeError as error:
        raise GardenFormatError(f"not valid JSON: {error}") from error
    if not isinstance(document, dict) or document.get("format") != _FORMAT:
        raise GardenFormatError("the text does not describe a garden")
    if document.get("version") not in _READABLE_VERSIONS:
        raise GardenFormatError(
            f"cannot read garden format version {document.get('version')!r}"
        )
    try:
        trimmed = document["trimmed_parcel"]
        parts = document.get("trimmed_parcel_parts")
        source = document["source"]
        return Garden(
            parcel=_polygon(document["parcel"]),
            obstacles=tuple(_obstacle(item) for item in document["obstacles"]),
            source=None if source is None else Point(float(source[0]), float(source[1])),
            trimmed_parcel=(
                MultiPolygon([_polygon(part) for part in parts])
                if parts is not None
                else None if trimmed is None else _polygon(trimmed)
            ),
            crs=_optional(document, "crs", str),
            lookup_id=_optional(document, "lookup_id", int),
        )
    except GardenFormatError:
        raise
    except (KeyError, IndexError, TypeError, ValueError) as error:
        raise GardenFormatError(f"malformed garden: {error}") from error


def _optional[T](document: dict[str, Any], key: str, kind: type[T]) -> T | None:
    """Return a field that older files lack."""
    value = document.get(key)
    if value is None:
        return None
    if not isinstance(value, kind) or isinstance(value, bool):
        raise GardenFormatError(f"{key} must be a {kind.__name__}, not {value!r}")
    return value


def _rings(polygon: Polygon) -> _Rings:
    return [
        [[x, y] for x, y in ring.coords]
        for ring in (polygon.exterior, *polygon.interiors)
    ]


def _polygon(rings: _Rings) -> Polygon:
    exterior, *holes = rings
    return Polygon(exterior, holes)


def _obstacle(item: dict[str, Any]) -> Obstacle:
    try:
        category = ObstacleCategory(item["category"])
    except ValueError as error:
        raise GardenFormatError(
            f"unknown obstacle category {item['category']!r}"
        ) from error
    return Obstacle(_polygon(item["outline"]), category, _optional(item, "source_id", str))
