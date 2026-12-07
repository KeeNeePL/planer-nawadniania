"""What the catalog offers the UI: the pump presets for the supply step."""

from __future__ import annotations

from collections.abc import Sequence

from fastapi import APIRouter, Request

from planner_api.schemas import PumpPresetView, pump_preset_view
from planner_api.supply import PumpPreset

router = APIRouter(prefix="/api/catalog")


@router.get("/pumps")
def list_pumps(request: Request) -> list[PumpPresetView]:
    """List the pump presets, in the order the data file gives them."""
    pumps: Sequence[PumpPreset] = request.app.state.pumps
    return [pump_preset_view(pump) for pump in pumps]
