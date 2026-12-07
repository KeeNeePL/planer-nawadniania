"""What is worth checking in a plan before its shopping list: the warnings of the dialog the owner meets when
accepting it.

Nothing here blocks: the owner may accept a plan however bad it is, since the model does not know about the tree
in the corner. Dry lawn is tiered at 2% and 10% of the lawn; every other rule is a flat notification, counted once
per kind (heads and pipes) or once per zone.
"""

from __future__ import annotations

from collections import Counter
from dataclasses import dataclass

from planner_api.layout import NO_ZONE, zone_findings
from planner_api.pipes import HEAD_UNCONNECTED, judge
from planner_api.schemas import pipe_finding_view, pl_number, zone_finding_view
from planner_api.store import StoredPlan

# Up to this share of the lawn left dry is not worth a warning; above it, the warning is a big one from the next.
DRY_NEGLIGIBLE_SHARE = 0.02
DRY_MUCH_SHARE = 0.10

_HEAD_RULES = (
    ("no_partner", "Zraszacze bez partnera w zasięgu rzutu"),
    ("crowded", "Zraszacze stojące za blisko innych"),
    ("wets_blocker", "Zraszacze, których strumień wychodzi poza trawnik"),
    (NO_ZONE, "Zraszacze bez sekcji"),
)


@dataclass(frozen=True, slots=True)
class PlanWarning:
    """One thing worth checking, worded as the owner reads it; ``kind`` says which rule it is."""

    kind: str
    text: str


def plan_warnings(plan: StoredPlan, lawn_area_m2: float) -> list[PlanWarning]:
    """Return what is worth checking in a plan that has layers, the gravest first.

    ``lawn_area_m2`` is the lawn the dry area is judged against.
    """
    layers = plan.layers
    if layers is None:
        raise ValueError("a plan without layers has nothing to check")
    layout = layers.layout
    warnings: list[PlanWarning] = []
    if layers.stale:
        warnings.append(PlanWarning("stale_plan", "Plan nie uwzględnia ostatnich zmian w ogrodzie lub zasilaniu."))
    # The missing pipes come right after the stale plan: the dialog lists only six, and this one must not fall among
    # the rest, since the shopping list lacks them.
    if layers.pipes is None or layers.pipes.outdated:
        reason = "nie wyznaczono ich w kroku Rury" if layers.pipes is None else "są do przeliczenia po zmianie zraszaczy lub sekcji"
        warnings.append(PlanWarning("no_pipes", f"Lista zakupów nie obejmuje rur: {reason}."))
    warnings.extend(_dry_lawn(layout.dry_area_m2, lawn_area_m2))

    found = Counter(finding.kind for finding in layout.findings)
    warnings.extend(PlanWarning(kind, f"{text}: {found[kind]}.") for kind, text in _HEAD_RULES if found[kind] > 0)
    for finding in zone_findings(layout):
        view = zone_finding_view(finding, layout.zones, layout.zone_flow_limit_lpm)
        warnings.append(PlanWarning(view.kind, f"Sekcja {view.zone_number}: {view.text}"))

    if layers.pipes is not None and not layers.pipes.outdated:
        findings = judge(plan.garden, layout, layers.pipes)
        loose = sum(finding.kind == HEAD_UNCONNECTED for finding in findings)
        if loose > 0:
            warnings.append(PlanWarning(HEAD_UNCONNECTED, f"Zraszacze niepodłączone do rur: {loose}."))
        warnings.extend(
            PlanWarning(finding.kind, pipe_finding_view(finding).text)
            for finding in findings
            if finding.kind != HEAD_UNCONNECTED
        )
    return warnings


def _dry_lawn(dry_area_m2: float, lawn_area_m2: float) -> list[PlanWarning]:
    if lawn_area_m2 <= 0 or dry_area_m2 <= lawn_area_m2 * DRY_NEGLIGIBLE_SHARE:
        return []
    share = dry_area_m2 / lawn_area_m2
    text = f"{pl_number(round(dry_area_m2, 1))} m² trawnika ({share * 100:.0f}%) zostanie suche."
    if share > DRY_MUCH_SHARE:
        return [PlanWarning("dry_lawn_much", f"{text} To dużo: plan zostawia spory kawałek ogrodu bez wody.")]
    return [PlanWarning("dry_lawn", text)]
