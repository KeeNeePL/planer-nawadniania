import type { PlanLayers } from "../api/types";
import { nozzleOf } from "../geometry/nozzle";
import type { HeadEditor } from "../plan/useHeadEditor";
import { zoneNumbers } from "../plan/zones";
import { HeadPanel } from "./HeadPanel";
import { LayoutStats } from "./SolvePanel";

interface Props {
  layers: PlanLayers;
  heads: HeadEditor;
  // Whether the dry lawn and the lawn watered once are shown on the map.
  coverage: boolean;
  onCoverage: (on: boolean) => void;
  // Starts a new solve over the heads, after asking if edited layers would be lost.
  onPlanAgain: () => void;
  // Whether something stops a solve from starting.
  blocked: boolean;
}

// The heads of a plan: what they cost and leave dry, the toggle for the coverage on the map, adding a head, and the
// panel of the head selected on the map. Hand edits go to the editor, which saves them for the server to judge.
export function HeadsTab({ layers, heads, coverage, onCoverage, onPlanAgain, blocked }: Props) {
  const selected = heads.heads.find((head) => head.id === heads.selectedId);
  const zones = zoneNumbers(layers);
  const nozzle = selected === undefined ? undefined : nozzleOf(heads.nozzles, selected);
  return (
    <>
      <LayoutStats layout={layers} />
      <label className="coverage">
        <input type="checkbox" checked={coverage} onChange={(event) => onCoverage(event.target.checked)} />{" "}
        <b>Pokrycie</b>
        <span className="muted small">
          {" "}
          <span className="swatch swatch--dry" /> czerwony: suchy trawnik · <span className="swatch swatch--once" /> żółty: podlany raz
        </span>
      </label>

      <div className="row section">
        <button
          className={`btn btn--small${heads.adding ? " btn--active" : ""}`}
          aria-pressed={heads.adding}
          disabled={!heads.editable}
          onClick={() => heads.setAdding(!heads.adding)}
        >
          + Dodaj zraszacz
        </button>
        {!layers.stale && (
          <button className="btn btn--small" disabled={blocked} onClick={onPlanAgain}>
            ↻ Wyznacz zraszacze ponownie
          </button>
        )}
      </div>
      {heads.adding && <p className="small muted">Kliknij na mapie, gdzie ma stanąć zraszacz.</p>}
      {heads.saveFailed && <p className="notice notice--danger small">Nie udało się zapisać zmian. Spróbuj jeszcze raz.</p>}

      {selected === undefined ? (
        <p className="muted small">Kliknij zraszacz na mapie, żeby go zmienić.</p>
      ) : (
        <HeadPanel
          head={selected}
          nozzles={heads.nozzles}
          zoneNumber={zones.get(selected.id) ?? null}
          findings={layers.findings.filter((finding) => finding.headId === selected.id)}
          editable={heads.editable}
          onSwap={(picked) => heads.swap(selected.id, picked)}
          onArc={(arcDeg) => nozzle !== undefined && heads.open(selected.id, nozzle, { arcDeg })}
          onTurn={(orientationDeg) => heads.turn(selected.id, orientationDeg)}
          onRemove={() => heads.remove(selected.id)}
        />
      )}
    </>
  );
}
