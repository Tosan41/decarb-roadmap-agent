"""
Excel and PDF decision exports of a German buyer comparison (src/de_procurement.run_de_comparison).

Both are rendered from the same result dict as the page. They lead with the remaining
requirement, both offers, annual volume fit, the commercial terms provided, the evidence
gaps and the decision or follow-up each gap affects; hourly matching, Scope 2 evidence,
additionality and co-benefits follow as separate results.

In the workbook the inputs (demand used, forecast year, existing positions, offer delivery
years, contracted volumes, prices) are values; applicability, remaining requirement,
delivery in the forecast year, coverage, surplus / shortfall, fit and indicative annual value
are live formulas carrying the values computed at export, so the file reads correctly
before any recalculation.
"""

from __future__ import annotations

from io import BytesIO

from openpyxl import Workbook
from openpyxl.styles import Alignment, Font, PatternFill
from openpyxl.utils import get_column_letter

from src.de_procurement import ASSUMPTION, CONTRADICTED, EVIDENCE_MISSING, NOT_ASSESSED, PROXY, _sgn
from src.impact_ppa_ui import HOURLY_NOT_ASSESSED, LABEL_GRID_IMPORTS, scenario_ref
from src.output.us_procurement_exports import (
    MWH_FMT, _B, _WARN, _WRAP, _font_dir, _header, _status_text,
)
from src.us_procurement import ALL_EU, ATTRIBUTE_FINANCIAL, PHYSICAL, UNCONFIRMED

SUMMARY, GAPS, EX = "Summary", "Gaps & follow-ups", "Existing procurement"
EXISTING_INPUT_ROWS = 20
OPEN = (NOT_ASSESSED, EVIDENCE_MISSING, CONTRADICTED)
STATUS_FILL = {NOT_ASSESSED: "FDE7D3", EVIDENCE_MISSING: "FFF3CD", CONTRADICTED: "F8D0D0",
               PROXY: "E3ECF7", ASSUMPTION: "FFF3CD"}
EUR_FMT = '#,##0" €"'

RECALC_NOTE = ("Annual volume fit and commercial value: buyer demand used, the forecast year, each offer's "
               "delivery start year, term, contracted MWh/yr and price on this sheet, and the existing "
               "positions on 'Existing procurement'. Remaining requirement, delivery in the forecast year, "
               "coverage, surplus/shortfall, fit, indicative annual value, the decision line and the chart follow.")
FRESH_NOTE = ("Hourly matching, Scope 2 evidence, additionality, co-benefits, system impact, the gap list "
              "and any change to project details (technology, instrument, location, evidence).")


OFFER_LABELS = {
    "name": "Offer name", "technology": "Technology", "instrument": "Instrument",
    "contracted_mwh": "Buyer-contracted volume (MWh/yr)", "delivery_start_year": "Delivery start year",
    "delivery_end_year": "Delivery end year", "term_years": "Contract term (years)",
    "delivery_structure": "Delivery structure", "developer": "Developer / seller", "location": "Project location",
    "region": "Bundesland / region", "bidding_zone": "Bidding zone", "latitude": "Latitude",
    "longitude": "Longitude", "capacity_mw": "Capacity (MW)", "project_output_mwh": "Project output (MWh/yr)",
    "price_eur_mwh": "Price (€/MWh)", "price_basis": "Price basis", "price_notes": "Price notes",
    "demo": "Fictional / demo values", "storage_mw": "Storage power (MW)", "storage_mwh": "Storage energy (MWh)",
    "registry": "HKN registry", "certs_transferred": "HKN transferred to the buyer",
    "cancelled_for_buyer": "HKN cancelled on the buyer's behalf", "exclusive_claim": "Exclusive claim",
    "eeg_market_premium": "Receives EEG market premium", "supplier_not_claiming": "Supplier not claiming attributes",
    "vintage_year": "HKN vintage year", "granularity": "Certificate granularity", "project_status": "Project status",
    "commissioning_date": "Commissioning date", "ppa_signing_date": "PPA signing date",
    "cited_in_financing": "PPA cited in financing", "profile": "Hourly generation profile",
    "profile_name": "Uploaded profile file",
}
PROFILE_TEXT = {"none": "none supplied", "fleet_proxy": "SMARD DE-LU fleet shape — FLEET PROXY", "upload": "uploaded"}
EVIDENCE_FIELDS = ("registry", "certs_transferred", "cancelled_for_buyer", "exclusive_claim", "eeg_market_premium",
                   "supplier_not_claiming", "vintage_year", "granularity", "project_status", "commissioning_date",
                   "ppa_signing_date", "cited_in_financing")
NOT_STATED_FIELDS = ("project_output_mwh", "capacity_mw", "latitude", "longitude", "developer", "location", "region")
# Order in which open gaps are named beside an offer
GAP_ORDER = ["Commercial terms", "Scope 2 evidence (adopted 2015)", "Additionality", "Hourly matching", "Co-benefits"]


def _offer_value(field: str, v):
    if field == "profile":
        return PROFILE_TEXT.get(v, v)
    if isinstance(v, bool):
        return "yes" if v else "no"
    if v is None or v == "" or (field in NOT_STATED_FIELDS and not v):
        return ("not evidenced" if field in EVIDENCE_FIELDS else "not supplied" if field.startswith("price")
                else "not stated" if field in NOT_STATED_FIELDS else "—")
    return v.replace("_", " ") if field == "project_status" else v


def _short(name: str) -> str:
    return name.replace("Fictional ", "").strip()


def _gap_cells(g: dict) -> str:
    return f"{g['area']}: {g['finding']} → {g['follow_up']}"


def _open_gaps(s: dict, bid: str) -> list[dict]:
    return [g for g in s["decision_gaps"] if g["bid"] == bid and g["status"] in OPEN]


def _evidence_needed(s: dict, bid: str, n: int = 3) -> str:
    gs = sorted(_open_gaps(s, bid), key=lambda g: (
        g["status"] != CONTRADICTED, GAP_ORDER.index(g["area"]) if g["area"] in GAP_ORDER else len(GAP_ORDER)))
    if not gs:
        return "No open gaps on the offer as entered — verify the documents behind the entries."
    more = len(gs) - n
    return "; ".join(f"{g['area']} ({g['status']}): {g['finding']}" for g in gs[:n]) + (
        f" (+{more} more on '{GAPS}')" if more > 0 else "")


def _scope2(b: dict) -> str:
    return b["scope2_accounting"]["adopted_view"]["instrument_qualification"]["summary"]


