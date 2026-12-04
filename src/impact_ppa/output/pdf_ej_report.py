"""
EJ Screen Risk Report PDF generator.

Four-page decision-useful PDF (not a data dump — every number gets plain-
language interpretation and a benchmark comparison):

  1. Executive Summary    — composite score interpretation, equity flags with
                             percentile context, data-specific recommendation
  2. Pollution & Demographics — every indicator benchmarked (national/state/
                             NAAQS) with a status dot, key-findings synthesis,
                             sub-score interpretation
  3. Risk Matrix & Recommendations — pollution-burden x demographic-vulnerability
                             quadrant plot, site-specific recommendations,
                             county/state/national comparison, enhancement
                             opportunities
  4. Methodology           — data sources & scoring methodology (reference,
                             not featured content)
"""

from __future__ import annotations

from io import BytesIO
from typing import Union

from fpdf import FPDF

from src.impact_ppa.scoring import community_benefits as _sc_cb
from src.impact_ppa.output.benchmarks import (
    EPA_NAAQS_OZONE_8HR, EPA_NAAQS_PM25_ANNUAL, NATIONAL_OZONE, NATIONAL_PM25,
    NATIONAL_POVERTY_RATE, NATIONAL_UNEMPLOYMENT_RATE, state_ozone_proxy, state_pm25_proxy,
)

TEAL   = (0, 128, 128)
LTEAL  = (224, 242, 242)
GREY   = (245, 245, 245)
DKGREY = (80, 80, 80)
BLACK  = (30, 30, 30)
RED    = (180, 30, 30)
GREEN  = (21, 128, 61)
YELLOW = (185, 140, 0)
AMBER_BG = (255, 248, 220)
AMBER_TX = (150, 85, 0)

_TIER_COLOR = {"green": GREEN, "yellow": YELLOW, "red": RED}

_FALLBACK_NOTE = (
    "Note: EJScreen tract-level data was unavailable at time of analysis. "
    "Community benefit scores use national averages and should be verified."
)


# ─── Shared layout helpers ─────────────────────────────────────────────────────

def _header(pdf: FPDF, title: str, project_name: str):
    pdf.set_fill_color(*TEAL)
    pdf.rect(0, 0, 210, 22, "F")
    pdf.set_text_color(255, 255, 255)
    pdf.set_font("Helvetica", "B", 13)
    pdf.set_xy(12, 5)
    pdf.cell(140, 7, f"EJ Screen Risk Report: {project_name[:40]}")
    pdf.set_font("Helvetica", "", 9)
    pdf.set_xy(12, 13)
    pdf.cell(140, 5, title)
    pdf.set_text_color(*BLACK)


def _footer(pdf: FPDF, fallback: bool = False):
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
    pdf.cell(140, 5,
             "Impact PPA Co-Benefits Agent | EJScreen data: EPA | "
             "Demographics: Census ACS 5-yr | This report is for informational use only.")
    pdf.set_xy(160, 285)
    pdf.cell(40, 5, f"Page {pdf.page_no()}", align="C")


def _section_title(pdf: FPDF, title: str, y: float) -> float:
    pdf.set_fill_color(*LTEAL)
    pdf.rect(10, y, 190, 7, "F")
    pdf.set_text_color(*TEAL)
    pdf.set_font("Helvetica", "B", 10)
    pdf.set_xy(12, y + 1)
    pdf.cell(180, 5, title)
    pdf.set_text_color(*BLACK)
    return y + 10


def _kv_row(pdf: FPDF, label: str, value: str, y: float, highlight: bool = False) -> float:
    if highlight:
        pdf.set_fill_color(*LTEAL)
        pdf.rect(10, y - 1, 190, 7, "F")
    pdf.set_font("Helvetica", "", 9)
    pdf.set_text_color(*DKGREY)
    pdf.set_xy(12, y)
    pdf.cell(80, 5, label)
    pdf.set_font("Helvetica", "B", 9)
    pdf.set_text_color(*BLACK)
    pdf.set_xy(92, y)
    pdf.cell(100, 5, str(value))
    return y + 7


def _dot(pdf: FPDF, x: float, y: float, color: tuple, r: float = 1.7):
    pdf.set_fill_color(*color)
    pdf.set_draw_color(*color)
    pdf.ellipse(x - r, y - r, 2 * r, 2 * r, "F")


def _note_box(pdf: FPDF, y: float, text: str, title: str = None, font_size: float = 8.5,
              line_h: float = 4.1, bg=GREY, fg=DKGREY) -> float:
    """Light box with wrapped interpretive text. Returns y after the box."""
    pdf.set_fill_color(*bg)
    pdf.set_font("Helvetica", "", font_size)
    pdf.set_text_color(*fg)
    start_y = y
    pad = 2.2
    label_h = 0
    if title:
        label_h = 5
    # Measure via a dry run using multi_cell's own wrapping (fpdf2 supports padding directly)
    pdf.set_xy(12, y + (label_h if title else 0))
    if title:
        pdf.set_fill_color(*bg)
        pdf.rect(10, y, 190, label_h + pad, "F")
        pdf.set_font("Helvetica", "B", 8)
        pdf.set_text_color(*TEAL)
        pdf.set_xy(12, y + 1)
        pdf.cell(186, 4, title)
        y += label_h + 1
    pdf.set_font("Helvetica", "", font_size)
    pdf.set_text_color(*fg)
    pdf.set_xy(12, y)
    pdf.multi_cell(186, line_h, text, fill=True, padding=pad, new_x="LEFT", new_y="NEXT")
    return pdf.get_y() + 2


