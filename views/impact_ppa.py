"""
RE Procurement & Co-Benefits (page) — Streamlit interface for the Impact PPA engine.

Adapted from the Impact PPA repo's app.py (US single project, batch / RFP
comparison) plus its German two-bid pilot (de_pilot.py), calling the vendored
engine in src/impact_ppa/ directly.  Widget keys are prefixed "ppa_" and
registered in "_persist_keys" so the router keeps them across page switches.
"""
from __future__ import annotations

import io
import os
import sys
import zipfile

import pandas as pd
import streamlit as st

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from src.impact_ppa.models import OfftakeStructure, ProjectProfile, Technology
from src.impact_ppa.profiles import list_profiles, load_profile
from src import impact_ppa_ui as ui
from src import us_procurement as up
from src import de_procurement as dp
from src import decision_record as dr
import app_nav_ui
import app_scenarios_ui
import app_workspace_ui
from src.procurement_handoff import HANDOFF_KEY, STARTING_POINT, buyer_route, handoff_title

st.set_page_config(page_title="Veridis — RE Procurement & Co-Benefits", page_icon="⚡", layout="wide")

# ─────────────────────────────────────────────────────────────────────
# Session state defaults (persisted across page switches)
# ─────────────────────────────────────────────────────────────────────

_DIMS = (
    ("public_health",        "Public health"),
    ("economic_development", "Economic development"),
    ("ecosystem_services",   "Ecosystem services"),
    ("community_benefits",   "Community benefits"),
    ("grid_reliability",     "Grid & reliability"),
)
_MODE_LIVE, _MODE_DEMO = "Live public APIs", "Demo data (offline fixtures)"

_PPA_DEFAULTS: dict = {
    # Live mode needs a Census key (the Census API rejects keyless calls), so start in Demo without one.
    "ppa_data_mode":  _MODE_LIVE if ui.api_key("CENSUS_API_KEY") else _MODE_DEMO,
    "ppa_profile":    "Custom",
    "ppa_tab":        "📍 US single project",     # selected tab; a German import opens the German one
    "ppa_ms_overlay": False,
    **{f"ppa_w_{k}": 0.20 for k, _ in _DIMS},
    # US single project
    "ppa_name":       "Lone Star Solar I",
    "ppa_state":      "Texas",
    "ppa_county":     "Tom Green",
    "ppa_lat":        31.45,
    "ppa_lng":        -100.45,
    "ppa_developer":  "",
    "ppa_capacity":   150.0,
    "ppa_tech":       Technology.SOLAR_UTILITY.value,
    "ppa_offtake":    OfftakeStructure.VPPA.value,
    "ppa_term":       15,
    "ppa_cod":        2027,
    "ppa_cf":         0.0,
    # German buyer comparison (two entered offers, or the illustrative pilot bids)
    "ppa_de_mode":      dp.MODE_OFFERS,
    "ppa_de_case":      "all",
    "ppa_de_city":      "Munich",
    "ppa_de_mwh":       100_000.0,
    "ppa_de_man_name":  "Buyer",
    "ppa_de_man_year":  2035,
    "ppa_de_man_profile": ui.IMPORT_ANNUAL,
    "ppa_de_existing":  (),                  # existing positions (tuple of dicts; never mutated in place)
    "ppa_de_ex_kind":   next(iter(up.DE_EXISTING_TYPES)),
    "ppa_de_ex_mwh":    0.0,
    "ppa_de_ex_start":  2025,
    "ppa_de_ex_end":    2035,
    "ppa_de_ex_market": dp.MARKET,
    "ppa_de_ex_status": up.UNCONFIRMED,
    "ppa_de_ex_desc":   "",
    **{k: v for i in (1, 2) for k, v in {
        f"ppa_deo{i}_name": f"Offer {'AB'[i - 1]}", f"ppa_deo{i}_dev": "",
        f"ppa_deo{i}_tech": dp.TECHNOLOGIES[0], f"ppa_deo{i}_instr": next(iter(dp.INSTRUMENT_CATEGORY)),
        f"ppa_deo{i}_delivery": "Pay-as-produced", f"ppa_deo{i}_loc": "", f"ppa_deo{i}_region": "",
        f"ppa_deo{i}_zone": dp.MARKET, f"ppa_deo{i}_lat": None, f"ppa_deo{i}_lng": None,
        f"ppa_deo{i}_cap": 0.0, f"ppa_deo{i}_out": 0.0, f"ppa_deo{i}_mwh": 0.0,
        f"ppa_deo{i}_start": 2027, f"ppa_deo{i}_term": 10, f"ppa_deo{i}_price": None,
        f"ppa_deo{i}_price_basis": dp.PRICE_BASES[0], f"ppa_deo{i}_price_notes": "", f"ppa_deo{i}_demo": False,
        f"ppa_deo{i}_stor_mw": 0.0, f"ppa_deo{i}_stor_mwh": 0.0, f"ppa_deo{i}_registry": "",
        f"ppa_deo{i}_vintage": 0, **{f"ppa_deo{i}_{x}": "not evidenced"
                                     for x in ("certs", "cancel", "excl", "eeg", "supplier", "fin")},
        f"ppa_deo{i}_gran": "not stated", f"ppa_deo{i}_status": "not stated",
        f"ppa_deo{i}_comm": None, f"ppa_deo{i}_sign": None, f"ppa_deo{i}_profile": dp.PROFILE_NONE,
        **{f"ppa_deo{i}_cb_{d}": None for d, _ in _DIMS},
    }.items()},
    "ppa_de_rule":      "de_lu_zonal",
    "ppa_de_carbon_on": True,
    "ppa_de_carbon":    300.0,
    "ppa_de_mef_on":    False,
    "ppa_de_mef":       0.40,
    "ppa_de_existing_mwh": 0.0,              # buyer load already covered by existing contracts
    "ppa_de_bid_sizing":   ui.SIZING_AUTO,
    # Buyer demand imported from a Decarb scenario (keys reset when a new import arrives)
    "ppa_de_buyer_src":   "manual",
    "ppa_de_imp_mwh":     1.0,
    "ppa_de_imp_loc":     "",
    "ppa_de_imp_zone":    ui.BIDDING_ZONE_DE,
    "ppa_de_imp_region":  "",
    "ppa_de_imp_profile": ui.IMPORT_ANNUAL,
    # US buyer comparison (imported or manual buyer demand vs two entered bids)
    "ppa_us_buyer_src":   "manual",
    "ppa_us_market":      None,
    "ppa_us_imp_mwh":     1.0,
    "ppa_us_load_profile": "annual",
    "ppa_us_man_name":    "Buyer",
    "ppa_us_man_loc":     "",
    "ppa_us_man_state":   "Pennsylvania",
    "ppa_us_man_mwh":     1_000.0,
    "ppa_us_man_year":    2030,
    "ppa_us_existing":    (),                 # existing positions (tuple of dicts; never mutated in place)
    "ppa_us_ex_kind":     next(iter(up.EXISTING_TYPES)),
    "ppa_us_ex_mwh":      0.0,
    "ppa_us_ex_start":    2025,
    "ppa_us_ex_end":      2035,
    "ppa_us_ex_market":   up.ALL_US,
    "ppa_us_ex_status":   up.UNCONFIRMED,
    "ppa_us_ex_desc":     "",
    **{k: v for i in (1, 2) for k, v in {
        f"ppa_usb{i}_name": f"Bid {'AB'[i - 1]}", f"ppa_usb{i}_dev": "",
        f"ppa_usb{i}_tech": Technology.SOLAR_UTILITY.value, f"ppa_usb{i}_offtake": OfftakeStructure.VPPA.value,
        f"ppa_usb{i}_state": "Texas", f"ppa_usb{i}_county": "", f"ppa_usb{i}_lat": 31.45,
        f"ppa_usb{i}_lng": -100.45, f"ppa_usb{i}_cap": 10.0, f"ppa_usb{i}_gen": 0.0,
        f"ppa_usb{i}_share": 100.0, f"ppa_usb{i}_term": 15, f"ppa_usb{i}_cod": 2028,
        f"ppa_usb{i}_synthetic": False, f"ppa_usb{i}_stor_mw": 0.0, f"ppa_usb{i}_stor_mwh": 0.0,
        f"ppa_usb{i}_registry": "", f"ppa_usb{i}_certs": "not evidenced", f"ppa_usb{i}_retired": "not evidenced",
        f"ppa_usb{i}_exclusive": "not evidenced", f"ppa_usb{i}_supplier": "not evidenced",
        f"ppa_usb{i}_vintage": 0, f"ppa_usb{i}_gran": "not stated", f"ppa_usb{i}_status": "not stated",
        f"ppa_usb{i}_fin": "not evidenced", f"ppa_usb{i}_comm": None, f"ppa_usb{i}_sign": None,
    }.items()},
}
for _k, _v in _PPA_DEFAULTS.items():
    if _k not in st.session_state:
        st.session_state[_k] = _v
st.session_state.setdefault("_persist_keys", set()).update(_PPA_DEFAULTS)
S = st.session_state

st.markdown("""
<style>
.flag-yes { color: #228B22; font-weight: bold; }
.flag-no  { color: #787878; }
.ppa-synth { background:#FFF3CD; padding:2px 6px; border-radius:4px; font-weight:600; }
.ppa-tab-h { font-weight: 600; font-size: 16px; margin: 4px 0 8px; scroll-margin-top: 72px; }
.ppa-tab-h:focus { outline: none; }
</style>
""", unsafe_allow_html=True)

app_workspace_ui.context_bar(S, "procurement")
st.title("⚡ RE Procurement & Co-Benefits")
st.caption(
    "Impact PPA agent — quantify the societal value of renewable energy projects across five "
    "dimensions (public health, economic development, ecosystem services, community benefits, "
    "grid & reliability) and compare PPA bids on Scope 2 evidence and co-benefits."
)

# ─────────────────────────────────────────────────────────────────────
# Demand imported from a Decarb scenario ("Use this scenario in RE Procurement")
# ─────────────────────────────────────────────────────────────────────

handoff = S.get(HANDOFF_KEY)
_us_handoff = bool(handoff) and handoff.get("workflow") == "us"
_us_mkts = up.us_markets(handoff) if _us_handoff else []
_de_sites = ui.de_lu_sites(handoff) if handoff and not _us_handoff else []
# A US scenario in one eGRID subregion opens the US buyer comparison on its demand; a
# European scenario whose sites are all in DE-LU opens the German pilot. Portfolios that
# span markets, and unsupported markets, wait for the user's market choice.
_needs_market_choice = bool(handoff) and buyer_route(handoff) is None

_TAB_US, _TAB_BATCH, _TAB_DE = "📍 US single project", "📋 US batch / RFP comparison", "🇩🇪 German buyer comparison"
_TAB_USB = "🇺🇸 US buyer comparison"
_MKT_DE, _MKT_DE_MANUAL, _MKT_US = "de_lu", "de_manual", "us"     # "us" = US buyer comparison, manual demand
_MKT_US_PREFIX = "us:"                                             # "us:RFCE" = imported demand in RFCE


def _apply_import() -> None:
    """Pre-fill the German buyer from the imported DE-LU sites (every field stays
    editable) and open the German buyer comparison on it."""
    _mwh = sum(s["net_grid_demand_kwh"] for s in _de_sites) / 1000
    _s0 = _de_sites[0]
    S.ppa_de_buyer_src = "imported"
    S.ppa_de_imp_mwh = max(round(_mwh, 3), 0.001)
    S.ppa_de_imp_loc = " ".join(x for x in (_s0["location"]["municipality"], _s0["location"]["postcode"]) if x)
    S.ppa_de_imp_zone = _s0["grid_region"] or ""
    S.ppa_de_imp_region = _s0["location"]["region"] or ""
    S.ppa_de_imp_profile = ui.IMPORT_ANNUAL      # the decarb scenario is annual
    S.pop("ppa_de_imp_upload_kwh", None)
    S["ppa_tab"] = _TAB_DE
    S["_ppa_focus_de"] = True


def _apply_us_import(market: str) -> None:
    """Open the US buyer comparison on the imported demand of one eGRID subregion."""
    S.ppa_us_buyer_src = "imported"
    S.ppa_us_market = market
    S.ppa_us_imp_mwh = max(round(sum(x["net_grid_demand_kwh"] for x in up.market_sites(handoff, market)) / 1000, 3), 0.001)
    S.ppa_us_load_profile = "annual"             # the decarb scenario is annual
    S.pop("ppa_us_upload_kwh", None)
    S.pop("ppa_us_result", None)
    S["ppa_tab"] = _TAB_USB
    S["_ppa_focus_us"] = True


def _market_chosen() -> None:
    choice = S.get("ppa_imp_market_widget")
    S["ppa_imp_market"] = choice
    S.pop("ppa_de_results", None)
    S.pop("ppa_us_result", None)
    S.ppa_de_buyer_src = "manual"
    S.ppa_us_buyer_src = "manual"
    if choice == _MKT_DE:
        _apply_import()
    elif choice and choice.startswith(_MKT_US_PREFIX):
        _apply_us_import(choice[len(_MKT_US_PREFIX):])
    else:
        S["ppa_tab"] = _TAB_DE if choice == _MKT_DE_MANUAL else _TAB_USB
        S["_ppa_focus_de" if choice == _MKT_DE_MANUAL else "_ppa_focus_us"] = True


