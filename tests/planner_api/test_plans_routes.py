"""The plan routes: creating a plan from an address, the lookup stages, listing, renaming and deleting."""

from __future__ import annotations

import json
from dataclasses import replace
from datetime import UTC, datetime
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from shapely.geometry import box

from cadastral_lookup.exceptions import (
    AmbiguousParcelError,
    GeocodeNotFoundError,
    ParcelNotFoundError,
    UldkRequestError,
)
from cadastral_lookup.models import AerialOutcome, AerialPhoto, UtilityMap, UtilityOutcome
from planner_api.app import create_app
from planner_api.lookup import FoundBuildings, FoundParcel
from planner_api.store import PlanAddress, PlanStore, StoredLayers, StoredPlan
from sprinkler_placement.domain import Point
from sprinkler_placement.garden import Garden, Obstacle, ObstacleCategory
from tests.planner_api.canned import three_heads
from tests.planner_api.fakes import AERIAL_JPEG, AERIAL_PHOTO, FOUND, HOUSE, PIPES_PNG, SNAPSHOT, FakeLookup

_ADDRESS = "Czernica, Kolejowa 3"
_OTHER = "Wrocław, Rynek 1"
_OTHER_GARDEN = Garden(parcel=box(510_000, 310_000, 510_010, 310_010), crs="EPSG:2180", lookup_id=2)
_OTHER_FOUND = FoundParcel("Wrocław, Rynek 1", _OTHER_GARDEN)
_PENDING = {"buildings": "pending", "utility": "pending", "aerial": "pending"}


@pytest.fixture
def lookup() -> FakeLookup:
    return FakeLookup({_ADDRESS: FOUND, _OTHER: _OTHER_FOUND})


@pytest.fixture
def client(store: PlanStore, lookup: FakeLookup) -> TestClient:
    return TestClient(create_app(store=store, lookup=lookup))


def _create(client: TestClient, address: str = _ADDRESS) -> dict:
    response = client.post("/api/plans", json={"address": address})
    assert response.status_code == 201, response.text
    return response.json()


def _stage(client: TestClient, plan_id: str, route: str) -> dict:
    response = client.post(f"/api/plans/{plan_id}/{route}")
    assert response.status_code == 200, response.text
    return response.json()


class TestCreatePlan:
    def test_answers_with_the_parcel_alone_the_matched_address_and_the_stages_pending(
        self, client: TestClient, lookup: FakeLookup
    ) -> None:
        plan = _create(client)

        assert plan["address"] == {"typed": _ADDRESS, "matched": "Czernica, ulica Kolejowa 3"}
        assert (plan["name"], plan["step"]) == ("Czernica, ulica Kolejowa 3", "adres")
        assert plan["parcelAreaM2"] == pytest.approx(600.0)
        assert plan["stages"] == _PENDING
        assert (plan["supply"], plan["layers"], plan["acceptance"]) == (None, None, None)
        assert plan["garden"]["shapes"] == []
        assert sorted(map(tuple, plan["garden"]["parcel"])) == [
            (500_000, 300_000), (500_000, 300_020), (500_030, 300_000), (500_030, 300_020)
        ]
        assert "lookup" not in json.dumps(plan).lower()
        assert lookup.building_calls == []
        assert client.get(f"/api/plans/{plan['id']}").json() == plan

    @pytest.mark.parametrize(
        ("error", "status", "code"),
        [
            (GeocodeNotFoundError("no match"), 422, "address_not_found"),
            (ParcelNotFoundError("no parcel"), 422, "parcel_not_found"),
            (AmbiguousParcelError("two parcels", ()), 422, "parcel_not_found"),
            (UldkRequestError("timed out"), 502, "lookup_unavailable"),
        ],
    )
    def test_an_address_that_cannot_be_looked_up_creates_nothing(
        self, store: PlanStore, error: Exception, status: int, code: str
    ) -> None:
        client = TestClient(create_app(store=store, lookup=FakeLookup({"nowhere": error})))

        response = client.post("/api/plans", json={"address": "nowhere"})

        assert response.status_code == status
        assert response.json()["detail"]["code"] == code
        assert store.ids() == []

    def test_a_blank_address_is_refused_without_a_lookup(self, client: TestClient, lookup: FakeLookup) -> None:
        response = client.post("/api/plans", json={"address": "   "})

        assert response.status_code == 422
        assert lookup.calls == []


