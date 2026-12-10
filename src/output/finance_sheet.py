"""
"Financial Reconciliation" and "Carbon Pricing" sheets — both roadmap workbooks.

Live formulas over the phase sheets and the Funded Package, with the values the app
computed (src/carbon.py) saved as their cached results, so app, memo and workbook agree.
"""

from __future__ import annotations

from dataclasses import dataclass

from openpyxl.styles import Alignment, Font, PatternFill
from openpyxl.utils import get_column_letter as L
from openpyxl.workbook.defined_name import DefinedName

from src import carbon
from src.locale_profile import GROSS_LABEL, INCENTIVE_LABEL, NET_LABEL
from src.models import Locale
from src.output import palette as P
from src.output.xlsx_support import page_setup, text_height

FR, CP, FT = "Financial Reconciliation", "Carbon Pricing", "Federal Solar Credit"
Y0, Y1 = 2015, 2100                     # calendar years in the price table
_FONT = Font(color="FF" + P.SLATE.lstrip("#"), bold=True)
_FILL = PatternFill("solid", fgColor=P.xl(P.AMBER_SOFT))
_STATUS = {"included": "Included", "excluded": "Excluded", "not_recorded": "Not recorded"}


def _q(s: str) -> str:
    return "'" + s.replace("'", "''") + "'"


def _wrap(c, **kw):
    c.alignment = Alignment(wrap_text=True, vertical="top", **kw)
    return c


def _input(c, fmt=None):
    c.font, c.fill = _FONT, _FILL
    if fmt:
        c.number_format = fmt
    return c


@dataclass
class CarbonRanges:
    """Absolute ranges on the Carbon Pricing sheet."""
    first_row: int
    added: dict              # building → column letter of the CO₂ cost added to its fuel tariff
    topup: dict              # building → column letter of the internal price counted on its charged fuel

    @property
    def last_row(self) -> int:
        return self.first_row + Y1 - Y0

    def rng(self, col: str) -> str:
        return f"{_q(CP)}!${col}${self.first_row}:${col}${self.last_row}"

    @property
    def years(self) -> str:
        return self.rng("A")

    @property
    def icp(self) -> str:
        return self.rng("D")

    @staticmethod
    def at(rng: str, year_expr: str) -> str:
        return f"INDEX({rng},{year_expr}-{Y0 - 1})"


