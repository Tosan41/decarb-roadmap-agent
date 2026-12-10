"""
Carbon cost and the financial reconciliation — one calculation for app, memo and Excel.

Three layers, always shown separately:

  base        energy savings at the tariffs as entered (less maintenance in payback by
              measure and in NPV) — no carbon cost added by Veridis
  regulatory  Germany: the BEHG / EU ETS 2 cost on saved gas, oil and LPG that the tariff
              does not already contain (src/de/normalization.added_carbon_price).
              US: none is modelled
  internal    an optional, user-defined internal carbon price. A planning sensitivity:
              never part of the headline payback or NPV

base + regulatory = the headline financial case, which MAC also reflects. Measures are ranked
and stacked on a fixed reference CO₂ path instead (AppliedECM.ranking_npv), so a carbon-price
assumption cannot change a package, its energy, its emissions or its procurement MWh.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Optional

from src.models import Locale

SCOPE_1, SCOPE_1_2 = "scope1", "scope1_2"
SCOPE_LABELS = {SCOPE_1: "Scope 1 only (on-site fuels)",
                SCOPE_1_2: "Scope 1 and Scope 2 (fuels, electricity, district heat)"}


@dataclass(frozen=True)
class InternalCarbonPrice:
    """User-defined internal carbon price per tonne CO₂e (metric), in the roadmap currency."""
    price: float
    start_year: int
    end_year: int
    source: str
    escalation: float = 0.0          # per tonne, per year after start_year
    scopes: str = SCOPE_1
    currency: str = "EUR"

    def __post_init__(self):
        if self.price <= 0:
            raise ValueError("Internal carbon price must be greater than 0")
        if self.escalation < 0:
            raise ValueError("Internal carbon price escalation must not be negative")
        if self.end_year < self.start_year:
            raise ValueError("Internal carbon price: the last year must not be before the first year")
        if self.scopes not in SCOPE_LABELS:
            raise ValueError(f"Internal carbon price scopes must be one of {list(SCOPE_LABELS)}")
        if not (self.source or "").strip():
            raise ValueError("Internal carbon price needs a source or basis "
                             "(e.g. “Company policy, board paper May 2026”)")

    def at(self, year: int) -> float:
        if not self.start_year <= year <= self.end_year:
            return 0.0
        return self.price + self.escalation * (year - self.start_year)

    @property
    def unit(self) -> str:
        return f"{self.currency}/tCO₂e"

    def describe(self) -> str:
        sym = {"EUR": "€", "USD": "$"}.get(self.currency, self.currency + " ")
        rise = f", rising {sym}{self.escalation:g}/t per year" if self.escalation else ", flat"
        return (f"{sym}{self.price:g}/tCO₂e (metric){rise}, {self.start_year}–{self.end_year}, "
                f"{SCOPE_LABELS[self.scopes]}. Source: {self.source}")


# ---------------------------------------------------------------------------
# Per-measure cash-flow parts
# ---------------------------------------------------------------------------

def _is_european(e) -> bool:
    return hasattr(e, "energy_delta_kwh")


def net_capex(e) -> float:
    """Gross capex less estimated incentives, if they are realised."""
    if _is_european(e):
        return max(0.0, e.installed_cost - e.beg_subsidy_eur - e.isfp_bonus_eur)
    return e.net_cost_after_incentives


def base_annual(e) -> float:
    """Annual savings before carbon cost, at the tariffs as entered."""
    if _is_european(e):
        from src.de.normalization import carrier_price
        return (sum(k * carrier_price(c, e.building) for c, k in e.energy_delta_kwh.items() if k)
                + e.pv_export_kwh * e.feed_in_eur_per_kwh)
    return e.annual_cost_savings_exact if e.annual_cost_savings_exact is not None \
        else e.annual_cost_savings


def maintenance(e) -> float:
    return e.installed_cost * (e.maintenance_pct if _is_european(e) else e.ecm.annual_maintenance_pct)


def fossil_t(e) -> float:
    """Tonnes/yr saved on the fuels that carry a carbon charge (gas, oil, LPG)."""
    if not _is_european(e):
        return 0.0
    from src.de.constants import CO2_PRICED_CARRIERS
    from src.de.normalization import emission_factor
    return sum(e.energy_delta_kwh.get(c, 0.0) * emission_factor(c, e.building)
               for c in CO2_PRICED_CARRIERS if e.energy_delta_kwh.get(c)) / 1000.0


def scope_t(e) -> tuple[float, float]:
    """Scope 1 and Scope 2 tonnes/yr saved, unrounded, as the workbook computes them."""
    if _is_european(e):
        return e.scope1_co2_savings_tons, e.scope2_co2_savings_tons
    from src.egrid import EGRID_SUBREGIONS, STATE_TO_SUBREGION
    ef = EGRID_SUBREGIONS[STATE_TO_SUBREGION.get(e.building.state, "RFCW")]["ef"]
    return e.gas_therms_saved * 0.00531, e.elec_kwh_saved / 1000 * ef


def regulatory_saving(e, portfolio, year: int) -> float:
    if not _is_european(e):
        return 0.0
    from src.de.normalization import site_carbon_levy
    return site_carbon_levy(e.energy_delta_kwh, e.building, year, portfolio.regulatory_escalation)


def internal_topup(building, portfolio, year: int) -> float:
    """Internal price on a tonne of charged fuel: only the part above the regulatory carbon
    cost already paid for that tonne (added by Veridis, or inside the tariff)."""
    icp = portfolio.internal_carbon
    if icp is None:
        return 0.0
    if hasattr(building, "heating_carrier"):
        from src.de.normalization import carbon_price_already_paid
        return max(0.0, icp.at(year) - carbon_price_already_paid(
            building, year, portfolio.regulatory_escalation))
    return icp.at(year)


def internal_saving(e, portfolio, year: int) -> float:
    icp = portfolio.internal_carbon
    if icp is None or icp.at(year) <= 0:
        return 0.0
    f = fossil_t(e)
    s1, s2 = scope_t(e)
    v = f * internal_topup(e.building, portfolio, year) + (s1 - f) * icp.at(year)
    if icp.scopes == SCOPE_1_2:
        v += s2 * icp.at(year)
    return v


# ---------------------------------------------------------------------------
# Reconciliation
# ---------------------------------------------------------------------------

@dataclass
class FinancialCase:
    """Gross → incentives → net, and base → + regulatory → headline → + sensitivity."""
    gross: float = 0.0
    incentives: float = 0.0
    net: float = 0.0
    annual_base: float = 0.0          # each measure's first year
    annual_reg: float = 0.0
    annual_icp: float = 0.0
    target_base: float = 0.0          # in the target year, measures still within their life
    target_reg: float = 0.0
    target_icp: float = 0.0
    npv_base: float = 0.0
    npv_reg: float = 0.0
    npv_icp: float = 0.0

    @property
    def annual(self) -> float:
        return self.annual_base + self.annual_reg

    @property
    def npv(self) -> float:
        return self.npv_base + self.npv_reg

    def payback(self, *, reg: bool = True, icp: bool = False, gross: bool = False) -> Optional[float]:
        """Simple payback: capex ÷ year-1 savings (None when there are no savings)."""
        a = self.annual_base + (self.annual_reg if reg else 0) + (self.annual_icp if icp else 0)
        return (self.gross if gross else self.net) / a if a > 0 else None

    def rows(self, target_year: int) -> list[tuple[str, str, list]]:
        """(label, kind, [base, +regulatory, headline, +internal, with internal])."""
        p0, p1, p2 = self.payback(reg=False), self.payback(), self.payback(icp=True)
        d = lambda a, b: None if a is None or b is None else b - a          # noqa: E731
        line = lambda b, r, i: [b, r, b + r, i, b + r + i]                  # noqa: E731
        return [
            ("Annual savings, year 1", "money", line(self.annual_base, self.annual_reg, self.annual_icp)),
            (f"Annual savings in {target_year}", "money",
             line(self.target_base, self.target_reg, self.target_icp)),
            ("Simple payback on net capex", "years", [p0, d(p0, p1), p1, d(p1, p2), p2]),
            ("NPV over measure lives", "money", line(self.npv_base, self.npv_reg, self.npv_icp)),
        ]

    def to_dict(self) -> dict:
        return {**{k: round(v, 2) for k, v in self.__dict__.items()},
                "annual_headline": round(self.annual, 2), "npv_headline": round(self.npv, 2),
                "payback_base": self.payback(reg=False), "payback_headline": self.payback(),
                "payback_with_internal_price": self.payback(icp=True)}


COLUMNS = ["Base case (tariffs as entered)", "Add: regulatory CO₂ cost", "Financial case",
           "Add: internal carbon price (sensitivity)", "With sensitivity"]


def financial_case(measures, portfolio, incentives: Optional[float] = None) -> FinancialCase:
    r, ty = portfolio.discount_rate, portfolio.target_year
    fc = FinancialCase()
    for e in measures:
        y0, life = e.implementation_year, e.ecm.useful_life_years
        base, maint, net = base_annual(e), maintenance(e), net_capex(e)
        fc.gross += e.installed_cost
        fc.net += net
        fc.annual_base += base
        fc.annual_reg += regulatory_saving(e, portfolio, y0)
        fc.annual_icp += internal_saving(e, portfolio, y0)
        if y0 <= ty < y0 + life:
            fc.target_base += base
            fc.target_reg += regulatory_saving(e, portfolio, ty)
            fc.target_icp += internal_saving(e, portfolio, ty)
        fc.npv_base -= net
        for t in range(1, life + 1):
            df = (1.0 + r) ** t
            fc.npv_base += (base - maint) / df
            fc.npv_reg += regulatory_saving(e, portfolio, y0 + t - 1) / df
            fc.npv_icp += internal_saving(e, portfolio, y0 + t - 1) / df
    fc.incentives = fc.gross - fc.net if incentives is None else incentives
    if incentives is not None:
        fc.net = max(0.0, fc.gross - incentives)
    return fc


def full_case(rm) -> FinancialCase:
    return financial_case(rm.all_ecms, rm.portfolio)


def funded_case(rm) -> Optional[FinancialCase]:
    fp = rm.funded_package
    return None if fp is None else financial_case(fp.funded_measures, rm.portfolio)


# ---------------------------------------------------------------------------
# Assumptions in words — same rows in app, memo, Excel and the scenario file
# ---------------------------------------------------------------------------

@dataclass
class CarbonAssumption:
    item: str
    value: str
    status: str          # Regulation / Planning assumption / Input / Not modelled
    source: str = ""


def carbon_assumptions(rm) -> list[CarbonAssumption]:
    p = rm.portfolio
    out: list[CarbonAssumption] = []
    if p.locale == Locale.DE:
        from src.de.constants import (
            CO2_PRICE_BASE_EUR_PER_T, CO2_PRICE_BASE_YEAR, CO2_PRICE_CAP_EUR_PER_T, CO2_PRICE_SOURCE,
        )
        from src.de.normalization import tariff_status_text
        german = [b for b in p.buildings if b.is_germany]
        gas = [b for b in german if b.heating_carrier == "natural_gas"]
        if gas:
            from src.de.constants import EF_GAS_HS, EF_GAS_SOURCE
            from src.de.normalization import gas_input_text
            out.append(CarbonAssumption("Natural gas emission factor",
                                        f"{EF_GAS_HS:.8f} kg CO₂ per billed kWh (gross, Hs)",
                                        "Regulation", EF_GAS_SOURCE))
            out += [CarbonAssumption(f"Gas input — {b.name}", gas_input_text(b), "Input",
                                     "Basis as entered for the site") for b in gas]
        if german:
            if p.carbon_cost_enabled:
                out += [
                    CarbonAssumption("Regulatory CO₂ cost (BEHG, gas/oil/LPG)",
                                     "€65/tCO₂ in 2026 and 2027, where the tariff does not already include it",
                                     "Regulation", CO2_PRICE_SOURCE),
                    CarbonAssumption(
                        f"CO₂ price after {CO2_PRICE_BASE_YEAR} (EU ETS 2)",
                        f"€{CO2_PRICE_BASE_EUR_PER_T:.0f}/tCO₂ + €{p.co2_price_escalation_eur:g}/t per year, "
                        f"capped at €{CO2_PRICE_CAP_EUR_PER_T:.0f}/t", "Planning assumption",
                        "Veridis input; the EU ETS 2 price from 2028 is set by the market and not known"),
                ]
            else:
                out.append(CarbonAssumption("Regulatory CO₂ cost (BEHG, gas/oil/LPG)",
                                            "Excluded from this run", "Input", "Switched off by the user"))
            out += [CarbonAssumption(f"Fuel tariff — {b.name}", tariff_status_text(b), "Input",
                                     "Fuel price as entered for the site") for b in german]
            out.append(CarbonAssumption(
                "Electricity and district heat", "No separate CO₂ cost added", "Not modelled",
                "EU ETS cost is already inside these tariffs"))
        for b in p.buildings:
            if not b.is_germany:
                s = b.local_inputs.carbon_price
                out.append(CarbonAssumption(
                    f"Site carbon price — {b.name}",
                    ("No carbon price supplied" if s is None else
                     f"{s.value:g}/tCO₂ flat, site currency" if p.carbon_cost_enabled else "Excluded from this run"),
                    "Not modelled" if s is None else "Input", s.source if s else ""))
    else:
        out.append(CarbonAssumption("Regulatory CO₂ cost", "None added", "Not modelled",
                                    "No regulatory carbon price is modelled for US sites. If a tariff "
                                    "contains a state or regional carbon charge, it is in the base case."))
    icp = p.internal_carbon
    out.append(CarbonAssumption(
        "Internal carbon price (sensitivity)", icp.describe().split(" Source: ")[0] if icp else "Not used",
        "Planning assumption" if icp else "Not modelled", icp.source if icp else ""))
    if icp and p.locale == Locale.DE:
        out.append(CarbonAssumption("Overlap rule", "On charged fuels only the part of the internal price above "
                                    "the regulatory cost already paid is counted", "Method", "Prevents double counting"))
    return out
