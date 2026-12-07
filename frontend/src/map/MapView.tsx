import L from "leaflet";
import { useMemo, useState, type ReactNode } from "react";
import { MapContainer } from "react-leaflet";
import type { PlannerApi } from "../api/client";
import type { Garden, Plan } from "../api/types";
import type { GardenEditor } from "../plan/useGardenEditor";
import { AerialLayer, aerialCaption } from "./AerialLayer";
import { BaseLayer } from "./BaseLayer";
import { BoxSelect } from "./BoxSelect";
import { FitParcel, GardenLayers } from "./GardenLayers";
import { ImportBanner } from "./ImportBanner";
import { LayerSwitchBox, OverlaySwitch, OVERLAYS_ON } from "./OverlaySwitch";
import { PipeLayout, type PipeDrawing } from "./PipeLayout";
import { PlanLayout, type PlanDrawing } from "./PlanLayout";
import { DrawTool, MapClicks, SourceMarker } from "./ShapeTools";
import { UtilityLayers } from "./UtilityLayers";
import { useAerialPhoto } from "./useAerialPhoto";
import { useUtilityMap } from "./useUtilityMap";

const POLAND: [number, number] = [52.0, 19.3];

interface Props {
  plan: Plan | null;
  // The garden as it is being edited, which can be ahead of the plan's.
  garden: Garden | null;
  api: PlannerApi;
  // Set in the Ogród step: the map then draws, selects and edits shapes.
  editing: GardenEditor | null;
  // The heads to draw, with the ground they water and the lawn they leave dry; greyed when stale.
  drawing?: PlanDrawing | null;
  // The pipes to draw over the heads, on the Rury step.
  pipes?: PipeDrawing | null;
  // Drawn over the map: the live panel of a solve in progress.
  overlay?: ReactNode;
  bannerDismissed: boolean;
  onDismissBanner: () => void;
}

export function MapView({ plan, garden, api, editing, drawing, pipes, overlay, bannerDismissed, onDismissBanner }: Props) {
  const [orthophotoFailing, setOrthophotoFailing] = useState(false);
  // Display only: kept while the page is open, never saved with the plan.
  const [overlays, setOverlays] = useState(OVERLAYS_ON);
  const utility = useUtilityMap(plan, api);
  const aerial = useAerialPhoto(plan, api);
  const covered = useMemo(() => (aerial === null ? null : L.latLngBounds(aerial.bounds)), [aerial]);
  return (
    <div className="map-wrap">
      <MapContainer center={POLAND} zoom={6} maxZoom={22} className="map">
        <BaseLayer onOrthophotoFailing={setOrthophotoFailing} skip={covered} />
        <LayerSwitchBox>
          <OverlaySwitch overlays={overlays} utilityAvailable={utility.available} onChange={setOverlays} />
        </LayerSwitchBox>
        {plan !== null && garden !== null && (
          <>
            {aerial !== null && <AerialLayer view={aerial} />}
            {overlays.utility && <UtilityLayers view={utility} />}
            <GardenLayers
              garden={garden}
              showBuildings={overlays.buildings}
              editing={
                editing
                  ? {
                  selectedId: editing.state.selectedId,
                  mode: editing.state.mode,
                  selectable: editing.state.tool === null || editing.state.tool === "edit",
                  onSelect: (id) => editing.dispatch({ type: "select", id }),
                  onReshape: (id, ring) => editing.dispatch({ type: "reshape", id, ring }),
                }
                  : undefined
              }
            />
            {drawing && <PlanLayout drawing={drawing} />}
            {pipes && <PipeLayout drawing={pipes} />}
            {garden.source !== null && (
              <SourceMarker
                source={garden.source}
                draggable={editing !== null}
                onMove={(point) => editing?.dispatch({ type: "source", point })}
              />
            )}
            {editing && (
              <>
                <DrawTool active={editing.state.tool === "draw"} onDrawn={(ring) => editing.dispatch({ type: "drawn", ring })} />
                <MapClicks
                  picking={editing.state.tool === "source"}
                  hasSelection={editing.state.selectedId !== null}
                  onPick={(point) => editing.dispatch({ type: "source", point })}
                  onDeselect={() => editing.dispatch({ type: "select", id: null })}
                />
              </>
            )}
            {drawing?.editor && (
              <MapClicks
                picking={drawing.editor.adding}
                hasSelection={drawing.selectedId !== null}
                onPick={drawing.editor.add}
                onDeselect={() => drawing.editor?.select(null)}
              />
            )}
            {drawing?.zoneEditor?.editable && <BoxSelect heads={drawing.heads} onPick={drawing.zoneEditor.pick} />}
            <FitParcel garden={garden} parcelKey={`${plan.id} ${plan.address.matched}`} />
          </>
        )}
      </MapContainer>
      {orthophotoFailing && (
        <p className="map-notice">Zdjęcie lotnicze jest chwilowo niedostępne.</p>
      )}
      {editing && garden !== null && !bannerDismissed && (
        <ImportBanner
          imported={garden.shapes.filter((shape) => shape.sourceId !== null).length}
          notice={plan?.importNotice ?? null}
          onDismiss={onDismissBanner}
        />
      )}
      {overlay}
      {/* Top-right, stacked: the bottom edge belongs to the solve panel. */}
      <div className="map-captions">
        {aerial !== null && <p className="map-photo-date">{aerialCaption(aerial.retrievedAt)}</p>}
        {plan !== null && overlays.utility && utility.available && (
          <p className="map-safety">Mapa poglądowa. Przed kopaniem zamów mapę z PODGiK.</p>
        )}
      </div>
    </div>
  );
}
