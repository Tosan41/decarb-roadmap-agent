"""
EU-Germany Excel workbook — a working model, not a snapshot.

Inputs live on "Assumptions & Methodology" (reference table + per-building
rates) and in the phase sheets' input columns (energy deltas from the model,
installed cost, BEG rate, life, maintenance). Everything derived — CO₂ by
scope, € savings, CO₂ levy, BEG/iSFP, net cost, payback, NPV, IRR, MAC,
portfolio totals, the emissions trajectory and both charts — is an Excel
formula, so a client can change a rate and see the effect immediately.

Cash flows reproduce the Python model exactly (CO₂ price escalation per
calendar year, maintenance, PV export), so the workbook and the app agree.
"""

from __future__ import annotations

from openpyxl import Workbook
from openpyxl.styles import Alignment, Font, PatternFill
from openpyxl.utils import get_column_letter as L
from openpyxl.workbook.defined_name import DefinedName

from src.de.constants import (
    BUILDING_TYPE_DE, CO2_PRICE_BASE_EUR_PER_T, CO2_PRICE_BASE_YEAR, CO2_PRICE_CAP_EUR_PER_T, CO2_PRICE_SOURCE,
    EEG_FEED_IN_EUR_PER_KWH, EF_GAS_SOURCE, EF_KG_PER_KWH, ISFP_BONUS_PCT, ISFP_MIN_INVESTMENT_EUR, BEG_MAX_RATE, BOILER_EFFICIENCY,
    HEAT_PUMP_SCOP_HIGH_TEMP, HEAT_PUMP_SCOP_LOW_TEMP,
)
from src.de.normalization import carrier_price
from src.de.regulatory import METHODOLOGY_REFERENCES
from src.mac_curve import mac_curve_data
from src.models import DecarbRoadmap
from src import carbon
from src.locale_profile import GROSS_LABEL, INCENTIVE_LABEL, NET_LABEL
from src.output import palette as P
from src.output.finance_sheet import CP, FR, CarbonRanges, write_carbon_sheet, write_reconciliation_sheet
from src.output.excel_charts import short_label
from src.output.xlsx_support import page_setup, text_height
from src.roadmap_builder import sbti_required_targets
from src.sbti_reference import target_basis

ASSUMP = "Assumptions & Methodology"
ES = "Executive Summary"
TT = "Targets & Totals"          # live-formula targets and totals (the former Executive Summary block)
A4 = 9                           # paper size: A4
CF = "Cash Flows"
PHASE_TABS = {1: "Phase 1 — Quick Wins", 2: "Phase 2 — Medium-Term", 3: "Phase 3 — Deep Retrofit"}
CF_YEARS = 50
MAXR = 400          # formula ranges cover rows 2..MAXR on phase sheets

EUR = '"€"#,##0'
EUR2 = '"€"#,##0.000'
KWH = '#,##0'
T2 = '0.00'
PCT = '0.0%'

_INPUT_FONT = Font(color="FF" + P.SLATE.lstrip("#"), bold=True)
_INPUT_FILL = PatternFill("solid", fgColor=P.xl(P.AMBER_SOFT))


def _q(sheet: str) -> str:
    return "'" + sheet.replace("'", "''") + "'"


_SITE_SUBS = [(r"\bEF_ELEC\b", "BLD_EF_ELEC"), (r"\bEF_GAS\b", "BLD_EF_GAS"),
              (r"\bEF_OIL\b", "BLD_EF_OIL"), (r"\bEF_LPG\b", "BLD_EF_LPG"),
              (r"\bEF_PELLETS\b", "BLD_EF_PELLETS"), (r"\bFEED_IN\b", "BLD_FEED_IN")]


def _localise(formulas: dict[str, str], brow: str, germany: bool) -> dict[str, str]:
    """Non-German sites: German national parameters (UBA factors, EEG feed-in, BEHG
    price) are replaced by the site's own row in the building table."""
    if germany:
        return formulas
    import re
    out = {}
    for k, f in formulas.items():
        for pat, nm in _SITE_SUBS:
            f = re.sub(pat, f"INDEX({nm},{brow})", f)
        out[k] = f
    return out


def _name(wb, name: str, sheet: str, ref: str) -> None:
    wb.defined_names[name] = DefinedName(name, attr_text=f"{_q(sheet)}!{ref}")


def _input(cell, fmt: str | None = None) -> None:
    cell.font = _INPUT_FONT
    cell.fill = _INPUT_FILL
    if fmt:
        cell.number_format = fmt


# Phase-sheet column layout -------------------------------------------------
COLS = [
    # key, header, width, kind ('in' = model/input value, 'f' = formula, 't' = text)
    ("id", "ECM ID", 13, "t"), ("name", "Measure", 32, "t"), ("name_de", "Name (DE)", 28, "t"),
    ("bld", "Building", 20, "t"), ("scope", "Scope", 8, "t"), ("year", "Impl. Year", 9, "in"),
    ("phase", "Phase", 6, "in"),
    ("gas", "Gas saved (kWh)", 12, "in"), ("oil", "Oil saved (kWh)", 11, "in"),
    ("lpg", "LPG saved (kWh)", 11, "in"), ("pel", "Pellets saved (kWh)", 11, "in"),
    ("ele", "Electricity saved (kWh)", 13, "in"), ("dh", "District heat saved (kWh)", 13, "in"),
    ("exp", "PV export (kWh)", 11, "in"),
    ("final", "Final energy saved (kWh)", 13, "f"),
    ("s1", "Scope 1 CO₂ (t)", 10, "f"), ("s2", "Scope 2 CO₂ (t)", 10, "f"),
    ("co2", "CO₂ savings (t/yr)", 11, "f"), ("levy_t", "CO₂-levy tonnes (t)", 11, "f"),
    ("energy_eur", "Energy € savings/yr (tariff as entered)", 13, "f"), ("levy_eur", "CO₂ cost avoided (yr 1)", 13, "f"),
    ("annual", "Annual € savings (yr 1)", 13, "f"),
    ("cost", GROSS_LABEL, 12, "in"), ("ref", "Cost Reference", 48, "t"),
    ("beg_cat", "BEG category", 9, "t"), ("beg_rate", "BEG rate", 8, "in"),
    ("beg_share", "BEG eligible share", 9, "in"), ("beg", "BEG subsidy", 11, "f"),
    ("isfp_flag", "iSFP-eligible measure", 9, "in"), ("isfp", "iSFP bonus", 10, "f"),
    ("net", NET_LABEL, 13, "f"), ("maint_pct", "Maintenance %/yr", 12, "in"),
    ("maint", "Maintenance €/yr", 12, "f"), ("life", "Useful life (yrs)", 8, "in"),
    ("payback", "Payback (yrs, on net)", 9, "f"), ("npv", "NPV", 12, "f"), ("irr", "IRR", 8, "f"),
    ("mac", "MAC (€/tCO₂e, after CO₂ cost)", 11, "f"),
    ("prereq", "Prerequisites", 12, "t"), ("geg", "GEG reference", 24, "t"),
    ("brow", "Rate row (helper)", 6, "f"),
]
C = {k: L(i) for i, (k, *_rest) in enumerate(COLS, start=1)}


def _phase_row_formulas(r: int, cf_row: int) -> dict[str, str]:
    c = {k: f"${v}{r}" for k, v in C.items()}
    rate = lambda col: f"INDEX({col},{c['brow']})"
    return {
        "final": f"=SUM({C['gas']}{r}:{C['dh']}{r})",
        "s1": f"=({c['gas']}*EF_GAS+{c['oil']}*EF_OIL+{c['lpg']}*EF_LPG+{c['pel']}*EF_PELLETS)/1000",
        "s2": f"=({c['ele']}*EF_ELEC+{c['dh']}*{rate('BLD_DH_EF')})/1000",
        "co2": f"={c['s1']}+{c['s2']}",
        "levy_t": f"=({c['gas']}*EF_GAS+{c['oil']}*EF_OIL+{c['lpg']}*EF_LPG)/1000",
        "energy_eur": (f"={c['gas']}*{rate('BLD_GAS_RATE')}+{c['oil']}*{rate('BLD_OIL_RATE')}"
                       f"+{c['lpg']}*{rate('BLD_LPG_RATE')}+{c['pel']}*{rate('BLD_PELLET_RATE')}"
                       f"+{c['ele']}*{rate('BLD_ELEC_RATE')}+{c['dh']}*{rate('BLD_DH_RATE')}"
                       f"+{c['exp']}*FEED_IN"),
        "annual": f"={c['energy_eur']}+{c['levy_eur']}",
        "beg": f"={c['cost']}*{c['beg_share']}*{c['beg_rate']}",
        "isfp": (f"=IF(AND({c['isfp_flag']}=\"Yes\",{rate('BLD_ISFP')}=\"Yes\",{c['beg_rate']}>0),"
                 f"MAX(0,{c['cost']}*{c['beg_share']}-ISFP_MIN)*MIN(ISFP_BONUS,BEG_MAX-{c['beg_rate']}),0)"),
        "net": f"=MAX(0,{c['cost']}-{c['beg']}-{c['isfp']})",
        "maint": f"={c['cost']}*{c['maint_pct']}",
        "payback": f"={_q(CF)}!{CF_COL['payback']}{cf_row}",
        "npv": f"={_q(CF)}!{CF_COL['npv']}{cf_row}",
        "irr": f"={_q(CF)}!{CF_COL['irr']}{cf_row}",
        "mac": f"=IF({c['co2']}*{c['life']}>0.1,-{c['npv']}/({c['co2']}*{c['life']}),\"n/a\")",
        "brow": f"=MATCH({c['bld']},BLD_NAMES,0)",
    }


# Cash Flows sheet layout ---------------------------------------------------
_CF_FIXED = ["key", "net", "life", "year", "energy", "levy_t", "maint"]
CF_COL: dict[str, str] = {k: L(i) for i, k in enumerate(_CF_FIXED, start=1)}
_cf0 = len(_CF_FIXED) + 1                                 # first unlimited CF column
CF_FLOW = [L(_cf0 + t) for t in range(CF_YEARS)]           # t = 1..50
CF_COL["t0"] = L(_cf0 + CF_YEARS)
CF_LIFE = [L(_cf0 + CF_YEARS + 1 + t) for t in range(CF_YEARS)]
CF_CUM = [L(_cf0 + 2 * CF_YEARS + 1 + t) for t in range(CF_YEARS)]
CF_COL["payback"] = L(_cf0 + 3 * CF_YEARS + 1)
CF_COL["npv"] = L(_cf0 + 3 * CF_YEARS + 2)
CF_COL["irr"] = L(_cf0 + 3 * CF_YEARS + 3)


# Funded Package sheet layout -----------------------------------------------
FP = "Funded Package"
FP_FIRST = 26                       # first measure row
FP_COLS = [
    ("id", "ECM ID", 13, "t"), ("name", "Measure", 30, "t"), ("bld", "Building", 20, "t"),
    ("domain", "Domain", 22, "t"), ("phase", "Phase", 6, "t"), ("year", "Impl. Year", 9, "t"),
    ("bundle", "Funded as bundle", 14, "t"),
    ("gas", "Gas saved (kWh)", 12, "in"), ("oil", "Oil saved (kWh)", 11, "in"),
    ("lpg", "LPG saved (kWh)", 11, "in"), ("pel", "Pellets saved (kWh)", 11, "in"),
    ("ele", "Electricity saved (kWh)", 13, "in"), ("dh", "District heat saved (kWh)", 13, "in"),
    ("exp", "PV export (kWh)", 11, "in"),
    ("final", "Final energy saved (kWh)", 13, "f"),
    ("s1", "Scope 1 CO₂ (t)", 10, "f"), ("s2", "Scope 2 CO₂ (t)", 10, "f"),
    ("co2", "CO₂ savings (t/yr)", 11, "f"), ("energy_eur", "Energy € savings/yr", 13, "f"),
    ("cost", GROSS_LABEL, 13, "in"), ("beg_rate", "BEG rate", 8, "in"),
    ("beg_share", "BEG eligible share", 9, "in"), ("beg", "Est. BEG grant", 11, "f"),
    ("isfp_flag", "iSFP-eligible measure", 9, "in"), ("isfp", "Est. iSFP bonus", 10, "f"),
    ("grants", "Est. grants total", 11, "f"), ("mac", "Ranking MAC (€/t, full roadmap)", 12, "t"),
    ("brow", "Rate row (helper)", 6, "f"),
]
FC = {k: L(i) for i, (k, *_r) in enumerate(FP_COLS, start=1)}
FP_CELLS = {   # summary cells on the Funded Package sheet
    "budget": "B4", "period": "B5", "gross": "B6", "headroom": "B7", "beg": "B8", "isfp": "B9",
    "grants": "B10", "net": "B11", "co2": "B12", "s1": "B13", "s2": "B14", "kwh": "B15",
    "target": "B16", "gap": "B17", "share": "B18", "full": "B19", "n": "B20",
}


