"""German formula workbook, financial highlights and the executive memo."""

from datetime import date

import pytest
from openpyxl import load_workbook

from src.de.pipeline import run_german_analysis
from src.models import BudgetTier, BuildingProfile, BuildingType, ClimateZone, PortfolioInput
from src.orchestrator import run_decarb_analysis
from src.output.excel_workbook import generate_decarb_workbook
from src.output.excel_workbook_de import C, PHASE_TABS
from src.output.highlights import compute_highlights
from tests.test_de_locale import munich, portfolio

AS_OF = date(2026, 10, 9)


@pytest.fixture(scope="module")
def roadmap():
    return run_german_analysis(portfolio(munich(has_pv=True)), as_of=AS_OF)


@pytest.fixture(scope="module")
def workbook_path(roadmap, tmp_path_factory):
    path = str(tmp_path_factory.mktemp("xl") / "de.xlsx")
    generate_decarb_workbook(roadmap, path)
    return path


def _row_of(ws, ecm_id):
    return next(r for r in range(2, ws.max_row + 1) if ws[f"A{r}"].value == ecm_id)


class TestWorkbookStructure:
    def test_sheets_and_charts(self, workbook_path):
        wb = load_workbook(workbook_path)
        assert {"Cash Flows", "Assumptions & Methodology", "MAC Curve Data",
                "Emissions Trajectory"} <= set(wb.sheetnames)
        assert [c.title for c in wb.chartsheets] == ["MAC Chart", "Glide Path Chart"]

    def test_reference_table_names(self, workbook_path):
        wb = load_workbook(workbook_path)
        for name in ("EF_ELEC", "EF_GAS", "EF_OIL", "CO2_BASE", "CO2_ESC", "DISCOUNT_RATE",
                     "ISFP_BONUS", "BLD_NAMES", "BLD_ELEC_RATE", "BLD_GAS_RATE"):
            assert name in wb.defined_names

    def test_derived_columns_are_formulas(self, workbook_path):
        ws = load_workbook(workbook_path)[PHASE_TABS[1]]
        r = _row_of(ws, "ECM-DE-H02")
        for key in ("co2", "s1", "s2", "energy_eur", "levy_eur", "annual", "beg", "isfp",
                    "net", "payback", "npv", "irr", "mac"):
            assert str(ws[f"{C[key]}{r}"].value).startswith("="), key
        assert "EF_GAS" in ws[f"{C['s1']}{r}"].value
        assert "NPV(DISCOUNT_RATE" in load_workbook(workbook_path)["Cash Flows"]["FD2"].value

    def test_cost_reference_column(self, workbook_path):
        ws = load_workbook(workbook_path)[PHASE_TABS[3]]
        r = _row_of(ws, "ECM-DE-H06")
        ref = ws[f"{C['ref']}{r}"].value
        assert "Locale Spec" in ref and "/kW" in ref and "confirm with contractor quote" in ref

    def test_summary_pulls_from_phase_sheets(self, workbook_path):
        es = load_workbook(workbook_path)["Targets & Totals"]
        assert "Phase 1" in es["B19"].value and es["B19"].value.startswith("=SUM(")
        assert es["B4"].value == "=B5+B6"


@pytest.fixture(scope="module")
def calc(workbook_path):
    formulas = pytest.importorskip("formulas")
    xl = formulas.ExcelModel().loads(workbook_path).finish()
    sol = xl.calculate()

    def val(sheet, cell):
        key = next(k for k in sol if k.upper().endswith(f"{sheet.upper()}'!{cell}"))
        return sol[key].value[0][0]
    return xl, val


class TestWorkbookValues:
    """Recalculate the workbook's formulas and compare with the Python model."""

    def test_every_measure_matches_model(self, roadmap, calc):
        _, val = calc
        for n, tab in PHASE_TABS.items():
            ecms = sorted(next((p.ecms for p in roadmap.phases if p.phase_number == n), []),
                          key=lambda e: (e.implementation_year, e.ecm.sequence_priority))
            for i, e in enumerate(ecms):
                r = 2 + i
                assert float(val(tab, f"{C['net']}{r}")) == pytest.approx(e.net_cost_after_incentives, abs=2)
                assert float(val(tab, f"{C['co2']}{r}")) == pytest.approx(e.annual_co2_savings_tons, abs=0.01)
                assert float(val(tab, f"{C['annual']}{r}")) == pytest.approx(e.annual_cost_savings, abs=1)
                assert float(val(tab, f"{C['npv']}{r}")) == pytest.approx(e.npv, abs=max(2, abs(e.npv) * 0.002))
                # Python stores MAC to the nearest €; inputs it writes to Excel are rounded too
                assert float(val(tab, f"{C['mac']}{r}")) == pytest.approx(e.mac, abs=max(1.0, abs(e.mac) * 0.002))
                if e.simple_payback_years < 50:
                    assert float(val(tab, f"{C['payback']}{r}")) == pytest.approx(e.simple_payback_years, abs=0.06)

    def test_totals_match_model(self, roadmap, calc):
        _, val = calc
        es = "Targets & Totals"
        assert float(val(es, "B4")) == pytest.approx(roadmap.baseline_co2_tons, abs=0.1)
        assert float(val(es, "B19")) == pytest.approx(roadmap.total_net_cost, abs=5)
        assert float(val(es, "B21")) == pytest.approx(roadmap.portfolio_npv, rel=0.003)
        assert float(val(es, "B8")) * 100 == pytest.approx(roadmap.total_co2_reduction_pct, abs=0.1)

    def test_changing_an_input_flows_through(self, calc):
        xl, _ = calc
        key = next(k for k in xl.cells if k.upper().endswith("ASSUMPTIONS & METHODOLOGY'!B12"))
        base = run_german_analysis(portfolio(munich(has_pv=True), co2_price_escalation_eur=0), as_of=AS_OF)
        sol = xl.calculate(inputs={key: 0})                       # CO2_ESC → 0
        npv_key = next(k for k in sol if k.upper().endswith("TARGETS & TOTALS'!B21"))
        assert float(sol[npv_key].value[0][0]) == pytest.approx(base.portfolio_npv, rel=0.003)


