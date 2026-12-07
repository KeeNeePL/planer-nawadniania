import { useId, type ReactNode } from "react";

interface Props {
  title: string;
  children: ReactNode;
  confirmLabel: string;
  // What the button that leaves the dialog says; "Anuluj" unless the dialog has a better word for it.
  cancelLabel?: string;
  danger?: boolean;
  onConfirm: () => void;
  onCancel: () => void;
}

export function ConfirmDialog({ title, children, confirmLabel, cancelLabel = "Anuluj", danger, onConfirm, onCancel }: Props) {
  const titleId = useId();
  return (
    <div className="modal-backdrop" onClick={onCancel}>
      <div
        className="modal"
        role="dialog"
        aria-modal="true"
        aria-labelledby={titleId}
        onClick={(event) => event.stopPropagation()}
        onKeyDown={(event) => event.key === "Escape" && onCancel()}
      >
        <h3 id={titleId}>{title}</h3>
        {children}
        <div className="modal__actions">
          <button className="btn" onClick={onCancel} autoFocus>
            {cancelLabel}
          </button>
          <button className={danger ? "btn btn--danger" : "btn btn--primary"} onClick={onConfirm}>
            {confirmLabel}
          </button>
        </div>
      </div>
    </div>
  );
}
