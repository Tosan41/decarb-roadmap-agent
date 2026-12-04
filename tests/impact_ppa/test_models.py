"""
Unit tests for src/models.py — Phase 1 of the build sequence.

Tests:
- ProjectProfile creation and field validation
- Capacity factor lookups
- Annual generation calculations
- Data class field integrity
"""

import pytest
from src.impact_ppa.models import (
    ProjectProfile,
    Technology,
    OfftakeStructure,
    CAPACITY_FACTORS,
    calc_annual_generation,
    DimensionScore,
    ImpactAnalysis,
    EJScreenData,
    CensusData,
    GridData,
    AVERTData,
)

HOURS_PER_YEAR = 8760


# ---------------------------------------------------------------------------
# ProjectProfile — happy-path creation
# ---------------------------------------------------------------------------

class TestProjectProfileCreation:
    def _solar_project(self, **overrides) -> ProjectProfile:
        defaults = dict(
            name="Test Solar",
            latitude=31.45,
            longitude=-100.45,
            state="Texas",
            county="Tom Green",
            capacity_mw=150.0,
            technology=Technology.SOLAR_UTILITY,
            offtake_structure=OfftakeStructure.VPPA,
        )
        defaults.update(overrides)
        return ProjectProfile(**defaults)

    def test_basic_creation(self):
        p = self._solar_project()
        assert p.name == "Test Solar"
        assert p.capacity_mw == 150.0
        assert p.technology == Technology.SOLAR_UTILITY
        assert p.offtake_structure == OfftakeStructure.VPPA
        assert p.contract_term_years == 15  # default
        assert p.cod_year == 2027            # default

    def test_optional_fields_default_none(self):
        p = self._solar_project()
        assert p.developer is None
        assert p.capacity_factor is None
        assert p.annual_generation_mwh is None

    def test_explicit_developer(self):
        p = self._solar_project(developer="NextEra Energy")
        assert p.developer == "NextEra Energy"

    def test_all_technologies_accepted(self):
        for tech in Technology:
            p = self._solar_project(technology=tech)
            assert p.technology == tech

    def test_all_offtake_structures_accepted(self):
        for offtake in OfftakeStructure:
            p = self._solar_project(offtake_structure=offtake)
            assert p.offtake_structure == offtake

    def test_custom_contract_term(self):
        p = self._solar_project(contract_term_years=20)
        assert p.contract_term_years == 20

    def test_custom_capacity_factor(self):
        p = self._solar_project(capacity_factor=0.30)
        assert p.capacity_factor == 0.30

    def test_explicit_annual_generation(self):
        p = self._solar_project(annual_generation_mwh=250000.0)
        assert p.annual_generation_mwh == 250000.0


# ---------------------------------------------------------------------------
# ProjectProfile — validation errors
# ---------------------------------------------------------------------------

class TestProjectProfileValidation:
    def _base(self, **overrides) -> dict:
        defaults = dict(
            name="Test",
            latitude=31.0,
            longitude=-100.0,
            state="Texas",
            county="Tom Green",
            capacity_mw=100.0,
            technology=Technology.SOLAR_UTILITY,
            offtake_structure=OfftakeStructure.VPPA,
        )
        defaults.update(overrides)
        return defaults

    def test_negative_capacity_raises(self):
        with pytest.raises(ValueError, match="capacity_mw"):
            ProjectProfile(**self._base(capacity_mw=-10.0))

    def test_zero_capacity_raises(self):
        with pytest.raises(ValueError, match="capacity_mw"):
            ProjectProfile(**self._base(capacity_mw=0.0))

    def test_latitude_too_high_raises(self):
        with pytest.raises(ValueError, match="latitude"):
            ProjectProfile(**self._base(latitude=91.0))

    def test_latitude_too_low_raises(self):
        with pytest.raises(ValueError, match="latitude"):
            ProjectProfile(**self._base(latitude=-91.0))

    def test_longitude_too_high_raises(self):
        with pytest.raises(ValueError, match="longitude"):
            ProjectProfile(**self._base(longitude=181.0))

    def test_longitude_too_low_raises(self):
        with pytest.raises(ValueError, match="longitude"):
            ProjectProfile(**self._base(longitude=-181.0))

    def test_zero_contract_term_raises(self):
        with pytest.raises(ValueError, match="contract_term_years"):
            ProjectProfile(**self._base(contract_term_years=0))

    def test_negative_contract_term_raises(self):
        with pytest.raises(ValueError, match="contract_term_years"):
            ProjectProfile(**self._base(contract_term_years=-5))

    def test_capacity_factor_above_1_raises(self):
        with pytest.raises(ValueError, match="capacity_factor"):
            ProjectProfile(**self._base(capacity_factor=1.1))

    def test_capacity_factor_negative_raises(self):
        with pytest.raises(ValueError, match="capacity_factor"):
            ProjectProfile(**self._base(capacity_factor=-0.1))

    def test_capacity_factor_of_zero_is_valid(self):
        # Battery storage legitimately has CF=0
        p = ProjectProfile(**self._base(
            technology=Technology.BATTERY_STORAGE,
            capacity_factor=0.0,
        ))
        assert p.capacity_factor == 0.0

    def test_capacity_factor_of_one_is_valid(self):
        p = ProjectProfile(**self._base(capacity_factor=1.0))
        assert p.capacity_factor == 1.0


