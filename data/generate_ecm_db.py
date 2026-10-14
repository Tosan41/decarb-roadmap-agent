#!/usr/bin/env python3
"""Generate data/ecm_database.json from compact Python definitions."""
import json
from pathlib import Path

ALL = ["Office","Retail","Healthcare","Education","Industrial","Data center","Warehouse",
       "Transit","Hospitality","Multifamily","Government","Laboratory","Grocery",
       "Restaurant","Worship","Mixed use"]
CHILL  = ["Office","Healthcare","Education","Data center","Hospitality","Government"]
BOILER = ["Office","Healthcare","Education","Hospitality","Government","Multifamily","Industrial"]
OLIKE  = ["Office","Healthcare","Education","Hospitality","Government","Mixed use","Laboratory"]
COMM   = ["Office","Retail","Healthcare","Education","Hospitality","Government","Mixed use"]
IND    = ["Industrial","Warehouse"]
FOOD   = ["Grocery","Restaurant","Hospitality"]
ELEC   = "ELECTRICITY"
GAS    = "NATURAL_GAS"

def E(eid, name, desc, dom, sub, types, lo, mid, hi, fuel, end_use, cpu, unit, tier, **kw):
    return {
        "ecm_id": eid, "name": name, "description": desc,
        "domain": dom, "sub_domain": sub,
        "applicable_building_types": types,
        "applicable_climate_zones": kw.get("cz", []),
        "min_building_size_sf": kw.get("minSF", 0),
        "max_building_size_sf": kw.get("maxSF", None),
        "required_existing_equipment": kw.get("req", []),
        "excluded_if_exists": kw.get("excl", []),
        "savings_pct_low": lo, "savings_pct_mid": mid, "savings_pct_high": hi,
        "savings_fuel": fuel, "affected_end_use": end_use,
        "pct_of_end_use": kw.get("poe", 1.0),
        "climate_adjustments": kw.get("ca", {}),
        "cost_per_unit": cpu, "cost_unit": unit, "cost_tier": tier,
        "regional_cost_factor": 1.0,
        "useful_life_years": kw.get("life", 15),
        "annual_maintenance_pct": kw.get("maint", 0.01),
        "ira_eligible": kw.get("ira", False),
        "ira_credit_pct": kw.get("ira_pct", 0.0),
        "common_utility_rebate": kw.get("rebate", False),
        "typical_rebate_per_unit": kw.get("rebate_pu", 0.0),
        "interaction_group": kw.get("ig", ""),
        "interaction_type": kw.get("it", "none"),
        "interaction_factor": kw.get("ifact", 1.0),
        "prerequisite_ecms": kw.get("prereq", []),
        "sequence_priority": kw.get("seq", 50),
        "code_baseline": kw.get("base", "ASHRAE 90.1-2019"),
        "exceeds_code": kw.get("exceeds", True),
        "ipmvp_option": kw.get("mv", "C"),
        "data_source": kw.get("src", "DOE/ASHRAE/CBECS"),
        "confidence_level": kw.get("conf", "medium"),
        "last_updated": "2026-06-01",
        "notes": kw.get("notes", ""),
    }

MEASURES = []

# ============================================================
# LIGHTING (LTG) — 22 ECMs
# ============================================================
MEASURES += [
E("LTG-001","LED retrofit — interior general",
  "Replace fluorescent, incandescent, and HID interior fixtures with LED equivalents.",
  "Lighting","Interior lighting",ALL,30,40,50,ELEC,"Lighting",2.75,"sf","Low",
  seq=15,life=15,maint=0.005,excl=["LED_lighting"],rebate=True,rebate_pu=0.50,mv="A",
  conf="high",notes="Most common first ECM. Verify existing fixture type."),

E("LTG-002","LED retrofit — exterior/parking",
  "Replace exterior HID/fluorescent fixtures (parking lots, façades, canopies) with LED.",
  "Lighting","Exterior lighting",
  ["Office","Retail","Healthcare","Education","Industrial","Data center","Warehouse",
   "Transit","Hospitality","Government","Laboratory","Grocery","Restaurant","Worship","Mixed use"],
  40,50,60,ELEC,"Lighting",3.50,"fixture","Low",
  seq=15,life=15,maint=0.005,excl=["LED_lighting"],rebate=True,rebate_pu=0.75,mv="A",
  conf="high",notes="Fixture count ≈ 1 per 500 sf of parking area."),

E("LTG-003","LED retrofit — high-bay industrial/warehouse",
  "Replace HID high-bay fixtures in warehouses, manufacturing, and big-box retail with LED.",
  "Lighting","High-bay lighting",["Industrial","Warehouse","Retail","Grocery"],
  50,60,70,ELEC,"Lighting",300,"fixture","Low",
  seq=15,life=20,maint=0.005,excl=["LED_lighting"],rebate=True,rebate_pu=50.0,mv="A",
  conf="high",notes="Massive savings for 24/7 operations. 1 fixture ≈ 400W HID → 150W LED."),

E("LTG-004","Daylighting controls (daylight dimming)",
  "Install photosensors and dimming ballasts/drivers to reduce electric light near windows.",
  "Lighting","Daylighting controls",["Office","Retail","Education","Government","Mixed use"],
  15,20,25,ELEC,"Lighting",4.50,"sf","Medium",
  seq=20,life=15,prereq=["LTG-001"],
  ca={"CZ_1A":1.2,"CZ_2A":1.2,"CZ_2B":1.3,"CZ_3A":1.15,"CZ_3B":1.3,"CZ_3C":1.1},
  conf="medium",notes="Applies to daylit perimeter zones only (~30% of floor area typical)."),

E("LTG-005","Occupancy/vacancy sensors",
  "Install occupancy or vacancy sensors to automatically control lighting in unoccupied spaces.",
  "Lighting","Occupancy controls",
  ["Office","Retail","Healthcare","Education","Hospitality","Multifamily","Government",
   "Laboratory","Grocery","Restaurant","Worship","Mixed use"],
  15,22,30,ELEC,"Lighting",225,"fixture","Low",
  seq=18,life=15,maint=0.005,rebate=True,rebate_pu=25.0,mv="A",
  conf="high",notes="Vacancy (manual-on) saves more than occupancy (auto-on)."),

E("LTG-006","Parking garage lighting controls",
  "Install occupancy-based controls and bi-level switching in parking structures.",
  "Lighting","Garage lighting",["Office","Retail","Healthcare","Government","Hospitality"],
  40,50,60,ELEC,"Lighting",3.0,"fixture","Low",
  seq=18,life=15,maint=0.005,rebate=True,rebate_pu=0.50,
  conf="high"),

E("LTG-007","Exterior lighting photocell/timer upgrade",
  "Replace manual on/off switches with photocells and astronomic timers for exterior lighting.",
  "Lighting","Exterior controls",ALL,5,10,15,ELEC,"Lighting",0.75,"fixture","Low",
  seq=12,life=12,maint=0.005,conf="high",notes="Quick win, often <1 year payback."),

E("LTG-008","Task/ambient lighting redesign",
  "Reduce overhead ambient light levels and supplement with task lighting at workstations.",
  "Lighting","Lighting design",["Office","Government","Laboratory"],
  10,15,20,ELEC,"Lighting",6.0,"sf","Medium",
  seq=25,life=15,conf="medium",notes="Requires occupant engagement and ergonomic review."),

E("LTG-009","Networked lighting controls (NLC) — full system",
  "Install digital networked lighting control system (DALI or BACnet) for whole-building management.",
  "Lighting","Networked controls",["Office","Healthcare","Education","Government","Retail","Mixed use"],
  20,30,40,ELEC,"Lighting",5.0,"sf","Medium",
  seq=22,life=15,prereq=["LTG-001"],maint=0.015,
  conf="medium",notes="Enables granular scheduling, demand response, and analytics."),

E("LTG-010","LED retrofit — refrigerated display case lighting",
  "Replace fluorescent lighting inside refrigerated display cases with LED strips.",
  "Lighting","Display case lighting",["Retail","Grocery"],
  40,50,60,ELEC,"Lighting",50,"fixture","Low",
  seq=15,life=15,maint=0.005,excl=["LED_lighting"],rebate=True,rebate_pu=15.0,
  conf="high",notes="Also reduces refrigeration load (less heat from lamps)."),

E("LTG-011","Stairwell and utility room lighting controls",
  "Install occupancy sensors and bi-level lighting in stairwells, mechanical, and storage rooms.",
  "Lighting","Occupancy controls",ALL,30,40,50,ELEC,"Lighting",175,"fixture","Low",
  seq=12,life=15,maint=0.005,
  conf="high",notes="Very short payback. Lights often left on 24/7 in these spaces."),

E("LTG-012","LED exit sign upgrade",
  "Replace incandescent exit signs with LED exit signs.",
  "Lighting","Exit/emergency lighting",ALL,60,75,85,ELEC,"Lighting",35,"fixture","Low",
  seq=10,life=20,maint=0.002,conf="high",notes="Immediate payback. 40W incandescent → 2W LED."),

E("LTG-013","Bi-level stairwell LED lighting",
  "Install bi-level LED fixtures in stairwells that dim to 20% when unoccupied.",
  "Lighting","Stairwell lighting",
  ["Office","Healthcare","Multifamily","Government","Hospitality","Education"],
  40,55,65,ELEC,"Lighting",250,"fixture","Low",
  seq=15,life=15,maint=0.005,conf="high"),

E("LTG-014","Campus/surface lot LED with adaptive controls",
  "Full LED retrofit of surface parking with occupancy-adaptive dimming controls.",
  "Lighting","Exterior lighting",["Office","Retail","Healthcare","Government","Education"],
  50,60,70,ELEC,"Lighting",4.0,"fixture","Low",
  seq=15,life=20,maint=0.005,rebate=True,rebate_pu=1.0,conf="high"),

E("LTG-015","Lighting power density (LPD) audit and right-sizing",
  "Reduce over-lit spaces to code-compliant LPD via de-lamping or re-circuiting.",
  "Lighting","Lighting design",["Office","Healthcare","Education","Government","Laboratory"],
  10,18,25,ELEC,"Lighting",2.0,"sf","Low",
  seq=20,life=15,conf="medium",notes="Low-cost complement to LED retrofit."),

E("LTG-016","Advanced lighting management system (ALMS)",
  "Deploy cloud-based ALMS with scheduling, alerts, fault detection, and demand response.",
  "Lighting","Lighting management",["Office","Healthcare","Education","Government","Retail"],
  15,22,30,ELEC,"Lighting",1.50,"sf","Medium",
  seq=22,prereq=["LTG-001","LTG-005"],life=10,maint=0.02,
  conf="medium",notes="Ongoing SaaS fee typically $0.10-0.30/sf/yr."),

E("LTG-017","Tubular daylighting devices (TDDs / solar tubes)",
  "Install tubular skylights to bring daylight into interior spaces without HVAC penalty.",
  "Lighting","Daylighting","Office,Retail,Education,Warehouse,Government,Mixed use".split(","),
  20,30,40,ELEC,"Lighting",800,"each","Medium",
  seq=30,life=25,conf="medium",notes="Best for single-story buildings or top floors."),

E("LTG-018","Emergency and egress lighting LED upgrade",
  "Replace incandescent/fluorescent emergency lighting fixtures and battery packs with LED.",
  "Lighting","Exit/emergency lighting",ALL,50,65,75,ELEC,"Lighting",120,"fixture","Low",
  seq=10,life=15,maint=0.005,conf="high"),

E("LTG-019","Color-tunable LED (human-centric lighting)",
  "Install tunable-white LED systems that adjust color temperature through the day.",
  "Lighting","Human-centric lighting",["Office","Healthcare","Hospitality","Education"],
  5,10,15,ELEC,"Lighting",8.0,"sf","High",
  seq=30,life=15,prereq=["LTG-001"],conf="low",
  notes="Primary benefit is occupant wellbeing; energy savings are secondary."),

E("LTG-020","Decorative and façade LED upgrade",
  "Replace decorative, accent, and architectural exterior lighting with LED.",
  "Lighting","Decorative lighting",["Office","Retail","Hospitality","Government","Worship"],
  40,55,65,ELEC,"Lighting",4.0,"sf","Medium",
  seq=25,life=15,maint=0.005,conf="medium"),

E("LTG-021","Laboratory and cleanroom LED upgrade",
  "Replace fluorescent troffer fixtures in labs with LED fixtures meeting IES RP-6 levels.",
  "Lighting","Laboratory lighting",["Laboratory","Healthcare","Education"],
  30,40,50,ELEC,"Lighting",6.0,"sf","Medium",
  seq=20,life=15,excl=["LED_lighting"],rebate=True,rebate_pu=0.75,conf="medium"),

E("LTG-022","Gymnasium and arena LED with occupancy controls",
  "Replace HID/fluorescent gym lighting with LED high-bays and occupancy-based controls.",
  "Lighting","Sports/gym lighting",["Education","Government","Hospitality"],
  50,60,70,ELEC,"Lighting",250,"fixture","Low",
  seq=18,life=20,maint=0.005,rebate=True,rebate_pu=40.0,conf="high"),
]

