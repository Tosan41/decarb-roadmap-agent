"""US capital budget → funded package (shared core in src/budget.py, US adapter in
src/us_budget.py).

Before this, the US "budget" was a cost-tier dropdown with fixed dollar amounts: it
filtered the technical roadmap itself, compared cost AFTER incentives with the
budget, ignored prerequisites and interactions, stopped at the first measure that
did not fit, and appeared only in the app. These tests pin the corrected workflow
on the app's prefilled US sample building (HQ Office, Philadelphia).
"""

from dataclasses import replace
from datetime import date

import pytest

from src.budget import BudgetAdapter, build_funded_package, short_id
from src.models import BudgetTier
from src.orchestrator import run_decarb_analysis
from src.planning import planning_start_year
from src.us_budget import us_incentives
from src.us_engine import run_us_sequence

AS_OF = date(2026, 12, 2)


@pytest.fixture(scope="module")
def sample_portfolio():
    """The app's prefilled US sample, exactly as Step 2 builds it."""
    pytest.importorskip("streamlit")
    from pathlib import Path
    from streamlit.testing.v1 import AppTest
    app = Path(__file__).resolve().parents[1] / "app_decarb.py"
    at = AppTest.from_file(str(app), default_timeout=240)
    at.run()
    at.switch_page("views/decarb_roadmap.py").run()      # the app opens on the home page
    at.session_state["step"] = 1
    at.run()
    at.button(key="btn_analyze").click().run()
    assert not at.exception
    return at.session_state["roadmap"].portfolio


def run(portfolio, budget=None, phases=1, **bkw):
    p = replace(portfolio, capital_budget=budget, capital_budget_eur=None, budget_phases=phases)
    if bkw:
        p = replace(p, buildings=[replace(b, **bkw) for b in p.buildings])
    return run_decarb_analysis(p, as_of=AS_OF)


@pytest.fixture(scope="module")
def rm_none(sample_portfolio):
    return run(sample_portfolio)


@pytest.fixture(scope="module")
def rm50(sample_portfolio):
    return run(sample_portfolio, 50_000)


@pytest.fixture(scope="module")
def rm150(sample_portfolio):
    return run(sample_portfolio, 150_000)


def ids(recs):
    return [a.ecm.ecm_id for a in recs]


class TestSample:
    def test_is_the_app_sample(self, sample_portfolio):
        b = sample_portfolio.buildings[0]
        assert (b.name, b.gross_area_sf, b.electricity_kwh, b.natural_gas_therms) == \
            ("HQ Office", 150_000, 2_400_000, 45_000)
        assert (sample_portfolio.base_year, sample_portfolio.target_year) == (2024, 2035)
        assert b.budget_tier == BudgetTier.MODERATE and b.has_bms


class TestFundedPackage:
    def test_fits_gross_budget(self, rm50, rm150):
        for rm, budget in ((rm50, 50_000), (rm150, 150_000)):
            fp = rm.funded_package
            assert fp.total_gross_cost <= budget
            assert fp.headroom == pytest.approx(budget - fp.total_gross_cost)
            assert fp.total_gross_cost == sum(a.installed_cost for a in fp.funded_measures)

    def test_budgets_give_different_packages(self, rm50, rm150):
        f50, f150 = rm50.funded_package, rm150.funded_package
        assert set(ids(f50.funded_measures)) < set(ids(f150.funded_measures))
        assert "ECM-DE" not in "".join(ids(f150.funded_measures))
        assert {"LTG-005", "LTG-017"} <= set(ids(f50.deferred_measures))
        assert ids(f150.deferred_measures) == ["HVC-045"]

    def test_full_roadmap_independent_of_budget(self, rm_none, rm50, rm150):
        # The old tier dropdown filtered measures; the gross budget never does
        sig = lambda rm: ([(a.ecm.ecm_id, a.annual_co2_savings_tons) for a in rm.all_ecms],
                          [(p.start_year, p.end_year, len(p.ecms)) for p in rm.phases])
        assert sig(rm50) == sig(rm_none) == sig(rm150)
        assert rm_none.funded_package is None

    def test_every_deferral_has_a_reason(self, rm50):
        fp = rm50.funded_package
        for a in fp.deferred_measures:
            assert "of the budget remains" in fp.deferred_reason[(a.building.name, a.ecm.ecm_id)]

    def test_period_is_phase_1(self, rm50):
        fp = rm50.funded_package
        assert fp.budget_period == "Phase 1 (2027–2028)" and fp.out_of_period_count == 9
        assert all(a.recommended_phase == 1 for a in fp.funded_measures + fp.deferred_measures)


