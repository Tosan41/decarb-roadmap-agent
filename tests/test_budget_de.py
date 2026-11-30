"""Budget-constrained funded package (src/de/budget.py)."""

from dataclasses import replace
from datetime import date

import pytest

from src.de.budget import build_funded_package
from src.de.pipeline import run_german_analysis, run_sequence
from src.de.regulatory import REGULATORY_RULES
from tests.test_de_locale import munich, portfolio

AS_OF = date(2026, 11, 30)


def run(budget=None, phases=1, **bkw):
    return run_german_analysis(portfolio(munich(**bkw), capital_budget_eur=budget,
                                         budget_phases=phases), as_of=AS_OF)


@pytest.fixture(scope="module")
def rm50():
    return run(50_000)


@pytest.fixture(scope="module")
def rm150():
    return run(150_000)


def ids(recs):
    return {a.ecm.ecm_id for a in recs}


class TestBackwardCompatible:
    def test_no_budget_no_funded_view(self):
        rm = run(None)
        assert rm.funded_package is None
        assert rm.phases and rm.all_ecms

    def test_full_roadmap_unchanged_by_budget(self, rm50):
        plain = run(None)
        assert [(a.ecm.ecm_id, a.annual_co2_savings_tons, a.installed_cost) for a in plain.all_ecms] == \
               [(a.ecm.ecm_id, a.annual_co2_savings_tons, a.installed_cost) for a in rm50.all_ecms]


class TestMunich50k:
    def test_within_budget_and_subset_of_phase1(self, rm50):
        fp = rm50.funded_package
        p1 = ids(next(p.ecms for p in rm50.phases if p.phase_number == 1))
        assert fp.total_gross_cost <= 50_000
        assert ids(fp.funded_measures) < p1
        assert fp.deferred_measures
        assert ids(fp.funded_measures) | ids(fp.deferred_measures) == p1
        assert fp.budget_period == "Phase 1 (2025–2027)"
        assert fp.headroom == pytest.approx(50_000 - fp.total_gross_cost)

    def test_every_deferral_has_a_reason(self, rm50):
        fp = rm50.funded_package
        for a in fp.deferred_measures:
            assert "remains" in fp.deferred_reason[(a.building.name, a.ecm.ecm_id)]

    def test_ranked_by_mac(self, rm50):
        macs = [b.mac for b in rm50.funded_package.bundles]
        assert macs == sorted(macs)

    def test_grants_separate_from_budget(self, rm50):
        fp = rm50.funded_package
        assert fp.total_estimated_grants > 0
        assert fp.total_estimated_grants == sum(a.beg_subsidy_eur + a.isfp_bonus_eur
                                                for a in fp.funded_measures)
        # The cheapest deferred bundle would fit if grants were netted off — it must not be bought
        cheapest = min(b.gross_cost for b in fp.bundles if not b.funded)
        assert cheapest > fp.headroom
        assert fp.total_gross_cost + cheapest > fp.budget_gross

    def test_savings_recalculated_sequentially(self, rm50):
        fp = rm50.funded_package
        ctx = rm50.locale_details["buildings"][0]["context"]
        funded = ids(fp.funded_measures)
        rerun, _ = run_sequence([a.ecm for a in fp.funded_measures], ctx, rm50.portfolio,
                                funded | ctx.in_place)
        assert fp.funded_energy_savings_kwh == sum(a.final_energy_savings_kwh for a in rerun)
        assert fp.funded_co2_savings_t == pytest.approx(sum(a.annual_co2_savings_tons for a in rerun),
                                                        abs=0.02)
        # Not copied from the full roadmap: S02 earns more when S01 is not in the package
        full = {a.ecm.ecm_id: a for a in rm50.all_ecms}
        s02 = next(a for a in fp.funded_measures if a.ecm.ecm_id == "ECM-DE-S02")
        assert "ECM-DE-S01" not in funded
        assert s02.annual_co2_savings_tons > full["ECM-DE-S02"].annual_co2_savings_tons

    def test_lower_than_full_roadmap(self, rm50):
        fp = rm50.funded_package
        assert fp.funded_co2_savings_t < rm50.total_co2_reduction_tons
        assert fp.target_gap_t > 0
        assert 0 < fp.target_achieved_pct < 100


class TestMunich150k:
    def test_all_phase1_funded_no_deferrals(self, rm150):
        fp = rm150.funded_package
        p1 = next(p for p in rm150.phases if p.phase_number == 1)
        assert ids(fp.funded_measures) == ids(p1.ecms)
        assert not fp.deferred_measures
        assert fp.total_gross_cost == pytest.approx(p1.total_installed_cost)
        assert fp.total_gross_cost <= 150_000

    def test_more_savings_than_50k(self, rm50, rm150):
        a, b = rm50.funded_package, rm150.funded_package
        assert b.funded_co2_savings_t > a.funded_co2_savings_t
        assert b.funded_energy_savings_kwh > a.funded_energy_savings_kwh
        assert b.target_gap_t < a.target_gap_t

    def test_full_phase1_package_equals_roadmap_phase1_savings_when_alone(self, rm150):
        # Phase 1 stacks first in the full roadmap too, so funding all of it reproduces those figures
        fp = rm150.funded_package
        p1 = next(p for p in rm150.phases if p.phase_number == 1)
        assert fp.funded_co2_savings_t == pytest.approx(
            sum(a.annual_co2_savings_tons for a in p1.ecms), abs=0.05)


