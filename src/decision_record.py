"""
Saved scenarios and decision records (no Streamlit here).

A *saved scenario* is one roadmap basis (the funded package or the full roadmap) frozen as
plain JSON: inputs, results, assumptions, procurement handoff and versions. Its core never
changes after saving and carries a hash of itself. Two things may be added later: a decision
note, and *comparisons* — PPA results with the inputs that produced them.

A *decision record* is the downloadable file: one or more saved scenarios. The app keeps
saved scenarios in the browser session only; nothing is written to the server.

Opening a record shows what was saved and calculates nothing. ``portfolio_of`` rebuilds the
inputs for a fresh calculation, which the app always saves as a separate record.

Files are untrusted: values are JSON plus the small type whitelist below. Nothing is unpickled.
"""

from __future__ import annotations

import copy
import hashlib
import json
import math
import os
import re
import uuid
from dataclasses import fields, is_dataclass
from datetime import date, datetime, timezone
from enum import Enum
from functools import lru_cache
from typing import Any, Optional

from src.procurement_handoff import GRID_IMPORTS

FILE_SCHEMA = "veridis.decision_record/1"
SCENARIO_SCHEMA = "veridis.saved_scenario/1"
COMPARISON_SCHEMA = "veridis.saved_comparison/1"
FULL, FUNDED = "full_roadmap", "funded_package"
VIEW_LABEL = {FULL: "Full roadmap", FUNDED: "Funded package"}
MAX_FILE_MB = 25
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))

_MUTABLE = ("core_hash", "decision_note", "comparisons")


class RecordError(ValueError):
    """A decision record that cannot be opened; the message is for the user."""


# ---------------------------------------------------------------------------
# JSON with a type whitelist
# ---------------------------------------------------------------------------

@lru_cache(maxsize=1)
def _types() -> tuple[dict, dict]:
    from src import models as m
    from src.carbon import InternalCarbonPrice
    from src.country import FxRate
    from src.de import models as d
    from src.local_inputs import LocalInputs, Sourced
    from src.us_credits import FederalSolarInputs
    classes = (m.PortfolioInput, m.BuildingProfile, d.GermanBuilding, d.EpcEvidence, LocalInputs, Sourced,
               InternalCarbonPrice, FederalSolarInputs, FxRate)
    enums = (m.Locale, m.BuildingType, m.ClimateZone, m.BudgetTier, m.SBTiCategory, d.HeatingSystem,
             d.AutomationClass, d.WaermeplanPathway)
    return {c.__name__: c for c in classes}, {e.__name__: e for e in enums}


def encode(o: Any) -> Any:
    classes, enums = _types()
    if isinstance(o, Enum):
        if type(o).__name__ not in enums:
            raise TypeError(f"cannot save a {type(o).__name__}")
        return {"$enum": [type(o).__name__, o.name]}
    if o is None or isinstance(o, (bool, int, str)):
        return o
    if isinstance(o, float):
        return o if math.isfinite(o) else None
    if isinstance(o, datetime):
        return {"$datetime": o.isoformat()}
    if isinstance(o, date):
        return {"$date": o.isoformat()}
    if isinstance(o, tuple):
        return {"$tuple": [encode(x) for x in o]}
    if isinstance(o, list):
        return [encode(x) for x in o]
    if isinstance(o, dict):
        return {"$map": [[encode(k), encode(v)] for k, v in o.items()]}
    if is_dataclass(o) and type(o).__name__ in classes:
        return {"$type": type(o).__name__,
                "fields": {f.name: encode(getattr(o, f.name)) for f in fields(o) if f.init}}
    raise TypeError(f"cannot save a {type(o).__name__}")


