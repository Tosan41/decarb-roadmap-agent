"""
Regression tests for src/scope2 (Scope 2 evidence update + German two-bid pilot)
and for reproducibility of the existing US RFP comparison.

No network calls: SMARD data is read from the packaged CSV; US APIs are patched.
"""

import json
import os
import tempfile
from dataclasses import replace
from datetime import date
from unittest.mock import patch

import pytest

from src.impact_ppa.models import Technology
from src.impact_ppa.scope2 import criteria as C
from src.impact_ppa.scope2.additionality import assess_additionality
from src.impact_ppa.scope2.cobenefits import (
    assess_cobenefits, check_overlap, standard_weight_sets, us_dimension_scores,
    us_monetised_items, weight_sensitivity,
)
from src.impact_ppa.scope2.comparison import compare_bids, evidence_checklist, render_markdown
from src.impact_ppa.scope2.de_pilot import (
    bid_solar_battery_bavaria, bid_wind_brandenburg, german_buyer, pilot_bids,
)
from src.impact_ppa.scope2.hourly import (
    DE_LU_ZONAL, EU_GO_MARKET_2015, NOT_QUANTIFIED, QUANTIFIED, assess_hourly_matching, dispatch_storage,
)
from src.impact_ppa.scope2.models import (
    HOURS_PER_YEAR, AttributeEvidence, BuyerProfile, HourlyProfile, InstrumentType, Location,
    MonetisedBenefit, ProfileBasis, StorageSpec,
)
from src.impact_ppa.scope2.profiles import berlin_local_hours, load_smard_2025, office_load_profile
from src.impact_ppa.scope2.sources import ADOPTED, PROPOSED, SOURCES, get_source
from src.impact_ppa.scoring.synthesis import synthesize
from src.impact_ppa.models import DimensionScore


# ── Helpers ─────────────────────────────────────────────────────────────────

def _profile(values, qualified=True, basis=ProfileBasis.METERED):
    return HourlyProfile(list(values), basis, "test profile", 2025, qualified=qualified)


def _all_checks(comp):
    for b in comp["bids"]:
        yield from b["scope2_accounting"]["adopted_view"]["checks"]
        yield from b["scope2_accounting"]["proposed_view"]["checks"]


@pytest.fixture(scope="module")
def office_comp():
    return compare_bids(german_buyer("office"), pilot_bids())


# ── Evidence register ───────────────────────────────────────────────────────

class TestSources:
    def test_every_record_has_version_status_jurisdiction_date(self):
        for r in SOURCES.values():
            for f in ("version", "jurisdiction", "effective_date", "status", "url", "verification"):
                assert getattr(r, f).strip(), f"{r.id}.{f} empty"

    def test_adopted_and_proposed_ghgp_sources_are_separate(self):
        assert get_source("GHGP_S2_2015").status == ADOPTED
        assert get_source("GHGP_S2_PC_2025").status == PROPOSED
        assert get_source("GHGP_S2_STATUS_2026").status == PROPOSED

    def test_every_cited_source_exists(self, office_comp):
        for c in _all_checks(office_comp):
            for sid in c["source_ids"]:
                get_source(sid)

    def test_unknown_source_raises(self):
        with pytest.raises(KeyError):
            get_source("NOPE")


# ── Adopted vs proposed views ───────────────────────────────────────────────

