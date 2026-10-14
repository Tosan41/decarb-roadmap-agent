"""
ECM knowledge base loader and applicability filter (Sections 4.1, 4.3).

Loads data/ecm_database.json and converts JSON string fields to their
Python enum equivalents. The filter function returns only the ECMs that
are applicable to a given building profile.
"""

import json
import os
from pathlib import Path

from src.models import (
    BuildingProfile, BuildingType, BudgetTier, ClimateZone, ECMRecord, FuelType,
    ScopeImpact,
)


def _derive_scope_impact(domain: str, savings_fuel: FuelType, name: str) -> ScopeImpact:
    """Auto-derive ScopeImpact from domain, fuel type, and name."""
    d = domain.lower()
    n = name.lower()
    if d == "electrification" or "heat pump" in n or "electrif" in n or "hpwh" in n:
        return ScopeImpact.SCOPE_1_TO_2
    if d == "envelope":
        return ScopeImpact.SCOPE_1_AND_2
    if savings_fuel == FuelType.NATURAL_GAS:
        return ScopeImpact.SCOPE_1_ONLY
    return ScopeImpact.SCOPE_2_ONLY

_DB_PATH = Path(__file__).parent.parent / "data" / "ecm_database.json"

BUDGET_COST_TIERS: dict[BudgetTier, list[str]] = {
    BudgetTier.LOW_COST:      ["Low"],
    BudgetTier.MODERATE:      ["Low", "Medium"],
    BudgetTier.AGGRESSIVE:    ["Low", "Medium", "High"],
    BudgetTier.DEEP_RETROFIT: ["Low", "Medium", "High", "Very high"],
}

# Required-equipment tag → check function
# Each callable takes BuildingProfile and returns True if the requirement is met.
_EQUIPMENT_CHECKS: dict[str, "Callable"] = {
    "fluorescent_lighting": lambda b: b.lighting_type in ("fluorescent", "mixed", None),
    "HID_lighting":         lambda b: b.lighting_type in ("HID", "mixed", None),
    "has_bms":              lambda b: b.has_bms,
    "gas_boiler":           lambda b: b.natural_gas_therms > 0 and b.hvac_type in ("boiler", None),
    "chiller":              lambda b: b.hvac_type in ("chiller", None),
    "rtu":                  lambda b: b.hvac_type in ("RTU", None),
    "demand_charge":        lambda b: b.demand_charge > 0,
    "steam_system":         lambda b: b.natural_gas_therms > 0,
    "compressed_air":       lambda b: b.building_type == BuildingType.INDUSTRIAL,
    "refrigeration":        lambda b: b.building_type in (
        BuildingType.GROCERY, BuildingType.RETAIL, BuildingType.HEALTHCARE,
        BuildingType.HOSPITALITY, BuildingType.INDUSTRIAL,
    ),
}

# Excluded-if-exists tag → check function (returns True if item EXISTS → ECM should be excluded)
_EXCLUSION_CHECKS: dict[str, "Callable"] = {
    "LED_lighting":  lambda b: b.lighting_type == "LED",
    "heat_pump":     lambda b: b.hvac_type in ("heat pump", "VRF"),
    "VRF":           lambda b: b.hvac_type == "VRF",
    "new_chiller":   lambda b: b.hvac_type == "chiller" and (b.hvac_age_years or 99) < 10,
    "new_boiler":    lambda b: b.hvac_type == "boiler" and (b.hvac_age_years or 99) < 10,
    "has_bms":       lambda b: b.has_bms,
    "no_gas":        lambda b: b.natural_gas_therms == 0,
}


def _bt_from_value(value: str) -> BuildingType:
    for bt in BuildingType:
        if bt.value == value:
            return bt
    raise ValueError(f"Unknown BuildingType value: {value!r}")


def _cz_from_name(name: str) -> ClimateZone:
    return ClimateZone[name]


def _ft_from_name(name: str) -> FuelType:
    return FuelType[name]


