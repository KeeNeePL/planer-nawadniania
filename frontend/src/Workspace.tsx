import { useEffect, useMemo, useState } from "react";
import type { PlannerApi } from "./api/client";
import type { Acceptance, Garden, Plan, PlanLayers, Step, Supply } from "./api/types";
import { MapView } from "./map/MapView";
import type { PipeDrawing } from "./map/PipeLayout";
import type { PlanDrawing } from "./map/PlanLayout";
import type { GardenDraft } from "./plan/gardenEditor";
import { whatBlocksPlanning } from "./plan/planReadiness";
import { useAcceptance } from "./plan/useAcceptance";
import { useGardenEditor } from "./plan/useGardenEditor";
import { useHeadEditor } from "./plan/useHeadEditor";
import { usePipeEditor } from "./plan/usePipeEditor";
import { usePersistedFlag } from "./plan/usePersistedFlag";
import { useSolve } from "./plan/useSolve";
import { useZoneEditor } from "./plan/useZoneEditor";
import type { PlanLayer } from "./plan/zones";
import { AcceptDialog } from "./steps/AcceptDialog";
import { Adres } from "./steps/Adres";
import { Ogrod } from "./steps/Ogrod";
import { PlanStep } from "./steps/Plan";
import { RuryStep } from "./steps/Rury";
import { SolvePanel } from "./steps/SolvePanel";
import { StepRail } from "./steps/StepRail";
import { Zakupy } from "./steps/Zakupy";
import { Zasilanie } from "./steps/Zasilanie";

interface Props {
  plan: Plan | null;
  api: PlannerApi;
  onPlan: (plan: Plan) => void;
  // The garden changed in the Ogród step; the app keeps the plan it shows in step.
  onGarden: (garden: GardenDraft) => void;
  // The Zasilanie step saved the supply; the app keeps the plan it shows in step.
  onSupply: (supply: Supply) => void;
  // A solve kept its layout in the plan; the app keeps the plan it shows in step.
  onLayers: (layers: PlanLayers | null) => void;
  // The plan was accepted; the app keeps the plan it shows in step.
  onAccepted: (acceptance: Acceptance) => void;
}

const ACCEPT_FAILURES: Record<string, string> = {
  solve_running: "Plan jest właśnie liczony. Spróbuj za chwilę.",
  no_layers: "Najpierw zaplanuj ogród w kroku Plan.",
  no_pipes: "Najpierw wyznacz rury w kroku Rury.",
  offline: "Brak połączenia z planerem. Sprawdź, czy jest uruchomiony.",
};

const NO_HEADS: ReadonlySet<string> = new Set();

