"""The clean-up pass removes heads no rule needs, judged on streams and partners alone."""

import numpy as np

from sprinkler_placement.cleanup import StandingHead, redundant_heads
from sprinkler_placement.domain import CoveragePolicy, Point

POLICY = CoveragePolicy()
# Far enough apart that two heads of a row are never head-to-head partners.
APART = 10.0
# Close enough that they are.
NEAR = 3.0


class _Stopped:
    def is_set(self) -> bool:
        return True


class _StopsAfter:
    """Reports a stop once it has been asked ``polls`` times."""

    def __init__(self, polls: int) -> None:
        self._polls = polls

    def is_set(self) -> bool:
        self._polls -= 1
        return self._polls < 0


def _head(
    x: float,
    reached: list[int],
    throw: float = 4.0,
    region: int = 1,
    removable: bool = True,
) -> StandingHead:
    return StandingHead(
        Point(x, 0.0), throw, region, np.array(reached, dtype=np.int64), removable
    )


def _targets(cells: int, target: int = 2) -> np.ndarray:
    return np.full(cells, target, dtype=np.int64)


def _holder(cell: int) -> StandingHead:
    """A head nobody may remove, in a region of its own, that adds a stream to one cell."""
    return _head(1000, [cell], region=9, removable=False)


def test_a_head_whose_cells_all_have_a_stream_to_spare_is_removed() -> None:
    heads = [_head(0, [0, 1]), _head(APART, [0, 1]), _head(2 * APART, [0, 1])]

    assert len(redundant_heads(heads, _targets(2), POLICY)) == 1


def test_a_head_that_would_leave_one_cell_a_stream_short_stays() -> None:
    heads = [_head(0, [0, 1]), _head(APART, [0, 1])]

    assert redundant_heads(heads, _targets(2), POLICY) == ()


def test_a_head_stays_while_it_holds_a_cell_already_short_of_target() -> None:
    # Cell 1 has two of three streams: losing one would make it worse, though not dry.
    heads = [_head(0, [0, 1]), _head(APART, [0, 1]), _head(2 * APART, [0])]
    targets = np.array([1, 3], dtype=np.int64)

    assert set(redundant_heads(heads, targets, POLICY)) <= {2}


def test_removal_stops_when_the_next_head_has_become_needed() -> None:
    heads = [_head(k * APART, [0]) for k in range(4)]

    assert len(redundant_heads(heads, _targets(1), POLICY)) == 2  # 4 streams, 2 needed


def test_the_head_costing_fewest_streams_near_target_goes_first() -> None:
    # Cell 0 has three streams, so removing one of its heads leaves it on its target of
    # two. Cell 1 has five: removing one of its heads leaves it well above.
    heads = [_head(k * APART, [0]) for k in range(3)] + [
        _head((3 + k) * APART, [1]) for k in range(5)
    ]

    removed = redundant_heads(heads, _targets(2), POLICY)

    assert removed[0] == 3


def test_a_head_marked_not_removable_stays() -> None:
    heads = [_head(0, [0], removable=False), _head(APART, [0]), _head(2 * APART, [0])]

    assert redundant_heads(heads, _targets(1), POLICY) == (1,)


def test_a_head_that_waters_no_cell_is_removed() -> None:
    heads = [_head(0, [0]), _head(APART, []), _head(2 * APART, [0])]

    assert redundant_heads(heads, _targets(1), POLICY) == (1,)


def test_a_head_that_would_unpartner_a_neighbour_stays() -> None:
    # Heads 0 - 1 - 2 stand 3 m apart; head 1 is the only partner of both ends. It is
    # redundant for water (the holder also reaches its cell) but not for spacing.
    heads = [_head(0, [0]), _head(NEAR, [2]), _head(2 * NEAR, [1]), _holder(2)]

    assert redundant_heads(heads, _targets(3, 1), POLICY) == ()


def test_a_head_left_alone_in_its_region_needs_no_partner() -> None:
    # Three streams on a cell that needs two: one head goes, and the one left in its region
    # stands alone, which the rule allows.
    heads = [_head(100, [0]), _head(NEAR, [0], region=2), _head(2 * NEAR, [0], region=2)]

    assert redundant_heads(heads, _targets(1), POLICY) == (1,)


def test_a_head_in_another_region_is_no_partner() -> None:
    # Head 2 stands 3 m from head 0 but on another piece of lawn, so head 1 is head 0's only
    # partner and stays. A third head in region 1 keeps head 0 from being alone in it.
    heads = [
        _head(0, [0]),
        _head(NEAR, [1]),
        _head(-NEAR, [2], region=2),
        _holder(1),
        _head(500, [], removable=False),
    ]

    assert redundant_heads(heads, _targets(3, 1), POLICY) == ()


def test_a_stopped_pass_removes_nothing_and_a_halted_one_keeps_what_it_removed() -> None:
    heads = [_head(k * APART, [0]) for k in range(6)]

    assert redundant_heads(heads, _targets(1), POLICY, _Stopped()) == ()
    assert len(redundant_heads(heads, _targets(1), POLICY, _StopsAfter(1))) == 1


def test_the_result_does_not_depend_on_the_order_the_heads_are_given_in() -> None:
    heads = [
        _head(k * NEAR, [0, 1], throw=4.0 + 0.1 * (k % 3)) for k in range(10)
    ]
    shuffled = list(reversed(heads))

    first = {heads[i].point.x for i in redundant_heads(heads, _targets(2), POLICY)}
    second = {shuffled[i].point.x for i in redundant_heads(shuffled, _targets(2), POLICY)}

    assert first == second
