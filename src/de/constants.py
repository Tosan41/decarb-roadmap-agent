"""
German locale reference data (Veridis German Locale Spec v1.0, §1–2).

Values marked "spec" come straight from the specification. Values marked
"assumption" fill gaps the spec leaves open and should be reviewed by a
German energy consultant (Energieeffizienz-Experte) before client use.
"""

from __future__ import annotations

from src.models import BuildingType

# ---------------------------------------------------------------------------
# Emission factors — kg CO₂ per kWh final energy (spec §2.4, UBA/GEMIS)
# ---------------------------------------------------------------------------
# Natural gas, direct combustion CO₂, per BILLED kWh (gross calorific value: Brennwert, Hs).
# EBeV 2030 Annex 2 Part 4 No. 6 (read 10 Dec 2026): 3.2508 GJ (Hi) per MWh (Hs), which the
# annex derives as 3.6 GJ/MWh × 0.903, times 0.0558 t CO₂/GJ. The conversion is inside the
# factor, so gas kWh must be on the gross basis: GermanBuilding converts a net-basis input.
GAS_GJ_HI_PER_MWH_HS = 3.2508
GAS_T_CO2_PER_GJ_HI = 0.0558
GAS_HI_PER_HS = 0.903
EF_GAS_HS = GAS_GJ_HI_PER_MWH_HS * GAS_T_CO2_PER_GJ_HI      # 0.18139464 kg CO₂/kWh (Hs)
EF_GAS_SOURCE = ("EBeV 2030 Annex 2 Part 4 No. 6: 3.2508 GJ/MWh × 0.0558 t CO₂/GJ "
                 "(gesetze-im-internet.de/ebev_2030/anlage_2.html). Direct combustion CO₂ only")

EF_KG_PER_KWH: dict[str, float] = {
    "electricity":      0.380,   # grid mix 2024, UBA
    "natural_gas":      EF_GAS_HS,
    "heating_oil":      0.266,   # Heizöl EL
    "district_heating": 0.150,   # national average of the 0.120–0.180 range; use local factor
    "lpg":              0.227,
    "wood_pellets":     0.023,
}

# Primary energy factors, GEG Anlage 4 (non-renewable share).
# District heating varies by network certificate; 0.7 is the GEG value for
# fossil CHP-based networks (assumption — replace with the network's certified fp).
PRIMARY_ENERGY_FACTORS: dict[str, float] = {
    "electricity":      1.8,
    "natural_gas":      1.1,
    "heating_oil":      1.1,
    "lpg":              1.1,
    "district_heating": 0.7,
    "wood_pellets":     0.2,
}

# Carriers whose combustion happens on site → Scope 1. District heating is
# purchased heat → Scope 2 under the GHG Protocol, like electricity.
SCOPE1_CARRIERS = {"natural_gas", "heating_oil", "lpg", "wood_pellets"}
SCOPE2_CARRIERS = {"electricity", "district_heating"}

# Carriers subject to the BEHG national CO₂ price (heating fuels outside EU ETS).
CO2_PRICED_CARRIERS = {"natural_gas", "heating_oil", "lpg"}

# ---------------------------------------------------------------------------
# Default commercial energy rates, €/kWh excl. CO₂ levy (spec §2.5 midpoints)
# ---------------------------------------------------------------------------
DEFAULT_RATES_EUR: dict[str, float] = {
    "electricity":      0.28,
    "natural_gas":      0.085,
    "heating_oil":      0.10,
    "district_heating": 0.115,  # CO₂ cost is embedded in the DH tariff
    "lpg":              0.11,   # assumption — not in spec
    "wood_pellets":     0.07,   # assumption — not in spec
}

# EEG feed-in remuneration for exported PV, €/kWh (assumption: ~7 ct for
# partial feed-in systems >10 kWp; check current EEG §48/§49 rates).
EEG_FEED_IN_EUR_PER_KWH = 0.07

# ---------------------------------------------------------------------------
# BEHG CO₂ price, €/t. Verified 10 Dec 2026:
# - 2021–2025 fixed prices: BEHG §10(2).
# - 2026 and 2027: BEHG §10(2) corridor €55–65 (2027 added by the third BEHG amendment,
#   BGBl. 2026 I Nr. 359). All eleven 2026 auctions cleared at the €65 maximum
#   (DEHSt, page dated 3 Dec 2026). 2027 is taken at the same €65: the legal maximum.
# - From 2028 the fuels move to EU ETS 2, a market price nobody knows yet: base €65 plus
#   the portfolio's escalation is a PLANNING ASSUMPTION, not regulation.
# ---------------------------------------------------------------------------
BEHG_PRICE_EUR_PER_T = {2021: 25.0, 2022: 30.0, 2023: 30.0, 2024: 45.0, 2025: 55.0,
                        2026: 65.0, 2027: 65.0}
