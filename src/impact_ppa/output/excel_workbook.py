"""
Full analysis Excel workbook generator — live analytical tool, not a data dump.

10-tab workbook. Every calculated cell is an Excel formula that reproduces the
exact math in src/scoring/*.py (same sub-indicator weights, same benefit-per-ton
rates, same JEDI/InVEST/EJScreen constants) so a reader can trace any score
back to its component parts, and so changing an input (a weight, the discount
rate, the grid emission factor...) live-recalculates everything downstream.

Tabs
----
 1. Exec Summary        — composite score, GUSN NPV, flags, one-paragraph narrative
 2. Score Waterfall      — weights (inputs) -> composite score, full sub-indicator trace
 3. Public Health        — BenMAP/AVERT calculation chain
 4. Economic Development — JEDI jobs/tax model, conditional formatting vs benchmarks
 5. Ecosystem Services    — InVEST-style land/water/carbon calculation
 6. Community Benefits    — EJScreen percentile breakdown, IRA eligibility logic
 7. Grid & Reliability    — eGRID subregion comparison, capacity credit
 8. NPV Calculation       — year-by-year cash flow per dimension
 9. Methodology           — data sources, vintage, assumptions, limitations
10. Sensitivity           — weight / grid-EF what-if scenarios, tornado chart

Styling convention (documented on the Methodology tab):
    yellow fill  = input value (editable; sourced from an API or a published
                   methodology constant)
    white fill   = calculated value (an Excel formula; do not hand-edit)
"""

from __future__ import annotations

from io import BytesIO
from typing import Union

from openpyxl import Workbook
from openpyxl.chart import AreaChart, BarChart, RadarChart, Reference, Series
from openpyxl.chart.marker import DataPoint
from openpyxl.chart.shapes import GraphicalProperties
from openpyxl.formatting.rule import CellIsRule
from openpyxl.styles import Alignment, Border, Font, PatternFill, Side
from openpyxl.workbook.defined_name import DefinedName
from openpyxl.worksheet.page import PageMargins
from openpyxl.utils import get_column_letter

# Import the scoring modules' private constant tables directly, rather than
# duplicating magic numbers, so the workbook can never silently drift from
# the live app's actual math if a methodology constant is tuned later.
from src.impact_ppa.models import CAPACITY_FACTORS, OfftakeStructure, Technology
from src.impact_ppa.api.egrid import EGRID_SUBREGIONS
from src.impact_ppa.scoring import public_health as _sc_ph
from src.impact_ppa.scoring import economic_development as _sc_ed
from src.impact_ppa.scoring import ecosystem_services as _sc_es
from src.impact_ppa.scoring import community_benefits as _sc_cb
from src.impact_ppa.scoring import grid_reliability as _sc_gr
from src.impact_ppa.scope2 import criteria as _s2c
from src.impact_ppa.scope2.us_adapter import evaluate_us_scope2
from src.impact_ppa.api.ejscreen import _NATIONAL_AVERAGE_FALLBACK as _EJ_NATIONAL
from src.impact_ppa.output.benchmarks import (
    EPA_NAAQS_OZONE_8HR, EPA_NAAQS_PM25_ANNUAL, NATIONAL_OZONE, NATIONAL_PM25,
    NATIONAL_POVERTY_RATE, NATIONAL_UNEMPLOYMENT_RATE,
)

# ─── Colour palette (ARGB hex) — matches frontend/index.html DIM_COLORS ───────
TEAL_DARK   = "FF007070"
TEAL_LIGHT  = "FFD0EEEE"
GREY_HEADER = "FFD9D9D9"
GREY_ROW    = "FFF5F5F5"
WHITE       = "FFFFFFFF"
TEXT_DARK   = "FF1A1A2E"

INPUT_FILL  = "FFFFF2CC"   # light yellow — editable input convention
INPUT_BORDER_COLOR = "FFBF9000"
GOOD_FILL   = "FFC6EFCE"
GOOD_FONT   = "FF006100"
BAD_FILL    = "FFFFC7CE"
BAD_FONT    = "FF9C0006"

DIM_COLORS = {
    "public_health":        "FF1D9E75",
    "economic_development": "FF378ADD",
    "ecosystem_services":   "FF534AB7",
    "community_benefits":   "FFD85A30",
    "grid_reliability":     "FFBA7517",
}

DIM_DISPLAY = {
    "public_health":        "Public Health",
    "economic_development": "Economic Development",
    "ecosystem_services":   "Ecosystem Services",
    "community_benefits":   "Community Benefits",
    "grid_reliability":     "Grid & Reliability",
}

SHEET_TITLES = {
    "exec_summary":          "Exec Summary",
    "waterfall":             "Score Waterfall",
    "public_health":         "Public Health",
    "economic_development":  "Economic Dev",
    "ecosystem_services":    "Ecosystem Services",
    "community_benefits":    "Community Benefits",
    "grid_reliability":      "Grid Reliability",
    "npv":                   "NPV Calculation",
    "methodology":           "Methodology",
    "sensitivity":           "Sensitivity",
}

NUM_FMT   = "0.0"
NUM2_FMT  = "0.00"
MONEY_FMT = "$#,##0"
MONEY2_FMT = "$#,##0.00"
PCT_FMT   = "0.0%"
INT_FMT   = "#,##0"


# ─── Style helpers ────────────────────────────────────────────────────────────

def _hdr_font(size=11, bold=True, color="FFFFFFFF"):
    return Font(name="Calibri", size=size, bold=bold, color=color)

def _body_font(size=10, bold=False, color=TEXT_DARK, italic=False):
    return Font(name="Calibri", size=size, bold=bold, color=color, italic=italic)

def _fill(color: str):
    return PatternFill("solid", fgColor=color)

def _thin_border(color="FFB0B0B0"):
    s = Side(style="thin", color=color)
    return Border(left=s, right=s, top=s, bottom=s)

def _input_border():
    s = Side(style="thin", color=INPUT_BORDER_COLOR)
    return Border(left=s, right=s, top=s, bottom=s)

def _center():
    return Alignment(horizontal="center", vertical="center")

def _left(wrap=False):
    return Alignment(horizontal="left", vertical="center", wrap_text=wrap)


def _write_header(ws, row, col, text, bg=TEAL_DARK, fg="FFFFFFFF", size=11):
    c = ws.cell(row=row, column=col, value=text)
    c.font      = _hdr_font(size=size, color=fg)
    c.fill      = _fill(bg)
    c.alignment = _center()
    c.border    = _thin_border()
    return c


def _title_band(ws, text, span_cols, color=TEAL_DARK, height=26, size=13):
    """Full-width merged title bar across row 1."""
    ws.row_dimensions[1].height = height
    for col in range(1, span_cols + 1):
        _write_header(ws, 1, col, "", bg=color)
    c = ws.cell(row=1, column=1, value=text)
    c.font = _hdr_font(size=size)
    ws.merge_cells(start_row=1, start_column=1, end_row=1, end_column=span_cols)
    c.alignment = _center()


def _section_bar(ws, row, text, span_cols, bg=GREY_HEADER, fg=TEXT_DARK):
    _write_header(ws, row, 1, text, bg=bg, fg=fg, size=10)
    ws.merge_cells(start_row=row, start_column=1, end_row=row, end_column=span_cols)
    ws.cell(row=row, column=1).alignment = _left()
    return row + 1


def _input_cell(ws, row, col, value, fmt=None, bold=False):
    c = ws.cell(row=row, column=col, value=value)
    c.font   = _body_font(bold=bold)
    c.fill   = _fill(INPUT_FILL)
    c.border = _input_border()
    c.alignment = _left()
    if fmt:
        c.number_format = fmt
    return c


def _formula_cell(ws, row, col, formula, fmt=None, bold=False, color=TEXT_DARK, align="left", italic=False):
    c = ws.cell(row=row, column=col, value=formula)
    c.font   = _body_font(bold=bold, color=color, italic=italic)
    c.fill   = _fill(WHITE)
    c.border = _thin_border()
    c.alignment = _center() if align == "center" else _left()
    if fmt:
        c.number_format = fmt
    return c


def _safe_text(text):
    """Excel treats any cell value starting with "=" as a formula — guard
    plain-text labels/notes against accidentally being interpreted as one."""
    if isinstance(text, str) and text.startswith("="):
        return text.lstrip("=").strip()
    return text


def _label_cell(ws, row, col, text, bold=False, italic=False, bg=None, wrap=False):
    c = ws.cell(row=row, column=col, value=_safe_text(text))
    c.font = _body_font(bold=bold, italic=italic)
    c.fill = _fill(bg) if bg else _fill(WHITE)
    c.border = _thin_border()
    c.alignment = _left(wrap=wrap)
    return c


def _row_kv_input(ws, row, label, value, fmt=None, note=None):
    """label (A) | input value (B) | source note (C)."""
    _label_cell(ws, row, 1, label)
    _input_cell(ws, row, 2, value, fmt=fmt)
    if note is not None:
        c = ws.cell(row=row, column=3, value=_safe_text(note))
        c.font = _body_font(size=9, italic=True, color="FF666666")
        c.alignment = _left(wrap=True)
        c.border = _thin_border()
    return row + 1


def _row_kv_formula(ws, row, label, formula, fmt=None, note=None, bold=False):
    """label (A) | calculated value (B, formula) | note (C)."""
    _label_cell(ws, row, 1, label, bold=bold)
    _formula_cell(ws, row, 2, formula, fmt=fmt, bold=bold)
    if note is not None:
        c = ws.cell(row=row, column=3, value=_safe_text(note))
        c.font = _body_font(size=9, italic=True, color="FF666666")
        c.alignment = _left(wrap=True)
        c.border = _thin_border()
    return row + 1


def _set_col_widths(ws, widths: dict):
    for col_letter, width in widths.items():
        ws.column_dimensions[col_letter].width = width


def _set_print_landscape(ws, fit_width=1, fit_height=1):
    ws.page_setup.orientation = "landscape"
    ws.page_setup.fitToWidth = fit_width
    ws.page_setup.fitToHeight = fit_height
    ws.sheet_properties.pageSetUpPr.fitToPage = True
    ws.page_margins = PageMargins(left=0.4, right=0.4, top=0.5, bottom=0.5)


def _name(wb, name, sheet_title, cell_ref):
    """Register a workbook-level defined name -> 'Sheet Title'!$Col$Row."""
    col, row = _split_cell(cell_ref)
    attr = f"'{sheet_title}'!${col}${row}"
    wb.defined_names[name] = DefinedName(name, attr_text=attr)


def _split_cell(cell_ref: str):
    i = 0
    while cell_ref[i].isalpha():
        i += 1
    return cell_ref[:i], cell_ref[i:]


# ─── Defined-name registry ────────────────────────────────────────────────────
# Cross-tab formulas reference these NAMES, not raw cell addresses. A name is
# just a text token until the workbook is saved, so tabs can be built in any
# order — each builder registers the names it owns via _name(); other tabs can
# reference a not-yet-registered name in a formula string with no error, as
# long as every name used anywhere is registered by the time wb.save() runs.
CAPACITY_MW      = "CAPACITY_MW"
CAPACITY_FACTOR  = "CAPACITY_FACTOR"
ANNUAL_GEN_MWH   = "ANNUAL_GEN_MWH"
CONTRACT_YEARS   = "CONTRACT_YEARS"
DISCOUNT_RATE    = "DISCOUNT_RATE"

W_PH, W_ED, W_ES, W_CB, W_GR = "W_PH", "W_ED", "W_ES", "W_CB", "W_GR"
COMPOSITE_SCORE = "COMPOSITE_SCORE"

PH_SCORE, PH_ANNUAL, PH_NPV = "PH_SCORE", "PH_ANNUAL", "PH_NPV"
ED_SCORE, ED_ANNUAL, ED_NPV = "ED_SCORE", "ED_ANNUAL", "ED_NPV"
ES_SCORE, ES_ANNUAL, ES_NPV = "ES_SCORE", "ES_ANNUAL", "ES_NPV"
CB_SCORE, CB_ANNUAL, CB_NPV = "CB_SCORE", "CB_ANNUAL", "CB_NPV"
GR_SCORE, GR_ANNUAL, GR_NPV = "GR_SCORE", "GR_ANNUAL", "GR_NPV"

CB_EJ_FLAG      = "CB_EJ_FLAG"
CB_IRA_FLAG     = "CB_IRA_FLAG"
CB_EJ_INDEX_SUB = "CB_EJ_INDEX_SUB"
GR_EMISSION_FACTOR = "GR_EMISSION_FACTOR"
GR_COAL_PCT     = "GR_COAL_PCT"
GR_GAS_PCT      = "GR_GAS_PCT"
GR_NOX_RATE     = "GR_NOX_RATE"
GR_SO2_RATE     = "GR_SO2_RATE"

GUSN_NPV        = "GUSN_NPV"
ENGAGEMENT_PRIORITY_CELL = "ENGAGEMENT_PRIORITY_CELL"  # text cell, not a defined name (string output)


# ─── Tab 3: Public Health ─────────────────────────────────────────────────────