class TestViews:
    def test_adopted_checks_are_qc1_to_qc8(self, office_comp):
        ids = [c["id"] for c in office_comp["bids"][0]["scope2_accounting"]["adopted_view"]["checks"]]
        assert ids == [f"QC{i}" for i in range(1, 9)]

    def test_proposed_view_is_labelled_and_separate(self, office_comp):
        for b in office_comp["bids"]:
            pv = b["scope2_accounting"]["proposed_view"]
            assert pv["label"] == "PROPOSED — not yet adopted"
            assert all(c["view"] == PROPOSED for c in pv["checks"])
            assert all(c["view"] == ADOPTED for c in b["scope2_accounting"]["adopted_view"]["checks"])

    def test_no_categorical_labels_or_fixed_readiness_scores(self, office_comp):
        md = render_markdown(office_comp).lower()
        for banned in ("future-proof", "future proof", "non-compliant", "readiness score", "/100 readiness"):
            assert banned not in md

    def test_markdown_has_proposed_banner(self, office_comp):
        assert "PROPOSED — not yet adopted" in render_markdown(office_comp)

    def test_eeg_market_premium_contradicts_qc2(self):
        bid = bid_wind_brandenburg()
        bid.attributes = replace(bid.attributes, receives_eeg_market_premium=True)
        checks = C.adopted_view(german_buyer("annual_only"), bid)
        qc2 = next(c for c in checks if c.id == "QC2")
        assert qc2.finding == C.CONTRADICTED
        assert "EEG_2023_S80" in qc2.source_ids
        assert C.instrument_qualification(checks)["summary"].startswith("Does not qualify on current evidence")

    def test_us_rec_for_german_buyer_fails_same_market(self):
        bid = bid_wind_brandenburg()
        bid.instrument = InstrumentType.UNBUNDLED_REC
        bid.generation_location = Location("Texas", 31.0, -100.0, "US", "ERCOT", "Texas")
        checks = C.adopted_view(german_buyer("annual_only"), bid)
        assert next(c for c in checks if c.id == "QC5").finding == C.CONTRADICTED

    def test_other_eu_country_meets_2015_same_market(self):
        bid = bid_wind_brandenburg()
        bid.generation_location = Location("Burgenland", 47.8, 16.7, "AT", "AT", "Burgenland")
        checks = C.adopted_view(german_buyer("annual_only"), bid)
        assert next(c for c in checks if c.id == "QC5").finding == C.EVIDENCED

    def test_missing_evidence_is_gap_not_failure(self):
        bid = bid_solar_battery_bavaria()
        q = C.instrument_qualification(C.adopted_view(german_buyer("annual_only"), bid))
        assert q["contradicted"] == []
        assert set(q["gaps"]) == {"QC2", "QC3", "QC7"}

    def test_qc8_is_buyer_gap_not_instrument_gap(self):
        checks = C.adopted_view(german_buyer("annual_only"), bid_wind_brandenburg())
        q = C.instrument_qualification(checks)
        assert "QC8" not in q["gaps"]
        assert any(g.startswith("QC8") for g in C.buyer_accounting_gaps(checks))

    def test_location_based_estimate_uses_uba_factor(self, office_comp):
        e = office_comp["bids"][0]["scope2_accounting"]["adopted_view"]["estimates"]
        assert e["location_based_tco2e"] == round(100_000 * 0.352)
        assert e["market_based_total_tco2e"] is None   # residual mix not loaded → open

    def test_unevidenced_instrument_not_counted_market_based(self, office_comp):
        solar = office_comp["bids"][1]["scope2_accounting"]["adopted_view"]["estimates"]
        assert solar["market_based_covered_mwh"] == 0


# ── Acceptance criteria ─────────────────────────────────────────────────────

