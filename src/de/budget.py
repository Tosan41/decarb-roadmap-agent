"""
Budget-constrained funded package (EU-Germany locale).

The full technical roadmap shows every applicable measure. A building owner
also needs to know what a given capital budget buys now. Rules:

- The budget is a GROSS installed-cost ceiling (before grants). BEG/iSFP
  grants are estimated and shown separately; they never expand the budget.
- It covers near-term measures: Phase 1 by default (``budget_phases`` = N
  covers Phases 1..N). The period is labelled in every output.
- Measures are ranked by MAC (€/tCO₂e), lowest first: negative MAC (pays for
  itself) before positive. A measure with prerequisites/companions is
  bought as a complete bundle (measure + every unfunded prerequisite) and is
  ranked by the bundle's MAC. A bundle that does not fit the remaining
  budget is deferred as a whole; cheaper bundles further down can still fit.
- Savings are recalculated from the baseline with ONLY the funded measures,
  stacked sequentially (src/sequential.py). Costs are checked on that same
  re-run, because some measures are sized on the load left by earlier ones.
- Regulatory urgency: a deadline that falls inside the budget period, from a
  rule that is in force (REGULATORY_RULES), flags the unfunded measure as
  "Urgent — Outside Budget" with its funding shortfall. Deadlines from
  repealed rules are reported as such, not as urgent.
- Portfolio: one shared budget; bundles compete across buildings by MAC.

One FundedPackage object feeds the app, the workbook and the memo.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Optional

from src.de.models import GermanAppliedECM
from src.de.regulatory import REGULATORY_RULES, RegulatoryRule
from src.models import DecarbRoadmap

NO_MAC = 99_999.0


@dataclass
class BudgetBundle:
    building: str
    lead_id: str                  # the measure that triggered the bundle
    member_ids: list[str]         # lead + unfunded prerequisites/companions, stacking order
    gross_cost: float             # incremental gross cost when tested against the budget
    mac: float                    # bundle MAC, €/tCO₂e
    funded: bool
    reason: str = ""

    @property
    def label(self) -> str:
        ids = [m[7:] for m in self.member_ids]
        return ids[0] if len(ids) == 1 else " + ".join(ids)


@dataclass
class UrgentItem:
    measure: GermanAppliedECM     # full-roadmap record
    deadline_year: int
    rule: RegulatoryRule
    bundle_ids: list[str]
    bundle_gross_cost: float
    shortfall: float              # bundle gross cost − remaining budget


@dataclass
class FundedPackage:
    budget_gross: float               # user-entered gross budget (€)
    budget_period: str                # e.g. "Phase 1 (2025–2027)"
    funded_measures: list[GermanAppliedECM]    # re-run sequentially, funded set only
    deferred_measures: list[GermanAppliedECM]  # in-period measures that didn't fit (roadmap records)
    urgent_unfunded: list[GermanAppliedECM]    # in-force deadline inside the period, not funded
    total_gross_cost: float
    total_estimated_grants: float     # BEG + iSFP for funded measures (shown separately)
    funded_energy_savings_kwh: float  # sequential, funded package only
    funded_co2_savings_t: float       # sequential, funded package only
    target_gap_t: float               # remaining gap to the SBTi (per-scope) targets
    prioritisation_method: str

    budget_phases: int = 1
    period_start: int = 0
    period_end: int = 0
    headroom: float = 0.0
    total_beg: float = 0.0
    total_isfp: float = 0.0
    funded_scope1_t: float = 0.0
    funded_scope2_t: float = 0.0
    target_t: float = 0.0             # Scope 1 + Scope 2 target reduction, t/yr
    target_achieved_pct: float = 0.0  # share of the target the package delivers
    full_roadmap_co2_t: float = 0.0
    period_full_gross_cost: float = 0.0   # gross cost of every in-period roadmap measure
    bundles: list[BudgetBundle] = field(default_factory=list)
    deferred_reason: dict = field(default_factory=dict)     # (building, ecm_id) → text
    urgent: list[UrgentItem] = field(default_factory=list)
    former_deadlines: list[str] = field(default_factory=list)
    per_building: list[dict] = field(default_factory=list)
    out_of_period_count: int = 0

    @property
    def net_cost_after_grants(self) -> float:
        return max(0.0, self.total_gross_cost - self.total_estimated_grants)

    def is_funded(self, building: str, ecm_id: str) -> bool:
        return any(a.building.name == building and a.ecm.ecm_id == ecm_id
                   for a in self.funded_measures)


PRIORITISATION_METHOD = (
    "Gross-cost budget (grants excluded) applied to {period}. Bundles ranked by marginal "
    "abatement cost, lowest first (negative MAC = pays for itself over its life): bundle MAC = "
    "−ΣNPV ÷ Σ(annual tCO₂e × useful life) from the full-roadmap figures. A measure is bought "
    "together with every unfunded prerequisite/companion; a bundle that exceeds the remaining "
    "budget is deferred whole and the next bundle is tried. {scope}Funded savings are "
    "recalculated from the baseline with only the funded measures, stacked sequentially "
    "(phase, then MAC); costs are checked on that re-run."
)


def _bundle_mac(records: list[GermanAppliedECM]) -> float:
    life_co2 = sum(a.annual_co2_savings_tons * a.ecm.useful_life_years for a in records)
    if life_co2 <= 0.1:
        return NO_MAC
    return -sum(a.npv for a in records) / life_co2


def _period(roadmap: DecarbRoadmap, n: int) -> tuple[str, int, int]:
    ph = {p.phase_number: p for p in roadmap.phases}
    start = min((ph[k].start_year for k in ph if k <= n), default=roadmap.portfolio.base_year)
    end = max((ph[k].end_year for k in ph if k <= n), default=roadmap.portfolio.target_year)
    label = f"Phase 1 ({start}–{end})" if n == 1 else f"Phases 1–{n} ({start}–{end})"
    return label, start, end


def build_funded_package(
    roadmap: DecarbRoadmap,
    budget_gross: float,
    budget_phases: int = 1,
    rules: Optional[dict[str, RegulatoryRule]] = None,
) -> FundedPackage:
    from src.de.pipeline import run_sequence

    if budget_gross < 0:
        raise ValueError("Capital budget must be non-negative")
    budget_phases = max(1, min(3, int(budget_phases)))
    rules = rules or REGULATORY_RULES
    port = roadmap.portfolio
    period, p_start, p_end = _period(roadmap, budget_phases)
    ctxs = {d["building"]: d["context"] for d in roadmap.locale_details["buildings"]}

    roadmap_rec = {(a.building.name, a.ecm.ecm_id): a for a in roadmap.all_ecms}
    order = {k: i for i, k in enumerate(roadmap_rec)}
    in_period = [k for k, a in roadmap_rec.items() if a.recommended_phase <= budget_phases]

    funded_ids: dict[str, set[str]] = {b: set() for b in ctxs}
    runs: dict[str, list[GermanAppliedECM]] = {b: [] for b in ctxs}
    cost_by_b: dict[str, float] = {b: 0.0 for b in ctxs}

    def closure(bname: str, ecm_id: str) -> list[str]:
        """The measure plus every unfunded prerequisite/companion (transitively)."""
        out, stack = [], [ecm_id]
        while stack:
            i = stack.pop()
            if i in out or i in funded_ids[bname] or i in ctxs[bname].in_place:
                continue
            if (bname, i) not in roadmap_rec:
                continue
            out.append(i)
            e = roadmap_rec[(bname, i)].ecm
            stack.extend(e.prerequisites + e.companions)
        return out

    def rerun(bname: str, ids: set[str]) -> list[GermanAppliedECM]:
        ctx = ctxs[bname]
        ecms = [roadmap_rec[(bname, i)].ecm for i in ids]
        applied, _ = run_sequence(ecms, ctx, port, ids | ctx.in_place)
        return applied

    remaining = set(in_period)
    bundles: list[BudgetBundle] = []
    deferred_reason: dict[tuple[str, str], str] = {}
    while remaining:
        options = []
        for k in remaining:
            ids = closure(*k)
            if not ids:
                continue
            mac = _bundle_mac([roadmap_rec[(k[0], i)] for i in ids])
            options.append((mac, order[k], k, ids))
        if not options:
            break
        mac, _, (bname, lead), ids = min(options)
        trial_ids = funded_ids[bname] | set(ids)
        trial = rerun(bname, trial_ids)
        trial_cost = sum(a.installed_cost for a in trial)
        increment = trial_cost - cost_by_b[bname]
        spent = sum(cost_by_b.values())
        headroom = budget_gross - spent
        ordered_ids = [a.ecm.ecm_id for a in trial if a.ecm.ecm_id in ids]
        if spent + increment <= budget_gross + 0.5:
            funded_ids[bname], runs[bname], cost_by_b[bname] = trial_ids, trial, trial_cost
            bundles.append(BudgetBundle(bname, lead, ordered_ids, increment, mac, True))
            for i in ids:
                remaining.discard((bname, i))
                deferred_reason.pop((bname, i), None)
        else:
            b = BudgetBundle(bname, lead, ordered_ids, increment, mac, False)
            what = (f"bundle {b.label} (prerequisites included)" if len(ids) > 1
                    else lead[7:])
            b.reason = (f"{what} costs €{increment:,.0f} gross; only €{max(headroom, 0):,.0f} "
                        "of the budget remains")
            bundles.append(b)
            deferred_reason[(bname, lead)] = b.reason
            remaining.discard((bname, lead))

    funded = [a for b in ctxs for a in runs[b]]
    total_gross = sum(a.installed_cost for a in funded)
    headroom = budget_gross - total_gross
    deferred = [roadmap_rec[k] for k in in_period
                if roadmap_rec[k].ecm.ecm_id not in funded_ids[k[0]]]
    for a in deferred:
        k = (a.building.name, a.ecm.ecm_id)
        if k not in deferred_reason:      # pulled into a larger bundle that didn't fit
            deferred_reason[k] = next(
                (f"needed by deferred {b.label}: {b.reason}" for b in bundles
                 if not b.funded and b.building == k[0] and k[1] in b.member_ids),
                "not funded within the budget")

    # Regulatory deadlines inside the budget period
    urgent: list[UrgentItem] = []
    former: list[str] = []
    for bname, ctx in ctxs.items():
        for ecm_id, dl in ctx.deadlines.items():
            rec = roadmap_rec.get((bname, ecm_id))
            if rec is None or ecm_id in funded_ids[bname] or dl["year"] > p_end:
                continue
            rule = rules[dl["rule"]]
            if not rule.in_force:
                former.append(f"{bname}: {ecm_id[7:]} carries a {dl['year']} deadline from "
                              f"{rule.name} — {rule.status}. Not treated as urgent; verify the "
                              "current legal position before relying on this date.")
                continue
            ids = closure(bname, ecm_id)
            cost = sum(roadmap_rec[(bname, i)].installed_cost for i in ids)
            urgent.append(UrgentItem(rec, dl["year"], rule, ids, cost,
                                     max(0.0, cost - max(headroom, 0.0))))

    s1 = sum(a.scope1_co2_savings_tons for a in funded)
    s2 = sum(a.scope2_co2_savings_tons for a in funded)
    st = roadmap.scope_targets
    t1, t2 = st["scope1"]["target_tons"], st["scope2"]["target_tons"]
    gap = max(0.0, t1 - s1) + max(0.0, t2 - s2)
    target_t = t1 + t2
    achieved = (min(s1, t1) + min(s2, t2)) / target_t * 100 if target_t > 0 else 100.0
    multi = len(ctxs) > 1

    per_building = []
    for bname in ctxs:
        fb = runs[bname]
        per_building.append({
            "building": bname,
            "funded": len(fb),
            "deferred": sum(1 for a in deferred if a.building.name == bname),
            "gross_cost": sum(a.installed_cost for a in fb),
            "grants": sum(a.beg_subsidy_eur + a.isfp_bonus_eur for a in fb),
            "co2_t": round(sum(a.annual_co2_savings_tons for a in fb), 2),
            "energy_kwh": sum(a.final_energy_savings_kwh for a in fb),
        })

    beg = sum(a.beg_subsidy_eur for a in funded)
    isfp = sum(a.isfp_bonus_eur for a in funded)
    return FundedPackage(
        budget_gross=float(budget_gross),
        budget_period=period,
        funded_measures=funded,
        deferred_measures=deferred,
        urgent_unfunded=[u.measure for u in urgent],
        total_gross_cost=float(total_gross),
        total_estimated_grants=float(beg + isfp),
        funded_energy_savings_kwh=float(sum(a.final_energy_savings_kwh for a in funded)),
        funded_co2_savings_t=round(s1 + s2, 2),
        target_gap_t=round(gap, 1),
        prioritisation_method=PRIORITISATION_METHOD.format(
            period=period,
            scope=("Portfolio mode: one shared budget, bundles compete across buildings. "
                   if multi else "")),
        budget_phases=budget_phases,
        period_start=p_start,
        period_end=p_end,
        headroom=float(headroom),
        total_beg=float(beg),
        total_isfp=float(isfp),
        funded_scope1_t=round(s1, 2),
        funded_scope2_t=round(s2, 2),
        target_t=round(target_t, 1),
        target_achieved_pct=round(achieved, 1),
        full_roadmap_co2_t=roadmap.total_co2_reduction_tons,
        period_full_gross_cost=float(sum(roadmap_rec[k].installed_cost for k in in_period)),
        bundles=bundles,
        deferred_reason=deferred_reason,
        urgent=urgent,
        former_deadlines=former,
        per_building=per_building,
        out_of_period_count=len(roadmap_rec) - len(in_period),
    )
