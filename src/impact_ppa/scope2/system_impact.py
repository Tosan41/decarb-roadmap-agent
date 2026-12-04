"""
Estimated electricity-system impact of a bid, with method and assumptions.

Method A — average-factor proxy (always available)
    contracted MWh × UBA annual German grid factor.  This is an ATTRIBUTIONAL
    proxy, not a consequential (marginal) estimate.  It is labelled ESTIMATE.

Method B — marginal factor (only if caller supplies one)
    contracted MWh × user-supplied marginal factor, labelled ASSUMPTION.
    No verified DE-LU marginal emission factor is loaded in this build; the GHG
    Protocol consequential method is still under development (TWG, Nov 2026).

Timing indicator (needs a generation profile)
    Uses SMARD 2025 DE-LU data to show when the project produces relative to
    system conditions: the share of output in hours where wind+PV already met
    ≥ 80 % of load (low displacement value / curtailment risk) and the
    generation-weighted wind+PV share of load.  This is an indicator, not an
    emissions estimate.
"""

from typing import List, Optional

from src.impact_ppa.scope2.models import Bid
from src.impact_ppa.scope2.profiles import load_smard_2025
from src.impact_ppa.scope2.hourly import dispatch_storage

# UBA Climate Change 16/2026 — g/kWh == kg/MWh; divide by 1000 for t/MWh
UBA_2025 = {
    "co2_only_t_per_mwh": 0.344,       # Hochgerechnet (estimate)
    "co2e_t_per_mwh": 0.352,           # THG ohne Vorketten, vorläufig
    "co2e_with_upstream_t_per_mwh": 0.406,  # THG mit Vorketten, vorläufig
}

GRID_EF_RECORD = {
    "source_id": "UBA_CC_16_2026",
    "publisher": "Umweltbundesamt",
    "publication": "Climate Change 16/2026 (March 2026)",
    "data_year": 2025,
    "values_g_per_kwh": {
        "CO2 only (estimate, 'hochgerechnet')": 344,
        "CO2e without upstream (preliminary)": 352,
        "CO2e with upstream (preliminary)": 406,
    },
    "value_used": "CO2e without upstream: 352 g/kWh (Scope 2 location-based; upstream belongs to Scope 3 cat. 3)",
    "methodology": "Annual average. Emissions of electricity generation in Germany divided by domestic "
                   "electricity consumption; emissions of the 2025 import surplus (18 TWh, preliminary) are "
                   "not counted, which lowers the factor. Not hourly, not marginal.",
    "status": "DATA — preliminary/estimated",
}

HIGH_RE_THRESHOLD = 0.8


def timing_indicator(profile: List[float]) -> dict:
    s = load_smard_2025()
    re_share = [(w + p) / l if l > 0 else 0.0
                for w, p, l in zip(s["wind_onshore_mwh"], s["solar_mwh"], s["load_mwh"])]
    total = sum(profile)
    weighted = sum(g * r for g, r in zip(profile, re_share)) / total
    high = sum(g for g, r in zip(profile, re_share) if r >= HIGH_RE_THRESHOLD) / total
    sys_avg = sum(re_share) / len(re_share)
    return {
        "generation_weighted_wind_pv_share_of_load_pct": round(100 * weighted, 1),
        "time_average_wind_pv_share_of_load_pct": round(100 * sys_avg, 1),
        "share_of_output_in_high_re_hours_pct": round(100 * high, 1),
        "high_re_hour_definition": f"DE-LU onshore wind + PV ≥ {int(HIGH_RE_THRESHOLD * 100)}% of Netzlast (SMARD 2025)",
    }


def assess_system_impact(bid: Bid, marginal_ef_t_per_mwh: Optional[float] = None,
                         buyer_load: Optional[List[float]] = None) -> dict:
    mwh = bid.contracted_annual_mwh
    out = {
        "grid_emission_factor": GRID_EF_RECORD,
        "method_a_average_factor": {
            "label": "ESTIMATE — attributional average-factor proxy, not a consequential estimate",
            "contracted_mwh": round(mwh),
            "t_co2e_per_year": round(mwh * UBA_2025["co2e_t_per_mwh"]),
            "assumptions": [
                "Each contracted MWh displaces the 2025 German average mix",
                "Ignores timing (hour of generation) and which plants actually reduce output",
                "Ignores cross-border effects in the coupled European market",
            ],
        },
        "method_b_marginal": None,
        "timing_indicator": None,
        "open_items": [],
    }
    if marginal_ef_t_per_mwh is not None:
        out["method_b_marginal"] = {
            "label": "ASSUMPTION — user-supplied marginal factor, not verified",
            "marginal_ef_t_per_mwh": marginal_ef_t_per_mwh,
            "t_co2e_per_year": round(mwh * marginal_ef_t_per_mwh),
        }
    else:
        out["open_items"].append(
            "Consequential (marginal) impact not quantified: no verified DE-LU marginal emission factor loaded; "
            "GHG Protocol consequential method still under development (GHGP_S2_STATUS_2026)")

    if bid.generation_profile is not None:
        gen = [v * bid.contracted_share for v in bid.generation_profile.values_mwh]
        ti = {"generation_profile": timing_indicator(gen),
              "basis": bid.generation_profile.describe(),
              "source_ids": ["SMARD_2025"]}
        if bid.generation_profile.basis.name == "FLEET_PROXY":
            ti["caveat"] = ("Project shape is the DE-LU fleet shape, so it is correlated with system wind/PV "
                            "by construction; a site-specific profile is needed for a project-specific result")
        if bid.storage and buyer_load is not None:
            disp = dispatch_storage(gen, buyer_load, bid.storage)
            delivered = [g - c + d for g, c, d in zip(gen, disp.charged_mwh, disp.discharged_mwh)]
            ti["delivered_profile_after_storage"] = timing_indicator(delivered)
            ti["storage_note"] = "Delivered profile after the assumed buyer-following battery dispatch"
        out["timing_indicator"] = ti
    else:
        out["open_items"].append("Timing indicator not computed: no generation profile")
    return out
