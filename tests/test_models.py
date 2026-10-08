"""Unit tests for data models (Section 2)."""
import pytest
from src.models import (
    BuildingProfile, BuildingType, BudgetTier, ClimateZone, FuelType,
    PortfolioInput, NormalizedEnergy, ECMRecord, AppliedECM,
    RoadmapPhase, DecarbRoadmap,
)


def make_office():
    return BuildingProfile(
        name="HQ Office",
        building_type=BuildingType.OFFICE,
        climate_zone=ClimateZone.CZ_4A,
        state="Pennsylvania",
        city="Philadelphia",
        zip_code="19103",
        gross_area_sf=150_000,
        num_floors=12,
        year_built=1985,
        electricity_kwh=2_400_000,
        natural_gas_therms=45_000,
        electricity_rate=0.12,
        gas_rate=1.15,
        demand_charge=18.0,
        peak_demand_kw=650.0,
        hvac_type="chiller",
        hvac_age_years=22,
        lighting_type="mixed",
        budget_tier=BudgetTier.MODERATE,
    )


# ---------------------------------------------------------------------------
# BuildingProfile
# ---------------------------------------------------------------------------

class TestBuildingProfile:
    def test_valid_creation(self):
        b = make_office()
        assert b.name == "HQ Office"
        assert b.building_type == BuildingType.OFFICE
        assert b.climate_zone == ClimateZone.CZ_4A
        assert b.gross_area_sf == 150_000

    def test_invalid_area(self):
        with pytest.raises(ValueError, match="gross_area_sf"):
            BuildingProfile(
                name="Bad", building_type=BuildingType.OFFICE,
                climate_zone=ClimateZone.CZ_4A,
                state="PA", city="Philadelphia", zip_code="19103",
                gross_area_sf=-100,
            )

    def test_invalid_electricity(self):
        with pytest.raises(ValueError, match="electricity_kwh"):
            BuildingProfile(
                name="Bad", building_type=BuildingType.OFFICE,
                climate_zone=ClimateZone.CZ_4A,
                state="PA", city="Philadelphia", zip_code="19103",
                gross_area_sf=10_000, electricity_kwh=-1,
            )

    def test_invalid_occupancy(self):
        with pytest.raises(ValueError, match="occupancy_pct"):
            BuildingProfile(
                name="Bad", building_type=BuildingType.OFFICE,
                climate_zone=ClimateZone.CZ_4A,
                state="PA", city="Philadelphia", zip_code="19103",
                gross_area_sf=10_000, occupancy_pct=1.5,
            )

    def test_defaults(self):
        b = BuildingProfile(
            name="Min", building_type=BuildingType.WAREHOUSE,
            climate_zone=ClimateZone.CZ_5A,
            state="IL", city="Chicago", zip_code="60601",
            gross_area_sf=50_000,
        )
        assert b.budget_tier == BudgetTier.MODERATE
        assert b.electricity_kwh == 0.0
        assert b.has_bms is False


# ---------------------------------------------------------------------------
# PortfolioInput
# ---------------------------------------------------------------------------

class TestPortfolioInput:
    def test_valid_portfolio(self):
        p = PortfolioInput(
            client_name="Acme Corp",
            buildings=[make_office()],
            target_reduction_pct=50.0,
            target_year=2035,
            base_year=2024,
        )
        assert p.client_name == "Acme Corp"
        assert len(p.buildings) == 1

    def test_empty_buildings(self):
        with pytest.raises(ValueError, match="at least one building"):
            PortfolioInput(client_name="X", buildings=[])

    def test_invalid_target(self):
        with pytest.raises(ValueError, match="target_reduction_pct"):
            PortfolioInput(
                client_name="X", buildings=[make_office()],
                target_reduction_pct=110,
            )

    def test_target_before_base(self):
        with pytest.raises(ValueError, match="target_year"):
            PortfolioInput(
                client_name="X", buildings=[make_office()],
                base_year=2030, target_year=2025,
            )


# ---------------------------------------------------------------------------
# Enumerations
# ---------------------------------------------------------------------------

class TestEnums:
    def test_building_types_count(self):
        assert len(BuildingType) == 16

    def test_climate_zones_count(self):
        assert len(ClimateZone) == 15

    def test_fuel_types_count(self):
        assert len(FuelType) == 9

    def test_budget_tiers_count(self):
        assert len(BudgetTier) == 4

    def test_building_type_values(self):
        assert BuildingType.OFFICE.value == "Office"
        assert BuildingType.DATA_CENTER.value == "Data center"

    def test_climate_zone_names(self):
        assert ClimateZone.CZ_4A.name == "CZ_4A"
        assert ClimateZone.CZ_1A.value == "1A — Very hot, humid"

    def test_fuel_type_names(self):
        assert FuelType.ELECTRICITY.name == "ELECTRICITY"
        assert FuelType.NATURAL_GAS.name == "NATURAL_GAS"


# ---------------------------------------------------------------------------
# ECMRecord
# ---------------------------------------------------------------------------

class TestECMRecord:
    def test_defaults(self):
        ecm = ECMRecord(
            ecm_id="TEST-001",
            name="Test ECM",
            description="A test measure",
            domain="Lighting",
            sub_domain="Interior",
            applicable_building_types=[BuildingType.OFFICE],
        )
        assert ecm.sequence_priority == 50
        assert ecm.max_building_size_sf == float("inf")
        assert ecm.min_building_size_sf == 0
        assert ecm.ira_eligible is False
        assert ecm.interaction_type == "none"
        assert ecm.confidence_level == "medium"

    def test_custom_values(self):
        ecm = ECMRecord(
            ecm_id="LTG-001",
            name="LED retrofit",
            description="LED lighting upgrade",
            domain="Lighting",
            sub_domain="Interior lighting",
            applicable_building_types=list(BuildingType),
            savings_pct_low=30,
            savings_pct_mid=40,
            savings_pct_high=50,
            savings_fuel=FuelType.ELECTRICITY,
            affected_end_use="Lighting",
            sequence_priority=15,
            ira_eligible=False,
        )
        assert ecm.ecm_id == "LTG-001"
        assert ecm.savings_pct_mid == 40
        assert ecm.sequence_priority == 15
