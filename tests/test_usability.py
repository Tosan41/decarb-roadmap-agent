"""Usability fixes: explicit budget choice, step focus/scroll, SBTi target basis, and
routing a Decarb scenario to the right procurement tool."""
import copy
from pathlib import Path

import pytest

import app_budget_ui as bu
import app_nav_ui
from src import procurement_handoff as ph
from src.sbti_reference import target_basis
from tests.test_procurement_handoff import _munich_to_procurement, de_run, rm50, us_rm  # noqa: F401

ROOT = Path(__file__).resolve().parents[1]
PPA = "views/impact_ppa.py"
DECARB = "views/decarb_roadmap.py"
TAB_DE, TAB_US = "🇩🇪 German buyer comparison", "📍 US single project"


@pytest.fixture
def app():
    pytest.importorskip("streamlit")
    from streamlit.testing.v1 import AppTest
    at = AppTest.from_file(str(ROOT / "app_decarb.py"), default_timeout=300)
    at.run()
    at.switch_page("views/decarb_roadmap.py").run()      # the app opens on the home page
    assert not at.exception, at.exception
    return at


def _focus_scripts(at) -> list[str]:
    """st.html bodies carrying the focus script (AppTest has no typed Html element)."""
    return [e.proto.body for e in at.get("html")
            if app_nav_ui.FOCUS_MARKER in e.proto.body]


def _to_step_2(at, de: bool):
    from src.models import Locale
    if de:
        at.radio(key="locale").set_value(Locale.DE.value).run()
        at.button(key="btn_next_1_de").click().run()
    else:
        at.button(key="btn_next_1").click().run()
    assert not at.exception, at.exception
    assert at.session_state["step"] == 1
    return at


# ── 1. Budget ────────────────────────────────────────────────────────

class TestBudget:
    def test_state_rules(self):
        assert bu.capital_budget_from_state({"de_budget_mode": "none", "de_capital_budget": 80_000}, True) is None
        assert bu.capital_budget_from_state({"de_budget_mode": "set", "de_capital_budget": 80_000}, True) == 80_000
        with pytest.raises(ValueError, match="No budget limit"):
            bu.capital_budget_from_state({"us_budget_mode": "set", "us_capital_budget": None}, False)

    @pytest.mark.parametrize("de,mode,amount,example", [
        (True, "de_budget_mode", "de_capital_budget", 50_000.0),
        (False, "us_budget_mode", "us_capital_budget", 250_000.0)])
    def test_explicit_choice_enables_direct_entry_and_survives_steps(self, app, de, mode, amount, example):
        at = _to_step_2(app, de)
        box = at.number_input(key=amount)
        assert at.radio(key=mode).value == "none" and box.disabled
        assert any("disabled because" in m.value and "No budget limit" in m.value for m in at.markdown)

        at.radio(key=mode).set_value("set").run()
        box = at.number_input(key=amount)
        assert not box.disabled and box.value == example     # prefilled, so −/+ work too
        assert ("EUR" if de else "USD") in box.label
        box.set_value(75_000.0).run()

        at.button(key="btn_back_2").click().run()             # leave the step and come back
        at.button(key="btn_next_1_de" if de else "btn_next_1").click().run()
        assert at.session_state["step"] == 1
        assert at.radio(key=mode).value == "set" and at.number_input(key=amount).value == 75_000.0

        at.radio(key=mode).set_value("none").run()            # kept, but not used
        assert at.number_input(key=amount).value == 75_000.0 and at.number_input(key=amount).disabled

    def test_budget_reaches_the_analysis(self, app):
        at = _to_step_2(app, True)
        at.radio(key="de_budget_mode").set_value("set").run()
        at.number_input(key="de_capital_budget").set_value(60_000.0).run()
        at.button(key="btn_analyze").click().run()
        assert not at.exception and at.session_state["roadmap"].portfolio.capital_budget == 60_000.0


# ── 2. Step focus and scroll ─────────────────────────────────────────

class TestStepFocus:
    def test_step_change_focuses_the_new_heading_widget_edit_does_not(self, app):
        assert not _focus_scripts(app)                         # first load: nothing to move
        at = _to_step_2(app, True)
        (script,) = _focus_scripts(at)
        assert '[data-step-heading=\\"1\\"]' in script or '[data-step-heading="1"]' in script
        assert any('data-step-heading="1"' in m.value and 'tabindex="-1"' in m.value
                   and "Step 2 of 5" in m.value for m in at.markdown)

        at.number_input(key="tgt_pct").set_value(60).run()    # ordinary edit: keep scroll
        assert not _focus_scripts(at)

        at.button(key="btn_analyze").click().run()             # roadmap results
        assert at.session_state["step"] == 2 and len(_focus_scripts(at)) == 1
        at.run()
        assert not _focus_scripts(at)


# ── 3. SBTi target basis ─────────────────────────────────────────────

