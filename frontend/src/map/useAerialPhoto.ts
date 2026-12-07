import { useEffect, useState } from "react";
import type { PlannerApi } from "../api/client";
import type { Plan } from "../api/types";

export interface AerialView {
  url: string;
  // [[south, west], [north, east]]
  bounds: [[number, number], [number, number]];
  retrievedAt: string;
}

// The plan's stored aerial photo, read once its stage has ended; null while there is none
// to show: not taken yet, failed, or a plan from before the snapshot existed. The map then
// keeps the live tiles. Reopening a plan reads the stored image; GUGiK is never called from here.
export function useAerialPhoto(plan: Plan | null, api: PlannerApi): AerialView | null {
  const [view, setView] = useState<AerialView | null>(null);
  const planId = plan?.id;
  const stage = plan?.stages.aerial;

  useEffect(() => {
    setView(null);
    if (planId === undefined || stage !== "done") return;
    let current = true;
    api.getAerialPhoto(planId).then(
      (snapshot) => {
        if (!current || snapshot.outcome !== "found" || snapshot.bounds === null) return;
        const [south, west, north, east] = snapshot.bounds;
        setView({
          url: api.aerialPhotoUrl(planId, snapshot.retrievedAt),
          bounds: [
            [south, west],
            [north, east],
          ],
          retrievedAt: snapshot.retrievedAt,
        });
      },
      () => {}, // no snapshot: the live tiles stay
    );
    return () => {
      current = false;
    };
  }, [api, planId, stage]);

  return view;
}
