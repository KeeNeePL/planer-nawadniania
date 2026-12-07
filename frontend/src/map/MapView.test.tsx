import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { beforeAll, describe, expect, it, vi } from "vitest";
import { initialEditor } from "../plan/gardenEditor";
import type { GardenEditor } from "../plan/useGardenEditor";
import { fakeApi } from "../testing/api";
import { fakeHeadEditor } from "../testing/headEditor";
import { fakePipeEditor } from "../testing/pipeEditor";
import { fakeZoneEditor } from "../testing/zoneEditor";
import { drawnBed, importedHouse, sampleLayers, samplePlan } from "../testing/plans";
import { MapView } from "./MapView";
import type { PlanDrawing } from "./PlanLayout";

const plan = samplePlan({ garden: { ...samplePlan().garden, shapes: [importedHouse, drawnBed], source: [500_002, 300_002] } });

function gardenEditor(dispatch = vi.fn()): GardenEditor {
  return { state: initialEditor(plan.garden), dispatch, issues: [], lawnAreaM2: 500, saveFailed: false };
}

function drawing(overrides: Partial<PlanDrawing> = {}): PlanDrawing {
  const layout = sampleLayers();
  return {
    layout,
    heads: layout.heads,
    stale: false,
    byZone: false,
    coverage: true,
    selectedId: null,
    pickedIds: new Set(),
    flaggedIds: new Set(),
    editor: null,
    zoneEditor: null,
    ...overrides,
  };
}

// Geoman scrolls the window while a shape is edited; jsdom has no scrolling.
beforeAll(() => {
  vi.spyOn(window, "scrollTo").mockImplementation(() => {});
});

const view = (props: Partial<Parameters<typeof MapView>[0]> = {}) => (
  <MapView plan={plan} garden={plan.garden} api={fakeApi()} editing={null} bannerDismissed={false} onDismissBanner={() => {}} {...props} />
);

describe("the map", () => {
  it("draws the parcel and the shapes of the garden, and in the Ogród step lets a shape be picked and the banner be closed", async () => {
    const dispatch = vi.fn();
    const onDismissBanner = vi.fn();
    const { container } = render(view({ editing: gardenEditor(dispatch), onDismissBanner }));

    expect(container.querySelector("path.parcel")).not.toBeNull();
    expect(container.querySelector("path.shape--building.shape--imported")).not.toBeNull();
    expect(container.querySelector("path.shape--bed")).not.toBeNull();
    expect(container.querySelector(".source-icon")).not.toBeNull();
    expect(screen.getByRole("status")).toHaveTextContent("Z ewidencji gruntów dodaliśmy 1 budynek");

    fireEvent.click(container.querySelector("path.shape--bed")!);
    expect(dispatch).toHaveBeenCalledWith({ type: "select", id: "s1" });

    await userEvent.click(screen.getByRole("button", { name: "Zamknij" }));
    expect(onDismissBanner).toHaveBeenCalledOnce();
  });

  it("draws the heads of the plan with the lawn they leave dry, and the handles of the head selected", async () => {
    const select = vi.fn();
    const heads = fakeHeadEditor({ select, selectedId: "h1" });
    const { container } = render(view({ drawing: drawing({ editor: heads, selectedId: "h1" }) }));

    expect(container.querySelectorAll("path.head")).toHaveLength(2);
    expect(container.querySelectorAll("path.spray")).toHaveLength(2);
    expect(container.querySelector("path.dry-lawn")).not.toBeNull();
    expect(container.querySelectorAll(".head-handle").length).toBeGreaterThan(0);

    fireEvent.click(container.querySelectorAll("path.head")[1]);
    expect(select).toHaveBeenCalledWith("h2");
  });

  it("draws the pipes over the heads, with the points of the zone's pipe that is selected", async () => {
    const selectZone = vi.fn();
    const pipes = fakePipeEditor({ zone: 1, selectZone });
    const layout = sampleLayers();
    const { container } = render(
      view({ drawing: drawing({ sprays: false }), pipes: { editor: pipes, heads: layout.heads, zones: layout.zones, source: null, stale: false } }),
    );

    await waitFor(() => expect(container.querySelectorAll("path.pipe")).toHaveLength(3));
    expect(container.querySelectorAll(".pipe-node")).toHaveLength(2);
    expect(container.querySelectorAll("path.spray")).toHaveLength(0);
  });

  it("picks the heads inside a box dragged with Shift, while the zones can be edited", () => {
    const pick = vi.fn();
    const { container } = render(view({ drawing: drawing({ zoneEditor: fakeZoneEditor({ pick }) }) }));
    const map = container.querySelector(".leaflet-container")!;

    fireEvent.mouseDown(map, { shiftKey: true, button: 0, clientX: -5000, clientY: -5000 });
    fireEvent.mouseMove(window, { clientX: 0, clientY: 0 });
    fireEvent.mouseUp(window, { clientX: 5000, clientY: 5000 });

    expect(pick).toHaveBeenCalledWith(["h1", "h2"]);
  });

  it("lays the stored aerial photo and utility map over the parcel, with their captions", async () => {
    const { container } = render(view());

    await waitFor(() => expect(container.querySelector(".leaflet-aerialPhoto-pane img")).not.toBeNull());
    await waitFor(() => expect(container.querySelector("img.utility-layer--water")).not.toBeNull());
    expect(container.querySelector("img.utility-layer--power")).not.toBeNull();
    expect(screen.getByText(/Zdjęcie pobrane 7 października 2026/)).toBeInTheDocument();
    expect(screen.getByText(/Mapa poglądowa/)).toBeInTheDocument();
  });

  it("shows the editing handles of the shape selected in the Ogród step", () => {
    const editing = { ...gardenEditor(), state: { ...initialEditor(plan.garden), selectedId: "s1" } };
    const { container } = render(view({ editing }));

    expect(container.querySelectorAll(".marker-icon").length).toBeGreaterThanOrEqual(3);
  });

  it("puts a head where the map is clicked while heads are being added, and the source where the source is being placed", () => {
    const add = vi.fn();
    const dispatch = vi.fn();
    const { container, rerender } = render(view({ drawing: drawing({ editor: fakeHeadEditor({ add, adding: true }) }) }));
    const map = container.querySelector(".leaflet-container")!;

    fireEvent.click(map);
    expect(add).toHaveBeenCalledOnce();

    const placing = { ...gardenEditor(dispatch), state: { ...initialEditor(plan.garden), tool: "source" as const } };
    rerender(view({ editing: placing }));
    fireEvent.click(map);
    expect(dispatch).toHaveBeenCalledWith(expect.objectContaining({ type: "source" }));
  });

  it("starts drawing a shape when the draw tool is chosen", () => {
    const drawingState = { ...gardenEditor(), state: { ...initialEditor(plan.garden), tool: "draw" as const } };
    const { container } = render(view({ editing: drawingState }));

    expect(container.querySelector(".leaflet-container")).toHaveClass("geoman-draw-cursor");
  });
});
