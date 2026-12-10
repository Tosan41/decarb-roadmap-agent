"""
Portfolio financial highlights for the executive memo (both locales).

20-year NPV: investments in each measure's implementation year and savings over
its useful life, discounted to the base year at the portfolio discount rate.
For Germany, savings include the CO₂ cost added to the tariff at each year's price.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date
from typing import Optional

from src.models import DecarbRoadmap, Locale


@dataclass
class Highlights:
    gross_investment: float
    net_investment: float
    incentives: float
    annual_savings_yr1: float          # all measures, first full year each, incl. CO₂ levy
    energy_savings: float              # excl. CO₂ levy (DE); equals annual savings for US
    levy_avoided_now: float            # DE: at the current year's CO₂ price
    levy_avoided_target: float         # DE: at the target year's CO₂ price
    simple_payback_years: float
    npv_20yr: float
    co2_cost_no_action: float          # DE: baseline levy, current year → target year
    exposure_from: int
    exposure_to: int
    horizon_years: int


def _flow(e, year: int, portfolio) -> float:
    """Net savings of one measure in a calendar year (0 outside its life)."""
    if year < e.implementation_year or year >= e.implementation_year + e.ecm.useful_life_years:
        return 0.0
    if hasattr(e, "energy_delta_kwh"):          # German measure
        from src.de.financial import annual_savings_eur
        gross, _ = annual_savings_eur(e.energy_delta_kwh, e.building, year,
                                      portfolio.regulatory_escalation,
                                      e.pv_export_kwh, e.feed_in_eur_per_kwh)
        return gross - e.annual_maintenance
    return e.annual_cost_savings - e.annual_maintenance


def compute_highlights(rm: DecarbRoadmap, horizon: int = 20,
                       as_of: Optional[date] = None) -> Highlights:
    p = rm.portfolio
    as_of = as_of or date.today()
    r = p.discount_rate
    de = p.locale == Locale.DE

    npv = 0.0
    for y in range(p.base_year + 1, p.base_year + horizon + 1):
        t = y - p.base_year
        flow = sum(_flow(e, y, p) for e in rm.all_ecms)
        capex = sum(e.net_cost_after_incentives for e in rm.all_ecms if e.implementation_year == y)
        npv += (flow - capex) / (1 + r) ** t

    annual = sum(e.annual_cost_savings for e in rm.all_ecms)
    levy_now = levy_target = no_action = 0.0
    energy = annual
    y0 = max(as_of.year, p.base_year)
    if de:
        from src.de.normalization import carrier_totals, site_carbon_levy
        esc = p.regulatory_escalation
        saved = lambda y: sum(site_carbon_levy(e.energy_delta_kwh, e.building, y, esc)  # noqa: E731
                              for e in rm.all_ecms)
        energy = annual - sum(e.co2_cost_savings_yr1_eur for e in rm.all_ecms)
        levy_now, levy_target = saved(as_of.year), saved(p.target_year)
        by_name = {b.name: b for b in p.buildings}
        no_action = sum(site_carbon_levy(carrier_totals(n.end_use_kwh), by_name[n.building_name], y, esc)
                        for n in rm.normalized_buildings for y in range(y0, p.target_year + 1))

    return Highlights(
        gross_investment=rm.total_installed_cost,
        net_investment=rm.total_net_cost,
        incentives=rm.total_installed_cost - rm.total_net_cost,
        annual_savings_yr1=annual,
        energy_savings=energy,
        levy_avoided_now=levy_now,
        levy_avoided_target=levy_target,
        simple_payback_years=rm.total_net_cost / annual if annual > 0 else float("inf"),
        npv_20yr=npv,
        co2_cost_no_action=no_action,
        exposure_from=y0,
        exposure_to=p.target_year,
        horizon_years=horizon,
    )
