"""
Decarbonization Roadmap Generator — Data Models (Section 2).
"""

from __future__ import annotations
from dataclasses import dataclass, field
from typing import Optional
from enum import Enum


# ---------------------------------------------------------------------------
# Enumerations
# ---------------------------------------------------------------------------

class BuildingType(Enum):
    OFFICE = "Office"
    RETAIL = "Retail"
    HEALTHCARE = "Healthcare"
    EDUCATION = "Education"
    INDUSTRIAL = "Industrial"
    DATA_CENTER = "Data center"
    WAREHOUSE = "Warehouse"
    TRANSIT = "Transit"
    HOSPITALITY = "Hospitality"
    MULTIFAMILY = "Multifamily"
    GOVERNMENT = "Government"
    LABORATORY = "Laboratory"
    GROCERY = "Grocery"
    RESTAURANT = "Restaurant"
    WORSHIP = "Worship"
    MIXED_USE = "Mixed use"


class ClimateZone(Enum):
    """ASHRAE 90.1 climate zones."""
    CZ_1A = "1A — Very hot, humid"
    CZ_2A = "2A — Hot, humid"
    CZ_2B = "2B — Hot, dry"
    CZ_3A = "3A — Warm, humid"
    CZ_3B = "3B — Warm, dry"
    CZ_3C = "3C — Warm, marine"
    CZ_4A = "4A — Mixed, humid"
    CZ_4B = "4B — Mixed, dry"
    CZ_4C = "4C — Mixed, marine"
    CZ_5A = "5A — Cool, humid"
    CZ_5B = "5B — Cool, dry"
    CZ_6A = "6A — Cold, humid"
    CZ_6B = "6B — Cold, dry"
    CZ_7 = "7 — Very cold"
    CZ_8 = "8 — Subarctic/Arctic"


class FuelType(Enum):
    ELECTRICITY = "Electricity"
    NATURAL_GAS = "Natural gas"
    FUEL_OIL_2 = "Fuel oil #2"
    FUEL_OIL_4 = "Fuel oil #4"
    PROPANE = "Propane"
    STEAM = "District steam"
    CHILLED_WATER = "District chilled water"
    BIOMASS = "Biomass/wood"
    COAL = "Coal"


class BudgetTier(Enum):
    LOW_COST = "Low cost only"
    MODERATE = "Moderate investment"
    AGGRESSIVE = "Aggressive investment"
    DEEP_RETROFIT = "Deep retrofit"


class ScopeImpact(Enum):
    SCOPE_1_ONLY  = "Scope 1"       # gas/combustion reduction
    SCOPE_2_ONLY  = "Scope 2"       # electricity reduction
    SCOPE_1_AND_2 = "Scope 1 & 2"  # envelope — reduces both
    SCOPE_1_TO_2  = "Scope 1 → 2"  # electrification — shifts gas to electric


class Locale(Enum):
    """Workflow (analysis engine and units), NOT the country. Country is a site-level
    field (src/country.py): US sites run the US engine; European sites run the
    European engine — fully localised for Germany, engineering screening elsewhere.
    The member name DE is kept for compatibility; it means the European workflow."""
    US = "United States"
    DE = "Europe"


class SBTiCategory(Enum):
    """SBTi V2.0 company category — determines required targets and neutralization obligations."""
    CATEGORY_A = "Category A"  # Large companies (all countries) + medium from high-income countries
    CATEGORY_B = "Category B"  # Small companies (all countries) + medium from lower-income countries


# ---------------------------------------------------------------------------
# Building profile (Section 2.1)
# ---------------------------------------------------------------------------

