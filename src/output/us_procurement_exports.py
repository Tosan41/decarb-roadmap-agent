"""
Excel and PDF exports of a US buyer comparison (src/us_procurement.run_us_comparison).

Both are rendered from the same result dict as the page. In the workbook, the inputs
(forecast grid imports, buyer demand, existing positions, contracted bid volumes) are
values; applicability of existing positions, remaining volume, coverage and surplus /
shortfall are live formulas, so recalculating in a spreadsheet application re-derives them.
The formulas also carry initial values computed from the same result, so the file reads
correctly before any recalculation.
"""

from __future__ import annotations

import os
from io import BytesIO

from openpyxl import Workbook
from openpyxl.styles import Alignment, Font, PatternFill
from openpyxl.utils import get_column_letter

from src.impact_ppa_ui import (
    HOURLY_NOT_ASSESSED, BASIS_CONFIRMED, LABEL_BASIS, LABEL_GRID_IMPORTS, LABEL_POST_RETROFIT, LABEL_USED,
    demand_basis, demand_chain, procurement_lines, scenario_ref,
)
from src.us_procurement import ALL_US, ATTRIBUTE_FINANCIAL, CONFIRMED, PHYSICAL, SYNTHETIC_LABEL, UNCONFIRMED

NAVY, TEAL, AMBER = "1F3A5F", "2A9D8F", "FFF3CD"
_H = Font(bold=True, color="FFFFFF")
_HFILL = PatternFill("solid", fgColor=NAVY)
_WARN = PatternFill("solid", fgColor=AMBER)
_B = Font(bold=True)
_WRAP = Alignment(wrap_text=True, vertical="top")
MWH_FMT = "#,##0.000"


def _hourly_text(h: dict) -> str:
    if not h["assessed"]:
        return f"{HOURLY_NOT_ASSESSED} — {h['detail']}"
    return (f"{h['label']} ({h['load_profile']}; generation: {h.get('generation_profile', 'n/a')}; "
            f"{h['detail']})")


def _deliverability(b: dict, buyer_market: str) -> str:
    hm = b["scope2_accounting"]["proposed_view"]["hourly_matching"]
    gen = b["summary"]["generation_location"]["bidding_zone"]
    return (f"Generation in {gen}, load in {buyer_market}: {'same' if hm['deliverable'] else 'different'} "
            "eGRID subregion. PROPOSED option only; the draft has not set the US boundary.")


def _rows(result: dict) -> dict:
    """Everything both exports print, from the one result."""
    comp = result["comparison"]
    s = comp["procurement_summary"]
    src = comp.get("source_scenario")
    ex = s["existing_procurement"]
    bids = {b["name"]: b for b in comp["bids"]}
    head = [
        ("Decarb scenario ID", scenario_ref(src) if src else "— (manual entry, no scenario)"),
        ("Demand source", s["demand_source"]),
        ("Scenario basis", f"{src['scenario']} — {s['forecast_basis']}" if src else s["forecast_basis"]),
        ("Client / buyer", comp["buyer"]["name"]),
        ("Buyer location (load)", s["buyer_location"]),
        ("Market evaluated (eGRID subregion)", s["market"]),
        ("Forecast year", s["forecast_year"]),
        ("Units", s["units"]),
        ("Time resolution", s["time_resolution"]),
        ("Co-benefit data", s["data_mode"]),
        ("Deliverability rule (proposed view)", f"{comp['deliverability_rule']['name']} "
                                                f"[{comp['deliverability_rule']['status']}]"),
        ("Bid volumes", s["bid_sizing"]["note"]),
        ("Generated", result["generated"]),
    ]
    if src and src["sites_in_other_markets"]:
        head.append(("Sites in other markets (not included)", ", ".join(src["sites_in_other_markets"])))
    fit = []
    for f in s["bid_fit"]:
        b = bids[f["bid"]]
        a = b["scope2_accounting"]["adopted_view"]
        gi = b["electricity_system"]["system_impact"]
        fit.append({**f, "contracted_exact": b["summary"]["contracted_annual_mwh"],
                    "offtake": b["summary"]["offtake"],
                    "hourly": _hourly_text(s["hourly_matching"][f["bid"]]),
                    "scope2": a["instrument_qualification"]["summary"],
                    "deliverability": _deliverability(b, s["market"]),
                    "additionality": b["electricity_system"]["additionality"]["conclusion"],
                    "composite": b["cobenefits"]["assessment"]["composite_score"],
                    "avoided_contracted": gi["avoided_co2_t_yr_contracted"],
                    "avoided_project": gi["avoided_co2_t_yr_project"],
                    "marginal": gi["avert_marginal_co2_t_per_mwh"],
                    "capacity_mw": b["summary"]["capacity_mw"],
                    "generation": b["summary"]["annual_generation_mwh"],
                    "share": b["summary"]["contracted_share"]})
    return {"comp": comp, "s": s, "src": src, "ex": ex, "head": head, "fit": fit, "bids": bids}


# ── Excel ────────────────────────────────────────────────────────────────────────

def _header(ws, row: int, labels: list[str]) -> None:
    for c, v in enumerate(labels, 1):
        cell = ws.cell(row, c, v)
        cell.font, cell.fill, cell.alignment = _H, _HFILL, _WRAP


EXISTING_INPUT_ROWS = 20
SUMMARY = "Summary"
EX = "Existing procurement"

RECALC_NOTE = ("Annual volume fit: buyer demand used, each bid's contracted "
               "MWh/yr, the forecast year and market on this sheet, and the existing positions' MWh/yr, "
               "start/end year, market, category and status ('Existing procurement'). Remaining volume, "
               "coverage, surplus/shortfall, fit and the chart follow.")
FRESH_NOTE = ("Hourly matching, Scope 2 evidence and additionality, estimated grid "
              "impact, co-benefit scores, the trade-off text and any change to bid project details "
              "(technology, location, capacity, evidence).")


def _short(name: str) -> str:
    return name.replace("Synthetic demo — ", "").strip()


