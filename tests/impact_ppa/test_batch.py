"""Unit tests for batch.py and supporting modules."""

import csv
import json
import os
import tempfile
from unittest.mock import patch

import pytest

from src.impact_ppa.demo_fixtures import base_avert, base_census, base_ej, texas_grid


# ---------------------------------------------------------------------------
# Shared fixtures / patches
# ---------------------------------------------------------------------------

_FIPS    = {"state_fips": "48", "county_fips": "113", "tract": "010100"}
_EIA_RET = {"avg_retail_rate_cents_kwh": 12.5, "period": "2024-01", "source": "fallback"}


def _all_api_patches():
    return (
        patch("src.impact_ppa.orchestrator.geocode_to_fips",  return_value=_FIPS),
        patch("src.impact_ppa.orchestrator.fetch_ejscreen",   return_value=base_ej()),
        patch("src.impact_ppa.orchestrator.fetch_census",     return_value=base_census()),
        patch("src.impact_ppa.orchestrator.fetch_eia_rates",  return_value=_EIA_RET),
        patch("src.impact_ppa.orchestrator.fetch_avert",      return_value=base_avert()),
    )


def _write_csv(path, rows):
    if not rows:
        return
    with open(path, "w", newline="") as fh:
        writer = csv.DictWriter(fh, fieldnames=rows[0].keys())
        writer.writeheader()
        writer.writerows(rows)


_SAMPLE_ROW = dict(
    name="Test Solar", lat=31.45, lng=-100.45, state="Texas",
    county="Tom Green", capacity_mw=50, tech="solar_utility",
    offtake="vppa", term=15, cod=2027, developer="Acme",
)


# ---------------------------------------------------------------------------
# CSV loader
# ---------------------------------------------------------------------------

class TestCSVLoader:
    def test_single_row_loads(self):
        from src.impact_ppa.batch_cli import load_projects_from_csv
        with tempfile.NamedTemporaryFile(mode="w", suffix=".csv", delete=False,
                                         newline="") as fh:
            path = fh.name
        try:
            _write_csv(path, [_SAMPLE_ROW])
            projects = load_projects_from_csv(path)
            assert len(projects) == 1
            assert projects[0].name == "Test Solar"
            assert projects[0].capacity_mw == 50.0
        finally:
            os.unlink(path)

    def test_five_rows_load(self):
        from src.impact_ppa.batch_cli import load_projects_from_csv
        rows = [dict(_SAMPLE_ROW, name=f"Project {i}") for i in range(5)]
        with tempfile.NamedTemporaryFile(mode="w", suffix=".csv", delete=False,
                                         newline="") as fh:
            path = fh.name
        try:
            _write_csv(path, rows)
            projects = load_projects_from_csv(path)
            assert len(projects) == 5
        finally:
            os.unlink(path)

    def test_optional_fields_default(self):
        from src.impact_ppa.batch_cli import load_projects_from_csv
        row = {k: v for k, v in _SAMPLE_ROW.items()
               if k not in ("county", "term", "cod", "developer")}
        with tempfile.NamedTemporaryFile(mode="w", suffix=".csv", delete=False,
                                         newline="") as fh:
            path = fh.name
        try:
            _write_csv(path, [row])
            projects = load_projects_from_csv(path)
            assert projects[0].contract_term_years == 15
            assert projects[0].cod_year == 2027
            assert projects[0].developer is None
        finally:
            os.unlink(path)

    def test_bad_row_skipped_not_crash(self):
        from src.impact_ppa.batch_cli import load_projects_from_csv
        rows = [_SAMPLE_ROW, dict(_SAMPLE_ROW, tech="bad_tech_xyz")]
        with tempfile.NamedTemporaryFile(mode="w", suffix=".csv", delete=False,
                                         newline="") as fh:
            path = fh.name
        try:
            _write_csv(path, rows)
            projects = load_projects_from_csv(path)
            assert len(projects) == 1   # bad row silently skipped
        finally:
            os.unlink(path)

    def test_sample_csv_loads(self):
        from src.impact_ppa.batch_cli import load_projects_from_csv
        sample = os.path.join(os.path.dirname(__file__), "..", "..", "src", "impact_ppa", "examples", "sample_projects.csv")
        projects = load_projects_from_csv(sample)
        assert len(projects) == 5


