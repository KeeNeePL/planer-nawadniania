// What accepting a plan comes to on the client: the warnings the dialog lists, when the shopping list
// is out of date, and the words around prices. The server holds the rules; this is what the interface shows of them.
import type { Acceptance, Head, PlanWarning } from "../api/types";

// The dialog lists this many warnings and counts the rest.
const LISTED = 6;

export function previewWarnings(warnings: PlanWarning[]): { listed: string[]; more: number } {
  return { listed: warnings.slice(0, LISTED).map((warning) => warning.text), more: Math.max(0, warnings.length - LISTED) };
}

// Any change to the plan after it was accepted makes the list out of date, until the owner accepts it again.
export function afterPlanChange(acceptance: Acceptance | null): Acceptance | null {
  return acceptance === null ? null : { ...acceptance, stale: true };
}

// "1 pozycja", "2 pozycje", "5 pozycji", "22 pozycje".
function positions(count: number): string {
  const last = count % 10;
  const form = count === 1 ? "pozycja" : last >= 2 && last <= 4 && (count % 100 < 12 || count % 100 > 14) ? "pozycje" : "pozycji";
  return `${count} ${form}`;
}

// The note under the total: how many lines have no price, and that the total leaves them out. Null when none.
export function unpricedNote(count: number): string | null {
  return count === 0 ? null : `${positions(count)} bez ceny — nie wliczono ${count === 1 ? "jej" : "ich"} do sumy.`;
}

// The parts a head is made of, for the tooltip on the map: its nozzle, its body and the zone it is in.
export function headParts(head: Head, zoneNumber: number | null): string[] {
  const nozzle = head.family === "" ? `Dysza ${head.nozzleId}` : `Dysza ${head.nozzleId} (${head.family})`;
  return [nozzle, "Korpus zraszacza", ...(zoneNumber === null ? [] : [`Sekcja ${zoneNumber}`])];
}

// A date the server sends as 2026-10-02, as Poles write it: 2.10.2026.
export function dateText(isoDate: string): string {
  const [year, month, day] = isoDate.split("-").map(Number);
  return `${day}.${month}.${year}`;
}

const money = new Intl.NumberFormat("pl-PL", { style: "currency", currency: "PLN" });

export function plnText(pln: number): string {
  return money.format(pln);
}