def _evidence_to_request(b: dict, n: int = 3) -> str:
    """Most material evidence still missing for one bid: adopted (2015) Scope 2 criteria and
    additionality first, then at most one proposed-view item; co-benefit data gaps excluded
    (they apply to every bid and are listed on 'Source & assumptions')."""
    from src.impact_ppa_ui import _evidence_gaps
    gaps = [g for g in _evidence_gaps(b) if not g.startswith("Co-benefit data")]
    adopted = [g for g in gaps if not g.startswith("PROPOSED")]
    proposed = [g for g in gaps if g.startswith("PROPOSED")]
    shown = adopted[:n]
    if len(shown) < n and proposed:
        shown.append(proposed[0])
    if not shown:
        return ("No Scope 2 or additionality evidence gaps on the bid as entered — request the signed "
                "contract, registry retirement records and the certificate-transfer clause to verify.")
    more = len(gaps) - len(shown)
    return "; ".join(shown) + (f" (+{more} more on 'Source & assumptions')" if more > 0 else "")


def override_formula(rows: dict, orig: str = "imports") -> str:
    o, u = f"B{rows[orig]}", f"B{rows['used']}"
    return f'=IF(ABS({u}-{o})>0.0005,"Overridden: original "&TEXT({o},"#,##0.000")&" MWh/yr","As imported")'


def override_text(chain: dict) -> str:
    """Python twin of override_formula."""
    return f"Overridden: original {chain['original']:,.3f} MWh/yr" if chain["overridden"] else "As imported"


def _unconfirmed_words(ex: dict) -> str:
    return "UNCONFIRMED, " + ("not deducted" if demand_basis(ex) == BASIS_CONFIRMED else "deducted")


def _status_text(ex: dict) -> str:
    """Python twin of the existing-procurement status formula on the Summary sheet."""
    if not ex["positions"]:
        return "None entered — ASSUMPTION: 0 MWh/yr"
    if ex["applicable_mwh"] == 0:
        return "0 MWh/yr — no entered position covers the forecast year and market"
    return (f"{ex['applicable_mwh']:,.3f} MWh/yr applicable: physical {ex['physical_supply_mwh']:,.3f}, "
            f"attribute-only/financial {ex['attribute_financial_mwh']:,.3f}"
            + (f"; {ex['unconfirmed_mwh']:,.3f} {_unconfirmed_words(ex)}" if ex["unconfirmed_mwh"] > 0
               else "; all confirmed"))


NO_UNCONFIRMED = "n/a: no unconfirmed positions"


def procurement_rows(kv, rows: dict, chain: dict, ex: dict, last_ex: int) -> None:
    """Summary rows from existing procurement to remaining volume, live over the totals on the
    'Existing procurement' sheet (M2 applicable, M5 unconfirmed, M6 confirmed)."""
    q = f"'{EX}'"
    confirmed_only = chain["basis"] == BASIS_CONFIRMED
    deduct, other = ("$M$6", "$M$2") if confirmed_only else ("$M$2", "$M$6")
    used = f"B{rows['used']}"
    kv("existing", chain["existing_label"], formula=f"={q}!{deduct}", saved=chain["existing"], fmt=MWH_FMT)
    un = kv("unconfirmed", chain["unconfirmed_label"], formula=f"={q}!$M$5", saved=chain["unconfirmed"], fmt=MWH_FMT)
    st = kv("status", "Existing procurement: status",
            formula=(f'=IF(COUNT({q}!$D$2:$D${last_ex})=0,"None entered — ASSUMPTION: 0 MWh/yr",'
                     f'IF({q}!$M$2=0,"0 MWh/yr — no entered position covers the forecast year and market",'
                     f'TEXT({q}!$M$2,"#,##0.000")&" MWh/yr applicable: physical "&TEXT({q}!$M$3,"#,##0.000")&'
                     f'", attribute-only/financial "&TEXT({q}!$M$4,"#,##0.000")&'
                     f'IF({q}!$M$5>0,"; "&TEXT({q}!$M$5,"#,##0.000")&" {_unconfirmed_words(ex)}","; all confirmed")))'),
            saved=_status_text(ex))
    if ex["zero_assumption"] or ex["unconfirmed_mwh"]:
        st.fill = _WARN
    kv("rem", chain["remaining_label"], formula=f"=MAX({used}-B{rows['existing']},0)",
       saved=chain["remaining"], fmt=MWH_FMT, bold=True).fill = PatternFill("solid", fgColor="DDEDE9")
    oc = kv("other", chain["other_label"],
            formula=f'=IF({q}!$M$5>0,MAX({used}-{q}!{other},0),"{NO_UNCONFIRMED}")',
            saved=NO_UNCONFIRMED if chain["other_remaining"] is None else chain["other_remaining"], fmt=MWH_FMT)
    if ex["unconfirmed_mwh"]:
        un.fill = oc.fill = _WARN
    kv("basis", LABEL_BASIS, chain["basis_text"])


def existing_totals(ex: dict, last_ex: int) -> list[tuple]:
    """(label, formula, value) for L/M rows 2-6 of 'Existing procurement'. Any status other
    than Confirmed counts as unconfirmed, as in the app."""
    yes = f'$D$2:$D${last_ex},$J$2:$J${last_ex},"Yes"'
    return [
        ("Applicable (MWh/yr)", f"=SUMIFS({yes})", ex["applicable_mwh"]),
        ("  physical supply", f'=SUMIFS({yes},$B$2:$B${last_ex},"{PHYSICAL}")', ex["physical_supply_mwh"]),
        ("  attribute-only / financial", f'=SUMIFS({yes},$B$2:$B${last_ex},"{ATTRIBUTE_FINANCIAL}")',
         ex["attribute_financial_mwh"]),
        ("  UNCONFIRMED", "=ROUND($M$2-$M$6,3)", ex["unconfirmed_mwh"]),
        ("  CONFIRMED", f'=SUMIFS({yes},$H$2:$H${last_ex},"{CONFIRMED}")',
         round(ex["applicable_mwh"] - ex["unconfirmed_mwh"], 3)),
    ]