# ---------------------------------------------------------------------------
# batch.main() integration
# ---------------------------------------------------------------------------

class TestBatchMain:
    def _make_csv(self, rows=None):
        rows = rows or [_SAMPLE_ROW]
        fh = tempfile.NamedTemporaryFile(mode="w", suffix=".csv",
                                          delete=False, newline="")
        _write_csv(fh.name, rows)
        fh.close()
        return fh.name

    def _run(self, csv_path, extra_argv=None, out_dir=None):
        from src.impact_ppa.batch_cli import main
        argv = ["--input", csv_path] + (extra_argv or [])
        if out_dir:
            argv += ["--output-dir", out_dir]
        patches = _all_api_patches()
        with patches[0], patches[1], patches[2], patches[3], patches[4]:
            return main(argv)

    def test_single_project_returns_one_result(self):
        csv_path = self._make_csv()
        with tempfile.TemporaryDirectory() as tmp:
            results = self._run(csv_path, out_dir=tmp)
        os.unlink(csv_path)
        assert len(results) == 1

    def test_comparison_xlsx_always_generated(self):
        csv_path = self._make_csv()
        with tempfile.TemporaryDirectory() as tmp:
            self._run(csv_path, out_dir=tmp)
            xlsx = _walk(tmp, "*.xlsx")
            rfp = [f for f in xlsx if "rfp_comparison" in f]
            assert len(rfp) == 1
        os.unlink(csv_path)

    def test_individual_pdfs_created_by_default(self):
        csv_path = self._make_csv()
        with tempfile.TemporaryDirectory() as tmp:
            self._run(csv_path, out_dir=tmp)
            pdfs = _walk(tmp, "*.pdf")
            assert len(pdfs) >= 1
        os.unlink(csv_path)

    def test_comparison_only_skips_individual_pdfs(self):
        csv_path = self._make_csv()
        with tempfile.TemporaryDirectory() as tmp:
            self._run(csv_path, extra_argv=["--comparison-only"], out_dir=tmp)
            pdfs = _walk(tmp, "*.pdf")
            assert len(pdfs) == 0
        os.unlink(csv_path)

    def test_five_projects_all_scored(self):
        rows = [dict(_SAMPLE_ROW, name=f"Proj {i}") for i in range(5)]
        csv_path = self._make_csv(rows)
        with tempfile.TemporaryDirectory() as tmp:
            results = self._run(csv_path, extra_argv=["--comparison-only"], out_dir=tmp)
        os.unlink(csv_path)
        assert len(results) == 5

    def test_results_ranked_descending(self):
        rows = [dict(_SAMPLE_ROW, name=f"P{i}") for i in range(3)]
        csv_path = self._make_csv(rows)
        with tempfile.TemporaryDirectory() as tmp:
            results = self._run(csv_path, extra_argv=["--comparison-only"], out_dir=tmp)
        os.unlink(csv_path)
        scores = [r.composite_score for r in results]
        assert scores == sorted(scores, reverse=True)


# ---------------------------------------------------------------------------
# RFP scorer
# ---------------------------------------------------------------------------

