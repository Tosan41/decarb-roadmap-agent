"""
Excel workbook generator — Section 8.2.

generate_decarb_workbook: Creates a 10-tab openpyxl workbook from a DecarbRoadmap.
"""

from __future__ import annotations
import math
from src.locale_profile import profile_for
from src.models import DecarbRoadmap, RoadmapPhase, AppliedECM
from src.roadmap_builder import sbti_required_targets

# ---------------------------------------------------------------------------
# Colour / style constants
# ---------------------------------------------------------------------------
from src.output import palette as P

_PHASE_FILL = {n: P.xl(c) for n, c in P.PHASE.items()}

_HEADER_FILL  = P.xl(P.BLUE_GRAY)   # blue-gray header band
_HEADER_FONT  = P.xl(P.NAVY)        # navy header text
_ALT_FILL     = P.xl(P.BLUE_GRAY)   # alternating rows

_EUI_RED    = P.xl(P.TERRA_SOFT)    # well above benchmark
_EUI_YELLOW = P.xl(P.AMBER_SOFT)    # somewhat above
_EUI_GREEN  = P.xl(P.TEAL_SOFT)     # below benchmark


def _fmt_dollars(v: float) -> str:
    if math.isinf(v) or math.isnan(v):
        return "N/A"
    return f"${v:,.0f}"


def _fmt_pct(v: float) -> str:
    if math.isinf(v) or math.isnan(v):
        return "N/A"
    return f"{v:.1f}%"


def _fmt_payback(v: float) -> str:
    if math.isinf(v) or math.isnan(v) or v > 50:
        return ">50yr"
    return f"{v:.1f}yr"


def _write_header_row(ws, row: int, cols: list[str]) -> None:
    from openpyxl.styles import Font, PatternFill, Alignment, Border, Side
    fill = PatternFill("solid", fgColor=_HEADER_FILL)
    font = Font(bold=True, color=_HEADER_FONT)
    underline = Border(bottom=Side(style="medium", color=P.xl(P.TEAL)))
    for c, label in enumerate(cols, start=1):
        cell = ws.cell(row=row, column=c, value=label)
        cell.fill  = fill
        cell.font  = font
        cell.border = underline
        cell.alignment = Alignment(horizontal="center", wrap_text=True)


def _highlight(cell) -> None:
    """Amber highlight for warnings (gaps, MEPS exposure)."""
    from openpyxl.styles import PatternFill
    from copy import copy
    cell.fill = PatternFill("solid", fgColor=P.xl(P.AMBER_SOFT))
    f = copy(cell.font)
    f.color = P.xl(P.AMBER_DARK)
    f.bold = True
    cell.font = f


def _apply_brand(wb) -> None:
    """Final pass: warm background, navy headings with teal accent, palette text."""
    from copy import copy
    from openpyxl.styles import Border, PatternFill, Side

    bg = PatternFill("solid", fgColor=P.xl(P.WARM_BG))
    teal_rule = Side(style="thin", color=P.xl(P.TEAL))
    navy, ink = P.xl(P.NAVY), P.xl(P.INK)
    tab = {"Phase 1": P.PHASE[1], "Phase 2": P.PHASE[2], "Phase 3": P.PHASE[3]}

    for idx, ws in enumerate(wb.worksheets):
        ws.sheet_view.showGridLines = False
        ws.sheet_properties.tabColor = P.xl(next(
            (c for k, c in tab.items() if ws.title.startswith(k)),
            P.NAVY if idx == 0 else P.TEAL))
        max_r, max_c = ws.max_row + 3, ws.max_column + 2
        for row in ws.iter_rows(min_row=1, max_row=max_r, max_col=max_c):
            for cell in row:
                if cell.fill is None or cell.fill.fill_type is None:
                    cell.fill = bg
                if cell.value is None:
                    continue
                f = copy(cell.font)
                default = (f.color is None or f.color.type != "rgb"
                           or f.color.rgb in (None, "FF000000"))
                if default:
                    f.color = navy if f.bold else ink
                    cell.font = f
                # Section headings: bold, ≥11pt, in column A → teal accent rule
                if f.bold and (f.sz or 11) >= 11 and cell.column == 1 and f.sz:
                    b = copy(cell.border)
                    b.bottom = teal_rule
                    cell.border = b


