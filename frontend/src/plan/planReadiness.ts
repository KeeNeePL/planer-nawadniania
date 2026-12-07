import type { GardenIssue, Plan } from "../api/types";

// What "Zaplanuj" says, or the server's refusal does, when no sprinkler type of the catalog runs on the supply.
export const SUPPLY_TOO_WEAK = "Zasilanie jest za słabe dla dysz z katalogu. Zmień je w kroku Zasilanie.";

// Why "Zaplanuj" cannot be pressed yet, or null when it can. The server checks the same things
// and refuses to start otherwise.
export function whatBlocksPlanning(plan: Plan, issues: GardenIssue[], source: Plan["garden"]["source"]): string | null {
  if (source === null) return "Postaw ujęcie wody w kroku Ogród.";
  if (issues.some((issue) => issue.blocking)) return "Popraw kształty w kroku Ogród.";
  if (plan.supply === null) return "Opisz zasilanie w kroku Zasilanie.";
  if (plan.supply.shortfall !== null) return SUPPLY_TOO_WEAK;
  return null;
}
