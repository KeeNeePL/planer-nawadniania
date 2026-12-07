"""Describing the supply through the API: a bucket test, a pump preset, or known values; and what it lets the planner draw."""

import json
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from planner_api.app import create_app
from planner_api.store import PlanStore
from planner_api.supply import PumpPreset, known_supply, load_pump_presets, mains_supply, pump_supply
from sprinkler_placement.domain import SprinklerType
from tests.planner_api.fakes import FOUND, FakeLookup

_ADDRESS = "Czernica, Kolejowa 3"
_PUMPS = (
    PumpPreset(id="small", name="Mała pompa", flow_lpm=40.0, pressure_bar=3.0),
    PumpPreset(id="big", name="Duża pompa", flow_lpm=60.0, pressure_bar=4.5),
)
# What the catalog offers: from 2 bar up, none drawing less than 3 l/min.
_TYPES = (
    SprinklerType("low", 3.0, 3.1, cost=100, family="f", pressure_bar=2.0, flow_lpm=3.0),
    SprinklerType("high", 5.0, 3.1, cost=100, family="f", pressure_bar=3.5, flow_lpm=9.0),
)
_MAINS = {"mode": "mains", "bucketSeconds": 20, "pressureBar": 3}
_KNOWN = {"mode": "known", "flowLpm": 35, "pressureBar": 2.5}
_PUMP = {"mode": "pump", "presetId": "big"}


@pytest.fixture
def client(store: PlanStore) -> TestClient:
    return TestClient(
        create_app(store=store, lookup=FakeLookup({_ADDRESS: FOUND}), pump_presets=_PUMPS, sprinkler_types=_TYPES)
    )


@pytest.fixture
def plan(client: TestClient) -> dict:
    return client.post("/api/plans", json={"address": _ADDRESS}).json()


def _save(client: TestClient, plan: dict, body: dict):
    return client.put(f"/api/plans/{plan['id']}/supply", json=body)


class TestSavingASupply:
    @pytest.mark.parametrize(
        ("body", "supply"),
        [
            # A bucket test: ten litres in 20 s is 30 l/min.
            (_MAINS, {"mode": "mains", "bucketSeconds": 20, "pressureBar": 3, "flowLpm": pytest.approx(30.0)}),
            (_PUMP, {"mode": "pump", "presetId": "big", "flowLpm": 60.0, "pressureBar": 4.5}),
            (_KNOWN, {"mode": "known", "flowLpm": 35, "pressureBar": 2.5}),
        ],
        ids=["bucket test", "pump preset", "known values"],
    )
    def test_gives_the_flow_and_pressure_and_is_there_when_the_plan_is_read_again(
        self, client: TestClient, plan: dict, body: dict, supply: dict
    ) -> None:
        assert plan["supply"] is None

        response = _save(client, plan, body)

        assert response.status_code == 200, response.text
        assert response.json()["supply"] == {**supply, "shortfall": None}
        assert client.get(f"/api/plans/{plan['id']}").json()["supply"] == response.json()["supply"]

    def test_a_saved_pump_keeps_its_flow_if_the_preset_changes_later(self, store: PlanStore, plan: dict) -> None:
        first = TestClient(create_app(store=store, lookup=FakeLookup({_ADDRESS: FOUND}), pump_presets=_PUMPS))
        _save(first, plan, _PUMP)
        revised = (PumpPreset(id="big", name="Duża pompa", flow_lpm=10.0, pressure_bar=1.0),)
        second = TestClient(create_app(store=store, lookup=FakeLookup({_ADDRESS: FOUND}), pump_presets=revised))

        assert second.get(f"/api/plans/{plan['id']}").json()["supply"]["flowLpm"] == 60.0


