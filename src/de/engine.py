"""
German roadmap engine (spec §3, §5, §7 items 4–5).

1. Applicability — which measures fit the building; which are already in place.
2. Heat generator choice — one of H05/H06/H07/H08, driven by the Wärmeplan
   pathway and whether the building can reach ≤55 °C flow temperature.
3. Packages and exclusions — K01 replaces E05+V02; K02/W01 dropped when a
   heat pump or district heating already covers that service.
4. Prerequisite chains — H02 before H06/H07, A01 before A02, R01 before R03
   (added if missing, dependent dropped if impossible); E06 only with V01.
5. Scheduling — spec phase, then ordering constraints: hard prerequisites and
   soft orderings (envelope before heat pump, E03 before R01) push the
   dependent measure at least one year later; companions share a year.
6. Energy accounting — measures are applied in implementation order to the
   remaining energy of each end use and carrier, so savings never exceed the
   baseline and a heat pump installed after envelope work is sized on, and
   converts, the reduced load.
"""

from __future__ import annotations

from datetime import date

import copy
import math
from dataclasses import dataclass, field

from src.de.constants import (
    BATTERY_KWH_PER_KWP, BIPV_YIELD_KWH_PER_KWP, BOILER_EFFICIENCY, COOLING_EER,
    COOLING_FULL_LOAD_HOURS, DHW_HEAT_PUMP_SCOP, DISTRICT_HEATING_SUBSTATION_EFFICIENCY,
    EEG_FEED_IN_EUR_PER_KWH, HEATING_FULL_LOAD_HOURS, HEAT_PUMP_SCOP_HIGH_TEMP,
    HEAT_PUMP_SCOP_LOW_TEMP, MIN_SPACE_HEAT_KWH_M2, OVERLAP_CAPS, PV_KWP_PER_M2_ROOF, PV_MAX_SELF_SUFFICIENCY,
    PV_MAX_SELF_SUFFICIENCY_WITH_BATTERY, PV_SELF_CONSUMPTION,
    PV_SELF_CONSUMPTION_WITH_BATTERY, PV_YIELD_KWH_PER_KWP, SCOPE1_CARRIERS,
    SOLAR_THERMAL_DHW_KWH_PER_M2, SOLAR_THERMAL_HEATING_KWH_PER_M2, STOREY_HEIGHT_M,
    WINDOW_TO_WALL_RATIO,
)
from src.sequential import end_uses_for_domain, group_capped_pct
from src.de.models import (
    AutomationClass, FOSSIL_BOILERS, GermanBuilding, GermanECM, HeatingSystem,
    NON_CONDENSING_BOILERS, WaermeplanPathway,
)

FOSSIL_HEAT_CARRIERS = {"natural_gas", "heating_oil", "lpg"}
HEAT_GENERATORS = ("ECM-DE-H05", "ECM-DE-H06", "ECM-DE-H07", "ECM-DE-H08")
ENVELOPE_FOR_FLOW_TEMP = ("ECM-DE-E01", "ECM-DE-E02", "ECM-DE-E03")


def _id(short: str) -> str:
    return f"ECM-DE-{short}"


# ---------------------------------------------------------------------------
# Location-dependent parameters. Germany: built-in national values. Elsewhere:
# site-supplied only — a measure that needs a missing value is not screened.
# ---------------------------------------------------------------------------

PV_MEASURES = ("ECM-DE-R01", "ECM-DE-R02", "ECM-DE-R03")
SOLAR_THERMAL_MEASURES = ("ECM-DE-W02", "ECM-DE-R04")
BIPV_TO_ROOF_YIELD = BIPV_YIELD_KWH_PER_KWP / PV_YIELD_KWH_PER_KWP   # vertical vs roof (geometry)


def pv_yield(b: GermanBuilding) -> float:
    if b.is_germany:
        return PV_YIELD_KWH_PER_KWP
    s = b.local_inputs.pv_yield_kwh_per_kwp
    return s.value if s else math.nan


def solar_thermal_yield(b: GermanBuilding, dhw: bool) -> float:
    if b.is_germany:
        return SOLAR_THERMAL_DHW_KWH_PER_M2 if dhw else SOLAR_THERMAL_HEATING_KWH_PER_M2
    s = b.local_inputs.solar_thermal_yield_kwh_per_m2
    return s.value if s else math.nan


