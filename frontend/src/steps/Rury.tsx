import { useState } from "react";
import type { Plan, PlanLayers } from "../api/types";
import { pipeLength } from "../geometry/pipes";
import { layerName, lostByRederiving, stateLabel } from "../plan/layerStates";
import { degree, networkOf } from "../plan/pipeEditor";
import type { PipeEditor } from "../plan/usePipeEditor";
import { formatLength, headCount, zoneColor } from "../plan/zones";
import { ConfirmDialog } from "../ui/ConfirmDialog";

interface Props {
  plan: Plan;
  pipes: PipeEditor;
}

const FAILURES: Record<string, string> = {
  zones_missing: "Plan nie ma sekcji, więc nie ma czego łączyć rurami. Dodaj sekcje w kroku Plan.",
  source_missing: "Postaw ujęcie wody w kroku Ogród.",
  plan_stale: "Plan jest nieaktualny. Zaplanuj go ponownie w kroku Plan.",
  solve_running: "Plan jest właśnie liczony. Spróbuj za chwilę.",
  offline: "Brak połączenia z planerem. Sprawdź, czy jest uruchomiony.",
};

function failureText(code: string): string {
  return FAILURES[code] ?? "Nie udało się wyznaczyć rur. Spróbuj jeszcze raz.";
}

// What the Rury step has to say about the pipes, as the server words it, once per finding.
function Warnings({ layers }: { layers: PlanLayers }) {
  if (layers.pipeFindings.length === 0) return null;
  return (
    <ul className="warnings small">
      {layers.pipeFindings.map((finding) => (
        <li key={`${finding.zoneNumber} ${finding.kind} ${finding.headId ?? ""}`} className="zone__warning">
          {finding.text}
        </li>
      ))}
    </ul>
  );
}

