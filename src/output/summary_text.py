"""Case-specific text for the roadmap workbooks' one-page Executive Summary (US and Germany).

Everything here is written at export from the same roadmap object the app and the
executive memo use, so the three agree. The summary states, in this order:

  Decision at hand      — what is being approved (funded package, or the proposed first phase)
  Trade-off             — what the budget leaves out and the gap that remains
  Evidence still needed — what to verify before approval
"""

from __future__ import annotations

from typing import Callable, Iterable, Optional


def years(recs) -> str:
    ys = sorted({a.implementation_year for a in recs})
    return "—" if not ys else (str(ys[0]) if len(ys) == 1 else f"{ys[0]}–{ys[-1]}")


def handoffs(rm) -> tuple[Optional[dict], Optional[dict]]:
    """(funded, full) RE Procurement handoffs — the same records the app passes on."""
    try:
        from src import procurement_handoff as ph
        full = ph.build_handoff(rm, ph.FULL)
        funded = (ph.build_handoff(rm, ph.FUNDED)
                  if getattr(rm, "funded_package", None) is not None else None)
        return funded, full
    except Exception:                       # the summary must not fail on the handoff
        return None, None


def imports_mwh(h: Optional[dict]) -> Optional[float]:
    return None if not h else h["totals"]["net_grid_demand_kwh"] / 1000


def _phase1(rm):
    return next((p for p in rm.phases if p.phase_number == 1), None)


def _label(a) -> str:
    from src.budget import short_id
    return f"{short_id(a.ecm.ecm_id)} {a.ecm.name}"


def _by_cost(recs):
    return sorted(recs, key=lambda a: -a.installed_cost)


def _share(rm, s1: float, s2: float) -> float:
    st = rm.scope_targets or {}
    t1 = st.get("scope1", {}).get("target_tons_exact", 0) or 0
    t2 = st.get("scope2", {}).get("target_tons_exact", 0) or 0
    return (min(s1, t1) + min(s2, t2)) / (t1 + t2) if (t1 + t2) > 0 else 1.0


def decision_line(rm, fp, money: Callable[[float], str], incentives: str) -> str:
    """One or two sentences at the top of the summary: the decision and its trade-off."""
    full_co2 = sum(a.annual_co2_savings_tons for a in rm.all_ecms)
    full_gross = sum(a.installed_cost for a in rm.all_ecms)
    tail = (f" The full technical roadmap would cut {full_co2:,.1f} tCO₂e/yr for {money(full_gross)} gross"
            + (f" and still leave {rm.remaining_gap_tons:,.1f} tCO₂e/yr to close." if rm.remaining_gap_tons > 0
               else " and meets the planning target."))
    if fp is not None:
        share = _share(rm, fp.funded_scope1_t, fp.funded_scope2_t)
        return (f"Decision at hand: approve the funded package — {len(fp.funded_measures)} measures, "
                f"{money(fp.total_gross_cost)} gross capex ({money(fp.net_cost_after_grants)} net if {incentives} "
                f"are realised) within the {money(fp.budget_gross)} budget for {fp.budget_period}. It cuts "
                f"{fp.funded_co2_savings_t:,.1f} tCO₂e/yr ({share:.0%} of the planning target) and leaves "
                f"{fp.target_gap_t:,.1f} tCO₂e/yr to close." + tail)
    p1 = _phase1(rm)
    if not p1 or not p1.ecms:
        return "Decision at hand: no first-phase measures were proposed — see the phase sheets." + tail
    co2 = sum(a.annual_co2_savings_tons for a in p1.ecms)
    return (f"Decision at hand: approve Phase 1 ({p1.phase_name}, {p1.start_year}–{p1.end_year}) as the first "
            f"phase — status PROPOSED, no capital budget entered: {len(p1.ecms)} measures, "
            f"{money(p1.total_installed_cost)} gross, cutting {co2:,.1f} tCO₂e/yr." + tail)


