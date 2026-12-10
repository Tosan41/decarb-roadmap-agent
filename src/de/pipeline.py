"""
EU-Germany analysis pipeline: PortfolioInput (GermanBuilding list) → DecarbRoadmap.

The roadmap uses the shared builder for phases, glide path, SBTi targets and
gap closure; German specifics are in GermanAppliedECM fields and
roadmap.locale_details.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date
from typing import Optional

from src.de.constants import (
    PRIMARY_ENERGY_FACTORS, epc_class,
)
from src.de.ecm_database import load_german_ecm_database
from src.de.engine import (
    apply_measure, cost_reference, existing_pv_self_use_kwh, initial_state,
    planning_start_year, schedule, scope_split_tons, select_measures,
)
from src.planning import planning_details
from src.de.financial import calculate_subsidy, compute_metrics
from src.de.models import GermanAppliedECM, GermanBuilding
from src.de.normalization import KWH_TO_KBTU, added_carbon_price, carrier_totals, normalize_german_building
from src.de.regulatory import heating_law_path, legal_deadlines, meps_assessment
from src.de.waermeplan import check_waermeplan, heat_planning_facts
from src.models import DecarbRoadmap, PortfolioInput
from src.roadmap_builder import build_roadmap
from src.sequential import stacking_order

MIN_CO2_SAVINGS_T = 0.05


@dataclass
class BuildingContext:
    """What a sequential re-run of any subset of this building's measures needs."""
    building: GermanBuilding
    norm: object
    lt_ok: bool
    years: dict
    phases: dict
    standalone_mac: dict
    in_place: set
    deadlines: dict        # ecm_id → {"year": int, "rule": key in REGULATORY_RULES}


def _metrics_for(ecm, b, res, portfolio, year, selected_ids):
    s1, s2 = scope_split_tons(res.delta_kwh, b)
    sub = calculate_subsidy(ecm, b, res.installed_cost, selected_ids)
    net_cost = max(0.0, res.installed_cost - sub.total_eur)
    m = compute_metrics(
        net_cost=net_cost,
        installed_cost=res.installed_cost,
        maintenance_pct=ecm.annual_maintenance_pct,
        delta_kwh=res.delta_kwh,
        pv_export_kwh=res.pv_export_kwh,
        feed_in_eur=res.feed_in_eur,
        annual_co2_t=s1 + s2,
        useful_life=ecm.useful_life_years,
        implementation_year=year,
        discount_rate=portfolio.discount_rate,
        co2_escalation=portfolio.regulatory_escalation,
        b=b,
    )
    return s1, s2, sub, net_cost, m


def standalone_macs(ecms, b, norm, lt_ok, years, portfolio, selected_ids) -> dict[str, float]:
    """MAC of each measure applied alone to the baseline — the ranking key for
    the within-phase stacking order (independent of the order it determines)."""
    out = {}
    for ecm in ecms:
        res = apply_measure(ecm, b, initial_state(norm.end_use_kwh, b), lt_ok)
        *_, m = _metrics_for(ecm, b, res, portfolio, years[ecm.ecm_id], selected_ids)
        out[ecm.ecm_id] = round(m.ranking_mac_eur_per_t, 6)
    return out


def stack_order(ecms, ctx: "BuildingContext") -> list:
    """Phase 1 → 2 → 3, cheapest standalone MAC first within a phase; a measure
    never precedes a prerequisite/ordering predecessor scheduled before it."""
    y = ctx.years
    return stacking_order(
        ecms,
        key=lambda e: e.ecm_id,
        phase=lambda e: ctx.phases[e.ecm_id],
        mac=lambda e: ctx.standalone_mac[e.ecm_id],
        must_follow=lambda e: [d for d in e.prerequisites + e.ordered_after
                               if d in y and y[d] < y[e.ecm_id]],
    )


