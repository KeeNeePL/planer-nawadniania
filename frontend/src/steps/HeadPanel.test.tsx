import { fireEvent, render, screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it, vi } from "vitest";
import type { Head } from "../api/types";
import { sampleLayout, sampleNozzles } from "../testing/plans";
import { HeadPanel } from "./HeadPanel";

const [, fullCircle] = sampleNozzles();
const first: Head = sampleLayout().heads[0]; // an MP1000 at 2.8 bar set to 90°, aimed at 45°

function renderPanel(props: Partial<Parameters<typeof HeadPanel>[0]> = {}) {
  const handlers = { onSwap: vi.fn(), onArc: vi.fn(), onTurn: vi.fn(), onRemove: vi.fn() };
  render(
    <HeadPanel head={first} nozzles={sampleNozzles()} zoneNumber={1} findings={[]} editable {...handlers} {...props} />,
  );
  return handlers;
}

describe("HeadPanel", () => {
  describe("the nozzle picker", () => {
    it("offers every nozzle the supply can run, grouped by operating point", () => {
      renderPanel();

      const groups = screen.getAllByRole("group");
      expect(groups.map((group) => group.getAttribute("label"))).toEqual([
        "MP Rotator · 2,8 bar",
        "MP800 · 2,8 bar",
        "MP Rotator · 2,1 bar",
      ]);
      expect(within(groups[1]).getAllByRole("option").map((option) => option.textContent)).toEqual([
        expect.stringContaining("MP800-360"),
        expect.stringContaining("MP800-90"),
      ]);
    });

    it("hands the nozzle picked on", async () => {
      const { onSwap } = renderPanel();

      await userEvent.selectOptions(screen.getByRole("combobox", { name: "Dysza" }), screen.getByRole("option", { name: /MP800-360/ }));

      expect(onSwap).toHaveBeenCalledExactlyOnceWith(fullCircle);
    });
  });

  describe("the arc", () => {
    it("hands the arc set on", () => {
      const { onArc } = renderPanel();

      fireEvent.change(screen.getByRole("slider", { name: "Kąt łuku" }), { target: { value: "200" } });

      expect(onArc).toHaveBeenCalledExactlyOnceWith(200);
    });
  });
});