def comparison_workbook(result: dict) -> bytes:
    from openpyxl.chart import BarChart, Reference
    from openpyxl.chart.label import DataLabelList
    from openpyxl.chart.marker import DataPoint

    from src.output.excel_charts import _gridlines, _legend, _tick_font, _title, _title2
    from src.output.xlsx_support import SavedValues, page_setup, text_height

    R = _rows(result)
    s, src, ex = R["s"], R["src"], R["ex"]
    bids = R["bids"]
    sv = SavedValues()
    wb = Workbook()
    ws = wb.active
    ws.title = SUMMARY
    W = {"A": 34, "B": 36, "C": 36, "D": 2, "E": 24, "F": 13, "G": 11, "H": 11}
    for col, w in W.items():
        ws.column_dimensions[col].width = w
    small = Font(size=9)
    inp_fill = PatternFill("solid", fgColor="F6EDD3")
    inp_font = Font(bold=True, color="4F6D8F")

    def label(r, text, bold=False, size=10):
        c = ws.cell(r, 1, text)
        c.font = Font(bold=bold, size=size)
        c.alignment = _WRAP
        return c

    def editable(c):
        c.fill, c.font = inp_fill, inp_font

    ws["A1"] = result["title"]
    ws["A1"].font = Font(bold=True, size=14)
    ws.merge_cells("A1:H1")
    synth = [f["bid"] for f in R["fit"] if f["synthetic"]]
    if synth:
        ws["A2"] = f"{SYNTHETIC_LABEL}: " + ", ".join(synth)
        ws["A2"].fill, ws["A2"].font = _WARN, Font(bold=True, size=10)
        ws.merge_cells("A2:H2")

    # 1 · Procurement requirement
    r = 4
    label(r, "1 · Procurement requirement (MWh/yr)", True, 12)
    r += 1
    rows = {}

    def kv(key, text, value=None, formula=None, saved=None, fmt=None, edit=False, bold=False):
        nonlocal r
        label(r, text, bold)
        c = sv.put(ws, r, 2, formula, saved) if formula else ws.cell(r, 2, value)
        c.alignment = Alignment(horizontal="left", vertical="top", wrap_text=True)
        c.font = Font(bold=bold, size=10)
        if fmt:
            c.number_format = fmt
        if edit:
            editable(c)
        ws.row_dimensions[r].height = max(text_height(text, W["A"], 10),
                                          text_height(str(c.value if not formula else saved), W["B"], 10))
        rows[key] = r
        r += 1
        return c

    kv("id", "Decarb scenario ID", scenario_ref(src) if src else "— (manual entry, no scenario)", bold=True)
    kv("market", "Buyer market (eGRID subregion of the load)", s["market"], edit=True)
    kv("year", "Forecast year", s["forecast_year"], edit=True)
    chain = demand_chain(R["comp"])
    kv("imports", chain["original_label"], chain["original"], fmt=MWH_FMT)
    used_mwh = chain["used"]
    kv("used", LABEL_USED, used_mwh, fmt=MWH_FMT, edit=True)
    if src:
        kv("override", "Demand override", formula=override_formula(rows), saved=override_text(chain))
    last_ex = max(len(ex["positions"]), EXISTING_INPUT_ROWS) + 1
    procurement_rows(kv, rows, chain, ex, last_ex)
    remaining = chain["remaining"]
    rem = f"$B${rows['rem']}"
    r += 1

    # 2 · Bids side by side
    label(r, "2 · Bids side by side", True, 12)
    r += 1
    _header(ws, r, ["", *[f["bid"] for f in R["fit"]]])
    ws.row_dimensions[r].height = 30
    hdr_row = r
    r += 1
    fit_rows = {}

    def bid_row(key, text, values, bold=False, fmt=None, size=10, edit=False):
        nonlocal r
        label(r, text, bold)
        h = text_height(text, W["A"], 10)
        for j, v in enumerate(values, start=2):
            if isinstance(v, tuple):
                c = sv.put(ws, r, j, v[0], v[1])
            else:
                c = ws.cell(r, j, v)
            c.font = Font(bold=bold, size=size)
            c.alignment = Alignment(wrap_text=True, vertical="top",
                                    horizontal="right" if fmt else "left")
            if fmt:
                c.number_format = fmt
            if edit:
                editable(c)
            if isinstance(v, str):
                h = max(h, text_height(v, W["B"], size))
        ws.row_dimensions[r].height = h
        fit_rows[key] = r
        r += 1

    F = R["fit"]
    bid_row("synth", "Synthetic demo values?", ["YES — SYNTHETIC, not a real offer" if f["synthetic"]
                                                else "No — as entered" for f in F], bold=True)
    for j, f in enumerate(F, start=2):
        if f["synthetic"]:
            ws.cell(fit_rows["synth"], j).fill = _WARN
    bid_row("instr", "Instrument (offtake)", [f["offtake"] for f in F])
    bid_row("delivery", "Delivery type", [
        f"{f['instrument_category']} · " + ("same eGRID subregion as the load" if f["deliverable_same_subregion"]
                                           else "different eGRID subregion from the load") for f in F])
    bid_row("gen", "Generation location", [f["generation_location"] for f in F])
    c_row = r
    bid_row("contracted", "Contracted volume (MWh/yr)", [f["contracted_exact"] for f in F], True, MWH_FMT, edit=True)
    cov_vals, sur_vals, fit_vals = [], [], []
    for j, f in enumerate(F, start=2):
        col = get_column_letter(j)
        g = f["contracted_exact"]
        diff = g - remaining
        cov_vals.append((f'=IF({rem}=0,"undefined",{col}{c_row}/{rem})',
                         "undefined" if remaining == 0 else g / remaining))
        sur_vals.append((f"={col}{c_row}-{rem}", diff))
        fit_vals.append((f'=IF(ROUND({col}{c_row + 2},1)>0,"surplus",IF(ROUND({col}{c_row + 2},1)<0,'
                         f'"shortfall","matches"))',
                         "surplus" if round(diff, 1) > 0 else "shortfall" if round(diff, 1) < 0 else "matches"))
    bid_row("coverage", f"Annual coverage of remaining volume ({chain['basis_short']})", cov_vals, True, "0.0%")
    bid_row("surplus", "Surplus (+) / shortfall (−), MWh/yr", sur_vals, True, "+#,##0.0;−#,##0.0;0.0")
    bid_row("fit", "Annual volume fit", fit_vals, True)
    ws.cell(r, 1, "Separate assessments — shown side by side, never combined into one score").font = \
        Font(italic=True, bold=True, size=9, color="5E6B7E")
    ws.merge_cells(start_row=r, start_column=1, end_row=r, end_column=3)
    r += 1
    hm = s["hourly_matching"]
    bid_row("hourly", "Hourly matching", [
        (hm[f["bid"]]["label"] + ("" if hm[f["bid"]]["assessed"] else " — annual data only")
         + (f" · storage dispatch {'included' if hm[f['bid']].get('storage_dispatch_included') else 'not included'}"
            if hm[f["bid"]]["assessed"] else "")) for f in F], size=9)
    bid_row("scope2", "Scope 2 evidence (GHG Protocol 2015 instrument criteria)", [f["scope2"] for f in F], size=9)
    bid_row("addl", "Additionality", [f["additionality"] for f in F], size=9)
    bid_row("grid", "Estimated grid impact (AVERT — ESTIMATE, not a Scope 2 figure)", [
        f"{f['avoided_contracted']:,.1f} tCO₂/yr avoided for the contracted share "
        f"(marginal rate {f['marginal']:.3f} t/MWh)" for f in F], size=9)
    bid_row("cob", "Co-benefits (composite, 0–100)", [
        f"{f['composite']:.1f} — {s['data_mode']}" if f["composite"] is not None else "not scored" for f in F], size=9)
    bid_row("evidence", "Key evidence to request", [_evidence_to_request(bids[f["bid"]]) for f in F], size=9)
    r += 1

    # Decision at hand (row 3): a live formula over the table, saved with its value at export
    def _sgn(x: float) -> str:
        x = round(x, 1)
        return "0.0" if x == 0 else (f"+{x:,.1f}" if x > 0 else f"−{-x:,.1f}")

    parts_f, parts_v = [], []
    for j, f in enumerate(F, start=2):
        col = get_column_letter(j)
        nm = _short(f["bid"])
        cov_r, sur_r, fit_r = fit_rows["coverage"], fit_rows["surplus"], fit_rows["fit"]
        parts_f.append(f'"{nm.replace(chr(34), chr(34) * 2)} covers "&IF(ISNUMBER({col}{cov_r}),'
                       f'TEXT({col}{cov_r},"0.0%"),{col}{cov_r})&" ("&TEXT({col}{sur_r},"+#,##0.0;−#,##0.0;0.0")'
                       f'&" MWh/yr, "&{col}{fit_r}&")"')
        g = f["contracted_exact"]
        parts_v.append(f"{nm} covers {'undefined' if remaining == 0 else f'{g / remaining:.1%}'} "
                       f"({_sgn(g - remaining)} MWh/yr, "
                       f"{'surplus' if round(g - remaining, 1) > 0 else 'shortfall' if round(g - remaining, 1) < 0 else 'matches'})")
    tail = (" Evidence still needed: see 'Key evidence to request' below; hourly matching, Scope 2 "
            "evidence and co-benefits are assessed separately.")
    dec_f = (f'="Decision at hand: which offer, if either, to take forward for "&TEXT({rem},"#,##0.000")&'
             f'" MWh/yr of remaining volume to procure ("&$B${rows["market"]}&", "&$B${rows["year"]}&", {chain["basis_short"]}). "&'
             + '&"; "&'.join(parts_f) + f'&".{tail}"')
    dec_v = (f"Decision at hand: which offer, if either, to take forward for {remaining:,.3f} MWh/yr of "
             f"remaining volume to procure ({s['market']}, {s['forecast_year']}, {chain['basis_short']}). " + "; ".join(parts_v) + f".{tail}")
    dc = sv.put(ws, 3, 1, dec_f, dec_v)
    dc.font = Font(bold=True, size=10)
    dc.alignment = _WRAP
    dc.fill = PatternFill("solid", fgColor="F6EDD3")
    ws.merge_cells("A3:H3")
    ws.row_dimensions[3].height = text_height(dec_v, sum(W.values()) - 6, 10)

    # 3 · Trade-off
    label(r, "3 · Trade-off (written at export)", True, 12)
    r += 1
    vol = "; ".join(
        f"{_short(f['bid'])} {f['coverage_label']} of remaining volume ({f['surplus_shortfall_mwh_yr']:+,.1f} MWh/yr, "
        f"{f['fit']}, {f['instrument_category'].lower()})" for f in F)
    trade = f"{s['key_tradeoffs']['headline']} Annual volume: {vol}."
    ws.cell(r, 1, trade).alignment = _WRAP
    ws.cell(r, 1).font = Font(size=10)
    ws.merge_cells(start_row=r, start_column=1, end_row=r, end_column=8)
    ws.row_dimensions[r].height = text_height(trade, sum(W.values()), 10)
    r += 2
    for head, note in (("What recalculates in Excel", RECALC_NOTE), ("What needs a fresh app run", FRESH_NOTE)):
        label(r, head, True, 10)
        ws.cell(r, 2, note).alignment = _WRAP
        ws.cell(r, 2).font = Font(italic=True, size=9)
        ws.merge_cells(start_row=r, start_column=2, end_row=r, end_column=8)
        ws.row_dimensions[r].height = text_height(note, sum(W.values()) - W["A"], 9)
        r += 1
    last = r - 1

    # Annual volume-fit chart: each offer vs the remaining volume
    ws["E5"] = "Annual volume fit (MWh/yr)"
    ws["E5"].font = Font(bold=True, size=10)
    ws["E6"], ws["F6"] = "Item", "MWh/yr"
    for c in ("E6", "F6"):
        ws[c].font = Font(bold=True, size=9)
    ws["E7"] = f"Remaining volume ({chain['basis_short']})"
    ws["E7"].alignment = _WRAP
    sv.put(ws, 7, 6, f"={rem}", remaining).number_format = MWH_FMT
    for k, f in enumerate(F):
        ws.cell(8 + k, 5, _short(f["bid"]))
        sv.put(ws, 8 + k, 6, f"={get_column_letter(2 + k)}{c_row}", f["contracted_exact"]).number_format = MWH_FMT
    for rr in range(7, 8 + len(F)):
        ws.cell(rr, 5).font = ws.cell(rr, 6).font = small
    ch = BarChart()
    ch.type, ch.gapWidth = "col", 60
    ch.title = _title2("Each offer vs the remaining volume", "Annual MWh/yr · as entered")
    ch.add_data(Reference(ws, min_col=6, min_row=6, max_row=7 + len(F)), titles_from_data=True)
    ch.set_categories(Reference(ws, min_col=5, min_row=7, max_row=7 + len(F)))
    srs = ch.series[0]
    srs.graphicalProperties.solidFill = "2A7F6F"
    for i, colour in enumerate(["1B2A4A"] + ["2A7F6F", "D4A843", "4F6D8F"][:len(F)]):
        pt = DataPoint(idx=i)
        pt.graphicalProperties.solidFill = colour
        pt.graphicalProperties.line.solidFill = colour
        srs.dPt.append(pt)
    srs.dLbls = DataLabelList()
    srs.dLbls.showVal = True
    srs.dLbls.numFmt = "#,##0"
    for flag in ("showSerName", "showCatName", "showLegendKey", "showPercent"):
        setattr(srs.dLbls, flag, False)
    ch.legend = None
    ch.y_axis.title = _title("MWh/yr", rotate_deg=-90)
    ch.y_axis.numFmt = "#,##0"
    ch.y_axis.majorGridlines = _gridlines()
    ch.y_axis.scaling.min = 0
    for ax in (ch.x_axis, ch.y_axis):
        ax.delete = False
        _tick_font(ax, 8)
    ch.width, ch.height = 11.0, 8.2
    ws.add_chart(ch, f"E{8 + len(F) + 1}")
    _ = _legend

    ws.freeze_panes = None
    page_setup(ws, landscape=True, fit_height=1, area=f"A1:H{last}", center=True,
               margins=(0.35, 0.35, 0.45, 0.5))

    # Existing procurement (applicability is a formula on the forecast year and market)
    year_ref, market_ref = f"{SUMMARY}!$B${rows['year']}", f"{SUMMARY}!$B${rows['market']}"
    we = wb.create_sheet(EX)
    _header(we, 1, ["Type", "Category", "Description", "MWh/yr", "Start year", "End year", "Market",
                    "Status", "Reason (app)", "Applies to forecast year and market"])
    for i, p in enumerate(ex["positions"], 2):
        for c, v in enumerate([p["type"], p["category"], p["description"], p["mwh_per_yr"], p["start_year"],
                               p["end_year"], p["market"], p["status"], p["reason"]], 1):
            we.cell(i, c, v).alignment = _WRAP
        if p["status"] == UNCONFIRMED:
            we.cell(i, 8).fill = _WARN
    if not ex["positions"]:
        we["I2"] = "None entered — ASSUMPTION: no existing procurement, 0 MWh/yr"
        we["I2"].fill = _WARN
        we["I2"].alignment = _WRAP
    for i in range(2, last_ex + 1):
        k = i - 2
        applies = k < len(ex["positions"]) and ex["positions"][k]["applies"]
        sv.put(we, i, 10, f'=IF(AND(D{i}<>"",E{i}<={year_ref},F{i}>={year_ref},OR(G{i}="{ALL_US}",'
                          f'G{i}={market_ref})),"Yes","No")', "Yes" if applies else "No")
        for c in range(1, 11):
            editable(we.cell(i, c)) if c in (2, 4, 5, 6, 7, 8) else None
        we.cell(i, 4).number_format = MWH_FMT
    we["L1"] = "Totals for the forecast year and market"
    we["L1"].font = _B
    for k, (lab, f, v) in enumerate(existing_totals(ex, last_ex), start=2):
        we.cell(k, 12, lab)
        sv.put(we, k, 13, f, v).number_format = MWH_FMT
    note_r = last_ex + 2
    we.cell(note_r, 1, f"Add positions in rows 2–{last_ex} (shaded): Category \"{PHYSICAL}\" or "
                       f"\"{ATTRIBUTE_FINANCIAL}\"; Market an eGRID subregion or \"{ALL_US}\"; Status "
                       "\"Confirmed\" or \"Unconfirmed\". Only Confirmed positions are deducted.").font = \
        Font(italic=True)
    we.merge_cells(start_row=note_r, start_column=1, end_row=note_r, end_column=13)
    we.cell(note_r, 1).alignment = _WRAP
    we.row_dimensions[note_r].height = 30
    for col, w in zip("ABCDEFGHIJKLM", (30, 22, 24, 10, 9, 9, 22, 12, 34, 14, 2, 26, 12)):
        we.column_dimensions[col].width = w
    we.column_dimensions["K"].width = 2
    page_setup(we, landscape=True, title_rows="1:1", area=f"A1:M{note_r}")

    # Source & assumptions (the detail behind the Summary)
    wa = wb.create_sheet("Source & assumptions")
    wa["A1"] = "Source and assumptions"
    wa["A1"].font = Font(bold=True, size=13)
    rr = 3
    for k, v in R["head"]:
        wa.cell(rr, 1, k).font = _B
        # explicit left: numeric values (the forecast year) keep their type but align like the Summary
        wa.cell(rr, 2, v).alignment = Alignment(horizontal="left", vertical="top", wrap_text=True)
        wa.cell(rr, 1).alignment = _WRAP
        wa.row_dimensions[rr].height = text_height(str(v), 90)
        rr += 1
    rr += 1
    if src:
        for k, v in [(f"{LABEL_POST_RETROFIT} (imported, MWh/yr)", src["imported_post_retrofit_electricity_demand_mwh"]),
                     ("On-site generation, self-used (imported, MWh/yr)", src["imported_onsite_generation_mwh"]),
                     (f"{LABEL_GRID_IMPORTS} (imported, MWh/yr)", src["imported_net_grid_demand_mwh"]),
                     (f"{LABEL_GRID_IMPORTS} (imported, kWh/yr)", src["imported_net_grid_demand_kwh"])]:
            wa.cell(rr, 1, k).font = _B
            wa.cell(rr, 1).alignment = _WRAP
            wa.cell(rr, 2, v).number_format = "#,##0.000" if "MWh" in k else "#,##0"
            wa.cell(rr, 2).alignment = Alignment(horizontal="left", vertical="top")
            wa.row_dimensions[rr].height = text_height(k, 40)
            rr += 1
        rr += 1
    for k, v in [("Existing procurement assumption", ex["label"]), ("Existing procurement basis", ex["basis"]),
                 ("Buyer-side Scope 2 gaps (all bids)", "; ".join(s["key_tradeoffs"]["buyer_side_gaps"]) or "none"),
                 ("Key trade-offs (full text)", s["key_tradeoffs"]["headline"])]:
        wa.cell(rr, 1, k).font = _B
        wa.cell(rr, 1).alignment = _WRAP
        wa.cell(rr, 2, v).alignment = _WRAP
        wa.row_dimensions[rr].height = text_height(v, 90)
        rr += 1
    for n_, v in s["key_tradeoffs"]["bids"].items():
        txt = ("Reasons to consider: " + "; ".join(v["reasons_to_consider"]) + ". Evidence gaps: "
               + ("; ".join(_evidence_gaps_all(bids[n_])) or "none identified") + ".")
        wa.cell(rr, 1, n_).font = _B
        wa.cell(rr, 1).alignment = _WRAP
        wa.cell(rr, 2, txt).alignment = _WRAP
        wa.row_dimensions[rr].height = text_height(txt, 90)
        rr += 1
    wa.column_dimensions["A"].width, wa.column_dimensions["B"].width = 40, 90
    page_setup(wa, landscape=False, fit_height=1, area=f"A1:B{rr}")

    # Bids as entered
    wbids = wb.create_sheet("Bids")
    keys = ["name", "synthetic", "developer", "technology", "offtake", "state", "county", "latitude",
            "longitude", "capacity_mw", "annual_generation_mwh", "contracted_share", "term_years", "cod_year",
            "storage_mw", "storage_mwh", "has_generation_profile", "registry", "certs_transferred",
            "retired_for_buyer", "exclusive_claim", "supplier_not_claiming", "vintage_year", "granularity",
            "project_status", "commissioning_date", "ppa_signing_date", "cited_in_financing"]
    _header(wbids, 1, ["Field"] + [b["name"] for b in R["comp"]["bids"]])
    for j, b in enumerate(R["comp"]["bids"], 2):
        for i, k in enumerate(keys, 2):
            v = b["input"].get(k)
            wbids.cell(i, j, "not evidenced" if v is None else v).alignment = Alignment(horizontal="left")
    for i, k in enumerate(keys, 2):
        wbids.cell(i, 1, k.replace("_", " "))
    for col, w in zip("ABC", (26, 40, 40)):
        wbids.column_dimensions[col].width = w
    page_setup(wbids, landscape=False, title_rows="1:1", area=f"A1:{get_column_letter(1 + len(bids))}{len(keys) + 1}")

    # Hourly matching
    wh = wb.create_sheet("Hourly matching")
    _header(wh, 1, ["Bid", "Status", "Buyer load profile (source)", "Generation profile (source)",
                    "Storage dispatch included", "Matched % (no storage)", "Matched % (with storage)", "Detail"])
    for i, f in enumerate(F, 2):
        h = s["hourly_matching"][f["bid"]]
        hmx = bids[f["bid"]]["scope2_accounting"]["proposed_view"]["hourly_matching"]
        for c, v in enumerate([f["bid"], h["label"], hmx["load_basis"], hmx["generation_basis"],
                               "yes" if h.get("storage_dispatch_included") else "no",
                               h.get("matched_pct_no_storage"), h.get("matched_pct_with_storage"), h["detail"]], 1):
            wh.cell(i, c, v).alignment = _WRAP
    for col, w in zip("ABCDEFGH", (30, 24, 32, 32, 11, 11, 11, 50)):
        wh.column_dimensions[col].width = w
    page_setup(wh, landscape=True, title_rows="1:1", area=f"A1:H{1 + len(F)}")

    # Scope 2 evidence checklist
    wc = wb.create_sheet("Scope 2 evidence")
    names = [b["name"] for b in R["comp"]["bids"]]
    _header(wc, 1, ["Item", "View", "Criterion"] + names)
    for i, row in enumerate(result["checklist"], 2):
        for c, v in enumerate([row["item"], row["view"], row["criterion"]] + [row.get(n, "—") for n in names], 1):
            wc.cell(i, c, v).alignment = _WRAP
    for col, w in zip("ABCDE", (16, 16, 48, 48, 48)):
        wc.column_dimensions[col].width = w
    page_setup(wc, landscape=True, title_rows="1:1", area=f"A1:{get_column_letter(3 + len(names))}{1 + len(result['checklist'])}")

    # Co-benefits and grid impact
    wg = wb.create_sheet("Co-benefits & grid impact")
    _header(wg, 1, ["Item"] + names)
    gi_rows = [("Capacity (MW)", "capacity_mw"), ("Bid-stated annual generation (MWh/yr)", "generation"),
               ("Contracted share", "share"), ("AVERT marginal rate (tCO2/MWh)", "marginal"),
               ("Avoided CO2, whole project (t/yr) — ESTIMATE", "avoided_project"),
               ("Avoided CO2, contracted share (t/yr) — ESTIMATE", "avoided_contracted"),
               ("Co-benefit composite (0–100)", "composite")]
    rr = 2
    for lab, k in gi_rows:
        wg.cell(rr, 1, lab)
        for j, f in enumerate(F, 2):
            wg.cell(rr, j, f[k])
        rr += 1
    for d in R["comp"]["bids"][0]["cobenefits"]["assessment"]["dimensions"]:
        wg.cell(rr, 1, f"{d.replace('_', ' ').capitalize()} score (weight "
                       f"{R['comp']['bids'][0]['cobenefits']['assessment']['weights'][d]:.0%})")
        for j, b in enumerate(R["comp"]["bids"], 2):
            wg.cell(rr, j, b["cobenefits"]["assessment"]["dimensions"][d]["score"])
        rr += 1
    for j, b in enumerate(R["comp"]["bids"], 2):
        ov = b["cobenefits"]["overlap_check"]
        wg.cell(rr, j, f"${ov['gross_sum_all_items']:,.0f} gross → ${ov['combined_after_overlap_check']:,.0f} "
                       "after overlap check").alignment = _WRAP
    wg.cell(rr, 1, "Monetised co-benefits (USD/yr)")
    wg.cell(rr + 2, 1, f"Co-benefit data: {s['data_mode']}. Weights: {s['buyer_profile']}.").alignment = _WRAP
    wg.merge_cells(start_row=rr + 2, start_column=1, end_row=rr + 2, end_column=3)
    wg.row_dimensions[rr + 2].height = 30
    for col, w in zip("ABC", (48, 36, 36)):
        wg.column_dimensions[col].width = w
    page_setup(wg, landscape=False, title_rows="1:1", area=f"A1:{get_column_letter(1 + len(names))}{rr + 2}")

    # Sources
    wsrc = wb.create_sheet("Sources")
    fields = ["id", "title", "publisher", "version", "status", "verification", "url"]
    _header(wsrc, 1, fields)
    for i, srow in enumerate(R["comp"]["sources"], 2):
        for c, k in enumerate(fields, 1):
            wsrc.cell(i, c, str(srow.get(k, "") or "")).alignment = _WRAP
    for col, w in zip("ABCDEFG", (16, 40, 24, 18, 12, 40, 40)):
        wsrc.column_dimensions[col].width = w
    page_setup(wsrc, landscape=True, title_rows="1:1", area=f"A1:G{1 + len(R['comp']['sources'])}")

    wb.active = 0
    for w_ in wb.worksheets:
        w_.sheet_view.tabSelected = w_.title == SUMMARY
        w_.sheet_view.showGridLines = w_.title != SUMMARY
    wb.calculation.fullCalcOnLoad = True
    buf = BytesIO()
    wb.save(buf)
    return sv.inject(buf.getvalue())


