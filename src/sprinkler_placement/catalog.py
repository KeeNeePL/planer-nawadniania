"""Sprinkler types from one manufacturer's transcribed tables (``data/catalog/<name>/``).

The catalog reads ``nozzles.csv`` and ``families.csv`` and joins the price table. Every
published (SKU, arc, pressure) row becomes a sprinkler type; ``offered`` filters the ones
new plans may use. ``stated_rates.csv``, when there is one, supplies the rates a table
leaves out. A catalog is built from one manufacturer's folder alone, which is how a plan is
kept to one manufacturer.
"""

from __future__ import annotations

import csv
import logging
import math
from pathlib import Path

from sprinkler_placement.domain import SprinklerType
from sprinkler_placement.nozzle import type_id_of
from sprinkler_placement.price_table import PriceTable, PriceTableError, load_price_table

logger = logging.getLogger(__name__)

CATALOG_ROOT = Path(__file__).resolve().parents[2] / "data" / "catalog"
DEFAULT_MANUFACTURER = "hunter"

NOZZLE_COLUMNS = (
    "sku",
    "family",
    "arc_min_deg",
    "arc_max_deg",
    "arc_deg",
    "pressure_bar",
    "radius_m",
    "flow_m3h",
    "flow_lpm",
    "precip_square_mmh",
    "precip_triangular_mmh",
)
FAMILY_COLUMNS = ("family", "radius_reduction_max")
STATED_COLUMNS = ("sku", "precip_square_mmh", "source", "source_url", "retrieved_on")

# A triangular grid packs heads closer than a square one: 0.866 = sin 60°.
TRIANGULAR_FACTOR = 0.866
ARC_TOLERANCE_DEG = 1e-6


class CatalogError(ValueError):
    """A manufacturer folder is missing, malformed or inconsistent."""


def offered(types: tuple[SprinklerType, ...]) -> tuple[SprinklerType, ...]:
    """Return the types new plans may use."""
    return tuple(sprinkler for sprinkler in types if sprinkler.offered)


class SprinklerCatalog:
    """Load sprinkler types for one manufacturer from a catalog folder."""

    def __init__(self, root: Path = CATALOG_ROOT) -> None:
        self._root = Path(root)

    def load(self, manufacturer: str = DEFAULT_MANUFACTURER) -> tuple[SprinklerType, ...]:
        """Return every published row as a sprinkler type, offered or not."""
        folder = self._root / manufacturer
        if not folder.is_dir():
            raise CatalogError(f"no catalog folder for manufacturer {manufacturer!r}: {folder}")

        reductions = _read_family_reductions(folder / "families.csv")
        rows = _read_nozzle_rows(folder / "nozzles.csv", set(reductions))
        stated = _read_stated_rates(folder / "stated_rates.csv", {row["sku"] for row in rows})
        try:
            prices = load_price_table(folder)
        except PriceTableError as error:
            raise CatalogError(str(error)) from None

        if prices.unpriced:
            logger.warning(
                "%s: no price for %s; not offered",
                manufacturer,
                ", ".join(sorted(prices.unpriced)),
            )
        winners = _shared_measurement_winners(rows, prices)
        return tuple(
            _build_type(manufacturer, row, reductions, prices, winners, stated) for row in rows
        )


def _number(
    row: dict, column: str, where: str, *, required: bool = True, minimum_zero: bool = False
) -> float | None:
    text = (row[column] or "").strip()
    if not text:
        if required:
            raise CatalogError(f"{where}: {column} is blank")
        return None
    try:
        value = float(text)
    except ValueError:
        raise CatalogError(f"{where}: {column} {text!r} is not a number") from None
    if not math.isfinite(value) or value < 0 or (value == 0 and not minimum_zero):
        raise CatalogError(f"{where}: {column} {text!r} must be positive")
    return value


def _read_csv(path: Path, required: tuple[str, ...]) -> list[dict]:
    try:
        with path.open(newline="", encoding="utf-8") as file:
            reader = csv.DictReader(file)
            missing = [name for name in required if name not in (reader.fieldnames or [])]
            if missing:
                raise CatalogError(f"{path.name} is missing columns: {', '.join(missing)}")
            return [{**row, "_line": reader.line_num} for row in reader]
    except FileNotFoundError:
        raise CatalogError(f"{path} does not exist") from None


def _read_family_reductions(path: Path) -> dict[str, float | None]:
    reductions: dict[str, float | None] = {}
    for row in _read_csv(path, FAMILY_COLUMNS):
        where = f"{path.name} row {row['_line']}"
        reductions[row["family"]] = _number(
            row, "radius_reduction_max", where, required=False
        )
    return reductions


