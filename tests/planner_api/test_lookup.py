from datetime import UTC, datetime
from pathlib import Path

import pytest
from shapely.geometry import Polygon

import planner_api.lookup as lookup_module
from cadastral_lookup.lookups import LookupDatabase
from cadastral_lookup.models import (
    AerialOutcome,
    AerialPhoto,
    BuildingImport,
    GeocodeResult,
    ImportedObstacle,
    ParcelBoundary,
    ParcelLookup,
    UtilityMap,
    UtilityOutcome,
)
from planner_api.lookup import CadastralLookup
from sprinkler_placement.garden import ObstacleCategory


def test_records_the_parcel_then_the_imports_and_the_snapshots_of_one_lookup_without_network(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    parcel = ParcelBoundary(
        parcel_id="123_4.5.6/7",
        polygon=Polygon([(0, 0), (1, 0), (1, 1), (0, 1)]),
        source_srid=4326,
        raw_wkt="POLYGON((0 0,1 0,1 1,0 1,0 0))",
    )
    geocode = GeocodeResult(52.0, 21.0, "fake", 1.0, "Warszawa, Testowa 1")
    house = ImportedObstacle(
        "123_4.5.6/7_BUD", ObstacleCategory.BUILDING, Polygon([(0.2, 0.2), (0.6, 0.2), (0.6, 0.6)])
    )
    utility_map = UtilityMap(UtilityOutcome.NOT_COVERED, datetime(2026, 10, 1, tzinfo=UTC))
    photo = AerialPhoto(AerialOutcome.FOUND, datetime(2026, 10, 7, tzinfo=UTC), (0.0, 0.0, 1.0, 1.0), b"jpeg")
    monkeypatch.setattr(
        lookup_module,
        "find_parcel",
        lambda address: ParcelLookup(address, geocode, parcel, datetime.now(UTC)),
    )
    monkeypatch.setattr(lookup_module, "fetch_utility_map", lambda p: utility_map)
    monkeypatch.setattr(lookup_module, "fetch_aerial_photo", lambda p: photo)
    monkeypatch.setattr(
        lookup_module, "import_buildings", lambda p: BuildingImport(obstacles=(house,))
    )
    database = LookupDatabase(tmp_path / "lookups.db")
    lookup = CadastralLookup(database)

    found = lookup.find_parcel("Testowa 1")
    lookup_id = found.garden.lookup_id
    assert lookup_id is not None

    buildings = lookup.find_buildings(lookup_id)

    assert [o.source_id for o in buildings.obstacles] == ["123_4.5.6/7_BUD"]
    assert database.get_parcel(lookup_id).parcel_id == "123_4.5.6/7"
    assert (database.get_utility_map(lookup_id), lookup.get_aerial_photo(lookup_id)) == (None, None)

    lookup.find_utility_map(lookup_id)
    lookup.find_aerial_photo(lookup_id)

    assert lookup.get_utility_map(lookup_id) == utility_map
    assert lookup.get_aerial_photo(lookup_id) == photo
