"""What a plan keeps of a placement: heads with their operating point, the zones they were cut into and what is wrong."""

from __future__ import annotations

import math

from shapely.geometry import box

from planner_api.layout import (
    UNJOINED_AREAS,
    LayoutFinding,
    LayoutZone,
    head_of,
    layout_area_of,
    layout_of,
    layout_with,
    zone_findings,
    zones_of,
)
from planner_api.supply import known_supply
from sprinkler_placement.domain import (
    Area,
    Blocker,
    Configuration,
    OperatingPoint,
    Placement,
    Point,
    Solution,
    SolverStatus,
    SprinklerType,
)
from sprinkler_placement.evaluation import Evaluation, FindingKind, HeadFinding, evaluate
from sprinkler_placement.garden import Garden
from sprinkler_placement.zoning import Zone, zone_heads


def _solution() -> Solution:
    mp = SprinklerType("mp@2.8", 4.0, math.pi, 500, sku="MP1000", family="mp-rotator", pressure_bar=2.8, flow_lpm=1.25)
    pro = SprinklerType("pro@2.1", 3.0, math.tau, 800, sku="", family="pro", pressure_bar=None, flow_lpm=2.0)
    placements = (
        Placement(Configuration(mp, 0.0), Point(500_001.0, 300_001.0)),
        Placement(Configuration(mp, 0.0), Point(500_003.0, 300_001.0)),
        Placement(Configuration(pro, 0.0), Point(500_009.0, 300_001.0)),
    )
    return Solution(SolverStatus.FEASIBLE, placements)


def _evaluation(*findings: HeadFinding) -> Evaluation:
    return Evaluation(cell_size_m=0.5, lawn=(), cost=1800, findings=findings)


def test_a_layout_without_zoning_keeps_each_heads_operating_point_and_the_cost_and_has_no_zones() -> None:
    layout = layout_of(_solution(), _evaluation())

    assert [(head.family, head.pressure_bar) for head in layout.heads] == [("mp-rotator", 2.8), ("mp-rotator", 2.8), ("pro", None)]
    assert (layout.zones, layout.zone_flow_limit_lpm, layout.findings) == ((), None, ())
    assert (layout.cost_pln, layout.dry_area_m2, layout.once_area_m2) == (18.0, 0.0, 0.0)


def test_zones_name_their_heads_by_the_ids_the_layout_gives_and_a_head_in_none_is_a_finding() -> None:
    zones = (
        Zone(1, OperatingPoint("mp-rotator", 2.8), (0, 1), 0.1 + 0.2 + 1e-12, 10.0, 11.0),
        Zone(2, OperatingPoint("pro", None), (2,), 2.0, None, None),
    )

    layout = layout_of(_solution(), _evaluation(), zones, zone_flow_limit_lpm=15.0)
    unzoned = layout_of(_solution(), _evaluation(), zones[:1])

    # A zone's flow is kept to the millilitre.
    assert layout.zones == (
        LayoutZone(1, ("h1", "h2"), "mp-rotator", 2.8, 0.3, 10.0, 11.0),
        LayoutZone(2, ("h3",), "pro", None, 2.0, None, None),
    )
    assert layout.zone_flow_limit_lpm == 15.0
    assert unzoned.findings == (LayoutFinding("h3", "no_zone"),)


def test_findings_name_heads_by_the_ids_the_layout_gives() -> None:
    evaluation = _evaluation(
        HeadFinding(0, FindingKind.CROWDED, other=1),
        HeadFinding(2, FindingKind.WETS_BLOCKER, blockers=(Blocker.PARCEL_EDGE, Blocker.BED)),
    )

    assert layout_of(_solution(), evaluation).findings == (
        LayoutFinding("h1", "crowded", other_head_id="h2"),
        LayoutFinding("h3", "wets_blocker", blockers=("parcel_edge", "bed")),
    )


def test_a_head_exactly_on_a_seam_is_judged_after_the_layout_rounds_it() -> None:
    # Coordinates of a real parcel, which a rounding to the millimetre moves. The head stands on the seam of an area of
    # another operating point and one of its own, so zoning and the stored layout must settle it into the same area.
    x0, y0 = 512_345.1234567, 301_234.7654321
    spray = SprinklerType("s", 3.0, math.tau, 100, family="a", pressure_bar=2.0, flow_lpm=1.0, precip_square_mmh=10.0)
    rotor = SprinklerType("r", 3.0, math.tau, 100, family="b", pressure_bar=2.0, flow_lpm=1.0, precip_square_mmh=10.0)
    seam = x0 + 10.0004
    areas = [
        Area(box(x0, y0, seam, y0 + 4), 1, OperatingPoint("a", 2.0)),
        Area(box(seam, y0, x0 + 20, y0 + 4), 1, OperatingPoint("b", 2.0)),
        Area(box(x0 + 20.5, y0, x0 + 30, y0 + 4), 1, OperatingPoint("b", 2.0)),
    ]
    placements = [
        Placement(Configuration(rotor, 0.0), Point(seam, y0 + 2.00049)),
        Placement(Configuration(rotor, 0.0), Point(x0 + 15.0003, y0 + 2.0)),
        Placement(Configuration(spray, 0.0), Point(x0 + 5.0003, y0 + 2.0)),
    ]
    supply = known_supply(60, 3.0)
    zones = zone_heads(placements, areas, supply.limits(), Point(x0, y0))
    ids = ["h1", "h2", "h3"]
    layout = layout_with(
        [head_of(i, p) for i, p in zip(ids, placements, strict=True)],
        evaluate(Garden(box(x0, y0, x0 + 30, y0 + 4), ()), placements, 1.0),
        zones_of(zones, ids),
        supply.limits().zone_flow_lpm,
        [layout_area_of(area) for area in areas],
    )

    assert [finding for finding in zone_findings(layout) if finding.kind == UNJOINED_AREAS] == []
