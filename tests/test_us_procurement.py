"""US buyer-demand comparison: a US decarb scenario's forecast grid imports against two
entered US bids (src/us_procurement.py, the "US buyer comparison" tab, and its exports).

The Philadelphia HQ Office sample with a $250,000 Phase 1 budget is the acceptance
scenario: 13 funded measures, $151,365 gross, 1,922,462 kWh/yr of 2035 grid imports."""
import copy
from dataclasses import replace
from io import BytesIO
from pathlib import Path

import pytest

import app_nav_ui
from src import procurement_handoff as ph
from src import us_procurement as up

ROOT = Path(__file__).resolve().parents[1]
PPA = "views/impact_ppa.py"
TAB_USB, TAB_US, TAB_DE = "🇺🇸 US buyer comparison", "📍 US single project", "🇩🇪 German two-bid pilot"
W = {d: 0.2 for d in ("public_health", "economic_development", "ecosystem_services",
                      "community_benefits", "grid_reliability")}


def _app():
    pytest.importorskip("streamlit")
    from streamlit.testing.v1 import AppTest
    at = AppTest.from_file(str(ROOT / "app_decarb.py"), default_timeout=300)
    at.run()
    assert not at.exception, at.exception
    return at


@pytest.fixture(scope="module")
def phl():
    """Philadelphia sample, $250,000 gross, Phase 1 — through the app, as a user would."""
    at = _app()
    at.button(key="btn_next_1").click().run()
    at.radio(key="us_budget_mode").set_value("set").run()
    at.number_input(key="us_capital_budget").set_value(250_000.0).run()
    at.button(key="btn_analyze").click().run()
    assert not at.exception, at.exception
    return at.session_state["roadmap"]


@pytest.fixture(scope="module")
def h_funded(phl):
    return ph.build_handoff(phl, ph.FUNDED)


@pytest.fixture(scope="module")
def h_full(phl):
    return ph.build_handoff(phl, ph.FULL)


def _run(h, bids, positions=()):
    mk = up.us_markets(h)[0]["market"]
    buyer = up.buyer_from_import(h, mk, up.us_markets(h)[0]["net_grid_demand_kwh"] / 1000)
    ex = up.existing_summary(list(positions), h["target_year"], mk)
    return up.run_us_comparison(buyer, bids, W, ex, up.source_from_import(h, mk, buyer), demo=True)


class TestAcceptanceScenario:
    def test_philadelphia_250k_phase1(self, phl, h_funded):
        fp = phl.funded_package
        assert len(fp.funded_measures) == 13 and fp.total_gross_cost == 151_365
        assert fp.budget_period.startswith("Phase 1")
        assert h_funded["totals"]["net_grid_demand_kwh"] == 1_922_462
        assert (h_funded["target_year"], h_funded["workflow"]) == (2035, "us")
        assert [s["grid_region"] for s in h_funded["sites"]] == ["RFCE"]

    def test_full_roadmap_is_a_different_demand(self, h_funded, h_full):
        assert h_full["scenario_id"] != h_funded["scenario_id"]
        assert h_full["totals"]["net_grid_demand_kwh"] != h_funded["totals"]["net_grid_demand_kwh"]


