"""
Financial engine — per-ECM savings, cost, and metric calculation.

Key functions
-------------
calculate_ecm_financials  Build an AppliedECM from an ECMRecord + context.
recalculate_financials    Re-derive metrics after interaction adjustments.
"""

from __future__ import annotations

import math
from src.models import (
    ECMRecord, BuildingProfile, NormalizedEnergy, PortfolioInput,
    AppliedECM, FuelType, ScopeImpact,
)
from src.normalization import KBTU_FACTORS

# ---------------------------------------------------------------------------
# End-use mapping
# Bridges ECM.affected_end_use strings → NormalizedEnergy.estimated_end_use_breakdown keys
# ---------------------------------------------------------------------------
_END_USE_MAP: dict[str, str | list[str]] = {
    "Lighting":       "lighting",
    "HVAC":           ["heating", "cooling"],   # sum both fractions
    "Heating":        "heating",
    "Cooling":        "cooling",
    "Plug loads":     "plug_loads",
    "DHW":            "water_heating",
    "IT loads":       "plug_loads",
    "UPS/electrical": "plug_loads",
    "Motors":         "other",
    "Compressed air": "other",
    "Refrigeration":  "other",
    "Process":        "other",
    "Steam":          "other",
    "Fleet":          "other",
    "Electricity":    "plug_loads",
    "Other":          "other",
}

_DEFAULT_END_USE_FRAC = 0.15


def _get_end_use_fraction(
    affected: str,
    breakdown: dict[str, float],
    total_kbtu: float,
) -> float:
    """Return the fraction (0–1) of total energy for an end use.

    NormalizedEnergy.estimated_end_use_breakdown contains kBtu values,
    so we divide by total_kbtu to obtain a dimensionless fraction.
    """
    if total_kbtu <= 0:
        return _DEFAULT_END_USE_FRAC

    mapped = _END_USE_MAP.get(affected, "other")
    if isinstance(mapped, list):
        kbtu = sum(breakdown.get(k, 0.0) for k in mapped)
    else:
        kbtu = breakdown.get(mapped, 0.0)

    frac = kbtu / total_kbtu
    return frac if frac > 0 else _DEFAULT_END_USE_FRAC


# ---------------------------------------------------------------------------
# Cost unit → quantity mapping
# ---------------------------------------------------------------------------

FLOOR_HEIGHT_FT = 13.0     # floor-to-floor
WINDOW_WALL_RATIO = 0.30
SF_PER_TON = 400.0
SF_PER_HP = 300.0


def envelope_areas(building: BuildingProfile) -> dict[str, float]:
    """Roof, wall and window areas (sf) for a square footprint — a planning estimate."""
    floors = max(1, building.num_floors or 1)
    footprint = building.gross_area_sf / floors
    perimeter = 4.0 * math.sqrt(footprint)
    gross_wall = perimeter * FLOOR_HEIGHT_FT * floors
    return {"floor": building.gross_area_sf, "roof": footprint,
            "wall": gross_wall * (1 - WINDOW_WALL_RATIO), "window": gross_wall * WINDOW_WALL_RATIO,
            "envelope": gross_wall + footprint, "foundation": perimeter * 4.0}