class TestIncentivesSeparate:
    def test_rebate_shown_separately(self, rm150):
        fp = rm150.funded_package
        assert fp.total_estimated_grants == pytest.approx(7_500)        # LTG-005 utility rebate
        assert (fp.total_beg, fp.total_isfp) == (0.0, 7_500.0)
        assert fp.incentive_parts == ("Federal solar credit", "Utility rebate")
        assert fp.net_cost_after_grants == pytest.approx(fp.total_gross_cost - 7_500)

    def test_incentives_match_engine_net_cost(self, rm150):
        for a in rm150.funded_package.funded_measures:
            assert sum(us_incentives(a)) == pytest.approx(a.installed_cost - a.net_cost_after_incentives)

    def test_budget_tested_on_gross_not_net(self, sample_portfolio, rm150):
        # A budget between the package's net and gross cost must NOT fund it all
        full = rm150.funded_package
        rm = run(sample_portfolio, full.total_gross_cost - 1)
        assert rm.funded_package.total_gross_cost <= full.total_gross_cost - 1
        assert len(rm.funded_package.funded_measures) < len(full.funded_measures)


class TestInteractions:
    def test_savings_recalculated_with_interactions(self, rm150):
        fp = rm150.funded_package
        ctx = rm150.locale_details["budget_contexts"]["HQ Office"]
        rerun = run_us_sequence(ctx, set(ids(fp.funded_measures)))
        assert sum(a.annual_co2_savings_tons for a in rerun) == pytest.approx(fp.funded_co2_savings_t)
        standalone = sum(ctx.standalone[i].annual_co2_savings_tons for i in ids(fp.funded_measures))
        assert fp.funded_co2_savings_t < 0.95 * standalone          # overlaps are not double counted

    def test_target_gap(self, rm50):
        fp = rm50.funded_package
        st = rm50.scope_targets
        t1, t2 = st["scope1"]["target_tons_exact"], st["scope2"]["target_tons_exact"]
        assert fp.target_gap_t == pytest.approx(max(0, t1 - fp.funded_scope1_t) + max(0, t2 - fp.funded_scope2_t))


