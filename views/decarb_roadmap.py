"""
Veridis — Decarbonization Roadmap Generator (page)
5-step guided workflow.

Served as the default page of the multipage app:  streamlit run app_decarb.py
"""
from __future__ import annotations
import os, sys, tempfile
import streamlit as st
import plotly.graph_objects as go
from datetime import date
from html import escape

_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, _ROOT)

from src.models import (
    BuildingProfile, BuildingType, ClimateZone, BudgetTier,
    Locale, PortfolioInput, SBTiCategory, ScopeImpact,
)
from src.orchestrator import run_decarb_analysis
from src.roadmap_builder import calculate_sbti_targets, sbti_required_targets
from src.locale_profile import profile_for
from src.portfolio_csv import _STATES as _US_STATES_NORM
from src.output import palette as _PAL
from app_de_ui import DE_DEFAULTS
import app_eu_ui
from app_eu_ui import EU_DEFAULTS
import app_de_ui as de_ui
import app_budget_ui
import app_finance_ui
import app_scenarios_ui
import app_nav_ui
from src import carbon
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
# Measure scope: which ECM cost tiers the technical roadmap considers (ecm_database
# BUDGET_COST_TIERS). Not a budget — the gross capital budget is a separate input that
# drives the Funded Package (src/budget.py) and never changes the roadmap.
_BUDGET_LABELS = [
    "Low-cost measures only",
    "Low + medium-cost measures (default)",
    "Up to high-cost measures",
    "All measures (deep retrofit)",
]
_BUDGET_TO_TIER = dict(zip(_BUDGET_LABELS, [BudgetTier.LOW_COST, BudgetTier.MODERATE,
                                            BudgetTier.AGGRESSIVE, BudgetTier.DEEP_RETROFIT]))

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
/* The sidebar holds the page navigation, and the header holds the button that
   re-opens it, so neither is hidden; the header is only made unobtrusive. */
header[data-testid="stHeader"]   { background: transparent !important; }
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
[data-step-heading] { scroll-margin-top: 72px; }
[data-step-heading]:focus { outline: none; }
[data-step-heading]:focus-visible { outline: 2px solid var(--accent); outline-offset: 2px; }
.vrd-target-basis, .vrd-sbti-info {
    border: 1px solid var(--line); border-left: 3px solid #4F6D8F; border-radius: 8px;
    padding: 10px 14px; margin: 6px 0 12px; font-size: 13px; line-height: 1.55;
    background: var(--surface);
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
.vrd-dl-off { opacity: 0.55; }
.vrd-dl-hint { font-size:11px; color:var(--faint); margin:-8px 0 4px; }
/* Clickable cards: the download button is stretched invisibly over the card */
[class*="st-key-dlcard_"] { position: relative; margin: 16px 0 4px; }
[class*="st-key-dlcard_"] .vrd-dl-card {
    height: 100%; transition: border-color .15s, box-shadow .15s, transform .15s;
}
[class*="st-key-dlcard_"]:hover .vrd-dl-card {
    border-color: var(--accent); box-shadow: 0 4px 14px rgba(0,0,0,.08); transform: translateY(-1px);
}
[class*="st-key-dlcard_"] [data-testid="stMarkdownContainer"] { margin-bottom: 0; }
[class*="st-key-dlcard_"] [class*="st-key-dl_"] {
    position: absolute; inset: 0; z-index: 2; margin: 0;
}
[class*="st-key-dlcard_"] [class*="st-key-dl_"] > div,
[class*="st-key-dlcard_"] [data-testid="stDownloadButton"] { height: 100%; }
[class*="st-key-dlcard_"] [data-testid="stDownloadButton"] button {
    width: 100%; height: 100%; cursor: pointer;
    background: transparent !important; border: none !important; color: transparent !important;
    box-shadow: none !important;
}
[class*="st-key-dlcard_"] [data-testid="stDownloadButton"] button * { color: transparent !important; }
[class*="st-key-dlcard_"] [data-testid="stDownloadButton"] button:focus-visible {
    outline: 2px solid var(--accent); outline-offset: 2px; border-radius: 8px;
}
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
        '<th style="text-align:right">Gross capex</th>'
        '<th style="text-align:right">Est. incentives</th>'
        '<th style="text-align:right">Net if realised</th>'
        '<th style="text-align:right">Payback</th>'
        '<th style="text-align:right">MAC</th>'
        '</tr></thead><tbody>'
    ]
    order = ((lambda x: (x.implementation_year, x.ecm.sequence_priority)) if lp.is_de
             else (lambda x: x.simple_payback_years))
    for e in sorted(ecms, key=order):
        pb       = f"{e.simple_payback_years:.1f} yr" if e.simple_payback_years < 50 else ">50 yr"
        mac_cls  = "ecm-neg" if e.mac < 0 else "ecm-pos"
        mac_str  = f"{'−&#8288;' if e.mac < 0 else '+'}{lp.money(abs(e.mac))}"
        rows.append(
            f'<tr>'
            f'<td class="ecm-name">{e.ecm.name}'
            + (f'<br><span style="font-size:10.5px;color:#5E6B7E">{e.ecm.ecm_id[7:]} · '
               + (f'{escape(e.building.name)} · ' if multi else '')
               + (f'{e.implementation_year} · BEG {lp.money(e.beg_subsidy_eur)} · '
                  f'{e.ecm.geg_reference}' if e.building.is_germany else
                  f'{e.implementation_year} · {escape(e.building.country)} · Funding not assessed · '
                  'Local regulatory checks not assessed')
               + '</span>' if lp.is_de else "")
            + '</td>'
            f'<td>{_scope_tag_html(e.ecm.scope_impact)}</td>'
            f'<td style="text-align:right">{e.annual_co2_savings_tons:.1f}</td>'
            f'<td style="text-align:right"><b>{lp.money(e.installed_cost)}</b></td>'
            f'<td style="text-align:right">{lp.money(e.installed_cost - e.net_cost_after_incentives)}</td>'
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
                + ("Heat pumps receive 30–70% BEG funding and carry no green-fuel quota under the GModG."
                   if roadmap.portfolio.locale == Locale.DE else
                   "A federal solar credit is counted only where eligibility is established.")
            )
        return (
            "<b>What this means:</b> Deep decarbonization measures with longer paybacks. "
            "Implement after Phases 1–2 have reduced load, enabling right-sizing of equipment "
            "and improving economics."
        )
    return ""


