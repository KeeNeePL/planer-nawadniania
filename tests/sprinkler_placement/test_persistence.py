import json

import pytest
from shapely.geometry import Polygon, box

from sprinkler_placement.domain import Point
from sprinkler_placement.garden import Garden, Obstacle, ObstacleCategory
from sprinkler_placement.persistence import (
    GardenFormatError,
    garden_from_json,
    garden_to_json,
)

# EPSG:2180 survey coordinates, with a courtyard cut out of the parcel.
PARCEL = Polygon(
    [(512_340.125, 301_120.5), (512_365.0, 301_120.5), (512_365.0, 301_141.75),
     (512_340.125, 301_141.75)],
    [[(512_350.0, 301_130.0), (512_352.0, 301_130.0), (512_352.0, 301_132.0),
      (512_350.0, 301_132.0)]],
)
FULL_GARDEN = Garden(
    parcel=PARCEL,
    obstacles=(
        Obstacle(
            box(512_341.0, 301_121.0, 512_343.3, 301_123.1),
            ObstacleCategory.BED,
            source_id="146501_8.0101.1/2_BUD",
        ),
        Obstacle(box(512_355.0, 301_121.0, 512_360.0, 301_125.0), ObstacleCategory.HARDSCAPE),
        Obstacle(box(512_345.0, 301_135.0, 512_349.0, 301_139.0), ObstacleCategory.BUILDING),
    ),
    source=Point(512_345.0, 301_134.9),
    trimmed_parcel=box(512_340.125, 301_120.5, 512_362.0, 301_141.75),
    crs="EPSG:2180",
    lookup_id=7,
)


class TestSavingAGarden:
    def test_a_described_garden_reloads_unchanged(self) -> None:
        assert garden_from_json(garden_to_json(FULL_GARDEN)) == FULL_GARDEN

    def test_a_garden_saved_mid_edit_reloads_with_its_crossed_shape(self) -> None:
        bowtie = Polygon([(1, 1), (3, 3), (3, 1), (1, 3)])
        garden = Garden(box(0, 0, 10, 8), (Obstacle(bowtie, ObstacleCategory.BED),))

        assert garden_from_json(garden_to_json(garden)) == garden

    @pytest.mark.parametrize(
        ("change", "message"),
        [
            (lambda stored: stored.update(version=99), "version"),
            (lambda stored: stored["obstacles"][0].update(category="pond"), "pond"),
            (lambda stored: stored.update(crs=2180), "crs"),
        ],
        ids=["unknown version", "unknown category", "mistyped crs"],
    )
    def test_refuses_a_file_that_is_not_a_garden_it_can_read(self, change, message: str) -> None:
        stored = json.loads(garden_to_json(FULL_GARDEN))
        change(stored)

        with pytest.raises(GardenFormatError, match=message):
            garden_from_json(json.dumps(stored))
