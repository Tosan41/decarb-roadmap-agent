"""Building-level regulatory statements (EPBD MEPS, municipal heat planning).

Before: the modelled A+–H band (a benchmark — non-residential Energieausweise have no
class) was turned into an obligation ("grade F → EPBD MEPS renovation required by
2033") in the app, workbook and memo, and the heat-plan check merged publication,
designation and connection into one "pathway". Now:
- a MEPS finding needs a verified national threshold AND the building's certificate,
  and records the rule, its effective date, the evidence and its date;
- otherwise the outputs show the labelled benchmark and what to verify, with sources;
- heat planning reports three separate facts; a postcode match never confirms a
  district-heating pathway, and unverified choices are labelled scenario assumptions.
"""

import copy
import re
from datetime import date

import pytest

from src.de import regulatory, waermeplan
from src.de.models import (BuildingType, EpcEvidence, GermanBuilding, HeatingSystem,
                           WaermeplanPathway)
from src.de.normalization import normalize_german_building
from src.de.regulatory import (MEPS_ABOVE, MEPS_BELOW, MEPS_NOT_IN_SCOPE, MEPS_VERIFY,
                               NATIONAL_MEPS_THRESHOLDS, REGULATORY_RULES, MepsThreshold,
                               meps_assessment)
from src.de.waermeplan import (ASSUMED, CONFIRMED, NOT_VERIFIED, check_waermeplan,
                               heat_planning_facts)
from src.models import Locale, PortfolioInput
from src.orchestrator import run_decarb_analysis

AS_OF = date(2026, 12, 2)
# Wording that infers a building obligation from the modelled band
OBLIGATION = re.compile(r"renovation required by|must be renovated by|required by 20(30|33)|"
                        r"likely within the worst|likely in an EPBD MEPS band", re.I)

THRESHOLD = MepsThreshold(
    rule_key="TEST_MEPS", jurisdiction="Germany (federal) — test fixture",
    building_types=(), metric="primary", max_kwh_m2=180.0, comply_by=2030,
    version="Test-Verordnung v. 1.3.2027", effective=date(2027, 3, 1),
    source="https://example.invalid/meps")
CERT = EpcEvidence(certificate_id="BY-2025-000123", issued=date(2025, 4, 14),
                   kind="Bedarfsausweis", primary_kwh_m2=205.0, final_kwh_m2=160.0)


def munich(**kw) -> GermanBuilding:
    """The live app's Munich defaults (no pathway chosen, no certificate)."""
    base = dict(name="Bürogebäude München", building_type=BuildingType.OFFICE, plz="80331",
                city="München", din_zone=13, area_m2=1500, num_floors=3, year_built=1985,
                electricity_kwh=60_000, heating_system=HeatingSystem.GAS_BOILER,
                heating_fuel_kwh=165_000, boiler_age_years=25)
    base.update(kw)
    return GermanBuilding(**base)


def analyse(b):
    p = PortfolioInput(client_name="T", buildings=[b], base_year=2024, target_year=2035,
                       locale=Locale.DE)
    return run_decarb_analysis(p, as_of=AS_OF)


def norm_of(b):
    return normalize_german_building(b, 2024)


# ---------------------------------------------------------------------------
# Sources
# ---------------------------------------------------------------------------

class TestSources:
    @pytest.mark.parametrize("key", ["EPBD_ART9", "DE_MEPS_NONRES", "GMODG_86", "WPG_4",
                                     "WPG_23", "WPG_26_27"])
    def test_rule_records_complete(self, key):
        r = REGULATORY_RULES[key]
        assert r.jurisdiction and r.version and r.effective and r.status and r.verified
        assert r.source.startswith("https://") and "read 2 Dec 2026" in r.source

    def test_no_national_threshold_is_claimed(self):
        assert NATIONAL_MEPS_THRESHOLDS == []
        assert not REGULATORY_RULES["DE_MEPS_NONRES"].in_force
        assert not REGULATORY_RULES["EPBD_ART9"].in_force     # binds Member States, not owners

    def test_wpg_version_is_the_verified_consolidation(self):
        assert "BGBl. 2026 I Nr. 226" in REGULATORY_RULES["WPG_23"].version
        assert "keine rechtliche Außenwirkung" in REGULATORY_RULES["WPG_23"].status


