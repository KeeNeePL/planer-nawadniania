import { act, renderHook } from "@testing-library/react";
import { describe, expect, it, vi } from "vitest";
import { ApiError } from "../api/client";
import type { Plan, PlanLayers } from "../api/types";
import { fakeApi } from "../testing/api";
import { sampleLayers, samplePlan } from "../testing/plans";
import { useZoneEditor } from "./useZoneEditor";

const supply = { mode: "known", flowLpm: 35, pressureBar: 2.5, shortfall: null } as const;
const planned = (layers: PlanLayers = sampleLayers()): Plan => samplePlan({ step: "plan", supply, layers });

function setup(plan: Plan = planned(), apiOverrides: Parameters<typeof fakeApi>[0] = {}, solving = false) {
  const onLayers = vi.fn();
  const api = fakeApi(apiOverrides);
  const hook = renderHook((props: { plan: Plan }) => useZoneEditor(props.plan, api, solving, onLayers), {
    initialProps: { plan },
  });
  return { api, onLayers, ...hook };
}

describe("useZoneEditor", () => {
  it("picks a head, and lets it go when picked again", () => {
    const { result } = setup();

    act(() => result.current.toggle("h1"));
    expect([...result.current.selected]).toEqual(["h1"]);
    act(() => result.current.toggle("h1"));
    expect([...result.current.selected]).toEqual([]);
  });

  it("picks several heads at once, on top of those already picked", () => {
    const { result } = setup();

    act(() => result.current.toggle("h1"));
    act(() => result.current.pick(["h1", "h2"]));

    expect([...result.current.selected]).toEqual(["h1", "h2"]);
  });

  it("sends the zones whole with the picked heads given to one, and reports the answer", async () => {
    const { result, api, onLayers } = setup();
    act(() => result.current.toggle("h1"));

    await act(async () => result.current.assign(2));

    expect(api.saveZones).toHaveBeenCalledWith("p1", [[], ["h2", "h1"]]);
    expect(onLayers).toHaveBeenCalledOnce();
    expect(onLayers.mock.calls[0][0].states.zones).toBe("edited");
  });

  it("lets the heads go once they are given", async () => {
    const { result } = setup();
    act(() => result.current.toggle("h1"));

    await act(async () => result.current.assign(2));

    expect(result.current.selected.size).toBe(0);
  });

  it("adds a zone with the picked heads, or empty when none are picked", async () => {
    const { result, api } = setup();

    await act(async () => result.current.add());
    expect(api.saveZones).toHaveBeenLastCalledWith("p1", [["h1"], ["h2"], []]);

    act(() => result.current.toggle("h2"));
    await act(async () => result.current.add());
    expect(api.saveZones).toHaveBeenLastCalledWith("p1", [["h1"], [], ["h2"]]);
  });

  it("deletes a zone, which leaves its heads in none", async () => {
    const { result, api } = setup();

    await act(async () => result.current.remove(1));

    expect(api.saveZones).toHaveBeenCalledWith("p1", [["h2"]]);
  });

  it("derives the zones again", async () => {
    const { result, api, onLayers } = setup();

    await act(async () => result.current.deriveAgain());

    expect(api.deriveZones).toHaveBeenCalledWith("p1");
    expect(onLayers).toHaveBeenCalledOnce();
  });

  it("keeps the heads picked and says so when a change could not be saved", async () => {
    const { result, onLayers } = setup(planned(), { saveZones: vi.fn(async () => Promise.reject(new ApiError("offline"))) });
    act(() => result.current.toggle("h1"));

    await act(async () => result.current.assign(2));

    expect(result.current.failed).toBe(true);
    expect([...result.current.selected]).toEqual(["h1"]);
    expect(onLayers).not.toHaveBeenCalled();
  });

  it("waits for the answer to a change before sending another", async () => {
    let answer: (layers: PlanLayers) => void = () => {};
    const saveZones = vi.fn(() => new Promise<PlanLayers>((resolve) => (answer = resolve)));
    const { result } = setup(planned(), { saveZones });

    act(() => result.current.add());
    expect(result.current.busy).toBe(true);
    act(() => result.current.add());
    expect(saveZones).toHaveBeenCalledOnce();

    await act(async () => answer(sampleLayers()));
    expect(result.current.busy).toBe(false);
  });

  it("cannot be edited on a stale plan, or while a solve runs", () => {
    expect(setup(planned(sampleLayers({ stale: true }))).result.current.editable).toBe(false);
    expect(setup(planned(), {}, true).result.current.editable).toBe(false);
    expect(setup(samplePlan()).result.current.editable).toBe(false);
  });

  it("sends nothing when it cannot be edited", async () => {
    const { result, api } = setup(planned(sampleLayers({ stale: true })));

    await act(async () => result.current.add());

    expect(api.saveZones).not.toHaveBeenCalled();
  });

  it("lets go of a head that is no longer in the plan", () => {
    const { result, rerender } = setup();
    act(() => result.current.toggle("h2"));

    const layers = sampleLayers();
    rerender({ plan: planned({ ...layers, heads: layers.heads.slice(0, 1) }) });

    expect(result.current.selected.size).toBe(0);
  });
});
