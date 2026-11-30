"""
German locale data models.

GermanECM / GermanAppliedECM / GermanNormalizedEnergy extend the shared
records so the rest of the pipeline (phasing, glide path, SBTi, outputs)
handles German results unchanged; the extra fields carry the German
regulatory and financial detail.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from enum import Enum
from typing import Optional

from src.models import AppliedECM, BudgetTier, BuildingType, ECMRecord, NormalizedEnergy


class HeatingSystem(Enum):
    GAS_BOILER       = "Gas boiler — standard (Gas-Konstanttemperatur/Niedertemperatur)"
    GAS_CONDENSING   = "Gas condensing boiler (Gas-Brennwertkessel)"
    OIL_BOILER       = "Oil boiler (Ölkessel)"
    LPG_BOILER       = "LPG boiler (Flüssiggas)"
    WOOD_PELLETS     = "Wood pellet boiler (Pelletkessel)"
    DISTRICT_HEATING = "District heating (Fernwärme)"
    HEAT_PUMP        = "Heat pump (Wärmepumpe)"


HEATING_CARRIER: dict[HeatingSystem, str] = {
    HeatingSystem.GAS_BOILER:       "natural_gas",
    HeatingSystem.GAS_CONDENSING:   "natural_gas",
    HeatingSystem.OIL_BOILER:       "heating_oil",
    HeatingSystem.LPG_BOILER:       "lpg",
    HeatingSystem.WOOD_PELLETS:     "wood_pellets",
    HeatingSystem.DISTRICT_HEATING: "district_heating",
    HeatingSystem.HEAT_PUMP:        "electricity",
}

FOSSIL_BOILERS = {
    HeatingSystem.GAS_BOILER, HeatingSystem.GAS_CONDENSING,
    HeatingSystem.OIL_BOILER, HeatingSystem.LPG_BOILER,
}
NON_CONDENSING_BOILERS = {
    HeatingSystem.GAS_BOILER, HeatingSystem.OIL_BOILER, HeatingSystem.LPG_BOILER,
}


class WaermeplanPathway(Enum):
    HEAT_PUMP        = "Decentral / heat pump area"
    DISTRICT_HEATING = "District heating area (Wärmenetzgebiet)"
    HYDROGEN         = "Hydrogen network area (Wasserstoffnetzgebiet)"
    UNKNOWN          = "Not yet designated / unknown"


class AutomationClass(Enum):
    """EN 15232 / ISO 52120-1 building automation efficiency class."""
    A = "A — High energy performance"
    B = "B — Advanced"
    C = "C — Standard"
    D = "D — Non energy efficient"


@dataclass
class GermanBuilding:
    """A building analysed under the EU-Germany locale. Units: m², kWh, €."""
    name: str
    building_type: BuildingType
    plz: str
    city: str
    din_zone: int
    area_m2: float

    num_floors: int = 3
    year_built: int = 1985

    # Annual consumption (final energy, kWh) and prices (€/kWh, excl. CO₂ levy)
    electricity_kwh: float = 0.0
    heating_system: HeatingSystem = HeatingSystem.GAS_BOILER
    heating_fuel_kwh: float = 0.0      # 0 for heat pumps (their use is in electricity_kwh)
    electricity_rate: float = 0.28
    heating_fuel_rate: float = 0.085
    district_heating_rate: float = 0.115
    district_heating_ef: float = 0.150  # kg CO₂/kWh of the local network
    district_heating_available: bool = False

    # Systems & condition
    flow_temp_c: int = 70               # design supply (Vorlauf) temperature
    boiler_age_years: int = 20
    # Dwellings / independent units (Wohnungen / selbständige Nutzungseinheiten); decides
    # whether GModG §60b/§60c apply (≥6). None = unknown.
    num_units: Optional[int] = None
    hydraulic_balancing_done: bool = False
    facade_insulated: bool = False
    window_type: str = "double"         # single | double | triple
    roof_insulated: bool = False
    has_unheated_basement: bool = True
    has_mechanical_ventilation: bool = False
    ventilation_heat_recovery: bool = False
    has_mechanical_cooling: bool = False
    cooling_system_age_years: int = 0
    lighting_led: bool = False
    automation_class: AutomationClass = AutomationClass.D
    has_pv: bool = False
    has_solar_thermal: bool = False

    # Funding eligibility
    has_isfp: bool = False                      # individueller Sanierungsfahrplan in place
    owner_occupied_residential: bool = False    # BEG speed/income bonuses
    income_bonus_eligible: bool = False
    heat_pump_efficiency_bonus: bool = True     # natural refrigerant / ground source planned

    # Heat planning
    waermeplan_pathway: WaermeplanPathway = WaermeplanPathway.UNKNOWN
    municipality_population_class: Optional[str] = None   # "over_100k" | "up_to_100k"

    budget_tier: BudgetTier = BudgetTier.MODERATE

    def __post_init__(self):
        if self.area_m2 <= 0:
            raise ValueError(f"area_m2 must be positive, got {self.area_m2}")
        if self.electricity_kwh < 0 or self.heating_fuel_kwh < 0:
            raise ValueError("energy consumption must be non-negative")
        if self.din_zone not in range(1, 16):
            raise ValueError(f"din_zone must be 1–15, got {self.din_zone}")
        if self.num_floors < 1:
            raise ValueError("num_floors must be at least 1")
        if self.num_units is not None and self.num_units < 1:
            raise ValueError("num_units must be at least 1 when given")
        if self.window_type not in ("single", "double", "triple"):
            raise ValueError(f"window_type must be single/double/triple, got {self.window_type!r}")

    @property
    def heating_carrier(self) -> str:
        return HEATING_CARRIER[self.heating_system]

    @property
    def gross_area_sf(self) -> float:
        """Area in ft² — for shared code paths that expect US units."""
        return self.area_m2 * 10.7639

    @property
    def footprint_m2(self) -> float:
        return self.area_m2 / self.num_floors


@dataclass
class GermanECM(ECMRecord):
    """German ECM record (data/ecm_database_de.json)."""
    name_de: str = ""
    beg_funding_rate: float = 0.0          # base BEG/BAFA subsidy %, 0 if not funded
    beg_category: str = "none"             # "BEG EM", "BEG WG", "BEG NWG" or "none"
    beg_rate_with_heat_pump: Optional[float] = None   # e.g. H02: 20% when combined with a heat pump
    beg_bonuses: list[str] = field(default_factory=list)  # subset of efficiency/speed/income
    beg_funded_share: float = 1.0          # share of cost eligible (hybrid: heat pump part)
    geg_reference: str = ""
    isfp_bonus: bool = False
    scope_label: str = ""                  # spec label: "Scope 1", "Scope 2", "Both", "1→2"
    phase: int = 1
    phase_note: str = ""
    prerequisites: list[str] = field(default_factory=list)       # hard: must be done first
    ordered_after: list[str] = field(default_factory=list)       # soft: if both selected, these go first
    companions: list[str] = field(default_factory=list)          # must be co-selected
    includes: list[str] = field(default_factory=list)            # package replaces these
    excluded_by: list[str] = field(default_factory=list)
    applicability: list[str] = field(default_factory=list)       # predicate names
    effects: list[dict] = field(default_factory=list)            # energy model, see engine
    sizing: dict = field(default_factory=dict)                   # cost-quantity model
    cost_low_eur: float = 0.0
    cost_high_eur: float = 0.0
    payback_spec: str = ""
    assumptions: list[str] = field(default_factory=list)


@dataclass
class GermanAppliedECM(AppliedECM):
    """AppliedECM with German financial and energy detail. Money is EUR."""
    beg_rate_pct: float = 0.0
    beg_subsidy_eur: float = 0.0
    isfp_bonus_eur: float = 0.0
    co2_cost_savings_yr1_eur: float = 0.0
    energy_delta_kwh: dict = field(default_factory=dict)  # carrier → kWh/yr saved (negative = added)
    final_energy_savings_kwh: float = 0.0
    quantity: float = 0.0
    quantity_unit: str = ""
    schedule_note: str = ""
    pv_export_kwh: float = 0.0            # PV kWh exported (negative = shifted to self-use)
    feed_in_eur_per_kwh: float = 0.0
    maintenance_pct: float = 0.0
    cost_reference: str = ""              # basis of the installed cost estimate


@dataclass
class GermanNormalizedEnergy(NormalizedEnergy):
    """NormalizedEnergy plus German benchmarking (kWh/m², EPC class, GEG)."""
    area_m2: float = 0.0
    din_zone: int = 4
    din_zone_hdd: int = 0
    heating_system: str = ""
    heating_carrier: str = ""
    electricity_kwh: float = 0.0
    heating_fuel_kwh: float = 0.0
    final_energy_kwh: float = 0.0
    primary_energy_kwh: float = 0.0
    final_eui_kwh_m2: float = 0.0
    primary_eui_kwh_m2: float = 0.0
    climate_adjusted_final_eui_kwh_m2: float = 0.0
    epc_class: str = ""
    epc_rating: str = ""
    epc_benchmark_only: bool = True      # non-residential: no official letter class
    geg_reference_primary_kwh_m2: Optional[float] = None
    co2_levy_eur: float = 0.0
    end_use_kwh: dict = field(default_factory=dict)  # end use → {carrier: kWh}
