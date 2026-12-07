"""Editing a plan's heads by hand through the API: the evaluation they get, the zones that follow, what is refused."""

from __future__ import annotations

import math
from dataclasses import replace

import pytest
from fastapi.testclient import TestClient
from shapely.geometry import box

from planner_api.jobs import SolveJobs
from planner_api.layout import LayoutZone, layout_area_of
from planner_api.store import LayerStates, PlanStore
from planner_api.supply import known_supply
from sprinkler_placement.domain import Area
from tests.planner_api.canned import (
    ORIGIN_X,
    ORIGIN_Y,
    ROTOR,
    SPRAY,
    TURNABLE,
    TYPES,
    client_for,
    head,
    head_body,
    layers_of,
)


def _put(client: TestClient, *heads: dict):
    return client.put("/api/plans/p1/layers", json={"heads": list(heads)})


def _layers(client: TestClient) -> dict:
    return client.get("/api/plans/p1").json()["layers"]


def _turn(x: float, y: float, throw: float | None) -> dict:
    """The turnable head, with the throw the owner set it to, if any."""
    body = head_body("h1", x, y, nozzle="TURN", arc=90.0)
    return body if throw is None else {**body, "throwM": throw}


class TestMovingAHead:
    @pytest.fixture
    def client(self, store: PlanStore, jobs: SolveJobs) -> TestClient:
        return client_for(store, jobs, layers_of([head(3, 3), head(6, 3)]))

    def test_changes_the_streams_and_counts_the_heads_layer_as_edited_by_hand(self, client: TestClient) -> None:
        before = _layers(client)
        assert before["states"] == {"heads": "auto", "zones": "auto", "pipes": "auto"}

        moved = _put(client, head_body("h1", 3, 3), head_body("h2", 11, 3))

        assert moved.status_code == 200, moved.text
        after = moved.json()
        assert all(after[key] != before[key] for key in ("dryAreaM2", "onceAreaM2", "dryCells", "onceCells"))
        assert after["states"] == {"heads": "edited", "zones": "auto", "pipes": "auto"}
        assert _layers(client) == after
        assert [(h["id"], h["x"] - ORIGIN_X, h["y"] - ORIGIN_Y) for h in after["heads"]] == [("h1", 3, 3), ("h2", 11, 3)]

    def test_the_cost_follows_the_nozzles_and_a_head_throws_what_its_nozzle_publishes_at_the_arc(self, client: TestClient) -> None:
        after = _put(client, head_body("h1", 3, 3), head_body("h2", 6, 3, nozzle="SPRAY-A", arc=180.0)).json()
        between = _put(client, head_body("h1", 3, 3, nozzle="SPRAY-A", arc=135.0)).json()

        assert after["costPln"] == pytest.approx((500 + 580) / 100)
        # Set between 90° and 180° a head throws the shorter of their throws.
        assert [(h["throwM"], h["arcDeg"]) for h in after["heads"]] == [(3.0, 360.0), (3.2, 180.0)]
        assert [(h["throwM"], h["arcDeg"]) for h in between["heads"]] == [(3.2, 135.0)]


