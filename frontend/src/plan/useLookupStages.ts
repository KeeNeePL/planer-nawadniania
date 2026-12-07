import { useEffect, useRef } from "react";
import type { PlannerApi } from "../api/client";
import type { Plan, StageState } from "../api/types";

export type Stage = "buildings" | "utility" | "aerial";

// Runs a lookup stage for a plan that still needs it: right after its parcel is found, and
// again when a plan whose stage never finished is reopened. Each lookup starts one run per
// stage; a run for a plan since replaced (``lookup`` counts the lookups made) is ignored here,
// and the server drops its result too. The stages run at the same time and end separately, so
// a stage reports only its own part of the plan.
function useLookupStage(
  stage: Stage,
  run: (api: PlannerApi, id: string) => Promise<Plan>,
  plan: Plan | null,
  api: PlannerApi,
  lookup: number,
  onStage: (stage: Stage, plan: Plan) => void,
) {
  const report = useRef(onStage);
  report.current = onStage;
  const planId = plan?.id;
  const state: StageState | undefined = plan?.stages[stage];

  useEffect(() => {
    if (planId === undefined || state !== "pending") return;
    let current = true;
    run(api, planId).then(
      (updated) => {
        if (current && updated.stages[stage] === "done") report.current(stage, updated);
      },
      () => {}, // the plan stays as it was; reopening it tries again
    );
    return () => {
      current = false;
    };
    // `run` is a fixed call per stage.
  }, [api, planId, state, lookup, stage]);
}

export function useBuildingStage(
  plan: Plan | null,
  api: PlannerApi,
  lookup: number,
  onStage: (stage: Stage, plan: Plan) => void,
) {
  useLookupStage("buildings", (a, id) => a.importBuildings(id), plan, api, lookup, onStage);
}

export function useUtilityStage(
  plan: Plan | null,
  api: PlannerApi,
  lookup: number,
  onStage: (stage: Stage, plan: Plan) => void,
) {
  useLookupStage("utility", (a, id) => a.snapshotUtilityMap(id), plan, api, lookup, onStage);
}

// The aerial photo has no status line: it swaps in quietly when it arrives.
export function useAerialStage(
  plan: Plan | null,
  api: PlannerApi,
  lookup: number,
  onStage: (stage: Stage, plan: Plan) => void,
) {
  useLookupStage("aerial", (a, id) => a.snapshotAerialPhoto(id), plan, api, lookup, onStage);
}
