"""
Scope 2 accounting checks for a buyer/bid pair.

Two separate views, never merged:

* adopted_view()  — GHG Protocol Scope 2 Guidance (2015), Table 7.1 Quality
                    Criteria QC1-QC8.  Status: ADOPTED.
* proposed_view() — GHG Protocol Scope 2 public consultation draft (Oct 2025)
                    and TWG direction (Nov 2026).  Every item is labelled
                    "PROPOSED — not yet adopted".

No score is produced.  Each check reports the evidence present, the evidence
missing, and the source behind the check.  Finding values:

    EVIDENCED   — evidence supplied that supports the criterion
    GAP         — evidence not supplied; conclusion open
    CONTRADICTED— evidence supplied that conflicts with the criterion
    N/A         — criterion does not apply to this instrument
    OPEN        — depends on an undecided element of a proposal
"""

from dataclasses import dataclass, asdict, field
from typing import List, Optional

from src.impact_ppa.scope2.models import (
    CERTIFICATE_INSTRUMENTS, GENERATOR_CONTRACTS, Bid, BuyerProfile, InstrumentType,
)
from src.impact_ppa.scope2.hourly import QUANTIFIED, HourlyMatchResult
from src.impact_ppa.scope2.sources import PROPOSED, ADOPTED

EVIDENCED = "EVIDENCED"
GAP = "GAP"
CONTRADICTED = "CONTRADICTED"
NA = "N/A"
OPEN = "OPEN"

PROPOSED_BANNER = "PROPOSED — not yet adopted"

# 2015 Table 7.1 wording (verbatim, abridged where marked)
QC_TEXT = {
    "QC1": "Convey the direct GHG emission rate attribute associated with the unit of electricity produced.",
    "QC2": "Be the only instruments that carry the GHG emission rate attribute claim associated with that "
           "quantity of electricity generation.",
    "QC3": "Be tracked and redeemed, retired, or canceled by or on behalf of the reporting entity.",
    "QC4": "Be issued and redeemed as close as possible to the period of energy consumption to which the "
           "instrument is applied.",
    "QC5": "Be sourced from the same market in which the reporting entity's electricity-consuming operations "
           "are located and to which the instrument is applied.",
    "QC6": "(Utility-specific emission factors) Be calculated based on delivered electricity, incorporating "
           "certificates sourced and retired on behalf of its customers. [abridged]",
    "QC7": "(Direct purchase from generators) Ensure all contractual instruments conveying emissions claims be "
           "transferred to the reporting entity only. [abridged]",
    "QC8": "An adjusted, residual mix ... shall be made available for consumer scope 2 calculations, or its "
           "absence shall be disclosed by the reporting entity.",
}

# Markets treated as one certificate market under 2015 Ch. 7.5 (EU) — country codes
_EU_CERT_MARKET = {"DE", "LU", "AT", "FR", "NL", "BE", "DK", "PL", "CZ", "ES", "PT", "IT",
                   "SE", "NO", "FI", "IE", "CH", "SI", "SK", "HR", "HU", "EE", "LV", "LT", "GR"}

_EEG_SOURCE = "EEG_2023_S80"


@dataclass
class Check:
    id: str
    criterion: str
    finding: str
    evidence: List[str] = field(default_factory=list)
    gaps: List[str] = field(default_factory=list)
    source_ids: List[str] = field(default_factory=list)
    view: str = ADOPTED

    def to_dict(self) -> dict:
        return asdict(self)


def _same_market(gen_country: str, load_country: str) -> bool:
    if gen_country == load_country:
        return True
    return gen_country in _EU_CERT_MARKET and load_country in _EU_CERT_MARKET


def _cert_name(bid: Bid) -> str:
    return "HKN/GO" if bid.generation_location.country in _EU_CERT_MARKET else "REC"


# ── ADOPTED view (2015) ─────────────────────────────────────────────────────

