import { useEffect, useState } from "react";
import { ApiError, type PlannerApi } from "./api/client";
import type { Acceptance, Plan, PlanLayers, Supply } from "./api/types";
import { afterPlanChange } from "./plan/acceptance";
import type { GardenDraft } from "./plan/gardenEditor";
import { afterGardenOrSupplyChange } from "./plan/layerStates";
import { useAerialStage, useBuildingStage, useUtilityStage, type Stage } from "./plan/useLookupStages";
import { MojeOgrody } from "./start/MojeOgrody";
import { Workspace } from "./Workspace";

// The URL says what is open, so reloading the page comes back to it: the list of gardens (#/),
// a garden not yet started (#/new), or a saved plan (#/plan/<id>).
type Route = { kind: "list" } | { kind: "new" } | { kind: "plan"; id: string };

function routeInUrl(): Route {
  const hash = window.location.hash;
  const match = /^#\/plan\/([\w-]+)$/.exec(hash);
  if (match) return { kind: "plan", id: match[1] };
  return hash === "#/new" ? { kind: "new" } : { kind: "list" };
}

type Opening = { state: "loading" } | { state: "missing" } | { state: "failed" };

export function App({ api }: { api: PlannerApi }) {
  const [route, setRoute] = useState(routeInUrl);
  const planId = route.kind === "plan" ? route.id : null;
  const [plan, setPlan] = useState<Plan | null>(null);
  const [opening, setOpening] = useState<Opening | null>(null);
  // How many address lookups this page has made: a new one restarts the plan's stages.
  const [lookups, setLookups] = useState(0);

  useEffect(() => {
    const follow = () => setRoute(routeInUrl());
    window.addEventListener("hashchange", follow);
    return () => window.removeEventListener("hashchange", follow);
  }, []);

  useEffect(() => {
    if (planId === null) {
      setPlan(null);
      setOpening(null);
      return;
    }
    if (plan?.id === planId) return;
    let current = true;
    setOpening({ state: "loading" });
    api.getPlan(planId).then(
      (opened) => {
        if (!current) return;
        setPlan(opened);
        setOpening(null);
      },
      (error: unknown) => {
        if (!current) return;
        const missing = error instanceof ApiError && error.code === "plan_not_found";
        setOpening({ state: missing ? "missing" : "failed" });
      },
    );
    return () => {
      current = false;
    };
  }, [api, planId, plan?.id]);

  function showPlan(next: Plan) {
    setPlan(next);
    if (next.id !== planId) {
      window.history.replaceState(null, "", `#/plan/${next.id}`);
      setRoute({ kind: "plan", id: next.id });
    }
  }

  function showLookup(next: Plan) {
    setLookups((count) => count + 1);
    showPlan(next);
  }

  // The Ogród step changed the garden: the plan shown keeps up, so what depends on it (the
  // warning before a new address) sees the same garden. A layout solved before is stale from now on.
  function showGarden(draft: GardenDraft) {
    setPlan(
      (current) =>
        current && {
          ...current,
          garden: { ...current.garden, ...draft },
          layers: afterGardenOrSupplyChange(current.layers),
          acceptance: afterPlanChange(current.acceptance),
        },
    );
  }

  // The Zasilanie step saved the supply: only that part of the plan changes, and a layout solved before goes stale.
  function showSupply(supply: Supply) {
    setPlan(
      (current) =>
        current && { ...current, supply, layers: afterGardenOrSupplyChange(current.layers), acceptance: afterPlanChange(current.acceptance) },
    );
  }

  // A solve kept its layout in the plan, or a layer was edited: a plan accepted before has a list that is out of date now.
  function showLayers(layers: PlanLayers | null) {
    setPlan((current) => current && { ...current, layers, acceptance: afterPlanChange(current.acceptance) });
  }

  // The plan was accepted: the list is as current as the plan.
  function showAcceptance(acceptance: Acceptance) {
    setPlan((current) => current && { ...current, acceptance });
  }

  // A stage that ends takes only its own part of the answer: the other may have ended since.
  function showStage(stage: Stage, updated: Plan) {
    setPlan((current) => {
      if (current?.id !== updated.id) return current;
      if (stage === "utility" || stage === "aerial") return { ...current, stages: { ...current.stages, [stage]: "done" } };
      return {
        ...current,
        garden: updated.garden,
        importNotice: updated.importNotice,
        stages: { ...current.stages, buildings: "done" },
      };
    });
  }

  useBuildingStage(plan, api, lookups, showStage);
  useUtilityStage(plan, api, lookups, showStage);
  useAerialStage(plan, api, lookups, showStage);

  if (route.kind === "list") return <MojeOgrody api={api} />;
  if (opening !== null) {
    return (
      <main className="start">
        {opening.state === "loading" && <p>Wczytujemy ogród…</p>}
        {opening.state === "missing" && <p>Nie znaleźliśmy tego ogrodu.</p>}
        {opening.state === "failed" && <p>Brak połączenia z planerem. Odśwież stronę, gdy będzie uruchomiony.</p>}
        {opening.state !== "loading" && (
          <a className="btn btn--primary" href="#/">
            Moje ogrody
          </a>
        )}
      </main>
    );
  }
  return <Workspace plan={plan} api={api} onPlan={showLookup} onGarden={showGarden} onSupply={showSupply} onLayers={showLayers} onAccepted={showAcceptance} />;
}