def next_steps(rm, fp, money: Callable[[float], str], incentive_verify: Callable[[float], str],
               audit: str, extra_verify: Iterable[str] = ()) -> list[str]:
    """'What to do next': 1 · Decision, 2 · Trade-off, 3 · Evidence still needed."""
    port = rm.portfolio
    out = []

    def domains(recs):
        d: dict[str, list] = {}
        for a in recs:
            d.setdefault(a.ecm.domain, []).append(a)
        return "; ".join(f"{k} ({len(v)} measure{'s' if len(v) > 1 else ''}, "
                         f"{money(sum(a.installed_cost for a in v))})"
                         for k, v in sorted(d.items(), key=lambda kv: -sum(a.installed_cost for a in kv[1])))

    if fp is not None:
        f = fp.funded_measures
        out.append(f"Decision — take forward the funded package for approval: {len(f)} measures, "
                   f"{money(fp.total_gross_cost)} gross in {fp.budget_period}. Bundles by domain: "
                   f"{domains(f)}. Largest items: "
                   + ", ".join(f"{_label(a)} ({money(a.installed_cost)})" for a in _by_cost(f)[:3]) + ".")
        funded = {(a.building.name, a.ecm.ecm_id) for a in f}
        unf = [a for a in rm.all_ecms if (a.building.name, a.ecm.ecm_id) not in funded]
        txt = (f"Trade-off — left unfunded by this budget: {len(unf)} measure(s), "
               f"{money(sum(a.installed_cost for a in unf))} gross"
               + (" — mainly " + ", ".join(f"{_label(a)} ({money(a.installed_cost)}, phase "
                                           f"{a.recommended_phase})" for a in _by_cost(unf)[:3]) if unf else "")
               + f". The package leaves a {fp.target_gap_t:,.1f} tCO₂e/yr gap to the planning target")
        if rm.remaining_gap_tons > 0:
            txt += (f"; even the full roadmap leaves {rm.remaining_scope1_tons + rm.remaining_scope2_tons:,.1f} "
                    f"tCO₂e/yr (Scope 1 {rm.remaining_scope1_tons:,.1f}, Scope 2 {rm.remaining_scope2_tons:,.1f})")
        txt += "."
        fit = sorted((a for a in unf if 0 < a.installed_cost <= fp.headroom), key=lambda a: a.mac)
        if fp.headroom > 0 and fit:
            txt += (f" The {money(fp.headroom)} headroom could cover later-phase "
                    + ", ".join(f"{_label(a)} ({money(a.installed_cost)})" for a in fit[:3])
                    + " if brought forward — test that with a fresh app run.")
        if fp.deferred_measures:
            txt += " Deferred inside the budget period: " + ", ".join(_label(a) for a in fp.deferred_measures[:4]) + "."
        if getattr(fp, "urgent", None):
            txt += (f" Attention: {len(fp.urgent)} measure(s) with an in-force regulatory deadline in the "
                    "budget period are not funded — see 'Funded Package'.")
        out.append(txt)
    else:
        p1 = _phase1(rm)
        if p1 and p1.ecms:
            out.append(f"Decision — proposed first phase, status PROPOSED, not funded (no capital budget was "
                       f"entered): Phase 1 {p1.phase_name}, {len(p1.ecms)} measures, "
                       f"{money(p1.total_installed_cost)} gross, {p1.start_year}–{p1.end_year}. Bundles by "
                       f"domain: {domains(p1.ecms)}. Enter a gross budget in the app to get a funded package.")
        later = [p for p in rm.phases if p.phase_number > 1 and p.ecms]
        if later:
            out.append("Trade-off — later phases (not yet proposed for approval): "
                       + "; ".join(f"Phase {p.phase_number} {p.phase_name}, {len(p.ecms)} measures, "
                                   f"{money(p.total_installed_cost)} gross, {p.start_year}–{p.end_year}"
                                   for p in later)
                       + (f". The full roadmap leaves a {rm.remaining_gap_tons:,.1f} tCO₂e/yr gap to the "
                          "planning target." if rm.remaining_gap_tons > 0 else
                          ". The full roadmap meets the planning target."))
    recs = fp.funded_measures if fp is not None else (_phase1(rm).ecms if _phase1(rm) else [])
    verify = []
    if recs:
        big = _by_cost(recs)[0]
        verify.append(f"contractor quotes for the costs (database estimates — largest {_label(big)}, "
                      f"{money(big.installed_cost)})")
    inc = (fp.total_estimated_grants if fp is not None
           else sum(a.installed_cost - a.net_cost_after_incentives for a in recs))
    if inc > 0:
        verify.append(incentive_verify(inc))
    verify.append(f"the {port.base_year} baseline against 12 months of utility bills")
    verify.append(f"savings after interactions through {audit}")
    verify += list(extra_verify)
    if any(a.elec_kwh_saved < 0 for a in rm.all_ecms):
        verify.append("electrical service capacity before the electrification measures")
    if rm.remaining_gap_tons > 0 and rm.gap_closure_options:
        verify.append("how the remaining gap will be closed (options: "
                      + "; ".join(o.split(" — ")[1] if " — " in o else o for o in rm.gap_closure_options[:2]) + ")")
    out.append("Evidence still needed before approval: " + "; ".join(verify) + ".")
    return out
