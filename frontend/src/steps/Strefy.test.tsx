import { render, screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it } from "vitest";
import type { PlanLayers } from "../api/types";
import type { ZoneEditor } from "../plan/useZoneEditor";
import { sampleLayers } from "../testing/plans";
import { fakeZoneEditor } from "../testing/zoneEditor";
import { ZonesTab } from "./Strefy";

function renderTab(layers: PlanLayers = sampleLayers(), zones: ZoneEditor = fakeZoneEditor()) {
  render(<ZonesTab layers={layers} zones={zones} />);
  return zones;
}

describe("ZonesTab", () => {
  it("lists each zone with its family and pressure, its heads, its flow against the limit and its rates", () => {
    renderTab();

    const [first, second] = screen.getAllByRole("listitem");
    expect(within(first).getByText("Sekcja 1")).toBeInTheDocument();
    expect(first).toHaveTextContent("1 zraszacz");
    expect(first).toHaveTextContent("MP Rotator · 2,8 bar");
    expect(first).toHaveTextContent(/1,3\s?l\/min z 35\s?l\/min/);
    expect(first).toHaveTextContent("opad 10 mm/h");
    expect(second).toHaveTextContent("opad 10–12 mm/h");
  });

  describe("giving heads to zones", () => {
    it("gives the picked heads to the zone pressed", async () => {
      const zones = renderTab(sampleLayers(), fakeZoneEditor({ selected: new Set(["h1", "h2"]) }));

      const [, second] = screen.getAllByRole("listitem");
      await userEvent.click(within(second).getByRole("button", { name: "Przypisz zaznaczone (2)" }));

      expect(zones.assign).toHaveBeenCalledExactlyOnceWith(2);
    });
  });

  describe("deriving the zones again", () => {
    it("asks first when the owner has edited them, and only then cuts them", async () => {
      const zones = renderTab(sampleLayers({ states: { heads: "auto", zones: "edited", pipes: "auto" } }));

      await userEvent.click(screen.getByRole("button", { name: "↻ Wyznacz sekcje ponownie" }));
      expect(zones.deriveAgain).not.toHaveBeenCalled();
      const dialog = screen.getByRole("dialog");
      expect(dialog).toHaveTextContent("Twoje ręczne zmiany w sekcjach");
      await userEvent.click(within(dialog).getByRole("button", { name: "Wyznacz ponownie" }));

      expect(zones.deriveAgain).toHaveBeenCalledOnce();
    });
  });
});