def _unit_quantity(ecm: ECMRecord, building: BuildingProfile) -> float:
    """Map a cost_unit code to the estimated building quantity."""
    u = ecm.cost_unit
    area = building.gross_area_sf
    kw   = building.peak_demand_kw or 0.0

    if ecm.quantity_basis:
        basis, f = ecm.quantity_basis
        geo = envelope_areas(building)
        if basis in geo:
            # area basis; fixture-priced measures at ~1 fixture per 100 sf of that area
            return geo[basis] * f / (100.0 if u == "fixture" else 1.0)
        if basis == "per_1000sf":
            return max(1.0, round(area / 1000.0 * f))
        if basis == "site":
            return float(max(1, math.ceil(area / f)))
        if basis == "tons":
            return area / SF_PER_TON * f
        if basis == "hp":
            return area / SF_PER_HP * f
        # "output": sized by the engine from delivered energy (src/us_engine.py)

    if u == "sf":
        return area
    elif u == "fixture":
        return area / 100.0          # ~1 fixture per 100 sf
    elif u == "ton":
        return kw / 3.517            # 1 ton = 3.517 kW
    elif u == "hp":
        return kw / 0.746            # 1 hp = 0.746 kW
    elif u == "kW":
        return kw * 0.30             # fraction of peak demand
    elif u == "kWh":
        # kWh unit represents storage capacity for BESS, not annual consumption.
        # Size at 4 hours × peak demand (standard commercial BESS duration).
        return (kw or area * 0.005) * 4.0
    elif u == "cfm":
        return area * 0.20           # ~0.2 cfm/sf average
    elif u == "MBH":
        return area / 400.0          # rough 400 sf/MBH
    elif u == "kVA":
        return kw * 1.1              # typical 0.9 pf
    elif u == "Wdc":
        return area * 8.0            # ~8 W/sf solar placeholder
    elif u == "lf":
        return area / 10.0           # linear feet of pipe/duct
    else:                            # "each" or fallback
        return 1.0


# ---------------------------------------------------------------------------
# IRR via bisection (no scipy dependency)
# ---------------------------------------------------------------------------

def _irr(net_cost: float, net_annual_savings: float, years: int) -> float | None:
    if net_cost <= 0 or net_annual_savings <= 0 or years <= 0:
        return None

    def npv_fn(r: float) -> float:
        if r <= -1:
            return float("-inf")
        return -net_cost + sum(
            net_annual_savings / (1.0 + r) ** y for y in range(1, years + 1)
        )

    if npv_fn(0.0) < 0:
        return None  # never pays back → no real IRR

    lo, hi = 0.0, 5.0
    for _ in range(60):
        mid = (lo + hi) / 2.0
        if npv_fn(mid) > 0:
            lo = mid
        else:
            hi = mid
    return (lo + hi) / 2.0


# ---------------------------------------------------------------------------
# Core metric calculation (shared by initial calc and post-interaction refit)
# ---------------------------------------------------------------------------

def _compute_metrics(
    savings_kbtu: float,
    savings_pct_of_total: float,
    annual_cost_savings: float,
    co2_savings_tons: float,
    net_cost: float,
    annual_maintenance: float,
    installed_cost: float,
    useful_life_years: int,
    discount_rate: float,
    base_year: int,
) -> dict:
    net_annual_savings = annual_cost_savings - annual_maintenance

    payback = (
        net_cost / max(net_annual_savings, 1.0)
        if net_annual_savings > 0 else float("inf")
    )

    npv = -net_cost + sum(
        net_annual_savings / (1.0 + discount_rate) ** year
        for year in range(1, useful_life_years + 1)
    )

    irr = _irr(net_cost, net_annual_savings, useful_life_years)

    total_lifetime_kbtu = savings_kbtu * useful_life_years
    lcoe = net_cost / max(total_lifetime_kbtu, 1.0)

    lifetime_co2 = co2_savings_tons * useful_life_years
    mac = (net_cost - net_annual_savings * useful_life_years) / max(lifetime_co2, 0.1)

    if round(payback, 1) <= 3:   # phase follows the reported (rounded) payback
        phase = 1
    elif round(payback, 1) <= 7:
        phase = 2
    else:
        phase = 3

    return {
        "annual_maintenance": annual_maintenance,
        "simple_payback_years": round(payback, 1),
        "npv": round(npv),
        "irr": round(irr, 4) if irr is not None else None,
        "lcoe": round(lcoe, 6),
        "mac": round(mac),
        "recommended_phase": phase,
        "implementation_year": base_year + phase,
    }


# ---------------------------------------------------------------------------
# Public API
# ---------------------------------------------------------------------------

