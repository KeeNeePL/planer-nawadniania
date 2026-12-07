import { act, renderHook } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { ApiError } from "../api/client";
import type { Plan, PlanLayers } from "../api/types";
import { fakeApi } from "../testing/api";
import { sampleLayers, samplePipes, samplePlan } from "../testing/plans";
import { usePipeEditor } from "./usePipeEditor";

beforeEach(() => vi.useFakeTimers());
afterEach(() => vi.useRealTimers());

const supply = { mode: "known", flowLpm: 35, pressureBar: 2.5, shortfall: null } as const;
const laid = (overrides: Partial<PlanLayers> = {}): PlanLayers => sampleLayers({ pipes: samplePipes(), ...overrides });
const planned = (layers: PlanLayers = laid()): Plan => samplePlan({ step: "rury", supply, layers });

async function settle(ms = 0) {
  await act(async () => {
    await vi.advanceTimersByTimeAsync(ms);
  });
}

async function setup(plan: Plan = planned(), apiOverrides: Parameters<typeof fakeApi>[0] = {}, solving = false) {
  const onLayers = vi.fn();
  const api = fakeApi(apiOverrides);
  const hook = renderHook((props: { plan: Plan }) => usePipeEditor(props.plan, api, solving, onLayers), {
    initialProps: { plan },
  });
  await settle();
  return { api, onLayers, ...hook };
}

