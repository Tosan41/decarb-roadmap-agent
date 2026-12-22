"""European workflow: separate heating and cooling fields, and measure eligibility by system.

The US workflow keeps its single "HVAC type" dropdown (views/decarb_roadmap.py, _HVAC_MAP).
"""

from datetime import date

import pytest

import app_de_ui as de_ui
import app_eu_ui as eu_ui
from src.de.ecm_database import load_german_ecm_database
from src.de.engine import apply_measure, initial_state, select_measures
from src.de.models import GermanBuilding, HeatingSystem, WaermeplanPathway
from src.de.normalization import carrier_totals, end_use_by_carrier, normalize_german_building
from src.de.pipeline import run_german_analysis
from src.de.portfolio_csv import parse_german_portfolio_csv
from src.models import BudgetTier, BuildingType, Locale, PortfolioInput

AS_OF = date(2026, 10, 8)
COOLING = {"ECM-DE-K01", "ECM-DE-K02", "ECM-DE-E05", "ECM-DE-V02"}
REPLACEMENT = {"ECM-DE-H05", "ECM-DE-H06", "ECM-DE-H07", "ECM-DE-H08"}
HYDRONIC = {"ECM-DE-H01", "ECM-DE-H02", "ECM-DE-H03", "ECM-DE-H09"}


def _id(s):
    return f"ECM-DE-{s}"


def site(**kw) -> GermanBuilding:
    base = dict(name="Munich Office", building_type=BuildingType.OFFICE, plz="80331",
                city="München", din_zone=13, area_m2=1500, num_floors=3, year_built=1985,
                electricity_kwh=60_000, heating_system=HeatingSystem.GAS_BOILER,
                heating_fuel_kwh=165_000, boiler_age_years=25,
                waermeplan_pathway=WaermeplanPathway.HEAT_PUMP)
    base.update(kw)
    return GermanBuilding(**base)


def electric(**kw) -> GermanBuilding:
    return site(heating_system=HeatingSystem.ELECTRIC_RESISTANCE, electricity_kwh=200_000,
                heating_fuel_kwh=140_000, **kw)


def run(*buildings):
    return run_german_analysis(PortfolioInput(client_name="T", buildings=list(buildings),
                                              base_year=2025, target_year=2035,
                                              locale=Locale.DE), as_of=AS_OF)


def ids(rm):
    return {a.ecm.ecm_id for a in rm.all_ecms}


@pytest.fixture(scope="module")
def db():
    return load_german_ecm_database()


def picked(b, db):
    return set(select_measures(b, db).selected)


# ---------------------------------------------------------------------------
# Form fields (European workflow only)
# ---------------------------------------------------------------------------

class TestFormFields:
    def test_heating_options_as_specified(self):
        assert de_ui.HEATING_CATEGORIES == [
            "Gas/oil boiler (Gaskessel/Ölkessel)", "District heating (Fernwärme)",
            "Heat pump — air-source (Luft-Wärmepumpe)",
            "Heat pump — ground-source (Sole-Wärmepumpe)",
            "Electric resistance (Elektroheizung)", "Other / mixed", "Don't know"]

    def test_cooling_options_default_none(self):
        assert de_ui.COOLING_LABELS == ["None", "Split / multi-split AC", "Chiller (central)",
                                        "VRF system", "Fan coil units", "Other", "Don't know"]
        assert de_ui.DE_DEFAULTS["de_cooling_sys"] == "None"
        assert eu_ui.EU_DEFAULTS["eu_cooling_sys"] == "None"

    def test_no_rooftop_units_in_european_options(self):
        opts = de_ui.HEATING_CATEGORIES + de_ui.COOLING_LABELS + de_ui.BOILER_TYPES
        assert not any("rooftop" in o.lower() or "RTU" in o for o in opts)

    def test_munich_demo_defaults_gas_boiler_no_cooling(self):
        S = dict(de_ui.DE_DEFAULTS)
        assert S["de_heat_cat"] == de_ui.HEAT_BOILER
        assert de_ui.heating_from_state(S, "de") == HeatingSystem.GAS_BOILER
        b = de_ui.build_german_building(S, BudgetTier.MODERATE)
        assert b.heating_system == HeatingSystem.GAS_BOILER
        assert b.cooling_system == "none" and not b.has_mechanical_cooling
        assert b.heating_system_basis == "stated" and b.input_assumptions == []

    @pytest.mark.parametrize("cat, extra, system", [
        (de_ui.HEAT_DH, {}, HeatingSystem.DISTRICT_HEATING),
        (de_ui.HEAT_HP_AIR, {}, HeatingSystem.HEAT_PUMP),
        (de_ui.HEAT_HP_GROUND, {}, HeatingSystem.HEAT_PUMP),
        (de_ui.HEAT_ELECTRIC, {}, HeatingSystem.ELECTRIC_RESISTANCE),
        (de_ui.HEAT_BOILER, {"de_boiler": HeatingSystem.OIL_BOILER.value}, HeatingSystem.OIL_BOILER),
        (de_ui.HEAT_UNKNOWN, {"de_main_fuel": "Heating oil"}, HeatingSystem.OIL_BOILER),
        (de_ui.HEAT_OTHER, {"de_main_fuel": "District heating"}, HeatingSystem.DISTRICT_HEATING),
    ])
    def test_category_maps_to_model(self, cat, extra, system):
        S = {"de_heat_cat": cat, **extra}
        assert de_ui.heating_from_state(S, "de") == system

    def test_heat_pump_source_and_basis_recorded(self):
        assert de_ui.heating_details({"de_heat_cat": de_ui.HEAT_HP_GROUND}, "de") == \
            {"heating_system_basis": "stated", "heat_pump_source": "ground"}
        assert de_ui.heating_details({"de_heat_cat": de_ui.HEAT_UNKNOWN}, "de")[
            "heating_system_basis"] == "unknown"

    def test_electric_heating_validation(self):
        e = HeatingSystem.ELECTRIC_RESISTANCE
        assert de_ui.heating_energy_errors(e, 100_000, 0)
        assert de_ui.heating_energy_errors(e, 100_000, 150_000)    # exceeds the total
        assert de_ui.heating_energy_errors(e, 100_000, 60_000) == []
        assert de_ui.heating_energy_errors(HeatingSystem.HEAT_PUMP, 100_000, 0) == []

    def test_eu_screening_form_uses_same_fields(self):
        S = dict(eu_ui.EU_DEFAULTS, eu_heat_cat=de_ui.HEAT_ELECTRIC,
                 eu_cooling_sys="Chiller (central)")
        assert de_ui.heating_from_state(S, "eu") == HeatingSystem.ELECTRIC_RESISTANCE
        assert de_ui.cooling_code(S, "eu") == "chiller"

    def test_us_workflow_keeps_single_hvac_dropdown(self):
        import app_roadmap_form
        src = open("views/decarb_roadmap.py", encoding="utf-8").read()
        assert app_roadmap_form.HVAC_MAP["Rooftop units (RTU)"] == "RTU" and 'key="bld_hvac_type"' in src


