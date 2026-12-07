import { describe, expect, it } from "vitest";
import type { Head } from "../api/types";
import { sampleLayout, sampleNewHead, sampleNozzles } from "../testing/plans";
import { addHead, moveHead, nextHeadId, removeHead, swapHeadNozzle, toDrafts, turnHead, openHead, sameHeads } from "./headEditor";

const [adjustable, fullCircle] = sampleNozzles();
const heads = (): Head[] => sampleLayout().heads;

describe("moveHead", () => {
  it("puts the head where it is dropped and touches no other", () => {
    const moved = moveHead(heads(), "h2", [500_010, 300_012]);

    expect(moved.map((head) => [head.id, head.x, head.y])).toEqual([
      ["h1", 500_002, 300_002],
      ["h2", 500_010, 300_012],
    ]);
  });

  it("leaves the list as it is for a head that is not there", () => {
    const before = heads();

    expect(moveHead(before, "h9", [1, 1])).toEqual(before);
  });
});

describe("turnHead", () => {
  it("points the head another way", () => {
    expect(turnHead(heads(), "h1", 120)[0].orientationDeg).toBe(120);
  });
});

describe("openHead", () => {
  it("sets the head to an arc of its nozzle, with the throw that gives, and where it points", () => {
    const opened = openHead(heads(), "h1", adjustable, { arcDeg: 180, orientationDeg: 100 })[0];

    expect(opened).toMatchObject({ arcDeg: 180, throwM: 3.8, orientationDeg: 100 });
  });

  it("keeps where the head points when only the arc is given", () => {
    expect(openHead(heads(), "h1", adjustable, { arcDeg: 270 })[0].orientationDeg).toBe(45);
  });
});

describe("swapHeadNozzle", () => {
  it("gives the head another nozzle", () => {
    const swapped = swapHeadNozzle(heads(), "h1", fullCircle)[0];

    expect(swapped).toMatchObject({ nozzleId: "MP800-360", family: "mp800", arcDeg: 360, throwM: 2.5 });
  });
});

describe("removeHead", () => {
  it("takes the head away", () => {
    expect(removeHead(heads(), "h1").map((head) => head.id)).toEqual(["h2"]);
  });
});

describe("nextHeadId", () => {
  it("is one past the highest number among the ids", () => {
    expect(nextHeadId(heads())).toBe("h3");
    expect(nextHeadId([{ ...heads()[0], id: "h12" }, { ...heads()[1], id: "h3" }])).toBe("h13");
  });

  it("starts at h1", () => {
    expect(nextHeadId([])).toBe("h1");
  });

  it("is never an id in use, whatever the ids look like", () => {
    const odd = [{ ...heads()[0], id: "front" }];

    expect(odd.some((head) => head.id === nextHeadId(odd))).toBe(false);
  });
});

describe("addHead", () => {
  it("adds what the server said a click would add, with an id of its own", () => {
    const { heads: added, id } = addHead(heads(), sampleNewHead({ x: 500_010, y: 300_010 }));

    expect(id).toBe("h3");
    expect(added).toHaveLength(3);
    expect(added[2]).toEqual({
      id: "h3",
      x: 500_010,
      y: 300_010,
      nozzleId: "MP800-360",
      pressureBar: 2.8,
      orientationDeg: 0,
      arcDeg: 360,
      throwM: 2.5,
      family: "mp800",
    });
  });
});

describe("toDrafts", () => {
  it("sends what the owner decides and the throw the head is set to", () => {
    expect(toDrafts(heads())[0]).toEqual({
      id: "h1",
      x: 500_002,
      y: 300_002,
      nozzleId: "MP1000",
      pressureBar: 2.8,
      orientationDeg: 45,
      arcDeg: 90,
      throwM: 4,
    });
  });
});

describe("sameHeads", () => {
  it("compares what the owner decided, not the throw or the order of keys", () => {
    expect(sameHeads(heads(), heads())).toBe(true);
    expect(sameHeads(heads(), moveHead(heads(), "h1", [1, 1]))).toBe(false);
    expect(sameHeads(heads(), removeHead(heads(), "h2"))).toBe(false);
  });
});
