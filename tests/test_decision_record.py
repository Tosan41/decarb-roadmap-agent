"""Saved scenarios: frozen when saved, reopened unchanged, compared honestly."""
import copy
import json
from dataclasses import replace
from datetime import date
from pathlib import Path

import pytest

from src import de_procurement as dp, decision_record as dr, impact_ppa_ui as ui
from src.de.pipeline import run_german_analysis
from src.orchestrator import run_decarb_analysis
from tests.test_de_locale import munich, portfolio
from tests.test_us_credits import OK, FederalSolarInputs
from tests.test_us_credits import run as run_us

ROOT = Path(__file__).resolve().parents[1]
AS_OF = date(2026, 12, 10)
WEIGHTS = dict.fromkeys(("public_health", "economic_development", "ecosystem_services",
                         "community_benefits", "grid_reliability"), 0.2)


def _de(**kw):
    b = {k: kw.pop(k) for k in list(kw) if k in ("heating_fuel_kwh", "gas_input_basis", "electricity_rate")}
    p = replace(portfolio(munich(**b), capital_budget=50_000), **kw)
    return run_german_analysis(p, as_of=AS_OF)


@pytest.fixture(scope="module")
def rm():
    return _de()


@pytest.fixture(scope="module")
def pair(rm):
    return dr.make_scenario(rm, dr.FUNDED, "Funded"), dr.make_scenario(rm, dr.FULL, "Full")


def _comparison(rec, offers=None):
    h = dr.active_handoff(rec)
    mwh = h["totals"]["net_grid_demand_kwh"] / 1000
    b = ui.imported_buyer(h, mwh, "München", ui.BIDDING_ZONE_DE, "", ui.IMPORT_ANNUAL)
    r = dp.run_de_comparison(b, dp.MODE_OFFERS, 2035, dp.existing([], 2035, dp.MARKET),
                             offers=offers or dp.fictional_offers(2035), source=ui.source_scenario(h, b, ui.IMPORT_ANNUAL),
                             rule="de_lu_zonal", weights=WEIGHTS, client_profile="Custom", carbon_value=300.0,
                             marginal_ef=None)
    return dr.make_comparison(rec, "de", {"s": r}, {"ppa_de_rule": "de_lu_zonal"}, {"weights": WEIGHTS}, [], "Prefer A")


# ── the record ───────────────────────────────────────────────────────

@pytest.mark.parametrize("make", [
    lambda: _de(heating_fuel_kwh=90_300, gas_input_basis="net"),          # a converted input must not convert twice
    lambda: run_us(FederalSolarInputs(**OK)),
], ids=["munich-net-gas", "philadelphia-solar"])
def test_file_round_trip_and_recalculation(make):
    rm = make()
    recs = [dr.make_scenario(rm, v, v, {"de_area": 5, "fed_start": dr.encode(date(2026, 1, 2))})
            for v in (dr.FUNDED, dr.FULL)]
    back, warn = dr.load(dr.dump(recs).encode())
    assert back == recs and warn == []
    again = run_decarb_analysis(dr.portfolio_of(back[0]), as_of=AS_OF)
    assert dr.fingerprint(again.portfolio) == dr.fingerprint(rm.portfolio)
    new = dr.make_scenario(again, dr.FUNDED, "x")
    for k in ("scenario_id", "results", "measures", "assumptions", "handoff"):
        assert new[k] == back[0][k]


def test_assumptions_that_matter_are_saved(pair):
    text = json.dumps(pair[0]["assumptions"], ensure_ascii=False)
    for s in ("0.18139464", "gross (billed", "heating fuel €0.085", "Discount rate"):
        assert s in text
    assert set(pair[0]["versions"]["data"]) >= {"de_measures", "de_gas_factor"} and pair[0]["versions"]["app_commit"]
    us = dr.make_scenario(run_us(), dr.FULL, "us")
    assert "Eligibility unverified" in json.dumps(us["assumptions"])


def test_editing_one_variant_leaves_the_other(rm, pair):
    lib = {}
    dr.merge(lib, list(pair))
    before = copy.deepcopy(lib)
    d = dr.duplicate(pair[0])
    d["inputs"]["form"]["de_area"] = 1
    edited = dr.make_scenario(_de(electricity_rate=0.40), dr.FUNDED, d["name"], lineage_id=d["lineage_id"], revision=2)
    for r in (d, edited):
        lib[r["record_id"]] = r
    assert edited["results"]["annual"] != pair[0]["results"]["annual"]
    for r in pair:
        assert lib[r["record_id"]] == before[r["record_id"]]
        assert dr.core_hash(lib[r["record_id"]]) == r["core_hash"]
    assert d["record_id"] != pair[0]["record_id"] and d["parent"]["relation"] == "duplicate of"


