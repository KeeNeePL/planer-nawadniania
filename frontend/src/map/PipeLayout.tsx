import L from "leaflet";
import { useEffect, useMemo, useState } from "react";
import { CircleMarker, Marker, Polyline, Tooltip, useMap, useMapEvents } from "react-leaflet";
import type { Coordinate, Head, PipeNetwork } from "../api/types";
import { metersPerPixel, nodeOffsets, pipeLength, segmentLength } from "../geometry/pipes";
import { fromLatLng, toLatLng } from "../geometry/projection";
import { networkOf, snapped } from "../plan/pipeEditor";
import type { PipeEditor } from "../plan/usePipeEditor";
import { formatLength, zoneColor } from "../plan/zones";

// Pipes that share a route lie this many pixels apart, however far the map is zoomed.
const GAP_PX = 4;
// A point being dragged or drawn snaps to a head, the manifold or a point of a pipe within this many pixels.
const SNAP_PX = 12;
// Pipes are thin; the line that takes hover and clicks is wider so that a pipe can be hit.
const PIPE_WEIGHT = 2;
const HIT_WEIGHT = 12;
// Pipes of the zones that are not selected fade to this.
const FADED_OPACITY = 0.2;
const STALE_COLOR = "#8a8f8c";

const nodeIcon = (selected: boolean) =>
  L.divIcon({
    className: `pipe-node${selected ? " pipe-node--selected" : ""}`,
    html: "<span></span>",
    iconSize: [14, 14],
    iconAnchor: [7, 7],
  });
const BEND_ICON = L.divIcon({ className: "pipe-bend", html: '<span title="Dodaj zakręt">+</span>', iconSize: [16, 16], iconAnchor: [8, 8] });

// What the Rury step draws on the map.
export interface PipeDrawing {
  editor: PipeEditor;
  // The plan's heads and their zones, for where a pipe may end.
  heads: Head[];
  zones: { number: number; headIds: string[] }[];
  source: Coordinate | null;
  stale: boolean;
}

function pointerOf(event: L.LeafletEvent): Coordinate {
  const { lat, lng } = (event.target as L.Marker).getLatLng();
  return fromLatLng([lat, lng]);
}

