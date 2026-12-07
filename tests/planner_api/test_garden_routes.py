"""Saving a garden through the API: shapes, the source, validation, the lawn area and the cut-away ground."""

import pytest
from fastapi.testclient import TestClient

from planner_api.app import create_app
from planner_api.store import PlanStore
from tests.planner_api.fakes import FOUND, FakeLookup

_ADDRESS = "Czernica, Kolejowa 3"
# The parcel is 30 m x 20 m (600 m²) with an 8 m x 8 m imported house (64 m²).
_BOW_TIE = [[500_001, 300_001], [500_005, 300_005], [500_005, 300_001], [500_001, 300_005]]


@pytest.fixture
def client(store: PlanStore) -> TestClient:
    return TestClient(create_app(store=store, lookup=FakeLookup({_ADDRESS: FOUND})))


@pytest.fixture
def plan(client: TestClient) -> dict:
    created = client.post("/api/plans", json={"address": _ADDRESS}).json()
    return client.post(f"/api/plans/{created['id']}/buildings").json()


def _rect(x0: float, y0: float, x1: float, y1: float) -> list[list[float]]:
    return [[x0, y0], [x1, y0], [x1, y1], [x0, y1]]


def _shape(shape_id: str, ring: list[list[float]], category: str, source_id: str | None = None) -> dict:
    return {"id": shape_id, "ring": ring, "category": category, "sourceId": source_id}


def _save(client: TestClient, plan: dict, shapes: list[dict], source: list[float] | None = None):
    return client.put(f"/api/plans/{plan['id']}/garden", json={"shapes": shapes, "source": source})


def _house(plan: dict) -> dict:
    return plan["garden"]["shapes"][0]


def _garden(client: TestClient, plan: dict) -> dict:
    return client.get(f"/api/plans/{plan['id']}").json()["garden"]


class TestSavingAGarden:
    def test_a_plan_reports_its_lawn_area_and_a_good_garden_comes_back_as_saved(self, client: TestClient, plan: dict) -> None:
        assert (plan["lawnAreaM2"], plan["issues"]) == (pytest.approx(600 - 64), [])
        bed = _shape("n1", _rect(500_001, 300_001, 500_003, 300_003), "bed")

        response = _save(client, plan, [_house(plan), bed], [500_025, 300_010])

        assert response.status_code == 200
        assert response.json() == {"issues": [], "lawnAreaM2": pytest.approx(600 - 64 - 4)}
        garden = _garden(client, plan)
        assert [shape["category"] for shape in garden["shapes"]] == ["building", "bed"]
        assert garden["shapes"][1]["ring"] == _rect(500_001, 300_001, 500_003, 300_003)
        assert garden["source"] == [500_025, 300_010]

    def test_an_imported_shape_keeps_its_origin_through_a_change_of_category(self, client: TestClient, plan: dict) -> None:
        _save(client, plan, [{**_house(plan), "category": "hardscape"}])

        saved = _garden(client, plan)["shapes"][0]

        assert (saved["category"], saved["sourceId"]) == ("hardscape", "B1")

    @pytest.mark.parametrize(
        ("shapes", "source", "issue"),
        [
            (["house", _shape("n1", _BOW_TIE, "bed")], None, ("self_intersecting", "n1", True)),
            (["house", _shape("n1", _rect(600_000, 400_000, 600_002, 400_002), "bed")], None, ("obstacle_outside_parcel", "n1", False)),
            (["house"], [600_000, 400_000], ("source_outside_parcel", None, True)),
            ([_shape("n1", _rect(499_990, 299_990, 500_040, 300_030), "hardscape")], None, ("no_lawn", None, True)),
        ],
        ids=["crossing itself", "outside the parcel", "source outside the parcel", "no lawn left"],
    )
    def test_names_what_is_wrong_and_whether_it_blocks_planning(
        self, client: TestClient, plan: dict, shapes: list[dict], source: list[float] | None, issue: tuple
    ) -> None:
        issues = _save(client, plan, [_house(plan) if shape == "house" else shape for shape in shapes], source).json()["issues"]

        assert [(found["kind"], found["shapeId"], found["blocking"]) for found in issues] == [issue]
        assert issues[0]["text"]

    def test_a_shape_with_fewer_than_three_corners_is_refused(self, client: TestClient, plan: dict) -> None:
        line = _shape("n1", [[500_001, 300_001], [500_003, 300_003]], "bed")

        assert _save(client, plan, [line]).status_code == 422

    def test_is_refused_while_the_buildings_are_still_being_imported(self, client: TestClient) -> None:
        created = client.post("/api/plans", json={"address": _ADDRESS}).json()

        response = client.put(f"/api/plans/{created['id']}/garden", json={"shapes": [], "source": None})

        assert (response.status_code, response.json()["detail"]) == (409, {"code": "buildings_pending"})