def _fp_row_formulas(r: int) -> dict[str, str]:
    c = {k: f"${v}{r}" for k, v in FC.items()}
    rate = lambda col: f"INDEX({col},{c['brow']})"
    return {
        "final": f"=SUM({FC['gas']}{r}:{FC['dh']}{r})",
        "s1": f"=({c['gas']}*EF_GAS+{c['oil']}*EF_OIL+{c['lpg']}*EF_LPG+{c['pel']}*EF_PELLETS)/1000",
        "s2": f"=({c['ele']}*EF_ELEC+{c['dh']}*{rate('BLD_DH_EF')})/1000",
        "co2": f"={c['s1']}+{c['s2']}",
        "energy_eur": (f"={c['gas']}*{rate('BLD_GAS_RATE')}+{c['oil']}*{rate('BLD_OIL_RATE')}"
                       f"+{c['lpg']}*{rate('BLD_LPG_RATE')}+{c['pel']}*{rate('BLD_PELLET_RATE')}"
                       f"+{c['ele']}*{rate('BLD_ELEC_RATE')}+{c['dh']}*{rate('BLD_DH_RATE')}"
                       f"+{c['exp']}*FEED_IN"),
        "beg": f"={c['cost']}*{c['beg_share']}*{c['beg_rate']}",
        "isfp": (f"=IF(AND({c['isfp_flag']}=\"Yes\",{rate('BLD_ISFP')}=\"Yes\",{c['beg_rate']}>0),"
                 f"MAX(0,{c['cost']}*{c['beg_share']}-ISFP_MIN)*MIN(ISFP_BONUS,BEG_MAX-{c['beg_rate']}),0)"),
        "grants": f"={c['beg']}+{c['isfp']}",
        "brow": f"=MATCH({c['bld']},BLD_NAMES,0)",
    }


def _fp_row_formulas_site(r: int, germany: bool) -> dict[str, str]:
    return _localise(_fp_row_formulas(r), f"${FC['brow']}{r}", germany)


def _phase_row_formulas_site(r: int, cf_row: int, germany: bool, added: str) -> dict[str, str]:
    """``added``: the site's yearly CO₂-cost range on the Carbon Pricing sheet."""
    f = _localise(_phase_row_formulas(r, cf_row), f"${C['brow']}{r}", germany)
    year = f"${C['year']}{r}"
    f["levy_eur"] = f"=${C['levy_t']}{r}*{CarbonRanges.at(added, year)}"
    return f


def _funded_package_sheet(ws, fp) -> None:
    """Funded measures (sequential re-run, inputs) with live formulas, budget summary,
    deferred and urgent measures. Same FundedPackage object as the app and memo."""
    from src.output.excel_workbook import _highlight, _write_header_row
    from src.de.regulatory import REGULATORY_RULES

    ws["A1"] = f"Funded Package — €{fp.budget_gross:,.0f} gross budget · {fp.budget_period}"
    ws["A1"].font = Font(bold=True, size=13)
    ws["A2"] = ("The gross budget is tested against gross installed capex. Estimated BEG/iSFP grants are shown "
                "separately and do not expand it. Savings are recalculated with only the funded "
                "measures, stacked sequentially — lower than the full roadmap by design. The "
                "Phase sheets still show the full technical opportunity."
                + (f" {fp.planning_note}" if fp.planning_note else ""))
    ws["A2"].alignment = Alignment(wrap_text=True)
    ws.merge_cells("A2:G2")
    ws["A2"].alignment = Alignment(wrap_text=True, vertical="top")

    n = len(fp.funded_measures)
    last = FP_FIRST + max(n, 1) - 1
    rng = lambda k: f"{FC[k]}{FP_FIRST}:{FC[k]}{last}"
    es = _q(TT)
    summary = [
        ("budget", "Capital budget (gross €)", fp.budget_gross, EUR),
        ("period", "Budget period", fp.budget_period, None),
        ("gross", GROSS_LABEL, f"=SUM({rng('cost')})", EUR),
        ("headroom", "Remaining headroom", "=B4-B6", EUR),
        ("beg", "Estimated BEG grants (separate)", f"=SUM({rng('beg')})", EUR),
        ("isfp", "Estimated iSFP bonus (separate)", f"=SUM({rng('isfp')})", EUR),
        ("grants", INCENTIVE_LABEL + " (BEG + iSFP)", "=B8+B9", EUR),
        ("net", NET_LABEL, "=MAX(0,B6-B10)", EUR),
        ("co2", "Funded CO₂ savings (t/yr, sequential)", f"=SUM({rng('co2')})", T2),
        ("s1", "  Scope 1", f"=SUM({rng('s1')})", T2),
        ("s2", "  Scope 2", f"=SUM({rng('s2')})", T2),
        ("kwh", "Funded final energy savings (kWh/yr)", f"=SUM({rng('final')})", KWH),
        ("target", "Planning target reduction, Scope 1 + 2 (t/yr)", f"={es}!C11+{es}!C12", T2),
        ("gap", "Remaining target gap (t/yr)",
         f"=MAX(0,{es}!C11-B13)+MAX(0,{es}!C12-B14)", T2),
        ("share", "Share of planning target delivered",
         f"=IF(B16>0,(MIN(B13,{es}!C11)+MIN(B14,{es}!C12))/B16,1)", PCT),
        ("full", "Full technical roadmap CO₂ (t/yr)", f"={es}!G25+{es}!G26+{es}!G27", T2),
        ("n", "Measures funded", f"=COUNTA({rng('id')})", None),
    ]
    for key, label, val, fmt in summary:
        ref = FP_CELLS[key]
        ws[f"A{ref[1:]}"] = label
        ws[f"A{ref[1:]}"].font = Font(bold=True)
        ws[ref] = val
        if key == "budget":
            _input(ws[ref], EUR)
        elif fmt:
            ws[ref].number_format = fmt
    if fp.headroom < 0:
        _highlight(ws[FP_CELLS["headroom"]])
    ws["A22"] = "Prioritisation method"
    ws["A22"].font = Font(bold=True)
    ws["A22"].alignment = Alignment(vertical="top")
    ws["B22"] = fp.prioritisation_method
    ws["B22"].alignment = Alignment(wrap_text=True, vertical="top")
    ws.merge_cells("B22:G22")                   # stays on the first printed page
    ws.row_dimensions[22].height = text_height(fp.prioritisation_method, 98)
    for rr in range(4, 21):
        ws[f"A{rr}"].alignment = Alignment(wrap_text=True, vertical="top")
        ws[f"B{rr}"].alignment = Alignment(vertical="top", horizontal="right" if rr != 5 else "left")
        ws.row_dimensions[rr].height = text_height(ws[f"A{rr}"].value or "", 28)

    ws.cell(FP_FIRST - 2, 1, "Funded measures (stacking order)").font = Font(bold=True, size=11)
    _write_header_row(ws, FP_FIRST - 1, [h for _, h, _, _ in FP_COLS])
    bundle_of = {}
    for b in fp.bundles:
        if b.funded and len(b.member_ids) > 1:
            for m in b.member_ids:
                bundle_of[(b.building, m)] = b.label
    mac_of = {(b.building, m): b.mac for b in fp.bundles if b.funded for m in b.member_ids}
    for i, a in enumerate(fp.funded_measures):
        r = FP_FIRST + i
        d = a.energy_delta_kwh
        vals = {
            "id": a.ecm.ecm_id, "name": a.ecm.name, "bld": a.building.name,
            "domain": a.ecm.domain, "phase": a.recommended_phase, "year": a.implementation_year,
            "bundle": bundle_of.get((a.building.name, a.ecm.ecm_id), "—"),
            "gas": d.get("natural_gas", 0), "oil": d.get("heating_oil", 0),
            "lpg": d.get("lpg", 0), "pel": d.get("wood_pellets", 0),
            "ele": d.get("electricity", 0), "dh": d.get("district_heating", 0),
            "exp": a.pv_export_kwh, "cost": a.installed_cost, "beg_rate": a.beg_rate_pct / 100,
            "beg_share": a.ecm.beg_funded_share, "isfp_flag": "Yes" if a.ecm.isfp_bonus else "No",
            "mac": round(mac_of.get((a.building.name, a.ecm.ecm_id), a.mac)),
        }
        f = _fp_row_formulas_site(r, a.building.is_germany)
        if not a.building.is_germany:
            vals["beg_rate"], vals["beg_share"], vals["isfp_flag"] = 0, 0, "No"
        for j, (key, _h, _w, kind) in enumerate(FP_COLS, start=1):
            cell = ws.cell(r, j, f[key] if kind == "f" else vals.get(key, ""))
            if kind == "in":
                _input(cell)
            fmt = {"cost": EUR, "beg": EUR, "isfp": EUR, "grants": EUR, "energy_eur": EUR,
                   "mac": EUR, "s1": T2, "s2": T2, "co2": T2, "beg_rate": PCT,
                   "beg_share": PCT}.get(key)
            if key in ("gas", "oil", "lpg", "pel", "ele", "dh", "exp", "final"):
                fmt = KWH
            if fmt:
                cell.number_format = fmt
    for j, (_k, _h, w, _kind) in enumerate(FP_COLS, start=1):
        ws.column_dimensions[L(j)].width = w
    ws.column_dimensions["A"].width = 28
    ws.column_dimensions[FC["brow"]].hidden = True

    r = last + 3
    ws.cell(r, 1, "Deferred measures (inside the budget period, not funded)").font = Font(bold=True, size=11)
    _write_header_row(ws, r + 1, ["Measure", "Building", "Gross cost (full roadmap)", "MAC (€/t)",
                                  "Phase", "Reason"])
    r += 2
    if not fp.deferred_measures:
        ws.cell(r, 1, "None — every measure in the budget period is funded.")
        r += 1
    for a in fp.deferred_measures:
        ws.cell(r, 1, f"{a.ecm.ecm_id[7:]} {a.ecm.name}").alignment = Alignment(wrap_text=True, vertical="top")
        ws.cell(r, 2, a.building.name).alignment = Alignment(vertical="top")
        ws.cell(r, 3, a.installed_cost).number_format = EUR
        ws.cell(r, 4, a.mac).number_format = EUR
        ws.cell(r, 5, a.recommended_phase)
        for cc in (3, 4, 5):
            ws.cell(r, cc).alignment = Alignment(vertical="top")
        reason = fp.deferred_reason.get((a.building.name, a.ecm.ecm_id), "")
        ws.cell(r, 6, reason).alignment = Alignment(wrap_text=True, vertical="top")
        ws.merge_cells(start_row=r, start_column=6, end_row=r, end_column=12)
        ws.row_dimensions[r].height = max(text_height(reason, 100), text_height(ws.cell(r, 1).value, 28))
        r += 1
    if fp.out_of_period_count:
        ws.cell(r, 1, f"{fp.out_of_period_count} further measure(s) fall after the budget period "
                      "— see the Phase sheets.").font = Font(italic=True)
        r += 1

    r += 1
    ws.cell(r, 1, "Urgent — Outside Budget").font = Font(bold=True, size=11)
    _write_header_row(ws, r + 1, ["Measure", "Building", "Deadline", "Rule", "Rule status",
                                  "Bundle gross cost", "Funding shortfall"])
    r += 2
    if not fp.urgent:
        ws.cell(r, 1, "None — no in-force regulatory deadline falls inside the budget period "
                      "for an unfunded measure.")
        r += 1
    for u in fp.urgent:
        ws.cell(r, 1, f"{u.measure.ecm.ecm_id[7:]} {u.measure.ecm.name}"
                      + (f" (+ {', '.join(i[7:] for i in u.bundle_ids[1:])})" if len(u.bundle_ids) > 1 else ""))
        ws.cell(r, 2, u.measure.building.name)
        ws.cell(r, 3, u.deadline_year)
        ws.cell(r, 4, u.rule.name)
        ws.cell(r, 5, u.rule.status)
        ws.cell(r, 6, u.bundle_gross_cost).number_format = EUR
        ws.cell(r, 7, f"=MAX(0,F{r}-MAX(0,{FP_CELLS['headroom']}))").number_format = EUR
        for cc in range(1, 8):
            ws.cell(r, cc).alignment = Alignment(wrap_text=True, vertical="top")
        _highlight(ws.cell(r, 7))
        r += 1
    for note in fp.former_deadlines:
        ws.cell(r, 1, note).alignment = Alignment(wrap_text=True)
        ws.merge_cells(start_row=r, start_column=1, end_row=r, end_column=7)
        ws.row_dimensions[r].height = text_height(note, 128)
        r += 1

    r += 1
    print_end = r
    ws.cell(r, 1, "Rule provenance: the primary sources for every rule above are listed in full on the "
                  "'Regulatory Sources' sheet (printed there); the summary table below is not printed.").font = Font(italic=True, size=9)
    r += 2
    ws.cell(r, 1, "Rule provenance (primary sources, read 30 Nov 2026)").font = Font(bold=True, size=11)
    _write_header_row(ws, r + 1, ["Rule", "Version", "Jurisdiction", "Effective", "Status",
                                  "Source", "Verification"])
    r += 2
    for rule in REGULATORY_RULES.values():
        for j, v in enumerate([rule.name, rule.version, rule.jurisdiction, rule.effective,
                               rule.status, rule.source, rule.verified], start=1):
            ws.cell(r, j, v)
        r += 1
    ws.freeze_panes = "B4"
    ws.row_dimensions[2].height = text_height(ws["A2"].value, sum(
        ws.column_dimensions[L(j)].width or 9 for j in range(1, 8)))
    for cell in ws[FP_FIRST - 1]:
        cell.alignment = Alignment(wrap_text=True, vertical="bottom", horizontal="center")
    ws.row_dimensions[FP_FIRST - 1].height = 45
    for rr in range(FP_FIRST, FP_FIRST + max(n, 1)):
        for cc in range(1, len(FP_COLS) + 1):
            ws.cell(rr, cc).alignment = Alignment(wrap_text=cc in (2, 4, 7), vertical="top")
    # Two print ranges: the budget summary (one page) and the measure tables (ID and name repeated)
    page_setup(ws, landscape=True, fit_width=3, title_cols="A:B", paper=A4)
    ws.print_area = [f"A1:G{FP_FIRST - 3}", f"A{FP_FIRST - 2}:{FC['mac']}{print_end}"]


