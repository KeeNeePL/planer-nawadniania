"""What the API sends and accepts, mirroring the frontend's types.

Geometry travels in EPSG:2180, the garden's own plane, as open rings: the
first point is not repeated. Field names are camelCase on the wire. The
parcel id and lookup id stay on the server.
"""

from __future__ import annotations

import math
from collections.abc import Sequence
from datetime import date, datetime
from typing import Annotated, Literal, cast

from pydantic import BaseModel, ConfigDict, Field, StringConstraints
from pydantic.alias_generators import to_camel
from shapely.geometry import Polygon

from cadastral_lookup.models import AerialPhoto, UtilityMap
from planner_api.garden_edit import GardenFindings, UiShape, check_garden, shape_views
from planner_api.jobs import JobSnapshot, JobState
from planner_api.layout import MIXED_OPERATING_POINTS, MIXED_RATES, NO_ZONE, OVER_FLOW, UNJOINED_AREAS, LayoutFinding, LayoutZone, LayoutZoneFinding, zone_findings
from planner_api.layout import Layout as StoredLayout
from planner_api.pipes import HEAD_UNCONNECTED, OUTSIDE_GARDEN, OUTSIDE_PARCEL, UNDER_BUILDING, judge
from planner_api.pipes import PipeFinding as StoredPipeFinding
from planner_api.shopping import ShoppingList as StoredShoppingList
from planner_api.store import DamagedPlan, LayerState, StageState, Step, StoredLayers, StoredPlan, plan_fingerprint
from planner_api.supply import PumpPreset, Supply
from sprinkler_placement.domain import SprinklerType
from sprinkler_placement.garden import Garden as StoredGarden
from sprinkler_placement.nozzle import Nozzle as CatalogNozzle
from sprinkler_placement.supply import SupplyShortfall

type Coordinate = tuple[float, float]
type Ring = list[Coordinate]
type Category = Literal["bed", "hardscape", "building", "outside"]


class _ApiModel(BaseModel):
    model_config = ConfigDict(alias_generator=to_camel, populate_by_name=True)


class Shape(_ApiModel):
    id: str
    ring: Ring
    category: Category
    source_id: str | None


class Garden(_ApiModel):
    parcel: Ring
    shapes: list[Shape]
    source: Coordinate | None


class GardenIssue(_ApiModel):
    """A problem with the garden; ``blocking`` ones stop it from being planned."""

    kind: str
    shape_id: str | None
    blocking: bool
    text: str


class GardenChecked(_ApiModel):
    """What the server found after a change to the garden."""

    issues: list[GardenIssue]
    lawn_area_m2: float


class SavedShape(_ApiModel):
    """A shape as the UI sends it; a ring needs at least three corners."""

    id: str
    ring: Annotated[Ring, Field(min_length=3)]
    category: Category
    source_id: str | None


class GardenRequest(_ApiModel):
    """The whole garden to keep: its shapes and its source. The parcel stays as it is."""

    shapes: list[SavedShape]
    source: Coordinate | None


class StepRequest(_ApiModel):
    step: Step


# What a supply entry may be. The ranges keep a typo from becoming a flow of infinity and are
# repeated in the frontend (plan/supplyForm.ts) so that it can name them next to the field.
type BucketSeconds = Annotated[float, Field(ge=1, le=3600, allow_inf_nan=False)]
type FlowLpm = Annotated[float, Field(ge=0.1, le=1000, allow_inf_nan=False)]
type PressureBar = Annotated[float, Field(ge=0.1, le=25, allow_inf_nan=False)]


class MainsRequest(_ApiModel):
    """A bucket test: seconds to fill a 10 l bucket, at the mains pressure assumed."""

    mode: Literal["mains"]
    bucket_seconds: BucketSeconds
    pressure_bar: PressureBar


class PumpRequest(_ApiModel):
    mode: Literal["pump"]
    preset_id: str


class KnownRequest(_ApiModel):
    mode: Literal["known"]
    flow_lpm: FlowLpm
    pressure_bar: PressureBar


# One of the three ways to describe a supply.
type SupplyRequest = Annotated[MainsRequest | PumpRequest | KnownRequest, Field(discriminator="mode")]


