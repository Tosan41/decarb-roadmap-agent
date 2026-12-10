"""
German locale data models.

GermanECM / GermanAppliedECM / GermanNormalizedEnergy extend the shared
records so the rest of the pipeline (phasing, glide path, SBTi, outputs)
handles German results unchanged; the extra fields carry the German
regulatory and financial detail.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date
from enum import Enum
from typing import Optional

from src.local_inputs import LocalInputs
from src.models import AppliedECM, BudgetTier, BuildingType, ECMRecord, NormalizedEnergy


class HeatingSystem(Enum):
    GAS_BOILER       = "Gas boiler — standard (Gas-Konstanttemperatur/Niedertemperatur)"
    GAS_CONDENSING   = "Gas condensing boiler (Gas-Brennwertkessel)"
    OIL_BOILER       = "Oil boiler (Ölkessel)"
    LPG_BOILER       = "LPG boiler (Flüssiggas)"
    WOOD_PELLETS     = "Wood pellet boiler (Pelletkessel)"
    DISTRICT_HEATING = "District heating (Fernwärme)"
    HEAT_PUMP        = "Heat pump (Wärmepumpe)"
    ELECTRIC_RESISTANCE = "Electric resistance heating (Elektroheizung / Nachtspeicher)"


HEATING_CARRIER: dict[HeatingSystem, str] = {
    HeatingSystem.GAS_BOILER:       "natural_gas",
    HeatingSystem.GAS_CONDENSING:   "natural_gas",
    HeatingSystem.OIL_BOILER:       "heating_oil",
    HeatingSystem.LPG_BOILER:       "lpg",
    HeatingSystem.WOOD_PELLETS:     "wood_pellets",
    HeatingSystem.DISTRICT_HEATING: "district_heating",
    HeatingSystem.HEAT_PUMP:        "electricity",
    HeatingSystem.ELECTRIC_RESISTANCE: "electricity",
}

FOSSIL_BOILERS = {
    HeatingSystem.GAS_BOILER, HeatingSystem.GAS_CONDENSING,
    HeatingSystem.OIL_BOILER, HeatingSystem.LPG_BOILER,
}
NON_CONDENSING_BOILERS = {
    HeatingSystem.GAS_BOILER, HeatingSystem.OIL_BOILER, HeatingSystem.LPG_BOILER,
}


# Cooling system of the site. "none" is the European default: most German non-residential
# buildings are heated only. "unknown" counts as cooled only for building types where
# cooling is expected (COOLING_EXPECTED_TYPES) — a labelled assumption.
COOLING_SYSTEMS: dict[str, str] = {
    "none":     "None",
    "split":    "Split / multi-split AC",
    "chiller":  "Chiller (central)",
    "vrf":      "VRF system",
    "fan_coil": "Fan coil units",
    "other":    "Other",
    "unknown":  "Don't know",
}
COOLING_EXPECTED_TYPES = {BuildingType.DATA_CENTER, BuildingType.HEALTHCARE,
                          BuildingType.LABORATORY}

# How the heating system was stated: chosen directly, or modelled from the main fuel
# because the user picked "Other / mixed" or "Don't know".
HEATING_BASIS = ("stated", "other_mixed", "unknown")
HEAT_PUMP_SOURCES = ("air", "ground")


class WaermeplanPathway(Enum):
    HEAT_PUMP        = "Decentral / heat pump area"
    DISTRICT_HEATING = "District heating area (Wärmenetzgebiet)"
    HYDROGEN         = "Hydrogen network area (Wasserstoffnetzgebiet)"
    UNKNOWN          = "Not yet designated / unknown"


@dataclass
class EpcEvidence:
    """The building's actual Energieausweis (energy performance certificate) — the evidence
    a minimum-performance rule is checked against (EPBD Art. 9(1)). Values as printed."""
    certificate_id: str                       # Registriernummer
    issued: date
    kind: str = "Verbrauchsausweis"           # Verbrauchsausweis | Bedarfsausweis
    primary_kwh_m2: Optional[float] = None
    final_kwh_m2: Optional[float] = None
    efficiency_class: Optional[str] = None    # only if printed on the certificate

    def value(self, metric: str) -> Optional[float]:
        return self.primary_kwh_m2 if metric == "primary" else self.final_kwh_m2


def cooling_present(cooling_system: str, building_type: BuildingType) -> bool:
    """Whether the site counts as mechanically cooled for measure eligibility."""
    if cooling_system == "none":
        return False
    if cooling_system == "unknown":
        return building_type in COOLING_EXPECTED_TYPES
    return True


class AutomationClass(Enum):
    """EN 15232 / ISO 52120-1 building automation efficiency class."""
    A = "A — High energy performance"
    B = "B — Advanced"
    C = "C — Standard"
    D = "D — Non energy efficient"


@dataclass
class GermanBuilding:
    """A site in the European workflow. Units: m², kWh, site currency.

    Germany (country "DE", or no country) is fully localised. Any other European
    country runs engineering screening: German tariffs, factors, costs, grants,
    benchmarks and rules are NOT applied; ``local_inputs`` supplies what is needed.
    ``plz`` holds the postcode for every country; ``din_zone`` applies to Germany only.
    """
    name: str
    building_type: BuildingType
    plz: str
    city: str
    din_zone: Optional[int]
    area_m2: float

    num_floors: int = 3
    year_built: int = 1985

    # Annual consumption (final energy, kWh) and prices (€/kWh, excl. CO₂ levy)
    electricity_kwh: float = 0.0
    heating_system: HeatingSystem = HeatingSystem.GAS_BOILER
    heating_fuel_kwh: float = 0.0      # 0 for heat pumps (their use is in electricity_kwh)
    # Basis of the gas kWh as entered: "gross" (billed, Brennwert, Hs) or "net" (Heizwert, Hi).
    # A net figure is converted once, below, so heating_fuel_kwh is always billed kWh;
    # heating_fuel_kwh_entered keeps the original (and marks the conversion as done).
    gas_input_basis: str = "gross"
    heating_fuel_kwh_entered: Optional[float] = None
    electricity_rate: float = 0.28
    heating_fuel_rate: float = 0.085   # gas: per billed (Hs) kWh
    # Does heating_fuel_rate already contain the CO₂ charge (gas/oil/LPG)? "excluded" |
    # "included" | "not_recorded" (treated as excluded, and flagged). tariff_co2_price = the
    # €/t inside the tariff, if the bill states it.
    fuel_tariff_co2: str = "not_recorded"
    tariff_co2_price: Optional[float] = None
    district_heating_rate: float = 0.115
    district_heating_ef: float = 0.150  # kg CO₂/kWh of the local network
    # User-stated: a network connection is available at the site. Without an operator
    # confirmation (dh_connection_evidence) it is treated as a scenario assumption.
    district_heating_available: bool = False
    dh_connection_evidence: str = ""             # operator confirmation reference, e.g. letter no.
    dh_connection_confirmed_on: Optional[date] = None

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
    # Cooling system type (COOLING_SYSTEMS key). When given it decides has_mechanical_cooling;
    # None (legacy inputs) keeps the flag as supplied.
    cooling_system: Optional[str] = None
    # How heating_system was stated (HEATING_BASIS); heat pump source if one is installed.
    heating_system_basis: str = "stated"
    heat_pump_source: Optional[str] = None
    lighting_led: bool = False
    automation_class: AutomationClass = AutomationClass.D
    has_pv: bool = False
    has_solar_thermal: bool = False

    # Funding eligibility
    has_isfp: bool = False                      # individueller Sanierungsfahrplan in place
    owner_occupied_residential: bool = False    # BEG speed/income bonuses
    income_bonus_eligible: bool = False
    heat_pump_efficiency_bonus: bool = True     # natural refrigerant / ground source planned

    # The actual Energieausweis, if provided — needed for any building-level MEPS finding
    epc_evidence: Optional[EpcEvidence] = None

    # Heat planning. The pathway to MODEL: a verified designation, or a labelled scenario.
    waermeplan_pathway: WaermeplanPathway = WaermeplanPathway.UNKNOWN
    municipality_population_class: Optional[str] = None   # "over_100k" | "up_to_100k"

    budget_tier: BudgetTier = BudgetTier.MODERATE

    # Country & location (site-level). None = portfolio default, else Germany.
    country: Optional[str] = None
    currency: Optional[str] = None               # ISO 4217; None = country default
    municipality: str = ""
    region: str = ""                             # region / Bundesland, optional
    electricity_market: Optional[str] = None     # bidding zone of the buyer load
    local_inputs: LocalInputs = field(default_factory=LocalInputs)

    @property
    def is_germany(self) -> bool:
        """Fully localised German workflow (no country = Germany for legacy inputs)."""
        return self.country in (None, "DE")

    def __post_init__(self):
        if self.area_m2 <= 0:
            raise ValueError(f"area_m2 must be positive, got {self.area_m2}")
        if self.electricity_kwh < 0 or self.heating_fuel_kwh < 0:
            raise ValueError("energy consumption must be non-negative")
        if self.gas_input_basis not in ("gross", "net"):
            raise ValueError("gas_input_basis must be gross or net")
        if self.gas_input_basis == "net" and self.heating_fuel_kwh_entered is None \
                and self.is_germany and self.heating_carrier == "natural_gas":
            from src.de.constants import GAS_HI_PER_HS
            self.heating_fuel_kwh_entered = self.heating_fuel_kwh
            self.heating_fuel_kwh = self.heating_fuel_kwh / GAS_HI_PER_HS
        if self.din_zone is not None and self.din_zone not in range(1, 16):
            raise ValueError(f"din_zone must be 1–15, got {self.din_zone}")
        if self.country is not None:
            from src.country import normalise_country, country
            self.country = normalise_country(self.country)
            if self.country and not country(self.country).is_european:
                raise ValueError(f"{self.country} sites use the US workflow, not the European one")
        if self.num_floors < 1:
            raise ValueError("num_floors must be at least 1")
        if self.num_units is not None and self.num_units < 1:
            raise ValueError("num_units must be at least 1 when given")
        if self.window_type not in ("single", "double", "triple"):
            raise ValueError(f"window_type must be single/double/triple, got {self.window_type!r}")
        if self.fuel_tariff_co2 not in ("excluded", "included", "not_recorded"):
            raise ValueError("fuel_tariff_co2 must be excluded, included or not_recorded")
        if self.tariff_co2_price is not None and self.tariff_co2_price < 0:
            raise ValueError("tariff_co2_price must be non-negative")
        if self.heating_system_basis not in HEATING_BASIS:
            raise ValueError(f"heating_system_basis must be one of {HEATING_BASIS}")
        if self.heat_pump_source is not None and self.heat_pump_source not in HEAT_PUMP_SOURCES:
            raise ValueError(f"heat_pump_source must be one of {HEAT_PUMP_SOURCES}")
        if self.heating_system == HeatingSystem.ELECTRIC_RESISTANCE \
                and self.heating_fuel_kwh > self.electricity_kwh:
            raise ValueError("electric heating kWh is part of the electricity total and cannot "
                             "exceed it")
        if self.cooling_system is not None:
            if self.cooling_system not in COOLING_SYSTEMS:
                raise ValueError(f"cooling_system must be one of {list(COOLING_SYSTEMS)}")
            self.has_mechanical_cooling = cooling_present(self.cooling_system, self.building_type)
            if not self.has_mechanical_cooling:
                self.cooling_system_age_years = 0

    @property
    def heating_carrier(self) -> str:
        return HEATING_CARRIER[self.heating_system]

    @property
    def is_hydronic(self) -> bool:
        """Water-based heat distribution. Direct electric heating has none, so hydraulic
        balancing, pipe insulation, circulation pumps and room valves do not apply."""
        return self.heating_system != HeatingSystem.ELECTRIC_RESISTANCE

    @property
    def input_assumptions(self) -> list[str]:
        """Labelled assumptions that follow from how heating and cooling were entered."""
        out = []
        if self.heating_system_basis != "stated":
            how = "Other / mixed" if self.heating_system_basis == "other_mixed" else "Don't know"
            out.append(f"Heating system entered as '{how}': modelled as {self.heating_system.value} "
                       "from the main heating fuel (assumption). Confirm the system before relying "
                       "on heating-system measures.")
        if self.cooling_system == "unknown":
            out.append("Cooling system entered as 'Don't know': "
                       + (f"{self.building_type.value} buildings usually have mechanical cooling, so "
                          "cooling measures are screened (assumption)."
                          if self.has_mechanical_cooling else
                          "treated as no mechanical cooling, so no cooling measures are recommended "
                          "(assumption)."))
        if self.heating_system == HeatingSystem.ELECTRIC_RESISTANCE:
            out.append("Electric resistance heating: the heating electricity is priced at the site "
                       "electricity rate (a separate heating-electricity tariff, e.g. Heizstrom, is not "
                       "modelled).")
        return out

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
    benchmark_assessed: bool = True      # False outside Germany: no benchmark applied
    geg_reference_primary_kwh_m2: Optional[float] = None
    co2_levy_eur: float = 0.0
    end_use_kwh: dict = field(default_factory=dict)  # end use → {carrier: kWh}