def decode(o: Any) -> Any:
    if isinstance(o, list):
        return [decode(x) for x in o]
    if not isinstance(o, dict):
        return o
    classes, enums = _types()
    if "$enum" in o:
        cls, nm = o["$enum"]
        return enums[cls][nm]
    if "$date" in o:
        return date.fromisoformat(o["$date"])
    if "$datetime" in o:
        return datetime.fromisoformat(o["$datetime"])
    if "$tuple" in o:
        return tuple(decode(x) for x in o["$tuple"])
    if "$map" in o:
        return {decode(k): decode(v) for k, v in o["$map"]}
    if "$type" in o:
        cls = classes[o["$type"]]
        known = {f.name for f in fields(cls) if f.init}
        return cls(**{k: decode(v) for k, v in o["fields"].items() if k in known})
    raise RecordError("The record contains a value this version does not recognise.")


def _plain(o: Any) -> Any:
    """Strict JSON (dates as text), so a record in the session equals the one read back."""
    return json.loads(json.dumps(o, ensure_ascii=False,
                                 default=lambda x: x.isoformat() if isinstance(x, date) else str(x)))


def _sha(o: Any) -> str:
    return hashlib.sha256(json.dumps(o, sort_keys=True, ensure_ascii=False).encode()).hexdigest()


def _numbers(o):
    """6 and 6.0 are the same input."""
    if isinstance(o, bool) or o is None:
        return o
    if isinstance(o, (int, float)):
        return float(o)
    if isinstance(o, list):
        return [_numbers(x) for x in o]
    if isinstance(o, dict):
        return {k: _numbers(v) for k, v in o.items()}
    return o


def fingerprint(portfolio) -> Optional[str]:
    """Identifies a roadmap's inputs: any edited input gives a different value."""
    try:
        return _sha(_numbers(encode(portfolio)))[:16]
    except TypeError:
        return None


# ---------------------------------------------------------------------------
# Form state (the widgets' values, so a saved scenario can be edited)
# ---------------------------------------------------------------------------

_NOT_FORM = {"step", "show_help", "roadmap"}
ROADMAP_KEY = re.compile(r"(locale|input_mode|csv_buildings|_last_zip|_last_plz|"
                         r"(bld|tgt|us|sbti|de|eu|icp|fed)_[a-z0-9_]+)\Z")
PPA_KEY = re.compile(r"ppa_[a-z0-9_]+\Z")


def form_snapshot(state, keys) -> dict:
    out = {}
    for k in sorted(set(keys) - _NOT_FORM):
        if k in state:
            try:
                out[k] = encode(state[k])
            except TypeError:
                pass
    return out


def form_hash(form: dict) -> str:
    return _sha(_numbers({k: v for k, v in form.items() if not k.startswith("_last")}))[:16]


def restore_form(state, form: dict, allowed: re.Pattern) -> None:
    for k, v in form.items():
        if allowed.match(k):
            try:
                state[k] = decode(v)
            except Exception as exc:
                raise RecordError(f"The saved input {k!r} could not be read ({exc}).") from exc


# ---------------------------------------------------------------------------
# Versions
# ---------------------------------------------------------------------------

def app_commit() -> str:
    git = os.path.join(ROOT, ".git")
    try:
        with open(os.path.join(git, "HEAD")) as f:
            head = f.read().strip()
        if not head.startswith("ref: "):
            return head[:7]
        ref = head[5:]
        path = os.path.join(git, ref)
        if os.path.isfile(path):
            with open(path) as f:
                return f.read().strip()[:7]
        with open(os.path.join(git, "packed-refs")) as f:
            for line in f:
                if line.rstrip().endswith(" " + ref):
                    return line[:7]
    except OSError:
        pass
    return "unknown"


def _file_hash(*path: str) -> str:
    try:
        with open(os.path.join(ROOT, *path), "rb") as f:
            return hashlib.sha256(f.read()).hexdigest()[:12]
    except OSError:
        return "unknown"


def versions() -> dict:
    from src.de.constants import EF_GAS_SOURCE
    from src.procurement_handoff import SCHEMA as HANDOFF_SCHEMA
    from src.scenario import SCHEMA as ROADMAP_SCHEMA
    return {"app_commit": app_commit(),
            "schemas": {"decision_record": FILE_SCHEMA, "saved_scenario": SCENARIO_SCHEMA,
                        "roadmap_scenario": ROADMAP_SCHEMA, "procurement_handoff": HANDOFF_SCHEMA},
            "data": {"us_measures": "data/ecm_database.json sha256 " + _file_hash("data", "ecm_database.json"),
                     "de_measures": "data/ecm_database_de.json sha256 " + _file_hash("data", "ecm_database_de.json"),
                     "us_grid_factors": "EPA eGRID 2022", "de_gas_factor": EF_GAS_SOURCE}}


