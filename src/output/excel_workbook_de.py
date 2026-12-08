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
    BUILDING_TYPE_DE, CO2_PRICE_BASE_EUR_PER_T, CO2_PRICE_BASE_YEAR, CO2_PRICE_CAP_EUR_PER_T,
    EEG_FEED_IN_EUR_PER_KWH, EF_KG_PER_KWH, ISFP_BONUS_PCT, ISFP_MIN_INVESTMENT_EUR, BEG_MAX_RATE, BOILER_EFFICIENCY,
    HEAT_PUMP_SCOP_HIGH_TEMP, HEAT_PUMP_SCOP_LOW_TEMP,
)
from src.de.normalization import carrier_price
from src.de.regulatory import METHODOLOGY_REFERENCES
from src.mac_curve import mac_curve_data
from src.models import DecarbRoadmap
from src.output import palette as P
from src.output.excel_charts import add_glide_chartsheet, add_mac_chartsheet, short_label
from src.roadmap_builder import sbti_required_targets
from src.sbti_reference import target_basis

ASSUMP = "Assumptions & Methodology"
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


def _co2_price(year_ref: str) -> str:
    """Excel expression for the BEHG/ETS2 price in a calendar year."""
    return (f"MIN(CO2_CAP,IF({year_ref}<=CO2_BASE_YEAR,CO2_BASE,"
            f"CO2_BASE+CO2_ESC*({year_ref}-CO2_BASE_YEAR)))")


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


def _site_carbon_price(brow: str) -> str:
    return f"INDEX(BLD_CO2_FLAT,{brow})"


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
    ("energy_eur", "Energy € savings/yr", 13, "f"), ("levy_eur", "CO₂ levy avoided (yr 1)", 13, "f"),
    ("annual", "Annual € savings (yr 1)", 13, "f"),
    ("cost", "Installed cost", 12, "in"), ("ref", "Cost Reference", 60, "t"),
    ("beg_cat", "BEG category", 9, "t"), ("beg_rate", "BEG rate", 8, "in"),
    ("beg_share", "BEG eligible share", 9, "in"), ("beg", "BEG subsidy", 11, "f"),
    ("isfp_flag", "iSFP-eligible measure", 9, "in"), ("isfp", "iSFP bonus", 10, "f"),
    ("net", "Net cost", 12, "f"), ("maint_pct", "Maintenance %/yr", 9, "in"),
    ("maint", "Maintenance €/yr", 11, "f"), ("life", "Useful life (yrs)", 8, "in"),
    ("payback", "Payback (yrs)", 9, "f"), ("npv", "NPV", 12, "f"), ("irr", "IRR", 8, "f"),
    ("mac", "MAC (€/tCO₂e)", 11, "f"),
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
        "levy_eur": f"={c['levy_t']}*{_co2_price(c['year'])}",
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
    ("cost", "Gross installed cost", 13, "in"), ("beg_rate", "BEG rate", 8, "in"),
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


def _phase_row_formulas_site(r: int, cf_row: int, germany: bool) -> dict[str, str]:
    f = _localise(_phase_row_formulas(r, cf_row), f"${C['brow']}{r}", germany)
    if not germany:
        f["levy_eur"] = f"=${C['levy_t']}{r}*" + _site_carbon_price(f"${C['brow']}{r}")
    return f


