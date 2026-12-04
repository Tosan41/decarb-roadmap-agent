"""
Grid and reliability dimension scorer (Section 4.5).

Methodology: capacity value + avoided T&D losses + grid decarbonisation.

Capacity credit (fraction of nameplate counted as firm capacity)
    Source: NREL capacity credit studies by technology.

Marginal capacity cost: $85/kW-yr national average (PJM range $50–$120).
    Source: EIA Annual Energy Outlook capacity cost projections.

T&D loss avoidance applies only to distributed resources that reduce
loading on transmission infrastructure.

Sub-indicator weights
    capacity_value     30 %
    carbon_displacement 30 %
    fossil_displacement 20 %
    td_resilience      20 %
"""

from src.impact_ppa.models import DimensionScore, GridData, ProjectProfile, Technology

# Fraction of nameplate capacity credited as firm / dependable capacity
_CAPACITY_CREDIT: dict[Technology, float] = {
    Technology.SOLAR_UTILITY:     0.38,
    Technology.SOLAR_DISTRIBUTED: 0.30,
    Technology.ONSHORE_WIND:      0.15,
    Technology.OFFSHORE_WIND:     0.30,
    Technology.BATTERY_STORAGE:   0.95,
    Technology.SOLAR_STORAGE:     0.80,
    Technology.GEOTHERMAL:        0.92,
    Technology.BIOMASS:           0.85,
}

# National average marginal capacity cost ($/kW-yr)
_CAPACITY_COST_PER_KW_YR = 85.0

# IWG Social Cost of Carbon (2023 $)
_SCC_PER_TCO2 = 51.0

# Technologies that reduce T&D loading (behind-the-meter or grid-edge)
_DISTRIBUTED_TECHS = {
    Technology.SOLAR_DISTRIBUTED,
    Technology.BATTERY_STORAGE,
    Technology.SOLAR_STORAGE,
}

_WEIGHTS = {
    "capacity_value":      0.30,
    "carbon_displacement": 0.30,
    "fossil_displacement": 0.20,
    "td_resilience":       0.20,
}


def _npv(annual: float, years: int, rate: float) -> float:
    return sum(annual / (1 + rate) ** y for y in range(1, years + 1))


def score_grid_reliability(
    project: ProjectProfile,
    grid: GridData,
    annual_gen_mwh: float,
    contract_years: int = 15,
    discount_rate: float = 0.03,
) -> DimensionScore:
    """
    Score the grid impact and reliability benefits of the project.

    Parameters
    ----------
    project : ProjectProfile
    grid : GridData
        Grid region data including emission factor, loss factor, and retail rate.
    annual_gen_mwh : float
    contract_years : int
    discount_rate : float

    Returns
    -------
    DimensionScore
    """
    credit = _CAPACITY_CREDIT[project.technology]

    # --- Capacity value ---
    firm_capacity_mw = project.capacity_mw * credit
    capacity_value   = firm_capacity_mw * 1_000 * _CAPACITY_COST_PER_KW_YR  # annual $

    # --- T&D loss avoidance ---
    # Distributed resources reduce losses on the transmission system.
    # grid.grid_loss_factor is a fraction (e.g. 0.05 = 5 %).
    td_loss_value = 0.0
    if project.technology in _DISTRIBUTED_TECHS:
        td_loss_value = (
            annual_gen_mwh
            * grid.grid_loss_factor
            * grid.avg_retail_rate  # $/kWh
            * 1000                  # kWh per MWh: MWh × $/kWh × 1000 = $
        )

    # --- Grid decarbonisation value ---
    # Value of displacing grid-average CO2 at the SCC.
    # grid_emission_factor is tCO2e/MWh.
    # MWh × tCO2e/MWh × $/tCO2e = $
    decarb_value = annual_gen_mwh * grid.grid_emission_factor * _SCC_PER_TCO2

    annual_grid = capacity_value + td_loss_value + decarb_value
    grid_npv    = _npv(annual_grid, contract_years, discount_rate)

    # --- Sub-scores ---
    sub_scores: dict[str, float] = {}

    # 1. Capacity contribution (30 %)
    sub_scores["capacity_value"] = min(100.0, credit * 100)

    # 2. Grid carbon displacement (30 %)
    sub_scores["carbon_displacement"] = min(100.0, grid.grid_emission_factor * 200)

    # 3. Fossil fuel displacement (20 %)
    fossil_pct = grid.coal_pct + grid.gas_pct
    sub_scores["fossil_displacement"] = min(100.0, fossil_pct * 1.2)

    # 4. T&D and resilience (20 %)
    sub_scores["td_resilience"] = (
        80.0 if project.technology in _DISTRIBUTED_TECHS else 30.0
    )

    composite = sum(sub_scores[k] * _WEIGHTS[k] for k in _WEIGHTS)

    return DimensionScore(
        dimension="Grid & reliability",
        score=round(composite, 1),
        sub_scores=sub_scores,
        monetized_value=round(annual_grid, 2),
        monetized_npv=round(grid_npv, 2),
        methodology_notes=(
            "NREL capacity credit studies by technology. "
            "EIA AEO national avg capacity cost $85/kW-yr. "
            "IWG SCC $51/tCO2 for grid decarbonisation value. "
            "T&D loss avoidance for distributed resources only."
        ),
        data_quality_flag="high",
        key_metrics={
            "firm_capacity_mw":       round(firm_capacity_mw, 1),
            "capacity_credit_pct":    round(credit * 100),
            "annual_capacity_value":  round(capacity_value),
            "td_loss_avoidance":      round(td_loss_value),
            "decarb_value_yr":        round(decarb_value),
            "decarb_npv":             round(_npv(decarb_value, contract_years, discount_rate), 2),
            "grid_ef_tco2_mwh":       grid.grid_emission_factor,
            "fossil_pct":             round(grid.coal_pct + grid.gas_pct, 1),
        },
    )
