import { describe, expect, it } from "vitest";
import type { LayerStates } from "../api/types";
import { sampleLayers } from "../testing/plans";
import {
  afterGardenOrSupplyChange,
  isEdited,
  layerName,
  lostByPlanningAgain,
  lostByRederiving,
  stateLabel,
} from "./layerStates";

const auto: LayerStates = { heads: "auto", zones: "auto", pipes: "auto" };
const zonesEdited: LayerStates = { heads: "auto", zones: "edited", pipes: "auto" };
const headsEdited: LayerStates = { heads: "edited", zones: "auto", pipes: "auto" };
const bothEdited: LayerStates = { heads: "edited", zones: "edited", pipes: "auto" };
const pipesEdited: LayerStates = { heads: "auto", zones: "auto", pipes: "edited" };
const allEdited: LayerStates = { heads: "edited", zones: "edited", pipes: "edited" };

describe("Wyznacz … ponownie on a layer", () => {
  it("names the edited layers whose changes will be lost: that layer and what is derived with it", () => {
    expect(lostByRederiving(bothEdited, "heads")).toEqual(["heads", "zones"]);
    expect(lostByRederiving(zonesEdited, "heads")).toEqual(["zones"]);
    expect(lostByRederiving(bothEdited, "zones")).toEqual(["zones"]);
  });

  it("loses nothing when no layer from there on is edited, so no dialog is needed", () => {
    expect(lostByRederiving(auto, "heads")).toEqual([]);
    expect(lostByRederiving(headsEdited, "zones")).toEqual([]);
  });

  it("leaves the pipes alone when the zones are cut again, and loses only edited pipes when they are laid again", () => {
    expect(lostByRederiving(allEdited, "zones")).toEqual(["zones"]);
    expect(lostByRederiving(pipesEdited, "pipes")).toEqual(["pipes"]);
    expect(lostByRederiving(bothEdited, "pipes")).toEqual([]);
  });
});

describe("Zaplanuj ponownie on a stale plan", () => {
  it("names every edited layer as lost, pipes included, in derivation order", () => {
    expect(lostByPlanningAgain(allEdited)).toEqual(["heads", "zones", "pipes"]);
    expect(lostByPlanningAgain(zonesEdited)).toEqual(["zones"]);
    expect(lostByPlanningAgain(auto)).toEqual([]);
  });
});

describe("a change to the garden or the supply after a plan exists", () => {
  it("makes the plan stale, keeping which layers were edited for the dialog that asks before planning again", () => {
    const stale = afterGardenOrSupplyChange(sampleLayers({ states: allEdited }));

    expect(stale?.stale).toBe(true);
    expect(stale?.states).toEqual(allEdited);
  });

  it("changes nothing before there is a plan", () => {
    expect(afterGardenOrSupplyChange(null)).toBeNull();
  });
});

describe("how layers read to the owner", () => {
  it("names the layers and labels the states", () => {
    expect(layerName("heads")).toBe("Zraszacze");
    expect(layerName("zones")).toBe("Sekcje");
    expect(layerName("pipes")).toBe("Rury");
    expect(stateLabel("auto")).toBe("automatycznie");
    expect(stateLabel("edited")).toBe("edytowane ręcznie");
  });

  it("calls the plan edited once the heads or the zones are, not the pipes", () => {
    expect(isEdited(headsEdited)).toBe(true);
    expect(isEdited(zonesEdited)).toBe(true);
    expect(isEdited(pipesEdited)).toBe(false);
  });
});
