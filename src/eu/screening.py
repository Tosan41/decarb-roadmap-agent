"""
Engineering screening for European sites outside Germany.

The German measure models (end-use physics, sequencing, stacking) are reused.
Nothing location-specific from Germany is: tariffs, emission factors, installed
costs, PV / solar-thermal yields, heat-pump SCOP, export tariff and carbon price
come only from the site's labelled inputs (src/local_inputs.py). BEG grants,
heat planning (WPG), the GModG heating law, §60b deadlines, EPBD/GModG benchmarks
and the BEHG levy are not applied.

Three outcomes per measure:
  costed           — all inputs present → in the roadmap, rollups and MAC ranking;
  screening only   — physics inputs present, installed cost missing → energy and
                     CO₂ shown (applied alone to the baseline), outside all rollups;
  not screened     — a physics input is missing → the missing input is shown.
A site whose baseline cannot be calculated (missing factor or tariff for a
carrier it uses) is left out of the rollup and listed with its missing inputs.
"""

from __future__ import annotations

import math
from dataclasses import dataclass, field
from datetime import date

from src.country import (
    BENCHMARKS_NOT_ASSESSED, FUNDING_NOT_ASSESSED, MISSING, NOT_ASSESSED,
    REGULATORY_NOT_ASSESSED, SCREENING, SITE_SUPPLIED, Coverage, SiteCoverage, country,
    site_country,
)
from src.local_inputs import CARRIER_LABELS

PV_IDS = ("R01", "R02", "R03")
SOLAR_THERMAL_IDS = ("W02", "R04")

END_USE_SPLIT_NOTE = ("End-use split of metered energy uses generic building-type profiles "
                      "(derived from German practice) — a screening assumption; replace with "
                      "sub-metered loads where available.")


def baseline_missing(b) -> list[str]:
    """Inputs needed to calculate the site's baseline energy cost and emissions."""
    from src.de.normalization import carrier_totals, end_use_by_carrier
    li = b.local_inputs
    used = [c for c, kwh in carrier_totals(end_use_by_carrier(b)).items() if kwh > 0]
    out = []
    for c in used:
        if li.emission_factor(c) is None:
            out.append(f"Emission factor — {CARRIER_LABELS[c]} (kg CO₂/kWh)")
        if li.tariff(c) is None:
            out.append(f"Tariff — {CARRIER_LABELS[c]} (per kWh)")
    return out


def physics_missing(ecm, b) -> list[str]:
    """Inputs a measure's energy/CO₂ model needs at this site (cost excluded)."""
    li, short = b.local_inputs, ecm.ecm_id[7:]
    out = []
    if short in PV_IDS and li.pv_yield_kwh_per_kwp is None:
        out.append("PV specific yield (kWh/kWp·a)")
    if short in SOLAR_THERMAL_IDS and li.solar_thermal_yield_kwh_per_m2 is None:
        out.append("Solar thermal yield (kWh/m²·a)")
    for eff in ecm.effects:
        if eff["type"] != "convert":
            continue
        to = eff["to"]
        if to == "electricity" and li.heat_pump_scop is None:
            out.append("Heat pump SCOP")
        if li.emission_factor(to) is None:
            out.append(f"Emission factor — {CARRIER_LABELS[to]} (kg CO₂/kWh)")
        if li.tariff(to) is None:
            out.append(f"Tariff — {CARRIER_LABELS[to]} (per kWh)")
    return list(dict.fromkeys(out))


def cost_missing(ecm, b) -> bool:
    return b.local_inputs.installed_cost(ecm.ecm_id[7:]) is None


@dataclass
class Partition:
    costed: dict = field(default_factory=dict)          # ecm_id → ecm
    screening_only: dict = field(default_factory=dict)  # ecm_id → (ecm, reason)
    not_screened: dict = field(default_factory=dict)    # ecm_id → (ecm, [missing inputs])


