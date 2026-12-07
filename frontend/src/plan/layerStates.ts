// The rules of the layers of a plan, pure so that each is tested
// without a map. The server holds the truth and answers with the states after every save; these rules
// say what the interface shows and asks before it sends.
import type { LayerId, LayerState, LayerStates, PlanLayers } from "../api/types";

// In derivation order: a layer is derived from the ones before it.
export const LAYERS: readonly LayerId[] = ["heads", "zones", "pipes"];

// The layers the Plan step holds; pipes have a step of their own.
const PLAN_LAYERS: readonly LayerId[] = ["heads", "zones"];

// What "Wyznacz … ponownie" on a layer derives: a new solve gives heads, zones and no pipes; cutting the zones again
// leaves the heads and the pipes alone; laying the pipes changes nothing else.
const DERIVED_WITH: Record<LayerId, LayerId[]> = {
  heads: ["heads", "zones", "pipes"],
  zones: ["zones"],
  pipes: ["pipes"],
};

// The edited layers whose changes "Wyznacz … ponownie" on `layer` loses: that layer and what is derived with it.
// The owner is asked first, so none means no dialog.
export function lostByRederiving(states: LayerStates, layer: LayerId): LayerId[] {
  return LAYERS.filter((lost) => DERIVED_WITH[layer].includes(lost) && states[lost] === "edited");
}

// The edited layers a new solve loses.
export function lostByPlanningAgain(states: LayerStates): LayerId[] {
  return lostByRederiving(states, LAYERS[0]);
}

// A change to the garden or the supply after a plan exists makes it stale: drawn grey and not edited until the
// owner plans again. Which layers were edited is kept, for the dialog that then asks before planning again.
export function afterGardenOrSupplyChange(layers: PlanLayers | null): PlanLayers | null {
  return layers === null ? null : { ...layers, stale: true };
}

const NAMES: Record<LayerId, string> = { heads: "Zraszacze", zones: "Sekcje", pipes: "Rury" };

export function layerName(layer: LayerId): string {
  return NAMES[layer];
}

const STATE_LABELS: Record<LayerState, string> = { auto: "automatycznie", edited: "edytowane ręcznie" };

export function stateLabel(state: LayerState): string {
  return STATE_LABELS[state];
}

// Whether the owner has edited the heads or the zones: what the Plan chip on the rail calls "edytowany". Pipes have
// the Rury chip.
export function isEdited(states: LayerStates): boolean {
  return PLAN_LAYERS.some((layer) => states[layer] === "edited");
}
