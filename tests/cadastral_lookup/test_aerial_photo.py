import io
import math
from datetime import UTC, datetime

import pytest
import requests
import requests_mock
from PIL import Image
from shapely.geometry import Polygon

from cadastral_lookup.aerial_photo import AerialPhotoClient, request_extent
from cadastral_lookup.models import AerialOutcome, ParcelBoundary

_URL = "https://mapy.geoportal.gov.pl/wss/service/PZGIK/ORTO/WMS/HighResolution"
_NOW = datetime(2026, 10, 7, tzinfo=UTC)


def _parcel(*corners: tuple[float, float]) -> ParcelBoundary:
    return ParcelBoundary(parcel_id="p", polygon=Polygon(corners), source_srid=4326, raw_wkt="")


# About 20 m by 22 m.
_PARCEL = _parcel((21.0, 52.0), (21.0003, 52.0), (21.0003, 52.0002), (21.0, 52.0002))
# About 700 m wide.
_HUGE = _parcel((21.0, 52.0), (21.01, 52.0), (21.01, 52.0002), (21.0, 52.0002))


def _jpeg(size: tuple[int, int] = (4, 4)) -> bytes:
    buffer = io.BytesIO()
    Image.new("RGB", size, (10, 120, 30)).save(buffer, format="JPEG")
    return buffer.getvalue()


def _fetch(parcel: ParcelBoundary = _PARCEL):
    return AerialPhotoClient(now=lambda: _NOW).fetch(parcel)


def _metres(degrees: float, latitude: float = 52.0, *, east_west: bool) -> float:
    return degrees * 111_320 * (math.cos(math.radians(latitude)) if east_west else 1)


class TestRequestExtent:
    def test_is_the_parcel_box_plus_15_m_on_every_side(self):
        (west, south, east, north), _ = request_extent(_PARCEL)

        assert _metres(21.0 - west, east_west=True) == pytest.approx(15, abs=0.1)
        assert _metres(east - 21.0003, east_west=True) == pytest.approx(15, abs=0.1)
        assert _metres(52.0 - south, east_west=False) == pytest.approx(15, abs=0.1)
        assert _metres(north - 52.0002, east_west=False) == pytest.approx(15, abs=0.1)

    def test_a_large_parcel_is_capped_at_4096_pixels_a_side(self):
        _, (width, height) = request_extent(_HUGE)

        assert width == 4096
        assert 0 < height < 4096


class TestFetch:
    def test_asks_for_one_jpeg_of_the_extent_in_wgs84_and_keeps_it_with_its_bounds(self):
        image = _jpeg()
        with requests_mock.Mocker() as mock:
            mock.get(_URL, content=image, headers={"Content-Type": "image/jpeg"})

            photo = _fetch()

        (request,) = mock.request_history
        (west, south, east, north), (width, height) = request_extent(_PARCEL)
        assert request.qs["layers"] == ["raster"]
        assert request.qs["format"] == ["image/jpeg"]
        assert request.qs["srs"] == ["epsg:4326"]
        assert request.qs["bbox"] == [f"{west:.8f},{south:.8f},{east:.8f},{north:.8f}"]
        assert (request.qs["width"], request.qs["height"]) == ([str(width)], [str(height)])
        assert photo.outcome is AerialOutcome.FOUND
        assert photo.image == image
        assert photo.bounds == (south, west, north, east)
        assert photo.retrieved_at == _NOW

    @pytest.mark.parametrize(
        "failure",
        [
            {"exc": requests.Timeout},
            {"status_code": 500, "content": b""},
            {"content": b"not a jpeg", "headers": {"Content-Type": "image/jpeg"}},
        ],
        ids=["timeout", "error-status", "corrupt-image"],
    )
    def test_a_failure_is_an_unavailable_outcome(self, failure):
        with requests_mock.Mocker() as mock:
            mock.get(_URL, **failure)

            photo = _fetch()

        assert photo.outcome is AerialOutcome.UNAVAILABLE
        assert photo.image is None
        assert photo.bounds is None
        assert photo.retrieved_at == _NOW


@pytest.mark.integration
class TestAerialPhotoIntegration:
    def test_takes_a_real_photo_around_a_known_parcel(self) -> None:
        from cadastral_lookup.uldk_client import UldkClient

        # Warszawa, Kubickiego 9.
        parcel = UldkClient().find_parcel(21.0736325631637, 52.1710839409806)

        photo = AerialPhotoClient().fetch(parcel)

        assert photo.outcome is AerialOutcome.FOUND
        assert photo.image is not None
        image = Image.open(io.BytesIO(photo.image))
        assert image.format == "JPEG"
        assert image.size == request_extent(parcel)[1]
        assert photo.bounds is not None
