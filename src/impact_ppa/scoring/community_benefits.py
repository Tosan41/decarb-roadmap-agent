"""
Community benefits dimension scorer (Section 4.4).

Methodology: EPA EJScreen indicators + DOE LEAD tool + IRA energy community criteria.

Key frameworks
--------------
EPA EJScreen composite indices
    https://www.epa.gov/ejscreen

DOE LEAD (Low-Income Energy Affordability Data)
    https://www.energy.gov/scep/low-income-energy-affordability-data-lead-tool

IRA Section 48(e) energy community bonus credit — project qualifies if ANY of:
    1. Located on a brownfield site
    2. Metropolitan / non-metro area with ≥ 0.17 % direct fossil fuel employment
       OR local unemployment ≥ national average (simplified: ≥ 5.5 %)
    3. Census tract where a coal mine closed or coal plant retired (+ adjacent tracts)

Justice40 initiative: 40 % of benefits must flow to disadvantaged communities.
    EJ community flag threshold: EJ index ≥ 80th percentile.

Sub-indicator weights
    ej_index                  30 %
    energy_affordability      20 %
    demographic_vulnerability  25 %
    ira_eligibility           15 %
    clean_energy_access       10 %
"""

from src.impact_ppa.models import CensusData, DimensionScore, EJScreenData, ProjectProfile

# IRA energy community simplified thresholds
_IRA_UNEMPLOYMENT_THRESHOLD = 5.5   # % — national average proxy
_IRA_SUPERFUND_PERCENTILE   = 80.0  # proximity_superfund > this → brownfield proxy
_IRA_POVERTY_THRESHOLD      = 20.0  # % — fossil fuel community proxy

# Justice40 EJ community flag threshold (percentile)
_EJ_COMMUNITY_PERCENTILE = 80.0

# DOE definition of high energy burden: > 6 % of income spent on energy
_HIGH_ENERGY_BURDEN_PCT = 6.0

# Rough national average residential energy cost ($/yr)
_AVG_ENERGY_COST_USD = 2_000.0

# Approximate IRA bonus credit value ($/MW) for energy communities
_IRA_BONUS_PER_MW = 50_000.0

# Community Benefit Agreement value ($/MW/yr) for EJ community projects
_CBA_PER_MW_YR = 5_000.0

_WEIGHTS = {
    "ej_index":                  0.30,
    "energy_affordability":      0.20,
    "demographic_vulnerability": 0.25,
    "ira_eligibility":           0.15,
    "clean_energy_access":       0.10,
}


def _npv(annual: float, years: int, rate: float) -> float:
    return sum(annual / (1 + rate) ** y for y in range(1, years + 1))


def score_community_benefits(
    project: ProjectProfile,
    ej: EJScreenData,
    census: CensusData,
    contract_years: int = 15,
    discount_rate: float = 0.03,
) -> DimensionScore:
    """
    Score equity and environmental justice impact of the project.

    Parameters
    ----------
    project : ProjectProfile
    ej : EJScreenData
    census : CensusData
    contract_years : int
    discount_rate : float

    Returns
    -------
    DimensionScore
    """
    # --- Eligibility flags ---
    is_energy_community = (
        census.unemployment_rate >= _IRA_UNEMPLOYMENT_THRESHOLD or
        ej.proximity_superfund   >  _IRA_SUPERFUND_PERCENTILE   or
        census.poverty_rate      >  _IRA_POVERTY_THRESHOLD
    )
    is_ej_community = ej.ej_index >= _EJ_COMMUNITY_PERCENTILE

    # --- Energy burden ---
    energy_burden_pct = (
        _AVG_ENERGY_COST_USD / max(census.median_household_income, 1) * 100
    )

    # --- Monetised community benefit potential ---
    ira_bonus_value = (
        project.capacity_mw * _IRA_BONUS_PER_MW if is_energy_community else 0.0
    )
    cba_value = (
        project.capacity_mw * _CBA_PER_MW_YR * contract_years
        if is_ej_community else 0.0
    )

    annual_community = (ira_bonus_value / contract_years) + (cba_value / contract_years)
    comm_npv = _npv(annual_community, contract_years, discount_rate)

    # --- Sub-scores ---
    sub_scores: dict[str, float] = {}

    # 1. EJ index (30 %) — higher percentile = more disadvantaged community
    sub_scores["ej_index"] = min(100.0, ej.ej_index)

    # 2. Energy affordability (20 %)
    sub_scores["energy_affordability"] = min(100.0, energy_burden_pct * 12)

    # 3. Demographic vulnerability (25 %)
    demo_score = (
        ej.pct_minority              * 0.4 +
        ej.pct_low_income            * 0.4 +
        ej.pct_linguistically_isolated * 0.2
    ) * 100
    sub_scores["demographic_vulnerability"] = min(100.0, demo_score)

    # 4. IRA bonus eligibility (15 %)
    sub_scores["ira_eligibility"] = 100.0 if is_energy_community else 20.0

    # 5. Access to clean energy (10 %)
    # Lower per-capita income = less likely to have accessed clean energy already
    sub_scores["clean_energy_access"] = min(
        100.0, max(0.0, 100 - census.per_capita_income / 500)
    )

    composite = sum(sub_scores[k] * _WEIGHTS[k] for k in _WEIGHTS)

    return DimensionScore(
        dimension="Community benefits",
        score=round(composite, 1),
        sub_scores=sub_scores,
        monetized_value=round(annual_community, 2),
        monetized_npv=round(comm_npv, 2),
        methodology_notes=(
            "EPA EJScreen composite indices. "
            "DOE LEAD energy burden methodology. "
            "IRA Sec 48(e) energy community criteria (simplified). "
            "Justice40 EJ community threshold at 80th percentile."
        ),
        data_quality_flag="high" if ej.ej_index > 0 else "estimated",
        key_metrics={
            "ej_index_percentile":        ej.ej_index,
            "is_ej_community":            is_ej_community,
            "is_energy_community_ira":    is_energy_community,
            "energy_burden_pct":          round(energy_burden_pct, 1),
            "pct_minority":               round(ej.pct_minority * 100, 1),
            "pct_low_income":             round(ej.pct_low_income * 100, 1),
            "ira_bonus_value":            round(ira_bonus_value),
        },
    )