def partition(selected: dict, in_place: set, b) -> Partition:
    p = Partition()
    for i, ecm in selected.items():
        miss = physics_missing(ecm, b)
        if miss:
            p.not_screened[i] = (ecm, miss)
        elif cost_missing(ecm, b):
            p.screening_only[i] = (ecm, f"Installed cost — {i[7:]} {ecm.name}")
        else:
            p.costed[i] = ecm
    # A measure cannot be costed (or screened) without what it depends on
    changed = True
    while changed:
        changed = False
        for i, ecm in list(p.costed.items()) + [(k, v[0]) for k, v in p.screening_only.items()]:
            for d in ecm.prerequisites + ecm.companions:
                if d in in_place:
                    continue
                if d in p.not_screened:
                    p.costed.pop(i, None)
                    p.screening_only.pop(i, None)
                    p.not_screened[i] = (ecm, [f"depends on {d[7:]}, which is not screened"])
                    changed = True
                    break
                if d in p.screening_only and i in p.costed:
                    del p.costed[i]
                    p.screening_only[i] = (ecm, f"depends on {d[7:]}, which has no installed cost")
                    changed = True
                    break
            if changed:
                break
    return p


def not_assessed_details(b, as_of: date) -> dict:
    """German-only details replaced by explicit 'not assessed' values."""
    from src.de.regulatory import MepsAssessment, MEPS_NOT_ASSESSED
    from src.de.waermeplan import NOT_ASSESSED as HP_NOT_ASSESSED, HeatPlanningFact
    name = country(b.country).name
    facts = {k: HeatPlanningFact(k, q, HP_NOT_ASSESSED, f"{REGULATORY_NOT_ASSESSED} ({name}).",
                                 "", None, as_of)
             for k, q in (("plan", "Heat plan published"), ("designation", "Site in designated area"),
                          ("connection", "Network connection available"))}
    facts["pathway_basis"] = (f"Heating choice is an engineering screening — {name}: local heat "
                              "planning and heating rules not assessed.")
    facts["analysis_date"] = as_of
    return {
        "waermeplan": None,
        "heat_planning": facts,
        "heating_law_path": [],
        "meps": MepsAssessment(status=MEPS_NOT_ASSESSED, headline=REGULATORY_NOT_ASSESSED,
                               benchmark=BENCHMARKS_NOT_ASSESSED, finding=None,
                               analysis_date=as_of),
        "epc_before": "", "epc_benchmark_only": True, "epc_after": "n/a", "epc_after_no_pv": "n/a",
        "primary_eui_before": None, "primary_eui_after": None, "primary_eui_after_no_pv": None,
        "existing_pv_estimated": False,
        "beg_total_eur": 0.0, "isfp_total_eur": 0.0,
        "pathway": "not assessed",
    }


def site_coverage(b, portfolio, *, baseline_gaps=(), part: Partition | None = None) -> SiteCoverage:
    code = site_country(b, portfolio)
    li = b.local_inputs
    missing = list(baseline_gaps)
    eng_text = "Measure physics only (German measure models without German data). " + END_USE_SPLIT_NOTE
    if part is not None:
        for i, (ecm, miss) in part.not_screened.items():
            missing.append(f"{i[7:]} {ecm.name}: " + "; ".join(miss))
        for i, (ecm, why) in part.screening_only.items():
            missing.append(f"{i[7:]} {ecm.name}: {why} (energy/CO₂ only, outside rollups)"
                           if why.startswith("depends") else f"{why} (energy/CO₂ only, outside rollups)")
    tf_level = MISSING if baseline_gaps else SITE_SUPPLIED
    srcs = tuple(dict.fromkeys(s.source for s in [*li.tariffs.values(), *li.emission_factors.values()]))
    assess = {
        "engineering": Coverage(MISSING if baseline_gaps else SCREENING, eng_text),
        "benchmarks": Coverage(NOT_ASSESSED, BENCHMARKS_NOT_ASSESSED),
        "tariffs_factors": Coverage(tf_level, "Site-supplied tariffs and emission factors"
                                    + (" — incomplete" if baseline_gaps else ""), srcs),
        "funding": Coverage(NOT_ASSESSED, FUNDING_NOT_ASSESSED),
        "regulatory": Coverage(NOT_ASSESSED, REGULATORY_NOT_ASSESSED),
    }
    note = ("Baseline cannot be calculated — site left out of portfolio totals until the "
            "missing inputs are supplied." if baseline_gaps else
            "Engineering screening included in the portfolio totals.")
    return SiteCoverage(b.name, code, "eu_screening", assess, missing,
                        in_rollup=not baseline_gaps, rollup_note=note)