def _funded_package_sheet(ws, fp) -> None:
    """Funded measures (sequential re-run, inputs) with live formulas, budget summary,
    deferred and urgent measures. Same FundedPackage object as the app and memo."""
    from src.output.excel_workbook import _highlight, _write_header_row
    from src.de.regulatory import REGULATORY_RULES

    ws["A1"] = f"Funded Package — €{fp.budget_gross:,.0f} gross budget · {fp.budget_period}"
    ws["A1"].font = Font(bold=True, size=13)
    ws["A2"] = ("Budget is a gross installed-cost ceiling. Estimated BEG/iSFP grants are shown "
                "separately and do not expand it. Savings are recalculated with only the funded "
                "measures, stacked sequentially — lower than the full roadmap by design. The "
                "Phase sheets still show the full technical opportunity."
                + (f" {fp.planning_note}" if fp.planning_note else ""))
    ws["A2"].alignment = Alignment(wrap_text=True)
    ws.merge_cells("A2:H2")
    ws.row_dimensions[2].height = 60

    n = len(fp.funded_measures)
    last = FP_FIRST + max(n, 1) - 1
    rng = lambda k: f"{FC[k]}{FP_FIRST}:{FC[k]}{last}"
    es = _q("Executive Summary")
    summary = [
        ("budget", "Capital budget (gross €)", fp.budget_gross, EUR),
        ("period", "Budget period", fp.budget_period, None),
        ("gross", "Funded gross cost", f"=SUM({rng('cost')})", EUR),
        ("headroom", "Remaining headroom", "=B4-B6", EUR),
        ("beg", "Estimated BEG grants (separate)", f"=SUM({rng('beg')})", EUR),
        ("isfp", "Estimated iSFP bonus (separate)", f"=SUM({rng('isfp')})", EUR),
        ("grants", "Estimated grants total (BEG + iSFP)", "=B8+B9", EUR),
        ("net", "Net cost if grants are approved", "=MAX(0,B6-B10)", EUR),
        ("co2", "Funded CO₂ savings (t/yr, sequential)", f"=SUM({rng('co2')})", T2),
        ("s1", "  Scope 1", f"=SUM({rng('s1')})", T2),
        ("s2", "  Scope 2", f"=SUM({rng('s2')})", T2),
        ("kwh", "Funded final energy savings (kWh/yr)", f"=SUM({rng('final')})", KWH),
        ("target", "Planning target reduction, Scope 1 + 2 (t/yr)", f"={es}!C11+{es}!C12", T2),
        ("gap", "Remaining target gap (t/yr)",
         f"=MAX(0,{es}!C11-B13)+MAX(0,{es}!C12-B14)", T2),
        ("share", "Share of planning target delivered",
         f"=IF(B16>0,(MIN(B13,{es}!C11)+MIN(B14,{es}!C12))/B16,1)", PCT),
        ("full", "Full technical roadmap CO₂ (t/yr)", f"={es}!E25+{es}!E26+{es}!E27", T2),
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
    ws["B22"] = fp.prioritisation_method
    ws["B22"].alignment = Alignment(wrap_text=True, vertical="top")
    ws.merge_cells("B22:L22")
    ws.row_dimensions[22].height = 75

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
    ws.column_dimensions["A"].width = 40
    ws.column_dimensions[FC["brow"]].hidden = True

    r = last + 3
    ws.cell(r, 1, "Deferred measures (inside the budget period, not funded)").font = Font(bold=True, size=11)
    _write_header_row(ws, r + 1, ["Measure", "Building", "Phase", "Gross cost (full roadmap)",
                                  "MAC (€/t)", "Reason"])
    r += 2
    if not fp.deferred_measures:
        ws.cell(r, 1, "None — every measure in the budget period is funded.")
        r += 1
    for a in fp.deferred_measures:
        ws.cell(r, 1, f"{a.ecm.ecm_id[7:]} {a.ecm.name}")
        ws.cell(r, 2, a.building.name)
        ws.cell(r, 3, a.recommended_phase)
        ws.cell(r, 4, a.installed_cost).number_format = EUR
        ws.cell(r, 5, a.mac).number_format = EUR
        ws.cell(r, 6, fp.deferred_reason.get((a.building.name, a.ecm.ecm_id), ""))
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
        _highlight(ws.cell(r, 7))
        r += 1
    for note in fp.former_deadlines:
        ws.cell(r, 1, note).alignment = Alignment(wrap_text=True)
        ws.merge_cells(start_row=r, start_column=1, end_row=r, end_column=8)
        ws.row_dimensions[r].height = 30
        r += 1

    r += 1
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
        if len(str(val)) > 110:
            es.row_dimensions[nr].height = 15 * (len(str(val)) // 110 + 1)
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
    for col, w in zip("ABCDEFGH", [38, 26, 34, 28, 48, 12, 48, 48]):
        ws.column_dimensions[col].width = w
    ws.freeze_panes = "A5"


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
        ("Funded gross cost", ref("gross"), EUR),
        ("Remaining headroom", ref("headroom"), EUR),
        ("Estimated BEG/iSFP grants (separate — verify eligibility)", ref("grants"), EUR),
        ("Net cost if grants are approved", ref("net"), EUR),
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


def generate_german_workbook(roadmap: DecarbRoadmap, output_path: str) -> str:
    from src.output.excel_workbook import _apply_brand, _highlight, _write_header_row

    rm, port = roadmap, roadmap.portfolio
    ld = rm.locale_details
    wb = Workbook()
    wb.remove(wb.active)

    # Sheets in reading order (Assumptions filled first: other sheets reference its names)
    ws_es = wb.create_sheet("Executive Summary")
    ws_bp = wb.create_sheet("Building Profiles")
    ws_ph = {n: wb.create_sheet(t) for n, t in PHASE_TABS.items()}
    fp = getattr(rm, "funded_package", None)
    ws_fp = wb.create_sheet(FP) if fp is not None else None
    ws_cf = wb.create_sheet(CF)
    ws_mac = wb.create_sheet("MAC Curve Data")
    ws_tr = wb.create_sheet("Emissions Trajectory")
    ws_fs = wb.create_sheet("Financial Summary")
    ws_sq = wb.create_sheet("Sequencing Notes")
    ws_as = wb.create_sheet(ASSUMP)

    # ── Assumptions: reference table ───────────────────────────────────
    ws_as["A1"] = "Assumptions & Methodology"
    ws_as["A1"].font = Font(bold=True, size=13)
    ws_as["A2"] = ("Reference table — values in shaded cells are inputs. Every formula in the "
                   "workbook references these cells: change a value to see its effect.")
    params = [
        ("EF_ELEC", "Grid emission factor", EF_KG_PER_KWH["electricity"], "kg CO₂/kWh", "UBA — German grid mix 2024"),
        ("EF_GAS", "Natural gas emission factor", EF_KG_PER_KWH["natural_gas"], "kg CO₂/kWh", "UBA / GEMIS"),
        ("EF_OIL", "Heating oil emission factor", EF_KG_PER_KWH["heating_oil"], "kg CO₂/kWh", "UBA (Heizöl EL)"),
        ("EF_LPG", "LPG emission factor", EF_KG_PER_KWH["lpg"], "kg CO₂/kWh", "UBA"),
        ("EF_PELLETS", "Wood pellet emission factor", EF_KG_PER_KWH["wood_pellets"], "kg CO₂/kWh", "UBA"),
        ("CO2_BASE", "CO₂ price (BEHG)", CO2_PRICE_BASE_EUR_PER_T, "€/t", "BEHG — 2026 price, per Veridis German Locale Spec §2.1"),
        ("CO2_BASE_YEAR", "CO₂ price base year", CO2_PRICE_BASE_YEAR, "year", "BEHG"),
        ("CO2_ESC", "CO₂ price escalation", port.co2_price_escalation_eur, "€/t per year", "Veridis assumption (ETS2 path uncertain)"),
        ("CO2_CAP", "CO₂ price cap", CO2_PRICE_CAP_EUR_PER_T, "€/t", "Veridis assumption"),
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
    ws_as.cell(r, 1, "Building rates & inputs (€/kWh excl. CO₂ levy)").font = Font(bold=True, size=11)
    r += 1
    rate_hdr = ["Building", "Electricity €/kWh", "Gas €/kWh", "Oil €/kWh", "LPG €/kWh",
                "Pellets €/kWh", "District heat €/kWh", "District heat factor kg CO₂/kWh",
                "Has iSFP", "Heating carrier", "Electricity kg CO₂/kWh", "Gas kg CO₂/kWh",
                "Oil kg CO₂/kWh", "LPG kg CO₂/kWh", "Pellets kg CO₂/kWh", "PV export €/kWh",
                "Site CO₂ price €/t (non-DE)", "Country", "Tariff & factor basis"]
    _write_header_row(ws_as, r, rate_hdr)
    first = r + 1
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
        for k, v in enumerate(site, start=11):
            _input(ws_as.cell(rr, k, v), "0.000")
        ws_as.cell(rr, 18, b.country or "DE")
        ws_as.cell(rr, 19, basis)
    last = first + len(port.buildings) - 1
    for col, nm in zip("ABCDEFGHIJKLMNOPQ", ["BLD_NAMES", "BLD_ELEC_RATE", "BLD_GAS_RATE", "BLD_OIL_RATE",
                                             "BLD_LPG_RATE", "BLD_PELLET_RATE", "BLD_DH_RATE", "BLD_DH_EF",
                                             "BLD_ISFP", "BLD_CARRIER", "BLD_EF_ELEC", "BLD_EF_GAS",
                                             "BLD_EF_OIL", "BLD_EF_LPG", "BLD_EF_PELLETS",
                                             "BLD_FEED_IN", "BLD_CO2_FLAT"]):
        _name(wb, nm, ASSUMP, f"${col}${first}:${col}${last}")
    r = last + 3

    # ── Assumptions: methodology + measure assumptions ─────────────────
    ws_as.cell(r, 1, "Methodology").font = Font(bold=True, size=11)
    r += 1
    method = list(METHODOLOGY_REFERENCES) + [
        ("Cash flows", "Year-by-year per measure (Cash Flows sheet): energy € + PV export + CO₂ levy "
                       "at each calendar year's price − maintenance. NPV and IRR over useful life; "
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
        ws_as.cell(r, 2, v).alignment = Alignment(wrap_text=True)
        ws_as.merge_cells(start_row=r, start_column=2, end_row=r, end_column=6)
        ws_as.row_dimensions[r].height = 30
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
            ws_as.cell(r, 1, f"{e.ecm.ecm_id[7:]} {e.ecm.name}")
            ws_as.cell(r, 2, a).alignment = Alignment(wrap_text=True)
            ws_as.merge_cells(start_row=r, start_column=2, end_row=r, end_column=6)
            r += 1
    for col, w in zip("ABCDEFGHIJ", [34, 14, 12, 52, 14, 14, 14, 16, 10, 16]):
        ws_as.column_dimensions[col].width = w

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
            formulas = _phase_row_formulas_site(r, cf_row, de_site)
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
                if key == "ref":
                    cell.alignment = Alignment(wrap_text=False)
            locs[id(e)] = (PHASE_TABS[n], r)

            # Cash Flows row
            src = lambda k: f"={_q(PHASE_TABS[n])}!{C[k]}{r}"
            ws_cf.cell(cf_row, 1, f"{e.ecm.ecm_id[7:]} | {e.building.name}")
            for k, colkey in (("net", "net"), ("life", "life"), ("year", "year"),
                              ("energy", "energy_eur"), ("levy_t", "levy_t"), ("maint", "maint")):
                ws_cf[f"{CF_COL[k]}{cf_row}"] = src(colkey)
            yr = f"${CF_COL['year']}{cf_row}"
            site_cp = _site_carbon_price(f"{_q(PHASE_TABS[n])}!${C['brow']}{r}")
            for t, col in enumerate(CF_FLOW, start=1):
                price = _co2_price(f'({yr}+{t - 1})') if de_site else site_cp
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
    ws_cf.column_dimensions["A"].width = 30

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
              "Scope 2 (t)", "CO₂ levy (€, base year)", "Annual cost (€)"]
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
                               f'/1000*INDEX(BLD_CO2_FLAT,{rr})')).number_format = EUR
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
                               f'IF(H{i}="lpg",J{i}*EF_LPG,0)))/1000*{_co2_price("BASE_YEAR")}')
                        ).number_format = EUR
        fuel_rate = (f'IF(H{i}="natural_gas",INDEX(BLD_GAS_RATE,{rr}),IF(H{i}="heating_oil",'
                     f'INDEX(BLD_OIL_RATE,{rr}),IF(H{i}="lpg",INDEX(BLD_LPG_RATE,{rr}),'
                     f'IF(H{i}="wood_pellets",INDEX(BLD_PELLET_RATE,{rr}),'
                     f'IF(H{i}="district_heating",INDEX(BLD_DH_RATE,{rr}),0)))))')
        ws_bp.cell(i, 21, f"=I{i}*INDEX(BLD_ELEC_RATE,{rr})+J{i}*{fuel_rate}+T{i}").number_format = EUR
    nb = len(port.buildings) + 1
    for j, w in enumerate([24, 16, 8, 9, 10, 9, 34, 15, 15, 15, 12, 12, 14, 12, 26, 14, 16, 11, 11, 16, 14], start=1):
        ws_bp.column_dimensions[L(j)].width = w

    # ── Executive Summary ──────────────────────────────────────────────
    es = ws_es
    es.merge_cells("A1:F1")
    es["A1"] = f"Decarbonization Roadmap — {port.client_name}"
    es["A1"].font = Font(bold=True, size=14)
    es.merge_cells("A2:F2")
    es["A2"] = (f"{len(port.buildings)} building(s) | Base year: {port.base_year} | "
                f"Target year: {port.target_year} | Values are live formulas — inputs on "
                f"'{ASSUMP}' and the phase sheets")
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

    es["A16"] = "Financial Overview"
    es["A16"].font = Font(bold=True, size=11)
    fin = [("Total installed cost", f"={phase_sum('cost')}"),
           ("BEG subsidies + iSFP bonus", f"={phase_sum('beg')}+{phase_sum('isfp')}"),
           ("Total net cost (after BEG subsidies)" if all(b.is_germany for b in port.buildings)
            else "Total net cost (BEG at German sites only; funding not assessed elsewhere)",
            f"={phase_sum('net')}"),
           ("Annual € savings (yr 1, incl. CO₂ levy)", f"={phase_sum('annual')}"),
           ("Portfolio NPV (sum of measures)", f"={phase_sum('npv')}"),
           ("Portfolio simple payback (yrs)", "=IF(B20>0,B19/B20,\">50\")")]
    for k, (lab, f) in enumerate(fin, start=17):
        es[f"A{k}"], es[f"B{k}"] = lab, f
        es[f"B{k}"].number_format = EUR if k < 22 else "0.0"

    _write_header_row(es, 24, ["Phase", "ECMs", "Net Cost", "Annual Savings", "CO₂ Reduction (t)", "Payback (yrs)"])
    for k, (n, tab) in enumerate(PHASE_TABS.items(), start=25):
        name = next((p.phase_name for p in rm.phases if p.phase_number == n), "")
        es[f"A{k}"] = f"Phase {n}: {name}"
        es[f"B{k}"] = f"=COUNTA({_q(tab)}!A2:A{MAXR})"
        es[f"C{k}"] = f"={phase_sum('net', n)}"
        es[f"D{k}"] = f"={phase_sum('annual', n)}"
        es[f"E{k}"] = f"={phase_sum('co2', n)}"
        es[f"F{k}"] = f'=IF(D{k}>0,C{k}/D{k},">50")'
        es[f"C{k}"].number_format = es[f"D{k}"].number_format = EUR
        es[f"E{k}"].number_format = "#,##0.0"
        es[f"F{k}"].number_format = "0.0"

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
            es.cell(k, j, v)
    nr += 5
    if fp is not None:
        nr = _budget_scenario_block(es, fp, nr)

    def block(title: str, lines: list[str], height: int = 15):
        nonlocal nr
        es.cell(nr, 1, title).font = Font(bold=True, size=11)
        nr += 1
        for ln in lines:
            es.cell(nr, 1, ln).alignment = Alignment(wrap_text=True)
            es.merge_cells(start_row=nr, start_column=1, end_row=nr, end_column=6)
            es.row_dimensions[nr].height = height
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
            if len(str(val)) > 110:
                es.row_dimensions[nr].height = 15 * (len(str(val)) // 110 + 1)
            nr += 1
        es.cell(nr, 1, "Heating law path (GModG, formerly GEG)").font = Font(bold=True)
        nr += 1
        for s in d["heating_law_path"]:
            es.cell(nr, 1, f"{s['year'] or '—'} · {s['ref']}")
            es.cell(nr, 2, s["text"]).alignment = Alignment(wrap_text=True)
            es.merge_cells(start_row=nr, start_column=2, end_row=nr, end_column=6)
            es.row_dimensions[nr].height = 30
            nr += 1
        nr += 1
    for col, w in zip("ABCDEF", [40, 18, 18, 16, 14, 14]):
        es.column_dimensions[col].width = w

    # ── Emissions Trajectory (formulas) ────────────────────────────────
    tr = ws_tr
    tr_hdr = ["Year", "Scope 1 (t)", "Scope 2 (t)", "Projected emissions (roadmap)", "Baseline",
              "Linear path to target", "SBTi ACA reference (4.2%/yr, informational)", "Reduction %",
              "Annual energy cost (€)", "Cumulative investment (€)"]
    _write_header_row(tr, 1, tr_hdr)
    years = list(range(port.base_year, port.target_year + 1))
    bp_cost = f"SUM('Building Profiles'!U2:U{nb})"
    for i, y in enumerate(years, start=2):
        tr[f"A{i}"] = y
        tr[f"B{i}"] = f"=MAX(0,'Executive Summary'!$B$5-({phase_sumifs('s1', f'A{i}')}))"
        tr[f"C{i}"] = f"=MAX(0,'Executive Summary'!$B$6-({phase_sumifs('s2', f'A{i}')}))"
        tr[f"D{i}"] = f"=B{i}+C{i}"
        tr[f"E{i}"] = "='Executive Summary'!$B$4"
        tr[f"F{i}"] = (f"='Executive Summary'!$B$4*(1-TARGET_PCT*(A{i}-BASE_YEAR)/"
                       f"(TARGET_YEAR-BASE_YEAR))")
        tr[f"G{i}"] = f"='Executive Summary'!$B$4*MAX(0,1-0.042*(A{i}-BASE_YEAR))"
        tr[f"H{i}"] = f"=1-D{i}/'Executive Summary'!$B$4"
        tr[f"I{i}"] = f"=MAX(0,{bp_cost}-({phase_sumifs('annual', f'A{i}')}))"
        tr[f"J{i}"] = f"={phase_sumifs('net', f'A{i}')}"
        for c in "BCDEFG":
            tr[f"{c}{i}"].number_format = "#,##0.0"
        tr[f"H{i}"].number_format = PCT
        tr[f"I{i}"].number_format = tr[f"J{i}"].number_format = EUR
    for col, w in zip("ABCDEFGHIJ", [8, 12, 12, 18, 12, 16, 18, 11, 18, 20]):
        tr.column_dimensions[col].width = w
    last_tr = 1 + len(years)

    # ── MAC Curve Data (references) ────────────────────────────────────
    _write_header_row(ws_mac, 1, ["Rank", "Measure", "Building", "MAC (€/tCO₂e)", "CO₂ savings (t/yr)",
                                  "Cumulative CO₂ (t/yr)", "Phase", "Net cost", "Chart label"])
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
        ws_mac[f"H{i}"] = ref("net")
        label = f"{e.ecm.ecm_id[7:]} {e.ecm.name}" + (f" · {e.building.name}" if multi else "")
        ws_mac[f"I{i}"] = short_label(label)
        ws_mac[f"D{i}"].number_format = ws_mac[f"H{i}"].number_format = EUR
        ws_mac[f"E{i}"].number_format = ws_mac[f"F{i}"].number_format = T2
    for col, w in zip("ABCDEFGHI", [6, 40, 20, 14, 14, 16, 7, 12, 36]):
        ws_mac.column_dimensions[col].width = w
    ws_mac.cell(len(order) + 3, 1, "Rows are ordered by MAC at generation time; values update live "
                                   "but the order does not re-sort when inputs change.").font = Font(italic=True)

    # ── Financial Summary (formulas) ───────────────────────────────────
    fs = ws_fs
    fs["A1"] = "Portfolio Financial Summary"
    fs["A1"].font = Font(bold=True, size=13)
    for k, (lab, f, fmt) in enumerate([
        ("Total installed cost", f"={phase_sum('cost')}", EUR),
        ("Total BEG subsidies", f"={phase_sum('beg')}", EUR),
        ("Total iSFP bonus", f"={phase_sum('isfp')}", EUR),
        ("Net cost after BEG subsidies" if all(b.is_germany for b in port.buildings)
         else "Net cost (BEG at German sites only; funding not assessed elsewhere)",
         f"={phase_sum('net')}", EUR),
        ("Annual € savings (yr 1)", f"={phase_sum('annual')}", EUR),
        ("Portfolio NPV (useful life @ discount rate)", f"={phase_sum('npv')}", EUR),
        ("Discount rate", "=DISCOUNT_RATE", PCT),
    ], start=3):
        fs[f"A{k}"], fs[f"B{k}"] = lab, f
        fs[f"A{k}"].font = Font(bold=True)
        fs[f"B{k}"].number_format = fmt
    _write_header_row(fs, 11, ["Phase", "ECMs", "Installed Cost", "Net Cost", "Annual Savings",
                               "CO₂ Reduction (t)", "Payback (yrs)", "NPV"])
    for k, (n, tab) in enumerate(PHASE_TABS.items(), start=12):
        fs[f"A{k}"] = f"='Executive Summary'!A{13 + k}"
        fs[f"B{k}"] = f"=COUNTA({_q(tab)}!A2:A{MAXR})"
        fs[f"C{k}"] = f"={phase_sum('cost', n)}"
        fs[f"D{k}"] = f"={phase_sum('net', n)}"
        fs[f"E{k}"] = f"={phase_sum('annual', n)}"
        fs[f"F{k}"] = f"={phase_sum('co2', n)}"
        fs[f"G{k}"] = f'=IF(E{k}>0,D{k}/E{k},">50")'
        fs[f"H{k}"] = f"={phase_sum('npv', n)}"
        for c in "CDEH":
            fs[f"{c}{k}"].number_format = EUR
        fs[f"F{k}"].number_format = "#,##0.0"
        fs[f"G{k}"].number_format = "0.0"
    r0 = 17
    fs.cell(r0, 1, "BEG Subsidies by Measure").font = Font(bold=True, size=11)
    _write_header_row(fs, r0 + 1, ["Measure", "Building", "BEG Category", "BEG Rate", "Installed Cost",
                                   "BEG Subsidy", "iSFP Bonus", "Net Cost", "Impl. Year"])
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
    for col, w in zip("ABCDEFGHI", [40, 20, 12, 10, 14, 14, 12, 14, 10]):
        fs.column_dimensions[col].width = w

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
                                     "within a phase, prerequisites first) on the remaining energy "
                                     "of each end use and fuel, so each measure is credited only "
                                     "with what is left to save.")])
        for kind, note in notes:
            ws_sq.cell(r, 1, d["building"])
            ws_sq.cell(r, 2, kind)
            ws_sq.cell(r, 3, note).alignment = Alignment(wrap_text=True)
            r += 1
    for col, w in zip("ABC", [22, 26, 100]):
        ws_sq.column_dimensions[col].width = w

    if fp is not None:
        _funded_package_sheet(ws_fp, fp)

    # ── Charts (native, referencing the data sheets) ───────────────────
    if order:
        add_mac_chartsheet(wb, ws_mac, 1, 1 + len(order), name_col=9, mac_col=4,
                           negative=[e.mac < 0 for e in order], currency="€")
    add_glide_chartsheet(wb, tr, 1, last_tr, year_col=1, series=[
        (4, P.TEAL, "solid"), (6, P.TERRACOTTA, "dash"), (7, P.NAVY, "sysDash"), (5, P.FAINT, "sysDot")])

    _regulatory_sources_sheet(wb.create_sheet("Regulatory Sources"), rm)
    from src.output.coverage_sheet import write_coverage_sheet
    write_coverage_sheet(wb, rm)
    wb.calculation.fullCalcOnLoad = True     # no cached values: recalculate on open
    _apply_brand(wb)
    import os
    os.makedirs(os.path.dirname(os.path.abspath(output_path)), exist_ok=True)
    wb.save(output_path)
    return output_path
