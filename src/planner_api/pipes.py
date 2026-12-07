"""The pipes of a plan: each zone's pipe from the manifold, laid when the owner asks and edited by hand.

A pipe is a network of nodes joined by straight segments, one network to a zone; where zones
share a route their networks lie on the same line, and nothing here joins them. Routing lays them over the
settled heads and zones; the owner may then move, bend, delete and draw them as they like.
Nothing here blocks: what is wrong with a pipe is a finding.
"""

from __future__ import annotations

import math
from collections.abc import Mapping, Sequence
from dataclasses import dataclass

from shapely.geometry import LineString
from shapely.geometry import Point as ShapelyPoint
from shapely.ops import unary_union

from planner_api.heads import placement_of, spec_of
from planner_api.layout import Layout, LayoutZone
from sprinkler_placement.domain import OperatingPoint, Point, SprinklerType
from sprinkler_placement.garden import Garden, ObstacleCategory
from sprinkler_placement.routing import Fittings, TrenchNetwork, TrenchSegment, fittings_of, route_pipes
from sprinkler_placement.zoning import Zone

# Positions are kept to the millimetre, as the heads are.
_POSITION_DECIMALS = 3
# A head is joined to its zone's pipe when the pipe passes this close to it: the owner's pipe is snapped to
# the head, so anything further off is a pipe that stops short.
HEAD_REACH_M = 0.05
# A pipe is under a building, beyond the parcel or through the ground cut away from the garden when this much of it
# is: less is a line drawn along a wall or a fence.
_TRESPASS_M = 0.05
# A pipe is through the cut-away ground when more than _TRESPASS_M of its length lies in it, as with a building. One
# drawn along the edge lies on the ground's boundary, not in it: the ground is shrunk by a millimetre, the precision
# the positions are kept to, so that such a pipe is not counted as inside.
_EDGE_M = 0.001

HEAD_UNCONNECTED = "head_unconnected"
UNDER_BUILDING = "under_building"
OUTSIDE_PARCEL = "outside_parcel"
OUTSIDE_GARDEN = "outside_garden"


class NoSourceError(ValueError):
    """The garden has no source to lay pipes from."""


class NoZonesError(ValueError):
    """The layout has no zones to lay pipes for: it was made before zoning, or the owner deleted every zone."""


class PipesInvalidError(ValueError):
    """The pipes sent name a zone the plan does not have twice or at all, or a node that is not there."""


@dataclass(frozen=True, slots=True)
class PipeNetwork:
    """One zone's pipe: ``nodes`` in the garden's plane and ``segments``, each the indices of two nodes."""

    zone_number: int
    nodes: tuple[tuple[float, float], ...]
    segments: tuple[tuple[int, int], ...]

    @property
    def length_m(self) -> float:
        """Return how much pipe the zone needs."""
        return sum(math.dist(self.nodes[start], self.nodes[end]) for start, end in self.segments)


@dataclass(frozen=True, slots=True)
class Pipes:
    """The pipes of a plan, a network to a zone.

    ``outdated`` says automatic pipes were laid for heads or zones that have changed since: they
    are kept and shown until the owner lays them again.
    """

    networks: tuple[PipeNetwork, ...]
    outdated: bool = False


@dataclass(frozen=True, slots=True)
class PipeFinding:
    """A rule one zone's pipe breaks: ``kind`` is ``head_unconnected`` (``head_id`` is not on the pipe),
    ``under_building``, ``outside_parcel`` or ``outside_garden`` (through the ground cut away from the garden)."""

    zone_number: int
    kind: str
    head_id: str | None = None


@dataclass(frozen=True, slots=True)
class ZoneSummary:
    """What a zone's pipe takes to build: its length and the fittings it needs."""

    zone_number: int
    length_m: float
    fittings: Fittings


def lay_pipes(garden: Garden, layout: Layout, catalog: Sequence[SprinklerType]) -> Pipes:
    """Return the pipes routing lays for the settled heads and zones, from the garden's source.

    Raises ``NoSourceError``, ``NoZonesError``, ``UnknownNozzleError``, ``ArcUnavailableError`` or
    ``ThrowOutOfRangeError``.
    """
    if garden.source is None:
        raise NoSourceError
    if not layout.zones:
        raise NoZonesError
    placements = [placement_of(spec_of(head), catalog) for head in layout.heads]
    index = {head.id: position for position, head in enumerate(layout.heads)}
    zones = [_zone_of(zone, index) for zone in layout.zones]
    network = route_pipes(placements, zones, garden, garden.source)
    return Pipes(_networks_of(network, [zone.number for zone in layout.zones]))


def outdated(pipes: Pipes | None) -> Pipes | None:
    """Return the pipes as they stand once the heads or zones changed under them."""
    return None if pipes is None else Pipes(pipes.networks, outdated=True)


