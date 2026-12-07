import type { Layout } from "../api/types";
import type { Solve } from "../plan/useSolve";

const pln = new Intl.NumberFormat("pl-PL", { style: "currency", currency: "PLN" });
const squareMetres = new Intl.NumberFormat("pl-PL", { maximumFractionDigits: 1 });

// What a layout costs, how many heads it has, how much lawn it leaves dry and how much only one head waters.
// Without a layout, dashes.
export function LayoutStats({ layout }: { layout: Layout | null }) {
  return (
    <div className="stat-grid">
      <div className="stat">
        <div className="stat__value">{layout === null ? "—" : pln.format(layout.costPln)}</div>
        <div className="stat__label">Zraszacze i dysze</div>
      </div>
      <div className="stat">
        <div className="stat__value">{layout === null ? "—" : layout.heads.length}</div>
        <div className="stat__label">Zraszaczy</div>
      </div>
      <div className="stat">
        <div className="stat__value">{layout === null ? "—" : `${squareMetres.format(layout.dryAreaM2)} m²`}</div>
        <div className="stat__label">Suchy trawnik</div>
      </div>
      <div className="stat">
        <div className="stat__value">{layout === null ? "—" : `${squareMetres.format(layout.onceAreaM2)} m²`}</div>
        <div className="stat__label">Podlane raz</div>
      </div>
    </div>
  );
}

// Abandon the solve. Shown in the map panel and in the side panel.
export function CancelSolveButton({ solve }: { solve: Solve }) {
  return (
    <button className="btn" disabled={solve.phase !== "running"} onClick={solve.cancel}>
      Przerwij
    </button>
  );
}

// Over the map while a solve runs: that planning is under way, and the way out.
export function SolvePanel({ solve }: { solve: Solve }) {
  return (
    <div className="solve-panel" role="status">
      <div>
        <span className="pulse" />
        <b>Układamy plan…</b>
      </div>
      <div className="row row--spread">
        <span className="muted small">Edycja odblokuje się po zakończeniu.</span>
        <CancelSolveButton solve={solve} />
      </div>
    </div>
  );
}