class TestAHeadTurnedDown:
    """A head set below its catalog throw keeps that throw through saving, reloading and editing."""

    @pytest.fixture
    def client(self, store: PlanStore, jobs: SolveJobs) -> TestClient:
        turned = replace(TURNABLE, radius_m=3.2)
        return client_for(store, jobs, layers_of([head(3, 3, turned), head(6, 3)]), types=(*TYPES, TURNABLE))

    def test_the_throw_survives_saving_an_edit_that_sends_it_back_and_deriving_the_zones_again(self, client: TestClient) -> None:
        heads = _layers(client)["heads"]
        assert [h["throwM"] for h in heads] == [3.2, 3.0]
        sent = [{**h, "x": h["x"] + 0.5} if h["id"] == "h2" else h for h in heads]

        edited = client.put("/api/plans/p1/layers", json={"heads": sent})

        assert [(h["id"], h["nozzleId"], h["throwM"]) for h in edited.json()["heads"]] == [("h1", "TURN", 3.2), ("h2", "SPRAY-F", 3.0)]
        derived = client.post("/api/plans/p1/zones/derive")
        assert [h["throwM"] for h in derived.json()["heads"]] == [3.2, 3.0]

    def test_is_judged_at_the_set_throw_and_costs_what_its_row_costs(self, client: TestClient) -> None:
        turned = _put(client, _turn(7, 3, 3.0)).json()
        full = _put(client, _turn(7, 3, None)).json()

        assert (turned["heads"][0]["throwM"], full["heads"][0]["throwM"]) == (3.0, 4.0)
        assert turned["costPln"] == full["costPln"] == pytest.approx(9.0)
        assert turned["dryAreaM2"] > full["dryAreaM2"]

    @pytest.mark.parametrize(
        "sent",
        [_turn(7, 3, 2.9), _turn(7, 3, 4.1), {**head_body("h1", 3, 3), "throwM": 2.5}],
        ids=["shorter than the reduction allows", "longer than the catalog throw", "a nozzle without a reduction"],
    )
    def test_a_throw_outside_what_the_nozzle_allows_is_refused_not_clamped(self, client: TestClient, sent: dict) -> None:
        response = _put(client, sent)

        assert (response.status_code, response.json()["detail"]) == (422, {"code": "throw_out_of_range"})
        assert [h["throwM"] for h in _layers(client)["heads"]] == [3.2, 3.0]


class TestTheZonesThatFollow:
    @pytest.fixture
    def client(self, store: PlanStore, jobs: SolveJobs) -> TestClient:
        return client_for(store, jobs, layers_of([head(3, 3), head(6, 3)]))

    def test_automatic_zones_are_cut_again_a_head_added_joins_a_zone_and_one_of_another_operating_point_is_alone(
        self, client: TestClient
    ) -> None:
        assert len(_layers(client)["zones"]) == 1

        added = _put(client, head_body("h1", 3, 3), head_body("h2", 6, 3, nozzle="SPRAY-A", arc=180.0), head_body("h3", 9, 3)).json()
        rotor = _put(client, head_body("h1", 3, 3), head_body("h2", 6, 3, nozzle="BIG", pressureBar=3.0)).json()

        assert [zone["headIds"] for zone in added["zones"]] == [["h1", "h2", "h3"]]
        assert added["zones"][0]["flowLpm"] == pytest.approx(3.0)
        assert sorted(zone["headIds"] for zone in rotor["zones"]) == [["h1"], ["h2"]]
        assert {(zone["family"], zone["pressureBar"]) for zone in rotor["zones"]} == {("spray", 2.0), ("rotor", 3.0)}
        assert rotor["states"]["zones"] == "auto"

    def test_a_deleted_head_leaves_its_zone(self, client: TestClient) -> None:
        after = _put(client, head_body("h2", 6, 3)).json()

        assert [zone["headIds"] for zone in after["zones"]] == [["h2"]]

    def test_zones_edited_by_hand_are_left_alone_a_deleted_head_leaves_them_and_a_new_head_is_in_none(
        self, store: PlanStore, jobs: SolveJobs
    ) -> None:
        layers = layers_of([head(3, 3), head(6, 3)], LayerStates(heads="auto", zones="edited"))
        by_hand = (
            LayoutZone(1, ("h1",), "spray", 2.0, 1.0, 10.0, 10.0),
            LayoutZone(2, ("h2",), "spray", 2.0, 1.0, 10.0, 10.0),
        )
        client = client_for(store, jobs, replace(layers, layout=replace(layers.layout, zones=by_hand)))

        moved = _put(client, head_body("h1", 3, 3), head_body("h2", 6, 3.5)).json()
        client = client_for(store, jobs, layers)
        changed = _put(client, head_body("h2", 6, 3), head_body("h3", 9, 3)).json()

        assert [(zone["number"], zone["headIds"]) for zone in moved["zones"]] == [(1, ["h1"]), (2, ["h2"])]
        assert moved["states"] == {"heads": "edited", "zones": "edited", "pipes": "auto"}
        assert [zone["headIds"] for zone in changed["zones"]] == [["h2"]]
        assert [(finding["headId"], finding["kind"]) for finding in changed["findings"]] == [("h3", "no_zone")]


