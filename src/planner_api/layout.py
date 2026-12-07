"""A placement layout as the plan keeps and shows it: the heads, the zones they are cut into, what they
cost, the lawn left dry or watered once, and what is wrong with the heads."""

from __future__ import annotations

import math
from collections import Counter
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, replace

from shapely.geometry import Polygon

from sprinkler_placement.domain import Area, OperatingPoint, Placement, Point, Solution, SprinklerType, WateredCell
from sprinkler_placement.evaluation import Evaluation
from sprinkler_placement.zoning import MATCHED_RATE_RATIO, Zone, heads_joined_by_seams

# Positions are kept to the millimetre and dry cells to the centimetre.
_HEAD_DECIMALS = 3
_CELL_DECIMALS = 2
_FLOW_DECIMALS = 3
_AREA_DECIMALS = 3
# Slack for comparing a sum of flows or a ratio of rates with its limit.
_TOLERANCE = 1e-9


@dataclass(frozen=True, slots=True)
class Head:
    """One installed head: where it stands and the stream it throws.

    ``orientation_deg`` is the direction of the arc's middle, counter-clockwise
    from the plane's x axis; ``arc_deg`` is how wide the arc is. ``family`` and
    ``pressure_bar`` are the operating point the head comes from, which the zone it is
    in must share; plans saved before zoning keep neither.
    """

    id: str
    x: float
    y: float
    nozzle_id: str
    orientation_deg: float
    arc_deg: float
    throw_m: float
    family: str = ""
    pressure_bar: float | None = None


@dataclass(frozen=True, slots=True)
class LayoutZone:
    """The heads on one valve, all of one operating point, with the flow they draw together.

    ``number`` counts the zones from 1, from the source outward. ``head_ids`` name heads of the
    layout. The precipitation rates are the lowest and highest square-spacing rate among the
    heads, ``None`` when none states one.
    """

    number: int
    head_ids: tuple[str, ...]
    family: str
    pressure_bar: float | None
    flow_lpm: float
    precip_square_min_mmh: float | None
    precip_square_max_mmh: float | None


@dataclass(frozen=True, slots=True)
class LayoutArea:
    """An area placement planned on, kept so that zones can be cut again after a head is edited.

    ``exterior`` and ``interiors`` are the outline's rings in the garden's plane, open. ``piece``
    counts the lawn pieces from 1.
    """

    exterior: tuple[tuple[float, float], ...]
    interiors: tuple[tuple[tuple[float, float], ...], ...]
    piece: int
    family: str
    pressure_bar: float | None

    def to_area(self) -> Area:
        return Area(Polygon(self.exterior, self.interiors), self.piece, OperatingPoint(self.family, self.pressure_bar))


def layout_area_of(area: Area) -> LayoutArea:
    return LayoutArea(
        exterior=_open_ring(area.outline.exterior.coords),
        interiors=tuple(_open_ring(ring.coords) for ring in area.outline.interiors),
        piece=area.piece,
        family=area.operating_point.family,
        pressure_bar=area.operating_point.pressure_bar,
    )


def _open_ring(coords: Sequence[Sequence[float]]) -> tuple[tuple[float, float], ...]:
    return tuple((round(x, _AREA_DECIMALS), round(y, _AREA_DECIMALS)) for x, y, *_ in coords[:-1])


@dataclass(frozen=True, slots=True)
class LayoutFinding:
    """A rule one head breaks: ``kind`` is a ``FindingKind`` value, or ``no_zone`` for a head in no zone.

    ``other_head_id`` names the head it stands too close to, for ``crowded``; ``blockers`` name the
    shapes its stream crosses, for ``wets_blocker``, as ``Blocker`` names in lower case.
    """

    head_id: str
    kind: str
    other_head_id: str | None = None
    blockers: tuple[str, ...] = ()


NO_ZONE = "no_zone"

OVER_FLOW = "over_flow"
MIXED_RATES = "mixed_rates"
MIXED_OPERATING_POINTS = "mixed_operating_points"
UNJOINED_AREAS = "unjoined_areas"


@dataclass(frozen=True, slots=True)
class LayoutZoneFinding:
    """A rule one zone breaks, never blocking: ``kind`` is ``over_flow`` (it draws more than a zone may),
    ``mixed_rates`` (its heads apply rates further apart than a zone allows, as rotators and sprays do),
    ``mixed_operating_points`` (its heads come from more than one operating point) or ``unjoined_areas`` (its
    heads stand on parts of the lawn not joined one to the next by seams)."""

    zone_number: int
    kind: str


