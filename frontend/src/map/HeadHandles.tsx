import L from "leaflet";
import { useState } from "react";
import { Marker } from "react-leaflet";
import type { Coordinate, Head, Nozzle } from "../api/types";
import { arcFromFlank, headHandles, orientationTowards } from "../geometry/handles";
import { arcRange, isAdjustable } from "../geometry/nozzle";
import { fromLatLng, toLatLng, type LatLng } from "../geometry/projection";

const icon = (kind: string, title: string) =>
  L.divIcon({ className: `head-handle head-handle--${kind}`, html: `<span title="${title}"></span>`, iconSize: [16, 16], iconAnchor: [8, 8] });

const ICONS = {
  move: icon("move", "Przesuń"),
  rotate: icon("rotate", "Obróć"),
  arcStart: icon("arc", "Zmień łuk"),
  arcEnd: icon("arc", "Zmień łuk"),
};

type Kind = keyof typeof ICONS;

interface Props {
  head: Head;
  // The nozzle the head carries, if the supply still runs it: the arc handles need its arc range.
  nozzle: Nozzle | undefined;
  onMove: (point: Coordinate) => void;
  onTurn: (orientationDeg: number) => void;
  onArc: (to: { orientationDeg: number; arcDeg: number }) => void;
}

function pointerOf(event: L.LeafletEvent): Coordinate {
  const { lat, lng } = (event.target as L.Marker).getLatLng();
  return fromLatLng([lat, lng]);
}

// The handles of the selected head: one to move it, one to turn it (not on a full circle), and for an adjustable nozzle
// one at each end of the arc. The head follows the pointer as a handle is dragged; the server is asked after a pause.
// A handle being dragged stays under the pointer, wherever the head it sets would put it, and takes its place when let go:
// otherwise the pointer would be let go over the map, and the click that follows would clear the selection.
export function HeadHandles({ head, nozzle, onMove, onTurn, onArc }: Props) {
  const handles = headHandles(head);
  const range = nozzle !== undefined && isAdjustable(nozzle) ? arcRange(nozzle) : null;
  // react-leaflet moves a marker whenever its position is another object, so the held position is made once.
  const [held, setHeld] = useState<{ kind: Kind; at: LatLng } | null>(null);

  function handle(kind: Kind, at: Coordinate | null, dragged: (pointer: Coordinate) => void) {
    if (at === null) return null;
    return (
      <Marker
        key={kind}
        position={held?.kind === kind ? held.at : toLatLng(at)}
        icon={ICONS[kind]}
        draggable
        pmIgnore
        eventHandlers={{
          dragstart: () => setHeld({ kind, at: toLatLng(at) }),
          drag: (event) => dragged(pointerOf(event)),
          dragend: () => setHeld(null),
        }}
      />
    );
  }

  return (
    <>
      {handle("move", handles.move, onMove)}
      {handle("rotate", handles.rotate, (pointer) => onTurn(orientationTowards(head, pointer)))}
      {range !== null && handle("arcStart", handles.arcStart, (pointer) => onArc(arcFromFlank(head, "start", pointer, range)))}
      {range !== null && handle("arcEnd", handles.arcEnd, (pointer) => onArc(arcFromFlank(head, "end", pointer, range)))}
    </>
  );
}
