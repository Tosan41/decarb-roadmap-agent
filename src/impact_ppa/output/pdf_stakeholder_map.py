"""
Stakeholder Map PDF generator.

Three-page PDF:
  1. Power-Interest Grid  -- 2x2 matrix with stakeholder positions
  2. Stakeholder Register -- engagement strategy table
  3. Engagement Timeline  -- phase-by-phase plan
"""

from __future__ import annotations

from io import BytesIO
from itertools import zip_longest
from typing import Any, Dict, List, Union

from fpdf import FPDF

# ── Colour palette (matches EJ report) ───────────────────────────────────────
TEAL   = (0,   128, 128)
LTEAL  = (224, 242, 242)
GREY   = (245, 245, 245)
DKGREY = (80,  80,  80)
BLACK  = (30,  30,  30)
AMBER_BG = (255, 248, 220)
AMBER_TX = (150, 85, 0)

_FALLBACK_NOTE = (
    "Note: EJScreen tract-level data was unavailable at time of analysis. "
    "Community benefit scores use national averages and should be verified."
)

QFILL: Dict[str, tuple] = {
    "Manage Closely": (255, 232, 232),
    "Keep Satisfied": (255, 248, 220),
    "Keep Informed":  (224, 242, 255),
    "Monitor":        (245, 245, 245),
}
QACC: Dict[str, tuple] = {
    "Manage Closely": (160, 20,  20),
    "Keep Satisfied": (150, 85,   0),
    "Keep Informed":  (20,  90, 160),
    "Monitor":        (100, 100, 100),
}
PRI_COLOR = {
    "High":   (160, 20,  20),
    "Medium": (150, 85,   0),
    "Low":    (100, 100, 100),
}
ENGAGE_COLOR = {
    "Collaborate": (0,  128, 128),
    "Involve":     (29,  90, 160),
    "Consult":     (150, 85,   0),
    "Inform":      (100, 100, 100),
}


# ── Quadrant classifier ───────────────────────────────────────────────────────

def _q(power: float, interest: float) -> str:
    if power >= 5 and interest >= 5:
        return "Manage Closely"
    if power >= 5:
        return "Keep Satisfied"
    if interest >= 5:
        return "Keep Informed"
    return "Monitor"


# ── Stakeholder builder ───────────────────────────────────────────────────────

