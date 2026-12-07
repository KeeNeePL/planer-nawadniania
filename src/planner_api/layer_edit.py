"""Editing the layers of a plan by hand: the owner's heads, zones or pipes in, the layers they leave behind out.

The owner sends all their heads. The server finds what each throws and draws, judges them, and
while the zones are still derived automatically cuts them again over the areas the solve planned on.
Zones edited by hand are left as they are. A hand edit to the heads or the zones is terminal; the zones the owner gathers need not be ones zoning would cut. Pipes are laid only when the owner asks,
and are not cut again after a change to the heads or zones: automatic pipes become outdated and stay as they were, and pipes the owner edited stay as drawn. Nothing here blocks: what is wrong with a head, a zone or a pipe is a
finding.
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import replace

from planner_api.heads import HeadSpec, UnknownNozzleError, placement_of, spec_of
from planner_api.layout import Layout, LayoutZone, head_of, layout_with, with_zones, zone_of, zones_of
from planner_api.pipes import PipeNetwork, Pipes, edited_pipes, lay_pipes, outdated
from planner_api.store import StoredLayers, StoredPlan
from sprinkler_placement.domain import Placement, Point, SprinklerType
from sprinkler_placement.evaluation import evaluate
from sprinkler_placement.new_head import new_head, operating_point_at
from sprinkler_placement.zoning import zone_heads

# Positions are kept to the millimetre, angles to a tenth of a degree, as the heads of a solve are.
_POSITION_DECIMALS = 3
_ANGLE_DECIMALS = 1


class DuplicateHeadIdsError(ValueError):
    """Two heads are given the same id."""


class HeadUnknownError(LookupError):
    """A zone names a head the plan does not have."""


class HeadInTwoZonesError(ValueError):
    """A head is put in two zones."""


class NoSupplyError(ValueError):
    """The plan has no supply, or no source, to cut zones for."""


class NoNozzleError(LookupError):
    """No sprinkler type the supply can run has the operating point."""


def edit_heads(
    plan: StoredPlan, layers: StoredLayers, specs: Sequence[HeadSpec], catalog: Sequence[SprinklerType]
) -> StoredLayers:
    """Return the layers of ``plan`` with the heads the owner left, judged, and the zones cut again if automatic.

    ``catalog`` holds every sprinkler type, offered or not, since a plan may already use one that is
    no longer offered. Raises ``DuplicateHeadIdsError``, ``UnknownNozzleError``,
    ``ArcUnavailableError``, ``ThrowOutOfRangeError`` or ``NoSupplyError``.
    """
    ids = [spec.id for spec in specs]
    if len(set(ids)) != len(ids):
        raise DuplicateHeadIdsError
    placements = [placement_of(_rounded(spec), catalog) for spec in specs]
    heads = [head_of(head_id, placement) for head_id, placement in zip(ids, placements, strict=True)]
    layout = layers.layout
    if layers.states.zones == "auto":
        zones, limit = _cut_again(plan, placements, ids, layout)
    else:
        zones, limit = _kept(layout.zones, placements, ids), layout.zone_flow_limit_lpm
    evaluation = evaluate(plan.garden, placements, layout.cell_size_m)
    return StoredLayers(
        layout_with(heads, evaluation, zones, limit, layout.areas),
        stale=False,
        states=replace(layers.states, heads="edited"),
        pipes=_pipes_after_change(layers),
    )


def edit_zones(
    layers: StoredLayers, zone_head_ids: Sequence[Sequence[str]], catalog: Sequence[SprinklerType]
) -> StoredLayers:
    """Return the layers with the heads gathered into these zones, numbered in the order given.

    A head in none of them is in no zone; an empty list is a zone without heads. The zones layer
    then counts as edited by hand. Raises ``HeadUnknownError``, ``HeadInTwoZonesError``,
    ``UnknownNozzleError``, ``ArcUnavailableError`` or ``ThrowOutOfRangeError``.
    """
    layout = layers.layout
    types = _types_by_id(layout, catalog)
    seen: set[str] = set()
    for head_id in (head_id for ids in zone_head_ids for head_id in ids):
        if head_id not in types:
            raise HeadUnknownError(head_id)
        if head_id in seen:
            raise HeadInTwoZonesError(head_id)
        seen.add(head_id)
    zones = [zone_of(number, ids, types) for number, ids in enumerate(zone_head_ids, start=1)]
    return StoredLayers(
        with_zones(layout, zones), stale=False, states=replace(layers.states, zones="edited"), pipes=_pipes_after_change(layers)
    )


def derive_zones(
    plan: StoredPlan, layers: StoredLayers, catalog: Sequence[SprinklerType]
) -> StoredLayers:
    """Return the layers with the zones cut again over the areas the solve planned on, automatic once more.

    Raises ``NoSupplyError``, ``UnknownNozzleError``, ``ArcUnavailableError`` or
    ``ThrowOutOfRangeError``.
    """
    layout = layers.layout
    placements = [placement_of(spec_of(head), catalog) for head in layout.heads]
    zones, _ = _cut_again(plan, placements, [head.id for head in layout.heads], layout)
    return StoredLayers(
        with_zones(layout, zones), stale=False, states=replace(layers.states, zones="auto"), pipes=_pipes_after_change(layers)
    )


def lay_again(plan: StoredPlan, layers: StoredLayers, catalog: Sequence[SprinklerType]) -> StoredLayers:
    """Return the layers with the pipes laid for the heads and zones as they stand, automatic once more.

    Raises ``NoSourceError``, ``NoZonesError``, ``UnknownNozzleError``, ``ArcUnavailableError`` or
    ``ThrowOutOfRangeError``.
    """
    pipes = lay_pipes(plan.garden, layers.layout, catalog)
    return replace(layers, pipes=pipes, states=replace(layers.states, pipes="auto"))


def edit_pipes(layers: StoredLayers, networks: Sequence[PipeNetwork]) -> StoredLayers:
    """Return the layers with the pipes the owner leaves, which then count as edited by hand.

    Raises ``PipesInvalidError``.
    """
    return replace(layers, pipes=edited_pipes(layers.layout, networks), states=replace(layers.states, pipes="edited"))


def head_to_add(
    plan: StoredPlan,
    layers: StoredLayers,
    point: Point,
    catalog: Sequence[SprinklerType],
    offered: Sequence[SprinklerType],
) -> Placement:
    """Return the head a click at ``point`` adds: of the operating point of the area it lands on, with
    the widest arc that is legal there, among the types the plan's supply can run.

    Raises ``NoSupplyError`` or ``NoNozzleError``.
    """
    if plan.supply is None:
        raise NoSupplyError
    runnable = plan.supply.limits().runnable(offered)
    if not runnable:
        raise NoNozzleError
    areas = [area.to_area() for area in layers.layout.areas]
    standing = _placements_that_resolve(layers.layout, catalog)
    point_of_area = operating_point_at(point, areas, standing, runnable)
    try:
        return new_head(plan.garden, point, point_of_area, runnable)
    except ValueError:
        raise NoNozzleError from None


def _pipes_after_change(layers: StoredLayers) -> Pipes | None:
    """The pipes after the heads or zones changed: automatic ones are kept and outdated, edited ones stay as drawn."""
    return outdated(layers.pipes) if layers.states.pipes == "auto" else layers.pipes


def _rounded(spec: HeadSpec) -> HeadSpec:
    return replace(
        spec,
        x=round(spec.x, _POSITION_DECIMALS),
        y=round(spec.y, _POSITION_DECIMALS),
        orientation_deg=round(spec.orientation_deg, _ANGLE_DECIMALS),
        arc_deg=round(spec.arc_deg, _ANGLE_DECIMALS),
    )


def _cut_again(
    plan: StoredPlan, placements: Sequence[Placement], ids: Sequence[str], layout: Layout
) -> tuple[tuple[LayoutZone, ...], float | None]:
    if plan.supply is None or plan.garden.source is None:
        raise NoSupplyError
    limits = plan.supply.limits()
    areas = [area.to_area() for area in layout.areas]
    zones = zone_heads(placements, areas, limits, plan.garden.source)
    return zones_of(zones, ids), limits.zone_flow_lpm


def _kept(
    zones: Sequence[LayoutZone], placements: Sequence[Placement], ids: Sequence[str]
) -> tuple[LayoutZone, ...]:
    """Zones edited by hand as they were, less heads that are gone, with what the heads that stay draw and apply."""
    types = {head_id: placement.configuration.sprinkler_type for head_id, placement in zip(ids, placements, strict=True)}
    return tuple(
        zone_of(zone.number, [head_id for head_id in zone.head_ids if head_id in types], types) for zone in zones
    )


def _types_by_id(layout: Layout, catalog: Sequence[SprinklerType]) -> dict[str, SprinklerType]:
    return {
        head.id: placement_of(spec_of(head), catalog).configuration.sprinkler_type for head in layout.heads
    }


def _placements_that_resolve(layout: Layout, catalog: Sequence[SprinklerType]) -> list[Placement]:
    placements = []
    for head in layout.heads:
        try:
            placements.append(placement_of(spec_of(head), catalog))
        except (UnknownNozzleError, ValueError):
            continue
    return placements
