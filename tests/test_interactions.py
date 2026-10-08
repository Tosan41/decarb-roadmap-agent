"""Unit tests for the interaction effects engine (Phase 3)."""

import pytest
from copy import deepcopy
from src.models import (
    BuildingProfile, BuildingType, ClimateZone, BudgetTier,
    PortfolioInput, FuelType, ECMRecord, AppliedECM,
)
from src.normalization import normalize_building
from src.financial_engine import calculate_ecm_financials
from src.interaction_engine import apply_interaction_effects, check_prerequisites
from src.ecm_database import load_ecm_database


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

def _make_building():
    return BuildingProfile(
        name="Test Office",
        building_type=BuildingType.OFFICE,
        climate_zone=ClimateZone.CZ_4A,
        state="Pennsylvania", city="Philadelphia", zip_code="19103",
        gross_area_sf=100_000,
        electricity_kwh=1_600_000, natural_gas_therms=30_000,
        electricity_rate=0.12, gas_rate=1.15,
        demand_charge=18.0, peak_demand_kw=420.0,
        budget_tier=BudgetTier.AGGRESSIVE,
    )


def _make_portfolio(building):
    return PortfolioInput(
        client_name="Test", buildings=[building],
        target_reduction_pct=50.0, target_year=2035, base_year=2024,
        discount_rate=0.06,
    )


def _make_ecm(**overrides) -> ECMRecord:
    base = dict(
        ecm_id="TST-001", name="Test ECM", description="test",
        domain="Lighting", sub_domain="Interior",
        applicable_building_types=list(BuildingType),
        savings_pct_low=20, savings_pct_mid=30, savings_pct_high=40,
        savings_fuel=FuelType.ELECTRICITY,
        affected_end_use="Lighting",
        pct_of_end_use=1.0,
        cost_per_unit=2.0, cost_unit="sf",
        cost_tier="Low", useful_life_years=15,
        sequence_priority=15,
    )
    base.update(overrides)
    return ECMRecord(**base)


def _apply(ecm: ECMRecord, building, normalized, portfolio) -> AppliedECM:
    return calculate_ecm_financials(ecm, building, normalized, portfolio)


@pytest.fixture
def building():
    return _make_building()


@pytest.fixture
def portfolio(building):
    return _make_portfolio(building)


@pytest.fixture
def normalized(building):
    return normalize_building(building, electricity_ef=0.322)


# ---------------------------------------------------------------------------
# Exclusive groups
# ---------------------------------------------------------------------------

class TestExclusiveInteractions:
    def test_keeps_only_one_from_exclusive_group(self, building, normalized, portfolio):
        ecm_a = _make_ecm(
            ecm_id="TST-A", name="ASHP",
            savings_pct_mid=25,
            cost_per_unit=3.0, cost_unit="sf",
            interaction_group="heat_pump_type",
            interaction_type="exclusive",
            sequence_priority=60,
        )
        ecm_b = _make_ecm(
            ecm_id="TST-B", name="GSHP",
            savings_pct_mid=32,
            cost_per_unit=8.0, cost_unit="sf",
            interaction_group="heat_pump_type",
            interaction_type="exclusive",
            sequence_priority=61,
        )

        applied_a = _apply(ecm_a, building, normalized, portfolio)
        applied_b = _apply(ecm_b, building, normalized, portfolio)

        result = apply_interaction_effects([applied_a, applied_b])
        assert len(result) == 1

    def test_keeps_highest_npv_in_exclusive_group(self, building, normalized, portfolio):
        ecm_cheap = _make_ecm(
            ecm_id="TST-C", name="Cheap HP",
            savings_pct_mid=15,
            cost_per_unit=1.0, cost_unit="sf",
            interaction_group="heat_pump_type",
            interaction_type="exclusive",
            sequence_priority=60,
        )
        ecm_good = _make_ecm(
            ecm_id="TST-D", name="Good HP",
            savings_pct_mid=35,
            cost_per_unit=3.0, cost_unit="sf",
            interaction_group="heat_pump_type",
            interaction_type="exclusive",
            sequence_priority=61,
        )
        app_cheap = _apply(ecm_cheap, building, normalized, portfolio)
        app_good  = _apply(ecm_good,  building, normalized, portfolio)

        result = apply_interaction_effects([app_cheap, app_good])
        assert len(result) == 1
        assert result[0].ecm.ecm_id in ("TST-C", "TST-D")
        # The kept one should be the higher-NPV
        assert result[0].npv >= max(app_cheap.npv, app_good.npv) * 0.99

    def test_non_exclusive_ungrouped_unaffected(self, building, normalized, portfolio):
        ecm_a = _make_ecm(ecm_id="TST-E", name="LED")
        ecm_b = _make_ecm(
            ecm_id="TST-F", name="HP",
            interaction_group="heat_pump_type",
            interaction_type="exclusive",
        )
        applied = [_apply(ecm_a, building, normalized, portfolio),
                   _apply(ecm_b, building, normalized, portfolio)]
        result = apply_interaction_effects(applied)
        assert len(result) == 2  # only one in exclusive group → no exclusion

    def test_single_in_exclusive_group_survives(self, building, normalized, portfolio):
        ecm = _make_ecm(
            ecm_id="TST-G", name="Solo HP",
            interaction_group="heat_pump_type",
            interaction_type="exclusive",
        )
        applied = [_apply(ecm, building, normalized, portfolio)]
        result = apply_interaction_effects(applied)
        assert len(result) == 1


