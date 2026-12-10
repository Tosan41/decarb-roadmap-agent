"""
US energy-accounting engine — makes measure savings add up.

Previously every measure claimed its savings % against the untouched baseline
of its whole end use, so a building could "save" several times its own
energy, electric HVAC measures were credited with gas heating energy, and
electrification was booked as electricity savings. Here:

1. Baseline energy is split into end use × fuel pools (CBECS shares, matched
   to the building's actual gas and electricity totals).
2. Each measure acts on the *remaining* energy of its end use and fuel —
   whole-system measures on the whole pool, niche measures (exit signs,
   stairwells, server rooms…) only on their segment of it.
3. Controls/operations families are capped (OVERLAP_CAPS) because they target
   the same waste.
4. Electrification converts fuel to electricity (removes gas, adds kWh via the
   heat pump's COP); on-site generation offsets post-efficiency electricity.
5. CO₂ follows the fuel actually saved: gas → Scope 1, electricity → Scope 2.

Loading order: efficiency (most cost-effective first, prerequisites before
dependents) → electrification → on-site generation. Exclusive alternatives
are resolved by standalone NPV before loading.
"""

from __future__ import annotations

import copy
from dataclasses import dataclass, field, replace

from src.benchmarking import get_end_use_breakdown
from src.financial_engine import _compute_metrics, calculate_ecm_financials, envelope_areas
from src.models import (
    AppliedECM, BuildingProfile, BuildingType, ECMRecord, FuelType, NormalizedEnergy,
    PortfolioInput,
)
from src.normalization import EMISSION_FACTORS, KBTU_FACTORS
from src.sequential import group_capped_pct

END_USES = ("heating", "cooling", "lighting", "plug_loads", "water_heating", "other")
# Building types where gas also serves cooking/process ("other")
GAS_OTHER_TYPES = {BuildingType.RESTAURANT, BuildingType.GROCERY, BuildingType.INDUSTRIAL,
                   BuildingType.LABORATORY}

# Combined cut a controls family may make on one end use (Veridis assumptions:
# ASHRAE Guideline 36 / BAS studies put HVAC controls savings at ~10–30%).
OVERLAP_CAPS = {"hvac_controls": 0.30, "lighting_controls": 0.45, "plug_controls": 0.30,
                "heating_controls": 0.15}
GENERATION_CAP = 0.50          # on-site generation ≤ 50% of post-efficiency electricity
DEMAND_END_USES = ("HVAC", "Lighting", "Cooling")
MIN_CO2_T = 0.1                # measures saving less are dropped (no meaningful effect)
# Generation sizing: annual yield per unit of capacity
PV_KWH_PER_WDC = 1.3           # ≈ 1,300 kWh/kWdc (US average fixed-tilt)
WIND_KWH_PER_KW = 8760 * 0.20  # 20% capacity factor (small wind)
ROOF_PV_WDC_PER_SF = 9.0       # 60% usable roof × 15 W/sf modules

_END_USE_POOLS = {
    "Lighting": ["lighting"], "Cooling": ["cooling"], "Heating": ["heating"],
    "DHW": ["water_heating"], "Plug loads": ["plug_loads"], "IT loads": ["plug_loads"],
    "UPS/electrical": ["plug_loads"], "Motors": ["other"], "Process": ["other"],
    "Compressed air": ["other"], "Refrigeration": ["other"], "Other": ["other"],
    "Fleet": ["other"], "Electricity": ["plug_loads"],
}

Pool = dict[str, float]                      # segment → kBtu ("" = general)
State = dict[tuple[str, str], Pool]          # (end use, fuel) → pool


# ---------------------------------------------------------------------------
# Baseline split
# ---------------------------------------------------------------------------

def baseline_pools(b: BuildingProfile, n: NormalizedEnergy) -> State:
    """End use × fuel energy (kBtu) consistent with the building's fuel totals."""
    f = get_end_use_breakdown(b.building_type)
    total = n.total_kbtu
    gas = n.gas_kbtu + n.other_kbtu
    elec = n.electricity_kbtu
    gas_uses = ["heating", "water_heating"] + (["other"] if b.building_type in GAS_OTHER_TYPES else [])
    gshare = sum(f.get(u, 0) for u in gas_uses) or 1.0
    thermal_est = gshare * total

    state: State = {}
    elec_thermal = max(0.0, thermal_est - gas)          # thermal load not met by gas
    for u in gas_uses:
        w = f.get(u, 0) / gshare
        state[(u, "gas")] = {"": gas * w}
        state[(u, "elec")] = {"": elec_thermal * w}
    elec_rest = max(0.0, elec - elec_thermal)
    others = [u for u in END_USES if u not in gas_uses]
    oshare = sum(f.get(u, 0) for u in others) or 1.0
    for u in others:
        state[(u, "elec")] = {"": elec_rest * f.get(u, 0) / oshare}
        state.setdefault((u, "gas"), {"": 0.0})
    for u in END_USES:
        state.setdefault((u, "gas"), {"": 0.0})
        state.setdefault((u, "elec"), {"": 0.0})
    return state


