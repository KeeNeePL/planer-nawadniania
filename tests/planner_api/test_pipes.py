"""What a plan's pipes take to build: the length and the fittings of each zone's pipe, for the shopping list."""

from __future__ import annotations

from planner_api.pipes import PipeNetwork, Pipes, summarise
from sprinkler_placement.routing import Fittings
from tests.planner_api.canned import GARDEN, ORIGIN_X, ORIGIN_Y, head, layers_of


def _nodes(*points: tuple[float, float]) -> tuple[tuple[float, float], ...]:
    return tuple((ORIGIN_X + x, ORIGIN_Y + y) for x, y in points)


def _summary(network: PipeNetwork):
    layers = layers_of([head(3, 3), head(6, 3), head(9, 3)])
    return summarise(GARDEN, layers.layout, Pipes((network,)))


def test_a_zone_is_the_length_of_its_segments() -> None:
    network = PipeNetwork(1, _nodes((1, 1), (1, 3), (3, 3), (6, 3), (9, 3)), ((0, 1), (1, 2), (2, 3), (3, 4)))

    (summary,) = _summary(network)

    assert (summary.zone_number, summary.length_m) == (1, 2 + 2 + 3 + 3)


def test_a_fork_is_a_tee_a_sharp_turn_an_elbow_a_gentle_one_the_pipe_bent_and_each_head_a_connector() -> None:
    # A lead from the source to (1, 2), a trench along to (5, 2) and up to (5, 3), where it forks to two heads.
    sharp = PipeNetwork(1, _nodes((1, 1), (1, 2), (5, 2), (5, 3), (6, 3), (3, 3)), ((0, 1), (1, 2), (2, 3), (3, 4), (3, 5)))
    # The same, but the trench turns up by 45 degrees at (4, 2) instead of by 90 at (5, 2).
    gentle = PipeNetwork(1, _nodes((1, 1), (1, 2), (4, 2), (5, 3), (6, 3), (3, 3)), ((0, 1), (1, 2), (2, 3), (3, 4), (3, 5)))

    assert _summary(sharp)[0].fittings == Fittings(tees=1, elbows=1, connectors=3)
    assert _summary(gentle)[0].fittings == Fittings(tees=1, elbows=0, connectors=3)


def test_a_zone_with_no_pipe_needs_nothing_but_its_connectors_and_a_zone_the_plan_no_longer_has_is_left_out() -> None:
    (summary,) = _summary(PipeNetwork(1, (), ()))

    assert (summary.length_m, summary.fittings) == (0.0, Fittings(connectors=3))
    assert _summary(PipeNetwork(7, (), ())) == ()