# ---------------------------------------------------------------------------
# EPBD MEPS assessment
# ---------------------------------------------------------------------------

class TestMeps:
    def test_munich_grade_f_without_threshold(self):
        b = munich()
        n = norm_of(b)
        assert n.epc_class == "F"
        m = meps_assessment(b, n, AS_OF)
        assert m.status == MEPS_VERIFY and m.finding is None and not m.is_finding
        assert "benchmark band" in m.benchmark and ": F" in m.benchmark
        assert "not an Energieausweis class" in m.benchmark
        assert not OBLIGATION.search(m.headline + m.benchmark)
        assert any("transposing EPBD Art. 9(1)" in v for v in m.verify)
        assert any("Energieausweis" in v for v in m.verify)
        assert m.analysis_date == AS_OF
        assert {"EPBD_ART9", "DE_MEPS_NONRES"} <= set(m.rule_keys)

    def test_certificate_alone_is_not_a_finding(self):
        b = munich(epc_evidence=CERT)
        m = meps_assessment(b, norm_of(b), AS_OF)
        assert m.status == MEPS_VERIFY and m.finding is None
        assert not any("Energieausweis (registration" in v for v in m.verify)

    def test_threshold_without_certificate_is_not_a_finding(self):
        b = munich()
        m = meps_assessment(b, norm_of(b), AS_OF, thresholds=[THRESHOLD])
        assert m.status == MEPS_VERIFY and m.finding is None and m.threshold is THRESHOLD
        assert any("Energieausweis" in v for v in m.verify)

    def test_finding_links_rule_threshold_and_evidence(self):
        b = munich(epc_evidence=CERT)
        m = meps_assessment(b, norm_of(b), AS_OF, thresholds=[THRESHOLD])
        assert m.status == MEPS_ABOVE and m.is_finding
        for s in ("BY-2025-000123", "14 Apr 2025", "205", "180", "Test-Verordnung v. 1.3.2027",
                  "01 Mar 2027", "https://example.invalid/meps", "by 2030"):
            assert s in m.finding, s
        assert m.evidence_date == date(2025, 4, 14) and m.rule_keys == ["TEST_MEPS"]

    def test_finding_uses_certificate_not_model(self):
        # Model says band F (193 primary); the certificate says 150 → below the threshold
        b = munich(epc_evidence=EpcEvidence("BY-1", date(2025, 1, 1), primary_kwh_m2=150.0))
        m = meps_assessment(b, norm_of(b), AS_OF, thresholds=[THRESHOLD])
        assert m.status == MEPS_BELOW and "150" in m.finding

    def test_certificate_missing_metric(self):
        b = munich(epc_evidence=EpcEvidence("BY-1", date(2025, 1, 1), final_kwh_m2=150.0))
        m = meps_assessment(b, norm_of(b), AS_OF, thresholds=[THRESHOLD])
        assert m.status == MEPS_VERIFY and m.finding is None

    def test_threshold_scoped_to_other_building_types(self):
        t = MepsThreshold(**{**THRESHOLD.__dict__, "building_types": (BuildingType.RETAIL,)})
        b = munich(epc_evidence=CERT)
        assert meps_assessment(b, norm_of(b), AS_OF, thresholds=[t]).status == MEPS_VERIFY

    def test_residential_not_in_scope(self):
        b = munich(building_type=BuildingType.MULTIFAMILY)
        m = meps_assessment(b, norm_of(b), AS_OF)
        assert m.status == MEPS_NOT_IN_SCOPE and m.finding is None


# ---------------------------------------------------------------------------
# Municipal heat planning — three facts
# ---------------------------------------------------------------------------

