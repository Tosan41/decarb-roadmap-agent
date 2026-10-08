"""
CBECS 2018-based EUI benchmarking, percentile estimation, and ENERGY STAR
score approximation.

Site EUI values are kBtu/sf/yr from the 2018 CBECS public-use file.
Percentile breakpoints (p10/p25/p50/p75/p90) are approximate; they are used
for linear interpolation when estimating a building's percentile rank relative
to national stock.

End-use fractions sum to 1.0 for each building type.  They represent the
approximate share of total site energy consumed by each end-use category,
derived from CBECS 2018 Table E1 / E5 shares.
"""

from __future__ import annotations
from src.models import BuildingType

# CBECS 2018 median site EUI (kBtu/sf/yr) by building type
CBECS_MEDIAN_EUI: dict[BuildingType, float] = {
    BuildingType.OFFICE:       79.0,
    BuildingType.RETAIL:       57.0,
    BuildingType.HEALTHCARE:  237.0,
    BuildingType.EDUCATION:    57.0,
    BuildingType.HOSPITALITY:  95.0,
    BuildingType.GROCERY:     368.0,
    BuildingType.WAREHOUSE:    34.0,
    BuildingType.INDUSTRIAL:   95.0,
    BuildingType.MULTIFAMILY:  64.0,
    BuildingType.DATA_CENTER: 400.0,
    BuildingType.GOVERNMENT:   95.0,
    BuildingType.LABORATORY:  300.0,
    BuildingType.RESTAURANT:  368.0,
    BuildingType.TRANSIT:      75.0,
    BuildingType.WORSHIP:      29.0,
    BuildingType.MIXED_USE:    72.0,
}

# CBECS 2018 site EUI percentile breakpoints (kBtu/sf/yr)
# Keys are BuildingType; values are [p10, p25, p50, p75, p90]
CBECS_PERCENTILES: dict[BuildingType, list[float]] = {
    BuildingType.OFFICE:       [ 27.0,  46.0,  79.0, 130.0, 200.0],
    BuildingType.RETAIL:       [ 18.0,  32.0,  57.0,  92.0, 150.0],
    BuildingType.HEALTHCARE:   [ 80.0, 140.0, 237.0, 360.0, 520.0],
    BuildingType.EDUCATION:    [ 20.0,  36.0,  57.0,  89.0, 135.0],
    BuildingType.HOSPITALITY:  [ 35.0,  58.0,  95.0, 150.0, 225.0],
    BuildingType.GROCERY:      [120.0, 210.0, 368.0, 570.0, 800.0],
    BuildingType.WAREHOUSE:    [ 10.0,  19.0,  34.0,  60.0, 100.0],
    BuildingType.INDUSTRIAL:   [ 30.0,  55.0,  95.0, 160.0, 260.0],
    BuildingType.MULTIFAMILY:  [ 22.0,  38.0,  64.0, 103.0, 160.0],
    BuildingType.DATA_CENTER:  [150.0, 250.0, 400.0, 600.0, 900.0],
    BuildingType.GOVERNMENT:   [ 30.0,  55.0,  95.0, 155.0, 235.0],
    BuildingType.LABORATORY:   [100.0, 180.0, 300.0, 460.0, 650.0],
    BuildingType.RESTAURANT:   [120.0, 210.0, 368.0, 570.0, 800.0],
    BuildingType.TRANSIT:      [ 25.0,  44.0,  75.0, 120.0, 185.0],
    BuildingType.WORSHIP:      [ 10.0,  17.0,  29.0,  50.0,  82.0],
    BuildingType.MIXED_USE:    [ 22.0,  40.0,  72.0, 118.0, 185.0],
}