_import_id = app_scenarios_ui.import_id(handoff) if handoff else None
if handoff and S.get("ppa_de_import_seen") != _import_id:
    app_scenarios_ui.import_started(S, bool(S.get("ppa_de_results") or S.get("ppa_us_result")),
                                    S.get("ppa_active_name"))
    S.pop("ppa_reopened", None)
    S["ppa_de_import_seen"] = _import_id
    S.pop("ppa_de_results", None)          # results of a previous source would be mislabelled
    S.pop("ppa_us_result", None)
    S.pop("ppa_imp_market_widget", None)
    S.ppa_de_buyer_src = "manual"
    S.ppa_us_buyer_src = "manual"
    if _needs_market_choice:
        S["ppa_imp_market"] = None         # wait for the user's market choice
    elif _us_handoff:
        S["ppa_imp_market"] = _MKT_US_PREFIX + _us_mkts[0]["market"]
        _apply_us_import(_us_mkts[0]["market"])
    else:
        S["ppa_imp_market"] = _MKT_DE
        _apply_import()

# Imported demand is applied only to the market the user (or a single-market scenario) chose.
_imp_sites = _de_sites if handoff and S.get("ppa_imp_market") == _MKT_DE else []
_us_imp_market = (S["ppa_imp_market"][len(_MKT_US_PREFIX):]
                  if handoff and _us_handoff and str(S.get("ppa_imp_market") or "").startswith(_MKT_US_PREFIX)
                  else None)


def _clear_import() -> None:
    S.pop(HANDOFF_KEY, None)
    S.pop("ppa_de_import_seen", None)
    S.pop("ppa_imp_market", None)
    S.pop("ppa_us_result", None)
    S.pop("ppa_de_results", None)
    S.pop("ppa_earlier", None)
    S.pop("ppa_active_name", None)
    S.ppa_de_buyer_src = "manual"
    S.ppa_us_buyer_src = "manual"


_roadmap_changed, _earlier_slot = False, None
if handoff:
    _roadmap_changed, _earlier_slot = app_scenarios_ui.render_active(S, handoff)
    S["ppa_active_name"] = f"{app_scenarios_ui.scenario_name(handoff)} ({handoff['scenario_id']})"
    _t = handoff["totals"]
    _gen = _t["onsite_generation_kwh"]
    st.info(
        f"**Demand imported from Decarb Scenario {handoff['scenario_id']}** — {handoff_title(handoff)}. "
        f"**{_t['net_grid_demand_kwh'] / 1000:,.3f} MWh/yr** forecast grid imports after on-site generation "
        f"({ui.scenario_basis(handoff)}). {STARTING_POINT} "
        + (f"{ui.LABEL_POST_RETROFIT}: {_t['post_retrofit_grid_demand_kwh'] / 1000:,.3f} MWh/yr, less {_gen / 1000:,.3f} MWh/yr "
           "on-site generation." if _gen else
           f"No on-site generation in the scenario, so this equals the {ui.LABEL_POST_RETROFIT.lower()}.")
    )
    st.markdown(f"**Procurement sizing** — annual figures from the decarb scenario ({ui.scenario_basis(handoff)})")
    m1, m2, m3, m4 = st.columns(4)
    m1.metric(f"{ui.LABEL_GRID_IMPORTS}, {handoff['target_year']} (MWh/yr)", f"{_t['net_grid_demand_kwh'] / 1000:,.3f}",
              help=f"{ui.LABEL_POST_RETROFIT} less the scenario's self-used on-site generation. {STARTING_POINT}")
    m2.metric(f"{ui.LABEL_POST_RETROFIT} (MWh/yr)", f"{_t['post_retrofit_grid_demand_kwh'] / 1000:,.3f}",
              help="Total electricity the buildings need after the scenario's measures, before on-site generation.")
    m3.metric("On-site generation (self-used, MWh/yr)", f"{_gen / 1000:,.3f}")
    _base = _t["baseline_grid_kwh"]
    m4.metric("Baseline grid electricity (MWh/yr)", f"{_base / 1000:,.3f}",
              f"{(_t['net_grid_demand_kwh'] - _base) / max(_base, 1):+.0%} grid imports vs baseline",
              delta_color="off")
    with st.expander(f"Scenario details — {handoff['scenario_label']}"):
        st.caption(f"Client: {handoff['client_name']} · analysis date {handoff['analysis_date']} · "
                   f"time resolution: {handoff['time_resolution']}")
        st.dataframe(pd.DataFrame([{
            "Building": s["building"], "Type": s["building_type"], "Location": s["location_text"],
            "Grid region": s["grid_region"] or "not determined",
            "Baseline grid kWh/yr": s["baseline_grid_kwh"],
            f"{ui.LABEL_POST_RETROFIT} kWh/yr": s["post_retrofit_grid_demand_kwh"],
            "On-site generation kWh/yr": s["onsite_generation_kwh"],
            "Forecast grid imports kWh/yr": s["net_grid_demand_kwh"], "Measures": s["measure_count"],
        } for s in handoff["sites"]]), width="stretch", hide_index=True)
        if handoff["measures"]:
            st.markdown("**Measures in the scenario**")
            st.dataframe(pd.DataFrame(handoff["measures"]), width="stretch", hide_index=True)
        for _n in handoff["notes"]:
            st.caption(_n)
    if _needs_market_choice:
        if _us_handoff:
            st.warning("**Choose the market to evaluate before the imported demand is applied.** This "
                       "scenario's sites are in more than one eGRID subregion. A bid comparison evaluates "
                       "one market at a time, because deliverability and existing procurement depend on it.")
            st.dataframe(pd.DataFrame([{
                "Market (eGRID subregion)": g["market"], "Sites": ", ".join(x["building"] for x in g["sites"]),
                "States": ", ".join(g["states"]), f"{ui.LABEL_GRID_IMPORTS} (MWh/yr)":
                    round(g["net_grid_demand_kwh"] / 1000, 3)} for g in _us_mkts]),
                width="stretch", hide_index=True)
            _opts = [_MKT_US_PREFIX + g["market"] for g in _us_mkts if g["market"] != "undetermined"] + [_MKT_US]
            _fmt = {**{_MKT_US_PREFIX + g["market"]: (
                        f"{g['market']} — US buyer comparison with imported demand ({len(g['sites'])} site(s), "
                        f"{g['net_grid_demand_kwh'] / 1000:,.3f} MWh/yr)") for g in _us_mkts},
                    _MKT_US: "US buyer comparison — enter buyer demand manually (imported demand not applied)"}
        else:
            _markets = sorted({s["grid_region"] or "an undetermined market" for s in handoff["sites"]})
            _opts = ([_MKT_DE] if _de_sites else []) + [_MKT_DE_MANUAL, _MKT_US]
            _de_mwh = sum(s["net_grid_demand_kwh"] for s in _de_sites) / 1000
            st.warning(
                f"**Choose a buyer market before the imported demand is applied.** This scenario's sites "
                f"are in {', '.join(_markets)}. The German buyer comparison evaluates DE-LU offers, so it can "
                "use the imported demand of DE-LU sites only; the US buyer comparison takes US sites.")
            _fmt = {
                _MKT_DE: (f"DE-LU — German buyer comparison with imported demand ({len(_de_sites)} of "
                          f"{len(handoff['sites'])} sites, {_de_mwh:,.1f} MWh/yr)"),
                _MKT_DE_MANUAL: "German buyer comparison — enter buyer demand manually (imported demand not applied)",
                _MKT_US: "US buyer comparison — enter buyer demand manually (imported demand not applied)",
            }
        st.radio("Buyer market for the imported demand", _opts, index=None, key="ppa_imp_market_widget",
                 on_change=_market_chosen, format_func=_fmt.get)
        if S.get("ppa_imp_market") is None:
            st.caption("Nothing is applied until you choose.")
    st.button("Clear imported demand", key="ppa_btn_clear_import", on_click=_clear_import)

# ─────────────────────────────────────────────────────────────────────
# Sidebar — client profile & weights
# ─────────────────────────────────────────────────────────────────────

with st.sidebar:
    st.header("Client configuration")

    profiles = list_profiles()
    _desc = {p["client_name"]: p["description"] for p in profiles}
    if S.ppa_profile not in _desc and S.ppa_profile != "Custom":
        S.ppa_profile = "Custom"          # e.g. a session that still holds a renamed profile
    st.selectbox("Client profile", ["Custom"] + [p["client_name"] for p in profiles], key="ppa_profile")
    st.caption(_desc.get(S.ppa_profile) or "Set your own dimension weights with the sliders below.")

    if S.ppa_profile != "Custom":
        profile = load_profile(next(p["path"] for p in profiles if p["client_name"] == S.ppa_profile))
        weights = profile["dimension_weights"]
        ms_overlay = profile.get("enable_enterprise_tech_buyer_overlay", False)
        st.info(f"Loaded: **{S.ppa_profile}**")
        if profile.get("notes"):
            st.caption(profile["notes"])
        st.markdown("**Weights applied:**")
        for k, v in weights.items():
            st.caption(f"  {k.replace('_', ' ').title()}: {v:.0%}")
    else:
        st.subheader("Dimension weights")
        for k, label in _DIMS:
            st.slider(label, 0.0, 1.0, step=0.05, key=f"ppa_w_{k}")
        weights = {k: S[f"ppa_w_{k}"] for k, _ in _DIMS}
        total = sum(weights.values())
        if abs(total - 1.0) > 0.01:
            st.warning(f"Weights sum to {total:.2f} — must equal 1.00")
        else:
            st.success(f"Weights sum to {total:.2f} ✓")
        st.checkbox("Enable Enterprise Tech Buyer overlay", key="ppa_ms_overlay")
        ms_overlay = S.ppa_ms_overlay

    st.divider()
    st.radio("US data source", [_MODE_LIVE, _MODE_DEMO], key="ppa_data_mode",
             help="Live pulls EPA / Census / EIA data for the site (results cached per location). "
                  "Demo uses fixed synthetic fixtures — no network calls, not site-specific.")
    demo = S.ppa_data_mode == _MODE_DEMO
    if not demo:
        if not ui.api_key("CENSUS_API_KEY"):
            st.warning("No CENSUS_API_KEY configured, so live analyses will fail. Add it to the app's "
                       "secrets (see DEPLOYMENT.md) or use Demo data.")
        elif not ui.api_key("EIA_API_KEY"):
            st.caption("No EIA_API_KEY: electricity rates use 2023 state averages.")


def _weights_ok() -> bool:
    total = sum(weights.values())
    if abs(total - 1.0) > 0.01:
        st.error(f"Dimension weights must sum to 1.00 (currently {total:.2f}). Adjust the sliders in the sidebar.")
        return False
    return True


# ─────────────────────────────────────────────────────────────────────
# US results
# ─────────────────────────────────────────────────────────────────────

_ALL_STATES = [
    "Alabama", "Alaska", "Arizona", "Arkansas", "California", "Colorado",
    "Connecticut", "Delaware", "Florida", "Georgia", "Hawaii", "Idaho",
    "Illinois", "Indiana", "Iowa", "Kansas", "Kentucky", "Louisiana",
    "Maine", "Maryland", "Massachusetts", "Michigan", "Minnesota",
    "Mississippi", "Missouri", "Montana", "Nebraska", "Nevada",
    "New Hampshire", "New Jersey", "New Mexico", "New York",
    "North Carolina", "North Dakota", "Ohio", "Oklahoma", "Oregon",
    "Pennsylvania", "Rhode Island", "South Carolina", "South Dakota",
    "Tennessee", "Texas", "Utah", "Vermont", "Virginia", "Washington",
    "West Virginia", "Wisconsin", "Wyoming",
]


def _render_results(result, key: str) -> None:
    annual_total = sum(d.monetized_value for d in (
        result.public_health, result.economic_development, result.ecosystem_services,
        result.community_benefits, result.grid_reliability))
    if S.get(f"{key}_demo"):
        st.caption("Demo data — synthetic EJ / Census / AVERT fixtures, not site-specific.")

    m1, m2, m3, m4, m5 = st.columns(5)
    m1.metric("Composite score",     f"{result.composite_score:.1f} / 100")
    m2.metric("Societal NPV",        f"${result.grand_unified_npv:,.0f}")
    m3.metric("Annual value",        f"${annual_total:,.0f}")
    m4.metric("EJ community",        "YES" if result.ej_community_flag else "No")
    m5.metric("Engagement priority", result.engagement_priority.upper())

    if result.ej_community_flag:
        st.warning(
            "**Justice40 EJ Community flag** — This project site meets the ≥80th "
            "percentile EJScreen threshold. Enhanced stakeholder engagement and a "
            "Community Benefits Agreement are recommended."
        )
    if result.ira_energy_community:
        st.success(
            "**IRA Energy Community eligible** — Project qualifies for the Section 48(e) "
            "bonus credit. Ensure proper documentation is filed at financial close."
        )

    st.subheader("Five-dimension scoring")
    dims = [result.public_health, result.economic_development, result.ecosystem_services,
            result.community_benefits, result.grid_reliability]
    for dim in dims:
        col_a, col_b, col_c, col_d = st.columns([4, 1, 1, 1])
        col_a.progress(dim.score / 100, text=f"**{dim.dimension}** — {dim.score:.1f} / 100")
        col_b.caption(f"NPV\n${dim.monetized_npv:,.0f}")
        col_c.caption(f"Annual\n${dim.monetized_value:,.0f}")
        col_d.caption(f"Quality\n{dim.data_quality_flag}")

    st.subheader("Key metrics")
    ph = result.public_health.key_metrics
    ec = result.economic_development.key_metrics
    gr = result.grid_reliability.key_metrics
    st.dataframe(pd.DataFrame({
        "Metric": ["Avoided CO2 (tons/yr)", "Annual health value ($)", "Health NPV ($)",
                   "Construction jobs", "O&M jobs", "Firm capacity (MW)",
                   "Annual capacity value ($)", "Grid subregion"],
        "Value": [f"{ph.get('avoided_co2_tons_yr', 0):,.0f}", f"${ph.get('annual_health_value', 0):,.0f}",
                  f"${ph.get('health_npv', 0):,.0f}", f"{ec.get('construction_jobs', 0):,.1f}",
                  f"{ec.get('om_jobs', 0):,.1f}", f"{gr.get('firm_capacity_mw', 0):.1f}",
                  f"${gr.get('annual_capacity_value', 0):,.0f}", result.grid_data.egrid_subregion],
    }), width="stretch", hide_index=True)

    with st.expander("Sub-score detail"):
        st.dataframe(pd.DataFrame([
            {"Dimension": dim.dimension, "Sub-score": k.replace("_", " ").title(), "Value": round(v, 1)}
            for dim in dims for k, v in dim.sub_scores.items()
        ]), width="stretch", hide_index=True)

    st.subheader("Download deliverables")
    slug = result.project.name.replace(" ", "_")
    d1, d2, d3 = st.columns(3)
    d1.download_button("📄 Impact One-Pager (PDF)", data=ui.onepager_bytes(result),
                       file_name=f"{slug}_impact_onepager.pdf", mime="application/pdf",
                       width="stretch", key=f"{key}_dl_onepager")
    d2.download_button("📊 Full Analysis (Excel)", data=ui.workbook_bytes(result),
                       file_name=f"{slug}_full_analysis.xlsx",
                       mime="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
                       width="stretch", key=f"{key}_dl_workbook")
    d3.download_button("🌿 EJ Risk Report (PDF)", data=ui.ej_report_bytes(result),
                       file_name=f"{slug}_ej_report.pdf", mime="application/pdf",
                       width="stretch", key=f"{key}_dl_ej")


