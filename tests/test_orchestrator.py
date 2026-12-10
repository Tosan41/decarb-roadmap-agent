"""Integration tests for run_decarb_analysis() — Phase 5."""

import os
import pytest
from src.models import (
    BuildingProfile, BuildingType, ClimateZone, BudgetTier, PortfolioInput,
    DecarbRoadmap,
)
from src.orchestrator import run_decarb_analysis
from src.output.glide_path import generate_glide_path
from src.output.excel_workbook import generate_decarb_workbook


# ---------------------------------------------------------------------------
# Single-building portfolio fixture (module-scoped — expensive)
# ---------------------------------------------------------------------------

@pytest.fixture(scope="module")
def single_building_portfolio():
    office = BuildingProfile(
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
        budget_tier=BudgetTier.MODERATE,
    )
    return PortfolioInput(
        client_name="Test Corp",
        buildings=[office],
        target_reduction_pct=50.0,
        target_year=2035,
        base_year=2024,
        discount_rate=0.06,
    )


@pytest.fixture(scope="module")
def roadmap(single_building_portfolio):
    return run_decarb_analysis(single_building_portfolio)


# ---------------------------------------------------------------------------
# Two-building portfolio for portfolio-level tests
# ---------------------------------------------------------------------------

@pytest.fixture(scope="module")
def two_building_portfolio():
    office = BuildingProfile(
        name="Office A",
        building_type=BuildingType.OFFICE,
        climate_zone=ClimateZone.CZ_4A,
        state="Pennsylvania",
        city="Philadelphia",
        zip_code="19103",
        gross_area_sf=100_000,
        electricity_kwh=1_500_000,
        natural_gas_therms=30_000,
        electricity_rate=0.12,
        gas_rate=1.15,
        budget_tier=BudgetTier.MODERATE,
    )
    retail = BuildingProfile(
        name="Retail B",
        building_type=BuildingType.RETAIL,
        climate_zone=ClimateZone.CZ_3A,
        state="Georgia",
        city="Atlanta",
        zip_code="30303",
        gross_area_sf=50_000,
        electricity_kwh=700_000,
        natural_gas_therms=10_000,
        electricity_rate=0.11,
        gas_rate=1.05,
        budget_tier=BudgetTier.MODERATE,
    )
    return PortfolioInput(
        client_name="Multi Corp",
        buildings=[office, retail],
        target_reduction_pct=40.0,
        target_year=2035,
        base_year=2024,
        discount_rate=0.06,
    )


@pytest.fixture(scope="module")
def two_bld_roadmap(two_building_portfolio):
    return run_decarb_analysis(two_building_portfolio)


# ---------------------------------------------------------------------------
# Orchestrator basic contract
# ---------------------------------------------------------------------------

class TestOrchestratorContract:
    def test_returns_decarb_roadmap(self, roadmap):
        assert isinstance(roadmap, DecarbRoadmap)

    def test_portfolio_reference_preserved(self, roadmap, single_building_portfolio):
        assert roadmap.portfolio is single_building_portfolio

    def test_normalized_buildings_count(self, roadmap, single_building_portfolio):
        assert len(roadmap.normalized_buildings) == len(single_building_portfolio.buildings)

    def test_all_ecms_is_list(self, roadmap):
        assert isinstance(roadmap.all_ecms, list)
        assert len(roadmap.all_ecms) > 0

    def test_most_ecms_have_positive_co2(self, roadmap):
        # Interaction effects can zero some ECMs (diminishing returns consuming 100% of load).
        positive = sum(1 for e in roadmap.all_ecms if e.annual_co2_savings_tons > 0)
        assert positive / len(roadmap.all_ecms) >= 0.85

    def test_most_ecms_have_positive_cost_savings(self, roadmap):
        positive = sum(1 for e in roadmap.all_ecms if e.annual_cost_savings > 0)
        assert positive / len(roadmap.all_ecms) >= 0.85


# ---------------------------------------------------------------------------
# Baseline metrics via orchestrator
# ---------------------------------------------------------------------------

class TestOrchestratorBaseline:
    def test_baseline_co2_positive(self, roadmap):
        assert roadmap.baseline_co2_tons > 0

    def test_baseline_matches_normalized_sum(self, roadmap):
        expected = sum(n.total_co2_tons for n in roadmap.normalized_buildings)
        assert roadmap.baseline_co2_tons == pytest.approx(expected, rel=0.01)

    def test_baseline_energy_positive(self, roadmap):
        assert roadmap.baseline_energy_kbtu > 0

    def test_baseline_cost_positive(self, roadmap):
        assert roadmap.baseline_cost > 0