def _build_stakeholders(result) -> List[Dict[str, Any]]:
    ej_flag  = result.ej_community_flag
    ira_flag = result.ira_energy_community
    state    = result.project.state
    raw_county = result.project.county or result.census_data.county_name or ""
    county = raw_county.split(",")[0].strip() or "Local"
    pri = result.engagement_priority.lower()

    rows: List[Dict[str, Any]] = [
        dict(
            role=f"{county} Board of Commissioners",
            org="County Government",
            power=8.5, interest=7.0,
            engagement="Collaborate",
            channel="One-on-one meetings; public hearings",
            priority="High",
            concerns="Property tax revenue, land use zoning, local "
                     "employment, road/utility access agreements",
            phases=(True, True, True, True),
        ),
        dict(
            role=f"{state} Dept. of Environmental Quality",
            org="State Environmental Regulator",
            power=9.0, interest=5.5,
            engagement="Consult",
            channel="Formal permitting filings; pre-app meetings",
            priority="High",
            concerns="Air/water permits, stormwater NPDES, wildlife "
                     "mitigation plans, visual impact assessment",
            phases=(True, True, False, False),
        ),
        dict(
            role=f"{state} Public Utilities Commission",
            org="State Energy Regulator",
            power=8.0, interest=4.0,
            engagement="Inform",
            channel="Written regulatory filings; annual reports",
            priority="Medium",
            concerns="Interconnection process, retail rate impacts, "
                     "RPS compliance, renewable energy credit reporting",
            phases=(True, True, False, True),
        ),
        dict(
            role="Regional ISO / Transmission Operator",
            org="Grid Operator",
            power=9.0, interest=5.0,
            engagement="Collaborate",
            channel="Interconnection study process; technical sessions",
            priority="High",
            concerns="Queue position, interconnection upgrade costs, "
                     "grid stability, capacity credit methodology",
            phases=(True, True, False, True),
        ),
        dict(
            role=f"{county} Workforce Development Board",
            org="Workforce Agency",
            power=3.5, interest=8.0,
            engagement="Involve",
            channel="Community meetings; partnership MOU; hiring events",
            priority="Medium",
            concerns="Local hire commitments, apprenticeship programs, "
                     "prevailing wage compliance, workforce diversity",
            phases=(True, False, True, False),
        ),
        dict(
            role="Agricultural & Landowner Groups",
            org="Farm Bureau / Land Associations",
            power=5.5, interest=8.5,
            engagement="Collaborate",
            channel="One-on-one meetings; lease negotiation sessions",
            priority="High",
            concerns="Agrivoltaic/dual-use options, drainage impacts, "
                     "property value, lease term fairness",
            phases=(True, True, False, True),
        ),
        dict(
            role=f"{county} School District(s)",
            org="Local Education",
            power=2.5, interest=7.5,
            engagement="Inform",
            channel="School board presentations; written updates",
            priority="Medium",
            concerns="Property tax revenue for school funding, STEM "
                     "partnership opportunities, local contractor hiring",
            phases=(True, False, False, True),
        ),
        dict(
            role="Neighboring Community Leaders",
            org="Local Government / Civic Orgs",
            power=3.0, interest=6.5,
            engagement="Inform",
            channel="Public open houses; project newsletter",
            priority="Medium",
            concerns="Visual/noise impacts, construction traffic, "
                     "property values, light and glare",
            phases=(True, True, True, False),
        ),
        dict(
            role="Tribal Historic Preservation Office",
            org="Tribal Authorities",
            power=7.0, interest=6.0,
            engagement="Consult",
            channel="Government-to-government; NHPA Sec. 106 process",
            priority="High",
            concerns="Cultural resource surveys, sacred/ancestral sites, "
                     "treaty rights, consultation documentation",
            phases=(True, True, False, False),
        ),
        dict(
            role="Regional Environmental NGOs",
            org="Conservation Organizations",
            power=4.5, interest=6.0,
            engagement="Involve",
            channel="Stakeholder briefings; public comment letters",
            priority="Medium",
            concerns="Wildlife habitat and corridors, land conversion, "
                     "pollinator-friendly ground cover, cumulative impacts",
            phases=(True, True, False, True),
        ),
    ]

    if ej_flag or pri in ("enhanced", "critical"):
        rows += [
            dict(
                role="Environmental Justice Coalition",
                org="EJ / Community Org",
                power=5.0, interest=9.5,
                engagement="Collaborate",
                channel="CBA negotiations; town halls; advisory panel",
                priority="High",
                concerns="Cumulative pollution burden, CBA commitments, "
                         "health monitoring, community investment fund",
                phases=(True, True, True, True),
            ),
            dict(
                role="Community Health Advocates / Clinics",
                org="Public Health",
                power=3.0, interest=8.5,
                engagement="Involve",
                channel="Health forums; written health impact updates",
                priority="High",
                concerns="Air quality co-benefits, construction dust & noise, "
                         "health monitoring program commitments",
                phases=(True, False, True, True),
            ),
            dict(
                role="EPA Office of Environmental Justice",
                org="Federal Regulator",
                power=8.5, interest=3.5,
                engagement="Inform",
                channel="Formal submissions; Justice40 reporting portal",
                priority="High",
                concerns="Title VI compliance, disparate impact documentation, "
                         "Justice40 program reporting obligations",
                phases=(True, True, False, False),
            ),
        ]

    if ira_flag:
        rows += [
            dict(
                role="Workforce Transition Organization",
                org="IRA Energy Community",
                power=3.5, interest=9.0,
                engagement="Collaborate",
                channel="Partnership MOU; joint hiring events",
                priority="High",
                concerns="Fossil fuel worker re-training pathways, "
                         "prevailing wage + apprenticeship compliance",
                phases=(True, False, True, False),
            ),
            dict(
                role="County Economic Development Authority",
                org="IRA Energy Community",
                power=6.0, interest=9.0,
                engagement="Collaborate",
                channel="One-on-one meetings; joint press releases",
                priority="High",
                concerns="Economic transition, local supply chain, "
                         "tax base diversification, job quality metrics",
                phases=(True, True, True, True),
            ),
        ]

    for i, s in enumerate(rows):
        s["id"]      = i + 1
        s["quadrant"] = _q(s["power"], s["interest"])

    return rows


