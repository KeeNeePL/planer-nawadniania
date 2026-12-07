"""The price table reader, on small hand-written fixture tables."""

import csv
from datetime import date
from pathlib import Path

import pytest

from sprinkler_placement.price_table import PriceTableError, load_price_table

HEADER = "sku,price,currency,checked_on,url,availability\n"


def make_folder(tmp_path: Path, rows: str, skus=("A1", "B2", "C3")) -> Path:
    (tmp_path / "nozzles.csv").write_text(
        "sku,family\n" + "".join(f"{sku},fam\n{sku},fam\n" for sku in skus)
    )
    (tmp_path / "prices.csv").write_text(HEADER + rows)
    return tmp_path


def test_prices_are_returned_in_grosze_with_date_and_url(tmp_path):
    folder = make_folder(
        tmp_path,
        "A1,31.50,PLN,2026-10-02,https://shop.example/a1,available\n"
        "B2,6.13,PLN,2026-10-01,https://shop.example/b2,available\n",
    )

    table = load_price_table(folder)

    assert table.prices["A1"].price_grosze == 3150
    assert table.prices["B2"].price_grosze == 613
    assert table.prices["B2"].checked_on == date(2026, 10, 1)
    assert table.prices["B2"].url == "https://shop.example/b2"


@pytest.mark.parametrize(
    ("row", "expected"),
    [
        ("A1,-2.00,PLN,2026-10-02,https://x,available", "positive"),
        ("A1,1.00,EUR,2026-10-02,https://x,available", "currency"),
        ("A1,1.00,PLN,02/10/2026,https://x,available", "checked_on"),
    ],
)
def test_invalid_rows_raise_an_error_naming_the_row(tmp_path, row, expected):
    folder = make_folder(tmp_path, "B2,1.00,PLN,2026-10-02,https://y,available\n" + row + "\n")

    with pytest.raises(PriceTableError, match=expected) as error:
        load_price_table(folder)

    assert "row 3" in str(error.value)


def test_real_hunter_folder_loads_and_leaves_fixed_nozzles_unpriced():
    folder = Path(__file__).resolve().parents[2] / "data" / "catalog" / "hunter"

    table = load_price_table(folder)

    with (folder / "nozzles.csv").open(newline="", encoding="utf-8") as file:
        fixed = {
            row["sku"]
            for row in csv.DictReader(file)
            if row["family"] in {"pro-fixed", "short-radius-micro"}
        }
    assert fixed
    assert fixed <= table.unpriced
    assert table.prices["MP2000-360"].price_grosze > 0
