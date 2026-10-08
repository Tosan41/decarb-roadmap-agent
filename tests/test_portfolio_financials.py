"""
Phase 4 — comprehensive portfolio financial tests.

5-building portfolio mirroring examples/sample_portfolio.csv:
  1. HQ Office       — PA, CZ 4A, 150k sf, chiller, mixed lighting
  2. Data Center     — NJ, CZ 4A,  35k sf, chiller, LED lighting
  3. Warehouse NE    — MA, CZ 5A, 200k sf, RTU,     HID lighting
  4. Branch Office 1 — GA, CZ 2A,  25k sf, RTU,     fluorescent
  5. Manufacturing   — PA, CZ 4A, 300k sf, boiler,  HID lighting

Key assertions (spec §5, Prompt 4):
  - LED/controls ECMs: payback < 7 yr
  - High-bay LED on warehouse: payback < 3 yr → Phase 1
  - Simple controls ECM on office: payback < 3 yr → Phase 1
  - MAC < 0 for LED no-brainers
  - NPV > 0 for Phase 1 and Phase 2 ECMs over their useful life
  - Phase assignment matches payback thresholds exactly
  - Portfolio summary aggregates correctly
  - Year-by-year cash flow monotonically accumulates CO2 avoidance
"""

import pytest
from src.models import (
    BuildingProfile, BuildingType, ClimateZone, BudgetTier,
    FuelType, PortfolioInput, ECMRecord,
)
from src.normalization import normalize_building
from src.ecm_database import load_ecm_database, filter_ecms
from src.financial_engine import (
    calculate_ecm_financials,
    apply_ecms_to_portfolio,
    portfolio_financial_summary,
    project_cashflows,
)


# ---------------------------------------------------------------------------
# Portfolio fixture helpers
# ---------------------------------------------------------------------------

def _hq_office():
    return BuildingProfile(
        name="HQ Office",
        building_type=BuildingType.OFFICE,
        climate_zone=ClimateZone.CZ_4A,
        state="Pennsylvania", city="Philadelphia", zip_code="19103",
        gross_area_sf=150_000,
        electricity_kwh=2_400_000, natural_gas_therms=45_000,
        electricity_rate=0.12, gas_rate=1.15,
        demand_charge=18.0, peak_demand_kw=650.0,
        hvac_type="chiller", hvac_age_years=22, lighting_type="mixed",
        budget_tier=BudgetTier.AGGRESSIVE,
    )


def _data_center():
    return BuildingProfile(
        name="Data Center",
        building_type=BuildingType.DATA_CENTER,
        climate_zone=ClimateZone.CZ_4A,
        state="New Jersey", city="Parsippany", zip_code="08540",
        gross_area_sf=35_000,
        electricity_kwh=8_500_000, natural_gas_therms=5_000,
        electricity_rate=0.10, gas_rate=1.10,
        demand_charge=15.0, peak_demand_kw=2_200.0,
        hvac_type="chiller", hvac_age_years=14, lighting_type="LED",
        has_bms=True, budget_tier=BudgetTier.AGGRESSIVE,
    )


def _warehouse():
    return BuildingProfile(
        name="Warehouse NE",
        building_type=BuildingType.WAREHOUSE,
        climate_zone=ClimateZone.CZ_5A,
        state="Massachusetts", city="Woburn", zip_code="01801",
        gross_area_sf=200_000,
        electricity_kwh=800_000, natural_gas_therms=120_000,
        electricity_rate=0.22, gas_rate=1.40,
        demand_charge=12.0, peak_demand_kw=180.0,
        hvac_type="RTU", hvac_age_years=18, lighting_type="HID",
        budget_tier=BudgetTier.AGGRESSIVE,
    )


def _branch_office():
    return BuildingProfile(
        name="Branch Office 1",
        building_type=BuildingType.OFFICE,
        climate_zone=ClimateZone.CZ_2A,
        state="Georgia", city="Atlanta", zip_code="30303",
        gross_area_sf=25_000,
        electricity_kwh=450_000, natural_gas_therms=8_000,
        electricity_rate=0.11, gas_rate=1.05,
        demand_charge=10.0, peak_demand_kw=120.0,
        hvac_type="RTU", hvac_age_years=19, lighting_type="fluorescent",
        budget_tier=BudgetTier.AGGRESSIVE,
    )


