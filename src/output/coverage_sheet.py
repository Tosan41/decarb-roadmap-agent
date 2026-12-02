"""'Coverage & Location' workbook sheet — shared by the US and European workbooks.
Built from src.scenario.scenario_record, like the app panel, memo and JSON export."""

from __future__ import annotations

from openpyxl.styles import Alignment, Font

from src.scenario import coverage_rows, location_rows, scenario_record

SHEET = "Coverage & Location"


def write_coverage_sheet(wb, rm) -> None:
    from src.output.excel_workbook import _write_header_row
    rec = scenario_record(rm)
    ws = wb.create_sheet(SHEET)
    ws["A1"] = "Coverage & Location"
    ws["A1"].font = Font(bold=True, size=13)
    ws["A2"] = (f"Analysis date: {rec['analysis_date']}. Reporting currency: "
                f"{rec['settings']['reporting_currency']}. Portfolio default country: "
                f"{rec['settings']['default_country'] or 'none'} (applies only to sites without "
                f"a country). Interface language: {rec['settings']['interface_language']}.")
    ws["A3"] = rec["rollup"].get("text", "")
    for c in ("A2", "A3"):
        ws[c].alignment = Alignment(wrap_text=True)
        ws.merge_cells(f"{c}:L{c[1:]}")
    ws.row_dimensions[3].height = 30

    r = 5
    ws.cell(r, 1, "Assessment coverage by site").font = Font(bold=True, size=11)
    rows = coverage_rows(rec)
    _write_header_row(ws, r + 1, rows[0])
    r += 2
    for row in rows[1:]:
        for j, v in enumerate(row, start=1):
            ws.cell(r, j, v)
        r += 1
    ws.cell(r, 1, "Levels: localised = national data, rules and sources built in · screening = "
                  "measure physics with site-supplied data · site-supplied = user inputs with "
                  "sources · missing input = cannot calculate · not assessed = no coverage "
                  "(Funding not assessed / Local regulatory checks not assessed)."
            ).font = Font(italic=True, size=9)
    r += 2

    ws.cell(r, 1, "Location (Impact PPA handoff: buyer load location and electricity market; "
                  "generation project location is set in the PPA phase)").font = Font(bold=True, size=11)
    rows = location_rows(rec)
    _write_header_row(ws, r + 1, rows[0])
    r += 2
    for row in rows[1:]:
        for j, v in enumerate(row, start=1):
            ws.cell(r, j, v)
        r += 1
    r += 1

    if rec["exchange_rates"]:
        ws.cell(r, 1, "Exchange-rate basis for financial rollups").font = Font(bold=True, size=11)
        _write_header_row(ws, r + 1, ["Currency", "Rate (1 unit = … reporting)", "Basis", "Date", "Reporting"])
        r += 2
        for fx in rec["exchange_rates"]:
            for j, k in enumerate(("currency", "rate", "basis", "as_of", "reporting"), start=1):
                ws.cell(r, j, fx[k])
            r += 1
        r += 1

    ws.cell(r, 1, "Missing inputs, site-supplied inputs and sources").font = Font(bold=True, size=11)
    _write_header_row(ws, r + 1, ["Site", "Kind", "Item", "Value (site currency)", "Source / detail"])
    r += 2
    any_row = False
    for s in rec["sites"]:
        cov = s["coverage"] or {"missing_inputs": []}
        lines = ([("Missing input", m, "", "Supply to calculate") for m in cov["missing_inputs"]]
                 + [("Supplied input", i["input"], i["value"], i["source"]) for i in s["local_inputs"]]
                 + [("Assumption", a, "", "") for a in s["assumptions"]]
                 + [("Screening only", f"{m['id']} {m['name']}",
                     f"{m['final_kwh']:,} kWh/yr · {m['co2_t']:.2f} t CO₂/yr",
                     f"{m['missing']} — {m['basis']}") for m in s["screening_only_measures"]])
        if s["fx_note"]:
            lines.append(("Currency", s["currency"], "", s["fx_note"]))
        for kind, item, val, src in lines:
            for j, v in enumerate([s["name"], kind, item, val, src], start=1):
                ws.cell(r, j, v).alignment = Alignment(wrap_text=j in (3, 5), vertical="top")
            r += 1
            any_row = True
    if not any_row:
        ws.cell(r, 1, "None — all sites use fully localised data.")
    for col, w in zip("ABCDEFGHIJKLM", [24, 22, 46, 22, 60, 13, 13, 16, 13, 16, 10, 12, 12]):
        ws.column_dimensions[col].width = w
