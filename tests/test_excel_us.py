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
        # Executive Summary (first, active) + Targets & Totals + 12 analysis sheets + coverage
        assert len(wb.worksheets) == 15 and wb.worksheets[-1].title == "Coverage & Location"
        assert wb.sheetnames[:3] == ["Executive Summary", "MAC Chart", "Glide Path Chart"]
        assert wb.active.title == "Executive Summary"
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
        es = "Targets & Totals"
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
        k = idx["TARGETS & TOTALS'!B20"]
        assert float(sol[k].value[0][0]) == pytest.approx(
            roadmap.total_annual_savings + kwh * (0.20 - 0.12), rel=0.003)


class TestSavedValues:
    """Every formula carries the result saved at export, equal to an independent recalculation."""

    def test_every_formula_has_a_saved_value_matching_recalculation(self, path, calc):
        import math
        _, val, _ = calc
        wf, wv = load_workbook(path), load_workbook(path, data_only=True)
        n = 0
        for ws in wf.worksheets:
            for row in ws.iter_rows():
                for c in row:
                    if not (isinstance(c.value, str) and c.value.startswith("=")):
                        continue
                    n += 1
                    saved = wv[ws.title][c.coordinate].value
                    assert saved is not None, f"{ws.title}!{c.coordinate} has no saved value"
                    got = val(ws.title, c.coordinate)
                    if isinstance(saved, (int, float)) and not isinstance(got, str):
                        # the reconciliation saves the app's own unrounded results: equal to the displayed $1
                        tol = 0.5 if ws.title == "Financial Reconciliation" else 1e-6
                        assert math.isclose(saved, float(got), rel_tol=1e-6, abs_tol=tol), \
                            (ws.title, c.coordinate, saved, got)
                    elif saved != "#N/A":
                        assert str(saved) == str(got), (ws.title, c.coordinate, saved, got)
        assert n > 500

    def test_summary_headline_matches_the_app(self, roadmap, path):
        ws = load_workbook(path, data_only=True)["Executive Summary"]
        rows = {ws.cell(r, 1).value: [ws.cell(r, c).value for c in (3, 4)] for r in range(1, ws.max_row + 1)}
        assert rows["Gross installed capex"][1] == pytest.approx(roadmap.total_installed_cost, abs=1)
        assert rows["Annual energy cost savings"][1] == pytest.approx(roadmap.total_annual_savings, rel=0.002)
        assert rows["Remaining planning-target gap"][1] == pytest.approx(roadmap.remaining_gap_tons, abs=0.06)
        assert rows["Scenario ID (RE Procurement handoff)"][0].startswith("—")      # no budget: phase 1
        assert "PROPOSED" in ws["C7"].value

    def test_print_setup_on_every_sheet(self, path):
        wb = load_workbook(path)
        for ws in wb.worksheets:
            assert ws.print_area, ws.title
            assert ws.sheet_properties.pageSetUpPr.fitToPage, ws.title
        es = wb["Executive Summary"]
        assert (es.page_setup.fitToWidth, es.page_setup.fitToHeight) == (1, 1)
        assert wb[PHASE_TABS[1]].print_title_rows == "$1:$1"

    def test_charts_reference_saved_data(self, path):
        import zipfile
        z = zipfile.ZipFile(path)
        charts = sorted(n for n in z.namelist() if n.startswith("xl/charts/chart"))
        xml = {n: z.read(n).decode() for n in charts}
        mac = next(x for x in xml.values() if "Cumulative abatement" in x)
        assert "<barChart>" in mac and "<lineChart>" in mac           # MAC bars + cumulative line
        glide = next(x for x in xml.values() if "Emissions glide path" in x)
        assert "'Emissions Trajectory'!$N$" in glide                       # implementation markers
