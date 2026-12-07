import { describe, expect, it } from "vitest";
import type { Coordinate, PipeNetwork } from "../api/types";
import { metersPerPixel, nearestOnSegment, nodeOffsets, pipeLength, segmentLength, snapTo } from "./pipes";

const network = (zoneNumber: number, nodes: Coordinate[], segments: [number, number][]): PipeNetwork => ({ zoneNumber, nodes, segments });

// One pixel is one metre, y up: offsets then read as metres.
const identity = (point: Coordinate): Coordinate => point;

describe("lengths", () => {
  it("measures a segment and a whole pipe", () => {
    const pipe = network(1, [[0, 0], [3, 4], [3, 10]], [[0, 1], [1, 2]]);

    expect(segmentLength(pipe, 0)).toBe(5);
    expect(pipeLength(pipe)).toBe(11);
  });

  it("measures an empty pipe as nothing", () => {
    expect(pipeLength(network(1, [], []))).toBe(0);
  });
});

describe("side by side", () => {
  const along = (zoneNumber: number, reversed = false) =>
    network(zoneNumber, reversed ? [[10, 0], [0, 0]] : [[0, 0], [10, 0]], [[0, 1]]);

  it("leaves a pipe nobody shares where it stands", () => {
    expect(nodeOffsets([along(1)], identity, 4).get(1)).toEqual([[0, 0], [0, 0]]);
  });

  it("puts two zones on one route a gap apart, each half a gap from the line", () => {
    const offsets = nodeOffsets([along(1), along(2)], identity, 4);

    expect(offsets.get(1)).toEqual([[0, -2], [0, -2]]);
    expect(offsets.get(2)).toEqual([[0, 2], [0, 2]]);
  });

  it("puts three zones a gap apart, the middle one on the line", () => {
    const offsets = nodeOffsets([along(1), along(2), along(3)], identity, 4);

    expect(offsets.get(1)?.[0][1]).toBe(-4);
    expect(offsets.get(2)?.[0].map(Math.abs)).toEqual([0, 0]);
    expect(offsets.get(3)?.[0][1]).toBe(4);
  });

  it("keeps the same side for a zone whichever way round its segment runs", () => {
    const offsets = nodeOffsets([along(1), along(2, true)], identity, 4);

    expect(offsets.get(1)?.[0]).toEqual([0, -2]);
    expect(offsets.get(2)?.[1]).toEqual([0, 2]);
  });

  it("takes the gap in pixels whatever the scale, so it is asked for again on every zoom", () => {
    const zoomedOut = (point: Coordinate): Coordinate => [point[0] / 100, point[1] / 100];
    const zoomedIn = (point: Coordinate): Coordinate => [point[0] * 100, point[1] * 100];

    const [out, near] = [zoomedOut, zoomedIn].map((project) => nodeOffsets([along(1), along(2)], project, 4).get(2)?.[0]);

    expect(out).toEqual([0, 2]);
    expect(near).toEqual([0, 2]);
  });

  it("does not offset zones whose pipes only meet at a point", () => {
    const apart = network(2, [[0, 0], [0, 10]], [[0, 1]]);

    const offsets = nodeOffsets([along(1), apart], identity, 4);

    expect(offsets.get(1)).toEqual([[0, 0], [0, 0]]);
    expect(offsets.get(2)).toEqual([[0, 0], [0, 0]]);
  });

  it("moves a node shared on one stretch only half as far as the zone's offset stretch", () => {
    // Zone 1 runs 0→10 then 10→20, zone 2 only along the first stretch.
    const long = network(1, [[0, 0], [10, 0], [20, 0]], [[0, 1], [1, 2]]);

    const offsets = nodeOffsets([long, along(2)], identity, 4);

    expect(offsets.get(1)).toEqual([[0, -2], [0, -1], [0, 0]]);
  });

  it("holds the nodes that are pinned, so that a pipe still ends on its head", () => {
    const offsets = nodeOffsets([along(1), along(2)], identity, 4, [[10, 0]]);

    expect(offsets.get(1)).toEqual([[0, -2], [0, 0]]);
  });

  it("leaves a node no segment ends where it stands", () => {
    expect(nodeOffsets([network(1, [[0, 0], [1, 1]], [])], identity, 4).get(1)).toEqual([[0, 0], [0, 0]]);
  });
});

describe("snapping", () => {
  const targets: Coordinate[] = [[0, 0], [10, 0], [10, 1]];

  it("takes the nearest target within the radius", () => {
    expect(snapTo([9.5, 0.9], targets, 1)).toEqual([10, 1]);
  });

  it("takes none when every target is further than the radius", () => {
    expect(snapTo([5, 5], targets, 1)).toBeNull();
  });

  it("takes none when there are no targets", () => {
    expect(snapTo([0, 0], [], 1)).toBeNull();
  });

  it("finds the nearest point of a segment", () => {
    expect(nearestOnSegment([4, 3], [0, 0], [10, 0])).toEqual([4, 0]);
    expect(nearestOnSegment([-5, 3], [0, 0], [10, 0])).toEqual([0, 0]);
    expect(nearestOnSegment([15, 3], [0, 0], [10, 0])).toEqual([10, 0]);
  });

  it("finds the nearest point of a segment that is a point", () => {
    expect(nearestOnSegment([4, 3], [1, 1], [1, 1])).toEqual([1, 1]);
  });
});

describe("what a pixel covers", () => {
  it("halves with every zoom level", () => {
    expect(metersPerPixel(52, 19) * 2).toBeCloseTo(metersPerPixel(52, 18), 6);
  });

  it("is about 18 cm at zoom 19 in Poland", () => {
    expect(metersPerPixel(52, 19)).toBeCloseTo(0.184, 3);
  });
});
