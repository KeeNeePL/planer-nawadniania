"""Solving a plan through the API: start, poll until the job ends, abandon it, and what the plan keeps of it."""

from __future__ import annotations

import time
from collections.abc import Iterator
from dataclasses import replace
from datetime import UTC, datetime

import pytest
from fastapi.testclient import TestClient
from shapely.geometry import box

from planner_api.app import create_app
from planner_api.jobs import PlannerSettings, SolveJobs
from planner_api.store import LayerStates, PlanAddress, PlanStore, StoredPlan
from planner_api.supply import known_supply
from sprinkler_placement.domain import Point
from sprinkler_placement.garden import Garden
from tests.planner_api import runners
from tests.planner_api.canned import GARDEN, ORIGIN_X, ORIGIN_Y, client_for, three_heads
from tests.planner_api.fakes import FOUND, FakeLookup

_KNOWN = {"mode": "known", "flowLpm": 35, "pressureBar": 2.5}
_SOURCE = [ORIGIN_X + 1, ORIGIN_Y + 1]
_SECOND_VIEW = {
    "heads": [
        {
            "id": f"h{n}", "x": 500_001.0 + n, "y": 300_001.0, "nozzleId": "MP1000", "orientationDeg": 0.0,
            "arcDeg": 90.0, "throwM": 3.5, "family": "", "pressureBar": None,
        }
        for n in (1, 2, 3)
    ],
    "zones": [],
    "zoneFlowLimitLpm": None,
    "costPln": 34.0,
    "dryAreaM2": 0.0,
    "dryCells": [],
    "onceAreaM2": 0.0,
    "onceCells": [],
    "cellSizeM": 0.5,
    "findings": [],
    "zoneFindings": [],
}


@pytest.fixture
def quick_jobs() -> Iterator[SolveJobs]:
    jobs = SolveJobs(runner=runners.layout_now)
    yield jobs
    jobs.cancel_all()


def _ended(client: TestClient, job_id: str, seconds: float = 30) -> dict:
    deadline = time.monotonic() + seconds
    while time.monotonic() < deadline:
        job = client.get(f"/api/jobs/{job_id}").json()
        if job["state"] != "running":
            return job
        time.sleep(0.05)
    raise AssertionError(f"the job did not end: {job}")


def _solve(client: TestClient):
    return client.post("/api/plans/p1/solve")


def _planned(client: TestClient) -> dict:
    """Solve to the end; returns the plan as it then is."""
    assert _ended(client, _solve(client).json()["id"])["state"] == "finished"
    return client.get("/api/plans/p1").json()


def _layers(client: TestClient) -> dict | None:
    return client.get("/api/plans/p1").json()["layers"]


class TestStartingAndPolling:
    def test_a_job_runs_with_no_layout_until_it_ends_with_the_one_layout(self, store: PlanStore, quick_jobs: SolveJobs) -> None:
        client = client_for(store, quick_jobs, None)

        started = _solve(client)
        ended = _ended(client, started.json()["id"])

        assert started.status_code == 201, started.text
        assert started.json() == {"id": started.json()["id"], "planId": "p1", "state": "running", "best": None, "error": None}
        assert (ended["state"], ended["error"], ended["best"]) == ("finished", None, _SECOND_VIEW)

    def test_the_supply_is_handed_to_the_job(self, store: PlanStore) -> None:
        jobs = SolveJobs(runner=runners.layout_with_a_head_per_litre)
        client = client_for(store, jobs, None)

        ended = _ended(client, _solve(client).json()["id"])

        assert len(ended["best"]["heads"]) == 35
        jobs.cancel_all()

    @pytest.mark.parametrize(
        ("change", "code"),
        [
            ({"garden": replace(GARDEN, source=None)}, "source_missing"),
            ({"supply": None}, "supply_missing"),
        ],
    )
    def test_is_refused_without_the_source_or_the_supply(
        self, store: PlanStore, jobs: SolveJobs, change: dict, code: str
    ) -> None:
        client = client_for(store, jobs, None)
        store.save(replace(store.get("p1"), **change))

        response = _solve(client)

        assert (response.status_code, response.json()["detail"]) == (422, {"code": code})

    @pytest.mark.parametrize(
        ("supply", "code"),
        [
            ({**_KNOWN, "pressureBar": 0.5}, "supply_pressure_too_low"),
            ({**_KNOWN, "flowLpm": 0.2}, "supply_flow_too_low"),
        ],
    )
    def test_is_refused_when_no_nozzle_of_the_catalog_runs_on_the_supply(
        self, store: PlanStore, jobs: SolveJobs, supply: dict, code: str
    ) -> None:
        client = client_for(store, jobs, None)
        client.put("/api/plans/p1/supply", json=supply)

        response = _solve(client)

        assert (response.status_code, response.json()["detail"]) == (422, {"code": code})
        assert not jobs.is_running()

    def test_is_refused_while_the_garden_has_a_blocking_issue(self, store: PlanStore, jobs: SolveJobs) -> None:
        client = client_for(store, jobs, None)
        bow_tie = [[ORIGIN_X + 1, ORIGIN_Y + 1], [ORIGIN_X + 5, ORIGIN_Y + 5], [ORIGIN_X + 5, ORIGIN_Y + 1], [ORIGIN_X + 1, ORIGIN_Y + 5]]
        client.put("/api/plans/p1/garden", json={"shapes": [{"id": "n1", "ring": bow_tie, "category": "bed", "sourceId": None}], "source": _SOURCE})

        response = _solve(client)

        assert (response.status_code, response.json()["detail"]) == (422, {"code": "garden_blocked"})

    def test_only_one_job_runs_at_a_time(self, store: PlanStore, jobs: SolveJobs) -> None:
        client = client_for(store, jobs, None)
        assert _solve(client).status_code == 201

        response = _solve(client)

        assert (response.status_code, response.json()["detail"]) == (409, {"code": "solve_running"})

    def test_a_job_that_is_not_there_is_not_found(self, store: PlanStore, jobs: SolveJobs) -> None:
        client = TestClient(create_app(store=store, lookup=FakeLookup({"x": FOUND}), jobs=jobs))

        response = client.get("/api/jobs/nope")
        assert (response.status_code, response.json()["detail"]) == (404, {"code": "job_not_found"})


