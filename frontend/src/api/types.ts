// What the planner API sends, mirroring src/planner_api/schemas.py.
// Coordinates are [x, y] in EPSG:2180; rings are open (the first point is not repeated).

export type Coordinate = [number, number];
export type Ring = Coordinate[];
export type Category = "bed" | "hardscape" | "building" | "outside";

export interface Shape {
  id: string;
  ring: Ring;
  category: Category;
  sourceId: string | null; // set on an imported shape
}

export interface Garden {
  parcel: Ring;
  shapes: Shape[];
  source: Coordinate | null;
}

// A problem the server found with the garden. A blocking one stops the plan from being made.
export interface GardenIssue {
  kind: string;
  shapeId: string | null;
  blocking: boolean;
  text: string;
}

// What the server answers after a change to the garden.
export interface GardenChecked {
  issues: GardenIssue[];
  lawnAreaM2: number;
}

export type Step = "adres" | "ogrod" | "zasilanie" | "plan" | "rury" | "zakupy";

// Where a lookup stage that follows the parcel stands: "pending" until it ends,
// whether it found something, nothing, ran out of time or failed.
export type StageState = "pending" | "done";

// How far a saved plan got. "list_stale" is an accepted plan that has changed since, so its shopping list is out
// of date. "damaged" is a plan file that cannot be read: no name, no address.
export type PlanStatus = "describing" | "planned" | "accepted" | "list_stale" | "damaged";

// One row of "Moje ogrody".
export interface PlanSummary {
  id: string;
  name: string | null;
  address: string | null;
  status: PlanStatus;
  updatedAt: string;
}

// How the owner describes the supply. A bucket test: seconds to fill a 10 l bucket, at the mains
// pressure assumed; a pump preset; or flow and pressure known already.
export type SupplyRequest =
  | { mode: "mains"; bucketSeconds: number; pressureBar: number }
  | { mode: "pump"; presetId: string }
  | { mode: "known"; flowLpm: number; pressureBar: number };

// Why no sprinkler type of the catalog runs on a supply, so that planning is refused: `needed` is the lowest
// pressure (bar) a sprinkler type runs at, or the smallest flow (l/min) a sprinkler type could run on.
export interface SupplyShortfall {
  kind: "pressure_too_low" | "flow_too_low";
  needed: number;
}

// A saved supply: what was entered, the flow and pressure it gives (l/min, bar), and its shortfall, if any.
export type Supply =
  | { mode: "mains"; bucketSeconds: number; pressureBar: number; flowLpm: number; shortfall: SupplyShortfall | null }
  | { mode: "pump"; presetId: string; flowLpm: number; pressureBar: number; shortfall: SupplyShortfall | null }
  | { mode: "known"; flowLpm: number; pressureBar: number; shortfall: SupplyShortfall | null };

export interface PumpPreset {
  id: string;
  name: string;
  flowLpm: number;
  pressureBar: number;
}

// One head. `orientationDeg` is where the middle of its arc points, counter-clockwise from
// the plane's x axis; `arcDeg` is how wide the arc is and `throwM` how far it reaches.
export interface Head {
  id: string;
  x: number;
  y: number;
  nozzleId: string;
  orientationDeg: number;
  arcDeg: number;
  throwM: number;
  // The operating point the head comes from: its nozzle family and the pressure it runs at. The
  // zone a head is in shares both. Empty and null in a plan made before zoning.
  family: string;
  pressureBar: number | null;
}

// The heads on one valve, all of one operating point. `number` counts the zones from 1, from the
// source outward. `flowLpm` is what they draw together; the rates (mm/h, square spacing) are the
// lowest and highest among them, null when the catalog states none.
export interface Zone {
  number: number;
  headIds: string[];
  family: string;
  pressureBar: number | null;
  flowLpm: number;
  precipSquareMinMmh: number | null;
  precipSquareMaxMmh: number | null;
}

// A rule one head breaks, worded by the server. Nothing it names blocks anything.
// `no_partner`: no head within reach to top it up. `crowded`: too close to `otherHeadId`.
// `wets_blocker`: its stream crosses a shape the `text` names. `no_zone`: the head is in no zone.
export interface Finding {
  headId: string;
  kind: "no_partner" | "crowded" | "wets_blocker" | "no_zone";
  text: string;
  otherHeadId: string | null;
}

// A rule one zone breaks, worded by the server. Nothing it names blocks anything.
// `over_flow`: it draws more than a zone may. `mixed_rates`: its heads apply rates further apart than a zone
// allows, as rotators and sprays do. `mixed_operating_points`: its heads come from more than one operating
// point, so its pressure reducer and flow are an estimate. `unjoined_areas`: its heads stand on separate parts of
// the lawn, areas not joined one to the next by seams, so its pipe crosses ground that is not lawn.
interface ZoneFinding {
  zoneNumber: number;
  kind: "over_flow" | "mixed_rates" | "mixed_operating_points" | "unjoined_areas";
  text: string;
}

// Heads placed on the garden and cut into zones, what the hardware costs and the lawn they leave dry
// or watered by one stream only. `dryCells` and `onceCells` are the centres of those lawn cells, each
// `cellSizeM` square. `zoneFlowLimitLpm` is the most a zone was allowed to draw; zones and limit are
// empty in a plan made before zoning.
export interface Layout {
  heads: Head[];
  zones: Zone[];
  zoneFlowLimitLpm: number | null;
  costPln: number;
  dryAreaM2: number;
  dryCells: Coordinate[];
  onceAreaM2: number;
  onceCells: Coordinate[];
  cellSizeM: number;
  findings: Finding[];
  zoneFindings: ZoneFinding[];
}

