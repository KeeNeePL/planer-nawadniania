// The typed client for the planner API: the only module that knows its URLs.
import type {
  Acceptance,
  AerialSnapshot,
  Coordinate,
  GardenChecked,
  HeadDraft,
  NewHead,
  Nozzle,
  Plan,
  PipeNetwork,
  PlanLayers,
  PlanSummary,
  PlanWarning,
  PumpPreset,
  Shape,
  SolveJob,
  Step,
  SupplyRequest,
  UtilitySnapshot,
} from "./types";

// Why a call failed, as the API names it; "offline" when the planner cannot be reached.
const API_CODES = ["address_not_found", "parcel_not_found", "lookup_unavailable", "plan_not_found", "utility_map_not_found", "aerial_photo_not_found", "plan_unreadable", "buildings_pending", "pump_preset_not_found", "source_missing", "garden_blocked", "supply_missing", "supply_pressure_too_low", "supply_flow_too_low", "solve_running", "job_not_found", "no_layers", "plan_stale", "nozzle_unknown", "arc_unavailable", "throw_out_of_range", "head_ids_repeat", "nozzle_missing", "head_unknown", "head_in_two_zones", "zones_missing", "pipes_invalid"] as const;
export type ErrorCode = (typeof API_CODES)[number] | "offline" | "unknown";

export class ApiError extends Error {
  readonly code: ErrorCode;

  constructor(code: ErrorCode) {
    super(code);
    this.code = code;
  }
}

