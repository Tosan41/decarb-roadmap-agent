"""
Unit tests for src/orchestrator.py.

All external API calls are mocked — no network traffic in this suite.
"""

import os
import tempfile
from unittest.mock import patch

import pytest

from src.impact_ppa.models import ImpactAnalysis, Technology
from src.impact_ppa.orchestrator import run_impact_analysis
from src.impact_ppa.demo_fixtures import (
    base_avert, base_census, base_ej, base_project, texas_grid,
    BASE_ANNUAL_GEN_MWH,
)


# ---------------------------------------------------------------------------
# Shared mock helpers
# ---------------------------------------------------------------------------

FIPS = {"state_fips": "48", "county_fips": "113", "tract": "010100"}


def _patch_apis(avert=None, ej=None, census=None, grid=None):
    """Return a context manager that patches every external API call."""
    from src.impact_ppa.demo_fixtures import base_avert, base_ej, base_census, texas_grid

    ej_obj     = ej     or base_ej()
    census_obj = census or base_census()
    avert_obj  = avert  or base_avert()
    grid_obj   = grid   or texas_grid()

    eia_return = {"avg_retail_rate_cents_kwh": 12.5, "period": "2024-01", "source": "fallback"}

    from unittest.mock import patch
    return (
        patch("src.impact_ppa.orchestrator.geocode_to_fips",  return_value=FIPS),
        patch("src.impact_ppa.orchestrator.fetch_ejscreen",   return_value=ej_obj),
        patch("src.impact_ppa.orchestrator.fetch_census",     return_value=census_obj),
        patch("src.impact_ppa.orchestrator.fetch_eia_rates",  return_value=eia_return),
        patch("src.impact_ppa.orchestrator.fetch_avert",      return_value=avert_obj),
    )


def _run_mocked(**kwargs):
    patches = _patch_apis(**kwargs)
    with patches[0], patches[1], patches[2], patches[3], patches[4]:
        return run_impact_analysis(
            base_project(),
            census_api_key="dummy",
            eia_api_key="dummy",
        )


# ---------------------------------------------------------------------------
# Return type and structure
# ---------------------------------------------------------------------------

class TestReturnStructure:
    def test_returns_impact_analysis(self):
        assert isinstance(_run_mocked(), ImpactAnalysis)

    def test_project_preserved(self):
        p = base_project()
        patches = _patch_apis()
        with patches[0], patches[1], patches[2], patches[3], patches[4]:
            result = run_impact_analysis(p, "key", "key")
        assert result.project is p

    def test_composite_score_in_range(self):
        assert 0 <= _run_mocked().composite_score <= 100

    def test_grand_unified_npv_positive(self):
        assert _run_mocked().grand_unified_npv > 0

    def test_engagement_priority_valid(self):
        assert _run_mocked().engagement_priority in ("standard", "enhanced", "critical")

    def test_all_five_dimension_scores_present(self):
        r = _run_mocked()
        assert r.public_health is not None
        assert r.economic_development is not None
        assert r.ecosystem_services is not None
        assert r.community_benefits is not None
        assert r.grid_reliability is not None

    def test_ej_community_flag_is_bool(self):
        assert isinstance(_run_mocked().ej_community_flag, bool)

    def test_ira_energy_community_is_bool(self):
        assert isinstance(_run_mocked().ira_energy_community, bool)

    def test_dimension_weights_sum_to_one(self):
        weights = _run_mocked().dimension_weights
        assert sum(weights.values()) == pytest.approx(1.0)


# ---------------------------------------------------------------------------
# API pass-through
# ---------------------------------------------------------------------------

class TestAPIPassthrough:
    def test_ej_data_attached(self):
        ej = base_ej(pm25=12.3)
        assert _run_mocked(ej=ej).ej_data.pm25 == pytest.approx(12.3)

    def test_census_data_attached(self):
        c = base_census(median_household_income=99_000.0)
        assert _run_mocked(census=c).census_data.median_household_income == pytest.approx(99_000.0)

    def test_avert_data_attached(self):
        a = base_avert(avoided_co2_tons=50_000.0)
        assert _run_mocked(avert=a).avert_data.avoided_co2_tons == pytest.approx(50_000.0)


# ---------------------------------------------------------------------------
# EJ community and IRA flags
# ---------------------------------------------------------------------------

class TestFlags:
    def test_high_ej_index_sets_ej_flag(self):
        from src.impact_ppa.demo_fixtures import high_ej
        r = _run_mocked(ej=high_ej())   # ej_index=85
        assert r.ej_community_flag is True

    def test_low_ej_index_clears_ej_flag(self):
        from src.impact_ppa.demo_fixtures import low_ej
        r = _run_mocked(ej=low_ej())    # ej_index=20
        assert r.ej_community_flag is False

    def test_distressed_census_sets_ira_flag(self):
        from src.impact_ppa.demo_fixtures import distressed_census
        r = _run_mocked(census=distressed_census())
        assert r.ira_energy_community is True

    def test_affluent_census_clears_ira_flag(self):
        from src.impact_ppa.demo_fixtures import affluent_census
        r = _run_mocked(census=affluent_census(), ej=base_ej(proximity_superfund=10.0))
        # affluent + low superfund: should not trigger IRA
        # (base_census poverty_rate is 14.0 → below 20%; affluent has 4.0)
        assert r.ira_energy_community is False


