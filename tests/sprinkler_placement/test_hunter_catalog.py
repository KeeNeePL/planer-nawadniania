"""Physical consistency of the transcribed Hunter nozzle tables.

Every published number is rounded, so each is read as the interval it was rounded from
(4.1 means 4.05 to 4.15) and a check passes when the intervals can agree. Rows that break
a check as printed by Hunter are listed below with the PDF and page they come from; any
other failure is a transcription error and must be fixed in the CSV.

Hunter's metric columns are each converted from US units and rounded separately, which
leaves them up to about 1% further apart than rounding alone explains. Every check allows
2% for that; the misprints listed below are all further out.
"""

import csv
from pathlib import Path

import pytest

HUNTER_DIR = Path(__file__).resolve().parents[2] / "data" / "catalog" / "hunter"

NOZZLE_COLUMNS = [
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
]
FAMILY_COLUMNS = [
    "family",
    "name",
    "radius_reduction_max",
    "recommended_pressure_bar",
    "source_pdf",
    "source_url",
    "retrieved_on",
    "document_code",
]

CONVERSION_SLACK = 0.02
M3H_PER_LPM = 0.06

# Hunter sometimes drops trailing zeros ("4" for 4.0 m, "0.1" for 0.10 m³/h), so a
# number is read to at least its column's usual precision.
MIN_DECIMALS = {
    "radius_m": 1,
    "flow_m3h": 2,
    "flow_lpm": 1,
    "precip_square_mmh": 0,
    "precip_triangular_mmh": 0,
}

# Known publisher errors, keyed by (sku, arc, pressure). Each is printed this way
# in Hunter's table and transcribed as printed.
FLOW_UNITS_DISAGREE = {
    # Pro Fixed Nozzles.pdf p2: 0.40 m³/h against 0.60 l/min (= 0.036 m³/h).
    ("5H", "180", "1.0"),
    # Pro HighEfficiency Nozzles.pdf p2: 0.31 m³/h against 5.50 l/min (= 0.33 m³/h).
    ("8A-HE", "360", "3.0"),
    # Pro HighEfficiency Nozzles.pdf p3: 0.125 m³/h against 4.24 l/min (= 0.25 m³/h).
    ("12A-HE", "180", "1.5"),
    # Pro HighEfficiency Nozzles.pdf p4: 0.50 m³/h against 10.02 l/min (= 0.60 m³/h).
    ("17A-HE", "180", "3.0"),
    # Pro HighEfficiency Nozzles.pdf p4: 1.29 m³/h against 20.06 l/min (= 1.20 m³/h).
    ("17A-HE", "360", "3.0"),
}
SQUARE_PRECIP_OFF = {
    # Pro Fixed Nozzles.pdf p3: 10T at 2.5 bar repeats the 10H flow (0.21 m³/h), so the
    # published 38 mm/h matches the arc but not the flow.
    ("10T", "120", "2.5"),
}


def _read(name: str) -> tuple[list[str], list[dict[str, str]]]:
    with (HUNTER_DIR / name).open(encoding="utf-8", newline="") as file:
        reader = csv.DictReader(file)
        return list(reader.fieldnames or []), list(reader)


def _interval(row: dict[str, str], column: str) -> tuple[float, float]:
    """The range a published number was rounded from, judged by its decimals."""
    published = row[column]
    decimals = max(len(published.partition(".")[2]), MIN_DECIMALS[column])
    half_unit = 0.5 * 10**-decimals
    value = float(published)
    return value - half_unit, value + half_unit


def _agrees(row: dict[str, str], column: str, expected: tuple[float, float]) -> bool:
    """Whether a published number fits an expected range, give or take conversion."""
    low, high = _interval(row, column)
    return (
        low <= expected[1] * (1 + CONVERSION_SLACK)
        and expected[0] * (1 - CONVERSION_SLACK) <= high
    )


def _flow_from_lpm(row: dict[str, str]) -> tuple[float, float]:
    """Flow in m³/h as the l/min column states it."""
    lpm_lo, lpm_hi = _interval(row, "flow_lpm")
    return lpm_lo * M3H_PER_LPM, lpm_hi * M3H_PER_LPM


def _key(row: dict[str, str]) -> tuple[str, str, str]:
    """A published row: a nozzle at one arc and pressure."""
    return row["sku"], row["arc_deg"], row["pressure_bar"]


@pytest.fixture(scope="module")
def nozzles() -> list[dict[str, str]]:
    return _read("nozzles.csv")[1]


@pytest.fixture(scope="module")
def families() -> dict[str, dict[str, str]]:
    return {row["family"]: row for row in _read("families.csv")[1]}


class TestHunterFiles:
    @pytest.mark.parametrize(
        ("name", "columns"),
        [
            ("nozzles.csv", NOZZLE_COLUMNS),
            ("families.csv", FAMILY_COLUMNS),
        ],
    )
    def test_has_the_required_columns(self, name: str, columns: list[str]) -> None:
        header, rows = _read(name)

        assert header == columns
        assert rows

    def test_every_nozzle_belongs_to_a_known_family(
        self,
        nozzles: list[dict[str, str]],
        families: dict[str, dict[str, str]],
    ) -> None:
        unknown = {row["family"] for row in nozzles} - families.keys()

        assert unknown == set()

    def test_each_row_is_published_once(
        self, nozzles: list[dict[str, str]]
    ) -> None:
        keys = [_key(row) for row in nozzles]

        assert len(keys) == len(set(keys))

class TestHunterNozzleConsistency:
    def test_measured_arc_lies_in_the_nozzle_arc_range(
        self, nozzles: list[dict[str, str]]
    ) -> None:
        outside = [
            _key(row)
            for row in nozzles
            if not int(row["arc_min_deg"]) <= int(row["arc_deg"]) <= int(row["arc_max_deg"])
        ]

        assert outside == []

    def test_cubic_metres_and_litres_per_minute_agree(
        self, nozzles: list[dict[str, str]]
    ) -> None:
        disagree = set()
        for row in nozzles:
            if not _agrees(row, "flow_m3h", _flow_from_lpm(row)):
                disagree.add(_key(row))

        assert disagree == FLOW_UNITS_DISAGREE

    def test_square_precipitation_matches_flow_arc_and_throw(
        self, nozzles: list[dict[str, str]]
    ) -> None:
        # Head-to-head on a square grid, each r × r cell receives one full circle's flow.
        # Where the two flow units disagree, either may be the one the rate came from.
        off = set()
        for row in nozzles:
            if not row["precip_square_mmh"]:
                continue
            radius_lo, radius_hi = _interval(row, "radius_m")
            full_circle = 360 / int(row["arc_deg"])
            if not any(
                _agrees(
                    row,
                    "precip_square_mmh",
                    (
                        1000 * flow_lo * full_circle / radius_hi**2,
                        1000 * flow_hi * full_circle / radius_lo**2,
                    ),
                )
                for flow_lo, flow_hi in (_interval(row, "flow_m3h"), _flow_from_lpm(row))
            ):
                off.add(_key(row))

        assert off == SQUARE_PRECIP_OFF
