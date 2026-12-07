import { describe, expect, it } from "vitest";
import type { Acceptance, PlanWarning } from "../api/types";
import { sampleAcceptance } from "../testing/plans";
import { afterPlanChange, plnText, previewWarnings } from "./acceptance";

const warning = (n: number): PlanWarning => ({ kind: "k", text: `Ostrzeżenie ${n}` });
const warnings = (count: number) => Array.from({ length: count }, (_, index) => warning(index + 1));

describe("the warnings the dialog lists", () => {
  it("lists the first six of more and counts the rest", () => {
    const { listed, more } = previewWarnings(warnings(9));

    expect(listed).toHaveLength(6);
    expect(listed[5]).toBe("Ostrzeżenie 6");
    expect(more).toBe(3);
  });
});

describe("a change to the plan after acceptance", () => {
  it("makes the list out of date", () => {
    const accepted: Acceptance = sampleAcceptance();

    expect(afterPlanChange(accepted)).toEqual({ ...accepted, stale: true });
  });
});

describe("money", () => {
  it("is in Polish złoty with a comma", () => {
    expect(plnText(19.5).replace(/\s/g, " ")).toBe("19,50 zł");
    expect(plnText(12345.5).replace(/\s/g, " ")).toBe("12 345,50 zł");
  });
});
