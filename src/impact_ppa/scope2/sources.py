"""
Evidence register: every dated standard, programme, rule or dataset used by the
Scope 2 / German pilot modules, with version, jurisdiction, effective date,
current status and how it was verified.

Verification was performed on 2026-12-03 against the primary sources listed in
`url`.  Where a primary source could not be read, `verification` says so and the
status carries UNVERIFIED / ASSUMPTION so downstream outputs can label it.

Every check result in src/scope2 cites one or more `SourceRecord.id`s, so a
reader can trace each conclusion back to this register.
"""

from dataclasses import dataclass, asdict
from typing import Dict, List

# ── Status vocabulary ───────────────────────────────────────────────────────
ADOPTED = "ADOPTED"                                  # current adopted voluntary standard
PROPOSED = "PROPOSED — not yet adopted"              # consultation draft / working-group direction
IN_FORCE = "IN FORCE"                                # binding law currently applicable
DATA_PRELIMINARY = "DATA — preliminary/estimated"    # official statistics, not final
DATA = "DATA"                                        # observed dataset
REFERENCE_ONLY = "REFERENCE ONLY — not applicable to corporate Scope 2"
ASSUMPTION = "ASSUMPTION — user-configurable, not verified"
UNVERIFIED = "UNVERIFIED — primary text not confirmed"
MISSING = "MISSING — not loaded"
ILLUSTRATIVE = "ILLUSTRATIVE — not a real project"

VERIFIED_ON = "2026-12-03"


@dataclass(frozen=True)
class SourceRecord:
    id: str
    title: str
    publisher: str
    version: str
    jurisdiction: str
    effective_date: str
    status: str
    url: str
    verification: str
    notes: str = ""

    def to_dict(self) -> dict:
        return asdict(self)


