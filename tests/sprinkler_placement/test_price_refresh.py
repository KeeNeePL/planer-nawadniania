"""Refreshing a price table from gardeno.net, on hand-written Store API responses."""

from datetime import date
from pathlib import Path

import requests
import requests_mock

from sprinkler_placement.price_refresh import refresh_prices

API = "https://www.gardeno.net/wp-json/wc/store/v1/products"
TODAY = date(2026, 11, 5)
HEADER = "sku,price,currency,checked_on,url,availability\n"


def page(slug: str) -> str:
    return f"https://www.gardeno.net/sklep/zraszacze/{slug}/"


def row(sku: str, price: str, slug: str, *, on: str = "2026-10-02", state: str = "available"):
    return f"{sku},{price},PLN,{on},{page(slug)},{state}\n"


def product(slug: str, regular: str, sale: str | None = None, in_stock: bool = True) -> list[dict]:
    return [
        {
            "slug": slug,
            "is_in_stock": in_stock,
            "prices": {
                "price": sale or regular,
                "regular_price": regular,
                "sale_price": sale or regular,
                "currency_code": "PLN",
                "currency_minor_unit": 2,
            },
        }
    ]


def make_folder(tmp_path: Path, rows: str, skus=("A1", "B2", "C3")) -> Path:
    (tmp_path / "nozzles.csv").write_text("sku,family\n" + "".join(f"{s},fam\n" for s in skus))
    (tmp_path / "prices.csv").write_bytes((HEADER + rows).encode())
    return tmp_path


def refresh(folder: Path, **kwargs):
    return refresh_prices(folder, today=TODAY, delay_s=0, **kwargs)


def test_a_readable_price_is_rewritten_with_todays_date_and_reported_old_to_new(tmp_path):
    folder = make_folder(tmp_path, row("A1", "6.13", "a1") + row("B2", "7.00", "b2"))
    with requests_mock.Mocker() as m:
        m.get(API, [{"json": product("a1", "650")}, {"json": product("b2", "700")}])
        report = refresh(folder)

    assert (folder / "prices.csv").read_text() == HEADER + (
        row("A1", "6.50", "a1", on="2026-11-05") + row("B2", "7.00", "b2", on="2026-11-05")
    )
    assert [(c.sku, c.old_grosze, c.new_grosze) for c in report.changes] == [("A1", 613, 650)]
    assert report.failures == []
    assert [r.qs["slug"] for r in m.request_history] == [["a1"], ["b2"]]


def test_an_out_of_stock_product_is_marked_unavailable_and_still_gets_its_price(tmp_path):
    folder = make_folder(tmp_path, row("A1", "6.13", "a1"))
    with requests_mock.Mocker() as m:
        m.get(API, json=product("a1", "650", in_stock=False))
        report = refresh(folder)

    assert (folder / "prices.csv").read_text() == HEADER + row(
        "A1", "6.50", "a1", on="2026-11-05", state="unavailable"
    )
    assert [c.new_grosze for c in report.changes] == [650]
    assert report.unavailable == ["A1"]


def test_rows_that_cannot_be_checked_stay_byte_for_byte_and_are_reported(tmp_path):
    rows = (
        row("A1", "6.13", "a1")
        + row("B2", "7.00", "b2")
        + row("C3", "8.00", "c3")
        + "D4,9.00,PLN,2026-10-02,https://other-shop.example/d4/,available\n"
    )
    folder = make_folder(tmp_path, rows, skus=("A1", "B2", "C3", "D4"))
    with requests_mock.Mocker() as m:
        m.get(
            API,
            [
                {"status_code": 500},
                {"exc": requests.exceptions.ConnectTimeout},
                {"text": "<html>maintenance</html>"},
            ],
        )
        report = refresh(folder)

    assert (folder / "prices.csv").read_bytes() == (HEADER + rows).encode()
    assert report.changes == []
    assert [f.sku for f in report.failures] == ["A1", "B2", "C3", "D4"]
    assert "gardeno.net" in report.failures[3].reason
    assert m.call_count == 3  # nothing is requested from another shop
