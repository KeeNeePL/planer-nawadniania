import L from "leaflet";
import { useEffect, useState, type ReactNode } from "react";
import { createPortal } from "react-dom";
import { useMap } from "react-leaflet";

export interface Overlays {
  buildings: boolean;
  utility: boolean;
}

export const OVERLAYS_ON: Overlays = { buildings: true, utility: true };

interface Props {
  overlays: Overlays;
  // False greys the utility checkbox out: there is no data to show.
  utilityAvailable: boolean;
  onChange: (overlays: Overlays) => void;
}

// Checkboxes for the layers drawn over the base map. They change what is displayed, never the plan.
export function OverlaySwitch({ overlays, utilityAvailable, onChange }: Props) {
  return (
    <div className="overlay-switch">
      <label>
        <input
          type="checkbox"
          checked={overlays.buildings}
          onChange={(event) => onChange({ ...overlays, buildings: event.target.checked })}
        />{" "}
        Budynki
      </label>
      <label
        className={utilityAvailable ? undefined : "overlay-switch__off"}
        title={utilityAvailable ? undefined : "Brak danych"}
      >
        <input
          type="checkbox"
          checked={overlays.utility && utilityAvailable}
          disabled={!utilityAvailable}
          onChange={(event) => onChange({ ...overlays, utility: event.target.checked })}
        />{" "}
        Uzbrojenie terenu
      </label>
    </div>
  );
}

// Puts its children in a box styled like Leaflet's layer switch, top-left under the zoom buttons:
// the bottom-left corner belongs to the solve panel, which the switch would otherwise cover.
export function LayerSwitchBox({ children }: { children: ReactNode }) {
  const map = useMap();
  const [box, setBox] = useState<HTMLElement | null>(null);

  useEffect(() => {
    const element = L.DomUtil.create("div", "leaflet-control-layers leaflet-control-layers-expanded");
    L.DomEvent.disableClickPropagation(element);
    const control = new L.Control({ position: "topleft" });
    control.onAdd = () => element;
    control.addTo(map);
    setBox(element);
    return () => {
      control.remove();
      setBox(null);
    };
  }, [map]);

  return box === null ? null : createPortal(children, box);
}
