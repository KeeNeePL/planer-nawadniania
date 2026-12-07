import L from "leaflet";
import { useEffect, useRef } from "react";
import { useMap } from "react-leaflet";
import type { Head } from "../api/types";
import { headsInBox } from "../plan/zoneEditor";

// Shift + drag on the map draws a box and picks the heads inside it. Leaflet's own shift + drag, which zooms to the box,
// is off meanwhile. The mouse is followed on the page, not the map, so a drag that starts or ends over a head still counts.
export function BoxSelect({ heads, onPick }: { heads: Head[]; onPick: (ids: string[]) => void }) {
  const map = useMap();
  // The latest heads and handler, so a box drawn is judged against them without the listeners being set again.
  const latest = useRef({ heads, onPick });
  latest.current = { heads, onPick };

  useEffect(() => {
    const container = map.getContainer();
    const zoomsToBox = map.boxZoom.enabled();
    map.boxZoom.disable();
    let start: L.LatLng | null = null;
    let box: L.Rectangle | null = null;

    function finish(end: L.LatLng | null) {
      if (start !== null && end !== null) {
        const ids = headsInBox(latest.current.heads, [start.lat, start.lng], [end.lat, end.lng]);
        if (ids.length > 0) latest.current.onPick(ids);
      }
      box?.remove();
      box = null;
      if (start !== null) map.dragging.enable();
      start = null;
    }

    function down(event: MouseEvent) {
      if (!event.shiftKey || event.button !== 0) return;
      start = map.mouseEventToLatLng(event);
      map.dragging.disable();
      box = L.rectangle(L.latLngBounds(start, start), {
        color: "#333",
        weight: 1,
        dashArray: "4 3",
        fillOpacity: 0.05,
        interactive: false,
      }).addTo(map);
    }
    const move = (event: MouseEvent) => start !== null && box?.setBounds(L.latLngBounds(start, map.mouseEventToLatLng(event)));
    const up = (event: MouseEvent) => finish(start === null ? null : map.mouseEventToLatLng(event));

    container.addEventListener("mousedown", down, true);
    window.addEventListener("mousemove", move);
    window.addEventListener("mouseup", up);
    return () => {
      container.removeEventListener("mousedown", down, true);
      window.removeEventListener("mousemove", move);
      window.removeEventListener("mouseup", up);
      finish(null);
      if (zoomsToBox) map.boxZoom.enable();
    };
  }, [map]);

  return null;
}
