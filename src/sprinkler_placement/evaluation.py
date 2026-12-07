"""Judge a set of heads on a garden, however they came to be there.

Placement validates the layouts it builds; the owner who moves a head by hand is owed the same
verdict. ``evaluate`` recomputes it from geometry alone, with the validator placement uses: the
streams each lawn cell gets, the lawn left dry and watered by one stream only, the hardware cost,
and per head the rules it breaks. Nothing here blocks anything; a finding is a word to
the owner, not a refusal.
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass, replace
from enum import Enum

import numpy as np
from shapely.geometry import Polygon
from shapely.geometry.base import BaseGeometry

from sprinkler_placement.domain import (
    SETTING_OUT_SLACK_M,
    Blocker,
    CoveragePolicy,
    Placement,
    Point,
    WateredCell,
)
from sprinkler_placement.garden import Garden
from sprinkler_placement.legality import StreamLegality
from sprinkler_placement.surface import STRAIGHTENING_TOLERANCE_M, Surface
from sprinkler_placement.validation import SolutionValidator


# A head is judged to this slack, in metres. A plan keeps positions to the millimetre and angles to a tenth
# of a degree, which moves the end of a 6 m stream by up to 5 mm and a head standing on the outline off it, and an
# owner cannot set a head out to better than a centimetre or two: a rule missed by less than this is kept.
# Placement itself allows none.
EVALUATION_SLACK_M = SETTING_OUT_SLACK_M


class FindingKind(str, Enum):
    """A rule one head breaks."""

    NO_PARTNER = "no_partner"
    CROWDED = "crowded"
    WETS_BLOCKER = "wets_blocker"


@dataclass(frozen=True, slots=True)
class HeadFinding:
    """A rule the head at index ``head`` breaks.

    ``other`` is the head it stands too close to, for ``CROWDED``; the pair is named from each
    side. ``blockers`` are the shapes its stream crosses, for ``WETS_BLOCKER``, firmest first.
    """

    head: int
    kind: FindingKind
    other: int | None = None
    blockers: tuple[Blocker, ...] = ()


@dataclass(frozen=True, slots=True)
class Evaluation:
    """What a set of heads does to a garden.

    ``lawn`` lists every lawn cell of the raster with the streams that reach it, in world
    coordinates. ``cost`` is in grosze. ``findings`` run head by head, in the order of the heads.
    ``beyond_outline_area_m2`` is the area the heads water beyond the lawn's outline by the corner
    allowance: the legal overspray of a corner head whose nozzle opens wider than
    its corner.
    """

    cell_size_m: float
    lawn: tuple[WateredCell, ...]
    cost: int
    findings: tuple[HeadFinding, ...]
    beyond_outline_area_m2: float = 0.0

    @property
    def dry_cells(self) -> tuple[WateredCell, ...]:
        """The lawn cells no head waters."""
        return tuple(cell for cell in self.lawn if cell.streams == 0)

    @property
    def once_cells(self) -> tuple[WateredCell, ...]:
        """The lawn cells exactly one head waters."""
        return tuple(cell for cell in self.lawn if cell.streams == 1)

    @property
    def dry_area_m2(self) -> float:
        return len(self.dry_cells) * self.cell_size_m**2

    @property
    def once_area_m2(self) -> float:
        return len(self.once_cells) * self.cell_size_m**2


def evaluate(
    garden: Garden,
    heads: Sequence[Placement],
    cell_size_m: float = 0.5,
    policy: CoveragePolicy = CoveragePolicy(),
) -> Evaluation:
    """Judge ``heads``, placed in the garden's own plane, against ``garden`` under ``policy``.

    Coverage is judged on a raster of ``cell_size_m``, a stream's legality against the true lawn
    outline, as placement does. Heads at the same spot are crowded, since they are closer than
    minimum separation. A spacing rule missed, or an outline crossed, by less than
    ``EVALUATION_SLACK_M`` is kept, so that heads stored rounded are not blamed for the rounding: the
    lawn is judged grown by that much.
    """
    policy = replace(policy, slack_m=max(policy.slack_m, EVALUATION_SLACK_M))
    surface = Surface.of(garden, cell_size_m, policy)
    surface = replace(surface, legality=_forgiving_legality(garden, surface))
    local = tuple(
        Placement(
            head.configuration,
            Point(head.point.x - surface.minimum_x, head.point.y - surface.minimum_y),
        )
        for head in heads
    )
    report = SolutionValidator().validate(
        local, surface.grid, surface.lawn, surface.legality, policy, surface.overlap_targets
    )
    lawn_x, lawn_y = surface.grid.lawn_centres()
    return Evaluation(
        cell_size_m=cell_size_m,
        lawn=tuple(
            WateredCell(
                Point(float(x) + surface.minimum_x, float(y) + surface.minimum_y),
                int(streams),
                int(target),
            )
            for x, y, streams, target in zip(
                lawn_x, lawn_y, report.streams, surface.overlap_targets, strict=True
            )
        ),
        cost=sum(head.configuration.sprinkler_type.cost for head in heads),
        findings=_findings(local, report.unpartnered_heads, report.crowded_pairs, surface),
        beyond_outline_area_m2=sum(
            surface.legality.beyond_outline_m2(
                head.point, head.configuration.sprinkler_type, head.orientation_rad
            )
            for head in local
        ),
    )


def _findings(
    heads: Sequence[Placement],
    unpartnered: Sequence[int],
    crowded: Sequence[tuple[int, int]],
    surface: Surface,
) -> tuple[HeadFinding, ...]:
    """Collect the findings head by head: no partner, then crowded, then the blockers its stream crosses."""
    findings: list[HeadFinding] = []
    for index, head in enumerate(heads):
        if index in unpartnered:
            findings.append(HeadFinding(index, FindingKind.NO_PARTNER))
        findings.extend(
            HeadFinding(index, FindingKind.CROWDED, other=second if first == index else first)
            for first, second in crowded
            if index in (first, second)
        )
        verdict = surface.legality.judge(
            head.point, head.configuration.sprinkler_type, np.array([head.orientation_rad])
        )
        blockers = tuple(sorted(verdict.wetted_blockers(), key=int))
        if blockers:
            findings.append(HeadFinding(index, FindingKind.WETS_BLOCKER, blockers=blockers))
    return tuple(findings)


def _forgiving_legality(garden: Garden, surface: Surface) -> StreamLegality:
    """Judge streams against the garden's lawn grown by the slack, in the frame of ``surface``, whose raster stays as it is."""
    grown = _forgiving(garden).translated(-surface.minimum_x, -surface.minimum_y).straightened(STRAIGHTENING_TOLERANCE_M)
    return StreamLegality(grown, corners_from=surface.legality)


def _grown(area: BaseGeometry) -> BaseGeometry:
    return area.buffer(EVALUATION_SLACK_M, join_style="mitre")


def _forgiving(garden: Garden) -> Garden:
    """Return the garden with its lawn grown by the slack: the parcel and the trimmed parcel out, every obstacle in.

    A head standing a millimetre outside the lawn only because its position was rounded must not be blamed
    for every stream it throws.
    """
    obstacles = []
    for obstacle in garden.obstacles:
        shrunk = obstacle.outline.buffer(-EVALUATION_SLACK_M, join_style="mitre")
        obstacles.append(replace(obstacle, outline=shrunk) if isinstance(shrunk, Polygon) and not shrunk.is_empty else obstacle)
    return replace(
        garden,
        parcel=_grown(garden.parcel),
        obstacles=tuple(obstacles),
        trimmed_parcel=None if garden.trimmed_parcel is None else _grown(garden.trimmed_parcel),
    )
