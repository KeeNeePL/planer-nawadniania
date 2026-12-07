import { useEffect, useState } from "react";
import type { PlannerApi } from "../api/client";
import type { Plan, UtilitySnapshot } from "../api/types";

interface UtilityImage {
  type: string;
  url: string;
}

export interface UtilityView {
  // False when there is no data to show: the county is not in KIUT, or the service was
  // unavailable. "Covered, nothing mapped" is available, with no images.
  available: boolean;
  // [[south, west], [north, east]], set when there are images.
  bounds: [[number, number], [number, number]] | null;
  images: UtilityImage[];
}

const NOTHING_YET: UtilityView = { available: true, bounds: null, images: [] };
const NO_DATA: UtilityView = { available: false, bounds: null, images: [] };

function viewOf(planId: string, snapshot: UtilitySnapshot, api: PlannerApi): UtilityView {
  if (snapshot.outcome === "not_covered" || snapshot.outcome === "unavailable") return NO_DATA;
  if (snapshot.bounds === null) return NOTHING_YET;
  const [south, west, north, east] = snapshot.bounds;
  return {
    available: true,
    bounds: [
      [south, west],
      [north, east],
    ],
    images: snapshot.layers.map((type) => ({
      type,
      url: api.utilityLayerUrl(planId, type, snapshot.retrievedAt),
    })),
  };
}

// The plan's stored utility-map snapshot, read once its stage has ended. Reopening a plan
// reads the stored snapshot; KIUT is never called from here.
export function useUtilityMap(plan: Plan | null, api: PlannerApi): UtilityView {
  const [view, setView] = useState(NOTHING_YET);
  const planId = plan?.id;
  const stage = plan?.stages.utility;

  useEffect(() => {
    setView(NOTHING_YET);
    if (planId === undefined || stage !== "done") return;
    let current = true;
    api.getUtilityMap(planId).then(
      (snapshot) => {
        if (current) setView(viewOf(planId, snapshot, api));
      },
      () => {
        if (current) setView(NO_DATA);
      },
    );
    return () => {
      current = false;
    };
  }, [api, planId, stage]);

  return view;
}
