import { render, screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it, vi } from "vitest";
import type { Acceptance } from "../api/types";
import { sampleAcceptance, sampleLayers, samplePlan } from "../testing/plans";
import { Zakupy } from "./Zakupy";

function renderStep(acceptance: Acceptance | null, busy = false) {
  const onAccept = vi.fn();
  render(<Zakupy plan={samplePlan({ step: "zakupy", layers: sampleLayers(), acceptance })} busy={busy} onAccept={onAccept} />);
  return onAccept;
}

describe("Zakupy with an accepted plan", () => {
  it("lists a nozzle with its quantity, price, shop, the date the price was checked and a link", () => {
    renderStep(sampleAcceptance());

    const row = screen.getByRole("row", { name: /MP1000/ });
    expect(within(row).getByText("2 szt.")).toBeInTheDocument();
    expect(within(row).getByText(/43,75/)).toBeInTheDocument();
    expect(within(row).getByText(/87,50/)).toBeInTheDocument();
    const link = within(row).getByRole("link", { name: "gardeno.net" });
    expect(link).toHaveAttribute("href", "https://www.gardeno.net/mp1000");
    expect(link).toHaveAttribute("target", "_blank");
    expect(within(row).getByText(/cena z 2\.10\.2026/)).toBeInTheDocument();
  });
});

describe("Zakupy after the plan changed", () => {
  it("marks the list nieaktualna and offers to accept again", async () => {
    const onAccept = renderStep(sampleAcceptance({ stale: true }));

    expect(screen.getByText(/Lista jest nieaktualna/)).toBeInTheDocument();
    await userEvent.click(screen.getByRole("button", { name: "Zaakceptuj ponownie" }));
    expect(onAccept).toHaveBeenCalledOnce();
  });
});
