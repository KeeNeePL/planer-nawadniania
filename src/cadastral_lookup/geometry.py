"""WKT/EWKT parsing and CRS reprojection.

Kept separate from ``uldk_client.py`` so it is unit-testable against fixed
WKT strings and known coordinate pairs, without any HTTP mocking.
"""

from __future__ import annotations

import re

from pyproj import Transformer
from shapely import wkt as shapely_wkt
from shapely.geometry import Polygon
from shapely.ops import transform

from cadastral_lookup.exceptions import GeometryParseError

_EWKT_SRID_PATTERN = re.compile(r"^SRID=(?P<srid>\d+);", re.IGNORECASE)
_ULDK_SOURCE_SRID = 2180
_WGS84_SRID = 4326


def parse_wkt(raw: str) -> tuple[Polygon, int]:
    """Parse a WKT or EWKT string into a polygon and its source SRID.

    ULDK's ``geom_wkt`` result field is actually EWKT (an ``SRID=...;``
    prefix followed by plain WKT). When the prefix is absent, the geometry
    is assumed to already be in ULDK's own EPSG:2180.
    """
    if not raw or not raw.strip():
        raise GeometryParseError("WKT payload is empty")

    text = raw.strip()
    srid = _ULDK_SOURCE_SRID
    match = _EWKT_SRID_PATTERN.match(text)
    if match:
        srid = int(match.group("srid"))
        text = text[match.end() :]

    try:
        geometry = shapely_wkt.loads(text)
    except Exception as error:
        raise GeometryParseError(f"could not parse WKT: {error}") from error

    if not isinstance(geometry, Polygon) or geometry.is_empty:
        raise GeometryParseError("WKT does not describe a non-empty polygon")

    return geometry, srid


def reproject(polygon: Polygon, source_srid: int, target_srid: int = _WGS84_SRID) -> Polygon:
    """Reproject a polygon between EPSG coordinate systems.

    ``always_xy=True`` keeps coordinates in conventional (easting/longitude,
    northing/latitude) order, matching how shapely stores WKT coordinates,
    regardless of the EPSG authority's formally defined axis order.
    """
    if source_srid == target_srid:
        return polygon
    transformer = Transformer.from_crs(
        f"EPSG:{source_srid}", f"EPSG:{target_srid}", always_xy=True
    )
    return transform(transformer.transform, polygon)
