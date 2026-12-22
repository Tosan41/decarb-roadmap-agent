"""Country model (task 4): site-level country, portfolio default, coverage by
assessment, European screening outside Germany, mixed portfolios, CSV backward
compatibility, and agreement between the app, scenario file, workbook and memo."""

import json
from dataclasses import replace
from datetime import date
from pathlib import Path

import pytest
from openpyxl import load_workbook

from src.country import (
    FULL, MISSING, NOT_ASSESSED, SCREENING, SITE_SUPPLIED, FxRate, MissingExchangeRate,
    country_coverage, site_country,
)
from src.de.models import GermanBuilding, HeatingSystem
from src.de.pipeline import run_german_analysis
from src.de.portfolio_csv import load_german_portfolio_csv, parse_german_portfolio_csv
from src.local_inputs import LocalInputs, Sourced
from src.models import BuildingType, Locale, PortfolioInput
from src.orchestrator import run_decarb_analysis
from src.portfolio_csv import load_portfolio_file, parse_portfolio_csv
from src.scenario import coverage_rows, scenario_json, scenario_record
from tests.test_de_locale import munich

ROOT = Path(__file__).parent.parent
AS_OF = date(2026, 12, 2)
X = "TEST INPUT — "


def lyon_inputs(**kw) -> LocalInputs:
    base = dict(
        tariffs={"electricity": Sourced(0.21, X + "invoice"), "natural_gas": Sourced(0.095, X + "invoice")},
        emission_factors={"electricity": Sourced(0.052, X + "factor db"),
                          "natural_gas": Sourced(0.227, X + "factor db")},
        installed_costs={k: Sourced(v, X + "quote") for k, v in
                         {"H01": 6500, "H02": 9000, "H04": 3500, "W03": 4000, "L01": 42000,
                          "A01": 18000, "E03": 95000, "H06": 140000, "R01": 60000}.items()},
        pv_yield_kwh_per_kwp=Sourced(1200, X + "PVGIS"),
        heat_pump_scop=Sourced(3.0, X + "manufacturer"),
        export_tariff=Sourced(0.10, X + "invoice"),
    )
    base.update(kw)
    return LocalInputs(**base)


def lyon(**kw) -> GermanBuilding:
    d = dict(name="Bureaux Lyon", building_type=BuildingType.OFFICE, plz="69003", city="Lyon",
             din_zone=None, area_m2=2000, num_floors=4, year_built=1990, electricity_kwh=120_000,
             heating_system=HeatingSystem.GAS_BOILER, heating_fuel_kwh=180_000, boiler_age_years=18,
             country="FR", municipality="Lyon", local_inputs=lyon_inputs())
    d.update(kw)
    return GermanBuilding(**d)


def port(*bs, **kw) -> PortfolioInput:
    return PortfolioInput(client_name="Test", buildings=list(bs), base_year=2025, target_year=2035,
                          locale=Locale.DE, **kw)


def site(rm, name):
    return next(d for d in rm.locale_details["buildings"] if d["building"] == name)


def ecms(rm, name):
    return {a.ecm.ecm_id[7:]: a for a in rm.all_ecms if a.building.name == name}


@pytest.fixture(scope="module")
def munich_only():
    return run_german_analysis(port(munich()), as_of=AS_OF)


@pytest.fixture(scope="module")
def mixed():
    return run_german_analysis(port(munich(), lyon()), as_of=AS_OF)


# ── 1. Munich still uses the German workflow ────────────────────────────────