def write_carbon_sheet(ws, rm, sv) -> CarbonRanges:
    """Settings, assumptions, tariff status and the year-by-year price table."""
    from src.output.excel_workbook import _write_header_row
    wb, p = ws.parent, rm.portfolio
    de = p.locale == Locale.DE
    sym = "€" if de else "$"
    euro = f'"{sym}"#,##0.00'
    icp = p.internal_carbon

    def name(nm, ref):
        wb.defined_names[nm] = DefinedName(nm, attr_text=f"{_q(CP)}!{ref}")

    ws["A1"] = "Carbon pricing: assumptions, years and sources"
    ws["A1"].font = Font(bold=True, size=13)
    ws.merge_cells("A2:H2")
    ws["A2"] = ("Regulatory CO₂ cost is part of the financial case. The internal carbon price is a planning "
                "sensitivity and is never in the headline results. Prices are per metric tonne of CO₂e. "
                "Shaded cells are inputs: editing them updates the financial results in this workbook, not the "
                "energy, emissions, MWh or chosen measures.")
    _wrap(ws["A2"])
    ws.row_dimensions[2].height = text_height(ws["A2"].value, 150)

    _write_header_row(ws, 4, ["Item", "Value", "", "", "Status", "Source"])
    r = 5
    for a in carbon.carbon_assumptions(rm):
        for j, v in ((1, a.item), (2, a.value), (5, a.status), (6, a.source)):
            _wrap(ws.cell(r, j, v))
        ws.merge_cells(start_row=r, start_column=2, end_row=r, end_column=4)
        ws.merge_cells(start_row=r, start_column=6, end_row=r, end_column=8)
        ws.row_dimensions[r].height = max(text_height(a.item, 30), text_height(a.value, 40),
                                          text_height(a.source, 48))
        r += 1
    r += 1

    ws.cell(r, 1, "Settings").font = Font(bold=True, size=11)
    r += 1
    settings = []
    if de:
        settings.append(("CO2_ON", "Include regulatory / site CO₂ cost", "Yes" if p.carbon_cost_enabled else "No", "Yes / No", None))
    settings += [
        ("ICP_PRICE", "Internal carbon price (0 = not used)", icp.price if icp else 0, f"{sym}/tCO₂e", euro),
        ("ICP_ESC", "Internal price, yearly rise", icp.escalation if icp else 0, f"{sym}/t per year", euro),
        ("ICP_START", "Internal price, first year", icp.start_year if icp else Y0, "year", "0"),
        ("ICP_END", "Internal price, last year", icp.end_year if icp else Y1, "year", "0"),
        ("ICP_SCOPE2", "Internal price also on Scope 2",
         "Yes" if icp and icp.scopes == carbon.SCOPE_1_2 else "No", "Yes / No", None),
    ]
    for nm, label, val, unit, fmt in settings:
        ws.cell(r, 1, label)
        _input(ws.cell(r, 2, val), fmt).alignment = Alignment(horizontal="right")
        ws.cell(r, 3, unit)
        name(nm, f"$B${r}")
        r += 1

    status_row = {}
    if de:
        r += 1
        ws.cell(r, 1, "Does the fuel tariff already include a CO₂ charge?").font = Font(bold=True, size=11)
        r += 1
        _write_header_row(ws, r, ["Site", "Status", f"CO₂ price inside tariff ({sym}/t)"])
        ws.row_dimensions[r].height = 30
        _wrap(ws.cell(r, 3))
        for b in p.buildings:
            r += 1
            ws.cell(r, 1, b.name)
            if b.is_germany:
                _input(ws.cell(r, 2, _STATUS[b.fuel_tariff_co2])).alignment = Alignment(horizontal="right")
                _input(ws.cell(r, 3, b.tariff_co2_price if b.fuel_tariff_co2 == "included" else None), euro)
            else:
                ws.cell(r, 2, "Site carbon price, if supplied")
            status_row[b.name] = r
        r += 1

    r += 1
    ws.cell(r, 1, "Price by year").font = Font(bold=True, size=11)
    r += 1
    hdr = ["Year", "Basis of the regulatory price", f"Regulatory price ({sym}/t)", f"Internal price ({sym}/t)"]
    if de:
        for b in p.buildings:
            hdr += [f"CO₂ cost added to tariff, {b.name} ({sym}/t)",
                    f"Internal price counted on charged fuel, {b.name} ({sym}/t)"]
    _write_header_row(ws, r, hdr)
    for c in ws[r]:
        _wrap(c, horizontal="center")
    ws.row_dimensions[r].height = 62
    first = r + 1
    rg = CarbonRanges(first, {}, {})
    for k, b in enumerate(p.buildings):
        rg.added[b.name], rg.topup[b.name] = (L(5 + 2 * k), L(6 + 2 * k)) if de else (None, "D")

    from src.de.constants import BEHG_PRICE_EUR_PER_T, CO2_PRICE_BASE_YEAR, co2_price_eur_per_t
    from src.de.normalization import added_carbon_price
    esc = p.regulatory_escalation
    for y in range(Y0, Y1 + 1):
        i = first + y - Y0
        ws.cell(i, 1, y)
        if not de:
            ws.cell(i, 2, "None modelled (US)")
            ws.cell(i, 3, 0)
        elif y < CO2_PRICE_BASE_YEAR:
            ws.cell(i, 2, "BEHG §10 (law)" if y in BEHG_PRICE_EUR_PER_T else "No BEHG price before 2021")
            _input(ws.cell(i, 3, BEHG_PRICE_EUR_PER_T.get(y, 0)))
        elif y == CO2_PRICE_BASE_YEAR:
            ws.cell(i, 2, "BEHG §10 (law), top of corridor")
            sv.put(ws, i, 3, "=CO2_BASE", co2_price_eur_per_t(y))
        else:
            ws.cell(i, 2, "Planning assumption (EU ETS 2)")
            sv.put(ws, i, 3, f"=MIN(CO2_CAP,CO2_BASE+CO2_ESC*(A{i}-CO2_BASE_YEAR))",
                   co2_price_eur_per_t(y, p.co2_price_escalation_eur))
        sv.put(ws, i, 4, f"=IF(AND(ICP_PRICE>0,A{i}>=ICP_START,A{i}<=ICP_END),ICP_PRICE+ICP_ESC*(A{i}-ICP_START),0)",
               icp.at(y) if icp else 0)
        if de:
            for k, b in enumerate(p.buildings):
                a, t = rg.added[b.name], rg.topup[b.name]
                if b.is_germany:
                    s = status_row[b.name]
                    f = (f'=IF(CO2_ON<>"Yes",0,IF($B${s}="Included",IF(ISNUMBER($C${s}),'
                         f'MAX(0,C{i}-$C${s}),0),C{i}))')
                    inside = f'IF($B${s}="Included",IF(ISNUMBER($C${s}),$C${s},MIN(C{i},CO2_BASE)),0)'
                else:
                    f = f'=IF(CO2_ON="Yes",INDEX(BLD_CO2_FLAT,{k + 1}),0)'
                    inside = "0"
                sv.put(ws, i, 5 + 2 * k, f, added_carbon_price(b, y, esc))
                sv.put(ws, i, 6 + 2 * k, f"=MAX(0,D{i}-{a}{i}-{inside})", carbon.internal_topup(b, p, y))
        for j in range(3, len(hdr) + 1):
            ws.cell(i, j).number_format = euro
    for j, w in enumerate([34, 32, 16, 16] + [22, 24] * (len(p.buildings) if de else 1), start=1):
        ws.column_dimensions[L(j)].width = w
    for col in "EFGH":
        ws.column_dimensions[col].width = max(ws.column_dimensions[col].width or 0, 16)
    page_setup(ws, landscape=True, area=f"A1:{L(max(8, len(hdr)))}{rg.first_row + p.target_year + 25 - Y0}",
               paper=9 if de else 1)
    return rg