def _benchmark_row(pdf: FPDF, y: float, label: str, site_val: str, bench_str: str, tier: str) -> float:
    """label | site value (bold) | benchmark context (small) | status dot."""
    pdf.set_font("Helvetica", "", 9)
    pdf.set_text_color(*DKGREY)
    pdf.set_xy(12, y)
    pdf.cell(54, 6, label)

    pdf.set_font("Helvetica", "B", 9)
    pdf.set_text_color(*BLACK)
    pdf.set_xy(66, y)
    pdf.cell(28, 6, site_val)

    pdf.set_font("Helvetica", "", 7.3)
    pdf.set_text_color(*DKGREY)
    pdf.set_xy(95, y + 0.7)
    pdf.cell(97, 5, bench_str)

    _dot(pdf, 195, y + 3, _TIER_COLOR[tier])
    return y + 7


# ─── Benchmark tiering ──────────────────────────────────────────────────────────

def _tier_vs_ceiling(value: float, green_ceiling: float, red_ceiling: float) -> str:
    """Lower-is-better tiering: green at/below green_ceiling, red above red_ceiling."""
    if value <= green_ceiling:
        return "green"
    if value <= red_ceiling:
        return "yellow"
    return "red"


def _tier_percentile(value: float) -> str:
    """0-100 percentile-style tiering, anchored on the Justice40 80th-pctl line."""
    if value < 50:
        return "green"
    if value < 80:
        return "yellow"
    return "red"


# ─── Interpretive logic (pure functions — no PDF drawing) ──────────────────────

def _composite_interpretation(score: float) -> str:
    if score >= 70:
        tier, detail = "strong", (
            "the project delivers substantial societal co-benefits across the five impact dimensions "
            "relative to typical renewable PPA projects"
        )
    elif score >= 50:
        tier, detail = "moderate", (
            "the project delivers a reasonable, middle-of-the-road level of societal co-benefit -- "
            "worth pursuing, with room for enhancement in specific dimensions"
        )
    elif score >= 31:
        tier, detail = "below-average", (
            "the project's societal co-benefits trail typical renewable PPA projects, largely "
            "reflecting the host community's demographic and pollution-burden profile rather than "
            "a deficiency in project design"
        )
    else:
        tier, detail = "limited", (
            "the project shows limited societal co-benefit relative to typical renewable PPA "
            "projects; consider whether alternative sites or deal structures could do more for the "
            "host community"
        )
    return (
        f"A composite score of {score:.1f}/100 indicates a {tier} overall level of societal "
        f"co-benefit across the five impact dimensions (public health, economic development, "
        f"ecosystem services, community benefits, and grid reliability) -- {detail}. This report "
        f"focuses specifically on the Community Benefits dimension; see page 2 for what is driving "
        f"that dimension's score."
    )


def _ej_percentile_sentence(ej_pct: float, flag: bool) -> str:
    meets = "meets" if flag else "does NOT meet"
    return (
        f"{ej_pct:.0f}th percentile means this census tract has a higher EPA EJScreen pollution and "
        f"demographic burden than {ej_pct:.0f}% of all U.S. census tracts, but {meets} the Justice40 "
        f"threshold of the 80th percentile."
    )


def _ira_context_sentence(result) -> str:
    census = result.census_data
    ej = result.ej_data
    u_thr = _sc_cb._IRA_UNEMPLOYMENT_THRESHOLD
    s_thr = _sc_cb._IRA_SUPERFUND_PERCENTILE
    p_thr = _sc_cb._IRA_POVERTY_THRESHOLD

    unemp_txt = f"local unemployment ({census.unemployment_rate:.1f}% vs. {u_thr:.1f}% threshold)"
    superfund_txt = f"Superfund-site proximity ({ej.proximity_superfund:.0f}th pctl vs. {s_thr:.0f}th pctl threshold)"
    poverty_txt = f"poverty rate ({census.poverty_rate:.1f}% vs. {p_thr:.0f}% threshold)"

    met = []
    if census.unemployment_rate >= u_thr:
        met.append(unemp_txt)
    if ej.proximity_superfund > s_thr:
        met.append(superfund_txt)
    if census.poverty_rate > p_thr:
        met.append(poverty_txt)

    if result.ira_energy_community:
        return "Qualifies under IRA Section 48(e) via: " + "; ".join(met) + "."

    ratios = sorted([
        (census.unemployment_rate / u_thr, unemp_txt),
        (ej.proximity_superfund / s_thr, superfund_txt),
        (census.poverty_rate / p_thr, poverty_txt),
    ], reverse=True)
    return f"Does not qualify under any Section 48(e) criterion. Closest: {ratios[0][1]}."


