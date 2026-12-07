import { useEffect, useRef, useState } from "react";
import { ApiError, type PlannerApi } from "../api/client";
import type { Coordinate, PipeNetwork, Plan, PlanLayers } from "../api/types";
import { addSegment, insertBend, joined, moveNode, networkOf, removeBend, removeSegment, withNetwork } from "./pipeEditor";

// How long after the last change the pipes are sent to the server to be judged.
const SAVE_DELAY_MS = 400;

const NO_NETWORKS: PipeNetwork[] = [];

export interface PipeEditor {
  // The pipes as the owner has them, which can be ahead of the plan's.
  networks: PipeNetwork[];
  // Whether the pipes can be changed now: laid, not stale, no solve running.
  editable: boolean;
  // Pipes are being laid; nothing else can be done meanwhile.
  laying: boolean;
  // Lays the pipes for the heads and zones as they stand; why it could not, as the API names it, is in `failure`.
  lay: () => void;
  // The zone whose pipe is selected: the others fade and its points show.
  zone: number | null;
  selectZone: (zone: number | null) => void;
  // What is selected in that zone's pipe: a segment or a point, one at a time.
  segment: number | null;
  node: number | null;
  selectSegment: (zone: number, segment: number) => void;
  selectNode: (zone: number, node: number) => void;
  // A point of the selected zone's pipe, moved; it is joined to another it stands on when `settle` is called.
  move: (node: number, to: Coordinate) => void;
  settle: (node: number) => void;
  // A bend added to a segment of the selected zone's pipe, and selected.
  bend: (segment: number, at: Coordinate) => void;
  // The selected segment, or the selected bend, deleted.
  removeSegment: () => void;
  removeBend: () => void;
  // Drawing: each click of the map adds a segment from the last point, which is shown until drawing ends.
  drawing: boolean;
  drawFrom: Coordinate | null;
  setDrawing: (on: boolean) => void;
  draw: (point: Coordinate) => void;
  // The last change could not be saved, or the pipes could not be laid; the next change tries again.
  saveFailed: boolean;
  failure: string | null;
}