def _evidence_gaps_all(b: dict) -> list[str]:
    from src.impact_ppa_ui import _evidence_gaps
    return _evidence_gaps(b)


# ── PDF ──────────────────────────────────────────────────────────────────────────

def _font_dir() -> str:
    import matplotlib
    return os.path.join(matplotlib.get_data_path(), "fonts", "ttf")


def _mwh(v) -> str:
    return "—" if v is None else f"{v:,.1f}"


def comparison_pdf(result: dict) -> bytes:
    from fpdf import FPDF
    from fpdf.fonts import FontFace

    R = _rows(result)
    s, src, ex = R["s"], R["src"], R["ex"]
    pdf = FPDF(orientation="P", unit="mm", format="A4")
    fd = _font_dir()
    pdf.add_font("DejaVu", "", os.path.join(fd, "DejaVuSans.ttf"))
    pdf.add_font("DejaVu", "B", os.path.join(fd, "DejaVuSans-Bold.ttf"))
    pdf.set_auto_page_break(True, margin=15)
    pdf.set_margins(14, 14, 14)
    title = result["title"]

    def footer():
        pdf.set_y(-11)
        pdf.set_font("DejaVu", "", 7)
        pdf.set_text_color(120, 120, 120)
        pdf.cell(0, 5, f"Veridis — US buyer comparison · {title[:90]} · page {pdf.page_no()}", align="C")
        pdf.set_text_color(0, 0, 0)
    pdf.footer = footer
    pdf.add_page()
    pdf.set_fill_color(31, 58, 95)
    pdf.rect(0, 0, 210, 22, "F")
    pdf.set_text_color(255, 255, 255)
    pdf.set_font("DejaVu", "B", 13)
    pdf.set_xy(14, 7)
    pdf.cell(0, 8, "VERIDIS — US BUYER COMPARISON (RE PROCUREMENT)")
    pdf.set_text_color(0, 0, 0)
    pdf.set_xy(14, 26)
    pdf.set_font("DejaVu", "B", 11)
    pdf.multi_cell(0, 5.5, title, new_x="LMARGIN", new_y="NEXT")
    pdf.ln(1)
    W = pdf.epw

    def h2(t):
        if pdf.get_y() > pdf.h - 45:          # keep a heading with what follows it
            pdf.add_page()
        pdf.ln(2)
        pdf.set_font("DejaVu", "B", 10.5)
        pdf.set_text_color(31, 58, 95)
        pdf.multi_cell(0, 6, t, new_x="LMARGIN", new_y="NEXT")
        pdf.set_text_color(0, 0, 0)
        pdf.set_font("DejaVu", "", 8)

    def para(t, size=8, fill=None):
        pdf.set_font("DejaVu", "", size)
        if fill:
            pdf.set_fill_color(*fill)
        pdf.multi_cell(0, 4.2, t, fill=bool(fill), new_x="LMARGIN", new_y="NEXT")
        pdf.ln(0.5)

    def table(headers, rows, widths, align=None):
        pdf.set_font("DejaVu", "", 7.4)
        with pdf.table(col_widths=widths, line_height=3.8, text_align=align or "LEFT",
                       headings_style=FontFace(emphasis="BOLD", color=(255, 255, 255), fill_color=(31, 58, 95)),
                       width=W) as t:
            hr = t.row()
            for x in headers:
                hr.cell(x)
            for row in rows:
                tr = t.row()
                for x in row:
                    tr.cell("" if x is None else str(x))
        pdf.ln(1)

    if any(f["synthetic"] for f in R["fit"]):
        para(f"{SYNTHETIC_LABEL}: " + ", ".join(f["bid"] for f in R["fit"] if f["synthetic"]) +
             ". Volumes are as entered in the bid forms (filled once from the demo helper).", 8, (255, 243, 205))

    h2("1 · Source and demand")
    table(["Item", "Value"], R["head"], (38, 62))
    chain, dem = demand_chain(R["comp"]), []
    if src:
        dem += [("Decarb scenario", scenario_ref(src)),
                (f"{LABEL_POST_RETROFIT} (imported)", f"{src['imported_post_retrofit_electricity_demand_mwh']:,.3f}"),
                ("On-site generation, self-used (imported)", f"{src['imported_onsite_generation_mwh']:,.3f}"),
                (chain["original_label"], f"{chain['original']:,.3f} ({src['imported_net_grid_demand_kwh']:,} kWh/yr)")]
    dem += [(LABEL_USED, f"{chain['used']:,.3f}" + (" (OVERRIDDEN by the user)" if chain["overridden"] else "")),
            ("Applicable existing procurement: physical supply", f"{ex['physical_supply_mwh']:,.3f}"),
            ("Applicable existing procurement: attribute-only / financial", f"{ex['attribute_financial_mwh']:,.3f}"),
            *[(lab, f"{v:,.3f}") for lab, v in procurement_lines(chain)]]
    table([f"Demand in {chain['year']} (MWh/yr)", "Value"], dem, (62, 38), align=("LEFT", "RIGHT"))
    para(f"{LABEL_BASIS}: {chain['basis_text']}.")
    para(f"Existing procurement: {ex['label']}. {ex['basis']}",
         fill=(255, 243, 205) if ex["zero_assumption"] or ex["unconfirmed_mwh"] else None)

    h2("2 · Bid fit — annual volume against remaining volume")
    table(["Bid", "Delivery category", "Generation location", "Contracted MWh/yr", f"Coverage ({chain['basis_short']})",
           "Surplus (+) / shortfall (−)"],
          [(f["bid"] + (" [SYNTHETIC]" if f["synthetic"] else ""), f["instrument_category"],
            f["generation_location"], _mwh(f["contracted_mwh_yr"]), f["coverage_label"],
            f"{f['surplus_shortfall_mwh_yr']:+,.1f} ({f['fit']})") for f in R["fit"]],
          (26, 18, 20, 11, 12, 13), align=("LEFT", "LEFT", "LEFT", "RIGHT", "RIGHT", "RIGHT"))
    para("Coverage = contracted MWh/yr ÷ remaining volume, on the basis stated in section 1, shown raw (may exceed 100%); undefined when no "
         "demand remains, in which case the whole bid volume is surplus. Buyer location and generation "
         "location are shown separately.")

    h2("3 · Hourly matching")
    table(["Bid", "Status", "Load / generation profile source", "Storage dispatch"],
          [(f["bid"], s["hourly_matching"][f["bid"]]["label"],
            f"Load: {R['bids'][f['bid']]['scope2_accounting']['proposed_view']['hourly_matching']['load_basis']}; "
            f"generation: {R['bids'][f['bid']]['scope2_accounting']['proposed_view']['hourly_matching']['generation_basis']}",
            "included" if s["hourly_matching"][f["bid"]].get("storage_dispatch_included") else "not included")
           for f in R["fit"]], (24, 18, 44, 14))

    h2("4 · Scope 2 evidence")
    table(["Bid", "ADOPTED (GHG Protocol 2015) instrument qualification", "PROPOSED deliverability", "Additionality"],
          [(f["bid"], f["scope2"], f["deliverability"], f["additionality"]) for f in R["fit"]], (20, 30, 30, 20))
    if s["key_tradeoffs"]["buyer_side_gaps"]:
        para("Buyer-side gaps (all bids): " + "; ".join(s["key_tradeoffs"]["buyer_side_gaps"]))

    h2("5 · Estimated grid impact (ESTIMATE — not a Scope 2 figure)")
    table(["Bid", "AVERT marginal tCO2/MWh", "Avoided tCO2/yr (project)", "Avoided tCO2/yr (contracted share)"],
          [(f["bid"], f"{f['marginal']:.3f}", f"{f['avoided_project']:,.1f}", f"{f['avoided_contracted']:,.1f}")
           for f in R["fit"]], (40, 20, 20, 20), align=("LEFT", "RIGHT", "RIGHT", "RIGHT"))

    h2("6 · Co-benefits")
    dims = list(R["comp"]["bids"][0]["cobenefits"]["assessment"]["dimensions"])
    w0 = R["comp"]["bids"][0]["cobenefits"]["assessment"]["weights"]
    table(["Dimension (weight)"] + [f["bid"] for f in R["fit"]],
          [(f"{d.replace('_', ' ').capitalize()} ({w0[d]:.0%})",
            *[b["cobenefits"]["assessment"]["dimensions"][d]["score"] for b in R["comp"]["bids"]]) for d in dims]
          + [("Composite (0–100)", *[f["composite"] for f in R["fit"]])],
          (40, 30, 30), align=("LEFT", "RIGHT", "RIGHT"))
    para(f"Co-benefit data: {s['data_mode']}. Weights: {s['buyer_profile']}.")

    h2("7 · Key trade-offs")
    para(s["key_tradeoffs"]["headline"])
    for n, v in s["key_tradeoffs"]["bids"].items():
        para(f"{n} — reasons to consider: " + "; ".join(v["reasons_to_consider"]) +
             ". Top evidence gaps: " + ("; ".join(v["top_evidence_gaps"]) or "none identified") + ".")

    h2("8 · Existing procurement positions")
    if ex["positions"]:
        table(["Type", "Category", "MWh/yr", "Term", "Market", "Status", "Applies"],
              [(p["type"], p["category"], _mwh(p["mwh_per_yr"]), f"{p['start_year']}–{p['end_year']}", p["market"],
                p["status"], ("yes — " if p["applies"] else "no — ") + p["reason"]) for p in ex["positions"]],
              (20, 14, 8, 11, 14, 11, 22))
    else:
        para("None entered. The comparison assumes 0 MWh/yr of existing procurement (ASSUMPTION).",
             fill=(255, 243, 205))
    buf = BytesIO()
    pdf.output(buf)
    return buf.getvalue()
