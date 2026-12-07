// Where the handles of a selected head stand, and what dragging one of them does, in the garden's plane
// (EPSG:2180), so the rules are tested without a map. Angles are in degrees, counter-clockwise from the x axis.
import type { Coordinate, Head } from "../api/types";

// The rotate handle stands this share of the throw out along the middle of the arc, inside the spray.
const ROTATE_SHARE = 0.6;

export function isFullCircle(arcDeg: number): boolean {
  return arcDeg >= 360 - 1e-6;
}

function pointAt(head: Head, angleDeg: number, distanceM: number): Coordinate {
  const radians = (angleDeg * Math.PI) / 180;
  return [head.x + distanceM * Math.cos(radians), head.y + distanceM * Math.sin(radians)];
}

// The two ends of the arc along the throw, the clockwise one first; none on a full circle.
export function flankPoints(head: Head): [Coordinate, Coordinate] | null {
  if (isFullCircle(head.arcDeg)) return null;
  return [
    pointAt(head, head.orientationDeg - head.arcDeg / 2, head.throwM),
    pointAt(head, head.orientationDeg + head.arcDeg / 2, head.throwM),
  ];
}

export interface HeadHandles {
  // Drags the head.
  move: Coordinate;
  // Turns the head; a full circle has nothing to turn.
  rotate: Coordinate | null;
  // Move one end of the arc, the other staying where it is; a full circle has no ends.
  arcStart: Coordinate | null;
  arcEnd: Coordinate | null;
}

export function headHandles(head: Head): HeadHandles {
  const flanks = flankPoints(head);
  return {
    move: [head.x, head.y],
    rotate: isFullCircle(head.arcDeg) ? null : pointAt(head, head.orientationDeg, head.throwM * ROTATE_SHARE),
    arcStart: flanks === null ? null : flanks[0],
    arcEnd: flanks === null ? null : flanks[1],
  };
}

function wrap(degrees: number): number {
  return ((degrees % 360) + 360) % 360;
}

// The direction a head points when turned towards the pointer.
export function orientationTowards(head: Head, pointer: Coordinate): number {
  return wrap((Math.atan2(pointer[1] - head.y, pointer[0] - head.x) * 180) / Math.PI);
}

// Dragging one end of the arc to the pointer sets the arc and the direction it points in, the other end
// staying where it is. The arc is kept inside what the nozzle can be set to; a pointer just behind the fixed
// end would otherwise turn the narrowest arc into the widest.
export function arcFromFlank(
  head: Head,
  flank: "start" | "end",
  pointer: Coordinate,
  [narrowest, widest]: [number, number],
): { orientationDeg: number; arcDeg: number } {
  const pointerDeg = orientationTowards(head, pointer);
  const fixedDeg = flank === "end" ? head.orientationDeg - head.arcDeg / 2 : head.orientationDeg + head.arcDeg / 2;
  const swept = wrap(flank === "end" ? pointerDeg - fixedDeg : fixedDeg - pointerDeg);
  const arcDeg = swept > (widest + 360) / 2 ? narrowest : Math.min(Math.max(swept, narrowest), widest);
  const orientationDeg = wrap(flank === "end" ? fixedDeg + arcDeg / 2 : fixedDeg - arcDeg / 2);
  return { orientationDeg, arcDeg };
}
