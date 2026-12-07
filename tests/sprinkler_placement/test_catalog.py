import logging
import math
from pathlib import Path

import pytest

from sprinkler_placement.catalog import (
    CatalogError,
    SprinklerCatalog,
    offered,
)

NOZZLE_HEADER = (
    "sku,family,arc_min_deg,arc_max_deg,arc_deg,pressure_bar,radius_m,flow_m3h,flow_lpm,"
    "precip_square_mmh,precip_triangular_mmh"
)
FAMILY_HEADER = (
    "family,name,radius_reduction_max,recommended_pressure_bar,source_pdf,source_url,"
    "retrieved_on,document_code"
)
PRICE_HEADER = "sku,price,currency,checked_on,url,availability"
STATED_HEADER = "sku,precip_square_mmh,source,source_url,retrieved_on"


def _manufacturer(
    root: Path,
    name: str = "acme",
    nozzles: tuple[str, ...] = (),
    prices: tuple[tuple[str, str, str], ...] = (),
    families: tuple[str, ...] = ("rot,Rotator,0.25,2.8,a.pdf,http://x,2026-01-01,",),
    stated: tuple[tuple[str, str], ...] = (),
) -> Path:
    folder = root / name
    folder.mkdir(parents=True)
    if stated:
        (folder / "stated_rates.csv").write_text(
            STATED_HEADER
            + "\n"
            + "".join(f"{sku},{rate},a data sheet,http://x,2026-01-01\n" for sku, rate in stated)
        )
    (folder / "nozzles.csv").write_text(NOZZLE_HEADER + "\n" + "\n".join(nozzles) + "\n")
    (folder / "families.csv").write_text(FAMILY_HEADER + "\n" + "\n".join(families) + "\n")
    (folder / "prices.csv").write_text(
        PRICE_HEADER
        + "\n"
        + "".join(
            f"{sku},{price},PLN,2026-10-01,http://shop/{sku},{availability}\n"
            for sku, price, availability in prices
        )
    )
    return folder


ROTATOR_ROWS = (
    "R90,rot,90,210,90,2.0,3.7,0.04,0.64,11,13",
    "R90,rot,90,210,90,2.8,4.1,0.05,0.80,12,14",
    "R210,rot,210,360,210,2.8,4.5,0.10,1.70,15,17",
)

# A nozzle whose table prints no rate; flow, arc and throw would compute 20 mm/h from it.
UNRATED_ROW = "C1,rot,90,90,90,2.8,4.0,0.08,1.3,,"


def _load(root: Path, manufacturer: str = "acme"):
    return SprinklerCatalog(root).load(manufacturer)


def _by(types, sku: str, pressure: float, arc_deg: float | None = None):
    matches = [
        t
        for t in types
        if t.sku == sku
        and t.pressure_bar == pressure
        and (arc_deg is None or math.isclose(math.degrees(t.arc_rad), arc_deg))
    ]
    assert len(matches) == 1
    return matches[0]


class TestSprinklerTypes:
    def test_every_published_pressure_becomes_a_type(self, tmp_path: Path) -> None:
        _manufacturer(
            tmp_path, nozzles=ROTATOR_ROWS, prices=(("R90", "10.00", "available"),)
        )

        types = _load(tmp_path)

        assert sorted((t.sku, t.pressure_bar) for t in types) == [
            ("R210", 2.8),
            ("R90", 2.0),
            ("R90", 2.8),
        ]

    def test_a_type_carries_what_the_nozzle_table_says(self, tmp_path: Path) -> None:
        _manufacturer(
            tmp_path, nozzles=ROTATOR_ROWS, prices=(("R90", "10.00", "available"),)
        )

        sprinkler = _by(_load(tmp_path), "R90", 2.8)

        assert sprinkler.manufacturer == "acme"
        assert sprinkler.family == "rot"
        assert sprinkler.radius_m == pytest.approx(4.1)
        assert sprinkler.arc_rad == pytest.approx(math.pi / 2)
        assert sprinkler.arc_max_rad == pytest.approx(math.radians(210))
        assert sprinkler.flow_lpm == pytest.approx(0.80)
        assert sprinkler.precip_square_mmh == 12
        assert sprinkler.precip_triangular_mmh == 14
        assert sprinkler.radius_reduction_max == 0.25

    def test_price_is_joined_in_grosze(self, tmp_path: Path) -> None:
        _manufacturer(
            tmp_path, nozzles=ROTATOR_ROWS, prices=(("R90", "31.50", "available"),)
        )

        assert _by(_load(tmp_path), "R90", 2.0).cost == 3150

