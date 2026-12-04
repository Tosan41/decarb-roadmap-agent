"""
RFP Comparison Excel workbook generator.

6-tab workbook for comparing multiple projects in a bid evaluation:
  Summary (ranked) | Dimension Comparison | Sub-indicator Detail |
  Financial Summary | Risk Flags | Recommendation
"""

from __future__ import annotations

from io import BytesIO
from typing import List, Union

from openpyxl import Workbook
from openpyxl.styles import Alignment, Border, Font, PatternFill, Side
from openpyxl.utils import get_column_letter

from src.impact_ppa.scoring.synthesis import monetised_overlap

TEAL    = "FF007070"
TEAL_LT = "FFD0EEEE"
GREY    = "FFD9D9D9"
WHITE   = "FFFFFFFF"
RED     = "FFFCE8E8"
AMBER   = "FFFEF3CD"
GREEN   = "FFE8F8EF"
BLACK   = "FF1A1A2E"

DIM_COLORS = {
    "public_health":        "FF1D9E75",
    "economic_development": "FF378ADD",
    "ecosystem_services":   "FF534AB7",
    "community_benefits":   "FFD85A30",
    "grid_reliability":     "FFBA7517",
}
DIM_KEYS = [
    "public_health", "economic_development",
    "ecosystem_services", "community_benefits", "grid_reliability",
]
DIM_LABELS = {
    "public_health":        "Public Health",
    "economic_development": "Economic Dev.",
    "ecosystem_services":   "Ecosystem Svc.",
    "community_benefits":   "Community Ben.",
    "grid_reliability":     "Grid & Reliability",
}


def _fill(c):  return PatternFill("solid", fgColor=c)
def _font(bold=False, size=10, color=BLACK, name="Calibri"):
    return Font(name=name, size=size, bold=bold, color=color)
def _border():
    s = Side(style="thin", color="FFB0B0B0")
    return Border(left=s, right=s, top=s, bottom=s)
def _center(): return Alignment(horizontal="center", vertical="center", wrap_text=True)
def _left():   return Alignment(horizontal="left",   vertical="center", wrap_text=True)


def _hdr(ws, row, col, text, bg=TEAL, fg="FFFFFFFF", size=10):
    c = ws.cell(row=row, column=col, value=text)
    c.font = _font(bold=True, size=size, color=fg)
    c.fill = _fill(bg)
    c.alignment = _center()
    c.border = _border()
    return c


def _cell(ws, row, col, value, bg=WHITE, bold=False, align="center"):
    c = ws.cell(row=row, column=col, value=value)
    c.font = _font(bold=bold)
    c.fill = _fill(bg)
    c.alignment = _center() if align == "center" else _left()
    c.border = _border()
    return c


def _score_bg(score: float) -> str:
    if score >= 70: return GREEN
    if score >= 50: return TEAL_LT
    if score >= 30: return AMBER
    return RED


# ─── Tab 1: Summary ───────────────────────────────────────────────────────────

def _build_summary(ws, results, ranked):
    ws.title = "Summary"
    ws.row_dimensions[1].height = 28

    _hdr(ws, 1, 1, "Impact PPA — RFP Comparison Report", bg=TEAL, size=13)
    ws.merge_cells(f"A1:{get_column_letter(10)}1")
    ws["A1"].alignment = _center()

    row = 2
    headers = ["Rank", "Project", "State", "MW", "Composite Score",
               "Societal NPV ($)", "EJ Community", "IRA Eligible", "Priority", "Technology"]
    for col, h in enumerate(headers, 1):
        _hdr(ws, row, col, h, bg=GREY, fg=BLACK)
    row += 1

    for rank, r in enumerate(ranked, 1):
        score_bg = _score_bg(r.composite_score)
        _cell(ws, row, 1,  rank, bg=WHITE, bold=True)
        _cell(ws, row, 2,  r.project.name,       bg=WHITE, align="left")
        _cell(ws, row, 3,  r.project.state,       bg=WHITE)
        _cell(ws, row, 4,  r.project.capacity_mw, bg=WHITE)
        _cell(ws, row, 5,  round(r.composite_score, 1), bg=score_bg, bold=True)
        _cell(ws, row, 6,  f"${r.grand_unified_npv:,.0f}", bg=WHITE)
        _cell(ws, row, 7,  "Yes" if r.ej_community_flag    else "No", bg=WHITE)
        _cell(ws, row, 8,  "Yes" if r.ira_energy_community else "No", bg=WHITE)
        _cell(ws, row, 9,  r.engagement_priority.upper(), bg=WHITE)
        _cell(ws, row, 10, r.project.technology.value, bg=WHITE, align="left")
        row += 1

    ws.column_dimensions["A"].width = 6
    ws.column_dimensions["B"].width = 26
    ws.column_dimensions["C"].width = 12
    ws.column_dimensions["D"].width = 8
    ws.column_dimensions["E"].width = 16
    ws.column_dimensions["F"].width = 18
    ws.column_dimensions["G"].width = 14
    ws.column_dimensions["H"].width = 12
    ws.column_dimensions["I"].width = 12
    ws.column_dimensions["J"].width = 24