_UNKNOWN_PLAN_ROUTES = [
    ("GET", "", None),
    ("PATCH", "", {"name": "x"}),
    ("DELETE", "", None),
    ("PUT", "/garden", {"shapes": [], "source": None}),
    ("PUT", "/supply", {"mode": "known", "flowLpm": 35, "pressureBar": 2.5}),
    ("PUT", "/step", {"step": "ogrod"}),
    ("POST", "/lookup", {"address": _OTHER}),
    ("POST", "/buildings", None),
    ("POST", "/utility-map", None),
    ("GET", "/utility-map", None),
    ("POST", "/aerial-photo", None),
    ("GET", "/aerial-photo", None),
    ("GET", "/aerial-photo.jpg", None),
    ("GET", "/warnings", None),
    ("POST", "/accept", None),
    ("POST", "/solve", None),
    ("PUT", "/layers", {"heads": []}),
    ("PUT", "/zones", {"zones": []}),
    ("POST", "/zones/derive", None),
    ("POST", "/pipes/lay", None),
    ("PUT", "/pipes", {"networks": []}),
    ("POST", "/new-head", {"x": 0, "y": 0}),
    ("GET", "/nozzles", None),
]


@pytest.mark.parametrize(("method", "path", "body"), _UNKNOWN_PLAN_ROUTES, ids=[f"{method} {path or '/'}" for method, path, _ in _UNKNOWN_PLAN_ROUTES])
def test_a_plan_that_is_not_there_is_not_found_by_every_route_that_takes_one(
    client: TestClient, lookup: FakeLookup, method: str, path: str, body: dict | None
) -> None:
    response = client.request(method, f"/api/plans/missing{path}", json=body)

    assert response.status_code == 404
    assert lookup.calls == [] and lookup.building_calls == []
    assert response.json()["detail"]["code"] == "plan_not_found"


class TestReadPlan:
    def test_sends_a_placed_source_and_drawn_shapes(self, client: TestClient, store: PlanStore) -> None:
        plan_id = _create(client)["id"]
        bed = Obstacle(box(500_001, 300_001, 500_003, 300_003), ObstacleCategory.BED)
        _stage(client, plan_id, "buildings")
        stored = store.get(plan_id)
        store.save(
            replace(stored, garden=replace(stored.garden, obstacles=(*stored.garden.obstacles, bed), source=Point(500_002.5, 300_019.0)))
        )

        garden = client.get(f"/api/plans/{plan_id}").json()["garden"]

        assert garden["source"] == [500_002.5, 300_019.0]
        assert [shape["category"] for shape in garden["shapes"]] == ["building", "bed"]
        assert garden["shapes"][1]["sourceId"] is None


class TestLookUpAgain:
    def test_replaces_the_address_and_starts_the_garden_over_but_keeps_the_name_the_user_chose(
        self, client: TestClient, store: PlanStore
    ) -> None:
        plan_id = _create(client)["id"]
        _stage(client, plan_id, "buildings")
        stored = store.get(plan_id)
        store.save(replace(stored, garden=replace(stored.garden, source=Point(500_001, 300_001))))

        plan = client.post(f"/api/plans/{plan_id}/lookup", json={"address": _OTHER}).json()

        assert plan["id"] == plan_id
        assert plan["address"] == {"typed": _OTHER, "matched": "Wrocław, Rynek 1"}
        assert (plan["name"], plan["parcelAreaM2"]) == ("Wrocław, Rynek 1", pytest.approx(100.0))
        assert (plan["garden"]["shapes"], plan["garden"]["source"], plan["stages"]) == ([], None, _PENDING)
        assert client.get(f"/api/plans/{plan_id}").json() == plan

        client.patch(f"/api/plans/{plan_id}", json={"name": "Mój ogród"})
        again = client.post(f"/api/plans/{plan_id}/lookup", json={"address": _ADDRESS}).json()
        assert again["name"] == "Mój ogród"

    def test_a_failed_lookup_leaves_the_plan_unchanged(self, store: PlanStore) -> None:
        client = TestClient(create_app(store=store, lookup=FakeLookup({_ADDRESS: FOUND, "nowhere": GeocodeNotFoundError("no match")})))
        plan = _create(client)

        response = client.post(f"/api/plans/{plan['id']}/lookup", json={"address": "nowhere"})

        assert response.json()["detail"]["code"] == "address_not_found"
        assert client.get(f"/api/plans/{plan['id']}").json() == plan


