"""
Veridis — Decarbonization Roadmap Generator
5-step guided workflow. Step 1 (Building data) is fully implemented.
Steps 2–5 are wired up and will be built in subsequent iterations.

Run:  streamlit run app_decarb.py
"""
from __future__ import annotations
import os, sys, tempfile
import streamlit as st
import plotly.graph_objects as go
from datetime import date

sys.path.insert(0, os.path.dirname(__file__))

from src.models import (
    BuildingProfile, BuildingType, ClimateZone, BudgetTier,
    Locale, PortfolioInput, SBTiCategory, ScopeImpact,
)
from src.orchestrator import run_decarb_analysis
from src.roadmap_builder import calculate_sbti_targets, sbti_required_targets
from src.locale_profile import profile_for
from src.output import palette as _PAL
from app_de_ui import DE_DEFAULTS
import app_de_ui as de_ui
from src.mac_curve import generate_mac_curve, mac_curve_data
from src.output.glide_path import generate_glide_path
from src.output.excel_workbook import generate_decarb_workbook
from cli_decarb import (
    _parse_type, _parse_cz, _parse_budget, load_portfolio_csv,
    _TYPE_MAP, _CZ_MAP, _BUDGET_MAP,
)
from src.weather import zip_to_climate_zone as _zip_to_cz


# ─────────────────────────────────────────────────────────────────────
# Display maps (nicer labels for selectboxes)
# ─────────────────────────────────────────────────────────────────────

# Building type: "office" → "Office", etc.
_TYPE_DISPLAY   = [v.value for v in _TYPE_MAP.values()]
_TYPE_KEY_OF    = {v.value: k for k, v in _TYPE_MAP.items()}

# Climate zone: "4a" → "4A — Mixed, humid", etc.
_CZ_DISPLAY     = [v.value for v in _CZ_MAP.values()]
_CZ_KEY_OF      = {v.value: k for k, v in _CZ_MAP.items()}
_CZ_VALUE_OF    = {k: v.value for k, v in _CZ_MAP.items()}   # "4a" → display string

# Budget tiers for Step 2
_BUDGET_LABELS = [
    "Low cost only (under $200K)",
    "Moderate investment ($200K–$1M)",
    "Aggressive investment ($1M–$3M)",
    "No budget constraint",
]
_BUDGET_TO_TIER = {
    "Low cost only (under $200K)":     BudgetTier.LOW_COST,
    "Moderate investment ($200K–$1M)": BudgetTier.MODERATE,
    "Aggressive investment ($1M–$3M)": BudgetTier.AGGRESSIVE,
    "No budget constraint":            BudgetTier.DEEP_RETROFIT,
}
_BUDGET_AMOUNTS = {
    BudgetTier.LOW_COST:      200_000,
    BudgetTier.MODERATE:      800_000,
    BudgetTier.AGGRESSIVE:  2_500_000,
    BudgetTier.DEEP_RETROFIT: float("inf"),
}

# Equipment field → model value conversions
_HVAC_MAP = {
    "Don't know":            None,
    "Chiller + boiler":      "chiller",
    "Rooftop units (RTU)":   "RTU",
    "Heat pump (air-source)":"heat pump",
    "Heat pump (ground-source)": "heat pump",
    "VRF system":            "VRF",
    "Fan coil units":        "other",
    "Other / mixed":         "other",
}
_LIGHTING_MAP = {
    "Don't know":                       None,
    "Mostly fluorescent (T8/T12)":      "fluorescent",
    "Mixed (some LED, some fluorescent)":"mixed",
    "Mostly LED":                        "LED",
    "HID / high-bay":                    "HID",
}
_BAS_TO_BOOL = {
    "Don't know":                          False,
    "No BAS":                              False,
    "Basic BAS (scheduling only)":         True,
    "Advanced BAS (scheduling + monitoring)": True,
    "Advanced BAS with FDD (fault detection)": True,
}

# End-use display names and color palette
_EU_DISPLAY = {
    "heating":       "Heating",
    "cooling":       "Cooling",
    "lighting":      "Lighting",
    "plug_loads":    "Plug loads",
    "water_heating": "Hot water",
    "ventilation":   "Ventilation",
    "other":         "Other",
    "Other":         "Other",
}
_EU_COLORS = list(_PAL.END_USE)        # shared with PNG/PDF/Excel deliverables

_PHASE_COLORS = dict(_PAL.PHASE)


# ─────────────────────────────────────────────────────────────────────
# CSS
# ─────────────────────────────────────────────────────────────────────

_CSS = """
<style>
/* ═══════════════════════════════════════════════════════════
   VERIDIS — DESIGN SYSTEM
   Calm, corporate, warm: sustainability-consultancy feel.
   Values mirror src/output/palette.py (used by PDF/PNG/Excel).
   ════════════════════════════════════════════════════════ */
:root {
    --bg:           #F5F5F0;   /* warm off-white page            */
    --ink:          #1B2A4A;   /* navy — headings, primary text  */
    --ink-2:        #3D4B63;   /* body text                      */
    --muted:        #5E6B7E;   /* labels, secondary text         */
    --faint:        #8C97A6;   /* help text, table headers       */
    --line:         #D6DBE0;   /* borders, dividers              */
    --surface:      #E8EDF2;   /* cards, secondary backgrounds   */
    --raised:       #FAFAF7;   /* tables / content inside cards  */
    --accent:       #2A7F6F;   /* teal — primary actions         */
    --accent-dark:  #1F5F53;
    --accent-soft:  #DDEDE9;
    --slate:        #4F6D8F;   /* secondary data colour (Scope 2) */
    --slate-soft:   #DFE6EE;
    --amber:        #D4A843;   /* highlights / warnings (fills)  */
    --amber-dark:   #8C6D1F;   /* amber text on light grounds    */
    --amber-soft:   #F6EDD3;
}

/* ── Force light mode, set page background ──────────────── */
html, body {
    color-scheme: light !important;
    background-color: var(--bg) !important;
}
[data-testid="stAppViewContainer"],
[data-testid="stMain"],
[data-testid="stMainBlockContainer"] {
    color-scheme: light !important;
    background-color: var(--bg) !important;
    color: var(--ink) !important;
}
.block-container {
    max-width: 800px !important;
    padding: 1.25rem 1.5rem 5rem !important;
    background-color: var(--bg);
}
h1, h2, h3, h4 { color: var(--ink) !important; }

/* ── Hide Streamlit chrome ───────────────────────────────── */
section[data-testid="stSidebar"] { display: none !important; }
header[data-testid="stHeader"]   { display: none !important; }
#MainMenu, footer                 { display: none !important; }
div[data-testid="stDeployButton"] { display: none !important; }

/* ── TOPBAR ──────────────────────────────────────────────── */
.vrd-topbar {
    display: flex; align-items: center; justify-content: space-between;
    padding: 10px 0 14px; border-bottom: 1px solid var(--line);
    margin-bottom: 22px;
}
.vrd-brand {
    font-size: 15px; font-weight: 600; color: var(--ink);
    display: flex; align-items: center; gap: 7px;
    letter-spacing: -0.01em;
}

/* ── STEP BAR ────────────────────────────────────────────── */
.vrd-steps { display: flex; margin-bottom: 28px; }
.vrd-step {
    flex: 1; text-align: center; padding: 9px 3px;
    font-size: 11.5px; color: var(--faint);
    border-bottom: 2px solid var(--line); line-height: 1.4;
    white-space: nowrap; overflow: hidden; text-overflow: ellipsis;
}
.vrd-step.active { color: var(--ink); border-bottom-color: var(--ink); font-weight: 600; }
.vrd-step.done   { color: var(--accent); border-bottom-color: var(--accent); }

/* ── CARDS — blue-gray on warm page ─────────────────────── */
.vrd-card {
    border: 1px solid var(--line); border-radius: 10px;
    padding: 18px 22px; margin-bottom: 16px;
    background: var(--surface);
    border-left: 3px solid var(--accent);
}
.vrd-card-t {
    font-size: 15px; font-weight: 600; margin-bottom: 5px;
    color: var(--ink); letter-spacing: -0.01em;
}
.vrd-card-sub { font-size: 13px; color: var(--muted); line-height: 1.6; margin-bottom: 2px; }

/* ── TIP BOXES — soft teal ───────────────────────────────── */
.vrd-tip {
    background: var(--accent-soft); border: 1px solid #C2DDD7;
    border-radius: 6px; padding: 10px 14px; margin: 4px 0 14px;
    font-size: 12.5px; color: var(--accent-dark); line-height: 1.65;
}
.vrd-tip b { color: var(--ink); }

/* ── GUIDE / HELP PANEL ──────────────────────────────────── */
.vrd-guide {
    background: var(--surface); border: 1px solid var(--line);
    border-radius: 10px; padding: 16px 22px; margin-bottom: 20px;
}
.vrd-guide-t    { font-size: 14px; font-weight: 600; margin-bottom: 8px; color: var(--ink); }
.vrd-guide-body { font-size: 13px; color: var(--ink-2); line-height: 1.8; }
.vrd-guide-body b { color: var(--ink); }

/* ── FIELD HELP & AUTO-DETECT ────────────────────────────── */
.vrd-fh   { font-size: 11px; color: var(--faint); line-height: 1.45; margin-top: 1px; margin-bottom: 10px; }
.vrd-auto { font-size: 11px; color: var(--accent); margin-top: 1px; margin-bottom: 3px; }

/* ── SECTION LABELS — uppercase, spaced ─────────────────── */
.vrd-section {
    font-size: 11px; font-weight: 700; color: var(--muted);
    margin: 22px 0 10px; text-transform: uppercase; letter-spacing: 0.07em;
}

/* ── DIVIDER ─────────────────────────────────────────────── */
.vrd-hr { border: none; border-top: 1px solid var(--line); margin: 20px 0; }

/* ── STUB ────────────────────────────────────────────────── */
.vrd-stub { text-align:center; padding:60px 24px; color:var(--faint); font-size:14px; line-height:1.8; }
.vrd-stub-icon { font-size:32px; margin-bottom:12px; }
.vrd-stub b { color:var(--muted); }

/* ── EUI BENCHMARK ───────────────────────────────────────── */
.vrd-bench {
    display: grid; grid-template-columns: 1fr auto 1fr;
    gap: 12px; align-items: center; margin: 14px 0 16px;
    padding: 18px 22px; background: var(--surface);
    border: 1px solid var(--line); border-radius: 8px;
}
.bench-side  { text-align: center; }
.bench-val   { font-size: 28px; font-weight: 600; color: var(--ink); line-height: 1.2; }
.bench-lab   { font-size: 11px; color: var(--muted); margin-top: 4px; }
.bench-vs    {
    text-align: center; white-space: nowrap; font-size: 12px; font-weight: 500;
    padding: 6px 14px; border-radius: 6px;
    background: var(--raised); border: 1px solid var(--line); color: var(--muted);
}
.bench-vs.above { background: var(--amber-soft); border-color: var(--amber); color: var(--amber-dark); }
.bench-vs.below { background: var(--accent-soft); border-color: #B5D6CF; color: var(--accent-dark); }

/* ── METRIC CARDS ────────────────────────────────────────── */
.vrd-metrics { display: grid; grid-template-columns: repeat(3,1fr); gap: 12px; margin: 0 0 16px; }
.vrd-m {
    background: var(--surface) !important; border: 1px solid var(--line);
    border-radius: 8px; padding: 14px 16px;
}
.vrd-m-val  { font-size: 22px; font-weight: 600; color: var(--ink); }
.vrd-m-lab  { font-size: 11px; color: var(--muted); margin-top: 3px; }
.vrd-m-help { font-size: 11px; color: var(--faint); margin-top: 5px; line-height: 1.45; }

/* ── INTERPRETATION BOX ──────────────────────────────────── */
.vrd-interp {
    background: var(--raised) !important; border: 1px solid var(--line);
    border-left: 3px solid var(--slate);
    border-radius: 6px; padding: 12px 15px; margin: 10px 0 14px;
    font-size: 12.5px; color: var(--ink-2) !important; line-height: 1.7;
}
.vrd-interp b { color: var(--ink) !important; }

/* ── END-USE FOOTNOTE ────────────────────────────────────── */
.vrd-eu-foot { font-size: 11px; color: var(--faint); margin-top: 4px; line-height: 1.5; }

/* ── SBTI COMPARISON ─────────────────────────────────────── */
.vrd-sbti-cmp { display: grid; grid-template-columns: 1fr 1fr; gap: 10px; margin: 10px 0 0; }
.vrd-sbti-col {
    background: var(--raised); border: 1px solid var(--line); border-radius: 6px;
    padding: 12px 14px; font-size: 12px; color: var(--ink-2); line-height: 1.7;
}
.vrd-sbti-col b { color: var(--ink); }
.vrd-sbti-col.v2 { border-color: #B5D6CF; background: var(--accent-soft); color: var(--accent-dark); }
.vrd-sbti-col.v2 b { color: var(--ink); }

/* ── ECM TABLE ───────────────────────────────────────────── */
.ecm-tbl { width:100%; border-collapse:collapse; font-size:12px; margin-top:8px; margin-bottom:4px; background:var(--raised) !important; }
.ecm-tbl thead tr { border-bottom: 1px solid var(--line); background:var(--raised) !important; }
.ecm-tbl th { font-size:11px; color:var(--faint) !important; font-weight:600; padding:6px 8px; text-align:left; background:var(--raised) !important; letter-spacing:0.03em; }
.ecm-tbl td { padding:5px 8px; border-bottom:1px solid #ECEEEA; vertical-align:middle; color:var(--ink-2) !important; background:var(--raised) !important; }
.ecm-tbl tbody tr:last-child td { border-bottom:none; }
.ecm-name { font-weight:500; color:var(--ink) !important; }
.ecm-neg  { color:var(--accent) !important; font-weight:600; }
.ecm-pos  { color:var(--muted) !important; }

/* ── SCOPE TAGS ──────────────────────────────────────────── */
.st1  { display:inline-block; font-size:10px; padding:2px 7px; border-radius:4px; background:var(--amber-soft); color:var(--amber-dark); white-space:nowrap; font-weight:500; }
.st2  { display:inline-block; font-size:10px; padding:2px 7px; border-radius:4px; background:var(--slate-soft); color:var(--slate); white-space:nowrap; font-weight:500; }
.st12 { display:inline-block; font-size:10px; padding:2px 7px; border-radius:4px; background:#D5DDE6; color:var(--ink-2); white-space:nowrap; font-weight:500; }
.st1x { display:inline-block; font-size:10px; padding:2px 7px; border-radius:4px; background:var(--accent-soft); color:var(--accent-dark); white-space:nowrap; font-weight:500; }

/* ── EXPANDERS ───────────────────────────────────────────── */
[data-testid="stExpander"],
[data-testid="stExpanderContent"],
[data-testid="stExpanderContent"] > div {
    background-color: var(--raised) !important;
    color: var(--ink) !important;
}
[data-testid="stExpander"] details { border-color: var(--line) !important; }
[data-testid="stExpander"] summary {
    background-color: var(--surface) !important;
    color: var(--ink) !important;
    border-bottom: 1px solid var(--line);
    font-weight: 500;
}
[data-testid="stExpanderContent"] p,
[data-testid="stExpanderContent"] span,
[data-testid="stExpanderContent"] td,
[data-testid="stExpanderContent"] th { color: var(--ink) !important; }

/* ── PHASE CARD HEADERS — tinted by phase ────────────────── */
/* Keyed containers: a positional :nth-child selector matched every expander
   as "first" because Streamlit wraps each one in its own element container. */
.st-key-phase_card_1 [data-testid="stExpander"] summary {
    background-color: var(--accent-soft) !important;
    border-left: 3px solid var(--accent) !important;
}
.st-key-phase_card_2 [data-testid="stExpander"] summary {
    background-color: var(--slate-soft) !important;
    border-left: 3px solid var(--slate) !important;
}
.st-key-phase_card_3 [data-testid="stExpander"] summary {
    background-color: var(--amber-soft) !important;
    border-left: 3px solid var(--amber) !important;
}

/* ── GAP CLOSURE ─────────────────────────────────────────── */
.vrd-gap-close {
    background: var(--amber-soft); border: 1px solid #E6D29A;
    border-left: 3px solid var(--amber); border-radius: 8px;
    padding: 14px 16px; margin: 10px 0 14px;
    font-size: 12.5px; color: var(--amber-dark); line-height: 1.6;
}
.vrd-gap-close b { color: var(--ink); }
.vrd-gap-met {
    background: var(--accent-soft); border: 1px solid #B5D6CF;
    border-left: 3px solid var(--accent); border-radius: 8px;
    padding: 14px 16px; margin: 10px 0 14px;
    font-size: 12.5px; color: var(--accent-dark); line-height: 1.6;
}
.vrd-gap-met b { color: var(--ink); }
.gap-tree {
    font-family: ui-monospace, "Cascadia Code", "Source Code Pro", monospace;
    font-size: 11.5px; white-space: pre-wrap; line-height: 1.8;
    margin-top: 10px; padding-top: 8px;
    border-top: 1px solid rgba(27,42,74,0.08);
    color: inherit;
}

/* ── SBTI / REGULATORY PANELS + BUDGET NOTE ──────────────── */
.vrd-sbti-box {
    background: var(--surface); border: 1px solid var(--line); border-radius: 8px;
    padding: 14px 16px; margin: 10px 0 14px;
    font-size: 12.5px; color: var(--ink-2); line-height: 1.6;
}
.vrd-sbti-box b { color: var(--ink); }
.vrd-sbti-box h4 { font-size: 12px; letter-spacing: 0.04em; text-transform: uppercase;
    color: var(--accent) !important; margin: 12px 0 4px; }
.vrd-sbti-box h4:first-child { margin-top: 0; }
.vrd-sbti-box h4 { padding: 0 !important; line-height: 1.5; }
.vrd-sbti-box [data-testid="stHeaderActionElements"],
.vrd-sbti-box h4 a { display: none !important; }
.vrd-sbti-box ul { margin: 2px 0 6px 18px; padding: 0; }
.vrd-sbti-box .note { font-size: 11px; color: var(--muted); }
.vrd-budget-note {
    background: var(--slate-soft); border: 1px solid #C9D4E0; border-radius: 6px;
    padding: 10px 14px; margin: 4px 0 14px;
    font-size: 12.5px; color: var(--ink-2); line-height: 1.6;
}
.vrd-budget-note b { color: var(--ink); }

/* ── CHART LABELS ────────────────────────────────────────── */
.vrd-chart-t   { font-size: 14px; font-weight: 600; color: var(--ink); margin-bottom: 3px; letter-spacing:-0.01em; }
.vrd-chart-sub { font-size: 12px; color: var(--muted); margin-bottom: 6px; }
.vrd-legend    { display:flex; gap:14px; justify-content:center; font-size:11px; color:var(--muted); margin:4px 0 4px; }
.vrd-leg-item  { display:flex; align-items:center; gap:4px; }
.vrd-leg-dot   { width:10px; height:10px; border-radius:2px; flex-shrink:0; }

/* ── DELIVERABLES GRID ───────────────────────────────────── */
.vrd-dl-grid {
    display: grid; grid-template-columns: repeat(3, 1fr);
    gap: 12px; margin: 16px 0 20px;
}
.vrd-dl-card {
    border: 1px solid var(--line); border-radius: 8px;
    padding: 16px 14px; text-align: center; background: var(--surface);
    display: flex; flex-direction: column; align-items: center; gap: 4px;
}
.vrd-dl-icon  { font-size: 22px; margin-bottom: 2px; }
.vrd-dl-name  { font-size: 13px; font-weight: 600; color: var(--ink); }
.vrd-dl-type  { font-size: 11px; color: var(--faint); }
.vrd-dl-badge { display:inline-block; margin-top:6px; padding:2px 10px; border-radius:4px; font-size:11px; font-weight:500; background:var(--slate-soft); color:var(--slate); }
.vrd-dl-badge.xl { background: var(--accent-soft); color: var(--accent-dark); }
.vrd-dl-section { font-size:11px; font-weight:700; color:var(--muted); margin:16px 0 8px; text-transform:uppercase; letter-spacing:0.07em; }

/* ── PORTFOLIO NOTE ──────────────────────────────────────── */
.vrd-col-note { font-size:11px; color:var(--faint); line-height:1.6; margin-bottom:14px; }
.vrd-col-note code { background:var(--surface); padding:1px 5px; border-radius:3px; font-size:11px; color:var(--ink-2); }

/* ── BUTTONS ─────────────────────────────────────────────── */
button[kind="primary"] {
    background-color: var(--accent) !important; border-color: var(--accent) !important;
    color: #FFFFFF !important;
}
button[kind="primary"]:hover {
    background-color: var(--accent-dark) !important; border-color: var(--accent-dark) !important;
}
button[kind="secondary"] {
    background-color: transparent !important; color: var(--ink) !important;
    border: 1px solid #BFC7D0 !important;
}
button[kind="secondary"]:hover { border-color: var(--accent) !important; color: var(--accent) !important; }
[data-testid="stDownloadButton"] button {
    background-color: var(--surface) !important; color: var(--ink) !important;
    border: 1px solid var(--line) !important;
}
[data-testid="stDownloadButton"] button:hover { border-color: var(--accent) !important; color: var(--accent) !important; }

/* ── HELP BUTTON — small bordered text link ──────────────── */
/* Targeted by widget key: a positional selector also caught every nav row's
   right-hand primary button. */
.st-key-btn_help button {
    background: transparent !important; box-shadow: none !important;
    border: 1px solid rgba(27,42,74,0.3) !important;
    color: var(--ink) !important; font-size: 11px !important;
    font-weight: 400 !important; padding: 3px 12px !important;
    height: 30px !important; min-height: 0 !important; opacity: 0.75;
}

/* ── STREAMLIT ALERTS — muted to the palette ─────────────── */
[data-testid="stAlert"] { border-radius: 6px; }
[data-testid="stAlertContentInfo"]    { color: var(--ink-2) !important; }
[data-testid="stAlertContentWarning"] { color: var(--amber-dark) !important; }

/* ── WIDGET SPACING ──────────────────────────────────────── */
div[data-testid="stVerticalBlock"] > div { gap: 0 !important; }
div.stTextInput > div   { margin-bottom: 0 !important; }
div.stNumberInput > div { margin-bottom: 0 !important; }
div.stSelectbox > div   { margin-bottom: 0 !important; }
</style>
"""