def _screening_site_summary(es, nr: int, d: dict) -> int:
    """Executive Summary block for a European site outside Germany: coverage and gaps,
    never German rules, benchmarks or grants."""
    from src.country import ASSESSMENT_LABELS, country
    cov = d["coverage"]
    es.cell(nr, 1, f"{country(d['country']).name} — Engineering screening ({d['building']})"
            ).font = Font(bold=True, size=11)
    nr += 1
    screened = d.get("screening_only", [])
    rows = [(ASSESSMENT_LABELS[k], f"{v.level} — {v.text}") for k, v in cov.assessments.items()]
    rows += [("Missing inputs", f"{len(cov.missing_inputs)} — listed on 'Coverage & Location'"),
             ("Screening-only measures", (", ".join(f"{m['id']} ({m['co2_t']:.1f} t/yr)" for m in screened)
                                          + " — energy/CO₂ only, outside all totals") if screened else "none"),
             ("In portfolio totals", cov.rollup_note)]
    for lab, val in rows:
        es.cell(nr, 1, lab).font = Font(bold=True)
        es.cell(nr, 2, val).alignment = Alignment(wrap_text=True)
        es.merge_cells(start_row=nr, start_column=2, end_row=nr, end_column=6)
        es.cell(nr, 2).alignment = Alignment(wrap_text=True, vertical="top")
        es.row_dimensions[nr].height = text_height(str(val), 80)
        nr += 1
    return nr + 1


def _regulatory_sources_sheet(ws, rm) -> None:
    """Every rule the regulatory statements rely on — jurisdiction, version, effective date,
    status, primary source — plus the per-building evidence and the analysis date."""
    from src.de.regulatory import REGULATORY_RULES
    from src.output.excel_workbook import _write_header_row
    bds = rm.locale_details["buildings"]
    as_of = bds[0]["heat_planning"]["analysis_date"] if bds else None
    ws["A1"] = "Regulatory sources and evidence"
    ws["A1"].font = Font(bold=True, size=13)
    ws["A2"] = (f"Analysis date: {as_of:%d %b %Y}. " if as_of else "") + (
        "A building-level finding is stated only when the applicable rule, its threshold and "
        "building evidence are available; otherwise the item to verify and its source are listed. "
        "These are German rules and apply to German sites only; sites in other countries show "
        "'Local regulatory checks not assessed'.")
    ws["A2"].alignment = Alignment(wrap_text=True)
    ws.merge_cells("A2:H2")
    ws.row_dimensions[2].height = 32
    _write_header_row(ws, 4, ["Rule", "Jurisdiction", "Version", "Effective", "Status",
                              "In force for owners", "Primary source", "What was verified"])
    r = 5
    for rule in REGULATORY_RULES.values():
        for j, v in enumerate([rule.name, rule.jurisdiction, rule.version, rule.effective,
                               rule.status, "Yes" if rule.in_force else "No", rule.source,
                               rule.verified], start=1):
            ws.cell(r, j, v).alignment = Alignment(wrap_text=True, vertical="top")
        r += 1
    r += 1
    ws.cell(r, 1, "Building evidence").font = Font(bold=True, size=11)
    _write_header_row(ws, r + 1, ["Building", "Item", "State", "Detail", "Evidence / where to verify",
                                  "Date", "", ""])
    r += 2
    for d in bds:
        m = d["meps"]
        items = [("EPBD MEPS", m.status, m.finding or m.headline,
                  m.evidence or "; ".join(m.verify), m.evidence_date or m.analysis_date)]
        items += [(f.question, f.state, f.detail, f.source, f.as_of)
                  for f in (d["heat_planning"][k] for k in ("plan", "designation", "connection"))]
        for item, state, detail, src, when in items:
            for j, v in enumerate([d["building"], item, state, detail, src,
                                   f"{when:%d %b %Y}" if when else ""], start=1):
                ws.cell(r, j, v).alignment = Alignment(wrap_text=True, vertical="top")
            r += 1
    for col, w in zip("ABCDEFGH", [30, 18, 24, 22, 34, 12, 40, 40]):
        ws.column_dimensions[col].width = w
    ws.row_dimensions[2].height = text_height(ws["A2"].value, 200)
    ws.freeze_panes = "A5"
    page_setup(ws, landscape=True, title_rows="4:4", area=f"A1:H{r}", paper=9)


def _budget_scenario_block(es, fp, nr: int) -> int:
    """Executive Summary 'Budget Scenario' rows, all pulled from the Funded Package sheet."""
    q = _q(FP)
    ref = lambda k: f"={q}!{FP_CELLS[k]}"
    es.cell(nr, 1, f"Budget Scenario — {fp.budget_period}").font = Font(bold=True, size=11)
    nr += 1
    if fp.planning_note:
        es.cell(nr, 1, fp.planning_note).font = Font(italic=True, size=9)
        nr += 1
    rows = [
        ("Capital budget (gross)", ref("budget"), EUR),
        ("Measures funded", ref("n"), None),
        (GROSS_LABEL, ref("gross"), EUR),
        ("Remaining headroom", ref("headroom"), EUR),
        (INCENTIVE_LABEL + " (BEG/iSFP, verify eligibility)", ref("grants"), EUR),
        (NET_LABEL, ref("net"), EUR),
        ("Funded CO₂ savings (t/yr, sequential)", ref("co2"), "#,##0.0"),
        ("Share of planning target delivered", ref("share"), PCT),
        ("Remaining target gap (t/yr)", ref("gap"), "#,##0.0"),
    ]
    for lab, f, fmt in rows:
        es.cell(nr, 1, lab)
        c = es.cell(nr, 2, f)
        if fmt:
            c.number_format = fmt
        nr += 1
    if fp.urgent:
        from src.output.excel_workbook import _highlight
        c = es.cell(nr, 1, f"ATTENTION: {len(fp.urgent)} measure(s) with an in-force regulatory "
                           "deadline in the budget period are not funded — see 'Funded Package'.")
        _highlight(c)
        nr += 1
    return nr + 1


def _eur(x: float) -> str:
    return f"€{x:,.0f}"


def _de_extra_verify(rm, recs) -> list[str]:
    """German evidence to see before approval: iSFP, Energieausweis, heat-planning status."""
    out = []
    isfp = sum(getattr(a, "isfp_bonus_eur", 0) or 0 for a in recs)
    if isfp > 0:
        out.append(f"the iSFP (Sanierungsfahrplan) document behind the {_eur(isfp)} iSFP bonus")
    for d in (rm.locale_details or {}).get("buildings", []):
        if d.get("workflow", "de") != "de":
            continue
        open_items = [f"{f.question.lower()} ({f.state})"
                      for f in (d["heat_planning"][k] for k in ("plan", "designation", "connection"))
                      if not f.verified]
        if open_items:
            out.append(f"heat-planning status for {d['building']}: " + "; ".join(open_items)
                       + " — municipal heat plan and network operator (sources on 'Regulatory Sources')")
        if d["meps"].verify:
            out.append(f"the Energieausweis for {d['building']} (certified primary and final energy; "
                       "the certified value, not this model, is what any MEPS threshold is checked against)")
    return out


