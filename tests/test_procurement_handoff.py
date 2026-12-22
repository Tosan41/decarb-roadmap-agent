"""Decarb scenario → RE procurement handoff (src/procurement_handoff.py) and its use
on the RE Procurement & Co-Benefits page."""
import json
from datetime import date
from pathlib import Path

import pytest

from src import impact_ppa_ui as ui
from src import procurement_handoff as ph
from src.de.pipeline import run_german_analysis
from tests.test_de_locale import munich, portfolio

AS_OF = date(2026, 11, 30)
ROOT = Path(__file__).resolve().parents[1]


def de_run(budget=None):
    return run_german_analysis(portfolio(munich(), capital_budget_eur=budget), as_of=AS_OF)


@pytest.fixture(scope="module")
def rm50():
    return de_run(50_000)


@pytest.fixture(scope="module")
def rm150():
    return de_run(150_000)


@pytest.fixture(scope="module")
def us_rm():
    from src.models import PortfolioInput
    from src.orchestrator import run_decarb_analysis
    from tests.test_us_engine import bld
    return run_decarb_analysis(PortfolioInput(
        client_name="Acme", buildings=[bld()], base_year=2024, target_year=2035,
        include_renewables=True, include_electrification=True, capital_budget=150_000), as_of=AS_OF)


# ── Handoff record ───────────────────────────────────────────────────

class TestGermanHandoff:
    def test_record_shape(self, rm50):
        h = ph.build_handoff(rm50, ph.FUNDED)
        s = h["sites"][0]
        assert h["scenario_id"].startswith("DS-") and h["time_resolution"] == "annual"
        assert h["analysis_date"] == "2026-11-30" and "€50,000" in h["scenario_label"]
        assert (s["location"]["municipality"], s["location"]["postcode"], s["country"]) == ("München", "80331", "DE")
        assert s["grid_region"] == "DE-LU" and s["building_type"] == "Office"
        assert {m["ecm_id"] for m in h["measures"]} == {a.ecm.ecm_id for a in rm50.funded_package.funded_measures}
        assert ph.handoff_title(h) == "Munich Office, München 80331, Germany"

    def test_full_roadmap_matches_per_measure_electricity(self, rm50):
        """Re-run state agrees with the roadmap's own per-measure electricity deltas."""
        s = ph.build_handoff(rm50, ph.FULL)["sites"][0]
        delta = sum(a.energy_delta_kwh.get("electricity", 0) for a in rm50.all_ecms)
        assert abs(s["net_grid_demand_kwh"] - (s["baseline_grid_kwh"] - delta)) <= 2
        assert s["baseline_grid_kwh"] == 60_000
        assert s["onsite_generation_kwh"] > 0          # full roadmap includes rooftop PV
        assert s["net_grid_demand_kwh"] == s["post_retrofit_grid_demand_kwh"] - s["onsite_generation_kwh"]

    def test_budgets_give_different_scenarios(self, rm50, rm150):
        h50, h150 = ph.build_handoff(rm50, ph.FUNDED), ph.build_handoff(rm150, ph.FUNDED)
        assert h50["scenario_id"] != h150["scenario_id"]
        assert h50["totals"]["net_grid_demand_kwh"] != h150["totals"]["net_grid_demand_kwh"]
        # the full roadmap does not depend on the budget, and its ID says so
        assert ph.build_handoff(rm50)["scenario_id"] == ph.build_handoff(rm150)["scenario_id"]

    def test_id_is_deterministic(self, rm50):
        assert ph.build_handoff(rm50, ph.FUNDED) == ph.build_handoff(de_run(50_000), ph.FUNDED)

    def test_funded_view_needs_a_budget(self):
        with pytest.raises(ValueError, match="no Funded Package"):
            ph.build_handoff(de_run(None), ph.FUNDED)


