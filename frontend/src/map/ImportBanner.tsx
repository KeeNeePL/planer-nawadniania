import { IMPORT_NOTICE_TEXT } from "../plan/importNotice";

interface Props {
  // How many of the shapes came from the cadastre.
  imported: number;
  // Set when the import did not see everything.
  notice: string | null;
  onDismiss: () => void;
}

// Over the map in the Ogród step: what the cadastre added, to be checked against the photo.
export function ImportBanner({ imported, notice, onDismiss }: Props) {
  return (
    <div className="map-banner" role="status">
      <div>
        <p>
          <b>{headline(imported)}</b>
        </p>
        {imported > 0 && <p className="small">Sprawdź, czy zgadza się ze zdjęciem — możesz go poprawić albo usunąć.</p>}
        {notice !== null && <p className="small muted">{IMPORT_NOTICE_TEXT}</p>}
      </div>
      <button className="link" onClick={onDismiss} title="Zamknij" aria-label="Zamknij">
        ✕
      </button>
    </div>
  );
}

function headline(imported: number): string {
  if (imported === 0) return "Nie znaleźliśmy budynków w ewidencji gruntów.";
  const noun = imported === 1 ? "budynek" : imported < 5 ? "budynki" : "budynków";
  return `Z ewidencji gruntów dodaliśmy ${imported} ${noun} (przerywana linia).`;
}