def _parse_record(m: dict) -> ECMRecord:
    building_types = [_bt_from_value(v) for v in m.get("applicable_building_types", [])]
    climate_zones  = [_cz_from_name(n) for n in m.get("applicable_climate_zones", [])]
    savings_fuel   = _ft_from_name(m["savings_fuel"])

    max_sf = m.get("max_building_size_sf")
    max_sf = float("inf") if max_sf is None else float(max_sf)

    return ECMRecord(
        ecm_id=m["ecm_id"],
        name=m["name"],
        description=m.get("description", ""),
        domain=m["domain"],
        sub_domain=m.get("sub_domain", ""),
        applicable_building_types=building_types,
        applicable_climate_zones=climate_zones,
        min_building_size_sf=float(m.get("min_building_size_sf", 0)),
        max_building_size_sf=max_sf,
        required_existing_equipment=m.get("required_existing_equipment", []),
        excluded_if_exists=m.get("excluded_if_exists", []),
        savings_pct_low=float(m.get("savings_pct_low", 0)),
        savings_pct_mid=float(m.get("savings_pct_mid", 0)),
        savings_pct_high=float(m.get("savings_pct_high", 0)),
        savings_fuel=savings_fuel,
        affected_end_use=m.get("affected_end_use", ""),
        pct_of_end_use=float(m.get("pct_of_end_use", 1.0)),
        climate_adjustments=m.get("climate_adjustments", {}),
        cost_per_unit=float(m.get("cost_per_unit", 0)),
        cost_unit=m.get("cost_unit", "sf"),
        cost_tier=m.get("cost_tier", "Medium"),
        regional_cost_factor=float(m.get("regional_cost_factor", 1.0)),
        useful_life_years=int(m.get("useful_life_years", 15)),
        annual_maintenance_pct=float(m.get("annual_maintenance_pct", 0.01)),
        ira_eligible=bool(m.get("ira_eligible", False)),
        ira_credit_pct=float(m.get("ira_credit_pct", 0.0)),
        common_utility_rebate=bool(m.get("common_utility_rebate", False)),
        typical_rebate_per_unit=float(m.get("typical_rebate_per_unit", 0.0)),
        interaction_group=m.get("interaction_group", ""),
        interaction_type=m.get("interaction_type", "none"),
        interaction_factor=float(m.get("interaction_factor", 1.0)),
        prerequisite_ecms=m.get("prerequisite_ecms", []),
        sequence_priority=int(m.get("sequence_priority", 50)),
        code_baseline=m.get("code_baseline", ""),
        exceeds_code=bool(m.get("exceeds_code", True)),
        ipmvp_option=m.get("ipmvp_option", ""),
        data_source=m.get("data_source", ""),
        confidence_level=m.get("confidence_level", "medium"),
        last_updated=m.get("last_updated", ""),
        notes=m.get("notes", ""),
        scope_impact=_derive_scope_impact(
            m["domain"], _ft_from_name(m["savings_fuel"]), m["name"]
        ),
        segment=m.get("segment", ""),
        model=m.get("model", "reduce"),
        conversion=m.get("conversion"),
        exclusion_reason=m.get("exclusion_reason", ""),
        overlap_family=m.get("overlap_family", ""),
        quantity_basis=m.get("quantity_basis"),
    )


def load_ecm_database(path: str | Path = _DB_PATH) -> list[ECMRecord]:
    """Load and parse the ECM database from JSON."""
    with open(path) as f:
        data = json.load(f)
    return [_parse_record(m) for m in data["measures"]]


def filter_ecms(
    building: BuildingProfile,
    ecm_database: list[ECMRecord],
    budget_tier: BudgetTier | None = None,
    include_renewables: bool = True,
    include_electrification: bool = True,
) -> list[ECMRecord]:
    """
    Filter the universal ECM database for a specific building (Section 4.3).

    Filtering order:
    1. Building type
    2. Climate zone (if ECM specifies)
    3. Building size range
    4. Required existing equipment
    5. Equipment exclusions
    6. Budget tier / cost tier
    7. Domain exclusions (renewables, electrification toggles)

    Returns applicable ECMs sorted by sequence_priority ascending.
    """
    budget = budget_tier or building.budget_tier
    allowed_costs = BUDGET_COST_TIERS[budget]
    applicable = []

    for ecm in ecm_database:
        # 0. Measures not credited as building decarbonization (see exclusion_reason)
        if ecm.model == "exclude":
            continue

        # 1. Building type
        if building.building_type not in ecm.applicable_building_types:
            continue

        # 2. Climate zone (empty list = all zones)
        if ecm.applicable_climate_zones:
            if building.climate_zone not in ecm.applicable_climate_zones:
                continue

        # 3. Building size
        if building.gross_area_sf < ecm.min_building_size_sf:
            continue
        if building.gross_area_sf > ecm.max_building_size_sf:
            continue

        # 4. Required equipment
        skip = False
        for req in ecm.required_existing_equipment:
            check = _EQUIPMENT_CHECKS.get(req)
            if check and not check(building):
                skip = True
                break
        if skip:
            continue

        # 5. Equipment exclusions
        for excl in ecm.excluded_if_exists:
            check = _EXCLUSION_CHECKS.get(excl)
            if check and check(building):
                skip = True
                break
        if skip:
            continue

        # 6. Budget tier
        if ecm.cost_tier not in allowed_costs:
            continue

        # 7. Domain exclusions
        if not include_renewables and ecm.domain == "Renewables":
            continue
        if not include_electrification and (ecm.domain == "Electrification"
                                            or ecm.model == "convert"):
            continue

        applicable.append(ecm)

    applicable.sort(key=lambda e: e.sequence_priority)
    return applicable