class TestRFPScorer:
    def _make_results(self, n=3):
        from src.impact_ppa.demo_fixtures import base_project
        from src.impact_ppa.models import ImpactAnalysis
        from src.impact_ppa.scoring.community_benefits import score_community_benefits
        from src.impact_ppa.scoring.economic_development import score_economic_development
        from src.impact_ppa.scoring.ecosystem_services import score_ecosystem_services
        from src.impact_ppa.scoring.grid_reliability import score_grid_reliability
        from src.impact_ppa.scoring.public_health import score_public_health
        from src.impact_ppa.scoring.synthesis import synthesize
        from src.impact_ppa.demo_fixtures import BASE_ANNUAL_GEN_MWH

        results = []
        for i in range(n):
            p  = base_project(name=f"Bid {chr(65+i)}", capacity_mw=50 + i * 50)
            ej = base_ej()
            c  = base_census()
            g  = texas_grid()
            a  = base_avert()
            nn = BASE_ANNUAL_GEN_MWH * (1 + i)

            health = score_public_health(a, ej, nn)
            econ   = score_economic_development(p, c, nn)
            eco    = score_ecosystem_services(p, g, nn)
            comm   = score_community_benefits(p, ej, c)
            grid   = score_grid_reliability(p, g, nn)
            syn    = synthesize(health, econ, eco, comm, grid)

            results.append(ImpactAnalysis(
                project=p, ej_data=ej, census_data=c, grid_data=g, avert_data=a,
                public_health=health, economic_development=econ,
                ecosystem_services=eco, community_benefits=comm,
                grid_reliability=grid,
                composite_score=syn["composite_score"],
                grand_unified_npv=syn["grand_unified_npv"],
                dimension_weights=syn["weights_applied"],
                ej_community_flag=False, ira_energy_community=False,
                engagement_priority=syn["engagement_priority"],
            ))
        return results

    def test_generates_file(self):
        from src.impact_ppa.output.excel_rfp_scorer import generate_rfp_comparison
        results = self._make_results(3)
        with tempfile.TemporaryDirectory() as tmp:
            path = os.path.join(tmp, "rfp.xlsx")
            generate_rfp_comparison(results, path)
            assert os.path.isfile(path)
            assert os.path.getsize(path) > 2000

    def test_expected_sheets_present(self):
        from openpyxl import load_workbook
        from src.impact_ppa.output.excel_rfp_scorer import generate_rfp_comparison
        results = self._make_results(3)
        with tempfile.TemporaryDirectory() as tmp:
            path = os.path.join(tmp, "rfp.xlsx")
            generate_rfp_comparison(results, path)
            wb = load_workbook(path, read_only=True)
            expected = {"Summary", "Dimension Comparison", "Sub-indicator Detail",
                        "Financial Summary", "Risk Flags", "Recommendation"}
            assert expected == set(wb.sheetnames)

    def test_empty_results_raises(self):
        from src.impact_ppa.output.excel_rfp_scorer import generate_rfp_comparison
        with pytest.raises(ValueError, match="empty"):
            generate_rfp_comparison([], "/tmp/rfp_empty.xlsx")

    def test_single_project_works(self):
        from src.impact_ppa.output.excel_rfp_scorer import generate_rfp_comparison
        results = self._make_results(1)
        with tempfile.TemporaryDirectory() as tmp:
            path = os.path.join(tmp, "rfp1.xlsx")
            generate_rfp_comparison(results, path)
            assert os.path.isfile(path)


# ---------------------------------------------------------------------------
# Profiles
# ---------------------------------------------------------------------------

class TestProfiles:
    def test_load_enterprise_tech_buyer_profile(self):
        from src.impact_ppa.profiles import load_profile
        path = os.path.join(os.path.dirname(__file__), "..", "..", "src", "impact_ppa", "client_profiles", "enterprise_tech_buyer.json")
        p = load_profile(path)
        assert p["client_name"] == "Enterprise Tech Buyer"
        assert abs(sum(p["dimension_weights"].values()) - 1.0) < 0.01

    def test_load_all_profiles_valid(self):
        from src.impact_ppa.profiles import list_profiles, load_profile
        for entry in list_profiles():
            p = load_profile(entry["path"])   # must not raise
            assert "dimension_weights" in p

    def test_validate_bad_weights_raises(self):
        from src.impact_ppa.profiles import validate_profile
        with pytest.raises(ValueError, match="sum to 1.0"):
            validate_profile({"dimension_weights": {
                "public_health": 0.30, "economic_development": 0.30,
                "ecosystem_services": 0.30, "community_benefits": 0.30,
                "grid_reliability": 0.30,
            }})

    def test_validate_missing_key_raises(self):
        from src.impact_ppa.profiles import validate_profile
        with pytest.raises(ValueError, match="missing"):
            validate_profile({"dimension_weights": {
                "public_health": 0.50,
                "economic_development": 0.50,
                # missing three keys
            }})

    def test_create_profile_writes_file(self):
        from src.impact_ppa.profiles import create_profile, load_profile
        with tempfile.TemporaryDirectory() as tmp:
            path = os.path.join(tmp, "test.json")
            weights = {
                "public_health": 0.20, "economic_development": 0.20,
                "ecosystem_services": 0.20, "community_benefits": 0.20,
                "grid_reliability": 0.20,
            }
            create_profile("Test Client", weights, output_path=path)
            assert os.path.isfile(path)
            p = load_profile(path)
            assert p["client_name"] == "Test Client"

    def test_list_profiles_returns_all_four(self):
        from src.impact_ppa.profiles import list_profiles
        profiles = list_profiles()
        assert len(profiles) == 4


