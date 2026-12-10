"""EU-Germany locale (Veridis German Locale Spec v1.0)."""

import json
from datetime import date
from pathlib import Path

import pytest

from src.de.climate import plz_to_din_zone, zone_hdd
from src.de.constants import co2_price_eur_per_t, epc_class
from src.de.ecm_database import load_german_ecm_database
from src.de.engine import schedule, select_measures
from src.de.financial import calculate_subsidy
from src.de.models import GermanBuilding, HeatingSystem, WaermeplanPathway
from src.de.normalization import normalize_german_building
from src.de.pipeline import run_german_analysis
from src.de.waermeplan import check_waermeplan
from src.models import BuildingType, Locale, PortfolioInput, ScopeImpact
from src.orchestrator import run_decarb_analysis

DB_PATH = Path(__file__).parent.parent / "data" / "ecm_database_de.json"
AS_OF = date(2026, 10, 8)


def _id(s):
    return f"ECM-DE-{s}"


def munich(**overrides) -> GermanBuilding:
    """Spec §6 sample: 1,500 m² office in Munich (DIN zone 13), built 1985."""
    kw = dict(name="Munich Office", building_type=BuildingType.OFFICE, plz="80331",
              city="München", din_zone=13, area_m2=1500, num_floors=3, year_built=1985,
              electricity_kwh=60_000, heating_system=HeatingSystem.GAS_BOILER,
              heating_fuel_kwh=165_000, boiler_age_years=25,
              waermeplan_pathway=WaermeplanPathway.HEAT_PUMP)
    kw.update(overrides)
    return GermanBuilding(**kw)


def portfolio(*buildings, **kw) -> PortfolioInput:
    return PortfolioInput(client_name="Test GmbH", buildings=list(buildings), base_year=2025,
                          target_year=2035, locale=Locale.DE, **kw)


@pytest.fixture(scope="module")
def db():
    return load_german_ecm_database()


@pytest.fixture(scope="module")
def roadmap():
    return run_german_analysis(portfolio(munich()), as_of=AS_OF)


def ids_of(rm):
    return {a.ecm.ecm_id for a in rm.all_ecms}


def year_of(rm, short):
    return next(a.implementation_year for a in rm.all_ecms if a.ecm.ecm_id == _id(short))


# ---------------------------------------------------------------------------
# 1–2. Database
# ---------------------------------------------------------------------------

class TestDatabase:
    def test_german_measures_only(self, db):
        assert len(db) == 36
        assert all(e.ecm_id.startswith("ECM-DE-") for e in db)

    def test_required_german_fields(self):
        raw = json.loads(DB_PATH.read_text())["measures"]
        for m in raw:
            assert isinstance(m["beg_funding_rate"], (int, float))
            assert m["beg_category"] in {"BEG EM", "BEG WG", "BEG NWG", "none"}
            assert isinstance(m["geg_reference"], str) and m["geg_reference"]
            assert isinstance(m["isfp_bonus"], bool)
            assert m["scope_impact"] in {"Scope 1", "Scope 2", "Both", "1→2"}
            assert isinstance(m["prerequisites"], list)
            assert (m["beg_funding_rate"] > 0) == (m["beg_category"] != "none")

    def test_references_resolve(self, db):
        ids = {e.ecm_id for e in db}
        for e in db:
            for ref in e.prerequisites + e.ordered_after + e.companions + e.includes + e.excluded_by:
                assert ref in ids

    def test_spec_values(self, db):
        by = {e.ecm_id[7:]: e for e in db}
        assert by["H06"].beg_funding_rate == 30 and by["H05"].beg_funding_rate == 0
        assert by["H02"].beg_rate_with_heat_pump == 20
        assert by["E01"].isfp_bonus and by["E02"].isfp_bonus and by["E03"].isfp_bonus
        assert _id("H02") in by["H06"].prerequisites
        assert _id("V01") in by["E06"].companions
        assert _id("E03") in by["R01"].ordered_after
        assert by["H06"].scope_impact == ScopeImpact.SCOPE_1_TO_2
        assert by["H06"].cost_low_eur == 15000 and by["H06"].cost_high_eur == 50000

    def test_generator_is_reproducible(self):
        import subprocess, sys
        before = DB_PATH.read_text()
        subprocess.run([sys.executable, "data/generate_ecm_db_de.py"], check=True,
                       cwd=DB_PATH.parent.parent, capture_output=True)
        assert DB_PATH.read_text() == before