# ---------------------------------------------------------------------------
# Building a saved scenario
# ---------------------------------------------------------------------------

def _case(rm, view):
    from src import carbon
    return carbon.funded_case(rm) if view == FUNDED else carbon.full_case(rm)


def _measures(rm, view) -> list:
    return list(rm.funded_package.funded_measures if view == FUNDED else rm.all_ecms)


def _site_energy(b) -> dict:
    fuel = b.heating_fuel_kwh if hasattr(b, "heating_fuel_kwh") else b.natural_gas_therms
    return {"electricity_kwh": b.electricity_kwh, "fuel": fuel,
            "fuel_unit": "kWh" if hasattr(b, "heating_fuel_kwh") else "therms",
            "area": getattr(b, "area_m2", None) or getattr(b, "gross_area_sf", None)}


def _site_factors(b) -> dict:
    """kg CO₂e per kWh of grid electricity and of the heating fuel (US: t/therm for gas)."""
    if hasattr(b, "heating_fuel_kwh"):
        from src.de.normalization import emission_factor
        out = {}
        for c in {"electricity", b.heating_carrier}:
            try:
                out[c] = emission_factor(c, b)
            except Exception:
                out[c] = None
        return out
    from src.egrid import EGRID_SUBREGIONS, STATE_TO_SUBREGION
    from src.models import FuelType
    from src.us_engine import EMISSION_FACTORS
    return {"electricity": EGRID_SUBREGIONS[STATE_TO_SUBREGION.get(b.state, "RFCW")]["ef"],
            "natural_gas_t_per_therm": EMISSION_FACTORS[FuelType.NATURAL_GAS]}


def _site_tariffs(b) -> dict:
    if not hasattr(b, "heating_fuel_kwh"):
        return {"electricity": b.electricity_rate, "gas_per_therm": b.gas_rate, "demand_per_kw": b.demand_charge}
    if b.is_germany:
        return {"electricity": b.electricity_rate, "heating_fuel": b.heating_fuel_rate,
                "district_heating": b.district_heating_rate}
    return {k: s.value for k, s in b.local_inputs.tariffs.items()}


def _basis(rm, view, handoff) -> dict:
    """What must match before two saved scenarios' differences mean anything."""
    p = rm.portfolio
    loc = {s["building"]: s["location_text"] for s in (handoff or {}).get("sites", [])}
    icp = p.internal_carbon
    return {
        "view": view, "currency": (rm.locale_details or {}).get("currency") or "USD",
        "base_year": p.base_year, "target_year": p.target_year, "target_pct": p.target_reduction_pct,
        "discount_rate": p.discount_rate, "emissions": "tCO₂e/yr, Scope 1 + Scope 2",
        "sites": [[b.name, loc.get(b.name, "")] for b in p.buildings],
        "energy": [_site_energy(b) for b in p.buildings],
        "factors": [_site_factors(b) for b in p.buildings],
        "tariffs": [_site_tariffs(b) for b in p.buildings],
        "carbon": {"regulatory_rise_per_year": p.regulatory_escalation,
                   "tariff_co2": [[getattr(b, "fuel_tariff_co2", None), getattr(b, "tariff_co2_price", None)]
                                  for b in p.buildings]},
        "internal_carbon_price": None if icp is None else icp.price,
        "federal_solar": encode(p.federal_solar),
        "measure_scope": [[b.budget_tier.name for b in p.buildings], p.include_renewables,
                          p.include_electrification],
        "capital_budget": p.capital_budget if view == FUNDED else None,
    }


