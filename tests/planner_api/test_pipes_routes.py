"""Pipes through the API: laid when the owner asks, outdated when the heads or zones change, edited by hand."""

from __future__ import annotations

from dataclasses import replace

import pytest
from fastapi.testclient import TestClient
from shapely.geometry import box

from planner_api.jobs import SolveJobs
from planner_api.store import LayerStates, PlanStore
from sprinkler_placement.garden import Garden, Obstacle, ObstacleCategory
from tests.planner_api.canned import GARDEN, ORIGIN_X, ORIGIN_Y, client_for, head_body, three_heads


def _lay(client: TestClient):
    return client.post("/api/plans/p1/pipes/lay")


def _drawn(client: TestClient, *networks: dict):
    return client.put("/api/plans/p1/pipes", json={"networks": list(networks)})


def _layers(client: TestClient) -> dict:
    return client.get("/api/plans/p1").json()["layers"]


def _network(zone: int, nodes: list[tuple[float, float]], segments: list[tuple[int, int]]) -> dict:
    return {
        "zoneNumber": zone,
        "nodes": [[ORIGIN_X + x, ORIGIN_Y + y] for x, y in nodes],
        "segments": [list(segment) for segment in segments],
    }


# Source (1, 1) to the three heads of ``three_heads``, as one owner might draw it.
def _to_all_three(zone: int = 1) -> dict:
    return _network(zone, [(1, 1), (1, 3), (3, 3), (6, 3), (9, 3)], [(0, 1), (1, 2), (2, 3), (3, 4)])


def _split_zones(client: TestClient):
    return client.put("/api/plans/p1/zones", json={"zones": [{"headIds": ["h1", "h2"]}, {"headIds": ["h3"]}]})


def _with(*obstacles: Obstacle, trimmed_at: float | None = None) -> Garden:
    trimmed = None if trimmed_at is None else box(ORIGIN_X, ORIGIN_Y, ORIGIN_X + trimmed_at, ORIGIN_Y + 6)
    return replace(GARDEN, obstacles=obstacles, trimmed_parcel=trimmed)


class TestLayingPipes:
    def test_lays_a_network_to_every_zone_from_the_manifold_leaving_heads_and_zones_alone(
        self, store: PlanStore, jobs: SolveJobs
    ) -> None:
        client = client_for(store, jobs, three_heads())
        before = _layers(client)
        assert (before["pipes"], before["pipesOutdated"], before["pipeFindings"]) == (None, False, [])

        laid = _lay(client)

        assert laid.status_code == 200, laid.text
        body = laid.json()
        (pipe,) = body["pipes"]
        assert pipe["zoneNumber"] == 1
        for reached in ((3, 3), (6, 3), (9, 3), (1, 1)):
            assert any(abs(x - ORIGIN_X - reached[0]) < 1e-2 and abs(y - ORIGIN_Y - reached[1]) < 1e-2 for x, y in pipe["nodes"]), reached
        assert all(0 <= index < len(pipe["nodes"]) for segment in pipe["segments"] for index in segment)
        assert (body["states"], body["pipesOutdated"]) == ({"heads": "auto", "zones": "auto", "pipes": "auto"}, False)
        assert (body["heads"], body["zones"]) == (before["heads"], before["zones"])
        assert _layers(client) == body

    def test_lays_again_over_pipes_drawn_by_hand(self, store: PlanStore, jobs: SolveJobs) -> None:
        client = client_for(store, jobs, three_heads())
        _drawn(client, _to_all_three())

        laid = _lay(client).json()

        assert (laid["states"]["pipes"], laid["pipesOutdated"]) == ("auto", False)

    def test_a_head_no_pipe_can_reach_is_flagged(self, store: PlanStore, jobs: SolveJobs) -> None:
        # A wall of building between the source and the heads leaves them unreachable.
        wall = Obstacle(box(ORIGIN_X + 1.5, ORIGIN_Y, ORIGIN_X + 2, ORIGIN_Y + 6), ObstacleCategory.BUILDING)
        client = client_for(store, jobs, three_heads(), garden=_with(wall))

        laid = _lay(client).json()

        assert {finding["headId"] for finding in laid["pipeFindings"] if finding["kind"] == "head_unconnected"} == {"h1", "h2", "h3"}

    @pytest.mark.parametrize(
        ("what", "code", "status"),
        [
            ("no layers", "no_layers", 409),
            ("solve running", "solve_running", 409),
            ("stale", "plan_stale", 409),
            ("no source", "source_missing", 422),
            ("no zones", "zones_missing", 422),
        ],
    )
    def test_is_refused(self, store: PlanStore, jobs: SolveJobs, what: str, code: str, status: int) -> None:
        layers = None if what == "no layers" else three_heads(stale=what == "stale")
        garden = replace(GARDEN, source=None) if what == "no source" else GARDEN
        client = client_for(store, jobs, layers, garden=garden)
        if what == "solve running":
            assert client.post("/api/plans/p1/solve").status_code == 201
        if what == "no zones":
            client.put("/api/plans/p1/zones", json={"zones": []})

        refused = _lay(client)

        assert (refused.status_code, refused.json()["detail"]["code"]) == (status, code)


