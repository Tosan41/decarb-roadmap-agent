"""Unit tests for src/scoring/ecosystem_services.py."""

import pytest
from src.impact_ppa.demo_fixtures import (
    BASE_ANNUAL_GEN_MWH, base_project, california_grid, midwest_grid, texas_grid,
)
from src.impact_ppa.models import DimensionScore, Technology
from src.impact_ppa.scoring.ecosystem_services import (
    _HABITAT_SCORES, _LAND_USE, score_ecosystem_services,
)


def _score(project=None, grid=None, gen=None, years=15, rate=0.03):
    return score_ecosystem_services(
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
        assert _score().dimension == "Ecosystem services"

    def test_score_in_range(self):
        assert 0 <= _score().score <= 100

    def test_all_sub_scores_present(self):
        expected = {"land_efficiency", "water_savings", "carbon_displacement", "habitat"}
        assert expected <= set(_score().sub_scores.keys())

    def test_all_sub_scores_in_range(self):
        for k, v in _score().sub_scores.items():
            assert 0 <= v <= 100, f"sub_score '{k}' = {v} out of [0, 100]"

    def test_data_quality_flag_is_medium(self):
        assert _score().data_quality_flag == "medium"

    def test_key_metrics_present(self):
        km = _score().key_metrics
        for field in ("total_acres", "avoided_water_gal_yr",
                      "lost_sequestration_tco2_yr", "net_ecosystem_value_yr"):
            assert field in km


# ---------------------------------------------------------------------------
# Land use
# ---------------------------------------------------------------------------

class TestLandUse:
    def test_rooftop_solar_has_zero_land(self):
        p = base_project(technology=Technology.SOLAR_DISTRIBUTED)
        s = score_ecosystem_services(p, texas_grid(), BASE_ANNUAL_GEN_MWH)
        assert s.key_metrics["total_acres"] == 0.0

    def test_offshore_wind_has_zero_land(self):
        p = base_project(technology=Technology.OFFSHORE_WIND)
        s = score_ecosystem_services(p, texas_grid(), BASE_ANNUAL_GEN_MWH)
        assert s.key_metrics["total_acres"] == 0.0

    def test_utility_solar_land_scales_with_capacity(self):
        p50  = base_project(capacity_mw=50.0)
        p100 = base_project(capacity_mw=100.0)
        s50  = score_ecosystem_services(p50,  texas_grid(), BASE_ANNUAL_GEN_MWH)
        s100 = score_ecosystem_services(p100, texas_grid(), BASE_ANNUAL_GEN_MWH)
        assert s100.key_metrics["total_acres"] == pytest.approx(
            s50.key_metrics["total_acres"] * 2
        )

    def test_onshore_wind_disturbed_acres_less_than_total(self):
        p = base_project(technology=Technology.ONSHORE_WIND, capacity_mw=100.0)
        s = score_ecosystem_services(p, texas_grid(), BASE_ANNUAL_GEN_MWH)
        assert s.key_metrics["disturbed_acres"] < s.key_metrics["total_acres"]

    def test_land_efficiency_decreases_with_higher_land_use(self):
        # Battery (0.5 acres/MW) vs utility solar (7.5 acres/MW)
        p_battery = base_project(technology=Technology.BATTERY_STORAGE)
        p_solar   = base_project(technology=Technology.SOLAR_UTILITY)
        s_battery = score_ecosystem_services(p_battery, texas_grid(), BASE_ANNUAL_GEN_MWH)
        s_solar   = score_ecosystem_services(p_solar,   texas_grid(), BASE_ANNUAL_GEN_MWH)
        assert (s_battery.sub_scores["land_efficiency"]
                > s_solar.sub_scores["land_efficiency"])

    def test_rooftop_solar_has_perfect_land_efficiency(self):
        p = base_project(technology=Technology.SOLAR_DISTRIBUTED)
        s = score_ecosystem_services(p, texas_grid(), BASE_ANNUAL_GEN_MWH)
        assert s.sub_scores["land_efficiency"] == pytest.approx(100.0)


# ---------------------------------------------------------------------------
# Water savings
# ---------------------------------------------------------------------------

class TestWaterSavings:
    def test_high_coal_grid_yields_more_water_savings(self):
        s_coal = _score(grid=midwest_grid())   # 42 % coal
        s_ca   = _score(grid=california_grid()) # 0.3 % coal
        assert (s_coal.key_metrics["avoided_water_gal_yr"]
                > s_ca.key_metrics["avoided_water_gal_yr"])

    def test_zero_coal_zero_gas_gives_zero_water_savings(self):
        clean_grid = texas_grid(coal_pct=0.0, gas_pct=0.0)
        s = _score(grid=clean_grid)
        assert s.key_metrics["avoided_water_gal_yr"] == 0.0

    def test_water_savings_proportional_to_generation(self):
        s_half = _score(gen=BASE_ANNUAL_GEN_MWH / 2)
        s_full = _score(gen=BASE_ANNUAL_GEN_MWH)
        assert s_full.key_metrics["avoided_water_gal_yr"] == pytest.approx(
            s_half.key_metrics["avoided_water_gal_yr"] * 2
        )


# ---------------------------------------------------------------------------
# Carbon displacement and habitat
# ---------------------------------------------------------------------------

class TestCarbonAndHabitat:
    def test_dirty_grid_gives_higher_carbon_displacement_score(self):
        s_midwest = _score(grid=midwest_grid())   # EF=0.548
        s_ca      = _score(grid=california_grid()) # EF=0.225
        assert (s_midwest.sub_scores["carbon_displacement"]
                > s_ca.sub_scores["carbon_displacement"])

    def test_emission_factor_above_threshold_caps_score_at_100(self):
        very_dirty = texas_grid(grid_emission_factor=1.0)  # 1.0 × 180 = 180 → capped at 100
        s = _score(grid=very_dirty)
        assert s.sub_scores["carbon_displacement"] == pytest.approx(100.0)

    def test_rooftop_solar_has_highest_habitat_score(self):
        best = max(_HABITAT_SCORES, key=_HABITAT_SCORES.get)
        assert best == Technology.SOLAR_DISTRIBUTED

    def test_biomass_has_lowest_habitat_score(self):
        worst = min(_HABITAT_SCORES, key=_HABITAT_SCORES.get)
        assert worst == Technology.BIOMASS

    def test_all_technologies_have_habitat_score(self):
        for tech in Technology:
            assert tech in _HABITAT_SCORES


# ---------------------------------------------------------------------------
# NPV and composite
# ---------------------------------------------------------------------------

class TestNPVAndComposite:
    def test_npv_greater_with_longer_term(self):
        s15 = _score(years=15)
        s20 = _score(years=20)
        assert s20.monetized_npv > s15.monetized_npv

    def test_npv_greater_with_lower_discount_rate(self):
        s_low  = _score(rate=0.03)
        s_high = _score(rate=0.10)
        assert s_low.monetized_npv > s_high.monetized_npv

    def test_composite_is_weighted_correctly(self):
        s = _score()
        weights = {"land_efficiency": 0.30, "water_savings": 0.30,
                   "carbon_displacement": 0.25, "habitat": 0.15}
        expected = sum(s.sub_scores[k] * weights[k] for k in weights)
        assert s.score == pytest.approx(expected, abs=0.05)

    def test_sub_scores_never_exceed_100(self):
        extreme = texas_grid(grid_emission_factor=5.0, coal_pct=100.0, gas_pct=100.0)
        p = base_project(capacity_mw=10_000.0)
        s = score_ecosystem_services(p, extreme, BASE_ANNUAL_GEN_MWH * 100)
        for k, v in s.sub_scores.items():
            assert v <= 100.0, f"sub_score '{k}' = {v} exceeds 100"