# ── Shared PDF helpers ────────────────────────────────────────────────────────

def _header(pdf: FPDF, subtitle: str, project_name: str) -> None:
    pdf.set_fill_color(*TEAL)
    pdf.rect(0, 0, 210, 22, "F")
    pdf.set_text_color(255, 255, 255)
    pdf.set_font("Helvetica", "B", 13)
    pdf.set_xy(12, 5)
    pdf.cell(160, 7, f"Stakeholder Map: {project_name[:45]}")
    pdf.set_font("Helvetica", "", 9)
    pdf.set_xy(12, 13)
    pdf.cell(160, 5, subtitle)
    pdf.set_text_color(*BLACK)


def _footer(pdf: FPDF, fallback: bool = False) -> None:
    if fallback:
        pdf.set_fill_color(*AMBER_BG)
        pdf.rect(10, 272, 190, 8, "F")
        pdf.set_font("Helvetica", "B", 7.5)
        pdf.set_text_color(*AMBER_TX)
        pdf.set_xy(12, 274)
        pdf.cell(186, 4, _FALLBACK_NOTE)

    pdf.set_fill_color(*TEAL)
    pdf.rect(0, 281, 210, 16, "F")
    pdf.set_text_color(255, 255, 255)
    pdf.set_font("Helvetica", "", 7)
    pdf.set_xy(12, 285)
    pdf.cell(150, 5,
             "Impact PPA Co-Benefits Agent  |  "
             "Stakeholder categories are indicative -- verify against local context  |  "
             "For planning use only.")
    pdf.set_xy(168, 285)
    pdf.cell(30, 5, f"Page {pdf.page_no()}", align="C")


def _section_bar(pdf: FPDF, title: str, y: float) -> float:
    pdf.set_fill_color(*LTEAL)
    pdf.rect(10, y, 190, 7, "F")
    pdf.set_text_color(*TEAL)
    pdf.set_font("Helvetica", "B", 10)
    pdf.set_xy(12, y + 1)
    pdf.cell(186, 5, title)
    pdf.set_text_color(*BLACK)
    return y + 10


# ── Page 1: Power-Interest Grid ───────────────────────────────────────────────