def adopted_view(buyer: Optional[BuyerProfile], bid: Bid) -> List[Check]:
    a = bid.attributes
    cert = _cert_name(bid)
    src = ["GHGP_S2_2015"]
    checks: List[Check] = []

    # QC1 — conveys the attribute
    c = Check("QC1", QC_TEXT["QC1"], GAP, source_ids=src + ["RED_ART19"])
    if bid.instrument in CERTIFICATE_INSTRUMENTS:
        c.finding = EVIDENCED
        c.evidence.append(f"Instrument is itself an attribute certificate ({bid.instrument.value})")
    elif a.certificates_transferred_to_buyer is True:
        c.finding = EVIDENCED
        c.evidence.append(f"Contract transfers {cert} for contracted volume to the buyer")
    elif bid.instrument == InstrumentType.COMMUNITY_SOLAR:
        c.gaps.append(f"Community solar: {cert}s are often retained by the project or utility — "
                      "no evidence they pass to the subscriber")
    elif a.certificates_transferred_to_buyer is False:
        c.finding = CONTRADICTED
        c.evidence.append(f"Contract states {cert} are NOT transferred — electricity alone conveys no attribute claim")
    else:
        c.gaps.append(f"No evidence that {cert} for the contracted volume are transferred to the buyer")
    checks.append(c)

    # QC2 — exclusive claim; EEG market premium blocks HKN pass-on (§80(2) EEG 2023)
    c = Check("QC2", QC_TEXT["QC2"], GAP, source_ids=src + [_EEG_SOURCE])
    if a.receives_eeg_market_premium is True:
        c.finding = CONTRADICTED
        c.evidence.append("Plant receives EEG payment: §80(2) EEG 2023 bars passing on HKN for that electricity")
    else:
        if a.receives_eeg_market_premium is None and bid.generation_location.country == "DE":
            c.gaps.append("EEG support status not evidenced (§80 EEG: EEG-paid electricity cannot pass on HKN)")
        elif a.receives_eeg_market_premium is False:
            c.evidence.append("Plant stated to receive no EEG payment for contracted volume")
        if a.exclusive_claim_no_double_issuance is True:
            c.evidence.append("Seller warrants no other instrument conveys the claim for this volume")
        elif a.exclusive_claim_no_double_issuance is False:
            c.finding = CONTRADICTED
            c.evidence.append("Seller indicates another instrument also carries the claim")
        else:
            c.gaps.append("No exclusivity / no-double-issuance warranty")
        if c.finding != CONTRADICTED and not c.gaps:
            c.finding = EVIDENCED
    checks.append(c)

    # QC3 — tracked and cancelled by/on behalf of the buyer
    c = Check("QC3", QC_TEXT["QC3"], GAP, source_ids=src + ["UBA_HKNR"])
    if a.registry:
        c.evidence.append(f"Tracking registry: {a.registry}" + (f" (account {a.registry_account_ref})"
                                                                 if a.registry_account_ref else ""))
    else:
        c.gaps.append("Registry not identified")
    if a.cancellation_on_behalf_of_buyer is True:
        term = "cancellation (Entwertung)" if cert == "HKN/GO" else "retirement/cancellation"
        c.evidence.append(f"Contract requires {term} of {cert} on the buyer's behalf")
    elif a.cancellation_on_behalf_of_buyer is False:
        c.finding = CONTRADICTED
        c.evidence.append(f"{cert} will not be cancelled for the buyer")
    else:
        c.gaps.append(f"No evidence of {cert} cancellation on the buyer's behalf")
    if c.finding != CONTRADICTED and not c.gaps:
        c.finding = EVIDENCED
    checks.append(c)

    # QC4 — vintage close to consumption period
    c = Check("QC4", QC_TEXT["QC4"], GAP, source_ids=src + ["RED_ART19"])
    if a.certificate_vintage_year is None:
        c.gaps.append(f"{cert} production period/vintage not stated")
    elif buyer is None:
        c.evidence.append(f"{cert} vintage {a.certificate_vintage_year}")
        c.gaps.append("Buyer reporting year not supplied — vintage alignment cannot be checked")
    elif a.certificate_vintage_year == buyer.reporting_year:
        c.finding = EVIDENCED
        c.evidence.append(f"{cert} vintage {a.certificate_vintage_year} = reporting year {buyer.reporting_year}")
    else:
        c.finding = CONTRADICTED
        c.evidence.append(f"{cert} vintage {a.certificate_vintage_year} differs from reporting year "
                          f"{buyer.reporting_year} (RED Art. 19(3): GOs valid 12 months after production)")
    if a.certificate_granularity:
        c.evidence.append(f"Certificate granularity stated: {a.certificate_granularity}")
    checks.append(c)

    # QC5 — same market
    g = bid.generation_location
    if buyer is None:
        c = Check("QC5", QC_TEXT["QC5"], GAP, source_ids=src)
        c.evidence.append(f"Generation: {g.name}, {g.region} ({g.country}, {g.bidding_zone})")
        c.gaps.append("Buyer load location not supplied — same-market check cannot be made")
    else:
        l = buyer.load_location
        c = Check("QC5", QC_TEXT["QC5"], EVIDENCED if _same_market(g.country, l.country) else CONTRADICTED,
                  source_ids=src)
        c.evidence.append(f"Generation: {g.name}, {g.region} ({g.country}, {g.bidding_zone}); "
                          f"load: {l.name} ({l.country}, {l.bidding_zone})")
        if c.finding == EVIDENCED and g.country != l.country:
            c.evidence.append("Different countries within the EU multi-country certificate market (2015 Ch. 7.5)")
        elif c.finding == EVIDENCED and g.country == "US":
            c.evidence.append("US treated as a single certificate market (2015 Ch. 7.5)")
    checks.append(c)

    # QC6 — utility-specific factors
    c = Check("QC6", QC_TEXT["QC6"], NA, source_ids=src)
    if bid.instrument == InstrumentType.SLEEVED_PPA:
        c.finding = EVIDENCED if a.supplier_not_claiming_attributes is True else GAP
        if c.finding == GAP:
            c.gaps.append("Sleeving supplier's Stromkennzeichnung must exclude the transferred HKN volume — "
                          "not evidenced")
        else:
            c.evidence.append("Supplier confirms transferred volume is excluded from its own disclosure")
    else:
        c.evidence.append("Applies only if the buyer uses a supplier-specific emission factor")
    checks.append(c)

    # QC7 — direct purchase from generators
    c = Check("QC7", QC_TEXT["QC7"], NA, source_ids=src)
    if bid.instrument in GENERATOR_CONTRACTS:
        ok = a.certificates_transferred_to_buyer is True and a.exclusive_claim_no_double_issuance is True
        bad = a.certificates_transferred_to_buyer is False or a.exclusive_claim_no_double_issuance is False
        c.finding = CONTRADICTED if bad else EVIDENCED if ok else GAP
        if c.finding == GAP:
            c.gaps.append("Transfer of all instruments to the buyer only, with no other issuance, not fully evidenced")
        elif ok:
            c.evidence.append("Instruments transferred to buyer only, no other issuance warranted")
    else:
        c.evidence.append("Not a direct generator contract")
    checks.append(c)

    # QC8 — residual mix
    c = Check("QC8", QC_TEXT["QC8"], GAP, source_ids=src + ["AIB_RESIDUAL_MIX_DE"])
    if buyer is not None and buyer.residual_mix_available is True:
        c.finding = EVIDENCED
        c.evidence.append("Residual mix factor available to buyer")
    else:
        rm = ("AIB European Residual Mix" if (buyer and buyer.load_location.country in _EU_CERT_MARKET)
              else "e.g. Green-e residual mix (US)" if (buyer and buyer.load_location.country == "US")
              else "market-specific residual mix")
        c.gaps.append(f"Residual mix factor for the buyer's market not loaded/verified ({rm}); "
                      "buyer must use it or disclose its absence")
    checks.append(c)
    return checks


