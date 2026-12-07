import { memo, useMemo } from "react";
import { CircleMarker, Polygon, Tooltip } from "react-leaflet";
import type { Head, Layout } from "../api/types";
import { nozzleOf } from "../geometry/nozzle";
import { ringToLatLngs } from "../geometry/projection";
import { cellRing, sectorRing } from "../geometry/sector";
import { headParts } from "../plan/acceptance";
import type { HeadEditor } from "../plan/useHeadEditor";
import type { ZoneEditor } from "../plan/useZoneEditor";
import { zoneColor, zoneNumbers } from "../plan/zones";
import { HeadHandles } from "./HeadHandles";

const COLORS = {
  live: { spray: "#2d6a4f", head: "#1b4332", dry: "#d62828", once: "#f2c94c" },
  // A plan the garden or supply has left behind is drawn grey, the lawn it leaves dry or watered once included.
  stale: { spray: "#8a8f8c", head: "#6b706d", dry: "#8a8f8c", once: "#b5b9b6" },
};

// A head in no zone, while the zones are shown.
const UNZONED_COLOR = "#9e9e9e";

// A head to check is ringed in orange.
const FLAG_COLOR = "#f57c00";

// What the plan step draws on the map.
export interface PlanDrawing {
  // The zones and the lawn judged: from the server.
  layout: Layout;
  // The heads to draw: the owner's, which can be ahead of the layout's.
  heads: Head[];
  stale: boolean;
  // Colours each head and its spray by its zone.
  byZone: boolean;
  // Shows the lawn left dry and the lawn watered once.
  coverage: boolean;
  selectedId: string | null;
  // The heads picked to be given to a zone.
  pickedIds: ReadonlySet<string>;
  // The heads with something to check.
  flaggedIds: ReadonlySet<string>;
  // Set while the heads can be edited on the map: they can be selected, and the selected one has handles.
  editor: HeadEditor | null;
  // Set while the zones can be edited on the map: a head is picked by clicking it, or by a box drawn round it.
  zoneEditor: ZoneEditor | null;
  // Draws the stream of each head; off on the Rury step, where the pipes are what is looked at.
  sprays?: boolean;
  // Names the parts of a head on hovering it, as the shopping list does.
  parts?: boolean;
}

const Spray = memo(function Spray({ head, color, opacity }: { head: Head; color: string; opacity: number }) {
  const positions = useMemo(() => ringToLatLngs(sectorRing(head)), [head]);
  return (
    <Polygon
      positions={positions}
      interactive={false}
      className="spray"
      pathOptions={{ color, weight: 1, fillColor: color, fillOpacity: opacity }}
    />
  );
});

// The heads of a layout with the ground they water, the lawn they leave dry and the lawn only one stream reaches. Dry
// lawn is only highlighted, never explained. While the plan can be edited a head is selected by clicking it.
export function PlanLayout({ drawing }: { drawing: PlanDrawing }) {
  const { layout, heads, stale, byZone, coverage, selectedId, pickedIds, flaggedIds, editor, zoneEditor, sprays = true, parts = false } = drawing;
  const colors = stale ? COLORS.stale : COLORS.live;
  const zones = useMemo(() => (byZone && !stale ? zoneNumbers(layout) : null), [byZone, stale, layout]);
  const colorOf = (id: string, fallback: string) => {
    const zone = zones?.get(id);
    return zone === undefined ? (zones === null ? fallback : UNZONED_COLOR) : zoneColor(zone);
  };
  // All the dry cells are one shape, and so are the cells watered once: a lawn left so can be thousands of them.
  const dry = useMemo(
    () => layout.dryCells.map((cell) => [ringToLatLngs(cellRing(cell, layout.cellSizeM))]),
    [layout.dryCells, layout.cellSizeM],
  );
  const once = useMemo(
    () => layout.onceCells.map((cell) => [ringToLatLngs(cellRing(cell, layout.cellSizeM))]),
    [layout.onceCells, layout.cellSizeM],
  );
  const selected = heads.find((head) => head.id === selectedId);
  const clickOf = (id: string) => {
    if (editor !== null) return { click: () => editor.select(id) };
    if (zoneEditor !== null) return { click: () => zoneEditor.editable && zoneEditor.toggle(id) };
    return undefined;
  };
  return (
    <>
      {coverage && once.length > 0 && (
        <Polygon
          positions={once}
          interactive={false}
          className="once-lawn"
          pathOptions={{ stroke: false, fillColor: colors.once, fillOpacity: stale ? 0.25 : 0.5 }}
        />
      )}
      {coverage && dry.length > 0 && (
        <Polygon
          positions={dry}
          interactive={false}
          className="dry-lawn"
          pathOptions={{ stroke: false, fillColor: colors.dry, fillOpacity: stale ? 0.35 : 0.6 }}
        />
      )}
      {sprays && heads.map((head) => (
        <Spray
          key={head.id}
          head={head}
          color={colorOf(head.id, colors.spray)}
          opacity={stale ? 0.12 : zones === null ? 0.22 : 0.3}
        />
      ))}
      {heads
        .filter((head) => flaggedIds.has(head.id))
        .map((head) => (
          <CircleMarker
            key={head.id}
            center={ringToLatLngs([[head.x, head.y]])[0]}
            radius={10}
            interactive={false}
            className="head-flag"
            pathOptions={{ color: FLAG_COLOR, weight: 2.5, fill: false }}
          />
        ))}
      {heads.map((head) => {
        const marked = head.id === selectedId || pickedIds.has(head.id);
        return (
          <CircleMarker
            key={head.id}
            center={ringToLatLngs([[head.x, head.y]])[0]}
            radius={marked ? 6 : 4}
            interactive={editor !== null || zoneEditor !== null || parts}
            bubblingMouseEvents={false}
            className="head"
            pathOptions={{
              color: marked ? "#111" : "#fff",
              weight: marked ? 2.5 : 1.5,
              fillColor: colorOf(head.id, colors.head),
              fillOpacity: 1,
            }}
            eventHandlers={clickOf(head.id)}
          >
            {parts && (
              <Tooltip direction="top" offset={[0, -4]}>
                {headParts(head, zones?.get(head.id) ?? null).map((part) => (
                  <div key={part}>{part}</div>
                ))}
              </Tooltip>
            )}
          </CircleMarker>
        );
      })}
      {editor !== null && editor.editable && selected !== undefined && (
        <HeadHandles
          head={selected}
          nozzle={nozzleOf(editor.nozzles, selected)}
          onMove={(point) => editor.move(selected.id, point)}
          onTurn={(orientationDeg) => editor.turn(selected.id, orientationDeg)}
          onArc={(to) => {
            const nozzle = nozzleOf(editor.nozzles, selected);
            if (nozzle !== undefined) editor.open(selected.id, nozzle, to);
          }}
        />
      )}
    </>
  );
}