# Keyed so a German import can open the German tab; the US tabs stay available.
tab_us, tab_batch, tab_usb, tab_de = st.tabs([_TAB_US, _TAB_BATCH, _TAB_USB, _TAB_DE], key="ppa_tab",
                                             on_change="rerun")

# ── US single project ────────────────────────────────────────────────

with tab_us:
    with st.form("ppa_single_form"):
        col1, col2 = st.columns(2)
        with col1:
            st.markdown("**Project details**")
            st.text_input("Project name", key="ppa_name")
            st.selectbox("State", _ALL_STATES, key="ppa_state")
            st.text_input("County (optional)", key="ppa_county")
            st.number_input("Latitude", format="%.4f", key="ppa_lat")
            st.number_input("Longitude", format="%.4f", key="ppa_lng")
            st.text_input("Developer (optional)", key="ppa_developer")
        with col2:
            st.markdown("**Technical parameters**")
            st.number_input("Capacity (MW)", min_value=0.1, key="ppa_capacity")
            st.selectbox("Technology", [t.value for t in Technology], key="ppa_tech")
            st.selectbox("Offtake structure", [o.value for o in OfftakeStructure], key="ppa_offtake")
            st.slider("Contract term (years)", 5, 30, key="ppa_term")
            st.number_input("Commercial operation year", min_value=2024, max_value=2040, step=1, key="ppa_cod")
            st.number_input("Capacity factor override (0 = use default)", 0.0, 1.0, step=0.01, key="ppa_cf")
        submitted = st.form_submit_button("Run impact analysis", type="primary", width="stretch")

    if submitted and _weights_ok():
        project = ProjectProfile(
            name=S.ppa_name, latitude=S.ppa_lat, longitude=S.ppa_lng, state=S.ppa_state,
            county=S.ppa_county, capacity_mw=S.ppa_capacity,
            technology=Technology(S.ppa_tech), offtake_structure=OfftakeStructure(S.ppa_offtake),
            contract_term_years=S.ppa_term, cod_year=int(S.ppa_cod),
            developer=S.ppa_developer or None, capacity_factor=S.ppa_cf if S.ppa_cf > 0 else None,
        )
        spinner = ("Scoring five dimensions on demo fixtures..." if demo else
                   "Geocoding → pulling EPA/Census/EIA data → scoring five dimensions...")
        with st.spinner(spinner):
            try:
                S["ppa_single_result"] = ui.run_us(project, weights, ms_overlay, demo=demo)
                S["ppa_single_demo"] = demo
            except Exception as exc:
                st.error(f"Analysis failed: {exc}")

    if S.get("ppa_single_result") is not None:
        _render_results(S["ppa_single_result"], "ppa_single")

# ── US batch / RFP comparison ────────────────────────────────────────

with tab_batch:
    st.subheader("Project list CSV")
    st.caption(
        "Required columns: `name`, `lat`, `lng`, `state`, `capacity_mw`, `tech`, `offtake`  |  "
        "Optional: `county`, `term`, `cod`, `developer`, `capacity_factor`"
    )
    with open(ui.SAMPLE_CSV, "rb") as fh:
        _sample_bytes = fh.read()
    c_dl, c_load = st.columns(2)
    c_dl.download_button("⬇ Download sample CSV", data=_sample_bytes, file_name="sample_projects.csv",
                         mime="text/csv", width="stretch", key="ppa_dl_sample")
    if c_load.button("Load sample projects (5 US bids)", width="stretch", key="ppa_btn_load_sample"):
        S["ppa_batch_df"] = pd.read_csv(io.BytesIO(_sample_bytes))
        S["ppa_batch_source"] = "sample_projects.csv"
        S.pop("ppa_batch_results", None)

    uploaded = st.file_uploader("…or upload your own CSV", type="csv", key="ppa_batch_upload")
    if uploaded is not None and S.get("ppa_batch_source") != f"upload:{uploaded.file_id}":
        S["ppa_batch_df"] = pd.read_csv(uploaded)
        S["ppa_batch_source"] = f"upload:{uploaded.file_id}"
        S.pop("ppa_batch_results", None)

    df = S.get("ppa_batch_df")
    if df is not None:
        st.dataframe(df, width="stretch")
        st.caption(f"{len(df)} projects loaded")

        if st.button("Run batch analysis", type="primary", width="stretch", key="ppa_btn_batch") and _weights_ok():
            projects, failures = ui.projects_from_dataframe(df)
            results = []
            progress = st.progress(0.0, text="Starting batch analysis...")
            for i, project in enumerate(projects):
                progress.progress((i + 1) / max(len(projects), 1),
                                  text=f"Analyzing {project.name} ({i + 1}/{len(projects)})...")
                try:
                    results.append(ui.run_us(project, weights, ms_overlay, demo=demo))
                except Exception as exc:
                    failures.append((project.name, str(exc)))
            progress.empty()
            S["ppa_batch_failures"] = failures
            S["ppa_batch_demo"] = demo
            if results:
                S["ppa_batch_results"] = results
                st.success(f"Completed {len(results)} of {len(df)} projects.")
            else:
                S.pop("ppa_batch_results", None)

        if S.get("ppa_batch_failures"):
            with st.expander(f"⚠️ {len(S['ppa_batch_failures'])} project(s) failed"):
                for name_f, err in S["ppa_batch_failures"]:
                    st.caption(f"**{name_f}**: {err}")

    if S.get("ppa_batch_results"):
        results = S["ppa_batch_results"]
        ranked = sorted(results, key=lambda r: r.composite_score, reverse=True)
        st.subheader("Project ranking")
        if S.get("ppa_batch_demo"):
            st.caption("Demo data — synthetic EJ / Census / AVERT fixtures, not site-specific.")
        st.dataframe(pd.DataFrame([{
            "Rank": rank, "Project": r.project.name, "State": r.project.state, "MW": r.project.capacity_mw,
            "Score": round(r.composite_score, 1), "NPV ($)": f"${r.grand_unified_npv:,.0f}",
            "Health": round(r.public_health.score, 1), "Econ": round(r.economic_development.score, 1),
            "Ecosystem": round(r.ecosystem_services.score, 1), "Community": round(r.community_benefits.score, 1),
            "Grid": round(r.grid_reliability.score, 1), "EJ": "Yes" if r.ej_community_flag else "",
            "IRA": "Yes" if r.ira_energy_community else "", "Priority": r.engagement_priority.upper(),
        } for rank, r in enumerate(ranked, 1)]), width="stretch", hide_index=True)

        st.subheader("Download comparison report")
        st.download_button("📊 Download RFP Comparison (Excel)", data=ui.rfp_comparison_bytes(results),
                           file_name="rfp_comparison.xlsx",
                           mime="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
                           width="stretch", key="ppa_dl_rfp")

        with st.expander("Expand individual project results"):
            for i, r in enumerate(ranked):
                st.markdown(f"#### {r.project.name}")
                _render_results(r, f"ppa_batch_{i}")
                st.divider()

_SNAP_EXTRA = {"de": ("ppa_de_imp_upload_kwh", "ppa_de_imp_upload_name", "ppa_de_imp_upload_id",
                      *(f"ppa_deo{i}_profile_{x}" for i in (1, 2) for x in ("mwh", "name", "id"))),
               "us": ("ppa_us_upload_kwh", "ppa_us_upload_name", "ppa_us_upload_id",
                      *(f"ppa_usb{i}_profile{x}" for i in (1, 2) for x in ("", "_name", "_id")))}


def _input_keys(kind: str) -> list[str]:
    """The inputs behind one buyer comparison (the half-typed 'add a position' fields aside)."""
    own, offer = f"ppa_{kind}_", {"de": "ppa_deo", "us": "ppa_usb"}[kind]
    shared = ["ppa_profile", "ppa_ms_overlay", "ppa_data_mode", *(f"ppa_w_{k}" for k, _ in _DIMS)]
    return shared + [k for k in sorted(_PPA_DEFAULTS) if k.startswith(offer)
                     or (k.startswith(own) and not k.startswith(own + "ex_"))] + list(_SNAP_EXTRA[kind])


def _run_sig(kind: str) -> str:
    """Changes when any input behind a comparison changes, so stale results are flagged."""
    sig = dr.form_hash(dr.form_snapshot(S, [k for k in _input_keys(kind) if S.get(k) is not None]))
    if S.get("_ppa_adopt_sig") == kind:        # a reopened comparison: its own inputs are now on the form
        S.pop("_ppa_adopt_sig")
        S[f"ppa_{kind}_run_sig"] = sig
    return sig


def _remember_run(kind: str, existing: list, **scoring) -> None:
    S[f"ppa_{kind}_run_state"] = {
        "form": dr.form_snapshot(S, _input_keys(kind) + ["ppa_imp_market"]),
        "scoring": {"weights": weights, "client_profile": S.ppa_profile, **scoring}, "existing": existing}
    if S.pop("ppa_earlier", None) and _earlier_slot is not None:
        _earlier_slot.empty()
    S.pop("ppa_reopened", None)
    S.pop("_comparison_saved", None)


_STALE = ("**Not current: inputs changed since this comparison was run.** The results and downloads below still use "
          "the earlier inputs. Run the comparison again to update them.")
_STALE_ROADMAP = ("**Not current: the Roadmap changed since this comparison was run.** The results and downloads below "
                  "are for the earlier version.")

# ── US buyer comparison ──────────────────────────────────────────────

def _mwh(v: float) -> str:
    return f"{v:,.1f}" if abs(v) < 10_000 else f"{v:,.0f}"



def _demand_chain(c: dict) -> None:
    """The four figures from forecast to volume to procure, in the same words as the exports."""
    m = st.columns(4)
    m[0].metric(f"{'Original forecast' if c['imported'] else 'Buyer demand entered'}, {c['year']} (MWh/yr)",
                f"{c['original']:,.3f}", help=c["original_label"])
    m[1].metric(f"Demand used, {c['year']} (MWh/yr)", f"{c['used']:,.3f}",
                f"{c['used'] - c['original']:+,.3f} overridden" if c["overridden"] else None, delta_color="off")
    m[2].metric(f"{c['existing_label']}, {c['year']} (MWh/yr)", f"{c['existing']:,.3f}",
                help="Positions whose term covers the forecast year and whose market matches the buyer's.")
    m[3].metric(f"{c['remaining_label']}, {c['year']} (MWh/yr)", f"{c['remaining']:,.3f}",
                help="Offers are sized against this volume.")
    note = f"**{ui.LABEL_BASIS}:** {c['basis_text']}."
    if c["other_remaining"] is None:
        st.caption(note)
    else:
        m = st.columns([2, 1, 1])
        m[0].caption(note)
        m[1].metric(f"{c['unconfirmed_label']}, {c['year']} (MWh/yr)", f"{c['unconfirmed']:,.3f}")
        m[2].metric(f"{c['other_label']}, {c['year']} (MWh/yr)", f"{c['other_remaining']:,.3f}")
        if c["basis"] == ui.BASIS_ALL_APPLICABLE:
            st.warning(f"This saved result keeps the basis it was run on: it deducted {c['unconfirmed']:,.3f} MWh/yr of "
                       "unconfirmed procurement. Run the comparison again to use the confirmed basis.")
    if c["overridden"]:
        st.caption(f"**Demand override:** the original forecast stays {c['original']:,.3f} MWh/yr; this comparison "
                   f"uses {c['used']:,.3f} MWh/yr.")


def _input_chain(original: float, used: float, existing: dict, imported: bool) -> None:
    """The same figures from the inputs on the form, before a comparison is run."""
    _demand_chain(ui.demand_chain({
        "procurement_summary": {"buyer_demand_exact_mwh": used, "existing_procurement": existing,
                                "forecast_year": existing["forecast_year"]},
        "source_scenario": {"imported_net_grid_demand_kwh": original * 1000} if imported else None}))


_TRI = {"not evidenced": None, "yes": True, "no": False}
_TRI_INV = {v: k for k, v in _TRI.items()}
_GRAN = ["not stated", "annual", "monthly", "hourly"]
_STATUS = ["not stated", "new_build", "existing", "repowering"]