def _deliverability(b: dict, market: str) -> str:
    hm = b["scope2_accounting"]["proposed_view"]["hourly_matching"]
    zone = b["summary"]["generation_location"]["bidding_zone"]
    return (f"Generation in {zone}, load in {market}: {'same' if hm['deliverable'] else 'different'} bidding "
            "zone (PROPOSED view — draft, not adopted)")


def _cob(b: dict) -> str:
    a = b["cobenefits"]["assessment"]
    if a["composite_score"] is None:
        return f"{NOT_ASSESSED} — no co-benefit information supplied"
    missing = [d.replace("_", " ") for d, v in a["dimensions"].items() if v["score"] is None]
    return f"{a['composite_score']:.1f} / 100" + (f" — no information for {', '.join(missing)}" if missing else "") + (
        " — output timing from a FLEET PROXY" if a.get("uses_fleet_proxy") else "")


def _impact(b: dict) -> str:
    si = b["electricity_system"]["system_impact"]
    a = si["method_a_average_factor"]
    txt = f"{a['t_co2e_per_year']:,} tCO₂e/yr (average-factor ESTIMATE, {a['contracted_mwh']:,} MWh)"
    if si.get("method_b_marginal"):
        txt += f"; {si['method_b_marginal']['t_co2e_per_year']:,} t with the user's marginal factor (ASSUMPTION)"
    return txt + " — not a Scope 2 figure"


def _hourly(h: dict) -> str:
    if not h["assessed"]:
        return f"{HOURLY_NOT_ASSESSED} — {h['detail']}" + (
            " (generation shape selected: FLEET PROXY)" if h.get("generation_profile_is_proxy") else "")
    return f"{h['label']} ({h['detail']})"


def _head(result: dict) -> list[tuple]:
    comp = result["comparison"]
    s = comp["procurement_summary"]
    src = comp.get("source_scenario")
    rule = comp["deliverability_rule"]
    rows = [
        ("Decarb scenario ID", scenario_ref(src) if src else "— (manual entry, no scenario)"),
        ("Mode", s["mode_label"] + (f" — {s['demo_label']}" if s["demo"] else "")),
        ("Demand source", s["demand_source"]),
        ("Scenario basis", f"{src['scenario']} — {s['forecast_basis']}" if src else "manual entry"),
        ("Client / buyer", comp["buyer"]["name"]),
        ("Buyer location (load)", s["buyer_location"]),
        ("Buyer market (bidding zone)", s["market"]),
        ("Forecast year", s["forecast_year"]),
        ("Units", s["units"]),
        ("Time resolution", s["time_resolution"]),
        (s["original_demand_label"] + " (original)", round(s["original_demand_mwh"], 3)),
        ("Buyer demand used in this comparison", round(s["buyer_demand_exact_mwh"], 3)),
        ("Demand override", "yes — the user changed the imported value" if s["demand_overridden"]
         else ("no — as imported" if src else "manual entry")),
        ("Deliverability rule (proposed view)", f"{rule['name']} [{rule['status']}]"),
        ("Offer volumes", s["bid_sizing"]["note"]),
        ("Offer data", s["data_mode"]),
        ("Scope 2 certificate-vintage check year", comp["buyer"]["reporting_year"]),
        ("Co-benefit weights", f"{s['buyer_profile']}: " + ", ".join(
            f"{d.replace('_', ' ')} {w:.0%}" for d, w in s["weights_applied"].items())),
        ("Generated", result["generated"]),
    ]
    if src:
        rows.insert(4, ("Imported buyer location", src["imported_location"]))
    if src and src.get("sites_not_in_bidding_zone"):
        rows.append(("Sites outside DE-LU (not included)", ", ".join(src["sites_not_in_bidding_zone"])))
    return rows


# ── Excel ───────────────────────────────────────────────────────────────────────

