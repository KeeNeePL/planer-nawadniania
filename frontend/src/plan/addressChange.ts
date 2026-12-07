import type { Plan } from "../api/types";

// Looking the address up again starts the garden over. Warn first when that throws away
// something the user did: a drawn shape, the placed source, or a plan.
export function changingAddressDiscardsWork(plan: Plan): boolean {
  const { shapes, source } = plan.garden;
  return shapes.some((shape) => shape.sourceId === null) || source !== null || plan.layers !== null;
}
