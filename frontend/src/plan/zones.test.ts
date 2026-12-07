import { describe, expect, it } from "vitest";
import type { Zone } from "../api/types";
import { sampleLayout } from "../testing/plans";
import { flowShare, zoneColor, zoneNumbers } from "./zones";

const zone = (overrides: Partial<Zone> = {}): Zone => ({
  number: 1,
  headIds: ["h1"],
  family: "mp-rotator",
  pressureBar: 2.8,
  flowLpm: 12,
  precipSquareMinMmh: 10,
  precipSquareMaxMmh: 12,
  ...overrides,
});

describe("zoneColor", () => {
  it("gives each of the first zones a colour of its own", () => {
    const colors = Array.from({ length: 10 }, (_, index) => zoneColor(index + 1));

    expect(new Set(colors).size).toBe(10);
  });
});

describe("zoneNumbers", () => {
  it("numbers each head by its zone", () => {
    expect(zoneNumbers(sampleLayout())).toEqual(new Map([["h1", 1], ["h2", 2]]));
  });
});

describe("flowShare", () => {
  it("is the flow over the limit", () => {
    expect(flowShare(zone({ flowLpm: 15 }), 30)).toBe(0.5);
  });
});