class TestBidFit:
    def test_imported_demand_applied_before_existing_procurement(self, h_funded):
        r = _run(h_funded, up.synthetic_demo_bids(1922.462))
        s = r["comparison"]["procurement_summary"]
        src = r["comparison"]["source_scenario"]
        assert s["buyer_demand_exact_mwh"] == pytest.approx(1922.462)
        assert src["imported_net_grid_demand_kwh"] == 1_922_462 and src["scenario_id"] == h_funded["scenario_id"]
        assert (s["market"], s["forecast_year"], s["units"], s["time_resolution"]) == ("RFCE", 2035, "MWh/yr", "annual")
        ex = s["existing_procurement"]
        assert ex["zero_assumption"] and "ASSUMPTION" in ex["label"]
        assert s["remaining_volume_to_procure_mwh"] == pytest.approx(1922.5)

    def test_existing_positions_by_year_market_and_kind(self):
        pos = [up.ExistingPosition("Unbundled RECs", 150, 2030, 2040, up.ALL_US, up.UNCONFIRMED),
               up.ExistingPosition("Physical or sleeved PPA", 100, 2026, 2045, "RFCE", up.CONFIRMED),
               up.ExistingPosition("Unbundled RECs", 50, 2020, 2030),            # expired by 2035
               up.ExistingPosition("Physical or sleeved PPA", 70, 2026, 2045, "ERCT", up.CONFIRMED)]  # other market
        ex = up.existing_summary(pos, 2035, "RFCE")
        assert ex["applicable_mwh"] == 250 and ex["physical_supply_mwh"] == 100
        assert ex["attribute_financial_mwh"] == 150 and ex["unconfirmed_mwh"] == 150
        assert [p["applies"] for p in ex["positions"]] == [True, True, False, False]
        assert "UNCONFIRMED" in ex["label"] and not ex["zero_assumption"]
        none_apply = up.existing_summary(pos[2:], 2035, "RFCE")
        assert none_apply["zero_assumption"] and "none of the entered positions" in none_apply["label"]

    def test_zero_remaining_shows_surplus_and_undefined_coverage(self, h_funded):
        bids = up.synthetic_demo_bids(1922.462)
        r = _run(h_funded, bids, [up.ExistingPosition("Physical or sleeved PPA", 5_000, 2026, 2045,
                                                      "RFCE", up.CONFIRMED)])
        s = r["comparison"]["procurement_summary"]
        assert s["remaining_volume_to_procure_mwh"] == 0
        for f, b in zip(s["bid_fit"], bids):
            assert f["coverage_of_remaining_pct"] is None and f["coverage_label"].startswith("undefined")
            assert f["surplus_shortfall_mwh_yr"] == pytest.approx(b.contracted_mwh, abs=0.05)
            assert f["fit"] == "surplus"

    def test_bid_volumes_fixed_coverage_moves_with_demand(self, h_funded, h_full):
        bids = up.synthetic_demo_bids(1922.462)          # sized once, then kept as entered
        a, b = _run(h_funded, bids), _run(h_full, bids)
        fa, fb = (x["comparison"]["procurement_summary"]["bid_fit"] for x in (a, b))
        assert [f["contracted_mwh_yr"] for f in fa] == [f["contracted_mwh_yr"] for f in fb] == [1730.2, 2210.8]
        assert fa[0]["coverage_of_remaining_pct"] == pytest.approx(90.0)
        assert fb[0]["coverage_of_remaining_pct"] > 100        # raw, not capped
        assert fa[0]["fit"] == "shortfall" and fb[0]["fit"] == "surplus"
        assert fa[0]["surplus_shortfall_mwh_yr"] != fb[0]["surplus_shortfall_mwh_yr"]

    def test_separate_assessments_and_labels(self, h_funded):
        r = _run(h_funded, up.synthetic_demo_bids(1922.462))
        comp = r["comparison"]
        s = comp["procurement_summary"]
        assert all(h["label"] == "Hourly matching not assessed" for h in s["hourly_matching"].values())
        assert all(b["synthetic"] and b["data_label"] == up.SYNTHETIC_LABEL for b in comp["bids"])
        cats = [f["instrument_category"] for f in s["bid_fit"]]
        assert cats[0] == up.PHYSICAL and cats[1].startswith("Financial")
        solar, wind = comp["bids"]
        assert solar["summary"]["generation_location"]["bidding_zone"] == "RFCE"      # generation ≠ buyer location
        assert wind["summary"]["generation_location"]["bidding_zone"] != "RFCE"
        assert comp["buyer"]["load_location"]["name"].startswith("Philadelphia")
        for b in comp["bids"]:
            assert b["electricity_system"]["system_impact"]["status"] == "ESTIMATE"
            assert b["cobenefits"]["assessment"]["composite_score"] is not None

    def test_hourly_matching_with_uploaded_profiles(self, h_full):
        mk = "RFCE"
        load_kwh = [1_626_392 / 8760] * 8760
        buyer = up.buyer_from_import(h_full, mk, 1626.392, load_kwh, "load.csv")
        bids = up.synthetic_demo_bids(1626.392)
        prof = [bids[0].annual_generation_mwh / 4380 if 8 <= h % 24 < 20 else 0.0 for h in range(8760)]
        bids[0] = replace(bids[0], generation_profile_mwh=prof, generation_profile_name="solar.csv",
                          storage_mw=0.2, storage_mwh=0.8)
        r = up.run_us_comparison(buyer, bids, W, up.existing_summary([], 2035, mk),
                                 up.source_from_import(h_full, mk, buyer), demo=True)
        hm = r["comparison"]["procurement_summary"]["hourly_matching"]
        solar, wind = (hm[b.name] for b in bids)
        assert solar["assessed"] and solar["storage_dispatch_included"]
        assert "solar.csv" in solar["generation_profile"] and "load.csv" in solar["load_profile"]
        assert not wind["assessed"] and wind["label"] == "Hourly matching not assessed"