# ---------------------------------------------------------------------------
# Cooling
# ---------------------------------------------------------------------------

class TestCooling:
    def test_none_overrides_flag(self):
        b = site(cooling_system="none", has_mechanical_cooling=True, cooling_system_age_years=20)
        assert not b.has_mechanical_cooling and b.cooling_system_age_years == 0

    def test_invalid_cooling_code(self):
        with pytest.raises(ValueError):
            site(cooling_system="rtu")

    def test_no_cooling_measures_when_none(self, db):
        assert not picked(site(cooling_system="none"), db) & COOLING
        assert not picked(site(building_type=BuildingType.DATA_CENTER, cooling_system="none"), db) & COOLING

    @pytest.mark.parametrize("code", ["split", "chiller", "vrf", "fan_coil", "other"])
    def test_existing_cooling_enables_cooling_measures(self, db, code):
        assert _id("K01") in picked(site(cooling_system=code), db)

    def test_unknown_cooling_depends_on_building_type(self, db):
        office = site(cooling_system="unknown")
        assert not office.has_mechanical_cooling and not picked(office, db) & COOLING
        for bt in (BuildingType.DATA_CENTER, BuildingType.HEALTHCARE):
            b = site(building_type=bt, cooling_system="unknown")
            assert b.has_mechanical_cooling and _id("K01") in picked(b, db)
            assert any("usually have mechanical cooling" in a for a in b.input_assumptions)

    def test_legacy_flag_still_works(self, db):
        assert _id("K01") in picked(site(has_mechanical_cooling=True), db)
        assert site(has_mechanical_cooling=True).cooling_system is None


# ---------------------------------------------------------------------------
# Heating system → measure eligibility
# ---------------------------------------------------------------------------

class TestHeatingEligibility:
    def test_gas_boiler_gets_heat_pump(self, db):
        sel = picked(site(), db)
        assert _id("H06") in sel and _id("H02") in sel

    def test_district_heating_no_replacement_but_envelope_and_controls(self, db):
        sel = picked(site(heating_system=HeatingSystem.DISTRICT_HEATING), db)
        assert not sel & REPLACEMENT and _id("H04") not in sel
        assert {_id("E01"), _id("A01"), _id("F01")} <= sel

    def test_heat_pump_no_upgrade_but_controls_and_envelope(self, db):
        b = site(heating_system=HeatingSystem.HEAT_PUMP, heating_fuel_kwh=0,
                 heat_pump_source="ground")
        sel = picked(b, db)
        assert not sel & REPLACEMENT
        assert {_id("E01"), _id("A01")} <= sel

    def test_electric_resistance_gets_heat_pump_without_hydronic_measures(self, db):
        s = select_measures(electric(), db)
        assert _id("H06") in s.selected
        assert not set(s.selected) & HYDRONIC and _id("H04") not in s.selected
        assert any("no water-based heat distribution" in n for n in s.notes)

    def test_hydronic_buildings_unchanged(self, db):
        assert {_id("H01"), _id("H02"), _id("H03")} <= picked(site(), db)

    def test_invalid_heat_pump_source(self):
        with pytest.raises(ValueError):
            site(heat_pump_source="water")


