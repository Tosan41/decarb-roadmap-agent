"""
EPA AVERT avoided emissions calculator (Section 3.4).

AVERT uses marginal emission rates — more accurate than average grid emission
factors for quantifying the impact of new renewable energy generation.

Web tool: https://www.epa.gov/avert
API: https://www.epa.gov/avert/avert-web-edition

This module implements the simplified AVERT calculation using hardcoded
marginal emission rates from AVERT's published tables (2022 data).
The production version should integrate the full AVERT dispatch model.
"""

from src.impact_ppa.models import AVERTData, Technology

# Marginal emission rates by AVERT region (tCO2/MWh and lb/MWh)
# Source: EPA AVERT Regional Averages, 2022 data
MARGINAL_RATES: dict[str, dict[str, float]] = {
    "Texas":           {"co2": 0.45, "nox": 0.48, "so2": 0.30, "pm25": 0.035},
    "California":      {"co2": 0.30, "nox": 0.15, "so2": 0.04, "pm25": 0.012},
    "Mid-Atlantic":    {"co2": 0.42, "nox": 0.35, "so2": 0.55, "pm25": 0.040},
    "Southeast":       {"co2": 0.50, "nox": 0.40, "so2": 0.48, "pm25": 0.038},
    "Midwest":         {"co2": 0.60, "nox": 0.58, "so2": 0.90, "pm25": 0.055},
    "New York":        {"co2": 0.32, "nox": 0.18, "so2": 0.06, "pm25": 0.015},
    "New England":     {"co2": 0.35, "nox": 0.20, "so2": 0.08, "pm25": 0.018},
    "Northwest":       {"co2": 0.22, "nox": 0.20, "so2": 0.05, "pm25": 0.010},
    "Rocky Mountains": {"co2": 0.65, "nox": 0.62, "so2": 1.10, "pm25": 0.060},
    "Central":         {"co2": 0.55, "nox": 0.52, "so2": 0.80, "pm25": 0.050},
    "Florida":         {"co2": 0.48, "nox": 0.38, "so2": 0.32, "pm25": 0.030},
    "Southwest":       {"co2": 0.40, "nox": 0.35, "so2": 0.18, "pm25": 0.022},
    "Tennessee":       {"co2": 0.45, "nox": 0.35, "so2": 0.45, "pm25": 0.035},
    "Carolinas":       {"co2": 0.38, "nox": 0.30, "so2": 0.28, "pm25": 0.025},
}

# Map state names to AVERT regions
STATE_TO_AVERT_REGION: dict[str, str] = {
    "Alabama": "Southeast",
    "Alaska": "Northwest",
    "Arizona": "Southwest",
    "Arkansas": "Central",
    "California": "California",
    "Colorado": "Rocky Mountains",
    "Connecticut": "New England",
    "Delaware": "Mid-Atlantic",
    "Florida": "Florida",
    "Georgia": "Southeast",
    "Hawaii": "California",  # no AVERT region; use California as proxy
    "Idaho": "Northwest",
    "Illinois": "Midwest",
    "Indiana": "Midwest",
    "Iowa": "Central",
    "Kansas": "Central",
    "Kentucky": "Midwest",
    "Louisiana": "Central",
    "Maine": "New England",
    "Maryland": "Mid-Atlantic",
    "Massachusetts": "New England",
    "Michigan": "Midwest",
    "Minnesota": "Midwest",
    "Mississippi": "Southeast",
    "Missouri": "Midwest",
    "Montana": "Northwest",
    "Nebraska": "Central",
    "Nevada": "Southwest",
    "New Hampshire": "New England",
    "New Jersey": "Mid-Atlantic",
    "New Mexico": "Southwest",
    "New York": "New York",
    "North Carolina": "Carolinas",
    "North Dakota": "Central",
    "Ohio": "Midwest",
    "Oklahoma": "Central",
    "Oregon": "Northwest",
    "Pennsylvania": "Mid-Atlantic",
    "Rhode Island": "New England",
    "South Carolina": "Carolinas",
    "South Dakota": "Central",
    "Tennessee": "Tennessee",
    "Texas": "Texas",
    "Utah": "Rocky Mountains",
    "Vermont": "New England",
    "Virginia": "Mid-Atlantic",
    "Washington": "Northwest",
    "West Virginia": "Mid-Atlantic",
    "Wisconsin": "Midwest",
    "Wyoming": "Rocky Mountains",
}


def fetch_avert(
    state: str,
    capacity_mw: float,
    technology: Technology,
    capacity_factor: float,
) -> AVERTData:
    """
    Calculate avoided emissions using simplified AVERT marginal rates.

    Battery storage has no direct generation and therefore no avoided
    emissions from displacement; it returns zeros.

    Parameters:
        state: state name (used to look up AVERT region)
        capacity_mw: project capacity in MW
        technology: Technology enum value
        capacity_factor: fraction of nameplate capacity (0-1)

    Returns:
        AVERTData with annual avoided emissions.
    """
    if technology == Technology.BATTERY_STORAGE:
        return AVERTData(
            avoided_co2_tons=0.0,
            avoided_nox_lbs=0.0,
            avoided_so2_lbs=0.0,
            avoided_pm25_lbs=0.0,
            marginal_emission_rate=0.0,
        )

    annual_gen_mwh = capacity_mw * 8760 * capacity_factor
    region = STATE_TO_AVERT_REGION.get(state, "Mid-Atlantic")
    rates = MARGINAL_RATES.get(region, MARGINAL_RATES["Mid-Atlantic"])

    # co2 rate is tCO2/MWh; nox/so2/pm25 rates are lb/MWh
    return AVERTData(
        avoided_co2_tons=annual_gen_mwh * rates["co2"],
        avoided_nox_lbs=annual_gen_mwh * rates["nox"],
        avoided_so2_lbs=annual_gen_mwh * rates["so2"],
        avoided_pm25_lbs=annual_gen_mwh * rates["pm25"],
        marginal_emission_rate=rates["co2"],
    )