class TestAcceptance:
    def test_two_bids_same_buyer_assumptions(self, office_comp):
        assert len(office_comp["bids"]) == 2
        loads = {b["scope2_accounting"]["proposed_view"]["hourly_matching"]["annual_load_mwh"]
                 for b in office_comp["bids"]}
        bases = {b["scope2_accounting"]["proposed_view"]["hourly_matching"]["load_basis"]
                 for b in office_comp["bids"]}
        assert loads == {100_000.0} and len(bases) == 1
        assert office_comp["buyer"]["load_location"]["bidding_zone"] == "DE-LU"
        gen_regions = {b["summary"]["generation_location"]["region"] for b in office_comp["bids"]}
        assert gen_regions == {"Brandenburg", "Bayern"}
        # buyer load location recorded separately from generation location
        assert office_comp["buyer"]["load_location"]["name"] == "Munich"

    def test_same_project_different_buyer_profiles_give_different_matching(self):
        bid = bid_wind_brandenburg()
        office = assess_hourly_matching(german_buyer("office"), bid)
        flat = assess_hourly_matching(german_buyer("flat_24_7"), bid)
        assert office.status == flat.status == QUANTIFIED
        assert office.annual_volume_coverage_pct == flat.annual_volume_coverage_pct
        assert office.matched_pct_no_storage != flat.matched_pct_no_storage

    def test_annual_only_buyer_not_quantified(self):
        r = assess_hourly_matching(german_buyer("annual_only"), bid_solar_battery_bavaria())
        assert r.status == NOT_QUANTIFIED
        assert r.matched_pct_no_storage is None and r.matched_pct_with_storage is None
        assert r.annual_volume_coverage_pct == 95.0          # still assessable
        assert any("annual data only" in x for x in r.reasons_not_quantified)
        assert r.open_conclusions

    def test_annual_only_generation_not_quantified(self):
        r = assess_hourly_matching(german_buyer("office"), bid_wind_brandenburg(with_profile=False))
        assert r.status == NOT_QUANTIFIED
        assert any("Project generation" in x for x in r.reasons_not_quantified)

    def test_unqualified_profile_not_quantified(self):
        buyer = german_buyer("office", qualified=False)
        r = assess_hourly_matching(buyer, bid_wind_brandenburg())
        assert r.status == NOT_QUANTIFIED
        assert any("not qualified" in x for x in r.reasons_not_quantified)

    def test_quantified_result_carries_basis_labels(self, office_comp):
        hm = office_comp["bids"][0]["scope2_accounting"]["proposed_view"]["hourly_matching"]
        assert "SYNTHETIC" in hm["load_basis"] and "FLEET PROXY" in hm["generation_basis"]

    def test_strong_cobenefits_coexist_with_unresolved_scope2(self, office_comp):
        solar = next(b for b in office_comp["bids"] if b["bid_id"] == "DE-PVBESS-BY")
        wind = next(b for b in office_comp["bids"] if b["bid_id"] == "DE-WIND-BB")
        assert solar["cobenefits"]["assessment"]["composite_score"] > 70
        assert solar["scope2_accounting"]["adopted_view"]["instrument_qualification"]["gaps"]
        assert solar["cobenefits"]["assessment"]["composite_score"] > wind["cobenefits"]["assessment"]["composite_score"]
        assert not wind["scope2_accounting"]["adopted_view"]["instrument_qualification"]["gaps"]

    def test_configurable_city(self):
        comp = compare_bids(german_buyer("flat_24_7", city="Hamburg", annual_mwh=80_000), pilot_bids())
        assert comp["buyer"]["load_location"]["name"] == "Hamburg"
        assert comp["bids"][0]["scope2_accounting"]["proposed_view"]["hourly_matching"]["annual_load_mwh"] == 80_000


# ── Hourly matching mechanics ───────────────────────────────────────────────

class TestHourly:
    def _bid(self, gen, storage=None):
        bid = bid_wind_brandenburg()
        bid.generation_profile = _profile(gen)
        bid.annual_generation_mwh = sum(gen)
        bid.contracted_share = 1.0
        bid.storage = storage
        return bid

    def _buyer(self, load):
        return BuyerProfile("t", Location("Munich", 48.1, 11.6, "DE", "DE-LU"), sum(load),
                            hourly_load=_profile(load))

    def test_hand_computed_match(self):
        gen = [2.0 if h % 2 == 0 else 0.0 for h in range(HOURS_PER_YEAR)]
        load = [1.0] * HOURS_PER_YEAR
        r = assess_hourly_matching(self._buyer(load), self._bid(gen))
        assert r.matched_mwh_no_storage == pytest.approx(4380.0)
        assert r.matched_pct_no_storage == 50.0
        assert r.annual_volume_coverage_pct == 100.0
        assert r.unmatched_surplus_mwh == pytest.approx(4380.0)

    def test_storage_shifts_surplus_with_losses(self):
        gen = [2.0 if h % 2 == 0 else 0.0 for h in range(HOURS_PER_YEAR)]
        load = [1.0] * HOURS_PER_YEAR
        st = StorageSpec(power_mw=5, energy_mwh=10, round_trip_efficiency=0.81)
        r = assess_hourly_matching(self._buyer(load), self._bid(gen, st))
        # 1 MWh surplus charged each even hour, 0.81 MWh delivered next hour
        assert r.matched_pct_with_storage == pytest.approx(100 * (4380 + 0.81 * 4380) / 8760, abs=0.1)
        assert r.storage_effect_pct_points > 0
        assert r.storage_losses_mwh == pytest.approx(0.19 * 4380, rel=0.01)

    def test_storage_caveats_when_evidence_missing(self, office_comp):
        hm = office_comp["bids"][1]["scope2_accounting"]["proposed_view"]["hourly_matching"]
        assert any("not contractually committed" in c for c in hm["storage_caveats"])
        assert any("re-timed" in c for c in hm["storage_caveats"])

    def test_dispatch_respects_limits(self):
        s = load_smard_2025()
        gen = [v / 1000 for v in s["solar_mwh"]]
        load = [sum(gen) / HOURS_PER_YEAR] * HOURS_PER_YEAR
        st = StorageSpec(power_mw=3, energy_mwh=6, round_trip_efficiency=0.86)
        d = dispatch_storage(gen, load, st)
        assert max(d.charged_mwh) <= 3 + 1e-9 and max(d.discharged_mwh) <= 3 + 1e-9
        assert max(d.soc_mwh) <= 6 + 1e-9 and min(d.soc_mwh) >= -1e-9
        assert d.total_discharged <= d.total_charged * 0.86 + 1e-6

    def test_grid_charging_rejected(self):
        with pytest.raises(ValueError):
            dispatch_storage([1.0] * 3, [1.0] * 3, StorageSpec(1, 1, grid_charging=True))

    def test_deliverability_rule_is_configurable(self):
        bid = bid_wind_brandenburg()
        bid.generation_location = Location("Burgenland", 47.8, 16.7, "AT", "AT")
        buyer = german_buyer("office")
        assert assess_hourly_matching(buyer, bid, DE_LU_ZONAL).deliverable is False
        assert assess_hourly_matching(buyer, bid, EU_GO_MARKET_2015).deliverable is True
        pv = C.proposed_view(buyer, bid, assess_hourly_matching(buyer, bid, DE_LU_ZONAL))
        assert next(c for c in pv if c.id == "P-QC5").finding == C.CONTRADICTED


