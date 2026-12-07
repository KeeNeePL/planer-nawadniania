import { render, screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it, vi } from "vitest";
import type { PlannerApi } from "../api/client";
import type { PlanSummary } from "../api/types";
import { samplePlan, sampleSummary } from "../testing/plans";
import { MojeOgrody } from "./MojeOgrody";

// A planner holding these gardens: renaming and deleting change what the next listing returns.
function fakeApi(plans: PlanSummary[], overrides: Partial<PlannerApi> = {}) {
  let current = plans;
  const api = {
    listPlans: vi.fn(async () => current),
    renamePlan: vi.fn(async (id: string, name: string) => {
      current = current.map((plan) => (plan.id === id ? { ...plan, name } : plan));
      return samplePlan({ id, name });
    }),
    deletePlan: vi.fn(async (id: string) => {
      current = current.filter((plan) => plan.id !== id);
    }),
    ...overrides,
  };
  return api satisfies Partial<PlannerApi> as unknown as PlannerApi & typeof api;
}

const front = sampleSummary({ id: "a", name: "Przód domu", address: "Czernica, ulica Kolejowa 3", status: "planned" });
const back = sampleSummary({ id: "b", name: "Wrocław, Rynek 1", address: "Wrocław, Rynek 1", status: "accepted" });

const card = (title: string) => screen.getByText(title).closest("li") as HTMLElement;

describe("MojeOgrody", () => {
  it("lists the gardens in the order given, with address, status and last change", async () => {
    render(<MojeOgrody api={fakeApi([front, back])} />);

    const cards = await screen.findAllByRole("listitem");
    expect(cards).toHaveLength(2);
    expect(cards[0]).toHaveTextContent("Przód domu");
    expect(cards[0]).toHaveTextContent("Czernica, ulica Kolejowa 3");
    expect(cards[0]).toHaveTextContent("plan gotowy");
    expect(cards[0]).toHaveTextContent(/Zmieniono 5 października 2026/);
    expect(cards[1]).toHaveTextContent("plan zaakceptowany");
  });

  it("renames a garden and shows the new name", async () => {
    const api = fakeApi([front, back]);
    render(<MojeOgrody api={api} />);
    await screen.findByText("Przód domu");

    await userEvent.click(within(card("Przód domu")).getByRole("button", { name: "Zmień nazwę" }));
    const input = screen.getByLabelText("Nazwa ogrodu");
    expect(input).toHaveValue("Przód domu");
    await userEvent.clear(input);
    await userEvent.type(input, "Ogród za domem");
    await userEvent.click(screen.getByRole("button", { name: "Zapisz" }));

    expect(api.renamePlan).toHaveBeenCalledExactlyOnceWith("a", "Ogród za domem");
    expect(await screen.findByText("Ogród za domem")).toBeInTheDocument();
    expect(screen.queryByLabelText("Nazwa ogrodu")).not.toBeInTheDocument();
  });

  it("asks before deleting, and deletes only once confirmed", async () => {
    const api = fakeApi([front, back]);
    render(<MojeOgrody api={api} />);
    await screen.findByText("Przód domu");

    await userEvent.click(within(card("Przód domu")).getByRole("button", { name: "Usuń" }));
    const dialog = screen.getByRole("dialog");
    expect(dialog).toHaveTextContent("Usunąć ogród „Przód domu”?");
    expect(dialog).toHaveTextContent("Tego nie da się cofnąć.");
    expect(api.deletePlan).not.toHaveBeenCalled();
    await userEvent.click(within(dialog).getByRole("button", { name: "Usuń ogród" }));

    expect(api.deletePlan).toHaveBeenCalledExactlyOnceWith("a");
    await vi.waitFor(() => expect(screen.queryByText("Przód domu")).not.toBeInTheDocument());
    expect(screen.getByText("Wrocław, Rynek 1")).toBeInTheDocument();
  });
});