def _build_public_health_tab(wb, result) -> None:
    title = SHEET_TITLES["public_health"]
    ws = wb.create_sheet(title)
    color = DIM_COLORS["public_health"]
    dim = result.public_health
    avert = result.avert_data
    ej = result.ej_data

    _title_band(ws, "Public Health — Calculation Detail", 6, color=color)
    row = 3

    # ── Avoided emissions build-up ───────────────────────────────────────────
    row = _section_bar(ws, row, "1. Avoided Emissions (EPA AVERT marginal rates x annual generation)", 6)
    _label_cell(ws, row, 1, "Metric", bold=True, bg=GREY_ROW)
    _label_cell(ws, row, 2, "Value", bold=True, bg=GREY_ROW)
    _label_cell(ws, row, 3, "Source / Note", bold=True, bg=GREY_ROW)
    row += 1

    row = _row_kv_formula(ws, row, "Annual generation (MWh)",
                           f"={ANNUAL_GEN_MWH}",
                           fmt=INT_FMT, note="capacity (MW) x 8,760 hrs x capacity factor — see Score Waterfall tab")
    marg_co2_row = row
    row = _row_kv_input(ws, row, "AVERT marginal CO2 rate (tCO2/MWh)", avert.marginal_emission_rate, fmt=NUM2_FMT,
                         note="EPA AVERT regional marginal emission rate table (2022 data)")
    avoided_co2_row = row
    row = _row_kv_formula(ws, row, "Avoided CO2 (tons/yr)",
                           f"={ANNUAL_GEN_MWH}*B{marg_co2_row}",
                           fmt=INT_FMT, note="annual generation x marginal CO2 rate")

    avoided_nox_row = row
    row = _row_kv_input(ws, row, "Avoided NOx (lbs/yr)", avert.avoided_nox_lbs, fmt=INT_FMT,
                         note="EPA AVERT regional marginal NOx rate x annual generation (connector returns the "
                              "resulting lbs; per-pollutant rate not separately exposed)")
    row = _row_kv_formula(ws, row, "  implied NOx rate (lb/MWh)",
                           f"=B{avoided_nox_row}/{ANNUAL_GEN_MWH}", fmt=NUM2_FMT,
                           note="back-calculated for transparency: avoided lbs / annual MWh")

    avoided_so2_row = row
    row = _row_kv_input(ws, row, "Avoided SO2 (lbs/yr)", avert.avoided_so2_lbs, fmt=INT_FMT,
                         note="EPA AVERT regional marginal SO2 rate x annual generation")
    row = _row_kv_formula(ws, row, "  implied SO2 rate (lb/MWh)",
                           f"=B{avoided_so2_row}/{ANNUAL_GEN_MWH}", fmt=NUM2_FMT,
                           note="back-calculated for transparency: avoided lbs / annual MWh")

    avoided_pm25_row = row
    row = _row_kv_input(ws, row, "Avoided PM2.5 (lbs/yr)", avert.avoided_pm25_lbs, fmt=INT_FMT,
                         note="EPA AVERT regional marginal PM2.5 rate x annual generation")
    row = _row_kv_formula(ws, row, "  implied PM2.5 rate (lb/MWh)",
                           f"=B{avoided_pm25_row}/{ANNUAL_GEN_MWH}", fmt=NUM2_FMT,
                           note="back-calculated for transparency: avoided lbs / annual MWh")
    row += 1

    # ── Health benefit valuation (EPA BenMAP) ───────────────────────────────
    row = _section_bar(ws, row, "2. Health Benefit Valuation (EPA BenMAP benefit-per-ton, 2023$)", 6)
    _label_cell(ws, row, 1, "Pollutant", bold=True, bg=GREY_ROW)
    _label_cell(ws, row, 2, "$ / ton", bold=True, bg=GREY_ROW)
    _label_cell(ws, row, 3, "Annual benefit ($)", bold=True, bg=GREY_ROW)
    row += 1

    so2_rate_row = row
    _label_cell(ws, row, 1, "SO2")
    _input_cell(ws, row, 2, _sc_ph._SO2_PER_TON, fmt=MONEY_FMT)
    so2_benefit_row = row
    _formula_cell(ws, row, 3, f"=(B{avoided_so2_row}/2000)*B{so2_rate_row}", fmt=MONEY_FMT)
    ws.cell(row=row, column=3).border = _thin_border()
    row += 1

    nox_rate_row = row
    _label_cell(ws, row, 1, "NOx")
    _input_cell(ws, row, 2, _sc_ph._NOX_PER_TON, fmt=MONEY_FMT)
    nox_benefit_row = row
    _formula_cell(ws, row, 3, f"=(B{avoided_nox_row}/2000)*B{nox_rate_row}", fmt=MONEY_FMT)
    row += 1

    pm25_rate_row = row
    _label_cell(ws, row, 1, "PM2.5 (mortality-weighted)")
    _input_cell(ws, row, 2, _sc_ph._PM25_PER_TON, fmt=MONEY_FMT)
    pm25_benefit_row = row
    _formula_cell(ws, row, 3, f"=(B{avoided_pm25_row}/2000)*B{pm25_rate_row}", fmt=MONEY_FMT)
    row += 1

    co2_rate_row = row
    _label_cell(ws, row, 1, "CO2 (IWG Social Cost of Carbon)")
    _input_cell(ws, row, 2, _sc_ph._CO2_PER_TON, fmt=MONEY2_FMT)
    co2_benefit_row = row
    _formula_cell(ws, row, 3, f"=B{avoided_co2_row}*B{co2_rate_row}", fmt=MONEY_FMT)
    row += 1

    annual_value_row = row
    row = _row_kv_formula(ws, row, "Annual health value ($/yr)",
                           f"=C{so2_benefit_row}+C{nox_benefit_row}+C{pm25_benefit_row}+C{co2_benefit_row}",
                           fmt=MONEY_FMT, bold=True, note="SO2 + NOx + PM2.5 + CO2 monetized benefits")
    npv_row = row
    row = _row_kv_formula(
        ws, row, "Health NPV ($, contract term)",
        f"=B{annual_value_row}*(1-(1+{DISCOUNT_RATE})^-{CONTRACT_YEARS})/{DISCOUNT_RATE}",
        fmt=MONEY_FMT, bold=True,
        note="Constant-annuity PV: annual value x (1-(1+r)^-N)/r, same math as summing annual/(1+r)^y for y=1..N",
    )
    row += 1

    # ── Ambient air quality benchmark context ───────────────────────────────
    row = _section_bar(ws, row, "3. Ambient Air Quality vs. Benchmarks", 6)
    _label_cell(ws, row, 1, "Indicator", bold=True, bg=GREY_ROW)
    _label_cell(ws, row, 2, "Value", bold=True, bg=GREY_ROW)
    _label_cell(ws, row, 3, "Source / Note", bold=True, bg=GREY_ROW)
    row += 1

    site_pm25_row = row
    row = _row_kv_input(ws, row, "Site PM2.5 (ug/m3)", ej.pm25, fmt=NUM2_FMT,
                         note="EPA EJScreen, census-tract-level annual average")
    national_pm25_row = row
    row = _row_kv_input(ws, row, "National average PM2.5 (ug/m3)", NATIONAL_PM25, fmt=NUM2_FMT,
                         note="EPA EJScreen 2022 national percentile tables")
    naaqs_pm25_row = row
    row = _row_kv_input(ws, row, "EPA NAAQS annual PM2.5 standard (ug/m3)", EPA_NAAQS_PM25_ANNUAL, fmt=NUM2_FMT,
                         note="EPA National Ambient Air Quality Standard, 2024 rule")
    state_pm25_row = row
    row = _row_kv_formula(
        ws, row, f"Estimated {result.project.state} state average PM2.5 (ug/m3)",
        f"=B{national_pm25_row}*(0.85+0.003*({GR_COAL_PCT}+{GR_GAS_PCT}))",
        fmt=NUM2_FMT,
        note="Simplified proxy: national average scaled by this grid region's fossil-generation share "
             "(coal %% + gas %% from Grid Reliability tab) — not an authoritative state monitor average",
    )
    row = _row_kv_formula(ws, row, "Site vs. national",
                           f"=(B{site_pm25_row}-B{national_pm25_row})/B{national_pm25_row}", fmt=PCT_FMT)
    row = _row_kv_formula(ws, row, "Site vs. state estimate",
                           f"=(B{site_pm25_row}-B{state_pm25_row})/B{state_pm25_row}", fmt=PCT_FMT)
    row += 1

    site_ozone_row = row
    row = _row_kv_input(ws, row, "Site ozone (ppb)", ej.ozone, fmt=NUM_FMT,
                         note="EPA EJScreen, 8-hr ozone 4th-highest day")
    national_ozone_row = row
    row = _row_kv_input(ws, row, "National average ozone (ppb)", NATIONAL_OZONE, fmt=NUM_FMT,
                         note="EPA EJScreen 2022 national percentile tables")
    naaqs_ozone_row = row
    row = _row_kv_input(ws, row, "EPA NAAQS 8-hr ozone standard (ppb)", EPA_NAAQS_OZONE_8HR, fmt=NUM_FMT,
                         note="EPA National Ambient Air Quality Standard")
    state_ozone_row = row
    row = _row_kv_formula(
        ws, row, f"Estimated {result.project.state} state average ozone (ppb)",
        f"=B{national_ozone_row}*(0.90+0.002*({GR_COAL_PCT}+{GR_GAS_PCT}))",
        fmt=NUM_FMT,
        note="Simplified proxy, same method as the PM2.5 state estimate above",
    )
    row = _row_kv_formula(ws, row, "Site vs. national",
                           f"=(B{site_ozone_row}-B{national_ozone_row})/B{national_ozone_row}", fmt=PCT_FMT)
    row += 2

    # Compact chart-source table
    chart_hdr_row = row
    _label_cell(ws, row, 1, "Benchmark", bold=True, bg=GREY_ROW)
    _label_cell(ws, row, 2, "PM2.5 (ug/m3)", bold=True, bg=GREY_ROW)
    _label_cell(ws, row, 3, "Ozone (ppb)", bold=True, bg=GREY_ROW)
    row += 1
    chart_first_row = row
    for lbl, pm_ref, oz_ref in [
        ("This site",              f"B{site_pm25_row}",    f"B{site_ozone_row}"),
        ("National average",      f"B{national_pm25_row}", f"B{national_ozone_row}"),
        ("State average (est.)",  f"B{state_pm25_row}",    f"B{state_ozone_row}"),
        ("EPA NAAQS standard",    f"B{naaqs_pm25_row}",    f"B{naaqs_ozone_row}"),
    ]:
        _label_cell(ws, row, 1, lbl)
        _formula_cell(ws, row, 2, f"={pm_ref}", fmt=NUM2_FMT, align="center")
        _formula_cell(ws, row, 3, f"={oz_ref}", fmt=NUM_FMT, align="center")
        row += 1
    chart_last_row = row - 1
    row += 1

    # Horizontal bar chart: site vs national vs state vs EPA benchmark
    chart = BarChart()
    chart.type = "bar"
    chart.style = 10
    chart.title = "PM2.5 and Ozone: Site vs. Benchmarks"
    chart.y_axis.title = None
    chart.x_axis.title = "Concentration"
    cats = Reference(ws, min_col=1, min_row=chart_first_row, max_row=chart_last_row)
    data = Reference(ws, min_col=2, max_col=3, min_row=chart_hdr_row, max_row=chart_last_row)
    chart.add_data(data, titles_from_data=True)
    chart.set_categories(cats)
    chart.series[0].graphicalProperties.solidFill = DIM_COLORS["public_health"][2:]
    chart.series[1].graphicalProperties.solidFill = DIM_COLORS["grid_reliability"][2:]
    chart.width = 24
    chart.height = 11
    ws.add_chart(chart, f"E3")

    # ── Sub-score calculation (0-100) ────────────────────────────────────────
    row = _section_bar(ws, row, "4. Sub-Score Calculation (weights: 35% / 25% / 20% / 20%)", 6)
    _label_cell(ws, row, 1, "Sub-Indicator", bold=True, bg=GREY_ROW)
    _label_cell(ws, row, 2, "Value", bold=True, bg=GREY_ROW)
    _label_cell(ws, row, 3, "Weight", bold=True, bg=GREY_ROW)
    _label_cell(ws, row, 4, "Weighted", bold=True, bg=GREY_ROW)
    _label_cell(ws, row, 5, "Formula", bold=True, bg=GREY_ROW)
    row += 1

    pollution_burden_row = row
    row = _row_kv_input(ws, row, "Pollution burden score (EJScreen, 0-100)", ej.pollution_burden, fmt=NUM_FMT)
    under5_row = row
    row = _row_kv_input(ws, row, "Pct population under 5", ej.pct_under_5, fmt="0.000",
                         note="EJScreen UNDER5PCT, fraction of population")
    over64_row = row
    row = _row_kv_input(ws, row, "Pct population over 64", ej.pct_over_64, fmt="0.000",
                         note="EJScreen OVER64PCT, fraction of population")
    lowinc_row = row
    row = _row_kv_input(ws, row, "Pct low income", ej.pct_low_income, fmt="0.000",
                         note="EJScreen LOWINCPCT, fraction of population")
    row += 1

    sub_rows = {}

    # 1. Avoided mortality (35%)
    r = row
    _label_cell(ws, r, 1, "Avoided mortality risk")
    _formula_cell(ws, r, 2,
                   f"=MIN(100,MIN(B{avoided_pm25_row}/(B{site_pm25_row}*1000+1)*100,100)*5)",
                   fmt=NUM_FMT, align="center")
    _input_cell(ws, r, 3, _sc_ph._WEIGHTS["avoided_mortality"], fmt=PCT_FMT)
    _formula_cell(ws, r, 4, f"=B{r}*C{r}", fmt=NUM_FMT, align="center")
    ws.cell(row=r, column=5, value="MIN(100, MIN(avoided PM2.5 lbs/(site PM2.5*1000+1)*100,100)*5)").font = \
        _body_font(size=8, italic=True, color="FF666666")
    sub_rows["avoided_mortality"] = r
    row += 1

    # 2. Pollution burden (25%)
    r = row
    _label_cell(ws, r, 1, "Pollution burden")
    _formula_cell(ws, r, 2, f"=MIN(100,B{pollution_burden_row})", fmt=NUM_FMT, align="center")
    _input_cell(ws, r, 3, _sc_ph._WEIGHTS["pollution_burden"], fmt=PCT_FMT)
    _formula_cell(ws, r, 4, f"=B{r}*C{r}", fmt=NUM_FMT, align="center")
    sub_rows["pollution_burden"] = r
    row += 1

    # 3. Vulnerable population exposure (20%)
    r = row
    _label_cell(ws, r, 1, "Vulnerable population exposure")
    _formula_cell(ws, r, 2, f"=MIN(100,(B{under5_row}+B{over64_row}+B{lowinc_row})*1.5)",
                   fmt=NUM_FMT, align="center")
    _input_cell(ws, r, 3, _sc_ph._WEIGHTS["vulnerable_pop"], fmt=PCT_FMT)
    _formula_cell(ws, r, 4, f"=B{r}*C{r}", fmt=NUM_FMT, align="center")
    sub_rows["vulnerable_pop"] = r
    row += 1

    # 4. Health value intensity (20%)
    mw_equiv_row = row
    row = _row_kv_formula(ws, row, "MW-equivalent (for $/MW normalisation)",
                           f"=MAX({ANNUAL_GEN_MWH}/8760/0.28,1)", fmt=NUM_FMT)
    r = row
    _label_cell(ws, r, 1, "Health value intensity")
    _formula_cell(ws, r, 2, f"=MIN(100,(B{annual_value_row}/B{mw_equiv_row})/500*100)",
                   fmt=NUM_FMT, align="center")
    _input_cell(ws, r, 3, _sc_ph._WEIGHTS["health_value_intensity"], fmt=PCT_FMT)
    _formula_cell(ws, r, 4, f"=B{r}*C{r}", fmt=NUM_FMT, align="center")
    sub_rows["health_value_intensity"] = r
    row += 2

    score_row = row
    weighted_refs = "+".join(f"D{sub_rows[k]}" for k in
                              ["avoided_mortality", "pollution_burden", "vulnerable_pop", "health_value_intensity"])
    row = _row_kv_formula(ws, row, "PUBLIC HEALTH SCORE (0-100)", f"=ROUND({weighted_refs},1)",
                           fmt=NUM_FMT, bold=True,
                           note="Sum of weighted sub-scores — matches src/scoring/public_health.py exactly")
    ws.cell(row=score_row, column=1).fill = _fill(color)
    ws.cell(row=score_row, column=1).font = _hdr_font(size=11, color="FFFFFFFF")
    ws.cell(row=score_row, column=2).font = _body_font(size=13, bold=True)

    _name(wb, PH_SCORE, title, f"B{score_row}")
    _name(wb, "PH_CO2_ANNUAL", title, f"C{co2_benefit_row}")
    _name(wb, PH_ANNUAL, title, f"B{annual_value_row}")
    _name(wb, PH_NPV, title, f"B{npv_row}")

    _set_col_widths(ws, {"A": 42, "B": 16, "C": 12, "D": 12, "E": 46, "F": 10})
    _set_print_landscape(ws)


# ─── Tab 4: Economic Development ──────────────────────────────────────────────