# ── Electricity system, additionality ───────────────────────────────────────

class TestSystemAndAdditionality:
    def test_grid_ef_record(self, office_comp):
        ef = office_comp["bids"][0]["electricity_system"]["system_impact"]["grid_emission_factor"]
        assert ef["source_id"] == "UBA_CC_16_2026" and ef["data_year"] == 2025
        assert "import surplus" in ef["methodology"]

    def test_average_factor_labelled_estimate_and_marginal_open(self, office_comp):
        si = office_comp["bids"][0]["electricity_system"]["system_impact"]
        assert si["method_a_average_factor"]["label"].startswith("ESTIMATE")
        assert si["method_a_average_factor"]["t_co2e_per_year"] == round(90_000 * 0.352)
        assert si["method_b_marginal"] is None and si["open_items"]

    def test_marginal_factor_is_labelled_assumption(self):
        comp = compare_bids(german_buyer("office"), pilot_bids(), marginal_ef_t_per_mwh=0.6)
        mb = comp["bids"][0]["electricity_system"]["system_impact"]["method_b_marginal"]
        assert mb["label"].startswith("ASSUMPTION") and mb["t_co2e_per_year"] == round(90_000 * 0.6)

    def test_additionality_evidenced_vs_open(self, office_comp):
        wind, solar = office_comp["bids"]
        assert wind["electricity_system"]["additionality"]["missing_evidence"] == []
        assert solar["electricity_system"]["additionality"]["conclusion"].startswith("Open")

    def test_existing_plant_weakens_additionality(self):
        bid = bid_wind_brandenburg()
        bid.additionality = replace(bid.additionality, project_status="existing",
                                    commissioning_date=date(2010, 1, 1), ppa_cited_in_financing=False)
        a = assess_additionality(bid)
        assert a["weakening_evidence"]
        assert "15 years" in a["incrementality_note"]


# ── Co-benefits ─────────────────────────────────────────────────────────────

