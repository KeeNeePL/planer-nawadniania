import L from "leaflet";
import { useEffect, useRef } from "react";
import { Polygon, Tooltip, useMap } from "react-leaflet";
import type { Garden, Ring, Shape } from "../api/types";
import { ringToLatLngs } from "../geometry/projection";
import { CATEGORIES } from "../plan/categories";
import type { ShapeMode } from "../plan/gardenEditor";
import { ringOfPolygon } from "./geoman";

// Hiding the buildings hides the imported ones; it never changes the garden.
function isImportedBuilding(shape: Shape): boolean {
  return shape.category === "building" && shape.sourceId !== null;
}

// What the Ogród step lets the user do with the shapes on the map.
interface ShapeEditing {
  selectedId: string | null;
  mode: ShapeMode;
  // Whether a click on a shape selects it: not while drawing or placing the source.
  selectable: boolean;
  onSelect: (id: string) => void;
  onReshape: (id: string, ring: Ring) => void;
}

// The parcel boundary and the shapes on it. Imported shapes are dashed.
export function GardenLayers({
  garden,
  showBuildings,
  editing,
}: {
  garden: Garden;
  showBuildings: boolean;
  editing?: ShapeEditing;
}) {
  return (
    <>
      <Polygon
        positions={ringToLatLngs(garden.parcel)}
        interactive={false}
        className="parcel"
        pathOptions={{ color: "#ffd54f", weight: 3, fill: false }}
      />
      {garden.shapes
        .filter((shape) => showBuildings || !isImportedBuilding(shape))
        .map((shape) => (
          // A reshaped or reclassified shape is mounted afresh: Leaflet reads a path's class once, and
          // Geoman must start editing the new layer.
          <ShapePolygon key={`${editing ? "edit" : "view"} ${shape.id} ${JSON.stringify(shape.ring)} ${shape.category}`} shape={shape} editing={editing} />
        ))}
    </>
  );
}

function ShapePolygon({ shape, editing }: { shape: Shape; editing?: ShapeEditing }) {
  const layer = useRef<L.Polygon>(null);
  const selected = editing !== undefined && editing.selectedId === shape.id;
  const mode = editing?.mode;
  const onReshape = useRef(editing?.onReshape);
  onReshape.current = editing?.onReshape;

  // Geoman edits a layer that is already on the map, one shape at a time.
  useEffect(() => {
    const polygon = layer.current;
    if (!selected || polygon === null) return;
    if (mode === "move") polygon.pm.enableLayerDrag();
    else if (mode === "rotate") polygon.pm.enableRotate();
    else polygon.pm.enable({ snappable: true, snapDistance: 15, allowSelfIntersection: true });
    const commit = () => {
      onReshape.current?.(shape.id, ringOfPolygon(polygon));
    };
    polygon.on("pm:edit pm:dragend pm:rotateend", commit);
    return () => {
      polygon.off("pm:edit pm:dragend pm:rotateend", commit);
      polygon.pm.disable();
      polygon.pm.disableLayerDrag();
      polygon.pm.disableRotate();
    };
  }, [selected, mode, shape.id]);

  const imported = shape.sourceId !== null;
  const colors = CATEGORIES[shape.category];
  return (
    <Polygon
      ref={layer}
      positions={ringToLatLngs(shape.ring)}
      interactive={editing !== undefined}
      eventHandlers={
        editing === undefined
          ? undefined
          : {
              click: (event) => {
                if (!editing.selectable) return;
                L.DomEvent.stopPropagation(event);
                if (!selected) editing.onSelect(shape.id);
              },
            }
      }
      // Leaflet sets a path's class only when it is created.
      className={`shape shape--${shape.category}${imported ? " shape--imported" : ""}`}
      pathOptions={{
        color: selected ? "#ffeb3b" : colors.stroke,
        weight: selected ? 3 : 2,
        fillColor: colors.fill,
        fillOpacity: colors.fillOpacity,
        dashArray: imported ? "6 5" : undefined,
      }}
    >
      {editing !== undefined && <ShapeTooltip shape={shape} />}
    </Polygon>
  );
}

function ShapeTooltip({ shape }: { shape: Shape }) {
  return (
    <Tooltip sticky>
      {CATEGORIES[shape.category].label}
      {shape.sourceId !== null && " · z ewidencji gruntów"}
    </Tooltip>
  );
}

// Brings the parcel into view whenever a different one is looked up.
export function FitParcel({ garden, parcelKey }: { garden: Garden; parcelKey: string }) {
  const map = useMap();
  useEffect(() => {
    map.fitBounds(L.latLngBounds(ringToLatLngs(garden.parcel)), { padding: [30, 30] });
    // Only a new parcel moves the map, not every save of the same garden.
  }, [map, parcelKey]);
  return null;
}
