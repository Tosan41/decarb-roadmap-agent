"""German buyer comparison: entered offers vs illustrative bids, volume fit against the
remaining requirement, gaps and the decisions they affect, and the Excel / PDF exports."""

import io
from dataclasses import replace

import pytest
from openpyxl import load_workbook

from src import de_procurement as dp
from src import impact_ppa_ui as ui
from src.output.de_procurement_exports import comparison_pdf, comparison_workbook

YEAR = 2035
DEMAND = 39.794


def _offers(a_mwh=36.0, b_mwh=44.0):
    a, b = dp.fictional_offers(YEAR)
    return [replace(a, contracted_mwh=a_mwh), replace(b, contracted_mwh=b_mwh)]


def _run(offers=None, buyer=None, positions=(), **kw):
    buyer = buyer or dp.manual_buyer("Test buyer", "Munich", DEMAND)
    return dp.run_de_comparison(buyer, dp.MODE_OFFERS, YEAR, dp.existing(list(positions), YEAR),
                                offers=offers or _offers(), **kw)


def _summary_cells(xlsx: bytes) -> dict:
    ws = load_workbook(io.BytesIO(xlsx), data_only=True)["Summary"]
    return {ws.cell(r, 1).value: (ws.cell(r, 2).value, ws.cell(r, 3).value)
            for r in range(4, ws.max_row + 1) if ws.cell(r, 1).value}


def _fit(r):
    return {f["bid"]: f for f in r["comparison"]["procurement_summary"]["bid_fit"]}


class TestVolumeFit:
    def test_surplus_turns_into_shortfall_when_the_volume_changes(self):
        before = _fit(_run(_offers(b_mwh=44.0)))
        after = _fit(_run(_offers(b_mwh=30.0)))
        b = dp.fictional_offers(YEAR)[1].name
        assert before[b]["fit"] == "surplus" and before[b]["surplus_shortfall_mwh_yr"] == pytest.approx(4.2, abs=0.05)
        assert after[b]["fit"] == "shortfall" and after[b]["surplus_shortfall_mwh_yr"] == pytest.approx(-9.8, abs=0.05)

    def test_entered_volumes_are_never_rescaled(self):
        a, b = _offers()
        r = _run([replace(a, contracted_mwh=90_000.0, project_output_mwh=150_000.0),
                  replace(b, contracted_mwh=95_000.0)])
        s = r["comparison"]["procurement_summary"]
        assert s["bid_sizing"]["mode"] == "as_entered"
        assert [f["contracted_exact"] for f in s["bid_fit"]] == [90_000.0, 95_000.0]
        assert all(f["oversized"] for f in s["bid_fit"])

    def test_demo_scaling_only_in_illustrative_mode(self):
        buyer = dp.manual_buyer("Test buyer", "Munich", DEMAND)
        r = dp.run_de_comparison(buyer, dp.MODE_DEMO, YEAR, dp.existing([], YEAR), sizing=ui.SIZING_AUTO)
        s = r["comparison"]["procurement_summary"]
        assert s["bid_sizing"]["mode"] == "scaled" and s["demo"] and dp.DEMO_LABEL in s["bid_sizing"]["note"]

    def test_offer_outside_its_delivery_window_counts_zero(self):
        a, b = _offers()
        late = replace(a, delivery_start_year=YEAR + 1)
        f = _fit(_run([late, b]))[late.name]
        assert f["delivers_in_forecast_year"] == "no" and f["volume_in_forecast_year_mwh"] == 0
        assert f["fit"] == "shortfall"

    def test_existing_positions_reduce_the_remaining_requirement(self):
        pos = [{"kind": "Unbundled Guarantees of Origin (HKN)", "mwh_per_yr": 5.0, "start_year": 2030,
                "end_year": 2040, "market": "All EU (AIB Guarantee of Origin market)", "status": "Confirmed"},
               {"kind": "Physical or sleeved PPA", "mwh_per_yr": 7.0, "start_year": 2030, "end_year": 2040,
                "market": "AT", "status": "Confirmed"}]
        s = _run(positions=pos)["comparison"]["procurement_summary"]
        assert s["existing_procurement"]["applicable_mwh"] == 5.0           # the AT position does not apply
        assert s["remaining_volume_to_procure_mwh_exact"] == pytest.approx(DEMAND - 5.0)


