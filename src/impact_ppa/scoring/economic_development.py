"""
Economic development dimension scorer (Section 4.2).

Methodology: simplified NREL JEDI (Jobs and Economic Development Impact) model.
Source: https://www.nrel.gov/analysis/jedi/

JEDI multipliers (FTE-years per MW):
    Solar utility:     4.0 construction, 0.4 permanent O&M, $52k avg wage
    Solar distributed: 5.5 construction, 0.6 permanent O&M, $48k avg wage
    Onshore wind:      3.2 construction, 0.5 permanent O&M, $55k avg wage
    Offshore wind:     5.5 construction, 0.8 permanent O&M, $65k avg wage
    Battery storage:   1.8 construction, 0.2 permanent O&M, $58k avg wage
    Solar + storage:   4.5 construction, 0.5 permanent O&M, $53k avg wage
    Geothermal:        6.0 construction, 1.2 permanent O&M, $62k avg wage
    Biomass:           3.5 construction, 1.5 permanent O&M, $50k avg wage

Sub-indicator weights
    employment_impact 30 %
    wage_quality      25 %
    tax_revenue       25 %
    community_need    20 %
"""

from src.impact_ppa.models import CensusData, DimensionScore, ProjectProfile, Technology

_JEDI: dict[Technology, dict] = {
    Technology.SOLAR_UTILITY:     {"construct": 4.0, "om": 0.4, "avg_wage": 52_000},
    Technology.SOLAR_DISTRIBUTED: {"construct": 5.5, "om": 0.6, "avg_wage": 48_000},
    Technology.ONSHORE_WIND:      {"construct": 3.2, "om": 0.5, "avg_wage": 55_000},
    Technology.OFFSHORE_WIND:     {"construct": 5.5, "om": 0.8, "avg_wage": 65_000},
    Technology.BATTERY_STORAGE:   {"construct": 1.8, "om": 0.2, "avg_wage": 58_000},
    Technology.SOLAR_STORAGE:     {"construct": 4.5, "om": 0.5, "avg_wage": 53_000},
    Technology.GEOTHERMAL:        {"construct": 6.0, "om": 1.2, "avg_wage": 62_000},
    Technology.BIOMASS:           {"construct": 3.5, "om": 1.5, "avg_wage": 50_000},
}

# Annual property tax revenue ($/MW/yr) by technology — typical US range
_PROPERTY_TAX_PER_MW: dict[Technology, float] = {
    Technology.SOLAR_UTILITY:     18_000,
    Technology.SOLAR_DISTRIBUTED:  5_000,
    Technology.ONSHORE_WIND:      22_000,
    Technology.OFFSHORE_WIND:     15_000,
    Technology.BATTERY_STORAGE:    8_000,
    Technology.SOLAR_STORAGE:     20_000,
    Technology.GEOTHERMAL:        25_000,
    Technology.BIOMASS:           15_000,
}

# Land lease rate ($/MW/yr) — applies to utility-scale ground-mount only
_LEASE_PER_MW = 1_200.0
_LEASED_TECHS = {Technology.SOLAR_UTILITY, Technology.ONSHORE_WIND}

_WEIGHTS = {
    "employment_impact": 0.30,
    "wage_quality":      0.25,
    "tax_revenue":       0.25,
    "community_need":    0.20,
}


def _npv(annual: float, years: int, rate: float) -> float:
    return sum(annual / (1 + rate) ** y for y in range(1, years + 1))


def score_economic_development(
    project: ProjectProfile,
    census: CensusData,
    annual_gen_mwh: float,
    contract_years: int = 15,
    discount_rate: float = 0.03,
) -> DimensionScore:
    """
    Score the local economic development impact of the project.

    Parameters
    ----------
    project : ProjectProfile
    census : CensusData
        Socioeconomic indicators for the project census tract.
    annual_gen_mwh : float
        Included for API consistency; not used in this scorer.
    contract_years : int
    discount_rate : float

    Returns
    -------
    DimensionScore
    """
    mult = _JEDI[project.technology]

    # --- Direct employment ---
    construction_jobs = round(project.capacity_mw * mult["construct"])
    permanent_jobs    = round(project.capacity_mw * mult["om"])
    # Construction assumed to span 2 years
    total_wages_construction = construction_jobs * mult["avg_wage"] * 2
    annual_wages_om          = permanent_jobs    * mult["avg_wage"]

    # --- Fiscal flows ---
    annual_property_tax = project.capacity_mw * _PROPERTY_TAX_PER_MW[project.technology]
    annual_lease = (
        project.capacity_mw * _LEASE_PER_MW
        if project.technology in _LEASED_TECHS else 0.0
    )

    # --- Aggregate annual operating value and lifetime NPV ---
    annual_econ = annual_wages_om + annual_property_tax + annual_lease
    econ_npv = total_wages_construction + _npv(annual_econ, contract_years, discount_rate)

    # --- Sub-scores ---
    sub_scores: dict[str, float] = {}

    # 1. Employment impact relative to local unemployed workforce (30 %)
    local_unemployed = census.population * (census.unemployment_rate / 100)
    job_impact_pct = (permanent_jobs / max(local_unemployed, 1)) * 1000
    sub_scores["employment_impact"] = min(100.0, job_impact_pct)

    # 2. Wage quality vs local median income (25 %)
    wage_vs_median = mult["avg_wage"] / max(census.median_household_income, 1)
    sub_scores["wage_quality"] = min(100.0, wage_vs_median * 60)

    # 3. Tax revenue significance (25 %)
    sub_scores["tax_revenue"] = min(100.0, annual_property_tax / 100_000 * 50)

    # 4. Economic need of the host community (20 %)
    need = (census.poverty_rate * 2) + (census.unemployment_rate * 5)
    sub_scores["community_need"] = min(100.0, need)

    composite = sum(sub_scores[k] * _WEIGHTS[k] for k in _WEIGHTS)

    return DimensionScore(
        dimension="Economic development",
        score=round(composite, 1),
        sub_scores=sub_scores,
        monetized_value=round(annual_econ, 2),
        monetized_npv=round(econ_npv, 2),
        methodology_notes=(
            "NREL JEDI multipliers (2023). "
            "Property tax rates from LBNL Wind/Solar survey medians. "
            "Land lease at $1,200/MW/yr for ground-mount technologies."
        ),
        data_quality_flag="high",
        key_metrics={
            "construction_jobs":          construction_jobs,
            "permanent_jobs":             permanent_jobs,
            "total_wages_construction":   round(total_wages_construction),
            "annual_wages_om":            round(annual_wages_om),
            "annual_property_tax":        round(annual_property_tax),
            "annual_lease_payments":      round(annual_lease),
        },
    )