// Whether a layer is still derived automatically or was edited by hand, after which it is never
// derived again unless the owner asks.
export type LayerState = "auto" | "edited";
export type LayerId = "heads" | "zones" | "pipes";
export type LayerStates = Record<LayerId, LayerState>;

// One zone's pipe: nodes in the garden's plane, and segments, each the indices of two nodes. Zones that share a route
// have networks on the same line; nothing joins them.
export interface PipeNetwork {
  zoneNumber: number;
  nodes: Coordinate[];
  segments: [number, number][];
}

// A rule one zone's pipe breaks, worded by the server; nothing it names blocks anything. `kind` is
// "head_unconnected" (`headId` is not on the pipe), "under_building", "outside_parcel" or "outside_garden".
interface PipeFinding {
  zoneNumber: number;
  kind: string;
  headId: string | null;
  text: string;
}

// The layout a plan was solved to, and edited to since. `stale` once the garden or the supply changed
// after it was solved; it is then drawn grey and cannot be edited until the plan is made again.
// `pipes` hold a network to a zone, none until the owner asks for them; `pipesOutdated` says automatic pipes were laid for
// heads or zones that have changed since. `pipeFindings` are none while the pipes are outdated.
export interface PlanLayers extends Layout {
  stale: boolean;
  states: LayerStates;
  pipes: PipeNetwork[] | null;
  pipesOutdated: boolean;
  pipeFindings: PipeFinding[];
}

// A head as the owner leaves it: the server finds what its nozzle draws at the arc. `throwM` is the throw the
// head is set to, from the nozzle's throw at the arc down by its radius reduction; a head turned down by
// placement keeps it, and the server refuses one outside that range.
export interface HeadDraft {
  id: string;
  x: number;
  y: number;
  nozzleId: string;
  pressureBar: number | null;
  orientationDeg: number;
  arcDeg: number;
  throwM: number;
}

// A nozzle a head may carry, at one pressure, with a row per published arc. Set to an arc between two
// rows it throws the shorter of their throws; it is never set outside the span of its rows.
interface NozzleRow {
  arcDeg: number;
  throwM: number;
  flowLpm: number | null;
}

export interface Nozzle {
  id: string;
  family: string;
  pressureBar: number | null;
  rows: NozzleRow[];
}

// What a click adds: the nozzle of the operating point of the area it lands on, at the widest arc that is legal there.
export interface NewHead {
  x: number;
  y: number;
  nozzleId: string;
  pressureBar: number | null;
  orientationDeg: number;
  arcDeg: number;
  throwM: number;
  family: string;
}

// A solve: "running" while it plans, "finished" once its layout is kept in the plan,
// "cancelled" when abandoned, "failed" when it found nothing to keep (`error` says why).
type SolveState = "running" | "finished" | "cancelled" | "failed";

export interface SolveJob {
  id: string;
  planId: string;
  state: SolveState;
  // The solve's one layout (the name predates one layout per solve); null until it finished.
  best: Layout | null;
  error: string | null;
}

// One line of the shopping list. A part with no price has no unit price, shop, date or link.
export interface ShoppingItem {
  name: string;
  quantity: number;
  unit: "szt." | "m";
  unitPricePln: number | null;
  shop: string | null;
  checkedOn: string | null;
  url: string | null;
}

// What the plan comes to; `totalPln` leaves out the `unpricedCount` lines that have no price.
interface ShoppingList {
  groups: { name: string; items: ShoppingItem[] }[];
  totalPln: number;
  unpricedCount: number;
}

// The owner's acceptance of the plan, with the list priced as it was then. `stale` once the plan has changed since.
export interface Acceptance {
  acceptedAt: string;
  stale: boolean;
  list: ShoppingList;
}

// One thing worth checking before the plan is accepted, worded by the server; it never blocks.
export interface PlanWarning {
  kind: string;
  text: string;
}

export interface Plan {
  id: string;
  name: string;
  address: { typed: string; matched: string };
  garden: Garden;
  parcelAreaM2: number;
  lawnAreaM2: number;
  issues: GardenIssue[];
  importNotice: string | null;
  supply: Supply | null;
  layers: PlanLayers | null;
  acceptance: Acceptance | null;
  step: Step;
  stages: { buildings: StageState; utility: StageState; aerial: StageState };
}

// What KIUT showed on the parcel when the plan's address was looked up. Only
// "found" and "none_mapped" have data to show: "not_covered" means the county is not in KIUT,
// "unavailable" that the service did not answer.
type UtilityOutcome = "found" | "none_mapped" | "not_covered" | "unavailable";

export interface UtilitySnapshot {
  outcome: UtilityOutcome;
  retrievedAt: string;
  // [south, west, north, east] in WGS 84; every network's image spans it. Null without images.
  bounds: [number, number, number, number] | null;
  // The network types that have an image, e.g. "water".
  layers: string[];
}

// The aerial photo taken around the parcel when the plan's address was looked up.
// "found" has an image to show; "unavailable" means GUGiK did not give one.
export interface AerialSnapshot {
  outcome: "found" | "unavailable";
  retrievedAt: string;
  // [south, west, north, east] in WGS 84; the image spans it. Null without an image.
  bounds: [number, number, number, number] | null;
}
