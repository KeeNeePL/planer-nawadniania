import { describe, expect, it } from "vitest";
import { drawnBed, importedHouse, samplePlan } from "../testing/plans";
import { changingAddressDiscardsWork } from "./addressChange";

describe("changingAddressDiscardsWork", () => {
  it("is false for a garden fresh from the lookup", () => {
    expect(changingAddressDiscardsWork(samplePlan())).toBe(false);
  });

  it("is true once the user has drawn a shape", () => {
    const plan = samplePlan();
    plan.garden.shapes = [importedHouse, drawnBed];
    expect(changingAddressDiscardsWork(plan)).toBe(true);
  });
});
