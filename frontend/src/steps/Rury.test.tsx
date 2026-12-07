import { render, screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it } from "vitest";
import type { PlanLayers } from "../api/types";
import type { PipeEditor } from "../plan/usePipeEditor";
import { fakePipeEditor } from "../testing/pipeEditor";
import { sampleLayers, samplePipes, samplePlan } from "../testing/plans";
import { RuryStep } from "./Rury";

const laid = (overrides: Partial<PlanLayers> = {}) => sampleLayers({ pipes: samplePipes(), ...overrides });

function renderStep(layers: PlanLayers | null = laid(), pipes: PipeEditor = fakePipeEditor()) {
  render(<RuryStep plan={samplePlan({ step: "rury", layers })} pipes={pipes} />);
  return pipes;
}

describe("RuryStep before the pipes are laid", () => {
  it("lays the pipes at once, with no dialog, since there is nothing to lose", async () => {
    renderStep(sampleLayers(), fakePipeEditor({ networks: [] }));

    await userEvent.click(screen.getByRole("button", { name: "Wyznacz rury" }));

    expect(screen.queryByRole("dialog")).not.toBeInTheDocument();
  });
});

describe("RuryStep once the pipes are laid", () => {
  it("lists each zone with the length of its pipe", () => {
    renderStep();

    const [first, second] = screen.getAllByRole("listitem");
    expect(within(first).getByText("Sekcja 1")).toBeInTheDocument();
    expect(first).toHaveTextContent(/1,4\s?m/);
    expect(second).toHaveTextContent(/44\s?m/);
  });

  describe("laying them again", () => {
    it("first names the edited layers whose changes will be lost, and lays them only once confirmed", async () => {
      const pipes = renderStep(laid({ states: { heads: "auto", zones: "auto", pipes: "edited" } }));

      await userEvent.click(screen.getByRole("button", { name: "↻ Wyznacz rury ponownie" }));

      const dialog = screen.getByRole("dialog");
      expect(dialog).toHaveTextContent("Twoje ręczne zmiany w: Rury");
      expect(pipes.lay).not.toHaveBeenCalled();
      await userEvent.click(within(dialog).getByRole("button", { name: "Wyznacz ponownie" }));
      expect(pipes.lay).toHaveBeenCalledOnce();
    });
  });
});