class TestBundles:
    def test_bundle_deferred_whole(self):
        rm = run(150_000, phases=3)
        fp = rm.funded_package
        multi = [b for b in fp.bundles if len(b.member_ids) > 1 and not b.funded]
        assert multi, "expected a deferred prerequisite/companion bundle"
        funded = ids(fp.funded_measures)
        for b in multi:
            lead = rm.all_ecms[[a.ecm.ecm_id for a in rm.all_ecms].index(b.lead_id)]
            assert lead.ecm.ecm_id not in funded
            assert "prerequisites included" in b.reason
        # A02 needs A01: deferred together as "A01 + A02"
        assert any(set(b.member_ids) == {"ECM-DE-A01", "ECM-DE-A02"} for b in multi)
        assert fp.total_gross_cost <= 150_000

    def test_funded_bundle_includes_prerequisite(self):
        rm = run(400_000, phases=3)
        funded = ids(rm.funded_package.funded_measures)
        for a in rm.funded_package.funded_measures:
            for p in a.ecm.prerequisites + a.ecm.companions:
                ctx = rm.locale_details["buildings"][0]["context"]
                assert p in funded or p in ctx.in_place

    def test_zero_budget(self):
        fp = run(0).funded_package
        assert not fp.funded_measures and fp.total_gross_cost == 0
        assert fp.funded_co2_savings_t == 0


@pytest.fixture(scope="module")
def old_boiler():
    return run_german_analysis(portfolio(munich(boiler_age_years=30)), as_of=AS_OF)


class TestRegulatoryUrgency:
    def test_in_force_deadline_flagged_urgent(self, old_boiler):
        rules = {**REGULATORY_RULES, "GEG_72": replace(REGULATORY_RULES["GEG_72"], in_force=True)}
        fp = build_funded_package(old_boiler, 20_000, rules=rules)
        assert [u.measure.ecm.ecm_id for u in fp.urgent] == ["ECM-DE-H06"]
        u = fp.urgent[0]
        assert u.deadline_year <= fp.period_end
        assert u.shortfall == pytest.approx(u.bundle_gross_cost - fp.headroom)
        assert fp.urgent_unfunded == [u.measure]
        assert "ECM-DE-H06" not in ids(fp.funded_measures)

    def test_repealed_rule_not_urgent(self, old_boiler):
        fp = build_funded_package(old_boiler, 20_000)
        assert not fp.urgent
        assert fp.former_deadlines and "weggefallen" in fp.former_deadlines[0]

    def test_deadline_outside_period_not_urgent(self, rm50):
        # Munich boiler reaches 30 years in 2031 — outside Phase 1
        rules = {**REGULATORY_RULES, "GEG_72": replace(REGULATORY_RULES["GEG_72"], in_force=True)}
        fp = build_funded_package(rm50, 50_000, rules=rules)
        assert not fp.urgent and not fp.former_deadlines

    def test_funded_deadline_measure_not_urgent(self, old_boiler):
        rules = {**REGULATORY_RULES, "GEG_72": replace(REGULATORY_RULES["GEG_72"], in_force=True)}
        fp = build_funded_package(old_boiler, 500_000, rules=rules)
        assert "ECM-DE-H06" in ids(fp.funded_measures) and not fp.urgent


@pytest.fixture(scope="module")
def two_offices():
    a = munich(name="Office A")
    b = munich(name="Office B", area_m2=4_000, electricity_kwh=180_000,
               heating_fuel_kwh=420_000, lighting_led=True)
    return run_german_analysis(portfolio(a, b, capital_budget_eur=60_000), as_of=AS_OF)


class TestPortfolio:
    def test_shared_ceiling_and_breakdown(self, two_offices):
        fp = two_offices.funded_package
        assert fp.total_gross_cost <= 60_000
        assert sum(r["gross_cost"] for r in fp.per_building) == pytest.approx(fp.total_gross_cost)
        assert {r["building"] for r in fp.per_building} == {"Office A", "Office B"}
        assert "shared budget" in fp.prioritisation_method

    def test_cheapest_abatement_across_portfolio_first(self, two_offices):
        fp = two_offices.funded_package
        macs = [b.mac for b in fp.bundles]
        assert macs == sorted(macs)
        assert len({b.building for b in fp.bundles if b.funded}) == 2