def _page_grid(pdf: FPDF, stakeholders: List[Dict], project_name: str, fallback: bool = False) -> None:
    pdf.add_page()
    _header(pdf, "Power-Interest Matrix -- Stakeholder Positions", project_name)

    # Grid geometry
    GX, GY = 26.0,  34.0
    GW, GH = 170.0, 148.0
    GMX = GX + GW / 2   # 111
    GMY = GY + GH / 2   # 108

    # ── Quadrant fills ────────────────────────────────────────────────────────
    fills = [
        ("Keep Satisfied",  GX,   GY,   GW/2, GH/2),
        ("Manage Closely",  GMX,  GY,   GW/2, GH/2),
        ("Monitor",         GX,   GMY,  GW/2, GH/2),
        ("Keep Informed",   GMX,  GMY,  GW/2, GH/2),
    ]
    for quad, x, y, w, h in fills:
        pdf.set_fill_color(*QFILL[quad])
        pdf.rect(x, y, w, h, "F")

    # ── Border and dividers ───────────────────────────────────────────────────
    pdf.set_draw_color(*TEAL)
    pdf.set_line_width(0.6)
    pdf.rect(GX, GY, GW, GH)
    pdf.set_line_width(0.25)
    pdf.set_dash_pattern(dash=2, gap=2)
    pdf.line(GMX, GY,      GMX, GY + GH)
    pdf.line(GX,  GMY, GX + GW, GMY)
    pdf.set_dash_pattern()

    # ── Quadrant labels ───────────────────────────────────────────────────────
    qlabels = [
        ("KEEP SATISFIED",  "High power, low interest",   GX + GW/4,  GY + GH/4,  "Keep Satisfied"),
        ("MANAGE CLOSELY",  "High power, high interest",  GMX + GW/4, GY + GH/4,  "Manage Closely"),
        ("MONITOR",         "Low power, low interest",    GX + GW/4,  GMY + GH/4, "Monitor"),
        ("KEEP INFORMED",   "Low power, high interest",   GMX + GW/4, GMY + GH/4, "Keep Informed"),
    ]
    for big, small, cx, cy, quad in qlabels:
        col = QACC[quad]
        pdf.set_text_color(*col)
        pdf.set_font("Helvetica", "B", 8.5)
        pdf.set_xy(cx - 28, cy - 6)
        pdf.cell(56, 5, big, align="C")
        pdf.set_font("Helvetica", "", 6.5)
        pdf.set_xy(cx - 28, cy)
        pdf.cell(56, 5, small, align="C")

    # ── Axis labels ───────────────────────────────────────────────────────────
    pdf.set_text_color(*DKGREY)
    pdf.set_font("Helvetica", "B", 7)

    # Left axis (POWER): HIGH top, LOW bottom
    pdf.set_xy(10, GY)
    pdf.cell(14, 6, "HIGH", align="C")
    pdf.set_xy(10, GY + GH - 6)
    pdf.cell(14, 6, "LOW", align="C")

    # Left axis: "POWER" label vertically via stacked chars (simple approach)
    pdf.set_font("Helvetica", "B", 7.5)
    pdf.set_text_color(*TEAL)
    label_chars = "POWER"
    char_h = 4.5
    start_y = GY + GH / 2 - (len(label_chars) * char_h) / 2
    for j, ch in enumerate(label_chars):
        pdf.set_xy(11, start_y + j * char_h)
        pdf.cell(8, char_h, ch, align="C")

    # Bottom axis: LOW left, HIGH right, INTEREST center
    pdf.set_font("Helvetica", "B", 7)
    pdf.set_text_color(*DKGREY)
    pdf.set_xy(GX, GY + GH + 2)
    pdf.cell(GW / 2, 5, "LOW", align="L")
    pdf.set_xy(GMX, GY + GH + 2)
    pdf.cell(GW / 2, 5, "HIGH", align="R")
    pdf.set_font("Helvetica", "B", 7.5)
    pdf.set_text_color(*TEAL)
    pdf.set_xy(GX, GY + GH + 7)
    pdf.cell(GW, 5, "INTEREST (Level of interest in project)", align="C")

    # ── Stakeholder dots ──────────────────────────────────────────────────────
    R = 3.8  # dot radius mm
    for s in stakeholders:
        dot_x = GX + (s["interest"] / 10) * GW
        dot_y = GY + GH - (s["power"] / 10) * GH
        col   = QACC[s["quadrant"]]

        pdf.set_fill_color(*col)
        pdf.set_draw_color(255, 255, 255)
        pdf.set_line_width(0.3)
        pdf.ellipse(dot_x - R, dot_y - R, 2 * R, 2 * R, "FD")

        lbl = str(s["id"])
        pdf.set_text_color(255, 255, 255)
        pdf.set_font("Helvetica", "B", 5.5)
        pdf.set_xy(dot_x - R, dot_y - 2.5)
        pdf.cell(2 * R, 5, lbl, align="C")

    pdf.set_draw_color(*BLACK)
    pdf.set_line_width(0.2)
    pdf.set_text_color(*BLACK)

    # ── Legend ────────────────────────────────────────────────────────────────
    leg_y = GY + GH + 17
    _section_bar(pdf, "Stakeholder Key", leg_y)
    leg_y += 11

    half = (len(stakeholders) + 1) // 2
    left_col  = stakeholders[:half]
    right_col = stakeholders[half:]

    for ls, rs in zip_longest(left_col, right_col):
        if leg_y > 274:
            break
        for s, ox in ((ls, 12), (rs, 112)):
            if s is None:
                continue
            col = QACC[s["quadrant"]]
            pdf.set_fill_color(*col)
            pdf.ellipse(ox, leg_y + 0.5, 3, 3, "F")
            pdf.set_font("Helvetica", "B", 7)
            pdf.set_text_color(*col)
            pdf.set_xy(ox + 4, leg_y - 0.5)
            pdf.cell(7, 4.5, str(s["id"]))
            pdf.set_font("Helvetica", "", 7)
            pdf.set_text_color(*BLACK)
            pdf.set_xy(ox + 10, leg_y - 0.5)
            nm = s["role"][:37] + ("..." if len(s["role"]) > 37 else "")
            pdf.cell(88, 4.5, nm)
        leg_y += 5.5

    # ── Quadrant legend (bottom-right) ────────────────────────────────────────
    ql_x, ql_y = 140, leg_y + 4
    if ql_y < 272:
        pdf.set_font("Helvetica", "B", 7)
        pdf.set_text_color(*DKGREY)
        pdf.set_xy(ql_x, ql_y)
        pdf.cell(60, 4, "Quadrant guide:")
        ql_y += 5
        for quad, col in QACC.items():
            pdf.set_fill_color(*col)
            pdf.ellipse(ql_x, ql_y + 0.5, 3, 3, "F")
            pdf.set_font("Helvetica", "", 6.5)
            pdf.set_text_color(*BLACK)
            pdf.set_xy(ql_x + 5, ql_y)
            pdf.cell(55, 4, quad)
            ql_y += 4.5

    _footer(pdf, fallback=fallback)