class TestNotAssessed:
    def test_missing_price_is_not_assessed_with_its_decision(self):
        s = _run()["comparison"]["procurement_summary"]
        b = dp.fictional_offers(YEAR)[1].name                              # offer B carries no price
        assert s["commercial_terms"][b]["status"] == dp.NOT_ASSESSED
        g = next(g for g in s["decision_gaps"] if g["bid"] == b and g["area"] == "Commercial terms")
        assert g["status"] == dp.NOT_ASSESSED and "budget" in g["decision_affected"]

    def test_hourly_not_assessed_without_hourly_data(self):
        s = _run()["comparison"]["procurement_summary"]
        assert all(not h["assessed"] for h in s["hourly_matching"].values())

    def test_fleet_proxy_is_labelled_wherever_used(self):
        buyer = dp.manual_buyer("Test buyer", "Munich", DEMAND, ui.IMPORT_OFFICE)
        r = _run(buyer=buyer)
        s = r["comparison"]["procurement_summary"]
        a = dp.fictional_offers(YEAR)[0].name                              # offer A uses the SMARD proxy
        assert s["hourly_matching"][a]["assessed"] and "FLEET PROXY" in s["hourly_matching"][a]["label"]
        assert any(g["bid"] == a and g["status"] == dp.PROXY for g in s["decision_gaps"])
        wb = load_workbook(io.BytesIO(comparison_workbook(r)), data_only=True)
        assert any("PROXY" in str(c.value) for row in wb["Hourly matching"].iter_rows() for c in row)

    def test_a_fleet_proxy_alone_is_not_a_co_benefit_score(self):
        r = _run()                                                         # A: fleet proxy, no ratings supplied
        a = r["comparison"]["bids"][0]["cobenefits"]["assessment"]
        assert a["composite_score"] is None and a["dimensions"]["grid_reliability"]["fleet_proxy"]
        s = r["comparison"]["procurement_summary"]
        assert all(g["status"] == dp.NOT_ASSESSED for g in s["decision_gaps"] if g["area"] == "Co-benefits")
        # with ratings supplied the composite is scored, and says it includes a proxy
        a_, b_ = _offers()
        r = _run([replace(a_, cobenefit_ratings={"public_health": 60.0}), b_])
        assert r["comparison"]["bids"][0]["cobenefits"]["assessment"]["composite_score"] is not None
        ws = load_workbook(io.BytesIO(comparison_workbook(r)), data_only=True)["Summary"]
        assert any("FLEET PROXY" in str(c.value) and "/ 100" in str(c.value) for row in ws.iter_rows() for c in row)

    def test_missing_evidence_is_reported_per_criterion(self):
        s = _run()["comparison"]["procurement_summary"]
        b = dp.fictional_offers(YEAR)[1].name
        areas = {(g["area"], g["status"]) for g in s["decision_gaps"] if g["bid"] == b}
        assert ("Scope 2 evidence (adopted 2015)", dp.EVIDENCE_MISSING) in areas
        assert ("Additionality", dp.EVIDENCE_MISSING) in areas
        assert ("Co-benefits", dp.NOT_ASSESSED) in areas


class TestValidation:
    def test_contracted_above_project_output_is_refused(self):
        a, b = _offers()
        with pytest.raises(ValueError, match="exceeds the project's stated output"):
            _run([replace(a, contracted_mwh=60.0, project_output_mwh=48.0), b])

    def test_offers_need_different_names(self):
        a, b = _offers()
        with pytest.raises(ValueError, match="different names"):
            _run([a, replace(b, name=a.name)])

    def test_price_needs_a_basis(self):
        a, b = _offers()
        with pytest.raises(ValueError, match="price basis"):
            _run([replace(a, price_basis=""), b])


class TestImportedScenario:
    def _handoff(self):
        from src import procurement_handoff as ph
        from tests.test_procurement_handoff import de_run
        return ph.build_handoff(de_run(50_000), ph.FUNDED)

    def test_override_keeps_the_original_and_the_value_used(self):
        h = self._handoff()
        imported = sum(s["net_grid_demand_kwh"] for s in ui.de_lu_sites(h)) / 1000
        buyer = ui.imported_buyer(h, imported + 5, "München 80331", "DE-LU", "Bayern")
        r = _run(buyer=buyer, source=ui.source_scenario(h, buyer, ui.IMPORT_ANNUAL))
        s = r["comparison"]["procurement_summary"]
        assert s["demand_overridden"] and s["original_demand_mwh"] == pytest.approx(imported, abs=0.0005)
        assert s["buyer_demand_exact_mwh"] == pytest.approx(imported + 5)
        assert h["scenario_id"] in r["title"] and s["forecast_year"] == YEAR and s["market"] == "DE-LU"


