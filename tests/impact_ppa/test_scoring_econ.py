"""Unit tests for src/scoring/economic_development.py."""

import pytest
from src.impact_ppa.demo_fixtures import (
    BASE_ANNUAL_GEN_MWH, affluent_census, base_census, base_project,
    distressed_census,
)
from src.impact_ppa.models import DimensionScore, Technology, OfftakeStructure
from src.impact_ppa.scoring.economic_development import (
    _JEDI, _PROPERTY_TAX_PER_MW, _LEASED_TECHS, score_economic_development,
)


def _score(project=None, census=None, gen=None, years=15, rate=0.03):
    return score_economic_development(
        project or base_project(),
        census  or base_census(),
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
        assert _score().dimension == "Economic development"

    def test_score_in_range(self):
        assert 0 <= _score().score <= 100

    def test_all_sub_scores_present(self):
        expected = {"employment_impact", "wage_quality", "tax_revenue", "community_need"}
        assert expected <= set(_score().sub_scores.keys())

    def test_all_sub_scores_in_range(self):
        for k, v in _score().sub_scores.items():
            assert 0 <= v <= 100, f"sub_score '{k}' = {v} out of [0, 100]"

    def test_monetized_value_positive(self):
        assert _score().monetized_value > 0

    def test_key_metrics_present(self):
        km = _score().key_metrics
        for field in ("construction_jobs", "permanent_jobs",
                      "annual_property_tax", "annual_lease_payments"):
            assert field in km

    def test_data_quality_flag_is_high(self):
        assert _score().data_quality_flag == "high"


# ---------------------------------------------------------------------------
# JEDI job calculations
# ---------------------------------------------------------------------------

class TestJEDIJobs:
    def test_solar_utility_construction_jobs(self):
        p = base_project(capacity_mw=100.0, technology=Technology.SOLAR_UTILITY)
        s = score_economic_development(p, base_census(), BASE_ANNUAL_GEN_MWH)
        expected = round(100.0 * _JEDI[Technology.SOLAR_UTILITY]["construct"])
        assert s.key_metrics["construction_jobs"] == expected

    def test_solar_utility_permanent_jobs(self):
        p = base_project(capacity_mw=100.0, technology=Technology.SOLAR_UTILITY)
        s = score_economic_development(p, base_census(), BASE_ANNUAL_GEN_MWH)
        expected = round(100.0 * _JEDI[Technology.SOLAR_UTILITY]["om"])
        assert s.key_metrics["permanent_jobs"] == expected

    def test_offshore_wind_has_more_jobs_than_onshore(self):
        p_off = base_project(technology=Technology.OFFSHORE_WIND)
        p_on  = base_project(technology=Technology.ONSHORE_WIND)
        s_off = score_economic_development(p_off, base_census(), BASE_ANNUAL_GEN_MWH)
        s_on  = score_economic_development(p_on,  base_census(), BASE_ANNUAL_GEN_MWH)
        assert s_off.key_metrics["construction_jobs"] > s_on.key_metrics["construction_jobs"]

    def test_geothermal_has_most_construction_jobs(self):
        """Geothermal has highest JEDI construction multiplier (6.0)."""
        scores = {}
        for tech in Technology:
            p = base_project(technology=tech, capacity_mw=100.0)
            s = score_economic_development(p, base_census(), BASE_ANNUAL_GEN_MWH)
            scores[tech] = s.key_metrics["construction_jobs"]
        assert max(scores, key=scores.get) == Technology.GEOTHERMAL

    def test_jobs_scale_linearly_with_capacity(self):
        p_small = base_project(capacity_mw=50.0)
        p_large = base_project(capacity_mw=100.0)
        s_small = score_economic_development(p_small, base_census(), BASE_ANNUAL_GEN_MWH)
        s_large = score_economic_development(p_large, base_census(), BASE_ANNUAL_GEN_MWH)
        assert s_large.key_metrics["permanent_jobs"] == \
               pytest.approx(s_small.key_metrics["permanent_jobs"] * 2, abs=1)


# ---------------------------------------------------------------------------
# Fiscal flows
# ---------------------------------------------------------------------------

class TestFiscalFlows:
    def test_property_tax_correct_for_solar_utility(self):
        p = base_project(capacity_mw=100.0, technology=Technology.SOLAR_UTILITY)
        s = score_economic_development(p, base_census(), BASE_ANNUAL_GEN_MWH)
        expected = 100.0 * _PROPERTY_TAX_PER_MW[Technology.SOLAR_UTILITY]
        assert s.key_metrics["annual_property_tax"] == pytest.approx(expected)

    def test_land_lease_present_for_solar_utility(self):
        p = base_project(technology=Technology.SOLAR_UTILITY)
        s = score_economic_development(p, base_census(), BASE_ANNUAL_GEN_MWH)
        assert s.key_metrics["annual_lease_payments"] > 0

    def test_land_lease_present_for_onshore_wind(self):
        p = base_project(technology=Technology.ONSHORE_WIND)
        s = score_economic_development(p, base_census(), BASE_ANNUAL_GEN_MWH)
        assert s.key_metrics["annual_lease_payments"] > 0

    def test_no_land_lease_for_offshore_wind(self):
        p = base_project(technology=Technology.OFFSHORE_WIND)
        s = score_economic_development(p, base_census(), BASE_ANNUAL_GEN_MWH)
        assert s.key_metrics["annual_lease_payments"] == 0

    def test_no_land_lease_for_battery_storage(self):
        p = base_project(technology=Technology.BATTERY_STORAGE)
        s = score_economic_development(p, base_census(), BASE_ANNUAL_GEN_MWH)
        assert s.key_metrics["annual_lease_payments"] == 0

    def test_leased_techs_matches_expected_set(self):
        assert Technology.SOLAR_UTILITY  in _LEASED_TECHS
        assert Technology.ONSHORE_WIND   in _LEASED_TECHS
        assert Technology.OFFSHORE_WIND  not in _LEASED_TECHS

    def test_npv_greater_than_one_year_value(self):
        s = _score()
        assert s.monetized_npv > s.monetized_value


# ---------------------------------------------------------------------------
# Sub-score behaviour
# ---------------------------------------------------------------------------

class TestSubScores:
    def test_distressed_community_scores_higher_community_need(self):
        s_dist = _score(census=distressed_census())
        s_aff  = _score(census=affluent_census())
        assert (s_dist.sub_scores["community_need"]
                > s_aff.sub_scores["community_need"])

    def test_wage_quality_higher_when_wage_exceeds_median(self):
        # Use a census where median income equals the JEDI wage → ratio=1.0
        tech_wage = _JEDI[Technology.SOLAR_UTILITY]["avg_wage"]
        census_low  = base_census(median_household_income=tech_wage * 2)  # wage < median
        census_high = base_census(median_household_income=tech_wage // 2)  # wage > median
        s_low  = _score(census=census_low)
        s_high = _score(census=census_high)
        assert s_high.sub_scores["wage_quality"] > s_low.sub_scores["wage_quality"]

    def test_sub_scores_capped_at_100(self):
        extreme_census = distressed_census(
            unemployment_rate=50.0, poverty_rate=80.0,
            median_household_income=1.0, population=1,
        )
        p = base_project(capacity_mw=10_000.0)
        s = score_economic_development(p, extreme_census, BASE_ANNUAL_GEN_MWH)
        for k, v in s.sub_scores.items():
            assert v <= 100.0, f"sub_score '{k}' = {v} exceeds 100"

    def test_composite_is_weighted_correctly(self):
        s = _score()
        weights = {"employment_impact": 0.30, "wage_quality": 0.25,
                   "tax_revenue": 0.25, "community_need": 0.20}
        expected = sum(s.sub_scores[k] * weights[k] for k in weights)
        assert s.score == pytest.approx(expected, abs=0.05)

    def test_all_technologies_produce_valid_score(self):
        for tech in Technology:
            p = base_project(technology=tech)
            s = score_economic_development(p, base_census(), BASE_ANNUAL_GEN_MWH)
            assert 0 <= s.score <= 100, f"Score {s.score} out of range for {tech}"