// The Rury step: pipes are laid when the owner asks, once heads and zones are settled, then routed however
// they like: points dragged, bends added, segments deleted and drawn, each zone's pipe on its own.
export function RuryStep({ plan, pipes }: Props) {
  const layers = plan.layers;
  // "Wyznacz rury" lays the pipes again, which loses what the owner drew by hand, so they are asked first.
  const [asking, setAsking] = useState(false);

  if (layers === null) {
    return (
      <section>
        <h3>Rury</h3>
        <p className="muted">Rury układa się dla gotowego planu. Najpierw zaplanuj ogród w kroku Plan.</p>
      </section>
    );
  }

  const laid = layers.pipes !== null;
  const lost = lostByRederiving(layers.states, "pipes");
  const blocked = layers.stale || pipes.laying || layers.zones.length === 0;
  const selected = pipes.zone === null ? null : networkOf(pipes.networks, pipes.zone);
  const lay = () => (lost.length === 0 ? pipes.lay() : setAsking(true));

  return (
    <section>
      <h3>Rury</h3>
      {layers.stale && (
        <div className="notice notice--stale">
          <b>Plan jest nieaktualny.</b> Ogród albo zasilanie zmieniły się po jego policzeniu. Zaplanuj go ponownie w kroku Plan.
        </div>
      )}
      {!laid ? (
        <>
          <p className="muted">
            Plan ma zraszacze i sekcje, ale jeszcze żadnych rur. Wyznacz je, kiedy zraszacze i sekcje są takie, jakie mają być:
            rury układa się od zaworów przy ujęciu wody do każdego zraszacza sekcji, a w trakcie edycji zraszaczy nikt ich nie
            przestawia.
          </p>
          {layers.zones.length === 0 && <p className="notice notice--warn small">Plan nie ma sekcji. Dodaj je w kroku Plan.</p>}
          <button className="btn btn--primary btn--block section" disabled={blocked} onClick={pipes.lay}>
            {pipes.laying ? "Wyznaczamy rury…" : "Wyznacz rury"}
          </button>
        </>
      ) : (
        <>
          <div className="row">
            <span className={`chip${layers.states.pipes === "edited" ? " chip--edited" : ""}`}>{stateLabel(layers.states.pipes)}</span>
            {layers.pipesOutdated && <span className="chip chip--stale">do przeliczenia</span>}
            {layers.pipeFindings.length > 0 && <span className="chip chip--warn">{layers.pipeFindings.length} do sprawdzenia</span>}
          </div>
          {layers.pipesOutdated && (
            <div className="notice notice--stale small">
              Zraszacze albo sekcje zmieniły się po wyznaczeniu rur. Rury zostały, jak były; wyznacz je jeszcze raz, kiedy skończysz.
            </div>
          )}
          <Warnings layers={layers} />
          <p className="muted small">
            Kliknij rurę na mapie albo sekcję na liście, żeby ją zaznaczyć. Przeciągnij punkt, żeby zmienić jej przebieg; „+” na
            odcinku dodaje zakręt. Każda sekcja może mieć własny rów.
          </p>
          <ol className="zone-list">
            {layers.zones.map((zone) => {
              const network = networkOf(pipes.networks, zone.number);
              const on = pipes.zone === zone.number;
              return (
                <li key={zone.number} className={`zone zone--pickable${on ? " zone--selected" : ""}`}>
                  <button
                    className="zone__pick"
                    aria-pressed={on}
                    aria-label={`Rura sekcji ${zone.number}`}
                    onClick={() => pipes.selectZone(on ? null : zone.number)}
                  >
                    <span className="row">
                      <span className="swatch" style={{ background: zoneColor(zone.number) }} />
                      <b>Sekcja {zone.number}</b>
                      <span className="muted small">{headCount(zone.headIds.length)}</span>
                    </span>
                    <span className="small muted">{network.segments.length === 0 ? "bez rury" : formatLength(pipeLength(network))}</span>
                  </button>
                </li>
              );
            })}
          </ol>
          {selected !== null && (
            <div className="stack section">
              <div className="row">
                <button
                  className={`btn btn--small${pipes.drawing ? " btn--primary" : ""}`}
                  aria-pressed={pipes.drawing}
                  disabled={!pipes.editable}
                  onClick={() => pipes.setDrawing(!pipes.drawing)}
                >
                  Dorysuj odcinek
                </button>
                <button className="btn btn--small btn--danger" disabled={!pipes.editable || pipes.segment === null} onClick={pipes.removeSegment}>
                  Usuń odcinek
                </button>
                <button
                  className="btn btn--small btn--danger"
                  disabled={!pipes.editable || pipes.node === null || degree(selected, pipes.node) !== 2}
                  onClick={pipes.removeBend}
                >
                  Usuń zakręt
                </button>
              </div>
              {pipes.drawing && (
                <p className="muted small">
                  Klikaj na mapie: odcinek zaczyna się w pierwszym punkcie i kończy w drugim. Punkty przyciągają się do zraszaczy
                  sekcji, do ujęcia wody i do rur. Wyłącz „Dorysuj odcinek”, żeby skończyć.
                </p>
              )}
            </div>
          )}
          <button className={`btn btn--small${layers.pipesOutdated ? " btn--primary" : ""} section`} disabled={blocked} onClick={lay}>
            {pipes.laying ? "Wyznaczamy rury…" : layers.pipesOutdated ? "Wyznacz rury" : "↻ Wyznacz rury ponownie"}
          </button>
        </>
      )}
      {pipes.saveFailed && <p className="notice notice--danger small">Nie udało się zapisać zmian. Spróbuj jeszcze raz.</p>}
      {pipes.failure !== null && <p className="notice notice--danger small">{failureText(pipes.failure)}</p>}
      {asking && (
        <ConfirmDialog
          title="Wyznaczyć rury ponownie?"
          confirmLabel="Wyznacz ponownie"
          danger
          onCancel={() => setAsking(false)}
          onConfirm={() => {
            setAsking(false);
            pipes.lay();
          }}
        >
          <p>
            Nowy przebieg rur zastąpi Twoje ręczne zmiany w: <b>{lost.map(layerName).join(", ")}</b>.
          </p>
        </ConfirmDialog>
      )}
    </section>
  );
}