CO2_PRICE_BASE_YEAR = 2027            # last year set by law; the escalation starts after it
CO2_PRICE_BASE_EUR_PER_T = BEHG_PRICE_EUR_PER_T[CO2_PRICE_BASE_YEAR]
CO2_PRICE_DEFAULT_ESCALATION = 10.0   # €/t per year (assumption)
CO2_PRICE_CAP_EUR_PER_T = 200.0       # assumption
CO2_PRICE_SOURCE = ("BEHG §10(2), corridor €55–65 for 2026 and 2027 (BGBl. 2026 I Nr. 359); all 2026 "
                    "auctions cleared at €65 (DEHSt, 3 Dec 2026); 2027 taken at the €65 maximum. "
                    "Checked 10 Dec 2026")


def co2_price_eur_per_t(year: int, escalation: float = CO2_PRICE_DEFAULT_ESCALATION) -> float:
    """BEHG price set by law to 2027 (0 before 2021), then the assumed EU ETS 2 path."""
    if year <= CO2_PRICE_BASE_YEAR:
        return BEHG_PRICE_EUR_PER_T.get(year, 0.0)
    return min(CO2_PRICE_BASE_EUR_PER_T + escalation * (year - CO2_PRICE_BASE_YEAR),
               CO2_PRICE_CAP_EUR_PER_T)


# ---------------------------------------------------------------------------
# DIN V 18599 / DWD test-reference-year climate zones (spec §2.3)
# ---------------------------------------------------------------------------
DIN_ZONES: dict[int, dict] = {
    1:  {"city": "Bremerhaven",          "hdd": 3643, "character": "Maritime, moderate"},
    2:  {"city": "Rostock",              "hdd": 3609, "character": "Maritime, cold"},
    3:  {"city": "Hamburg",              "hdd": 3502, "character": "Maritime, moderate"},
    4:  {"city": "Potsdam",              "hdd": 3375, "character": "Continental, moderate"},
    5:  {"city": "Essen",                "hdd": 3219, "character": "Maritime, mild"},
    6:  {"city": "Bad Marienberg",       "hdd": 4064, "character": "Upland, cold"},
    7:  {"city": "Kassel",               "hdd": 3635, "character": "Continental, moderate"},
    8:  {"city": "Braunlage",            "hdd": 4679, "character": "Mountain, very cold"},
    9:  {"city": "Chemnitz",             "hdd": 3732, "character": "Continental, moderate-cold"},
    10: {"city": "Hof",                  "hdd": 4114, "character": "Continental, cold"},
    11: {"city": "Fichtelberg",          "hdd": 5624, "character": "Mountain, extreme cold"},
    12: {"city": "Mannheim",             "hdd": 3052, "character": "Rhine valley, mild"},
    13: {"city": "Passau (Mühldorf)",    "hdd": 3810, "character": "Alpine foothills, cold"},
    14: {"city": "Stötten",              "hdd": 4345, "character": "Alpine, cold"},
    15: {"city": "Garmisch-Partenkirchen", "hdd": 4530, "character": "Alpine, very cold"},
}

# GEG reference climate is Potsdam (zone 4); consumption is climate-adjusted to it.
REFERENCE_ZONE = 4

# ---------------------------------------------------------------------------
# Benchmarks (spec §2.6)
# ---------------------------------------------------------------------------
# EPC class bands on PRIMARY energy, kWh/(m²·a), as given in the spec.
# GEG Anlage 10 letter classes exist only for residential Energieausweise;
# for non-residential buildings the class is a benchmarking aid (see note below).
EPC_BANDS: list[tuple[str, float, str]] = [
    ("A+", 30,  "Passivhaus level"),
    ("A",  50,  "Effizienzhaus 40"),
    ("B",  75,  "Good new build"),
    ("C",  100, "Average new build"),
    ("D",  130, "GEG reference level"),
    ("E",  160, "Average existing stock"),
    ("F",  200, "Below average"),
    ("G",  250, "Poor performance"),
    ("H",  float("inf"), "Very poor"),
]

EPC_NONRESIDENTIAL_NOTE = (
    "Benchmark only — German Energieausweise for non-residential buildings have no efficiency "
    "class (GModG §§85–86; the Anlage 10 classes apply to residential buildings). The A+–H "
    "band compares the modelled intensity with the spec's office benchmarks and implies no "
    "legal obligation."
)
RESIDENTIAL_TYPES = {BuildingType.MULTIFAMILY}