def _budget_info(roadmap) -> tuple[float, str]:
    """Return (budget_co2_threshold, note_html) for the MAC curve.

    Both locales: the budget is a gross capital ceiling that drives the Funded Package
    (src/budget.py). The funded set is not a MAC-curve prefix (bundles, deferrals), so no
    dashed threshold is drawn; the note points to the Funded Package view."""
    fp = roadmap.funded_package
    if fp is None:
        return float("inf"), ""
    import app_budget_ui
    return float("inf"), app_budget_ui.overlay_note(fp)


def _scope_target_lines(roadmap) -> str:
    """Separate Scope 1 / Scope 2 planning-target lines (one target per scope)."""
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


def _target_basis_html(roadmap) -> str:
    """Which target the results use: the user's planning target, never an SBTi version."""
    from src.sbti_reference import target_basis
    tb = target_basis(roadmap)
    return (
        '<div class="vrd-target-basis" role="note" aria-label="Target used in these results">'
        f'<b>Target used in these results:</b> your planning target — <b>{tb["planning_target_pct"]:.0f}% '
        f'per scope</b> (Scope 1 and Scope 2 separately), {tb["base_year"]}→{tb["target_year"]}. '
        '<b>SBTi methodology applied: none.</b> '
        f'For reference, the SBTi ACA pathway (4.2%/yr linear, informational) gives '
        f'{tb["sbti_reference_pct"]:.0f}% by {tb["target_year"]}; your planning target is '
        f'{tb["comparison"]} it. V2.0 states no annual rate, so no V2.0 target is computed.'
        '</div>'
    )


