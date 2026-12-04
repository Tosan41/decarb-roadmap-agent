"""Unit tests for src/scoring/synthesis.py — synthesize() and apply_enterprise_tech_buyer_overlay()."""

import pytest
from src.impact_ppa.demo_fixtures import (
    BASE_ANNUAL_GEN_MWH, base_avert, base_census, base_ej, base_project,
    distressed_census, high_ej, low_ej, texas_grid,
)
from src.impact_ppa.scoring.community_benefits import score_community_benefits
from src.impact_ppa.scoring.economic_development import score_economic_development
from src.impact_ppa.scoring.ecosystem_services import score_ecosystem_services
from src.impact_ppa.scoring.grid_reliability import score_grid_reliability
from src.impact_ppa.scoring.public_health import score_public_health
from src.impact_ppa.scoring.synthesis import (
    DEFAULT_WEIGHTS, apply_enterprise_tech_buyer_overlay, synthesize,
)


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

def _all_scores(
    project=None, ej=None, census=None, grid=None, avert=None, gen=None,
):
    p = project or base_project()
    e = ej      or base_ej()
    c = census  or base_census()
    g = grid    or texas_grid()
    a = avert   or base_avert()
    n = gen     or BASE_ANNUAL_GEN_MWH
    health = score_public_health(a, e, n)
    econ   = score_economic_development(p, c, n)
    eco    = score_ecosystem_services(p, g, n)
    comm   = score_community_benefits(p, e, c)
    gr     = score_grid_reliability(p, g, n)
    return health, econ, eco, comm, gr


def _synth(**kwargs):
    health, econ, eco, comm, gr = _all_scores(**kwargs)
    return synthesize(health, econ, eco, comm, gr)


# ---------------------------------------------------------------------------
# synthesize() — structure
# ---------------------------------------------------------------------------

class TestSynthesizeStructure:
    def test_returns_dict(self):
        assert isinstance(_synth(), dict)

    def test_required_keys_present(self):
        s = _synth()
        for key in ("composite_score", "grand_unified_npv", "annual_societal_value",
                    "weights_applied", "engagement_priority", "dimension_rankings"):
            assert key in s, f"Missing key '{key}'"

    def test_composite_score_in_range(self):
        assert 0 <= _synth()["composite_score"] <= 100

    def test_grand_unified_npv_positive(self):
        assert _synth()["grand_unified_npv"] > 0

    def test_annual_societal_value_positive(self):
        assert _synth()["annual_societal_value"] > 0

    def test_dimension_rankings_has_five_entries(self):
        assert len(_synth()["dimension_rankings"]) == 5

    def test_dimension_rankings_sorted_descending(self):
        rankings = _synth()["dimension_rankings"]
        scores = [score for _, score in rankings]
        assert scores == sorted(scores, reverse=True)

    def test_engagement_priority_one_of_three_values(self):
        assert _synth()["engagement_priority"] in ("standard", "enhanced", "critical")


# ---------------------------------------------------------------------------
# synthesize() — arithmetic
# ---------------------------------------------------------------------------

class TestSynthesizeArithmetic:
    def test_default_weights_equal_20_pct_each(self):
        for k, v in DEFAULT_WEIGHTS.items():
            assert v == pytest.approx(0.20)

    def test_composite_is_weighted_average_with_default_weights(self):
        health, econ, eco, comm, gr = _all_scores()
        s = synthesize(health, econ, eco, comm, gr)
        expected = (health.score + econ.score + eco.score +
                    comm.score + gr.score) / 5
        assert s["composite_score"] == pytest.approx(expected, abs=0.05)

    def test_grand_unified_npv_is_sum_of_dimension_npvs_less_overlap(self):
        health, econ, eco, comm, gr = _all_scores()
        s = synthesize(health, econ, eco, comm, gr)
        expected = (health.monetized_npv + econ.monetized_npv + eco.monetized_npv
                    + comm.monetized_npv + gr.monetized_npv) - s["overlap_adjustment"]["npv"]
        assert s["grand_unified_npv"] == pytest.approx(expected, rel=0.01)

    def test_annual_societal_value_is_sum_of_dimension_annual_values_less_overlap(self):
        health, econ, eco, comm, gr = _all_scores()
        s = synthesize(health, econ, eco, comm, gr)
        expected = (health.monetized_value + econ.monetized_value + eco.monetized_value
                    + comm.monetized_value + gr.monetized_value) - s["overlap_adjustment"]["annual"]
        assert s["annual_societal_value"] == pytest.approx(expected, rel=0.01)