# ============================================================
# HVAC (HVC) — 45 ECMs
# ============================================================
MEASURES += [
E("HVC-001","High-efficiency chiller replacement",
  "Replace aging centrifugal or scroll chiller with high-efficiency unit (0.50 kW/ton or better).",
  "HVAC","Chiller plant",CHILL,20,25,30,ELEC,"HVAC",1150,"ton","High",
  seq=55,life=25,maint=0.02,rebate=True,rebate_pu=50.0,
  ig="chiller_plant",it="diminishing",
  conf="high",notes="Evaluate at end of useful life (20-25 yr). Coordinate with HVC-003, HVC-004."),

E("HVC-002","High-efficiency RTU replacement",
  "Replace standard-efficiency rooftop unit with high-IEER unit (17+ IEER for commercial).",
  "HVAC","Rooftop units",["Office","Retail","Education","Government","Warehouse","Grocery"],
  15,20,25,ELEC,"HVAC",4500,"ton","Medium",
  seq=55,life=20,maint=0.02,rebate=True,rebate_pu=100.0,
  conf="high",notes="Check SEER/IEER vs ASHRAE 90.1 code baseline."),

E("HVC-003","VFD on chiller/AHU pumps",
  "Install variable frequency drives on chilled water, condenser water, and hot water pumps.",
  "HVAC","VFDs",CHILL+["Industrial"],15,20,25,ELEC,"HVAC",300,"hp","Medium",
  seq=48,life=15,maint=0.015,rebate=True,rebate_pu=50.0,
  ig="chiller_plant",it="diminishing",
  conf="high",notes="Rule of thumb: pump energy ∝ (speed)³. 20% speed reduction = 49% energy reduction."),

E("HVC-004","Chilled water temperature reset",
  "Reset chilled water supply temperature upward during periods of low cooling load.",
  "HVAC","Chiller controls",["Office","Healthcare","Data center","Government","Hospitality"],
  5,8,10,ELEC,"HVAC",10000,"each","Low",
  seq=25,life=15,maint=0.005,ig="chiller_plant",it="diminishing",
  conf="high",notes="Each 1°F reset saves ~2% chiller energy. Requires BAS."),

E("HVC-005","Condenser water temperature reset",
  "Float condenser water setpoint with ambient wet-bulb to reduce chiller lift.",
  "HVAC","Chiller controls",["Office","Healthcare","Data center"],
  3,5,8,ELEC,"HVAC",8000,"each","Low",
  seq=25,life=15,maint=0.005,ig="chiller_plant",it="diminishing",conf="high"),

E("HVC-006","Economizer repair/installation",
  "Install or repair air-side economizer to provide free cooling during favorable outdoor conditions.",
  "HVAC","Air handling",["Office","Retail","Education","Government","Data center"],
  8,12,15,ELEC,"HVAC",1200,"each","Low",
  seq=30,life=15,ca={"CZ_3C":1.5,"CZ_4C":1.5,"CZ_4B":1.3,"CZ_5A":1.4,"CZ_5B":1.4,"CZ_6A":1.5},
  conf="high",notes="Best in climates with many free-cooling hours. Verify economizer is functional."),

E("HVC-007","Demand-controlled ventilation (DCV)",
  "Install CO₂-based DCV to reduce outdoor air when spaces are partially occupied.",
  "HVAC","Ventilation",["Office","Retail","Education","Hospitality","Government"],
  10,15,20,ELEC,"HVAC",2.0,"sf","Medium",
  seq=30,life=15,maint=0.01,conf="high",
  notes="Most effective in variable-occupancy spaces (conference rooms, auditoriums)."),

E("HVC-008","Heat recovery ventilation (ERV/HRV)",
  "Install energy/heat recovery ventilator to pre-condition outdoor air using exhaust air.",
  "HVAC","Ventilation",["Office","Healthcare","Education","Hospitality","Government","Multifamily"],
  10,15,20,ELEC,"HVAC",4.50,"cfm","Medium",
  seq=45,life=20,ca={"CZ_1A":1.3,"CZ_2A":1.2,"CZ_6A":1.4,"CZ_6B":1.4,"CZ_7":1.5,"CZ_8":1.5},
  conf="medium",notes="Higher savings in extreme climates where OA conditioning load is large."),

E("HVC-009","Condensing boiler replacement",
  "Replace standard atmospheric or non-condensing boiler with high-efficiency condensing unit (95%+ AFUE).",
  "HVAC","Heating plant",BOILER,10,15,20,GAS,"Heating",75,"MBH","High",
  seq=55,life=20,maint=0.02,rebate=True,rebate_pu=2.0,
  conf="high",notes="Requires low return water temperature (<130°F) to achieve condensing operation."),

E("HVC-010","Boiler tune-up and combustion optimization",
  "Adjust burner air-fuel ratio, clean heat transfer surfaces, and calibrate controls.",
  "HVAC","Heating plant",["Office","Healthcare","Education","Hospitality","Government","Multifamily",
   "Industrial","Worship","Mixed use"],
  2,3,5,GAS,"Heating",3500,"each","Low",
  seq=18,life=5,maint=0.05,conf="high",notes="Quick win. Often overlooked. Re-tune every 2-3 years."),

E("HVC-011","Air-source heat pump (ASHP) conversion",
  "Replace gas heating system with high-efficiency air-source heat pump (including cold-climate models).",
  "HVAC","Electrification",["Office","Education","Government","Multifamily","Retail"],
  30,40,50,ELEC,"Heating",2200,"ton","High",
  seq=65,life=20,ira=True,ira_pct=0.30,rebate=True,rebate_pu=200.0,
  ig="heat_pump_type",it="exclusive",
  ca={"CZ_1A":1.2,"CZ_2A":1.2,"CZ_2B":1.1,"CZ_3A":1.1,"CZ_3B":1.1,"CZ_3C":1.0,
      "CZ_4A":0.95,"CZ_5A":0.85,"CZ_6A":0.70},
  conf="medium",notes="Cold-climate HP models (Mitsubishi Hyper Heat, Bosch IDS) work to -13°F."),

E("HVC-012","Ground-source heat pump (GSHP) conversion",
  "Install ground-coupled heat pump system with vertical bore field for year-round HVAC.",
  "HVAC","Electrification",["Office","Education","Government","Healthcare"],
  40,50,60,ELEC,"HVAC",4500,"ton","Very high",
  seq=72,life=25,ira=True,ira_pct=0.30,
  ig="heat_pump_type",it="exclusive",
  conf="medium",notes="Effective in all climate zones. Bore field cost varies with geology."),

E("HVC-013","VRF system conversion",
  "Replace centralized HVAC with variable refrigerant flow (VRF) multi-split system.",
  "HVAC","VRF systems",["Office","Hospitality","Education","Multifamily"],
  25,32,40,ELEC,"HVAC",1850,"ton","High",
  seq=60,life=20,conf="medium",
  notes="Best for buildings with simultaneous heating/cooling zones. Heat recovery VRF is most efficient."),

E("HVC-014","Heat pump water heater (HPWH) — commercial",
  "Replace gas-fired domestic hot water system with heat pump water heater.",
  "HVAC","Water heating",["Multifamily","Hospitality","Healthcare","Education"],
  50,60,70,ELEC,"DHW",3000,"each","High",
  seq=58,life=15,ira=True,ira_pct=0.30,rebate=True,rebate_pu=500.0,
  conf="high",notes="Replaces gas DHW. Best in spaces with waste heat available (e.g., laundry)."),

E("HVC-015","Kitchen exhaust heat recovery",
  "Install heat exchanger on kitchen exhaust to pre-heat makeup air or domestic hot water.",
  "HVAC","Heat recovery",["Hospitality","Healthcare","Education"],
  10,15,20,GAS,"Heating",10000,"each","Medium",
  seq=45,life=15,conf="medium"),

E("HVC-016","Hot/cold aisle containment (data center)",
  "Install physical containment of hot or cold aisles to prevent air mixing and reduce cooling load.",
  "HVAC","Data center cooling",["Data center"],
  10,15,20,ELEC,"HVAC",100,"sf","Medium",
  seq=40,life=15,conf="high",notes="Implement before any cooling plant upgrades."),

E("HVC-017","Free cooling / economizer for data center",
  "Install air-side or water-side economizer to provide free cooling during cool weather.",
  "HVAC","Data center cooling",["Data center"],
  20,28,35,ELEC,"HVAC",0,"each","Medium",
  seq=50,life=20,ca={"CZ_4A":1.2,"CZ_4C":1.4,"CZ_5A":1.4,"CZ_5B":1.4,"CZ_6A":1.5},
  conf="high",notes="PUE improvement of 0.2-0.4 typical in cool climates."),

E("HVC-018","Blanking panels and raised floor optimization (data center)",
  "Install blanking panels in server racks and seal cable cutouts in raised floor.",
  "HVAC","Data center cooling",["Data center"],
  5,10,15,ELEC,"HVAC",2,"each","Low",
  seq=22,life=10,conf="high",notes="Immediate low-cost action. Part of data center best practices."),

E("HVC-019","Transit station HVAC optimization",
  "Optimize ventilation scheduling, setpoints, and controls in transit station HVAC systems.",
  "HVAC","Station HVAC",["Transit"],
  10,15,20,ELEC,"HVAC",0,"each","Medium",
  seq=30,conf="medium"),

E("HVC-020","Pool cover and heat pump (aquatic facilities)",
  "Install insulating pool cover and heat pump heating to reduce pool heating energy.",
  "HVAC","Pool heating",["Hospitality","Education"],
  30,40,50,ELEC,"DHW",15000,"each","Medium",
  seq=40,life=15,conf="medium",notes="Pool covers reduce evaporation losses by 70%."),

E("HVC-021","Dual-duct to VAV conversion",
  "Convert constant-volume dual-duct system to single-duct VAV with hot water reheat.",
  "HVAC","Air distribution",["Office","Government"],
  20,30,40,ELEC,"HVAC",15,"sf","High",
  seq=60,life=25,conf="medium",notes="Major retrofit. High savings in buildings with CV dual-duct systems."),

E("HVC-022","Cooling tower optimization (VFD fans + water treatment)",
  "Install VFDs on cooling tower fans and optimize water treatment to improve efficiency.",
  "HVAC","Cooling tower",["Office","Healthcare","Data center","Industrial"],
  5,8,10,ELEC,"HVAC",30000,"each","Medium",
  seq=30,life=15,ig="chiller_plant",it="diminishing",conf="high"),

E("HVC-023","Ductwork sealing and insulation",
  "Seal duct leaks and add insulation to supply and return ductwork in unconditioned spaces.",
  "HVAC","Air distribution",["Office","Retail","Education","Government","Worship"],
  5,8,10,ELEC,"HVAC",2,"sf","Low",
  seq=28,life=20,conf="medium",notes="Often cost-effective when done with other HVAC work."),

E("HVC-024","Pipe insulation — hot/chilled water distribution",
  "Add or improve insulation on hot water and chilled water distribution piping.",
  "HVAC","Pipe insulation",ALL,3,5,8,GAS,"Heating",10,"lf","Low",
  seq=22,life=20,conf="high"),

E("HVC-025","Supply air temperature (SAT) reset",
  "Implement supply air temperature reset to reduce simultaneous heating/cooling.",
  "HVAC","HVAC controls",["Office","Healthcare","Education","Government","Hospitality"],
  5,8,12,ELEC,"HVAC",8000,"each","Low",
  seq=22,prereq=["CTL-001"],ig="hvac_controls",it="diminishing",
  conf="high",notes="Can be implemented in BAS as a sequence of operations change."),

E("HVC-026","Static pressure reset",
  "Reset duct static pressure setpoint based on most demanding VAV box to reduce fan energy.",
  "HVAC","HVAC controls",["Office","Healthcare","Education","Government"],
  8,12,18,ELEC,"HVAC",6000,"each","Low",
  seq=22,prereq=["CTL-001"],ig="hvac_controls",it="diminishing",
  conf="high",notes="Trim-and-respond or direct zone feedback. Up to 30% fan energy savings."),

E("HVC-027","Chiller plant sequencing and load optimization",
  "Implement optimized chiller staging and load distribution to maximize plant efficiency.",
  "HVAC","Chiller plant",["Office","Healthcare","Data center","Education","Government","Hospitality"],
  5,8,12,ELEC,"HVAC",15000,"each","Low",
  seq=25,prereq=["CTL-001"],ig="chiller_plant",it="diminishing",conf="high"),

E("HVC-028","Thermal energy storage (TES) — ice or chilled water",
  "Install thermal energy storage to shift cooling load to off-peak hours.",
  "HVAC","Thermal storage",["Office","Healthcare","Data center","Education","Government"],
  10,18,25,ELEC,"HVAC",500,"ton","Very high",
  seq=78,life=25,conf="medium",
  notes="Best economics where TOU rates or demand charges are high. Pairs with solar PV."),

E("HVC-029","Dedicated outdoor air system (DOAS)",
  "Decouple ventilation from space conditioning with a dedicated outdoor air system.",
  "HVAC","Ventilation",["Office","Education","Healthcare","Government","Hospitality"],
  12,18,25,ELEC,"HVAC",8,"cfm","High",
  seq=62,life=20,conf="medium",
  notes="Enables downsizing of space conditioning equipment. Improves humidity control."),

E("HVC-030","Radiant heating/cooling panels",
  "Install radiant ceiling or floor panels for space conditioning with reduced air volume.",
  "HVAC","Radiant systems",["Office","Education","Government","Laboratory"],
  15,22,30,ELEC,"HVAC",18,"sf","High",
  seq=68,life=30,conf="medium",notes="Lower delta-T operation allows heat pump or low-grade heat sources."),

E("HVC-031","Evaporative pre-cooling (indirect evaporative cooler)",
  "Add evaporative pre-cooling stage to rooftop units or air handlers to reduce compressor load.",
  "HVAC","Evaporative cooling",["Office","Data center","Retail","Education","Warehouse"],
  15,22,30,ELEC,"HVAC",3,"cfm","Medium",
  seq=55,life=15,
  cz=["CZ_2B","CZ_3B","CZ_4B","CZ_5B","CZ_6B"],
  conf="medium",notes="Only effective in dry climates (WB depression ≥15°F)."),

E("HVC-032","VRF heat recovery system conversion",
  "Install heat recovery VRF to simultaneously heat and cool different zones with one refrigerant circuit.",
  "HVAC","VRF systems",["Office","Hospitality","Education","Multifamily"],
  28,35,42,ELEC,"HVAC",2200,"ton","High",
  seq=62,life=20,conf="medium"),

E("HVC-033","Fan coil unit controls upgrade",
  "Upgrade pneumatic or manual fan coil unit controls to DDC with occupancy scheduling.",
  "HVAC","HVAC controls",["Office","Hospitality","Healthcare","Multifamily"],
  8,12,18,ELEC,"HVAC",350,"each","Medium",
  seq=32,life=15,conf="medium"),

E("HVC-034","Air handler coil cleaning",
  "Clean evaporator and condenser coils to restore heat transfer efficiency.",
  "HVAC","O&M",["Office","Healthcare","Education","Government","Retail","Hospitality"],
  3,5,8,ELEC,"HVAC",2500,"each","Low",
  seq=18,life=3,maint=0.0,
  conf="high",notes="Quick win. Dirty coils can increase energy use 10-20%."),

E("HVC-035","Chilled water delta-T improvement",
  "Increase chilled water delta-T (supply/return spread) to reduce chilled water flow rate.",
  "HVAC","Chiller plant",["Office","Healthcare","Data center","Government"],
  5,8,12,ELEC,"HVAC",20000,"each","Medium",
  seq=28,life=15,ig="chiller_plant",it="diminishing",conf="medium"),

E("HVC-036","Night ventilation pre-cooling",
  "Use economizer to flush building with cool night air and pre-cool thermal mass.",
  "HVAC","Free cooling",["Office","Education","Government"],
  5,8,12,ELEC,"HVAC",5000,"each","Low",
  seq=20,cz=["CZ_3B","CZ_3C","CZ_4B","CZ_4C","CZ_5A","CZ_5B","CZ_6A","CZ_6B"],
  prereq=["CTL-001"],conf="medium",notes="Most effective in climates with large diurnal temperature swings."),

E("HVC-037","Evaporative cooling for industrial/warehouse spaces",
  "Install direct evaporative coolers or swamp coolers for large industrial/warehouse spaces.",
  "HVAC","Evaporative cooling",["Industrial","Warehouse"],
  20,30,40,ELEC,"HVAC",2,"cfm","Medium",
  seq=50,life=15,cz=["CZ_2B","CZ_3B","CZ_4B","CZ_5B"],
  conf="medium"),

E("HVC-038","Mini-split heat pump for server closets/IT rooms",
  "Install mini-split heat pump to provide dedicated, efficient cooling for server rooms.",
  "HVAC","Server room cooling",["Office","Healthcare","Education","Government"],
  30,40,50,ELEC,"HVAC",1200,"ton","Medium",
  seq=42,life=15,conf="high"),

E("HVC-039","Refrigerant leak detection and repair",
  "Implement continuous refrigerant monitoring and promptly repair leaks to restore system efficiency.",
  "HVAC","O&M",ALL,3,5,8,ELEC,"HVAC",5000,"each","Low",
  seq=20,life=5,maint=0.0,conf="high",
  notes="Refrigerant leaks reduce capacity, increasing runtime. Also avoids HFC emissions."),

E("HVC-040","Heat pump dehumidifier",
  "Install heat pump-based dehumidification to replace electric resistance reheat in humid climates.",
  "HVAC","Humidity control",["Healthcare","Laboratory","Multifamily","Hospitality"],
  15,22,30,ELEC,"HVAC",2500,"each","Medium",
  seq=52,life=15,cz=["CZ_1A","CZ_2A","CZ_3A","CZ_4A"],conf="medium"),

E("HVC-041","Cooling tower VFD and controls upgrade",
  "Add VFDs to cooling tower fans and optimize approach temperature controls.",
  "HVAC","Cooling tower",["Office","Healthcare","Data center","Industrial","Government"],
  5,8,10,ELEC,"HVAC",25000,"each","Medium",
  seq=30,life=15,ig="chiller_plant",it="diminishing",conf="high"),

E("HVC-042","Terminal unit controls upgrade (pneumatic to DDC)",
  "Replace pneumatic actuators and controls on VAV boxes and fan coils with DDC.",
  "HVAC","Controls upgrade",["Office","Healthcare","Education","Government"],
  10,15,20,ELEC,"HVAC",8,"sf","High",
  seq=42,life=20,conf="medium",notes="Enables advanced sequences and commissioning. Major improvement in older buildings."),

E("HVC-043","Packaged DX unit controls optimization",
  "Enable demand-based controls, setback scheduling, and cycling optimization on packaged units.",
  "HVAC","RTU controls",["Office","Retail","Education","Government"],
  5,8,12,ELEC,"HVAC",1500,"each","Low",
  seq=22,prereq=["CTL-001"],conf="medium",notes="Often done via RTU controller replacement or BAS integration."),

E("HVC-044","Underfloor air distribution (UFAD) conversion",
  "Convert overhead air distribution to underfloor plenum to improve mixing efficiency and comfort.",
  "HVAC","Air distribution",["Office","Data center","Education"],
  15,22,30,ELEC,"HVAC",12,"sf","Very high",
  seq=80,life=25,conf="low",notes="Best for full gut-renovation projects or new fit-outs."),

E("HVC-045","Hot water supply temperature reset",
  "Reset hot water supply temperature downward during mild weather to reduce boiler firing.",
  "HVAC","Heating controls",BOILER,5,8,12,GAS,"Heating",5000,"each","Low",
  seq=22,prereq=["CTL-001"],conf="high",notes="Each 10°F reduction in HWS temp saves ~3-5% boiler fuel."),
]

