"""Federal solar credit (§48E): counted only where the facts support it."""
from datetime import date

import pytest

from src import carbon
from src.models import BuildingProfile, BuildingType, BudgetTier, ClimateZone, PortfolioInput
from src.orchestrator import run_decarb_analysis
from src.procurement_handoff import build_handoff
from src.us_credits import (
    ELIGIBLE, INELIGIBLE, OTHER_TECH, SOLAR_PV, UNVERIFIED, FederalSolarInputs, assess,
    credit_sensitivity, federal_rows, incentive_split,
)

AS_OF = date(2026, 12, 10)
OK = dict(construction_start=date(2026, 6, 1), placed_in_service=date(2028, 6, 1), under_1mw_ac=True,
          pwa_met=False, taxpayer_eligible=True, no_foreign_assistance=True, qualified_basis_pct=0.9)
ids = lambda rm: sorted(a.ecm.ecm_id for a in rm.all_ecms)          # noqa: E731
solar = lambda rm: [a for a in rm.all_ecms if a.ecm.ecm_id in SOLAR_PV]   # noqa: E731
mwh = lambda rm, v: build_handoff(rm, v)["totals"]["net_grid_demand_kwh"]  # noqa: E731


def F(**kw):
    return FederalSolarInputs(**{**OK, **kw})


def run(facts=None, budget=3_000_000):
    b = BuildingProfile(name="Office", building_type=BuildingType.OFFICE, climate_zone=ClimateZone.CZ_4A,
                        state="Pennsylvania", city="Philadelphia", zip_code="19103", gross_area_sf=100_000,
                        num_floors=5, year_built=1995, electricity_kwh=1_500_000, natural_gas_therms=45_000,
                        electricity_rate=0.14, gas_rate=1.2, budget_tier=BudgetTier.AGGRESSIVE)
    return run_decarb_analysis(PortfolioInput(
        client_name="T", buildings=[b], target_reduction_pct=50, target_year=2029, base_year=2024,
        capital_budget=budget, budget_phases=3, federal_solar=facts), as_of=AS_OF)


@pytest.fixture(scope="module")
def none():
    return run()


# ── the rule ────────────────────────────────────────────────────────────
def test_30_pct_cases():
    for kw in ({}, dict(under_1mw_ac=False, pwa_met=True)):
        c = assess(F(**kw))
        assert (c.status, c.rate, c.basis_pct) == (ELIGIBLE, 0.30, 0.9)


def test_6_pct_case():
    c = assess(F(under_1mw_ac=False, pwa_met=False))
    assert (c.status, c.rate) == (ELIGIBLE, 0.06)


@pytest.mark.parametrize("gap", ["construction_start", "placed_in_service", "taxpayer_eligible",
                                 "no_foreign_assistance", "qualified_basis_pct"])
def test_any_missing_fact_is_unverified(gap):
    c = assess(F(**{gap: None}))
    assert (c.status, c.rate) == (UNVERIFIED, 0)


def test_unknown_size_and_wages_is_unverified():
    assert assess(F(under_1mw_ac=None, pwa_met=None)).status == UNVERIFIED
    assert assess(F(under_1mw_ac=False, pwa_met=None)).status == UNVERIFIED
    assert assess(None).status == UNVERIFIED


@pytest.mark.parametrize("start,service,status", [
    (date(2026, 7, 4), date(2028, 1, 1), ELIGIBLE),          # began on the cut-off day: not "after"
    (date(2026, 7, 5), date(2027, 12, 31), ELIGIBLE),        # in service on the deadline
    (date(2026, 7, 5), date(2028, 1, 1), INELIGIBLE),        # misses it by a day
    (date(2025, 3, 1), date(2030, 1, 1), UNVERIFIED),        # past the 4-year continuity safe harbor
    (date(2023, 5, 1), date(2024, 11, 1), INELIGIBLE),       # before §48E
])
def test_timing(start, service, status):
    c = assess(F(construction_start=start, placed_in_service=service))
    assert c.status == status and (c.rate > 0) == (status == ELIGIBLE)


def test_foreign_entity():
    assert assess(F(taxpayer_eligible=False)).status == INELIGIBLE
    assert assess(F(no_foreign_assistance=False)).status == INELIGIBLE
    # material assistance does not apply to construction that began before 2026
    assert assess(F(construction_start=date(2025, 12, 31), no_foreign_assistance=None)).status == ELIGIBLE


def test_roadmap_year_conflict():
    f = F(construction_start=date(2026, 9, 1), placed_in_service=date(2027, 11, 1))
    assert assess(f, 2027).status == ELIGIBLE
    c = assess(f, 2028)
    assert c.status == UNVERIFIED and c.rate == 0 and "2028" in c.text


