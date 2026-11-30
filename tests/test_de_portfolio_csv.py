"""German portfolio CSV import and multi-building analysis."""

from datetime import date
from pathlib import Path

import pytest

from src.de.engine import schedule, select_measures
from src.de.ecm_database import load_german_ecm_database
from src.de.models import HeatingSystem, WaermeplanPathway
from src.de.pipeline import run_german_analysis
from src.de.portfolio_csv import load_german_portfolio_csv, parse_german_portfolio_csv
from src.models import BuildingType, Locale, PortfolioInput

TEMPLATE = Path(__file__).parent.parent / "examples" / "sample_portfolio_de.csv"
AS_OF = date(2026, 10, 9)
HEADER = "name,type,plz,area_m2,elec_kwh,heating_system,heating_kwh\n"


def parse(body: str, header: str = HEADER):
    return parse_german_portfolio_csv(header + body)


class TestTemplate:
    def test_template_loads_cleanly(self):
        r = load_german_portfolio_csv(str(TEMPLATE))
        assert not r.errors and not r.warnings
        assert [b.name for b in r.buildings][:2] == ["Bürogebäude München", "Kontor Hamburg"]
        assert {b.heating_system for b in r.buildings} >= {
            HeatingSystem.GAS_BOILER, HeatingSystem.OIL_BOILER, HeatingSystem.DISTRICT_HEATING}

    def test_zone_and_pathway(self):
        b = {x.name: x for x in load_german_portfolio_csv(str(TEMPLATE)).buildings}
        assert b["Kontor Hamburg"].din_zone == 3
        assert b["Kontor Hamburg"].waermeplan_pathway == WaermeplanPathway.DISTRICT_HEATING
        assert b["Lager Würzburg"].municipality_population_class == "up_to_100k"


class TestGermanExcelFormat:
    def test_semicolon_decimal_comma_cp1252(self):
        text = ("name;type;plz;area_m2;elec_kwh;heating_system;heating_kwh;elec_rate\n"
                "Büro Köln;Bürogebäude;50667;1.500;60.000;Gas;165.000;0,28\n")
        r = parse_german_portfolio_csv(text.encode("cp1252"))
        assert not r.errors and r.decimal_comma
        b = r.buildings[0]
        assert b.name == "Büro Köln" and b.building_type == BuildingType.OFFICE
        assert b.area_m2 == 1500 and b.heating_fuel_kwh == 165_000 and b.electricity_rate == 0.28

    def test_utf8_bom(self):
        r = parse_german_portfolio_csv(("﻿" + HEADER + "A,office,80331,1500,60000,gas,165000\n").encode())
        assert not r.errors and len(r.buildings) == 1

    def test_excel_stripped_leading_zero_plz(self):
        r = parse("Schule,education,4103,3500,70000,fernwärme,280000\n")
        assert r.buildings[0].plz == "04103" and r.buildings[0].din_zone == 9

    def test_german_terms(self):
        r = parse("A,einzelhandel,70173,800,40000,wärmepumpe,\n")
        assert r.buildings[0].building_type == BuildingType.RETAIL
        assert r.buildings[0].heating_system == HeatingSystem.HEAT_PUMP


class TestErrors:
    def test_missing_required_column(self):
        r = parse_german_portfolio_csv("name,type\nA,office\n")
        assert not r.buildings
        assert "missing required column" in str(r.errors[0])

    def test_row_errors_are_reported_not_skipped_silently(self):
        r = parse("A,office,80331,1500,abc,gas,1000\nB,spaceship,80331,0,5,nuclear,\n")
        msgs = [str(e) for e in r.errors]
        assert any("Row 2, elec_kwh" in m for m in msgs)
        assert any("Row 3, type" in m and "office" in m for m in msgs)
        assert any("Row 3, heating_system" in m for m in msgs)
        assert any("Row 3, area_m2" in m and "at least" in m for m in msgs)
        assert not r.buildings

    def test_heating_kwh_required_unless_heat_pump(self):
        assert parse("A,office,80331,1500,60000,gas,\n").errors
        assert not parse("A,office,80331,1500,60000,heat_pump,\n").errors

    def test_duplicate_names(self):
        r = parse("A,office,80331,1500,60000,gas,1000\na,office,80331,1500,60000,gas,1000\n")
        assert any("duplicate" in str(e) for e in r.errors)

    def test_unknown_columns_warn(self):
        r = parse_german_portfolio_csv(HEADER.strip() + ",colour\nA,office,80331,1500,60000,gas,1000,blue\n")
        assert not r.errors and "colour" in r.warnings[0]


@pytest.fixture(scope="module")
def roadmap():
    r = load_german_portfolio_csv(str(TEMPLATE))
    return run_german_analysis(PortfolioInput(
        client_name="P", buildings=r.buildings, base_year=2025, target_year=2035,
        locale=Locale.DE), as_of=AS_OF)


class TestPortfolioAnalysis:

    def test_every_building_analysed(self, roadmap):
        assert len(roadmap.locale_details["buildings"]) == 5
        assert {a.building.name for a in roadmap.all_ecms} == {
            b.name for b in roadmap.portfolio.buildings}

    def test_pathways_drive_heating(self, roadmap):
        gen = {d["building"]: d["heat_generator"] for d in roadmap.locale_details["buildings"]}
        assert gen["Kontor Hamburg"] == "ECM-DE-H08"        # district heating area
        assert gen["Bürogebäude München"] == "ECM-DE-H06"
        assert gen["Schule Leipzig"] is None                 # already on district heating

    def test_beg_total_is_sum_of_buildings(self, roadmap):
        ld = roadmap.locale_details
        assert ld["beg_total_eur"] == sum(d["beg_total_eur"] for d in ld["buildings"])

    def test_repealed_geg72_no_longer_pulls_heat_pump_forward(self, roadmap):
        # GEG §72 (30-year boiler limit) was repealed by the GModG (29 Jul 2026): the
        # heat generator follows its phase and ordering constraints, not the boiler's age
        wz = next(d for d in roadmap.locale_details["buildings"] if d["building"] == "Lager Würzburg")
        gen = next(a for a in roadmap.all_ecms
                   if a.building.name == "Lager Würzburg" and a.ecm.ecm_id == wz["heat_generator"])
        assert gen.recommended_phase >= gen.ecm.phase
        assert not any("legal deadline" in n for n in wz["schedule_notes"])
        assert not wz["context"].deadlines


class TestDeadlineScheduling:
    def test_deadline_beats_soft_ordering_not_prerequisite(self):
        from tests.test_de_locale import munich
        sel = select_measures(munich(), load_german_ecm_database())
        years, _, notes = schedule(sel.selected, 2025, 2035, {"ECM-DE-H06": 2024})
        assert years["ECM-DE-H06"] == years["ECM-DE-H02"] + 1
        assert years["ECM-DE-H06"] < years["ECM-DE-E01"]
        assert len([n for n in notes if "H06 brought forward" in n]) == 1
