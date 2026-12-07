import { describe, expect, it } from "vitest";
import {
  checkSupply,
  draftFromSupply,
  supplyShortfallText,
  type SupplyDraft,
} from "./supplyForm";

const draft = (overrides: Partial<SupplyDraft> = {}): SupplyDraft => ({
  mode: "mains",
  bucketSeconds: "20",
  mainsPressureBar: "3",
  presetId: null,
  flowLpm: "",
  knownPressureBar: "",
  ...overrides,
});

describe("checkSupply", () => {
  it("makes a bucket test request from the seconds and the pressure assumed", () => {
    expect(checkSupply(draft())).toEqual({ request: { mode: "mains", bucketSeconds: 20, pressureBar: 3 }, errors: {} });
  });

  it("refuses a pressure or flow outside what the server accepts", () => {
    const checked = checkSupply(draft({ mode: "known", flowLpm: "5000", knownPressureBar: "0,01" }));

    expect(checked.request).toBeNull();
    expect(Object.keys(checked.errors).sort()).toEqual(["flowLpm", "pressureBar"]);
  });
});

describe("a saved supply", () => {
  const mains = { mode: "mains", bucketSeconds: 20, pressureBar: 3, flowLpm: 30, shortfall: null } as const;

  it("fills the form with what was entered, in its own mode", () => {
    expect(draftFromSupply(mains)).toMatchObject({ mode: "mains", bucketSeconds: "20", mainsPressureBar: "3" });
    expect(draftFromSupply({ mode: "known", flowLpm: 35, pressureBar: 2.5, shortfall: null })).toMatchObject({
      mode: "known",
      flowLpm: "35",
      knownPressureBar: "2.5",
    });
    expect(draftFromSupply({ mode: "pump", presetId: "big", flowLpm: 60, pressureBar: 4.5, shortfall: null })).toMatchObject({ mode: "pump", presetId: "big" });
  });
});

describe("supplyShortfallText", () => {
  it("names the lowest pressure a sprinkler type of the catalog runs at", () => {
    expect(supplyShortfallText({ kind: "pressure_too_low", needed: 1 })).toBe(
      "Ciśnienie jest za niskie: żadna dysza z katalogu nie pracuje poniżej 1 bar.",
    );
  });
});
