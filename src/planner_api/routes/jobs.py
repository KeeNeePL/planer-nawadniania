"""Solve jobs: start one for a plan, poll until it ends with the plan's layout, or abandon it."""

from __future__ import annotations

from dataclasses import replace
from datetime import UTC, datetime

from fastapi import APIRouter, HTTPException, Response, status

from planner_api.jobs import JobNotFoundError, SolveRunningError
from planner_api.layout import Layout
from planner_api.routes.common import SAVE, Jobs, SprinklerTypes, Store, api_error, get_plan
from planner_api.schemas import SolveJob, solve_job_view
from planner_api.store import StoredLayers, StoredPlan
from planner_api.supply import refusal_code
from sprinkler_placement.persistence import garden_to_json

router = APIRouter(prefix="/api")


@router.post("/plans/{plan_id}/solve", status_code=status.HTTP_201_CREATED)
def start_solve(plan_id: str, store: Store, jobs: Jobs, sprinkler_types: SprinklerTypes) -> SolveJob:
    """Start planning a plan's garden; the layout the job ends with is kept in the plan.

    Refused while the plan lacks its source, its supply or a garden that can be planned, when
    no sprinkler type of the catalog runs on its supply, and while any job runs: only one runs
    at a time.
    """
    plan = get_plan(store, plan_id)
    if plan.stages.buildings == "pending":
        raise api_error(status.HTTP_409_CONFLICT, "buildings_pending")
    if plan.garden.source is None:
        raise _refused("source_missing")
    if plan.garden.blocking_issues():
        raise _refused("garden_blocked")
    supply = plan.supply
    if supply is None:
        raise _refused("supply_missing")
    shortfall = supply.limits().shortfall(sprinkler_types)
    if shortfall is not None:
        raise _refused(refusal_code(shortfall))
    solved_for = _basis(plan)

    def keep(layout: Layout) -> None:
        # What was solved for may have changed while the job ran; the layout is then stale from the start.
        with SAVE:
            current = get_plan(store, plan_id)
            layers = StoredLayers(layout, stale=_basis(current) != solved_for)
            store.save(replace(current, layers=layers, updated_at=datetime.now(UTC)))

    try:
        return solve_job_view(jobs.start(plan_id, plan.garden, supply, keep))
    except SolveRunningError:
        raise api_error(status.HTTP_409_CONFLICT, "solve_running") from None


@router.get("/jobs/{job_id}")
def read_job(job_id: str, jobs: Jobs) -> SolveJob:
    try:
        return solve_job_view(jobs.get(job_id))
    except JobNotFoundError:
        raise _not_found() from None


@router.delete("/jobs/{job_id}", status_code=status.HTTP_204_NO_CONTENT)
def cancel_job(job_id: str, jobs: Jobs) -> Response:
    """Abandon the job; the plan keeps the layout it had before. A job that ended is left as it is."""
    try:
        jobs.cancel(job_id)
    except JobNotFoundError:
        raise _not_found() from None
    return Response(status_code=status.HTTP_204_NO_CONTENT)


def _refused(code: str) -> HTTPException:
    return api_error(status.HTTP_422_UNPROCESSABLE_CONTENT, code)


def _basis(plan: StoredPlan) -> tuple[str, object]:
    """What a layout is solved for: the garden and the supply."""
    return garden_to_json(plan.garden), plan.supply


def _not_found():
    return api_error(status.HTTP_404_NOT_FOUND, "job_not_found")