class TestSbtiTargetBasis:
    def test_planning_target_is_separate_from_the_sbti_reference(self, rm50):
        tb = target_basis(rm50)
        assert tb["methodology_applied"].startswith("None")
        assert tb["planning_target_pct"] == rm50.portfolio.target_reduction_pct
        assert all(v["target_pct"] == tb["planning_target_pct"] for v in rm50.scope_targets.values())
        assert "SBTi methodology applied: none" in tb["summary"]

    def test_sbti_settings_are_display_only(self):
        """Same building and measures with different SBTi settings: roadmap, targets and
        gaps are identical; only the informational panel (category, schedule) differs."""
        from src.de.pipeline import run_german_analysis
        from src.models import SBTiCategory
        from tests.test_de_locale import munich, portfolio
        from tests.test_procurement_handoff import AS_OF

        def run(**kw):
            p = portfolio(munich())
            for k, v in kw.items():
                setattr(p, k, v)
            return run_german_analysis(p, as_of=AS_OF)
        a = run(sbti_category=SBTiCategory.CATEGORY_A, sbti_net_zero_year=2050, scope3_footprint_tons=0)
        b = run(sbti_category=SBTiCategory.CATEGORY_B, sbti_net_zero_year=2040, scope3_footprint_tons=9_000)
        assert a.scope_targets == b.scope_targets and a.remaining_gap_tons == b.remaining_gap_tons
        assert [e.ecm.ecm_id for e in a.all_ecms] == [e.ecm.ecm_id for e in b.all_ecms]
        assert a.annual_emissions == b.annual_emissions
        assert a.neutralization_schedule and not b.neutralization_schedule

    def test_results_and_exports_name_the_target_used(self, app, rm50):
        at = _to_step_2(app, True)
        at.button(key="btn_analyze").click().run()
        at.session_state["step"] = 3
        at.run()
        assert not at.exception
        assert any("Target used in these results" in m.value and "SBTi methodology applied: none" in m.value
                   for m in at.markdown)
        assert any("SBTi reference — informational" in m.value for m in at.markdown)

        import tempfile
        from openpyxl import load_workbook
        from src.output.excel_workbook_de import generate_german_workbook
        with tempfile.TemporaryDirectory() as tmp:
            es = load_workbook(generate_german_workbook(rm50, f"{tmp}/wb.xlsx"))["Targets & Totals"]
        assert es["A15"].value == "Target used" and "SBTi methodology applied: none" in es["B15"].value

    def test_step2_labels_the_versions_informational(self, app):
        at = _to_step_2(app, True)
        assert "planning target" in at.number_input(key="tgt_pct").label.lower()
        assert any("Informational — not applied" in m.value for m in at.markdown)
        assert not any("42%" in m.value and "requires" in m.value.lower() for m in at.markdown)


# ── 4. Procurement handoff routing ───────────────────────────────────

class TestHandoffRouting:
    def test_german_import_opens_the_german_pilot_with_imported_demand(self, app):
        at = _munich_to_procurement(app, 50_000, "btn_proc_funded")
        h = at.session_state[ph.HANDOFF_KEY]
        assert at.session_state["ppa_tab"] == TAB_DE
        assert at.radio(key="ppa_de_buyer_src").value == "imported"
        mwh = h["totals"]["net_grid_demand_kwh"] / 1000
        assert at.number_input(key="ppa_de_imp_mwh").value == pytest.approx(mwh, abs=0.001)
        info = next(i.value for i in at.info if "Imported buyer demand" in i.value)
        assert h["scenario_id"] in info and f"{mwh:,.3f} MWh/yr" in info and "forecast year 2035" in info
        assert "München 80331" in info and "DE-LU" in info and "annual" in info
        assert at.tabs[0].label == TAB_US                      # standalone US entry kept

    def _arrive(self, app, h):
        app.session_state[ph.HANDOFF_KEY] = h
        app.switch_page(PPA).run()
        assert not app.exception, app.exception
        return app

    def test_unsupported_market_asks_before_applying(self, app, rm50):
        h = copy.deepcopy(ph.build_handoff(rm50, ph.FUNDED))       # a European scenario outside DE-LU
        h["sites"][0].update(building="Lyon Office", country="FR", grid_region="FR")
        h["scenario_id"] = "DS-FRONLY1"
        at = self._arrive(app, h)
        r = at.radio(key="ppa_imp_market_widget")
        assert r.value is None and not any(o.startswith("DE-LU") for o in r.options)
        assert at.session_state["ppa_de_buyer_src"] == "manual" and at.session_state["ppa_tab"] == TAB_US
        r.set_value("de_manual").run()
        assert at.session_state["ppa_tab"] == TAB_DE and at.session_state["ppa_de_buyer_src"] == "manual"
        r.set_value("us").run()                   # US buyer comparison, manual demand
        assert at.session_state["ppa_tab"] == "🇺🇸 US buyer comparison"
        assert at.session_state["ppa_us_buyer_src"] == "manual"

    def test_us_scenario_opens_the_us_buyer_comparison(self, app, us_rm):
        at = self._arrive(app, ph.build_handoff(us_rm))
        assert at.session_state["ppa_tab"] == "🇺🇸 US buyer comparison"
        assert at.radio(key="ppa_us_buyer_src").value == "imported"
        assert "ppa_imp_market_widget" not in [r.key for r in at.radio]

    def test_mixed_markets_apply_only_after_choosing_de_lu(self, app, rm50):
        h = copy.deepcopy(ph.build_handoff(rm50, ph.FUNDED))
        fr = copy.deepcopy(h["sites"][0])
        fr.update(building="Lyon Office", country="FR", grid_region="FR", net_grid_demand_kwh=99_000)
        h["sites"].append(fr)
        h["scenario_id"] = "DS-MIXED01"
        at = self._arrive(app, h)
        assert at.radio(key="ppa_imp_market_widget").value is None
        assert at.session_state["ppa_de_buyer_src"] == "manual"
        at.radio(key="ppa_imp_market_widget").set_value("de_lu").run()
        assert not at.exception
        assert at.session_state["ppa_tab"] == TAB_DE and at.radio(key="ppa_de_buyer_src").value == "imported"
        de_mwh = h["sites"][0]["net_grid_demand_kwh"] / 1000      # the French site is not added
        assert at.number_input(key="ppa_de_imp_mwh").value == pytest.approx(de_mwh, abs=0.001)
        assert any(app_nav_ui.FOCUS_MARKER in e.proto.body for e in at.get("html"))
