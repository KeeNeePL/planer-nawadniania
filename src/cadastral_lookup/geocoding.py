"""Client for GUGIK's UUG (Uniwersalna Usługa Geokodowania) address geocoder.

Response format, confirmed against the live service: JSON with a
``results`` mapping of rank -> match (``null``/empty when nothing matched),
each match carrying ``x``/``y`` (in whatever ``srid`` was requested) and an
``accuracy`` score.
"""

from __future__ import annotations

import logging
from typing import Any

import requests

from cadastral_lookup.exceptions import GeocodeNotFoundError, GeocodingRequestError
from cadastral_lookup.models import GeocodeResult

_BASE_URL = "https://services.gugik.gov.pl/uug/"
_USER_AGENT = "watering-optimization-cadastral-lookup/0.1"
_DEFAULT_TIMEOUT_S = 10.0
_TARGET_SRID = 4326

_logger = logging.getLogger(__name__)


class GugikGeocoder:
    """Resolve free-text Polish addresses to points via GUGIK's UUG service."""

    def __init__(
        self, *, base_url: str = _BASE_URL, timeout_s: float = _DEFAULT_TIMEOUT_S
    ) -> None:
        self._base_url = base_url
        self._timeout_s = timeout_s

    def geocode(self, address: str) -> GeocodeResult:
        """Return the highest-confidence match for a free-text address."""
        params: dict[str, str | int] = {"request": "GetAddress", "address": address, "srid": _TARGET_SRID}
        try:
            response = requests.get(
                self._base_url,
                params=params,
                headers={"User-Agent": _USER_AGENT},
                timeout=self._timeout_s,
            )
            response.raise_for_status()
            payload: dict[str, Any] = response.json()
        except requests.RequestException as error:
            raise GeocodingRequestError(f"GUGIK geocoding request failed: {error}") from error
        except ValueError as error:
            raise GeocodingRequestError(f"GUGIK returned a non-JSON response: {error}") from error

        results: dict[str, Any] = payload.get("results") or {}
        if not results:
            raise GeocodeNotFoundError(f"no geocode match for address: {address!r}")
        if len(results) > 1:
            _logger.info(
                "multiple geocode matches for %r (%d candidates); using highest-confidence result",
                address,
                len(results),
            )

        best = max(results.values(), key=lambda match: float(match["accuracy"]))
        return GeocodeResult(
            lat=float(best["y"]),
            lon=float(best["x"]),
            source="gugik-uug",
            accuracy=float(best["accuracy"]),
            matched_address=self._format_address(best),
        )

    @staticmethod
    def _format_address(match: dict[str, Any]) -> str:
        parts = [match.get("city"), match.get("street"), match.get("number")]
        return ", ".join(str(part) for part in parts if part)
