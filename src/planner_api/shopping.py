"""The shopping list a plan comes to, priced from the price table.

Nozzles are the only part the catalog prices so far. Bodies, valves, reducers, the manifold's enclosure, pipe and fittings
are listed with no price, left out of the total and counted, until the catalog covers them. Pipe and fittings are
listed only when the pipes are laid and not outdated. Money is kept in grosze, as the price table does.
"""

from __future__ import annotations

import math
from collections import Counter
from collections.abc import Mapping
from dataclasses import dataclass
from datetime import date
from typing import Literal
from urllib.parse import urlsplit

from planner_api.layout import Head, Layout
from planner_api.pipes import Pipes, summarise
from sprinkler_placement.garden import Garden
from sprinkler_placement.price_table import PriceEntry
from sprinkler_placement.routing import Fittings

type Unit = Literal["szt.", "m"]

NOZZLES = "Dysze"
HEADS_AND_PIPES = "Zraszacze i rury"
MANIFOLD = "Rozdzielacz"


@dataclass(frozen=True, slots=True)
class ShoppingItem:
    """One line: a part, how many of it, and its price when the table has one.

    ``unit_price_grosze`` is what one piece (one metre, for pipe) costs; ``shop``, ``checked_on`` and ``url``
    say where that price comes from, and are all ``None`` with it.
    """

    name: str
    quantity: int
    unit: Unit
    unit_price_grosze: int | None = None
    shop: str | None = None
    checked_on: date | None = None
    url: str | None = None


@dataclass(frozen=True, slots=True)
class ShoppingGroup:
    name: str
    items: tuple[ShoppingItem, ...]


@dataclass(frozen=True, slots=True)
class ShoppingList:
    groups: tuple[ShoppingGroup, ...]

    @property
    def total_grosze(self) -> int:
        """What the lines with a price cost together; the lines without one are left out."""
        return sum(item.quantity * item.unit_price_grosze for item in self._items() if item.unit_price_grosze is not None)

    @property
    def unpriced_count(self) -> int:
        """How many lines have no price."""
        return sum(item.unit_price_grosze is None for item in self._items())

    def _items(self) -> list[ShoppingItem]:
        return [item for group in self.groups for item in group.items]


def shopping_list(garden: Garden, layout: Layout, pipes: Pipes | None, prices: Mapping[str, PriceEntry]) -> ShoppingList:
    """Return what building the layout takes, priced from ``prices`` where it has a price for a nozzle.

    ``pipes`` that are not laid, or are outdated, leave pipe and fittings off the list.
    """
    groups = [
        ShoppingGroup(NOZZLES, _nozzles(layout.heads, prices)),
        ShoppingGroup(HEADS_AND_PIPES, _lines(_unpriced("Korpus zraszacza", len(layout.heads)), *_pipework(garden, layout, pipes))),
        ShoppingGroup(
            MANIFOLD,
            _lines(
                _unpriced("Zawór elektromagnetyczny", len(layout.zones)),
                _unpriced("Reduktor ciśnienia", len(layout.zones)),
                _unpriced("Obudowa rozdzielacza", 1),
            ),
        ),
    ]
    return ShoppingList(tuple(group for group in groups if group.items))


def _unpriced(name: str, quantity: int, unit: Unit = "szt.") -> ShoppingItem:
    return ShoppingItem(name, quantity, unit)


def _lines(*items: ShoppingItem) -> tuple[ShoppingItem, ...]:
    """The lines that have something to buy: a plan with no zones needs no valves."""
    return tuple(item for item in items if item.quantity > 0)


def _nozzles(heads: tuple[Head, ...], prices: Mapping[str, PriceEntry]) -> tuple[ShoppingItem, ...]:
    """One line per nozzle SKU, the one used most first."""
    families = {head.nozzle_id: head.family for head in heads}
    counts = Counter(head.nozzle_id for head in heads)
    return tuple(
        _nozzle(sku, families[sku], count, prices.get(sku))
        for sku, count in sorted(counts.items(), key=lambda entry: (-entry[1], entry[0]))
    )


def _nozzle(sku: str, family: str, quantity: int, price: PriceEntry | None) -> ShoppingItem:
    name = f"Dysza {sku} ({family})" if family else f"Dysza {sku}"
    if price is None:
        return ShoppingItem(name, quantity, "szt.")
    return ShoppingItem(name, quantity, "szt.", price.price_grosze, _shop_of(price.url), price.checked_on, price.url)


def _shop_of(url: str) -> str:
    """The shop a product page is on: its host, without a leading ``www.``."""
    return (urlsplit(url).hostname or url).removeprefix("www.")


def _pipework(garden: Garden, layout: Layout, pipes: Pipes | None) -> tuple[ShoppingItem, ...]:
    """The pipe, bought in whole metres, and the fittings it needs; none unless the pipes are laid and current."""
    if pipes is None or pipes.outdated:
        return ()
    zones = summarise(garden, layout, pipes)
    metres = math.ceil(round(sum(zone.length_m for zone in zones), 6))
    fittings = sum((zone.fittings for zone in zones), Fittings())
    parts: tuple[tuple[str, int, Unit], ...] = (
        ("Rura", metres, "m"),
        ("Trójnik", fittings.tees, "szt."),
        ("Kolano 90°", fittings.elbows, "szt."),
        ("Złączka do zraszacza", fittings.connectors, "szt."),
    )
    return tuple(_unpriced(name, quantity, unit) for name, quantity, unit in parts if quantity > 0)
