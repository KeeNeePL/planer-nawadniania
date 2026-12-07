"""Solve jobs: placement run in a worker process while the UI polls until it ends.

One job runs at a time. The planner runs once and the job keeps the one layout it ends
with. It ends when the planner completes or the owner abandons it, and an abandoned job
keeps nothing.
"""

from __future__ import annotations

import logging
import multiprocessing
import queue
import threading
import traceback
import uuid
from collections.abc import Callable
from dataclasses import dataclass
from typing import Any, Literal

from planner_api.layout import Layout, layout_of
from planner_api.supply import Supply, refusal_code
from sprinkler_placement.catalog import DEFAULT_MANUFACTURER, SprinklerCatalog, offered
from sprinkler_placement.domain import SprinklerType
from sprinkler_placement.evaluation import evaluate
from sprinkler_placement.garden import Garden
from sprinkler_placement.planner import PlacementPlanner, SupplyTooWeakError, UnplannableGardenError
from sprinkler_placement.zoning import zone_heads

logger = logging.getLogger(__name__)

# How often the watcher looks at a job that has said nothing, and how long it waits for a worker to leave.
_WATCH_SECONDS = 0.1
_LEAVE_SECONDS = 5.0
# Ended jobs are remembered so late polls still find them, up to this many.
_REMEMBERED = 20

type JobState = Literal["running", "finished", "cancelled", "failed"]


@dataclass(frozen=True, slots=True)
class PlannerSettings:
    """How finely a job plans: the coverage raster and whose catalog."""

    cell_size_m: float = 0.5
    manufacturer: str = DEFAULT_MANUFACTURER


@dataclass(frozen=True, slots=True)
class SolveWork:
    """What the worker process is given to plan."""

    garden: Garden
    supply: Supply
    settings: PlannerSettings


# Plans a garden and returns the one layout, or ``None`` when the planner found none.
type Runner = Callable[[SolveWork], Layout | None]


def offered_sprinkler_types(settings: PlannerSettings) -> tuple[SprinklerType, ...]:
    """The sprinkler types new plans may use: those the settings' manufacturer offers."""
    return offered(SprinklerCatalog().load(settings.manufacturer))


def catalog_sprinkler_types(settings: PlannerSettings) -> tuple[SprinklerType, ...]:
    """Every sprinkler type of the settings' manufacturer, offered or not: heads of plans made earlier use them."""
    return SprinklerCatalog().load(settings.manufacturer)


def plan_with_placement(work: SolveWork) -> Layout | None:
    """Plan the garden with the placement planner, once, cut its heads into zones and judge them.

    The zones are numbered from the garden's source, which the solve route has checked is there.
    """
    settings = work.settings
    source = work.garden.source
    planner = PlacementPlanner(cell_size_m=settings.cell_size_m)
    limits = work.supply.limits()
    solution = planner.plan(work.garden, offered_sprinkler_types(settings), supply=limits)
    if not solution.has_solution:
        return None
    zones = zone_heads(solution.placements, solution.areas, limits, source)
    evaluation = evaluate(work.garden, solution.placements, settings.cell_size_m)
    return layout_of(solution, evaluation, zones, limits.zone_flow_lpm)


class SolveRunningError(Exception):
    """A job is running already; only one runs at a time."""


class JobNotFoundError(KeyError):
    """No job has this id."""


@dataclass(frozen=True, slots=True)
class JobSnapshot:
    """A job as it stood when read. ``best`` is the solve's one layout once the job finished and
    ``None`` before (the name predates one layout per solve); ``error`` names why a failed job failed."""

    id: str
    plan_id: str
    state: JobState
    best: Layout | None
    error: str | None


class _Job:
    """A job and the process working on it. Only ``SolveJobs`` touches it, under its lock."""

    def __init__(self, job_id: str, plan_id: str, keep: Callable[[Layout], None], outbox: Any, process: Any) -> None:
        self.id = job_id
        self.plan_id = plan_id
        self.keep = keep
        self.outbox = outbox
        self.process = process
        self.state: JobState = "running"
        self.best: Layout | None = None  # the solve's one layout, set when the worker delivers it
        self.error: str | None = None

    def snapshot(self) -> JobSnapshot:
        return JobSnapshot(self.id, self.plan_id, self.state, self.best, self.error)


def _work(runner: Runner, work: SolveWork, outbox: Any) -> None:
    """Run in the worker process: plan, and tell the server the layout and how it ended."""
    try:
        layout = runner(work)
    except UnplannableGardenError:
        outbox.put(("failed", "garden_blocked"))
    except SupplyTooWeakError as refused:
        outbox.put(("failed", refusal_code(refused.shortfall)))
    except Exception:  # noqa: BLE001 - whatever breaks the run ends the job, never the server
        traceback.print_exc()
        outbox.put(("failed", "planner_failed"))
    else:
        outbox.put(("done", layout))


