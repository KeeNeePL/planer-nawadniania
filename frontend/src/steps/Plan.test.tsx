import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it, vi } from "vitest";
import type { HeadEditor } from "../plan/useHeadEditor";
import type { Solve } from "../plan/useSolve";
import type { ZoneEditor } from "../plan/useZoneEditor";
import type { PlanLayer } from "../plan/zones";
import { fakeHeadEditor } from "../testing/headEditor";
import { fakeZoneEditor } from "../testing/zoneEditor";
import { sampleLayers, samplePlan } from "../testing/plans";
import { PlanStep } from "./Plan";

const supply = { mode: "known", flowLpm: 35, pressureBar: 2.5, shortfall: null } as const;
const ready = samplePlan({ supply, garden: { ...samplePlan().garden, source: [500_002, 300_002] } });

function fakeSolve(overrides: Partial<Solve> = {}): Solve {
  return {
    phase: "idle",
    running: false,
    failure: null,
    start: vi.fn(),
    cancel: vi.fn(),
    ...overrides,
  };
}

interface StepProps {
  plan?: typeof ready;
  blocker?: string | null;
  solve?: Solve;
  layer?: PlanLayer;
  onLayer?: () => void;
  heads?: HeadEditor;
  zones?: ZoneEditor;
  coverage?: boolean;
  onCoverage?: (on: boolean) => void;
}

function renderStep(props: StepProps = {}) {
  const solve = props.solve ?? fakeSolve();
  render(
    <PlanStep
      plan={props.plan ?? ready}
      blocker={props.blocker ?? null}
      lawnAreaM2={1170.4}
      solve={solve}
      layer={props.layer ?? "zraszacze"}
      onLayer={props.onLayer ?? vi.fn()}
      heads={props.heads ?? fakeHeadEditor()}
      zones={props.zones ?? fakeZoneEditor()}
      coverage={props.coverage ?? true}
      onCoverage={props.onCoverage ?? vi.fn()}
    />,
  );
  return solve;
}

describe("PlanStep before a plan", () => {
  it("disables Zaplanuj and says why", async () => {
    const solve = renderStep({ blocker: "Postaw ujęcie wody w kroku Ogród." });

    const button = screen.getByRole("button", { name: "Zaplanuj" });
    expect(button).toBeDisabled();
    expect(button).toHaveAttribute("title", "Postaw ujęcie wody w kroku Ogród.");
    expect(screen.getByText("Postaw ujęcie wody w kroku Ogród.", { selector: ".notice" })).toBeInTheDocument();
    await userEvent.click(button);
    expect(solve.start).not.toHaveBeenCalled();
  });
});

describe("PlanStep with a plan", () => {
  it("shows what the layout costs, its heads and the dry lawn", () => {
    renderStep({ plan: { ...ready, layers: sampleLayers() } });

    expect(screen.getByText(/87,50\s?zł/)).toBeInTheDocument();
    expect(screen.getByText("2")).toBeInTheDocument();
    expect(screen.getByText("Suchy trawnik").previousElementSibling).toHaveTextContent(/0,3 m²/);
    expect(screen.queryByText("Plan jest nieaktualny.")).not.toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Zaplanuj ponownie" })).not.toBeInTheDocument();
  });
});

describe("PlanStep editing the heads", () => {
  const withLayers = (overrides: Parameters<typeof sampleLayers>[0] = {}) => ({ ...ready, layers: sampleLayers(overrides) });

  describe("planning the heads again", () => {
    it("asks first when a layer is edited, naming the edited layers", async () => {
      const solve = renderStep({ plan: withLayers({ states: { heads: "edited", zones: "edited", pipes: "auto" } }) });

      await userEvent.click(screen.getByRole("button", { name: "↻ Wyznacz zraszacze ponownie" }));

      expect(screen.getByRole("dialog")).toHaveTextContent("Zraszacze, Sekcje");
      expect(solve.start).not.toHaveBeenCalled();
    });
  });
});

describe("PlanStep while a solve runs", () => {
  const running = (overrides: Partial<Solve> = {}) => fakeSolve({ phase: "running", running: true, ...overrides });

  it("says that planning is under way and offers only to abandon the solve", () => {
    renderStep({ solve: running() });

    expect(screen.getByText("Liczymy plan")).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Przerwij" })).toBeEnabled();
    expect(screen.queryByRole("button", { name: "Zaplanuj" })).not.toBeInTheDocument();
    expect(screen.queryByRole("button", { name: /Wystarczy/ })).not.toBeInTheDocument();
    expect(screen.queryByText(/najlepszy dotąd/)).not.toBeInTheDocument();
  });
});

