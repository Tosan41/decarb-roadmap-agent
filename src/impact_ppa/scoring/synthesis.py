"""
Synthesis layer — composite score and Grand Unified Societal NPV (Section 5).

synthesize()
    Combines the five dimension scores into a weighted composite and sums
    the monetised NPVs into the Grand Unified Societal NPV (GUSN NPV), after
    removing any quantity valued in more than one dimension (monetised_overlap).

apply_enterprise_tech_buyer_overlay()  [optional module]
    Adds three Enterprise Tech Buyer scoring layers on top of the base synthesis:
      1. Workforce inclusion index
      2. Secondary benefits multiplier (RIMS II regional input-output)
      3. Adjusted GUSN NPV
"""

from src.impact_ppa.models import DimensionScore, ProjectProfile

DEFAULT_WEIGHTS = {
    "public_health":        0.20,
    "economic_development": 0.20,
    "ecosystem_services":   0.20,
    "community_benefits":   0.20,
    "grid_reliability":     0.20,
}

_DIM_KEYS = list(DEFAULT_WEIGHTS.keys())

# RIMS II regional multiplier (conservative estimate)
# Every $1 of direct economic impact generates ~$1.8 in total economic activity.
_RIMS_MULTIPLIER = 1.8


def monetised_overlap(health: DimensionScore, grid: DimensionScore) -> dict:
    """
    Overlap check run BEFORE the dimension values are combined.

    Avoided CO2 is valued at the social cost of carbon twice:
      * Public health  — `co2_benefit`: AVERT displaced CO2 × SCC (marginal displacement)
      * Grid reliability — `decarb_value_yr`: generation × eGRID average EF × SCC
    Both value the same physical quantity (tonnes of CO2 not emitted), so only
    one may enter the combined totals.  The public-health valuation is kept
    (AVERT marginal emissions are the closer estimate of what is displaced);
    the grid valuation is excluded from the totals.  Dimension scores and each
    dimension's own monetised value are unchanged.

    Returns {"annual", "npv", "items"}; zeros when either side is absent.
    """
    co2_ph = float(health.key_metrics.get("co2_benefit", 0) or 0)
    decarb_yr = float(grid.key_metrics.get("decarb_value_yr", 0) or 0)
    decarb_npv = float(grid.key_metrics.get("decarb_npv", 0) or 0)
    if co2_ph <= 0 or decarb_yr <= 0:
        return {"annual": 0.0, "npv": 0.0, "items": []}
    return {
        "annual": decarb_yr,
        "npv": decarb_npv,
        "items": [{
            "physical_quantity": "avoided_co2_t",
            "kept": "Public health — avoided CO2 at SCC (AVERT marginal)",
            "excluded": "Grid reliability — grid decarbonisation value (eGRID average EF × SCC)",
            "excluded_annual": round(decarb_yr),
            "excluded_npv": round(decarb_npv),
        }],
    }


def synthesize(
    health: DimensionScore,
    econ:   DimensionScore,
    eco:    DimensionScore,
    comm:   DimensionScore,
    grid:   DimensionScore,
    weights: dict = None,
) -> dict:
    """
    Combine five dimension scores into a composite and Grand Unified Societal NPV.

    Parameters
    ----------
    health, econ, eco, comm, grid : DimensionScore
        Outputs from the five dimension scorers.
    weights : dict, optional
        Per-dimension weights that must sum to 1.0.
        If None, equal weights (20 % each) are used.

    Returns
    -------
    dict with keys:
        composite_score         float 0–100
        grand_unified_npv       int   $     (sum of dimension NPVs less overlap)
        annual_societal_value   int   $/yr  (sum of dimension values less overlap)
        overlap_adjustment      dict  quantities valued in >1 dimension, excluded once
        weights_applied         dict
        engagement_priority     str   "standard" | "enhanced" | "critical"
        dimension_rankings      list  [(name, score), …] sorted descending
    """
    w = weights or DEFAULT_WEIGHTS

    # Validate weights sum to ~1.0
    total = sum(w.values())
    if abs(total - 1.0) > 0.01:
        raise ValueError(
            f"Dimension weights must sum to 1.0, got {total:.3f}. "
            f"Weights: {w}"
        )

    dimensions = [health, econ, eco, comm, grid]

    composite_score = sum(
        d.score * w[k] for d, k in zip(dimensions, _DIM_KEYS)
    )
    # Overlap check before combining: avoided CO2 must be counted once.
    overlap = monetised_overlap(health, grid)
    grand_unified_npv   = sum(d.monetized_npv   for d in dimensions) - overlap["npv"]
    annual_societal_value = sum(d.monetized_value for d in dimensions) - overlap["annual"]

    # Engagement priority driven by EJ index sub-score
    ej_score = comm.sub_scores.get("ej_index", 0.0)
    if ej_score >= 80:
        engagement = "critical"
    elif ej_score >= 50:
        engagement = "enhanced"
    else:
        engagement = "standard"

    return {
        "composite_score":       round(composite_score, 1),
        "grand_unified_npv":     round(grand_unified_npv),
        "overlap_adjustment":    overlap,
        "annual_societal_value": round(annual_societal_value),
        "weights_applied":       w,
        "engagement_priority":   engagement,
        "dimension_rankings": sorted(
            [(d.dimension, d.score) for d in dimensions],
            key=lambda x: x[1],
            reverse=True,
        ),
    }


def apply_enterprise_tech_buyer_overlay(
    synthesis: dict,
    econ:      DimensionScore,
    comm:      DimensionScore,
    project:   ProjectProfile,
) -> dict:
    """
    Apply Enterprise Tech Buyer community benefits framework (Section 5.2).

    Adds three layers on top of the base synthesis dict and returns the
    augmented dict (the input dict is mutated in place and also returned).

    Layers
    ------
    1. Workforce inclusion index
       Combines local hiring potential (derived from demographic vulnerability)
       with apprenticeship programme likelihood (larger projects more likely).

    2. Secondary benefits multiplier (RIMS II)
       Every $1 of direct economic impact generates ~$1.8 in regional activity.
       The secondary value = econ NPV × (multiplier − 1).

    3. Adjusted GUSN NPV
       Base GUSN NPV + secondary benefits value.

    Parameters
    ----------
    synthesis : dict
        Output of synthesize().
    econ, comm : DimensionScore
    project : ProjectProfile

    Returns
    -------
    dict
        The same synthesis dict with a ``enterprise_tech_buyer_overlay`` key added.
    """
    # Workforce inclusion index (0–100)
    local_hiring_potential = min(
        100.0, comm.sub_scores.get("demographic_vulnerability", 50.0) * 1.2
    )
    # Larger projects (≥ 50 MW) are more likely to support formal apprenticeships
    apprenticeship_score = 60.0 if project.capacity_mw >= 50 else 30.0
    workforce_inclusion = local_hiring_potential * 0.6 + apprenticeship_score * 0.4

    # Secondary economic benefits via RIMS II multiplier
    secondary_value  = econ.monetized_npv * (_RIMS_MULTIPLIER - 1)
    adjusted_gusn    = synthesis["grand_unified_npv"] + secondary_value

    synthesis["enterprise_tech_buyer_overlay"] = {
        "workforce_inclusion_index":    round(workforce_inclusion, 1),
        "secondary_benefits_multiplier": _RIMS_MULTIPLIER,
        "secondary_benefits_value":      round(secondary_value),
        "adjusted_gusn_npv":             round(adjusted_gusn),
        "enabled":                       True,
    }
    return synthesis
