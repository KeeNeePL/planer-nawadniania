"""The aerial photo: a look-only snapshot of GUGiK's orthophoto around a parcel.

One ``GetMap`` request for the parcel's bounding box plus a margin, kept as a JPEG.
It is never masked to the parcel: the neighbours help the user find their way.
"""

from __future__ import annotations

import io
import math
from collections.abc import Callable
from datetime import UTC, datetime

import requests
from PIL import Image

from cadastral_lookup.models import AerialOutcome, AerialPhoto, ParcelBoundary

_BASE_URL = "https://mapy.geoportal.gov.pl/wss/service/PZGIK/ORTO/WMS/HighResolution"
_USER_AGENT = "watering-optimization-cadastral-lookup/0.1"
# One 4096 px image took about 8 s; the service refuses sides over 4096 px.
_DEFAULT_TIMEOUT_S = 60.0

MARGIN_M = 15.0
MAX_IMAGE_PIXELS = 4096
# The finest photo is about 2.5 cm per pixel; asking for finer only enlarges the file.
_FINEST_PIXEL_M = 0.025
_METRES_PER_DEGREE = 111_320.0


class _Unavailable(Exception):
    """The service did not give a usable image."""


def request_extent(parcel: ParcelBoundary) -> tuple[tuple[float, float, float, float], tuple[int, int]]:
    """The photo's extent and size: ``((west, south, east, north), (width, height))``.

    The extent is the parcel's bounding box plus ``MARGIN_M`` on every side, in
    degrees; the longer side gets as many pixels as the service allows, down to
    the photo's own resolution.
    """
    west, south, east, north = parcel.polygon.bounds
    latitude = math.radians(parcel.polygon.centroid.y)
    lon_per_metre = 1 / (_METRES_PER_DEGREE * math.cos(latitude))
    lat_per_metre = 1 / _METRES_PER_DEGREE
    west -= MARGIN_M * lon_per_metre
    east += MARGIN_M * lon_per_metre
    south -= MARGIN_M * lat_per_metre
    north += MARGIN_M * lat_per_metre

    width_m = (east - west) / lon_per_metre
    height_m = (north - south) / lat_per_metre
    longer_px = min(MAX_IMAGE_PIXELS, math.ceil(max(width_m, height_m) / _FINEST_PIXEL_M))
    scale = longer_px / max(width_m, height_m)
    size = (max(1, round(width_m * scale)), max(1, round(height_m * scale)))
    return (west, south, east, north), size


class AerialPhotoClient:
    """Takes aerial-photo snapshots from GUGiK's orthophoto WMS."""

    def __init__(
        self,
        *,
        base_url: str = _BASE_URL,
        timeout_s: float = _DEFAULT_TIMEOUT_S,
        now: Callable[[], datetime] = lambda: datetime.now(UTC),
    ) -> None:
        self._base_url = base_url
        self._timeout_s = timeout_s
        self._now = now

    def fetch(self, parcel: ParcelBoundary) -> AerialPhoto:
        """Snapshot the photo around a parcel; a failure is an outcome, not an error."""
        retrieved_at = self._now()
        (west, south, east, north), (width, height) = request_extent(parcel)
        try:
            image = self._get_map((west, south, east, north), width, height)
        except _Unavailable:
            return AerialPhoto(AerialOutcome.UNAVAILABLE, retrieved_at)
        return AerialPhoto(AerialOutcome.FOUND, retrieved_at, (south, west, north, east), image)

    def _get_map(self, bbox: tuple[float, float, float, float], width: int, height: int) -> bytes:
        params = {
            "SERVICE": "WMS",
            "VERSION": "1.1.1",
            "REQUEST": "GetMap",
            "LAYERS": "Raster",
            "STYLES": "",
            "SRS": "EPSG:4326",
            "BBOX": ",".join(f"{value:.8f}" for value in bbox),
            "WIDTH": str(width),
            "HEIGHT": str(height),
            "FORMAT": "image/jpeg",
        }
        try:
            response = requests.get(
                self._base_url,
                params=params,
                headers={"User-Agent": _USER_AGENT},
                timeout=self._timeout_s,
            )
            response.raise_for_status()
            if not response.headers.get("Content-Type", "").startswith("image/"):
                raise _Unavailable("service answered with a non-image response")
            Image.open(io.BytesIO(response.content)).verify()
            return response.content
        except (requests.RequestException, OSError) as error:
            raise _Unavailable(str(error)) from error
