"""The record of every address lookup a garden was built from.

Each lookup is kept in a SQLite database beside the garden files, so that a
garden's ``lookup_id`` traces it back to its parcel exactly as ULDK sent it.
"""

from __future__ import annotations

import sqlite3
from collections.abc import Iterator
from contextlib import closing, contextmanager
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path

import shapely

from cadastral_lookup.geometry import parse_wkt, reproject
from cadastral_lookup.models import (
    AerialOutcome,
    AerialPhoto,
    BuildingImport,
    ParcelBoundary,
    ParcelLookup,
    UtilityMap,
    UtilityOutcome,
)

DEFAULT_DATABASE = Path("data") / "lookups.db"
ATTRIBUTION = "Źródło: GUGiK"

_SCHEMA = (
    """
CREATE TABLE IF NOT EXISTS parcel_lookups (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    address TEXT NOT NULL,
    matched_address TEXT NOT NULL,
    parcel_id TEXT NOT NULL,
    parcel_wkt TEXT NOT NULL,
    retrieved_at TEXT NOT NULL,
    attribution TEXT NOT NULL
)
""",
    """
CREATE TABLE IF NOT EXISTS utility_maps (
    lookup_id INTEGER PRIMARY KEY REFERENCES parcel_lookups(id),
    outcome TEXT NOT NULL,
    retrieved_at TEXT NOT NULL,
    south REAL,
    west REAL,
    north REAL,
    east REAL
)
""",
    """
CREATE TABLE IF NOT EXISTS utility_map_layers (
    lookup_id INTEGER NOT NULL REFERENCES utility_maps(lookup_id),
    type TEXT NOT NULL,
    png BLOB NOT NULL,
    PRIMARY KEY (lookup_id, type)
)
""",
    """
CREATE TABLE IF NOT EXISTS aerial_photos (
    lookup_id INTEGER PRIMARY KEY REFERENCES parcel_lookups(id),
    outcome TEXT NOT NULL,
    retrieved_at TEXT NOT NULL,
    south REAL,
    west REAL,
    north REAL,
    east REAL,
    jpeg BLOB
)
""",
    """
CREATE TABLE IF NOT EXISTS imported_obstacles (
    lookup_id INTEGER NOT NULL REFERENCES parcel_lookups(id),
    source_id TEXT NOT NULL,
    category TEXT NOT NULL,
    geometry_wkt TEXT NOT NULL,
    PRIMARY KEY (lookup_id, source_id)
)
""",
)


@dataclass(frozen=True, slots=True)
class LookupRecord:
    """A lookup as recorded. ``parcel_wkt`` keeps ULDK's SRID prefix."""

    id: int
    address: str
    matched_address: str
    parcel_id: str
    parcel_wkt: str
    retrieved_at: datetime
    attribution: str


