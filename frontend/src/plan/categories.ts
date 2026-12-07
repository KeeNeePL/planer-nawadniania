import type { Category } from "../api/types";

// What each kind of shape is called, what it means for the plan, and how it is drawn.
export const CATEGORIES: Record<Category, { label: string; hint: string; stroke: string; fill: string; fillOpacity: number }> = {
  bed: {
    label: "Rabata",
    hint: "Nie podlewamy jej. Rury mogą pod nią biec.",
    stroke: "#2e7d32",
    fill: "#66bb6a",
    fillOpacity: 0.4,
  },
  hardscape: {
    label: "Nawierzchnia",
    hint: "Nie podlewamy. Rury mogą pod nią biec, ale trzeba ją rozebrać.",
    stroke: "#546e7a",
    fill: "#b0bec5",
    fillOpacity: 0.4,
  },
  building: {
    label: "Budynek",
    hint: "Nie podlewamy i nie prowadzimy pod nim rur.",
    stroke: "#8e2b1e",
    fill: "#d9776a",
    fillOpacity: 0.4,
  },
  outside: {
    label: "Poza ogrodem",
    hint: "Pomijamy ten fragment całkowicie — jakby należał do sąsiada.",
    stroke: "#263238",
    fill: "#263238",
    fillOpacity: 0.55,
  },
};

export const CATEGORY_ORDER = Object.keys(CATEGORIES) as Category[];
