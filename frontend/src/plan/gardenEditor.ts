// The garden as the Ogród step edits it: what is drawn, what is selected, and the undo history.
// Pure, so the rules of editing are tested without a map. The client holds whole gardens and
// sends them whole; undo is a list of earlier gardens (the same idea as EditHistory).
import type { Category, Coordinate, Garden, Ring, Shape } from "../api/types";

export type GardenDraft = Pick<Garden, "shapes" | "source">;
type Tool = "draw" | "edit" | "source";
export type ShapeMode = "points" | "move" | "rotate";

export interface EditorState {
  garden: GardenDraft;
  past: GardenDraft[]; // oldest first
  selectedId: string | null;
  mode: ShapeMode;
  tool: Tool | null;
  pending: Ring | null; // a finished drawing waiting to be told what it is
}

export type EditorAction =
  | { type: "load"; garden: GardenDraft }
  | { type: "tool"; tool: Tool }
  | { type: "drawn"; ring: Ring }
  | { type: "classify"; category: Category }
  | { type: "discard" }
  | { type: "select"; id: string | null }
  | { type: "mode"; mode: ShapeMode }
  | { type: "category"; id: string; category: Category }
  | { type: "reshape"; id: string; ring: Ring }
  | { type: "remove"; id: string }
  | { type: "source"; point: Coordinate }
  | { type: "escape" }
  | { type: "undo" };

const HISTORY_LIMIT = 50;

export function initialEditor(garden: GardenDraft): EditorState {
  return { garden, past: [], selectedId: null, mode: "points", tool: null, pending: null };
}

// Whether two drafts hold the very same shapes and source: what the editor has already seen.
export function sameDraft(first: GardenDraft, second: GardenDraft): boolean {
  return first.shapes === second.shapes && first.source === second.source;
}

export function canUndo(state: EditorState): boolean {
  return state.past.length > 0;
}

export function editorReducer(state: EditorState, action: EditorAction): EditorState {
  switch (action.type) {
    case "load":
      return initialEditor(action.garden);
    case "tool":
      if (state.tool === action.tool) return { ...state, tool: null };
      // Drawing and placing the source work on empty ground, so they let go of the selection.
      return { ...state, tool: action.tool, selectedId: action.tool === "edit" ? state.selectedId : null };
    case "drawn":
      return { ...state, pending: action.ring, tool: null };
    case "discard":
      return { ...state, pending: null };
    case "classify": {
      if (state.pending === null) return state;
      const shape: Shape = {
        id: newShapeId(state.garden.shapes),
        ring: state.pending,
        category: action.category,
        sourceId: null,
      };
      return {
        ...withHistory(state, { ...state.garden, shapes: [...state.garden.shapes, shape] }),
        pending: null,
        selectedId: shape.id,
        mode: "points",
      };
    }
    case "select":
      return { ...state, selectedId: action.id, mode: "points", tool: null };
    case "mode":
      return { ...state, mode: action.mode };
    case "category":
      return updateShape(state, action.id, (shape) =>
        shape.category === action.category ? shape : { ...shape, category: action.category },
      );
    case "reshape":
      return updateShape(state, action.id, (shape) =>
        sameRing(shape.ring, action.ring) ? shape : { ...shape, ring: action.ring },
      );
    case "remove":
      if (!state.garden.shapes.some((shape) => shape.id === action.id)) return state;
      return {
        ...withHistory(state, { ...state.garden, shapes: state.garden.shapes.filter((shape) => shape.id !== action.id) }),
        selectedId: state.selectedId === action.id ? null : state.selectedId,
      };
    case "source":
      return { ...withHistory(state, { ...state.garden, source: action.point }), tool: null };
    case "escape":
      if (state.tool !== null) return { ...state, tool: null };
      return { ...state, selectedId: null };
    case "undo": {
      const earlier = state.past[state.past.length - 1];
      if (earlier === undefined) return state;
      const stillThere = earlier.shapes.some((shape) => shape.id === state.selectedId);
      return {
        ...state,
        garden: earlier,
        past: state.past.slice(0, -1),
        selectedId: stillThere ? state.selectedId : null,
        tool: null,
        pending: null,
      };
    }
  }
}

function withHistory(state: EditorState, garden: GardenDraft): EditorState {
  return { ...state, garden, past: [...state.past, state.garden].slice(-HISTORY_LIMIT) };
}

function updateShape(state: EditorState, id: string, update: (shape: Shape) => Shape): EditorState {
  let touched = false;
  const shapes = state.garden.shapes.map((shape) => {
    if (shape.id !== id) return shape;
    const next = update(shape);
    touched = next !== shape;
    return next;
  });
  return touched ? withHistory(state, { ...state.garden, shapes }) : state;
}

// Ids the user's shapes get; the server numbers the ones it hands out "s0", "s1", … so these
// never collide with them.
function newShapeId(shapes: Shape[]): string {
  const taken = shapes.map((shape) => /^n(\d+)$/.exec(shape.id)).map((match) => (match ? Number(match[1]) : 0));
  return `n${Math.max(0, ...taken) + 1}`;
}

function sameRing(first: Ring, second: Ring): boolean {
  return first.length === second.length && first.every(([x, y], i) => x === second[i][0] && y === second[i][1]);
}
