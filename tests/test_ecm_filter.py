"""Unit tests for ECM database loader and filter engine (Section 4.3)."""
import pytest
from src.models import BuildingProfile, BuildingType, BudgetTier, ClimateZone
from src.ecm_database import load_ecm_database, filter_ecms


@pytest.fixture(scope="module")
def ecm_db():
    return load_ecm_database()


@pytest.fixture
def office_cz4a():
    return BuildingProfile(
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


@pytest.fixture
def warehouse_cz5a():
    return BuildingProfile(
        name="NE Warehouse",
        building_type=BuildingType.WAREHOUSE,
        climate_zone=ClimateZone.CZ_5A,
        state="Massachusetts",
        city="Woburn",
        zip_code="01801",
        gross_area_sf=200_000,
        electricity_kwh=800_000,
        natural_gas_therms=120_000,
        electricity_rate=0.22,
        gas_rate=1.40,
        hvac_type="RTU",
        hvac_age_years=18,
        lighting_type="HID",
        budget_tier=BudgetTier.AGGRESSIVE,
    )


@pytest.fixture
def data_center():
    return BuildingProfile(
        name="Colocation DC",
        building_type=BuildingType.DATA_CENTER,
        climate_zone=ClimateZone.CZ_4A,
        state="New Jersey",
        city="Parsippany",
        zip_code="07054",
        gross_area_sf=35_000,
        electricity_kwh=8_500_000,
        natural_gas_therms=5_000,
        electricity_rate=0.10,
        gas_rate=1.10,
        demand_charge=15.0,
        peak_demand_kw=2_200.0,
        hvac_type="chiller",
        hvac_age_years=14,
        lighting_type="LED",
        has_bms=True,
        budget_tier=BudgetTier.AGGRESSIVE,
    )


# ---------------------------------------------------------------------------
# Database loading
# ---------------------------------------------------------------------------

class TestDatabaseLoading:
    def test_loads_successfully(self, ecm_db):
        assert len(ecm_db) == 251

    def test_all_have_required_fields(self, ecm_db):
        for ecm in ecm_db:
            assert ecm.ecm_id, f"Missing ecm_id: {ecm}"
            assert ecm.name
            assert ecm.domain
            assert ecm.applicable_building_types

    def test_ecm_ids_unique(self, ecm_db):
        ids = [e.ecm_id for e in ecm_db]
        assert len(ids) == len(set(ids)), "Duplicate ECM IDs found"

    def test_domains_represented(self, ecm_db):
        domains = {e.domain for e in ecm_db}
        expected = {
            "Lighting", "HVAC", "Envelope", "Controls/BAS", "Plug loads",
            "Renewables", "Process/industrial", "Water/DHW", "Motors & drives",
            "Refrigeration", "Compressed air", "CHP/cogen", "Steam", "Electrification",
        }
        assert expected == domains

    def test_lighting_count(self, ecm_db):
        ltg = [e for e in ecm_db if e.domain == "Lighting"]
        assert len(ltg) == 22

    def test_hvac_count(self, ecm_db):
        hvc = [e for e in ecm_db if e.domain == "HVAC"]
        assert len(hvc) == 45

    def test_fuel_types_are_enums(self, ecm_db):
        from src.models import FuelType
        for ecm in ecm_db:
            assert isinstance(ecm.savings_fuel, FuelType)

    def test_building_types_are_enums(self, ecm_db):
        from src.models import BuildingType
        for ecm in ecm_db:
            for bt in ecm.applicable_building_types:
                assert isinstance(bt, BuildingType)

    def test_climate_zones_are_enums(self, ecm_db):
        from src.models import ClimateZone
        for ecm in ecm_db:
            for cz in ecm.applicable_climate_zones:
                assert isinstance(cz, ClimateZone)

    def test_sequence_priorities_in_range(self, ecm_db):
        for ecm in ecm_db:
            assert 1 <= ecm.sequence_priority <= 100, \
                f"{ecm.ecm_id} has out-of-range priority {ecm.sequence_priority}"

    def test_savings_pct_ordered(self, ecm_db):
        for ecm in ecm_db:
            if ecm.savings_pct_high > 0:
                assert ecm.savings_pct_low <= ecm.savings_pct_mid <= ecm.savings_pct_high, \
                    f"{ecm.ecm_id} savings range is inconsistent"


# ---------------------------------------------------------------------------
# ECM filter — office building
# ---------------------------------------------------------------------------

class TestOfficeFiltering:
    def test_returns_list(self, ecm_db, office_cz4a):
        result = filter_ecms(office_cz4a, ecm_db)
        assert isinstance(result, list)
        assert len(result) > 0

    def test_sorted_by_priority(self, ecm_db, office_cz4a):
        result = filter_ecms(office_cz4a, ecm_db)
        priorities = [e.sequence_priority for e in result]
        assert priorities == sorted(priorities)

    def test_led_retrofit_included(self, ecm_db, office_cz4a):
        result = filter_ecms(office_cz4a, ecm_db)
        ids = {e.ecm_id for e in result}
        assert "LTG-001" in ids

    def test_no_industrial_ecms(self, ecm_db, office_cz4a):
        result = filter_ecms(office_cz4a, ecm_db)
        for ecm in result:
            assert BuildingType.OFFICE in ecm.applicable_building_types, \
                f"{ecm.ecm_id} should not apply to Office"

    def test_moderate_budget_excludes_high_cost(self, ecm_db, office_cz4a):
        result = filter_ecms(office_cz4a, ecm_db, budget_tier=BudgetTier.MODERATE)
        for ecm in result:
            assert ecm.cost_tier in ("Low", "Medium"), \
                f"{ecm.ecm_id} (cost_tier={ecm.cost_tier}) should be excluded by Moderate budget"

    def test_aggressive_budget_includes_high_cost(self, ecm_db, office_cz4a):
        result = filter_ecms(office_cz4a, ecm_db, budget_tier=BudgetTier.AGGRESSIVE)
        cost_tiers = {e.cost_tier for e in result}
        assert "High" in cost_tiers

    def test_deep_retrofit_includes_very_high(self, ecm_db, office_cz4a):
        result = filter_ecms(office_cz4a, ecm_db, budget_tier=BudgetTier.DEEP_RETROFIT)
        cost_tiers = {e.cost_tier for e in result}
        assert "Very high" in cost_tiers

    def test_led_excluded_if_already_led(self, ecm_db, office_cz4a):
        office_cz4a.lighting_type = "LED"
        result = filter_ecms(office_cz4a, ecm_db)
        ids = {e.ecm_id for e in result}
        assert "LTG-001" not in ids
        # restore for other tests
        office_cz4a.lighting_type = "mixed"

    def test_renewables_toggle(self, ecm_db, office_cz4a):
        with_re = filter_ecms(office_cz4a, ecm_db, include_renewables=True)
        without_re = filter_ecms(office_cz4a, ecm_db, include_renewables=False)
        re_ids = {e.ecm_id for e in with_re if e.domain == "Renewables"}
        assert len(re_ids) > 0
        for ecm in without_re:
            assert ecm.domain != "Renewables"

    def test_electrification_toggle(self, ecm_db, office_cz4a):
        without_elec = filter_ecms(office_cz4a, ecm_db, include_electrification=False)
        for ecm in without_elec:
            assert ecm.domain != "Electrification"


# ---------------------------------------------------------------------------
# ECM filter — warehouse
# ---------------------------------------------------------------------------

class TestWarehouseFiltering:
    def test_high_bay_led_included(self, ecm_db, warehouse_cz5a):
        result = filter_ecms(warehouse_cz5a, ecm_db)
        ids = {e.ecm_id for e in result}
        assert "LTG-003" in ids

    def test_chiller_ecms_excluded(self, ecm_db, warehouse_cz5a):
        result = filter_ecms(warehouse_cz5a, ecm_db)
        ids = {e.ecm_id for e in result}
        # Chiller ECMs don't apply to warehouses
        assert "HVC-001" not in ids

    def test_compressed_air_included(self, ecm_db, warehouse_cz5a):
        result = filter_ecms(warehouse_cz5a, ecm_db)
        domains = {e.domain for e in result}
        # Warehouse has industrial processes
        assert "Motors & drives" in domains


# ---------------------------------------------------------------------------
# ECM filter — data center
# ---------------------------------------------------------------------------

class TestDataCenterFiltering:
    def test_dc_specific_ecms_included(self, ecm_db, data_center):
        result = filter_ecms(data_center, ecm_db)
        ids = {e.ecm_id for e in result}
        assert "HVC-016" in ids  # hot/cold aisle containment
        assert "HVC-017" in ids  # free cooling

    def test_led_excluded_already_led(self, ecm_db, data_center):
        result = filter_ecms(data_center, ecm_db)
        ids = {e.ecm_id for e in result}
        assert "LTG-001" not in ids  # lighting_type="LED"

    def test_plug_load_virtualization(self, ecm_db, data_center):
        result = filter_ecms(data_center, ecm_db)
        ids = {e.ecm_id for e in result}
        assert "PLG-003" in ids  # server virtualization


# ---------------------------------------------------------------------------
# Climate zone filtering
# ---------------------------------------------------------------------------

class TestClimateZoneFiltering:
    def test_climate_restricted_ecm_excluded(self, ecm_db):
        """HVC-031 (evaporative pre-cooling) only applies in dry climates."""
        humid_office = BuildingProfile(
            name="Atlanta Office", building_type=BuildingType.OFFICE,
            climate_zone=ClimateZone.CZ_2A,  # hot, humid — NOT in HVC-031's cz list
            state="Georgia", city="Atlanta", zip_code="30303",
            gross_area_sf=50_000,
            electricity_kwh=900_000, natural_gas_therms=8_000,
            budget_tier=BudgetTier.DEEP_RETROFIT,
        )
        result = filter_ecms(humid_office, ecm_db)
        ids = {e.ecm_id for e in result}
        assert "HVC-031" not in ids

    def test_climate_restricted_ecm_included(self, ecm_db):
        """HVC-031 should be included for Phoenix (dry climate CZ_2B)."""
        phoenix_office = BuildingProfile(
            name="Phoenix Office", building_type=BuildingType.OFFICE,
            climate_zone=ClimateZone.CZ_2B,
            state="Arizona", city="Phoenix", zip_code="85001",
            gross_area_sf=50_000,
            electricity_kwh=900_000, natural_gas_therms=5_000,
            budget_tier=BudgetTier.DEEP_RETROFIT,
        )
        result = filter_ecms(phoenix_office, ecm_db)
        ids = {e.ecm_id for e in result}
        assert "HVC-031" in ids
