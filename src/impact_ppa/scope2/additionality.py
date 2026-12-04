"""
Additionality assessment from project-specific evidence.

There is no adopted additionality requirement in the 2015 Scope 2 Guidance; the
TWG direction (Nov 2026, PROPOSED) recommends but does not require incrementality.
This module therefore reports what the evidence shows about whether this PPA
plausibly caused new generation, and leaves the conclusion open when evidence
is missing.  It is not a compliance test.
"""

from typing import List

from src.impact_ppa.scope2.models import Bid


def assess_additionality(bid: Bid, as_of_year: int = 2026) -> dict:
    ev = bid.additionality
    a = bid.attributes
    supports: List[str] = []
    weakens: List[str] = []
    missing: List[str] = []

    if ev.project_status == "new_build":
        supports.append("Project is a new build")
    elif ev.project_status == "repowering":
        supports.append("Repowering (new capacity on an existing site) — the incremental share needs stating")
    elif ev.project_status == "existing":
        weakens.append("Existing plant: the PPA does not finance new capacity")
    else:
        missing.append("Project status (new build / existing / repowering)")

    if ev.ppa_signing_date and ev.commissioning_date:
        if ev.ppa_signing_date < ev.commissioning_date:
            supports.append(f"PPA signed ({ev.ppa_signing_date}) before commissioning ({ev.commissioning_date})")
        else:
            weakens.append(f"PPA signed ({ev.ppa_signing_date}) after commissioning ({ev.commissioning_date})")
    else:
        missing.append("PPA signing date and/or commissioning date")

    if ev.ppa_cited_in_financing is True:
        supports.append("Lender/financing documents cite this PPA as revenue support")
    elif ev.ppa_cited_in_financing is False:
        weakens.append("Financing does not rely on this PPA")
    else:
        missing.append("Evidence that the PPA was part of the project's financing")

    if a.receives_eeg_market_premium is True:
        weakens.append("Plant receives EEG payment: public support already underwrites revenue")
    elif a.receives_eeg_market_premium is None and bid.generation_location.country == "DE":
        missing.append("EEG support status")
    elif a.receives_eeg_market_premium is False:
        supports.append("No EEG payment for contracted volume (merchant/PPA-dependent revenue)")

    if ev.commissioning_date:
        age = as_of_year - ev.commissioning_date.year
        note = (f"Plant age at {as_of_year}: {max(age, 0)} years (TWG example threshold: last 15 years — "
                "PROPOSED, not adopted)")
    else:
        note = "Plant age unknown"

    if weakens and not supports:
        conclusion = "Evidence does not support a causal link between this PPA and new generation"
    elif missing:
        conclusion = f"Open — {len(missing)} evidence item(s) missing"
    elif weakens:
        conclusion = "Mixed evidence — see supporting and weakening items"
    else:
        conclusion = "Evidence supports that this PPA enabled new generation"

    return {
        "conclusion": conclusion,
        "supporting_evidence": supports,
        "weakening_evidence": weakens,
        "missing_evidence": missing,
        "incrementality_note": note,
        "basis": "Project-specific evidence; no adopted Scope 2 additionality rule exists (GHGP_S2_2015). "
                 "TWG incrementality direction is PROPOSED (GHGP_S2_STATUS_2026).",
        "source_ids": ["GHGP_S2_2015", "GHGP_S2_STATUS_2026", "EEG_2023_S80"],
    }
