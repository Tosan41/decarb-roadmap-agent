"""The Veridis workspace: home screen, context bar, comparison → buyer workflow, one demand
chain on screen and in the exports, and reopening saved bid results in a fresh session."""
import copy
import io
import re
from pathlib import Path

import pytest
from openpyxl import load_workbook

from src import decision_record as dr
from src import procurement_handoff as ph

ROOT = Path(__file__).resolve().parents[1]
HOME, ROADMAP, SAVED, PPA = ("views/home.py", "views/decarb_roadmap.py", "views/saved_scenarios.py",
                             "views/impact_ppa.py")
MARKETS = {   # example → buyer comparison, market, funded forecast (MWh/yr)
    "munich": {"kind": "de", "fill": "ppa_btn_de_fictional", "market": "DE-LU (bidding zone)", "forecast": 39.794,
               "route": "German buyer comparison"},
    "philadelphia": {"kind": "us", "fill": "ppa_btn_us_synth", "market": "RFCE (eGRID subregion)",
                     "forecast": 1922.462, "route": "US buyer comparison"},
}


def _app():
    pytest.importorskip("streamlit")
    from streamlit.testing.v1 import AppTest
    at = AppTest.from_file(str(ROOT / "app_decarb.py"), default_timeout=300)
    at.run()
    _ok(at)
    return at


def _ok(at):
    assert not at.exception, [e.value for e in at.exception]
    assert not at.error, [e.value for e in at.error]


def _go(at, key, page):
    """Click a button that opens another page, then point AppTest at it, as a browser would be."""
    at.button(key=key).click().run()
    _ok(at)
    at.switch_page(page).run()
    _ok(at)


def _bar(at) -> str:
    body = next(e.proto.body for e in at.get("html") if 'class="vrd-ctx"' in e.proto.body)
    return re.sub(r"\s+", " ", re.sub(r"<[^>]+>", " ", body.split("</style>")[1]))


def _metric(at, start) -> list[str]:
    return [m.value for m in at.metric if m.label.startswith(start)]


def _results(at, kind) -> dict:
    return at.session_state["ppa_de_results"] if kind == "de" else {"us": at.session_state["ppa_us_result"]}


def _files(at, kind) -> tuple:
    return next(iter(at.session_state["ppa_de_files"].values())) if kind == "de" else at.session_state["ppa_us_files"]


def _to_comparison(at, name, existing=10.0, status="Confirmed"):
    """Example → compare → funded variant in procurement → existing position → run."""
    m = MARKETS[name]
    _go(at, f"home_ex_{name}", SAVED)
    _go(at, "saved_open_a", PPA)
    k = m["kind"]
    at.number_input(key=f"ppa_{k}_ex_mwh").set_value(existing).run()
    at.radio(key=f"ppa_{k}_ex_status").set_value(status).run()
    at.button(key=f"ppa_btn_{k}_ex_add").click().run()
    at.button(key=m["fill"]).click().run()
    at.button(key=f"ppa_btn_{k}").click().run()
    _ok(at)
    return m


class TestHome:
    def test_is_the_default_page_and_keeps_direct_links(self):
        at = _app()
        assert at.title[0].value.endswith("Veridis") and "No scenario yet." in _bar(at)
        router = (ROOT / "app_decarb.py").read_text()
        assert 'url_path="roadmap"' in router and 'url_path="re-procurement"' in router
        for page in (ROADMAP, SAVED, PPA):
            at.switch_page(page).run()
            _ok(at)

    def test_start_opens_the_chosen_market_with_a_clean_form(self):
        at = _app()
        at.button(key="home_ex_munich").click().run()
        at.switch_page(HOME).run()
        assert "home_continue" in [b.key for b in at.button]
        _go(at, "home_new_de", ROADMAP)
        S = at.session_state
        assert S["step"] == 0 and S["roadmap"] is None and S["locale"] == "Europe"
        assert S["de_budget_mode"] == "none" and S["de_capital_budget"] is None
        assert len(S["saved_scenarios"]) == 2                        # saved work is untouched

    def test_replacing_an_unsaved_roadmap_is_announced(self):
        at = _app()
        at.switch_page(ROADMAP).run()
        at.session_state["step"] = 1
        at.run()
        at.button(key="btn_analyze").click().run()
        at.switch_page(HOME).run()
        assert any("not saved" in w.value for w in at.warning)

    def test_example_twice_adds_no_duplicates(self):
        at = _app()
        at.button(key="home_ex_munich").click().run()
        at.switch_page(HOME).run()
        at.button(key="home_ex_munich").click().run()
        _ok(at)
        assert len(at.session_state["saved_scenarios"]) == 2