@dataclass
class BuildingProfile:
    """Single building/facility in a client's portfolio."""
    name: str
    building_type: BuildingType
    climate_zone: ClimateZone
    state: str
    city: str
    zip_code: str

    gross_area_sf: float
    num_floors: int = 1
    year_built: int = 1990
    last_major_renovation: Optional[int] = None

    electricity_kwh: float = 0.0
    natural_gas_therms: float = 0.0
    other_fuels: dict = field(default_factory=dict)

    electricity_rate: float = 0.12
    gas_rate: float = 1.20
    demand_charge: float = 0.0
    peak_demand_kw: float = 0.0

    has_bms: bool = False
    hvac_type: Optional[str] = None
    hvac_age_years: Optional[int] = None
    lighting_type: Optional[str] = None
    roof_type: Optional[str] = None
    roof_condition: Optional[str] = None
    insulation_level: Optional[str] = None
    window_type: Optional[str] = None
    has_solar_pond: bool = False        # user-confirmed pond or basin that can take floating solar

    operating_hours_per_week: int = 60
    occupancy_pct: float = 0.80
    budget_tier: BudgetTier = BudgetTier.MODERATE

    # Country & location (site-level). None = portfolio default, else US.
    country: Optional[str] = None
    municipality: Optional[str] = None
    electricity_market: Optional[str] = None     # ISO/RTO or utility territory, if known

    def __post_init__(self):
        if self.country is not None:
            from src.country import normalise_country
            self.country = normalise_country(self.country)
            if self.country and self.country != "US":
                raise ValueError(f"{self.country} sites use the European workflow, not the US one")
        if self.gross_area_sf <= 0:
            raise ValueError(f"gross_area_sf must be positive, got {self.gross_area_sf}")
        if self.electricity_kwh < 0:
            raise ValueError(f"electricity_kwh must be non-negative, got {self.electricity_kwh}")
        if self.natural_gas_therms < 0:
            raise ValueError(f"natural_gas_therms must be non-negative")
        if not (0.0 < self.occupancy_pct <= 1.0):
            raise ValueError(f"occupancy_pct must be (0, 1], got {self.occupancy_pct}")


@dataclass
class PortfolioInput:
    """Client's full building portfolio for analysis."""
    client_name: str
    buildings: list[BuildingProfile]
    target_reduction_pct: float = 50.0
    target_year: int = 2035
    base_year: int = 2024
    discount_rate: float = 0.06
    carbon_price: float = 51.0              # legacy, not used in any calculation
    include_renewables: bool = True
    include_electrification: bool = True
    locale: Locale = Locale.US
    co2_price_escalation_eur: float = 10.0  # DE: assumed EU ETS 2 €/t increase per year after 2027
    carbon_cost_enabled: bool = True        # European sites: add the regulatory / site carbon cost
    # Optional internal carbon price (src.carbon.InternalCarbonPrice): a sensitivity, never
    # part of the headline payback or NPV
    internal_carbon: Optional[object] = None
    # US: facts for the §48E solar credit (src.us_credits.FederalSolarInputs); None = unverified
    federal_solar: Optional[object] = None
    # Optional gross capital budget in the locale currency (US $, DE €) → funded package
    # next to the full roadmap. None = full technical roadmap only. budget_phases = N
    # covers Phases 1..N. capital_budget_eur is the earlier (DE-only) name, still accepted.
    capital_budget: Optional[float] = None
    budget_phases: int = 1
    capital_budget_eur: Optional[float] = None

    # Country & currency (portfolio level). default_country applies only to sites that
    # have no country of their own. reporting_currency defaults to USD (US) / EUR (Europe).
    # fx_rates (src.country.FxRate) are required when sites use another currency.
    default_country: Optional[str] = None
    reporting_currency: Optional[str] = None
    fx_rates: list = field(default_factory=list)
    interface_language: str = "en"            # UI setting; independent of country

    # SBTi V2.0 fields
    sbti_category: SBTiCategory = SBTiCategory.CATEGORY_A
    sbti_net_zero_year: int = 2050
    scope3_footprint_tons: float = 0.0  # total Scope 1-3 footprint for neutralization calc

    def __post_init__(self):
        if not self.buildings:
            raise ValueError("Portfolio must contain at least one building")
        if not (0 < self.target_reduction_pct <= 100):
            raise ValueError(f"target_reduction_pct must be (0, 100], got {self.target_reduction_pct}")
        if self.target_year <= self.base_year:
            raise ValueError("target_year must be after base_year")
        if self.capital_budget is None:
            self.capital_budget = self.capital_budget_eur
        self._resolve_site_countries()
        if self.capital_budget is not None and self.capital_budget < 0:
            raise ValueError("capital_budget must be non-negative")

    @property
    def regulatory_escalation(self) -> Optional[float]:
        """€/t per year for the regulatory path; None = carbon cost switched off."""
        return self.co2_price_escalation_eur if self.carbon_cost_enabled else None

    def _resolve_site_countries(self) -> None:
        """Site country wins; ``default_country`` fills only sites without one; legacy
        inputs keep their workflow's country (US model → US, European model → DE).
        Records how each site's country was set in ``country_basis``."""
        from src.country import country, normalise_country
        self.default_country = normalise_country(self.default_country)
        self.country_basis = {}
        for b in self.buildings:
            us_site = isinstance(b, BuildingProfile)
            if getattr(b, "country", None):
                self.country_basis[b.name] = "site"
                continue
            if self.default_country:
                prof = country(self.default_country)
                if prof.is_european == us_site:
                    raise ValueError(
                        f"Site {b.name!r} has no country and the portfolio default "
                        f"{self.default_country} belongs to the other workflow — set the "
                        "site's country.")
                b.country = self.default_country
                self.country_basis[b.name] = "portfolio default"
            else:
                b.country = "US" if us_site else "DE"
                self.country_basis[b.name] = ("workflow default (US input)" if us_site
                                              else "workflow default (German input)")