# ============================================================
# ENVELOPE (ENV) — 22 ECMs
# ============================================================
MEASURES += [
E("ENV-001","Roof insulation upgrade",
  "Add rigid or spray insulation to existing roof assembly to meet or exceed ASHRAE 90.1 levels.",
  "Envelope","Roof",
  ["Office","Retail","Healthcare","Education","Industrial","Warehouse","Transit",
   "Hospitality","Multifamily","Government","Laboratory","Grocery","Restaurant","Worship","Mixed use"],
  5,10,15,GAS,"Heating",5.50,"sf","Medium",
  seq=35,life=25,ca={"CZ_5A":1.2,"CZ_6A":1.3,"CZ_6B":1.3,"CZ_7":1.5,"CZ_8":1.5},
  conf="high",notes="Best done at time of roof replacement. Prerequisite for HVAC right-sizing."),

E("ENV-002","Wall insulation (cavity or continuous)",
  "Add continuous exterior insulation or fill cavity insulation to exterior walls.",
  "Envelope","Walls",["Office","Education","Government","Multifamily"],
  5,10,15,GAS,"Heating",10,"sf","High",
  seq=40,life=30,ca={"CZ_5A":1.2,"CZ_6A":1.3,"CZ_6B":1.4,"CZ_7":1.5},
  conf="medium",notes="High savings in cold climates. Major renovation trigger."),

E("ENV-003","Window replacement (low-e double/triple pane)",
  "Replace single-pane or degraded double-pane windows with high-performance low-e units.",
  "Envelope","Windows",["Office","Education","Government","Multifamily","Hospitality"],
  5,8,12,GAS,"Heating",55,"sf","Very high",
  seq=75,life=30,
  ca={"CZ_5A":1.2,"CZ_6A":1.4,"CZ_6B":1.4,"CZ_7":1.5,"CZ_8":1.6},
  conf="medium",notes="Long payback unless existing windows are single-pane or severely degraded."),

E("ENV-004","Window film — solar control",
  "Apply spectrally selective window film to reduce solar heat gain through existing glazing.",
  "Envelope","Windows",["Office","Retail","Education","Government"],
  3,5,8,ELEC,"HVAC",7.50,"sf","Low",
  seq=28,life=12,ca={"CZ_1A":1.4,"CZ_2A":1.3,"CZ_2B":1.4,"CZ_3A":1.2,"CZ_3B":1.3},
  conf="high",notes="Most effective on south and west facades in hot climates."),

E("ENV-005","Air sealing and weatherization",
  "Seal infiltration pathways at penetrations, joints, and connections using caulk, foam, and weatherstripping.",
  "Envelope","Air sealing",ALL,5,8,12,GAS,"Heating",1.25,"sf","Low",
  seq=28,life=20,conf="high",notes="Blower door test identifies major leakage. Quick win for pre-1980 buildings."),

E("ENV-006","Cool roof / high-albedo reflective coating",
  "Apply cool roof coating or install white TPO/PVC membrane to reduce solar heat gain through roof.",
  "Envelope","Roof",["Office","Retail","Industrial","Warehouse","Government","Mixed use"],
  5,7,10,ELEC,"HVAC",2.0,"sf","Low",
  seq=32,life=12,
  ca={"CZ_1A":1.5,"CZ_2A":1.4,"CZ_2B":1.5,"CZ_3A":1.3,"CZ_3B":1.4,
      "CZ_6A":0.5,"CZ_6B":0.4,"CZ_7":0.3,"CZ_8":0.2},
  conf="high",notes="Minimal benefit (or slight penalty) in cold climates. Best in CZ 1-3."),

E("ENV-007","Green roof installation",
  "Install vegetated roof system for thermal mass, evapotranspiration cooling, and stormwater management.",
  "Envelope","Roof",["Office","Government","Education"],
  3,5,8,ELEC,"HVAC",27,"sf","Very high",
  seq=82,life=40,conf="low",
  notes="Primary value is co-benefits: stormwater, urban heat island, biodiversity, aesthetics."),

E("ENV-008","Vestibule / air curtain installation",
  "Add entry vestibule or air curtain at high-traffic doors to reduce infiltration.",
  "Envelope","Infiltration",["Retail","Hospitality","Office","Healthcare","Government"],
  2,3,5,GAS,"Heating",9000,"each","Low",
  seq=28,life=20,
  ca={"CZ_5A":1.3,"CZ_6A":1.5,"CZ_6B":1.5,"CZ_7":1.8,"CZ_8":2.0},
  conf="medium",notes="Most effective in cold climates with high door-opening frequency."),

E("ENV-009","Loading dock door seals and leveler upgrades",
  "Install dock door seals, shelters, and insulated leveler pits at loading docks.",
  "Envelope","Infiltration",["Warehouse","Industrial","Retail"],
  3,5,8,GAS,"Heating",1750,"each","Low",
  seq=25,life=15,conf="high"),

E("ENV-010","Continuous air barrier installation",
  "Install or repair continuous air barrier system to reduce envelope air leakage to <0.25 CFM75/sf.",
  "Envelope","Air sealing",["Office","Multifamily","Education","Government","Healthcare"],
  5,10,15,GAS,"Heating",3.0,"sf","Medium",
  seq=35,life=25,conf="medium",notes="Goes beyond weatherstripping to a full system approach."),

E("ENV-011","Electrochromic (smart) glazing",
  "Install electrochromic glass that tints on demand to reduce solar gain and glare.",
  "Envelope","Windows",["Office","Healthcare","Laboratory","Government"],
  5,8,12,ELEC,"HVAC",85,"sf","Very high",
  seq=72,life=20,conf="low",
  notes="Premium product. Payback 15-25 years on energy alone; value includes glare/comfort."),

E("ENV-012","Fixed exterior shading (louvers, fins, overhangs)",
  "Install fixed or adjustable exterior shading devices on south, east, and west facades.",
  "Envelope","Solar shading",["Office","Healthcare","Education","Government"],
  5,8,12,ELEC,"HVAC",18,"sf","Medium",
  seq=40,life=30,ca={"CZ_1A":1.4,"CZ_2A":1.3,"CZ_2B":1.4,"CZ_3A":1.2},
  conf="medium"),

E("ENV-013","Thermal bridging correction (structural thermal breaks)",
  "Add thermal breaks at structural connections, balcony slabs, and window frames.",
  "Envelope","Thermal bridging",["Office","Multifamily","Education","Government"],
  3,5,8,GAS,"Heating",8,"sf","High",
  seq=42,life=30,ca={"CZ_5A":1.2,"CZ_6A":1.4,"CZ_7":1.6},
  conf="low",notes="Significant in high-rise concrete construction. Also addresses condensation risk."),

E("ENV-014","Below-grade perimeter insulation",
  "Add rigid insulation to foundation walls and below-slab to reduce ground heat loss.",
  "Envelope","Foundation",["Office","Multifamily","Education","Government"],
  3,5,8,GAS,"Heating",6,"sf","Medium",
  seq=37,life=30,cz=["CZ_5A","CZ_5B","CZ_6A","CZ_6B","CZ_7","CZ_8"],
  conf="medium"),

E("ENV-015","Cool wall — high-albedo exterior coating",
  "Apply high-reflectance coating to exterior walls to reduce solar heat gain.",
  "Envelope","Walls",["Office","Retail","Industrial","Warehouse","Government"],
  2,4,6,ELEC,"HVAC",1.50,"sf","Low",
  seq=30,life=10,ca={"CZ_1A":1.5,"CZ_2A":1.4,"CZ_2B":1.5,"CZ_3A":1.3,"CZ_3B":1.4},
  conf="low"),

E("ENV-016","Interior storm window inserts",
  "Install removable interior storm panel inserts on single-pane windows as a low-cost alternative to replacement.",
  "Envelope","Windows",["Office","Multifamily","Education","Government","Worship"],
  4,6,10,GAS,"Heating",30,"sf","Medium",
  seq=35,life=15,
  ca={"CZ_5A":1.2,"CZ_6A":1.4,"CZ_6B":1.4,"CZ_7":1.6},
  conf="medium"),

E("ENV-017","Spray polyurethane foam (SPF) roof insulation",
  "Apply closed-cell SPF directly to roof deck as a seamless insulation and air/vapor barrier.",
  "Envelope","Roof",["Office","Retail","Industrial","Warehouse","Government"],
  8,12,18,GAS,"Heating",4.0,"sf","Medium",
  seq=33,life=20,conf="medium"),

E("ENV-018","Automated interior solar shades",
  "Install motorized interior solar shading that responds to sunlight intensity and occupancy.",
  "Envelope","Solar shading",["Office","Healthcare","Education","Government","Hospitality"],
  5,8,10,ELEC,"HVAC",12,"sf","Medium",
  seq=30,life=12,
  ca={"CZ_1A":1.3,"CZ_2A":1.2,"CZ_2B":1.3,"CZ_3A":1.1,"CZ_3B":1.2},
  conf="medium"),

E("ENV-019","Targeted air sealing with blower door verification",
  "Conduct blower door test to identify major leakage paths and perform targeted sealing.",
  "Envelope","Air sealing",ALL,4,7,10,GAS,"Heating",0.75,"sf","Low",
  seq=26,life=20,conf="high",notes="Blower door guides sealing priorities for best ROI."),

E("ENV-020","Insulated metal panels (IMPs) — wall re-cladding",
  "Replace degraded exterior cladding with insulated metal panels (R-25 to R-40).",
  "Envelope","Walls",["Office","Retail","Industrial","Warehouse"],
  10,15,20,GAS,"Heating",22,"sf","Very high",
  seq=75,life=40,conf="medium",notes="Best opportunity during re-cladding for aesthetic upgrade."),

E("ENV-021","Roof recovery/re-cover with insulation (cover board)",
  "Install rigid insulation cover board over existing roof membrane during routine re-roofing.",
  "Envelope","Roof",ALL,5,8,12,GAS,"Heating",3.5,"sf","Medium",
  seq=32,life=20,conf="high",notes="Low incremental cost when done at time of roof replacement."),

E("ENV-022","Structural insulated panels (SIPs) — gut renovation",
  "Use structural insulated panel construction for walls and roof during major building renovation.",
  "Envelope","Walls",["Office","Multifamily","Education"],
  15,22,30,GAS,"Heating",30,"sf","Very high",
  seq=82,life=40,conf="low",notes="For major renovations only. Approaches passive house performance."),
]

