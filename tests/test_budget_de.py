"""Budget-constrained funded package (src/de/budget.py)."""

from dataclasses import replace
from datetime import date

import pytest

from src.de.budget import build_funded_package
from src.de.pipeline import run_german_analysis, run_sequence
from src.de.regulatory import REGULATORY_RULES
from tests.test_de_locale import munich, portfolio

AS_OF = date(2026, 11, 30)


def run(budget=None, phases=1, **bkw):
    return run_german_analysis(portfolio(munich(**bkw), capital_budget_eur=budget,
                                         budget_phases=phases), as_of=AS_OF)


@pytest.fixture(scope="module")
def rm50():
    return run(50_000)


@pytest.fixture(scope="module")
def rm150():
    return run(150_000)


def ids(recs):
    return {a.ecm.ecm_id for a in recs}


class TestBackwardCompatible:
    def test_no_budget_no_funded_view(self):
        rm = run(None)
        assert rm.funded_package is None
        assert rm.phases and rm.all_ecms

    def test_full_roadmap_unchanged_by_budget(self, rm50):
        plain = run(None)
        assert [(a.ecm.ecm_id, a.annual_co2_savings_tons, a.installed_cost) for a in plain.all_ecms] == \
               [(a.ecm.ecm_id, a.annual_co2_savings_tons, a.installed_cost) for a in rm50.all_ecms]


class TestMunich50k:
    def test_within_budget_and_subset_of_phase1(self, rm50):
        fp = rm50.funded_package
        p1 = ids(next(p.ecms for p in rm50.phases if p.phase_number == 1))
        assert fp.total_gross_cost <= 50_000
        assert ids(fp.funded_measures) < p1
        assert fp.deferred_measures
        assert ids(fp.funded_measures) | ids(fp.deferred_measures) == p1
        # Analysis 30 Nov 2026 (Q4) → planning starts Jan 2027, not at the 2025 baseline
        assert fp.budget_period == "Phase 1 (2027–2028)"
        assert fp.headroom == pytest.approx(50_000 - fp.total_gross_cost)

    def test_every_deferral_has_a_reason(self, rm50):
        fp = rm50.funded_package
        for a in fp.deferred_measures:
            assert "remains" in fp.deferred_reason[(a.building.name, a.ecm.ecm_id)]

    def test_ranked_by_mac(self, rm50):
        macs = [b.mac for b in rm50.funded_package.bundles]
        assert macs == sorted(macs)

    def test_grants_separate_from_budget(self, rm50):
        fp = rm50.funded_package
        assert fp.total_estimated_grants > 0
        assert fp.total_estimated_grants == sum(a.beg_subsidy_eur + a.isfp_bonus_eur
                                                for a in fp.funded_measures)
        # The cheapest deferred bundle would fit if grants were netted off — it must not be bought
        cheapest = min(b.gross_cost for b in fp.bundles if not b.funded)
        assert cheapest > fp.headroom
        assert fp.total_gross_cost + cheapest > fp.budget_gross

    def test_savings_recalculated_sequentially(self, rm50):
        fp = rm50.funded_package
        ctx = rm50.locale_details["buildings"][0]["context"]
        funded = ids(fp.funded_measures)
        rerun, _ = run_sequence([a.ecm for a in fp.funded_measures], ctx, rm50.portfolio,
                                funded | ctx.in_place)
        assert fp.funded_energy_savings_kwh == sum(a.final_energy_savings_kwh for a in rerun)
        assert fp.funded_co2_savings_t == pytest.approx(sum(a.annual_co2_savings_tons for a in rerun),
                                                        abs=0.02)
        # Not copied from the full roadmap: S02 earns more when S01 is not in the package
        full = {a.ecm.ecm_id: a for a in rm50.all_ecms}
        s02 = next(a for a in fp.funded_measures if a.ecm.ecm_id == "ECM-DE-S02")
        assert "ECM-DE-S01" not in funded
        assert s02.annual_co2_savings_tons > full["ECM-DE-S02"].annual_co2_savings_tons

    def test_lower_than_full_roadmap(self, rm50):
        fp = rm50.funded_package
        assert fp.funded_co2_savings_t < rm50.total_co2_reduction_tons
        assert fp.target_gap_t > 0
        assert 0 < fp.target_achieved_pct < 100


