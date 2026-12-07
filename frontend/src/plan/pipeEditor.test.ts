import { describe, expect, it } from "vitest";
import type { Coordinate, PipeNetwork } from "../api/types";
import { sampleLayout } from "../testing/plans";
import { addSegment, degree, emptyNetwork, insertBend, joined, moveNode, networkOf, removeBend, removeSegment, snapped, withNetwork } from "./pipeEditor";

const network = (nodes: Coordinate[], segments: [number, number][], zoneNumber = 1): PipeNetwork => ({ zoneNumber, nodes, segments });

// A manifold, a trench to a fork, and a spur to each of two heads.
const forked = network([[0, 0], [10, 0], [10, 5], [10, -5]], [[0, 1], [1, 2], [1, 3]]);

describe("the pipe of a zone", () => {
  it("is empty for a zone that has none", () => {
    expect(networkOf([forked], 2)).toEqual(emptyNetwork(2));
    expect(networkOf([forked], 1)).toBe(forked);
  });

  it("is put in the list in the order of the zones", () => {
    const second = emptyNetwork(2);

    expect(withNetwork([second], forked).map((one) => one.zoneNumber)).toEqual([1, 2]);
    expect(withNetwork([forked, second], { ...second, nodes: [[1, 1]] })[1].nodes).toEqual([[1, 1]]);
  });
});

describe("dragging a point", () => {
  it("moves that point and nothing else, so that its segments follow it", () => {
    const moved = moveNode(forked, 1, [12, 1]);

    expect(moved.nodes).toEqual([[0, 0], [12, 1], [10, 5], [10, -5]]);
    expect(moved.segments).toEqual(forked.segments);
  });

  it("joins a point dropped on another of the pipe", () => {
    const dropped = moveNode(forked, 2, [10, 0]);

    const { network: settled, held } = joined(dropped, 2);

    expect(settled.nodes).toEqual([[0, 0], [10, 0], [10, -5]]);
    expect(settled.segments).toEqual([[0, 1], [1, 2]]);
    expect(held).toBe(1);
  });

  it("leaves a pipe whose points are apart as it is", () => {
    expect(joined(forked, 2)).toEqual({ network: forked, held: 2 });
  });

  it("drops a segment the join leaves between a point and itself, and one that is there twice", () => {
    const loop = network([[0, 0], [5, 0], [5, 0.001]], [[0, 1], [1, 2], [0, 2]]);

    const { network: settled } = joined(loop);

    expect(settled.nodes).toEqual([[0, 0], [5, 0]]);
    expect(settled.segments).toEqual([[0, 1]]);
  });

  it("holds nothing when nothing was held", () => {
    expect(joined(forked).held).toBeNull();
  });
});

describe("adding a bend", () => {
  it("splits the segment in two at the point nearest the click", () => {
    const { network: bent, node } = insertBend(forked, 1, [10, 2]);

    expect(bent.nodes[node]).toEqual([10, 2]);
    expect(bent.segments).toEqual([[0, 1], [1, node], [node, 2], [1, 3]]);
  });

  it("puts the bend on the segment, not where the click was", () => {
    const { network: bent, node } = insertBend(forked, 0, [5, 3]);

    expect(bent.nodes[node]).toEqual([5, 0]);
  });
});

describe("deleting a segment", () => {
  it("takes the segment out and the point only it ended at", () => {
    const after = removeSegment(forked, 2);

    expect(after.nodes).toEqual([[0, 0], [10, 0], [10, 5]]);
    expect(after.segments).toEqual([[0, 1], [1, 2]]);
  });

  it("keeps the points other segments end at, numbered again", () => {
    const after = removeSegment(forked, 0);

    expect(after.nodes).toEqual([[10, 0], [10, 5], [10, -5]]);
    expect(after.segments).toEqual([[0, 1], [0, 2]]);
  });

  it("leaves an empty pipe when the last segment goes", () => {
    expect(removeSegment(network([[0, 0], [1, 1]], [[0, 1]]), 0)).toEqual(emptyNetwork(1));
  });
});

describe("taking a bend out", () => {
  it("joins the two segments that met there", () => {
    const { network: bent, node } = insertBend(forked, 1, [10, 2]);

    expect(removeBend(bent, node)).toEqual({ ...forked, segments: [[0, 1], [1, 3], [1, 2]] });
  });

  it("leaves a fork, an end and a point on no segment alone", () => {
    expect(removeBend(forked, 1)).toBe(forked);
    expect(removeBend(forked, 2)).toBe(forked);
  });
});

describe("drawing a segment", () => {
  it("joins two points of the pipe where the ends stand on them", () => {
    const { network: drawn, node } = addSegment(forked, [10, 5], [10, -5]);

    expect(drawn.nodes).toEqual(forked.nodes);
    expect(drawn.segments).toEqual([...forked.segments, [2, 3]]);
    expect(node).toBe(3);
  });

  it("makes a new point of an end that stands on none, and returns where the next may start", () => {
    const { network: drawn, node } = addSegment(forked, [10, 5], [20, 5]);

    expect(drawn.nodes[node]).toEqual([20, 5]);
    expect(drawn.segments.at(-1)).toEqual([2, node]);
  });

  it("starts a pipe from nothing", () => {
    const { network: drawn } = addSegment(emptyNetwork(3), [0, 0], [4, 0]);

    expect(drawn).toEqual(network([[0, 0], [4, 0]], [[0, 1]], 3));
  });

  it("draws nothing twice, or from a point to itself", () => {
    expect(addSegment(forked, [0, 0], [10, 0]).network.segments).toEqual(forked.segments);
    expect(addSegment(forked, [0, 0], [0, 0]).network.segments).toEqual(forked.segments);
  });
});

describe("how many segments meet at a point", () => {
  it("counts them", () => {
    expect([0, 1, 2, 3].map((node) => degree(forked, node))).toEqual([1, 3, 1, 1]);
  });
});

describe("snapping", () => {
  const heads = sampleLayout().heads;
  const targets = { heads, source: [500_001, 300_001] as Coordinate, networks: [network([[500_010, 300_010]], [])] };

  it("snaps to a head", () => {
    expect(snapped([500_002.2, 300_002], 0.5, targets)).toEqual([500_002, 300_002]);
  });

  it("snaps to the manifold", () => {
    expect(snapped([500_001.3, 300_001.2], 0.5, targets)).toEqual([500_001, 300_001]);
  });

  it("snaps to a point of any pipe, so that zones can share a route exactly", () => {
    expect(snapped([500_010.1, 300_009.9], 0.5, targets)).toEqual([500_010, 300_010]);
  });

  it("stays where it is when nothing is near", () => {
    expect(snapped([500_020, 300_015], 0.5, targets)).toEqual([500_020, 300_015]);
  });

  it("snaps to the nearest of two", () => {
    const crowded = { ...targets, networks: [network([[500_002.3, 300_002]], [])] };

    expect(snapped([500_002.25, 300_002], 0.5, crowded)).toEqual([500_002.3, 300_002]);
  });

  it("has no manifold to snap to before the source is placed", () => {
    expect(snapped([500_001.3, 300_001.2], 0.5, { ...targets, source: null })).toEqual([500_001.3, 300_001.2]);
  });
});