class TestMarkets:
    def test_multi_market_portfolio_groups_demand(self, h_funded):
        h = copy.deepcopy(h_funded)
        tx = copy.deepcopy(h["sites"][0])
        tx.update(building="Austin Office", grid_region="ERCT", net_grid_demand_kwh=500_000)
        tx["location"]["region"] = "Texas"
        h["sites"].append(tx)
        m = {g["market"]: g["net_grid_demand_kwh"] for g in up.us_markets(h)}
        assert m == {"RFCE": 1_922_462, "ERCT": 500_000}
        buyer = up.buyer_from_import(h, "ERCT", 500.0)
        src = up.source_from_import(h, "ERCT", buyer)
        assert src["sites_in_other_markets"] == ["HQ Office"] and src["imported_net_grid_demand_mwh"] == 500


class TestExports:
    def test_workbook_and_pdf_from_the_same_result(self, h_funded):
        from openpyxl import load_workbook
        from src.output.us_procurement_exports import comparison_pdf, comparison_workbook
        pos = [up.ExistingPosition("Unbundled RECs", 150, 2030, 2040, up.ALL_US, up.UNCONFIRMED)]
        r = _run(h_funded, up.synthetic_demo_bids(1922.462), pos)
        wb = load_workbook(BytesIO(comparison_workbook(r)))
        ws = wb["Summary"]
        cells = {ws.cell(i, 1).value: ws.cell(i, 2).value for i in range(1, ws.max_row + 1)}
        assert cells["Decarb scenario ID"] == h_funded["scenario_id"]
        assert cells["Demand source"] == f"Decarb scenario {h_funded['scenario_id']}"
        assert (cells["Forecast year"], cells["Market evaluated (eGRID subregion)"], cells["Units"]) == (2035, "RFCE", "MWh/yr")
        assert cells["Buyer demand used in this comparison"] == pytest.approx(1922.462)
        assert cells["Remaining demand to procure"].startswith("=MAX(")
        assert "UNCONFIRMED" in cells["Existing procurement assumption"]
        assert "SYNTHETIC" in ws["A2"].value
        hdr = next(i for i in range(1, ws.max_row + 1) if ws.cell(i, 1).value == "Bid")
        row = [ws.cell(hdr + 1, c).value for c in range(1, 12)]
        assert row[6] == pytest.approx(1730.2) and row[7].startswith("=IF(") and row[8].startswith("=G")
        we = wb["Existing procurement"]
        assert we["D2"].value == 150 and we["J2"].value.startswith("=IF(AND(") and we["J21"].value.startswith("=IF(AND(")
        assert "Hourly matching not assessed" in [c.value for c in wb["Hourly matching"]["B"]]
        pdf = comparison_pdf(r)
        assert pdf[:5] == b"%PDF-" and len(pdf) > 10_000

    @pytest.mark.parametrize("positions", [[], [up.ExistingPosition("Unbundled RECs", 150, 2030, 2040, up.ALL_US,
                                                                     up.UNCONFIRMED)]])
    def test_formulas_carry_initial_values_matching_the_app(self, h_funded, positions):
        """Before any recalculation, the workbook's formula cells already show the app's figures."""
        from openpyxl import load_workbook
        from src.output.us_procurement_exports import comparison_workbook
        r = _run(h_funded, up.synthetic_demo_bids(1922.462), positions)
        s = r["comparison"]["procurement_summary"]
        data = comparison_workbook(r)
        f_ws = load_workbook(BytesIO(data))["Summary"]
        ws = load_workbook(BytesIO(data), data_only=True)["Summary"]
        cells = {ws.cell(i, 1).value: (ws.cell(i, 2).value, f_ws.cell(i, 2).value) for i in range(1, ws.max_row + 1)}
        rem, rem_f = cells["Remaining demand to procure"]
        assert rem_f.startswith("=MAX(")                                     # still a live formula
        assert round(rem, 1) == s["remaining_volume_to_procure_mwh"]
        assert cells["Existing procurement applicable to the forecast year and market"][0] == \
            pytest.approx(s["existing_procurement"]["applicable_mwh"])
        hdr = next(i for i in range(1, ws.max_row + 1) if ws.cell(i, 1).value == "Bid")
        assert hdr < next(i for i in range(1, ws.max_row + 1) if ws.cell(i, 1).value == "Decarb scenario ID")
        for k, fit in enumerate(s["bid_fit"], 1):
            row = [ws.cell(hdr + k, c).value for c in range(1, 12)]
            assert row[0] == fit["bid"]
            assert round(100 * row[7], 1) == fit["coverage_of_remaining_pct"]
            assert round(row[8], 1) == fit["surplus_shortfall_mwh_yr"]
            assert row[9] == fit["fit"]
            assert f_ws.cell(hdr + k, 8).value.startswith("=IF(")
        we = load_workbook(BytesIO(data), data_only=True)["Existing procurement"]
        if positions:
            assert we["J2"].value == "Yes"
        assert we["J21"].value == "No"

    def test_zero_remaining_caches_undefined_coverage(self, h_funded):
        from openpyxl import load_workbook
        from src.output.us_procurement_exports import comparison_workbook
        pos = [up.ExistingPosition("Physical or sleeved PPA", 5000, 2030, 2040, up.ALL_US, up.CONFIRMED)]
        r = _run(h_funded, up.synthetic_demo_bids(1922.462), pos)
        ws = load_workbook(BytesIO(comparison_workbook(r)), data_only=True)["Summary"]
        hdr = next(i for i in range(1, ws.max_row + 1) if ws.cell(i, 1).value == "Bid")
        assert ws.cell(hdr + 1, 8).value == "undefined" and ws.cell(hdr + 1, 10).value == "surplus"
        assert ws.cell(hdr + 1, 9).value == pytest.approx(1730.2)


