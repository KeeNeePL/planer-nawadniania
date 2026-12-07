import { render, screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { useReducer } from "react";
import { describe, expect, it } from "vitest";
import type { GardenIssue, Ring } from "../api/types";
import { editorReducer, initialEditor, type EditorState } from "../plan/gardenEditor";
import { drawnBed, importedHouse } from "../testing/plans";
import { Ogrod } from "./Ogrod";

const triangle: Ring = [
  [500_020, 300_010],
  [500_024, 300_010],
  [500_022, 300_014],
];

interface Seen {
  state: EditorState;
}

// The step as the workspace holds it, with a button standing in for finishing a drawing on the map.
function renderOgrod(options: { issues?: GardenIssue[]; lawnAreaM2?: number | null; source?: [number, number] | null } = {}) {
  const seen: Seen = { state: initialEditor({ shapes: [importedHouse, drawnBed], source: options.source ?? null }) };
  function Harness() {
    const [state, dispatch] = useReducer(editorReducer, seen.state);
    seen.state = state;
    return (
      <>
        <button onClick={() => dispatch({ type: "drawn", ring: triangle })}>test: skończ rysowanie</button>
        <Ogrod
          editor={{ state, dispatch, issues: options.issues ?? [], lawnAreaM2: options.lawnAreaM2 ?? 540, saveFailed: false }}
        />
      </>
    );
  }
  render(<Harness />);
  return seen;
}

const finishDrawing = () => userEvent.click(screen.getByRole("button", { name: "test: skończ rysowanie" }));

describe("the category picker", () => {
  it("adds the shape as the kind chosen, and selects it", async () => {
    const seen = renderOgrod();
    await finishDrawing();

    await userEvent.click(within(screen.getByRole("dialog")).getByRole("button", { name: /Nawierzchnia/ }));

    expect(screen.queryByRole("dialog")).not.toBeInTheDocument();
    expect(seen.state.garden.shapes).toHaveLength(3);
    expect(seen.state.garden.shapes[2]).toMatchObject({ ring: triangle, category: "hardscape" });
    expect(screen.getByRole("group", { name: "Sposób edycji" })).toBeInTheDocument();
  });
});

describe("editing a shape", () => {
  const select = (name: RegExp) => userEvent.click(screen.getByRole("button", { name }));

  it("deletes the selected shape, and Cofnij brings it back", async () => {
    const seen = renderOgrod();
    await select(/Rabata/);

    await userEvent.click(screen.getByRole("button", { name: "Usuń kształt" }));
    expect(seen.state.garden.shapes).toHaveLength(1);
    expect(screen.queryByRole("group", { name: "Sposób edycji" })).not.toBeInTheDocument();

    await userEvent.click(screen.getByRole("button", { name: /Cofnij/ }));
    expect(seen.state.garden.shapes).toHaveLength(2);
  });
});

describe("what the server found", () => {
  it("lists the issues, marking the ones that block the plan", () => {
    renderOgrod({
      issues: [
        { kind: "self_intersecting", shapeId: "s1", blocking: true, text: "Kształt przecina sam siebie." },
        { kind: "obstacle_outside_parcel", shapeId: "s0", blocking: false, text: "Kształt leży poza działką." },
      ],
    });

    expect(screen.getByText(/Kształt przecina sam siebie/).closest(".notice")).toHaveTextContent("Blokuje plan");
    expect(screen.getByText(/Kształt leży poza działką/).closest(".notice")).toHaveTextContent("Do sprawdzenia");
  });
});