def _read_nozzle_rows(path: Path, families: set[str]) -> list[dict]:
    rows = _read_csv(path, NOZZLE_COLUMNS)
    for row in rows:
        where = f"{path.name} row {row['_line']} ({row['sku']})"
        if row["family"] not in families:
            raise CatalogError(f"{where}: family {row['family']!r} is not in families.csv")
        row["arc_min_deg"] = _number(row, "arc_min_deg", where, minimum_zero=True)
        for column in (
            "arc_max_deg",
            "arc_deg",
            "pressure_bar",
            "radius_m",
            "flow_lpm",
        ):
            row[column] = _number(row, column, where)
        row["flow_m3h"] = _number(row, "flow_m3h", where)
        for column in ("precip_square_mmh", "precip_triangular_mmh"):
            row[column] = _number(row, column, where, required=False)
        if not (
            row["arc_min_deg"] - ARC_TOLERANCE_DEG
            <= row["arc_deg"]
            <= row["arc_max_deg"] + ARC_TOLERANCE_DEG
            and row["arc_max_deg"] <= 360
        ):
            raise CatalogError(
                f"{where}: arc {row['arc_deg']:g} is outside the nozzle's arc range "
                f"{row['arc_min_deg']:g}-{row['arc_max_deg']:g}"
            )
    return rows


def _read_stated_rates(path: Path, skus: set[str]) -> dict[str, float]:
    """Read the square-spacing rates a manufacturer states outside its nozzle tables.

    The file is optional: a manufacturer whose tables publish every rate has none.
    """
    if not path.exists():
        return {}
    rows = _read_csv(path, STATED_COLUMNS)
    for row in rows:
        where = f"{path.name} row {row['_line']} ({row['sku']})"
        if row["sku"] not in skus:
            raise CatalogError(f"{where}: SKU {row['sku']!r} is not in nozzles.csv")
        row["precip_square_mmh"] = _number(row, "precip_square_mmh", where)
    return {row["sku"]: row["precip_square_mmh"] for row in rows}


def _measurement(row: dict) -> tuple:
    """What a row measures; rows of different SKUs that agree share one measurement."""
    return (
        row["family"],
        row["arc_deg"],
        row["pressure_bar"],
        row["radius_m"],
        row["flow_m3h"],
        row["flow_lpm"],
        row["precip_square_mmh"],
        row["precip_triangular_mmh"],
    )


def _shared_measurement_winners(rows: list[dict], prices: PriceTable) -> set[tuple[str, int]]:
    """Pick, for each shared measurement, the one priced row that is offered.

    Rows are identified by (sku, line). The cheapest priced SKU wins, ties going to the
    earlier SKU. A measurement with no priced row has no winner.
    """
    groups: dict[tuple, list[dict]] = {}
    for row in rows:
        if row["sku"] in prices.prices:
            groups.setdefault(_measurement(row), []).append(row)
    winners: set[tuple[str, int]] = set()
    for group in groups.values():
        best = min(group, key=lambda r: (prices.prices[r["sku"]].price_grosze, r["sku"]))
        winners.add((best["sku"], best["_line"]))
    return winners


def _unpublished_rates(row: dict, stated: dict[str, float]) -> tuple[float, float]:
    """Both precipitation rates for a row whose table publishes none.

    A rate the manufacturer states elsewhere wins; otherwise both come from flow, arc and
    throw. The triangular rate is the square one over ``TRIANGULAR_FACTOR`` either way.
    """
    square = stated.get(row["sku"])
    if square is None:
        full_circle = 360 / row["arc_deg"]
        square = 1000 * row["flow_m3h"] * full_circle / row["radius_m"] ** 2
    return square, square / TRIANGULAR_FACTOR


def _build_type(
    manufacturer: str,
    row: dict,
    reductions: dict[str, float | None],
    prices: PriceTable,
    winners: set[tuple[str, int]],
    stated: dict[str, float],
) -> SprinklerType:
    square, triangular = row["precip_square_mmh"], row["precip_triangular_mmh"]
    if square is None or triangular is None:
        square, triangular = _unpublished_rates(row, stated)
    entry = prices.prices.get(row["sku"])
    arc_deg = row["arc_deg"]
    return SprinklerType(
        type_id=type_id_of(manufacturer, row["sku"], arc_deg, row["pressure_bar"]),
        radius_m=row["radius_m"],
        arc_rad=math.tau if arc_deg >= 360 else math.radians(arc_deg),
        cost=entry.price_grosze if entry else 0,
        manufacturer=manufacturer,
        sku=row["sku"],
        family=row["family"],
        pressure_bar=row["pressure_bar"],
        flow_lpm=row["flow_lpm"],
        precip_square_mmh=square,
        precip_triangular_mmh=triangular,
        arc_max_rad=math.radians(row["arc_max_deg"]),
        radius_reduction_max=reductions[row["family"]],
        offered=(row["sku"], row["_line"]) in winners,
    )
