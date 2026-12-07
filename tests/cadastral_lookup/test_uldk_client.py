import pytest
import requests
import requests_mock

from cadastral_lookup.exceptions import (
    AmbiguousParcelError,
    ParcelNotFoundError,
    UldkRequestError,
)
from cadastral_lookup.models import ParcelBoundary
from cadastral_lookup.uldk_client import UldkClient

_BASE_URL = "https://uldk.gugik.gov.pl/"
_ONE_PARCEL = "0\n146510_8.0502.1/3|SRID=2180;POLYGON((0 0,1 0,1 1,0 1,0 0))"
_NO_RESULTS = (
    "-1 brak wyników\nbłędny format odpowiedzi XML, "
    "usługa zwróciła odpowiedź"
)


class TestUldkClient:
    def test_returns_the_parcel_on_a_single_match(self) -> None:
        with requests_mock.Mocker() as mock:
            mock.get(_BASE_URL, text=_ONE_PARCEL)

            parcel = UldkClient().find_parcel(21.0122, 52.2297)

            request = mock.last_request
        assert request.qs["request"] == ["getparcelbyxy"]
        assert request.qs["xy"] == ["21.0122,52.2297,4326"]
        assert isinstance(parcel, ParcelBoundary)
        assert parcel.parcel_id == "146510_8.0502.1/3"
        assert parcel.source_srid == 2180
        assert parcel.raw_wkt == "SRID=2180;POLYGON((0 0,1 0,1 1,0 1,0 0))"
        assert not parcel.polygon.is_empty

    def test_raises_parcel_not_found_on_the_no_results_status(self) -> None:
        with requests_mock.Mocker() as mock:
            mock.get(_BASE_URL, text=_NO_RESULTS)

            with pytest.raises(ParcelNotFoundError):
                UldkClient().find_parcel(0.0, 0.0)

    def test_raises_ambiguous_parcel_error_with_every_candidate_attached(self) -> None:
        two_parcels = (
            "0\n"
            "id-a|SRID=2180;POLYGON((0 0,1 0,1 1,0 1,0 0))\n"
            "id-b|SRID=2180;POLYGON((2 2,3 2,3 3,2 3,2 2))"
        )
        with requests_mock.Mocker() as mock:
            mock.get(_BASE_URL, text=two_parcels)

            with pytest.raises(AmbiguousParcelError) as excinfo:
                UldkClient().find_parcel(21.0122, 52.2297)

        candidates = excinfo.value.candidates
        assert [candidate.parcel_id for candidate in candidates] == ["id-a", "id-b"]

    def test_wraps_network_failures(self) -> None:
        with requests_mock.Mocker() as mock:
            mock.get(_BASE_URL, exc=requests.ConnectionError)

            with pytest.raises(UldkRequestError):
                UldkClient().find_parcel(21.0122, 52.2297)


@pytest.mark.integration
class TestUldkClientIntegration:
    def test_finds_a_known_parcel_by_a_live_point_lookup(self) -> None:
        parcel = UldkClient().find_parcel(21.0122, 52.2297)

        assert parcel.parcel_id
        assert parcel.source_srid == 2180
        assert parcel.polygon.is_valid
        assert not parcel.polygon.is_empty