def _pool_total(p: Pool) -> float:
    return sum(p.values())


def _carve(pool: Pool, segment: str, share: float) -> None:
    """Split a niche segment off the general bucket the first time it's used."""
    if segment and segment not in pool:
        amount = min(share * _pool_total(pool), pool.get("", 0.0))
        pool[""] = pool.get("", 0.0) - amount
        pool[segment] = amount


def _grid_elec(state: State) -> float:
    return sum(_pool_total(p) for (u, fuel), p in state.items() if fuel == "elec")


# ---------------------------------------------------------------------------
# Applying one measure
# ---------------------------------------------------------------------------

class _Run:
    def __init__(self, state: State):
        self.state = state
        self.family_factor: dict[tuple[str, tuple[str, str]], float] = {}
        self.generated = 0.0
        self.base_elec_after_efficiency: float | None = None


def _pools_for(ecm: ECMRecord) -> list[tuple[str, str]]:
    fuel = "elec" if ecm.savings_fuel == FuelType.ELECTRICITY else "gas"
    if ecm.affected_end_use == "HVAC":
        return [("cooling", fuel), ("heating", fuel)] if fuel == "elec" else [("heating", "gas")]
    if ecm.affected_end_use == "Steam":
        return [("heating", "gas"), ("other", "gas")]
    return [(u, fuel) for u in _END_USE_POOLS.get(ecm.affected_end_use, ["other"])]


def _savings_pct(ecm: ECMRecord, b: BuildingProfile) -> float:
    return ecm.savings_pct_mid * ecm.climate_adjustments.get(b.climate_zone.name, 1.0) / 100.0


def apply_measure(ecm: ECMRecord, b: BuildingProfile, run: _Run) -> dict[str, float]:
    """Mutate the run state; return kBtu saved by fuel (negative = added)."""
    st = run.state
    delta = {"elec": 0.0, "gas": 0.0}

    if ecm.model == "convert":
        c = ecm.conversion
        gas_pool, elec_pool = st[(c["end_use"], "gas")], st[(c["end_use"], "elec")]
        _carve(gas_pool, c["segment"], c["share"])
        segs = [c["segment"]] if c["segment"] else list(gas_pool)
        removed = 0.0
        for s in segs:
            removed += gas_pool.get(s, 0.0)
            gas_pool[s] = 0.0
        # Heat pumps lose efficiency in cold climates (database climate multipliers)
        cold = ecm.climate_adjustments.get(b.climate_zone.name, 1.0)
        added = removed * c["elec_per_fuel"] / max(cold, 0.5)
        elec_pool[""] = elec_pool.get("", 0.0) + added
        delta["gas"] += removed
        delta["elec"] -= added
        return delta

    if ecm.model == "generate":
        if run.base_elec_after_efficiency is None:
            run.base_elec_after_efficiency = _grid_elec(st) + run.generated
        grid = _grid_elec(st)
        cap_left = max(0.0, GENERATION_CAP * run.base_elec_after_efficiency - run.generated)
        offset = min(_savings_pct(ecm, b) * grid, cap_left)
        if ecm.ecm_id == "REN-001":    # rooftop PV is limited by roof area
            roof_kbtu = (envelope_areas(b)["roof"] * ROOF_PV_WDC_PER_SF * PV_KWH_PER_WDC
                         * KBTU_FACTORS["kwh"])
            offset = min(offset, roof_kbtu)
        run.generated += offset
        # Generation offsets grid purchases; book it against the general plug/other pools
        remaining = offset
        for key in sorted(st, key=lambda k: -_pool_total(st[k])):
            if key[1] != "elec" or remaining <= 0:
                continue
            take = min(st[key].get("", 0.0), remaining)
            st[key][""] -= take
            remaining -= take
        delta["elec"] += offset - remaining
        return delta

    pct = _savings_pct(ecm, b)
    for key in _pools_for(ecm):
        pool = st[key]
        if _pool_total(pool) <= 0:
            continue
        p = pct
        if ecm.overlap_family:
            p = group_capped_pct(run.family_factor, (ecm.overlap_family, key), p,
                                 OVERLAP_CAPS.get(ecm.overlap_family, 1.0))
        if ecm.segment:
            _carve(pool, ecm.segment, ecm.pct_of_end_use)
            segs = [ecm.segment]
        else:
            segs = list(pool)
        for s in segs:
            cut = pool.get(s, 0.0) * p
            pool[s] = pool.get(s, 0.0) - cut
            delta[key[1]] += cut
    return delta


