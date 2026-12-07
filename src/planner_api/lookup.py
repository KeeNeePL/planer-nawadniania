"""Turning a typed address into the garden a new plan starts from, in stages.

The parcel comes first, so the user sees it at once. The buildings (which may
take minutes), the utility-map snapshot and the aerial-photo snapshot
follow as stages of their own, which run at the same time. The routes depend on ``AddressLookup`` only, so tests answer from a
table while the server runs the cadastral lookup, which records its provenance
in the lookup database.
"""

from __future__ import annotations

from dataclasses import dataclass, replace
from typing import Protocol

from cadastral_lookup.garden import garden_from_parcel, obstacles_from_import
from cadastral_lookup.lookups import LookupDatabase
from cadastral_lookup.models import AerialPhoto, UtilityMap
from cadastral_lookup.pipeline import fetch_aerial_photo, fetch_utility_map, find_parcel, import_buildings
from sprinkler_placement.garden import Garden, Obstacle


@dataclass(frozen=True, slots=True)
class FoundParcel:
    """An address as matched, and its parcel as a garden with no obstacles yet."""

    matched_address: str
    garden: Garden


@dataclass(frozen=True, slots=True)
class FoundBuildings:
    """The buildings imported onto a parcel, and why some may be missing."""

    obstacles: tuple[Obstacle, ...]
    notice: str | None


class AddressLookup(Protocol):
    def find_parcel(self, address: str) -> FoundParcel:
        """Find the parcel at an address, raising ``CadastralLookupError`` when there is none.

        The garden carries the id of the recorded lookup.
        """
        ...

    def find_buildings(self, lookup_id: int) -> FoundBuildings:
        """Import the buildings of a recorded lookup's parcel. Failures become a notice."""
        ...

    def find_utility_map(self, lookup_id: int) -> None:
        """Snapshot the utility map of a recorded lookup's parcel and record it.

        Failures become an unavailable snapshot.
        """
        ...

    def get_utility_map(self, lookup_id: int) -> UtilityMap | None:
        """Return a lookup's recorded snapshot, or None when none was taken."""
        ...

    def find_aerial_photo(self, lookup_id: int) -> None:
        """Snapshot the aerial photo around a recorded lookup's parcel and record it.

        Failures become an unavailable snapshot.
        """
        ...

    def get_aerial_photo(self, lookup_id: int) -> AerialPhoto | None:
        """Return a lookup's recorded photo, or None when none was taken."""
        ...


class CadastralLookup:
    """Look an address up in GUGiK's services and record the lookup."""

    def __init__(self, database: LookupDatabase) -> None:
        self._database = database

    def find_parcel(self, address: str) -> FoundParcel:
        lookup = find_parcel(address)
        garden = garden_from_parcel(lookup.parcel)
        # Built first, so a parcel that cannot become a garden is never recorded.
        garden = replace(garden, lookup_id=self._database.record(lookup))
        return FoundParcel(lookup.geocode.matched_address, garden)

    def find_buildings(self, lookup_id: int) -> FoundBuildings:
        buildings = import_buildings(self._database.get_parcel(lookup_id))
        self._database.record_buildings(lookup_id, buildings)
        return FoundBuildings(obstacles_from_import(buildings), buildings.notice)

    def find_utility_map(self, lookup_id: int) -> None:
        self._database.record_utility_map(
            lookup_id, fetch_utility_map(self._database.get_parcel(lookup_id))
        )

    def get_utility_map(self, lookup_id: int) -> UtilityMap | None:
        return self._database.get_utility_map(lookup_id)

    def find_aerial_photo(self, lookup_id: int) -> None:
        self._database.record_aerial_photo(
            lookup_id, fetch_aerial_photo(self._database.get_parcel(lookup_id))
        )

    def get_aerial_photo(self, lookup_id: int) -> AerialPhoto | None:
        return self._database.get_aerial_photo(lookup_id)
