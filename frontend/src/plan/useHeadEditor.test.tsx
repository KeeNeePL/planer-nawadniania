import { act, renderHook } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { ApiError } from "../api/client";
import type { Plan, PlanLayers } from "../api/types";
import { fakeApi } from "../testing/api";
import { sampleLayers, sampleNewHead, samplePlan } from "../testing/plans";
import { useHeadEditor } from "./useHeadEditor";

beforeEach(() => vi.useFakeTimers());
afterEach(() => vi.useRealTimers());

const supply = { mode: "known", flowLpm: 35, pressureBar: 2.5, shortfall: null } as const;
const planned = (layers: PlanLayers = sampleLayers()): Plan => samplePlan({ step: "plan", supply, layers });

async function settle(ms = 0) {
  await act(async () => {
    await vi.advanceTimersByTimeAsync(ms);
  });
}

async function setup(plan: Plan = planned(), apiOverrides: Parameters<typeof fakeApi>[0] = {}, solving = false) {
  const onLayers = vi.fn();
  const api = fakeApi(apiOverrides);
  const hook = renderHook(
    (props: { plan: Plan; solving: boolean }) => useHeadEditor(props.plan, api, solving && props.solving, onLayers),
    { initialProps: { plan, solving } },
  );
  await settle();
  return { api, onLayers, ...hook };
}

