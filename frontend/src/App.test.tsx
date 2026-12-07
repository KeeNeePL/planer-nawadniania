import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import type { ReactNode } from "react";
import { beforeEach, describe, expect, it, vi } from "vitest";
import type { PlannerApi } from "./api/client";
import type { Plan } from "./api/types";
import { App } from "./App";
import { fakeApi as plannerApi } from "./testing/api";
import {
  sampleJob,
  sampleLayers,
  sampleLayout,
  samplePipes,
  samplePlan,
} from "./testing/plans";

// The map is not drawn here, but what it is given to lay over itself is.
vi.mock("./map/MapView", () => ({ MapView: ({ overlay }: { overlay?: ReactNode }) => <>{overlay}</> }));

const searching = (overrides: Partial<Plan> = {}) =>
  samplePlan({ stages: { buildings: "pending", utility: "done", aerial: "done" }, garden: { ...samplePlan().garden, shapes: [] }, ...overrides });

// A new plan and a new address both start with the buildings still being looked for.
const fakeApi = (overrides: Partial<PlannerApi> = {}) =>
  plannerApi({
    createPlan: vi.fn(async () => searching()),
    lookUpAgain: vi.fn(async () => searching({ address: { typed: "x", matched: "Wrocław, Rynek 1" } })),
    ...overrides,
  });

beforeEach(() => {
  window.location.hash = "#/new";
});

describe("App building stage", () => {
  it("starts the building import once the parcel is shown, and ends the status line with it", async () => {
    let finish: (plan: Plan) => void = () => {};
    const api = fakeApi({ importBuildings: vi.fn(() => new Promise<Plan>((resolve) => (finish = resolve))) });
    render(<App api={api} />);

    await userEvent.type(screen.getByLabelText("Adres"), "Czernica, Kolejowa 3");
    await userEvent.click(screen.getByRole("button", { name: "Szukaj działki" }));

    expect(await screen.findByText("Szukamy budynków…")).toBeInTheDocument();
    expect(api.importBuildings).toHaveBeenCalledExactlyOnceWith("p1");
    finish(samplePlan());
    await vi.waitFor(() => expect(screen.queryByText("Szukamy budynków…")).not.toBeInTheDocument());
  });

  it("ignores the old address's buildings after the address is changed mid-search", async () => {
    let finishOld: (plan: Plan) => void = () => {};
    const importBuildings = vi
      .fn<PlannerApi["importBuildings"]>()
      .mockImplementationOnce(() => new Promise<Plan>((resolve) => (finishOld = resolve)))
      .mockImplementation(() => new Promise<Plan>(() => {}));
    const api = fakeApi({ getPlan: vi.fn(async () => searching()), importBuildings });
    window.location.hash = "#/plan/p1";
    render(<App api={api} />);
    await userEvent.click(await screen.findByRole("button", { name: "Zmień adres" }));
    await userEvent.clear(screen.getByLabelText("Adres"));
    await userEvent.type(screen.getByLabelText("Adres"), "Wrocław, Rynek 1");
    await userEvent.click(screen.getByRole("button", { name: "Szukaj działki" }));
    await screen.findByText("Wrocław, Rynek 1");

    finishOld(samplePlan());

    await vi.waitFor(() => expect(importBuildings).toHaveBeenCalledTimes(2));
    expect(screen.getByText("Wrocław, Rynek 1")).toBeInTheDocument();
    expect(screen.getByText("Szukamy budynków…")).toBeInTheDocument();
  });
});

describe("App start screen", () => {
  it("reopens a plan on the step it was last on", async () => {
    window.location.hash = "#/plan/p1";
    const api = fakeApi({ getPlan: vi.fn(async () => samplePlan({ step: "ogrod" })) });
    render(<App api={api} />);

    expect(await screen.findByRole("heading", { name: "Opisz swój ogród" })).toBeInTheDocument();
    expect(screen.getByRole("listitem", { current: "step" })).toHaveTextContent("Ogród");
  });
});

