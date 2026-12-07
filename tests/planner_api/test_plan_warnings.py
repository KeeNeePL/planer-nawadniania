"""What the dialog before the shopping list says is worth checking in a plan: each warning once."""

from __future__ import annotations

from dataclasses import replace

import pytest
from shapely.geometry import box

from planner_api.layout import LayoutFinding, LayoutZone, layout_area_of
from planner_api.pipes import PipeNetwork, Pipes
from planner_api.plan_warnings import PlanWarning, plan_warnings
from planner_api.store import StoredLayers
from sprinkler_placement.domain import Area
from tests.planner_api.canned import ORIGIN_X, ORIGIN_Y, SPRAY, head, layers_of, plan_of

LAWN_M2 = 100.0


def _warnings(layers: StoredLayers) -> list[PlanWarning]:
    return plan_warnings(plan_of(layers), LAWN_M2)


def _kinds(layers: StoredLayers) -> list[str]:
    return [warning.kind for warning in _warnings(layers)]


def _with(layers: StoredLayers, **changes) -> StoredLayers:
    return replace(layers, layout=replace(layers.layout, **changes))


@pytest.fixture
def clean() -> StoredLayers:
    # Three sprays that water everything but the lawn the test says is dry, with pipes laid for them.
    layers = layers_of([head(3, 3), head(6, 3), head(9, 3)])
    laid = Pipes((PipeNetwork(1, ((500_001, 300_001), (500_003, 300_003), (500_006, 300_003), (500_009, 300_003)), ((0, 1), (1, 2), (2, 3))),))
    return replace(_with(layers, findings=(), dry_area_m2=0.0, zone_flow_limit_lpm=None), pipes=laid)


def test_a_plan_that_is_fine_has_nothing_to_say(clean: StoredLayers) -> None:
    assert _warnings(clean) == []


class TestDryLawn:
    @pytest.mark.parametrize(
        ("dry_m2", "kinds"),
        [(0.0, []), (2.0, []), (2.5, ["dry_lawn"]), (10.0, ["dry_lawn"]), (10.5, ["dry_lawn_much"])],
        ids=["none", "2 percent", "over 2 percent", "10 percent", "over 10 percent"],
    )
    def test_is_judged_by_its_share_of_the_lawn(self, clean: StoredLayers, dry_m2: float, kinds: list[str]) -> None:
        assert _kinds(_with(clean, dry_area_m2=dry_m2)) == kinds

    def test_names_the_area_and_the_share_and_the_big_tier_says_so_in_words(self, clean: StoredLayers) -> None:
        (small,) = _warnings(_with(clean, dry_area_m2=12.6 - 7))
        (big,) = _warnings(_with(clean, dry_area_m2=12.6))

        assert "12,6 m²" in big.text and "13%" in big.text
        assert "To dużo" in big.text and "To dużo" not in small.text

    def test_a_garden_with_no_lawn_has_no_share_to_judge(self, clean: StoredLayers) -> None:
        assert plan_warnings(plan_of(_with(clean, dry_area_m2=5.0)), 0.0) == []


def test_a_stale_plan_says_it_does_not_follow_the_latest_changes(clean: StoredLayers) -> None:
    assert _kinds(replace(clean, stale=True)) == ["stale_plan"]


def test_head_findings_are_counted_once_per_kind(clean: StoredLayers) -> None:
    findings = (
        LayoutFinding("h1", "crowded", "h2"),
        LayoutFinding("h2", "crowded", "h1"),
        LayoutFinding("h3", "no_partner"),
        LayoutFinding("h1", "wets_blocker", None, ("bed",)),
        LayoutFinding("h2", "no_zone"),
    )

    warnings = _warnings(_with(clean, findings=findings))

    assert [warning.kind for warning in warnings] == ["no_partner", "crowded", "wets_blocker", "no_zone"]
    assert "2" in next(warning.text for warning in warnings if warning.kind == "crowded")