def _results(rm, view, handoff) -> dict:
    fc, fp = _case(rm, view), rm.funded_package
    funded = view == FUNDED
    red = fp.funded_co2_savings_t if funded else min(
        sum(a.annual_co2_savings_tons for a in rm.all_ecms), rm.baseline_co2_tons)
    st = rm.scope_targets
    gaps = [max(0.0, st[k].get("target_tons_exact", st[k]["target_tons"]) - sum(getattr(a, f) for a in rm.all_ecms))
            for k, f in (("scope1", "scope1_co2_savings_tons"), ("scope2", "scope2_co2_savings_tons"))]
    return {
        "gross": fc.gross, "incentives": fc.incentives, "net": fc.net, "annual": fc.annual,
        "payback": fc.payback(), "npv": fc.npv,
        "baseline_t": rm.baseline_co2_tons, "reduction_t": red,
        "reduction_pct": 100 * red / max(rm.baseline_co2_tons, 1e-9),
        "gap_t": fp.target_gap_t if funded else sum(gaps),
        "grid_mwh": None if handoff is None else handoff["totals"]["net_grid_demand_kwh"] / 1000,
        "measure_count": len(_measures(rm, view)),
        "financial_case": fc.to_dict(),
    }


def _assumptions(rm, view) -> list[dict]:
    from src import carbon
    p, out = rm.portfolio, []
    sym = {"EUR": "€", "USD": "$"}.get((rm.locale_details or {}).get("currency"), "")

    def add(item, value, status="Input", source=""):
        out.append({"item": item, "value": str(value), "status": status, "source": source})
    add("Baseline and forecast year", f"{p.base_year} → {p.target_year}")
    add("Reduction target", f"{p.target_reduction_pct:g}% per scope")
    add("Discount rate", f"{p.discount_rate:.2%}")
    add("Basis", VIEW_LABEL[view] + (f", {sym}{p.capital_budget:,.0f} gross budget" if view == FUNDED else ""))
    add("Measures considered", f"{p.buildings[0].budget_tier.name.replace('_', ' ').lower()} cost tier; renewables "
        f"{'yes' if p.include_renewables else 'no'}; electrification {'yes' if p.include_electrification else 'no'}")
    for b in p.buildings:
        e = _site_energy(b)
        add(f"Metered energy — {b.name}", f"{e['electricity_kwh']:,.0f} kWh electricity; "
            f"{e['fuel']:,.0f} {e['fuel_unit']} heating")
        add(f"Tariffs — {b.name}", "; ".join(f"{k.replace('_', ' ')} {sym}{v:g}" for k, v in _site_tariffs(b).items()))
        if hasattr(b, "has_solar_pond"):
            add(f"Pond for floating solar — {b.name}", "Confirmed" if b.has_solar_pond else
                "Not confirmed; floating solar not considered")
        add(f"Emission factors — {b.name}", "; ".join(
            f"{k.replace('_', ' ')} {'not supplied' if v is None else f'{v:.8g}'}" for k, v in _site_factors(b).items()),
            "Model")
    out += [vars(a).copy() for a in carbon.carbon_assumptions(rm)]
    if (rm.locale_details or {}).get("locale") == "us":
        from src.us_credits import federal_rows
        out += [vars(a).copy() for a in federal_rows(rm)]
    return out


def _measure_rows(rm, view) -> list[dict]:
    from src import carbon
    return [{"id": a.ecm.ecm_id, "name": a.ecm.name, "building": a.building.name, "phase": a.recommended_phase,
             "year": a.implementation_year, "gross": a.installed_cost, "net": carbon.net_capex(a),
             "annual_energy_savings_value": carbon.base_annual(a), "co2_t": a.annual_co2_savings_tons,
             "npv": a.npv} for a in _measures(rm, view)]


def _new_id(prefix: str) -> str:
    return f"{prefix}-{uuid.uuid4().hex[:10].upper()}"


def now_utc() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def core_hash(rec: dict) -> str:
    return _sha({k: v for k, v in rec.items() if k not in _MUTABLE})


def _seal(rec: dict) -> dict:
    rec = _plain(rec)
    rec["core_hash"] = core_hash(rec)
    return rec


