"""Unit tests for src/scoring/community_benefits.py."""

import pytest
from src.impact_ppa.demo_fixtures import (
    BASE_ANNUAL_GEN_MWH, affluent_census, base_census, base_ej,
    base_project, distressed_census, high_ej, low_ej,
)
from src.impact_ppa.models import DimensionScore
from src.impact_ppa.scoring.community_benefits import (
    _EJ_COMMUNITY_PERCENTILE, _IRA_UNEMPLOYMENT_THRESHOLD,
    score_community_benefits,
)


def _score(project=None, ej=None, census=None, years=15, rate=0.03):
    return score_community_benefits(
        project or base_project(),
        ej      or base_ej(),
        census  or base_census(),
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
        assert _score().dimension == "Community benefits"

    def test_score_in_range(self):
        assert 0 <= _score().score <= 100

    def test_all_sub_scores_present(self):
        expected = {"ej_index", "energy_affordability", "demographic_vulnerability",
                    "ira_eligibility", "clean_energy_access"}
        assert expected <= set(_score().sub_scores.keys())

    def test_all_sub_scores_in_range(self):
        for k, v in _score().sub_scores.items():
            assert 0 <= v <= 100, f"sub_score '{k}' = {v} out of [0, 100]"

    def test_key_metrics_present(self):
        km = _score().key_metrics
        for field in ("ej_index_percentile", "is_ej_community",
                      "is_energy_community_ira", "energy_burden_pct",
                      "pct_minority", "pct_low_income", "ira_bonus_value"):
            assert field in km


# ---------------------------------------------------------------------------
# EJ community flag
# ---------------------------------------------------------------------------

class TestEJCommunityFlag:
    def test_high_ej_index_sets_ej_community_true(self):
        s = _score(ej=high_ej())   # ej_index=85 ≥ 80
        assert s.key_metrics["is_ej_community"] is True

    def test_low_ej_index_sets_ej_community_false(self):
        s = _score(ej=low_ej())    # ej_index=20 < 80
        assert s.key_metrics["is_ej_community"] is False

    def test_boundary_exactly_at_threshold_is_ej_community(self):
        ej_boundary = base_ej(ej_index=_EJ_COMMUNITY_PERCENTILE)
        s = _score(ej=ej_boundary)
        assert s.key_metrics["is_ej_community"] is True

    def test_ej_community_raises_monetized_value(self):
        s_ej  = _score(ej=high_ej())
        s_std = _score(ej=low_ej())
        assert s_ej.monetized_value >= s_std.monetized_value


# ---------------------------------------------------------------------------
# IRA energy community flag
# ---------------------------------------------------------------------------

class TestIRAEnergyCommunityflag:
    def test_high_unemployment_triggers_ira_flag(self):
        c = base_census(unemployment_rate=_IRA_UNEMPLOYMENT_THRESHOLD + 1.0)
        s = _score(census=c)
        assert s.key_metrics["is_energy_community_ira"] is True

    def test_low_unemployment_no_ira_flag_when_other_criteria_not_met(self):
        c = base_census(unemployment_rate=2.0, poverty_rate=5.0)
        ej = base_ej(proximity_superfund=10.0)
        s = _score(census=c, ej=ej)
        assert s.key_metrics["is_energy_community_ira"] is False

    def test_high_poverty_triggers_ira_flag(self):
        c = base_census(poverty_rate=25.0)
        s = _score(census=c)
        assert s.key_metrics["is_energy_community_ira"] is True

    def test_high_superfund_proximity_triggers_ira_flag(self):
        ej = base_ej(proximity_superfund=85.0)
        s = _score(ej=ej)
        assert s.key_metrics["is_energy_community_ira"] is True

    def test_ira_eligibility_score_is_100_when_eligible(self):
        c = distressed_census()
        s = _score(census=c)
        assert s.sub_scores["ira_eligibility"] == pytest.approx(100.0)

    def test_ira_eligibility_score_is_20_when_not_eligible(self):
        c = base_census(unemployment_rate=2.0, poverty_rate=5.0)
        ej = base_ej(proximity_superfund=10.0)
        s = _score(census=c, ej=ej)
        assert s.sub_scores["ira_eligibility"] == pytest.approx(20.0)

    def test_ira_bonus_value_positive_for_eligible_project(self):
        s = _score(census=distressed_census())
        assert s.key_metrics["ira_bonus_value"] > 0

    def test_ira_bonus_value_zero_for_non_eligible(self):
        c = base_census(unemployment_rate=2.0, poverty_rate=5.0)
        ej = base_ej(proximity_superfund=10.0)
        s = _score(census=c, ej=ej)
        assert s.key_metrics["ira_bonus_value"] == 0


# ---------------------------------------------------------------------------
# Energy burden and clean energy access
# ---------------------------------------------------------------------------

class TestEnergyBurden:
    def test_low_income_community_has_higher_energy_burden(self):
        s_distressed = _score(census=distressed_census())
        s_affluent   = _score(census=affluent_census())
        assert (s_distressed.key_metrics["energy_burden_pct"]
                > s_affluent.key_metrics["energy_burden_pct"])

    def test_energy_affordability_sub_score_decreases_with_higher_income(self):
        s_d = _score(census=distressed_census())
        s_a = _score(census=affluent_census())
        assert (s_d.sub_scores["energy_affordability"]
                > s_a.sub_scores["energy_affordability"])

    def test_clean_energy_access_sub_score_decreases_with_income(self):
        s_d = _score(census=distressed_census())
        s_a = _score(census=affluent_census())
        assert (s_d.sub_scores["clean_energy_access"]
                > s_a.sub_scores["clean_energy_access"])


# ---------------------------------------------------------------------------
# Demographic vulnerability
# ---------------------------------------------------------------------------

class TestDemographicVulnerability:
    def test_high_minority_pct_raises_vulnerability(self):
        s_high = _score(ej=base_ej(pct_minority=0.80, pct_low_income=0.50,
                                    pct_linguistically_isolated=0.20))
        s_low  = _score(ej=base_ej(pct_minority=0.05, pct_low_income=0.05,
                                    pct_linguistically_isolated=0.01))
        assert (s_high.sub_scores["demographic_vulnerability"]
                > s_low.sub_scores["demographic_vulnerability"])


# ---------------------------------------------------------------------------
# Sub-score caps and composite correctness
# ---------------------------------------------------------------------------

class TestComposite:
    def test_sub_scores_capped_at_100(self):
        extreme_ej     = high_ej(ej_index=150.0, pct_minority=1.0,
                                  pct_low_income=1.0, pct_linguistically_isolated=1.0)
        extreme_census = distressed_census(
            median_household_income=1.0, unemployment_rate=99.0, poverty_rate=99.0,
        )
        s = _score(ej=extreme_ej, census=extreme_census)
        for k, v in s.sub_scores.items():
            assert v <= 100.0, f"sub_score '{k}' = {v} exceeds 100"

    def test_composite_is_weighted_correctly(self):
        s = _score()
        weights = {"ej_index": 0.30, "energy_affordability": 0.20,
                   "demographic_vulnerability": 0.25, "ira_eligibility": 0.15,
                   "clean_energy_access": 0.10}
        expected = sum(s.sub_scores[k] * weights[k] for k in weights)
        assert s.score == pytest.approx(expected, abs=0.05)

    def test_high_ej_community_scores_higher_overall(self):
        s_high = score_community_benefits(
            base_project(), high_ej(), distressed_census()
        )
        s_low  = score_community_benefits(
            base_project(), low_ej(), affluent_census()
        )
        assert s_high.score > s_low.score

    def test_npv_positive_for_ej_community(self):
        s = _score(ej=high_ej(), census=distressed_census())
        assert s.monetized_npv > 0