describe("App Plan step", () => {
  const known = { mode: "known", flowLpm: 35, pressureBar: 2.5, shortfall: null } as const;
  const withSource = (overrides: Partial<Plan> = {}) =>
    samplePlan({
      step: "plan",
      supply: known,
      garden: { ...samplePlan().garden, source: [500_002, 300_002] },
      ...overrides,
    });
  const SOLVING = { timeout: 5000 };
  // The rail's entry for a step; its name alone would also match a heading of the same name.
  const rail = (name: string) => screen.getByText(name, { selector: ".rail__label" }).closest("li")!;
  // The rail's entry for a step; its name alone would also match a heading of the same name.

  it("keeps the layout the solve ends with: the rail unlocks and the plan is ready", async () => {
    window.location.hash = "#/plan/p1";
    let finished = false;
    const api = fakeApi({
      getPlan: vi.fn(async () => (finished ? withSource({ layers: sampleLayers() }) : withSource())),
      getSolve: vi.fn(async () => {
        finished = true;
        return sampleJob({ state: "finished", best: sampleLayout() });
      }),
    });
    render(<App api={api} />);

    await userEvent.click(await screen.findByRole("button", { name: "Zaplanuj" }));

    await vi.waitFor(() => expect(rail("Plan")).toHaveTextContent("gotowy"), SOLVING);
    expect(rail("Ogród").querySelector("button")!).toBeEnabled();
    expect(screen.queryByText("Układamy plan…")).not.toBeInTheDocument();
    expect(screen.getByText(/87,50\s?zł/)).toBeInTheDocument();
  }, 15_000);

  it("shows the zones of the plan when the Sekcje layer is opened", async () => {
    window.location.hash = "#/plan/p1";
    const api = fakeApi({ getPlan: vi.fn(async () => withSource({ layers: sampleLayers() })) });
    render(<App api={api} />);

    await userEvent.click(await screen.findByRole("tab", { name: "Sekcje" }));

    expect(screen.getByText("Sekcja 1")).toBeInTheDocument();
    expect(screen.getByText("Sekcja 2")).toBeInTheDocument();
    await userEvent.click(screen.getByRole("tab", { name: "Zraszacze" }));
    expect(screen.getByText("Suchy trawnik")).toBeInTheDocument();
  });

  it("greys the plan out when the garden changes after it", async () => {
    window.location.hash = "#/plan/p1";
    const api = fakeApi({
      getPlan: vi.fn(async () => withSource({ step: "ogrod", layers: sampleLayers() })),
    });
    render(<App api={api} />);
    await screen.findByRole("heading", { name: "Opisz swój ogród" });
    expect(rail("Plan")).toHaveTextContent("gotowy");

    // Removing the imported house is a change to the garden.
    await userEvent.click(screen.getByRole("button", { name: /Budynek.*z ewidencji/ }));
    await userEvent.click(screen.getByRole("button", { name: "Usuń kształt" }));

    await vi.waitFor(() => expect(rail("Plan")).toHaveTextContent("nieaktualny"));
  });
});

describe("App Zakupy step", () => {
  const known = { mode: "known", flowLpm: 35, pressureBar: 2.5, shortfall: null } as const;
  // A plan on the Rury step, its pipes laid.
  const planned = (overrides: Partial<Plan> = {}) =>
    samplePlan({
      step: "rury",
      supply: known,
      garden: { ...samplePlan().garden, source: [500_002, 300_002] },
      layers: sampleLayers({ pipes: samplePipes() }),
      ...overrides,
    });
  const finish = () => screen.findByRole("button", { name: "Gotowe — przejdź do zakupów" });
  const worry = { kind: "dry_lawn", text: "12 m² trawnika zostanie suche." };

  it("accepts despite the warnings when the owner says so", async () => {
    window.location.hash = "#/plan/p1";
    const api = fakeApi({ getPlan: vi.fn(async () => planned()), getWarnings: vi.fn(async () => [worry]) });
    render(<App api={api} />);
    await userEvent.click(await finish());

    await userEvent.click(await screen.findByRole("button", { name: "Akceptuję mimo to" }));

    expect(await screen.findByRole("heading", { name: "Lista zakupów" })).toBeInTheDocument();
    expect(api.acceptPlan).toHaveBeenCalledOnce();
  });
});