_BUNDLED = copy.deepcopy(waermeplan._load())


def _data_with(**muni_fields):
    d = copy.deepcopy(_BUNDLED)
    m = next(x for x in d["municipalities"] if x["name"] == "München")
    m.update(muni_fields)
    return d


PUBLISHED = dict(plan_status="published", plan_published="2025-07-24",
                 plan_url="https://example.invalid/waermeplan")
DH_DECISION = {"pathway": "district_heating", "plz_ranges": [["80331", "80331"]],
               "decision_ref": "Satzung Wärmenetzgebiet Altstadt", "decided_on": "2026-09-15",
               "source": "https://example.invalid/satzung"}


class TestHeatPlanning:
    def test_postcode_only(self):
        wp = check_waermeplan("80331", as_of=AS_OF)
        assert wp.municipality == "München" and wp.designated_pathway is None
        hp = heat_planning_facts(munich(), wp, AS_OF)
        assert [hp[k].state for k in ("plan", "designation", "connection")] == [NOT_VERIFIED] * 3
        assert "suggested by postcode" in hp["plan"].detail
        assert "risi.muenchen.de" in hp["plan"].source
        assert "swm.de" in hp["connection"].source
        assert all(hp[k].action for k in ("plan", "designation", "connection"))
        assert hp["analysis_date"] == AS_OF

    def test_postcode_does_not_confirm_district_heating(self):
        b = munich(waermeplan_pathway=WaermeplanPathway.DISTRICT_HEATING,
                   district_heating_available=True)
        rm = analyse(b)
        bd = rm.locale_details["buildings"][0]
        hp = bd["heat_planning"]
        assert hp["designation"].state == ASSUMED and hp["connection"].state == ASSUMED
        assert hp["pathway_basis"].startswith("SCENARIO ASSUMPTION")
        assert bd["heat_generator"] == "ECM-DE-H08"          # still modelled as a scenario
        note = next(n for n in bd["selection_notes"] if "H08" in n)
        assert note.startswith("Scenario assumption") and "not confirmed by the operator" in note
        assert not any("Wärmeplan designates" in n for n in bd["selection_notes"])

    def test_published_plan_is_not_a_designation(self, monkeypatch):
        monkeypatch.setattr(waermeplan, "_load", lambda: _data_with(**PUBLISHED))
        wp = check_waermeplan("80331", as_of=AS_OF)
        hp = heat_planning_facts(munich(), wp, AS_OF)
        assert hp["plan"].state == CONFIRMED and "2025-07-24" in hp["plan"].detail
        assert hp["designation"].state == NOT_VERIFIED and wp.designated_pathway is None

    def test_designation_without_decision_record_ignored(self, monkeypatch):
        partial = {k: v for k, v in DH_DECISION.items() if k != "decision_ref"}
        monkeypatch.setattr(waermeplan, "_load",
                            lambda: _data_with(**PUBLISHED, designations=[partial]))
        assert check_waermeplan("80331", as_of=AS_OF).designated_pathway is None

    def test_unpublished_status_without_url_downgraded(self, monkeypatch):
        monkeypatch.setattr(waermeplan, "_load",
                            lambda: _data_with(plan_status="published", designations=[DH_DECISION]))
        wp = check_waermeplan("80331", as_of=AS_OF)
        assert wp.plan_status == "unverified" and wp.designated_pathway is None

    def test_verified_designation(self, monkeypatch):
        monkeypatch.setattr(waermeplan, "_load",
                            lambda: _data_with(**PUBLISHED, designations=[DH_DECISION]))
        b = munich(waermeplan_pathway=WaermeplanPathway.DISTRICT_HEATING)
        bd = analyse(b).locale_details["buildings"][0]
        hp = bd["heat_planning"]
        assert hp["designation"].state == CONFIRMED
        assert "Satzung Wärmenetzgebiet Altstadt" in hp["designation"].detail
        assert "2026-09-15" in hp["designation"].detail
        assert hp["designation"].source == "https://example.invalid/satzung"
        assert hp["pathway_basis"].startswith("Verified WPG §26 designation")
        assert any(n.startswith("Verified WPG §26 designation") for n in bd["selection_notes"])
        # Designation ≠ connection
        assert hp["connection"].state == NOT_VERIFIED

    def test_connection_confirmed_by_operator(self):
        b = munich(district_heating_available=True, dh_connection_evidence="SWM FW-1",
                   dh_connection_confirmed_on=date(2026, 11, 20))
        hp = heat_planning_facts(b, check_waermeplan("80331", as_of=AS_OF), AS_OF)
        assert hp["connection"].state == CONFIRMED and hp["connection"].source == "SWM FW-1"
        assert hp["connection"].as_of == date(2026, 11, 20) and "20 Nov 2026" in hp["connection"].detail
        assert hp["designation"].state == NOT_VERIFIED

    def test_existing_district_heating_supply(self):
        b = munich(heating_system=HeatingSystem.DISTRICT_HEATING)
        hp = heat_planning_facts(b, check_waermeplan("80331", as_of=AS_OF), AS_OF)
        assert hp["connection"].state == CONFIRMED and hp["designation"].state == NOT_VERIFIED