// Each zone's pipe, thin and in its zone's colour, side by side where zones share a route. Hovering a pipe
// shows its zone and lengths. Selecting a zone's pipe fades the others and shows its points, which are dragged; the "+" on a
// segment adds a bend. While drawing, each click of the map adds a segment that snaps to heads and the manifold.
export function PipeLayout({ drawing }: { drawing: PipeDrawing }) {
  const { editor, heads, zones, source, stale } = drawing;
  const map = useMap();
  // The offsets are in pixels, so they are worked out again on every zoom.
  const [zoom, setZoom] = useState(map.getZoom());
  const [held, setHeld] = useState<{ node: number; at: [number, number] } | null>(null);
  useMapEvents({ zoomend: () => setZoom(map.getZoom()) });

  const snapRadiusM = SNAP_PX * metersPerPixel(map.getCenter().lat, zoom);
  const zoneHeads = (number: number) => {
    const ids = new Set(zones.find((zone) => zone.number === number)?.headIds ?? []);
    return heads.filter((head) => ids.has(head.id));
  };
  const snapFor = (point: Coordinate, number: number, without: number | null = null): Coordinate => {
    const networks = editor.networks.map((network) =>
      network.zoneNumber === number && without !== null ? { ...network, nodes: network.nodes.filter((_, index) => index !== without) } : network,
    );
    return snapped(point, snapRadiusM, { heads: zoneHeads(number), source, networks });
  };

  const pinned = useMemo<Coordinate[]>(() => [...heads.map((head): Coordinate => [head.x, head.y]), ...(source === null ? [] : [source])], [heads, source]);
  const offsets = useMemo(() => {
    const project = (point: Coordinate): Coordinate => {
      const at = map.project(L.latLng(toLatLng(point)), zoom);
      return [at.x, at.y];
    };
    return nodeOffsets(editor.networks, project, GAP_PX, pinned);
    // The map is read only for its projection at this zoom.
  }, [editor.networks, pinned, zoom, map]);
  // The selected zone is drawn where it stands, so that its points are on it.
  const place = (network: PipeNetwork, node: number): [number, number] => {
    const [lat, lng] = toLatLng(network.nodes[node]);
    const offset = network.zoneNumber === editor.zone ? [0, 0] : (offsets.get(network.zoneNumber)?.[node] ?? [0, 0]);
    if (offset[0] === 0 && offset[1] === 0) return [lat, lng];
    const at = map.project(L.latLng(lat, lng), zoom);
    const moved = map.unproject(L.point(at.x + offset[0], at.y + offset[1]), zoom);
    return [moved.lat, moved.lng];
  };

  useMapEvents({
    click: (event) => {
      if (editor.drawing && editor.zone !== null) editor.draw(snapFor(fromLatLng([event.latlng.lat, event.latlng.lng]), editor.zone));
      else if (editor.zone !== null) editor.selectZone(null);
    },
  });
  useEffect(() => {
    const container = map.getContainer();
    container.style.cursor = editor.drawing ? "crosshair" : "";
    return () => {
      container.style.cursor = "";
    };
  }, [map, editor.drawing]);

  const selected = editor.zone === null ? null : networkOf(editor.networks, editor.zone);
  const interactive = editor.editable && !editor.drawing;
  return (
    <>
      {editor.networks.flatMap((network) => {
        const faded = editor.zone !== null && network.zoneNumber !== editor.zone;
        const color = stale ? STALE_COLOR : zoneColor(network.zoneNumber);
        return network.segments.map(([start, end], index) => {
          const positions = [place(network, start), place(network, end)];
          const chosen = network.zoneNumber === editor.zone && editor.segment === index;
          return (
            <Polyline
              key={`${network.zoneNumber}:${index}`}
              positions={positions}
              interactive={false}
              className="pipe"
              pathOptions={{ color: chosen ? "#111" : color, weight: chosen ? PIPE_WEIGHT + 2 : PIPE_WEIGHT, opacity: faded ? FADED_OPACITY : 0.95 }}
            />
          );
        });
      })}
      {editor.networks.flatMap((network) =>
        network.segments.map(([start, end], index) => (
          <Polyline
            key={`hit:${network.zoneNumber}:${index}`}
            positions={[place(network, start), place(network, end)]}
            interactive={interactive}
            bubblingMouseEvents={false}
            className="pipe-hit"
            pathOptions={{ color: "#000", weight: HIT_WEIGHT, opacity: 0 }}
            eventHandlers={{
              click: () => (network.zoneNumber === editor.zone ? editor.selectSegment(network.zoneNumber, index) : editor.selectZone(network.zoneNumber)),
            }}
          >
            <Tooltip sticky>
              {`Sekcja ${network.zoneNumber} · odcinek ${formatLength(segmentLength(network, index))} · rura ${formatLength(pipeLength(network))}`}
            </Tooltip>
          </Polyline>
        )),
      )}
      {selected !== null && editor.editable && (
        <>
          {!editor.drawing &&
            selected.segments.map(([start, end], index) => {
              const [a, b] = [selected.nodes[start], selected.nodes[end]];
              return (
                <Marker
                  key={`bend:${index}`}
                  position={toLatLng([(a[0] + b[0]) / 2, (a[1] + b[1]) / 2])}
                  icon={BEND_ICON}
                  pmIgnore
                  bubblingMouseEvents={false}
                  eventHandlers={{ click: () => editor.bend(index, [(a[0] + b[0]) / 2, (a[1] + b[1]) / 2]) }}
                />
              );
            })}
          {selected.nodes.map((node, index) => (
            <Marker
              key={`node:${index}`}
              position={held?.node === index ? held.at : toLatLng(node)}
              icon={nodeIcon(editor.node === index)}
              draggable={!editor.drawing}
              pmIgnore
              bubblingMouseEvents={false}
              eventHandlers={{
                click: () => !editor.drawing && editor.selectNode(selected.zoneNumber, index),
                dragstart: () => setHeld({ node: index, at: toLatLng(node) }),
                drag: (event) => {
                  const pointer = pointerOf(event);
                  editor.move(index, snapFor(pointer, selected.zoneNumber, index));
                },
                dragend: () => {
                  setHeld(null);
                  editor.settle(index);
                },
              }}
            />
          ))}
        </>
      )}
      {editor.drawing && editor.drawFrom !== null && (
        <CircleMarker center={toLatLng(editor.drawFrom)} radius={6} interactive={false} pathOptions={{ color: "#111", weight: 2, fillColor: "#fff", fillOpacity: 1 }} />
      )}
    </>
  );
}