@pytest.mark.parametrize("name", list(MARKETS))
class TestWalkthrough:
    def test_forecast_to_export_and_back(self, name):
        at = _app()
        m = _to_comparison(at, name)
        k, forecast, left = m["kind"], m["forecast"], round(m["forecast"] - 10, 3)
        text = {v: f"{v:,.3f}" for v in (forecast, left)}

        # on screen: once from the form, once from the result
        assert _metric(at, "Original forecast, 2035 (MWh/yr)") == [text[forecast]] * 2
        assert text[left] in _metric(at, "Remaining volume to procure (confirmed basis), 2035 (MWh/yr)")
        assert _metric(at, "Confirmed existing procurement (deducted), 2035").count("10.000") == 2

        # Excel and PDF
        xlsx, pdf = _files(at, k)
        ws = load_workbook(io.BytesIO(xlsx), data_only=True)["Summary"]
        cells = {ws.cell(r, 1).value: ws.cell(r, 2).value for r in range(1, ws.max_row + 1)}
        assert cells["Forecast grid imports after on-site generation, 2035 (original forecast)"] == pytest.approx(forecast)
        assert cells["Demand used in this comparison"] == pytest.approx(forecast)
        assert cells["Confirmed existing procurement (deducted)"] == pytest.approx(10)
        assert cells["Remaining volume to procure (confirmed basis)"] == pytest.approx(left)
        assert f"for {text[left]} MWh/yr" in ws["A3"].value
        assert pdf[:4] == b"%PDF"

        # save, then reopen the file in a fresh session from the home screen
        at.button(key=f"ppa_btn_{k}_save").click().run()
        _ok(at)
        lib = at.session_state["saved_scenarios"]
        funded = next(r for r in lib.values() if r["view"] == dr.FUNDED)
        (c,) = funded["comparisons"]
        assert c["demand"]["imported_mwh"] == pytest.approx(forecast)
        assert c["demand"]["remaining_mwh"] == pytest.approx(left) and c["demand"]["units"] == "MWh/yr"
        results, record = copy.deepcopy(_results(at, k)), dr.dump(lib.values()).encode()

        at = _app()
        recs, warn = dr.load(record)
        assert not warn
        at.session_state["saved_scenarios"] = {}
        dr.merge(at.session_state["saved_scenarios"], recs)
        at.switch_page(HOME).run()
        _go(at, f"home_cmp_{funded['record_id']}_{c['comparison_id']}", PPA)
        assert _results(at, k) == dr._plain(results)
        assert text[left] in _metric(at, "Remaining volume to procure (confirmed basis), 2035 (MWh/yr)")
        assert _metric(at, "Original forecast, 2035 (MWh/yr)") == [text[forecast]] * 2
        assert not any("Not current" in w.value for w in at.warning)

    def test_context_bar_is_the_same_on_every_page(self, name):
        at = _app()
        m = MARKETS[name]
        _go(at, f"home_ex_{name}", SAVED)
        assert m["route"] in at.button(key="saved_open_a").label
        bars = []
        for page in (SAVED, ROADMAP, PPA, HOME):
            at.switch_page(page).run()
            _ok(at)
            bars.append(_bar(at))
        assert len(set(bars)) == 1, bars
        h = at.session_state[ph.HANDOFF_KEY]
        for want in ("FICTIONAL EXAMPLE", m["market"], h["scenario_id"], "Funded package", "2035", ph.handoff_title(h)):
            assert want in bars[0]
        # the other variant, chosen from the comparison
        at.switch_page(SAVED).run()
        _go(at, "saved_open_b", PPA)
        assert "Full roadmap" in _bar(at) and at.session_state[ph.HANDOFF_KEY]["scenario_view"] == ph.FULL

    def test_override_keeps_the_original_forecast(self, name):
        at = _app()
        m = MARKETS[name]
        _go(at, f"home_ex_{name}", SAVED)
        _go(at, "saved_open_a", PPA)
        k = m["kind"]
        at.number_input(key=f"ppa_{k}_imp_mwh").set_value(50.0).run()
        at.button(key=m["fill"]).click().run()
        at.button(key=f"ppa_btn_{k}").click().run()
        _ok(at)
        assert _metric(at, "Original forecast, 2035") == [f"{m['forecast']:,.3f}"] * 2
        assert _metric(at, "Demand used, 2035").count("50.000") == 2
        ws = load_workbook(io.BytesIO(_files(at, k)[0]), data_only=True)["Summary"]
        cells = {ws.cell(r, 1).value: ws.cell(r, 2).value for r in range(1, ws.max_row + 1)}
        assert cells["Demand override"] == f"Overridden: original {m['forecast']:,.3f} MWh/yr"
        assert cells["Remaining volume to procure (confirmed basis)"] == pytest.approx(50)


