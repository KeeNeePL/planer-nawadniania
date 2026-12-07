"""A head carries the throw it is set to: the nozzle's catalog throw, or less by its radius reduction."""

from __future__ import annotations

import math
from dataclasses import replace

import pytest

from planner_api.heads import (
    ArcUnavailableError,
    HeadSpec,
    ThrowOutOfRangeError,
    UnknownNozzleError,
    placement_of,
)
from sprinkler_placement.domain import SprinklerType

# TURN throws 4 m at 90° and 3.8 m at 180° and may be turned down by a quarter; FIXED may not.
CATALOG = (
    *(
        SprinklerType(
            f"turn@{arc}",
            throw,
            math.radians(arc),
            1000,
            "acme",
            "TURN",
            "rotor",
            2.8,
            1.5,
            14.0,
            12.0,
            radius_reduction_max=0.25,
        )
        for arc, throw in ((90, 4.0), (180, 3.8))
    ),
    SprinklerType("fixed", 3.0, math.tau, 500, "acme", "FIXED", "spray", 2.0, 1.0, 10.0, 11.5),
)


def _spec(nozzle: str = "TURN", arc: float = 90.0, throw: float | None = None, pressure: float = 2.8) -> HeadSpec:
    return HeadSpec("h1", 10.0, 20.0, nozzle, pressure, 45.0, arc, throw)


class TestTheThrowOfAHead:
    def test_is_the_nozzles_throw_when_the_owner_gives_none_or_the_catalog_throw(self) -> None:
        assert placement_of(_spec(), CATALOG).throw_m == 4.0
        assert placement_of(_spec(throw=4.0), CATALOG).throw_m == 4.0

    def test_may_be_turned_down_and_keeps_everything_else_of_the_row(self) -> None:
        placement = placement_of(_spec(throw=3.2), CATALOG)

        sprinkler = placement.configuration.sprinkler_type
        row = CATALOG[0]
        assert placement.throw_m == 3.2
        assert sprinkler == replace(row, radius_m=3.2)
        assert (sprinkler.type_id, sprinkler.cost, sprinkler.flow_lpm) == (row.type_id, row.cost, row.flow_lpm)

    def test_is_judged_against_the_catalog_throw_at_its_own_arc_or_the_shorter_of_the_two_nearest(self) -> None:
        # 180° throws 3.8 m, so 2.85 m is the shortest there; 135° lies between 90° (4 m) and 180° and takes the shorter.
        assert placement_of(_spec(arc=180.0, throw=2.85), CATALOG).throw_m == 2.85
        assert placement_of(_spec(arc=135.0, throw=2.85), CATALOG).throw_m == 2.85
        with pytest.raises(ThrowOutOfRangeError):
            placement_of(_spec(arc=180.0, throw=2.8), CATALOG)

    @pytest.mark.parametrize("throw", [2.9, 4.1, 0.0, -1.0, math.inf])
    def test_outside_the_adjustment_range_is_refused_not_clamped(self, throw: float) -> None:
        with pytest.raises(ThrowOutOfRangeError):
            placement_of(_spec(throw=throw), CATALOG)

    def test_of_a_nozzle_without_a_reduction_is_its_catalog_throw_only(self) -> None:
        assert placement_of(_spec("FIXED", 360.0, 3.0, 2.0), CATALOG).throw_m == 3.0
        with pytest.raises(ThrowOutOfRangeError):
            placement_of(_spec("FIXED", 360.0, 2.9, 2.0), CATALOG)

    def test_does_not_hide_an_unknown_nozzle_or_arc(self) -> None:
        with pytest.raises(UnknownNozzleError):
            placement_of(_spec("NOPE", throw=3.0), CATALOG)
        with pytest.raises(ArcUnavailableError):
            placement_of(_spec(arc=300.0, throw=3.0), CATALOG)