class TestMunichUnchanged:
    def test_legacy_site_resolves_to_germany(self, munich_only):
        b = munich_only.portfolio.buildings[0]
        assert b.country == "DE" and b.is_germany
        assert munich_only.locale_details["country_basis"] == {"Munich Office": "workflow default (German input)"}
        d = site(munich_only, "Munich Office")
        assert d["workflow"] == "de" and d["coverage"].complete
        assert all(c.level == FULL for c in d["coverage"].assessments.values())

    def test_explicit_de_gives_identical_results(self, munich_only):
        rm = run_german_analysis(port(munich(country="DE")), as_of=AS_OF)
        a, b = ecms(munich_only, "Munich Office"), ecms(rm, "Munich Office")
        assert a.keys() == b.keys()
        for k in a:
            assert (a[k].annual_co2_savings_tons, a[k].installed_cost, a[k].beg_subsidy_eur, a[k].npv) == \
                   (b[k].annual_co2_savings_tons, b[k].installed_cost, b[k].beg_subsidy_eur, b[k].npv)
        assert rm.baseline_co2_tons == munich_only.baseline_co2_tons

    def test_german_rules_still_applied(self, munich_only):
        d = site(munich_only, "Munich Office")
        assert d["meps"].status == "verification required"
        assert d["heat_planning"]["plan"].state != "not assessed"
        assert d["beg_total_eur"] > 0
        assert munich_only.normalized_buildings[0].din_zone == 13


# ── 2. A second European site: screening with labelled gaps ─────────────────

class TestScreeningSite:
    def test_coverage_levels(self):
        cov = country_coverage("FR")
        assert cov["engineering"].level == SCREENING
        assert cov["tariffs_factors"].level == SITE_SUPPLIED
        assert cov["funding"].text == "Funding not assessed"
        assert cov["regulatory"].text == "Local regulatory checks not assessed"
        assert cov["benchmarks"].level == NOT_ASSESSED

    def test_no_german_grants_rules_benchmarks_or_defaults(self, mixed):
        d = site(mixed, "Bureaux Lyon")
        lyon_ecms = ecms(mixed, "Bureaux Lyon")
        assert lyon_ecms and all(a.beg_subsidy_eur == 0 and a.isfp_bonus_eur == 0 for a in lyon_ecms.values())
        assert all(a.cost_reference.startswith("Site-supplied installed cost") for a in lyon_ecms.values())
        assert d["meps"].status == "not assessed" and d["meps"].headline == "Local regulatory checks not assessed"
        assert {d["heat_planning"][k].state for k in ("plan", "designation", "connection")} == {"not assessed"}
        assert d["heating_law_path"] == [] and d["waermeplan"] is None
        n = next(n for n, b in zip(mixed.normalized_buildings, mixed.portfolio.buildings) if b.name == "Bureaux Lyon")
        assert n.din_zone is None and n.epc_class == "" and not n.benchmark_assessed
        assert n.primary_energy_kwh == 0          # no German primary-energy factors
        assert n.co2_levy_eur == 0                # no BEHG; no site carbon price supplied

    def test_site_factors_and_tariffs_drive_the_baseline(self, mixed):
        n = next(n for n, b in zip(mixed.normalized_buildings, mixed.portfolio.buildings) if b.name == "Bureaux Lyon")
        assert n.scope2_co2_tons == pytest.approx(120_000 * 0.052 / 1000, abs=0.01)
        assert n.scope1_co2_tons == pytest.approx(180_000 * 0.227 / 1000, abs=0.01)
        assert n.total_energy_cost == pytest.approx(120_000 * 0.21 + 180_000 * 0.095, abs=1)

    def test_site_costs_and_physics_inputs_used(self, mixed):
        e = ecms(mixed, "Bureaux Lyon")
        assert e["L01"].installed_cost == 42000 and e["H06"].installed_cost == 140000
        rm2 = run_german_analysis(port(lyon(local_inputs=lyon_inputs(heat_pump_scop=Sourced(4.0, X + "s")))), as_of=AS_OF)
        assert ecms(rm2, "Bureaux Lyon")["H06"].annual_co2_savings_tons > e["H06"].annual_co2_savings_tons
        rm3 = run_german_analysis(port(lyon(local_inputs=lyon_inputs(pv_yield_kwh_per_kwp=Sourced(1500, X + "p")))), as_of=AS_OF)
        assert ecms(rm3, "Bureaux Lyon")["R01"].final_energy_savings_kwh > e["R01"].final_energy_savings_kwh

    def test_missing_inputs_are_shown_not_defaulted(self, mixed):
        d = site(mixed, "Bureaux Lyon")
        missing = " | ".join(d["coverage"].missing_inputs)
        assert "Solar thermal yield" in missing                       # W02/R04 not screened
        assert {m["id"] for m in d["not_screened"]} >= {"W02", "R04"}
        so = {m["id"] for m in d["screening_only"]}
        assert "E01" in so and "E01" not in ecms(mixed, "Bureaux Lyon")   # no cost → outside totals
        assert all(m["co2_t"] >= 0 for m in d["screening_only"])

    def test_heat_pump_without_scop_is_not_screened(self):
        rm = run_german_analysis(port(lyon(local_inputs=lyon_inputs(heat_pump_scop=None))), as_of=AS_OF)
        d = site(rm, "Bureaux Lyon")
        assert "H06" not in ecms(rm, "Bureaux Lyon")
        assert any(m["id"] == "H06" and "Heat pump SCOP" in m["missing"] for m in d["not_screened"])

    def test_uncosted_prerequisite_keeps_dependent_out_of_totals(self):
        li = lyon_inputs()
        li.installed_costs.pop("H02")
        rm = run_german_analysis(port(lyon(local_inputs=li)), as_of=AS_OF)
        d = site(rm, "Bureaux Lyon")
        so = {m["id"]: m["missing"] for m in d["screening_only"]}
        assert "H02" in so and "H06" in so and "H02" in so["H06"]
        assert "H06" not in ecms(rm, "Bureaux Lyon")

    def test_site_without_factors_is_left_out_with_missing_inputs(self):
        bare = lyon(name="Bureaux Lille", local_inputs=LocalInputs())
        rm = run_german_analysis(port(munich(), bare), as_of=AS_OF)
        assert [b.name for b in rm.portfolio.buildings] == ["Munich Office"]
        ex = rm.locale_details["excluded_sites"]
        assert [d["building"] for d in ex] == ["Bureaux Lille"]
        assert "Tariff — Electricity (per kWh)" in ex[0]["coverage"].missing_inputs
        assert "Emission factor — Natural gas (kg CO₂/kWh)" in ex[0]["coverage"].missing_inputs
        s = rm.locale_details["coverage_summary"]
        assert s["excluded"] == ["Bureaux Lille"] and not s["complete"]
        with pytest.raises(ValueError, match="missing inputs"):
            run_german_analysis(port(bare), as_of=AS_OF)

    def test_sources_are_mandatory(self):
        with pytest.raises(ValueError, match="source"):
            Sourced(0.2, "")