def _build_economic_development_tab(wb, result) -> None:
    title = SHEET_TITLES["economic_development"]
    ws = wb.create_sheet(title)
    color = DIM_COLORS["economic_development"]
    project = result.project
    census = result.census_data
    tech = project.technology

    mult = _sc_ed._JEDI[tech]
    prop_tax_per_mw = _sc_ed._PROPERTY_TAX_PER_MW[tech]
    is_leased = tech in _sc_ed._LEASED_TECHS
    lease_rate = _sc_ed._LEASE_PER_MW if is_leased else 0.0

    _title_band(ws, "Economic Development — Calculation Detail", 6, color=color)
    row = 3

    # ── JEDI model inputs ────────────────────────────────────────────────────
    row = _section_bar(ws, row, "1. NREL JEDI Model Inputs", 6)
    _label_cell(ws, row, 1, "Input", bold=True, bg=GREY_ROW)
    _label_cell(ws, row, 2, "Value", bold=True, bg=GREY_ROW)
    _label_cell(ws, row, 3, "Source / Note", bold=True, bg=GREY_ROW)
    row += 1

    cap_row = row
    row = _row_kv_formula(ws, row, "Project capacity (MW)", f"={CAPACITY_MW}", fmt=NUM_FMT)
    construct_mult_row = row
    row = _row_kv_input(ws, row, "Construction jobs multiplier (FTE/MW)", mult["construct"], fmt=NUM2_FMT,
                         note=f"NREL JEDI, {tech.value}")
    om_mult_row = row
    row = _row_kv_input(ws, row, "Permanent O&M jobs multiplier (FTE/MW)", mult["om"], fmt=NUM2_FMT,
                         note=f"NREL JEDI, {tech.value}")
    wage_row = row
    row = _row_kv_input(ws, row, "Average wage ($/yr)", mult["avg_wage"], fmt=MONEY_FMT,
                         note=f"NREL JEDI, {tech.value}")
    row += 1

    # ── Direct employment ────────────────────────────────────────────────────
    row = _section_bar(ws, row, "2. Direct Employment", 6)
    construction_jobs_row = row
    row = _row_kv_formula(ws, row, "Construction jobs (FTE)",
                           f"=ROUND(B{cap_row}*B{construct_mult_row},0)", fmt=INT_FMT,
                           note="= capacity (MW) x construction multiplier")
    permanent_jobs_row = row
    row = _row_kv_formula(ws, row, "Permanent O&M jobs (FTE)",
                           f"=ROUND(B{cap_row}*B{om_mult_row},0)", fmt=INT_FMT,
                           note="= capacity (MW) x O&M multiplier")
    constr_wages_row = row
    row = _row_kv_formula(ws, row, "Total construction wages ($, one-time)",
                           f"=B{construction_jobs_row}*B{wage_row}*2", fmt=MONEY_FMT,
                           note="= construction jobs x avg wage x 2 years (assumed construction span)")
    om_wages_row = row
    row = _row_kv_formula(ws, row, "Annual O&M wages ($/yr)",
                           f"=B{permanent_jobs_row}*B{wage_row}", fmt=MONEY_FMT,
                           note="= permanent jobs x avg wage")
    row += 1

    # ── Fiscal flows ──────────────────────────────────────────────────────────
    row = _section_bar(ws, row, "3. Fiscal Flows", 6)
    prop_tax_rate_row = row
    row = _row_kv_input(ws, row, "Property tax rate ($/MW/yr)", prop_tax_per_mw, fmt=MONEY_FMT,
                         note=f"LBNL Wind/Solar survey median, {tech.value}")
    prop_tax_row = row
    row = _row_kv_formula(ws, row, "Annual property tax ($/yr)",
                           f"=B{cap_row}*B{prop_tax_rate_row}", fmt=MONEY_FMT)
    lease_rate_row = row
    row = _row_kv_input(ws, row, "Land lease rate ($/MW/yr)", lease_rate, fmt=MONEY_FMT,
                         note="$1,200/MW/yr for ground-mount technologies; $0 otherwise" if is_leased
                              else "Not applicable — not a ground-mount leased technology")
    lease_row = row
    row = _row_kv_formula(ws, row, "Annual lease payments ($/yr)",
                           f"=B{cap_row}*B{lease_rate_row}", fmt=MONEY_FMT)
    row += 1

    annual_row = row
    row = _row_kv_formula(ws, row, "Annual economic value ($/yr)",
                           f"=B{om_wages_row}+B{prop_tax_row}+B{lease_row}", fmt=MONEY_FMT, bold=True,
                           note="O&M wages + property tax + lease payments")
    npv_row = row
    row = _row_kv_formula(
        ws, row, "Economic development NPV ($)",
        f"=B{constr_wages_row}+B{annual_row}*(1-(1+{DISCOUNT_RATE})^-{CONTRACT_YEARS})/{DISCOUNT_RATE}",
        fmt=MONEY_FMT, bold=True,
        note="Construction wages (undiscounted, one-time) + PV annuity of annual value over the contract term",
    )
    row += 1

    # ── Unemployment / poverty vs benchmarks (conditional formatting) ───────
    row = _section_bar(ws, row, "4. Local Economic Need vs. Benchmarks", 6)
    _label_cell(ws, row, 1, "Indicator", bold=True, bg=GREY_ROW)
    _label_cell(ws, row, 2, "Local (site tract)", bold=True, bg=GREY_ROW)
    _label_cell(ws, row, 3, "State avg (editable)", bold=True, bg=GREY_ROW)
    _label_cell(ws, row, 4, "National avg", bold=True, bg=GREY_ROW)
    row += 1

    local_unemp_row = row
    _label_cell(ws, row, 1, "Unemployment rate (%)")
    _input_cell(ws, row, 2, census.unemployment_rate, fmt=NUM_FMT)
    state_unemp_row = row
    _input_cell(ws, row, 3, NATIONAL_UNEMPLOYMENT_RATE, fmt=NUM_FMT)
    _input_cell(ws, row, 4, NATIONAL_UNEMPLOYMENT_RATE, fmt=NUM_FMT)
    ws.cell(row=row, column=3).font = _body_font(italic=True)
    row += 1
    _label_cell(ws, row, 1, "  (state figure not auto-sourced — placeholder defaults to national average; "
                             "replace with BLS LAUS state figure)", italic=True)
    ws.cell(row=row, column=1).font = _body_font(size=8, italic=True, color="FF666666")
    ws.merge_cells(start_row=row, start_column=1, end_row=row, end_column=4)
    row += 1

    local_pov_row = row
    _label_cell(ws, row, 1, "Poverty rate (%)")
    _input_cell(ws, row, 2, census.poverty_rate, fmt=NUM_FMT)
    state_pov_row = row
    _input_cell(ws, row, 3, NATIONAL_POVERTY_RATE, fmt=NUM_FMT)
    _input_cell(ws, row, 4, NATIONAL_POVERTY_RATE, fmt=NUM_FMT)
    ws.cell(row=row, column=3).font = _body_font(italic=True)
    row += 1
    _label_cell(ws, row, 1, "  (state figure not auto-sourced — placeholder defaults to national average; "
                             "replace with Census SAIPE state figure)", italic=True)
    ws.cell(row=row, column=1).font = _body_font(size=8, italic=True, color="FF666666")
    ws.merge_cells(start_row=row, start_column=1, end_row=row, end_column=4)
    row += 2

    # Conditional formatting: green if local is BETTER (lower) than state avg, red if worse
    for local_ref, state_ref in [(f"B{local_unemp_row}", f"C{state_unemp_row}"),
                                  (f"B{local_pov_row}",   f"C{state_pov_row}")]:
        ws.conditional_formatting.add(
            local_ref,
            CellIsRule(operator="lessThan", formula=[state_ref],
                       fill=_fill(GOOD_FILL), font=Font(color=GOOD_FONT)),
        )
        ws.conditional_formatting.add(
            local_ref,
            CellIsRule(operator="greaterThan", formula=[state_ref],
                       fill=_fill(BAD_FILL), font=Font(color=BAD_FONT)),
        )

    # ── Sub-score calculation ────────────────────────────────────────────────
    row = _section_bar(ws, row, "5. Sub-Score Calculation (weights: 30% / 25% / 25% / 20%)", 6)
    _label_cell(ws, row, 1, "Sub-Indicator", bold=True, bg=GREY_ROW)
    _label_cell(ws, row, 2, "Value", bold=True, bg=GREY_ROW)
    _label_cell(ws, row, 3, "Weight", bold=True, bg=GREY_ROW)
    _label_cell(ws, row, 4, "Weighted", bold=True, bg=GREY_ROW)
    _label_cell(ws, row, 5, "Formula", bold=True, bg=GREY_ROW)
    row += 1

    pop_row = row
    row = _row_kv_input(ws, row, "Census-tract population", census.population, fmt=INT_FMT)
    median_income_row = row
    row = _row_kv_input(ws, row, "Median household income ($)", census.median_household_income, fmt=MONEY_FMT)
    row += 1

    sub_rows = {}

    r = row
    _label_cell(ws, r, 1, "Employment impact")
    _formula_cell(ws, r, 2,
                   f"=MIN(100,(B{permanent_jobs_row}/MAX(B{pop_row}*(B{local_unemp_row}/100),1))*1000)",
                   fmt=NUM_FMT, align="center")
    _input_cell(ws, r, 3, _sc_ed._WEIGHTS["employment_impact"], fmt=PCT_FMT)
    _formula_cell(ws, r, 4, f"=B{r}*C{r}", fmt=NUM_FMT, align="center")
    sub_rows["employment_impact"] = r
    row += 1

    r = row
    _label_cell(ws, r, 1, "Wage quality")
    _formula_cell(ws, r, 2, f"=MIN(100,(B{wage_row}/MAX(B{median_income_row},1))*60)",
                   fmt=NUM_FMT, align="center")
    _input_cell(ws, r, 3, _sc_ed._WEIGHTS["wage_quality"], fmt=PCT_FMT)
    _formula_cell(ws, r, 4, f"=B{r}*C{r}", fmt=NUM_FMT, align="center")
    sub_rows["wage_quality"] = r
    row += 1

    r = row
    _label_cell(ws, r, 1, "Tax revenue significance")
    _formula_cell(ws, r, 2, f"=MIN(100,B{prop_tax_row}/100000*50)", fmt=NUM_FMT, align="center")
    _input_cell(ws, r, 3, _sc_ed._WEIGHTS["tax_revenue"], fmt=PCT_FMT)
    _formula_cell(ws, r, 4, f"=B{r}*C{r}", fmt=NUM_FMT, align="center")
    sub_rows["tax_revenue"] = r
    row += 1

    r = row
    _label_cell(ws, r, 1, "Community economic need")
    _formula_cell(ws, r, 2, f"=MIN(100,(B{local_pov_row}*2)+(B{local_unemp_row}*5))",
                   fmt=NUM_FMT, align="center")
    _input_cell(ws, r, 3, _sc_ed._WEIGHTS["community_need"], fmt=PCT_FMT)
    _formula_cell(ws, r, 4, f"=B{r}*C{r}", fmt=NUM_FMT, align="center")
    sub_rows["community_need"] = r
    row += 2

    score_row = row
    weighted_refs = "+".join(f"D{sub_rows[k]}" for k in
                              ["employment_impact", "wage_quality", "tax_revenue", "community_need"])
    row = _row_kv_formula(ws, row, "ECONOMIC DEVELOPMENT SCORE (0-100)", f"=ROUND({weighted_refs},1)",
                           fmt=NUM_FMT, bold=True,
                           note="Sum of weighted sub-scores — matches src/scoring/economic_development.py exactly")
    ws.cell(row=score_row, column=1).fill = _fill(color)
    ws.cell(row=score_row, column=1).font = _hdr_font(size=11, color="FFFFFFFF")
    ws.cell(row=score_row, column=2).font = _body_font(size=13, bold=True)

    _name(wb, ED_SCORE, title, f"B{score_row}")
    _name(wb, ED_ANNUAL, title, f"B{annual_row}")
    _name(wb, ED_NPV, title, f"B{npv_row}")
    _name(wb, "ED_UPFRONT", title, f"B{constr_wages_row}")

    _set_col_widths(ws, {"A": 42, "B": 16, "C": 14, "D": 12, "E": 46, "F": 10})
    _set_print_landscape(ws)


# ─── Tab 5: Ecosystem Services ────────────────────────────────────────────────

def _build_ecosystem_services_tab(wb, result) -> None:
    title = SHEET_TITLES["ecosystem_services"]
    ws = wb.create_sheet(title)
    color = DIM_COLORS["ecosystem_services"]
    project = result.project
    grid = result.grid_data
    tech = project.technology

    land_per_mw = _sc_es._LAND_USE[tech]
    habitat_score = _sc_es._HABITAT_SCORES[tech]
    is_wind = tech == Technology.ONSHORE_WIND

    _title_band(ws, "Ecosystem Services — Calculation Detail", 6, color=color)
    row = 3

    # ── Land use ──────────────────────────────────────────────────────────────
    row = _section_bar(ws, row, "1. Land Use (NREL / Denholm et al. land-use requirements)", 6)
    cap_row = row
    row = _row_kv_formula(ws, row, "Project capacity (MW)", f"={CAPACITY_MW}", fmt=NUM_FMT)
    land_per_mw_row = row
    row = _row_kv_input(ws, row, "Land disturbance (acres/MW)", land_per_mw, fmt=NUM2_FMT,
                         note=f"NREL land-use requirements, {tech.value}")
    total_acres_row = row
    row = _row_kv_formula(ws, row, "Total project acres", f"=B{cap_row}*B{land_per_mw_row}", fmt=NUM_FMT)
    if is_wind:
        disturbed_row = row
        row = _row_kv_formula(ws, row, "Disturbed acres (access roads/pads only)",
                               f"=B{cap_row}*{_sc_es._WIND_DIRECT_DISTURB_ACRES_PER_MW}", fmt=NUM_FMT,
                               note="Onshore wind: most project area remains farmable; only pads/roads are disturbed")
    else:
        disturbed_row = row
        row = _row_kv_formula(ws, row, "Disturbed acres", f"=B{total_acres_row}", fmt=NUM_FMT)
    row += 1

    # ── Avoided water consumption ────────────────────────────────────────────
    row = _section_bar(ws, row, "2. Avoided Water Consumption (Macknick et al. 2012)", 6)
    annual_gen_row = row
    row = _row_kv_formula(ws, row, "Annual generation (MWh)", f"={ANNUAL_GEN_MWH}", fmt=INT_FMT)
    coal_pct_row = row
    row = _row_kv_formula(ws, row, "Grid coal generation (%)", f"={GR_COAL_PCT}", fmt=NUM_FMT,
                           note="from Grid Reliability tab")
    gas_pct_row = row
    row = _row_kv_formula(ws, row, "Grid gas generation (%)", f"={GR_GAS_PCT}", fmt=NUM_FMT,
                           note="from Grid Reliability tab")
    coal_water_row = row
    row = _row_kv_input(ws, row, "Coal cooling water (gal/kWh)",
                         _sc_es._THERMAL_WATER_GAL_PER_KWH["coal"], fmt="0.00",
                         note="Macknick et al. (2012), Table 2 median")
    gas_water_row = row
    row = _row_kv_input(ws, row, "Gas combined-cycle cooling water (gal/kWh)",
                         _sc_es._THERMAL_WATER_GAL_PER_KWH["gas_cc"], fmt="0.00",
                         note="Macknick et al. (2012), Table 2 median")
    avoided_water_row = row
    row = _row_kv_formula(
        ws, row, "Avoided water consumption (gal/yr)",
        f"=(B{annual_gen_row}*B{coal_pct_row}/100)*B{coal_water_row}*1000"
        f"+(B{annual_gen_row}*B{gas_pct_row}/100)*B{gas_water_row}*1000",
        fmt=INT_FMT, bold=True,
        note="(gen x coal%% x coal water factor + gen x gas%% x gas water factor) x 1000 kWh/MWh",
    )
    row += 1

    # ── Monetised values ──────────────────────────────────────────────────────
    row = _section_bar(ws, row, "3. Monetised Ecosystem Values", 6)
    water_rate_row = row
    row = _row_kv_input(ws, row, "Water replacement value ($/1,000 gal)",
                         _sc_es._WATER_VALUE_PER_1000_GAL, fmt=MONEY2_FMT, note="EPA water replacement cost")
    water_value_row = row
    row = _row_kv_formula(ws, row, "Water value ($/yr)",
                           f"=B{avoided_water_row}*B{water_rate_row}/1000", fmt=MONEY_FMT)
    seq_rate_row = row
    row = _row_kv_input(ws, row, "Grassland sequestration (tCO2/acre/yr)",
                         _sc_es._SEQUESTRATION_TCO2_PER_ACRE_YR, fmt=NUM2_FMT, note="IWG grassland baseline")
    scc_row = row
    row = _row_kv_input(ws, row, "Social Cost of Carbon ($/tCO2)", _sc_es._SCC_PER_TCO2, fmt=MONEY2_FMT,
                         note="IWG Social Cost of Carbon, 2023$")
    lost_seq_row = row
    row = _row_kv_formula(
        ws, row, "Lost sequestration value ($/yr)",
        f"=IF(B{disturbed_row}>0,B{disturbed_row}*B{seq_rate_row}*B{scc_row},0)", fmt=MONEY_FMT,
        note="Carbon sequestration foregone from converting land out of grassland baseline",
    )
    row += 1

    raw_annual_row = row
    row = _row_kv_formula(ws, row, "Net annual ecosystem value, raw ($/yr)",
                           f"=B{water_value_row}-B{lost_seq_row}", fmt=MONEY_FMT,
                           note="Water value minus lost sequestration value — can be negative")
    display_annual_row = row
    row = _row_kv_formula(ws, row, "Net annual ecosystem value, reported ($/yr)",
                           f"=MAX(B{raw_annual_row},0)", fmt=MONEY_FMT, bold=True,
                           note="Reported value floors at $0 (matches src/scoring/ecosystem_services.py); "
                                "NPV below uses the raw (unfloored) value, same as the Python source")
    npv_row = row
    row = _row_kv_formula(
        ws, row, "Ecosystem services NPV ($)",
        f"=B{raw_annual_row}*(1-(1+{DISCOUNT_RATE})^-{CONTRACT_YEARS})/{DISCOUNT_RATE}",
        fmt=MONEY_FMT, bold=True,
    )
    row += 1

    # ── Sub-score calculation ────────────────────────────────────────────────
    row = _section_bar(ws, row, "4. Sub-Score Calculation (weights: 30% / 30% / 25% / 15%)", 6)
    _label_cell(ws, row, 1, "Sub-Indicator", bold=True, bg=GREY_ROW)
    _label_cell(ws, row, 2, "Value", bold=True, bg=GREY_ROW)
    _label_cell(ws, row, 3, "Weight", bold=True, bg=GREY_ROW)
    _label_cell(ws, row, 4, "Weighted", bold=True, bg=GREY_ROW)
    _label_cell(ws, row, 5, "Formula", bold=True, bg=GREY_ROW)
    row += 1

    ef_row = row
    row = _row_kv_formula(ws, row, "Grid emission factor (tCO2/MWh)", f"={GR_EMISSION_FACTOR}", fmt=NUM2_FMT,
                           note="from Grid Reliability tab")
    row += 1

    sub_rows = {}
    r = row
    _label_cell(ws, r, 1, "Land use efficiency")
    _formula_cell(ws, r, 2, f"=MAX(0,MIN(100,100-B{land_per_mw_row}*2))", fmt=NUM_FMT, align="center")
    _input_cell(ws, r, 3, _sc_es._WEIGHTS["land_efficiency"], fmt=PCT_FMT)
    _formula_cell(ws, r, 4, f"=B{r}*C{r}", fmt=NUM_FMT, align="center")
    sub_rows["land_efficiency"] = r
    row += 1

    r = row
    _label_cell(ws, r, 1, "Water savings")
    _formula_cell(ws, r, 2, f"=MIN(100,(B{avoided_water_row}/MAX({ANNUAL_GEN_MWH},1))*200)",
                   fmt=NUM_FMT, align="center")
    _input_cell(ws, r, 3, _sc_es._WEIGHTS["water_savings"], fmt=PCT_FMT)
    _formula_cell(ws, r, 4, f"=B{r}*C{r}", fmt=NUM_FMT, align="center")
    sub_rows["water_savings"] = r
    row += 1

    r = row
    _label_cell(ws, r, 1, "Carbon displacement (grid dirtiness)")
    _formula_cell(ws, r, 2, f"=MIN(100,B{ef_row}*180)", fmt=NUM_FMT, align="center")
    _input_cell(ws, r, 3, _sc_es._WEIGHTS["carbon_displacement"], fmt=PCT_FMT)
    _formula_cell(ws, r, 4, f"=B{r}*C{r}", fmt=NUM_FMT, align="center")
    sub_rows["carbon_displacement"] = r
    row += 1

    r = row
    _label_cell(ws, r, 1, "Habitat compatibility")
    _input_cell(ws, r, 2, habitat_score, fmt=NUM_FMT)
    _input_cell(ws, r, 3, _sc_es._WEIGHTS["habitat"], fmt=PCT_FMT)
    _formula_cell(ws, r, 4, f"=B{r}*C{r}", fmt=NUM_FMT, align="center")
    sub_rows["habitat"] = r
    ws.cell(row=r, column=5, value=f"Static technology compatibility score, {tech.value}").font = \
        _body_font(size=8, italic=True, color="FF666666")
    row += 2

    score_row = row
    weighted_refs = "+".join(f"D{sub_rows[k]}" for k in
                              ["land_efficiency", "water_savings", "carbon_displacement", "habitat"])
    row = _row_kv_formula(ws, row, "ECOSYSTEM SERVICES SCORE (0-100)", f"=ROUND({weighted_refs},1)",
                           fmt=NUM_FMT, bold=True,
                           note="Sum of weighted sub-scores — matches src/scoring/ecosystem_services.py exactly")
    ws.cell(row=score_row, column=1).fill = _fill(color)
    ws.cell(row=score_row, column=1).font = _hdr_font(size=11, color="FFFFFFFF")
    ws.cell(row=score_row, column=2).font = _body_font(size=13, bold=True)

    _name(wb, ES_SCORE, title, f"B{score_row}")
    _name(wb, ES_ANNUAL, title, f"B{display_annual_row}")
    _name(wb, ES_NPV, title, f"B{npv_row}")
    _name(wb, "ES_RECURRING", title, f"B{raw_annual_row}")

    _set_col_widths(ws, {"A": 42, "B": 16, "C": 12, "D": 12, "E": 46, "F": 10})
    _set_print_landscape(ws)
    # end _build_ecosystem_services_tab


