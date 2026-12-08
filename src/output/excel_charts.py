"""
Native Excel chart sheets (openpyxl) built from cell references in the
workbook, so they update when the underlying data or assumptions change.

Formatting is explicit rather than left to Excel defaults: titles are marked
non-overlay (so Excel reserves space for them instead of drawing them over the
plot), the y-axis title is rotated −90°, fonts are 10 pt (titles) / 8 pt (tick
labels), and the plot area has a manual inner layout that leaves room for the
axis titles and labels on every side.
"""

from __future__ import annotations

from openpyxl.chart.layout import Layout, ManualLayout
from openpyxl.chart.text import RichText, Text
from openpyxl.chart.title import Title
from openpyxl.drawing.text import (
    CharacterProperties, Paragraph, ParagraphProperties, RegularTextRun, RichTextProperties,
)

from src.output import palette as P

# Chart sheets fill the Excel window, so width/height only matter if a chart is
# ever embedded in a worksheet instead; set them for consistency.
CHART_WIDTH_CM = 28
CHART_HEIGHT_CM = 18
TITLE_PT = 10
TICK_PT = 8
CHART_TITLE_PT = 12
MAX_LABEL_CHARS = 35


def _hex(c: str) -> str:
    return c.lstrip("#").upper()


def _tab(cs) -> None:
    from openpyxl.chartsheet.properties import ChartsheetProperties
    from openpyxl.styles.colors import Color
    cs.sheetPr = ChartsheetProperties(tabColor=Color(rgb="FF" + _hex(P.TEAL)))


def _chars(pt: float, bold: bool = False, color: str = P.INK) -> CharacterProperties:
    cp = CharacterProperties(sz=int(pt * 100), b=bold)
    cp.solidFill = _hex(color)
    return cp


def _title(text: str, pt: float = TITLE_PT, rotate_deg: int = 0, color: str = P.NAVY) -> Title:
    """Non-overlay title with explicit font size and optional rotation."""
    body = RichTextProperties(rot=rotate_deg * 60000, vert="horz") if rotate_deg else RichTextProperties()
    para = Paragraph(pPr=ParagraphProperties(defRPr=_chars(pt, True, color)),
                     r=[RegularTextRun(rPr=_chars(pt, True, color), t=text)])
    return Title(tx=Text(rich=RichText(bodyPr=body, p=[para])), overlay=False)


def _tick_font(axis, pt: float = TICK_PT) -> None:
    axis.txPr = RichText(bodyPr=RichTextProperties(),
                         p=[Paragraph(pPr=ParagraphProperties(defRPr=_chars(pt, color=P.MUTED)),
                                      endParaRPr=_chars(pt, color=P.MUTED))])


def _plot_layout(x: float, y: float, w: float, h: float) -> Layout:
    """Inner plot-area position as fractions of the chart (layoutTarget 'inner')."""
    return Layout(manualLayout=ManualLayout(layoutTarget="inner", xMode="edge", yMode="edge",
                                            x=x, y=y, w=w, h=h))


def short_label(text: str, n: int = MAX_LABEL_CHARS) -> str:
    return text if len(text) <= n else text[: n - 1].rstrip() + "…"


def add_mac_chartsheet(wb, ws, header_row: int, last_row: int, name_col: int, mac_col: int,
                       negative: list[bool], currency: str, title: str = "MAC Curve") -> None:
    """Horizontal bars sorted by MAC; teal = saves money (negative MAC), amber = costs money.

    name_col should hold labels of ≤35 characters (see short_label). In a
    horizontal bar chart openpyxl's x_axis is the category axis (measure names,
    drawn on the left) and y_axis is the value axis (€/t, drawn along the bottom).
    """
    from openpyxl.chart import BarChart, Reference
    from openpyxl.chart.marker import DataPoint

    chart = BarChart()
    chart.type = "bar"
    chart.style = 2
    chart.width, chart.height = CHART_WIDTH_CM, CHART_HEIGHT_CM
    chart.title = _title(f"{title} — {currency}/tCO₂e (negative = saves money)", CHART_TITLE_PT)
    chart.legend = None
    chart.gapWidth = 40
    # Wide left margin: the category axis carries the measure names
    chart.layout = _plot_layout(x=0.30, y=0.08, w=0.66, h=0.80)

    cat, val = chart.x_axis, chart.y_axis
    cat.title = None
    cat.scaling.orientation = "maxMin"     # cheapest measure at the top
    cat.tickLblPos = "low"                 # names stay at the left edge, clear of negative bars
    cat.delete = False
    _tick_font(cat)
    val.title = _title(f"Marginal abatement cost ({currency}/tCO₂e)")
    val.numFmt = f'"{currency}"#,##0'
    val.majorGridlines = None
    val.delete = False
    _tick_font(val)

    data = Reference(ws, min_col=mac_col, min_row=header_row, max_row=last_row)
    cats = Reference(ws, min_col=name_col, min_row=header_row + 1, max_row=last_row)
    chart.add_data(data, titles_from_data=True)
    chart.set_categories(cats)
    s = chart.series[0]
    s.graphicalProperties.solidFill = _hex(P.AMBER)
    s.graphicalProperties.line.noFill = True
    for i, neg in enumerate(negative):
        pt = DataPoint(idx=i)
        pt.graphicalProperties.solidFill = _hex(P.TEAL if neg else P.AMBER)
        pt.graphicalProperties.line.noFill = True
        s.dPt.append(pt)

    cs = wb.create_chartsheet("MAC Chart")
    cs.add_chart(chart)
    _tab(cs)


