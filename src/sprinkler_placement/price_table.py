"""Reader for a manufacturer's price table (``prices.csv``).

The table is validated against the manufacturer's ``nozzles.csv``. It knows nothing about
sprinkler types, so the catalog loader can join it in later.
"""

from __future__ import annotations

import csv
import re
from dataclasses import dataclass
from datetime import date
from decimal import Decimal, InvalidOperation
from pathlib import Path

PRICE_COLUMNS = ["sku", "price", "currency", "checked_on", "url", "availability"]
CURRENCY = "PLN"
AVAILABLE = "available"
UNAVAILABLE = "unavailable"


class PriceTableError(ValueError):
    """The price table is malformed or disagrees with the nozzle catalog."""


@dataclass(frozen=True, slots=True)
class PriceEntry:
    """The price of one piece of a SKU, as checked at ``url`` on ``checked_on``.

    ``available`` is False when the shop has no information about the product or has it out
    of stock; the price is then the last one seen.
    """

    price_grosze: int
    checked_on: date
    url: str
    available: bool


@dataclass(frozen=True, slots=True)
class PriceTable:
    """Prices by SKU, plus the catalog SKUs that have none."""

    prices: dict[str, PriceEntry]
    unpriced: frozenset[str]


def _grosze(text: str) -> int:
    """Convert a decimal price such as ``31.50`` to grosze without float rounding."""
    try:
        value = Decimal(text.strip())
    except InvalidOperation:
        raise ValueError(f"price {text!r} is not a number") from None
    if not value.is_finite() or value <= 0:
        raise ValueError(f"price {text!r} must be a positive number")
    grosze = value * 100
    if grosze != grosze.to_integral_value():
        raise ValueError(f"price {text!r} has fractions of a grosz")
    return int(grosze)


def _checked_on(text: str) -> date:
    """Parse a strict ISO ``YYYY-MM-DD`` date."""
    if not re.fullmatch(r"\d{4}-\d{2}-\d{2}", text.strip()):
        raise ValueError(f"checked_on {text!r} is not an ISO date (YYYY-MM-DD)")
    try:
        return date.fromisoformat(text.strip())
    except ValueError:
        raise ValueError(f"checked_on {text!r} is not a real date") from None


def load_price_table(manufacturer_dir: Path) -> PriceTable:
    """Load ``prices.csv`` from a manufacturer folder, validated against ``nozzles.csv``."""
    manufacturer_dir = Path(manufacturer_dir)
    with (manufacturer_dir / "nozzles.csv").open(newline="", encoding="utf-8") as file:
        catalog_skus = {row["sku"] for row in csv.DictReader(file)}

    prices: dict[str, PriceEntry] = {}
    path = manufacturer_dir / "prices.csv"
    with path.open(newline="", encoding="utf-8") as file:
        reader = csv.DictReader(file)
        if reader.fieldnames != PRICE_COLUMNS:
            raise PriceTableError(
                f"{path.name}: columns must be {','.join(PRICE_COLUMNS)}, "
                f"got {','.join(reader.fieldnames or [])}"
            )
        for row in reader:
            where = f"{path.name} row {reader.line_num}"
            sku = (row["sku"] or "").strip()
            if sku not in catalog_skus:
                raise PriceTableError(f"{where}: SKU {sku!r} is not in nozzles.csv")
            if sku in prices:
                raise PriceTableError(f"{where}: SKU {sku!r} appears twice")
            try:
                price_grosze = _grosze(row["price"] or "")
                if (row["currency"] or "").strip() != CURRENCY:
                    raise ValueError(f"currency {row['currency']!r} must be {CURRENCY}")
                checked_on = _checked_on(row["checked_on"] or "")
                url = (row["url"] or "").strip()
                if not url:
                    raise ValueError("url is missing")
                availability = (row["availability"] or "").strip()
                if availability not in (AVAILABLE, UNAVAILABLE):
                    raise ValueError(
                        f"availability {availability!r} must be {AVAILABLE} or {UNAVAILABLE}"
                    )
            except ValueError as error:
                raise PriceTableError(f"{where} ({sku}): {error}") from None
            prices[sku] = PriceEntry(price_grosze, checked_on, url, availability == AVAILABLE)

    return PriceTable(prices=prices, unpriced=frozenset(catalog_skus - prices.keys()))