class TestCoBenefits:
    def test_gaps_by_dimension(self, office_comp):
        dims = office_comp["bids"][0]["cobenefits"]["assessment"]["dimensions"]
        assert dims["public_health"]["score"] is None
        assert len(dims["public_health"]["gaps"]) == 2
        assert any("habitat" in g for g in dims["ecosystem_services"]["gaps"])

    def test_missing_dimension_not_scored_as_zero(self, office_comp):
        cb = office_comp["bids"][0]["cobenefits"]["assessment"]
        assert "re-normalised" in cb["composite_basis"]
        scored = {d: v for d, v in cb["dimensions"].items() if v["score"] is not None}
        expect = sum(v["score"] * v["weight"] for v in scored.values()) / sum(v["weight"] for v in scored.values())
        assert cb["composite_score"] == pytest.approx(expect, abs=0.05)

    def test_full_coverage_matches_existing_synthesize(self, office_comp):
        cb = office_comp["bids"][1]["cobenefits"]["assessment"]
        dims = [DimensionScore(d, v["score"], {}, 0, 0, "", "", {}) for d, v in cb["dimensions"].items()]
        assert cb["composite_score"] == synthesize(*dims, weights=cb["weights"])["composite_score"]

    def test_weights_recorded(self):
        w = {"public_health": .1, "economic_development": .1, "ecosystem_services": .1,
             "community_benefits": .6, "grid_reliability": .1}
        assert assess_cobenefits(bid_solar_battery_bavaria(), w)["weights"] == w

    def test_bad_weights_rejected(self):
        with pytest.raises(ValueError):
            assess_cobenefits(bid_solar_battery_bavaria(), {"public_health": 1.0})

    def test_overlap_excluded_before_combining(self, office_comp):
        ov = office_comp["bids"][0]["cobenefits"]["overlap_check"]
        assert ov["overlap_found"]
        assert ov["excluded_overlaps"][0]["physical_quantity"] == "avoided_co2_t"
        assert len(ov["excluded_transfers"]) == 2
        assert ov["combined_after_overlap_check"] < ov["gross_sum_all_items"]

    def test_overlap_check_unit(self):
        items = [MonetisedBenefit("public_health", "a", 100, "EUR", "x"),
                 MonetisedBenefit("grid_reliability", "b", 100, "EUR", "x"),
                 MonetisedBenefit("ecosystem_services", "c", 50, "EUR", "y"),
                 MonetisedBenefit("community_benefits", "d", 30, "EUR", "z", valuation_kind="transfer")]
        ov = check_overlap(items)
        assert ov["gross_sum_all_items"] == 280 and ov["combined_after_overlap_check"] == 150

    def test_no_carbon_value_no_co2_items(self):
        comp = compare_bids(german_buyer("office"), pilot_bids(carbon_value=None))
        assert not comp["bids"][0]["cobenefits"]["overlap_check"]["overlap_found"]

    def test_weight_sensitivity_detects_rank_change(self):
        scores = {"A": {"public_health": 90, "economic_development": 10, "ecosystem_services": 50,
                        "community_benefits": 50, "grid_reliability": 50},
                  "B": {"public_health": 10, "economic_development": 90, "ecosystem_services": 50,
                        "community_benefits": 50, "grid_reliability": 50}}
        ws = weight_sensitivity(scores, standard_weight_sets())
        assert ws["ranking_changes"]
        assert ws["rankings"]["Emphasis: public_health 60%"]["ranking"][0] == "A"
        assert ws["rankings"]["Emphasis: economic_development 60%"]["ranking"][0] == "B"

    def test_weight_sensitivity_stable_case(self):
        scores = {"A": {d: 80 for d in ("public_health", "economic_development", "ecosystem_services",
                                         "community_benefits", "grid_reliability")},
                  "B": {d: 40 for d in ("public_health", "economic_development", "ecosystem_services",
                                         "community_benefits", "grid_reliability")}}
        assert weight_sensitivity(scores)["ranking_changes"] is False

    def test_pilot_reports_sensitivity_across_client_profiles(self, office_comp):
        names = list(office_comp["weight_sensitivity"]["rankings"])
        assert "Default (equal 20%)" in names and any(n.startswith("Profile:") for n in names)


# ── Profiles & models ───────────────────────────────────────────────────────

