import { useEffect, useId, useState } from "react";
import type { PlannerApi } from "../api/client";
import type { Plan, PumpPreset, Supply, SupplyRequest } from "../api/types";
import {
  checkSupply,
  draftFromSupply,
  flowText,
  pressureText,
  requestFromSupply,
  sameSupplyRequest,
  supplyShortfallText,
  type SupplyDraft,
} from "../plan/supplyForm";
import { useSupplySaver } from "../plan/useSupplySaver";

interface Props {
  plan: Plan;
  api: PlannerApi;
  // The server worked out the supply from what was entered; the plan shown keeps up.
  onSupply: (supply: Supply) => void;
  // Moves on to the Plan step.
  onNext: () => void;
}

const MODES: { id: SupplyRequest["mode"]; label: string; hint: string }[] = [
  { id: "mains", label: "Wodociąg", hint: "Zmierz, ile sekund napełnia się wiadro 10 l przy odkręconym kranie." },
  { id: "pump", label: "Pompa", hint: "Wybierz pompę z listy, jeśli podlewasz z własnego ujęcia." },
  { id: "known", label: "Znam parametry", hint: "Wpisz wydajność i ciśnienie, jeśli je znasz." },
];

// The Zasilanie step: how much water, at what pressure, the source can give.
export function Zasilanie({ plan, api, onSupply, onNext }: Props) {
  const [draft, setDraft] = useState(() => draftFromSupply(plan.supply));
  const [pumps, setPumps] = useState<PumpPreset[] | "failed" | null>(null);
  const saver = useSupplySaver(plan.id, api, onSupply);

  const { request, errors } = checkSupply(draft);
  const saved = plan.supply === null ? null : requestFromSupply(plan.supply);
  const requestKey = JSON.stringify(request);
  const savedKey = JSON.stringify(saved);

  useEffect(() => {
    let current = true;
    api.listPumpPresets().then(
      (list) => current && setPumps(list),
      () => current && setPumps("failed"),
    );
    return () => {
      current = false;
    };
  }, [api]);

  useEffect(() => {
    if (request !== null && !sameSupplyRequest(request, saved)) saver.schedule(request);
    else saver.cancel();
    // `saver` is rebuilt every render; its refs are what matter.
  }, [requestKey, savedKey]);

  function edit(patch: Partial<SupplyDraft>) {
    setDraft((current) => ({ ...current, ...patch }));
  }

  async function next() {
    if (await saver.flush()) onNext();
  }

  const savedResult = resultOf(plan.supply, request, saved);

  return (
    <section>
      <h3>Skąd weźmiemy wodę?</h3>
      <p className="muted">Wydajność ujęcia wody decyduje, ile zraszaczy podlewa naraz.</p>

      <div className="segmented" role="radiogroup" aria-label="Rodzaj zasilania">
        {MODES.map((mode) => (
          <button
            key={mode.id}
            type="button"
            role="radio"
            aria-checked={draft.mode === mode.id}
            className={draft.mode === mode.id ? "on" : ""}
            onClick={() => setDraft((current) => ({ ...current, mode: mode.id }))}
          >
            {mode.label}
          </button>
        ))}
      </div>
      <p className="muted small">{MODES.find((mode) => mode.id === draft.mode)?.hint}</p>

      {draft.mode === "mains" && (
        <>
          <NumberField
            label="Czas napełnienia wiadra 10 l (s)"
            value={draft.bucketSeconds}
            error={errors.bucketSeconds}
            onChange={(value) => edit({ bucketSeconds: value })}
            autoFocus
          />
          <NumberField
            label="Ciśnienie w sieci (bar)"
            value={draft.mainsPressureBar}
            error={errors.pressureBar}
            hint="Przyjęliśmy typowe ciśnienie — to założenie, nie pomiar. Zmierz manometrem na kranie, jeśli możesz."
            onChange={(value) => edit({ mainsPressureBar: value })}
          />
        </>
      )}

      {draft.mode === "pump" && (
        <PumpList
          pumps={pumps}
          current={draft.presetId}
          error={errors.preset}
          onPick={(presetId) => setDraft((current) => ({ ...current, presetId }))}
        />
      )}

      {draft.mode === "known" && (
        <>
          <NumberField
            label="Wydajność (l/min)"
            value={draft.flowLpm}
            error={errors.flowLpm}
            onChange={(value) => edit({ flowLpm: value })}
            autoFocus
          />
          <NumberField
            label="Ciśnienie (bar)"
            value={draft.knownPressureBar}
            error={errors.pressureBar}
            onChange={(value) => edit({ knownPressureBar: value })}
          />
        </>
      )}

      <div className="stat-grid">
        <div className="stat">
          <div className="stat__value">{savedResult?.flow ?? "—"}</div>
          <div className="stat__label">Wydajność</div>
        </div>
        <div className="stat">
          <div className="stat__value">{savedResult?.pressure ?? "—"}</div>
          <div className="stat__label">Ciśnienie</div>
        </div>
      </div>

      {savedResult?.shortfall != null && <p className="notice notice--warn small">{supplyShortfallText(savedResult.shortfall)}</p>}
      {saver.failed && (
        <p className="notice notice--danger small">Nie udało się zapisać zasilania. Kliknij „Dalej”, aby spróbować jeszcze raz.</p>
      )}
      <div className="row">
        <button type="button" className="btn btn--primary" disabled={request === null} onClick={() => void next()}>
          Dalej
        </button>
      </div>
    </section>
  );
}