class TestWhatIsWrongWithAHead:
    def test_each_finding_names_its_heads_and_is_kept_with_the_plan_and_nothing_blocks_saving(self, store: PlanStore, jobs: SolveJobs) -> None:
        client = client_for(store, jobs, layers_of([head(3, 3), head(6, 3)]))

        assert _put(client, head_body("h1", 3, 3), head_body("h2", 6, 3)).json()["findings"] == []

        def kinds(*heads: dict) -> list[tuple]:
            findings = _put(client, *heads).json()["findings"]
            assert all(finding["text"] for finding in findings)
            return [(f["headId"], f["kind"], f["otherHeadId"]) for f in findings]

        assert kinds(head_body("h1", 3, 3), head_body("h2", 10, 3)) == [
            ("h1", "no_partner", None),
            ("h2", "no_partner", None),
        ]
        assert kinds(head_body("h1", 4, 3), head_body("h2", 5, 3)) == [("h1", "crowded", "h2"), ("h2", "crowded", "h1")]
        wets = _put(client, head_body("h1", 1, 3), head_body("h2", 4, 3)).json()["findings"]
        assert [(f["headId"], f["kind"]) for f in wets] == [("h1", "wets_blocker")]
        assert "granicę działki" in wets[0]["text"]
        assert _layers(client)["findings"] == wets


class TestWhatIsRefused:
    @pytest.mark.parametrize(
        ("heads", "code"),
        [
            ([head_body("h1", 3, 3, nozzle="NOPE")], "nozzle_unknown"),
            ([{**head_body("h1", 3, 3), "pressureBar": 9.0}], "nozzle_unknown"),
            ([head_body("h1", 3, 3, nozzle="SPRAY-A", arc=300.0)], "arc_unavailable"),
            ([head_body("h1", 3, 3), head_body("h1", 6, 3)], "head_ids_repeat"),
        ],
        ids=["unknown nozzle", "pressure it does not run at", "arc not published", "one id twice"],
    )
    def test_a_head_the_catalog_cannot_have_leaves_the_plan_as_it_was(
        self, store: PlanStore, jobs: SolveJobs, heads: list[dict], code: str
    ) -> None:
        client = client_for(store, jobs, layers_of([head(3, 3)]))
        before = _layers(client)

        response = _put(client, *heads)

        assert (response.status_code, response.json()["detail"]) == (422, {"code": code})
        assert _layers(client) == before

    def test_a_plan_without_layers_or_a_stale_one_is_not_edited(self, store: PlanStore, jobs: SolveJobs) -> None:
        none = _put(client_for(store, jobs, None))
        stale = _put(client_for(store, jobs, layers_of([head(3, 3)], stale=True)), head_body("h1", 6, 3))

        assert (none.status_code, none.json()["detail"]) == (409, {"code": "no_layers"})
        assert (stale.status_code, stale.json()["detail"]) == (409, {"code": "plan_stale"})

    def test_a_plan_is_not_edited_while_a_solve_runs(self, store: PlanStore, jobs: SolveJobs) -> None:
        client = client_for(store, jobs, layers_of([head(3, 3)]))
        assert client.post("/api/plans/p1/solve").status_code == 201

        response = _put(client, head_body("h1", 6, 3))

        assert (response.status_code, response.json()["detail"]) == (409, {"code": "solve_running"})


