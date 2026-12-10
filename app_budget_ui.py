"""
Funded Package view for the results page — both locales.

Renders the same FundedPackage object (src/budget.py) that feeds the Excel
workbook and the executive memo, so the three outputs cannot disagree.
"""

from __future__ import annotations

from html import escape

import streamlit as st

from app_finance_ui import years
from src.budget import short_id
from src.carbon import funded_case
from src.locale_profile import GROSS_LABEL, INCENTIVE_LABEL, NET_LABEL

BUDGET_PHASE_LABELS = ["Phase 1 only (near-term, default)", "Phases 1–2", "All phases (1–3)"]
BUDGET_PHASES_OF = dict(zip(BUDGET_PHASE_LABELS, (1, 2, 3)))

# Budget choice: explicit "no limit" vs "set a gross budget" (the amount box is only
# enabled for the latter, and keeps its value when switched off).
BUDGET_NONE, BUDGET_SET = "none", "set"
BUDGET_EXAMPLE = {"EUR": 50_000.0, "USD": 250_000.0}   # prefill when a budget is first switched on


def budget_keys(is_de: bool) -> tuple[str, str, str]:
    """(mode key, amount key, phases key) for the workflow."""
    return (("de_budget_mode", "de_capital_budget", "de_budget_phases") if is_de else
            ("us_budget_mode", "us_capital_budget", "us_budget_phases"))


def capital_budget_from_state(state, is_de: bool):
    """The gross budget to analyse, or None for "No budget limit". An amount kept from an
    earlier choice is ignored while "No budget limit" is selected."""
    mode, amount, _ = budget_keys(is_de)
    if state.get(mode, BUDGET_SET if state.get(amount) is not None else BUDGET_NONE) != BUDGET_SET:
        return None
    v = state.get(amount)
    if v is None or float(v) <= 0:
        raise ValueError("Enter a gross budget greater than 0, or choose “No budget limit”.")
    return float(v)


def overlay_note(fp) -> str:
    """One-line pointer shown with the MAC curve."""
    return (f"<b>Budget overlay:</b> your {fp.money(fp.budget_gross)} gross budget for "
            f"{fp.budget_period} funds {len(fp.funded_measures)} measure(s) for "
            f"{fp.money(fp.total_gross_cost)} gross — see the Funded Package below. "
            "The full technical roadmap is shown in the phases.")