class SupplyShortfallView(_ApiModel):
    """Why no sprinkler type of the catalog runs on the supply, so that planning is refused.

    ``needed`` is the lowest pressure in bar a type runs at, for ``pressure_too_low``, and the
    smallest flow in l/min a type could run on, for ``flow_too_low``.
    """

    kind: Literal["pressure_too_low", "flow_too_low"]
    needed: float


class _SupplyBase(_ApiModel):
    flow_lpm: float
    pressure_bar: float
    shortfall: SupplyShortfallView | None


class MainsSupply(_SupplyBase):
    mode: Literal["mains"]
    bucket_seconds: float


class PumpSupply(_SupplyBase):
    mode: Literal["pump"]
    preset_id: str


class KnownSupply(_SupplyBase):
    mode: Literal["known"]


type SupplyView = Annotated[MainsSupply | PumpSupply | KnownSupply, Field(discriminator="mode")]


class PumpPresetView(_ApiModel):
    id: str
    name: str
    flow_lpm: float
    pressure_bar: float


class Address(_ApiModel):
    typed: str
    matched: str


class Stages(_ApiModel):
    """The lookup stages that run after the parcel is found."""

    buildings: StageState
    utility: StageState
    aerial: StageState


class Head(_ApiModel):
    """One head. ``orientation_deg`` is where the middle of its arc points, counter-clockwise from x."""

    id: str
    x: float
    y: float
    nozzle_id: str
    orientation_deg: float
    arc_deg: float
    throw_m: float
    family: str
    pressure_bar: float | None


class Zone(_ApiModel):
    """The heads on one valve, all of one operating point: ``family`` at ``pressure_bar``.

    ``number`` counts the zones from the source outward. ``flow_lpm`` is what the heads draw
    together, and the precipitation rates (mm/h, square spacing) the lowest and highest among them.
    """

    number: int
    head_ids: list[str]
    family: str
    pressure_bar: float | None
    flow_lpm: float
    precip_square_min_mmh: float | None
    precip_square_max_mmh: float | None


class Finding(_ApiModel):
    """A rule one head breaks, worded for the owner. Nothing it names blocks anything.

    ``kind`` is ``no_partner`` (no head within reach to top it up), ``crowded`` (too close to
    ``other_head_id``), ``wets_blocker`` (its stream crosses a shape the ``text`` names) or ``no_zone``.
    """

    head_id: str
    kind: str
    text: str
    other_head_id: str | None


class ZoneFinding(_ApiModel):
    """A rule one zone breaks, worded for the owner; nothing it names blocks anything.

    ``kind`` is ``over_flow`` (it draws more than a zone may), ``mixed_rates`` (its heads apply rates
    further apart than a zone allows, as rotators and sprays do), ``mixed_operating_points`` (its heads
    come from more than one operating point) or ``unjoined_areas`` (its heads stand on separate parts of the lawn).
    """

    zone_number: int
    kind: str
    text: str


class Layout(_ApiModel):
    """Heads placed on the garden and cut into zones. ``dry_cells`` are the centres of lawn cells no
    head waters and ``once_cells`` of those watered by one stream only, with their areas.
    ``zone_flow_limit_lpm`` is the most a zone was allowed to draw; both it and the zones
    are empty for a layout made before zoning."""

    heads: list[Head]
    zones: list[Zone]
    zone_flow_limit_lpm: float | None
    cost_pln: float
    dry_area_m2: float
    dry_cells: list[Coordinate]
    once_area_m2: float
    once_cells: list[Coordinate]
    cell_size_m: float
    findings: list[Finding]
    zone_findings: list[ZoneFinding]


class LayerStates(_ApiModel):
    """Whether each layer is still derived automatically or was edited by hand."""

    heads: LayerState
    zones: LayerState
    pipes: LayerState


class PipeNetwork(_ApiModel):
    """One zone's pipe: its nodes in the garden's plane, and its segments, each the indices of two nodes."""

    zone_number: int
    nodes: list[Coordinate]
    segments: list[tuple[int, int]]


