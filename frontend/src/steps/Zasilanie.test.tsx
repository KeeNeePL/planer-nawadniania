import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { useState } from "react";
import { describe, expect, it, vi, type Mock } from "vitest";
import type { PlannerApi } from "../api/client";
import type { Plan, PumpPreset, Supply, SupplyShortfall, SupplyRequest } from "../api/types";
import { samplePlan } from "../testing/plans";
import { Zasilanie } from "./Zasilanie";

const PUMPS: PumpPreset[] = [
  { id: "small", name: "Mała pompa", flowLpm: 40, pressureBar: 3 },
  { id: "big", name: "Duża pompa", flowLpm: 60, pressureBar: 4.5 },
];

// What the server would answer for a request: the flow and pressure it gives.
function supplyFor(request: SupplyRequest): Supply {
  if (request.mode === "mains") return { ...request, flowLpm: 600 / request.bucketSeconds, shortfall: null };
  if (request.mode === "pump") {
    const preset = PUMPS.find((pump) => pump.id === request.presetId)!;
    return { ...request, flowLpm: preset.flowLpm, pressureBar: preset.pressureBar, shortfall: null };
  }
  return { ...request, shortfall: null };
}

interface Rendered {
  api: { saveSupply: Mock<PlannerApi["saveSupply"]>; listPumpPresets: Mock<PlannerApi["listPumpPresets"]> };
  next: ReturnType<typeof vi.fn>;
  seen: { plan: Plan };
}

// The step as the workspace holds it: the plan it shows takes the supply the server answers with.
function renderZasilanie(
  initial: Plan = samplePlan({ step: "zasilanie" }),
  shortfallFor: (request: SupplyRequest) => SupplyShortfall | null = () => null,
): Rendered {
  const seen = { plan: initial };
  const api = {
    saveSupply: vi.fn(async (_id: string, request: SupplyRequest) => ({
      ...initial,
      supply: { ...supplyFor(request), shortfall: shortfallFor(request) },
    })),
    listPumpPresets: vi.fn(async () => PUMPS),
  };
  const next = vi.fn();
  function Harness() {
    const [plan, setPlan] = useState(initial);
    seen.plan = plan;
    return (
      <Zasilanie
        plan={plan}
        api={api as unknown as PlannerApi}
        onSupply={(supply) => setPlan((current) => ({ ...current, supply }))}
        onNext={next}
      />
    );
  }
  render(<Harness />);
  return { api, next, seen };
}

const SAVED = { timeout: 3000 };

describe("a bucket test on the mains", () => {
  it("saves the seconds and the pressure assumed, and shows the flow they give", async () => {
    const { api } = renderZasilanie();

    await userEvent.type(screen.getByLabelText(/Czas napełnienia wiadra/), "20");

    await vi.waitFor(
      () => expect(api.saveSupply).toHaveBeenLastCalledWith("p1", { mode: "mains", bucketSeconds: 20, pressureBar: 3 }),
      SAVED,
    );
    expect(await screen.findByText("30 l/min", undefined, SAVED)).toBeInTheDocument();
    expect(screen.getByText("3 bar")).toBeInTheDocument();
  });
});

describe("a pump preset", () => {
  it("offers the presets the server lists, and saves the one picked", async () => {
    const { api } = renderZasilanie();
    await userEvent.click(screen.getByRole("radio", { name: "Pompa" }));

    await userEvent.click(await screen.findByRole("radio", { name: /Duża pompa/ }));

    await vi.waitFor(() => expect(api.saveSupply).toHaveBeenCalledExactlyOnceWith("p1", { mode: "pump", presetId: "big" }), SAVED);
    expect(await screen.findByText("60 l/min", undefined, SAVED)).toBeInTheDocument();
    expect(screen.getByText("4,5 bar")).toBeInTheDocument();
  });
});

describe("a save that failed", () => {
  it("says so, and Dalej sends the supply again before moving on", async () => {
    const { api, next } = renderZasilanie();
    api.saveSupply.mockRejectedValueOnce(new Error("offline"));
    await userEvent.type(screen.getByLabelText(/Czas napełnienia wiadra/), "20");

    expect(await screen.findByText(/Nie udało się zapisać zasilania/, undefined, SAVED)).toBeInTheDocument();
    await userEvent.click(screen.getByRole("button", { name: "Dalej" }));

    await vi.waitFor(() => expect(next).toHaveBeenCalledOnce(), SAVED);
    expect(api.saveSupply).toHaveBeenCalledTimes(2);
    expect(screen.queryByText(/Nie udało się zapisać zasilania/)).not.toBeInTheDocument();
  });
});