export interface PlannerApi {
  // The saved plans, newest change first; a file that cannot be read comes as "damaged".
  listPlans(): Promise<PlanSummary[]>;
  // Gives the plan another name; rejects with "plan_not_found" when it is gone.
  renamePlan(id: string, name: string): Promise<Plan>;
  // Deletes the plan, damaged or not, for good.
  deletePlan(id: string): Promise<void>;
  createPlan(address: string): Promise<Plan>;
  getPlan(id: string): Promise<Plan>;
  // Looks the plan's address up again; the garden starts over.
  lookUpAgain(id: string, address: string): Promise<Plan>;
  // Imports the plan's buildings; answers when the import ends, which can take minutes.
  // The server drops the result if the plan's address changed meanwhile.
  importBuildings(id: string): Promise<Plan>;
  // Keeps the garden the user describes and answers with the issues found and the lawn area.
  // Rejects with "buildings_pending" while the buildings are still being imported.
  saveGarden(id: string, garden: { shapes: Shape[]; source: Coordinate | null }): Promise<GardenChecked>;
  // Keeps the supply the owner describes; answers with the plan, whose supply has the flow and
  // pressure it gives. Rejects with "pump_preset_not_found" for a preset the server does not offer.
  saveSupply(id: string, supply: SupplyRequest): Promise<Plan>;
  // The pump presets the Zasilanie step offers.
  listPumpPresets(): Promise<PumpPreset[]>;
  // Remembers the rail step the plan is on, so reopening it comes back there.
  saveStep(id: string, step: Step): Promise<Plan>;
  // What is worth checking in the plan before it is accepted; none means nothing is. Rejects with "no_layers" while there
  // is no plan.
  getWarnings(planId: string): Promise<PlanWarning[]>;
  // Accepts the plan as it stands, whatever the warnings say, and answers with the acceptance: the shopping list priced
  // now. Rejects with "no_layers" while there is no plan and "solve_running" while one is being made.
  acceptPlan(planId: string): Promise<Acceptance>;
  // Starts planning the plan's garden. Rejects with "source_missing", "garden_blocked", "supply_missing",
  // "supply_pressure_too_low" or "supply_flow_too_low" when it cannot be planned yet, and "solve_running"
  // while any solve runs.
  startSolve(planId: string): Promise<SolveJob>;
  // Reads a solve: its state, and its layout once it finished.
  getSolve(jobId: string): Promise<SolveJob>;
  // Abandons the solve; the plan keeps the layout it had. Meant to survive the page closing.
  cancelSolve(jobId: string): Promise<void>;
  // Keeps the heads the owner leaves (all of them): the heads layer then counts as edited by hand, the zones
  // are cut again while automatic. Answers with the plan's layers and a fresh evaluation. Rejects with
  // "plan_stale" or "solve_running" while editing is locked, and with "nozzle_unknown", "arc_unavailable"
  // or "throw_out_of_range" for a head the catalog cannot make.
  saveLayers(planId: string, heads: HeadDraft[]): Promise<PlanLayers>;
  // Keeps the zones the owner leaves (all of them, each the ids of its heads, numbered in the order given): the zones
  // layer then counts as edited by hand. A head in none is in no zone. Rejects like `saveLayers`, and with
  // "head_unknown" or "head_in_two_zones" for ids that do not make zones.
  saveZones(planId: string, zones: string[][]): Promise<PlanLayers>;
  // Cuts the zones again over the areas the solve planned on, which makes the zones layer automatic once more.
  deriveZones(planId: string): Promise<PlanLayers>;
  // Lays the pipes for the heads and zones as they stand, which makes the pipes layer automatic: a solve never does
  // Rejects like `saveLayers`, and with "source_missing" or "zones_missing" when there is nothing to lay from
  // or for.
  layPipes(planId: string): Promise<PlanLayers>;
  // Keeps the pipes the owner leaves (a network to a zone, all of them): the pipes layer then counts as edited by hand.
  // Networks of zones the plan no longer has are dropped. Rejects like `saveLayers`, and with "pipes_invalid" for a zone given twice or a missing node.
  savePipes(planId: string, networks: PipeNetwork[]): Promise<PlanLayers>;
  // The nozzles a head of the plan may carry: those offered that the plan's supply can run.
  listNozzles(planId: string): Promise<Nozzle[]>;
  // What a head added at this point would be; nothing is saved.
  newHead(planId: string, point: { x: number; y: number }): Promise<NewHead>;
  // Takes the plan's utility-map snapshot (KIUT); answers when the stage ends.
  // The server drops the result if the plan's address changed meanwhile.
  snapshotUtilityMap(id: string): Promise<Plan>;
  // Reads the stored snapshot; rejects with "utility_map_not_found" when none was kept.
  getUtilityMap(id: string): Promise<UtilitySnapshot>;
  // Where one network type's image of the stored snapshot is served. The snapshot's capture
  // time keeps a browser from showing the image of an earlier lookup.
  utilityLayerUrl(id: string, networkType: string, retrievedAt: string): string;
  // Takes the plan's aerial-photo snapshot (GUGiK orthophoto); answers when the stage ends.
  // The server drops the result if the plan's address changed meanwhile.
  snapshotAerialPhoto(id: string): Promise<Plan>;
  // Reads the stored snapshot; rejects with "aerial_photo_not_found" when none was kept.
  getAerialPhoto(id: string): Promise<AerialSnapshot>;
  // Where the stored image is served. The snapshot's capture time keeps a browser from
  // showing the image of an earlier lookup.
  aerialPhotoUrl(id: string, retrievedAt: string): string;
}

function isApiCode(code: unknown): code is (typeof API_CODES)[number] {
  return (API_CODES as readonly unknown[]).includes(code);
}