def render_funded_package(rm, actions=None) -> None:
    """``actions``: optional callable drawn at the end of the panel (e.g. the
    "Use this scenario in RE Procurement" button)."""
    fp = rm.funded_package
    if fp is None:
        return
    money = fp.money
    multi = len(rm.portfolio.buildings) > 1
    inc_short = "grants" if fp.currency == "€" else "incentives"
    with st.expander(f"Funded Package ({money(fp.budget_gross)} budget) · {fp.budget_period}",
                     expanded=True):
        c1, c2, c3 = st.columns(3)
        c1.metric(GROSS_LABEL, money(fp.total_gross_cost),
                  f"{money(fp.headroom)} headroom", delta_color="off")
        c2.metric(INCENTIVE_LABEL, money(fp.total_estimated_grants),
                  "not secured, not in the budget", delta_color="off")
        c3.metric(NET_LABEL, money(fp.net_cost_after_grants), "gross less incentives",
                  delta_color="off")
        c4, c5, c6 = st.columns(3)
        c4.metric("Funded CO₂ savings", f"{fp.funded_co2_savings_t:,.1f} t/yr",
                  f"{fp.funded_energy_savings:,.0f} {fp.energy_unit}", delta_color="off")
        c5.metric("Planning target delivered", f"{min(fp.target_achieved_pct, 100):.0f}%",
                  f"gap {fp.target_gap_t:,.1f} t/yr" if fp.target_gap_t > 0 else "target met",
                  delta_color="off")
        fc = funded_case(rm)
        npv = money(fc.npv) if fc.npv >= 0 else "-" + money(-fc.npv)
        c6.metric("Simple payback on net capex", years(fc.payback()),
                  f"{years(fc.payback(gross=True))} on gross · NPV {npv}", delta_color="off")
        st.caption((
            f"**The {money(fp.budget_gross)} gross budget is tested against gross installed capex.** "
            f"{len(fp.funded_measures)} measure(s) within {money(fp.budget_gross)} gross for "
            f"{fp.budget_period}. Estimated {fp.incentive_label} are shown separately — they do "
            "not expand the budget and require verification. Savings are recalculated for this "
            "package alone, with interactions between the funded measures, so they are lower "
            f"than the full roadmap ({fp.full_roadmap_co2_t:,.1f} t/yr) — the full roadmap "
            "remains below." + (f" {fp.planning_note}" if fp.planning_note else "")).replace("$", r"\$"))
        bundle_of = {(b.building, m): b.label for b in fp.bundles
                     if b.funded and len(b.member_ids) > 1 for m in b.member_ids}
        rows = []
        for a in fp.funded_measures:
            row = {"Measure": f"{short_id(a.ecm.ecm_id)} {a.ecm.name}"}
            if multi:
                row["Building"] = a.building.name
            row.update({
                "Domain": a.ecm.domain.split(" (")[0],
                "Year": a.implementation_year,
                "Gross cost": money(a.installed_cost),
                f"Est. {inc_short}": money(fp.incentive_of(a)),
                "Net if realised": money(max(0, a.installed_cost - fp.incentive_of(a))),
                f"{fp.energy_unit.split('/')[0]}/yr saved": f"{fp.energy_of(a):,.0f}",
                "tCO₂e/yr": round(a.annual_co2_savings_tons, 2),
                "Bundle": bundle_of.get((a.building.name, a.ecm.ecm_id), "—"),
            })
            rows.append(row)
        if rows:
            st.dataframe(rows, width="stretch", hide_index=True)
        else:
            st.info("No measure fits within this budget.")
        if multi:
            st.markdown("**Per building (shared budget)**")
            st.dataframe([{"Building": r["building"], "Funded": r["funded"],
                           "Deferred": r["deferred"], "Gross cost": money(r["gross_cost"]),
                           f"Est. {inc_short}": money(r["grants"]), "tCO₂e/yr": r["co2_t"]}
                          for r in fp.per_building], width="stretch", hide_index=True)

        st.markdown("**Deferred Measures**")
        if fp.deferred_measures:
            st.dataframe([{
                "Measure": f"{short_id(a.ecm.ecm_id)} {a.ecm.name}",
                **({"Building": a.building.name} if multi else {}),
                "Gross cost": money(a.installed_cost),
                f"MAC {fp.currency}/t": f"{a.mac:,.0f}",
                "Why": fp.deferred_reason.get((a.building.name, a.ecm.ecm_id), ""),
            } for a in fp.deferred_measures], width="stretch", hide_index=True)
        else:
            st.caption("None — every measure in the budget period is funded.")
        if fp.out_of_period_count:
            st.caption(f"{fp.out_of_period_count} further measure(s) fall after "
                       f"{fp.budget_period} and appear in the full roadmap phases.")

        if fp.urgent:
            st.markdown("**Urgent — Outside Budget**")
            for u in fp.urgent:
                st.error(f"ATTENTION: {short_id(u.measure.ecm.ecm_id)} {u.measure.ecm.name} "
                         f"({u.measure.building.name}) has a regulatory deadline of "
                         f"{u.deadline_year} ({u.rule.name}) but falls outside the current "
                         f"budget. Shortfall: {money(u.shortfall)}.")
        for note in fp.former_deadlines:
            st.warning(note)
        with st.popover("How measures were prioritised"):
            st.markdown(escape(fp.prioritisation_method))
        if actions is not None:
            actions()