def calculate_ecm_financials(
    ecm: ECMRecord,
    building: BuildingProfile,
    normalized: NormalizedEnergy,
    portfolio: PortfolioInput,
) -> AppliedECM:
    """Calculate financial metrics for an ECM applied to a building.

    Steps: energy savings → climate adjustment → cost savings →
    installed cost → incentives → payback / NPV / IRR / LCOE / MAC.
    """
    breakdown = normalized.estimated_end_use_breakdown
    total_kbtu = normalized.total_kbtu

    # Step 1: Energy savings
    end_use_frac = _get_end_use_fraction(ecm.affected_end_use, breakdown, total_kbtu)
    savings_pct = ecm.savings_pct_mid

    # Step 2: Climate zone adjustment
    cz_code = building.climate_zone.name   # "CZ_4A"
    climate_mult = ecm.climate_adjustments.get(cz_code, 1.0)
    savings_pct *= climate_mult

    affected_energy_kbtu = total_kbtu * end_use_frac * ecm.pct_of_end_use
    savings_kbtu = affected_energy_kbtu * (savings_pct / 100.0)
    savings_pct_of_total = (savings_kbtu / max(total_kbtu, 1.0)) * 100.0

    # Step 3: Cost savings
    if ecm.savings_fuel == FuelType.ELECTRICITY:
        savings_kwh = savings_kbtu / KBTU_FACTORS["kwh"]
        annual_cost_savings = savings_kwh * building.electricity_rate
        # Demand savings for HVAC and Lighting ECMs
        if building.demand_charge > 0 and ecm.affected_end_use in ("HVAC", "Lighting", "Cooling"):
            demand_reduction_kw = savings_kwh / (8760.0 * 0.3)
            annual_cost_savings += demand_reduction_kw * building.demand_charge * 12.0
    elif ecm.savings_fuel == FuelType.NATURAL_GAS:
        savings_therms = savings_kbtu / KBTU_FACTORS["therms"]
        annual_cost_savings = savings_therms * building.gas_rate
    else:
        annual_cost_savings = savings_kbtu * 0.00002  # rough fallback ($/kBtu)

    # Step 4: Installed cost
    units = _unit_quantity(ecm, building)
    installed_cost = ecm.cost_per_unit * units * ecm.regional_cost_factor

    # Step 5: Incentives
    incentive_value = 0.0
    if ecm.ira_eligible:
        incentive_value += installed_cost * ecm.ira_credit_pct
    if ecm.common_utility_rebate:
        incentive_value += ecm.typical_rebate_per_unit * units

    net_cost = max(0.0, installed_cost - incentive_value)

    # Step 6: CO2 savings — split by scope
    co2_intensity = normalized.total_co2_tons / max(total_kbtu, 1.0)  # tCO2e/kBtu
    co2_savings = savings_kbtu * co2_intensity

    scope = ecm.scope_impact
    s1_frac = normalized.gas_co2_tons / max(normalized.total_co2_tons, 1e-9)
    s2_frac = normalized.electricity_co2_tons / max(normalized.total_co2_tons, 1e-9)
    if scope == ScopeImpact.SCOPE_1_ONLY:
        scope1_co2, scope2_co2 = co2_savings, 0.0
    elif scope == ScopeImpact.SCOPE_2_ONLY:
        scope1_co2, scope2_co2 = 0.0, co2_savings
    elif scope == ScopeImpact.SCOPE_1_AND_2:
        scope1_co2 = co2_savings * s1_frac
        scope2_co2 = co2_savings * s2_frac
    elif scope == ScopeImpact.SCOPE_1_TO_2:
        # Electrification: eliminates Scope 1, adds Scope 2; net is the CO2 savings
        scope1_co2, scope2_co2 = co2_savings, 0.0
    else:
        scope1_co2 = co2_savings * s1_frac
        scope2_co2 = co2_savings * s2_frac

    # Step 7: Financial metrics
    annual_maintenance = installed_cost * ecm.annual_maintenance_pct
    metrics = _compute_metrics(
        savings_kbtu=savings_kbtu,
        savings_pct_of_total=savings_pct_of_total,
        annual_cost_savings=annual_cost_savings,
        co2_savings_tons=co2_savings,
        net_cost=net_cost,
        annual_maintenance=annual_maintenance,
        installed_cost=installed_cost,
        useful_life_years=ecm.useful_life_years,
        discount_rate=portfolio.discount_rate,
        base_year=portfolio.base_year,
    )

    return AppliedECM(
        ecm=ecm,
        building=building,
        annual_energy_savings_kbtu=round(savings_kbtu),
        annual_energy_savings_pct=round(savings_pct_of_total, 2),
        annual_cost_savings=round(annual_cost_savings),
        annual_co2_savings_tons=round(co2_savings, 2),
        scope1_co2_savings_tons=round(scope1_co2, 2),
        scope2_co2_savings_tons=round(scope2_co2, 2),
        installed_cost=round(installed_cost),
        net_cost_after_incentives=round(net_cost),
        quantity=units,
        **metrics,
    )


