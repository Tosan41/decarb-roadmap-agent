"""Unit tests for the MAC curve generator (Phase 3)."""

import os
import tempfile
import pytest
from src.models import (
    BuildingProfile, BuildingType, ClimateZone, BudgetTier,
    PortfolioInput, FuelType, ECMRecord, AppliedECM,
)
from src.normalization import normalize_building
from src.financial_engine import calculate_ecm_financials
from src.mac_curve import mac_curve_data, generate_mac_curve, PHASE_COLORS


# ---------------------------------------------------------------------------
# Fixtures
# ---------------------------------------------------------------------------

def _make_building():
    return BuildingProfile(
        name="Office", building_type=BuildingType.OFFICE,
        climate_zone=ClimateZone.CZ_4A, state="Pennsylvania",
        city="Philadelphia", zip_code="19103",
        gross_area_sf=100_000,
        electricity_kwh=1_600_000, natural_gas_therms=25_000,
        electricity_rate=0.12, gas_rate=1.15,
        demand_charge=18.0, peak_demand_kw=400.0,
        budget_tier=BudgetTier.AGGRESSIVE,
    )


def _make_portfolio(building):
    return PortfolioInput(
        client_name="Test", buildings=[building],
        target_reduction_pct=50.0, target_year=2035, base_year=2024,
        discount_rate=0.06,
    )


def _quick_ecm(ecm_id, name, savings_mid, cost_per_unit, priority, affected="Lighting"):
    return ECMRecord(
        ecm_id=ecm_id, name=name, description=name,
        domain="Lighting", sub_domain="Interior",
        applicable_building_types=list(BuildingType),
        savings_pct_low=savings_mid - 5,
        savings_pct_mid=savings_mid,
        savings_pct_high=savings_mid + 5,
        savings_fuel=FuelType.ELECTRICITY,
        affected_end_use=affected,
        pct_of_end_use=1.0,
        cost_per_unit=cost_per_unit,
        cost_unit="sf",
        cost_tier="Low",
        useful_life_years=15,
        sequence_priority=priority,
    )


@pytest.fixture(scope="module")
def sample_applied():
    building   = _make_building()
    portfolio  = _make_portfolio(building)
    normalized = normalize_building(building, electricity_ef=0.322)

    ecms = [
        _quick_ecm("M01", "LED retrofit",        40, 2.50, 15),
        _quick_ecm("M02", "Occupancy sensors",   18, 1.20, 20),
        _quick_ecm("M03", "VFD on AHU fans",     22, 4.00, 50, "HVAC"),
        _quick_ecm("M04", "Chiller replacement", 28, 350,  55, "HVAC"),
        _quick_ecm("M05", "Rooftop solar",        8, 3.50, 80, "Electricity"),
    ]
    return [calculate_ecm_financials(e, building, normalized, portfolio) for e in ecms]


# ---------------------------------------------------------------------------
# mac_curve_data
# ---------------------------------------------------------------------------

class TestMacCurveData:
    def test_returns_list(self, sample_applied):
        data = mac_curve_data(sample_applied)
        assert isinstance(data, list)
        assert len(data) > 0

    def test_excludes_zero_co2_ecms(self):
        building   = _make_building()
        portfolio  = _make_portfolio(building)
        normalized = normalize_building(building, electricity_ef=0.322)

        zero_ecm = _quick_ecm("Z01", "Zero CO2", 0, 2.0, 10)
        applied  = calculate_ecm_financials(zero_ecm, building, normalized, portfolio)
        data = mac_curve_data([applied])
        assert all(r["co2_savings"] > 0 for r in data)

    def test_sorted_by_mac(self, sample_applied):
        data = mac_curve_data(sample_applied)
        macs = [r["mac"] for r in data]
        assert macs == sorted(macs)

    def test_required_keys(self, sample_applied):
        data = mac_curve_data(sample_applied)
        required = {"ecm_id", "name", "mac", "co2_savings", "cumulative_co2",
                    "bar_left", "phase", "color"}
        for row in data:
            assert required <= set(row.keys())

    def test_bar_left_cumulative(self, sample_applied):
        data = mac_curve_data(sample_applied)
        expected_left = 0.0
        for row in data:
            assert row["bar_left"] == pytest.approx(expected_left, abs=0.01)
            expected_left += row["co2_savings"]

    def test_color_matches_phase(self, sample_applied):
        data = mac_curve_data(sample_applied)
        for row in data:
            assert row["color"] == PHASE_COLORS.get(row["phase"], "#888888")

    def test_phase_in_valid_range(self, sample_applied):
        data = mac_curve_data(sample_applied)
        for row in data:
            assert row["phase"] in (1, 2, 3)

    def test_empty_input_returns_empty(self):
        assert mac_curve_data([]) == []


# ---------------------------------------------------------------------------
# generate_mac_curve
# ---------------------------------------------------------------------------

class TestGenerateMacCurve:
    def test_creates_file(self, sample_applied):
        with tempfile.TemporaryDirectory() as tmpdir:
            path = os.path.join(tmpdir, "mac.png")
            result = generate_mac_curve(sample_applied, path)
            assert os.path.isfile(result)
            assert os.path.getsize(result) > 1000  # non-empty image

    def test_returns_output_path(self, sample_applied):
        with tempfile.TemporaryDirectory() as tmpdir:
            path = os.path.join(tmpdir, "mac.png")
            result = generate_mac_curve(sample_applied, path)
            assert result == path

    def test_empty_list_still_creates_file(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            path = os.path.join(tmpdir, "empty.png")
            result = generate_mac_curve([], path, title="Empty Chart")
            assert os.path.isfile(result)

    def test_custom_title(self, sample_applied):
        with tempfile.TemporaryDirectory() as tmpdir:
            path = os.path.join(tmpdir, "titled.png")
            generate_mac_curve(sample_applied, path, title="Portfolio MAC Curve 2024")
            assert os.path.isfile(path)