class PipeFinding(_ApiModel):
    """A rule one zone's pipe breaks, worded for the owner; nothing it names blocks anything.

    ``kind`` is ``head_unconnected`` (``head_id`` is not on the pipe), ``under_building``, ``outside_parcel``
    or ``outside_garden``.
    """

    zone_number: int
    kind: str
    head_id: str | None
    text: str


class PlanLayers(Layout):
    """The layout a plan was solved to, and edited to since; ``stale`` once the garden or supply
    changed after the solve.

    ``pipes`` hold a network to a zone, none until the owner asks for pipes; ``pipes_outdated`` says automatic
    pipes were laid for heads or zones that have changed since. ``pipe_findings`` are derived on every read.
    """

    stale: bool
    states: LayerStates
    pipes: list[PipeNetwork] | None
    pipes_outdated: bool
    pipe_findings: list[PipeFinding]


class HeadRequest(_ApiModel):
    """A head as the owner leaves it. The server finds what its nozzle throws and draws at the arc.

    ``throw_m`` is the throw the head is set to, from its catalog throw down by the nozzle's radius reduction;
    left out, the head is set to the catalog throw. A throw outside that range is refused.
    """

    id: Annotated[str, StringConstraints(min_length=1, max_length=40)]
    x: Annotated[float, Field(allow_inf_nan=False)]
    y: Annotated[float, Field(allow_inf_nan=False)]
    nozzle_id: str
    pressure_bar: Annotated[float, Field(allow_inf_nan=False)] | None
    orientation_deg: Annotated[float, Field(allow_inf_nan=False)]
    arc_deg: Annotated[float, Field(allow_inf_nan=False)]
    throw_m: Annotated[float, Field(allow_inf_nan=False)] | None = None


class LayersRequest(_ApiModel):
    """The heads to keep, all of them."""

    heads: Annotated[list[HeadRequest], Field(max_length=5000)]


class ZoneRequest(_ApiModel):
    """One zone the owner has gathered: the ids of its heads. It may have none."""

    head_ids: Annotated[list[Annotated[str, StringConstraints(min_length=1, max_length=40)]], Field(max_length=5000)]


class ZonesRequest(_ApiModel):
    """The zones to keep, all of them, in the order they are numbered from 1."""

    zones: Annotated[list[ZoneRequest], Field(max_length=500)]


class PipeNetworkRequest(_ApiModel):
    """One zone's pipe as the owner leaves it."""

    zone_number: int
    nodes: Annotated[list[tuple[Annotated[float, Field(allow_inf_nan=False)], Annotated[float, Field(allow_inf_nan=False)]]], Field(max_length=5000)]
    segments: Annotated[list[tuple[int, int]], Field(max_length=10000)]


class PipesRequest(_ApiModel):
    """The pipes to keep, all of them."""

    networks: Annotated[list[PipeNetworkRequest], Field(max_length=500)]


class PointRequest(_ApiModel):
    x: Annotated[float, Field(allow_inf_nan=False)]
    y: Annotated[float, Field(allow_inf_nan=False)]


class NewHead(_ApiModel):
    """The head a click adds: its nozzle at the widest arc that is legal there. The UI gives it an id."""

    x: float
    y: float
    nozzle_id: str
    pressure_bar: float | None
    orientation_deg: float
    arc_deg: float
    throw_m: float
    family: str


class NozzleRow(_ApiModel):
    """What a nozzle throws and draws set to a published arc."""

    arc_deg: float
    throw_m: float
    flow_lpm: float | None


class Nozzle(_ApiModel):
    """A nozzle a head may carry, at one pressure. Set to an arc between two rows it throws the
    shorter of their throws; it is never set outside the span of its rows."""

    id: str
    family: str
    pressure_bar: float | None
    rows: list[NozzleRow]


class SolveJob(_ApiModel):
    """A solve in progress or ended.

    ``best`` is the solve's layout, null until the job finished.
    ``error`` says why a failed job failed.
    """

    id: str
    plan_id: str
    state: JobState
    best: Layout | None
    error: str | None