def test_merge_never_overwrites(pair):
    lib = {}
    dr.merge(lib, [pair[0]])
    changed = copy.deepcopy(pair[0])
    changed["results"]["gross"] = 1
    _, warn = dr.load(dr.dump([changed]).encode())
    assert "changed outside Veridis" in warn[0]
    changed["core_hash"] = dr.core_hash(changed)
    dr.merge(lib, [changed])
    assert len(lib) == 2 and lib[pair[0]["record_id"]] == pair[0]


@pytest.mark.parametrize("data", [b"", b"[1]", b"not json", b'{"schema":"veridis.decarb.scenario/1"}',
                                  b'{"schema":"veridis.decision_record/9","scenarios":[]}',
                                  b'{"schema":"veridis.decision_record/1","scenarios":[]}',
                                  b'{"schema":"veridis.decision_record/1","scenarios":[{"record_id":1}]}',
                                  b'{"schema":"veridis.decision_record/1","scenarios":[3]}'])
def test_unreadable_files_are_refused(data):
    with pytest.raises(dr.RecordError):
        dr.load(data)


@pytest.mark.parametrize("path", [("basis", "currency"), ("results", "gross"), ("versions", "app_commit"),
                                  ("inputs", "form"), ("basis", "target_pct"), ("measures", 0)])
def test_damaged_records_are_refused(pair, path):
    r = copy.deepcopy(pair[0])
    r[path[0]][path[1]] = {"x": []} if path[0] in ("results", "measures") else None
    if path[1] in ("app_commit", "currency", "target_pct"):
        del r[path[0]]
    with pytest.raises(dr.RecordError):
        dr.load(dr.dump([r]).encode())


def test_override_is_kept_beside_the_original_forecast(pair):
    h = dr.active_handoff(pair[0])
    b = ui.imported_buyer(h, 50.0, "München", ui.BIDDING_ZONE_DE, "", ui.IMPORT_ANNUAL)
    r = dp.run_de_comparison(b, dp.MODE_OFFERS, 2035, dp.existing([], 2035, dp.MARKET), offers=dp.fictional_offers(2035),
                             source=ui.source_scenario(h, b, ui.IMPORT_ANNUAL), rule="de_lu_zonal", weights=WEIGHTS,
                             client_profile="Custom", carbon_value=300.0, marginal_ef=None)
    d = dr.make_comparison(pair[0], "de", {"s": r}, {}, {}, [])["demand"]
    assert d["overridden"] and d["used_mwh"] == 50.0
    assert d["imported_mwh"] == h["totals"]["net_grid_demand_kwh"] / 1000


def test_only_listed_types_and_keys_are_restored():
    with pytest.raises(Exception):
        dr.decode({"$type": "Popen", "fields": {}})
    state = {}
    dr.restore_form(state, {"roadmap": 1, "_persist_keys": [], "ppa_x": 1, "step": 3, "de_area": 5}, dr.ROADMAP_KEY)
    assert state == {"de_area": 5}


# ── side by side ─────────────────────────────────────────────────────

def _row(a, b, key):
    return next(r for r in dr.compare(a, b) if r["key"] == key)


def test_funded_against_full(pair):
    for r in dr.compare(*pair):
        assert not r["hidden"] and r["delta"] == pytest.approx(r["b"] - r["a"])
    m = _row(*pair, "grid_mwh")
    assert m["a"] == pair[0]["handoff"]["totals"]["net_grid_demand_kwh"] / 1000 and m["delta"] < 0


@pytest.mark.parametrize("kw,hidden,note", [
    ({"target_year": 2040}, {"reduction_t", "gap_t", "grid_mwh"}, "forecast year differs (2035 vs 2040)"),
    ({"target_reduction_pct": 40.0}, {"gap_t"}, "reduction target differs"),
    ({"discount_rate": 0.08}, {"npv"}, "discount rate differs"),
    ({"carbon_cost_enabled": False}, {"annual", "payback", "npv"}, "carbon cost treatment differs"),
    ({"electricity_rate": 0.4}, set(), "tariffs differ"),
    ({"heating_fuel_kwh": 150_000}, {"annual", "payback", "npv", "reduction_t", "gap_t", "grid_mwh"}, "baseline energy"),
])
def test_mismatches_hide_the_difference(pair, kw, hidden, note):
    rows = dr.compare(pair[1], dr.make_scenario(_de(**kw), dr.FULL, "other"))
    assert {r["key"] for r in rows if r["hidden"]} == hidden
    assert all(r["delta"] is None for r in rows if r["hidden"])
    assert any(note in n for r in rows for n in r["notes"])


