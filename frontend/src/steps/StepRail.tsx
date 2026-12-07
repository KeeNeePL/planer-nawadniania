import type { GardenIssue, Plan, Step } from "../api/types";
import { isEdited } from "../plan/layerStates";
import { flowText } from "../plan/supplyForm";

const STEPS: { id: Step; label: string }[] = [
  { id: "adres", label: "Adres" },
  { id: "ogrod", label: "Ogród" },
  { id: "zasilanie", label: "Zasilanie" },
  { id: "plan", label: "Plan" },
  { id: "rury", label: "Rury" },
  { id: "zakupy", label: "Zakupy" },
];

const areaFormat = new Intl.NumberFormat("pl-PL", { maximumFractionDigits: 0 });

// What the Ogród chip says: how many things need fixing, else the lawn left to water.
interface GardenSummary {
  lawnAreaM2: number | null;
  issues: GardenIssue[];
}

interface Props {
  current: Step;
  plan: Plan | null;
  garden?: GardenSummary;
  // A solve runs: the rail is locked until it ends.
  solving?: boolean;
  onStep?: (step: Step) => void;
}

// Why a step cannot be opened yet, or null when it can. Ogród and Zasilanie wait for the building
// import to end, however it ends, so that editing shapes never races the imported buildings. Zakupy waits for the pipes
// to have been laid once; pipes outdated since do not lock it.
function lockedBecause(step: Step, plan: Plan | null): string | null {
  if (step === "adres") return null;
  if (plan === null) return "Najpierw znajdź działkę";
  if ((step === "rury" || step === "zakupy") && plan.layers === null) return "Najpierw zaplanuj ogród";
  if (step === "zakupy" && plan.layers?.pipes === null) return "Najpierw wyznacz rury";
  return plan.stages.buildings === "pending" ? "Szukamy jeszcze budynków" : null;
}

export function StepRail({ current, plan, garden, solving, onStep }: Props) {
  return (
    <ol className="rail">
      {STEPS.map((step, index) => {
        const solveLock = solving === true && step.id !== current ? "Trwa liczenie planu" : null;
        const lock = solveLock ?? lockedBecause(step.id, plan);
        const classes = ["rail__step"];
        if (step.id === current) classes.push("rail__step--current");
        if (lock !== null) classes.push("rail__step--locked");
        return (
          <li
            key={step.id}
            className={classes.join(" ")}
            aria-current={step.id === current ? "step" : undefined}
            aria-disabled={lock === null ? undefined : true}
            title={lock ?? undefined}
          >
            <button className="rail__button" disabled={lock !== null} onClick={() => onStep?.(step.id)}>
              <span className="rail__num">{index + 1}</span>
              <span className="rail__label">{step.label}</span>
            </button>
            {step.id === "adres" && plan !== null && <span className="chip chip--ok">✓</span>}
            {step.id === "ogrod" && lock === null && garden !== undefined && <GardenChip garden={garden} />}
            {step.id === "zasilanie" && lock === null && <SupplyChip supply={plan?.supply ?? null} />}
            {step.id === "plan" && <PlanChip layers={plan?.layers ?? null} solving={solving === true} />}
            {step.id === "rury" && lock === null && <PipesChip layers={plan?.layers ?? null} />}
            {step.id === "zakupy" && <ListChip acceptance={plan?.acceptance ?? null} />}
          </li>
        );
      })}
    </ol>
  );
}

function GardenChip({ garden }: { garden: GardenSummary }) {
  if (garden.issues.length > 0) return <span className="chip chip--warn">{garden.issues.length} do poprawy</span>;
  if (garden.lawnAreaM2 === null) return null;
  return <span className="chip">{areaFormat.format(garden.lawnAreaM2)} m²</span>;
}

// What the Plan chip says: that a plan is being laid, is ready, was edited by hand, or no longer matches the garden or supply.
function PlanChip({ layers, solving }: { layers: Plan["layers"]; solving: boolean }) {
  if (solving) return <span className="chip chip--ok">liczy…</span>;
  if (layers === null) return null;
  if (layers.stale) return <span className="chip chip--stale">nieaktualny</span>;
  return isEdited(layers.states) ? <span className="chip chip--edited">edytowany</span> : <span className="chip chip--ok">gotowy</span>;
}

// What the Rury chip says: that the pipes were laid for heads or zones that have changed since, or that the owner drew them.
function PipesChip({ layers }: { layers: Plan["layers"] }) {
  if (layers === null || layers.pipes === null) return null;
  if (layers.pipesOutdated) return <span className="chip chip--stale">do przeliczenia</span>;
  return layers.states.pipes === "edited" ? <span className="chip chip--edited">edytowane</span> : <span className="chip chip--ok">gotowe</span>;
}

// What the Zakupy chip says: that the plan was accepted, or that it changed since and the list is out of date.
function ListChip({ acceptance }: { acceptance: Plan["acceptance"] }) {
  if (acceptance === null) return null;
  return acceptance.stale ? <span className="chip chip--stale">nieaktualna</span> : <span className="chip chip--ok">zaakceptowano</span>;
}

// What the Zasilanie chip says: the flow the source gives, or that the step is still to do.
function SupplyChip({ supply }: { supply: Plan["supply"] }) {
  if (supply === null) return <span className="chip chip--warn">do uzupełnienia</span>;
  return <span className="chip">{flowText(supply.flowLpm)}</span>;
}
