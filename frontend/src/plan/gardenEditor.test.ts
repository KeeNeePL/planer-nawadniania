import { describe, expect, it } from "vitest";
import type { Ring } from "../api/types";
import { drawnBed, importedHouse } from "../testing/plans";
import { canUndo, editorReducer, initialEditor, type EditorAction, type EditorState, type GardenDraft } from "./gardenEditor";

const start: GardenDraft = { shapes: [importedHouse], source: null };
const triangle: Ring = [
  [500_020, 300_010],
  [500_024, 300_010],
  [500_022, 300_014],
];

function run(actions: EditorAction[], from: EditorState = initialEditor(start)): EditorState {
  return actions.reduce(editorReducer, from);
}

describe("drawing a shape", () => {
  it("waits for a category, and adds the shape selected once one is chosen", () => {
    const drawn = run([{ type: "tool", tool: "draw" }, { type: "drawn", ring: triangle }]);
    expect(drawn.pending).toEqual(triangle);
    expect(drawn.tool).toBeNull();
    expect(drawn.garden.shapes).toHaveLength(1);

    const classified = run([{ type: "classify", category: "bed" }], drawn);

    expect(classified.pending).toBeNull();
    const added = classified.garden.shapes[1];
    expect(added).toMatchObject({ ring: triangle, category: "bed", sourceId: null });
    expect(classified.selectedId).toBe(added.id);
  });

  it("discards the shape when the picker is dismissed, leaving nothing to undo", () => {
    const state = run([{ type: "drawn", ring: triangle }, { type: "discard" }]);

    expect(state.pending).toBeNull();
    expect(state.garden).toEqual(start);
    expect(canUndo(state)).toBe(false);
  });

  it("gives every new shape an id of its own, even after one is deleted", () => {
    const state = run([
      { type: "drawn", ring: triangle },
      { type: "classify", category: "bed" },
      { type: "remove", id: "n1" },
      { type: "drawn", ring: triangle },
      { type: "classify", category: "hardscape" },
      { type: "drawn", ring: triangle },
      { type: "classify", category: "building" },
    ]);

    const ids = state.garden.shapes.map((shape) => shape.id);
    expect(new Set(ids).size).toBe(ids.length);
  });
});

describe("editing a shape", () => {
  const selected = () => run([{ type: "select", id: "s0" }]);

  it("selects a shape in points mode", () => {
    expect(selected()).toMatchObject({ selectedId: "s0", mode: "points", tool: null });
  });

  it("switches between points, move and rotate", () => {
    expect(run([{ type: "mode", mode: "rotate" }], selected()).mode).toBe("rotate");
  });

  it("starts in points mode again for the next shape selected", () => {
    const state = run([{ type: "mode", mode: "move" }, { type: "select", id: "s0" }], selected());

    expect(state.mode).toBe("points");
  });

  it("keeps an imported building marked as imported through a reshape and a change of category", () => {
    const ring: Ring = [
      [500_010, 300_005],
      [500_020, 300_005],
      [500_020, 300_015],
    ];

    const state = run([{ type: "reshape", id: "s0", ring }, { type: "category", id: "s0", category: "hardscape" }], selected());

    expect(state.garden.shapes[0]).toMatchObject({ ring, category: "hardscape", sourceId: importedHouse.sourceId });
  });

  it("ignores a change that changes nothing, so undo has no empty steps", () => {
    const state = run([
      { type: "reshape", id: "s0", ring: importedHouse.ring.map(([x, y]) => [x, y]) },
      { type: "category", id: "s0", category: "building" },
    ]);

    expect(canUndo(state)).toBe(false);
  });

  it("deletes the shape and clears the selection", () => {
    const state = run([{ type: "remove", id: "s0" }], selected());

    expect(state.garden.shapes).toEqual([]);
    expect(state.selectedId).toBeNull();
  });
});

describe("the source", () => {
  it("is placed where it is put, and the tool is done", () => {
    const state = run([{ type: "tool", tool: "source" }, { type: "source", point: [500_025, 300_010] }]);

    expect(state.garden.source).toEqual([500_025, 300_010]);
    expect(state.tool).toBeNull();
  });

  it("can be moved", () => {
    const state = run([{ type: "source", point: [500_025, 300_010] }, { type: "source", point: [500_026, 300_011] }]);

    expect(state.garden.source).toEqual([500_026, 300_011]);
  });
});

describe("tools", () => {
  it("are put down when chosen twice", () => {
    const state = run([{ type: "tool", tool: "draw" }, { type: "tool", tool: "draw" }]);

    expect(state.tool).toBeNull();
  });

  it("drawing leaves the selection behind", () => {
    const state = run([{ type: "select", id: "s0" }, { type: "tool", tool: "draw" }]);

    expect(state.selectedId).toBeNull();
  });

  it("Escape ends the tool first, then the selection", () => {
    const state = run([{ type: "select", id: "s0" }, { type: "tool", tool: "edit" }]);
    expect(state.tool).toBe("edit");

    const afterFirst = run([{ type: "escape" }], state);
    expect(afterFirst).toMatchObject({ tool: null, selectedId: "s0" });
    expect(run([{ type: "escape" }], afterFirst).selectedId).toBeNull();
  });
});

describe("undo", () => {
  it("takes back every kind of change, one at a time, newest first", () => {
    const state = run([
      { type: "drawn", ring: triangle },
      { type: "classify", category: "bed" },
      { type: "category", id: "n1", category: "building" },
      { type: "source", point: [500_025, 300_010] },
    ]);

    const once = run([{ type: "undo" }], state);
    expect(once.garden.source).toBeNull();
    const twice = run([{ type: "undo" }], once);
    expect(twice.garden.shapes[1].category).toBe("bed");
    const thrice = run([{ type: "undo" }], twice);
    expect(thrice.garden.shapes).toHaveLength(1);
    expect(canUndo(thrice)).toBe(false);
  });

  it("drops the selection of a shape that is gone", () => {
    const state = run([{ type: "drawn", ring: triangle }, { type: "classify", category: "bed" }, { type: "undo" }]);

    expect(state.selectedId).toBeNull();
  });

  it("does nothing with no history", () => {
    const state = initialEditor(start);

    expect(run([{ type: "undo" }], state)).toEqual(state);
  });

  it("remembers a limited number of changes", () => {
    const toggles: EditorAction[] = Array.from({ length: 80 }, (_, i) => ({
      type: "category",
      id: "s0",
      category: i % 2 === 0 ? "hardscape" : "building",
    }));
    let state = run(toggles);
    let undone = 0;
    while (canUndo(state)) {
      state = run([{ type: "undo" }], state);
      undone++;
    }

    expect(undone).toBe(50);
  });
});

describe("loading a garden", () => {
  it("starts over, forgetting history and selection", () => {
    const state = run([{ type: "select", id: "s0" }, { type: "category", id: "s0", category: "bed" }]);
    const other = { shapes: [drawnBed], source: null };

    expect(run([{ type: "load", garden: other }], state)).toEqual(initialEditor(other));
  });
});
