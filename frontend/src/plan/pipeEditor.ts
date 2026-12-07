// The pipes of a plan as the owner edits them: one network of nodes and segments to a zone, changed by dragging a point,
// adding a bend, deleting a segment and drawing a new one. Pure, so the rules of editing are tested without a map. The
// client sends the networks whole; the server judges them and never blocks.
import type { Coordinate, Head, PipeNetwork } from "../api/types";
import { nearestOnSegment, SAME_POINT_M, snapTo } from "../geometry/pipes";

export function emptyNetwork(zoneNumber: number): PipeNetwork {
  return { zoneNumber, nodes: [], segments: [] };
}

// The pipe of zone `number`, an empty one for a zone that has none.
export function networkOf(networks: readonly PipeNetwork[], number: number): PipeNetwork {
  return networks.find((network) => network.zoneNumber === number) ?? emptyNetwork(number);
}

// The networks with this one in place of the zone's own, or added when the zone had none.
export function withNetwork(networks: readonly PipeNetwork[], network: PipeNetwork): PipeNetwork[] {
  const rest = networks.filter((other) => other.zoneNumber !== network.zoneNumber);
  return [...rest, network].sort((a, b) => a.zoneNumber - b.zoneNumber);
}

const close = (a: Coordinate, b: Coordinate) => Math.hypot(a[0] - b[0], a[1] - b[1]) <= SAME_POINT_M;

// How many segments end at the node.
export function degree(network: PipeNetwork, node: number): number {
  return network.segments.filter(([start, end]) => start === node || end === node).length;
}

// The point moved; nothing else changes. Where it was dropped on another point of the pipe, `joined` joins them.
export function moveNode(network: PipeNetwork, node: number, to: Coordinate): PipeNetwork {
  return { ...network, nodes: network.nodes.map((at, index) => (index === node ? to : at)) };
}

// Nodes that stand on one another are one, and so are segments between the same two: the node dropped on another joins
// it. Returns where the given node ended up, as the owner may be holding it.
export function joined(network: PipeNetwork, held: number | null = null): { network: PipeNetwork; held: number | null } {
  // Each node is the first node standing on its spot; those are the ones kept.
  const first = network.nodes.map((at) => network.nodes.findIndex((other) => close(at, other)));
  const kept = network.nodes.map((_, index) => index).filter((index) => first[index] === index);
  const renumbered = new Map(kept.map((old, index) => [old, index]));
  const numberOf = (node: number) => renumbered.get(first[node]) as number;
  const seen = new Set<string>();
  const segments: [number, number][] = [];
  for (const [start, end] of network.segments) {
    const [a, b] = [numberOf(start), numberOf(end)];
    const key = a < b ? `${a} ${b}` : `${b} ${a}`;
    if (a === b || seen.has(key)) continue;
    seen.add(key);
    segments.push([a, b]);
  }
  return {
    network: { ...network, nodes: kept.map((index) => network.nodes[index]), segments },
    held: held === null ? null : numberOf(held),
  };
}

// A bend at `at` on the segment, which becomes two. Returns the new node.
export function insertBend(network: PipeNetwork, segment: number, at: Coordinate): { network: PipeNetwork; node: number } {
  const [start, end] = network.segments[segment];
  const node = network.nodes.length;
  const onSegment = nearestOnSegment(at, network.nodes[start], network.nodes[end]);
  const segments = network.segments.flatMap((one, index): [number, number][] =>
    index === segment ? [[start, node], [node, end]] : [one],
  );
  return { network: { ...network, nodes: [...network.nodes, onSegment], segments }, node };
}

// Nodes no segment ends at are gone, and the rest numbered again.
function pruned(network: PipeNetwork): PipeNetwork {
  const used = network.nodes.map((_, index) => degree(network, index) > 0);
  const renumbered = new Map<number, number>();
  network.nodes.forEach((_, index) => used[index] && renumbered.set(index, renumbered.size));
  return {
    ...network,
    nodes: network.nodes.filter((_, index) => used[index]),
    segments: network.segments.map(([start, end]): [number, number] => [renumbered.get(start) ?? 0, renumbered.get(end) ?? 0]),
  };
}

// The segment gone, and the points only it ended at.
export function removeSegment(network: PipeNetwork, segment: number): PipeNetwork {
  return pruned({ ...network, segments: network.segments.filter((_, index) => index !== segment) });
}

// A bend taken out: the two segments that met there become one. A point where other than two segments meet is not a bend.
export function removeBend(network: PipeNetwork, node: number): PipeNetwork {
  const ends = network.segments.flatMap(([start, end]) => (start === node ? [end] : end === node ? [start] : []));
  if (ends.length !== 2 || ends[0] === ends[1]) return network;
  const rest = network.segments.filter(([start, end]) => start !== node && end !== node);
  return pruned({ ...network, segments: [...rest, [ends[0], ends[1]]] });
}

// A segment from one point to another, which are the pipe's own points where they stand on one, else new ones.
// Returns the node the segment ends at, where the next may start.
export function addSegment(network: PipeNetwork, from: Coordinate, to: Coordinate): { network: PipeNetwork; node: number } {
  const nodes = [...network.nodes];
  const nodeAt = (point: Coordinate) => {
    const existing = nodes.findIndex((at) => close(at, point));
    if (existing !== -1) return existing;
    nodes.push(point);
    return nodes.length - 1;
  };
  const [start, end] = [nodeAt(from), nodeAt(to)];
  const there = network.segments.some(([a, b]) => (a === start && b === end) || (a === end && b === start));
  const segments: [number, number][] = start === end || there ? network.segments : [...network.segments, [start, end]];
  return { network: { ...network, nodes, segments }, node: end };
}

// What a point being dragged or drawn snaps to: the zone's heads, the manifold, and the points of every pipe, the zone's
// own and the others', so that pipes can be made to share a route exactly. The nearest within `radiusM` wins.
export function snapped(
  point: Coordinate,
  radiusM: number,
  targets: { heads: readonly Head[]; source: Coordinate | null; networks: readonly PipeNetwork[] },
): Coordinate {
  const candidates: Coordinate[] = [
    ...targets.heads.map((head): Coordinate => [head.x, head.y]),
    ...(targets.source === null ? [] : [targets.source]),
    ...targets.networks.flatMap((network) => network.nodes),
  ];
  return snapTo(point, candidates, radiusM) ?? point;
}
