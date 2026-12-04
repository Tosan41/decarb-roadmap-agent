"""
Public health dimension scorer (Section 4.1).

Methodology: simplified COBRA / BenMAP approach.

Benefit-per-ton values (EPA BenMAP-CE, 2023$, 3 % discount rate):
    SO2   $45,000 / short ton
    NOx   $18,000 / short ton
    PM2.5 $750,000 / short ton  (mortality-weighted)
    CO2   $51 / metric ton      (IWG Social Cost of Carbon)

Sub-indicator weights
    avoided_mortality      35 %
    pollution_burden       25 %
    vulnerable_pop         20 %
    health_value_intensity 20 %
"""

from src.impact_ppa.models import AVERTData, DimensionScore, EJScreenData

# EPA BenMAP benefit-per-ton (2023 $)
_SO2_PER_TON   = 45_000.0
_NOX_PER_TON   = 18_000.0
_PM25_PER_TON  = 750_000.0
_CO2_PER_TON   = 51.0       # IWG SCC

_WEIGHTS = {
    "avoided_mortality":      0.35,
    "pollution_burden":       0.25,
    "vulnerable_pop":         0.20,
    "health_value_intensity": 0.20,
}


def _npv(annual: float, years: int, rate: float) -> float:
    return sum(annual / (1 + rate) ** y for y in range(1, years + 1))


def score_public_health(
    avert: AVERTData,
    ej: EJScreenData,
    annual_gen_mwh: float,
    contract_years: int = 15,
    discount_rate: float = 0.03,
) -> DimensionScore:
    """
    Score the public health impact of displacing fossil fuel generation.

    Parameters
    ----------
    avert : AVERTData
        Avoided emissions from EPA AVERT.
    ej : EJScreenData
        EJScreen indicators for the project census tract.
    annual_gen_mwh : float
        Annual generation in MWh (used for intensity normalisation).
    contract_years : int
        PPA contract term for NPV calculation.
    discount_rate : float
        Discount rate for NPV (default 3 %).

    Returns
    -------
    DimensionScore
    """
    # --- Monetise avoided emissions ---
    so2_benefit  = (avert.avoided_so2_lbs  / 2000) * _SO2_PER_TON
    nox_benefit  = (avert.avoided_nox_lbs  / 2000) * _NOX_PER_TON
    pm25_benefit = (avert.avoided_pm25_lbs / 2000) * _PM25_PER_TON
    co2_benefit  = avert.avoided_co2_tons  * _CO2_PER_TON

    annual_health_value = so2_benefit + nox_benefit + pm25_benefit + co2_benefit
    health_npv = _npv(annual_health_value, contract_years, discount_rate)

    # --- Sub-scores ---
    sub_scores: dict[str, float] = {}

    # 1. Avoided mortality risk (35 %)
    # PM2.5 displacement relative to the local baseline concentration
    pm25_baseline = ej.pm25
    avoided_pm25_pct = min(
        avert.avoided_pm25_lbs / (pm25_baseline * 1000 + 1) * 100, 100
    )
    sub_scores["avoided_mortality"] = min(100.0, avoided_pm25_pct * 5)

    # 2. Baseline pollution burden (25 %)
    # Higher score = project displaces in a more polluted area
    sub_scores["pollution_burden"] = min(100.0, ej.pollution_burden)

    # 3. Vulnerable population exposure (20 %)
    vuln_pct = ej.pct_under_5 + ej.pct_over_64 + ej.pct_low_income
    sub_scores["vulnerable_pop"] = min(100.0, vuln_pct * 1.5)

    # 4. Monetised health value per MW equivalent (20 %)
    # Normalise to $/MW so different-sized projects are comparable
    mw_equiv = max(annual_gen_mwh / 8760 / 0.28, 1)
    health_per_mw = annual_health_value / mw_equiv
    sub_scores["health_value_intensity"] = min(100.0, health_per_mw / 500 * 100)

    composite = sum(sub_scores[k] * _WEIGHTS[k] for k in _WEIGHTS)

    return DimensionScore(
        dimension="Public health",
        score=round(composite, 1),
        sub_scores=sub_scores,
        monetized_value=round(annual_health_value, 2),
        monetized_npv=round(health_npv, 2),
        methodology_notes=(
            "EPA BenMAP benefit-per-ton (2023$): "
            "SO2 $45k/t, NOx $18k/t, PM2.5 $750k/t, CO2 $51/t. "
            "AVERT marginal emission rates."
        ),
        data_quality_flag="high" if ej.pm25 > 0 else "estimated",
        key_metrics={
            "avoided_co2_tons_yr":  round(avert.avoided_co2_tons),
            "avoided_so2_lbs_yr":   round(avert.avoided_so2_lbs),
            "avoided_nox_lbs_yr":   round(avert.avoided_nox_lbs),
            "avoided_pm25_lbs_yr":  round(avert.avoided_pm25_lbs),
            "annual_health_value":  round(annual_health_value),
            "health_npv":           round(health_npv),
            "so2_benefit":          round(so2_benefit),
            "nox_benefit":          round(nox_benefit),
            "pm25_benefit":         round(pm25_benefit),
            "co2_benefit":          round(co2_benefit),
        },
    )