def comparison_workbook(result: dict) -> bytes:
    from openpyxl.chart import BarChart, Reference
    from openpyxl.chart.label import DataLabelList
    from openpyxl.chart.marker import DataPoint

    from openpyxl.worksheet.pagebreak import Break

    from src.output.excel_charts import _gridlines, _tick_font, _title, _title2
    from src.output.xlsx_support import SavedValues, page_setup, text_height

    comp = result["comparison"]
    s = comp["procurement_summary"]
    src = comp.get("source_scenario")
    ex = s["existing_procurement"]
    F = s["bid_fit"]
    bids = {b["name"]: b for b in comp["bids"]}
    terms = s["commercial_terms"]
    sv = SavedValues()
    wb = Workbook()
    ws = wb.active
    ws.title = SUMMARY
    W = {"A": 34, "B": 38, "C": 38, "D": 2, "E": 24, "F": 13, "G": 11, "H": 11}
    for col, w in W.items():
        ws.column_dimensions[col].width = w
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
    if s["demo"]:
        ws["A2"] = f"{s['demo_label']}: " + ", ".join(f["bid"] for f in F if f["demo"])
        ws["A2"].fill, ws["A2"].font = _WARN, Font(bold=True, size=10)
        ws.merge_cells("A2:H2")

    # 1 · Remaining requirement
    r = 4
    label(r, "1 · Remaining requirement (MWh/yr)", True, 12)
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
                                          text_height(str(saved if formula else value), W["B"], 10))
        rows[key] = r
        r += 1
        return c

    kv("id", "Decarb scenario ID", scenario_ref(src) if src else "— (manual entry, no scenario)", bold=True)
    kv("market", "Buyer market (bidding zone of the load)", s["market"], edit=True)
    kv("year", "Forecast year", s["forecast_year"], edit=True)
    kv("orig", s["original_demand_label"] + " (original)", s["original_demand_mwh"], fmt="#,##0.000")
    used = s["buyer_demand_exact_mwh"]
    kv("used", "Buyer demand used in this comparison", used, fmt="#,##0.000", edit=True)
    ov_v = (f"Overridden — original {s['original_demand_mwh']:,.3f} MWh/yr" if s["demand_overridden"]
            else "As imported") if src else "Manual entry"
    if src:
        kv("override", "Demand override", formula=(f'=IF(ABS(B{rows["used"]}-B{rows["orig"]})>0.0005,'
                                                   f'"Overridden — original "&TEXT(B{rows["orig"]},"#,##0.000")'
                                                   f'&" MWh/yr","As imported")'), saved=ov_v)
    last_ex = max(len(ex["positions"]), EXISTING_INPUT_ROWS) + 1
    q = f"'{EX}'"
    rng = lambda col: f"{q}!${col}$2:${col}${last_ex}"      # noqa: E731
    kv("existing", "Existing procurement applicable to the year and market", formula=f"={q}!$M$2",
       saved=ex["applicable_mwh"], fmt=MWH_FMT)
    st = kv("status", "Existing procurement — status",
            formula=(f'=IF(COUNT({rng("D")})=0,"None entered — ASSUMPTION: 0 MWh/yr",'
                     f'IF({q}!$M$2=0,"0 MWh/yr — no entered position covers the forecast year and market",'
                     f'TEXT({q}!$M$2,"#,##0.0")&" MWh/yr applicable: physical "&TEXT({q}!$M$3,"#,##0.0")&'
                     f'", attribute-only/financial "&TEXT({q}!$M$4,"#,##0.0")&'
                     f'IF({q}!$M$5>0,"; "&TEXT({q}!$M$5,"#,##0.0")&" UNCONFIRMED","; all confirmed")))'),
            saved=_status_text(ex))
    if ex["zero_assumption"] or ex["unconfirmed_mwh"]:
        st.fill = _WARN
    remaining = s["remaining_volume_to_procure_mwh_exact"]
    rem_c = kv("rem", "Remaining requirement to procure", formula=f"=MAX(B{rows['used']}-B{rows['existing']},0)",
               saved=remaining, fmt=MWH_FMT, bold=True)
    rem_c.fill = PatternFill("solid", fgColor="DDEDE9")
    rem = f"$B${rows['rem']}"
    year = f"$B${rows['year']}"
    r += 1

    # 2 · Offers side by side
    label(r, "2 · Offers, annual volume fit and commercial terms", True, 12)
    ws.merge_cells(start_row=r, start_column=1, end_row=r, end_column=3)
    r += 1
    _header(ws, r, ["", *[f["bid"] for f in F]])
    ws.row_dimensions[r].height = 30
    r += 1
    fr = {}

    def bid_row(key, text, values, bold=False, fmt=None, size=10, edit=False, fills=None):
        nonlocal r
        label(r, text, bold)
        h = text_height(text, W["A"], 10)
        for j, v in enumerate(values, start=2):
            if isinstance(v, tuple):
                c = sv.put(ws, r, j, v[0], v[1])
                shown = v[1]
            else:
                c = ws.cell(r, j, v)
                shown = v
            c.font = Font(bold=bold, size=size)
            c.alignment = Alignment(wrap_text=True, vertical="top",
                                    horizontal="left")
            if fmt:
                c.number_format = fmt
            if edit:
                editable(c)
            if fills and fills[j - 2]:
                c.fill = PatternFill("solid", fgColor=fills[j - 2])
            if isinstance(shown, str):
                h = max(h, text_height(shown, W["B"], size))
        ws.row_dimensions[r].height = h
        fr[key] = r
        r += 1

    def sub(text):
        nonlocal r
        ws.cell(r, 1, text).font = Font(italic=True, bold=True, size=9, color="5E6B7E")
        ws.merge_cells(start_row=r, start_column=1, end_row=r, end_column=3)
        r += 1

    bid_row("demo", "Illustrative / fictional values?",
            ["YES — ILLUSTRATIVE / FICTIONAL, not a real offer" if f["demo"] else "No — as entered" for f in F],
            bold=True, fills=["FFF3CD" if f["demo"] else None for f in F])
    bid_row("instr", "Technology · instrument", [f"{f['technology']} · {f['instrument']}" for f in F])
    bid_row("delivery", "Delivery structure · category", [f"{f['delivery_structure']} · {f['instrument_category']}"
                                                         for f in F])
    bid_row("loc", "Project location (bidding zone)", [f["generation_location"] for f in F])
    bid_row("start", "Delivery start year", [f["delivery_start_year"] if f["delivery_start_year"] is not None
                                             else "not stated" for f in F], edit=True, fmt="0")
    bid_row("term", "Contract term (years)", [f["term_years"] for f in F], edit=True, fmt="0")
    s_r, t_r = fr["start"], fr["term"]
    dl = []
    for j, f in enumerate(F, start=2):
        c = get_column_letter(j)
        dl.append((f'=IF(ISNUMBER({c}{s_r}),IF(AND({c}{s_r}<={year},{year}<={c}{s_r}+{c}{t_r}-1),"yes","no"),'
                   f'"not stated")', f["delivers_in_forecast_year"]))
    bid_row("delivers", "Delivers in the forecast year?", dl, bold=True)
    bid_row("contracted", "Contracted volume, as offered (MWh/yr)", [f["contracted_exact"] for f in F], True,
            "#,##0.000", edit=True)
    c_r, d_r = fr["contracted"], fr["delivers"]
    vols, cov, sur, fit = [], [], [], []
    for j, f in enumerate(F, start=2):
        c = get_column_letter(j)
        v = f["volume_in_forecast_year_mwh"]
        d = v - remaining
        vols.append((f'=IF({c}{d_r}="no",0,{c}{c_r})', v))
        cov.append((f'=IF({rem}=0,"undefined",{c}{c_r + 1}/{rem})', "undefined" if remaining == 0 else v / remaining))
        sur.append((f"={c}{c_r + 1}-{rem}", d))
        fit.append((f'=IF(ROUND({c}{c_r + 3},1)>0,"surplus",IF(ROUND({c}{c_r + 3},1)<0,"shortfall","matches"))',
                    f["fit"]))
    bid_row("vol", "Volume in the forecast year (MWh/yr)", vols, True, MWH_FMT)
    bid_row("coverage", "Annual coverage of the remaining requirement", cov, True, "0.0%")
    bid_row("surplus", "Surplus (+) / shortfall (−), MWh/yr", sur, True, "+#,##0.0;−#,##0.0;0.0")
    bid_row("fit", "Annual volume fit", fit, True)
    sub("Commercial terms provided")
    bid_row("price", "Price (€/MWh)", [terms[f["bid"]]["price_eur_mwh"] if terms[f["bid"]]["price_eur_mwh"] is not None
                                      else "not supplied" for f in F], edit=True, fmt="#,##0.00")
    bid_row("basis", "Price basis", [terms[f["bid"]]["price_basis"] for f in F])
    p_r, v_r = fr["price"], fr["vol"]
    val = []
    for j, f in enumerate(F, start=2):
        c = get_column_letter(j)
        v = terms[f["bid"]]["indicative_annual_value_eur"]
        val.append((f'=IF(ISNUMBER({c}{p_r}),{c}{p_r}*{c}{v_r},"not assessed — price not supplied")',
                    "not assessed — price not supplied" if v is None else v))
    bid_row("value", "Indicative annual value, forecast year (€/yr; before fees)", val, fmt=EUR_FMT,
            fills=[STATUS_FILL[NOT_ASSESSED] if terms[f["bid"]]["price_eur_mwh"] is None else None for f in F])
    page_break = r - 1
    _header(ws, r, ["", *[f["bid"] for f in F]])        # offer names again: this block prints on page 2
    ws.row_dimensions[r].height = 30
    r += 1
    sub("Separate results — shown side by side, never combined into one score")
    hm = s["hourly_matching"]
    bid_row("hourly", "Hourly matching", [_hourly(hm[f["bid"]]) for f in F], size=9,
            fills=[STATUS_FILL[NOT_ASSESSED] if not hm[f["bid"]]["assessed"] else
                   STATUS_FILL[PROXY] if hm[f["bid"]].get("generation_profile_is_proxy") else None for f in F])
    bid_row("scope2", "Scope 2 evidence (GHG Protocol 2015 instrument criteria)",
            [_scope2(bids[f["bid"]]) for f in F], size=9)
    bid_row("deliv", "Deliverability (PROPOSED view)", [_deliverability(bids[f["bid"]], s["market"]) for f in F], size=9)
    bid_row("addl", "Additionality", [bids[f["bid"]]["electricity_system"]["additionality"]["conclusion"] for f in F],
            size=9)
    bid_row("cob", "Co-benefits (composite 0–100)", [_cob(bids[f["bid"]]) for f in F], size=9)
    bid_row("impact", "Estimated system impact (ESTIMATE)", [_impact(bids[f["bid"]]) for f in F], size=9)
    bid_row("evidence", "Evidence still needed (most material first)", [_evidence_needed(s, f["bid"]) for f in F],
            size=9)
    r += 1

    # Decision at hand (row 3): live over the table, saved with its value at export
    parts_f = []
    for j, f in enumerate(F, start=2):
        c = get_column_letter(j)
        nm = f["bid"].replace('"', '""')
        parts_f.append(f'"{nm} covers "&IF(ISNUMBER({c}{fr["coverage"]}),TEXT({c}{fr["coverage"]},"0.0%"),'
                       f'{c}{fr["coverage"]})&" ("&TEXT({c}{fr["surplus"]},"+#,##0.0;−#,##0.0;0.0")&" MWh/yr, "'
                       f'&{c}{fr["fit"]}&")"')
    n_open = sum(1 for g in s["decision_gaps"] if g["status"] in OPEN)
    tail = f". Evidence still needed: {n_open} open items, listed under evidence gaps."
    dec_f = (f'="Decision at hand: which offer, if either, to take forward for "&TEXT({rem},"#,##0.0")&'
             f'" MWh/yr of remaining requirement ("&$B${rows["market"]}&", "&{year}&"). "&'
             + '&"; "&'.join(parts_f) + f'&"{tail}"')
    dec_v = s["decision_at_hand"]
    dc = sv.put(ws, 3, 1, dec_f, dec_v)
    dc.font = Font(bold=True, size=10)
    dc.alignment = _WRAP
    dc.fill = PatternFill("solid", fgColor="F6EDD3")
    ws.merge_cells("A3:H3")
    ws.row_dimensions[3].height = text_height(dec_v, sum(W.values()) - 6, 10)

    # 3 · Trade-off
    label(r, "3 · Trade-off (written at export)", True, 12)
    r += 1
    trade = s["key_tradeoffs"]["headline"]
    ws.cell(r, 1, trade).alignment = _WRAP
    ws.cell(r, 1).font = Font(size=10)
    ws.merge_cells(start_row=r, start_column=1, end_row=r, end_column=8)
    ws.row_dimensions[r].height = text_height(trade, sum(W.values()), 10)
    r += 2
    for hd, note in (("What recalculates in Excel", RECALC_NOTE), ("What needs a fresh app run", FRESH_NOTE)):
        label(r, hd, True, 10)
        ws.cell(r, 2, note).alignment = _WRAP
        ws.cell(r, 2).font = Font(italic=True, size=9)
        ws.merge_cells(start_row=r, start_column=2, end_row=r, end_column=8)
        ws.row_dimensions[r].height = text_height(note, sum(W.values()) - W["A"], 9)
        r += 1
    last = r - 1

    # Chart: volume in the forecast year vs the remaining requirement
    ws["E5"] = "Annual volume fit, forecast year (MWh/yr)"
    ws["E5"].font = Font(bold=True, size=10)
    ws["E6"], ws["F6"] = "Item", "MWh/yr"
    for c in ("E6", "F6"):
        ws[c].font = Font(bold=True, size=9)
    ws["E7"] = "Remaining requirement"
    sv.put(ws, 7, 6, f"={rem}", remaining).number_format = MWH_FMT
    for k, f in enumerate(F):
        ws.cell(8 + k, 5, f"Offer {'AB'[k]}")
        sv.put(ws, 8 + k, 6, f"={get_column_letter(2 + k)}{fr['vol']}",
               f["volume_in_forecast_year_mwh"]).number_format = MWH_FMT
    for rr in range(7, 8 + len(F)):
        ws.cell(rr, 5).font = ws.cell(rr, 6).font = Font(size=9)
    ws.cell(8 + len(F), 5, "Offer A / B = the columns of section 2").font = Font(italic=True, size=8)
    ch = BarChart()
    ch.type, ch.gapWidth = "col", 60
    ch.title = _title2("Each offer vs the remaining requirement", f"MWh/yr in {s['forecast_year']} · as offered")
    ch.add_data(Reference(ws, min_col=6, min_row=6, max_row=7 + len(F)), titles_from_data=True)
    ch.set_categories(Reference(ws, min_col=5, min_row=7, max_row=7 + len(F)))
    srs = ch.series[0]
    for i, colour in enumerate(["1B2A4A", "2A7F6F", "D4A843"][:1 + len(F)]):
        pt = DataPoint(idx=i)
        pt.graphicalProperties.solidFill = colour
        pt.graphicalProperties.line.solidFill = colour
        srs.dPt.append(pt)
    srs.dLbls = DataLabelList()
    srs.dLbls.showVal = True
    srs.dLbls.numFmt = "#,##0.0"
    for flag in ("showSerName", "showCatName", "showLegendKey", "showPercent"):
        setattr(srs.dLbls, flag, False)
    ch.legend = None
    ch.y_axis.title = _title("MWh/yr", rotate_deg=-90)
    ch.y_axis.numFmt = "#,##0"
    ch.y_axis.majorGridlines = _gridlines()
    ch.y_axis.scaling.min = 0
    for ax in (ch.x_axis, ch.y_axis):
        ax.delete = False
        _tick_font(ax, 9)
    ch.width, ch.height = 11.0, 8.2
    ws.add_chart(ch, f"E{8 + len(F) + 2}")
    # Two A4 pages at a readable size: requirement, offers, fit and commercial terms with the chart, then
    # the separate results. Excel ignores manual breaks under fit-to-page, so this sheet uses a fixed scale.
    page_setup(ws, landscape=True, area=f"A1:H{last}", center=True, paper=9, margins=(0.35, 0.35, 0.45, 0.5))
    ws.sheet_properties.pageSetUpPr.fitToPage = False
    ws.page_setup.fitToWidth = ws.page_setup.fitToHeight = None
    ws.page_setup.scale = 74
    ws.row_breaks.append(Break(id=page_break))

    # Gaps & follow-ups
    wgp = wb.create_sheet(GAPS)
    wgp["A1"] = "Evidence gaps and the decision each affects (written at export)"
    wgp["A1"].font = Font(bold=True, size=13)
    wgp.merge_cells("A1:F1")
    _header(wgp, 3, ["Offer", "Result", "Status", "Finding", "Decision it affects", "Follow-up"])
    widths = (26, 20, 14, 46, 38, 38)
    for i, g in enumerate(s["decision_gaps"], 4):
        vals = [g["bid"], g["area"], g["status"], g["finding"], g["decision_affected"], g["follow_up"]]
        for c, v in enumerate(vals, 1):
            cell = wgp.cell(i, c, v)
            cell.alignment = _WRAP
            cell.font = Font(size=9, bold=c == 3)
        if g["status"] in STATUS_FILL:
            wgp.cell(i, 3).fill = PatternFill("solid", fgColor=STATUS_FILL[g["status"]])
        wgp.row_dimensions[i].height = max(text_height(str(v), w, 9) for v, w in zip(vals, widths))
    for col, w in zip("ABCDEF", widths):
        wgp.column_dimensions[col].width = w
    end = 3 + len(s["decision_gaps"])
    note = ("Status: not assessed = an input is missing (price, hourly data, co-benefit information); evidence "
            "missing = a Scope 2 or additionality criterion is not evidenced; contradicted = the evidence fails "
            "the criterion; assessed with a proxy = a fleet-average generation shape was used; assumption = a "
            "value was assumed.")
    wgp.cell(end + 2, 1, note).font = Font(italic=True, size=9)
    wgp.cell(end + 2, 1).alignment = _WRAP
    wgp.merge_cells(start_row=end + 2, start_column=1, end_row=end + 2, end_column=6)
    wgp.row_dimensions[end + 2].height = text_height(note, sum(widths), 9)
    page_setup(wgp, landscape=True, fit_width=1, title_rows="3:3", area=f"A1:F{end + 2}", paper=9)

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
        sv.put(we, i, 10, f'=IF(AND(D{i}<>"",E{i}<={year_ref},F{i}>={year_ref},OR(G{i}="{ALL_EU}",'
                          f'G{i}={market_ref})),"Yes","No")', "Yes" if applies else "No")
        for c in (2, 4, 5, 6, 7, 8):
            editable(we.cell(i, c))
        we.cell(i, 4).number_format = MWH_FMT
    we["L1"] = "Totals for the forecast year and market"
    we["L1"].font = _B
    for k, (lab, fm, v) in enumerate([
            ("Applicable (MWh/yr)", f'=SUMIFS($D$2:$D${last_ex},$J$2:$J${last_ex},"Yes")', ex["applicable_mwh"]),
            ("  physical supply", f'=SUMIFS($D$2:$D${last_ex},$J$2:$J${last_ex},"Yes",$B$2:$B${last_ex},"{PHYSICAL}")',
             ex["physical_supply_mwh"]),
            ("  attribute-only / financial", f'=SUMIFS($D$2:$D${last_ex},$J$2:$J${last_ex},"Yes",$B$2:$B${last_ex},'
                                            f'"{ATTRIBUTE_FINANCIAL}")', ex["attribute_financial_mwh"]),
            ("  UNCONFIRMED", f'=SUMIFS($D$2:$D${last_ex},$J$2:$J${last_ex},"Yes",$H$2:$H${last_ex},"{UNCONFIRMED}")',
             ex["unconfirmed_mwh"])], start=2):
        we.cell(k, 12, lab)
        sv.put(we, k, 13, fm, v).number_format = MWH_FMT
    note_r = last_ex + 2
    we.cell(note_r, 1, f"Add positions in rows 2–{last_ex} (shaded): Category \"{PHYSICAL}\" or "
                       f"\"{ATTRIBUTE_FINANCIAL}\"; Market a bidding zone (e.g. DE-LU) or \"{ALL_EU}\"; Status "
                       "\"Confirmed\" or \"Unconfirmed\". Unconfirmed positions are deducted but flagged.").font = \
        Font(italic=True)
    we.merge_cells(start_row=note_r, start_column=1, end_row=note_r, end_column=13)
    we.cell(note_r, 1).alignment = _WRAP
    we.row_dimensions[note_r].height = 30
    for col, w in zip("ABCDEFGHIJKLM", (30, 22, 24, 10, 9, 9, 24, 12, 34, 14, 2, 26, 12)):
        we.column_dimensions[col].width = w
    page_setup(we, landscape=True, fit_width=1, title_rows="1:1", area=f"A1:M{note_r}", paper=9)

    # Source & assumptions
    wa = wb.create_sheet("Source & assumptions")
    wa["A1"] = "Source, data and assumptions"
    wa["A1"].font = Font(bold=True, size=13)
    rr = 3
    for k, v in _head(result):
        wa.cell(rr, 1, k).font = _B
        wa.cell(rr, 1).alignment = _WRAP
        c = wa.cell(rr, 2, v)
        # explicit left: numeric values (forecast year, MWh) keep their type but align like the Summary
        c.alignment = Alignment(horizontal="left", vertical="top", wrap_text=True)
        if isinstance(v, float):
            c.number_format = "#,##0.000"
        wa.row_dimensions[rr].height = max(text_height(str(v), 90), text_height(k, 40))
        rr += 1
    rr += 1
    if src:
        for k, v in [("Post-retrofit electricity demand (imported, MWh/yr)", src["imported_post_retrofit_electricity_demand_mwh"]),
                     ("On-site generation, self-used (imported, MWh/yr)", src["imported_onsite_generation_mwh"]),
                     (f"{LABEL_GRID_IMPORTS} (imported, kWh/yr)", src["imported_net_grid_demand_kwh"])]:
            wa.cell(rr, 1, k).font = _B
            wa.cell(rr, 1).alignment = _WRAP
            wa.cell(rr, 2, v).number_format = "#,##0.0" if "MWh" in k else "#,##0"
            wa.cell(rr, 2).alignment = Alignment(horizontal="left", vertical="top")
            wa.row_dimensions[rr].height = text_height(k, 40)
            rr += 1
        rr += 1
    for k, v in [("Existing procurement assumption", ex["label"]), ("Existing procurement basis", ex["basis"]),
                 ("Buyer-side Scope 2 gaps (all offers)", "; ".join(s["key_tradeoffs"]["buyer_side_gaps"]) or "none"),
                 ("Key trade-offs (full text)", s["key_tradeoffs"]["headline"])]:
        wa.cell(rr, 1, k).font = _B
        wa.cell(rr, 1).alignment = _WRAP
        wa.cell(rr, 2, v).alignment = _WRAP
        wa.row_dimensions[rr].height = text_height(v, 90)
        rr += 1
    for n_, v in s["key_tradeoffs"]["bids"].items():
        txt = ("Reasons to consider: " + "; ".join(v["reasons_to_consider"]) + ". Generation profile: "
               + s["hourly_matching"][n_]["generation_profile"] + ".")
        wa.cell(rr, 1, n_).font = _B
        wa.cell(rr, 1).alignment = _WRAP
        wa.cell(rr, 2, txt).alignment = _WRAP
        wa.row_dimensions[rr].height = max(text_height(txt, 90), text_height(n_, 40))
        rr += 1
    wa.column_dimensions["A"].width, wa.column_dimensions["B"].width = 40, 90
    page_setup(wa, landscape=False, fit_height=1, area=f"A1:B{rr}", paper=9)

    # Offers as entered (or the illustrative bids' key data)
    wo = wb.create_sheet("Offers")
    names = [b["name"] for b in comp["bids"]]
    _header(wo, 1, ["Field"] + names)
    if all(b.get("input") for b in comp["bids"]):
        keys = [k for k in comp["bids"][0]["input"] if k in OFFER_LABELS]
        rows_o = [(OFFER_LABELS[k], [_offer_value(k, b["input"].get(k)) for b in comp["bids"]]) for k in keys]
        rows_o += [(f"Co-benefit rating — {d.replace('_', ' ')}",
                    [x if (x := b["input"]["cobenefit_ratings"].get(d)) is not None else "not supplied"
                     for b in comp["bids"]])
                   for d in comp["bids"][0]["cobenefits"]["assessment"]["dimensions"]]
    else:
        keys = ["developer", "technology", "instrument", "capacity_mw", "annual_generation_mwh",
                "contracted_share", "contracted_annual_mwh", "contract_term_years"]
        rows_o = [(k.replace("_", " ").replace("mwh", "MWh").replace("mw", "MW").capitalize()
                   .replace("mwh", "MWh").replace(" mw", " MW"), [b["summary"].get(k) for b in comp["bids"]]) for k in keys]
        rows_o += [("Generation location", [f"{b['summary']['generation_location']['name']}, "
                                            f"{b['summary']['generation_location']['region']}" for b in comp["bids"]]),
                   ("Generation profile", [hm[n]["generation_profile"] for n in names]),
                   ("Data label", [b["data_label"] for b in comp["bids"]])]
    for i, (k, vals) in enumerate(rows_o, 2):
        wo.cell(i, 1, k).alignment = Alignment(horizontal="left", vertical="top", wrap_text=True)
        for j, v in enumerate(vals, 2):
            wo.cell(i, j, "not stated" if v is None else v).alignment = Alignment(horizontal="left", vertical="top", wrap_text=True)
        wo.row_dimensions[i].height = max([text_height(str(v), 40) for v in vals] + [text_height(k, 40)])
    for col, w in zip("ABC", (42, 42, 42)):
        wo.column_dimensions[col].width = w
    page_setup(wo, landscape=False, fit_width=1, title_rows="1:1", area=f"A1:C{len(rows_o) + 1}", paper=9)

    # Hourly matching
    wh = wb.create_sheet("Hourly matching")
    _header(wh, 1, ["Offer", "Status", "Buyer load profile (source)", "Generation profile (source)",
                    "Fleet proxy?", "Matched % (no storage)", "Matched % (with storage)", "Detail"])
    for i, f in enumerate(F, 2):
        h = hm[f["bid"]]
        hmx = bids[f["bid"]]["scope2_accounting"]["proposed_view"]["hourly_matching"]
        vals = [f["bid"], h["label"], hmx["load_basis"], h["generation_profile"],
                "YES — PROXY" if h.get("generation_profile_is_proxy") else "no",
                h.get("matched_pct_no_storage"), h.get("matched_pct_with_storage"), h["detail"]]
        for c, v in enumerate(vals, 1):
            wh.cell(i, c, "—" if v is None else v).alignment = _WRAP
        wh.row_dimensions[i].height = max(text_height(str(v), w) for v, w in
                                          zip(vals, (28, 24, 32, 32, 10, 10, 10, 44)))
    for col, w in zip("ABCDEFGH", (28, 24, 32, 32, 10, 10, 10, 44)):
        wh.column_dimensions[col].width = w
    page_setup(wh, landscape=True, fit_width=1, title_rows="1:1", area=f"A1:H{1 + len(F)}", paper=9)

    # Scope 2 evidence checklist
    wc = wb.create_sheet("Scope 2 evidence")
    _header(wc, 1, ["Item", "View", "Criterion"] + names)
    for i, row in enumerate(result["checklist"], 2):
        vals = [row["item"], row["view"], row["criterion"]] + [row.get(n, "—") for n in names]
        for c, v in enumerate(vals, 1):
            wc.cell(i, c, v).alignment = _WRAP
        wc.row_dimensions[i].height = max(text_height(str(v), w) for v, w in zip(vals, (16, 14, 46, 46, 46)))
    for col, w in zip("ABCDE", (16, 14, 46, 46, 46)):
        wc.column_dimensions[col].width = w
    page_setup(wc, landscape=True, fit_width=1, title_rows="1:1",
               area=f"A1:{get_column_letter(3 + len(names))}{1 + len(result['checklist'])}", paper=9)

    # Co-benefits and system impact
    wg = wb.create_sheet("Co-benefits & impact")
    _header(wg, 1, ["Item"] + names)
    a0 = comp["bids"][0]["cobenefits"]["assessment"]
    rg = 2
    for d in a0["dimensions"]:
        wg.cell(rg, 1, f"{d.replace('_', ' ').capitalize()} score (weight {a0['weights'][d]:.0%})")
        for j, b in enumerate(comp["bids"], 2):
            v = b["cobenefits"]["assessment"]["dimensions"][d]
            wg.cell(rg, j, "not supplied" if v["score"] is None else
                    f"{v['score']:.1f} — FLEET PROXY (output timing)" if v.get("fleet_proxy") else v["score"]).alignment = Alignment(horizontal="left")
        rg += 1
    lines = [("Composite (0–100)", [_cob(b) for b in comp["bids"]]),
             ("Monetised co-benefits (EUR/yr)", [
                 (f"{b['cobenefits']['overlap_check']['gross_sum_all_items']:,.0f} gross → "
                  f"{b['cobenefits']['overlap_check']['combined_after_overlap_check']:,.0f} after overlap check")
                 if b["cobenefits"]["overlap_check"]["gross_sum_all_items"] else "none supplied" for b in comp["bids"]]),
             ("System impact (ESTIMATE)", [_impact(b) for b in comp["bids"]]),
             ("Open items", ["; ".join(b["electricity_system"]["system_impact"]["open_items"]) or "—"
                             for b in comp["bids"]])]
    for lab, vals in lines:
        wg.cell(rg, 1, lab).alignment = _WRAP
        for j, v in enumerate(vals, 2):
            wg.cell(rg, j, v).alignment = _WRAP
        wg.row_dimensions[rg].height = max(text_height(str(v), 40) for v in vals)
        rg += 1
    for col, w in zip("ABC", (40, 42, 42)):
        wg.column_dimensions[col].width = w
    page_setup(wg, landscape=False, fit_width=1, title_rows="1:1", area=f"A1:C{rg - 1}", paper=9)

    # Sources
    wsrc = wb.create_sheet("Sources")
    fields = ["id", "title", "publisher", "version", "status", "verification", "url"]
    _header(wsrc, 1, fields)
    for i, srow in enumerate(comp["sources"], 2):
        vals = [str(srow.get(k, "") or "") for k in fields]
        for c, v in enumerate(vals, 1):
            wsrc.cell(i, c, v).alignment = _WRAP
        wsrc.row_dimensions[i].height = max(text_height(v, w) for v, w in zip(vals, (16, 40, 24, 16, 12, 36, 40)))
    for col, w in zip("ABCDEFG", (16, 40, 24, 16, 12, 36, 40)):
        wsrc.column_dimensions[col].width = w
    page_setup(wsrc, landscape=True, fit_width=1, title_rows="1:1", area=f"A1:G{1 + len(comp['sources'])}", paper=9)

    wb.active = 0
    for w_ in wb.worksheets:
        w_.sheet_view.tabSelected = w_.title == SUMMARY
        if s["demo"]:                       # every printed page carries the demo label
            w_.oddHeader.center.text, w_.oddHeader.center.size = s["demo_label"], 8
        w_.sheet_view.showGridLines = w_.title != SUMMARY
    wb.calculation.fullCalcOnLoad = True
    buf = BytesIO()
    wb.save(buf)
    return sv.inject(buf.getvalue())