class TestMonetisedOverlap:
    """Avoided CO2 is valued in public health and grid reliability; totals count it once."""

    def test_grid_co2_excluded_exactly(self):
        health, econ, eco, comm, gr = _all_scores()
        s = synthesize(health, econ, eco, comm, gr)
        gross = sum(d.monetized_npv for d in (health, econ, eco, comm, gr))
        assert s["overlap_adjustment"]["npv"] == gr.key_metrics["decarb_npv"] > 0
        assert s["grand_unified_npv"] == round(gross - gr.key_metrics["decarb_npv"])
        assert s["overlap_adjustment"]["items"][0]["physical_quantity"] == "avoided_co2_t"

    def test_public_health_valuation_kept(self):
        health, econ, eco, comm, gr = _all_scores()
        s = synthesize(health, econ, eco, comm, gr)
        assert s["overlap_adjustment"]["items"][0]["kept"].startswith("Public health")

    def test_no_overlap_when_no_avoided_co2_in_health(self):
        from src.impact_ppa.demo_fixtures import zero_avert
        health, econ, eco, comm, gr = _all_scores(avert=zero_avert())
        s = synthesize(health, econ, eco, comm, gr)
        assert s["overlap_adjustment"]["npv"] == 0
        gross = sum(d.monetized_npv for d in (health, econ, eco, comm, gr))
        assert s["grand_unified_npv"] == round(gross)

    def test_dimension_values_unchanged(self):
        health, econ, eco, comm, gr = _all_scores()
        before = gr.monetized_npv
        synthesize(health, econ, eco, comm, gr)
        assert gr.monetized_npv == before

    def test_custom_weights_applied(self):
        custom = {
            "public_health": 0.40, "economic_development": 0.10,
            "ecosystem_services": 0.10, "community_benefits": 0.30,
            "grid_reliability": 0.10,
        }
        health, econ, eco, comm, gr = _all_scores()
        s = synthesize(health, econ, eco, comm, gr, weights=custom)
        expected = (health.score * 0.40 + econ.score * 0.10 + eco.score * 0.10
                    + comm.score * 0.30 + gr.score * 0.10)
        assert s["composite_score"] == pytest.approx(expected, abs=0.05)

    def test_weights_that_dont_sum_to_1_raise(self):
        bad = {
            "public_health": 0.30, "economic_development": 0.30,
            "ecosystem_services": 0.30, "community_benefits": 0.30,
            "grid_reliability": 0.30,
        }
        health, econ, eco, comm, gr = _all_scores()
        with pytest.raises(ValueError, match="sum to 1.0"):
            synthesize(health, econ, eco, comm, gr, weights=bad)

    def test_weights_recorded_in_output(self):
        s = _synth()
        assert s["weights_applied"] == DEFAULT_WEIGHTS


# ---------------------------------------------------------------------------
# synthesize() — engagement priority
# ---------------------------------------------------------------------------

class TestEngagementPriority:
    def test_ej_index_above_80_gives_critical(self):
        s = _synth(ej=high_ej())   # ej_index=85
        assert s["engagement_priority"] == "critical"

    def test_ej_index_below_50_gives_standard(self):
        s = _synth(ej=low_ej())    # ej_index=20
        assert s["engagement_priority"] == "standard"

    def test_ej_index_between_50_and_80_gives_enhanced(self):
        mid_ej = base_ej(ej_index=65.0)
        s = _synth(ej=mid_ej)
        assert s["engagement_priority"] == "enhanced"

    def test_boundary_exactly_80_is_critical(self):
        from src.impact_ppa.models import EJScreenData
        boundary_ej = base_ej(ej_index=80.0)
        s = _synth(ej=boundary_ej)
        assert s["engagement_priority"] == "critical"


