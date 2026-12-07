"""
Generate data/ecm_database_de.json — German ECM catalog (Veridis German
Locale Spec v1.0, §3). German measures only; no US ECMs are translated.

Run:  python data/generate_ecm_db_de.py

Values from the spec are used as given (savings ranges, € costs, paybacks,
BEG rates, phases, notes). Where the spec is silent, the value is an
assumption and is listed in the record's "assumptions" field.

Overlap: heating controls/optimisation measures carry overlap_group
"heating_controls"; their combined cut of space heating is capped (see
src/de/constants.py OVERLAP_CAPS) because they address the same losses.

Effect model (interpreted by src/de/engine.py)
  reduce         cut the remaining energy of an end use (all carriers) by pct
  convert        move an end use from a fossil carrier to electricity (heat
                 pump, with SCOP) or district heating
  add_elec_kwh_m2  extra electricity per m² (e.g. ventilation fans)
  pv / battery   on-site generation and storage
End uses: heating, dhw, cooling, lighting, plug_loads, ventilation, other, all
"""

import json
from pathlib import Path

OUT = Path(__file__).parent / "ecm_database_de.json"

ALL_TYPES = [
    "Office", "Retail", "Healthcare", "Education", "Industrial", "Data center",
    "Warehouse", "Transit", "Hospitality", "Multifamily", "Government",
    "Laboratory", "Grocery", "Restaurant", "Worship", "Mixed use",
]

DOMAINS = [
    "Heizung (Heating)", "Gebäudehülle (Envelope)", "Beleuchtung (Lighting)",
    "Lüftung (Ventilation)", "Trinkwarmwasser (DHW)", "Gebäudeautomation (Building Automation)",
    "Kühlung (Cooling)", "Erneuerbare Energien (Renewables)", "Stromverbraucher (Plug Loads)",
    "Fernwärme (District Heating)",
]


def r(lo, hi):
    """Spec range → [low, mid, high]."""
    return [lo, round((lo + hi) / 2, 2), hi]


def ecm(ecm_id, name, name_de, domain, description, *, scope, phase, effects, sizing,
        cost_low, cost_high, life, cost_tier, payback="", beg=0.0, beg_category=None,
        isfp=False, geg="", notes="", applicability=None, prerequisites=None,
        ordered_after=None, companions=None, includes=None, excluded_by=None,
        beg_bonuses=None, beg_rate_with_heat_pump=None, beg_funded_share=1.0,
        maintenance=0.005, phase_note="", sequence=50, assumptions=None):
    return {
        "ecm_id": f"ECM-DE-{ecm_id}",
        "name": name,
        "name_de": name_de,
        "description": description,
        "domain": domain,
        "sub_domain": name_de,
        "applicable_building_types": ALL_TYPES,
        "scope_impact": scope,
        "phase": phase,
        "phase_note": phase_note,
        "effects": effects,
        "sizing": sizing,
        "cost_low_eur": cost_low,
        "cost_high_eur": cost_high,
        "cost_tier": cost_tier,
        "payback_spec": payback,
        "useful_life_years": life,
        "annual_maintenance_pct": maintenance,
        "beg_funding_rate": beg,
        "beg_category": beg_category or ("BEG EM" if beg > 0 else "none"),
        "beg_bonuses": beg_bonuses or [],
        "beg_rate_with_heat_pump": beg_rate_with_heat_pump,
        "beg_funded_share": beg_funded_share,
        "geg_reference": geg,
        "isfp_bonus": isfp,
        "applicability": applicability or [],
        "prerequisites": [f"ECM-DE-{p}" for p in (prerequisites or [])],
        "ordered_after": [f"ECM-DE-{p}" for p in (ordered_after or [])],
        "companions": [f"ECM-DE-{p}" for p in (companions or [])],
        "includes": [f"ECM-DE-{p}" for p in (includes or [])],
        "excluded_by": [f"ECM-DE-{p}" for p in (excluded_by or [])],
        "sequence_priority": sequence,
        "notes": notes,
        "assumptions": assumptions or [],
        "data_source": "Veridis German Locale Spec v1.0 §3",
        "confidence_level": "medium",
        "last_updated": "2026-10-08",
    }


def reduce(end_use, pct, share=1.0, group=None):
    eff = {"type": "reduce", "end_use": end_use, "pct": pct, "share": share}
    if group:
        eff["overlap_group"] = group   # combined cut on space heating is capped
    return eff


CTRL = "heating_controls"


H, E, L, V, W, A, K, R, S, F = DOMAINS[0], DOMAINS[1], DOMAINS[2], DOMAINS[3], DOMAINS[4], \
    DOMAINS[5], DOMAINS[6], DOMAINS[7], DOMAINS[8], DOMAINS[9]

