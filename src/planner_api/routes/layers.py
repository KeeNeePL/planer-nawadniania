"""Editing a plan's layers by hand: the heads, with the zones following while they are automatic, the zones, and the pipes."""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import replace
from datetime import UTC, datetime
from typing import Annotated

from fastapi import APIRouter, Depends, Request, status

from planner_api.heads import ArcUnavailableError, HeadSpec, ThrowOutOfRangeError, UnknownNozzleError
from planner_api.jobs import SolveJobs
from planner_api.layer_edit import (
    DuplicateHeadIdsError,
    HeadInTwoZonesError,
    HeadUnknownError,
    NoNozzleError,
    NoSupplyError,
    derive_zones,
    edit_heads,
    edit_pipes,
    edit_zones,
    head_to_add,
    lay_again,
)
from planner_api.layout import head_of
from planner_api.pipes import NoSourceError, NoZonesError, PipeNetwork, PipesInvalidError
from planner_api.routes.common import SAVE, Jobs, SprinklerTypes, Store, api_error, get_plan
from planner_api.schemas import (
    LayersRequest,
    NewHead,
    Nozzle,
    PlanLayers,
    PipesRequest,
    PointRequest,
    ZonesRequest,
    layers_view,
    nozzle_view,
)
from planner_api.store import StoredLayers, StoredPlan
from sprinkler_placement.domain import Point, SprinklerType
from sprinkler_placement.nozzle import nozzles_of

router = APIRouter(prefix="/api/plans")


def _catalog(request: Request) -> Sequence[SprinklerType]:
    types: Sequence[SprinklerType] = request.app.state.catalog_types
    return types


# Every sprinkler type of the plan's manufacturer, offered or not: a plan may use one no longer offered.
CatalogTypes = Annotated[Sequence[SprinklerType], Depends(_catalog)]


@router.put("/{plan_id}/layers")
def save_layers(plan_id: str, body: LayersRequest, store: Store, jobs: Jobs, catalog: CatalogTypes) -> PlanLayers:
    """Keep the heads the owner leaves, answering with the plan's layers and a fresh evaluation.

    The heads layer then counts as edited by hand. While the zones are automatic they are cut again
    over the areas the solve planned on; zones edited by hand are left alone. Refused while a solve
    runs and while the plan is stale: editing waits for the owner to plan again.
    """
    specs = [
        HeadSpec(
            head.id, head.x, head.y, head.nozzle_id, head.pressure_bar, head.orientation_deg, head.arc_deg, head.throw_m
        )
        for head in body.heads
    ]
    with SAVE:
        plan, layers = _editable(store, jobs, plan_id)
        try:
            edited = edit_heads(plan, layers, specs, catalog)
        except DuplicateHeadIdsError:
            raise api_error(status.HTTP_422_UNPROCESSABLE_CONTENT, "head_ids_repeat") from None
        except UnknownNozzleError:
            raise api_error(status.HTTP_422_UNPROCESSABLE_CONTENT, "nozzle_unknown") from None
        except ArcUnavailableError:
            raise api_error(status.HTTP_422_UNPROCESSABLE_CONTENT, "arc_unavailable") from None
        except ThrowOutOfRangeError:
            raise api_error(status.HTTP_422_UNPROCESSABLE_CONTENT, "throw_out_of_range") from None
        except NoSupplyError:
            raise api_error(status.HTTP_422_UNPROCESSABLE_CONTENT, "supply_missing") from None
        store.save(replace(plan, layers=edited, updated_at=datetime.now(UTC)))
    return layers_view(edited, plan.garden)


@router.put("/{plan_id}/zones")
def save_zones(plan_id: str, body: ZonesRequest, store: Store, jobs: Jobs, catalog: CatalogTypes) -> PlanLayers:
    """Keep the zones the owner leaves, answering with the plan's layers.

    Each zone names its heads and they are numbered in the order given; a head in none is in no zone.
    The zones layer then counts as edited by hand and is left alone from then on. Refused while a solve
    runs and while the plan is stale.
    """
    with SAVE:
        plan, layers = _editable(store, jobs, plan_id)
        try:
            edited = edit_zones(layers, [zone.head_ids for zone in body.zones], catalog)
        except HeadUnknownError:
            raise api_error(status.HTTP_422_UNPROCESSABLE_CONTENT, "head_unknown") from None
        except HeadInTwoZonesError:
            raise api_error(status.HTTP_422_UNPROCESSABLE_CONTENT, "head_in_two_zones") from None
        except UnknownNozzleError:
            raise api_error(status.HTTP_422_UNPROCESSABLE_CONTENT, "nozzle_unknown") from None
        except ArcUnavailableError:
            raise api_error(status.HTTP_422_UNPROCESSABLE_CONTENT, "arc_unavailable") from None
        except ThrowOutOfRangeError:
            raise api_error(status.HTTP_422_UNPROCESSABLE_CONTENT, "throw_out_of_range") from None
        store.save(replace(plan, layers=edited, updated_at=datetime.now(UTC)))
    return layers_view(edited, plan.garden)