# ─── Tab 6: Community Benefits ────────────────────────────────────────────────

def _build_community_benefits_tab(wb, result) -> None:
    title = SHEET_TITLES["community_benefits"]
    ws = wb.create_sheet(title)
    color = DIM_COLORS["community_benefits"]
    project = result.project
    ej = result.ej_data
    census = result.census_data

    _title_band(ws, "Community Benefits — Calculation Detail", 6, color=color)
    row = 3

    # ── EJScreen indicator breakdown ─────────────────────────────────────────
    row = _section_bar(ws, row, "1. EJScreen Indicator Breakdown vs. National Reference", 6)
    _label_cell(ws, row, 1,
                "Note: Traffic proximity and lead-paint indicators are part of EPA's full EJScreen "
                "report but are not fields in this tool's data model; the 9 indicators actually "
                "captured by the EJScreen connector are shown below instead.",
                italic=True, wrap=True)
    ws.cell(row=row, column=1).font = _body_font(size=8, italic=True, color="FF666666")
    ws.merge_cells(start_row=row, start_column=1, end_row=row, end_column=6)
    row += 1

    _label_cell(ws, row, 1, "Indicator", bold=True, bg=GREY_ROW)
    _label_cell(ws, row, 2, "Site value", bold=True, bg=GREY_ROW)
    _label_cell(ws, row, 3, "National reference", bold=True, bg=GREY_ROW)
    _label_cell(ws, row, 4, "Type", bold=True, bg=GREY_ROW)
    _label_cell(ws, row, 5, "Site vs. national", bold=True, bg=GREY_ROW)
    row += 1

    indicator_rows = {}
    concentration_indicators = [
        ("PM2.5 (ug/m3)",               "pm25",              NUM2_FMT),
        ("Ozone (ppb)",                 "ozone",             NUM_FMT),
        ("Diesel PM (ug/m3)",           "diesel_pm",         NUM2_FMT),
        ("Air toxics cancer risk",      "air_toxics_cancer", NUM_FMT),
        ("Air toxics respiratory HI",   "air_toxics_resp",   NUM2_FMT),
        ("Wastewater discharge indicator", "wastewater",     NUM2_FMT),
    ]
    percentile_indicators = [
        ("Superfund proximity (percentile)",      "proximity_superfund"),
        ("RMP facility proximity (percentile)",   "proximity_rmp"),
        ("Hazardous waste proximity (percentile)", "proximity_hazwaste"),
    ]

    for label, field, fmt in concentration_indicators:
        site_val = getattr(ej, field)
        natl_val = getattr(_EJ_NATIONAL, field)
        r = row
        _label_cell(ws, r, 1, label)
        _input_cell(ws, r, 2, site_val, fmt=fmt)
        _input_cell(ws, r, 3, natl_val, fmt=fmt)
        _label_cell(ws, r, 4, "Raw concentration")
        _formula_cell(ws, r, 5, f"=(B{r}-C{r})/C{r}", fmt=PCT_FMT, align="center")
        indicator_rows[field] = r
        row += 1

    for label, field in percentile_indicators:
        site_val = getattr(ej, field)
        r = row
        _label_cell(ws, r, 1, label)
        _input_cell(ws, r, 2, site_val, fmt=NUM_FMT)
        _input_cell(ws, r, 3, 50.0, fmt=NUM_FMT)
        ws.cell(row=r, column=3).font = _body_font(italic=True)
        _label_cell(ws, r, 4, "0-100 percentile")
        _formula_cell(ws, r, 5, f"=(B{r}-C{r})/C{r}", fmt=PCT_FMT, align="center")
        indicator_rows[field] = r
        row += 1
    row += 1
    _label_cell(ws, row, 1,
                "National reference for raw-concentration rows: EPA EJScreen 2022 national percentile "
                "tables. Percentile rows compare against 50 (the national median, by definition).",
                italic=True, wrap=True)
    ws.cell(row=row, column=1).font = _body_font(size=8, italic=True, color="FF666666")
    ws.merge_cells(start_row=row, start_column=1, end_row=row, end_column=6)
    row += 2

    # ── Composite EJ index ───────────────────────────────────────────────────
    row = _section_bar(ws, row, "2. Composite EJ Index", 6)
    ej_index_row = row
    row = _row_kv_input(ws, row, "EJ Index (composite percentile)", ej.ej_index, fmt=NUM_FMT,
                         note="Returned directly by the EPA EJScreen API — EPA's own methodology "
                              "combines percentile-ranked pollution burden with a demographic index "
                              "to produce this composite; this tool consumes it as-is, not recomputed")
    ej40_threshold_row = row
    row = _row_kv_input(ws, row, "Justice40 EJ community threshold (percentile)",
                         _sc_cb._EJ_COMMUNITY_PERCENTILE, fmt=NUM_FMT)
    ej_flag_row = row
    row = _row_kv_formula(ws, row, "EJ community flag",
                           f'=IF(B{ej_index_row}>=B{ej40_threshold_row},"YES","No")', bold=True,
                           note="TRUE when EJ Index >= 80th percentile")
    row += 1

    # ── Energy burden ─────────────────────────────────────────────────────────
    row = _section_bar(ws, row, "3. Energy Burden (DOE LEAD methodology)", 6)
    avg_energy_cost_row = row
    row = _row_kv_input(ws, row, "Average residential energy cost ($/yr)",
                         _sc_cb._AVG_ENERGY_COST_USD, fmt=MONEY_FMT, note="National average proxy")
    median_income_row = row
    row = _row_kv_input(ws, row, "Median household income ($)", census.median_household_income, fmt=MONEY_FMT)
    burden_row = row
    row = _row_kv_formula(ws, row, "Energy burden (%)",
                           f"=B{avg_energy_cost_row}/MAX(B{median_income_row},1)*100", fmt=NUM_FMT,
                           note="DOE defines >6% as high energy burden")
    row += 1

    # ── IRA energy community eligibility ────────────────────────────────────
    row = _section_bar(ws, row, "4. IRA Section 48(e) Energy Community Eligibility", 6)
    unemp_row = row
    row = _row_kv_input(ws, row, "Local unemployment rate (%)", census.unemployment_rate, fmt=NUM_FMT)
    unemp_threshold_row = row
    row = _row_kv_input(ws, row, "  Unemployment threshold (%)", _sc_cb._IRA_UNEMPLOYMENT_THRESHOLD, fmt=NUM_FMT,
                         note="National average proxy")
    superfund_row = row
    row = _row_kv_formula(ws, row, "Superfund proximity (percentile)", f"=B{indicator_rows['proximity_superfund']}",
                           fmt=NUM_FMT)
    superfund_threshold_row = row
    row = _row_kv_input(ws, row, "  Superfund proximity threshold (percentile, brownfield proxy)",
                         _sc_cb._IRA_SUPERFUND_PERCENTILE, fmt=NUM_FMT)
    poverty_row = row
    row = _row_kv_input(ws, row, "Local poverty rate (%)", census.poverty_rate, fmt=NUM_FMT)
    poverty_threshold_row = row
    row = _row_kv_input(ws, row, "  Poverty rate threshold (%, fossil-community proxy)",
                         _sc_cb._IRA_POVERTY_THRESHOLD, fmt=NUM_FMT)
    ira_flag_row = row
    row = _row_kv_formula(
        ws, row, "IRA energy community flag",
        f'=IF(OR(B{unemp_row}>=B{unemp_threshold_row},B{superfund_row}>B{superfund_threshold_row},'
        f'B{poverty_row}>B{poverty_threshold_row}),"YES","No")',
        bold=True, note="TRUE if ANY of: unemployment >= threshold, superfund proximity > threshold, "
                        "poverty rate > threshold",
    )
    row += 1

    # ── Monetised community benefit ─────────────────────────────────────────
    row = _section_bar(ws, row, "5. Monetised Community Benefit Potential", 6)
    ira_bonus_rate_row = row
    row = _row_kv_input(ws, row, "IRA bonus credit value ($/MW)", _sc_cb._IRA_BONUS_PER_MW, fmt=MONEY_FMT)
    ira_bonus_row = row
    row = _row_kv_formula(ws, row, "IRA bonus value ($)",
                           f'=IF(B{ira_flag_row}="YES",{CAPACITY_MW}*B{ira_bonus_rate_row},0)', fmt=MONEY_FMT)
    cba_rate_row = row
    row = _row_kv_input(ws, row, "Community Benefit Agreement value ($/MW/yr)", _sc_cb._CBA_PER_MW_YR,
                         fmt=MONEY_FMT)
    cba_row = row
    row = _row_kv_formula(
        ws, row, "CBA value ($, contract term)",
        f'=IF(B{ej_flag_row}="YES",{CAPACITY_MW}*B{cba_rate_row}*{CONTRACT_YEARS},0)', fmt=MONEY_FMT,
    )
    annual_row = row
    row = _row_kv_formula(ws, row, "Annual community value ($/yr)",
                           f"=(B{ira_bonus_row}/{CONTRACT_YEARS})+(B{cba_row}/{CONTRACT_YEARS})",
                           fmt=MONEY_FMT, bold=True)
    npv_row = row
    row = _row_kv_formula(
        ws, row, "Community benefits NPV ($)",
        f"=B{annual_row}*(1-(1+{DISCOUNT_RATE})^-{CONTRACT_YEARS})/{DISCOUNT_RATE}",
        fmt=MONEY_FMT, bold=True,
    )
    row += 1

    # ── Sub-score calculation ────────────────────────────────────────────────
    row = _section_bar(ws, row, "6. Sub-Score Calculation (weights: 30% / 20% / 25% / 15% / 10%)", 6)
    _label_cell(ws, row, 1, "Sub-Indicator", bold=True, bg=GREY_ROW)
    _label_cell(ws, row, 2, "Value", bold=True, bg=GREY_ROW)
    _label_cell(ws, row, 3, "Weight", bold=True, bg=GREY_ROW)
    _label_cell(ws, row, 4, "Weighted", bold=True, bg=GREY_ROW)
    _label_cell(ws, row, 5, "Formula", bold=True, bg=GREY_ROW)
    row += 1

    pct_minority_row = row
    row = _row_kv_input(ws, row, "Pct minority (fraction)", ej.pct_minority, fmt="0.000")
    pct_lowinc_row = row
    row = _row_kv_input(ws, row, "Pct low income (fraction)", ej.pct_low_income, fmt="0.000")
    pct_lingiso_row = row
    row = _row_kv_input(ws, row, "Pct linguistically isolated (fraction)", ej.pct_linguistically_isolated,
                         fmt="0.000")
    per_capita_row = row
    row = _row_kv_input(ws, row, "Per-capita income ($)", census.per_capita_income, fmt=MONEY_FMT)
    row += 1

    sub_rows = {}
    r = row
    _label_cell(ws, r, 1, "EJ index")
    _formula_cell(ws, r, 2, f"=MIN(100,B{ej_index_row})", fmt=NUM_FMT, align="center")
    _input_cell(ws, r, 3, _sc_cb._WEIGHTS["ej_index"], fmt=PCT_FMT)
    _formula_cell(ws, r, 4, f"=B{r}*C{r}", fmt=NUM_FMT, align="center")
    sub_rows["ej_index"] = r
    row += 1

    r = row
    _label_cell(ws, r, 1, "Energy affordability")
    _formula_cell(ws, r, 2, f"=MIN(100,B{burden_row}*12)", fmt=NUM_FMT, align="center")
    _input_cell(ws, r, 3, _sc_cb._WEIGHTS["energy_affordability"], fmt=PCT_FMT)
    _formula_cell(ws, r, 4, f"=B{r}*C{r}", fmt=NUM_FMT, align="center")
    sub_rows["energy_affordability"] = r
    row += 1

    r = row
    _label_cell(ws, r, 1, "Demographic vulnerability")
    _formula_cell(ws, r, 2,
                   f"=MIN(100,(B{pct_minority_row}*0.4+B{pct_lowinc_row}*0.4+B{pct_lingiso_row}*0.2)*100)",
                   fmt=NUM_FMT, align="center")
    _input_cell(ws, r, 3, _sc_cb._WEIGHTS["demographic_vulnerability"], fmt=PCT_FMT)
    _formula_cell(ws, r, 4, f"=B{r}*C{r}", fmt=NUM_FMT, align="center")
    sub_rows["demographic_vulnerability"] = r
    row += 1

    r = row
    _label_cell(ws, r, 1, "IRA bonus eligibility")
    _formula_cell(ws, r, 2, f'=IF(B{ira_flag_row}="YES",100,20)', fmt=NUM_FMT, align="center")
    _input_cell(ws, r, 3, _sc_cb._WEIGHTS["ira_eligibility"], fmt=PCT_FMT)
    _formula_cell(ws, r, 4, f"=B{r}*C{r}", fmt=NUM_FMT, align="center")
    sub_rows["ira_eligibility"] = r
    row += 1

    r = row
    _label_cell(ws, r, 1, "Clean energy access")
    _formula_cell(ws, r, 2, f"=MIN(100,MAX(0,100-B{per_capita_row}/500))", fmt=NUM_FMT, align="center")
    _input_cell(ws, r, 3, _sc_cb._WEIGHTS["clean_energy_access"], fmt=PCT_FMT)
    _formula_cell(ws, r, 4, f"=B{r}*C{r}", fmt=NUM_FMT, align="center")
    sub_rows["clean_energy_access"] = r
    row += 2

    # Radar chart data block (clean 2-col range for the chart source)
    radar_hdr_row = row
    _label_cell(ws, row, 1, "Sub-Score", bold=True, bg=GREY_ROW)
    _label_cell(ws, row, 2, "Value (0-100)", bold=True, bg=GREY_ROW)
    row += 1
    radar_first_row = row
    radar_labels = [
        ("EJ index", "ej_index"), ("Energy affordability", "energy_affordability"),
        ("Demographic vulnerability", "demographic_vulnerability"),
        ("IRA eligibility", "ira_eligibility"), ("Clean energy access", "clean_energy_access"),
    ]
    for lbl, key in radar_labels:
        _label_cell(ws, row, 1, lbl)
        _formula_cell(ws, row, 2, f"=B{sub_rows[key]}", fmt=NUM_FMT, align="center")
        row += 1
    radar_last_row = row - 1
    row += 1

    chart = RadarChart()
    chart.type = "filled"
    chart.style = 26
    chart.title = "Community Benefits Sub-Scores"
    cats = Reference(ws, min_col=1, min_row=radar_first_row, max_row=radar_last_row)
    data = Reference(ws, min_col=2, min_row=radar_hdr_row, max_row=radar_last_row)
    chart.add_data(data, titles_from_data=True)
    chart.set_categories(cats)
    chart.series[0].graphicalProperties.solidFill = color[2:]
    chart.series[0].graphicalProperties.line.solidFill = color[2:]
    chart.width = 14
    chart.height = 11
    ws.add_chart(chart, "H3")

    score_row = row
    weighted_refs = "+".join(f"D{sub_rows[k]}" for k in
                              ["ej_index", "energy_affordability", "demographic_vulnerability",
                               "ira_eligibility", "clean_energy_access"])
    row = _row_kv_formula(ws, row, "COMMUNITY BENEFITS SCORE (0-100)", f"=ROUND({weighted_refs},1)",
                           fmt=NUM_FMT, bold=True,
                           note="Sum of weighted sub-scores — matches src/scoring/community_benefits.py exactly")
    ws.cell(row=score_row, column=1).fill = _fill(color)
    ws.cell(row=score_row, column=1).font = _hdr_font(size=11, color="FFFFFFFF")
    ws.cell(row=score_row, column=2).font = _body_font(size=13, bold=True)

    _name(wb, CB_SCORE, title, f"B{score_row}")
    _name(wb, CB_ANNUAL, title, f"B{annual_row}")
    _name(wb, CB_NPV, title, f"B{npv_row}")
    _name(wb, CB_EJ_FLAG, title, f"B{ej_flag_row}")
    _name(wb, CB_IRA_FLAG, title, f"B{ira_flag_row}")
    _name(wb, CB_EJ_INDEX_SUB, title, f"B{sub_rows['ej_index']}")

    _set_col_widths(ws, {"A": 46, "B": 16, "C": 12, "D": 12, "E": 46, "F": 10})
    _set_print_landscape(ws)
    # end _build_community_benefits_tab