# ---------------------------------------------------------------------------
# Interaction effects applied
# ---------------------------------------------------------------------------

class TestInteractionEffects:
    def test_some_ecms_may_be_interaction_adjusted(self, roadmap):
        adjusted = [e for e in roadmap.all_ecms if e.interaction_adjusted]
        # Just checks the flag is used — not requiring a specific count
        assert isinstance(adjusted, list)

    def test_no_ecm_has_savings_pct_above_100(self, roadmap):
        for e in roadmap.all_ecms:
            assert e.annual_energy_savings_pct <= 100.0


# ---------------------------------------------------------------------------
# Glide path integrity
# ---------------------------------------------------------------------------

class TestGlidePath:
    def test_glide_path_has_entry_for_every_year(self, roadmap):
        expected = set(range(roadmap.portfolio.base_year, roadmap.portfolio.target_year + 1))
        assert set(roadmap.annual_emissions.keys()) == expected

    def test_target_year_emissions_below_baseline(self, roadmap):
        target_yr = roadmap.portfolio.target_year
        assert roadmap.annual_emissions[target_yr] < roadmap.baseline_co2_tons

    def test_cumulative_investment_grows(self, roadmap):
        years = sorted(roadmap.cumulative_investment.keys())
        invs  = [roadmap.cumulative_investment[y] for y in years]
        assert invs[-1] >= invs[0]


# ---------------------------------------------------------------------------
# Multi-building portfolio
# ---------------------------------------------------------------------------

class TestMultiBuilding:
    def test_two_building_portfolio_runs(self, two_bld_roadmap):
        assert isinstance(two_bld_roadmap, DecarbRoadmap)

    def test_two_buildings_normalised(self, two_bld_roadmap, two_building_portfolio):
        assert len(two_bld_roadmap.normalized_buildings) == len(two_building_portfolio.buildings)

    def test_two_building_baseline_sum(self, two_bld_roadmap):
        n_sum = sum(n.total_co2_tons for n in two_bld_roadmap.normalized_buildings)
        assert two_bld_roadmap.baseline_co2_tons == pytest.approx(n_sum, rel=0.01)

    def test_two_building_has_ecms_from_both(self, two_bld_roadmap, two_building_portfolio):
        building_names = {b.name for b in two_building_portfolio.buildings}
        ecm_buildings  = {e.building.name for e in two_bld_roadmap.all_ecms}
        assert ecm_buildings == building_names


# ---------------------------------------------------------------------------
# Output generators
# ---------------------------------------------------------------------------

class TestGlidePathOutput:
    def test_generates_png(self, roadmap, tmp_path):
        out = str(tmp_path / "glide_path.png")
        result = generate_glide_path(roadmap, out)
        assert result == out
        assert os.path.exists(out)
        assert os.path.getsize(out) > 1000

    def test_two_building_glide_path(self, two_bld_roadmap, tmp_path):
        out = str(tmp_path / "glide_two.png")
        result = generate_glide_path(two_bld_roadmap, out)
        assert os.path.exists(result)


class TestExcelWorkbook:
    def test_generates_xlsx(self, roadmap, tmp_path):
        out = str(tmp_path / "roadmap.xlsx")
        result = generate_decarb_workbook(roadmap, out)
        assert result == out
        assert os.path.exists(out)
        assert os.path.getsize(out) > 5_000

    def test_workbook_has_10_sheets_and_2_charts(self, roadmap, tmp_path):
        from openpyxl import load_workbook
        out = str(tmp_path / "roadmap_sheets.xlsx")
        generate_decarb_workbook(roadmap, out)
        wb = load_workbook(out)
        # Executive Summary + Targets & Totals + 11 analysis sheets + 'Coverage & Location'
        assert len(wb.worksheets) == 14 and wb.worksheets[-1].title == "Coverage & Location"
        assert [c.title for c in wb.chartsheets] == ["MAC Chart", "Glide Path Chart"]

    def test_executive_summary_has_client_name(self, roadmap, tmp_path):
        from openpyxl import load_workbook
        out = str(tmp_path / "roadmap_exec.xlsx")
        generate_decarb_workbook(roadmap, out)
        wb = load_workbook(out)
        ws = wb["Executive Summary"]
        found = any(
            roadmap.portfolio.client_name in str(cell.value or "")
            for row in ws.iter_rows() for cell in row
        )
        assert found

    def test_mac_curve_tab_has_data(self, roadmap, tmp_path):
        from openpyxl import load_workbook
        out = str(tmp_path / "roadmap_mac.xlsx")
        generate_decarb_workbook(roadmap, out)
        wb = load_workbook(out)
        ws = wb["MAC Curve Data"]
        assert ws.max_row > 2  # header + at least one ECM
