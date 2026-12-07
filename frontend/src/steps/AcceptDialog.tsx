import type { PlanWarning } from "../api/types";
import { previewWarnings } from "../plan/acceptance";
import { ConfirmDialog } from "../ui/ConfirmDialog";

interface Props {
  warnings: PlanWarning[];
  onAccept: () => void;
  onBack: () => void;
}

// What is worth checking before the shopping list, asked of the owner once; they can go back, or accept anyway, since
// the model does not know about the tree in the corner.
export function AcceptDialog({ warnings, onAccept, onBack }: Props) {
  const { listed, more } = previewWarnings(warnings);
  return (
    <ConfirmDialog title="Zanim przejdziesz do zakupów" confirmLabel="Akceptuję mimo to" cancelLabel="Wróć do edycji" onConfirm={onAccept} onCancel={onBack}>
      <p>W planie są rzeczy, które warto sprawdzić:</p>
      <ul className="warn-list">
        {listed.map((text, index) => (
          <li key={index}>{text}</li>
        ))}
        {more > 0 && <li>…i {more} innych</li>}
      </ul>
      <p className="muted small">Możesz zaakceptować plan mimo to — Ty znasz swój ogród najlepiej.</p>
    </ConfirmDialog>
  );
}