def export_tariff(b: GermanBuilding) -> float:
    if b.is_germany:
        return EEG_FEED_IN_EUR_PER_KWH
    v = b.local_inputs.export_value()
    return v if v is not None else 0.0    # not supplied → exported PV valued at zero


def heat_pump_scop(b: GermanBuilding, lt_ok: bool) -> float:
    if not b.is_germany:
        s = b.local_inputs.heat_pump_scop
        return s.value if s else math.nan
    return HEAT_PUMP_SCOP_LOW_TEMP if lt_ok else HEAT_PUMP_SCOP_HIGH_TEMP


def site_installed_cost(ecm: GermanECM, b: GermanBuilding) -> float:
    """Outside Germany: the site-supplied total (no German cost data); NaN if missing."""
    v = b.local_inputs.installed_cost(ecm.ecm_id[7:])
    return v if v is not None else math.nan


# ---------------------------------------------------------------------------
# 1. Applicability
# ---------------------------------------------------------------------------

def _predicates(b: GermanBuilding, include_renewables: bool) -> dict[str, tuple[bool, bool]]:
    """predicate → (applies, already_in_place). already_in_place=True means the
    measure isn't needed because its outcome exists (it satisfies prerequisites)."""
    hs, carrier = b.heating_system, b.heating_carrier
    return {
        "hydronic":                     (b.is_hydronic, False),
        "not_hydraulic_balancing_done": (not b.hydraulic_balancing_done, b.hydraulic_balancing_done),
        "boiler":                       (hs in FOSSIL_BOILERS or hs == HeatingSystem.WOOD_PELLETS, False),
        "non_condensing_boiler":        (hs in NON_CONDENSING_BOILERS, False),
        "fossil_boiler":                (hs in FOSSIL_BOILERS, False),
        # Heat pump replacement: fossil boilers and direct electric (resistance) heating
        "heat_pump_candidate":          (hs in FOSSIL_BOILERS
                                         or hs == HeatingSystem.ELECTRIC_RESISTANCE, False),
        "heat_generator":               (True, False),
        "fossil_heat":                  (carrier in FOSSIL_HEAT_CARRIERS, False),
        "non_electric_heat":            (carrier != "electricity", False),
        "not_facade_insulated":         (not b.facade_insulated, b.facade_insulated),
        "not_triple_glazed":            (b.window_type != "triple", b.window_type == "triple"),
        "not_roof_insulated":           (not b.roof_insulated, b.roof_insulated),
        "has_unheated_basement":        (b.has_unheated_basement, False),
        "has_mechanical_cooling":       (b.has_mechanical_cooling, False),
        "not_led":                      (not b.lighting_led, b.lighting_led),
        "not_heat_recovery":            (not b.ventilation_heat_recovery, b.ventilation_heat_recovery),
        "has_mechanical_ventilation":   (b.has_mechanical_ventilation, False),
        "automation_below_b":           (b.automation_class in (AutomationClass.C, AutomationClass.D),
                                         b.automation_class in (AutomationClass.A, AutomationClass.B)),
        "automation_below_a":           (b.automation_class != AutomationClass.A,
                                         b.automation_class == AutomationClass.A),
        "old_cooling":                  (b.cooling_system_age_years >= 15, False),
        "renewables":                   (include_renewables, False),
        "no_pv":                        (not b.has_pv, b.has_pv),
        "tall_building":                (b.num_floors >= 5, False),
        "no_solar_thermal":             (not b.has_solar_thermal, b.has_solar_thermal),
        "on_district_heating":          (hs == HeatingSystem.DISTRICT_HEATING, False),
    }


def _converts_to_electricity(ecm: GermanECM) -> bool:
    return any(e["type"] == "convert" and e["to"] == "electricity" for e in ecm.effects)


@dataclass
class Selection:
    selected: dict[str, GermanECM]
    in_place: set[str]
    notes: list[str] = field(default_factory=list)
    heat_generator: str | None = None
    low_temp_achievable: bool = True


def applicable_ecms(
    b: GermanBuilding,
    db: list[GermanECM],
    include_renewables: bool = True,
    include_electrification: bool = True,
) -> tuple[dict[str, GermanECM], set[str]]:
    preds = _predicates(b, include_renewables)
    pool: dict[str, GermanECM] = {}
    in_place: set[str] = set()
    for ecm in db:
        if b.building_type not in ecm.applicable_building_types:
            continue
        checks = [preds[p] for p in ecm.applicability]
        if any(done for _, done in checks):
            in_place.add(ecm.ecm_id)
            continue
        if not all(ok for ok, _ in checks):
            continue
        if not include_electrification and _converts_to_electricity(ecm):
            continue
        pool[ecm.ecm_id] = ecm
    if b.has_pv:
        in_place.add(_id("R01"))
    return pool, in_place