def _manufacturing():
    return BuildingProfile(
        name="Manufacturing",
        building_type=BuildingType.INDUSTRIAL,
        climate_zone=ClimateZone.CZ_4A,
        state="Pennsylvania", city="Philadelphia", zip_code="19124",
        gross_area_sf=300_000,
        electricity_kwh=5_500_000, natural_gas_therms=350_000,
        electricity_rate=0.09, gas_rate=0.95,
        demand_charge=14.0, peak_demand_kw=1_500.0,
        hvac_type="boiler", hvac_age_years=30, lighting_type="HID",
        budget_tier=BudgetTier.AGGRESSIVE,
    )


BUILDINGS = [_hq_office, _data_center, _warehouse, _branch_office, _manufacturing]


@pytest.fixture(scope="module")
def ecm_db():
    return load_ecm_database()


@pytest.fixture(scope="module")
def portfolio_buildings():
    return [f() for f in BUILDINGS]


@pytest.fixture(scope="module")
def portfolio(portfolio_buildings):
    return PortfolioInput(
        client_name="Acme Portfolio",
        buildings=portfolio_buildings,
        target_reduction_pct=50.0,
        target_year=2035,
        base_year=2024,
        discount_rate=0.06,
        carbon_price=51.0,
    )


@pytest.fixture(scope="module")
def normalized_buildings(portfolio_buildings):
    return [normalize_building(b) for b in portfolio_buildings]


@pytest.fixture(scope="module")
def all_applied(portfolio, normalized_buildings, ecm_db):
    return apply_ecms_to_portfolio(portfolio, normalized_buildings, ecm_db)


# ---------------------------------------------------------------------------
# Helper: look up a specific ECM from the database by ID
# ---------------------------------------------------------------------------

def _get_ecm(ecm_db, ecm_id: str) -> ECMRecord:
    return next(e for e in ecm_db if e.ecm_id == ecm_id)


# ---------------------------------------------------------------------------
# Phase 4.1  LED retrofit — payback, MAC, NPV, phase
# ---------------------------------------------------------------------------

class TestLedRetrofitFinancials:
    """LTG-001 on non-LED office buildings."""

    def test_led_on_hq_office_payback_under_7yr(self, ecm_db, portfolio):
        b = _hq_office()
        n = normalize_building(b)
        ecm = _get_ecm(ecm_db, "LTG-001")
        result = calculate_ecm_financials(ecm, b, n, portfolio)
        assert result.simple_payback_years < 7.0, (
            f"LED payback on office should be < 7yr, got {result.simple_payback_years}"
        )

    def test_led_on_branch_office_payback_under_7yr(self, ecm_db, portfolio):
        b = _branch_office()
        n = normalize_building(b)
        ecm = _get_ecm(ecm_db, "LTG-001")
        result = calculate_ecm_financials(ecm, b, n, portfolio)
        assert result.simple_payback_years < 7.0

    def test_led_on_hq_office_mac_negative(self, ecm_db, portfolio):
        """LED on a grid-intensive region should always show MAC < 0."""
        b = _hq_office()
        n = normalize_building(b)
        ecm = _get_ecm(ecm_db, "LTG-001")
        result = calculate_ecm_financials(ecm, b, n, portfolio)
        assert result.mac < 0, f"LED MAC should be negative (no-brainer), got {result.mac}"

    def test_led_on_hq_office_npv_positive(self, ecm_db, portfolio):
        b = _hq_office()
        n = normalize_building(b)
        ecm = _get_ecm(ecm_db, "LTG-001")
        result = calculate_ecm_financials(ecm, b, n, portfolio)
        assert result.npv > 0, f"LED NPV should be positive, got {result.npv}"

    def test_led_on_hq_office_phase_1_or_2(self, ecm_db, portfolio):
        b = _hq_office()
        n = normalize_building(b)
        ecm = _get_ecm(ecm_db, "LTG-001")
        result = calculate_ecm_financials(ecm, b, n, portfolio)
        assert result.recommended_phase in (1, 2), (
            f"LED should be Phase 1 or 2, got {result.recommended_phase} "
            f"(payback={result.simple_payback_years}yr)"
        )

    def test_led_installed_cost_equals_area_times_unit_cost(self, ecm_db, portfolio):
        b = _hq_office()
        n = normalize_building(b)
        ecm = _get_ecm(ecm_db, "LTG-001")
        result = calculate_ecm_financials(ecm, b, n, portfolio)
        expected = b.gross_area_sf * ecm.cost_per_unit * ecm.regional_cost_factor
        assert result.installed_cost == pytest.approx(expected, rel=0.01)

    def test_led_rebate_reduces_net_cost(self, ecm_db, portfolio):
        b = _hq_office()
        n = normalize_building(b)
        ecm = _get_ecm(ecm_db, "LTG-001")
        result = calculate_ecm_financials(ecm, b, n, portfolio)
        rebate = ecm.typical_rebate_per_unit * b.gross_area_sf
        assert result.net_cost_after_incentives == pytest.approx(
            result.installed_cost - rebate, rel=0.01
        )

    def test_led_excluded_when_already_led(self, ecm_db, portfolio):
        """LTG-001 should not appear in filter for the Data Center (already LED)."""
        dc = _data_center()
        filtered_ids = {e.ecm_id for e in filter_ecms(dc, ecm_db)}
        assert "LTG-001" not in filtered_ids


