"""
SBTi methodology reference — informational, never applied to the roadmap.

The analysis measures every target, "achieved" figure and gap against the user's own
planning target (PortfolioInput.target_reduction_pct, per scope, base → target year).
No SBTi version is selected and no SBTi-derived target is applied. This module holds
the dated rule text the app shows next to that planning target, and one reference
pathway, clearly labelled.

Checked against (2026-12-07):
  NTC_531  SBTi Corporate Near-Term Criteria V5.3.1, April 2026 (in effect 14 April 2026),
           the near-term criteria used with Corporate Net-Zero Standard V1.3.1.
           https://files.sciencebasedtargets.org/production/files/SBTi-criteria.pdf
  CNZS_TG  SBTi Services, Guide for Companies in the Transition to Corporate Net-Zero
           Standard Version 2.0, Version 1.0, June 2026.
           https://docs.sbtiservices.com/resources/GuideTransitionCorporateNetZeroStandardV2.pdf

What those documents do and do not say (so the app does not overstate them):
  - V1.3.1 / NTC V5.3.1: Scope 1+2 near-term targets must be 1.5°C-aligned (C15, C16);
    5-10 years from submission, base year no earlier than 2015 (C13); combined
    Scope 1+2 targets are permitted if each component meets its ambition (C20).
    The criteria text does not state a fixed "42% by 2030 regardless of base year".
    The 4.2%/yr linear Absolute Contraction Approach (ACA) rate is SBTi's
    target-setting-method value; it is not stated in the criteria text checked, so the
    app shows it as a reference pathway, not as a requirement.
  - V2.0: published June 2026; validation opens 1 Feb 2027; mandatory for submissions
    from 1 Feb 2028 (V1.3.1 closes for submissions on that date). Separate Scope 1 and
    Scope 2 targets covering 100% of each (C10, C12); base year = most recent year with
    comprehensive data (C4); near-term targets cover 5 years (C9); targets modelled on
    the physical (location-based) inventory (C9); Scope 1 by linear absolute reduction,
    SDA intensity or an Asset Decarbonization Plan (C10, C11); Scope 2 by low-carbon
    electricity alignment or absolute reduction (C12, C13). The transition guide states
    no annual percentage for the V2.0 linear trajectory, so the app computes none.
  - V2.0 Category A: from 2035 take responsibility for at least 1% of ongoing emissions,
    rising linearly to 100% of residual emissions at the net-zero year (Chapter 6);
    third-party limited assurance. Categories are set by emissions, financials and
    geography (Section B.3, Table 2 — not reproduced here).
  - V2.0 progress: report progress and undergo an End-of-Cycle assessment at the end of
    each target cycle (Chapter 5). The guide does not describe a "best-efforts" rule.
"""

from __future__ import annotations

CHECKED_ON = "2026-12-07"

SOURCES = {
    "NTC_531": {
        "title": "SBTi Corporate Near-Term Criteria V5.3.1",
        "date": "April 2026 (in effect 14 April 2026)",
        "url": "https://files.sciencebasedtargets.org/production/files/SBTi-criteria.pdf",
    },
    "CNZS_TG": {
        "title": "SBTi Services — Guide for Companies in the Transition to Corporate Net-Zero Standard V2.0",
        "date": "Version 1.0, June 2026",
        "url": "https://docs.sbtiservices.com/resources/GuideTransitionCorporateNetZeroStandardV2.pdf",
    },
}

ACA_RATE_PCT = 4.2       # SBTi Absolute Contraction Approach, 1.5°C (method value — see module doc)

INFORMATIONAL = ("Informational only — the analysis does not select an SBTi version or apply an "
                 "SBTi-derived target. Every target, 'achieved' figure and gap uses your planning target.")


def _cite(*ids: str) -> str:
    return "; ".join(f"{SOURCES[i]['title']}, {SOURCES[i]['date']}" for i in ids)


def aca_reference_pct(base_year: int, target_year: int) -> float:
    """ACA reference: 4.2%/yr linear from the base year, clamped to 0–100%."""
    return round(min(max(ACA_RATE_PCT * (target_year - base_year), 0.0), 100.0), 1)


