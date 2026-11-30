"""German heating law after the Gebäudemodernisierungsgesetz (GModG, in effect 29 Jul 2026)."""

from datetime import date

from src.de.models import HeatingSystem
from src.de.pipeline import run_german_analysis
from src.de.portfolio_csv import parse_german_portfolio_csv
from src.de.regulatory import (
    GREEN_FUEL_SHARES, REGULATORY_RULES, heating_law_path, inspection_deadline, legal_deadlines,
)
from src.de.waermeplan import check_waermeplan
from tests.test_de_locale import munich, portfolio

AS_OF = date(2026, 11, 30)


def path(b, gen=None, year=None):
    return heating_law_path(b, gen, year, check_waermeplan(b.plz, as_of=AS_OF), AS_OF)


def text(steps):
    return " ".join(f"{s['ref']} {s['text']}" for s in steps)


class TestRuleRegistry:
    def test_repealed_rules_not_in_force(self):
        for key in ("GEG_71", "GEG_72"):
            r = REGULATORY_RULES[key]
            assert not r.in_force and "REPEALED" in r.status
            assert "BGBl. 2026 I Nr. 226" in r.version

    def test_every_rule_has_provenance(self):
        for r in REGULATORY_RULES.values():
            assert r.version and r.jurisdiction and r.effective and r.status
            assert r.source.startswith("https://") and r.verified

    def test_proposal_is_labelled(self):
        assert REGULATORY_RULES["GMODG_42A"].status.startswith("PROPOSAL")
        assert not REGULATORY_RULES["GMODG_42A"].in_force

    def test_green_fuel_shares(self):
        assert GREEN_FUEL_SHARES == {2029: 10, 2030: 15, 2035: 30, 2040: 60}


class TestHeatingLawPath:
    def test_states_repeal_first(self):
        steps = path(munich(), "ECM-DE-H06", 2031)
        assert steps[0]["ref"].startswith("GModG") and steps[0]["year"] == 2026
        assert "no 30-year boiler operating limit" in steps[0]["text"]

    def test_heat_pump_carries_no_quota(self):
        t = text(path(munich(), "ECM-DE-H06", 2031))
        assert "GModG §42(2)" in t and "no green-fuel quota" in t
        assert "§42a" not in t                      # supplier quota irrelevant after full HP

    def test_new_gas_boiler_quota(self):
        t = text(path(munich(), "ECM-DE-H05", 2028))
        assert "GModG §43(1)" in t and "10% from 2029" in t and "60% from 2040" in t
        assert "§42a (proposal)" in t

    def test_hybrid_condition(self):
        t = text(path(munich(), "ECM-DE-H07", 2028))
        assert "§43(5)" in t and "30%" in t

    def test_no_replacement(self):
        t = text(path(munich()))
        assert "No heating replacement" in t and "GModG §43" in t

    def test_old_boiler_is_risk_not_deadline(self):
        steps = path(munich(boiler_age_years=35), "ECM-DE-H06", 2031)
        age = next(s for s in steps if s["ref"] == "Boiler age")
        assert age["year"] is None and "not a legal limit" in age["text"]

    def test_renewable_system_no_quota(self):
        b = munich(heating_system=HeatingSystem.DISTRICT_HEATING, heating_fuel_kwh=150_000)
        assert "carries no green-fuel quota" in text(path(b))

    def test_heat_plan_step(self):
        t = text(path(munich(), "ECM-DE-H06", 2031))
        assert "WPG §4" in t and "WPG §27" in t and "deadline passed" in t


class TestInspectionDeadline:
    def test_pre_2009_system(self):
        assert inspection_deadline(munich(num_units=6, boiler_age_years=25), AS_OF) == 2027

    def test_post_2009_system(self):
        # installed 2016 → 15 years of operation → due within the following year
        assert inspection_deadline(munich(num_units=6, boiler_age_years=10), AS_OF) == 2032

    def test_below_six_units(self):
        assert inspection_deadline(munich(num_units=5), AS_OF) is None

    def test_unknown_units(self):
        b = munich()
        assert inspection_deadline(b, AS_OF) is None
        assert any(s["ref"] == "GModG §60b" and "enter the number of units" in s["text"]
                   for s in path(b))

    def test_heat_pump_excluded(self):
        b = munich(num_units=10, heating_system=HeatingSystem.HEAT_PUMP, heating_fuel_kwh=0)
        assert inspection_deadline(b, AS_OF) is None

    def test_deadline_attached_to_h04(self):
        b = munich(num_units=8)
        assert legal_deadlines(b, {"ECM-DE-H04"}, AS_OF) == {
            "ECM-DE-H04": {"year": 2027, "rule": "GMODG_60B"}}
        assert legal_deadlines(b, set(), AS_OF) == {}

    def test_pipeline_schedules_h04_by_deadline(self):
        rm = run_german_analysis(portfolio(munich(num_units=8)), as_of=AS_OF)
        h04 = next(a for a in rm.all_ecms if a.ecm.ecm_id == "ECM-DE-H04")
        assert h04.implementation_year <= 2027


class TestNoForcedReplacement:
    def test_old_boiler_heat_pump_not_pulled_forward(self):
        # Before the GModG a 35-year-old constant-temperature boiler forced H06 into 2026–27
        rm = run_german_analysis(portfolio(munich(boiler_age_years=35)), as_of=AS_OF)
        hp = next(a for a in rm.all_ecms if a.ecm.ecm_id == "ECM-DE-H06")
        assert hp.recommended_phase == 3

    def test_csv_units_column(self):
        csv = ("name;type;plz;area_m2;elec_kwh;heating_system;heating_kwh;units\n"
               "A;office;80331;1500;60000;gas_boiler;165000;8\n"
               "B;office;80331;1500;60000;gas_boiler;165000;\n")
        res = parse_german_portfolio_csv(csv)
        assert not res.errors, res.errors
        assert [b.num_units for b in res.buildings] == [8, None]
