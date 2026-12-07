import { ImageOverlay, Pane } from "react-leaflet";
import type { AerialView } from "./useAerialPhoto";

// Above the base tiles (200) and beneath everything drawn on the garden (overlays are 400).
const AERIAL_PANE = "aerialPhoto";
const AERIAL_Z_INDEX = 250;

// The stored aerial photo around the parcel, laid over the live tiles so that zooming inside
// the garden fetches nothing. The live tiles stay as the base layer outside it.
export function AerialLayer({ view }: { view: AerialView }) {
  return (
    <Pane name={AERIAL_PANE} style={{ zIndex: AERIAL_Z_INDEX }}>
      <ImageOverlay
        url={view.url}
        bounds={view.bounds}
        pane={AERIAL_PANE}
        interactive={false}
        attribution="Ortofotomapa © GUGiK"
      />
    </Pane>
  );
}

const DATE = new Intl.DateTimeFormat("pl-PL", { day: "numeric", month: "long", year: "numeric" });

// "Zdjęcie pobrane 7 października 2026": the day the snapshot was taken, not the day it was flown.
export function aerialCaption(retrievedAt: string): string {
  return `Zdjęcie pobrane ${DATE.format(new Date(retrievedAt))}`;
}
