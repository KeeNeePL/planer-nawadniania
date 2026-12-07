import json
from dataclasses import replace
from datetime import UTC, datetime
from pathlib import Path

import pytest
from shapely.geometry import box

from planner_api.layout import Head, Layout, LayoutArea, LayoutFinding, LayoutZone
from planner_api.pipes import PipeNetwork, Pipes
from planner_api.store import (
    DamagedPlan,
    LayerStates,
    PlanAddress,
    PlanNotFoundError,
    PlanStore,
    PlanUnreadableError,
    StoredLayers,
    StoredPlan,
)
from planner_api.supply import mains_supply
from sprinkler_placement.domain import Point
from sprinkler_placement.garden import Garden, Obstacle, ObstacleCategory
from sprinkler_placement.persistence import garden_from_json, garden_to_json

_GARDEN = Garden(
    parcel=box(500_000, 300_000, 500_030, 300_020),
    obstacles=(
        Obstacle(box(500_010, 300_005, 500_018, 300_013), ObstacleCategory.BUILDING, "B1"),
        Obstacle(box(500_001, 300_001, 500_003, 300_003), ObstacleCategory.BED),
    ),
    source=Point(500_002.5, 300_019.0),
    trimmed_parcel=box(500_000, 300_000, 500_025, 300_020),
    crs="EPSG:2180",
    lookup_id=4,
)
_LAYOUT = Layout(
    heads=(
        Head("h1", 500_002.5, 300_004.25, "MP1000", 45.0, 90.0, 3.5, "mp-rotator", 2.8),
        Head("h2", 500_004.5, 300_004.25, "MP1000", 45.0, 90.0, 3.5, "mp-rotator", 2.8),
    ),
    cost_pln=12.5,
    dry_area_m2=0.5,
    dry_cells=((500_001.25, 300_001.25), (500_001.75, 300_001.25)),
    cell_size_m=0.5,
    zones=(LayoutZone(1, ("h1", "h2"), "mp-rotator", 2.8, 3.2, 10.0, 11.0), LayoutZone(2, (), "f", None, 0.0, None, None)),
    zone_flow_limit_lpm=35,
    once_area_m2=0.25,
    once_cells=((500_001.25, 300_001.25),),
    areas=(
        LayoutArea(
            exterior=((500_000.0, 300_000.0), (500_010.0, 300_000.0), (500_010.0, 300_008.0)),
            interiors=(((500_002.0, 300_002.0), (500_003.0, 300_002.0), (500_003.0, 300_003.0)),),
            piece=2,
            family="mp-rotator",
            pressure_bar=2.8,
        ),
    ),
    findings=(LayoutFinding("h1", "wets_blocker", blockers=("parcel_edge", "bed")), LayoutFinding("h1", "crowded", other_head_id="h2")),
)
_PIPES = Pipes((PipeNetwork(1, ((500_001.0, 300_001.0), (500_003.0, 300_003.0)), ((0, 1),)),), outdated=True)


def _plan(plan_id: str = "p1") -> StoredPlan:
    return StoredPlan(
        id=plan_id,
        name="Czernica, ulica Kolejowa 3",
        address=PlanAddress(typed="Czernica, Kolejowa 3", matched="Czernica, ulica Kolejowa 3"),
        garden=_GARDEN,
        import_notice="Buildings may be missing: the search ran out of time",
        step="adres",
        updated_at=datetime(2026, 10, 5, 12, 0, tzinfo=UTC),
    )


def _rewritten(tmp_path: Path, change) -> None:
    path = tmp_path / "p1.json"
    document = json.loads(path.read_text(encoding="utf-8"))
    change(document)
    path.write_text(json.dumps(document), encoding="utf-8")


class TestPlanStore:
    def test_a_saved_plan_with_everything_in_it_reopens_identical_and_keeps_the_garden_document_unchanged(
        self, tmp_path: Path
    ) -> None:
        store = PlanStore(tmp_path)
        layers = StoredLayers(_LAYOUT, stale=True, states=LayerStates("edited", "edited", "edited"), pipes=_PIPES)
        plan = replace(_plan(), supply=mains_supply(20, 3.0), layers=layers)

        store.save(plan)

        assert store.get("p1") == plan
        document = json.loads((tmp_path / "p1.json").read_text(encoding="utf-8"))
        assert (document["format"], document["version"]) == ("watering-optimization/plan", 1)
        assert document["garden"] == json.loads(garden_to_json(_GARDEN))
        assert garden_from_json(json.dumps(document["garden"])) == _GARDEN

    def test_a_plan_file_from_before_supplies_zones_areas_findings_and_stages_opens_with_their_defaults(
        self, tmp_path: Path
    ) -> None:
        store = PlanStore(tmp_path)
        bare = Layout(
            heads=(Head("h1", 500_002.5, 300_004.25, "MP1000", 45.0, 90.0, 3.5),),
            cost_pln=12.5,
            dry_area_m2=0.0,
            dry_cells=(),
            cell_size_m=0.5,
        )
        store.save(replace(_plan(), supply=mains_supply(20, 3.0), layers=StoredLayers(bare)))

        def strip(document: dict) -> None:
            del document["supply"], document["stages"]
            for key in ("zones", "zoneFlowLimitLpm", "states", "areas", "findings", "onceCells", "onceAreaM2"):
                del document["layers"][key]
            for head in document["layers"]["heads"]:
                del head["family"], head["pressureBar"]

        _rewritten(tmp_path, strip)

        reopened = store.get("p1")

        assert reopened.supply is None
        assert (reopened.stages.buildings, reopened.stages.utility, reopened.stages.aerial) == ("done", "done", "done")
        assert reopened.layers == StoredLayers(bare, states=LayerStates("auto", "auto"))

    def test_saving_again_replaces_the_file_and_the_ids_listed_are_the_ones_held(self, tmp_path: Path) -> None:
        store = PlanStore(tmp_path / "plans")
        assert store.ids() == []
        store.save(_plan("a"))
        store.save(_plan("b"))

        store.save(replace(_plan("a"), step="ogrod"))

        assert store.get("a").step == "ogrod"
        assert store.ids() == ["a", "b"]
        assert len({store.new_id() for _ in range(50)}) == 50

    @pytest.mark.parametrize("plan_id", ["missing", "../secret", "a/b", ""])
    def test_an_unknown_or_unsafe_id_is_not_found(self, tmp_path: Path, plan_id: str) -> None:
        with pytest.raises(PlanNotFoundError):
            PlanStore(tmp_path).get(plan_id)


class TestListingAndDeleting:
    def test_lists_the_newest_change_first_and_marks_unreadable_files(self, tmp_path: Path) -> None:
        store = PlanStore(tmp_path)
        store.save(replace(_plan("old"), updated_at=datetime(2026, 10, 1, tzinfo=UTC)))
        store.save(replace(_plan("new"), updated_at=datetime(2026, 10, 3, tzinfo=UTC)))
        (tmp_path / "broken.json").write_text("{", encoding="utf-8")

        listed = {entry.id: entry for entry in store.listing()}

        assert [entry.id for entry in store.listing() if entry.id != "broken"] == ["new", "old"]
        assert isinstance(listed["broken"], DamagedPlan)
        with pytest.raises(PlanUnreadableError):
            store.get("broken")

    def test_delete_removes_the_file(self, tmp_path: Path) -> None:
        store = PlanStore(tmp_path)
        store.save(_plan())

        store.delete("p1")

        assert store.ids() == []
        with pytest.raises(PlanNotFoundError):
            store.delete("p1")
