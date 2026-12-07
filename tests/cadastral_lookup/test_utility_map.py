import io
from collections.abc import Callable
from datetime import UTC, datetime
from typing import Any

import pytest
import requests
import requests_mock
from PIL import Image
from shapely.geometry import Polygon

from cadastral_lookup.models import ParcelBoundary, UtilityMap, UtilityOutcome
from cadastral_lookup.uldk_client import UldkClient
from cadastral_lookup.utility_map import UtilityMapClient

_URL = "https://integracja.gugik.gov.pl/cgi-bin/KrajowaIntegracjaUzbrojeniaTerenu"
_NOW = datetime(2026, 10, 1, tzinfo=UTC)
_WATER = "przewod_wodociagowy"
_SEWER = "przewod_kanalizacyjny"
_POWER = "przewod_elektroenergetyczny"

Painter = Callable[[Image.Image], None]


def _parcel(*corners: tuple[float, float]) -> ParcelBoundary:
    return ParcelBoundary(
        parcel_id="p", polygon=Polygon(corners), source_srid=4326, raw_wkt=""
    )


_PARCEL = _parcel((21.0, 52.0), (21.0003, 52.0), (21.0003, 52.0002), (21.0, 52.0002))
# Right angle at the south-west corner, so the north-east corner is outside.
_TRIANGLE = _parcel((21.0, 52.0), (21.0003, 52.0), (21.0, 52.0003))


def _png(size: tuple[int, int], paint: Painter | None = None) -> bytes:
    image = Image.new("RGBA", size, (0, 0, 0, 0))
    if paint is not None:
        paint(image)
    buffer = io.BytesIO()
    image.save(buffer, format="PNG")
    return buffer.getvalue()


def _fill_all(image: Image.Image) -> None:
    image.paste((0, 0, 255, 255), (0, 0, *image.size))


def _serve(
    mock: requests_mock.Mocker,
    *,
    covered: bool = True,
    drawn: dict[str, Painter] | None = None,
    failing: dict[str, int] | None = None,
) -> None:
    """Answer GetMap requests: ``gesut`` is the coverage sample, the rest are networks."""
    drawn = drawn or {}
    failing = failing or {}

    def respond(request: Any, context: Any) -> bytes:
        layer = request.qs["layers"][0]
        size = (int(request.qs["width"][0]), int(request.qs["height"][0]))
        if layer in failing:
            context.status_code = failing[layer]
            return b""
        context.headers["Content-Type"] = "image/png"
        if layer == "gesut":
            return _png(size, _fill_all if covered else None)
        return _png(size, drawn.get(layer))

    mock.get(_URL, content=respond)


def _fetch(parcel: ParcelBoundary = _PARCEL) -> UtilityMap:
    return UtilityMapClient(now=lambda: _NOW).fetch(parcel)


class TestOutcomes:
    def test_lists_the_types_that_have_data_inside_the_parcel(self) -> None:
        with requests_mock.Mocker() as mock:
            _serve(mock, drawn={_WATER: _fill_all, _POWER: _fill_all})
            utility_map = _fetch()

        assert utility_map.outcome is UtilityOutcome.FOUND
        assert set(utility_map.layers) == {"water", "power"}
        image = Image.open(io.BytesIO(utility_map.layers["power"]))
        assert (image.format, image.mode) == ("PNG", "RGBA")
        assert utility_map.retrieved_at == _NOW
        assert utility_map.bounds is not None
        south, west, north, east = utility_map.bounds
        tolerance = 1e-9
        assert south <= 52.0 and north >= 52.0002 - tolerance
        assert west <= 21.0 + tolerance and east >= 21.0003

    def test_none_mapped_when_the_county_is_covered_but_every_layer_is_empty(self) -> None:
        with requests_mock.Mocker() as mock:
            _serve(mock)
            utility_map = _fetch()

        assert utility_map.outcome is UtilityOutcome.NONE_MAPPED
        assert utility_map.layers == {}

    def test_not_covered_when_the_coverage_sample_is_transparent(self) -> None:
        with requests_mock.Mocker() as mock:
            _serve(mock, covered=False, drawn={_WATER: _fill_all})
            utility_map = _fetch()

        assert utility_map.outcome is UtilityOutcome.NOT_COVERED
        assert utility_map.layers == {}
        assert [r.qs["layers"][0] for r in mock.request_history] == ["gesut"]


class TestUnavailable:
    @pytest.mark.parametrize(
        "failure",
        [
            {"exc": requests.exceptions.ConnectTimeout},
            {
                "status_code": 200,
                "content": b"<ServiceExceptionReport/>",
                "headers": {"Content-Type": "text/xml"},
            },
        ],
        ids=["timeout", "service-exception"],
    )
    def test_any_failed_request_makes_the_whole_map_unavailable(
        self, failure: dict[str, Any]
    ) -> None:
        with requests_mock.Mocker() as mock:
            mock.get(_URL, **failure)
            utility_map = _fetch()

        assert utility_map.outcome is UtilityOutcome.UNAVAILABLE
        assert utility_map.layers == {}

    def test_a_failure_on_one_network_layer_is_unavailable_not_a_partial_map(self) -> None:
        with requests_mock.Mocker() as mock:
            _serve(mock, drawn={_WATER: _fill_all}, failing={_SEWER: 503})
            utility_map = _fetch()

        assert utility_map.outcome is UtilityOutcome.UNAVAILABLE
        assert utility_map.layers == {}


class TestClippingToTheParcel:
    def test_pixels_outside_the_parcel_are_transparent(self) -> None:
        with requests_mock.Mocker() as mock:
            _serve(mock, drawn={_WATER: _fill_all})
            utility_map = _fetch(_TRIANGLE)

        image = Image.open(io.BytesIO(utility_map.layers["water"]))
        inside = image.getpixel((int(0.2 * image.width), int(0.8 * image.height)))
        outside = image.getpixel((int(0.9 * image.width), int(0.1 * image.height)))
        assert inside[3] == 255
        assert outside[3] == 0


@pytest.mark.integration
class TestUtilityMapIntegration:
    def test_finds_networks_under_a_known_covered_parcel(self) -> None:
        # Warszawa, Kubickiego 9: inside a county that has joined KIUT.
        parcel = UldkClient().find_parcel(21.0736325631637, 52.1710839409806)

        utility_map = UtilityMapClient().fetch(parcel)

        assert utility_map.outcome is UtilityOutcome.FOUND
        assert "water" in utility_map.layers