# ---------------------------------------------------------------------------
# 2–4. Heat generator, packages, prerequisites
# ---------------------------------------------------------------------------

def low_temp_achievable(b: GermanBuilding, selected: set[str]) -> bool:
    """Can the building run at ≤55 °C flow after the planned measures?"""
    envelope = [e for e in ENVELOPE_FOR_FLOW_TEMP if e in selected]
    if not b.is_hydronic:          # a new distribution system is designed for low temperatures
        return True
    if b.flow_temp_c <= 55:
        return True
    if b.flow_temp_c <= 70 and (envelope or _id("H04") in selected):
        return True
    return len(envelope) >= 2


def _choose_heat_generator(
    b: GermanBuilding, pool: dict[str, GermanECM], include_electrification: bool,
) -> tuple[str | None, list[str]]:
    avail = {g for g in HEAT_GENERATORS if g in pool}
    if not avail:
        return None, []
    if not b.is_germany:
        return _choose_heat_generator_screening(b, avail, pool, include_electrification)
    from src.de.waermeplan import check_waermeplan
    pathway = b.waermeplan_pathway
    # Only a verified WPG §26 decision makes the pathway a designation; anything else the user
    # picked is modelled as a labelled scenario assumption (a postcode match is not evidence).
    verified = (pathway != WaermeplanPathway.UNKNOWN and
                check_waermeplan(b.plz, b.municipality_population_class).designated_pathway == pathway)
    basis = ("Verified WPG §26 designation" if verified
             else "Scenario assumption (unverified designation)")
    lt_ok = low_temp_achievable(b, set(pool))
    notes: list[str] = []
    h05, h06, h07, h08 = (_id(x) for x in ("H05", "H06", "H07", "H08"))

    def heat_pump_choice() -> str | None:
        if h06 in avail and lt_ok:
            return h06
        if h07 in avail:
            if h06 in avail:
                notes.append(
                    f"Flow temperature {b.flow_temp_c} °C cannot reach ≤55 °C with the planned "
                    "envelope measures, so the hybrid heat pump (H07) is recommended instead of "
                    "a full heat pump (H06)."
                )
            return h07
        return h06 if h06 in avail else None

    if pathway == WaermeplanPathway.DISTRICT_HEATING:
        choice = h08 if h08 in avail else None
        notes.append(f"{basis}: district heating area → H08 district heating connection, not "
                     "a heat pump."
                     + ("" if b.dh_connection_evidence or b.heating_system.name == "DISTRICT_HEATING"
                        else " Network connection at the site is not confirmed by the operator."))
    elif pathway == WaermeplanPathway.HYDROGEN:
        choice = h05 if h05 in avail else None
        notes.append(f"{basis}: hydrogen network area → H₂-ready condensing "
                     "boiler (H05) as a bridge; GModG §43 green-fuel shares apply "
                     "(10% from 2029 rising to 60% from 2040).")
    else:
        choice = heat_pump_choice() if include_electrification else None
        if choice is None and b.district_heating_available and h08 in avail:
            choice = h08
            if not b.dh_connection_evidence:
                notes.append("H08 district heating assumes a network connection that the operator "
                             "has not confirmed — scenario assumption.")
        if choice is None and h05 in avail:
            choice = h05
            notes.append("No heat pump or district heating option selected → H05 condensing "
                         "boiler as a bridge only — GModG §43 green-fuel shares apply "
                         "(10% from 2029 rising to 60% from 2040).")
        if pathway == WaermeplanPathway.HEAT_PUMP and not verified:
            notes.append(f"{basis}: decentral / heat pump area — the heating choice does not rest "
                         "on a verified designation.")
        if pathway == WaermeplanPathway.UNKNOWN and choice in (h06, h07):
            notes.append("No verified Wärmeplan designation for the site — verify the heat plan "
                         "and any WPG §26 designation before committing to the heat pump "
                         "(spec §5.4).")
    return choice, notes


