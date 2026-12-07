import {
  createElementObject,
  createTileLayerComponent,
  type LayerProps,
} from "@react-leaflet/core";
import L from "leaflet";
import { useMap } from "react-leaflet";

const ORTHOPHOTO_URL = "https://mapy.geoportal.gov.pl/wss/service/PZGIK/ORTO/WMS/HighResolution";
const TILE_SIZE = 256;

// GUGiK's orthophoto composite switches source photos by scale, and its coarser photo sits
// about 3.5 m off the finer one, which is the one that matches the cadastre. Requesting each
// tile at 4× its pixel size keeps every zoom level on the finer photo; tiles load slower.
//
// Tiles lying wholly inside ``skip`` are not requested: the stored snapshot covers them.
class SkippingWMS extends L.TileLayer.WMS {
  skip: L.LatLngBounds | null = null;

  protected _isValidTile(coords: L.Coords): boolean {
    if (this.skip !== null) {
      const tile = (this as unknown as { _tileCoordsToBounds(c: L.Coords): L.LatLngBounds })._tileCoordsToBounds(coords);
      if (this.skip.contains(tile)) return false;
    }
    return (L.TileLayer.WMS.prototype as unknown as { _isValidTile(c: L.Coords): boolean })._isValidTile.call(this, coords);
  }
}

interface OrthophotoProps extends LayerProps {
  skip: L.LatLngBounds | null;
}

const Orthophoto = createTileLayerComponent<SkippingWMS, OrthophotoProps>(
  function createOrthophoto(props, context) {
    const layer = new SkippingWMS(ORTHOPHOTO_URL, {
      layers: "Raster",
      format: "image/jpeg",
      version: "1.1.1",
      crs: L.CRS.EPSG4326, // the service offers EPSG:2180 and 4326 only
      tileSize: TILE_SIZE,
      maxZoom: 22,
      attribution: "Ortofotomapa © GUGiK",
    });
    layer.skip = props.skip;
    layer.wmsParams.width = 4 * TILE_SIZE;
    layer.wmsParams.height = 4 * TILE_SIZE;
    return createElementObject(layer, context);
  },
  function updateOrthophoto(layer, props, prevProps) {
    if (props.skip === prevProps.skip) return;
    layer.skip = props.skip;
    layer.redraw();
  },
);

interface Props {
  onOrthophotoFailing: (failing: boolean) => void;
  // The area the stored snapshot covers, whose live tiles need not be fetched.
  skip: L.LatLngBounds | null;
}

// The aerial photo, the map's only base layer.
export function BaseLayer({ onOrthophotoFailing, skip }: Props) {
  const map = useMap();
  return (
    <Orthophoto
      skip={skip}
      eventHandlers={{
        // Tiles of a zoom the map has left may fail as they are dropped; only the
        // photo being shown counts.
        tileerror: (event) => {
          if (event.coords.z === map.getZoom()) onOrthophotoFailing(true);
        },
        tileload: () => onOrthophotoFailing(false),
      }}
    />
  );
}