class TestUSHandoff:
    def test_matches_per_measure_electricity(self, us_rm):
        h = ph.build_handoff(us_rm)
        s = h["sites"][0]
        saved = sum(a.elec_kwh_saved for a in us_rm.all_ecms)
        assert abs(s["net_grid_demand_kwh"] - (s["baseline_grid_kwh"] - saved)) <= 2
        assert s["grid_region"] == "RFCE" and s["country"] == "US"
        assert s["onsite_generation_kwh"] > 0 and h["workflow"] == "us"

    def test_contractual_instruments_do_not_reduce_demand(self, us_rm, monkeypatch):
        """Measures in CONTRACTUAL_MEASURES are excluded from the re-run and listed.
        (The engine keeps none of REN-004/009/010 today, so PV stands in for one.)"""
        base = ph.build_handoff(us_rm)["sites"][0]
        monkeypatch.setitem(ph.CONTRACTUAL_MEASURES, "REN-001", "stand-in")
        h = ph.build_handoff(us_rm)
        s = h["sites"][0]
        assert [m["ecm_id"] for m in h["excluded_contractual_measures"]] == ["REN-001"]
        assert "REN-001" not in {m["ecm_id"] for m in h["measures"]}
        assert s["onsite_generation_kwh"] < base["onsite_generation_kwh"]
        assert any("Contractual" in n for n in h["notes"])


# ── Impact PPA side ──────────────────────────────────────────────────

class TestImportedComparison:
    def _run(self, h, profile=ui.IMPORT_ANNUAL, mwh=None, **kw):
        mwh = mwh or h["totals"]["net_grid_demand_kwh"] / 1000
        buyer = ui.imported_buyer(h, mwh, "München 80331", "DE-LU", "", profile, **kw)
        return ui.run_comparison(buyer, source=ui.source_scenario(h, buyer, profile))

    def test_annual_import_leaves_hourly_matching_open(self, rm50):
        r = self._run(ph.build_handoff(rm50, ph.FUNDED))
        for b in r["comparison"]["bids"]:
            hm = b["scope2_accounting"]["proposed_view"]["hourly_matching"]
            assert hm["status"] != "quantified" and hm["matched_pct_no_storage"] is None
            assert any("annual data only" in x for x in hm["reasons_not_quantified"])

    def test_scenario_id_in_comparison_and_exports(self, rm50):
        h = ph.build_handoff(rm50, ph.FUNDED)
        r = self._run(h)
        sid = h["scenario_id"]
        assert r["comparison"]["source_scenario"]["scenario_id"] == sid
        assert json.loads(r["json"])["source_scenario"]["scenario_id"] == sid
        assert r["markdown"].splitlines()[0].endswith(sid) and "## Source scenario" in r["markdown"]
        for label in (ui.LABEL_POST_RETROFIT, ui.LABEL_GRID_IMPORTS):      # exports carry the labels
            assert label in r["markdown"]
        ps = json.loads(r["json"])["procurement_summary"]
        assert ps["forecast_grid_imports_after_onsite_generation_mwh"] == pytest.approx(
            h["totals"]["net_grid_demand_kwh"] / 1000, abs=0.05)
        assert ps["post_retrofit_electricity_demand_mwh"] == pytest.approx(
            h["totals"]["post_retrofit_grid_demand_kwh"] / 1000, abs=0.05)
        assert ps["forecast_basis"] == ui.scenario_basis(h) and "baseline" in ps["forecast_basis"]
        assert all(row["source_scenario_id"] == sid for row in r["checklist"])
        assert r["comparison"]["buyer"]["annual_consumption_mwh"] == pytest.approx(
            h["totals"]["net_grid_demand_kwh"] / 1000)
        assert r["comparison"]["buyer"]["load_location"]["latitude"] is None   # not invented

    def test_override_is_recorded(self, rm50):
        r = self._run(ph.build_handoff(rm50, ph.FUNDED), mwh=55.0)
        src = r["comparison"]["source_scenario"]
        assert src["consumption_overridden"] and src["annual_consumption_used_mwh"] == 55.0
        assert "(overridden by user)" in r["markdown"]

    def test_representative_profile_is_labelled_estimate(self, rm50):
        h = ph.build_handoff(rm50, ph.FUNDED)
        r = self._run(h, ui.IMPORT_OFFICE)
        lp = r["comparison"]["buyer"]["load_profile"]
        assert lp.startswith("Synthetic") and "ESTIMATE" in lp and h["scenario_id"] in lp
        assert "ESTIMATE" in r["comparison"]["source_scenario"]["hourly_profile"]
        hm = r["comparison"]["bids"][0]["scope2_accounting"]["proposed_view"]["hourly_matching"]
        assert hm["status"] == "quantified"

    def test_uploaded_profile(self, rm50):
        h = ph.build_handoff(rm50, ph.FUNDED)
        kwh = ui.parse_hourly_csv(("load_kwh\n" + "\n".join(["5"] * 8760)).encode())
        r = self._run(h, ui.IMPORT_UPLOAD, upload_kwh=kwh, upload_name="meter.csv")
        assert r["comparison"]["buyer"]["annual_consumption_mwh"] == pytest.approx(43.8)
        assert "meter.csv" in r["comparison"]["buyer"]["load_profile"]
        with pytest.raises(ValueError, match="8,760"):
            ui.parse_hourly_csv(("\n".join(["5"] * 8784)).encode())

    def test_non_german_sites_are_not_offered_to_the_pilot(self, us_rm):
        assert ui.de_lu_sites(ph.build_handoff(us_rm)) == []

    def test_hourly_note_text(self):
        assert ui.hourly_note("Office", "München 80331, Germany") == (
            "Hourly matching assessment requires an hourly load profile. The imported demand is "
            "annual only. To run hourly matching, upload an hourly profile or use a representative "
            "profile for Office in München 80331, Germany.")