GEG_REFERENCE_PRIMARY_OFFICE = 135.0          # kWh/(m²·a), new office (spec)
EXISTING_STOCK_FINAL_RANGE = (150.0, 180.0)   # kWh/(m²·a) final, existing offices (spec)


def epc_class(primary_kwh_m2: float) -> tuple[str, str]:
    """Return (class, rating) for a primary-energy intensity."""
    for cls, upper, rating in EPC_BANDS:
        if primary_kwh_m2 < upper:
            return cls, rating
    return EPC_BANDS[-1][0], EPC_BANDS[-1][2]


# ---------------------------------------------------------------------------
# End-use split by energy carrier.
# heat_split: share of the heating carrier going to space heating vs DHW.
# elec_split: share of electricity by end use (excl. electric heating).
# Office is derived from spec §1.2 midpoints; other types are assumptions
# adapted from German practice (the spec only gives an office profile).
# ---------------------------------------------------------------------------
_OFFICE = {
    "heat_split": {"heating": 0.88, "dhw": 0.12},
    "elec_split": {"cooling": 0.056, "lighting": 0.30, "plug_loads": 0.333,
                   "ventilation": 0.144, "other": 0.167},
}
END_USE_PROFILES: dict[BuildingType, dict] = {
    BuildingType.OFFICE: _OFFICE,
    BuildingType.GOVERNMENT: _OFFICE,
    BuildingType.MIXED_USE: _OFFICE,
    BuildingType.RETAIL: {
        "heat_split": {"heating": 0.95, "dhw": 0.05},
        "elec_split": {"cooling": 0.08, "lighting": 0.40, "plug_loads": 0.15,
                       "ventilation": 0.15, "other": 0.22},
    },
    BuildingType.GROCERY: {
        "heat_split": {"heating": 0.90, "dhw": 0.10},
        "elec_split": {"cooling": 0.05, "lighting": 0.25, "plug_loads": 0.10,
                       "ventilation": 0.10, "other": 0.50},  # refrigeration in "other"
    },
    BuildingType.HEALTHCARE: {
        "heat_split": {"heating": 0.70, "dhw": 0.30},
        "elec_split": {"cooling": 0.10, "lighting": 0.18, "plug_loads": 0.27,
                       "ventilation": 0.25, "other": 0.20},
    },
    BuildingType.LABORATORY: {
        "heat_split": {"heating": 0.85, "dhw": 0.15},
        "elec_split": {"cooling": 0.12, "lighting": 0.12, "plug_loads": 0.30,
                       "ventilation": 0.31, "other": 0.15},
    },
    BuildingType.EDUCATION: {
        "heat_split": {"heating": 0.92, "dhw": 0.08},
        "elec_split": {"cooling": 0.02, "lighting": 0.35, "plug_loads": 0.30,
                       "ventilation": 0.13, "other": 0.20},
    },
    BuildingType.INDUSTRIAL: {
        "heat_split": {"heating": 0.92, "dhw": 0.08},
        "elec_split": {"cooling": 0.03, "lighting": 0.15, "plug_loads": 0.10,
                       "ventilation": 0.10, "other": 0.62},  # process loads
    },
    BuildingType.DATA_CENTER: {
        "heat_split": {"heating": 0.90, "dhw": 0.10},
        "elec_split": {"cooling": 0.35, "lighting": 0.02, "plug_loads": 0.55,
                       "ventilation": 0.05, "other": 0.03},
    },
    BuildingType.WAREHOUSE: {
        "heat_split": {"heating": 0.95, "dhw": 0.05},
        "elec_split": {"cooling": 0.01, "lighting": 0.50, "plug_loads": 0.15,
                       "ventilation": 0.09, "other": 0.25},
    },
    BuildingType.HOSPITALITY: {
        "heat_split": {"heating": 0.65, "dhw": 0.35},
        "elec_split": {"cooling": 0.08, "lighting": 0.25, "plug_loads": 0.25,
                       "ventilation": 0.17, "other": 0.25},
    },
    BuildingType.RESTAURANT: {
        "heat_split": {"heating": 0.60, "dhw": 0.40},
        "elec_split": {"cooling": 0.06, "lighting": 0.15, "plug_loads": 0.20,
                       "ventilation": 0.19, "other": 0.40},
    },
    BuildingType.MULTIFAMILY: {
        "heat_split": {"heating": 0.80, "dhw": 0.20},
        "elec_split": {"cooling": 0.0, "lighting": 0.15, "plug_loads": 0.65,
                       "ventilation": 0.05, "other": 0.15},
    },
    BuildingType.TRANSIT: _OFFICE,
    BuildingType.WORSHIP: {
        "heat_split": {"heating": 0.97, "dhw": 0.03},
        "elec_split": {"cooling": 0.0, "lighting": 0.45, "plug_loads": 0.20,
                       "ventilation": 0.05, "other": 0.30},
    },
}

