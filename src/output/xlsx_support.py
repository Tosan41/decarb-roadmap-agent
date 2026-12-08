"""
Shared helpers for the Excel exports: saved formula results and print layout.

Saved results — openpyxl writes every formula with an empty cached value, so a viewer
that does not recalculate (Excel Protected View, Quick Look, previewers, pandas or
openpyxl data_only) shows blanks and empty charts. SavedValues records, for chosen
formula cells, the value the app computed for the same figure, and writes it into
the saved file as the formula's cached result. The formula itself is unchanged, and
Excel still recalculates on open (fullCalcOnLoad) and on every edit.

Print layout — page_setup() sets orientation, fit-to-page, print area, repeated
header rows/columns and margins in one call, so every sheet's printing is deliberate.
"""

from __future__ import annotations

import math
import re
import zipfile
from io import BytesIO
from xml.sax.saxutils import escape


class _NA:
    """Cached #N/A (e.g. a chart series point deliberately left empty)."""

    def __repr__(self) -> str:
        return "#N/A"


NA = _NA()


class SavedValues:
    """Cached results for formula cells, keyed by sheet title and cell coordinate."""

    def __init__(self):
        self.values: dict[str, dict[str, object]] = {}

    def put(self, ws, row: int, col: int, formula: str, value):
        """Write `formula` to ws(row, col) and remember `value` as its saved result."""
        cell = ws.cell(row, col, formula)
        self.remember(ws, cell.coordinate, value)
        return cell

    def remember(self, ws, coord: str, value) -> None:
        if isinstance(value, bool) or value is None:
            raise ValueError(f"{ws.title}!{coord}: unsupported saved value {value!r}")
        if isinstance(value, float) and not math.isfinite(value):
            raise ValueError(f"{ws.title}!{coord}: non-finite saved value {value!r}")
        self.values.setdefault(ws.title, {})[coord] = value

    def get(self, sheet: str, coord: str):
        return self.values.get(sheet, {}).get(coord)

    # ── writing into the saved package ───────────────────────────────────────────
    @staticmethod
    def _sheet_paths(z: zipfile.ZipFile) -> dict[str, str]:
        """Sheet title → part name, from workbook.xml and its relationships."""
        wbx = z.read("xl/workbook.xml").decode("utf-8")
        rels = z.read("xl/_rels/workbook.xml.rels").decode("utf-8")
        targets = {m.group(1): m.group(2) for m in re.finditer(
            r'<Relationship[^>]*?Id="([^"]+)"[^>]*?Target="([^"]+)"', rels)}
        targets.update({m.group(2): m.group(1) for m in re.finditer(
            r'<Relationship[^>]*?Target="([^"]+)"[^>]*?Id="([^"]+)"', rels)})
        out = {}
        for m in re.finditer(r'<sheet\b([^>]*)/>', wbx):
            attrs = m.group(1)
            name = re.search(r'name="([^"]*)"', attrs).group(1)
            rid = re.search(r'r:id="([^"]+)"', attrs).group(1)
            t = targets[rid].lstrip("/")
            out[_unescape(name)] = t if t.startswith("xl/") else "xl/" + t
        return out

    def inject(self, data: bytes) -> bytes:
        """Return the package with every remembered value written as a cached result."""
        src = zipfile.ZipFile(BytesIO(data))
        paths = self._sheet_paths(src)
        by_path = {paths[t]: v for t, v in self.values.items()}
        missing = set(self.values) - set(paths)
        if missing:
            raise ValueError(f"saved values for unknown sheets: {sorted(missing)}")
        out = BytesIO()
        with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as dst:
            for item in src.infolist():
                body = src.read(item.filename)
                vals = by_path.get(item.filename)
                if vals:
                    body = _inject_sheet(body.decode("utf-8"), vals, item.filename).encode("utf-8")
                if item.filename == "xl/workbook.xml":
                    body = fix_local_sheet_ids(body.decode("utf-8")).encode("utf-8")
                dst.writestr(item, body)
        return out.getvalue()

    def inject_file(self, path: str) -> None:
        with open(path, "rb") as f:
            data = f.read()
        with open(path, "wb") as f:
            f.write(self.inject(data))