class TestHighBayLed:
    """LTG-003 (high-bay) on the warehouse — should be Phase 1."""

    def test_high_bay_led_payback_under_3yr(self, ecm_db, portfolio):
        b = _warehouse()
        n = normalize_building(b)
        ecm = _get_ecm(ecm_db, "LTG-003")
        result = calculate_ecm_financials(ecm, b, n, portfolio)
        assert result.simple_payback_years < 3.0, (
            f"High-bay LED payback should be < 3yr, got {result.simple_payback_years:.2f}"
        )

    def test_high_bay_led_is_phase_1(self, ecm_db, portfolio):
        b = _warehouse()
        n = normalize_building(b)
        ecm = _get_ecm(ecm_db, "LTG-003")
        result = calculate_ecm_financials(ecm, b, n, portfolio)
        assert result.recommended_phase == 1

    def test_high_bay_led_mac_negative(self, ecm_db, portfolio):
        b = _warehouse()
        n = normalize_building(b)
        ecm = _get_ecm(ecm_db, "LTG-003")
        result = calculate_ecm_financials(ecm, b, n, portfolio)
        assert result.mac < 0

    def test_high_bay_led_npv_positive(self, ecm_db, portfolio):
        b = _warehouse()
        n = normalize_building(b)
        ecm = _get_ecm(ecm_db, "LTG-003")
        result = calculate_ecm_financials(ecm, b, n, portfolio)
        assert result.npv > 0


# ---------------------------------------------------------------------------
# Phase 4.2  Controls ECMs — quick wins
# ---------------------------------------------------------------------------

class TestControlsEcmFinancials:
    """CTL-004 (FDD, $0.35/sf) on HQ Office — should be Phase 1."""

    def test_fdd_payback_under_3yr(self, ecm_db, portfolio):
        b = _hq_office()
        n = normalize_building(b)
        ecm = _get_ecm(ecm_db, "CTL-004")
        result = calculate_ecm_financials(ecm, b, n, portfolio)
        assert result.simple_payback_years < 3.0, (
            f"FDD payback should be < 3yr, got {result.simple_payback_years:.2f}"
        )

    def test_fdd_is_phase_1(self, ecm_db, portfolio):
        b = _hq_office()
        n = normalize_building(b)
        ecm = _get_ecm(ecm_db, "CTL-004")
        result = calculate_ecm_financials(ecm, b, n, portfolio)
        assert result.recommended_phase == 1

    def test_fdd_mac_negative(self, ecm_db, portfolio):
        b = _hq_office()
        n = normalize_building(b)
        ecm = _get_ecm(ecm_db, "CTL-004")
        result = calculate_ecm_financials(ecm, b, n, portfolio)
        assert result.mac < 0

    def test_fdd_npv_positive(self, ecm_db, portfolio):
        b = _hq_office()
        n = normalize_building(b)
        ecm = _get_ecm(ecm_db, "CTL-004")
        result = calculate_ecm_financials(ecm, b, n, portfolio)
        assert result.npv > 0


# ---------------------------------------------------------------------------
# Phase 4.3  Phase assignment invariant
# ---------------------------------------------------------------------------

