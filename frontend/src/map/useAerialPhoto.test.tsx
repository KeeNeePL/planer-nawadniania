import { renderHook, waitFor } from "@testing-library/react";
import { describe, expect, it, vi } from "vitest";
import { ApiError, type PlannerApi } from "../api/client";
import type { AerialSnapshot } from "../api/types";
import { foundAerial, samplePlan } from "../testing/plans";
import { aerialCaption } from "./AerialLayer";
import { useAerialPhoto } from "./useAerialPhoto";

function apiAnswering(answer: () => Promise<AerialSnapshot>) {
  return {
    getAerialPhoto: vi.fn(answer),
    aerialPhotoUrl: (id: string, at: string) => `/${id}.jpg?v=${at}`,
  } as unknown as PlannerApi;
}

describe("useAerialPhoto", () => {
  it("reads the stored snapshot once the stage is done", async () => {
    const api = apiAnswering(async () => foundAerial);

    const { result } = renderHook(() => useAerialPhoto(samplePlan(), api));

    await waitFor(() => expect(result.current).not.toBeNull());
    expect(result.current).toEqual({
      url: "/p1.jpg?v=2026-10-07T09:00:00Z",
      bounds: [
        [50.0, 17.0],
        [50.001, 17.002],
      ],
      retrievedAt: "2026-10-07T09:00:00Z",
    });
  });

  it("shows nothing for a plan with no stored snapshot, without complaint", async () => {
    const api = apiAnswering(async () => {
      throw new ApiError("aerial_photo_not_found");
    });

    const { result } = renderHook(() => useAerialPhoto(samplePlan(), api));

    await waitFor(() => expect(api.getAerialPhoto).toHaveBeenCalled());
    expect(result.current).toBeNull();
  });
});

describe("aerialCaption", () => {
  it("names the day the photo was taken", () => {
    expect(aerialCaption("2026-10-07T09:00:00Z")).toBe("Zdjęcie pobrane 7 października 2026");
  });
});
