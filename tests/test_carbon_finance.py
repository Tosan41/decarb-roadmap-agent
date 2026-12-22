"""Phase 2A: gross capex first, carbon cost shown separately, app = memo = Excel."""
from datetime import date
from pathlib import Path

import pytest

from src import carbon
from src.de.constants import co2_price_eur_per_t
from src.de.normalization import added_carbon_price
from src.de.pipeline import run_german_analysis
from src.locale_profile import GROSS_LABEL, INCENTIVE_LABEL, NET_LABEL
from src.models import BudgetTier, BuildingProfile, BuildingType, ClimateZone, PortfolioInput
from src.orchestrator import run_decarb_analysis
from src.output.finance_sheet import CP, FR
from src.procurement_handoff import build_handoff
from tests.test_de_locale import munich, portfolio

AS_OF = date(2026, 12, 10)
ICP = carbon.InternalCarbonPrice(150, 2028, 2040, "Company policy (test)", escalation=5)
ICP2 = carbon.InternalCarbonPrice(60, 2027, 2060, "Company policy (test)", scopes=carbon.SCOPE_1_2)
CASES = {
    "enabled": ({}, {}),
    "disabled": ({"carbon_cost_enabled": False}, {}),
    "in_tariff": ({}, {"fuel_tariff_co2": "included"}),
    "in_tariff_65": ({}, {"fuel_tariff_co2": "included", "tariff_co2_price": 65}),
    "internal": ({"internal_carbon": ICP}, {}),
    "internal_s12_off": ({"carbon_cost_enabled": False, "internal_carbon": ICP2}, {}),
    "internal_in_tariff": ({"internal_carbon": ICP2}, {"fuel_tariff_co2": "included"}),
}


def german(case, budget=50_000):
    kw, b = CASES[case]
    return run_german_analysis(portfolio(munich(**b), capital_budget=budget, **kw), as_of=AS_OF)


def us(budget=150_000, icp=None):
    b = BuildingProfile(name="US", building_type=BuildingType.OFFICE, climate_zone=ClimateZone.CZ_4A,
                        state="Pennsylvania", city="Philadelphia", zip_code="19103", gross_area_sf=50_000,
                        electricity_kwh=800_000, natural_gas_therms=15_000, budget_tier=BudgetTier.MODERATE)
    return run_decarb_analysis(PortfolioInput(client_name="US", buildings=[b], capital_budget=budget,
                                              internal_carbon=icp), as_of=AS_OF)


@pytest.fixture(scope="module", params=list(CASES))
def de(request):
    return request.param, german(request.param)


def physical(rm):
    return [(sorted((a.ecm.ecm_id, a.annual_co2_savings_tons, tuple(sorted(a.energy_delta_kwh.items())))
                    for a in ms)) for ms in (rm.all_ecms, rm.funded_package.funded_measures)] + \
        [(h["scenario_id"], h["totals"]["net_grid_demand_kwh"])
         for h in (build_handoff(rm, v) for v in ("full_roadmap", "funded_package"))]


def test_carbon_settings_never_change_energy_emissions_or_mwh(de):
    assert physical(de[1]) == physical(german("enabled"))


def test_case_by_case(de):
    name, rm = de
    base = carbon.full_case(german("enabled"))
    c = carbon.full_case(rm)
    for k in ("gross", "incentives", "net", "annual_base", "npv_base"):
        assert getattr(c, k) == pytest.approx(getattr(base, k))          # the base case never moves
    if name in ("disabled", "in_tariff", "internal_s12_off", "internal_in_tariff"):
        assert c.annual_reg == c.npv_reg == 0
    if name == "in_tariff_65":
        assert 0 < c.npv_reg < base.npv_reg
    if name.startswith("internal"):
        assert c.npv_icp > 0
    if name == "internal":
        assert c.npv == pytest.approx(base.npv)                          # headline unchanged


