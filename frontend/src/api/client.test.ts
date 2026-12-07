import { afterEach, describe, expect, it, vi } from "vitest";
import { ApiError, httpApi } from "./client";

const answer = (status: number, body?: unknown) => new Response(body === undefined ? null : JSON.stringify(body), { status });

afterEach(() => vi.unstubAllGlobals());

describe("the planner API client", () => {
  it("sends each call to its route, with the body the server reads", async () => {
    const fetch = vi.fn(async () => answer(200, {}));
    vi.stubGlobal("fetch", fetch);

    await httpApi().saveZones("p 1", [["h1", "h2"], ["h3"]]);

    expect(fetch).toHaveBeenCalledWith(
      "/api/plans/p%201/zones",
      expect.objectContaining({ method: "PUT", body: JSON.stringify({ zones: [{ headIds: ["h1", "h2"] }, { headIds: ["h3"] }] }) }),
    );
  });

  it("answers nothing for a call that has no body, and unwraps the warnings", async () => {
    vi.stubGlobal("fetch", vi.fn(async (path: string) => (path.endsWith("/warnings") ? answer(200, { warnings: [{ kind: "dry_lawn", text: "x" }] }) : answer(204))));

    await expect(httpApi().deletePlan("p1")).resolves.toBeUndefined();
    await expect(httpApi().getWarnings("p1")).resolves.toEqual([{ kind: "dry_lawn", text: "x" }]);
  });

  it("names why a call failed: the server's code, unknown for any other, offline when it cannot be reached", async () => {
    const api = httpApi();
    vi.stubGlobal("fetch", vi.fn(async () => answer(404, { detail: { code: "plan_not_found" } })));
    await expect(api.getPlan("p1")).rejects.toEqual(new ApiError("plan_not_found"));

    vi.stubGlobal("fetch", vi.fn(async () => answer(500, { detail: "boom" })));
    await expect(api.getPlan("p1")).rejects.toEqual(new ApiError("unknown"));

    vi.stubGlobal("fetch", vi.fn(async () => Promise.reject(new TypeError("Failed to fetch"))));
    await expect(api.getPlan("p1")).rejects.toEqual(new ApiError("offline"));
  });
});