@dataclass(frozen=True, slots=True)
class Layout:
    """Heads placed on a garden, with their hardware cost and the lawn they leave dry.

    ``dry_cells`` are the centres of the lawn cells no head waters, ``once_cells`` those watered by
    one stream only, each ``cell_size_m`` square. ``zones`` cut the heads onto valves, none when
    the layout was made before zoning, and ``zone_flow_limit_lpm`` is the most a zone was allowed to
    draw. ``areas`` are those placement planned on, none for a layout made without them.
    ``findings`` are the rules the heads break, none of which blocks anything.
    """

    heads: tuple[Head, ...]
    cost_pln: float
    dry_area_m2: float
    dry_cells: tuple[tuple[float, float], ...]
    cell_size_m: float
    zones: tuple[LayoutZone, ...] = ()
    zone_flow_limit_lpm: float | None = None
    once_area_m2: float = 0.0
    once_cells: tuple[tuple[float, float], ...] = ()
    areas: tuple[LayoutArea, ...] = ()
    findings: tuple[LayoutFinding, ...] = ()


def head_of(head_id: str, placement: Placement) -> Head:
    """Return the head a placement makes, in the plane the garden is in."""
    sprinkler = placement.configuration.sprinkler_type
    return Head(
        id=head_id,
        x=round(placement.point.x, _HEAD_DECIMALS),
        y=round(placement.point.y, _HEAD_DECIMALS),
        nozzle_id=sprinkler.sku or placement.configuration.type_id,
        orientation_deg=round(math.degrees(placement.orientation_rad) % 360, 1),
        arc_deg=round(math.degrees(placement.arc_rad), 1),
        throw_m=placement.throw_m,
        family=sprinkler.family,
        pressure_bar=sprinkler.pressure_bar,
    )


def _unzoned(
    head_ids: Sequence[str], zones: Sequence[LayoutZone], zone_flow_limit_lpm: float | None
) -> list[LayoutFinding]:
    """Heads in no zone are a finding of their own, unless the layout was made before zoning, which has
    neither zones nor the limit a zone was cut to. An owner who deleted every zone leaves every head in none."""
    if not zones and zone_flow_limit_lpm is None:
        return []
    zoned = {head_id for zone in zones for head_id in zone.head_ids}
    return [LayoutFinding(head_id, NO_ZONE) for head_id in head_ids if head_id not in zoned]


def with_zones(layout: Layout, zones: Sequence[LayoutZone]) -> Layout:
    """Return the layout with these zones instead, and the heads in none found again. What was judged
    of the heads themselves is kept."""
    judged = [finding for finding in layout.findings if finding.kind != NO_ZONE]
    unzoned = _unzoned([head.id for head in layout.heads], zones, layout.zone_flow_limit_lpm)
    return replace(layout, zones=tuple(zones), findings=(*judged, *unzoned))


def zone_of(number: int, head_ids: Sequence[str], types: Mapping[str, SprinklerType]) -> LayoutZone:
    """Return the zone these heads make as the owner gathered them, of whatever kinds. ``types`` gives
    the sprinkler type of each head by id. A zone of heads from several operating points takes the one
    most of them come from, the first of them on a tie; an empty zone has none."""
    sprinklers = [types[head_id] for head_id in head_ids]
    points = Counter((sprinkler.family, sprinkler.pressure_bar) for sprinkler in sprinklers)
    family, pressure_bar = points.most_common(1)[0][0] if points else ("", None)
    rates = [sprinkler.precip_square_mmh for sprinkler in sprinklers if sprinkler.precip_square_mmh is not None]
    return LayoutZone(
        number=number,
        head_ids=tuple(head_ids),
        family=family,
        pressure_bar=pressure_bar,
        flow_lpm=round(sum(sprinkler.flow_lpm or 0.0 for sprinkler in sprinklers), _FLOW_DECIMALS),
        precip_square_min_mmh=min(rates, default=None),
        precip_square_max_mmh=max(rates, default=None),
    )