def _us_state_market(state: str) -> str:
    from src.egrid import STATE_TO_SUBREGION
    return STATE_TO_SUBREGION.get(state, "RFCW")       # same lookup the decarb handoff uses


def _us_buyer_ctx() -> dict:
    """Buyer demand, market and forecast year from the current inputs (imported or manual)."""
    if _us_imp_market and S.ppa_us_buyer_src == "imported":
        sites = up.market_sites(handoff, _us_imp_market)
        kwh = sum(x["net_grid_demand_kwh"] for x in sites)
        return {"imported": True, "market": _us_imp_market, "year": int(handoff["target_year"]),
                "mwh": float(S.ppa_us_imp_mwh), "original": kwh / 1000, "kwh": kwh, "sites": sites}
    return {"imported": False, "market": _us_state_market(S.ppa_us_man_state), "year": int(S.ppa_us_man_year),
            "mwh": float(S.ppa_us_man_mwh), "original": float(S.ppa_us_man_mwh), "kwh": None, "sites": []}


def _us_positions() -> list:
    return [up.ExistingPosition(**p) for p in S.ppa_us_existing]


def _us_existing(ctx: dict) -> dict:
    return up.existing_summary(_us_positions(), ctx["year"], ctx["market"])


def _bid_from_state(i: int) -> up.UsBid:
    g = lambda f: S[f"ppa_usb{i}_{f}"]                      # noqa: E731
    return up.UsBid(
        name=g("name").strip() or f"Bid {'AB'[i - 1]}", developer=g("dev"), technology=g("tech"),
        offtake=g("offtake"), state=g("state"), county=g("county"), latitude=float(g("lat")),
        longitude=float(g("lng")), capacity_mw=float(g("cap")), annual_generation_mwh=float(g("gen")),
        contracted_share=float(g("share")) / 100, term_years=int(g("term")), cod_year=int(g("cod")),
        synthetic=bool(g("synthetic")), storage_mw=float(g("stor_mw")), storage_mwh=float(g("stor_mwh")),
        registry=g("registry"), certs_transferred=_TRI[g("certs")], retired_for_buyer=_TRI[g("retired")],
        exclusive_claim=_TRI[g("exclusive")], supplier_not_claiming=_TRI[g("supplier")],
        vintage_year=int(g("vintage")) or None, granularity=None if g("gran") == "not stated" else g("gran"),
        project_status=None if g("status") == "not stated" else g("status"),
        commissioning_date=g("comm"), ppa_signing_date=g("sign"), cited_in_financing=_TRI[g("fin")],
        generation_profile_mwh=S.get(f"ppa_usb{i}_profile"), generation_profile_name=S.get(f"ppa_usb{i}_profile_name", ""))


def _set_bid(i: int, b: up.UsBid) -> None:
    vals = {"name": b.name, "dev": b.developer, "tech": b.technology, "offtake": b.offtake, "state": b.state,
            "county": b.county, "lat": b.latitude, "lng": b.longitude, "cap": b.capacity_mw,
            "gen": b.annual_generation_mwh, "share": b.contracted_share * 100, "term": b.term_years,
            "cod": b.cod_year, "synthetic": b.synthetic, "stor_mw": b.storage_mw, "stor_mwh": b.storage_mwh,
            "registry": b.registry, "certs": _TRI_INV[b.certs_transferred], "retired": _TRI_INV[b.retired_for_buyer],
            "exclusive": _TRI_INV[b.exclusive_claim], "supplier": _TRI_INV[b.supplier_not_claiming],
            "vintage": b.vintage_year or 0, "gran": b.granularity or "not stated",
            "status": b.project_status or "not stated", "fin": _TRI_INV[b.cited_in_financing],
            "comm": b.commissioning_date, "sign": b.ppa_signing_date}
    for k, v in vals.items():
        S[f"ppa_usb{i}_{k}"] = v
    S.pop(f"ppa_usb{i}_profile", None)


def _fill_synthetic() -> None:
    ctx = _us_buyer_ctx()
    ex = _us_existing(ctx)
    remaining = max(ctx["mwh"] - ui.deducted_mwh(ex), 0.0)
    for i, b in enumerate(up.synthetic_demo_bids(remaining or ctx["mwh"], ctx["year"]), 1):
        _set_bid(i, b)
    S["ppa_us_synth_basis"] = f"{remaining or ctx['mwh']:,.1f} MWh/yr"


def _add_position() -> None:
    if S.ppa_us_ex_mwh <= 0:
        S["_ppa_us_ex_error"] = "Enter the position's MWh/yr."
        return
    if S.ppa_us_ex_end < S.ppa_us_ex_start:
        S["_ppa_us_ex_error"] = "The end year is before the start year."
        return
    S.ppa_us_existing = tuple(S.ppa_us_existing) + ({
        "kind": S.ppa_us_ex_kind, "mwh_per_yr": float(S.ppa_us_ex_mwh), "start_year": int(S.ppa_us_ex_start),
        "end_year": int(S.ppa_us_ex_end), "market": S.ppa_us_ex_market, "status": S.ppa_us_ex_status,
        "description": S.ppa_us_ex_desc.strip()},)
    S.ppa_us_ex_mwh = 0.0
    S.ppa_us_ex_desc = ""


def _set_status(kind: str, status: str) -> None:
    """Mark the chosen existing position confirmed or unconfirmed."""
    i, key = S.get(f"ppa_{kind}_ex_remove"), f"ppa_{kind}_existing"
    if i is not None:
        S[key] = tuple({**p, "status": status} if j == i else p for j, p in enumerate(S[key]))


def _remove_position() -> None:
    i = S.get("ppa_us_ex_remove")
    if i is not None:
        S.ppa_us_existing = tuple(p for j, p in enumerate(S.ppa_us_existing) if j != i)
        S.pop("ppa_us_ex_remove", None)


def _render_us_results(r: dict, files: tuple) -> None:
    comp = r["comparison"]
    ps = comp["procurement_summary"]
    src = comp.get("source_scenario")
    ex = ps["existing_procurement"]
    kt = ps["key_tradeoffs"]
    bids = comp["bids"]

    st.subheader("1 · Volume to procure")
    chain = ui.demand_chain(comp)
    _demand_chain(chain)
    st.caption(f"**Basis:** {ps['demand_source']} — {ps['forecast_basis']} · **Market:** {ps['market']} "
               f"(eGRID subregion) · **Buyer location:** {ps['buyer_location']} · **Forecast year:** "
               f"{ps['forecast_year']} · **Units:** {ps['units']} · **Time resolution:** {ps['time_resolution']}")
    if ex["zero_assumption"] or ex["unconfirmed_mwh"]:
        st.warning(f"**Existing procurement:** {ex['label']}.")
    else:
        st.caption(f"**Existing procurement:** {ex['label']}.")
    if ex["applicable_mwh"]:
        st.caption(f"Physical supply {_mwh(ex['physical_supply_mwh'])} MWh/yr · attribute-only / financial "
                   f"{_mwh(ex['attribute_financial_mwh'])} MWh/yr. {ex['basis']}")

    st.subheader("2 · Bid fit — annual volume")
    if any(f["synthetic"] for f in ps["bid_fit"]):
        st.markdown(f'<span class="ppa-synth">{up.SYNTHETIC_LABEL}</span>', unsafe_allow_html=True)
    st.dataframe(pd.DataFrame([{
        "Bid": f["bid"],
        "Contracted (MWh/yr)": _mwh(f["contracted_mwh_yr"]),
        f"Coverage ({chain['basis_short']})": f["coverage_label"],
        "Surplus (+) / shortfall (−)": f"{f['surplus_shortfall_mwh_yr']:+,.1f} ({f['fit']})",
        "Delivery": f["instrument_category"],
        "Generation location": f["generation_location"],
        "Synthetic": "yes" if f["synthetic"] else "no",
    } for f in ps["bid_fit"]]), width="stretch", hide_index=True)
    st.caption("Bid volumes as entered. Coverage is raw (it can exceed 100%) and undefined when no demand "
               "remains; then the whole bid volume is surplus. Buyer location and generation location are "
               "kept separate.")

    st.subheader("3 · Separate assessments")
    t_h, t_s2, t_g, t_cb = st.tabs(["Hourly matching", "Scope 2 evidence", "Estimated grid impact", "Co-benefits"])
    with t_h:
        for b in bids:
            h = ps["hourly_matching"][b["name"]]
            if h["assessed"]:
                st.markdown(f"**{b['name']}** — {h['label']}; {h['detail']}.")
                st.caption(f"Load profile: {h['load_profile']} · generation profile: {h['generation_profile']} · "
                           f"storage dispatch {'included' if h['storage_dispatch_included'] else 'not included'}.")
            else:
                st.markdown(f"**{b['name']}** — **{ui.HOURLY_NOT_ASSESSED}**")
                st.caption(h["detail"])
    with t_s2:
        st.dataframe(pd.DataFrame([{
            "Bid": b["name"],
            "ADOPTED (2015) instrument qualification": b["scope2_accounting"]["adopted_view"]["instrument_qualification"]["summary"],
            "PROPOSED deliverability": ("same eGRID subregion" if b["scope2_accounting"]["proposed_view"]["hourly_matching"]["deliverable"]
                                        else "different eGRID subregion") + " (option only; US boundary undecided)",
            "Additionality": b["electricity_system"]["additionality"]["conclusion"],
        } for b in bids]), width="stretch", hide_index=True)
        if kt["buyer_side_gaps"]:
            st.caption("**Buyer-side gaps (apply to every bid):** " + "; ".join(kt["buyer_side_gaps"]))
    with t_g:
        st.dataframe(pd.DataFrame([{
            "Bid": b["name"],
            "AVERT marginal (tCO₂/MWh)": b["electricity_system"]["system_impact"]["avert_marginal_co2_t_per_mwh"],
            "Avoided tCO₂/yr — project": b["electricity_system"]["system_impact"]["avoided_co2_t_yr_project"],
            "Avoided tCO₂/yr — contracted share": b["electricity_system"]["system_impact"]["avoided_co2_t_yr_contracted"],
        } for b in bids]), width="stretch", hide_index=True)
        st.caption("ESTIMATE — EPA AVERT simplified marginal rates × bid-stated output. A displaced-generation "
                   "estimate for the project, not a Scope 2 figure for the buyer.")
    with t_cb:
        dims = bids[0]["cobenefits"]["assessment"]["dimensions"]
        st.dataframe(pd.DataFrame(
            [{"Dimension": d.replace("_", " ").capitalize(), "Weight": f"{dims[d]['weight']:.0%}",
              **{b["name"]: b["cobenefits"]["assessment"]["dimensions"][d]["score"] for b in bids}} for d in dims]
            + [{"Dimension": "Composite", "Weight": "",
                **{b["name"]: b["cobenefits"]["assessment"]["composite_score"] for b in bids}}]),
            width="stretch", hide_index=True)
        st.caption(f"Co-benefit data: {ps['data_mode']}. Scored separately — never merged with Scope 2 evidence.")

    st.subheader("4 · Key trade-offs")
    st.markdown(kt["headline"])
    for col, b in zip(st.columns(len(bids)), bids):
        v = kt["bids"][b["name"]]
        with col, st.container(border=True):
            st.markdown(f"**{b['name']}**")
            st.markdown("**Reasons to consider**\n" + "\n".join(f"- {x}" for x in v["reasons_to_consider"]))
            st.markdown("**Top evidence gaps**\n" + ("\n".join(f"- {x}" for x in v["top_evidence_gaps"])
                                                      or "- none identified"))

    with st.expander("Scope 2 evidence checklist"):
        st.dataframe(pd.DataFrame(r["checklist"]), width="stretch", hide_index=True)
    with st.expander("Weight sensitivity"):
        sens = comp["weight_sensitivity"]
        st.dataframe(pd.DataFrame([{"Weight set": n, "Ranking": " > ".join(x["ranking"])}
                                   for n, x in sens["rankings"].items()]), width="stretch", hide_index=True)

    fname = f"us_buyer_comparison_{src['scenario_id'] if src else 'manual'}"
    d1, d2, d3 = st.columns(3)
    d1.download_button("📊 Comparison (Excel)", data=files[0], file_name=f"{fname}.xlsx",
                       mime="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
                       width="stretch", key="ppa_us_dl_xlsx")
    d2.download_button("📄 Comparison (PDF)", data=files[1], file_name=f"{fname}.pdf", mime="application/pdf",
                       width="stretch", key="ppa_us_dl_pdf")
    d3.download_button("🧾 Full results (JSON)", data=r["json"], file_name=f"{fname}.json",
                       mime="application/json", width="stretch", key="ppa_us_dl_json")