# ── End to end through the app ───────────────────────────────────────

def _munich_to_procurement(at, budget: float, view_button: str):
    from src.models import Locale
    at.switch_page("views/decarb_roadmap.py").run()
    at.session_state["step"] = 0                 # start over, as "New analysis" does
    at.run()
    at.radio(key="locale").set_value(Locale.DE.value).run()
    at.button(key="btn_next_1_de").click().run()
    at.session_state["step"] = 1
    at.run()
    at.radio(key="de_budget_mode").set_value("set").run()
    at.number_input(key="de_capital_budget").set_value(float(budget)).run()
    at.button(key="btn_analyze").click().run()
    assert not at.exception, at.exception
    at.session_state["step"] = 3
    at.run()
    at.button(key=view_button).click().run()
    assert not at.exception, at.exception
    # st.switch_page rendered the procurement page in this run...
    assert [t.value for t in at.title] == ["⚡ RE Procurement & Co-Benefits"]
    # ...but AppTest's next run would return to its last explicitly set page, whereas a
    # browser stays on the new URL. Set AppTest's page to match the browser.
    at.switch_page("views/impact_ppa.py").run()
    assert not at.exception, at.exception
    return at


@pytest.fixture
def app():
    pytest.importorskip("streamlit")
    from streamlit.testing.v1 import AppTest
    at = AppTest.from_file(str(ROOT / "app_decarb.py"), default_timeout=300)
    at.run()
    at.switch_page("views/decarb_roadmap.py").run()      # the app opens on the home page
    return at