# ---------------------------------------------------------------------------
# Normalized energy (Section 2.2)
# ---------------------------------------------------------------------------

@dataclass
class NormalizedEnergy:
    """Normalized energy profile for a single building."""
    building_name: str

    total_kbtu: float
    total_source_kbtu: float
    site_eui: float
    source_eui: float

    electricity_kbtu: float
    gas_kbtu: float
    other_kbtu: float

    weather_normalized_eui: float
    hdd_65: float
    cdd_65: float

    energy_star_score: Optional[float]
    cbecs_median_eui: float
    cbecs_percentile: float
    eui_vs_median_pct: float

    total_energy_cost: float
    cost_per_sf: float

    electricity_co2_tons: float
    gas_co2_tons: float
    other_co2_tons: float
    total_co2_tons: float
    carbon_intensity: float

    estimated_end_use_breakdown: dict

    # Explicit scope split. None → Scope 1 = gas, Scope 2 = electricity (US model).
    # Set by locales where purchased heat (district heating) is Scope 2.
    scope1_co2_tons: Optional[float] = None
    scope2_co2_tons: Optional[float] = None

    @property
    def scope1_tons(self) -> float:
        return self.gas_co2_tons if self.scope1_co2_tons is None else self.scope1_co2_tons

    @property
    def scope2_tons(self) -> float:
        return self.electricity_co2_tons if self.scope2_co2_tons is None else self.scope2_co2_tons


# ---------------------------------------------------------------------------
# ECM record — core knowledge base record (Section 2.3)
# ---------------------------------------------------------------------------

@dataclass
class ECMRecord:
    """Single energy conservation measure in the universal database."""

    ecm_id: str
    name: str
    description: str
    domain: str
    sub_domain: str

    applicable_building_types: list[BuildingType]
    applicable_climate_zones: list[ClimateZone] = field(default_factory=list)
    min_building_size_sf: float = 0
    max_building_size_sf: float = float("inf")
    required_existing_equipment: list[str] = field(default_factory=list)
    excluded_if_exists: list[str] = field(default_factory=list)

    savings_pct_low: float = 0.0
    savings_pct_mid: float = 0.0
    savings_pct_high: float = 0.0
    savings_fuel: FuelType = FuelType.ELECTRICITY
    affected_end_use: str = ""
    pct_of_end_use: float = 1.0

    climate_adjustments: dict = field(default_factory=dict)

    cost_per_unit: float = 0.0
    cost_unit: str = "sf"
    cost_tier: str = "Medium"
    regional_cost_factor: float = 1.0

    useful_life_years: int = 15
    annual_maintenance_pct: float = 0.01

    common_utility_rebate: bool = False
    typical_rebate_per_unit: float = 0.0

    interaction_group: str = ""
    interaction_type: str = "none"
    interaction_factor: float = 1.0

    prerequisite_ecms: list[str] = field(default_factory=list)
    sequence_priority: int = 50

    scope_impact: "ScopeImpact | None" = None  # auto-derived if None

    # Energy-accounting model (US; see data/generate_ecm_db.py and src/us_engine.py)
    segment: str = ""                 # niche part of the end use ("" = whole end use)
    model: str = "reduce"             # reduce | convert | generate | exclude
    conversion: Optional[dict] = None  # convert: end_use, segment, share, elec_per_fuel
    exclusion_reason: str = ""
    overlap_family: str = ""          # controls family whose combined cut is capped
    quantity_basis: Optional[list] = None  # [basis, factor] — see financial_engine._unit_quantity

    code_baseline: str = ""
    exceeds_code: bool = True
    ipmvp_option: str = ""
    data_source: str = ""
    confidence_level: str = "medium"
    last_updated: str = ""
    notes: str = ""