def _build_recommendation_paragraph(result) -> str:
    cb = result.community_benefits
    census = result.census_data
    energy_burden = cb.key_metrics.get("energy_burden_pct", 0.0)
    poverty = census.poverty_rate
    unemp = census.unemployment_rate

    sentences = []
    if result.ej_community_flag:
        sentences.append(
            "Because this site qualifies as a Justice40 EJ community, a formal Community Benefits "
            "Agreement (CBA) and documented consultation process are recommended before site plan "
            "submission."
        )
    else:
        sentences.append(
            "This site does not meet the Justice40 80th-percentile threshold, so a formal CBA is not "
            "required, though a voluntary community investment commitment can still strengthen local "
            "support."
        )

    high_burden = energy_burden >= _sc_cb._HIGH_ENERGY_BURDEN_PCT
    if high_burden:
        sentences.append(
            f"Energy burden of {energy_burden:.1f}% exceeds DOE's {_sc_cb._HIGH_ENERGY_BURDEN_PCT:.0f}% "
            f"high-burden threshold -- prioritize bill-assistance or community-solar subscription "
            f"options for low-income households."
        )
    elif poverty >= 12.0:
        sentences.append(
            f"Energy burden is below the {_sc_cb._HIGH_ENERGY_BURDEN_PCT:.0f}% threshold "
            f"({energy_burden:.1f}%), but poverty rate of {poverty:.0f}% suggests the community may "
            f"still benefit from bill-assistance programs tied to the project."
        )
    else:
        sentences.append(
            f"Energy burden ({energy_burden:.1f}%) and poverty rate ({poverty:.0f}%) are both within "
            f"typical ranges; no targeted affordability intervention is indicated."
        )

    if result.ira_energy_community:
        bonus = cb.key_metrics.get("ira_bonus_value", 0)
        sentences.append(
            f"The site's IRA energy-community status makes an estimated ${bonus:,.0f} Section 48(e) "
            f"bonus credit available; consider committing a share of this value to local workforce or "
            f"community investment programs."
        )

    if unemp >= 6.0:
        sentences.append(
            f"Local unemployment of {unemp:.1f}% is elevated -- a local-hire target for construction "
            f"and O&M staffing is recommended."
        )

    return " ".join(sentences)


def _key_findings_paragraph(result) -> str:
    ej = result.ej_data
    census = result.census_data
    cb = result.community_benefits
    cb_km = cb.key_metrics

    pm25_dev = (ej.pm25 - NATIONAL_PM25) / NATIONAL_PM25 if NATIONAL_PM25 else 0
    ozone_dev = (ej.ozone - NATIONAL_OZONE) / NATIONAL_OZONE if NATIONAL_OZONE else 0

    if ozone_dev > 0 and ozone_dev >= pm25_dev:
        pm_state = "well-controlled" if pm25_dev <= 0 else "moderately elevated"
        driver = (f"ozone levels ({ej.ozone:.0f} ppb, {abs(ozone_dev) * 100:.0f}% above the national "
                  f"average) while PM2.5 is {pm_state} ({ej.pm25:.1f} ug/m3)")
    elif pm25_dev > 0:
        oz_state = "in line with" if abs(ozone_dev) < 0.05 else "below"
        driver = (f"PM2.5 levels ({ej.pm25:.1f} ug/m3, {abs(pm25_dev) * 100:.0f}% above the national "
                  f"average) while ozone is {oz_state} the national average ({ej.ozone:.0f} ppb)")
    else:
        driver = f"neither PM2.5 ({ej.pm25:.1f} ug/m3) nor ozone ({ej.ozone:.0f} ppb) exceeding national averages"

    burden_band = "moderate-to-elevated" if ej.pollution_burden >= 50 else "below-average"
    demo_sub = cb.sub_scores.get("demographic_vulnerability", 0)
    demo_band = "low" if demo_sub < 30 else ("moderate" if demo_sub < 60 else "high")

    econ_bits = []
    if census.poverty_rate >= 12:
        econ_bits.append(f"a poverty rate of {census.poverty_rate:.0f}%")
    energy_burden = cb_km.get("energy_burden_pct", 0)
    if energy_burden >= 3.0:
        econ_bits.append(f"an energy burden of {energy_burden:.1f}%")
    econ_stress = (" and ".join(econ_bits) + " suggest some economic stress") if econ_bits else \
        "no notable economic stress indicators"

    return (
        f"This site shows {burden_band} pollution burden driven primarily by {driver}. Demographic "
        f"vulnerability is {demo_band} ({ej.pct_minority * 100:.1f}% minority, "
        f"{ej.pct_low_income * 100:.1f}% low income), but {econ_stress}."
    )


def _subscore_lines(result) -> dict:
    cb = result.community_benefits
    sub = cb.sub_scores
    energy_burden = cb.key_metrics.get("energy_burden_pct", 0.0)
    return {
        "ej_index": (
            f"{sub['ej_index']:.0f}/100 -- {'above' if sub['ej_index'] >= 50 else 'below'} average "
            f"pollution burden; {'meets' if sub['ej_index'] >= 80 else 'below'} the 80th-percentile "
            f"Justice40 threshold."
        ),
        "energy_affordability": (
            f"{sub['energy_affordability']:.0f}/100 -- derived from an estimated {energy_burden:.1f}% "
            f"energy burden ({'above' if energy_burden >= _sc_cb._HIGH_ENERGY_BURDEN_PCT else 'below'} "
            f"the DOE {_sc_cb._HIGH_ENERGY_BURDEN_PCT:.0f}% high-burden threshold)."
        ),
        "demographic_vulnerability": (
            f"{sub['demographic_vulnerability']:.0f}/100 -- combines minority population, low-income "
            f"population, and linguistic isolation; higher means a more demographically vulnerable tract."
        ),
        "ira_eligibility": (
            f"{sub['ira_eligibility']:.0f}/100 -- "
            + ("qualifies" if result.ira_energy_community else "does not qualify")
            + " for the IRA Sec. 48(e) energy-community bonus credit."
        ),
        "clean_energy_access": (
            f"{sub['clean_energy_access']:.0f}/100 -- proxy for existing clean-energy access based on "
            f"per-capita income (${result.census_data.per_capita_income:,.0f}); higher means less prior access."
        ),
    }


def _risk_quadrant_label(x_demo: float, y_pollution: float) -> str:
    high_x, high_y = x_demo >= 50, y_pollution >= 50
    if high_x and high_y:
        return "Priority Engagement"
    if high_y and not high_x:
        return "Pollution Mitigation Focus"
    if high_x and not high_y:
        return "Community Investment Focus"
    return "Standard Engagement"


