import { render, screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { useState } from "react";
import { describe, expect, it } from "vitest";
import type { PlannerApi } from "../api/client";
import type { Plan } from "../api/types";
import { fakeApi } from "../testing/api";
import { drawnBed, importedHouse, samplePlan } from "../testing/plans";
import { Adres } from "./Adres";

// The step as the workspace holds it: the plan it shows is the last one it reported.
function renderAdres(api: PlannerApi, initial: Plan | null = null) {
  function Harness() {
    const [plan, setPlan] = useState(initial);
    return <Adres plan={plan} api={api} onPlan={setPlan} onNext={() => {}} />;
  }
  return render(<Harness />);
}

async function search(address: string) {
  const input = screen.getByLabelText("Adres");
  await userEvent.clear(input);
  await userEvent.type(input, address);
  await userEvent.click(screen.getByRole("button", { name: "Szukaj działki" }));
}

describe("Adres", () => {
  it("looks a typed address up and shows where it matched and the parcel area", async () => {
    const api = fakeApi();
    renderAdres(api);

    await search("Czernica, Kolejowa 3");

    expect(api.createPlan).toHaveBeenCalledWith("Czernica, Kolejowa 3");
    expect(await screen.findByText("Czernica, ulica Kolejowa 3")).toBeInTheDocument();
    expect(screen.getByText(/1234 m²/)).toBeInTheDocument();
    expect(document.body).not.toHaveTextContent("022301");
  });

  it("does not search for a blank address", async () => {
    renderAdres(fakeApi());

    await userEvent.type(screen.getByLabelText("Adres"), "   ");

    expect(screen.getByRole("button", { name: "Szukaj działki" })).toBeDisabled();
  });

  describe("Zmień adres", () => {
    it("warns that drawn shapes would be discarded, and keeps them if the user backs out", async () => {
      const api = fakeApi();
      const plan = samplePlan();
      plan.garden.shapes = [importedHouse, drawnBed];
      renderAdres(api, plan);

      await userEvent.click(screen.getByRole("button", { name: "Zmień adres" }));
      await search("Wrocław, Rynek 1");

      const dialog = screen.getByRole("dialog", { name: "Zmienić adres?" });
      expect(dialog).toHaveTextContent(/zostaną usunięte/);
      await userEvent.click(within(dialog).getByRole("button", { name: "Anuluj" }));

      expect(screen.queryByRole("dialog")).not.toBeInTheDocument();
      expect(api.lookUpAgain).not.toHaveBeenCalled();
    });
  });
});