_LABELS = [(GROSS_LABEL, "gross", "Installed cost before any incentive. The gross budget is tested against this."),
           (INCENTIVE_LABEL, "incentives", "Estimates, not approvals. Never added to the budget."),
           (NET_LABEL, "net", "Gross less estimated incentives.")]

DETAIL = ["View", "Measure", "Building", "First year", "Life (yrs)", "Gross capex", "Est. incentives",
          "Net if realised", "Base savings/yr", "Maintenance/yr", "Charged fuel (tCO₂/yr)",
          "Other Scope 1 (t/yr)", "Scope 2 (t/yr)", "CO₂ cost avoided, year 1", "CO₂ cost avoided, target year",
          "Internal price, year 1", "Internal price, target year", "NPV base", "NPV CO₂ cost",
          "NPV internal price", "In life in target year"]


def write_reconciliation_sheet(ws, rm, sv, rg: CarbonRanges, views: list[tuple[str, list]]) -> None:
    """views = [(title, [(measure, refs)])]; refs = formulas (no '=') for year, life, gross,
    net, base, maint, fossil, s1, s2 on the source sheets."""
    from src.output.excel_workbook import _write_header_row
    p = rm.portfolio
    de = p.locale == Locale.DE
    MON = f'"{"€" if de else "$"}"#,##0;-"{"€" if de else "$"}"#,##0'
    ty, r_ = p.target_year, p.discount_rate
    ws["A1"] = "Financial reconciliation: capex, and the effect of carbon cost"
    ws["A1"].font = Font(bold=True, size=13)
    ws.merge_cells("A2:F2")
    _wrap(ws["A2"], ).value = (
        "Base case = energy savings at the tariffs as entered. Regulatory CO₂ cost is added where the tariff does "
        "not already contain it; together they are the financial case used in the app and the memo. The internal "
        "carbon price is a sensitivity. Year 1 is each measure's first year. Payback = net capex ÷ year-1 savings "
        "(before maintenance). NPV is over each measure's life, after maintenance. Prices and sources: "
        f"'{CP}'.")
    ws.row_dimensions[2].height = text_height(ws["A2"].value, 130)
    ws.column_dimensions["A"].width = 38
    for c in "BCDEF":
        ws.column_dimensions[c].width = 21
    top_len = 4 + len(views) * 12
    d_head = top_len + 2
    d0 = d_head + 1

    # ── measure detail ─────────────────────────────────────────────────
    ws.cell(d_head - 1, 1, "Measure detail (formulas over the phase sheets and Funded Package)").font = Font(bold=True, size=11)
    _write_header_row(ws, d_head, DETAIL)
    for c in ws[d_head]:
        _wrap(c, horizontal="center")
    ws.row_dimensions[d_head].height = 45
    i = d0
    span = {}
    for title, measures in views:
        start = i
        for e, ref in measures:
            b, y0, life = e.building.name, e.implementation_year, e.ecm.useful_life_years
            base, maint, net, fossil = (carbon.base_annual(e), carbon.maintenance(e),
                                        carbon.net_capex(e), carbon.fossil_t(e))
            ws.cell(i, 1, title)
            ws.cell(i, 2, f"{e.ecm.ecm_id.replace('ECM-DE-', '')} {e.ecm.name}")
            ws.cell(i, 3, b)
            live = 1 if y0 <= ty < y0 + life else 0

            def put(j, f, v):
                sv.put(ws, i, j, "=" + f, v)
            put(4, ref["year"], y0)
            put(5, ref["life"], life)
            put(6, ref["gross"], e.installed_cost)
            put(8, ref["net"], net)
            put(7, f"F{i}-H{i}", e.installed_cost - net)
            put(9, ref["base"], base)
            put(10, ref["maint"], maint)
            put(11, ref["fossil"], fossil)
            s1, s2 = carbon.scope_t(e)
            put(12, f"{ref['s1']}-K{i}", s1 - fossil)
            put(13, ref["s2"], s2)
            put(21, f"IF(AND(D{i}<=TARGET_YEAR,TARGET_YEAR<D{i}+E{i}),1,0)", live)
            df = f"(1+DISCOUNT_RATE)^({rg.years}-D{i}+1)"
            window = f"({rg.years}>=D{i})*({rg.years}<D{i}+E{i})"
            add, top = rg.added[b], rg.topup[b]
            reg = lambda y: carbon.regulatory_saving(e, p, y)               # noqa: E731
            ic = lambda y: carbon.internal_saving(e, p, y)                  # noqa: E731
            pv = lambda fn: sum(fn(y0 + t - 1) / (1 + r_) ** t for t in range(1, life + 1))  # noqa: E731
            if add:
                ar = rg.rng(add)
                put(14, f"K{i}*{rg.at(ar, f'D{i}')}", reg(y0))
                put(15, f"U{i}*K{i}*{rg.at(ar, 'TARGET_YEAR')}", live * reg(ty))
                put(19, f"K{i}*SUMPRODUCT({window}*{ar}/{df})", pv(reg))
            else:
                for j in (14, 15, 19):
                    ws.cell(i, j, 0)
            tr, ir = rg.rng(top), rg.icp
            unit = lambda y: (f"(K{i}*{rg.at(tr, y)}+(L{i}+IF(ICP_SCOPE2=\"Yes\",M{i},0))"    # noqa: E731
                              f"*{rg.at(ir, y)})")
            put(16, unit(f"D{i}"), ic(y0))
            put(17, f"U{i}*{unit('TARGET_YEAR')}", live * ic(ty))
            put(20, f"SUMPRODUCT({window}*(K{i}*{tr}+(L{i}+IF(ICP_SCOPE2=\"Yes\",M{i},0))*{ir})/{df})", pv(ic))
            put(18, f"-H{i}+(I{i}-J{i})*(1-(1+DISCOUNT_RATE)^(-E{i}))/DISCOUNT_RATE",
                -net + (base - maint) * (1 - (1 + r_) ** -life) / r_)
            for j in (6, 7, 8, 9, 10, 14, 15, 16, 17, 18, 19, 20):
                ws.cell(i, j).number_format = MON
            for j in (11, 12, 13):
                ws.cell(i, j).number_format = "0.00"
            for j in (4, 5, 21):
                ws.cell(i, j).number_format = "0"
            for j in (1, 2, 3):
                _wrap(ws.cell(i, j))
            ws.row_dimensions[i].height = text_height(ws.cell(i, 2).value, 21)
            i += 1
        span[title] = (start, max(start, i - 1), len(measures))
    for j in range(7, len(DETAIL) + 1):
        ws.column_dimensions[L(j)].width = 14

    # ── summary blocks ─────────────────────────────────────────────────
    r = 4
    for title, measures in views:
        a, z, n = span[title]
        S = lambda c: f"SUM({c}{a}:{c}{z})" if n else "0"                  # noqa: E731
        fc = carbon.financial_case([e for e, _ in measures], p)
        ws.cell(r, 1, title).font = Font(bold=True, size=12)
        r += 1
        cap = {}
        for lab, key, note in _LABELS:
            ws.cell(r, 1, lab).font = Font(bold=key == "gross")
            col = {"gross": "F", "incentives": "G", "net": "H"}[key]
            c = sv.put(ws, r, 2, "=" + S(col), getattr(fc, key))
            c.number_format, c.font = MON, Font(bold=key == "gross")
            ws.cell(r, 3, note).font = Font(italic=True, size=9)
            cap[key] = r
            r += 1
        _write_header_row(ws, r, ["Result"] + carbon.COLUMNS)
        for c in ws[r]:
            _wrap(c, horizontal="center")
        ws.row_dimensions[r].height = 32
        r += 1
        annual_row = r
        for k, (lab, kind, v) in enumerate(fc.rows(ty)):
            ws.cell(r, 1, lab)
            if kind == "years":
                pb = lambda col: f'IF({col}{annual_row}>0,$B${cap["net"]}/{col}{annual_row},"n/a")'   # noqa: E731
                f = [pb("B"), f'IF(AND(ISNUMBER(B{r}),ISNUMBER(D{r})),D{r}-B{r},"n/a")', pb("D"),
                     f'IF(AND(ISNUMBER(D{r}),ISNUMBER(F{r})),F{r}-D{r},"n/a")', pb("F")]
                fmt = '0.0;-0.0'
            else:
                base_c, reg_c, icp_c = {0: ("I", "N", "P"), 1: (None, "O", "Q"), 3: ("R", "S", "T")}[k]
                base_f = (S(base_c) if base_c else
                          (f"SUMPRODUCT(I{a}:I{z}*U{a}:U{z})" if n else "0"))
                f = [base_f, S(reg_c), f"B{r}+C{r}", S(icp_c), f"D{r}+E{r}"]
                fmt = MON
            for j, (fx, val) in enumerate(zip(f, v), start=2):
                c = sv.put(ws, r, j, "=" + fx, "n/a" if val is None else val)
                c.number_format = fmt
                c.alignment = Alignment(horizontal="right")
                if j == 4:
                    c.font = Font(bold=True)
            r += 1
        r += 2
    ws.freeze_panes = None
    page_setup(ws, landscape=True, area=f"A1:F{d_head - 2}", paper=9 if de else 1)


