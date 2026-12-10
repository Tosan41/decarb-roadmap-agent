"""
German financial engine (spec §2.1, §7 item 3). All amounts in EUR.

- BEG subsidy is deducted from installed cost before payback/NPV.
- iSFP bonus adds 5 percentage points on eligible measures when the building
  has an individueller Sanierungsfahrplan — since 21 Jul 2026 only on eligible
  cost above €30,000 (BEG EM, BAFA).
- The BEHG / EU ETS 2 CO₂ price is applied year by year to saved gas/oil/LPG unless it is
  switched off or already inside the tariff; payback, NPV and MAC reflect it. Measures are
  ranked and stacked on a fixed reference path instead (see src/carbon.py).
"""

from __future__ import annotations

import math
from dataclasses import dataclass
from typing import Optional

from src.de.constants import (
    BEG_HEATING_BONUSES, BEG_MAX_RATE, CO2_PRICED_CARRIERS, EF_KG_PER_KWH,
    ISFP_BONUS_PCT, ISFP_MIN_INVESTMENT_EUR, co2_price_eur_per_t,
)
from src.de.models import GermanBuilding, GermanECM, HeatingSystem
from src.de.normalization import carrier_price, reference_carbon_saving

HEAT_PUMP_IDS = {"ECM-DE-H06", "ECM-DE-H07"}
PAYBACK_HORIZON_YEARS = 50


@dataclass
class Subsidy:
    rate_pct: float          # BEG rate incl. bonuses, before iSFP
    beg_eur: float
    isfp_eur: float

    @property
    def total_eur(self) -> float:
        return self.beg_eur + self.isfp_eur


def _speed_bonus_eligible(b: GermanBuilding) -> bool:
    """Klimageschwindigkeitsbonus: owner-occupiers replacing oil/LPG heating,
    or gas heating that is at least 20 years old."""
    if not b.owner_occupied_residential:
        return False
    if b.heating_system in (HeatingSystem.OIL_BOILER, HeatingSystem.LPG_BOILER):
        return True
    return b.heating_system in (HeatingSystem.GAS_BOILER, HeatingSystem.GAS_CONDENSING) \
        and b.boiler_age_years >= 20


def beg_rate(ecm: GermanECM, b: GermanBuilding, selected_ids: set[str]) -> float:
    """BEG rate in % (base + bonuses, capped), excluding the iSFP bonus."""
    if ecm.beg_funding_rate <= 0:
        return 0.0
    rate = ecm.beg_funding_rate
    if ecm.beg_rate_with_heat_pump and selected_ids & HEAT_PUMP_IDS:
        rate = max(rate, ecm.beg_rate_with_heat_pump)
    if "efficiency" in ecm.beg_bonuses and b.heat_pump_efficiency_bonus:
        rate += BEG_HEATING_BONUSES["efficiency"]
    if "speed" in ecm.beg_bonuses and _speed_bonus_eligible(b):
        rate += BEG_HEATING_BONUSES["speed"]
    if "income" in ecm.beg_bonuses and b.owner_occupied_residential and b.income_bonus_eligible:
        rate += BEG_HEATING_BONUSES["income"]
    return min(rate, BEG_MAX_RATE)


def calculate_subsidy(
    ecm: GermanECM, b: GermanBuilding, installed_cost: float, selected_ids: set[str],
) -> Subsidy:
    if not b.is_germany:                 # German grants never apply elsewhere
        return Subsidy(0.0, 0.0, 0.0)
    rate = beg_rate(ecm, b, selected_ids)
    eligible = installed_cost * ecm.beg_funded_share
    isfp_pct = 0.0
    if ecm.isfp_bonus and b.has_isfp and rate > 0:
        isfp_pct = min(ISFP_BONUS_PCT, BEG_MAX_RATE - rate)
    return Subsidy(
        rate_pct=rate,
        beg_eur=eligible * rate / 100.0,
        isfp_eur=max(0.0, eligible - ISFP_MIN_INVESTMENT_EUR) * isfp_pct / 100.0,
    )