describe("useHeadEditor", () => {
  it("shows the heads of the plan's layers", async () => {
    const { result } = await setup();

    expect(result.current.heads.map((head) => head.id)).toEqual(["h1", "h2"]);
    expect(result.current.editable).toBe(true);
  });

  it("asks the server for the nozzles the supply can run", async () => {
    const { result, api } = await setup();

    expect(api.listNozzles).toHaveBeenCalledWith("p1");
    expect(result.current.nozzles.length).toBeGreaterThan(0);
  });

  it("asks again when the supply changes", async () => {
    const { rerender, api } = await setup();

    rerender({ plan: { ...planned(), supply: { ...supply, flowLpm: 20 } }, solving: false });
    await settle();

    expect(api.listNozzles).toHaveBeenCalledTimes(2);
  });

  it("shows a change at once and saves it after a pause, whole", async () => {
    const { result, api } = await setup();

    act(() => result.current.move("h1", [500_005, 300_005]));

    expect(result.current.heads[0]).toMatchObject({ x: 500_005, y: 300_005 });
    expect(api.saveLayers).not.toHaveBeenCalled();
    await settle(400);
    expect(api.saveLayers).toHaveBeenCalledOnce();
    const [planId, sent] = vi.mocked(api.saveLayers).mock.calls[0];
    expect(planId).toBe("p1");
    expect(sent).toHaveLength(2);
    expect(sent[0]).toEqual({
      id: "h1",
      x: 500_005,
      y: 300_005,
      nozzleId: "MP1000",
      pressureBar: 2.8,
      orientationDeg: 45,
      arcDeg: 90,
      throwM: 4,
    });
  });

  it("sends only the last of several quick changes", async () => {
    const { result, api } = await setup();

    act(() => result.current.move("h1", [500_005, 300_005]));
    await settle(200);
    act(() => result.current.move("h1", [500_006, 300_006]));
    await settle(400);

    expect(api.saveLayers).toHaveBeenCalledOnce();
    expect(vi.mocked(api.saveLayers).mock.calls[0][1][0]).toMatchObject({ x: 500_006 });
  });

  it("hands the server's answer on as the plan's layers", async () => {
    const answer = sampleLayers({ states: { heads: "edited", zones: "auto", pipes: "auto" }, dryAreaM2: 3 });
    const { result, onLayers } = await setup(planned(), { saveLayers: vi.fn(async () => answer) });

    act(() => result.current.move("h1", [500_005, 300_005]));
    await settle(400);

    expect(onLayers).toHaveBeenCalledExactlyOnceWith(answer);
  });

  it("takes what the heads throw from the server's answer", async () => {
    const answer = sampleLayers();
    answer.heads = answer.heads.map((head) => (head.id === "h1" ? { ...head, x: 500_005, y: 300_005, throwM: 3.9 } : head));
    const { result } = await setup(planned(), { saveLayers: vi.fn(async () => answer) });

    act(() => result.current.move("h1", [500_005, 300_005]));
    await settle(400);

    expect(result.current.heads[0].throwM).toBe(3.9);
  });

  it("keeps a change made while the last was being saved", async () => {
    let answer: (layers: PlanLayers) => void = () => {};
    const saveLayers = vi.fn(() => new Promise<PlanLayers>((resolve) => (answer = resolve)));
    const { result } = await setup(planned(), { saveLayers });

    act(() => result.current.move("h1", [500_005, 300_005]));
    await settle(400);
    act(() => result.current.move("h1", [500_009, 300_009]));
    await act(async () => answer(sampleLayers()));

    expect(result.current.heads[0]).toMatchObject({ x: 500_009, y: 300_009 });
  });

  it("says when a change could not be saved, and tries again with the next", async () => {
    const saveLayers = vi.fn().mockRejectedValueOnce(new ApiError("offline")).mockResolvedValue(sampleLayers());
    const { result } = await setup(planned(), { saveLayers });

    act(() => result.current.move("h1", [500_005, 300_005]));
    await settle(400);
    expect(result.current.saveFailed).toBe(true);
    act(() => result.current.move("h1", [500_006, 300_006]));
    await settle(400);

    expect(result.current.saveFailed).toBe(false);
    expect(saveLayers).toHaveBeenCalledTimes(2);
  });

  it("turns, opens, swaps and removes heads", async () => {
    const { result, api } = await setup();
    const [adjustable, fixed] = result.current.nozzles;

    act(() => result.current.turn("h1", 120));
    act(() => result.current.open("h1", adjustable, { arcDeg: 180 }));
    act(() => result.current.swap("h2", fixed));
    act(() => result.current.remove("h2"));
    await settle(400);

    const sent = vi.mocked(api.saveLayers).mock.calls[0][1];
    expect(sent).toEqual([expect.objectContaining({ id: "h1", orientationDeg: 120, arcDeg: 180 })]);
  });

  describe("adding a head", () => {
    it("adds what the server says a click there would add, with an id of its own, and selects it", async () => {
      const { result, api } = await setup(planned(), {
        newHead: vi.fn(async () => sampleNewHead({ x: 500_010, y: 300_010 })),
      });

      act(() => result.current.setAdding(true));
      expect(result.current.adding).toBe(true);
      await act(async () => result.current.add([500_010, 300_010]));
      await settle(400);

      expect(api.newHead).toHaveBeenCalledExactlyOnceWith("p1", { x: 500_010, y: 300_010 });
      expect(result.current.heads.map((head) => head.id)).toEqual(["h1", "h2", "h3"]);
      expect(result.current.selectedId).toBe("h3");
      expect(result.current.adding).toBe(false);
      expect(vi.mocked(api.saveLayers).mock.calls[0][1]).toHaveLength(3);
    });

    it("keeps the head to add when the server cannot say", async () => {
      const { result } = await setup(planned(), { newHead: vi.fn().mockRejectedValue(new ApiError("nozzle_missing")) });

      await act(async () => result.current.add([500_010, 300_010]));

      expect(result.current.heads).toHaveLength(2);
      expect(result.current.saveFailed).toBe(true);
    });
  });

  describe("selecting", () => {
    it("selects a head and lets go of it", async () => {
      const { result } = await setup();

      act(() => result.current.select("h2"));
      expect(result.current.selectedId).toBe("h2");
      act(() => result.current.select(null));

      expect(result.current.selectedId).toBeNull();
    });

    it("lets go of a head that is deleted", async () => {
      const { result } = await setup();
      act(() => result.current.select("h2"));

      act(() => result.current.remove("h2"));

      expect(result.current.selectedId).toBeNull();
    });
  });

  describe("when it cannot be edited", () => {
    it("does not change a stale plan", async () => {
      const { result, api } = await setup(planned(sampleLayers({ stale: true })));

      expect(result.current.editable).toBe(false);
      act(() => result.current.move("h1", [1, 1]));
      await settle(400);

      expect(result.current.heads[0].x).toBe(500_002);
      expect(api.saveLayers).not.toHaveBeenCalled();
    });

    it("does not change the plan while a solve runs", async () => {
      const { result, api } = await setup(planned(), {}, true);

      act(() => result.current.remove("h1"));
      await settle(400);

      expect(result.current.editable).toBe(false);
      expect(result.current.heads).toHaveLength(2);
      expect(api.saveLayers).not.toHaveBeenCalled();
    });

    it("drops a change still waiting for its pause when a solve starts, and shows the plan's heads again", async () => {
      const { result, rerender, api } = await setup(planned(), {}, true);
      rerender({ plan: planned(), solving: false });
      act(() => result.current.move("h1", [500_005, 300_005]));
      expect(result.current.heads[0].x).toBe(500_005);

      rerender({ plan: planned(), solving: true });
      await settle(400);

      expect(api.saveLayers).not.toHaveBeenCalled();
      expect(result.current.heads[0].x).toBe(500_002);
      expect(result.current.saveFailed).toBe(false);
    });

    it("does not add a head", async () => {
      const { result, api } = await setup(planned(sampleLayers({ stale: true })));

      act(() => result.current.setAdding(true));
      await act(async () => result.current.add([500_010, 300_010]));

      expect(result.current.adding).toBe(false);
      expect(api.newHead).not.toHaveBeenCalled();
    });

    it("has no heads before a plan", async () => {
      const { result } = await setup(samplePlan());

      expect(result.current.heads).toEqual([]);
      expect(result.current.editable).toBe(false);
    });
  });

  it("takes the heads of layers that came from elsewhere, as a new solve leaves them", async () => {
    const { result, rerender } = await setup();
    act(() => result.current.select("h1"));

    const solved = sampleLayers();
    solved.heads = [{ ...solved.heads[0], id: "h7" }];
    rerender({ plan: planned(solved), solving: false });
    await settle();

    expect(result.current.heads.map((head) => head.id)).toEqual(["h7"]);
    expect(result.current.selectedId).toBeNull();
  });

  it("sends a change still waiting when the editor is left", async () => {
    const { result, api, unmount } = await setup();
    act(() => result.current.move("h1", [500_005, 300_005]));

    unmount();

    expect(api.saveLayers).toHaveBeenCalledOnce();
  });
});
