import L from "leaflet";
import { useEffect, useMemo } from "react";
import { Marker, useMap, useMapEvents } from "react-leaflet";
import type { Coordinate, Ring } from "../api/types";
import { fromLatLng, toLatLng } from "../geometry/projection";
import { ringOfPolygon } from "./geoman";

// Draws one polygon while `active`; the finished ring is handed over and the drawn layer removed,
// since the garden, not the map, owns the shapes. Edges snap to the parcel boundary.
export function DrawTool({ active, onDrawn }: { active: boolean; onDrawn: (ring: Ring) => void }) {
  const map = useMap();
  useEffect(() => {
    if (!active) return;
    map.pm.setLang("pl");
    const finished = (event: { layer: L.Layer }) => {
      const polygon = event.layer as L.Polygon;
      const ring = ringOfPolygon(polygon);
      polygon.remove();
      onDrawn(ring);
    };
    map.on("pm:create", finished);
    map.pm.enableDraw("Polygon", {
      snappable: true,
      snapDistance: 15,
      allowSelfIntersection: true,
      templineStyle: { color: "#ffeb3b" },
      hintlineStyle: { color: "#ffeb3b", dashArray: "5 5" },
    });
    return () => {
      map.off("pm:create", finished);
      map.pm.disableDraw();
    };
    // `onDrawn` is read when a drawing ends, not when it starts.
  }, [map, active]);
  return null;
}

// Clicks on empty map: pick a point while `picking` (the source, or where a head goes), otherwise let go of the selection.
export function MapClicks({
  picking,
  hasSelection,
  onPick,
  onDeselect,
}: {
  picking: boolean;
  hasSelection: boolean;
  onPick: (point: Coordinate) => void;
  onDeselect: () => void;
}) {
  const map = useMap();
  useEffect(() => {
    map.getContainer().classList.toggle("picking", picking);
    return () => map.getContainer().classList.remove("picking");
  }, [map, picking]);
  useMapEvents({
    click(event) {
      if (picking) onPick(fromLatLng([event.latlng.lat, event.latlng.lng]));
      else if (hasSelection) onDeselect();
    },
  });
  return null;
}

const SOURCE_ICON = L.divIcon({ className: "source-icon", html: "💧", iconSize: [24, 24], iconAnchor: [12, 12] });

// The water source: where water enters the garden. It can be dragged while the garden is edited.
export function SourceMarker({
  source,
  draggable,
  onMove,
}: {
  source: Coordinate;
  draggable: boolean;
  onMove: (point: Coordinate) => void;
}) {
  const position = useMemo(() => toLatLng(source), [source]);
  return (
    <Marker
      position={position}
      icon={SOURCE_ICON}
      draggable={draggable}
      pmIgnore
      eventHandlers={{
        dragend: (event) => {
          const { lat, lng } = (event.target as L.Marker).getLatLng();
          onMove(fromLatLng([lat, lng]));
        },
      }}
    />
  );
}