def run_sequence(ecms, ctx: BuildingContext, portfolio: PortfolioInput,
                 selected_ids: set[str]) -> tuple[list[GermanAppliedECM], object]:
    """Apply ``ecms`` sequentially (stacking order) from the baseline: each measure
    saves only what earlier measures left. Returns the applied records and the
    final building state."""
    b, norm = ctx.building, ctx.norm
    state = initial_state(norm.end_use_kwh, b)
    applied: list[GermanAppliedECM] = []
    for ecm in stack_order(ecms, ctx):
        res = apply_measure(ecm, b, state, ctx.lt_ok)
        year = ctx.years[ecm.ecm_id]
        s1, s2, sub, net_cost, m = _metrics_for(ecm, b, res, portfolio, year, selected_ids)
        co2 = s1 + s2
        final_kwh = sum(res.delta_kwh.values())
        total_final = max(norm.final_energy_kwh, 1.0)
        lifetime_kwh = max(final_kwh, 0.0) * ecm.useful_life_years
        applied.append(GermanAppliedECM(
            ecm=ecm,
            building=b,
            annual_energy_savings_kbtu=round(final_kwh * KWH_TO_KBTU),
            annual_energy_savings_pct=round(final_kwh / total_final * 100, 2),
            annual_cost_savings=round(m.yr1_savings_eur),
            annual_co2_savings_tons=round(co2, 4),   # full precision: round at display
            installed_cost=round(res.installed_cost),
            net_cost_after_incentives=round(net_cost),
            annual_maintenance=round(m.annual_maintenance_eur),
            simple_payback_years=round(m.simple_payback_years, 1),
            npv=round(m.npv_eur),
            irr=round(m.irr, 4) if m.irr is not None else None,
            lcoe=round(net_cost / lifetime_kwh, 4) if lifetime_kwh > 0 else 0.0,
            mac=round(m.mac_eur_per_t),
            ranking_npv=round(m.ranking_npv_eur),
            recommended_phase=ctx.phases[ecm.ecm_id],
            implementation_year=year,
            scope1_co2_savings_tons=round(s1, 4),
            scope2_co2_savings_tons=round(s2, 4),
            beg_rate_pct=round(sub.rate_pct, 1),
            beg_subsidy_eur=round(sub.beg_eur, 2),   # cents, as the workbook's formula
            isfp_bonus_eur=round(sub.isfp_eur, 2),
            co2_cost_savings_yr1_eur=round(m.yr1_co2_levy_eur),
            energy_delta_kwh={c: round(v) for c, v in res.delta_kwh.items()},
            final_energy_savings_kwh=round(final_kwh),
            quantity=round(res.quantity, 1),
            quantity_unit=res.unit,
            pv_export_kwh=round(res.pv_export_kwh),
            feed_in_eur_per_kwh=res.feed_in_eur,
            maintenance_pct=ecm.annual_maintenance_pct,
            cost_reference=cost_reference(ecm, res.quantity, res.installed_cost, b),
        ))
    return applied, state