class SolveJobs:
    """Run solve jobs one at a time, each in a process of its own.

    ``runner`` plans in the worker and must be importable by name; it is the
    placement planner unless a test puts another in its place.
    """

    def __init__(
        self,
        runner: Runner = plan_with_placement,
        settings: PlannerSettings = PlannerSettings(),
    ) -> None:
        self._runner = runner
        self._settings = settings
        self._context = multiprocessing.get_context("spawn")
        self._jobs: dict[str, _Job] = {}
        self._lock = threading.RLock()

    @property
    def settings(self) -> PlannerSettings:
        return self._settings

    def start(self, plan_id: str, garden: Garden, supply: Supply, keep: Callable[[Layout], None]) -> JobSnapshot:
        """Start planning ``garden`` on ``supply``; ``keep`` is given the layout the job ends with, if it has one.

        Raises ``SolveRunningError`` while another job runs.
        """
        with self._lock:
            if any(job.state == "running" for job in self._jobs.values()):
                raise SolveRunningError
            outbox = self._context.Queue()
            work = SolveWork(garden, supply, self._settings)
            process = self._context.Process(target=_work, args=(self._runner, work, outbox), daemon=True)
            job = _Job(uuid.uuid4().hex[:12], plan_id, keep, outbox, process)
            process.start()
            self._remember(job)
            threading.Thread(target=self._watch, args=(job,), daemon=True).start()
            return job.snapshot()

    def get(self, job_id: str) -> JobSnapshot:
        with self._lock:
            return self._job(job_id).snapshot()

    def cancel(self, job_id: str) -> JobSnapshot:
        """Abandon the job, keeping nothing; a job that ended is left as it is."""
        with self._lock:
            job = self._job(job_id)
            self._end(job, "cancelled")
            return job.snapshot()

    def cancel_all(self) -> None:
        """Abandon every running job."""
        with self._lock:
            for job in self._jobs.values():
                self._end(job, "cancelled")

    def is_running(self) -> bool:
        """Whether any job is running: plans are not edited meanwhile."""
        with self._lock:
            return any(job.state == "running" for job in self._jobs.values())

    def _job(self, job_id: str) -> _Job:
        try:
            return self._jobs[job_id]
        except KeyError:
            raise JobNotFoundError(job_id) from None

    def _remember(self, job: _Job) -> None:
        self._jobs[job.id] = job
        ended = [other.id for other in self._jobs.values() if other.state != "running"]
        for job_id in ended[: max(0, len(ended) - _REMEMBERED)]:
            del self._jobs[job_id]

    def _watch(self, job: _Job) -> None:
        """Hear the worker until the job ends."""
        while True:
            try:
                message = job.outbox.get(timeout=_WATCH_SECONDS)
            except queue.Empty:
                if job.state != "running":
                    return
                if not job.process.is_alive():
                    self._worker_left(job)
                    return
                continue
            except (EOFError, OSError, ValueError):  # the queue was closed under us by an ended job
                return
            self._hear(job, message)
            return

    def _hear(self, job: _Job, message: tuple[Any, ...]) -> None:
        """Take the worker's last word, which ends the job."""
        with self._lock:
            if job.state != "running":
                return
            match message:
                case ("failed", code):
                    self._end(job, "failed", code)
                case ("done", layout):
                    job.best = layout
                    self._end(job, "finished")
                case _:  # a word the server does not know must not leave the job running
                    logger.error("job %s: unrecognised message from the worker: %r", job.id, message)
                    self._end(job, "failed", "planner_failed")

    def _worker_left(self, job: _Job) -> None:
        """The worker is gone: it finished if its last word was so, and was lost otherwise."""
        with self._lock:
            try:
                message = job.outbox.get_nowait()
            except (queue.Empty, EOFError, OSError, ValueError):
                message = None
            if message is None:
                self._end(job, "failed", "planner_failed")
            else:
                self._hear(job, message)

    def _end(self, job: _Job, outcome: JobState, error: str | None = None) -> None:
        """End a running job: ``finished`` keeps its layout, and the worker is stopped either way."""
        if job.state != "running":
            return
        if outcome == "finished":
            if job.best is None:
                outcome, error = "failed", "no_layout"
            else:
                try:
                    job.keep(job.best)
                except Exception:  # noqa: BLE001 - a layout that cannot be kept fails the job, nothing else
                    logger.exception("could not keep the layout of job %s", job.id)
                    outcome, error = "failed", "not_kept"
        job.state, job.error = outcome, error
        job.process.terminate()
        job.process.join(_LEAVE_SECONDS)
        if job.process.is_alive():
            job.process.kill()
            job.process.join(_LEAVE_SECONDS)
        job.outbox.close()
        job.outbox.cancel_join_thread()
