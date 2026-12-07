// What a head's nozzle throws at the arc it is set to. The server holds the rule and
// answers with the throw of every head it saves; this is the same rule, so a head can be drawn while it is
// being dragged or opened without waiting for the server.
import type { Head, Nozzle } from "../api/types";

// An arc this close to a published one is that one: the figure went through a rounding.
const ARC_TOLERANCE_DEG = 0.05;

export function nozzleOf(nozzles: Nozzle[], head: Pick<Head, "nozzleId" | "pressureBar">): Nozzle | undefined {
  return nozzles.find((nozzle) => nozzle.id === head.nozzleId && nozzle.pressureBar === head.pressureBar);
}

// An adjustable nozzle publishes several arcs and can be set to any between them.
export function isAdjustable(nozzle: Nozzle): boolean {
  return nozzle.rows.length > 1;
}

// The narrowest and the widest arc the nozzle can be set to, in degrees.
export function arcRange(nozzle: Nozzle): [number, number] {
  const arcs = nozzle.rows.map((row) => row.arcDeg);
  return [Math.min(...arcs), Math.max(...arcs)];
}

// The throw at an arc: the published one at a published arc, the shorter of the two throws between two
// published arcs, and nothing outside the span of the rows, where nothing is published.
export function throwAt(nozzle: Nozzle, arcDeg: number): number | null {
  const rows = [...nozzle.rows].sort((a, b) => a.arcDeg - b.arcDeg);
  const exact = rows.find((row) => Math.abs(row.arcDeg - arcDeg) <= ARC_TOLERANCE_DEG);
  if (exact !== undefined) return exact.throwM;
  for (let index = 0; index + 1 < rows.length; index++) {
    const [narrower, wider] = [rows[index], rows[index + 1]];
    if (narrower.arcDeg < arcDeg && arcDeg < wider.arcDeg) return Math.min(narrower.throwM, wider.throwM);
  }
  return null;
}

// The head set to an arc of its nozzle, kept inside what the nozzle publishes, with the throw that gives.
export function setTo(head: Head, nozzle: Nozzle, arcDeg: number): Head {
  const [narrowest, widest] = arcRange(nozzle);
  const arc = Math.min(Math.max(arcDeg, narrowest), widest);
  return { ...head, arcDeg: arc, throwM: throwAt(nozzle, arc) ?? head.throwM };
}

function nearestArc(nozzle: Nozzle, arcDeg: number): number {
  return nozzle.rows.reduce((nearest, row) => (Math.abs(row.arcDeg - arcDeg) < Math.abs(nearest - arcDeg) ? row.arcDeg : nearest), nozzle.rows[0].arcDeg);
}

// The head carrying another nozzle: where it stands and where it points stay, and so does its arc where the
// new nozzle can be set to it, else the nearest arc it can.
export function swapNozzle(head: Head, nozzle: Nozzle): Head {
  const arc = throwAt(nozzle, head.arcDeg) === null ? nearestArc(nozzle, head.arcDeg) : head.arcDeg;
  return setTo(
    { ...head, nozzleId: nozzle.id, family: nozzle.family, pressureBar: nozzle.pressureBar },
    nozzle,
    arc,
  );
}

interface OperatingPointGroup {
  family: string;
  pressureBar: number | null;
  nozzles: Nozzle[];
}

// The nozzles grouped by operating point, a family at one pressure, in the order the catalog names them;
// the head's own operating point, if given, goes first.
export function groupByOperatingPoint(
  nozzles: Nozzle[],
  own: { family: string; pressureBar: number | null } | null,
): OperatingPointGroup[] {
  const groups: OperatingPointGroup[] = [];
  for (const nozzle of nozzles) {
    const group = groups.find((g) => g.family === nozzle.family && g.pressureBar === nozzle.pressureBar);
    if (group === undefined) groups.push({ family: nozzle.family, pressureBar: nozzle.pressureBar, nozzles: [nozzle] });
    else group.nozzles.push(nozzle);
  }
  const first = groups.findIndex((g) => own !== null && g.family === own.family && g.pressureBar === own.pressureBar);
  return first <= 0 ? groups : [groups[first], ...groups.slice(0, first), ...groups.slice(first + 1)];
}