def _analyze_building(
    b: GermanBuilding, portfolio: PortfolioInput, db, as_of: date,
) -> tuple[list[GermanAppliedECM], object, dict]:
    if not b.is_germany:
        from src.eu.screening import analyze_screening_site
        return analyze_screening_site(b, portfolio, db, as_of)
    norm = normalize_german_building(b, portfolio.base_year, portfolio.carbon_cost_enabled)
    sel = select_measures(b, db, portfolio.include_renewables, portfolio.include_electrification)
    # Dated legal obligations under the GModG (e.g. §60b inspection). The former GEG §72
    # 30-year boiler limit was repealed with effect from 29 Jul 2026 and no longer
    # forces the heat generator forward.
    legal = legal_deadlines(b, set(sel.selected), as_of)
    years, phases, sched_notes = schedule(sel.selected, portfolio.base_year,
                                          portfolio.target_year,
                                          {i: d["year"] for i, d in legal.items()},
                                          planning_start_year(portfolio.base_year, as_of))
    selected_ids = set(sel.selected)

    ctx = BuildingContext(
        building=b, norm=norm, lt_ok=sel.low_temp_achievable, years=years, phases=phases,
        standalone_mac=standalone_macs(sel.selected.values(), b, norm, sel.low_temp_achievable,
                                       years, portfolio, selected_ids),
        in_place=set(sel.in_place),
        deadlines=legal,
    )
    applied, state = run_sequence(list(sel.selected.values()), ctx, portfolio, selected_ids)

    # Drop measures with no measurable effect unless another measure depends on them
    needed = {p for a in applied for p in a.ecm.prerequisites + a.ecm.companions}
    kept = [a for a in applied
            if abs(a.annual_co2_savings_tons) >= MIN_CO2_SAVINGS_T or a.ecm.ecm_id in needed]
    dropped = [a.ecm.ecm_id[7:] for a in applied if a not in kept]

    # EPC after the full roadmap, with and without on-site PV credit.
    # end_use holds consumption (PV is never deducted there). Metered baseline
    # electricity is already net of any existing PV, so "without PV credit" adds
    # that self-use back as an estimate.
    load_totals = carrier_totals(state.end_use)

    def _primary(elec_adjust: float) -> float:
        totals = dict(load_totals)
        totals["electricity"] = totals.get("electricity", 0.0) + elec_adjust
        return sum(k * PRIMARY_ENERGY_FACTORS[c] for c, k in totals.items()) / b.area_m2

    existing_pv = existing_pv_self_use_kwh(b)
    primary_after = _primary(-state.pv_credit_kwh)
    primary_after_no_pv = _primary(existing_pv)
    epc_after, _ = epc_class(primary_after)
    epc_after_no_pv, _ = epc_class(primary_after_no_pv)

    wp = check_waermeplan(b.plz, b.municipality_population_class, as_of)
    gen_year = years.get(sel.heat_generator) if sel.heat_generator else None

    from src.country import SiteCoverage, country_coverage
    details = {
        "building": b.name,
        "country": "DE",
        "workflow": "de",
        "coverage": SiteCoverage(b.name, "DE", "de", country_coverage("DE")),
        "local_inputs": [],
        "fx_note": "",
        "assumptions": b.input_assumptions,
        "selection_notes": sel.notes,
        "schedule_notes": sched_notes,
        "dropped_no_effect": dropped,
        "in_place": sorted(i[7:] for i in sel.in_place),
        "heat_generator": sel.heat_generator,
        "heat_generator_year": gen_year,
        "low_temp_achievable": sel.low_temp_achievable,
        "pathway": b.waermeplan_pathway.value,
        "waermeplan": wp,
        "heat_planning": heat_planning_facts(b, wp, as_of),
        "heating_law_path": heating_law_path(b, sel.heat_generator, gen_year, wp, as_of),
        "epc_before": norm.epc_class,
        "epc_benchmark_only": norm.epc_benchmark_only,
        "epc_after": epc_after,
        "primary_eui_before": norm.primary_eui_kwh_m2,
        "primary_eui_after": round(primary_after, 1),
        "epc_after_no_pv": epc_after_no_pv,
        "primary_eui_after_no_pv": round(primary_after_no_pv, 1),
        "existing_pv_estimated": existing_pv > 0,
        "meps": meps_assessment(b, norm, as_of),
        "beg_total_eur": sum(a.beg_subsidy_eur for a in kept),
        "isfp_total_eur": sum(a.isfp_bonus_eur for a in kept),
        "context": ctx,
        "co2_price_path": {
            y: added_carbon_price(b, y, portfolio.regulatory_escalation)
            for y in range(max(portfolio.base_year, 2026), portfolio.target_year + 1)
        },
    }
    return kept, norm, details


