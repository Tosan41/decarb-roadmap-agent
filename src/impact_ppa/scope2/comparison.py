"""
Bid comparison under common buyer assumptions.

For each bid three separate result blocks are produced:

  1. scope2_accounting   — adopted view (2015 QC1-QC8), instrument qualification,
                           location/market-based position, and a separate
                           PROPOSED view including hourly matching.
  2. electricity_system  — system-impact estimate, grid EF record, additionality.
  3. cobenefits          — dimension scores with data/weights, gaps by dimension,
                           overlap check on monetised items.

Across bids: weight sensitivity of the co-benefit ranking.  Nothing in block 3
feeds blocks 1-2 or vice versa; a high co-benefit score can sit next to open
Scope 2 evidence.
"""

from typing import Dict, List, Optional

from src.impact_ppa.scope2.additionality import assess_additionality
from src.impact_ppa.scope2.cobenefits import assess_cobenefits, check_overlap, standard_weight_sets, weight_sensitivity
from src.impact_ppa.scope2.criteria import (
    PROPOSED_BANNER, adopted_view, buyer_accounting_gaps, instrument_qualification, proposed_view,
    scope2_estimates,
)
from src.impact_ppa.scope2.hourly import DE_LU_ZONAL, DeliverabilityRule, assess_hourly_matching
from src.impact_ppa.scope2.models import Bid, BuyerProfile, CoBenefitIndicator
from src.impact_ppa.scope2.sources import register_as_dicts
from src.impact_ppa.scope2.system_impact import UBA_2025, assess_system_impact, timing_indicator


def _timing_indicator_score(bid: Bid) -> List[CoBenefitIndicator]:
    """Computed grid_reliability indicator from the bid's own generation profile."""
    if bid.generation_profile is None:
        return []
    ti = timing_indicator(bid.generation_profile.values_mwh)
    share = ti["generation_weighted_wind_pv_share_of_load_pct"]
    return [CoBenefitIndicator(
        dimension="grid_reliability", key="generation_timing",
        label="Output timing vs system wind+PV",
        score_0_100=round(max(0.0, min(100.0, 100 - share)), 1),
        value=share, unit="% generation-weighted DE-LU wind+PV share of load",
        scoring_rule="100 − generation-weighted wind+PV share of load (SMARD 2025)",
        source=f"SMARD_2025; profile basis: {bid.generation_profile.basis.value}",
        status="computed",
    )]


