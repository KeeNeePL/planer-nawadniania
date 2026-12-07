import { useCallback, useEffect, useState, type FormEvent } from "react";
import { ApiError, type PlannerApi } from "../api/client";
import type { PlanStatus, PlanSummary } from "../api/types";
import { ConfirmDialog } from "../ui/ConfirmDialog";

const STATUS: Record<PlanStatus, { label: string; chip: string }> = {
  describing: { label: "w trakcie opisu", chip: "chip" },
  planned: { label: "plan gotowy", chip: "chip" },
  accepted: { label: "plan zaakceptowany", chip: "chip chip--ok" },
  list_stale: { label: "lista zakupów nieaktualna", chip: "chip chip--warn" },
  damaged: { label: "uszkodzony", chip: "chip chip--warn" },
};

const lastChange = new Intl.DateTimeFormat("pl-PL", { dateStyle: "long", timeStyle: "short" });

type Listing = { state: "loading" } | { state: "failed"; offline: boolean } | { state: "ready"; plans: PlanSummary[] };

// The start screen: the saved gardens, newest first, to open, rename or delete, or a new one.
export function MojeOgrody({ api }: { api: PlannerApi }) {
  const [listing, setListing] = useState<Listing>({ state: "loading" });
  const [renaming, setRenaming] = useState<string | null>(null);
  const [deleting, setDeleting] = useState<PlanSummary | null>(null);
  const [problem, setProblem] = useState<{ id: string; text: string } | null>(null);

  const load = useCallback(() => {
    setListing({ state: "loading" });
    return api.listPlans().then(
      (plans) => setListing({ state: "ready", plans }),
      (error: unknown) => setListing({ state: "failed", offline: error instanceof ApiError && error.code === "offline" }),
    );
  }, [api]);

  useEffect(() => {
    void load();
  }, [load]);

  async function rename(plan: PlanSummary, name: string) {
    try {
      await api.renamePlan(plan.id, name);
      setRenaming(null);
      setProblem(null);
      await load();
    } catch (error) {
      setProblem({ id: plan.id, text: failureText(error, "Nie udało się zmienić nazwy. Spróbuj ponownie.") });
    }
  }

  async function remove(plan: PlanSummary) {
    setDeleting(null);
    try {
      await api.deletePlan(plan.id);
      setProblem(null);
    } catch (error) {
      // A plan that is already gone needs no deleting; anything else is shown on its row.
      if (!(error instanceof ApiError && error.code === "plan_not_found")) {
        setProblem({ id: plan.id, text: failureText(error, "Nie udało się usunąć ogrodu. Spróbuj ponownie.") });
      }
    }
    await load();
  }

  return (
    <main className="start start--list">
      <header className="start__header">
        <h1>Moje ogrody</h1>
        <a className="btn btn--primary" href="#/new">
          + Nowy ogród
        </a>
      </header>
      {listing.state === "loading" && <p className="muted">Wczytujemy ogrody…</p>}
      {listing.state === "failed" && (
        <div className="notice notice--danger">
          <p>
            {listing.offline
              ? OFFLINE
              : "Nie udało się wczytać ogrodów."}
          </p>
          <button className="btn btn--small" onClick={() => void load()}>
            Spróbuj ponownie
          </button>
        </div>
      )}
      {listing.state === "ready" && listing.plans.length === 0 && (
        <p className="muted">Nie masz jeszcze żadnego ogrodu. Zacznij od adresu działki.</p>
      )}
      {listing.state === "ready" && listing.plans.length > 0 && (
        <ul className="garden-list">
          {listing.plans.map((plan) => (
            <GardenCard
              key={plan.id}
              plan={plan}
              renaming={renaming === plan.id}
              problem={problem?.id === plan.id ? problem.text : null}
              onStartRename={() => {
                setProblem(null);
                setRenaming(plan.id);
              }}
              onCancelRename={() => {
                setProblem(null);
                setRenaming(null);
              }}
              onRename={(name) => void rename(plan, name)}
              onDelete={() => setDeleting(plan)}
            />
          ))}
        </ul>
      )}
      {deleting !== null && (
        <ConfirmDialog
          title={deleting.name === null ? "Usunąć uszkodzony ogród?" : `Usunąć ogród „${deleting.name}”?`}
          confirmLabel="Usuń ogród"
          danger
          onConfirm={() => void remove(deleting)}
          onCancel={() => setDeleting(null)}
        >
          <p>Tego nie da się cofnąć.</p>
        </ConfirmDialog>
      )}
    </main>
  );
}

const OFFLINE = "Brak połączenia z planerem. Sprawdź, czy jest uruchomiony.";

function failureText(error: unknown, fallback: string): string {
  if (error instanceof ApiError && error.code === "offline") return OFFLINE;
  return fallback;
}

interface CardProps {
  plan: PlanSummary;
  renaming: boolean;
  problem: string | null;
  onStartRename: () => void;
  onCancelRename: () => void;
  onRename: (name: string) => void;
  onDelete: () => void;
}

function GardenCard({ plan, renaming, problem, onStartRename, onCancelRename, onRename, onDelete }: CardProps) {
  const [draft, setDraft] = useState(plan.name ?? "");
  const status = STATUS[plan.status];
  const damaged = plan.status === "damaged";

  function submit(event: FormEvent) {
    event.preventDefault();
    if (draft.trim() !== "") onRename(draft.trim());
  }

  return (
    <li className={damaged ? "garden-card garden-card--damaged" : "garden-card"}>
      <div>
        {renaming ? (
          <form className="garden-card__rename" onSubmit={submit} onKeyDown={(event) => event.key === "Escape" && onCancelRename()}>
            <input aria-label="Nazwa ogrodu" value={draft} maxLength={100} onChange={(event) => setDraft(event.target.value)} autoFocus />
            <button type="submit" className="btn btn--primary btn--small" disabled={draft.trim() === ""}>
              Zapisz
            </button>
            <button type="button" className="btn btn--small" onClick={onCancelRename}>
              Anuluj
            </button>
          </form>
        ) : (
          <div className="garden-card__title">{damaged ? "Uszkodzony ogród" : plan.name}</div>
        )}
        <div className="garden-card__meta">
          <span className={status.chip}>{status.label}</span>
          {damaged ? (
            <span>Nie da się odczytać pliku tego ogrodu.</span>
          ) : (
            plan.address !== null && plan.address !== plan.name && <span>{plan.address}</span>
          )}
          <span>Zmieniono {lastChange.format(new Date(plan.updatedAt))}</span>
        </div>
      </div>
      <div className="garden-card__actions">
        {!damaged && (
          <>
            <a className="btn btn--primary" href={`#/plan/${plan.id}`}>
              Otwórz
            </a>
            <button className="btn" onClick={() => { setDraft(plan.name ?? ""); onStartRename(); }}>
              Zmień nazwę
            </button>
          </>
        )}
        <button className="btn" onClick={onDelete}>
          Usuń
        </button>
      </div>
      {problem !== null && <p className="notice notice--danger garden-card__error">{problem}</p>}
    </li>
  );
}