with tab_usb:
    st.markdown('<div role="heading" aria-level="2" tabindex="-1" data-ppa-heading="us" '
                'class="ppa-tab-h">US buyer comparison — buyer demand</div>', unsafe_allow_html=True)
    if S.pop("_ppa_focus_us", False):      # arrived from a handoff or market choice
        app_nav_ui.focus_heading('[data-ppa-heading="us"]', nonce=str(S.get("ppa_de_import_seen")))
    st.caption("Compare two US bids against a buyer's remaining volume. Bid volumes are used as entered; "
               "co-benefits come from the US five-dimension scoring, Scope 2 evidence from what each bid supplies.")
    if handoff and not _us_imp_market:
        st.caption("Imported demand is not applied here "
                   + ("until you choose a market above." if _us_handoff and S.get("ppa_imp_market") is None
                      else "(the scenario is not a US scenario, or another market was chosen).")
                   + " This comparison uses manual buyer entry.")
    if _us_imp_market:
        st.radio("Buyer demand", ["imported", "manual"], horizontal=True, key="ppa_us_buyer_src",
                 format_func=lambda k: (f"Imported — Decarb scenario {handoff['scenario_id']}"
                                        if k == "imported" else "Manual entry"))
    ctx = _us_buyer_ctx()
    if ctx["imported"]:
        _sites = ctx["sites"]
        _post = sum(x["post_retrofit_grid_demand_kwh"] for x in _sites)
        _gen = sum(x["onsite_generation_kwh"] for x in _sites)
        _who = _sites[0]["building"] if len(_sites) == 1 else f"portfolio of {len(_sites)} sites"
        st.info(f"**Imported buyer demand — Decarb scenario {handoff['scenario_id']}:** "
                f"{ctx['original']:,.3f} MWh/yr ({ctx['kwh']:,} kWh/yr) {ui.LABEL_GRID_IMPORTS.lower()} "
                f"({ui.scenario_basis(handoff)}; {handoff['scenario_label']}) · {_who} · buyer location "
                f"{'; '.join(x['location_text'] for x in _sites)} · market {ctx['market']} (eGRID subregion) · "
                f"forecast year {ctx['year']} · units MWh/yr · time resolution: {handoff['time_resolution']} "
                "(no hourly profile imported).")
        st.caption(f"{ui.LABEL_POST_RETROFIT}: {_post / 1000:,.3f} MWh/yr; on-site generation (self-used): "
                   f"{_gen / 1000:,.3f} MWh/yr. Applied before any existing-procurement adjustment.")
        st.number_input("Buyer demand for this comparison (MWh/yr)", min_value=0.001, step=10.0, format="%.3f",
                        key="ppa_us_imp_mwh", disabled=S.ppa_us_load_profile == "upload",
                        help="The original forecast is kept and shown next to any other value you enter.")
    else:
        m1, m2, m3 = st.columns(3)
        m1.text_input("Buyer name", key="ppa_us_man_name")
        m1.text_input("Buyer load location", key="ppa_us_man_loc", placeholder="City, ZIP")
        m2.selectbox("Buyer state", _ALL_STATES, key="ppa_us_man_state")
        m2.caption(f"Market: {_us_state_market(S.ppa_us_man_state)} (eGRID subregion from the state)")
        m3.number_input("Buyer annual demand (MWh/yr)", min_value=0.001, step=10.0, format="%.3f", key="ppa_us_man_mwh")
        m3.number_input("Forecast / reporting year", min_value=2020, max_value=2060, step=1, key="ppa_us_man_year")
    st.radio("Hourly load profile", ["annual", "upload"], horizontal=True, key="ppa_us_load_profile",
             format_func={"annual": "None — annual only" + (" (as imported)" if ctx["imported"] else ""),
                          "upload": "Upload hourly profile (CSV, 8,760 kWh values)"}.get)
    if S.ppa_us_load_profile == "upload":
        _up = st.file_uploader("Hourly load profile (kWh per hour, one column, 8,760 rows)", type="csv",
                               key="ppa_us_upload")
        if _up is not None and S.get("ppa_us_upload_id") != _up.file_id:
            try:
                S["ppa_us_upload_kwh"] = ui.parse_hourly_csv(_up.getvalue())
                S["ppa_us_upload_name"], S["ppa_us_upload_id"] = _up.name, _up.file_id
            except Exception as exc:
                S.pop("ppa_us_upload_kwh", None)
                st.error(f"Could not read the hourly profile: {exc}")
        if S.get("ppa_us_upload_kwh"):
            st.caption(f"Uploaded {S['ppa_us_upload_name']}: {sum(S['ppa_us_upload_kwh']) / 1000:,.1f} MWh/yr. "
                       "The comparison uses this total as the buyer demand.")
    else:
        st.caption(f"{ui.HOURLY_NOT_ASSESSED} with annual-only demand. Upload an hourly load profile, and an "
                   "hourly generation profile for a bid, to assess hourly matching.")

    st.markdown("**Existing procurement** — positions you already hold")
    _ex = _us_existing(ctx)
    if S.ppa_us_existing:
        st.dataframe(pd.DataFrame([{
            "Type": p["type"], "Category": p["category"], "MWh/yr": p["mwh_per_yr"],
            "Term": f"{p['start_year']}–{p['end_year']}", "Market": p["market"], "Status": p["status"],
            "Applies": ("yes — " if p["applies"] else "no — ") + p["reason"], "Description": p["description"],
        } for p in _ex["positions"]]), width="stretch", hide_index=True)
        rc1, rc2, rc3 = st.columns([3, 1.2, 1], vertical_alignment="bottom")
        _names = [f"{j}. {p['kind']} — {p['mwh_per_yr']:,.3f} MWh/yr, {p['status'].lower()}"
                  for j, p in enumerate(S.ppa_us_existing, 1)]
        rc1.selectbox("Change or remove a position", list(range(len(_names))), index=None, key="ppa_us_ex_remove",
                      format_func=_names.__getitem__)
        _picked = S.get("ppa_us_ex_remove")
        _to = up.CONFIRMED if _picked is None or S.ppa_us_existing[_picked]["status"] != up.CONFIRMED else up.UNCONFIRMED
        rc2.button(f"Mark {_to.lower()}", key="ppa_btn_us_ex_status", on_click=_set_status, args=("us", _to),
                   disabled=_picked is None, width="stretch")
        rc3.button("Remove", key="ppa_btn_us_ex_remove", on_click=_remove_position, disabled=_picked is None, width="stretch")
    (st.warning if _ex["zero_assumption"] or _ex["unconfirmed_mwh"] else st.caption)(f"{_ex['label']}.")
    _us_hourly = S.get("ppa_us_upload_kwh") if S.ppa_us_load_profile == "upload" else None
    _input_chain(ctx["original"], sum(_us_hourly) / 1000 if _us_hourly else ctx["mwh"], _ex, ctx["imported"])
    with st.expander("Add an existing position", key="ppa_us_ex_panel", on_change="rerun"):
        a1, a2, a3 = st.columns(3)
        a1.selectbox("Type", list(up.EXISTING_TYPES), key="ppa_us_ex_kind",
                     help="Physical supply and attribute-only / financial positions are reported separately.")
        a1.caption(f"Category: {up.EXISTING_TYPES[S.ppa_us_ex_kind]}")
        a2.number_input("Annual volume (MWh/yr)", min_value=0.0, step=10.0, format="%.3f", key="ppa_us_ex_mwh")
        a2.selectbox("Market", [up.ALL_US] + sorted({ctx["market"], "RFCE", "RFCW", "ERCT", "CAMX", "NYUP",
                                                      "SRMW", "NEWE"}), key="ppa_us_ex_market")
        a3.number_input("Start year", min_value=2000, max_value=2060, step=1, key="ppa_us_ex_start")
        a3.number_input("End year", min_value=2000, max_value=2060, step=1, key="ppa_us_ex_end")
        a1.radio("Status", [up.CONFIRMED, up.UNCONFIRMED], horizontal=True, key="ppa_us_ex_status")
        a2.text_input("Description (optional)", key="ppa_us_ex_desc")
        a3.button("Add position", key="ppa_btn_us_ex_add", on_click=_add_position, width="stretch")
        if S.get("_ppa_us_ex_error"):
            st.error(S.pop("_ppa_us_ex_error"))

    st.markdown("**Bids** — enter two offers; volumes are used exactly as entered")
    _rem_now = max(ctx["mwh"] - ui.deducted_mwh(_ex), 0.0)
    st.button(f"Fill both bids with synthetic demo values sized around {_rem_now or ctx['mwh']:,.1f} MWh/yr",
              key="ppa_btn_us_synth", on_click=_fill_synthetic,
              help="Writes two SYNTHETIC bids (about 90% and 115% of the remaining volume) into the forms. "
                   "They stay as entered afterwards, also when you import a different scenario.")
    for i, col in zip((1, 2), st.columns(2)):
        with col, st.container(border=True):
            if S[f"ppa_usb{i}_synthetic"]:
                st.markdown(f'<span class="ppa-synth">{up.SYNTHETIC_LABEL}</span>', unsafe_allow_html=True)
            st.text_input("Bid name", key=f"ppa_usb{i}_name")
            st.text_input("Developer (optional)", key=f"ppa_usb{i}_dev")
            c1, c2 = st.columns(2)
            c1.selectbox("Technology", [t.value for t in Technology], key=f"ppa_usb{i}_tech")
            c2.selectbox("Offtake / instrument", [o.value for o in OfftakeStructure], key=f"ppa_usb{i}_offtake")
            st.caption("Delivery: " + up.OFFTAKE_CATEGORY[OfftakeStructure(S[f'ppa_usb{i}_offtake'])])
            c1.selectbox("Generation state", _ALL_STATES, key=f"ppa_usb{i}_state")
            c2.text_input("Generation county", key=f"ppa_usb{i}_county")
            c1.number_input("Latitude", format="%.4f", key=f"ppa_usb{i}_lat")
            c2.number_input("Longitude", format="%.4f", key=f"ppa_usb{i}_lng")
            c1.number_input("Capacity (MW)", min_value=0.001, step=1.0, format="%.3f", key=f"ppa_usb{i}_cap")
            c2.number_input("Expected annual generation (MWh/yr)", min_value=0.0, step=10.0, format="%.1f",
                            key=f"ppa_usb{i}_gen")
            c1.number_input("Contracted share of output (%)", min_value=0.1, max_value=100.0, step=5.0,
                            key=f"ppa_usb{i}_share")
            c2.number_input("Contract term (years)", min_value=1, max_value=30, step=1, key=f"ppa_usb{i}_term")
            c1.number_input("Commercial operation year", min_value=2000, max_value=2045, step=1, key=f"ppa_usb{i}_cod")
            c2.checkbox("Synthetic demo values", key=f"ppa_usb{i}_synthetic",
                        help="Labels this bid SYNTHETIC in the results and exports.")
            _contracted = S[f"ppa_usb{i}_gen"] * S[f"ppa_usb{i}_share"] / 100
            st.caption(f"**Contracted: {_contracted:,.1f} MWh/yr** (generation × contracted share). Generation "
                       f"location: {S[f'ppa_usb{i}_state']} ({_us_state_market(S[f'ppa_usb{i}_state'])}).")
            with st.expander("Scope 2 and additionality evidence supplied with this bid"):
                e1, e2 = st.columns(2)
                e1.text_input("REC tracking registry", key=f"ppa_usb{i}_registry", placeholder="e.g. PJM-GATS, M-RETS")
                e2.number_input("REC vintage year (0 = not stated)", min_value=0, max_value=2060, step=1,
                                key=f"ppa_usb{i}_vintage")
                e1.selectbox("RECs transferred to the buyer", list(_TRI), key=f"ppa_usb{i}_certs")
                e2.selectbox("RECs retired on the buyer's behalf", list(_TRI), key=f"ppa_usb{i}_retired")
                e1.selectbox("Exclusive claim (no double counting)", list(_TRI), key=f"ppa_usb{i}_exclusive")
                e2.selectbox("Supplier not claiming the attributes", list(_TRI), key=f"ppa_usb{i}_supplier")
                e1.selectbox("Certificate granularity", _GRAN, key=f"ppa_usb{i}_gran")
                e2.selectbox("Project status", _STATUS, key=f"ppa_usb{i}_status")
                e1.date_input("Commissioning date", key=f"ppa_usb{i}_comm", value=None)
                e2.date_input("PPA signing date", key=f"ppa_usb{i}_sign", value=None)
                e1.selectbox("PPA cited in project financing", list(_TRI), key=f"ppa_usb{i}_fin")
                e2.number_input("Storage power (MW, 0 = none)", min_value=0.0, step=1.0, key=f"ppa_usb{i}_stor_mw")
                e2.number_input("Storage energy (MWh)", min_value=0.0, step=1.0, key=f"ppa_usb{i}_stor_mwh")
                _gp = e1.file_uploader("Hourly generation profile (CSV, 8,760 MWh values)", type="csv",
                                       key=f"ppa_usb{i}_profile_up")
                if _gp is not None and S.get(f"ppa_usb{i}_profile_id") != _gp.file_id:
                    try:
                        S[f"ppa_usb{i}_profile"] = ui.parse_hourly_csv(_gp.getvalue())
                        S[f"ppa_usb{i}_profile_name"], S[f"ppa_usb{i}_profile_id"] = _gp.name, _gp.file_id
                    except Exception as exc:
                        S.pop(f"ppa_usb{i}_profile", None)
                        st.error(f"Could not read the generation profile: {exc}")
                if S.get(f"ppa_usb{i}_profile"):
                    st.caption(f"Generation profile {S[f'ppa_usb{i}_profile_name']}: "
                               f"{sum(S[f'ppa_usb{i}_profile']):,.1f} MWh/yr — used as the bid's generation.")

    if st.button("Run US buyer comparison", type="primary", width="stretch", key="ppa_btn_us") and _weights_ok():
        try:
            _bids = [_bid_from_state(1), _bid_from_state(2)]
            for b in _bids:
                if b.annual_generation_mwh <= 0 and not b.generation_profile_mwh:
                    raise ValueError(f"{b.name}: enter the expected annual generation (or fill the synthetic demo bids)")
            _hourly = S.get("ppa_us_upload_kwh") if S.ppa_us_load_profile == "upload" else None
            if S.ppa_us_load_profile == "upload" and not _hourly:
                raise ValueError("Upload an hourly load profile first, or choose annual only")
            if ctx["imported"]:
                buyer = up.buyer_from_import(handoff, ctx["market"], ctx["mwh"], _hourly, S.get("ppa_us_upload_name", ""))
                source = up.source_from_import(handoff, ctx["market"], buyer)
            else:
                buyer = up.manual_buyer(S.ppa_us_man_name, S.ppa_us_man_loc.strip() or S.ppa_us_man_state,
                                        ctx["market"], S.ppa_us_man_state, ctx["mwh"], ctx["year"], _hourly,
                                        S.get("ppa_us_upload_name", ""))
                source = None
            with st.spinner("Scoring both bids (five dimensions, Scope 2 evidence, AVERT) ..."):
                from src.output.us_procurement_exports import comparison_pdf, comparison_workbook
                _r = up.run_us_comparison(buyer, _bids, weights, _ex, source, demo=demo, ms_overlay=ms_overlay,
                                          client_profile=S.ppa_profile)
                S["ppa_us_files"] = (comparison_workbook(_r), comparison_pdf(_r))
                S["ppa_us_result"] = _r
                S["ppa_us_run_sig"] = _run_sig("us")
                _remember_run("us", list(S.ppa_us_existing), demo_data=demo, overlay=ms_overlay)
        except Exception as exc:
            S.pop("ppa_us_result", None)
            st.error(f"Comparison failed: {exc}")

    _sig_us = _run_sig("us")
    if S.get("ppa_us_result"):
        _old = S.get("ppa_us_run_sig") != _sig_us
        if _old or _roadmap_changed:
            st.warning(_STALE if _old else _STALE_ROADMAP)
        app_scenarios_ui.save_comparison_panel(S, handoff, "us", {"us": S["ppa_us_result"]}, _old or _roadmap_changed)
        _render_us_results(S["ppa_us_result"], S["ppa_us_files"])