@dataclass
class AppliedECM:
    """ECM as applied to a specific building with calculated values."""
    ecm: ECMRecord
    building: BuildingProfile

    annual_energy_savings_kbtu: float
    annual_energy_savings_pct: float
    annual_cost_savings: float
    annual_co2_savings_tons: float

    installed_cost: float
    net_cost_after_incentives: float
    annual_maintenance: float

    simple_payback_years: float
    npv: float
    irr: Optional[float]
    lcoe: float
    mac: float

    recommended_phase: int
    implementation_year: int

    # Defaulted fields below — must stay after all required fields
    scope1_co2_savings_tons: float = 0.0
    scope2_co2_savings_tons: float = 0.0
    interaction_adjusted: bool = False
    pre_interaction_savings_pct: float = 0.0
    interaction_note: str = ""
    elec_kwh_saved: float = 0.0      # interactive, negative = added (electrification)
    gas_therms_saved: float = 0.0
    quantity: float = 0.0            # priced quantity (cost_unit) — shown in the workbook
    # Ranks measures. DE: NPV on the fixed reference CO₂ path; US solar: NPV before a federal credit
    ranking_npv: Optional[float] = None
    # US federal solar credit included in net cost (src/us_credits.py)
    federal_credit: float = 0.0
    federal_rate: float = 0.0
    federal_basis_pct: float = 0.0
    federal_status: str = ""
    annual_cost_savings_exact: Optional[float] = None   # unrounded, for the reconciliation


# ---------------------------------------------------------------------------
# Roadmap output (Section 2.4)
# ---------------------------------------------------------------------------

@dataclass
class RoadmapPhase:
    """Single phase of the decarbonization roadmap."""
    phase_number: int
    phase_name: str
    start_year: int
    end_year: int

    ecms: list[AppliedECM]

    total_installed_cost: float
    total_net_cost: float
    total_annual_savings: float
    total_co2_reduction_tons: float
    cumulative_co2_reduction_pct: float
    phase_simple_payback: float
    phase_npv: float


@dataclass
class DecarbRoadmap:
    """Complete decarbonization roadmap output."""
    portfolio: PortfolioInput
    normalized_buildings: list[NormalizedEnergy]

    baseline_co2_tons: float
    baseline_energy_kbtu: float
    baseline_cost: float

    phases: list[RoadmapPhase]
    all_ecms: list[AppliedECM]

    annual_emissions: dict        # year → total tCO2e
    annual_scope1_emissions: dict  # year → Scope 1 tCO2e (gas)
    annual_scope2_emissions: dict  # year → Scope 2 tCO2e (electricity)
    annual_costs: dict
    cumulative_investment: dict

    baseline_scope1_tons: float    # gas combustion CO2 at baseline
    baseline_scope2_tons: float    # electricity CO2 at baseline

    total_co2_reduction_tons: float
    total_co2_reduction_pct: float
    total_installed_cost: float
    total_net_cost: float
    total_annual_savings: float
    portfolio_npv: float
    portfolio_irr: Optional[float]

    target_met: bool
    remaining_gap_tons: float
    remaining_gap_pct: float
    remaining_scope1_tons: float = 0.0
    remaining_scope2_tons: float = 0.0
    scope_targets: dict = field(default_factory=dict)  # per-scope target/achieved/gap (SBTi V2.0)
    gap_closure_options: list[str] = field(default_factory=list)
    gap_closure_plan: dict = field(default_factory=dict)

    # SBTi V2.0 outputs
    sbti_target_comparison: dict = field(default_factory=dict)   # V1.3.1 vs V2.0 side-by-side
    neutralization_schedule: dict = field(default_factory=dict)  # Category A neutralization milestones
    barriers_and_levers: dict = field(default_factory=dict)      # barriers & levers for SBTi progress reporting

    # Locale-specific results (e.g. DE: Wärmeplan check, GModG heating-law path, EPC before/after)
    locale_details: dict = field(default_factory=dict)

    # DE: budget-constrained view (src/de/budget.py FundedPackage); None without a budget
    funded_package: Optional[object] = None