# ---------------------------------------------------------------------------
# Climate, Wärmeplan, benchmarking
# ---------------------------------------------------------------------------

class TestClimate:
    def test_munich_zone_13(self):
        assert plz_to_din_zone("80331") == (13, False)
        assert zone_hdd(13) == 3810

    @pytest.mark.parametrize("bad", ["8033", "abcde", "", "05000"])
    def test_bad_plz(self, bad):
        with pytest.raises(ValueError):
            plz_to_din_zone(bad)


class TestWaermeplan:
    def test_large_city_deadline_passed(self):
        r = check_waermeplan("80331", as_of=AS_OF)
        assert r.municipality == "München"
        assert r.deadline == date(2026, 6, 30)
        assert r.plan_due_passed is True
        # The heat plan no longer triggers a 65% rule (former GEG §71, repealed by the GModG)
        assert not any("65%" in m for m in r.messages)
        assert any("WPG §27" in m for m in r.messages)

    def test_before_deadline(self):
        assert check_waermeplan("80331", as_of=date(2026, 3, 1)).plan_due_passed is False

    def test_unlisted_plz_needs_population_class(self):
        r = check_waermeplan("97072", as_of=AS_OF)
        assert r.municipality is None and r.deadline is None and r.plan_due_passed is None
        small = check_waermeplan("97072", population_class="up_to_100k", as_of=AS_OF)
        assert small.deadline == date(2028, 6, 30) and small.plan_due_passed is False

    def test_no_unverified_designation(self):
        r = check_waermeplan("10115", as_of=AS_OF)
        assert r.plan_status == "unverified" and r.designated_pathway is None


class TestBenchmarking:
    @pytest.mark.parametrize("val,cls", [(29.9, "A+"), (30, "A"), (99.9, "C"), (130, "E"),
                                         (249.9, "G"), (250, "H"), (400, "H")])
    def test_epc_bands(self, val, cls):
        assert epc_class(val)[0] == cls

    def test_munich_baseline(self):
        n = normalize_german_building(munich(), 2025)
        assert n.final_eui_kwh_m2 == pytest.approx(150.0)
        assert n.primary_eui_kwh_m2 == pytest.approx((60_000 * 1.8 + 165_000 * 1.1) / 1500, abs=0.1)
        assert n.epc_class == "F"
        assert n.geg_reference_primary_kwh_m2 == 135.0
        assert n.scope1_co2_tons == pytest.approx(165_000 * 0.18139464 / 1000, abs=0.01)

    def test_district_heating_is_scope2(self):
        n = normalize_german_building(
            munich(heating_system=HeatingSystem.DISTRICT_HEATING, district_heating_ef=0.12), 2025)
        assert n.scope1_co2_tons == 0
        assert n.scope2_co2_tons == pytest.approx((60_000 * 0.380 + 165_000 * 0.12) / 1000, abs=0.01)


# ---------------------------------------------------------------------------
# 3. Financial engine
# ---------------------------------------------------------------------------