# ─────────────────────────────────────────────────────────────────────
# Small render helpers
# ─────────────────────────────────────────────────────────────────────

def _tip(html: str) -> None:
    st.markdown(f'<div class="vrd-tip">{html}</div>', unsafe_allow_html=True)


def _fh(text: str) -> None:
    """Always-visible field help text rendered below a widget."""
    st.markdown(f'<div class="vrd-fh">{text}</div>', unsafe_allow_html=True)


def _section(text: str) -> None:
    st.markdown(f'<div class="vrd-section">{text}</div>', unsafe_allow_html=True)


def _interp(html: str) -> None:
    st.markdown(f'<div class="vrd-interp">{html}</div>', unsafe_allow_html=True)


def _metrics_row(items: list[tuple[str, str, str]]) -> None:
    """Render three metric cards. Each item = (big_value, label, help_text)."""
    cards = "".join(
        f'<div class="vrd-m">'
        f'<div class="vrd-m-val">{v}</div>'
        f'<div class="vrd-m-lab">{l}</div>'
        f'<div class="vrd-m-help">{h}</div>'
        f'</div>'
        for v, l, h in items
    )
    st.markdown(f'<div class="vrd-metrics">{cards}</div>', unsafe_allow_html=True)


def _bench(your_eui: float, peer_eui: float, delta_pct: float) -> None:
    """3-cell EUI benchmark widget: your EUI | delta badge | peer median."""
    direction = "above" if delta_pct > 0 else "below"
    cls = "above" if delta_pct > 0 else "below"
    st.markdown(
        f'<div class="vrd-bench">'
        f'  <div class="bench-side">'
        f'    <div class="bench-val">{your_eui:.1f}</div>'
        f'    <div class="bench-lab">Your site EUI (kBtu/sf)</div>'
        f'  </div>'
        f'  <div class="bench-vs {cls}">{abs(delta_pct):.0f}% {direction} median</div>'
        f'  <div class="bench-side">'
        f'    <div class="bench-val">{peer_eui:.1f}</div>'
        f'    <div class="bench-lab">CBECS peer median</div>'
        f'  </div>'
        f'</div>',
        unsafe_allow_html=True,
    )


def _eu_fractions(breakdown: dict) -> dict:
    """End-use breakdown (absolute energy) → fractions of the total."""
    total = sum(breakdown.values()) or 1.0
    return {k: v / total for k, v in breakdown.items()}


def _end_use_bar(breakdown: dict) -> go.Figure:
    """Horizontal stacked bar — categories under 5% merged into Other."""
    threshold = 0.05
    main: dict[str, float] = {}
    merged_total = 0.0
    merged_names: list[str] = []

    for cat, pct in breakdown.items():
        if pct >= threshold:
            main[cat] = pct
        else:
            merged_total += pct
            merged_names.append(_EU_DISPLAY.get(cat, cat.replace("_", " ")))

    if merged_total > 0:
        main["other"] = main.get("other", 0) + merged_total

    total = sum(main.values()) or 1.0
    normed = {k: v / total * 100 for k, v in main.items()}

    fig = go.Figure()
    for i, (cat, pct) in enumerate(normed.items()):
        name = _EU_DISPLAY.get(cat, cat.replace("_", " ").title())
        fig.add_trace(go.Bar(
            x=[pct], y=[""], orientation="h",
            name=name,
            marker_color=_EU_COLORS[i % len(_EU_COLORS)],
            text=f"{name}  {pct:.0f}%",
            textposition="inside",
            insidetextanchor="middle",
            textfont=dict(color="#1B2A4A" if i % len(_EU_COLORS) >= 2 else "white",
                          size=11, family="sans-serif"),
            hovertemplate=f"{name}: {pct:.1f}%<extra></extra>",
            showlegend=False,
        ))

    fig.update_layout(
        barmode="stack",
        height=48,
        margin=dict(l=0, r=0, t=0, b=0),
        xaxis=dict(visible=False, range=[0, 100]),
        yaxis=dict(visible=False),
        paper_bgcolor="rgba(0,0,0,0)",
        plot_bgcolor="rgba(0,0,0,0)",
    )
    return fig, merged_names


def _scope_tag_html(scope: "ScopeImpact | None") -> str:
    return {
        ScopeImpact.SCOPE_1_ONLY:  '<span class="st1">Scope 1</span>',
        ScopeImpact.SCOPE_2_ONLY:  '<span class="st2">Scope 2</span>',
        ScopeImpact.SCOPE_1_AND_2: '<span class="st12">Both</span>',
        ScopeImpact.SCOPE_1_TO_2:  '<span class="st1x">1→2</span>',
    }.get(scope, '<span class="st2">Scope 2</span>')


def _ecm_table_html(ecms: list, lp=None) -> str:
    from html import escape
    lp = lp or profile_for(Locale.US)
    multi = len({e.building.name for e in ecms}) > 1
    rows = [
        '<table class="ecm-tbl"><thead><tr>'
        '<th>Measure</th><th>Scope</th>'
        '<th style="text-align:right">CO₂ t/yr</th>'
        '<th style="text-align:right">Net cost</th>'
        '<th style="text-align:right">Payback</th>'
        '<th style="text-align:right">MAC</th>'
        '</tr></thead><tbody>'
    ]
    order = ((lambda x: (x.implementation_year, x.ecm.sequence_priority)) if lp.is_de
             else (lambda x: x.simple_payback_years))
    for e in sorted(ecms, key=order):
        pb       = f"{e.simple_payback_years:.1f} yr" if e.simple_payback_years < 50 else ">50 yr"
        mac_cls  = "ecm-neg" if e.mac < 0 else "ecm-pos"
        mac_str  = f"{'−' if e.mac < 0 else '+'}{lp.money(abs(e.mac))}"
        rows.append(
            f'<tr>'
            f'<td class="ecm-name">{e.ecm.name}'
            + (f'<br><span style="font-size:10.5px;color:#5E6B7E">{e.ecm.ecm_id[7:]} · '
               + (f'{escape(e.building.name)} · ' if multi else '')
               + f'{e.implementation_year} · BEG {lp.money(e.beg_subsidy_eur)} · '
               f'{e.ecm.geg_reference}</span>' if lp.is_de else "")
            + '</td>'
            f'<td>{_scope_tag_html(e.ecm.scope_impact)}</td>'
            f'<td style="text-align:right">{e.annual_co2_savings_tons:.1f}</td>'
            f'<td style="text-align:right">{lp.money(e.net_cost_after_incentives)}</td>'
            f'<td style="text-align:right">{pb}</td>'
            f'<td style="text-align:right" class="{mac_cls}">{mac_str}</td>'
            f'</tr>'
        )
    rows.append('</tbody></table>')
    return '\n'.join(rows)


def _phase_interp(ph, roadmap) -> str:
    neg_mac   = [e for e in ph.ecms if e.mac < 0]
    s1_ecms   = [e for e in ph.ecms if e.ecm.scope_impact in
                 (ScopeImpact.SCOPE_1_ONLY, ScopeImpact.SCOPE_1_AND_2)]
    elec_ecms = [e for e in ph.ecms if e.ecm.scope_impact == ScopeImpact.SCOPE_1_TO_2]
    s2_ecms   = [e for e in ph.ecms if e.ecm.scope_impact == ScopeImpact.SCOPE_2_ONLY]

    if ph.phase_number == 1:
        s1_note = (
            f" {len(s1_ecms)} measure(s) address Scope 1 (gas combustion) directly."
            if s1_ecms else ""
        )
        return (
            f"<b>What this means:</b> "
            f"{'All' if len(neg_mac) == len(ph.ecms) else len(neg_mac)} of {len(ph.ecms)} "
            "Phase 1 measures have a <b>negative MAC — they save more money than they cost</b> "
            "over their lifetime. Most target Scope 2 (electricity) through controls and lighting."
            + s1_note
            + " Start here: the payback from Phase 1 finances Phase 2 investment."
        )
    elif ph.phase_number == 2:
        both_ecms = [e for e in ph.ecms if e.ecm.scope_impact == ScopeImpact.SCOPE_1_AND_2]
        both_note = (
            f" {len(both_ecms)} envelope/ventilation measure(s) reduce both Scope 1 and Scope 2 "
            "by cutting total heating and cooling load." if both_ecms else ""
        )
        return (
            "<b>What this means:</b> Phase 2 measures are positive MAC but still cost-effective. "
            "Any BAS or controls upgrade here is the enabler for Phase 3 optimization — sequence "
            "these before advanced measures."
            + both_note
        )
    elif ph.phase_number == 3:
        if elec_ecms:
            elec_co2 = sum(e.annual_co2_savings_tons for e in elec_ecms)
            return (
                f"<b>What this means:</b> "
                f"Electrification measures <span class='st1x'>1→2</span> "
                f"<b>eliminate Scope 1 gas by switching to electric equipment</b>. "
                f"Heat pumps are 3–4× more efficient than gas combustion, so total emissions drop "
                f"even as electricity use rises. "
                f"{len(elec_ecms)} electrification measure(s) account for "
                f"<b>{elec_co2:.0f} tCO₂e/yr net reduction</b>. "
                + ("Heat pumps receive 30–70% BEG funding and meet GEG §71 on their own."
                   if roadmap.portfolio.locale == Locale.DE else
                   "Solar PV qualifies for the 30% IRA ITC.")
            )
        return (
            "<b>What this means:</b> Deep decarbonization measures with longer paybacks. "
            "Implement after Phases 1–2 have reduced load, enabling right-sizing of equipment "
            "and improving economics."
        )
    return ""


def _budget_info(roadmap) -> tuple[float, str]:
    """Return (budget_co2_threshold, note_html) for the MAC curve budget line."""
    lp     = profile_for(roadmap.portfolio.locale)
    label  = S.get("tgt_budget", _BUDGET_LABELS[1])
    tier   = {**_BUDGET_TO_TIER, **de_ui.BUDGET_TIER_DE}.get(label, BudgetTier.MODERATE)
    amounts = de_ui.BUDGET_AMOUNTS_DE if lp.is_de else _BUDGET_AMOUNTS
    amount = amounts.get(tier, float("inf"))
    if amount == float("inf"):
        return float("inf"), ""

    mac_rows   = mac_curve_data(roadmap.all_ecms)
    ecm_lookup = {e.ecm.ecm_id: e for e in roadmap.all_ecms}
    cum_cost = 0.0
    cum_co2  = 0.0
    n_funded = 0

    for row in mac_rows:
        ecm = ecm_lookup.get(row["ecm_id"])
        if ecm is None:
            continue
        if cum_cost + ecm.net_cost_after_incentives > amount:
            break
        cum_cost += ecm.net_cost_after_incentives
        cum_co2  += row["co2_savings"]
        n_funded += 1

    additional = max(0, roadmap.total_net_cost - amount)
    if additional > 0:
        note = (
            f"<b>Budget overlay:</b> Your {label} "
            f"funds {n_funded} of {len(mac_rows)} measures "
            f"({lp.money(cum_cost)} of {lp.money(amount)} committed). "
            f"Full roadmap requires <b>{lp.money(additional)} additional investment</b>. "
            "The dashed line on the MAC curve marks your budget boundary — all phases are shown."
        )
    else:
        note = (
            f"<b>Budget overlay:</b> Your {label} "
            f"({lp.money(amount)}) covers the full roadmap ({lp.money(roadmap.total_net_cost)} net). "
            "No additional budget needed."
        )
    return cum_co2, note


def _scope_target_lines(roadmap) -> str:
    """Separate Scope 1 / Scope 2 target lines (SBTi V2.0 disallows a combined target)."""
    lines = []
    lp = profile_for(roadmap.portfolio.locale)
    for scope, label in (("scope1", f"Scope 1 ({lp.scope1_label})"),
                         ("scope2", f"Scope 2 ({lp.scope2_label})")):
        t = roadmap.scope_targets.get(scope)
        if not t:
            continue
        status = f"gap {t['gap_tons']:,.0f} t" if t["gap_tons"] > 0 else "✓ achieved"
        lines.append(
            f"{label} target: -{t['target_pct']:.0f}% ({t['target_tons']:,.0f} t/yr) · "
            f"achieved {t['achieved_pct']:.1f}% ({t['achieved_tons']:,.0f} t) · {status}"
        )
    return "\n".join(lines)