class ShoppingItem(_ApiModel):
    """One line of the shopping list. A part with no price has no unit price, shop, date or link."""

    name: str
    quantity: int
    unit: Literal["szt.", "m"]
    unit_price_pln: float | None
    shop: str | None
    checked_on: date | None
    url: str | None


class ShoppingGroup(_ApiModel):
    name: str
    items: list[ShoppingItem]


class ShoppingList(_ApiModel):
    """What the plan comes to: ``total_pln`` leaves out the ``unpriced_count`` lines that have no price."""

    groups: list[ShoppingGroup]
    total_pln: float
    unpriced_count: int


class Acceptance(_ApiModel):
    """The owner's acceptance of the plan, with the shopping list priced as it was then. ``stale`` once
    the plan has changed since."""

    accepted_at: datetime
    stale: bool
    list: ShoppingList


class PlanWarning(_ApiModel):
    """One thing worth checking before the plan is accepted, worded for the owner."""

    kind: str
    text: str


class PlanWarnings(_ApiModel):
    warnings: list[PlanWarning]


class Plan(_ApiModel):
    """A plan as the UI shows it."""

    id: str
    name: str
    address: Address
    garden: Garden
    parcel_area_m2: float
    lawn_area_m2: float
    issues: list[GardenIssue]
    import_notice: str | None
    supply: SupplyView | None
    layers: PlanLayers | None
    acceptance: Acceptance | None
    step: Step
    stages: Stages


type PlanStatus = Literal["describing", "planned", "accepted", "list_stale", "damaged"]


class PlanSummary(_ApiModel):
    """One row of the start screen. A damaged plan file has no name or address."""

    id: str
    name: str | None
    address: str | None
    status: PlanStatus
    updated_at: datetime


class UtilitySnapshot(_ApiModel):
    """The utility-map snapshot stored with a plan's lookup.

    ``layers`` names the network types drawn; each is a PNG spanning ``bounds``
    (south, west, north, east in WGS 84), served at ``utility-map/<type>.png``.
    """

    outcome: Literal["found", "none_mapped", "not_covered", "unavailable"]
    retrieved_at: datetime
    bounds: tuple[float, float, float, float] | None
    layers: list[str]


class AerialSnapshot(_ApiModel):
    """The aerial-photo snapshot stored with a plan's lookup.

    ``bounds`` (south, west, north, east in WGS 84) is set when there is an image,
    served at ``aerial-photo.jpg``.
    """

    outcome: Literal["found", "unavailable"]
    retrieved_at: datetime
    bounds: tuple[float, float, float, float] | None


class RenameRequest(_ApiModel):
    name: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=100)]


class AddressRequest(_ApiModel):
    address: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1)]


def plan_view(plan: StoredPlan, sprinkler_types: Sequence[SprinklerType]) -> Plan:
    """Return a stored plan as the UI receives it; its supply is judged against ``sprinkler_types``."""
    garden = plan.garden
    shapes = shape_views(garden)
    checked = check_garden(garden, shapes)
    return Plan(
        id=plan.id,
        name=plan.name,
        address=Address(typed=plan.address.typed, matched=plan.address.matched),
        garden=Garden(
            parcel=_ring(garden.parcel),
            shapes=[
                Shape(id=shape.id, ring=shape.ring, category=cast(Category, shape.category), source_id=shape.source_id)
                for shape in shapes
            ],
            source=None if garden.source is None else (garden.source.x, garden.source.y),
        ),
        parcel_area_m2=float(garden.parcel.area),
        lawn_area_m2=checked.lawn_area_m2,
        issues=issues_view(checked),
        import_notice=plan.import_notice,
        supply=None if plan.supply is None else supply_view(plan.supply, sprinkler_types),
        layers=None if plan.layers is None else layers_view(plan.layers, garden),
        acceptance=acceptance_view(plan),
        step=plan.step,
        stages=Stages(
            buildings=plan.stages.buildings,
            utility=plan.stages.utility,
            aerial=plan.stages.aerial,
        ),
    )


def acceptance_view(plan: StoredPlan) -> Acceptance | None:
    """Return the plan's acceptance, stale once anything about the plan differs from what was accepted."""
    acceptance = plan.acceptance
    if acceptance is None:
        return None
    return Acceptance(
        accepted_at=acceptance.accepted_at,
        stale=acceptance.fingerprint != plan_fingerprint(plan),
        list=shopping_list_view(acceptance.shopping),
    )


