import sqlite3
from contextlib import closing
from dataclasses import replace
from datetime import UTC, datetime
from pathlib import Path

import pytest
from shapely.geometry import Polygon

from cadastral_lookup.lookups import LookupDatabase
from cadastral_lookup.models import (
    AerialOutcome,
    AerialPhoto,
    BuildingImport,
    ImportedObstacle,
    GeocodeResult,
    ParcelBoundary,
    ParcelLookup,
    UtilityMap,
    UtilityOutcome,
)
from sprinkler_placement.garden import ObstacleCategory

_WKT = "SRID=2180;POLYGON((0 0,20 0,20 30,0 30,0 0))"
_LOOKUP = ParcelLookup(
    address="warszawa kubickiego 9",
    geocode=GeocodeResult(
        lat=52.17, lon=21.07, source="fake", accuracy=1.0,
        matched_address="Warszawa, ulica Jakuba Kubickiego 9",
    ),
    parcel=ParcelBoundary(
        parcel_id="146501_8.0101.1/2",
        polygon=Polygon([(0, 0), (1, 0), (1, 1)]),
        source_srid=2180,
        raw_wkt=_WKT,
    ),
    retrieved_at=datetime(2026, 9, 25, 10, 30, tzinfo=UTC),
)


_LEGACY_SCHEMA = (
    "CREATE TABLE parcel_lookups (id INTEGER PRIMARY KEY AUTOINCREMENT,"
    " address TEXT NOT NULL, matched_address TEXT NOT NULL,"
    " parcel_id TEXT NOT NULL, parcel_wkt TEXT NOT NULL,"
    " retrieved_at TEXT NOT NULL, attribution TEXT NOT NULL)"
)
_FOUND_MAP = UtilityMap(
    outcome=UtilityOutcome.FOUND,
    retrieved_at=datetime(2026, 10, 1, 9, 0, tzinfo=UTC),
    bounds=(52.1, 21.0, 52.2, 21.1),
    layers={"water": b"png-water", "sewer": b"png-sewer"},
)
_FOUND_PHOTO = AerialPhoto(
    AerialOutcome.FOUND,
    datetime(2026, 10, 7, 9, 0, tzinfo=UTC),
    (52.1, 21.0, 52.2, 21.1),
    b"jpeg bytes",
)
_HOUSE = ImportedObstacle(
    "BUD1",
    ObstacleCategory.BUILDING,
    Polygon([(641755.123456789012, 480345.1), (641760.3333333333, 480345.1), (641760.3, 480350.7)]),
)


class TestLookupDatabase:
    def test_a_recorded_lookup_reads_back_with_its_provenance_after_reopening(
        self, tmp_path: Path
    ) -> None:
        path = tmp_path / "data" / "lookups.db"
        lookup_id = LookupDatabase(path).record(_LOOKUP)

        record = LookupDatabase(path).get(lookup_id)

        assert record.address == "warszawa kubickiego 9"
        assert record.matched_address == "Warszawa, ulica Jakuba Kubickiego 9"
        assert record.parcel_id == "146501_8.0101.1/2"
        assert record.parcel_wkt == _WKT
        assert record.retrieved_at == datetime(2026, 9, 25, 10, 30, tzinfo=UTC)
        assert record.attribution == "Źródło: GUGiK"
        assert LookupDatabase(path).record(_LOOKUP) != lookup_id

    def test_the_parcel_is_rebuilt_from_its_record(self, tmp_path: Path) -> None:
        database = LookupDatabase(tmp_path / "lookups.db")

        parcel = database.get_parcel(database.record(_LOOKUP))

        assert parcel.parcel_id == "146501_8.0101.1/2"
        assert parcel.raw_wkt == _WKT
        assert parcel.source_srid == 2180
        assert parcel.polygon.area > 0

    def test_an_unknown_id_is_a_key_error(self, tmp_path: Path) -> None:
        database = LookupDatabase(tmp_path / "lookups.db")

        with pytest.raises(KeyError):
            database.get(42)
        with pytest.raises(KeyError):
            database.record_buildings(99, BuildingImport())
        with pytest.raises(KeyError):
            database.record_utility_map(99, _FOUND_MAP)
        with pytest.raises(KeyError):
            database.record_aerial_photo(99, _FOUND_PHOTO)


class TestImportsAddedLater:
    """The parcel is recorded first; buildings, the utility map and the photo follow."""

    def test_each_stage_belongs_to_its_own_lookup_and_recording_again_replaces_it(
        self, tmp_path: Path
    ) -> None:
        database = LookupDatabase(tmp_path / "lookups.db")
        lookup_id, other_id = database.record(_LOOKUP), database.record(_LOOKUP)
        newer_photo = replace(_FOUND_PHOTO, image=b"newer")

        for _ in range(2):
            database.record_buildings(lookup_id, BuildingImport((_HOUSE,)))
            database.record_utility_map(lookup_id, _FOUND_MAP)
        database.record_aerial_photo(lookup_id, _FOUND_PHOTO)
        database.record_aerial_photo(lookup_id, newer_photo)

        assert database.get_utility_map(lookup_id) == _FOUND_MAP
        assert database.get_aerial_photo(lookup_id) == newer_photo
        assert database.get_utility_map(other_id) is None
        assert database.get_aerial_photo(other_id) is None

    def test_a_lookup_recorded_with_its_imports_reads_them_back(self, tmp_path: Path) -> None:
        database = LookupDatabase(tmp_path / "lookups.db")
        unavailable = UtilityMap(UtilityOutcome.UNAVAILABLE, datetime(2026, 10, 1, tzinfo=UTC))

        lookup_id = database.record(
            replace(_LOOKUP, buildings=BuildingImport((_HOUSE,)), utility_map=_FOUND_MAP)
        )
        failed_id = database.record(replace(_LOOKUP, utility_map=unavailable))

        assert database.get_utility_map(lookup_id) == _FOUND_MAP
        assert database.get_utility_map(failed_id) == unavailable

    def test_a_database_made_before_the_imports_gains_their_tables(self, tmp_path: Path) -> None:
        path = tmp_path / "lookups.db"
        with closing(sqlite3.connect(path)) as connection, connection:
            connection.execute(_LEGACY_SCHEMA)
        database = LookupDatabase(path)
        lookup_id = database.record(_LOOKUP)

        database.record_utility_map(lookup_id, _FOUND_MAP)
        database.record_aerial_photo(lookup_id, _FOUND_PHOTO)

        assert database.get_utility_map(lookup_id) == _FOUND_MAP
        assert database.get_aerial_photo(lookup_id) == _FOUND_PHOTO
