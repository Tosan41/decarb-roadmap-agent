"""
Decarb scenario → RE procurement handoff.

``build_handoff(roadmap, view)`` turns a completed roadmap (the full roadmap, or the
budget-constrained Funded Package) into the record the "RE Procurement &
Co-Benefits" page reads from ``st.session_state[HANDOFF_KEY]``: a scenario ID,
where the load is, and how much grid electricity is left to procure once the
scenario's measures are in place.

Electricity is recomputed by re-running each building's sequential stacking with
exactly the scenario's measures (the mechanism the Funded Package already uses), so
interactions such as heat-pump electrification adding load are included:

    post_retrofit_grid_demand_kwh   electricity drawn from the grid after the measures,
                                    before new on-site generation
    onsite_generation_kwh           on-site generation the scenario adds and self-uses
                                    (Europe: new PV + battery self-use credit;
                                     US: rooftop/carport PV, wind and other "generate" measures)
    net_grid_demand_kwh             post-retrofit demand minus that generation:
                                    the volume to procure

Baseline electricity is the metered grid figure, so existing on-site PV is already
netted out of it. Contractual instruments that the US measure library models as
electricity "savings" (off-site PPA/VPPA, community solar, RECs) are not physical
demand reductions. They are left out of the re-run so procurement isn't counted twice,
and they are listed in the record.

The decarb engine is annual, so ``time_resolution`` is always "annual". No hourly
profile is attached.
"""

from __future__ import annotations

import hashlib
import json
from datetime import date

from src.country import country, site_country, site_location

HANDOFF_KEY = "procurement_handoff"
SCHEMA = "veridis.procurement_handoff/1"
FULL, FUNDED = "full_roadmap", "funded_package"

# The one name for the volume handed over, on every page and in every export
GRID_IMPORTS = "Forecast grid imports after on-site generation"
STARTING_POINT = "The starting point for procurement."

# US measure library: contractual instruments, not on-site measures (see module doc)
CONTRACTUAL_MEASURES = {
    "REN-004": "Off-site renewable PPA / VPPA",
    "REN-009": "Community solar subscription",
    "REN-010": "Green power procurement (RECs)",
}


def _chosen_measures(rm, view: str) -> list:
    if view == FULL:
        return list(rm.all_ecms)
    if view == FUNDED:
        if rm.funded_package is None:
            raise ValueError("This roadmap has no Funded Package (no capital budget was set)")
        return list(rm.funded_package.funded_measures)
    raise ValueError(f"view must be {FULL!r} or {FUNDED!r}")


def _european_electricity(rm, bname: str, ids: set[str], measures: dict) -> dict:
    from src.de.engine import initial_state
    from src.de.pipeline import run_sequence
    ctx = {d["building"]: d["context"] for d in rm.locale_details["buildings"]}[bname]
    _, state = run_sequence([measures[i] for i in sorted(ids)], ctx, rm.portfolio,
                            ids | ctx.in_place)
    baseline = initial_state(ctx.norm.end_use_kwh).load_electricity()
    post = state.load_electricity()
    gen = state.pv_credit_kwh
    return {"baseline": baseline, "post": post, "gen": gen,
            "basis": "Final electricity (kWh) after sequential re-run of the scenario's measures; "
                     "on-site generation = new PV and battery self-use credited by the measures."}


def _us_electricity(rm, bname: str, ids: set[str]) -> dict:
    from src.us_engine import KBTU_FACTORS, run_us_sequence
    ctx = rm.locale_details["budget_contexts"][bname]
    kwh = KBTU_FACTORS["kwh"]
    baseline = sum(sum(p.values()) for (_, fuel), p in ctx.base_state.items() if fuel == "elec") / kwh
    applied = run_us_sequence(ctx, ids)
    gen = sum(a.elec_kwh_saved for a in applied if a.ecm.model == "generate")
    other = sum(a.elec_kwh_saved for a in applied if a.ecm.model != "generate")
    return {"baseline": baseline, "post": baseline - other, "gen": gen,
            "basis": "Grid electricity (kWh) after interactive re-run of the scenario's measures; "
                     "on-site generation = measures modelled as on-site generation."}


def _location_text(loc: dict, country_name: str) -> str:
    place = " ".join(x for x in (loc.get("municipality"), loc.get("postcode")) if x)
    return ", ".join(x for x in (place, loc.get("region"), country_name) if x)


def _scenario_id(core: dict) -> str:
    blob = json.dumps(core, sort_keys=True, default=str).encode()
    return "DS-" + hashlib.sha256(blob).hexdigest()[:8].upper()


