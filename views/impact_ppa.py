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
from src.procurement_handoff import HANDOFF_KEY, handoff_title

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
    # German two-bid pilot
    "ppa_de_case":      "all",
    "ppa_de_city":      "Munich",
    "ppa_de_mwh":       100_000.0,
    "ppa_de_rule":      "de_lu_zonal",
    "ppa_de_carbon_on": True,
    "ppa_de_carbon":    300.0,
    "ppa_de_mef_on":    False,
    "ppa_de_mef":       0.40,
    # Buyer demand imported from a Decarb scenario (keys reset when a new import arrives)
    "ppa_de_buyer_src":   "manual",
    "ppa_de_imp_mwh":     1.0,
    "ppa_de_imp_loc":     "",
    "ppa_de_imp_zone":    ui.BIDDING_ZONE_DE,
    "ppa_de_imp_region":  "",
    "ppa_de_imp_profile": ui.IMPORT_ANNUAL,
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
</style>
""", unsafe_allow_html=True)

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
_imp_sites = ui.de_lu_sites(handoff) if handoff else []
if handoff and S.get("ppa_de_import_seen") != handoff["scenario_id"]:
    # A new import pre-fills the German buyer; every field stays editable.
    _mwh = sum(s["net_grid_demand_kwh"] for s in (_imp_sites or handoff["sites"])) / 1000
    _s0 = (_imp_sites or handoff["sites"])[0]
    S.ppa_de_buyer_src = "imported" if _imp_sites else "manual"
    S.ppa_de_imp_mwh = max(round(_mwh, 3), 0.001)
    S.ppa_de_imp_loc = " ".join(x for x in (_s0["location"]["municipality"], _s0["location"]["postcode"]) if x)
    S.ppa_de_imp_zone = _s0["grid_region"] or ""
    S.ppa_de_imp_region = _s0["location"]["region"] or ""
    S.ppa_de_imp_profile = ui.IMPORT_ANNUAL
    S.pop("ppa_de_imp_upload_kwh", None)
    S.pop("ppa_de_results", None)          # results of a previous source would be mislabelled
    S["ppa_de_import_seen"] = handoff["scenario_id"]


def _clear_import() -> None:
    S.pop(HANDOFF_KEY, None)
    S.pop("ppa_de_import_seen", None)
    S.ppa_de_buyer_src = "manual"


if handoff:
    _t = handoff["totals"]
    _gen = _t["onsite_generation_kwh"]
    st.info(
        f"**Demand imported from Decarb Scenario {handoff['scenario_id']}** — {handoff_title(handoff)}. "
        f"**{_t['net_grid_demand_kwh']:,} kWh/yr** post-retrofit grid demand"
        + (f" (net of {_gen:,} kWh/yr on-site generation; {_t['post_retrofit_grid_demand_kwh']:,} kWh/yr "
           "before it)." if _gen else ".")
    )
    st.markdown("**Procurement sizing** — annual figures from the decarb scenario")
    m1, m2, m3, m4 = st.columns(4)
    m1.metric("Annual MWh to procure", f"{_t['net_grid_demand_kwh'] / 1000:,.1f}",
              help="Post-retrofit grid electricity net of the scenario's on-site generation.")
    m2.metric("Post-retrofit grid demand", f"{_t['post_retrofit_grid_demand_kwh'] / 1000:,.1f} MWh")
    m3.metric("On-site generation (self-used)", f"{_gen / 1000:,.1f} MWh")
    _base = _t["baseline_grid_kwh"]
    m4.metric("Baseline grid electricity", f"{_base / 1000:,.1f} MWh",
              f"{(_t['net_grid_demand_kwh'] - _base) / max(_base, 1):+.0%} to procure vs baseline",
              delta_color="off")
    with st.expander(f"Scenario details — {handoff['scenario_label']}"):
        st.caption(f"Client: {handoff['client_name']} · analysis date {handoff['analysis_date']} · "
                   f"time resolution: {handoff['time_resolution']}")
        st.dataframe(pd.DataFrame([{
            "Building": s["building"], "Type": s["building_type"], "Location": s["location_text"],
            "Grid region": s["grid_region"] or "not determined",
            "Baseline grid kWh/yr": s["baseline_grid_kwh"],
            "Post-retrofit grid kWh/yr": s["post_retrofit_grid_demand_kwh"],
            "On-site generation kWh/yr": s["onsite_generation_kwh"],
            "Net grid kWh/yr": s["net_grid_demand_kwh"], "Measures": s["measure_count"],
        } for s in handoff["sites"]]), width="stretch", hide_index=True)
        if handoff["measures"]:
            st.markdown("**Measures in the scenario**")
            st.dataframe(pd.DataFrame(handoff["measures"]), width="stretch", hide_index=True)
        for _n in handoff["notes"]:
            st.caption(_n)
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


tab_us, tab_batch, tab_de = st.tabs(
    ["📍 US single project", "📋 US batch / RFP comparison", "🇩🇪 German two-bid pilot"])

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

# ── German two-bid pilot ─────────────────────────────────────────────

_CASE_LABELS = {
    "all":         "All three buyer load cases",
    "annual_only": "Annual MWh only (hourly matching not quantified)",
    "office":      "Office — synthetic weekday-daytime shape",
    "flat_24_7":   "Flat 24/7 — synthetic flat shape",
}

with tab_de:
    st.warning(
        "**Illustrative pilot.** Both bids are ILLUSTRATIVE — not real projects, developers or offers. "
        "Generation profiles are SMARD DE-LU 2025 fleet shapes scaled to each bid's stated output. "
        "Co-benefit weights come from the sidebar."
    )
    _src_opts = ["imported", "manual"] if _imp_sites else ["manual"]
    if handoff and not _imp_sites:
        st.caption(f"The imported scenario's sites are in {', '.join(sorted({s['grid_region'] or 'an undetermined zone' for s in handoff['sites']}))}; "
                   f"both pilot bids are in {ui.BIDDING_ZONE_DE}, so this comparison uses manual buyer entry.")
    if _imp_sites:
        st.radio("Buyer demand", _src_opts, horizontal=True, key="ppa_de_buyer_src",
                 format_func=lambda k: (f"Imported — Decarb scenario {handoff['scenario_id']}"
                                        if k == "imported" else "Manual entry"))
    imported = _imp_sites and S.ppa_de_buyer_src == "imported"

    if imported:
        _imp_mwh = sum(s["net_grid_demand_kwh"] for s in _imp_sites) / 1000
        _s0 = _imp_sites[0]
        if len(_imp_sites) < len(handoff["sites"]):
            st.caption("Only sites in DE-LU are included: "
                       + ", ".join(s["building"] for s in _imp_sites) + ".")
        b1, b2 = st.columns(2)
        with b1:
            st.number_input("Annual consumption to procure (MWh/yr)", min_value=0.001, step=1.0,
                            format="%.1f", key="ppa_de_imp_mwh",
                            disabled=S.ppa_de_imp_profile == ui.IMPORT_UPLOAD)
            _over = abs(S.ppa_de_imp_mwh - _imp_mwh) > 0.05
            st.caption(f"Imported: {_imp_mwh:,.1f} MWh/yr net grid demand"
                       + (" — **overridden**" if _over and S.ppa_de_imp_profile != ui.IMPORT_UPLOAD else ""))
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
                           f"uses this total (imported annual figure: {_imp_mwh:,.1f} MWh/yr).")
        else:
            st.warning("**ESTIMATE.** A representative shape scaled to the annual demand. It is not this "
                       "building's metered load, and the report and exports label it as an estimate.")
        _bid_mwh = [b.contracted_annual_mwh for b in ui.pilot_bids()]
        if S.ppa_de_imp_mwh < 0.5 * min(_bid_mwh):
            st.warning(f"**Sizing:** the two illustrative pilot bids contract "
                       f"{' and '.join(f'{v:,.0f}' for v in _bid_mwh)} MWh/yr, which is many times the "
                       f"{S.ppa_de_imp_mwh:,.1f} MWh/yr to procure. Volume coverage and hourly matching "
                       "will show the bids oversized for this buyer.")

    c1, c2, c3 = st.columns(3)
    with c1:
        if not imported:
            st.selectbox("Buyer load case", ["all", *ui.LOAD_CASES], format_func=_CASE_LABELS.get,
                         key="ppa_de_case")
            st.selectbox("Buyer city", sorted(ui.GERMAN_CITIES), key="ppa_de_city")
    with c2:
        if not imported:
            st.number_input("Buyer annual consumption (MWh)", min_value=1_000.0, step=10_000.0,
                            format="%.0f", key="ppa_de_mwh")
        st.selectbox("Deliverability rule", sorted(ui.DE_RULES),
                     format_func=lambda k: f"{ui.DE_RULES[k].name} — {ui.DE_RULES[k].status_label.split(' (')[0]}",
                     key="ppa_de_rule")
    with c3:
        st.checkbox("Monetise avoided CO₂", key="ppa_de_carbon_on",
                    help="Off = no monetised CO₂ items (CLI: --carbon-value none)")
        st.number_input("Carbon value (€/tCO₂) — ASSUMPTION, unverified", min_value=0.0, step=10.0,
                        key="ppa_de_carbon", disabled=not S.ppa_de_carbon_on)
        st.checkbox("Use a marginal emission factor", key="ppa_de_mef_on")
        st.number_input("Marginal EF (tCO₂/MWh) — ASSUMPTION", min_value=0.0, max_value=2.0, step=0.05,
                        format="%.3f", key="ppa_de_mef", disabled=not S.ppa_de_mef_on)

    if st.button("Run bid comparison", type="primary", width="stretch", key="ppa_btn_de") and _weights_ok():
        _opts = dict(carbon_value=S.ppa_de_carbon if S.ppa_de_carbon_on else None,
                     marginal_ef=S.ppa_de_mef if S.ppa_de_mef_on else None, weights=weights)
        try:
            if imported:
                buyer = ui.imported_buyer(
                    handoff, S.ppa_de_imp_mwh, S.ppa_de_imp_loc.strip() or _s0["location_text"],
                    S.ppa_de_imp_zone.strip(), S.ppa_de_imp_region.strip(), S.ppa_de_imp_profile,
                    upload_kwh=S.get("ppa_de_imp_upload_kwh"), upload_name=S.get("ppa_de_imp_upload_name", ""))
                r = ui.run_comparison(buyer, S.ppa_de_rule,
                                      source=ui.source_scenario(handoff, buyer, S.ppa_de_imp_profile), **_opts)
                S["ppa_de_results"] = {f"scenario_{handoff['scenario_id']}": r}
            else:
                cases = ui.LOAD_CASES if S.ppa_de_case == "all" else (S.ppa_de_case,)
                S["ppa_de_results"] = {
                    case: ui.run_de_pilot(case, S.ppa_de_city, S.ppa_de_mwh, S.ppa_de_rule, **_opts)
                    for case in cases
                }
        except Exception as exc:
            st.error(f"Comparison failed: {exc}")

    de_results = S.get("ppa_de_results")
    if de_results:
        if len(de_results) > 1:
            buf = io.BytesIO()
            with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as zf:
                for case, r in de_results.items():
                    zf.writestr(f"{case}.md", r["markdown"])
                    zf.writestr(f"{case}.json", r["json"])
            st.download_button("🗂 Download all load cases (ZIP: Markdown + JSON)", data=buf.getvalue(),
                               file_name="de_pilot.zip", mime="application/zip", width="stretch",
                               key="ppa_de_dl_zip")

        def _case_label(c: str) -> str:
            src = de_results[c]["comparison"].get("source_scenario")
            return f"Decarb scenario {src['scenario_id']}" if src else _CASE_LABELS[c]

        for case, case_tab in zip(de_results, st.tabs([_case_label(c) for c in de_results])):
            r = de_results[case]
            comp = r["comparison"]
            src = comp.get("source_scenario")
            fname = f"de_pilot_{src['scenario_id']}" if src else case
            with case_tab:
                if src:
                    st.success(f"**Source: Decarb scenario {src['scenario_id']}** — {src['scenario']}. "
                               f"{src['annual_consumption_used_mwh']:,.1f} MWh/yr used "
                               + ("(overridden; " if src["consumption_overridden"] else "(as imported; ")
                               + f"imported {src['imported_net_grid_demand_mwh']:,.1f}). Hourly profile: "
                               f"{src['hourly_profile']}. The scenario ID is in every export below.")
                st.caption(f"**Buyer:** {comp['buyer']['name']} — {comp['buyer']['annual_consumption_mwh']:,.0f} "
                           f"MWh/yr · load profile: {comp['buyer']['load_profile']}")
                st.caption(f"**Deliverability rule:** {comp['deliverability_rule']['name']} "
                           f"[{comp['deliverability_rule']['status']}]")
                bid_cols = st.columns(len(comp["bids"]))
                for col, b in zip(bid_cols, comp["bids"]):
                    hm = b["scope2_accounting"]["proposed_view"]["hourly_matching"]
                    ov = b["cobenefits"]["overlap_check"]
                    with col:
                        st.markdown(f"**{b['name']}**")
                        st.caption(f"{b['summary']['technology']} · {b['summary']['instrument']} · "
                                   f"{b['summary']['contracted_annual_mwh']:,} MWh/yr contracted")
                        m1, m2 = st.columns(2)
                        cs = b["cobenefits"]["assessment"]["composite_score"]
                        m1.metric("Co-benefit composite", "—" if cs is None else f"{cs:.1f}")
                        m2.metric("Hourly matched (no storage)",
                                  "open" if hm["matched_pct_no_storage"] is None else f"{hm['matched_pct_no_storage']}%",
                                  help="PROPOSED view — " + ("; ".join(hm["reasons_not_quantified"]) or hm["status"]))
                        st.caption("**ADOPTED (2015):** " +
                                   b["scope2_accounting"]["adopted_view"]["instrument_qualification"]["summary"])
                        st.caption("**Additionality:** " + b["electricity_system"]["additionality"]["conclusion"])
                        st.caption(f"**Monetised (€/yr):** {ov['gross_sum_all_items']:,.0f} gross → "
                                   f"{ov['combined_after_overlap_check']:,.0f} after overlap check")

                sens = comp["weight_sensitivity"]
                st.caption(f"**Co-benefit ranking ({sens['base_weight_set']}):** " + " > ".join(sens["base_ranking"]) +
                           (f" — changes under: {', '.join(sens['weight_sets_that_change_ranking'])}"
                            if sens["ranking_changes"] else " — stable across all standard weight sets"))

                st.markdown("**Evidence checklist**")
                checklist = pd.DataFrame(r["checklist"])
                st.dataframe(checklist, width="stretch", hide_index=True)

                with st.expander("Full comparison report"):
                    st.markdown(r["markdown"])

                d1, d2, d3 = st.columns(3)
                d1.download_button("📄 Report (Markdown)", data=r["markdown"], file_name=f"{fname}.md",
                                   mime="text/markdown", width="stretch", key=f"ppa_de_dl_md_{case}")
                d2.download_button("🧾 Full results (JSON)", data=r["json"], file_name=f"{fname}.json",
                                   mime="application/json", width="stretch", key=f"ppa_de_dl_json_{case}")
                d3.download_button("✅ Evidence checklist (CSV)", data=checklist.to_csv(index=False),
                                   file_name=f"{fname}_evidence_checklist.csv", mime="text/csv",
                                   width="stretch", key=f"ppa_de_dl_csv_{case}")