def add_glide_chartsheet(wb, ws, header_row: int, last_row: int, year_col: int,
                         series: list[tuple[int, str, str]], title: str = "Emissions Glide Path") -> None:
    """Line chart; series = [(column, colour, dash style)] with titles taken from the header row."""
    from openpyxl.chart import LineChart, Reference

    chart = LineChart()
    chart.style = 2
    chart.width, chart.height = CHART_WIDTH_CM, CHART_HEIGHT_CM
    chart.title = _title(title, CHART_TITLE_PT)
    chart.layout = _plot_layout(x=0.12, y=0.08, w=0.82, h=0.68)   # room below for the legend
    chart.legend.position = "b"
    chart.legend.overlay = False
    chart.legend.txPr = RichText(bodyPr=RichTextProperties(),
                                 p=[Paragraph(pPr=ParagraphProperties(defRPr=_chars(9)),
                                              endParaRPr=_chars(9))])

    chart.x_axis.title = _title("Year")
    chart.y_axis.title = _title("Emissions (tCO₂e/yr)", rotate_deg=-90)
    chart.y_axis.numFmt = "#,##0"
    for ax in (chart.x_axis, chart.y_axis):
        ax.delete = False
        _tick_font(ax)

    for col, colour, dash in series:
        data = Reference(ws, min_col=col, min_row=header_row, max_row=last_row)
        chart.add_data(data, titles_from_data=True)
        s = chart.series[-1]
        s.smooth = False
        s.graphicalProperties.line.solidFill = _hex(colour)
        s.graphicalProperties.line.width = 28000 if dash == "solid" else 19000
        if dash != "solid":
            s.graphicalProperties.line.dashStyle = dash
        s.marker.symbol = "none"
    chart.set_categories(Reference(ws, min_col=year_col, min_row=header_row + 1, max_row=last_row))

    cs = wb.create_chartsheet("Glide Path Chart")
    cs.add_chart(chart)
    _tab(cs)


# ── Combo charts with a subtitle (US workbook) ──────────────────────────────────

def _title2(text: str, subtitle: str) -> Title:
    """Bold title with a smaller second line, non-overlay."""
    p1 = Paragraph(pPr=ParagraphProperties(defRPr=_chars(CHART_TITLE_PT, True, P.NAVY)),
                   r=[RegularTextRun(rPr=_chars(CHART_TITLE_PT, True, P.NAVY), t=text)])
    p2 = Paragraph(pPr=ParagraphProperties(defRPr=_chars(8.5, False, P.MUTED)),
                   r=[RegularTextRun(rPr=_chars(8.5, False, P.MUTED), t=subtitle)])
    return Title(tx=Text(rich=RichText(bodyPr=RichTextProperties(), p=[p1, p2])), overlay=False)


def _gridlines():
    from openpyxl.chart.axis import ChartLines
    from openpyxl.chart.shapes import GraphicalProperties
    from openpyxl.drawing.line import LineProperties
    return ChartLines(spPr=GraphicalProperties(ln=LineProperties(solidFill=_hex(P.LINE))))


def _legend(chart, pt: float = 9) -> None:
    chart.legend.position = "b"
    chart.legend.overlay = False
    chart.legend.txPr = RichText(bodyPr=RichTextProperties(),
                                 p=[Paragraph(pPr=ParagraphProperties(defRPr=_chars(pt)),
                                              endParaRPr=_chars(pt))])


def _rotated_ticks(axis, deg: int, pt: float = TICK_PT) -> None:
    axis.txPr = RichText(bodyPr=RichTextProperties(rot=deg * 60000, vert="horz"),
                         p=[Paragraph(pPr=ParagraphProperties(defRPr=_chars(pt, color=P.INK)),
                                      endParaRPr=_chars(pt, color=P.INK))])


def _chartsheet(wb, chart, name: str, index: int | None) -> None:
    cs = wb.create_chartsheet(name, index)
    cs.add_chart(chart)
    _tab(cs)