# ─── Tab 2: Dimension Comparison ─────────────────────────────────────────────

def _build_dim_comparison(ws, results, ranked):
    ws.title = "Dimension Comparison"

    _hdr(ws, 1, 1, "Five-Dimension Score Matrix", bg=TEAL, size=12)
    ws.merge_cells(f"A1:{get_column_letter(len(DIM_KEYS)+2)}1")
    ws["A1"].alignment = _center()

    row = 2
    _hdr(ws, row, 1, "Rank", bg=GREY, fg=BLACK)
    _hdr(ws, row, 2, "Project", bg=GREY, fg=BLACK)
    for col, key in enumerate(DIM_KEYS, 3):
        _hdr(ws, row, col, DIM_LABELS[key], bg=DIM_COLORS[key], fg="FFFFFFFF")
    row += 1

    for rank, r in enumerate(ranked, 1):
        dim_map = {
            "public_health":        r.public_health,
            "economic_development": r.economic_development,
            "ecosystem_services":   r.ecosystem_services,
            "community_benefits":   r.community_benefits,
            "grid_reliability":     r.grid_reliability,
        }
        _cell(ws, row, 1, rank, bold=True)
        _cell(ws, row, 2, r.project.name, align="left")
        for col, key in enumerate(DIM_KEYS, 3):
            score = dim_map[key].score
            _cell(ws, row, col, round(score, 1), bg=_score_bg(score))
        row += 1

    ws.column_dimensions["A"].width = 6
    ws.column_dimensions["B"].width = 26
    for col_idx in range(3, len(DIM_KEYS)+3):
        ws.column_dimensions[get_column_letter(col_idx)].width = 15


# ─── Tab 3: Sub-Indicator Detail ──────────────────────────────────────────────

def _build_sub_detail(ws, results, ranked):
    ws.title = "Sub-indicator Detail"
    row = 1
    for key in DIM_KEYS:
        _hdr(ws, row, 1, DIM_LABELS[key], bg=DIM_COLORS[key], fg="FFFFFFFF", size=11)
        ws.merge_cells(f"A{row}:{get_column_letter(len(ranked)+1)}{row}")
        ws[f"A{row}"].alignment = _center()
        row += 1

        dim_map = {
            "public_health":        ranked[0].public_health,
            "economic_development": ranked[0].economic_development,
            "ecosystem_services":   ranked[0].ecosystem_services,
            "community_benefits":   ranked[0].community_benefits,
            "grid_reliability":     ranked[0].grid_reliability,
        }
        sub_keys = list(getattr(ranked[0], key.replace("&","").replace(" ","_")).sub_scores.keys())

        _hdr(ws, row, 1, "Sub-score", bg=GREY, fg=BLACK)
        for col, r in enumerate(ranked, 2):
            _hdr(ws, row, col, r.project.name[:20], bg=GREY, fg=BLACK)
        row += 1

        for sub_k in sub_keys:
            _cell(ws, row, 1, sub_k.replace("_", " ").title(), align="left")
            for col, r in enumerate(ranked, 2):
                dim_obj = getattr(r, key)
                val     = dim_obj.sub_scores.get(sub_k, 0)
                _cell(ws, row, col, round(val, 1), bg=_score_bg(val))
            row += 1
        row += 1

    ws.column_dimensions["A"].width = 30
    for col_idx in range(2, len(ranked)+2):
        ws.column_dimensions[get_column_letter(col_idx)].width = 16