# ── Page 2: Stakeholder Register ─────────────────────────────────────────────

def _page_register(pdf: FPDF, stakeholders: List[Dict], project_name: str, fallback: bool = False) -> None:
    pdf.add_page()
    _header(pdf, "Stakeholder Register -- Engagement Strategies", project_name)

    y = 24
    _section_bar(pdf, "Stakeholder Register", y)
    y += 10

    # Column widths (total = 190mm, x starts at 10)
    CW = [7, 52, 28, 24, 32, 16, 31]  # #, Role, Quadrant, Mode, Channel, Pri, Concerns
    CX = [10]
    for w in CW[:-1]:
        CX.append(CX[-1] + w)

    HDRS = ["#", "Role / Organization", "Quadrant", "Mode",
            "Channel", "Pri.", "Key Concerns"]

    # Header row
    pdf.set_fill_color(*TEAL)
    pdf.rect(10, y, 190, 9, "F")
    pdf.set_text_color(255, 255, 255)
    pdf.set_font("Helvetica", "B", 7.5)
    for i, hdr in enumerate(HDRS):
        pdf.set_xy(CX[i] + 1, y + 2)
        pdf.cell(CW[i] - 1, 5, hdr)
    pdf.set_text_color(*BLACK)
    y += 9

    ROW_H = 13.5
    pdf.set_line_width(0.15)

    for row_i, s in enumerate(stakeholders):
        if y + ROW_H > 278:
            # overflow guard (shouldn't happen for ≤ 15 stakeholders)
            break

        # Alternate row shading
        if row_i % 2 == 0:
            pdf.set_fill_color(250, 250, 250)
        else:
            pdf.set_fill_color(*GREY)
        pdf.rect(10, y, 190, ROW_H, "F")

        # Row separator
        pdf.set_draw_color(220, 220, 220)
        pdf.line(10, y, 200, y)

        quad = s["quadrant"]
        pri  = s["priority"]
        mode = s["engagement"]
        q_col  = QACC[quad]
        p_col  = PRI_COLOR[pri]
        e_col  = ENGAGE_COLOR[mode]

        # # (id)
        pdf.set_font("Helvetica", "B", 8)
        pdf.set_text_color(*TEAL)
        pdf.set_xy(CX[0] + 1, y + 1)
        pdf.cell(CW[0] - 1, ROW_H - 2, str(s["id"]), align="C")

        # Role / org (2 lines)
        pdf.set_font("Helvetica", "B", 7)
        pdf.set_text_color(*BLACK)
        pdf.set_xy(CX[1] + 1, y + 1)
        role = s["role"][:30] + ("..." if len(s["role"]) > 30 else "")
        pdf.cell(CW[1] - 1, 4.5, role)
        pdf.set_font("Helvetica", "I", 6.5)
        pdf.set_text_color(*DKGREY)
        pdf.set_xy(CX[1] + 1, y + 5.5)
        pdf.cell(CW[1] - 1, 4, s["org"])

        # Quadrant (colored badge)
        pdf.set_font("Helvetica", "", 6.5)
        pdf.set_text_color(*q_col)
        pdf.set_xy(CX[2] + 1, y + 2)
        pdf.multi_cell(CW[2] - 1, 4, quad)

        # Mode (engagement)
        pdf.set_font("Helvetica", "B", 7)
        pdf.set_text_color(*e_col)
        pdf.set_xy(CX[3] + 1, y + 2)
        pdf.cell(CW[3] - 1, ROW_H - 4, mode, align="C")

        # Channel (2 lines)
        pdf.set_font("Helvetica", "", 6.5)
        pdf.set_text_color(*DKGREY)
        chan = s["channel"]
        pdf.set_xy(CX[4] + 1, y + 1)
        pdf.multi_cell(CW[4] - 1, 4, chan)

        # Priority badge
        pdf.set_font("Helvetica", "B", 7)
        pdf.set_text_color(*p_col)
        pdf.set_xy(CX[5] + 1, y + 2)
        pdf.cell(CW[5] - 1, ROW_H - 4, pri, align="C")

        # Concerns (multi-line, small font)
        pdf.set_font("Helvetica", "", 6)
        pdf.set_text_color(*BLACK)
        pdf.set_xy(CX[6] + 1, y + 1)
        concerns = s["concerns"][:110] + ("..." if len(s["concerns"]) > 110 else "")
        pdf.multi_cell(CW[6] - 1, 3.8, concerns)

        y += ROW_H

    # Bottom border
    pdf.set_draw_color(220, 220, 220)
    pdf.line(10, y, 200, y)

    # Engagement mode legend
    y += 6
    if y < 268:
        pdf.set_font("Helvetica", "B", 7.5)
        pdf.set_text_color(*DKGREY)
        pdf.set_xy(10, y)
        pdf.cell(190, 5, "Engagement mode guide:")
        y += 6
        descs = [
            ("Collaborate", "Shared decision-making; partner in planning and design"),
            ("Involve",     "Regular two-way dialogue; incorporate feedback into decisions"),
            ("Consult",     "Seek input on specific issues; explain how input was used"),
            ("Inform",      "One-way communication; keep aware of progress and decisions"),
        ]
        for mode, desc in descs:
            col = ENGAGE_COLOR[mode]
            pdf.set_font("Helvetica", "B", 7)
            pdf.set_text_color(*col)
            pdf.set_xy(12, y)
            pdf.cell(22, 4, mode)
            pdf.set_font("Helvetica", "", 7)
            pdf.set_text_color(*DKGREY)
            pdf.set_xy(34, y)
            pdf.cell(160, 4, desc)
            y += 5

    _footer(pdf, fallback=fallback)