export function httpApi(): PlannerApi {
  async function call<T>(path: string, init?: RequestInit): Promise<T> {
    let response: Response;
    try {
      response = await fetch(path, {
        ...init,
        headers: { "Content-Type": "application/json", ...init?.headers },
      });
    } catch {
      throw new ApiError("offline");
    }
    if (response.status === 204) return undefined as T;
    if (response.ok) return (await response.json()) as T;
    const code: unknown = await response
      .json()
      .then((body) => body?.detail?.code)
      .catch(() => undefined);
    throw new ApiError(isApiCode(code) ? code : "unknown");
  }

  const post = (address: string): RequestInit => ({ method: "POST", body: JSON.stringify({ address }) });

  return {
    listPlans: () => call("/api/plans"),
    renamePlan: (id, name) =>
      call(`/api/plans/${encodeURIComponent(id)}`, { method: "PATCH", body: JSON.stringify({ name }) }),
    deletePlan: (id) => call(`/api/plans/${encodeURIComponent(id)}`, { method: "DELETE" }),
    createPlan: (address) => call("/api/plans", post(address)),
    getPlan: (id) => call(`/api/plans/${encodeURIComponent(id)}`),
    lookUpAgain: (id, address) => call(`/api/plans/${encodeURIComponent(id)}/lookup`, post(address)),
    saveGarden: (id, garden) =>
      call(`/api/plans/${encodeURIComponent(id)}/garden`, { method: "PUT", body: JSON.stringify(garden) }),
    saveStep: (id, step) =>
      call(`/api/plans/${encodeURIComponent(id)}/step`, { method: "PUT", body: JSON.stringify({ step }) }),
    saveSupply: (id, supply) =>
      call(`/api/plans/${encodeURIComponent(id)}/supply`, { method: "PUT", body: JSON.stringify(supply) }),
    listPumpPresets: () => call("/api/catalog/pumps"),
    getWarnings: async (planId) => (await call<{ warnings: PlanWarning[] }>(`/api/plans/${encodeURIComponent(planId)}/warnings`)).warnings,
    acceptPlan: async (planId) => {
      const plan = await call<Plan>(`/api/plans/${encodeURIComponent(planId)}/accept`, { method: "POST" });
      if (plan.acceptance === null) throw new ApiError("unknown");
      return plan.acceptance;
    },
    startSolve: (planId) => call(`/api/plans/${encodeURIComponent(planId)}/solve`, { method: "POST" }),
    getSolve: (jobId) => call(`/api/jobs/${encodeURIComponent(jobId)}`),
    // `keepalive` lets the request go out as the page is closed, which is when a solve must be abandoned.
    cancelSolve: (jobId) => call(`/api/jobs/${encodeURIComponent(jobId)}`, { method: "DELETE", keepalive: true }),
    saveLayers: (planId, heads) =>
      call(`/api/plans/${encodeURIComponent(planId)}/layers`, { method: "PUT", body: JSON.stringify({ heads }) }),
    saveZones: (planId, zones) =>
      call(`/api/plans/${encodeURIComponent(planId)}/zones`, {
        method: "PUT",
        body: JSON.stringify({ zones: zones.map((headIds) => ({ headIds })) }),
      }),
    deriveZones: (planId) => call(`/api/plans/${encodeURIComponent(planId)}/zones/derive`, { method: "POST" }),
    layPipes: (planId) => call(`/api/plans/${encodeURIComponent(planId)}/pipes/lay`, { method: "POST" }),
    savePipes: (planId, networks) =>
      call(`/api/plans/${encodeURIComponent(planId)}/pipes`, { method: "PUT", body: JSON.stringify({ networks }) }),
    listNozzles: (planId) => call(`/api/plans/${encodeURIComponent(planId)}/nozzles`),
    newHead: (planId, point) =>
      call(`/api/plans/${encodeURIComponent(planId)}/new-head`, { method: "POST", body: JSON.stringify(point) }),
    importBuildings: (id) => call(`/api/plans/${encodeURIComponent(id)}/buildings`, { method: "POST" }),
    snapshotUtilityMap: (id) => call(`/api/plans/${encodeURIComponent(id)}/utility-map`, { method: "POST" }),
    getUtilityMap: (id) => call(`/api/plans/${encodeURIComponent(id)}/utility-map`),
    utilityLayerUrl: (id, networkType, retrievedAt) =>
      `/api/plans/${encodeURIComponent(id)}/utility-map/${encodeURIComponent(networkType)}.png?v=${encodeURIComponent(retrievedAt)}`,
    snapshotAerialPhoto: (id) => call(`/api/plans/${encodeURIComponent(id)}/aerial-photo`, { method: "POST" }),
    getAerialPhoto: (id) => call(`/api/plans/${encodeURIComponent(id)}/aerial-photo`),
    aerialPhotoUrl: (id, retrievedAt) =>
      `/api/plans/${encodeURIComponent(id)}/aerial-photo.jpg?v=${encodeURIComponent(retrievedAt)}`,
  };
}
