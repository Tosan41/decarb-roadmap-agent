"""
US federal solar credit (§48E clean electricity investment credit) — an eligibility test.

No technology gets a blanket percentage. On-site solar electricity gets a credit only when
the facts entered for the project support one; otherwise the base case uses $0 and says
"Eligibility unverified". No other technology gets a modelled federal credit.

Rules used (read 10 Dec 2026):
- IRS Instructions for Form 3468 (2025), Part V and "Increased Credit Amount Statement":
  6% base rate; 30% if max net output < 1 MW AC, or construction began before 29 Jan 2023,
  or prevailing wage & apprenticeship (PWA) rules are met. Credit on the qualified investment.
- Notice 2025-42: construction beginning after 4 Jul 2026 → no credit if placed in service
  after 31 Dec 2027; continuity safe harbor = four calendar years after the start year.
- Notice 2026-15: prohibited foreign entity (PFE) rules; material assistance applies to
  construction beginning after 31 Dec 2025 (§48E(b)(6)).

A credit is applied AFTER measures are selected, phased and given a year, so eligibility
facts never change the measures, the schedule or the MWh to procure.
"""

from __future__ import annotations

from dataclasses import dataclass, field, replace
from datetime import date
from typing import Optional

from src.carbon import CarbonAssumption, financial_case

ELIGIBLE, UNVERIFIED, INELIGIBLE = (
    "Eligible on the facts entered", "Eligibility unverified", "Not eligible")
BASE_RATE, FULL_RATE = 0.06, 0.30

START_CUTOFF = date(2026, 7, 4)          # construction beginning after this date…
SERVICE_CUTOFF = date(2027, 12, 31)      # …must be in service by this date
PFE_MATERIAL_FROM = date(2025, 12, 31)   # construction beginning after → material-assistance test
PWA_FROM = date(2023, 1, 29)
SECTION_48E_FROM = date(2025, 1, 1)      # placed in service on or after
CONTINUITY_YEARS = 4

SOURCE = ("§48E: IRS Instructions for Form 3468 (2025), Part V; Notice 2025-42 (dates); "
          "Notice 2026-15 (foreign entities)")
SOURCE_URLS = ("irs.gov/instructions/i3468", "irs.gov/pub/irs-drop/n-25-42.pdf",
               "irs.gov/pub/irs-drop/n-26-15.pdf")

# On-site solar electricity — the only measures this test covers
SOLAR_PV = {"REN-001", "REN-002", "REN-008", "REN-016", "REN-017"}

# Other technologies that earlier versions gave the solar 30%. Each gets $0 here.
_HP = ("No federal credit applied: the solar provision does not cover air-source or process heat "
       "pumps and other electrification")
_GHP = ("No federal credit applied: ground-source heat pumps fall under §48 geothermal heat pump "
        "property, a separate test Veridis does not model")
_WIND = ("No federal credit applied: wind has its own §48E test (the same 4 Jul 2026 and 31 Dec 2027 "
         "dates apply) that Veridis does not model")
_EVSE = "No federal credit applied: §30C ended for property placed in service after 30 Jun 2026"
_EV = "No federal credit applied: §45W ended for vehicles acquired after 30 Sep 2025"
_SOLAR_HEAT = ("No federal credit applied: solar heating is §48 property, which Form 3468 allows only if "
               "construction began before 2025 (0% after 15 Jun 2025 for process heat)")
_SEPARATE = "No federal credit applied: it falls under a separate provision Veridis does not model"
OTHER_TECH = {
    **dict.fromkeys(("HVC-011", "HVC-014", "ELC-001", "ELC-002", "ELC-014", "ELC-016", "PRC-004",
                     "PRC-012"), _HP),
    **dict.fromkeys(("HVC-012", "ELC-011"), _GHP),
    **dict.fromkeys(("REN-006", "REN-013"), _WIND),
    **dict.fromkeys(("REN-007", "ELC-006"), _EVSE),
    **dict.fromkeys(("ELC-004", "ELC-007"), _EV),
    **dict.fromkeys(("REN-015", "REN-018", "WTR-014"), _SOLAR_HEAT),
    # Storage has its own §48E section (not the wind/solar cut-off); fuel cells, CHP, microgrids too
    **dict.fromkeys(("REN-003", "REN-012", "REN-014", "CHP-003", "CHP-007", "CHP-008"), _SEPARATE),
}