class TestKeepingTheLayout:
    def test_a_finished_job_has_kept_its_layout_in_the_plan_on_disk(self, store: PlanStore, quick_jobs: SolveJobs) -> None:
        client = client_for(store, quick_jobs, None)

        planned = _planned(client)

        # A solve never lays pipes.
        assert planned["layers"] == {
            **_SECOND_VIEW,
            "stale": False,
            "states": {"heads": "auto", "zones": "auto", "pipes": "auto"},
            "pipes": None,
            "pipesOutdated": False,
            "pipeFindings": [],
        }
        reopened = TestClient(create_app(store=store, lookup=FakeLookup({"x": FOUND}), jobs=quick_jobs))
        assert _layers(reopened) == planned["layers"]
        assert [row["status"] for row in reopened.get("/api/plans").json()] == ["planned"]

    def test_planning_again_makes_the_hand_edits_automatic_and_the_plan_current(self, store: PlanStore, quick_jobs: SolveJobs) -> None:
        client = client_for(store, quick_jobs, three_heads(LayerStates("edited", "edited", "edited"), stale=True))

        planned = _planned(client)

        assert planned["layers"]["states"] == {"heads": "auto", "zones": "auto", "pipes": "auto"}
        assert planned["layers"]["stale"] is False

    def test_a_job_that_fails_leaves_the_plan_as_it_was(self, store: PlanStore) -> None:
        jobs = SolveJobs(runner=runners.fail)
        client = client_for(store, jobs, None)

        ended = _ended(client, _solve(client).json()["id"])

        assert (ended["state"], ended["error"]) == ("failed", "planner_failed")
        assert _layers(client) is None

    def test_a_layout_found_while_the_garden_changed_is_kept_stale(self, store: PlanStore) -> None:
        jobs = SolveJobs(runner=runners.layout_after_a_pause)
        client = client_for(store, jobs, None)
        job = _solve(client).json()
        client.put("/api/plans/p1/garden", json={"shapes": [], "source": [ORIGIN_X + 2, ORIGIN_Y + 2]})

        _ended(client, job["id"])

        assert _layers(client)["stale"] is True
        jobs.cancel_all()


class TestAbandoningTheSolve:
    def test_cancelling_ends_the_job_frees_the_place_and_leaves_the_plan_as_it_was(self, store: PlanStore, jobs: SolveJobs) -> None:
        client = client_for(store, jobs, three_heads())
        before = _layers(client)
        job = _solve(client).json()

        response = client.delete(f"/api/jobs/{job['id']}")

        assert response.status_code == 204
        assert client.get(f"/api/jobs/{job['id']}").json()["state"] == "cancelled"
        assert _layers(client) == before
        assert _solve(client).status_code == 201

    def test_cancelling_a_job_that_ended_leaves_its_layout(self, store: PlanStore, quick_jobs: SolveJobs) -> None:
        client = client_for(store, quick_jobs, None)
        job_id = _solve(client).json()["id"]
        _ended(client, job_id)
        planned = _layers(client)

        assert client.delete(f"/api/jobs/{job_id}").status_code == 204
        assert _layers(client) == planned
        assert client.delete("/api/jobs/nope").status_code == 404