def make_scenario(rm, view: str, name: str, form: Optional[dict] = None, note: str = "",
                  lineage_id: Optional[str] = None, revision: int = 1, parent: Optional[dict] = None,
                  example: bool = False) -> dict:
    """Freeze one basis of a calculated roadmap. ``example``: the shipped fictional sample."""
    from src.procurement_handoff import build_handoff
    from src.scenario import scenario_record
    name = (name or "").strip()
    if not name:
        raise RecordError("Enter a name for the scenario.")
    if view == FUNDED and rm.funded_package is None:
        raise RecordError("This roadmap has no funded package. Set a budget first, or save the full roadmap.")
    try:
        handoff, why = build_handoff(rm, view), ""
    except Exception as exc:
        handoff, why = None, str(exc)
    rid = _new_id("SC")
    return _seal({
        "schema": SCENARIO_SCHEMA, "record_id": rid, "lineage_id": lineage_id or rid, "revision": revision,
        "parent": parent, "name": name[:80], "saved_at": now_utc(), "view": view,
        "scenario_id": handoff["scenario_id"] if handoff else None,
        "site": handoff_site(handoff) or rm.portfolio.client_name,
        "market": sorted({s["grid_region"] or "undetermined" for s in handoff["sites"]}) if handoff else [],
        "inputs": {"portfolio": encode(rm.portfolio), "fingerprint": fingerprint(rm.portfolio), "form": form or {}},
        "basis": _basis(rm, view, handoff), "results": _results(rm, view, handoff),
        "assumptions": _assumptions(rm, view), "measures": _measure_rows(rm, view),
        "roadmap": scenario_record(rm), "handoff": handoff, "handoff_unavailable": why,
        "versions": versions(), "decision_note": (note or "").strip(), "comparisons": [],
        **({"example": True} if example else {}),
    })


def handoff_site(h: Optional[dict]) -> str:
    from src.procurement_handoff import handoff_title
    return handoff_title(h) if h else ""


def duplicate(rec: dict, name: Optional[str] = None) -> dict:
    """A copy with its own identity. Comparisons stay with the scenario they were run for."""
    out = copy.deepcopy(rec)
    rid = _new_id("SC")
    out.update(record_id=rid, lineage_id=rid, revision=1, saved_at=now_utc(),
               name=(name or f"Copy of {rec['name']}")[:80], comparisons=[],
               parent={"record_id": rec["record_id"], "name": rec["name"], "relation": "duplicate of"})
    return _seal(out)


def title(rec: dict) -> str:
    return rec["name"] + (f" (rev. {rec['revision']})" if rec["revision"] > 1 else "")


def active_handoff(rec: dict) -> dict:
    """The procurement handoff of a saved scenario, naming it."""
    if not rec.get("handoff"):
        raise RecordError("This scenario has no procurement handoff: " + (rec.get("handoff_unavailable") or ""))
    return {**copy.deepcopy(rec["handoff"]), "scenario_name": title(rec), "saved_record_id": rec["record_id"],
            "roadmap_fingerprint": rec["inputs"]["fingerprint"], "example": bool(rec.get("example"))}


def portfolio_of(rec: dict):
    try:
        return decode(rec["inputs"]["portfolio"])
    except Exception as exc:
        raise RecordError(f"The saved inputs could not be read ({exc}).") from exc


def recalculate(rec: dict, lib: dict) -> dict:
    """Run today's model on the saved inputs; the result is a new revision."""
    from src.orchestrator import run_decarb_analysis
    rm = run_decarb_analysis(portfolio_of(rec))
    return make_scenario(rm, rec["view"], rec["name"], rec["inputs"]["form"], lineage_id=rec["lineage_id"],
                         revision=next_revision(lib, rec["lineage_id"]), example=bool(rec.get("example")),
                         parent={"record_id": rec["record_id"], "name": title(rec), "relation": "recalculated from"})


def next_revision(lib: dict, lineage_id: str) -> int:
    return 1 + max((r["revision"] for r in lib.values() if r["lineage_id"] == lineage_id), default=0)


# ---------------------------------------------------------------------------
# Comparisons
# ---------------------------------------------------------------------------