# What the app cannot determine, whatever is entered
OPEN_CHECKS = (
    "Who claims the credit: the taxpayer must own the system, be able to depreciate it and not be a "
    "specified foreign or foreign-influenced entity (Notice 2026-15).",
    "Material assistance from a prohibited foreign entity: the project's cost ratio must reach the "
    "§7701(a)(52) threshold (40% for construction beginning in 2026), usually shown with supplier "
    "certifications.",
    "Construction start: physical work of a significant nature, or the 5% safe harbor for solar up to "
    "1.5 MW AC, and continuous work afterwards (Notice 2025-42).",
    "Qualified investment: excludes the building's structure; financing with tax-exempt bonds reduces "
    "the credit by up to 15%; a tax-exempt owner claiming direct payment meets extra rules.",
    "Bonus credits (domestic content, energy community, low-income) are not modelled.",
)


@dataclass(frozen=True)
class FederalSolarInputs:
    """Facts entered for the solar project. None = not known."""
    construction_start: Optional[date] = None
    placed_in_service: Optional[date] = None
    under_1mw_ac: Optional[bool] = None          # maximum net output below 1 MW AC
    pwa_met: Optional[bool] = None               # wage & apprenticeship rules (or their exceptions)
    taxpayer_eligible: Optional[bool] = None     # owner can claim; not a prohibited foreign entity
    no_foreign_assistance: Optional[bool] = None  # material-assistance test passed
    qualified_basis_pct: Optional[float] = None  # qualified investment, share of gross capex (0–1)
    # Sensitivity only — never in the base case
    sensitivity_rate: Optional[float] = None
    sensitivity_basis_pct: float = 1.0
    sensitivity_source: str = ""

    def __post_init__(self):
        for v, what in ((self.qualified_basis_pct, "Qualified investment"),
                        (self.sensitivity_rate, "Solar credit sensitivity"),
                        (self.sensitivity_basis_pct, "Sensitivity basis")):
            if v is not None and not 0 <= v <= 1:
                raise ValueError(f"{what} must be between 0% and 100%")
        if self.construction_start and self.placed_in_service \
                and self.placed_in_service < self.construction_start:
            raise ValueError("Solar placed-in-service date must not be before the construction start")


@dataclass(frozen=True)
class CreditAssessment:
    status: str
    rate: float = 0.0
    basis_pct: float = 0.0
    reasons: list = field(default_factory=list)

    @property
    def text(self) -> str:
        return self.status + (": " + "; ".join(self.reasons) if self.reasons else "")


def _misses_cutoff(start: date, service: date) -> bool:
    return start > START_CUTOFF and service > SERVICE_CUTOFF


def assess(f: Optional[FederalSolarInputs], roadmap_year: Optional[int] = None) -> CreditAssessment:
    """§48E eligibility on the facts entered. ``roadmap_year`` = the year the roadmap installs the
    measure: a credit that the roadmap's own schedule would forfeit is not counted."""
    if f is None:
        return CreditAssessment(UNVERIFIED, reasons=["no project facts entered"])
    start, svc = f.construction_start, f.placed_in_service

    # 1. Facts that rule the credit out
    no = []
    if f.taxpayer_eligible is False:
        no.append("the owner cannot claim the credit or is a prohibited foreign entity")
    if svc and svc < SECTION_48E_FROM:
        no.append("placed in service before 2025, so §48E does not apply")
    if start and svc and _misses_cutoff(start, svc):
        no.append(f"construction starts after 4 Jul 2026 and service starts {svc:%d %b %Y}, after the "
                  "31 Dec 2027 deadline")
    if start and start > PFE_MATERIAL_FROM and f.no_foreign_assistance is False:
        no.append("material assistance from a prohibited foreign entity")
    if no:
        return CreditAssessment(INELIGIBLE, reasons=no)

    # 2. Facts still missing
    miss = [t for v, t in (
        (start, "construction-start date"), (svc, "placed-in-service date"),
        (f.taxpayer_eligible, "owner's eligibility to claim"),
        (f.qualified_basis_pct, "qualified investment")) if v is None]
    if (start is None or start > PFE_MATERIAL_FROM) and f.no_foreign_assistance is None:
        miss.append("foreign-entity material-assistance test")
    rate = None
    if f.under_1mw_ac or f.pwa_met or (start and start < PWA_FROM):
        rate = FULL_RATE
    elif f.under_1mw_ac is False and f.pwa_met is False:
        rate = BASE_RATE
    else:
        miss.append("size below 1 MW AC, or wage and apprenticeship status")
    if miss:
        return CreditAssessment(UNVERIFIED, reasons=["missing " + ", ".join(miss)])

    # 3. Timing that the facts leave open, or that the roadmap's own schedule contradicts
    open_ = []
    if svc.year > start.year + CONTINUITY_YEARS:
        open_.append(f"more than {CONTINUITY_YEARS} calendar years from start to service: continuous "
                     "construction must be shown")
    elif roadmap_year and roadmap_year > svc.year:
        if _misses_cutoff(start, date(roadmap_year, 12, 31)) or \
                roadmap_year > start.year + CONTINUITY_YEARS:
            open_.append(f"the roadmap installs solar in {roadmap_year}, too late for the dates entered "
                         f"(in service {svc:%d %b %Y})")
    if open_:
        return CreditAssessment(UNVERIFIED, reasons=open_)
    why = ("below 1 MW AC" if f.under_1mw_ac else "wage and apprenticeship rules met" if f.pwa_met
           else "construction before 29 Jan 2023" if rate == FULL_RATE else
           "1 MW AC or more, wage and apprenticeship rules not met")
    return CreditAssessment(ELIGIBLE, rate, f.qualified_basis_pct,
                            [f"{rate:.0%} ({why}) on {f.qualified_basis_pct:.0%} of gross capex"])