def fix_local_sheet_ids(wbx: str) -> str:
    """Point each sheet-scoped defined name (print area, print titles) at the sheet it names.

    localSheetId is the position in <sheets>, chart sheets included. openpyxl counts
    worksheets only, so a chart sheet placed before a worksheet shifts every later print
    area onto the wrong tab, and Excel then rejects the names (#NAME? everywhere)."""
    names = [_unescape(m.group(1)) for m in re.finditer(r'<sheet\b[^>]*?name="([^"]*)"', wbx)]

    def sub(m):
        body = _unescape(m.group(3))
        sheet = body.split("!")[0].strip("'").replace("''", "'")
        if sheet not in names:
            return m.group(0)
        return f'{m.group(1)}localSheetId="{names.index(sheet)}"{m.group(2)}>{m.group(3)}</definedName>'
    return re.sub(r'(<definedName\b[^>]*?)localSheetId="\d+"([^>]*)>([^<]*)</definedName>', sub, wbx)


def _unescape(s: str) -> str:
    return (s.replace("&lt;", "<").replace("&gt;", ">").replace("&quot;", '"')
            .replace("&apos;", "'").replace("&amp;", "&"))


_CELL = re.compile(r'<c r="([A-Z]+[0-9]+)"([^>]*?)>(<f>.*?</f>)<v ?/></c>|'
                   r'<c r="([A-Z]+[0-9]+)"([^>]*?)>(<f>.*?</f>)<v></v></c>', re.S)


def _inject_sheet(xml: str, vals: dict, part: str) -> str:
    done = set()

    def sub(m):
        coord = m.group(1) or m.group(4)
        attrs = m.group(2) if m.group(1) else m.group(5)
        f = m.group(3) if m.group(1) else m.group(6)
        if coord not in vals:
            return m.group(0)
        attrs = re.sub(r'\s+t="[^"]*"', "", attrs)
        v = vals[coord]
        done.add(coord)
        if v is NA:
            return f'<c r="{coord}"{attrs} t="e">{f}<v>#N/A</v></c>'
        if isinstance(v, str):
            return f'<c r="{coord}"{attrs} t="str">{f}<v>{escape(v)}</v></c>'
        return f'<c r="{coord}"{attrs}>{f}<v>{repr(float(v))}</v></c>'

    xml = _CELL.sub(sub, xml)
    missed = set(vals) - done
    if missed:
        raise ValueError(f"{part}: no formula cell for saved values at {sorted(missed)[:8]}")
    return xml


# ── Print layout ──────────────────────────────────────────────────────────────────

def page_setup(ws, *, landscape: bool, area: str | None = None, fit_width: int = 1,
               fit_height: int = 0, title_rows: str | None = None, title_cols: str | None = None,
               paper: int = 1, margins: tuple[float, float, float, float] = (0.4, 0.4, 0.5, 0.5),
               center: bool = False, footer: str | None = None) -> None:
    """Deliberate print settings. fit_height=0 means as many pages tall as needed.
    paper 1 = US Letter, 9 = A4. margins = (left, right, top, bottom) inches."""
    ps = ws.page_setup
    ps.orientation = "landscape" if landscape else "portrait"
    ps.paperSize = paper
    ps.fitToWidth = fit_width
    ps.fitToHeight = fit_height
    ws.sheet_properties.pageSetUpPr.fitToPage = True
    if area:
        ws.print_area = area
    if title_rows:
        ws.print_title_rows = title_rows
    if title_cols:
        ws.print_title_cols = title_cols
    left, right, top, bottom = margins
    ws.page_margins.left, ws.page_margins.right = left, right
    ws.page_margins.top, ws.page_margins.bottom = top, bottom
    ws.page_margins.header, ws.page_margins.footer = 0.2, 0.2
    ws.print_options.horizontalCentered = center
    ws.oddFooter.center.text = footer or "&A — page &P of &N"
    ws.oddFooter.center.size = 8


def text_height(text: str, width_chars: float, pt: float = 11, min_lines: int = 1) -> float:
    """Row height (points) for wrapped text in a cell `width_chars` wide (Excel column units).
    Excel does not auto-fit merged cells, so wrapped merged text needs an explicit height."""
    usable = max(width_chars * 1.0 * 11 / pt - 2, 8)        # ~1 glyph per width unit at 11 pt (conservative)
    lines = 0
    for para in str(text or "").split("\n"):
        lines += max(1, math.ceil(len(para) / usable))
    return round(max(lines, min_lines) * pt * 1.36 + 4, 1)
