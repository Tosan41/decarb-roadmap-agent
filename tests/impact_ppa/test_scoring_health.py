"""Unit tests for src/scoring/public_health.py."""

import pytest
from src.impact_ppa.demo_fixtures import (
    BASE_ANNUAL_GEN_MWH, base_avert, base_ej, high_ej, low_ej, zero_avert,
)
from src.impact_ppa.models import DimensionScore
from src.impact_ppa.scoring.public_health import score_public_health


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

def _score(avert=None, ej=None, gen=None, years=15, rate=0.03):
    return score_public_health(
        avert  or base_avert(),
        ej     or base_ej(),
        gen    or BASE_ANNUAL_GEN_MWH,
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
        assert _score().dimension == "Public health"

    def test_score_in_range(self):
        s = _score()
        assert 0 <= s.score <= 100

    def test_all_sub_scores_present(self):
        expected = {"avoided_mortality", "pollution_burden", "vulnerable_pop",
                    "health_value_intensity"}
        assert expected <= set(_score().sub_scores.keys())

    def test_all_sub_scores_in_range(self):
        for k, v in _score().sub_scores.items():
            assert 0 <= v <= 100, f"sub_score '{k}' = {v} out of [0, 100]"

    def test_monetized_value_positive(self):
        assert _score().monetized_value > 0

    def test_monetized_npv_positive(self):
        assert _score().monetized_npv > 0

    def test_npv_greater_than_annual(self):
        s = _score()
        assert s.monetized_npv > s.monetized_value

    def test_key_metrics_present(self):
        km = _score().key_metrics
        for field in ("avoided_co2_tons_yr", "avoided_so2_lbs_yr",
                      "avoided_nox_lbs_yr", "avoided_pm25_lbs_yr",
                      "annual_health_value", "health_npv"):
            assert field in km, f"Missing key_metric '{field}'"

    def test_data_quality_flag_high_when_pm25_nonzero(self):
        assert _score(ej=base_ej(pm25=8.5)).data_quality_flag == "high"

    def test_data_quality_flag_estimated_when_pm25_zero(self):
        assert _score(ej=base_ej(pm25=0.0)).data_quality_flag == "estimated"


# ---------------------------------------------------------------------------
# Monetisation arithmetic
# ---------------------------------------------------------------------------

class TestMonetisation:
    def test_so2_benefit_component(self):
        avert = base_avert(avoided_so2_lbs=2000.0, avoided_nox_lbs=0,
                           avoided_pm25_lbs=0, avoided_co2_tons=0)
        s = score_public_health(avert, base_ej(), BASE_ANNUAL_GEN_MWH)
        # 2000 lb ÷ 2000 = 1 ton × $45,000 = $45,000
        assert s.key_metrics["so2_benefit"] == pytest.approx(45_000, rel=0.01)

    def test_nox_benefit_component(self):
        avert = base_avert(avoided_nox_lbs=2000.0, avoided_so2_lbs=0,
                           avoided_pm25_lbs=0, avoided_co2_tons=0)
        s = score_public_health(avert, base_ej(), BASE_ANNUAL_GEN_MWH)
        assert s.key_metrics["nox_benefit"] == pytest.approx(18_000, rel=0.01)

    def test_pm25_benefit_component(self):
        avert = base_avert(avoided_pm25_lbs=2000.0, avoided_so2_lbs=0,
                           avoided_nox_lbs=0, avoided_co2_tons=0)
        s = score_public_health(avert, base_ej(), BASE_ANNUAL_GEN_MWH)
        assert s.key_metrics["pm25_benefit"] == pytest.approx(750_000, rel=0.01)

    def test_co2_benefit_component(self):
        avert = base_avert(avoided_co2_tons=100.0, avoided_so2_lbs=0,
                           avoided_nox_lbs=0, avoided_pm25_lbs=0)
        s = score_public_health(avert, base_ej(), BASE_ANNUAL_GEN_MWH)
        assert s.key_metrics["co2_benefit"] == pytest.approx(5_100, rel=0.01)

    def test_annual_value_is_sum_of_components(self):
        s = _score()
        km = s.key_metrics
        total = km["so2_benefit"] + km["nox_benefit"] + km["pm25_benefit"] + km["co2_benefit"]
        assert s.monetized_value == pytest.approx(total, rel=0.01)

    def test_zero_emissions_gives_zero_value(self):
        s = score_public_health(zero_avert(), base_ej(), BASE_ANNUAL_GEN_MWH)
        assert s.monetized_value == 0.0

    def test_npv_discount_rate_effect(self):
        s_3pct  = _score(rate=0.03)
        s_10pct = _score(rate=0.10)
        assert s_3pct.monetized_npv > s_10pct.monetized_npv

    def test_npv_contract_term_effect(self):
        s_15 = _score(years=15)
        s_20 = _score(years=20)
        assert s_20.monetized_npv > s_15.monetized_npv


# ---------------------------------------------------------------------------
# Sub-score behaviour
# ---------------------------------------------------------------------------

class TestSubScores:
    def test_high_ej_community_has_higher_pollution_burden_score(self):
        s_high = score_public_health(base_avert(), high_ej(), BASE_ANNUAL_GEN_MWH)
        s_low  = score_public_health(base_avert(), low_ej(),  BASE_ANNUAL_GEN_MWH)
        assert s_high.sub_scores["pollution_burden"] > s_low.sub_scores["pollution_burden"]

    def test_vulnerable_pop_score_increases_with_demographics(self):
        ej_low_vuln  = base_ej(pct_under_5=0.02, pct_over_64=0.05, pct_low_income=0.05)
        ej_high_vuln = base_ej(pct_under_5=0.10, pct_over_64=0.20, pct_low_income=0.40)
        s_low  = score_public_health(base_avert(), ej_low_vuln,  BASE_ANNUAL_GEN_MWH)
        s_high = score_public_health(base_avert(), ej_high_vuln, BASE_ANNUAL_GEN_MWH)
        assert s_high.sub_scores["vulnerable_pop"] > s_low.sub_scores["vulnerable_pop"]

    def test_zero_avert_gives_zero_avoided_mortality(self):
        s = score_public_health(zero_avert(), base_ej(), BASE_ANNUAL_GEN_MWH)
        assert s.sub_scores["avoided_mortality"] == 0.0

    def test_sub_scores_capped_at_100(self):
        # Extreme values should not push any sub-score above 100
        extreme_ej = high_ej(pollution_burden=200.0, pct_under_5=1.0,
                             pct_over_64=1.0, pct_low_income=1.0)
        extreme_avert = base_avert(avoided_pm25_lbs=1e9)
        s = score_public_health(extreme_avert, extreme_ej, BASE_ANNUAL_GEN_MWH)
        for k, v in s.sub_scores.items():
            assert v <= 100.0, f"sub_score '{k}' = {v} exceeds 100"

    def test_composite_is_weighted_average_of_sub_scores(self):
        s = _score()
        weights = {"avoided_mortality": 0.35, "pollution_burden": 0.25,
                   "vulnerable_pop": 0.20, "health_value_intensity": 0.20}
        expected = sum(s.sub_scores[k] * weights[k] for k in weights)
        assert s.score == pytest.approx(expected, abs=0.05)


# ---------------------------------------------------------------------------
# Scaling behaviour
# ---------------------------------------------------------------------------

class TestScaling:
    def test_larger_avert_yields_higher_health_value(self):
        # monetized_value is derived from AVERT avoided-emission quantities,
        # not directly from annual_gen_mwh (gen only normalises a sub-score).
        # Scale AVERT data proportionally to simulate a larger project.
        a = base_avert()
        a_5x = base_avert(
            avoided_co2_tons=a.avoided_co2_tons * 5,
            avoided_nox_lbs=a.avoided_nox_lbs * 5,
            avoided_so2_lbs=a.avoided_so2_lbs * 5,
            avoided_pm25_lbs=a.avoided_pm25_lbs * 5,
        )
        s_small = score_public_health(a,    base_ej(), BASE_ANNUAL_GEN_MWH)
        s_large = score_public_health(a_5x, base_ej(), BASE_ANNUAL_GEN_MWH * 5)
        assert s_large.monetized_value > s_small.monetized_value

    def test_dirtier_avert_yields_higher_value(self):
        clean = base_avert(avoided_pm25_lbs=1000, avoided_so2_lbs=1000,
                           avoided_nox_lbs=1000, avoided_co2_tons=100)
        dirty = base_avert(avoided_pm25_lbs=10000, avoided_so2_lbs=10000,
                           avoided_nox_lbs=10000, avoided_co2_tons=1000)
        s_clean = score_public_health(clean, base_ej(), BASE_ANNUAL_GEN_MWH)
        s_dirty = score_public_health(dirty, base_ej(), BASE_ANNUAL_GEN_MWH)
        assert s_dirty.monetized_value > s_clean.monetized_value