class TestFinancial:
    def test_co2_price_path(self):
        assert co2_price_eur_per_t(2026) == co2_price_eur_per_t(2027) == 65
        assert co2_price_eur_per_t(2030) == 95
        assert co2_price_eur_per_t(2030, escalation=0) == 65
        assert co2_price_eur_per_t(2020) == 0 and co2_price_eur_per_t(2025) == 55
        assert co2_price_eur_per_t(2100) == 200

    def test_beg_deducted_from_net_cost(self, roadmap):
        for a in roadmap.all_ecms:
            assert a.net_cost_after_incentives == pytest.approx(
                a.installed_cost - a.beg_subsidy_eur - a.isfp_bonus_eur, abs=1)

    def test_isfp_bonus_only_with_isfp(self, db):
        e01 = next(e for e in db if e.ecm_id == _id("E01"))
        without = calculate_subsidy(e01, munich(), 100_000, set())
        with_isfp = calculate_subsidy(e01, munich(has_isfp=True), 100_000, set())
        assert without.beg_eur == 15_000 and without.isfp_eur == 0
        # BEG EM from 21 Jul 2026: +5% only on eligible cost above €30,000
        assert with_isfp.isfp_eur == pytest.approx(0.05 * (100_000 - 30_000))
        small = calculate_subsidy(e01, munich(has_isfp=True), 25_000, set())
        assert small.isfp_eur == 0 and small.beg_eur == pytest.approx(3_750)

    def test_heat_pump_bonuses_and_cap(self, db):
        h06 = next(e for e in db if e.ecm_id == _id("H06"))
        commercial = calculate_subsidy(h06, munich(), 100_000, set())
        assert commercial.rate_pct == 35            # 30 base + 5 efficiency
        owner = munich(owner_occupied_residential=True, income_bonus_eligible=True,
                       building_type=BuildingType.MULTIFAMILY)
        assert calculate_subsidy(h06, owner, 100_000, set()).rate_pct == 70   # capped

    def test_h02_rate_rises_with_heat_pump(self, db):
        h02 = next(e for e in db if e.ecm_id == _id("H02"))
        assert calculate_subsidy(h02, munich(), 10_000, set()).rate_pct == 15
        assert calculate_subsidy(h02, munich(), 10_000, {_id("H06")}).rate_pct == 20

    def test_fossil_boiler_not_funded(self):
        rm = run_german_analysis(portfolio(munich(waermeplan_pathway=WaermeplanPathway.HYDROGEN)),
                                 as_of=AS_OF)
        h05 = next(a for a in rm.all_ecms if a.ecm.ecm_id == _id("H05"))
        assert h05.beg_subsidy_eur == 0

    def test_co2_escalation_improves_gas_measure_npv(self):
        flat = run_german_analysis(portfolio(munich(), co2_price_escalation_eur=0), as_of=AS_OF)
        rising = run_german_analysis(portfolio(munich(), co2_price_escalation_eur=20), as_of=AS_OF)
        npv = lambda rm: next(a.npv for a in rm.all_ecms if a.ecm.ecm_id == _id("H02"))
        assert npv(rising) > npv(flat)

    def test_amounts_in_eur(self, roadmap):
        assert roadmap.locale_details["currency"] == "EUR"
        assert roadmap.portfolio.locale == Locale.DE


# ---------------------------------------------------------------------------
# 4. Prerequisite chains & sequencing
# ---------------------------------------------------------------------------

class TestSequencing:
    def test_h02_before_h06(self, roadmap):
        assert year_of(roadmap, "H02") < year_of(roadmap, "H06")

    def test_envelope_before_heat_pump(self, roadmap):
        hp = year_of(roadmap, "H06")
        for e in ("E01", "E02", "E03", "E04"):
            assert year_of(roadmap, e) < hp

    def test_e06_with_v01(self, roadmap):
        assert year_of(roadmap, "E06") == year_of(roadmap, "V01")

    def test_e03_before_r01(self, roadmap):
        assert year_of(roadmap, "E03") < year_of(roadmap, "R01")

    def test_a01_before_a02(self, roadmap):
        assert year_of(roadmap, "A01") < year_of(roadmap, "A02")

    def test_h06_dropped_without_h02(self, db):
        no_h02 = [e for e in db if e.ecm_id != _id("H02")]
        sel = select_measures(munich(), no_h02)
        assert _id("H06") not in sel.selected
        assert any("H06 removed" in n for n in sel.notes)

    def test_h02_already_done_satisfies_prerequisite(self, db):
        sel = select_measures(munich(hydraulic_balancing_done=True), db)
        assert _id("H06") in sel.selected and _id("H02") not in sel.selected

    def test_e06_kept_when_ventilation_already_has_heat_recovery(self, db):
        sel = select_measures(munich(has_mechanical_ventilation=True,
                                     ventilation_heat_recovery=True), db)
        assert _id("E06") in sel.selected and _id("V01") not in sel.selected

    def test_e06_dropped_without_v01(self, db):
        sel = select_measures(munich(), [e for e in db if e.ecm_id != _id("V01")])
        assert _id("E06") not in sel.selected

    def test_schedule_respects_target_year(self, db):
        sel = select_measures(munich(), db)
        years, phases, _ = schedule(sel.selected, 2025, 2029)
        assert max(years.values()) <= 2029
        assert set(phases.values()) <= {1, 2, 3}


# ---------------------------------------------------------------------------
# 5. Wärmeplan → heating pathway
# ---------------------------------------------------------------------------