class TestKeepingThePlanInStep:
    """A layout is solved for a garden and a supply; once either changes the layout is stale."""

    @pytest.fixture
    def client(self, store: PlanStore, jobs: SolveJobs) -> TestClient:
        return client_for(store, jobs, three_heads())

    @pytest.mark.parametrize(
        ("path", "body"),
        [
            ("garden", {"shapes": [{"id": "n1", "ring": [[500_001, 300_001], [500_003, 300_001], [500_003, 300_003]], "category": "bed", "sourceId": None}], "source": _SOURCE}),
            ("garden", {"shapes": [], "source": [ORIGIN_X + 2, ORIGIN_Y + 2]}),
            ("supply", {**_KNOWN, "flowLpm": 20}),
        ],
        ids=["a bed drawn", "the source moved", "a weaker supply"],
    )
    def test_a_changed_garden_or_supply_makes_the_plan_stale_and_keeps_its_heads(
        self, client: TestClient, path: str, body: dict
    ) -> None:
        before = _layers(client)

        client.put(f"/api/plans/p1/{path}", json=body)

        layers = _layers(client)
        assert layers["stale"] is True
        assert layers["heads"] == before["heads"]

    def test_saving_the_same_garden_and_supply_again_leaves_the_plan_current(self, client: TestClient) -> None:
        client.put("/api/plans/p1/garden", json={"shapes": [], "source": _SOURCE})
        client.put("/api/plans/p1/supply", json=_KNOWN)

        assert _layers(client)["stale"] is False

    def test_a_new_address_discards_the_layout(self, client: TestClient) -> None:
        looked_up = client.post("/api/plans/p1/lookup", json={"address": "x"}).json()

        assert looked_up["layers"] is None


@pytest.fixture(scope="module")
def solved(tmp_path_factory: pytest.TempPathFactory) -> StoredPlan:
    """A tiny garden planned by the real planner and catalog, at a coarse resolution so that it takes seconds."""
    store = PlanStore(tmp_path_factory.mktemp("real") / "plans")
    jobs = SolveJobs(settings=PlannerSettings(cell_size_m=1.0))
    store.save(
        StoredPlan(
            id="tiny",
            name="Mały ogród",
            address=PlanAddress("x", "x"),
            garden=Garden(parcel=box(500_000, 300_000, 500_008, 300_006), source=Point(500_001, 300_001)),
            import_notice=None,
            step="plan",
            updated_at=datetime(2026, 10, 21, 12, 0, tzinfo=UTC),
            supply=known_supply(35, 2.5),
        )
    )
    client = TestClient(create_app(store=store, lookup=FakeLookup({"x": FOUND}), jobs=jobs))
    job = client.post("/api/plans/tiny/solve").json()
    ended = _ended(client, job["id"], seconds=120)
    assert (ended["state"], ended["error"]) == ("finished", None)
    jobs.cancel_all()
    return store.get("tiny")


class TestAfterARealSolve:
    @pytest.fixture
    def client(self, store: PlanStore, jobs: SolveJobs, solved: StoredPlan) -> TestClient:
        store.save(solved)
        return TestClient(create_app(store=store, lookup=FakeLookup({"x": FOUND}), jobs=jobs))

    @staticmethod
    def _as_sent(heads: list[dict]) -> list[dict]:
        keys = ("id", "x", "y", "nozzleId", "pressureBar", "orientationDeg", "arcDeg", "throwM")
        return [{key: head[key] for key in keys} for head in heads]

    def test_the_layout_is_kept_with_its_heads_inside_the_parcel_and_zones_within_the_supply(self, client: TestClient) -> None:
        layers = client.get("/api/plans/tiny").json()["layers"]

        assert layers["heads"]
        assert layers["costPln"] > 0
        assert (layers["stale"], layers["dryAreaM2"], layers["zoneFindings"]) == (False, 0, [])
        assert all(500_000 <= head["x"] <= 500_008 and 300_000 <= head["y"] <= 300_006 for head in layers["heads"])
        assert layers["zoneFlowLimitLpm"] == pytest.approx(35)
        assert [zone["number"] for zone in layers["zones"]] == list(range(1, len(layers["zones"]) + 1))
        assert sorted(head_id for zone in layers["zones"] for head_id in zone["headIds"]) == sorted(head["id"] for head in layers["heads"])
        assert all(0 < zone["flowLpm"] <= layers["zoneFlowLimitLpm"] for zone in layers["zones"])

    def test_the_heads_as_the_solve_left_them_can_be_sent_back_and_keep_their_zones(self, client: TestClient) -> None:
        solved = client.get("/api/plans/tiny").json()["layers"]

        sent = client.put("/api/plans/tiny/layers", json={"heads": self._as_sent(solved["heads"])})

        assert sent.status_code == 200, sent.text
        edited = sent.json()
        assert edited["states"] == {"heads": "edited", "zones": "auto", "pipes": "auto"}
        # What the solve left is not blamed on the rounding of the heads when they come back.
        for key in ("zones", "findings", "onceAreaM2", "dryAreaM2"):
            assert edited[key] == solved[key]
        assert edited["costPln"] == pytest.approx(solved["costPln"])

    def test_deleting_every_head_leaves_the_lawn_dry_and_no_zones(self, client: TestClient) -> None:
        edited = client.put("/api/plans/tiny/layers", json={"heads": []}).json()

        assert (edited["zones"], edited["costPln"]) == ([], 0)
        assert edited["dryAreaM2"] == pytest.approx(48)

    def test_the_nozzle_the_solve_chose_is_one_the_picker_offers(self, client: TestClient) -> None:
        solved = client.get("/api/plans/tiny").json()["layers"]
        offered = {(nozzle["id"], nozzle["pressureBar"]) for nozzle in client.get("/api/plans/tiny/nozzles").json()}

        assert {(head["nozzleId"], head["pressureBar"]) for head in solved["heads"]} <= offered