def compare_bids(
    buyer: BuyerProfile,
    bids: List[Bid],
    weights: Optional[dict] = None,
    rule: DeliverabilityRule = DE_LU_ZONAL,
    marginal_ef_t_per_mwh: Optional[float] = None,
    weight_sets: Optional[Dict[str, dict]] = None,
) -> dict:
    if len({b.bid_id for b in bids}) != len(bids):
        raise ValueError("bid_id values must be unique")
    out_bids = []
    dim_scores = {}
    for bid in bids:
        adopted = adopted_view(buyer, bid)
        match = assess_hourly_matching(buyer, bid, rule)
        proposed = proposed_view(buyer, bid, match)
        cob = assess_cobenefits(bid, weights, computed=_timing_indicator_score(bid))
        dim_scores[bid.name] = {d: v["score"] for d, v in cob["dimensions"].items()}
        out_bids.append({
            "bid_id": bid.bid_id,
            "name": bid.name,
            "data_label": bid.data_label,
            "summary": {
                "developer": bid.developer,
                "technology": bid.technology.value,
                "instrument": bid.instrument.value,
                "generation_location": vars(bid.generation_location),
                "capacity_mw": bid.capacity_mw,
                "storage": vars(bid.storage) if bid.storage else None,
                "annual_generation_mwh": bid.annual_generation_mwh,
                "contracted_share": bid.contracted_share,
                "contracted_annual_mwh": round(bid.contracted_annual_mwh),
                "contract_term_years": bid.contract_term_years,
            },
            "scope2_accounting": {
                "adopted_view": {
                    "label": "ADOPTED — GHG Protocol Scope 2 Guidance (2015)",
                    "checks": [c.to_dict() for c in adopted],
                    "instrument_qualification": instrument_qualification(adopted),
                    "buyer_accounting_gaps": buyer_accounting_gaps(adopted),
                    "estimates": scope2_estimates(buyer, bid, adopted, UBA_2025["co2e_t_per_mwh"]),
                },
                "proposed_view": {
                    "label": PROPOSED_BANNER,
                    "basis": "GHG Protocol Scope 2 public consultation draft (Oct 2025) and TWG direction (Nov 2026)",
                    "checks": [c.to_dict() for c in proposed],
                    "hourly_matching": match.to_dict(),
                },
            },
            "electricity_system": {
                "system_impact": assess_system_impact(
                    bid, marginal_ef_t_per_mwh,
                    buyer.hourly_load.values_mwh if buyer.hourly_load and buyer.hourly_load.qualified else None),
                "additionality": assess_additionality(bid),
            },
            "cobenefits": {
                "assessment": cob,
                "overlap_check": check_overlap(bid.monetised),
            },
        })

    sens = weight_sensitivity(dim_scores, weight_sets or standard_weight_sets())
    return {
        "buyer": {
            "name": buyer.name,
            "load_location": vars(buyer.load_location),
            "annual_consumption_mwh": buyer.annual_consumption_mwh,
            "reporting_year": buyer.reporting_year,
            "load_profile": buyer.hourly_load.describe() if buyer.hourly_load else "annual total only",
        },
        "deliverability_rule": {"name": rule.name, "mode": rule.mode, "status": rule.status_label,
                                "source_id": rule.source_id},
        "bids": out_bids,
        "weight_sensitivity": sens,
        "sources": register_as_dicts(),
    }


# ── Markdown rendering ──────────────────────────────────────────────────────

def _fmt(v, nd=1):
    if v is None:
        return "—"
    if isinstance(v, float):
        return f"{v:,.{nd}f}"
    if isinstance(v, int):
        return f"{v:,}"
    return str(v)


def evidence_checklist(comp: dict) -> List[dict]:
    """One row per check across all bids: {item, view, <bid name>: finding, ...}."""
    rows: Dict[str, dict] = {}
    for x in comp["bids"]:
        s2 = x["scope2_accounting"]
        for view_key, label in (("adopted_view", "ADOPTED 2015"), ("proposed_view", "PROPOSED")):
            for c in s2[view_key]["checks"]:
                r = rows.setdefault(c["id"], {"item": c["id"], "view": label, "criterion": c["criterion"]})
                r[x["name"]] = c["finding"] + (f" — {'; '.join(c['gaps'])}" if c["gaps"] else "")
        hm = s2["proposed_view"]["hourly_matching"]
        rows.setdefault("HOURLY", {"item": "Hourly matching", "view": "PROPOSED",
                                   "criterion": "Hourly match of contracted generation to buyer load"})[x["name"]] = (
            (f"{hm['matched_pct_no_storage']}% of load"
             + (f"; {hm['matched_pct_with_storage']}% with assumed storage dispatch"
                if hm["matched_pct_with_storage"] is not None else "; no storage"))
            if hm["status"] == "quantified" else "OPEN — " + "; ".join(hm["reasons_not_quantified"]))
        ad = x["electricity_system"]["additionality"]
        rows.setdefault("ADDL", {"item": "Additionality", "view": "Project evidence",
                                 "criterion": "Evidence that the PPA enabled new generation"})[x["name"]] = (
            ad["conclusion"] + (f" — missing: {'; '.join(ad['missing_evidence'])}" if ad["missing_evidence"] else ""))
        for d, v in x["cobenefits"]["assessment"]["dimensions"].items():
            rows.setdefault(f"CB-{d}", {"item": f"Co-benefit: {d}", "view": "Co-benefit data",
                                        "criterion": "Indicator coverage"})[x["name"]] = (
                f"{v['indicator_coverage']}" + (f" — gaps: {'; '.join(v['gaps'])}" if v["gaps"] else ""))
    return list(rows.values())


