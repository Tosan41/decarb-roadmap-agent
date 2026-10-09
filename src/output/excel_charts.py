"""
Native Excel chart sheets (openpyxl) built from cell references in the
workbook, so they update when the underlying data or assumptions change.
"""

from __future__ import annotations

from src.output import palette as P


def _hex(c: str) -> str:
    return c.lstrip("#").upper()


def _tab(cs) -> None:
    from openpyxl.chartsheet.properties import ChartsheetProperties
    from openpyxl.styles.colors import Color
    cs.sheetPr = ChartsheetProperties(tabColor=Color(rgb="FF" + _hex(P.TEAL)))


def add_mac_chartsheet(wb, ws, header_row: int, last_row: int, name_col: int, mac_col: int,
                       negative: list[bool], currency: str, title: str = "MAC Curve") -> None:
    """Horizontal bars sorted by MAC; teal = saves money (negative MAC), amber = costs money."""
    from openpyxl.chart import BarChart, Reference
    from openpyxl.chart.marker import DataPoint

    chart = BarChart()
    chart.type = "bar"
    chart.style = 2
    chart.title = f"{title} — {currency}/tCO₂e (negative = saves money)"
    chart.y_axis.title = f"Marginal abatement cost ({currency}/tCO₂e)"
    chart.x_axis.title = None
    chart.y_axis.numFmt = f'"{currency}"#,##0'
    chart.x_axis.scaling.orientation = "maxMin"     # cheapest measure at the top
    chart.x_axis.delete = False
    chart.y_axis.delete = False
    chart.y_axis.majorGridlines = None
    chart.gapWidth = 40
    chart.legend = None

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
    chart.title = title
    chart.style = 2
    chart.y_axis.title = "tCO₂e/yr"
    chart.x_axis.title = "Year"
    chart.y_axis.numFmt = "#,##0"
    chart.x_axis.delete = False
    chart.y_axis.delete = False
    chart.legend.position = "b"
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