def _site_specific_recommendations(result) -> list:
    ej = result.ej_data
    census = result.census_data
    cb = result.community_benefits
    recs = []

    pm25_dev = ej.pm25 - NATIONAL_PM25
    ozone_dev = ej.ozone - NATIONAL_OZONE
    if ozone_dev > 0 and ozone_dev >= pm25_dev:
        recs.append(
            "Ozone is the primary pollution driver at this site -- consider a community ozone-"
            "monitoring commitment (e.g., funding a local air-quality sensor) as part of the "
            "engagement plan."
        )
    elif pm25_dev > 0:
        recs.append(
            "PM2.5 is the primary pollution driver at this site -- consider supporting local "
            "particulate-matter mitigation (e.g., diesel retrofit programs for nearby fleets)."
        )

    if census.poverty_rate >= 15:
        recs.append(
            f"Poverty rate of {census.poverty_rate:.0f}% is notable -- recommend local-hire targets "
            f"for construction/O&M staffing and a community benefit fund sized to local need."
        )
    elif census.poverty_rate >= 12:
        recs.append(
            f"Poverty rate of {census.poverty_rate:.0f}% is above the {NATIONAL_POVERTY_RATE:.1f}% "
            f"national average -- recommend monitoring for bill-assistance program fit even though "
            f"it falls short of the local-hire-target threshold."
        )

    if result.ej_community_flag:
        recs.append(
            "Site qualifies as a Justice40 EJ community -- a formal Community Benefits Agreement and "
            "documented consultation process is recommended."
        )

    if result.ira_energy_community:
        bonus = cb.key_metrics.get("ira_bonus_value", 0)
        recs.append(
            f"Site qualifies as an IRA energy community -- consider reinvesting a share of the "
            f"${bonus:,.0f} bonus credit into local workforce transition programs."
        )

    if not recs:
        recs.append(
            "No elevated pollution, poverty, or EJ/IRA flags were identified -- standard public "
            "comment and permitting engagement should be sufficient."
        )
    return recs


def _benchmark_table_rows(result) -> list:
    ej = result.ej_data
    census = result.census_data
    grid = result.grid_data
    state_pm25 = state_pm25_proxy(NATIONAL_PM25, grid.coal_pct, grid.gas_pct)
    state_ozone = state_ozone_proxy(NATIONAL_OZONE, grid.coal_pct, grid.gas_pct)
    return [
        ("PM2.5 (ug/m3)", f"{ej.pm25:.2f}", f"{state_pm25:.2f} (est.)", f"{NATIONAL_PM25:.2f}"),
        ("Ozone (ppb)", f"{ej.ozone:.1f}", f"{state_ozone:.1f} (est.)", f"{NATIONAL_OZONE:.1f}"),
        ("Unemployment (%)", f"{census.unemployment_rate:.1f}",
         f"{NATIONAL_UNEMPLOYMENT_RATE:.1f} (nat'l proxy)", f"{NATIONAL_UNEMPLOYMENT_RATE:.1f}"),
        ("Poverty rate (%)", f"{census.poverty_rate:.1f}",
         f"{NATIONAL_POVERTY_RATE:.1f} (nat'l proxy)", f"{NATIONAL_POVERTY_RATE:.1f}"),
    ]


def _enhancement_opportunities(result) -> list:
    cb = result.community_benefits
    project = result.project
    cba_value = project.capacity_mw * _sc_cb._CBA_PER_MW_YR * project.contract_term_years
    opp = []

    if result.ej_community_flag:
        opp.append(
            f"This project already qualifies for a Community Benefits Agreement; the model values "
            f"this at ${cba_value:,.0f} over the {project.contract_term_years}-year contract "
            f"(${_sc_cb._CBA_PER_MW_YR:,.0f}/MW/yr x {project.capacity_mw:.0f} MW). Ensure this value "
            f"is actually allocated to a community fund rather than retained as general project "
            f"contingency."
        )
    else:
        opp.append(
            f"This site does not meet the Justice40 threshold, so a CBA is not required by the model "
            f"-- but voluntarily establishing one at the same rate used for qualifying sites "
            f"(${_sc_cb._CBA_PER_MW_YR:,.0f}/MW/yr) would be worth approximately ${cba_value:,.0f} "
            f"over the contract term and would strengthen the community-relations case in permitting."
        )

    if result.ira_energy_community:
        bonus = cb.key_metrics.get("ira_bonus_value", 0)
        opp.append(
            f"This site qualifies for an estimated ${bonus:,.0f} IRA Section 48(e) bonus credit. "
            f"Committing a portion (e.g., 20%) to local workforce transition or bill-assistance "
            f"programs is a low-cost way to convert a federal tax benefit into community goodwill."
        )

    opp.append(
        "Note: the Community Benefits 0-100 score itself is driven entirely by fixed EJScreen and "
        "Census demographic data for this tract -- it does not change based on voluntary project "
        "commitments like a community solar carve-out or bill-assistance program. Those actions are "
        "still valuable for community relations and may support permitting and PR narratives, but "
        "will not move the score shown in this report."
    )
    return opp


# ─── Public entry point ────────────────────────────────────────────────────────

