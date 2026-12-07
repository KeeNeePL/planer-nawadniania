import { act, renderHook } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { usePersistedFlag } from "./usePersistedFlag";

beforeEach(() => window.localStorage.clear());
afterEach(() => vi.restoreAllMocks());

describe("usePersistedFlag", () => {
  it("remembers a change for the next visit", () => {
    const first = renderHook(() => usePersistedFlag("pokrycie", true));
    act(() => first.result.current[1](false));
    first.unmount();

    expect(renderHook(() => usePersistedFlag("pokrycie", true)).result.current[0]).toBe(false);
  });

  it("still works when the browser lets nothing be stored", () => {
    vi.spyOn(Storage.prototype, "getItem").mockImplementation(() => {
      throw new Error("blocked");
    });
    vi.spyOn(Storage.prototype, "setItem").mockImplementation(() => {
      throw new Error("blocked");
    });
    const hook = renderHook(() => usePersistedFlag("pokrycie", true));

    expect(hook.result.current[0]).toBe(true);
    act(() => hook.result.current[1](false));

    expect(hook.result.current[0]).toBe(false);
  });
});
