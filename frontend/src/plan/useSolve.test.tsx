import { act, renderHook } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import type { SolveJob } from "../api/types";
import { fakeApi } from "../testing/api";
import { sampleJob, sampleLayers, sampleLayout, samplePlan } from "../testing/plans";
import { POLL_MS, useSolve } from "./useSolve";

beforeEach(() => vi.useFakeTimers());
afterEach(() => vi.useRealTimers());

const plan = samplePlan({ step: "plan" });

// Lets the promises the hook is waiting on settle, then moves the clock on.
async function tick(ms = POLL_MS) {
  await act(async () => {
    await vi.advanceTimersByTimeAsync(ms);
  });
}

function setup(answers: SolveJob[], overrides: Parameters<typeof fakeApi>[0] = {}) {
  const queue = [...answers];
  const onLayers = vi.fn();
  const api = fakeApi({
    startSolve: vi.fn(async () => sampleJob()),
    getSolve: vi.fn(async () => queue.shift() ?? answers[answers.length - 1]),
    getPlan: vi.fn(async () => samplePlan({ layers: sampleLayers() })),
    ...overrides,
  });
  const hook = renderHook(() => useSolve(plan, api, onLayers));
  return { api, onLayers, ...hook };
}

async function started(result: { current: ReturnType<typeof useSolve> }) {
  await act(async () => {
    result.current.start();
  });
}

describe("useSolve", () => {
  it("polls the job until it ends, leaving the plan's layers alone meanwhile", async () => {
    const { result, api, onLayers } = setup([sampleJob(), sampleJob()]);
    await started(result);

    await tick();
    await tick();

    expect(api.getSolve).toHaveBeenCalledTimes(2);
    expect(api.getSolve).toHaveBeenCalledWith("j1");
    expect(result.current.phase).toBe("running");
    expect(result.current.running).toBe(true);
    expect(onLayers).not.toHaveBeenCalled();
  });

  it("reads the plan back when the solve finishes with its layout", async () => {
    const { result, api, onLayers } = setup([sampleJob(), sampleJob({ state: "finished", best: sampleLayout() })]);
    await started(result);

    await tick();
    await tick();

    expect(api.getPlan).toHaveBeenCalledWith("p1");
    expect(onLayers).toHaveBeenCalledExactlyOnceWith(sampleLayers());
    expect(result.current.phase).toBe("idle");
  });

  it("fails, with the plan as it was, when the solve found nothing", async () => {
    const { result, onLayers } = setup([sampleJob({ state: "failed", error: "no_layout" })]);
    await started(result);

    await tick();

    expect(result.current.phase).toBe("failed");
    expect(onLayers).not.toHaveBeenCalled();
  });
});
