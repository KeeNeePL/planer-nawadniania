import { useState } from "react";
import type { LayerId, Plan, PlanLayers } from "../api/types";
import { layerName, lostByPlanningAgain, lostByRederiving, stateLabel } from "../plan/layerStates";
import { SUPPLY_TOO_WEAK } from "../plan/planReadiness";
import type { HeadEditor } from "../plan/useHeadEditor";
import type { Solve } from "../plan/useSolve";
import type { ZoneEditor } from "../plan/useZoneEditor";
import type { PlanLayer } from "../plan/zones";
import { ConfirmDialog } from "../ui/ConfirmDialog";
import { CancelSolveButton } from "./SolvePanel";
import { ZonesTab } from "./Strefy";
import { HeadsTab } from "./Zraszacze";

interface Props {
  plan: Plan;
  // Why "Zaplanuj" cannot be pressed yet, or null.
  blocker: string | null;
  lawnAreaM2: number | null;
  solve: Solve;
  // Which layer of the plan the panel shows, and the map with it.
  layer: PlanLayer;
  onLayer: (layer: PlanLayer) => void;
  // The heads being edited on the map.
  heads: HeadEditor;
  // The zones being edited on the map.
  zones: ZoneEditor;
  // Whether the map shows the lawn left dry and the lawn watered once.
  coverage: boolean;
  onCoverage: (on: boolean) => void;
}

const areaFormat = new Intl.NumberFormat("pl-PL", { maximumFractionDigits: 0 });

const LAYERS: { id: PlanLayer; layer: LayerId; label: string }[] = [
  { id: "zraszacze", layer: "heads", label: "Zraszacze" },
  { id: "strefy", layer: "zones", label: "Sekcje" },
];

const FAILURES: Record<string, string> = {
  solve_running: "Inne liczenie planu jeszcze trwa. Spróbuj za chwilę.",
  supply_pressure_too_low: SUPPLY_TOO_WEAK,
  supply_flow_too_low: SUPPLY_TOO_WEAK,
  offline: "Brak połączenia z planerem. Sprawdź, czy jest uruchomiony.",
};

function failureText(code: string, hasPlan: boolean): string {
  return (
    FAILURES[code] ??
    `Nie udało się ułożyć planu.${hasPlan ? " Poprzedni plan został bez zmian." : " Sprawdź ogród i spróbuj jeszcze raz."}`
  );
}

// How much a layer has to check: on the heads each head once, however many rules it breaks; on the zones each head in
// no zone, and each zone that breaks a rule, once however many.
function toCheck(layers: PlanLayers, layer: LayerId): number {
  const mine = layers.findings.filter((finding) => (finding.kind === "no_zone") === (layer === "zones"));
  const heads = new Set(mine.map((finding) => finding.headId)).size;
  return layer === "zones" ? heads + new Set(layers.zoneFindings.map((finding) => finding.zoneNumber)).size : heads;
}

function LayerChips({ layers, layer }: { layers: PlanLayers; layer: LayerId }) {
  const count = toCheck(layers, layer);
  return (
    <>
      <span className={`chip${layers.states[layer] === "edited" ? " chip--edited" : ""}`}>{stateLabel(layers.states[layer])}</span>
      {count > 0 && <span className="chip chip--warn">{count} do sprawdzenia</span>}
    </>
  );
}

// The Plan step: ask for a plan, wait for it, see it, adjust it by hand. While a solve runs everything else waits.
export function PlanStep({ plan, blocker, lawnAreaM2, solve, layer, onLayer, heads, zones, coverage, onCoverage }: Props) {
  const layers = plan.layers;
  const failure = solve.failure === null ? null : failureText(solve.failure, layers !== null);
  // A new solve loses what the owner edited by hand, so they are asked first, naming the layers.
  const [asking, setAsking] = useState<LayerId[] | null>(null);

  if (solve.running) {
    return (
      <section>
        <h3>Liczymy plan</h3>
        <p className="muted">Układamy zraszacze w ogrodzie. Plan pojawi się na mapie, gdy będzie gotowy.</p>
        <p className="muted small">„Przerwij” wraca do poprzedniego planu.</p>
        <div className="section">
          <CancelSolveButton solve={solve} />
        </div>
      </section>
    );
  }

  function planAgain(lost: LayerId[]) {
    if (lost.length === 0) solve.start();
    else setAsking(lost);
  }

  const planButton = (label: string, small = false, onPress: () => void = solve.start) => (
    <>
      <button
        className={`btn btn--primary${small ? " btn--small" : " btn--block section"}`}
        disabled={blocker !== null}
        title={blocker ?? undefined}
        onClick={onPress}
      >
        {label}
      </button>
      {blocker !== null && <p className="notice notice--warn small">{blocker}</p>}
    </>
  );

  return (
    <section>
      {layers === null ? (
        <>
          <h3>Gotowe do planowania</h3>
          <div className="stack section">
            <div>
              Trawnik: <b>{lawnAreaM2 === null ? "?" : `${areaFormat.format(lawnAreaM2)} m²`}</b>
            </div>
            <div>
              Ujęcie wody: <b>{plan.garden.source === null ? "brak" : "ustawione"}</b>
            </div>
            <div>
              Zasilanie: <b>{plan.supply === null ? "brak" : `${areaFormat.format(plan.supply.flowLpm)} l/min`}</b>
            </div>
          </div>
          {planButton("Zaplanuj")}
        </>
      ) : (
        <>
          <h3>Plan</h3>
          {layers.stale && (
            <div className="notice notice--stale">
              <b>Plan jest nieaktualny.</b> Ogród albo zasilanie zmieniły się po jego policzeniu.
              <div className="row">{planButton("Zaplanuj ponownie", true, () => planAgain(lostByPlanningAgain(layers.states)))}</div>
            </div>
          )}
          <div className="segmented" role="tablist" aria-label="Warstwy planu">
            {LAYERS.map((tab) => (
              <button
                key={tab.id}
                role="tab"
                aria-label={tab.label}
                aria-selected={layer === tab.id}
                className={layer === tab.id ? "on" : undefined}
                onClick={() => onLayer(tab.id)}
              >
                {tab.label} <LayerChips layers={layers} layer={tab.layer} />
              </button>
            ))}
          </div>
          {layer === "zraszacze" ? (
            <HeadsTab
              layers={layers}
              heads={heads}
              coverage={coverage}
              onCoverage={onCoverage}
              onPlanAgain={() => planAgain(lostByRederiving(layers.states, "heads"))}
              blocked={blocker !== null}
            />
          ) : (
            <ZonesTab layers={layers} zones={zones} />
          )}
          {layers.stale && <p className="muted small">Edycja wróci po ponownym zaplanowaniu.</p>}
        </>
      )}
      {failure !== null && <p className="notice notice--danger small">{failure}</p>}
      {asking !== null && (
        <ConfirmDialog
          title="Wyznaczyć plan ponownie?"
          confirmLabel="Wyznacz ponownie"
          danger
          onCancel={() => setAsking(null)}
          onConfirm={() => {
            setAsking(null);
            solve.start();
          }}
        >
          <p>
            Nowe liczenie zastąpi Twoje ręczne zmiany w: <b>{asking.map(layerName).join(", ")}</b>.
          </p>
        </ConfirmDialog>
      )}
    </section>
  );
}
