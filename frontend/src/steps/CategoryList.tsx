import { useId } from "react";
import type { Category } from "../api/types";
import { CATEGORIES, CATEGORY_ORDER } from "../plan/categories";

interface Props {
  current: Category | null;
  onPick: (category: Category) => void;
}

// The four kinds a shape can be, each with a hint about what it means for the plan.
export function CategoryList({ current, onPick }: Props) {
  return (
    <div className="category-list" role="group">
      {CATEGORY_ORDER.map((id) => (
        <button
          key={id}
          type="button"
          className={`category-option${current === id ? " on" : ""}`}
          aria-pressed={current === null ? undefined : current === id}
          onClick={() => onPick(id)}
        >
          <span className="swatch" style={{ background: CATEGORIES[id].fill }} />
          <span>
            <b>{CATEGORIES[id].label}</b>
            <small>{CATEGORIES[id].hint}</small>
          </span>
        </button>
      ))}
    </div>
  );
}

// Asks what a finished drawing is. Dismissing it, by any way, discards the shape.
export function CategoryDialog({ onPick, onDiscard }: { onPick: (category: Category) => void; onDiscard: () => void }) {
  const titleId = useId();
  return (
    <div className="modal-backdrop" onClick={onDiscard}>
      <div
        className="modal"
        role="dialog"
        aria-modal="true"
        aria-labelledby={titleId}
        onClick={(event) => event.stopPropagation()}
        onKeyDown={(event) => event.key === "Escape" && onDiscard()}
      >
        <h3 id={titleId}>Co to jest?</h3>
        <CategoryList current={null} onPick={onPick} />
        <div className="modal__actions">
          <button className="btn" onClick={onDiscard} autoFocus>
            Odrzuć kształt
          </button>
        </div>
      </div>
    </div>
  );
}
