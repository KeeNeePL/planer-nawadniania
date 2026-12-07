// A pipe editor that does nothing, for tests of the components that show one.
import { vi } from "vitest";
import type { PipeEditor } from "../plan/usePipeEditor";
import { samplePipes } from "./plans";

export function fakePipeEditor(overrides: Partial<PipeEditor> = {}): PipeEditor {
  return {
    networks: samplePipes(),
    editable: true,
    laying: false,
    lay: vi.fn(),
    zone: null,
    selectZone: vi.fn(),
    segment: null,
    node: null,
    selectSegment: vi.fn(),
    selectNode: vi.fn(),
    move: vi.fn(),
    settle: vi.fn(),
    bend: vi.fn(),
    removeSegment: vi.fn(),
    removeBend: vi.fn(),
    drawing: false,
    drawFrom: null,
    setDrawing: vi.fn(),
    draw: vi.fn(),
    saveFailed: false,
    failure: null,
    ...overrides,
  };
}
