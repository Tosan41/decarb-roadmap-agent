"""Unit tests for the energy normalization layer (Phase 2).

Reference building: 150,000 sf office in Philadelphia (CZ 4A, RFCE grid).
  electricity: 2,400,000 kWh   @ $0.12/kWh
  natural gas:    45,000 therms @ $1.15/therm
  peak demand:       650 kW,  demand charge $18/kW/month

Pre-computed expected values:
  elec_kbtu     = 2,400,000 × 3.412 = 8,188,800
  gas_kbtu      = 45,000 × 100      = 4,500,000
  total_kbtu    = 12,688,800
  site_eui      = 12,688,800 / 150,000 = 84.6 kBtu/sf
  source_eui    = (8,188,800×2.80 + 4,500,000×1.05) / 150,000
               = (22,928,640 + 4,725,000) / 150,000 = 184.4 kBtu/sf
  elec_co2      = 2,400 MWh × 0.322 tCO2e/MWh = 772.8 t
  gas_co2       = 45,000 × 0.00531             = 238.95 t
  total_co2     = 1,011.75 t
  carbon_int    = 1,011.75 × 1000 / 150,000    = 6.745 kgCO2e/sf
  elec_cost     = 2,400,000 × 0.12             = 288,000
  gas_cost      = 45,000 × 1.15               = 51,750
  demand_cost   = 650 × 18 × 12               = 140,400
  total_cost    = 480,150
  cost_per_sf   = 480,150 / 150,000           = 3.20
  CBECS median  = 79.0 kBtu/sf
  eui_vs_median = (84.6 - 79) / 79 × 100     = +7.1%
"""

import pytest
from src.models import BuildingProfile, BuildingType, ClimateZone, BudgetTier
from src.normalization import normalize_building, KBTU_FACTORS, EMISSION_FACTORS
from src.models import FuelType


@pytest.fixture
def philly_office():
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
# kBtu conversion constants
# ---------------------------------------------------------------------------

class TestKbtuFactors:
    def test_kwh_factor(self):
        assert KBTU_FACTORS["kwh"] == pytest.approx(3.412)

    def test_therms_factor(self):
        assert KBTU_FACTORS["therms"] == pytest.approx(100.0)

    def test_propane_factor(self):
        assert KBTU_FACTORS["gallons_propane"] == pytest.approx(91.5)


# ---------------------------------------------------------------------------
# Emission factor constants
# ---------------------------------------------------------------------------

class TestEmissionFactors:
    def test_natural_gas_ef(self):
        assert EMISSION_FACTORS[FuelType.NATURAL_GAS] == pytest.approx(0.00531)

    def test_electricity_ef_is_none(self):
        assert EMISSION_FACTORS[FuelType.ELECTRICITY] is None

    def test_fuel_oil_2_ef(self):
        assert EMISSION_FACTORS[FuelType.FUEL_OIL_2] == pytest.approx(0.01016)


# ---------------------------------------------------------------------------
# normalize_building — basic structure
# ---------------------------------------------------------------------------