# ---------------------------------------------------------------------------
# Outputs agree (workbook + memo; app below)
# ---------------------------------------------------------------------------

def memo_text(rm, path):
    from src.output import pdf_exec_memo as memo
    out = []
    op, oc, osec, ob = memo._Doc.para, memo._Doc.callout, memo._Doc.section, memo._Doc.bullets
    memo._Doc.bullets = lambda self, items, *a, **k: (out.extend(items), ob(self, items, *a, **k))[1]
    memo._Doc.section = lambda self, t, *a, **k: (out.append(t), osec(self, t, *a, **k))[1]
    memo._Doc.para = lambda self, t, *a, **k: (out.append(t), op(self, t, *a, **k))[1]
    memo._Doc.callout = lambda self, kd, t: (out.append(f"[{kd}] {t}"), oc(self, kd, t))[1]
    try:
        memo.generate_exec_memo(rm, str(path), as_of=AS_OF)
    finally:
        memo._Doc.para, memo._Doc.callout, memo._Doc.section, memo._Doc.bullets = op, oc, osec, ob
    return "\n".join(out)


def workbook_text(rm, path):
    from openpyxl import load_workbook
    from src.output.excel_workbook_de import generate_german_workbook
    generate_german_workbook(rm, str(path))
    wb = load_workbook(path)
    return {ws.title: "\n".join(" | ".join(str(v) for v in row if v not in (None, ""))
                                for row in ws.iter_rows(values_only=True)) for ws in wb.worksheets}


class TestOutputs:
    @pytest.fixture(scope="class")
    def default(self, tmp_path_factory):
        rm = analyse(munich())
        d = tmp_path_factory.mktemp("de")
        return rm, workbook_text(rm, d / "w.xlsx"), memo_text(rm, d / "m.pdf")

    def test_benchmark_and_verification_everywhere(self, default):
        rm, wb, memo = default
        es, src = wb["Targets & Totals"], wb["Regulatory Sources"]
        for text in (es, memo):
            assert not OBLIGATION.search(text)
            assert "benchmark band on the residential A+–H scale" in text
            assert "EPBD MEPS: no building-level finding" in text
            assert "Energieausweis" in text
        assert "EPBD MEPS — verify (1)" in es
        assert "To verify: (1)" in memo
        assert not OBLIGATION.search(wb["Assumptions & Methodology"])
        assert "Analysis date: 02 Dec 2026" in src
        for key in ("EPBD_ART9", "DE_MEPS_NONRES", "WPG_23", "WPG_26_27"):
            r = REGULATORY_RULES[key]
            assert r.name in src and r.effective in src
        assert "Germany has enacted non-residential MEPS thresholds" in memo   # next steps / verify
        assert "Obtain the Energieausweis" in memo

    def test_heat_planning_three_facts(self, default):
        rm, wb, memo = default
        for q in ("Heat plan published", "Site in a designated area (WPG §26)",
                  "Network connection available"):
            assert q in wb["Targets & Totals"] and q in memo and q in wb["Regulatory Sources"]
        assert "Heating pathway modelled" in memo

    def test_finding_with_evidence_and_dates(self, monkeypatch, tmp_path):
        monkeypatch.setattr(regulatory, "NATIONAL_MEPS_THRESHOLDS", [THRESHOLD])
        rm = analyse(munich(epc_evidence=CERT))
        m = rm.locale_details["buildings"][0]["meps"]
        assert m.status == MEPS_ABOVE
        wb, memo = workbook_text(rm, tmp_path / "w.xlsx"), memo_text(rm, tmp_path / "m.pdf")
        assert m.finding in wb["Targets & Totals"] and m.finding in memo
        assert "BY-2025-000123" in wb["Regulatory Sources"] and "14 Apr 2025" in wb["Regulatory Sources"]