def _write_ecm_rows(
    ws, ecms: list[AppliedECM], start_row: int, cols: list[str], money=_fmt_dollars, cur: str = "$",
) -> None:
    from openpyxl.styles import PatternFill, Alignment
    alt_fill = PatternFill("solid", fgColor=_ALT_FILL)

    for i, e in enumerate(ecms):
        row   = start_row + i
        fill  = alt_fill if i % 2 == 0 else None
        payback = _fmt_payback(e.simple_payback_years)
        irr_str = f"{e.irr:.1%}" if e.irr else "N/A"

        values = {
            "ECM ID":         e.ecm.ecm_id,
            "Name":           e.ecm.name,
            "Domain":         e.ecm.domain,
            "Building":       e.building.name,
            "Annual kBtu Saved": round(e.annual_energy_savings_kbtu),
            "Final Energy Saved (kWh)": getattr(e, "final_energy_savings_kwh", ""),
            "CO₂ Savings (t)":   round(e.annual_co2_savings_tons, 1),
            "Scope 1 (t)":       round(e.scope1_co2_savings_tons, 1),
            "Scope 2 (t)":       round(e.scope2_co2_savings_tons, 1),
            f"Annual {cur} Savings":  money(e.annual_cost_savings),
            "of which CO₂ levy":  money(getattr(e, "co2_cost_savings_yr1_eur", 0)),
            "Installed Cost":     money(e.installed_cost),
            "Net Cost":           money(e.net_cost_after_incentives),
            "Incentives":         money(e.installed_cost - e.net_cost_after_incentives),
            "BEG Rate":           f"{getattr(e, 'beg_rate_pct', 0):.0f}%",
            "BEG Subsidy":        money(getattr(e, "beg_subsidy_eur", 0)),
            "iSFP Bonus":         money(getattr(e, "isfp_bonus_eur", 0)),
            "GEG Reference":      getattr(e.ecm, "geg_reference", ""),
            "Scope":              getattr(e.ecm, "scope_label", ""),
            "Name (DE)":          getattr(e.ecm, "name_de", ""),
            "Prerequisites":      ", ".join(p[7:] for p in getattr(e.ecm, "prerequisites", [])),
            "Payback":            payback,
            "NPV":                money(e.npv),
            "IRR":                irr_str,
            f"MAC ({cur}/tCO₂e)": money(e.mac),
            "Phase":              e.recommended_phase,
            "Impl. Year":         e.implementation_year,
            "Interaction Note":   e.interaction_note or "",
        }

        for c, col in enumerate(cols, start=1):
            cell = ws.cell(row=row, column=c, value=values.get(col, ""))
            if fill:
                cell.fill = fill
            cell.alignment = Alignment(wrap_text=False)