def test_different_site_and_currency(pair):
    rows = dr.compare(pair[1], dr.make_scenario(run_us(), dr.FULL, "us"))
    assert all(r["hidden"] and "different sites" in r["notes"] for r in rows)


# ── comparisons ──────────────────────────────────────────────────────

def test_comparison_is_kept_with_its_inputs(pair):
    from src.output.de_procurement_exports import comparison_pdf, comparison_workbook
    rec = copy.deepcopy(pair[0])
    c = _comparison(rec)
    rec["comparisons"].append(c)
    offers = dp.fictional_offers(2035)
    rec["comparisons"].append(_comparison(rec, [replace(offers[0], contracted_mwh=40.0), offers[1]]))
    (back,), warn = dr.load(dr.dump([rec]).encode())
    assert back == rec and not warn and back["comparisons"][0] == c
    assert [x["offers"][0]["contracted_mwh"] for x in back["comparisons"]] == [offers[0].contracted_mwh, 40.0]
    assert c["evidence_gaps"] and c["decision_note"] == "Prefer A" and c["scenario_id"] == rec["scenario_id"]
    r = back["comparisons"][0]["results"]["s"]
    assert comparison_workbook(r) and comparison_pdf(r)
    assert r["comparison"]["source_scenario"]["scenario_name"] == "Funded"
    assert dr.core_hash(back) == back["core_hash"]          # adding comparisons leaves the scenario itself alone


def test_comparison_must_belong_to_the_scenario(pair):
    with pytest.raises(dr.RecordError):
        dr.make_comparison(pair[1], "de", _comparison(pair[0])["results"], {}, {}, [])


def test_exports_name_the_scenario(pair):
    import io
    from openpyxl import load_workbook
    from src.output.de_procurement_exports import comparison_workbook
    r = _comparison(pair[0])["results"]["s"]
    wb = load_workbook(io.BytesIO(comparison_workbook(r)))
    cells = {str(c.value) for ws in wb.worksheets for row in ws.iter_rows() for c in row}
    assert f"{pair[0]['scenario_id']}: Funded" in cells


# ── through the app ──────────────────────────────────────────────────

ROADMAP, PPA, SAVED = "views/decarb_roadmap.py", "views/impact_ppa.py", "views/saved_scenarios.py"


def _app():
    pytest.importorskip("streamlit")
    from streamlit.testing.v1 import AppTest
    at = AppTest.from_file(str(ROOT / "app_decarb.py"), default_timeout=300)
    at.run()
    at.switch_page("views/decarb_roadmap.py").run()      # the app opens on the home page
    assert not at.exception, at.exception
    return at


def _analyse_munich(at):
    from src.models import Locale
    at.radio(key="locale").set_value(Locale.DE.value).run()
    at.session_state["step"] = 1
    at.run()
    at.radio(key="de_budget_mode").set_value("set").run()
    at.number_input(key="de_capital_budget").set_value(50_000.0).run()
    at.button(key="btn_analyze").click().run()
    at.session_state["step"] = 3
    at.run()
    assert not at.exception, at.exception


def _save(at, name, view):
    at.text_input(key="save4_name").set_value(name)
    at.radio(key="save4_view").set_value(view)
    at.button(key="save4_btn").click().run()
    assert not at.exception, at.exception


def _lib(at):
    return list(at.session_state["saved_scenarios"].values())


def _click(at, key, page):
    """Click a button that moves to another page, then point AppTest at that page."""
    at.button(key=key).click().run()
    assert not at.exception, at.exception
    at.switch_page(page).run()
    assert not at.exception, at.exception


def _warnings(at):
    return " ".join(w.value for w in at.warning)


