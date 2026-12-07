import { render, screen } from "@testing-library/react";
import { describe, expect, it } from "vitest";
import { sampleLayers, samplePlan } from "../testing/plans";
import { StepRail } from "./StepRail";

describe("StepRail", () => {
  it("lists the six steps in order, on the current one", () => {
    render(<StepRail current="adres" plan={null} />);

    const steps = screen.getAllByRole("listitem").map((item) => item.textContent);
    expect(steps).toEqual([
      expect.stringContaining("Adres"),
      expect.stringContaining("Ogród"),
      expect.stringContaining("Zasilanie"),
      expect.stringContaining("Plan"),
      expect.stringContaining("Rury"),
      expect.stringContaining("Zakupy"),
    ]);
    expect(screen.getByRole("listitem", { current: "step" })).toHaveTextContent("Adres");
  });

  it("keeps Zakupy locked until the pipes are laid, and says why", () => {
    render(<StepRail current="rury" plan={samplePlan({ layers: sampleLayers() })} />);

    expect(screen.getByText("Zakupy").closest("button")).toBeDisabled();
    expect(screen.getByText("Zakupy").closest("li")).toHaveAttribute("title", "Najpierw wyznacz rury");
  });

  it("locks every step but the current one while a solve runs, and says why", () => {
    render(<StepRail current="plan" plan={samplePlan()} solving />);

    for (const label of ["Adres", "Ogród", "Zasilanie", "Rury", "Zakupy"]) {
      expect(screen.getByText(label).closest("button")).toBeDisabled();
      expect(screen.getByText(label).closest("li")).toHaveAttribute("title", "Trwa liczenie planu");
    }
    expect(screen.getByText("Plan").closest("li")).toHaveTextContent("liczy…");
  });
});
