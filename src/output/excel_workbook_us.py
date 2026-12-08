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
from src.output.excel_charts import add_glide_chartsheet, add_mac_chartsheet, short_label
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
    ("id", "ECM ID", 10, "t"), ("name", "Measure", 34, "t"), ("domain", "Domain", 14, "t"),
    ("bld", "Building", 18, "t"), ("scope", "Scope", 10, "t"), ("year", "Impl. Year", 9, "t"),
    ("phase", "Phase", 6, "t"), ("enduse", "End use", 12, "t"),
    ("demand", "Demand-charge eligible", 9, "in"),
    ("kwh", "kWh saved/yr (after interactions; negative = added)", 14, "in"),
    ("therms", "Therms saved/yr (after interactions)", 12, "in"),
    ("kbtu", "kBtu saved/yr", 13, "f"),
    ("energy", "Energy $ savings", 12, "f"), ("demand_usd", "Demand $ savings", 12, "f"),
    ("annual", "Annual $ savings", 12, "f"),
    ("co2", "CO₂ savings (t/yr)", 10, "f"), ("s1", "Scope 1 (t)", 9, "f"), ("s2", "Scope 2 (t)", 9, "f"),
    ("unit_cost", "Unit cost", 10, "in"), ("unit", "Unit", 7, "t"), ("qty", "Quantity", 10, "in"),
    ("region", "Regional factor", 8, "in"), ("cost", "Installed cost", 12, "f"),
    ("ira_flag", "IRA eligible", 7, "in"), ("ira_pct", "IRA credit %", 8, "in"),
    ("ira", "IRA credit", 11, "f"), ("reb_flag", "Utility rebate", 7, "in"),
    ("reb_unit", "Rebate per unit", 9, "in"), ("rebate", "Rebate", 10, "f"),
    ("net", "Net cost", 12, "f"), ("maint_pct", "Maintenance %/yr", 8, "in"),
    ("maint", "Maintenance $/yr", 11, "f"), ("net_annual", "Net annual savings", 12, "f"),
    ("life", "Useful life (yrs)", 7, "in"), ("payback", "Payback (yrs)", 8, "f"),
    ("npv", "NPV (useful life)", 12, "f"), ("irr", "IRR", 8, "f"), ("mac", "MAC ($/tCO₂e)", 10, "f"),
    ("note", "Interaction Note", 30, "t"), ("ref", "Cost Reference", 70, "t"),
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


def _measure_row(ws, r: int, e) -> None:
    """One measure row (inputs + live formulas) — phase sheets and the Funded Package."""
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
    for j, (key, _h, _w, kind) in enumerate(COLS, start=1):
        cell = ws.cell(r, j, f[key] if kind == "f" else vals.get(key, ""))
        if kind == "in":
            _input(cell)
        fmt = {"energy": USD, "demand_usd": USD, "annual": USD, "cost": USD, "ira": USD,
               "rebate": USD, "net": USD, "maint": USD, "net_annual": USD, "npv": USD,
               "mac": USD, "unit_cost": '"$"#,##0.00', "reb_unit": '"$"#,##0.00',
               "kbtu": NUM, "kwh": NUM, "therms": NUM, "qty": "#,##0.0",
               "co2": T2, "s1": T2, "s2": T2, "ira_pct": PCT, "maint_pct": PCT,
               "irr": PCT, "payback": "0.0"}.get(key)
        if fmt:
            cell.number_format = fmt


FP = "Funded Package"
FP_FIRST = 26                       # first measure row on the Funded Package sheet
FP_CELLS = {   # summary cells on the Funded Package sheet (same layout as the DE workbook)
    "budget": "B4", "period": "B5", "gross": "B6", "headroom": "B7", "ira": "B8",
    "rebate": "B9", "grants": "B10", "net": "B11", "co2": "B12", "s1": "B13", "s2": "B14",
    "kbtu": "B15", "target": "B16", "gap": "B17", "share": "B18", "full": "B19", "n": "B20",
}