def _sbti_v2_html(roadmap) -> str:
    """SBTi V2.0 results: category requirements, framework comparison,
    barriers & levers (best-efforts reporting), and Category A neutralization."""
    from html import escape
    port = roadmap.portfolio
    out = [
        '<div class="vrd-sbti-box">',
        "<h4>SBTi V2.0 company category</h4>",
        f"<b>{escape(port.sbti_category.value)}</b> — "
        f"{escape(sbti_required_targets(port.sbti_category))}.",
    ]

    cmp = roadmap.sbti_target_comparison
    if cmp:
        v1, v2 = cmp["v1"], cmp["v2"]
        out += [
            "<h4>Target framework comparison</h4>",
            '<div class="vrd-sbti-cmp">',
            f'<div class="vrd-sbti-col"><b>V1.3.1</b> — valid until {v1["valid_until"]}<br>'
            f'Required: <b>{v1["total_required_pct"]:.0f}%</b> combined Scope 1+2</div>',
            f'<div class="vrd-sbti-col v2"><b>V2.0</b> — mandatory from {v2["mandatory_from"]}<br>'
            f'Required: <b>{v2["total_required_pct"]:.0f}%</b> each for Scope 1 and Scope 2 '
            f'({v2["annual_rate_pct"]}%/yr, {cmp["base_year"]}→{cmp["target_year"]})</div>',
            "</div>",
        ]

    bl = roadmap.barriers_and_levers
    if roadmap.remaining_gap_tons > 0 and bl:
        def _ul(items):
            return "<ul>" + "".join(f"<li>{escape(i)}</li>" for i in items) + "</ul>"
        out += [
            "<h4>Barriers &amp; levers — best-efforts documentation</h4>",
            "<b>Levers deployed</b>", _ul(bl.get("levers_deployed", [])),
            "<b>Barriers</b>", _ul(bl.get("barriers", [])),
            "<b>Planned actions to close the gap</b>", _ul(bl.get("planned_actions", [])),
            f'<div class="note">{escape(bl.get("sbti_reporting_note", ""))}</div>',
        ]

    ns = roadmap.neutralization_schedule
    if ns:
        src = ("your Scope 1–3 footprint" if port.scope3_footprint_tons > 0
               else "building Scope 1+2 (no Scope 1–3 footprint entered)")
        out += [
            "<h4>Neutralization requirement (Category A)</h4>",
            f"Based on {src} of <b>{ns['footprint_tons']:,.0f} tCO₂e</b>, you need to neutralize:",
            "<ul>",
            f"<li><b>{ns['target_2035_tons']:,.0f} tCO₂e</b> by 2035 (1%)</li>",
            f"<li><b>~{ns['target_2040_tons']:,.0f} tCO₂e</b> by 2040 (estimated, linear)</li>",
            f"<li><b>{ns['target_nz_tons']:,.0f} tCO₂e</b> (100%) by {ns['net_zero_year']}</li>",
            "</ul>",
            f'<div class="note">{escape(ns["method"])}. Examples: biochar, DACCS, BECCS, '
            "enhanced weathering.</div>",
        ]

    out.append("</div>")
    return "".join(out)


def _gap_html(roadmap) -> str:
    scope_lines = _scope_target_lines(roadmap)
    if roadmap.remaining_gap_tons <= 0:
        return (
            '<div class="vrd-gap-met">'
            f'<b>Target achieved.</b> Your roadmap meets the '
            f'{roadmap.portfolio.target_reduction_pct:.0f}% target separately for '
            'Scope 1 and Scope 2, as SBTi V2.0 requires.'
            f'<div class="gap-tree">{scope_lines}</div>'
            '</div>'
        )

    lp    = profile_for(roadmap.portfolio.locale)
    plan  = roadmap.gap_closure_plan
    s1_t  = roadmap.remaining_scope1_tons
    s2_t  = roadmap.remaining_scope2_tons
    total = roadmap.remaining_gap_tons

    tree = scope_lines + "\n"

    if s2_t > 0:
        scale = (
            "< 500 t — green tariff with HKN / on-site PV scale" if lp.is_de and s2_t < 500 else
            "500–5,000 t — corporate PPA scale" if lp.is_de and s2_t < 5_000 else
            "5,000+ t — long-term PPA scale" if lp.is_de else
            "< 500 t — community solar / green tariff scale" if s2_t < 500 else
            "500–5,000 t — aggregated PPA scale" if s2_t < 5_000 else
            "5,000+ t — VPPA / physical PPA scale"
        )
        tree += f"\nScope 2 target gap: {s2_t:.0f} tCO₂e/yr\n  Best fit ({scale}):\n"
        opts = plan.get("scope2", [])[:3]
        for i, opt in enumerate(opts):
            pfx  = "└─" if i == len(opts) - 1 else "├─"
            cost = f" — ~{lp.money(opt['annual_cost'])}/yr" if opt.get("annual_cost") else ""
            note = f", {opt['note']}"  if opt.get("note")         else ""
            qual = f" [{opt['quality']}]" if opt.get("quality")   else ""
            tree += f"  {pfx} {opt['option']}{qual}{cost}{note}\n"

    if s1_t > 0:
        tree += f"\nScope 1 target gap: {s1_t:.0f} tCO₂e/yr (remaining {lp.scope1_label})\n"
        opts = plan.get("scope1", [])
        for i, opt in enumerate(opts):
            pfx  = "└─" if i == len(opts) - 1 else "├─"
            cost = f" — {lp.money(opt['annual_cost'])}/yr" if opt.get("annual_cost") else ""
            note = f", {opt['note']}" if opt.get("note") else ""
            tree += f"  {pfx} {opt['option']}{cost}{note}\n"

    footer = (
        '<div style="font-size:11px;margin-top:9px;color:#8C6D1F;opacity:0.85">'
        'Under SBTi V2.0\'s best-efforts framework, a gap remains compliant when all available '
        'levers are deployed and barriers are reported transparently — see barriers &amp; levers below.'
        '</div>'
    )

    return (
        f'<div class="vrd-gap-close">'
        f'<b>Target gap: {roadmap.remaining_gap_pct:.1f}% ({total:.0f} tCO₂e/yr) — '
        f'implementation barriers and recommended actions</b>'
        f'<div class="gap-tree">{tree.rstrip()}</div>'
        f'{footer}'
        f'</div>'
    )


def _mac_chart(roadmap, budget_co2: float) -> go.Figure:
    cur = profile_for(roadmap.portfolio.locale).currency
    rows       = mac_curve_data(roadmap.all_ecms)
    ecm_lookup = {e.ecm.ecm_id: e for e in roadmap.all_ecms}

    xs, ys, ws, colors, custom = [], [], [], [], []
    for row in rows:
        ecm   = ecm_lookup.get(row["ecm_id"])
        scope = ecm.ecm.scope_impact.value if ecm and ecm.ecm.scope_impact else "Scope 2"
        xs.append(row["cumulative_co2"])
        ys.append(row["mac"])
        ws.append(max(row["co2_savings"] * 0.96, 0.1))
        colors.append(row["color"])
        custom.append([
            row["name"],
            f"Phase {row['phase']}",
            scope,
            row["co2_savings"],
            ecm.net_cost_after_incentives if ecm else 0,
            ecm.annual_cost_savings        if ecm else 0,
            ecm.simple_payback_years       if ecm else 0,
        ])

    # ── Y-axis clip: keep readable range, note outliers ──────────────
    # Use the 85th-percentile of positive MACs as ceiling (floor $300).
    pos_macs = sorted(y for y in ys if y > 0)
    if pos_macs:
        p85      = pos_macs[max(0, int(len(pos_macs) * 0.85) - 1)]
        y_ceil   = max(p85 * 1.25, 300.0)
    else:
        y_ceil   = 300.0
    neg_macs = [y for y in ys if y < 0]
    y_floor  = (min(neg_macs) * 1.35) if neg_macs else -50.0
    n_clipped = sum(1 for y in ys if y > y_ceil)

    fig = go.Figure()
    fig.add_trace(go.Bar(
        x=xs, y=ys, width=ws,
        marker_color=colors, marker_line_width=0,
        customdata=custom,
        hovertemplate=(
            "<b>%{customdata[0]}</b><br>"
            f"MAC: %{{y:+,.0f}} {cur}/tCO₂e<br>"
            "CO₂ abated: %{customdata[3]:.1f} tCO₂e/yr<br>"
            f"Net cost: {cur}%{{customdata[4]:,.0f}}<br>"
            f"Annual savings: {cur}%{{customdata[5]:,.0f}}<br>"
            "Payback: %{customdata[6]:.1f} yr<br>"
            "Scope: %{customdata[2]}<br>"
            "<i>%{customdata[1]}</i><extra></extra>"
        ),
    ))

    # Zero line
    fig.add_hline(y=0, line_color="#3D4B63", line_width=1)

    # Budget line
    if 0 < budget_co2 < float("inf"):
        fig.add_vline(
            x=budget_co2, line_dash="dot", line_color="#4F6D8F", line_width=1.5,
            annotation_text="Budget limit", annotation_font_color="#4F6D8F",
            annotation_font_size=10, annotation_position="top",
        )

    # Green shading below zero
    if xs:
        x_max = max(xs[i] + ws[i] / 2 for i in range(len(xs)))
        if y_floor < 0:
            fig.add_shape(
                type="rect", xref="x", yref="y",
                x0=0, x1=x_max, y0=y_floor, y1=0,
                fillcolor="rgba(42,127,111,0.08)", line_width=0, layer="below",
            )

    # Clip annotation
    if n_clipped:
        fig.add_annotation(
            xref="paper", yref="paper", x=0.99, y=0.99,
            text=f"⚠ {n_clipped} measure{'s' if n_clipped > 1 else ''} above "
                 f"{cur}{y_ceil:,.0f}/t clipped — hover bars for actual values",
            showarrow=False, align="right",
            font=dict(size=10, color="#8C6D1F"),
            bgcolor="#F6EDD3", bordercolor="#E6D29A", borderwidth=1,
        )

    fig.update_layout(
        height=280,
        margin=dict(l=55, r=15, t=30, b=50),
        paper_bgcolor="rgba(0,0,0,0)", plot_bgcolor="rgba(0,0,0,0)",
        showlegend=False, bargap=0,
        xaxis=dict(
            title=dict(text="Cumulative CO₂ abatement (tCO₂e/yr)", font_size=11, font_color="#5E6B7E"),
            gridcolor="#DDE2E7", gridwidth=0.5, zeroline=False,
        ),
        yaxis=dict(
            title=dict(text=f"MAC ({cur}/tCO₂e)", font_size=11, font_color="#5E6B7E"),
            gridcolor="#DDE2E7", gridwidth=0.5, zeroline=False,
            range=[y_floor, y_ceil],
        ),
    )
    return fig


def _glide_chart(roadmap) -> go.Figure:
    years  = sorted(roadmap.annual_emissions.keys())
    s1     = [roadmap.annual_scope1_emissions.get(y, 0) for y in years]
    s2     = [roadmap.annual_scope2_emissions.get(y, 0) for y in years]
    totals = [s1[i] + s2[i] for i in range(len(years))]
    target = roadmap.baseline_co2_tons * (1 - roadmap.portfolio.target_reduction_pct / 100)

    fig = go.Figure()
    fig.add_trace(go.Bar(
        x=years, y=s1, name="Scope 1 (gas)",
        marker_color="#D4A843",
        customdata=[[y, totals[i], s1[i], s2[i]] for i, y in enumerate(years)],
        hovertemplate=(
            "<b>%{customdata[0]}</b><br>"
            "Total: %{customdata[1]:,.0f} tCO₂e<br>"
            "<span style='color:#D4A843'>Scope 1: %{customdata[2]:,.0f} t</span><br>"
            "<span style='color:#4F6D8F'>Scope 2: %{customdata[3]:,.0f} t</span>"
            "<extra></extra>"
        ),
    ))
    fig.add_trace(go.Bar(
        x=years, y=s2, name="Scope 2 (electricity)",
        marker_color="#4F6D8F",
        customdata=[[y, totals[i], s1[i], s2[i]] for i, y in enumerate(years)],
        hovertemplate=(
            "<b>%{customdata[0]}</b><br>"
            "Total: %{customdata[1]:,.0f} tCO₂e<br>"
            "<span style='color:#D4A843'>Scope 1: %{customdata[2]:,.0f} t</span><br>"
            "<span style='color:#4F6D8F'>Scope 2: %{customdata[3]:,.0f} t</span>"
            "<extra></extra>"
        ),
    ))

    # Target line
    fig.add_hline(
        y=target, line_dash="dash", line_color="#A8503F", line_width=1.5,
        annotation_text=f"{roadmap.portfolio.target_reduction_pct:.0f}% target: {target:,.0f} t",
        annotation_position="top left",
        annotation_font_size=10, annotation_font_color="#A8503F",
    )

    # Step-down labels at phase transitions and end
    prev = None
    for i, yr in enumerate(years):
        if prev is None or totals[i] != prev or i == len(years) - 1:
            fig.add_annotation(
                x=yr, y=totals[i],
                text=f"{totals[i]:,.0f}",
                showarrow=False, yshift=12,
                font=dict(size=9, color="#3D4B63"),
            )
        prev = totals[i]

    fig.update_layout(
        barmode="stack",
        height=280,
        margin=dict(l=55, r=15, t=15, b=45),
        paper_bgcolor="rgba(0,0,0,0)", plot_bgcolor="rgba(0,0,0,0)",
        legend=dict(
            orientation="h", yanchor="top", y=1.14, xanchor="right", x=1,
            font_size=11,
        ),
        xaxis=dict(
            tickvals=years, ticktext=[str(y) for y in years],
            tickangle=-30, tickfont_size=10,
            gridcolor="#DDE2E7", zeroline=False,
        ),
        yaxis=dict(
            title=dict(text="tCO₂e/yr", font_size=11, font_color="#5E6B7E"),
            gridcolor="#DDE2E7", zeroline=False,
        ),
        bargap=0.15,
    )
    return fig


