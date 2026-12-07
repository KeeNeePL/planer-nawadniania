import type { Layout, Zone } from "../api/types";

// Colours that tell neighbouring zones apart on the satellite photo; a plan with more zones than
// colours takes them again from the start. Each stays legible on both green lawn and grey paving.
const ZONE_COLORS = [
  "#e6194b", "#3d85c6", "#f58231", "#6a3d9a", "#00a6a6", "#b8860b", "#d81b60", "#1b7837", "#7f7f00", "#8c564b",
];

export function zoneColor(number: number): string {
  return ZONE_COLORS[(number - 1) % ZONE_COLORS.length];
}

// The number of the zone each head is in, by head id. A head in no zone, as in a plan made before
// zoning, is not in it.
export function zoneNumbers(layout: Layout): Map<string, number> {
  const numbers = new Map<string, number>();
  for (const zone of layout.zones) for (const id of zone.headIds) numbers.set(id, zone.number);
  return numbers;
}

const FAMILY_NAMES: Record<string, string> = {
  "mp-rotator": "MP Rotator",
  mp800: "MP800",
  "pro-high-efficiency": "Pro Spray High Efficiency",
  "pro-adjustable": "Pro Spray regulowana",
};

// A nozzle family as the owner reads it; one the interface does not know is shown as the catalog names it.
export function familyName(family: string): string {
  return FAMILY_NAMES[family] ?? family;
}

const decimal = new Intl.NumberFormat("pl-PL", { maximumFractionDigits: 1 });

export function formatFlow(lpm: number): string {
  return `${decimal.format(lpm)} l/min`;
}

// A length of pipe, "12,5 m".
export function formatLength(meters: number): string {
  return `${decimal.format(meters)} m`;
}

export function formatPressure(bar: number | null): string {
  return bar === null ? "ciśnienie nieznane" : `${decimal.format(bar)} bar`;
}

// The rates a zone's heads apply, "10–12 mm/h", or one number when they are all alike; nothing when the
// catalog states none.
export function formatRates(zone: Zone): string | null {
  const { precipSquareMinMmh: low, precipSquareMaxMmh: high } = zone;
  if (low === null || high === null) return null;
  const [first, last] = [decimal.format(low), decimal.format(high)];
  return first === last ? `${first} mm/h` : `${first}–${last} mm/h`;
}

// How much of the flow a zone may draw it does, from 0 to above 1 should a head alone exceed it.
export function flowShare(zone: Zone, limitLpm: number | null): number | null {
  return limitLpm === null || limitLpm <= 0 ? null : zone.flowLpm / limitLpm;
}

// The two layers of a plan the Plan step can show: the heads, and the zones they are cut into.
export type PlanLayer = "zraszacze" | "strefy";

// "1 zraszacz", "2 zraszacze", "5 zraszaczy", "12 zraszaczy", "22 zraszacze".
export function headCount(count: number): string {
  const lastTwo = count % 100;
  const last = count % 10;
  if (count === 1) return "1 zraszacz";
  if (last >= 2 && last <= 4 && !(lastTwo >= 12 && lastTwo <= 14)) return `${count} zraszacze`;
  return `${count} zraszaczy`;
}