# ─── Tab 7: Grid & Reliability ────────────────────────────────────────────────

_FINDING_FILL = {
    "EVIDENCED": "FFE8F8EF", "GAP": "FFFEF3CD", "OPEN": "FFFEF3CD",
    "CONTRADICTED": "FFFCE8E8", "N/A": "FFF2F2F2",
}


def _write_scope2_evidence(ws, row, result) -> int:
    """
    Supplemental Scope 2 evidence section (NOT part of the composite score).

    Replaces the former fixed 'Scope 2 Readiness Score' (points per offtake
    type).  Findings come from this bid's evidence via src/scope2: instrument,
    deliverability and temporal matching, shown separately for the ADOPTED
    2015 guidance and the PROPOSED revision.
    """
    ev = evaluate_us_scope2(result)

    def _table(row, checks):
        for col, h in enumerate(["Check", "Finding", "Evidence", "Gaps"], 1):
            _label_cell(ws, row, col if col < 4 else 5, h, bold=True, bg=GREY_ROW)
        _label_cell(ws, row, 4, "", bg=GREY_ROW)
        _label_cell(ws, row, 6, "", bg=GREY_ROW)
        row += 1
        for c in checks:
            _label_cell(ws, row, 1, f"{c.id}: {c.criterion}", wrap=True)
            ws.cell(row=row, column=1).font = _body_font(size=8)
            _label_cell(ws, row, 2, c.finding, bold=True, bg=_FINDING_FILL.get(c.finding))
            _label_cell(ws, row, 3, "; ".join(c.evidence) or "—", wrap=True)
            ws.merge_cells(start_row=row, start_column=3, end_row=row, end_column=4)
            _label_cell(ws, row, 5, "; ".join(c.gaps) or "—", wrap=True)
            ws.merge_cells(start_row=row, start_column=5, end_row=row, end_column=6)
            for col in (3, 5):
                ws.cell(row=row, column=col).font = _body_font(size=8)
            ws.row_dimensions[row].height = 48
            row += 1
        return row

    def _coverage(row, cov):
        for g in cov:
            txt = f"{g['evidenced']} of {g['applicable']} applicable checks evidenced"
            if g["contradicted"]:
                txt += f"; contradicted: {', '.join(g['contradicted'])}"
            if g["open"]:
                txt += f"; open: {', '.join(g['open'])}"
            row = _row_kv_input(ws, row, f"Evidence coverage — {g['group']}", txt)
        return row

    row = _section_bar(ws, row, "5. Scope 2 Evidence (supplemental — not part of composite score)", 6)
    intro = (
        "Evidence-based checks for this bid; no fixed points by offtake type. Missing evidence is shown as a "
        "gap, not a failure. Attach bid evidence via run_impact_analysis(..., scope2_context=Scope2Context(...)). "
        + ("No bid-specific Scope 2 evidence was attached to this run, so evidence-dependent checks are gaps."
           if not ev["evidence_supplied"] else "Bid-specific evidence attached.")
    )
    _label_cell(ws, row, 1, intro, italic=True, wrap=True)
    ws.cell(row=row, column=1).font = _body_font(size=8, italic=True, color="FF666666")
    ws.merge_cells(start_row=row, start_column=1, end_row=row, end_column=6)
    ws.row_dimensions[row].height = 36
    row += 1
    row = _row_kv_input(ws, row, "Instrument (from offtake structure)", ev["instrument"],
                        note=ev["instrument_note"] or None)
    row += 1

    row = _section_bar(ws, row, "5a. ADOPTED — GHG Protocol Scope 2 Guidance (2015), Quality Criteria", 6)
    row = _table(row, ev["adopted_checks"])
    row = _coverage(row, ev["adopted_coverage"])
    row = _row_kv_input(ws, row, "Instrument qualification (QC1-QC7)", ev["instrument_qualification"]["summary"])
    row = _row_kv_input(ws, row, "Buyer Scope 2 accounting gaps",
                        "; ".join(ev["buyer_accounting_gaps"]) or "none identified")
    row += 1

    row = _section_bar(ws, row, "5b. PROPOSED — not yet adopted (Scope 2 consultation draft Oct 2025; TWG Nov 2026)", 6)
    row = _table(row, ev["proposed_checks"])
    row = _coverage(row, ev["proposed_coverage"])
    hm = ev["hourly_matching"]
    if hm.status == "quantified":
        txt = f"{hm.matched_pct_no_storage}% of buyer load matched hour-by-hour"
        if hm.matched_pct_with_storage is not None:
            txt += f"; {hm.matched_pct_with_storage}% with assumed storage dispatch"
    else:
        txt = "Not quantified — " + "; ".join(hm.reasons_not_quantified)
    row = _row_kv_input(ws, row, "Hourly matching", txt)
    if ev["storage_note"]:
        row = _row_kv_input(ws, row, "Storage", ev["storage_note"])
    return row + 1


def _build_grid_reliability_tab(wb, result) -> None:
    title = SHEET_TITLES["grid_reliability"]
    ws = wb.create_sheet(title)
    color = DIM_COLORS["grid_reliability"]
    project = result.project
    grid = result.grid_data
    tech = project.technology

    credit = _sc_gr._CAPACITY_CREDIT[tech]
    is_distributed = tech in _sc_gr._DISTRIBUTED_TECHS

    _title_band(ws, "Grid & Reliability — Calculation Detail", 6, color=color)
    row = 3

    # ── Grid inputs (also feed other tabs via defined names) ────────────────
    row = _section_bar(ws, row, "1. Grid Region Inputs (EPA eGRID)", 6)
    subregion_row = row
    row = _row_kv_input(ws, row, "eGRID subregion", grid.egrid_subregion, note="assigned from project state")
    ef_row = row
    row = _row_kv_input(ws, row, "Grid emission factor (tCO2/MWh)", grid.grid_emission_factor, fmt=NUM2_FMT,
                         note="EPA eGRID 2022, total output emission rate")
    nox_rate_row = row
    row = _row_kv_input(ws, row, "NOx rate (lb/MWh)", grid.nox_rate, fmt=NUM2_FMT)
    so2_rate_row = row
    row = _row_kv_input(ws, row, "SO2 rate (lb/MWh)", grid.so2_rate, fmt=NUM2_FMT)
    loss_row = row
    row = _row_kv_input(ws, row, "Grid loss factor (fraction)", grid.grid_loss_factor, fmt="0.000")
    coal_row = row
    row = _row_kv_input(ws, row, "Coal generation (%)", grid.coal_pct, fmt=NUM_FMT)
    gas_row = row
    row = _row_kv_input(ws, row, "Gas generation (%)", grid.gas_pct, fmt=NUM_FMT)
    re_row = row
    row = _row_kv_input(ws, row, "Renewable generation (%)", grid.renewable_pct, fmt=NUM_FMT)
    retail_rate_row = row
    row = _row_kv_input(ws, row, "Avg retail rate ($/kWh)", grid.avg_retail_rate, fmt="0.0000",
                         note="EIA state average retail rate")
    row += 1

    # ── eGRID subregion comparison table ─────────────────────────────────────
    row = _section_bar(ws, row, "2. Comparison to Other eGRID Subregions", 6)
    _label_cell(ws, row, 1, "Subregion", bold=True, bg=GREY_ROW)
    _label_cell(ws, row, 2, "CO2 EF (tCO2/MWh)", bold=True, bg=GREY_ROW)
    _label_cell(ws, row, 3, "NOx (lb/MWh)", bold=True, bg=GREY_ROW)
    _label_cell(ws, row, 4, "SO2 (lb/MWh)", bold=True, bg=GREY_ROW)
    _label_cell(ws, row, 5, "Coal %", bold=True, bg=GREY_ROW)
    _label_cell(ws, row, 6, "Gas %", bold=True, bg=GREY_ROW)
    row += 1
    table_first_row = row
    this_subregion_excel_row = None
    for code, d in sorted(EGRID_SUBREGIONS.items()):
        is_this = code == grid.egrid_subregion
        bg = TEAL_LIGHT if is_this else WHITE
        _label_cell(ws, row, 1, code + ("  <- this project" if is_this else ""), bold=is_this, bg=bg)
        for col, val, fmt in [(2, d["ef"], NUM2_FMT), (3, d["nox"], NUM2_FMT), (4, d["so2"], NUM2_FMT),
                               (5, d["coal"], NUM_FMT), (6, d["gas"], NUM_FMT)]:
            c = ws.cell(row=row, column=col, value=val)
            c.font = _body_font(bold=is_this)
            c.fill = _fill(bg)
            c.border = _thin_border()
            c.alignment = _center()
            c.number_format = fmt
        if is_this:
            this_subregion_excel_row = row
        row += 1
    table_last_row = row - 1
    row += 1

    avg_ef_row = row
    row = _row_kv_formula(ws, row, "All-subregion average CO2 EF (tCO2/MWh)",
                           f"=AVERAGE(B{table_first_row}:B{table_last_row})", fmt=NUM2_FMT)
    row = _row_kv_formula(ws, row, "This subregion vs. all-subregion average",
                           f"=(B{ef_row}-B{avg_ef_row})/B{avg_ef_row}", fmt=PCT_FMT,
                           note="Positive = dirtier than the average eGRID subregion (more avoided-emissions benefit)")
    rank_row = row
    row = _row_kv_formula(ws, row, "Rank among 26 subregions (1 = dirtiest)",
                           f"=RANK(B{ef_row},B{table_first_row}:B{table_last_row},0)", fmt="0")
    row += 1

    # ── Capacity value & T&D loss avoidance ─────────────────────────────────
    row = _section_bar(ws, row, "3. Capacity Value & T&D Loss Avoidance", 6)
    cap_row = row
    row = _row_kv_formula(ws, row, "Project capacity (MW)", f"={CAPACITY_MW}", fmt=NUM_FMT)
    credit_row = row
    row = _row_kv_input(ws, row, "Capacity credit (fraction of nameplate)", credit, fmt="0.00",
                         note=f"NREL capacity credit studies, {tech.value}")
    firm_cap_row = row
    row = _row_kv_formula(ws, row, "Firm capacity (MW)", f"=B{cap_row}*B{credit_row}", fmt=NUM_FMT)
    cap_cost_row = row
    row = _row_kv_input(ws, row, "Marginal capacity cost ($/kW-yr)", _sc_gr._CAPACITY_COST_PER_KW_YR,
                         fmt=MONEY2_FMT, note="EIA AEO national average")
    cap_value_row = row
    row = _row_kv_formula(ws, row, "Annual capacity value ($/yr)",
                           f"=B{firm_cap_row}*1000*B{cap_cost_row}", fmt=MONEY_FMT)

    if is_distributed:
        td_loss_row = row
        row = _row_kv_formula(
            ws, row, "T&D loss avoidance value ($/yr)",
            f"={ANNUAL_GEN_MWH}*B{loss_row}*B{retail_rate_row}*1000", fmt=MONEY_FMT,
            note="Distributed resource — reduces T&D losses: gen (MWh) x loss factor x retail rate ($/kWh) x 1000 kWh/MWh",
        )
    else:
        td_loss_row = row
        row = _row_kv_formula(ws, row, "T&D loss avoidance value ($/yr)", "=0", fmt=MONEY_FMT,
                               note="Not a distributed resource — no T&D loss avoidance credited")

    scc_row = row
    row = _row_kv_input(ws, row, "Social Cost of Carbon ($/tCO2)", _sc_gr._SCC_PER_TCO2, fmt=MONEY2_FMT)
    decarb_row = row
    row = _row_kv_formula(ws, row, "Grid decarbonisation value ($/yr)",
                           f"={ANNUAL_GEN_MWH}*B{ef_row}*B{scc_row}", fmt=MONEY_FMT,
                           note="= annual generation (MWh) x grid emission factor (tCO2/MWh) x SCC ($/tCO2)")
    row += 1

    annual_row = row
    row = _row_kv_formula(ws, row, "Annual grid value ($/yr)",
                           f"=B{cap_value_row}+B{td_loss_row}+B{decarb_row}", fmt=MONEY_FMT, bold=True)
    npv_row = row
    row = _row_kv_formula(
        ws, row, "Grid & reliability NPV ($)",
        f"=B{annual_row}*(1-(1+{DISCOUNT_RATE})^-{CONTRACT_YEARS})/{DISCOUNT_RATE}",
        fmt=MONEY_FMT, bold=True,
    )
    row += 1

    # ── Sub-score calculation ────────────────────────────────────────────────
    row = _section_bar(ws, row, "4. Sub-Score Calculation (weights: 30% / 30% / 20% / 20%)", 6)
    _label_cell(ws, row, 1, "Sub-Indicator", bold=True, bg=GREY_ROW)
    _label_cell(ws, row, 2, "Value", bold=True, bg=GREY_ROW)
    _label_cell(ws, row, 3, "Weight", bold=True, bg=GREY_ROW)
    _label_cell(ws, row, 4, "Weighted", bold=True, bg=GREY_ROW)
    _label_cell(ws, row, 5, "Formula", bold=True, bg=GREY_ROW)
    row += 1

    sub_rows = {}
    r = row
    _label_cell(ws, r, 1, "Capacity value")
    _formula_cell(ws, r, 2, f"=MIN(100,B{credit_row}*100)", fmt=NUM_FMT, align="center")
    _input_cell(ws, r, 3, _sc_gr._WEIGHTS["capacity_value"], fmt=PCT_FMT)
    _formula_cell(ws, r, 4, f"=B{r}*C{r}", fmt=NUM_FMT, align="center")
    sub_rows["capacity_value"] = r
    row += 1

    r = row
    _label_cell(ws, r, 1, "Carbon displacement")
    _formula_cell(ws, r, 2, f"=MIN(100,B{ef_row}*200)", fmt=NUM_FMT, align="center")
    _input_cell(ws, r, 3, _sc_gr._WEIGHTS["carbon_displacement"], fmt=PCT_FMT)
    _formula_cell(ws, r, 4, f"=B{r}*C{r}", fmt=NUM_FMT, align="center")
    sub_rows["carbon_displacement"] = r
    row += 1

    r = row
    _label_cell(ws, r, 1, "Fossil fuel displacement")
    _formula_cell(ws, r, 2, f"=MIN(100,(B{coal_row}+B{gas_row})*1.2)", fmt=NUM_FMT, align="center")
    _input_cell(ws, r, 3, _sc_gr._WEIGHTS["fossil_displacement"], fmt=PCT_FMT)
    _formula_cell(ws, r, 4, f"=B{r}*C{r}", fmt=NUM_FMT, align="center")
    sub_rows["fossil_displacement"] = r
    row += 1

    r = row
    _label_cell(ws, r, 1, "T&D and resilience")
    _input_cell(ws, r, 2, 80.0 if is_distributed else 30.0, fmt=NUM_FMT)
    _input_cell(ws, r, 3, _sc_gr._WEIGHTS["td_resilience"], fmt=PCT_FMT)
    _formula_cell(ws, r, 4, f"=B{r}*C{r}", fmt=NUM_FMT, align="center")
    sub_rows["td_resilience"] = r
    ws.cell(row=r, column=5, value="80 if distributed resource (reduces T&D loading), else 30").font = \
        _body_font(size=8, italic=True, color="FF666666")
    row += 2

    score_row = row
    weighted_refs = "+".join(f"D{sub_rows[k]}" for k in
                              ["capacity_value", "carbon_displacement", "fossil_displacement", "td_resilience"])
    row = _row_kv_formula(ws, row, "GRID & RELIABILITY SCORE (0-100)", f"=ROUND({weighted_refs},1)",
                           fmt=NUM_FMT, bold=True,
                           note="Sum of weighted sub-scores — matches src/scoring/grid_reliability.py exactly")
    ws.cell(row=score_row, column=1).fill = _fill(color)
    ws.cell(row=score_row, column=1).font = _hdr_font(size=11, color="FFFFFFFF")
    ws.cell(row=score_row, column=2).font = _body_font(size=13, bold=True)
    row += 2

    row = _write_scope2_evidence(ws, row, result)

    _name(wb, GR_SCORE, title, f"B{score_row}")
    _name(wb, "GR_DECARB_ANNUAL", title, f"B{decarb_row}")
    _name(wb, GR_ANNUAL, title, f"B{annual_row}")
    _name(wb, GR_NPV, title, f"B{npv_row}")
    _name(wb, GR_EMISSION_FACTOR, title, f"B{ef_row}")
    _name(wb, GR_COAL_PCT, title, f"B{coal_row}")
    _name(wb, GR_GAS_PCT, title, f"B{gas_row}")
    _name(wb, GR_NOX_RATE, title, f"B{nox_rate_row}")
    _name(wb, GR_SO2_RATE, title, f"B{so2_rate_row}")
    _name(wb, "GR_SUB_CAPACITY", title, f"B{sub_rows['capacity_value']}")
    _name(wb, "GR_SUB_FOSSIL", title, f"B{sub_rows['fossil_displacement']}")
    _name(wb, "GR_SUB_TD", title, f"B{sub_rows['td_resilience']}")

    _set_col_widths(ws, {"A": 44, "B": 16, "C": 12, "D": 12, "E": 50, "F": 10})
    _set_print_landscape(ws)
    # end _build_grid_reliability_tab


