"""
Main pipeline orchestrator — Section 6.

Calls all API connectors, runs five-dimension scoring, synthesises results,
and optionally applies the Enterprise Tech Buyer overlay.
"""

from src.impact_ppa.models import (
    CAPACITY_FACTORS, GridData, ImpactAnalysis, ProjectProfile,
    calc_annual_generation,
)
from src.impact_ppa.api.census import fetch_census, geocode_to_fips
from src.impact_ppa.api.ejscreen import fetch_ejscreen
from src.impact_ppa.api.egrid import EGRID_SUBREGIONS, STATE_TO_SUBREGION
from src.impact_ppa.api.avert import fetch_avert
from src.impact_ppa.api.eia import fetch_eia_rates
from src.impact_ppa.scoring.public_health import score_public_health
from src.impact_ppa.scoring.economic_development import score_economic_development
from src.impact_ppa.scoring.ecosystem_services import score_ecosystem_services
from src.impact_ppa.scoring.community_benefits import score_community_benefits
from src.impact_ppa.scoring.grid_reliability import score_grid_reliability
from src.impact_ppa.scoring.synthesis import apply_enterprise_tech_buyer_overlay, synthesize


def run_impact_analysis(
    project: ProjectProfile,
    census_api_key: str,
    eia_api_key: str,
    weights: dict = None,
    enable_enterprise_tech_buyer_overlay: bool = False,
    scope2_context=None,
) -> ImpactAnalysis:
    """
    Run the full Impact PPA analysis pipeline.

    Steps:
    1. Geocode project location to census tract FIPS codes.
    2. Pull contextual data from all API connectors.
    3. Run the five-dimension scoring engine.
    4. Synthesise composite score and Grand Unified Societal NPV.
    5. Optionally apply the Enterprise Tech Buyer community-benefits overlay.
    6. Return a fully-populated ImpactAnalysis object.
    """
    # Step 1: Geocode to FIPS
    fips = geocode_to_fips(project.latitude, project.longitude)

    # Step 2: Pull contextual data
    ej_data = fetch_ejscreen(project.latitude, project.longitude)
    census_data = fetch_census(
        fips["state_fips"], fips["county_fips"], fips["tract"], census_api_key
    )

    subregion = STATE_TO_SUBREGION.get(project.state, "RFCE")
    egrid_row = EGRID_SUBREGIONS[subregion]
    eia_result = fetch_eia_rates(project.state, eia_api_key)
    avg_retail_rate = eia_result["avg_retail_rate_cents_kwh"] / 100.0  # convert ¢ → $

    grid_data = GridData(
        egrid_subregion=subregion,
        grid_emission_factor=egrid_row["ef"],
        nox_rate=egrid_row["nox"],
        so2_rate=egrid_row["so2"],
        grid_loss_factor=egrid_row["loss"],
        coal_pct=egrid_row["coal"],
        gas_pct=egrid_row["gas"],
        renewable_pct=egrid_row["re"],
        avg_retail_rate=avg_retail_rate,
        peak_demand_mw=0.0,  # would require ISO data
    )

    annual_gen = calc_annual_generation(project)
    cf = project.capacity_factor or CAPACITY_FACTORS[project.technology]

    avert_data = fetch_avert(
        state=project.state,
        capacity_mw=project.capacity_mw,
        technology=project.technology,
        capacity_factor=cf,
    )

    # Step 3: Score five dimensions
    health = score_public_health(
        avert_data, ej_data, annual_gen,
        contract_years=project.contract_term_years,
    )
    econ = score_economic_development(
        project, census_data, annual_gen,
        contract_years=project.contract_term_years,
    )
    eco = score_ecosystem_services(
        project, grid_data, annual_gen,
        contract_years=project.contract_term_years,
    )
    comm = score_community_benefits(
        project, ej_data, census_data,
        contract_years=project.contract_term_years,
    )
    grid = score_grid_reliability(
        project, grid_data, annual_gen,
        contract_years=project.contract_term_years,
    )

    # Step 4: Synthesise
    synthesis = synthesize(health, econ, eco, comm, grid, weights)

    # Step 5: Enterprise Tech Buyer overlay (optional)
    if enable_enterprise_tech_buyer_overlay:
        apply_enterprise_tech_buyer_overlay(synthesis, econ, comm, project)

    # Step 6: Assemble and return
    return ImpactAnalysis(
        project=project,
        ej_data=ej_data,
        census_data=census_data,
        grid_data=grid_data,
        avert_data=avert_data,
        public_health=health,
        economic_development=econ,
        ecosystem_services=eco,
        community_benefits=comm,
        grid_reliability=grid,
        composite_score=synthesis["composite_score"],
        grand_unified_npv=synthesis["grand_unified_npv"],
        dimension_weights=synthesis["weights_applied"],
        ej_community_flag=comm.key_metrics.get("is_ej_community", False),
        ira_energy_community=comm.key_metrics.get("is_energy_community_ira", False),
        engagement_priority=synthesis["engagement_priority"],
        monetised_overlap=synthesis["overlap_adjustment"],
        scope2_context=scope2_context,
    )
