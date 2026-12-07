"""Turning a looked-up parcel into a bare garden the planner can accept.

The garden lies in EPSG:2180: ULDK's own plane, metric, and covering all of
Poland. The parcel is read from the WKT exactly as ULDK sent it rather than
from the WGS84 polygon kept for mapping, so a parcel already in EPSG:2180 is
never reprojected at all.
"""

from __future__ import annotations

from sprinkler_placement.garden import Garden, Obstacle

from cadastral_lookup.geometry import parse_wkt, reproject
from cadastral_lookup.models import BuildingImport, ParcelBoundary

GARDEN_SRID = 2180


def garden_from_parcel(boundary: ParcelBoundary, *, lookup_id: int | None = None) -> Garden:
    """Return a garden holding only the parcel: no obstacles, trim or source."""
    polygon, srid = parse_wkt(boundary.raw_wkt)
    return Garden(
        parcel=reproject(polygon, srid, GARDEN_SRID),
        crs=f"EPSG:{GARDEN_SRID}",
        lookup_id=lookup_id,
    )


def obstacles_from_import(buildings: BuildingImport) -> tuple[Obstacle, ...]:
    """Return the imported obstacles as garden obstacles, each keeping its source id."""
    return tuple(Obstacle(o.outline, o.category, o.source_id) for o in buildings.obstacles)
