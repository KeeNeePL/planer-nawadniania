import { act, renderHook } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { ApiError } from "../api/client";
import type { Plan } from "../api/types";
import { fakeApi } from "../testing/api";
import { drawnBed, importedHouse, samplePlan } from "../testing/plans";
import { useGardenEditor } from "./useGardenEditor";

beforeEach(() => vi.useFakeTimers());
afterEach(() => vi.useRealTimers());

async function settle(ms = 0) {
  await act(async () => {
    await vi.advanceTimersByTimeAsync(ms);
  });
}

function setup(plan: Plan = samplePlan({ step: "ogrod" }), apiOverrides: Parameters<typeof fakeApi>[0] = {}) {
  const onGarden = vi.fn();
  const api = fakeApi(apiOverrides);
  const hook = renderHook((props: { plan: Plan }) => useGardenEditor(props.plan, api, onGarden), { initialProps: { plan } });
  return { api, onGarden, ...hook };
}

describe("useGardenEditor", () => {
  it("reports a change at once and sends the whole garden after a pause, the last state only", async () => {
    const { result, api, onGarden } = setup();

    act(() => result.current.dispatch({ type: "category", id: importedHouse.id, category: "bed" }));
    act(() => result.current.dispatch({ type: "category", id: importedHouse.id, category: "hardscape" }));

    expect(onGarden).toHaveBeenCalledTimes(2);
    expect(api.saveGarden).not.toHaveBeenCalled();
    await settle(400);
    expect(api.saveGarden).toHaveBeenCalledExactlyOnceWith("p1", {
      shapes: [{ ...importedHouse, category: "hardscape" }],
      source: null,
    });
  });

  it("shows the issues and the lawn the server found", async () => {
    const found = { issues: [{ kind: "no_lawn", shapeId: null, blocking: true, text: "Nie zostaje żaden trawnik." }], lawnAreaM2: 0 };
    const { result } = setup(undefined, { saveGarden: vi.fn(async () => found) });

    act(() => result.current.dispatch({ type: "remove", id: importedHouse.id }));
    await settle(400);

    expect(result.current.issues).toEqual(found.issues);
    expect(result.current.lawnAreaM2).toBe(0);
  });

  it("says when a change could not be saved, and tries again with the next", async () => {
    const saveGarden = vi.fn().mockRejectedValueOnce(new ApiError("offline")).mockResolvedValue({ issues: [], lawnAreaM2: 90 });
    const { result } = setup(undefined, { saveGarden });

    act(() => result.current.dispatch({ type: "remove", id: importedHouse.id }));
    await settle(400);
    expect(result.current.saveFailed).toBe(true);
    act(() => result.current.dispatch({ type: "undo" }));
    await settle(400);

    expect(result.current.saveFailed).toBe(false);
    expect(result.current.lawnAreaM2).toBe(90);
  });

  it("takes a garden that did not come from the editor, a new address say, and forgets its history", async () => {
    const { result, rerender, api } = setup();
    act(() => result.current.dispatch({ type: "remove", id: importedHouse.id }));
    await settle(400);

    const garden = { ...samplePlan().garden, shapes: [drawnBed] };
    rerender({ plan: samplePlan({ garden, lawnAreaM2: 50 }) });
    await settle(400);

    expect(result.current.state.garden.shapes).toEqual([drawnBed]);
    expect(result.current.state.past).toEqual([]);
    expect(result.current.lawnAreaM2).toBe(50);
    expect(api.saveGarden).toHaveBeenCalledOnce();
  });

  it("sends a change still waiting when the editor is left", async () => {
    const { result, unmount, api } = setup();
    act(() => result.current.dispatch({ type: "remove", id: importedHouse.id }));

    unmount();

    expect(api.saveGarden).toHaveBeenCalledExactlyOnceWith("p1", { shapes: [], source: null });
  });
});