def _funded_package_sheet(ws, fp) -> None:
    """Gross-budget funded package: live formulas over the funded measures' re-run values
    (same FundedPackage object as the app and memo)."""
    from src.budget import short_id
    from src.output.excel_workbook import _highlight, _write_header_row

    ws["A1"] = f"Funded Package — ${fp.budget_gross:,.0f} gross budget · {fp.budget_period}"
    ws["A1"].font = Font(bold=True, size=13)
    ws["A2"] = ("Budget is a gross installed-cost ceiling. Estimated IRA tax credits and utility "
                "rebates are shown separately and do not expand it. Savings are recalculated with "
                "only the funded measures, with their interactions — lower than the full roadmap "
                "by design. The Phase sheets still show the full technical opportunity."
                + (f" {fp.planning_note}" if fp.planning_note else ""))
    ws["A2"].alignment = Alignment(wrap_text=True)
    ws.merge_cells("A2:H2")
    ws.row_dimensions[2].height = 60

    n = len(fp.funded_measures)
    last = FP_FIRST + max(n, 1) - 1
    rng = lambda k: f"{C[k]}{FP_FIRST}:{C[k]}{last}"
    es = _q("Executive Summary")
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
            _input(ws[ref], USD)
        elif fmt:
            ws[ref].number_format = fmt
    if fp.headroom < 0:
        _highlight(ws["B7"])

    _write_header_row(ws, FP_FIRST - 1, [h for _, h, _, _ in COLS])
    for i, a in enumerate(fp.funded_measures):
        _measure_row(ws, FP_FIRST + i, a)
    for j, (_k, _h, w, _kind) in enumerate(COLS, start=1):
        ws.column_dimensions[L(j)].width = max(w, 12) if j == 1 else w
    ws.column_dimensions["A"].width = 44
    for hk in ["brow"] + [f"irr{k}" for k in range(10)]:
        ws.column_dimensions[C[hk]].hidden = True

    r = last + 2
    ws.cell(r, 1, "Deferred measures (inside the budget period, not funded)").font = Font(bold=True, size=11)
    r += 1
    if fp.deferred_measures:
        _write_header_row(ws, r, ["ECM ID", "Measure", "Building", "Gross cost", "MAC ($/t)", "Why"])
        for a in fp.deferred_measures:
            r += 1
            for j, v in enumerate([short_id(a.ecm.ecm_id), a.ecm.name, a.building.name,
                                   a.installed_cost, a.mac,
                                   fp.deferred_reason.get((a.building.name, a.ecm.ecm_id), "")],
                                  start=1):
                c = ws.cell(r, j, v)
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
    ws.cell(r + 1, 1, fp.prioritisation_method).alignment = Alignment(wrap_text=True)
    ws.merge_cells(start_row=r + 1, start_column=1, end_row=r + 1, end_column=8)
    ws.row_dimensions[r + 1].height = 75
    ws.freeze_panes = "B4"


def _budget_scenario_block(es, fp, nr: int) -> int:
    """Executive Summary 'Budget Scenario' rows, all pulled from the Funded Package sheet."""
    q = _q(FP)
    ref = lambda k: f"={q}!{FP_CELLS[k]}"
    es.cell(nr, 1, f"Budget Scenario — {fp.budget_period}").font = Font(bold=True, size=11)
    nr += 1
    if fp.planning_note:
        es.cell(nr, 1, fp.planning_note).font = Font(italic=True, size=9)
        nr += 1
    for label, f, fmt in [
        ("Capital budget (gross)", ref("budget"), USD),
        ("Measures funded", ref("n"), None),
        ("Funded gross cost", ref("gross"), USD),
        ("Remaining headroom", ref("headroom"), USD),
        ("Estimated incentives (separate)", ref("grants"), USD),
        ("Funded CO₂ savings (t/yr)", ref("co2"), T2),
        ("Remaining target gap (t/yr)", ref("gap"), T2),
        ("Share of planning target delivered", ref("share"), PCT),
    ]:
        es.cell(nr, 1, label)
        c = es.cell(nr, 2, f)
        if fmt:
            c.number_format = fmt
        nr += 1
    if fp.deferred_measures:
        es.cell(nr, 1, f"{len(fp.deferred_measures)} measure(s) in the budget period deferred — "
                       "see 'Funded Package'.")
        nr += 1
    return nr + 1