class TestNormalizeBuilding:
    def test_returns_normalized_energy(self, philly_office):
        from src.models import NormalizedEnergy
        result = normalize_building(philly_office)
        assert isinstance(result, NormalizedEnergy)

    def test_building_name_preserved(self, philly_office):
        result = normalize_building(philly_office)
        assert result.building_name == "HQ Office"

    # -----------------------------------------------------------------------
    # kBtu conversions
    # -----------------------------------------------------------------------

    def test_electricity_kbtu(self, philly_office):
        result = normalize_building(philly_office)
        assert result.electricity_kbtu == pytest.approx(8_188_800, rel=1e-4)

    def test_gas_kbtu(self, philly_office):
        result = normalize_building(philly_office)
        assert result.gas_kbtu == pytest.approx(4_500_000, rel=1e-4)

    def test_total_kbtu(self, philly_office):
        result = normalize_building(philly_office)
        assert result.total_kbtu == pytest.approx(12_688_800, rel=1e-4)

    def test_other_kbtu_zero(self, philly_office):
        result = normalize_building(philly_office)
        assert result.other_kbtu == pytest.approx(0.0)

    # -----------------------------------------------------------------------
    # EUI
    # -----------------------------------------------------------------------

    def test_site_eui(self, philly_office):
        result = normalize_building(philly_office)
        assert result.site_eui == pytest.approx(84.6, abs=0.5)

    def test_source_eui(self, philly_office):
        result = normalize_building(philly_office)
        assert result.source_eui == pytest.approx(184.4, abs=1.0)

    def test_source_kbtu(self, philly_office):
        result = normalize_building(philly_office)
        expected = 8_188_800 * 2.80 + 4_500_000 * 1.05
        assert result.total_source_kbtu == pytest.approx(expected, rel=1e-4)

    # -----------------------------------------------------------------------
    # Weather normalization (no actual data → ratio = 1, so EUI unchanged)
    # -----------------------------------------------------------------------

    def test_weather_norm_eui_equals_site_when_no_weather_data(self, philly_office):
        result = normalize_building(philly_office)
        assert result.weather_normalized_eui == pytest.approx(result.site_eui, abs=0.1)

    def test_hdd_populated(self, philly_office):
        result = normalize_building(philly_office)
        assert result.hdd_65 > 0

    def test_cdd_populated(self, philly_office):
        result = normalize_building(philly_office)
        assert result.cdd_65 >= 0

    def test_weather_norm_with_actual_data(self, philly_office):
        """Colder-than-normal year should raise normalized EUI (more heating)."""
        from src.weather import get_climate_normals
        normals = get_climate_normals(philly_office.climate_zone)
        colder_year = {
            "actual_hdd": normals["hdd_65"] * 1.15,
            "actual_cdd": normals["cdd_65"],
        }
        base_result = normalize_building(philly_office)
        norm_result = normalize_building(philly_office, weather_data=colder_year)
        # Normalized EUI < site EUI when actual was colder than normal
        assert norm_result.weather_normalized_eui < base_result.site_eui

    # -----------------------------------------------------------------------
    # CBECS benchmarking
    # -----------------------------------------------------------------------

    def test_cbecs_median_office(self, philly_office):
        result = normalize_building(philly_office)
        assert result.cbecs_median_eui == pytest.approx(79.0)

    def test_eui_vs_median_positive(self, philly_office):
        result = normalize_building(philly_office)
        assert result.eui_vs_median_pct > 0.0

    def test_eui_vs_median_approx(self, philly_office):
        result = normalize_building(philly_office)
        assert result.eui_vs_median_pct == pytest.approx(7.1, abs=1.0)

    def test_cbecs_percentile_above_50(self, philly_office):
        """Building uses more than median, so should be above 50th percentile."""
        result = normalize_building(philly_office)
        assert result.cbecs_percentile > 50.0

    def test_energy_star_score_is_number_for_office(self, philly_office):
        result = normalize_building(philly_office)
        assert result.energy_star_score is not None
        assert 1 <= result.energy_star_score <= 99

    # -----------------------------------------------------------------------
    # GHG emissions
    # -----------------------------------------------------------------------

    def test_elec_co2_with_rfce_ef(self, philly_office):
        """RFCE ef = 0.322 tCO2e/MWh; 2,400 MWh × 0.322 = 772.8 t."""
        result = normalize_building(philly_office, electricity_ef=0.322)
        assert result.electricity_co2_tons == pytest.approx(772.8, rel=1e-3)

    def test_gas_co2(self, philly_office):
        result = normalize_building(philly_office)
        assert result.gas_co2_tons == pytest.approx(238.95, rel=1e-3)

    def test_total_co2(self, philly_office):
        result = normalize_building(philly_office, electricity_ef=0.322)
        assert result.total_co2_tons == pytest.approx(1011.75, abs=5.0)

    def test_carbon_intensity(self, philly_office):
        result = normalize_building(philly_office, electricity_ef=0.322)
        assert result.carbon_intensity == pytest.approx(6.75, abs=0.1)

    def test_auto_ef_from_state(self, philly_office):
        """When electricity_ef=None, should derive from eGRID (RFCE for PA)."""
        result_auto = normalize_building(philly_office, electricity_ef=None)
        result_manual = normalize_building(philly_office, electricity_ef=0.322)
        assert result_auto.electricity_co2_tons == pytest.approx(
            result_manual.electricity_co2_tons, rel=1e-3
        )

    # -----------------------------------------------------------------------
    # Energy cost
    # -----------------------------------------------------------------------

    def test_total_cost(self, philly_office):
        result = normalize_building(philly_office)
        assert result.total_energy_cost == pytest.approx(480_150.0, rel=1e-3)

    def test_cost_per_sf(self, philly_office):
        result = normalize_building(philly_office)
        assert result.cost_per_sf == pytest.approx(3.20, abs=0.01)

    # -----------------------------------------------------------------------
    # End-use breakdown
    # -----------------------------------------------------------------------

    def test_end_use_has_required_keys(self, philly_office):
        result = normalize_building(philly_office)
        expected_keys = {"heating", "cooling", "lighting", "plug_loads",
                         "water_heating", "other"}
        assert expected_keys == set(result.estimated_end_use_breakdown.keys())

    def test_end_use_sums_to_total_kbtu(self, philly_office):
        result = normalize_building(philly_office)
        breakdown_sum = sum(result.estimated_end_use_breakdown.values())
        assert breakdown_sum == pytest.approx(result.total_kbtu, rel=1e-6)

    def test_end_use_heating_dominant_for_office(self, philly_office):
        result = normalize_building(philly_office)
        b = result.estimated_end_use_breakdown
        assert b["heating"] > b["cooling"]


