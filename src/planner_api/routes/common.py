"""What the route modules share: the plan store, and answering with an error the UI can word."""

from __future__ import annotations

import threading
from collections.abc import Mapping, Sequence
from typing import Annotated

from fastapi import Depends, HTTPException, Request, status

from planner_api.jobs import SolveJobs
from planner_api.store import PlanNotFoundError, PlanStore, PlanUnreadableError, StoredPlan
from sprinkler_placement.domain import SprinklerType
from sprinkler_placement.price_table import PriceEntry

# Saving a plan's change, or a stage's result, checks what is stored and writes, which must not
# interleave with another change to the same plan.
SAVE = threading.Lock()


def _store(request: Request) -> PlanStore:
    store: PlanStore = request.app.state.store
    return store


Store = Annotated[PlanStore, Depends(_store)]


def _sprinkler_types(request: Request) -> Sequence[SprinklerType]:
    types: Sequence[SprinklerType] = request.app.state.sprinkler_types
    return types


# The sprinkler types new plans may use, for judging whether a supply can run any of them.
SprinklerTypes = Annotated[Sequence[SprinklerType], Depends(_sprinkler_types)]


def _prices(request: Request) -> Mapping[str, PriceEntry]:
    prices: Mapping[str, PriceEntry] = request.app.state.prices
    return prices


# What the shop charges for each nozzle SKU, as the price table says, for the shopping list.
Prices = Annotated[Mapping[str, PriceEntry], Depends(_prices)]


def _jobs(request: Request) -> SolveJobs:
    jobs: SolveJobs = request.app.state.jobs
    return jobs


Jobs = Annotated[SolveJobs, Depends(_jobs)]


def get_plan(store: PlanStore, plan_id: str) -> StoredPlan:
    try:
        return store.get(plan_id)
    except PlanNotFoundError:
        raise api_error(status.HTTP_404_NOT_FOUND, "plan_not_found") from None
    except PlanUnreadableError:
        raise api_error(status.HTTP_500_INTERNAL_SERVER_ERROR, "plan_unreadable") from None


def api_error(status_code: int, code: str) -> HTTPException:
    return HTTPException(status_code, detail={"code": code})
