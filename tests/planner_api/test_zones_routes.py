"""Editing a plan's zones by hand through the API: reassigning heads, adding and deleting zones, what is wrong with them."""

from __future__ import annotations

import math
from dataclasses import replace

import pytest
from fastapi.testclient import TestClient
from shapely.geometry import box

from planner_api.jobs import SolveJobs
from planner_api.layout import layout_area_of
from planner_api.store import LayerStates, PlanStore, StoredLayers
from sprinkler_placement.domain import Area, OperatingPoint, SprinklerType
from tests.planner_api.canned import BIG, ORIGIN_X, ORIGIN_Y, TYPES, client_for, head, head_body, layers_of, three_heads

# A fixed spray that applies four times what the others do: it cannot share a zone with them.
FAST = SprinklerType("fast", 3.0, math.tau, 500, "acme", "FAST", "spray", 2.0, 1.0, 40.0, 46.0)
# The same spray run at a higher pressure: another operating point, with the rate of the others.
SPRAY_AT_3_BAR = SprinklerType("spray-f@3", 3.0, math.tau, 500, "acme", "SPRAY-F", "spray", 3.0, 1.0, 10.0, 11.5)


def _client(store: PlanStore, jobs: SolveJobs, layers: StoredLayers | None) -> TestClient:
    return client_for(store, jobs, layers, types=(*TYPES, FAST, SPRAY_AT_3_BAR))


def _put(client: TestClient, *zones: list[str]):
    return client.put("/api/plans/p1/zones", json={"zones": [{"headIds": ids} for ids in zones]})


def _layers(client: TestClient) -> dict:
    return client.get("/api/plans/p1").json()["layers"]


def _kinds(response) -> list[tuple[int, str]]:
    return [(finding["zoneNumber"], finding["kind"]) for finding in response.json()["zoneFindings"]]


class TestReassigningHeads:
    def test_moves_a_head_to_another_zone_numbered_in_the_order_sent_and_counts_the_layer_as_edited(
        self, store: PlanStore, jobs: SolveJobs
    ) -> None:
        client = _client(store, jobs, three_heads())
        before = _layers(client)

        after = _put(client, ["h3"], ["h1", "h2"])

        assert after.status_code == 200, after.text
        zones = after.json()["zones"]
        assert [(zone["number"], zone["headIds"], zone["flowLpm"]) for zone in zones] == [(1, ["h3"], 1.0), (2, ["h1", "h2"], 2.0)]
        assert (zones[1]["family"], zones[1]["pressureBar"]) == ("spray", 2.0)
        assert (zones[1]["precipSquareMinMmh"], zones[1]["precipSquareMaxMmh"]) == (10.0, 10.0)
        assert after.json()["states"] == {"heads": "auto", "zones": "edited", "pipes": "auto"}
        assert _layers(client)["states"]["zones"] == "edited"
        for key in ("heads", "dryAreaM2", "dryCells", "onceCells", "costPln"):
            assert after.json()[key] == before[key]


class TestAddingAndDeletingZones:
    def test_a_zone_may_be_empty_and_deleting_every_zone_is_allowed(self, store: PlanStore, jobs: SolveJobs) -> None:
        client = _client(store, jobs, three_heads())

        zones = _put(client, ["h1", "h2", "h3"], []).json()["zones"]
        none = _put(client)

        assert [(zone["number"], zone["headIds"], zone["flowLpm"]) for zone in zones] == [(1, ["h1", "h2", "h3"], 3.0), (2, [], 0.0)]
        assert (zones[1]["family"], zones[1]["pressureBar"]) == ("", None)
        assert (none.status_code, none.json()["zones"]) == (200, [])
        assert sorted(finding["headId"] for finding in none.json()["findings"]) == ["h1", "h2", "h3"]

    def test_the_heads_of_a_deleted_zone_are_left_without_a_zone_until_put_back(self, store: PlanStore, jobs: SolveJobs) -> None:
        client = _client(store, jobs, three_heads())

        after = _put(client, ["h1", "h2"]).json()
        back = _put(client, ["h1", "h2", "h3"]).json()

        assert [zone["headIds"] for zone in after["zones"]] == [["h1", "h2"]]
        assert [(finding["headId"], finding["kind"]) for finding in after["findings"]] == [("h3", "no_zone")]
        assert back["findings"] == []

    def test_the_findings_about_heads_are_kept(self, store: PlanStore, jobs: SolveJobs) -> None:
        # Two heads so close that each is crowded by the other.
        client = _client(store, jobs, layers_of([head(3, 3), head(3.5, 3)]))
        before = _layers(client)["findings"]
        assert {finding["kind"] for finding in before} == {"crowded"}

        assert _put(client, ["h1"], ["h2"]).json()["findings"] == before


