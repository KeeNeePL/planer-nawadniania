// A zone editor that does nothing, for tests of the components that show one.
import { vi } from "vitest";
import type { ZoneEditor } from "../plan/useZoneEditor";

export function fakeZoneEditor(overrides: Partial<ZoneEditor> = {}): ZoneEditor {
  return {
    selected: new Set(),
    toggle: vi.fn(),
    pick: vi.fn(),
    clear: vi.fn(),
    editable: true,
    busy: false,
    assign: vi.fn(),
    add: vi.fn(),
    remove: vi.fn(),
    deriveAgain: vi.fn(),
    failed: false,
    ...overrides,
  };
}
