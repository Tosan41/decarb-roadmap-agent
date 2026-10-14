"""US energy accounting: savings add up, are fuel-consistent and priced on real quantities."""

import json
import subprocess
import sys
from pathlib import Path

import pytest

from src.egrid import EGRID_SUBREGIONS, STATE_TO_SUBREGION
from src.models import BudgetTier, BuildingProfile, BuildingType, ClimateZone, PortfolioInput
from src.orchestrator import run_decarb_analysis

ROOT = Path(__file__).parent.parent


def bld(**kw):
    base = dict(name="HQ", building_type=BuildingType.OFFICE, climate_zone=ClimateZone.CZ_4A,
                state="Pennsylvania", city="Philadelphia", zip_code="19103", gross_area_sf=150_000,
                num_floors=8, electricity_kwh=2_400_000, natural_gas_therms=45_000,
                electricity_rate=0.12, gas_rate=1.15, demand_charge=18.0, peak_demand_kw=650.0,
                hvac_type="chiller", hvac_age_years=22, lighting_type="mixed",
                budget_tier=BudgetTier.DEEP_RETROFIT)
    base.update(kw)
    return BuildingProfile(**base)


def run(**kw):
    elec = kw.pop("include_electrification", True)
    return run_decarb_analysis(PortfolioInput(client_name="T", buildings=[bld(**kw)],
                                              include_electrification=elec))


@pytest.fixture(scope="module")
def deep():
    return run()


# Every building type at deep-retrofit budget: the portfolio can never save more
# energy or CO₂ than it uses/emits.
@pytest.mark.parametrize("btype", list(BuildingType))
def test_savings_never_exceed_baseline(btype):
    rm = run(building_type=btype, natural_gas_therms=30_000)
    b, n = rm.portfolio.buildings[0], rm.normalized_buildings[0]
    therms = sum(e.gas_therms_saved for e in rm.all_ecms)
    kwh_net = sum(e.elec_kwh_saved for e in rm.all_ecms)
    assert therms <= b.natural_gas_therms + 1
    assert kwh_net <= b.electricity_kwh + 1
    assert sum(e.annual_energy_savings_kbtu for e in rm.all_ecms) <= n.total_kbtu
    assert sum(e.annual_co2_savings_tons for e in rm.all_ecms) <= n.total_co2_tons + 0.1
    assert rm.total_co2_reduction_pct <= 100


def test_co2_is_fuel_specific(deep):
    ef = EGRID_SUBREGIONS[STATE_TO_SUBREGION["Pennsylvania"]]["ef"]
    for e in deep.all_ecms:
        assert e.scope1_co2_savings_tons == pytest.approx(e.gas_therms_saved * 0.00531, abs=0.02)
        assert e.scope2_co2_savings_tons == pytest.approx(e.elec_kwh_saved / 1000 * ef, abs=0.02)


def test_heat_pump_converts_gas_to_electricity(deep):
    hp = [e for e in deep.all_ecms if e.ecm.model == "convert" and e.ecm.affected_end_use == "Heating"]
    assert len(hp) == 1                                   # exclusive group: one heat pump
    e = hp[0]
    assert e.gas_therms_saved > 0 and e.elec_kwh_saved < 0  # removes gas, adds electricity
    # Added electricity = removed heat at COP ~2.5 (0.85 boiler → ratio 0.34, CZ 4A × 0.95)
    ratio = -e.elec_kwh_saved * 3.412 / (e.gas_therms_saved * 100)
    assert 0.25 < ratio < 0.45


def test_electrification_toggle_removes_conversions():
    rm = run(include_electrification=False)
    assert not [e for e in rm.all_ecms if e.ecm.model == "convert"]


def test_niche_measures_limited_to_their_segment(deep):
    rm = run(budget_tier=BudgetTier.MODERATE)
    lighting_kwh = 2_400_000 * 0.4                       # generous upper bound on lighting
    for e in rm.all_ecms:
        if e.ecm.ecm_id in ("LTG-012", "LTG-018"):        # exit/emergency lighting = 2%
            assert e.elec_kwh_saved < 0.02 * lighting_kwh


def test_excluded_measures_never_recommended(deep):
    db = json.loads((ROOT / "data" / "ecm_database.json").read_text())["measures"]
    excluded = {m["ecm_id"] for m in db if m["model"] == "exclude"}
    assert {"CHP-001", "REN-003", "ELC-004"} <= excluded
    assert not excluded & {e.ecm.ecm_id for e in deep.all_ecms}


def test_measures_pay_back_within_life(deep):
    for e in deep.all_ecms:
        if e.ecm.model != "convert":
            assert e.simple_payback_years <= e.ecm.useful_life_years


def test_quantities_are_physical(deep):
    from src.financial_engine import _unit_quantity, envelope_areas
    from src.ecm_database import load_ecm_database
    b = bld()
    geo = envelope_areas(b)
    assert geo["window"] < geo["wall"] < b.gross_area_sf and geo["roof"] == b.gross_area_sf / 8
    db = {e.ecm_id: e for e in load_ecm_database()}
    assert _unit_quantity(db["ENV-004"], b) == pytest.approx(geo["window"])   # window film
    assert _unit_quantity(db["PLG-001"], b) == 750                             # 5 strips / 1,000 sf
    assert _unit_quantity(db["LTG-012"], b) == pytest.approx(30)               # exit signs
    pv = [e for e in deep.all_ecms if e.ecm.ecm_id == "REN-001"]
    if pv:   # sized from delivered kWh, within the usable roof
        assert pv[0].quantity == pytest.approx(pv[0].elec_kwh_saved / 1.3, rel=0.01)
        assert pv[0].quantity <= geo["roof"] * 9.0 + 1


def test_generator_matches_json(tmp_path):
    before = (ROOT / "data" / "ecm_database.json").read_text()
    subprocess.run([sys.executable, str(ROOT / "data" / "generate_ecm_db.py")], check=True,
                   capture_output=True)
    assert json.loads((ROOT / "data" / "ecm_database.json").read_text()) == json.loads(before)