# ============================================================
# CONTROLS / BAS (CTL) — 20 ECMs
# ============================================================
MEASURES += [
E("CTL-001","BAS upgrade / new installation",
  "Install or upgrade building automation system with DDC controllers, sensors, and network backbone.",
  "Controls/BAS","BAS",["Office","Healthcare","Education","Data center","Government","Hospitality",
   "Industrial","Laboratory","Mixed use"],
  10,15,20,ELEC,"HVAC",5.50,"sf","High",
  seq=38,life=15,maint=0.02,minSF=25000,
  conf="high",notes="Enabling measure for most other controls ECMs."),

E("CTL-002","Optimal start/stop scheduling",
  "Program HVAC to start only as early as needed to reach setpoint before occupancy.",
  "Controls/BAS","Scheduling",["Office","Retail","Education","Government","Hospitality"],
  5,7,10,ELEC,"HVAC",2500,"each","Low",
  seq=18,prereq=["CTL-001"],ig="hvac_controls",it="diminishing",
  conf="high",notes="Typically <1 year payback. Often done via BAS reprogramming."),

E("CTL-003","AI/ML-based setpoint optimization",
  "Deploy cloud-based ML platform to continuously optimize HVAC setpoints using occupancy and weather.",
  "Controls/BAS","AI controls",["Office","Healthcare","Data center","Education","Government","Hospitality"],
  8,12,15,ELEC,"HVAC",1.25,"sf","Medium",
  seq=28,prereq=["CTL-001"],maint=0.03,
  conf="medium",notes="SaaS platforms (BrainBox AI, Turntide, Gridium). Ongoing subscription cost."),

E("CTL-004","Fault detection and diagnostics (FDD)",
  "Implement automated FDD to identify stuck dampers, simultaneous heating/cooling, and equipment faults.",
  "Controls/BAS","FDD",["Office","Healthcare","Data center","Education","Government"],
  5,10,15,ELEC,"HVAC",0.35,"sf","Medium",
  seq=25,prereq=["CTL-001"],maint=0.02,
  conf="medium",notes="FDD identifies savings opportunities; savings are realized through follow-up repairs."),

E("CTL-005","Scheduling and setback optimization",
  "Implement unoccupied setbacks, holiday schedules, and night setback for HVAC and lighting.",
  "Controls/BAS","Scheduling",ALL,5,10,15,ELEC,"HVAC",3500,"each","Low",
  seq=15,prereq=["CTL-001"],ig="hvac_controls",it="diminishing",
  conf="high",notes="One of the highest-ROI controls measures. Often <6 month payback."),

E("CTL-006","Demand limiting and load shedding",
  "Implement demand limiting to shed non-critical loads when demand approaches the billing peak.",
  "Controls/BAS","Demand management",ALL,5,10,15,ELEC,"HVAC",15000,"each","Low",
  seq=20,req=["demand_charge"],prereq=["CTL-001"],
  conf="medium",notes="Savings depend heavily on demand charge rate ($/kW). Best at >$10/kW."),

E("CTL-007","Guest room energy management system (GREM)",
  "Install in-room controllers that respond to occupancy to manage HVAC and lighting in guest rooms.",
  "Controls/BAS","Guest room controls",["Hospitality"],
  15,20,25,ELEC,"HVAC",350,"each","Medium",
  seq=28,life=15,conf="high"),

E("CTL-008","Greenhouse/grow room climate controls upgrade",
  "Upgrade climate controls for grow facilities to minimize HVAC energy while maintaining setpoints.",
  "Controls/BAS","Grow room controls",["Industrial"],
  10,15,20,ELEC,"HVAC",3,"sf","Medium",
  seq=30,conf="medium"),

E("CTL-009","Wireless sensor network deployment",
  "Deploy wireless sensors for temperature, CO₂, occupancy, and light to improve HVAC control.",
  "Controls/BAS","Sensors",["Office","Healthcare","Education","Government"],
  5,8,12,ELEC,"HVAC",150,"each","Medium",
  seq=25,life=10,conf="medium",notes="Enables fine-grained zone control without wired retrofit cost."),

E("CTL-010","Predictive maintenance analytics",
  "Deploy analytics platform to predict equipment failures and optimize maintenance timing.",
  "Controls/BAS","Analytics",["Office","Healthcare","Data center","Education","Government"],
  3,5,8,ELEC,"HVAC",0.25,"sf","Medium",
  seq=28,prereq=["CTL-001"],maint=0.02,
  conf="low",notes="Primary value is avoided downtime; energy savings from avoiding degraded operation."),

E("CTL-011","Energy information system (EIS/EMS)",
  "Install energy management system providing real-time dashboards, benchmarking, and alerts.",
  "Controls/BAS","Energy monitoring",ALL,3,5,8,ELEC,"HVAC",0.20,"sf","Medium",
  seq=18,life=10,maint=0.02,
  conf="medium",notes="Visibility drives behavioral and operational changes."),

E("CTL-012","Electricity smart sub-metering",
  "Install interval sub-meters on major loads (HVAC, lighting, process) for granular data.",
  "Controls/BAS","Metering",ALL,2,4,6,ELEC,"Plug loads",1.0,"sf","Medium",
  seq=15,life=15,conf="medium"),

E("CTL-013","Natural gas sub-metering",
  "Install sub-meters on boilers, kitchen, and process gas loads for load disaggregation.",
  "Controls/BAS","Metering",
  ["Office","Healthcare","Education","Hospitality","Industrial","Government"],
  2,4,6,GAS,"Heating",2500,"each","Low",
  seq=15,life=15,conf="medium"),

E("CTL-014","Integrated IBMS platform (Niagara/Tridium)",
  "Deploy open-protocol integrated building management platform unifying HVAC, lighting, and security.",
  "Controls/BAS","Integration",["Office","Healthcare","Data center","Education","Government"],
  10,15,20,ELEC,"HVAC",6,"sf","High",
  seq=42,prereq=["CTL-001"],life=15,maint=0.02,
  conf="medium"),

E("CTL-015","Automated demand response (Auto-DR)",
  "Enable automated demand response participation using OpenADR 2.0 protocol.",
  "Controls/BAS","Demand response",ALL,5,10,15,ELEC,"HVAC",8000,"each","Medium",
  seq=22,prereq=["CTL-001"],
  conf="medium",notes="Enables utility demand response payments in addition to demand charge reduction."),

E("CTL-016","Chiller sequencing and lead/lag controls",
  "Optimize lead/lag chiller sequencing and staging to maximize combined plant COP.",
  "Controls/BAS","Chiller controls",["Office","Healthcare","Data center","Government","Hospitality"],
  5,8,12,ELEC,"HVAC",12000,"each","Low",
  seq=24,prereq=["CTL-001"],conf="high"),

E("CTL-017","Pneumatic-to-DDC terminal unit upgrade",
  "Replace pneumatic actuators and controls on terminal units with direct digital control.",
  "Controls/BAS","Controls upgrade",["Office","Healthcare","Education","Government"],
  8,12,18,ELEC,"HVAC",600,"each","High",
  seq=42,life=20,conf="medium"),

E("CTL-018","Hot water supply temperature reset",
  "Automatically reset hot water supply temperature based on outdoor air temperature.",
  "Controls/BAS","Heating controls",BOILER,4,6,10,GAS,"Heating",4000,"each","Low",
  seq=20,prereq=["CTL-001"],conf="high"),

E("CTL-019","Continuous commissioning (Cx) program",
  "Ongoing BAS monitoring and re-commissioning to maintain optimal building performance over time.",
  "Controls/BAS","Commissioning",["Office","Healthcare","Education","Government","Data center"],
  8,12,18,ELEC,"HVAC",0.30,"sf","Medium",
  seq=22,prereq=["CTL-001"],maint=0.05,
  conf="high",notes="Re-commissioning typically yields 5-15% savings in buildings with BAS drift."),

E("CTL-020","Plug load scheduling and outlet controls",
  "Install programmable outlet strips or networked outlets to shut off inactive equipment after hours.",
  "Controls/BAS","Plug load controls",["Office","Education","Government"],
  8,12,18,ELEC,"Plug loads",1.50,"sf","Low",
  seq=18,life=10,conf="medium"),
]

# ============================================================
# PLUG LOADS (PLG) — 15 ECMs
# ============================================================
MEASURES += [
E("PLG-001","Smart power strips deployment",
  "Deploy smart power strips that cut power to peripheral devices when primary device is off.",
  "Plug loads","Office equipment",["Office","Education","Government"],
  5,8,10,ELEC,"Plug loads",37,"each","Low",
  seq=15,life=10,maint=0.005,conf="high"),

E("PLG-002","Plug load management policy and sub-metering",
  "Implement plug load reduction policy with sub-metering to identify and track high-consumption devices.",
  "Plug loads","Policy",["Office","Education","Government"],
  5,10,15,ELEC,"Plug loads",1.50,"sf","Low",
  seq=12,life=10,conf="medium"),

E("PLG-003","Server virtualization and consolidation",
  "Consolidate physical servers onto fewer virtual machines to reduce IT equipment energy.",
  "Plug loads","IT equipment",["Data center","Office"],
  15,22,30,ELEC,"IT loads",0,"each","Low",
  seq=20,life=5,maint=0.02,conf="high",
  notes="Virtualization ratio of 10:1 typical. Reduces server count and cooling load."),

E("PLG-004","UPS efficiency upgrade",
  "Replace old double-conversion UPS with modern eco-mode or delta-conversion units.",
  "Plug loads","UPS systems",["Data center"],
  3,4,5,ELEC,"UPS/electrical",350,"kVA","High",
  seq=38,life=15,conf="high"),

E("PLG-005","Vending machine occupancy controls",
  "Install occupancy-sensing controls (VendingMiser or similar) on vending machines.",
  "Plug loads","Vending",["Office","Education","Government"],
  35,42,50,ELEC,"Plug loads",75,"each","Low",
  seq=12,life=10,maint=0.005,conf="high"),

E("PLG-006","ENERGY STAR equipment procurement policy",
  "Establish procurement policy requiring ENERGY STAR–rated computers, monitors, and appliances.",
  "Plug loads","Procurement policy",ALL,10,20,30,ELEC,"Plug loads",0.50,"sf","Low",
  seq=12,life=5,conf="medium",notes="No capital cost at time of purchase if applied to replacement cycle."),

E("PLG-007","Advanced power strips (APS) — auto-sensing",
  "Install auto-sensing APS that cuts phantom/standby loads automatically without user action.",
  "Plug loads","Office equipment",["Office","Education","Government"],
  5,10,15,ELEC,"Plug loads",45,"each","Low",
  seq=15,life=10,conf="medium"),

E("PLG-008","Occupancy-based outlet controls",
  "Install occupancy-sensing outlets that de-energize after a period of no occupancy.",
  "Plug loads","Office equipment",["Office","Education","Government"],
  8,12,18,ELEC,"Plug loads",85,"each","Low",
  seq=15,life=10,conf="medium"),

E("PLG-009","Desktop computer power settings management",
  "Enforce aggressive power management settings (sleep/hibernate) across all workstations via GPO.",
  "Plug loads","IT equipment",["Office","Education","Government"],
  5,10,15,ELEC,"Plug loads",0.50,"sf","Low",
  seq=12,life=5,conf="medium",notes="Zero capital cost. Can be implemented via IT Group Policy."),

E("PLG-010","High-efficiency commercial kitchen equipment",
  "Replace gas range, fryer, and oven with ENERGY STAR–rated or induction cooking equipment.",
  "Plug loads","Kitchen equipment",["Restaurant","Hospitality","Healthcare","Education"],
  10,20,30,ELEC,"Process",3500,"each","Medium",
  seq=32,life=12,conf="medium"),

E("PLG-011","Break room and copy room equipment management",
  "Add timers or smart plugs to break room appliances, microwave, and copiers for after-hours shutoff.",
  "Plug loads","Break room",["Office","Education","Government"],
  10,15,20,ELEC,"Plug loads",55,"each","Low",
  seq=12,life=10,conf="medium"),

E("PLG-012","Vending miser / drink refrigerator setback controls",
  "Add occupancy-controlled setback to drink refrigerators and vending machines in low-traffic areas.",
  "Plug loads","Refrigeration",["Office","Education","Government","Healthcare"],
  30,40,50,ELEC,"Plug loads",90,"each","Low",
  seq=12,life=10,conf="high"),

E("PLG-013","Medical equipment standby power management",
  "Implement protocol to power down imaging, lab, and diagnostic equipment in standby modes.",
  "Plug loads","Medical equipment",["Healthcare","Laboratory"],
  5,10,15,ELEC,"Plug loads",0,"each","Low",
  seq=18,life=5,conf="low",notes="Requires clinical workflow review. Savings are behavioral."),

E("PLG-014","Electronic display and digital signage management",
  "Install timers and occupancy controls on digital signage and display screens.",
  "Plug loads","Displays",["Retail","Office","Hospitality","Transit"],
  20,30,40,ELEC,"Plug loads",120,"each","Low",
  seq=15,life=10,conf="medium"),

E("PLG-015","High-efficiency UPS with economy mode",
  "Upgrade UPS to units with >95% efficiency economy mode for non-critical circuits.",
  "Plug loads","UPS systems",["Data center","Office"],
  2,4,6,ELEC,"UPS/electrical",250,"kVA","Medium",
  seq=30,life=15,conf="high"),
]

# ============================================================
# RENEWABLES (REN) — 18 ECMs
# ============================================================
MEASURES += [
E("REN-001","Rooftop solar PV",
  "Install rooftop photovoltaic system on suitable flat or sloped roofs.",
  "Renewables","Solar PV",ALL,20,30,40,ELEC,"Electricity",3.25,"Wdc","High",
  seq=80,life=25,maint=0.005,ira=True,ira_pct=0.30,rebate=True,rebate_pu=0.10,mv="A",
  conf="high",notes="IRA 30% ITC. Net metering rules vary by state and utility."),

E("REN-002","Carport solar PV",
  "Install solar PV canopy over parking lots providing power and shaded parking.",
  "Renewables","Solar PV",["Office","Retail","Education","Government","Healthcare"],
  15,25,30,ELEC,"Electricity",4.25,"Wdc","High",
  seq=82,life=25,maint=0.005,ira=True,ira_pct=0.30,mv="A",
  conf="high",notes="Higher cost than rooftop (~$0.75-1.00/Wdc premium) but valuable for EV charging."),

E("REN-003","On-site battery energy storage (BESS)",
  "Install lithium-ion battery storage to shift solar generation and reduce demand charges.",
  "Renewables","Storage",ALL,10,20,30,ELEC,"Electricity",600,"kWh","Very high",
  seq=84,life=15,maint=0.01,ira=True,ira_pct=0.30,mv="A",
  ig="storage",it="additive",
  conf="medium",notes="Best economics with high demand charges (>$12/kW). Pairs well with solar."),

E("REN-004","Off-site renewable PPA / VPPA",
  "Procure offsite renewable energy through a virtual power purchase agreement.",
  "Renewables","Offsite procurement",ALL,0,0,0,ELEC,"Electricity",0,"each","Low",
  seq=76,life=15,maint=0.0,mv="A",
  conf="high",notes="Addresses Scope 2 market-based emissions. No capital. See Impact PPA Agent."),

E("REN-005","Solar thermal domestic hot water",
  "Install flat-plate or evacuated-tube solar thermal collectors for DHW preheating.",
  "Renewables","Solar thermal",["Hospitality","Healthcare","Multifamily","Education"],
  30,45,60,GAS,"DHW",150,"sf","Medium",
  seq=72,life=20,ca={"CZ_1A":1.3,"CZ_2A":1.2,"CZ_2B":1.3,"CZ_3A":1.1,"CZ_3B":1.2},
  conf="medium"),

E("REN-006","Small on-site wind turbine",
  "Install small wind turbine(s) at sites with adequate wind resource (>5 m/s average).",
  "Renewables","Wind",["Industrial","Warehouse","Education","Government"],
  5,12,20,ELEC,"Electricity",5000,"kW","High",
  seq=85,life=20,ira=True,ira_pct=0.30,mv="A",
  conf="low",notes="Site-specific wind assessment required. Rarely cost-effective in urban areas."),

E("REN-007","EV charging infrastructure (EVSE)",
  "Install Level 2 and DC fast charge EV stations to support fleet and occupant electrification.",
  "Renewables","EV charging",["Office","Retail","Government","Multifamily"],
  0,0,0,ELEC,"Electricity",6000,"each","Very high",
  seq=78,life=15,ira=True,ira_pct=0.30,maint=0.02,
  conf="medium",notes="No energy savings. Strategic infrastructure for fleet electrification."),

E("REN-008","Building-integrated PV (BIPV) — façade",
  "Integrate photovoltaic panels into building envelope (spandrel, curtain wall, or shading fins).",
  "Renewables","Solar PV",["Office","Healthcare","Government"],
  10,18,25,ELEC,"Electricity",6.50,"Wdc","Very high",
  seq=84,life=25,ira=True,ira_pct=0.30,mv="A",
  conf="low",notes="High $/Wdc due to architectural integration. Dual-use as envelope."),

E("REN-009","Community solar subscription",
  "Subscribe to a community solar project to receive bill credits without on-site installation.",
  "Renewables","Offsite procurement",ALL,0,0,0,ELEC,"Electricity",0,"each","Low",
  seq=76,life=10,maint=0.0,
  conf="high",notes="No capital cost. Typically 5-10% discount on subscribed generation."),

E("REN-010","Green power procurement (RECs)",
  "Purchase renewable energy certificates (RECs) to match electricity consumption with renewables.",
  "Renewables","Offsite procurement",ALL,0,0,0,ELEC,"Electricity",0,"each","Low",
  seq=74,life=1,maint=0.0,
  conf="high",notes="Addresses Scope 2 market-based emissions. Lowest cost RE option."),

E("REN-011","Natural gas microturbine CHP",
  "Install microturbine for on-site cogeneration of electricity and heat.",
  "Renewables","Distributed generation",["Healthcare","Data center","Industrial","Government"],
  15,22,30,GAS,"Electricity",2200,"kW","High",
  seq=88,life=15,conf="medium"),

E("REN-012","Microgrid with islanding capability",
  "Design and install a microgrid with generation, storage, and automatic transfer for resilience.",
  "Renewables","Microgrid",["Healthcare","Data center","Industrial","Government"],
  0,0,0,ELEC,"Electricity",1000,"kW","Very high",
  seq=92,life=20,ira=True,ira_pct=0.30,maint=0.02,
  conf="low",notes="Primary value is resilience. Energy savings from optimized dispatch."),

E("REN-013","Small wind turbine — urban/campus",
  "Install vertical-axis or low-speed horizontal-axis wind turbines on campus or roof.",
  "Renewables","Wind",["Education","Government","Industrial"],
  3,8,15,ELEC,"Electricity",6500,"kW","High",
  seq=86,life=20,ira=True,ira_pct=0.30,conf="low",
  notes="Feasibility highly site-dependent. Rarely cost-effective in urban environments."),

E("REN-014","Hydrogen fuel cell stationary power",
  "Install PEM or phosphoric acid fuel cell for continuous baseload on-site generation.",
  "Renewables","Fuel cell",["Data center","Healthcare","Government"],
  20,28,35,GAS,"Electricity",8000,"kW","Very high",
  seq=95,life=10,ira=True,ira_pct=0.30,maint=0.04,
  conf="low"),

E("REN-015","Solar hot water — large commercial",
  "Install large-scale solar thermal array (>500 sf) for commercial DHW or process heat.",
  "Renewables","Solar thermal",["Hospitality","Healthcare","Multifamily","Education"],
  25,40,55,GAS,"DHW",125,"sf","Medium",
  seq=70,life=20,ira=True,ira_pct=0.30,
  ca={"CZ_1A":1.3,"CZ_2A":1.2,"CZ_2B":1.3,"CZ_3B":1.2},
  conf="medium"),

E("REN-016","Floating solar PV (retention pond)",
  "Install floating solar PV array on retention pond or water feature.",
  "Renewables","Solar PV",["Industrial","Office","Government"],
  15,22,30,ELEC,"Electricity",3.50,"Wdc","High",
  seq=84,life=25,ira=True,ira_pct=0.30,mv="A",
  conf="low",notes="Additional benefit: reduces evaporation. Higher performance (cooler panels)."),

E("REN-017","Agrivoltaics / dual-use solar on campus land",
  "Install ground-mounted solar PV on campus green space with compatible land use underneath.",
  "Renewables","Solar PV",["Education","Government","Industrial"],
  15,22,30,ELEC,"Electricity",3.00,"Wdc","High",
  seq=85,life=25,ira=True,ira_pct=0.30,mv="A",
  conf="medium"),

E("REN-018","Solar thermal integrated with HVAC (PVT)",
  "Install photovoltaic-thermal (PVT) hybrid panels providing both power and low-grade heat for HVAC.",
  "Renewables","Solar thermal",["Office","Healthcare","Education","Government"],
  12,18,25,ELEC,"HVAC",5.0,"Wdc","High",
  seq=82,life=25,ira=True,ira_pct=0.30,conf="low"),
]