def _evidence_gaps(comp: dict) -> list[dict]:
    s = comp["procurement_summary"]
    if "decision_gaps" in s:
        return s["decision_gaps"]
    kt = s["key_tradeoffs"]
    return ([{"bid": n, "finding": g} for n, v in kt["bids"].items() for g in v["top_evidence_gaps"]]
            + [{"bid": "Buyer", "finding": g} for g in kt["buyer_side_gaps"]])


def make_comparison(rec: dict, kind: str, runs: dict, form: dict, scoring: dict, existing: list,
                    note: str = "") -> dict:
    """PPA results with the inputs behind them. ``kind`` is "de" or "us"; runs = {case: result}."""
    from src.impact_ppa_ui import demand_chain
    comp = next(iter(runs.values()))["comparison"]
    src = comp.get("source_scenario")
    if not src or src["scenario_id"] != rec["scenario_id"]:
        raise RecordError("This comparison was not run on this scenario's demand.")
    s = comp["procurement_summary"]
    chain = demand_chain(comp)
    out = _plain({
        "schema": COMPARISON_SCHEMA, "comparison_id": _new_id("CP"), "saved_at": now_utc(), "kind": kind,
        "record_id": rec["record_id"], "scenario_id": rec["scenario_id"], "scenario_name": title(rec),
        "market": s["market"], "forecast_year": s["forecast_year"],
        "demand": {"imported_mwh": src["imported_net_grid_demand_kwh"] / 1000, "used_mwh": chain["used"],
                   "overridden": src["consumption_overridden"], "existing_mwh": chain["existing"],
                   "unconfirmed_mwh": chain["unconfirmed"], "remaining_mwh": chain["remaining"],
                   "basis": chain["basis"], "basis_text": chain["basis_text"],
                   "remaining_if_unconfirmed_confirmed_mwh": chain["other_remaining"], "units": s["units"]},
        "offers": [b["input"] for b in comp["bids"]], "existing_procurement": list(existing),
        "scoring": scoring, "evidence_gaps": _evidence_gaps(comp), "results": runs, "form": form,
        "decision_note": (note or "").strip(), "versions": versions(),
    })
    out["hash"] = _sha({k: v for k, v in out.items() if k != "hash"})
    return out


def comparison_label(c: dict) -> str:
    names = " vs ".join(str((o or {}).get("name", "illustrative bid")) for o in c["offers"])
    from src.impact_ppa_ui import BASIS_CONFIRMED, demand_chain
    d = c["demand"]
    ch = demand_chain(next(iter(c["results"].values()))["comparison"])      # also for results saved by earlier versions
    left = f", {ch['existing']:,.3f} deducted, {ch['remaining']:,.3f} MWh/yr to procure ({ch['basis_short']})"
    if ch["other_remaining"] is not None:
        left += (f", {ch['other_remaining']:,.3f} if {ch['unconfirmed']:,.3f} unconfirmed is confirmed"
                 if ch["basis"] == BASIS_CONFIRMED else f", {ch['other_remaining']:,.3f} on the confirmed basis")
    return (f"{names} · {c['market']} {c['forecast_year']} · forecast {d['imported_mwh']:,.3f} MWh/yr"
            + (f", overridden to {d['used_mwh']:,.3f}" if d["overridden"] else "")
            + left + f" · saved {c['saved_at'][:16].replace('T', ' ')} UTC")


def comparison_status(c: dict, rec: dict, selected: Optional[dict]) -> tuple[str, str]:
    """Does a bid result kept with ``rec`` belong to the selected scenario revision?
    ("current" | "revision" | "other" | "mismatch", text)."""
    if c["record_id"] != rec["record_id"] or c["scenario_id"] != rec["scenario_id"]:
        return "mismatch", f"Was not run on {title(rec)}. Do not rely on it for this scenario."
    if selected is None:
        return "other", f"Run on {title(rec)} ({rec['scenario_id']}). No saved scenario is selected."
    if rec["record_id"] == selected["record_id"]:
        return "current", f"Belongs to the selected scenario, revision {rec['revision']} ({rec['scenario_id']})."
    if rec["lineage_id"] == selected["lineage_id"]:
        return "revision", (f"Belongs to revision {rec['revision']} of this scenario ({rec['scenario_id']}); "
                            f"revision {selected['revision']} is selected.")
    return "other", f"Belongs to another scenario: {title(rec)} ({rec['scenario_id']})."