class TestMunich150k:
    def test_all_phase1_funded_no_deferrals(self, rm150):
        fp = rm150.funded_package
        p1 = next(p for p in rm150.phases if p.phase_number == 1)
        assert ids(fp.funded_measures) == ids(p1.ecms)
        assert not fp.deferred_measures
        assert fp.total_gross_cost == pytest.approx(p1.total_installed_cost)
        assert fp.total_gross_cost <= 150_000

    def test_more_savings_than_50k(self, rm50, rm150):
        a, b = rm50.funded_package, rm150.funded_package
        assert b.funded_co2_savings_t > a.funded_co2_savings_t
        assert b.funded_energy_savings_kwh > a.funded_energy_savings_kwh
        assert b.target_gap_t < a.target_gap_t

    def test_full_phase1_package_equals_roadmap_phase1_savings_when_alone(self, rm150):
        # Phase 1 stacks first in the full roadmap too, so funding all of it reproduces those figures
        fp = rm150.funded_package
        p1 = next(p for p in rm150.phases if p.phase_number == 1)
        assert fp.funded_co2_savings_t == pytest.approx(
            sum(a.annual_co2_savings_tons for a in p1.ecms), abs=0.05)


class TestBundles:
    def test_bundle_deferred_whole(self):
        rm = run(150_000, phases=3)
        fp = rm.funded_package
        multi = [b for b in fp.bundles if len(b.member_ids) > 1 and not b.funded]
        assert multi, "expected a deferred prerequisite/companion bundle"
        funded = ids(fp.funded_measures)
        for b in multi:
            lead = rm.all_ecms[[a.ecm.ecm_id for a in rm.all_ecms].index(b.lead_id)]
            assert lead.ecm.ecm_id not in funded
            assert "prerequisites included" in b.reason
        # A02 needs A01: deferred together as "A01 + A02"
        assert any(set(b.member_ids) == {"ECM-DE-A01", "ECM-DE-A02"} for b in multi)
        assert fp.total_gross_cost <= 150_000

    def test_funded_bundle_includes_prerequisite(self):
        rm = run(400_000, phases=3)
        funded = ids(rm.funded_package.funded_measures)
        for a in rm.funded_package.funded_measures:
            for p in a.ecm.prerequisites + a.ecm.companions:
                ctx = rm.locale_details["buildings"][0]["context"]
                assert p in funded or p in ctx.in_place

    def test_zero_budget(self):
        fp = run(0).funded_package
        assert not fp.funded_measures and fp.total_gross_cost == 0
        assert fp.funded_co2_savings_t == 0


@pytest.fixture(scope="module")
def multi_tenant():
    # 8 units → GModG §60b applies; boiler installed ~2001 → inspection due by 30 Sep 2027
    return run_german_analysis(portfolio(munich(num_units=8)), as_of=AS_OF)


class TestRegulatoryUrgency:
    def test_in_force_deadline_flagged_urgent(self, multi_tenant):
        fp = build_funded_package(multi_tenant, 0)
        assert [u.measure.ecm.ecm_id for u in fp.urgent] == ["ECM-DE-H04"]
        u = fp.urgent[0]
        assert u.rule.key == "GMODG_60B" and u.rule.in_force
        assert u.deadline_year == 2027 <= fp.period_end
        assert u.shortfall == pytest.approx(u.bundle_gross_cost - fp.headroom)
        assert fp.urgent_unfunded == [u.measure]

    def test_funded_deadline_measure_not_urgent(self, multi_tenant):
        fp = build_funded_package(multi_tenant, 50_000)
        assert "ECM-DE-H04" in ids(fp.funded_measures) and not fp.urgent

    def test_no_deadline_without_units(self, rm50):
        ctx = rm50.locale_details["buildings"][0]["context"]
        assert ctx.deadlines == {}
        assert not build_funded_package(rm50, 0).urgent

    def test_repealed_rule_not_urgent(self, rm50):
        # A deadline from a repealed rule (former GEG §72) is reported, never urgent
        ctx = rm50.locale_details["buildings"][0]["context"]
        ctx.deadlines["ECM-DE-H01"] = {"year": 2026, "rule": "GEG_72"}
        try:
            fp = build_funded_package(rm50, 0)
        finally:
            del ctx.deadlines["ECM-DE-H01"]
        assert not fp.urgent
        assert fp.former_deadlines and "weggefallen" in fp.former_deadlines[0]

    def test_deadline_outside_period_not_urgent(self):
        # Boiler installed 2016 → §60b due 2032, outside Phase 1
        rm = run_german_analysis(portfolio(munich(num_units=8, boiler_age_years=10)), as_of=AS_OF)
        ctx = rm.locale_details["buildings"][0]["context"]
        assert ctx.deadlines["ECM-DE-H04"]["year"] == 2032
        assert not build_funded_package(rm, 0).urgent