def _executive_summary_de(es, rm, fp) -> None:
    """One-page decision summary (Germany / Europe): funded package, or the proposed first
    phase, beside the full roadmap. Results at export, from the same roadmap as the app and
    the executive memo; the live formulas are on 'Targets & Totals' and the detail sheets."""
    from src.output.excel_workbook import _highlight, _write_header_row
    from src.output.summary_text import decision_line, handoffs, imports_mwh, next_steps, years
    port = rm.portfolio
    W = {"A": 38, "B": 10, "C": 19, "D": 19, "E": 36}
    for col, w in W.items():
        es.column_dimensions[col].width = w
    total_w = sum(W.values())

    def merged(r, text, size=10, bold=False, italic=False):
        es.merge_cells(start_row=r, start_column=1, end_row=r, end_column=5)
        c = es.cell(r, 1, text)
        c.font = Font(size=size, bold=bold, italic=italic)
        c.alignment = Alignment(wrap_text=True, vertical="top")
        es.row_dimensions[r].height = text_height(text, total_w, size)
        return c

    h_funded, h_full = handoffs(rm)
    sites = (h_full or {}).get("sites", [])
    bs = port.buildings
    if len(bs) == 1:
        s0 = sites[0] if sites else {}
        loc = s0.get("location_text") or ", ".join(x for x in (bs[0].city, bs[0].plz) if x)
        zone = s0.get("grid_region")
        site = f"{bs[0].name} — {loc}" + (f" (electricity bidding zone {zone})" if zone else "")
    else:
        site = f"Portfolio of {len(bs)} buildings: " + ", ".join(b.name for b in bs[:4]) + (", …" if len(bs) > 4 else "")
    an = (rm.locale_details or {}).get("analysis_date", "")
    merged(1, f"Decarbonization Roadmap — Executive Summary · {port.client_name}", 15, True)
    merged(2, site, 11, True)
    merged(3, f"Analysis date {an} · Base year {port.base_year} · Target year {port.target_year} · "
              f"{len(bs)} building(s) · euros (€), metric tonnes CO₂e (tCO₂e)")
    merged(4, f"Planning target: {port.target_reduction_pct:.0f}% reduction in Scope 1 and in Scope 2 separately "
              f"by {port.target_year}, from the {port.base_year} baseline — your planning target (SBTi "
              "methodology not applied; reference values on 'Targets & Totals').", bold=True)
    dec = merged(5, decision_line(rm, fp, _eur, "BEG/iSFP grants"), 10, True)
    dec.fill = PatternFill("solid", fgColor=P.xl(P.AMBER_SOFT))
    es.cell(6, 1, "Decision summary — results at export").font = Font(bold=True, size=12)

    st = rm.scope_targets or {}
    t1 = st.get("scope1", {}).get("target_tons_exact", 0) or 0
    t2 = st.get("scope2", {}).get("target_tons_exact", 0) or 0
    tgt = t1 + t2

    def figures(recs, s1=None, s2=None):
        s1 = sum(a.scope1_co2_savings_tons for a in recs) if s1 is None else s1
        s2 = sum(a.scope2_co2_savings_tons for a in recs) if s2 is None else s2
        case = carbon.financial_case(recs, port)
        gross, net = case.gross, case.net
        return {"n": len(recs), "years": years(recs), "gross": gross, "inc": gross - net, "net": net,
                "energy": case.annual_base, "levy": case.annual_reg, "annual": case.annual,
                "payback": "n/a" if case.payback() is None else case.payback(), "npv": case.npv, "s1": s1, "s2": s2, "co2": s1 + s2,
                "gap": max(0, t1 - s1) + max(0, t2 - s2),
                "share": (min(s1, t1) + min(s2, t2)) / tgt if tgt > 0 else 1.0}

    full = figures(rm.all_ecms)
    p1 = next((p for p in rm.phases if p.phase_number == 1), None)
    if fp is not None:
        col_c = f"Funded package — €{fp.budget_gross:,.0f} gross budget, {fp.budget_period}"
        c = figures(fp.funded_measures, fp.funded_scope1_t, fp.funded_scope2_t)
        c.update(gross=fp.total_gross_cost, inc=fp.total_estimated_grants, net=fp.net_cost_after_grants,
                 headroom=fp.headroom)
    else:
        col_c = (f"Proposed first phase — Phase 1 {p1.phase_name if p1 else ''}, "
                 f"{p1.start_year if p1 else ''}–{p1.end_year if p1 else ''} · PROPOSED (no budget "
                 "entered; savings as sequenced in the full roadmap)")
        c = figures(p1.ecms if p1 else [])
    col_d = f"Full technical roadmap — all phases, {full['years']}"
    r = 7
    _write_header_row(es, r, ["Figure", "Units", col_c, col_d, "Scope and basis"])
    for j in range(1, 6):
        es.cell(r, j).alignment = Alignment(wrap_text=True, vertical="top", horizontal="center")
        es.cell(r, j).font = Font(bold=True, size=10)
    es.row_dimensions[r].height = max(text_height(col_c, W["C"] * 0.85, 10), text_height(col_d, W["D"] * 0.85, 10))
    r += 1
    budget_note = "; the gross budget is tested against this" if fp is not None else ""
    c["id"] = (h_funded or {}).get("scenario_id", "—") if fp is not None else "— (not a handoff scenario)"
    full["id"] = (h_full or {}).get("scenario_id", "—")
    c["imports"] = imports_mwh(h_funded) if fp is not None else "—"
    full["imports"] = imports_mwh(h_full)
    c["base"] = full["base"] = rm.baseline_scope1_tons + rm.baseline_scope2_tons
    c["tgt"] = full["tgt"] = tgt
    full["headroom"] = "n/a"
    lines = [
        ("id", "Scenario ID (RE Procurement handoff)", "ID", "Same IDs as the app's RE Procurement page"),
        ("imports", f"Forecast grid imports after on-site generation, {port.target_year}", "MWh/yr",
         "Annual electricity demand handed to RE Procurement (post-retrofit demand less self-used on-site PV)"),
        ("n", "Measures", "count", "Measures in each column"),
        ("years", "Implementation years", "years", "Years the measures are installed (model output)"),
        ("base", "Baseline emissions, Scope 1 + 2", "tCO₂e/yr",
         f"{port.base_year} baseline: on-site fuels + grid electricity and district heat (location-based)"),
        ("tgt", "Planning-target reduction required", "tCO₂e/yr",
         f"{port.target_reduction_pct:.0f}% of each scope's {port.base_year} baseline"),
        ("gross", GROSS_LABEL, "€", "Before incentives" + budget_note),
        ("inc", INCENTIVE_LABEL, "€",
         "BEG + iSFP bonus. Estimates, not approvals — apply before contracts are signed; not added to any budget"),
        ("net", NET_LABEL, "€", "Gross capex − estimated incentives"),
        ("energy", "Annual energy savings (year 1)", "€/yr",
         "At the tariffs as entered, after interactions"
         + ("; funded package re-run on its own" if fp is not None else "")),
        ("levy", "CO₂ cost avoided (year 1)", "€/yr",
         f"Only where the tariff does not already include it; see '{CP}'"),
        ("annual", "Annual savings (year 1)", "€/yr", "Energy savings + CO₂ cost avoided"),
        ("payback", "Simple payback on net capex", "years", "Net capex ÷ annual savings (year 1)"),
        ("npv", "NPV over measure lives", "€",
         f"At {port.discount_rate * 100:g}%, after maintenance, incl. CO₂ cost; see '{FR}'"),
        ("s1", "Annual emissions reduction — Scope 1", "tCO₂e/yr", "On-site combustion (gas, oil, LPG, pellets)"),
        ("s2", "Annual emissions reduction — Scope 2", "tCO₂e/yr",
         "Grid electricity (UBA location-based factor) and district heat; excludes RE procurement"),
        ("co2", "Annual emissions reduction — Scope 1 + 2", "tCO₂e/yr", "Scope 1 + Scope 2"),
        ("gap", "Remaining planning-target gap", "tCO₂e/yr",
         "Sum of per-scope shortfalls; a surplus in one scope does not offset the other"),
        ("share", "Share of planning target delivered", "%", "Each scope counted up to its own target"),
    ]
    if fp is not None:
        lines.append(("headroom", "Budget headroom", "€", "Gross budget − funded gross capex"))
    fmt = {"n": "0", "imports": "#,##0.000", "base": "#,##0.0", "tgt": "#,##0.0", "gross": EUR, "inc": EUR,
           "net": EUR, "energy": EUR, "levy": EUR, "annual": EUR, "payback": "0.0", "npv": EUR, "s1": "#,##0.0", "s2": "#,##0.0", "co2": "#,##0.0", "gap": "#,##0.0",
           "share": "0%", "headroom": EUR}
    gap_row = None
    for key, label, unit, basis in lines:
        bold = key in ("gross", "co2", "gap")
        es.cell(r, 1, label).font = Font(size=10, bold=bold)
        es.cell(r, 1).alignment = Alignment(wrap_text=True, vertical="top")
        es.cell(r, 2, unit).font = Font(size=10)
        es.cell(r, 2).alignment = Alignment(vertical="top")
        e = es.cell(r, 5, basis)
        e.font = Font(size=9, italic=True)
        e.alignment = Alignment(wrap_text=True, vertical="top")
        es.row_dimensions[r].height = max(text_height(basis, W["E"], 9), text_height(label, W["A"], 10))
        for col, src in ((3, c), (4, full)):
            v = src.get(key, "—")
            cell = es.cell(r, col, "—" if v is None else v)
            cell.font = Font(size=10, bold=bold)
            cell.alignment = Alignment(horizontal="right", vertical="top", wrap_text=key == "id")
            if key in fmt and isinstance(v, (int, float)):
                cell.number_format = fmt[key]
        if key == "gap":
            gap_row = r
        r += 1
    if fp is not None and fp.target_gap_t > 0 and gap_row:
        _highlight(es.cell(gap_row, 3))
    r += 1
    es.cell(r, 1, "What to do next — specific to this case, written at export "
                  "(re-run the app after changing inputs)").font = Font(bold=True, size=12)
    es.merge_cells(start_row=r, start_column=1, end_row=r, end_column=5)
    r += 1
    recs = fp.funded_measures if fp is not None else (p1.ecms if p1 else [])
    steps = next_steps(
        rm, fp, _eur,
        incentive_verify=lambda inc: (f"BEG/iSFP grant approval for the {_eur(inc)} estimated — apply (BAFA/KfW) "
                                      "before any contract is signed, supervised by a listed Energieeffizienz-Experte"),
        audit="an energy audit (DIN EN 16247) or metered data",
        extra_verify=_de_extra_verify(rm, recs))
    for k, s in enumerate(steps, start=1):
        merged(r, f"{k}. {s}")
        r += 1
    r += 1
    es.cell(r, 1, "How to read this workbook").font = Font(bold=True, size=12)
    r += 1
    for txt in (
        "Figures on this page are results saved at export from the app run — the same model as the executive "
        "memo — and do not recalculate. The live formulas are on 'Targets & Totals', the phase sheets, "
        "'Cash Flows' and 'Funded Package'.",
        "Recalculates in Excel (detail sheets only): tariffs, emission factors, CO₂ price path, discount rate and the "
        "planning-target % (Assumptions & Methodology); CO₂ cost on/off, tariff status and internal price (Carbon Pricing); consumption (Building Profiles); installed costs, BEG rates and lives "
        "(phase sheets and Funded Package).",
        "Needs a fresh app run: which measures are selected or funded, savings after interactions, phases and "
        "implementation years, the budget allocation, the MAC ranking, the handoff to RE Procurement and every "
        "figure on this page, including capex, savings, payback and NPV.",
    ):
        merged(r, txt, 9, italic=True)
        r += 1
    es.sheet_view.showGridLines = False
    page_setup(es, landscape=False, fit_height=1, area=f"A1:E{r}", center=True,
               margins=(0.45, 0.45, 0.5, 0.55), paper=A4)