# ---------------------------------------------------------------------------
# Electric resistance physics
# ---------------------------------------------------------------------------

class TestElectricResistance:
    def test_baseline_keeps_total_electricity(self):
        b = electric()
        tot = carrier_totals(end_use_by_carrier(b))
        assert tot == pytest.approx({"electricity": 200_000})
        eu = end_use_by_carrier(b)
        assert sum(eu["heating"].values()) + sum(eu["dhw"].values()) == pytest.approx(140_000)

    def test_heating_must_fit_in_total(self):
        with pytest.raises(ValueError):
            site(heating_system=HeatingSystem.ELECTRIC_RESISTANCE, electricity_kwh=50_000,
                 heating_fuel_kwh=60_000)

    def test_heat_pump_saves_electricity_at_scop(self, db):
        b = electric()
        norm = normalize_german_building(b, 2025)
        h06 = next(e for e in db if e.ecm_id == _id("H06"))
        res = apply_measure(h06, b, initial_state(norm.end_use_kwh, b), True)
        # 140,000 kWh of resistance heat → 140,000 / SCOP 3.0 kWh of heat-pump electricity
        assert res.delta_kwh["electricity"] == pytest.approx(140_000 * (1 - 1 / 3.0), rel=1e-6)
        assert set(res.delta_kwh) == {"electricity"}
        assert res.quantity > 0 and res.installed_cost >= 15_000

    def test_roadmap(self):
        rm = run(electric(name="Elektro"))
        assert _id("H06") in ids(rm)
        h06 = next(a for a in rm.all_ecms if a.ecm.ecm_id == _id("H06"))
        assert h06.scope1_co2_savings_tons == pytest.approx(0, abs=1e-9)
        assert h06.annual_co2_savings_tons > 0
        d = rm.locale_details["buildings"][0]
        assert any("Heizstrom" in a for a in d["assumptions"])

    def test_gas_boiler_numbers_unchanged(self):
        """The new state flag must not change hydronic sites."""
        rm = run(site())
        assert round(rm.total_co2_reduction_tons, 2) == round(
            run(site(cooling_system="none")).total_co2_reduction_tons, 2)


# ---------------------------------------------------------------------------
# Labelled assumptions
# ---------------------------------------------------------------------------

class TestAssumptions:
    def test_unknown_heating_is_labelled(self):
        rm = run(site(heating_system_basis="unknown"))
        a = rm.locale_details["buildings"][0]["assumptions"]
        assert any("'Don't know'" in x and "assumption" in x for x in a)

    def test_stated_inputs_add_no_assumptions(self):
        assert run(site()).locale_details["buildings"][0]["assumptions"] == []


# ---------------------------------------------------------------------------
# CSV
# ---------------------------------------------------------------------------

HEADER = "name,type,plz,area_m2,elec_kwh,heating_system,heating_kwh,cooling,cooling_system\n"


class TestCsv:
    def test_new_values(self):
        r = parse_german_portfolio_csv(HEADER + "A,office,80331,1500,200000,electric,140000,,none\n"
                                       "B,office,80331,1500,90000,heat_pump_ground,,,chiller\n"
                                       "C,data_center,80331,1500,90000,gas,1000,,unknown\n")
        assert not r.errors, r.errors
        a, b, c = r.buildings
        assert a.heating_system == HeatingSystem.ELECTRIC_RESISTANCE and not a.has_mechanical_cooling
        assert b.heat_pump_source == "ground" and b.has_mechanical_cooling
        assert c.has_mechanical_cooling and c.cooling_system == "unknown"

    def test_legacy_cooling_column_unchanged(self):
        r = parse_german_portfolio_csv(HEADER + "A,office,80331,1500,60000,gas,165000,yes,\n")
        assert not r.errors and r.buildings[0].has_mechanical_cooling
        assert r.buildings[0].cooling_system is None

    def test_electric_heating_over_total_is_row_error(self):
        r = parse_german_portfolio_csv(HEADER + "A,office,80331,1500,50000,electric,60000,,\n")
        assert r.errors and not r.buildings

    def test_bad_cooling_value(self):
        r = parse_german_portfolio_csv(HEADER + "A,office,80331,1500,60000,gas,165000,,rtu\n")
        assert any(e.column == "cooling_system" for e in r.errors)

    def test_europe_template_loads(self):
        data = open("examples/portfolio_template_europe.csv", "rb").read()
        r = parse_german_portfolio_csv(data)
        assert not r.errors and all(b.cooling_system == "none" for b in r.buildings)
