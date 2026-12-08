"""
US Excel workbook — a working model, not a snapshot.

Inputs: "Assumptions & Methodology" (conversion factors, gas emission factor,
demand-charge load factor, discount rate, targets) and "Building Profiles"
(consumption, rates, demand charge, eGRID factor per building), plus the phase
sheets' input columns (kBtu saved after interaction effects, unit cost,
quantity, incentive terms, life, maintenance).

Everything derived is a formula that reproduces src/financial_engine.py:
kWh/therms → $ savings (+ demand-charge savings), CO₂ via the building's CO₂
intensity and scope split, installed cost, IRA credit, utility rebate, net
cost, payback, NPV, IRR (RATE), MAC, all portfolio totals, the emissions
trajectory and both charts.
"""

from __future__ import annotations

import os

from openpyxl import Workbook
from openpyxl.styles import Alignment, Font, PatternFill
from openpyxl.utils import get_column_letter as L
from openpyxl.workbook.defined_name import DefinedName

from src.egrid import EGRID_SUBREGIONS, STATE_TO_SUBREGION
from src.financial_engine import _unit_quantity
from src.mac_curve import mac_curve_data
from src.models import DecarbRoadmap, FuelType
from src.output import palette as P
from src.output.excel_charts import short_label
from src.output.xlsx_support import NA, SavedValues, page_setup, text_height
from src.roadmap_builder import sbti_required_targets
from src.sbti_reference import target_basis

ASSUMP = "Assumptions & Methodology"
BP = "Building Profiles"
PHASE_TABS = {1: "Phase 1 — Quick Wins", 2: "Phase 2 — Medium-Term", 3: "Phase 3 — Deep Retrofit"}
MAXR = 600

USD = '"$"#,##0'
PCT = '0.0%'
T2 = '0.00'
NUM = '#,##0'
DEMAND_END_USES = ("HVAC", "Lighting", "Cooling")

_INPUT_FONT = Font(color="FF" + P.SLATE.lstrip("#"), bold=True)
_INPUT_FILL = PatternFill("solid", fgColor=P.xl(P.AMBER_SOFT))


def _q(sheet: str) -> str:
    return "'" + sheet.replace("'", "''") + "'"


def _name(wb, name: str, sheet: str, ref: str) -> None:
    wb.defined_names[name] = DefinedName(name, attr_text=f"{_q(sheet)}!{ref}")


def _input(cell, fmt: str | None = None) -> None:
    cell.font = _INPUT_FONT
    cell.fill = _INPUT_FILL
    if fmt:
        cell.number_format = fmt


COLS = [
    # Decision columns first — they print on the first page across (with ID and Measure repeated)
    ("id", "ECM ID", 10, "t"), ("name", "Measure", 32, "t"), ("bld", "Building", 16, "t"),
    ("year", "Impl. Year", 8, "t"), ("phase", "Phase", 6, "t"), ("scope", "Scope", 10, "t"),
    ("annual", "Annual $ savings", 12, "f"),
    ("co2", "CO₂ savings (t/yr)", 10, "f"), ("s1", "Scope 1 (t)", 9, "f"), ("s2", "Scope 2 (t)", 9, "f"),
    ("cost", "Installed cost", 12, "f"), ("ira", "IRA credit", 11, "f"), ("rebate", "Rebate", 10, "f"),
    ("net", "Net cost", 12, "f"), ("payback", "Payback (yrs)", 8, "f"),
    ("npv", "NPV (useful life)", 12, "f"), ("irr", "IRR", 8, "f"), ("mac", "MAC ($/tCO₂e)", 10, "f"),
    # Engineering inputs and intermediate results
    ("domain", "Domain", 14, "t"), ("enduse", "End use", 12, "t"),
    ("demand", "Demand-charge eligible", 9, "in"),
    ("kwh", "kWh saved/yr (after interactions; negative = added)", 14, "in"),
    ("therms", "Therms saved/yr (after interactions)", 12, "in"),
    ("kbtu", "kBtu saved/yr", 13, "f"),
    ("energy", "Energy $ savings", 12, "f"), ("demand_usd", "Demand $ savings", 12, "f"),
    ("unit_cost", "Unit cost", 10, "in"), ("unit", "Unit", 7, "t"), ("qty", "Quantity", 10, "in"),
    ("region", "Regional factor", 8, "in"),
    ("ira_flag", "IRA eligible", 7, "in"), ("ira_pct", "IRA credit %", 8, "in"),
    ("reb_flag", "Utility rebate", 7, "in"), ("reb_unit", "Rebate per unit", 9, "in"),
    ("maint_pct", "Maintenance %/yr", 8, "in"),
    ("maint", "Maintenance $/yr", 11, "f"), ("net_annual", "Net annual savings", 12, "f"),
    ("life", "Useful life (yrs)", 7, "in"),
    ("note", "Interaction Note", 36, "t"), ("ref", "Cost Reference", 60, "t"),
    ("brow", "Row (helper)", 5, "f"),
] + [(f"irr{k}", f"IRR iter {k} (helper)", 5, "f") for k in range(10)]
C = {k: L(i) for i, (k, *_r) in enumerate(COLS, start=1)}


def _row_formulas(r: int) -> dict[str, str]:
    c = {k: f"${v}{r}" for k, v in C.items()}
    b = lambda name: f"INDEX({name},{c['brow']})"
    return {
        "kbtu": f"={c['kwh']}*KBTU_PER_KWH+{c['therms']}*KBTU_PER_THERM",
        "energy": f"={c['kwh']}*{b('BLD_ELEC_RATE')}+{c['therms']}*{b('BLD_GAS_RATE')}",
        "demand_usd": (f'=IF({c["demand"]}="Yes",'
                       f'MAX(0,{c["kwh"]})/(8760*DEMAND_LOAD_FACTOR)*{b("BLD_DEMAND_CHARGE")}*12,0)'),
        "annual": f"={c['energy']}+{c['demand_usd']}",
        # Fuel-specific: gas → Scope 1, grid electricity → Scope 2 (added kWh count against)
        "s1": f"={c['therms']}*EF_GAS_THERM",
        "s2": f"={c['kwh']}/1000*{b('BLD_GRID_EF')}",
        "co2": f"={c['s1']}+{c['s2']}",
        "cost": f"={c['unit_cost']}*{c['qty']}*{c['region']}",
        "ira": f'=IF({c["ira_flag"]}="Yes",{c["cost"]}*{c["ira_pct"]},0)',
        "rebate": f'=IF({c["reb_flag"]}="Yes",{c["reb_unit"]}*{c["qty"]},0)',
        "net": f"=MAX(0,{c['cost']}-{c['ira']}-{c['rebate']})",
        "maint": f"={c['cost']}*{c['maint_pct']}",
        "net_annual": f"={c['annual']}-{c['maint']}",
        "payback": f'=IF({c["net_annual"]}>0,{c["net"]}/MAX({c["net_annual"]},1),">50")',
        "npv": (f"=-{c['net']}+{c['net_annual']}*(1-(1+DISCOUNT_RATE)^(-{c['life']}))"
                f"/DISCOUNT_RATE"),
        "irr": (f'=IF(OR({c["net"]}<=0,{c["net_annual"]}<=0,{c["net_annual"]}*{c["life"]}<{c["net"]}),'
                f'"n/a",IFERROR(MIN(5,MAX(0,{c["irr9"]})),5))'),
        "mac": (f"=({c['net']}-{c['net_annual']}*{c['life']})/MAX({c['co2']}*{c['life']},0.1)"),
        "brow": f"=MATCH({c['bld']},BLD_NAMES,0)",
        **_irr_newton(c),
    }


def _irr_newton(c: dict) -> dict[str, str]:
    """IRR of a constant annuity by Newton's method, unrolled over 10 helper columns.

    Solves A·(1 − (1+r)^−n)/r = P from r0 = min(5, A/P). The first step can
    overshoot below the root (even below zero); iterates may go negative
    (clamped at −99%, r = 0 avoided) and then converge from the left. Checked
    against bisection on 17k payback/life combinations: < 1e-12 error.
    Excel's RATE is avoided — it can land on a spurious negative root.
    """
    A, Pn, n = c["net_annual"], c["net"], c["life"]
    out = {"irr0": f"=IFERROR(MIN(5,{A}/{Pn}),0)"}
    for k in range(1, 10):
        p = c[f"irr{k - 1}"]
        r = f"IF(ABS({p})<1E-9,1E-9,{p})"
        f = f"({A}*(1-(1+{r})^(-{n}))/{r}-{Pn})"
        d = f"({A}*({n}*(1+{r})^(-{n}-1)/{r}-(1-(1+{r})^(-{n}))/{r}^2))"
        out[f"irr{k}"] = f"=IFERROR(MAX(-0.99,{r}-{f}/{d}),{p})"
    return out


def _cost_reference(e, qty: float) -> str:
    rate = e.ecm.cost_per_unit * e.ecm.regional_cost_factor
    return (f"ECM database v1.0 unit cost (RSMeans-based): ${rate:,.2f}/{e.ecm.cost_unit} × "
            f"{qty:,.0f} {e.ecm.cost_unit} (estimated quantity). Estimate — confirm with "
            "contractor quote.")


# ── Saved results: the same arithmetic as the formulas, from the same inputs ─────────
# Each formula above has a Python twin here. The workbook stores the twin's result as
# the formula's cached value, so the file shows its figures before Excel recalculates
# (Protected View, previews, data_only readers). Excel recomputes the formula itself.

KBTU_PER_KWH, KBTU_PER_THERM, EF_GAS_THERM, DEMAND_LOAD_FACTOR = 3.412, 100.0, 0.00531, 0.3


def _irr_values(A: float, P_: float, n: float) -> dict:
    out = {}
    try:
        p = min(5.0, A / P_)
    except ZeroDivisionError:
        p = 0.0
    out["irr0"] = p
    for k in range(1, 10):
        r = 1e-9 if abs(p) < 1e-9 else p
        try:
            f = A * (1 - (1 + r) ** (-n)) / r - P_
            d = A * (n * (1 + r) ** (-n - 1) / r - (1 - (1 + r) ** (-n)) / r ** 2)
            p = max(-0.99, r - f / d)
        except (ZeroDivisionError, OverflowError):
            pass
        out[f"irr{k}"] = p
    return out