# ---------------------------------------------------------------------------
# Financials from fuel deltas
# ---------------------------------------------------------------------------

def _generation_quantity(ecm: ECMRecord, kwh: float) -> float:
    if ecm.cost_unit == "Wdc":
        return kwh / PV_KWH_PER_WDC
    if ecm.cost_unit == "kW":
        return kwh / WIND_KWH_PER_KW
    return 0.0


def _reprice(a: AppliedECM, qty: float) -> AppliedECM:
    """Cost a measure at a different quantity (generation sized from its output)."""
    e = a.ecm
    installed = e.cost_per_unit * qty * e.regional_cost_factor
    incentive = (installed * e.ira_credit_pct if e.ira_eligible else 0.0) + \
                (e.typical_rebate_per_unit * qty if e.common_utility_rebate else 0.0)
    return replace(a, quantity=qty, installed_cost=round(installed),
                   net_cost_after_incentives=round(max(0.0, installed - incentive)),
                   annual_maintenance=round(installed * e.annual_maintenance_pct))


# ---------------------------------------------------------------------------
# (fuel deltas → AppliedECM)
# ---------------------------------------------------------------------------

def _applied_from_delta(base: AppliedECM, delta: dict[str, float], b: BuildingProfile,
                        n: NormalizedEnergy, elec_ef: float, portfolio: PortfolioInput,
                        standalone_kbtu: float | None = None) -> AppliedECM:
    kwh = delta["elec"] / KBTU_FACTORS["kwh"]
    therms = delta["gas"] / KBTU_FACTORS["therms"]
    if base.ecm.model == "generate":
        base = _reprice(base, _generation_quantity(base.ecm, kwh))
    usd = kwh * b.electricity_rate + therms * b.gas_rate
    if b.demand_charge > 0 and kwh > 0 and base.ecm.affected_end_use in DEMAND_END_USES:
        usd += kwh / (8760.0 * 0.3) * b.demand_charge * 12.0
    s1 = therms * EMISSION_FACTORS[FuelType.NATURAL_GAS]
    s2 = kwh / 1000.0 * elec_ef
    kbtu = delta["elec"] + delta["gas"]
    m = _compute_metrics(
        savings_kbtu=kbtu, savings_pct_of_total=kbtu / max(n.total_kbtu, 1) * 100,
        annual_cost_savings=usd, co2_savings_tons=s1 + s2,
        net_cost=base.net_cost_after_incentives, annual_maintenance=base.annual_maintenance,
        installed_cost=base.installed_cost, useful_life_years=base.ecm.useful_life_years,
        discount_rate=portfolio.discount_rate, base_year=portfolio.base_year,
    )
    # Full precision (round at display): the workbook recomputes CO₂ and kBtu from the
    # kWh/therms written to it, so per-measure rounding used to drift totals (e.g. 85.65 vs
    # 85.66 t, 5 kBtu) between the app/memo and the workbook.
    out = replace(base,
                  annual_energy_savings_kbtu=round(kbtu, 2),
                  annual_energy_savings_pct=round(kbtu / max(n.total_kbtu, 1) * 100, 2),
                  annual_cost_savings=round(usd),
                  annual_cost_savings_exact=usd,
                  annual_co2_savings_tons=round(s1 + s2, 4),
                  scope1_co2_savings_tons=round(s1, 4),
                  scope2_co2_savings_tons=round(s2, 4),
                  elec_kwh_saved=round(kwh, 2), gas_therms_saved=round(therms, 2),
                  **m)
    if standalone_kbtu is not None and standalone_kbtu > 0 and kbtu < 0.99 * standalone_kbtu:
        out.interaction_adjusted = True
        out.pre_interaction_savings_pct = round(standalone_kbtu / max(n.total_kbtu, 1) * 100, 2)
        out.interaction_note = (f"Interactive savings {kbtu / standalone_kbtu:.0%} of standalone — "
                                "earlier measures already reduced this end use")
    return out


# ---------------------------------------------------------------------------
# Building-level run
# ---------------------------------------------------------------------------

