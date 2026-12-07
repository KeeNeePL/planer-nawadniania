"""What a nozzle throws and draws at the arc it is set to, by the rows its maker publishes."""

from __future__ import annotations

import math

import pytest

from sprinkler_placement.catalog import SprinklerCatalog, offered
from sprinkler_placement.domain import SprinklerType
from sprinkler_placement.nozzle import Nozzle, nozzles_of


def _mp2000(
    degrees: int,
    throw: float,
    flow_lpm: float,
    square: float | None = 10,
    triangular: float | None = 12,
    sku: str = "MP2000-90",
    pressure_bar: float = 3.0,
) -> SprinklerType:
    """A published row of an adjustable nozzle that opens from 90 to 210 degrees."""
    return SprinklerType(
        f"hunter:{sku}@{degrees}deg@{pressure_bar:g}bar",
        throw,
        math.radians(degrees),
        cost=450,
        manufacturer="hunter",
        sku=sku,
        family="mp-rotator",
        pressure_bar=pressure_bar,
        flow_lpm=flow_lpm,
        precip_square_mmh=square,
        precip_triangular_mmh=triangular,
        arc_max_rad=math.radians(210),
    )


# MP2000-90 at 3.0 bar, as Hunter publishes it: the throw falls as the arc opens.
ROWS = (
    _mp2000(90, 6.4, 1.74, 10, 12),
    _mp2000(180, 6.1, 3.22, 11, 12),
    _mp2000(210, 6.1, 3.45, 10, 11),
)


def _nozzle(rows: tuple[SprinklerType, ...] = ROWS) -> Nozzle:
    (nozzle,) = nozzles_of(rows)
    return nozzle


class TestAHeadSetToAPublishedArc:
    @pytest.mark.parametrize("row", ROWS, ids=lambda row: f"{math.degrees(row.arc_rad):g}deg")
    def test_takes_exactly_that_rows_throw_and_flow(self, row: SprinklerType) -> None:
        assert _nozzle().at(row.arc_rad) == row

    def test_takes_the_row_even_when_the_arc_is_a_rounding_error_off(self) -> None:
        assert _nozzle().at(math.radians(180) + 1e-12) == ROWS[1]

class TestAHeadSetBetweenTwoPublishedArcs:
    def test_throws_the_shorter_of_the_two_throws(self) -> None:
        setting = _nozzle().at(math.radians(135))

        assert setting is not None
        assert setting.radius_m == 6.1

    def test_draws_a_flow_interpolated_linearly_in_arc(self) -> None:
        setting = _nozzle().at(math.radians(135))

        assert setting is not None
        assert setting.flow_lpm == pytest.approx(1.74 + 0.5 * (3.22 - 1.74))

    def test_applies_water_at_a_rate_interpolated_in_arc_too(self) -> None:
        setting = _nozzle().at(math.radians(135))

        assert setting is not None
        assert setting.precip_square_mmh == pytest.approx(10.5)
        assert setting.precip_triangular_mmh == pytest.approx(12)

    def test_has_no_rate_where_a_neighbour_publishes_none(self) -> None:
        rows = (_mp2000(90, 6.4, 1.74, None, None), _mp2000(180, 6.1, 3.22))

        setting = _nozzle(rows).at(math.radians(135))

        assert setting is not None
        assert setting.precip_square_mmh is None
        assert setting.precip_triangular_mmh is None

    def test_is_named_by_the_arc_it_is_set_to(self) -> None:
        setting = _nozzle().at(math.radians(135))

        assert setting is not None
        assert setting.type_id == "hunter:MP2000-90@135deg@3bar"
        assert math.degrees(setting.arc_rad) == pytest.approx(135)

    def test_costs_what_the_nozzle_costs_and_is_the_same_product(self) -> None:
        setting = _nozzle().at(math.radians(135))

        assert setting is not None
        assert (setting.cost, setting.sku, setting.family, setting.pressure_bar) == (
            450,
            "MP2000-90",
            "mp-rotator",
            3.0,
        )

class TestAnArcNoRowPublishesAnythingFor:
    def test_narrower_than_the_narrowest_row_has_no_setting(self) -> None:
        assert _nozzle().at(math.radians(60)) is None

    def test_wider_than_the_widest_row_has_no_setting(self) -> None:
        assert _nozzle().at(math.radians(240)) is None

class TestTheSettingsAFreeAngleOffers:
    def test_are_the_rows_that_fit_and_the_nozzle_opened_to_the_free_angle(self) -> None:
        settings = _nozzle().settings(math.radians(150))

        assert [round(math.degrees(setting.arc_rad)) for setting in settings] == [150, 90]
        assert settings[1] == ROWS[0]

    def test_are_all_the_rows_when_the_free_angle_is_wider_than_the_nozzle_opens(self) -> None:
        assert _nozzle().settings(math.tau) == [ROWS[2], ROWS[1], ROWS[0]]

    def test_are_none_when_the_free_angle_is_narrower_than_the_narrowest_row(self) -> None:
        assert _nozzle().settings(math.radians(89)) == []
        assert _nozzle().settings(1e-9) == []


class TestTheArcAllowanceOfACorner:
    """A corner narrower than the narrowest row by no more than the allowance takes the row as published."""

    def test_a_corner_just_under_the_narrowest_row_takes_the_row_itself(self) -> None:
        (setting,) = _nozzle().settings(math.radians(87.3), arc_allowance_rad=math.radians(3))

        assert setting is ROWS[0]

    def test_a_corner_further_under_than_the_allowance_has_no_setting(self) -> None:
        assert _nozzle().settings(math.radians(87.3), arc_allowance_rad=math.radians(2.5)) == []

class TestGroupingRowsIntoNozzles:
    def test_rows_of_one_product_at_one_pressure_make_one_nozzle(self) -> None:
        shuffled = (ROWS[2], ROWS[0], ROWS[1])

        (nozzle,) = nozzles_of(shuffled)

        assert nozzle.rows == ROWS

    def test_a_product_at_two_pressures_makes_two_nozzles(self) -> None:
        other = _mp2000(90, 5.0, 1.0, pressure_bar=2.0)

        nozzles = nozzles_of((*ROWS, other))

        assert sorted(len(nozzle.rows) for nozzle in nozzles) == [1, 3]
        assert {(nozzle.sku, nozzle.pressure_bar) for nozzle in nozzles} == {
            ("MP2000-90", 3.0),
            ("MP2000-90", 2.0),
        }

def _hunter_mp2000() -> Nozzle:
    """MP2000-90 at 3.0 bar, from the offered rows of the Hunter catalog."""
    types = offered(SprinklerCatalog().load("hunter"))
    (nozzle,) = nozzles_of(
        tuple(t for t in types if t.sku == "MP2000-90" and t.pressure_bar == 3.0)
    )
    return nozzle


class TestTheHunterCatalog:
    def test_mp2000_at_3_bar_set_to_135_degrees_throws_6_1_m_and_draws_2_48_l_per_min(self) -> None:
        setting = _hunter_mp2000().at(math.radians(135))

        assert setting is not None
        assert setting.radius_m == pytest.approx(6.1)
        assert setting.flow_lpm == pytest.approx((1.74 + 3.22) / 2)
        assert setting.type_id == "hunter:MP2000-90@135deg@3bar"