class TestGroundCutAway:
    """Shapes of the category ``outside`` leave the lawn, and come back merged into one shape per connected part."""

    def test_leave_the_lawn_and_come_back_merged_per_part(self, client: TestClient, plan: dict) -> None:
        neighbour = _shape("n1", _rect(500_020, 300_000, 500_028, 300_020), "outside")
        overlapping = _shape("n2", _rect(500_025, 300_000, 500_030, 300_020), "outside")
        apart = _shape("n3", _rect(500_000, 300_000, 500_005, 300_020), "outside")

        body = _save(client, plan, [_house(plan), neighbour, overlapping]).json()
        merged = [shape for shape in _garden(client, plan)["shapes"] if shape["category"] == "outside"]
        _save(client, plan, [neighbour, overlapping, apart])
        parts = [shape for shape in _garden(client, plan)["shapes"] if shape["category"] == "outside"]

        assert body["lawnAreaM2"] == pytest.approx(600 - 200 - 64)
        assert len(merged) == 1 and merged[0]["sourceId"] is None
        assert sorted(map(tuple, merged[0]["ring"])) == sorted(map(tuple, _rect(500_020, 300_000, 500_030, 300_020)))
        assert len(parts) == 2

    def test_a_strip_that_splits_the_parcel_in_two_keeps_both_halves_as_lawn(self, client: TestClient, plan: dict) -> None:
        strip = _shape("n1", _rect(500_012, 299_990, 500_014, 300_030), "outside")

        body = _save(client, plan, [strip]).json()

        assert body["lawnAreaM2"] == pytest.approx(600 - 2 * 20)
        assert body["issues"] == []

    def test_a_shape_that_crosses_itself_names_the_shape_and_removing_them_all_restores_the_parcel(
        self, client: TestClient, plan: dict
    ) -> None:
        issues = _save(client, plan, [_shape("n1", _BOW_TIE, "outside")]).json()["issues"]
        assert [(issue["kind"], issue["shapeId"]) for issue in issues] == [("self_intersecting", "n1")]

        _save(client, plan, [_shape("n2", _rect(500_020, 300_000, 500_030, 300_020), "outside")])
        body = _save(client, plan, []).json()

        assert body["lawnAreaM2"] == pytest.approx(600)
        assert _garden(client, plan)["shapes"] == []


class TestStep:
    @pytest.mark.parametrize("step", ["ogrod", "rury"])
    def test_the_step_a_plan_is_on_is_remembered(self, client: TestClient, plan: dict, step: str) -> None:
        response = client.put(f"/api/plans/{plan['id']}/step", json={"step": step})

        assert response.status_code == 200
        assert client.get(f"/api/plans/{plan['id']}").json()["step"] == step

    def test_an_unknown_step_is_refused(self, client: TestClient, plan: dict) -> None:
        assert client.put(f"/api/plans/{plan['id']}/step", json={"step": "nowhere"}).status_code == 422