# ============================================================
# PROCESS / INDUSTRIAL (PRC) — 18 ECMs
# ============================================================
MEASURES += [
E("PRC-001","Process heat recovery",
  "Install heat exchanger to recover waste heat from process exhausts, cooling water, or flue gas.",
  "Process/industrial","Heat recovery",["Industrial"],
  10,18,25,GAS,"Process",200000,"each","High",
  seq=50,life=20,conf="medium"),

E("PRC-002","Kiln/furnace insulation upgrade",
  "Add high-temperature insulation to kilns, furnaces, and ovens to reduce heat loss.",
  "Process/industrial","Industrial thermal",["Industrial"],
  8,12,15,GAS,"Process",50000,"each","Medium",
  seq=45,life=15,conf="medium"),

E("PRC-003","Waste heat to power (ORC system)",
  "Install organic Rankine cycle system to convert waste heat to electricity.",
  "Process/industrial","Waste heat",["Industrial"],
  10,15,20,GAS,"Process",3500,"kW","Very high",
  seq=80,life=20,conf="low",notes="Requires high-temperature waste stream (>200°C). Site-specific."),

E("PRC-004","Process electrification (fuel switching)",
  "Convert gas-fired process equipment to electric equivalents (heat pumps, induction, resistance).",
  "Process/industrial","Electrification",["Industrial"],
  30,40,50,ELEC,"Process",150,"kW","Very high",
  seq=78,life=20,ira=True,ira_pct=0.30,conf="low",
  notes="Economics depend on local electricity vs gas price ratio. Feasibility is process-specific."),

E("PRC-005","Batch scheduling and load shifting",
  "Reschedule high-energy batch processes to off-peak hours to reduce demand charges.",
  "Process/industrial","Operations",["Industrial"],
  5,8,10,ELEC,"Process",0,"each","Low",
  seq=20,life=5,maint=0.0,conf="medium",notes="No capital cost. Operational change only."),

E("PRC-006","Laundry system heat recovery",
  "Install heat recovery on commercial laundry drain water to preheat incoming cold water.",
  "Process/industrial","Laundry",["Hospitality","Healthcare"],
  15,20,25,GAS,"Process",30000,"each","Medium",
  seq=42,life=15,conf="medium"),

E("PRC-007","Industrial refrigeration optimization",
  "Optimize compressor staging, condensing pressure, and defrost cycles in industrial refrigeration.",
  "Process/industrial","Refrigeration",["Industrial"],
  10,15,20,ELEC,"Refrigeration",0,"each","Medium",
  seq=42,life=15,conf="medium"),

E("PRC-008","Furnace/oven door seals and gaskets",
  "Replace degraded door seals and refractory on furnaces and ovens to reduce heat loss.",
  "Process/industrial","Industrial thermal",["Industrial"],
  3,6,10,GAS,"Process",5000,"each","Low",
  seq=20,life=5,maint=0.0,conf="high",notes="Quick win. Inspect annually."),

E("PRC-009","Process cooling water optimization",
  "Optimize process cooling tower approach, water treatment, and pump controls.",
  "Process/industrial","Process cooling",["Industrial"],
  5,10,15,ELEC,"Process",20000,"each","Medium",
  seq=40,life=15,conf="medium"),

E("PRC-010","Paint spray booth heat recovery",
  "Recover heat from paint spray booth exhaust to preheat makeup air.",
  "Process/industrial","Heat recovery",["Industrial"],
  10,15,20,GAS,"Process",35000,"each","Medium",
  seq=45,life=15,conf="medium"),

E("PRC-011","Replace compressed air with blowers (low-pressure)",
  "Substitute compressed air tools with dedicated blowers where <15 psig is sufficient.",
  "Process/industrial","Compressed air",["Industrial"],
  50,65,80,ELEC,"Compressed air",10000,"each","Medium",
  seq=25,conf="high",notes="Compressed air is ~8x more expensive than equivalent blower power."),

E("PRC-012","Industrial heat pump for low-grade process heat",
  "Use industrial heat pump to supply 60-120°C process heat from waste or ambient sources.",
  "Process/industrial","Electrification",["Industrial"],
  20,30,40,ELEC,"Process",600,"kW","High",
  seq=70,life=20,ira=True,ira_pct=0.30,conf="medium"),

E("PRC-013","Conveyor oven heat recovery",
  "Install heat exchanger on conveyor oven exhaust to recover heat for space or water heating.",
  "Process/industrial","Heat recovery",["Industrial"],
  8,12,18,GAS,"Process",25000,"each","Medium",
  seq=45,life=15,conf="medium"),

E("PRC-014","Injection molding machine efficiency upgrade",
  "Replace hydraulic injection molding machines with servo-electric or hybrid models.",
  "Process/industrial","Industrial motors",["Industrial"],
  30,45,60,ELEC,"Process",80000,"each","High",
  seq=55,life=15,conf="medium"),

E("PRC-015","Steam condensate polishing and return system",
  "Upgrade condensate return system to recover and return >90% of steam condensate.",
  "Process/industrial","Steam",["Industrial","Healthcare"],
  8,12,15,GAS,"Steam",40000,"each","Medium",
  seq=32,life=20,conf="medium"),

E("PRC-016","Waste heat recovery from dryers",
  "Install heat exchanger on dryer exhaust to recapture heat for space heating or process preheating.",
  "Process/industrial","Heat recovery",["Industrial","Hospitality","Healthcare"],
  10,15,20,GAS,"Process",20000,"each","Medium",
  seq=42,life=15,conf="medium"),

E("PRC-017","Chemical process energy optimization",
  "Optimize reaction conditions, mixing, and separation processes to reduce energy per unit output.",
  "Process/industrial","Process optimization",["Industrial","Laboratory"],
  5,10,15,ELEC,"Process",0,"each","Medium",
  seq=55,life=5,maint=0.0,conf="low",notes="Requires process engineering analysis. Highly site-specific."),

E("PRC-018","Electrostatic precipitator and baghouse efficiency",
  "Upgrade air pollution control equipment controls and seals to reduce fan and heating energy.",
  "Process/industrial","Industrial motors",["Industrial"],
  5,8,12,ELEC,"Process",15000,"each","Medium",
  seq=50,life=15,conf="low"),
]

# ============================================================
# WATER / DHW (WTR) — 16 ECMs
# ============================================================
MEASURES += [
E("WTR-001","Low-flow plumbing fixtures",
  "Replace faucets, toilets, showerheads with WaterSense-labeled low-flow fixtures.",
  "Water/DHW","Fixtures",
  ["Office","Retail","Healthcare","Education","Hospitality","Multifamily",
   "Government","Laboratory","Grocery","Restaurant","Worship","Mixed use"],
  15,20,25,GAS,"DHW",175,"each","Low",
  seq=18,life=15,maint=0.005,rebate=True,rebate_pu=25.0,
  conf="high",notes="Reduces both water cost and water heating energy."),

E("WTR-002","Cooling tower water optimization",
  "Increase cooling tower cycles of concentration and optimize blowdown, biocide, and scale control.",
  "Water/DHW","Cooling tower",["Office","Healthcare","Data center","Industrial","Government"],
  5,8,10,ELEC,"HVAC",12000,"each","Low",
  seq=22,life=10,conf="high"),

E("WTR-003","Steam condensate return system",
  "Improve steam condensate recovery to reduce boiler makeup water and fuel consumption.",
  "Water/DHW","Steam",["Industrial","Healthcare","Hospitality"],
  8,12,15,GAS,"Steam",55000,"each","Medium",
  seq=30,life=20,conf="high"),

E("WTR-004","DHW recirculation pump controls",
  "Install time-clock or demand-based controls on DHW recirculation pumps.",
  "Water/DHW","DHW distribution",["Hospitality","Multifamily","Healthcare"],
  5,10,15,ELEC,"DHW",2500,"each","Low",
  seq=18,life=10,conf="high"),

E("WTR-005","Rainwater harvesting for cooling tower makeup",
  "Collect and treat rainwater from roof drains to supplement cooling tower makeup water.",
  "Water/DHW","Water recycling",["Office","Government","Education"],
  10,20,30,ELEC,"HVAC",60000,"each","High",
  seq=65,life=25,conf="low",notes="Savings depend on cooling tower size and local rainfall."),

E("WTR-006","Hot water pipe insulation",
  "Add fiberglass or foam insulation to domestic hot water supply and return piping.",
  "Water/DHW","DHW distribution",ALL,3,5,8,GAS,"DHW",12,"lf","Low",
  seq=20,life=20,conf="high"),

E("WTR-007","Tankless/demand hot water system",
  "Replace storage water heater with condensing tankless unit to eliminate standby losses.",
  "Water/DHW","DHW generation",["Office","Multifamily","Hospitality","Healthcare"],
  15,20,25,GAS,"DHW",2500,"each","Medium",
  seq=40,life=20,conf="medium"),

E("WTR-008","High-efficiency commercial washer",
  "Replace conventional commercial washer with ENERGY STAR front-load or ozone wash unit.",
  "Water/DHW","Laundry",["Hospitality","Healthcare","Multifamily"],
  20,28,35,ELEC,"Process",8000,"each","Medium",
  seq=35,life=12,conf="medium"),

E("WTR-009","Drain water heat recovery (DWHR)",
  "Install drainwater heat recovery unit on shower and laundry drains to preheat cold water.",
  "Water/DHW","Heat recovery",["Hospitality","Healthcare","Multifamily"],
  20,30,40,GAS,"DHW",1200,"each","Medium",
  seq=42,life=25,conf="medium"),

E("WTR-010","Water sub-metering for leak detection",
  "Install water sub-meters at major use points to identify and prioritize leak detection.",
  "Water/DHW","Metering",ALL,5,10,15,GAS,"DHW",1500,"each","Low",
  seq=15,life=15,conf="medium"),

E("WTR-011","High-efficiency commercial dishwasher",
  "Replace conveyor or door-type dishwasher with ENERGY STAR–rated high-temperature unit.",
  "Water/DHW","Kitchen",["Restaurant","Hospitality","Healthcare","Education"],
  20,28,35,ELEC,"Process",12000,"each","Medium",
  seq=30,life=12,conf="medium"),

E("WTR-012","Cooling tower blowdown reduction and drift eliminators",
  "Improve drift eliminators and optimize blowdown rate to reduce water and chemical consumption.",
  "Water/DHW","Cooling tower",["Office","Healthcare","Data center","Industrial","Government"],
  5,8,10,ELEC,"HVAC",8000,"each","Low",
  seq=22,life=10,conf="high"),

E("WTR-013","DHW recirculation loop insulation and optimization",
  "Insulate DHW recirculation loop and optimize pump scheduling to reduce heat loss.",
  "Water/DHW","DHW distribution",["Hospitality","Multifamily","Healthcare"],
  5,8,12,GAS,"DHW",4500,"each","Low",
  seq=22,life=20,conf="high"),

E("WTR-014","Solar thermal DHW preheat (supplemental)",
  "Add solar thermal preheat loop to existing DHW system for supplemental heating.",
  "Water/DHW","Solar thermal",["Hospitality","Multifamily","Healthcare"],
  20,30,40,GAS,"DHW",135,"sf","Medium",
  seq=50,life=20,ira=True,ira_pct=0.30,
  ca={"CZ_1A":1.4,"CZ_2A":1.3,"CZ_2B":1.4,"CZ_3A":1.2,"CZ_3B":1.3},
  conf="medium"),

E("WTR-015","Irrigation system controls upgrade",
  "Replace time-clock irrigation with weather-based smart controllers and flow sensors.",
  "Water/DHW","Site irrigation",["Office","Education","Government","Healthcare"],
  20,30,40,ELEC,"Other",3500,"each","Low",
  seq=18,life=10,conf="medium",notes="Reduces water cost; indirect reduction in pumping energy."),

E("WTR-016","Gray water and condensate reuse system",
  "Collect and treat HVAC condensate and gray water for cooling tower makeup or irrigation.",
  "Water/DHW","Water recycling",["Office","Data center","Industrial","Government"],
  10,18,25,ELEC,"HVAC",45000,"each","High",
  seq=68,life=20,conf="low"),
]