def _row_values(v: dict, bld: dict, dr: float) -> dict:
    """Python twin of _row_formulas for one measure row (v = the row's input values)."""
    kwh, therms = v["kwh"], v["therms"]
    x = {"kbtu": kwh * KBTU_PER_KWH + therms * KBTU_PER_THERM,
         "energy": kwh * bld["elec_rate"] + therms * bld["gas_rate"]}
    x["demand_usd"] = (max(0, kwh) / (8760 * DEMAND_LOAD_FACTOR) * bld["demand_charge"] * 12
                       if v["demand"] == "Yes" else 0)
    x["annual"] = x["energy"] + x["demand_usd"]
    x["s1"] = therms * EF_GAS_THERM
    x["s2"] = kwh / 1000 * bld["ef"]
    x["co2"] = x["s1"] + x["s2"]
    x["cost"] = v["unit_cost"] * v["qty"] * v["region"]
    x["ira"] = x["cost"] * v["ira_pct"] if v["ira_flag"] == "Yes" else 0
    x["rebate"] = v["reb_unit"] * v["qty"] if v["reb_flag"] == "Yes" else 0
    x["net"] = max(0, x["cost"] - x["ira"] - x["rebate"])
    x["maint"] = x["cost"] * v["maint_pct"]
    x["net_annual"] = x["annual"] - x["maint"]
    x["payback"] = x["net"] / max(x["net_annual"], 1) if x["net_annual"] > 0 else ">50"
    life = v["life"]
    x["npv"] = -x["net"] + x["net_annual"] * (1 - (1 + dr) ** (-life)) / dr
    x["mac"] = (x["net"] - x["net_annual"] * life) / max(x["co2"] * life, 0.1)
    x["brow"] = bld["row"]
    x.update(_irr_values(x["net_annual"], x["net"], life))
    if x["net"] <= 0 or x["net_annual"] <= 0 or x["net_annual"] * life < x["net"]:
        x["irr"] = "n/a"
    else:
        x["irr"] = min(5, max(0, x["irr9"]))
    return x


def _measure_row(ws, r: int, e, sv=None, bld: dict | None = None, dr: float = 0.06) -> dict:
    """One measure row (inputs + live formulas) — phase sheets and the Funded Package.
    With sv/bld given, every formula's result is also saved; returns inputs + results."""
    qty = e.quantity or _unit_quantity(e.ecm, e.building)
    vals = {
        "id": e.ecm.ecm_id, "name": e.ecm.name, "domain": e.ecm.domain,
        "bld": e.building.name,
        "scope": e.ecm.scope_impact.value if e.ecm.scope_impact else "Scope 1 & 2",
        "year": e.implementation_year, "phase": e.recommended_phase,
        "enduse": e.ecm.affected_end_use,
        "demand": "Yes" if e.ecm.affected_end_use in DEMAND_END_USES else "No",
        "kwh": e.elec_kwh_saved, "therms": e.gas_therms_saved,
        "unit_cost": e.ecm.cost_per_unit, "unit": e.ecm.cost_unit, "qty": qty,
        "region": e.ecm.regional_cost_factor,
        "ira_flag": "Yes" if e.ecm.ira_eligible else "No", "ira_pct": e.ecm.ira_credit_pct,
        "reb_flag": "Yes" if e.ecm.common_utility_rebate else "No",
        "reb_unit": e.ecm.typical_rebate_per_unit,
        "maint_pct": e.ecm.annual_maintenance_pct, "life": e.ecm.useful_life_years,
        "note": e.interaction_note or "", "ref": _cost_reference(e, qty),
    }
    f = _row_formulas(r)
    res = _row_values(vals, bld, dr) if bld is not None else {}
    for j, (key, _h, _w, kind) in enumerate(COLS, start=1):
        if kind == "f" and sv is not None and bld is not None:
            cell = sv.put(ws, r, j, f[key], res[key])
        else:
            cell = ws.cell(r, j, f[key] if kind == "f" else vals.get(key, ""))
        if kind == "in":
            _input(cell)
        cell.alignment = Alignment(wrap_text=key in ("note", "ref", "name"), vertical="top")
        fmt = {"energy": USD, "demand_usd": USD, "annual": USD, "cost": USD, "ira": USD,
               "rebate": USD, "net": USD, "maint": USD, "net_annual": USD, "npv": USD,
               "mac": USD, "unit_cost": '"$"#,##0.00', "reb_unit": '"$"#,##0.00',
               "kbtu": NUM, "kwh": NUM, "therms": NUM, "qty": "#,##0.0",
               "co2": T2, "s1": T2, "s2": T2, "ira_pct": PCT, "maint_pct": PCT,
               "irr": PCT, "payback": "0.0"}.get(key)
        if fmt:
            cell.number_format = fmt
    return {**vals, **res}


def _num(x) -> float:
    """SUM semantics: text results (">50", "n/a") count as nothing."""
    return x if isinstance(x, (int, float)) and not isinstance(x, bool) else 0.0


FP = "Funded Package"
ES = "Executive Summary"
TT = "Targets & Totals"                 # target, baseline and portfolio-total calculations
FP_FIRST = 26                       # first measure row on the Funded Package sheet
FP_CELLS = {   # summary cells on the Funded Package sheet (same layout as the DE workbook)
    "budget": "B4", "period": "B5", "gross": "B6", "headroom": "B7", "ira": "B8",
    "rebate": "B9", "grants": "B10", "net": "B11", "co2": "B12", "s1": "B13", "s2": "B14",
    "kbtu": "B15", "target": "B16", "gap": "B17", "share": "B18", "full": "B19", "n": "B20",
    "annual": "B21",
}


def _funded_package_sheet(ws, fp, sv, blds, dr, tv) -> dict:
    """Gross-budget funded package: live formulas over the funded measures' re-run values
    (same FundedPackage object as the app and memo). tv = saved Targets & Totals values.
    Returns the saved summary values and the measure rows."""
    from src.budget import short_id
    from src.output.excel_workbook import _highlight, _write_header_row

    ws["A1"] = f"Funded Package — ${fp.budget_gross:,.0f} gross budget · {fp.budget_period}"
    ws["A1"].font = Font(bold=True, size=13)
    ws["A2"] = ("Budget is a gross installed-cost ceiling. Estimated IRA tax credits and utility "
                "rebates are shown separately and do not expand it. Savings are recalculated with "
                "only the funded measures, with their interactions — lower than the full roadmap "
                "by design. The Phase sheets still show the full technical opportunity."
                + (f" {fp.planning_note}" if fp.planning_note else ""))
    ws["A2"].alignment = Alignment(wrap_text=True, vertical="top")
    ws.merge_cells("A2:H2")
    ws.row_dimensions[2].height = text_height(ws["A2"].value, 105)

    n = len(fp.funded_measures)
    last = FP_FIRST + max(n, 1) - 1
    rng = lambda k: f"{C[k]}{FP_FIRST}:{C[k]}{last}"   # noqa: E731
    tt = _q(TT)
    _write_header_row(ws, FP_FIRST - 1, [h for _, h, _, _ in COLS])
    rows = [_measure_row(ws, FP_FIRST + i, a, sv, blds[a.building.name], dr)
            for i, a in enumerate(fp.funded_measures)]
    S = lambda k: sum(_num(x[k]) for x in rows)        # noqa: E731
    v = {"budget": fp.budget_gross, "gross": S("cost"), "ira": S("ira"), "co2": S("co2"),
         "s1": S("s1"), "s2": S("s2"), "kbtu": S("kbtu"), "annual": S("annual")}
    v["headroom"] = v["budget"] - v["gross"]
    v["grants"] = v["gross"] - S("net")
    v["rebate"] = v["grants"] - v["ira"]
    v["net"] = max(0, v["gross"] - v["grants"])
    v["target"] = tv["C11"] + tv["C12"]
    v["gap"] = max(0, tv["C11"] - v["s1"]) + max(0, tv["C12"] - v["s2"])
    v["share"] = ((min(v["s1"], tv["C11"]) + min(v["s2"], tv["C12"])) / v["target"]
                  if v["target"] > 0 else 1)
    v["full"] = tv["E25"] + tv["E26"] + tv["E27"]
    v["n"] = n
    summary = [
        ("budget", "Capital budget (gross $)", fp.budget_gross, USD),
        ("period", "Budget period", fp.budget_period, None),
        ("gross", "Funded gross cost", f"=SUM({rng('cost')})", USD),
        ("headroom", "Remaining headroom", "=B4-B6", USD),
        ("ira", "Estimated IRA tax credits (separate)", f"=SUM({rng('ira')})", USD),
        ("rebate", "Estimated utility rebates (separate)", "=B10-B8", USD),
        ("grants", "Estimated incentives total", f"=B6-SUM({rng('net')})", USD),
        ("net", "Net cost if incentives are realised", "=MAX(0,B6-B10)", USD),
        ("co2", "Funded CO₂ savings (t/yr, with interactions)", f"=SUM({rng('co2')})", T2),
        ("s1", "  Scope 1", f"=SUM({rng('s1')})", T2),
        ("s2", "  Scope 2", f"=SUM({rng('s2')})", T2),
        ("kbtu", "Funded site energy savings (kBtu/yr)", f"=SUM({rng('kbtu')})", NUM),
        ("target", "Planning target reduction, Scope 1 + 2 (t/yr)", f"={tt}!C11+{tt}!C12", T2),
        ("gap", "Remaining target gap (t/yr)",
         f"=MAX(0,{tt}!C11-B13)+MAX(0,{tt}!C12-B14)", T2),
        ("share", "Share of planning target delivered",
         f"=IF(B16>0,(MIN(B13,{tt}!C11)+MIN(B14,{tt}!C12))/B16,1)", PCT),
        ("full", "Full technical roadmap CO₂ (t/yr)", f"={tt}!E25+{tt}!E26+{tt}!E27", T2),
        ("n", "Measures funded", f"=COUNTA({rng('id')})", None),
        ("annual", "Funded annual energy cost savings ($/yr)", f"=SUM({rng('annual')})", USD),
    ]
    for key, label, val, fmt in summary:
        ref = FP_CELLS[key]
        ws[f"A{ref[1:]}"] = label
        ws[f"A{ref[1:]}"].font = Font(bold=True)
        if isinstance(val, str) and val.startswith("="):
            sv.put(ws, int(ref[1:]), 2, val, v[key])
        else:
            ws[ref] = val
        if key == "budget":
            _input(ws[ref], USD)
        elif fmt:
            ws[ref].number_format = fmt
    if fp.headroom < 0:
        _highlight(ws["B7"])

    for j, (_k, _h, w, _kind) in enumerate(COLS, start=1):
        ws.column_dimensions[L(j)].width = w
    ws.column_dimensions["A"].width = 34
    for rr in range(4, 22):
        ws[f"A{rr}"].alignment = Alignment(wrap_text=True, vertical="top")
    for hk in ["brow"] + [f"irr{k}" for k in range(10)]:
        ws.column_dimensions[C[hk]].hidden = True

    r = last + 2
    ws.cell(r, 1, "Deferred measures (inside the budget period, not funded)").font = Font(bold=True, size=11)
    r += 1
    if fp.deferred_measures:
        _write_header_row(ws, r, ["ECM ID", "Measure", "Building", "Gross cost", "MAC ($/t)", "Why"])
        for a in fp.deferred_measures:
            r += 1
            for j, val in enumerate([short_id(a.ecm.ecm_id), a.ecm.name, a.building.name,
                                     a.installed_cost, a.mac,
                                     fp.deferred_reason.get((a.building.name, a.ecm.ecm_id), "")],
                                    start=1):
                c = ws.cell(r, j, val)
                if j in (4, 5):
                    c.number_format = USD
    else:
        ws.cell(r, 1, "None — every measure in the budget period is funded.")
    r += 1
    if fp.out_of_period_count:
        ws.cell(r, 1, f"{fp.out_of_period_count} further measure(s) fall after the budget period "
                      "and appear on the Phase sheets.")
        r += 1
    r += 1
    ws.cell(r, 1, "How measures were prioritised").font = Font(bold=True, size=11)
    ws.cell(r + 1, 1, fp.prioritisation_method).alignment = Alignment(wrap_text=True, vertical="top")
    ws.merge_cells(start_row=r + 1, start_column=1, end_row=r + 1, end_column=8)
    ws.row_dimensions[r + 1].height = text_height(fp.prioritisation_method, 105)
    ws.freeze_panes = "B4"
    page_setup(ws, landscape=True, fit_width=4, title_rows=f"{FP_FIRST - 1}:{FP_FIRST - 1}",
               title_cols="A:B", area=f"A1:{C['ref']}{r + 1}")
    return {"values": v, "rows": rows}