def test_connected_flow_end_to_end(app):
    at = _munich_to_procurement(app, 50_000, "btn_proc_funded")
    h50 = at.session_state[ph.HANDOFF_KEY]
    assert h50["scenario_view"] == ph.FUNDED and "€50,000" in h50["scenario_label"]
    # Landed on the procurement page, pre-filled
    assert at.radio(key="ppa_de_buyer_src").value == "imported"
    assert at.number_input(key="ppa_de_imp_mwh").value == pytest.approx(
        h50["totals"]["net_grid_demand_kwh"] / 1000, abs=0.001)
    assert at.text_input(key="ppa_de_imp_zone").value == "DE-LU"
    assert at.text_input(key="ppa_de_imp_loc").value == "München 80331"
    banner = next(i.value for i in at.info if "Demand imported" in i.value)
    assert h50["scenario_id"] in banner and "Bürogebäude München, München 80331, Germany" in banner and f"{h50['totals']['net_grid_demand_kwh'] / 1000:,.3f} MWh/yr" in banner
    assert any(i.value.startswith("Hourly matching assessment requires") for i in at.info)
    assert "forecast grid imports after on-site generation" in banner and "funded package" in banner
    assert f"{h50['base_year']} baseline" in banner

    at.radio(key="ppa_de_mode").set_value("illustrative").run()      # the demo bids (scaling is demo-only)
    at.button(key="ppa_btn_de").click().run()
    assert not at.exception, at.exception
    (r,) = at.session_state["ppa_de_results"].values()
    ps = r["comparison"]["procurement_summary"]
    # A single building against utility-scale demo bids: auto-scaled, so coverage is meaningful
    assert ps["bid_sizing"]["mode"] == "scaled"
    assert all(f["indicative_annual_coverage_pct"] < 200 for f in ps["bid_fit"])
    assert any(m.value == ui.HOURLY_NOT_ASSESSED.join("**" * 2) or ui.HOURLY_NOT_ASSESSED in m.value
               for m in at.markdown)
    assert not any("Hourly matched (no storage)" in m.label for m in at.metric)
    assert r["comparison"]["source_scenario"]["scenario_id"] == h50["scenario_id"]
    assert h50["scenario_id"] in r["markdown"] and h50["scenario_id"] in r["json"]
    assert all(b["scope2_accounting"]["proposed_view"]["hourly_matching"]["status"] != "quantified"
               for b in r["comparison"]["bids"])

    # Second scenario: €150k funded package → different demand, re-filled
    at = _munich_to_procurement(at, 150_000, "btn_proc_funded")
    h150 = at.session_state[ph.HANDOFF_KEY]
    assert h150["scenario_id"] != h50["scenario_id"]
    assert h150["totals"]["net_grid_demand_kwh"] != h50["totals"]["net_grid_demand_kwh"]
    assert at.number_input(key="ppa_de_imp_mwh").value == pytest.approx(
        h150["totals"]["net_grid_demand_kwh"] / 1000, abs=0.001)
    assert "ppa_de_results" not in at.session_state      # old results not shown under the new source

    # Full-roadmap button sends the full roadmap
    at = _munich_to_procurement(at, 150_000, "btn_proc_full")
    assert at.session_state[ph.HANDOFF_KEY]["scenario_view"] == ph.FULL


def test_standalone_procurement_without_import(app):
    app.switch_page("views/impact_ppa.py").run()
    assert ph.HANDOFF_KEY not in app.session_state
    assert not any("Demand imported" in i.value for i in app.info)
    app.radio(key="ppa_de_mode").set_value("illustrative").run()
    assert app.selectbox(key="ppa_de_case").value == "all"         # manual entry as before
    app.button(key="ppa_btn_de").click().run()
    assert not app.exception and not app.error
    assert list(app.session_state["ppa_de_results"]) == ["annual_only", "office", "flat_24_7"]
    assert "source_scenario" not in app.session_state["ppa_de_results"]["office"]["comparison"]


def test_clear_import_returns_to_manual(app):
    at = _munich_to_procurement(app, 50_000, "btn_proc_funded")
    at.button(key="ppa_btn_clear_import").click().run()
    assert ph.HANDOFF_KEY not in at.session_state
    assert at.selectbox(key="ppa_de_city") is not None and at.number_input(key="ppa_de_mwh") is not None