def _sbti_v2_html(roadmap) -> str:
    """SBTi reference panel (informational): category, the two versions as their dated
    sources state them, barriers & levers for progress reporting, and the Category A
    ongoing-emissions schedule."""
    from html import escape
    port = roadmap.portfolio
    out = [
        '<div class="vrd-sbti-box">',
        "<h4>SBTi reference — informational</h4>",
        '<div class="note">Nothing in this panel changes the roadmap, targets or gaps above.</div>',
        f"<b>Company category:</b> {escape(sbti_required_targets(port.sbti_category))}.",
    ]

    cmp = roadmap.sbti_target_comparison
    if cmp:
        v1, v2 = cmp["v1"], cmp["v2"]
        out += [
            "<h4>Versions (dated sources)</h4>",
            '<div class="vrd-sbti-cmp">',
            f'<div class="vrd-sbti-col"><b>V1.3.1</b> — {escape(v1["status"])}<br>'
            f'{escape(v1["scope_treatment"])}. ACA reference: <b>{v1["total_required_pct"]:.0f}%</b> '
            f'by {cmp["target_year"]} ({v1["annual_rate_pct"]}%/yr, {cmp["base_year"]}→{cmp["target_year"]}).'
            f'<div class="note">{escape(v1["source"])}</div></div>',
            f'<div class="vrd-sbti-col v2"><b>V2.0</b> — {escape(v2["status"])}<br>'
            f'{escape(v2["scope_treatment"])}. Reference: not computed (no annual rate stated).'
            f'<div class="note">{escape(v2["source"])}</div></div>',
            "</div>",
        ]

    bl = roadmap.barriers_and_levers
    if roadmap.remaining_gap_tons > 0 and bl:
        def _ul(items):
            return "<ul>" + "".join(f"<li>{escape(i)}</li>" for i in items) + "</ul>"
        out += [
            "<h4>Barriers &amp; levers — for progress reporting</h4>",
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
            "<h4>Ongoing-emissions responsibility (Category A, CNZS V2.0 Chapter 6)</h4>",
            f"Based on {src} of <b>{ns['footprint_tons']:,.0f} tCO₂e</b>:",
            "<ul>",
            f"<li>at least <b>{ns['target_2035_tons']:,.0f} tCO₂e</b> in 2035 (1%)</li>",
            f"<li><b>~{ns['target_2040_tons']:,.0f} tCO₂e</b> in 2040 (on the linear line)</li>",
            f"<li><b>{ns['target_nz_tons']:,.0f} tCO₂e</b> (100% of residual emissions) by {ns['net_zero_year']}</li>",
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
            f'<b>Planning target achieved.</b> Your roadmap meets your '
            f'{roadmap.portfolio.target_reduction_pct:.0f}% planning target separately for '
            'Scope 1 and Scope 2.'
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
        'Gaps are measured against your planning target. CNZS V2.0 requires progress reporting and '
        'an End-of-Cycle assessment at the end of each target cycle (Chapter 5) — the barriers &amp; '
        'levers below support that report.'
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
            ecm.installed_cost if ecm else 0,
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
            f"Gross capex: {cur}%{{customdata[4]:,.0f}}<br>"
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
        annotation_text=f"{roadmap.portfolio.target_reduction_pct:.0f}% planning target: {target:,.0f} t",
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
    """Executive memo PDF (see src/output/pdf_exec_memo.py)."""
    from src.output.pdf_exec_memo import generate_exec_memo
    return generate_exec_memo(roadmap, output_path)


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


def _procurement_button(rm, view: str, key: str) -> None:
    """'Use this scenario in RE Procurement': stores the scenario's post-retrofit grid
    demand (src/procurement_handoff.py) and opens the RE Procurement page."""
    from src.procurement_handoff import HANDOFF_KEY, build_handoff
    # Cached per view; the stored roadmap object is compared by identity, so a re-run
    # (a new roadmap object) always recomputes.
    cache = st.session_state.setdefault("_handoff_cache", {})
    if view not in cache or cache[view][0] is not rm:
        try:
            cache[view] = (rm, build_handoff(rm, view))
        except Exception as exc:          # never block the results page
            st.caption(f"RE procurement handoff not available for this scenario: {exc}")
            return
    h = cache[view][1]
    t = h["totals"]
    txt = f"Post-retrofit electricity demand: **{t['post_retrofit_grid_demand_kwh']:,} kWh/yr**"
    if t["onsite_generation_kwh"]:
        txt += (f" · forecast grid imports after on-site generation: **{t['net_grid_demand_kwh']:,} kWh/yr** "
                f"({t['onsite_generation_kwh']:,} kWh/yr self-used)")
    c_txt, c_btn = st.columns([3, 2], vertical_alignment="center")
    c_txt.markdown(f"{txt}  \n<span style='font-size:12px'>Scenario {h['scenario_id']} · "
                   "annual figures</span>", unsafe_allow_html=True)
    if c_btn.button("Use this scenario in RE Procurement", key=key, width="stretch"):
        st.session_state[HANDOFF_KEY] = app_scenarios_ui.live_handoff(st.session_state, h)
        st.switch_page("views/impact_ppa.py")


# ─────────────────────────────────────────────────────────────────────
# Page config + CSS
# ─────────────────────────────────────────────────────────────────────

st.set_page_config(
    page_title="Veridis — Decarbonization Roadmap",
    page_icon="🌱",
    layout="centered",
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
    # Persisted so Step 2's "Analyze" knows a CSV was uploaded on Step 1
    "input_mode":       "Manual entry — single building",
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
    "bld_pond":         False,
    # Step 2 — targets & budget
    "tgt_pct":          50,
    "tgt_base":         2024,
    "tgt_year":         2035,
    "tgt_budget":       "Low + medium-cost measures (default)",
    "us_budget_mode":   "none",
    "us_capital_budget": None,
    "us_budget_phases": "Phase 1 only (near-term, default)",
    "tgt_re":           "Yes — solar PV, battery storage, and RE procurement",
    "tgt_elec":         "Yes — heat pumps (ASHP, GSHP, HPWH)",
    "tgt_discount":     6.0,
    "sbti_cat":         "Category A",
    "sbti_nz":          2050,
    "sbti_s3":          0,
}
_DEFAULTS.update(DE_DEFAULTS)
_DEFAULTS.update(EU_DEFAULTS)
_DEFAULTS.update(app_finance_ui.FINANCE_DEFAULTS)
for _k, _v in _DEFAULTS.items():
    if _k not in st.session_state:
        st.session_state[_k] = _v
    else:
        # Re-assigning keeps a widget's value after the step that renders it is left;
        # otherwise Streamlit drops it and the analysis silently uses the defaults.
        st.session_state[_k] = st.session_state[_k]
# The app router (app_decarb.py) re-asserts these on every run, so entered values
# survive while the user is on the other page.
st.session_state.setdefault("_persist_keys", set()).update(_DEFAULTS)
st.session_state["_roadmap_form_keys"] = sorted(_DEFAULTS)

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
        "The full roadmap is always shown — an optional gross capital budget adds a Funded "
        "Package view next to it, never a filter.<br>"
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
_bar  = f'<nav class="vrd-steps" aria-label="Roadmap steps" data-step="{_step}">'
for _i, _label in enumerate(_STEPS):
    _cls = "active" if _i == _step else ("done" if _i < _step else "")
    if _i == _step:   # the current step's heading: focused when the step changes
        _bar += (f'<div class="vrd-step {_cls}" role="heading" aria-level="2" aria-current="step" '
                 f'tabindex="-1" data-step-heading="{_step}" '
                 f'aria-label="Step {_i + 1} of {len(_STEPS)}: {_label.split(". ", 1)[1]}">{_label}</div>')
    else:
        _bar += f'<div class="vrd-step {_cls}">{_label}</div>'
_bar += "</nav>"
st.markdown(_bar, unsafe_allow_html=True)

# On the run where the step changes (Next, Back, Analyze, New analysis), bring the new
# step's heading to the top and focus it. Other reruns emit nothing, so scroll is kept.
if S.get("_rendered_step") not in (None, _step):
    app_nav_ui.focus_heading(f'[data-step-heading="{_step}"]', nonce=f"step-{_step}")
S["_rendered_step"] = _step


# ═════════════════════════════════════════════════════════════════════
# STEP 1 — Building data
# ═════════════════════════════════════════════════════════════════════

if _step == 0:
    st.radio("Workflow", [Locale.US.value, Locale.DE.value], key="locale", horizontal=True)
    _fh("United States, or Europe. In Europe, Germany is fully localised; other countries "
        "run engineering screening with site-supplied data. Interface language: English.")
_is_de = S.get("locale") == Locale.DE.value
# European site outside Germany entered by hand → engineering screening form
_eu_screen = _is_de and app_eu_ui.is_screening_single(S, de_ui.is_portfolio_mode(S))

if _step == 0 and _is_de:

    st.radio("How would you like to enter data?", de_ui.INPUT_MODES, horizontal=True,
             key="de_input_mode", label_visibility="collapsed")
    if not de_ui.is_portfolio_mode(S):
        app_eu_ui.render_country_select(S, _fh)
    _eu_screen = app_eu_ui.is_screening_single(S, de_ui.is_portfolio_mode(S))
    if _eu_screen:
        _cn = app_eu_ui.country(app_eu_ui.selected_country(S)).name
        _card_header(
            f"Site information — {_cn} (engineering screening)",
            "Units in m² and kWh. Tariffs, emission factors, installed costs and yields come "
            "from you, with sources. German grants, heat planning, benchmarks and defaults are "
            "not applied. Funding not assessed · Local regulatory checks not assessed.",
        )
    else:
        _card_header(
            "Building information — Germany" if not de_ui.is_portfolio_mode(S)
            else "Portfolio — Europe",
            "Units in m², kWh and €. The PLZ sets the DIN V 18599 climate zone and runs the "
            "Wärmeplan check, which decides the heating pathway."
            if not de_ui.is_portfolio_mode(S) else
            "One row per site. Rows without a country use the portfolio default, else Germany. "
            "German rows run the localised workflow; other European rows run engineering "
            "screening with their own tariffs, factors and costs.",
        )
    st.markdown("<hr class='vrd-hr'>", unsafe_allow_html=True)
    if de_ui.is_portfolio_mode(S):
        de_ui.render_portfolio_upload(S, _tip, _fh)
    elif _eu_screen:
        app_eu_ui.render_screening_form(S, _section, _fh)
    else:
        de_ui.render_building_form(S, _section, _fh)

    st.markdown("<br>", unsafe_allow_html=True)
    _n_left, _n_right = st.columns([4, 1])
    with _n_right:
        if st.button("Next →", type="primary", key="btn_next_1_de", width="stretch"):
            _errs = app_eu_ui.validate(S) if _eu_screen else de_ui.validate(S)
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

        st.checkbox("The site has a pond or basin confirmed suitable for floating solar", key="bld_pond")
        _fh("Floating solar is considered only if this is ticked and high-cost measures are allowed. "
            "Its size is an estimate, not based on the pond's area.")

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
        _sample = os.path.join(_ROOT, "examples", "sample_portfolio.csv")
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
            "<code>name</code>, <code>type</code>, <code>state</code>, <code>zip</code>, "
            "<code>area_sf</code>, <code>elec_kwh</code><br>"
            "<b>Optional (improve accuracy):</b> "
            "<code>gas_therms</code>, <code>climate_zone</code> (otherwise detected from the ZIP), "
            "<code>city</code>, <code>floors</code>, <code>year_built</code>, <code>elec_rate</code>, "
            "<code>gas_rate</code>, <code>demand_kw</code>, <code>demand_charge</code>, "
            "<code>hvac_type</code>, <code>hvac_age</code>, <code>lighting</code>, <code>has_bms</code>, <code>has_pond</code><br>"
            "<b>Values:</b> state as full name or code (PA); <code>hvac_type</code> = chiller · boiler · "
            "RTU · heat pump · VRF · other; <code>lighting</code> = fluorescent · mixed · LED · HID"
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
            from src.portfolio_csv import parse_portfolio_csv
            _res = parse_portfolio_csv(_uploaded.getvalue(), BudgetTier.MODERATE)
            if _res.errors:
                S.csv_buildings = None
                st.error(f"{len(_res.errors)} problem(s) in {_uploaded.name} — fix them and "
                         "re-upload. Nothing was imported.")
                from html import escape as _esc
                st.markdown(
                    '<div class="vrd-gap-close">'
                    + "<br>".join(_esc(str(_e)) for _e in _res.errors[:40])
                    + (f"<br>… and {len(_res.errors) - 40} more" if len(_res.errors) > 40 else "")
                    + "</div>",
                    unsafe_allow_html=True,
                )
            else:
                _blds = _res.buildings
                S.csv_buildings = _blds
                st.success(f"✓ Loaded {len(_blds)} building(s) from {_uploaded.name}")
                for _w in _res.warnings:
                    st.warning(_w)
                st.dataframe(
                    [
                        {
                            "Name":    b.name,
                            "Type":    b.building_type.value,
                            "Area":    f"{b.gross_area_sf:,.0f} sf",
                            "State":   b.state,
                            "ZIP":     b.zip_code,
                            "CZ":      b.climate_zone.value,
                            "Elec":    f"{b.electricity_kwh:,.0f} kWh",
                            "Gas":     f"{b.natural_gas_therms:,.0f} therms",
                        }
                        for b in _blds
                    ],
                    width="stretch",
                    hide_index=True,
                )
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
            from src.portfolio_csv import _STATES as _US_STATES
            if _portfolio_mode and not S.csv_buildings:
                st.error("Please upload a portfolio CSV before continuing.")
            elif not _portfolio_mode and S.get("bld_state", "").strip().lower() not in _US_STATES:
                st.error(f"'{S.get('bld_state', '')}' is not a US state — enter the full name or "
                         "two-letter code (e.g. Pennsylvania or PA). It sets the eGRID emission factor.")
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
        "<b>full roadmap regardless of budget</b> — an optional capital budget adds a Funded "
        "Package view next to it, never a filter.",
    )

    _budget_labels = de_ui.BUDGET_LABELS_DE if _is_de else _BUDGET_LABELS
    if S.get("tgt_budget") not in _budget_labels:
        S["tgt_budget"] = _budget_labels[1]
    _cur = profile_for(Locale.DE if _is_de else Locale.US).currency
    _tip(
        "<b>Budget as overlay, not filter:</b> All three phases are always shown. With a capital "
        "budget, a separate <b>Funded Package</b> view shows which measures fit (gross cost, "
        "cheapest abatement first, complete prerequisite bundles), what is deferred and why, and "
        "the savings of that package alone. Estimated BEG/iSFP grants are shown separately."
        if _is_de else
        "<b>Budget as overlay, not filter:</b> All three phases are always shown. With a capital "
        "budget, a separate <b>Funded Package</b> view shows which measures fit (gross cost, "
        "cheapest abatement first, complete prerequisite bundles), what is deferred and why, and "
        "the savings of that package alone. Estimated utility rebates and any federal solar credit are "
        "shown separately."
    )

    # ── Targets ──────────────────────────────────────────────────────
    _section("Emissions target")
    _t1, _t2, _t3 = st.columns(3)

    with _t1:
        st.number_input(
            "Your planning target — reduction per scope (%)",
            min_value=10, max_value=100, step=5,
            key="tgt_pct",
        )
        _fh(
            "Your own target. The analysis measures every target, 'achieved' figure and gap "
            "against it, separately for Scope 1 and Scope 2. It is not derived from an SBTi "
            "methodology — compare it with the SBTi reference below."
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
        _bmode, _bamt, _bphases = app_budget_ui.budget_keys(_is_de)
        _bcur, _bsym = ("EUR", "€") if _is_de else ("USD", "$")

        def _budget_mode_changed(amt_key=_bamt, mode_key=_bmode, cur=_bcur):
            # First switch to "Set a gross budget": start from an editable example amount
            # (an empty box leaves Streamlit's −/+ steppers disabled, which reads as locked).
            if S[mode_key] == app_budget_ui.BUDGET_SET and S.get(amt_key) is None:
                S[amt_key] = app_budget_ui.BUDGET_EXAMPLE[cur]

        st.radio(
            "Investment budget",
            [app_budget_ui.BUDGET_NONE, app_budget_ui.BUDGET_SET],
            key=_bmode, horizontal=True, on_change=_budget_mode_changed,
            format_func={app_budget_ui.BUDGET_NONE: "No budget limit",
                         app_budget_ui.BUDGET_SET: f"Set a gross budget ({_bcur})"}.get,
        )
        _no_limit = S[_bmode] == app_budget_ui.BUDGET_NONE
        st.number_input(
            f"Gross capital budget ({_bcur}, {_bsym})",
            min_value=0.0, step=10_000.0 if _is_de else 25_000.0, format="%.0f",
            key=_bamt, disabled=_no_limit,
            placeholder=f"Type an amount, e.g. {app_budget_ui.BUDGET_EXAMPLE[_bcur]:,.0f}",
        )
        st.selectbox("Budget covers", app_budget_ui.BUDGET_PHASE_LABELS, key=_bphases,
                     disabled=_no_limit)
        if _no_limit:
            _fh(
                "The amount and phase boxes are disabled because <b>No budget limit</b> is "
                "selected: the analysis shows the full technical roadmap only. Choose <b>Set a "
                "gross budget</b> to type an amount; any amount entered before is kept."
            )
        else:
            _fh(
                "Gross installed-cost ceiling before "
                + ("grants. " if _is_de else "incentives. ")
                + "Type the amount directly or use −/+. A Funded Package view then shows what "
                "fits (cheapest abatement first, complete prerequisite bundles) next to the full roadmap."
            )
        if not _is_de:
            st.selectbox("Measure scope", _budget_labels, key="tgt_budget")
            _fh("Which measure cost tiers the technical roadmap considers. Independent of "
                "the capital budget.")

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
            "Rooftop solar PV cuts Scope 2 emissions. A federal tax credit is counted only if the "
            "project facts below support it."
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
            "Used for NPV over each measure's useful life. "
            "Typical corporate hurdle rates range from 6–12%."
        )

    _section("Carbon cost")
    app_finance_ui.render_carbon_inputs(S, european=_is_de, germany=_is_de and not _eu_screen, fh=_fh)

    if not _is_de:
        _section("Federal solar credit")
        app_finance_ui.render_federal_inputs(S, _fh)

    # ── SBTi reference (informational) ───────────────────────────────
    _section("SBTi reference — informational")
    _tgt_base_val = int(S.get("tgt_base", 2024))
    _tgt_year_val = int(S.get("tgt_year", 2035))
    _sv = calculate_sbti_targets(_tgt_base_val, _tgt_year_val)
    _v1, _v2 = _sv["v1"], _sv["v2"]
    st.markdown(
        f'<div class="vrd-sbti-info" role="note" aria-label="SBTi versions, informational">'
        f'<b>Informational — not applied.</b> {escape(_sv["informational"])} '
        f'The analysis has no SBTi version setting.</div>'
        f'<div class="vrd-sbti-cmp">'
        f'  <div class="vrd-sbti-col">'
        f'    <b>V1.3.1</b> — {escape(_v1["status"])}<br>'
        f'    {escape(_v1["ambition_rule"])}. {escape(_v1["scope_treatment"])}. '
        f'    {escape(_v1["base_year_rule"])}; {escape(_v1["timeframe_rule"])}.<br>'
        f'    Reference: <b>{_v1["total_required_pct"]:.0f}%</b> by {_tgt_year_val} '
        f'    ({_v1["annual_rate_pct"]}%/yr ACA × {max(_tgt_year_val - _tgt_base_val, 0)} yrs).'
        f'    <div style="font-size:11px;color:#8C97A6">{escape(_v1["source"])}</div>'
        f'  </div>'
        f'  <div class="vrd-sbti-col v2">'
        f'    <b>V2.0</b> — {escape(_v2["status"])}<br>'
        f'    {escape(_v2["scope_treatment"])}. {escape(_v2["base_year_rule"])}; '
        f'    {escape(_v2["timeframe_rule"])}.<br>'
        f'    Reference: <b>not computed</b> — the transition guide states no annual rate.'
        f'    <div style="font-size:11px;opacity:0.8">{escape(_v2["source"])}</div>'
        f'  </div>'
        f'</div>',
        unsafe_allow_html=True,
    )
    _fh("The settings below feed only the SBTi panel on the results page (company category "
        "and the Category A ongoing-emissions schedule). They do not change the roadmap, the "
        "targets or the gaps.")

    st.markdown("<div style='height:10px'></div>", unsafe_allow_html=True)
    _s1, _s2, _s3 = st.columns(3)

    with _s1:
        st.selectbox(
            "Company category",
            ["Category A", "Category B"],
            key="sbti_cat",
        )
        _fh(
            "Display only. CNZS V2.0 sets the category from emissions, financials and geographic "
            "location (Section B.3, Table 2). Category A: ongoing-emissions responsibility from "
            "2035 and third-party limited assurance."
        )

    with _s2:
        st.number_input(
            "Net-zero target year",
            min_value=2040, max_value=2075, step=1,
            key="sbti_nz",
        )
        _fh("Display only. Category A: end of the ongoing-emissions line (at least 1% in 2035, "
            "rising linearly to 100% of residual emissions by this year — CNZS V2.0, Chapter 6).")

    with _s3:
        st.number_input(
            "Scope 1–3 footprint (tCO₂e/yr)",
            min_value=0, max_value=10_000_000, step=1_000,
            key="sbti_s3",
        )
        _fh(
            "Display only: sizes the Category A ongoing-emissions schedule. "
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
                elif _eu_screen:
                    _buildings = [app_eu_ui.build_screening_building(S, _budget_tier)]
                    _client    = _buildings[0].name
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
                        state            = _US_STATES_NORM.get(S.get("bld_state", "").strip().lower(),
                                                               S.get("bld_state", "Pennsylvania")),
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
                        has_solar_pond   = bool(S.get("bld_pond", False)),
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
                    carbon_cost_enabled  = bool(S.get("de_carbon_on", True)) if _is_de else True,
                    internal_carbon      = app_finance_ui.internal_carbon_from_state(S, _is_de),
                    federal_solar        = None if _is_de else app_finance_ui.federal_solar_from_state(S),
                    capital_budget       = app_budget_ui.capital_budget_from_state(S, _is_de),
                    budget_phases        = app_budget_ui.BUDGET_PHASES_OF.get(
                        S.get("de_budget_phases" if _is_de else "us_budget_phases"), 1),
                    default_country      = (app_eu_ui.default_country_code(S)
                                            if _is_de and de_ui.is_portfolio_mode(S) else None),
                    fx_rates             = app_eu_ui.fx_rates_from_state(S) if _eu_screen else [],
                )

                with st.spinner("Analyzing building…"):
                    S.roadmap = run_decarb_analysis(_portfolio)
                app_scenarios_ui.roadmap_calculated(S, _portfolio)
                S.pop("_scenario_saved", None)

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

    _scr0 = _bd0.get("workflow") == "eu_screening"
    _all_de = all(d.get("workflow", "de") == "de" for d in _rm.locale_details["buildings"])
    _card_header(
        "Energy baseline — " + ("Germany" if _all_de else
                                app_eu_ui.country(_bd0["country"]).name if len(_rm.portfolio.buildings) == 1
                                else "Europe"),
        "Modelled final and primary energy per m², a benchmark band against the GModG "
        "reference building, and the Scope 1 / Scope 2 split." if _all_de else
        "Modelled final energy per m² and the Scope 1 / Scope 2 split. Benchmarks, funding and "
        "local regulatory checks are shown only where the site's country is covered.",
    )
    st.markdown(app_eu_ui.excluded_sites_html(_rm), unsafe_allow_html=True)
    with st.expander("Country and assessment coverage",
                     expanded=not _rm.locale_details["coverage_summary"]["complete"]):
        st.markdown(app_eu_ui.coverage_panel_html(_rm), unsafe_allow_html=True)
    _multi = len(_rm.portfolio.buildings) > 1
    if _multi:
        _area_all = sum(b.area_m2 for b in _rm.portfolio.buildings)
        _final_all = sum(n.final_energy_kwh for n in _rm.normalized_buildings)
        _section(f"Portfolio — {len(_rm.portfolio.buildings)} buildings")
        st.dataframe(de_ui.portfolio_baseline_rows(_rm, _lp.money), width="stretch", hide_index=True)
        _fh("* Benchmark bands on non-residential buildings are for benchmarking only — German "
            "non-residential Energieausweise have no class. EPBD MEPS shows a finding only where "
            "a national threshold and the building's certificate support it; otherwise 'Verify'.")
        _bds = _rm.locale_details["buildings"]
        _n_find = sum(1 for d in _bds if d["meps"].is_finding)
        _interp(
            f"<b>What this means:</b> The portfolio averages <b>{_final_all / _area_all:,.0f} "
            f"kWh/(m²·a)</b> modelled final energy across {_area_all:,.0f} m². "
            + (f"<b>{_n_find} of {len(_bds)}</b> buildings have an EPBD MEPS finding backed by a "
               "national threshold and their certificate. " if _n_find else
               "No building has an EPBD MEPS finding: no national threshold is in force and/or "
               "certificates are missing — see what to verify on the roadmap. ")
            + "Each building's heating pathway is shown with its basis (verified designation or "
            "scenario assumption) on the roadmap."
        )
    elif _scr0:
        st.markdown(app_eu_ui.screening_site_html(_bd0, _lp.money), unsafe_allow_html=True)
    else:
        st.markdown(de_ui.epc_benchmark_html(_norm, _bd0), unsafe_allow_html=True)
    _age = date.today().year - _bld0.year_built
    if not _multi and _scr0: _interp(
        f"<b>What this means:</b> A {_age}-year-old {_bld0.building_type.value.lower()} at "
        f"{_norm.final_eui_kwh_m2:,.0f} kWh/(m²·a) modelled final energy, using your tariffs and "
        "emission factors. Benchmarks not assessed for this country. Funding not assessed. "
        "Local regulatory checks not assessed."
    )
    if not _multi and not _scr0: _interp(
        f"<b>What this means:</b> A {_age}-year-old {de_ui.BUILDING_TYPE_DE.get(_bld0.building_type, _bld0.building_type.value)} "
        f"at {_norm.final_eui_kwh_m2:,.0f} kWh/(m²·a) modelled final energy falls in benchmark "
        f"band <b>{_norm.epc_class}</b>. {escape(_bd0['meps'].headline)} Heating is the dominant "
        "end use in German buildings, so the roadmap prioritises heating optimisation, the "
        "envelope, and the heating system. Heating pathway basis: "
        f"{escape(_bd0['heat_planning']['pathway_basis'])}"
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
            f"incl. {_lp.money(sum(n.co2_levy_eur for n in _rm.normalized_buildings))} CO₂ cost added to tariffs · "
            f"{_lp.money(_rm.baseline_cost / sum(b.area_m2 for b in _rm.portfolio.buildings), 2)}/m²",
        ),
        (
            str(len(_rm.all_ecms)),
            "Measures in the roadmap",
            (f"{len(_rm.portfolio.buildings)} buildings · "
             f"{len({n.din_zone for n in _rm.normalized_buildings if n.din_zone})} DIN climate zone(s)"
             + ("" if _all_de else " · incl. engineering screening"))
            if _multi else (f"From 36 German measures · DIN zone {_norm.din_zone}" if not _scr0
                            else "36 measure models · engineering screening"),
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
    _multi_us = len(_rm.portfolio.buildings) > 1
    if (_rm.locale_details or {}).get("coverage"):
        with st.expander("Country and assessment coverage", expanded=False):
            st.markdown(app_eu_ui.coverage_panel_html(_rm), unsafe_allow_html=True)
    # Portfolio end-use mix: sum of each building's breakdown (absolute kBtu)
    _eu_all: dict = {}
    for _n in _rm.normalized_buildings:
        for _k, _v in _n.estimated_end_use_breakdown.items():
            _eu_all[_k] = _eu_all.get(_k, 0.0) + _v

    _card_header(
        "Energy baseline",
        "How your building performs today compared to similar buildings, "
        "with Scope 1 and Scope 2 emissions breakdown.",
    )

    # ── Portfolio table (several buildings) ───────────────────────────
    if _multi_us:
        _section(f"Portfolio — {len(_rm.portfolio.buildings)} buildings")
        st.dataframe([
            {
                "Building": b.name,
                "Type": b.building_type.value,
                "Climate zone": b.climate_zone.value.split(" —")[0],
                "Site EUI (kBtu/sf)": n.site_eui,
                "CBECS median": n.cbecs_median_eui,
                "vs median": f"{n.eui_vs_median_pct:+.0f}%",
                "tCO₂e": round(n.total_co2_tons),
                "Energy cost": f"${n.total_energy_cost:,.0f}",
            }
            for b, n in zip(_rm.portfolio.buildings, _rm.normalized_buildings)
        ], width="stretch", hide_index=True)
        _above = [b.name for b, n in zip(_rm.portfolio.buildings, _rm.normalized_buildings)
                  if n.eui_vs_median_pct > 25]
        _interp(
            f"<b>What this means:</b> {len(_above)} of {len(_rm.portfolio.buildings)} buildings use "
            "more than 25% above the CBECS 2018 median for their type"
            + (f" ({', '.join(_above)}) — the strongest candidates for early investment." if _above else ".")
            + " Each building is matched to measures for its own type and climate zone."
        )

    # ── EUI benchmark widget ──────────────────────────────────────────
    if _norm and not _multi_us:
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
            (f"{len(_rm.portfolio.buildings)} buildings · "
             f"{len({b.climate_zone for b in _rm.portfolio.buildings})} climate zone(s)")
            if _multi_us else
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

        _eu_fig, _merged_cats = _end_use_bar(_eu_fractions(_eu_all))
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
        _bd = _eu_fractions(_eu_all)
        _top_cat = max(_bd, key=_bd.get)
        _top_pct = round(_bd[_top_cat] * 100)
        _top_name = _EU_DISPLAY.get(_top_cat, _top_cat.replace("_", " "))
        _interp(
            f"<b>What this means:</b> {_top_name} is your largest end-use at ~{_top_pct}% "
            "of site energy"
            + (" across the portfolio. " if _multi_us else
               f" — typical for a {_bld0.building_type.value.lower()} in "
               f"climate zone {_bld0.climate_zone.value[:2]}. ")
            + 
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
    if (_rm.locale_details or {}).get("coverage"):
        with st.expander("Country and assessment coverage",
                         expanded=not _rm.locale_details["coverage_summary"]["complete"]
                         and _lp.is_de):
            st.markdown(app_eu_ui.coverage_panel_html(_rm), unsafe_allow_html=True)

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
    _fc = carbon.full_case(_rm)
    _gap_pct = _rm.remaining_gap_pct
    _achieved_val = (
        f'<span style="color:#2A7F6F">{_rm.total_co2_reduction_pct:.1f}%</span>'
        if _rm.remaining_gap_tons <= 0
        else f'<span style="color:#8C6D1F">{_rm.total_co2_reduction_pct:.1f}%</span>'
    )
    _section("Funding decision: full technical roadmap")
    _metrics_row(app_finance_ui.capex_cards(
        _fc, _lp.money, app_eu_ui.incentive_note(_rm, _lp) + ". Estimates, not approvals.",
        "Installed cost before any incentive. A gross budget is tested against gross capex."))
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
        (app_finance_ui.years(_fc.payback()), "Simple payback", app_finance_ui.payback_text(_fc)),
        (
            _lp.money(_fc.npv),
            "NPV over measure lives",
            f"Savings {_lp.money(_fc.annual)} in year 1"
            + (f", incl. {_lp.money(_fc.annual_reg)} CO₂ cost avoided" if round(_fc.annual_reg) else ""),
        ),
    ])

    # ── Budget overlay note ───────────────────────────────────────────
    _budget_co2, _budget_note = _budget_info(_rm)
    if _budget_note:
        st.markdown(f'<div class="vrd-budget-note">{_budget_note}</div>',
                    unsafe_allow_html=True)

    if _rm.funded_package is not None:
        app_budget_ui.render_funded_package(
            _rm, actions=lambda: _procurement_button(_rm, "funded_package", "btn_proc_funded"))

    app_finance_ui.render_reconciliation(_rm, _lp.money)
    if _rm.portfolio.locale != Locale.DE:
        app_finance_ui.render_federal_results(_rm, _lp.money)
    app_scenarios_ui.save_panel(S, _rm, "save4")

    # ── Gap closure ───────────────────────────────────────────────────
    st.markdown(_target_basis_html(_rm), unsafe_allow_html=True)
    st.markdown(_gap_html(_rm), unsafe_allow_html=True)
    st.markdown(_sbti_v2_html(_rm), unsafe_allow_html=True)
    if _lp.is_de:
        st.markdown(app_eu_ui.excluded_sites_html(_rm), unsafe_allow_html=True)
        if len(_rm.portfolio.buildings) == 1 and \
                _rm.locale_details["buildings"][0].get("workflow") == "eu_screening":
            st.markdown(app_eu_ui.screening_site_html(_rm.locale_details["buildings"][0], _lp.money),
                        unsafe_allow_html=True)
        elif len(_rm.portfolio.buildings) == 1:
            st.markdown(de_ui.regulatory_panel_html(_rm, _lp.money), unsafe_allow_html=True)
        else:
            _section("Heat planning, heating law (GModG) and EPBD — by building")
            with st.container():
                for _bd, _html in zip(_rm.locale_details["buildings"],
                                      de_ui.regulatory_panels(_rm, _lp.money)):
                    _gen = _bd["heat_generator"]
                    if _bd.get("workflow") == "eu_screening":
                        with st.expander(f"{_bd['building']}  ·  {app_eu_ui.country(_bd['country']).name}"
                                         "  ·  engineering screening  ·  Funding not assessed  ·  "
                                         "Local regulatory checks not assessed"):
                            st.markdown(app_eu_ui.screening_site_html(_bd, _lp.money),
                                        unsafe_allow_html=True)
                        continue
                    with st.expander(
                        f"{_bd['building']}  ·  Benchmark {_bd['epc_before']} → {_bd['epc_after']} "
                        f"with PV / {_bd['epc_after_no_pv']} without  ·  "
                        + (f"{_gen[7:]} in {_bd['heat_generator_year']}" if _gen else "no heating change")
                        + f"  ·  BEG {_lp.money(_bd['beg_total_eur'])}"
                    ):
                        st.markdown(_html, unsafe_allow_html=True)

    st.markdown("<hr class='vrd-hr'>", unsafe_allow_html=True)

    # ── Phase cards ───────────────────────────────────────────────────
    for _ph in _rm.phases:
        _pfc = carbon.financial_case(_ph.ecms, _rm.portfolio)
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
            f"{len(_ph.ecms)} ECMs  ·  {_lp.money(_pfc.gross)} gross capex  ·  "
            f"{_lp.money(_pfc.incentives)} est. incentives  ·  {_lp.money(_pfc.net)} net if realised".replace("$", r"\$"),
            expanded=(_ph.phase_number == 1),
        ):
            st.caption(f"Simple payback {app_finance_ui.years(_pfc.payback())} "
                       f"{app_finance_ui.payback_text(_pfc)}  ·  {_scope_summary}".replace("$", r"\$"))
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
        + _lp.carbon_price_note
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
        else "Planning target achieved."
    )
    _interp(
        "<b>How to read this:</b> Phase 1 mainly cuts Scope 2 (lighting, controls). "
        "Phase 2 envelope measures reduce both scopes. "
        f"Phase 3 electrification dramatically shrinks Scope 1 — {_lp.scope1_label} shifts to electricity. "
        f"The dashed red line is your {_rm.portfolio.target_reduction_pct:.0f}% target "
        f"({_target_t:,.0f} tCO₂e). "
        f"Final year: {_final_t:,.0f} t — {_gap_note}"
    )

    # ── RE procurement handoff (full roadmap) ─────────────────────────
    _section("RE procurement — full roadmap")
    _procurement_button(_rm, "full_roadmap", "btn_proc_full")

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

    # ── Download cards: each card is the download button itself ─────────
    def _render_file(make, suffix: str) -> bytes:
        """Write a deliverable to a temp file via make(path) and return its bytes."""
        with tempfile.NamedTemporaryFile(suffix=suffix, delete=False) as _t:
            _path = _t.name
        try:
            make(_path)
            with open(_path, "rb") as _f:
                return _f.read()
        finally:
            if os.path.exists(_path): os.unlink(_path)

    def _download_card(key, icon, name, kind, badge, make, suffix, file_name, mime,
                       badge_cls=""):
        """A preview card that downloads its file when clicked. The real
        st.download_button is stretched transparently over the card (CSS
        .st-key-dlcard_*), so it stays keyboard-focusable and screen-readable."""
        card = (f'<div class="vrd-dl-card">'
                f'<div class="vrd-dl-icon">{icon}</div>'
                f'<div class="vrd-dl-name">{name}</div>'
                f'<div class="vrd-dl-type">{kind}</div>'
                f'<div class="vrd-dl-badge {badge_cls}">{badge}</div>'
                f'</div>')
        try:
            data = _render_file(make, suffix)
        except Exception as _e:
            st.markdown(card.replace("vrd-dl-card", "vrd-dl-card vrd-dl-off", 1),
                        unsafe_allow_html=True)
            st.caption(f"Could not generate {name.lower()}: {_e}")
            return
        with st.container(key=f"dlcard_{key}"):
            st.markdown(card, unsafe_allow_html=True)
            st.download_button(f"Download {name} ({badge})", data, file_name=file_name,
                               mime=mime, key=f"dl_{key}", width="stretch")

    _cur = profile_for(_rm.portfolio.locale).currency
    _dl0, _dl1, _dl2, _dl3, _dl4 = st.columns(5)
    with _dl0:
        _download_card("memo", "📄", "Executive memo", "2-page board summary", "PDF",
                       lambda p: _generate_exec_memo(_rm, p), ".pdf",
                       f"{_slug}_exec_memo.pdf", "application/pdf")
    with _dl1:
        _download_card("mac", "📈", "MAC curve", "Marginal abatement cost chart", "PNG",
                       lambda p: generate_mac_curve(
                           _rm.all_ecms, p, title=f"{_rm.portfolio.client_name} — MAC Curve",
                           currency=_cur),
                       ".png", f"{_slug}_mac_curve.png", "image/png")
    with _dl2:
        _download_card("glide", "📉", "Glide path", "Scope 1+2 stacked trajectory", "PNG",
                       lambda p: generate_glide_path(
                           _rm, p,
                           title=f"{_rm.portfolio.client_name} — Decarbonization Glide Path"),
                       ".png", f"{_slug}_glide_path.png", "image/png")
    with _dl3:
        _download_card("xlsx", "📊", "Full workbook", "Decision summary + supporting tabs", "Excel",
                       lambda p: generate_decarb_workbook(_rm, p), ".xlsx",
                       f"{_slug}_decarb_roadmap.xlsx",
                       "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
                       badge_cls="xl")
    with _dl4:
        from src.scenario import scenario_json as _scenario_json

        def _write_scenario(p):
            with open(p, "w", encoding="utf-8") as _f:
                _f.write(_scenario_json(_rm))
        _download_card("scenario", "🧭", "Scenario file", "Country, location, sources, coverage",
                       "JSON", _write_scenario, ".json", f"{_slug}_scenario.json",
                       "application/json")
    st.markdown('<div class="vrd-dl-hint">Click a card to download the file.</div>',
                unsafe_allow_html=True)

    app_scenarios_ui.save_panel(S, _rm, "save5")

    # ── Workbook tab guide ────────────────────────────────────────────
    st.markdown('<div class="vrd-dl-section">What\'s in the workbook</div>',
                unsafe_allow_html=True)
    if _rm.portfolio.locale == Locale.DE:
        _metrics_row([
            ("Live model", "Formulas, not a snapshot",
             "Change a rate or the CO₂ price on the Assumptions sheet and the financial results update"),
            ("Traceable", "Phase sheets + Cash Flows",
             "Per-fuel kWh → CO₂, € savings, BEG, payback, NPV, IRR, MAC · cost reference per measure"),
            ("Charts", "MAC Chart · Glide Path Chart",
             "Native Excel charts on the workbook's own data, incl. the informational SBTi reference pathway"),
        ])
    else:
        _metrics_row([
            ("Tab 1", "Executive Summary",
             "One-page decision summary: funded package (or proposed first phase) vs full roadmap, "
             "what to do next"),
            ("Chart tabs", "MAC Chart · Glide Path Chart",
             "MAC by measure with cumulative abatement · baseline, planning target, funded and full "
             "trajectories"),
            ("Supporting tabs", "Targets · Buildings · Phases · MAC data · Trajectory · Financials",
             "Every ECM with costs, payback, IRR and cost reference · audit-ready assumptions"),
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

        + ("<b>Printing the workbook:</b> Every tab has a print area and page setup: the "
           "Executive Summary prints on one page, wide tables print landscape with repeated "
           "headers. File → Print → Save as PDF produces the document. Figures show before Excel "
           "recalculates (they are saved with the file), and update live once editing is enabled.<br><br>"
           if _rm.portfolio.locale != Locale.DE else
           "<b>Printing the workbook:</b> File → Save As → PDF produces a document of every tab.<br><br>")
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
            + "Document the barriers and levers for SBTi progress reporting (CNZS V2.0 "
            "End-of-Cycle assessment, Chapter 5)."
            if _rm.remaining_gap_tons > 0
            else
            "<b>Planning target met:</b> Your roadmap achieves your planning target for Scope 1 and Scope 2 separately through "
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
        "The workbook records the target used (your planning target), the informational "
        "SBTi reference with its dated sources, and the company category."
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