# ── German buyer comparison ──────────────────────────────────────────

_CASE_LABELS = {
    "all":         "All three buyer load cases",
    "annual_only": "Annual MWh only (hourly matching not quantified)",
    "office":      "Office — synthetic weekday-daytime shape",
    "flat_24_7":   "Flat 24/7 — synthetic flat shape",
}
_DE_PROFILE_LABELS = {
    ui.IMPORT_ANNUAL: "None — annual only",
    ui.IMPORT_OFFICE: "Representative office profile — ESTIMATE",
    ui.IMPORT_FLAT: "Representative flat 24/7 profile — ESTIMATE",
}
_GEN_PROFILE_LABELS = {
    dp.PROFILE_NONE: "None supplied — hourly matching not assessed",
    dp.PROFILE_PROXY: "SMARD DE-LU fleet shape — PROXY, not a site yield model",
    dp.PROFILE_UPLOAD: "Upload the offer's hourly profile (CSV, 8,760 MWh values)",
}
_DE_EX_MARKETS = [dp.MARKET, up.ALL_EU, "AT", "NL", "FR", "DK1", "DK2", "PL"]
_STATUS_ICON = {dp.ASSESSED: "✅", dp.PROXY: "🟦", dp.NOT_ASSESSED: "⬜", dp.EVIDENCE_MISSING: "🟨",
                dp.CONTRADICTED: "🟥", dp.ASSUMPTION: "🟨"}


def _de_year() -> int:
    if _imp_sites and S.ppa_de_buyer_src == "imported":
        return int(handoff["target_year"])
    return int(S.ppa_de_man_year)


def _offer_from_state(i: int) -> dp.DeOffer:
    g = lambda f: S[f"ppa_deo{i}_{f}"]                      # noqa: E731
    return dp.DeOffer(
        name=g("name").strip() or f"Offer {'AB'[i - 1]}", technology=g("tech"), instrument=g("instr"),
        contracted_mwh=float(g("mwh")), delivery_start_year=int(g("start")), term_years=int(g("term")),
        delivery_structure=g("delivery"), developer=g("dev"), location=g("loc"), region=g("region"),
        bidding_zone=g("zone"), latitude=g("lat"), longitude=g("lng"), capacity_mw=float(g("cap")),
        project_output_mwh=float(g("out")), price_eur_mwh=g("price"),
        price_basis=g("price_basis") if g("price") is not None else "", price_notes=g("price_notes"),
        demo=bool(g("demo")), storage_mw=float(g("stor_mw")), storage_mwh=float(g("stor_mwh")),
        registry=g("registry"), certs_transferred=_TRI[g("certs")], cancelled_for_buyer=_TRI[g("cancel")],
        exclusive_claim=_TRI[g("excl")], eeg_market_premium=_TRI[g("eeg")],
        supplier_not_claiming=_TRI[g("supplier")], vintage_year=int(g("vintage")) or None,
        granularity=None if g("gran") == "not stated" else g("gran"),
        project_status=None if g("status") == "not stated" else g("status"),
        commissioning_date=g("comm"), ppa_signing_date=g("sign"), cited_in_financing=_TRI[g("fin")],
        profile=g("profile"), profile_mwh=S.get(f"ppa_deo{i}_profile_mwh"),
        profile_name=S.get(f"ppa_deo{i}_profile_name", ""),
        cobenefit_ratings={d: S[f"ppa_deo{i}_cb_{d}"] for d, _ in _DIMS if S[f"ppa_deo{i}_cb_{d}"] is not None})


def _set_offer(i: int, o: dp.DeOffer) -> None:
    vals = {"name": o.name, "dev": o.developer, "tech": o.technology, "instr": o.instrument,
            "delivery": o.delivery_structure, "loc": o.location, "region": o.region, "zone": o.bidding_zone,
            "lat": o.latitude, "lng": o.longitude, "cap": o.capacity_mw, "out": o.project_output_mwh,
            "mwh": o.contracted_mwh, "start": o.delivery_start_year, "term": o.term_years,
            "price": o.price_eur_mwh, "price_basis": o.price_basis or dp.PRICE_BASES[0],
            "price_notes": o.price_notes, "demo": o.demo, "stor_mw": o.storage_mw, "stor_mwh": o.storage_mwh,
            "registry": o.registry, "certs": _TRI_INV[o.certs_transferred], "cancel": _TRI_INV[o.cancelled_for_buyer],
            "excl": _TRI_INV[o.exclusive_claim], "eeg": _TRI_INV[o.eeg_market_premium],
            "supplier": _TRI_INV[o.supplier_not_claiming], "vintage": o.vintage_year or 0,
            "gran": o.granularity or "not stated", "status": o.project_status or "not stated",
            "comm": o.commissioning_date, "sign": o.ppa_signing_date, "fin": _TRI_INV[o.cited_in_financing],
            "profile": o.profile, **{f"cb_{d}": o.cobenefit_ratings.get(d) for d, _ in _DIMS}}
    for k, v in vals.items():
        S[f"ppa_deo{i}_{k}"] = v
    S.pop(f"ppa_deo{i}_profile_mwh", None)


def _fill_fictional() -> None:
    for i, o in enumerate(dp.fictional_offers(_de_year()), 1):
        _set_offer(i, o)
    S.pop("ppa_de_results", None)


def _add_de_position() -> None:
    if S.ppa_de_ex_mwh <= 0:
        S["_ppa_de_ex_error"] = "Enter the position's MWh/yr."
        return
    if S.ppa_de_ex_end < S.ppa_de_ex_start:
        S["_ppa_de_ex_error"] = "The end year is before the start year."
        return
    S.ppa_de_existing = tuple(S.ppa_de_existing) + ({
        "kind": S.ppa_de_ex_kind, "mwh_per_yr": float(S.ppa_de_ex_mwh), "start_year": int(S.ppa_de_ex_start),
        "end_year": int(S.ppa_de_ex_end), "market": S.ppa_de_ex_market, "status": S.ppa_de_ex_status,
        "description": S.ppa_de_ex_desc.strip()},)
    S.ppa_de_ex_mwh = 0.0
    S.ppa_de_ex_desc = ""


def _remove_de_position() -> None:
    i = S.get("ppa_de_ex_remove")
    if i is not None:
        S.ppa_de_existing = tuple(p for j, p in enumerate(S.ppa_de_existing) if j != i)
        S.pop("ppa_de_ex_remove", None)


def _render_de_results(r: dict, case: str, files: tuple) -> None:
    """One comparison, in decision order: requirement, offers and volume fit, commercial
    terms, gaps and the decisions they affect — then each separate result."""
    comp = r["comparison"]
    s = comp["procurement_summary"]
    src = comp.get("source_scenario")
    ex = s["existing_procurement"]
    bids = comp["bids"]
    kt = s["key_tradeoffs"]

    if s["demo"]:
        st.markdown(f'<span class="ppa-synth">{s["demo_label"]}</span>', unsafe_allow_html=True)
    st.info(f"**{dp.decision_text(s)}**")

    st.subheader("1 · Volume to procure")
    chain = ui.demand_chain(comp)
    _demand_chain(chain)
    st.caption(f"**Basis:** {s['demand_source']} — {s['forecast_basis']} · **Market:** {s['market']} (bidding "
               f"zone) · **Buyer location:** {s['buyer_location']} · **Forecast year:** {s['forecast_year']} · "
               f"**Units:** {s['units']} · **Time resolution:** {s['time_resolution']}")
    (st.warning if ex["zero_assumption"] or ex["unconfirmed_mwh"] else st.caption)(
        f"**Existing procurement:** {ex['label']}.")

    st.subheader("2 · Offers and annual volume fit")
    st.dataframe(pd.DataFrame([{
        "Offer": f["bid"] + (" [FICTIONAL]" if f["demo"] else ""),
        "Instrument · delivery": f"{f['instrument']} · {f['delivery_structure']}",
        "Project location": f["generation_location"],
        "Delivery window": f["delivery_window"],
        f"Delivers in {s['forecast_year']}": f["delivers_in_forecast_year"],
        "Contracted (MWh/yr)": f"{f['contracted_exact']:,.3f}",
        f"Volume in {s['forecast_year']} (MWh/yr)": f"{f['volume_in_forecast_year_mwh']:,.3f}",
        f"Coverage ({chain['basis_short']})": f["coverage_label"],
        "Surplus (+) / shortfall (−)": f"{f['surplus_shortfall_mwh_yr']:+,.1f} ({f['fit']})",
    } for f in s["bid_fit"]]), width="stretch", hide_index=True)
    st.caption(s["bid_sizing"]["note"] + ". Coverage is raw (it can exceed 100%). An offer whose delivery "
               "window does not cover the forecast year counts 0 MWh/yr.")

    st.subheader("3 · Commercial terms provided")
    st.dataframe(pd.DataFrame([{
        "Offer": n, "Price": "not supplied" if c["price_eur_mwh"] is None else f"{c['price_eur_mwh']:,.2f} €/MWh",
        "Basis": c["price_basis"], "Delivery": c["delivery_structure"], "Window": c["delivery_window"],
        f"Indicative value {s['forecast_year']}": ("not assessed" if c["indicative_annual_value_eur"] is None
                                                  else f"{c['indicative_annual_value_eur']:,.0f} €/yr"),
        "Note": c["value_basis"] + (f" — {c['price_notes']}" if c["price_notes"] else ""),
    } for n, c in s["commercial_terms"].items()]), width="stretch", hide_index=True)

    st.subheader("4 · Evidence gaps and the decision each affects")
    st.dataframe(pd.DataFrame([{
        "Offer": g["bid"], "Result": g["area"], "Status": f"{_STATUS_ICON.get(g['status'], '')} {g['status']}",
        "Finding": g["finding"], "Decision it affects": g["decision_affected"], "Follow-up": g["follow_up"],
    } for g in s["decision_gaps"]]), width="stretch", hide_index=True)

    st.subheader("5 · Separate results")
    t_v, t_h, t_s2, t_ad, t_cb, t_si = st.tabs(["Annual volume fit", "Hourly matching", "Scope 2 evidence",
                                                "Additionality", "Co-benefits", "System impact"])
    with t_v:
        for f in s["bid_fit"]:
            st.markdown(f"**{f['bid']}** — {f['coverage_label']} of the remaining volume, {chain['basis_short']}; "
                        f"{f['surplus_shortfall_mwh_yr']:+,.1f} MWh/yr ({f['fit']}).")
    with t_h:
        for b in bids:
            h = s["hourly_matching"][b["name"]]
            st.markdown(f"**{b['name']}** — " + (h["label"] if h["assessed"] else f"**{ui.HOURLY_NOT_ASSESSED}**"))
            st.caption((h["detail"] + ". " if h["assessed"] else h["detail"] + ". ")
                       + f"Generation profile: {h['generation_profile']}"
                       + (" — **FLEET PROXY**" if h.get("generation_profile_is_proxy") else ""))
    with t_s2:
        st.dataframe(pd.DataFrame([{
            "Offer": b["name"],
            "ADOPTED (2015) instrument qualification": b["scope2_accounting"]["adopted_view"]["instrument_qualification"]["summary"],
            "PROPOSED deliverability": ("same bidding zone" if b["scope2_accounting"]["proposed_view"]["hourly_matching"]["deliverable"]
                                        else "different bidding zone") + " (draft — not adopted)",
        } for b in bids]), width="stretch", hide_index=True)
        if kt["buyer_side_gaps"]:
            st.caption("**Buyer-side gaps (apply to every offer):** " + "; ".join(kt["buyer_side_gaps"]))
    with t_ad:
        for b in bids:
            ad = b["electricity_system"]["additionality"]
            st.markdown(f"**{b['name']}** — {ad['conclusion']}")
            if ad["missing_evidence"]:
                st.caption("Missing: " + "; ".join(ad["missing_evidence"]))
    with t_cb:
        dims = bids[0]["cobenefits"]["assessment"]["dimensions"]
        st.dataframe(pd.DataFrame(
            [{"Dimension": d.replace("_", " ").capitalize(), "Weight": f"{dims[d]['weight']:.0%}",
              **{b["name"]: ("not supplied" if b["cobenefits"]["assessment"]["dimensions"][d]["score"] is None
                             else f"{b['cobenefits']['assessment']['dimensions'][d]['score']:.1f}"
                             + (" — FLEET PROXY" if b["cobenefits"]["assessment"]["dimensions"][d].get("fleet_proxy")
                                else "")) for b in bids}}
             for d in dims]
            + [{"Dimension": "Composite", "Weight": "",
                **{b["name"]: ("not assessed" if b["cobenefits"]["assessment"]["composite_score"] is None
                               else f"{b['cobenefits']['assessment']['composite_score']:.1f}") for b in bids}}]),
            width="stretch", hide_index=True)
        st.caption("Scored separately — never merged with Scope 2 evidence or volume fit. A dimension with no "
                   "information supplied is not scored.")
    with t_si:
        for b in bids:
            a = b["electricity_system"]["system_impact"]["method_a_average_factor"]
            st.markdown(f"**{b['name']}** — {a['t_co2e_per_year']:,} tCO₂e/yr ({a['label']})")
        st.caption("A displaced-generation estimate for the project, not a Scope 2 figure for the buyer.")

    st.subheader("6 · Key trade-offs")
    st.markdown(kt["headline"])
    for col, b in zip(st.columns(len(bids)), bids):
        with col, st.container(border=True):
            st.markdown(f"**{b['name']}**")
            st.markdown("**Reasons to consider**\n" + "\n".join(f"- {x}" for x in kt["bids"][b["name"]]["reasons_to_consider"]))

    with st.expander("Scope 2 evidence checklist"):
        st.dataframe(pd.DataFrame(r["checklist"]), width="stretch", hide_index=True)
    with st.expander("Weight sensitivity"):
        sens = comp["weight_sensitivity"]
        if kt["headline"].startswith("Co-benefits are not compared"):
            st.caption("Not ranked — " + kt["headline"].split(". ")[0] + ".")
        else:
            st.dataframe(pd.DataFrame([{"Weight set": n, "Ranking": " > ".join(x["ranking"])}
                                       for n, x in sens["rankings"].items()]), width="stretch", hide_index=True)
    with st.expander("Source register"):
        st.dataframe(pd.DataFrame(comp["sources"])[["id", "title", "publisher", "version", "status", "url"]],
                     width="stretch", hide_index=True)
    with st.expander("Full comparison report"):
        st.markdown(r["markdown"])

    fname = f"de_buyer_comparison_{src['scenario_id'] if src else case}"
    d = st.columns(5)
    d[0].download_button("📊 Decision workbook (Excel)", data=files[0], file_name=f"{fname}.xlsx",
                         mime="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
                         width="stretch", key=f"ppa_de_dl_xlsx_{case}")
    d[1].download_button("📄 Decision summary (PDF)", data=files[1], file_name=f"{fname}.pdf",
                         mime="application/pdf", width="stretch", key=f"ppa_de_dl_pdf_{case}")
    d[2].download_button("📝 Report (Markdown)", data=r["markdown"], file_name=f"{fname}.md",
                         mime="text/markdown", width="stretch", key=f"ppa_de_dl_md_{case}")
    d[3].download_button("🧾 Full results (JSON)", data=r["json"], file_name=f"{fname}.json",
                         mime="application/json", width="stretch", key=f"ppa_de_dl_json_{case}")
    d[4].download_button("✅ Evidence checklist (CSV)", data=pd.DataFrame(r["checklist"]).to_csv(index=False),
                         file_name=f"{fname}_evidence_checklist.csv", mime="text/csv",
                         width="stretch", key=f"ppa_de_dl_csv_{case}")


