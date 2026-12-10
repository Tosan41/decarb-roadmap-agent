"""
Budget-constrained funded package — shared by the US and EU-Germany locales.

The full technical roadmap shows every applicable measure. A building owner
also needs to know what a given capital budget buys now. Rules:

- The budget is a GROSS installed-cost ceiling. Incentives (DE: BEG/iSFP
  grants; US: federal solar credit and utility rebates) are estimated and shown
  separately; they never expand the budget.
- It covers near-term measures: Phase 1 by default (``budget_phases`` = N
  covers Phases 1..N). The period is labelled in every output.
- Measures are ranked by MAC, lowest first: negative MAC (pays for itself)
  before positive. A measure with prerequisites/companions is bought as a
  complete bundle (measure + every unfunded prerequisite) and is ranked by
  the bundle's MAC. A bundle that does not fit the remaining budget is
  deferred as a whole; cheaper bundles further down can still fit.
- Savings are recalculated from the baseline with ONLY the funded measures,
  using the locale engine's own sequential stacking, so interactions are
  counted. Costs are checked on that same re-run, because some measures are
  sized on the load left by earlier ones (DE heat pump, US on-site PV).
- Regulatory urgency: a deadline inside the budget period, from a rule that
  is in force, flags the unfunded measure as "Urgent — Outside Budget" with
  its funding shortfall. Deadlines from repealed rules are reported as such.
- Portfolio: one shared budget; bundles compete across buildings by MAC.

One FundedPackage object feeds the app, the workbook and the memo. Locale
specifics (how to re-run a building, prerequisites, incentive split, units)
come from a BudgetAdapter (src/de/budget.py, src/us_budget.py).
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Callable, Optional

from src.models import AppliedECM, DecarbRoadmap

NO_MAC = 99_999.0


def short_id(ecm_id: str) -> str:
    """Display id: German ids drop their 'ECM-DE-' prefix; US ids are already short."""
    return ecm_id[7:] if ecm_id.startswith("ECM-DE-") else ecm_id


@dataclass
class BudgetBundle:
    building: str
    lead_id: str                  # the measure that triggered the bundle
    member_ids: list[str]         # lead + unfunded prerequisites/companions, stacking order
    gross_cost: float             # incremental gross cost when tested against the budget
    mac: float                    # bundle MAC, currency/tCO₂e
    funded: bool
    reason: str = ""

    @property
    def label(self) -> str:
        ids = [short_id(m) for m in self.member_ids]
        return ids[0] if len(ids) == 1 else " + ".join(ids)


@dataclass
class UrgentItem:
    measure: AppliedECM           # full-roadmap record
    deadline_year: int
    rule: object                  # RegulatoryRule
    bundle_ids: list[str]
    bundle_gross_cost: float
    shortfall: float              # bundle gross cost − remaining budget


@dataclass
class FundedPackage:
    budget_gross: float               # user-entered gross budget
    budget_period: str                # e.g. "Phase 1 (2027–2028)"
    funded_measures: list[AppliedECM]     # re-run sequentially, funded set only
    deferred_measures: list[AppliedECM]   # in-period measures that didn't fit (roadmap records)
    urgent_unfunded: list[AppliedECM]     # in-force deadline inside the period, not funded
    total_gross_cost: float
    total_estimated_grants: float     # incentives for funded measures (shown separately)
    funded_energy_savings_kwh: float  # sequential, funded package only (kWh; US: kWh-equivalent)
    funded_co2_savings_t: float       # sequential, funded package only
    target_gap_t: float               # remaining gap to the user's planning (per-scope) targets
    prioritisation_method: str

    budget_phases: int = 1
    period_start: int = 0
    period_end: int = 0
    headroom: float = 0.0
    total_beg: float = 0.0            # first incentive component (DE: BEG; US: federal solar credit)
    total_isfp: float = 0.0           # second component (DE: iSFP bonus; US: utility rebate)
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
    planning_note: str = ""           # why the budget period starts when it does
    # Locale presentation
    currency: str = "€"
    incentive_label: str = "BEG/iSFP grants"
    incentive_parts: tuple[str, str] = ("BEG", "iSFP bonus")
    funded_energy_savings: float = 0.0    # in energy_unit (DE final kWh, US site kBtu)
    energy_unit: str = "kWh/yr"
    # Per funded measure, keyed (building, ecm_id): incentive components and energy saved
    measure_incentives: dict = field(default_factory=dict)
    measure_energy: dict = field(default_factory=dict)

    def incentive_of(self, a) -> float:
        return sum(self.measure_incentives.get((a.building.name, a.ecm.ecm_id), (0.0, 0.0)))

    def energy_of(self, a) -> float:
        return self.measure_energy.get((a.building.name, a.ecm.ecm_id), 0.0)

    @property
    def net_cost_after_grants(self) -> float:
        return max(0.0, self.total_gross_cost - self.total_estimated_grants)

    def is_funded(self, building: str, ecm_id: str) -> bool:
        return any(a.building.name == building and a.ecm.ecm_id == ecm_id
                   for a in self.funded_measures)

    def money(self, x: float) -> str:
        return f"{'-' if x < 0 else ''}{self.currency}{abs(x):,.0f}"


@dataclass
class BudgetAdapter:
    """Locale hooks for build_funded_package()."""
    contexts: dict[str, object]                       # building name → engine context
    rerun: Callable[[str, set[str]], list]            # funded ids → re-run records (stack order)
    deps: Callable[[AppliedECM], list[str]]           # prerequisites + companions of a record
    incentives: Callable[[AppliedECM], tuple[float, float]]   # (component 1, component 2)
    energy: Callable[[AppliedECM], float]             # display energy (energy_unit)
    energy_kwh: Callable[[AppliedECM], float]
    in_place: Callable[[str], set[str]] = lambda b: set()
    # Reason a measure cannot be funded at all (e.g. its prerequisite is neither in place nor
    # in the roadmap), else None. Such measures are listed as deferred with the reason.
    blocked: Callable[[AppliedECM], Optional[str]] = lambda a: None
    deadlines: Callable[[str], dict] = lambda b: {}
    rules: dict = field(default_factory=dict)
    currency: str = "€"
    incentive_label: str = "BEG/iSFP grants"
    incentive_parts: tuple[str, str] = ("BEG", "iSFP bonus")
    energy_unit: str = "kWh/yr"


PRIORITISATION_METHOD = (
    "Gross-cost budget ({incentives} excluded) applied to {period}. Bundles ranked by marginal "
    "abatement cost, lowest first (negative MAC = pays for itself over its life): bundle MAC = "
    "−ΣNPV ÷ Σ(annual tCO₂e × useful life) from the full-roadmap figures{ranking}. A measure is bought "
    "together with every unfunded prerequisite/companion; a bundle that exceeds the remaining "
    "budget is deferred whole and the next bundle is tried. {scope}Funded savings are "
    "recalculated from the baseline with only the funded measures, stacked sequentially in the "
    "roadmap's own order, so interactions are counted; costs are checked on that re-run."
)


def _bundle_mac(records: list[AppliedECM]) -> float:
    life_co2 = sum(a.annual_co2_savings_tons * a.ecm.useful_life_years for a in records)
    if life_co2 <= 0.1:
        return NO_MAC
    # DE: NPV on a fixed reference CO₂ path, so a carbon assumption cannot change the package
    return -sum(a.npv if a.ranking_npv is None else a.ranking_npv for a in records) / life_co2


def budget_period(roadmap: DecarbRoadmap, n: int) -> tuple[str, int, int]:
    ph = {p.phase_number: p for p in roadmap.phases}
    start = min((ph[k].start_year for k in ph if k <= n), default=roadmap.portfolio.base_year)
    end = max((ph[k].end_year for k in ph if k <= n), default=roadmap.portfolio.target_year)
    label = f"Phase 1 ({start}–{end})" if n == 1 else f"Phases 1–{n} ({start}–{end})"
    return label, start, end


def build_funded_package(
    roadmap: DecarbRoadmap,
    budget_gross: float,
    adapter: BudgetAdapter,
    budget_phases: int = 1,
) -> FundedPackage:
    if budget_gross < 0:
        raise ValueError("Capital budget must be non-negative")
    budget_phases = max(1, min(3, int(budget_phases)))
    cur = adapter.currency
    money = lambda x: f"{cur}{x:,.0f}"
    period, p_start, p_end = budget_period(roadmap, budget_phases)
    ctxs = adapter.contexts

    roadmap_rec = {(a.building.name, a.ecm.ecm_id): a for a in roadmap.all_ecms}
    order = {k: i for i, k in enumerate(sorted(roadmap_rec, key=lambda k: _bundle_mac([roadmap_rec[k]])))}
    in_period = [k for k, a in roadmap_rec.items() if a.recommended_phase <= budget_phases]

    funded_ids: dict[str, set[str]] = {b: set() for b in ctxs}
    runs: dict[str, list] = {b: [] for b in ctxs}
    cost_by_b: dict[str, float] = {b: 0.0 for b in ctxs}

    def closure(bname: str, ecm_id: str) -> list[str]:
        """The measure plus every unfunded prerequisite/companion (transitively)."""
        out, stack = [], [ecm_id]
        while stack:
            i = stack.pop()
            if i in out or i in funded_ids[bname] or i in adapter.in_place(bname):
                continue
            if (bname, i) not in roadmap_rec:
                continue
            out.append(i)
            stack.extend(adapter.deps(roadmap_rec[(bname, i)]))
        return out

    remaining = set(in_period)
    bundles: list[BudgetBundle] = []
    deferred_reason: dict[tuple[str, str], str] = {}
    for k in in_period:
        why = adapter.blocked(roadmap_rec[k])
        if why:
            remaining.discard(k)
            deferred_reason[k] = why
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
        trial = adapter.rerun(bname, trial_ids)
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
                    else short_id(lead))
            b.reason = (f"{what} costs {money(increment)} gross; only "
                        f"{money(max(headroom, 0))} of the budget remains")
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
    for bname in ctxs:
        for ecm_id, dl in adapter.deadlines(bname).items():
            rec = roadmap_rec.get((bname, ecm_id))
            if rec is None or ecm_id in funded_ids[bname] or dl["year"] > p_end:
                continue
            rule = adapter.rules[dl["rule"]]
            if not rule.in_force:
                former.append(f"{bname}: {short_id(ecm_id)} carries a {dl['year']} deadline "
                              f"from {rule.name} — {rule.status}. Not treated as urgent; verify "
                              "the current legal position before relying on this date.")
                continue
            ids = closure(bname, ecm_id)
            cost = sum(roadmap_rec[(bname, i)].installed_cost for i in ids)
            urgent.append(UrgentItem(rec, dl["year"], rule, ids, cost,
                                     max(0.0, cost - max(headroom, 0.0))))

    s1 = sum(a.scope1_co2_savings_tons for a in funded)
    s2 = sum(a.scope2_co2_savings_tons for a in funded)
    st = roadmap.scope_targets
    # Exact targets (the rounded display value drifted the gap vs the workbook by ~0.03 t)
    t1 = st["scope1"].get("target_tons_exact", st["scope1"]["target_tons"])
    t2 = st["scope2"].get("target_tons_exact", st["scope2"]["target_tons"])
    gap = max(0.0, t1 - s1) + max(0.0, t2 - s2)
    target_t = t1 + t2
    achieved = (min(s1, t1) + min(s2, t2)) / target_t * 100 if target_t > 0 else 100.0
    multi = len(ctxs) > 1

    inc = {id(a): adapter.incentives(a) for a in funded}
    per_building = []
    for bname in ctxs:
        fb = runs[bname]
        per_building.append({
            "building": bname,
            "funded": len(fb),
            "deferred": sum(1 for a in deferred if a.building.name == bname),
            "gross_cost": sum(a.installed_cost for a in fb),
            "grants": sum(sum(inc[id(a)]) for a in fb),
            "co2_t": round(sum(a.annual_co2_savings_tons for a in fb), 4),
            "energy": sum(adapter.energy(a) for a in fb),
            "energy_kwh": sum(adapter.energy_kwh(a) for a in fb),
        })

    part1 = sum(v[0] for v in inc.values())
    part2 = sum(v[1] for v in inc.values())
    return FundedPackage(
        budget_gross=float(budget_gross),
        budget_period=period,
        funded_measures=funded,
        deferred_measures=deferred,
        urgent_unfunded=[u.measure for u in urgent],
        total_gross_cost=float(total_gross),
        total_estimated_grants=float(part1 + part2),
        funded_energy_savings_kwh=float(sum(adapter.energy_kwh(a) for a in funded)),
        funded_co2_savings_t=round(s1 + s2, 4),
        target_gap_t=round(gap, 4),
        prioritisation_method=PRIORITISATION_METHOD.format(
            period=period, incentives=adapter.incentive_label,
            ranking=(", with NPV on a fixed reference CO₂ path so that carbon-price settings do not "
                     "change which measures are funded" if cur == "€" else ""),
            scope=("Portfolio mode: one shared budget, bundles compete across buildings. "
                   if multi else "")),
        budget_phases=budget_phases,
        period_start=p_start,
        period_end=p_end,
        headroom=float(headroom),
        total_beg=float(part1),
        total_isfp=float(part2),
        funded_scope1_t=round(s1, 4),
        funded_scope2_t=round(s2, 4),
        target_t=round(target_t, 4),
        target_achieved_pct=round(achieved, 1),
        full_roadmap_co2_t=roadmap.total_co2_reduction_tons,
        period_full_gross_cost=float(sum(roadmap_rec[k].installed_cost for k in in_period)),
        bundles=bundles,
        deferred_reason=deferred_reason,
        urgent=urgent,
        former_deadlines=former,
        per_building=per_building,
        out_of_period_count=len(roadmap_rec) - len(in_period),
        planning_note=(roadmap.locale_details.get("planning") or {}).get("note", ""),
        currency=cur,
        incentive_label=adapter.incentive_label,
        incentive_parts=adapter.incentive_parts,
        funded_energy_savings=float(sum(adapter.energy(a) for a in funded)),
        energy_unit=adapter.energy_unit,
        measure_incentives={(a.building.name, a.ecm.ecm_id): inc[id(a)] for a in funded},
        measure_energy={(a.building.name, a.ecm.ecm_id): adapter.energy(a) for a in funded},
    )
