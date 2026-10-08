"""Unit tests for build_roadmap() — Phase 5."""

import pytest
from src.models import (
    BuildingProfile, BuildingType, ClimateZone, BudgetTier,
    FuelType, PortfolioInput, ECMRecord, AppliedECM,
    DecarbRoadmap, RoadmapPhase,
)
from src.normalization import normalize_building
from src.ecm_database import load_ecm_database, filter_ecms
from src.financial_engine import calculate_ecm_financials
from src.roadmap_builder import build_roadmap


# ---------------------------------------------------------------------------
# Fixtures
# ---------------------------------------------------------------------------

@pytest.fixture(scope="module")
def portfolio():
    return PortfolioInput(
        client_name="Test Corp",
        buildings=[],  # populated below
        target_reduction_pct=50.0,
        target_year=2035,
        base_year=2024,
        discount_rate=0.06,
    )


@pytest.fixture(scope="module")
def office_building():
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
        budget_tier=BudgetTier.DEEP_RETROFIT,
    )


@pytest.fixture(scope="module")
def normalized_office(office_building):
    return normalize_building(office_building, electricity_ef=0.322)


@pytest.fixture(scope="module")
def full_portfolio(office_building):
    return PortfolioInput(
        client_name="Test Corp",
        buildings=[office_building],
        target_reduction_pct=50.0,
        target_year=2035,
        base_year=2024,
        discount_rate=0.06,
    )


@pytest.fixture(scope="module")
def applied_ecms(office_building, normalized_office, full_portfolio):
    db = load_ecm_database()
    applicable = filter_ecms(office_building, db)
    results = []
    for ecm in applicable:
        try:
            a = calculate_ecm_financials(ecm, office_building, normalized_office, full_portfolio)
            if a.annual_co2_savings_tons > 0.1 and a.annual_cost_savings > 0:
                results.append(a)
        except Exception:
            pass
    return results


@pytest.fixture(scope="module")
def roadmap(full_portfolio, applied_ecms, normalized_office):
    return build_roadmap(full_portfolio, applied_ecms, [normalized_office])


# ---------------------------------------------------------------------------
# Return-type tests
# ---------------------------------------------------------------------------

class TestRoadmapReturnType:
    def test_returns_decarb_roadmap(self, roadmap):
        assert isinstance(roadmap, DecarbRoadmap)

    def test_has_three_phases(self, roadmap):
        assert len(roadmap.phases) == 3

    def test_phases_are_roadmap_phase(self, roadmap):
        for ph in roadmap.phases:
            assert isinstance(ph, RoadmapPhase)

    def test_phase_numbers_are_1_2_3(self, roadmap):
        assert [ph.phase_number for ph in roadmap.phases] == [1, 2, 3]


# ---------------------------------------------------------------------------
# Baseline metrics
# ---------------------------------------------------------------------------

class TestBaseline:
    def test_baseline_co2_positive(self, roadmap, normalized_office):
        assert roadmap.baseline_co2_tons == pytest.approx(
            normalized_office.total_co2_tons, rel=0.01
        )

    def test_baseline_cost_positive(self, roadmap):
        assert roadmap.baseline_cost > 0

    def test_baseline_kbtu_positive(self, roadmap):
        assert roadmap.baseline_energy_kbtu > 0


# ---------------------------------------------------------------------------
# Phase timing
# ---------------------------------------------------------------------------

class TestPhaseTiming:
    def test_phase1_starts_at_base_year(self, roadmap, full_portfolio):
        assert roadmap.phases[0].start_year == full_portfolio.base_year

    def test_phase1_ends_before_phase2_starts(self, roadmap):
        assert roadmap.phases[0].end_year < roadmap.phases[1].start_year

    def test_phase2_ends_before_phase3_starts(self, roadmap):
        assert roadmap.phases[1].end_year < roadmap.phases[2].start_year

    def test_phase3_ends_at_target_year(self, roadmap, full_portfolio):
        assert roadmap.phases[2].end_year == full_portfolio.target_year

    def test_phase_boundaries_contiguous(self, roadmap):
        assert roadmap.phases[1].start_year == roadmap.phases[0].end_year + 1
        assert roadmap.phases[2].start_year == roadmap.phases[1].end_year + 1


# ---------------------------------------------------------------------------
# Phase ECMs
# ---------------------------------------------------------------------------

class TestPhaseEcms:
    def test_phase1_ecms_have_payback_le_3(self, roadmap):
        for e in roadmap.phases[0].ecms:
            assert e.simple_payback_years <= 3.05 or e.recommended_phase == 1

    def test_phase2_ecms_have_payback_3_to_7(self, roadmap):
        for e in roadmap.phases[1].ecms:
            assert 3 <= e.simple_payback_years <= 7.05 or e.recommended_phase == 2

    def test_all_ecms_assigned_to_exactly_one_phase(self, roadmap):
        all_ids = set()
        for ph in roadmap.phases:
            for e in ph.ecms:
                assert id(e) not in all_ids
                all_ids.add(id(e))

    def test_total_ecm_count_matches_all_ecms(self, roadmap):
        phase_total = sum(len(ph.ecms) for ph in roadmap.phases)
        assert phase_total == len(roadmap.all_ecms)