# ─── Tab 2: Score Waterfall ───────────────────────────────────────────────────

def _build_waterfall_tab(wb, result) -> None:
    title = SHEET_TITLES["waterfall"]
    ws = wb.create_sheet(title)
    project = result.project
    cf = project.capacity_factor or CAPACITY_FACTORS[project.technology]

    _title_band(ws, "Score Waterfall — Composite Calculation", 6, color=TEAL_DARK)
    row = 3

    # ── Project / global inputs (single source of truth for all tabs) ──────
    row = _section_bar(ws, row, "1. Project Inputs (used across every tab in this workbook)", 6)
    cap_row = row
    row = _row_kv_input(ws, row, "Capacity (MW)", project.capacity_mw, fmt=NUM_FMT)
    cf_row = row
    row = _row_kv_input(ws, row, "Capacity factor", cf, fmt="0.000",
                         note=f"Default for {project.technology.value}; override if a site-specific "
                              "capacity factor is known")
    gen_row = row
    row = _row_kv_formula(ws, row, "Annual generation (MWh)", f"=B{cap_row}*8760*B{cf_row}", fmt=INT_FMT,
                           note="= capacity (MW) x 8,760 hours/yr x capacity factor")
    years_row = row
    row = _row_kv_input(ws, row, "Contract term (years)", project.contract_term_years, fmt="0")
    rate_row = row
    row = _row_kv_input(ws, row, "Discount rate", 0.03, fmt=PCT_FMT, note="3% real discount rate")
    row += 1

    _name(wb, CAPACITY_MW, title, f"B{cap_row}")
    _name(wb, CAPACITY_FACTOR, title, f"B{cf_row}")
    _name(wb, ANNUAL_GEN_MWH, title, f"B{gen_row}")
    _name(wb, CONTRACT_YEARS, title, f"B{years_row}")
    _name(wb, DISCOUNT_RATE, title, f"B{rate_row}")

    # ── Dimension weights (editable — composite recalculates live) ──────────
    row = _section_bar(ws, row, "2. Dimension Weights (edit these — composite score recalculates live)", 6)
    _label_cell(ws, row, 1, "Dimension", bold=True, bg=GREY_ROW)
    _label_cell(ws, row, 2, "Score (0-100)", bold=True, bg=GREY_ROW)
    _label_cell(ws, row, 3, "Weight", bold=True, bg=GREY_ROW)
    _label_cell(ws, row, 4, "Weighted contribution", bold=True, bg=GREY_ROW)
    row += 1

    dims = [
        ("Public Health",        PH_SCORE, W_PH, DIM_COLORS["public_health"],        0.20),
        ("Economic Development", ED_SCORE, W_ED, DIM_COLORS["economic_development"], 0.20),
        ("Ecosystem Services",   ES_SCORE, W_ES, DIM_COLORS["ecosystem_services"],   0.20),
        ("Community Benefits",   CB_SCORE, W_CB, DIM_COLORS["community_benefits"],   0.20),
        ("Grid & Reliability",   GR_SCORE, W_GR, DIM_COLORS["grid_reliability"],     0.20),
    ]
    weights_applied = result.dimension_weights or {}
    default_w = {
        "Public Health": weights_applied.get("public_health", 0.20),
        "Economic Development": weights_applied.get("economic_development", 0.20),
        "Ecosystem Services": weights_applied.get("ecosystem_services", 0.20),
        "Community Benefits": weights_applied.get("community_benefits", 0.20),
        "Grid & Reliability": weights_applied.get("grid_reliability", 0.20),
    }

    weight_rows = {}
    score_rows = {}
    contrib_rows = {}
    for label, score_name, weight_name, color, _default in dims:
        r = row
        _label_cell(ws, r, 1, label, bold=True, bg=color)
        ws.cell(row=r, column=1).font = _hdr_font(size=10, color="FFFFFFFF")
        _formula_cell(ws, r, 2, f"={score_name}", fmt=NUM_FMT, align="center")
        _input_cell(ws, r, 3, default_w[label], fmt=PCT_FMT)
        _formula_cell(ws, r, 4, f"=B{r}*C{r}", fmt=NUM_FMT, align="center", bold=True)
        weight_rows[label] = r
        score_rows[label] = r
        contrib_rows[label] = r
        _name(wb, weight_name, title, f"C{r}")
        row += 1

    weight_sum_row = row
    labels_in_order = [d[0] for d in dims]
    sum_formula = "+".join(f"C{weight_rows[l]}" for l in labels_in_order)
    row = _row_kv_formula(ws, row, "Weight check (must equal 100%)", f"={sum_formula}", fmt=PCT_FMT, bold=True)
    ws.conditional_formatting.add(
        f"B{weight_sum_row}",
        CellIsRule(operator="notEqual", formula=["1"], fill=_fill(BAD_FILL), font=Font(color=BAD_FONT)),
    )
    row += 1

    composite_row = row
    composite_formula = "+".join(f"D{contrib_rows[l]}" for l in labels_in_order)
    row = _row_kv_formula(ws, row, "COMPOSITE SCORE (0-100)", f"=ROUND({composite_formula},1)",
                           fmt=NUM_FMT, bold=True,
                           note="Weighted sum of all five dimension scores — matches "
                                "src/scoring/synthesis.py's synthesize() exactly")
    ws.cell(row=composite_row, column=1).fill = _fill(TEAL_DARK)
    ws.cell(row=composite_row, column=1).font = _hdr_font(size=11, color="FFFFFFFF")
    ws.cell(row=composite_row, column=2).font = _body_font(size=14, bold=True)
    _name(wb, COMPOSITE_SCORE, title, f"B{composite_row}")
    row += 2

    # ── Waterfall data + chart ────────────────────────────────────────────────
    row = _section_bar(ws, row, "3. Weighted Contribution Waterfall", 6)
    _label_cell(ws, row, 1, "Step", bold=True, bg=GREY_ROW)
    _label_cell(ws, row, 2, "Base (hidden)", bold=True, bg=GREY_ROW)
    _label_cell(ws, row, 3, "Contribution", bold=True, bg=GREY_ROW)
    row += 1

    wf_first_row = row
    running = None
    for label, *_rest in dims:
        r = row
        _label_cell(ws, r, 1, label)
        base_formula = "=0" if running is None else f"=B{running}+C{running}"
        _formula_cell(ws, r, 2, base_formula, fmt=NUM_FMT, align="center")
        _formula_cell(ws, r, 3, f"=D{contrib_rows[label]}", fmt=NUM_FMT, align="center")
        running = r
        row += 1
    # Final "Composite" bar spans from 0 to the full composite score
    composite_bar_row = row
    _label_cell(ws, row, 1, "COMPOSITE", bold=True)
    _formula_cell(ws, row, 2, "=0", fmt=NUM_FMT, align="center")
    _formula_cell(ws, row, 3, f"={COMPOSITE_SCORE}", fmt=NUM_FMT, align="center", bold=True)
    wf_last_row = row
    row += 2

    chart = BarChart()
    chart.type = "col"
    chart.grouping = "stacked"
    chart.overlap = 100
    chart.style = 10
    chart.title = "Weighted Contribution to Composite Score"
    chart.y_axis.title = "Score (0-100)"
    cats = Reference(ws, min_col=1, min_row=wf_first_row, max_row=wf_last_row)
    base_data = Reference(ws, min_col=2, min_row=wf_first_row - 1, max_row=wf_last_row)
    contrib_data = Reference(ws, min_col=3, min_row=wf_first_row - 1, max_row=wf_last_row)
    chart.add_data(base_data, titles_from_data=True)
    chart.add_data(contrib_data, titles_from_data=True)
    chart.set_categories(cats)
    chart.series[0].graphicalProperties.noFill = True
    chart.series[0].graphicalProperties.ln = None

    # Colour each visible-contribution data point by its dimension
    dp_list = []
    for i, (_, _, _, color, _) in enumerate(dims):
        dp = DataPoint(idx=i)
        dp.graphicalProperties = GraphicalProperties(solidFill=color[2:])
        dp_list.append(dp)
    composite_dp = DataPoint(idx=len(dims))
    composite_dp.graphicalProperties = GraphicalProperties(solidFill=TEAL_DARK[2:])
    dp_list.append(composite_dp)
    chart.series[1].data_points = dp_list
    chart.legend = None
    chart.width = 24
    chart.height = 12
    ws.add_chart(chart, f"F3")

    _set_col_widths(ws, {"A": 26, "B": 16, "C": 14, "D": 20, "E": 10, "F": 10})
    _set_print_landscape(ws)
    # end _build_waterfall_tab


# ─── Tab 8: NPV Calculation ───────────────────────────────────────────────────