class TestZoneFindings:
    def test_a_zone_over_the_flow_is_named(self, clean: StoredLayers) -> None:
        heavy = LayoutZone(1, ("h1", "h2", "h3"), "spray", 2.0, 40.0, 10.0, 11.5)

        warnings = _warnings(_with(clean, zones=(heavy,), zone_flow_limit_lpm=26.0))

        assert [warning.kind for warning in warnings] == ["over_flow"]
        assert warnings[0].text.startswith("Sekcja 1:")

    def test_a_zone_of_mixed_rates_is_named(self, clean: StoredLayers) -> None:
        mixed = LayoutZone(1, ("h1", "h2", "h3"), "spray", 2.0, 10.0, 10.0, 30.0)

        warnings = _warnings(_with(clean, zones=(mixed,)))

        assert [warning.kind for warning in warnings] == ["mixed_rates"]
        assert warnings[0].text.startswith("Sekcja 1:")

    def test_a_zone_of_several_operating_points_is_named(self, clean: StoredLayers) -> None:
        # Two heads of the spray the zone was cut for and a third of the same spray at another pressure.
        zone = LayoutZone(1, ("h1", "h2", "h3"), "spray", 2.0, 3.0, 10.0, 10.0)
        heads = (*clean.layout.heads[:2], replace(clean.layout.heads[2], pressure_bar=3.0))

        warnings = _warnings(_with(clean, heads=heads, zones=(zone,)))

        assert [warning.kind for warning in warnings] == ["mixed_operating_points"]
        assert warnings[0].text.startswith("Sekcja 1:")
        assert "regulator ciśnienia" in warnings[0].text

    @staticmethod
    def _areas(*columns: tuple[float, float], piece: tuple[int, ...] = (1, 1)) -> tuple:
        return tuple(
            layout_area_of(Area(box(ORIGIN_X + left, ORIGIN_Y, ORIGIN_X + right, ORIGIN_Y + 6), piece[index], SPRAY))
            for index, (left, right) in enumerate(columns)
        )

    @pytest.mark.parametrize(
        ("columns", "piece"),
        [([(0, 7), (8, 14)], (1, 1)), ([(0, 7), (7, 14)], (1, 2))],
        ids=["across a gap", "on two lawn pieces"],
    )
    def test_a_zone_whose_heads_stand_on_separate_parts_of_the_lawn_is_named(
        self, clean: StoredLayers, columns: list[tuple[float, float]], piece: tuple[int, ...]
    ) -> None:
        warnings = _warnings(_with(clean, areas=self._areas(*columns, piece=piece)))

        assert [warning.kind for warning in warnings] == ["unjoined_areas"]
        assert warnings[0].text.startswith("Sekcja 1:")
        assert "oddzielnych częściach trawnika" in warnings[0].text and "rura" in warnings[0].text

    def test_areas_sharing_a_seam_and_a_layout_without_areas_are_not_named(self, clean: StoredLayers) -> None:
        assert _kinds(_with(clean, areas=self._areas((0, 7), (7, 14)))) == []
        assert _kinds(_with(clean, areas=())) == []


class TestPipes:
    def test_pipes_not_laid_or_outdated_say_the_list_has_none_and_are_not_judged(self, clean: StoredLayers) -> None:
        (missing,) = _warnings(replace(clean, pipes=None))
        (outdated,) = _warnings(replace(clean, pipes=Pipes((PipeNetwork(1, (), ()),), outdated=True)))

        assert (missing.kind, outdated.kind) == ("no_pipes", "no_pipes")
        assert "nie obejmuje rur" in missing.text
        assert "do przeliczenia" in outdated.text

    def test_heads_off_their_pipe_are_counted_once(self, clean: StoredLayers) -> None:
        warnings = _warnings(replace(clean, pipes=Pipes((PipeNetwork(1, (), ()),))))

        assert [warning.kind for warning in warnings] == ["head_unconnected"]
        assert "3" in warnings[0].text

    def test_a_pipe_drawn_across_the_ground_the_owner_cut_away_is_named(self, clean: StoredLayers) -> None:
        garden = replace(plan_of(clean).garden, trimmed_parcel=box(ORIGIN_X, ORIGIN_Y, ORIGIN_X + 7, ORIGIN_Y + 6))

        warnings = plan_warnings(plan_of(clean, garden), LAWN_M2)

        assert [(warning.kind, warning.text) for warning in warnings] == [("outside_garden", "Rura sekcji 1 biegnie przez obszar poza ogrodem.")]


def test_the_gravest_come_first_and_the_missing_pipes_before_the_rest_of_them(clean: StoredLayers) -> None:
    layers = replace(_with(clean, dry_area_m2=20.0, findings=(LayoutFinding("h3", "no_partner"),)), stale=True, pipes=None)

    assert _kinds(layers) == ["stale_plan", "no_pipes", "dry_lawn_much", "no_partner"]
