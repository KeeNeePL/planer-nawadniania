import { useState } from "react";
import type { PlanLayers, Zone } from "../api/types";
import { lostByRederiving } from "../plan/layerStates";
import type { ZoneEditor } from "../plan/useZoneEditor";
import { unzoned } from "../plan/zoneEditor";
import { familyName, flowShare, formatFlow, formatPressure, formatRates, headCount, zoneColor } from "../plan/zones";
import { ConfirmDialog } from "../ui/ConfirmDialog";

// A zone cannot overflow its bar; a head that alone draws more than the limit stands at the brim.
function GaugeFill({ share }: { share: number | null }) {
  const width = share === null ? 0 : Math.min(share, 1) * 100;
  return <div className={`gauge__fill${share !== null && share > 1 ? " gauge__fill--over" : ""}`} style={{ width: `${width}%` }} />;
}

interface CardProps {
  zone: Zone;
  limitLpm: number | null;
  // What is wrong with the zone, as the server words it.
  warnings: string[];
  zones: ZoneEditor;
}

function ZoneCard({ zone, limitLpm, warnings, zones }: CardProps) {
  const share = flowShare(zone, limitLpm);
  const rates = formatRates(zone);
  const flow = limitLpm === null ? formatFlow(zone.flowLpm) : `${formatFlow(zone.flowLpm)} z ${formatFlow(limitLpm)}`;
  const picked = zones.selected.size;
  return (
    <li className={`zone${warnings.length > 0 ? " zone--warn" : ""}`}>
      <div className="row">
        <span className="swatch" style={{ background: zoneColor(zone.number) }} />
        <b>Sekcja {zone.number}</b>
        <span className="muted small">{headCount(zone.headIds.length)}</span>
      </div>
      <div className="small">{zone.headIds.length === 0 ? "Pusta sekcja" : `${familyName(zone.family)} · ${formatPressure(zone.pressureBar)}`}</div>
      <div
        className="gauge"
        role="meter"
        aria-label={`Przepływ sekcji ${zone.number}`}
        aria-valuemin={0}
        aria-valuemax={limitLpm ?? undefined}
        aria-valuenow={zone.flowLpm}
        aria-valuetext={flow}
      >
        <GaugeFill share={share} />
      </div>
      <div className="small muted">
        {flow}
        {rates !== null && ` · opad ${rates}`}
      </div>
      {warnings.map((text) => (
        <div key={text} className="small zone__warning">
          {text}
        </div>
      ))}
      <div className="row">
        {picked > 0 && (
          <button className="btn btn--small" disabled={!zones.editable || zones.busy} onClick={() => zones.assign(zone.number)}>
            Przypisz zaznaczone ({picked})
          </button>
        )}
        <button
          className="btn btn--small btn--danger"
          aria-label={`Usuń sekcję ${zone.number}`}
          disabled={!zones.editable || zones.busy}
          onClick={() => zones.remove(zone.number)}
        >
          Usuń sekcję
        </button>
      </div>
    </li>
  );
}

interface Props {
  layers: PlanLayers;
  zones: ZoneEditor;
}

// The zones of a plan: how many valves it needs, and for each zone its nozzle family and pressure, its heads, the flow it
// draws against what it may, the precipitation of its heads and what is wrong with it. Heads picked on the map are
// given to a zone, put in a zone of their own, or left in none by deleting their zone.
export function ZonesTab({ layers, zones }: Props) {
  // "Wyznacz sekcje ponownie" cuts the zones again, which loses the owner's changes to them, so they are asked first.
  const [asking, setAsking] = useState(false);
  if (layers.zones.length === 0 && layers.zoneFlowLimitLpm === null) {
    return (
      <p className="muted">
        Ten plan powstał, zanim planer dzielił zraszacze na sekcje. Zaplanuj go ponownie, żeby zobaczyć sekcje.
      </p>
    );
  }
  const loose = unzoned(layers.heads, layers.zones);
  const picked = zones.selected.size;
  const disabled = !zones.editable || zones.busy;
  const lost = lostByRederiving(layers.states, "zones");
  return (
    <>
      <div className="stat-grid">
        <div className="stat">
          <div className="stat__value">{layers.zones.length}</div>
          <div className="stat__label">Sekcji (zaworów)</div>
        </div>
        {layers.zoneFlowLimitLpm !== null && (
          <div className="stat">
            <div className="stat__value">{formatFlow(layers.zoneFlowLimitLpm)}</div>
            <div className="stat__label">Najwięcej na sekcję</div>
          </div>
        )}
      </div>
      <p className="muted small">Kliknij zraszacze na mapie (albo Shift + przeciągnij), a potem wybierz sekcję, do której mają należeć.</p>
      <div className="row">
        <span className="small">
          Zaznaczone: <b>{picked}</b>
        </span>
        {picked > 0 && (
          <button className="link small" onClick={zones.clear}>
            wyczyść
          </button>
        )}
      </div>
      {loose.length > 0 && (
        <div className="notice notice--warn small">
          {loose.length === 1 ? "1 zraszacz nie ma sekcji" : `${loose.length} zraszaczy nie ma sekcji`} (szare na mapie).{" "}
          <button className="link small" disabled={disabled} onClick={() => zones.pick(loose)}>
            zaznacz
          </button>
        </div>
      )}
      <ol className="zone-list">
        {layers.zones.map((zone) => (
          <ZoneCard
            key={zone.number}
            zone={zone}
            limitLpm={layers.zoneFlowLimitLpm}
            warnings={layers.zoneFindings.filter((finding) => finding.zoneNumber === zone.number).map((finding) => finding.text)}
            zones={zones}
          />
        ))}
      </ol>
      <div className="row section">
        <button className="btn btn--small" disabled={disabled} onClick={zones.add}>
          {picked > 0 ? "+ Nowa sekcja z zaznaczonych" : "+ Nowa sekcja"}
        </button>
        {!layers.stale && (
          <button className="btn btn--small" disabled={disabled} onClick={() => (lost.length === 0 ? zones.deriveAgain() : setAsking(true))}>
            ↻ Wyznacz sekcje ponownie
          </button>
        )}
      </div>
      {zones.failed && <p className="notice notice--danger small">Nie udało się zapisać zmian. Spróbuj jeszcze raz.</p>}
      {asking && (
        <ConfirmDialog
          title="Wyznaczyć sekcje ponownie?"
          confirmLabel="Wyznacz ponownie"
          danger
          onCancel={() => setAsking(false)}
          onConfirm={() => {
            setAsking(false);
            zones.deriveAgain();
          }}
        >
          <p>Nowy podział zastąpi Twoje ręczne zmiany w sekcjach. Zraszacze zostaną, jak są.</p>
        </ConfirmDialog>
      )}
    </>
  );
}