class TestWhatIsWrongWithAZone:
    def test_a_fresh_plan_has_nothing_wrong(self, store: PlanStore, jobs: SolveJobs) -> None:
        assert _layers(_client(store, jobs, three_heads()))["zoneFindings"] == []

    def test_a_zone_over_the_supply_flow(self, store: PlanStore, jobs: SolveJobs) -> None:
        client = _client(store, jobs, layers_of([head(3, 3, BIG), head(6, 3, BIG), head(9, 3, BIG)]))  # draws 12 l/min each; a zone may draw 35

        after = _put(client, ["h1", "h2", "h3"], []).json()

        assert [(finding["zoneNumber"], finding["kind"]) for finding in after["zoneFindings"]] == [(1, "over_flow")]
        assert "35" in after["zoneFindings"][0]["text"]

    def test_heads_that_apply_very_different_rates_follow_the_zone_when_it_is_renumbered(
        self, store: PlanStore, jobs: SolveJobs
    ) -> None:
        client = _client(store, jobs, layers_of([head(3, 3), head(6, 3), head(9, 3, FAST)]))

        assert _kinds(_put(client, ["h1", "h2", "h3"])) == [(1, "mixed_rates")]
        assert _kinds(_put(client, ["h1"], ["h2", "h3"])) == [(2, "mixed_rates")]


class TestAZoneOfSeveralOperatingPoints:
    """A zone the owner gathers or edits by hand may hold heads of several families and pressures."""

    def test_swapping_a_nozzle_to_another_operating_point_in_an_edited_zone_and_back(self, store: PlanStore, jobs: SolveJobs) -> None:
        client = _client(store, jobs, layers_of([head(3, 3), head(6, 3)], LayerStates(heads="auto", zones="edited")))
        assert _layers(client)["zoneFindings"] == []

        def swap(nozzle: str, pressure: float):
            heads = [
                {key: h[key] for key in ("id", "x", "y", "nozzleId", "pressureBar", "orientationDeg", "arcDeg")}
                for h in _layers(client)["heads"]
            ]
            heads[1].update(nozzleId=nozzle, pressureBar=pressure)
            return client.put("/api/plans/p1/layers", json={"heads": heads})

        assert _kinds(swap("BIG", 3.0)) == [(1, "mixed_operating_points")]
        assert _kinds(swap("SPRAY-F", 3.0)) == [(1, "mixed_operating_points")]
        assert swap("SPRAY-F", 2.0).json()["zoneFindings"] == []


class TestAZoneOnSeparatePartsOfTheLawn:
    """A zone the owner gathers across ground that is not lawn is warned about, as the Sekcje step shows it."""

    @staticmethod
    def _client(store: PlanStore, jobs: SolveJobs, *columns: tuple[float, float]) -> TestClient:
        layers = three_heads()
        areas = tuple(
            layout_area_of(Area(box(ORIGIN_X + left, ORIGIN_Y, ORIGIN_X + right, ORIGIN_Y + 6), 1, OperatingPoint("spray", 2.0)))
            for left, right in columns
        )
        return _client(store, jobs, replace(layers, layout=replace(layers.layout, areas=areas)))

    def test_a_head_gathered_in_from_across_a_path_is_named_and_the_finding_is_kept_with_the_plan(
        self, store: PlanStore, jobs: SolveJobs
    ) -> None:
        client = self._client(store, jobs, (0, 7), (8, 14))

        after = _put(client, ["h1", "h2", "h3"])

        assert _kinds(after) == [(1, "unjoined_areas")]
        assert "oddzielnych częściach trawnika" in after.json()["zoneFindings"][0]["text"]
        assert _layers(client)["zoneFindings"] == after.json()["zoneFindings"]


