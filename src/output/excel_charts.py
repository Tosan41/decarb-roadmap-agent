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
