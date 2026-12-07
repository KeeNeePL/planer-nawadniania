import { describe, expect, it } from "vitest";
import type { Head, Nozzle } from "../api/types";
import { sampleNozzles } from "../testing/plans";
import {
  arcRange,
  groupByOperatingPoint,
  isAdjustable,
  nozzleOf,
  setTo,
  swapNozzle,
  throwAt,
} from "./nozzle";

const [adjustable, fullCircle, quarter, lowPressure] = sampleNozzles();

const head = (overrides: Partial<Head> = {}): Head => ({
  id: "h1",
  x: 100,
  y: 200,
  nozzleId: "MP1000",
  orientationDeg: 45,
  arcDeg: 180,
  throwM: 3.8,
  family: "mp-rotator",
  pressureBar: 2.8,
  ...overrides,
});

describe("nozzleOf", () => {
  it("finds the nozzle a head carries by its id and pressure", () => {
    expect(nozzleOf(sampleNozzles(), head())).toEqual(adjustable);
    expect(nozzleOf(sampleNozzles(), head({ pressureBar: 2.1 }))).toEqual(lowPressure);
  });

  it("finds none for a nozzle the supply cannot run", () => {
    expect(nozzleOf(sampleNozzles(), head({ nozzleId: "NOPE" }))).toBeUndefined();
  });
});

describe("what a nozzle allows", () => {
  it("is adjustable when it publishes more than one arc", () => {
    expect(isAdjustable(adjustable)).toBe(true);
    expect(isAdjustable(fullCircle)).toBe(false);
  });

  it("is set to arcs between its narrowest and its widest published", () => {
    expect(arcRange(adjustable)).toEqual([90, 270]);
    expect(arcRange(fullCircle)).toEqual([360, 360]);
  });
});

describe("throwAt", () => {
  it("is the throw the manufacturer publishes at a published arc", () => {
    expect(throwAt(adjustable, 90)).toBe(4);
    expect(throwAt(adjustable, 180)).toBe(3.8);
    expect(throwAt(adjustable, 270)).toBe(3.6);
  });

  it("is the shorter of the two throws between two published arcs", () => {
    expect(throwAt(adjustable, 135)).toBe(3.8);
    expect(throwAt(adjustable, 200)).toBe(3.6);
  });

  it("takes an arc a rounding away from a published one for that one", () => {
    expect(throwAt(adjustable, 180.02)).toBe(3.8);
  });

  it("is nothing outside the span of the published arcs", () => {
    expect(throwAt(adjustable, 60)).toBeNull();
    expect(throwAt(adjustable, 300)).toBeNull();
  });
});

describe("setTo", () => {
  it("sets a head to an arc of its nozzle, with the throw it gives", () => {
    expect(setTo(head(), adjustable, 135)).toEqual(head({ arcDeg: 135, throwM: 3.8 }));
  });

  it("keeps the arc inside what the nozzle publishes", () => {
    expect(setTo(head(), adjustable, 30)).toEqual(head({ arcDeg: 90, throwM: 4 }));
    expect(setTo(head(), adjustable, 360)).toEqual(head({ arcDeg: 270, throwM: 3.6 }));
  });
});

describe("swapNozzle", () => {
  it("puts the new nozzle on the head, with its family and pressure", () => {
    const swapped = swapNozzle(head({ arcDeg: 90, throwM: 4 }), quarter);

    expect(swapped).toMatchObject({ nozzleId: "MP800-90", family: "mp800", pressureBar: 2.8, arcDeg: 90, throwM: 2.5 });
  });

  it("keeps the arc when the new nozzle can be set to it", () => {
    expect(swapNozzle(head({ arcDeg: 180, throwM: 3.8 }), lowPressure)).toMatchObject({ arcDeg: 180, throwM: 3.3, pressureBar: 2.1 });
  });

  it("takes the nearest arc the new nozzle has when it cannot be set to the head's", () => {
    expect(swapNozzle(head({ arcDeg: 180, throwM: 3.8 }), fullCircle)).toMatchObject({ arcDeg: 360, throwM: 2.5 });
    expect(swapNozzle(head({ arcDeg: 270, throwM: 3.6 }), lowPressure)).toMatchObject({ arcDeg: 180, throwM: 3.3 });
  });

  it("keeps where the head stands and where it points", () => {
    expect(swapNozzle(head(), fullCircle)).toMatchObject({ id: "h1", x: 100, y: 200, orientationDeg: 45 });
  });
});

describe("groupByOperatingPoint", () => {
  const nozzles = sampleNozzles();

  it("groups the nozzles by family and pressure", () => {
    const groups = groupByOperatingPoint(nozzles, null);

    expect(groups.map((group) => [group.family, group.pressureBar, group.nozzles.map((nozzle) => nozzle.id)])).toEqual([
      ["mp-rotator", 2.8, ["MP1000"]],
      ["mp800", 2.8, ["MP800-360", "MP800-90"]],
      ["mp-rotator", 2.1, ["MP1000"]],
    ]);
  });

  it("puts the operating point of the head itself first", () => {
    const groups = groupByOperatingPoint(nozzles, { family: "mp-rotator", pressureBar: 2.1 });

    expect(groups.map((group) => [group.family, group.pressureBar])).toEqual([
      ["mp-rotator", 2.1],
      ["mp-rotator", 2.8],
      ["mp800", 2.8],
    ]);
  });

  it("leaves the order of the others as the catalog gives it", () => {
    const groups = groupByOperatingPoint(nozzles, { family: "mp800", pressureBar: 2.8 });

    expect(groups.map((group) => group.family)).toEqual(["mp800", "mp-rotator", "mp-rotator"]);
  });

  it("has no groups without nozzles", () => {
    expect(groupByOperatingPoint([] as Nozzle[], null)).toEqual([]);
  });
});
