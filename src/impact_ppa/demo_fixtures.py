"""
Shared test fixtures for scorer unit tests.
Provides realistic but synthetic data objects covering a range of scenarios.
No network calls are made anywhere in this module.
"""

from src.impact_ppa.models import (
    AVERTData, CensusData, EJScreenData, GridData,
    OfftakeStructure, ProjectProfile, Technology,
)


# ---------------------------------------------------------------------------
# Base project — 150 MW utility solar in Texas
# ---------------------------------------------------------------------------

def base_project(**overrides) -> ProjectProfile:
    defaults = dict(
        name="Lone Star Solar I",
        latitude=31.45,
        longitude=-100.45,
        state="Texas",
        county="Tom Green",
        capacity_mw=150.0,
        technology=Technology.SOLAR_UTILITY,
        offtake_structure=OfftakeStructure.VPPA,
        contract_term_years=15,
        cod_year=2027,
        developer="NextEra Energy",
    )
    defaults.update(overrides)
    return ProjectProfile(**defaults)


# ---------------------------------------------------------------------------
# EJScreen data — mid-burden community (realistic Philadelphia tract)
# ---------------------------------------------------------------------------

def base_ej(**overrides) -> EJScreenData:
    defaults = dict(
        pm25=8.5,
        ozone=42.0,
        diesel_pm=0.55,
        air_toxics_cancer=28.0,
        air_toxics_resp=1.4,
        wastewater=0.3,
        proximity_superfund=35.0,
        proximity_rmp=22.0,
        proximity_hazwaste=18.0,
        ej_index=65.0,
        pollution_burden=60.0,
        pct_minority=0.48,
        pct_low_income=0.32,
        pct_linguistically_isolated=0.07,
        pct_under_5=0.06,
        pct_over_64=0.14,
    )
    defaults.update(overrides)
    return EJScreenData(**defaults)


def high_ej(**overrides) -> EJScreenData:
    """EJ community (≥ 80th percentile) — triggers flags."""
    defaults = dict(ej_index=85.0, pollution_burden=82.0,
                    pct_minority=0.72, pct_low_income=0.55,
                    proximity_superfund=88.0)
    defaults.update(overrides)   # caller wins
    return base_ej(**defaults)


def low_ej(**overrides) -> EJScreenData:
    """Affluent, low-burden community."""
    defaults = dict(ej_index=20.0, pollution_burden=18.0,
                    pct_minority=0.12, pct_low_income=0.05, pm25=4.0)
    defaults.update(overrides)
    return base_ej(**defaults)


# ---------------------------------------------------------------------------
# Census data
# ---------------------------------------------------------------------------

def base_census(**overrides) -> CensusData:
    defaults = dict(
        median_household_income=55_000.0,
        per_capita_income=28_000.0,
        unemployment_rate=5.2,
        poverty_rate=14.0,
        population=12_000,
        total_housing_units=5_200,
        pct_renter_occupied=38.0,
        pct_no_vehicle=8.5,
        pct_no_health_insurance=12.0,
        county_name="Tom Green County, Texas",
        tract_id="48113010100",
    )
    defaults.update(overrides)
    return CensusData(**defaults)


def distressed_census(**overrides) -> CensusData:
    """High-poverty, high-unemployment tract — triggers IRA energy community flag."""
    defaults = dict(median_household_income=30_000.0, per_capita_income=15_000.0,
                    unemployment_rate=8.5, poverty_rate=28.0)
    defaults.update(overrides)
    return base_census(**defaults)


def affluent_census(**overrides) -> CensusData:
    defaults = dict(median_household_income=120_000.0, per_capita_income=65_000.0,
                    unemployment_rate=2.5, poverty_rate=4.0)
    defaults.update(overrides)
    return base_census(**defaults)


# ---------------------------------------------------------------------------
# Grid data — three representative regions
# ---------------------------------------------------------------------------

def texas_grid(**overrides) -> GridData:
    defaults = dict(
        egrid_subregion="ERCT",
        grid_emission_factor=0.388,
        nox_rate=0.42,
        so2_rate=0.28,
        grid_loss_factor=0.05,
        coal_pct=15.0,
        gas_pct=47.0,
        renewable_pct=28.0,
        avg_retail_rate=0.125,
        peak_demand_mw=80_000.0,
    )
    defaults.update(overrides)
    return GridData(**defaults)


def midwest_grid(**overrides) -> GridData:
    """High-coal Midwest grid — high displacement potential."""
    defaults = dict(egrid_subregion="RFCW", grid_emission_factor=0.548,
                    nox_rate=0.55, so2_rate=0.82, grid_loss_factor=0.06,
                    coal_pct=42.0, gas_pct=28.0, renewable_pct=8.0,
                    avg_retail_rate=0.135)
    defaults.update(overrides)
    return texas_grid(**defaults)


def california_grid(**overrides) -> GridData:
    """Clean California grid — lower displacement potential."""
    defaults = dict(egrid_subregion="CAMX", grid_emission_factor=0.225,
                    nox_rate=0.12, so2_rate=0.03, grid_loss_factor=0.08,
                    coal_pct=0.3, gas_pct=42.0, renewable_pct=35.0,
                    avg_retail_rate=0.259)
    defaults.update(overrides)
    return texas_grid(**defaults)


# ---------------------------------------------------------------------------
# AVERT data
# ---------------------------------------------------------------------------

def base_avert(**overrides) -> AVERTData:
    """Typical Texas solar AVERT output for 150 MW @ CF=0.25."""
    # 150 MW × 8760 h × 0.25 CF × 0.45 tCO2/MWh = 147,825 tCO2/yr
    annual_gen = 150 * 8760 * 0.25
    defaults = dict(
        avoided_co2_tons=annual_gen * 0.45,
        avoided_nox_lbs=annual_gen * 0.48,
        avoided_so2_lbs=annual_gen * 0.30,
        avoided_pm25_lbs=annual_gen * 0.035,
        marginal_emission_rate=0.45,
    )
    defaults.update(overrides)
    return AVERTData(**defaults)


def zero_avert(**overrides) -> AVERTData:
    """Battery storage — no displaced generation."""
    return AVERTData(
        avoided_co2_tons=0.0,
        avoided_nox_lbs=0.0,
        avoided_so2_lbs=0.0,
        avoided_pm25_lbs=0.0,
        marginal_emission_rate=0.0,
        **overrides,
    )


# ---------------------------------------------------------------------------
# Convenience: annual generation for the base project
# ---------------------------------------------------------------------------

BASE_ANNUAL_GEN_MWH = 150 * 8760 * 0.25   # 328,500 MWh/yr