class TestImportBuildings:
    def test_imports_the_buildings_ends_the_stage_and_does_not_run_again(self, client: TestClient, lookup: FakeLookup) -> None:
        plan_id = _create(client)["id"]
        seen: list[dict] = []
        lookup.while_importing = lambda: seen.append(client.get(f"/api/plans/{plan_id}").json())

        plan = _stage(client, plan_id, "buildings")

        (house,) = plan["garden"]["shapes"]
        assert (house["category"], house["sourceId"], len(house["ring"])) == ("building", "B1", 4)
        assert plan["stages"] == {**_PENDING, "buildings": "done"}
        assert plan["importNotice"] is None
        assert client.get(f"/api/plans/{plan_id}").json() == plan
        # The parcel is readable while the buildings are still being found.
        assert (seen[0]["stages"], seen[0]["garden"]["shapes"]) == (_PENDING, [])
        assert _stage(client, plan_id, "buildings") == plan
        assert lookup.building_calls == [1]

    def test_a_partial_import_ends_the_stage_and_keeps_its_notice(self, store: PlanStore) -> None:
        notice = "Buildings may be missing: the search ran out of time"
        client = TestClient(create_app(store=store, lookup=FakeLookup(buildings={1: FoundBuildings((HOUSE,), notice)})))

        plan = _stage(client, _create(client)["id"], "buildings")

        assert (plan["importNotice"], plan["stages"]["buildings"], len(plan["garden"]["shapes"])) == (notice, "done", 1)

    def test_an_import_that_crashes_still_ends_the_stage_with_a_notice(self, client: TestClient, lookup: FakeLookup) -> None:
        def crash() -> None:
            raise RuntimeError("boom")

        lookup.while_importing = crash

        plan = _stage(client, _create(client)["id"], "buildings")

        assert plan["stages"]["buildings"] == "done"
        assert plan["importNotice"] is not None
        assert plan["garden"]["shapes"] == []

    def test_buildings_found_for_an_old_address_never_land_on_the_new_parcel(self, client: TestClient, lookup: FakeLookup) -> None:
        plan_id = _create(client)["id"]
        lookup.while_importing = lambda: client.post(f"/api/plans/{plan_id}/lookup", json={"address": _OTHER})

        _stage(client, plan_id, "buildings")

        plan = client.get(f"/api/plans/{plan_id}").json()
        assert (plan["address"]["typed"], plan["garden"]["shapes"], plan["stages"]) == (_OTHER, [], _PENDING)
        lookup.while_importing = None
        assert _stage(client, plan_id, "buildings")["stages"]["buildings"] == "done"
        assert lookup.building_calls == [1, 2]


