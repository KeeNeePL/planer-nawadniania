// The heads of a plan as the owner edits them: whole lists in, whole lists out, as the garden editor does.
// Pure, so the rules of editing are tested without a map. The client holds the heads and sends them whole;
// the server judges them and cuts the zones again.
import type { Coordinate, Head, HeadDraft, NewHead, Nozzle } from "../api/types";
import { setTo, swapNozzle } from "../geometry/nozzle";

function change(heads: Head[], id: string, edit: (head: Head) => Head): Head[] {
  return heads.map((head) => (head.id === id ? edit(head) : head));
}

export function moveHead(heads: Head[], id: string, [x, y]: Coordinate): Head[] {
  return change(heads, id, (head) => ({ ...head, x, y }));
}

export function turnHead(heads: Head[], id: string, orientationDeg: number): Head[] {
  return change(heads, id, (head) => ({ ...head, orientationDeg }));
}

// The head set to an arc of its nozzle, and turned too if `orientationDeg` is given.
export function openHead(heads: Head[], id: string, nozzle: Nozzle, to: { arcDeg: number; orientationDeg?: number }): Head[] {
  return change(heads, id, (head) => ({
    ...setTo(head, nozzle, to.arcDeg),
    orientationDeg: to.orientationDeg ?? head.orientationDeg,
  }));
}

export function swapHeadNozzle(heads: Head[], id: string, nozzle: Nozzle): Head[] {
  return change(heads, id, (head) => swapNozzle(head, nozzle));
}

export function removeHead(heads: Head[], id: string): Head[] {
  return heads.filter((head) => head.id !== id);
}

// An id no head has: "h" and the number after the highest one among the ids that are such.
export function nextHeadId(heads: Head[]): string {
  const numbers = heads.map((head) => /^h(\d+)$/.exec(head.id)).flatMap((match) => (match ? [Number(match[1])] : []));
  let id = `h${Math.max(0, ...numbers) + 1}`;
  while (heads.some((head) => head.id === id)) id += "x";
  return id;
}

// The head a click adds, as the server describes it, named by the next free id.
export function addHead(heads: Head[], added: NewHead): { heads: Head[]; id: string } {
  const id = nextHeadId(heads);
  return { heads: [...heads, { id, ...added }], id };
}

// What the server is sent: where each head stands, its nozzle and arc, and the throw it is set to, which stays
// below the nozzle's own where placement turned the head down. What it draws is the server's to find.
export function toDrafts(heads: Head[]): HeadDraft[] {
  return heads.map(({ id, x, y, nozzleId, pressureBar, orientationDeg, arcDeg, throwM }) => ({
    id,
    x,
    y,
    nozzleId,
    pressureBar,
    orientationDeg,
    arcDeg,
    throwM,
  }));
}

// Whether two lists hold the very same decisions: what the editor has already seen.
export function sameHeads(first: Head[], second: Head[]): boolean {
  return JSON.stringify(toDrafts(first)) === JSON.stringify(toDrafts(second));
}