@dataclass
class USBuildingContext:
    """Everything needed to re-run a building's sequence with a subset of measures
    (budget overlay, src/us_budget.py): same pools, prices and loading order."""
    building: BuildingProfile
    normalized: NormalizedEnergy
    portfolio: PortfolioInput
    elec_ef: float
    base_state: State
    priced: dict[str, AppliedECM]
    standalone: dict[str, AppliedECM]
    order: list[ECMRecord] = field(default_factory=list)   # final loading order


def run_us_sequence(ctx: USBuildingContext, ids: set[str]) -> list[AppliedECM]:
    """Interactive savings for only the measures in ``ids``, loaded in the roadmap's order."""
    b, n = ctx.building, ctx.normalized
    run = _Run(copy.deepcopy(ctx.base_state))
    out = []
    for e in ctx.order:
        if e.ecm_id not in ids:
            continue
        d = apply_measure(e, b, run)
        out.append(_applied_from_delta(
            ctx.priced[e.ecm_id], d, b, n, ctx.elec_ef, ctx.portfolio,
            standalone_kbtu=ctx.standalone[e.ecm_id].annual_energy_savings_kbtu))
    return out


def analyse_building(b: BuildingProfile, n: NormalizedEnergy, ecms: list[ECMRecord],
                     portfolio: PortfolioInput, elec_ef: float) -> list[AppliedECM]:
    return analyse_building_ctx(b, n, ecms, portfolio, elec_ef)[0]


def analyse_building_ctx(b: BuildingProfile, n: NormalizedEnergy, ecms: list[ECMRecord],
                         portfolio: PortfolioInput, elec_ef: float,
                         ) -> tuple[list[AppliedECM], USBuildingContext]:
    base_state = baseline_pools(b, n)
    priced = {e.ecm_id: calculate_ecm_financials(e, b, n, portfolio) for e in ecms}

    # Standalone (each measure alone on the baseline) — for exclusive choices and order
    standalone: dict[str, AppliedECM] = {}
    for e in ecms:
        d = apply_measure(e, b, _Run(copy.deepcopy(base_state)))
        standalone[e.ecm_id] = _applied_from_delta(priced[e.ecm_id], d, b, n, elec_ef, portfolio)

    # Exclusive alternatives: keep the best standalone NPV among those that save CO₂
    keep: dict[str, ECMRecord] = {}
    best: dict[str, AppliedECM] = {}
    for e in ecms:
        a = standalone[e.ecm_id]
        if e.interaction_type == "exclusive" and e.interaction_group:
            g = e.interaction_group
            if _worth_keeping(a) and (g not in best or a.npv > best[g].npv):
                best[g] = a
        elif _worth_keeping(a):
            keep[e.ecm_id] = e
    for a in best.values():
        keep[a.ecm.ecm_id] = a.ecm

    # Loading order: efficiency → electrification → generation; cost-effective first;
    # prerequisites before dependents
    rank = {"reduce": 0, "convert": 1, "generate": 2}
    order = sorted(keep.values(), key=lambda e: (rank.get(e.model, 0),
                                                 standalone[e.ecm_id].simple_payback_years))
    placed: list[ECMRecord] = []
    pending = list(order)
    while pending:
        progressed = False
        for e in list(pending):
            if all(p not in keep or any(x.ecm_id == p for x in placed) for p in e.prerequisite_ecms):
                placed.append(e)
                pending.remove(e)
                progressed = True
        if not progressed:              # circular/unsatisfiable: keep remaining order
            placed.extend(pending)
            break

    # Sequential run. Measures that fail _worth_keeping once interactions are
    # counted are dropped and the sequence rerun without them.
    ctx = USBuildingContext(b, n, portfolio, elec_ef, base_state, priced, standalone)
    for _ in range(4):
        ctx.order = placed
        out = run_us_sequence(ctx, {e.ecm_id for e in placed})
        bad = {a.ecm.ecm_id for a in out if not _worth_keeping(a)}
        if not bad:
            return out, ctx
        placed = [e for e in placed if e.ecm_id not in bad]
    kept = [a for a in out if _worth_keeping(a)]
    ctx.order = [e for e in placed if any(a.ecm.ecm_id == e.ecm_id for a in kept)]
    return kept, ctx


def _worth_keeping(a: AppliedECM) -> bool:
    """CO₂ effect is meaningful and — except electrification, which is a Scope 1
    lever rather than a cost saver — the measure pays back within its useful life."""
    if a.annual_co2_savings_tons < MIN_CO2_T:
        return False
    if a.ecm.model == "convert":
        return True
    return a.simple_payback_years <= a.ecm.useful_life_years