def generate_us_workbook(roadmap: DecarbRoadmap, output_path: str) -> str:
    from src.output.excel_workbook import _apply_brand, _highlight, _write_header_row

    rm, port = roadmap, roadmap.portfolio
    wb = Workbook()
    wb.remove(wb.active)
    ws_es = wb.create_sheet("Executive Summary")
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
        ws_as.cell(r, 2, v).alignment = Alignment(wrap_text=True)
        ws_as.merge_cells(start_row=r, start_column=2, end_row=r, end_column=5)
        ws_as.row_dimensions[r].height = 30
        r += 1
    for col, w in zip("ABCDE", [34, 14, 12, 60, 18]):
        ws_as.column_dimensions[col].width = w

    # ── Building Profiles: inputs + baseline formulas ──────────────────
    bp_hdr = ["Building", "Type", "Climate Zone", "State", "eGRID subregion",
              "Grid factor (tCO₂e/MWh)", "Area (sf)", "Electricity (kWh)", "Gas (therms)",
              "Other fuels (kBtu)", "Electricity rate ($/kWh)", "Gas rate ($/therm)",
              "Peak demand (kW)", "Demand charge ($/kW-mo)",
              "Scope 2 — electricity (t)", "Scope 1 — gas (t)", "Total CO₂ (t)", "Total kBtu",
              "CO₂ per kBtu (t)", "Scope 1 share", "Site EUI (kBtu/sf)", "CBECS median EUI",
              "Annual energy cost ($)"]
    _write_header_row(ws_bp, 1, bp_hdr)
    for i, (b, n) in enumerate(zip(port.buildings, rm.normalized_buildings), start=2):
        sub = STATE_TO_SUBREGION.get(b.state, "RFCW")
        static = [b.name, b.building_type.value, b.climate_zone.value, b.state, sub]
        for j, v in enumerate(static, start=1):
            ws_bp.cell(i, j, v)
        inputs = [EGRID_SUBREGIONS[sub]["ef"], b.gross_area_sf, b.electricity_kwh,
                  b.natural_gas_therms, n.other_kbtu, b.electricity_rate, b.gas_rate,
                  b.peak_demand_kw or 0, b.demand_charge]
        for j, v in enumerate(inputs, start=6):
            _input(ws_bp.cell(i, j, v), "0.000" if j in (6, 11) else (NUM if j in (7, 8, 9, 10, 13) else "0.00"))
        ws_bp.cell(i, 15, f"=H{i}/1000*F{i}").number_format = T2
        ws_bp.cell(i, 16, f"=I{i}*EF_GAS_THERM").number_format = T2
        ws_bp.cell(i, 17, f"=O{i}+P{i}").number_format = T2
        ws_bp.cell(i, 18, f"=H{i}*KBTU_PER_KWH+I{i}*KBTU_PER_THERM+J{i}").number_format = NUM
        ws_bp.cell(i, 19, f"=IF(R{i}>0,Q{i}/R{i},0)").number_format = "0.000000000"
        ws_bp.cell(i, 20, f"=IF(Q{i}>0,P{i}/Q{i},0)").number_format = PCT
        ws_bp.cell(i, 21, f"=R{i}/G{i}").number_format = "0.0"
        ws_bp.cell(i, 22, n.cbecs_median_eui)
        ws_bp.cell(i, 23, f"=H{i}*K{i}+I{i}*L{i}+M{i}*N{i}*12").number_format = USD
    nb = len(port.buildings) + 1
    for col, nm in (("A", "BLD_NAMES"), ("K", "BLD_ELEC_RATE"), ("L", "BLD_GAS_RATE"),
                    ("N", "BLD_DEMAND_CHARGE"), ("F", "BLD_GRID_EF")):
        _name(wb, nm, BP, f"${col}$2:${col}${nb}")
    for j, w in enumerate([22, 12, 18, 14, 10, 11, 11, 13, 11, 11, 10, 10, 10, 11, 11, 11, 11, 13, 13, 9, 9, 10, 14], start=1):
        ws_bp.column_dimensions[L(j)].width = w

    # ── Phase sheets ───────────────────────────────────────────────────
    locs: dict[int, tuple[str, int]] = {}
    for n, ws in ws_ph.items():
        _write_header_row(ws, 1, [h for _, h, _, _ in COLS])
        ws.freeze_panes = "C2"
        ecms = sorted(next((p.ecms for p in rm.phases if p.phase_number == n), []),
                      key=lambda e: e.simple_payback_years)
        for i, e in enumerate(ecms):
            r = 2 + i
            _measure_row(ws, r, e)
            locs[id(e)] = (PHASE_TABS[n], r)
        for j, (_k, _h, w, _kind) in enumerate(COLS, start=1):
            ws.column_dimensions[L(j)].width = w
        for hk in ["brow"] + [f"irr{k}" for k in range(10)]:
            ws.column_dimensions[C[hk]].hidden = True

    def phase_sum(key: str, n: int | None = None) -> str:
        tabs = [PHASE_TABS[n]] if n else PHASE_TABS.values()
        return "+".join(f"SUM({_q(t)}!{C[key]}2:{C[key]}{MAXR})" for t in tabs)

    def phase_sumifs(key: str, year_ref: str) -> str:
        return "+".join(f"SUMIFS({_q(t)}!{C[key]}2:{C[key]}{MAXR},"
                        f"{_q(t)}!{C['year']}2:{C['year']}{MAXR},\"<=\"&{year_ref})"
                        for t in PHASE_TABS.values())

    # ── Executive Summary ──────────────────────────────────────────────
    es = ws_es
    es.merge_cells("A1:F1")
    es["A1"] = f"Decarbonization Roadmap — {port.client_name}"
    es["A1"].font = Font(bold=True, size=14)
    es.merge_cells("A2:F2")
    es["A2"] = (f"{len(port.buildings)} building(s) | Base year: {port.base_year} | Target year: "
                f"{port.target_year} | Values are live formulas — inputs on Building Profiles, "
                f"the phase sheets and '{ASSUMP}'")
    es["A4"], es["A5"], es["A6"] = "Baseline CO₂ (tCO₂e/yr)", "  — Scope 1 (gas)", "  — Scope 2 (electricity)"
    es["B5"] = f"=SUM({_q(BP)}!P2:P{nb})"
    es["B6"] = f"=SUM({_q(BP)}!O2:O{nb})"
    es["B4"] = "=B5+B6"
    es["A7"], es["B7"] = "Target reduction (per scope)", "=TARGET_PCT"
    es["A8"], es["B8"] = "Achieved reduction (combined)", f"=MIN(1,({phase_sum('co2')})/B4)"
    for c in ("B4", "B5", "B6"):
        es[c].number_format = "#,##0.0"
    es["B7"].number_format = es["B8"].number_format = PCT
    _write_header_row(es, 10, ["Scope", "Baseline (t)", "Target reduction (t)", "Achieved (t)",
                               "Achieved %", "Gap (t)"])
    for r, (lab, base, col) in ((11, ("Scope 1 (gas)", "B5", "s1")),
                                (12, ("Scope 2 (electricity)", "B6", "s2"))):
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
           ("IRA credits + utility rebates", f"={phase_sum('ira')}+{phase_sum('rebate')}"),
           ("Total net cost (after incentives)", f"={phase_sum('net')}"),
           ("Annual $ savings", f"={phase_sum('annual')}"),
           ("Portfolio NPV (sum of measures, useful life)", f"={phase_sum('npv')}"),
           ("Portfolio simple payback (yrs)", '=IF(B20>0,B19/B20,">50")')]
    for k, (lab, f) in enumerate(fin, start=17):
        es[f"A{k}"], es[f"B{k}"] = lab, f
        es[f"B{k}"].number_format = USD if k < 22 else "0.0"
    _write_header_row(es, 24, ["Phase", "ECMs", "Net Cost", "Annual Savings", "CO₂ Reduction (t)", "Payback (yrs)"])
    for k, (n, tab) in enumerate(PHASE_TABS.items(), start=25):
        name = next((p.phase_name for p in rm.phases if p.phase_number == n), "")
        es[f"A{k}"] = f"Phase {n}: {name}"
        es[f"B{k}"] = f"=COUNTA({_q(tab)}!A2:A{MAXR})"
        es[f"C{k}"] = f"={phase_sum('net', n)}"
        es[f"D{k}"] = f"={phase_sum('annual', n)}"
        es[f"E{k}"] = f"={phase_sum('co2', n)}"
        es[f"F{k}"] = f'=IF(D{k}>0,C{k}/D{k},">50")'
        es[f"C{k}"].number_format = es[f"D{k}"].number_format = USD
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
    fp = getattr(rm, "funded_package", None)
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
    for col, w in zip("ABCDEF", [40, 18, 18, 16, 14, 14]):
        es.column_dimensions[col].width = w

    # ── Emissions Trajectory ───────────────────────────────────────────
    tr = ws_tr
    _write_header_row(tr, 1, ["Year", "Scope 1 (t)", "Scope 2 (t)", "Projected emissions (roadmap)",
                              "Baseline", "Linear path to target", "SBTi ACA reference (4.2%/yr, informational)",
                              "Reduction %", "Annual energy cost ($)", "Cumulative investment ($)"])
    years = list(range(port.base_year, port.target_year + 1))
    for i, y in enumerate(years, start=2):
        tr[f"A{i}"] = y
        tr[f"B{i}"] = f"=MAX(0,'Executive Summary'!$B$5-({phase_sumifs('s1', f'A{i}')}))"
        tr[f"C{i}"] = f"=MAX(0,'Executive Summary'!$B$6-({phase_sumifs('s2', f'A{i}')}))"
        tr[f"D{i}"] = f"=B{i}+C{i}"
        tr[f"E{i}"] = "='Executive Summary'!$B$4"
        tr[f"F{i}"] = f"='Executive Summary'!$B$4*(1-TARGET_PCT*(A{i}-BASE_YEAR)/(TARGET_YEAR-BASE_YEAR))"
        tr[f"G{i}"] = f"='Executive Summary'!$B$4*MAX(0,1-0.042*(A{i}-BASE_YEAR))"
        tr[f"H{i}"] = f"=1-D{i}/'Executive Summary'!$B$4"
        tr[f"I{i}"] = f"=MAX(0,SUM({_q(BP)}!W2:W{nb})-({phase_sumifs('annual', f'A{i}')}))"
        tr[f"J{i}"] = f"={phase_sumifs('net', f'A{i}')}"
        for c in "BCDEFG":
            tr[f"{c}{i}"].number_format = "#,##0.0"
        tr[f"H{i}"].number_format = PCT
        tr[f"I{i}"].number_format = tr[f"J{i}"].number_format = USD
    for col, w in zip("ABCDEFGHIJ", [8, 12, 12, 18, 12, 16, 18, 11, 18, 20]):
        tr.column_dimensions[col].width = w

    # ── MAC Curve Data ─────────────────────────────────────────────────
    _write_header_row(ws_mac, 1, ["Rank", "Measure", "Building", "MAC ($/tCO₂e)", "CO₂ savings (t/yr)",
                                  "Cumulative CO₂ (t/yr)", "Phase", "Net cost", "Chart label"])
    order = sorted((e for e in rm.all_ecms if e.annual_co2_savings_tons > 0), key=lambda e: e.mac)
    multi = len(port.buildings) > 1
    for i, e in enumerate(order, start=2):
        tab, r = locs[id(e)]
        ref = lambda k: f"={_q(tab)}!{C[k]}{r}"
        ws_mac[f"A{i}"] = i - 1
        ws_mac[f"B{i}"] = f"{e.ecm.ecm_id} {e.ecm.name}"
        ws_mac[f"C{i}"] = e.building.name
        ws_mac[f"D{i}"] = ref("mac")
        ws_mac[f"E{i}"] = ref("co2")
        ws_mac[f"F{i}"] = f"=E{i}" if i == 2 else f"=F{i - 1}+E{i}"
        ws_mac[f"G{i}"] = ref("phase")
        ws_mac[f"H{i}"] = ref("net")
        ws_mac[f"I{i}"] = short_label(e.ecm.name + (f" · {e.building.name}" if multi else ""))
        ws_mac[f"D{i}"].number_format = ws_mac[f"H{i}"].number_format = USD
        ws_mac[f"E{i}"].number_format = ws_mac[f"F{i}"].number_format = T2
    for col, w in zip("ABCDEFGHI", [6, 44, 18, 14, 14, 16, 7, 12, 36]):
        ws_mac.column_dimensions[col].width = w
    ws_mac.cell(len(order) + 3, 1, "Rows are ordered by MAC at generation time; values update live "
                                   "but the order does not re-sort when inputs change.").font = Font(italic=True)

    # ── Financial Summary ──────────────────────────────────────────────
    fs = ws_fs
    fs["A1"] = "Portfolio Financial Summary"
    fs["A1"].font = Font(bold=True, size=13)
    for k, (lab, f, fmt) in enumerate([
        ("Total installed cost", f"={phase_sum('cost')}", USD),
        ("Total IRA credits", f"={phase_sum('ira')}", USD),
        ("Total utility rebates", f"={phase_sum('rebate')}", USD),
        ("Net cost after incentives", f"={phase_sum('net')}", USD),
        ("Annual $ savings", f"={phase_sum('annual')}", USD),
        ("Portfolio NPV (useful life @ discount rate)", f"={phase_sum('npv')}", USD),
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
            fs[f"{c}{k}"].number_format = USD
        fs[f"F{k}"].number_format = "#,##0.0"
        fs[f"G{k}"].number_format = "0.0"
    for col, w in zip("ABCDEFGH", [44, 10, 16, 16, 16, 16, 12, 16]):
        fs.column_dimensions[col].width = w

    # ── Interaction notes (text) ───────────────────────────────────────
    _write_header_row(ws_in, 1, ["ECM ID", "Name", "Domain", "Building", "Original Savings %",
                                 "Adjusted Savings %", "Note"])
    for i, e in enumerate((e for e in rm.all_ecms if e.interaction_adjusted), start=2):
        for j, v in enumerate([e.ecm.ecm_id, e.ecm.name, e.ecm.domain, e.building.name,
                               f"{e.pre_interaction_savings_pct:.2f}%" if e.pre_interaction_savings_pct else "N/A",
                               f"{e.annual_energy_savings_pct:.2f}%", e.interaction_note or ""], start=1):
            ws_in.cell(i, j, v)
    for c, w in enumerate([10, 36, 14, 18, 16, 16, 60], start=1):
        ws_in.column_dimensions[L(c)].width = w

    if fp is not None:
        _funded_package_sheet(wb.create_sheet(FP, 1), fp)

    # ── Charts ─────────────────────────────────────────────────────────
    if order:
        add_mac_chartsheet(wb, ws_mac, 1, 1 + len(order), name_col=9, mac_col=4,
                           negative=[e.mac < 0 for e in order], currency="$")
    add_glide_chartsheet(wb, tr, 1, 1 + len(years), year_col=1, series=[
        (4, P.TEAL, "solid"), (6, P.TERRACOTTA, "dash"), (7, P.NAVY, "sysDash"), (5, P.FAINT, "sysDot")])

    if getattr(rm, "locale_details", None) and rm.locale_details.get("coverage"):
        from src.output.coverage_sheet import write_coverage_sheet
        write_coverage_sheet(wb, rm)
    wb.calculation.fullCalcOnLoad = True
    _apply_brand(wb)
    os.makedirs(os.path.dirname(os.path.abspath(output_path)), exist_ok=True)
    wb.save(output_path)
    return output_path
