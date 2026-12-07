from datetime import UTC, datetime

from shapely.geometry import Polygon

from cadastral_lookup.models import (
    AerialOutcome,
    AerialPhoto,
    BuildingImport,
    GeocodeResult,
    ImportedObstacle,
    ParcelBoundary,
    UtilityMap,
    UtilityOutcome,
)
from sprinkler_placement.garden import ObstacleCategory
from cadastral_lookup.pipeline import (
    fetch_aerial_photo,
    fetch_utility_map,
    find_parcel,
    import_buildings,
)

_RESULT = GeocodeResult(
    lat=52.2297,
    lon=21.0122,
    source="fake",
    accuracy=1.0,
    matched_address="Warszawa, Testowa 1",
)
_PARCEL = ParcelBoundary(
    parcel_id="123_4.5.6/7",
    polygon=Polygon([(0, 0), (1, 0), (1, 1), (0, 1)]),
    source_srid=4326,
    raw_wkt="POLYGON((0 0,1 0,1 1,0 1,0 0))",
)


class _FakeGeocoder:
    def __init__(self, result: GeocodeResult) -> None:
        self._result = result
        self.calls: list[str] = []

    def geocode(self, address: str) -> GeocodeResult:
        self.calls.append(address)
        return self._result


class _FakeUldkClient:
    def __init__(self, parcel: ParcelBoundary) -> None:
        self._parcel = parcel
        self.calls: list[tuple[float, float]] = []

    def find_parcel(self, lon: float, lat: float, *, srid: int = 4326) -> ParcelBoundary:
        self.calls.append((lon, lat))
        return self._parcel


_UTILITY_MAP = UtilityMap(UtilityOutcome.NOT_COVERED, datetime(2026, 10, 1, tzinfo=UTC))


class _FakeUtilityClient:
    def __init__(self, utility_map: UtilityMap = _UTILITY_MAP) -> None:
        self._utility_map = utility_map
        self.calls: list[ParcelBoundary] = []

    def fetch(self, parcel: ParcelBoundary) -> UtilityMap:
        self.calls.append(parcel)
        return self._utility_map


_HOUSE = ImportedObstacle(
    "123_4.5.6/7_BUD", ObstacleCategory.BUILDING, Polygon([(0.2, 0.2), (0.6, 0.2), (0.6, 0.6)])
)


class _FakeBuildingImporter:
    def __init__(self, result: BuildingImport = BuildingImport()) -> None:
        self._result = result
        self.calls: list[ParcelBoundary] = []

    def fetch(self, parcel: ParcelBoundary) -> BuildingImport:
        self.calls.append(parcel)
        return self._result


_AERIAL_PHOTO = AerialPhoto(AerialOutcome.UNAVAILABLE, datetime(2026, 10, 7, tzinfo=UTC))


class _FakeAerialClient:
    def __init__(self) -> None:
        self.calls: list[ParcelBoundary] = []

    def fetch(self, parcel: ParcelBoundary) -> AerialPhoto:
        self.calls.append(parcel)
        return _AERIAL_PHOTO


class TestFindParcel:
    def test_wires_the_geocoded_point_into_the_uldk_lookup(self) -> None:
        geocoder = _FakeGeocoder(_RESULT)
        uldk_client = _FakeUldkClient(_PARCEL)

        lookup = find_parcel("warszawa testowa 1", geocoder=geocoder, uldk_client=uldk_client)

        assert lookup.address == "warszawa testowa 1"
        assert lookup.geocode is _RESULT
        assert lookup.parcel is _PARCEL
        assert lookup.retrieved_at.tzinfo is not None
        assert lookup.utility_map is None
        assert lookup.buildings is None
        assert geocoder.calls == ["warszawa testowa 1"]
        assert uldk_client.calls == [(_RESULT.lon, _RESULT.lat)]

class TestStagesAfterTheParcel:
    def test_each_stage_returns_the_snapshot_its_client_took_of_the_parcel(self) -> None:
        result = BuildingImport(obstacles=(_HOUSE,))
        importer = _FakeBuildingImporter(result)
        utility_client = _FakeUtilityClient()
        aerial_client = _FakeAerialClient()

        assert import_buildings(_PARCEL, building_importer=importer) is result
        assert fetch_utility_map(_PARCEL, utility_client=utility_client) is _UTILITY_MAP
        assert fetch_aerial_photo(_PARCEL, aerial_client=aerial_client) is _AERIAL_PHOTO
        assert importer.calls == utility_client.calls == aerial_client.calls == [_PARCEL]
