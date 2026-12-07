import { useEffect } from "react";
import { canUndo, type ShapeMode } from "../plan/gardenEditor";
import { CATEGORIES } from "../plan/categories";
import type { GardenEditor } from "../plan/useGardenEditor";
import { CategoryDialog, CategoryList } from "./CategoryList";

const MODES: { id: ShapeMode; label: string; hint: string }[] = [
  {
    id: "points",
    label: "Punkty",
    hint: "Przeciągaj punkty, aby zmienić kształt. Przeciągnij punkt w połowie krawędzi, aby dodać narożnik; kliknij punkt prawym przyciskiem, aby go usunąć.",
  },
  { id: "move", label: "Przesuń", hint: "Przeciągnij kształt w nowe miejsce." },
  { id: "rotate", label: "Obróć", hint: "Przeciągnij narożnik, aby obrócić kształt." },
];

const areaFormat = new Intl.NumberFormat("pl-PL", { maximumFractionDigits: 0 });

interface Props {
  editor: GardenEditor;
}

function typingIn(target: EventTarget | null): boolean {
  return target instanceof HTMLElement && (target.isContentEditable || ["INPUT", "TEXTAREA", "SELECT"].includes(target.tagName));
}

// The Ogród step: mark everything that is not lawn, say what each shape is, place the source.
export function Ogrod({ editor }: Props) {
  const { state, dispatch, issues, lawnAreaM2, saveFailed } = editor;
  const { garden, selectedId, mode, tool, pending } = state;
  const selected = garden.shapes.find((shape) => shape.id === selectedId) ?? null;
  const importedCount = garden.shapes.filter((shape) => shape.sourceId !== null).length;
  const selectedHint = MODES.find((entry) => entry.id === mode)?.hint;

  useEffect(() => {
    function onKey(event: KeyboardEvent) {
      if (pending !== null || typingIn(event.target)) return;
      if (event.key === "Escape") dispatch({ type: "escape" });
      else if ((event.key === "Delete" || event.key === "Backspace") && selectedId !== null) {
        dispatch({ type: "remove", id: selectedId });
      } else if ((event.ctrlKey || event.metaKey) && event.key.toLowerCase() === "z") {
        event.preventDefault();
        dispatch({ type: "undo" });
      }
    }
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [dispatch, pending, selectedId]);

  return (
    <section>
      <h3>Opisz swój ogród</h3>
      <p className="muted">Zaznacz wszystko, czego nie podlewamy. Reszta działki to trawnik.</p>
      <div className="stat-grid">
        <div className="stat">
          <div className="stat__value">{lawnAreaM2 === null ? "—" : `${areaFormat.format(lawnAreaM2)} m²`}</div>
          <div className="stat__label">Trawnik do podlania</div>
        </div>
        <div className="stat">
          <div className="stat__value">{garden.source === null ? "—" : "✓"}</div>
          <div className="stat__label">Ujęcie wody</div>
        </div>
      </div>

      <div className="stack">
        <button
          className={`btn${tool === "draw" ? " btn--active" : ""}`}
          aria-pressed={tool === "draw"}
          onClick={() => dispatch({ type: "tool", tool: "draw" })}
        >
          ✏️ Narysuj kształt
        </button>
        <button
          className={`btn${tool === "edit" || selected !== null ? " btn--active" : ""}`}
          aria-pressed={tool === "edit" || selected !== null}
          onClick={() => (selected !== null ? dispatch({ type: "select", id: null }) : dispatch({ type: "tool", tool: "edit" }))}
        >
          🔧 Edytuj kształt
        </button>
        <button
          className={`btn${tool === "source" ? " btn--active" : ""}`}
          aria-pressed={tool === "source"}
          onClick={() => dispatch({ type: "tool", tool: "source" })}
        >
          💧 {garden.source === null ? "Postaw ujęcie wody" : "Przestaw ujęcie wody"}
        </button>
        <div className="row">
          <button className="btn btn--small" disabled={!canUndo(state)} onClick={() => dispatch({ type: "undo" })}>
            ↶ Cofnij
          </button>
        </div>
      </div>

      {tool === "draw" && (
        <p className="notice notice--info small">
          Klikaj kolejne narożniki na mapie. Kliknij pierwszy punkt, aby zamknąć kształt. Krawędzie przyciągają się do granicy
          działki. Esc przerywa.
        </p>
      )}
      {tool === "source" && <p className="notice notice--info small">Kliknij na mapie miejsce kranu albo pompy.</p>}
      {tool === "edit" && selected === null && (
        <p className="notice notice--info small">Kliknij kształt na mapie, który chcesz poprawić.</p>
      )}

      {selected !== null && (
        <div className="section" aria-label="Zaznaczony kształt">
          <h3>Zaznaczony kształt</h3>
          {selected.sourceId !== null && (
            <p className="notice notice--info small">
              Zaimportowany z ewidencji gruntów. Sprawdź go ze zdjęciem — możesz go poprawić, zmienić rodzaj albo usunąć.
            </p>
          )}
          <div className="segmented" role="group" aria-label="Sposób edycji">
            {MODES.map((entry) => (
              <button
                key={entry.id}
                className={mode === entry.id ? "on" : ""}
                aria-pressed={mode === entry.id}
                onClick={() => dispatch({ type: "mode", mode: entry.id })}
              >
                {entry.label}
              </button>
            ))}
          </div>
          <p className="muted small">{selectedHint}</p>
          <p className="small">
            <b>Rodzaj</b>
          </p>
          <CategoryList current={selected.category} onPick={(category) => dispatch({ type: "category", id: selected.id, category })} />
          <button className="btn btn--danger btn--small section" onClick={() => dispatch({ type: "remove", id: selected.id })}>
            Usuń kształt
          </button>
        </div>
      )}

      {saveFailed && (
        <p className="notice notice--danger small">Nie udało się zapisać ostatniej zmiany. Zapiszemy ją przy następnej.</p>
      )}
      {(issues.length > 0 || garden.source === null) && (
        <div className="section">
          {issues.map((issue, index) => (
            <div key={`${issue.kind}-${issue.shapeId ?? "garden"}-${index}`} className="notice notice--warn small">
              <b>{issue.blocking ? "Blokuje plan: " : "Do sprawdzenia: "}</b>
              {issue.text}
            </div>
          ))}
          {garden.source === null && (
            <div className="notice notice--info small">Postaw ujęcie wody — bez niego nie da się poprowadzić rur.</div>
          )}
        </div>
      )}

      <div className="section">
        <h3>Kształty ({garden.shapes.length})</h3>
        <div className="stack">
          {garden.shapes.map((shape) => (
            <button
              key={shape.id}
              className={`category-option${shape.id === selectedId ? " on" : ""}`}
              onClick={() => dispatch({ type: "select", id: shape.id })}
            >
              <span className="swatch" style={{ background: CATEGORIES[shape.category].fill }} />
              <span>
                {CATEGORIES[shape.category].label}
                {shape.sourceId !== null && <small> z ewidencji gruntów</small>}
              </span>
            </button>
          ))}
          {garden.shapes.length === 0 && <p className="muted small">Jeszcze nic nie zaznaczono.</p>}
        </div>
        {importedCount > 0 && <p className="muted small">Linia przerywana to kształty z ewidencji gruntów.</p>}
      </div>

      {pending !== null && (
        <CategoryDialog
          onPick={(category) => dispatch({ type: "classify", category })}
          onDiscard={() => dispatch({ type: "discard" })}
        />
      )}
    </section>
  );
}
