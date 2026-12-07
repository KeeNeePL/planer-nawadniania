import { describe, expect, it } from "vitest";
import { samplePlan } from "../testing/plans";
import { whatBlocksPlanning } from "./planReadiness";

const supply = { mode: "known", flowLpm: 35, pressureBar: 2.5, shortfall: null } as const;
const blocking = { kind: "no_lawn", shapeId: null, blocking: true, text: "Nie zostaje trawnik." };
const warning = { ...blocking, kind: "conflicting_overlap", blocking: false };

describe("whatBlocksPlanning", () => {
  it("is nothing for a garden with its source, a supply and no blocking issue", () => {
    expect(whatBlocksPlanning(samplePlan({ supply }), [], [500_002, 300_002])).toBeNull();
  });

  it("names a blocking issue, but not a warning", () => {
    const plan = samplePlan({ supply });

    expect(whatBlocksPlanning(plan, [blocking], [1, 2])).toBe("Popraw kształty w kroku Ogród.");
    expect(whatBlocksPlanning(plan, [warning], [1, 2])).toBeNull();
  });

  it("names the source first, as the server does", () => {
    expect(whatBlocksPlanning(samplePlan({ supply: null }), [blocking], null)).toBe("Postaw ujęcie wody w kroku Ogród.");
  });
});