class TestHeatingPathway:
    def generators(self, db, **kw):
        sel = select_measures(munich(**kw), db)
        return {i for i in sel.selected if i[7:] in ("H05", "H06", "H07", "H08")}

    def test_heat_pump_zone(self, db):
        assert self.generators(db) == {_id("H06")}

    def test_district_heating_zone(self, db):
        assert self.generators(db, waermeplan_pathway=WaermeplanPathway.DISTRICT_HEATING) == {_id("H08")}

    def test_hydrogen_zone(self, db):
        assert self.generators(db, waermeplan_pathway=WaermeplanPathway.HYDROGEN) == {_id("H05")}

    def test_high_flow_temp_without_envelope_gets_hybrid(self, db):
        assert self.generators(db, flow_temp_c=80, facade_insulated=True, roof_insulated=True,
                               window_type="triple") == {_id("H07")}

    def test_no_electrification(self, db):
        sel = select_measures(munich(), db, include_electrification=False)
        assert not {_id("H06"), _id("H07"), _id("W01")} & set(sel.selected)

    def test_already_on_district_heating(self, db):
        sel = select_measures(munich(heating_system=HeatingSystem.DISTRICT_HEATING), db)
        assert _id("F01") in sel.selected
        assert not {_id(x) for x in ("H04", "H05", "H06", "H07", "H08")} & set(sel.selected)


# ---------------------------------------------------------------------------
# Pipeline / energy accounting
# ---------------------------------------------------------------------------

class TestPipeline:
    def test_orchestrator_dispatches_on_locale(self):
        rm = run_decarb_analysis(portfolio(munich()))
        assert all(a.ecm.ecm_id.startswith("ECM-DE-") for a in rm.all_ecms)

    def test_savings_never_exceed_baseline(self, roadmap):
        s1 = sum(a.scope1_co2_savings_tons for a in roadmap.all_ecms)
        assert s1 <= roadmap.baseline_scope1_tons + 0.1
        assert roadmap.total_co2_reduction_pct <= 100

    def test_heat_pump_shifts_scope1_to_scope2(self, roadmap):
        hp = next(a for a in roadmap.all_ecms if a.ecm.ecm_id == _id("H06"))
        assert hp.scope1_co2_savings_tons > 0 > hp.scope2_co2_savings_tons
        assert hp.energy_delta_kwh["electricity"] < 0

    def test_heat_pump_right_sized_after_envelope(self, db):
        full = run_german_analysis(portfolio(munich(area_m2=15_000, electricity_kwh=600_000,
                                                    heating_fuel_kwh=1_650_000)), as_of=AS_OF)
        envelope_done = run_german_analysis(portfolio(munich(
            area_m2=15_000, electricity_kwh=600_000, heating_fuel_kwh=1_650_000,
            facade_insulated=True, roof_insulated=True, window_type="triple",
            has_unheated_basement=False)), as_of=AS_OF)
        kw = lambda rm: next(a.quantity for a in rm.all_ecms if a.ecm.ecm_id == _id("H06"))
        assert kw(full) < kw(envelope_done)

    def test_cooling_package(self, db):
        sel = select_measures(munich(has_mechanical_cooling=True, cooling_system_age_years=20), db)
        assert _id("K01") in sel.selected
        assert not {_id("E05"), _id("V02")} & set(sel.selected)
        assert _id("K02") not in sel.selected        # H06 (reversible) covers cooling

    def test_locale_details(self, roadmap):
        d = roadmap.locale_details["buildings"][0]
        assert d["epc_before"] == "F"
        assert d["heat_generator"] == _id("H06")
        path = d["heating_law_path"]
        assert path[0]["ref"].startswith("GModG") and "repealed" in path[0]["text"]
        assert any(s["ref"] == "GModG §42(2)" and "H06" in s["text"] for s in path)
        assert any(s["ref"] == "GModG §60b" and s["year"] is None for s in path)   # units unknown
        assert not any("GEG §71" in s["ref"] or "GEG §72" in s["ref"] for s in path)
        assert d["waermeplan"].plan_due_passed is True

    def test_german_gap_closure(self):
        rm = run_german_analysis(portfolio(munich(), target_reduction_pct=100), as_of=AS_OF)
        opts = rm.gap_closure_plan.get("scope2", []) + rm.gap_closure_plan.get("scope1", [])
        text = json.dumps(opts, ensure_ascii=False)
        assert "REC" not in text and "RNG" not in text

    def test_us_pipeline_unaffected(self):
        from src.models import BudgetTier, BuildingProfile as BP, ClimateZone
        b = BP(name="US", building_type=BuildingType.OFFICE, climate_zone=ClimateZone.CZ_4A,
               state="Pennsylvania", city="Philadelphia", zip_code="19103", gross_area_sf=50_000,
               electricity_kwh=800_000, natural_gas_therms=15_000, budget_tier=BudgetTier.MODERATE)
        rm = run_decarb_analysis(PortfolioInput(client_name="US", buildings=[b]))
        assert rm.all_ecms and not any(a.ecm.ecm_id.startswith("ECM-DE-") for a in rm.all_ecms)
        # US carries its own planning/budget context but no German data
        assert rm.locale_details["locale"] == "us"
        assert not {"buildings", "beg_total_eur", "isfp_total_eur"} & set(rm.locale_details)


