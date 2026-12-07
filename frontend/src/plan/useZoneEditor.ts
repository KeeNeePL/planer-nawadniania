import { useEffect, useRef, useState } from "react";
import type { PlannerApi } from "../api/client";
import type { Plan, PlanLayers } from "../api/types";
import { addZone, assignHeads, draftsOf, removeZone } from "./zoneEditor";

export interface ZoneEditor {
  // The heads picked on the map or in the list, to be given to a zone.
  selected: ReadonlySet<string>;
  // Picks the head, or lets it go if it was picked.
  toggle: (id: string) => void;
  // Picks these heads as well.
  pick: (ids: string[]) => void;
  // Lets every head go.
  clear: () => void;
  // Whether the zones can be changed now: a plan to edit, not stale, no solve running.
  editable: boolean;
  // A change is on its way to the server; the next waits for its answer.
  busy: boolean;
  // Gives the picked heads to zone `number`.
  assign: (number: number) => void;
  // Adds a zone, holding the picked heads if there are any.
  add: () => void;
  // Deletes zone `number`; its heads are left in no zone.
  remove: (number: number) => void;
  // Cuts the zones again, which makes them automatic.
  deriveAgain: () => void;
  // The last change could not be saved; the next tries again.
  failed: boolean;
}

// The zones of a plan being edited, kept in step with the server. A zone change is one click, so it is sent at once,
// whole; the server answers with the plan's layers, which go to `onLayers`.
export function useZoneEditor(
  plan: Plan | null,
  api: PlannerApi,
  solving: boolean,
  onLayers: (layers: PlanLayers) => void,
): ZoneEditor {
  const layers = plan?.layers ?? null;
  const planId = plan?.id;
  const editable = layers !== null && !layers.stale && !solving;
  const [selected, setSelected] = useState<ReadonlySet<string>>(new Set());
  const [busy, setBusy] = useState(false);
  const [failed, setFailed] = useState(false);
  const sending = useRef(false);
  const openPlan = useRef(planId);
  openPlan.current = planId;

  // Heads that are gone cannot stay picked; nothing is picked once the plan cannot be edited.
  useEffect(() => {
    setSelected((picked) => {
      const ids = new Set(editable ? layers.heads.map((head) => head.id) : []);
      const kept = [...picked].filter((id) => ids.has(id));
      return kept.length === picked.size ? picked : new Set(kept);
    });
  }, [layers?.heads, editable]);
  useEffect(() => {
    setSelected(new Set());
    setFailed(false);
  }, [planId]);

  function send(call: (id: string, current: PlanLayers) => Promise<PlanLayers>) {
    if (!editable || planId === undefined || sending.current) return;
    sending.current = true;
    setBusy(true);
    call(planId, layers).then(
      (result) => {
        sending.current = false;
        setBusy(false);
        if (openPlan.current !== planId) return;
        setFailed(false);
        setSelected(new Set());
        onLayers(result);
      },
      () => {
        sending.current = false;
        setBusy(false);
        setFailed(true);
      },
    );
  }

  return {
    selected,
    toggle: (id) =>
      setSelected((picked) => {
        const next = new Set(picked);
        if (!next.delete(id)) next.add(id);
        return next;
      }),
    pick: (ids) => setSelected((picked) => new Set([...picked, ...ids])),
    clear: () => setSelected(new Set()),
    editable,
    busy,
    assign: (number) => send((id, current) => api.saveZones(id, assignHeads(draftsOf(current.zones), selected, number))),
    add: () => send((id, current) => api.saveZones(id, addZone(draftsOf(current.zones), selected))),
    remove: (number) => send((id, current) => api.saveZones(id, removeZone(draftsOf(current.zones), number))),
    deriveAgain: () => send((id) => api.deriveZones(id)),
    failed,
  };
}
