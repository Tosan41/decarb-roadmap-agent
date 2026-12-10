"""German gas: billed (gross, Hs) kWh × the EBeV 2030 Annex 2 factor, converted exactly once."""
from dataclasses import replace
from datetime import date

import pytest

from src import carbon
from src.de.constants import EF_GAS_HS
from src.de.normalization import normalize_german_building
from src.de.pipeline import run_german_analysis
from src.procurement_handoff import build_handoff
from src.scenario import scenario_record
from tests.test_de_locale import munich, portfolio

AS_OF = date(2026, 12, 10)


def _run(**b):
    return run_german_analysis(portfolio(munich(**b), capital_budget=50_000), as_of=AS_OF)


def test_100_000_billed_kwh_is_18_14_t():
    n = normalize_german_building(munich(heating_fuel_kwh=100_000), 2025)
    assert n.scope1_co2_tons == pytest.approx(100_000 * 3.2508 * 0.0558 / 1000, abs=0.005)
    assert 100_000 * EF_GAS_HS / 1000 == pytest.approx(18.139464)
    # the annex: 3.2508 = 3.6 × 0.903, so gross × 0.1814 = net × 0.20088
    assert EF_GAS_HS == pytest.approx(0.903 * 3.6 * 0.0558)


def test_net_and_gross_inputs_for_the_same_fuel_match():
    gross = _run(heating_fuel_kwh=100_000)
    net = _run(heating_fuel_kwh=90_300, gas_input_basis="net")
    b = net.portfolio.buildings[0]
    assert b.heating_fuel_kwh == pytest.approx(100_000) and b.heating_fuel_kwh_entered == 90_300
    assert gross.baseline_scope1_tons == net.baseline_scope1_tons
    assert carbon.full_case(gross).to_dict() == pytest.approx(carbon.full_case(net).to_dict())
    h = [build_handoff(r, "full_roadmap")["totals"]["net_grid_demand_kwh"] for r in (gross, net)]
    assert h[0] == pytest.approx(h[1])


def test_conversion_happens_once():
    b = munich(heating_fuel_kwh=90_300, gas_input_basis="net")
    assert replace(replace(b, num_floors=4), num_floors=5).heating_fuel_kwh == pytest.approx(100_000)


def test_basis_only_affects_gas():
    from src.de.models import HeatingSystem
    assert munich(heating_system=HeatingSystem.OIL_BOILER, gas_input_basis="net").heating_fuel_kwh == 165_000


def test_factor_changes_gas_emissions_only(monkeypatch):
    """Fixed measures: energy, gross capex and MWh stay; only gas CO₂ and its cost move."""
    from src.de import constants
    new = _run()
    views = (("full_roadmap", carbon.full_case, lambda r: r.all_ecms),
             ("funded_package", carbon.funded_case, lambda r: r.funded_package.funded_measures))
    cases = {v: case(new).to_dict() for v, case, _ in views}   # before the factor is patched
    monkeypatch.setitem(constants.EF_KG_PER_KWH, "natural_gas", 0.201)
    old = _run()
    for view, case, ms in views:
        assert sorted(a.ecm.ecm_id for a in ms(new)) == sorted(a.ecm.ecm_id for a in ms(old))
        a, b = cases[view], case(old).to_dict()
        for k in ("gross", "net", "annual_base"):
            assert a[k] == pytest.approx(b[k])
        assert a["annual_reg"] / b["annual_reg"] == pytest.approx(EF_GAS_HS / 0.201, rel=1e-4)
        assert build_handoff(new, view)["totals"]["net_grid_demand_kwh"] == \
            pytest.approx(build_handoff(old, view)["totals"]["net_grid_demand_kwh"])
    assert new.baseline_scope2_tons == old.baseline_scope2_tons
    assert new.baseline_scope1_tons / old.baseline_scope1_tons == pytest.approx(EF_GAS_HS / 0.201, abs=0.002)


def test_tariff_inclusive_carbon_counted_once():
    enabled, included = _run(), _run(fuel_tariff_co2="included")
    e, i = carbon.full_case(enabled), carbon.full_case(included)
    assert i.annual_reg == 0 and i.annual == pytest.approx(i.annual_base) == pytest.approx(e.annual_base)
    assert e.annual == pytest.approx(e.annual_base + e.annual_reg)


def test_factor_is_stated_everywhere():
    rm = _run(heating_fuel_kwh=90_300, gas_input_basis="net")
    text = " ".join(f"{a.item} {a.value} {a.source}" for a in carbon.carbon_assumptions(rm))
    for s in ("0.18139464", "EBeV 2030 Annex 2", "90,300 kWh net", "100,000 kWh gross"):
        assert s in text
    ef = scenario_record(rm)["emission_factors"]["natural_gas"]
    assert ef["factor"] == EF_GAS_HS and next(iter(ef["sites"].values()))["input_basis"] == "net"
