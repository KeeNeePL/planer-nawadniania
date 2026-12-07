import { describe, expect, it } from "vitest";
import { fromLatLng, latLngsToRing, ringToLatLngs, toLatLng } from "./projection";

describe("toLatLng", () => {
  // Reference values from pyproj, which the server uses.
  it("puts EPSG:2180's false easting on its central meridian, 19° E", () => {
    const [lat, lng] = toLatLng([500_000, 400_000]);
    expect(lng).toBeCloseTo(19, 9);
    expect(lat).toBeCloseTo(51.46656894, 7);
  });

  it("places the sample parcel in Czernica, east of Wrocław", () => {
    const [lat, lng] = toLatLng([376_385.76, 355_035.44]);
    expect(lat).toBeCloseTo(51.04880818, 7);
    expect(lng).toBeCloseTo(17.23591205, 7);
  });

  it("converts every point of a ring, keeping it open", () => {
    const ring: [number, number][] = [
      [500_000, 400_000],
      [500_010, 400_000],
      [500_010, 400_010],
    ];
    const latLngs = ringToLatLngs(ring);
    expect(latLngs).toHaveLength(3);
    expect(latLngs[1][1]).toBeGreaterThan(latLngs[0][1]);
    expect(latLngs[2][0]).toBeGreaterThan(latLngs[1][0]);
  });
});

describe("fromLatLng", () => {
  it("undoes toLatLng to the millimetre", () => {
    expect(fromLatLng(toLatLng([376_385.76, 355_035.44]))).toEqual([376_385.76, 355_035.44]);
  });

  it("takes the points of a Leaflet polygon back to a ring", () => {
    const ring: [number, number][] = [
      [500_000, 400_000],
      [500_010, 400_000],
      [500_010, 400_010],
    ];

    const points = ringToLatLngs(ring).map(([lat, lng]) => ({ lat, lng }));

    expect(latLngsToRing(points)).toEqual(ring);
  });
});