# ─── Tab 4: Financial Summary ─────────────────────────────────────────────────

def _build_financial(ws, results, ranked):
    ws.title = "Financial Summary"
    _hdr(ws, 1, 1, "Societal NPV Breakdown ($)", bg=TEAL, size=12)
    ws.merge_cells(f"A1:{get_column_letter(len(DIM_KEYS)+4)}1")
    ws["A1"].alignment = _center()

    row = 2
    _hdr(ws, row, 1, "Rank", bg=GREY, fg=BLACK)
    _hdr(ws, row, 2, "Project", bg=GREY, fg=BLACK)
    for col, key in enumerate(DIM_KEYS, 3):
        _hdr(ws, row, col, DIM_LABELS[key] + " NPV", bg=DIM_COLORS[key], fg="FFFFFFFF")
    _hdr(ws, row, len(DIM_KEYS)+3, "Less: CO2 overlap", bg=GREY, fg=BLACK)
    _hdr(ws, row, len(DIM_KEYS)+4, "Grand Total NPV", bg=TEAL)
    row += 1

    for rank, r in enumerate(ranked, 1):
        _cell(ws, row, 1, rank, bold=True)
        _cell(ws, row, 2, r.project.name, align="left")
        dims = [r.public_health, r.economic_development,
                r.ecosystem_services, r.community_benefits, r.grid_reliability]
        for col, dim in enumerate(dims, 3):
            _cell(ws, row, col, f"${dim.monetized_npv:,.0f}")
        ov = r.monetised_overlap or monetised_overlap(r.public_health, r.grid_reliability)
        _cell(ws, row, len(DIM_KEYS)+3, f"-${ov['npv']:,.0f}")
        _cell(ws, row, len(DIM_KEYS)+4, f"${r.grand_unified_npv:,.0f}", bold=True, bg=TEAL_LT)
        row += 1

    row += 1
    note = ws.cell(row=row, column=1, value=(
        "Grand Total = sum of dimension NPVs less avoided CO2 valued in both Public Health and Grid & "
        "Reliability; the Public Health valuation is kept so CO2 is counted once."))
    note.font = _font(size=9)
    note.alignment = _left()
    ws.merge_cells(f"A{row}:{get_column_letter(len(DIM_KEYS)+4)}{row}")
    ws.row_dimensions[row].height = 30

    ws.column_dimensions["A"].width = 6
    ws.column_dimensions["B"].width = 26
    for col_idx in range(3, len(DIM_KEYS)+5):
        ws.column_dimensions[get_column_letter(col_idx)].width = 18


# ─── Tab 5: Risk Flags ────────────────────────────────────────────────────────

def _build_risk_flags(ws, results, ranked):
    ws.title = "Risk Flags"
    _hdr(ws, 1, 1, "Risk & Eligibility Flags", bg=TEAL, size=12)
    ws.merge_cells("A1:F1")
    ws["A1"].alignment = _center()

    row = 2
    hdrs = ["Rank", "Project", "EJ Community", "IRA Energy Community", "Engagement Priority", "Data Quality"]
    for col, h in enumerate(hdrs, 1):
        _hdr(ws, row, col, h, bg=GREY, fg=BLACK)
    row += 1

    for rank, r in enumerate(ranked, 1):
        _cell(ws, row, 1, rank, bold=True)
        _cell(ws, row, 2, r.project.name, align="left")
        _cell(ws, row, 3, "Yes" if r.ej_community_flag    else "No",
              bg=AMBER if r.ej_community_flag    else WHITE)
        _cell(ws, row, 4, "Yes" if r.ira_energy_community else "No",
              bg=GREEN  if r.ira_energy_community else WHITE)
        pri = r.engagement_priority.upper()
        pri_bg = RED if pri == "CRITICAL" else AMBER if pri == "ENHANCED" else GREEN
        _cell(ws, row, 5, pri, bg=pri_bg)

        quality_flags = [
            r.public_health.data_quality_flag,
            r.economic_development.data_quality_flag,
        ]
        _cell(ws, row, 6, " / ".join(set(quality_flags)))
        row += 1

    for col_letter, w in {"A":6,"B":26,"C":16,"D":20,"E":18,"F":16}.items():
        ws.column_dimensions[col_letter].width = w


# ─── Tab 6: Recommendation ────────────────────────────────────────────────────