def _choose_heat_generator_screening(b, avail, pool, include_electrification):
    """Outside Germany: engineering choice only. No heat-planning designation, no
    national heating law — local rules are not assessed."""
    notes: list[str] = []
    h05, h06, h07, h08 = (_id(x) for x in ("H05", "H06", "H07", "H08"))
    lt_ok = low_temp_achievable(b, set(pool))
    choice = None
    if include_electrification:
        if h06 in avail and lt_ok:
            choice = h06
        elif h07 in avail:
            choice = h07
        elif h06 in avail:
            choice = h06
    if choice is None and b.district_heating_available and h08 in avail:
        choice = h08
        notes.append("H08 district heating: connection "
                     + ("confirmed by the operator (site input)." if b.dh_connection_evidence
                        else "assumed available — scenario assumption, not confirmed."))
    if choice is None and h05 in avail:
        choice = h05
        notes.append("H05 condensing boiler as a bridge only. Local rules on new fossil "
                     "boilers are not assessed.")
    notes.append("Heating choice is an engineering screening: local heat planning and heating "
                 "rules are not assessed for this country.")
    return choice, notes


def select_measures(
    b: GermanBuilding,
    db: list[GermanECM],
    include_renewables: bool = True,
    include_electrification: bool = True,
) -> Selection:
    pool, in_place = applicable_ecms(b, db, include_renewables, include_electrification)
    gen, notes = _choose_heat_generator(b, pool, include_electrification)
    selected = {k: v for k, v in pool.items() if k not in HEAT_GENERATORS or k == gen}

    # Packages: K01 delivers E05 + V02
    for ecm in list(selected.values()):
        for inc in ecm.includes:
            if inc in selected:
                del selected[inc]
                notes.append(f"{inc[7:]} is delivered within the {ecm.ecm_id[7:]} package.")

    # Exclusions: K02 when H06 (reversible) provides cooling; W01 when H06/H08 covers DHW
    for ecm in list(selected.values()):
        hit = [x for x in ecm.excluded_by if x in selected]
        if hit:
            del selected[ecm.ecm_id]
            notes.append(f"{ecm.ecm_id[7:]} dropped — covered by {', '.join(h[7:] for h in hit)}.")

    # Prerequisites and companions (iterate to a fixed point)
    db_by_id = {e.ecm_id: e for e in db}
    changed = True
    while changed:
        changed = False
        for ecm in list(selected.values()):
            if ecm.ecm_id not in selected:
                continue
            for req, kind in [(p, "prerequisite") for p in ecm.prerequisites] + \
                             [(c, "companion") for c in ecm.companions]:
                if req in selected or req in in_place:
                    continue
                if not b.is_hydronic and "hydronic" in getattr(db_by_id.get(req), "applicability", []):
                    note = (f"{req[7:]} does not apply to {ecm.ecm_id[7:]}: the site has no "
                            "water-based heat distribution (electric resistance heating). The cost "
                            "of a new distribution system is not included.")
                    if note not in notes:
                        notes.append(note)
                    continue
                if req in pool:
                    selected[req] = pool[req]
                    notes.append(f"{req[7:]} added as mandatory {kind} of {ecm.ecm_id[7:]}.")
                else:
                    del selected[ecm.ecm_id]
                    name = db_by_id[req].name if req in db_by_id else req
                    notes.append(f"{ecm.ecm_id[7:]} removed — its {kind} {req[7:]} ({name}) "
                                 "is not applicable.")
                changed = True
                break

    lt_ok = low_temp_achievable(b, set(selected))
    return Selection(selected=selected, in_place=in_place, notes=notes,
                     heat_generator=gen if gen in selected else None,
                     low_temp_achievable=lt_ok)


# ---------------------------------------------------------------------------
# 5. Scheduling
# ---------------------------------------------------------------------------

# Planning window is shared with the US locale (src/planning.py)
from src.planning import (  # noqa: E402,F401  (re-exported)
    PLANNING_NEXT_YEAR_FROM_MONTH, phase_windows, planning_note, planning_start_year,
)