def generate_decarb_workbook(
    roadmap: DecarbRoadmap,
    output_path: str,
) -> str:
    """Generate a 10-tab Excel workbook summarising the DecarbRoadmap.

    Tabs:
      1  Executive Summary
      2  Building Profiles
      3  Phase 1 — Quick Wins
      4  Phase 2 — Medium-Term
      5  Phase 3 — Deep Retrofit
      6  MAC Curve Data
      7  Emissions Trajectory
      8  Financial Summary
      9  Interaction Notes
      10 Assumptions & Methodology
    """
    from openpyxl import Workbook
    from openpyxl.styles import Font, PatternFill, Alignment, Border, Side
    from openpyxl.utils import get_column_letter

    lp   = profile_for(roadmap.portfolio.locale)
    de   = lp.is_de
    cur  = lp.currency
    _fmt = lp.money
    ld   = roadmap.locale_details or {}

    wb = Workbook()
    wb.remove(wb.active)  # remove default blank sheet

    # -----------------------------------------------------------------------
    # Tab 1 — Executive Summary
    # -----------------------------------------------------------------------
    ws1 = wb.create_sheet("Executive Summary")

    def _kv(label: str, value, row: int) -> None:
        ws1.cell(row=row, column=1, value=label).font = Font(bold=True)
        ws1.cell(row=row, column=2, value=value)

    ws1.merge_cells("A1:D1")
    title_cell = ws1["A1"]
    title_cell.value = f"Decarbonization Roadmap — {roadmap.portfolio.client_name}"
    title_cell.font  = Font(bold=True, size=14)
    title_cell.alignment = Alignment(horizontal="center")

    ws1.merge_cells("A2:D2")
    ws1["A2"].value = (
        f"{len(roadmap.portfolio.buildings)} building(s) | "
        f"Base year: {roadmap.portfolio.base_year} | "
        f"Target year: {roadmap.portfolio.target_year}"
    )
    ws1["A2"].alignment = Alignment(horizontal="center")

    _kv("Baseline CO₂ (tCO₂e/yr)",    f"{roadmap.baseline_co2_tons:,.1f}",  4)
    _kv(f"  — Scope 1 ({lp.scope1_label})", f"{roadmap.baseline_scope1_tons:,.1f}", 5)
    _kv(f"  — Scope 2 ({lp.scope2_label})", f"{roadmap.baseline_scope2_tons:,.1f}", 6)
    _kv("Target reduction (per scope)", _fmt_pct(roadmap.portfolio.target_reduction_pct), 7)
    _kv("Achieved reduction (combined)", _fmt_pct(roadmap.total_co2_reduction_pct), 8)
    # SBTi V2.0: separate Scope 1 and Scope 2 targets (no combined target)
    st = roadmap.scope_targets
    for r, scope in enumerate(("scope1", "scope2"), start=9):
        t = st.get(scope)
        if not t:
            continue
        status = (f"gap {t['gap_tons']:,.1f} t" if t["gap_tons"] > 0 else "achieved")
        _kv(f"Scope {scope[-1]} target ({lp.scope1_label if scope == 'scope1' else lp.scope2_label})",
            f"-{t['target_pct']:.0f}% → {t['target_tons']:,.1f} t/yr reduction | "
            f"achieved {t['achieved_tons']:,.1f} t ({t['achieved_pct']:.1f}%) | {status}", r)
    if roadmap.remaining_gap_tons > 0:
        _kv("Target gap",
            f"{roadmap.remaining_gap_pct:.1f}% ({roadmap.remaining_gap_tons:,.1f} tCO₂e/yr) — "
            "implementation barriers and recommended actions below", 11)
        _highlight(ws1.cell(11, 2))
    else:
        _kv("Target gap", "No gap — Scope 1 and Scope 2 targets both achieved", 11)
    _kv("SBTi company category",
        f"{roadmap.portfolio.sbti_category.value} — "
        f"{sbti_required_targets(roadmap.portfolio.sbti_category)}", 12)

    # --- SBTi V2.0 target comparison ---
    ws1.cell(row=15, column=1, value="SBTi Target Comparison").font = Font(bold=True, size=11)
    cmp = roadmap.sbti_target_comparison
    if cmp:
        v1 = cmp.get("v1", {})
        v2 = cmp.get("v2", {})
        ws1.cell(16, 1, "Framework").font = Font(bold=True)
        ws1.cell(16, 2, "V1.3.1 (valid until Jan 31, 2028)").font = Font(bold=True)
        ws1.cell(16, 3, "V2.0 (mandatory from Feb 1, 2028)").font = Font(bold=True)
        ws1.cell(17, 1, "Annual rate")
        ws1.cell(17, 2, f"{v1.get('annual_rate_pct', 4.2):.1f}%/yr")
        ws1.cell(17, 3, f"{v2.get('annual_rate_pct', 4.2):.1f}%/yr")
        ws1.cell(18, 1, "Total required")
        ws1.cell(18, 2, f"{v1.get('total_required_pct', 42.0):.0f}% combined Scope 1+2")
        ws1.cell(18, 3, f"{v2.get('total_required_pct', 0):.0f}% (separate Scope 1 AND Scope 2)")
        ws1.cell(19, 1, "Scope treatment")
        ws1.cell(19, 2, v1.get("scope_treatment", ""))
        ws1.cell(19, 3, v2.get("scope_treatment", ""))

    # --- Financial overview ---
    ws1.cell(row=21, column=1, value="Financial Overview").font = Font(bold=True, size=11)
    _kv("Total installed cost",              _fmt(roadmap.total_installed_cost), 22)
    _kv(f"Total net cost (after {lp.incentive_name})", _fmt(roadmap.total_net_cost), 23)
    _kv("Annual energy cost savings",        _fmt(roadmap.total_annual_savings), 24)
    _kv("Portfolio NPV",                     _fmt(roadmap.portfolio_npv), 25)

    ws1.cell(row=27, column=1, value="Phase Breakdown").font = Font(bold=True, size=11)
    _write_header_row(ws1, 28, ["Phase", "ECMs", "Net Cost", "Annual Savings",
                                 "CO₂ Reduction (t)", "Payback"])
    for i, ph in enumerate(roadmap.phases):
        r = 29 + i
        ws1.cell(r, 1, f"Phase {ph.phase_number}: {ph.phase_name}")
        ws1.cell(r, 2, len(ph.ecms))
        ws1.cell(r, 3, _fmt(ph.total_net_cost))
        ws1.cell(r, 4, _fmt(ph.total_annual_savings))
        ws1.cell(r, 5, f"{ph.total_co2_reduction_tons:,.1f}")
        ws1.cell(r, 6, _fmt_payback(ph.phase_simple_payback))

    next_row = 33

    if roadmap.remaining_gap_tons > 0:
        ws1.cell(row=next_row, column=1, value="Gap Closure — Implementation Barriers & Levers").font = Font(bold=True, size=11)
        next_row += 1
        bl = roadmap.barriers_and_levers
        if bl:
            ws1.cell(next_row, 1, "Levers deployed:").font = Font(bold=True)
            next_row += 1
            for lever in bl.get("levers_deployed", []):
                ws1.cell(next_row, 1, f"  • {lever}")
                next_row += 1
            ws1.cell(next_row, 1, "Barriers:").font = Font(bold=True)
            next_row += 1
            for barrier in bl.get("barriers", []):
                ws1.cell(next_row, 1, f"  • {barrier}")
                next_row += 1
            ws1.cell(next_row, 1, "Planned actions:").font = Font(bold=True)
            next_row += 1
            for action in bl.get("planned_actions", []):
                ws1.cell(next_row, 1, f"  • {action}")
                next_row += 1

        ws1.cell(row=next_row, column=1, value="Gap Closure Options").font = Font(bold=True, size=11)
        next_row += 1
        for opt in roadmap.gap_closure_options:
            ws1.cell(next_row, 1, f"• {opt}")
            next_row += 1

    # --- Neutralization schedule (Category A) ---
    ns = roadmap.neutralization_schedule
    if ns:
        ws1.cell(row=next_row, column=1, value="SBTi V2.0 Neutralization Requirement (Category A)").font = Font(bold=True, size=11)
        next_row += 1
        ws1.cell(next_row, 1, ns.get("note", ""))
        ws1.cell(next_row, 1).alignment = Alignment(wrap_text=True)
        ws1.row_dimensions[next_row].height = 60
        next_row += 2

    # --- Transition plan note ---
    ws1.cell(row=next_row, column=1, value="SBTi V2.0 Transition Plan").font = Font(bold=True, size=11)
    next_row += 1
    tp_note = (
        "This roadmap serves as the Scope 1 and Scope 2 building emissions component of your "
        "SBTi V2.0 transition plan. It should be integrated with your broader corporate "
        "transition plan covering Scope 3 and other emission sources."
    )
    ws1.cell(next_row, 1, tp_note)
    ws1.cell(next_row, 1).alignment = Alignment(wrap_text=True)
    ws1.row_dimensions[next_row].height = 48
    next_row += 2

    if de:
        for bd in ld.get("buildings", []):
            wp = bd["waermeplan"]
            ws1.cell(next_row, 1, f"Germany — Regulatory Summary ({bd['building']})").font = Font(bold=True, size=11)
            next_row += 1
            rows = [
                ("EPC class today", bd["epc_before"]
                 + (" — benchmarking only (no letter class on non-residential Energieausweise)"
                    if bd["epc_benchmark_only"] else "")),
                ("EPC after measures (with on-site PV credit)",
                 f"{bd['epc_after']} — {bd['primary_eui_after']:,.0f} kWh/(m²·a) primary"),
                ("EPC after measures (without PV credit)",
                 f"{bd['epc_after_no_pv']} — {bd['primary_eui_after_no_pv']:,.0f} kWh/(m²·a) primary"
                 " · envelope and systems alone; use for financing and due diligence"
                 + (" (existing PV self-use estimated and added back)"
                    if bd.get("existing_pv_estimated") else "")),
                ("Primary energy today kWh/(m²·a)", f"{bd['primary_eui_before']:,.0f}"),
                ("EPBD MEPS exposure", bd["meps"]),
                ("Wärmeplan", f"{wp.municipality or 'Municipality not in table'} — "
                              f"plan status: {wp.plan_status}; GEG §71 in effect: "
                              f"{'yes' if wp.geg71_in_effect else 'no' if wp.geg71_in_effect is False else 'unknown'}"),
                ("Heating measure", next((f"{e.ecm.ecm_id[7:]} {e.ecm.name} ({e.implementation_year})"
                                          for e in roadmap.all_ecms
                                          if e.ecm.ecm_id == bd["heat_generator"]), "none")),
                ("BEG subsidies (total)", _fmt(bd["beg_total_eur"])),
                ("iSFP bonus (total)", _fmt(bd["isfp_total_eur"])),
            ]
            for label, val in rows:
                _kv(label, val, next_row)
                ws1.cell(next_row, 2).alignment = Alignment(wrap_text=True)
                if label == "EPBD MEPS exposure" and bd["epc_before"] in ("F", "G", "H"):
                    _highlight(ws1.cell(next_row, 2))
                next_row += 1
            next_row += 1
            ws1.cell(next_row, 1, "GEG §71 Compliance Path").font = Font(bold=True, size=11)
            next_row += 1
            for step in bd["geg71_path"]:
                ws1.cell(next_row, 1, f"{step['year'] or '—'} · {step['ref']}").font = Font(bold=True)
                ws1.cell(next_row, 2, step["text"]).alignment = Alignment(wrap_text=True)
                ws1.row_dimensions[next_row].height = 45
                next_row += 1
            next_row += 1

    ws1.column_dimensions["A"].width = 38
    ws1.column_dimensions["B"].width = 28
    for col in ["C", "D"]:
        ws1.column_dimensions[col].width = 20

    # -----------------------------------------------------------------------
    # Tab 2 — Building Profiles
    # -----------------------------------------------------------------------
    ws2 = wb.create_sheet("Building Profiles")
    if de:
        bp_cols = [
            "Building", "Type", "PLZ", "DIN Zone", "Area (m²)", "Year Built",
            "Heating System", "Electricity (kWh)", "Heating Fuel (kWh)",
            "Final kWh/(m²·a)", "Climate-adj. Final", "Primary kWh/(m²·a)",
            "GEG Ref. Primary", "EPC Class", "EPC After (with PV credit)",
            "EPC After (without PV credit)", "Scope 1 (t)", "Scope 2 (t)",
            f"Annual Cost ({cur})", f"of which CO₂ levy ({cur})",
        ]
        _write_header_row(ws2, 1, bp_cols)
        from src.de.constants import BUILDING_TYPE_DE
        bd_by_name = {d["building"]: d for d in ld.get("buildings", [])}
        for i, (bld, norm) in enumerate(
            zip(roadmap.portfolio.buildings, roadmap.normalized_buildings), start=2
        ):
            bdx = bd_by_name.get(bld.name, {})
            vals = [
                bld.name,
                BUILDING_TYPE_DE.get(bld.building_type, bld.building_type.value),
                bld.plz, norm.din_zone, round(bld.area_m2), bld.year_built,
                bld.heating_system.value, round(bld.electricity_kwh), round(norm.heating_fuel_kwh),
                norm.final_eui_kwh_m2, norm.climate_adjusted_final_eui_kwh_m2,
                norm.primary_eui_kwh_m2,
                norm.geg_reference_primary_kwh_m2 or "n/a",
                f"{norm.epc_class} ({norm.epc_rating})"
                + (" — benchmark only" if norm.epc_benchmark_only else ""),
                bdx.get("epc_after", ""), bdx.get("epc_after_no_pv", ""),
                round(norm.scope1_tons, 1), round(norm.scope2_tons, 1),
                _fmt(norm.total_energy_cost), _fmt(norm.co2_levy_eur),
            ]
            for c, v in enumerate(vals, start=1):
                ws2.cell(i, c, v)
        for c, w in enumerate([24, 16, 8, 9, 10, 9, 34, 15, 15, 12, 12, 14, 12, 24, 14, 16, 11, 11, 16, 18], start=1):
            ws2.column_dimensions[get_column_letter(c)].width = w
    bp_cols = [
        "Building", "Type", "Climate Zone", "State",
        "Area (sf)", "Site EUI", "CBECS Median EUI",
        "EUI vs Median", "Elec (kWh)", "Gas (therms)",
        "Total CO₂ (t)", "Annual Cost", "ES Score",
    ]
    if not de:
        _write_header_row(ws2, 1, bp_cols)

    for i, (bld, norm) in enumerate(
        zip(roadmap.portfolio.buildings, roadmap.normalized_buildings) if not de else [], start=2
    ):
        eui_vs = norm.eui_vs_median_pct
        fill_color = _EUI_GREEN if eui_vs < 0 else (_EUI_YELLOW if eui_vs < 25 else _EUI_RED)

        def _bc(col, val):
            ws2.cell(i, col, val)

        _bc(1,  bld.name)
        _bc(2,  bld.building_type.value)
        _bc(3,  bld.climate_zone.value)
        _bc(4,  bld.state)
        _bc(5,  bld.gross_area_sf)
        _bc(6,  f"{norm.site_eui:.1f}")
        _bc(7,  f"{norm.cbecs_median_eui:.1f}")
        _bc(8,  f"{eui_vs:+.1f}%")
        _bc(9,  bld.electricity_kwh or 0)
        _bc(10, bld.natural_gas_therms or 0)
        _bc(11, f"{norm.total_co2_tons:.1f}")
        _bc(12, _fmt(norm.total_energy_cost))
        _bc(13, f"{norm.energy_star_score:.0f}" if norm.energy_star_score else "N/A")

        ws2.cell(i, 8).fill = PatternFill("solid", fgColor=fill_color)

    if not de:
        for c, w in enumerate([24, 14, 14, 14, 12, 10, 14, 12, 14, 14, 14, 14, 10], start=1):
            ws2.column_dimensions[get_column_letter(c)].width = w

    # -----------------------------------------------------------------------
    # Tabs 3-5 — Phase ECMs
    # -----------------------------------------------------------------------
    ecm_cols = [
        "ECM ID", "Name", "Domain", "Building",
        "Annual kBtu Saved", "CO₂ Savings (t)", f"Annual {cur} Savings",
        "Installed Cost", "Net Cost", "Incentives",
        "Payback", "NPV", "IRR", f"MAC ({cur}/tCO₂e)", "Phase", "Impl. Year",
        "Interaction Note",
    ]
    if de:
        ecm_cols = [
            "ECM ID", "Name", "Name (DE)", "Domain", "Building", "Scope",
            "Final Energy Saved (kWh)", "CO₂ Savings (t)", "Scope 1 (t)", "Scope 2 (t)",
            f"Annual {cur} Savings", "of which CO₂ levy", "Installed Cost", "BEG Rate",
            "BEG Subsidy", "iSFP Bonus", "Net Cost", "Payback", "NPV", "IRR",
            f"MAC ({cur}/tCO₂e)", "Phase", "Impl. Year", "Prerequisites", "GEG Reference",
        ]
    phase_tab_names = {
        1: "Phase 1 — Quick Wins",
        2: "Phase 2 — Medium-Term",
        3: "Phase 3 — Deep Retrofit",
    }
    for ph in roadmap.phases:
        ws = wb.create_sheet(phase_tab_names[ph.phase_number])
        _write_header_row(ws, 1, ecm_cols)
        sorted_ecms = sorted(ph.ecms, key=lambda e: e.simple_payback_years)
        if de:
            sorted_ecms = sorted(ph.ecms, key=lambda e: (e.implementation_year, e.ecm.sequence_priority))
        _write_ecm_rows(ws, sorted_ecms, 2, ecm_cols, money=_fmt, cur=cur)
        col_widths = ([14, 34, 32, 22, 18, 8, 14, 12, 10, 10, 14, 14, 14, 9, 13, 12, 14, 9, 14, 8, 14, 7, 10, 14, 28]
                      if de else [10, 36, 14, 18, 16, 14, 16, 14, 14, 12, 10, 14, 8, 14, 7, 10, 30])
        for c, w in enumerate(col_widths, start=1):
            ws.column_dimensions[get_column_letter(c)].width = w

    # -----------------------------------------------------------------------
    # Tab 6 — MAC Curve Data
    # -----------------------------------------------------------------------
    ws6 = wb.create_sheet("MAC Curve Data")
    mac_cols = [
        "Rank", "ECM ID", "Name", "Domain", "Building",
        f"MAC ({cur}/tCO₂e)", "CO₂ Savings (t/yr)", "Bar Left (cumulative)",
        "Phase", "Installed Cost", "Net Cost",
    ]
    _write_header_row(ws6, 1, mac_cols)

    from src.mac_curve import mac_curve_data
    mac_data = mac_curve_data(roadmap.all_ecms)
    ecm_map = {e.ecm.ecm_id: e for e in roadmap.all_ecms}

    for rank, row_d in enumerate(mac_data, start=1):
        r  = rank + 1
        e  = ecm_map.get(row_d["ecm_id"])
        ws6.cell(r, 1, rank)
        ws6.cell(r, 2, row_d["ecm_id"])
        ws6.cell(r, 3, row_d["name"])
        ws6.cell(r, 4, e.ecm.domain if e else "")
        ws6.cell(r, 5, e.building.name if e else "")
        ws6.cell(r, 6, _fmt(row_d['mac']))
        ws6.cell(r, 7, f"{row_d['co2_savings']:.2f}")
        ws6.cell(r, 8, f"{row_d['bar_left']:.2f}")
        ws6.cell(r, 9, row_d["phase"])
        ws6.cell(r, 10, _fmt(e.installed_cost) if e else "")
        ws6.cell(r, 11, _fmt(e.net_cost_after_incentives) if e else "")

    for c, w in enumerate([6, 10, 36, 14, 18, 14, 16, 18, 7, 14, 14], start=1):
        ws6.column_dimensions[get_column_letter(c)].width = w

    # -----------------------------------------------------------------------
    # Tab 7 — Emissions Trajectory
    # -----------------------------------------------------------------------
    ws7 = wb.create_sheet("Emissions Trajectory")
    traj_cols = [
        "Year", "Annual CO₂ (tCO₂e)", "Δ vs Baseline (t)",
        "Reduction %", f"Annual Energy Cost ({cur})", f"Cumulative Investment ({cur})",
    ]
    _write_header_row(ws7, 1, traj_cols)

    years = sorted(roadmap.annual_emissions.keys())
    for i, yr in enumerate(years, start=2):
        em   = roadmap.annual_emissions[yr]
        cost = roadmap.annual_costs.get(yr, 0)
        inv  = roadmap.cumulative_investment.get(yr, 0)
        delta = em - roadmap.baseline_co2_tons
        pct   = (roadmap.baseline_co2_tons - em) / max(roadmap.baseline_co2_tons, 1) * 100
        ws7.cell(i, 1, yr)
        ws7.cell(i, 2, f"{em:,.1f}")
        ws7.cell(i, 3, f"{delta:+,.1f}")
        ws7.cell(i, 4, f"{pct:.1f}%")
        ws7.cell(i, 5, _fmt(cost))
        ws7.cell(i, 6, _fmt(inv))

    for c, w in enumerate([8, 18, 18, 12, 20, 22], start=1):
        ws7.column_dimensions[get_column_letter(c)].width = w

    # -----------------------------------------------------------------------
    # Tab 8 — Financial Summary
    # -----------------------------------------------------------------------
    ws8 = wb.create_sheet("Financial Summary")

    def _fkv(label: str, value, row: int) -> None:
        ws8.cell(row=row, column=1, value=label).font = Font(bold=True)
        ws8.cell(row=row, column=2, value=value)

    ws8.merge_cells("A1:C1")
    ws8["A1"].value = "Portfolio Financial Summary"
    ws8["A1"].font  = Font(bold=True, size=13)

    _fkv("Total Installed Cost",               _fmt(roadmap.total_installed_cost),  3)
    _fkv(f"Total {lp.incentive_name}",          _fmt(roadmap.total_installed_cost - roadmap.total_net_cost), 4)
    _fkv(f"Net Cost After {lp.incentive_name}", _fmt(roadmap.total_net_cost),         5)
    _fkv("Annual Energy Cost Savings",         _fmt(roadmap.total_annual_savings),   6)
    _fkv("Portfolio NPV (useful life @ discount rate)" if de else "Portfolio NPV (15yr @ discount rate)",
         _fmt(roadmap.portfolio_npv), 7)
    _fkv("Discount Rate",                      _fmt_pct(roadmap.portfolio.discount_rate * 100), 8)

    ws8.cell(row=10, column=1, value="Phase Financial Breakdown").font = Font(bold=True, size=11)
    ph_cols = ["Phase", "ECMs", "Installed Cost", "Net Cost", "Annual Savings",
               "CO₂ Reduction", "Payback", "NPV"]
    _write_header_row(ws8, 11, ph_cols)
    for i, ph in enumerate(roadmap.phases):
        r = 12 + i
        ws8.cell(r, 1, f"Phase {ph.phase_number}: {ph.phase_name}")
        ws8.cell(r, 2, len(ph.ecms))
        ws8.cell(r, 3, _fmt(ph.total_installed_cost))
        ws8.cell(r, 4, _fmt(ph.total_net_cost))
        ws8.cell(r, 5, _fmt(ph.total_annual_savings))
        ws8.cell(r, 6, f"{ph.total_co2_reduction_tons:,.1f} t")
        ws8.cell(r, 7, _fmt_payback(ph.phase_simple_payback))
        ws8.cell(r, 8, _fmt(ph.phase_npv))

    if de:
        r = 12 + len(roadmap.phases) + 2
        ws8.cell(r, 1, "BEG Subsidies by Measure").font = Font(bold=True, size=11)
        _write_header_row(ws8, r + 1, ["Measure", "BEG Category", "BEG Rate", "Installed Cost",
                                       "BEG Subsidy", "iSFP Bonus", "Net Cost", "Impl. Year"])
        funded = sorted((e for e in roadmap.all_ecms if getattr(e, "beg_subsidy_eur", 0) > 0),
                        key=lambda e: e.implementation_year)
        for j, e in enumerate(funded, start=r + 2):
            label = f"{e.ecm.ecm_id[7:]} {e.ecm.name}"
            if len(roadmap.portfolio.buildings) > 1:
                label = f"{e.building.name} — {label}"
            for c, v in enumerate([label, e.ecm.beg_category,
                                   f"{e.beg_rate_pct:.0f}%", _fmt(e.installed_cost),
                                   _fmt(e.beg_subsidy_eur), _fmt(e.isfp_bonus_eur),
                                   _fmt(e.net_cost_after_incentives), e.implementation_year], start=1):
                ws8.cell(j, c, v)
        tr = r + 2 + len(funded)
        ws8.cell(tr, 1, "Total").font = Font(bold=True)
        ws8.cell(tr, 5, _fmt(ld.get("beg_total_eur", 0))).font = Font(bold=True)
        ws8.cell(tr, 6, _fmt(ld.get("isfp_total_eur", 0))).font = Font(bold=True)
        ws8.cell(tr + 2, 1, "BEG funding must be applied for (BAFA/KfW) before contracts are signed; "
                            "a BAFA-listed Energieeffizienz-Experte must supervise. Eligible-cost caps "
                            "(förderfähige Höchstgrenzen) are not modelled.")
        ws8.cell(tr + 2, 1).alignment = Alignment(wrap_text=True)
        ws8.merge_cells(start_row=tr + 2, start_column=1, end_row=tr + 2, end_column=8)
        ws8.row_dimensions[tr + 2].height = 32

    ws8.column_dimensions["A"].width = 36
    ws8.column_dimensions["B"].width = 24
    for col in ["C", "D", "E", "F", "G", "H"]:
        ws8.column_dimensions[col].width = 18

    # -----------------------------------------------------------------------
    # Tab 9 — Interaction Notes
    # -----------------------------------------------------------------------
    ws9 = wb.create_sheet("Interaction Notes")
    int_cols = ["ECM ID", "Name", "Domain", "Building",
                "Original Savings %", "Adjusted Savings %", "Note"]
    if not de:
        _write_header_row(ws9, 1, int_cols)

    if de:
        ws9.title = "Sequencing Notes"
        _write_header_row(ws9, 1, ["Building", "Type", "Note"])
        r = 2
        for bd in ld.get("buildings", []):
            notes = ([("Selection", n) for n in bd["selection_notes"]]
                     + [("Schedule", n) for n in bd["schedule_notes"]]
                     + [("Already in place", ", ".join(bd["in_place"]))] * bool(bd["in_place"])
                     + [("No measurable effect (dropped)", ", ".join(bd["dropped_no_effect"]))] * bool(bd["dropped_no_effect"])
                     + [("Interactions", "Measures are applied in implementation order to the "
                                         "remaining energy of each end use and carrier, so each "
                                         "measure is credited only with what is left to save.")])
            for kind, note in notes:
                ws9.cell(r, 1, bd["building"]); ws9.cell(r, 2, kind); ws9.cell(r, 3, note)
                ws9.cell(r, 3).alignment = Alignment(wrap_text=True)
                r += 1
    adjusted_ecms = [] if de else [e for e in roadmap.all_ecms if e.interaction_adjusted]
    for i, e in enumerate(adjusted_ecms, start=2):
        ws9.cell(i, 1, e.ecm.ecm_id)
        ws9.cell(i, 2, e.ecm.name)
        ws9.cell(i, 3, e.ecm.domain)
        ws9.cell(i, 4, e.building.name)
        ws9.cell(i, 5, f"{e.pre_interaction_savings_pct:.2f}%" if e.pre_interaction_savings_pct else "N/A")
        ws9.cell(i, 6, f"{e.annual_energy_savings_pct:.2f}%")
        ws9.cell(i, 7, e.interaction_note or "")

    for c, w in enumerate([10, 36, 14, 18, 16, 16, 60], start=1):
        ws9.column_dimensions[get_column_letter(c)].width = w

    # -----------------------------------------------------------------------
    # Tab 10 — Assumptions & Methodology
    # -----------------------------------------------------------------------
    ws10 = wb.create_sheet("Assumptions & Methodology")

    assumptions = [
        ("Analysis Framework",    "ASHRAE 90.1-2022 / CBECS 2018 benchmark"),
        ("Emission Factors",      "EPA eGRID 2022 subregion electricity factors; EPA combustion (gas = 0.00531 tCO₂e/therm)"),
        ("Source Energy",         "EPA Portfolio Manager multipliers: electricity = 2.80, natural gas = 1.05"),
        ("Weather Normalization", "HDD/CDD ratio adjustment from NOAA 30-year climate normals"),
        ("ECM Cost Basis",        "RSMeans 2024 regional cost factors applied to unit costs"),
        ("Discount Rate",         _fmt_pct(roadmap.portfolio.discount_rate * 100)),
        ("Analysis Horizon",      "15 years (NPV), useful life per ECM (LCOE, IRR)"),
        ("IRA Tax Credits",       "ITC 30% for solar PV, ASHP, GSHP, BESS, HPWH (Inflation Reduction Act 2022)"),
        ("ECM Interactions",      "Exclusive groups: highest-NPV option retained. Diminishing returns: compound reduction on shared end-use."),
        ("Savings Methodology",   "Mid-range (50th percentile) savings percentages applied; climate-zone adjustments from ECM database"),
        ("Base Year",             str(roadmap.portfolio.base_year)),
        ("Target Year",           str(roadmap.portfolio.target_year)),
        ("Data Sources",          "ECM database v1.0 (251 measures, 14 domains); CBECS 2018 EUI medians; eGRID 2022"),
        ("SBTi Framework",        "SBTi V2.0 (released June 11, 2026; mandatory Feb 1, 2028). V1.3.1 remains valid until Jan 31, 2028. "
                                  "V2.0 requires separate Scope 1 and Scope 2 targets (4.2%/yr linear from baseline). "
                                  "Gap analysis uses best-efforts framing per V2.0 — targets not fully met remain compliant "
                                  "if all available levers are deployed and barriers are documented transparently."),
        ("SBTi Company Category", roadmap.portfolio.sbti_category.value if hasattr(roadmap.portfolio, "sbti_category") else "Category A"),
    ]

    if de:
        from src.de.regulatory import METHODOLOGY_REFERENCES
        assumptions = list(METHODOLOGY_REFERENCES) + [
            ("Discount Rate", _fmt_pct(roadmap.portfolio.discount_rate * 100)),
            ("CO₂ price path", f"€55/t in 2026, +€{roadmap.portfolio.co2_price_escalation_eur:.0f}/t "
                               "per year (assumption; capped at €200/t)"),
            ("Analysis Horizon", "Useful life per measure (VDI 2067-based); payback includes CO₂ "
                                 "cost escalation"),
            ("Savings Methodology", "Spec mid-range savings applied sequentially in implementation "
                                    "order; heat pumps modelled with SCOP 3.0 (≤55 °C) / 2.5"),
            ("Base Year", str(roadmap.portfolio.base_year)),
            ("Target Year", str(roadmap.portfolio.target_year)),
            ("Data Sources", "German ECM database v1.0 (36 measures, 10 domains) per Veridis German "
                             "Locale Spec v1.0"),
            ("SBTi Framework", assumptions[-2][1]),
            ("SBTi Company Category", roadmap.portfolio.sbti_category.value),
        ]

    ws10.merge_cells("A1:C1")
    ws10["A1"].value = "Assumptions & Methodology"
    ws10["A1"].font  = Font(bold=True, size=13)

    for r, (key, val) in enumerate(assumptions, start=3):
        ws10.cell(r, 1, key).font = Font(bold=True)
        ws10.cell(r, 2, val)
        ws10.cell(r, 2).alignment = Alignment(wrap_text=True)

    if de:
        r = len(assumptions) + 5
        ws10.cell(r, 1, "Measure-level assumptions (not specified in the locale spec)").font = Font(bold=True, size=11)
        r += 1
        seen = set()
        for e in roadmap.all_ecms:
            if e.ecm.ecm_id in seen:
                continue
            seen.add(e.ecm.ecm_id)
            for a in getattr(e.ecm, "assumptions", []):
                ws10.cell(r, 1, f"{e.ecm.ecm_id[7:]} {e.ecm.name}")
                ws10.cell(r, 2, a).alignment = Alignment(wrap_text=True)
                r += 1

    ws10.column_dimensions["A"].width = 26
    ws10.column_dimensions["B"].width = 80

    # -----------------------------------------------------------------------
    # Save
    # -----------------------------------------------------------------------
    import os
    os.makedirs(os.path.dirname(os.path.abspath(output_path)), exist_ok=True)
    _apply_brand(wb)
    wb.save(output_path)
    return output_path
