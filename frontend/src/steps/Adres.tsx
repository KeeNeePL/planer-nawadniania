import { useState, type FormEvent } from "react";
import { ApiError, type ErrorCode, type PlannerApi } from "../api/client";
import type { Plan } from "../api/types";
import { IMPORT_NOTICE_TEXT } from "../plan/importNotice";
import { changingAddressDiscardsWork } from "../plan/addressChange";
import { ConfirmDialog } from "../ui/ConfirmDialog";

interface Props {
  plan: Plan | null;
  api: PlannerApi;
  onPlan: (plan: Plan) => void;
  // Moves on to the Ogród step.
  onNext: () => void;
}

const FAILURES: Record<ErrorCode, string> = {
  address_not_found: "Nie znaleźliśmy tego adresu. Sprawdź pisownię i dodaj miejscowość.",
  parcel_not_found: "Nie znaleźliśmy działki pod tym adresem.",
  lookup_unavailable: "Ewidencja gruntów nie odpowiada. Spróbuj ponownie za chwilę.",
  plan_not_found: "Nie znaleźliśmy tego ogrodu.",
  plan_unreadable: "Nie da się odczytać pliku tego ogrodu.",
  buildings_pending: "Szukamy jeszcze budynków. Spróbuj za chwilę.",
  utility_map_not_found: "Coś poszło nie tak. Spróbuj ponownie.",
  aerial_photo_not_found: "Coś poszło nie tak. Spróbuj ponownie.",
  pump_preset_not_found: "Coś poszło nie tak. Spróbuj ponownie.",
  source_missing: "Coś poszło nie tak. Spróbuj ponownie.",
  garden_blocked: "Coś poszło nie tak. Spróbuj ponownie.",
  supply_missing: "Coś poszło nie tak. Spróbuj ponownie.",
  supply_pressure_too_low: "Coś poszło nie tak. Spróbuj ponownie.",
  supply_flow_too_low: "Coś poszło nie tak. Spróbuj ponownie.",
  solve_running: "Coś poszło nie tak. Spróbuj ponownie.",
  job_not_found: "Coś poszło nie tak. Spróbuj ponownie.",
  no_layers: "Coś poszło nie tak. Spróbuj ponownie.",
  plan_stale: "Coś poszło nie tak. Spróbuj ponownie.",
  nozzle_unknown: "Coś poszło nie tak. Spróbuj ponownie.",
  arc_unavailable: "Coś poszło nie tak. Spróbuj ponownie.",
  throw_out_of_range: "Coś poszło nie tak. Spróbuj ponownie.",
  head_ids_repeat: "Coś poszło nie tak. Spróbuj ponownie.",
  nozzle_missing: "Coś poszło nie tak. Spróbuj ponownie.",
  head_unknown: "Coś poszło nie tak. Spróbuj ponownie.",
  head_in_two_zones: "Coś poszło nie tak. Spróbuj ponownie.",
  zones_missing: "Coś poszło nie tak. Spróbuj ponownie.",
  pipes_invalid: "Coś poszło nie tak. Spróbuj ponownie.",
  offline: "Brak połączenia z planerem. Sprawdź, czy jest uruchomiony.",
  unknown: "Coś poszło nie tak. Spróbuj ponownie.",
};

const areaFormat = new Intl.NumberFormat("pl-PL", { maximumFractionDigits: 0 });

// The Adres step: find the parcel for an address, or look up a different one later.
export function Adres({ plan, api, onPlan, onNext }: Props) {
  const [editing, setEditing] = useState(plan === null);
  const [draft, setDraft] = useState(plan?.address.typed ?? "");
  const [searching, setSearching] = useState(false);
  const [failure, setFailure] = useState<ErrorCode | null>(null);
  const [confirming, setConfirming] = useState(false);

  async function lookUp() {
    setConfirming(false);
    setSearching(true);
    setFailure(null);
    try {
      const address = draft.trim();
      onPlan(plan === null ? await api.createPlan(address) : await api.lookUpAgain(plan.id, address));
      setEditing(false);
    } catch (error) {
      setFailure(error instanceof ApiError ? error.code : "unknown");
    } finally {
      setSearching(false);
    }
  }

  function submit(event: FormEvent) {
    event.preventDefault();
    if (plan !== null && changingAddressDiscardsWork(plan)) setConfirming(true);
    else void lookUp();
  }

  if (searching) {
    return (
      <section>
        <h3>Gdzie jest Twój ogród?</h3>
        <p>
          <span className="pulse" />
          Szukamy działki w ewidencji gruntów…
        </p>
      </section>
    );
  }

  if (editing || plan === null) {
    return (
      <section>
        <h3>Gdzie jest Twój ogród?</h3>
        <p className="muted">Wpisz adres, a znajdziemy granice działki w ewidencji gruntów.</p>
        <form onSubmit={submit}>
          <div className="field">
            <label htmlFor="address">Adres</label>
            <input
              id="address"
              value={draft}
              placeholder="np. Czernica, Kolejowa 3"
              onChange={(event) => setDraft(event.target.value)}
              autoFocus
            />
          </div>
          {failure && <p className="notice notice--danger">{FAILURES[failure]}</p>}
          <div className="row">
            <button type="submit" className="btn btn--primary" disabled={draft.trim() === ""}>
              Szukaj działki
            </button>
            {plan !== null && (
              <button
                type="button"
                className="btn"
                onClick={() => {
                  setEditing(false);
                  setFailure(null);
                }}
              >
                Anuluj
              </button>
            )}
          </div>
        </form>
        {confirming && (
          <ConfirmDialog
            title="Zmienić adres?"
            confirmLabel="Zmień adres i zacznij od nowa"
            onConfirm={() => void lookUp()}
            onCancel={() => setConfirming(false)}
          >
            <p>
              Wczytamy działkę dla nowego adresu. Narysowane kształty, ujęcie wody i plan zostaną
              usunięte.
            </p>
          </ConfirmDialog>
        )}
      </section>
    );
  }

  return (
    <section>
      <h3>Znaleźliśmy działkę</h3>
      <div className="row row--spread">
        <div className="stack">
          <b>{plan.address.matched}</b>
          <span className="muted">Powierzchnia działki: {areaFormat.format(plan.parcelAreaM2)} m²</span>
        </div>
        <button
          className="btn btn--small"
          onClick={() => {
            setDraft(plan.address.typed);
            setEditing(true);
          }}
        >
          Zmień adres
        </button>
      </div>
      <p className="muted small section">Żółta linia na mapie to granica działki z ewidencji gruntów.</p>
      {plan.stages.buildings === "pending" && (
        <p className="muted small">
          <span className="pulse" />
          Szukamy budynków…
        </p>
      )}
      {plan.stages.utility === "pending" && (
        <p className="muted small">
          <span className="pulse" />
          Szukamy sieci uzbrojenia…
        </p>
      )}
      <button className="btn btn--primary btn--block section" disabled={plan.stages.buildings === "pending"} onClick={onNext}>
        Dalej: opisz ogród
      </button>
      {plan.importNotice !== null && (
        <p className="notice notice--warn small">{IMPORT_NOTICE_TEXT}</p>
      )}
    </section>
  );
}