# ---------------------------------------------------------------------------
# App end to end (live Munich defaults)
# ---------------------------------------------------------------------------

def _app():
    pytest.importorskip("streamlit")
    from pathlib import Path
    from streamlit.testing.v1 import AppTest
    at = AppTest.from_file(str(Path(__file__).resolve().parents[1] / "app_decarb.py"),
                           default_timeout=240)
    at.run()
    at.switch_page("views/decarb_roadmap.py").run()      # the app opens on the home page
    at.radio(key="locale").set_value(Locale.DE.value).run()
    return at


def _text(at):
    return re.sub(r"<[^>]+>", " ", "\n".join(
        [e.label for e in at.expander] + [m.value for m in at.markdown]
        + [c.value for c in at.caption]))


def _results(at):
    at.session_state["step"] = 1
    at.run()
    at.button(key="btn_analyze").click().run()
    assert not at.exception
    at.session_state["step"] = 2
    at.run()
    base = _text(at)
    at.session_state["step"] = 3
    at.run()
    assert not at.exception
    return at.session_state["roadmap"], base, _text(at)


def test_app_munich_benchmark_and_verify():
    at = _app()
    rm, base, road = _results(at)
    assert rm.locale_details["buildings"][0]["epc_before"] == "F"
    for text in (base, road):
        assert not OBLIGATION.search(text)
        assert "Benchmark band" in text and "EPBD MEPS: no building-level finding" in text
        assert "To verify:" in text
    for q in ("Heat plan published: not verified", "Site in a designated area (WPG §26): not verified",
              "Network connection available: not verified"):
        assert q in road


def test_app_assumed_district_heating_is_labelled():
    at = _app()
    at.selectbox(key="de_pathway").set_value(WaermeplanPathway.DISTRICT_HEATING.value).run()
    at.checkbox(key="de_dh_avail").check().run()
    rm, base, road = _results(at)
    assert rm.portfolio.buildings[0].dh_connection_evidence == ""
    assert "Site in a designated area (WPG §26): scenario assumption" in road
    assert "Network connection available: scenario assumption" in road
    assert "SCENARIO ASSUMPTION (unverified): District heating area" in road


def test_app_energieausweis_input():
    at = _app()
    at.text_input(key="de_epc_id").set_value("BY-2025-000123").run()
    at.date_input(key="de_epc_issued").set_value(date(2025, 4, 14)).run()
    at.number_input(key="de_epc_primary").set_value(205.0).run()
    rm, _, road = _results(at)
    ev = rm.portfolio.buildings[0].epc_evidence
    assert ev.certificate_id == "BY-2025-000123" and ev.issued == date(2025, 4, 14)
    assert ev.primary_kwh_m2 == 205.0
    # Certificate alone, no national threshold → still no finding
    assert rm.locale_details["buildings"][0]["meps"].finding is None