def generate_ej_report(result, output_path: Union[str, BytesIO]) -> Union[str, BytesIO]:
    """
    Generate a four-page, decision-useful EJ risk report PDF.

    Every figure gets plain-language interpretation and a benchmark
    comparison rather than being presented as a bare number — see the
    _composite_interpretation / _key_findings_paragraph / etc. helpers above
    for the data-driven text generation.

    Args:
        result:      ImpactAnalysis object
        output_path: file path (str) or BytesIO buffer

    Returns:
        output_path unchanged
    """
    pdf = FPDF(orientation="P", unit="mm", format="A4")
    pdf.set_auto_page_break(auto=False)

    pname = result.project.name
    ej     = result.ej_data
    cb     = result.community_benefits
    cb_km  = cb.key_metrics
    census = result.census_data
    grid   = result.grid_data
    fallback = ej.is_ejscreen_fallback

    # ════════════════════════════════════ PAGE 1: Executive Summary ══════════
    pdf.add_page()
    _header(pdf, "Executive Summary", pname)

    y = 30
    pdf.set_fill_color(*GREY)
    pdf.rect(10, y, 90, 30, "F")
    pdf.set_font("Helvetica", "B", 22)
    pdf.set_text_color(*TEAL)
    pdf.set_xy(10, y + 3)
    pdf.cell(90, 12, f"{result.composite_score:.1f}", align="C")
    pdf.set_font("Helvetica", "", 9)
    pdf.set_text_color(*DKGREY)
    pdf.set_xy(10, y + 17)
    pdf.cell(90, 5, "Composite Impact Score / 100", align="C")

    pdf.set_fill_color(*GREY)
    pdf.rect(110, y, 90, 30, "F")
    pdf.set_font("Helvetica", "B", 16)
    pri = result.engagement_priority.upper()
    col = RED if pri == "CRITICAL" else (185, 110, 0) if pri == "ENHANCED" else GREEN
    pdf.set_text_color(*col)
    pdf.set_xy(110, y + 4)
    pdf.cell(90, 10, pri, align="C")
    pdf.set_font("Helvetica", "", 9)
    pdf.set_text_color(*DKGREY)
    pdf.set_xy(110, y + 17)
    pdf.cell(90, 5, "Engagement Priority", align="C")

    y += 34
    y = _note_box(pdf, y, _composite_interpretation(result.composite_score), title="What This Means")

    y = _section_title(pdf, "Equity Flags", y)

    ej_pct   = cb_km.get("ej_index_percentile", 0)
    ej_flag  = result.ej_community_flag
    ira_flag = result.ira_energy_community

    rows = [
        ("EJ Index Percentile (EJScreen)",    f"{ej_pct:.0f}th percentile",    ej_flag),
        ("Justice40 Threshold",               ">= 80th percentile",             False),
        ("Justice40 EJ Community",            "YES - Qualifies" if ej_flag else "No",           ej_flag),
        ("IRA Energy Community (Sec. 48(e))", "YES - Bonus credit eligible" if ira_flag else "No", ira_flag),
        ("IRA Bonus Value (15-yr NPV)",       f"${cb_km.get('ira_bonus_value', 0):,.0f}",       ira_flag),
    ]
    for label, val, hi in rows:
        y = _kv_row(pdf, label, val, y, hi)
    y += 1

    pdf.set_font("Helvetica", "I", 8)
    pdf.set_text_color(*DKGREY)
    pdf.set_xy(12, y)
    pdf.multi_cell(186, 4, _ej_percentile_sentence(ej_pct, ej_flag))
    y = pdf.get_y() + 1
    pdf.set_xy(12, y)
    pdf.multi_cell(186, 4, _ira_context_sentence(result))
    y = pdf.get_y() + 3

    y = _section_title(pdf, "Project Context", y)
    rows2 = [
        ("Project name",      pname),
        ("Technology",        result.project.technology.value),
        ("Capacity",          f"{result.project.capacity_mw:.0f} MW"),
        ("State",             result.project.state),
        ("Contract term",     f"{result.project.contract_term_years} years"),
        ("eGRID subregion",   grid.egrid_subregion),
        ("Grid emission factor", f"{grid.grid_emission_factor:.3f} tCO2/MWh"),
    ]
    for label, val in rows2:
        y = _kv_row(pdf, label, val, y)
    y += 2

    y = _section_title(pdf, "Engagement Recommendation", y)
    y = _note_box(pdf, y, _build_recommendation_paragraph(result), bg=LTEAL, fg=BLACK)

    _footer(pdf, fallback=fallback)

    # ════════════════════════════════ PAGE 2: Pollution & Demographics ═══════
    pdf.add_page()
    _header(pdf, "Pollution Burden & Demographics", pname)

    state_pm25 = state_pm25_proxy(NATIONAL_PM25, grid.coal_pct, grid.gas_pct)
    state_ozone = state_ozone_proxy(NATIONAL_OZONE, grid.coal_pct, grid.gas_pct)

    y = 30
    y = _section_title(pdf, "Pollution Burden Indicators", y)

    y = _benchmark_row(
        pdf, y, "PM2.5 Annual Average", f"{ej.pm25:.2f} ug/m3",
        f"Nat'l avg: {NATIONAL_PM25:.1f} | State avg: {state_pm25:.1f} (est.) | EPA NAAQS: {EPA_NAAQS_PM25_ANNUAL:.1f}",
        _tier_vs_ceiling(ej.pm25, NATIONAL_PM25, EPA_NAAQS_PM25_ANNUAL),
    )
    y = _benchmark_row(
        pdf, y, "Ozone (8-hr)", f"{ej.ozone:.1f} ppb",
        f"Nat'l avg: {NATIONAL_OZONE:.0f} | State avg: {state_ozone:.0f} (est.) | EPA NAAQS: {EPA_NAAQS_OZONE_8HR:.0f}",
        _tier_vs_ceiling(ej.ozone, NATIONAL_OZONE, EPA_NAAQS_OZONE_8HR),
    )
    y = _benchmark_row(
        pdf, y, "Pollution Burden Score", f"{ej.pollution_burden:.0f}/100",
        "0-100 EJScreen percentile | <50 below avg | 50-79 elevated | >=80 high",
        _tier_percentile(ej.pollution_burden),
    )
    y = _benchmark_row(
        pdf, y, "EJScreen Composite Index", f"{ej.ej_index:.0f}th pctl",
        f"Justice40 EJ-community threshold: {_sc_cb._EJ_COMMUNITY_PERCENTILE:.0f}th percentile",
        _tier_percentile(ej.ej_index),
    )
    y += 3

    y = _note_box(pdf, y, _key_findings_paragraph(result), title="Key Findings")

    y = _section_title(pdf, "Demographic & Economic Indicators", y)
    y = _kv_row(pdf, "Percent minority", f"{ej.pct_minority * 100:.1f}%", y)
    y = _kv_row(pdf, "Percent low income", f"{ej.pct_low_income * 100:.1f}%", y)
    energy_burden = cb_km.get("energy_burden_pct", 0.0)
    y = _benchmark_row(
        pdf, y, "Energy burden", f"{energy_burden:.1f}%",
        f"DOE high-burden threshold: {_sc_cb._HIGH_ENERGY_BURDEN_PCT:.0f}% | severe: 10%",
        _tier_vs_ceiling(energy_burden, _sc_cb._HIGH_ENERGY_BURDEN_PCT, 10.0),
    )
    y += 2

    y = _section_title(pdf, "Census ACS Demographics", y)
    y = _kv_row(pdf, "Population", f"{census.population:,.0f}", y)
    y = _kv_row(pdf, "Median household income", f"${census.median_household_income:,.0f}", y)
    y = _benchmark_row(
        pdf, y, "Unemployment rate", f"{census.unemployment_rate:.1f}%",
        f"Nat'l avg: {NATIONAL_UNEMPLOYMENT_RATE:.1f}% (proxy for state)",
        _tier_vs_ceiling(census.unemployment_rate, NATIONAL_UNEMPLOYMENT_RATE, NATIONAL_UNEMPLOYMENT_RATE * 1.5),
    )
    y = _benchmark_row(
        pdf, y, "Poverty rate", f"{census.poverty_rate:.1f}%",
        f"Nat'l avg: {NATIONAL_POVERTY_RATE:.1f}% (proxy for state)",
        _tier_vs_ceiling(census.poverty_rate, NATIONAL_POVERTY_RATE, NATIONAL_POVERTY_RATE * 1.5),
    )
    y += 3

    y = _section_title(pdf, "Community Benefits Dimension Sub-Scores", y)
    sub_lines = _subscore_lines(result)
    sub_order = ["ej_index", "energy_affordability", "demographic_vulnerability",
                 "ira_eligibility", "clean_energy_access"]
    sub_display = {
        "ej_index": "EJ Index", "energy_affordability": "Energy Affordability",
        "demographic_vulnerability": "Demographic Vulnerability", "ira_eligibility": "IRA Eligibility",
        "clean_energy_access": "Clean Energy Access",
    }
    for key in sub_order:
        weight_pct = _sc_cb._WEIGHTS[key] * 100
        pdf.set_font("Helvetica", "B", 9)
        pdf.set_text_color(*BLACK)
        pdf.set_xy(12, y)
        pdf.cell(130, 5, f"{sub_display[key]} (weight {weight_pct:.0f}%)")
        pdf.set_font("Helvetica", "B", 10)
        pdf.set_text_color(*TEAL)
        pdf.set_xy(170, y)
        pdf.cell(28, 5, f"{cb.sub_scores[key]:.0f}/100", align="R")
        y += 5
        pdf.set_font("Helvetica", "I", 7.8)
        pdf.set_text_color(*DKGREY)
        pdf.set_xy(14, y)
        pdf.multi_cell(182, 4, sub_lines[key])
        y = pdf.get_y() + 1.5

    _footer(pdf, fallback=fallback)

    # ════════════════════════ PAGE 3: Risk Matrix & Recommendations ══════════
    pdf.add_page()
    _header(pdf, "Risk Matrix & Recommendations", pname)

    pollution_sub = cb.sub_scores["ej_index"]
    demo_sub = cb.sub_scores["demographic_vulnerability"]
    quadrant = _risk_quadrant_label(demo_sub, pollution_sub)

    QFILL = {
        "Priority Engagement":          (255, 225, 225),
        "Pollution Mitigation Focus":   (255, 244, 214),
        "Community Investment Focus":   (224, 240, 255),
        "Standard Engagement":          (224, 242, 235),
    }
    QACC = {
        "Priority Engagement":          RED,
        "Pollution Mitigation Focus":   YELLOW,
        "Community Investment Focus":   (20, 90, 160),
        "Standard Engagement":          GREEN,
    }

    GX, GY = 12.0, 30.0
    GW, GH = 88.0, 72.0
    GMX, GMY = GX + GW / 2, GY + GH / 2

    quad_boxes = [
        ("Pollution Mitigation Focus", GX,  GY,  GW / 2, GH / 2),
        ("Priority Engagement",        GMX, GY,  GW / 2, GH / 2),
        ("Standard Engagement",        GX,  GMY, GW / 2, GH / 2),
        ("Community Investment Focus", GMX, GMY, GW / 2, GH / 2),
    ]
    for label, x, y0, w, h in quad_boxes:
        pdf.set_fill_color(*QFILL[label])
        pdf.rect(x, y0, w, h, "F")

    pdf.set_draw_color(*TEAL)
    pdf.set_line_width(0.5)
    pdf.rect(GX, GY, GW, GH)
    pdf.set_line_width(0.2)
    pdf.set_dash_pattern(dash=1.5, gap=1.5)
    pdf.line(GMX, GY, GMX, GY + GH)
    pdf.line(GX, GMY, GX + GW, GMY)
    pdf.set_dash_pattern()

    for label, x, y0, w, h in quad_boxes:
        col = QACC[label]
        pdf.set_text_color(*col)
        pdf.set_font("Helvetica", "B", 6.5)
        pdf.set_xy(x + 1, y0 + 1)
        pdf.multi_cell(w - 2, 3, label, align="C")

    pdf.set_text_color(*DKGREY)
    pdf.set_font("Helvetica", "B", 6.5)
    pdf.set_xy(GX - 2, GY - 1)
    pdf.cell(14, 4, "HIGH")
    pdf.set_xy(GX - 2, GY + GH - 3)
    pdf.cell(14, 4, "LOW")
    pdf.set_xy(GX, GY + GH + 1.5)
    pdf.cell(GW / 2, 4, "LOW", align="L")
    pdf.set_xy(GMX, GY + GH + 1.5)
    pdf.cell(GW / 2, 4, "HIGH", align="R")
    pdf.set_font("Helvetica", "B", 7)
    pdf.set_text_color(*TEAL)
    pdf.set_xy(GX, GY + GH + 6)
    pdf.cell(GW, 4, "DEMOGRAPHIC VULNERABILITY", align="C")
    pdf.set_xy(GX - 9, GMY - 2)

    dot_x = GX + (demo_sub / 100) * GW
    dot_y = GY + GH - (pollution_sub / 100) * GH
    pdf.set_fill_color(*TEAL)
    pdf.set_draw_color(255, 255, 255)
    pdf.set_line_width(0.4)
    pdf.ellipse(dot_x - 3, dot_y - 3, 6, 6, "FD")
    pdf.set_draw_color(*BLACK)

    pdf.set_font("Helvetica", "B", 8)
    pdf.set_text_color(*TEAL)
    pdf.set_xy(GX, GY + GH + 11)
    pdf.cell(GW, 5, f"This project: {quadrant}", align="C")

    # Vertical "POLLUTION BURDEN" axis label (stacked characters)
    pdf.set_font("Helvetica", "B", 7)
    pdf.set_text_color(*TEAL)
    label_chars = "POLLUTION BURDEN"
    char_h = 3.6
    start_y = GY + GH / 2 - (len(label_chars) * char_h) / 2
    for j, ch in enumerate(label_chars):
        pdf.set_xy(GX - 11, start_y + j * char_h)
        pdf.cell(8, char_h, ch, align="C")

    # Site-specific recommendations (right column)
    rx, rw = 104.0, 94.0
    ry = GY
    pdf.set_fill_color(*LTEAL)
    pdf.rect(rx, ry, rw, 7, "F")
    pdf.set_text_color(*TEAL)
    pdf.set_font("Helvetica", "B", 9)
    pdf.set_xy(rx + 2, ry + 1)
    pdf.cell(rw - 4, 5, "Site-Specific Recommendations")
    ry += 9
    pdf.set_text_color(*BLACK)
    for rec in _site_specific_recommendations(result):
        pdf.set_font("Helvetica", "", 8)
        pdf.set_xy(rx + 2, ry)
        pdf.multi_cell(rw - 4, 4, f"- {rec}")
        ry = pdf.get_y() + 2

    y = GY + GH + 20
    if ry > y:
        y = ry + 3

    # Comparison to state / national averages
    y = _section_title(pdf, "Comparison to State & National Averages", y)
    pdf.set_font("Helvetica", "I", 7.5)
    pdf.set_text_color(*DKGREY)
    pdf.set_xy(12, y)
    pdf.multi_cell(186, 3.8,
        "County-level breakouts are not separately available in this tool's data pipeline (ACS data "
        "is pulled at the census-tract level, more granular than county); state figures are a simplified "
        "proxy and national unemployment/poverty figures are illustrative averages -- see Methodology.")
    y = pdf.get_y() + 2

    col_x = [12, 90, 130, 170]
    col_w = [78, 40, 40, 28]
    headers = ["Metric", "This Site", "State (est.)", "National"]
    pdf.set_fill_color(*TEAL)
    pdf.rect(12, y, 186, 6, "F")
    pdf.set_text_color(255, 255, 255)
    pdf.set_font("Helvetica", "B", 8)
    for cx, cw, hdr in zip(col_x, col_w, headers):
        pdf.set_xy(cx + 1, y + 1)
        pdf.cell(cw - 1, 4, hdr)
    y += 6
    for i, (metric, site_v, state_v, natl_v) in enumerate(_benchmark_table_rows(result)):
        pdf.set_fill_color(*(GREY if i % 2 == 0 else (250, 250, 250)))
        pdf.rect(12, y, 186, 6, "F")
        pdf.set_text_color(*BLACK)
        pdf.set_font("Helvetica", "", 8.5)
        vals = [metric, site_v, state_v, natl_v]
        for cx, cw, v in zip(col_x, col_w, vals):
            pdf.set_xy(cx + 1, y + 1)
            pdf.cell(cw - 1, 4, v)
        y += 6
    y += 4

    # Project Enhancement Opportunities
    y = _section_title(pdf, "Project Enhancement Opportunities", y)
    for opp in _enhancement_opportunities(result):
        y = _note_box(pdf, y, opp, font_size=8.2, line_h=3.9)

    _footer(pdf, fallback=fallback)

    # ════════════════════════════════════ PAGE 4: Methodology ════════════════
    pdf.add_page()
    _header(pdf, "Methodology & Data Sources (Reference)", pname)

    y = 30
    y = _section_title(pdf, "Data Sources", y)
    sources = [
        ("EJScreen",        "EPA EJScreen API v2.2 - census-tract-level environmental justice data"),
        ("Census ACS",      "U.S. Census Bureau American Community Survey 5-year estimates"),
        ("eGRID",           "EPA eGRID subregion emission factors (annual, CO2, SO2, NOx)"),
        ("AVERT",           "EPA AVERT avoided emissions marginal rates by state/region"),
        ("BenMAP",          "EPA BenMAP benefit-per-ton rates for PM2.5, SO2, NOx health valuation"),
        ("NREL JEDI",       "NREL Jobs and Economic Development Impact model multipliers"),
        ("InVEST",          "Natural Capital Project InVEST water yield and carbon seq. models"),
    ]
    for tool, desc in sources:
        pdf.set_font("Helvetica", "B", 9)
        pdf.set_text_color(*TEAL)
        pdf.set_xy(12, y)
        pdf.cell(30, 5, tool)
        pdf.set_font("Helvetica", "", 9)
        pdf.set_text_color(*BLACK)
        pdf.set_xy(44, y)
        pdf.multi_cell(156, 5, desc)
        y += 7

    y += 4
    y = _section_title(pdf, "EJ Community Classification", y)
    pdf.set_font("Helvetica", "", 9)
    pdf.set_text_color(*BLACK)
    pdf.set_xy(12, y)
    methodology_text = (
        "A project site is classified as an Environmental Justice (EJ) community under "
        "Justice40 criteria when its EPA EJScreen composite index score is at or above the "
        "80th percentile nationally. This threshold is used by EPA, DOE, and Treasury "
        "to identify disadvantaged communities eligible for enhanced federal benefits and "
        "requiring strengthened community engagement. The EJScreen composite index combines "
        "pollution burden (PM2.5, ozone, diesel particulate matter, air toxics, etc.) "
        "with demographic factors (minority population, low income, linguistic isolation, "
        "educational attainment, housing burden) to produce a single percentile score "
        "comparing the census tract to all U.S. tracts."
    )
    pdf.multi_cell(186, 5, methodology_text)

    y = pdf.get_y() + 6
    y = _section_title(pdf, "Community Benefits Scoring Methodology", y)
    pdf.set_font("Helvetica", "", 9)
    pdf.set_text_color(*BLACK)
    pdf.set_xy(12, y)
    scoring_text = (
        f"The Community Benefits dimension score (0-100) is a weighted average of five sub-"
        f"scores: (1) EJ index ({_sc_cb._WEIGHTS['ej_index']:.0%}) -- scaled from the EJScreen "
        f"percentile rank; (2) energy affordability ({_sc_cb._WEIGHTS['energy_affordability']:.0%}) "
        f"-- scaled from estimated energy burden vs. the DOE {_sc_cb._HIGH_ENERGY_BURDEN_PCT:.0f}% "
        f"high-burden threshold; (3) demographic vulnerability "
        f"({_sc_cb._WEIGHTS['demographic_vulnerability']:.0%}) -- combines minority population, "
        f"low-income population, and linguistic isolation; (4) IRA eligibility "
        f"({_sc_cb._WEIGHTS['ira_eligibility']:.0%}) -- binary 100/20 flag for Section 48(e) energy-"
        f"community status; (5) clean energy access ({_sc_cb._WEIGHTS['clean_energy_access']:.0%}) "
        f"-- a per-capita-income proxy for prior access to clean energy. This 0-100 score reflects "
        f"fixed EJScreen and Census demographic data for the project's census tract; it is not "
        f"affected by voluntary project design choices (see Project Enhancement Opportunities on "
        f"page 3 for what actually changes with project design). The composite impact score shown "
        f"on page 1 is the weighted average of all five impact dimensions (public health, economic "
        f"development, ecosystem services, community benefits, grid reliability) using client-"
        f"specified weights, and the Grand Unified Societal NPV sums monetized benefits across all "
        f"dimensions, discounted at 3% per annum."
    )
    pdf.multi_cell(186, 5, scoring_text)

    y = pdf.get_y() + 6
    y = _section_title(pdf, "Benchmark Sources & Limitations", y)
    pdf.set_font("Helvetica", "", 9)
    pdf.set_text_color(*BLACK)
    pdf.set_xy(12, y)
    limitations_text = (
        "National PM2.5/ozone benchmarks are from EPA EJScreen's 2022 national percentile tables; "
        "EPA NAAQS values are the current National Ambient Air Quality Standards. State PM2.5/ozone "
        "figures in this report are a simplified proxy (national average scaled by this grid "
        "region's fossil-generation share), not an authoritative state monitor average. National "
        "unemployment/poverty figures are illustrative averages, used as a placeholder for state "
        "figures that are not auto-sourced in this tool. County-level ACS breakouts are not "
        "separately available -- the Census data shown throughout this report is already at the "
        "more granular census-tract level."
    )
    pdf.multi_cell(186, 5, limitations_text)

    _footer(pdf, fallback=fallback)

    # ── Output ───────────────────────────────────────────────────────────────
    if isinstance(output_path, str):
        pdf.output(output_path)
    else:
        output_path.write(pdf.output())

    return output_path