def schedule(
    selected: dict[str, GermanECM], base_year: int, target_year: int,
    deadlines: dict[str, int] | None = None, start_year: int | None = None,
) -> tuple[dict[str, int], dict[str, int], list[str]]:
    """Return (implementation year, phase, notes) per ECM id.

    deadlines: legal latest year for a measure (e.g. GModG §60b heating
    inspection). A deadline overrides soft orderings (ordered_after) but never a hard
    prerequisite.
    """
    deadlines = deadlines or {}
    windows = phase_windows(base_year, target_year, start_year)
    first = windows[1][0]
    year = {i: windows[e.phase][0] for i, e in selected.items()}
    for i, d in deadlines.items():
        if i in year:
            year[i] = min(year[i], max(d, first))
    notes: list[str] = []
    deferred: set[tuple[str, str]] = set()

    for _ in range(len(selected) + 2):
        changed = False
        for i, e in selected.items():
            limit = deadlines.get(i)
            for before in e.prerequisites + e.ordered_after:
                if before not in year or year[i] >= year[before] + 1:
                    continue
                soft = before not in e.prerequisites
                if soft and limit is not None and year[before] + 1 > max(limit, first):
                    deferred.add((i, before))
                    continue
                year[i] = year[before] + 1
                changed = True
            for c in e.companions:
                if c in year and year[i] != year[c]:
                    year[i] = year[c] = max(year[i], year[c])
                    changed = True
        if not changed:
            break

    for i in sorted({i for i, _ in deferred}):
        later = sorted(bf[7:] for j, bf in deferred if j == i and year[bf] >= year[i])
        if later:
            notes.append(f"{i[7:]} brought forward to {year[i]} to meet its legal deadline; "
                         f"{', '.join(later)} follow afterwards, so size {i[7:]} on "
                         "the current load and verify the flow temperature.")

    phase = {}
    for i, y in year.items():
        if y > target_year:
            notes.append(f"{i[7:]} would fall after the target year once sequenced; scheduled "
                         f"in {target_year}.")
            year[i] = y = target_year
        phase[i] = next(p for p, (_, end) in sorted(windows.items()) if y <= end)
    return year, phase, notes


# ---------------------------------------------------------------------------
# 6. Energy accounting + sizing
# ---------------------------------------------------------------------------

@dataclass
class EnergyResult:
    delta_kwh: dict[str, float]          # carrier → saved kWh/yr (negative = added)
    quantity: float
    unit: str
    installed_cost: float
    pv_export_kwh: float = 0.0
    feed_in_eur: float = 0.0


@dataclass
class BuildingState:
    end_use: dict[str, dict[str, float]]
    pv_kwp: float = 0.0
    pv_gen_kwh: float = 0.0
    pv_self_kwh: float = 0.0     # all on-site PV self-use (existing + new), for the caps
    pv_credit_kwh: float = 0.0   # self-use credited by roadmap measures (new PV + battery)
    applied_pct: dict[str, float] = field(default_factory=dict)
    # True while space heating / DHW electricity is direct resistance heat (efficiency 1.0)
    resistive_heat: bool = False
    # overlap group → remaining-heating factor its members have left (1.0 = untouched)
    group_factor: dict[str, float] = field(default_factory=dict)

    def load_electricity(self) -> float:
        return sum(v.get("electricity", 0.0) for v in self.end_use.values())

    def grid_electricity(self) -> float:
        return self.load_electricity() - self.pv_self_kwh

    def self_use_headroom(self, cap: float) -> float:
        """kWh of additional PV self-use allowed under a self-sufficiency cap."""
        return max(self.load_electricity() * cap - self.pv_self_kwh, 0.0)


def _geometry(b: GermanBuilding) -> dict[str, float]:
    footprint = b.footprint_m2
    perimeter = 4.0 * math.sqrt(footprint)
    wall = perimeter * STOREY_HEIGHT_M * b.num_floors
    window = wall * WINDOW_TO_WALL_RATIO
    return {"footprint": footprint, "wall": wall, "window": window,
            "facade": wall - window, "south_facade": wall / 4.0}


def _heat_load_kw(state: BuildingState, end_uses=("heating", "dhw"), carriers=None) -> float:
    heat = 0.0
    for u in end_uses:
        for c, kwh in state.end_use[u].items():
            if carriers is None or c in carriers:
                heat += kwh * (1.0 if c == "electricity" else BOILER_EFFICIENCY)
    return heat / HEATING_FULL_LOAD_HOURS


def _group_capped(state: BuildingState, group: str, pct: float) -> float:
    """Limit a member's cut so the group's combined cut stays within its cap."""
    return group_capped_pct(state.group_factor, group, pct, OVERLAP_CAPS[group])