def apply_federal_credit(a, portfolio):
    """The measure with its federal credit (solar only). Phase, year, savings and ranking keep
    the values they had without a credit."""
    if a.ecm.ecm_id not in SOLAR_PV:
        return a
    c = assess(portfolio.federal_solar, a.implementation_year)
    if c.rate <= 0 or c.basis_pct <= 0:
        return replace(a, federal_status=c.status)
    credit = round(min(a.installed_cost * c.basis_pct * c.rate, a.net_cost_after_incentives))
    from src.financial_engine import _compute_metrics
    net = round(a.net_cost_after_incentives - credit)
    usd = a.annual_cost_savings if a.annual_cost_savings_exact is None else a.annual_cost_savings_exact
    m = _compute_metrics(
        savings_kbtu=a.annual_energy_savings_kbtu, savings_pct_of_total=a.annual_energy_savings_pct,
        annual_cost_savings=usd, co2_savings_tons=a.annual_co2_savings_tons, net_cost=net,
        annual_maintenance=a.annual_maintenance, installed_cost=a.installed_cost,
        useful_life_years=a.ecm.useful_life_years, discount_rate=portfolio.discount_rate,
        base_year=portfolio.base_year)
    keep = {k: m[k] for k in ("simple_payback_years", "npv", "irr", "lcoe", "mac")}
    return replace(a, net_cost_after_incentives=net, federal_credit=a.net_cost_after_incentives - net,
                   federal_rate=c.rate, federal_basis_pct=c.basis_pct, federal_status=c.status,
                   ranking_npv=a.npv, **keep)


# ---------------------------------------------------------------------------
# Presentation — same rows in the app, memo, workbook and scenario file
# ---------------------------------------------------------------------------

def solar_measures(measures) -> list:
    return [a for a in measures if a.ecm.ecm_id in SOLAR_PV]


def federal_rows(rm) -> list[CarbonAssumption]:
    p = rm.portfolio
    solar = solar_measures(rm.all_ecms)
    out = []
    if not solar:
        out.append(CarbonAssumption("Federal solar credit (§48E)", "$0: no on-site solar in this roadmap",
                                    "Not applicable", SOURCE))
    for a in solar:
        c = assess(p.federal_solar, a.implementation_year)
        where = f", {a.building.name}" if len(p.buildings) > 1 else ""
        out.append(CarbonAssumption(
            f"Federal solar credit — {a.ecm.name}{where}",
            f"${a.federal_credit:,.0f} on ${a.installed_cost:,.0f} gross"
            + (f", about {a.quantity / 1000:,.0f} kW DC" if a.quantity and a.ecm.cost_unit == "Wdc" else "")
            + f", installed {a.implementation_year}"
            + (". " + "; ".join(c.reasons) if c.reasons else ""), c.status, SOURCE))
    f = p.federal_solar
    if solar and f is not None and f.sensitivity_rate:
        out.append(CarbonAssumption(
            "Solar credit sensitivity", f"{f.sensitivity_rate:.0%} of {f.sensitivity_basis_pct:.0%} of gross "
            "solar capex. Not in the base case", "User-entered sensitivity",
            f.sensitivity_source or "No source entered"))
    seen: dict[str, list[str]] = {}
    for a in rm.all_ecms:
        if a.ecm.ecm_id in OTHER_TECH:
            seen.setdefault(OTHER_TECH[a.ecm.ecm_id], []).append(a.ecm.name)
    for why, names in seen.items():
        out.append(CarbonAssumption("Other measures — " + ", ".join(sorted(set(names))), "$0. " + why,
                                    "Not modelled"))
    return out