def _budget_scenario_block(es, fp, nr: int, sv, fv: dict) -> int:
    """'Budget Scenario' rows on Targets & Totals, all pulled from the Funded Package sheet."""
    q = _q(FP)
    es.cell(nr, 1, f"Budget Scenario — {fp.budget_period}").font = Font(bold=True, size=11)
    nr += 1
    if fp.planning_note:
        es.cell(nr, 1, fp.planning_note).font = Font(italic=True, size=9)
        nr += 1
    for label, key, fmt in [
        ("Capital budget (gross)", "budget", USD),
        ("Measures funded", "n", None),
        ("Funded gross cost", "gross", USD),
        ("Remaining headroom", "headroom", USD),
        ("Estimated incentives (separate)", "grants", USD),
        ("Funded CO₂ savings (t/yr)", "co2", T2),
        ("Remaining target gap (t/yr)", "gap", T2),
        ("Share of planning target delivered", "share", PCT),
    ]:
        es.cell(nr, 1, label)
        c = sv.put(es, nr, 2, f"={q}!{FP_CELLS[key]}", fv[key])
        if fmt:
            c.number_format = fmt
        nr += 1
    if fp.deferred_measures:
        es.cell(nr, 1, f"{len(fp.deferred_measures)} measure(s) in the budget period deferred — "
                       "see 'Funded Package'.")
        nr += 1
    return nr + 1


def _site_text(port) -> str:
    bs = port.buildings
    if len(bs) == 1:
        b = bs[0]
        place = " ".join(x for x in (b.city, b.zip_code) if x)
        return (f"{b.name} — {place}, {b.state} (eGRID subregion "
                f"{STATE_TO_SUBREGION.get(b.state, 'RFCW')})")
    names = ", ".join(b.name for b in bs[:4]) + (", …" if len(bs) > 4 else "")
    return f"Portfolio of {len(bs)} buildings: {names}"


def _years(recs) -> str:
    ys = sorted({a.implementation_year for a in recs})
    return "—" if not ys else (str(ys[0]) if len(ys) == 1 else f"{ys[0]}–{ys[-1]}")


def _money(x: float) -> str:
    return f"${x:,.0f}"


def _next_steps_text(rm, fp, phase_rows: dict) -> list[str]:
    """Case-specific 'What to do next' bullets, from the same roadmap the app and memo use."""
    from src.budget import short_id
    port = rm.portfolio
    out = []
    lbl = lambda a: f"{short_id(a.ecm.ecm_id)} {a.ecm.name}"      # noqa: E731
    by_cost = lambda recs: sorted(recs, key=lambda a: -a.installed_cost)   # noqa: E731

    def domains(recs):
        d: dict[str, list] = {}
        for a in recs:
            d.setdefault(a.ecm.domain, []).append(a)
        return "; ".join(f"{k} ({len(v)} measure{'s' if len(v) > 1 else ''}, "
                         f"{_money(sum(a.installed_cost for a in v))})"
                         for k, v in sorted(d.items(), key=lambda kv: -sum(a.installed_cost for a in kv[1])))

    if fp is not None:
        f = fp.funded_measures
        out.append(f"Take forward the funded package for approval: {len(f)} measures, "
                   f"{_money(fp.total_gross_cost)} gross in {fp.budget_period}. Bundles by domain: "
                   f"{domains(f)}. Largest items: "
                   + ", ".join(f"{lbl(a)} ({_money(a.installed_cost)})" for a in by_cost(f)[:3]) + ".")
        funded = {(a.building.name, a.ecm.ecm_id) for a in f}
        unf = [a for a in rm.all_ecms if (a.building.name, a.ecm.ecm_id) not in funded]
        txt = (f"Left unfunded by this budget: {len(unf)} measure(s), {_money(sum(a.installed_cost for a in unf))} "
               "gross"
               + (" — mainly " + ", ".join(f"{lbl(a)} ({_money(a.installed_cost)}, phase "
                                           f"{a.recommended_phase})" for a in by_cost(unf)[:3]) if unf else "")
               + f". The package leaves a {fp.target_gap_t:,.1f} tCO₂e/yr gap to the planning target")
        if rm.remaining_gap_tons > 0:
            txt += (f"; even the full roadmap leaves {rm.remaining_scope1_tons + rm.remaining_scope2_tons:,.1f} "
                    "tCO₂e/yr (Scope 1 "
                    f"{rm.remaining_scope1_tons:,.1f}, Scope 2 {rm.remaining_scope2_tons:,.1f})")
        txt += "."
        fit = sorted((a for a in unf if 0 < a.installed_cost <= fp.headroom), key=lambda a: a.mac)
        if fp.headroom > 0 and fit:
            txt += (f" The {_money(fp.headroom)} headroom could cover later-phase "
                    + ", ".join(f"{lbl(a)} ({_money(a.installed_cost)})" for a in fit[:3])
                    + " if brought forward — test that with a fresh app run.")
        if fp.deferred_measures:
            txt += (f" Deferred inside the budget period: "
                    + ", ".join(lbl(a) for a in fp.deferred_measures[:4]) + ".")
        out.append(txt)
    else:
        p1 = next((p for p in rm.phases if p.phase_number == 1), None)
        if p1 and p1.ecms:
            out.append(f"Proposed first phase — status PROPOSED, not funded (no capital budget was entered): "
                       f"Phase 1 {p1.phase_name}, {len(p1.ecms)} measures, "
                       f"{_money(p1.total_installed_cost)} gross, {p1.start_year}–{p1.end_year}. Bundles by "
                       f"domain: {domains(p1.ecms)}. Enter a gross budget in the app to get a funded package.")
        later = [p for p in rm.phases if p.phase_number > 1 and p.ecms]
        if later:
            out.append("Later phases (not yet proposed for approval): "
                       + "; ".join(f"Phase {p.phase_number} {p.phase_name}, {len(p.ecms)} measures, "
                                   f"{_money(p.total_installed_cost)} gross, {p.start_year}–{p.end_year}"
                                   for p in later)
                       + (f". The full roadmap leaves a {rm.remaining_gap_tons:,.1f} tCO₂e/yr gap to the "
                          "planning target." if rm.remaining_gap_tons > 0 else
                          ". The full roadmap meets the planning target."))
    recs = fp.funded_measures if fp is not None else next(
        (p.ecms for p in rm.phases if p.phase_number == 1), [])
    verify = []
    if recs:
        big = by_cost(recs)[0]
        verify.append(f"contractor quotes for the costs (database estimates — largest {lbl(big)}, "
                      f"{_money(big.installed_cost)})")
    inc = (fp.total_estimated_grants if fp is not None
           else sum(a.installed_cost - a.net_cost_after_incentives for a in recs))
    if inc > 0:
        verify.append(f"incentive eligibility for the {_money(inc)} estimated IRA credits and utility rebates "
                      "(most rebates need pre-approval)")
    verify.append(f"the {port.base_year} baseline against 12 months of utility bills")
    verify.append("savings after interactions through an energy audit (ASHRAE Level 2) or interval data")
    if any(a.elec_kwh_saved < 0 for a in rm.all_ecms):
        verify.append("electrical service capacity before the electrification measures")
    if rm.remaining_gap_tons > 0 and rm.gap_closure_options:
        verify.append("how the remaining gap will be closed (options: "
                      + "; ".join(o.split(" — ")[1] if " — " in o else o for o in rm.gap_closure_options[:2]) + ")")
    out.append("Verify before approval: " + "; ".join(verify) + ".")
    return out