# ── 3. Mixed-country portfolio: per-site rules, incomplete coverage in rollup ─

class TestMixedPortfolio:
    def test_munich_results_unaffected_by_a_french_neighbour(self, munich_only, mixed):
        a, b = ecms(munich_only, "Munich Office"), ecms(mixed, "Munich Office")
        assert a.keys() == b.keys()
        assert all(a[k].annual_co2_savings_tons == b[k].annual_co2_savings_tons
                   and a[k].beg_subsidy_eur == b[k].beg_subsidy_eur for k in a)
        assert site(mixed, "Munich Office")["beg_total_eur"] == site(munich_only, "Munich Office")["beg_total_eur"]

    def test_totals_are_the_sum_of_sites(self, munich_only, mixed):
        lyon_only = run_german_analysis(port(lyon()), as_of=AS_OF)
        assert mixed.baseline_co2_tons == pytest.approx(munich_only.baseline_co2_tons + lyon_only.baseline_co2_tons, abs=0.05)

    def test_rollup_identifies_incomplete_coverage(self, mixed):
        s = mixed.locale_details["coverage_summary"]
        assert s["fully_assessed"] == ["Munich Office"]
        assert s["incomplete_in_rollup"] == ["Bureaux Lyon"] and not s["complete"]
        assert "Bureaux Lyon" in s["text"] and "not assessed" in s["text"]

    def test_default_country_only_fills_blank_sites(self):
        p = port(munich(country="DE"), lyon(name="Site sans pays", country=None), default_country="FR")
        assert [b.country for b in p.buildings] == ["DE", "FR"]
        assert p.country_basis == {"Munich Office": "site", "Site sans pays": "portfolio default"}

    def test_default_country_from_the_other_workflow_is_rejected(self):
        with pytest.raises(ValueError, match="other workflow"):
            port(munich(), default_country="US")

    def test_mixed_us_and_european_sites_are_rejected(self):
        us = parse_portfolio_csv((ROOT / "examples" / "sample_portfolio.csv").read_bytes()).buildings[0]
        with pytest.raises(TypeError, match="not supported in this phase"):
            run_decarb_analysis(port(munich(), us), as_of=AS_OF)