def _build_npv_tab(wb, result) -> None:
    title = SHEET_TITLES["npv"]
    ws = wb.create_sheet(title)
    years = max(1, min(int(result.project.contract_term_years), 30))

    _title_band(ws, "Grand Unified Societal NPV — Year-by-Year Cash Flows", years + 2, color=TEAL_DARK)
    row = 3

    row = _row_kv_formula(ws, row, "Discount rate", f"={DISCOUNT_RATE}", fmt=PCT_FMT)
    row = _row_kv_formula(ws, row, "Contract term (years)", f"={CONTRACT_YEARS}", fmt="0",
                           note=f"Year-by-year grid below shows {years} year(s), matching this project's "
                                 "contract term at the time this workbook was generated. If you edit the "
                                 "contract term on the Score Waterfall tab to a longer period, extend this "
                                 "grid manually — NPV totals above (e.g. PH_NPV) always use the live value.")
    overlap_annual_row = row
    row = _row_kv_formula(
        ws, row, "Overlap: avoided CO2 also valued in Grid ($/yr)",
        "=IF(AND(PH_CO2_ANNUAL>0,GR_DECARB_ANNUAL>0),GR_DECARB_ANNUAL,0)", fmt=MONEY_FMT,
        note="Avoided CO2 is valued at SCC in Public Health (AVERT, kept) and in Grid & Reliability "
             "(eGRID average EF, excluded) — counted once before combining")
    overlap_npv_row = row
    row = _row_kv_formula(
        ws, row, "Overlap NPV excluded ($)",
        f"=B{overlap_annual_row}*(1-(1+{DISCOUNT_RATE})^-{CONTRACT_YEARS})/{DISCOUNT_RATE}", fmt=MONEY_FMT)
    _name(wb, "GUSN_OVERLAP_ANNUAL", title, f"B{overlap_annual_row}")
    _name(wb, "GUSN_OVERLAP_NPV", title, f"B{overlap_npv_row}")
    gusn_row = row
    row = _row_kv_formula(ws, row, "GRAND UNIFIED SOCIETAL NPV ($)",
                           f"={PH_NPV}+{ED_NPV}+{ES_NPV}+{CB_NPV}+{GR_NPV}-B{overlap_npv_row}",
                           fmt=MONEY_FMT, bold=True,
                           note="Sum of the five dimension NPVs less the overlap excluded above")
    ws.cell(row=gusn_row, column=1).fill = _fill(TEAL_DARK)
    ws.cell(row=gusn_row, column=1).font = _hdr_font(size=11, color="FFFFFFFF")
    ws.cell(row=gusn_row, column=2).font = _body_font(size=13, bold=True)
    _name(wb, GUSN_NPV, title, f"B{gusn_row}")
    row += 2

    # ── Year-by-year cash flow grid ──────────────────────────────────────────
    row = _section_bar(ws, row, "Year-by-Year Present Value by Dimension (Year 0 = upfront construction cost, undiscounted)",
                        years + 2)
    hdr_row = row
    _label_cell(ws, row, 1, "Dimension", bold=True, bg=GREY_ROW)
    _label_cell(ws, row, 2, "Nominal annual ($)", bold=True, bg=GREY_ROW)
    for y in range(0, years + 1):
        c = ws.cell(row=row, column=3 + y, value=f"Year {y}")
        c.font = _hdr_font(size=9, color=TEXT_DARK)
        c.fill = _fill(GREY_ROW)
        c.alignment = _center()
        c.border = _thin_border()
    row += 1

    dim_cfg = [
        ("Public Health",        PH_ANNUAL, None,          DIM_COLORS["public_health"]),
        ("Economic Development", ED_ANNUAL, "ED_UPFRONT",  DIM_COLORS["economic_development"]),
        ("Ecosystem Services",   "ES_RECURRING", None,     DIM_COLORS["ecosystem_services"]),
        ("Community Benefits",   CB_ANNUAL, None,          DIM_COLORS["community_benefits"]),
        ("Grid & Reliability",   GR_ANNUAL, None,          DIM_COLORS["grid_reliability"]),
    ]

    pv_rows = {}
    cum_rows = {}
    first_pv_row = row
    for label, nominal_name, upfront_name, color in dim_cfg:
        # PV row
        pv_r = row
        _label_cell(ws, pv_r, 1, label, bold=True, bg=color)
        ws.cell(row=pv_r, column=1).font = _hdr_font(size=9, color="FFFFFFFF")
        _formula_cell(ws, pv_r, 2, f"={nominal_name}", fmt=MONEY_FMT, align="center")
        for y in range(0, years + 1):
            col = 3 + y
            if y == 0:
                f = f"={upfront_name}" if upfront_name else "=0"
            else:
                f = f"={nominal_name}/(1+{DISCOUNT_RATE})^{y}"
            _formula_cell(ws, pv_r, col, f, fmt=MONEY_FMT, align="center")
        pv_rows[label] = pv_r
        row += 1

        # Cumulative row
        cum_r = row
        _label_cell(ws, cum_r, 1, f"  {label} — cumulative", italic=True)
        for y in range(0, years + 1):
            col = 3 + y
            col_letter = get_column_letter(col)
            if y == 0:
                f = f"={col_letter}{pv_r}"
            else:
                prev_letter = get_column_letter(col - 1)
                f = f"={prev_letter}{cum_r}+{col_letter}{pv_r}"
            _formula_cell(ws, cum_r, col, f, fmt=MONEY_FMT, align="center", italic=True)
        cum_rows[label] = cum_r
        row += 1

    # Overlap adjustment row (negative PV of the excluded grid CO2 valuation)
    ov_pv_row = row
    _label_cell(ws, ov_pv_row, 1, "Less: CO2 overlap (Grid)", bold=True, bg=GREY_ROW)
    _formula_cell(ws, ov_pv_row, 2, "=-GUSN_OVERLAP_ANNUAL", fmt=MONEY_FMT, align="center")
    for y in range(0, years + 1):
        f = "=0" if y == 0 else f"=-GUSN_OVERLAP_ANNUAL/(1+{DISCOUNT_RATE})^{y}"
        _formula_cell(ws, ov_pv_row, 3 + y, f, fmt=MONEY_FMT, align="center")
    row += 1
    ov_cum_row = row
    _label_cell(ws, ov_cum_row, 1, "  CO2 overlap — cumulative", italic=True)
    for y in range(0, years + 1):
        col_letter = get_column_letter(3 + y)
        f = (f"={col_letter}{ov_pv_row}" if y == 0
             else f"={get_column_letter(2 + y)}{ov_cum_row}+{col_letter}{ov_pv_row}")
        _formula_cell(ws, ov_cum_row, 3 + y, f, fmt=MONEY_FMT, align="center", italic=True)
    row += 1

    # Total row (sum across dimensions per year, less overlap) + total cumulative
    total_pv_row = row
    _label_cell(ws, total_pv_row, 1, "TOTAL (all dimensions)", bold=True, bg=GREY_HEADER)
    for y in range(0, years + 1):
        col = 3 + y
        col_letter = get_column_letter(col)
        refs = "+".join(f"{col_letter}{pv_rows[l]}" for l, *_ in dim_cfg)
        _formula_cell(ws, total_pv_row, col, f"={refs}+{col_letter}{ov_pv_row}", fmt=MONEY_FMT,
                      align="center", bold=True)
    row += 1
    total_cum_row = row
    _label_cell(ws, total_cum_row, 1, "TOTAL — cumulative NPV", bold=True, bg=GREY_HEADER)
    for y in range(0, years + 1):
        col = 3 + y
        col_letter = get_column_letter(col)
        refs = "+".join(f"{col_letter}{cum_rows[l]}" for l, *_ in dim_cfg)
        _formula_cell(ws, total_cum_row, col, f"={refs}+{col_letter}{ov_cum_row}", fmt=MONEY_FMT,
                      align="center", bold=True)
    row += 2

    # Cross-check: final cumulative total should equal GUSN_NPV
    final_col_letter = get_column_letter(3 + years)
    row = _row_kv_formula(ws, row, "Check: final cumulative total vs. GUSN NPV (should be ~0)",
                           f"={final_col_letter}{total_cum_row}-{GUSN_NPV}", fmt=MONEY2_FMT)
    row += 1

    # ── Stacked area chart: cumulative NPV by dimension over time ───────────
    chart = AreaChart()
    chart.grouping = "stacked"
    chart.title = "Cumulative NPV by Dimension Over Contract Term"
    chart.y_axis.title = "Cumulative NPV ($)"
    chart.x_axis.title = "Contract year"
    year_hdr_row = hdr_row
    cats = Reference(ws, min_col=3, max_col=3 + years, min_row=year_hdr_row, max_row=year_hdr_row)
    for label, *_rest in dim_cfg:
        cum_r = cum_rows[label]
        data = Reference(ws, min_col=3, max_col=3 + years, min_row=cum_r, max_row=cum_r)
        series = Series(data, title=label)
        chart.series.append(series)
    chart.set_categories(cats)
    for i, (label, _, _, color) in enumerate(dim_cfg):
        chart.series[i].graphicalProperties.solidFill = color[2:]
    chart.width = 28
    chart.height = 13
    ws.add_chart(chart, f"A{row + 1}")

    col_widths = {"A": 34, "B": 18}
    for y in range(0, years + 1):
        col_widths[get_column_letter(3 + y)] = 13
    _set_col_widths(ws, col_widths)
    _set_print_landscape(ws)
    # end _build_npv_tab


# ─── Tab 1: Executive Summary ─────────────────────────────────────────────────

def _build_exec_summary_tab(wb, result) -> None:
    title = SHEET_TITLES["exec_summary"]
    ws = wb.create_sheet(title, 0)  # index 0 -> first tab
    project = result.project

    _title_band(ws, f"Impact PPA Analysis — {project.name}", 6, color=TEAL_DARK, height=30, size=15)
    row = 3

    tech_row = row
    row = _row_kv_input(ws, row, "Technology", project.technology.value)
    state_row = row
    row = _row_kv_input(ws, row, "State", project.state)
    row += 1

    # ── Headline metrics ──────────────────────────────────────────────────
    _label_cell(ws, row, 1, "Composite Score", bold=True, bg=TEAL_DARK)
    ws.cell(row=row, column=1).font = _hdr_font(size=10, color="FFFFFFFF")
    _label_cell(ws, row, 2, "Grand Unified NPV", bold=True, bg=TEAL_DARK)
    ws.cell(row=row, column=2).font = _hdr_font(size=10, color="FFFFFFFF")
    _label_cell(ws, row, 3, "EJ Community", bold=True, bg=TEAL_DARK)
    ws.cell(row=row, column=3).font = _hdr_font(size=10, color="FFFFFFFF")
    _label_cell(ws, row, 4, "IRA Eligible", bold=True, bg=TEAL_DARK)
    ws.cell(row=row, column=4).font = _hdr_font(size=10, color="FFFFFFFF")
    _label_cell(ws, row, 5, "Engagement Priority", bold=True, bg=TEAL_DARK)
    ws.cell(row=row, column=5).font = _hdr_font(size=10, color="FFFFFFFF")
    _label_cell(ws, row, 6, "Subregion", bold=True, bg=TEAL_DARK)
    ws.cell(row=row, column=6).font = _hdr_font(size=10, color="FFFFFFFF")
    row += 1

    metrics_row = row
    _formula_cell(ws, row, 1, f"={COMPOSITE_SCORE}", fmt=NUM_FMT, bold=True, align="center")
    ws.cell(row=row, column=1).font = _body_font(size=14, bold=True)
    _formula_cell(ws, row, 2, f"={GUSN_NPV}", fmt=MONEY_FMT, bold=True, align="center")
    ws.cell(row=row, column=2).font = _body_font(size=14, bold=True)
    _formula_cell(ws, row, 3, f"={CB_EJ_FLAG}", bold=True, align="center")
    _formula_cell(ws, row, 4, f"={CB_IRA_FLAG}", bold=True, align="center")
    engagement_row = row
    _formula_cell(ws, row, 5,
                   f'=IF({CB_EJ_INDEX_SUB}>=80,"CRITICAL",IF({CB_EJ_INDEX_SUB}>=50,"ENHANCED","STANDARD"))',
                   bold=True, align="center")
    _input_cell(ws, row, 6, result.grid_data.egrid_subregion)
    ws.cell(row=row, column=6).alignment = _center()
    row += 2
    _name(wb, ENGAGEMENT_PRIORITY_CELL, title, f"E{metrics_row}")

    # ── One-paragraph narrative (live formula) ──────────────────────────────
    row = _section_bar(ws, row, "Summary", 6)
    narrative_row = row
    narrative_formula = (
        f'="This "&{CAPACITY_MW}&" MW "&B{tech_row}&" project in "&B{state_row}&" scores "'
        f'&TEXT({COMPOSITE_SCORE},"0.0")&"/100 overall on the five-dimension societal impact framework, '
        f'generating a Grand Unified Societal NPV of "&TEXT({GUSN_NPV},"$#,##0")&" over its "&{CONTRACT_YEARS}'
        f'&"-year contract term. The project site "&IF({CB_EJ_FLAG}="YES","is located in a Justice40-'
        f'designated EJ community","is not located in a Justice40-designated EJ community")&" and "'
        f'&IF({CB_IRA_FLAG}="YES","qualifies for the IRA Section 48(e) energy-community bonus credit",'
        f'"does not qualify for the IRA Section 48(e) energy-community bonus credit")&". Recommended '
        f'engagement priority is "&{ENGAGEMENT_PRIORITY_CELL}&". See the Score Waterfall tab for the full '
        f'calculation chain behind the composite score, and the NPV Calculation tab for year-by-year cash flows."'
    )
    ws.row_dimensions[narrative_row].height = 70
    c = ws.cell(row=narrative_row, column=1, value=narrative_formula)
    c.font = _body_font(size=11)
    c.fill = _fill(WHITE)
    c.border = _thin_border()
    c.alignment = _left(wrap=True)
    ws.merge_cells(start_row=narrative_row, start_column=1, end_row=narrative_row, end_column=6)
    row += 2

    # ── Dimension summary table ──────────────────────────────────────────────
    row = _section_bar(ws, row, "Dimension Scores", 6)
    _label_cell(ws, row, 1, "Dimension", bold=True, bg=GREY_ROW)
    _label_cell(ws, row, 2, "Score / 100", bold=True, bg=GREY_ROW)
    _label_cell(ws, row, 3, "Weight", bold=True, bg=GREY_ROW)
    _label_cell(ws, row, 4, "Annual Value ($)", bold=True, bg=GREY_ROW)
    _label_cell(ws, row, 5, "NPV ($)", bold=True, bg=GREY_ROW)
    _label_cell(ws, row, 6, "", bold=True, bg=GREY_ROW)
    row += 1

    dims_for_table = [
        ("Public Health",        PH_SCORE, W_PH, PH_ANNUAL, PH_NPV, DIM_COLORS["public_health"]),
        ("Economic Development", ED_SCORE, W_ED, ED_ANNUAL, ED_NPV, DIM_COLORS["economic_development"]),
        ("Ecosystem Services",   ES_SCORE, W_ES, ES_ANNUAL, ES_NPV, DIM_COLORS["ecosystem_services"]),
        ("Community Benefits",   CB_SCORE, W_CB, CB_ANNUAL, CB_NPV, DIM_COLORS["community_benefits"]),
        ("Grid & Reliability",   GR_SCORE, W_GR, GR_ANNUAL, GR_NPV, DIM_COLORS["grid_reliability"]),
    ]
    for label, score_n, weight_n, annual_n, npv_n, color in dims_for_table:
        _label_cell(ws, row, 1, label, bold=True, bg=color)
        ws.cell(row=row, column=1).font = _hdr_font(size=10, color="FFFFFFFF")
        _formula_cell(ws, row, 2, f"={score_n}", fmt=NUM_FMT, align="center")
        _formula_cell(ws, row, 3, f"={weight_n}", fmt=PCT_FMT, align="center")
        _formula_cell(ws, row, 4, f"={annual_n}", fmt=MONEY_FMT, align="center")
        _formula_cell(ws, row, 5, f"={npv_n}", fmt=MONEY_FMT, align="center")
        row += 1
    _label_cell(ws, row, 1, "Less: CO2 overlap", bold=True, bg=GREY_ROW)
    _label_cell(ws, row, 2, "counted once", italic=True)
    _formula_cell(ws, row, 4, "=-GUSN_OVERLAP_ANNUAL", fmt=MONEY_FMT, align="center")
    _formula_cell(ws, row, 5, "=-GUSN_OVERLAP_NPV", fmt=MONEY_FMT, align="center")
    row += 1
    row += 1

    _label_cell(ws, row, 1,
                "Full calculation detail for every number on this page lives on the Score Waterfall, "
                "NPV Calculation, and five dimension-detail tabs. Yellow cells are editable inputs; "
                "white cells are live formulas.",
                italic=True, wrap=True)
    ws.cell(row=row, column=1).font = _body_font(size=8, italic=True, color="FF666666")
    ws.merge_cells(start_row=row, start_column=1, end_row=row, end_column=6)

    _set_col_widths(ws, {"A": 24, "B": 18, "C": 12, "D": 18, "E": 18, "F": 14})
    ws.page_setup.orientation = "portrait"
    ws.page_setup.fitToWidth = 1
    ws.page_setup.fitToHeight = 1
    ws.sheet_properties.pageSetUpPr.fitToPage = True
    ws.page_margins = PageMargins(left=0.4, right=0.4, top=0.5, bottom=0.5)
    ws.print_area = f"A1:F{row}"
    # end _build_exec_summary_tab


# ─── Tab 9: Methodology ───────────────────────────────────────────────────────