def versions(base_year: int, target_year: int) -> dict:
    """V1.3.1 and V2.0 as the dated sources state them (see module doc)."""
    years = max(target_year - base_year, 0)
    return {
        "v1": {
            "name": "V1.3.1 (with Near-Term Criteria V5.3.1)",
            "status": "Accepted for target submissions before 1 February 2028",
            "valid_until": "January 31, 2028",
            "scope_treatment": ("Combined Scope 1+2 target permitted if each scope meets the 1.5°C "
                                "ambition (C20)"),
            "base_year_rule": "Base year no earlier than 2015 (C13)",
            "timeframe_rule": "5–10 years from submission (C13); 2030 target year recommended (R7)",
            "ambition_rule": "Scope 1 and 2: at least 1.5°C-aligned (C15, C16)",
            "annual_rate_pct": ACA_RATE_PCT,
            "total_required_pct": aca_reference_pct(base_year, target_year),
            "reference_basis": (f"Reference pathway: SBTi Absolute Contraction Approach, "
                                f"{ACA_RATE_PCT}%/yr linear × {years} yrs from {base_year} — a "
                                "method value, not stated in the criteria text"),
            "source": _cite("NTC_531"),
        },
        "v2": {
            "name": "V2.0",
            "status": "Published June 2026; validation opens 1 February 2027; mandatory from 1 February 2028",
            "mandatory_from": "February 1, 2028",
            "opens": "February 1, 2027",
            "scope_treatment": "Separate Scope 1 target AND separate Scope 2 target, 100% of each (C10, C12)",
            "base_year_rule": "Most recent year with comprehensive data (C4)",
            "timeframe_rule": "5 years from submission (C9)",
            "ambition_rule": ("Scope 1: linear absolute reduction, SDA intensity or Asset Decarbonization "
                              "Plan (C10, C11). Scope 2: low-carbon electricity alignment or absolute "
                              "reduction, modelled location-based (C9, C12, C13)"),
            "annual_rate_pct": None,
            "total_required_pct": None,
            "reference_basis": "No rate computed — the transition guide states no annual percentage",
            "source": _cite("CNZS_TG"),
        },
        "base_year": base_year,
        "target_year": target_year,
        "informational": INFORMATIONAL,
        "checked_on": CHECKED_ON,
    }


def target_basis(rm) -> dict:
    """What the results used: the user's planning target, and the SBTi reference beside it."""
    port = rm.portfolio
    ref = aca_reference_pct(port.base_year, port.target_year)
    pt = port.target_reduction_pct
    return {
        "planning_target_pct": pt,
        "base_year": port.base_year,
        "target_year": port.target_year,
        "applied_to": "Scope 1 and Scope 2 separately",
        "methodology_applied": "None — your planning target",
        "sbti_reference_pct": ref,
        "sbti_reference_label": f"SBTi ACA reference ({ACA_RATE_PCT}%/yr linear, informational)",
        "comparison": ("above" if pt > ref else "below" if pt < ref else "equal to"),
        "summary": (f"Planning target used: {pt:.0f}% per scope (Scope 1 and Scope 2 separately), "
                    f"{port.base_year}→{port.target_year}. SBTi methodology applied: none. For "
                    f"reference, the SBTi ACA pathway ({ACA_RATE_PCT}%/yr linear) gives {ref:.0f}% by "
                    f"{port.target_year}; your planning target is "
                    + ("above" if pt > ref else "below" if pt < ref else "equal to") + " it. V2.0 "
                    "states no annual rate, so no V2.0 target is computed."),
    }


def category_note(category_value: str) -> str:
    """What the sources say about the V2.0 company category (display only)."""
    if category_value == "Category A":
        return ("Category A (CNZS V2.0): ongoing-emissions responsibility from 2035 and third-party "
                "limited assurance apply. Check Section B.3, Table 2 of the Standard for your category "
                "and the full requirement set")
    return ("Category B (CNZS V2.0): the 2035 ongoing-emissions responsibility applies to Category A "
            "only. Check Section B.3, Table 2 of the Standard for your category and the full "
            "requirement set")
