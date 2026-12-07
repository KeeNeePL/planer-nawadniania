"""The supply a plan draws on: the flow and pressure at the source.

The user gives it as a bucket test on the mains, a pump preset, or known
values. Whichever way, the plan keeps the flow and pressure that resulted,
beside what the user entered, so reading a plan never depends on the preset
list staying as it was.
"""

from __future__ import annotations

import json
from dataclasses import dataclass
from pathlib import Path
from typing import Literal

from sprinkler_placement.supply import SupplyLimits, SupplyShortfall

DEFAULT_PRESETS = Path(__file__).resolve().parents[2] / "data" / "pump_presets.json"

# The bucket of the mains test holds ten litres.
BUCKET_LITRES = 10.0

# Rain Bird's design manual and the IA/ASIC best practices keep irrigation flow at most 75% of a
# water meter's maximum safe flow. That is a meter rule: a pump has none.
MAINS_ZONE_FLOW_FRACTION = 0.75

type SupplyMode = Literal["mains", "pump", "known"]


@dataclass(frozen=True, slots=True)
class PumpPreset:
    id: str
    name: str
    flow_lpm: float
    pressure_bar: float


@dataclass(frozen=True, slots=True)
class Supply:
    """Flow and pressure at the source, with the entries they came from.

    ``bucket_seconds`` is set for ``mains`` and ``preset_id`` for ``pump``.
    """

    mode: SupplyMode
    flow_lpm: float
    pressure_bar: float
    bucket_seconds: float | None = None
    preset_id: str | None = None

    def limits(self) -> SupplyLimits:
        """What placement and zoning plan against: the flow and pressure, and a zone's share of the flow.

        The share is lowered only for ``mains``, a connection with a water meter. A pump, and a flow
        and pressure the owner already knows, give their whole flow.
        """
        if self.mode == "mains":
            return SupplyLimits(self.flow_lpm, self.pressure_bar, zone_flow_fraction=MAINS_ZONE_FLOW_FRACTION)
        return SupplyLimits(self.flow_lpm, self.pressure_bar)


def mains_supply(bucket_seconds: float, pressure_bar: float) -> Supply:
    """Supply from the seconds a bucket took to fill, at an assumed mains pressure."""
    return Supply("mains", BUCKET_LITRES * 60 / bucket_seconds, pressure_bar, bucket_seconds=bucket_seconds)


def pump_supply(preset: PumpPreset) -> Supply:
    return Supply("pump", preset.flow_lpm, preset.pressure_bar, preset_id=preset.id)


def known_supply(flow_lpm: float, pressure_bar: float) -> Supply:
    return Supply("known", flow_lpm, pressure_bar)


def load_pump_presets(path: Path = DEFAULT_PRESETS) -> tuple[PumpPreset, ...]:
    """Read the pump presets from their data file."""
    document = json.loads(path.read_text(encoding="utf-8"))
    return tuple(
        PumpPreset(entry["id"], entry["name"], float(entry["flowLpm"]), float(entry["pressureBar"]))
        for entry in document["pumps"]
    )


def refusal_code(shortfall: SupplyShortfall) -> str:
    """The code a solve is refused with, or fails with, when no sprinkler type runs on the supply."""
    return f"supply_{shortfall.kind}"