def _build_methodology_tab(wb, result) -> None:
    title = SHEET_TITLES["methodology"]
    ws = wb.create_sheet(title)

    _title_band(ws, "Data Sources & Methodology", 3, color=TEAL_DARK)
    row = 3

    row = _section_bar(ws, row, "Styling Convention", 3)
    row = _row_kv_input(ws, row, "Yellow-filled cells", "Input",
                         note="Editable values — sourced from a live API call at analysis time, or a "
                              "published methodology constant (JEDI multiplier, BenMAP rate, etc.)")
    row = _row_kv_input(ws, row, "White-filled cells", "Formula",
                         note="Calculated — an Excel formula. Do not hand-edit; change an input instead "
                              "and the formula recalculates.")
    row += 1

    row = _section_bar(ws, row, "API Data Sources & Vintage", 3)
    sources = [
        ("EPA EJScreen",   "ejscreen.epa.gov/mapper/ejscreenRESTbroker.aspx", "2022 national dataset"),
        ("US Census ACS",  "api.census.gov (American Community Survey)",      "5-year estimates"),
        ("EPA eGRID",      "epa.gov/egrid (static download)",                 "eGRID 2022"),
        ("EPA AVERT",      "epa.gov/avert (simplified regional marginal rates)", "2022 regional averages"),
        ("EIA",            "api.eia.gov (state retail electricity rates)",    "most recent reporting period"),
    ]
    for name, endpoint, vintage in sources:
        _label_cell(ws, row, 1, name, bold=True)
        _label_cell(ws, row, 2, endpoint)
        _label_cell(ws, row, 3, vintage)
        row += 1
    row += 1

    row = _section_bar(ws, row, "Methodology Constants Used in This Workbook", 3)
    constants = [
        ("EPA BenMAP benefit-per-ton (2023$)", "SO2 $45,000/t, NOx $18,000/t, PM2.5 $750,000/t "
                                                "(mortality-weighted), CO2 $51/t (IWG Social Cost of Carbon)"),
        ("NREL JEDI multipliers", "Technology-specific FTE-years/MW and average wage; see Economic "
                                   "Development tab for the values used in this analysis"),
        ("InVEST-style ecosystem factors", "Macknick et al. (2012) thermal water consumption; IWG SCC "
                                            "$51/tCO2 for sequestration; EPA water replacement $3.50/1,000 gal"),
        ("EJScreen / Justice40", "EJ community flag at >=80th percentile EJ Index; IRA Sec 48(e) energy "
                                  "community at local unemployment >=5.5%, superfund proximity >80th "
                                  "percentile, or poverty rate >20%"),
        ("Grid capacity credit", "NREL capacity-credit studies by technology; marginal capacity cost "
                                  "$85/kW-yr (EIA AEO national average)"),
        ("Discount rate", "3% real, applied to every dimension's NPV and the Grand Unified Societal NPV"),
    ]
    for label, desc in constants:
        _label_cell(ws, row, 1, label, bold=True, wrap=True)
        c = ws.cell(row=row, column=2, value=desc)
        c.font = _body_font(size=9)
        c.fill = _fill(WHITE)
        c.border = _thin_border()
        c.alignment = _left(wrap=True)
        ws.merge_cells(start_row=row, start_column=2, end_row=row, end_column=3)
        ws.row_dimensions[row].height = 30
        row += 1
    row += 1

    row = _section_bar(ws, row, "Limitations & Known Approximations", 3)
    limitations = [
        "State-average unemployment and poverty benchmarks on the Economic Development tab are not "
        "auto-sourced; they default to the national average as an editable placeholder. Replace with "
        "BLS LAUS / Census SAIPE state figures for a precise comparison.",
        "State-average PM2.5 and ozone on the Public Health tab are a simplified proxy (national average "
        "scaled by this grid region's fossil-generation share), not an authoritative state monitor average.",
        "The Public Health tab's 'vulnerable population exposure' sub-score can read as a very small "
        "number (e.g. 0.8/100) when EJScreen's demographic percentages are expressed as fractions (0-1) "
        "rather than percentage points — this reproduces src/scoring/public_health.py's actual behavior "
        "exactly, including this quirk, rather than silently correcting it.",
        "If EJScreen was unreachable at analysis time, EJ-related figures throughout this workbook reflect "
        "national-average fallback values, not site-specific data — check the EJ community flag disclaimer "
        "on the PDF deliverables for this run.",
        "The Scope 2 evidence section on the Grid & Reliability tab is supplemental and does not feed the "
        "composite score. It reports evidence and gaps per check (adopted 2015 guidance and the proposed "
        "revision, shown separately) rather than a fixed score by offtake type.",
        "Avoided CO2 is valued in both Public Health (AVERT marginal) and Grid & Reliability (eGRID average). "
        "The Grand Unified Societal NPV keeps the Public Health valuation and excludes the grid one, so CO2 is "
        "counted once; each dimension tab still shows its own monetised value.",
        "The NPV Calculation tab's year-by-year grid has as many year columns as this project's contract "
        "term (capped at 30); extending the contract term beyond the generated grid requires manually "
        "adding columns — the NPV totals elsewhere always reflect the live contract-term input.",
        "Technology-specific constants (JEDI multipliers, capacity credit, land use, habitat score) are "
        "fixed to this project's technology; this workbook does not model switching technologies.",
    ]
    for text in limitations:
        c = ws.cell(row=row, column=1, value=f"- {text}")
        c.font = _body_font(size=9)
        c.fill = _fill(WHITE)
        c.border = _thin_border()
        c.alignment = _left(wrap=True)
        ws.merge_cells(start_row=row, start_column=1, end_row=row, end_column=3)
        ws.row_dimensions[row].height = 28
        row += 1

    _set_col_widths(ws, {"A": 32, "B": 46, "C": 30})
    ws.page_setup.orientation = "portrait"
    ws.page_setup.fitToWidth = 1
    ws.sheet_properties.pageSetUpPr.fitToPage = True
    # end _build_methodology_tab


# ─── Tab 10: Sensitivity Analysis ──────────────────────────────────────────────

def _build_sensitivity_tab(wb, result) -> None:
    title = SHEET_TITLES["sensitivity"]
    ws = wb.create_sheet(title)

    scores = {
        "Public Health":        result.public_health.score,
        "Economic Development": result.economic_development.score,
        "Ecosystem Services":   result.ecosystem_services.score,
        "Community Benefits":   result.community_benefits.score,
        "Grid & Reliability":   result.grid_reliability.score,
    }
    base_composite = result.composite_score
    ef = result.grid_data.grid_emission_factor
    gr_sub = result.grid_reliability.sub_scores
    w = _sc_gr._WEIGHTS

    def _approx_weight_scenario(boosted):
        wts = {k: (0.40 if k == boosted else 0.15) for k in scores}
        return sum(scores[k] * wts[k] for k in scores)

    def _approx_gr_score(delta_pct):
        new_ef = ef * (1 + delta_pct)
        carbon = min(100.0, new_ef * 200)
        return round(gr_sub["capacity_value"] * w["capacity_value"] + carbon * w["carbon_displacement"]
                     + gr_sub["fossil_displacement"] * w["fossil_displacement"]
                     + gr_sub["td_resilience"] * w["td_resilience"], 1)

    def _approx_composite_with_gr(new_gr_score):
        weights_applied = result.dimension_weights or {}
        return (scores["Public Health"] * weights_applied.get("public_health", 0.2)
                + scores["Economic Development"] * weights_applied.get("economic_development", 0.2)
                + scores["Ecosystem Services"] * weights_applied.get("ecosystem_services", 0.2)
                + scores["Community Benefits"] * weights_applied.get("community_benefits", 0.2)
                + new_gr_score * weights_applied.get("grid_reliability", 0.2))

    approx_gr_plus = _approx_gr_score(0.10)
    approx_gr_minus = _approx_gr_score(-0.10)
    approx_composite_plus = _approx_composite_with_gr(approx_gr_plus)
    approx_composite_minus = _approx_composite_with_gr(approx_gr_minus)

    # Rank scenarios by approximate impact magnitude for a conventional
    # tornado layout (largest swing at top). Actual cell values are live
    # formulas — this ordering is a one-time, generation-time convenience.
    weight_scenarios = [(k, abs(_approx_weight_scenario(k) - base_composite)) for k in scores]
    weight_scenarios.sort(key=lambda t: -t[1])
    ef_impact = abs(approx_composite_plus - approx_composite_minus)

    _title_band(ws, "Sensitivity Analysis", 6, color=TEAL_DARK)
    row = 3

    baseline_row = row
    row = _row_kv_formula(ws, row, "Baseline composite score", f"={COMPOSITE_SCORE}", fmt=NUM_FMT, bold=True)
    row += 1

    # ── Weight-shift scenarios ───────────────────────────────────────────────
    row = _section_bar(ws, row, "1. What If a Dimension Were Weighted 40% Instead of 20%?", 6)
    _label_cell(ws, row, 1, "Scenario", bold=True, bg=GREY_ROW)
    _label_cell(ws, row, 2, "PH wt", bold=True, bg=GREY_ROW)
    _label_cell(ws, row, 3, "ED wt", bold=True, bg=GREY_ROW)
    _label_cell(ws, row, 4, "ES wt", bold=True, bg=GREY_ROW)
    _label_cell(ws, row, 5, "CB wt", bold=True, bg=GREY_ROW)
    _label_cell(ws, row, 6, "GR wt", bold=True, bg=GREY_ROW)
    row += 1
    _label_cell(ws, row, 1, "", bg=GREY_ROW)
    _label_cell(ws, row, 2, "", bg=GREY_ROW)
    scenario_rows = {}
    score_name_map = {
        "Public Health": PH_SCORE, "Economic Development": ED_SCORE, "Ecosystem Services": ES_SCORE,
        "Community Benefits": CB_SCORE, "Grid & Reliability": GR_SCORE,
    }
    order = ["Public Health", "Economic Development", "Ecosystem Services", "Community Benefits",
             "Grid & Reliability"]

    composite_col = 8  # column H, used for the scenario's resulting composite score
    _label_cell(ws, row - 1, composite_col, "Resulting composite", bold=True, bg=GREY_ROW)
    for boosted, _impact in weight_scenarios:
        r = row
        _label_cell(ws, r, 1, f"{boosted} weighted 40%")
        wt_cells = []
        for col, dim in zip(range(2, 7), order):
            wt_val = 0.40 if dim == boosted else 0.15
            _input_cell(ws, r, col, wt_val, fmt=PCT_FMT)
            wt_cells.append(get_column_letter(col) + str(r))
        formula_terms = "+".join(f"{score_name_map[dim]}*{wt_cells[i]}" for i, dim in enumerate(order))
        _formula_cell(ws, r, composite_col, f"=ROUND({formula_terms},1)", fmt=NUM_FMT, bold=True, align="center")
        scenario_rows[boosted] = r
        row += 1
    row += 1

    # ── Grid emission factor scenarios ──────────────────────────────────────
    row = _section_bar(ws, row, "2. What If the Grid Emission Factor Changes +/-10%?", 6)
    _label_cell(ws, row, 1, "Scenario", bold=True, bg=GREY_ROW)
    _label_cell(ws, row, 2, "Grid EF (tCO2/MWh)", bold=True, bg=GREY_ROW)
    _label_cell(ws, row, 3, "New GR score", bold=True, bg=GREY_ROW)
    _label_cell(ws, row, composite_col, "Resulting composite", bold=True, bg=GREY_ROW)
    row += 1

    ef_plus_row = row
    _label_cell(ws, row, 1, "Grid EF +10%")
    _formula_cell(ws, row, 2, f"={GR_EMISSION_FACTOR}*1.1", fmt=NUM2_FMT, align="center")
    new_gr_plus_formula = (f"=ROUND(GR_SUB_CAPACITY*{w['capacity_value']}"
                            f"+MIN(100,B{row}*200)*{w['carbon_displacement']}"
                            f"+GR_SUB_FOSSIL*{w['fossil_displacement']}"
                            f"+GR_SUB_TD*{w['td_resilience']},1)")
    _formula_cell(ws, row, 3, new_gr_plus_formula, fmt=NUM_FMT, align="center")
    gr_plus_cell = f"C{row}"
    _formula_cell(
        ws, row, composite_col,
        f"=ROUND({PH_SCORE}*{W_PH}+{ED_SCORE}*{W_ED}+{ES_SCORE}*{W_ES}+{CB_SCORE}*{W_CB}+{gr_plus_cell}*{W_GR},1)",
        fmt=NUM_FMT, bold=True, align="center",
    )
    row += 1

    ef_minus_row = row
    _label_cell(ws, row, 1, "Grid EF -10%")
    _formula_cell(ws, row, 2, f"={GR_EMISSION_FACTOR}*0.9", fmt=NUM2_FMT, align="center")
    new_gr_minus_formula = (f"=ROUND(GR_SUB_CAPACITY*{w['capacity_value']}"
                             f"+MIN(100,B{row}*200)*{w['carbon_displacement']}"
                             f"+GR_SUB_FOSSIL*{w['fossil_displacement']}"
                             f"+GR_SUB_TD*{w['td_resilience']},1)")
    _formula_cell(ws, row, 3, new_gr_minus_formula, fmt=NUM_FMT, align="center")
    gr_minus_cell = f"C{row}"
    _formula_cell(
        ws, row, composite_col,
        f"=ROUND({PH_SCORE}*{W_PH}+{ED_SCORE}*{W_ED}+{ES_SCORE}*{W_ES}+{CB_SCORE}*{W_CB}+{gr_minus_cell}*{W_GR},1)",
        fmt=NUM_FMT, bold=True, align="center",
    )
    row += 2

    # ── Tornado chart data (low/high range per scenario) ────────────────────
    row = _section_bar(ws, row, "3. Tornado Chart Data (composite-score range per scenario)", 6)
    _label_cell(ws, row, 1, "Input", bold=True, bg=GREY_ROW)
    _label_cell(ws, row, 2, "Low (hidden base)", bold=True, bg=GREY_ROW)
    _label_cell(ws, row, 3, "Range (visible)", bold=True, bg=GREY_ROW)
    row += 1
    tornado_first_row = row

    for boosted, _impact in weight_scenarios:
        r = row
        sc_row = scenario_rows[boosted]
        _label_cell(ws, r, 1, f"{boosted} weight: 20% -> 40%")
        _formula_cell(ws, r, 2, f"=MIN(H{sc_row},B{baseline_row})", fmt=NUM_FMT, align="center")
        _formula_cell(ws, r, 3, f"=ABS(H{sc_row}-B{baseline_row})", fmt=NUM_FMT, align="center")
        row += 1

    ef_row_t = row
    _label_cell(ws, row, 1, "Grid emission factor: -10% / +10%")
    _formula_cell(ws, row, 2, f"=MIN(H{ef_plus_row},H{ef_minus_row})", fmt=NUM_FMT, align="center")
    _formula_cell(ws, row, 3, f"=ABS(H{ef_plus_row}-H{ef_minus_row})", fmt=NUM_FMT, align="center")
    row += 1
    tornado_last_row = row - 1
    row += 1

    chart = BarChart()
    chart.type = "bar"
    chart.grouping = "stacked"
    chart.overlap = 100
    chart.style = 10
    chart.title = "Composite Score Sensitivity (Tornado)"
    chart.x_axis.title = "Composite score"
    cats = Reference(ws, min_col=1, min_row=tornado_first_row, max_row=tornado_last_row)
    base_data = Reference(ws, min_col=2, min_row=tornado_first_row - 1, max_row=tornado_last_row)
    range_data = Reference(ws, min_col=3, min_row=tornado_first_row - 1, max_row=tornado_last_row)
    chart.add_data(base_data, titles_from_data=True)
    chart.add_data(range_data, titles_from_data=True)
    chart.set_categories(cats)
    chart.series[0].graphicalProperties.noFill = True
    chart.series[0].graphicalProperties.ln = None
    chart.series[1].graphicalProperties.solidFill = DIM_COLORS["grid_reliability"][2:]
    chart.legend = None
    chart.width = 26
    chart.height = 12
    ws.add_chart(chart, f"A{row}")

    _set_col_widths(ws, {"A": 32, "B": 16, "C": 16, "D": 12, "E": 12, "F": 12, "G": 4, "H": 18})
    _set_print_landscape(ws)
    # end _build_sensitivity_tab


# ─── Public API ───────────────────────────────────────────────────────────────

def generate_workbook(result, output_path: Union[str, BytesIO]) -> Union[str, BytesIO]:
    """
    Generate the full 10-tab Excel analysis workbook for a completed ImpactAnalysis.

    Unlike a data dump, every calculated cell is a live Excel formula that
    reproduces the exact math in src/scoring/*.py — sub-indicators, weights,
    monetization, and NPV all trace back to editable input cells. Changing a
    weight on the Score Waterfall tab, or the discount rate, or a benchmark,
    recalculates the composite score and every downstream number live.

    Build order matters only in the sense that the five dimension-detail tabs
    (3-7) must register their PH_SCORE/ED_SCORE/.../GR_NPV defined names
    before the workbook is saved; Excel formulas referencing a defined name
    are just text until save time, so later tabs can freely reference names
    registered by tabs built after them.

    Args:
        result:      ImpactAnalysis object
        output_path: file path (str) or BytesIO buffer

    Returns:
        output_path unchanged
    """
    wb = Workbook()
    wb.remove(wb.active)

    # Leaf tabs first — each registers its own {PREFIX}_SCORE/_ANNUAL/_NPV
    # defined names that every other tab references by name.
    _build_public_health_tab(wb, result)
    _build_economic_development_tab(wb, result)
    _build_ecosystem_services_tab(wb, result)
    _build_community_benefits_tab(wb, result)
    _build_grid_reliability_tab(wb, result)

    # Score Waterfall owns the project-wide inputs (capacity, contract term,
    # discount rate) and the editable weights; registers COMPOSITE_SCORE.
    _build_waterfall_tab(wb, result)

    # NPV Calculation and Sensitivity both consume the dimension + waterfall
    # outputs; Exec Summary consumes NPV + waterfall + community-benefits flags.
    _build_npv_tab(wb, result)
    _build_exec_summary_tab(wb, result)
    _build_methodology_tab(wb, result)
    _build_sensitivity_tab(wb, result)

    wb.active = 0
    wb.save(output_path)
    return output_path