def _offer_form(i: int, year: int) -> None:
    k = lambda f: f"ppa_deo{i}_{f}"                         # noqa: E731
    if S[k("demo")]:
        st.markdown(f'<span class="ppa-synth">{dp.DEMO_LABEL}</span>', unsafe_allow_html=True)
    st.text_input("Offer name", key=k("name"), max_chars=80)
    st.text_input("Developer / seller (optional)", key=k("dev"))
    c1, c2 = st.columns(2)
    c1.selectbox("Technology", dp.TECHNOLOGIES, key=k("tech"))
    c2.selectbox("Instrument", list(dp.INSTRUMENT_CATEGORY), key=k("instr"))
    c1.selectbox("Delivery structure", dp.DELIVERY_STRUCTURES, key=k("delivery"))
    c2.caption("Delivery category: " + dp.INSTRUMENT_CATEGORY[S[k("instr")]])
    c1.text_input("Project location (site / Landkreis)", key=k("loc"))
    c2.selectbox("Bundesland / region", ["", *dp.BUNDESLAENDER], key=k("region"),
                 format_func=lambda x: x or "not stated")
    c1.text_input("Bidding zone", key=k("zone"), help="DE-LU for German and Luxembourg projects.")
    c2.number_input("Capacity (MW, 0 = not stated)", min_value=0.0, step=0.5, format="%.3f", key=k("cap"))
    c1.number_input("Buyer-contracted volume (MWh/yr)", min_value=0.0, step=1.0, format="%.3f", key=k("mwh"))
    c2.number_input("Project expected output (MWh/yr, 0 = not stated)", min_value=0.0, step=1.0, format="%.3f",
                    key=k("out"), help="The whole project's P50 output. Not stated = the contracted volume.")
    c1.number_input("Delivery start year", min_value=2000, max_value=2060, step=1, key=k("start"))
    c2.number_input("Contract term (years)", min_value=1, max_value=30, step=1, key=k("term"))
    _end = int(S[k("start")]) + int(S[k("term")]) - 1
    _ok = int(S[k("start")]) <= year <= _end
    st.caption(f"Delivery {int(S[k('start')])}–{_end}: " + (f"covers the forecast year {year}." if _ok else
               f"**does not cover the forecast year {year}** — counts 0 MWh/yr."))
    c1.number_input("Price (€/MWh) — leave blank if not supplied", min_value=0.0, step=1.0, format="%.2f",
                    key=k("price"), value=None, placeholder="not supplied")
    c2.selectbox("Price basis", dp.PRICE_BASES, key=k("price_basis"), disabled=S[k("price")] is None)
    st.text_input("Price notes (indexation, fees, optional)", key=k("price_notes"))
    st.checkbox("Fictional / demo values", key=k("demo"),
                help="Labels this offer ILLUSTRATIVE / FICTIONAL on screen and in every export.")
    with st.expander("Scope 2 and additionality evidence supplied with this offer"):
        e1, e2 = st.columns(2)
        e1.text_input("HKN registry", key=k("registry"), placeholder="e.g. UBA HKNR")
        e2.number_input("HKN vintage year (0 = not stated)", min_value=0, max_value=2060, step=1, key=k("vintage"),
                        help=f"Checked against the Scope 2 certificate-vintage check year ({dp.VINTAGE_CHECK_YEAR}).")
        e1.selectbox("HKN transferred to the buyer", list(_TRI), key=k("certs"))
        e2.selectbox("HKN cancelled on the buyer's behalf", list(_TRI), key=k("cancel"))
        e1.selectbox("Exclusive claim (no double issuance)", list(_TRI), key=k("excl"))
        e2.selectbox("Receives EEG market premium", list(_TRI), key=k("eeg"),
                     help="§80 EEG: electricity paid under the EEG cannot pass on HKN. 'yes' contradicts the claim.")
        e1.selectbox("Supplier not claiming the attributes", list(_TRI), key=k("supplier"))
        e2.selectbox("Certificate granularity", _GRAN, key=k("gran"))
        e1.selectbox("Project status", _STATUS, key=k("status"))
        e2.selectbox("PPA cited in project financing", list(_TRI), key=k("fin"))
        e1.date_input("Commissioning date", key=k("comm"), value=None)
        e2.date_input("PPA signing date", key=k("sign"), value=None)
        e1.number_input("Storage power (MW, 0 = none)", min_value=0.0, step=0.5, key=k("stor_mw"))
        e2.number_input("Storage energy (MWh)", min_value=0.0, step=0.5, key=k("stor_mwh"))
        e1.number_input("Latitude (optional)", format="%.4f", key=k("lat"), value=None)
        e2.number_input("Longitude (optional)", format="%.4f", key=k("lng"), value=None)
    with st.expander("Hourly generation profile"):
        st.radio("Generation profile", list(_GEN_PROFILE_LABELS), key=k("profile"),
                 format_func=_GEN_PROFILE_LABELS.get)
        if S[k("profile")] == dp.PROFILE_PROXY:
            st.caption("PROXY — the DE-LU fleet-average shape for the technology, scaled to the offer's output. "
                       "Labelled as a proxy in the results and exports.")
        elif S[k("profile")] == dp.PROFILE_UPLOAD:
            _gp = st.file_uploader("Hourly generation (MWh per hour, 8,760 rows)", type="csv", key=k("profile_up"))
            if _gp is not None and S.get(k("profile_id")) != _gp.file_id:
                try:
                    S[k("profile_mwh")] = ui.parse_hourly_csv(_gp.getvalue())
                    S[k("profile_name")], S[k("profile_id")] = _gp.name, _gp.file_id
                except Exception as exc:
                    S.pop(k("profile_mwh"), None)
                    st.error(f"Could not read the generation profile: {exc}")
            if S.get(k("profile_mwh")):
                st.caption(f"{S[k('profile_name')]}: {sum(S[k('profile_mwh')]):,.1f} MWh/yr — used as the "
                           "project's output.")
    with st.expander("Co-benefit information supplied with this offer (optional)"):
        st.caption("A 0–100 rating per dimension from the offer's documents. Blank = not supplied (not scored).")
        cb1, cb2 = st.columns(2)
        for j, (d, lab) in enumerate(_DIMS):
            (cb1 if j % 2 == 0 else cb2).number_input(lab, min_value=0.0, max_value=100.0, step=5.0,
                                                      key=k(f"cb_{d}"), value=None, placeholder="not supplied")