@pytest.fixture(scope="module")
def two_offices():
    a = munich(name="Office A")
    b = munich(name="Office B", area_m2=4_000, electricity_kwh=180_000,
               heating_fuel_kwh=420_000, lighting_led=True)
    return run_german_analysis(portfolio(a, b, capital_budget_eur=60_000), as_of=AS_OF)


class TestPortfolio:
    def test_shared_ceiling_and_breakdown(self, two_offices):
        fp = two_offices.funded_package
        assert fp.total_gross_cost <= 60_000
        assert sum(r["gross_cost"] for r in fp.per_building) == pytest.approx(fp.total_gross_cost)
        assert {r["building"] for r in fp.per_building} == {"Office A", "Office B"}
        assert "shared budget" in fp.prioritisation_method

    def test_cheapest_abatement_across_portfolio_first(self, two_offices):
        fp = two_offices.funded_package
        macs = [b.mac for b in fp.bundles]
        assert macs == sorted(macs)
        assert len({b.building for b in fp.bundles if b.funded}) == 2


@pytest.fixture(scope="module")
def workbook(rm50, tmp_path_factory):
    from src.output.excel_workbook import generate_decarb_workbook
    path = str(tmp_path_factory.mktemp("fp") / "fp.xlsx")
    generate_decarb_workbook(rm50, path)
    return path


