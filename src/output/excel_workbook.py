"""
Excel workbook entry point and shared styling helpers.

generate_decarb_workbook dispatches to the formula-driven workbook for the
roadmap's locale (excel_workbook_us.py / excel_workbook_de.py).
"""

from __future__ import annotations

from src.locale_profile import profile_for
from src.models import DecarbRoadmap
from src.output import palette as P

_HEADER_FILL = P.xl(P.BLUE_GRAY)   # blue-gray header band
_HEADER_FONT = P.xl(P.NAVY)        # navy header text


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


def generate_decarb_workbook(
    roadmap: DecarbRoadmap,
    output_path: str,
) -> str:
    """Generate the formula-driven Excel workbook for a roadmap.

    EU-Germany → excel_workbook_de.py; United States → excel_workbook_us.py.
    Both are working models: inputs in shaded cells, every derived value an
    Excel formula, plus native MAC and glide-path chart sheets.
    """
    if profile_for(roadmap.portfolio.locale).is_de:
        from src.output.excel_workbook_de import generate_german_workbook
        return generate_german_workbook(roadmap, output_path)
    from src.output.excel_workbook_us import generate_us_workbook
    return generate_us_workbook(roadmap, output_path)
