"""Plans saved as one JSON file each.

A plan file wraps the garden document ``garden_to_json`` writes, unchanged,
so the existing reader loads a plan's garden. Files are replaced atomically:
a crash mid-save leaves the previous version, never half of the new one.
"""

from __future__ import annotations

import hashlib
import json
import os
import re
import uuid
from dataclasses import dataclass
from datetime import UTC, date, datetime
from pathlib import Path
from typing import Any, Literal

from planner_api.layout import Head, Layout, LayoutArea, LayoutFinding, LayoutZone
from planner_api.pipes import PipeNetwork, Pipes
from planner_api.shopping import ShoppingGroup, ShoppingItem, ShoppingList
from planner_api.supply import Supply
from sprinkler_placement.garden import Garden
from sprinkler_placement.persistence import garden_from_json, garden_to_json

DEFAULT_DIRECTORY = Path("data") / "plans"

_FORMAT = "watering-optimization/plan"
_VERSION = 1
_SAFE_ID = re.compile(r"^[A-Za-z0-9_-]+$")

type Step = Literal["adres", "ogrod", "zasilanie", "plan", "rury", "zakupy"]
type StageState = Literal["pending", "done"]
# A layer is derived automatically, or was edited by hand and is never re-derived unless the owner asks.
type LayerState = Literal["auto", "edited"]


class PlanNotFoundError(KeyError):
    """No plan is stored under this id."""


class PlanUnreadableError(Exception):
    """A plan file exists but cannot be read."""


@dataclass(frozen=True, slots=True)
class PlanAddress:
    """The address as the user typed it and as the geocoder matched it."""

    typed: str
    matched: str


@dataclass(frozen=True, slots=True)
class Stages:
    """Where each part of the address lookup stands once the parcel is found.

    A stage ends as ``done`` whether it found something, nothing, ran out of
    time or failed; ``pending`` means it still has to run (or run again, if the
    plan was closed mid-search).
    """

    buildings: StageState = "done"
    utility: StageState = "done"
    aerial: StageState = "done"


@dataclass(frozen=True, slots=True)
class LayerStates:
    """Whether the heads, the zones and the pipes are still derived automatically."""

    heads: LayerState = "auto"
    zones: LayerState = "auto"
    pipes: LayerState = "auto"


@dataclass(frozen=True, slots=True)
class StoredLayers:
    """The layout a plan was solved to, and edited to since, with the pipes laid for it, none until the owner
    asks. ``stale`` once the garden or the supply changed after the solve."""

    layout: Layout
    stale: bool = False
    states: LayerStates = LayerStates()
    pipes: Pipes | None = None


@dataclass(frozen=True, slots=True)
class StoredAcceptance:
    """The owner's acceptance of the plan: when, the shopping list as priced then, and ``fingerprint``, what the plan
    was then, to tell whether it has changed since (``plan_fingerprint``)."""

    accepted_at: datetime
    fingerprint: str
    shopping: ShoppingList


@dataclass(frozen=True, slots=True)
class StoredPlan:
    """A plan as kept on disk. ``step`` is the rail step it was last on."""

    id: str
    name: str
    address: PlanAddress
    garden: Garden
    import_notice: str | None
    step: Step
    updated_at: datetime
    stages: Stages = Stages()
    supply: Supply | None = None
    layers: StoredLayers | None = None
    acceptance: StoredAcceptance | None = None


@dataclass(frozen=True, slots=True)
class DamagedPlan:
    """A plan file that cannot be read. Only its id and file time are known."""

    id: str
    updated_at: datetime


