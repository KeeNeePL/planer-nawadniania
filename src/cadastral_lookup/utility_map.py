"""The utility map: a look-only snapshot of mapped underground networks.

KIUT (Krajowa Integracja Uzbrojenia Terenu) serves the networks only as WMS
images, so the snapshot is a set of PNGs, one per network type, clipped to the
parcel. It is never turned into obstacles or warnings.
"""

from __future__ import annotations

import io
import math
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime

import numpy as np
import requests
from PIL import Image, ImageDraw
from pyproj import Transformer
from shapely.geometry import Polygon
from shapely.ops import transform

from cadastral_lookup.models import ParcelBoundary, UtilityMap, UtilityOutcome

_BASE_URL = "https://integracja.gugik.gov.pl/cgi-bin/KrajowaIntegracjaUzbrojeniaTerenu"
_USER_AGENT = "watering-optimization-cadastral-lookup/0.1"
_DEFAULT_TIMEOUT_S = 15.0

# Network layers in display order, each with the type name shown to the user.
_NETWORK_LAYERS = {
    "przewod_wodociagowy": "water",
    "przewod_kanalizacyjny": "sewer",
    "przewod_elektroenergetyczny": "power",
    "przewod_gazowy": "gas",
    "przewod_cieplowniczy": "heating",
    "przewod_telekomunikacyjny": "telecom",
    "przewod_specjalny": "special",
    "przewod_niezidentyfikowany": "unidentified",
    "przewod_urzadzenia": "equipment",
}
_COVERAGE_LAYER = "gesut"

# The service draws the network layers only at about 1:1000 or closer, and the
# coverage layer only at about 1:50 000 or wider (from its capabilities).
_NETWORK_GROUND_RESOLUTION_M = 0.05
_NETWORK_MAX_RESOLUTION = 0.25  # map units per pixel: about 1:890
_MAX_IMAGE_PIXELS = 2048
_COVERAGE_RESOLUTION = 20.0  # map units per pixel: about 1:71 000
_COVERAGE_SAMPLE_PIXELS = 65  # odd, so one pixel is centred on the sample point

_TO_WEB_MERCATOR = Transformer.from_crs("EPSG:4326", "EPSG:3857", always_xy=True)
_FROM_WEB_MERCATOR = Transformer.from_crs("EPSG:3857", "EPSG:4326", always_xy=True)


class _Unavailable(Exception):
    """The service did not give a usable image."""


class UtilityMapClient:
    """Takes utility-map snapshots from KIUT's WMS."""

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

    def fetch(self, parcel: ParcelBoundary) -> UtilityMap:
        """Snapshot the networks under a parcel; a failure is an outcome, not an error."""
        retrieved_at = self._now()
        try:
            return self._snapshot(parcel.polygon, retrieved_at)
        except _Unavailable:
            return UtilityMap(UtilityOutcome.UNAVAILABLE, retrieved_at)

    def _snapshot(self, wgs84_parcel: Polygon, retrieved_at: datetime) -> UtilityMap:
        parcel = transform(_TO_WEB_MERCATOR.transform, wgs84_parcel)
        if not self._is_covered(parcel):
            return UtilityMap(UtilityOutcome.NOT_COVERED, retrieved_at)

        minx, miny, maxx, maxy = parcel.bounds
        latitude = math.radians(wgs84_parcel.centroid.y)
        resolution = _NETWORK_GROUND_RESOLUTION_M / math.cos(latitude)
        resolution = max(resolution, max(maxx - minx, maxy - miny) / _MAX_IMAGE_PIXELS)
        if resolution > _NETWORK_MAX_RESOLUTION:
            raise _Unavailable("parcel too large to draw at network scale")
        width = math.ceil((maxx - minx) / resolution)
        height = math.ceil((maxy - miny) / resolution)
        bbox = (minx, maxy - height * resolution, minx + width * resolution, maxy)

        mask = _parcel_mask(parcel, bbox, width, height)
        layers = {}
        with ThreadPoolExecutor(max_workers=len(_NETWORK_LAYERS)) as pool:
            images = list(
                pool.map(lambda layer: self._get_map(layer, bbox, width, height), _NETWORK_LAYERS)
            )
        for network_type, image in zip(_NETWORK_LAYERS.values(), images):
            clipped = _clip(image, mask)
            if clipped is not None:
                layers[network_type] = clipped

        west, south = _FROM_WEB_MERCATOR.transform(bbox[0], bbox[1])
        east, north = _FROM_WEB_MERCATOR.transform(bbox[2], bbox[3])
        outcome = UtilityOutcome.FOUND if layers else UtilityOutcome.NONE_MAPPED
        return UtilityMap(outcome, retrieved_at, (south, west, north, east), layers)

    def _is_covered(self, parcel: Polygon) -> bool:
        """Whether KIUT's coverage layer is drawn at the parcel."""
        point = parcel.representative_point()
        half = _COVERAGE_SAMPLE_PIXELS * _COVERAGE_RESOLUTION / 2
        bbox = (point.x - half, point.y - half, point.x + half, point.y + half)
        size = _COVERAGE_SAMPLE_PIXELS
        image = self._get_map(_COVERAGE_LAYER, bbox, size, size)
        return image.getpixel((size // 2, size // 2))[3] > 0  # type: ignore[index]

    def _get_map(
        self, layer: str, bbox: tuple[float, float, float, float], width: int, height: int
    ) -> Image.Image:
        params = {
            "SERVICE": "WMS",
            "VERSION": "1.3.0",
            "REQUEST": "GetMap",
            "LAYERS": layer,
            "STYLES": "",
            "CRS": "EPSG:3857",
            "BBOX": ",".join(str(value) for value in bbox),
            "WIDTH": str(width),
            "HEIGHT": str(height),
            "FORMAT": "image/png",
            "TRANSPARENT": "TRUE",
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
                raise _Unavailable(f"{layer}: service answered with a non-image response")
            return Image.open(io.BytesIO(response.content)).convert("RGBA")
        except (requests.RequestException, OSError) as error:
            raise _Unavailable(f"{layer}: {error}") from error


def _parcel_mask(
    parcel: Polygon, bbox: tuple[float, float, float, float], width: int, height: int
) -> np.ndarray:
    """A boolean image that is true on the pixels inside the parcel."""
    minx, _, _, maxy = bbox
    resolution = (bbox[2] - minx) / width

    def pixels(ring: object) -> list[tuple[float, float]]:
        return [((x - minx) / resolution, (maxy - y) / resolution) for x, y in ring.coords]  # type: ignore[attr-defined]

    mask = Image.new("L", (width, height), 0)
    draw = ImageDraw.Draw(mask)
    draw.polygon(pixels(parcel.exterior), fill=255)
    for hole in parcel.interiors:
        draw.polygon(pixels(hole), fill=0)
    return np.asarray(mask) > 0


def _clip(image: Image.Image, mask: np.ndarray) -> bytes | None:
    """The image with everything outside the parcel transparent, or None if nothing is left."""
    pixels = np.array(image)
    pixels[..., 3] = np.where(mask, pixels[..., 3], 0)
    if not pixels[..., 3].any():
        return None
    buffer = io.BytesIO()
    Image.fromarray(pixels, "RGBA").save(buffer, format="PNG")
    return buffer.getvalue()
