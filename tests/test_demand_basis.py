"""Only confirmed existing procurement reduces the volume bids are sized against. Unconfirmed
volume and the volume that would remain if it were confirmed are shown beside it, and a saved
decision keeps the basis it was calculated on."""
import copy
import gzip
import io
from pathlib import Path

import pytest
from openpyxl import load_workbook

from src import de_procurement as dp
from src import decision_record as dr
from src import impact_ppa_ui as ui
from src import us_procurement as up
from tests.test_workspace import HOME, MARKETS, PPA, _app, _files, _go, _metric, _ok, _results, _to_comparison

FIXTURES = Path(__file__).parent / "fixtures"
BASIS = ui.BASIS_TEXT[ui.BASIS_CONFIRMED]


def _summary(xlsx: bytes) -> dict:
    ws = load_workbook(io.BytesIO(xlsx), data_only=True)["Summary"]
    return {ws.cell(r, 1).value: ws.cell(r, 2).value for r in range(1, ws.max_row + 1)} | {"decision": ws["A3"].value}


def _pdf_text(monkeypatch, kind, result) -> str:
    """Everything the PDF writes, captured on the way in."""
    import fpdf
    seen = []
    for name in ("cell", "multi_cell"):
        real = getattr(fpdf.FPDF, name)
        monkeypatch.setattr(fpdf.FPDF, name, lambda self, *a, _r=real, **k: (
            seen.append(str(k.get("text", a[2] if len(a) > 2 else ""))), _r(self, *a, **k))[1])
    if kind == "de":
        from src.output.de_procurement_exports import comparison_pdf
    else:
        from src.output.us_procurement_exports import comparison_pdf
    comparison_pdf(result)
    return " | ".join(seen)


def _first(at, kind) -> dict:
    return next(iter(_results(at, kind).values()))


@pytest.mark.parametrize("name", list(MARKETS))
def test_unconfirmed_then_confirmed(name, monkeypatch):
    at = _app()
    m = _to_comparison(at, name, status="Unconfirmed")
    k, full, less = m["kind"], m["forecast"], round(m["forecast"] - 10, 3)
    t_full, t_less = f"{full:,.3f}", f"{less:,.3f}"

    def screen(deducted, unconfirmed, remaining, conditional):
        assert _metric(at, "Original forecast, 2035") == [t_full] * 2
        assert _metric(at, "Confirmed existing procurement (deducted), 2035").count(deducted) >= 2
        assert _metric(at, "Remaining volume to procure (confirmed basis), 2035").count(remaining) >= 2
        assert _metric(at, "Unconfirmed existing procurement (not deducted), 2035") == unconfirmed
        assert _metric(at, "Remaining volume if unconfirmed positions are confirmed, 2035") == conditional
        assert sum(BASIS in c.value for c in at.caption) >= 2

    # unconfirmed: nothing deducted, the conditional volume beside it
    screen("0.000", ["10.000"] * 2, t_full, [t_less] * 2)
    r = _first(at, k)
    s = r["comparison"]["procurement_summary"]
    assert s["remaining_volume_to_procure_mwh_exact"] == pytest.approx(full)
    assert s["remaining_if_unconfirmed_confirmed_mwh"] == pytest.approx(less)
    for f, vol in zip(s["bid_fit"], [f.get("volume_in_forecast_year_mwh", f["contracted_mwh_yr"]) for f in s["bid_fit"]]):
        assert f["coverage_of_remaining_pct"] == pytest.approx(100 * vol / full, abs=0.06)
    cells = _summary(_files(at, k)[0])
    assert cells[ui.LABEL_BASIS] == BASIS and cells[ui.LABEL_CONFIRMED] == 0 and cells[ui.LABEL_UNCONFIRMED] == 10
    assert cells["Remaining volume to procure (confirmed basis)"] == pytest.approx(full)
    assert cells[ui.LABEL_CONDITIONAL] == pytest.approx(less)
    assert f"for {t_full} MWh/yr" in cells["decision"] and "confirmed basis" in cells["decision"]
    text = _pdf_text(monkeypatch, k, r)
    for want in (BASIS, ui.LABEL_UNCONFIRMED, ui.LABEL_CONDITIONAL, t_full, t_less, "Coverage (confirmed basis)"):
        assert want in text, want

    # the same position, marked confirmed
    at.selectbox(key=f"ppa_{k}_ex_remove").set_value(0).run()
    at.button(key=f"ppa_btn_{k}_ex_status").click().run()
    _ok(at)
    assert at.session_state[f"ppa_{k}_existing"][0]["status"] == "Confirmed"
    assert t_less in _metric(at, "Remaining volume to procure (confirmed basis), 2035")
    at.button(key=f"ppa_btn_{k}").click().run()
    _ok(at)
    screen("10.000", [], t_less, [])
    cells = _summary(_files(at, k)[0])
    assert cells["Remaining volume to procure (confirmed basis)"] == pytest.approx(less)
    assert cells[ui.LABEL_CONDITIONAL].startswith("n/a")