def test_independent_hand_calculation():
    """9.07 t/yr of gas CO₂ saved from 2026 for 4 years, worked by hand (no app formula).

    50,000 billed kWh × 0.18139464 kg = 9.069732 t. Prices 65, 65, 75, 85 €/t →
    589.53, 589.53, 680.23, 770.93 €. At 6%: 556.16 + 524.68 + 571.13 + 610.65 = 2,262.63 €.
    """
    b = munich()
    prices = [added_carbon_price(b, y, 10.0) for y in (2026, 2027, 2028, 2029)]
    assert prices == [65, 65, 75, 85]
    avoided = [50_000 * 0.18139464 / 1000 * p for p in prices]
    assert avoided == pytest.approx([589.53, 589.53, 680.23, 770.93], abs=0.01)
    from types import SimpleNamespace as N
    e = N(energy_delta_kwh={"natural_gas": 50_000.0}, pv_export_kwh=0, feed_in_eur_per_kwh=0, building=b,
          implementation_year=2026, installed_cost=20_000, beg_subsidy_eur=3_000, isfp_bonus_eur=0,
          maintenance_pct=0.0, scope1_co2_savings_tons=9.069732, scope2_co2_savings_tons=0,
          ecm=N(useful_life_years=4))
    p = N(discount_rate=0.06, target_year=2029, regulatory_escalation=10.0, internal_carbon=None)
    c = carbon.financial_case([e], p)
    assert c.npv_reg == pytest.approx(2262.63, abs=0.01)
    assert (c.gross, c.incentives, c.net) == (20_000, 3_000, 17_000)
    # energy 50,000 × €0.085 = €4,250; payback 17,000 / 4,250 = 4.00 → 17,000 / 4,839.53 = 3.51 yr
    assert c.annual_base == pytest.approx(50_000 * 0.085)
    assert c.payback() == pytest.approx(17_000 / (50_000 * 0.085 + 589.53258))


def test_price_years():
    assert [co2_price_eur_per_t(y) for y in (2020, 2021, 2025, 2026, 2027, 2028)] == [0, 25, 55, 65, 65, 75]


def test_internal_price_needs_a_source_and_years():
    for kw in ({"source": " "}, {"end_year": 2020}, {"price": 0}):
        with pytest.raises(ValueError):
            carbon.InternalCarbonPrice(**{**dict(price=100, start_year=2027, end_year=2050, source="x"), **kw})
    assert ICP.at(2027) == ICP.at(2041) == 0 and ICP.at(2030) == 160


def _recalc(path):
    formulas = pytest.importorskip("formulas")
    sol = {k.upper(): v for k, v in formulas.ExcelModel().loads(str(path)).finish().calculate().items()}

    def val(sheet, cell):
        return next(v for k, v in sol.items() if k.endswith(f"{sheet.upper()}'!{cell}")).value[0][0]
    return val


def _check_workbook(rm, path):
    """Recalculate the workbook independently of the saved values; compare with the app."""
    from openpyxl import load_workbook
    ws = load_workbook(path)[FR]
    val = _recalc(path)
    cases = [("Funded Package", carbon.funded_case(rm)), ("Full technical roadmap", carbon.full_case(rm))]
    n = 0
    for title, fc in cases:
        r = next(i for i in range(1, 60) if ws.cell(i, 1).value == title)
        for i, (lab, key) in enumerate(((GROSS_LABEL, "gross"), (INCENTIVE_LABEL, "incentives"),
                                        (NET_LABEL, "net")), start=1):
            assert ws.cell(r + i, 1).value == lab
            assert float(val(FR, f"B{r + i}")) == pytest.approx(getattr(fc, key), abs=1)
        for i, (lab, kind, vals) in enumerate(fc.rows(rm.portfolio.target_year), start=5):
            assert ws.cell(r + i, 1).value == lab
            for col, v in zip("BCDEF", vals):
                got = float(val(FR, f"{col}{r + i}"))
                assert got == pytest.approx(v, abs=0.02 if kind == "years" else max(1, abs(v) * 0.001)), (title, lab, col)
                n += 1
    assert n == 40
    return val


def test_german_workbook_reconciles(de, tmp_path):
    from src.output.excel_workbook import generate_decarb_workbook
    rm = de[1]
    p = tmp_path / "de.xlsx"
    generate_decarb_workbook(rm, str(p))
    val = _check_workbook(rm, p)
    fc = carbon.full_case(rm)
    assert float(val("Targets & Totals", "B17")) == pytest.approx(fc.gross, abs=1)
    assert float(val("Targets & Totals", "B20")) == pytest.approx(fc.annual, abs=2)
    assert float(val("Targets & Totals", "B21")) == pytest.approx(fc.npv, rel=0.001)


@pytest.mark.parametrize("icp", [None, carbon.InternalCarbonPrice(
    100, 2027, 2050, "Policy", scopes=carbon.SCOPE_1_2, currency="USD")])
