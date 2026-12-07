import type { Plan, ShoppingItem } from "../api/types";
import { dateText, plnText, unpricedNote } from "../plan/acceptance";

interface Props {
  plan: Plan;
  // The plan is being accepted.
  busy: boolean;
  // Accepts the plan again, after the dialog when there is something to check.
  onAccept: () => void;
}

const acceptedFormat = new Intl.DateTimeFormat("pl-PL", { dateStyle: "short", timeStyle: "short" });

function Price({ item }: { item: ShoppingItem }) {
  if (item.unitPricePln === null) return <span className="muted">brak ceny</span>;
  return (
    <>
      {item.url !== null && item.shop !== null ? (
        <a className="small" href={item.url} target="_blank" rel="noopener noreferrer">
          {item.shop}
        </a>
      ) : null}{" "}
      <span className="muted small">
        {plnText(item.unitPricePln)} za {item.unit}
        {item.checkedOn !== null && `, cena z ${dateText(item.checkedOn)}`}
      </span>
    </>
  );
}

// The Zakupy step: the plan's shopping list as it was priced when the plan was accepted. Parts the catalog has no price for
// are listed and counted, never priced.
export function Zakupy({ plan, busy, onAccept }: Props) {
  const acceptance = plan.acceptance;
  if (acceptance === null) {
    return (
      <section>
        <h3>Lista zakupów</h3>
        <p className="muted">Zaakceptuj plan, aby zobaczyć listę.</p>
        <button className="btn btn--primary btn--block section" disabled={busy || plan.layers === null} onClick={onAccept}>
          Zaakceptuj plan
        </button>
      </section>
    );
  }
  const { list } = acceptance;
  const note = unpricedNote(list.unpricedCount);
  return (
    <section>
      <h3>Lista zakupów</h3>
      {acceptance.stale ? (
        <div className="notice notice--stale">
          <b>Lista jest nieaktualna</b> — plan zmienił się po akceptacji.
          <div className="row">
            <button className="btn btn--primary btn--small" disabled={busy} onClick={onAccept}>
              Zaakceptuj ponownie
            </button>
          </div>
        </div>
      ) : (
        <p className="muted small">Plan zaakceptowany {acceptedFormat.format(new Date(acceptance.acceptedAt))}.</p>
      )}
      <table className={`shopping${acceptance.stale ? " shopping--stale" : ""}`}>
        <thead>
          <tr>
            <th>Część</th>
            <th className="num">Ilość</th>
            <th className="num">Razem</th>
          </tr>
        </thead>
        <tbody>
          {list.groups.map((group) => [
            <tr key={group.name} className="group">
              <th colSpan={3}>{group.name}</th>
            </tr>,
            ...group.items.map((item) => (
              <tr key={`${group.name} ${item.name}`}>
                <td>
                  {item.name}
                  <br />
                  <Price item={item} />
                </td>
                <td className="num">
                  {item.quantity} {item.unit}
                </td>
                <td className="num">{item.unitPricePln === null ? "—" : plnText(item.quantity * item.unitPricePln)}</td>
              </tr>
            )),
          ])}
          <tr className="group total">
            <th colSpan={2}>Razem</th>
            <td className="num">{plnText(list.totalPln)}</td>
          </tr>
        </tbody>
      </table>
      {note !== null && <p className="muted small">{note}</p>}
      <p className="muted small">Najedź na zraszacz na mapie, aby zobaczyć, z jakich części się składa.</p>
    </section>
  );
}
