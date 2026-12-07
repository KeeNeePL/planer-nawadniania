"""Accepting a plan through the API: the warnings first, then the shopping list kept with the plan."""

from __future__ import annotations

from datetime import date

import pytest
from fastapi.testclient import TestClient

from planner_api.jobs import SolveJobs
from planner_api.store import PlanStore
from sprinkler_placement.price_table import PriceEntry
from tests.planner_api.canned import app_over, client_for, head_body, three_heads

URL = "https://www.gardeno.net/sklep/dysza-spray-f/"
PRICES = {"SPRAY-F": PriceEntry(650, date(2026, 10, 2), URL, True)}


@pytest.fixture
def client(store: PlanStore, jobs: SolveJobs) -> TestClient:
    return client_for(store, jobs, three_heads(), prices=PRICES)


@pytest.fixture
def laid(client: TestClient) -> TestClient:
    """The plan with its pipes laid, as the Rury step leaves it."""
    answer = client.post("/api/plans/p1/pipes/lay")
    assert answer.status_code == 200, answer.text
    return client


def _move_a_head(client: TestClient) -> None:
    client.put(
        "/api/plans/p1/layers",
        json={"heads": [head_body("h1", 3, 3), head_body("h2", 6, 3), head_body("h3", 11, 3)]},
    )


def _names(acceptance: dict) -> list[str]:
    return [item["name"] for group in acceptance["list"]["groups"] for item in group["items"]]


def _accept(client: TestClient):
    return client.post("/api/plans/p1/accept")


def _acceptance(client: TestClient) -> dict | None:
    return client.get("/api/plans/p1").json()["acceptance"]


class TestWarnings:
    def test_lists_what_is_worth_checking_until_the_pipes_are_laid(self, client: TestClient) -> None:
        answer = client.get("/api/plans/p1/warnings")

        assert answer.status_code == 200, answer.text
        warnings = answer.json()["warnings"]
        assert {"kind", "text"} == set(warnings[0])
        assert "no_pipes" in [warning["kind"] for warning in warnings]

        client.post("/api/plans/p1/pipes/lay")
        kinds = [warning["kind"] for warning in client.get("/api/plans/p1/warnings").json()["warnings"]]
        assert "no_pipes" not in kinds

    def test_needs_a_plan_with_a_layout(self, store: PlanStore, jobs: SolveJobs) -> None:
        answer = client_for(store, jobs, None).get("/api/plans/p1/warnings")

        assert (answer.status_code, answer.json()["detail"]["code"]) == (409, "no_layers")


class TestAccepting:
    def test_a_plan_is_accepted_with_its_priced_shopping_list_and_keeps_it_with_the_prices_of_the_day(
        self, store: PlanStore, jobs: SolveJobs, laid: TestClient
    ) -> None:
        assert _acceptance(laid) is None

        answer = _accept(laid)

        assert answer.status_code == 200, answer.text
        acceptance = answer.json()["acceptance"]
        assert (acceptance["stale"], bool(acceptance["acceptedAt"])) == (False, True)
        assert acceptance["list"]["groups"][0]["items"][0] == {
            "name": "Dysza SPRAY-F (spray)",
            "quantity": 3,
            "unit": "szt.",
            "unitPricePln": 6.5,
            "shop": "gardeno.net",
            "checkedOn": "2026-10-02",
            "url": URL,
        }
        assert acceptance["list"]["totalPln"] == 19.5
        # The heads' bodies, the pipe and its fittings have no price yet.
        assert acceptance["list"]["unpricedCount"] == 7
        assert "Rura" in _names(acceptance)
        assert _acceptance(laid) == acceptance
        dearer = {"SPRAY-F": PriceEntry(900, date(2026, 11, 1), URL, True)}
        assert _acceptance(app_over(store, jobs, prices=dearer)) == acceptance

    def test_does_not_wait_for_a_clean_plan(self, laid: TestClient) -> None:
        laid.put("/api/plans/p1/supply", json={"mode": "known", "flowLpm": 20, "pressureBar": 2.5})
        assert laid.get("/api/plans/p1").json()["layers"]["stale"] is True

        assert _accept(laid).status_code == 200

    def test_does_not_wait_for_outdated_pipes_to_be_laid_again(self, laid: TestClient) -> None:
        _move_a_head(laid)
        assert laid.get("/api/plans/p1").json()["layers"]["pipesOutdated"] is True

        answer = _accept(laid)

        assert answer.status_code == 200, answer.text
        assert "Rura" not in _names(answer.json()["acceptance"])

    @pytest.mark.parametrize(
        ("what", "code"),
        [("no layers", "no_layers"), ("no pipes", "no_pipes"), ("solve running", "solve_running")],
    )
    def test_is_refused(self, store: PlanStore, jobs: SolveJobs, what: str, code: str) -> None:
        client = client_for(store, jobs, None if what == "no layers" else three_heads(), prices=PRICES)
        if what == "solve running":
            client.post("/api/plans/p1/pipes/lay")
            assert client.post("/api/plans/p1/solve").status_code == 201

        answer = _accept(client)

        assert (answer.status_code, answer.json()["detail"]["code"]) == (409, code)
        assert _acceptance(client) is None


class TestOutdated:
    @pytest.fixture
    def accepted(self, laid: TestClient) -> TestClient:
        assert _accept(laid).status_code == 200
        return laid

    def test_an_unchanged_plan_stays_current_whatever_is_saved_again_or_the_step_it_is_on(self, accepted: TestClient) -> None:
        garden = accepted.get("/api/plans/p1").json()["garden"]
        accepted.put("/api/plans/p1/garden", json={"shapes": garden["shapes"], "source": garden["source"]})
        accepted.put("/api/plans/p1/step", json={"step": "zakupy"})

        assert _acceptance(accepted)["stale"] is False  # type: ignore[index]

    @pytest.mark.parametrize(
        ("route", "body"),
        [
            ("layers", {"heads": [head_body("h1", 3, 3), head_body("h2", 6, 3), head_body("h3", 11, 3)]}),
            ("zones", {"zones": [{"headIds": ["h1"]}, {"headIds": ["h2", "h3"]}]}),
            ("pipes", {"networks": [{"zoneNumber": 1, "nodes": [[500_001, 300_001], [500_003, 300_003]], "segments": [[0, 1]]}]}),
            ("supply", {"mode": "known", "flowLpm": 20, "pressureBar": 2.5}),
            ("garden", {"shapes": [], "source": [500_002.0, 300_002.0]}),
        ],
    )
    def test_a_change_to_what_the_list_was_made_from_outdates_it(self, accepted: TestClient, route: str, body: dict) -> None:
        answer = accepted.put(f"/api/plans/p1/{route}", json=body)
        assert answer.status_code == 200, answer.text

        assert _acceptance(accepted)["stale"] is True  # type: ignore[index]

    def test_accepting_again_makes_it_current_and_a_new_address_discards_it(self, accepted: TestClient) -> None:
        _move_a_head(accepted)
        accepted.post("/api/plans/p1/pipes/lay")

        again = _accept(accepted).json()["acceptance"]
        assert (again["stale"], "Rura" in _names(again)) == (False, True)

        accepted.post("/api/plans/p1/lookup", json={"address": "x"})
        assert _acceptance(accepted) is None


class TestPlanList:
    def test_a_plan_is_planned_then_accepted_then_list_stale_once_changed(self, laid: TestClient) -> None:
        def status() -> str:
            return next(row for row in laid.get("/api/plans").json() if row["id"] == "p1")["status"]

        assert status() == "planned"
        _accept(laid)
        assert status() == "accepted"
        _move_a_head(laid)
        assert status() == "list_stale"