class TestOffering:
    def test_unpriced_nozzles_are_loaded_but_not_offered_and_warned_about(
        self, tmp_path: Path, caplog: pytest.LogCaptureFixture
    ) -> None:
        _manufacturer(
            tmp_path, nozzles=ROTATOR_ROWS, prices=(("R90", "10.00", "available"),)
        )

        with caplog.at_level(logging.WARNING):
            types = _load(tmp_path)

        unpriced = _by(types, "R210", 2.8)
        assert not unpriced.offered
        assert {t.sku for t in offered(types)} == {"R90"}
        assert "R210" in caplog.text

    def test_a_shared_measurement_is_offered_once_under_the_cheaper_sku(
        self, tmp_path: Path
    ) -> None:
        _manufacturer(
            tmp_path,
            nozzles=(
                "R90,rot,90,210,90,2.8,4.1,0.05,0.80,12,14",
                "R90,rot,90,210,210,2.8,4.5,0.10,1.70,15,17",
                "R210,rot,210,360,210,2.8,4.5,0.10,1.70,15,17",
            ),
            prices=(("R90", "10.00", "available"), ("R210", "9.00", "available")),
        )

        types = _load(tmp_path)

        assert not _by(types, "R90", 2.8, arc_deg=210).offered
        assert _by(types, "R210", 2.8, arc_deg=210).offered
        assert _by(types, "R90", 2.8, arc_deg=90).offered

    def test_an_unpriced_twin_does_not_take_the_offer(self, tmp_path: Path) -> None:
        _manufacturer(
            tmp_path,
            nozzles=(
                "R90,rot,90,210,210,2.8,4.5,0.10,1.70,15,17",
                "R210,rot,210,360,210,2.8,4.5,0.10,1.70,15,17",
            ),
            prices=(("R90", "10.00", "available"),),
        )

        types = _load(tmp_path)

        assert _by(types, "R90", 2.8).offered
        assert not _by(types, "R210", 2.8).offered


class TestPrecipitation:
    def test_missing_rates_are_computed_from_flow_arc_and_throw(self, tmp_path: Path) -> None:
        _manufacturer(
            tmp_path,
            nozzles=("C1,rot,90,90,90,2.8,4.0,0.04,0.7,,",),
            prices=(("C1", "10.00", "available"),),
        )

        sprinkler = _load(tmp_path)[0]

        square = 1000 * 0.04 * (360 / 90) / 4.0**2
        assert sprinkler.precip_square_mmh == pytest.approx(square)
        assert sprinkler.precip_triangular_mmh == pytest.approx(square / 0.866)

    def test_a_stated_rate_stands_in_for_the_rates_the_table_does_not_publish(
        self, tmp_path: Path
    ) -> None:
        # Flow, arc and throw would compute 20 mm/h; the manufacturer says 10.
        _manufacturer(
            tmp_path,
            nozzles=(UNRATED_ROW,),
            prices=(("C1", "10.00", "available"),),
            stated=(("C1", "10"),),
        )

        sprinkler = _load(tmp_path)[0]

        assert sprinkler.precip_square_mmh == 10
        assert sprinkler.precip_triangular_mmh == pytest.approx(10 / 0.866)

    def test_published_rates_win_over_a_stated_one(self, tmp_path: Path) -> None:
        _manufacturer(
            tmp_path,
            nozzles=ROTATOR_ROWS,
            prices=(("R90", "10.00", "available"),),
            stated=(("R90", "30"),),
        )

        assert _by(_load(tmp_path), "R90", 2.0).precip_square_mmh == 11

    def test_a_stated_rate_for_a_nozzle_not_in_the_table_is_an_error(
        self, tmp_path: Path
    ) -> None:
        _manufacturer(
            tmp_path,
            nozzles=ROTATOR_ROWS,
            prices=(("R90", "10.00", "available"),),
            stated=(("GHOST", "10"),),
        )

        with pytest.raises(CatalogError, match="GHOST"):
            _load(tmp_path)

    @pytest.mark.parametrize("rate", ["fast", "0"])
    def test_a_stated_rate_that_is_not_a_positive_number_is_an_error(
        self, tmp_path: Path, rate: str
    ) -> None:
        _manufacturer(
            tmp_path,
            nozzles=(UNRATED_ROW,),
            prices=(("C1", "10.00", "available"),),
            stated=(("C1", rate),),
        )

        with pytest.raises(CatalogError, match="C1"):
            _load(tmp_path)