class TestTheNozzlesAHeadMayCarry:
    @pytest.mark.parametrize(
        ("flow_lpm", "pressure_bar", "offered"),
        [
            # A supply of 35 l/min lets a head draw 13.1 l/min and runs at 2.5 bar: the rotor needs 3.0.
            (35, 2.5, ["SPRAY-F", "SPRAY-A"]),
            (60, 3.5, ["SPRAY-F", "SPRAY-A", "BIG"]),
            # 12 l/min: a zone draws 9, a head at most 4.5, so a rotor drawing 12 is out whatever the pressure.
            (12, 3.5, ["SPRAY-F", "SPRAY-A"]),
        ],
    )
    def test_are_the_offered_ones_the_supply_can_run(
        self, store: PlanStore, jobs: SolveJobs, flow_lpm: float, pressure_bar: float, offered: list[str]
    ) -> None:
        client = client_for(store, jobs, layers_of([head(3, 3)]))
        store.save(replace(store.get("p1"), supply=known_supply(flow_lpm, pressure_bar)))

        nozzles = client.get("/api/plans/p1/nozzles").json()

        assert [nozzle["id"] for nozzle in nozzles] == offered

    def test_tell_what_each_row_throws_and_draws_and_need_a_supply(self, store: PlanStore, jobs: SolveJobs) -> None:
        client = client_for(store, jobs, layers_of([head(3, 3)]))

        adjustable = client.get("/api/plans/p1/nozzles").json()[1]
        store.save(replace(store.get("p1"), supply=None))
        refused = client.get("/api/plans/p1/nozzles")

        assert adjustable == {
            "id": "SPRAY-A",
            "family": "spray",
            "pressureBar": 2.0,
            "rows": [
                {"arcDeg": 90.0, "throwM": 3.4, "flowLpm": 0.5},
                {"arcDeg": 180.0, "throwM": 3.2, "flowLpm": 1.0},
                {"arcDeg": 270.0, "throwM": 3.0, "flowLpm": 1.5},
            ],
        }
        assert (refused.status_code, refused.json()["detail"]) == (422, {"code": "supply_missing"})


class TestAddingAHead:
    @pytest.fixture
    def client(self, store: PlanStore, jobs: SolveJobs) -> TestClient:
        # Two areas side by side, the left of the spray operating point and the right of the rotor's.
        left = Area(box(ORIGIN_X, ORIGIN_Y, ORIGIN_X + 7, ORIGIN_Y + 6), 1, SPRAY)
        right = Area(box(ORIGIN_X + 7, ORIGIN_Y, ORIGIN_X + 14, ORIGIN_Y + 6), 1, ROTOR)
        layers = layers_of([head(3, 3)])
        client = client_for(store, jobs, replace(layers, layout=replace(layers.layout, areas=(layout_area_of(left), layout_area_of(right)))))
        store.save(replace(store.get("p1"), supply=known_supply(60, 3.5)))
        return client

    @staticmethod
    def _new(client: TestClient, x: float, y: float) -> dict:
        return client.post("/api/plans/p1/new-head", json={"x": ORIGIN_X + x, "y": ORIGIN_Y + y}).json()

    def test_takes_the_operating_point_of_the_area_it_lands_on_and_saves_nothing(self, client: TestClient) -> None:
        before = _layers(client)

        left, right = self._new(client, 4, 3), self._new(client, 10, 3)

        assert (left["family"], left["pressureBar"]) == ("spray", 2.0)
        assert (right["family"], right["pressureBar"], right["nozzleId"]) == ("rotor", 3.0, "BIG")
        assert _layers(client) == before

    def test_takes_the_widest_arc_that_is_legal_and_the_head_it_describes_can_be_saved(self, client: TestClient) -> None:
        open_lawn, by_the_edge = self._new(client, 4, 3), self._new(client, 1, 3)

        assert (open_lawn["nozzleId"], open_lawn["arcDeg"]) == ("SPRAY-F", 360.0)
        # A metre from the fence, in a lawn 6 m wide, a half circle of 3.2 m would cross the fences on both sides
        # of it: the adjustable nozzle opens only to its widest arc that does not, aimed along the lawn.
        assert (by_the_edge["nozzleId"], by_the_edge["arcDeg"], by_the_edge["throwM"]) == ("SPRAY-A", 90.0, 3.4)
        assert math.cos(math.radians(by_the_edge["orientationDeg"])) == pytest.approx(1, abs=0.01)
        keys = ("x", "y", "nozzleId", "pressureBar", "orientationDeg", "arcDeg")
        saved = _put(client, head_body("h1", 3, 3), {"id": "h2", **{key: by_the_edge[key] for key in keys}})
        assert saved.status_code == 200, saved.text
        assert saved.json()["findings"] == []

    def test_is_refused_while_the_plan_is_stale(self, store: PlanStore, jobs: SolveJobs) -> None:
        client = client_for(store, jobs, layers_of([head(3, 3)], stale=True))

        response = client.post("/api/plans/p1/new-head", json={"x": ORIGIN_X + 4, "y": ORIGIN_Y + 3})

        assert (response.status_code, response.json()["detail"]) == (409, {"code": "plan_stale"})
