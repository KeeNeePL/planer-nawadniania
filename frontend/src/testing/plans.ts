// Sample plans for tests, in EPSG:2180.
import type { Acceptance, AerialSnapshot, Layout, NewHead, Nozzle, PipeNetwork, Plan, PlanLayers, PlanSummary, Shape, SolveJob, UtilitySnapshot } from "../api/types";

export const importedHouse: Shape = {
  id: "s0",
  ring: [
    [500_010, 300_005],
    [500_018, 300_005],
    [500_018, 300_013],
    [500_010, 300_013],
  ],
  category: "building",
  sourceId: "022301_2.0003.108_BUD",
};

export const drawnBed: Shape = {
  id: "s1",
  ring: [
    [500_001, 300_001],
    [500_003, 300_001],
    [500_003, 300_003],
  ],
  category: "bed",
  sourceId: null,
};

export function samplePlan(overrides: Partial<Plan> = {}): Plan {
  return {
    id: "p1",
    name: "Czernica, ulica Kolejowa 3",
    address: { typed: "Czernica, Kolejowa 3", matched: "Czernica, ulica Kolejowa 3" },
    garden: {
      parcel: [
        [500_000, 300_000],
        [500_030, 300_000],
        [500_030, 300_020],
        [500_000, 300_020],
      ],
      shapes: [importedHouse],
      source: null,
    },
    parcelAreaM2: 1234.4,
    lawnAreaM2: 1170.4,
    issues: [],
    importNotice: null,
    supply: null,
    layers: null,
    acceptance: null,
    step: "adres",
    stages: { buildings: "done", utility: "done", aerial: "done" },
    ...overrides,
  };
}

export function sampleSummary(overrides: Partial<PlanSummary> = {}): PlanSummary {
  return {
    id: "p1",
    name: "Czernica, ulica Kolejowa 3",
    address: "Czernica, ulica Kolejowa 3",
    status: "describing",
    updatedAt: "2026-10-05T12:30:00Z",
    ...overrides,
  };
}

export const foundSnapshot: UtilitySnapshot = {
  outcome: "found",
  retrievedAt: "2026-10-06T09:00:00Z",
  bounds: [50.0, 17.0, 50.001, 17.002],
  layers: ["water", "power"],
};

export const foundAerial: AerialSnapshot = {
  outcome: "found",
  retrievedAt: "2026-10-07T09:00:00Z",
  bounds: [50.0, 17.0, 50.001, 17.002],
};

// Two heads with a quarter-circle each, one to a zone, and one dry cell, on the sample parcel.
export function sampleLayout(overrides: Partial<Layout> = {}): Layout {
  return {
    heads: [
      { id: "h1", x: 500_002, y: 300_002, nozzleId: "MP1000", orientationDeg: 45, arcDeg: 90, throwM: 4, family: "mp-rotator", pressureBar: 2.8 },
      { id: "h2", x: 500_028, y: 300_018, nozzleId: "MP1000", orientationDeg: 225, arcDeg: 90, throwM: 4, family: "mp-rotator", pressureBar: 2.8 },
    ],
    zones: [
      { number: 1, headIds: ["h1"], family: "mp-rotator", pressureBar: 2.8, flowLpm: 1.25, precipSquareMinMmh: 10, precipSquareMaxMmh: 10 },
      { number: 2, headIds: ["h2"], family: "mp-rotator", pressureBar: 2.8, flowLpm: 2.5, precipSquareMinMmh: 10, precipSquareMaxMmh: 12 },
    ],
    zoneFlowLimitLpm: 35,
    costPln: 87.5,
    dryAreaM2: 0.25,
    dryCells: [[500_020.25, 300_010.25]],
    onceAreaM2: 0.5,
    onceCells: [
      [500_010.25, 300_010.25],
      [500_010.75, 300_010.25],
    ],
    cellSizeM: 0.5,
    findings: [],
    zoneFindings: [],
    ...overrides,
  };
}

// Pipes for the sample layout: each zone's pipe runs from the manifold at (500 001, 300 001) to its head.
export function samplePipes(): PipeNetwork[] {
  return [
    { zoneNumber: 1, nodes: [[500_001, 300_001], [500_002, 300_002]], segments: [[0, 1]] },
    { zoneNumber: 2, nodes: [[500_001, 300_001], [500_028, 300_001], [500_028, 300_018]], segments: [[0, 1], [1, 2]] },
  ];
}

export function sampleLayers(overrides: Partial<PlanLayers> = {}): PlanLayers {
  return {
    ...sampleLayout(),
    stale: false,
    states: { heads: "auto", zones: "auto", pipes: "auto" },
    pipes: null,
    pipesOutdated: false,
    pipeFindings: [],
    ...overrides,
  };
}

// An acceptance of the sample plan: its two nozzles priced, the rest not.
export function sampleAcceptance(overrides: Partial<Acceptance> = {}): Acceptance {
  return {
    acceptedAt: "2026-11-03T10:00:00Z",
    stale: false,
    list: {
      groups: [
        {
          name: "Dysze",
          items: [
            { name: "Dysza MP1000 (mp-rotator)", quantity: 2, unit: "szt.", unitPricePln: 43.75, shop: "gardeno.net", checkedOn: "2026-10-02", url: "https://www.gardeno.net/mp1000" },
          ],
        },
        { name: "Zraszacze i rury", items: [{ name: "Korpus zraszacza", quantity: 2, unit: "szt.", unitPricePln: null, shop: null, checkedOn: null, url: null }] },
      ],
      totalPln: 87.5,
      unpricedCount: 1,
    },
    ...overrides,
  };
}

export function sampleJob(overrides: Partial<SolveJob> = {}): SolveJob {
  return { id: "j1", planId: "p1", state: "running", best: null, error: null, ...overrides };
}

// What the supply runs: a fixed rotor, and an adjustable one published at 90°, 180° and 270° (throw falls as the arc opens),
// both at 2.8 bar, and a spray at another operating point.
export function sampleNozzles(): Nozzle[] {
  return [
    {
      id: "MP1000",
      family: "mp-rotator",
      pressureBar: 2.8,
      rows: [
        { arcDeg: 90, throwM: 4, flowLpm: 1.25 },
        { arcDeg: 180, throwM: 3.8, flowLpm: 1.5 },
        { arcDeg: 270, throwM: 3.6, flowLpm: 1.75 },
      ],
    },
    { id: "MP800-360", family: "mp800", pressureBar: 2.8, rows: [{ arcDeg: 360, throwM: 2.5, flowLpm: 2 }] },
    { id: "MP800-90", family: "mp800", pressureBar: 2.8, rows: [{ arcDeg: 90, throwM: 2.5, flowLpm: 0.6 }] },
    { id: "MP1000", family: "mp-rotator", pressureBar: 2.1, rows: [{ arcDeg: 90, throwM: 3.5, flowLpm: 1 }, { arcDeg: 180, throwM: 3.3, flowLpm: 1.2 }] },
  ];
}

export function sampleNewHead(overrides: Partial<NewHead> = {}): NewHead {
  return {
    x: 500_010,
    y: 300_010,
    nozzleId: "MP800-360",
    pressureBar: 2.8,
    orientationDeg: 0,
    arcDeg: 360,
    throwM: 2.5,
    family: "mp800",
    ...overrides,
  };
}