# ---------------------------------------------------------------------------
# Diminishing returns
# ---------------------------------------------------------------------------

class TestDiminishingInteractions:
    def test_second_ecm_savings_reduced(self, building, normalized, portfolio):
        ecm1 = _make_ecm(
            ecm_id="TST-H", name="Lighting 1",
            savings_pct_mid=20,
            interaction_type="diminishing",
            sequence_priority=10,
        )
        ecm2 = _make_ecm(
            ecm_id="TST-I", name="Lighting 2",
            savings_pct_mid=15,
            interaction_type="diminishing",
            sequence_priority=20,
        )

        app1 = _apply(ecm1, building, normalized, portfolio)
        app2 = _apply(ecm2, building, normalized, portfolio)
        original_pct2 = app2.annual_energy_savings_pct

        result = apply_interaction_effects([app1, app2])
        adj2 = next(e for e in result if e.ecm.ecm_id == "TST-I")

        assert adj2.annual_energy_savings_pct < original_pct2
        assert adj2.interaction_adjusted is True

    def test_first_ecm_not_adjusted(self, building, normalized, portfolio):
        ecm1 = _make_ecm(
            ecm_id="TST-J", name="First",
            savings_pct_mid=25,
            interaction_type="diminishing",
            sequence_priority=10,
        )
        ecm2 = _make_ecm(
            ecm_id="TST-K", name="Second",
            savings_pct_mid=15,
            interaction_type="diminishing",
            sequence_priority=20,
        )

        app1 = _apply(ecm1, building, normalized, portfolio)
        original_pct1 = app1.annual_energy_savings_pct

        result = apply_interaction_effects([app1, _apply(ecm2, building, normalized, portfolio)])
        first = next(e for e in result if e.ecm.ecm_id == "TST-J")

        assert first.interaction_adjusted is False
        assert first.annual_energy_savings_pct == pytest.approx(original_pct1)

    def test_interaction_note_set(self, building, normalized, portfolio):
        ecm1 = _make_ecm(
            ecm_id="TST-L1", name="L1",
            savings_pct_mid=30, interaction_type="diminishing", sequence_priority=5,
        )
        ecm2 = _make_ecm(
            ecm_id="TST-L2", name="L2",
            savings_pct_mid=20, interaction_type="diminishing", sequence_priority=15,
        )
        result = apply_interaction_effects([
            _apply(ecm1, building, normalized, portfolio),
            _apply(ecm2, building, normalized, portfolio),
        ])
        adj = next(e for e in result if e.ecm.ecm_id == "TST-L2")
        assert adj.interaction_note != ""

    def test_different_end_uses_independent(self, building, normalized, portfolio):
        """ECMs on different end uses should not affect each other."""
        ecm_ltg = _make_ecm(
            ecm_id="TST-M1", name="Lighting",
            savings_pct_mid=25,
            affected_end_use="Lighting",
            interaction_type="diminishing",
            sequence_priority=10,
        )
        ecm_hvac = _make_ecm(
            ecm_id="TST-M2", name="HVAC",
            savings_pct_mid=20,
            affected_end_use="HVAC",
            interaction_type="diminishing",
            sequence_priority=20,
        )
        app_ltg  = _apply(ecm_ltg,  building, normalized, portfolio)
        app_hvac = _apply(ecm_hvac, building, normalized, portfolio)
        original_hvac_pct = app_hvac.annual_energy_savings_pct

        result = apply_interaction_effects([app_ltg, app_hvac])
        hvac_adj = next(e for e in result if e.ecm.ecm_id == "TST-M2")

        # HVAC savings should NOT be diminished by lighting
        assert hvac_adj.annual_energy_savings_pct == pytest.approx(original_hvac_pct)
        assert hvac_adj.interaction_adjusted is False

    def test_additive_ecm_not_adjusted(self, building, normalized, portfolio):
        ecm1 = _make_ecm(ecm_id="TST-N1", name="Additive1",
                          savings_pct_mid=20, interaction_type="additive",
                          sequence_priority=10)
        ecm2 = _make_ecm(ecm_id="TST-N2", name="Additive2",
                          savings_pct_mid=15, interaction_type="additive",
                          sequence_priority=20)
        app1 = _apply(ecm1, building, normalized, portfolio)
        app2 = _apply(ecm2, building, normalized, portfolio)
        pct2_before = app2.annual_energy_savings_pct

        result = apply_interaction_effects([app1, app2])
        adj2 = next(e for e in result if e.ecm.ecm_id == "TST-N2")
        assert adj2.interaction_adjusted is False
        assert adj2.annual_energy_savings_pct == pytest.approx(pct2_before)