class TestHighlights:
    def test_german_highlights(self, roadmap):
        h = compute_highlights(roadmap, as_of=AS_OF)
        assert h.net_investment == roadmap.total_net_cost
        assert h.incentives == pytest.approx(roadmap.total_installed_cost - roadmap.total_net_cost)
        assert 0 < h.levy_avoided_now < h.levy_avoided_target
        assert h.energy_savings + sum(e.co2_cost_savings_yr1_eur for e in roadmap.all_ecms) == \
            pytest.approx(h.annual_savings_yr1)
        # 29.9 t of gas CO₂ × (65 + 65 + 75 + … + 145) €/t for 2026–2035
        assert h.co2_cost_no_action == pytest.approx(165_000 * 0.18139464 / 1000 * (65 + sum(65 + 10 * k for k in range(9))), rel=0.001)

    def test_us_highlights_have_no_levy(self):
        b = BuildingProfile(name="US", building_type=BuildingType.OFFICE, climate_zone=ClimateZone.CZ_4A,
                            state="Pennsylvania", city="Philadelphia", zip_code="19103",
                            gross_area_sf=50_000, electricity_kwh=800_000, natural_gas_therms=15_000,
                            budget_tier=BudgetTier.MODERATE)
        rm = run_decarb_analysis(PortfolioInput(client_name="US", buildings=[b]))
        h = compute_highlights(rm, as_of=AS_OF)
        assert h.levy_avoided_now == h.co2_cost_no_action == 0
        assert h.energy_savings == h.annual_savings_yr1


class TestMacDefinition:
    def test_mac_is_minus_npv_over_lifetime_co2(self, roadmap):
        for e in roadmap.all_ecms:
            life_co2 = e.annual_co2_savings_tons * e.ecm.useful_life_years
            if life_co2 > 1:
                # npv and CO₂ are stored rounded, so allow ~1% on small-CO₂ measures
                assert e.mac == pytest.approx(-e.npv / life_co2, rel=0.02, abs=1.0)


class TestMemo:
    def test_memo_builds_with_charts_and_sections(self, roadmap, tmp_path, monkeypatch):
        from src.output import pdf_exec_memo as memo
        captured = []
        orig_para, orig_call = memo._Doc.para, memo._Doc.callout
        monkeypatch.setattr(memo._Doc, "para", lambda self, t, *a, **k: (captured.append(t), orig_para(self, t, *a, **k))[1])
        monkeypatch.setattr(memo._Doc, "callout", lambda self, kind, t: (captured.append(f"[{kind}] {t}"), orig_call(self, kind, t))[1])
        images = []
        orig_img = memo._Doc.image
        monkeypatch.setattr(memo._Doc, "image", lambda self, p, *a, **k: (images.append(p), orig_img(self, p, *a, **k))[1])
        out = memo.generate_exec_memo(roadmap, str(tmp_path / "m.pdf"), as_of=AS_OF)
        text = "\n".join(captured)
        assert len(images) == 2                                  # MAC curve + glide path
        assert text.count("[means]") >= 5                        # interpretation after each section
        assert "[risk]" in text and "GModG" in text and "MEPS" in text
        assert "former GEG §§71–73 are repealed" in text
        # No text may present the repealed rules as live obligations
        for stale in ("operating limit of GEG §72", "must meet the 65%", "GEG §71 is already in force",
                      "GEG §71(9)"):
            assert stale not in text, stale
        assert "BEFORE signing contracts" in text
        assert (tmp_path / "m.pdf").stat().st_size > 50_000

    def test_next_steps(self, roadmap):
        from src.output.pdf_exec_memo import _next_steps
        from src.locale_profile import profile_for
        steps = _next_steps(roadmap, profile_for(roadmap.portfolio.locale), AS_OF)
        assert steps[0].startswith("Approve the Phase 1 measures")
        assert any("Energieeffizienz-Experte" in s for s in steps)
        assert any("6–12 months" in s for s in steps)