def _heating_headroom(state: BuildingState, b: GermanBuilding, lt_ok: bool) -> float:
    """Largest fractional cut of space heating that keeps useful heat ≥ the floor."""
    scop = HEAT_PUMP_SCOP_LOW_TEMP if lt_ok else HEAT_PUMP_SCOP_HIGH_TEMP
    eff = {"electricity": 1.0 if state.resistive_heat else scop,
           "district_heating": DISTRICT_HEATING_SUBSTATION_EFFICIENCY}
    useful = sum(k * eff.get(c, BOILER_EFFICIENCY) for c, k in state.end_use["heating"].items())
    floor = MIN_SPACE_HEAT_KWH_M2 * b.area_m2
    return max(0.0, 1.0 - floor / useful) if useful > floor else 0.0


def _quantity(ecm: GermanECM, b: GermanBuilding, state: BuildingState, ctx: dict) -> float:
    s, g, area = ecm.sizing, _geometry(b), b.area_m2
    unit = s["unit"]
    if unit == "m2_floor":
        return area
    if unit == "m2_facade":
        return g["facade"]
    if unit == "m2_window":
        return g["window"]
    if unit == "m2_window_sw":
        return g["window"] * 0.5
    if unit in ("m2_roof", "m2_basement"):
        return g["footprint"]
    if unit == "m_pipe":
        return area * s["m_per_m2"]
    if unit in ("pump", "radiator", "sensor", "strip", "fixture_ext", "dhw_unit"):
        if unit == "dhw_unit":
            return max(1, math.ceil(ctx.get("heat_kwh", 0.0) / s["kwh_heat_per_unit"]))
        return max(s.get("min_units", 1), math.ceil(area / s["m2_per_unit"]))
    if unit == "lump":
        return max(1.0, area / s["m2_per_unit"])
    if unit in ("kw_heat", "kw_cool", "kwp", "kwh_storage",
                "m2_collector_dhw", "m2_collector_heating"):
        return ctx.get("quantity", 0.0)
    raise ValueError(f"Unknown sizing unit {unit!r} for {ecm.ecm_id}")


