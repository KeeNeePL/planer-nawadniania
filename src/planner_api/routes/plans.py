"""Plans: create one from an address, read it, look its address up again, run its lookup stages, and accept it."""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import replace
from datetime import UTC, datetime
from typing import Annotated

from fastapi import APIRouter, Depends, Request, Response, status

from cadastral_lookup.models import AerialPhoto, UtilityMap
from cadastral_lookup.exceptions import (
    AmbiguousParcelError,
    CadastralLookupError,
    GeocodeNotFoundError,
    ParcelNotFoundError,
)
from planner_api.garden_edit import check_garden, garden_with_shapes, shape_views
from planner_api.lookup import AddressLookup, FoundBuildings, FoundParcel
from planner_api.plan_warnings import plan_warnings
from planner_api.routes.common import SAVE, Jobs, Prices, SprinklerTypes, Store, api_error, get_plan
from planner_api.schemas import (
    AddressRequest,
    AerialSnapshot,
    GardenChecked,
    GardenRequest,
    KnownRequest,
    MainsRequest,
    Plan,
    PlanSummary,
    PlanWarning,
    PlanWarnings,
    PumpRequest,
    RenameRequest,
    StepRequest,
    SupplyRequest,
    UtilitySnapshot,
    aerial_snapshot_view,
    drawn_shapes,
    garden_checked_view,
    plan_summary_view,
    plan_view,
    utility_snapshot_view,
)
from planner_api.shopping import shopping_list
from planner_api.store import (
    PlanAddress,
    PlanNotFoundError,
    PlanStore,
    Stages,
    StoredAcceptance,
    StoredLayers,
    StoredPlan,
    plan_fingerprint,
)
from planner_api.supply import PumpPreset, Supply, known_supply, mains_supply, pump_supply
from sprinkler_placement.persistence import garden_to_json

router = APIRouter(prefix="/api/plans")


def _pumps(request: Request) -> Sequence[PumpPreset]:
    pumps: Sequence[PumpPreset] = request.app.state.pumps
    return pumps


def _lookup(request: Request) -> AddressLookup:
    lookup: AddressLookup = request.app.state.lookup
    return lookup


Lookup = Annotated[AddressLookup, Depends(_lookup)]
Pumps = Annotated[Sequence[PumpPreset], Depends(_pumps)]


@router.post("", status_code=status.HTTP_201_CREATED)
def create_plan(body: AddressRequest, store: Store, lookup: Lookup, sprinkler_types: SprinklerTypes) -> Plan:
    """Look an address up and save a new plan holding the parcel found there.

    The buildings are a stage of their own (``POST /{id}/buildings``).
    """
    found = _find_parcel(lookup, body.address)
    plan = StoredPlan(
        id=store.new_id(),
        name=found.matched_address,
        address=PlanAddress(typed=body.address, matched=found.matched_address),
        garden=found.garden,
        import_notice=None,
        step="adres",
        updated_at=datetime.now(UTC),
        stages=Stages(buildings="pending", utility="pending", aerial="pending"),
    )
    store.save(plan)
    return plan_view(plan, sprinkler_types)


@router.get("")
def list_plans(store: Store) -> list[PlanSummary]:
    """List the saved plans, newest change first. A file that cannot be read is listed as damaged."""
    return [plan_summary_view(entry) for entry in store.listing()]


@router.get("/{plan_id}")
def read_plan(plan_id: str, store: Store, sprinkler_types: SprinklerTypes) -> Plan:
    return plan_view(get_plan(store, plan_id), sprinkler_types)


@router.patch("/{plan_id}")
def rename_plan(plan_id: str, body: RenameRequest, store: Store, sprinkler_types: SprinklerTypes) -> Plan:
    """Give a plan another name; its address is left alone."""
    with SAVE:
        plan = replace(get_plan(store, plan_id), name=body.name, updated_at=datetime.now(UTC))
        store.save(plan)
    return plan_view(plan, sprinkler_types)


