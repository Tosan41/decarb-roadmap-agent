"""Unit tests for the financial engine (Phase 3)."""

import pytest
from src.models import (
    BuildingProfile, BuildingType, ClimateZone, BudgetTier, FuelType,
    PortfolioInput, ECMRecord, AppliedECM,
)
from src.normalization import normalize_building
from src.financial_engine import calculate_ecm_financials, recalculate_financials, _irr


# ---------------------------------------------------------------------------
# Shared fixtures
# ---------------------------------------------------------------------------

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


@pytest.fixture
def normalized_office(philly_office):
    return normalize_building(philly_office, electricity_ef=0.322)


@pytest.fixture
def portfolio():
    from src.models import BuildingProfile
    b = BuildingProfile(
        name="X", building_type=BuildingType.OFFICE,
        climate_zone=ClimateZone.CZ_4A, state="PA",
        city="Philly", zip_code="19103", gross_area_sf=150_000,
    )
    return PortfolioInput(
        client_name="Acme Corp",
        buildings=[b],
        target_reduction_pct=50.0,
        target_year=2035,
        base_year=2024,
        discount_rate=0.06,
    )


@pytest.fixture
def led_ecm():
    return ECMRecord(
        ecm_id="LTG-001",
        name="LED retrofit — interior general",
        description="Replace fluorescent fixtures with LED",
        domain="Lighting",
        sub_domain="Interior lighting",
        applicable_building_types=list(BuildingType),
        savings_pct_low=30, savings_pct_mid=40, savings_pct_high=50,
        savings_fuel=FuelType.ELECTRICITY,
        affected_end_use="Lighting",
        pct_of_end_use=1.0,
        cost_per_unit=2.75,
        cost_unit="sf",
        cost_tier="Low",
        useful_life_years=15,
        annual_maintenance_pct=0.005,
        common_utility_rebate=True,
        typical_rebate_per_unit=0.50,
        sequence_priority=15,
    )


@pytest.fixture
def chiller_ecm():
    return ECMRecord(
        ecm_id="HVC-001",
        name="High-efficiency chiller replacement",
        description="Replace aged chiller with high-COP unit",
        domain="HVAC",
        sub_domain="Chilled water",
        applicable_building_types=[BuildingType.OFFICE, BuildingType.HEALTHCARE],
        savings_pct_low=20, savings_pct_mid=28, savings_pct_high=35,
        savings_fuel=FuelType.ELECTRICITY,
        affected_end_use="HVAC",
        pct_of_end_use=0.60,
        cost_per_unit=350.0,
        cost_unit="ton",
        cost_tier="High",
        useful_life_years=20,
        annual_maintenance_pct=0.015,
        ira_eligible=True,
        ira_credit_pct=0.30,
        sequence_priority=55,
    )


@pytest.fixture
def gas_ecm():
    return ECMRecord(
        ecm_id="HVC-010",
        name="High-efficiency boiler replacement",
        description="Replace aged boiler with condensing unit",
        domain="HVAC",
        sub_domain="Heating",
        applicable_building_types=list(BuildingType),
        savings_pct_low=15, savings_pct_mid=22, savings_pct_high=30,
        savings_fuel=FuelType.NATURAL_GAS,
        affected_end_use="Heating",
        pct_of_end_use=1.0,
        cost_per_unit=8.0,
        cost_unit="MBH",
        cost_tier="High",
        useful_life_years=20,
        annual_maintenance_pct=0.02,
        sequence_priority=50,
    )


# ---------------------------------------------------------------------------
# _irr helper
# ---------------------------------------------------------------------------

class TestIrr:
    def test_positive_irr(self):
        # 100k cost, 20k/yr savings, 10 years → IRR ~15%
        irr = _irr(100_000, 20_000, 10)
        assert irr is not None
        assert 0.10 < irr < 0.25

    def test_zero_cost_returns_none(self):
        assert _irr(0, 10_000, 15) is None

    def test_zero_savings_returns_none(self):
        assert _irr(50_000, 0, 15) is None

    def test_high_savings_high_irr(self):
        # Very fast payback → high IRR
        irr = _irr(10_000, 10_000, 10)
        assert irr is not None
        assert irr > 0.5

    def test_no_payback_returns_none(self):
        # Tiny savings relative to cost
        irr = _irr(1_000_000, 1, 10)
        assert irr is None


# ---------------------------------------------------------------------------
# calculate_ecm_financials — LED ECM on Philly office
# ---------------------------------------------------------------------------