# ---------------------------------------------------------------------------
# Energy-model guards
# ---------------------------------------------------------------------------

class TestEnergyModelGuards:
    def test_no_cooling_energy_without_mechanical_cooling(self):
        n = normalize_german_building(munich(), 2025)
        assert sum(n.end_use_kwh["cooling"].values()) == 0
        total_elec = sum(v.get("electricity", 0) for v in n.end_use_kwh.values())
        assert total_elec == pytest.approx(60_000)

    def test_heating_controls_overlap_capped(self, roadmap):
        ctrl = {"H02", "H04", "H09", "A01", "A02", "A03", "V03", "F01"}
        n = roadmap.normalized_buildings[0]
        heating_base = sum(n.end_use_kwh["heating"].values())
        # Heating-carrier savings attributable to the controls group (gas only here)
        cut = sum(a.energy_delta_kwh.get("natural_gas", 0) for a in roadmap.all_ecms
                  if a.ecm.ecm_id[7:] in ctrl)
        # DHW is also gas; the cap applies to space heating, so allow the DHW share of A0x
        assert cut <= heating_base * 0.30 + sum(n.end_use_kwh["dhw"].values()) * 0.3

    def test_space_heat_not_below_floor(self, roadmap):
        hp = next(a for a in roadmap.all_ecms if a.ecm.ecm_id == _id("H06"))
        heat_elec = -hp.energy_delta_kwh["electricity"]
        assert heat_elec * 3.0 >= 15.0 * 1500 * 0.99   # useful heat ≥ Passivhaus floor

    def test_pv_self_sufficiency_capped(self, roadmap):
        pv = sum(a.energy_delta_kwh.get("electricity", 0) for a in roadmap.all_ecms
                 if a.ecm.ecm_id[7:] in ("R01", "R03"))
        assert pv <= 60_000 * 0.70


class TestEpcBenchmarkNote:
    def test_non_residential_is_benchmark_only(self, roadmap):
        assert roadmap.normalized_buildings[0].epc_benchmark_only is True
        assert roadmap.locale_details["buildings"][0]["epc_benchmark_only"] is True

    def test_residential_has_official_class(self):
        n = normalize_german_building(munich(building_type=BuildingType.MULTIFAMILY), 2025)
        assert n.epc_benchmark_only is False


class TestEpcWithAndWithoutPv:
    def details(self, **kw):
        b_kw = {k: v for k, v in kw.items() if k != "include_renewables"}
        rm = run_german_analysis(
            portfolio(munich(**b_kw), include_renewables=kw.get("include_renewables", True)),
            as_of=AS_OF)
        return rm, rm.locale_details["buildings"][0]

    def test_no_pv_value_is_never_better(self, roadmap):
        d = roadmap.locale_details["buildings"][0]
        assert d["primary_eui_after_no_pv"] > d["primary_eui_after"]
        # Building automation acts on heating/lighting/ventilation only (src/sequential.py),
        # so without PV credit Munich lands at ~53 kWh/(m²·a) primary → B (A ends at 50)
        assert d["epc_after"] == "A+" and d["epc_after_no_pv"] == "B"

    def test_identical_without_renewables(self):
        _, d = self.details(include_renewables=False)
        assert d["primary_eui_after"] == d["primary_eui_after_no_pv"]
        assert not d["existing_pv_estimated"]

    def test_existing_pv_added_back(self):
        _, d = self.details(has_pv=True, include_renewables=False)
        assert d["existing_pv_estimated"]
        assert d["primary_eui_after_no_pv"] > d["primary_eui_after"]

    def test_existing_pv_not_double_counted_with_battery(self):
        from src.de.engine import existing_pv_self_use_kwh
        rm, d = self.details(has_pv=True)
        b = rm.portfolio.buildings[0]
        battery = sum(a.energy_delta_kwh.get("electricity", 0) for a in rm.all_ecms
                      if a.ecm.ecm_id == _id("R03"))
        gap_kwh = (d["primary_eui_after_no_pv"] - d["primary_eui_after"]) * b.area_m2 / 1.8
        assert gap_kwh == pytest.approx(existing_pv_self_use_kwh(b) + battery, rel=0.01)