# ---------------------------------------------------------------------------
# Capacity factors lookup table
# ---------------------------------------------------------------------------

class TestCapacityFactors:
    def test_all_technologies_have_entry(self):
        for tech in Technology:
            assert tech in CAPACITY_FACTORS, f"Missing capacity factor for {tech}"

    def test_battery_storage_is_zero(self):
        assert CAPACITY_FACTORS[Technology.BATTERY_STORAGE] == 0.0

    def test_geothermal_is_highest(self):
        cf_values = {t: v for t, v in CAPACITY_FACTORS.items()
                     if t != Technology.BATTERY_STORAGE}
        highest = max(cf_values, key=cf_values.get)
        assert highest == Technology.GEOTHERMAL

    def test_solar_distributed_less_than_utility(self):
        assert (
            CAPACITY_FACTORS[Technology.SOLAR_DISTRIBUTED]
            < CAPACITY_FACTORS[Technology.SOLAR_UTILITY]
        )

    def test_all_factors_between_0_and_1(self):
        for tech, cf in CAPACITY_FACTORS.items():
            assert 0.0 <= cf <= 1.0, f"Bad capacity factor {cf} for {tech}"


# ---------------------------------------------------------------------------
# Annual generation calculation
# ---------------------------------------------------------------------------

class TestCalcAnnualGeneration:
    def _project(self, technology=Technology.SOLAR_UTILITY, capacity_mw=100.0,
                 capacity_factor=None, annual_generation_mwh=None) -> ProjectProfile:
        return ProjectProfile(
            name="Test",
            latitude=31.0,
            longitude=-100.0,
            state="Texas",
            county="Tom Green",
            capacity_mw=capacity_mw,
            technology=technology,
            offtake_structure=OfftakeStructure.VPPA,
            capacity_factor=capacity_factor,
            annual_generation_mwh=annual_generation_mwh,
        )

    def test_uses_explicit_annual_generation_when_provided(self):
        p = self._project(annual_generation_mwh=999_999.0)
        assert calc_annual_generation(p) == 999_999.0

    def test_uses_custom_capacity_factor(self):
        p = self._project(capacity_mw=100.0, capacity_factor=0.30)
        expected = 100.0 * HOURS_PER_YEAR * 0.30
        assert calc_annual_generation(p) == pytest.approx(expected)

    def test_uses_default_capacity_factor_when_none(self):
        p = self._project(technology=Technology.SOLAR_UTILITY, capacity_mw=100.0)
        expected = 100.0 * HOURS_PER_YEAR * CAPACITY_FACTORS[Technology.SOLAR_UTILITY]
        assert calc_annual_generation(p) == pytest.approx(expected)

    def test_battery_storage_generates_zero(self):
        p = self._project(technology=Technology.BATTERY_STORAGE, capacity_mw=50.0)
        assert calc_annual_generation(p) == 0.0

    def test_geothermal_high_generation(self):
        p = self._project(technology=Technology.GEOTHERMAL, capacity_mw=10.0)
        gen = calc_annual_generation(p)
        assert gen == pytest.approx(10.0 * HOURS_PER_YEAR * 0.90)

    def test_scales_linearly_with_capacity(self):
        p1 = self._project(capacity_mw=100.0, capacity_factor=0.25)
        p2 = self._project(capacity_mw=200.0, capacity_factor=0.25)
        assert calc_annual_generation(p2) == pytest.approx(calc_annual_generation(p1) * 2)

    @pytest.mark.parametrize("tech", [t for t in Technology if t != Technology.BATTERY_STORAGE])
    def test_non_battery_generates_positive(self, tech):
        p = self._project(technology=tech, capacity_mw=50.0)
        assert calc_annual_generation(p) > 0