class PlanStore:
    """The plans in one directory, as ``<id>.json`` files."""

    def __init__(self, directory: Path = DEFAULT_DIRECTORY) -> None:
        self._directory = directory

    def new_id(self) -> str:
        """Return an id no plan has."""
        return uuid.uuid4().hex[:12]

    def ids(self) -> list[str]:
        """Return the ids of every stored plan, sorted."""
        if not self._directory.is_dir():
            return []
        return sorted(path.stem for path in self._directory.glob("*.json"))

    def listing(self) -> list[StoredPlan | DamagedPlan]:
        """Return every stored plan, newest change first; unreadable files come as ``DamagedPlan``."""
        entries: list[StoredPlan | DamagedPlan] = []
        for plan_id in self.ids():
            try:
                entries.append(self.get(plan_id))
            except PlanUnreadableError:
                entries.append(DamagedPlan(plan_id, self._modified(plan_id)))
            except PlanNotFoundError:  # removed since the directory was read
                continue
        return sorted(entries, key=lambda entry: entry.updated_at, reverse=True)

    def get(self, plan_id: str) -> StoredPlan:
        """Read a plan; ``PlanNotFoundError`` when there is none, ``PlanUnreadableError`` when it is damaged."""
        path = self._path(plan_id)
        if not path.is_file():
            raise PlanNotFoundError(plan_id)
        try:
            return _from_document(json.loads(path.read_text(encoding="utf-8")))
        except Exception as error:  # noqa: BLE001 - whatever stops a file from loading makes it unreadable
            raise PlanUnreadableError(plan_id) from error

    def delete(self, plan_id: str) -> None:
        """Remove a plan, readable or not; ``PlanNotFoundError`` when there is none."""
        try:
            self._path(plan_id).unlink()
        except FileNotFoundError:
            raise PlanNotFoundError(plan_id) from None

    def save(self, plan: StoredPlan) -> None:
        """Write a plan, replacing any earlier version of it."""
        path = self._path(plan.id)
        self._directory.mkdir(parents=True, exist_ok=True)
        partial = path.with_suffix(".json.tmp")
        partial.write_text(json.dumps(_to_document(plan), indent=2, ensure_ascii=False), encoding="utf-8")
        os.replace(partial, path)

    def _modified(self, plan_id: str) -> datetime:
        try:
            return datetime.fromtimestamp(self._path(plan_id).stat().st_mtime, UTC)
        except OSError:
            return datetime.fromtimestamp(0, UTC)

    def _path(self, plan_id: str) -> Path:
        if not _SAFE_ID.match(plan_id):
            raise PlanNotFoundError(plan_id)
        return self._directory / f"{plan_id}.json"


def plan_fingerprint(plan: StoredPlan) -> str:
    """Return a digest of what an acceptance is of: the garden, the supply and every layer. Any change to the plan
    changes it; the name, the step and the acceptance itself do not."""
    document = _to_document(plan)
    basis = {key: document[key] for key in ("garden", "supply", "layers")}
    return hashlib.sha256(json.dumps(basis, sort_keys=True).encode()).hexdigest()


def _to_document(plan: StoredPlan) -> dict[str, Any]:
    return {
        "format": _FORMAT,
        "version": _VERSION,
        "id": plan.id,
        "name": plan.name,
        "address": {"typed": plan.address.typed, "matched": plan.address.matched},
        "garden": json.loads(garden_to_json(plan.garden)),
        "importNotice": plan.import_notice,
        "step": plan.step,
        "stages": {
            "buildings": plan.stages.buildings,
            "utility": plan.stages.utility,
            "aerial": plan.stages.aerial,
        },
        "supply": None if plan.supply is None else _supply_to_document(plan.supply),
        "layers": None if plan.layers is None else _layers_to_document(plan.layers),
        "acceptance": None if plan.acceptance is None else _acceptance_to_document(plan.acceptance),
        "updatedAt": plan.updated_at.isoformat(),
    }


