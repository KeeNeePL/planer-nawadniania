"""What a nozzle throws and draws at the arc it is set to.

A manufacturer publishes an adjustable nozzle row by row, one per arc, and the throw falls as
the arc opens. A nozzle set to a published arc takes that row's throw and flow. Set between two
published arcs it throws the shorter of their two throws, so a plan never promises more than the
manufacturer does, and draws a flow interpolated linearly in arc between theirs. It is
never set to an arc narrower than its narrowest published row or wider than its widest, since
nothing is published there.
"""

from __future__ import annotations

import math
from collections.abc import Sequence
from dataclasses import dataclass, replace

from sprinkler_placement.domain import SprinklerType

_TOLERANCE = 1e-9
# Arcs equal to this many decimals are the same arc when ordering settings.
_ANGLE_DECIMALS = 12

# A nozzle at one pressure: the rows of an adjustable one, one per published arc, share it.
type NozzleKey = tuple[str, str, float | None]


def nozzle_key(sprinkler: SprinklerType) -> NozzleKey:
    return (sprinkler.manufacturer, sprinkler.sku, sprinkler.pressure_bar)


def type_id_of(manufacturer: str, sku: str, arc_deg: float, pressure_bar: float | None) -> str:
    """Name a nozzle set to an arc, such as ``hunter:MP2000-90@180deg@3bar``."""
    name = f"{manufacturer}:{sku}@{arc_deg:g}deg"
    return name if pressure_bar is None else f"{name}@{pressure_bar:g}bar"


def _between(low: float | None, high: float | None, share: float) -> float | None:
    """Return the value ``share`` of the way from ``low`` to ``high``; ``None`` if either is."""
    if low is None or high is None:
        return None
    return low + share * (high - low)


@dataclass(frozen=True, slots=True)
class Nozzle:
    """The rows published for one product at one pressure, narrowest arc first."""

    rows: tuple[SprinklerType, ...]

    @property
    def sku(self) -> str:
        return self.rows[0].sku

    @property
    def pressure_bar(self) -> float | None:
        return self.rows[0].pressure_bar

    def at(self, arc_rad: float) -> SprinklerType | None:
        """Return the sprinkler type of the nozzle set to the arc, or ``None`` where no row
        publishes anything for it.

        Within a rounding error of a published arc that is the row itself.
        """
        for row in self.rows:
            if abs(row.arc_rad - arc_rad) <= _TOLERANCE:
                return row
        for narrower, wider in zip(self.rows, self.rows[1:]):
            if narrower.arc_rad < arc_rad < wider.arc_rad:
                return _set_between(narrower, wider, arc_rad)
        return None

    def settings(self, free_rad: float, arc_allowance_rad: float = 0.0) -> list[SprinklerType]:
        """Return the settings that fit ``free_rad`` of lawn, widest arc first.

        Those are the published rows that fit, and the nozzle opened to the whole free angle when
        that lies between two rows. None fit an angle narrower than the narrowest row, unless it
        is narrower by no more than ``arc_allowance_rad``: the narrowest row is then offered
        as published, wider than the corner. Whether its stream may cross the outline by that
        much is for the legality judge to say (``CORNER_ARC_ALLOWANCE_RAD``).
        """
        settings = [row for row in reversed(self.rows) if row.arc_rad <= free_rad + _TOLERANCE]
        opened = self.at(free_rad)
        if opened is not None and not any(opened is row for row in settings):
            settings.insert(0, opened)
        if not settings and self.rows[0].arc_rad <= free_rad + arc_allowance_rad + _TOLERANCE:
            settings.append(self.rows[0])
        return settings


def _set_between(narrower: SprinklerType, wider: SprinklerType, arc_rad: float) -> SprinklerType:
    """Return the nozzle set to an arc between two of its published rows."""
    share = (arc_rad - narrower.arc_rad) / (wider.arc_rad - narrower.arc_rad)
    return replace(
        narrower,
        type_id=type_id_of(
            narrower.manufacturer, narrower.sku, math.degrees(arc_rad), narrower.pressure_bar
        ),
        radius_m=min(narrower.radius_m, wider.radius_m),
        arc_rad=arc_rad,
        flow_lpm=_between(narrower.flow_lpm, wider.flow_lpm, share),
        precip_square_mmh=_between(narrower.precip_square_mmh, wider.precip_square_mmh, share),
        precip_triangular_mmh=_between(
            narrower.precip_triangular_mmh, wider.precip_triangular_mmh, share
        ),
    )


def setting_order(sprinkler: SprinklerType) -> tuple[float, int, str]:
    """Order settings: the widest arc first, of equal arcs the cheaper, then the lower type id."""
    return (-round(sprinkler.arc_rad, _ANGLE_DECIMALS), sprinkler.cost, sprinkler.type_id)


def nozzles_of(types: Sequence[SprinklerType]) -> tuple[Nozzle, ...]:
    """Group rows into nozzles, in the order each is first named.

    The rows of one product at one pressure make a nozzle. A row that names no product has no
    other row to be set between, so it is a nozzle of its own.
    """
    groups: list[list[SprinklerType]] = []
    by_product: dict[NozzleKey, list[SprinklerType]] = {}
    for sprinkler in types:
        if not sprinkler.sku:
            groups.append([sprinkler])
        elif (key := nozzle_key(sprinkler)) in by_product:
            by_product[key].append(sprinkler)
        else:
            by_product[key] = [sprinkler]
            groups.append(by_product[key])
    return tuple(Nozzle(tuple(sorted(rows, key=lambda row: row.arc_rad))) for rows in groups)
