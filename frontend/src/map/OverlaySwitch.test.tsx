import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { useState } from "react";
import { describe, expect, it, vi } from "vitest";
import { OVERLAYS_ON, OverlaySwitch, type Overlays } from "./OverlaySwitch";

function renderSwitch(utilityAvailable = true) {
  const seen = vi.fn<(overlays: Overlays) => void>();
  function Harness() {
    const [overlays, setOverlays] = useState(OVERLAYS_ON);
    return (
      <OverlaySwitch
        overlays={overlays}
        utilityAvailable={utilityAvailable}
        onChange={(next) => {
          seen(next);
          setOverlays(next);
        }}
      />
    );
  }
  render(<Harness />);
  return seen;
}

describe("OverlaySwitch", () => {
  it("switches each layer on its own", async () => {
    const seen = renderSwitch();

    await userEvent.click(screen.getByRole("checkbox", { name: "Budynki" }));
    expect(seen).toHaveBeenLastCalledWith({ buildings: false, utility: true });

    await userEvent.click(screen.getByRole("checkbox", { name: "Uzbrojenie terenu" }));
    expect(seen).toHaveBeenLastCalledWith({ buildings: false, utility: false });

    await userEvent.click(screen.getByRole("checkbox", { name: "Budynki" }));
    expect(seen).toHaveBeenLastCalledWith({ buildings: true, utility: false });
  });

  it("greys the utility checkbox out with a tooltip when there is no data, leaving buildings alone", async () => {
    const seen = renderSwitch(false);

    const utility = screen.getByRole("checkbox", { name: "Uzbrojenie terenu" });
    expect(utility).toBeDisabled();
    expect(utility).not.toBeChecked();
    expect(screen.getByTitle("Brak danych")).toContainElement(utility);
    await userEvent.click(utility);
    expect(seen).not.toHaveBeenCalled();
    expect(screen.getByRole("checkbox", { name: "Budynki" })).toBeEnabled();
  });
});