_RECORDS: List[SourceRecord] = [
    SourceRecord(
        id="GHGP_S2_2015",
        title="GHG Protocol Scope 2 Guidance — an amendment to the GHG Protocol Corporate Standard",
        publisher="World Resources Institute / WBCSD (GHG Protocol)",
        version="2015 (January 2015); List of Corrections December 2022",
        jurisdiction="Global (voluntary corporate accounting standard)",
        effective_date="2015-01",
        status=ADOPTED,
        url="https://ghgprotocol.org/scope-2-guidance",
        verification=(
            f"PDF downloaded {VERIFIED_ON} from ghgprotocol.org; Table 7.1 'Scope 2 Quality Criteria' "
            "(Ch. 7) and the Ch. 7.5 market-boundary text ('The EU represents a multi-country market "
            "united by a set of common market rules and a regional connection') read verbatim. "
            "ghgprotocol.org (blog 2026-10-16, workshop overview 2026-11-10) confirms no revision adopted."
        ),
        notes="Current adopted guidance as of 2026-12-03.",
    ),
    SourceRecord(
        id="GHGP_S2_PC_2025",
        title="Public Consultation – Scope 2 (GHG Protocol Scope 2 Public Consultation Document)",
        publisher="GHG Protocol Independent Standards Board",
        version="Consultation draft, October 2025",
        jurisdiction="Global (voluntary)",
        effective_date="Not effective. Consultation 2025-10-20 to 2026-01-31",
        status=PROPOSED,
        url="https://ghgprotocol.org/sites/default/files/2025-10/GHG-Protocol-Scope2-Public-Consultation.pdf",
        verification=(
            f"PDF downloaded {VERIFIED_ON}; read §5.1.1 (QC4: instruments 'issued and redeemed for the same hour'), "
            "§5.1.2 (QC5 deliverability; zonal pricing boundaries for the ENTSO-E market), §6 (hourly-matching "
            "exemption threshold '[X] GWh/year' — value not set), §7 (legacy clause 'under consideration')."
        ),
        notes="Draft text only. Exemption threshold, legacy clause and effective dates are undecided.",
    ),
    SourceRecord(
        id="GHGP_S2_STATUS_2026",
        title="Scope 2 Market-based Method Update: From 2025-2026 Public Consultation to Current Status; "
              "Overview of the Outcomes from Scope 2 TWG Workshop",
        publisher="GHG Protocol",
        version="Blog 2026-10-16; Workshop overview 2026-11-10; Pulse update 2026-11-30",
        jurisdiction="Global (voluntary)",
        effective_date="Not effective. Consolidated public consultation planned Q2 2027; "
                       "joint GHGP-ISO Corporate Standard slated for publication Q4 2028",
        status=PROPOSED,
        url="https://ghgprotocol.org/blog/scope-2-market-based-method-update-2025-2026-public-consultation-current-status",
        verification=(
            f"Pages read {VERIFIED_ON}. Workshop overview PDF read verbatim: hourly comparison of purchases with use "
            "(not mandatory 24/7); incrementality 'recommends, but does not require' (e.g. last 15 years); "
            "phase-in starting with largest users, thresholds 'under development'; legacy treatment: "
            "'The TWG has not made a recommendation'. ISB direction: Method 1 (hourly, deliverability, "
            "incrementality) and Method 2 (2015 rules) until a to-be-determined date."
        ),
        notes="Working-group direction only; nothing adopted.",
    ),
    SourceRecord(
        id="UBA_CC_16_2026",
        title="Entwicklung der spezifischen Treibhausgas-Emissionen des deutschen Strommix in den Jahren 1990 - 2025 "
              "(Climate Change 16/2026)",
        publisher="Umweltbundesamt (Icha, Lauf)",
        version="March 2026 (news item 2026-03-23)",
        jurisdiction="Germany",
        effective_date="Data year 2025",
        status=DATA_PRELIMINARY,
        url="https://www.umweltbundesamt.de/system/files/medien/11850/publikationen/2026-03/16_2026_CC.pdf",
        verification=(
            f"PDF downloaded and text extracted {VERIFIED_ON}. 2025: 344 g CO2/kWh ('Hochgerechnete Werte'); "
            "352 g CO2e/kWh without upstream, 406 g CO2e/kWh with upstream ('vorläufige Daten'). "
            "2024: 353 g CO2/kWh (preliminary), 361 / 414 g CO2e/kWh."
        ),
        notes=(
            "Per kWh of electricity consumed in Germany; numerator is emissions of domestic generation "
            "(territorial). Import-surplus emissions are not counted (import surplus 18 TWh in 2025, preliminary), "
            "which UBA notes lowers the factor. Annual average factor — not marginal, not hourly."
        ),
    ),
    SourceRecord(
        id="EEG_2023_S80",
        title="§ 80 EEG 2023 Doppelvermarktungsverbot",
        publisher="Bundesamt für Justiz (gesetze-im-internet.de)",
        version="EEG 2023 (consolidated text as published on gesetze-im-internet.de)",
        jurisdiction="Germany",
        effective_date="In force (latest amendment date not confirmed)",
        status=IN_FORCE,
        url="https://www.gesetze-im-internet.de/eeg_2014/__80.html",
        verification=(
            f"Read {VERIFIED_ON}. §80(2): operators receiving a payment under §19 or §50 'dürfen Herkunftsnachweise "
            "... für diesen Strom nicht weitergeben'. Scope of §19 (market premium) not separately read."
        ),
        notes="Electricity receiving EEG payment cannot carry a passed-on HKN; Regionalnachweise (§79a) excepted.",
    ),
    SourceRecord(
        id="RED_ART19",
        title="Directive (EU) 2018/2001 Article 19 (Guarantees of origin), as amended by Directive (EU) 2023/2413",
        publisher="European Union (EUR-Lex)",
        version="Consolidated text 2024-07-16",
        jurisdiction="European Union",
        effective_date="In force (consolidated 2024-07-16); German transposition of time-stamp rules not verified",
        status=IN_FORCE,
        url="https://eur-lex.europa.eu/eli/dir/2018/2001",
        verification=(
            f"Read {VERIFIED_ON}. Art. 19(2): standard size 1 MWh, divisible to multiples of 1 Wh. "
            "Art. 19(3): valid 12 months after production. Art. 19(4): cancel at latest 6 months after end of "
            "validity. Art. 19(7)(a)(ii): electricity GOs time-stamped per imbalance settlement period."
        ),
        notes="Whether the German HKNR currently issues sub-monthly time-stamped HKN was NOT verified.",
    ),
    SourceRecord(
        id="UBA_HKNR",
        title="Herkunftsnachweisregister für Strom (HKNR)",
        publisher="Umweltbundesamt",
        version="Web page last updated 2026-09-08",
        jurisdiction="Germany",
        effective_date="Operating (HkRNDV in force since 2018-11-21 per UBA page)",
        status=IN_FORCE,
        url="https://www.umweltbundesamt.de/themen/klima-energie/erneuerbare-energien/herkunftsnachweisregister-fuer-strom",
        verification=(
            f"Read {VERIFIED_ON}: UBA operates the HKNR, receives generation data from grid operators, is an AIB member "
            "connected to the AIB Hub (EECS). Planned end of Regionalnachweise (usable until 2027-07-01 for 2026 "
            "supply) is a plan, not enacted. HkRNDV full text not retrieved (gesetze-im-internet slug 404)."
        ),
    ),
    SourceRecord(
        id="EU_RFNBO_2023_1184",
        title="Commission Delegated Regulation (EU) 2023/1184 (RFNBO methodology)",
        publisher="European Commission (OJ L 157, 20.6.2023)",
        version="Original text; consolidated version 2024-06-10 exists (changes not reviewed)",
        jurisdiction="European Union",
        effective_date="Entry into force 20 days after publication (derived: 2023-07-10)",
        status=REFERENCE_ONLY,
        url="https://eur-lex.europa.eu/eli/reg_del/2023/1184/oj",
        verification=(
            f"Read {VERIFIED_ON}. Scope (Art. 1) verbatim: RFNBO transport fuel production only. Temporal "
            "(monthly to 2029-12-31, hourly from 2030-01-01) and bidding-zone rules (Art. 6-7) verified only "
            "via recitals and a summary — operative wording UNVERIFIED."
        ),
        notes="Used only as an optional, labelled deliverability preset; NOT a Scope 2 rule.",
    ),
    SourceRecord(
        id="DE_LU_ZONE",
        title="DE-LU bidding zone",
        publisher="ENTSO-E / Bundesnetzagentur",
        version="Zone in use since 2018-10-01 (split of the DE-AT-LU zone)",
        jurisdiction="Germany, Luxembourg",
        effective_date="2018-10-01",
        status=UNVERIFIED,
        url="https://www.smard.de",
        verification=(
            "Split date not confirmed against primary legal text (BNetzA page 404; ACER decision not fetched). "
            "Indirect evidence: SMARD's DE-LU load series begins 2018-10-01 00:00 CET."
        ),
    ),
    SourceRecord(
        id="SMARD_2025",
        title="SMARD hourly generation (Wind onshore 4067, Photovoltaik 4068) and Netzlast (410), DE-LU, 2025",
        publisher="Bundesnetzagentur | SMARD.de",
        version="Downloaded 2026-12-03 (calendar year 2025, UTC hours)",
        jurisdiction="DE-LU bidding zone",
        effective_date="Data year 2025",
        status=DATA,
        url="https://www.smard.de/app/chart_data/",
        verification=(
            "8,760 hourly values per series, no gaps. Totals: onshore wind 107.2 TWh, PV 74.2 TWh "
            "(grid-fed generation reported by SMARD), Netzlast 470.7 TWh. Licence CC BY 4.0."
        ),
        notes="Fleet-aggregate shapes; not site-specific. Stored in src/scope2/data/smard_de_lu_2025_hourly.csv.",
    ),
    SourceRecord(
        id="AIB_RESIDUAL_MIX_DE",
        title="AIB European Residual Mix — Germany",
        publisher="Association of Issuing Bodies",
        version="Not loaded",
        jurisdiction="Germany",
        effective_date="n/a",
        status=MISSING,
        url="https://www.aib-net.org/facts/european-residual-mix",
        verification="Not retrieved or verified in this build. Market-based totals for unmatched load stay open.",
    ),
    SourceRecord(
        id="UBA_CLIMATE_COST",
        title="UBA Methodenkonvention climate cost rate (€/t CO2)",
        publisher="Umweltbundesamt",
        version="MK 3.2 (Oct 2024) central value €300 (EUR2024)/t for 2024 emissions per search result; "
                "superseded by MK 4.0 (2026)",
        jurisdiction="Germany",
        effective_date="n/a",
        status=ASSUMPTION,
        url="https://www.umweltbundesamt.de/daten/umwelt-wirtschaft/gesellschaftliche-kosten-von-umweltbelastungen",
        verification="Primary table (2026-07-06 PDF) could not be retrieved; value NOT verified.",
        notes="Only used when the caller passes carbon_value_eur_per_t explicitly.",
    ),
    SourceRecord(
        id="ILLUSTRATIVE_BIDS",
        title="German two-bid pilot input data",
        publisher="Impact PPA agent (this repository)",
        version="Pilot v1",
        jurisdiction="Germany",
        effective_date="n/a",
        status=ILLUSTRATIVE,
        url="src/scope2/de_pilot.py",
        verification="Synthetic bid parameters chosen for the pilot; not real projects or offers.",
    ),
]

SOURCES: Dict[str, SourceRecord] = {r.id: r for r in _RECORDS}


def get_source(source_id: str) -> SourceRecord:
    try:
        return SOURCES[source_id]
    except KeyError:
        raise KeyError(f"Unknown source id {source_id!r}; add it to src/scope2/sources.py") from None


def source_label(source_id: str) -> str:
    """Short citation with status, for inline use in outputs."""
    r = get_source(source_id)
    return f"{r.title} [{r.version}; {r.status}]"


def register_as_dicts(ids=None) -> List[dict]:
    ids = ids or list(SOURCES)
    return [SOURCES[i].to_dict() for i in ids]