# ── Currency ────────────────────────────────────────────────────────────────

class TestCurrency:
    def _warsaw(self):
        li = lyon_inputs(tariffs={"electricity": Sourced(0.90, X + "PLN invoice"),
                                  "natural_gas": Sourced(0.40, X + "PLN invoice")},
                         installed_costs={"L01": Sourced(180_000, X + "PLN quote")})
        return lyon(name="Biuro Warszawa", country="PL", plz="00-001", currency="PLN", local_inputs=li)

    def test_mixed_currency_requires_exchange_rate_basis(self):
        with pytest.raises(MissingExchangeRate, match="exchange-rate basis"):
            run_german_analysis(port(munich(), self._warsaw()), as_of=AS_OF)

    def test_exchange_rate_converts_and_is_recorded(self):
        fx = FxRate("PLN", 0.235, "TEST basis — ECB reference rate", date(2026, 11, 30))
        rm = run_german_analysis(port(munich(), self._warsaw(), fx_rates=[fx]), as_of=AS_OF)
        assert ecms(rm, "Biuro Warszawa")["L01"].installed_cost == round(180_000 * 0.235)
        rec = scenario_record(rm)
        assert rec["exchange_rates"][0]["basis"] == "TEST basis — ECB reference rate"
        w = next(s for s in rec["sites"] if s["name"] == "Biuro Warszawa")
        assert w["currency"] == "PLN" and "converted at 1 PLN = 0.235 EUR" in w["fx_note"]

    def test_german_site_must_use_eur(self):
        with pytest.raises(ValueError, match="EUR"):
            run_german_analysis(port(munich(currency="PLN")), as_of=AS_OF)


# ── 4. Existing CSVs load through their existing workflows ──────────────────

