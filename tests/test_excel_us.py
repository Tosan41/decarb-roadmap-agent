"""US formula workbook: structure, recalculated values vs the model, live inputs."""

import pytest
from openpyxl import load_workbook

from src.models import BudgetTier, BuildingProfile, BuildingType, ClimateZone, PortfolioInput
from src.orchestrator import run_decarb_analysis
from src.output.excel_workbook import generate_decarb_workbook
from src.output.excel_workbook_us import C, PHASE_TABS


def hq(**kw):
    base = dict(name="HQ Office", building_type=BuildingType.OFFICE, climate_zone=ClimateZone.CZ_4A,
                state="Pennsylvania", city="Philadelphia", zip_code="19103", gross_area_sf=150_000,
                electricity_kwh=2_400_000, natural_gas_therms=45_000, electricity_rate=0.12,
                gas_rate=1.15, demand_charge=18.0, peak_demand_kw=650.0, hvac_type="chiller",
                hvac_age_years=22, lighting_type="mixed", budget_tier=BudgetTier.MODERATE)
    base.update(kw)
    return BuildingProfile(**base)


@pytest.fixture(scope="module")
def roadmap():
    return run_decarb_analysis(PortfolioInput(client_name="HQ", buildings=[hq()]))


@pytest.fixture(scope="module")
def path(roadmap, tmp_path_factory):
    p = str(tmp_path_factory.mktemp("us") / "us.xlsx")
    generate_decarb_workbook(roadmap, p)
    return p


@pytest.fixture(scope="module")
def calc(path):
    formulas = pytest.importorskip("formulas")
    xl = formulas.ExcelModel().loads(path).finish()
    sol = xl.calculate()
    idx = {}
    for k in sol:
        ku = k.upper()
        idx[ku[ku.index("]") + 1:] if "]" in ku else ku] = k

    def val(sheet, cell, solution=None):
        s = solution or sol
        key = idx.get(f"{sheet.upper()}'!{cell}") or idx.get(f"{sheet.upper()}!{cell}")
        return s[key].value[0][0]
    return xl, val, idx


def _phase_rows(rm, n):
    return sorted(next((p.ecms for p in rm.phases if p.phase_number == n), []),
                  key=lambda e: e.simple_payback_years)


class TestStructure:
    def test_sheets_names_charts(self, path):
        wb = load_workbook(path)
        # 10 analysis sheets + 'Coverage & Location' (country model, task 4)
        assert len(wb.worksheets) == 11 and wb.worksheets[-1].title == "Coverage & Location"
        assert [c.title for c in wb.chartsheets] == ["MAC Chart", "Glide Path Chart"]
        for name in ("KBTU_PER_KWH", "EF_GAS_THERM", "DISCOUNT_RATE", "BLD_ELEC_RATE",
                     "BLD_GRID_EF"):
            assert name in wb.defined_names

    def test_derived_values_are_formulas(self, path):
        ws = load_workbook(path)[PHASE_TABS[1]]
        for key in ("kbtu", "annual", "co2", "s1", "cost", "net", "payback", "npv", "irr", "mac"):
            assert str(ws[f"{C[key]}2"].value).startswith("="), key
        assert "RATE(" not in str(ws[f"{C['irr']}2"].value)        # Newton helper, not RATE
        assert "confirm with contractor quote" in ws[f"{C['ref']}2"].value


class TestValues:
    def test_measures_match_model(self, roadmap, calc):
        _, val, _ = calc
        for n, tab in PHASE_TABS.items():
            for i, e in enumerate(_phase_rows(roadmap, n)):
                r = 2 + i
                assert float(val(tab, f"{C['annual']}{r}")) == pytest.approx(e.annual_cost_savings, abs=1.5, rel=0.002)
                assert float(val(tab, f"{C['co2']}{r}")) == pytest.approx(e.annual_co2_savings_tons, abs=0.02, rel=0.002)
                assert float(val(tab, f"{C['net']}{r}")) == pytest.approx(e.net_cost_after_incentives, abs=1)
                assert float(val(tab, f"{C['npv']}{r}")) == pytest.approx(e.npv, abs=3, rel=0.003)
                irr = val(tab, f"{C['irr']}{r}")
                if e.irr is None:
                    assert isinstance(irr, str)
                else:
                    assert float(irr) == pytest.approx(e.irr, abs=0.002, rel=0.003)

    def test_totals_match_model(self, roadmap, calc):
        _, val, _ = calc
        es = "Executive Summary"
        assert float(val(es, "B4")) == pytest.approx(roadmap.baseline_co2_tons, abs=0.2)
        assert float(val(es, "B19")) == pytest.approx(roadmap.total_net_cost, abs=5)
        assert float(val(es, "B21")) == pytest.approx(roadmap.portfolio_npv, rel=0.003)

    def test_electricity_rate_change_flows_through(self, roadmap, calc):
        # The workbook is a sensitivity on the selected measures: a new rate reprices
        # their kWh (the measure selection itself is a model output)
        xl, val, idx = calc
        key = idx["BUILDING PROFILES'!K2"]                       # electricity rate input
        sol = xl.calculate(inputs={key: 0.20})
        kwh = sum(e.elec_kwh_saved for e in roadmap.all_ecms)
        k = idx["EXECUTIVE SUMMARY'!B20"]
        assert float(sol[k].value[0][0]) == pytest.approx(
            roadmap.total_annual_savings + kwh * (0.20 - 0.12), rel=0.003)
