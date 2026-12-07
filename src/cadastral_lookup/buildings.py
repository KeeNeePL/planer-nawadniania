"""Finding a parcel's buildings by probing ULDK at points.

ULDK answers "which building is at this point?" but not "which buildings are
in this area?", so a grid of points over the parcel is probed instead. Points
inside a building already found are skipped, and a building seen from several
points is kept once. The import is a convenience: a failure or a time-out keeps
what was found and says buildings may be missing; it never raises.
"""

from __future__ import annotations

import threading
from concurrent.futures import ThreadPoolExecutor, wait

import numpy as np
import shapely
from pyproj import Transformer
from shapely.geometry import Point, Polygon

from cadastral_lookup.garden import GARDEN_SRID
from cadastral_lookup.exceptions import GeometryParseError, UldkRequestError
from cadastral_lookup.geometry import parse_wkt, reproject
from cadastral_lookup.models import (
    BuildingFootprint,
    BuildingImport,
    ImportedObstacle,
    ParcelBoundary,
)
from cadastral_lookup.uldk_client import UldkClient
from sprinkler_placement.garden import ObstacleCategory

_PROBE_SPACING_M = 3.0
_MAX_PROBES = 400
_WORKERS = 8
_TIME_LIMIT_S = 180.0
_WIDENING_FACTOR = 1.05


def probe_points(parcel: Polygon, *, spacing_m: float, max_points: int) -> list[Point]:
    """Return a grid of points inside the parcel, at most ``max_points``.

    The grid is widened from ``spacing_m`` until it fits the cap, so a large
    parcel is probed more sparsely rather than not at all.
    """
    min_x, min_y, max_x, max_y = parcel.bounds
    while True:
        grid_x, grid_y = np.meshgrid(
            np.arange(min_x + spacing_m / 2, max_x, spacing_m),
            np.arange(min_y + spacing_m / 2, max_y, spacing_m),
        )
        xs, ys = grid_x.ravel(), grid_y.ravel()
        inside = shapely.contains_xy(parcel, xs, ys)
        points = [Point(x, y) for x, y in zip(xs[inside], ys[inside])]
        if len(points) <= max_points:
            # A parcel narrower than the spacing may fall between grid points.
            return points or [parcel.representative_point()]
        spacing_m *= _WIDENING_FACTOR


class BuildingImporter:
    """Find the buildings on a parcel as imported obstacles."""

    def __init__(
        self,
        client: UldkClient | None = None,
        *,
        spacing_m: float = _PROBE_SPACING_M,
        max_probes: int = _MAX_PROBES,
        workers: int = _WORKERS,
        time_limit_s: float = _TIME_LIMIT_S,
    ) -> None:
        self._client = client if client is not None else UldkClient()
        self._spacing_m = spacing_m
        self._max_probes = max_probes
        self._workers = workers
        self._time_limit_s = time_limit_s

    def fetch(self, parcel: ParcelBoundary) -> BuildingImport:
        """Return the parcel's buildings, clipped to it, with a notice if some may be missing."""
        polygon, srid = parse_wkt(parcel.raw_wkt)
        polygon = reproject(polygon, srid, GARDEN_SRID)
        points = probe_points(polygon, spacing_m=self._spacing_m, max_points=self._max_probes)
        search = _Search(self._client)

        executor = ThreadPoolExecutor(max_workers=self._workers)
        futures = [executor.submit(search.probe, point) for point in points]
        _, unfinished = wait(futures, timeout=self._time_limit_s)
        if unfinished:
            search.fail("the search ran out of time")
        # Probes still waiting must not start; those mid-request are left to finish.
        executor.shutdown(wait=False, cancel_futures=True)

        clipped = (_clip(footprint, polygon) for footprint in search.found())
        return BuildingImport(
            tuple(obstacle for obstacle in clipped if obstacle is not None),
            None if search.failure is None else f"Buildings may be missing: {search.failure}",
        )


class _Search:
    """What the probes have found so far, shared between the worker threads."""

    def __init__(self, client: UldkClient) -> None:
        self._client = client
        self._lock = threading.Lock()
        self._footprints: dict[str, BuildingFootprint] = {}
        self.failure: str | None = None
        self._transformer = Transformer.from_crs(
            f"EPSG:{GARDEN_SRID}", "EPSG:4326", always_xy=True
        )

    def probe(self, point: Point) -> None:
        with self._lock:
            if self.failure is not None or any(
                footprint.polygon.covers(point) for footprint in self._footprints.values()
            ):
                return
        lon, lat = self._transformer.transform(point.x, point.y)
        try:
            footprints = self._client.find_buildings(lon, lat)
        except (UldkRequestError, GeometryParseError) as error:
            self.fail(str(error))
            return
        with self._lock:
            for footprint in footprints:
                self._footprints.setdefault(footprint.building_id, footprint)

    def fail(self, reason: str) -> None:
        with self._lock:
            if self.failure is None:
                self.failure = reason

    def found(self) -> list[BuildingFootprint]:
        with self._lock:
            return list(self._footprints.values())


def _clip(footprint: BuildingFootprint, parcel: Polygon) -> ImportedObstacle | None:
    """Keep the part of a building inside the parcel.

    A building cut into several pieces by a concave parcel keeps its largest
    one, as an obstacle is a single polygon.
    """
    inside = footprint.polygon.intersection(parcel)
    pieces = [
        piece for piece in shapely.get_parts(inside) if isinstance(piece, Polygon) and piece.area > 0
    ]
    if not pieces:
        return None
    outline = max(pieces, key=lambda piece: piece.area)
    return ImportedObstacle(footprint.building_id, ObstacleCategory.BUILDING, outline)