class TestCsv:
    def test_existing_german_csv_unchanged(self):
        r = load_german_portfolio_csv(str(ROOT / "examples" / "sample_portfolio_de.csv"))
        assert not r.errors and not r.warnings
        assert all(b.country is None and b.din_zone for b in r.buildings)
        rm = run_decarb_analysis(port(*r.buildings), as_of=AS_OF)
        assert all(d["workflow"] == "de" for d in rm.locale_details["buildings"])
        assert rm.locale_details["coverage_summary"]["complete"]

    def test_existing_us_csv_unchanged(self):
        r = load_portfolio_file(str(ROOT / "examples" / "sample_portfolio.csv"))
        assert not r.errors and all(b.country is None for b in r.buildings)
        p = PortfolioInput(client_name="US", buildings=r.buildings)
        assert all(b.country == "US" for b in p.buildings)
        rm = run_decarb_analysis(p, as_of=AS_OF)
        assert rm.locale_details["locale"] == "us"
        assert {c.country for c in rm.locale_details["coverage"]} == {"US"}

    def test_us_csv_country_column(self):
        head = "name,type,state,zip,area_sf,elec_kwh,country\n"
        ok = parse_portfolio_csv(head + "HQ,office,IL,60601,50000,800000,US\n")
        assert not ok.errors and ok.buildings[0].country == "US"
        bad = parse_portfolio_csv(head + "HQ,office,IL,60601,50000,800000,FR\n")
        assert bad.errors and "European" in str(bad.errors[0])

    def test_two_site_example(self):
        r = load_german_portfolio_csv(str(ROOT / "examples" / "sample_portfolio_eu_two_site.csv"))
        assert not r.errors and not r.warnings
        de, fr = r.buildings
        assert (de.country, de.din_zone, fr.country, fr.din_zone) == ("DE", 13, "FR", None)
        assert fr.local_inputs.tariffs["electricity"].source.startswith("ILLUSTRATIVE EXAMPLE")
        assert fr.local_inputs.installed_costs["H06"].value == 140000
        assert fr.electricity_market == "FR" and fr.region == "Auvergne-Rhône-Alpes"

    def test_template_has_every_column(self):
        from src.de.portfolio_csv import OPTIONAL, REQUIRED
        head = (ROOT / "examples" / "portfolio_template_europe.csv").read_text().splitlines()[0].split(",")
        assert set(REQUIRED + OPTIONAL) == set(head)
        r = load_german_portfolio_csv(str(ROOT / "examples" / "portfolio_template_europe.csv"))
        assert not r.errors, [str(e) for e in r.errors]

    def test_local_values_need_sources(self):
        csv = ("name,type,country,plz,area_m2,elec_kwh,heating_system,heating_kwh,elec_rate\n"
               "Lyon,office,FR,69003,2000,120000,gas_boiler,180000,0.21\n")
        r = parse_german_portfolio_csv(csv)
        assert any(e.column == "tariff_source" for e in r.errors)

    def test_no_german_defaults_or_columns_for_other_countries(self):
        csv = ("name,type,country,plz,area_m2,elec_kwh,heating_system,heating_kwh,isfp,waermeplan,din_zone\n"
               "Lyon,office,FR,69003,2000,120000,gas_boiler,180000,yes,district_heating,7\n")
        r = parse_german_portfolio_csv(csv)
        assert not r.errors
        b = r.buildings[0]
        assert b.din_zone is None and not b.has_isfp and b.local_inputs.tariffs == {}
        assert "German-only column(s) ignored" in r.warnings[0]

    def test_default_country_for_blank_rows(self):
        csv = ("name,type,plz,area_m2,elec_kwh,heating_system,heating_kwh\n"
               "Lyon,office,69003,2000,120000,gas_boiler,180000\n")
        r = parse_german_portfolio_csv(csv, default_country="FR")
        assert not r.errors and r.buildings[0].din_zone is None and r.buildings[0].country is None
        assert port(*r.buildings, default_country="FR").buildings[0].country == "FR"
        legacy = parse_german_portfolio_csv(csv).buildings[0]   # no default → German row (as before)
        assert legacy.din_zone is not None and port(legacy).buildings[0].country == "DE"


# ── 5. Country and coverage agree across scenario, workbook, memo, app ──────