# ---------------------------------------------------------------------------
# Technology enum
# ---------------------------------------------------------------------------

class TestTechnologyEnum:
    def test_has_eight_technologies(self):
        assert len(Technology) == 8

    def test_values_are_strings(self):
        for tech in Technology:
            assert isinstance(tech.value, str)

    def test_solar_utility_value(self):
        assert Technology.SOLAR_UTILITY.value == "Solar PV (utility-scale)"


# ---------------------------------------------------------------------------
# OfftakeStructure enum
# ---------------------------------------------------------------------------

class TestOfftakeStructureEnum:
    def test_has_five_structures(self):
        assert len(OfftakeStructure) == 5

    def test_vppa_value(self):
        assert OfftakeStructure.VPPA.value == "Virtual PPA (VPPA)"


# ---------------------------------------------------------------------------
# Data class field integrity (smoke tests)
# ---------------------------------------------------------------------------

class TestDataClassFields:
    def _ejscreen(self) -> EJScreenData:
        return EJScreenData(
            pm25=8.5, ozone=42.0, diesel_pm=0.5, air_toxics_cancer=25.0,
            air_toxics_resp=1.2, wastewater=0.3, proximity_superfund=45.0,
            proximity_rmp=30.0, proximity_hazwaste=20.0, ej_index=75.0,
            pollution_burden=65.0, pct_minority=0.45, pct_low_income=0.30,
            pct_linguistically_isolated=0.05, pct_under_5=0.06, pct_over_64=0.14,
        )

    def _census(self) -> CensusData:
        return CensusData(
            median_household_income=55000.0, per_capita_income=28000.0,
            unemployment_rate=5.2, poverty_rate=14.0, population=4800,
            total_housing_units=2100, pct_renter_occupied=38.0,
            pct_no_vehicle=8.5, pct_no_health_insurance=12.0,
            county_name="Tom Green County, Texas", tract_id="48113010100",
        )

    def _grid(self) -> GridData:
        return GridData(
            egrid_subregion="ERCT", grid_emission_factor=0.388,
            nox_rate=0.42, so2_rate=0.28, grid_loss_factor=0.05,
            coal_pct=15.0, gas_pct=47.0, renewable_pct=28.0,
            avg_retail_rate=0.125, peak_demand_mw=80000.0,
        )

    def _avert(self) -> AVERTData:
        return AVERTData(
            avoided_co2_tons=75000.0, avoided_nox_lbs=95000.0,
            avoided_so2_lbs=60000.0, avoided_pm25_lbs=7000.0,
            marginal_emission_rate=0.45,
        )

    def test_ejscreen_data_created(self):
        ej = self._ejscreen()
        assert ej.pm25 == 8.5
        assert ej.ej_index == 75.0
        assert ej.pct_minority == 0.45

    def test_census_data_created(self):
        c = self._census()
        assert c.median_household_income == 55000.0
        assert c.tract_id == "48113010100"

    def test_grid_data_created(self):
        g = self._grid()
        assert g.egrid_subregion == "ERCT"
        assert g.grid_emission_factor == 0.388

    def test_avert_data_created(self):
        a = self._avert()
        assert a.avoided_co2_tons == 75000.0

    def test_dimension_score_created(self):
        ds = DimensionScore(
            dimension="Public health",
            score=72.5,
            sub_scores={"avoided_mortality": 80.0},
            monetized_value=1_500_000.0,
            monetized_npv=18_000_000.0,
            methodology_notes="EPA BenMAP",
            data_quality_flag="high",
            key_metrics={"avoided_co2_tons_yr": 75000},
        )
        assert ds.score == 72.5
        assert ds.data_quality_flag == "high"
