"""
Ecosystem services dimension scorer (Section 4.3).

Methodology: simplified InVEST + published literature values.

Key factors
-----------
Land use intensity  NREL Land Use Requirements (Denholm et al.)
Water consumption   Macknick et al. (2012) operational water factors
Habitat impact      Technology-specific qualitative assessment
Carbon sequestration $51/tCO2 (IWG SCC) × 0.5 tCO2/acre/yr grassland baseline

Sub-indicator weights
    land_efficiency    30 %
    water_savings      30 %
    carbon_displacement 25 %
    habitat            15 %
"""

from src.impact_ppa.models import DimensionScore, GridData, ProjectProfile, Technology

# Direct land disturbance (acres / MW nameplate)
# For onshore wind, most land remains farmable; only ~2 acres/MW are disturbed.
_LAND_USE: dict[Technology, float] = {
    Technology.SOLAR_UTILITY:     7.5,
    Technology.SOLAR_DISTRIBUTED: 0.0,   # rooftop — no new land
    Technology.ONSHORE_WIND:      60.0,  # total project area (turbine spacing)
    Technology.OFFSHORE_WIND:     0.0,   # no land use
    Technology.BATTERY_STORAGE:   0.5,
    Technology.SOLAR_STORAGE:     7.0,
    Technology.GEOTHERMAL:        1.0,
    Technology.BIOMASS:           0.5,   # facility footprint only
}

# For onshore wind, only this fraction of the headline land figure is
# physically disturbed (access roads, pads, etc.).
_WIND_DIRECT_DISTURB_ACRES_PER_MW = 2.0

# Thermal generation water consumption (gal / kWh) — operational cooling
# Source: Macknick et al. (2012), Table 2 median values
_THERMAL_WATER_GAL_PER_KWH = {
    "coal":   0.49,
    "gas_cc": 0.20,
    "nuclear": 0.62,
}

# Water replacement cost (EPA): $3.50 per 1,000 gallons
_WATER_VALUE_PER_1000_GAL = 3.50

# Grassland sequestration baseline displaced by land conversion
_SEQUESTRATION_TCO2_PER_ACRE_YR = 0.5
_SCC_PER_TCO2 = 51.0

# Static habitat compatibility scores by technology (0–100)
_HABITAT_SCORES: dict[Technology, float] = {
    Technology.SOLAR_UTILITY:     40.0,   # moderate — agrivoltaics option
    Technology.SOLAR_DISTRIBUTED: 95.0,   # minimal — rooftop
    Technology.ONSHORE_WIND:      50.0,   # bird/bat risk, low direct disturbance
    Technology.OFFSHORE_WIND:     45.0,   # marine habitat concerns
    Technology.BATTERY_STORAGE:   85.0,   # small footprint
    Technology.SOLAR_STORAGE:     45.0,
    Technology.GEOTHERMAL:        75.0,   # small surface footprint
    Technology.BIOMASS:           35.0,   # air emissions + feedstock land
}

_WEIGHTS = {
    "land_efficiency":    0.30,
    "water_savings":      0.30,
    "carbon_displacement": 0.25,
    "habitat":            0.15,
}


def _npv(annual: float, years: int, rate: float) -> float:
    return sum(annual / (1 + rate) ** y for y in range(1, years + 1))


def score_ecosystem_services(
    project: ProjectProfile,
    grid: GridData,
    annual_gen_mwh: float,
    contract_years: int = 15,
    discount_rate: float = 0.03,
) -> DimensionScore:
    """
    Score ecosystem-level impacts (positive and negative) of the project.

    Parameters
    ----------
    project : ProjectProfile
    grid : GridData
        Grid region data including coal / gas generation mix percentages.
    annual_gen_mwh : float
        Annual generation in MWh.
    contract_years : int
    discount_rate : float

    Returns
    -------
    DimensionScore
    """
    # --- Land use ---
    land_acres_per_mw = _LAND_USE[project.technology]
    total_acres = project.capacity_mw * land_acres_per_mw

    # For onshore wind, use the actually disturbed area for sequestration loss
    if project.technology == Technology.ONSHORE_WIND:
        disturbed_acres = project.capacity_mw * _WIND_DIRECT_DISTURB_ACRES_PER_MW
    else:
        disturbed_acres = total_acres

    # --- Avoided water consumption ---
    displaced_coal_mwh = annual_gen_mwh * grid.coal_pct / 100
    displaced_gas_mwh  = annual_gen_mwh * grid.gas_pct  / 100
    avoided_water_gal  = (
        displaced_coal_mwh * _THERMAL_WATER_GAL_PER_KWH["coal"]   * 1000 +
        displaced_gas_mwh  * _THERMAL_WATER_GAL_PER_KWH["gas_cc"] * 1000
    )

    # --- Monetised ecosystem values ---
    water_value = avoided_water_gal * _WATER_VALUE_PER_1000_GAL / 1000

    # Carbon sequestration lost from land conversion (negative value)
    lost_sequestration = (
        disturbed_acres * _SEQUESTRATION_TCO2_PER_ACRE_YR * _SCC_PER_TCO2
        if disturbed_acres > 0 else 0.0
    )

    annual_eco = water_value - lost_sequestration
    eco_npv    = _npv(annual_eco, contract_years, discount_rate)

    # --- Sub-scores ---
    sub_scores: dict[str, float] = {}

    # 1. Land use efficiency (30 %) — lower acres/MW = higher score
    sub_scores["land_efficiency"] = max(0.0, min(100.0, 100 - land_acres_per_mw * 2))

    # 2. Water savings (30 %)
    water_per_mwh = avoided_water_gal / max(annual_gen_mwh, 1)
    sub_scores["water_savings"] = min(100.0, water_per_mwh * 200)

    # 3. Grid carbon intensity displaced (25 %) — dirtier grid = more benefit
    sub_scores["carbon_displacement"] = min(100.0, grid.grid_emission_factor * 180)

    # 4. Habitat compatibility (15 %)
    sub_scores["habitat"] = _HABITAT_SCORES[project.technology]

    composite = sum(sub_scores[k] * _WEIGHTS[k] for k in _WEIGHTS)

    return DimensionScore(
        dimension="Ecosystem services",
        score=round(composite, 1),
        sub_scores=sub_scores,
        monetized_value=round(max(annual_eco, 0.0), 2),
        monetized_npv=round(eco_npv, 2),
        methodology_notes=(
            "NREL land use (Denholm et al.). "
            "Macknick et al. (2012) operational water consumption. "
            "IWG SCC $51/tCO2 for sequestration loss. "
            "EPA water replacement value $3.50/1,000 gal."
        ),
        data_quality_flag="medium",
        key_metrics={
            "total_acres":                   round(total_acres, 1),
            "disturbed_acres":               round(disturbed_acres, 1),
            "avoided_water_gal_yr":          round(avoided_water_gal),
            "lost_sequestration_tco2_yr":    round(disturbed_acres * _SEQUESTRATION_TCO2_PER_ACRE_YR, 1),
            "water_value_yr":                round(water_value),
            "net_ecosystem_value_yr":        round(annual_eco),
        },
    )
