// The Zasilanie form as plain logic: what the owner typed, what it asks of the server, and what
// is wrong with it. The flow and pressure a request gives are worked out by the server.
import type { Supply, SupplyShortfall, SupplyRequest } from "../api/types";

const numberFormat = new Intl.NumberFormat("pl-PL", { maximumFractionDigits: 1 });

export const flowText = (flowLpm: number) => `${numberFormat.format(flowLpm)} l/min`;
export const pressureText = (pressureBar: number) => `${numberFormat.format(pressureBar)} bar`;

// Why no sprinkler type of the catalog runs on a supply, in the owner's terms.
export function supplyShortfallText(shortfall: SupplyShortfall): string {
  return shortfall.kind === "pressure_too_low"
    ? `Ciśnienie jest za niskie: żadna dysza z katalogu nie pracuje poniżej ${pressureText(shortfall.needed)}.`
    : `Wydajność jest za mała: najmniejsza dysza z katalogu potrzebuje zasilania o wydajności co najmniej ${flowText(shortfall.needed)}.`;
}

// Mains pressure is not measured by a bucket test, so the form assumes one, in bar, and says so.
const ASSUMED_MAINS_PRESSURE = "3";

// What is in the fields. Each mode keeps its own, so switching back finds what was typed.
export interface SupplyDraft {
  mode: SupplyRequest["mode"];
  bucketSeconds: string;
  mainsPressureBar: string;
  presetId: string | null;
  flowLpm: string;
  knownPressureBar: string;
}

interface SupplyErrors {
  bucketSeconds?: string;
  pressureBar?: string;
  flowLpm?: string;
  preset?: string;
}

interface SupplyCheck {
  // Null while a field is wrong or empty.
  request: SupplyRequest | null;
  errors: SupplyErrors;
}

const MISSING = "Podaj wartość.";
const NOT_A_NUMBER = "Wpisz liczbę, np. 2,5.";
const NOT_POSITIVE = "Wpisz liczbę większą od zera.";

// The range the server accepts for each entry (src/planner_api/schemas.py).
const BUCKET_SECONDS = { min: 1, max: 3600 };
const FLOW_LPM = { min: 0.1, max: 1000 };
const PRESSURE_BAR = { min: 0.1, max: 25 };

const polish = new Intl.NumberFormat("pl-PL");

interface Range {
  min: number;
  max: number;
}

// A number as typed, with a comma or a point, within its range; otherwise the message for the field.
function inRange(text: string, { min, max }: Range): number | string {
  const trimmed = text.trim();
  if (trimmed === "") return MISSING;
  if (!/^-?\d+([.,]\d+)?$/.test(trimmed)) return NOT_A_NUMBER;
  const value = Number(trimmed.replace(",", "."));
  if (value <= 0) return NOT_POSITIVE;
  if (value < min || value > max) return `Wpisz liczbę od ${polish.format(min)} do ${polish.format(max)}.`;
  return value;
}

export function checkSupply(draft: SupplyDraft): SupplyCheck {
  if (draft.mode === "pump") {
    if (draft.presetId === null) return { request: null, errors: { preset: "Wybierz pompę." } };
    return { request: { mode: "pump", presetId: draft.presetId }, errors: {} };
  }
  const mains = draft.mode === "mains";
  const pressure = inRange(mains ? draft.mainsPressureBar : draft.knownPressureBar, PRESSURE_BAR);
  // What the mode asks besides pressure: seconds for the bucket, or the flow itself.
  const measure = mains ? inRange(draft.bucketSeconds, BUCKET_SECONDS) : inRange(draft.flowLpm, FLOW_LPM);
  const errors: SupplyErrors = {};
  if (typeof measure === "string") errors[mains ? "bucketSeconds" : "flowLpm"] = measure;
  if (typeof pressure === "string") errors.pressureBar = pressure;
  if (typeof measure === "string" || typeof pressure === "string") return { request: null, errors };
  return {
    request: mains
      ? { mode: "mains", bucketSeconds: measure, pressureBar: pressure }
      : { mode: "known", flowLpm: measure, pressureBar: pressure },
    errors,
  };
}

// The entry behind a saved supply, as it would be sent again.
export function requestFromSupply(supply: Supply): SupplyRequest {
  switch (supply.mode) {
    case "mains":
      return { mode: "mains", bucketSeconds: supply.bucketSeconds, pressureBar: supply.pressureBar };
    case "pump":
      return { mode: "pump", presetId: supply.presetId };
    case "known":
      return { mode: "known", flowLpm: supply.flowLpm, pressureBar: supply.pressureBar };
  }
}

export function sameSupplyRequest(a: SupplyRequest | null, b: SupplyRequest | null): boolean {
  return a !== null && b !== null && JSON.stringify(a) === JSON.stringify(b);
}

const EMPTY: SupplyDraft = {
  mode: "mains",
  bucketSeconds: "",
  mainsPressureBar: ASSUMED_MAINS_PRESSURE,
  presetId: null,
  flowLpm: "",
  knownPressureBar: "",
};

// The form as it opens: empty, or showing the supply saved with the plan.
export function draftFromSupply(supply: Supply | null): SupplyDraft {
  if (supply === null) return EMPTY;
  switch (supply.mode) {
    case "mains":
      return { ...EMPTY, mode: "mains", bucketSeconds: String(supply.bucketSeconds), mainsPressureBar: String(supply.pressureBar) };
    case "pump":
      return { ...EMPTY, mode: "pump", presetId: supply.presetId };
    case "known":
      return { ...EMPTY, mode: "known", flowLpm: String(supply.flowLpm), knownPressureBar: String(supply.pressureBar) };
  }
}