def zone_findings(layout: Layout) -> tuple[LayoutZoneFinding, ...]:
    """Return what is wrong with the zones of a layout: those over the flow a zone may draw, those whose
    heads apply rates further apart than ``MATCHED_RATE_RATIO``, and those whose heads come
    from more than one operating point, so the zone's pressure reducer and flow are only an estimate, and
    those whose heads stand on areas not joined by seams, so the zone's pipe has to cross ground that is not lawn
    (a layout without areas is not judged by that last rule).

    The rules judge the whole layout, not the zones alone, since some read the heads of a zone."""
    points = {head.id: OperatingPoint(head.family, head.pressure_bar) for head in layout.heads}
    positions = {head.id: Point(head.x, head.y) for head in layout.heads}
    areas = [area.to_area() for area in layout.areas]
    flow_limit_lpm = layout.zone_flow_limit_lpm
    findings = []
    for zone in layout.zones:
        if flow_limit_lpm is not None and zone.flow_lpm > flow_limit_lpm + _TOLERANCE:
            findings.append(LayoutZoneFinding(zone.number, OVER_FLOW))
        low, high = zone.precip_square_min_mmh, zone.precip_square_max_mmh
        if low is not None and high is not None and high > low * MATCHED_RATE_RATIO + _TOLERANCE:
            findings.append(LayoutZoneFinding(zone.number, MIXED_RATES))
        if len({points[head_id] for head_id in zone.head_ids if head_id in points}) > 1:
            findings.append(LayoutZoneFinding(zone.number, MIXED_OPERATING_POINTS))
        heads = [(positions[head_id], points[head_id]) for head_id in zone.head_ids if head_id in points]
        if not heads_joined_by_seams(heads, areas):
            findings.append(LayoutZoneFinding(zone.number, UNJOINED_AREAS))
    return tuple(findings)


def zones_of(zones: Sequence[Zone], head_ids: Sequence[str]) -> tuple[LayoutZone, ...]:
    """Return the zones zoning cut, naming their heads by ``head_ids``, in the order of the heads zoned."""
    return tuple(
        LayoutZone(
            number=zone.number,
            head_ids=tuple(head_ids[index] for index in zone.head_indices),
            family=zone.operating_point.family,
            pressure_bar=zone.operating_point.pressure_bar,
            flow_lpm=round(zone.flow_lpm, _FLOW_DECIMALS),
            precip_square_min_mmh=zone.precip_square_min_mmh,
            precip_square_max_mmh=zone.precip_square_max_mmh,
        )
        for zone in zones
    )


def layout_with(
    heads: Sequence[Head],
    evaluation: Evaluation,
    zones: Sequence[LayoutZone] = (),
    zone_flow_limit_lpm: float | None = None,
    areas: Sequence[LayoutArea] = (),
) -> Layout:
    """Return the layout of these heads, judged by ``evaluation``, which counted the same heads in the same order.

    Heads in no zone are a finding of their own, unless there are no zones at all, as in a layout
    made before zoning.
    """
    ids = [head.id for head in heads]
    findings = [
        LayoutFinding(
            ids[finding.head],
            finding.kind.value,
            other_head_id=None if finding.other is None else ids[finding.other],
            blockers=tuple(blocker.name.lower() for blocker in finding.blockers),
        )
        for finding in evaluation.findings
    ]
    findings.extend(_unzoned(ids, zones, zone_flow_limit_lpm))
    return Layout(
        heads=tuple(heads),
        cost_pln=evaluation.cost / 100,
        dry_area_m2=evaluation.dry_area_m2,
        dry_cells=_centres(evaluation.dry_cells),
        cell_size_m=evaluation.cell_size_m,
        zones=tuple(zones),
        zone_flow_limit_lpm=zone_flow_limit_lpm,
        once_area_m2=evaluation.once_area_m2,
        once_cells=_centres(evaluation.once_cells),
        areas=tuple(areas),
        findings=tuple(findings),
    )


def layout_of(
    solution: Solution,
    evaluation: Evaluation,
    zones: Sequence[Zone] = (),
    zone_flow_limit_lpm: float | None = None,
) -> Layout:
    """Return the layout a solution places, judged by ``evaluation`` of its heads, with the zones they
    were cut into, in the plane the garden is in."""
    ids = [f"h{number}" for number in range(1, len(solution.placements) + 1)]
    return layout_with(
        [head_of(head_id, placement) for head_id, placement in zip(ids, solution.placements, strict=True)],
        evaluation,
        zones_of(zones, ids),
        zone_flow_limit_lpm,
        [layout_area_of(area) for area in solution.areas],
    )


def _centres(cells: Sequence[WateredCell]) -> tuple[tuple[float, float], ...]:
    return tuple((round(cell.centre.x, _CELL_DECIMALS), round(cell.centre.y, _CELL_DECIMALS)) for cell in cells)