@pytest.mark.parametrize("name", list(MARKETS))
def test_saved_decision_keeps_its_basis(name):
    at = _app()
    k = _to_comparison(at, name, status="Unconfirmed")["kind"]
    at.button(key=f"ppa_btn_{k}_save").click().run()
    lib = at.session_state["saved_scenarios"]
    rec = next(r for r in lib.values() if r["comparisons"])
    c, full = rec["comparisons"][0], MARKETS[name]["forecast"]
    d = c["demand"]
    assert (d["basis"], d["basis_text"], d["unconfirmed_mwh"], d["existing_mwh"]) == ("confirmed", BASIS, 10, 0)
    assert d["remaining_mwh"] == pytest.approx(full)
    assert d["remaining_if_unconfirmed_confirmed_mwh"] == pytest.approx(full - 10)
    recs, warn = dr.load(dr.dump(lib.values()).encode())
    assert not warn
    at = _app()
    at.session_state["saved_scenarios"] = {r["record_id"]: r for r in recs}
    at.switch_page(HOME).run()
    assert any(f"{full:,.3f} MWh/yr to procure (confirmed basis)" in x.value.replace("\\", "") for x in at.markdown)
    _go(at, f"home_cmp_{rec['record_id']}_{c['comparison_id']}", PPA)
    assert _metric(at, "Remaining volume to procure (confirmed basis), 2035").count(f"{full:,.3f}") == 2
    assert _metric(at, ui.LABEL_CONDITIONAL) == [f"{full - 10:,.3f}"] * 2
    assert not any("keeps the basis" in w.value for w in at.warning)


@pytest.mark.parametrize("name", list(MARKETS))
def test_earlier_decision_reopens_on_its_own_basis(name, monkeypatch):
    """Files saved by the live app at 52fb1f7, which deducted an unconfirmed 10 MWh/yr."""
    raw = gzip.decompress((FIXTURES / f"{name}_record_52fb1f7.json.gz").read_bytes())
    recs, warn = dr.load(raw)
    assert not warn
    rec = next(r for r in recs if r["comparisons"])
    c, m = rec["comparisons"][0], MARKETS[name]
    k, full, less = m["kind"], f"{m['forecast']:,.3f}", f"{m['forecast'] - 10:,.3f}"
    before = copy.deepcopy(c["results"])
    assert f"{less} MWh/yr to procure (basis including unconfirmed positions)" in dr.comparison_label(c)
    at = _app()
    at.session_state["saved_scenarios"] = {r["record_id"]: r for r in recs}
    at.switch_page(HOME).run()
    _go(at, f"home_cmp_{rec['record_id']}_{c['comparison_id']}", PPA)
    assert _metric(at, "Remaining volume to procure (basis including unconfirmed positions), 2035") == [less]
    assert _metric(at, "Remaining volume on confirmed positions only, 2035") == [full]
    assert any("keeps the basis it was run on" in w.value for w in at.warning)
    assert c["results"] == before and list(_results(at, k).values()) == list(before.values())
    cells = _summary(_files(at, k)[0])
    assert cells[ui.LABEL_BASIS] == ui.BASIS_TEXT[ui.BASIS_ALL_APPLICABLE]
    assert cells["Remaining volume to procure (basis including unconfirmed positions)"] == pytest.approx(m["forecast"] - 10)
    assert cells["Remaining volume on confirmed positions only"] == pytest.approx(m["forecast"])
    assert "basis including unconfirmed positions" in cells["decision"]
    assert "basis including unconfirmed positions" in _pdf_text(monkeypatch, k, _first(at, k))
    # running it again moves it to the confirmed basis (demo data: no network calls)
    at.radio(key="ppa_data_mode").set_value("Demo data (offline fixtures)").run()
    at.button(key=f"ppa_btn_{k}").click().run()
    _ok(at)
    assert _metric(at, "Remaining volume to procure (confirmed basis), 2035").count(full) == 2


