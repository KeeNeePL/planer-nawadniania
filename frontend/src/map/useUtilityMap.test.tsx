import { renderHook, waitFor } from "@testing-library/react";
import { describe, expect, it, vi } from "vitest";
import { ApiError, type PlannerApi } from "../api/client";
import type { UtilitySnapshot } from "../api/types";
import { foundSnapshot, samplePlan } from "../testing/plans";
import { useUtilityMap } from "./useUtilityMap";

function apiAnswering(answer: () => Promise<UtilitySnapshot>) {
  return {
    getUtilityMap: vi.fn(answer),
    utilityLayerUrl: (id: string, type: string, at: string) => `/${id}/${type}.png?v=${at}`,
  } as unknown as PlannerApi;
}

describe("useUtilityMap", () => {
  it("reads the stored snapshot once the stage is done: one image per network over the bounds", async () => {
    const api = apiAnswering(async () => foundSnapshot);

    const { result } = renderHook(() => useUtilityMap(samplePlan(), api));

    await waitFor(() => expect(result.current.images).toHaveLength(2));
    expect(result.current.available).toBe(true);
    expect(result.current.bounds).toEqual([
      [50.0, 17.0],
      [50.001, 17.002],
    ]);
    expect(result.current.images[0]).toEqual({ type: "water", url: "/p1/water.png?v=2026-10-06T09:00:00Z" });
  });

  it("has no data when the snapshot cannot be read", async () => {
    const api = apiAnswering(async () => {
      throw new ApiError("utility_map_not_found");
    });

    const { result } = renderHook(() => useUtilityMap(samplePlan(), api));

    await waitFor(() => expect(result.current.available).toBe(false));
  });
});
