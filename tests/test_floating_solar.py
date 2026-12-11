"""Floating solar is considered only where the user confirms a pond."""
from dataclasses import replace

import pytest

from src import decision_record as dr
from src.ecm_database import filter_ecms, load_ecm_database
from src.models import BudgetTier, BuildingProfile, BuildingType, ClimateZone
from src.portfolio_csv import parse_portfolio_csv

ECMS = load_ecm_database()


def _building(**kw):
    return BuildingProfile(**{**dict(
        name="HQ", building_type=BuildingType.OFFICE, climate_zone=ClimateZone.CZ_4A, state="Pennsylvania",
        city="Philadelphia", zip_code="19103", gross_area_sf=100_000, electricity_kwh=2_000_000,
        natural_gas_therms=45_000, budget_tier=BudgetTier.AGGRESSIVE), **kw})


def _ids(b):
    return {e.ecm_id for e in filter_ecms(b, ECMS)}


@pytest.mark.parametrize("bt", [BuildingType.OFFICE, BuildingType.INDUSTRIAL, BuildingType.GOVERNMENT])
def test_needs_a_confirmed_pond_and_changes_nothing_else(bt):
    b = _building(building_type=bt)
    assert "REN-016" not in _ids(b)
    assert _ids(replace(b, has_solar_pond=True)) - _ids(b) == {"REN-016"}
    assert _ids(b) <= _ids(replace(b, has_solar_pond=True))


def test_old_saved_inputs_mean_not_confirmed():
    saved = dr.encode(_building(has_solar_pond=True))
    assert dr.decode(saved).has_solar_pond is True
    del saved["fields"]["has_solar_pond"]           # as saved before the input existed
    assert dr.decode(saved).has_solar_pond is False


@pytest.mark.parametrize("cell,want", [("yes", True), ("no", False), ("", False)])
def test_csv(cell, want):
    res = parse_portfolio_csv(f"name,type,state,zip,area_sf,elec_kwh,has_pond\nA,office,PA,19103,5000,9000,{cell}\n")
    assert not res.errors and res.buildings[0].has_solar_pond is want


def test_csv_without_the_column():
    res = parse_portfolio_csv("name,type,state,zip,area_sf,elec_kwh\nA,office,PA,19103,5000,9000\n")
    assert res.buildings[0].has_solar_pond is False


def test_form():
    pytest.importorskip("streamlit")
    from tests.test_decision_record import _app
    at = _app()
    for tick in (False, True):
        at.session_state["step"] = 0
        at.run()
        at.checkbox(key="bld_pond").set_value(tick).run()
        at.session_state["step"] = 1
        at.run()
        at.button(key="btn_analyze").click().run()
        assert not at.exception, at.exception
        rm = at.session_state["roadmap"]
        assert rm.portfolio.buildings[0].has_solar_pond is tick
        text = str(dr.make_scenario(rm, dr.FULL, "x")["assumptions"])
        assert ("floating solar not considered" in text) is not tick