def screening_only_results(part: Partition, b, norm, lt_ok) -> list[dict]:
    """Energy and CO₂ of uncosted measures, each applied alone to the baseline."""
    from src.de.engine import apply_measure, initial_state, scope_split_tons
    out = []
    for i, (ecm, why) in part.screening_only.items():
        res = apply_measure(ecm, b, initial_state(norm.end_use_kwh, b), lt_ok)
        s1, s2 = scope_split_tons(res.delta_kwh, b)
        out.append({"id": i[7:], "name": ecm.name, "final_kwh": round(sum(res.delta_kwh.values())),
                    "co2_t": round(s1 + s2, 2), "missing": why,
                    "basis": "applied alone to the baseline; not stacked; outside rollups"})
    return out


def analyze_screening_site(b, portfolio, db, as_of: date):
    """→ (applied, norm, details), or (None, None, details) when the baseline cannot
    be calculated."""
    from src.de.engine import low_temp_achievable, planning_start_year, schedule, select_measures
    from src.de.normalization import normalize_german_building
    from src.de.pipeline import MIN_CO2_SAVINGS_T, BuildingContext, run_sequence, standalone_macs

    gaps = baseline_missing(b)
    base = {"building": b.name, "country": site_country(b, portfolio), "workflow": "eu_screening",
            "local_inputs": b.local_inputs.sources(), "fx_note": b.local_inputs.fx_note,
            "assumptions": [END_USE_SPLIT_NOTE, *b.input_assumptions]}
    if gaps:
        return None, None, {**base, "coverage": site_coverage(b, portfolio, baseline_gaps=gaps)}

    norm = normalize_german_building(b, portfolio.base_year, portfolio.carbon_cost_enabled)
    sel = select_measures(b, db, portfolio.include_renewables, portfolio.include_electrification)
    part = partition(sel.selected, set(sel.in_place), b)
    years, phases, sched_notes = schedule(sel.selected, portfolio.base_year, portfolio.target_year,
                                          {}, planning_start_year(portfolio.base_year, as_of))
    lt_ok = low_temp_achievable(b, set(part.costed))
    ids = set(part.costed)
    ctx = BuildingContext(
        building=b, norm=norm, lt_ok=lt_ok, years=years, phases=phases,
        standalone_mac=standalone_macs(part.costed.values(), b, norm, lt_ok, years, portfolio, ids),
        in_place=set(sel.in_place), deadlines={})
    applied, _state = run_sequence(list(part.costed.values()), ctx, portfolio, ids)
    needed = {p for a in applied for p in a.ecm.prerequisites + a.ecm.companions}
    kept = [a for a in applied
            if abs(a.annual_co2_savings_tons) >= MIN_CO2_SAVINGS_T or a.ecm.ecm_id in needed]
    cp = b.local_inputs.carbon_price
    details = {
        **base,
        **not_assessed_details(b, as_of),
        "selection_notes": sel.notes, "schedule_notes": sched_notes,
        "dropped_no_effect": [a.ecm.ecm_id[7:] for a in applied if a not in kept],
        "in_place": sorted(i[7:] for i in sel.in_place),
        "heat_generator": sel.heat_generator if sel.heat_generator in part.costed else None,
        "heat_generator_year": years.get(sel.heat_generator) if sel.heat_generator in part.costed else None,
        "low_temp_achievable": lt_ok,
        "screening_only": screening_only_results(part, b, norm, lt_ok),
        "not_screened": [{"id": i[7:], "name": e.name, "missing": m}
                         for i, (e, m) in part.not_screened.items()],
        "coverage": site_coverage(b, portfolio, part=part),
        "context": ctx,
        "co2_price_path": ({y: b.local_inputs.carbon_price_value()
                            for y in range(portfolio.base_year, portfolio.target_year + 1)}
                           if cp and portfolio.carbon_cost_enabled else {}),
    }
    return kept, norm, details


def is_nan(x) -> bool:
    return isinstance(x, float) and math.isnan(x)