# ---------------------------------------------------------------------------
# Portfolio-level API
# ---------------------------------------------------------------------------

def apply_ecms_to_portfolio(
    portfolio: "PortfolioInput",
    normalized_buildings: list["NormalizedEnergy"],
    ecm_database: list["ECMRecord"],
    include_renewables: bool = True,
    include_electrification: bool = True,
) -> list["AppliedECM"]:
    """Return one AppliedECM per (building, ECM) pair across the portfolio.

    Each building is filtered independently using its own budget tier.
    Interaction effects are NOT applied here; call apply_interaction_effects()
    on the returned list when needed.
    """
    from src.ecm_database import filter_ecms

    all_applied: list[AppliedECM] = []
    for building, normalized in zip(portfolio.buildings, normalized_buildings):
        filtered = filter_ecms(
            building,
            ecm_database,
            budget_tier=building.budget_tier,
            include_renewables=include_renewables,
            include_electrification=include_electrification,
        )
        for ecm in filtered:
            applied = calculate_ecm_financials(ecm, building, normalized, portfolio)
            all_applied.append(applied)

    return all_applied


def portfolio_financial_summary(applied_ecms: list["AppliedECM"]) -> dict:
    """Aggregate financial metrics across a list of AppliedECMs.

    Returns a dict with portfolio-level totals, per-phase breakdowns, and
    convenience flags (no-brainer count, positive-NPV count).
    """
    if not applied_ecms:
        return {
            "total_ecms": 0,
            "total_installed_cost": 0,
            "total_net_cost": 0,
            "total_annual_cost_savings": 0,
            "total_annual_co2_savings_tons": 0,
            "total_annual_energy_savings_kbtu": 0,
            "weighted_avg_payback": None,
            "total_npv": 0,
            "no_brainer_count": 0,
            "positive_npv_count": 0,
            "phase_counts": {1: 0, 2: 0, 3: 0},
            "phase_net_costs": {1: 0, 2: 0, 3: 0},
            "phase_annual_savings": {1: 0, 2: 0, 3: 0},
        }

    total_net_cost = sum(e.net_cost_after_incentives for e in applied_ecms)
    total_annual_savings = sum(e.annual_cost_savings for e in applied_ecms)

    # Weighted average payback (weighted by net cost)
    cost_weighted = sum(
        e.simple_payback_years * e.net_cost_after_incentives
        for e in applied_ecms
        if e.simple_payback_years < float("inf") and e.net_cost_after_incentives > 0
    )
    weighted_avg_payback = (
        cost_weighted / total_net_cost if total_net_cost > 0 else None
    )

    by_phase: dict[int, list[AppliedECM]] = {1: [], 2: [], 3: []}
    for e in applied_ecms:
        by_phase.setdefault(e.recommended_phase, []).append(e)

    return {
        "total_ecms": len(applied_ecms),
        "total_installed_cost": round(sum(e.installed_cost for e in applied_ecms)),
        "total_net_cost": round(total_net_cost),
        "total_annual_cost_savings": round(total_annual_savings),
        "total_annual_co2_savings_tons": round(
            sum(e.annual_co2_savings_tons for e in applied_ecms), 1
        ),
        "total_annual_energy_savings_kbtu": round(
            sum(e.annual_energy_savings_kbtu for e in applied_ecms)
        ),
        "weighted_avg_payback": (
            round(weighted_avg_payback, 1) if weighted_avg_payback is not None else None
        ),
        "total_npv": round(sum(e.npv for e in applied_ecms)),
        "no_brainer_count": sum(1 for e in applied_ecms if e.mac < 0),
        "positive_npv_count": sum(1 for e in applied_ecms if e.npv > 0),
        "phase_counts": {ph: len(ecms) for ph, ecms in by_phase.items()},
        "phase_net_costs": {
            ph: round(sum(e.net_cost_after_incentives for e in ecms))
            for ph, ecms in by_phase.items()
        },
        "phase_annual_savings": {
            ph: round(sum(e.annual_cost_savings for e in ecms))
            for ph, ecms in by_phase.items()
        },
    }


