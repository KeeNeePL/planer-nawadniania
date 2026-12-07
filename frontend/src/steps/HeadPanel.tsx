import { useEffect, useState } from "react";
import type { Finding, Head, Nozzle } from "../api/types";
import { arcRange, groupByOperatingPoint, isAdjustable, nozzleOf } from "../geometry/nozzle";
import { isFullCircle } from "../geometry/handles";
import { familyName, formatPressure } from "../plan/zones";

interface Props {
  head: Head;
  // The nozzles the supply can run.
  nozzles: Nozzle[];
  // The zone the head is in, or null.
  zoneNumber: number | null;
  // What is wrong with this head.
  findings: Finding[];
  // False while the plan is stale or a solve runs: the head is shown, not changed.
  editable: boolean;
  onSwap: (nozzle: Nozzle) => void;
  onArc: (arcDeg: number) => void;
  onTurn: (orientationDeg: number) => void;
  onRemove: () => void;
}

const decimal = new Intl.NumberFormat("pl-PL", { maximumFractionDigits: 1 });

// "h3" is the third head; an id that is not of that kind is shown as it is.
function headLabel(id: string): string {
  const match = /^h(\d+)$/.exec(id);
  return match ? `Zraszacz nr ${match[1]}` : `Zraszacz ${id}`;
}

const optionKey = (id: string, pressureBar: number | null) => `${id}@${pressureBar ?? ""}`;
const optionValue = (nozzle: Nozzle) => optionKey(nozzle.id, nozzle.pressureBar);

// The head selected on the map: what it carries and how it is set, what is wrong with it, and the ways to change it.
export function HeadPanel({ head, nozzles, zoneNumber, findings, editable, onSwap, onArc, onTurn, onRemove }: Props) {
  const nozzle = nozzleOf(nozzles, head);
  const [movedOperatingPoint, setMovedOperatingPoint] = useState(false);
  // The hint belongs to the change just made, to this head.
  useEffect(() => setMovedOperatingPoint(false), [head.id]);

  function pick(value: string) {
    const picked = nozzles.find((candidate) => optionValue(candidate) === value);
    if (picked === undefined) return;
    setMovedOperatingPoint(picked.family !== head.family || picked.pressureBar !== head.pressureBar);
    onSwap(picked);
  }

  const range = nozzle === undefined ? null : arcRange(nozzle);
  return (
    <section className="head-panel">
      <div className="row row--spread">
        <h4>{headLabel(head.id)}</h4>
        <span className="muted small">{zoneNumber === null ? "Poza sekcjami" : `Sekcja ${zoneNumber}`}</span>
      </div>
      <div className="small muted">
        Rzut {decimal.format(head.throwM)} m · {familyName(head.family)} · {formatPressure(head.pressureBar)}
      </div>

      <label className="field">
        <span>Dysza</span>
        <select
          value={optionKey(head.nozzleId, head.pressureBar)}
          disabled={!editable}
          onChange={(event) => pick(event.target.value)}
          aria-label="Dysza"
        >
          {nozzle === undefined && <option value={optionKey(head.nozzleId, head.pressureBar)}>{head.nozzleId}</option>}
          {groupByOperatingPoint(nozzles, head).map((group) => (
            <optgroup key={`${group.family} ${group.pressureBar}`} label={`${familyName(group.family)} · ${formatPressure(group.pressureBar)}`}>
              {group.nozzles.map((candidate) => (
                <option key={optionValue(candidate)} value={optionValue(candidate)}>
                  {candidate.id} · {arcText(candidate)}
                </option>
              ))}
            </optgroup>
          ))}
        </select>
      </label>
      {movedOperatingPoint && <p className="small muted">Ta dysza ma inny punkt pracy: zraszacz trafi do innej sekcji.</p>}

      {nozzle !== undefined && range !== null && isAdjustable(nozzle) ? (
        <label className="field">
          <span>
            Kąt łuku: <b>{Math.round(head.arcDeg)}°</b>
          </span>
          <input
            type="range"
            aria-label="Kąt łuku"
            min={range[0]}
            max={range[1]}
            step={1}
            value={Math.round(head.arcDeg)}
            disabled={!editable}
            onChange={(event) => onArc(Number(event.target.value))}
          />
        </label>
      ) : (
        <div className="small">Łuk {Math.round(head.arcDeg)}° (stały)</div>
      )}

      {!isFullCircle(head.arcDeg) && (
        <label className="field">
          <span>Kierunek (°)</span>
          <input
            type="number"
            aria-label="Kierunek (°)"
            min={0}
            max={360}
            step={1}
            value={Math.round(head.orientationDeg)}
            disabled={!editable}
            onChange={(event) => event.target.value !== "" && onTurn(((Number(event.target.value) % 360) + 360) % 360)}
          />
        </label>
      )}

      {findings.length > 0 && (
        <div className="notice notice--warn small">
          <b>Do sprawdzenia</b>
          <ul className="findings">
            {findings.map((finding) => (
              <li key={`${finding.kind} ${finding.otherHeadId ?? ""}`}>{finding.text}</li>
            ))}
          </ul>
        </div>
      )}

      <div className="row section">
        <button className="btn btn--small btn--danger" disabled={!editable} onClick={onRemove}>
          Usuń zraszacz
        </button>
      </div>
    </section>
  );
}

// "90°" for a fixed nozzle, "90–270°" for an adjustable one.
function arcText(nozzle: Nozzle): string {
  const [narrowest, widest] = arcRange(nozzle);
  return narrowest === widest ? `${narrowest}°` : `${narrowest}–${widest}°`;
}