class TestHunterRates:
    def test_mp_corner_takes_hunters_stated_10_mm_per_hour_at_every_pressure(self) -> None:
        corner = [t for t in SprinklerCatalog().load() if t.sku == "MPCORNER"]

        assert len(corner) == 18
        assert {t.precip_square_mmh for t in corner} == {10}
        assert all(t.precip_triangular_mmh == pytest.approx(10 / 0.866) for t in corner)

class TestManufacturers:
    def test_an_unknown_manufacturer_is_an_error(self, tmp_path: Path) -> None:
        with pytest.raises(CatalogError, match="nosuch"):
            _load(tmp_path, "nosuch")

    def test_the_real_hunter_catalog_loads_with_the_documented_unpriced_families(
        self, caplog: pytest.LogCaptureFixture
    ) -> None:
        with caplog.at_level(logging.WARNING):
            types = SprinklerCatalog().load()

        assert {t.manufacturer for t in types} == {"hunter"}
        assert offered(types)
        assert all(t.cost > 0 for t in offered(types))
        assert not any(
            t.offered for t in types if t.family in ("pro-fixed", "short-radius-micro")
        )


class TestMalformedTables:
    def test_a_missing_column_is_named(self, tmp_path: Path) -> None:
        folder = _manufacturer(
            tmp_path, nozzles=ROTATOR_ROWS, prices=(("R90", "10.00", "available"),)
        )
        (folder / "nozzles.csv").write_text(
            "sku,family,arc_deg\nR90,rot,90\n", encoding="utf-8"
        )

        with pytest.raises(CatalogError, match="radius_m"):
            _load(tmp_path)

    def test_a_non_numeric_value_names_the_row(self, tmp_path: Path) -> None:
        _manufacturer(
            tmp_path,
            nozzles=("R90,rot,90,210,90,2.0,far,0.04,0.64,11,13",),
            prices=(("R90", "10.00", "available"),),
        )

        with pytest.raises(CatalogError, match="R90"):
            _load(tmp_path)


    @pytest.mark.parametrize(
        ("row", "message"),
        [
            ("R90,ghost,90,210,90,2.0,3.7,0.04,0.64,11,13", "ghost"),
            ("R90,rot,90,210,45,2.0,3.7,0.04,0.64,11,13", "arc"),
        ],
        ids=["unknown family", "measured arc outside the arc range"],
    )
    def test_a_row_that_contradicts_the_tables_is_an_error(self, tmp_path: Path, row: str, message: str) -> None:
        _manufacturer(tmp_path, nozzles=(row,), prices=(("R90", "10.00", "available"),))

        with pytest.raises(CatalogError, match=message):
            _load(tmp_path)
