from shapely.geometry import Polygon

from cadastral_lookup.garden import garden_from_parcel
from cadastral_lookup.models import ParcelBoundary

# A 20 m x 30 m parcel in EPSG:2180 around the known point used in
# test_geometry.py ("Warszawa, Kubickiego 9").
_PARCEL_2180 = Polygon(
    [(641750.0, 480340.0), (641770.0, 480340.0), (641770.0, 480370.0), (641750.0, 480370.0)]
)
_WKT = "POLYGON((641750 480340,641770 480340,641770 480370,641750 480370,641750 480340))"
_KNOWN_2180_POINT = (641762.48, 480358.81)
_KNOWN_4326_LON_LAT = (21.0736325631637, 52.1710839409806)


def _boundary(raw_wkt: str, source_srid: int = 2180) -> ParcelBoundary:
    # The WGS84 polygon is for mapping only; the bridge must not use it.
    return ParcelBoundary(
        parcel_id="146501_8.0101.1/2",
        polygon=Polygon([(0, 0), (1, 0), (1, 1)]),
        source_srid=source_srid,
        raw_wkt=raw_wkt,
    )


class TestGardenFromParcel:
    def test_takes_the_parcel_from_ewkt_in_epsg_2180(self) -> None:
        garden = garden_from_parcel(_boundary(f"SRID=2180;{_WKT}"), lookup_id=3)

        assert garden.parcel.equals(_PARCEL_2180)
        assert garden.crs == "EPSG:2180"
        assert garden.lookup_id == 3

    def test_the_garden_is_bare_and_plannable(self) -> None:
        garden = garden_from_parcel(_boundary(_WKT))  # plain WKT reads as EPSG:2180

        assert garden.parcel.equals(_PARCEL_2180)
        assert garden.obstacles == ()
        assert garden.source is None
        assert garden.trimmed_parcel is None
        assert not garden.blocking_issues()
        assert garden.lawn_area_m2 == 600.0

    def test_reprojects_a_parcel_sent_in_another_srid(self) -> None:
        lon, lat = _KNOWN_4326_LON_LAT
        delta = 1e-5
        wkt = (
            f"SRID=4326;POLYGON(({lon} {lat},{lon + delta} {lat},"
            f"{lon + delta} {lat + delta},{lon} {lat + delta},{lon} {lat}))"
        )

        garden = garden_from_parcel(_boundary(wkt, source_srid=4326))

        x, y = garden.parcel.exterior.coords[0]
        assert abs(x - _KNOWN_2180_POINT[0]) < 0.05
        assert abs(y - _KNOWN_2180_POINT[1]) < 0.05
        assert garden.crs == "EPSG:2180"