// The pipes of a plan being edited, kept in step with the server. Every change shows at once and is sent after a short
// pause, whole; the server answers with the plan's layers, which go to `onLayers`. Leaving with a change waiting sends it
// now. Laying the pipes is a call of its own, made when the owner asks.
export function usePipeEditor(
  plan: Plan | null,
  api: PlannerApi,
  solving: boolean,
  onLayers: (layers: PlanLayers) => void,
): PipeEditor {
  const layers = plan?.layers ?? null;
  const planId = plan?.id;
  const [networks, setNetworks] = useState<PipeNetwork[]>(layers?.pipes ?? NO_NETWORKS);
  const [zone, setZone] = useState<number | null>(null);
  const [segment, setSegment] = useState<number | null>(null);
  const [node, setNode] = useState<number | null>(null);
  const [drawing, setDrawingOn] = useState(false);
  const [drawFrom, setDrawFrom] = useState<Coordinate | null>(null);
  const [laying, setLaying] = useState(false);
  const [saveFailed, setSaveFailed] = useState(false);
  const [failure, setFailure] = useState<string | null>(null);
  const editable = layers !== null && layers.pipes !== null && !layers.stale && !solving && !laying;

  const current = useRef(networks);
  current.current = networks;
  // The layers last reported by this editor: a plan whose layers are others came from elsewhere (a solve, the heads).
  const reported = useRef<PlanLayers | null>(layers);
  const unsaved = useRef<PipeNetwork[] | null>(null);
  const timer = useRef<ReturnType<typeof setTimeout> | undefined>(undefined);
  const latest = useRef(0);
  const report = useRef(onLayers);
  report.current = onLayers;
  const openPlan = useRef(planId);
  openPlan.current = planId;

  function selectNothing() {
    setZone(null);
    setSegment(null);
    setNode(null);
    setDrawingOn(false);
    setDrawFrom(null);
  }

  // Layers that did not come from this editor replace its pipes.
  useEffect(() => {
    if (layers === reported.current) return;
    clearTimeout(timer.current);
    unsaved.current = null;
    latest.current++;
    reported.current = layers;
    setNetworks(layers?.pipes ?? NO_NETWORKS);
    selectNothing();
    setSaveFailed(false);
  }, [layers]);

  // Once the pipes cannot be edited (a solve starts, the plan goes stale) a change still waiting for its pause is
  // dropped, as the server would refuse it, and the pipes are the plan's again.
  useEffect(() => {
    if (editable || laying) return;
    clearTimeout(timer.current);
    unsaved.current = null;
    latest.current++;
    setNetworks(layers?.pipes ?? NO_NETWORKS);
    selectNothing();
    setSaveFailed(false);
  }, [editable, laying]);

  // A selection that no longer stands in the pipes goes.
  useEffect(() => {
    const selected = networks.find((network) => network.zoneNumber === zone);
    if (segment !== null && (selected === undefined || segment >= selected.segments.length)) setSegment(null);
    if (node !== null && (selected === undefined || node >= selected.nodes.length)) setNode(null);
  }, [networks, zone, segment, node]);

  function save(id: string, sent: PipeNetwork[]) {
    const call = ++latest.current;
    api.savePipes(id, sent).then(
      (result) => {
        if (call !== latest.current) return;
        if (unsaved.current === sent) unsaved.current = null;
        reported.current = result;
        report.current(result);
        // The server's answer holds the pipes to the millimetre; the owner's newer changes, if any, stay.
        if (current.current === sent) setNetworks(result.pipes ?? NO_NETWORKS);
        setSaveFailed(false);
      },
      () => {
        if (call === latest.current) setSaveFailed(true);
      },
    );
  }

  function change(next: PipeNetwork[]) {
    if (!editable || planId === undefined) return;
    setNetworks(next);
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
      if (sent !== null && planId !== undefined) void api.savePipes(planId, sent).catch(() => {});
    },
    [api, planId],
  );

  function lay() {
    if (planId === undefined || layers === null || layers.stale || solving || laying) return;
    clearTimeout(timer.current);
    unsaved.current = null;
    latest.current++;
    setLaying(true);
    setFailure(null);
    api.layPipes(planId).then(
      (result) => {
        setLaying(false);
        if (openPlan.current !== planId) return;
        reported.current = result;
        setNetworks(result.pipes ?? NO_NETWORKS);
        selectNothing();
        setSaveFailed(false);
        report.current(result);
      },
      (error: unknown) => {
        setLaying(false);
        setFailure(error instanceof ApiError ? error.code : "unknown");
      },
    );
  }

  // Edits the selected zone's pipe.
  function edit(apply: (network: PipeNetwork) => PipeNetwork) {
    if (zone === null) return;
    change(withNetwork(current.current, apply(networkOf(current.current, zone))));
  }

  return {
    networks,
    editable,
    laying,
    lay,
    zone,
    selectZone: (next) => {
      setZone(next);
      setSegment(null);
      setNode(null);
      setDrawFrom(null);
      if (next === null) setDrawingOn(false);
    },
    segment,
    node,
    selectSegment: (next, index) => {
      setZone(next);
      setSegment(index);
      setNode(null);
    },
    selectNode: (next, index) => {
      setZone(next);
      setNode(index);
      setSegment(null);
    },
    move: (index, to) => edit((network) => moveNode(network, index, to)),
    settle: (index) => {
      if (zone === null) return;
      const settled = joined(networkOf(current.current, zone), index);
      if (settled.network.nodes.length === networkOf(current.current, zone).nodes.length) return;
      change(withNetwork(current.current, settled.network));
      setNode(settled.held);
    },
    bend: (index, at) => {
      if (zone === null) return;
      const bent = insertBend(networkOf(current.current, zone), index, at);
      change(withNetwork(current.current, bent.network));
      setNode(bent.node);
      setSegment(null);
    },
    removeSegment: () => {
      if (segment === null) return;
      edit((network) => removeSegment(network, segment));
      setSegment(null);
    },
    removeBend: () => {
      if (node === null) return;
      edit((network) => removeBend(network, node));
      setNode(null);
    },
    drawing,
    drawFrom,
    setDrawing: (on) => {
      setDrawingOn(on && editable && zone !== null);
      setDrawFrom(null);
      setSegment(null);
      setNode(null);
    },
    draw: (point) => {
      if (!drawing || zone === null) return;
      if (drawFrom === null) {
        setDrawFrom(point);
        return;
      }
      const drawn = addSegment(networkOf(current.current, zone), drawFrom, point);
      change(withNetwork(current.current, drawn.network));
      setDrawFrom(drawn.network.nodes[drawn.node]);
    },
    saveFailed,
    failure,
  };
}