# ---------------------------------------------------------------------------
# Serialiser
# ---------------------------------------------------------------------------

class TestSerialiser:
    def test_result_to_dict_structure(self):
        from src.impact_ppa.serialiser import result_to_dict
        from src.impact_ppa.demo_fixtures import base_project, BASE_ANNUAL_GEN_MWH
        from src.impact_ppa.models import ImpactAnalysis
        from src.impact_ppa.scoring.community_benefits import score_community_benefits
        from src.impact_ppa.scoring.economic_development import score_economic_development
        from src.impact_ppa.scoring.ecosystem_services import score_ecosystem_services
        from src.impact_ppa.scoring.grid_reliability import score_grid_reliability
        from src.impact_ppa.scoring.public_health import score_public_health
        from src.impact_ppa.scoring.synthesis import synthesize

        p  = base_project()
        ej = base_ej()
        c  = base_census()
        g  = texas_grid()
        a  = base_avert()
        n  = BASE_ANNUAL_GEN_MWH

        health = score_public_health(a, ej, n)
        econ   = score_economic_development(p, c, n)
        eco    = score_ecosystem_services(p, g, n)
        comm   = score_community_benefits(p, ej, c)
        grid   = score_grid_reliability(p, g, n)
        syn    = synthesize(health, econ, eco, comm, grid)

        result = ImpactAnalysis(
            project=p, ej_data=ej, census_data=c, grid_data=g, avert_data=a,
            public_health=health, economic_development=econ,
            ecosystem_services=eco, community_benefits=comm,
            grid_reliability=grid,
            composite_score=syn["composite_score"],
            grand_unified_npv=syn["grand_unified_npv"],
            dimension_weights=syn["weights_applied"],
            ej_community_flag=False, ira_energy_community=False,
            engagement_priority=syn["engagement_priority"],
        )

        d = result_to_dict(result)
        assert "project" in d
        assert "synthesis" in d
        assert "dimensions" in d
        assert "raw_data" in d
        assert set(d["dimensions"].keys()) == {
            "public_health", "economic_development", "ecosystem_services",
            "community_benefits", "grid_reliability",
        }

    def test_result_to_dict_is_json_serialisable(self):
        from src.impact_ppa.serialiser import result_to_dict
        from src.impact_ppa.demo_fixtures import base_project, BASE_ANNUAL_GEN_MWH
        from src.impact_ppa.models import ImpactAnalysis
        from src.impact_ppa.scoring.community_benefits import score_community_benefits
        from src.impact_ppa.scoring.economic_development import score_economic_development
        from src.impact_ppa.scoring.ecosystem_services import score_ecosystem_services
        from src.impact_ppa.scoring.grid_reliability import score_grid_reliability
        from src.impact_ppa.scoring.public_health import score_public_health
        from src.impact_ppa.scoring.synthesis import synthesize

        p = base_project()
        ej, c, g, a = base_ej(), base_census(), texas_grid(), base_avert()
        n = BASE_ANNUAL_GEN_MWH

        health = score_public_health(a, ej, n)
        econ   = score_economic_development(p, c, n)
        eco    = score_ecosystem_services(p, g, n)
        comm   = score_community_benefits(p, ej, c)
        grid   = score_grid_reliability(p, g, n)
        syn    = synthesize(health, econ, eco, comm, grid)

        result = ImpactAnalysis(
            project=p, ej_data=ej, census_data=c, grid_data=g, avert_data=a,
            public_health=health, economic_development=econ,
            ecosystem_services=eco, community_benefits=comm,
            grid_reliability=grid,
            composite_score=syn["composite_score"],
            grand_unified_npv=syn["grand_unified_npv"],
            dimension_weights=syn["weights_applied"],
            ej_community_flag=False, ira_energy_community=False,
            engagement_priority=syn["engagement_priority"],
        )

        # Must not raise
        json.dumps(result_to_dict(result))


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

def _walk(directory, pattern="*"):
    import fnmatch
    paths = []
    for dirpath, _, filenames in os.walk(directory):
        for f in filenames:
            if fnmatch.fnmatch(f, pattern):
                paths.append(os.path.join(dirpath, f))
    return paths
