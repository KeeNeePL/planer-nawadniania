import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it, vi } from "vitest";
import { fakeHeadEditor } from "../testing/headEditor";
import { sampleLayers } from "../testing/plans";
import { HeadsTab } from "./Zraszacze";

function renderTab(props: Partial<Parameters<typeof HeadsTab>[0]> = {}) {
  const handlers = { onCoverage: vi.fn(), onPlanAgain: vi.fn() };
  render(<HeadsTab layers={sampleLayers()} heads={fakeHeadEditor()} coverage blocked={false} {...handlers} {...props} />);
  return handlers;
}

describe("the heads of a plan", () => {
  it("shows what the plan costs and leaves dry, lets the coverage be switched and the plan be made again", async () => {
    const { onCoverage, onPlanAgain } = renderTab();

    expect(screen.getByText("Suchy trawnik")).toBeInTheDocument();
    expect(screen.getByText("Kliknij zraszacz na mapie, żeby go zmienić.")).toBeInTheDocument();
    await userEvent.click(screen.getByRole("checkbox", { name: /Pokrycie/ }));
    expect(onCoverage).toHaveBeenCalledWith(false);
    await userEvent.click(screen.getByRole("button", { name: /Wyznacz zraszacze ponownie/ }));
    expect(onPlanAgain).toHaveBeenCalledOnce();
  });

  it("adds a head by a click on the map, and shows the panel of the head selected there", async () => {
    const setAdding = vi.fn();
    renderTab({ heads: fakeHeadEditor({ setAdding, selectedId: "h1" }) });

    await userEvent.click(screen.getByRole("button", { name: "+ Dodaj zraszacz" }));
    expect(setAdding).toHaveBeenCalledWith(true);
    expect(screen.queryByText("Kliknij zraszacz na mapie, żeby go zmienić.")).not.toBeInTheDocument();
    expect(screen.getByRole("button", { name: /Usuń/ })).toBeInTheDocument();
  });
});