class TestWhenTheCatalogCannotRunTheSupply:
    """The supply says so when no sprinkler type of the catalog runs on it."""

    @pytest.mark.parametrize(
        ("body", "shortfall"),
        [
            # A pressure below every type names the lowest pressure a type needs.
            ({"mode": "known", "flowLpm": 35, "pressureBar": 1.5}, {"kind": "pressure_too_low", "needed": 2.0}),
            # 3 l/min is half of 6 l/min; the 9 l/min type needs a higher pressure.
            ({"mode": "known", "flowLpm": 5, "pressureBar": 3.0}, {"kind": "flow_too_low", "needed": pytest.approx(6.0)}),
            # 10 l in 85.7 s is 7 l/min: enough for the 3 l/min type on a pump, not through a water meter (it needs 8).
            ({"mode": "mains", "bucketSeconds": 600 / 7, "pressureBar": 3}, {"kind": "flow_too_low", "needed": pytest.approx(8.0)}),
            ({"mode": "known", "flowLpm": 7, "pressureBar": 3.0}, None),
        ],
        ids=["pressure", "flow", "mains margin", "enough"],
    )
    def test_names_what_is_missing(self, client: TestClient, plan: dict, body: dict, shortfall: dict | None) -> None:
        saved = _save(client, plan, body).json()["supply"]

        assert saved["shortfall"] == shortfall
        assert client.get(f"/api/plans/{plan['id']}").json()["supply"] == saved


class TestRefusingASupply:
    @pytest.mark.parametrize(
        "body",
        [
            {"mode": "mains", "bucketSeconds": 0, "pressureBar": 3},
            {"mode": "mains", "bucketSeconds": 20},
            {"mode": "known", "flowLpm": 0, "pressureBar": 3},
            {"mode": "known", "flowLpm": 30, "pressureBar": -1},
            {"mode": "pump"},
            {"mode": "mains", "bucketSeconds": 5000, "pressureBar": 3},
            {"mode": "known", "flowLpm": 5000, "pressureBar": 3},
            {"mode": "tap", "flowLpm": 30, "pressureBar": 3},
        ],
    )
    def test_zero_negative_missing_or_absurd_values_are_refused_and_the_saved_supply_stays(
        self, client: TestClient, plan: dict, body: dict
    ) -> None:
        _save(client, plan, _KNOWN)

        response = _save(client, plan, body)

        assert response.status_code == 422
        assert client.get(f"/api/plans/{plan['id']}").json()["supply"]["mode"] == "known"

    def test_a_preset_that_is_not_offered_is_refused_by_name(self, client: TestClient, plan: dict) -> None:
        response = _save(client, plan, {"mode": "pump", "presetId": "ghost"})

        assert (response.status_code, response.json()["detail"]) == (422, {"code": "pump_preset_not_found"})


class TestPumpPresets:
    def test_are_served_with_their_flow_and_pressure(self, client: TestClient) -> None:
        response = client.get("/api/catalog/pumps")

        assert response.status_code == 200
        assert response.json() == [
            {"id": "small", "name": "Mała pompa", "flowLpm": 40.0, "pressureBar": 3.0},
            {"id": "big", "name": "Duża pompa", "flowLpm": 60.0, "pressureBar": 4.5},
        ]

    def test_the_shipped_presets_are_data_the_app_loads(self, tmp_path: Path) -> None:
        shipped = load_pump_presets()
        path = tmp_path / "pumps.json"
        path.write_text(json.dumps({"pumps": [{"id": "a", "name": "A", "flowLpm": 20, "pressureBar": 2.0}]}), encoding="utf-8")

        assert shipped
        assert all(preset.flow_lpm > 0 and preset.pressure_bar > 0 for preset in shipped)
        assert load_pump_presets(path) == (PumpPreset(id="a", name="A", flow_lpm=20.0, pressure_bar=2.0),)


@pytest.mark.parametrize(
    ("supply", "zone_flow_lpm"),
    [
        # A connection to the mains keeps a quarter of the meter flow back; a pump and known values give it whole.
        (mains_supply(bucket_seconds=20, pressure_bar=3.0), 22.5),
        (pump_supply(PumpPreset("p", "Pompa", flow_lpm=30.0, pressure_bar=3.0)), 30),
        (known_supply(30.0, 3.0), 30),
    ],
    ids=["mains", "pump", "known"],
)
def test_what_a_supply_lets_a_zone_draw(supply, zone_flow_lpm: float) -> None:
    assert supply.limits().zone_flow_lpm == pytest.approx(zone_flow_lpm)
