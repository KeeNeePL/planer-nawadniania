import { describe, expect, it } from "vitest";
import { toLatLng } from "../geometry/projection";
import { sampleLayout } from "../testing/plans";
import { addZone, assignHeads, draftsOf, headsInBox, removeZone, unzoned } from "./zoneEditor";

const ids = (...heads: string[]) => new Set(heads);

describe("draftsOf", () => {
  it("is the ids of the heads of each zone, in order", () => {
    expect(draftsOf(sampleLayout().zones)).toEqual([["h1"], ["h2"]]);
  });
});

describe("assignHeads", () => {
  it("moves heads to another zone", () => {
    expect(assignHeads([["h1", "h2"], ["h3"]], ids("h2"), 2)).toEqual([["h1"], ["h3", "h2"]]);
  });

  it("puts a head in no zone into one", () => {
    expect(assignHeads([["h1"], ["h2"]], ids("h3"), 1)).toEqual([["h1", "h3"], ["h2"]]);
  });

  it("leaves a head already there where it is", () => {
    expect(assignHeads([["h1", "h2"], ["h3"]], ids("h1"), 1)).toEqual([["h1", "h2"], ["h3"]]);
  });

  it("may leave a zone empty", () => {
    expect(assignHeads([["h1"], ["h2"]], ids("h1"), 2)).toEqual([[], ["h2", "h1"]]);
  });
});

describe("addZone", () => {
  it("adds an empty zone at the end", () => {
    expect(addZone([["h1"]], ids())).toEqual([["h1"], []]);
  });

  it("makes the heads given its own, taking them from their zones", () => {
    expect(addZone([["h1", "h2"], ["h3"]], ids("h2", "h3"))).toEqual([["h1"], [], ["h2", "h3"]]);
  });
});

describe("removeZone", () => {
  it("drops the zone and the ones after it count one less", () => {
    expect(removeZone([["h1"], ["h2"], ["h3"]], 2)).toEqual([["h1"], ["h3"]]);
  });
});

describe("unzoned", () => {
  it("names the heads no zone holds", () => {
    const layout = sampleLayout();
    expect(unzoned(layout.heads, [layout.zones[0]])).toEqual(["h2"]);
  });
});

describe("headsInBox", () => {
  const heads = sampleLayout().heads; // h1 at (500002, 300002), h2 at (500028, 300018)
  const at = (x: number, y: number) => toLatLng([x, y]);

  it("names the heads inside, whichever corners are given", () => {
    expect(headsInBox(heads, at(500_010, 300_010), at(500_000, 300_000))).toEqual(["h1"]);
    expect(headsInBox(heads, at(500_000, 300_000), at(500_030, 300_020))).toEqual(["h1", "h2"]);
  });

  it("names none when the box holds none", () => {
    expect(headsInBox(heads, at(500_010, 300_005), at(500_020, 300_010))).toEqual([]);
  });
});
