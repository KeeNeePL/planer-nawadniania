"""Refresh a manufacturer's ``prices.csv`` from gardeno.net.

Best effort: a row whose price cannot be read is left untouched and reported, and a
price is never removed. The maintainer reviews the resulting ``git diff``.
"""

from __future__ import annotations

import argparse
import csv
import io
import sys
import time
from dataclasses import dataclass, field
from datetime import date
from pathlib import Path
from urllib.parse import urlparse

import requests

from sprinkler_placement.price_table import (
    AVAILABLE,
    PRICE_COLUMNS,
    UNAVAILABLE,
    PriceTableError,
    load_price_table,
)

SHOP_HOST = "gardeno.net"
API_URL = f"https://www.{SHOP_HOST}/wp-json/wc/store/v1/products"
USER_AGENT = "watering-optimization-price-refresh/0.1"
DEFAULT_DELAY_S = 1.0
DEFAULT_TIMEOUT_S = 15.0
PRICE, CHECKED_ON, AVAILABILITY = (
    PRICE_COLUMNS.index(name) for name in ("price", "checked_on", "availability")
)
DEFAULT_CATALOG_DIR = Path(__file__).resolve().parents[2] / "data" / "catalog"


@dataclass(frozen=True, slots=True)
class PriceChange:
    sku: str
    old_grosze: int
    new_grosze: int


@dataclass(frozen=True, slots=True)
class RowFailure:
    sku: str
    reason: str


@dataclass(slots=True)
class RefreshReport:
    changes: list[PriceChange] = field(default_factory=list)
    failures: list[RowFailure] = field(default_factory=list)
    unavailable: list[str] = field(default_factory=list)


class RowNotRefreshable(Exception):
    """One row's price could not be read; the message says why."""


def _slug(url: str) -> str:
    parsed = urlparse(url)
    host = parsed.hostname or ""
    if parsed.scheme != "https" or host not in (SHOP_HOST, f"www.{SHOP_HOST}"):
        raise RowNotRefreshable(f"URL is not on {SHOP_HOST}")
    slug = parsed.path.rstrip("/").rsplit("/", 1)[-1]
    if not slug:
        raise RowNotRefreshable("URL has no product slug")
    return slug


def _lookup(session: requests.Session, url: str) -> tuple[int | None, bool]:
    """The product's regular price including VAT in grosze, and whether it is available.

    A product the shop has no information about, or no price for, is ``(None, False)``.
    """
    slug = _slug(url)
    try:
        response = session.get(
            API_URL,
            params={"slug": slug},
            headers={"User-Agent": USER_AGENT},
            timeout=DEFAULT_TIMEOUT_S,
        )
        response.raise_for_status()
        products = response.json()
    except requests.RequestException as error:
        raise RowNotRefreshable(f"request failed: {error}") from None
    except ValueError:
        raise RowNotRefreshable("response is not JSON") from None
    if not isinstance(products, list):
        raise RowNotRefreshable("response is not a product list")
    if not products or products[0].get("slug") != slug:
        return None, False
    try:
        product = products[0]
        prices = product["prices"]
        if prices["currency_code"] != "PLN":
            raise RowNotRefreshable(f"currency is {prices['currency_code']}, not PLN")
        if not str(prices["regular_price"]).strip():
            return None, False
        grosze = int(prices["regular_price"])
        if int(prices["currency_minor_unit"]) != 2 or grosze <= 0:
            raise RowNotRefreshable("no readable regular price")
        return grosze, bool(product["is_in_stock"])
    except (KeyError, TypeError, ValueError):
        raise RowNotRefreshable("no readable regular price in the response") from None


def _format(grosze: int) -> str:
    return f"{grosze // 100}.{grosze % 100:02d}"


def refresh_prices(
    manufacturer_dir: Path,
    *,
    today: date,
    delay_s: float = DEFAULT_DELAY_S,
    session: requests.Session | None = None,
) -> RefreshReport:
    """Rewrite ``prices.csv`` in ``manufacturer_dir`` with the shop's current prices."""
    path = Path(manufacturer_dir) / "prices.csv"
    table = load_price_table(manufacturer_dir)
    session = session or requests.Session()

    report = RefreshReport()
    with path.open(encoding="utf-8", newline="") as file:
        lines = file.read().splitlines(keepends=True)
    for index, line in enumerate(lines[1:], start=1):
        row = next(csv.reader([line]))
        sku, entry = row[0], table.prices[row[0]]
        try:
            price, available = _lookup(session, entry.url)
        except RowNotRefreshable as error:
            report.failures.append(RowFailure(sku, str(error)))
            continue
        finally:
            time.sleep(delay_s)
        if not available:
            report.unavailable.append(sku)
        row[AVAILABILITY] = AVAILABLE if available else UNAVAILABLE
        if price is not None:
            if price != entry.price_grosze:
                report.changes.append(PriceChange(sku, entry.price_grosze, price))
                row[PRICE] = _format(price)
            row[CHECKED_ON] = today.isoformat()
        out = io.StringIO()
        csv.writer(out, lineterminator=line[len(line.rstrip("\r\n")) :]).writerow(row)
        lines[index] = out.getvalue()
    with path.open("w", encoding="utf-8", newline="") as file:
        file.write("".join(lines))
    return report


def format_report(report: RefreshReport) -> str:
    """The changes and the rows left alone, one per line."""
    lines = [f"{len(report.changes)} price change(s):"]
    for change in report.changes:
        lines.append(
            f"  {change.sku}: {_format(change.old_grosze)} -> {_format(change.new_grosze)}"
        )
    if report.unavailable:
        lines.append(f"{len(report.unavailable)} unavailable: {', '.join(report.unavailable)}")
    lines.append(f"{len(report.failures)} row(s) not refreshed:")
    lines.extend(f"  {failure.sku}: {failure.reason}" for failure in report.failures)
    return "\n".join(lines)


def main(argv: list[str] | None = None) -> int:
    """Refresh one manufacturer's price table. Exits 0 even if some rows fail."""
    parser = argparse.ArgumentParser(description="Refresh a price table from gardeno.net.")
    parser.add_argument("manufacturer", help="folder name under the catalog, e.g. hunter")
    parser.add_argument("--catalog-dir", type=Path, default=DEFAULT_CATALOG_DIR)
    args = parser.parse_args(argv)
    try:
        report = refresh_prices(args.catalog_dir / args.manufacturer, today=date.today())
    except (OSError, PriceTableError) as error:
        print(f"cannot refresh prices: {error}", file=sys.stderr)
        return 1
    print(format_report(report))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
