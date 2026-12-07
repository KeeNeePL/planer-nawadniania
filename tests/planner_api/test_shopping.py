"""The shopping list a plan comes to: nozzles priced from the table, the rest listed without a price."""

from __future__ import annotations

from dataclasses import replace
from datetime import date

from planner_api.pipes import PipeNetwork, Pipes
from planner_api.shopping import ShoppingItem, ShoppingList, shopping_list
from sprinkler_placement.price_table import PriceEntry
from tests.planner_api.canned import BIG, GARDEN, ORIGIN_X, ORIGIN_Y, head, layers_of

SPRAY_URL = "https://www.gardeno.net/sklep/dysza-spray-f/"
PRICES = {
    "SPRAY-F": PriceEntry(650, date(2026, 10, 2), SPRAY_URL, True),
    "BIG": PriceEntry(2_300, date(2026, 10, 3), "https://gardeno.net/sklep/big/", False),
}


def _nodes(*points: tuple[float, float]) -> tuple[tuple[float, float], ...]:
    return tuple((ORIGIN_X + x, ORIGIN_Y + y) for x, y in points)


# A lead from the source to (1, 2), a trench along to (5, 2) and up to (5, 3), where it forks to two heads: 9 m of pipe,
# a tee and an elbow.
LAID = Pipes(
    (PipeNetwork(1, _nodes((1, 1), (1, 2), (5, 2), (5, 3), (6, 3), (3, 3)), ((0, 1), (1, 2), (2, 3), (3, 4), (3, 5))),)
)


def _list(pipes: Pipes | None = None, prices=PRICES, heads=None) -> ShoppingList:
    layers = layers_of(heads or [head(3, 3), head(6, 3), head(9, 3)])
    return shopping_list(GARDEN, layers.layout, pipes, prices)


def _item(shopping: ShoppingList, name_part: str) -> ShoppingItem:
    (item,) = [item for group in shopping.groups for item in group.items if name_part in item.name]
    return item


def _has(shopping: ShoppingList, name_part: str) -> bool:
    return any(name_part in item.name for group in shopping.groups for item in group.items)


def test_nozzles_are_listed_per_sku_most_used_first_with_price_shop_date_and_link() -> None:
    shopping = _list(heads=[head(9, 3, BIG), head(3, 3), head(6, 3)])

    nozzle = _item(shopping, "SPRAY-F")

    assert [item.name for item in shopping.groups[0].items] == ["Dysza SPRAY-F (spray)", "Dysza BIG (rotor)"]
    assert (nozzle.quantity, nozzle.unit, nozzle.unit_price_grosze) == (2, "szt.", 650)
    assert (nozzle.shop, nozzle.checked_on, nozzle.url) == ("gardeno.net", date(2026, 10, 2), SPRAY_URL)
    assert _item(shopping, "BIG").unit_price_grosze == 2_300  # a price the shop marked unavailable still counts


def test_the_parts_without_a_price_are_listed_and_counted_and_the_total_is_the_priced_parts_only() -> None:
    shopping = _list()
    unpriced = _list(prices={})

    assert [_item(shopping, part).quantity for part in ("Korpus", "Zawór", "Reduktor", "Obudowa rozdzielacza")] == [3, 1, 1, 1]
    assert all(_item(shopping, part).unit_price_grosze is None for part in ("Korpus", "Zawór", "Reduktor", "Obudowa rozdzielacza"))
    assert (shopping.total_grosze, shopping.unpriced_count) == (3 * 650, 4)
    assert (_item(unpriced, "SPRAY-F").unit_price_grosze, unpriced.total_grosze, unpriced.unpriced_count) == (None, 0, 5)
    empty = shopping_list(GARDEN, replace(layers_of([head(3, 3)]).layout, heads=(), zones=()), None, PRICES)
    assert not any(_has(empty, part) for part in ("Dysza", "Korpus", "Zawór", "Reduktor"))


def test_laid_pipes_are_listed_in_whole_metres_with_their_fittings_and_not_when_missing_or_outdated() -> None:
    shopping = _list(LAID)

    assert (_item(shopping, "Rura").quantity, _item(shopping, "Rura").unit) == (9, "m")
    assert [_item(shopping, part).quantity for part in ("Trójnik", "Kolano 90", "Złączka")] == [1, 1, 3]
    assert shopping.unpriced_count == 8
    short = Pipes((PipeNetwork(1, _nodes((1, 1), (1, 3.5)), ((0, 1),)),))
    assert _item(_list(short), "Rura").quantity == 3  # a part of a metre is bought whole
    for not_listed in (None, Pipes(LAID.networks, outdated=True)):
        assert not _has(_list(not_listed), "Rura")
