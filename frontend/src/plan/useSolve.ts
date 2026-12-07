import { useEffect, useRef, useState } from "react";
import { ApiError, type PlannerApi } from "../api/client";
import type { Plan, PlanLayers, SolveJob } from "../api/types";

// How often a running solve is asked whether it has ended.
export const POLL_MS = 1000;

// "starting" until the server has taken the job, "finishing" while the plan holding the solve's one layout is read back.
type SolvePhase = "idle" | "starting" | "running" | "finishing" | "failed";

export interface Solve {
  phase: SolvePhase;
  // A solve is under way: editing and the step rail are locked.
  running: boolean;
  // Why the last solve did not happen or found nothing: an API code or the job's error.
  failure: string | null;
  start: () => void;
  // Abandons the solve; the plan keeps the layout it had.
  cancel: () => void;
}

// A solve of the plan, run by the server and followed by polling until it ends. The one layout it
// ends with is kept by the server in the plan, so the plan is read back and its layers go to
// `onLayers`. Leaving the workspace, or closing the page, abandons a solve still running.
export function useSolve(plan: Plan | null, api: PlannerApi, onLayers: (layers: PlanLayers | null) => void): Solve {
  const [phase, setPhase] = useState<SolvePhase>("idle");
  const [failure, setFailure] = useState<string | null>(null);

  const job = useRef<SolveJob | null>(null);
  const timer = useRef<ReturnType<typeof setTimeout> | undefined>(undefined);
  // Bumped whenever the solve changes hands, so that answers to earlier calls are ignored.
  const epoch = useRef(0);
  const latest = useRef({ plan, api, onLayers });
  latest.current = { plan, api, onLayers };

  function fail(code: string) {
    job.current = null;
    setFailure(code);
    setPhase("failed");
  }

  function schedule(mine: number) {
    timer.current = setTimeout(() => poll(mine), POLL_MS);
  }

  function poll(mine: number) {
    const current = job.current;
    if (current === null || mine !== epoch.current) return;
    latest.current.api.getSolve(current.id).then(
      (next) => {
        if (mine !== epoch.current) return;
        if (next.state === "running") schedule(mine);
        else ended(next);
      },
      (error: unknown) => {
        if (mine !== epoch.current) return;
        if (error instanceof ApiError && error.code === "job_not_found") fail(error.code);
        else schedule(mine);
      },
    );
  }

  // The server ended the job: a finished one has kept its layout in the plan, which is read back.
  function ended(done: SolveJob) {
    epoch.current++;
    job.current = null;
    if (done.state === "failed") return fail(done.error ?? "planner_failed");
    const { api: current, plan: opened, onLayers: report } = latest.current;
    if (done.state !== "finished" || opened === null) {
      setPhase("idle");
      return;
    }
    setPhase("finishing");
    current.getPlan(opened.id).then(
      (read) => {
        report(read.layers);
        setPhase("idle");
      },
      () => fail("offline"),
    );
  }

  function start() {
    const { api: current, plan: opened } = latest.current;
    if (opened === null || phase === "starting" || phase === "running" || phase === "finishing") return;
    const mine = ++epoch.current;
    setFailure(null);
    setPhase("starting");
    current.startSolve(opened.id).then(
      (started) => {
        if (mine !== epoch.current) {
          // Left before the server answered: nobody is watching this job.
          void latest.current.api.cancelSolve(started.id).catch(() => {});
          return;
        }
        job.current = started;
        setPhase("running");
        schedule(mine);
      },
      (error: unknown) => {
        if (mine !== epoch.current) return;
        fail(error instanceof ApiError ? error.code : "unknown");
      },
    );
  }

  function abandon() {
    const current = job.current;
    if (current === null) return;
    epoch.current++;
    clearTimeout(timer.current);
    job.current = null;
    void latest.current.api.cancelSolve(current.id).catch(() => {});
  }

  function cancel() {
    if (job.current === null) return;
    abandon();
    setPhase("idle");
  }

  useEffect(() => {
    window.addEventListener("pagehide", abandon);
    return () => {
      window.removeEventListener("pagehide", abandon);
      epoch.current++;
      clearTimeout(timer.current);
      abandon();
    };
  }, []);

  return {
    phase,
    running: phase === "starting" || phase === "running" || phase === "finishing",
    failure,
    start,
    cancel,
  };
}