def shopping_list_view(shopping: StoredShoppingList) -> ShoppingList:
    return ShoppingList(
        groups=[
            ShoppingGroup(
                name=group.name,
                items=[
                    ShoppingItem(
                        name=item.name,
                        quantity=item.quantity,
                        unit=item.unit,
                        unit_price_pln=None if item.unit_price_grosze is None else item.unit_price_grosze / 100,
                        shop=item.shop,
                        checked_on=item.checked_on,
                        url=item.url,
                    )
                    for item in group.items
                ],
            )
            for group in shopping.groups
        ],
        total_pln=shopping.total_grosze / 100,
        unpriced_count=shopping.unpriced_count,
    )


def layout_view(layout: StoredLayout) -> Layout:
    return Layout(
        heads=[
            Head(
                id=head.id,
                x=head.x,
                y=head.y,
                nozzle_id=head.nozzle_id,
                orientation_deg=head.orientation_deg,
                arc_deg=head.arc_deg,
                throw_m=head.throw_m,
                family=head.family,
                pressure_bar=head.pressure_bar,
            )
            for head in layout.heads
        ],
        zones=[
            Zone(
                number=zone.number,
                head_ids=list(zone.head_ids),
                family=zone.family,
                pressure_bar=zone.pressure_bar,
                flow_lpm=zone.flow_lpm,
                precip_square_min_mmh=zone.precip_square_min_mmh,
                precip_square_max_mmh=zone.precip_square_max_mmh,
            )
            for zone in layout.zones
        ],
        zone_flow_limit_lpm=layout.zone_flow_limit_lpm,
        cost_pln=layout.cost_pln,
        dry_area_m2=layout.dry_area_m2,
        dry_cells=list(layout.dry_cells),
        once_area_m2=layout.once_area_m2,
        once_cells=list(layout.once_cells),
        cell_size_m=layout.cell_size_m,
        findings=[finding_view(finding) for finding in layout.findings],
        zone_findings=[
            zone_finding_view(finding, layout.zones, layout.zone_flow_limit_lpm)
            for finding in zone_findings(layout)
        ],
    )


_BLOCKER_NAMES = {
    "parcel_edge": "granicę działki",
    "cut_away_ground": "grunt poza ogrodem",
    "bed": "rabatę",
    "hardscape": "nawierzchnię",
    "building": "budynek",
}


def finding_view(finding: LayoutFinding) -> Finding:
    """Return a finding with the words the owner reads."""
    match finding.kind:
        case "no_partner":
            text = "Żaden zraszacz nie stoi w zasięgu jego rzutu: brzeg strumienia nie dostanie wody z drugiej strony."
        case "crowded":
            text = "Stoi za blisko innego zraszacza (mniej niż pół rzutu)."
        case "wets_blocker":
            names = ", ".join(_BLOCKER_NAMES.get(name, name) for name in finding.blockers)
            text = f"Strumień wychodzi poza trawnik i przecina: {names}."
        case _ if finding.kind == NO_ZONE:
            text = "Nie należy do żadnej sekcji."
        case _:
            text = finding.kind
    return Finding(
        head_id=finding.head_id,
        kind=finding.kind,
        text=text,
        other_head_id=finding.other_head_id,
    )


