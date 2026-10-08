"""
Main analysis pipeline — Section 7.

run_decarb_analysis: End-to-end orchestration from PortfolioInput → DecarbRoadmap.
"""

from __future__ import annotations
from src.models import DecarbRoadmap, Locale, NormalizedEnergy, PortfolioInput
from src.egrid import STATE_TO_SUBREGION, EGRID_SUBREGIONS
from src.weather import get_climate_normals
from src.normalization import normalize_building
from src.ecm_database import load_ecm_database, filter_ecms
from src.financial_engine import calculate_ecm_financials
from src.roadmap_builder import build_roadmap


def run_decarb_analysis(
    portfolio: PortfolioInput,
    egrid_subregion: str | None = None,
) -> DecarbRoadmap:
    """Full decarbonization roadmap pipeline.

    Steps:
      1. Normalize energy data for each building using eGRID emission factor
         and climate-zone weather normals.
      2. Filter the ECM database and calculate financials for each building.
      3. Build the phased roadmap (interactions, glide path, gap analysis).

    The EU-Germany locale (portfolio.locale == Locale.DE) runs the parallel
    German data layer in src/de/ instead.
    """
    if portfolio.locale == Locale.DE:
        from src.de.pipeline import run_german_analysis
        return run_german_analysis(portfolio)

    ecm_database = load_ecm_database()

    normalized_buildings: list[NormalizedEnergy] = []
    for building in portfolio.buildings:
        subregion   = egrid_subregion or STATE_TO_SUBREGION.get(building.state, "RFCW")
        elec_ef     = EGRID_SUBREGIONS[subregion]["ef"]
        weather     = get_climate_normals(building.climate_zone)
        normalized  = normalize_building(building, elec_ef, weather)
        normalized_buildings.append(normalized)

    all_applied = []
    for building, normalized in zip(portfolio.buildings, normalized_buildings):
        applicable = filter_ecms(
            building,
            ecm_database,
            include_renewables=portfolio.include_renewables,
            include_electrification=portfolio.include_electrification,
        )
        for ecm in applicable:
            applied = calculate_ecm_financials(ecm, building, normalized, portfolio)
            if applied.annual_co2_savings_tons > 0.1 and applied.annual_cost_savings > 0:
                all_applied.append(applied)

    return build_roadmap(portfolio, all_applied, normalized_buildings)
