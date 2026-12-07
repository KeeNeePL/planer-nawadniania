"""Frozen dataclasses shared by the geocoding, ULDK, and geometry modules."""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass, field
from datetime import datetime
from enum import StrEnum

from shapely.geometry import Polygon
from sprinkler_placement.garden import ObstacleCategory


@dataclass(frozen=True, slots=True)
class Address:
    """A raw, free-text address as given by the caller."""

    query: str

    def __post_init__(self) -> None:
        if not self.query.strip():
            raise ValueError("query must not be empty")


@dataclass(frozen=True, slots=True)
class GeocodeResult:
    """A single geocoded point, in EPSG:4326, with its match provenance."""

    lat: float
    lon: float
    source: str
    accuracy: float
    matched_address: str


@dataclass(frozen=True, slots=True)
class ParcelBoundary:
    """A cadastral parcel's boundary, reprojected to WGS84 for mapping."""

    parcel_id: str
    polygon: Polygon
    source_srid: int
    raw_wkt: str


class UtilityOutcome(StrEnum):
    FOUND = "found"
    NONE_MAPPED = "none_mapped"
    NOT_COVERED = "not_covered"
    UNAVAILABLE = "unavailable"


@dataclass(frozen=True, slots=True)
class UtilityMap:
    """What KIUT showed on a parcel at one moment.

    ``layers`` holds one RGBA PNG per network type that has data inside the
    parcel; every image spans ``bounds`` (south, west, north, east in WGS84),
    which is set for the outcomes that fetched images.
    """

    outcome: UtilityOutcome
    retrieved_at: datetime
    bounds: tuple[float, float, float, float] | None = None
    layers: Mapping[str, bytes] = field(default_factory=dict)


class AerialOutcome(StrEnum):
    FOUND = "found"
    UNAVAILABLE = "unavailable"


@dataclass(frozen=True, slots=True)
class AerialPhoto:
    """GUGiK's orthophoto around a parcel at one moment.

    ``image`` is a JPEG spanning ``bounds`` (south, west, north, east in WGS84);
    both are set only when the outcome is found.
    """

    outcome: AerialOutcome
    retrieved_at: datetime
    bounds: tuple[float, float, float, float] | None = None
    image: bytes | None = None


@dataclass(frozen=True, slots=True)
class BuildingFootprint:
    """A cadastral building as ULDK drew it, in EPSG:2180."""

    building_id: str
    polygon: Polygon


@dataclass(frozen=True, slots=True)
class ImportedObstacle:
    """An obstacle filled in from public data, as it arrived, in EPSG:2180."""

    source_id: str
    category: ObstacleCategory
    outline: Polygon


@dataclass(frozen=True, slots=True)
class BuildingImport:
    """The buildings found on a parcel, clipped to it.

    ``notice`` is set when the search failed or ran out of time, so that
    ``obstacles`` may be missing buildings. An empty, notice-free import is a
    parcel without buildings.
    """

    obstacles: tuple[ImportedObstacle, ...] = ()
    notice: str | None = None


@dataclass(frozen=True, slots=True)
class ParcelLookup:
    """One address lookup: the address as typed, where it matched, and its parcel."""

    address: str
    geocode: GeocodeResult
    parcel: ParcelBoundary
    retrieved_at: datetime
    utility_map: UtilityMap | None = None
    buildings: BuildingImport | None = None