class TestOutdatedPipes:
    def test_editing_a_head_outdates_automatic_pipes_and_keeps_them(self, store: PlanStore, jobs: SolveJobs) -> None:
        client = client_for(store, jobs, three_heads())
        laid = _lay(client).json()["pipes"]

        edited = client.put(
            "/api/plans/p1/layers",
            json={"heads": [head_body("h1", 3, 3), head_body("h2", 6, 3), head_body("h3", 9, 4)]},
        ).json()

        assert (edited["pipesOutdated"], edited["pipes"], edited["states"]["pipes"]) == (True, laid, "auto")

    def test_editing_or_cutting_the_zones_outdates_them_too_and_outdated_pipes_are_not_judged(
        self, store: PlanStore, jobs: SolveJobs
    ) -> None:
        client = client_for(store, jobs, three_heads())
        _lay(client)

        edited = _split_zones(client).json()
        assert (edited["pipesOutdated"], edited["pipeFindings"]) == (True, [])

        _lay(client)
        assert client.post("/api/plans/p1/zones/derive").json()["pipesOutdated"] is True

    def test_laying_them_again_makes_them_current_and_a_plan_without_pipes_stays_without(self, store: PlanStore, jobs: SolveJobs) -> None:
        client = client_for(store, jobs, three_heads())
        assert (_split_zones(client).json()["pipes"], _layers(client)["pipesOutdated"]) == (None, False)
        _lay(client)
        _split_zones(client)

        laid = _lay(client).json()

        assert laid["pipesOutdated"] is False
        assert [pipe["zoneNumber"] for pipe in laid["pipes"]] == [1, 2]