class TestProfilesAndModels:
    def test_smard_data_complete(self):
        s = load_smard_2025()
        assert all(len(v) == HOURS_PER_YEAR for v in s.values())
        assert 100e6 < sum(s["wind_onshore_mwh"]) < 115e6
        assert 450e6 < sum(s["load_mwh"]) < 490e6

    def test_local_time_dst(self):
        hours = berlin_local_hours()
        assert hours[0].hour == 1                      # 00:00 UTC Jan 1 = 01:00 CET
        assert hours[24 * 180].hour == 2               # ~30 Jun 00:00 UTC = 02:00 CEST

    def test_office_profile_total(self):
        assert office_load_profile(1000).total_mwh == pytest.approx(1000)

    def test_profile_validation(self):
        with pytest.raises(ValueError):
            HourlyProfile([1.0] * 10, ProfileBasis.METERED, "x", 2025)
        with pytest.raises(ValueError):
            HourlyProfile([1.0] * HOURS_PER_YEAR, ProfileBasis.METERED, "  ", 2025)

    def test_buyer_profile_total_mismatch(self):
        with pytest.raises(ValueError):
            BuyerProfile("x", Location("M", 0, 0, "DE", "DE-LU"), 5000, hourly_load=_profile([1.0] * HOURS_PER_YEAR))

    def test_bid_profile_total_mismatch(self):
        bid = bid_wind_brandenburg()
        with pytest.raises(ValueError):
            replace(bid, annual_generation_mwh=1.0)

    def test_duplicate_bid_ids_rejected(self):
        with pytest.raises(ValueError):
            compare_bids(german_buyer("office"), [bid_wind_brandenburg(), bid_wind_brandenburg()])

    def test_evidence_checklist_covers_both_bids(self, office_comp):
        rows = evidence_checklist(office_comp)
        names = [b["name"] for b in office_comp["bids"]]
        assert {r["item"] for r in rows} >= {"QC1", "QC8", "P-QC4", "P-QC5", "Hourly matching", "Additionality"}
        assert all(all(n in r for n in names) for r in rows)


# ── CLI ─────────────────────────────────────────────────────────────────────

class TestCLI:
    def test_writes_all_load_cases(self):
        from src.impact_ppa import pilot_cli as de_pilot
        with tempfile.TemporaryDirectory() as tmp:
            de_pilot.main(["--out", tmp])
            for case in ("annual_only", "office", "flat_24_7"):
                assert os.path.getsize(os.path.join(tmp, f"{case}.md")) > 1000
                with open(os.path.join(tmp, f"{case}.json")) as fh:
                    assert len(json.load(fh)["bids"]) == 2


# ── Existing US workflow stays reproducible ─────────────────────────────────

_FIPS = {"state_fips": "48", "county_fips": "113", "tract": "010100"}
_EIA = {"avg_retail_rate_cents_kwh": 12.5, "period": "2024-01", "source": "fallback"}

# Snapshot (examples/sample_projects.csv, patched APIs): composite score and the GROSS sum of
# dimension NPVs before the CO2 overlap check. Updated 2026-12-03 after the grid unit fixes
# (decarb value: removed ÷1000; T&D loss value: ×1000 kWh/MWh instead of ×10).
# Pre-fix gross values were A 378,785,465 / B 495,591,615 / C 370,673,635 / D 266,074,219 / E 390,921,412.
_US_SNAPSHOT = {
    "Bid A - West Texas Solar": (65.5, 456308716),
    "Bid B - Georgia Wind": (60.2, 672587828),
    "Bid C - AZ Solar+Storage": (69.5, 438776246),
    "Bid D - NC Community Solar": (62.2, 279921984),
    "Bid E - IL Wind Farm": (63.0, 580046176),
}

# Grand Unified NPV after the overlap check (gross less the grid CO2 valuation).
_US_NET_SNAPSHOT = {
    "Bid A - West Texas Solar": 378707864,
    "Bid B - Georgia Wind": 495414442,
    "Bid C - AZ Solar+Storage": 388482361,
    "Bid D - NC Community Solar": 269692774,
    "Bid E - IL Wind Farm": 390732098,
}


def _us_results():
    from src.impact_ppa.demo_fixtures import base_avert, base_census, base_ej
    from src.impact_ppa.batch_cli import load_projects_from_csv
    from src.impact_ppa.orchestrator import run_impact_analysis
    with patch("src.impact_ppa.orchestrator.geocode_to_fips", return_value=_FIPS), \
         patch("src.impact_ppa.orchestrator.fetch_ejscreen", return_value=base_ej()), \
         patch("src.impact_ppa.orchestrator.fetch_census", return_value=base_census()), \
         patch("src.impact_ppa.orchestrator.fetch_eia_rates", return_value=_EIA), \
         patch("src.impact_ppa.orchestrator.fetch_avert", return_value=base_avert()):
        return [run_impact_analysis(p, "k", "k") for p in load_projects_from_csv("src/impact_ppa/examples/sample_projects.csv")]