# ── The page ─────────────────────────────────────────────────────────

def _to_procurement(at, view_button="btn_proc_funded"):
    at.switch_page("views/decarb_roadmap.py").run()
    at.session_state["step"] = 0
    at.run()
    at.button(key="btn_next_1").click().run()
    at.radio(key="us_budget_mode").set_value("set").run()
    at.number_input(key="us_capital_budget").set_value(250_000.0).run()
    at.button(key="btn_analyze").click().run()
    at.session_state["step"] = 3
    at.run()
    at.button(key=view_button).click().run()
    assert not at.exception, at.exception
    at.switch_page(PPA).run()
    assert not at.exception, at.exception
    return at


@pytest.fixture(scope="module")
def ppa_app():
    return _to_procurement(_app())


class TestPage:
    def test_us_handoff_opens_us_buyer_comparison(self, ppa_app):
        at = ppa_app
        h = at.session_state[ph.HANDOFF_KEY]
        assert at.session_state["ppa_tab"] == TAB_USB
        assert at.radio(key="ppa_us_buyer_src").value == "imported"
        info = next(i.value for i in at.info if "Imported buyer demand" in i.value)
        assert h["scenario_id"] in info and "1,922.462 MWh/yr" in info and "1,922,462 kWh/yr" in info
        assert "RFCE" in info and "forecast year 2035" in info and "Philadelphia 19103" in info
        assert "funded package" in info and "annual" in info
        # (the focus script ran in the switch_page run; see the market-choice test and the browser walkthrough)
        assert at.session_state.get("_ppa_focus_us") is None
        assert [t.label for t in at.tabs[:4]] == [TAB_US, "📋 US batch / RFP comparison", TAB_USB, TAB_DE]

    def test_compare_then_import_a_second_scenario(self, ppa_app):
        at = ppa_app
        h1 = at.session_state[ph.HANDOFF_KEY]
        at.button(key="ppa_btn_us_synth").click().run()
        assert at.session_state["ppa_usb1_synthetic"] and at.number_input(key="ppa_usb1_gen").value == 1730.2
        at.button(key="ppa_btn_us").click().run()
        assert not at.exception, at.exception
        r1 = at.session_state["ppa_us_result"]["comparison"]
        assert r1["source_scenario"]["scenario_id"] == h1["scenario_id"]
        f1 = r1["procurement_summary"]["bid_fit"]
        assert f1[0]["coverage_label"] == "90.0%"

        at.button(key=next(b.key for b in at.button if b.key == "ppa_btn_clear_import")).click().run()
        at.switch_page("views/decarb_roadmap.py").run()
        at.session_state["step"] = 3
        at.run()
        at.button(key="btn_proc_full").click().run()
        at.switch_page(PPA).run()
        assert not at.exception, at.exception
        h2 = at.session_state[ph.HANDOFF_KEY]
        assert h2["scenario_id"] != h1["scenario_id"] and at.session_state.get("ppa_us_result") is None
        assert at.number_input(key="ppa_usb1_gen").value == 1730.2         # bids kept as entered
        at.button(key="ppa_btn_us").click().run()
        r2 = at.session_state["ppa_us_result"]["comparison"]
        f2 = r2["procurement_summary"]["bid_fit"]
        assert r2["source_scenario"]["scenario_id"] == h2["scenario_id"]
        assert [f["contracted_mwh_yr"] for f in f2] == [f["contracted_mwh_yr"] for f in f1]
        assert f2[0]["coverage_of_remaining_pct"] != f1[0]["coverage_of_remaining_pct"]
        assert f2[0]["surplus_shortfall_mwh_yr"] != f1[0]["surplus_shortfall_mwh_yr"]

    def test_standalone_manual_entry_and_existing_positions(self):
        at = _app()
        at.switch_page(PPA).run()
        assert at.session_state["ppa_tab"] == TAB_US                       # standalone default unchanged
        assert at.session_state.get(ph.HANDOFF_KEY) is None
        at.number_input(key="ppa_us_man_mwh").set_value(800.0).run()
        at.number_input(key="ppa_us_ex_mwh").set_value(200.0).run()
        at.button(key="ppa_btn_us_ex_add").click().run()
        assert len(at.session_state["ppa_us_existing"]) == 1
        assert any("UNCONFIRMED" in w.value for w in at.warning)
        at.button(key="ppa_btn_us_synth").click().run()
        at.button(key="ppa_btn_us").click().run()
        assert not at.exception, at.exception
        s = at.session_state["ppa_us_result"]["comparison"]["procurement_summary"]
        assert s["demand_source"] == "manual entry" and s["remaining_volume_to_procure_mwh"] == 600
        assert s["bid_fit"][0]["contracted_mwh_yr"] == pytest.approx(540.0)

    def test_multi_market_us_portfolio_asks_for_a_market(self, h_funded):
        h = copy.deepcopy(h_funded)
        tx = copy.deepcopy(h["sites"][0])
        tx.update(building="Austin Office", grid_region="ERCT", net_grid_demand_kwh=500_000)
        h["sites"].append(tx)
        h["scenario_id"] = "DS-USMIX01"
        at = _app()
        at.session_state[ph.HANDOFF_KEY] = h
        at.switch_page(PPA).run()
        r = at.radio(key="ppa_imp_market_widget")
        assert r.value is None and [o.split(" — ")[0] for o in r.options[:2]] == ["RFCE", "ERCT"]
        assert "1,922.462 MWh/yr" in r.options[0] and r.options[2].startswith("US buyer comparison — enter")
        assert at.session_state["ppa_us_buyer_src"] == "manual"
        r.set_value("us:ERCT").run()
        assert not at.exception, at.exception
        assert at.session_state["ppa_tab"] == TAB_USB
        info = next(i.value for i in at.info if "Imported buyer demand" in i.value)
        assert "500.000 MWh/yr" in info and "market ERCT" in info
        assert any(app_nav_ui.FOCUS_MARKER in e.proto.body and 'data-ppa-heading=\\"us\\"' in e.proto.body
                   for e in at.get("html"))
