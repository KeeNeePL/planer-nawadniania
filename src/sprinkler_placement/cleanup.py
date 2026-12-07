"""The clean-up pass: remove heads one at a time while every rule the layout meets still holds.

A layout is judged on what validation reports (``SolutionValidator``): lawn cells left dry,
cells below their overlap target, and heads with no head-to-head partner. A head may go if
afterwards no lawn cell has fewer streams than it has now, unless it keeps its target with
a stream to spare, and no head that has a partner loses its last one. Taking a head away
cannot break minimum separation or stream legality of the others, so neither is checked.
"""

from __future__ import annotations

from collections import Counter
from collections.abc import Sequence
from dataclasses import dataclass

import numpy as np
from numpy.typing import NDArray
from scipy.spatial import cKDTree

from sprinkler_placement.domain import CoveragePolicy, Point, StopSignal

# A cell this many streams above its target after a head goes is still "near" the target.
_NEAR_TARGET_SPARE = 1
# Pairs are looked for this much beyond the longest head-to-head reach, and then judged exactly.
_REACH_SLACK_M = 1e-6


@dataclass(frozen=True, slots=True)
class StandingHead:
    """One head as the pass sees it: where it stands, how far it throws and what it waters.

    ``reached`` are the indices of the lawn cells its stream reaches; ``region`` is the
    connected piece of lawn it stands on. A head that is not ``removable`` still waters,
    and still partners the heads next to it.
    """

    point: Point
    throw_m: float
    region: int
    reached: NDArray[np.int64]
    removable: bool = True


def redundant_heads(
    heads: Sequence[StandingHead],
    overlap_targets: NDArray[np.int64],
    policy: CoveragePolicy,
    stop: StopSignal | None = None,
) -> tuple[int, ...]:
    """Return the indices of the heads to remove, in the order they go.

    Each step removes the head whose loss costs the fewest streams on cells that would be
    left at or just above their target, then the smaller throw, then the one further left
    and lower. The order depends on the heads, not on the order they are given in. ``stop``
    ends the pass early; whatever was removed by then is a valid result.
    """
    cleanup = _Cleanup(heads, overlap_targets, policy)
    removed: list[int] = []
    while not (stop is not None and stop.is_set()):
        head = cleanup.next_removal()
        if head is None:
            break
        cleanup.remove(head)
        removed.append(head)
    return tuple(removed)


class _Cleanup:
    def __init__(
        self,
        heads: Sequence[StandingHead],
        overlap_targets: NDArray[np.int64],
        policy: CoveragePolicy,
    ) -> None:
        self._heads = heads
        # A cell needs its target, and at least one stream even when the target is zero.
        self._required = np.maximum(overlap_targets, 1)
        self._targets = overlap_targets
        self._streams = np.zeros(overlap_targets.shape[0], dtype=np.int64)
        for head in heads:
            self._streams[head.reached] += 1
        self._alive = [True] * len(heads)
        # Streams only fall, so a head that a cell needs now is needed for good.
        self._must_keep = [not head.removable for head in heads]
        self._partners = self._partner_lists(heads, policy)
        self._partner_counts = [len(partners) for partners in self._partners]
        self._region_sizes = Counter(head.region for head in heads)

    @staticmethod
    def _partner_lists(
        heads: Sequence[StandingHead], policy: CoveragePolicy
    ) -> list[list[int]]:
        """For each head, the heads of its region within head-to-head reach of it.

        Without a head-to-head rule nobody needs a partner, so nobody has one to lose.
        """
        partners: list[list[int]] = [[] for _ in heads]
        reach = policy.head_to_head_reach_m(max((head.throw_m for head in heads), default=0.0))
        if reach is None or len(heads) < 2:
            return partners
        tree = cKDTree([(head.point.x, head.point.y) for head in heads])
        for first, second in sorted(tree.query_pairs(reach + _REACH_SLACK_M)):
            if heads[first].region == heads[second].region and policy.heads_top_each_other_up(
                heads[first].point.distance_to(heads[second].point),
                heads[first].throw_m,
                heads[second].throw_m,
            ):
                partners[first].append(second)
                partners[second].append(first)
        return partners

    def next_removal(self) -> int | None:
        best: tuple[tuple[float, ...], int] | None = None
        for index, head in enumerate(self._heads):
            if not self._alive[index] or self._must_keep[index]:
                continue
            if not self._keeps_the_water(head):
                self._must_keep[index] = True
                continue
            if not self._keeps_the_partners(index):
                continue
            key = (
                self._streams_near_target(head),
                head.throw_m,
                head.point.x,
                head.point.y,
                index,
            )
            if best is None or key < best[0]:
                best = (key, index)
        return None if best is None else best[1]

    def remove(self, index: int) -> None:
        head = self._heads[index]
        self._alive[index] = False
        self._streams[head.reached] -= 1
        self._region_sizes[head.region] -= 1
        for partner in self._partners[index]:
            self._partner_counts[partner] -= 1

    def _keeps_the_water(self, head: StandingHead) -> bool:
        """Whether every cell it reaches keeps its target, or its one stream, without it."""
        return bool(
            (self._streams[head.reached] - 1 >= self._required[head.reached]).all()
        )

    def _keeps_the_partners(self, index: int) -> bool:
        """Whether no head that has a partner is left with none.

        A head alone in its region needs none, so a region down to one head asks nothing.
        """
        if self._region_sizes[self._heads[index].region] <= 2:
            return True
        return all(
            self._partner_counts[partner] >= 2
            for partner in self._partners[index]
            if self._alive[partner]
        )

    def _streams_near_target(self, head: StandingHead) -> float:
        """How many cells it reaches would be left at or just above their target."""
        after = self._streams[head.reached] - 1
        near = after <= self._targets[head.reached] + _NEAR_TARGET_SPARE
        return float(near.sum())
