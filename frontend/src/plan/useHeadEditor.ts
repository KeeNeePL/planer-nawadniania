import { useEffect, useRef, useState } from "react";
import type { PlannerApi } from "../api/client";
import type { Coordinate, Head, Nozzle, Plan, PlanLayers } from "../api/types";
import {
  addHead,
  moveHead,
  openHead,
  removeHead,
  sameHeads,
  swapHeadNozzle,
  toDrafts,
  turnHead,
} from "./headEditor";

// How long after the last change the heads are sent to the server to be judged.
const SAVE_DELAY_MS = 400;

export interface HeadEditor {
  // The heads as the owner has them, which can be ahead of the plan's.
  heads: Head[];
  selectedId: string | null;
  select: (id: string | null) => void;
  // Whether the heads can be changed now: a plan to edit, not stale, no solve running.
  editable: boolean;
  // A click on the map adds a head, while this is on.
  adding: boolean;
  setAdding: (adding: boolean) => void;
  // The nozzles a head may carry, once the server has told; none before.
  nozzles: Nozzle[];
  move: (id: string, point: Coordinate) => void;
  turn: (id: string, orientationDeg: number) => void;
  open: (id: string, nozzle: Nozzle, to: { arcDeg: number; orientationDeg?: number }) => void;
  swap: (id: string, nozzle: Nozzle) => void;
  remove: (id: string) => void;
  // Adds the head the server says a click at this point would add, and selects it.
  add: (point: Coordinate) => void;
  // The last change could not be saved; the next change tries again.
  saveFailed: boolean;
}

// The heads of a plan being edited, kept in step with the server. Every change shows at once and is sent after a short
// pause, whole; the server answers with the plan's layers and a fresh evaluation, which go to `onLayers`.
// Leaving with a change waiting sends it now.
export function useHeadEditor(
  plan: Plan | null,
  api: PlannerApi,
  solving: boolean,
  onLayers: (layers: PlanLayers) => void,
): HeadEditor {
  const layers = plan?.layers ?? null;
  const planId = plan?.id;
  const [heads, setHeads] = useState<Head[]>(layers?.heads ?? []);
  const [selectedId, setSelectedId] = useState<string | null>(null);
  const [adding, setAdding] = useState(false);
  const [nozzles, setNozzles] = useState<Nozzle[]>([]);
  const [saveFailed, setSaveFailed] = useState(false);
  const editable = layers !== null && !layers.stale && !solving;

  const current = useRef(heads);
  current.current = heads;
  // The layers last reported by this editor: a plan whose layers are others came from elsewhere (a solve).
  const reported = useRef<PlanLayers | null>(layers);
  const unsaved = useRef<Head[] | null>(null);
  const timer = useRef<ReturnType<typeof setTimeout> | undefined>(undefined);
  const latest = useRef(0);
  const report = useRef(onLayers);
  report.current = onLayers;
  const openPlan = useRef(planId);
  openPlan.current = planId;

  // Layers that did not come from this editor replace its heads.
  useEffect(() => {
    if (layers === reported.current) return;
    clearTimeout(timer.current);
    unsaved.current = null;
    latest.current++;
    reported.current = layers;
    setHeads(layers?.heads ?? []);
    setSelectedId(null);
    setAdding(false);
    setSaveFailed(false);
  }, [layers]);

  // Once the plan cannot be edited (a solve starts, the plan goes stale) a change still waiting for its pause is
  // dropped, as the server would refuse it, and the heads are the plan's again.
  useEffect(() => {
    if (editable) return;
    clearTimeout(timer.current);
    unsaved.current = null;
    latest.current++;
    setAdding(false);
    setHeads(layers?.heads ?? []);
    setSaveFailed(false);
  }, [editable]);
  useEffect(() => {
    if (selectedId !== null && !heads.some((head) => head.id === selectedId)) setSelectedId(null);
  }, [heads, selectedId]);

  // The nozzles depend on the supply, so a new supply asks again.
  const flow = plan?.supply?.flowLpm;
  const pressure = plan?.supply?.pressureBar;
  const hasLayers = layers !== null;
  useEffect(() => {
    if (planId === undefined || !hasLayers || flow === undefined) {
      setNozzles([]);
      return;
    }
    let live = true;
    api.listNozzles(planId).then(
      (listed) => live && setNozzles(listed),
      () => live && setNozzles([]),
    );
    return () => {
      live = false;
    };
  }, [api, planId, hasLayers, flow, pressure]);

  function save(id: string, sent: Head[]) {
    const call = ++latest.current;
    api.saveLayers(id, toDrafts(sent)).then(
      (result) => {
        if (call !== latest.current) return;
        if (unsaved.current === sent) unsaved.current = null;
        reported.current = result;
        report.current(result);
        // The server's answer holds what the heads throw; the owner's newer changes, if any, stay.
        if (sameHeads(current.current, sent)) setHeads(result.heads);
        setSaveFailed(false);
      },
      () => {
        if (call === latest.current) setSaveFailed(true);
      },
    );
  }

  function change(next: Head[]) {
    if (!editable || planId === undefined) return;
    setHeads(next);
    current.current = next;
    unsaved.current = next;
    clearTimeout(timer.current);
    timer.current = setTimeout(() => save(planId, next), SAVE_DELAY_MS);
  }

  // Leaving with a change still waiting sends it now.
  useEffect(
    () => () => {
      clearTimeout(timer.current);
      const sent = unsaved.current;
      if (sent !== null && planId !== undefined) void api.saveLayers(planId, toDrafts(sent)).catch(() => {});
    },
    [api, planId],
  );

  function add(point: Coordinate) {
    if (!editable || planId === undefined) return;
    api.newHead(planId, { x: point[0], y: point[1] }).then(
      (added) => {
        if (openPlan.current !== planId) return;
        const { heads: next, id } = addHead(current.current, added);
        change(next);
        setSelectedId(id);
        setAdding(false);
      },
      () => setSaveFailed(true),
    );
  }

  return {
    heads,
    selectedId,
    select: setSelectedId,
    editable,
    adding,
    setAdding: (on) => setAdding(on && editable),
    nozzles,
    move: (id, point) => change(moveHead(current.current, id, point)),
    turn: (id, orientationDeg) => change(turnHead(current.current, id, orientationDeg)),
    open: (id, nozzle, to) => change(openHead(current.current, id, nozzle, to)),
    swap: (id, nozzle) => change(swapHeadNozzle(current.current, id, nozzle)),
    remove: (id) => change(removeHead(current.current, id)),
    add,
    saveFailed,
  };
}