def project_cashflows(
    applied_ecms: list["AppliedECM"],
    portfolio: "PortfolioInput",
    horizon_years: int = 15,
) -> dict:
    """Project year-by-year cumulative cash flows and CO2 reduction.

    ECMs are assumed to start saving in their implementation_year.
    Returns a dict keyed by year with cumulative investment, cumulative
    savings, net cash position, and cumulative CO2 avoided.
    """
    base = portfolio.base_year
    years = list(range(base, base + horizon_years + 1))
    rows: dict[int, dict] = {y: {
        "investment": 0.0,
        "annual_savings": 0.0,
        "annual_co2_savings": 0.0,
    } for y in years}

    for ecm in applied_ecms:
        impl_year = max(base, min(ecm.implementation_year, base + horizon_years))
        rows[impl_year]["investment"] += ecm.net_cost_after_incentives
        for y in range(impl_year, base + horizon_years + 1):
            rows[y]["annual_savings"] += ecm.annual_cost_savings
            rows[y]["annual_co2_savings"] += ecm.annual_co2_savings_tons

    cumulative_investment = 0.0
    cumulative_savings = 0.0
    cumulative_co2 = 0.0
    result = {}
    for y in years:
        cumulative_investment += rows[y]["investment"]
        cumulative_savings += rows[y]["annual_savings"]
        cumulative_co2 += rows[y]["annual_co2_savings"]
        result[y] = {
            "investment_this_year": round(rows[y]["investment"]),
            "cumulative_investment": round(cumulative_investment),
            "annual_savings": round(rows[y]["annual_savings"]),
            "cumulative_savings": round(cumulative_savings),
            "net_cash_position": round(cumulative_savings - cumulative_investment),
            "annual_co2_savings_tons": round(rows[y]["annual_co2_savings"], 1),
            "cumulative_co2_avoided_tons": round(cumulative_co2, 1),
        }

    return result


def recalculate_financials(applied: AppliedECM, discount_rate: float = 0.06, base_year: int = 2024) -> None:
    """Re-derive payback/NPV/IRR/MAC/phase in-place after savings_pct adjustment.

    Called by the interaction engine after diminishing-return adjustments.
    """
    ecm = applied.ecm
    building = applied.building

    # Re-scale savings proportionally to the new pct
    if applied.pre_interaction_savings_pct > 0:
        scale = applied.annual_energy_savings_pct / applied.pre_interaction_savings_pct
    else:
        scale = 1.0

    adjusted_kbtu = applied.annual_energy_savings_kbtu * scale
    adjusted_cost_savings = applied.annual_cost_savings * scale
    adjusted_co2 = applied.annual_co2_savings_tons * scale

    applied.annual_energy_savings_kbtu = round(adjusted_kbtu)
    applied.annual_cost_savings = round(adjusted_cost_savings)
    applied.annual_co2_savings_tons = round(adjusted_co2, 2)
    applied.scope1_co2_savings_tons = round(applied.scope1_co2_savings_tons * scale, 2)
    applied.scope2_co2_savings_tons = round(applied.scope2_co2_savings_tons * scale, 2)

    metrics = _compute_metrics(
        savings_kbtu=adjusted_kbtu,
        savings_pct_of_total=applied.annual_energy_savings_pct,
        annual_cost_savings=adjusted_cost_savings,
        co2_savings_tons=adjusted_co2,
        net_cost=applied.net_cost_after_incentives,
        annual_maintenance=applied.annual_maintenance,
        installed_cost=applied.installed_cost,
        useful_life_years=ecm.useful_life_years,
        discount_rate=discount_rate,
        base_year=base_year,
    )

    for k, v in metrics.items():
        setattr(applied, k, v)