def _acceptance_to_document(acceptance: StoredAcceptance) -> dict[str, Any]:
    return {
        "acceptedAt": acceptance.accepted_at.isoformat(),
        "fingerprint": acceptance.fingerprint,
        "groups": [
            {
                "name": group.name,
                "items": [
                    {
                        "name": item.name,
                        "quantity": item.quantity,
                        "unit": item.unit,
                        "unitPriceGrosze": item.unit_price_grosze,
                        "shop": item.shop,
                        "checkedOn": None if item.checked_on is None else item.checked_on.isoformat(),
                        "url": item.url,
                    }
                    for item in group.items
                ],
            }
            for group in acceptance.shopping.groups
        ],
    }


def _acceptance_from_document(document: dict[str, Any]) -> StoredAcceptance:
    return StoredAcceptance(
        accepted_at=datetime.fromisoformat(document["acceptedAt"]),
        fingerprint=document["fingerprint"],
        shopping=ShoppingList(
            tuple(
                ShoppingGroup(
                    group["name"],
                    tuple(
                        ShoppingItem(
                            name=item["name"],
                            quantity=item["quantity"],
                            unit=item["unit"],
                            unit_price_grosze=item["unitPriceGrosze"],
                            shop=item["shop"],
                            checked_on=None if item["checkedOn"] is None else date.fromisoformat(item["checkedOn"]),
                            url=item["url"],
                        )
                        for item in group["items"]
                    ),
                )
                for group in document["groups"]
            )
        ),
    )


def _supply_to_document(supply: Supply) -> dict[str, Any]:
    return {
        "mode": supply.mode,
        "flowLpm": supply.flow_lpm,
        "pressureBar": supply.pressure_bar,
        "bucketSeconds": supply.bucket_seconds,
        "presetId": supply.preset_id,
    }


def _supply_from_document(document: dict[str, Any]) -> Supply:
    return Supply(
        mode=document["mode"],
        flow_lpm=document["flowLpm"],
        pressure_bar=document["pressureBar"],
        bucket_seconds=document["bucketSeconds"],
        preset_id=document["presetId"],
    )


def _layers_to_document(layers: StoredLayers) -> dict[str, Any]:
    layout = layers.layout
    return {
        "heads": [
            {
                "id": head.id,
                "x": head.x,
                "y": head.y,
                "nozzleId": head.nozzle_id,
                "orientationDeg": head.orientation_deg,
                "arcDeg": head.arc_deg,
                "throwM": head.throw_m,
                "family": head.family,
                "pressureBar": head.pressure_bar,
            }
            for head in layout.heads
        ],
        "zones": [
            {
                "number": zone.number,
                "headIds": list(zone.head_ids),
                "family": zone.family,
                "pressureBar": zone.pressure_bar,
                "flowLpm": zone.flow_lpm,
                "precipSquareMinMmh": zone.precip_square_min_mmh,
                "precipSquareMaxMmh": zone.precip_square_max_mmh,
            }
            for zone in layout.zones
        ],
        "zoneFlowLimitLpm": layout.zone_flow_limit_lpm,
        "costPln": layout.cost_pln,
        "dryAreaM2": layout.dry_area_m2,
        "dryCells": [list(cell) for cell in layout.dry_cells],
        "onceAreaM2": layout.once_area_m2,
        "onceCells": [list(cell) for cell in layout.once_cells],
        "cellSizeM": layout.cell_size_m,
        "areas": [
            {
                "exterior": [list(corner) for corner in area.exterior],
                "interiors": [[list(corner) for corner in ring] for ring in area.interiors],
                "piece": area.piece,
                "family": area.family,
                "pressureBar": area.pressure_bar,
            }
            for area in layout.areas
        ],
        "findings": [
            {
                "headId": finding.head_id,
                "kind": finding.kind,
                "otherHeadId": finding.other_head_id,
                "blockers": list(finding.blockers),
            }
            for finding in layout.findings
        ],
        "states": {"heads": layers.states.heads, "zones": layers.states.zones, "pipes": layers.states.pipes},
        "pipes": None if layers.pipes is None else _pipes_to_document(layers.pipes),
        "stale": layers.stale,
    }