# ── PDF ─────────────────────────────────────────────────────────────────────────

def _m(v) -> str:
    return "—" if v is None else f"{v:,.1f}"


def comparison_pdf(result: dict) -> bytes:
    import os

    from fpdf import FPDF
    from fpdf.fonts import FontFace

    comp = result["comparison"]
    s = comp["procurement_summary"]
    src = comp.get("source_scenario")
    ex = s["existing_procurement"]
    F = s["bid_fit"]
    bids = {b["name"]: b for b in comp["bids"]}
    terms = s["commercial_terms"]
    hm = s["hourly_matching"]
    pdf = FPDF(orientation="P", unit="mm", format="A4")
    fd = _font_dir()
    pdf.add_font("DejaVu", "", os.path.join(fd, "DejaVuSans.ttf"))
    pdf.add_font("DejaVu", "B", os.path.join(fd, "DejaVuSans-Bold.ttf"))
    pdf.set_auto_page_break(True, margin=15)
    pdf.set_margins(14, 14, 14)
    title = result["title"]

    def footer():
        pdf.set_y(-13)
        pdf.set_font("DejaVu", "", 7)
        pdf.set_text_color(120, 120, 120)
        if s["demo"]:
            pdf.cell(0, 4, s["demo_label"], align="C", new_x="LMARGIN", new_y="NEXT")
        pdf.cell(0, 5, f"Veridis — German buyer comparison · {title[:90]} · page {pdf.page_no()}", align="C")
        pdf.set_text_color(0, 0, 0)
    pdf.footer = footer
    pdf.add_page()
    pdf.set_fill_color(31, 58, 95)
    pdf.rect(0, 0, 210, 22, "F")
    pdf.set_text_color(255, 255, 255)
    pdf.set_font("DejaVu", "B", 13)
    pdf.set_xy(14, 7)
    pdf.cell(0, 8, "VERIDIS — GERMAN BUYER COMPARISON (RE PROCUREMENT)")
    pdf.set_text_color(0, 0, 0)
    pdf.set_xy(14, 26)
    pdf.set_font("DejaVu", "B", 11)
    pdf.multi_cell(0, 5.5, title, align="L", new_x="LMARGIN", new_y="NEXT")
    pdf.ln(1)
    W = pdf.epw

    def h2(t):
        if pdf.get_y() > pdf.h - 45:
            pdf.add_page()
        pdf.ln(2)
        pdf.set_font("DejaVu", "B", 10.5)
        pdf.set_text_color(31, 58, 95)
        pdf.multi_cell(0, 6, t, new_x="LMARGIN", new_y="NEXT")
        pdf.set_text_color(0, 0, 0)
        pdf.set_font("DejaVu", "", 8)

    def para(t, size=8, fill=None, bold=False):
        pdf.set_font("DejaVu", "B" if bold else "", size)
        if fill:
            pdf.set_fill_color(*fill)
        pdf.multi_cell(0, 4.2, t, align="L", fill=bool(fill), new_x="LMARGIN", new_y="NEXT")
        pdf.ln(0.5)

    def table(headers, rows, widths, align=None, size=7.4):
        pdf.set_font("DejaVu", "", size)
        pdf.set_fill_color(255, 255, 255)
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

    if s["demo"]:
        para(f"{s['demo_label']}: " + ", ".join(f["bid"] for f in F if f["demo"]) + ". "
             + (s["bid_sizing"]["note"].split(f" — {s['demo_label']}")[0] if s["bid_sizing"]["mode"] == "as_entered"
                else s["bid_sizing"]["note"].replace(s["demo_label"], "").strip()).strip(" .:—") + ".", 8, (255, 243, 205), True)
    para(s["decision_at_hand"], 8.6, (246, 237, 211), True)

    h2("1 · Remaining requirement")
    dem = [("Decarb scenario ID", scenario_ref(src) if src else "— (manual entry)"),
           ("Buyer market · forecast year", f"{s['market']} · {s['forecast_year']}"),
           (s["original_demand_label"] + " (original)", f"{s['original_demand_mwh']:,.3f}"),
           ("Buyer demand used in this comparison", f"{s['buyer_demand_exact_mwh']:,.3f}"
            + (" — OVERRIDDEN by the user" if s["demand_overridden"] else "")),
           ("Existing procurement applicable", _m(ex["applicable_mwh"]) + f" — {ex['label']}"),
           ("Remaining requirement to procure", f"{s['remaining_volume_to_procure_mwh_exact']:,.1f}")]
    table(["Item (MWh/yr)", "Value"], dem, (45, 55))

    h2("2 · Offers and annual volume fit")
    table(["Offer", "Instrument · delivery", "Project location", "Delivery window", "Contracted",
           "In forecast year", "Coverage", "Surplus (+) / shortfall (−)"],
          [(f["bid"] + (" [FICTIONAL / ILLUSTRATIVE]" if f["demo"] else ""),
            f"{f['instrument']} · {f['delivery_structure']}", f["generation_location"], f["delivery_window"],
            f"{f['contracted_exact']:,.3f}", f"{f['volume_in_forecast_year_mwh']:,.3f} "
            f"({'delivers' if f['delivers_in_forecast_year'] != 'no' else 'does not deliver'})",
            f["coverage_label"], f"{_sgn(f['surplus_shortfall_exact'])} ({f['fit']})") for f in F],
          (18, 15, 14, 12, 11, 12, 10.5, 13), size=7)
    para("MWh/yr. Coverage = volume in the forecast year ÷ remaining requirement (raw; may exceed 100%). An offer "
         "whose delivery window does not cover the forecast year counts 0 MWh/yr.")

    h2("3 · Commercial terms provided")
    table(["Offer", "Price", "Basis", "Indicative annual value, forecast year", "Notes"],
          [(f["bid"], "not supplied" if terms[f["bid"]]["price_eur_mwh"] is None
            else f"{terms[f['bid']]['price_eur_mwh']:,.2f} €/MWh", terms[f["bid"]]["price_basis"],
            ("not assessed — price not supplied" if terms[f["bid"]]["indicative_annual_value_eur"] is None
             else f"{terms[f['bid']]['indicative_annual_value_eur']:,.0f} €/yr"),
            terms[f["bid"]]["value_basis"] + (f". {terms[f['bid']]['price_notes']}" if terms[f["bid"]]["price_notes"]
                                              else "")) for f in F], (22, 12, 16, 16, 34))

    h2("4 · Evidence gaps and the decision each affects")
    table(["Offer", "Result", "Status", "Finding", "Decision it affects", "Follow-up"],
          [(g["bid"], g["area"], g["status"].upper() if g["status"] in OPEN else g["status"], g["finding"],
            g["decision_affected"], g["follow_up"]) for g in s["decision_gaps"]],
          (15, 12, 10, 25, 19, 19), size=6.6)

    h2("5 · Separate results")
    table(["Result", *[f["bid"] for f in F]],
          [("Annual volume fit", *[f"{f['coverage_label']} of remaining; {_sgn(f['surplus_shortfall_exact'])} MWh/yr "
                                   f"({f['fit']})" for f in F]),
           ("Hourly matching", *[_hourly(hm[f["bid"]]) + (f" Generation profile: {hm[f['bid']]['generation_profile']}."
                                                         if hm[f["bid"]].get("generation_profile_is_proxy") else "")
                                 for f in F]),
           ("Scope 2 evidence (adopted 2015)", *[_scope2(bids[f["bid"]]) for f in F]),
           ("Deliverability (PROPOSED)", *[_deliverability(bids[f["bid"]], s["market"]) for f in F]),
           ("Additionality", *[bids[f["bid"]]["electricity_system"]["additionality"]["conclusion"] for f in F]),
           ("Co-benefits", *[_cob(bids[f["bid"]]) for f in F]),
           ("System impact (ESTIMATE)", *[_impact(bids[f["bid"]]) for f in F])],
          (22, 39, 39))
    if s["key_tradeoffs"]["buyer_side_gaps"]:
        para("Buyer-side gaps (all offers): " + "; ".join(s["key_tradeoffs"]["buyer_side_gaps"]))

    h2("6 · Key trade-offs")
    para(s["key_tradeoffs"]["headline"])
    for n, v in s["key_tradeoffs"]["bids"].items():
        para(f"{n} — reasons to consider: " + "; ".join(v["reasons_to_consider"]) + ".")

    h2("7 · Existing procurement positions")
    if ex["positions"]:
        table(["Type", "Category", "MWh/yr", "Term", "Market", "Status", "Applies"],
              [(p["type"], p["category"], _m(p["mwh_per_yr"]), f"{p['start_year']}–{p['end_year']}", p["market"],
                p["status"], ("yes — " if p["applies"] else "no — ") + p["reason"]) for p in ex["positions"]],
              (22, 14, 8, 10, 14, 10, 22))
    else:
        para("None entered. The comparison assumes 0 MWh/yr of existing procurement (ASSUMPTION).",
             fill=(255, 243, 205))

    h2("8 · Source, data and assumptions")
    table(["Item", "Value"], [(k, v) for k, v in _head(result)], (34, 66))
    h2("9 · Sources")
    table(["ID", "Title", "Status"], [(x.get("id", ""), x.get("title", ""), x.get("status", ""))
                                      for x in comp["sources"]], (18, 62, 20), size=6.8)
    buf = BytesIO()
    pdf.output(buf)
    return buf.getvalue()
