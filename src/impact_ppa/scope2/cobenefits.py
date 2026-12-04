"""
Co-benefits on the same five dimensions as the US scorers, for bids whose
evidence is supplied as indicators (e.g. German bids, where EJScreen / Census /
eGRID / AVERT do not apply).

* assess_cobenefits()   — dimension scores from available indicators, with data,
                          scoring rules, weights, coverage and gaps by dimension.
* check_overlap()       — detects the same physical quantity monetised in more
                          than one dimension, and transfers, BEFORE combining.
* us_monetised_items()  — maps an existing US ImpactAnalysis onto the same
                          overlap check (read-only; US outputs are unchanged).
* weight_sensitivity()  — does changing the buyer's weights change the ranking?

Co-benefit scores are reported next to — never merged with — Scope 2 evidence.
"""

import json
import os
from collections import OrderedDict
from typing import Dict, List, Optional

from src.impact_ppa.scope2.models import DIMENSIONS, Bid, CoBenefitIndicator, MonetisedBenefit
from src.impact_ppa.scoring.synthesis import DEFAULT_WEIGHTS

# Indicator set expected for each dimension in the German pilot.
EXPECTED_INDICATORS: Dict[str, Dict[str, str]] = {
    "public_health": OrderedDict([
        ("avoided_air_pollutants", "Avoided NOx/SO2/PM emissions from displaced generation"),
        ("local_exposure_context", "Air-quality baseline / exposure of affected population"),
    ]),
    "economic_development": OrderedDict([
        ("local_jobs", "Local construction and O&M employment"),
        ("municipal_revenue", "Municipal trade tax (Gewerbesteuer) and lease income to the host region"),
    ]),
    "ecosystem_services": OrderedDict([
        ("land_use", "Land take and dual use (e.g. Agri-PV, farming between turbines)"),
        ("habitat_assessment", "Habitat/species assessment (protected areas, birds/bats)"),
        ("biodiversity_measures", "Committed biodiversity measures"),
    ]),
    "community_benefits": OrderedDict([
        ("municipal_participation", "Municipal financial participation (e.g. §6 EEG)"),
        ("citizen_ownership", "Citizen/community ownership share"),
        ("local_engagement", "Documented local consultation"),
    ]),
    "grid_reliability": OrderedDict([
        ("generation_timing", "Output in hours of low system wind+PV (computed from profile)"),
        ("flexibility", "Storage / flexibility contribution"),
        ("grid_congestion", "Connection in a congested grid area (redispatch exposure)"),
    ]),
}


def _load_weights(weights: Optional[dict]) -> dict:
    w = dict(weights or DEFAULT_WEIGHTS)
    if set(w) != set(DIMENSIONS):
        raise ValueError(f"Weights must cover exactly {DIMENSIONS}")
    if abs(sum(w.values()) - 1) > 0.01:
        raise ValueError(f"Weights must sum to 1.0, got {sum(w.values()):.3f}")
    return w


def assess_cobenefits(bid: Bid, weights: Optional[dict] = None,
                      computed: Optional[List[CoBenefitIndicator]] = None) -> dict:
    w = _load_weights(weights)
    indicators = list(bid.indicators) + list(computed or [])
    by_dim = {d: [i for i in indicators if i.dimension == d] for d in DIMENSIONS}

    dims = OrderedDict()
    for d in DIMENSIONS:
        present = {i.key: i for i in by_dim[d] if i.score_0_100 is not None}
        expected = EXPECTED_INDICATORS[d]
        gaps = [f"{label} ({k})" for k, label in expected.items() if k not in present]
        score = round(sum(i.score_0_100 for i in present.values()) / len(present), 1) if present else None
        dims[d] = {
            "weight": w[d],
            "score": score,
            "indicator_coverage": f"{len([k for k in expected if k in present])}/{len(expected)}",
            "indicators": [
                {"key": i.key, "label": i.label, "score": i.score_0_100, "value": i.value, "unit": i.unit,
                 "scoring_rule": i.scoring_rule, "source": i.source, "status": i.status}
                for i in by_dim[d]
            ],
            "gaps": gaps,
        }

    scored = {d: v for d, v in dims.items() if v["score"] is not None}
    covered_weight = sum(w[d] for d in scored)
    composite = (sum(v["score"] * w[d] for d, v in scored.items()) / covered_weight) if covered_weight else None
    return {
        "weights": w,
        "dimensions": dims,
        "composite_score": round(composite, 1) if composite is not None else None,
        "composite_basis": ("Weighted mean of dimension scores (same formula as src/scoring/synthesis.py)"
                            if len(scored) == len(DIMENSIONS) else
                            f"Weighted mean over {len(scored)}/5 dimensions with data — re-normalised over "
                            f"{covered_weight:.0%} of weight; missing dimensions are gaps, not zeros"),
        "total_gaps": sum(len(v["gaps"]) for v in dims.values()),
    }


# ── Overlap check ───────────────────────────────────────────────────────────

def check_overlap(items: List[MonetisedBenefit]) -> dict:
    """
    Group monetised items by the physical quantity they value.  The first item
    for each quantity is kept; later items for the same quantity are excluded
    from the combined total.  Transfers (payments between parties) are listed
    but excluded from the societal total.
    """
    kept, excluded, transfers = [], [], []
    seen: Dict[str, MonetisedBenefit] = {}
    for it in items:
        row = {"dimension": it.dimension, "label": it.label, "annual_value": round(it.annual_value),
               "currency": it.currency, "physical_quantity": it.physical_quantity, "basis": it.basis,
               "source": it.source}
        if it.valuation_kind == "transfer":
            transfers.append({**row, "reason": "Transfer between parties, not a net societal benefit"})
            continue
        if it.physical_quantity in seen:
            first = seen[it.physical_quantity]
            excluded.append({**row, "reason": f"Same quantity '{it.physical_quantity}' already valued in "
                                              f"{first.dimension} ('{first.label}')"})
            continue
        seen[it.physical_quantity] = it
        kept.append(row)
    currencies = {it.currency for it in items}
    gross = sum(it.annual_value for it in items)
    combined = sum(r["annual_value"] for r in kept)
    return {
        "currency": "/".join(sorted(currencies)) if currencies else "",
        "gross_sum_all_items": round(gross),
        "combined_after_overlap_check": round(combined),
        "kept": kept,
        "excluded_overlaps": excluded,
        "excluded_transfers": transfers,
        "overlap_found": bool(excluded),
    }


