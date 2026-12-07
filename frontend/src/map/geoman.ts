// Leaflet-Geoman draws and edits the shapes in the Ogród step. Importing it adds `pm` to
// Leaflet's map and layers.
import "leaflet"; // Geoman finds Leaflet through its global
import "@geoman-io/leaflet-geoman-free";
import "@geoman-io/leaflet-geoman-free/dist/leaflet-geoman.css";
import type L from "leaflet";
import type { Ring } from "../api/types";
import { latLngsToRing } from "../geometry/projection";

// The outer ring of a polygon on the map, back in the garden's plane.
export function ringOfPolygon(polygon: L.Polygon): Ring {
  return latLngsToRing(polygon.getLatLngs()[0] as L.LatLng[]);
}