class TestPhaseAssignment:
    """Phase boundary: ≤3yr → 1,  3–7yr → 2,  >7yr → 3."""

    def test_phase_1_payback_at_most_3(self, all_applied):
        for e in all_applied:
            if e.recommended_phase == 1:
                assert e.simple_payback_years <= 3.0 or e.simple_payback_years == float("inf"), (
                    f"{e.ecm.ecm_id} phase=1 but payback={e.simple_payback_years}"
                )

    def test_phase_2_payback_between_3_and_7(self, all_applied):
        for e in all_applied:
            if e.recommended_phase == 2:
                assert 3.0 < e.simple_payback_years <= 7.0, (
                    f"{e.ecm.ecm_id} phase=2 but payback={e.simple_payback_years}"
                )

    def test_phase_3_payback_over_7(self, all_applied):
        # Phase boundary is > 7yr.  A displayed payback of exactly 7.0 can still be
        # phase 3 when the unrounded value is e.g. 7.004 (rounds to 7.0 after 1dp).
        for e in all_applied:
            if e.recommended_phase == 3:
                assert e.simple_payback_years >= 7.0, (
                    f"{e.ecm.ecm_id} phase=3 but payback={e.simple_payback_years}"
                )

    def test_all_three_phases_represented(self, all_applied):
        phases = {e.recommended_phase for e in all_applied}
        assert phases == {1, 2, 3}, f"Expected all 3 phases, got {phases}"

    def test_implementation_year_matches_phase(self, all_applied, portfolio):
        for e in all_applied:
            expected = portfolio.base_year + e.recommended_phase
            assert e.implementation_year == expected, (
                f"{e.ecm.ecm_id}: expected impl_year {expected}, got {e.implementation_year}"
            )


# ---------------------------------------------------------------------------
# Phase 4.4  IRA tax credit
# ---------------------------------------------------------------------------

class TestIraTaxCredit:
    def test_ira_ecm_net_cost_lower(self, ecm_db, portfolio):
        """Find an IRA-eligible ECM and verify the IRA credit is applied.

        Some IRA ECMs also have utility rebates, so we only assert that the
        IRA credit component is subtracted (net ≤ installed − IRA_credit).
        """
        ira_ecms = [e for e in ecm_db if e.ira_eligible and e.ira_credit_pct > 0]
        assert ira_ecms, "Expected at least one IRA-eligible ECM in database"

        b = _hq_office()
        n = normalize_building(b)
        ecm = ira_ecms[0]
        result = calculate_ecm_financials(ecm, b, n, portfolio)

        ira_credit = result.installed_cost * ecm.ira_credit_pct
        # Net cost must be at most installed − IRA_credit (may be lower if rebate also applies)
        max_allowed = result.installed_cost - ira_credit * 0.98  # 2% rounding tolerance
        assert result.net_cost_after_incentives <= max_allowed, (
            f"IRA credit not subtracted for {ecm.ecm_id}: "
            f"net={result.net_cost_after_incentives}, max_allowed={max_allowed:.0f}"
        )
        assert result.net_cost_after_incentives < result.installed_cost

    def test_non_ira_ecm_net_cost_equals_installed_minus_rebate(self, ecm_db, portfolio):
        b = _hq_office()
        n = normalize_building(b)
        ecm = _get_ecm(ecm_db, "LTG-001")  # not IRA eligible
        result = calculate_ecm_financials(ecm, b, n, portfolio)
        rebate = ecm.typical_rebate_per_unit * b.gross_area_sf
        assert result.net_cost_after_incentives == pytest.approx(
            result.installed_cost - rebate, rel=0.01
        )


# ---------------------------------------------------------------------------
# Phase 4.5  Portfolio-level aggregation
# ---------------------------------------------------------------------------