def _scenario_ids(rm) -> tuple[str, str]:
    """RE Procurement scenario IDs (funded, full) — the same IDs the app hands off."""
    try:
        from src import procurement_handoff as ph
        full = ph.build_handoff(rm, ph.FULL)["scenario_id"]
        funded = (ph.build_handoff(rm, ph.FUNDED)["scenario_id"]
                  if getattr(rm, "funded_package", None) is not None else "")
        return funded, full
    except Exception:                       # the summary must not fail on the ID
        return "", ""


def _executive_summary(es, rm, fp, fpv, tv, sv, prow, phase_sum, phase_val, by_id) -> None:
    """One-page decision summary: funded package (or proposed first phase) vs full roadmap."""
    port = rm.portfolio
    q, t_ = _q(FP), _q(TT)
    W = {"A": 38, "B": 10, "C": 19, "D": 19, "E": 36}
    for col, w in W.items():
        es.column_dimensions[col].width = w
    total_w = sum(W.values())
    body = Font(size=10)

    def merged(r, text, size=10, bold=False, italic=False, color=None, h_pt=None):
        es.merge_cells(start_row=r, start_column=1, end_row=r, end_column=5)
        c = es.cell(r, 1, text)
        c.font = Font(size=size, bold=bold, italic=italic, color=color)
        c.alignment = Alignment(wrap_text=True, vertical="top")
        es.row_dimensions[r].height = h_pt or text_height(text, total_w, size)
        return c

    merged(1, f"Decarbonization Roadmap — Executive Summary · {port.client_name}", 15, True)
    merged(2, _site_text(port), 11, True)
    an = (rm.locale_details or {}).get("analysis_date", "")
    merged(3, f"Analysis date {an} · Base year {port.base_year} · Target year {port.target_year} · "
              f"{len(port.buildings)} building(s) · US dollars, short tons CO₂e (tCO₂e)")
    merged(4, f"Planning target: {port.target_reduction_pct:.0f}% reduction in Scope 1 and in Scope 2 "
              f"separately by {port.target_year}, from the {port.base_year} baseline — your planning "
              "target (SBTi methodology not applied; reference values on 'Targets & Totals').", bold=True)
    r = 6
    es.cell(r, 1, "Decision summary").font = Font(bold=True, size=12)
    r += 1
    fid, full_id = _scenario_ids(rm)
    p1 = next((p for p in rm.phases if p.phase_number == 1), None)
    if fp is not None:
        col_c = f"Funded package — ${fp.budget_gross:,.0f} gross budget, {fp.budget_period}"
    else:
        col_c = (f"Proposed first phase — Phase 1 {p1.phase_name if p1 else ''}, "
                 f"{p1.start_year if p1 else ''}–{p1.end_year if p1 else ''} · PROPOSED (no budget "
                 "entered; savings as sequenced in the full roadmap)")
    col_d = f"Full technical roadmap — all phases, {_years(rm.all_ecms)}"
    hdr = ["Figure", "Units", col_c, col_d, "Scope and basis"]
    from src.output.excel_workbook import _write_header_row
    _write_header_row(es, r, hdr)
    for j in range(1, 6):
        es.cell(r, j).alignment = Alignment(wrap_text=True, vertical="top", horizontal="center")
        es.cell(r, j).font = Font(bold=True, size=10)
    es.row_dimensions[r].height = max(text_height(col_c, W["C"] * 0.85, 10), text_height(col_d, W["D"] * 0.85, 10))
    r += 1
    first = r
    rows_at: dict[str, int] = {}

    full = {"n": sum(len(v) for v in prow.values()), "gross": tv["B17"], "inc": tv["B18"], "net": tv["B19"],
            "annual": tv["B20"], "s1": phase_val("s1"), "s2": phase_val("s2"), "co2": phase_val("co2"),
            "gap": tv["F11"] + tv["F12"]}
    tgt = tv["C11"] + tv["C12"]
    share = lambda s1, s2: (min(s1, tv["C11"]) + min(s2, tv["C12"])) / tgt if tgt > 0 else 1   # noqa: E731
    full["share"] = share(full["s1"], full["s2"])
    if fp is not None:
        fv = fpv["values"]
        C_ = {"n": (f"={q}!B20", fv["n"]), "gross": (f"={q}!B6", fv["gross"]),
              "inc": (f"={q}!B10", fv["grants"]), "net": (f"={q}!B11", fv["net"]),
              "annual": (f"={q}!B21", fv["annual"]), "s1": (f"={q}!B13", fv["s1"]),
              "s2": (f"={q}!B14", fv["s2"]), "co2": (f"={q}!B12", fv["co2"]),
              "gap": (f"={q}!B17", fv["gap"]), "share": (f"={q}!B18", fv["share"]),
              "headroom": (f"={q}!B7", fv["headroom"])}
        years_c = _years(fp.funded_measures)
    else:
        v1 = {k: phase_val(k, 1) for k in ("cost", "ira", "rebate", "net", "annual", "s1", "s2", "co2")}
        gap1 = max(0, tv["C11"] - v1["s1"]) + max(0, tv["C12"] - v1["s2"])
        C_ = {"n": (f"={t_}!B25", len(prow[1])), "gross": (f"={phase_sum('cost', 1)}", v1["cost"]),
              "inc": (f"={phase_sum('ira', 1)}+{phase_sum('rebate', 1)}", v1["ira"] + v1["rebate"]),
              "net": (f"={phase_sum('net', 1)}", v1["net"]), "annual": (f"={phase_sum('annual', 1)}", v1["annual"]),
              "s1": (f"={phase_sum('s1', 1)}", v1["s1"]), "s2": (f"={phase_sum('s2', 1)}", v1["s2"]),
              "co2": (f"={phase_sum('co2', 1)}", v1["co2"]), "gap": (None, gap1),
              "share": (None, share(v1["s1"], v1["s2"]))}
        years_c = _years(p1.ecms if p1 else [])
    D_ = {"n": (f"={t_}!B25+{t_}!B26+{t_}!B27", full["n"]), "gross": (f"={t_}!B17", full["gross"]),
          "inc": (f"={t_}!B18", full["inc"]), "net": (f"={t_}!B19", full["net"]),
          "annual": (f"={t_}!B20", full["annual"]), "s1": (f"={phase_sum('s1')}", full["s1"]),
          "s2": (f"={phase_sum('s2')}", full["s2"]), "co2": (f"={phase_sum('co2')}", full["co2"]),
          "gap": (f"={t_}!F11+{t_}!F12", full["gap"]), "share": (None, full["share"])}
    budget_note = "; the budget is a gross ceiling" if fp is not None else ""
    lines = [
        ("id", "Scenario ID (RE Procurement handoff)", "ID", None, None, "Same IDs as the app's RE Procurement page"),
        ("n", "Measures", "count", None, None, "Measures in each column"),
        ("years", "Implementation years", "years", None, None, "Years the measures are installed (model output)"),
        ("base", "Baseline emissions, Scope 1 + 2", "tCO₂e/yr", None, None,
         f"{port.base_year} baseline: on-site gas + grid electricity (location-based)"),
        ("tgt", "Planning-target reduction required", "tCO₂e/yr", None, None,
         f"{port.target_reduction_pct:.0f}% of each scope's {port.base_year} baseline"),
        ("gross", "Gross capex", "$", None, None, "Installed cost before incentives" + budget_note),
        ("inc", "Estimated incentives", "$", None, None,
         "IRA tax credits + utility rebates — estimates, not quotes; not added to any budget"),
        ("net", "Net capex if incentives are realised", "$", None, None, "Gross capex − estimated incentives"),
        ("annual", "Annual energy cost savings", "$/yr", None, None,
         "Energy + demand-charge savings at current tariffs, after interactions"
         + ("; funded package re-run on its own" if fp is not None else "")),
        ("s1", "Annual emissions reduction — Scope 1", "tCO₂e/yr", None, None,
         "On-site natural gas combustion, with all measures in place"),
        ("s2", "Annual emissions reduction — Scope 2", "tCO₂e/yr", None, None,
         "Grid electricity, location-based (EPA eGRID subregion factor); excludes RE procurement"),
        ("co2", "Annual emissions reduction — Scope 1 + 2", "tCO₂e/yr", None, None, "Scope 1 + Scope 2"),
        ("gap", "Remaining planning-target gap", "tCO₂e/yr", None, None,
         "Sum of per-scope shortfalls; a surplus in one scope does not offset the other"),
        ("share", "Share of planning target delivered", "%", None, None,
         "Each scope counted up to its own target"),
    ]
    if fp is not None:
        lines.append(("headroom", "Budget headroom", "$", None, None, "Gross budget − funded gross capex"))
    fmt = {"n": "0", "base": "#,##0.0", "tgt": "#,##0.0", "gross": USD, "inc": USD, "net": USD, "annual": USD,
           "s1": "#,##0.0", "s2": "#,##0.0", "co2": "#,##0.0", "gap": "#,##0.0", "share": "0%", "headroom": USD}
    for key, label, unit, _a, _b, basis in lines:
        rows_at[key] = r
        es.cell(r, 1, label).font = Font(size=10, bold=key in ("gross", "co2", "gap"))
        es.cell(r, 2, unit).font = body
        es.cell(r, 2).alignment = Alignment(vertical="top")
        e = es.cell(r, 5, basis)
        e.font = Font(size=9, italic=True)
        e.alignment = Alignment(wrap_text=True, vertical="top")
        es.cell(r, 1).alignment = Alignment(wrap_text=True, vertical="top")
        es.row_dimensions[r].height = max(text_height(basis, W["E"], 9), text_height(label, W["A"], 10))
        for col, src in ((3, C_), (4, D_)):
            if key == "id":
                es.cell(r, col, (fid or "—") if col == 3 and fp is not None else
                        ("— (not a handoff scenario)" if col == 3 else (full_id or "—")))
            elif key == "years":
                es.cell(r, col, years_c if col == 3 else _years(rm.all_ecms))
            elif key == "base":
                sv.put(es, r, col, f"={t_}!B4", tv["B4"])
            elif key == "tgt":
                sv.put(es, r, col, f"={t_}!C11+{t_}!C12", tgt)
            elif key == "headroom" and col == 4:
                es.cell(r, col, "n/a")
            else:
                f, v = src[key]
                if f is not None:
                    sv.put(es, r, col, f, v)
                else:
                    cs1, cs2 = f"{L(col)}{rows_at['s1']}", f"{L(col)}{rows_at['s2']}"
                    if key == "gap":
                        sv.put(es, r, col, f"=MAX(0,{t_}!C11-{cs1})+MAX(0,{t_}!C12-{cs2})", v)
                    else:   # share
                        sv.put(es, r, col, f"=IF({L(col)}{rows_at['tgt']}>0,(MIN({cs1},{t_}!C11)+"
                                           f"MIN({cs2},{t_}!C12))/{L(col)}{rows_at['tgt']},1)", v)
            c = es.cell(r, col)
            c.font = Font(size=10, bold=key in ("gross", "co2", "gap"))
            c.alignment = Alignment(horizontal="right", vertical="top", wrap_text=key == "id")
            if key in fmt:
                c.number_format = fmt[key]
        r += 1
    if fp is not None and fp.target_gap_t > 0:
        from src.output.excel_workbook import _highlight
        _highlight(es.cell(rows_at["gap"], 3))
    r += 1
    es.cell(r, 1, "What to do next — specific to this case, written at export "
                  "(re-run the app after changing inputs)").font = Font(bold=True, size=12)
    es.merge_cells(start_row=r, start_column=1, end_row=r, end_column=5)
    r += 1
    for k, s in enumerate(_next_steps_text(rm, fp, prow), start=1):
        merged(r, f"{k}. {s}")
        r += 1
    r += 1
    es.cell(r, 1, "How to read this workbook").font = Font(bold=True, size=12)
    r += 1
    merged(r, "Values are live formulas. Each also stores the result saved at export from the same "
              "calculation as the app and the executive memo, so the file reads correctly before Excel "
              "recalculates (for example in Protected View).", 9, italic=True)
    r += 1
    merged(r, "Recalculates in Excel: tariffs, consumption and grid factors (Building Profiles); unit costs, "
              "quantities and incentive terms (phase sheets and Funded Package); discount rate and the "
              "planning-target % (Assumptions & Methodology).", 9, italic=True)
    r += 1
    merged(r, "Needs a fresh app run: which measures are selected or funded, savings after interactions, "
              "phases and implementation years, the budget allocation, the MAC ranking and the text of "
              "'What to do next'.", 9, italic=True)
    es.sheet_view.showGridLines = False
    page_setup(es, landscape=False, fit_height=1, area=f"A1:E{r}", center=True,
               margins=(0.45, 0.45, 0.5, 0.55))
    es.freeze_panes = None
    _ = first, by_id