MEASURES = [
    # ------------------------------------------------------------------ Heizung
    ecm("H01", "Heating pump replacement", "Heizungspumpen-Austausch", H,
        "Replace unregulated constant-speed circulation pumps with high-efficiency "
        "variable-speed pumps (ErP class A).",
        scope="Scope 2", phase=1, sequence=10,
        effects=[reduce("other", r(50, 80))],
        sizing={"unit": "pump", "cost_per_unit": 1400, "m2_per_unit": 1000},
        cost_low=800, cost_high=2000, life=15, cost_tier="Low", payback="2–4 years",
        beg=15, isfp=True, geg="§64 (Umwälzpumpen)",
        applicability=["hydronic"],
        notes="Mandatory under GEG when replacing boiler. Often the single best quick-win "
              "in German buildings.",
        assumptions=["Spec: 70–90% of pump electricity ≈ 2–4% of total energy; modelled as "
                     "50–80% of the 'other' electricity end use, which lands in that range.",
                     "One pump per 1,000 m² (min. 1).",
                     "iSFP bonus treated as applicable (BEG Heizungsoptimierung)."]),
    ecm("H02", "Hydraulic balancing", "Hydraulischer Abgleich", H,
        "Optimize flow rates through all radiators/circuits, incl. thermostatic radiator "
        "valves and flow rate adjustment (VdZ 'Verfahren B').",
        scope="Scope 1", phase=1, sequence=12,
        effects=[reduce("heating", r(5, 15), group=CTRL)],
        sizing={"unit": "m2_floor", "cost_per_unit": 5.5},
        cost_low=3, cost_high=8, life=20, cost_tier="Low", payback="3–6 years",
        beg=15, beg_rate_with_heat_pump=20, isfp=True, geg="§60c (hydraulischer Abgleich)",
        applicability=["hydronic", "not_hydraulic_balancing_done"],
        notes="MANDATORY prerequisite for KfW/BAFA heat pump funding. Standard: VdZ "
              "'Verfahren B'. Prerequisite for H06.",
        assumptions=["iSFP bonus treated as applicable (BEG Heizungsoptimierung)."]),
    ecm("H03", "Pipe insulation", "Heizungsrohrdämmung", H,
        "Insulate uninsulated heating pipes in unheated spaces. Thickness per GEG Anlage 8.",
        scope="Scope 1", phase=1, sequence=14,
        effects=[reduce("heating", r(5, 10))],
        sizing={"unit": "m_pipe", "cost_per_unit": 22.5, "m_per_m2": 0.12},
        cost_low=15, cost_high=30, life=30, cost_tier="Low", payback="1–3 years",
        beg=15, isfp=True, geg="§69, Anlage 8",
        applicability=["hydronic"],
        assumptions=["0.12 m of uninsulated pipe per m² floor area.",
                     "iSFP bonus treated as applicable (BEG Heizungsoptimierung)."]),
    ecm("H04", "Boiler optimization", "Heizkesseloptimierung", H,
        "Combustion tuning, flue gas analysis, flow temperature reduction "
        "(Vorlauftemperaturabsenkung), night setback, summer shutdown.",
        scope="Scope 1", phase=1, sequence=11,
        effects=[reduce("heating", r(5, 15), group=CTRL)],
        sizing={"unit": "lump", "cost_per_unit": 1250, "m2_per_unit": 5000},
        cost_low=500, cost_high=2000, life=10, cost_tier="Low", payback="0.5–2 years",
        geg="§60b (Heizungsprüfung und -optimierung)",
        applicability=["boiler"],
        notes="Reducing Vorlauftemperatur from 70°C to 55°C saves 10–15% AND prepares the "
              "system for future heat pump operation.",
        assumptions=["Useful life 10 years (re-tuning interval).",
                     "Cost scales per 5,000 m² for larger buildings."]),
    ecm("H05", "Condensing boiler upgrade (H₂-ready)", "Brennwerttechnik", H,
        "Replace old boiler with an H₂-ready condensing boiler (Brennwertkessel).",
        scope="Scope 1", phase=2, sequence=40,
        effects=[reduce("heating", r(10, 20)), reduce("dhw", r(10, 20))],
        sizing={"unit": "kw_heat", "cost_per_unit": 150, "min_cost": 8000},
        cost_low=8000, cost_high=25000, life=20, cost_tier="Medium", payback="5–8 years",
        beg=0, geg="GModG §43 (green-fuel shares)",
        applicability=["non_condensing_boiler", "heat_generator"],
        phase_note="Bridge only — NOT a long-term solution.",
        notes="Fossil systems no longer receive BEG since 2024. A new gas boiler installed after "
              "29 Jul 2026 must draw green fuel: 10% from 2029, 15% 2030, 30% 2035, 60% 2040 "
              "(GModG §43). Recommended only in a hydrogen network area or when no heat pump / "
              "district heating conversion is selected.",
        assumptions=["€150/kW heating capacity, min. €8,000 (spec range €8,000–25,000 for "
                     "typical sizes)."]),
    ecm("H06", "Heat pump conversion", "Wärmepumpe", H,
        "Replace gas/oil boiler with an air-source (Luft-Wasser) or ground-source "
        "(Sole-Wasser) heat pump covering space heating and DHW.",
        scope="1→2", phase=3, sequence=60,
        effects=[{"type": "convert", "end_use": "heating", "to": "electricity", "coverage": 1.0},
                 {"type": "convert", "end_use": "dhw", "to": "electricity", "coverage": 1.0}],
        sizing={"unit": "kw_heat", "cost_per_unit": 300, "min_cost": 15000},
        cost_low=15000, cost_high=50000, life=20, cost_tier="High",
        payback="8–15 yr before subsidy, 5–10 yr after", maintenance=0.015,
        beg=30, beg_bonuses=["efficiency", "speed", "income"], geg="GModG §42(2) (no green-fuel quota)",
        applicability=["heat_pump_candidate", "heat_generator"],
        prerequisites=["H02"], ordered_after=["E01", "E02", "E03", "E04"],
        notes="THE central Scope 1 measure; carries no green-fuel quota (GModG §42). Needs ≤55°C "
              "Vorlauftemperatur — if not achievable, do envelope measures first (otherwise "
              "the agent recommends H07 hybrid). Sized on the heat load remaining after "
              "envelope measures.",
        assumptions=["Energy modelled physically: SCOP 3.0 at ≤55°C flow (2.5 above), boiler "
                     "efficiency 0.90. This gives ~70% final-energy savings vs the spec's "
                     "40–60% figure, which implies a SCOP of only ~1.6–2.2.",
                     "Commercial cost €300/kW (spec €200–400/kW), min. €15,000.",
                     "BEG: 30% base + 5% efficiency bonus; +20% speed and +30% income bonus "
                     "only for owner-occupied residential; capped at 70%.",
                     "Also offered for electric resistance heating (efficiency 1.0). That site has "
                     "no water-based distribution: the H02 prerequisite does not apply and the "
                     "cost of a new heat distribution system is NOT included."]),
    ecm("H07", "Hybrid heat pump", "Wärmepumpen-Hybridheizung", H,
        "Bivalent system: heat pump for base/mild load, gas boiler for peak cold.",
        scope="1→2", phase=2, sequence=58,
        effects=[{"type": "convert", "end_use": "heating", "to": "electricity", "coverage": 0.70}],
        sizing={"unit": "kw_heat", "cost_per_unit": 200, "min_cost": 12000},
        cost_low=12000, cost_high=25000, life=20, cost_tier="Medium", payback="6–10 years",
        maintenance=0.015, beg=30, beg_funded_share=0.70,
        beg_bonuses=["efficiency", "speed", "income"], geg="GModG §43(5) (hybrid)",
        applicability=["fossil_boiler", "heat_generator"],
        prerequisites=["H02"], ordered_after=["E01", "E02", "E03", "E04"],
        notes="Meets GModG §43 if the heat pump delivers ≥30% of the peak boiler's output at "
              "part-load point A (40% bivalent-alternative). Good for buildings that can't "
              "achieve low flow temperatures.",
        assumptions=["Heat pump covers 70% of space heating; DHW stays on the boiler.",
                     "'Lower rate than full heat pump' modelled as the heat pump rate on the "
                     "heat pump share of cost (70%).",
                     "H02 prerequisite applied as for H06 (BEG heat pump funding condition)."]),
    ecm("H08", "District heating connection", "Fernwärme-Anschluss", H,
        "Connect to the local district heating network (replaces boiler for heating + DHW).",
        scope="1→2", phase=2, sequence=59,
        effects=[{"type": "convert", "end_use": "heating", "to": "district_heating", "coverage": 1.0},
                 {"type": "convert", "end_use": "dhw", "to": "district_heating", "coverage": 1.0}],
        sizing={"unit": "kw_heat", "cost_per_unit": 150, "min_cost": 5000},
        cost_low=5000, cost_high=30000, life=30, cost_tier="Medium",
        beg=30, beg_bonuses=["speed", "income"], geg="GModG §42(2) (Hausübergabestation)",
        applicability=["fossil_boiler", "heat_generator"],
        ordered_after=["H02", "E01", "E02", "E03", "E04"],
        phase_note="Phase 2 or 3.",
        notes="MUST check Wärmeplan — a municipal connection mandate (Anschluss- und "
              "Benutzungszwang) may apply; a WPG designation alone creates none. DH "
              "emission factor varies hugely (0.05–0.25 kg CO₂/kWh): always use the local "
              "factor. Purchased heat is Scope 2 under the GHG Protocol, so this moves "
              "emissions from Scope 1 to Scope 2.",
        assumptions=["Spec labels this Scope 1; it eliminates on-site combustion (Scope 1) "
                     "but district heat is Scope 2, so it is tagged 1→2.",
                     "Connection cost €150/kW, min. €5,000."]),
    ecm("H09", "Individual room control", "Einzelraumregelung", H,
        "Thermostatic radiator valves on all radiators and/or smart room thermostats.",
        scope="Scope 1", phase=1, sequence=13,
        effects=[reduce("heating", r(10, 20), group=CTRL)],
        sizing={"unit": "radiator", "cost_per_unit": 55, "m2_per_unit": 17},
        cost_low=30, cost_high=80, life=15, cost_tier="Low", payback="2–5 years",
        geg="§63 (raumweise Regelung)", applicability=["hydronic"],
        notes="EU EED requires individual room control in new/renovated buildings.",
        assumptions=["One radiator per 17 m², TRV at €55 each."]),

    # ------------------------------------------------------------------ Gebäudehülle
    ecm("E01", "Facade insulation (WDVS)", "Fassadendämmung / WDVS", E,
        "External wall insulation composite system, 12–20 cm. Target U ≤ 0.24 W/(m²·K).",
        scope="Both", phase=2, sequence=30,
        effects=[reduce("heating", r(15, 30))],
        sizing={"unit": "m2_facade", "cost_per_unit": 150},
        cost_low=100, cost_high=200, life=40, cost_tier="High",
        payback="10–20 yr (pure savings); shorter with Sowieso-Kosten",
        beg=15, isfp=True, geg="§48, Anlage 7 (U ≤ 0.24)",
        applicability=["not_facade_insulated"],
        notes="GEG §48: when renovating >10% of a wall, the Anlage 7 minimum U-value applies. "
              "iSFP bonus +5% if part of a Sanierungsfahrplan.",
        assumptions=["Opaque facade area from floor area, storeys (3.5 m) and a 25% "
                     "window-to-wall ratio on a square footprint."]),
    ecm("E02", "Window replacement", "Fenstertausch", E,
        "Replace old windows with triple glazing. Target Uw ≤ 0.95 W/(m²·K).",
        scope="Both", phase=2, sequence=31,
        effects=[reduce("heating", r(10, 20))],
        sizing={"unit": "m2_window", "cost_per_unit": 600},
        cost_low=400, cost_high=800, life=30, cost_tier="High", payback="10–15 years",
        beg=15, isfp=True, geg="§48, Anlage 7 (Uw ≤ 1.3)",
        applicability=["not_triple_glazed"], ordered_after=["E01"],
        notes="Triple glazing is standard in new German construction. Coordinate with facade "
              "insulation for thermal bridge avoidance. Replacement windows must achieve "
              "Uw ≤ 1.3 (GEG §48)."),
    ecm("E03", "Roof insulation", "Dachdämmung", E,
        "Insulate roof or top floor ceiling. Target U ≤ 0.20 W/(m²·K).",
        scope="Both", phase=2, sequence=29,
        effects=[reduce("heating", r(10, 15))],
        sizing={"unit": "m2_roof", "cost_per_unit": 100},
        cost_low=50, cost_high=150, life=40, cost_tier="Medium", payback="7–12 years",
        beg=15, isfp=True, geg="§47 (oberste Geschossdecke), §48",
        applicability=["not_roof_insulated"],
        notes="Do before PV installation to avoid removing panels later."),
    ecm("E04", "Basement ceiling insulation", "Kellerdeckendämmung", E,
        "Insulate the underside of the ground floor slab above an unheated basement.",
        scope="Scope 1", phase=1, sequence=20,
        effects=[reduce("heating", r(5, 10))],
        sizing={"unit": "m2_basement", "cost_per_unit": 37.5},
        cost_low=25, cost_high=50, life=40, cost_tier="Low", payback="3–7 years",
        beg=15, isfp=True, geg="§48, Anlage 7",
        applicability=["has_unheated_basement"],
        phase_note="Quick win — cheap, non-disruptive.",
        notes="Often overlooked but very cost-effective. Work happens in the basement, no "
              "occupant disruption."),
    ecm("E05", "Solar shading", "Sonnenschutz", E,
        "External adjustable blinds, louvers or awnings on south/west facades.",
        scope="Scope 2", phase=2, sequence=33,
        effects=[reduce("cooling", r(20, 50))],
        sizing={"unit": "m2_window_sw", "cost_per_unit": 140},
        cost_low=80, cost_high=200, life=20, cost_tier="Medium",
        beg=15, isfp=True, geg="§14 (sommerlicher Wärmeschutz)",
        applicability=["has_mechanical_cooling"],
        notes="External shading is 3–5× more effective than internal blinds. May eliminate "
              "the need for mechanical cooling entirely.",
        assumptions=["Spec gives no % — modelled as 20–50% of cooling energy.",
                     "Applied only to buildings with mechanical cooling (no energy saving "
                     "otherwise).", "South/west windows = 50% of window area."]),
    ecm("E06", "Air tightness improvement", "Luftdichtheitssanierung", E,
        "Seal air leaks; verify with Blower Door test (DIN EN ISO 9972).",
        scope="Scope 1", phase=2, sequence=34,
        effects=[reduce("heating", r(5, 15))],
        sizing={"unit": "m2_floor", "cost_per_unit": 10},
        cost_low=5, cost_high=15, life=30, cost_tier="Low", payback="3–7 years",
        geg="§13 (Dichtheit)", companions=["V01"],
        phase_note="Phase 1 (targeted) or 2 (comprehensive); scheduled with V01.",
        notes="MUST pair with mechanical ventilation (V01) — a tight envelope without "
              "ventilation causes moisture and IAQ problems. Target n50 ≤ 1.5/h (mechanical "
              "ventilation) or ≤ 3.0 (natural)."),

    # ------------------------------------------------------------------ Beleuchtung
    ecm("L01", "Interior LED retrofit", "LED-Umrüstung Innen", L,
        "Replace fluorescent (T8/T5), CFL and halogen with LED.",
        scope="Scope 2", phase=1, sequence=15,
        effects=[reduce("lighting", r(40, 60))],
        sizing={"unit": "m2_floor", "cost_per_unit": 10},
        cost_low=5, cost_high=15, life=15, cost_tier="Low", payback="2–5 years",
        geg="— (DIN V 18599-4; DIN EN 12464-1)", applicability=["not_led"],
        notes="EU ban on fluorescent tubes since Aug 2023 (RoHS). Replacement lamps becoming "
              "scarce — LED retrofit urgent."),
    ecm("L02", "Exterior LED retrofit", "LED-Umrüstung Außen", L,
        "Replace outdoor lighting with LED.",
        scope="Scope 2", phase=1, sequence=16,
        effects=[reduce("lighting", r(50, 70), share=0.10)],
        sizing={"unit": "fixture_ext", "cost_per_unit": 350, "m2_per_unit": 250, "min_units": 2},
        cost_low=200, cost_high=500, life=15, cost_tier="Low", payback="2–4 years",
        geg="—",
        assumptions=["Exterior lighting = 10% of lighting energy; one fixture per 250 m² "
                     "floor area (min. 2)."]),
    ecm("L03", "Occupancy and daylight sensors", "Präsenzmelder und Tageslichtsteuerung", L,
        "Occupancy sensors plus daylight-responsive dimming.",
        scope="Scope 2", phase=1, sequence=17,
        effects=[reduce("lighting", r(20, 40), share=0.60)],
        sizing={"unit": "sensor", "cost_per_unit": 100, "m2_per_unit": 25},
        cost_low=50, cost_high=150, life=15, cost_tier="Low", payback="2–4 years",
        geg="— (DIN EN 12464-1)", ordered_after=["L01"],
        notes="Must maintain DIN EN 12464-1 minimum levels.",
        assumptions=["Affected zones = 60% of lighting load; one sensor per 25 m²."]),

    # ------------------------------------------------------------------ Lüftung
    ecm("V01", "Ventilation with heat recovery", "Lüftungsanlage mit WRG", V,
        "Centralized or decentralized ventilation with ≥75% heat recovery.",
        scope="Scope 1", phase=2, sequence=35,
        effects=[reduce("heating", r(15, 30)), {"type": "add_elec_kwh_m2", "value": 2.5}],
        sizing={"unit": "m2_floor", "cost_per_unit": 45},
        cost_low=30, cost_high=60, life=20, cost_tier="High", payback="5–10 years",
        maintenance=0.02, beg=15, isfp=True, geg="§68 (Wärmerückgewinnung)",
        applicability=["not_heat_recovery"],
        notes="CRITICAL companion to air tightness (E06). Sealing without ventilation causes "
              "moisture/IAQ problems. ≥75% heat recovery rate required.",
        assumptions=["Fan electricity of +2.5 kWh/(m²·a) is added (not in spec).",
                     "Central system cost used (€30–60/m²)."]),
    ecm("V02", "Night ventilation / free cooling", "Nachtkühlung / Free Cooling", V,
        "Cool building mass overnight with outdoor air via automated windows/dampers.",
        scope="Scope 2", phase=1, sequence=18,
        effects=[reduce("cooling", r(30, 70))],
        sizing={"unit": "lump", "cost_per_unit": 12500, "m2_per_unit": 2000},
        cost_low=5000, cost_high=20000, life=20, cost_tier="Medium", payback="3–7 years",
        geg="—", applicability=["has_mechanical_cooling"], phase_note="Phase 1 or 2.",
        notes="Very effective in German climate. Requires exposed thermal mass (concrete "
              "ceilings). Fundamentally German approach — no real US equivalent.",
        assumptions=["Spec: 'can eliminate mechanical cooling need' — modelled as 30–70% of "
                     "cooling energy; applied only where mechanical cooling exists."]),
    ecm("V03", "CO₂-controlled ventilation", "CO₂-gesteuerte Lüftung", V,
        "CO₂ sensors controlling ventilation rate by actual occupancy.",
        scope="Both", phase=1, sequence=19,
        effects=[reduce("ventilation", r(10, 20)), reduce("heating", r(2, 4), group=CTRL)],
        sizing={"unit": "sensor", "cost_per_unit": 350, "m2_per_unit": 100},
        cost_low=200, cost_high=500, life=15, cost_tier="Low", payback="2–4 years",
        geg="—", applicability=["has_mechanical_ventilation"],
        assumptions=["Ventilation-air heating reduced by 2–4% of space heating.",
                     "One sensor per 100 m²; only for existing mechanical ventilation."]),

    # ------------------------------------------------------------------ Trinkwarmwasser
    ecm("W01", "DHW heat pump", "Brauchwasser-Wärmepumpe", W,
        "Small air-source heat pump for domestic hot water only.",
        scope="1→2", phase=2, sequence=45,
        effects=[{"type": "convert", "end_use": "dhw", "to": "electricity", "coverage": 1.0,
                  "scop": 2.7}],
        sizing={"unit": "dhw_unit", "cost_per_unit": 3750, "kwh_heat_per_unit": 4000},
        cost_low=2500, cost_high=5000, life=15, cost_tier="Low", payback="5–8 years",
        beg=30, geg="GModG §42(2) (heat pump)", applicability=["fossil_heat"],
        excluded_by=["H06", "H08"],
        notes="Easy Scope 1 reduction. Independent of main heating conversion.",
        assumptions=["'BEG: yes, as heating system component' modelled at the 30% heat pump "
                     "base rate.", "One unit per 4,000 kWh/yr of DHW heat; SCOP 2.7.",
                     "Skipped when H06/H08 already converts DHW."]),
    ecm("W02", "Solar thermal for DHW", "Solarthermie", W,
        "Solar collectors for DHW pre-heating, 40–60% annual coverage.",
        scope="Scope 1", phase=2, sequence=44,
        effects=[reduce("dhw", r(40, 60))],
        sizing={"unit": "m2_collector_dhw", "cost_per_unit": 650},
        cost_low=500, cost_high=800, life=20, cost_tier="Medium", payback="8–15 years",
        beg=25, geg="GModG §43(3), §44 (Solar Keymark)", applicability=["non_electric_heat", "no_solar_thermal"],
        notes="More common in Germany than the US. Often combined with heat pump.",
        assumptions=["Collector yield 450 kWh/(m²·a) for DHW."]),
    ecm("W03", "DHW circulation optimization", "Zirkulationspumpenoptimierung", W,
        "Timer or temperature control on the DHW circulation pump.",
        scope="Both", phase=1, sequence=16,
        effects=[reduce("dhw", r(10, 24))],
        sizing={"unit": "lump", "cost_per_unit": 350, "m2_per_unit": 5000},
        cost_low=200, cost_high=500, life=15, cost_tier="Low", payback="0.5–1 year",
        geg="§64 (Zirkulationspumpen)",
        assumptions=["Spec: 50–80% of circulation energy; circulation losses ≈ 20–30% of "
                     "DHW energy → 10–24% of DHW."]),

    # ------------------------------------------------------------------ Gebäudeautomation
    ecm("A01", "Building automation Class B (EN 15232)", "Gebäudeautomation Klasse B", A,
        "Upgrade from Class D/C to Class B: automated heating control, scheduling, "
        "monitoring, fault detection.",
        scope="Both", phase=2, sequence=36,
        effects=[reduce("all", r(10, 20), group=CTRL)],
        sizing={"unit": "m2_floor", "cost_per_unit": 30},
        cost_low=20, cost_high=40, life=15, cost_tier="Medium", payback="5–8 years",
        beg=15, isfp=True, geg="GModG §56 (Gebäudeautomatisierung; scope not verified)",
        applicability=["automation_below_b"],
        notes="EN 15232 classes: D (none) → C (basic) → B (advanced) → A (high). D to B can "
              "save 20–30% on heating."),
    ecm("A02", "Building automation Class A (EN 15232)", "Gebäudeautomation Klasse A", A,
        "Full smart building: predictive control, AI optimization, demand response.",
        scope="Both", phase=3, sequence=62,
        effects=[{"type": "reduce", "end_use": "all", "pct": r(20, 35), "share": 1.0,
                  "incremental_over": "ECM-DE-A01", "overlap_group": CTRL}],
        sizing={"unit": "m2_floor", "cost_per_unit": 60},
        cost_low=40, cost_high=80, life=15, cost_tier="High", payback="7–12 years",
        geg="GModG §56 (Gebäudeautomatisierung; scope not verified)", applicability=["automation_below_a"],
        prerequisites=["A01"],
        assumptions=["Spec's 20–35% is read as Class A vs the original Class D/C; after A01 "
                     "only the increment is credited: 1 − (1 − A02)/(1 − A01)."]),
    ecm("A03", "Energy monitoring", "Energiemonitoring", A,
        "Sub-meters plus dashboard for continuous monitoring.",
        scope="Both", phase=1, sequence=9,
        effects=[reduce("all", r(5, 10), group=CTRL)],
        sizing={"unit": "lump", "cost_per_unit": 10000, "m2_per_unit": 5000},
        cost_low=5000, cost_high=15000, life=10, cost_tier="Low", payback="2–4 years",
        geg="GModG §56 (Gebäudeautomatisierung; scope not verified)",
        notes="Prerequisite for ISO 50001. Makes Energieauditpflicht easier."),

    # ------------------------------------------------------------------ Kühlung
    ecm("K01", "Passive cooling", "Passive Kühlung", K,
        "Combination of shading (E05), night ventilation (V02) and thermal mass.",
        scope="Scope 2", phase=1, sequence=21,
        effects=[reduce("cooling", r(50, 100))],
        sizing={"unit": "lump", "cost_per_unit": 20000, "m2_per_unit": 3000},
        cost_low=10000, cost_high=30000, life=25, cost_tier="Medium", payback="5–10 years",
        geg="§14 (sommerlicher Wärmeschutz)", applicability=["has_mechanical_cooling"],
        includes=["E05", "V02"], phase_note="Phase 1–2.",
        notes="The German approach — avoid mechanical cooling first. Most buildings managed "
              "without AC until recently. Delivered as a package that replaces E05 + V02.",
        assumptions=["'Eliminates cooling energy if successful' modelled as 50–100% (mid "
                     "75%) of cooling energy."]),
    ecm("K02", "Efficient cooling", "Effiziente Kältemaschine", K,
        "If mechanical cooling is still needed: high-efficiency split, VRF or reversible "
        "heat pump.",
        scope="Scope 2", phase=3, sequence=63,
        effects=[reduce("cooling", r(25, 45))],
        sizing={"unit": "kw_cool", "cost_per_unit": 300},
        cost_low=200, cost_high=400, life=15, cost_tier="Medium",
        geg="§74 (Inspektion von Klimaanlagen)",
        applicability=["has_mechanical_cooling", "old_cooling"],
        excluded_by=["H06"], ordered_after=["K01"],
        notes="If the heat pump (H06) is reversible, cooling is essentially free — K02 is "
              "dropped when H06 is in the roadmap.",
        assumptions=["Spec gives no savings — modelled as 25–45% of cooling energy.",
                     "Only for cooling systems ≥15 years old."]),

    # ------------------------------------------------------------------ Erneuerbare
    ecm("R01", "Rooftop PV", "Photovoltaik-Dachanlage", R,
        "Rooftop PV. Self-consumption plus EEG feed-in tariff.",
        scope="Scope 2", phase=2, sequence=50,
        effects=[{"type": "pv", "mount": "roof"}],
        sizing={"unit": "kwp", "cost_per_unit": 1000},
        cost_low=800, cost_high=1200, life=25, cost_tier="Medium", payback="7–12 years",
        maintenance=0.01, geg="§23 (Anrechnung von PV-Strom); EEG",
        applicability=["renewables", "no_pv"], ordered_after=["E03"],
        phase_note="Phase 2–3.",
        notes="Some states mandate PV on new builds/major renovations (BW, Berlin, Hamburg). "
              "Install AFTER roof insulation (E03).",
        assumptions=["Sized on roof: 0.09 kWp per m² footprint; yield 950 kWh/kWp; 30% "
                     "self-consumption, rest exported at ~€0.07/kWh EEG. Lands at 15–30% of "
                     "building electricity for a typical office, matching the spec.",
                     "Only self-consumed PV reduces location-based Scope 2."]),
    ecm("R02", "Facade PV (BIPV)", "Photovoltaik-Fassade", R,
        "Building-integrated PV on the facade.",
        scope="Scope 2", phase=3, sequence=64,
        effects=[{"type": "pv", "mount": "facade"}],
        sizing={"unit": "kwp", "cost_per_unit": 2250},
        cost_low=1500, cost_high=3000, life=30, cost_tier="High", payback="12–20 years",
        maintenance=0.01, geg="§23; EEG", applicability=["renewables", "tall_building"],
        notes="For buildings with large facade, limited roof.",
        assumptions=["Applied to buildings with ≥5 storeys; 40% of the south facade at "
                     "0.15 kWp/m², yield 650 kWh/kWp."]),
    ecm("R03", "Battery storage", "Batteriespeicher", R,
        "Raise PV self-consumption from ~30% to 60–70%.",
        scope="Scope 2", phase=3, sequence=65,
        effects=[{"type": "battery"}],
        sizing={"unit": "kwh_storage", "cost_per_unit": 650},
        cost_low=500, cost_high=800, life=12, cost_tier="Medium", payback="8–15 years",
        geg="—", applicability=["renewables"], prerequisites=["R01"],
        notes="Important for GHG Protocol Scope 2 hourly matching.",
        assumptions=["1 kWh storage per kWp PV; self-consumption 30% → 65%.",
                     "PV covers at most 70% of annual building electricity with storage "
                     "(40% without) — winter yield limits self-sufficiency."]),
    ecm("R04", "Solar thermal heating support", "Solarthermie Heizungsunterstützung", R,
        "Large-area solar thermal for space heating support.",
        scope="Scope 1", phase=3, sequence=55,
        effects=[reduce("heating", r(10, 25))],
        sizing={"unit": "m2_collector_heating", "cost_per_unit": 550},
        cost_low=400, cost_high=700, life=20, cost_tier="Medium",
        beg=25, geg="GModG §43(3), §44 (Solar Keymark)", applicability=["renewables", "non_electric_heat"],
        assumptions=["Collector yield 350 kWh/(m²·a) for heating support."]),

    # ------------------------------------------------------------------ Stromverbraucher
    ecm("S01", "Efficient office equipment", "Energieeffiziente Bürogeräte", S,
        "EU Energy Label A+ equipment and power management settings.",
        scope="Scope 2", phase=1, sequence=22,
        effects=[reduce("plug_loads", r(15, 30))],
        sizing={"unit": "m2_floor", "cost_per_unit": 5},
        cost_low=3, cost_high=8, life=5, cost_tier="Low", payback="2–5 years",
        geg="—", notes="Blauer Engel certification indicates high efficiency.",
        assumptions=["Spec gives no cost — modelled as €5/m² incremental cost at normal "
                     "replacement."]),
    ecm("S02", "Switchable power strips", "Abschaltbare Steckdosenleisten", S,
        "Eliminate standby consumption.",
        scope="Scope 2", phase=1, sequence=23,
        effects=[reduce("plug_loads", r(5, 10))],
        sizing={"unit": "strip", "cost_per_unit": 20, "m2_per_unit": 10},
        cost_low=10, cost_high=30, life=5, cost_tier="Low", payback="0.5–1 year",
        geg="—",
        assumptions=["Spec gives no % — standby modelled as 5–10% of plug loads; one strip "
                     "per 10 m²."]),

    # ------------------------------------------------------------------ Fernwärme
    ecm("F01", "DH substation optimization", "Fernwärme-Übergabestation Optimierung", F,
        "Clean heat exchangers, adjust heating curves, reduce return temperatures.",
        scope="Scope 2", phase=1, sequence=11,
        effects=[reduce("heating", r(5, 10), group=CTRL)],
        sizing={"unit": "lump", "cost_per_unit": 3500, "m2_per_unit": 5000},
        cost_low=2000, cost_high=5000, life=10, cost_tier="Low", payback="1–3 years",
        geg="—", applicability=["on_district_heating"],
        notes="Many networks penalize high return temperatures. Applicable only to buildings "
              "already on district heating.",
        assumptions=["Spec: 5–10% of heating costs; modelled as 5–10% of DH energy."]),
]


def main() -> None:
    db = {
        "version": "1.0",
        "locale": "EU-DE",
        "currency": "EUR",
        "last_updated": "2026-10-08",
        "source": "Veridis Decarb Agent — German Locale Specification v1.0 (Oct 2026), §3",
        "total_measures": len(MEASURES),
        "domains": DOMAINS,
        "measures": MEASURES,
    }
    OUT.write_text(json.dumps(db, indent=2, ensure_ascii=False) + "\n")
    print(f"Wrote {len(MEASURES)} measures → {OUT}")


if __name__ == "__main__":
    main()