class TestUSReproducible:
    def test_us_scores_match_snapshot(self):
        for r in _us_results():
            composite, gross = _US_SNAPSHOT[r.project.name]
            dims = [r.public_health, r.economic_development, r.ecosystem_services,
                    r.community_benefits, r.grid_reliability]
            assert r.composite_score == composite                      # scores unchanged
            assert round(sum(d.monetized_npv for d in dims)) == gross  # dimension values unchanged
            # totals = gross less the grid CO2 valuation (counted once, in public health)
            assert r.grand_unified_npv == pytest.approx(gross - r.monetised_overlap["npv"], abs=1)
            assert r.monetised_overlap["npv"] == pytest.approx(r.grid_reliability.key_metrics["decarb_npv"])
            assert r.grand_unified_npv == _US_NET_SNAPSHOT[r.project.name]

    def test_overlap_still_excludes_full_corrected_grid_co2(self):
        """After the ÷1000 fix the grid CO2 value is material; the totals must still count CO2 once."""
        for r in _us_results():
            g = r.grid_reliability.key_metrics
            assert g["decarb_value_yr"] > 100_000            # corrected magnitude, not ~$k
            assert r.monetised_overlap["annual"] == g["decarb_value_yr"]
            assert r.monetised_overlap["npv"] == pytest.approx(g["decarb_npv"])

    def test_us_rfp_workbook_identical_across_runs(self):
        from openpyxl import load_workbook
        from src.impact_ppa.output.excel_rfp_scorer import generate_rfp_comparison
        with tempfile.TemporaryDirectory() as tmp:
            vals = []
            for i in range(2):
                p = os.path.join(tmp, f"rfp{i}.xlsx")
                generate_rfp_comparison(_us_results(), p)
                wb = load_workbook(p)
                vals.append({ws.title: [[c.value for c in row] for row in ws.iter_rows()] for ws in wb})
            assert vals[0] == vals[1]
            assert vals[0]["Summary"][2][1] == "Bid C - AZ Solar+Storage"   # top-ranked unchanged

    def test_us_overlap_check_agrees_with_us_totals(self):
        r = _us_results()[0]
        ov = check_overlap(us_monetised_items(r))
        assert ov["overlap_found"]   # CO2 valued in public health AND grid reliability
        assert {e["label"] for e in ov["excluded_overlaps"]} == {"Grid decarbonisation value"}
        assert r.monetised_overlap["items"][0]["excluded"].startswith("Grid reliability")

    def test_us_weight_sensitivity(self):
        ws = weight_sensitivity(us_dimension_scores(_us_results()))
        assert ws["base_ranking"][0] == "Bid C - AZ Solar+Storage"
        assert isinstance(ws["ranking_changes"], bool)


# ── US workbook: evidence-based Scope 2 section (replaces fixed readiness score) ──

from src.impact_ppa.models import OfftakeStructure  # noqa: E402
from src.impact_ppa.scope2.models import AdditionalityEvidence, Scope2Context  # noqa: E402
from src.impact_ppa.scope2.us_adapter import evaluate_us_scope2  # noqa: E402


def _us_with(offtake=None, ctx=None):
    r = _us_results()[0]
    if offtake is not None:
        r.project.offtake_structure = offtake
    r.scope2_context = ctx
    return r


def _us_buyer(load_profile=None):
    loc = Location("Dallas", 32.78, -96.80, "US", "ERCT", "Texas")
    if load_profile is None:
        return BuyerProfile("US buyer", loc, 200_000)
    return BuyerProfile("US buyer", loc, load_profile.total_mwh, hourly_load=load_profile)


_FULL_US_EVIDENCE = AttributeEvidence(
    registry="ERCOT REC program", certificates_transferred_to_buyer=True,
    cancellation_on_behalf_of_buyer=True, exclusive_claim_no_double_issuance=True,
    certificate_vintage_year=2025)