with tab_de:
    st.markdown('<div role="heading" aria-level="2" tabindex="-1" data-ppa-heading="de" '
                'class="ppa-tab-h">German buyer comparison — buyer demand</div>', unsafe_allow_html=True)
    if S.pop("_ppa_focus_de", False):      # arrived from a handoff or market choice
        app_nav_ui.focus_heading('[data-ppa-heading="de"]', nonce=str(S.get("ppa_de_import_seen")))
    st.radio("Offers to compare", [dp.MODE_OFFERS, dp.MODE_DEMO], key="ppa_de_mode", horizontal=True,
             format_func=dp.MODE_LABEL.get)
    _demo_mode = S.ppa_de_mode == dp.MODE_DEMO
    if _demo_mode:
        st.warning(
            "**Illustrative bids.** Both bids are ILLUSTRATIVE — not real projects, developers or offers. "
            "Generation profiles are SMARD DE-LU 2025 fleet shapes (PROXY) scaled to each bid's stated output. "
            "Only in this mode may the bid volumes be scaled to the buyer (demo sizing).")
    else:
        st.caption("Enter two offers as received. Volumes are used exactly as entered — never rescaled. Leave "
                   "price, evidence or hourly data blank if the offer does not supply it: the result then shows "
                   "*not assessed* or *evidence missing*, with the decision each gap affects.")
    _src_opts = ["imported", "manual"] if _imp_sites else ["manual"]
    if handoff and not _imp_sites:
        st.caption(f"The imported scenario's sites are in {', '.join(sorted({s['grid_region'] or 'an undetermined zone' for s in handoff['sites']}))}; "
                   f"this comparison evaluates {ui.BIDDING_ZONE_DE}. "
                   + ("Choose a buyer market above to apply the DE-LU sites' demand; until then this "
                      "comparison uses manual buyer entry." if _de_sites and S.get("ppa_imp_market") is None
                      else "Imported demand is not applied here; this comparison uses manual buyer entry."))
    if _imp_sites:
        st.radio("Buyer demand", _src_opts, horizontal=True, key="ppa_de_buyer_src",
                 format_func=lambda k: (f"Imported — Decarb scenario {handoff['scenario_id']}"
                                        if k == "imported" else "Manual entry"))
    imported = _imp_sites and S.ppa_de_buyer_src == "imported"
    _year = _de_year()

    if imported:
        _imp_kwh = sum(s["net_grid_demand_kwh"] for s in _imp_sites)
        _imp_mwh = _imp_kwh / 1000
        _s0 = _imp_sites[0]
        if len(_imp_sites) < len(handoff["sites"]):
            st.caption("Only sites in DE-LU are included: "
                       + ", ".join(s["building"] for s in _imp_sites) + ".")
        st.info(f"**Imported buyer demand — Decarb scenario {handoff['scenario_id']}:** "
                f"{_imp_mwh:,.3f} MWh/yr ({_imp_kwh:,} kWh/yr) {ui.LABEL_GRID_IMPORTS.lower()} "
                f"({ui.scenario_basis(handoff)}; {handoff['scenario_label']}) · {_s0['location_text']} · bidding "
                f"zone {_s0['grid_region']} · forecast year {_year} · units MWh/yr · time resolution: "
                f"{handoff['time_resolution']} (no hourly profile imported).")
        b1, b2 = st.columns(2)
        with b1:
            st.number_input("Buyer demand for this comparison (MWh/yr)", min_value=0.001, step=1.0,
                            format="%.3f", key="ppa_de_imp_mwh",
                            disabled=S.ppa_de_imp_profile == ui.IMPORT_UPLOAD)
            _over = abs(S.ppa_de_imp_mwh - _imp_mwh) > 0.0005
            st.caption(f"Original (imported): {_imp_mwh:,.3f} MWh/yr {ui.LABEL_GRID_IMPORTS.lower()}"
                       + (f" — **overridden: {S.ppa_de_imp_mwh:,.3f} MWh/yr used**"
                          if _over and S.ppa_de_imp_profile != ui.IMPORT_UPLOAD else ""))
            st.text_input("Buyer load location", key="ppa_de_imp_loc")
        with b2:
            st.text_input("Bidding zone", key="ppa_de_imp_zone",
                          help=f"Imported: {_s0['grid_region']} ({_s0['grid_region_basis']})")
            st.text_input("Region", key="ppa_de_imp_region")
        st.radio("Hourly load profile", [ui.IMPORT_ANNUAL, ui.IMPORT_OFFICE, ui.IMPORT_FLAT, ui.IMPORT_UPLOAD],
                 key="ppa_de_imp_profile", format_func={
                     ui.IMPORT_ANNUAL: "None — annual only (as imported)",
                     ui.IMPORT_OFFICE: "Representative office profile — ESTIMATE",
                     ui.IMPORT_FLAT: "Representative flat 24/7 profile — ESTIMATE",
                     ui.IMPORT_UPLOAD: "Upload hourly profile (CSV, 8,760 kWh values)"}.get)
        if S.ppa_de_imp_profile == ui.IMPORT_ANNUAL:
            st.info(ui.hourly_note(_s0["building_type"], _s0["location_text"]))
        elif S.ppa_de_imp_profile == ui.IMPORT_UPLOAD:
            _up = st.file_uploader("Hourly load profile (kWh per hour, one column, 8,760 rows)",
                                   type="csv", key="ppa_de_imp_upload")
            if _up is not None and S.get("ppa_de_imp_upload_id") != _up.file_id:
                try:
                    S["ppa_de_imp_upload_kwh"] = ui.parse_hourly_csv(_up.getvalue())
                    S["ppa_de_imp_upload_name"] = _up.name
                    S["ppa_de_imp_upload_id"] = _up.file_id
                except Exception as exc:
                    S.pop("ppa_de_imp_upload_kwh", None)
                    st.error(f"Could not read the hourly profile: {exc}")
            if S.get("ppa_de_imp_upload_kwh"):
                _tot = sum(S["ppa_de_imp_upload_kwh"]) / 1000
                st.caption(f"Uploaded {S['ppa_de_imp_upload_name']}: {_tot:,.1f} MWh/yr. The comparison "
                           f"uses this total (imported annual figure: {_imp_mwh:,.3f} MWh/yr).")
        else:
            st.warning("**ESTIMATE.** A representative shape scaled to the annual demand. It is not this "
                       "building's metered load, and the report and exports label it as an estimate.")
    else:
        c1, c2, c3 = st.columns(3)
        if _demo_mode:
            c1.selectbox("Buyer load case", ["all", *ui.LOAD_CASES], format_func=_CASE_LABELS.get, key="ppa_de_case")
        else:
            c1.text_input("Buyer name", key="ppa_de_man_name")
            c1.radio("Hourly load profile", list(_DE_PROFILE_LABELS), key="ppa_de_man_profile",
                     format_func=_DE_PROFILE_LABELS.get)
        c2.selectbox("Buyer city", sorted(ui.GERMAN_CITIES), key="ppa_de_city")
        c2.caption(f"Market: {ui.BIDDING_ZONE_DE} (bidding zone)")
        c3.number_input("Buyer annual demand (MWh/yr)", min_value=0.001, step=10.0, format="%.3f", key="ppa_de_mwh")
        c3.number_input("Forecast year", min_value=2020, max_value=2060, step=1, key="ppa_de_man_year")

    with st.expander("Deliverability rule, carbon value and marginal factor"):
        c1, c2, c3 = st.columns(3)
        c1.selectbox("Deliverability rule", sorted(ui.DE_RULES),
                     format_func=lambda k: f"{ui.DE_RULES[k].name} — {ui.DE_RULES[k].status_label.split(' (')[0]}",
                     key="ppa_de_rule")
        c2.checkbox("Monetise avoided CO₂ (illustrative bids)", key="ppa_de_carbon_on",
                    help="Off = no monetised CO₂ items (CLI: --carbon-value none)")
        c2.number_input("Carbon value (€/tCO₂) — ASSUMPTION, unverified", min_value=0.0, step=10.0,
                        key="ppa_de_carbon", disabled=not S.ppa_de_carbon_on)
        c3.checkbox("Use a marginal emission factor", key="ppa_de_mef_on")
        c3.number_input("Marginal EF (tCO₂/MWh) — ASSUMPTION", min_value=0.0, max_value=2.0, step=0.05,
                        format="%.3f", key="ppa_de_mef", disabled=not S.ppa_de_mef_on)

    st.markdown("**Existing procurement** — positions you already hold")
    _market = (S.ppa_de_imp_zone.strip() or dp.MARKET) if imported else dp.MARKET
    _ex = dp.existing(list(S.ppa_de_existing), _year, _market)
    if S.ppa_de_existing:
        st.dataframe(pd.DataFrame([{
            "Type": p["type"], "Category": p["category"], "MWh/yr": p["mwh_per_yr"],
            "Term": f"{p['start_year']}–{p['end_year']}", "Market": p["market"], "Status": p["status"],
            "Applies": ("yes — " if p["applies"] else "no — ") + p["reason"], "Description": p["description"],
        } for p in _ex["positions"]]), width="stretch", hide_index=True)
        rc1, rc2, rc3 = st.columns([3, 1.2, 1], vertical_alignment="bottom")
        _names = [f"{j}. {p['kind']} — {p['mwh_per_yr']:,.3f} MWh/yr, {p['status'].lower()}"
                  for j, p in enumerate(S.ppa_de_existing, 1)]
        rc1.selectbox("Change or remove a position", list(range(len(_names))), index=None, key="ppa_de_ex_remove",
                      format_func=_names.__getitem__)
        _picked = S.get("ppa_de_ex_remove")
        _to = up.CONFIRMED if _picked is None or S.ppa_de_existing[_picked]["status"] != up.CONFIRMED else up.UNCONFIRMED
        rc2.button(f"Mark {_to.lower()}", key="ppa_btn_de_ex_status", on_click=_set_status, args=("de", _to),
                   disabled=_picked is None, width="stretch")
        rc3.button("Remove", key="ppa_btn_de_ex_remove", on_click=_remove_de_position, disabled=_picked is None, width="stretch")
    (st.warning if _ex["zero_assumption"] or _ex["unconfirmed_mwh"] else st.caption)(f"{_ex['label']}.")
    if imported:
        _de_hourly = S.get("ppa_de_imp_upload_kwh") if S.ppa_de_imp_profile == ui.IMPORT_UPLOAD else None
        _input_chain(_imp_mwh, sum(_de_hourly) / 1000 if _de_hourly else S.ppa_de_imp_mwh, _ex, True)
    else:
        _input_chain(S.ppa_de_mwh, S.ppa_de_mwh, _ex, False)
    with st.expander("Add an existing position", key="ppa_de_ex_panel", on_change="rerun"):
        a1, a2, a3 = st.columns(3)
        a1.selectbox("Type", list(up.DE_EXISTING_TYPES), key="ppa_de_ex_kind",
                     help="Physical supply and attribute-only / financial positions are reported separately.")
        a1.caption(f"Category: {up.DE_EXISTING_TYPES[S.ppa_de_ex_kind]}")
        a2.number_input("Annual volume (MWh/yr)", min_value=0.0, step=1.0, format="%.3f", key="ppa_de_ex_mwh")
        a2.selectbox("Market", _DE_EX_MARKETS, key="ppa_de_ex_market")
        a3.number_input("Start year", min_value=2000, max_value=2060, step=1, key="ppa_de_ex_start")
        a3.number_input("End year", min_value=2000, max_value=2060, step=1, key="ppa_de_ex_end")
        a1.radio("Status", [up.CONFIRMED, up.UNCONFIRMED], horizontal=True, key="ppa_de_ex_status")
        a2.text_input("Description (optional)", key="ppa_de_ex_desc")
        a3.button("Add position", key="ppa_btn_de_ex_add", on_click=_add_de_position, width="stretch")
        if S.get("_ppa_de_ex_error"):
            st.error(S.pop("_ppa_de_ex_error"))

    if _demo_mode:
        st.selectbox("Bid volumes (demo sizing — this mode only)", [ui.SIZING_AUTO, ui.SIZING_OFFERED, ui.SIZING_SCALED],
                     key="ppa_de_bid_sizing", format_func={
                         ui.SIZING_AUTO: "Auto — scale the illustrative bids when they dwarf the buyer",
                         ui.SIZING_OFFERED: "As offered (illustrative ~90–95 GWh/yr contracted)",
                         ui.SIZING_SCALED: "Scaled to the remaining volume (demo)"}.get,
                     help="The illustrative bids are utility-scale. Scaling sizes both pro rata (relative sizes "
                          "kept); co-benefit and Scope 2 evidence findings do not change.")
    else:
        st.markdown("**Offers** — enter two offers; volumes are used exactly as entered")
        st.button("Fill both offers with fictional example values", key="ppa_btn_de_fictional",
                  on_click=_fill_fictional,
                  help="Writes two clearly FICTIONAL offers (labelled in every output) into the forms. Edit any field.")
        for i, col in zip((1, 2), st.columns(2)):
            with col, st.container(border=True):
                st.markdown(f"**Offer {'AB'[i - 1]}**")
                _offer_form(i, _year)

    _sig = _run_sig("de")      # edits after a run are flagged, not shown beside stale figures
    if st.button("Run German buyer comparison", type="primary", width="stretch", key="ppa_btn_de") and _weights_ok():
        _kw = dict(rule=S.ppa_de_rule, weights=weights, client_profile=S.ppa_profile,
                   carbon_value=S.ppa_de_carbon if S.ppa_de_carbon_on else None,
                   marginal_ef=S.ppa_de_mef if S.ppa_de_mef_on else None)
        try:
            from src.output.de_procurement_exports import comparison_pdf, comparison_workbook
            if imported:
                buyer = ui.imported_buyer(
                    handoff, S.ppa_de_imp_mwh, S.ppa_de_imp_loc.strip() or _s0["location_text"],
                    S.ppa_de_imp_zone.strip(), S.ppa_de_imp_region.strip(), S.ppa_de_imp_profile,
                    upload_kwh=S.get("ppa_de_imp_upload_kwh"), upload_name=S.get("ppa_de_imp_upload_name", ""))
                _src = ui.source_scenario(handoff, buyer, S.ppa_de_imp_profile)
                _buyers = {f"scenario_{handoff['scenario_id']}": buyer}
            else:
                _src = None
                if _demo_mode:
                    _cases = ui.LOAD_CASES if S.ppa_de_case == "all" else (S.ppa_de_case,)
                    _buyers = {c: dp.german_buyer(c, S.ppa_de_city, S.ppa_de_mwh) for c in _cases}
                else:
                    _buyers = {"manual": dp.manual_buyer(S.ppa_de_man_name, S.ppa_de_city, S.ppa_de_mwh,
                                                         S.ppa_de_man_profile)}
            if _demo_mode:
                _runs = {c: dp.run_de_comparison(b, dp.MODE_DEMO, _year, _ex, source=_src,
                                                 sizing=S.ppa_de_bid_sizing, **_kw) for c, b in _buyers.items()}
            else:
                _offers = [_offer_from_state(1), _offer_from_state(2)]
                _runs = {c: dp.run_de_comparison(b, dp.MODE_OFFERS, _year, _ex, offers=_offers, source=_src, **_kw)
                         for c, b in _buyers.items()}
            with st.spinner("Writing the decision workbook and PDF ..."):
                S["ppa_de_files"] = {c: (comparison_workbook(r), comparison_pdf(r)) for c, r in _runs.items()}
            S["ppa_de_results"], S["ppa_de_run_sig"] = _runs, _sig
            _remember_run("de", list(S.ppa_de_existing), mode=S.ppa_de_mode, deliverability_rule=S.ppa_de_rule,
                          carbon_value=_kw["carbon_value"], marginal_ef=_kw["marginal_ef"])
        except Exception as exc:
            S.pop("ppa_de_results", None)
            st.error(f"Comparison failed: {exc}")

    de_results = S.get("ppa_de_results")
    if de_results and S.get("ppa_de_files"):
        _old = S.get("ppa_de_run_sig") != _sig
        if _old or _roadmap_changed:
            st.warning(_STALE if _old else _STALE_ROADMAP)
        app_scenarios_ui.save_comparison_panel(S, handoff, "de", de_results, _old or _roadmap_changed)

        def _case_label(c: str) -> str:
            src = de_results[c]["comparison"].get("source_scenario")
            return (f"Decarb scenario {src['scenario_id']}" if src else
                    "Manual buyer" if c == "manual" else _CASE_LABELS[c])

        for case, case_tab in zip(de_results, st.tabs([_case_label(c) for c in de_results])):
            with case_tab:
                _render_de_results(de_results[case], case, S["ppa_de_files"][case])

        if len(de_results) > 1:
            buf = io.BytesIO()
            with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as zf:
                for case, r in de_results.items():
                    zf.writestr(f"{case}.md", r["markdown"])
                    zf.writestr(f"{case}.json", r["json"])
                    zf.writestr(f"{case}.xlsx", S["ppa_de_files"][case][0])
                    zf.writestr(f"{case}.pdf", S["ppa_de_files"][case][1])
            st.download_button("🗂 Download all load cases (ZIP: Excel, PDF, Markdown, JSON)", data=buf.getvalue(),
                               file_name="de_buyer_comparison.zip", mime="application/zip", width="stretch",
                               key="ppa_de_dl_zip")
