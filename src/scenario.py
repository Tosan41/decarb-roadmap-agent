"""
Saved scenario record — one source for country, location, sources, assumptions and
assessment coverage. The app, the scenario JSON download, both workbooks and the
executive memo all read from ``scenario_record`` so they cannot disagree.
"""

from __future__ import annotations

import json
from datetime import date, datetime

from src.country import (
    ASSESSMENT_LABELS, ASSESSMENTS, country, ppa_location_context, site_country, site_currency,
    site_location,
)

SCHEMA = "veridis.decarb.scenario/1"


def _sites(rm) -> list:
    ld = rm.locale_details or {}
    return ld.get("site_objects") or list(rm.portfolio.buildings)


def _financials(rm) -> dict:
    """Capex, base case, carbon effect and the carbon assumptions behind them (src/carbon.py)."""
    from src import carbon
    fc = carbon.funded_case(rm)
    return {"full_roadmap": carbon.full_case(rm).to_dict(),
            "funded_package": None if fc is None else fc.to_dict(),
            "carbon_assumptions": [vars(a) for a in carbon.carbon_assumptions(rm)]}


def _emission_factors(rm) -> dict:
    """The German gas factor and input basis behind this export."""
    gas = [b for b in rm.portfolio.buildings
           if getattr(b, "is_germany", False) and b.heating_carrier == "natural_gas"]
    if not gas:
        return {}
    from src.de.constants import EF_GAS_HS, EF_GAS_SOURCE
    return {"natural_gas": {"factor": EF_GAS_HS, "unit": "kg CO2 per billed kWh (gross, Hs)",
                            "source": EF_GAS_SOURCE,
                            "sites": {b.name: {"input_basis": b.gas_input_basis,
                                               "kwh_entered": (b.heating_fuel_kwh if b.heating_fuel_kwh_entered
                                                               is None else b.heating_fuel_kwh_entered),
                                               "kwh_gross": b.heating_fuel_kwh} for b in gas}}}


def scenario_record(rm) -> dict:
    ld = rm.locale_details or {}
    port = rm.portfolio
    cov = {c.site: c for c in ld.get("coverage", [])}
    details = {d["building"]: d for d in ld.get("buildings", []) + ld.get("excluded_sites", [])}
    basis = ld.get("country_basis", getattr(port, "country_basis", {}))
    sites = []
    for b in _sites(rm):
        d = details.get(b.name, {})
        code = site_country(b, port)
        c = cov.get(b.name)
        sites.append({
            "name": b.name,
            "country": code,
            "country_name": country(code).name,
            "country_basis": basis.get(b.name, "site"),
            "currency": site_currency(b, port),
            "location": site_location(b, port).to_dict(),
            "ppa_context": ppa_location_context(b, port),
            "workflow": c.workflow if c else country(code).workflow,
            "coverage": c.to_dict() if c else None,
            "local_inputs": d.get("local_inputs", []),
            "fx_note": d.get("fx_note", ""),
            "assumptions": d.get("assumptions", []),
            "screening_only_measures": d.get("screening_only", []),
            "not_screened_measures": d.get("not_screened", []),
        })
    an = ld.get("analysis_date")
    from src.us_credits import federal_dict
    return {
        "schema": SCHEMA,
        "client": port.client_name,
        "analysis_date": an.isoformat() if isinstance(an, date) else an,
        "workflow": "us" if ld.get("locale") == "us" else "europe",
        "settings": {
            "default_country": getattr(port, "default_country", None),
            "reporting_currency": ld.get("currency"),
            "interface_language": getattr(port, "interface_language", "en"),
            "base_year": port.base_year, "target_year": port.target_year,
            "target_reduction_pct": port.target_reduction_pct,
            "discount_rate": port.discount_rate,
            "capital_budget": port.capital_budget,
        },
        "financials": _financials(rm),
        "emission_factors": _emission_factors(rm),
        "federal_solar_credit": federal_dict(rm) if ld.get("locale") == "us" else None,
        "exchange_rates": ld.get("fx_rates", []),
        "sites": sites,
        "rollup": {
            **{k: v for k, v in ld.get("coverage_summary", {}).items()},
            "sites_in_totals": [b.name for b in rm.portfolio.buildings],
            "baseline_co2_t": round(rm.baseline_co2_tons, 2),
            "roadmap_co2_reduction_t": round(rm.total_co2_reduction_tons, 2),
            "remaining_gap_t": round(rm.remaining_gap_tons, 2),
            "total_installed_cost": round(rm.total_installed_cost),
            "financial_totals_note": ("Financial totals include only costed measures at sites in "
                                      "the totals; screening-only measures are excluded."),
        },
    }


def scenario_json(rm) -> str:
    def enc(o):
        if isinstance(o, (date, datetime)):
            return o.isoformat()
        return str(o)
    return json.dumps(scenario_record(rm), indent=2, ensure_ascii=False, default=enc)


def coverage_rows(rec: dict) -> list[list]:
    """Header + one row per site: country, workflow, five assessments, rollup."""
    head = ["Site", "Country", "Country set by", "Currency", "Workflow",
            *[ASSESSMENT_LABELS[a] for a in ASSESSMENTS], "In totals", "Missing inputs"]
    rows = [head]
    for s in rec["sites"]:
        c = s["coverage"] or {"assessments": {}, "in_rollup": True, "missing_inputs": []}
        rows.append([s["name"], f"{s['country_name']} ({s['country']})", s["country_basis"],
                     s["currency"], s["workflow"],
                     *[c["assessments"].get(a, {}).get("level", "—") for a in ASSESSMENTS],
                     "yes" if c["in_rollup"] else "no", len(c["missing_inputs"])])
    return rows


def location_rows(rec: dict) -> list[list]:
    head = ["Site", "Country", "Region", "Municipality", "Postcode", "Electricity market",
            "Market source", "Generation project location"]
    rows = [head]
    for s in rec["sites"]:
        loc = s["location"]
        rows.append([s["name"], loc["country"], loc["region"] or "", loc["municipality"] or "",
                     loc["postcode"] or "", loc["electricity_market"] or "not determined",
                     loc["electricity_market_source"], "set in PPA phase (not this model)"])
    return rows
