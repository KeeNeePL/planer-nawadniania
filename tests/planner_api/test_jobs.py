"""Solve jobs: one at a time, in a worker process, each ending with the planner's one layout."""

from __future__ import annotations

import time
from collections.abc import Callable

import pytest
from shapely.geometry import box

from planner_api.jobs import JobNotFoundError, JobSnapshot, SolveJobs, SolveRunningError
from planner_api.layout import Layout
from planner_api.supply import known_supply
from sprinkler_placement.garden import Garden
from tests.planner_api import runners

_GARDEN = Garden(parcel=box(0, 0, 8, 6))
_SUPPLY = known_supply(35, 2.5)


def _start(jobs: SolveJobs, kept: list[Layout] | None = None) -> JobSnapshot:
    return jobs.start("p1", _GARDEN, _SUPPLY, (kept if kept is not None else []).append)


def _wait_to_end(jobs: SolveJobs, job_id: str, seconds: float = 30) -> JobSnapshot:
    deadline = time.monotonic() + seconds
    while time.monotonic() < deadline:
        snapshot = jobs.get(job_id)
        if snapshot.state != "running":
            return snapshot
        time.sleep(0.05)
    raise AssertionError(f"the job did not end: {jobs.get(job_id)}")


def _run_to_the_end(runner: Callable[..., Layout | None], kept: list[Layout] | None = None) -> JobSnapshot:
    jobs = SolveJobs(runner=runner)
    return _wait_to_end(jobs, _start(jobs, kept).id)


def test_one_job_runs_at_a_time_and_an_abandoned_one_keeps_nothing(jobs: SolveJobs) -> None:
    kept: list[Layout] = []
    job = _start(jobs, kept)

    assert (job.state, job.plan_id, job.best) == ("running", "p1", None)
    with pytest.raises(SolveRunningError):
        _start(jobs)
    with pytest.raises(JobNotFoundError):
        jobs.get("nope")

    assert jobs.cancel(job.id).state == "cancelled"
    assert not jobs._jobs[job.id].process.is_alive()
    assert (jobs.get(job.id).best, kept) == (None, [])
    assert _start(jobs).state == "running"


def test_a_job_ends_finished_with_the_one_layout_kept_and_cancelling_it_then_changes_nothing() -> None:
    kept: list[Layout] = []
    jobs = SolveJobs(runner=runners.layout_now)

    done = _wait_to_end(jobs, _start(jobs, kept).id)

    assert (done.state, done.error, done.best) == ("finished", None, runners.SECOND)
    assert kept == [runners.SECOND]
    assert jobs.cancel(done.id).state == "finished"


@pytest.mark.parametrize(
    ("runner", "code"),
    [
        (runners.end_without_a_layout, "no_layout"),
        (runners.fail, "planner_failed"),
        (runners.refuse_the_supply, "supply_flow_too_low"),
        (runners.die_without_a_word, "planner_failed"),
    ],
)
def test_a_run_that_goes_wrong_fails_the_job_with_the_reason_and_keeps_nothing(
    runner: Callable[..., Layout | None], code: str
) -> None:
    kept: list[Layout] = []

    done = _run_to_the_end(runner, kept)

    assert (done.state, done.error) == ("failed", code)
    assert kept == []


def test_a_word_from_the_worker_the_server_does_not_know_fails_the_job(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr("planner_api.jobs._work", runners.speak_nonsense)
    kept: list[Layout] = []

    done = _run_to_the_end(runners.layout_now, kept)

    assert (done.state, done.error, kept) == ("failed", "planner_failed", [])


def test_a_layout_that_cannot_be_kept_fails_the_job() -> None:
    def cannot_keep(layout: Layout) -> None:
        raise OSError("disk full")

    jobs = SolveJobs(runner=runners.layout_now)

    failed = _wait_to_end(jobs, jobs.start("p1", _GARDEN, _SUPPLY, cannot_keep).id)

    assert (failed.state, failed.error) == ("failed", "not_kept")