def test_mixed_positions():
    pos = [dict(kind="Physical or sleeved PPA", mwh_per_yr=4.0, start_year=2030, end_year=2040, market="DE-LU", status="Confirmed"),
           dict(kind="Physical or sleeved PPA", mwh_per_yr=10.0, start_year=2030, end_year=2040, market="DE-LU", status="Unconfirmed"),
           dict(kind="Physical or sleeved PPA", mwh_per_yr=7.0, start_year=2030, end_year=2034, market="DE-LU", status="Confirmed"),
           dict(kind="Physical or sleeved PPA", mwh_per_yr=9.0, start_year=2030, end_year=2040, market="AT", status="Unconfirmed")]
    ex = dp.existing(pos, 2035)
    assert (ex["applicable_mwh"], ex["confirmed_mwh"], ex["unconfirmed_mwh"]) == (14, 4, 10)
    c = ui.demand_chain({"procurement_summary": {"buyer_demand_exact_mwh": 39.794, "existing_procurement": ex,
                                                 "forecast_year": 2035}})
    assert (c["existing"], c["remaining"], c["other_remaining"]) == pytest.approx((4, 35.794, 25.794))
    assert up.existing_summary([], 2035, "RFCE")["demand_basis"] == "confirmed"


@pytest.mark.parametrize("name", list(MARKETS))
def test_workbook_recalculates_when_the_status_changes(name, tmp_path):
    """The status cell drives the live formulas: Unconfirmed → Confirmed moves 10 MWh/yr."""
    formulas = pytest.importorskip("formulas")
    at = _app()
    m = _to_comparison(at, name, status="Unconfirmed")
    wb = load_workbook(io.BytesIO(_files(at, m["kind"])[0]))
    ws = wb["Summary"]
    rows = {ws.cell(r, 1).value: r for r in range(1, ws.max_row + 1)}

    def calc():
        path = tmp_path / "wb.xlsx"
        wb.save(path)
        sol = formulas.ExcelModel().loads(str(path)).finish().calculate()
        cell = lambda r, c="B": sol[f"'[wb.xlsx]SUMMARY'!{c}{r}"].value[0, 0]       # noqa: E731
        return [cell(rows[x]) for x in (ui.LABEL_CONFIRMED, ui.LABEL_UNCONFIRMED,
                                        "Remaining volume to procure (confirmed basis)", ui.LABEL_CONDITIONAL)] + [cell(3, "A")]

    full, saved = m["forecast"], _summary(_files(at, m["kind"])[0])
    got = calc()
    assert got[:4] == pytest.approx([0, 10, full, full - 10])
    head = "forward for " + f"{full:,.3f} MWh/yr of remaining volume to procure ({'DE-LU' if m['kind'] == 'de' else 'RFCE'}, 2035, confirmed basis)."
    assert head in got[4] and head in saved["decision"]                   # formula text = value saved at export
    wb["Existing procurement"]["H2"] = "Confirmed"
    got = calc()
    assert got[:3] == pytest.approx([10, 0, full - 10]) and str(got[3]).startswith("n/a")
