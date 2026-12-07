"""A lookup that answers from a table instead of GUGiK, for route tests."""

from __future__ import annotations

from collections.abc import Callable
from datetime import UTC, datetime

from shapely.geometry import box

from cadastral_lookup.models import AerialOutcome, AerialPhoto, UtilityMap, UtilityOutcome
from planner_api.lookup import FoundBuildings, FoundParcel
from sprinkler_placement.garden import Garden, Obstacle, ObstacleCategory

# A 30 m × 20 m parcel in EPSG:2180 with one imported house, found in two stages.
HOUSE = Obstacle(box(500_010, 300_005, 500_018, 300_013), ObstacleCategory.BUILDING, "B1")
GARDEN = Garden(parcel=box(500_000, 300_000, 500_030, 300_020), crs="EPSG:2180", lookup_id=1)
FOUND = FoundParcel("Czernica, ulica Kolejowa 3", GARDEN)
BUILDINGS = FoundBuildings((HOUSE,), None)
PIPES_PNG = b"PNG fake water pipes"
SNAPSHOT = UtilityMap(
    UtilityOutcome.FOUND,
    datetime(2026, 10, 6, 9, 0, tzinfo=UTC),
    (50.0, 17.0, 50.001, 17.002),
    {"water": PIPES_PNG},
)
AERIAL_JPEG = b"JPEG fake aerial photo"
AERIAL_PHOTO = AerialPhoto(
    AerialOutcome.FOUND,
    datetime(2026, 10, 7, 9, 0, tzinfo=UTC),
    (50.0, 17.0, 50.001, 17.002),
    AERIAL_JPEG,
)


class FakeLookup:
    """Answer each stage from a table, or raise the error given for the address.

    The stages run separately, as the routes call them. ``while_importing``,
    when set, runs inside the building stage, before it answers: a test uses
    it to do something else mid-search.
    """

    def __init__(
        self,
        parcels: dict[str, FoundParcel | Exception] | None = None,
        buildings: dict[int, FoundBuildings] | None = None,
        utility_maps: dict[int, UtilityMap] | None = None,
        aerial_photos: dict[int, AerialPhoto] | None = None,
    ) -> None:
        self._parcels: dict[str, FoundParcel | Exception] = (
            {"Czernica, Kolejowa 3": FOUND} if parcels is None else parcels
        )
        self._buildings = {1: BUILDINGS} if buildings is None else buildings
        self._utility_maps = {1: SNAPSHOT} if utility_maps is None else utility_maps
        self._aerial_photos = {1: AERIAL_PHOTO} if aerial_photos is None else aerial_photos
        self.recorded: dict[int, UtilityMap] = {}
        self.recorded_photos: dict[int, AerialPhoto] = {}
        self.while_importing: Callable[[], None] | None = None
        self.calls: list[str] = []
        self.building_calls: list[int] = []
        self.utility_calls: list[int] = []
        self.utility_failure: Exception | None = None
        self.aerial_calls: list[int] = []
        self.aerial_failure: Exception | None = None

    def find_parcel(self, address: str) -> FoundParcel:
        self.calls.append(address)
        answer = self._parcels[address]
        if isinstance(answer, Exception):
            raise answer
        return answer

    def find_buildings(self, lookup_id: int) -> FoundBuildings:
        self.building_calls.append(lookup_id)
        if self.while_importing is not None:
            self.while_importing()
        return self._buildings.get(lookup_id, FoundBuildings((), None))

    def find_utility_map(self, lookup_id: int) -> None:
        self.utility_calls.append(lookup_id)
        if self.utility_failure is not None:
            raise self.utility_failure
        if lookup_id in self._utility_maps:
            self.recorded[lookup_id] = self._utility_maps[lookup_id]

    def get_utility_map(self, lookup_id: int) -> UtilityMap | None:
        return self.recorded.get(lookup_id)

    def find_aerial_photo(self, lookup_id: int) -> None:
        self.aerial_calls.append(lookup_id)
        if self.aerial_failure is not None:
            raise self.aerial_failure
        if lookup_id in self._aerial_photos:
            self.recorded_photos[lookup_id] = self._aerial_photos[lookup_id]

    def get_aerial_photo(self, lookup_id: int) -> AerialPhoto | None:
        return self.recorded_photos.get(lookup_id)
