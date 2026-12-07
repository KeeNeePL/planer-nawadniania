from __future__ import annotations

from collections.abc import Iterator
from pathlib import Path

import pytest

from planner_api.jobs import SolveJobs
from planner_api.store import PlanStore
from tests.planner_api import runners


@pytest.fixture
def store(tmp_path: Path) -> PlanStore:
    return PlanStore(tmp_path / "plans")


@pytest.fixture
def jobs() -> Iterator[SolveJobs]:
    """Jobs whose worker never ends by itself, so a test sees the job running."""
    jobs = SolveJobs(runner=runners.hold)
    yield jobs
    jobs.cancel_all()
