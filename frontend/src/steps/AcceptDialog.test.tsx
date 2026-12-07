import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it, vi } from "vitest";
import type { PlanWarning } from "../api/types";
import { AcceptDialog } from "./AcceptDialog";

const warnings = (count: number): PlanWarning[] => Array.from({ length: count }, (_, index) => ({ kind: "k", text: `Ostrzeżenie ${index + 1}` }));

function renderDialog(list: PlanWarning[]) {
  const onAccept = vi.fn();
  const onBack = vi.fn();
  render(<AcceptDialog warnings={list} onAccept={onAccept} onBack={onBack} />);
  return { onAccept, onBack };
}

describe("AcceptDialog", () => {
  it("lists what is worth checking", () => {
    renderDialog(warnings(2));

    expect(screen.getByRole("dialog", { name: "Zanim przejdziesz do zakupów" })).toBeInTheDocument();
    expect(screen.getAllByRole("listitem").map((item) => item.textContent)).toEqual(["Ostrzeżenie 1", "Ostrzeżenie 2"]);
    expect(screen.queryByText(/innych/)).not.toBeInTheDocument();
  });

  it("lets the owner go back or accept anyway", async () => {
    const { onAccept, onBack } = renderDialog(warnings(1));

    await userEvent.click(screen.getByRole("button", { name: "Wróć do edycji" }));
    expect(onBack).toHaveBeenCalledOnce();
    await userEvent.click(screen.getByRole("button", { name: "Akceptuję mimo to" }));
    expect(onAccept).toHaveBeenCalledOnce();
  });
});