def us_monetised_items(result) -> List[MonetisedBenefit]:
    """Map a US ImpactAnalysis onto monetised items for the overlap check (no change to the US result)."""
    ph, ed, es, cb, gr = (result.public_health.key_metrics, result.economic_development.key_metrics,
                          result.ecosystem_services.key_metrics, result.community_benefits.key_metrics,
                          result.grid_reliability.key_metrics)
    items = [
        MonetisedBenefit("public_health", "Avoided CO2 at SCC", ph.get("co2_benefit", 0), "USD",
                         "avoided_co2_t", ph.get("avoided_co2_tons_yr"), basis="AVERT marginal CO2 × $51/t"),
        MonetisedBenefit("public_health", "Avoided SO2/NOx/PM2.5 health damages",
                         ph.get("so2_benefit", 0) + ph.get("nox_benefit", 0) + ph.get("pm25_benefit", 0),
                         "USD", "avoided_air_pollutants", basis="BenMAP benefit-per-ton"),
        MonetisedBenefit("grid_reliability", "Grid decarbonisation value", gr.get("decarb_value_yr", 0), "USD",
                         "avoided_co2_t", basis="generation × eGRID average EF × SCC"),
        MonetisedBenefit("grid_reliability", "Capacity value", gr.get("annual_capacity_value", 0), "USD",
                         "firm_capacity"),
        MonetisedBenefit("grid_reliability", "T&D loss avoidance", gr.get("td_loss_avoidance", 0), "USD",
                         "td_losses"),
        MonetisedBenefit("ecosystem_services", "Avoided thermal water use", es.get("water_value_yr", 0), "USD",
                         "avoided_water"),
        MonetisedBenefit("economic_development", "O&M wages", ed.get("annual_wages_om", 0), "USD", "om_wages"),
        MonetisedBenefit("economic_development", "Property tax", ed.get("annual_property_tax", 0), "USD",
                         "property_tax", valuation_kind="transfer"),
        MonetisedBenefit("economic_development", "Land lease payments", ed.get("annual_lease_payments", 0), "USD",
                         "land_lease", valuation_kind="transfer"),
        MonetisedBenefit("community_benefits", "IRA bonus credit (annualised)",
                         cb.get("ira_bonus_value", 0) / max(result.project.contract_term_years, 1), "USD",
                         "ira_bonus_credit", valuation_kind="transfer"),
    ]
    return items


# ── Weight sensitivity ──────────────────────────────────────────────────────

def standard_weight_sets(profiles_dir: Optional[str] = None) -> Dict[str, dict]:
    """Default weights, each client profile in client_profiles/, and single-dimension emphasis sets."""
    sets: Dict[str, dict] = OrderedDict()
    sets["Default (equal 20%)"] = dict(DEFAULT_WEIGHTS)
    pdir = profiles_dir or os.path.join(os.path.dirname(__file__), "..", "client_profiles")
    if os.path.isdir(pdir):
        for fn in sorted(os.listdir(pdir)):
            if fn.endswith(".json"):
                with open(os.path.join(pdir, fn), encoding="utf-8") as fh:
                    p = json.load(fh)
                sets[f"Profile: {p.get('client_name', fn)}"] = p["dimension_weights"]
    for d in DIMENSIONS:
        sets[f"Emphasis: {d} 60%"] = {k: (0.6 if k == d else 0.1) for k in DIMENSIONS}
    return sets


def _composite(scores: Dict[str, Optional[float]], w: dict) -> Optional[float]:
    avail = {d: s for d, s in scores.items() if s is not None}
    cw = sum(w[d] for d in avail)
    return round(sum(s * w[d] for d, s in avail.items()) / cw, 2) if cw else None


def weight_sensitivity(dimension_scores: Dict[str, Dict[str, Optional[float]]],
                       weight_sets: Optional[Dict[str, dict]] = None,
                       base_set: str = "Default (equal 20%)") -> dict:
    """
    dimension_scores: {bid_name: {dimension: score or None}}
    Returns the ranking under each weight set and whether it differs from the base ranking.
    """
    sets = weight_sets or standard_weight_sets()
    if base_set not in sets:
        base_set = next(iter(sets))
    rankings = OrderedDict()
    for name, w in sets.items():
        _load_weights(w)
        comps = {b: _composite(s, w) for b, s in dimension_scores.items()}
        order = sorted(comps, key=lambda b: (comps[b] is None, -(comps[b] or 0)))
        rankings[name] = {"ranking": order, "composites": comps}
    base = rankings[base_set]["ranking"]
    changed = [n for n, r in rankings.items() if r["ranking"] != base]
    return {
        "base_weight_set": base_set,
        "base_ranking": base,
        "rankings": rankings,
        "ranking_changes": bool(changed),
        "weight_sets_that_change_ranking": changed,
    }


def us_dimension_scores(results) -> Dict[str, Dict[str, float]]:
    """Adapter: list of US ImpactAnalysis → dimension_scores for weight_sensitivity()."""
    return {r.project.name: {d: getattr(r, d).score for d in DIMENSIONS} for r in results}