class TestPortfolioAggregation:
    def test_apply_ecms_returns_nonempty(self, all_applied):
        assert len(all_applied) > 0

    def test_total_ecms_across_all_buildings(self, all_applied, portfolio_buildings, ecm_db):
        """Manual count should match apply_ecms_to_portfolio output."""
        manual_count = 0
        for b in portfolio_buildings:
            manual_count += len(filter_ecms(b, ecm_db, budget_tier=b.budget_tier))
        assert len(all_applied) == manual_count

    def test_summary_totals_match_sum_of_individuals(self, all_applied):
        summary = portfolio_financial_summary(all_applied)
        assert summary["total_installed_cost"] == pytest.approx(
            sum(e.installed_cost for e in all_applied), rel=0.01
        )
        assert summary["total_net_cost"] == pytest.approx(
            sum(e.net_cost_after_incentives for e in all_applied), rel=0.01
        )
        assert summary["total_annual_cost_savings"] == pytest.approx(
            sum(e.annual_cost_savings for e in all_applied), rel=0.01
        )

    def test_summary_co2_savings_match(self, all_applied):
        summary = portfolio_financial_summary(all_applied)
        assert summary["total_annual_co2_savings_tons"] == pytest.approx(
            sum(e.annual_co2_savings_tons for e in all_applied), rel=0.01
        )

    def test_summary_has_no_brainers(self, all_applied):
        summary = portfolio_financial_summary(all_applied)
        assert summary["no_brainer_count"] > 0, "Expected at least one MAC < 0 ECM"

    def test_summary_has_positive_npv_ecms(self, all_applied):
        summary = portfolio_financial_summary(all_applied)
        assert summary["positive_npv_count"] > 0

    def test_summary_phase_counts_sum_to_total(self, all_applied):
        summary = portfolio_financial_summary(all_applied)
        phase_total = sum(summary["phase_counts"].values())
        assert phase_total == summary["total_ecms"]

    def test_summary_phase_costs_sum_to_total_net_cost(self, all_applied):
        summary = portfolio_financial_summary(all_applied)
        cost_total = sum(summary["phase_net_costs"].values())
        assert cost_total == pytest.approx(summary["total_net_cost"], rel=0.01)

    def test_empty_portfolio_returns_zero_summary(self):
        summary = portfolio_financial_summary([])
        assert summary["total_ecms"] == 0
        assert summary["total_net_cost"] == 0
        assert summary["no_brainer_count"] == 0


# ---------------------------------------------------------------------------
# Phase 4.6  Year-by-year cash flow projection
# ---------------------------------------------------------------------------

class TestProjectCashflows:
    def test_returns_correct_years(self, all_applied, portfolio):
        flows = project_cashflows(all_applied, portfolio, horizon_years=10)
        expected_years = set(range(portfolio.base_year, portfolio.base_year + 11))
        assert set(flows.keys()) == expected_years

    def test_co2_avoided_monotonically_increases(self, all_applied, portfolio):
        flows = project_cashflows(all_applied, portfolio, horizon_years=10)
        years = sorted(flows.keys())
        co2 = [flows[y]["cumulative_co2_avoided_tons"] for y in years]
        for i in range(1, len(co2)):
            assert co2[i] >= co2[i - 1], "Cumulative CO2 avoided should never decrease"

    def test_cumulative_savings_eventually_positive(self, all_applied, portfolio):
        flows = project_cashflows(all_applied, portfolio, horizon_years=15)
        years = sorted(flows.keys())
        final_net = flows[years[-1]]["net_cash_position"]
        # With 15 years of savings from a large portfolio, net should be positive
        assert final_net > 0, (
            f"Net cash position after 15yr should be positive, got {final_net:,.0f}"
        )

    def test_investment_years_have_outflows(self, all_applied, portfolio):
        flows = project_cashflows(all_applied, portfolio, horizon_years=10)
        # Phase 1 ECMs land in base_year + 1
        impl_year = portfolio.base_year + 1
        if impl_year in flows:
            assert flows[impl_year]["investment_this_year"] > 0

    def test_cumulative_investment_monotonic(self, all_applied, portfolio):
        flows = project_cashflows(all_applied, portfolio, horizon_years=10)
        years = sorted(flows.keys())
        cum_inv = [flows[y]["cumulative_investment"] for y in years]
        for i in range(1, len(cum_inv)):
            assert cum_inv[i] >= cum_inv[i - 1]

    def test_required_keys_present(self, all_applied, portfolio):
        flows = project_cashflows(all_applied, portfolio, horizon_years=5)
        required = {
            "investment_this_year", "cumulative_investment",
            "annual_savings", "cumulative_savings",
            "net_cash_position",
            "annual_co2_savings_tons", "cumulative_co2_avoided_tons",
        }
        for row in flows.values():
            assert required <= set(row.keys())


