import pytest
import requests
import requests_mock
from pyproj import Transformer
from shapely.geometry import Point, box

from cadastral_lookup.buildings import BuildingImporter
from cadastral_lookup.models import ParcelBoundary
from cadastral_lookup.uldk_client import UldkClient
from sprinkler_placement.garden import ObstacleCategory

_BASE_URL = "https://uldk.gugik.gov.pl/"
_NOT_FOUND = "-1 brak wyników"
_TO_2180 = Transformer.from_crs("EPSG:4326", "EPSG:2180", always_xy=True)

# A 30 m x 40 m parcel on the EPSG:2180 plane near Warsaw.
_X0, _Y0 = 637_000.0, 487_000.0
_PARCEL_POLYGON = box(_X0, _Y0, _X0 + 30, _Y0 + 40)
_PARCEL = ParcelBoundary(
    parcel_id="146501_8.0101.1/2",
    polygon=_PARCEL_POLYGON,
    source_srid=2180,
    raw_wkt=f"SRID=2180;{_PARCEL_POLYGON.wkt}",
)
_HOUSE = box(_X0 + 5, _Y0 + 5, _X0 + 15, _Y0 + 13)
_SHED = box(_X0 + 20, _Y0 + 30, _X0 + 24, _Y0 + 34)


def _answer(buildings: dict[str, object], on_probe=None):
    """A ULDK that answers each point with the building standing on it."""

    def respond(request, context) -> str:
        lon, lat, _ = request.qs["xy"][0].split(",")
        x, y = _TO_2180.transform(float(lon), float(lat))
        if on_probe is not None:
            on_probe(x, y)
        rows = [
            f"{building_id}|SRID=2180;{footprint.wkt}"
            for building_id, footprint in buildings.items()
            if footprint.covers(Point(x, y))
        ]
        return "\n".join(["0", *rows]) if rows else _NOT_FOUND

    return respond


def _fetch(mock: requests_mock.Mocker, **options):
    return BuildingImporter(UldkClient(), **options).fetch(_PARCEL)


class TestFindingBuildings:
    def test_a_house_and_a_shed_are_both_found(self) -> None:
        with requests_mock.Mocker() as mock:
            mock.get(_BASE_URL, text=_answer({"H": _HOUSE, "S": _SHED}))

            result = _fetch(mock)

        assert {o.source_id for o in result.obstacles} == {"H", "S"}
        assert result.notice is None
        house = next(o for o in result.obstacles if o.source_id == "H")
        assert house.category is ObstacleCategory.BUILDING
        assert house.outline.equals(_HOUSE)

    def test_a_parcel_without_buildings_is_an_empty_success(self) -> None:
        with requests_mock.Mocker() as mock:
            mock.get(_BASE_URL, text=_NOT_FOUND)

            result = _fetch(mock)

        assert result.obstacles == ()
        assert result.notice is None

    def test_a_building_crossing_the_boundary_is_clipped_and_a_neighbour_dropped(self) -> None:
        crossing = box(_X0 + 25, _Y0 + 10, _X0 + 40, _Y0 + 20)
        neighbour = box(_X0 + 30, _Y0, _X0 + 40, _Y0 + 10)
        with requests_mock.Mocker() as mock:
            mock.get(_BASE_URL, text=_answer({"C": crossing, "N": neighbour}))

            result = _fetch(mock)

        (clipped,) = result.obstacles
        assert clipped.outline.equals(box(_X0 + 25, _Y0 + 10, _X0 + 30, _Y0 + 20))

class TestFailure:
    def test_a_timeout_partway_keeps_what_was_found_and_says_so(self) -> None:
        answer = _answer({"H": _HOUSE, "S": _SHED})

        def respond(request, context):
            lon, lat, _ = request.qs["xy"][0].split(",")
            x, y = _TO_2180.transform(float(lon), float(lat))
            if y > _Y0 + 25:  # the shed's end of the parcel is reached last
                raise requests.exceptions.ConnectTimeout("timed out")
            return answer(request, context)

        with requests_mock.Mocker() as mock:
            mock.get(_BASE_URL, text=respond)

            result = _fetch(mock, workers=1)

        assert [o.source_id for o in result.obstacles] == ["H"]
        assert result.notice is not None
        assert "may be missing" in result.notice

    @pytest.mark.parametrize(
        "failure",
        [{"exc": requests.exceptions.ConnectionError("down")}, {"text": "0\nB1|not geometry"}],
        ids=["service-down", "unreadable-answer"],
    )
    def test_a_service_that_fails_gives_no_buildings_and_a_notice(self, failure) -> None:
        with requests_mock.Mocker() as mock:
            mock.get(_BASE_URL, **failure)

            result = _fetch(mock)

        assert result.obstacles == ()
        assert result.notice is not None


class TestProbeCap:
    def test_the_importer_never_makes_more_calls_than_the_cap(self) -> None:
        large = box(_X0, _Y0, _X0 + 300, _Y0 + 400)
        parcel = ParcelBoundary("big", large, 2180, f"SRID=2180;{large.wkt}")
        with requests_mock.Mocker() as mock:
            mock.get(_BASE_URL, text=_NOT_FOUND)

            BuildingImporter(UldkClient()).fetch(parcel)

        assert mock.call_count <= 400
