// A planner API that answers every call with something plausible, for tests that override only what they look at.
import { vi } from "vitest";
import type { PlannerApi } from "../api/client";
import type { HeadDraft, PipeNetwork } from "../api/types";
import { foundAerial, foundSnapshot, sampleAcceptance, sampleJob, sampleLayers, sampleNewHead, sampleNozzles, samplePipes, samplePlan } from "./plans";

export function fakeApi(overrides: Partial<PlannerApi> = {}): PlannerApi {
  return {
    listPlans: vi.fn(async () => []),
    renamePlan: vi.fn(async () => samplePlan()),
    deletePlan: vi.fn(async () => {}),
    createPlan: vi.fn(async () => samplePlan()),
    getPlan: vi.fn(async () => samplePlan()),
    lookUpAgain: vi.fn(async (_id: string, address: string) =>
      samplePlan({ address: { typed: address, matched: "Wrocław, Rynek 1" }, parcelAreaM2: 100 }),
    ),
    saveGarden: vi.fn(async () => ({ issues: [], lawnAreaM2: 100 })),
    saveStep: vi.fn(async () => samplePlan()),
    saveSupply: vi.fn(async () => samplePlan()),
    listPumpPresets: vi.fn(async () => []),
    // Answers as the server does: the heads it was sent, each with a throw.
    saveLayers: vi.fn(async (_id: string, heads: HeadDraft[]) =>
      sampleLayers({
        heads: heads.map((head) => ({ ...head, throwM: 4, family: "mp-rotator" })),
        states: { heads: "edited", zones: "auto", pipes: "auto" },
      }),
    ),
    // Answers as the server does: the zones it was sent, numbered, and the zones layer edited.
    saveZones: vi.fn(async (_id: string, zones: string[][]) =>
      sampleLayers({
        zones: zones.map((headIds, index) => ({ ...sampleLayers().zones[0], number: index + 1, headIds })),
        states: { heads: "auto", zones: "edited", pipes: "auto" },
      }),
    ),
    deriveZones: vi.fn(async () => sampleLayers()),
    // Answers as the server does: pipes laid for every zone, automatic.
    layPipes: vi.fn(async () => sampleLayers({ pipes: samplePipes() })),
    // Answers as the server does: the networks it was sent, and the pipes layer edited.
    savePipes: vi.fn(async (_id: string, networks: PipeNetwork[]) =>
      sampleLayers({ pipes: networks, states: { heads: "auto", zones: "auto", pipes: "edited" } }),
    ),
    listNozzles: vi.fn(async () => sampleNozzles()),
    newHead: vi.fn(async () => sampleNewHead()),
    getWarnings: vi.fn(async () => []),
    acceptPlan: vi.fn(async () => sampleAcceptance()),
    startSolve: vi.fn(async () => sampleJob()),
    getSolve: vi.fn(async () => sampleJob()),
    cancelSolve: vi.fn(async () => {}),
    importBuildings: vi.fn(async () => samplePlan()),
    snapshotUtilityMap: vi.fn(async () => samplePlan()),
    getUtilityMap: vi.fn(async () => foundSnapshot),
    utilityLayerUrl: (id, type) => `/api/plans/${id}/utility-map/${type}.png`,
    snapshotAerialPhoto: vi.fn(async () => samplePlan()),
    getAerialPhoto: vi.fn(async () => foundAerial),
    aerialPhotoUrl: (id) => `/api/plans/${id}/aerial-photo.jpg`,
    ...overrides,
  };
}