def test_save_compare_reopen_and_stale_flags():
    at = _app()
    _analyse_munich(at)
    _save(at, "Munich funded", dr.FUNDED)
    _save(at, "Munich full", dr.FULL)
    at.switch_page(SAVED).run()
    assert not at.exception, at.exception
    funded, full = _lib(at)
    assert (funded["view"], full["view"]) == (dr.FUNDED, dr.FULL)

    # procurement on the funded variant
    _click(at, f"sv_ppa_{funded['record_id']}", PPA)
    assert any("Munich funded" in e.proto.body for e in at.get("html"))          # the context bar
    at.button(key="ppa_btn_de_fictional").click().run()
    at.button(key="ppa_btn_de").click().run()
    assert not at.error, at.error
    at.text_area(key="ppa_de_save_note").set_value("Offer A fits")
    at.button(key="ppa_btn_de_save").click().run()
    assert not at.exception and not at.error
    c = at.session_state["saved_scenarios"][funded["record_id"]]["comparisons"][0]
    results = copy.deepcopy(c["results"])
    record = dr.dump(_lib(at)).encode()

    # an edited offer is flagged, and cannot be saved as current
    volume = at.number_input(key="ppa_deo1_mwh").value
    at.number_input(key="ppa_deo1_mwh").set_value(volume + 5).run()
    assert "Not current: inputs changed" in _warnings(at)
    assert "ppa_btn_de_save" not in [b.key for b in at.button]

    # another scenario: the earlier comparison is set aside, the offers stay for the new run
    at.switch_page(SAVED).run()
    _click(at, f"sv_ppa_{full['record_id']}", PPA)
    assert "Earlier comparison set aside" in _warnings(at) and "ppa_de_results" not in at.session_state
    assert at.number_input(key="ppa_deo1_mwh").value == volume + 5
    assert at.number_input(key="ppa_de_imp_mwh").value == pytest.approx(16.564, abs=0.2)

    # fresh session: reopen the file
    recs, warn = dr.load(record)
    assert not warn
    at = _app()
    lib = {}
    dr.merge(lib, recs)
    at.session_state["saved_scenarios"] = lib
    at.switch_page(SAVED).run()
    _click(at, f"sv_cmp_{funded['record_id']}_{c['comparison_id']}", PPA)
    assert at.session_state["ppa_de_results"] == results
    assert at.number_input(key="ppa_deo1_mwh").value == volume
    assert "Not current" not in _warnings(at) and "Earlier comparison" not in _warnings(at)
    assert at.session_state["procurement_handoff"]["scenario_id"] == funded["scenario_id"]
    at.number_input(key="ppa_deo1_mwh").set_value(1.0).run()
    assert "Not current: inputs changed" in _warnings(at)
    assert at.session_state["saved_scenarios"][funded["record_id"]] == recs[0]   # the saved one is untouched


def test_roadmap_edit_flags_the_linked_comparison():
    at = _app()
    _analyse_munich(at)
    _save(at, "Munich", dr.FUNDED)
    rec = _lib(at)[0]
    at.button(key="btn_proc_funded").click().run()
    at.switch_page(PPA).run()
    at.button(key="ppa_btn_de_fictional").click().run()
    at.button(key="ppa_btn_de").click().run()
    assert "Roadmap has changed" not in _warnings(at)

    # edited but not recalculated
    at.switch_page(ROADMAP).run()
    at.session_state["step"] = 1
    at.run()
    at.number_input(key="de_capital_budget").set_value(150_000.0).run()
    at.switch_page(PPA).run()
    assert "Recalculate the Roadmap" in _warnings(at) and "the Roadmap changed since" in _warnings(at)
    assert "ppa_btn_use_updated" not in [b.key for b in at.button]

    # recalculated
    at.switch_page(ROADMAP).run()
    at.button(key="btn_analyze").click().run()
    at.switch_page(PPA).run()
    assert "Use the updated Roadmap" in _warnings(at)
    at.button(key="ppa_btn_use_updated").click().run()
    assert not at.exception and "Roadmap has changed" not in _warnings(at)
    assert "Earlier comparison set aside" in _warnings(at) and "ppa_de_results" not in at.session_state
    at.button(key="ppa_btn_de").click().run()
    assert "Earlier comparison" not in _warnings(at)
    assert at.session_state["saved_scenarios"][rec["record_id"]] == rec


def test_edit_and_recalculate_make_new_records():
    at = _app()
    _analyse_munich(at)
    _save(at, "Munich", dr.FUNDED)
    rec = copy.deepcopy(_lib(at)[0])
    at.switch_page(SAVED).run()
    at.button(key=f"sv_re_{rec['record_id']}").click().run()
    assert not at.exception, at.exception
    again = _lib(at)[1]
    assert again["revision"] == 2 and again["lineage_id"] == rec["lineage_id"] and again["results"] == rec["results"]
    _click(at, f"sv_edit_{rec['record_id']}", ROADMAP)
    assert at.session_state["roadmap"] is None and at.session_state["step"] == 0
    at.number_input(key="de_elec_kwh").set_value(80_000).run()
    at.session_state["step"] = 1
    at.run()
    at.button(key="btn_analyze").click().run()
    at.session_state["step"] = 3
    at.run()
    _save(at, "munich", dr.FUNDED)          # same name: a new revision, not a replacement
    lib = _lib(at)
    assert lib[0] == rec and lib[2]["revision"] == 3 and lib[2]["results"]["grid_mwh"] != rec["results"]["grid_mwh"]