class TestEditingPipesByHand:
    def test_keeps_the_pipes_as_drawn_to_the_millimetre_and_counts_them_as_edited(self, store: PlanStore, jobs: SolveJobs) -> None:
        client = client_for(store, jobs, three_heads())

        saved = _drawn(client, _to_all_three())
        rounded = _drawn(client, _network(1, [(1, 1), (3.0004, 3)], [(0, 1)])).json()

        assert saved.status_code == 200, saved.text
        assert saved.json()["states"]["pipes"] == "edited"
        assert saved.json()["pipes"][0]["segments"] == [[0, 1], [1, 2], [2, 3], [3, 4]]
        assert saved.json()["pipes"][0]["nodes"][1] == [ORIGIN_X + 1, ORIGIN_Y + 3]
        assert rounded["pipes"][0]["nodes"][1] == [ORIGIN_X + 3.0, ORIGIN_Y + 3]
        assert _layers(client) == rounded

    def test_edited_pipes_are_not_outdated_by_a_head_edit_but_a_head_moved_off_them_collects_a_warning(
        self, store: PlanStore, jobs: SolveJobs
    ) -> None:
        # The zones are edited too, so that moving a head does not cut them again.
        client = client_for(store, jobs, three_heads(LayerStates(zones="edited")))
        drawn = _drawn(client, _to_all_three()).json()["pipes"]

        edited = client.put(
            "/api/plans/p1/layers",
            json={"heads": [head_body("h1", 3, 3), head_body("h2", 6, 3), head_body("h3", 9, 3.5)]},
        ).json()

        assert (edited["pipes"], edited["pipesOutdated"], edited["states"]["pipes"]) == (drawn, False, "edited")
        assert [(f["zoneNumber"], f["kind"], f["headId"]) for f in edited["pipeFindings"]] == [(1, "head_unconnected", "h3")]
        assert "sekcji 1" in edited["pipeFindings"][0]["text"]

    @pytest.mark.parametrize(
        ("garden", "networks", "expected"),
        [
            ("plain", [_to_all_three()], []),
            # The pipe runs straight through h2 and stops short of h3.
            ("plain", [_network(1, [(1, 1), (1, 3), (7, 3)], [(0, 1), (1, 2)])], [(1, "head_unconnected", "h3")]),
            ("plain", [_network(1, [], [])], [(1, "head_unconnected", "h1"), (1, "head_unconnected", "h2"), (1, "head_unconnected", "h3")]),
            ("house", [_to_all_three()], [(1, "under_building", None)]),
            ("wall", [_to_all_three()], []),
            ("plain", [_network(1, [(1, 1), (3, 3), (20, 3)], [(0, 1), (1, 2)])], [(1, "outside_parcel", None)]),
            ("cut", [_network(1, [(1, 1), (3, 3), (12, 3), (12, 5)], [(0, 1), (1, 2), (2, 3)])], [(1, "outside_garden", None)]),
            ("cut", [_network(1, [(1, 1), (1, 3), (3, 3), (10, 3), (10, 5)], [(0, 1), (1, 2), (2, 3), (3, 4)])], []),
            ("cut", [_network(1, [(1, 1), (3, 3), (10.06, 3)], [(0, 1), (1, 2)])], [(1, "outside_garden", None)]),
            ("cut", [_network(1, [(1, 1), (3, 3), (10.05, 3)], [(0, 1), (1, 2)])], []),
        ],
        ids=[
            "reaching every head",
            "a head off the pipe",
            "a zone with no pipe",
            "under a building",
            "along a wall",
            "beyond the parcel",
            "across the cut-away ground",
            "along the edge of the cut-away ground",
            "dipping into the cut-away ground by more than 5 cm",
            "dipping into the cut-away ground by 5 cm",
        ],
    )
    def test_what_is_wrong_with_a_pipe_is_flagged_once_per_zone(
        self, store: PlanStore, jobs: SolveJobs, garden: str, networks: list[dict], expected: list[tuple]
    ) -> None:
        gardens = {
            "plain": _with(),
            "house": _with(Obstacle(box(ORIGIN_X + 4, ORIGIN_Y + 2, ORIGIN_X + 8, ORIGIN_Y + 4), ObstacleCategory.BUILDING)),
            "wall": _with(Obstacle(box(ORIGIN_X + 4, ORIGIN_Y + 4, ORIGIN_X + 8, ORIGIN_Y + 6), ObstacleCategory.BUILDING)),
            "cut": _with(trimmed_at=10),
        }
        client = client_for(store, jobs, three_heads(), garden=gardens[garden])

        findings = _drawn(client, *networks).json()["pipeFindings"]

        assert all(finding["text"] for finding in findings)
        assert [(f["zoneNumber"], f["kind"], f.get("headId")) for f in findings] == expected

    def test_a_zone_added_after_the_pipes_were_drawn_has_no_pipe_and_each_zone_may_have_a_trench_of_its_own(
        self, store: PlanStore, jobs: SolveJobs
    ) -> None:
        client = client_for(store, jobs, three_heads())
        _drawn(client, _to_all_three())

        edited = _split_zones(client).json()
        saved = _drawn(
            client,
            _network(1, [(1, 1), (3, 3), (6, 3)], [(0, 1), (1, 2)]),
            _network(2, [(1, 1), (1, 5), (9, 5), (9, 3)], [(0, 1), (1, 2), (2, 3)]),
        ).json()

        assert [(f["zoneNumber"], f["headId"]) for f in edited["pipeFindings"]] == [(2, "h3")]
        assert [(pipe["zoneNumber"], len(pipe["segments"])) for pipe in saved["pipes"]] == [(1, 2), (2, 3)]
        assert saved["pipeFindings"] == []

    @pytest.mark.parametrize(
        "networks",
        [
            [_network(1, [(1, 1)], []), _network(1, [(1, 1)], [])],
            [_network(1, [(1, 1), (2, 2)], [(0, 2)])],
            [_network(1, [(1, 1), (2, 2)], [(-1, 1)])],
        ],
        ids=["zone twice", "node missing", "negative node"],
    )
    def test_pipes_that_do_not_make_networks_are_refused(self, store: PlanStore, jobs: SolveJobs, networks: list[dict]) -> None:
        refused = _drawn(client_for(store, jobs, three_heads()), *networks)

        assert (refused.status_code, refused.json()["detail"]["code"]) == (422, "pipes_invalid")

    def test_the_pipe_of_a_zone_the_plan_no_longer_has_is_dropped_and_a_stale_plan_is_refused(self, store: PlanStore, jobs: SolveJobs) -> None:
        client = client_for(store, jobs, three_heads())
        client.put("/api/plans/p1/zones", json={"zones": []})

        saved = _drawn(client, _to_all_three(), _network(2, [(1, 1)], []))
        stale = _drawn(client_for(store, jobs, three_heads(stale=True)), _to_all_three())

        assert (saved.status_code, saved.json()["pipes"]) == (200, [])
        assert (stale.status_code, stale.json()["detail"]["code"]) == (409, "plan_stale")
