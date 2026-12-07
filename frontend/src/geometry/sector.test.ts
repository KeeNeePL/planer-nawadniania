import { describe, expect, it } from "vitest";
import type { Head } from "../api/types";
import { cellRing, sectorRing } from "./sector";

const head = (overrides: Partial<Head> = {}): Head => ({
  id: "h1",
  x: 100,
  y: 200,
  nozzleId: "MP1000",
  orientationDeg: 0,
  arcDeg: 90,
  throwM: 4,
  family: "mp-rotator",
  pressureBar: 2.8,
  ...overrides,
});

const distance = ([x, y]: [number, number], [cx, cy]: [number, number]) => Math.hypot(x - cx, y - cy);
const angleOf = ([x, y]: [number, number], [cx, cy]: [number, number]) => (Math.atan2(y - cy, x - cx) * 180) / Math.PI;

describe("sectorRing", () => {
  it("starts at the head and reaches the throw along the arc", () => {
    const ring = sectorRing(head());

    expect(ring[0]).toEqual([100, 200]);
    for (const point of ring.slice(1)) expect(distance(point, [100, 200])).toBeCloseTo(4, 9);
  });

  it("spans the arc around the orientation, counter-clockwise from the x axis", () => {
    const ring = sectorRing(head({ orientationDeg: 90, arcDeg: 60 }));

    expect(angleOf(ring[1], [100, 200])).toBeCloseTo(60, 6);
    expect(angleOf(ring[ring.length - 1], [100, 200])).toBeCloseTo(120, 6);
  });

  it("has corners at most a few degrees apart", () => {
    const ring = sectorRing(head({ arcDeg: 180, orientationDeg: 30 }));
    const angles = ring.slice(1).map((point) => angleOf(point, [100, 200]));

    for (let i = 1; i < angles.length; i++) expect(angles[i] - angles[i - 1]).toBeLessThanOrEqual(5.0001);
  });

  it("is a circle around the head for a full arc, without a centre corner", () => {
    const ring = sectorRing(head({ arcDeg: 360 }));

    expect(ring).not.toContainEqual([100, 200]);
    for (const point of ring) expect(distance(point, [100, 200])).toBeCloseTo(4, 9);
    expect(ring.length).toBeGreaterThanOrEqual(36);
  });
});

describe("cellRing", () => {
  it("is the square around the cell's centre", () => {
    expect(cellRing([10.25, 20.25], 0.5)).toEqual([
      [10, 20],
      [10.5, 20],
      [10.5, 20.5],
      [10, 20.5],
    ]);
  });
});