def generate_us_workbook(roadmap: DecarbRoadmap, output_path: str) -> str:
    from src.output.excel_workbook import _apply_brand, _highlight, _write_header_row

    rm, port = roadmap, roadmap.portfolio
    fp = getattr(rm, "funded_package", None)
    sv = SavedValues()
    dr = port.discount_rate
    wb = Workbook()
    wb.remove(wb.active)
    ws_es = wb.create_sheet(ES)
    ws_tt = wb.create_sheet(TT)
    ws_bp = wb.create_sheet(BP)
    ws_ph = {n: wb.create_sheet(t) for n, t in PHASE_TABS.items()}
    ws_mac = wb.create_sheet("MAC Curve Data")
    ws_tr = wb.create_sheet("Emissions Trajectory")
    ws_fs = wb.create_sheet("Financial Summary")
    ws_in = wb.create_sheet("Interaction Notes")
    ws_as = wb.create_sheet(ASSUMP)

    # ── Assumptions reference table ────────────────────────────────────
    ws_as["A1"] = "Assumptions & Methodology"
    ws_as["A1"].font = Font(bold=True, size=13)
    ws_as["A2"] = ("Reference table — values in shaded cells are inputs (here, on Building "
                   "Profiles and in the phase sheets). Every formula references them.")
    params = [
        ("KBTU_PER_KWH", "kBtu per kWh", 3.412, "", "Unit conversion"),
        ("KBTU_PER_THERM", "kBtu per therm", 100.0, "", "Unit conversion"),
        ("EF_GAS_THERM", "Natural gas emission factor", 0.00531, "tCO₂e/therm", "EPA GHG emission factors"),
        ("DEMAND_LOAD_FACTOR", "Load factor for demand savings", 0.3, "",
         "Veridis assumption: kW reduction = kWh saved / (8,760 h × load factor)"),
        ("DISCOUNT_RATE", "Discount rate", port.discount_rate, "", "Portfolio input (Veridis default 6%)"),
        ("BASE_YEAR", "Base year", port.base_year, "year", "Portfolio input"),
        ("TARGET_YEAR", "Target year", port.target_year, "year", "Portfolio input"),
        ("TARGET_PCT", "Reduction target (per scope)", port.target_reduction_pct / 100, "", "Portfolio input"),
    ]
    _write_header_row(ws_as, 4, ["Parameter", "Value", "Unit", "Source", "Name"])
    for i, (nm, label, val, unit, src) in enumerate(params, start=5):
        ws_as.cell(i, 1, label)
        _input(ws_as.cell(i, 2, val), PCT if nm in ("DISCOUNT_RATE", "TARGET_PCT", "DEMAND_LOAD_FACTOR")
               else ("0.00000" if isinstance(val, float) and val < 0.01 else None))
        ws_as.cell(i, 3, unit)
        ws_as.cell(i, 4, src)
        ws_as.cell(i, 5, nm)
        _name(wb, nm, ASSUMP, f"$B${i}")
    r = 6 + len(params)
    ws_as.cell(r, 1, "Methodology").font = Font(bold=True, size=11)
    r += 1
    method = [
        ("Benchmark", "ASHRAE 90.1-2022 / CBECS 2018 median site EUI by building type"),
        ("Emission factors", "EPA eGRID 2022 subregion factor per building (Building Profiles); "
                             "natural gas 0.00531 tCO₂e/therm"),
        ("Energy accounting", "Baseline split into end use × fuel (CBECS shares matched to metered gas "
                              "and electricity). Measures act in order (efficiency → electrification "
                              "→ on-site generation; cost-effective first) on the energy remaining "
                              "after earlier measures; niche measures (exit signs, stairwells, "
                              "server rooms…) act only on their share of the end use; controls "
                              "families are capped. Total savings can never exceed the baseline."),
        ("Electrification", "Heat pumps remove the gas load they replace and add electricity at the "
                            "seasonal COP (ASHP 2.5, GSHP 3.5, HPWH 3.0; lower in cold climates) — "
                            "kWh saved is negative"),
        ("Measure screening", "Kept if it saves ≥ 0.1 tCO₂e/yr after interactions and pays back "
                              "within its useful life (electrification exempt — it is a Scope 1 "
                              "lever); gas CHP, storage, fleet and water-only measures not credited"),
        ("CO₂ per measure", "Fuel-specific: therms × 0.00531 tCO₂e (Scope 1) + kWh × the building's "
                            "eGRID factor (Scope 2)"),
        ("Costs", "ECM database v1.0 unit costs (RSMeans-based) × estimated quantity × regional factor. "
                  "Quantities: roof/wall/window areas from floor area and floors (square footprint, "
                  "13 ft floors, 30% glazing); devices per 1,000 sf; plant measures one per 100,000 sf; "
                  "PV sized from delivered kWh (1,300 kWh/kWdc)"),
        ("Incentives", "IRA ITC % on installed cost where eligible; utility rebate per unit"),
        ("Financials", "Constant annual savings: NPV over useful life, IRR by Newton iteration (capped at 500%), "
                       "payback = net cost / net annual savings; MAC = (net cost − lifetime net "
                       "savings) / lifetime CO₂ (undiscounted)"),
        ("Phase & year", "Model output (by payback at generation); not recalculated when inputs change"),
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
        ws_as.merge_cells(start_row=r, start_column=2, end_row=r, end_column=5)
        ws_as.row_dimensions[r].height = text_height(v, 104)
        r += 1
    for col, w in zip("ABCDE", [34, 14, 12, 60, 18]):
        ws_as.column_dimensions[col].width = w
    ws_as["A2"].alignment = Alignment(wrap_text=True, vertical="top")
    ws_as.merge_cells("A2:E2")
    ws_as.row_dimensions[2].height = text_height(ws_as["A2"].value, 138)
    page_setup(ws_as, landscape=False, area=f"A1:E{r}")

    # ── Building Profiles: inputs + baseline formulas ──────────────────
    bp_hdr = ["Building", "Type", "Climate Zone", "State", "eGRID subregion",
              "Grid factor (tCO₂e/MWh)", "Area (sf)", "Electricity (kWh)", "Gas (therms)",
              "Other fuels (kBtu)", "Electricity rate ($/kWh)", "Gas rate ($/therm)",
              "Peak demand (kW)", "Demand charge ($/kW-mo)",
              "Scope 2 — electricity (t)", "Scope 1 — gas (t)", "Total CO₂ (t)", "Total kBtu",
              "CO₂ per kBtu (t)", "Scope 1 share", "Site EUI (kBtu/sf)", "CBECS median EUI",
              "Annual energy cost ($)"]
    _write_header_row(ws_bp, 1, bp_hdr)
    blds: dict[str, dict] = {}
    bp_tot = {"O": 0.0, "P": 0.0, "W": 0.0}
    for i, (b, n) in enumerate(zip(port.buildings, rm.normalized_buildings), start=2):
        sub = STATE_TO_SUBREGION.get(b.state, "RFCW")
        static = [b.name, b.building_type.value, b.climate_zone.value, b.state, sub]
        for j, v in enumerate(static, start=1):
            ws_bp.cell(i, j, v)
        ef = EGRID_SUBREGIONS[sub]["ef"]
        inputs = [ef, b.gross_area_sf, b.electricity_kwh,
                  b.natural_gas_therms, n.other_kbtu, b.electricity_rate, b.gas_rate,
                  b.peak_demand_kw or 0, b.demand_charge]
        for j, v in enumerate(inputs, start=6):
            _input(ws_bp.cell(i, j, v), "0.000" if j in (6, 11) else (NUM if j in (7, 8, 9, 10, 13) else "0.00"))
        blds.setdefault(b.name, {"row": i - 1, "elec_rate": b.electricity_rate, "gas_rate": b.gas_rate,
                                 "demand_charge": b.demand_charge, "ef": ef})
        o = b.electricity_kwh / 1000 * ef
        pp = b.natural_gas_therms * EF_GAS_THERM
        q = o + pp
        rr = b.electricity_kwh * KBTU_PER_KWH + b.natural_gas_therms * KBTU_PER_THERM + n.other_kbtu
        w = b.electricity_kwh * b.electricity_rate + b.natural_gas_therms * b.gas_rate + \
            (b.peak_demand_kw or 0) * b.demand_charge * 12
        for col, f, val, fmt in [
                (15, f"=H{i}/1000*F{i}", o, T2), (16, f"=I{i}*EF_GAS_THERM", pp, T2),
                (17, f"=O{i}+P{i}", q, T2), (18, f"=H{i}*KBTU_PER_KWH+I{i}*KBTU_PER_THERM+J{i}", rr, NUM),
                (19, f"=IF(R{i}>0,Q{i}/R{i},0)", q / rr if rr > 0 else 0, "0.000000000"),
                (20, f"=IF(Q{i}>0,P{i}/Q{i},0)", pp / q if q > 0 else 0, PCT),
                (21, f"=R{i}/G{i}", rr / b.gross_area_sf, "0.0"),
                (23, f"=H{i}*K{i}+I{i}*L{i}+M{i}*N{i}*12", w, USD)]:
            sv.put(ws_bp, i, col, f, val).number_format = fmt
        ws_bp.cell(i, 22, n.cbecs_median_eui)
        bp_tot["O"] += o
        bp_tot["P"] += pp
        bp_tot["W"] += w
    nb = len(port.buildings) + 1
    for col, nm in (("A", "BLD_NAMES"), ("K", "BLD_ELEC_RATE"), ("L", "BLD_GAS_RATE"),
                    ("N", "BLD_DEMAND_CHARGE"), ("F", "BLD_GRID_EF")):
        _name(wb, nm, BP, f"${col}$2:${col}${nb}")
    for j, w in enumerate([22, 12, 18, 14, 10, 11, 11, 13, 11, 11, 10, 10, 10, 11, 11, 11, 11, 13, 13, 9, 9, 10, 14], start=1):
        ws_bp.column_dimensions[L(j)].width = w
    ws_bp.freeze_panes = "B2"
    page_setup(ws_bp, landscape=True, fit_width=2, title_rows="1:1", title_cols="A:A",
               area=f"A1:W{nb}")

    # ── Phase sheets ───────────────────────────────────────────────────
    locs: dict[int, tuple[str, int]] = {}
    prow: dict[int, list[dict]] = {}          # phase → saved row results
    by_id: dict[int, dict] = {}
    for n, ws in ws_ph.items():
        _write_header_row(ws, 1, [h for _, h, _, _ in COLS])
        ws.freeze_panes = "C2"
        ecms = sorted(next((p.ecms for p in rm.phases if p.phase_number == n), []),
                      key=lambda e: e.simple_payback_years)
        prow[n] = []
        for i, e in enumerate(ecms):
            r = 2 + i
            x = _measure_row(ws, r, e, sv, blds[e.building.name], dr)
            prow[n].append(x)
            by_id[id(e)] = x
            locs[id(e)] = (PHASE_TABS[n], r)
        for j, (_k, _h, w, _kind) in enumerate(COLS, start=1):
            ws.column_dimensions[L(j)].width = w
        for hk in ["brow"] + [f"irr{k}" for k in range(10)]:
            ws.column_dimensions[C[hk]].hidden = True
        page_setup(ws, landscape=True, fit_width=3, title_rows="1:1", title_cols="A:B",
                   area=f"A1:{C['ref']}{max(2, 1 + len(ecms))}")

    allrows = [x for n in PHASE_TABS for x in prow[n]]

    def phase_sum(key: str, n: int | None = None) -> str:
        tabs = [PHASE_TABS[n]] if n else PHASE_TABS.values()
        return "+".join(f"SUM({_q(t)}!{C[key]}2:{C[key]}{MAXR})" for t in tabs)

    def phase_val(key: str, n: int | None = None) -> float:
        return sum(_num(x[key]) for x in (prow[n] if n else allrows))

    def phase_sumifs(key: str, year_ref: str) -> str:
        return "+".join(f"SUMIFS({_q(t)}!{C[key]}2:{C[key]}{MAXR},"
                        f"{_q(t)}!{C['year']}2:{C['year']}{MAXR},\"<=\"&{year_ref})"
                        for t in PHASE_TABS.values())

    def year_val(key: str, y: int, rows=None) -> float:
        return sum(_num(x[key]) for x in (allrows if rows is None else rows) if x["year"] <= y)

    # ── Targets & Totals (baseline, per-scope targets, portfolio totals) ──
    tt = ws_tt
    tv: dict[str, float] = {}
    tt.merge_cells("A1:F1")
    tt["A1"] = f"Targets & Totals — {port.client_name}"
    tt["A1"].font = Font(bold=True, size=14)
    tt.merge_cells("A2:F2")
    tt["A2"] = (f"{len(port.buildings)} building(s) | Base year: {port.base_year} | Target year: "
                f"{port.target_year} | Values are live formulas — inputs on Building Profiles, "
                f"the phase sheets and '{ASSUMP}'")
    tt["A2"].alignment = Alignment(wrap_text=True, vertical="top")
    tt.row_dimensions[2].height = text_height(tt["A2"].value, 120)
    tt["A4"], tt["A5"], tt["A6"] = "Baseline CO₂ (tCO₂e/yr)", "  — Scope 1 (gas)", "  — Scope 2 (electricity)"
    tv["B5"], tv["B6"] = bp_tot["P"], bp_tot["O"]
    tv["B4"] = tv["B5"] + tv["B6"]
    sv.put(tt, 5, 2, f"=SUM({_q(BP)}!P2:P{nb})", tv["B5"])
    sv.put(tt, 6, 2, f"=SUM({_q(BP)}!O2:O{nb})", tv["B6"])
    sv.put(tt, 4, 2, "=B5+B6", tv["B4"])
    tgt = port.target_reduction_pct / 100
    tt["A7"] = "Target reduction (per scope)"
    sv.put(tt, 7, 2, "=TARGET_PCT", tgt)
    tt["A8"] = "Achieved reduction (combined)"
    sv.put(tt, 8, 2, f"=MIN(1,({phase_sum('co2')})/B4)", min(1, phase_val("co2") / tv["B4"]))
    for c in ("B4", "B5", "B6"):
        tt[c].number_format = "#,##0.0"
    tt["B7"].number_format = tt["B8"].number_format = PCT
    _write_header_row(tt, 10, ["Scope", "Baseline (t)", "Target reduction (t)", "Achieved (t)",
                               "Achieved %", "Gap (t)"])
    for r, (lab, base, col) in ((11, ("Scope 1 (gas)", "B5", "s1")),
                                (12, ("Scope 2 (electricity)", "B6", "s2"))):
        b_ = tv[base]
        tv[f"C{r}"] = b_ * tgt
        tv[f"D{r}"] = min(phase_val(col), b_)
        tv[f"F{r}"] = max(0, tv[f"C{r}"] - tv[f"D{r}"])
        tt[f"A{r}"] = lab
        sv.put(tt, r, 2, f"={base}", b_)
        sv.put(tt, r, 3, f"=B{r}*TARGET_PCT", tv[f"C{r}"])
        sv.put(tt, r, 4, f"=MIN({phase_sum(col)},B{r})", tv[f"D{r}"])
        sv.put(tt, r, 5, f"=IF(B{r}>0,D{r}/B{r},0)", tv[f"D{r}"] / b_ if b_ > 0 else 0)
        sv.put(tt, r, 6, f"=MAX(0,C{r}-D{r})", tv[f"F{r}"])
        for c in "BCDF":
            tt[f"{c}{r}"].number_format = "#,##0.0"
        tt[f"E{r}"].number_format = PCT
    tt["A13"] = "Target gap"
    gap = tv["F11"] + tv["F12"]
    sv.put(tt, 13, 2, '=IF(F11+F12>0,TEXT((F11+F12)/B4,"0.0%")&" ("&TEXT(F11+F12,"#,##0.0")&'
                      '" tCO₂e/yr) — implementation barriers and recommended actions below",'
                      '"No gap — Scope 1 and Scope 2 targets both achieved")',
           (f"{gap / tv['B4'] * 100:.1f}% ({gap:,.1f} tCO₂e/yr) — implementation barriers and "
            "recommended actions below") if gap > 0 else "No gap — Scope 1 and Scope 2 targets both achieved")
    if rm.remaining_gap_tons > 0:
        _highlight(tt["B13"])
    tt["A15"] = "Target used"
    tt["B15"] = target_basis(rm)["summary"]
    tt["A14"] = "SBTi company category"
    tt["B14"] = f"{port.sbti_category.value} — {sbti_required_targets(port.sbti_category)}"
    for c in ("B14", "B15"):
        tt[c].alignment = Alignment(wrap_text=True, vertical="top")
        tt.merge_cells(f"{c}:F{c[1:]}")
        tt.row_dimensions[int(c[1:])].height = text_height(tt[c].value, 80)
    tt["A16"] = "Financial Overview"
    tt["A16"].font = Font(bold=True, size=11)
    fin_v = [phase_val("cost"), phase_val("ira") + phase_val("rebate"), phase_val("net"),
             phase_val("annual"), phase_val("npv")]
    fin_v.append(fin_v[2] / fin_v[3] if fin_v[3] > 0 else ">50")
    fin = [("Total installed cost", f"={phase_sum('cost')}"),
           ("IRA credits + utility rebates", f"={phase_sum('ira')}+{phase_sum('rebate')}"),
           ("Total net cost (after incentives)", f"={phase_sum('net')}"),
           ("Annual $ savings", f"={phase_sum('annual')}"),
           ("Portfolio NPV (sum of measures, useful life)", f"={phase_sum('npv')}"),
           ("Portfolio simple payback (yrs)", '=IF(B20>0,B19/B20,">50")')]
    for k, ((lab, f), val) in enumerate(zip(fin, fin_v), start=17):
        tt[f"A{k}"] = lab
        sv.put(tt, k, 2, f, val).number_format = USD if k < 22 else "0.0"
        tv[f"B{k}"] = val
    _write_header_row(tt, 24, ["Phase", "ECMs", "Net Cost", "Annual Savings", "CO₂ Reduction (t)", "Payback (yrs)"])
    for k, (n, tab) in enumerate(PHASE_TABS.items(), start=25):
        name = next((p.phase_name for p in rm.phases if p.phase_number == n), "")
        tt[f"A{k}"] = f"Phase {n}: {name}"
        nc, an_, co = phase_val("net", n), phase_val("annual", n), phase_val("co2", n)
        tv[f"E{k}"] = co
        sv.put(tt, k, 2, f"=COUNTA({_q(tab)}!A2:A{MAXR})", len(prow[n]))
        sv.put(tt, k, 3, f"={phase_sum('net', n)}", nc).number_format = USD
        sv.put(tt, k, 4, f"={phase_sum('annual', n)}", an_).number_format = USD
        sv.put(tt, k, 5, f"={phase_sum('co2', n)}", co).number_format = "#,##0.0"
        sv.put(tt, k, 6, f'=IF(D{k}>0,C{k}/D{k},">50")', nc / an_ if an_ > 0 else ">50").number_format = "0.0"
    nr = 29
    tt.cell(nr, 1, "SBTi reference — informational, not applied").font = Font(bold=True, size=11)
    cmp = rm.sbti_target_comparison
    for k, row in enumerate([
        ("Framework", "V1.3.1 (" + cmp["v1"]["status"] + ")", "V2.0 (" + cmp["v2"]["status"] + ")"),
        ("Reference by target year", f"{cmp['v1']['total_required_pct']:.0f}% (ACA 4.2%/yr, reference)",
         "Not computed — no annual rate stated"),
        ("Source", cmp["v1"]["source"], cmp["v2"]["source"]),
        ("Scope treatment", cmp["v1"]["scope_treatment"], cmp["v2"]["scope_treatment"]),
    ], start=nr + 1):
        for j, v in enumerate(row, start=1):
            tt.cell(k, j, v).alignment = Alignment(wrap_text=True, vertical="top")
        tt.merge_cells(start_row=k, start_column=3, end_row=k, end_column=6)
        tt.row_dimensions[k].height = max(text_height(row[1], 18), text_height(row[2], 56))
    nr += 5

    # ── Funded package (needs the targets above) ───────────────────────
    fpv = None
    if fp is not None:
        fpv = _funded_package_sheet(wb.create_sheet(FP, 1), fp, sv, blds, dr, tv)
        nr = _budget_scenario_block(tt, fp, nr, sv, fpv["values"])

    def block(title: str, lines: list[str]):
        nonlocal nr
        tt.cell(nr, 1, title).font = Font(bold=True, size=11)
        nr += 1
        for ln in lines:
            tt.cell(nr, 1, ln).alignment = Alignment(wrap_text=True, vertical="top")
            tt.merge_cells(start_row=nr, start_column=1, end_row=nr, end_column=6)
            tt.row_dimensions[nr].height = text_height(ln, 120)
            nr += 1
        nr += 1

    if rm.remaining_gap_tons > 0:
        bl = rm.barriers_and_levers
        block("Gap Closure — Implementation Barriers & Levers",
              [f"Lever: {x}" for x in bl.get("levers_deployed", [])]
              + [f"Barrier: {x}" for x in bl.get("barriers", [])]
              + [f"Planned action: {x}" for x in bl.get("planned_actions", [])]
              + [f"Option: {x}" for x in rm.gap_closure_options])
    if rm.neutralization_schedule:
        block("SBTi V2.0 Ongoing-Emissions Responsibility (Category A, informational)",
              [rm.neutralization_schedule["note"]])
    block("SBTi V2.0 Transition Plan",
          ["This roadmap serves as the Scope 1 and Scope 2 building emissions component of your "
           "SBTi V2.0 transition plan. It should be integrated with your broader corporate "
           "transition plan covering Scope 3 and other emission sources."])
    for col, w in zip("ABCDEF", [40, 18, 18, 16, 14, 14]):
        tt.column_dimensions[col].width = w
    page_setup(tt, landscape=False, area=f"A1:F{nr}")

    # ── Emissions Trajectory ───────────────────────────────────────────
    tr = ws_tr
    es_ = _q(TT)
    years = list(range(port.base_year, port.target_year + 1))
    target_end = tv["B4"] * (1 - tgt)
    hdr = ["Year", "Scope 1 (t)", "Scope 2 (t)", "Projected emissions — full technical roadmap",
           f"Baseline ({port.base_year})", None,
           "SBTi ACA reference (4.2%/yr, informational)", "Reduction %", "Annual energy cost ($)",
           "Cumulative investment ($)", "Funded package — Scope 1 (t)", "Funded package — Scope 2 (t)",
           (f"Projected emissions — funded package (${fp.budget_gross:,.0f} budget)" if fp is not None
            else "Projected emissions — funded package (no budget entered)"),
           "Reduction installed that year — full roadmap (tCO₂e/yr)"]
    _write_header_row(tr, 1, [h or "" for h in hdr])
    sv.put(tr, 1, 6, f'="Planning target path → "&TEXT({es_}!$B$4*(1-TARGET_PCT),"#,##0.0")&'
                     f'" tCO₂e/yr in "&TARGET_YEAR',
           f"Planning target path → {target_end:,.1f} tCO₂e/yr in {port.target_year}")
    fprows = fpv["rows"] if fpv else []
    fp_last = FP_FIRST + max(len(fprows), 1) - 1
    prev_d = None
    traj = {}
    for i, y in enumerate(years, start=2):
        b_ = max(0, tv["B5"] - year_val("s1", y))
        c_ = max(0, tv["B6"] - year_val("s2", y))
        d_ = b_ + c_
        traj[y] = d_
        tr[f"A{i}"] = y
        sv.put(tr, i, 2, f"=MAX(0,{es_}!$B$5-({phase_sumifs('s1', f'A{i}')}))", b_)
        sv.put(tr, i, 3, f"=MAX(0,{es_}!$B$6-({phase_sumifs('s2', f'A{i}')}))", c_)
        sv.put(tr, i, 4, f"=B{i}+C{i}", d_)
        sv.put(tr, i, 5, f"={es_}!$B$4", tv["B4"])
        sv.put(tr, i, 6, f"={es_}!$B$4*(1-TARGET_PCT*(A{i}-BASE_YEAR)/(TARGET_YEAR-BASE_YEAR))",
               tv["B4"] * (1 - tgt * (y - port.base_year) / (port.target_year - port.base_year)))
        sv.put(tr, i, 7, f"={es_}!$B$4*MAX(0,1-0.042*(A{i}-BASE_YEAR))",
               tv["B4"] * max(0, 1 - 0.042 * (y - port.base_year)))
        sv.put(tr, i, 8, f"=1-D{i}/{es_}!$B$4", 1 - d_ / tv["B4"])
        sv.put(tr, i, 9, f"=MAX(0,SUM({_q(BP)}!W2:W{nb})-({phase_sumifs('annual', f'A{i}')}))",
               max(0, bp_tot["W"] - year_val("annual", y)))
        sv.put(tr, i, 10, f"={phase_sumifs('net', f'A{i}')}", year_val("net", y))
        if fp is not None:
            fq = _q(FP)
            k_ = max(0, tv["B5"] - year_val("s1", y, fprows))
            l_ = max(0, tv["B6"] - year_val("s2", y, fprows))
            for col, key, val in ((11, "s1", k_), (12, "s2", l_)):
                sv.put(tr, i, col, f"=MAX(0,{es_}!$B${5 if key == 's1' else 6}-SUMIFS({fq}!{C[key]}"
                                   f"{FP_FIRST}:{C[key]}{fp_last},{fq}!{C['year']}{FP_FIRST}:"
                                   f"{C['year']}{fp_last},\"<=\"&A{i}))", val)
            sv.put(tr, i, 13, f"=K{i}+L{i}", k_ + l_)
        else:
            for col in (11, 12, 13):
                tr.cell(i, col, "n/a")
        if prev_d is None:
            tr.cell(i, 14, 0)
        else:
            sv.put(tr, i, 14, f"=MAX(0,D{i - 1}-D{i})", max(0, prev_d - d_))
        prev_d = d_
        for c in "BCDEFGKLMN":
            tr[f"{c}{i}"].number_format = "#,##0.0"
        tr[f"H{i}"].number_format = PCT
        tr[f"I{i}"].number_format = tr[f"J{i}"].number_format = USD
    last_tr = 1 + len(years)
    note_r = last_tr + 2
    tr.cell(note_r, 1, "Model output: measure years and savings after interactions come from the app run; "
                       "the trajectory recalculates from inputs (rates, factors, quantities) but measure "
                       "years and selection change only with a fresh app run. The last column is the "
                       "reduction installed in each implementation year (shown as columns on the chart).").font = Font(italic=True)
    tr.cell(note_r, 1).alignment = Alignment(wrap_text=True, vertical="top")
    tr.merge_cells(start_row=note_r, start_column=1, end_row=note_r, end_column=14)
    tr.row_dimensions[note_r].height = text_height(tr.cell(note_r, 1).value, 200, 11)
    for col, w in zip("ABCDEFGHIJKLMN", [7, 10, 10, 17, 11, 19, 15, 10, 14, 14, 12, 12, 19, 18]):
        tr.column_dimensions[col].width = w
    tr.row_dimensions[1].height = 62
    page_setup(tr, landscape=True, title_rows="1:1", area=f"A1:N{note_r}")

    # ── MAC Curve Data ─────────────────────────────────────────────────
    order = sorted((e for e in rm.all_ecms if e.annual_co2_savings_tons > 0), key=lambda e: e.mac)
    multi = len(port.buildings) > 1
    funded_keys = ({(a.building.name, a.ecm.ecm_id) for a in fp.funded_measures} if fp is not None else set())
    if fp is not None:
        grp_a, grp_b = "In funded package", "Not funded"
        ser_a = f"In the ${fp.budget_gross:,.0f} funded package ({fp.budget_period})"
        ser_b = "Not funded — later phases / deferred"
    else:
        grp_a, grp_b = "Phase 1 (proposed)", "Phases 2–3"
        ser_a = "Phase 1 — proposed first phase (no budget entered)"
        ser_b = "Phases 2–3"
    _write_header_row(ws_mac, 1, ["Rank", "Measure", "Building", "MAC ($/tCO₂e)", "CO₂ savings (t/yr)",
                                  "Cumulative abatement (tCO₂e/yr, right axis)", "Phase", "Net cost",
                                  "Chart label", "Package", ser_a, ser_b])
    cum = 0.0
    for i, e in enumerate(order, start=2):
        tab, r = locs[id(e)]
        x = by_id[id(e)]
        ref = lambda k: f"={_q(tab)}!{C[k]}{r}"        # noqa: E731
        ws_mac[f"A{i}"] = i - 1
        ws_mac[f"B{i}"] = f"{e.ecm.ecm_id} {e.ecm.name}"
        ws_mac[f"C{i}"] = e.building.name
        sv.put(ws_mac, i, 4, ref("mac"), x["mac"])
        sv.put(ws_mac, i, 5, ref("co2"), x["co2"])
        cum += x["co2"]
        sv.put(ws_mac, i, 6, f"=E{i}" if i == 2 else f"=F{i - 1}+E{i}", cum)
        sv.put(ws_mac, i, 7, ref("phase"), x["phase"])
        sv.put(ws_mac, i, 8, ref("net"), x["net"])
        ws_mac[f"I{i}"] = short_label(f"{i - 1}. " + e.ecm.name + (f" · {e.building.name}" if multi else ""), 34)
        in_a = ((e.building.name, e.ecm.ecm_id) in funded_keys) if fp is not None else x["phase"] == 1
        ws_mac[f"J{i}"] = grp_a if in_a else grp_b
        sv.put(ws_mac, i, 11, f'=IF(J{i}="{grp_a}",D{i},NA())', x["mac"] if in_a else NA)
        sv.put(ws_mac, i, 12, f'=IF(J{i}="{grp_b}",D{i},NA())', NA if in_a else x["mac"])
        for c in "DHKL":
            ws_mac[f"{c}{i}"].number_format = USD
        ws_mac[f"E{i}"].number_format = ws_mac[f"F{i}"].number_format = T2
    for col, w in zip("ABCDEFGHIJKL", [6, 40, 16, 12, 11, 15, 7, 12, 34, 18, 18, 18]):
        ws_mac.column_dimensions[col].width = w
    ws_mac.row_dimensions[1].height = 48
    mac_note = len(order) + 3
    ws_mac.cell(mac_note, 1, "Model output: MAC values recalculate from inputs, but the ranking, the measure "
                             "list and package membership (column J) change only with a fresh app run. "
                             "Savings are the full-roadmap values (all phases, with interactions).").font = Font(italic=True)
    ws_mac.cell(mac_note, 1).alignment = Alignment(wrap_text=True, vertical="top")
    ws_mac.merge_cells(start_row=mac_note, start_column=1, end_row=mac_note, end_column=10)
    ws_mac.row_dimensions[mac_note].height = text_height(ws_mac.cell(mac_note, 1).value, 160)
    ws_mac.cell(mac_note + 1, 11, "Columns K–L: chart helper (#N/A = not in that series); not printed.").font = Font(italic=True, size=9)
    page_setup(ws_mac, landscape=True, title_rows="1:1", area=f"A1:J{mac_note}")

    # ── Financial Summary ──────────────────────────────────────────────
    fs = ws_fs
    fs["A1"] = "Portfolio Financial Summary — full technical roadmap"
    fs["A1"].font = Font(bold=True, size=13)
    for k, (lab, f, fmt, val) in enumerate([
        ("Total installed cost", f"={phase_sum('cost')}", USD, phase_val("cost")),
        ("Total IRA credits", f"={phase_sum('ira')}", USD, phase_val("ira")),
        ("Total utility rebates", f"={phase_sum('rebate')}", USD, phase_val("rebate")),
        ("Net cost after incentives", f"={phase_sum('net')}", USD, phase_val("net")),
        ("Annual $ savings", f"={phase_sum('annual')}", USD, phase_val("annual")),
        ("Portfolio NPV (useful life @ discount rate)", f"={phase_sum('npv')}", USD, phase_val("npv")),
        ("Discount rate", "=DISCOUNT_RATE", PCT, dr),
    ], start=3):
        fs[f"A{k}"] = lab
        fs[f"A{k}"].font = Font(bold=True)
        sv.put(fs, k, 2, f, val).number_format = fmt
    _write_header_row(fs, 11, ["Phase", "ECMs", "Installed Cost", "Net Cost", "Annual Savings",
                               "CO₂ Reduction (t)", "Payback (yrs)", "NPV"])
    for k, (n, tab) in enumerate(PHASE_TABS.items(), start=12):
        name = next((p.phase_name for p in rm.phases if p.phase_number == n), "")
        nc, an_ = phase_val("net", n), phase_val("annual", n)
        sv.put(fs, k, 1, f"={_q(TT)}!A{13 + k}", f"Phase {n}: {name}")
        sv.put(fs, k, 2, f"=COUNTA({_q(tab)}!A2:A{MAXR})", len(prow[n]))
        sv.put(fs, k, 3, f"={phase_sum('cost', n)}", phase_val("cost", n))
        sv.put(fs, k, 4, f"={phase_sum('net', n)}", nc)
        sv.put(fs, k, 5, f"={phase_sum('annual', n)}", an_)
        sv.put(fs, k, 6, f"={phase_sum('co2', n)}", phase_val("co2", n))
        sv.put(fs, k, 7, f'=IF(E{k}>0,D{k}/E{k},">50")', nc / an_ if an_ > 0 else ">50")
        sv.put(fs, k, 8, f"={phase_sum('npv', n)}", phase_val("npv", n))
        for c in "CDEH":
            fs[f"{c}{k}"].number_format = USD
        fs[f"F{k}"].number_format = "#,##0.0"
        fs[f"G{k}"].number_format = "0.0"
    for col, w in zip("ABCDEFGH", [44, 10, 16, 16, 16, 16, 12, 16]):
        fs.column_dimensions[col].width = w
    page_setup(fs, landscape=True, area="A1:H14")

    # ── Interaction notes (text) ───────────────────────────────────────
    _write_header_row(ws_in, 1, ["ECM ID", "Name", "Domain", "Building", "Original Savings %",
                                 "Adjusted Savings %", "Note"])
    n_in = 1
    for i, e in enumerate((e for e in rm.all_ecms if e.interaction_adjusted), start=2):
        for j, v in enumerate([e.ecm.ecm_id, e.ecm.name, e.ecm.domain, e.building.name,
                               f"{e.pre_interaction_savings_pct:.2f}%" if e.pre_interaction_savings_pct else "N/A",
                               f"{e.annual_energy_savings_pct:.2f}%", e.interaction_note or ""], start=1):
            ws_in.cell(i, j, v).alignment = Alignment(wrap_text=True, vertical="top")
        n_in = i
    for c, w in enumerate([10, 32, 14, 16, 12, 12, 70], start=1):
        ws_in.column_dimensions[L(c)].width = w
    page_setup(ws_in, landscape=True, title_rows="1:1", area=f"A1:G{max(n_in, 2)}")

    # ── Executive Summary (one-page decision summary, first and active) ──
    _executive_summary(ws_es, rm, fp, fpv, tv, sv, prow, phase_sum, phase_val, by_id)

    # ── Charts ─────────────────────────────────────────────────────────
    from src.output.excel_charts import add_glide_combo_chartsheet, add_mac_combo_chartsheet
    pos = 2 if fp is not None else 1
    if order:
        pkg = (f"teal = in the ${fp.budget_gross:,.0f} funded package" if fp is not None
               else "teal = Phase 1, the proposed first phase (no budget entered)")
        add_mac_combo_chartsheet(
            wb, ws_mac, 1, 1 + len(order), label_col=9, bar_cols=(11, 12), cum_col=6,
            title=(f"MAC curve — full technical roadmap, {len(order)} measures ({pkg})"),
            subtitle=("Bars: marginal abatement cost by measure, $/tCO₂e (negative = saves money) · "
                      "Line: cumulative abatement, tCO₂e/yr (right axis) · Model output: order and "
                      "selection update only with a fresh app run"),
            currency="$", index=pos)
        pos += 1
    series = [(5, P.FAINT, "sysDot"), (6, P.TERRACOTTA, "dash"), (4, P.TEAL, "solid")]
    if fp is not None:
        series.append((13, P.NAVY, "solid"))
    add_glide_combo_chartsheet(
        wb, tr, 1, last_tr, year_col=1, series=series, bars=[(14, P.AMBER)],
        title=(f"Emissions glide path — Scope 1 + 2, tCO₂e/yr ({port.base_year} baseline → "
               f"{port.target_year} planning target)"),
        subtitle=("Projections are model outputs: measure years and savings update only with a "
                  "fresh app run. Columns = reduction installed in each implementation year."),
        index=pos)

    if getattr(rm, "locale_details", None) and rm.locale_details.get("coverage"):
        from src.output.coverage_sheet import write_coverage_sheet
        write_coverage_sheet(wb, rm)
        cov = wb["Coverage & Location"]
        page_setup(cov, landscape=True, area=f"A1:L{cov.max_row}")
        for rr in (2, 3):
            cov.row_dimensions[rr].height = text_height(cov[f"A{rr}"].value, 150)
    for cs in wb.chartsheets:
        from openpyxl.worksheet.page import PrintPageSetup
        cs.pageSetup = PrintPageSetup(orientation="landscape", paperSize=1)
    wb.calculation.fullCalcOnLoad = True
    wb.active = 0
    for ws in wb.worksheets:
        ws.sheet_view.tabSelected = ws.title == ES
    _apply_brand(wb)
    os.makedirs(os.path.dirname(os.path.abspath(output_path)), exist_ok=True)
    wb.save(output_path)
    sv.inject_file(output_path)
    return output_path