# ---------------------------------------------------------------------------
# Empty input
# ---------------------------------------------------------------------------

class TestEdgeCases:
    def test_empty_list_returns_empty(self):
        result = apply_interaction_effects([])
        assert result == []

    def test_no_interactions_passthrough(self, building, normalized, portfolio):
        ecm1 = _make_ecm(ecm_id="TST-P1", name="LED")
        ecm2 = _make_ecm(ecm_id="TST-P2", name="Occ sensor")
        result = apply_interaction_effects([
            _apply(ecm1, building, normalized, portfolio),
            _apply(ecm2, building, normalized, portfolio),
        ])
        assert len(result) == 2


# ---------------------------------------------------------------------------
# check_prerequisites
# ---------------------------------------------------------------------------

class TestCheckPrerequisites:
    def test_no_warnings_when_all_present(self, building, normalized, portfolio):
        ecm_bas = _make_ecm(ecm_id="CTL-001", name="BAS upgrade")
        ecm_ai  = _make_ecm(
            ecm_id="CTL-010", name="AI setpoint",
            prerequisite_ecms=["CTL-001"],
        )
        applied = [
            _apply(ecm_bas, building, normalized, portfolio),
            _apply(ecm_ai,  building, normalized, portfolio),
        ]
        db = [ecm_bas, ecm_ai]
        warnings = check_prerequisites(applied, db)
        assert warnings == []

    def test_warning_when_prereq_missing(self, building, normalized, portfolio):
        ecm_ai = _make_ecm(
            ecm_id="CTL-010", name="AI setpoint",
            prerequisite_ecms=["CTL-001"],
        )
        ecm_bas = ECMRecord(
            ecm_id="CTL-001", name="BAS upgrade", description="BAS",
            domain="Controls/BAS", sub_domain="BAS",
            applicable_building_types=list(BuildingType),
        )
        applied = [_apply(ecm_ai, building, normalized, portfolio)]
        warnings = check_prerequisites(applied, [ecm_bas, ecm_ai])
        assert len(warnings) == 1
        assert "CTL-001" in warnings[0] or "BAS" in warnings[0]

    def test_no_prereqs_no_warnings(self, building, normalized, portfolio):
        ecm = _make_ecm(ecm_id="LTG-001", name="LED")
        applied = [_apply(ecm, building, normalized, portfolio)]
        warnings = check_prerequisites(applied, [ecm])
        assert warnings == []


# ---------------------------------------------------------------------------
# Integration: real ECM database with interaction groups
# ---------------------------------------------------------------------------

class TestRealDatabaseInteractions:
    @pytest.fixture(scope="class")
    def ecm_db(self):
        return load_ecm_database()

    def test_heat_pump_exclusive_group_exists(self, ecm_db):
        exclusive = [
            e for e in ecm_db
            if e.interaction_group == "heat_pump_type"
            and e.interaction_type == "exclusive"
        ]
        assert len(exclusive) >= 2

    def test_chiller_plant_diminishing_group_exists(self, ecm_db):
        dim = [
            e for e in ecm_db
            if e.interaction_group == "chiller_plant"
            and e.interaction_type == "diminishing"
        ]
        assert len(dim) >= 2

    def test_exclusive_group_pruned_on_apply(self, ecm_db):
        building = _make_building()
        portfolio = _make_portfolio(building)
        normalized = normalize_building(building, electricity_ef=0.322)

        hp_ecms = [
            e for e in ecm_db
            if e.interaction_group == "heat_pump_type"
            and e.interaction_type == "exclusive"
        ][:2]

        applied = [_apply(e, building, normalized, portfolio) for e in hp_ecms]
        result  = apply_interaction_effects(applied)
        assert len(result) == 1
