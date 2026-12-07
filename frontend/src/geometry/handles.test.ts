import { describe, expect, it } from "vitest";
import type { Head } from "../api/types";
import { arcFromFlank, flankPoints, headHandles, orientationTowards } from "./handles";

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

describe("headHandles", () => {
  it("puts the move handle on the head", () => {
    expect(headHandles(head()).move).toEqual([100, 200]);
  });

  it("puts the rotate handle on the middle of the arc, inside the throw", () => {
    const [x, y] = headHandles(head({ orientationDeg: 90 })).rotate!;

    expect(x).toBeCloseTo(100, 9);
    expect(y).toBeGreaterThan(200);
    expect(y).toBeLessThan(204);
  });

  it("puts the arc handles on the two flanks, at the throw", () => {
    const { arcStart, arcEnd } = headHandles(head({ orientationDeg: 90, arcDeg: 90 }));

    // Flanks at 45° and 135°.
    expect(arcStart![0]).toBeCloseTo(100 + 4 * Math.cos(Math.PI / 4), 9);
    expect(arcStart![1]).toBeCloseTo(200 + 4 * Math.sin(Math.PI / 4), 9);
    expect(arcEnd![0]).toBeCloseTo(100 + 4 * Math.cos((3 * Math.PI) / 4), 9);
    expect(arcEnd![1]).toBeCloseTo(200 + 4 * Math.sin((3 * Math.PI) / 4), 9);
  });

  it("has no rotate handle on a full circle: nothing to turn", () => {
    expect(headHandles(head({ arcDeg: 360 })).rotate).toBeNull();
  });

  it("has no flanks on a full circle either", () => {
    const handles = headHandles(head({ arcDeg: 360 }));

    expect(handles.arcStart).toBeNull();
    expect(handles.arcEnd).toBeNull();
  });
});

describe("flankPoints", () => {
  it("are the ends of the arc along the throw", () => {
    const [start, end] = flankPoints(head({ orientationDeg: 0, arcDeg: 180 }))!;

    expect(start[0]).toBeCloseTo(100, 9);
    expect(start[1]).toBeCloseTo(196, 9);
    expect(end[0]).toBeCloseTo(100, 9);
    expect(end[1]).toBeCloseTo(204, 9);
  });
});

describe("orientationTowards", () => {
  it("is the direction from the head to the pointer, counter-clockwise from the x axis", () => {
    expect(orientationTowards(head(), [110, 200])).toBeCloseTo(0, 9);
    expect(orientationTowards(head(), [100, 210])).toBeCloseTo(90, 9);
    expect(orientationTowards(head(), [90, 200])).toBeCloseTo(180, 9);
  });

  it("stays within 0 to 360", () => {
    expect(orientationTowards(head(), [100, 190])).toBeCloseTo(270, 9);
  });
});

describe("arcFromFlank", () => {
  const range: [number, number] = [90, 270];

  it("moves the end flank to the pointer and keeps the start flank where it is", () => {
    // Start flank at -45°; the pointer puts the end flank at 90°: 135° wide, middle at 22.5°.
    const result = arcFromFlank(head({ orientationDeg: 0, arcDeg: 90 }), "end", [100, 210], range);

    expect(result.arcDeg).toBeCloseTo(135, 9);
    expect(result.orientationDeg).toBeCloseTo(22.5, 9);
  });

  it("moves the start flank to the pointer and keeps the end flank where it is", () => {
    // End flank at 45°; the pointer puts the start flank at -90°: 135° wide, middle at -22.5° = 337.5°.
    const result = arcFromFlank(head({ orientationDeg: 0, arcDeg: 90 }), "start", [100, 190], range);

    expect(result.arcDeg).toBeCloseTo(135, 9);
    expect(result.orientationDeg).toBeCloseTo(337.5, 9);
  });

  const toward = (degrees: number): [number, number] => [
    100 + 10 * Math.cos((degrees * Math.PI) / 180),
    200 + 10 * Math.sin((degrees * Math.PI) / 180),
  ];

  it("does not set an arc narrower than the nozzle's narrowest", () => {
    // Start flank at -90°; the pointer sits 10° past it.
    const result = arcFromFlank(head({ orientationDeg: 0, arcDeg: 180 }), "end", toward(-80), range);

    expect(result.arcDeg).toBe(90);
  });

  it("does not set an arc wider than the nozzle's widest", () => {
    // Start flank at -45°; the pointer sits 305° past it.
    const result = arcFromFlank(head({ orientationDeg: 0, arcDeg: 90 }), "end", toward(260), range);

    expect(result.arcDeg).toBe(270);
  });

  it("takes a pointer just behind the fixed flank for the narrowest arc, not the widest", () => {
    // Start flank at -45°; the pointer is 5° behind it.
    const result = arcFromFlank(head({ orientationDeg: 0, arcDeg: 90 }), "end", toward(-50), range);

    expect(result.arcDeg).toBe(90);
  });

  it("gives the orientation within 0 to 360", () => {
    const result = arcFromFlank(head({ orientationDeg: 10, arcDeg: 90 }), "start", [100, 190], range);

    expect(result.orientationDeg).toBeGreaterThanOrEqual(0);
    expect(result.orientationDeg).toBeLessThan(360);
  });
});