// The flow and pressure to show, and why no nozzle runs on them if so: the saved ones, once they are
// those of what is in the fields.
function resultOf(supply: Supply | null, request: SupplyRequest | null, saved: SupplyRequest | null) {
  if (supply === null || !sameSupplyRequest(request, saved)) return null;
  return { flow: flowText(supply.flowLpm), pressure: pressureText(supply.pressureBar), shortfall: supply.shortfall };
}

interface NumberFieldProps {
  label: string;
  value: string;
  error: string | undefined;
  hint?: string;
  autoFocus?: boolean;
  onChange: (value: string) => void;
}

function NumberField({ label, value, error, hint, autoFocus, onChange }: NumberFieldProps) {
  const id = useId();
  const messageId = `${id}-message`;
  const hintId = `${id}-hint`;
  return (
    <div className="field">
      <label htmlFor={id}>{label}</label>
      <input
        id={id}
        inputMode="decimal"
        value={value}
        autoFocus={autoFocus}
        aria-invalid={error !== undefined}
        aria-describedby={[error !== undefined ? messageId : null, hint !== undefined ? hintId : null].filter(Boolean).join(" ") || undefined}
        onChange={(event) => onChange(event.target.value)}
      />
      {error !== undefined && (
        <small id={messageId} className="field__error">
          {error}
        </small>
      )}
      {hint !== undefined && (
        <small id={hintId} className="muted">
          {hint}
        </small>
      )}
    </div>
  );
}

interface PumpListProps {
  pumps: PumpPreset[] | "failed" | null;
  current: string | null;
  error: string | undefined;
  onPick: (presetId: string) => void;
}

function PumpList({ pumps, current, error, onPick }: PumpListProps) {
  if (pumps === null) return <p className="muted small">Wczytujemy listę pomp…</p>;
  if (pumps === "failed") return <p className="notice notice--danger small">Nie udało się wczytać listy pomp.</p>;
  return (
    <div className="stack" role="radiogroup" aria-label="Pompa">
      {pumps.map((pump) => (
        <button
          key={pump.id}
          type="button"
          role="radio"
          aria-checked={pump.id === current}
          className={`category-option${pump.id === current ? " on" : ""}`}
          onClick={() => onPick(pump.id)}
        >
          <span>
            <b>{pump.name}</b>
            <small>
              {flowText(pump.flowLpm)}, {pressureText(pump.pressureBar)}
            </small>
          </span>
        </button>
      ))}
      {error !== undefined && <small className="field__error">{error}</small>}
    </div>
  );
}