def test_us_workbook_reconciles(icp, tmp_path):
    from src.output.excel_workbook import generate_decarb_workbook
    rm = us(icp=icp)
    p = tmp_path / "us.xlsx"
    generate_decarb_workbook(rm, str(p))
    val = _check_workbook(rm, p)
    fc = carbon.full_case(rm)
    assert float(val("Targets & Totals", "B17")) == pytest.approx(fc.gross, abs=1)
    assert float(val("Targets & Totals", "B20")) == pytest.approx(fc.annual, rel=0.0001)
    assert fc.annual_reg == 0


@pytest.mark.parametrize("make", [lambda: german("internal"), us])
def test_headings_lead_with_gross(make, tmp_path):
    from openpyxl import load_workbook
    from src.output.excel_workbook import generate_decarb_workbook
    p = tmp_path / "w.xlsx"
    generate_decarb_workbook(make(), str(p))
    wb = load_workbook(p)
    assert {FR, CP} <= set(wb.sheetnames)
    assert [wb["Targets & Totals"].cell(24, c).value for c in (3, 4, 5)] == \
           [wb["Financial Summary"].cell(11, c).value for c in (3, 4, 5)] == \
           [GROSS_LABEL, INCENTIVE_LABEL, NET_LABEL]


@pytest.mark.parametrize("make", [lambda: german("internal"), us])
def test_memo_reconciles(make, tmp_path, monkeypatch):
    from src.locale_profile import profile_for
    from src.output import pdf_exec_memo as memo
    rm, rows, text = make(), {}, []
    ot, ok, op = memo._Doc.table, memo._Doc.kv_box, memo._Doc.para
    tables = []
    monkeypatch.setattr(memo._Doc, "table", lambda s, h, r, *a, **k: (tables.append((h, r, k.get("total"))), ot(s, h, r, *a, **k))[1])
    monkeypatch.setattr(memo._Doc, "kv_box", lambda s, t, r: (rows.update(r), ok(s, t, r))[1])
    monkeypatch.setattr(memo._Doc, "para", lambda s, t, *a, **k: (text.append(t), op(s, t, *a, **k))[1])
    memo.generate_exec_memo(rm, str(tmp_path / "m.pdf"), as_of=AS_OF)
    money, fc, ff = profile_for(rm.portfolio.locale).money, carbon.full_case(rm), carbon.funded_case(rm)
    assert rows[f"Funded package: {GROSS_LABEL.lower()}"] == money(ff.gross)
    assert rows[f"Full roadmap: {GROSS_LABEL.lower()}"] == money(fc.gross)
    h, _r, total = next(t for t in tables if t[0][0] == "Phase")
    assert h[3:6] == ["Gross capex", "Est. incentives", "Net if realised"]
    assert total[3:6] == [money(fc.gross), money(fc.incentives), money(fc.net)]
    recs = [t for t in tables if t[0][1] == "Base case"]
    assert len(recs) == 2 and recs[1][1][0][3] == money(round(fc.annual))
    assert "tested against gross capex" in "\n".join(text)


def test_app_shows_the_same_case():
    from streamlit.testing.v1 import AppTest
    from src.models import Locale
    at = AppTest.from_file(str(Path(__file__).parent.parent / "app_decarb.py"), default_timeout=240)
    at.run()
    at.switch_page("views/decarb_roadmap.py").run()      # the app opens on the home page
    at.radio(key="locale").set_value(Locale.DE.value).run()
    at.selectbox(key="de_tariff_co2").set_value("Already includes the CO₂ charge").run()
    at.session_state["step"] = 1
    at.run()
    at.radio(key="de_budget_mode").set_value("set").run()
    at.number_input(key="de_capital_budget").set_value(50_000.0).run()
    at.checkbox(key="icp_on").check().run()
    at.button(key="btn_analyze").click().run()
    assert any("needs a source" in e.value or "greater than 0" in e.value for e in at.error)
    at.number_input(key="icp_price").set_value(120.0).run()
    at.text_input(key="icp_source").set_value("Company policy").run()
    at.button(key="btn_analyze").click().run()
    assert not at.exception
    rm = at.session_state["roadmap"]
    assert rm.portfolio.buildings[0].fuel_tariff_co2 == "included"
    ff = carbon.funded_case(rm)
    assert ff.annual_reg == 0 and ff.npv_icp > 0
    at.session_state["step"] = 3
    at.run()
    assert not at.exception
    metrics = {m.label: m.value for m in at.metric}
    assert metrics[GROSS_LABEL] == f"€{ff.gross:,.0f}" and metrics[NET_LABEL] == f"€{ff.net:,.0f}"
    assert any("gross budget is tested against gross installed capex" in c.value for c in at.caption)
    assert any("gross capex" in e.label and "net if realised" in e.label for e in at.expander)