class TestPrerequisites:
    def test_bas_in_place_satisfies_controls(self, rm150):
        funded = set(ids(rm150.funded_package.funded_measures))
        assert {"CTL-002", "CTL-005", "HVC-026"} <= funded           # CTL-001 BAS exists

    def test_no_bas_blocks_dependent_controls(self, sample_portfolio):
        rm = run(sample_portfolio, 1_000_000, phases=3, has_bms=False)
        fp = rm.funded_package
        funded = set(ids(fp.funded_measures))
        dependents = {a.ecm.ecm_id for a in rm.all_ecms if "CTL-001" in a.ecm.prerequisite_ecms}
        assert dependents and not dependents & funded
        for i in dependents:
            assert "needs prerequisite CTL-001" in fp.deferred_reason[("HQ Office", i)]

    def test_shared_core_buys_prerequisite_bundle(self, rm50):
        """Stub adapter: dependent D needs P; budget only covers both together."""
        rm = rm50
        recs = [a for a in rm.all_ecms if a.recommended_phase == 1][:2]
        dep, pre = recs
        deps = {dep.ecm.ecm_id: [pre.ecm.ecm_id]}
        adapter = BudgetAdapter(
            contexts={"HQ Office": None},
            rerun=lambda b, sel: [a for a in recs if a.ecm.ecm_id in sel],
            deps=lambda a: deps.get(a.ecm.ecm_id, []),
            incentives=lambda a: (0.0, 0.0), energy=lambda a: 0.0, energy_kwh=lambda a: 0.0)
        only = [a for a in rm.all_ecms if a.recommended_phase == 1 and a not in recs]
        rm_stub = replace(rm, all_ecms=recs + [replace(a, recommended_phase=2) for a in only])
        both = dep.installed_cost + pre.installed_cost
        fp = build_funded_package(rm_stub, both, adapter)
        assert set(ids(fp.funded_measures)) == {dep.ecm.ecm_id, pre.ecm.ecm_id}
        fp = build_funded_package(rm_stub, max(dep.installed_cost, pre.installed_cost) - 1 + 0, adapter) \
            if pre.installed_cost > dep.installed_cost else None
        if fp is not None:   # prerequisite alone unaffordable → dependent cannot be bought without it
            assert dep.ecm.ecm_id not in ids(fp.funded_measures)


class TestPlanningWindow:
    def test_no_work_before_analysis(self, rm_none):
        start = planning_start_year(2024, AS_OF)
        assert start == 2027
        assert min(a.implementation_year for a in rm_none.all_ecms) == start
        assert rm_none.locale_details["planning"]["start_year"] == start

    def test_phase_labels_match_years(self, rm_none):
        # Previously: implementation year = base year + phase (2025/2026/2027), outside the
        # labelled windows 2024–2026 / 2027–2029 / 2030–2035
        for ph in rm_none.phases:
            for a in ph.ecms:
                assert a.implementation_year == ph.start_year
        assert [(p.start_year, p.end_year) for p in rm_none.phases] == \
            [(2027, 2028), (2029, 2031), (2032, 2035)]


