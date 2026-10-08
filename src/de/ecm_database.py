"""Loader for data/ecm_database_de.json → GermanECM records."""

from __future__ import annotations

import json
from pathlib import Path

from src.de.models import GermanECM
from src.models import BuildingType, FuelType, ScopeImpact

_DB_PATH = Path(__file__).parent.parent.parent / "data" / "ecm_database_de.json"

_SCOPE_MAP = {
    "Scope 1": ScopeImpact.SCOPE_1_ONLY,
    "Scope 2": ScopeImpact.SCOPE_2_ONLY,
    "Both":    ScopeImpact.SCOPE_1_AND_2,
    "1→2":     ScopeImpact.SCOPE_1_TO_2,
}


def _first_reduce_pct(effects: list[dict]) -> list[float]:
    for e in effects:
        if e["type"] == "reduce":
            return e["pct"]
    return [0.0, 0.0, 0.0]


def _savings_fuel(effects: list[dict]) -> FuelType:
    """Dominant fuel for display only — the engine works per carrier."""
    uses = {e.get("end_use") for e in effects}
    if uses & {"heating", "dhw"}:
        return FuelType.NATURAL_GAS
    return FuelType.ELECTRICITY


def _parse(m: dict) -> GermanECM:
    lo, mid, hi = _first_reduce_pct(m["effects"])
    sizing = m["sizing"]
    return GermanECM(
        ecm_id=m["ecm_id"],
        name=m["name"],
        description=m["description"],
        domain=m["domain"],
        sub_domain=m.get("sub_domain", ""),
        applicable_building_types=[BuildingType(v) for v in m["applicable_building_types"]],
        savings_pct_low=lo,
        savings_pct_mid=mid,
        savings_pct_high=hi,
        savings_fuel=_savings_fuel(m["effects"]),
        affected_end_use=", ".join(sorted({e.get("end_use", e["type"]) for e in m["effects"]})),
        cost_per_unit=float(sizing["cost_per_unit"]),
        cost_unit=sizing["unit"],
        cost_tier=m["cost_tier"],
        useful_life_years=int(m["useful_life_years"]),
        annual_maintenance_pct=float(m["annual_maintenance_pct"]),
        prerequisite_ecms=list(m["prerequisites"]),
        sequence_priority=int(m["sequence_priority"]),
        scope_impact=_SCOPE_MAP[m["scope_impact"]],
        code_baseline="GEG 2024",
        data_source=m.get("data_source", ""),
        confidence_level=m.get("confidence_level", "medium"),
        last_updated=m.get("last_updated", ""),
        notes=m.get("notes", ""),
        name_de=m["name_de"],
        beg_funding_rate=float(m["beg_funding_rate"]),
        beg_category=m["beg_category"],
        beg_rate_with_heat_pump=m.get("beg_rate_with_heat_pump"),
        beg_bonuses=list(m.get("beg_bonuses", [])),
        beg_funded_share=float(m.get("beg_funded_share", 1.0)),
        geg_reference=m.get("geg_reference", ""),
        isfp_bonus=bool(m["isfp_bonus"]),
        scope_label=m["scope_impact"],
        phase=int(m["phase"]),
        phase_note=m.get("phase_note", ""),
        prerequisites=list(m["prerequisites"]),
        ordered_after=list(m["ordered_after"]),
        companions=list(m["companions"]),
        includes=list(m["includes"]),
        excluded_by=list(m["excluded_by"]),
        applicability=list(m["applicability"]),
        effects=m["effects"],
        sizing=sizing,
        cost_low_eur=float(m["cost_low_eur"]),
        cost_high_eur=float(m["cost_high_eur"]),
        payback_spec=m.get("payback_spec", ""),
        assumptions=list(m.get("assumptions", [])),
    )


def load_german_ecm_database(path: str | Path = _DB_PATH) -> list[GermanECM]:
    with open(path) as f:
        data = json.load(f)
    return [_parse(m) for m in data["measures"]]