def write_federal_sheet(ws, rm) -> None:
    """US: federal solar credit — eligibility, amounts, sensitivity and the checks left to the user."""
    from src.output.excel_workbook import _write_header_row
    from src import us_credits as uc
    ws["A1"] = "Federal solar credit: eligibility and estimate"
    ws["A1"].font = Font(bold=True, size=13)
    ws.merge_cells("A2:D2")
    _wrap(ws["A2"]).value = (
        "A credit is counted only when the facts entered support it; otherwise the base case uses $0. It never "
        "changes the gross budget test, the chosen measures or the MWh. Values on this sheet are from the app run. "
        "Sources: " + "; ".join(uc.SOURCE_URLS))
    ws.row_dimensions[2].height = text_height(ws["A2"].value, 140)
    for col, w in zip("ABCD", (40, 52, 26, 52)):
        ws.column_dimensions[col].width = w
    r = 4

    def table(head, rows):
        nonlocal r
        _write_header_row(ws, r, head)
        for row in rows:
            r += 1
            for j, v in enumerate(row, start=1):
                c = _wrap(ws.cell(r, j, v))
                if isinstance(v, (int, float)) and not isinstance(v, bool):
                    c.number_format = '"$"#,##0'
            ws.row_dimensions[r].height = max(text_height(str(v or ""), n) for v, n in zip(row, (38, 50, 24, 50)))
        r += 2

    table(["Item", "Value", "Status", "Source"], [(a.item, a.value, a.status, a.source) for a in uc.federal_rows(rm)])
    table(["Estimated incentives", "Federal solar credit", "Utility rebates"],
          [(t, *uc.incentive_split(ms)) for t, ms in uc.views(rm)])
    for t, ms in uc.views(rm):
        s = uc.credit_sensitivity(ms, rm.portfolio)
        if s:
            n = lambda v: "N/A" if v is None else f"{v:.1f} yr"          # noqa: E731
            table([f"{t}: user-entered sensitivity", "Base case", "With sensitivity"],
                  [("Added solar credit", 0, s["extra_credit"]), ("Net capex", s["net_base"], s["net"]),
                   ("Payback on net capex", n(s["payback_base"]), n(s["payback"])),
                   ("NPV over measure lives", s["npv_base"], s["npv"])])
    ws.cell(r, 1, "Facts entered").font = Font(bold=True, size=11)
    r += 1
    facts = rm.portfolio.federal_solar
    table(["Fact", "Entered"], uc.fact_rows(facts))
    ws.cell(r, 1, "Checks the app cannot make").font = Font(bold=True, size=11)
    for t in uc.OPEN_CHECKS:
        r += 1
        ws.merge_cells(start_row=r, start_column=1, end_row=r, end_column=4)
        _wrap(ws.cell(r, 1, t))
        ws.row_dimensions[r].height = text_height(t, 160)
    page_setup(ws, landscape=True, area=f"A1:D{r}")