BUYER_SIDE_CRITERIA = {"QC8"}   # buyer disclosure obligations, not properties of the instrument


def buyer_accounting_gaps(checks: List[Check]) -> List[str]:
    """Gaps in the buyer's own Scope 2 reporting evidence (separate from instrument qualification)."""
    return [f"{c.id}: {g}" for c in checks if c.id in BUYER_SIDE_CRITERIA for g in c.gaps]


def instrument_qualification(checks: List[Check]) -> dict:
    """Summarise the instrument criteria (QC1-QC7) of the adopted view, without a score or label."""
    inst = [c for c in checks if c.id not in BUYER_SIDE_CRITERIA]
    contradicted = [c.id for c in inst if c.finding == CONTRADICTED]
    gaps = [c.id for c in inst if c.finding == GAP]
    evidenced = [c.id for c in inst if c.finding == EVIDENCED]
    if contradicted:
        summary = (f"Does not qualify on current evidence — evidence contradicts {', '.join(contradicted)}"
                   + (f"; gaps also in {', '.join(gaps)}" if gaps else ""))
    elif gaps:
        summary = f"Qualification open — evidence missing for {', '.join(gaps)}"
    else:
        summary = "All applicable criteria evidenced (subject to document verification/assurance)"
    return {"view": ADOPTED, "source_id": "GHGP_S2_2015", "summary": summary,
            "evidenced": evidenced, "gaps": gaps, "contradicted": contradicted}