# German labels for building types (spec §2.2)
BUILDING_TYPE_DE: dict[BuildingType, str] = {
    BuildingType.OFFICE:      "Bürogebäude",
    BuildingType.RETAIL:      "Einzelhandel",
    BuildingType.HEALTHCARE:  "Krankenhaus / Klinik",
    BuildingType.EDUCATION:   "Schule / Universität",
    BuildingType.INDUSTRIAL:  "Industriegebäude",
    BuildingType.DATA_CENTER: "Rechenzentrum",
    BuildingType.WAREHOUSE:   "Lagerhalle",
    BuildingType.HOSPITALITY: "Hotel / Gastgewerbe",
    BuildingType.MULTIFAMILY: "Mehrfamilienhaus",
}

# ---------------------------------------------------------------------------
# Building geometry & system assumptions used to size measures
# ---------------------------------------------------------------------------
STOREY_HEIGHT_M = 3.5
WINDOW_TO_WALL_RATIO = 0.25
BOILER_EFFICIENCY = 0.90             # seasonal, existing boiler
HEATING_FULL_LOAD_HOURS = 1_600      # Vollbenutzungsstunden, non-residential
COOLING_FULL_LOAD_HOURS = 600
COOLING_EER = 3.0
PV_KWP_PER_M2_ROOF = 0.09            # usable share × module density
PV_YIELD_KWH_PER_KWP = 950           # German average
BIPV_YIELD_KWH_PER_KWP = 650         # vertical facade
PV_SELF_CONSUMPTION = 0.30           # spec R03: ~30% without storage
PV_SELF_CONSUMPTION_WITH_BATTERY = 0.65   # spec R03: 60–70%
PV_MAX_SELF_SUFFICIENCY = 0.40               # share of annual load PV can cover (assumption)
PV_MAX_SELF_SUFFICIENCY_WITH_BATTERY = 0.70  # assumption — winter yield limits autarky
BATTERY_KWH_PER_KWP = 1.0
SOLAR_THERMAL_HEATING_KWH_PER_M2 = 350
SOLAR_THERMAL_DHW_KWH_PER_M2 = 450
HEAT_PUMP_SCOP_LOW_TEMP = 3.0        # ≤55 °C flow (VDI 4650 order of magnitude)
HEAT_PUMP_SCOP_HIGH_TEMP = 2.5       # >55 °C flow (hybrid operation)
DHW_HEAT_PUMP_SCOP = 2.7
HYBRID_HEAT_PUMP_COVERAGE = 0.70     # assumption; GModG §43(5): HP ≥30% of peak boiler output
DISTRICT_HEATING_SUBSTATION_EFFICIENCY = 0.98
# Heating controls/optimisation measures (H02, H04, H09, A01–A03, V03, F01) act on
# the same inefficiency, so their combined cut of space heating is capped. The spec
# puts D→B automation at 20–30% of heating; 30% is used for the whole group.
OVERLAP_CAPS = {"heating_controls": 0.30}
# Safety floor on useful space heat after all measures (Passivhaus level, assumption).
MIN_SPACE_HEAT_KWH_M2 = 15.0
BEG_MAX_RATE = 70.0                  # % cap on combined BEG EM subsidy
ISFP_BONUS_PCT = 5.0
# BEG EM from 21 Jul 2026 (BAFA, Gebäudehülle / Heizungsoptimierung pages, read 30 Nov 2026):
# the iSFP bonus is granted only above a minimum investment of €30,000 (single-unit
# building) and only on the amount above it. Multi-unit thresholds (= cap without
# iSFP) and per-calendar-year aggregation are not modelled — applied per measure.
ISFP_MIN_INVESTMENT_EUR = 30_000.0

# Heat-pump-relevant BEG EM bonuses (percentage points)
BEG_HEATING_BONUSES = {
    "efficiency": 5.0,   # natural refrigerant or ground/water source heat pump
    "speed":      20.0,  # Klimageschwindigkeitsbonus: owner-occupiers replacing old fossil heating
    "income":     30.0,  # Einkommensbonus: owner-occupiers with taxable income ≤ €40,000
}