class TestCalculateEcmFinancials:
    def test_returns_applied_ecm(self, led_ecm, philly_office, normalized_office, portfolio):
        result = calculate_ecm_financials(led_ecm, philly_office, normalized_office, portfolio)
        assert isinstance(result, AppliedECM)

    def test_ecm_reference_preserved(self, led_ecm, philly_office, normalized_office, portfolio):
        result = calculate_ecm_financials(led_ecm, philly_office, normalized_office, portfolio)
        assert result.ecm is led_ecm
        assert result.building is philly_office

    def test_positive_energy_savings(self, led_ecm, philly_office, normalized_office, portfolio):
        result = calculate_ecm_financials(led_ecm, philly_office, normalized_office, portfolio)
        assert result.annual_energy_savings_kbtu > 0
        assert result.annual_energy_savings_pct > 0

    def test_positive_cost_savings(self, led_ecm, philly_office, normalized_office, portfolio):
        result = calculate_ecm_financials(led_ecm, philly_office, normalized_office, portfolio)
        assert result.annual_cost_savings > 0

    def test_positive_co2_savings(self, led_ecm, philly_office, normalized_office, portfolio):
        result = calculate_ecm_financials(led_ecm, philly_office, normalized_office, portfolio)
        assert result.annual_co2_savings_tons > 0

    def test_installed_cost_sf_unit(self, led_ecm, philly_office, normalized_office, portfolio):
        """LED at $2.75/sf on 150,000 sf = $412,500 before rebates."""
        result = calculate_ecm_financials(led_ecm, philly_office, normalized_office, portfolio)
        assert result.installed_cost == pytest.approx(412_500, rel=0.01)

    def test_rebate_reduces_net_cost(self, led_ecm, philly_office, normalized_office, portfolio):
        result = calculate_ecm_financials(led_ecm, philly_office, normalized_office, portfolio)
        assert result.net_cost_after_incentives < result.installed_cost

    def test_led_phase_1_or_2(self, led_ecm, philly_office, normalized_office, portfolio):
        result = calculate_ecm_financials(led_ecm, philly_office, normalized_office, portfolio)
        assert result.recommended_phase in (1, 2)

    def test_payback_reasonable(self, led_ecm, philly_office, normalized_office, portfolio):
        result = calculate_ecm_financials(led_ecm, philly_office, normalized_office, portfolio)
        assert 0 < result.simple_payback_years < 20

    def test_npv_type(self, led_ecm, philly_office, normalized_office, portfolio):
        result = calculate_ecm_financials(led_ecm, philly_office, normalized_office, portfolio)
        assert isinstance(result.npv, (int, float))

    def test_irr_none_or_float(self, led_ecm, philly_office, normalized_office, portfolio):
        result = calculate_ecm_financials(led_ecm, philly_office, normalized_office, portfolio)
        assert result.irr is None or isinstance(result.irr, float)

    def test_lcoe_positive(self, led_ecm, philly_office, normalized_office, portfolio):
        result = calculate_ecm_financials(led_ecm, philly_office, normalized_office, portfolio)
        assert result.lcoe > 0

    def test_implementation_year(self, led_ecm, philly_office, normalized_office, portfolio):
        result = calculate_ecm_financials(led_ecm, philly_office, normalized_office, portfolio)
        assert result.implementation_year >= portfolio.base_year


class TestGasEcmFinancials:
    def test_gas_savings_result(self, gas_ecm, philly_office, normalized_office, portfolio):
        result = calculate_ecm_financials(gas_ecm, philly_office, normalized_office, portfolio)
        assert result.annual_energy_savings_kbtu > 0
        assert result.annual_cost_savings > 0

    def test_gas_ecm_no_demand_savings(self, gas_ecm, philly_office, normalized_office, portfolio):
        """Gas ECM cost savings should not include demand charges."""
        result = calculate_ecm_financials(gas_ecm, philly_office, normalized_office, portfolio)
        expected_max = (
            philly_office.natural_gas_therms
            * (gas_ecm.savings_pct_mid / 100.0)
            * philly_office.gas_rate
        )
        # Should be in the same ballpark (affected fraction is 100% of heating end use)
        assert result.annual_cost_savings <= expected_max * 1.5


class TestIraIncentive:
    def test_ira_reduces_net_cost(self, chiller_ecm, philly_office, normalized_office, portfolio):
        result = calculate_ecm_financials(chiller_ecm, philly_office, normalized_office, portfolio)
        assert result.net_cost_after_incentives < result.installed_cost
        expected_incentive = result.installed_cost * chiller_ecm.ira_credit_pct
        actual_reduction = result.installed_cost - result.net_cost_after_incentives
        assert actual_reduction == pytest.approx(expected_incentive, rel=0.05)


class TestClimateAdjustment:
    def test_climate_factor_scales_savings(self, led_ecm, philly_office, normalized_office, portfolio):
        """An ECM with CZ_4A factor of 0.80 should produce 20% less savings."""
        from copy import deepcopy
        adjusted_ecm = deepcopy(led_ecm)
        adjusted_ecm.climate_adjustments["CZ_4A"] = 0.80

        base = calculate_ecm_financials(led_ecm, philly_office, normalized_office, portfolio)
        adj  = calculate_ecm_financials(adjusted_ecm, philly_office, normalized_office, portfolio)

        assert adj.annual_energy_savings_kbtu == pytest.approx(
            base.annual_energy_savings_kbtu * 0.80, rel=0.01
        )


class TestRecalculateFinancials:
    def test_recalc_scales_kbtu_and_co2(self, led_ecm, philly_office, normalized_office, portfolio):
        result = calculate_ecm_financials(led_ecm, philly_office, normalized_office, portfolio)
        original_kbtu = result.annual_energy_savings_kbtu
        original_co2  = result.annual_co2_savings_tons

        result.pre_interaction_savings_pct = result.annual_energy_savings_pct
        result.annual_energy_savings_pct *= 0.5  # simulate 50% diminishing
        recalculate_financials(result)

        assert result.annual_energy_savings_kbtu == pytest.approx(original_kbtu * 0.5, rel=0.02)
        assert result.annual_co2_savings_tons    == pytest.approx(original_co2  * 0.5, rel=0.02)

    def test_recalc_changes_payback(self, led_ecm, philly_office, normalized_office, portfolio):
        result = calculate_ecm_financials(led_ecm, philly_office, normalized_office, portfolio)
        original_payback = result.simple_payback_years

        result.pre_interaction_savings_pct = result.annual_energy_savings_pct
        result.annual_energy_savings_pct *= 0.5
        recalculate_financials(result)

        assert result.simple_payback_years > original_payback