def test_bad_inputs():
    with pytest.raises(ValueError):
        F(placed_in_service=date(2020, 1, 1))
    with pytest.raises(ValueError):
        F(qualified_basis_pct=1.2)


# ── in the roadmap ──────────────────────────────────────────────────────
def test_base_case_has_no_credit(none):
    assert solar(none), "needs a case with on-site solar"
    assert all(a.federal_credit == 0 for a in none.all_ecms)
    assert all(a.federal_status == UNVERIFIED for a in solar(none))
    assert any(r.status == UNVERIFIED for r in federal_rows(none))


@pytest.mark.parametrize("kw,rate", [({}, 0.30), (dict(under_1mw_ac=False), 0.06)])
def test_credit_changes_money_only(none, kw, rate):
    year = solar(none)[0].implementation_year
    rm = run(F(construction_start=date(2026, 6, 1), placed_in_service=date(min(year, 2030), 12, 31), **kw))
    assert ids(rm) == ids(none)
    for v in ("full_roadmap", "funded_package"):
        assert mwh(rm, v) == mwh(none, v)
    assert [a.implementation_year for a in solar(rm)] == [a.implementation_year for a in solar(none)]
    for a in solar(rm):
        assert a.federal_credit == pytest.approx(a.installed_cost * 0.9 * rate, abs=1)
    fed, reb = incentive_split(rm.all_ecms)
    assert reb == pytest.approx(incentive_split(none.all_ecms)[1])
    c, z = carbon.full_case(rm), carbon.full_case(none)
    assert c.gross == z.gross and c.annual == z.annual
    assert c.net == pytest.approx(z.net - fed) and c.npv == pytest.approx(z.npv + fed, abs=2)
    f0, f1 = none.funded_package, rm.funded_package
    assert f0.total_gross_cost == f1.total_gross_cost       # gross budget test
    assert f1.total_beg == pytest.approx(sum(a.federal_credit for a in f1.funded_measures))


def test_missed_cutoff_gets_nothing(none):
    rm = run(F(construction_start=date(2026, 9, 1), placed_in_service=date(2028, 3, 1)))
    assert carbon.full_case(rm).net == carbon.full_case(none).net
    assert all(a.federal_status == INELIGIBLE for a in solar(rm))


def test_sensitivity_never_reaches_the_headline(none):
    rm = run(FederalSolarInputs(sensitivity_rate=0.30, sensitivity_basis_pct=0.5, sensitivity_source="adviser"))
    assert carbon.full_case(rm).to_dict() == carbon.full_case(none).to_dict()
    assert ids(rm) == ids(none) and rm.total_net_cost == none.total_net_cost
    s = credit_sensitivity(rm.all_ecms, rm.portfolio)
    assert s["extra_credit"] == pytest.approx(0.15 * sum(a.installed_cost for a in solar(rm)))
    assert s["net"] == pytest.approx(s["net_base"] - s["extra_credit"])


def test_other_technologies_never_get_the_solar_credit():
    rm = run(F())
    others = [a for a in rm.all_ecms if a.ecm.ecm_id not in SOLAR_PV]
    assert all(a.federal_credit == 0 for a in others)
    assert not SOLAR_PV & set(OTHER_TECH)
    assert "REN-003" in OTHER_TECH                           # battery storage
    from src.ecm_database import load_ecm_database
    known = {e.ecm_id for e in load_ecm_database()}
    assert SOLAR_PV | set(OTHER_TECH) <= known


def test_exports(none, tmp_path):
    from openpyxl import load_workbook
    from src.output.excel_workbook_us import generate_us_workbook
    from src.output.pdf_exec_memo import generate_exec_memo
    from src.scenario import scenario_record
    import json
    y = min(solar(none)[0].implementation_year, 2030)
    rm = run(FederalSolarInputs(**{**OK, "placed_in_service": date(y, 12, 31)}, sensitivity_rate=0.4))
    path = str(tmp_path / "us.xlsx")
    generate_us_workbook(rm, path)
    wb = load_workbook(path, data_only=True)
    fed = sum(a.federal_credit for a in rm.all_ecms)
    fs = {r[0].value: r[1].value for r in wb["Financial Summary"].iter_rows(max_row=9)}
    assert fed > 0 and fs["Total federal solar credit"] == pytest.approx(fed, abs=1)
    text = " ".join(str(c.value) for row in wb["Federal Solar Credit"].iter_rows() for c in row if c.value is not None)
    assert "Eligible on the facts entered" in text and "sensitivity" in text
    json.dumps(scenario_record(rm)["federal_solar_credit"], default=str)
    generate_exec_memo(rm, str(tmp_path / "m.pdf"), as_of=AS_OF)
    assert (tmp_path / "m.pdf").stat().st_size > 10_000