def _evidence_checklist(comp: dict) -> List[str]:
    names = [x["name"] for x in comp["bids"]]
    L = ["## Evidence checklist", "",
         "| Item | View | " + " | ".join(names) + " |", "|---|---|" + "---|" * len(names)]
    for r in evidence_checklist(comp):
        L.append(f"| {r['item']} | {r['view']} | " + " | ".join(r.get(n, "—") for n in names) + " |")
    return L + [""]


def render_markdown(comp: dict, title: str = "Bid comparison") -> str:
    b = comp["buyer"]
    L = [f"# {title}", "",
         f"**Buyer:** {b['name']} — load at {b['load_location']['name']} ({b['load_location']['bidding_zone']}), "
         f"{b['annual_consumption_mwh']:,.0f} MWh/yr, reporting year {b['reporting_year']}  ",
         f"**Buyer load profile:** {b['load_profile']}  ",
         f"**Deliverability rule:** {comp['deliverability_rule']['name']} "
         f"[{comp['deliverability_rule']['status']}]", ""]

    # Side-by-side headline
    L += ["## Side-by-side", "",
          "| | " + " | ".join(x["name"] for x in comp["bids"]) + " |",
          "|---|" + "---|" * len(comp["bids"])]

    def row(label, fn):
        L.append(f"| {label} | " + " | ".join(_fmt(fn(x)) for x in comp["bids"]) + " |")

    row("Generation location", lambda x: f"{x['summary']['generation_location']['name']}, "
                                         f"{x['summary']['generation_location']['region']}")
    row("Instrument", lambda x: x["summary"]["instrument"])
    row("Contracted MWh/yr", lambda x: x["summary"]["contracted_annual_mwh"])
    row("ADOPTED: instrument qualification", lambda x: x["scope2_accounting"]["adopted_view"]
        ["instrument_qualification"]["summary"])
    row("PROPOSED: annual volume coverage %", lambda x: x["scope2_accounting"]["proposed_view"]
        ["hourly_matching"]["annual_volume_coverage_pct"])
    row("PROPOSED: hourly matched % (no storage)", lambda x: x["scope2_accounting"]["proposed_view"]
        ["hourly_matching"]["matched_pct_no_storage"] if x["scope2_accounting"]["proposed_view"]
        ["hourly_matching"]["status"] == "quantified" else "open")
    row("PROPOSED: hourly matched % (with storage)", lambda x: x["scope2_accounting"]["proposed_view"]
        ["hourly_matching"]["matched_pct_with_storage"] if x["scope2_accounting"]["proposed_view"]
        ["hourly_matching"]["status"] == "quantified" else "open")
    row("System impact, avg-factor ESTIMATE (tCO2e/yr)", lambda x: x["electricity_system"]["system_impact"]
        ["method_a_average_factor"]["t_co2e_per_year"])
    row("Additionality", lambda x: x["electricity_system"]["additionality"]["conclusion"])
    row("Co-benefit composite (0-100)", lambda x: x["cobenefits"]["assessment"]["composite_score"])
    row("Co-benefit gaps (count)", lambda x: x["cobenefits"]["assessment"]["total_gaps"])
    row("Monetised: gross sum of items (€/yr)", lambda x: x["cobenefits"]["overlap_check"]["gross_sum_all_items"])
    row("Monetised: after overlap check (€/yr)", lambda x: x["cobenefits"]["overlap_check"]
        ["combined_after_overlap_check"])
    L.append("")

    L += _evidence_checklist(comp)

    for x in comp["bids"]:
        s2 = x["scope2_accounting"]
        L += [f"## {x['name']}", ""]
        if x["data_label"]:
            L += [f"> {x['data_label']}", ""]

        L += ["### 1. Scope 2 accounting", "",
              f"#### {s2['adopted_view']['label']}", "",
              "| Criterion | Finding | Evidence | Gaps |", "|---|---|---|---|"]
        for c in s2["adopted_view"]["checks"]:
            L.append(f"| {c['id']} | {c['finding']} | {'; '.join(c['evidence']) or '—'} | "
                     f"{'; '.join(c['gaps']) or '—'} |")
        q = s2["adopted_view"]["instrument_qualification"]
        e = s2["adopted_view"]["estimates"]
        L += ["", f"**Instrument qualification (adopted, QC1-QC7):** {q['summary']}", "",
              "**Buyer Scope 2 accounting gaps:** " + ("; ".join(s2["adopted_view"]["buyer_accounting_gaps"])
                                                       or "none identified"), "",
              f"- Location-based: {e['location_based_tco2e']:,} tCO2e ({e['location_based_basis']})",
              f"- Market-based: {e['market_based_covered_mwh']:,} MWh covered by instruments "
              f"({e['market_based_covered_basis']}); {e['market_based_uncovered_mwh']:,} MWh uncovered — "
              f"{e['market_based_total_note']}", ""]

        hm = s2["proposed_view"]["hourly_matching"]
        L += [f"#### {s2['proposed_view']['label']}", "",
              f"_{s2['proposed_view']['basis']}_", "",
              "| Item | Finding | Evidence | Gaps |", "|---|---|---|---|"]
        for c in s2["proposed_view"]["checks"]:
            L.append(f"| {c['id']} | {c['finding']} | {'; '.join(c['evidence']) or '—'} | "
                     f"{'; '.join(c['gaps']) or '—'} |")
        L += ["", f"**Hourly matching ({hm['status']})**", ""]
        L += [f"- {a}" for a in hm["assessable"]]
        if hm["status"] == "quantified":
            L += [f"- Matched without storage: {_fmt(hm['matched_mwh_no_storage'], 0)} MWh "
                  f"({hm['matched_pct_no_storage']}% of load)",
                  (f"- Matched with storage: {_fmt(hm['matched_mwh_with_storage'], 0)} MWh "
                   f"({hm['matched_pct_with_storage']}%; storage effect {hm['storage_effect_pct_points']} pp)"
                   if hm["matched_pct_with_storage"] is not None else "- No storage in this bid"),
                  f"- Unmatched surplus generation: {_fmt(hm['unmatched_surplus_mwh'], 0)} MWh; "
                  f"hours fully matched: {hm['hours_fully_matched']:,} / 8,760",
                  f"- Monthly matched %: {', '.join(str(m) for m in hm['monthly_matched_pct'])}",
                  f"- Load basis: {hm['load_basis']}",
                  f"- Generation basis: {hm['generation_basis']}"]
            L += [f"- Storage: {c}" for c in hm["storage_caveats"]]
        else:
            L += [f"- Not quantified: {r}" for r in hm["reasons_not_quantified"]]
            L += [f"- Open: {o}" for o in hm["open_conclusions"]]
        L.append("")

        si = x["electricity_system"]["system_impact"]
        ad = x["electricity_system"]["additionality"]
        ef = si["grid_emission_factor"]
        L += ["### 2. Electricity-system impact", "",
              f"- **Grid emission factor:** {ef['publisher']}, {ef['publication']}, data year {ef['data_year']}; "
              f"{ef['value_used']}. Method: {ef['methodology']} [{ef['status']}]",
              f"- **Method A ({si['method_a_average_factor']['label']}):** "
              f"{si['method_a_average_factor']['t_co2e_per_year']:,} tCO2e/yr. Assumptions: "
              + "; ".join(si["method_a_average_factor"]["assumptions"])]
        if si["method_b_marginal"]:
            L.append(f"- **Method B ({si['method_b_marginal']['label']}):** "
                     f"{si['method_b_marginal']['t_co2e_per_year']:,} tCO2e/yr")
        if si["timing_indicator"]:
            ti = si["timing_indicator"]
            g = ti["generation_profile"]
            L.append(f"- **Timing indicator:** {g['share_of_output_in_high_re_hours_pct']}% of output in "
                     f"high-RE hours ({g['high_re_hour_definition']}); generation-weighted wind+PV share "
                     f"{g['generation_weighted_wind_pv_share_of_load_pct']}% vs time-average "
                     f"{g['time_average_wind_pv_share_of_load_pct']}%")
            if "delivered_profile_after_storage" in ti:
                d = ti["delivered_profile_after_storage"]
                L.append(f"  - After assumed storage dispatch: {d['share_of_output_in_high_re_hours_pct']}% in "
                         f"high-RE hours; weighted share {d['generation_weighted_wind_pv_share_of_load_pct']}%")
            if "caveat" in ti:
                L.append(f"  - Caveat: {ti['caveat']}")
        L += [f"- Open: {o}" for o in si["open_items"]]
        L += ["", f"**Additionality:** {ad['conclusion']}", ""]
        L += [f"- Supports: {s}" for s in ad["supporting_evidence"]]
        L += [f"- Weakens: {s}" for s in ad["weakening_evidence"]]
        L += [f"- Missing: {s}" for s in ad["missing_evidence"]]
        L += [f"- {ad['incrementality_note']}", ""]

        cb = x["cobenefits"]["assessment"]
        ov = x["cobenefits"]["overlap_check"]
        L += ["### 3. Project co-benefits", "",
              f"Composite: **{_fmt(cb['composite_score'])}** — {cb['composite_basis']}", "",
              "| Dimension | Weight | Score | Coverage | Indicators (score; source; status) | Gaps |",
              "|---|---|---|---|---|---|"]
        for d, v in cb["dimensions"].items():
            inds = "; ".join(f"{i['label']}: {_fmt(i['score'])} ({i['source']}"
                             + (f"; {i['status']})" if i["status"] != i["source"] else ")")
                             for i in v["indicators"] if i["score"] is not None) or "—"
            L.append(f"| {d} | {v['weight']:.2f} | {_fmt(v['score'])} | {v['indicator_coverage']} | {inds} | "
                     f"{'; '.join(v['gaps']) or '—'} |")
        L += ["", f"**Monetised benefits, with overlap check ({ov['currency']}/yr):** gross sum "
                  f"{ov['gross_sum_all_items']:,}; combined after the check {ov['combined_after_overlap_check']:,}", ""]
        L += [f"- Kept: {k['label']} ({k['dimension']}): {k['annual_value']:,} — {k['basis']}" for k in ov["kept"]]
        L += [f"- Excluded (overlap): {k['label']} ({k['dimension']}): {k['annual_value']:,} — {k['reason']}"
              for k in ov["excluded_overlaps"]]
        L += [f"- Excluded (transfer): {k['label']} ({k['dimension']}): {k['annual_value']:,} — {k['reason']}"
              for k in ov["excluded_transfers"]]
        L.append("")

    ws = comp["weight_sensitivity"]
    L += ["## Co-benefit weight sensitivity", "",
          f"Base ranking ({ws['base_weight_set']}): {' > '.join(ws['base_ranking'])}. "
          f"Ranking changes under other weights: **{'yes' if ws['ranking_changes'] else 'no'}**"
          + (f" ({', '.join(ws['weight_sets_that_change_ranking'])})" if ws["ranking_changes"] else ""), "",
          "| Weight set | Ranking | Composites |", "|---|---|---|"]
    for n, r in ws["rankings"].items():
        L.append(f"| {n} | {' > '.join(r['ranking'])} | "
                 + ", ".join(f"{k}: {_fmt(v, 1)}" for k, v in r["composites"].items()) + " |")

    L += ["", "## Sources and status", "",
          "| ID | Source | Version | Jurisdiction | Effective | Status | Verification |",
          "|---|---|---|---|---|---|---|"]
    for s in comp["sources"]:
        L.append(f"| {s['id']} | [{s['title']}]({s['url']}) | {s['version']} | {s['jurisdiction']} | "
                 f"{s['effective_date']} | {s['status']} | {s['verification']} |")
    return "\n".join(L) + "\n"