class LookupDatabase:
    """The lookup record in one SQLite file, created on first use."""

    def __init__(self, path: Path = DEFAULT_DATABASE) -> None:
        self._path = path

    def record(self, lookup: ParcelLookup) -> int:
        """Store a lookup and return its id."""
        with self._connect() as connection:
            cursor = connection.execute(
                "INSERT INTO parcel_lookups (address, matched_address, parcel_id,"
                " parcel_wkt, retrieved_at, attribution) VALUES (?, ?, ?, ?, ?, ?)",
                (
                    lookup.address,
                    lookup.geocode.matched_address,
                    lookup.parcel.parcel_id,
                    lookup.parcel.raw_wkt,
                    lookup.retrieved_at.isoformat(),
                    ATTRIBUTION,
                ),
            )
            lookup_id = cursor.lastrowid
            assert lookup_id is not None
            self._record_imports(connection, lookup_id, lookup.utility_map, lookup.buildings)
        return lookup_id

    def record_utility_map(self, lookup_id: int, utility_map: UtilityMap) -> None:
        """Add a lookup's utility-map snapshot, replacing an earlier one."""
        with self._connect() as connection:
            self.get(lookup_id)
            for table in ("utility_map_layers", "utility_maps"):
                connection.execute(f"DELETE FROM {table} WHERE lookup_id = ?", (lookup_id,))
            self._record_imports(connection, lookup_id, utility_map, None)

    def record_aerial_photo(self, lookup_id: int, photo: AerialPhoto) -> None:
        """Add a lookup's aerial-photo snapshot, replacing an earlier one."""
        south, west, north, east = photo.bounds or (None, None, None, None)
        with self._connect() as connection:
            self.get(lookup_id)
            connection.execute("DELETE FROM aerial_photos WHERE lookup_id = ?", (lookup_id,))
            connection.execute(
                "INSERT INTO aerial_photos (lookup_id, outcome, retrieved_at, south, west,"
                " north, east, jpeg) VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
                (
                    lookup_id,
                    photo.outcome.value,
                    photo.retrieved_at.isoformat(),
                    south,
                    west,
                    north,
                    east,
                    photo.image,
                ),
            )

    def get_aerial_photo(self, lookup_id: int) -> AerialPhoto | None:
        """Return a lookup's aerial-photo snapshot, or None if it was not taken."""
        with self._connect() as connection:
            row = connection.execute(
                "SELECT outcome, retrieved_at, south, west, north, east, jpeg"
                " FROM aerial_photos WHERE lookup_id = ?",
                (lookup_id,),
            ).fetchone()
        if row is None:
            return None
        bounds = None if row[2] is None else (row[2], row[3], row[4], row[5])
        return AerialPhoto(
            outcome=AerialOutcome(row[0]),
            retrieved_at=datetime.fromisoformat(row[1]),
            bounds=bounds,
            image=row[6],
        )

    def record_buildings(self, lookup_id: int, buildings: BuildingImport) -> None:
        """Add a lookup's imported buildings, replacing earlier ones."""
        with self._connect() as connection:
            self.get(lookup_id)
            connection.execute("DELETE FROM imported_obstacles WHERE lookup_id = ?", (lookup_id,))
            self._record_imports(connection, lookup_id, None, buildings)

    def get_parcel(self, lookup_id: int) -> ParcelBoundary:
        """Return a lookup's parcel as ULDK sent it, in WGS84 like a fresh lookup's."""
        record = self.get(lookup_id)
        polygon, source_srid = parse_wkt(record.parcel_wkt)
        return ParcelBoundary(
            parcel_id=record.parcel_id,
            polygon=reproject(polygon, source_srid),
            source_srid=source_srid,
            raw_wkt=record.parcel_wkt,
        )

    @classmethod
    def _record_imports(
        cls,
        connection: sqlite3.Connection,
        lookup_id: int,
        utility_map: UtilityMap | None,
        buildings: BuildingImport | None,
    ) -> None:
        if utility_map is not None:
            cls._record_utility_map(connection, lookup_id, utility_map)
        if buildings is not None:
            connection.executemany(
                "INSERT INTO imported_obstacles (lookup_id, source_id, category,"
                " geometry_wkt) VALUES (?, ?, ?, ?)",
                [
                    (lookup_id, o.source_id, o.category.value, shapely.to_wkt(o.outline, rounding_precision=-1))
                    for o in buildings.obstacles
                ],
            )

    def get_utility_map(self, lookup_id: int) -> UtilityMap | None:
        """Return a lookup's utility-map snapshot, or None if it was not taken."""
        with self._connect() as connection:
            row = connection.execute(
                "SELECT outcome, retrieved_at, south, west, north, east"
                " FROM utility_maps WHERE lookup_id = ?",
                (lookup_id,),
            ).fetchone()
            if row is None:
                return None
            layers = dict(
                connection.execute(
                    "SELECT type, png FROM utility_map_layers WHERE lookup_id = ?",
                    (lookup_id,),
                )
            )
        bounds = None if row[2] is None else (row[2], row[3], row[4], row[5])
        return UtilityMap(
            outcome=UtilityOutcome(row[0]),
            retrieved_at=datetime.fromisoformat(row[1]),
            bounds=bounds,
            layers=layers,
        )

    @staticmethod
    def _record_utility_map(
        connection: sqlite3.Connection, lookup_id: int, utility_map: UtilityMap
    ) -> None:
        south, west, north, east = utility_map.bounds or (None, None, None, None)
        connection.execute(
            "INSERT INTO utility_maps (lookup_id, outcome, retrieved_at, south, west,"
            " north, east) VALUES (?, ?, ?, ?, ?, ?, ?)",
            (
                lookup_id,
                utility_map.outcome.value,
                utility_map.retrieved_at.isoformat(),
                south,
                west,
                north,
                east,
            ),
        )
        connection.executemany(
            "INSERT INTO utility_map_layers (lookup_id, type, png) VALUES (?, ?, ?)",
            [(lookup_id, name, png) for name, png in utility_map.layers.items()],
        )

    def get(self, lookup_id: int) -> LookupRecord:
        """Return a recorded lookup, raising ``KeyError`` if there is none."""
        with self._connect() as connection:
            row = connection.execute(
                "SELECT id, address, matched_address, parcel_id, parcel_wkt,"
                " retrieved_at, attribution FROM parcel_lookups WHERE id = ?",
                (lookup_id,),
            ).fetchone()
        if row is None:
            raise KeyError(lookup_id)
        return LookupRecord(
            id=row[0],
            address=row[1],
            matched_address=row[2],
            parcel_id=row[3],
            parcel_wkt=row[4],
            retrieved_at=datetime.fromisoformat(row[5]),
            attribution=row[6],
        )

    @contextmanager
    def _connect(self) -> Iterator[sqlite3.Connection]:
        """Open the file for one transaction, committed and closed on exit."""
        self._path.parent.mkdir(parents=True, exist_ok=True)
        with closing(sqlite3.connect(self._path)) as connection, connection:
            for statement in _SCHEMA:
                connection.execute(statement)
            yield connection
