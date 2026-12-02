"""
Budget-constrained funded package — EU-Germany adapter.

Selection, bundling, urgency and the FundedPackage object are shared with the
US locale (src/budget.py). This module supplies the German specifics:
re-running a building's sequential stacking with a subset of measures
(src/de/pipeline.run_sequence), prerequisites + companions, measures already
in place, GModG deadlines, and BEG/iSFP grants shown separately.
"""

from __future__ import annotations

from typing import Optional

from src.budget import (  # noqa: F401  (re-exported for existing imports)
    NO_MAC, BudgetAdapter, BudgetBundle, FundedPackage, UrgentItem,
    build_funded_package as _build,
)
from src.de.regulatory import REGULATORY_RULES, RegulatoryRule
from src.models import DecarbRoadmap


def german_adapter(roadmap: DecarbRoadmap,
                   rules: Optional[dict[str, RegulatoryRule]] = None) -> BudgetAdapter:
    from src.de.pipeline import run_sequence

    port = roadmap.portfolio
    ctxs = {d["building"]: d["context"] for d in roadmap.locale_details["buildings"]}
    rec = {(a.building.name, a.ecm.ecm_id): a for a in roadmap.all_ecms}

    def rerun(bname: str, ids: set[str]):
        ctx = ctxs[bname]
        applied, _ = run_sequence([rec[(bname, i)].ecm for i in ids], ctx, port,
                                  ids | ctx.in_place)
        return applied

    return BudgetAdapter(
        contexts=ctxs,
        rerun=rerun,
        deps=lambda a: a.ecm.prerequisites + a.ecm.companions,
        incentives=lambda a: (a.beg_subsidy_eur, a.isfp_bonus_eur),
        energy=lambda a: a.final_energy_savings_kwh,
        energy_kwh=lambda a: a.final_energy_savings_kwh,
        in_place=lambda b: ctxs[b].in_place,
        deadlines=lambda b: ctxs[b].deadlines,
        rules=rules or REGULATORY_RULES,
        currency="€",
        incentive_label="BEG/iSFP grants",
        incentive_parts=("BEG", "iSFP bonus"),
        energy_unit="kWh/yr",
    )


def build_funded_package(
    roadmap: DecarbRoadmap,
    budget_gross: float,
    budget_phases: int = 1,
    rules: Optional[dict[str, RegulatoryRule]] = None,
) -> FundedPackage:
    return _build(roadmap, budget_gross, german_adapter(roadmap, rules), budget_phases)