class TestOutputsAgree:
    """App, workbook and memo are all generated from the same FundedPackage object."""

    def test_workbook_sheet_and_formulas(self, rm50, workbook):
        from openpyxl import load_workbook
        from src.output.excel_workbook_de import FC, FP, FP_FIRST, PHASE_TABS
        wb = load_workbook(workbook)
        assert FP in wb.sheetnames and all(t in wb.sheetnames for t in PHASE_TABS.values())
        ws = wb[FP]
        fp = rm50.funded_package
        listed = [ws[f"A{r}"].value for r in range(FP_FIRST, FP_FIRST + len(fp.funded_measures))]
        assert listed == [a.ecm.ecm_id for a in fp.funded_measures]
        for key in ("s1", "s2", "co2", "energy_eur", "beg", "isfp"):
            assert str(ws[f"{FC[key]}{FP_FIRST}"].value).startswith("="), key
        assert "EF_GAS" in ws[f"{FC['s1']}{FP_FIRST}"].value
        es = wb["Targets & Totals"]
        labels = [es[f"A{r}"].value for r in range(1, es.max_row + 1)]
        assert any(str(v).startswith("Budget Scenario") for v in labels)
        # last match: the budget-scenario block (the full roadmap uses the same term above it)
        row = len(labels) - labels[::-1].index("Gross installed capex")
        assert es[f"B{row}"].value == f"='{FP}'!B6"

    def test_workbook_values_match(self, rm50, workbook):
        formulas = pytest.importorskip("formulas")
        sol = formulas.ExcelModel().loads(workbook).finish().calculate()

        def val(cell):
            key = next(k for k in sol if k.upper().endswith(f"FUNDED PACKAGE'!{cell}"))
            return float(sol[key].value[0][0])
        fp = rm50.funded_package
        assert val("B4") == fp.budget_gross
        assert val("B6") == pytest.approx(fp.total_gross_cost)
        assert val("B7") == pytest.approx(fp.headroom)
        # Agree at displayed precision (€1, 0.01 t) — loose tolerances used to hide drift
        # from rounding per-measure tCO₂/grants and the scope targets (9.4 vs 9.34 t gap)
        assert val("B10") == pytest.approx(fp.total_estimated_grants, abs=0.01)
        assert val("B12") == pytest.approx(fp.funded_co2_savings_t, abs=0.005)
        assert val("B15") == pytest.approx(fp.funded_energy_savings_kwh)
        assert val("B16") == pytest.approx(fp.target_t, abs=0.005)
        assert val("B17") == pytest.approx(fp.target_gap_t, abs=0.005)
        assert f"{val('B17'):.1f}" == f"{fp.target_gap_t:.1f}"
        assert val("B20") == len(fp.funded_measures)
        # Phase sheets still carry the full technical roadmap
        assert val("B19") == pytest.approx(rm50.total_co2_reduction_tons, abs=0.1)

    def test_memo_budget_scenario(self, rm50, tmp_path, monkeypatch):
        from src.output import pdf_exec_memo as memo
        captured, tables = [], []
        orig_para, orig_call, orig_table = memo._Doc.para, memo._Doc.callout, memo._Doc.table
        monkeypatch.setattr(memo._Doc, "para", lambda self, t, *a, **k: (captured.append(t), orig_para(self, t, *a, **k))[1])
        monkeypatch.setattr(memo._Doc, "callout", lambda self, kind, t: (captured.append(t), orig_call(self, kind, t))[1])
        monkeypatch.setattr(memo._Doc, "table", lambda self, h, rows, *a, **k: (tables.append((h, rows)), orig_table(self, h, rows, *a, **k))[1])
        memo.generate_exec_memo(rm50, str(tmp_path / "m.pdf"), as_of=AS_OF)
        text = "\n".join(captured)
        fp = rm50.funded_package
        assert (f"Within your €50,000 budget, {len(fp.funded_measures)} measures can be implemented "
                f"for €{fp.total_gross_cost:,.0f} gross capex") in text
        assert f"€{fp.total_estimated_grants:,.0f} in BEG/iSFP grants" in text
        assert "Grant eligibility requires verification" in text
        assert f"remaining {fp.target_gap_t:,.1f} tCO₂e gap requires the full roadmap" in text
        h, rows = next(t for t in tables if t[0][0] == "Funded measure")
        assert [r[0].split()[0] for r in rows] == [a.ecm.ecm_id[7:] for a in fp.funded_measures]

    def test_memo_flags_urgent(self, multi_tenant, tmp_path, monkeypatch):
        from src.output import pdf_exec_memo as memo
        multi_tenant.funded_package = build_funded_package(multi_tenant, 0)
        captured = []
        orig_call = memo._Doc.callout
        monkeypatch.setattr(memo._Doc, "callout", lambda self, kind, t: (captured.append(t), orig_call(self, kind, t))[1])
        try:
            memo.generate_exec_memo(multi_tenant, str(tmp_path / "u.pdf"), as_of=AS_OF)
        finally:
            multi_tenant.funded_package = None
        u = next(t for t in captured if t.startswith("ATTENTION"))
        assert "H04" in u and "regulatory deadline of 2027" in u and "§60b" in u
        assert "Shortfall: €1,250" in u

    def test_app_shows_same_package(self, rm50):
        pytest.importorskip("streamlit")
        from pathlib import Path
        from streamlit.testing.v1 import AppTest
        from src.models import Locale
        at = AppTest.from_file(str(Path(__file__).parent.parent / "app_decarb.py"),
                               default_timeout=120)
        at.run()
        at.switch_page("views/decarb_roadmap.py").run()      # the app opens on the home page
        at.radio(key="locale").set_value(Locale.DE.value).run()
        at.session_state["step"] = 1
        at.run()
        at.radio(key="de_budget_mode").set_value("set").run()
        next(w for w in at.number_input if w.key == "de_capital_budget").set_value(50_000.0).run()
        at.button(key="btn_analyze").click().run()
        fp = at.session_state["roadmap"].funded_package
        at.session_state["step"] = 3
        at.run()
        assert not at.exception
        assert any(e.label.startswith("Funded Package (€50,000 budget)") for e in at.expander)
        assert any(e.label.startswith("Phase 1:") for e in at.expander)   # full roadmap still shown
        metrics = {m.label: m.value for m in at.metric}
        assert metrics["Gross installed capex"] == f"€{fp.total_gross_cost:,.0f}"
        assert metrics["Estimated incentives"] == f"€{fp.total_estimated_grants:,.0f}"
        # Same Munich building/measures as the library run → same selection
        assert [a.ecm.ecm_id for a in fp.funded_measures] == \
               [a.ecm.ecm_id for a in rm50.funded_package.funded_measures]

    def test_app_without_budget_has_no_funded_view(self):
        pytest.importorskip("streamlit")
        from pathlib import Path
        from streamlit.testing.v1 import AppTest
        from src.models import Locale
        at = AppTest.from_file(str(Path(__file__).parent.parent / "app_decarb.py"),
                               default_timeout=120)
        at.run()
        at.switch_page("views/decarb_roadmap.py").run()      # the app opens on the home page
        at.radio(key="locale").set_value(Locale.DE.value).run()
        at.session_state["step"] = 1
        at.run()
        at.button(key="btn_analyze").click().run()
        assert at.session_state["roadmap"].funded_package is None
        at.session_state["step"] = 3
        at.run()
        assert not at.exception
        assert not any("Funded Package" in e.label for e in at.expander)
