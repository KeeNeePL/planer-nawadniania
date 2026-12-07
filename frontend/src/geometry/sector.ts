// The ground a head waters, as a ring in the garden's plane (EPSG:2180).
import type { Head, Ring } from "../api/types";

// The corners of an arc are at most this far apart, in degrees: smooth enough to read as round.
const STEP_DEG = 5;

// A pie slice from the head: its middle points along `orientationDeg`, counter-clockwise from
// the plane's x axis. A full circle has no centre point to start from.
export function sectorRing(head: Head): Ring {
  const full = head.arcDeg >= 360 - 1e-6;
  const steps = Math.max(2, Math.ceil(head.arcDeg / STEP_DEG));
  const first = head.orientationDeg - head.arcDeg / 2;
  const ring: Ring = full ? [] : [[head.x, head.y]];
  for (let step = 0; step <= (full ? steps - 1 : steps); step++) {
    const angle = ((first + (head.arcDeg * step) / steps) * Math.PI) / 180;
    ring.push([head.x + head.throwM * Math.cos(angle), head.y + head.throwM * Math.sin(angle)]);
  }
  return ring;
}

// A lawn cell as a ring, from the centre the server gives.
export function cellRing([x, y]: [number, number], cellSizeM: number): Ring {
  const half = cellSizeM / 2;
  return [
    [x - half, y - half],
    [x + half, y - half],
    [x + half, y + half],
    [x - half, y + half],
  ];
}