class TestOutputsAgree:
    @pytest.fixture(scope="class")
    def workbook(self, rm150, tmp_path_factory):
        from src.output.excel_workbook_us import generate_us_workbook
        p = tmp_path_factory.mktemp("us") / "us.xlsx"
        generate_us_workbook(rm150, str(p))
        return str(p)

    def test_workbook_values_match(self, rm150, workbook):
        formulas = pytest.importorskip("formulas")
        from openpyxl import load_workbook
        from src.output.excel_workbook_us import FP, FP_FIRST
        sol = formulas.ExcelModel().loads(workbook).finish().calculate()

        def val(cell):
            key = next(k for k in sol if k.upper().endswith(f"FUNDED PACKAGE'!{cell}"))
            return float(sol[key].value[0][0])
        fp = rm150.funded_package
        ws = load_workbook(workbook)[FP]
        assert ws["B5"].value == fp.budget_period
        assert [ws[f"A{r}"].value for r in range(FP_FIRST, FP_FIRST + len(fp.funded_measures))] \
            == ids(fp.funded_measures)
        assert str(ws[f"H{FP_FIRST}"].value).startswith("=")          # live formulas
        assert val("B4") == 150_000
        assert val("B6") == pytest.approx(fp.total_gross_cost)
        assert val("B10") == pytest.approx(fp.total_estimated_grants, abs=0.01)
        assert val("B9") == pytest.approx(fp.total_isfp, abs=0.01)
        assert val("B12") == pytest.approx(fp.funded_co2_savings_t, abs=0.005)
        assert val("B15") == pytest.approx(fp.funded_energy_savings, abs=0.5)
        assert val("B17") == pytest.approx(fp.target_gap_t, abs=0.005)
        assert val("B19") == pytest.approx(rm150.total_co2_reduction_tons, abs=0.05)
        assert val("B20") == len(fp.funded_measures)
        assert val("B21") == pytest.approx(sum(a.annual_cost_savings for a in fp.funded_measures), abs=2)
        tt = load_workbook(workbook)["Targets & Totals"]
        assert any(str(tt[f"A{r}"].value or "") == f"Budget Scenario — {fp.budget_period}"
                   for r in range(1, tt.max_row + 1))
        es = load_workbook(workbook)["Executive Summary"]
        assert f"Funded package — $150,000 gross budget, {fp.budget_period}" in [c.value for c in es[7]]

    def test_memo(self, rm150, tmp_path, monkeypatch):
        from src.output import pdf_exec_memo as memo
        text, tables = [], []
        op, ot, osec = memo._Doc.para, memo._Doc.table, memo._Doc.section
        monkeypatch.setattr(memo._Doc, "para", lambda self, t, *a, **k: (text.append(t), op(self, t, *a, **k))[1])
        monkeypatch.setattr(memo._Doc, "section", lambda self, t, *a, **k: (text.append(t), osec(self, t, *a, **k))[1])
        monkeypatch.setattr(memo._Doc, "table", lambda self, h, rows, *a, **k: (tables.append((h, rows, k.get("total"))), ot(self, h, rows, *a, **k))[1])
        memo.generate_exec_memo(rm150, str(tmp_path / "m.pdf"), as_of=AS_OF)
        t = "\n".join(text)
        fp = rm150.funded_package
        assert f"Budget scenario — {fp.budget_period}" in t
        assert (f"Within your $150,000 budget, {len(fp.funded_measures)} measures can be "
                f"implemented for ${fp.total_gross_cost:,.0f} gross capex") in t
        assert "$7,500 in incentives (federal solar credit + utility rebates)" in t
        assert "Incentive eligibility requires verification" in t
        assert f"remaining {fp.target_gap_t:,.1f} tCO₂e gap" in t
        assert fp.planning_note in t
        h, rows, total = next(x for x in tables if x[0][0] == "Funded measure")
        assert h[2] == "kBtu/yr saved"
        assert [r[0].split()[0] for r in rows] == ids(fp.funded_measures)
        assert total[1] == f"${fp.total_gross_cost:,.0f}" and total[3] == f"{fp.funded_co2_savings_t:,.2f}"


def test_app_us_budget_end_to_end():
    pytest.importorskip("streamlit")
    from pathlib import Path
    from streamlit.testing.v1 import AppTest
    app = Path(__file__).resolve().parents[1] / "app_decarb.py"
    at = AppTest.from_file(str(app), default_timeout=240)
    at.run()
    at.switch_page("views/decarb_roadmap.py").run()      # the app opens on the home page
    at.session_state["step"] = 1
    at.run()
    assert not any("$" in o for o in at.selectbox(key="tgt_budget").options)   # scope, not money
    at.radio(key="us_budget_mode").set_value("set").run()
    at.number_input(key="us_capital_budget").set_value(150_000).run()
    at.button(key="btn_analyze").click().run()
    assert not at.exception
    fp = at.session_state["roadmap"].funded_package
    assert fp is not None and fp.currency == "$"
    at.session_state["step"] = 3
    at.run()
    assert not at.exception
    assert any(e.label == f"Funded Package ($150,000 budget) · {fp.budget_period}" for e in at.expander)
    metrics = {m.label: m.value for m in at.metric}
    assert metrics["Gross installed capex"] == f"${fp.total_gross_cost:,.0f}"
    assert metrics["Estimated incentives"] == "$7,500"
    assert metrics["Funded CO₂ savings"] == f"{fp.funded_co2_savings_t:,.1f} t/yr"
    assert any(fp.planning_note in c.value for c in at.caption)
    deferred = next(d.value for d in at.dataframe if "Why" in d.value.columns)
    assert list(deferred["Measure"].str.split().str[0]) == ["HVC-045"]