def annual_savings_eur(
    delta_kwh: dict[str, float],
    b: GermanBuilding,
    year: int,
    co2_escalation: Optional[float],
    pv_export_kwh: float = 0.0,
    feed_in_eur: float = 0.0,
) -> tuple[float, float]:
    """(energy + CO₂ levy savings, of which CO₂ levy) in € for one calendar year.

    delta_kwh: carrier → kWh/yr saved (negative = additional consumption).
    """
    energy = sum(kwh * carrier_price(c, b) for c, kwh in delta_kwh.items() if kwh)
    from src.de.normalization import site_carbon_levy
    levy = site_carbon_levy(delta_kwh, b, year, co2_escalation)
    return energy + levy + pv_export_kwh * feed_in_eur, levy


def _irr(cashflows: list[float]) -> Optional[float]:
    if not cashflows or cashflows[0] >= 0 or sum(cashflows) <= 0:
        return None

    def npv(r: float) -> float:
        return sum(cf / (1.0 + r) ** t for t, cf in enumerate(cashflows))

    lo, hi = 0.0, 5.0
    for _ in range(80):
        mid = (lo + hi) / 2.0
        if npv(mid) > 0:
            lo = mid
        else:
            hi = mid
    return (lo + hi) / 2.0


@dataclass
class Metrics:
    yr1_savings_eur: float
    yr1_co2_levy_eur: float
    annual_maintenance_eur: float
    simple_payback_years: float
    npv_eur: float
    irr: Optional[float]
    mac_eur_per_t: float
    ranking_mac_eur_per_t: float
    ranking_npv_eur: float
    lifetime_net_savings_eur: float


def compute_metrics(
    *,
    net_cost: float,
    installed_cost: float,
    maintenance_pct: float,
    delta_kwh: dict[str, float],
    pv_export_kwh: float,
    feed_in_eur: float,
    annual_co2_t: float,
    useful_life: int,
    implementation_year: int,
    discount_rate: float,
    co2_escalation: Optional[float],
    b: GermanBuilding,
) -> Metrics:
    maintenance = installed_cost * maintenance_pct

    def net_flow(t: int) -> tuple[float, float, float]:
        gross, levy = annual_savings_eur(
            delta_kwh, b, implementation_year + t - 1, co2_escalation, pv_export_kwh, feed_in_eur
        )
        return gross - maintenance, gross, levy

    flows = [net_flow(t) for t in range(1, max(useful_life, PAYBACK_HORIZON_YEARS) + 1)]
    life_flows = [f[0] for f in flows[:useful_life]]

    npv = -net_cost + sum(cf / (1.0 + discount_rate) ** t for t, cf in enumerate(life_flows, 1))
    # NPV on the fixed reference CO₂ path: ranks and stacks measures, so that a carbon-price
    # assumption (path, on/off, tariff status) cannot change a package or its energy.
    npv_ref = -net_cost + sum(
        (annual_savings_eur(delta_kwh, b, 0, None, pv_export_kwh, feed_in_eur)[0] - maintenance
         + reference_carbon_saving(delta_kwh, b, implementation_year + t - 1))
        / (1.0 + discount_rate) ** t for t in range(1, useful_life + 1))

    # Simple payback with escalating CO₂ cost (undiscounted, interpolated)
    payback = math.inf
    if net_cost <= 0:
        payback = 0.0
    else:
        cum = 0.0
        for t, (cf, _, _) in enumerate(flows, 1):
            if cf > 0 and cum + cf >= net_cost:
                payback = t - 1 + (net_cost - cum) / cf
                break
            cum += cf

    lifetime_net = sum(life_flows)
    lifetime_co2 = annual_co2_t * useful_life
    # MAC = (net cost − present value of lifetime savings) / lifetime CO₂ = −NPV / lifetime CO₂
    ranking_mac = -npv_ref / lifetime_co2 if lifetime_co2 > 0.1 else 99_999.0
    mac = -npv / lifetime_co2 if lifetime_co2 > 0.1 else 99_999.0

    return Metrics(
        yr1_savings_eur=flows[0][1],
        yr1_co2_levy_eur=flows[0][2],
        annual_maintenance_eur=maintenance,
        simple_payback_years=payback,
        npv_eur=npv,
        irr=_irr([-net_cost] + life_flows),
        mac_eur_per_t=mac,
        ranking_mac_eur_per_t=ranking_mac,
        ranking_npv_eur=npv_ref,
        lifetime_net_savings_eur=lifetime_net,
    )