def edited_pipes(layout: Layout, networks: Sequence[PipeNetwork]) -> Pipes:
    """Return the pipes the owner leaves, the positions kept to the millimetre.

    The network of a zone the layout no longer has (the zones were deleted or cut again since the pipes were laid)
    is dropped, so that pipes still holding one can be saved. Raises ``PipesInvalidError`` for a zone given twice
    or a segment that names a node the network does not have.
    """
    numbers = {zone.number for zone in layout.zones}
    networks = [network for network in networks if network.zone_number in numbers]
    seen: set[int] = set()
    for network in networks:
        if network.zone_number in seen:
            raise PipesInvalidError(network.zone_number)
        seen.add(network.zone_number)
        if any(not 0 <= node < len(network.nodes) for segment in network.segments for node in segment):
            raise PipesInvalidError(network.zone_number)
    return Pipes(
        tuple(
            PipeNetwork(
                network.zone_number,
                tuple((round(x, _POSITION_DECIMALS), round(y, _POSITION_DECIMALS)) for x, y in network.nodes),
                network.segments,
            )
            for network in networks
        )
    )


def judge(garden: Garden, layout: Layout, pipes: Pipes) -> tuple[PipeFinding, ...]:
    """Return what is wrong with the pipes: heads off their zone's pipe, and pipes under buildings, beyond the
    parcel or through the ground cut away from the garden, each zone once for each of the last three. A pipe that
    leaves the parcel through the cut-away ground raises both of the last two. A zone with no network has no pipe,
    so every head of it is off it; a network of a zone the layout no longer has is not judged."""
    heads = {head.id: head for head in layout.heads}
    buildings = unary_union(
        [obstacle.outline for obstacle in garden.obstacles if obstacle.category is ObstacleCategory.BUILDING]
    )
    parcel = garden.parcel_region.buffer(_TRESPASS_M)
    cut_away = garden.cut_away_ground.buffer(-_EDGE_M)
    networks = {network.zone_number: network for network in pipes.networks}
    findings: list[PipeFinding] = []
    for zone in sorted(layout.zones, key=lambda zone: zone.number):
        network = networks.get(zone.number, PipeNetwork(zone.number, (), ()))
        lines = [LineString([network.nodes[start], network.nodes[end]]) for start, end in network.segments]
        laid = unary_union(lines)
        for head_id in zone.head_ids:
            head = heads[head_id]
            if laid.is_empty or laid.distance(ShapelyPoint(head.x, head.y)) > HEAD_REACH_M:
                findings.append(PipeFinding(zone.number, HEAD_UNCONNECTED, head_id))
        if not buildings.is_empty and any(line.intersection(buildings).length > _TRESPASS_M for line in lines):
            findings.append(PipeFinding(zone.number, UNDER_BUILDING))
        if any(line.difference(parcel).length > _TRESPASS_M for line in lines):
            findings.append(PipeFinding(zone.number, OUTSIDE_PARCEL))
        if not cut_away.is_empty and any(line.intersection(cut_away).length > _TRESPASS_M for line in lines):
            findings.append(PipeFinding(zone.number, OUTSIDE_GARDEN))
    return tuple(findings)


def summarise(garden: Garden, layout: Layout, pipes: Pipes) -> tuple[ZoneSummary, ...]:
    """Return, per zone, the length of its pipe and the fittings it needs, for the shopping list.

    A segment that ends at the manifold or at one of the zone's heads is a spur, which pays no elbow where it
    meets the trench; each head of the zone gets a connector.
    """
    if garden.source is None:
        return ()
    source = garden.source
    heads = {head.id: Point(head.x, head.y) for head in layout.heads}
    zones = {zone.number: zone for zone in layout.zones}
    summaries = []
    for network in sorted(pipes.networks, key=lambda network: network.zone_number):
        zone = zones.get(network.zone_number)
        if zone is None:
            continue
        ends = [source, *(heads[head_id] for head_id in zone.head_ids)]
        nodes = [Point(x, y) for x, y in network.nodes]
        segments = tuple(
            TrenchSegment(
                nodes[start],
                nodes[end],
                (zone.number,),
                is_lead=any(
                    node.distance_to(end_point) <= HEAD_REACH_M for node in (nodes[start], nodes[end]) for end_point in ends
                ),
            )
            for start, end in network.segments
        )
        summaries.append(ZoneSummary(zone.number, network.length_m, fittings_of(segments, source, len(zone.head_ids))))
    return tuple(summaries)


def _zone_of(zone: LayoutZone, index: Mapping[str, int]) -> Zone:
    return Zone(
        number=zone.number,
        operating_point=OperatingPoint(zone.family, zone.pressure_bar),
        head_indices=tuple(sorted(index[head_id] for head_id in zone.head_ids)),
        flow_lpm=zone.flow_lpm,
        precip_square_min_mmh=zone.precip_square_min_mmh,
        precip_square_max_mmh=zone.precip_square_max_mmh,
    )


def _networks_of(network: TrenchNetwork, numbers: Sequence[int]) -> tuple[PipeNetwork, ...]:
    """Return every zone's pipe as nodes and segments, a zone routing could lay nothing for with none."""
    laid = {pipe.zone_number: pipe for pipe in network.pipes}
    networks = []
    for number in sorted(numbers):
        pipe = laid.get(number)
        nodes: dict[tuple[float, float], int] = {}
        segments: list[tuple[int, int]] = []
        for segment in () if pipe is None else pipe.segments:
            ends = [
                nodes.setdefault(
                    (round(point.x, _POSITION_DECIMALS), round(point.y, _POSITION_DECIMALS)), len(nodes)
                )
                for point in (segment.start, segment.end)
            ]
            if ends[0] != ends[1]:
                segments.append((ends[0], ends[1]))
        networks.append(PipeNetwork(number, tuple(nodes), tuple(segments)))
    return tuple(networks)