def run_german_analysis(
    portfolio: PortfolioInput, as_of: Optional[date] = None,
) -> DecarbRoadmap:
    as_of = as_of or date.today()
    db = load_german_ecm_database()
    for b in portfolio.buildings:
        if not isinstance(b, GermanBuilding):
            raise TypeError("The European workflow needs European site inputs; a portfolio "
                            "mixing US and European sites is not supported in this phase — "
                            "run them as separate portfolios.")
    fx_used = _apply_exchange_rates(portfolio)
    all_applied, normalized, per_building, excluded, included = [], [], [], [], []
    for b in portfolio.buildings:
        applied, norm, details = _analyze_building(b, portfolio, db, as_of)
        if norm is None:                     # baseline cannot be calculated
            excluded.append(details)
            continue
        all_applied.extend(applied)
        normalized.append(norm)
        per_building.append(details)
        included.append(b)
    if not included:
        raise ValueError("No site can be calculated — missing inputs: " + "; ".join(
            f"{d['building']}: " + ", ".join(d["coverage"].missing_inputs) for d in excluded))

    planning = planning_details(portfolio.base_year, portfolio.target_year, as_of)
    # Totals cover only sites whose baseline could be calculated (listed in coverage)
    rollup_port = portfolio
    if excluded:
        from dataclasses import replace as _replace
        basis = portfolio.country_basis
        rollup_port = _replace(portfolio, buildings=included)
        rollup_port.country_basis = {k: v for k, v in basis.items()
                                     if k in {b.name for b in included}}
    roadmap = build_roadmap(rollup_port, all_applied, normalized,
                            phase_windows=planning["windows"])
    coverage = [d["coverage"] for d in per_building] + [d["coverage"] for d in excluded]
    roadmap.locale_details = {
        "locale": "de",
        "currency": "EUR",
        "coverage": coverage,
        "coverage_summary": coverage_summary(coverage),
        "excluded_sites": excluded,
        "all_sites": [b.name for b in portfolio.buildings],
        "site_objects": list(portfolio.buildings),
        "country_basis": dict(portfolio.country_basis),
        "fx_rates": fx_used,
        "analysis_date": as_of,
        # Work is scheduled from the analysis date, not from the baseline (data) year
        "planning": planning,
        "buildings": per_building,
        "beg_total_eur": sum(d["beg_total_eur"] for d in per_building),
        "isfp_total_eur": sum(d["isfp_total_eur"] for d in per_building),
    }
    if portfolio.capital_budget is not None:
        from src.de.budget import build_funded_package
        roadmap.funded_package = build_funded_package(
            roadmap, portfolio.capital_budget, portfolio.budget_phases)
    return roadmap


def _apply_exchange_rates(portfolio: PortfolioInput) -> list[dict]:
    """The European workflow reports in EUR. A site in another currency needs an
    explicit exchange-rate basis (src.country.FxRate); without it the run stops."""
    from src.country import fx_rate, site_currency
    rep = (portfolio.reporting_currency or "EUR").upper()
    if rep != "EUR":
        raise ValueError("The European workflow reports in EUR in this phase; set "
                         "reporting_currency to EUR and give exchange rates for other currencies.")
    used = []
    for b in portfolio.buildings:
        cur = site_currency(b, portfolio)
        if b.is_germany and cur != "EUR":
            raise ValueError(f"{b.name}: German sites use EUR (built-in German data is in EUR).")
        fx = fx_rate(portfolio, cur)          # raises MissingExchangeRate
        b.local_inputs.fx_rate = fx.rate if fx else 1.0
        b.local_inputs.fx_note = f"converted at {fx.label(rep)}" if fx else ""
        if fx and fx.currency not in {u["currency"] for u in used}:
            used.append({"currency": fx.currency, "rate": fx.rate, "basis": fx.basis,
                         "as_of": fx.as_of.isoformat(), "reporting": rep})
    return used


def coverage_summary(coverage) -> dict:
    """Portfolio rollup: which sites are fully covered, screened, or left out."""
    full = [c.site for c in coverage if c.complete]
    partial = [c.site for c in coverage if c.in_rollup and not c.complete]
    out = [c.site for c in coverage if not c.in_rollup]
    from src.country import ASSESSMENT_LABELS, FULL
    gaps = {c.site: {k: v.level for k, v in c.assessments.items() if v.level != FULL}
            for c in coverage}

    def describe(site: str) -> str:
        by_level: dict[str, list[str]] = {}
        for k, lvl in gaps[site].items():
            by_level.setdefault(lvl, []).append(ASSESSMENT_LABELS[k].lower())
        return ", ".join(f"{' & '.join(v)} {lvl}" for lvl, v in by_level.items())
    parts = [f"{len(full)} of {len(coverage)} site(s) fully assessed"]
    if partial:
        parts.append(f"{len(partial)} in the totals with incomplete coverage ("
                     + "; ".join(f"{s}: {describe(s)}" for s in partial) + ")")
    if out:
        parts.append(f"{len(out)} left out of the totals for missing inputs ({', '.join(out)})")
    return {"complete": not partial and not out, "fully_assessed": full, "gaps": gaps,
            "incomplete_in_rollup": partial, "excluded": out, "text": "; ".join(parts) + "."}