class TestUtilityMap:
    def test_ends_its_own_stage_once_and_serves_the_stored_snapshot_with_each_network_as_a_png(
        self, client: TestClient, lookup: FakeLookup
    ) -> None:
        plan_id = _create(client)["id"]

        plan = _stage(client, plan_id, "utility-map")
        first = client.get(f"/api/plans/{plan_id}/utility-map")
        image = client.get(f"/api/plans/{plan_id}/utility-map/water.png")

        assert plan["stages"] == {**_PENDING, "utility": "done"}
        assert first.json() == {
            "outcome": "found",
            "retrievedAt": SNAPSHOT.retrieved_at.isoformat().replace("+00:00", "Z"),
            "bounds": [50.0, 17.0, 50.001, 17.002],
            "layers": ["water"],
        }
        assert (image.status_code, image.headers["content-type"], image.content) == (200, "image/png", PIPES_PNG)
        assert client.get(f"/api/plans/{plan_id}/utility-map/gas.png").status_code == 404
        assert _stage(client, plan_id, "utility-map") == plan
        assert lookup.utility_calls == [1]

    def test_says_what_the_snapshot_found_when_nothing_is_drawn(self, store: PlanStore) -> None:
        snapshot = UtilityMap(UtilityOutcome.NOT_COVERED, SNAPSHOT.retrieved_at, None, {})
        client = TestClient(create_app(store=store, lookup=FakeLookup(utility_maps={1: snapshot})))
        plan_id = _create(client)["id"]
        _stage(client, plan_id, "utility-map")

        body = client.get(f"/api/plans/{plan_id}/utility-map").json()

        assert (body["outcome"], body["layers"], body["bounds"]) == ("not_covered", [], None)

    def test_no_snapshot_yet_or_after_a_crash_is_not_found_but_the_stage_ends(self, client: TestClient, lookup: FakeLookup) -> None:
        plan_id = _create(client)["id"]
        response = client.get(f"/api/plans/{plan_id}/utility-map")
        assert (response.status_code, response.json()["detail"]["code"]) == (404, "utility_map_not_found")

        lookup.utility_failure = RuntimeError("boom")
        plan = _stage(client, plan_id, "utility-map")

        assert plan["stages"]["utility"] == "done"
        assert client.get(f"/api/plans/{plan_id}/utility-map").status_code == 404

    def test_a_snapshot_taken_for_an_old_address_never_ends_the_new_one(self, client: TestClient, lookup: FakeLookup) -> None:
        plan_id = _create(client)["id"]
        original_find = lookup.find_utility_map

        def find_then_change_address(lookup_id: int) -> None:
            original_find(lookup_id)
            client.post(f"/api/plans/{plan_id}/lookup", json={"address": _OTHER})

        lookup.find_utility_map = find_then_change_address  # type: ignore[method-assign]

        _stage(client, plan_id, "utility-map")

        plan = client.get(f"/api/plans/{plan_id}").json()
        assert (plan["address"]["typed"], plan["stages"]) == (_OTHER, _PENDING)


class TestAerialPhoto:
    def test_ends_its_own_stage_once_and_serves_the_stored_snapshot_and_the_image(
        self, client: TestClient, lookup: FakeLookup
    ) -> None:
        plan_id = _create(client)["id"]

        plan = _stage(client, plan_id, "aerial-photo")
        first = client.get(f"/api/plans/{plan_id}/aerial-photo")
        image = client.get(f"/api/plans/{plan_id}/aerial-photo.jpg")

        assert plan["stages"] == {**_PENDING, "aerial": "done"}
        assert first.json() == {
            "outcome": "found",
            "retrievedAt": AERIAL_PHOTO.retrieved_at.isoformat().replace("+00:00", "Z"),
            "bounds": [50.0, 17.0, 50.001, 17.002],
        }
        assert (image.status_code, image.headers["content-type"], image.content) == (200, "image/jpeg", AERIAL_JPEG)
        assert _stage(client, plan_id, "aerial-photo") == plan
        assert lookup.aerial_calls == [1]

    def test_an_unavailable_photo_has_no_image(self, store: PlanStore) -> None:
        failed = AerialPhoto(AerialOutcome.UNAVAILABLE, AERIAL_PHOTO.retrieved_at)
        client = TestClient(create_app(store=store, lookup=FakeLookup(aerial_photos={1: failed})))
        plan_id = _create(client)["id"]

        _stage(client, plan_id, "aerial-photo")

        body = client.get(f"/api/plans/{plan_id}/aerial-photo").json()
        assert (body["outcome"], body["bounds"]) == ("unavailable", None)
        assert client.get(f"/api/plans/{plan_id}/aerial-photo.jpg").status_code == 404

    def test_no_snapshot_yet_or_after_a_crash_is_not_found_but_the_stage_ends(self, client: TestClient, lookup: FakeLookup) -> None:
        plan_id = _create(client)["id"]
        response = client.get(f"/api/plans/{plan_id}/aerial-photo")
        assert (response.status_code, response.json()["detail"]["code"]) == (404, "aerial_photo_not_found")

        lookup.aerial_failure = RuntimeError("boom")

        assert _stage(client, plan_id, "aerial-photo")["stages"]["aerial"] == "done"
        assert client.get(f"/api/plans/{plan_id}/aerial-photo").status_code == 404

    def test_a_new_address_starts_the_stage_again(self, client: TestClient) -> None:
        plan_id = _create(client)["id"]
        _stage(client, plan_id, "aerial-photo")

        plan = client.post(f"/api/plans/{plan_id}/lookup", json={"address": _OTHER}).json()

        assert plan["stages"]["aerial"] == "pending"


