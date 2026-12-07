"""HTTP client for ULDK (Uniwersalny Lokalizator Działek Katastralnych).

Response format, confirmed against the live service: a status line ("0" on
success, otherwise "-1 brak wyników" style text), followed by one
"<id>|<EWKT>" line per matching parcel.
"""

from __future__ import annotations

import requests

from cadastral_lookup.exceptions import (
    AmbiguousParcelError,
    GeometryParseError,
    ParcelNotFoundError,
    UldkRequestError,
)
from cadastral_lookup.garden import GARDEN_SRID
from cadastral_lookup.geometry import parse_wkt, reproject
from cadastral_lookup.models import BuildingFootprint, ParcelBoundary

_BASE_URL = "https://uldk.gugik.gov.pl/"
_USER_AGENT = "watering-optimization-cadastral-lookup/0.1"
_DEFAULT_TIMEOUT_S = 10.0
_SUCCESS_STATUS = "0"


class UldkClient:
    """Look up the cadastral parcel at a point via ULDK's ``GetParcelByXY``."""

    def __init__(
        self, *, base_url: str = _BASE_URL, timeout_s: float = _DEFAULT_TIMEOUT_S
    ) -> None:
        self._base_url = base_url
        self._timeout_s = timeout_s

    def find_parcel(self, lon: float, lat: float, *, srid: int = 4326) -> ParcelBoundary:
        """Return the parcel at a point, raising if none or several are found."""
        return self._parse_response(self._get("GetParcelByXY", lon, lat, srid))

    def find_buildings(
        self, lon: float, lat: float, *, srid: int = 4326
    ) -> tuple[BuildingFootprint, ...]:
        """Return the buildings at a point, in EPSG:2180; none is not an error."""
        text = self._get("GetBuildingByXY", lon, lat, srid)
        lines = [line for line in text.strip().splitlines() if line.strip()]
        if not lines or lines[0].strip() != _SUCCESS_STATUS:
            return ()
        return tuple(self._parse_building(row) for row in lines[1:])

    def _get(self, request: str, lon: float, lat: float, srid: int) -> str:
        params = {
            "request": request,
            "xy": f"{lon},{lat},{srid}",
            "result": "id,geom_wkt",
        }
        try:
            response = requests.get(
                self._base_url,
                params=params,
                headers={"User-Agent": _USER_AGENT},
                timeout=self._timeout_s,
            )
            response.raise_for_status()
        except requests.RequestException as error:
            raise UldkRequestError(f"ULDK request failed: {error}") from error
        return response.text

    @staticmethod
    def _parse_building(row: str) -> BuildingFootprint:
        building_id, separator, raw_wkt = row.partition("|")
        if not separator or not building_id or not raw_wkt:
            raise GeometryParseError(f"malformed ULDK row: {row!r}")
        polygon, source_srid = parse_wkt(raw_wkt)
        return BuildingFootprint(building_id, reproject(polygon, source_srid, GARDEN_SRID))

    def _parse_response(self, text: str) -> ParcelBoundary:
        lines = [line for line in text.strip().splitlines() if line.strip()]
        if not lines or lines[0].strip() != _SUCCESS_STATUS:
            raise ParcelNotFoundError(f"no parcel found for point: {text.strip()!r}")

        candidates = tuple(self._parse_row(row) for row in lines[1:])
        if not candidates:
            raise ParcelNotFoundError("ULDK reported success but returned no parcel rows")
        if len(candidates) > 1:
            raise AmbiguousParcelError(
                f"point matches {len(candidates)} parcels", candidates
            )
        return candidates[0]

    @staticmethod
    def _parse_row(row: str) -> ParcelBoundary:
        parcel_id, separator, raw_wkt = row.partition("|")
        if not separator or not parcel_id or not raw_wkt:
            raise GeometryParseError(f"malformed ULDK row: {row!r}")
        polygon, source_srid = parse_wkt(raw_wkt)
        return ParcelBoundary(
            parcel_id=parcel_id,
            polygon=reproject(polygon, source_srid),
            source_srid=source_srid,
            raw_wkt=raw_wkt,
        )
