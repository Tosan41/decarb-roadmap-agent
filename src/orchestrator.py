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
from src.us_engine import analyse_building
from src.roadmap_builder import build_roadmap


def run_decarb_analysis(
    portfolio: PortfolioInput,
    egrid_subregion: str | None = None,
) -> DecarbRoadmap:
    """Full decarbonization roadmap pipeline.

    Steps:
      1. Normalize energy data for each building using eGRID emission factor
         and climate-zone weather normals.
      2. Filter the ECM database; apply measures with interactive, fuel-consistent
         energy accounting (src/us_engine.py).
      3. Build the phased roadmap (glide path, targets, gap analysis).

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
        subregion = egrid_subregion or STATE_TO_SUBREGION.get(building.state, "RFCW")
        # Interactive, fuel-consistent savings (src/us_engine.py)
        all_applied.extend(analyse_building(
            building, normalized, applicable, portfolio, EGRID_SUBREGIONS[subregion]["ef"]))

    return build_roadmap(portfolio, all_applied, normalized_buildings, apply_interactions=False)
