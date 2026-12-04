"""Unit tests for src/scoring/grid_reliability.py."""

import pytest
from src.impact_ppa.demo_fixtures import (
    BASE_ANNUAL_GEN_MWH, base_project, california_grid, midwest_grid, texas_grid,
)
from src.impact_ppa.models import DimensionScore, Technology
from src.impact_ppa.scoring.grid_reliability import (
    _CAPACITY_CREDIT, _DISTRIBUTED_TECHS, score_grid_reliability,
)


def _score(project=None, grid=None, gen=None, years=15, rate=0.03):
    return score_grid_reliability(
        project or base_project(),
        grid    or texas_grid(),
        gen     or BASE_ANNUAL_GEN_MWH,
        contract_years=years,
        discount_rate=rate,
    )


# ---------------------------------------------------------------------------
# Return type and structure
# ---------------------------------------------------------------------------

class TestReturnStructure:
    def test_returns_dimension_score(self):
        assert isinstance(_score(), DimensionScore)

    def test_dimension_label(self):
        assert _score().dimension == "Grid & reliability"

    def test_score_in_range(self):
        assert 0 <= _score().score <= 100

    def test_all_sub_scores_present(self):
        expected = {"capacity_value", "carbon_displacement",
                    "fossil_displacement", "td_resilience"}
        assert expected <= set(_score().sub_scores.keys())

    def test_all_sub_scores_in_range(self):
        for k, v in _score().sub_scores.items():
            assert 0 <= v <= 100, f"sub_score '{k}' = {v} out of [0, 100]"

    def test_key_metrics_present(self):
        km = _score().key_metrics
        for field in ("firm_capacity_mw", "capacity_credit_pct",
                      "annual_capacity_value", "fossil_pct"):
            assert field in km

    def test_data_quality_flag_is_high(self):
        assert _score().data_quality_flag == "high"


# ---------------------------------------------------------------------------
# Capacity credit
# ---------------------------------------------------------------------------

class TestCapacityCredit:
    def test_battery_storage_has_highest_capacity_credit(self):
        best = max(_CAPACITY_CREDIT, key=_CAPACITY_CREDIT.get)
        assert best == Technology.BATTERY_STORAGE

    def test_onshore_wind_has_lowest_capacity_credit(self):
        worst = min(_CAPACITY_CREDIT, key=_CAPACITY_CREDIT.get)
        assert worst == Technology.ONSHORE_WIND

    def test_all_technologies_have_capacity_credit(self):
        for tech in Technology:
            assert tech in _CAPACITY_CREDIT

    def test_firm_capacity_correct_for_solar_utility(self):
        p = base_project(capacity_mw=100.0, technology=Technology.SOLAR_UTILITY)
        s = score_grid_reliability(p, texas_grid(), BASE_ANNUAL_GEN_MWH)
        expected = 100.0 * _CAPACITY_CREDIT[Technology.SOLAR_UTILITY]
        assert s.key_metrics["firm_capacity_mw"] == pytest.approx(expected)

    def test_capacity_value_scales_with_project_size(self):
        p_small = base_project(capacity_mw=50.0)
        p_large = base_project(capacity_mw=150.0)
        s_small = score_grid_reliability(p_small, texas_grid(), BASE_ANNUAL_GEN_MWH)
        s_large = score_grid_reliability(p_large, texas_grid(), BASE_ANNUAL_GEN_MWH)
        assert (s_large.key_metrics["annual_capacity_value"]
                > s_small.key_metrics["annual_capacity_value"])

    def test_battery_storage_has_highest_capacity_value_sub_score(self):
        scores = {}
        for tech in Technology:
            p = base_project(technology=tech)
            s = score_grid_reliability(p, texas_grid(), BASE_ANNUAL_GEN_MWH)
            scores[tech] = s.sub_scores["capacity_value"]
        assert max(scores, key=scores.get) == Technology.BATTERY_STORAGE


# ---------------------------------------------------------------------------
# T&D loss avoidance
# ---------------------------------------------------------------------------

class TestTDLossAvoidance:
    def test_distributed_resources_have_td_value(self):
        for tech in _DISTRIBUTED_TECHS:
            p = base_project(technology=tech)
            s = score_grid_reliability(p, texas_grid(), BASE_ANNUAL_GEN_MWH)
            assert s.key_metrics["td_loss_avoidance"] > 0, \
                f"Expected T&D value for {tech}"

    def test_td_value_units_mwh_times_dollars_per_kwh_times_1000(self):
        """gen (MWh) × loss (fraction) × retail ($/kWh) × 1000 kWh/MWh = $/yr."""
        g = texas_grid()
        p = base_project(technology=Technology.SOLAR_DISTRIBUTED)
        s = score_grid_reliability(p, g, 100_000)
        expected = 100_000 * g.grid_loss_factor * g.avg_retail_rate * 1000
        assert s.key_metrics["td_loss_avoidance"] == round(expected)

    def test_utility_solar_has_zero_td_value(self):
        p = base_project(technology=Technology.SOLAR_UTILITY)
        s = score_grid_reliability(p, texas_grid(), BASE_ANNUAL_GEN_MWH)
        assert s.key_metrics["td_loss_avoidance"] == 0.0

    def test_distributed_techs_get_high_td_resilience_score(self):
        for tech in _DISTRIBUTED_TECHS:
            p = base_project(technology=tech)
            s = score_grid_reliability(p, texas_grid(), BASE_ANNUAL_GEN_MWH)
            assert s.sub_scores["td_resilience"] == pytest.approx(80.0), \
                f"Expected td_resilience=80 for {tech}"

    def test_non_distributed_techs_get_low_td_resilience_score(self):
        non_distributed = set(Technology) - _DISTRIBUTED_TECHS
        for tech in non_distributed:
            p = base_project(technology=tech)
            s = score_grid_reliability(p, texas_grid(), BASE_ANNUAL_GEN_MWH)
            assert s.sub_scores["td_resilience"] == pytest.approx(30.0), \
                f"Expected td_resilience=30 for {tech}"


