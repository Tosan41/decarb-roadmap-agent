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
    PRIMARY_ENERGY_FACTORS, co2_price_eur_per_t, epc_class,
)
from src.de.ecm_database import load_german_ecm_database
from src.de.engine import (
    apply_measure, cost_reference, existing_pv_self_use_kwh, initial_state, schedule,
    scope_split_tons, select_measures,
)
from src.de.financial import calculate_subsidy, compute_metrics
from src.de.models import GermanAppliedECM, GermanBuilding
from src.de.normalization import KWH_TO_KBTU, carrier_totals, normalize_german_building
from src.de.models import NON_CONDENSING_BOILERS
from src.de.regulatory import BOILER_MAX_AGE_YEARS, geg71_compliance_path, meps_exposure
from src.de.waermeplan import check_waermeplan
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
        co2_escalation=portfolio.co2_price_escalation_eur,
        b=b,
    )
    return s1, s2, sub, net_cost, m


def standalone_macs(ecms, b, norm, lt_ok, years, portfolio, selected_ids) -> dict[str, float]:
    """MAC of each measure applied alone to the baseline — the ranking key for
    the within-phase stacking order (independent of the order it determines)."""
    out = {}
    for ecm in ecms:
        res = apply_measure(ecm, b, initial_state(norm.end_use_kwh), lt_ok)
        *_, m = _metrics_for(ecm, b, res, portfolio, years[ecm.ecm_id], selected_ids)
        out[ecm.ecm_id] = m.mac_eur_per_t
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
    state = initial_state(norm.end_use_kwh)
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
            annual_co2_savings_tons=round(co2, 2),
            installed_cost=round(res.installed_cost),
            net_cost_after_incentives=round(net_cost),
            annual_maintenance=round(m.annual_maintenance_eur),
            simple_payback_years=round(m.simple_payback_years, 1),
            npv=round(m.npv_eur),
            irr=round(m.irr, 4) if m.irr is not None else None,
            lcoe=round(net_cost / lifetime_kwh, 4) if lifetime_kwh > 0 else 0.0,
            mac=round(m.mac_eur_per_t),
            recommended_phase=ctx.phases[ecm.ecm_id],
            implementation_year=year,
            scope1_co2_savings_tons=round(s1, 2),
            scope2_co2_savings_tons=round(s2, 2),
            beg_rate_pct=round(sub.rate_pct, 1),
            beg_subsidy_eur=round(sub.beg_eur),
            isfp_bonus_eur=round(sub.isfp_eur),
            co2_cost_savings_yr1_eur=round(m.yr1_co2_levy_eur),
            energy_delta_kwh={c: round(v) for c, v in res.delta_kwh.items()},
            final_energy_savings_kwh=round(final_kwh),
            quantity=round(res.quantity, 1),
            quantity_unit=res.unit,
            pv_export_kwh=round(res.pv_export_kwh),
            feed_in_eur_per_kwh=res.feed_in_eur,
            maintenance_pct=ecm.annual_maintenance_pct,
            cost_reference=cost_reference(ecm, res.quantity, res.installed_cost),
        ))
    return applied, state


def _analyze_building(
    b: GermanBuilding, portfolio: PortfolioInput, db, as_of: date,
) -> tuple[list[GermanAppliedECM], object, dict]:
    norm = normalize_german_building(b, portfolio.base_year)
    sel = select_measures(b, db, portfolio.include_renewables, portfolio.include_electrification)
    deadlines = {}
    if sel.heat_generator and b.heating_system in NON_CONDENSING_BOILERS:
        # Former GEG §72(1): constant-temperature boilers may run at most 30 years.
        # Repealed by the GModG (see REGULATORY_RULES) — still used for scheduling
        # pending review; the budget view does not treat it as an urgent deadline.
        deadlines[sel.heat_generator] = as_of.year - b.boiler_age_years + BOILER_MAX_AGE_YEARS
    years, phases, sched_notes = schedule(sel.selected, portfolio.base_year,
                                          portfolio.target_year, deadlines)
    selected_ids = set(sel.selected)

    ctx = BuildingContext(
        building=b, norm=norm, lt_ok=sel.low_temp_achievable, years=years, phases=phases,
        standalone_mac=standalone_macs(sel.selected.values(), b, norm, sel.low_temp_achievable,
                                       years, portfolio, selected_ids),
        in_place=set(sel.in_place),
        deadlines={i: {"year": y, "rule": "GEG_72"} for i, y in deadlines.items()},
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

    details = {
        "building": b.name,
        "selection_notes": sel.notes,
        "schedule_notes": sched_notes,
        "dropped_no_effect": dropped,
        "in_place": sorted(i[7:] for i in sel.in_place),
        "heat_generator": sel.heat_generator,
        "heat_generator_year": gen_year,
        "low_temp_achievable": sel.low_temp_achievable,
        "pathway": b.waermeplan_pathway.value,
        "waermeplan": wp,
        "geg71_path": geg71_compliance_path(b, sel.heat_generator, gen_year, wp, as_of),
        "epc_before": norm.epc_class,
        "epc_benchmark_only": norm.epc_benchmark_only,
        "epc_after": epc_after,
        "primary_eui_before": norm.primary_eui_kwh_m2,
        "primary_eui_after": round(primary_after, 1),
        "epc_after_no_pv": epc_after_no_pv,
        "primary_eui_after_no_pv": round(primary_after_no_pv, 1),
        "existing_pv_estimated": existing_pv > 0,
        "meps": meps_exposure(norm.epc_class),
        "beg_total_eur": sum(a.beg_subsidy_eur for a in kept),
        "isfp_total_eur": sum(a.isfp_bonus_eur for a in kept),
        "context": ctx,
        "co2_price_path": {
            y: co2_price_eur_per_t(y, portfolio.co2_price_escalation_eur)
            for y in range(max(portfolio.base_year, 2026), portfolio.target_year + 1)
        },
    }
    return kept, norm, details


def run_german_analysis(
    portfolio: PortfolioInput, as_of: Optional[date] = None,
) -> DecarbRoadmap:
    as_of = as_of or date.today()
    db = load_german_ecm_database()
    all_applied, normalized, per_building = [], [], []
    for b in portfolio.buildings:
        if not isinstance(b, GermanBuilding):
            raise TypeError("EU-Germany locale requires GermanBuilding inputs")
        applied, norm, details = _analyze_building(b, portfolio, db, as_of)
        all_applied.extend(applied)
        normalized.append(norm)
        per_building.append(details)

    roadmap = build_roadmap(portfolio, all_applied, normalized)
    roadmap.locale_details = {
        "locale": "de",
        "currency": "EUR",
        "buildings": per_building,
        "beg_total_eur": sum(d["beg_total_eur"] for d in per_building),
        "isfp_total_eur": sum(d["isfp_total_eur"] for d in per_building),
    }
    if portfolio.capital_budget_eur is not None:
        from src.de.budget import build_funded_package
        roadmap.funded_package = build_funded_package(
            roadmap, portfolio.capital_budget_eur, portfolio.budget_phases)
    return roadmap
