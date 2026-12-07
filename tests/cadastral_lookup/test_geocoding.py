import pytest
import requests
import requests_mock

from cadastral_lookup.exceptions import GeocodeNotFoundError, GeocodingRequestError
from cadastral_lookup.geocoding import GugikGeocoder
from cadastral_lookup.models import GeocodeResult

_BASE_URL = "https://services.gugik.gov.pl/uug/"

# Captured from a live GUGIK UUG GetAddress call (srid=4326) for
# "Warszawa, Kubickiego 9".
_SINGLE_MATCH = {
    "type": "address",
    "found objects": 15,
    "returned objects": 1,
    "results": {
        "1": {
            "city": "Warszawa",
            "citypart": None,
            "street": "ulica Jakuba Kubickiego",
            "number": "9",
            "teryt": "146501",
            "x": "21.0736325631637",
            "y": "52.1710839409806",
            "geometry_wkt": "POINT(21.0736325631637 52.1710839409806)",
            "accuracy": "0.647059",
            "id": 1,
        }
    },
    "request time": 0.006,
}

_NO_MATCH = {"type": "city", "found objects": 0, "results": None, "request time": 0.001}


class TestGugikGeocoder:
    def test_returns_the_single_match_reprojected_by_the_service_to_wgs84(self) -> None:
        with requests_mock.Mocker() as mock:
            mock.get(_BASE_URL, json=_SINGLE_MATCH)

            result = GugikGeocoder().geocode("Warszawa, Kubickiego 9")

            request = mock.last_request

        assert isinstance(result, GeocodeResult)
        assert result.lat == pytest.approx(52.1710839409806)
        assert result.lon == pytest.approx(21.0736325631637)
        assert result.source == "gugik-uug"
        assert result.accuracy == pytest.approx(0.647059)
        assert result.matched_address == "Warszawa, ulica Jakuba Kubickiego, 9"
        assert request.qs["request"] == ["getaddress"]
        assert request.qs["srid"] == ["4326"]

    def test_raises_geocode_not_found_when_results_is_empty(self) -> None:
        with requests_mock.Mocker() as mock:
            mock.get(_BASE_URL, json=_NO_MATCH)

            with pytest.raises(GeocodeNotFoundError):
                GugikGeocoder().geocode("nonexistent address 12345")

    def test_wraps_network_failures(self) -> None:
        with requests_mock.Mocker() as mock:
            mock.get(_BASE_URL, exc=requests.ConnectionError)

            with pytest.raises(GeocodingRequestError):
                GugikGeocoder().geocode("Warszawa, Kubickiego 9")

@pytest.mark.integration
class TestGugikGeocoderIntegration:
    def test_geocodes_a_known_stable_address(self) -> None:
        result = GugikGeocoder().geocode("Warszawa, Kubickiego 9")

        assert result.lat == pytest.approx(52.17, abs=0.05)
        assert result.lon == pytest.approx(21.07, abs=0.05)