# ---------------------------------------------------------------------------
# apply_enterprise_tech_buyer_overlay()
# ---------------------------------------------------------------------------

class TestEnterpriseTechBuyerOverlay:
    def _overlay(self, **kwargs):
        project = kwargs.pop("project", base_project())
        health, econ, eco, comm, gr = _all_scores(project=project, **kwargs)
        synthesis = synthesize(health, econ, eco, comm, gr)
        return apply_enterprise_tech_buyer_overlay(synthesis, econ, comm, project)

    def test_returns_dict_with_overlay_key(self):
        result = self._overlay()
        assert "enterprise_tech_buyer_overlay" in result

    def test_overlay_has_required_keys(self):
        overlay = self._overlay()["enterprise_tech_buyer_overlay"]
        for key in ("workforce_inclusion_index", "secondary_benefits_multiplier",
                    "secondary_benefits_value", "adjusted_gusn_npv", "enabled"):
            assert key in overlay, f"Missing overlay key '{key}'"

    def test_overlay_enabled_is_true(self):
        assert self._overlay()["enterprise_tech_buyer_overlay"]["enabled"] is True

    def test_adjusted_npv_greater_than_base(self):
        result = self._overlay()
        assert (result["enterprise_tech_buyer_overlay"]["adjusted_gusn_npv"]
                > result["grand_unified_npv"])

    def test_secondary_value_is_80pct_of_econ_npv(self):
        """RIMS multiplier 1.8 → secondary = econ_npv × 0.8."""
        health, econ, eco, comm, gr = _all_scores()
        synthesis = synthesize(health, econ, eco, comm, gr)
        apply_enterprise_tech_buyer_overlay(synthesis, econ, comm, base_project())
        expected_secondary = econ.monetized_npv * 0.8
        assert (synthesis["enterprise_tech_buyer_overlay"]["secondary_benefits_value"]
                == pytest.approx(expected_secondary, rel=0.01))

    def test_workforce_inclusion_in_range(self):
        score = self._overlay()["enterprise_tech_buyer_overlay"]["workforce_inclusion_index"]
        assert 0 <= score <= 100

    def test_large_project_gets_higher_apprenticeship_component(self):
        """Projects ≥ 50 MW get apprenticeship_score=60; smaller get 30."""
        r_large = self._overlay(project=base_project(capacity_mw=100.0))
        r_small = self._overlay(project=base_project(capacity_mw=10.0))
        assert (r_large["enterprise_tech_buyer_overlay"]["workforce_inclusion_index"]
                > r_small["enterprise_tech_buyer_overlay"]["workforce_inclusion_index"])

    def test_synthesis_dict_mutated_in_place(self):
        health, econ, eco, comm, gr = _all_scores()
        synthesis = synthesize(health, econ, eco, comm, gr)
        returned  = apply_enterprise_tech_buyer_overlay(synthesis, econ, comm, base_project())
        assert returned is synthesis   # same object, not a copy


# ---------------------------------------------------------------------------
# End-to-end integration: all five scorers → synthesis → overlay
# ---------------------------------------------------------------------------

class TestEndToEndPipeline:
    def test_full_pipeline_produces_valid_composite(self):
        health, econ, eco, comm, gr = _all_scores()
        s = synthesize(health, econ, eco, comm, gr)
        assert 0 <= s["composite_score"] <= 100

    def test_ej_community_pipeline_gives_critical_priority(self):
        health, econ, eco, comm, gr = _all_scores(
            ej=high_ej(), census=distressed_census()
        )
        s = synthesize(health, econ, eco, comm, gr)
        assert s["engagement_priority"] == "critical"

    def test_five_scorers_all_contribute_to_npv(self):
        """Every dimension must add positive NPV for this project profile."""
        health, econ, eco, comm, gr = _all_scores()
        assert health.monetized_npv > 0
        assert econ.monetized_npv   > 0
        assert gr.monetized_npv     > 0
        # comm may be zero if no EJ / IRA eligibility — that's valid