describe("usePipeEditor", () => {
  it("shows the pipes of the plan's layers", async () => {
    const { result } = await setup();

    expect(result.current.networks.map((network) => network.zoneNumber)).toEqual([1, 2]);
    expect(result.current.editable).toBe(true);
  });

  it("has nothing to edit before the pipes are laid", async () => {
    const { result } = await setup(planned(sampleLayers()));

    expect(result.current.networks).toEqual([]);
    expect(result.current.editable).toBe(false);
  });

  it("cannot be edited on a stale plan or while a solve runs", async () => {
    expect((await setup(planned(laid({ stale: true })))).result.current.editable).toBe(false);
    expect((await setup(planned(), {}, true)).result.current.editable).toBe(false);
  });

  describe("laying", () => {
    it("lays the pipes when asked, and reports the layers they come with", async () => {
      const { result, api, onLayers } = await setup(planned(sampleLayers()));

      await act(async () => result.current.lay());

      expect(api.layPipes).toHaveBeenCalledWith("p1");
      expect(onLayers).toHaveBeenCalledOnce();
      expect(result.current.networks).toHaveLength(2);
      expect(result.current.laying).toBe(false);
    });

    it("lays nothing on its own", async () => {
      const { api } = await setup(planned(sampleLayers()));

      await settle(2000);

      expect(api.layPipes).not.toHaveBeenCalled();
    });

    it("says why they could not be laid", async () => {
      const { result, onLayers } = await setup(planned(sampleLayers()), {
        layPipes: vi.fn(async () => {
          throw new ApiError("zones_missing");
        }),
      });

      await act(async () => result.current.lay());

      expect(result.current.failure).toBe("zones_missing");
      expect(onLayers).not.toHaveBeenCalled();
    });

    it("lays nothing on a stale plan", async () => {
      const { result, api } = await setup(planned(laid({ stale: true })));

      await act(async () => result.current.lay());

      expect(api.layPipes).not.toHaveBeenCalled();
    });

    it("lays again over the owner's pipes, which the server replaces, and selects nothing", async () => {
      const { result, api } = await setup(planned(laid({ states: { heads: "auto", zones: "auto", pipes: "edited" } })));
      act(() => result.current.selectZone(2));

      await act(async () => result.current.lay());

      expect(api.layPipes).toHaveBeenCalledOnce();
      expect(result.current.zone).toBeNull();
    });
  });

  describe("selecting", () => {
    it("selects a zone's pipe, and then a segment or a point of it, one at a time", async () => {
      const { result } = await setup();

      act(() => result.current.selectZone(2));
      act(() => result.current.selectSegment(2, 1));
      expect([result.current.zone, result.current.segment, result.current.node]).toEqual([2, 1, null]);
      act(() => result.current.selectNode(2, 0));
      expect([result.current.zone, result.current.segment, result.current.node]).toEqual([2, null, 0]);
    });

    it("selects nothing when the zone is let go, and stops drawing", async () => {
      const { result } = await setup();
      act(() => result.current.selectZone(2));
      act(() => result.current.setDrawing(true));

      act(() => result.current.selectZone(null));

      expect([result.current.zone, result.current.drawing]).toEqual([null, false]);
    });

    it("lets a selection go that the pipe no longer has", async () => {
      const { result } = await setup();
      act(() => result.current.selectSegment(2, 1));

      act(() => result.current.removeSegment());

      expect(result.current.segment).toBeNull();
    });
  });

  describe("editing", () => {
    it("moves a point at once and saves the pipes after a pause, whole", async () => {
      const { result, api } = await setup();
      act(() => result.current.selectZone(2));

      act(() => result.current.move(1, [500_020, 300_003]));

      expect(result.current.networks[1].nodes[1]).toEqual([500_020, 300_003]);
      expect(api.savePipes).not.toHaveBeenCalled();
      await settle(400);
      expect(api.savePipes).toHaveBeenCalledOnce();
      const [planId, sent] = vi.mocked(api.savePipes).mock.calls[0];
      expect(planId).toBe("p1");
      expect(sent.map((network) => network.zoneNumber)).toEqual([1, 2]);
      expect(sent[1].nodes[1]).toEqual([500_020, 300_003]);
    });

    it("sends the last of several quick changes only", async () => {
      const { result, api } = await setup();
      act(() => result.current.selectZone(2));

      act(() => result.current.move(1, [500_020, 300_003]));
      await settle(100);
      act(() => result.current.move(1, [500_021, 300_004]));
      await settle(400);

      expect(api.savePipes).toHaveBeenCalledOnce();
      expect(vi.mocked(api.savePipes).mock.calls[0][1][1].nodes[1]).toEqual([500_021, 300_004]);
    });

    it("reports the layers the server answers with, the pipes then edited by hand", async () => {
      const { result, onLayers } = await setup();
      act(() => result.current.selectZone(2));

      act(() => result.current.move(1, [500_020, 300_003]));
      await settle(400);

      expect(onLayers).toHaveBeenCalledOnce();
      expect(onLayers.mock.calls[0][0].states.pipes).toBe("edited");
    });

    it("changes only the selected zone's pipe", async () => {
      const { result } = await setup();
      act(() => result.current.selectZone(1));

      act(() => result.current.move(1, [500_005, 300_005]));

      expect(result.current.networks[1]).toEqual(samplePipes()[1]);
    });

    it("changes nothing with no zone selected", async () => {
      const { result, api } = await setup();

      act(() => result.current.move(1, [500_005, 300_005]));
      await settle(400);

      expect(api.savePipes).not.toHaveBeenCalled();
    });

    it("joins a point dropped on another, and holds the node it became", async () => {
      const { result } = await setup();
      act(() => result.current.selectNode(2, 2));
      act(() => result.current.move(2, [500_028, 300_001]));

      act(() => result.current.settle(2));

      expect(result.current.networks[1].nodes).toHaveLength(2);
      expect(result.current.node).toBe(1);
    });

    it("adds a bend to a segment and selects it", async () => {
      const { result } = await setup();
      act(() => result.current.selectZone(2));

      act(() => result.current.bend(0, [500_010, 300_002]));

      expect(result.current.networks[1].segments).toHaveLength(3);
      expect(result.current.networks[1].nodes[3]).toEqual([500_010, 300_001]);
      expect([result.current.node, result.current.segment]).toEqual([3, null]);
    });

    it("deletes the selected segment", async () => {
      const { result } = await setup();
      act(() => result.current.selectSegment(2, 1));

      act(() => result.current.removeSegment());
      await settle(400);

      expect(result.current.networks[1].segments).toEqual([[0, 1]]);
    });

    it("takes the selected bend out", async () => {
      const { result } = await setup();
      act(() => result.current.selectZone(2));
      act(() => result.current.bend(0, [500_010, 300_002]));

      act(() => result.current.removeBend());

      expect(result.current.networks[1].segments).toHaveLength(2);
      expect(result.current.node).toBeNull();
    });

    it("draws a segment between two clicks and goes on from where it ended", async () => {
      const { result } = await setup();
      act(() => result.current.selectZone(1));
      act(() => result.current.setDrawing(true));

      act(() => result.current.draw([500_002, 300_002]));
      expect(result.current.drawFrom).toEqual([500_002, 300_002]);
      act(() => result.current.draw([500_010, 300_002]));
      act(() => result.current.draw([500_010, 300_008]));

      expect(result.current.networks[0].segments).toHaveLength(3);
      expect(result.current.drawFrom).toEqual([500_010, 300_008]);
      expect(result.current.networks[0].nodes.at(-1)).toEqual([500_010, 300_008]);
    });

    it("draws a zone a pipe it had none of", async () => {
      const { result } = await setup(planned(laid({ pipes: [samplePipes()[0]] })));
      act(() => result.current.selectZone(2));
      act(() => result.current.setDrawing(true));

      act(() => result.current.draw([500_001, 300_001]));
      act(() => result.current.draw([500_028, 300_001]));

      expect(result.current.networks.map((network) => network.zoneNumber)).toEqual([1, 2]);
      expect(result.current.networks[1].segments).toEqual([[0, 1]]);
    });

    it("draws nothing unless drawing, and drawing needs a zone selected", async () => {
      const { result } = await setup();

      act(() => result.current.setDrawing(true));
      expect(result.current.drawing).toBe(false);
      act(() => result.current.selectZone(1));
      act(() => result.current.draw([500_002, 300_002]));
      expect(result.current.drawFrom).toBeNull();
    });
  });

  describe("when saving fails", () => {
    it("says so, and tries again with the next change", async () => {
      const savePipes = vi
        .fn()
        .mockRejectedValueOnce(new ApiError("offline"))
        .mockResolvedValue(laid({ states: { heads: "auto", zones: "auto", pipes: "edited" } }));
      const { result } = await setup(planned(), { savePipes });
      act(() => result.current.selectZone(2));

      act(() => result.current.move(1, [500_020, 300_003]));
      await settle(400);
      expect(result.current.saveFailed).toBe(true);
      act(() => result.current.move(1, [500_021, 300_003]));
      await settle(400);

      expect(result.current.saveFailed).toBe(false);
    });
  });

  describe("when the layers come from elsewhere", () => {
    it("takes their pipes, and drops a change still waiting", async () => {
      const { result, rerender, api } = await setup();
      act(() => result.current.selectZone(2));
      act(() => result.current.move(1, [500_020, 300_003]));

      rerender({ plan: planned(laid({ pipes: [samplePipes()[0]], pipesOutdated: true })) });
      await settle(400);

      expect(result.current.networks).toHaveLength(1);
      expect(result.current.zone).toBeNull();
      expect(api.savePipes).not.toHaveBeenCalled();
    });

    it("drops a change still waiting once the plan cannot be edited, as the server would refuse it", async () => {
      const { result, rerender, api } = await setup();
      act(() => result.current.selectZone(2));
      act(() => result.current.move(1, [500_020, 300_003]));

      rerender({ plan: planned(laid({ stale: true })) });
      await settle(400);

      expect(api.savePipes).not.toHaveBeenCalled();
      expect(result.current.networks[1]).toEqual(samplePipes()[1]);
    });
  });

  it("sends a change still waiting when the editor is left", async () => {
    const { result, unmount, api } = await setup();
    act(() => result.current.selectZone(2));
    act(() => result.current.move(1, [500_020, 300_003]));

    unmount();

    expect(api.savePipes).toHaveBeenCalledOnce();
  });
});