# ---------------------------------------------------------------------------
# File
# ---------------------------------------------------------------------------

def dump(records) -> str:
    return json.dumps({"schema": FILE_SCHEMA, "exported_at": now_utc(), "app_commit": app_commit(),
                       "how_to_reopen": "Veridis → Saved scenarios → Reopen a decision record",
                       "scenarios": list(records)}, indent=1, ensure_ascii=False)


_REQUIRED = ("record_id", "lineage_id", "revision", "name", "saved_at", "view", "inputs", "basis", "results",
             "assumptions", "measures", "versions", "core_hash", "comparisons")


def load(data: bytes) -> tuple[list[dict], list[str]]:
    """(saved scenarios, warnings). Raises RecordError with a message for the user."""
    if len(data) > MAX_FILE_MB * 1_000_000:
        raise RecordError(f"The file is larger than {MAX_FILE_MB} MB.")
    try:
        doc = json.loads(data.decode("utf-8"))
        schema = doc.get("schema", "")
    except Exception:
        raise RecordError("This is not a Veridis decision record (the file is not readable JSON).") from None
    if schema != FILE_SCHEMA:
        if schema.startswith("veridis.decision_record/"):
            raise RecordError(f"This record uses {schema}; this version of Veridis reads {FILE_SCHEMA}.")
        raise RecordError("This is not a Veridis decision record. Use the file from “Download decision record”.")
    recs, warn = doc.get("scenarios"), []
    if not isinstance(recs, list) or not recs:
        raise RecordError("The decision record contains no scenarios.")
    for r in recs:
        if not isinstance(r, dict) or any(k not in r for k in _REQUIRED) or r.get("schema") != SCENARIO_SCHEMA \
                or not isinstance(r["revision"], int) or not isinstance(r["comparisons"], list) \
                or r["view"] not in VIEW_LABEL:
            raise RecordError("The decision record is incomplete or uses another schema version.")
        try:                                     # everything the Saved scenarios page reads
            compare(r, r)
            (r["basis"]["view"], r["basis"]["measure_scope"], r["inputs"]["fingerprint"], r["inputs"]["form"].items(),
             r["results"]["baseline_t"] + 0, r["results"]["measure_count"], r["site"], r["scenario_id"], r["handoff"],
             r["versions"]["app_commit"], r["saved_at"][:16], r["decision_note"].strip(), r["name"].strip())
            [v + 0 for k, *_ in METRICS if (v := r["results"].get(k)) is not None]
            [(a["item"], a["value"], a["status"], a["source"]) for a in r["assumptions"]]
            [(m["id"], m["name"], m["building"], m["year"], round(m["gross"]), round(m["net"]), round(m["co2_t"], 2))
             for m in r["measures"]]
            [(comparison_label(c), c["comparison_id"], c["decision_note"], c["form"].items(), c["results"].items())
             for c in r["comparisons"]]
            if r["parent"]:
                r["parent"]["relation"], r["parent"]["name"]
        except Exception:
            raise RecordError("The decision record is damaged and cannot be opened.") from None
        if core_hash(r) != r["core_hash"]:
            warn.append(f"“{r['name']}” was changed outside Veridis after it was saved. Check its values.")
        for c in r["comparisons"]:
            if not isinstance(c, dict) or c.get("schema") != COMPARISON_SCHEMA:
                raise RecordError("A comparison in the record uses another schema version.")
            if _sha({k: v for k, v in c.items() if k != "hash"}) != c.get("hash"):
                warn.append(f"A comparison in “{r['name']}” was changed outside Veridis after it was saved.")
    return recs, warn