def incentive_split(measures) -> tuple[float, float]:
    """(federal solar credit, utility rebates), both estimates."""
    fed = sum(a.federal_credit for a in measures)
    return fed, sum(a.installed_cost - a.net_cost_after_incentives for a in measures) - fed


def credit_sensitivity(measures, portfolio) -> Optional[dict]:
    """Base case and the user-entered solar credit, side by side. None = no sensitivity."""
    f = portfolio.federal_solar
    solar = solar_measures(measures)
    if f is None or not f.sensitivity_rate or not solar:
        return None
    fc = financial_case(measures, portfolio)
    gross = sum(a.installed_cost for a in solar)
    extra = sum(min(a.installed_cost * f.sensitivity_basis_pct * f.sensitivity_rate,
                    a.net_cost_after_incentives + a.federal_credit) - a.federal_credit for a in solar)
    net = fc.net - extra
    return {"solar_gross": gross, "extra_credit": extra, "net_base": fc.net, "net": net,
            "payback_base": fc.payback(), "payback": net / fc.annual if fc.annual > 0 else None,
            "npv_base": fc.npv, "npv": fc.npv + extra}


def sensitivity_rows(measures, portfolio, money) -> list[list[str]]:
    s = credit_sensitivity(measures, portfolio)
    if s is None:
        return []
    yrs = lambda v: "N/A" if v is None else f"{v:.1f} yr"       # noqa: E731
    return [["Added solar credit", money(0), money(round(s["extra_credit"]))],
            ["Net capex", money(round(s["net_base"])), money(round(s["net"]))],
            ["Payback on net capex", yrs(s["payback_base"]), yrs(s["payback"])],
            ["NPV over measure lives", money(round(s["npv_base"])), money(round(s["npv"]))]]


def views(rm) -> list[tuple[str, list]]:
    out = [("Full roadmap", list(rm.all_ecms))]
    if rm.funded_package is not None:
        out.insert(0, ("Funded Package", list(rm.funded_package.funded_measures)))
    return out


def fact_rows(f: Optional[FederalSolarInputs]) -> list[tuple[str, str]]:
    f = f or FederalSolarInputs()
    say = lambda v: "Not known" if v is None else "Yes" if v else "No"          # noqa: E731
    day = lambda v: "Not known" if v is None else f"{v:%d %b %Y}"               # noqa: E731
    return [("Construction starts", day(f.construction_start)), ("Placed in service", day(f.placed_in_service)),
            ("Below 1 MW AC", say(f.under_1mw_ac)), ("Wage and apprenticeship rules met", say(f.pwa_met)),
            ("Owner can claim; not a prohibited foreign entity", say(f.taxpayer_eligible)),
            ("Passes the foreign material-assistance test", say(f.no_foreign_assistance)),
            ("Qualified investment, share of gross solar capex",
             "Not known" if f.qualified_basis_pct is None else f"{f.qualified_basis_pct:.0%}")]


def federal_dict(rm) -> dict:
    f = rm.portfolio.federal_solar
    return {"facts": None if f is None else {
                k: (v.isoformat() if isinstance(v, date) else v) for k, v in vars(f).items()},
            "rows": [vars(r) for r in federal_rows(rm)],
            "estimates": {t: dict(zip(("federal_solar_credit", "utility_rebates"), incentive_split(ms)))
                          for t, ms in views(rm)},
            "sensitivity": {t: credit_sensitivity(ms, rm.portfolio) for t, ms in views(rm)},
            "checks_the_app_cannot_make": list(OPEN_CHECKS)}