def zone_finding_view(
    finding: LayoutZoneFinding, zones: Sequence[LayoutZone], flow_limit_lpm: float | None
) -> ZoneFinding:
    """Return a zone finding with the words the owner reads."""
    zone = next(zone for zone in zones if zone.number == finding.zone_number)
    match finding.kind:
        case _ if finding.kind == OVER_FLOW:
            text = f"Pobiera {pl_number(zone.flow_lpm)} l/min, a sekcja może najwyżej {pl_number(flow_limit_lpm or 0.0)} l/min."
        case _ if finding.kind == MIXED_RATES:
            text = (
                f"Zraszacze o bardzo różnym opadzie ({pl_number(zone.precip_square_min_mmh or 0.0)}–"
                f"{pl_number(zone.precip_square_max_mmh or 0.0)} mm/h) w jednej sekcji, jak rotacyjne z natryskowymi: trawnik zostanie podlany nierówno."
            )
        case _ if finding.kind == MIXED_OPERATING_POINTS:
            text = (
                "Zraszacze różnych rodzin lub o różnym ciśnieniu w jednej sekcji: regulator ciśnienia jest ustawiony "
                "na ciśnienie, którego używa większość z nich, więc pokazany pobór wody jest tylko szacunkiem."
            )
        case _ if finding.kind == UNJOINED_AREAS:
            text = (
                "Zraszacze sekcji stoją na oddzielnych częściach trawnika, więc jej rura musi przejść "
                "przez teren, który nie jest trawnikiem."
            )
        case _:
            text = finding.kind
    return ZoneFinding(zone_number=finding.zone_number, kind=finding.kind, text=text)


def pl_number(number: float) -> str:
    """A number as the owner reads it: one decimal at most, with a comma."""
    return f"{number:.1f}".rstrip("0").rstrip(".").replace(".", ",") if number % 1 else f"{number:.0f}"


def pipe_finding_view(finding: StoredPipeFinding) -> PipeFinding:
    """Return a pipe finding with the words the owner reads."""
    match finding.kind:
        case _ if finding.kind == HEAD_UNCONNECTED:
            text = f"Zraszacz nie jest podłączony do rury sekcji {finding.zone_number}."
        case _ if finding.kind == UNDER_BUILDING:
            text = f"Rura sekcji {finding.zone_number} biegnie pod budynkiem."
        case _ if finding.kind == OUTSIDE_PARCEL:
            text = f"Rura sekcji {finding.zone_number} wychodzi poza działkę."
        case _ if finding.kind == OUTSIDE_GARDEN:
            text = f"Rura sekcji {finding.zone_number} biegnie przez obszar poza ogrodem."
        case _:
            text = finding.kind
    return PipeFinding(zone_number=finding.zone_number, kind=finding.kind, head_id=finding.head_id, text=text)


def layers_view(layers: StoredLayers, garden: StoredGarden) -> PlanLayers:
    """Return the layers as the UI receives them; ``garden`` is what the pipes are judged against."""
    shown = layout_view(layers.layout)
    return PlanLayers(
        heads=shown.heads,
        zones=shown.zones,
        zone_flow_limit_lpm=shown.zone_flow_limit_lpm,
        cost_pln=shown.cost_pln,
        dry_area_m2=shown.dry_area_m2,
        dry_cells=shown.dry_cells,
        once_area_m2=shown.once_area_m2,
        once_cells=shown.once_cells,
        cell_size_m=shown.cell_size_m,
        findings=shown.findings,
        zone_findings=shown.zone_findings,
        stale=layers.stale,
        states=LayerStates(heads=layers.states.heads, zones=layers.states.zones, pipes=layers.states.pipes),
        pipes=None
        if layers.pipes is None
        else [
            PipeNetwork(
                zone_number=network.zone_number,
                nodes=list(network.nodes),
                segments=list(network.segments),
            )
            for network in layers.pipes.networks
        ],
        pipes_outdated=layers.pipes is not None and layers.pipes.outdated,
        # Outdated pipes were laid for heads and zones that have since changed: they say so, and are not judged.
        pipe_findings=[]
        if layers.pipes is None or layers.pipes.outdated
        else [pipe_finding_view(finding) for finding in judge(garden, layers.layout, layers.pipes)],
    )


def solve_job_view(job: JobSnapshot) -> SolveJob:
    return SolveJob(
        id=job.id,
        plan_id=job.plan_id,
        state=job.state,
        best=None if job.best is None else layout_view(job.best),
        error=job.error,
    )


