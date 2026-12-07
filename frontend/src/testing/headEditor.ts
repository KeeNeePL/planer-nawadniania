// A head editor that does nothing, for tests of the components that show one.
import { vi } from "vitest";
import type { HeadEditor } from "../plan/useHeadEditor";
import { sampleLayout, sampleNozzles } from "./plans";

export function fakeHeadEditor(overrides: Partial<HeadEditor> = {}): HeadEditor {
  return {
    heads: sampleLayout().heads,
    selectedId: null,
    select: vi.fn(),
    editable: true,
    adding: false,
    setAdding: vi.fn(),
    nozzles: sampleNozzles(),
    move: vi.fn(),
    turn: vi.fn(),
    open: vi.fn(),
    swap: vi.fn(),
    remove: vi.fn(),
    add: vi.fn(),
    saveFailed: false,
    ...overrides,
  };
}