def apply_measure(
    ecm: GermanECM, b: GermanBuilding, state: BuildingState, lt_ok: bool,
) -> EnergyResult:
    """Apply one measure to the running building state; return its savings and cost."""
    delta: dict[str, float] = {}
    ctx: dict = {}
    export = 0.0
    feed_in = 0.0

    # Capacity-based sizing uses the load remaining *before* this measure, so a
    # heat pump installed after envelope work is right-sized.
    unit = ecm.sizing["unit"]
    if unit == "kw_heat":
        conv = [e for e in ecm.effects if e["type"] == "convert"]
        uses = [e["end_use"] for e in conv] or ["heating", "dhw"]
        coverage = conv[0]["coverage"] if conv else 1.0
        carriers = set(FOSSIL_HEAT_CARRIERS) | ({"electricity"} if state.resistive_heat else set())
        ctx["quantity"] = _heat_load_kw(state, uses, carriers) * coverage
    elif unit == "kw_cool":
        ctx["quantity"] = (sum(state.end_use["cooling"].values()) * COOLING_EER
                           / COOLING_FULL_LOAD_HOURS)

    def take(use: str, carrier: str, kwh: float) -> None:
        state.end_use[use][carrier] = state.end_use[use].get(carrier, 0.0) - kwh
        delta[carrier] = delta.get(carrier, 0.0) + kwh

    def add(use: str, carrier: str, kwh: float) -> None:
        state.end_use[use][carrier] = state.end_use[use].get(carrier, 0.0) + kwh
        delta[carrier] = delta.get(carrier, 0.0) - kwh

    for eff in ecm.effects:
        t = eff["type"]
        if t == "reduce":
            pct = eff["pct"][1] / 100.0 * eff.get("share", 1.0)
            prev = eff.get("incremental_over")
            if prev and prev in state.applied_pct:
                pct = 1.0 - (1.0 - pct) / (1.0 - state.applied_pct[prev])
            state.applied_pct[ecm.ecm_id] = pct
            # "all" = every end use the measure's domain acts on (src/sequential.py)
            uses = ([u for u in end_uses_for_domain(ecm.domain) if u in state.end_use]
                    if eff["end_use"] == "all" else [eff["end_use"]])
            heat_before = sum(sum(state.end_use[u].values()) for u in uses)
            group = eff.get("overlap_group")
            for u in uses:
                use_pct = pct
                if u == "heating":
                    if group:
                        use_pct = _group_capped(state, group, use_pct)
                    use_pct = min(use_pct, _heating_headroom(state, b, lt_ok))
                for c, kwh in list(state.end_use[u].items()):
                    if kwh > 0:
                        take(u, c, kwh * use_pct)
            if ecm.sizing["unit"] == "m2_collector_dhw":
                ctx["quantity"] = heat_before * pct * BOILER_EFFICIENCY / solar_thermal_yield(b, True)
            elif ecm.sizing["unit"] == "m2_collector_heating":
                ctx["quantity"] = heat_before * pct * BOILER_EFFICIENCY / solar_thermal_yield(b, False)

        elif t == "convert":
            use, coverage = eff["end_use"], eff["coverage"]
            resistive = state.resistive_heat and eff["to"] == "electricity"
            for c, kwh in list(state.end_use[use].items()):
                if kwh <= 0 or not (c in FOSSIL_HEAT_CARRIERS or (resistive and c == "electricity")):
                    continue
                fuel = kwh * coverage
                heat = fuel * (1.0 if c == "electricity" else BOILER_EFFICIENCY)
                ctx["heat_kwh"] = ctx.get("heat_kwh", 0.0) + heat
                take(use, c, fuel)
                if eff["to"] == "electricity":
                    scop = (eff.get("scop") if b.is_germany else None) or heat_pump_scop(b, lt_ok)
                    add(use, "electricity", heat / scop)
                else:
                    add(use, "district_heating", heat / DISTRICT_HEATING_SUBSTATION_EFFICIENCY)

        elif t == "add_elec_kwh_m2":
            add("ventilation", "electricity", eff["value"] * b.area_m2)

        elif t == "pv":
            g = _geometry(b)
            if eff["mount"] == "roof":
                kwp = g["footprint"] * PV_KWP_PER_M2_ROOF
                gen = kwp * pv_yield(b)
            else:
                kwp = g["south_facade"] * 0.40 * 0.15
                gen = kwp * (BIPV_YIELD_KWH_PER_KWP if b.is_germany else pv_yield(b) * BIPV_TO_ROOF_YIELD)
            self_use = min(gen * PV_SELF_CONSUMPTION, state.self_use_headroom(PV_MAX_SELF_SUFFICIENCY))
            state.pv_kwp += kwp
            state.pv_gen_kwh += gen
            state.pv_self_kwh += self_use
            state.pv_credit_kwh += self_use
            delta["electricity"] = delta.get("electricity", 0.0) + self_use
            export = gen - self_use
            feed_in = export_tariff(b)
            ctx["quantity"] = kwp

        elif t == "battery":
            if state.pv_kwp <= 0 and b.has_pv:   # existing PV, size from roof
                state.pv_kwp = _geometry(b)["footprint"] * PV_KWP_PER_M2_ROOF
                state.pv_gen_kwh = state.pv_kwp * pv_yield(b)
                state.pv_self_kwh = state.pv_gen_kwh * PV_SELF_CONSUMPTION
            extra = state.pv_gen_kwh * (PV_SELF_CONSUMPTION_WITH_BATTERY - PV_SELF_CONSUMPTION)
            extra = min(extra, state.self_use_headroom(PV_MAX_SELF_SUFFICIENCY_WITH_BATTERY))
            state.pv_self_kwh += extra
            state.pv_credit_kwh += extra
            delta["electricity"] = delta.get("electricity", 0.0) + extra
            export = -extra                       # shifted from export to self-use
            feed_in = export_tariff(b)
            ctx["quantity"] = state.pv_kwp * BATTERY_KWH_PER_KWP

    if state.resistive_heat and _converts_to_electricity(ecm):
        state.resistive_heat = False       # heating electricity now runs a heat pump
    qty = _quantity(ecm, b, state, ctx)
    if not b.is_germany:
        cost = site_installed_cost(ecm, b)
    else:
        cost = qty * ecm.sizing["cost_per_unit"]
        cost = max(cost, ecm.sizing.get("min_cost", 0.0))
        if "max_cost" in ecm.sizing:
            cost = min(cost, ecm.sizing["max_cost"])
    return EnergyResult(delta_kwh=delta, quantity=qty, unit=ecm.sizing["unit"],
                        installed_cost=cost, pv_export_kwh=export, feed_in_eur=feed_in)


def scope_split_tons(delta_kwh: dict[str, float], b: GermanBuilding) -> tuple[float, float]:
    """(Scope 1, Scope 2) tCO₂e saved by a carrier delta."""
    from src.de.normalization import emission_factor
    s1 = s2 = 0.0
    for c, kwh in delta_kwh.items():
        t = kwh * emission_factor(c, b) / 1000.0
        if c in SCOPE1_CARRIERS:
            s1 += t
        else:
            s2 += t
    return s1, s2