class TestWhatIsRefused:
    def test_a_head_the_plan_does_not_have_or_in_two_zones_leaves_the_plan_as_it_was(self, store: PlanStore, jobs: SolveJobs) -> None:
        client = _client(store, jobs, three_heads())
        before = _layers(client)

        unknown = _put(client, ["h1", "h9"])
        twice = _put(client, ["h1", "h2"], ["h2", "h3"])

        assert (unknown.status_code, unknown.json()["detail"]) == (422, {"code": "head_unknown"})
        assert (twice.status_code, twice.json()["detail"]) == (422, {"code": "head_in_two_zones"})
        assert _layers(client) == before

    def test_a_plan_without_layers_or_a_stale_one_is_not_edited(self, store: PlanStore, jobs: SolveJobs) -> None:
        none = _put(_client(store, jobs, None), ["h1"])
        stale = _put(_client(store, jobs, three_heads(stale=True)), ["h1", "h2", "h3"])

        assert (none.status_code, none.json()["detail"]) == (409, {"code": "no_layers"})
        assert (stale.status_code, stale.json()["detail"]) == (409, {"code": "plan_stale"})

    def test_a_plan_is_not_edited_while_a_solve_runs(self, store: PlanStore, jobs: SolveJobs) -> None:
        client = _client(store, jobs, three_heads())
        assert client.post("/api/plans/p1/solve").status_code == 201

        response = _put(client, ["h1", "h2", "h3"])

        assert (response.status_code, response.json()["detail"]) == (409, {"code": "solve_running"})


class TestHeadEditsAfterwards:
    def test_a_head_added_after_the_zones_were_edited_is_in_none_and_a_swapped_nozzle_changes_the_flow_of_its_zone(
        self, store: PlanStore, jobs: SolveJobs
    ) -> None:
        client = _client(store, jobs, three_heads())
        _put(client, ["h1", "h2", "h3"], [])
        heads = [head_body(f"h{n}", 3 * n, 3) for n in (1, 2, 3, 4)]

        added = client.put("/api/plans/p1/layers", json={"heads": heads}).json()
        heads[2] = head_body("h3", 9, 3, nozzle="SPRAY-A", arc=180.0)
        swapped = client.put("/api/plans/p1/layers", json={"heads": heads[:3]}).json()

        assert [zone["headIds"] for zone in added["zones"]] == [["h1", "h2", "h3"], []]
        assert [(finding["headId"], finding["kind"]) for finding in added["findings"] if finding["kind"] == "no_zone"] == [("h4", "no_zone")]
        assert added["states"] == {"heads": "edited", "zones": "edited", "pipes": "auto"}
        assert swapped["zones"][0]["flowLpm"] == pytest.approx(2.0 + 1.0)
        assert swapped["zoneFindings"] == []


class TestDerivingTheZonesAgain:
    def test_cuts_them_over_the_stored_areas_makes_them_automatic_and_puts_a_head_without_a_zone_in_one(
        self, store: PlanStore, jobs: SolveJobs
    ) -> None:
        client = _client(store, jobs, replace(three_heads(), states=LayerStates(heads="edited", zones="edited")))
        _put(client, ["h1"], ["h2"], ["h3"])

        after = client.post("/api/plans/p1/zones/derive")

        assert after.status_code == 200, after.text
        assert [zone["headIds"] for zone in after.json()["zones"]] == [["h1", "h2", "h3"]]
        assert after.json()["states"] == {"heads": "edited", "zones": "auto", "pipes": "auto"}
        assert _layers(client)["states"]["zones"] == "auto"
        _put(client, ["h1", "h2"])
        assert client.post("/api/plans/p1/zones/derive").json()["findings"] == []

    def test_is_refused_on_a_stale_plan(self, store: PlanStore, jobs: SolveJobs) -> None:
        client = _client(store, jobs, three_heads(stale=True))

        response = client.post("/api/plans/p1/zones/derive")

        assert (response.status_code, response.json()["detail"]) == (409, {"code": "plan_stale"})
