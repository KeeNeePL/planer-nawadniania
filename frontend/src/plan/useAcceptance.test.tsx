import { act, renderHook } from "@testing-library/react";
import { describe, expect, it, vi } from "vitest";
import { ApiError } from "../api/client";
import type { PlanWarning } from "../api/types";
import { fakeApi } from "../testing/api";
import { sampleAcceptance, sampleLayers, samplePlan } from "../testing/plans";
import { useAcceptance } from "./useAcceptance";

const plan = samplePlan({ step: "plan", layers: sampleLayers() });
const worry: PlanWarning = { kind: "dry_lawn", text: "12 m² trawnika zostanie suche." };

function setup(warnings: PlanWarning[], overrides: Parameters<typeof fakeApi>[0] = {}) {
  const onAccepted = vi.fn();
  const api = fakeApi({
    getWarnings: vi.fn(async () => warnings),
    acceptPlan: vi.fn(async () => sampleAcceptance()),
    ...overrides,
  });
  const hook = renderHook(() => useAcceptance(plan, api, onAccepted));
  return { api, onAccepted, ...hook };
}

async function requested(result: { current: ReturnType<typeof useAcceptance> }, then = () => {}) {
  await act(async () => {
    result.current.request(then);
  });
}

describe("useAcceptance", () => {
  it("accepts at once when there is nothing to check", async () => {
    const then = vi.fn();
    const { result, api, onAccepted } = setup([]);

    await requested(result, then);

    expect(api.getWarnings).toHaveBeenCalledExactlyOnceWith("p1");
    expect(api.acceptPlan).toHaveBeenCalledExactlyOnceWith("p1");
    expect(onAccepted).toHaveBeenCalledExactlyOnceWith(sampleAcceptance());
    expect(then).toHaveBeenCalledOnce();
    expect(result.current.warnings).toBeNull();
  });

  it("asks first when there are warnings, accepting nothing yet", async () => {
    const then = vi.fn();
    const { result, api } = setup([worry]);

    await requested(result, then);

    expect(result.current.warnings).toEqual([worry]);
    expect(api.acceptPlan).not.toHaveBeenCalled();
    expect(then).not.toHaveBeenCalled();
  });

  it("does not go on when accepting fails, and says why", async () => {
    const then = vi.fn();
    const { result } = setup([], { acceptPlan: vi.fn(async () => Promise.reject(new ApiError("solve_running"))) });

    await requested(result, then);

    expect(then).not.toHaveBeenCalled();
    expect(result.current.failure).toBe("solve_running");
    expect(result.current.busy).toBe(false);
  });
});
