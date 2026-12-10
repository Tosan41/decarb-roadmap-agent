"""
Main analysis pipeline — Section 7.

run_decarb_analysis: End-to-end orchestration from PortfolioInput → DecarbRoadmap.
"""

from __future__ import annotations
from dataclasses import replace
from datetime import date
from typing import Optional

from src.models import DecarbRoadmap, Locale, NormalizedEnergy, PortfolioInput
from src.egrid import STATE_TO_SUBREGION, EGRID_SUBREGIONS
from src.weather import get_climate_normals
from src.normalization import normalize_building
from src.ecm_database import load_ecm_database, filter_ecms
from src.us_engine import analyse_building_ctx
from src.planning import planning_details
from src.roadmap_builder import build_roadmap


def run_decarb_analysis(
    portfolio: PortfolioInput,
    egrid_subregion: str | None = None,
    as_of: Optional[date] = None,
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
        return run_german_analysis(portfolio, as_of=as_of)

    from src.models import BuildingProfile
    if not all(isinstance(b, BuildingProfile) for b in portfolio.buildings):
        raise TypeError("The US workflow needs US site inputs; a portfolio mixing US and "
                        "European sites is not supported in this phase — run them separately.")
    from src.us_credits import apply_federal_credit
    ecm_database = load_ecm_database()

    normalized_buildings: list[NormalizedEnergy] = []
    for building in portfolio.buildings:
        subregion   = egrid_subregion or STATE_TO_SUBREGION.get(building.state, "RFCW")
        elec_ef     = EGRID_SUBREGIONS[subregion]["ef"]
        weather     = get_climate_normals(building.climate_zone)
        normalized  = normalize_building(building, elec_ef, weather)
        normalized_buildings.append(normalized)

    as_of = as_of or date.today()
    # Work is scheduled from the analysis date, not the baseline (data) year (src/planning.py)
    planning = planning_details(portfolio.base_year, portfolio.target_year, as_of)
    windows = planning["windows"]

    all_applied = []
    contexts = {}
    for building, normalized in zip(portfolio.buildings, normalized_buildings):
        applicable = filter_ecms(
            building,
            ecm_database,
            include_renewables=portfolio.include_renewables,
            include_electrification=portfolio.include_electrification,
        )
        subregion = egrid_subregion or STATE_TO_SUBREGION.get(building.state, "RFCW")
        # Interactive, fuel-consistent savings (src/us_engine.py)
        applied, ctx = analyse_building_ctx(
            building, normalized, applicable, portfolio, EGRID_SUBREGIONS[subregion]["ef"])
        # Each measure starts at the opening year of its phase window
        # (the federal solar credit is applied last, so it cannot change the measures or years)
        all_applied.extend(apply_federal_credit(
            replace(a, implementation_year=windows[a.recommended_phase][0]), portfolio) for a in applied)
        contexts[building.name] = ctx

    roadmap = build_roadmap(portfolio, all_applied, normalized_buildings,
                            apply_interactions=False, phase_windows=windows)
    from src.country import SiteCoverage, country_coverage
    from src.de.pipeline import coverage_summary
    coverage = [SiteCoverage(b.name, "US", "us", country_coverage("US")) for b in portfolio.buildings]
    roadmap.locale_details = {"locale": "us", "planning": planning,
                              "budget_contexts": contexts,
                              "currency": "USD",
                              "coverage": coverage,
                              "coverage_summary": coverage_summary(coverage),
                              "excluded_sites": [],
                              "all_sites": [b.name for b in portfolio.buildings],
                              "site_objects": list(portfolio.buildings),
                              "country_basis": dict(portfolio.country_basis),
                              "fx_rates": [],
                              "analysis_date": as_of or date.today()}
    if portfolio.capital_budget is not None:
        from src.us_budget import build_us_funded_package
        roadmap.funded_package = build_us_funded_package(
            roadmap, portfolio.capital_budget, portfolio.budget_phases)
    return roadmap