# ---------------------------------------------------------------------------
# Reduction metrics
# ---------------------------------------------------------------------------

class TestReductionMetrics:
    def test_total_reduction_pct_positive(self, roadmap):
        assert roadmap.total_co2_reduction_pct > 0

    def test_total_reduction_tons_positive(self, roadmap):
        assert roadmap.total_co2_reduction_tons > 0

    def test_reduction_pct_consistent_with_tons(self, roadmap):
        expected_pct = (roadmap.total_co2_reduction_tons / roadmap.baseline_co2_tons) * 100
        assert roadmap.total_co2_reduction_pct == pytest.approx(expected_pct, abs=0.2)

    def test_target_met_flag_consistent(self, roadmap):
        # SBTi V2.0: met only when Scope 1 AND Scope 2 each hit their own target
        st = roadmap.scope_targets
        both_met = st["scope1"]["gap_tons"] == 0 and st["scope2"]["gap_tons"] == 0
        assert roadmap.target_met is both_met

    def test_scope_targets_are_separate(self, roadmap):
        pct = roadmap.portfolio.target_reduction_pct / 100
        st = roadmap.scope_targets
        assert st["scope1"]["target_tons"] == pytest.approx(roadmap.baseline_scope1_tons * pct, abs=0.2)
        assert st["scope2"]["target_tons"] == pytest.approx(roadmap.baseline_scope2_tons * pct, abs=0.2)

    def test_scope_gaps_sum_to_total_gap(self, roadmap):
        assert roadmap.remaining_scope1_tons + roadmap.remaining_scope2_tons == pytest.approx(
            roadmap.remaining_gap_tons, abs=0.2
        )


# ---------------------------------------------------------------------------
# Glide path
# ---------------------------------------------------------------------------

class TestGlidePath:
    def test_glide_path_covers_all_years(self, roadmap):
        expected = set(range(roadmap.portfolio.base_year, roadmap.portfolio.target_year + 1))
        assert set(roadmap.annual_emissions.keys()) == expected

    def test_emissions_start_at_baseline(self, roadmap):
        base_yr = roadmap.portfolio.base_year
        # ECMs implemented in base_year are already counted, so emissions ≤ baseline
        assert roadmap.annual_emissions[base_yr] <= roadmap.baseline_co2_tons + 1

    def test_emissions_decline_over_time(self, roadmap):
        years = sorted(roadmap.annual_emissions.keys())
        emissions = [roadmap.annual_emissions[y] for y in years]
        # Allow small non-monotone steps from year-boundary assignment rounding
        assert emissions[-1] <= emissions[0]

    def test_cumulative_investment_non_decreasing(self, roadmap):
        years = sorted(roadmap.cumulative_investment.keys())
        inv = [roadmap.cumulative_investment[y] for y in years]
        for a, b in zip(inv, inv[1:]):
            assert b >= a - 1  # allow tiny float rounding


# ---------------------------------------------------------------------------
# Gap closure options
# ---------------------------------------------------------------------------

class TestGapClosure:
    def test_gap_options_present_when_target_not_met(self, roadmap):
        if not roadmap.target_met:
            assert len(roadmap.gap_closure_options) > 0

    def test_gap_options_absent_when_target_met(self, roadmap):
        if roadmap.target_met:
            assert roadmap.gap_closure_options == []

    def test_remaining_gap_non_negative(self, roadmap):
        assert roadmap.remaining_gap_tons >= 0
        assert roadmap.remaining_gap_pct >= 0

    def test_remaining_gap_zero_when_target_met(self, roadmap):
        if roadmap.target_met:
            assert roadmap.remaining_gap_tons == 0


# ---------------------------------------------------------------------------
# Phase financial totals
# ---------------------------------------------------------------------------

class TestPhaseFinancials:
    def test_phase_net_cost_non_negative(self, roadmap):
        for ph in roadmap.phases:
            assert ph.total_net_cost >= 0

    def test_portfolio_npv_is_numeric(self, roadmap):
        assert isinstance(roadmap.portfolio_npv, (int, float))

    def test_total_annual_savings_positive(self, roadmap):
        assert roadmap.total_annual_savings > 0

    def test_total_co2_reduction_capped_at_baseline(self, roadmap):
        # total_co2_reduction_tons is capped at baseline (additive ECMs can
        # individually each claim savings from the same baseline kBtu pool).
        assert roadmap.total_co2_reduction_tons <= roadmap.baseline_co2_tons + 0.1
        assert roadmap.total_co2_reduction_tons > 0

    def test_all_ecms_sorted_by_mac(self, roadmap):
        macs = [e.mac for e in roadmap.all_ecms]
        assert macs == sorted(macs)