# ---------------------------------------------------------------------------
# Grid carbon displacement
# ---------------------------------------------------------------------------

class TestCarbonDisplacement:
    def test_dirty_grid_gives_higher_carbon_displacement_score(self):
        s_mw = _score(grid=midwest_grid())    # EF=0.548
        s_ca = _score(grid=california_grid()) # EF=0.225
        assert (s_mw.sub_scores["carbon_displacement"]
                > s_ca.sub_scores["carbon_displacement"])

    def test_carbon_displacement_capped_at_100(self):
        very_dirty = texas_grid(grid_emission_factor=1.0)  # 1.0 × 200 = 200 → cap 100
        s = _score(grid=very_dirty)
        assert s.sub_scores["carbon_displacement"] == pytest.approx(100.0)

    def test_decarb_value_units_mwh_times_ef_times_scc(self):
        """gen (MWh) × EF (tCO2/MWh) × SCC ($/tCO2) = $/yr — no ÷1000."""
        g = texas_grid()
        s = _score(grid=g, gen=100_000)
        assert s.key_metrics["decarb_value_yr"] == round(100_000 * g.grid_emission_factor * 51.0)

    def test_decarb_npv_is_annuity_of_annual_value(self):
        g = texas_grid()
        s = _score(grid=g, gen=100_000, years=15, rate=0.03)
        annual = 100_000 * g.grid_emission_factor * 51.0
        af = sum(1 / 1.03 ** y for y in range(1, 16))
        assert s.key_metrics["decarb_npv"] == pytest.approx(annual * af, abs=0.01)

    def test_decarb_value_proportional_to_generation(self):
        s_half = _score(gen=BASE_ANNUAL_GEN_MWH / 2)
        s_full = _score(gen=BASE_ANNUAL_GEN_MWH)
        assert s_full.key_metrics["decarb_value_yr"] == pytest.approx(
            s_half.key_metrics["decarb_value_yr"] * 2
        )


# ---------------------------------------------------------------------------
# Fossil displacement
# ---------------------------------------------------------------------------

class TestFossilDisplacement:
    def test_high_fossil_pct_gives_higher_sub_score(self):
        high_fossil = texas_grid(coal_pct=50.0, gas_pct=40.0)
        low_fossil  = texas_grid(coal_pct=5.0,  gas_pct=10.0)
        s_high = _score(grid=high_fossil)
        s_low  = _score(grid=low_fossil)
        assert (s_high.sub_scores["fossil_displacement"]
                > s_low.sub_scores["fossil_displacement"])

    def test_fossil_pct_in_key_metrics(self):
        s = _score(grid=midwest_grid())
        expected = midwest_grid().coal_pct + midwest_grid().gas_pct
        assert s.key_metrics["fossil_pct"] == pytest.approx(expected, abs=0.1)


# ---------------------------------------------------------------------------
# NPV and composite
# ---------------------------------------------------------------------------

class TestNPVAndComposite:
    def test_npv_greater_with_longer_contract(self):
        s15 = _score(years=15)
        s20 = _score(years=20)
        assert s20.monetized_npv > s15.monetized_npv

    def test_composite_is_weighted_correctly(self):
        s = _score()
        weights = {"capacity_value": 0.30, "carbon_displacement": 0.30,
                   "fossil_displacement": 0.20, "td_resilience": 0.20}
        expected = sum(s.sub_scores[k] * weights[k] for k in weights)
        assert s.score == pytest.approx(expected, abs=0.05)

    def test_all_technologies_produce_valid_score(self):
        for tech in Technology:
            p = base_project(technology=tech)
            s = score_grid_reliability(p, texas_grid(), BASE_ANNUAL_GEN_MWH)
            assert 0 <= s.score <= 100, f"Score {s.score} out of range for {tech}"

    def test_sub_scores_never_exceed_100(self):
        p = base_project(technology=Technology.BATTERY_STORAGE, capacity_mw=10_000.0)
        extreme = midwest_grid(grid_emission_factor=5.0, coal_pct=100.0, gas_pct=100.0)
        s = score_grid_reliability(p, extreme, BASE_ANNUAL_GEN_MWH * 100)
        for k, v in s.sub_scores.items():
            assert v <= 100.0, f"sub_score '{k}' = {v} exceeds 100"