@router.delete("/{plan_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_plan(plan_id: str, store: Store) -> None:
    """Delete a plan for good, damaged or not."""
    try:
        with SAVE:
            store.delete(plan_id)
    except PlanNotFoundError:
        raise api_error(status.HTTP_404_NOT_FOUND, "plan_not_found") from None


@router.put("/{plan_id}/garden")
def save_garden(plan_id: str, body: GardenRequest, store: Store) -> GardenChecked:
    """Keep the garden the UI describes, answering with what validating it found.

    Saved as it is, even when it has problems: the owner fixes them by editing.
    Refused while the buildings are still being imported, since the import
    would replace what was drawn meanwhile.
    """
    with SAVE:
        plan = get_plan(store, plan_id)
        if plan.stages.buildings == "pending":
            raise api_error(status.HTTP_409_CONFLICT, "buildings_pending")
        shapes = drawn_shapes(body)
        garden = garden_with_shapes(plan.garden, shapes, body.source)
        store.save(
            replace(
                plan,
                garden=garden,
                layers=_stale_if(plan.layers, garden_to_json(garden) != garden_to_json(plan.garden)),
                updated_at=datetime.now(UTC),
            )
        )
    return garden_checked_view(check_garden(garden, shapes))


@router.put("/{plan_id}/supply")
def save_supply(plan_id: str, body: SupplyRequest, store: Store, pumps: Pumps, sprinkler_types: SprinklerTypes) -> Plan:
    """Keep the supply the owner describes, with the flow and pressure it gives.

    A pump preset is copied into the plan, so a later change to the preset list
    leaves saved plans as they were.
    """
    supply = _supply_from(body, pumps)
    with SAVE:
        plan = get_plan(store, plan_id)
        plan = replace(
            plan,
            supply=supply,
            layers=_stale_if(plan.layers, supply != plan.supply),
            updated_at=datetime.now(UTC),
        )
        store.save(plan)
    return plan_view(plan, sprinkler_types)


@router.put("/{plan_id}/step")
def save_step(plan_id: str, body: StepRequest, store: Store, sprinkler_types: SprinklerTypes) -> Plan:
    """Remember the rail step a plan is on, so that reopening it comes back there."""
    with SAVE:
        plan = replace(get_plan(store, plan_id), step=body.step, updated_at=datetime.now(UTC))
        store.save(plan)
    return plan_view(plan, sprinkler_types)


@router.get("/{plan_id}/warnings")
def read_warnings(plan_id: str, store: Store) -> PlanWarnings:
    """List what is worth checking in the plan before it is accepted; never blocking."""
    plan = get_plan(store, plan_id)
    if plan.layers is None:
        raise api_error(status.HTTP_409_CONFLICT, "no_layers")
    return PlanWarnings(
        warnings=[
            PlanWarning(kind=warning.kind, text=warning.text)
            for warning in plan_warnings(plan, check_garden(plan.garden, shape_views(plan.garden)).lawn_area_m2)
        ]
    )


@router.post("/{plan_id}/accept")
def accept_plan(plan_id: str, store: Store, jobs: Jobs, prices: Prices, sprinkler_types: SprinklerTypes) -> Plan:
    """Accept the plan as it stands, keeping its shopping list with the prices of today.

    Whatever the warnings say, accepting never waits for the owner to fix them; it is refused only while
    there is no plan, its pipes have never been laid or a solve is still running. Pipes outdated since are
    a warning, not a refusal. Accepting again replaces the list.
    """
    with SAVE:
        plan = get_plan(store, plan_id)
        if plan.layers is None:
            raise api_error(status.HTTP_409_CONFLICT, "no_layers")
        if jobs.is_running():
            raise api_error(status.HTTP_409_CONFLICT, "solve_running")
        if plan.layers.pipes is None:
            raise api_error(status.HTTP_409_CONFLICT, "no_pipes")
        now = datetime.now(UTC)
        shopping = shopping_list(plan.garden, plan.layers.layout, plan.layers.pipes, prices)
        plan = replace(plan, acceptance=StoredAcceptance(now, plan_fingerprint(plan), shopping), updated_at=now)
        store.save(plan)
    return plan_view(plan, sprinkler_types)


@router.post("/{plan_id}/lookup")
def look_up_again(plan_id: str, body: AddressRequest, store: Store, lookup: Lookup, sprinkler_types: SprinklerTypes) -> Plan:
    """Replace a plan's address; its garden starts over from the new parcel.

    A plan still named after its old address takes the new one's name.
    """
    plan = get_plan(store, plan_id)
    found = _find_parcel(lookup, body.address)
    named_after_address = plan.name == plan.address.matched
    plan = replace(
        plan,
        name=found.matched_address if named_after_address else plan.name,
        address=PlanAddress(typed=body.address, matched=found.matched_address),
        garden=found.garden,
        import_notice=None,
        step="adres",
        updated_at=datetime.now(UTC),
        stages=Stages(buildings="pending", utility="pending", aerial="pending"),
        layers=None,
        acceptance=None,
    )
    with SAVE:
        store.save(plan)
    return plan_view(plan, sprinkler_types)


@router.post("/{plan_id}/buildings")
def import_buildings(plan_id: str, store: Store, lookup: Lookup, sprinkler_types: SprinklerTypes) -> Plan:
    """Import the plan's buildings, answering when the import ends.

    The result is saved only if the plan still has the parcel the import
    started from; after an address change the plan is returned as it is.
    """
    plan = get_plan(store, plan_id)
    started_from = plan.garden.lookup_id
    if plan.stages.buildings == "done" or started_from is None:
        return plan_view(plan, sprinkler_types)
    try:
        found = lookup.find_buildings(started_from)
    except Exception:  # noqa: BLE001 - a failed import must end the stage, never block the plan
        found = FoundBuildings((), "Buildings may be missing: the search failed")
    with SAVE:
        plan = get_plan(store, plan_id)
        if plan.garden.lookup_id == started_from and plan.stages.buildings == "pending":
            plan = replace(
                plan,
                garden=replace(plan.garden, obstacles=found.obstacles),
                import_notice=found.notice,
                stages=replace(plan.stages, buildings="done"),
                updated_at=datetime.now(UTC),
            )
            store.save(plan)
    return plan_view(plan, sprinkler_types)


@router.post("/{plan_id}/utility-map")
def snapshot_utility_map(plan_id: str, store: Store, lookup: Lookup, sprinkler_types: SprinklerTypes) -> Plan:
    """Snapshot the plan's utility map, answering when the stage ends.

    Whatever the outcome, the stage ends and the snapshot is kept with the
    lookup; only a plan whose address changed meanwhile ignores it.
    """
    plan = get_plan(store, plan_id)
    started_from = plan.garden.lookup_id
    if plan.stages.utility == "done" or started_from is None:
        return plan_view(plan, sprinkler_types)
    try:
        lookup.find_utility_map(started_from)
    except Exception:  # noqa: BLE001 - a failed snapshot must end the stage, never block the plan
        pass
    with SAVE:
        plan = get_plan(store, plan_id)
        if plan.garden.lookup_id == started_from and plan.stages.utility == "pending":
            plan = replace(
                plan,
                stages=replace(plan.stages, utility="done"),
                updated_at=datetime.now(UTC),
            )
            store.save(plan)
    return plan_view(plan, sprinkler_types)


@router.get("/{plan_id}/utility-map")
def read_utility_map(plan_id: str, store: Store, lookup: Lookup) -> UtilitySnapshot:
    """Serve the stored snapshot of the plan's utility map; KIUT is not called."""
    return utility_snapshot_view(_stored_utility_map(plan_id, store, lookup))


@router.get("/{plan_id}/utility-map/{network_type}.png")
def read_utility_layer(plan_id: str, network_type: str, store: Store, lookup: Lookup) -> Response:
    """Serve one network type's image of the stored snapshot."""
    png = _stored_utility_map(plan_id, store, lookup).layers.get(network_type)
    if png is None:
        raise api_error(status.HTTP_404_NOT_FOUND, "utility_map_not_found")
    return Response(png, media_type="image/png", headers={"Cache-Control": "private, max-age=3600"})


@router.post("/{plan_id}/aerial-photo")
def snapshot_aerial_photo(plan_id: str, store: Store, lookup: Lookup, sprinkler_types: SprinklerTypes) -> Plan:
    """Snapshot the aerial photo around the plan's parcel, answering when the stage ends.

    Whatever the outcome, the stage ends and the snapshot is kept with the
    lookup; only a plan whose address changed meanwhile ignores it.
    """
    plan = get_plan(store, plan_id)
    started_from = plan.garden.lookup_id
    if plan.stages.aerial == "done" or started_from is None:
        return plan_view(plan, sprinkler_types)
    try:
        lookup.find_aerial_photo(started_from)
    except Exception:  # noqa: BLE001 - a failed snapshot must end the stage, never block the plan
        pass
    with SAVE:
        plan = get_plan(store, plan_id)
        if plan.garden.lookup_id == started_from and plan.stages.aerial == "pending":
            plan = replace(
                plan,
                stages=replace(plan.stages, aerial="done"),
                updated_at=datetime.now(UTC),
            )
            store.save(plan)
    return plan_view(plan, sprinkler_types)


@router.get("/{plan_id}/aerial-photo")
def read_aerial_photo(plan_id: str, store: Store, lookup: Lookup) -> AerialSnapshot:
    """Serve what is known of the stored aerial photo; GUGiK is not called."""
    return aerial_snapshot_view(_stored_aerial_photo(plan_id, store, lookup))


@router.get("/{plan_id}/aerial-photo.jpg")
def read_aerial_image(plan_id: str, store: Store, lookup: Lookup) -> Response:
    """Serve the image of the stored aerial photo."""
    image = _stored_aerial_photo(plan_id, store, lookup).image
    if image is None:
        raise api_error(status.HTTP_404_NOT_FOUND, "aerial_photo_not_found")
    return Response(image, media_type="image/jpeg", headers={"Cache-Control": "private, max-age=3600"})


def _stored_aerial_photo(plan_id: str, store: PlanStore, lookup: AddressLookup) -> AerialPhoto:
    lookup_id = get_plan(store, plan_id).garden.lookup_id
    photo = None if lookup_id is None else lookup.get_aerial_photo(lookup_id)
    if photo is None:
        raise api_error(status.HTTP_404_NOT_FOUND, "aerial_photo_not_found")
    return photo


def _stored_utility_map(plan_id: str, store: PlanStore, lookup: AddressLookup) -> UtilityMap:
    lookup_id = get_plan(store, plan_id).garden.lookup_id
    snapshot = None if lookup_id is None else lookup.get_utility_map(lookup_id)
    if snapshot is None:
        raise api_error(status.HTTP_404_NOT_FOUND, "utility_map_not_found")
    return snapshot


def _stale_if(layers: StoredLayers | None, changed: bool) -> StoredLayers | None:
    """The layers of a plan after a change to what they were solved for: stale once something changed."""
    return layers if layers is None or not changed else replace(layers, stale=True)


def _supply_from(request: SupplyRequest, pumps: Sequence[PumpPreset]) -> Supply:
    match request:
        case MainsRequest():
            return mains_supply(request.bucket_seconds, request.pressure_bar)
        case KnownRequest():
            return known_supply(request.flow_lpm, request.pressure_bar)
        case PumpRequest():
            preset = next((pump for pump in pumps if pump.id == request.preset_id), None)
            if preset is None:
                raise api_error(status.HTTP_422_UNPROCESSABLE_CONTENT, "pump_preset_not_found")
            return pump_supply(preset)


def _find_parcel(lookup: AddressLookup, address: str) -> FoundParcel:
    """Find a parcel, turning the lookup's failures into answers the UI can word."""
    try:
        return lookup.find_parcel(address)
    except GeocodeNotFoundError:
        raise api_error(status.HTTP_422_UNPROCESSABLE_CONTENT, "address_not_found") from None
    except (ParcelNotFoundError, AmbiguousParcelError):
        raise api_error(status.HTTP_422_UNPROCESSABLE_CONTENT, "parcel_not_found") from None
    except CadastralLookupError:
        raise api_error(status.HTTP_502_BAD_GATEWAY, "lookup_unavailable") from None
