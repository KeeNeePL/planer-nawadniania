// Planar geometry of pipes: how long a pipe is, where pipes that share a route are drawn so that
// they lie side by side, and what a point snaps to. Pure, so it is tested without a map.
import type { Coordinate, PipeNetwork } from "../api/types";

// Two positions this close (m) are one: a node dropped on another joins it.
export const SAME_POINT_M = 0.01;

export function segmentLength(network: PipeNetwork, segment: number): number {
  const [start, end] = network.segments[segment];
  return Math.hypot(network.nodes[end][0] - network.nodes[start][0], network.nodes[end][1] - network.nodes[start][1]);
}

// How much pipe a zone needs.
export function pipeLength(network: PipeNetwork): number {
  return network.segments.reduce((sum, _, segment) => sum + segmentLength(network, segment), 0);
}

// How many metres one screen pixel covers on the Web Mercator map at this latitude and zoom.
export function metersPerPixel(latitudeDeg: number, zoom: number): number {
  return (156543.03392 * Math.cos((latitudeDeg * Math.PI) / 180)) / 2 ** zoom;
}

// The nearest of `targets` within `radiusM` of `point`, or null when none is.
export function snapTo(point: Coordinate, targets: readonly Coordinate[], radiusM: number): Coordinate | null {
  let best: Coordinate | null = null;
  let bestDistance = radiusM;
  for (const target of targets) {
    const distance = Math.hypot(target[0] - point[0], target[1] - point[1]);
    if (distance <= bestDistance) {
      best = target;
      bestDistance = distance;
    }
  }
  return best;
}

// The point of the segment from `start` to `end` nearest to `point`.
export function nearestOnSegment(point: Coordinate, start: Coordinate, end: Coordinate): Coordinate {
  const [dx, dy] = [end[0] - start[0], end[1] - start[1]];
  const squared = dx * dx + dy * dy;
  if (squared === 0) return start;
  const along = Math.max(0, Math.min(1, ((point[0] - start[0]) * dx + (point[1] - start[1]) * dy) / squared));
  return [start[0] + along * dx, start[1] + along * dy];
}

const quantised = ([x, y]: Coordinate): string => `${Math.round(x * 100)},${Math.round(y * 100)}`;

// The ends of a segment in a fixed order, whichever way round it is read: the same stretch of ground, to the centimetre,
// has the same ends in the same order for every zone.
function stretch(first: Coordinate, second: Coordinate): { key: string; from: Coordinate; to: Coordinate } {
  const [from, to] = quantised(first) <= quantised(second) ? [first, second] : [second, first];
  return { key: `${quantised(from)} ${quantised(to)}`, from, to };
}

// How far, on the screen, each node of each zone's pipe is drawn from where it stands, so that pipes sharing a route lie
// side by side, `gapPx` apart, in the order of their zones. `project` gives a point's position on the screen, which is
// why the offsets are fixed in pixels and are asked for again on every zoom. A node takes the mean of the offsets of the
// segments it ends; those in `pinned` (a head, the manifold) stay where they stand, so that a pipe still ends on them.
export function nodeOffsets(
  networks: readonly PipeNetwork[],
  project: (point: Coordinate) => Coordinate,
  gapPx: number,
  pinned: readonly Coordinate[] = [],
): Map<number, Coordinate[]> {
  const sharing = new Map<string, number[]>();
  for (const network of networks) {
    for (const [start, end] of network.segments) {
      const { key } = stretch(network.nodes[start], network.nodes[end]);
      const zones = sharing.get(key) ?? [];
      if (!zones.includes(network.zoneNumber)) zones.push(network.zoneNumber);
      sharing.set(key, zones);
    }
  }
  for (const zones of sharing.values()) zones.sort((a, b) => a - b);

  const offsets = new Map<number, Coordinate[]>();
  for (const network of networks) {
    const sums: Coordinate[] = network.nodes.map(() => [0, 0]);
    const counts = network.nodes.map(() => 0);
    for (const [start, end] of network.segments) {
      const { key, from, to } = stretch(network.nodes[start], network.nodes[end]);
      const zones = sharing.get(key) ?? [network.zoneNumber];
      // The side is fixed by reading the stretch from its lesser end, the same for every zone on it.
      const shift = (zones.indexOf(network.zoneNumber) - (zones.length - 1) / 2) * gapPx;
      const [a, b] = [project(from), project(to)];
      const length = Math.hypot(b[0] - a[0], b[1] - a[1]);
      const normal: Coordinate = length === 0 ? [0, 0] : [-(b[1] - a[1]) / length, (b[0] - a[0]) / length];
      for (const node of [start, end]) {
        sums[node][0] += normal[0] * shift;
        sums[node][1] += normal[1] * shift;
        counts[node] += 1;
      }
    }
    offsets.set(
      network.zoneNumber,
      network.nodes.map((node, index): Coordinate => {
        if (counts[index] === 0 || pinned.some((spot) => Math.hypot(spot[0] - node[0], spot[1] - node[1]) <= SAME_POINT_M)) {
          return [0, 0];
        }
        return [sums[index][0] / counts[index], sums[index][1] / counts[index]];
      }),
    );
  }
  return offsets;
}