# ---------------------------------------------------------------------------
# Phase 4.7  Building-type-specific ECM presence
# ---------------------------------------------------------------------------

class TestBuildingTypeEcmPresence:
    def test_data_center_has_aisle_containment(self, ecm_db):
        dc = _data_center()
        ids = {e.ecm_id for e in filter_ecms(dc, ecm_db)}
        assert "HVC-016" in ids, "Hot/cold aisle containment should apply to data center"

    def test_warehouse_has_high_bay_led(self, ecm_db):
        wh = _warehouse()
        ids = {e.ecm_id for e in filter_ecms(wh, ecm_db)}
        assert "LTG-003" in ids

    def test_manufacturing_has_compressed_air_ecms(self, ecm_db):
        mfg = _manufacturing()
        domains = {e.domain for e in filter_ecms(mfg, ecm_db)}
        assert "Compressed air" in domains

    def test_manufacturing_has_motor_ecms(self, ecm_db):
        mfg = _manufacturing()
        domains = {e.domain for e in filter_ecms(mfg, ecm_db)}
        assert "Motors & drives" in domains

    def test_branch_office_led_excluded_after_retrofit(self, ecm_db, portfolio):
        """After hypothetically setting lighting=LED, LTG-001 should drop out."""
        b = _branch_office()
        b.lighting_type = "LED"
        ids = {e.ecm_id for e in filter_ecms(b, ecm_db)}
        assert "LTG-001" not in ids


# ---------------------------------------------------------------------------
# Phase 4.8  Spot-check financial math on HQ Office
# ---------------------------------------------------------------------------

class TestSpotCheckFinancialMath:
    """Verify key financial formulas against hand-computed values."""

    def test_led_installed_cost_hq(self, ecm_db, portfolio):
        b = _hq_office()
        n = normalize_building(b)
        ecm = _get_ecm(ecm_db, "LTG-001")
        result = calculate_ecm_financials(ecm, b, n, portfolio)
        # $2.75/sf × 150,000 sf = $412,500
        assert result.installed_cost == pytest.approx(412_500, rel=0.01)

    def test_led_net_cost_hq(self, ecm_db, portfolio):
        b = _hq_office()
        n = normalize_building(b)
        ecm = _get_ecm(ecm_db, "LTG-001")
        result = calculate_ecm_financials(ecm, b, n, portfolio)
        # $412,500 − ($0.50 × 150,000) = $337,500
        assert result.net_cost_after_incentives == pytest.approx(337_500, rel=0.01)

    def test_led_co2_savings_hq(self, ecm_db, portfolio):
        b = _hq_office()
        n = normalize_building(b)
        ecm = _get_ecm(ecm_db, "LTG-001")
        result = calculate_ecm_financials(ecm, b, n, portfolio)
        # Should save meaningful CO2 given RFCE grid (0.322 tCO2/MWh)
        assert result.annual_co2_savings_tons > 50

    def test_led_positive_irr_hq(self, ecm_db, portfolio):
        b = _hq_office()
        n = normalize_building(b)
        ecm = _get_ecm(ecm_db, "LTG-001")
        result = calculate_ecm_financials(ecm, b, n, portfolio)
        assert result.irr is not None
        assert result.irr > 0.10  # > 10% IRR expected

    def test_payback_consistent_with_phase(self, ecm_db, portfolio):
        b = _hq_office()
        n = normalize_building(b)
        ecm = _get_ecm(ecm_db, "LTG-001")
        result = calculate_ecm_financials(ecm, b, n, portfolio)
        phase = result.recommended_phase
        pb = result.simple_payback_years
        if phase == 1:
            assert pb <= 3.0
        elif phase == 2:
            assert 3.0 < pb <= 7.0
        else:
            assert pb > 7.0

    def test_all_ecms_have_positive_energy_savings(self, all_applied):
        for e in all_applied:
            assert e.annual_energy_savings_kbtu >= 0, (
                f"{e.ecm.ecm_id} on {e.building.name}: negative kBtu savings"
            )

    def test_all_ecms_have_non_negative_co2_savings(self, all_applied):
        for e in all_applied:
            assert e.annual_co2_savings_tons >= 0