# ── Page 3: Engagement Timeline ───────────────────────────────────────────────

_PHASES = [
    ("Phase 1\nPre-development", "Months 1-18\nSiting, negotiation,\nEJ/EIS studies"),
    ("Phase 2\nPermitting",      "Months 12-30\nAir/water/land permits,\ninterconnection study"),
    ("Phase 3\nConstruction",    "Months 24-36\nCivil works, equipment\ninstallation, commissioning"),
    ("Phase 4\nOperations",      "Year 2 onward\nAnnual reporting,\ncommunity programs"),
]


def _page_timeline(pdf: FPDF, stakeholders: List[Dict], project_name: str, fallback: bool = False) -> None:
    pdf.add_page()
    _header(pdf, "Engagement Timeline -- Development Phase Planning", project_name)

    y = 24
    _section_bar(pdf, "Stakeholder Engagement Timeline", y)
    y += 10

    # Intro text
    pdf.set_font("Helvetica", "", 8)
    pdf.set_text_color(*DKGREY)
    pdf.set_xy(10, y)
    pdf.multi_cell(190, 4.5,
        "The timeline below shows recommended engagement intensity by project development phase. "
        "Filled cells indicate active engagement required. Shading indicates priority: "
        "dark = critical/high, medium = active, light = monitoring.")
    y = pdf.get_y() + 4

    # Layout
    NX    = 10.0    # left margin
    NW    = 7.0     # # column width
    NAMEW = 58.0    # name column width
    PW    = (190.0 - NW - NAMEW) / 4   # 31.25mm per phase column
    PHASE_X = [NX + NW + NAMEW + i * PW for i in range(4)]

    def _phase_header(y_start: float) -> float:
        # Phase header row (tall, 2-line)
        pdf.set_fill_color(*TEAL)
        pdf.rect(NX, y_start, 190, 10, "F")
        pdf.set_text_color(255, 255, 255)
        pdf.set_font("Helvetica", "B", 7)
        pdf.set_xy(NX + 1, y_start + 1.5)
        pdf.cell(NW + NAMEW - 1, 7, "Stakeholder")
        for pi, (title, _) in enumerate(_PHASES):
            short = title.replace("\n", " -- ")
            pdf.set_xy(PHASE_X[pi] + 1, y_start + 1.5)
            pdf.cell(PW - 1, 7, short, align="C")
        return y_start + 10

    def _phase_subheader(y_start: float) -> float:
        pdf.set_fill_color(230, 248, 248)
        pdf.rect(NX, y_start, 190, 10, "F")
        pdf.set_text_color(*TEAL)
        pdf.set_font("Helvetica", "", 6.5)
        pdf.set_xy(NX + NW + 1, y_start + 1)
        pdf.cell(NAMEW - 1, 8, "Duration / activities", align="L")
        for pi, (_, sub) in enumerate(_PHASES):
            sub_flat = sub.replace("\n", "  ")
            pdf.set_xy(PHASE_X[pi] + 1, y_start + 1)
            pdf.multi_cell(PW - 1, 3.5, sub_flat)
        return y_start + 10

    y = _phase_header(y)
    y = _phase_subheader(y)

    ROW_H = 10.5
    pdf.set_line_width(0.15)

    for row_i, s in enumerate(stakeholders):
        if y + ROW_H > 275:
            break

        # Alternating row background
        if row_i % 2 == 0:
            pdf.set_fill_color(252, 252, 252)
        else:
            pdf.set_fill_color(*GREY)
        pdf.rect(NX, y, 190, ROW_H, "F")

        pdf.set_draw_color(220, 220, 220)
        pdf.line(NX, y, NX + 190, y)

        # ID
        pdf.set_font("Helvetica", "B", 7.5)
        col = QACC[s["quadrant"]]
        pdf.set_text_color(*col)
        pdf.set_xy(NX + 1, y + 1.5)
        pdf.cell(NW - 1, ROW_H - 3, str(s["id"]), align="C")

        # Name
        pdf.set_font("Helvetica", "", 7.5)
        pdf.set_text_color(*BLACK)
        nm = s["role"][:38] + ("..." if len(s["role"]) > 38 else "")
        pdf.set_xy(NX + NW + 1, y + 1.5)
        pdf.cell(NAMEW - 2, 4, nm)
        pdf.set_font("Helvetica", "I", 6.5)
        pdf.set_text_color(*DKGREY)
        pdf.set_xy(NX + NW + 1, y + 5.5)
        pdf.cell(NAMEW - 2, 3.5, s["org"])

        # Phase cells
        phases = s["phases"]
        for pi, active in enumerate(phases):
            cell_x = PHASE_X[pi]
            cell_y = y
            if active:
                pri = s["priority"]
                if pri == "High":
                    fill = QACC[s["quadrant"]]
                    txt_col = (255, 255, 255)
                elif pri == "Medium":
                    fill = tuple(min(255, c + 80) for c in QACC[s["quadrant"]])
                    txt_col = QACC[s["quadrant"]]
                else:
                    fill = GREY
                    txt_col = DKGREY
                pdf.set_fill_color(*fill)
                pdf.rect(cell_x + 1, cell_y + 1, PW - 2, ROW_H - 2, "F")
                pdf.set_font("Helvetica", "B", 7)
                pdf.set_text_color(*txt_col)
                pdf.set_xy(cell_x + 1, cell_y + 2.5)
                pdf.cell(PW - 2, ROW_H - 5, s["engagement"][0], align="C")
            else:
                pdf.set_font("Helvetica", "", 7)
                pdf.set_text_color(200, 200, 200)
                pdf.set_xy(cell_x + 1, cell_y + 2.5)
                pdf.cell(PW - 2, ROW_H - 5, "--", align="C")

        y += ROW_H

    # Bottom border
    pdf.set_draw_color(220, 220, 220)
    pdf.line(NX, y, NX + 190, y)
    y += 4

    # Phase cell legend
    if y < 260:
        pdf.set_font("Helvetica", "B", 7.5)
        pdf.set_text_color(*DKGREY)
        pdf.set_xy(10, y)
        pdf.cell(190, 5, "Cell key -- engagement mode abbreviations:")
        y += 6

        key_items = [
            ("C", "Collaborate -- shared decision-making and active partnership"),
            ("I", "Involve -- regular dialogue and feedback integration"),
            ("c", "Consult -- seek and document input on key decisions"),
            ("i", "Inform -- one-way progress updates and notifications"),
            ("--", "No active engagement required in this phase"),
        ]
        for letter, desc in key_items:
            pdf.set_fill_color(*LTEAL)
            pdf.rect(12, y, 8, 5, "F")
            pdf.set_font("Helvetica", "B", 8)
            pdf.set_text_color(*TEAL)
            pdf.set_xy(12, y)
            pdf.cell(8, 5, letter, align="C")
            pdf.set_font("Helvetica", "", 7.5)
            pdf.set_text_color(*DKGREY)
            pdf.set_xy(22, y)
            pdf.cell(160, 5, desc)
            y += 6

    _footer(pdf, fallback=fallback)


# ── Public entry point ────────────────────────────────────────────────────────

def generate_stakeholder_map(
    result,
    output_path: Union[str, BytesIO],
) -> Union[str, BytesIO]:
    """
    Generate a three-page stakeholder map PDF.

    Args:
        result:      ImpactAnalysis object
        output_path: file path (str) or BytesIO buffer

    Returns:
        output_path unchanged
    """
    pdf = FPDF(orientation="P", unit="mm", format="A4")
    pdf.set_auto_page_break(auto=False)

    stakeholders = _build_stakeholders(result)
    pname = result.project.name
    fallback = result.ej_data.is_ejscreen_fallback

    _page_grid(pdf, stakeholders, pname, fallback)
    _page_register(pdf, stakeholders, pname, fallback)
    _page_timeline(pdf, stakeholders, pname, fallback)

    if isinstance(output_path, str):
        pdf.output(output_path)
    else:
        output_path.write(pdf.output())

    return output_path
