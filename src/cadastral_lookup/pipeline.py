"""Orchestrates geocoder → ULDK client → geometry parsing.

Composes the pieces so callers and tests don't have to hand-wire the
dependencies themselves.
"""

from __future__ import annotations

from datetime import UTC, datetime

from cadastral_lookup.buildings import BuildingImporter
from cadastral_lookup.geocoding import GugikGeocoder
from cadastral_lookup.aerial_photo import AerialPhotoClient
from cadastral_lookup.models import AerialPhoto, BuildingImport, ParcelBoundary, ParcelLookup, UtilityMap
from cadastral_lookup.uldk_client import UldkClient
from cadastral_lookup.utility_map import UtilityMapClient


def find_parcel(
    address: str,
    *,
    geocoder: GugikGeocoder | None = None,
    uldk_client: UldkClient | None = None,
) -> ParcelLookup:
    """Resolve a free-text address to its parcel, keeping where it matched.

    The lookup carries no utility map and no buildings yet: each is a stage of
    its own.
    """
    geocoder = geocoder if geocoder is not None else GugikGeocoder()
    uldk_client = uldk_client if uldk_client is not None else UldkClient()
    geocode_result = geocoder.geocode(address)
    parcel = uldk_client.find_parcel(geocode_result.lon, geocode_result.lat)
    return ParcelLookup(
        address=address,
        geocode=geocode_result,
        parcel=parcel,
        retrieved_at=datetime.now(UTC),
    )


def import_buildings(
    parcel: ParcelBoundary,
    *,
    uldk_client: UldkClient | None = None,
    building_importer: BuildingImporter | None = None,
) -> BuildingImport:
    """Import the buildings on a parcel; a failure becomes a notice."""
    if building_importer is None:
        building_importer = BuildingImporter(uldk_client if uldk_client is not None else UldkClient())
    return building_importer.fetch(parcel)


def fetch_utility_map(
    parcel: ParcelBoundary, *, utility_client: UtilityMapClient | None = None
) -> UtilityMap:
    """Snapshot the parcel's utility map; a failure becomes an unavailable map."""
    utility_client = utility_client if utility_client is not None else UtilityMapClient()
    return utility_client.fetch(parcel)


def fetch_aerial_photo(
    parcel: ParcelBoundary, *, aerial_client: AerialPhotoClient | None = None
) -> AerialPhoto:
    """Snapshot the aerial photo around the parcel; a failure becomes an unavailable photo."""
    aerial_client = aerial_client if aerial_client is not None else AerialPhotoClient()
    return aerial_client.fetch(parcel)