def _store_plan(store: PlanStore, plan_id: str, *, updated: datetime, name: str = "Ogród", layers: StoredLayers | None = None) -> None:
    store.save(
        StoredPlan(
            id=plan_id,
            name=name,
            address=PlanAddress(typed=_ADDRESS, matched="Czernica, ulica Kolejowa 3"),
            garden=FOUND.garden,
            import_notice=None,
            step="adres",
            updated_at=updated,
            layers=layers,
        )
    )


class TestListPlans:
    def test_no_plans_is_an_empty_list(self, client: TestClient) -> None:
        assert client.get("/api/plans").json() == []

    def test_lists_the_newest_first_with_name_address_status_and_last_change(self, client: TestClient, store: PlanStore) -> None:
        _store_plan(store, "old", updated=datetime(2026, 10, 1, 8, 0, tzinfo=UTC), name="Przód")
        _store_plan(store, "new", updated=datetime(2026, 10, 5, 8, 0, tzinfo=UTC), name="Tył")
        _store_plan(store, "planned", updated=datetime(2026, 10, 3, tzinfo=UTC), layers=three_heads())

        listed = client.get("/api/plans").json()

        assert [plan["id"] for plan in listed] == ["new", "planned", "old"]
        assert listed[0] == {
            "id": "new",
            "name": "Tył",
            "address": "Czernica, ulica Kolejowa 3",
            "status": "describing",
            "updatedAt": "2026-10-05T08:00:00Z",
        }
        assert listed[1]["status"] == "planned"

    def test_a_file_that_cannot_be_read_is_listed_as_damaged_among_the_others_and_opening_it_says_so(
        self, client: TestClient, store: PlanStore, tmp_path: Path
    ) -> None:
        _store_plan(store, "good", updated=datetime(2026, 10, 1, tzinfo=UTC))
        (tmp_path / "plans" / "broken.json").write_text("{not json", encoding="utf-8")
        (tmp_path / "plans" / "bare.json").write_text(json.dumps({"id": "bare"}), encoding="utf-8")

        listed = {plan["id"]: plan for plan in client.get("/api/plans").json()}
        opened = client.get("/api/plans/broken")

        assert listed["good"]["status"] == "describing"
        assert (listed["broken"]["status"], listed["broken"]["name"]) == ("damaged", None)
        assert listed["bare"]["status"] == "damaged"
        assert (opened.status_code, opened.json()["detail"]) == (500, {"code": "plan_unreadable"})


class TestRenamePlan:
    def test_changes_the_name_and_keeps_the_address(self, client: TestClient, store: PlanStore) -> None:
        plan = _create(client)

        response = client.patch(f"/api/plans/{plan['id']}", json={"name": "  Ogród za domem "})

        assert (response.status_code, response.json()["name"]) == (200, "Ogród za domem")
        assert store.get(plan["id"]).name == "Ogród za domem"
        assert store.get(plan["id"]).address.matched == "Czernica, ulica Kolejowa 3"

    @pytest.mark.parametrize("name", ["   ", "x" * 101])
    def test_a_blank_or_overlong_name_is_refused(self, client: TestClient, store: PlanStore, name: str) -> None:
        plan = _create(client)

        response = client.patch(f"/api/plans/{plan['id']}", json={"name": name})

        assert response.status_code == 422
        assert store.get(plan["id"]).name == "Czernica, ulica Kolejowa 3"


class TestDeletePlan:
    def test_removes_the_plan_and_leaves_the_others(self, client: TestClient) -> None:
        keep = _create(client)
        drop = _create(client)

        response = client.delete(f"/api/plans/{drop['id']}")

        assert response.status_code == 204
        assert client.get(f"/api/plans/{drop['id']}").status_code == 404
        assert [listed["id"] for listed in client.get("/api/plans").json()] == [keep["id"]]

    def test_removes_a_damaged_plan(self, client: TestClient, tmp_path: Path) -> None:
        plans = tmp_path / "plans"
        plans.mkdir()
        (plans / "broken.json").write_text("{not json", encoding="utf-8")

        assert client.delete("/api/plans/broken").status_code == 204
        assert client.get("/api/plans").json() == []