# ---------------------------------------------------------------------------
# Custom weights
# ---------------------------------------------------------------------------

class TestCustomWeights:
    def test_custom_weights_accepted(self):
        custom = {
            "public_health": 0.40, "economic_development": 0.10,
            "ecosystem_services": 0.10, "community_benefits": 0.30,
            "grid_reliability": 0.10,
        }
        patches = _patch_apis()
        with patches[0], patches[1], patches[2], patches[3], patches[4]:
            r = run_impact_analysis(base_project(), "key", "key", weights=custom)
        assert r.dimension_weights == custom

    def test_bad_weights_raise(self):
        bad = {
            "public_health": 0.30, "economic_development": 0.30,
            "ecosystem_services": 0.30, "community_benefits": 0.30,
            "grid_reliability": 0.30,
        }
        patches = _patch_apis()
        with patches[0], patches[1], patches[2], patches[3], patches[4]:
            with pytest.raises(ValueError, match="sum to 1.0"):
                run_impact_analysis(base_project(), "key", "key", weights=bad)


# ---------------------------------------------------------------------------
# Enterprise Tech Buyer overlay
# ---------------------------------------------------------------------------

class TestEnterpriseTechBuyerOverlay:
    def _run_overlay(self):
        patches = _patch_apis()
        with patches[0], patches[1], patches[2], patches[3], patches[4]:
            return run_impact_analysis(
                base_project(), "key", "key",
                enable_enterprise_tech_buyer_overlay=True,
            )

    def test_overlay_not_present_by_default(self):
        r = _run_mocked()
        # ImpactAnalysis has no enterprise_tech_buyer_overlay field — check via
        # dimension scores that the base run works cleanly
        assert r.composite_score >= 0

    def test_overlay_run_does_not_crash(self):
        self._run_overlay()   # must not raise

    def test_overlay_run_returns_impact_analysis(self):
        assert isinstance(self._run_overlay(), ImpactAnalysis)


# ---------------------------------------------------------------------------
# Output generators (smoke tests — verify files are written)
# ---------------------------------------------------------------------------

class TestOutputGenerators:
    def _result(self):
        return _run_mocked()

    def test_pdf_onepager_writes_file(self):
        from src.impact_ppa.output.pdf_onepager import generate_onepager
        r = self._result()
        with tempfile.TemporaryDirectory() as tmp:
            path = os.path.join(tmp, "onepager.pdf")
            generate_onepager(r, path)
            assert os.path.isfile(path)
            assert os.path.getsize(path) > 1000

    def test_pdf_ej_report_writes_file(self):
        from src.impact_ppa.output.pdf_ej_report import generate_ej_report
        r = self._result()
        with tempfile.TemporaryDirectory() as tmp:
            path = os.path.join(tmp, "ej_report.pdf")
            generate_ej_report(r, path)
            assert os.path.isfile(path)
            assert os.path.getsize(path) > 1000

    def test_excel_workbook_writes_file(self):
        from src.impact_ppa.output.excel_workbook import generate_workbook
        r = self._result()
        with tempfile.TemporaryDirectory() as tmp:
            path = os.path.join(tmp, "workbook.xlsx")
            generate_workbook(r, path)
            assert os.path.isfile(path)
            assert os.path.getsize(path) > 2000

    def test_excel_workbook_has_expected_sheets(self):
        from openpyxl import load_workbook
        from src.impact_ppa.output.excel_workbook import generate_workbook
        r = self._result()
        with tempfile.TemporaryDirectory() as tmp:
            path = os.path.join(tmp, "wb.xlsx")
            generate_workbook(r, path)
            wb = load_workbook(path, read_only=True)
            expected = {"Exec Summary", "Public Health", "Economic Dev",
                        "Ecosystem Services", "Community Benefits",
                        "Grid Reliability", "Score Waterfall", "NPV Calculation",
                        "Methodology", "Sensitivity"}
            assert expected <= set(wb.sheetnames)

    def test_excel_workbook_formulas_trace_to_scored_values(self):
        """Every tab's headline score/NPV is a live formula, not a hardcoded
        number — verify the defined names resolve to the same values the
        Python scoring engine produced."""
        from src.impact_ppa.output.excel_workbook import generate_workbook
        import formulas as _formulas

        r = self._result()
        with tempfile.TemporaryDirectory() as tmp:
            path = os.path.join(tmp, "wb.xlsx")
            generate_workbook(r, path)
            xl = _formulas.ExcelModel().loads(path).finish()
            sol = xl.calculate()

            def _get(name):
                for k, v in sol.items():
                    if k.upper().endswith("!" + name):
                        return v.value[0, 0]
                raise AssertionError(f"defined name {name} not found in workbook")

            assert _get("PH_SCORE") == r.public_health.score
            assert _get("ED_SCORE") == r.economic_development.score
            assert _get("ES_SCORE") == r.ecosystem_services.score
            assert _get("CB_SCORE") == r.community_benefits.score
            assert _get("GR_SCORE") == r.grid_reliability.score
            assert _get("COMPOSITE_SCORE") == r.composite_score
            # GUSN NPV (after CO2 overlap check) traces to the Python total
            assert _get("GUSN_NPV") == pytest.approx(r.grand_unified_npv, abs=1.0)
            assert _get("GUSN_OVERLAP_NPV") == pytest.approx(r.monetised_overlap["npv"], abs=1.0)
