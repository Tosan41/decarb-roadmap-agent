"""SBTi V2.0 (June 2026) target calculator, neutralization, and best-efforts framing."""

import pytest

from src.models import SBTiCategory
from src.roadmap_builder import (
    _gap_closure_strings,
    calculate_neutralization,
    calculate_sbti_targets,
    generate_gap_closure,
)


class TestTargetCalculator:
    def test_2025_baseline_to_2030_requires_21_pct(self):
        cmp = calculate_sbti_targets(2025, 2030)
        assert cmp["v2"]["total_required_pct"] == pytest.approx(21.0)

    def test_v1_fixed_at_42_pct_regardless_of_baseline(self):
        assert calculate_sbti_targets(2025, 2030)["v1"]["total_required_pct"] == 42.0
        assert calculate_sbti_targets(2020, 2035)["v1"]["total_required_pct"] == 42.0

    def test_v2_scales_with_years(self):
        assert calculate_sbti_targets(2024, 2034)["v2"]["total_required_pct"] == pytest.approx(42.0)

    def test_v2_capped_at_100(self):
        assert calculate_sbti_targets(2015, 2050)["v2"]["total_required_pct"] == 100.0

    def test_target_before_baseline_is_zero_not_negative(self):
        assert calculate_sbti_targets(2025, 2024)["v2"]["total_required_pct"] == 0.0

    def test_validity_dates(self):
        cmp = calculate_sbti_targets(2025, 2030)
        assert cmp["v1"]["valid_until"] == "January 31, 2028"
        assert cmp["v2"]["mandatory_from"] == "February 1, 2028"

    def test_v2_requires_separate_scopes(self):
        cmp = calculate_sbti_targets(2025, 2030)
        assert "Separate" in cmp["v2"]["scope_treatment"]
        assert "Combined" in cmp["v1"]["scope_treatment"]


class TestNeutralization:
    def test_category_b_has_no_requirement(self):
        assert calculate_neutralization(SBTiCategory.CATEGORY_B, 10_000, 2050) == {}

    def test_one_pct_by_2035(self):
        n = calculate_neutralization(SBTiCategory.CATEGORY_A, 10_000, 2050)
        assert n["target_2035_tons"] == pytest.approx(100.0)

    def test_linear_to_100_pct_at_net_zero(self):
        n = calculate_neutralization(SBTiCategory.CATEGORY_A, 10_000, 2050)
        # 2040 is 5/15 of the way from 1% (2035) to 100% (2050) → 34%
        assert n["target_2040_tons"] == pytest.approx(3_400.0)
        assert n["target_nz_tons"] == pytest.approx(10_000.0)

    def test_net_zero_by_2040_means_100_pct_in_2040(self):
        n = calculate_neutralization(SBTiCategory.CATEGORY_A, 10_000, 2040)
        assert n["target_2040_tons"] == pytest.approx(10_000.0)

    def test_recommends_removals_not_avoidance(self):
        n = calculate_neutralization(SBTiCategory.CATEGORY_A, 10_000, 2050)
        assert "removal" in n["method"].lower()
        assert "not avoidance" in n["method"].lower()


    def test_note_flags_scope12_fallback(self):
        n = calculate_neutralization(SBTiCategory.CATEGORY_A, 1_000, 2050, footprint_is_estimate=True)
        assert "Scope 1+2" in n["note"]
        assert "your Scope 1–3 footprint of" not in n["note"]


class TestBestEffortsFraming:
    def test_gap_strings_avoid_pass_fail_language(self):
        plan = generate_gap_closure(None, 200.0, 800.0, 15.0)
        lines = _gap_closure_strings(plan, 200.0, 800.0)
        text = " ".join(lines)
        assert "NOT MET" not in text.upper()
        assert "Scope 1 target gap" in text
        assert "Scope 2 target gap" in text

    def test_barriers_and_levers_documented(self):
        bl = generate_gap_closure(None, 200.0, 800.0, 15.0)["barriers_and_levers"]
        assert bl["levers_deployed"]
        assert bl["barriers"]
        assert bl["planned_actions"]
        assert "annual SBTi progress report" in bl["sbti_reporting_note"]
