"""
Scope 2 evidence checks for a project analysed by the US pipeline.

Replaces the former fixed "Scope 2 Readiness Score" (points per offtake type).
Results come only from the bid's evidence:

* instrument      — mapped from the offtake structure, then QC1-QC3/QC6/QC7
                    checked against AttributeEvidence supplied for this bid
* deliverability  — QC5 (2015) and draft QC5 (US boundary undecided)
* temporal        — QC4 vintage (2015) and hourly matching (draft)

Evidence is attached through ImpactAnalysis.scope2_context (a Scope2Context).
When none is attached, every evidence-dependent check is reported as a gap.
"""

from typing import Optional

from src.impact_ppa.models import CAPACITY_FACTORS, OfftakeStructure, calc_annual_generation
from src.impact_ppa.scope2.criteria import (
    adopted_view, buyer_accounting_gaps, evidence_coverage, instrument_qualification, proposed_view,
)
from src.impact_ppa.scope2.hourly import US_EGRID_OPTION, assess_hourly_matching, no_buyer_match
from src.impact_ppa.scope2.models import Bid, InstrumentType, Location, Scope2Context
from src.impact_ppa.scope2.sources import ADOPTED, PROPOSED

OFFTAKE_TO_INSTRUMENT = {
    OfftakeStructure.PHYSICAL_PPA: (InstrumentType.PHYSICAL_PPA, ""),
    OfftakeStructure.VPPA: (InstrumentType.VPPA, "Financial settlement; attribute claim depends on REC transfer"),
    OfftakeStructure.AGGREGATED_PPA: (InstrumentType.VPPA,
                                      "Aggregated PPA treated as virtual — confirm physical/virtual structure"),
    OfftakeStructure.BUNDLED_RECS: (InstrumentType.BUNDLED_REC, ""),
    OfftakeStructure.COMMUNITY_SOLAR: (InstrumentType.COMMUNITY_SOLAR,
                                       "Subscription credits; REC ownership varies by programme"),
}


def us_bid(result, ctx: Scope2Context) -> Bid:
    p = result.project
    instrument, _ = OFFTAKE_TO_INSTRUMENT[p.offtake_structure]
    gen = calc_annual_generation(p)
    if ctx.generation_profile is not None:
        gen = ctx.generation_profile.total_mwh
    return Bid(
        bid_id=p.name,
        name=p.name,
        developer=p.developer or "",
        technology=p.technology,
        generation_location=Location(p.county, p.latitude, p.longitude, "US",
                                     result.grid_data.egrid_subregion, p.state),
        capacity_mw=p.capacity_mw,
        annual_generation_mwh=gen,
        instrument=instrument,
        contracted_share=ctx.contracted_share,
        contract_term_years=p.contract_term_years,
        storage=ctx.storage,
        generation_profile=ctx.generation_profile,
        attributes=ctx.attributes,
        additionality=ctx.additionality,
    )


def evaluate_us_scope2(result, ctx: Optional[Scope2Context] = None) -> dict:
    ctx = ctx or getattr(result, "scope2_context", None) or Scope2Context()
    bid = us_bid(result, ctx)
    buyer = ctx.buyer
    adopted = adopted_view(buyer, bid)
    match = assess_hourly_matching(buyer, bid, US_EGRID_OPTION) if buyer else no_buyer_match(bid, US_EGRID_OPTION)
    proposed = proposed_view(buyer, bid, match)
    instrument, note = OFFTAKE_TO_INSTRUMENT[result.project.offtake_structure]
    storage_note = ""
    if result.project.technology.name == "SOLAR_STORAGE" and ctx.storage is None:
        storage_note = ("Technology includes storage but no storage specification or dispatch terms were "
                        "supplied — its effect on temporal matching cannot be assessed")
    return {
        "instrument": instrument.value,
        "instrument_note": note,
        "evidence_supplied": any(v is not None for v in vars(ctx.attributes).values() if v != ""),
        "buyer_defined": buyer is not None,
        "adopted_checks": adopted,
        "adopted_coverage": evidence_coverage(adopted, ADOPTED),
        "instrument_qualification": instrument_qualification(adopted),
        "buyer_accounting_gaps": buyer_accounting_gaps(adopted),
        "proposed_checks": proposed,
        "proposed_coverage": evidence_coverage(proposed, PROPOSED),
        "hourly_matching": match,
        "storage_note": storage_note,
        "capacity_factor_used": result.project.capacity_factor or CAPACITY_FACTORS[result.project.technology],
    }