def add_mac_combo_chartsheet(wb, ws, header_row: int, last_row: int, label_col: int,
                             bar_cols: tuple[int, int], cum_col: int, title: str, subtitle: str,
                             currency: str, index: int | None = None, name: str = "MAC Chart") -> None:
    """MAC by measure as columns (two series: in the package shown / not), cumulative
    abatement as a line on the right axis. Series values are #N/A where a measure is
    not in that series, so every measure has exactly one bar."""
    from openpyxl.chart import BarChart, LineChart, Reference
    from openpyxl.chart.axis import ChartLines
    from openpyxl.chart.shapes import GraphicalProperties

    bar = BarChart()
    bar.type, bar.grouping, bar.overlap, bar.gapWidth = "col", "clustered", 100, 35
    bar.width, bar.height = CHART_WIDTH_CM, CHART_HEIGHT_CM
    bar.title = _title2(title, subtitle)
    for col, colour in zip(bar_cols, (P.TEAL, P.FAINT)):
        bar.add_data(Reference(ws, min_col=col, min_row=header_row, max_row=last_row), titles_from_data=True)
        s = bar.series[-1]
        s.graphicalProperties.solidFill = _hex(colour)
        s.graphicalProperties.line.solidFill = _hex(colour)
        s.invertIfNegative = False
    cats = Reference(ws, min_col=label_col, min_row=header_row + 1, max_row=last_row)
    bar.set_categories(cats)
    bar.x_axis.delete = False
    bar.x_axis.tickLblPos = "low"            # names below the plot, clear of negative bars
    bar.x_axis.title = None
    _rotated_ticks(bar.x_axis, -45, 7.5)
    bar.y_axis.delete = False
    bar.y_axis.title = _title(f"Marginal abatement cost ({currency}/tCO₂e)", rotate_deg=-90)
    bar.y_axis.numFmt = f'"{currency}"#,##0;-"{currency}"#,##0'
    bar.y_axis.majorGridlines = _gridlines()
    _tick_font(bar.y_axis)

    line = LineChart()
    line.add_data(Reference(ws, min_col=cum_col, min_row=header_row, max_row=last_row), titles_from_data=True)
    ls = line.series[0]
    ls.smooth = False
    ls.graphicalProperties.line.solidFill = _hex(P.NAVY)
    ls.graphicalProperties.line.width = 22000
    ls.marker.symbol = "none"           # markers can drift from the line in Excel's PDF export
    line.y_axis.axId = 200
    line.y_axis.crosses = "max"
    line.y_axis.delete = False
    line.y_axis.majorGridlines = None
    line.y_axis.numFmt = "#,##0"
    line.y_axis.title = _title("Cumulative abatement (tCO₂e/yr)", rotate_deg=-90)
    _tick_font(line.y_axis)
    bar += line
    _legend(bar)
    _chartsheet(wb, bar, name, index)


def add_glide_combo_chartsheet(wb, ws, header_row: int, last_row: int, year_col: int,
                               series: list[tuple[int, str, str]], title: str, subtitle: str,
                               bars: list[tuple[int, str]] = (), index: int | None = None,
                               name: str = "Glide Path Chart") -> None:
    """Lines [(column, colour, dash)] plus optional columns [(column, colour)] on the same axes;
    series names come from the header row. No markers: Excel's PDF export of chart sheets
    can draw line markers away from their points."""
    from openpyxl.chart import BarChart, LineChart, Reference

    cats = Reference(ws, min_col=year_col, min_row=header_row + 1, max_row=last_row)
    line = LineChart()
    for col, colour, dash in series:
        line.add_data(Reference(ws, min_col=col, min_row=header_row, max_row=last_row), titles_from_data=True)
        s = line.series[-1]
        s.smooth = False
        s.graphicalProperties.line.solidFill = _hex(colour)
        s.graphicalProperties.line.width = 30000 if dash == "solid" else 20000
        if dash != "solid":
            s.graphicalProperties.line.dashStyle = dash
        s.marker.symbol = "none"
    line.set_categories(cats)
    if bars:
        chart = BarChart()
        chart.type, chart.gapWidth = "col", 150
        for col, colour in bars:
            chart.add_data(Reference(ws, min_col=col, min_row=header_row, max_row=last_row), titles_from_data=True)
            b = chart.series[-1]
            b.graphicalProperties.solidFill = _hex(colour)
            b.graphicalProperties.line.solidFill = _hex(colour)
        chart.set_categories(cats)
        chart += line
    else:
        chart = line
    chart.width, chart.height = CHART_WIDTH_CM, CHART_HEIGHT_CM
    chart.title = _title2(title, subtitle)
    chart.x_axis.title = _title("Year")
    chart.y_axis.title = _title("Emissions, Scope 1 + 2 (tCO₂e/yr)", rotate_deg=-90)
    chart.y_axis.numFmt = "#,##0"
    chart.y_axis.majorGridlines = _gridlines()
    chart.y_axis.scaling.min = 0
    for ax in (chart.x_axis, chart.y_axis):
        ax.delete = False
        _tick_font(ax, 9)
    _legend(chart)
    _chartsheet(wb, chart, name, index)