// One map that stays on screen, with the step rail and the current step beside it.
// A reopened plan comes back on the step it was last on.
export function Workspace({ plan, api, onPlan, onGarden, onSupply, onLayers, onAccepted }: Props) {
  const [step, setStep] = useState<Step>(plan?.step ?? "adres");
  const editor = useGardenEditor(plan, api, onGarden);
  const solve = useSolve(plan, api, onLayers);
  const heads = useHeadEditor(plan, api, solve.running, onLayers);
  const zones = useZoneEditor(plan, api, solve.running, onLayers);
  const pipes = usePipeEditor(plan, api, solve.running, onLayers);
  const acceptance = useAcceptance(plan, api, onAccepted);
  // Display only, remembered by the browser: the lawn left dry and the lawn watered once, together.
  const [coverage, setCoverage] = usePersistedFlag("coverage", true);
  // Display only: the layer of the plan the Plan step shows, and the map with it.
  const [layer, setLayer] = useState<PlanLayer>("zraszacze");
  // Display only: the banner about imported buildings stays dismissed for a garden while the page is open.
  const [dismissedBanner, setDismissedBanner] = useState<string | null>(null);

  // A different plan, or a new address looked up, comes back on its own step.
  const planId = plan?.id;
  const address = plan?.address.matched;
  useEffect(() => {
    if (plan !== null) setStep(plan.step);
    // Only a plan being opened or looked up again moves the step, not every change to it.
  }, [planId, address]);

  const parcel = plan?.garden.parcel;
  const garden = useMemo<Garden | null>(
    () => (plan === null ? null : { ...plan.garden, shapes: editor.state.garden.shapes, source: editor.state.garden.source }),
    [parcel, editor.state.garden],
  );

  // The map shows the plan's own layout, greyed when stale; a solve in progress leaves it as it was.
  // Heads are coloured by zone while the Sekcje layer is open, and can be edited while the Zraszacze layer is.
  const onPlanStep = step === "plan";
  const onPipesStep = step === "rury";
  const onShoppingStep = step === "zakupy";
  const shown = useMemo<PlanDrawing | null>(
    () =>
      plan?.layers
        ? {
            layout: plan.layers,
            heads: heads.heads,
            stale: plan.layers.stale,
            byZone: onPipesStep || onShoppingStep || (onPlanStep && layer === "strefy"),
            coverage: coverage && !onPipesStep && !onShoppingStep,
            sprays: !onPipesStep,
            // The shopping list says what a head is made of, and the map says it on hovering one.
            parts: onShoppingStep,
            selectedId: onPlanStep && layer === "zraszacze" ? heads.selectedId : null,
            pickedIds: onPlanStep && layer === "strefy" ? zones.selected : NO_HEADS,
            // A head in no zone is counted on Sekcje, so it is not ringed on the heads.
            flaggedIds: new Set(
              onPipesStep
                ? plan.layers.pipeFindings.flatMap((finding) => (finding.headId === null ? [] : [finding.headId]))
                : onShoppingStep
                  ? []
                  : plan.layers.findings.filter((finding) => finding.kind !== "no_zone").map((finding) => finding.headId),
            ),
            editor: onPlanStep && layer === "zraszacze" ? heads : null,
            zoneEditor: onPlanStep && layer === "strefy" ? zones : null,
          }
        : null,
    [plan?.layers, heads, zones, onPlanStep, onPipesStep, onShoppingStep, layer, coverage],
  );
  // On the Rury step the pipes are drawn over the heads, and edited on the map.
  const pipeDrawing = useMemo<PipeDrawing | null>(
    () =>
      onPipesStep && plan?.layers
        ? { editor: pipes, heads: plan.layers.heads, zones: plan.layers.zones, source: plan.garden.source, stale: plan.layers.stale }
        : null,
    [onPipesStep, plan?.layers, plan?.garden.source, pipes],
  );

  function open(next: Step) {
    setStep(next);
    if (plan !== null) void api.saveStep(plan.id, next).catch(() => {});
  }

  // Zakupy is where an accepted plan's list is, so opening it accepts the plan, after the dialog when there is something to
  // check, unless it was accepted and has not changed since.
  function goTo(next: Step) {
    if (next === "zakupy" && plan !== null && (plan.acceptance === null || plan.acceptance.stale)) acceptance.request(() => open("zakupy"));
    else open(next);
  }

  return (
    <div className="workspace">
      <aside className="sidebar">
        <div className="sidebar__top">
          <a className="link" href="#/">
            ← Moje ogrody
          </a>
          <h2 className="garden-name">{plan?.name ?? "Nowy ogród"}</h2>
        </div>
        <StepRail
          current={step}
          plan={plan}
          garden={{ lawnAreaM2: editor.lawnAreaM2, issues: editor.issues }}
          solving={solve.running}
          onStep={goTo}
        />
        <div className="panel">
          {step === "adres" && (
            <Adres key={plan?.id ?? "new"} plan={plan} api={api} onPlan={onPlan} onNext={() => goTo("ogrod")} />
          )}
          {step === "ogrod" && plan !== null && <Ogrod editor={editor} />}
          {step === "zasilanie" && plan !== null && (
            <Zasilanie key={plan.id} plan={plan} api={api} onSupply={onSupply} onNext={() => goTo("plan")} />
          )}
          {step === "plan" && plan !== null && (
            <PlanStep
              plan={plan}
              blocker={whatBlocksPlanning(plan, editor.issues, editor.state.garden.source)}
              lawnAreaM2={editor.lawnAreaM2}
              solve={solve}
              layer={layer}
              onLayer={setLayer}
              heads={heads}
              zones={zones}
              coverage={coverage}
              onCoverage={setCoverage}
            />
          )}
          {step === "rury" && plan !== null && <RuryStep plan={plan} pipes={pipes} />}
          {step === "zakupy" && plan !== null && <Zakupy plan={plan} busy={acceptance.busy} onAccept={() => acceptance.request()} />}
          {/* The plan is finished on Rury, once its pipes have been laid; the Plan step leads there. */}
          {step === "plan" && plan?.layers && !solve.running && (
            <button className="btn btn--primary btn--block section" onClick={() => goTo("rury")}>
              Dalej: rury
            </button>
          )}
          {step === "rury" && plan?.layers?.pipes && !solve.running && (
            <button className="btn btn--primary btn--block section" disabled={acceptance.busy} onClick={() => goTo("zakupy")}>
              Gotowe — przejdź do zakupów
            </button>
          )}
          {acceptance.failure !== null && (
            <p className="notice notice--danger small">
              {ACCEPT_FAILURES[acceptance.failure] ?? "Nie udało się zaakceptować planu. Spróbuj jeszcze raz."}
            </p>
          )}
        </div>
        {acceptance.warnings !== null && (
          <AcceptDialog warnings={acceptance.warnings} onAccept={acceptance.accept} onBack={acceptance.cancel} />
        )}
      </aside>
      <MapView
        plan={plan}
        garden={garden}
        api={api}
        editing={step === "ogrod" && plan !== null ? editor : null}
        drawing={shown}
        pipes={pipeDrawing}
        overlay={solve.running ? <SolvePanel solve={solve} /> : null}
        bannerDismissed={plan !== null && dismissedBanner === plan.id}
        onDismissBanner={() => setDismissedBanner(plan?.id ?? null)}
      />
    </div>
  );
}