def _build_recommendation(ws, results, ranked):
    ws.title = "Recommendation"
    _hdr(ws, 1, 1, "Auto-Generated Recommendation", bg=TEAL, size=12)
    ws.merge_cells("A1:B1")
    ws["A1"].alignment = _center()
    ws.row_dimensions[1].height = 24

    top = ranked[0]
    row = 3

    lines = [
        ("Top-ranked project", top.project.name),
        ("Composite score",    f"{top.composite_score:.1f} / 100"),
        ("Societal NPV",       f"${top.grand_unified_npv:,.0f}"),
        ("EJ community",       "Yes" if top.ej_community_flag else "No"),
        ("IRA eligible",       "Yes" if top.ira_energy_community else "No"),
        ("Engagement",         top.engagement_priority.upper()),
    ]
    for label, val in lines:
        c1 = ws.cell(row=row, column=1, value=label)
        c1.font = _font(bold=True); c1.fill = _fill(GREY); c1.alignment = _left(); c1.border = _border()
        c2 = ws.cell(row=row, column=2, value=val)
        c2.font = _font(); c2.fill = _fill(WHITE); c2.alignment = _left(); c2.border = _border()
        row += 1

    row += 1
    ws.cell(row=row, column=1, value="Narrative").font = _font(bold=True, size=11)
    row += 1

    n = len(ranked)
    ej_count  = sum(1 for r in ranked if r.ej_community_flag)
    ira_count = sum(1 for r in ranked if r.ira_energy_community)

    narrative = (
        f"Based on a five-dimension societal impact analysis of {n} project(s), "
        f"{top.project.name} ranks first with a composite score of "
        f"{top.composite_score:.1f}/100 and a grand unified societal NPV of "
        f"${top.grand_unified_npv:,.0f} over the contract term.\n\n"
        f"Of the {n} projects evaluated, {ej_count} are located in Justice40-designated "
        f"EJ communities and {ira_count} qualify for IRA Section 48(e) energy community "
        f"bonus credits.\n\n"
        f"The top project scores particularly well on "
    )

    dim_scores = {
        "Public Health":        top.public_health.score,
        "Economic Development": top.economic_development.score,
        "Ecosystem Services":   top.ecosystem_services.score,
        "Community Benefits":   top.community_benefits.score,
        "Grid & Reliability":   top.grid_reliability.score,
    }
    best_dim = max(dim_scores, key=dim_scores.get)
    narrative += f"{best_dim} ({dim_scores[best_dim]:.1f}/100). "

    worst_dim = min(dim_scores, key=dim_scores.get)
    if dim_scores[worst_dim] < 50:
        narrative += (
            f"The lowest dimension is {worst_dim} ({dim_scores[worst_dim]:.1f}/100), "
            f"which may warrant further investigation depending on client priorities."
        )
    else:
        narrative += "All dimensions score above 50, indicating broad societal value."

    c = ws.cell(row=row, column=1, value=narrative)
    c.font      = _font(size=10)
    c.alignment = Alignment(horizontal="left", vertical="top", wrap_text=True)
    ws.merge_cells(f"A{row}:B{row+10}")
    ws.row_dimensions[row].height = 160

    ws.column_dimensions["A"].width = 26
    ws.column_dimensions["B"].width = 50


# ─── Public API ───────────────────────────────────────────────────────────────

def generate_rfp_comparison(
    results: List,
    output_path: Union[str, BytesIO],
) -> Union[str, BytesIO]:
    """
    Generate a 6-tab RFP comparison Excel workbook.

    Args:
        results:     list of ImpactAnalysis objects
        output_path: file path (str) or BytesIO buffer

    Returns:
        output_path unchanged
    """
    if not results:
        raise ValueError("results list is empty — nothing to compare")

    ranked = sorted(results, key=lambda r: r.composite_score, reverse=True)
    wb     = Workbook()

    _build_summary(wb.active, results, ranked)
    _build_dim_comparison(wb.create_sheet(), results, ranked)
    _build_sub_detail(wb.create_sheet(), results, ranked)
    _build_financial(wb.create_sheet(), results, ranked)
    _build_risk_flags(wb.create_sheet(), results, ranked)
    _build_recommendation(wb.create_sheet(), results, ranked)

    wb.save(output_path)
    return output_path