class TestAgreement:
    def test_scenario_record_location_and_ppa_fields(self, mixed):
        rec = scenario_record(mixed)
        by = {s["name"]: s for s in rec["sites"]}
        assert by["Munich Office"]["location"]["electricity_market"] == "DE-LU"
        assert by["Bureaux Lyon"]["location"]["country"] == "FR"
        assert by["Bureaux Lyon"]["location"]["electricity_market"] == "FR"
        ppa = by["Bureaux Lyon"]["ppa_context"]
        assert set(ppa) >= {"buyer_load_location", "electricity_market", "generation_project_location"}
        assert ppa["generation_project_location"] is None
        assert any(i["source"].startswith(X) for i in by["Bureaux Lyon"]["local_inputs"])
        assert by["Bureaux Lyon"]["assumptions"]
        json.loads(scenario_json(mixed))

    def test_italy_has_no_default_bidding_zone(self):
        rm = run_german_analysis(port(lyon(name="Ufficio Milano", country="IT", plz="20121")), as_of=AS_OF)
        loc = scenario_record(rm)["sites"][0]["location"]
        assert loc["electricity_market"] is None and "Several bidding zones" in loc["electricity_market_source"]

    def test_workbook_coverage_sheet_matches_record(self, mixed, tmp_path):
        from src.output.excel_workbook_de import generate_german_workbook
        path = tmp_path / "mixed.xlsx"
        generate_german_workbook(mixed, str(path))
        ws = load_workbook(path)["Coverage & Location"]
        rows = coverage_rows(scenario_record(mixed))
        got = [[c.value for c in r][:len(rows[0])] for r in ws.iter_rows(min_row=6, max_row=6 + len(rows) - 1)]
        assert got == rows
        assert ws["A3"].value == mixed.locale_details["coverage_summary"]["text"]

    def test_workbook_never_applies_german_values_to_lyon(self, mixed, tmp_path):
        from src.output.excel_workbook_de import C, PHASE_TABS, generate_german_workbook
        path = tmp_path / "mixed.xlsx"
        generate_german_workbook(mixed, str(path))
        wb = load_workbook(path)
        for tab in PHASE_TABS.values():
            ws = wb[tab]
            for r in range(2, ws.max_row + 1):
                if ws[f"{C['bld']}{r}"].value == "Bureaux Lyon":
                    for key in ("s1", "s2", "levy_eur", "energy_eur"):
                        f = ws[f"{C[key]}{r}"].value
                        assert not any(n in f for n in ("*EF_GAS", "*EF_ELEC", "*FEED_IN", "CO2_BASE")), (key, f)
                    assert ws[f"{C['beg_cat']}{r}"].value == "Funding not assessed"
                    assert ws[f"{C['geg']}{r}"].value == "Local regulatory checks not assessed"

    def test_workbook_recalculates_to_the_model(self, mixed, tmp_path):
        formulas = pytest.importorskip("formulas")
        from src.output.excel_workbook_de import C, PHASE_TABS, generate_german_workbook
        path = tmp_path / "mixed_calc.xlsx"
        generate_german_workbook(mixed, str(path))
        sol = formulas.ExcelModel().loads(str(path)).finish().calculate()

        def val(sheet, cell):
            return sol[next(k for k in sol if k.upper().endswith(f"{sheet.upper()}'!{cell}"))].value[0][0]
        wb = load_workbook(path)
        checked = 0
        rec = {(a.building.name, a.ecm.ecm_id): a for a in mixed.all_ecms}
        for tab in PHASE_TABS.values():
            ws = wb[tab]
            for r in range(2, ws.max_row + 1):
                key = (ws[f"{C['bld']}{r}"].value, ws[f"{C['id']}{r}"].value)
                if key in rec:
                    e = rec[key]
                    assert float(val(tab, f"{C['co2']}{r}")) == pytest.approx(e.annual_co2_savings_tons, abs=0.01)
                    assert float(val(tab, f"{C['annual']}{r}")) == pytest.approx(e.annual_cost_savings, abs=1)
                    assert float(val(tab, f"{C['net']}{r}")) == pytest.approx(e.net_cost_after_incentives, abs=2)
                    checked += key[0] == "Bureaux Lyon"
        assert checked >= 5
        assert float(val("Targets & Totals", "B4")) == pytest.approx(mixed.baseline_co2_tons, abs=0.1)

    def test_memo_states_the_same_coverage(self, mixed, tmp_path):
        from src.output import pdf_exec_memo as memo
        seen = []
        orig = memo._Doc.para
        memo._Doc.para = lambda self, t, *a, **k: (seen.append(t), orig(self, t, *a, **k))[1]
        try:
            memo.generate_exec_memo(mixed, str(tmp_path / "m.pdf"))
        finally:
            memo._Doc.para = orig
        assert mixed.locale_details["coverage_summary"]["text"] in seen

    def test_us_workbook_has_coverage(self, tmp_path):
        from src.output.excel_workbook import generate_decarb_workbook
        r = load_portfolio_file(str(ROOT / "examples" / "sample_portfolio.csv"))
        rm = run_decarb_analysis(PortfolioInput(client_name="US", buildings=r.buildings[:1]), as_of=AS_OF)
        path = tmp_path / "us.xlsx"
        generate_decarb_workbook(rm, str(path))
        ws = load_workbook(path)["Coverage & Location"]
        assert ws["B6"].value == "Country" and ws["B7"].value == "United States (US)"
        assert ws["J6"].value == "Regulatory checks" and ws["J7"].value == NOT_ASSESSED


# ── App end-to-end ──────────────────────────────────────────────────────────

