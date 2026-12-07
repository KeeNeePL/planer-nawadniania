"""Independent check of a placement against the policy it was solved under."""

from __future__ import annotations

from collections import Counter
from dataclasses import dataclass

import numpy as np
from numpy.typing import NDArray

from sprinkler_placement.domain import Blocker, CoveragePolicy, Placement
from sprinkler_placement.geometry import SectorGeometry
from sprinkler_placement.grid import GardenGrid
from sprinkler_placement.lawn_pieces import LawnPieces
from sprinkler_placement.legality import StreamLegality


@dataclass(frozen=True, slots=True)
class ValidationReport:
    """What a set of placements does to the garden, recomputed from geometry.

    Hard violations make a plan invalid: water beyond the true lawn, whether
    on an obstacle or past the parcel, or two heads closer than minimum
    separation (heads on one spot included). The rest are rungs of the relaxation
    ladder a plan may give up.
    Lawn arrays follow the raster's row-major lawn order.
    """

    streams: NDArray[np.int32]
    wetted_blockers: tuple[Blocker, ...]
    crowded_pairs: tuple[tuple[int, int], ...]
    abandoned_cells: tuple[int, ...]
    underserved_cells: tuple[int, ...]
    unpartnered_heads: tuple[int, ...]

    @property
    def is_valid(self) -> bool:
        """Whether every rule that may never be relaxed holds."""
        return not (
            self.wetted_blockers or self.crowded_pairs
        )


class SolutionValidator:
    """Recompute every rule directly from placements and raster geometry."""

    def validate(
        self,
        placements: tuple[Placement, ...],
        grid: GardenGrid,
        lawn: LawnPieces,
        legality: StreamLegality,
        policy: CoveragePolicy,
        overlap_targets: NDArray[np.int64],
    ) -> ValidationReport:
        """Check centre-point coverage, legality and both spacing rules."""
        lawn_x, lawn_y = grid.lawn_centres()

        streams = np.zeros(lawn_x.size, dtype=np.int32)
        wetted: set[Blocker] = set()
        for placement in placements:
            orientation = np.array([placement.orientation_rad])
            sprinkler = placement.configuration.sprinkler_type
            streams += SectorGeometry.covered_coordinates_mask(
                placement.point, sprinkler, orientation, lawn_x, lawn_y
            )[0]
            wetted.update(
                legality.judge(placement.point, sprinkler, orientation).wetted_blockers()
            )

        return ValidationReport(
            streams=streams,
            wetted_blockers=tuple(sorted(wetted, key=int)),
            crowded_pairs=self._crowded_pairs(placements, policy),
            abandoned_cells=_indices(streams == 0),
            underserved_cells=_indices((streams > 0) & (streams < overlap_targets)),
            unpartnered_heads=self._unpartnered_heads(placements, lawn, policy),
        )

    @staticmethod
    def _crowded_pairs(
        placements: tuple[Placement, ...], policy: CoveragePolicy
    ) -> tuple[tuple[int, int], ...]:
        """Return placement-index pairs closer than minimum separation."""
        return tuple(
            (first, second)
            for first in range(len(placements))
            for second in range(first + 1, len(placements))
            if policy.heads_are_too_close(
                placements[first].point.distance_to(placements[second].point),
                placements[first].throw_m,
                placements[second].throw_m,
            )
        )

    @staticmethod
    def _unpartnered_heads(
        placements: tuple[Placement, ...], lawn: LawnPieces, policy: CoveragePolicy
    ) -> tuple[int, ...]:
        """Return heads with no head-to-head partner that are not alone in their region."""
        if policy.head_to_head_factor is None:
            return ()
        regions = [lawn.region_at(placement.point) for placement in placements]
        heads_per_region = Counter(regions)
        unpartnered: list[int] = []
        for index, placement in enumerate(placements):
            if heads_per_region[regions[index]] <= 1:
                continue
            if not any(
                other != index
                and regions[other] == regions[index]
                and policy.heads_top_each_other_up(
                    placement.point.distance_to(partner.point),
                    placement.throw_m,
                    partner.throw_m,
                )
                for other, partner in enumerate(placements)
            ):
                unpartnered.append(index)
        return tuple(unpartnered)


def _indices(mask: NDArray[np.bool_]) -> tuple[int, ...]:
    return tuple(int(index) for index in np.flatnonzero(mask))
