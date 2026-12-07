import { ImageOverlay } from "react-leaflet";
import type { UtilityView } from "./useUtilityMap";

// What the images are credited to; Leaflet shows it while any of them is on the map.
const ATTRIBUTION = "Sieci uzbrojenia © GUGiK (KIUT)";

// The stored utility-map snapshot, one transparent image per network type over the parcel.
export function UtilityLayers({ view }: { view: UtilityView }) {
  const { bounds } = view;
  if (bounds === null) return null;
  return (
    <>
      {view.images.map((image) => (
        <ImageOverlay
          key={image.url}
          url={image.url}
          bounds={bounds}
          interactive={false}
          attribution={ATTRIBUTION}
          className={`utility-layer utility-layer--${image.type}`}
        />
      ))}
    </>
  );
}