def scope2_estimates(buyer: BuyerProfile, bid: Bid, checks: List[Check], grid_ef_t_per_mwh: float) -> dict:
    """Location-based total and the market-based position (adopted method)."""
    lb = buyer.annual_consumption_mwh * grid_ef_t_per_mwh
    covered = min(bid.contracted_annual_mwh, buyer.annual_consumption_mwh)
    instrument_ok = all(c.finding in (EVIDENCED, NA) for c in checks if c.id not in BUYER_SIDE_CRITERIA)
    out = {
        "location_based_tco2e": round(lb),
        "location_based_basis": f"{buyer.annual_consumption_mwh:,.0f} MWh × {grid_ef_t_per_mwh:.3f} tCO2e/MWh "
                                "(UBA 2025 THG ohne Vorketten, preliminary)",
        "market_based_covered_mwh": round(covered) if instrument_ok else 0,
        "market_based_covered_basis": (
            "Annual volume matching (2015 method) — instruments evidenced" if instrument_ok
            else "Not counted: instrument criteria not fully evidenced"),
        "market_based_uncovered_mwh": round(buyer.annual_consumption_mwh - (covered if instrument_ok else 0)),
        "market_based_total_tco2e": None,
        "market_based_total_note": "Open — residual mix factor for uncovered load not loaded (AIB_RESIDUAL_MIX_DE)",
    }
    if buyer.residual_mix_available:
        out["market_based_total_note"] = "Residual mix available to buyer but value not supplied to this tool"
    return out


# ── PROPOSED view ───────────────────────────────────────────────────────────