# CBECS 2018 end-use fractions (fractions of total site energy)
# Keys: heating, cooling, lighting, plug_loads, water_heating, other
END_USE_BREAKDOWN: dict[BuildingType, dict[str, float]] = {
    BuildingType.OFFICE: {
        "heating": 0.27, "cooling": 0.15, "lighting": 0.26,
        "plug_loads": 0.21, "water_heating": 0.02, "other": 0.09,
    },
    BuildingType.RETAIL: {
        "heating": 0.25, "cooling": 0.14, "lighting": 0.36,
        "plug_loads": 0.15, "water_heating": 0.03, "other": 0.07,
    },
    BuildingType.HEALTHCARE: {
        "heating": 0.30, "cooling": 0.12, "lighting": 0.12,
        "plug_loads": 0.18, "water_heating": 0.15, "other": 0.13,
    },
    BuildingType.EDUCATION: {
        "heating": 0.35, "cooling": 0.10, "lighting": 0.24,
        "plug_loads": 0.14, "water_heating": 0.08, "other": 0.09,
    },
    BuildingType.HOSPITALITY: {
        "heating": 0.30, "cooling": 0.12, "lighting": 0.18,
        "plug_loads": 0.12, "water_heating": 0.22, "other": 0.06,
    },
    BuildingType.GROCERY: {
        "heating": 0.14, "cooling": 0.08, "lighting": 0.12,
        "plug_loads": 0.12, "water_heating": 0.10, "other": 0.44,
    },
    BuildingType.WAREHOUSE: {
        "heating": 0.40, "cooling": 0.05, "lighting": 0.30,
        "plug_loads": 0.10, "water_heating": 0.05, "other": 0.10,
    },
    BuildingType.INDUSTRIAL: {
        "heating": 0.20, "cooling": 0.06, "lighting": 0.12,
        "plug_loads": 0.10, "water_heating": 0.04, "other": 0.48,
    },
    BuildingType.MULTIFAMILY: {
        "heating": 0.38, "cooling": 0.08, "lighting": 0.16,
        "plug_loads": 0.18, "water_heating": 0.15, "other": 0.05,
    },
    BuildingType.DATA_CENTER: {
        "heating": 0.02, "cooling": 0.40, "lighting": 0.01,
        "plug_loads": 0.55, "water_heating": 0.01, "other": 0.01,
    },
    BuildingType.GOVERNMENT: {
        "heating": 0.30, "cooling": 0.14, "lighting": 0.22,
        "plug_loads": 0.19, "water_heating": 0.05, "other": 0.10,
    },
    BuildingType.LABORATORY: {
        "heating": 0.22, "cooling": 0.20, "lighting": 0.10,
        "plug_loads": 0.22, "water_heating": 0.08, "other": 0.18,
    },
    BuildingType.RESTAURANT: {
        "heating": 0.14, "cooling": 0.08, "lighting": 0.12,
        "plug_loads": 0.12, "water_heating": 0.10, "other": 0.44,
    },
    BuildingType.TRANSIT: {
        "heating": 0.30, "cooling": 0.14, "lighting": 0.30,
        "plug_loads": 0.14, "water_heating": 0.04, "other": 0.08,
    },
    BuildingType.WORSHIP: {
        "heating": 0.45, "cooling": 0.10, "lighting": 0.28,
        "plug_loads": 0.08, "water_heating": 0.05, "other": 0.04,
    },
    BuildingType.MIXED_USE: {
        "heating": 0.30, "cooling": 0.13, "lighting": 0.22,
        "plug_loads": 0.18, "water_heating": 0.10, "other": 0.07,
    },
}

# Building types that have an ENERGY STAR score program
_ENERGY_STAR_ELIGIBLE: set[BuildingType] = {
    BuildingType.OFFICE,
    BuildingType.RETAIL,
    BuildingType.HEALTHCARE,
    BuildingType.EDUCATION,
    BuildingType.HOSPITALITY,
    BuildingType.GROCERY,
    BuildingType.WAREHOUSE,
    BuildingType.MULTIFAMILY,
    BuildingType.DATA_CENTER,
    BuildingType.GOVERNMENT,
}

# Percentile breakpoints used in estimate_percentile() as (eui, percentile) pairs
_PERCENTILE_NODES = [0.0, 10.0, 25.0, 50.0, 75.0, 90.0, 99.0]


def get_cbecs_median_eui(building_type: BuildingType) -> float:
    """Return the CBECS 2018 median site EUI (kBtu/sf/yr) for the building type."""
    return CBECS_MEDIAN_EUI[building_type]


def get_end_use_breakdown(building_type: BuildingType) -> dict[str, float]:
    """Return end-use energy fractions for the building type.

    Keys: heating, cooling, lighting, plug_loads, water_heating, other.
    Values sum to 1.0.
    """
    return END_USE_BREAKDOWN[building_type].copy()


def estimate_percentile(building_type: BuildingType, site_eui: float) -> float:
    """Estimate the national stock percentile rank (0–100) for the given site EUI.

    Uses piecewise linear interpolation through CBECS p10/p25/p50/p75/p90
    breakpoints.  Values below p10 are linearly extrapolated to 0 at EUI=0;
    values above p90 are extrapolated to 99 at 1.5× the p90 value.
    """
    if site_eui <= 0:
        return 0.0

    breakpoints = CBECS_PERCENTILES[building_type]  # [p10, p25, p50, p75, p90]
    eui_nodes = [0.0] + breakpoints + [breakpoints[-1] * 1.5]
    pct_nodes = [0.0, 10.0, 25.0, 50.0, 75.0, 90.0, 99.0]

    if site_eui >= eui_nodes[-1]:
        return 99.0

    for i in range(len(eui_nodes) - 1):
        lo_eui, hi_eui = eui_nodes[i], eui_nodes[i + 1]
        lo_pct, hi_pct = pct_nodes[i], pct_nodes[i + 1]
        if lo_eui <= site_eui <= hi_eui:
            t = (site_eui - lo_eui) / (hi_eui - lo_eui)
            return lo_pct + t * (hi_pct - lo_pct)

    return 99.0


def estimate_energy_star_score(
    building_type: BuildingType,
    source_eui: float,
) -> float | None:
    """Estimate an ENERGY STAR-like score (1–100) from source EUI.

    Returns None for building types without an ENERGY STAR program.
    Score approximation: score ≈ 100 − percentile(source_eui converted to site).
    We use the same source-to-site ratio as normalization (electricity = 2.80,
    gas = 1.05) and approximate via the building-type CBECS percentile.
    The score is clamped to [1, 99].
    """
    if building_type not in _ENERGY_STAR_ELIGIBLE:
        return None

    # Source EUI → approximate site EUI (office-generic conversion, ~1.7 blended)
    approx_site_eui = source_eui / 1.70
    percentile = estimate_percentile(building_type, approx_site_eui)
    score = 100.0 - percentile
    return max(1.0, min(99.0, round(score, 1)))
