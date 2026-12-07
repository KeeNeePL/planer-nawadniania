"""Stand-ins for the placement run, for jobs that must be quick, wrong or broken on cue.

A job runs its runner in another process, so these are importable functions, not closures.
"""

from __future__ import annotations

import os
import time

from planner_api.jobs import SolveWork
from planner_api.layout import Head, Layout
from sprinkler_placement.planner import SupplyTooWeakError
from sprinkler_placement.supply import SupplyShortfall

HOLD_SECONDS = 600
# How long the slow stand-in works before it has its layout: long enough for the garden to change meanwhile.
PAUSE_SECONDS = 1.0


def layout(heads: int, cost_pln: float, dry_area_m2: float = 0.0) -> Layout:
    return Layout(
        heads=tuple(Head(f"h{n}", 500_001.0 + n, 300_001.0, "MP1000", 0.0, 90.0, 3.5) for n in range(1, heads + 1)),
        cost_pln=cost_pln,
        dry_area_m2=dry_area_m2,
        dry_cells=tuple((500_001.25 + 0.5 * n, 300_001.25) for n in range(int(dry_area_m2 / 0.25))),
        cell_size_m=0.5,
    )


SECOND = layout(heads=3, cost_pln=34.0)


def layout_now(work: SolveWork) -> Layout | None:
    """Give the one layout at once."""
    return SECOND


def layout_after_a_pause(work: SolveWork) -> Layout | None:
    """Work for a moment, then give the one layout."""
    time.sleep(PAUSE_SECONDS)
    return SECOND


def layout_with_a_head_per_litre(work: SolveWork) -> Layout | None:
    """Give a head for each litre per minute of the supply the job was handed."""
    return layout(heads=round(work.supply.flow_lpm), cost_pln=1.0)


def hold(work: SolveWork) -> Layout | None:
    """Work for as long as the job is allowed to: until it is abandoned."""
    time.sleep(HOLD_SECONDS)
    return SECOND


def end_without_a_layout(work: SolveWork) -> Layout | None:
    return None


def fail(work: SolveWork) -> Layout | None:
    raise RuntimeError("the planner broke")


def refuse_the_supply(work: SolveWork) -> Layout | None:
    """Be told, as the planner is, that the catalog has no nozzle for the supply."""
    raise SupplyTooWeakError(SupplyShortfall("flow_too_low", needed=9.0))


def die_without_a_word(work: SolveWork) -> Layout | None:
    """Vanish, as a worker that is killed does."""
    time.sleep(0.5)
    os._exit(1)


def speak_nonsense(runner: object, work: SolveWork, outbox: object) -> None:
    """Stand in for the worker's loop and send the server a word it does not know."""
    outbox.put(("unheard-of", 1))  # type: ignore[attr-defined]