@router.post("/{plan_id}/zones/derive")
def derive_zones_again(plan_id: str, store: Store, jobs: Jobs, catalog: CatalogTypes) -> PlanLayers:
    """Cut the zones again over the areas the solve planned on, which makes the zones layer automatic
    once more. The heads stay as they are. Refused while a solve runs and while the plan is stale."""
    with SAVE:
        plan, layers = _editable(store, jobs, plan_id)
        try:
            derived = derive_zones(plan, layers, catalog)
        except NoSupplyError:
            raise api_error(status.HTTP_422_UNPROCESSABLE_CONTENT, "supply_missing") from None
        except UnknownNozzleError:
            raise api_error(status.HTTP_422_UNPROCESSABLE_CONTENT, "nozzle_unknown") from None
        except ArcUnavailableError:
            raise api_error(status.HTTP_422_UNPROCESSABLE_CONTENT, "arc_unavailable") from None
        except ThrowOutOfRangeError:
            raise api_error(status.HTTP_422_UNPROCESSABLE_CONTENT, "throw_out_of_range") from None
        store.save(replace(plan, layers=derived, updated_at=datetime.now(UTC)))
    return layers_view(derived, plan.garden)


@router.post("/{plan_id}/pipes/lay")
def lay_pipes_again(plan_id: str, store: Store, jobs: Jobs, catalog: CatalogTypes) -> PlanLayers:
    """Lay the pipes for the heads and zones as they stand, which makes the pipes layer automatic. A solve
    never lays them; this does, and replaces pipes the owner drew. Refused while a solve runs and
    while the plan is stale, and for a plan without zones."""
    with SAVE:
        plan, layers = _editable(store, jobs, plan_id)
        try:
            laid = lay_again(plan, layers, catalog)
        except NoSourceError:
            raise api_error(status.HTTP_422_UNPROCESSABLE_CONTENT, "source_missing") from None
        except NoZonesError:
            raise api_error(status.HTTP_422_UNPROCESSABLE_CONTENT, "zones_missing") from None
        except UnknownNozzleError:
            raise api_error(status.HTTP_422_UNPROCESSABLE_CONTENT, "nozzle_unknown") from None
        except ArcUnavailableError:
            raise api_error(status.HTTP_422_UNPROCESSABLE_CONTENT, "arc_unavailable") from None
        except ThrowOutOfRangeError:
            raise api_error(status.HTTP_422_UNPROCESSABLE_CONTENT, "throw_out_of_range") from None
        store.save(replace(plan, layers=laid, updated_at=datetime.now(UTC)))
    return layers_view(laid, plan.garden)


@router.put("/{plan_id}/pipes")
def save_pipes(plan_id: str, body: PipesRequest, store: Store, jobs: Jobs) -> PlanLayers:
    """Keep the pipes the owner leaves, a network to a zone and all of them. The pipes layer then counts as
    edited by hand and stays as drawn from then on. Refused while a solve runs and while the plan is stale."""
    networks = [
        PipeNetwork(network.zone_number, tuple(network.nodes), tuple(network.segments)) for network in body.networks
    ]
    with SAVE:
        plan, layers = _editable(store, jobs, plan_id)
        try:
            edited = edit_pipes(layers, networks)
        except PipesInvalidError:
            raise api_error(status.HTTP_422_UNPROCESSABLE_CONTENT, "pipes_invalid") from None
        store.save(replace(plan, layers=edited, updated_at=datetime.now(UTC)))
    return layers_view(edited, plan.garden)


@router.post("/{plan_id}/new-head")
def add_head(
    plan_id: str, body: PointRequest, store: Store, jobs: Jobs, catalog: CatalogTypes, sprinkler_types: SprinklerTypes
) -> NewHead:
    """Say what a head added at a point would be: the operating point of the area it lands on, with the
    widest arc that is legal there. Nothing is saved: the UI adds the head to its own and saves them."""
    plan, layers = _editable(store, jobs, plan_id)
    try:
        placement = head_to_add(plan, layers, Point(body.x, body.y), catalog, sprinkler_types)
    except NoSupplyError:
        raise api_error(status.HTTP_422_UNPROCESSABLE_CONTENT, "supply_missing") from None
    except NoNozzleError:
        raise api_error(status.HTTP_422_UNPROCESSABLE_CONTENT, "nozzle_missing") from None
    head = head_of("", placement)  # the UI names the head itself
    return NewHead(
        x=head.x,
        y=head.y,
        nozzle_id=head.nozzle_id,
        pressure_bar=head.pressure_bar,
        orientation_deg=head.orientation_deg,
        arc_deg=head.arc_deg,
        throw_m=head.throw_m,
        family=head.family,
    )


@router.get("/{plan_id}/nozzles")
def list_nozzles(plan_id: str, store: Store, sprinkler_types: SprinklerTypes) -> list[Nozzle]:
    """List the nozzles a head of the plan may carry: those offered that the plan's supply can run, in
    the order the catalog names them."""
    plan = get_plan(store, plan_id)
    if plan.supply is None:
        raise api_error(status.HTTP_422_UNPROCESSABLE_CONTENT, "supply_missing")
    return [nozzle_view(nozzle) for nozzle in nozzles_of(plan.supply.limits().runnable(sprinkler_types))]


def _editable(store: Store, jobs: SolveJobs, plan_id: str) -> tuple[StoredPlan, StoredLayers]:
    """The plan and its layers, if they may be edited now."""
    plan = get_plan(store, plan_id)
    if plan.layers is None:
        raise api_error(status.HTTP_409_CONFLICT, "no_layers")
    if jobs.is_running():
        raise api_error(status.HTTP_409_CONFLICT, "solve_running")
    if plan.layers.stale:
        raise api_error(status.HTTP_409_CONFLICT, "plan_stale")
    return plan, plan.layers