def proposed_view(buyer: Optional[BuyerProfile], bid: Bid, match: HourlyMatchResult) -> List[Check]:
    a = bid.attributes
    pc = ["GHGP_S2_PC_2025"]
    st = ["GHGP_S2_STATUS_2026"]
    checks: List[Check] = []

    # P-QC4 hourly temporal correlation
    c = Check("P-QC4", "Draft QC4: instruments issued and redeemed for the same hour as consumption; where hourly "
              "instruments are unavailable, production load profiles combined with monthly/annual instruments.",
              OPEN, source_ids=pc, view=PROPOSED)
    if match.status == QUANTIFIED:
        c.evidence.append(f"Hourly matched share of load: {match.matched_pct_no_storage}% without storage"
                          + (f", {match.matched_pct_with_storage}% with storage dispatch"
                             if match.storage_discharged_mwh is not None else "")
                          + f" (annual volume coverage {match.annual_volume_coverage_pct}%)")
        c.evidence.append(f"Load basis: {match.load_basis}")
        c.evidence.append(f"Generation basis: {match.generation_basis}")
        c.gaps.extend(match.storage_caveats[1:] if match.storage_caveats else [])
    else:
        c.gaps.extend(match.reasons_not_quantified)
    if a.certificate_granularity == "hourly":
        c.evidence.append("Hourly certificates stated available")
    else:
        c.gaps.append(f"Hourly certificates not evidenced (stated granularity: {a.certificate_granularity or 'none'})"
                      " — draft allows production profiles as a fallback")
    checks.append(c)

    # P-QC5 deliverability
    finding = OPEN if match.deliverable is None else EVIDENCED if match.deliverable else CONTRADICTED
    c = Check("P-QC5", "Draft QC5: instruments from generation deliverable to the load — zonal pricing "
              "boundaries for the ENTSO-E market; US boundary '[to be determined]'.", finding,
              source_ids=pc, view=PROPOSED)
    c.evidence.append(f"Rule applied: {match.deliverability_rule} [{match.deliverability_rule_status}] — "
                      f"{match.deliverability_note}")
    if match.deliverable is None:
        c.gaps.append(match.deliverability_note)
    if bid.generation_location.country == "US" and finding != OPEN:
        c.finding = OPEN
        c.gaps.append("Draft does not fix the US deliverable boundary (eGRID / 45V regions / balancing "
                      "authority) — result shown under the option applied only")
    checks.append(c)

    # Exemption threshold
    c = Check("P-EXEMPT", "Draft §6: hourly-matching exemption threshold ([X] GWh/year and/or SME category).",
              OPEN, source_ids=pc + st, view=PROPOSED)
    if buyer is not None:
        c.evidence.append(f"Buyer consumption in {buyer.load_location.bidding_zone}: "
                          f"{buyer.annual_consumption_mwh / 1000:,.1f} GWh/year")
    else:
        c.gaps.append("Buyer consumption not supplied")
    c.gaps.append("Threshold value not set in draft; TWG phase-in thresholds 'under development' (Nov 2026)")
    checks.append(c)

    # Legacy clause
    c = Check("P-LEGACY", "Draft §7: legacy clause / transition treatment for contracts signed under 2015 rules.",
              OPEN, source_ids=pc + st, view=PROPOSED)
    sd = bid.additionality.ppa_signing_date
    c.evidence.append(f"PPA signing date: {sd.isoformat() if sd else 'not stated'}")
    c.gaps.append("Legacy treatment undecided: 'The TWG has not made a recommendation' (overview 2026-11-10)")
    checks.append(c)

    # Incrementality (TWG direction)
    c = Check("P-INCR", "TWG direction: incrementality recommended, not required (e.g. built in last 15 years "
              "or supported by long-term contract); share of incremental purchases to be reported.",
              OPEN, source_ids=st, view=PROPOSED)
    cod = bid.additionality.commissioning_date
    if cod:
        c.evidence.append(f"Commissioning date {cod.isoformat()}; status {bid.additionality.project_status}")
    else:
        c.gaps.append("Commissioning date not stated")
    c.evidence.append(f"Contract term {bid.contract_term_years} years")
    checks.append(c)
    return checks


# ── Evidence coverage (per view, never mixed) ───────────────────────────────

COVERAGE_GROUPS = {
    ADOPTED: {"Instrument": ["QC1", "QC2", "QC3", "QC6", "QC7"],
              "Deliverability (same market)": ["QC5"],
              "Temporal matching": ["QC4"]},
    PROPOSED: {"Deliverability": ["P-QC5"],
               "Temporal matching (hourly)": ["P-QC4"]},
}


def evidence_coverage(checks: List[Check], view: str) -> List[dict]:
    """
    For one view, count per group how many applicable checks are evidenced,
    open/gap, or contradicted.  Derived only from the bid's evidence — there is
    no fixed number per offtake type or technology.
    """
    by_id = {c.id: c for c in checks}
    out = []
    for group, ids in COVERAGE_GROUPS[view].items():
        cs = [by_id[i] for i in ids if i in by_id and by_id[i].finding != NA]
        out.append({
            "view": view,
            "group": group,
            "applicable": len(cs),
            "evidenced": sum(c.finding == EVIDENCED for c in cs),
            "open": [c.id for c in cs if c.finding in (GAP, OPEN)],
            "contradicted": [c.id for c in cs if c.finding == CONTRADICTED],
        })
    return out