# ============================================================
# MOTORS & DRIVES (MTR) — 15 ECMs
# ============================================================
MEASURES += [
E("MTR-001","Premium efficiency motor replacement",
  "Replace standard-efficiency NEMA B motors with NEMA Premium or IE3/IE4 motors at failure.",
  "Motors & drives","Motor upgrades",["Industrial","Warehouse","Transit"],
  3,5,8,ELEC,"Motors",1250,"each","Medium",
  seq=45,life=20,rebate=True,rebate_pu=50.0,
  conf="high",notes="Best economics at time of motor failure. Premature replacement rarely justified."),

E("MTR-002","VFD on non-HVAC pumps and fans",
  "Add variable frequency drives on cooling water, process pumps, and industrial fans.",
  "Motors & drives","VFDs",["Industrial","Warehouse","Transit","Data center"],
  20,25,30,ELEC,"Motors",300,"hp","Medium",
  seq=42,life=15,rebate=True,rebate_pu=50.0,
  conf="high"),

E("MTR-003","Elevator modernization",
  "Upgrade elevator controls, drives, and cab lighting with regenerative drives and LED.",
  "Motors & drives","Elevators",
  ["Office","Healthcare","Hospitality","Multifamily","Government"],
  20,30,40,ELEC,"Motors",125000,"each","High",
  seq=55,life=20,conf="medium",notes="Regenerative drives can return up to 30% of energy to grid."),

E("MTR-004","Escalator standby controls",
  "Install presence-sensing controls to slow or stop escalators when unoccupied.",
  "Motors & drives","Escalators",["Retail","Transit"],
  15,20,25,ELEC,"Motors",10000,"each","Low",
  seq=22,life=10,conf="high"),

E("MTR-005","Conveyor system optimization",
  "Add VFDs and zone-controls to conveyor systems to match speed to throughput.",
  "Motors & drives","Conveyors",["Industrial","Warehouse"],
  10,15,20,ELEC,"Motors",30000,"each","Medium",
  seq=45,life=15,conf="medium"),

E("MTR-006","Transit traction power regeneration",
  "Install wayside energy storage or regenerative inverters to recover braking energy.",
  "Motors & drives","Traction power",["Transit"],
  10,15,20,ELEC,"Motors",1500000,"each","Very high",
  seq=85,life=20,conf="medium"),

E("MTR-007","Right-sizing of oversized motors",
  "Replace oversized motors running below 60% load with correctly sized units.",
  "Motors & drives","Motor upgrades",["Industrial","Warehouse"],
  5,8,12,ELEC,"Motors",1500,"each","Medium",
  seq=45,life=20,conf="medium",notes="Motors running below 50% load have poor power factor and efficiency."),

E("MTR-008","Power factor correction (capacitor banks)",
  "Install capacitor banks to correct low power factor and reduce reactive power demand charges.",
  "Motors & drives","Power quality",["Industrial","Warehouse"],
  5,8,12,ELEC,"Motors",15000,"each","Medium",
  seq=40,life=20,conf="high",notes="Only applicable where utility charges for reactive demand."),

E("MTR-009","Soft starters on constant-speed motor loads",
  "Install soft starters to reduce inrush current and extend motor life.",
  "Motors & drives","Motor controls",["Industrial","Warehouse"],
  2,4,6,ELEC,"Motors",1200,"each","Medium",
  seq=42,life=15,conf="medium",notes="Energy savings modest; main benefit is demand reduction and motor longevity."),

E("MTR-010","High-efficiency belt drives (synchronous/cogged)",
  "Replace standard V-belt drives with cogged or synchronous belt drives.",
  "Motors & drives","Power transmission",["Industrial","Warehouse"],
  2,4,6,ELEC,"Motors",350,"each","Low",
  seq=38,life=10,conf="high",notes="2-4% efficiency gain. Very short payback."),

E("MTR-011","Pump impeller trim or replacement",
  "Trim pump impeller to match actual system head/flow requirements.",
  "Motors & drives","Pumps",["Office","Healthcare","Data center","Industrial"],
  5,8,12,ELEC,"Motors",3500,"each","Medium",
  seq=42,life=10,conf="high",notes="More energy-efficient than throttling with control valves."),

E("MTR-012","Fan blade replacement (high-efficiency airfoil)",
  "Replace flat-plate fan blades with airfoil-section blades for improved efficiency.",
  "Motors & drives","Fans",["Office","Healthcare","Education","Industrial"],
  5,8,12,ELEC,"Motors",5000,"each","Medium",
  seq=42,life=15,conf="medium"),

E("MTR-013","Irrigation pump VFD installation",
  "Add VFD to irrigation system pumps to match pump speed to irrigation zone demand.",
  "Motors & drives","Pumps",["Office","Education","Government","Healthcare"],
  15,22,30,ELEC,"Motors",3500,"each","Medium",
  seq=45,life=15,conf="medium"),

E("MTR-014","Gearbox efficiency upgrade",
  "Replace worn or inefficient gearboxes with direct-drive or high-efficiency gear units.",
  "Motors & drives","Power transmission",["Industrial"],
  3,5,8,ELEC,"Motors",8000,"each","Medium",
  seq=52,life=20,conf="medium"),

E("MTR-015","Servo drive and regenerative braking",
  "Install servo drives with regenerative braking to recover kinetic energy in cyclical processes.",
  "Motors & drives","Motor controls",["Industrial"],
  10,15,20,ELEC,"Motors",12000,"each","Medium",
  seq=55,life=15,conf="medium"),
]

# ============================================================
# REFRIGERATION (REF) — 14 ECMs
# ============================================================
MEASURES += [
E("REF-001","High-efficiency refrigerated display cases",
  "Replace standard-efficiency display cases with ENERGY STAR–rated LED-lit units.",
  "Refrigeration","Display cases",["Retail","Grocery"],
  15,20,25,ELEC,"Refrigeration",5500,"each","High",
  seq=45,life=15,rebate=True,rebate_pu=200.0,conf="high"),

E("REF-002","EC (electronically commutated) motors on walk-ins",
  "Replace shaded-pole evaporator fan motors in walk-in coolers/freezers with EC motors.",
  "Refrigeration","Walk-in coolers",["Retail","Grocery","Hospitality","Healthcare"],
  25,30,35,ELEC,"Refrigeration",350,"each","Medium",
  seq=25,life=15,rebate=True,rebate_pu=50.0,conf="high"),

E("REF-003","Anti-sweat heater controls",
  "Install humidity-sensing controls on display case anti-sweat heaters.",
  "Refrigeration","Display cases",["Retail","Grocery"],
  50,60,70,ELEC,"Refrigeration",200,"each","Low",
  seq=20,life=12,rebate=True,rebate_pu=30.0,conf="high"),

E("REF-004","Floating head pressure controls",
  "Allow condensing pressure to float with ambient conditions rather than fixed setpoint.",
  "Refrigeration","Refrigeration plant",["Retail","Grocery","Industrial"],
  8,12,15,ELEC,"Refrigeration",10000,"each","Low",
  seq=25,life=15,conf="high"),

E("REF-005","Walk-in door closers and strip curtains",
  "Install automatic door closers and strip curtain on walk-in cooler/freezer openings.",
  "Refrigeration","Walk-in coolers",["Retail","Grocery","Hospitality"],
  5,7,10,ELEC,"Refrigeration",300,"each","Low",
  seq=18,life=10,conf="high"),

E("REF-006","CO₂ transcritical refrigeration conversion",
  "Replace conventional HFC refrigeration rack with CO₂ transcritical system.",
  "Refrigeration","Refrigerants",["Grocery","Industrial"],
  10,15,20,ELEC,"Refrigeration",350000,"each","Very high",
  seq=85,life=20,conf="medium",notes="Primary benefit: HFC elimination. Energy savings secondary."),

E("REF-007","LED lighting in refrigerated display cases",
  "Replace fluorescent lamps inside refrigerated cases with LED strips.",
  "Refrigeration","Display cases",["Retail","Grocery"],
  40,50,60,ELEC,"Refrigeration",55,"fixture","Low",
  seq=15,life=15,maint=0.005,rebate=True,rebate_pu=15.0,
  ig="ref_cases",it="additive",conf="high",
  notes="Also reduces refrigeration load: less heat from lamps. Stack with REF-001."),

E("REF-008","Refrigeration rack controller upgrade",
  "Replace proprietary rack controllers with modern open-protocol units with advanced optimization.",
  "Refrigeration","Refrigeration plant",["Retail","Grocery","Industrial"],
  5,10,15,ELEC,"Refrigeration",18000,"each","Medium",
  seq=32,life=15,conf="medium"),

E("REF-009","Night curtains for open refrigerated cases",
  "Install insulating night curtains that close over open display cases during unoccupied hours.",
  "Refrigeration","Display cases",["Retail","Grocery"],
  10,15,20,ELEC,"Refrigeration",180,"each","Low",
  seq=18,life=10,conf="high"),

E("REF-010","Hot gas defrost conversion",
  "Replace electric resistance defrost with hot gas defrost on refrigerated cases.",
  "Refrigeration","Defrost",["Retail","Grocery","Industrial"],
  20,30,40,ELEC,"Refrigeration",3500,"each","Medium",
  seq=32,life=15,conf="high"),

E("REF-011","Parallel compression refrigeration system",
  "Add parallel compression stage to conventional rack to improve part-load efficiency.",
  "Refrigeration","Refrigeration plant",["Grocery","Industrial"],
  8,12,16,ELEC,"Refrigeration",80000,"each","High",
  seq=65,life=20,conf="medium"),

E("REF-012","Natural refrigerant conversion (NH₃ or CO₂)",
  "Replace HFC refrigerant system with ammonia (industrial) or CO₂ (commercial) system.",
  "Refrigeration","Refrigerants",["Industrial","Grocery"],
  5,10,15,ELEC,"Refrigeration",250000,"each","Very high",
  seq=82,life=25,conf="medium",notes="Primary driver is phasedown of HFCs under AIM Act."),

E("REF-013","Refrigeration liquid subcooling",
  "Add liquid subcooling to refrigeration system to increase refrigerating effect.",
  "Refrigeration","Refrigeration plant",["Retail","Grocery","Industrial"],
  5,8,12,ELEC,"Refrigeration",12000,"each","Medium",
  seq=35,life=15,conf="medium"),

E("REF-014","Condenser coil cleaning and maintenance program",
  "Establish quarterly condenser coil cleaning program to maintain heat exchange efficiency.",
  "Refrigeration","O&M",
  ["Retail","Grocery","Hospitality","Healthcare","Industrial"],
  3,5,8,ELEC,"Refrigeration",1500,"each","Low",
  seq=18,life=3,maint=0.0,conf="high",notes="Dirty condensers raise head pressure 10-20%."),
]

# ============================================================
# COMPRESSED AIR (CMP) — 10 ECMs
# ============================================================
MEASURES += [
E("CMP-001","Compressed air leak survey and repair",
  "Conduct ultrasonic leak survey and repair identified leaks throughout distribution system.",
  "Compressed air","Leak management",["Industrial"],
  15,20,25,ELEC,"Compressed air",12500,"each","Low",
  seq=18,life=2,maint=0.0,
  conf="high",notes="Re-survey every 1-2 years. 15-30% of compressor capacity typically lost to leaks."),

E("CMP-002","Variable speed drive (VSD) compressor upgrade",
  "Replace fixed-speed compressor with variable speed drive compressor sized for load profile.",
  "Compressed air","Compressors",["Industrial"],
  20,25,30,ELEC,"Compressed air",32000,"each","Medium",
  seq=45,life=15,rebate=True,rebate_pu=50.0,conf="high"),

E("CMP-003","System pressure optimization",
  "Reduce system pressure to minimum required level (1 psig reduction ≈ 0.5% energy savings).",
  "Compressed air","Controls",["Industrial"],
  5,8,12,ELEC,"Compressed air",12000,"each","Low",
  seq=22,life=15,conf="high"),

E("CMP-004","Compressed air system right-sizing and storage",
  "Right-size compressor fleet and add storage receiver to reduce cycling and improve efficiency.",
  "Compressed air","System design",["Industrial"],
  10,15,20,ELEC,"Compressed air",30000,"each","Medium",
  seq=42,life=20,conf="medium"),

E("CMP-005","Replace compressed air with blowers/vacuum",
  "Substitute low-pressure compressed air applications with dedicated blowers or vacuum pumps.",
  "Compressed air","System design",["Industrial"],
  50,65,80,ELEC,"Compressed air",12000,"each","Medium",
  seq=28,life=15,conf="high",notes="Blower pressure typically <10 psig vs 100+ psig for compressed air."),

E("CMP-006","Heat recovery from air compressors",
  "Capture heat from compressor aftercooler to supply space heating or process water heating.",
  "Compressed air","Heat recovery",["Industrial"],
  10,15,20,GAS,"Heating",15000,"each","Medium",
  seq=32,life=15,conf="medium",notes="Up to 90% of compressor input power is recoverable as heat."),

E("CMP-007","Cycling refrigerated air dryer upgrade",
  "Replace non-cycling refrigerated dryer with cycling unit that de-energizes under low load.",
  "Compressed air","Dryers",["Industrial"],
  30,40,50,ELEC,"Compressed air",8000,"each","Medium",
  seq=35,life=15,conf="high"),

E("CMP-008","Air demand regulation (ADR) controls",
  "Install flow controllers at point-of-use to stabilize system pressure and reduce demand.",
  "Compressed air","Controls",["Industrial"],
  10,15,20,ELEC,"Compressed air",18000,"each","Medium",
  seq=28,life=15,conf="medium"),

E("CMP-009","Compressor room ventilation and cooling improvement",
  "Improve compressor room ventilation to supply cooler inlet air and extend equipment life.",
  "Compressed air","O&M",["Industrial"],
  2,4,6,ELEC,"Compressed air",3500,"each","Low",
  seq=22,life=15,conf="medium",notes="1°F reduction in inlet air = 0.5% compressor efficiency gain."),

E("CMP-010","Ultrasonic leak detection program (ongoing)",
  "Establish formal annual ultrasonic leak survey and repair program with tracking.",
  "Compressed air","Leak management",["Industrial"],
  5,8,12,ELEC,"Compressed air",5000,"each","Low",
  seq=18,life=1,maint=0.0,
  conf="high",notes="Ongoing program beyond initial survey. Best practice for sustained savings."),
]