class TestUSScope2Evidence:
    def _findings(self, ev, view="adopted_checks"):
        return {c.id: c.finding for c in ev[view]}

    def test_no_evidence_gives_gaps_not_points(self):
        ev = evaluate_us_scope2(_us_with())
        f = self._findings(ev)
        assert f["QC3"] == C.GAP and f["QC5"] == C.GAP          # no registry/cancellation, no buyer
        assert ev["hourly_matching"].status == NOT_QUANTIFIED
        assert not ev["evidence_supplied"]

    def test_same_offtake_different_evidence_gives_different_results(self):
        bare = evaluate_us_scope2(_us_with(OfftakeStructure.VPPA))
        full = evaluate_us_scope2(_us_with(OfftakeStructure.VPPA,
                                           Scope2Context(buyer=_us_buyer(), attributes=_FULL_US_EVIDENCE)))
        cov = lambda ev: {g["group"]: g["evidenced"] for g in ev["adopted_coverage"]}
        assert cov(full)["Instrument"] > cov(bare)["Instrument"]
        assert cov(full)["Deliverability (same market)"] == 1 and cov(bare)["Deliverability (same market)"] == 0
        assert cov(full)["Temporal matching"] == 1 and cov(bare)["Temporal matching"] == 0

    def test_bundled_rec_conveys_attribute_vppa_needs_evidence(self):
        assert self._findings(evaluate_us_scope2(_us_with(OfftakeStructure.BUNDLED_RECS)))["QC1"] == C.EVIDENCED
        assert self._findings(evaluate_us_scope2(_us_with(OfftakeStructure.VPPA)))["QC1"] == C.GAP

    def test_community_solar_flags_rec_retention(self):
        ev = evaluate_us_scope2(_us_with(OfftakeStructure.COMMUNITY_SOLAR))
        qc1 = next(c for c in ev["adopted_checks"] if c.id == "QC1")
        assert qc1.finding == C.GAP and "retained" in qc1.gaps[0]

    def test_us_proposed_deliverability_stays_open(self):
        ev = evaluate_us_scope2(_us_with(ctx=Scope2Context(buyer=_us_buyer(), attributes=_FULL_US_EVIDENCE)))
        p5 = next(c for c in ev["proposed_checks"] if c.id == "P-QC5")
        assert p5.finding == C.OPEN and any("US deliverable boundary" in g for g in p5.gaps)
        assert all(c.view == PROPOSED for c in ev["proposed_checks"])

    def test_temporal_matching_quantified_with_profiles(self):
        r = _us_results()[0]
        from src.impact_ppa.models import calc_annual_generation
        gen = calc_annual_generation(r.project)
        shape = load_smard_2025()["solar_mwh"]
        gp = HourlyProfile([v * gen / sum(shape) for v in shape], ProfileBasis.FLEET_PROXY, "test proxy", 2025,
                           qualified=True)
        load = HourlyProfile([gen / HOURS_PER_YEAR] * HOURS_PER_YEAR, ProfileBasis.METERED, "flat", 2025,
                             qualified=True)
        ev = evaluate_us_scope2(_us_with(ctx=Scope2Context(buyer=_us_buyer(load), attributes=_FULL_US_EVIDENCE,
                                                           generation_profile=gp)))
        assert ev["hourly_matching"].status == QUANTIFIED
        assert 0 < ev["hourly_matching"].matched_pct_no_storage < 100

    def test_workbook_has_evidence_section_not_readiness_score(self):
        from openpyxl import load_workbook
        from src.impact_ppa.output.excel_workbook import generate_workbook
        texts = {}
        with tempfile.TemporaryDirectory() as tmp:
            for label, ctx in (("bare", None),
                               ("full", Scope2Context(buyer=_us_buyer(), attributes=_FULL_US_EVIDENCE))):
                p = os.path.join(tmp, f"{label}.xlsx")
                generate_workbook(_us_with(OfftakeStructure.VPPA, ctx), p)
                ws = load_workbook(p)["Grid Reliability"]
                texts[label] = " | ".join(str(c.value) for row in ws.iter_rows() for c in row if c.value)
        for t in texts.values():
            assert "READINESS" not in t.upper()
            assert "5a. ADOPTED" in t and "5b. PROPOSED — not yet adopted" in t
        assert "Evidence coverage — Instrument | 0 of 4 applicable checks evidenced" in texts["bare"]
        assert "Evidence coverage — Instrument | 4 of 4 applicable checks evidenced" in texts["full"]
        assert "Entwertung" not in texts["full"]

    def test_rfp_financial_summary_shows_overlap(self):
        from openpyxl import load_workbook
        from src.impact_ppa.output.excel_rfp_scorer import generate_rfp_comparison
        with tempfile.TemporaryDirectory() as tmp:
            p = os.path.join(tmp, "rfp.xlsx")
            generate_rfp_comparison(_us_results(), p)
            ws = load_workbook(p)["Financial Summary"]
            headers = [c.value for c in ws[2]]
            assert "Less: CO2 overlap" in headers and headers[-1] == "Grand Total NPV"