class TestResume:
    def test_result_status_follows_the_selected_revision(self):
        at = _app()
        _to_comparison(at, "munich")
        at.button(key="ppa_btn_de_save").click().run()
        lib = at.session_state["saved_scenarios"]
        funded, full = lib.values()
        c = funded["comparisons"][0]
        again = dr.recalculate(funded, lib)
        assert again["example"] and again["revision"] == 2
        assert [dr.comparison_status(c, funded, s)[0] for s in (funded, again, full, None)] == [
            "current", "revision", "other", "other"]
        assert dr.comparison_status(c, full, full)[0] == "mismatch"
        lib[again["record_id"]] = again
        at.switch_page(HOME).run()
        assert any("Belongs to the selected scenario" in x.value for x in at.markdown)
        at.selectbox(key="home_pick").set_value(again["record_id"]).run()
        _ok(at)
        assert "rev. 2" in _bar(at)
        assert any("Belongs to revision 1 of this scenario" in x.value for x in at.markdown)

    def test_saving_names_the_selected_scenario_and_keeps_its_comparison(self):
        at = _app()
        at.switch_page(ROADMAP).run()
        at.session_state["step"] = 1
        at.run()
        at.radio(key="us_budget_mode").set_value("set").run()
        at.button(key="btn_analyze").click().run()
        at.session_state["step"] = 3
        at.run()
        assert "Not saved" in _bar(at)
        _go(at, "btn_proc_funded", PPA)
        at.button(key="ppa_btn_us_synth").click().run()
        at.button(key="ppa_btn_us").click().run()
        at.switch_page(ROADMAP).run()
        at.text_input(key="save4_name").set_value("HQ funded")
        at.button(key="save4_btn").click().run()
        _ok(at)
        assert "HQ funded" in _bar(at)
        at.switch_page(PPA).run()
        assert "HQ funded" in _bar(at) and at.session_state["ppa_us_result"]
        assert not any("Earlier comparison" in w.value or "Not current" in w.value for w in at.warning)

    def test_results_saved_before_the_demand_fields_still_open(self):
        """A record from the previous version has no remaining volume or US override input."""
        at = _app()
        _to_comparison(at, "philadelphia", existing=10.0)
        at.button(key="ppa_btn_us_save").click().run()
        rec = next(iter(at.session_state["saved_scenarios"].values()))
        old = copy.deepcopy(rec)
        c = old["comparisons"][0]
        for k in ("existing_mwh", "remaining_mwh", "units"):
            del c["demand"][k]
        del c["form"]["ppa_us_imp_mwh"]
        s = c["results"]["us"]["comparison"]["procurement_summary"]
        for k in ("original_demand_mwh", "original_demand_label", "demand_overridden", "remaining_volume_to_procure_mwh_exact"):
            del s[k]
        c["hash"] = dr._sha({k: v for k, v in c.items() if k != "hash"})
        recs, warn = dr.load(dr.dump([old]).encode())
        assert not warn
        at = _app()
        at.session_state["saved_scenarios"] = {old["record_id"]: recs[0]}
        at.switch_page(HOME).run()
        _go(at, f"home_cmp_{old['record_id']}_{c['comparison_id']}", PPA)
        assert "1,912.462" in _metric(at, "Remaining volume to procure (confirmed basis), 2035 (MWh/yr)")
        assert _metric(at, "Demand used, 2035 (MWh/yr)")[0] == "1,922.462"


def test_buyer_route_and_market_text():
    def h(workflow, *regions):
        return {"workflow": workflow, "sites": [{"grid_region": r} for r in regions]}
    assert ph.buyer_route(h("europe", "DE-LU", "DE-LU")) == "de" and ph.buyer_route(h("us", "RFCE")) == "us"
    for mixed in (h("europe", "DE-LU", "AT"), h("europe", None), h("us", "RFCE", "ERCT"), h("us", None)):
        assert ph.buyer_route(mixed) is None
    assert ph.market_text(h("us", "RFCE", "ERCT")) == "ERCT, RFCE (eGRID subregions)"
