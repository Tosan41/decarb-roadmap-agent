"""
Budget-constrained funded package — US adapter.

Uses the shared selection in src/budget.py with the US engine's own logic:
- re-run: src/us_engine.run_us_sequence (same end-use × fuel pools, overlap caps,
  electrification and on-site-generation limits, roadmap loading order), so a
  funded subset gets its interactive savings and PV is re-sized on its output;
- prerequisites: ECMRecord.prerequisite_ecms (e.g. CTL-001 BAS before the
  controls measures that need it);
- incentives: utility rebate as the engine prices it, plus a federal solar credit only
  where eligibility is established (src/us_credits.py), shown separately from the gross budget.
"""

from __future__ import annotations

from dataclasses import replace

from src.budget import BudgetAdapter, FundedPackage, build_funded_package
from src.models import AppliedECM, DecarbRoadmap
from src.normalization import KBTU_FACTORS
from src.us_credits import apply_federal_credit
from src.us_engine import run_us_sequence


def us_incentives(a: AppliedECM) -> tuple[float, float]:
    """(federal solar credit, utility rebate) included in a record's net cost."""
    total = max(0.0, a.installed_cost - a.net_cost_after_incentives)
    return round(a.federal_credit, 2), round(total - a.federal_credit, 2)


# A prerequisite measure is unnecessary when the building already has what it installs.
PREREQ_IN_PLACE = {
    "CTL-001": lambda b: b.has_bms,                     # BAS upgrade / new installation
    "LTG-001": lambda b: b.lighting_type == "LED",      # interior LED retrofit
}


def us_adapter(roadmap: DecarbRoadmap) -> BudgetAdapter:
    ctxs = roadmap.locale_details["budget_contexts"]
    rec = {(a.building.name, a.ecm.ecm_id): a for a in roadmap.all_ecms}
    bldg = {b.name: b for b in roadmap.portfolio.buildings}

    def in_place(bname: str) -> set[str]:
        return {i for i, has in PREREQ_IN_PLACE.items() if has(bldg[bname])}

    def blocked(a: AppliedECM):
        b = a.building.name
        missing = [p for p in a.ecm.prerequisite_ecms
                   if (b, p) not in rec and p not in in_place(b)]
        if not missing:
            return None
        return (f"needs prerequisite {', '.join(missing)}, which is neither in place nor in the "
                "roadmap (outside the selected measure scope) — not fundable on its own")

    def rerun(bname: str, ids: set[str]) -> list[AppliedECM]:
        # Phase / year come from the full roadmap (the re-run only changes savings & sizing)
        return [apply_federal_credit(
                    replace(a, recommended_phase=rec[(bname, a.ecm.ecm_id)].recommended_phase,
                            implementation_year=rec[(bname, a.ecm.ecm_id)].implementation_year),
                    roadmap.portfolio)
                for a in run_us_sequence(ctxs[bname], ids)]

    kwh_per_kbtu = 1.0 / KBTU_FACTORS["kwh"]
    return BudgetAdapter(
        contexts=ctxs,
        rerun=rerun,
        deps=lambda a: list(a.ecm.prerequisite_ecms),
        in_place=in_place,
        blocked=blocked,
        incentives=us_incentives,
        energy=lambda a: a.annual_energy_savings_kbtu,
        energy_kwh=lambda a: a.annual_energy_savings_kbtu * kwh_per_kbtu,
        currency="$",
        incentive_label="incentives (federal solar credit + utility rebates)",
        incentive_parts=("Federal solar credit", "Utility rebate"),
        energy_unit="kBtu/yr",
    )


def build_us_funded_package(roadmap: DecarbRoadmap, budget_gross: float,
                            budget_phases: int = 1) -> FundedPackage:
    return build_funded_package(roadmap, budget_gross, us_adapter(roadmap), budget_phases)
