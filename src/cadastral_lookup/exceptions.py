"""Typed exceptions for the cadastral lookup pipeline.

Every failure mode in the pipeline (geocoding, ULDK lookup, geometry parsing)
raises one of these instead of letting a raw ``requests`` or ``shapely``
exception leak to callers.
"""

from __future__ import annotations

from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from cadastral_lookup.models import ParcelBoundary


class CadastralLookupError(Exception):
    """Base class for all cadastral-lookup errors."""


class GeocodingError(CadastralLookupError):
    """Base class for address-geocoding failures."""


class GeocodeNotFoundError(GeocodingError):
    """Raised when an address has zero geocode matches."""


class GeocodingRequestError(GeocodingError):
    """Raised when the GUGIK geocoding request fails at the network level."""


class UldkError(CadastralLookupError):
    """Base class for ULDK parcel-lookup failures."""


class ParcelNotFoundError(UldkError):
    """Raised when a point falls outside any cadastral parcel."""


class AmbiguousParcelError(UldkError):
    """Raised when a point matches more than one candidate parcel.

    All candidate parcels are attached so the caller can disambiguate instead
    of one being silently picked.
    """

    def __init__(self, message: str, candidates: tuple["ParcelBoundary", ...]) -> None:
        super().__init__(message)
        self.candidates = candidates


class UldkRequestError(UldkError):
    """Raised when the ULDK request fails at the network level."""


class GeometryParseError(CadastralLookupError):
    """Raised when WKT/EWKT from ULDK cannot be parsed into a polygon."""