def _pipes_to_document(pipes: Pipes) -> dict[str, Any]:
    return {
        "outdated": pipes.outdated,
        "networks": [
            {
                "zoneNumber": network.zone_number,
                "nodes": [list(node) for node in network.nodes],
                "segments": [list(segment) for segment in network.segments],
            }
            for network in pipes.networks
        ],
    }


def _pipes_from_document(document: dict[str, Any]) -> Pipes:
    return Pipes(
        tuple(
            PipeNetwork(
                network["zoneNumber"],
                tuple((x, y) for x, y in network["nodes"]),
                tuple((start, end) for start, end in network["segments"]),
            )
            for network in document["networks"]
        ),
        outdated=document["outdated"],
    )


def _layers_from_document(document: dict[str, Any]) -> StoredLayers:
    layout = Layout(
        heads=tuple(
            Head(
                id=head["id"],
                x=head["x"],
                y=head["y"],
                nozzle_id=head["nozzleId"],
                orientation_deg=head["orientationDeg"],
                arc_deg=head["arcDeg"],
                throw_m=head["throwM"],
                family=head.get("family", ""),
                pressure_bar=head.get("pressureBar"),
            )
            for head in document["heads"]
        ),
        cost_pln=document["costPln"],
        dry_area_m2=document["dryAreaM2"],
        dry_cells=tuple((x, y) for x, y in document["dryCells"]),
        cell_size_m=document["cellSizeM"],
        # Layers saved before zoning have no zones and no limit.
        zones=tuple(
            LayoutZone(
                number=zone["number"],
                head_ids=tuple(zone["headIds"]),
                family=zone["family"],
                pressure_bar=zone["pressureBar"],
                flow_lpm=zone["flowLpm"],
                precip_square_min_mmh=zone["precipSquareMinMmh"],
                precip_square_max_mmh=zone["precipSquareMaxMmh"],
            )
            for zone in document.get("zones", [])
        ),
        zone_flow_limit_lpm=document.get("zoneFlowLimitLpm"),
        # Layers saved before editing know no lawn watered once, areas or findings.
        once_area_m2=document.get("onceAreaM2", 0.0),
        once_cells=tuple((x, y) for x, y in document.get("onceCells", [])),
        areas=tuple(
            LayoutArea(
                exterior=tuple((x, y) for x, y in area["exterior"]),
                interiors=tuple(tuple((x, y) for x, y in ring) for ring in area["interiors"]),
                piece=area["piece"],
                family=area["family"],
                pressure_bar=area["pressureBar"],
            )
            for area in document.get("areas", [])
        ),
        findings=tuple(
            LayoutFinding(
                head_id=finding["headId"],
                kind=finding["kind"],
                other_head_id=finding["otherHeadId"],
                blockers=tuple(finding["blockers"]),
            )
            for finding in document.get("findings", [])
        ),
    )
    states = document.get("states", {})
    return StoredLayers(
        layout,
        document["stale"],
        LayerStates(states.get("heads", "auto"), states.get("zones", "auto"), states.get("pipes", "auto")),
        # Layers saved before the planner laid pipes have none.
        None if document.get("pipes") is None else _pipes_from_document(document["pipes"]),
    )


def _from_document(document: dict[str, Any]) -> StoredPlan:
    return StoredPlan(
        id=document["id"],
        name=document["name"],
        address=PlanAddress(**document["address"]),
        garden=garden_from_json(json.dumps(document["garden"])),
        import_notice=document["importNotice"],
        step=document["step"],
        updated_at=datetime.fromisoformat(document["updatedAt"]),
        stages=Stages(**document.get("stages", {})),
        supply=None if document.get("supply") is None else _supply_from_document(document["supply"]),
        layers=None if document.get("layers") is None else _layers_from_document(document["layers"]),
        # Plans saved before acceptance was kept have none.
        acceptance=None if document.get("acceptance") is None else _acceptance_from_document(document["acceptance"]),
    )
