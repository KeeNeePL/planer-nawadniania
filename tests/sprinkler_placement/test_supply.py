"""What a supply lets placement offer: its pressure, a zone's flow and a head's flow."""

from __future__ import annotations

import math

import pytest

from sprinkler_placement.domain import SprinklerType
from sprinkler_placement.supply import SupplyLimits, SupplyShortfall


def _type(name: str, pressure_bar: float | None, flow_lpm: float | None) -> SprinklerType:
    return SprinklerType(
        name, 3.0, math.pi, cost=100, family="f", pressure_bar=pressure_bar, flow_lpm=flow_lpm
    )


class TestTheLimits:
    def test_a_zone_draws_the_whole_flow_and_a_head_half_of_that_unless_told_otherwise(self) -> None:
        supply = SupplyLimits(flow_lpm=20, pressure_bar=3.0)

        assert supply.zone_flow_lpm == pytest.approx(20)
        assert supply.head_flow_lpm == pytest.approx(10)

    @pytest.mark.parametrize("flow_lpm, pressure_bar", [(0, 3.0), (-1, 3.0), (20, 0), (20, -0.5), (math.inf, 3.0), (20, math.nan)])
    def test_a_flow_or_pressure_that_is_not_positive_is_refused(self, flow_lpm: float, pressure_bar: float) -> None:
        with pytest.raises(ValueError):
            SupplyLimits(flow_lpm=flow_lpm, pressure_bar=pressure_bar)

class TestWhatRuns:
    supply = SupplyLimits(flow_lpm=20, pressure_bar=2.5)

    def test_a_type_above_the_supply_pressure_does_not(self) -> None:
        assert not self.supply.runs(_type("above", 2.6, 3.0))

    def test_a_type_drawing_more_than_the_head_limit_does_not(self) -> None:
        assert not self.supply.runs(_type("thirsty", 2.0, 10.1))

    def test_a_type_that_states_no_pressure_or_flow_is_not_ruled_out(self) -> None:
        assert self.supply.runs(_type("bare", None, None))

    def test_runnable_keeps_the_types_that_run_in_their_order(self) -> None:
        types = (_type("a", 3.0, 1.0), _type("b", 2.0, 1.0), _type("c", 2.0, 11.0), _type("d", 1.0, 7.0))

        assert [t.type_id for t in self.supply.runnable(types)] == ["b", "d"]


class TestWhenNothingRuns:
    def test_a_pressure_below_every_type_says_the_lowest_pressure_a_type_needs(self) -> None:
        supply = SupplyLimits(flow_lpm=20, pressure_bar=0.8)

        shortfall = supply.shortfall((_type("a", 3.0, 1.0), _type("b", 1.5, 1.0), _type("c", 2.0, 1.0)))

        assert shortfall == SupplyShortfall("pressure_too_low", needed=1.5)

    def test_a_flow_too_small_for_any_type_says_the_flow_the_least_thirsty_one_needs(self) -> None:
        supply = SupplyLimits(flow_lpm=1.0, pressure_bar=3.0)

        shortfall = supply.shortfall((_type("a", 3.0, 3.0), _type("b", 2.0, 0.75), _type("c", 2.0, 5.0)))

        # 0.75 l/min is half of 1.5 l/min.
        assert shortfall == SupplyShortfall("flow_too_low", needed=pytest.approx(1.5))

def _row(sku: str, degrees: int, flow_lpm: float, high: int = 210, pressure_bar: float = 2.5) -> SprinklerType:
    """One published row of an adjustable nozzle that opens up to ``high`` degrees."""
    return SprinklerType(
        f"{sku}@{degrees}",
        4.0,
        math.radians(degrees),
        cost=100,
        sku=sku,
        family="f",
        pressure_bar=pressure_bar,
        flow_lpm=flow_lpm,
        arc_max_rad=math.radians(high),
    )


class TestAnAdjustableNozzleWhoseWideRowsAreDropped:
    """Opened between two published arcs a nozzle draws more than the narrower row's flow, so a
    nozzle is not opened wider than the widest of its rows that runs."""

    # A head limit of 5 l/min: the 210 degree row draws 8, the 90 and 180 degree ones less.
    supply = SupplyLimits(flow_lpm=13.4, pressure_bar=3.0)

    def test_the_nozzle_is_not_opened_wider_than_its_widest_row_that_runs(self) -> None:
        rows = (_row("adj", 90, 3.0), _row("adj", 180, 4.5), _row("adj", 210, 8.0))

        kept = self.supply.runnable(rows)

        assert [row.type_id for row in kept] == ["adj@90", "adj@180"]
        assert {round(math.degrees(row.arc_max_rad)) for row in kept} == {180}

    def test_rows_dropped_for_pressure_do_not_narrow_the_nozzle_at_another_pressure(self) -> None:
        low = (_row("adj", 90, 3.0, pressure_bar=2.0), _row("adj", 210, 4.0, pressure_bar=2.0))
        high = (_row("adj", 90, 3.0, pressure_bar=3.5), _row("adj", 210, 4.0, pressure_bar=3.5))

        kept = self.supply.runnable((*low, *high))

        assert [row.type_id for row in kept] == ["adj@90", "adj@210"]
        assert all(row.pressure_bar == 2.0 for row in kept)
        assert {round(math.degrees(row.arc_max_rad)) for row in kept} == {210}
