// The API speaks EPSG:2180, the garden's own plane; Leaflet draws in WGS 84.
// Everything planar stays in EPSG:2180 and is converted only to draw.
import proj4 from "proj4";
import type { Coordinate, Ring } from "../api/types";

export type LatLng = [number, number];

proj4.defs(
  "EPSG:2180",
  "+proj=tmerc +lat_0=0 +lon_0=19 +k=0.9993 +x_0=500000 +y_0=-5300000 +ellps=GRS80 +units=m +no_defs",
);
const toWgs84 = proj4("EPSG:2180", "EPSG:4326");

export function toLatLng(point: Coordinate): LatLng {
  const [lng, lat] = toWgs84.forward(point);
  return [lat, lng];
}

export function ringToLatLngs(ring: Ring): LatLng[] {
  return ring.map(toLatLng);
}

const fromWgs84 = proj4("EPSG:4326", "EPSG:2180");

// Back to the garden's plane, to the millimetre: more digits only make an untouched corner
// look moved after a trip through WGS 84.
export function fromLatLng([lat, lng]: LatLng): Coordinate {
  const [x, y] = fromWgs84.forward([lng, lat]);
  return [Math.round(x * 1000) / 1000, Math.round(y * 1000) / 1000];
}

export function latLngsToRing(points: { lat: number; lng: number }[]): Ring {
  return points.map((point) => fromLatLng([point.lat, point.lng]));
}