def existing_pv_self_use_kwh(b: GermanBuilding) -> float:
    """Estimated self-use of a building's existing PV (already netted out of its
    metered electricity). Roof-sized like R01; capped by the self-sufficiency limit."""
    if not b.has_pv or math.isnan(pv_yield(b)):
        return 0.0
    gen = _geometry(b)["footprint"] * PV_KWP_PER_M2_ROOF * pv_yield(b)
    return min(gen * PV_SELF_CONSUMPTION, b.electricity_kwh * PV_MAX_SELF_SUFFICIENCY)


def initial_state(end_use_kwh: dict[str, dict[str, float]],
                  b: GermanBuilding | None = None) -> BuildingState:
    return BuildingState(end_use=copy.deepcopy(end_use_kwh),
                         resistive_heat=b is not None
                         and b.heating_system == HeatingSystem.ELECTRIC_RESISTANCE)


# ---------------------------------------------------------------------------
# Cost provenance (shown in the workbook's "Cost Reference" column)
# ---------------------------------------------------------------------------

_UNIT_TEXT = {
    "m2_floor": ("m²", "m² floor area"),
    "m2_facade": ("m² façade", "m² opaque façade (geometry estimate)"),
    "m2_window": ("m² window", "m² window area (25% window-to-wall estimate)"),
    "m2_window_sw": ("m² window", "m² south/west window area (estimate)"),
    "m2_roof": ("m² roof", "m² roof (building footprint)"),
    "m2_basement": ("m²", "m² basement ceiling (building footprint)"),
    "m_pipe": ("m pipe", "m uninsulated pipe (0.12 m per m² estimate)"),
    "pump": ("pump", "pumps (1 per 1,000 m²)"),
    "radiator": ("radiator", "radiators (1 per 17 m²)"),
    "sensor": ("sensor", "sensors"),
    "strip": ("strip", "power strips (1 per 10 m²)"),
    "fixture_ext": ("fixture", "exterior fixtures"),
    "lump": ("installation", "(scale factor for floor area)"),
    "kw_heat": ("kW", "kW heat load remaining at installation"),
    "kw_cool": ("kW cooling", "kW cooling capacity"),
    "kwp": ("kWp", "kWp (sized on roof/façade area)"),
    "kwh_storage": ("kWh", "kWh storage (1 kWh per kWp)"),
    "m2_collector_dhw": ("m² collector", "m² collector (sized on DHW yield)"),
    "m2_collector_heating": ("m² collector", "m² collector (sized on heating yield)"),
    "dhw_unit": ("unit", "DHW heat pump units"),
}


def cost_reference(ecm: GermanECM, quantity: float, installed_cost: float,
                   b: GermanBuilding | None = None) -> str:
    """Plain statement of where an installed-cost estimate comes from."""
    if b is not None and not b.is_germany:
        s = b.local_inputs.installed_costs.get(ecm.ecm_id[7:])
        if not s:
            return "Installed cost missing (site input required)"
        fx = f"; {b.local_inputs.fx_note}" if b.local_inputs.fx_note else ""
        return f"Site-supplied installed cost — source: {s.source}{fx}"
    unit = ecm.sizing["unit"]
    short, long_ = _UNIT_TEXT.get(unit, (unit, unit))
    rate = ecm.sizing["cost_per_unit"]
    spec_given = not any("no cost" in a.lower() for a in ecm.assumptions)
    # Spec ranges are either unit rates or totals per installation (e.g. heat pumps)
    per = "per installation" if unit == "lump" or ecm.cost_low_eur > 5 * rate else f"per {short}"
    basis = (f"Veridis German Locale Spec v1.0: €{ecm.cost_low_eur:,.0f}–{ecm.cost_high_eur:,.0f} "
             f"{per}" if spec_given else "Veridis assumption (spec gives no cost)")
    rate_txt = f"€{rate:,.2f}".replace(".00", "") + ("/kW" if unit in ("kw_heat", "kw_cool") else "")
    calc = f"{rate_txt} × {quantity:,.1f} {long_}"
    floor = ecm.sizing.get("min_cost")
    if floor and installed_cost <= floor + 0.5:
        calc += f"; minimum €{floor:,.0f} applied"
    return f"{basis} → {calc}. Estimate — confirm with contractor quote."