def build_handoff(rm, view: str = FULL) -> dict:
    """Procurement handoff record for one decarb scenario (see module doc)."""
    ld = rm.locale_details or {}
    us = ld.get("locale") == "us"
    chosen = _chosen_measures(rm, view)
    port = rm.portfolio

    sites, measures, contractual = [], [], []
    for b in port.buildings:                      # sites in the roadmap totals only
        recs = [a for a in chosen if a.building.name == b.name]
        excluded = {a.ecm.ecm_id for a in recs if us and a.ecm.ecm_id in CONTRACTUAL_MEASURES}
        ids = {a.ecm.ecm_id for a in recs} - excluded
        if us:
            e = _us_electricity(rm, b.name, ids)
        else:
            e = _european_electricity(rm, b.name, ids, {a.ecm.ecm_id: a.ecm for a in recs})
        code = site_country(b, port)
        loc = site_location(b, port).to_dict()
        if us:
            from src.egrid import STATE_TO_SUBREGION
            grid_region = STATE_TO_SUBREGION.get(b.state, "RFCW")   # as src/orchestrator.py
            grid_basis = "EPA eGRID subregion from the site's state (as used for the roadmap's emission factor)"
        else:
            grid_region = loc["electricity_market"]
            grid_basis = loc["electricity_market_source"]
        post, gen = round(e["post"]), round(e["gen"])
        sites.append({
            "building": b.name,
            "building_type": b.building_type.value,
            "country": code,
            "country_name": country(code).name,
            "location": loc,
            "location_text": _location_text(loc, country(code).name),
            "grid_region": grid_region,
            "grid_region_basis": grid_basis,
            "baseline_grid_kwh": round(e["baseline"]),
            "post_retrofit_grid_demand_kwh": post,
            "onsite_generation_kwh": gen,
            "net_grid_demand_kwh": post - gen,
            "electricity_basis": e["basis"],
            "measure_count": len(ids),
        })
        for a in sorted(recs, key=lambda a: (a.recommended_phase, a.ecm.ecm_id)):
            row = {"building": b.name, "ecm_id": a.ecm.ecm_id, "name": a.ecm.name,
                   "phase": a.recommended_phase}
            (contractual if a.ecm.ecm_id in excluded else measures).append(row)

    fp = rm.funded_package if view == FUNDED else None
    an = ld.get("analysis_date") or date.today()
    an = an.isoformat() if isinstance(an, date) else str(an)
    totals = {k: sum(s[k] for s in sites) for k in (
        "baseline_grid_kwh", "post_retrofit_grid_demand_kwh", "onsite_generation_kwh", "net_grid_demand_kwh")}
    label = ("Full roadmap" if fp is None else
             f"Funded Package — {fp.money(fp.budget_gross)} gross budget, {fp.budget_period}")

    core = {"schema": SCHEMA, "view": view, "client": port.client_name, "analysis_date": an,
            "budget": None if fp is None else [fp.budget_gross, fp.budget_period],
            "sites": [(s["building"], s["post_retrofit_grid_demand_kwh"], s["onsite_generation_kwh"])
                      for s in sites],
            "measures": [(m["building"], m["ecm_id"]) for m in measures]}
    notes = ["Annual figures only. The decarb engine does not produce hourly load profiles."]
    if contractual:
        notes.append("Contractual instruments in the scenario (" + ", ".join(
            sorted({m["ecm_id"] for m in contractual})) + ") are not counted as demand "
            "reductions, so the volume to procure isn't reduced twice.")
    if ld.get("excluded_sites"):
        notes.append("Sites outside the roadmap totals (missing inputs) are not included: "
                     + ", ".join(d["building"] for d in ld["excluded_sites"]) + ".")
    return {
        "schema": SCHEMA,
        "scenario_id": _scenario_id(core),
        "scenario_view": view,
        "scenario_label": label,
        "client_name": port.client_name,
        "workflow": "us" if us else "europe",
        "analysis_date": an,
        "base_year": port.base_year,          # baseline year of the roadmap
        "target_year": port.target_year,      # horizon by which the scenario's measures are in place
        "time_resolution": "annual",
        "sites": sites,
        "totals": totals,
        "includes_onsite_generation": totals["onsite_generation_kwh"] > 0,
        "measures": measures,
        "excluded_contractual_measures": contractual,
        "budget": None if fp is None else {
            "gross": fp.budget_gross, "period": fp.budget_period, "currency": fp.currency},
        "notes": notes,
    }


def buyer_route(h: dict) -> str | None:
    """The buyer comparison that can take the whole scenario: "de" (every site in DE-LU),
    "us" (every site in one eGRID subregion), or None when the user must choose a market."""
    regions = {s["grid_region"] for s in h["sites"]}
    if h.get("workflow") == "us":
        return "us" if len(regions) == 1 and None not in regions else None
    return "de" if regions == {"DE-LU"} else None


def market_text(h: dict) -> str:
    """'DE-LU (bidding zone)' or 'RFCE, ERCT (eGRID subregions)'."""
    regions = sorted({s["grid_region"] or "undetermined" for s in h["sites"]})
    kind = "eGRID subregion" if h.get("workflow") == "us" else "bidding zone"
    return f"{', '.join(regions)} ({kind}{'s' if len(regions) > 1 else ''})"


def handoff_title(h: dict) -> str:
    """'HQ Office, Munich 80331, Germany' or '3 buildings (A, B, C)'."""
    s = h["sites"]
    if len(s) == 1:
        return f"{s[0]['building']}, {s[0]['location_text']}"
    names = ", ".join(x["building"] for x in s[:3]) + (", …" if len(s) > 3 else "")
    return f"{len(s)} buildings ({names})"