# ============================================================
# CHP / COGENERATION (CHP) — 8 ECMs
# ============================================================
MEASURES += [
E("CHP-001","Natural gas CHP system (>1 MW)",
  "Install natural gas reciprocating engine or combustion turbine CHP for baseload facilities.",
  "CHP/cogen","CHP systems",["Healthcare","Industrial","Education","Government"],
  25,30,35,GAS,"Electricity",2200,"kW","Very high",
  seq=88,life=20,maint=0.04,minSF=100000,
  conf="medium",notes="Best for 24/7 facilities with large thermal load. Thermal-to-electric ratio matters."),

E("CHP-002","Micro-CHP / fuel cell CHP (<250 kW)",
  "Install phosphoric acid or PEM fuel cell CHP for critical facilities requiring high reliability.",
  "CHP/cogen","Fuel cell CHP",["Data center","Healthcare"],
  20,25,30,GAS,"Electricity",7500,"kW","Very high",
  seq=90,life=10,maint=0.06,
  conf="low"),

E("CHP-003","Waste-to-energy biogas CHP",
  "Install anaerobic digester and biogas CHP using organic waste streams from the facility.",
  "CHP/cogen","Biogas CHP",["Industrial"],
  15,20,25,GAS,"Electricity",5500,"kW","Very high",
  seq=90,life=20,ira=True,ira_pct=0.30,
  conf="low",notes="Only applicable to facilities with significant organic waste streams."),

E("CHP-004","Combined cooling heat and power (CCHP/trigeneration)",
  "Add absorption chiller to CHP system to provide cooling from waste heat.",
  "CHP/cogen","Trigeneration",["Healthcare","Data center","Industrial","Government"],
  30,38,45,GAS,"HVAC",3500,"kW","Very high",
  seq=92,life=20,conf="low"),

E("CHP-005","Reciprocating engine CHP (50-500 kW)",
  "Install small-scale reciprocating engine CHP for medium-sized facilities with year-round thermal load.",
  "CHP/cogen","CHP systems",["Healthcare","Education","Hospitality","Government"],
  20,26,32,GAS,"Electricity",2800,"kW","Very high",
  seq=88,life=20,maint=0.04,
  conf="medium"),

E("CHP-006","Steam turbine CHP",
  "Install extraction steam turbine to generate electricity from high-pressure steam.",
  "CHP/cogen","Steam turbine",["Industrial","Healthcare"],
  15,22,28,GAS,"Electricity",1800,"kW","Very high",
  seq=92,life=25,conf="low",notes="Requires existing high-pressure steam system. >5 MW typical."),

E("CHP-007","Biomass CHP system",
  "Install biomass-fueled boiler and steam turbine or ORC generator.",
  "CHP/cogen","Biomass CHP",["Industrial","Education","Government"],
  15,20,25,GAS,"Electricity",4000,"kW","Very high",
  seq=92,life=20,ira=True,ira_pct=0.30,conf="low"),

E("CHP-008","Hydrogen-ready fuel cell power system",
  "Install fuel cell system designed for transition from natural gas to hydrogen fuel.",
  "CHP/cogen","Fuel cell",["Data center","Healthcare","Government"],
  18,24,30,GAS,"Electricity",9000,"kW","Very high",
  seq=95,life=10,ira=True,ira_pct=0.30,maint=0.06,conf="low"),
]

# ============================================================
# STEAM (STM) — 12 ECMs
# ============================================================
MEASURES += [
E("STM-001","Steam trap survey and repair",
  "Survey all steam traps for failures and replace failed traps (failed open is most common).",
  "Steam","Steam distribution",["Industrial","Healthcare","Education"],
  5,8,12,GAS,"Steam",12500,"each","Low",
  seq=20,life=3,maint=0.0,
  conf="high",notes="15-30% of traps typically failed. Re-survey every 1-2 years."),

E("STM-002","Steam pipe insulation",
  "Add or repair insulation on steam distribution mains, branches, and fittings.",
  "Steam","Steam distribution",["Industrial","Healthcare","Education"],
  5,8,10,GAS,"Steam",17,"lf","Low",
  seq=22,life=20,conf="high"),

E("STM-003","Condensate return optimization",
  "Improve condensate return collection, trapping, and pumping to return >90% of condensate.",
  "Steam","Condensate return",["Industrial","Healthcare"],
  8,12,15,GAS,"Steam",35000,"each","Medium",
  seq=28,life=20,conf="high"),

E("STM-004","Flash steam recovery",
  "Install flash vessel to recover flash steam from high-pressure condensate.",
  "Steam","Heat recovery",["Industrial"],
  5,8,10,GAS,"Steam",25000,"each","Medium",
  seq=38,life=20,conf="medium"),

E("STM-005","Boiler blowdown heat recovery",
  "Install blowdown heat exchanger and flash vessel to recover heat from boiler blowdown.",
  "Steam","Boiler plant",["Industrial","Healthcare"],
  2,4,5,GAS,"Steam",10000,"each","Low",
  seq=25,life=20,conf="high"),

E("STM-006","Pressure reducing valve (PRV) optimization",
  "Replace oversized or worn PRVs and optimize pressure letdown stages.",
  "Steam","Steam distribution",["Industrial","Healthcare"],
  2,4,6,GAS,"Steam",8000,"each","Low",
  seq=22,life=20,conf="medium"),

E("STM-007","Steam accumulator/storage",
  "Install steam accumulator to buffer peak loads and allow boiler to run more steadily.",
  "Steam","Boiler plant",["Industrial","Healthcare"],
  5,8,12,GAS,"Steam",85000,"each","High",
  seq=65,life=25,conf="medium"),

E("STM-008","Deaerator vent condenser",
  "Install condenser on deaerator vent to recover flash steam that is normally vented.",
  "Steam","Boiler plant",["Industrial","Healthcare"],
  1,2,4,GAS,"Steam",8000,"each","Low",
  seq=25,life=20,conf="high"),

E("STM-009","Steam header and distribution insulation improvement",
  "Repair and upgrade insulation on all steam headers and major branch lines.",
  "Steam","Steam distribution",["Industrial","Healthcare","Education"],
  3,5,8,GAS,"Steam",20,"lf","Low",
  seq=22,life=20,conf="high"),

E("STM-010","Boiler blowdown automation",
  "Install automatic bottom blowdown based on conductivity measurement to minimize blowdown losses.",
  "Steam","Boiler plant",["Industrial","Healthcare"],
  2,3,5,GAS,"Steam",5000,"each","Low",
  seq=20,life=15,conf="high"),

E("STM-011","Steam turbine bypass elimination",
  "Remove unnecessary steam turbine bypasses and leaking bypass valves.",
  "Steam","Steam distribution",["Industrial"],
  3,5,8,GAS,"Steam",15000,"each","Medium",
  seq=40,life=20,conf="medium"),

E("STM-012","Combustion controls and O₂ trim upgrade",
  "Install O₂ trim controls and flue gas analysis to optimize boiler combustion continuously.",
  "Steam","Boiler plant",["Industrial","Healthcare","Education"],
  2,4,6,GAS,"Steam",18000,"each","Low",
  seq=20,life=15,conf="high",notes="1% excess O₂ reduction saves ~0.4% fuel."),
]

# ============================================================
# ELECTRIFICATION (ELC) — 16 ECMs
# ============================================================
MEASURES += [
E("ELC-001","Space heating electrification (ASHP)",
  "Replace gas space heating with air-source heat pump — see also HVC-011.",
  "Electrification","Space heating",["Office","Education","Government","Multifamily","Retail"],
  30,40,50,ELEC,"Heating",2200,"ton","High",
  seq=65,life=20,ira=True,ira_pct=0.30,rebate=True,rebate_pu=200.0,
  ig="heat_pump_type",it="exclusive",
  conf="medium",notes="Cross-reference with HVC-011. IRA 30% ITC (commercial Sec. 48)."),

E("ELC-002","DHW electrification (HPWH)",
  "Replace gas water heating with heat pump water heater — see also HVC-014.",
  "Electrification","Water heating",["Multifamily","Hospitality","Healthcare","Education"],
  50,60,70,ELEC,"DHW",3000,"each","High",
  seq=60,life=15,ira=True,ira_pct=0.30,rebate=True,rebate_pu=500.0,
  conf="high",notes="Cross-reference with HVC-014."),

E("ELC-003","Cooking electrification (induction)",
  "Replace gas cooking equipment with induction ranges, fryers, and ovens.",
  "Electrification","Cooking",["Restaurant","Hospitality","Healthcare","Education"],
  20,30,40,ELEC,"Process",12000,"each","Medium",
  seq=55,life=15,
  conf="medium",notes="Induction 2-3× more efficient than gas. Improves kitchen air quality."),

E("ELC-004","Fleet electrification (light duty)",
  "Replace gasoline/diesel fleet vehicles with battery electric vehicles.",
  "Electrification","Fleet",["Transit","Government","Industrial"],
  60,70,80,ELEC,"Fleet",45000,"each","Very high",
  seq=88,life=12,ira=True,ira_pct=0.30,
  conf="medium",notes="TCO analysis required. Includes charger infrastructure costs."),

E("ELC-005","Industrial process electrification (electric boiler)",
  "Replace gas-fired boiler with electric resistance or heat pump boiler for low-temp processes.",
  "Electrification","Process",["Industrial"],
  20,30,40,ELEC,"Process",200,"kW","High",
  seq=75,life=20,
  conf="low",notes="Only economic where electricity is cheap relative to gas (<3:1 ratio)."),

E("ELC-006","EV fleet infrastructure — light duty commercial",
  "Install Level 2 and DCFC charging stations for commercial vehicle fleet electrification.",
  "Electrification","Fleet",["Transit","Government","Office","Retail"],
  0,0,0,ELEC,"Fleet",8000,"each","Very high",
  seq=82,life=15,ira=True,ira_pct=0.30,maint=0.02,
  conf="medium",notes="Enabling infrastructure. Energy savings realized when fleet is electrified."),

E("ELC-007","Electric forklifts and warehouse equipment",
  "Replace propane or diesel forklifts and floor scrubbers with electric models.",
  "Electrification","Fleet",["Industrial","Warehouse"],
  60,70,80,ELEC,"Motors",35000,"each","High",
  seq=78,life=10,ira=True,ira_pct=0.30,
  conf="medium"),

E("ELC-008","Electric boiler — low-temperature process steam",
  "Install electrode or resistance electric boiler for process steam <100 psig.",
  "Electrification","Process",["Industrial","Healthcare"],
  20,28,38,ELEC,"Process",250,"kW","High",
  seq=75,life=20,
  conf="low"),

E("ELC-009","Induction cooking equipment upgrade",
  "Replace gas commercial ranges, fryers, and griddles with high-efficiency induction units.",
  "Electrification","Cooking",["Restaurant","Hospitality","Healthcare","Education"],
  25,35,45,ELEC,"Process",10000,"each","Medium",
  seq=55,life=15,
  conf="medium"),

E("ELC-010","Electric heat trace (pipe freeze protection)",
  "Replace gas-fired pipe heating with self-regulating electric heat trace cable.",
  "Electrification","Process",["Industrial","Office","Government"],
  10,20,30,ELEC,"Heating",15,"lf","Medium",
  seq=58,life=20,
  conf="medium"),

E("ELC-011","Ground source heat pump — large campus",
  "Install campus-scale ground source heat pump with bore field or pond loop.",
  "Electrification","Space heating",["Office","Healthcare","Education","Government"],
  40,50,60,ELEC,"HVAC",5000,"ton","Very high",
  seq=82,life=25,ira=True,ira_pct=0.30,
  ig="heat_pump_type",it="exclusive",conf="medium"),

E("ELC-012","Electric outdoor radiant heating (patio/loading)",
  "Replace gas-fired patio heaters and loading dock heaters with electric IR panels.",
  "Electrification","Heating",["Restaurant","Retail","Hospitality"],
  30,45,60,ELEC,"Heating",850,"each","Medium",
  seq=55,life=15,conf="medium"),

E("ELC-013","Heat pump commercial laundry dryer",
  "Replace gas-fired commercial tumble dryers with heat pump dryer units.",
  "Electrification","Laundry",["Hospitality","Healthcare","Multifamily"],
  40,55,65,ELEC,"Process",15000,"each","Medium",
  seq=52,life=12,conf="medium",notes="COP of 3-5 vs direct electric resistance."),

E("ELC-014","Industrial heat pump for drying processes",
  "Replace gas-fired industrial dryers with high-temperature heat pump dryer systems.",
  "Electrification","Process",["Industrial"],
  30,42,55,ELEC,"Process",400,"kW","High",
  seq=72,life=20,ira=True,ira_pct=0.30,conf="medium"),

E("ELC-015","Resistance welding process efficiency upgrade",
  "Upgrade resistance welding transformers and controls to modern inverter-based units.",
  "Electrification","Process",["Industrial"],
  20,30,40,ELEC,"Process",8000,"each","Medium",
  seq=55,life=15,conf="medium"),

E("ELC-016","Agricultural/greenhouse electrification",
  "Replace gas-fired greenhouse heating with heat pump or electric supplemental heating.",
  "Electrification","Process",["Industrial"],
  25,35,45,ELEC,"Heating",300,"kW","High",
  seq=80,life=20,ira=True,ira_pct=0.30,conf="low"),
]

# ============================================================
# ENERGY-ACCOUNTING ASSUMPTIONS (added 2026-10)
# ------------------------------------------------------------
# Until now every measure claimed 100% of its end use (pct_of_end_use = 1.0)
# and savings were summed against the untouched baseline, so a portfolio could
# "save" several times its own energy. The tables below make each measure's
# scope explicit; src/us_engine.py applies measures in order to the remaining
# energy of each end use, fuel and segment. All values are engineering
# assumptions (Veridis), to be refined with audit data.
# ============================================================

# Sub-domain → (segment, share of the end use the measure can touch).
# Whole-system measures keep share 1.0 and act on every segment of the end use.
SEGMENTS = {
    # Lighting
    "Interior lighting": ("interior", 0.80), "High-bay lighting": ("interior", 0.80),
    "Laboratory lighting": ("interior", 0.80), "Exterior lighting": ("exterior", 0.08),
    "Exterior controls": ("exterior", 0.08), "Garage lighting": ("garage", 0.10),
    "Display case lighting": ("display_case", 0.05), "Exit/emergency lighting": ("exit", 0.02),
    "Stairwell lighting": ("stairwell", 0.04), "Decorative lighting": ("decorative", 0.02),
    "Sports/gym lighting": ("gym", 0.15), "Daylighting controls": ("perimeter", 0.30),
    "Daylighting": ("perimeter", 0.30), "Human-centric lighting": ("interior", 0.80),
    # HVAC (electric pool = cooling + electric heating)
    "Server room cooling": ("server_room", 0.05), "Cooling tower": ("heat_rejection", 0.15),
    "Humidity control": ("humidity", 0.05), "Guest room controls": ("guest_rooms", 0.50),
    # Gas heating
    "Heat recovery": ("heat_recovery", 0.10),
    # Plug loads
    "Vending": ("vending", 0.02), "Break room": ("break_room", 0.05), "Displays": ("displays", 0.03),
    "Medical equipment": ("medical", 0.30), "IT equipment": ("computers", 0.40),
    "Office equipment": ("office_equipment", 0.50), "Kitchen equipment": ("kitchen", 0.40),
    "Refrigeration": ("plug_refrigeration", 0.05), "UPS systems": ("ups", 0.10),
    # Other electric loads (motors, process, refrigeration, compressed air)
    "Elevators": ("elevators", 0.30), "Escalators": ("escalators", 0.05),
    "Conveyors": ("conveyors", 0.30), "Traction power": ("traction", 0.60),
    "Pumps": ("pumps", 0.20), "Fans": ("fans", 0.20), "Motor upgrades": ("motors", 0.40),
    "Motor controls": ("motors", 0.40), "Power transmission": ("motors", 0.40),
    "Industrial motors": ("motors", 0.40), "Laundry": ("laundry", 0.20),
    "Kitchen": ("kitchen", 0.20), "Cooking": ("cooking", 0.50), "Site irrigation": ("irrigation", 0.03),
    "Display cases": ("display_cases", 0.40), "Walk-in coolers": ("walk_ins", 0.30),
    "Defrost": ("defrost", 0.15),
    "Compressed air": ("compressed_air", 0.30), "Leak management": ("compressed_air", 0.30),
    "Compressors": ("compressed_air", 0.30), "Controls": ("compressed_air", 0.30),
    "System design": ("compressed_air", 0.30), "Dryers": ("compressed_air_dryers", 0.05),
}
# Measure-specific overrides where the sub-domain is too broad
SEGMENT_OVERRIDES = {
    "LTG-011": ("stairwell", 0.04),          # stairwell & utility-room controls
    "LTG-005": ("interior", 0.80),
    "PLG-012": ("vending", 0.02),            # drink-fridge setback
    "PRC-005": ("process", 1.0),
}