# ---------------------------------------------------------------------------
# Edge cases
# ---------------------------------------------------------------------------

class TestNormalizationEdgeCases:
    def test_gas_only_building(self):
        """Building with no electricity."""
        b = BuildingProfile(
            name="Gas Only", building_type=BuildingType.WAREHOUSE,
            climate_zone=ClimateZone.CZ_5A, state="Massachusetts",
            city="Boston", zip_code="02101",
            gross_area_sf=50_000,
            electricity_kwh=0,
            natural_gas_therms=100_000,
        )
        result = normalize_building(b, electricity_ef=0.268)
        assert result.electricity_co2_tons == pytest.approx(0.0)
        assert result.gas_co2_tons > 0
        assert result.site_eui > 0

    def test_elec_only_building(self):
        """Building with no gas."""
        b = BuildingProfile(
            name="Elec Only", building_type=BuildingType.DATA_CENTER,
            climate_zone=ClimateZone.CZ_4A, state="New Jersey",
            city="Newark", zip_code="07101",
            gross_area_sf=35_000,
            electricity_kwh=8_500_000,
            natural_gas_therms=0,
        )
        result = normalize_building(b, electricity_ef=0.322)
        assert result.gas_co2_tons == pytest.approx(0.0)
        assert result.electricity_co2_tons > 0

    def test_no_energy_star_for_industrial(self):
        b = BuildingProfile(
            name="Factory", building_type=BuildingType.INDUSTRIAL,
            climate_zone=ClimateZone.CZ_4A, state="Pennsylvania",
            city="Philadelphia", zip_code="19124",
            gross_area_sf=300_000,
            electricity_kwh=5_500_000,
            natural_gas_therms=350_000,
        )
        result = normalize_building(b)
        assert result.energy_star_score is None

    def test_very_efficient_building_low_percentile(self):
        """Below-median EUI should yield < 50th percentile."""
        b = BuildingProfile(
            name="Efficient Office", building_type=BuildingType.OFFICE,
            climate_zone=ClimateZone.CZ_4A, state="Pennsylvania",
            city="Philadelphia", zip_code="19103",
            gross_area_sf=100_000,
            electricity_kwh=500_000,    # very low
            natural_gas_therms=5_000,
        )
        result = normalize_building(b)
        assert result.site_eui < 79.0
        assert result.cbecs_percentile < 50.0
        assert result.eui_vs_median_pct < 0.0

    def test_demand_charge_zero_when_no_peak(self):
        b = BuildingProfile(
            name="No Peak", building_type=BuildingType.OFFICE,
            climate_zone=ClimateZone.CZ_4A, state="Pennsylvania",
            city="Philadelphia", zip_code="19103",
            gross_area_sf=50_000,
            electricity_kwh=600_000,
            natural_gas_therms=10_000,
            demand_charge=0.0,
            peak_demand_kw=0.0,
        )
        result = normalize_building(b)
        expected = 600_000 * 0.12 + 10_000 * 1.20
        assert result.total_energy_cost == pytest.approx(expected, rel=1e-3)