def generate_german_workbook(roadmap: DecarbRoadmap, output_path: str) -> str:
    from src.output.excel_workbook import _apply_brand, _highlight, _write_header_row

    rm, port = roadmap, roadmap.portfolio
    ld = rm.locale_details
    wb = Workbook()
    wb.remove(wb.active)

    # Sheets in reading order (Assumptions filled first: other sheets reference its names)
    ws_es = wb.create_sheet(ES)                 # one-page decision summary (written last)
    fp = getattr(rm, "funded_package", None)
    ws_fp = wb.create_sheet(FP) if fp is not None else None
    ws_tt = wb.create_sheet(TT)
    ws_bp = wb.create_sheet("Building Profiles")
    ws_ph = {n: wb.create_sheet(t) for n, t in PHASE_TABS.items()}
    ws_cf = wb.create_sheet(CF)
    ws_mac = wb.create_sheet("MAC Curve Data")
    ws_tr = wb.create_sheet("Emissions Trajectory")
    ws_fs = wb.create_sheet("Financial Summary")
    ws_fr = wb.create_sheet(FR)
    ws_cp = wb.create_sheet(CP)
    ws_sq = wb.create_sheet("Sequencing Notes")
    ws_as = wb.create_sheet(ASSUMP)

    # ── Assumptions: reference table ───────────────────────────────────
    from src.output.xlsx_support import SavedValues
    sv = SavedValues()
    rg = write_carbon_sheet(ws_cp, rm, sv)
    ws_as["A1"] = "Assumptions & Methodology"
    ws_as["A1"].font = Font(bold=True, size=13)
    ws_as["A2"] = ("Reference table — values in shaded cells are inputs. Every formula in the "
                   "workbook references these cells: change a value to see its effect.")
    params = [
        ("EF_ELEC", "Grid emission factor", EF_KG_PER_KWH["electricity"], "kg CO₂/kWh", "UBA — German grid mix 2024"),
        ("EF_GAS", "Natural gas emission factor", EF_KG_PER_KWH["natural_gas"], "kg CO₂/kWh (billed, Hs)", EF_GAS_SOURCE),
        ("EF_OIL", "Heating oil emission factor", EF_KG_PER_KWH["heating_oil"], "kg CO₂/kWh", "UBA (Heizöl EL)"),
        ("EF_LPG", "LPG emission factor", EF_KG_PER_KWH["lpg"], "kg CO₂/kWh", "UBA"),
        ("EF_PELLETS", "Wood pellet emission factor", EF_KG_PER_KWH["wood_pellets"], "kg CO₂/kWh", "UBA"),
        ("CO2_BASE", f"CO₂ price in {CO2_PRICE_BASE_YEAR} (BEHG)", CO2_PRICE_BASE_EUR_PER_T, "€/t", CO2_PRICE_SOURCE),
        ("CO2_BASE_YEAR", "Last year set by law (BEHG)", CO2_PRICE_BASE_YEAR, "year", "BEHG §10(2)"),
        ("CO2_ESC", "CO₂ price rise after that year", port.co2_price_escalation_eur, "€/t per year", "Planning assumption (EU ETS 2 price not known)"),
        ("CO2_CAP", "CO₂ price cap", CO2_PRICE_CAP_EUR_PER_T, "€/t", "Planning assumption"),
        ("DISCOUNT_RATE", "Discount rate", port.discount_rate, "", "Portfolio input (Veridis default 6%)"),
        ("ISFP_BONUS", "BEG iSFP bonus", ISFP_BONUS_PCT / 100, "", "BEG EM — iSFP bonus (+5 percentage points)"),
        ("BEG_MAX", "BEG maximum combined rate", BEG_MAX_RATE / 100, "", "BEG EM — subsidy cap"),
        ("FEED_IN", "EEG feed-in tariff (exported PV)", EEG_FEED_IN_EUR_PER_KWH, "€/kWh", "Veridis assumption (~7 ct, partial feed-in >10 kWp)"),
        ("BASE_YEAR", "Base year", port.base_year, "year", "Portfolio input"),
        ("TARGET_YEAR", "Target year", port.target_year, "year", "Portfolio input"),
        ("TARGET_PCT", "Reduction target (per scope)", port.target_reduction_pct / 100, "", "Portfolio input"),
        ("SCOP_LT", "Heat pump SCOP (≤55 °C flow)", HEAT_PUMP_SCOP_LOW_TEMP, "", "Veridis assumption (VDI 4650 order of magnitude) — informational*"),
        ("SCOP_HT", "Heat pump SCOP (>55 °C flow)", HEAT_PUMP_SCOP_HIGH_TEMP, "", "Veridis assumption — informational*"),
        ("BOILER_EFF", "Existing boiler efficiency", BOILER_EFFICIENCY, "", "Veridis assumption — informational*"),
        ("ISFP_MIN", "iSFP bonus minimum investment", ISFP_MIN_INVESTMENT_EUR, "€",
         "BEG EM from 21 Jul 2026 (BAFA): bonus only on eligible cost above €30,000 (single unit)"),
    ]
    _write_header_row(ws_as, 4, ["Parameter", "Value", "Unit", "Source", "Name"])
    pct_names = {"DISCOUNT_RATE", "ISFP_BONUS", "BEG_MAX", "TARGET_PCT"}
    for i, (nm, label, val, unit, src) in enumerate(params, start=5):
        ws_as.cell(i, 1, label)
        cell = ws_as.cell(i, 2, val)
        _input(cell, PCT if nm in pct_names else ("0.000" if isinstance(val, float) and val < 1 else None))
        ws_as.cell(i, 3, unit)
        ws_as.cell(i, 4, src)
        ws_as.cell(i, 5, nm)
        _name(wb, nm, ASSUMP, f"$B${i}")
    r = 5 + len(params)
    ws_as.cell(r, 1, "* Informational: energy savings per fuel are model outputs (they already reflect "
                     "these values); changing them does not recompute the kWh columns.").font = Font(italic=True)
    r += 2

    # ── Assumptions: per-building rates ────────────────────────────────
    ws_as.cell(r, 1, "Building rates & inputs (€/kWh as entered; CO₂ status on 'Carbon Pricing')").font = Font(bold=True, size=11)
    r += 1
    rate_hdr = ["Building", "Electricity €/kWh", "Gas €/kWh", "Oil €/kWh", "LPG €/kWh",
                "Pellets €/kWh", "District heat €/kWh", "District heat factor kg CO₂/kWh",
                "Has iSFP", "Heating carrier"]
    site_hdr = ["Building", "Electricity kg CO₂/kWh", "Gas kg CO₂/kWh", "Oil kg CO₂/kWh", "LPG kg CO₂/kWh",
                "Pellets kg CO₂/kWh", "PV export €/kWh", "Site CO₂ price €/t (non-DE)", "Country",
                "Tariff & factor basis"]
    _write_header_row(ws_as, r, rate_hdr)
    hdr_rows = [r]
    first = r + 1
    nbld = len(port.buildings)
    s_title = first + nbld + 1                 # second block: emission factors and site inputs
    ws_as.cell(s_title, 1, "Building emission factors & site inputs").font = Font(bold=True, size=11)
    _write_header_row(ws_as, s_title + 1, site_hdr)
    hdr_rows.append(s_title + 1)
    first2 = s_title + 2
    from src.de.normalization import MissingLocalInput, emission_factor

    def _opt(fn, *a):
        try:
            return fn(*a)
        except MissingLocalInput:
            return None             # not supplied (blank) — no German default for this site
    for j, b in enumerate(port.buildings):
        rr = first + j
        de_site = b.is_germany
        ws_as.cell(rr, 1, b.name)
        vals = [_opt(carrier_price, c, b) for c in ("electricity", "natural_gas", "heating_oil", "lpg",
                                                    "wood_pellets", "district_heating")]
        vals.append(b.district_heating_ef if de_site
                    else _opt(emission_factor, "district_heating", b))
        for k, v in enumerate(vals, start=2):
            _input(ws_as.cell(rr, k, v), "0.000")
        _input(ws_as.cell(rr, 9, "Yes" if (b.has_isfp and de_site) else "No"))
        ws_as.cell(rr, 10, b.heating_carrier)
        if de_site:   # German rows follow the national parameters above
            site = ["=EF_ELEC", "=EF_GAS", "=EF_OIL", "=EF_LPG", "=EF_PELLETS", "=FEED_IN", None]
            basis = "Germany — built-in national values (see parameters above)"
        else:
            li = b.local_inputs
            site = [_opt(emission_factor, c, b) for c in ("electricity", "natural_gas", "heating_oil",
                                                          "lpg", "wood_pellets")]
            site += [li.export_value() or 0.0, li.carbon_price_value() or 0.0]
            basis = ("Site-supplied (sources: 'Coverage & Location' sheet)"
                     + (f"; {li.fx_note}" if li.fx_note else ""))
        r2 = first2 + j
        ws_as.cell(r2, 1, b.name)
        for k, v in enumerate(site, start=2):
            _input(ws_as.cell(r2, k, v), "0.000")
        ws_as.cell(r2, 9, b.country or "DE")
        ws_as.cell(r2, 10, basis).alignment = Alignment(wrap_text=True, vertical="top")
        ws_as.row_dimensions[r2].height = text_height(basis, 16)
    last = first + nbld - 1
    last2 = first2 + nbld - 1
    for col, nm in zip("ABCDEFGHIJ", ["BLD_NAMES", "BLD_ELEC_RATE", "BLD_GAS_RATE", "BLD_OIL_RATE",
                                      "BLD_LPG_RATE", "BLD_PELLET_RATE", "BLD_DH_RATE", "BLD_DH_EF",
                                      "BLD_ISFP", "BLD_CARRIER"]):
        _name(wb, nm, ASSUMP, f"${col}${first}:${col}${last}")
    for col, nm in zip("BCDEFGH", ["BLD_EF_ELEC", "BLD_EF_GAS", "BLD_EF_OIL", "BLD_EF_LPG", "BLD_EF_PELLETS",
                                   "BLD_FEED_IN", "BLD_CO2_FLAT"]):
        _name(wb, nm, ASSUMP, f"${col}${first2}:${col}${last2}")
    for hr in hdr_rows:
        ws_as.row_dimensions[hr].height = 45
        for cell in ws_as[hr]:
            cell.alignment = Alignment(wrap_text=True, vertical="bottom", horizontal="center")
    r = last2 + 3

    # ── Assumptions: methodology + measure assumptions ─────────────────
    ws_as.cell(r, 1, "Methodology").font = Font(bold=True, size=11)
    r += 1
    method = list(METHODOLOGY_REFERENCES) + [
        ("Cash flows", "Year-by-year per measure (Cash Flows sheet): energy € + PV export + CO₂ cost "
                       "at each calendar year's price (where not already in the tariff) − maintenance. NPV and IRR over useful life; "
                       "payback on cumulative flows (up to 50 years)."),
        ("MAC", "(Net cost − present value of lifetime savings) / lifetime CO₂ = −NPV / lifetime CO₂"),
        ("Savings methodology", "Measures stacked sequentially — Phase 1, 2, 3, cheapest MAC first within "
                                "a phase (prerequisites first) — each saving only the energy left in its "
                                "end use and fuel; heating-controls overlap capped at 30%; building "
                                "automation acts on heating, lighting and ventilation."),
        ("Target used", target_basis(rm)["summary"]),
        ("SBTi reference (informational)",
         "Not applied to the analysis. V1.3.1 (Near-Term Criteria V5.3.1, April 2026): 1.5°C-aligned "
         "Scope 1+2, combined target permitted if each scope meets it (C20); ACA reference 4.2%/yr. "
         "V2.0 (transition guide, June 2026): opens 1 Feb 2027, mandatory 1 Feb 2028; separate Scope 1 "
         "and Scope 2 targets; 5-year targets from the most recent base year; no annual rate stated."),
        ("SBTi company category", port.sbti_category.value),
    ]
    for k, v in method:
        ws_as.cell(r, 1, k).font = Font(bold=True)
        ws_as.cell(r, 1).alignment = Alignment(wrap_text=True, vertical="top")
        ws_as.cell(r, 2, v).alignment = Alignment(wrap_text=True, vertical="top")
        ws_as.merge_cells(start_row=r, start_column=2, end_row=r, end_column=6)
        ws_as.row_dimensions[r].height = max(text_height(v, 106), text_height(k, 34))
        r += 1
    r += 1
    ws_as.cell(r, 1, "Measure-level assumptions (not specified in the locale spec)").font = Font(bold=True, size=11)
    r += 1
    seen = set()
    for e in rm.all_ecms:
        if e.ecm.ecm_id in seen:
            continue
        seen.add(e.ecm.ecm_id)
        for a in getattr(e.ecm, "assumptions", []):
            ws_as.cell(r, 1, f"{e.ecm.ecm_id[7:]} {e.ecm.name}").alignment = Alignment(wrap_text=True, vertical="top")
            ws_as.cell(r, 2, a).alignment = Alignment(wrap_text=True, vertical="top")
            ws_as.merge_cells(start_row=r, start_column=2, end_row=r, end_column=6)
            ws_as.row_dimensions[r].height = max(text_height(a, 106), text_height(ws_as.cell(r, 1).value, 34))
            r += 1
    for col, w in zip("ABCDEFGHIJ", [34, 14, 12, 52, 14, 14, 14, 16, 10, 16]):
        ws_as.column_dimensions[col].width = w
    ws_as["A2"].alignment = Alignment(wrap_text=True, vertical="top")
    ws_as.merge_cells("A2:F2")
    ws_as.row_dimensions[2].height = text_height(ws_as["A2"].value, 140)
    ws_as.row_dimensions[4].height = 30
    for cell in ws_as[4]:
        cell.alignment = Alignment(wrap_text=True, vertical="top")
    for rr in range(5, 5 + len(params)):
        ws_as.cell(rr, 4).alignment = Alignment(wrap_text=True, vertical="top")
    page_setup(ws_as, landscape=True, fit_width=1, area=f"A1:J{r}", paper=A4)

    # ── Phase sheets + Cash Flows ──────────────────────────────────────
    cf_hdr = (["Measure | Building", "Net cost", "Life", "Impl. year", "Energy € + export",
               "CO₂-levy t", "Maintenance €"]
              + [f"CF y{t}" for t in range(1, CF_YEARS + 1)] + ["t0 (−net)"]
              + [f"CF in life y{t}" for t in range(1, CF_YEARS + 1)]
              + [f"Cumulative y{t}" for t in range(1, CF_YEARS + 1)]
              + ["Payback (yrs)", "NPV", "IRR"])
    _write_header_row(ws_cf, 1, cf_hdr)
    ws_cf.freeze_panes = "B2"
    cf_row = 2
    locs: dict[int, tuple[str, int]] = {}          # id(applied) → (phase sheet, row)
    for n, ws in ws_ph.items():
        _write_header_row(ws, 1, [h for _, h, _, _ in COLS])
        ws.freeze_panes = "C2"
        ecms = sorted(next((p.ecms for p in rm.phases if p.phase_number == n), []),
                      key=lambda e: (e.implementation_year, e.ecm.sequence_priority))
        for i, e in enumerate(ecms):
            r = 2 + i
            d = e.energy_delta_kwh
            vals = {
                "id": e.ecm.ecm_id, "name": e.ecm.name, "name_de": e.ecm.name_de,
                "bld": e.building.name, "scope": e.ecm.scope_label,
                "year": e.implementation_year, "phase": e.recommended_phase,
                "gas": d.get("natural_gas", 0), "oil": d.get("heating_oil", 0),
                "lpg": d.get("lpg", 0), "pel": d.get("wood_pellets", 0),
                "ele": d.get("electricity", 0), "dh": d.get("district_heating", 0),
                "exp": e.pv_export_kwh, "cost": e.installed_cost, "ref": e.cost_reference,
                "beg_cat": e.ecm.beg_category, "beg_rate": e.beg_rate_pct / 100,
                "beg_share": e.ecm.beg_funded_share,
                "isfp_flag": "Yes" if e.ecm.isfp_bonus else "No",
                "maint_pct": e.maintenance_pct, "life": e.ecm.useful_life_years,
                "prereq": ", ".join(p[7:] for p in e.ecm.prerequisites),
                "geg": e.ecm.geg_reference,
            }
            de_site = e.building.is_germany
            if not de_site:      # German grants and citations do not apply
                vals.update(beg_cat="Funding not assessed", beg_rate=0, beg_share=0,
                            isfp_flag="No", geg="Local regulatory checks not assessed",
                            name_de="")
            added = rg.rng(rg.added[e.building.name])
            formulas = _phase_row_formulas_site(r, cf_row, de_site, added)
            for j, (key, _h, _w, kind) in enumerate(COLS, start=1):
                cell = ws.cell(r, j, formulas[key] if kind == "f" else vals.get(key, ""))
                if kind == "in" and key not in ("year", "phase"):
                    _input(cell)
                fmt = {"cost": EUR, "beg": EUR, "isfp": EUR, "net": EUR, "maint": EUR,
                       "energy_eur": EUR, "levy_eur": EUR, "annual": EUR, "npv": EUR, "mac": EUR,
                       "s1": T2, "s2": T2, "co2": T2, "levy_t": T2, "beg_rate": PCT,
                       "beg_share": PCT, "maint_pct": PCT, "irr": PCT, "payback": "0.0"}.get(key)
                if key in ("gas", "oil", "lpg", "pel", "ele", "dh", "exp", "final"):
                    fmt = KWH
                if fmt:
                    cell.number_format = fmt

            locs[id(e)] = (PHASE_TABS[n], r)

            # Cash Flows row
            src = lambda k: f"={_q(PHASE_TABS[n])}!{C[k]}{r}"
            ws_cf.cell(cf_row, 1, f"{e.ecm.ecm_id[7:]} | {e.building.name}")
            for k, colkey in (("net", "net"), ("life", "life"), ("year", "year"),
                              ("energy", "energy_eur"), ("levy_t", "levy_t"), ("maint", "maint")):
                ws_cf[f"{CF_COL[k]}{cf_row}"] = src(colkey)
            yr = f"${CF_COL['year']}{cf_row}"
            for t, col in enumerate(CF_FLOW, start=1):
                price = rg.at(added, f"{yr}+{t - 1}")
                ws_cf[f"{col}{cf_row}"] = (f"=${CF_COL['energy']}{cf_row}+${CF_COL['levy_t']}{cf_row}*"
                                           f"{price}-${CF_COL['maint']}{cf_row}")
            ws_cf[f"{CF_COL['t0']}{cf_row}"] = f"=-${CF_COL['net']}{cf_row}"
            for t, (col, src_col) in enumerate(zip(CF_LIFE, CF_FLOW), start=1):
                ws_cf[f"{col}{cf_row}"] = f"=IF({t}<=${CF_COL['life']}{cf_row},{src_col}{cf_row},0)"
            for t, (col, src_col) in enumerate(zip(CF_CUM, CF_FLOW), start=1):
                prev = f"{CF_CUM[t - 2]}{cf_row}+" if t > 1 else ""
                ws_cf[f"{col}{cf_row}"] = f"={prev}{src_col}{cf_row}"
            net = f"${CF_COL['net']}{cf_row}"
            cum = f"{CF_CUM[0]}{cf_row}:{CF_CUM[-1]}{cf_row}"
            flows = f"{CF_FLOW[0]}{cf_row}:{CF_FLOW[-1]}{cf_row}"
            k = f'COUNTIF({cum},"<"&{net})'
            ws_cf[f"{CF_COL['payback']}{cf_row}"] = (
                f"=IF({net}<=0,0,IF({k}>={CF_YEARS},\">50\","
                f"{k}+({net}-IF({k}=0,0,INDEX({cum},{k})))/INDEX({flows},{k}+1)))")
            life_rng = f"{CF_LIFE[0]}{cf_row}:{CF_LIFE[-1]}{cf_row}"
            ws_cf[f"{CF_COL['npv']}{cf_row}"] = f"=NPV(DISCOUNT_RATE,{life_rng})-{net}"
            ws_cf[f"{CF_COL['irr']}{cf_row}"] = (
                f"=IF(OR({net}<=0,SUM({life_rng})<={net}),\"n/a\","
                f"IFERROR(IRR({CF_COL['t0']}{cf_row}:{CF_LIFE[-1]}{cf_row}),\"n/a\"))")
            for col in (CF_COL["payback"],):
                ws_cf[f"{col}{cf_row}"].number_format = "0.0"
            ws_cf[f"{CF_COL['npv']}{cf_row}"].number_format = EUR
            ws_cf[f"{CF_COL['irr']}{cf_row}"].number_format = PCT
            cf_row += 1
        for j, (_k, _h, w, _kind) in enumerate(COLS, start=1):
            ws.column_dimensions[L(j)].width = w
        ws.column_dimensions[C["brow"]].hidden = True
        wrap_keys = {"name", "name_de", "geg", "prereq", "ref", "bld", "beg_cat"}
        for rr in range(2, 2 + len(ecms)):
            for key, *_r in COLS:
                ws[f"{C[key]}{rr}"].alignment = Alignment(wrap_text=key in wrap_keys, vertical="top")
        ws.row_dimensions[1].height = 45
        for cell in ws[1]:
            cell.alignment = Alignment(wrap_text=True, vertical="bottom", horizontal="center")
        page_setup(ws, landscape=True, fit_width=4, title_rows="1:1", title_cols="A:B",
                   area=f"A1:{C['geg']}{max(2, 1 + len(ecms))}", paper=A4)
    ws_cf.column_dimensions["A"].width = 30
    # Cash Flows: the within-life and cumulative helper blocks are grouped and hidden (not printed)
    ws_cf.column_dimensions.group(CF_LIFE[0], CF_CUM[-1], outline_level=1, hidden=True)
    for col in CF_FLOW + [CF_COL["t0"]]:
        ws_cf.column_dimensions[col].width = 9
    for k in ("net", "life", "year", "energy", "levy_t", "maint"):
        ws_cf.column_dimensions[CF_COL[k]].width = 11
    for row in ws_cf.iter_rows(min_row=2, max_row=max(2, cf_row - 1), min_col=2, max_col=ws_cf.max_column):
        for cell in row:
            if cell.number_format == "General":
                cell.number_format = "0" if cell.column_letter in (CF_COL["life"], CF_COL["year"]) else (
                    "0.00" if cell.column_letter == CF_COL["levy_t"] else '#,##0;-#,##0')
    ws_cf.row_dimensions[1].height = 30
    for cell in ws_cf[1]:
        cell.alignment = Alignment(wrap_text=True, vertical="bottom", horizontal="center")
    page_setup(ws_cf, landscape=True, fit_width=4, title_rows="1:1", title_cols="A:A",
               area=f"A1:{CF_COL['irr']}{max(2, cf_row - 1)}", paper=A4)

    def phase_sum(col_key: str, n: int | None = None) -> str:
        tabs = [PHASE_TABS[n]] if n else PHASE_TABS.values()
        return "+".join(f"SUM({_q(t)}!{C[col_key]}2:{C[col_key]}{MAXR})" for t in tabs)

    def phase_sumifs(col_key: str, year_ref: str) -> str:
        return "+".join(f"SUMIFS({_q(t)}!{C[col_key]}2:{C[col_key]}{MAXR},"
                        f"{_q(t)}!{C['year']}2:{C['year']}{MAXR},\"<=\"&{year_ref})"
                        for t in PHASE_TABS.values())

    # ── Building Profiles (baseline formulas) ──────────────────────────
    bp_hdr = ["Building", "Type", "PLZ", "DIN Zone", "Area (m²)", "Year Built", "Heating System",
              "Heating carrier", "Electricity (kWh)", "Heating fuel (kWh)", "Final kWh/(m²·a)",
              "Climate-adj. Final", "Primary kWh/(m²·a)", "GEG Ref. Primary", "Benchmark band (modelled)",
              "Band after (with PV credit)", "Band after (without PV credit)", "Scope 1 (t)",
              "Scope 2 (t)", "CO₂ cost added (€, base year)", "Annual cost (€)"]
    _write_header_row(ws_bp, 1, bp_hdr)
    bd_by = {d["building"]: d for d in ld["buildings"]}
    for i, (b, n) in enumerate(zip(port.buildings, rm.normalized_buildings), start=2):
        d = bd_by[b.name]
        row = [b.name, BUILDING_TYPE_DE.get(b.building_type, b.building_type.value), b.plz,
               n.din_zone, round(b.area_m2), b.year_built, b.heating_system.value,
               b.heating_carrier, round(b.electricity_kwh), round(n.heating_fuel_kwh)]
        for j, v in enumerate(row, start=1):
            c = ws_bp.cell(i, j, v)
            if j in (9, 10):
                _input(c, KWH)
        ws_bp.cell(i, 11, f"=(I{i}+J{i})/E{i}").number_format = "0.0"
        rr = f"MATCH(A{i},BLD_NAMES,0)"
        if not b.is_germany:
            from src.country import BENCHMARKS_NOT_ASSESSED
            ws_bp.cell(i, 4, "n/a (not Germany)")
            for col in (12, 13, 14, 15, 16, 17):
                ws_bp.cell(i, col, BENCHMARKS_NOT_ASSESSED if col == 15 else "n/a")
            ws_bp.cell(i, 18, (f'=IF(H{i}="natural_gas",J{i}*INDEX(BLD_EF_GAS,{rr}),IF(H{i}="heating_oil",'
                               f'J{i}*INDEX(BLD_EF_OIL,{rr}),IF(H{i}="lpg",J{i}*INDEX(BLD_EF_LPG,{rr}),'
                               f'IF(H{i}="wood_pellets",J{i}*INDEX(BLD_EF_PELLETS,{rr}),0))))/1000')
                        ).number_format = T2
            ws_bp.cell(i, 19, (f'=(I{i}*INDEX(BLD_EF_ELEC,{rr})+IF(H{i}="district_heating",'
                               f'J{i}*INDEX(BLD_DH_EF,{rr}),0))/1000')).number_format = T2
            ws_bp.cell(i, 20, (f'=IF(H{i}="natural_gas",J{i}*INDEX(BLD_EF_GAS,{rr}),IF(H{i}="heating_oil",'
                               f'J{i}*INDEX(BLD_EF_OIL,{rr}),IF(H{i}="lpg",J{i}*INDEX(BLD_EF_LPG,{rr}),0)))'
                               f'/1000*{rg.at(rg.rng(rg.added[b.name]), "BASE_YEAR")}')).number_format = EUR
        else:
            ws_bp.cell(i, 12, n.climate_adjusted_final_eui_kwh_m2)
            ws_bp.cell(i, 13, n.primary_eui_kwh_m2)
            ws_bp.cell(i, 14, n.geg_reference_primary_kwh_m2 or "n/a")
            ws_bp.cell(i, 15, f"{n.epc_class} ({n.epc_rating})" + (" — benchmark only" if n.epc_benchmark_only else ""))
            ws_bp.cell(i, 16, d["epc_after"])
            ws_bp.cell(i, 17, d["epc_after_no_pv"])
            ws_bp.cell(i, 18, (f'=IF(H{i}="natural_gas",J{i}*EF_GAS,IF(H{i}="heating_oil",J{i}*EF_OIL,'
                               f'IF(H{i}="lpg",J{i}*EF_LPG,IF(H{i}="wood_pellets",J{i}*EF_PELLETS,0))))/1000')
                        ).number_format = T2
            ws_bp.cell(i, 19, (f'=(I{i}*EF_ELEC+IF(H{i}="district_heating",J{i}*INDEX(BLD_DH_EF,{rr}),0))/1000')
                        ).number_format = T2
            ws_bp.cell(i, 20, (f'=IF(H{i}="natural_gas",J{i}*EF_GAS,IF(H{i}="heating_oil",J{i}*EF_OIL,'
                               f'IF(H{i}="lpg",J{i}*EF_LPG,0)))/1000*{rg.at(rg.rng(rg.added[b.name]), "BASE_YEAR")}')
                        ).number_format = EUR
        fuel_rate = (f'IF(H{i}="natural_gas",INDEX(BLD_GAS_RATE,{rr}),IF(H{i}="heating_oil",'
                     f'INDEX(BLD_OIL_RATE,{rr}),IF(H{i}="lpg",INDEX(BLD_LPG_RATE,{rr}),'
                     f'IF(H{i}="wood_pellets",INDEX(BLD_PELLET_RATE,{rr}),'
                     f'IF(H{i}="district_heating",INDEX(BLD_DH_RATE,{rr}),0)))))')
        ws_bp.cell(i, 21, f"=I{i}*INDEX(BLD_ELEC_RATE,{rr})+J{i}*{fuel_rate}+T{i}").number_format = EUR
    nb = len(port.buildings) + 1
    for j, w in enumerate([24, 16, 8, 9, 10, 9, 34, 15, 15, 15, 12, 12, 14, 12, 26, 14, 16, 11, 11, 16, 14], start=1):
        ws_bp.column_dimensions[L(j)].width = w
    ws_bp.row_dimensions[1].height = 45
    for cell in ws_bp[1]:
        cell.alignment = Alignment(wrap_text=True, vertical="bottom", horizontal="center")
    for rr in range(2, nb + 1):
        for cc in range(1, 22):
            ws_bp.cell(rr, cc).alignment = Alignment(wrap_text=cc in (1, 7, 15, 16, 17), vertical="top")
    page_setup(ws_bp, landscape=True, fit_width=2, title_rows="1:1", title_cols="A:A",
               area=f"A1:U{nb}", paper=A4)

    # ── Targets & Totals (live formulas; the one-page summary is 'Executive Summary') ──
    es = ws_tt
    es.merge_cells("A1:F1")
    es["A1"] = f"Targets & Totals — {port.client_name} (live formulas, full technical roadmap)"
    es["A1"].font = Font(bold=True, size=14)
    es.merge_cells("A2:F2")
    es["A2"] = (f"{len(port.buildings)} building(s) | Base year: {port.base_year} | "
                f"Target year: {port.target_year} | Values are live formulas — inputs on "
                f"'{ASSUMP}' and the phase sheets")
    es["A2"].alignment = Alignment(wrap_text=True, vertical="top")
    es.row_dimensions[2].height = text_height(es["A2"].value, 120)
    es["A4"], es["A5"], es["A6"] = "Baseline CO₂ (tCO₂e/yr)", "  — Scope 1 (on-site combustion)", "  — Scope 2 (electricity + district heat)"
    es["B5"] = f"=SUM('Building Profiles'!R2:R{nb})"
    es["B6"] = f"=SUM('Building Profiles'!S2:S{nb})"
    es["B4"] = "=B5+B6"
    es["A7"], es["B7"] = "Target reduction (per scope)", "=TARGET_PCT"
    es["A8"], es["B8"] = "Achieved reduction (combined)", f"=MIN(1,({phase_sum('co2')})/B4)"
    for c in ("B4", "B5", "B6"):
        es[c].number_format = "#,##0.0"
    es["B7"].number_format = es["B8"].number_format = PCT
    _write_header_row(es, 10, ["Scope", "Baseline (t)", "Target reduction (t)", "Achieved (t)",
                               "Achieved %", "Gap (t)"])
    for r, (lab, base, col) in ((11, ("Scope 1 (on-site combustion)", "B5", "s1")),
                                (12, ("Scope 2 (electricity + district heat)", "B6", "s2"))):
        es[f"A{r}"], es[f"B{r}"] = lab, f"={base}"
        es[f"C{r}"] = f"=B{r}*TARGET_PCT"
        es[f"D{r}"] = f"=MIN({phase_sum(col)},B{r})"
        es[f"E{r}"] = f"=IF(B{r}>0,D{r}/B{r},0)"
        es[f"F{r}"] = f"=MAX(0,C{r}-D{r})"
        for c in "BCDF":
            es[f"{c}{r}"].number_format = "#,##0.0"
        es[f"E{r}"].number_format = PCT
    es["A13"] = "Target gap"
    es["B13"] = ('=IF(F11+F12>0,TEXT((F11+F12)/B4,"0.0%")&" ("&TEXT(F11+F12,"#,##0.0")&'
                 '" tCO₂e/yr) — implementation barriers and recommended actions below",'
                 '"No gap — Scope 1 and Scope 2 targets both achieved")')
    if rm.remaining_gap_tons > 0:
        _highlight(es["B13"])
    es["A15"] = "Target used"
    es["B15"] = target_basis(rm)["summary"]
    es["A14"] = "SBTi company category"
    es["B14"] = f"{port.sbti_category.value} — {sbti_required_targets(port.sbti_category)}"
    for rr in (13, 14, 15):
        es.merge_cells(f"B{rr}:F{rr}")
        es[f"B{rr}"].alignment = Alignment(wrap_text=True, vertical="top")
        es[f"A{rr}"].alignment = Alignment(vertical="top")
        shown = ("0.0% (0.0 tCO₂e/yr) — implementation barriers and recommended actions below" if rr == 13
                 else str(es[f"B{rr}"].value))
        es.row_dimensions[rr].height = text_height(shown, 80)

    es["A16"] = "Financial Overview"
    es["A16"].font = Font(bold=True, size=11)
    fin = [(GROSS_LABEL, f"={phase_sum('cost')}"),
           (INCENTIVE_LABEL + " (BEG + iSFP bonus)", f"={phase_sum('beg')}+{phase_sum('isfp')}"),
           (NET_LABEL if all(b.is_germany for b in port.buildings)
            else NET_LABEL + " (BEG at German sites only; funding not assessed elsewhere)",
            f"={phase_sum('net')}"),
           ("Annual € savings (yr 1, incl. CO₂ cost avoided)", f"={phase_sum('annual')}"),
           ("Portfolio NPV (sum of measures)", f"={phase_sum('npv')}"),
           ("Simple payback on net capex (yrs)", "=IF(B20>0,B19/B20,\">50\")")]
    for k, (lab, f) in enumerate(fin, start=17):
        es[f"A{k}"], es[f"B{k}"] = lab, f
        es[f"B{k}"].number_format = EUR if k < 22 else "0.0"

    _write_header_row(es, 24, ["Phase", "ECMs", GROSS_LABEL, INCENTIVE_LABEL, NET_LABEL, "Annual Savings",
                               "CO₂ Reduction (t)", "Payback (yrs, on net)"])
    for k, (n, tab) in enumerate(PHASE_TABS.items(), start=25):
        name = next((p.phase_name for p in rm.phases if p.phase_number == n), "")
        es[f"A{k}"] = f"Phase {n}: {name}"
        es[f"B{k}"] = f"=COUNTA({_q(tab)}!A2:A{MAXR})"
        es[f"C{k}"] = f"={phase_sum('cost', n)}"
        es[f"D{k}"] = f"=C{k}-E{k}"
        es[f"E{k}"] = f"={phase_sum('net', n)}"
        es[f"F{k}"] = f"={phase_sum('annual', n)}"
        es[f"G{k}"] = f"={phase_sum('co2', n)}"
        es[f"H{k}"] = f'=IF(F{k}>0,E{k}/F{k},">50")'
        for col in "CDEF":
            es[f"{col}{k}"].number_format = EUR
        es[f"G{k}"].number_format = "#,##0.0"
        es[f"H{k}"].number_format = "0.0"

    nr = 29
    es.cell(nr, 1, "SBTi reference — informational, not applied").font = Font(bold=True, size=11)
    cmp = rm.sbti_target_comparison
    for k, row in enumerate([
        ("Framework", "V1.3.1 (" + cmp["v1"]["status"] + ")", "V2.0 (" + cmp["v2"]["status"] + ")"),
        ("Reference by target year", f"{cmp['v1']['total_required_pct']:.0f}% (ACA 4.2%/yr, reference)",
         "Not computed — no annual rate stated"),
        ("Source", cmp["v1"]["source"], cmp["v2"]["source"]),
        ("Scope treatment", cmp["v1"]["scope_treatment"], cmp["v2"]["scope_treatment"]),
    ], start=nr + 1):
        for j, v in enumerate(row, start=1):
            es.cell(k, j, v).alignment = Alignment(wrap_text=True, vertical="top")
        es.merge_cells(start_row=k, start_column=3, end_row=k, end_column=6)
        es.row_dimensions[k].height = max(text_height(str(row[1]), 18), text_height(str(row[2]), 62))
    nr += 5
    if fp is not None:
        nr = _budget_scenario_block(es, fp, nr)

    def block(title: str, lines: list[str], height: int = 15):
        nonlocal nr
        es.cell(nr, 1, title).font = Font(bold=True, size=11)
        nr += 1
        for ln in lines:
            es.cell(nr, 1, ln).alignment = Alignment(wrap_text=True, vertical="top")
            es.merge_cells(start_row=nr, start_column=1, end_row=nr, end_column=6)
            es.row_dimensions[nr].height = max(height, text_height(ln, 120))
            nr += 1
        nr += 1

    if rm.remaining_gap_tons > 0:
        bl = rm.barriers_and_levers
        block("Gap Closure — Implementation Barriers & Levers",
              [f"Lever: {x}" for x in bl.get("levers_deployed", [])]
              + [f"Barrier: {x}" for x in bl.get("barriers", [])]
              + [f"Planned action: {x}" for x in bl.get("planned_actions", [])]
              + [f"Option: {x}" for x in rm.gap_closure_options], 30)
    if rm.neutralization_schedule:
        block("SBTi V2.0 Ongoing-Emissions Responsibility (Category A, informational)",
              [rm.neutralization_schedule["note"]], 45)
    block("SBTi V2.0 Transition Plan",
          ["This roadmap serves as the Scope 1 and Scope 2 building emissions component of your "
           "SBTi V2.0 transition plan. It should be integrated with your broader corporate "
           "transition plan covering Scope 3 and other emission sources."], 32)
    for d in ld["buildings"]:
        if d.get("workflow") == "eu_screening":
            nr = _screening_site_summary(es, nr, d)
            continue
        wp = d["waermeplan"]
        gen = next((e for e in rm.all_ecms if e.building.name == d["building"]
                    and e.ecm.ecm_id == d["heat_generator"]), None)
        es.cell(nr, 1, f"Germany — Regulatory Summary ({d['building']})").font = Font(bold=True, size=11)
        nr += 1
        for lab, val in [
            ("Energy benchmark (modelled)", d["meps"].benchmark),
            ("Benchmark band after measures (with on-site PV credit)",
             f"{d['epc_after']} — {d['primary_eui_after']:,.0f} kWh/(m²·a) primary"),
            ("Benchmark band after measures (without PV credit)",
             f"{d['epc_after_no_pv']} — {d['primary_eui_after_no_pv']:,.0f} kWh/(m²·a) primary · envelope "
             "and systems alone; use for financing and due diligence"
             + (" (existing PV self-use estimated and added back)" if d.get("existing_pv_estimated") else "")),
            ("EPBD MEPS", d["meps"].headline),
            *([("EPBD MEPS finding", d["meps"].finding)] if d["meps"].finding else []),
            *[(f"EPBD MEPS — verify ({i})", v) for i, v in enumerate(d["meps"].verify, 1)],
            *[(f"Heat planning — {f.question}",
               f"{f.state.upper()} — {f.detail} {'Evidence' if f.verified else 'Verify at'}: {f.source}")
              for f in (d["heat_planning"][k] for k in ("plan", "designation", "connection"))],
            ("Heating pathway modelled", d["heat_planning"]["pathway_basis"]),
            ("Heating measure", f"{gen.ecm.ecm_id[7:]} {gen.ecm.name} ({gen.implementation_year})" if gen else "none"),
        ]:
            es.cell(nr, 1, lab).font = Font(bold=True)
            es.cell(nr, 2, val).alignment = Alignment(wrap_text=True)
            es.merge_cells(start_row=nr, start_column=2, end_row=nr, end_column=6)
            if (lab == "EPBD MEPS finding" and d["meps"].status == "above threshold") or \
                    (lab == "Heating pathway modelled" and lab and "SCENARIO" in str(val)):
                _highlight(es.cell(nr, 2))
            es.cell(nr, 1).alignment = Alignment(wrap_text=True, vertical="top")
            es.cell(nr, 2).alignment = Alignment(wrap_text=True, vertical="top")
            es.row_dimensions[nr].height = max(text_height(str(val), 80), text_height(lab, 40))
            nr += 1
        es.cell(nr, 1, "Heating law path (GModG, formerly GEG)").font = Font(bold=True)
        nr += 1
        for s in d["heating_law_path"]:
            es.cell(nr, 1, f"{s['year'] or '—'} · {s['ref']}")
            es.cell(nr, 2, s["text"]).alignment = Alignment(wrap_text=True, vertical="top")
            es.cell(nr, 1).alignment = Alignment(vertical="top")
            es.merge_cells(start_row=nr, start_column=2, end_row=nr, end_column=6)
            es.row_dimensions[nr].height = text_height(s["text"], 80)
            nr += 1
        nr += 1
    for col, w in zip("ABCDEFGH", [40, 18, 18, 16, 16, 14, 14, 12]):
        es.column_dimensions[col].width = w
    for cell in es[10] + es[24]:
        cell.alignment = Alignment(wrap_text=True, vertical="bottom", horizontal="center")
    es.row_dimensions[10].height, es.row_dimensions[24].height = 30, 45
    page_setup(es, landscape=False, area=f"A1:H{nr}", paper=A4)

    # ── Emissions Trajectory (formulas) ────────────────────────────────
    tr = ws_tr
    tr_hdr = ["Year", "Scope 1 (t)", "Scope 2 (t)", "Projected emissions — full technical roadmap",
              f"Baseline ({port.base_year})",
              f"Planning target path (linear to −{port.target_reduction_pct:.0f}% by {port.target_year})", "SBTi ACA reference (4.2%/yr, informational)", "Reduction %",
              "Annual energy cost (€)", "Cumulative gross installed capex (€)",
              "Reduction installed that year — roadmap (tCO₂e/yr)"]
    _write_header_row(tr, 1, tr_hdr)
    years = list(range(port.base_year, port.target_year + 1))
    bp_cost = f"SUM('Building Profiles'!U2:U{nb})"
    for i, y in enumerate(years, start=2):
        tr[f"A{i}"] = y
        tr[f"B{i}"] = f"=MAX(0,'Targets & Totals'!$B$5-({phase_sumifs('s1', f'A{i}')}))"
        tr[f"C{i}"] = f"=MAX(0,'Targets & Totals'!$B$6-({phase_sumifs('s2', f'A{i}')}))"
        tr[f"D{i}"] = f"=B{i}+C{i}"
        tr[f"E{i}"] = "='Targets & Totals'!$B$4"
        tr[f"F{i}"] = (f"='Targets & Totals'!$B$4*(1-TARGET_PCT*(A{i}-BASE_YEAR)/"
                       f"(TARGET_YEAR-BASE_YEAR))")
        tr[f"G{i}"] = f"='Targets & Totals'!$B$4*MAX(0,1-0.042*(A{i}-BASE_YEAR))"
        tr[f"H{i}"] = f"=1-D{i}/'Targets & Totals'!$B$4"
        tr[f"I{i}"] = f"=MAX(0,{bp_cost}-({phase_sumifs('annual', f'A{i}')}))"
        tr[f"J{i}"] = f"={phase_sumifs('cost', f'A{i}')}"
        tr[f"K{i}"] = 0 if i == 2 else f"=MAX(0,D{i - 1}-D{i})"
        tr[f"K{i}"].number_format = "#,##0.0"
        for c in "BCDEFG":
            tr[f"{c}{i}"].number_format = "#,##0.0"
        tr[f"H{i}"].number_format = PCT
        tr[f"I{i}"].number_format = tr[f"J{i}"].number_format = EUR
    for col, w in zip("ABCDEFGHIJK", [8, 12, 12, 18, 12, 16, 18, 11, 18, 20, 20]):
        tr.column_dimensions[col].width = w
    tr.row_dimensions[1].height = 48
    last_tr = 1 + len(years)
    tr_note = last_tr + 2
    tr.cell(tr_note, 1, "Model output: measure years and savings after interactions come from the app run; the "
                        "trajectory recalculates from inputs, but measure years and selection change only with "
                        "a fresh app run. Column K (shown as columns on the chart) is the reduction installed "
                        "in each implementation year.").font = Font(italic=True, size=9)
    tr.cell(tr_note, 1).alignment = Alignment(wrap_text=True, vertical="top")
    tr.merge_cells(start_row=tr_note, start_column=1, end_row=tr_note, end_column=11)
    tr.row_dimensions[tr_note].height = text_height(tr.cell(tr_note, 1).value, 160, 9)
    page_setup(tr, landscape=True, title_rows="1:1", area=f"A1:K{tr_note}", paper=A4)

    # ── MAC Curve Data (references) ────────────────────────────────────
    funded_keys = ({(a.building.name, a.ecm.ecm_id) for a in fp.funded_measures} if fp is not None else set())
    if fp is not None:
        grp_a, grp_b = "In funded package", "Not funded"
        ser_a = f"In the €{fp.budget_gross:,.0f} funded package ({fp.budget_period})"
        ser_b = "Not funded — later phases / deferred"
    else:
        grp_a, grp_b = "Phase 1 (proposed)", "Phases 2–3"
        ser_a = "Phase 1 — proposed first phase (no budget entered)"
        ser_b = "Phases 2–3"
    _write_header_row(ws_mac, 1, ["Rank", "Measure", "Building", "MAC (€/tCO₂e)", "CO₂ savings (t/yr)",
                                  "Cumulative abatement (tCO₂e/yr, right axis)", "Phase", GROSS_LABEL,
                                  "Chart label", "Package", ser_a, ser_b])
    multi = len(port.buildings) > 1
    order = sorted((e for e in rm.all_ecms if e.annual_co2_savings_tons > 0), key=lambda e: e.mac)
    for i, e in enumerate(order, start=2):
        tab, r = locs[id(e)]
        ref = lambda k: f"={_q(tab)}!{C[k]}{r}"
        ws_mac[f"A{i}"] = i - 1
        ws_mac[f"B{i}"] = f"{e.ecm.ecm_id[7:]} {e.ecm.name}"
        ws_mac[f"C{i}"] = e.building.name
        ws_mac[f"D{i}"] = ref("mac")
        ws_mac[f"E{i}"] = ref("co2")
        ws_mac[f"F{i}"] = f"=E{i}" if i == 2 else f"=F{i - 1}+E{i}"
        ws_mac[f"G{i}"] = ref("phase")
        ws_mac[f"H{i}"] = ref("cost")
        ws_mac[f"I{i}"] = short_label(f"{i - 1}. {e.ecm.name}" + (f" · {e.building.name}" if multi else ""), 34)
        in_a = ((e.building.name, e.ecm.ecm_id) in funded_keys) if fp is not None else e.recommended_phase == 1
        ws_mac[f"J{i}"] = grp_a if in_a else grp_b
        ws_mac[f"K{i}"] = f'=IF(J{i}="{grp_a}",D{i},NA())'
        ws_mac[f"L{i}"] = f'=IF(J{i}="{grp_b}",D{i},NA())'
        for c in "DHKL":
            ws_mac[f"{c}{i}"].number_format = EUR
        ws_mac[f"E{i}"].number_format = ws_mac[f"F{i}"].number_format = T2
    for col, w in zip("ABCDEFGHIJKL", [6, 40, 18, 12, 11, 15, 7, 12, 34, 18, 18, 18]):
        ws_mac.column_dimensions[col].width = w
    ws_mac.row_dimensions[1].height = 62
    mac_note = len(order) + 3
    ws_mac.cell(mac_note, 1, "Model output: MAC values recalculate from inputs, but the ranking, the measure list "
                             "and package membership (column J) change only with a fresh app run. Savings are the "
                             "full-roadmap values (all phases, with interactions).").font = Font(italic=True)
    ws_mac.cell(mac_note, 1).alignment = Alignment(wrap_text=True, vertical="top")
    ws_mac.merge_cells(start_row=mac_note, start_column=1, end_row=mac_note, end_column=10)
    ws_mac.row_dimensions[mac_note].height = text_height(ws_mac.cell(mac_note, 1).value, 160)
    ws_mac.cell(mac_note + 1, 11, "Columns K–L: chart helper (#N/A = not in that series); not printed.").font = Font(italic=True, size=9)
    page_setup(ws_mac, landscape=True, title_rows="1:1", area=f"A1:J{mac_note}", paper=A4)

    # ── Financial Summary (formulas) ───────────────────────────────────
    fs = ws_fs
    fs["A1"] = "Portfolio Financial Summary"
    fs["A1"].font = Font(bold=True, size=13)
    for k, (lab, f, fmt) in enumerate([
        (GROSS_LABEL, f"={phase_sum('cost')}", EUR),
        ("Total BEG subsidies", f"={phase_sum('beg')}", EUR),
        ("Total iSFP bonus", f"={phase_sum('isfp')}", EUR),
        (NET_LABEL if all(b.is_germany for b in port.buildings)
         else NET_LABEL + " (BEG at German sites only; funding not assessed elsewhere)",
         f"={phase_sum('net')}", EUR),
        ("Annual € savings (yr 1)", f"={phase_sum('annual')}", EUR),
        ("Portfolio NPV (useful life @ discount rate)", f"={phase_sum('npv')}", EUR),
        ("Discount rate", "=DISCOUNT_RATE", PCT),
    ], start=3):
        fs[f"A{k}"], fs[f"B{k}"] = lab, f
        fs[f"A{k}"].font = Font(bold=True)
        fs[f"B{k}"].number_format = fmt
    _write_header_row(fs, 11, ["Phase", "ECMs", GROSS_LABEL, INCENTIVE_LABEL, NET_LABEL, "Annual Savings",
                               "CO₂ Reduction (t)", "Payback (yrs, on net)", "NPV"])
    for k, (n, tab) in enumerate(PHASE_TABS.items(), start=12):
        fs[f"A{k}"] = f"='Targets & Totals'!A{13 + k}"
        fs[f"B{k}"] = f"=COUNTA({_q(tab)}!A2:A{MAXR})"
        fs[f"C{k}"] = f"={phase_sum('cost', n)}"
        fs[f"D{k}"] = f"=C{k}-E{k}"
        fs[f"E{k}"] = f"={phase_sum('net', n)}"
        fs[f"F{k}"] = f"={phase_sum('annual', n)}"
        fs[f"G{k}"] = f"={phase_sum('co2', n)}"
        fs[f"H{k}"] = f'=IF(F{k}>0,E{k}/F{k},">50")'
        fs[f"I{k}"] = f"={phase_sum('npv', n)}"
        for c in "CDEFI":
            fs[f"{c}{k}"].number_format = EUR
        fs[f"G{k}"].number_format = "#,##0.0"
        fs[f"H{k}"].number_format = "0.0"
    r0 = 17
    fs.cell(r0, 1, "BEG Subsidies by Measure").font = Font(bold=True, size=11)
    _write_header_row(fs, r0 + 1, ["Measure", "Building", "BEG Category", "BEG Rate", GROSS_LABEL,
                                   "BEG Subsidy", "iSFP Bonus", NET_LABEL, "Impl. Year"])
    funded = sorted((e for e in rm.all_ecms if e.beg_subsidy_eur > 0),
                    key=lambda e: (e.implementation_year, e.building.name))
    for k, e in enumerate(funded, start=r0 + 2):
        tab, r = locs[id(e)]
        fs[f"A{k}"] = f"{e.ecm.ecm_id[7:]} {e.ecm.name}"
        fs[f"B{k}"] = e.building.name
        for col, key in zip("CDEFGHI", ("beg_cat", "beg_rate", "cost", "beg", "isfp", "net", "year")):
            fs[f"{col}{k}"] = f"={_q(tab)}!{C[key]}{r}"
        fs[f"D{k}"].number_format = PCT
        for col in "EFGH":
            fs[f"{col}{k}"].number_format = EUR
    tk = r0 + 2 + len(funded)
    fs[f"A{tk}"] = "Total"
    fs[f"A{tk}"].font = Font(bold=True)
    for col in "EFGH":
        fs[f"{col}{tk}"] = f"=SUM({col}{r0 + 2}:{col}{tk - 1})" if funded else 0
        fs[f"{col}{tk}"].number_format = EUR
        fs[f"{col}{tk}"].font = Font(bold=True)
    fs.cell(tk + 2, 1, "BEG funding must be applied for (BAFA/KfW) before contracts are signed; a "
                       "BAFA-listed Energieeffizienz-Experte must supervise. Eligible-cost caps "
                       "(förderfähige Höchstgrenzen) are not modelled.").alignment = Alignment(wrap_text=True)
    fs.merge_cells(start_row=tk + 2, start_column=1, end_row=tk + 2, end_column=9)
    fs.row_dimensions[tk + 2].height = 32
    for col, w in zip("ABCDEFGHI", [40, 20, 14, 14, 14, 14, 13, 14, 13]):
        fs.column_dimensions[col].width = w
    for rr in (11, r0 + 1):
        fs.row_dimensions[rr].height = 45
        for cell in fs[rr]:
            cell.alignment = Alignment(wrap_text=True, vertical="bottom", horizontal="center")
    fs.cell(tk + 2, 1).alignment = Alignment(wrap_text=True, vertical="top")
    fs.row_dimensions[tk + 2].height = text_height(fs.cell(tk + 2, 1).value, 150)
    page_setup(fs, landscape=True, area=f"A1:I{tk + 2}", paper=A4)

    # ── Sequencing notes (text) ────────────────────────────────────────
    _write_header_row(ws_sq, 1, ["Building", "Type", "Note"])
    r = 2
    for d in ld["buildings"]:
        notes = ([("Selection", x) for x in d["selection_notes"]]
                 + [("Schedule", x) for x in d["schedule_notes"]]
                 + ([("Already in place", ", ".join(d["in_place"]))] if d["in_place"] else [])
                 + ([("No measurable effect (dropped)", ", ".join(d["dropped_no_effect"]))]
                    if d["dropped_no_effect"] else [])
                 + [("Interactions", "Measures are stacked sequentially (phase, then lowest MAC "
                                     "(on a fixed reference CO₂ path) within a phase, prerequisites first) on the remaining energy "
                                     "of each end use and fuel, so each measure is credited only "
                                     "with what is left to save.")])
        for kind, note in notes:
            ws_sq.cell(r, 1, d["building"])
            ws_sq.cell(r, 2, kind)
            ws_sq.cell(r, 3, note).alignment = Alignment(wrap_text=True)
            r += 1
    for col, w in zip("ABC", [22, 26, 100]):
        ws_sq.column_dimensions[col].width = w
    for rr in range(2, r):
        for cc in (1, 2, 3):
            ws_sq.cell(rr, cc).alignment = Alignment(wrap_text=True, vertical="top")
        ws_sq.row_dimensions[rr].height = text_height(ws_sq.cell(rr, 3).value, 100)
    page_setup(ws_sq, landscape=True, title_rows="1:1", area=f"A1:C{max(r - 1, 2)}", paper=A4)

    if fp is not None:
        _funded_package_sheet(ws_fp, fp)

    # ── Financial reconciliation ───────────────────────────────────────
    def _refs(tab: str, r: int) -> dict:
        g = lambda k: f"{_q(tab)}!{C[k]}{r}"          # noqa: E731
        return {"year": g("year"), "life": g("life"), "gross": g("cost"), "net": g("net"),
                "base": g("energy_eur"), "maint": g("maint"), "fossil": g("levy_t"),
                "s1": g("s1"), "s2": g("s2")}

    def _fp_refs(e, r: int) -> dict:
        g = lambda k: f"{_q(FP)}!{FC[k]}{r}"          # noqa: E731
        fossil = _localise({"f": f"({g('gas')}*EF_GAS+{g('oil')}*EF_OIL+{g('lpg')}*EF_LPG)/1000"},
                           g("brow"), e.building.is_germany)["f"]
        return {"year": g("year"), "life": str(e.ecm.useful_life_years), "gross": g("cost"),
                "net": f"MAX(0,{g('cost')}-{g('grants')})", "base": g("energy_eur"),
                "maint": f"{g('cost')}*{e.maintenance_pct}", "fossil": fossil, "s1": g("s1"), "s2": g("s2")}
    views = [("Full technical roadmap", [(e, _refs(*locs[id(e)])) for e in rm.all_ecms])]
    if fp is not None:
        views.insert(0, ("Funded Package", [(e, _fp_refs(e, FP_FIRST + i))
                                            for i, e in enumerate(fp.funded_measures)]))
    write_reconciliation_sheet(ws_fr, rm, sv, rg, views)

    # ── Executive Summary (one page, results at export) ───────────────
    _executive_summary_de(ws_es, rm, fp)

    # ── Charts (native, referencing the data sheets), after the summary ─
    from src.output.excel_charts import add_glide_combo_chartsheet, add_mac_combo_chartsheet
    pos = 2 if fp is not None else 1
    if order:
        pkg = (f"teal = in the €{fp.budget_gross:,.0f} funded package" if fp is not None
               else "teal = Phase 1, the proposed first phase (no budget entered)")
        add_mac_combo_chartsheet(
            wb, ws_mac, 1, 1 + len(order), label_col=9, bar_cols=(11, 12), cum_col=6,
            title=f"MAC curve — full technical roadmap, {len(order)} measures ({pkg})",
            subtitle=("Bars: marginal abatement cost by measure, €/tCO₂e (negative = saves money) · "
                      "Line: cumulative abatement, tCO₂e/yr (right axis) · Model output: order and "
                      "selection update only with a fresh app run"),
            currency="€", index=pos)
        pos += 1
    add_glide_combo_chartsheet(
        wb, tr, 1, last_tr, year_col=1,
        series=[(5, P.FAINT, "sysDot"), (6, P.TERRACOTTA, "dash"), (7, P.NAVY, "sysDash"), (4, P.TEAL, "solid")],
        bars=[(11, P.AMBER)],
        title=(f"Emissions glide path — Scope 1 + 2, tCO₂e/yr ({port.base_year} baseline → "
               f"{port.target_year} planning target)"),
        subtitle=("Projections are model outputs: measure years and savings update only with a fresh app "
                  "run. Columns = reduction installed in each implementation year."),
        index=pos)

    _regulatory_sources_sheet(wb.create_sheet("Regulatory Sources"), rm)
    from src.output.coverage_sheet import write_coverage_sheet
    write_coverage_sheet(wb, rm)
    cov = wb["Coverage & Location"]
    for rr in (2, 3):
        if cov[f"A{rr}"].value:
            cov.row_dimensions[rr].height = text_height(cov[f"A{rr}"].value, 150)
    page_setup(cov, landscape=True, area=f"A1:L{cov.max_row}", paper=A4)
    from openpyxl.worksheet.page import PrintPageSetup
    for cs in wb.chartsheets:
        cs.pageSetup = PrintPageSetup(orientation="landscape", paperSize=A4)
    wb.calculation.fullCalcOnLoad = True     # detail sheets recalculate on open
    wb.active = 0
    for ws in wb.worksheets:
        ws.sheet_view.tabSelected = ws.title == ES
    _apply_brand(wb)
    import os
    os.makedirs(os.path.dirname(os.path.abspath(output_path)), exist_ok=True)
    wb.save(output_path)
    sv.inject_file(output_path)   # chart sheets precede worksheets: fix print-area sheet ids
    return output_path