def supply_view(supply: Supply, sprinkler_types: Sequence[SprinklerType]) -> SupplyView:
    """Return a stored supply as the UI receives it: what was entered, the flow and pressure it gives,
    and why planning on it is refused, if no type of ``sprinkler_types`` runs on it."""
    flow, pressure = supply.flow_lpm, supply.pressure_bar
    shortfall = _shortfall_view(supply.limits().shortfall(sprinkler_types))
    if supply.mode == "mains" and supply.bucket_seconds is not None:
        return MainsSupply(
            mode="mains", bucket_seconds=supply.bucket_seconds, flow_lpm=flow, pressure_bar=pressure, shortfall=shortfall
        )
    if supply.mode == "pump" and supply.preset_id is not None:
        return PumpSupply(
            mode="pump", preset_id=supply.preset_id, flow_lpm=flow, pressure_bar=pressure, shortfall=shortfall
        )
    if supply.mode == "known":
        return KnownSupply(mode="known", flow_lpm=flow, pressure_bar=pressure, shortfall=shortfall)
    raise ValueError(f"a {supply.mode} supply is missing what it was entered with")


def _shortfall_view(shortfall: SupplyShortfall | None) -> SupplyShortfallView | None:
    return None if shortfall is None else SupplyShortfallView(kind=shortfall.kind, needed=shortfall.needed)


def nozzle_view(nozzle: CatalogNozzle) -> Nozzle:
    """Return a nozzle of the catalog, one row per published arc."""
    first = nozzle.rows[0]
    return Nozzle(
        id=first.sku or first.type_id,
        family=first.family,
        pressure_bar=first.pressure_bar,
        rows=[
            NozzleRow(
                arc_deg=round(math.degrees(row.arc_rad), 1),
                throw_m=row.radius_m,
                flow_lpm=row.flow_lpm,
            )
            for row in nozzle.rows
        ],
    )


def pump_preset_view(preset: PumpPreset) -> PumpPresetView:
    return PumpPresetView(
        id=preset.id, name=preset.name, flow_lpm=preset.flow_lpm, pressure_bar=preset.pressure_bar
    )


def issues_view(checked: GardenFindings) -> list[GardenIssue]:
    return [
        GardenIssue(kind=issue.kind, shape_id=issue.shape_id, blocking=issue.blocking, text=issue.text)
        for issue in checked.issues
    ]


def garden_checked_view(checked: GardenFindings) -> GardenChecked:
    """Return what validating a garden found as the UI receives it."""
    return GardenChecked(issues=issues_view(checked), lawn_area_m2=checked.lawn_area_m2)


def drawn_shapes(request: GardenRequest) -> list[UiShape]:
    return [
        UiShape(shape.id, [(x, y) for x, y in shape.ring], shape.category, shape.source_id)
        for shape in request.shapes
    ]


def plan_summary_view(entry: StoredPlan | DamagedPlan) -> PlanSummary:
    """Return a stored plan, or a file that cannot be read, as a row of the plan list."""
    if isinstance(entry, DamagedPlan):
        return PlanSummary(id=entry.id, name=None, address=None, status="damaged", updated_at=entry.updated_at)
    return PlanSummary(
        id=entry.id,
        name=entry.name,
        address=entry.address.matched,
        status=_status(entry),
        updated_at=entry.updated_at,
    )


def _status(plan: StoredPlan) -> PlanStatus:
    if plan.acceptance is not None:
        return "accepted" if plan.acceptance.fingerprint == plan_fingerprint(plan) else "list_stale"
    return "describing" if plan.layers is None else "planned"


def utility_snapshot_view(utility_map: UtilityMap) -> UtilitySnapshot:
    """Return a utility-map snapshot as the UI receives it, without the images."""
    return UtilitySnapshot(
        outcome=utility_map.outcome.value,
        retrieved_at=utility_map.retrieved_at,
        bounds=utility_map.bounds,
        layers=sorted(utility_map.layers),
    )


def aerial_snapshot_view(photo: AerialPhoto) -> AerialSnapshot:
    """Return an aerial-photo snapshot as the UI receives it, without the image."""
    return AerialSnapshot(
        outcome=photo.outcome.value, retrieved_at=photo.retrieved_at, bounds=photo.bounds
    )


def _ring(polygon: Polygon) -> Ring:
    """Return a polygon's outer ring, open. Holes are not drawn yet."""
    return [(float(x), float(y)) for x, y in polygon.exterior.coords[:-1]]