# Measures that convert a fuel load to electricity: (end use converted, segment,
# share, electricity kBtu added per fuel kBtu removed = old efficiency / new COP)
CONVERSIONS = {
    "HVC-011": ("heating", "", 1.0, 0.85 / 2.5),     # ASHP, seasonal COP 2.5 vs 85% boiler
    "ELC-001": ("heating", "", 1.0, 0.85 / 2.5),
    "HVC-012": ("heating", "", 1.0, 0.85 / 3.5),     # GSHP, COP 3.5
    "ELC-011": ("heating", "", 1.0, 0.85 / 3.5),
    "HVC-014": ("water_heating", "", 1.0, 0.80 / 3.0),   # HPWH, COP 3.0 vs 80% gas heater
    "ELC-002": ("water_heating", "", 1.0, 0.80 / 3.0),
    "HVC-020": ("water_heating", "pool", 0.30, 0.80 / 4.0),
    "ELC-003": ("other", "cooking", 0.50, 0.32 / 0.85),  # induction vs gas range
    "ELC-009": ("other", "cooking", 0.50, 0.32 / 0.85),
    "ELC-013": ("other", "laundry", 0.20, 0.75 / 3.0),   # heat pump dryer
    "PRC-004": ("other", "process", 0.50, 0.80 / 0.95),
    "ELC-005": ("other", "process", 0.50, 0.80 / 0.99),
    "ELC-008": ("other", "process", 0.50, 0.80 / 0.99),
    "PRC-012": ("other", "process", 0.30, 0.80 / 3.0),
    "ELC-014": ("other", "process", 0.30, 0.80 / 3.0),
    "ELC-016": ("heating", "", 1.0, 0.85 / 3.0),
}

# On-site generation: share of post-efficiency grid electricity offset
GENERATION = {"REN-001", "REN-002", "REN-006", "REN-008", "REN-013", "REN-016", "REN-017"}

# Not credited as building decarbonization measures in this model
EXCLUSIONS = {
    "CHP-001": "Gas-fired CHP increases on-site combustion (Scope 1) to displace grid power",
    "CHP-002": "Gas-fired fuel-cell CHP increases on-site combustion (Scope 1)",
    "CHP-004": "Gas-fired trigeneration increases on-site combustion (Scope 1)",
    "CHP-005": "Gas-fired CHP increases on-site combustion (Scope 1)",
    "CHP-006": "Steam-turbine CHP burns additional fuel on site",
    "REN-011": "Gas microturbine CHP increases on-site combustion (Scope 1)",
    "CHP-003": "Biogas CHP needs a site-specific biogas supply — assess separately",
    "CHP-007": "Biomass CHP needs a site-specific biomass supply — assess separately",
    "CHP-008": "Hydrogen supply not modelled — assess separately",
    "REN-014": "Hydrogen supply not modelled — assess separately",
    "REN-003": "Battery storage shifts energy and cuts demand charges; it does not save energy",
    "ELC-004": "Fleet fuel is mobile combustion outside the building energy baseline",
    "ELC-006": "Fleet infrastructure — outside the building energy baseline",
    "ELC-007": "Forklift fuel is outside the building energy baseline",
    "ELC-010": "Electric heat trace adds electric load; not an efficiency or electrification measure",
    "ELC-012": "Outdoor radiant heating adds load; not an efficiency or electrification measure",
    "MTR-008": "Power-factor correction cuts kVA charges, not kWh",
    "WTR-002": "Water-saving measure; energy effect negligible",
    "WTR-005": "Water-saving measure; energy effect negligible",
    "WTR-012": "Water-saving measure; energy effect negligible",
    "WTR-016": "Water-saving measure; energy effect negligible",
    "WTR-010": "Metering for leak detection; energy effect not modelled",
}

# Alternatives that duplicate each other — only the best one per building is kept
EXCLUSIVE = {
    "heat_pump_type": ["HVC-011", "HVC-012", "ELC-001", "ELC-011"],
    "hpwh": ["HVC-014", "ELC-002", "WTR-007"],
    "induction": ["ELC-003", "ELC-009"],
    "process_heat": ["PRC-004", "ELC-005", "ELC-008", "PRC-012", "ELC-014"],
    "hw_reset": ["HVC-045", "CTL-018"],
    "cooling_tower": ["HVC-022", "HVC-041"],
    "chiller_sequencing": ["HVC-027", "CTL-016"],
    "ddc_upgrade": ["HVC-042", "CTL-017"],
    "display_case_led": ["LTG-010", "REF-007"],
    "condensate": ["PRC-015", "WTR-003", "STM-003"],
    "steam_insulation": ["STM-002", "STM-009"],
    "air_to_blowers": ["CMP-005", "PRC-011"],
    "leak_program": ["CMP-001", "CMP-010"],
    "solar_dhw": ["REN-005", "REN-015", "WTR-014"],
    "wind": ["REN-006", "REN-013"],
    "roof_insulation": ["ENV-001", "ENV-017", "ENV-021"],
    "wall_insulation": ["ENV-002", "ENV-020", "ENV-022"],
    "window_upgrade": ["ENV-003", "ENV-016"],
    "air_sealing": ["ENV-005", "ENV-010", "ENV-019"],
    "vav_conversion": ["HVC-021", "HVC-044"],
    "vrf": ["HVC-013", "HVC-032"],
}

# Controls/operations families: their combined cut of an end use is capped
# (src/us_engine.py OVERLAP_CAPS) because they target the same waste.
OVERLAP = {
    "hvac_controls": ["HVC-004", "HVC-005", "HVC-025", "HVC-026", "HVC-027", "HVC-033",
                      "HVC-035", "HVC-036", "HVC-042", "HVC-043", "CTL-001", "CTL-002",
                      "CTL-003", "CTL-004", "CTL-005", "CTL-006", "CTL-009", "CTL-010",
                      "CTL-011", "CTL-014", "CTL-015", "CTL-016", "CTL-017", "CTL-019",
                      "HVC-034", "HVC-039"],
    "lighting_controls": ["LTG-004", "LTG-005", "LTG-007", "LTG-009", "LTG-011", "LTG-015",
                          "LTG-016", "LTG-019"],
    "plug_controls": ["PLG-001", "PLG-002", "PLG-006", "PLG-007", "PLG-008", "PLG-009",
                      "PLG-011", "PLG-014", "CTL-012", "CTL-020"],
    "heating_controls": ["HVC-010", "HVC-045", "CTL-018", "CTL-013"],
}


# Cost quantity basis (src/financial_engine._unit_quantity). Previously "each"
# meant one unit per building (smart power strips for a whole office: $37) and
# every "sf" measure was priced on floor area (window film on 150,000 sf).
#   floor/roof/wall/window/envelope/foundation: area × factor
#   per_1000sf: devices per 1,000 sf of floor area
#   site: one system per <factor> sf (at least one)
#   tons: cooling capacity at 400 sf/ton × factor;  hp: 300 sf/hp × factor
#   output: sized from the energy the measure delivers (on-site generation)
QUANTITY = {
    # Envelope
    "ENV-001": ("roof", 1.0), "ENV-006": ("roof", 1.0), "ENV-007": ("roof", 1.0),
    "ENV-017": ("roof", 1.0), "ENV-021": ("roof", 1.0),
    "ENV-002": ("wall", 1.0), "ENV-015": ("wall", 1.0), "ENV-020": ("wall", 1.0),
    "ENV-022": ("wall", 1.0), "ENV-013": ("wall", 1.0), "ENV-010": ("wall", 1.0),
    "ENV-003": ("window", 1.0), "ENV-004": ("window", 1.0), "ENV-011": ("window", 1.0),
    "ENV-016": ("window", 1.0), "ENV-012": ("window", 1.0), "ENV-018": ("window", 1.0),
    "ENV-005": ("envelope", 1.0), "ENV-019": ("envelope", 1.0), "ENV-014": ("foundation", 1.0),
    "ENV-008": ("site", 50_000), "ENV-009": ("per_1000sf", 0.1),
    # Lighting — niche areas priced on their own share of floor area
    "LTG-004": ("floor", 0.30), "LTG-020": ("floor", 0.02), "LTG-017": ("per_1000sf", 0.2),
    "LTG-002": ("floor", 0.08), "LTG-006": ("floor", 0.10), "LTG-007": ("floor", 0.08),
    "LTG-010": ("floor", 0.05), "LTG-011": ("floor", 0.04), "LTG-012": ("floor", 0.02),
    "LTG-013": ("floor", 0.04), "LTG-014": ("floor", 0.08), "LTG-018": ("floor", 0.02),
    "LTG-022": ("floor", 0.15), "LTG-003": ("floor", 0.8), "LTG-005": ("per_1000sf", 2.0),
    # HVAC devices and systems
    "HVC-006": ("per_1000sf", 0.1), "HVC-033": ("per_1000sf", 2.0), "HVC-034": ("per_1000sf", 0.04),
    "HVC-040": ("per_1000sf", 0.05), "HVC-043": ("per_1000sf", 0.1), "HVC-014": ("per_1000sf", 0.04),
    "ELC-002": ("per_1000sf", 0.04), "CTL-007": ("per_1000sf", 2.0), "CTL-009": ("per_1000sf", 1.0),
    "CTL-017": ("per_1000sf", 1.0),
    "HVC-001": ("tons", 1.0), "HVC-002": ("tons", 1.0), "HVC-011": ("tons", 1.0),
    "HVC-012": ("tons", 1.0), "HVC-013": ("tons", 1.0), "HVC-028": ("tons", 0.3),
    "HVC-032": ("tons", 1.0), "HVC-038": ("tons", 0.05), "ELC-001": ("tons", 1.0),
    "ELC-011": ("tons", 1.0), "HVC-003": ("hp", 1.0), "MTR-002": ("hp", 0.3),
    # Plug loads and fixtures
    "PLG-001": ("per_1000sf", 5.0), "PLG-007": ("per_1000sf", 5.0), "PLG-008": ("per_1000sf", 5.0),
    "PLG-005": ("per_1000sf", 0.04), "PLG-012": ("per_1000sf", 0.04), "PLG-011": ("per_1000sf", 0.1),
    "PLG-014": ("per_1000sf", 0.1), "PLG-010": ("per_1000sf", 1.0), "WTR-001": ("per_1000sf", 2.0),
    "WTR-009": ("per_1000sf", 0.2),
    # Motors and refrigeration devices
    "MTR-001": ("per_1000sf", 0.2), "MTR-007": ("per_1000sf", 0.2), "MTR-009": ("per_1000sf", 0.1),
    "MTR-010": ("per_1000sf", 0.5), "MTR-011": ("per_1000sf", 0.05), "MTR-012": ("per_1000sf", 0.05),
    "MTR-014": ("per_1000sf", 0.05), "MTR-015": ("per_1000sf", 0.05), "MTR-003": ("per_1000sf", 0.02),
    "REF-001": ("per_1000sf", 1.5), "REF-002": ("per_1000sf", 1.0), "REF-003": ("per_1000sf", 1.5),
    "REF-005": ("per_1000sf", 0.2), "REF-009": ("per_1000sf", 1.0), "REF-010": ("per_1000sf", 0.2),
    # Solar thermal collectors (~1 sf of collector per 100 sf of floor)
    "REN-005": ("floor", 0.01), "REN-015": ("floor", 0.01), "WTR-014": ("floor", 0.01),
    # On-site generation sized from delivered energy
    **{eid: ("output", 1.0) for eid in GENERATION},
}
# Unit costs of a few dollars per "fixture" are per sf of lit area — relabel
UNIT_FIXES = {"LTG-002": "sf", "LTG-006": "sf", "LTG-007": "sf", "LTG-014": "sf"}
# Remaining "each" measures are plant/system-level: one per 100,000 sf (at least one)
DEFAULT_EACH = ("site", 100_000)


def apply_accounting_assumptions(measures: list[dict]) -> None:
    excl_group = {eid: g for g, ids in EXCLUSIVE.items() for eid in ids}
    family = {eid: f for f, ids in OVERLAP.items() for eid in ids}
    for m in measures:
        eid = m["ecm_id"]
        seg, share = SEGMENT_OVERRIDES.get(eid) or SEGMENTS.get(m["sub_domain"], ("", 1.0))
        m["segment"], m["pct_of_end_use"] = seg, share
        m["model"], m["conversion"], m["exclusion_reason"] = "reduce", None, ""
        if eid in CONVERSIONS:
            use, cseg, cshare, ratio = CONVERSIONS[eid]
            m["model"] = "convert"
            m["conversion"] = {"end_use": use, "segment": cseg, "share": cshare,
                               "elec_per_fuel": round(ratio, 4)}
            m["segment"], m["pct_of_end_use"] = cseg, cshare
        elif eid in GENERATION:
            m["model"] = "generate"
        elif eid in EXCLUSIONS:
            m["model"], m["exclusion_reason"] = "exclude", EXCLUSIONS[eid]
        if eid in excl_group:
            m["interaction_group"], m["interaction_type"] = excl_group[eid], "exclusive"
        m["overlap_family"] = family.get(eid, "")
        m["cost_unit"] = UNIT_FIXES.get(eid, m["cost_unit"])
        basis = QUANTITY.get(eid) or (DEFAULT_EACH if m["cost_unit"] == "each" else None)
        m["quantity_basis"] = list(basis) if basis else None


apply_accounting_assumptions(MEASURES)

# ============================================================
# Write output
# ============================================================
DOMAINS = [
    "Lighting","HVAC","Envelope","Controls/BAS","Plug loads",
    "Renewables","Process/industrial","Water/DHW","Motors & drives",
    "Refrigeration","Compressed air","CHP/cogen","Steam","Electrification",
]

DB = {
    "version": "1.0",
    "last_updated": "2026-06-01",
    "total_measures": len(MEASURES),
    "domains": DOMAINS,
    "measures": MEASURES,
}

out = Path(__file__).parent / "ecm_database.json"
with open(out, "w") as f:
    json.dump(DB, f, indent=2)
print(f"Generated {len(MEASURES)} ECMs → {out}")
