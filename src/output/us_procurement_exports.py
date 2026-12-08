"""
Excel and PDF exports of a US buyer comparison (src/us_procurement.run_us_comparison).

Both are rendered from the same result dict as the page. In the workbook, the inputs
(forecast grid imports, buyer demand, existing positions, contracted bid volumes) are
values; applicability of existing positions, remaining demand, coverage and surplus /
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

from src.impact_ppa_ui import HOURLY_NOT_ASSESSED, LABEL_GRID_IMPORTS, LABEL_POST_RETROFIT
from src.us_procurement import ALL_US, SYNTHETIC_LABEL, UNCONFIRMED

NAVY, TEAL, AMBER = "1F3A5F", "2A9D8F", "FFF3CD"
_H = Font(bold=True, color="FFFFFF")
_HFILL = PatternFill("solid", fgColor=NAVY)
_WARN = PatternFill("solid", fgColor=AMBER)
_B = Font(bold=True)
_WRAP = Alignment(wrap_text=True, vertical="top")
MWH_FMT = "#,##0.0"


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
        ("Decarb scenario ID", src["scenario_id"] if src else "— (manual entry, no scenario)"),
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


class _Cache:
    """Initial values for formula cells, computed from the same result as the formulas' inputs.

    openpyxl writes a formula with an empty cached value, so a viewer that does not recalculate
    (Quick Look, previewers, pandas/openpyxl data_only) shows blanks. These values are injected
    into the saved XML; Excel still recalculates on open (fullCalcOnLoad) and on every edit."""

    def __init__(self):
        self.values: dict[str, dict[str, object]] = {}

    def put(self, ws, row: int, col: int, formula: str, value):
        cell = ws.cell(row, col, formula)
        self.values.setdefault(ws.title, {})[cell.coordinate] = value
        return cell

    def inject(self, wb, data: bytes) -> bytes:
        import re
        import zipfile
        from xml.sax.saxutils import escape
        src = zipfile.ZipFile(BytesIO(data))
        paths = {ws.title: f"xl/worksheets/sheet{i}.xml" for i, ws in enumerate(wb.worksheets, 1)}
        out = BytesIO()
        with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as dst:
            for item in src.infolist():
                body = src.read(item.filename)
                vals = next((v for t, v in self.values.items() if paths[t] == item.filename), None)
                if vals:
                    xml = body.decode("utf-8")

                    def sub(m):
                        coord, attrs, f = m.group(1), m.group(2), m.group(3)
                        if coord not in vals:
                            return m.group(0)
                        v = vals[coord]
                        if isinstance(v, bool) or v is None:
                            raise ValueError(f"unsupported cached value at {coord}: {v!r}")
                        if isinstance(v, str):
                            return f'<c r="{coord}"{attrs} t="str"><f>{f}</f><v>{escape(v)}</v></c>'
                        return f'<c r="{coord}"{attrs}><f>{f}</f><v>{repr(float(v))}</v></c>'
                    xml, n = re.subn(r'<c r="([A-Z]+[0-9]+)"((?: s="[0-9]+")?)><f>(.*?)</f><v ?/></c>', sub, xml)
                    if n < len(vals):
                        raise ValueError(f"{item.filename}: {len(vals)} cached values, {n} formula cells found")
                    body = xml.encode("utf-8")
                dst.writestr(item, body)
        return out.getvalue()


EXISTING_INPUT_ROWS = 20

EDITABLE_NOTE = ("Editable inputs — Excel recalculates remaining demand, coverage, surplus/shortfall and fit: "
                 "buyer demand used (this sheet), each bid's contracted MWh/yr (Contracted column), and the "
                 "existing positions' MWh/yr, start/end year, market and status ('Existing procurement' sheet), "
                 "plus the forecast year and market below. Everything else (hourly matching, Scope 2 evidence, "
                 "grid impact, co-benefits, bid details) needs a fresh run in the app.")


def comparison_workbook(result: dict) -> bytes:
    R = _rows(result)
    s, src, ex = R["s"], R["src"], R["ex"]
    cache = _Cache()
    wb = Workbook()
    ws = wb.active
    ws.title = "Summary"
    ws["A1"] = result["title"]
    ws["A1"].font = Font(bold=True, size=14)
    if any(f["synthetic"] for f in R["fit"]):
        ws["A2"] = f"{SYNTHETIC_LABEL}: " + ", ".join(f["bid"] for f in R["fit"] if f["synthetic"])
        ws["A2"].fill = _WARN
        ws["A2"].font = _B
    ws["A3"] = EDITABLE_NOTE
    ws["A3"].alignment = _WRAP
    ws.merge_cells("A3:H3")
    ws.row_dimensions[3].height = 45
    r = 5
    cells = {}

    # 1. Buyer comparison summary first: demand, remaining, bid fit
    ws.cell(r, 1, "Buyer comparison summary — demand (MWh/yr)").font = Font(bold=True, size=12)
    r += 1
    last_ex = max(len(ex["positions"]), EXISTING_INPUT_ROWS) + 1      # blank rows take positions added in Excel
    ex_rng = lambda col: f"'Existing procurement'!${col}$2:${col}${last_ex}"   # noqa: E731
    demand = []
    if src:
        demand += [(f"{LABEL_POST_RETROFIT} (imported)", src["imported_post_retrofit_electricity_demand_mwh"], None),
                   ("On-site generation, self-used (imported)", src["imported_onsite_generation_mwh"], None),
                   (f"{LABEL_GRID_IMPORTS} (imported)", src["imported_net_grid_demand_mwh"], None)]
    used_mwh = s["buyer_demand_exact_mwh"]
    demand += [
        ("Buyer demand used in this comparison", used_mwh, None),
        ("Existing procurement applicable to the forecast year and market",
         f'=SUMIFS({ex_rng("D")},{ex_rng("J")},"Yes")', ex["applicable_mwh"]),
        ("  of which physical supply", f'=SUMIFS({ex_rng("D")},{ex_rng("J")},"Yes",{ex_rng("B")},"Physical supply")',
         ex["physical_supply_mwh"]),
        ("  of which attribute-only / financial",
         f'=SUMIFS({ex_rng("D")},{ex_rng("J")},"Yes",{ex_rng("B")},"Attribute-only / financial")',
         ex["attribute_financial_mwh"]),
        ("  of which UNCONFIRMED", f'=SUMIFS({ex_rng("D")},{ex_rng("J")},"Yes",{ex_rng("H")},"{UNCONFIRMED}")',
         ex["unconfirmed_mwh"]),
    ]
    for label, v, cached in demand:
        ws.cell(r, 1, label)
        c = cache.put(ws, r, 2, v, cached) if cached is not None else ws.cell(r, 2, v)
        c.number_format = MWH_FMT
        cells[label] = f"$B${r}"
        r += 1
    used, existing = cells["Buyer demand used in this comparison"], \
        cells["Existing procurement applicable to the forecast year and market"]
    ws.cell(r, 1, "Remaining demand to procure").font = _B
    remaining = max(used_mwh - ex["applicable_mwh"], 0.0)
    c = cache.put(ws, r, 2, f"=MAX({used}-{existing},0)", remaining)
    c.number_format, c.font = MWH_FMT, _B
    rem = f"$B${r}"
    r += 1
    ws.cell(r, 1, "Existing procurement assumption")
    ws.cell(r, 2, ex["label"])
    if ex["zero_assumption"] or ex["unconfirmed_mwh"]:
        ws.cell(r, 2).fill = _WARN
    r += 1
    ws.cell(r, 1, "Basis")
    ws.cell(r, 2, ex["basis"]).alignment = _WRAP
    r += 2

    ws.cell(r, 1, "Bid fit — annual volume (against remaining demand)").font = Font(bold=True, size=12)
    r += 1
    cols = ["Bid", "Synthetic demo values?", "Technology", "Offtake / instrument", "Delivery category",
            "Generation location (eGRID)", "Contracted MWh/yr", "Coverage of remaining demand",
            "Surplus (+) / shortfall (−) MWh/yr", "Fit", "Coverage of buyer demand used"]
    _header(ws, r, cols)
    r += 1
    for f in R["fit"]:
        g = f["contracted_exact"]
        diff = g - remaining
        for c, v in enumerate([f["bid"], "YES — SYNTHETIC" if f["synthetic"] else "no (as entered)",
                               f["technology"], f["offtake"], f["instrument_category"],
                               f["generation_location"], g], 1):
            ws.cell(r, c, v).alignment = _WRAP
        # fit follows the app: surplus/shortfall judged on the value rounded to 0.1 MWh/yr
        for c, formula, v in [
                (8, f'=IF({rem}=0,"undefined",G{r}/{rem})', "undefined" if remaining == 0 else g / remaining),
                (9, f"=G{r}-{rem}", diff),
                (10, f'=IF(ROUND(I{r},1)>0,"surplus",IF(ROUND(I{r},1)<0,"shortfall","matches"))',
                 "surplus" if round(diff, 1) > 0 else "shortfall" if round(diff, 1) < 0 else "matches"),
                (11, f'=IF({used}=0,"undefined",G{r}/{used})', "undefined" if used_mwh == 0 else g / used_mwh)]:
            cache.put(ws, r, c, formula, v).alignment = _WRAP
        ws.cell(r, 7).number_format = MWH_FMT
        ws.cell(r, 8).number_format = "0.0%"
        ws.cell(r, 9).number_format = "+#,##0.0;−#,##0.0;0.0"
        ws.cell(r, 11).number_format = "0.0%"
        if f["synthetic"]:
            ws.cell(r, 2).fill = _WARN
        r += 1
    r += 1

    # 2. Source and assumptions
    ws.cell(r, 1, "Source and assumptions").font = Font(bold=True, size=12)
    r += 1
    for label, value in R["head"]:
        ws.cell(r, 1, label).font = _B
        ws.cell(r, 2, value)
        cells[label] = f"B{r}"
        r += 1
    year_ref, market_ref = "Summary!$" + cells["Forecast year"].replace("B", "B$"), \
        "Summary!$" + cells["Market evaluated (eGRID subregion)"].replace("B", "B$")
    r += 1

    ws.cell(r, 1, "Separate assessments — not combined into one score").font = Font(bold=True, size=12)
    r += 1
    _header(ws, r, ["Bid", "Hourly matching", "Scope 2 evidence (ADOPTED 2015)", "Deliverability (PROPOSED)",
                    "Additionality", "Estimated grid impact — avoided tCO2/yr (contracted share; AVERT, ESTIMATE)",
                    "Co-benefit composite (0–100)"])
    r += 1
    for f in R["fit"]:
        for c, v in enumerate([f["bid"], f["hourly"], f["scope2"], f["deliverability"], f["additionality"],
                               f["avoided_contracted"], f["composite"]], 1):
            ws.cell(r, c, v).alignment = _WRAP
        r += 1
    r += 1
    kt = s["key_tradeoffs"]
    ws.cell(r, 1, "Key trade-offs").font = Font(bold=True, size=12)
    ws.cell(r + 1, 1, kt["headline"]).alignment = _WRAP
    ws.merge_cells(start_row=r + 1, start_column=1, end_row=r + 1, end_column=8)
    ws.row_dimensions[r + 1].height = 60
    for col, w in zip("ABCDEFGHIJK", (46, 40, 22, 22, 24, 30, 16, 16, 18, 12, 16)):
        ws.column_dimensions[col].width = w
    ws.freeze_panes = "A4"

    # Existing procurement (applicability is a formula on the forecast year and market)
    we = wb.create_sheet("Existing procurement")
    _header(we, 1, ["Type", "Category", "Description", "MWh/yr", "Start year", "End year", "Market",
                    "Status", "Reason (app)", "Applies to forecast year and market"])
    for i, p in enumerate(ex["positions"], 2):
        for c, v in enumerate([p["type"], p["category"], p["description"], p["mwh_per_yr"], p["start_year"],
                               p["end_year"], p["market"], p["status"], p["reason"]], 1):
            we.cell(i, c, v)
        if p["status"] == UNCONFIRMED:
            we.cell(i, 8).fill = _WARN
    if not ex["positions"]:
        we["I2"] = "None entered — ASSUMPTION: no existing procurement, 0 MWh/yr"
        we["I2"].fill = _WARN
    for i in range(2, last_ex + 1):
        k = i - 2
        applies = k < len(ex["positions"]) and ex["positions"][k]["applies"]
        cache.put(we, i, 10, f'=IF(AND(D{i}<>"",E{i}<={year_ref},F{i}>={year_ref},OR(G{i}="{ALL_US}",'
                             f'G{i}={market_ref})),"Yes","No")', "Yes" if applies else "No")
        we.cell(i, 4).number_format = MWH_FMT
    we.cell(last_ex + 2, 1, f"Add positions in rows 2–{last_ex}: Category must be \"Physical supply\" or "
                            "\"Attribute-only / financial\"; Market is an eGRID subregion or "
                            f"\"{ALL_US}\"; Status \"Confirmed\" or \"Unconfirmed\".").font = Font(italic=True)
    for col, w in zip("ABCDEFGHIJ", (40, 26, 30, 12, 10, 10, 28, 13, 40, 16)):
        we.column_dimensions[col].width = w

    # Bids as entered
    wbids = wb.create_sheet("Bids")
    keys = ["name", "synthetic", "developer", "technology", "offtake", "state", "county", "latitude",
            "longitude", "capacity_mw", "annual_generation_mwh", "contracted_share", "term_years", "cod_year",
            "storage_mw", "storage_mwh", "has_generation_profile", "registry", "certs_transferred",
            "retired_for_buyer", "exclusive_claim", "supplier_not_claiming", "vintage_year", "granularity",
            "project_status", "commissioning_date", "ppa_signing_date", "cited_in_financing"]
    wbids.cell(1, 1, "Field").font = _B
    for j, b in enumerate(R["comp"]["bids"], 2):
        wbids.cell(1, j, b["name"]).font = _B
        for i, k in enumerate(keys, 2):
            v = b["input"].get(k)
            wbids.cell(i, j, "not evidenced" if v is None else v)
    for i, k in enumerate(keys, 2):
        wbids.cell(i, 1, k.replace("_", " "))
    for col, w in zip("ABC", (26, 40, 40)):
        wbids.column_dimensions[col].width = w

    # Hourly matching
    wh = wb.create_sheet("Hourly matching")
    _header(wh, 1, ["Bid", "Status", "Buyer load profile (source)", "Generation profile (source)",
                    "Storage dispatch included", "Matched % (no storage)", "Matched % (with storage)", "Detail"])
    for i, f in enumerate(R["fit"], 2):
        h = s["hourly_matching"][f["bid"]]
        hm = R["bids"][f["bid"]]["scope2_accounting"]["proposed_view"]["hourly_matching"]
        for c, v in enumerate([f["bid"], h["label"], hm["load_basis"], hm["generation_basis"],
                               "yes" if h.get("storage_dispatch_included") else "no",
                               h.get("matched_pct_no_storage"), h.get("matched_pct_with_storage"), h["detail"]], 1):
            wh.cell(i, c, v).alignment = _WRAP
    for col, w in zip("ABCDEFGH", (34, 28, 40, 40, 14, 14, 14, 50)):
        wh.column_dimensions[col].width = w

    # Scope 2 evidence checklist
    wc = wb.create_sheet("Scope 2 evidence")
    names = [b["name"] for b in R["comp"]["bids"]]
    _header(wc, 1, ["Item", "View", "Criterion"] + names)
    for i, row in enumerate(result["checklist"], 2):
        for c, v in enumerate([row["item"], row["view"], row["criterion"]] + [row.get(n, "—") for n in names], 1):
            wc.cell(i, c, v).alignment = _WRAP
    for col, w in zip("ABCDE", (16, 16, 50, 50, 50)):
        wc.column_dimensions[col].width = w

    # Co-benefits and grid impact
    wg = wb.create_sheet("Co-benefits & grid impact")
    _header(wg, 1, ["Item"] + names)
    gi_rows = [("Capacity (MW)", "capacity_mw"), ("Bid-stated annual generation (MWh/yr)", "generation"),
               ("Contracted share", "share"), ("AVERT marginal rate (tCO2/MWh)", "marginal"),
               ("Avoided CO2, whole project (t/yr) — ESTIMATE", "avoided_project"),
               ("Avoided CO2, contracted share (t/yr) — ESTIMATE", "avoided_contracted"),
               ("Co-benefit composite (0–100)", "composite")]
    r = 2
    for label, k in gi_rows:
        wg.cell(r, 1, label)
        for j, f in enumerate(R["fit"], 2):
            wg.cell(r, j, f[k])
        r += 1
    for d in R["comp"]["bids"][0]["cobenefits"]["assessment"]["dimensions"]:
        wg.cell(r, 1, f"{d.replace('_', ' ').capitalize()} score (weight "
                      f"{R['comp']['bids'][0]['cobenefits']['assessment']['weights'][d]:.0%})")
        for j, b in enumerate(R["comp"]["bids"], 2):
            wg.cell(r, j, b["cobenefits"]["assessment"]["dimensions"][d]["score"])
        r += 1
    for j, b in enumerate(R["comp"]["bids"], 2):
        ov = b["cobenefits"]["overlap_check"]
        wg.cell(r, j, f"${ov['gross_sum_all_items']:,.0f} gross → ${ov['combined_after_overlap_check']:,.0f} "
                      "after overlap check")
    wg.cell(r, 1, "Monetised co-benefits (USD/yr)")
    for col, w in zip("ABC", (52, 40, 40)):
        wg.column_dimensions[col].width = w

    # Sources
    wsrc = wb.create_sheet("Sources")
    fields = ["id", "title", "publisher", "version", "status", "verification", "url"]
    _header(wsrc, 1, fields)
    for i, srow in enumerate(R["comp"]["sources"], 2):
        for c, k in enumerate(fields, 1):
            wsrc.cell(i, c, str(srow.get(k, "") or ""))
    for c in range(1, len(fields) + 1):
        wsrc.column_dimensions[get_column_letter(c)].width = 30

    buf = BytesIO()
    wb.save(buf)
    return cache.inject(wb, buf.getvalue())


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
    dem = []
    if src:
        dem += [(f"{LABEL_POST_RETROFIT} (imported)", _mwh(src["imported_post_retrofit_electricity_demand_mwh"])),
                ("On-site generation, self-used (imported)", _mwh(src["imported_onsite_generation_mwh"])),
                (f"{LABEL_GRID_IMPORTS} (imported)",
                 f"{src['imported_net_grid_demand_mwh']:,.3f} ({src['imported_net_grid_demand_kwh']:,} kWh/yr)")]
    dem += [("Buyer demand used in this comparison", f"{s['buyer_demand_exact_mwh']:,.3f}"),
            ("Existing procurement applicable (forecast year, market)", _mwh(ex["applicable_mwh"])),
            ("  of which physical supply", _mwh(ex["physical_supply_mwh"])),
            ("  of which attribute-only / financial", _mwh(ex["attribute_financial_mwh"])),
            ("  of which UNCONFIRMED", _mwh(ex["unconfirmed_mwh"])),
            ("Remaining demand to procure", _mwh(s["remaining_volume_to_procure_mwh"]))]
    table(["Demand (MWh/yr)", "Value"], dem, (62, 38), align=("LEFT", "RIGHT"))
    para(f"Existing procurement: {ex['label']}. {ex['basis']}",
         fill=(255, 243, 205) if ex["zero_assumption"] or ex["unconfirmed_mwh"] else None)

    h2("2 · Bid fit — annual volume against remaining demand")
    table(["Bid", "Delivery category", "Generation location", "Contracted MWh/yr", "Coverage of remaining",
           "Surplus (+) / shortfall (−)"],
          [(f["bid"] + (" [SYNTHETIC]" if f["synthetic"] else ""), f["instrument_category"],
            f["generation_location"], _mwh(f["contracted_mwh_yr"]), f["coverage_label"],
            f"{f['surplus_shortfall_mwh_yr']:+,.1f} ({f['fit']})") for f in R["fit"]],
          (26, 18, 20, 11, 12, 13), align=("LEFT", "LEFT", "LEFT", "RIGHT", "RIGHT", "RIGHT"))
    para("Coverage = contracted MWh/yr ÷ remaining demand, shown raw (may exceed 100%); undefined when no "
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