LYON_FORM = dict(
    eu_name="Bureaux Lyon", eu_postcode="69003", eu_municipality="Lyon", eu_area=2000,
    eu_floors=4, eu_year=1990, eu_elec_kwh=120000, eu_fuel_kwh=180000, eu_boiler_age=18,
    eu_elec_rate=0.21, eu_fuel_rate=0.095, eu_tariff_source=X + "invoice",
    eu_ef_elec=0.052, eu_ef_fuel=0.227, eu_ef_source=X + "factor db",
    eu_pv_yield=1200.0, eu_pv_yield_source=X + "PVGIS", eu_scop=3.0, eu_scop_source=X + "mfr",
    eu_costs_text="H01=6500;H02=9000;L01=42000;H06=140000", eu_cost_source=X + "quote",
)


def _run_app(setup):
    from streamlit.testing.v1 import AppTest
    at = AppTest.from_file(str(ROOT / "app_decarb.py"), default_timeout=300)
    at.run()
    at.switch_page("views/decarb_roadmap.py").run()      # the app opens on the home page
    at.radio(key="locale").set_value(Locale.DE.value).run()
    setup(at)
    at.button(key="btn_next_1_de").click().run()
    assert not at.exception and not at.error, [e.value for e in at.error]
    at.session_state["step"] = 1
    at.run()
    at.button(key="btn_analyze").click().run()
    assert not at.exception and not at.error, [e.value for e in at.error]
    return at


def _page(at, step):
    at.session_state["step"] = step
    at.run()
    assert not at.exception, [e.value for e in at.exception]
    return "\n".join(str(m.value) for m in at.markdown) + "\n".join(e.label for e in at.expander)


class TestApp:
    def test_munich_default_still_german(self):
        at = _run_app(lambda at: None)
        rm = at.session_state["roadmap"]
        assert rm.locale_details["buildings"][0]["workflow"] == "de"
        assert rm.portfolio.buildings[0].country == "DE"
        txt = _page(at, 3)
        assert "BEG" in txt and "Funding not assessed" not in txt

    def test_french_site_screened_with_labelled_gaps(self):
        def setup(at):
            at.selectbox(key="eu_country").set_value("France (FR)").run()
            for k, v in LYON_FORM.items():
                at.session_state[k] = v
            at.run()
            assert at.session_state["eu_market"] == "FR"
            assert at.session_state["eu_currency"] == "EUR"
        at = _run_app(setup)
        rm = at.session_state["roadmap"]
        b = rm.portfolio.buildings[0]
        assert (b.country, b.is_germany, b.din_zone) == ("FR", False, None)
        assert all(a.beg_subsidy_eur == 0 for a in rm.all_ecms)
        base = _page(at, 2)
        for s in ("Funding not assessed", "Local regulatory checks not assessed",
                  "Benchmarks not assessed", "Country and assessment coverage"):
            assert s in base, s
        assert "Wärmeplan" not in base and "DIN zone" not in base
        road = _page(at, 3)
        assert "BEG €" not in road and "Funding not assessed" in road
        assert rm.locale_details["coverage_summary"]["text"].split(" (")[0] in road

        # The app's scenario download is the same record
        _page(at, 4)
        dl = next(d for d in at.get("download_button") if d.proto.label.startswith("Download Scenario file"))
        assert dl is not None
        assert scenario_record(rm)["sites"][0]["country"] == "FR"

    def test_form_requires_sources_and_fx(self):
        from streamlit.testing.v1 import AppTest
        at = AppTest.from_file(str(ROOT / "app_decarb.py"), default_timeout=300)
        at.run()
        at.switch_page("views/decarb_roadmap.py").run()      # the app opens on the home page
        at.radio(key="locale").set_value(Locale.DE.value).run()
        at.selectbox(key="eu_country").set_value("Poland (PL)").run()
        for k, v in {**LYON_FORM, "eu_tariff_source": ""}.items():
            at.session_state[k] = v
        at.run()
        assert at.session_state["eu_currency"] == "PLN"
        at.button(key="btn_next_1_de").click().run()
        errs = " ".join(e.value for e in at.error)
        assert "Tariff: a source is required" in errs
        assert "PLN→EUR exchange rate" in errs
