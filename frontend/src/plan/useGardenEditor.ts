import { useEffect, useReducer, useRef, useState, type Dispatch } from "react";
import type { PlannerApi } from "../api/client";
import type { GardenChecked, GardenIssue, Plan } from "../api/types";
import { editorReducer, initialEditor, sameDraft, type EditorAction, type EditorState, type GardenDraft } from "./gardenEditor";

// How long after the last change the garden is sent to the server to be checked.
const SAVE_DELAY_MS = 400;

// What the server is sent: the shapes and the source, not the parcel they lie on.
function toRequest({ shapes, source }: GardenDraft) {
  return { shapes, source };
}

const EMPTY: GardenDraft = { shapes: [], source: null };

export interface GardenEditor {
  state: EditorState;
  dispatch: Dispatch<EditorAction>;
  // What the server found at the last check: the issues and the lawn left to water.
  issues: GardenIssue[];
  lawnAreaM2: number | null;
  // The last change could not be saved; the next change tries again.
  saveFailed: boolean;
}

// The Ogród step's state for a plan: the garden being edited, with its undo history, kept in step
// with the server. Every change is reported at once (so the rest of the app sees it) and sent to
// the server after a short pause, which answers with the issues and the lawn area.
export function useGardenEditor(
  plan: Plan | null,
  api: PlannerApi,
  onGarden: (garden: GardenDraft) => void,
): GardenEditor {
  const [state, dispatch] = useReducer(editorReducer, plan?.garden ?? EMPTY, initialEditor);
  const [checked, setChecked] = useState<GardenChecked | null>(plan && { issues: plan.issues, lawnAreaM2: plan.lawnAreaM2 });
  const [saveFailed, setSaveFailed] = useState(false);
  const planId = plan?.id;

  // The garden last loaded from the plan, or reported to it: changes the editor made itself.
  const lastSynced = useRef<GardenDraft>(state.garden);
  const unsaved = useRef<GardenDraft | null>(null);
  const timer = useRef<ReturnType<typeof setTimeout> | undefined>(undefined);
  const latest = useRef(0);
  const report = useRef(onGarden);
  report.current = onGarden;

  // A garden that did not come from this editor (a new address, the buildings arriving) replaces it.
  const garden = plan?.garden;
  useEffect(() => {
    if (garden === undefined || sameDraft(garden, lastSynced.current)) return;
    clearTimeout(timer.current);
    unsaved.current = null;
    latest.current++;
    lastSynced.current = garden;
    dispatch({ type: "load", garden });
    // The plan's checked fields travel with its garden.
    setChecked(plan && { issues: plan.issues, lawnAreaM2: plan.lawnAreaM2 });
    setSaveFailed(false);
  }, [garden]);

  function save(id: string, draft: GardenDraft) {
    const call = ++latest.current;
    api.saveGarden(id, toRequest(draft)).then(
      (result) => {
        if (call !== latest.current) return;
        if (unsaved.current === draft) unsaved.current = null;
        setChecked(result);
        setSaveFailed(false);
      },
      () => {
        if (call === latest.current) setSaveFailed(true);
      },
    );
  }

  useEffect(() => {
    const draft = state.garden;
    if (sameDraft(draft, lastSynced.current)) return;
    lastSynced.current = draft;
    report.current(draft);
    if (planId === undefined) return;
    unsaved.current = draft;
    clearTimeout(timer.current);
    timer.current = setTimeout(() => save(planId, draft), SAVE_DELAY_MS);
    // `save` only reads refs and the fixed `api`.
  }, [state.garden, planId]);

  // Leaving with a change still waiting sends it now.
  useEffect(
    () => () => {
      clearTimeout(timer.current);
      const draft = unsaved.current;
      if (draft !== null && planId !== undefined) void api.saveGarden(planId, toRequest(draft)).catch(() => {});
    },
    [api, planId],
  );

  return { state, dispatch, issues: checked?.issues ?? [], lawnAreaM2: checked?.lawnAreaM2 ?? null, saveFailed };
}