def _generate_exec_memo(roadmap, output_path: str) -> str:
    """2-page A4 executive memo PDF via matplotlib."""
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    from matplotlib.backends.backend_pdf import PdfPages
    from matplotlib.patches import Rectangle
    from datetime import date as _date

    W, H    = 8.27, 11.69          # A4 inches
    MARGIN  = 0.55
    COL_W   = (W - 2 * MARGIN - 0.15) / 2
    from src.output import palette as P
    _NAVY   = P.NAVY
    _BLUE   = P.SLATE        # Scope 2 / secondary data
    _GREEN  = P.TEAL         # "good" states
    _AMBER  = P.AMBER_DARK   # amber as readable text
    _GREY   = P.MUTED
    _LGREY  = P.BLUE_GRAY    # cards, table rows
    _BORDER = P.LINE
    _ACCENT = P.TEAL
    PH_COL  = dict(P.PHASE)

    def _page():
        fig = plt.figure(figsize=(W, H), facecolor=P.WARM_BG)
        ax  = fig.add_axes([0, 0, 1, 1])
        ax.set_xlim(0, W); ax.set_ylim(0, H)
        ax.set_axis_off()
        return fig, ax

    def _rect(ax, x, y, w, h, color, zorder=1, alpha=1.0):
        ax.add_patch(Rectangle((x, y), w, h, color=color, zorder=zorder, alpha=alpha))

    def _txt(ax, x, y, s, size=9, color=_NAVY, weight="normal",
             ha="left", va="center", style="normal", zorder=2):
        ax.text(x, y, s, fontsize=size, color=color, fontweight=weight,
                ha=ha, va=va, fontstyle=style, zorder=zorder,
                transform=ax.transData)

    def _hline(ax, y, alpha=0.6):
        ax.axhline(y=y, xmin=MARGIN/W, xmax=1 - MARGIN/W,
                   color=_BORDER, linewidth=0.6, alpha=alpha)

    def _wrap(text, chars=95):
        words, lines, cur = text.split(), [], ""
        for w in words:
            if len(cur) + len(w) + 1 > chars:
                lines.append(cur); cur = w
            else:
                cur += (" " if cur else "") + w
        if cur: lines.append(cur)
        return lines

    rm   = roadmap
    port = rm.portfolio
    lp   = profile_for(port.locale)
    _m   = lp.money
    de   = lp.is_de
    # German portfolios get a one-row-per-building regulatory overview instead of
    # per-building detail (that lives in the workbook).
    _PF_FIRST, _PF_NEXT = 16, 26
    _n_b = len(port.buildings)
    _pf_pages = 1 if _n_b <= _PF_FIRST else 1 + -(-(_n_b - _PF_FIRST) // _PF_NEXT)
    n_pages = (2 + (_pf_pages if _n_b > 1 else 1)) if de else 2

    with PdfPages(output_path) as pdf:
        # ═══════════════════════════════════════════════════════
        # PAGE 1
        # ═══════════════════════════════════════════════════════
        fig, ax = _page()

        # ── Header band ───────────────────────────────────────
        _rect(ax, 0, H - 1.05, W, 1.05, _NAVY)
        _rect(ax, 0, H - 1.09, W, 0.04, _ACCENT)
        _txt(ax, MARGIN, H - 0.42, "VERIDIS — DECARBONIZATION ROADMAP",
             size=10, color="white", weight="bold")
        _txt(ax, W - MARGIN, H - 0.42, _date.today().strftime("%B %d, %Y"),
             size=9, color="white", ha="right")
        _txt(ax, MARGIN, H - 0.78, "Executive Memo  ·  Confidential",
             size=8, color=(1, 1, 1, 0.6))

        # ── Client + subtitle ─────────────────────────────────
        y = H - 1.42
        _txt(ax, MARGIN, y, port.client_name,
             size=17, weight="bold")
        _txt(ax, MARGIN, y - 0.38,
             f"Scope 1 + 2 Decarbonization Roadmap  ·  "
             f"{port.base_year} baseline → {port.target_year} target  ·  "
             f"{len(port.buildings)} building(s)",
             size=9, color=_GREY)

        # ── KPI grid (3 cols × 2 rows) ────────────────────────
        y_kpi = H - 2.55
        s2_pct = rm.baseline_scope2_tons / max(rm.baseline_co2_tons, 1) * 100
        s1_pct = rm.baseline_scope1_tons / max(rm.baseline_co2_tons, 1) * 100

        kpis = [
            (f"{rm.baseline_co2_tons:,.0f} tCO₂e/yr", "Baseline emissions (Scope 1+2)", _NAVY),
            (f"{rm.total_co2_reduction_pct:.1f}%",     "Achieved reduction",             _GREEN),
            (_m(rm.total_net_cost),                     "Total investment (net)",          _NAVY),
            (f"{rm.baseline_scope2_tons:,.0f} t ({s2_pct:.0f}%)", f"Scope 2 ({lp.scope2_label})", _BLUE),
            (f"{rm.baseline_scope1_tons:,.0f} t ({s1_pct:.0f}%)", f"Scope 1 ({lp.scope1_label})", _AMBER),
            (f"{_m(rm.total_annual_savings)}/yr",       "Annual energy cost savings",      _GREEN),
        ]
        card_w = (W - 2 * MARGIN - 0.2) / 3
        card_h = 0.82
        gap    = 0.10

        for i, (val, label, color) in enumerate(kpis):
            col = i % 3; row = i // 3
            cx  = MARGIN + col * (card_w + gap)
            cy  = y_kpi - row * (card_h + gap) - card_h
            _rect(ax, cx, cy, card_w, card_h, _LGREY)
            _txt(ax, cx + 0.12, cy + card_h - 0.2, val,
                 size=12, color=color, weight="bold", va="top")
            _txt(ax, cx + 0.12, cy + 0.18, label,
                 size=7.5, color=_GREY, va="bottom")

        # ── Phase table ───────────────────────────────────────
        y_tbl = y_kpi - 2 * (card_h + gap) - 0.30
        _txt(ax, MARGIN, y_tbl + 0.18, "PHASE SUMMARY",
             size=8, color=_ACCENT, weight="bold")

        # Table header
        col_xs  = [MARGIN, MARGIN+2.05, MARGIN+2.85, MARGIN+3.45, MARGIN+4.75, MARGIN+6.10]
        headers = ["Phase", "Years", "ECMs", "Net cost", "CO₂ reduction (t)", "Payback"]
        y_hdr   = y_tbl - 0.05
        _rect(ax, MARGIN - 0.05, y_hdr - 0.28, W - 2*MARGIN + 0.10, 0.33, _LGREY)
        _rect(ax, MARGIN - 0.05, y_hdr - 0.30, W - 2*MARGIN + 0.10, 0.025, _ACCENT, zorder=2)
        for cx, hdr in zip(col_xs, headers):
            _txt(ax, cx, y_hdr - 0.12, hdr, size=7.5, color=_NAVY, weight="bold")

        row_h = 0.36
        for i, ph in enumerate(rm.phases):
            yr   = y_hdr - 0.28 - (i + 1) * row_h
            bg   = P.RAISED if i % 2 == 0 else _LGREY
            _rect(ax, MARGIN - 0.05, yr, W - 2*MARGIN + 0.10, row_h, bg)
            dot_c = PH_COL.get(ph.phase_number, P.FAINT)
            _rect(ax, col_xs[0], yr + 0.13, 0.07, 0.10, dot_c, zorder=2)
            pb_s = f"{ph.phase_simple_payback:.1f} yr" if ph.phase_simple_payback < 50 else ">50 yr"
            vals = [f"  {ph.phase_name}",
                    f"{ph.start_year}–{ph.end_year}",
                    str(len(ph.ecms)),
                    _m(ph.total_net_cost),
                    f"{ph.total_co2_reduction_tons:,.0f}",
                    pb_s]
            for cx, v, j in zip(col_xs, vals, range(6)):
                _txt(ax, cx + (0.10 if j == 0 else 0), yr + 0.17, v,
                     size=8, color=_NAVY if j < 2 else _GREY)

        # Totals row
        y_tot = y_hdr - 0.28 - (len(rm.phases) + 1) * row_h
        _rect(ax, MARGIN - 0.05, y_tot, W - 2*MARGIN + 0.10, row_h, _BORDER)
        tot_vals = ["TOTAL", "", str(len(rm.all_ecms)),
                    _m(rm.total_net_cost),
                    f"{rm.total_co2_reduction_tons:,.0f}  ({rm.total_co2_reduction_pct:.0f}%)", ""]
        for cx, v in zip(col_xs, tot_vals):
            _txt(ax, cx, y_tot + 0.17, v, size=8, color=_NAVY, weight="bold")

        # ── Footer ────────────────────────────────────────────
        _hline(ax, 0.38)
        _txt(ax, W/2, 0.22,
             ("Generated by Veridis Platform  ·  German ECM database v1.0  ·  "
              "UBA emission factors  ·  DIN V 18599 / GEG 2024")
             if de else
             ("Generated by Veridis Platform  ·  ECM database v1.0  ·  "
              "EPA eGRID 2022 emission factors  ·  CBECS 2018 benchmarks"),
             size=6.5, color=_GREY, ha="center")
        _txt(ax, W - MARGIN, 0.22, f"1 / {n_pages}", size=6.5, color=_GREY, ha="right")

        pdf.savefig(fig, dpi=150, bbox_inches="tight")
        plt.close(fig)

        # ═══════════════════════════════════════════════════════
        # PAGE 2
        # ═══════════════════════════════════════════════════════
        fig, ax = _page()

        # ── Continuation header ───────────────────────────────
        _rect(ax, 0, H - 0.65, W, 0.65, _NAVY); _rect(ax, 0, H - 0.69, W, 0.04, _ACCENT)
        _txt(ax, MARGIN, H - 0.33, f"{port.client_name} — Decarbonization Roadmap",
             size=9, color="white", weight="bold")
        _txt(ax, W - MARGIN, H - 0.33, "Executive Memo (continued)",
             size=9, color="white", ha="right")

        y = H - 1.05

        # ── Gap / target section ──────────────────────────────
        _st = rm.scope_targets
        _scope_txt = "  ".join(
            f"{lbl}: {t['achieved_pct']:.1f}% achieved vs -{t['target_pct']:.0f}% target "
            f"({'met' if t['gap_tons'] <= 0 else 'gap ' + format(t['gap_tons'], ',.0f') + ' t'})."
            for lbl, t in (("Scope 1", _st.get("scope1")), ("Scope 2", _st.get("scope2"))) if t
        )
        if rm.remaining_gap_tons <= 0:
            hdr_text  = "TARGET ACHIEVED  —  SCOPE 1 AND SCOPE 2"
            hdr_color = _GREEN
            body = (
                f"{_scope_txt}  Both separate SBTi V2.0 targets are met through physical "
                "building measures alone, without reliance on offsets or RE procurement."
            )
        else:
            hdr_text  = (f"TARGET GAP: {rm.remaining_gap_pct:.1f}% ({rm.remaining_gap_tons:.0f} tCO₂e/yr)"
                         "  —  BARRIERS & RECOMMENDED ACTIONS")
            hdr_color = _AMBER
            s2_g, s1_g = rm.remaining_scope2_tons, rm.remaining_scope1_tons
            if de:
                scale_s2 = ("green tariff with HKN / more on-site PV" if s2_g < 500
                            else "aggregated corporate PPA" if s2_g < 5_000 else "long-term PPA")
                s1_route = "heat pump or district heating per the Wärmeplan, or biomethane"
            else:
                scale_s2 = ("community solar/green tariff" if s2_g < 500
                            else "aggregated PPA" if s2_g < 5_000 else "VPPA/physical PPA")
                s1_route = "electrification or RNG"
            actions = []
            if s2_g > 0:
                actions.append(f"Scope 2 gap ({s2_g:.0f} t): close via {scale_s2}.")
            if s1_g > 0:
                actions.append(f"Scope 1 gap ({s1_g:.0f} t): close via {s1_route}.")
            body = (
                f"{_scope_txt}  {'  '.join(actions)}  "
                "Under SBTi V2.0's best-efforts framework, a gap remains compliant when all "
                "available levers are deployed and barriers are reported transparently "
                "(see barriers & levers in the Excel workbook)."
            )

        if rm.remaining_gap_tons > 0:
            _rect(ax, MARGIN - 0.14, y - 0.12, 0.05, 0.24, P.AMBER, zorder=2)
        _txt(ax, MARGIN, y, hdr_text, size=9, color=hdr_color, weight="bold")
        y -= 0.28
        for line in _wrap(body):
            _txt(ax, MARGIN, y, line, size=8.5, color=_GREY); y -= 0.24
        y -= 0.15
        _hline(ax, y); y -= 0.35

        # ── SBTi comparison (2-column) ────────────────────────
        _txt(ax, MARGIN, y, "SBTI FRAMEWORK ALIGNMENT",
             size=8, color=_ACCENT, weight="bold")
        y -= 0.38
        cmp = rm.sbti_target_comparison
        if cmp:
            v1, v2 = cmp.get("v1", {}), cmp.get("v2", {})
            bw = COL_W
            bh = 0.68
            # V1.3.1 box
            _rect(ax, MARGIN, y - bh, bw, bh, _LGREY)
            _txt(ax, MARGIN + 0.12, y - 0.14,
                 "V1.3.1  —  valid until Jan 31, 2028",
                 size=8, color=_NAVY, weight="bold")
            _txt(ax, MARGIN + 0.12, y - 0.37,
                 f"Required: {v1.get('total_required_pct', 42):.0f}% combined Scope 1+2",
                 size=8, color=_GREY)
            _txt(ax, MARGIN + 0.12, y - 0.56,
                 "Anchored to 2020–2030 global pathway",
                 size=7.5, color=_GREY)
            # V2.0 box
            x2 = MARGIN + bw + 0.15
            _rect(ax, x2, y - bh, bw, bh, P.TEAL_SOFT)
            _txt(ax, x2 + 0.12, y - 0.14,
                 "V2.0  —  mandatory from Feb 1, 2028",
                 size=8, color=P.TEAL_DARK, weight="bold")
            _txt(ax, x2 + 0.12, y - 0.37,
                 f"Required: {v2.get('total_required_pct', 0):.0f}% — separate Scope 1 AND Scope 2",
                 size=8, color=P.TEAL_DARK)
            _txt(ax, x2 + 0.12, y - 0.56,
                 f"4.2%/yr × {port.target_year - port.base_year} yrs from {port.base_year} baseline",
                 size=7.5, color=P.TEAL_DARK)
            y -= bh + 0.25
        _hline(ax, y); y -= 0.35

        # ── Category + neutralization (SBTi V2.0) ─────────────
        _txt(ax, MARGIN, y, f"SBTI V2.0 — {port.sbti_category.value.upper()}",
             size=8, color=_ACCENT, weight="bold")
        y -= 0.30
        cat_txt = sbti_required_targets(port.sbti_category) + "."
        ns = rm.neutralization_schedule
        if ns:
            cat_txt += (
                f"  Neutralization: {ns['target_2035_tons']:,.0f} tCO₂e by 2035 (1% of "
                f"{ns['footprint_tons']:,.0f} t), ~{ns['target_2040_tons']:,.0f} t by 2040, "
                f"100% by {ns['net_zero_year']}. Use high-quality carbon removals, "
                "not avoidance credits."
            )
        for line in _wrap(cat_txt):
            _txt(ax, MARGIN, y, line, size=8.5, color=_GREY); y -= 0.24
        y -= 0.15
        _hline(ax, y); y -= 0.35

        # ── Transition plan statement ─────────────────────────
        _txt(ax, MARGIN, y, "TRANSITION PLAN STATEMENT",
             size=8, color=_ACCENT, weight="bold")
        y -= 0.30
        stmt = (
            "This roadmap serves as the Scope 1 and Scope 2 building emissions component of "
            f"{port.client_name}'s SBTi V2.0 transition plan. It should be integrated with your "
            "broader corporate transition plan covering Scope 3 and other emission sources."
        )
        for line in _wrap(stmt):
            _txt(ax, MARGIN, y, line, size=8.5, color=_NAVY, style="italic"); y -= 0.24
        y -= 0.15
        _hline(ax, y); y -= 0.35

        # ── Key assumptions ───────────────────────────────────
        _txt(ax, MARGIN, y, "KEY ASSUMPTIONS",
             size=8, color=_ACCENT, weight="bold")
        y -= 0.30
        assume = [
            ("Energy balance",       "DIN V 18599; EPC classes A+–H; GEG Anlage 4 factors"),
            ("Emission factors",     "UBA: grid 0.380, gas 0.201, oil 0.266 kg CO₂/kWh"),
            ("CO₂ price",            f"€55/t 2026, +€{port.co2_price_escalation_eur:.0f}/t per year"),
            ("Funding",              "BEG EM (BAFA/KfW) deducted; iSFP +5% where eligible"),
            ("Discount rate",        f"{port.discount_rate*100:.0f}%"),
            ("Analysis horizon",     "Useful life per measure (VDI 2067-based)"),
            ("Automation",           "EN 15232 classes; audit per DIN EN 16247-1"),
            ("Interaction effects",  "Sequential, in implementation order; controls overlap cap"),
        ] if de else [
            ("Analysis framework",   "ASHRAE 90.1-2022 / CBECS 2018 benchmark"),
            ("Electricity factors",  "EPA eGRID 2022 subregion emission factors"),
            ("Gas factor",           "0.00531 tCO₂e/therm (EPA AP-42)"),
            ("ECM cost basis",       "RSMeans 2024 regional cost factors"),
            ("Discount rate",        f"{port.discount_rate*100:.0f}%"),
            ("Analysis horizon",     "15 years NPV; useful life per ECM for IRR"),
            ("IRA tax credits",      "30% ITC — solar PV, ASHP, GSHP, HPWH"),
            ("Interaction effects",  "Compound reduction on shared end-uses; exclusive-group logic"),
        ]
        col_break = 4
        for i, (k, v) in enumerate(assume):
            c = i // col_break; r = i % col_break
            xa = MARGIN + c * (COL_W + 0.15)
            ya = y - r * 0.28
            _txt(ax, xa, ya, f"• {k}:", size=7.5, color=_NAVY, weight="bold")
            _txt(ax, xa, ya - 0.16, f"  {v}", size=7.5, color=_GREY)

        # ── Footer ────────────────────────────────────────────
        _hline(ax, 0.38)
        _txt(ax, W/2, 0.22,
             "Generated by Veridis Platform  ·  Confidential — prepared for client use only",
             size=6.5, color=_GREY, ha="center")
        _txt(ax, W - MARGIN, 0.22, f"2 / {n_pages}", size=6.5, color=_GREY, ha="right")

        pdf.savefig(fig, dpi=150, bbox_inches="tight")
        plt.close(fig)

        # ═══════════════════════════════════════════════════════
        # PAGE 3 (EU-Germany) — GEG, BEG, EPBD MEPS
        # ═══════════════════════════════════════════════════════
        if de and _n_b == 1:
            fig, ax = _page()
            _rect(ax, 0, H - 0.65, W, 0.65, _NAVY); _rect(ax, 0, H - 0.69, W, 0.04, _ACCENT)
            _txt(ax, MARGIN, H - 0.33, f"{port.client_name} — Regulatory position (Germany)",
                 size=9, color="white", weight="bold")
            _txt(ax, W - MARGIN, H - 0.33, "Executive Memo (continued)",
                 size=9, color="white", ha="right")
            y = H - 1.05
            ld = rm.locale_details
            for bd in ld.get("buildings", []):
                wp = bd["waermeplan"]
                gen = next((e for e in rm.all_ecms if e.ecm.ecm_id == bd["heat_generator"]), None)

                _txt(ax, MARGIN, y, f"GEG — BUILDING ENERGY ACT  ·  {bd['building'].upper()}",
                     size=8, color=_ACCENT, weight="bold"); y -= 0.30
                for step in bd["geg71_path"]:
                    line = f"{step['year'] or '—'}  ·  {step['ref']}:  {step['text']}"
                    for k, ln in enumerate(_wrap(line, 100)):
                        _txt(ax, MARGIN + (0.15 if k else 0), y, ln, size=8, color=_NAVY); y -= 0.21
                    y -= 0.05
                wp_line = (f"Wärmeplan: {wp.municipality or 'municipality not in bundled table'} — "
                           f"publication/designation {wp.plan_status}. "
                           f"Pathway used: {bd.get('pathway', '')}")
                for ln in _wrap(wp_line, 100):
                    _txt(ax, MARGIN, y, ln, size=8, color=_GREY); y -= 0.21
                y -= 0.12; _hline(ax, y); y -= 0.32

                _txt(ax, MARGIN, y, "BEG — FEDERAL FUNDING FOR EFFICIENT BUILDINGS",
                     size=8, color=_ACCENT, weight="bold"); y -= 0.30
                funded = sorted((e for e in rm.all_ecms if getattr(e, "beg_subsidy_eur", 0) > 0),
                                key=lambda e: -e.beg_subsidy_eur)
                beg_txt = (f"{_m(bd['beg_total_eur'])} in BEG EM subsidies across {len(funded)} "
                           f"measures" + (f", plus {_m(bd['isfp_total_eur'])} iSFP bonus" if bd['isfp_total_eur'] else "")
                           + ". Largest: " + ", ".join(
                               f"{e.ecm.ecm_id[7:]} {e.ecm.name} {_m(e.beg_subsidy_eur)} ({e.beg_rate_pct:.0f}%)"
                               for e in funded[:3])
                           + ". Apply before signing contracts; a BAFA-listed Energieeffizienz-Experte "
                             "must supervise.")
                if gen is not None:
                    beg_txt += (f" Heating measure {gen.ecm.ecm_id[7:]} ({gen.implementation_year}): "
                                f"{_m(gen.installed_cost)} gross, {_m(gen.net_cost_after_incentives)} net.")
                for ln in _wrap(beg_txt, 100):
                    _txt(ax, MARGIN, y, ln, size=8, color=_NAVY); y -= 0.21
                y -= 0.12; _hline(ax, y); y -= 0.32

                _txt(ax, MARGIN, y, "EPBD — MINIMUM ENERGY PERFORMANCE STANDARDS (MEPS)",
                     size=8, color=_ACCENT, weight="bold"); y -= 0.30
                epbd = (f"EPC class {bd['epc_before']} today ({bd['primary_eui_before']:,.0f} kWh/m² "
                        f"primary). After the roadmap: {bd['epc_after']} with on-site PV credit "
                        f"({bd['primary_eui_after']:,.0f} kWh/m²) and {bd['epc_after_no_pv']} without "
                        f"PV credit ({bd['primary_eui_after_no_pv']:,.0f} kWh/m²) — the value "
                        "without PV credit reflects envelope and systems alone and is the one to "
                        "use for financing and due diligence. "
                        f"{bd['meps']} MEPS: worst-performing 16% of non-residential buildings by "
                        "2030, 26% by 2033; zero-emission standard for new buildings from 2030."
                        + (" EPC classes are for benchmarking only — German non-residential "
                           "Energieausweise do not use letter classes."
                           if bd["epc_benchmark_only"] else ""))
                for ln in _wrap(epbd, 100):
                    _txt(ax, MARGIN, y, ln, size=8, color=_NAVY); y -= 0.21
                y -= 0.12; _hline(ax, y); y -= 0.32

            _txt(ax, MARGIN, y, "ENERGY AUDIT OBLIGATION", size=8, color=_ACCENT, weight="bold")
            y -= 0.30
            for ln in _wrap("This roadmap is structured to satisfy DIN EN 16247-1 for the "
                            "Energieauditpflicht (EU EED Art. 8). Values flagged as assumptions in "
                            "the workbook's Methodology tab should be confirmed by a BAFA-listed "
                            "Energieeffizienz-Experte before funding applications.", 100):
                _txt(ax, MARGIN, y, ln, size=8, color=_NAVY); y -= 0.21

            _hline(ax, 0.38)
            _txt(ax, W/2, 0.22,
                 "Generated by Veridis Platform  ·  Confidential — prepared for client use only",
                 size=6.5, color=_GREY, ha="center")
            _txt(ax, W - MARGIN, 0.22, f"3 / {n_pages}", size=6.5, color=_GREY, ha="right")
            pdf.savefig(fig, dpi=150, bbox_inches="tight")
            plt.close(fig)

        elif de:
            ld   = rm.locale_details
            bds  = ld.get("buildings", [])
            gens = {(e.building.name, e.ecm.ecm_id): e for e in rm.all_ecms}
            in_force = sum(1 for d in bds if d["waermeplan"].geg71_in_effect)
            replace_now = [d["building"] for d in bds
                           if any("Replace now" in s_["text"] for s_ in d["geg71_path"])]
            meps_n = sum(1 for d in bds if d["epc_before"] in ("F", "G", "H"))
            _SHORT_GEN = {"H05": "H₂-ready boiler", "H06": "Heat pump", "H07": "Hybrid HP",
                          "H08": "District heating"}
            cols = [MARGIN, MARGIN + 2.15, MARGIN + 2.60, MARGIN + 3.80, MARGIN + 5.55, MARGIN + 6.45]
            heads = ["Building", "Zone", "EPC (PV/no PV)", "Heating measure", "GEG §71", "BEG"]

            def _page_header(fig_ax, cont: bool):
                _rect(fig_ax, 0, H - 0.65, W, 0.65, _NAVY); _rect(fig_ax, 0, H - 0.69, W, 0.04, _ACCENT)
                _txt(fig_ax, MARGIN, H - 0.33,
                     f"{port.client_name} — Regulatory position (Germany)"
                     + ("  ·  continued" if cont else ""), size=9, color="white", weight="bold")
                _txt(fig_ax, W - MARGIN, H - 0.33, "Executive Memo (continued)",
                     size=9, color="white", ha="right")

            def _table_header(fig_ax, yy):
                _rect(fig_ax, MARGIN - 0.05, yy - 0.28, W - 2*MARGIN + 0.10, 0.33, _LGREY)
                _rect(fig_ax, MARGIN - 0.05, yy - 0.30, W - 2*MARGIN + 0.10, 0.025, _ACCENT, zorder=2)
                for cx, hd in zip(cols, heads):
                    _txt(fig_ax, cx, yy - 0.12, hd, size=7.5, color=_NAVY, weight="bold")
                return yy - 0.30

            def _footer(fig_ax, page_no):
                _hline(fig_ax, 0.38)
                _txt(fig_ax, W/2, 0.22,
                     "Generated by Veridis Platform  ·  Confidential — prepared for client use only",
                     size=6.5, color=_GREY, ha="center")
                _txt(fig_ax, W - MARGIN, 0.22, f"{page_no} / {n_pages}", size=6.5, color=_GREY, ha="right")

            chunks = [bds[:_PF_FIRST]] + [bds[i:i + _PF_NEXT]
                                          for i in range(_PF_FIRST, len(bds), _PF_NEXT)]
            for pi, chunk in enumerate(chunks):
                fig, ax = _page()
                _page_header(ax, pi > 0)
                y = H - 1.05
                if pi == 0:
                    summary = [
                        ("GEG — BUILDING ENERGY ACT",
                         f"GEG §71 (≥65% renewable heat) already applies to new heating systems at "
                         f"{in_force} of {len(bds)} buildings. "
                         + (f"Boilers past the 30-year limit (GEG §72) — replace now: "
                            f"{', '.join(replace_now)}. " if replace_now else "")
                         + "Each building's heating measure follows its municipal Wärmeplan."),
                        ("BEG — FEDERAL FUNDING",
                         f"{_m(ld.get('beg_total_eur', 0))} in BEG EM subsidies across the portfolio"
                         + (f", plus {_m(ld.get('isfp_total_eur', 0))} iSFP bonus"
                            if ld.get("isfp_total_eur") else "")
                         + ". Apply before signing contracts; a BAFA-listed Energieeffizienz-Experte "
                           "must supervise."),
                        ("EPBD — MEPS",
                         f"{meps_n} of {len(bds)} buildings are likely in a MEPS band (EPC F–H): "
                         "worst-performing 16% of non-residential stock by 2030, 26% by 2033. EPC "
                         "classes on non-residential buildings are for benchmarking only. After-"
                         "measures classes are shown with / without on-site PV credit; use the "
                         "value without PV credit for financing and due diligence."),
                    ]
                    for label, body in summary:
                        _txt(ax, MARGIN, y, label, size=8, color=_ACCENT, weight="bold"); y -= 0.28
                        for ln in _wrap(body, 100):
                            _txt(ax, MARGIN, y, ln, size=8, color=_NAVY); y -= 0.21
                        y -= 0.18
                    y -= 0.10
                y = _table_header(ax, y)
                for ri, d in enumerate(chunk):
                    yr = y - (ri + 1) * 0.30
                    _rect(ax, MARGIN - 0.05, yr, W - 2*MARGIN + 0.10, 0.30,
                          P.RAISED if ri % 2 == 0 else _LGREY)
                    g = gens.get((d["building"], d["heat_generator"]))
                    wp = d["waermeplan"]
                    vals = [
                        d["building"][:28],
                        str(next(n.din_zone for n, b in zip(rm.normalized_buildings, port.buildings)
                                 if b.name == d["building"])),
                        f"{d['epc_before']} → {d['epc_after']} / {d['epc_after_no_pv']}",
                        (f"{g.ecm.ecm_id[7:]} {_SHORT_GEN.get(g.ecm.ecm_id[7:], g.ecm.name)} "
                         f"({g.implementation_year})"
                         if g else "— (already compliant)" if d["heat_generator"] is None
                         and d["geg71_path"] and "already meets" in " ".join(
                             s_["text"] for s_ in d["geg71_path"]) else "—"),
                        ("in force" if wp.geg71_in_effect else
                         f"from {wp.geg71_effective:%m/%Y}" if wp.geg71_effective else "check size"),
                        _m(d["beg_total_eur"]),
                    ]
                    for cx, v in zip(cols, vals):
                        _txt(ax, cx, yr + 0.15, v, size=7.5, color=_NAVY)
                y_end = y - (len(chunk) + 1) * 0.30
                if pi == len(chunks) - 1:
                    y_end -= 0.25
                    _txt(ax, MARGIN, y_end, "ENERGY AUDIT OBLIGATION", size=8, color=_ACCENT,
                         weight="bold")
                    y_end -= 0.28
                    for ln in _wrap("This roadmap is structured to satisfy DIN EN 16247-1 for the "
                                    "Energieauditpflicht (EU EED Art. 8). Per-building GEG §71 paths, "
                                    "BEG amounts and sequencing notes are in the Excel workbook.", 100):
                        _txt(ax, MARGIN, y_end, ln, size=8, color=_NAVY); y_end -= 0.21
                _footer(ax, 3 + pi)
                pdf.savefig(fig, dpi=150, bbox_inches="tight")
                plt.close(fig)

    return output_path


def _card_header(title: str, subtitle: str) -> None:
    st.markdown(
        f'<div class="vrd-card">'
        f'<div class="vrd-card-t">{title}</div>'
        f'<div class="vrd-card-sub">{subtitle}</div>'
        f'</div>',
        unsafe_allow_html=True,
    )


def _guide(title: str, body: str) -> None:
    st.markdown(
        f'<div class="vrd-guide">'
        f'<div class="vrd-guide-t">{title}</div>'
        f'<div class="vrd-guide-body">{body}</div>'
        f'</div>',
        unsafe_allow_html=True,
    )


# ─────────────────────────────────────────────────────────────────────
# Page config + CSS
# ─────────────────────────────────────────────────────────────────────

st.set_page_config(
    page_title="Veridis — Decarbonization Roadmap",
    page_icon="🌱",
    layout="centered",
    initial_sidebar_state="collapsed",
)
st.markdown(_CSS, unsafe_allow_html=True)


# ─────────────────────────────────────────────────────────────────────
# Session state defaults
# ─────────────────────────────────────────────────────────────────────

_DEFAULTS: dict = {
    # Navigation
    "step":             0,
    "locale":           Locale.US.value,
    "show_help":        False,
    "roadmap":          None,
    "csv_buildings":    None,
    "_last_zip":        "",
    # Step 1 — building identity (matches widget keys + defaults)
    "bld_name":         "HQ Office",
    "bld_type_display": "Office",
    "bld_state":        "Pennsylvania",
    "bld_city":         "Philadelphia",
    "bld_zip":          "19103",
    "bld_cz_display":   "4A — Mixed, humid",
    "bld_area":         150_000,
    "bld_year":         1985,
    # Step 1 — energy data
    "bld_elec_kwh":     2_400_000,
    "bld_gas_therms":   45_000,
    "bld_elec_rate":    0.12,
    "bld_gas_rate":     1.15,
    "bld_peak_kw":      650,
    "bld_demand_chg":   18.0,
    # Step 1 — equipment
    "bld_hvac_type":    "Chiller + boiler",
    "bld_hvac_age":     22,
    "bld_lighting":     "Mixed (some LED, some fluorescent)",
    "bld_bas":          "Basic BAS (scheduling only)",
    # Step 2 — targets & budget
    "tgt_pct":          50,
    "tgt_base":         2024,
    "tgt_year":         2035,
    "tgt_budget":       "Moderate investment ($200K–$1M)",
    "tgt_re":           "Yes — solar PV, battery storage, and RE procurement",
    "tgt_elec":         "Yes — heat pumps (ASHP, GSHP, HPWH)",
    "tgt_discount":     6.0,
    "sbti_cat":         "Category A",
    "sbti_nz":          2050,
    "sbti_s3":          0,
}
_DEFAULTS.update(DE_DEFAULTS)
for _k, _v in _DEFAULTS.items():
    if _k not in st.session_state:
        st.session_state[_k] = _v
    else:
        # Re-assigning keeps a widget's value after the step that renders it is left;
        # otherwise Streamlit drops it and the analysis silently uses the defaults.
        st.session_state[_k] = st.session_state[_k]

S = st.session_state   # convenient alias


# ─────────────────────────────────────────────────────────────────────
# Top bar
# ─────────────────────────────────────────────────────────────────────

_tb_left, _tb_right = st.columns([7, 1])
with _tb_left:
    st.markdown(
        '<div class="vrd-topbar">'
        '<div class="vrd-brand">🌱 Veridis — Decarbonization roadmap</div>'
        '</div>',
        unsafe_allow_html=True,
    )
with _tb_right:
    st.markdown("<div style='height:10px'></div>", unsafe_allow_html=True)
    if st.button("? Help", key="btn_help", width="stretch"):
        S.show_help = not S.show_help

if S.show_help:
    _guide(
        "How the decarbonization roadmap agent works",
        "This tool analyzes your building or portfolio's energy profile, identifies applicable "
        "energy conservation measures (ECMs) from a database of 250+, calculates cost and "
        "savings for each, and produces a phased implementation roadmap.<br><br>"
        "<b>Step 1 — Building data:</b> Enter building details and energy data. Zip code "
        "auto-detects your climate zone. Upload a CSV for multiple buildings — each gets "
        "its own zone.<br>"
        "<b>Step 2 — Target &amp; budget:</b> Set your reduction goal and investment appetite. "
        "The full roadmap is always shown — your budget appears as a funding line on the "
        "MAC curve, not a filter.<br>"
        "<b>Step 3 — Baseline:</b> Review your energy baseline and peer benchmarking. See "
        "Scope 1 vs Scope 2 breakdown and end-use distribution.<br>"
        "<b>Step 4 — Roadmap:</b> Expandable phase cards with scope tags on every measure, "
        "MAC curve, and stacked Scope 1+2 emissions glide path with hover tooltips.<br>"
        "<b>Step 5 — Deliverables:</b> Download the Excel workbook, MAC curve, glide path, "
        "and executive memo.",
    )


# ─────────────────────────────────────────────────────────────────────
# Step bar
# ─────────────────────────────────────────────────────────────────────

_STEPS = [
    "1. Building data",
    "2. Target & budget",
    "3. Baseline",
    "4. Roadmap",
    "5. Deliverables",
]
_step = S.step
_bar  = '<div class="vrd-steps">'
for _i, _label in enumerate(_STEPS):
    _cls = "active" if _i == _step else ("done" if _i < _step else "")
    _bar += f'<div class="vrd-step {_cls}">{_label}</div>'
_bar += "</div>"
st.markdown(_bar, unsafe_allow_html=True)


# ═════════════════════════════════════════════════════════════════════
# STEP 1 — Building data
# ═════════════════════════════════════════════════════════════════════

if _step == 0:
    st.radio("Region", [Locale.US.value, Locale.DE.value], key="locale", horizontal=True)
_is_de = S.get("locale") == Locale.DE.value

if _step == 0 and _is_de:

    _card_header(
        "Building information — Germany",
        "Units in m², kWh and €. The PLZ sets the DIN V 18599 climate zone and runs the "
        "Wärmeplan check, which decides the heating pathway.",
    )
    st.radio("How would you like to enter data?", de_ui.INPUT_MODES, horizontal=True,
             key="de_input_mode", label_visibility="collapsed")
    st.markdown("<hr class='vrd-hr'>", unsafe_allow_html=True)
    if de_ui.is_portfolio_mode(S):
        de_ui.render_portfolio_upload(S, _tip, _fh)
    else:
        de_ui.render_building_form(S, _section, _fh)

    st.markdown("<br>", unsafe_allow_html=True)
    _n_left, _n_right = st.columns([4, 1])
    with _n_right:
        if st.button("Next →", type="primary", key="btn_next_1_de", width="stretch"):
            _errs = de_ui.validate(S)
            if _errs:
                for _e in _errs:
                    st.error(_e)
            else:
                S.step = 1
                st.rerun()

elif _step == 0:

    _card_header(
        "Building information",
        "Enter your building details. Zip code auto-detects climate zone. "
        "For multiple buildings use Portfolio CSV mode — each building gets "
        "its own climate zone and analysis.",
    )

    # ── Input mode ───────────────────────────────────────────────────
    _mode = st.radio(
        "How would you like to enter data?",
        ["Manual entry — single building", "Portfolio CSV — multiple buildings"],
        index=0,
        horizontal=True,
        key="input_mode",
        label_visibility="collapsed",
    )
    _portfolio_mode = _mode.startswith("Portfolio")

    st.markdown("<hr class='vrd-hr'>", unsafe_allow_html=True)

    # ═════════════════════════════════════════════════════════════════
    # MANUAL ENTRY
    # ═════════════════════════════════════════════════════════════════
    if not _portfolio_mode:

        # ── Building identity ─────────────────────────────────────────
        _c1, _c2 = st.columns(2)

        with _c1:
            st.text_input("Building name *", key="bld_name")
            _fh("A name to identify this building in all reports and deliverables.")

            st.selectbox(
                "Building type *",
                _TYPE_DISPLAY,
                key="bld_type_display",
            )
            _fh(
                "Determines which ECMs apply and how your EUI is benchmarked. "
                "Office, healthcare, and data center have very different baselines."
            )

            st.text_input("State", key="bld_state")
            _fh("Full state name, e.g. Pennsylvania, Texas, New York.")

        with _c2:
            st.text_input("City", key="bld_city")
            _fh("Used in reports and for weather data lookup.")

            st.number_input(
                "Gross area (sq ft) *",
                min_value=1_000, max_value=5_000_000,
                step=1_000,
                key="bld_area",
            )
            _fh("Total conditioned floor area. Include all occupied floors.")

            st.number_input(
                "Year built",
                min_value=1900, max_value=2025,
                step=1,
                key="bld_year",
            )
            _fh(
                "Helps estimate insulation levels and equipment age. "
                "Pre-1990 buildings typically have the most savings potential."
            )

        # ── Zip → climate zone auto-detection ────────────────────────
        _section("Location & climate zone")

        _z1, _z2 = st.columns(2)

        with _z1:
            _zip_val = st.text_input(
                "Zip code *",
                max_chars=5,
                key="bld_zip",
            )
            _fh("5-digit US zip code. Climate zone auto-detects on entry.")

        # Run auto-detect whenever zip changes
        _auto_cz = _zip_to_cz(_zip_val) if len(_zip_val) == 5 else None
        _auto_cz_key = None
        if _auto_cz:
            _auto_cz_key = _auto_cz.name.replace("CZ_", "").lower()
            # Push detected zone into session state before the selectbox renders
            if S.get("_last_zip") != _zip_val:
                S["bld_cz_display"] = _auto_cz.value
                S["_last_zip"]      = _zip_val

        with _z1:
            if _auto_cz:
                st.markdown(
                    f'<div class="vrd-auto">✓ Auto-detected: {_auto_cz.value}</div>',
                    unsafe_allow_html=True,
                )
            elif len(_zip_val) == 5:
                st.markdown(
                    '<div class="vrd-fh" style="color:#8C6D1F">'
                    "⚠ Zone not found — please select manually.</div>",
                    unsafe_allow_html=True,
                )

        with _z2:
            # Fall back to 4A (index 6) if the stored zone isn't a valid option
            if S.get("bld_cz_display") not in _CZ_DISPLAY:
                S["bld_cz_display"] = _CZ_DISPLAY[6]
            st.selectbox(
                "Climate zone",
                _CZ_DISPLAY,
                key="bld_cz_display",
            )
            _fh(
                "Auto-filled from zip code. Override only if the auto-detection is wrong "
                "or you want to model a specific zone."
            )

        # ── Energy consumption ────────────────────────────────────────
        _section("Energy consumption")

        _tip(
            "<b>Where to find this:</b> Pull the last 12 months from your utility bills or "
            "your Energy Star Portfolio Manager account. Annual totals are fine — we normalize "
            "for weather. Enter 0 for any fuel your building doesn't use."
        )

        _e1, _e2 = st.columns(2)

        with _e1:
            st.number_input(
                "Annual electricity (kWh) *",
                min_value=0, max_value=50_000_000,
                step=10_000,
                key="bld_elec_kwh",
            )
            _fh("From your utility bill — total annual consumption across all meters.")

            st.number_input(
                "Electricity rate ($/kWh)",
                min_value=0.01, max_value=0.99,
                step=0.01,
                key="bld_elec_rate",
            )
            _fh(
                "Blended rate including all charges. "
                "Divide total monthly bill by kWh consumed if unsure."
            )

            st.number_input(
                "Peak demand (kW)",
                min_value=0, max_value=10_000,
                step=10,
                key="bld_peak_kw",
            )
            _fh(
                "Peak 15-minute interval demand from your utility bill. "
                "Used to calculate demand charge savings from load-shifting measures."
            )

            st.number_input(
                "Demand charge ($/kW/month)",
                min_value=0.0, max_value=50.0,
                step=0.5,
                key="bld_demand_chg",
            )
            _fh("From your utility rate schedule. Enter 0 if your tariff has no demand charge.")

        with _e2:
            st.number_input(
                "Annual natural gas (therms) *",
                min_value=0, max_value=1_000_000,
                step=1_000,
                key="bld_gas_therms",
            )
            _fh(
                "From your gas bill — annual total. Enter 0 if all-electric. "
                "This is your Scope 1 emission source."
            )

            st.number_input(
                "Gas rate ($/therm)",
                min_value=0.10, max_value=10.0,
                step=0.05,
                key="bld_gas_rate",
            )
            _fh("Blended rate from your gas bill. Includes distribution and supply charges.")

        # ── Equipment details ─────────────────────────────────────────
        _section("Equipment details")

        _tip(
            "<b>Why this matters:</b> If your HVAC is a 22-year-old chiller, we'll recommend "
            "replacement. If it's a recent VRF system, we focus on controls and envelope instead. "
            "More detail = better measure prioritization. Leave as 'Don't know' if unsure — "
            "the agent uses building-type defaults."
        )

        _q1, _q2 = st.columns(2)

        with _q1:
            st.selectbox(
                "HVAC type",
                [
                    "Don't know",
                    "Chiller + boiler",
                    "Rooftop units (RTU)",
                    "Heat pump (air-source)",
                    "Heat pump (ground-source)",
                    "VRF system",
                    "Fan coil units",
                    "Other / mixed",
                ],
                key="bld_hvac_type",
            )
            _fh(
                "Primary HVAC system type. Chiller + boiler is common in large offices; "
                "RTUs in retail and mid-size buildings."
            )

            st.number_input(
                "HVAC age (years)",
                min_value=0, max_value=60,
                step=1,
                key="bld_hvac_age",
            )
            _fh(
                "Age of primary HVAC equipment. Systems over 15 years are candidates for "
                "replacement; under 5 years are not."
            )

        with _q2:
            st.selectbox(
                "Lighting type",
                [
                    "Don't know",
                    "Mostly fluorescent (T8/T12)",
                    "Mixed (some LED, some fluorescent)",
                    "Mostly LED",
                    "HID / high-bay",
                ],
                key="bld_lighting",
            )
            _fh(
                "Interior lighting type. Mixed and fluorescent buildings benefit most from "
                "LED retrofit — typically 30–40% lighting energy reduction."
            )

            st.selectbox(
                "Building automation system (BAS)",
                [
                    "Don't know",
                    "No BAS",
                    "Basic BAS (scheduling only)",
                    "Advanced BAS (scheduling + monitoring)",
                    "Advanced BAS with FDD (fault detection)",
                ],
                key="bld_bas",
            )
            _fh(
                "BAS maturity determines which controls measures apply. A building without a BAS "
                "benefits most from a new installation; advanced BAS enables AI optimization."
            )

        _tip(
            "<b>Portfolio upload:</b> In Portfolio CSV mode, include a <code>zip</code> column "
            "for each building. Climate zones are auto-detected per row — your Philadelphia "
            "office (CZ 4A) and Houston warehouse (CZ 2A) each get the right ECMs and "
            "savings estimates for their location."
        )

    # ═════════════════════════════════════════════════════════════════
    # PORTFOLIO CSV MODE
    # ═════════════════════════════════════════════════════════════════
    else:
        _tip(
            "<b>Portfolio CSV mode:</b> Each row is one building. Include a <code>zip</code> "
            "column — the agent auto-detects climate zones individually. Your Philadelphia "
            "office (CZ 4A) and Houston branch (CZ 2A) each get the right ECMs and savings "
            "estimates for their location. Building type is set per row."
        )

        # Template download
        _sample = os.path.join(os.path.dirname(__file__), "examples", "sample_portfolio.csv")
        if os.path.exists(_sample):
            with open(_sample, "rb") as _f:
                st.download_button(
                    "⬇ Download portfolio template (CSV)",
                    _f.read(),
                    file_name="veridis_portfolio_template.csv",
                    mime="text/csv",
                )
        st.markdown(
            '<div class="vrd-col-note">'
            "<b>Required columns:</b> "
            "<code>name</code>, <code>type</code>, <code>climate_zone</code>, "
            "<code>state</code>, <code>zip</code>, <code>area_sf</code>, "
            "<code>elec_kwh</code>, <code>gas_therms</code><br>"
            "<b>Optional (improve accuracy):</b> "
            "<code>elec_rate</code>, <code>gas_rate</code>, <code>demand_kw</code>, "
            "<code>hvac_type</code>, <code>hvac_age</code>, <code>lighting</code>, "
            "<code>has_bms</code>"
            "</div>",
            unsafe_allow_html=True,
        )

        _uploaded = st.file_uploader(
            "Upload portfolio CSV",
            type="csv",
            key="portfolio_file",
            label_visibility="collapsed",
        )

        if _uploaded:
            with tempfile.NamedTemporaryFile(mode="wb", suffix=".csv", delete=False) as _tmp:
                _tmp.write(_uploaded.read())
                _tmp_path = _tmp.name
            try:
                _blds = load_portfolio_csv(_tmp_path, BudgetTier.MODERATE)
                S.csv_buildings = _blds
                st.success(f"✓ Loaded {len(_blds)} building(s) from {_uploaded.name}")
                st.dataframe(
                    [
                        {
                            "Name":    b.name,
                            "Type":    b.building_type.value,
                            "Area":    f"{b.gross_area_sf:,.0f} sf",
                            "State":   b.state,
                            "CZ":      b.climate_zone.value,
                            "Elec":    f"{b.electricity_kwh:,.0f} kWh",
                            "Gas":     f"{b.natural_gas_therms:,.0f} therms",
                        }
                        for b in _blds
                    ],
                    width="stretch",
                    hide_index=True,
                )
            except Exception as _exc:
                st.error(f"Could not parse CSV: {_exc}")
            finally:
                os.unlink(_tmp_path)
        elif S.csv_buildings:
            st.info(
                f"✓ {len(S.csv_buildings)} building(s) loaded. "
                "Re-upload to change the portfolio."
            )

    # ── Navigation ────────────────────────────────────────────────────
    st.markdown("<br>", unsafe_allow_html=True)
    _n_left, _n_right = st.columns([4, 1])
    with _n_right:
        if st.button(
            "Next →",
            type="primary",
            key="btn_next_1",
            width="stretch",
        ):
            if _portfolio_mode and not S.csv_buildings:
                st.error("Please upload a portfolio CSV before continuing.")
            else:
                S.step = 1
                st.rerun()


# ═════════════════════════════════════════════════════════════════════
# STEP 2 — Target & budget
# ═════════════════════════════════════════════════════════════════════

elif _step == 1:

    _card_header(
        "Reduction target & budget",
        "Set your emissions reduction goal and investment appetite. The agent shows the "
        "<b>full roadmap regardless of budget</b> — your budget appears as a funding line "
        "on the MAC curve, not a filter.",
    )

    _budget_labels = de_ui.BUDGET_LABELS_DE if _is_de else _BUDGET_LABELS
    if S.get("tgt_budget") not in _budget_labels:
        S["tgt_budget"] = _budget_labels[1]
    _cur = profile_for(Locale.DE if _is_de else Locale.US).currency
    _tip(
        "<b>Budget as overlay, not filter:</b> All three phases are always shown. Your budget "
        f"appears as a marker on the MAC curve — for example: 'With {_cur}800K, you can fund "
        f"Phase 1 + most of Phase 2. Phase 3 requires {_cur}1M additional investment.' "
        "This way you see the full picture and can make an informed case for additional "
        "funding if needed."
    )

    # ── Targets ──────────────────────────────────────────────────────
    _section("Emissions target")
    _t1, _t2, _t3 = st.columns(3)

    with _t1:
        st.number_input(
            "Reduction target (%)",
            min_value=10, max_value=100, step=5,
            key="tgt_pct",
        )
        _fh(
            "Applied separately to Scope 1 and Scope 2 (V2.0 disallows a combined target). "
            "V1.3.1 requires 42% by 2030; under V2.0 a 2025 baseline to 2030 target "
            "requires as little as 21% (4.2%/yr × 5 years)."
        )

    with _t2:
        st.number_input(
            "Base year",
            min_value=2015, max_value=2025, step=1,
            key="tgt_base",
        )
        _fh("The year your energy data is from — all reductions are measured from this baseline.")

    with _t3:
        st.number_input(
            "Target year",
            min_value=2026, max_value=2050, step=1,
            key="tgt_year",
        )
        _fh("Year by which you aim to hit your reduction target.")

    # ── Budget ───────────────────────────────────────────────────────
    _section("Investment budget")
    _b1, _b2 = st.columns(2)

    with _b1:
        st.selectbox(
            "Budget available",
            _budget_labels,
            key="tgt_budget",
        )
        _fh(
            "This doesn't hide any measures — it draws a funding boundary line on the "
            "MAC curve so you can see what's affordable now vs what needs additional "
            "budget approval."
        )

    with _b2:
        st.selectbox(
            "Include renewables",
            ["Yes — solar PV, battery storage, and RE procurement",
             "No — efficiency measures only"],
            key="tgt_re",
        )
        _fh(
            "Rooftop PV earns EEG feed-in for exported power; install after roof insulation."
            if _is_de else
            "Rooftop solar PV qualifies for the 30% IRA Investment Tax Credit and is "
            "one of the most cost-effective Scope 2 measures available."
        )

    _b3, _b4 = st.columns(2)
    with _b3:
        st.selectbox(
            "Include electrification",
            ["Yes — heat pumps (ASHP, GSHP, HPWH)",
             "No — keep existing fuel types"],
            key="tgt_elec",
        )
        _fh(
            "Heat pump conversion is the single most impactful Scope 1 elimination measure. "
            "It replaces gas combustion with electricity, typically cutting Scope 1 to zero."
        )

    with _b4:
        st.number_input(
            "Discount rate (%)",
            min_value=2.0, max_value=20.0, step=0.5,
            key="tgt_discount",
        )
        _fh(
            "Used for NPV calculations across the 15-year analysis horizon. "
            "Typical corporate hurdle rates range from 6–12%."
        )

    if _is_de:
        _c1, _c2 = st.columns(2)
        with _c1:
            st.number_input(
                "CO₂ price escalation (€/t per year)",
                min_value=0.0, max_value=50.0, step=2.5,
                key="de_co2_esc",
            )
            _fh(
                "BEHG CO₂ price is €55/t in 2026; this sets the yearly rise toward ETS2. "
                "It is applied to saved gas/oil in payback and NPV (capped at €200/t)."
            )

    # ── SBTi V2.0 ────────────────────────────────────────────────────
    _section("SBTi V2.0 settings")

    # Show V1.3.1 vs V2.0 comparison
    _tgt_base_val = int(S.get("tgt_base", 2024))
    _tgt_year_val = int(S.get("tgt_year", 2035))
    _v2 = calculate_sbti_targets(_tgt_base_val, _tgt_year_val)["v2"]
    _yrs = max(_tgt_year_val - _tgt_base_val, 0)
    _v2_req = _v2["total_required_pct"]

    st.markdown(
        f'<div class="vrd-sbti-cmp">'
        f'  <div class="vrd-sbti-col">'
        f'    <b>V1.3.1</b> — valid until Jan 31, 2028<br>'
        f'    Required: <b>42%</b> combined Scope 1+2<br>'
        f'    Anchored to 2020–2030 global pathway.<br>'
        f'    <span style="font-size:11px;color:#8C97A6">Single combined target.</span>'
        f'  </div>'
        f'  <div class="vrd-sbti-col v2">'
        f'    <b>V2.0</b> — mandatory from Feb 1, 2028<br>'
        f'    Required: <b>{_v2_req:.0f}%</b> per scope from your {_tgt_base_val} baseline<br>'
        f'    4.2%/yr × {_yrs} yrs = {_v2_req:.0f}% total by {_tgt_year_val}.<br>'
        f'    <span style="font-size:11px;opacity:0.8">Separate Scope 1 AND Scope 2 targets.</span>'
        f'  </div>'
        f'</div>',
        unsafe_allow_html=True,
    )

    st.markdown("<div style='height:10px'></div>", unsafe_allow_html=True)
    _s1, _s2, _s3 = st.columns(3)

    with _s1:
        st.selectbox(
            "Company category",
            ["Category A", "Category B"],
            key="sbti_cat",
        )
        _fh(
            "Category A: large companies (all countries) + medium from high-income countries. "
            "Requires Scope 1, 2, and 3 targets + neutralization. "
            "Category B: small/medium from lower-income countries — Scope 1 & 2 only."
        )

    with _s2:
        st.number_input(
            "Net-zero target year",
            min_value=2040, max_value=2075, step=1,
            key="sbti_nz",
        )
        _fh("Category A: used to calculate the neutralization milestone schedule (1% by 2035 → 100% by this year).")

    with _s3:
        st.number_input(
            "Scope 1–3 footprint (tCO₂e/yr)",
            min_value=0, max_value=10_000_000, step=1_000,
            key="sbti_s3",
        )
        _fh(
            "Total corporate Scope 1–3 footprint for the neutralization calculation. "
            "Leave 0 to use building Scope 1+2 only."
        )

    # ── Navigation + run analysis ─────────────────────────────────────
    st.markdown("<br>", unsafe_allow_html=True)
    _nav_l, _nav_r = st.columns([1, 2])

    with _nav_l:
        if st.button("← Back", key="btn_back_2"):
            S.step = 0
            st.rerun()

    with _nav_r:
        if st.button("Analyze building →", type="primary",
                     key="btn_analyze", width="stretch"):
            try:
                _budget_label = S.get("tgt_budget", _BUDGET_LABELS[1])
                _budget_tier  = _BUDGET_TO_TIER.get(_budget_label, BudgetTier.MODERATE)
                _discount     = float(S.get("tgt_discount", 6.0)) / 100.0
                _include_re   = S.get("tgt_re", "Yes").startswith("Yes")
                _include_elec = S.get("tgt_elec", "Yes").startswith("Yes")

                _portfolio_mode_s2 = S.get("input_mode", "Manual entry").startswith("Portfolio")
                if _is_de:
                    _budget_tier = de_ui.BUDGET_TIER_DE.get(S.get("tgt_budget"), BudgetTier.MODERATE)

                if _is_de and de_ui.is_portfolio_mode(S):
                    _buildings = list(S.get("de_csv_buildings") or [])
                    if not _buildings:
                        st.error("No German portfolio loaded. Go back to Step 1 and upload your CSV.")
                        st.stop()
                    for _b in _buildings:
                        _b.budget_tier = _budget_tier
                    _client = S.get("de_client", "").strip() or "German portfolio"
                elif _is_de:
                    _buildings = [de_ui.build_german_building(S, _budget_tier)]
                    _client    = _buildings[0].name
                elif _portfolio_mode_s2:
                    _buildings = S.get("csv_buildings") or []
                    if not _buildings:
                        st.error("No portfolio CSV loaded. Go back to Step 1 and upload your CSV.")
                        st.stop()
                    for _b in _buildings:
                        _b.budget_tier = _budget_tier
                    _client = "Portfolio"
                else:
                    # Build from Step 1 session state
                    _cz_disp = S.get("bld_cz_display", _CZ_DISPLAY[6])
                    _cz_key  = _CZ_KEY_OF.get(_cz_disp, "4a")
                    _type_disp = S.get("bld_type_display", "Office")
                    _type_key  = _TYPE_KEY_OF.get(_type_disp, "office")
                    _peak_kw = float(S.get("bld_peak_kw", 0))

                    _bld = BuildingProfile(
                        name             = S.get("bld_name", "Building 1"),
                        building_type    = _parse_type(_type_key),
                        climate_zone     = _parse_cz(_cz_key),
                        state            = S.get("bld_state", "Pennsylvania"),
                        city             = S.get("bld_city", ""),
                        zip_code         = S.get("bld_zip", "00000"),
                        gross_area_sf    = float(S.get("bld_area", 50_000)),
                        year_built       = int(S.get("bld_year", 1990)),
                        electricity_kwh  = float(S.get("bld_elec_kwh", 0)),
                        natural_gas_therms = float(S.get("bld_gas_therms", 0)),
                        electricity_rate = float(S.get("bld_elec_rate", 0.12)),
                        gas_rate         = float(S.get("bld_gas_rate", 1.10)),
                        peak_demand_kw   = _peak_kw if _peak_kw > 0 else None,
                        demand_charge    = float(S.get("bld_demand_chg", 0)),
                        hvac_type        = _HVAC_MAP.get(S.get("bld_hvac_type", "Don't know")),
                        hvac_age_years   = int(S.get("bld_hvac_age", 0)) or None,
                        lighting_type    = _LIGHTING_MAP.get(S.get("bld_lighting", "Don't know")),
                        has_bms          = _BAS_TO_BOOL.get(S.get("bld_bas", "Don't know"), False),
                        budget_tier      = _budget_tier,
                    )
                    _buildings = [_bld]
                    _client    = S.get("bld_name", "Building 1")

                _portfolio = PortfolioInput(
                    client_name          = _client,
                    buildings            = _buildings,
                    target_reduction_pct = float(S.get("tgt_pct", 50)),
                    target_year          = int(S.get("tgt_year", 2035)),
                    base_year            = int(S.get("tgt_base", 2024)),
                    discount_rate        = _discount,
                    include_renewables   = _include_re,
                    include_electrification = _include_elec,
                    sbti_category        = (SBTiCategory.CATEGORY_A
                                            if S.get("sbti_cat") == "Category A"
                                            else SBTiCategory.CATEGORY_B),
                    sbti_net_zero_year   = int(S.get("sbti_nz", 2050)),
                    scope3_footprint_tons= float(S.get("sbti_s3", 0)),
                    locale               = Locale.DE if _is_de else Locale.US,
                    co2_price_escalation_eur = float(S.get("de_co2_esc", 10.0)),
                )

                with st.spinner("Analyzing building…"):
                    S.roadmap = run_decarb_analysis(_portfolio)

                S.step = 2
                st.rerun()

            except Exception as _exc:
                st.error(f"Analysis failed: {_exc}")


# ═════════════════════════════════════════════════════════════════════
# STEP 3 — Baseline
# ═════════════════════════════════════════════════════════════════════

elif _step == 2 and S.roadmap is not None and S.roadmap.portfolio.locale == Locale.DE:
    _rm   = S.roadmap
    _lp   = profile_for(_rm.portfolio.locale)
    _norm = _rm.normalized_buildings[0]
    _bld0 = _rm.portfolio.buildings[0]
    _bd0  = _rm.locale_details["buildings"][0]

    _card_header(
        "Energy baseline — Germany",
        "Final and primary energy per m², EPC class against the GEG reference building, "
        "and the Scope 1 / Scope 2 split.",
    )
    _multi = len(_rm.portfolio.buildings) > 1
    if _multi:
        _area_all = sum(b.area_m2 for b in _rm.portfolio.buildings)
        _final_all = sum(n.final_energy_kwh for n in _rm.normalized_buildings)
        _section(f"Portfolio — {len(_rm.portfolio.buildings)} buildings")
        st.dataframe(de_ui.portfolio_baseline_rows(_rm, _lp.money), width="stretch", hide_index=True)
        _fh("* EPC classes on non-residential buildings are for benchmarking only — German "
            "non-residential Energieausweise do not use letter classes. MEPS = EPBD renovation "
            "year if the building is in the worst-performing band.")
        _n_meps = sum(1 for n in _rm.normalized_buildings if n.epc_class in ("F", "G", "H"))
        _interp(
            f"<b>What this means:</b> The portfolio averages <b>{_final_all / _area_all:,.0f} "
            f"kWh/(m²·a)</b> final energy across {_area_all:,.0f} m². "
            f"<b>{_n_meps} of {len(_rm.portfolio.buildings)}</b> buildings are likely in an "
            "EPBD MEPS band. Each building gets its own heating pathway from its Wärmeplan, "
            "shown building by building on the roadmap."
        )
    else:
        st.markdown(de_ui.epc_benchmark_html(_norm, _bd0), unsafe_allow_html=True)
    _age = date.today().year - _bld0.year_built
    if not _multi: _interp(
        f"<b>What this means:</b> A {_age}-year-old {de_ui.BUILDING_TYPE_DE.get(_bld0.building_type, _bld0.building_type.value)} "
        f"at {_norm.final_eui_kwh_m2:,.0f} kWh/(m²·a) final energy sits in EPC class "
        f"<b>{_norm.epc_class}</b>. {_bd0['meps']} Heating is the dominant end use in German "
        "buildings, so the roadmap prioritises heating optimisation, the envelope, and the "
        "heating system chosen by the Wärmeplan."
    )
    _metrics_row([
        (
            f"{_rm.baseline_co2_tons:,.0f}",
            "tCO₂e/yr total emissions",
            (
                f'<span style="color:#4F6D8F">Scope 2 ({_lp.scope2_label}): '
                f'{_rm.baseline_scope2_tons:,.0f} t</span><br>'
                f'<span style="color:#8C6D1F">Scope 1 ({_lp.scope1_label}): '
                f'{_rm.baseline_scope1_tons:,.0f} t</span>'
            ),
        ),
        (
            _lp.money(_rm.baseline_cost),
            "Annual energy cost",
            f"incl. {_lp.money(sum(n.co2_levy_eur for n in _rm.normalized_buildings))} CO₂ levy · "
            f"{_lp.money(_rm.baseline_cost / sum(b.area_m2 for b in _rm.portfolio.buildings), 2)}/m²",
        ),
        (
            str(len(_rm.all_ecms)),
            "Measures in the roadmap",
            (f"{len(_rm.portfolio.buildings)} buildings · "
             f"{len({n.din_zone for n in _rm.normalized_buildings})} DIN climate zone(s)")
            if _multi else f"From 36 German measures · DIN zone {_norm.din_zone}",
        ),
    ])
    _section("End-use breakdown" + (" — portfolio" if _multi else ""))
    _eu_total: dict = {}
    for _n in _rm.normalized_buildings:
        for _k, _v in _n.estimated_end_use_breakdown.items():
            _eu_total[_k] = _eu_total.get(_k, 0.0) + _v
    _eu_fig, _merged_cats = _end_use_bar(_eu_fractions(_eu_total))
    st.plotly_chart(_eu_fig, width="stretch", config={"displayModeBar": False})
    if _merged_cats:
        st.markdown(f'<div class="vrd-eu-foot">Other includes: {", ".join(_merged_cats)}</div>',
                    unsafe_allow_html=True)

    st.markdown("<br>", unsafe_allow_html=True)
    _nav_l, _nav_r = st.columns([1, 1])
    with _nav_l:
        if st.button("← Back", key="btn_back_3_de"):
            S.step = 1
            st.rerun()
    with _nav_r:
        if st.button("View roadmap →", type="primary", key="btn_to_roadmap_de", width="stretch"):
            S.step = 3
            st.rerun()

elif _step == 2:
    _rm = S.roadmap
    if _rm is None:
        st.warning("No analysis results found — please complete Steps 1 and 2 first.")
        if st.button("← Back to Step 1", key="btn_back_3_empty"):
            S.step = 0
            st.rerun()
        st.stop()

    _norm = _rm.normalized_buildings[0] if _rm.normalized_buildings else None
    _bld0 = _rm.portfolio.buildings[0]

    _card_header(
        "Energy baseline",
        "How your building performs today compared to similar buildings, "
        "with Scope 1 and Scope 2 emissions breakdown.",
    )

    # ── EUI benchmark widget ──────────────────────────────────────────
    if _norm:
        _bench(_norm.site_eui, _norm.cbecs_median_eui, _norm.eui_vs_median_pct)

        # Interpretation paragraph
        _delta_abs = abs(_norm.eui_vs_median_pct)
        _direction = "above" if _norm.eui_vs_median_pct > 0 else "below"
        _vintage = ""
        if _bld0.year_built and _bld0.year_built < 2000:
            _age = 2024 - _bld0.year_built
            _vintage = (
                f" A {_age}-year-old building"
                + (f" with a {_bld0.hvac_age_years}-year-old HVAC system" if _bld0.hvac_age_years else "")
                + " is expected to be above median — there's significant savings potential."
            )
        _lighting_note = ""
        if _bld0.lighting_type and _bld0.lighting_type in ("fluorescent", "mixed"):
            _lighting_note = (
                " Mixed or fluorescent lighting is a high-priority target: "
                "LED retrofit typically cuts lighting energy by 35–50%."
            )

        _interp(
            f"<b>What this means:</b> Your building uses <b>{_delta_abs:.0f}% {_direction}</b> "
            f"the median {_bld0.building_type.value.lower()} in the U.S. "
            f"(CBECS 2018 benchmark). "
            + _vintage
            + _lighting_note
        )

    # ── 3-up metric cards ─────────────────────────────────────────────
    _s1_pct = _rm.baseline_scope1_tons / max(_rm.baseline_co2_tons, 1) * 100
    _s2_pct = _rm.baseline_scope2_tons / max(_rm.baseline_co2_tons, 1) * 100
    _area   = sum(b.gross_area_sf for b in _rm.portfolio.buildings)

    _metrics_row([
        (
            f"{_rm.baseline_co2_tons:,.0f}",
            "tCO₂e/yr total emissions",
            (
                f'<span style="color:#4F6D8F">Scope 2 (electricity): '
                f'{_rm.baseline_scope2_tons:,.0f} t ({_s2_pct:.0f}%)</span><br>'
                f'<span style="color:#8C6D1F">Scope 1 (gas): '
                f'{_rm.baseline_scope1_tons:,.0f} t ({_s1_pct:.0f}%)</span>'
            ),
        ),
        (
            f"${_rm.baseline_cost:,.0f}",
            "Annual energy cost",
            f"${_rm.baseline_cost / max(_area, 1):.2f}/sf · "
            f"{len(_rm.portfolio.buildings)} building(s)",
        ),
        (
            str(len(_rm.all_ecms)),
            "Applicable ECMs identified",
            f"Filtered from 250+ measures for "
            f"{_bld0.building_type.value}, "
            f"{_bld0.climate_zone.value[:2]}",
        ),
    ])

    # ── End-use breakdown ─────────────────────────────────────────────
    if _norm and _norm.estimated_end_use_breakdown:
        _section("End-use breakdown")

        _tip(
            "Shows where energy goes in your building. HVAC typically dominates in "
            "mixed-climate zones — this drives which ECMs are prioritized. "
            "<b>Categories under 5% are merged into Other</b> to keep the bar readable."
        )

        _eu_fig, _merged_cats = _end_use_bar(_eu_fractions(_norm.estimated_end_use_breakdown))
        st.plotly_chart(
            _eu_fig,
            width="stretch",
            config={"displayModeBar": False},
        )

        if _merged_cats:
            _merged_str = ", ".join(_merged_cats)
            st.markdown(
                f'<div class="vrd-eu-foot">Other includes: {_merged_str}</div>',
                unsafe_allow_html=True,
            )

        # Interpretation of the biggest end-use
        _bd = _eu_fractions(_norm.estimated_end_use_breakdown)
        _top_cat = max(_bd, key=_bd.get)
        _top_pct = round(_bd[_top_cat] * 100)
        _top_name = _EU_DISPLAY.get(_top_cat, _top_cat.replace("_", " "))
        _interp(
            f"<b>What this means:</b> {_top_name} is your largest end-use at ~{_top_pct}% "
            f"of site energy — typical for a {_bld0.building_type.value.lower()} in "
            f"climate zone {_bld0.climate_zone.value[:2]}. "
            "The ECM database prioritizes measures targeting your largest end-uses first, "
            "which is why the Phase 1 quick wins focus on the highest-consumption categories."
        )

    # ── Navigation ────────────────────────────────────────────────────
    st.markdown("<br>", unsafe_allow_html=True)
    _nav_l, _nav_r = st.columns([1, 1])
    with _nav_l:
        if st.button("← Back", key="btn_back_3"):
            S.step = 1
            st.rerun()
    with _nav_r:
        if st.button("View roadmap →", type="primary",
                     key="btn_to_roadmap", width="stretch"):
            S.step = 3
            st.rerun()


# ═════════════════════════════════════════════════════════════════════
# STEP 4 — Roadmap
# ═════════════════════════════════════════════════════════════════════

elif _step == 3:
    _rm = S.roadmap
    if _rm is None:
        st.warning("No analysis found — please complete Steps 1 and 2 first.")
        if st.button("← Back to Step 1", key="btn_back_4_empty"):
            S.step = 0; st.rerun()
        st.stop()
    _lp = profile_for(_rm.portfolio.locale)
    _c  = _lp.currency

    # ── How to read the roadmap guide ─────────────────────────────────
    _guide(
        "How to read the roadmap",
        "Measures are grouped into three phases. Click any phase to see every ECM with its "
        "scope tag. The MAC column shows cost-effectiveness — <b>negative values mean the "
        "measure saves money</b>. Hover over the MAC curve and glide path for full details.<br><br>"
        '<div style="display:flex;gap:0;border-radius:6px;overflow:hidden;margin:8px 0">'
        '<div style="flex:1;padding:6px;text-align:center;font-size:11px;font-weight:500;'
        'background:#DDEDE9;color:#2A7F6F">Negative MAC = saves money</div>'
        '<div style="flex:1;padding:6px;text-align:center;font-size:11px;font-weight:500;'
        f'background:#DFE6EE;color:#4F6D8F">{_c}0–50/t = cost-effective</div>'
        '<div style="flex:1;padding:6px;text-align:center;font-size:11px;font-weight:500;'
        f'background:#F6EDD3;color:#8C6D1F">{_c}50+/t = carbon-price justified</div>'
        "</div><br>"
        "<b>Scope tags:</b>&nbsp;"
        f'<span class="st1">Scope 1</span>&nbsp;{_lp.scope1_label} &nbsp;·&nbsp; '
        f'<span class="st2">Scope 2</span>&nbsp;{_lp.scope2_label} &nbsp;·&nbsp; '
        '<span class="st12">Both</span>&nbsp;envelope/ventilation &nbsp;·&nbsp; '
        '<span class="st1x">1→2</span>&nbsp;electrification (eliminates Scope 1)',
    )

    # ── Summary metrics ───────────────────────────────────────────────
    _pb_all = _rm.total_net_cost / max(_rm.total_annual_savings, 1)
    _pb_str = f"{_pb_all:.1f} yr" if _pb_all < 50 else ">50 yr"
    _gap_pct = _rm.remaining_gap_pct
    _achieved_val = (
        f'<span style="color:#2A7F6F">{_rm.total_co2_reduction_pct:.1f}%</span>'
        if _rm.remaining_gap_tons <= 0
        else f'<span style="color:#8C6D1F">{_rm.total_co2_reduction_pct:.1f}%</span>'
    )
    _metrics_row([
        (
            _achieved_val,
            "Achievable reduction",
            f"Target: {_rm.portfolio.target_reduction_pct:.0f}% per scope — "
            + " · ".join(
                f"S{n}: " + ("✓" if _rm.scope_targets.get(k, {}).get("gap_tons", 0) <= 0
                             else f"gap {_rm.scope_targets[k]['gap_tons']:.0f} t")
                for n, k in ((1, "scope1"), (2, "scope2"))
            ),
        ),
        (
            _lp.money(_rm.total_net_cost),
            "Total investment (net)",
            _lp.incentive_note,
        ),
        (
            _pb_str,
            "Portfolio payback",
            f"NPV: {_lp.money(_rm.portfolio_npv)} · savings {_lp.money(_rm.total_annual_savings)}/yr",
        ),
    ])

    # ── Budget overlay note ───────────────────────────────────────────
    _budget_co2, _budget_note = _budget_info(_rm)
    if _budget_note:
        st.markdown(f'<div class="vrd-budget-note">{_budget_note}</div>',
                    unsafe_allow_html=True)

    # ── Gap closure ───────────────────────────────────────────────────
    st.markdown(_gap_html(_rm), unsafe_allow_html=True)
    st.markdown(_sbti_v2_html(_rm), unsafe_allow_html=True)
    if _lp.is_de:
        if len(_rm.portfolio.buildings) == 1:
            st.markdown(de_ui.regulatory_panel_html(_rm, _lp.money), unsafe_allow_html=True)
        else:
            _section("Wärmeplan & GEG §71 — by building")
            with st.container():
                for _bd, _html in zip(_rm.locale_details["buildings"],
                                      de_ui.regulatory_panels(_rm, _lp.money)):
                    _gen = _bd["heat_generator"]
                    with st.expander(
                        f"{_bd['building']}  ·  EPC {_bd['epc_before']} → {_bd['epc_after']} "
                        f"with PV / {_bd['epc_after_no_pv']} without  ·  "
                        + (f"{_gen[7:]} in {_bd['heat_generator_year']}" if _gen else "no heating change")
                        + f"  ·  BEG {_lp.money(_bd['beg_total_eur'])}"
                    ):
                        st.markdown(_html, unsafe_allow_html=True)

    st.markdown("<hr class='vrd-hr'>", unsafe_allow_html=True)

    # ── Phase cards ───────────────────────────────────────────────────
    for _ph in _rm.phases:
        _pb_ph = f"{_ph.phase_simple_payback:.1f} yr" if _ph.phase_simple_payback < 50 else ">50 yr"
        _dot   = _PHASE_COLORS.get(_ph.phase_number, "#888")

        # Scope tag summary for header
        _n_s1   = sum(1 for e in _ph.ecms if e.ecm.scope_impact == ScopeImpact.SCOPE_1_ONLY)
        _n_s2   = sum(1 for e in _ph.ecms if e.ecm.scope_impact == ScopeImpact.SCOPE_2_ONLY)
        _n_both = sum(1 for e in _ph.ecms if e.ecm.scope_impact == ScopeImpact.SCOPE_1_AND_2)
        _n_elec = sum(1 for e in _ph.ecms if e.ecm.scope_impact == ScopeImpact.SCOPE_1_TO_2)
        _scope_summary = " · ".join(filter(None, [
            f"{_n_s1} Scope 1" if _n_s1 else "",
            f"{_n_s2} Scope 2" if _n_s2 else "",
            f"{_n_both} Both"  if _n_both else "",
            f"{_n_elec} Elec"  if _n_elec else "",
        ]))

        # Keyed container → .st-key-phase_card_N lets the CSS tint each phase
        with st.container(key=f"phase_card_{_ph.phase_number}"), st.expander(
            f"Phase {_ph.phase_number}: {_ph.phase_name}  ·  "
            f"{len(_ph.ecms)} ECMs  ·  {_lp.money(_ph.total_net_cost)} net  ·  {_pb_ph}  ·  {_scope_summary}",
            expanded=(_ph.phase_number == 1),
        ):
            st.markdown(
                _ecm_table_html(_ph.ecms, _lp)
                + f'<div class="vrd-interp" style="margin-top:10px">'
                + _phase_interp(_ph, _rm)
                + "</div>",
                unsafe_allow_html=True,
            )

    st.markdown("<hr class='vrd-hr'>", unsafe_allow_html=True)

    # ── MAC curve ─────────────────────────────────────────────────────
    st.markdown(
        '<div class="vrd-chart-t">Marginal abatement cost curve</div>'
        '<div class="vrd-chart-sub">Hover any bar for full details. '
        'Width = CO₂ abated per year. Height = cost per tonne. '
        'Teal shading = measures that pay back over their lifetime.</div>',
        unsafe_allow_html=True,
    )
    # Phase legend
    _leg = '<div class="vrd-legend">'
    for _pn, _pc in _PHASE_COLORS.items():
        _leg += (
            f'<div class="vrd-leg-item">'
            f'<div class="vrd-leg-dot" style="background:{_pc}"></div>'
            f'Phase {_pn}</div>'
        )
    _leg += '</div>'
    st.markdown(_leg, unsafe_allow_html=True)

    st.plotly_chart(
        _mac_chart(_rm, _budget_co2),
        width="stretch",
        config={"displayModeBar": False},
    )
    _interp(
        "<b>How to read this:</b> Bars to the left of zero save money — seven or more "
        "measures in Phase 1 typically fall here. "
        "The dashed blue line (if present) marks your budget boundary. "
        f"Compare each bar with the {_lp.carbon_price_note} and your internal carbon price."
    )

    st.markdown("<hr class='vrd-hr'>", unsafe_allow_html=True)

    # ── Glide path ────────────────────────────────────────────────────
    st.markdown(
        '<div class="vrd-chart-t">Emissions glide path — Scope 1 + Scope 2</div>'
        '<div class="vrd-chart-sub">Stacked bars: amber (bottom) = Scope 1 gas, '
        'blue (top) = Scope 2 electricity. Hover for yearly details.</div>',
        unsafe_allow_html=True,
    )
    st.plotly_chart(
        _glide_chart(_rm),
        width="stretch",
        config={"displayModeBar": False},
    )
    _target_t = _rm.baseline_co2_tons * (1 - _rm.portfolio.target_reduction_pct / 100)
    _final_yr = max(_rm.annual_emissions.keys())
    _final_t  = _rm.annual_emissions[_final_yr]
    _gap_note = (
        f"Gap of {_final_t - _target_t:,.0f} t closable via RE procurement + fuel switching."
        if not _lp.is_de else
        f"Gap of {_final_t - _target_t:,.0f} t closable via PPA/HKN and the Wärmeplan heating path."
        if _final_t > _target_t
        else "Target achieved."
    )
    _interp(
        "<b>How to read this:</b> Phase 1 mainly cuts Scope 2 (lighting, controls). "
        "Phase 2 envelope measures reduce both scopes. "
        f"Phase 3 electrification dramatically shrinks Scope 1 — {_lp.scope1_label} shifts to electricity. "
        f"The dashed red line is your {_rm.portfolio.target_reduction_pct:.0f}% target "
        f"({_target_t:,.0f} tCO₂e). "
        f"Final year: {_final_t:,.0f} t — {_gap_note}"
    )

    # ── Navigation ────────────────────────────────────────────────────
    st.markdown("<br>", unsafe_allow_html=True)
    _nav4_l, _nav4_r = st.columns([1, 1])
    with _nav4_l:
        if st.button("← Back", key="btn_back_4"):
            S.step = 2; st.rerun()
    with _nav4_r:
        if st.button("Download deliverables →", type="primary",
                     key="btn_to_dl", width="stretch"):
            S.step = 4; st.rerun()


# ═════════════════════════════════════════════════════════════════════
# STEP 5 — Deliverables
# ═════════════════════════════════════════════════════════════════════

elif _step == 4:
    _rm = S.roadmap
    if _rm is None:
        st.warning("No analysis found — please complete Steps 1–2 first.")
        if st.button("← Back to Step 1", key="btn_back_5_empty"):
            S.step = 0; st.rerun()
        st.stop()

    _slug = _rm.portfolio.client_name.lower().replace(" ", "_").replace("/", "-")

    _card_header(
        "Download deliverables",
        "Auto-generated from your roadmap. Charts are publication-ready at 150 dpi. "
        "The Excel workbook has print areas, repeat headers, page breaks, and conditional "
        "formatting on every tab — File → Save As → PDF produces a professional document.",
    )

    # ── What's available grid ─────────────────────────────────────────
    st.markdown(
        '<div class="vrd-dl-grid">'

        '<div class="vrd-dl-card">'
        '<div class="vrd-dl-icon">📄</div>'
        '<div class="vrd-dl-name">Executive memo</div>'
        '<div class="vrd-dl-type">2-page board summary</div>'
        '<div class="vrd-dl-badge">PDF</div>'
        '</div>'

        '<div class="vrd-dl-card">'
        '<div class="vrd-dl-icon">📈</div>'
        '<div class="vrd-dl-name">MAC curve</div>'
        '<div class="vrd-dl-type">Marginal abatement cost chart</div>'
        '<div class="vrd-dl-badge">PNG</div>'
        '</div>'

        '<div class="vrd-dl-card">'
        '<div class="vrd-dl-icon">📉</div>'
        '<div class="vrd-dl-name">Glide path</div>'
        '<div class="vrd-dl-type">Scope 1+2 stacked trajectory</div>'
        '<div class="vrd-dl-badge">PNG</div>'
        '</div>'

        '<div class="vrd-dl-card">'
        '<div class="vrd-dl-icon">📊</div>'
        '<div class="vrd-dl-name">Full workbook</div>'
        '<div class="vrd-dl-type">10 tabs, print-ready</div>'
        '<div class="vrd-dl-badge xl">Excel</div>'
        '</div>'

        '</div>',
        unsafe_allow_html=True,
    )

    # ── Generate + download buttons ───────────────────────────────────
    st.markdown('<div class="vrd-dl-section">Download files</div>', unsafe_allow_html=True)
    _dl0, _dl1, _dl2, _dl3 = st.columns(4)

    with _dl0:
        with tempfile.NamedTemporaryFile(suffix=".pdf", delete=False) as _t:
            _memo_pdf = _t.name
        try:
            _generate_exec_memo(_rm, _memo_pdf)
            with open(_memo_pdf, "rb") as _f:
                st.download_button(
                    "⬇ Exec Memo (PDF)",
                    _f.read(),
                    file_name=f"{_slug}_exec_memo.pdf",
                    mime="application/pdf",
                    width="stretch",
                )
        except Exception as _e:
            st.caption(f"Could not generate memo: {_e}")
        finally:
            if os.path.exists(_memo_pdf): os.unlink(_memo_pdf)

    with _dl1:
        with tempfile.NamedTemporaryFile(suffix=".png", delete=False) as _t:
            _mac_png = _t.name
        try:
            generate_mac_curve(
                _rm.all_ecms, _mac_png,
                title=f"{_rm.portfolio.client_name} — MAC Curve",
        currency=profile_for(_rm.portfolio.locale).currency,
            )
            with open(_mac_png, "rb") as _f:
                st.download_button(
                    "⬇ MAC Curve (PNG)",
                    _f.read(),
                    file_name=f"{_slug}_mac_curve.png",
                    mime="image/png",
                    width="stretch",
                )
        except Exception as _e:
            st.caption(f"Could not generate MAC curve: {_e}")
        finally:
            if os.path.exists(_mac_png): os.unlink(_mac_png)

    with _dl2:
        with tempfile.NamedTemporaryFile(suffix=".png", delete=False) as _t:
            _glide_png = _t.name
        try:
            generate_glide_path(
                _rm, _glide_png,
                title=f"{_rm.portfolio.client_name} — Decarbonization Glide Path",
            )
            with open(_glide_png, "rb") as _f:
                st.download_button(
                    "⬇ Glide Path (PNG)",
                    _f.read(),
                    file_name=f"{_slug}_glide_path.png",
                    mime="image/png",
                    width="stretch",
                )
        except Exception as _e:
            st.caption(f"Could not generate glide path: {_e}")
        finally:
            if os.path.exists(_glide_png): os.unlink(_glide_png)

    with _dl3:
        with tempfile.NamedTemporaryFile(suffix=".xlsx", delete=False) as _t:
            _xl_path = _t.name
        try:
            generate_decarb_workbook(_rm, _xl_path)
            with open(_xl_path, "rb") as _f:
                _xl_bytes = _f.read()
            st.download_button(
                "⬇ Full Workbook (Excel)",
                _xl_bytes,
                file_name=f"{_slug}_decarb_roadmap.xlsx",
                mime="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
                width="stretch",
            )
        except Exception as _e:
            st.caption(f"Could not generate workbook: {_e}")
        finally:
            if os.path.exists(_xl_path): os.unlink(_xl_path)

    # ── Workbook tab guide ────────────────────────────────────────────
    st.markdown('<div class="vrd-dl-section">What\'s in the workbook</div>',
                unsafe_allow_html=True)
    _metrics_row([
        ("Tab 1", "Executive Summary", "KPIs, phase breakdown, gap closure options"),
        ("Tabs 2–5", "Building Profiles + 3 Phase tabs", "Every ECM with scope tags, costs, payback, IRR"),
        ("Tabs 6–10", "MAC data · Trajectory · Financials · Interactions · Methodology",
         ("Scope 1/2 split by year · NPV · BEG subsidies · sequencing notes · DIN V 18599 / "
          "EN 15232 / EN 16247 methodology"
          if _rm.portfolio.locale == Locale.DE else
          "Scope 1/2 split by year · NPV · IRA credits · audit-ready assumptions")),
    ])

    st.markdown("<hr class='vrd-hr'>", unsafe_allow_html=True)

    # ── How to use guide ─────────────────────────────────────────────
    _guide(
        "How to use these deliverables",
        "<b>For C-suite / board:</b> Lead with the MAC curve. Every bar that's below zero "
        "saves money while cutting emissions — that's your headline. The Executive Summary "
        "tab has the one-page version. Most measures pay back within the analysis period.<br><br>"

        "<b>For facilities / engineering:</b> Use the full workbook. Phase tabs have every "
        "ECM with scope tags, sequencing notes, and interaction effects. The Interaction "
        "Notes tab explains why some savings are reduced when ECMs share an end-use.<br><br>"

        "<b>For budget approval:</b> The Financial Summary tab has CapEx by year, cumulative "
        "savings, NPV, and IRR for each phase. The budget overlay note in this roadmap shows "
        "what's funded vs what needs approval — use that framing in your capital request.<br><br>"

        "<b>For SBTi / CSRD / transition plan reporting:</b> The Emissions Trajectory tab "
        "provides the quantified Scope 1+2 pathway with year-by-year split for transition "
        "plan disclosures. This roadmap serves as the Scope 1 and Scope 2 building emissions "
        "component of your SBTi V2.0 transition plan. Integrate it with your broader corporate "
        "transition plan covering Scope 3 and other emission sources. "
        "The Methodology tab documents all assumptions and emission factors for auditor review.<br><br>"

        "<b>Printing the workbook:</b> Every tab has print areas, repeat headers, and page "
        "breaks set. File → Save As → PDF produces a professional document. Conditional "
        "formatting is readable in both colour and black-and-white.<br><br>"

        + (
            ("<b>Target gap:</b> The gap analysis in Step 4 recommends scale-appropriate "
             "options — green tariffs with HKN for small gaps (&lt;500 t), corporate PPAs for "
             "larger ones. Scope 1 residual follows the Wärmeplan heating path, biomethane, or "
             "carbon removals. "
             if _rm.portfolio.locale == Locale.DE else
             "<b>Target gap:</b> The gap analysis in Step 4 recommends scale-appropriate "
             "options — community solar and green tariffs for small gaps (&lt;500 t), "
             "VPPAs and PPAs for large portfolio gaps (5,000+ t). Scope 1 residual gets "
             "separate treatment: electrification, RNG, or carbon removals. ")
            + "Under SBTi V2.0's best-efforts framework, documented gaps with transparent "
            "barrier reporting remain compliant."
            if _rm.remaining_gap_tons > 0
            else
            "<b>Target met:</b> Your roadmap achieves the reduction target for Scope 1 and Scope 2 separately through "
            "physical measures alone — no RE procurement or offsets required to close a gap. "
            "RE procurement can still be used to accelerate Scope 2 reductions ahead of "
            "Phase 3 implementation."
        ),
    )

    # ── SBTi transition plan note ─────────────────────────────────────
    _tip(
        "<b>SBTi V2.0 transition plan:</b> This roadmap is the Scope 1 and Scope 2 "
        "building emissions component of your SBTi V2.0 transition plan. Integrate it "
        "with your broader corporate plan covering Scope 3 and other sources. "
        "The workbook Methodology tab includes the SBTi V2.0 framework note and "
        "company category for auditor reference."
    )

    # ── Navigation ────────────────────────────────────────────────────
    st.markdown("<br>", unsafe_allow_html=True)
    _n5_l, _, _n5_r = st.columns([1, 4, 1])
    with _n5_l:
        if st.button("← Back", key="btn_back_5"):
            S.step = 3; st.rerun()
    with _n5_r:
        if st.button("New analysis", type="primary",
                     key="btn_new_analysis", width="stretch"):
            # Clear analysis outputs; keep form field values so user can tweak and re-run
            S.roadmap = None
            S.step    = 0
            st.rerun()