class TestExports:
    def test_workbook_saved_values_match_the_result(self):
        r = _run(_offers(b_mwh=30.0))
        s = r["comparison"]["procurement_summary"]
        x = comparison_workbook(r)
        wb = load_workbook(io.BytesIO(x), data_only=True)
        assert wb["Summary"]["A3"].value == s["decision_at_hand"]
        cells = _summary_cells(x)
        assert cells["Forecast year"][0] == YEAR
        assert cells["Remaining volume to procure (confirmed basis)"][0] == pytest.approx(s["remaining_volume_to_procure_mwh_exact"])
        assert cells["Annual volume fit"] == tuple(f["fit"] for f in s["bid_fit"])
        assert cells["Indicative annual value, forecast year (€/yr; before fees)"][1] == "not assessed — price not supplied"
        assert cells["Illustrative / fictional values?"][0].startswith("YES")
        ws = load_workbook(io.BytesIO(x))["Summary"]
        assert str(ws["A3"].value).startswith("=")                       # live, with a saved value
        assert wb.sheetnames[:2] == ["Summary", "Gaps & follow-ups"]

    def test_source_sheet_keeps_the_numeric_year_left_aligned(self):
        ws = load_workbook(io.BytesIO(comparison_workbook(_run())))["Source & assumptions"]
        row = next(r for r in range(1, ws.max_row + 1) if ws.cell(r, 1).value == "Forecast year")
        assert ws.cell(row, 2).value == YEAR and ws.cell(row, 2).alignment.horizontal == "left"

    def test_demo_label_is_on_every_printed_sheet(self):
        wb = load_workbook(io.BytesIO(comparison_workbook(_run())))
        assert all(ws.oddHeader.center.text == dp.DEMO_LABEL for ws in wb.worksheets)
        real = [replace(o, demo=False) for o in _offers()]
        wb = load_workbook(io.BytesIO(comparison_workbook(_run(real))))
        assert not any(ws.oddHeader.center.text for ws in wb.worksheets)

    def test_pdf_is_written(self):
        pdf = comparison_pdf(_run())
        assert pdf[:4] == b"%PDF" and len(pdf) > 5_000


class TestPage:
    @pytest.fixture
    def app(self):
        pytest.importorskip("streamlit")
        from pathlib import Path

        from streamlit.testing.v1 import AppTest
        at = AppTest.from_file(str(Path(__file__).resolve().parents[1] / "app_decarb.py"), default_timeout=300)
        at.run()
        at.switch_page("views/impact_ppa.py").run()
        assert not at.exception
        return at

    def test_two_entered_offers_run_and_export(self, app):
        assert app.radio(key="ppa_de_mode").value == dp.MODE_OFFERS          # entering offers is the default
        app.number_input(key="ppa_de_mwh").set_value(DEMAND).run()
        app.button(key="ppa_btn_de_fictional").click().run()
        assert app.text_input(key="ppa_deo1_name").value.startswith("Fictional")
        app.button(key="ppa_btn_de").click().run()
        assert not app.exception and not app.error, [e.value for e in app.error]
        (r,) = app.session_state["ppa_de_results"].values()
        s = r["comparison"]["procurement_summary"]
        assert s["mode"] == dp.MODE_OFFERS and s["bid_sizing"]["mode"] == "as_entered"
        assert any(dp.DEMO_LABEL in m.value for m in app.markdown)
        assert any(s["decision_at_hand"] in i.value for i in app.info)
        assert len(app.get("download_button")) >= 5                       # Excel, PDF, Markdown, JSON, CSV
        # change offer B's volume: surplus becomes a shortfall on the next run
        app.number_input(key="ppa_deo2_mwh").set_value(30.0).run()
        assert any("inputs changed" in w.value for w in app.warning)
        app.button(key="ppa_btn_de").click().run()
        assert not any("inputs changed" in w.value for w in app.warning)
        (r2,) = app.session_state["ppa_de_results"].values()
        assert [f["fit"] for f in r2["comparison"]["procurement_summary"]["bid_fit"]] == ["shortfall", "shortfall"]