def merge(lib: dict, records: list[dict]) -> list[str]:
    """Add opened records to the session's library. A record already there is never overwritten."""
    said = []
    for r in records:
        have = lib.get(r["record_id"])
        if have is None:
            lib[r["record_id"]] = copy.deepcopy(r)
            said.append(f"Reopened “{title(r)}”.")
        elif have["core_hash"] == r["core_hash"]:
            ids = {c["comparison_id"] for c in have["comparisons"]}
            new = [copy.deepcopy(c) for c in r["comparisons"] if c["comparison_id"] not in ids]
            have["comparisons"] += new
            if not have["decision_note"]:
                have["decision_note"] = r.get("decision_note", "")
            said.append(f"“{title(r)}” is already open" + (f"; added {len(new)} comparison(s)." if new else "."))
        else:
            c = duplicate(r, f"{r['name']} (imported)")
            lib[c["record_id"]] = c
            said.append(f"“{title(r)}” differs from the one already open, so it was added as a copy.")
    return said


# ---------------------------------------------------------------------------
# Side by side
# ---------------------------------------------------------------------------

METRICS = [   # key, label, kind
    ("gross", "Gross capex", "money"), ("incentives", "Estimated incentives", "money"),
    ("net", "Net capex if incentives are realised", "money"), ("annual", "Annual savings, year 1", "money"),
    ("payback", "Simple payback on net capex", "years"), ("npv", "NPV over measure lives", "money"),
    ("reduction_t", "Emissions reduction (tCO₂e/yr, Scope 1 + 2)", "t"),
    ("gap_t", "Remaining target gap (tCO₂e/yr)", "t"), ("grid_mwh", GRID_IMPORTS + " (MWh/yr)", "mwh"),
]
_MONEY = ("gross", "incentives", "net", "annual", "npv")
_SAVINGS = ("annual", "payback", "npv")
_CARBON = ("reduction_t", "gap_t")
_ALL = tuple(k for k, *_ in METRICS)


def mismatches(a: dict, b: dict) -> list[tuple[str, tuple, bool]]:
    """(what differs, metrics it affects, whether their difference would mislead)."""
    x, y, out = a["basis"], b["basis"], []

    def check(key, metrics, hide, text):
        if x.get(key) != y.get(key):
            out.append((text(x.get(key), y.get(key)), metrics, hide))
    check("sites", _ALL, True, lambda p, q: "different sites")
    check("currency", _MONEY, True, lambda p, q: f"currency differs ({p} vs {q})")
    check("energy", _SAVINGS + _CARBON + ("grid_mwh",), True, lambda p, q: "baseline energy or floor area differs")
    check("base_year", _CARBON + ("grid_mwh",), True, lambda p, q: f"baseline year differs ({p} vs {q})")
    check("target_year", _CARBON + ("grid_mwh",), True, lambda p, q: f"forecast year differs ({p} vs {q})")
    check("target_pct", ("gap_t",), True, lambda p, q: f"reduction target differs ({p:g}% vs {q:g}%)")
    check("factors", _CARBON, True, lambda p, q: "emission factors differ")
    check("discount_rate", ("npv",), True, lambda p, q: f"discount rate differs ({p:.2%} vs {q:.2%})")
    check("carbon", _SAVINGS, True, lambda p, q: "carbon cost treatment differs")
    check("tariffs", _SAVINGS, False, lambda p, q: "tariffs differ")
    check("federal_solar", ("incentives", "net", "payback", "npv"), False, lambda p, q: "solar credit facts differ")
    return out


def compare(a: dict, b: dict) -> list[dict]:
    """One row per metric: both values, the difference (None = not shown) and notes."""
    diff, rows = mismatches(a, b), []
    for key, label, kind in METRICS:
        va, vb = a["results"].get(key), b["results"].get(key)
        notes = [t for t, ms, _ in diff if key in ms]
        hide = any(h for _, ms, h in diff if key in ms)
        delta = None if hide or va is None or vb is None else vb - va
        rows.append({"key": key, "label": label, "kind": kind, "a": va, "b": vb, "delta": delta,
                     "hidden": hide, "notes": notes})
    return rows
