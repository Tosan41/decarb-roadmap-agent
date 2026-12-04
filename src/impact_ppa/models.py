"""
Impact PPA Co-Benefits Quantification Agent — Data Models
All data models from Section 2 of the technical specification.
"""

from dataclasses import dataclass, field
from typing import Optional
from enum import Enum


# ---------------------------------------------------------------------------
# Enumerations
# ---------------------------------------------------------------------------

class Technology(Enum):
    SOLAR_UTILITY = "Solar PV (utility-scale)"
    SOLAR_DISTRIBUTED = "Solar PV (distributed)"
    ONSHORE_WIND = "Onshore wind"
    OFFSHORE_WIND = "Offshore wind"
    BATTERY_STORAGE = "Battery storage"
    SOLAR_STORAGE = "Solar + storage"
    GEOTHERMAL = "Geothermal"
    BIOMASS = "Biomass"


class OfftakeStructure(Enum):
    PHYSICAL_PPA = "Physical PPA"
    VPPA = "Virtual PPA (VPPA)"
    AGGREGATED_PPA = "Aggregated PPA"
    BUNDLED_RECS = "Bundled RECs"
    COMMUNITY_SOLAR = "Community solar"


# ---------------------------------------------------------------------------
# Default capacity factors by technology (Section 2.2)
# ---------------------------------------------------------------------------

CAPACITY_FACTORS: dict[Technology, float] = {
    Technology.SOLAR_UTILITY: 0.25,
    Technology.SOLAR_DISTRIBUTED: 0.18,
    Technology.ONSHORE_WIND: 0.34,
    Technology.OFFSHORE_WIND: 0.42,
    Technology.BATTERY_STORAGE: 0.0,   # storage doesn't generate
    Technology.SOLAR_STORAGE: 0.23,
    Technology.GEOTHERMAL: 0.90,
    Technology.BIOMASS: 0.83,
}


# ---------------------------------------------------------------------------
# Project profile (user input) — Section 2.1
# ---------------------------------------------------------------------------

@dataclass
class ProjectProfile:
    """User-provided project information."""
    name: str
    latitude: float
    longitude: float
    state: str
    county: str
    capacity_mw: float
    technology: Technology
    offtake_structure: OfftakeStructure
    contract_term_years: int = 15
    cod_year: int = 2027
    developer: Optional[str] = None

    # Optional — auto-calculated if not provided
    capacity_factor: Optional[float] = None
    annual_generation_mwh: Optional[float] = None

    def __post_init__(self):
        if self.capacity_mw <= 0:
            raise ValueError(f"capacity_mw must be positive, got {self.capacity_mw}")
        if not (-90 <= self.latitude <= 90):
            raise ValueError(f"latitude must be -90 to 90, got {self.latitude}")
        if not (-180 <= self.longitude <= 180):
            raise ValueError(f"longitude must be -180 to 180, got {self.longitude}")
        if self.contract_term_years <= 0:
            raise ValueError(f"contract_term_years must be positive, got {self.contract_term_years}")
        if self.capacity_factor is not None and not (0 <= self.capacity_factor <= 1):
            raise ValueError(f"capacity_factor must be 0-1, got {self.capacity_factor}")


def calc_annual_generation(project: ProjectProfile) -> float:
    """Calculate annual generation in MWh."""
    if project.annual_generation_mwh:
        return project.annual_generation_mwh
    cf = project.capacity_factor or CAPACITY_FACTORS[project.technology]
    return project.capacity_mw * 8760 * cf


# ---------------------------------------------------------------------------
# Contextual data (auto-retrieved from APIs) — Section 2.3
# ---------------------------------------------------------------------------

@dataclass
class EJScreenData:
    """EPA EJScreen environmental justice indicators for project census tract."""
    # Pollution burden indicators
    pm25: float
    ozone: float
    diesel_pm: float
    air_toxics_cancer: float
    air_toxics_resp: float
    wastewater: float

    # Supplemental indicators
    proximity_superfund: float
    proximity_rmp: float
    proximity_hazwaste: float

    # Composite
    ej_index: float
    pollution_burden: float

    # Demographics
    pct_minority: float
    pct_low_income: float
    pct_linguistically_isolated: float
    pct_under_5: float
    pct_over_64: float

    # Fallback tracking — set when the EPA endpoint was unreachable/empty
    # and national-average values were substituted (see src/api/ejscreen.py).
    is_ejscreen_fallback: bool = False
    ejscreen_fallback_timestamp: Optional[str] = None


@dataclass
class CensusData:
    """Census ACS socioeconomic data for project census tract."""
    median_household_income: float
    per_capita_income: float
    unemployment_rate: float
    poverty_rate: float
    population: int
    total_housing_units: int
    pct_renter_occupied: float
    pct_no_vehicle: float
    pct_no_health_insurance: float
    county_name: str
    tract_id: str


@dataclass
class GridData:
    """eGRID and EIA data for project grid region."""
    egrid_subregion: str
    grid_emission_factor: float    # tCO2e/MWh (total output)
    nox_rate: float                # lb/MWh
    so2_rate: float                # lb/MWh
    grid_loss_factor: float        # T&D losses (fraction, not %)
    coal_pct: float                # % generation from coal
    gas_pct: float                 # % generation from gas
    renewable_pct: float           # % generation from renewables
    avg_retail_rate: float         # $/kWh (state average)
    peak_demand_mw: float          # regional peak demand


@dataclass
class AVERTData:
    """EPA AVERT displaced generation and avoided emissions."""
    avoided_co2_tons: float
    avoided_nox_lbs: float
    avoided_so2_lbs: float
    avoided_pm25_lbs: float
    marginal_emission_rate: float  # tCO2/MWh (marginal, not average)


# ---------------------------------------------------------------------------
# Dimension scores (output of scoring engine) — Section 2.4
# ---------------------------------------------------------------------------

@dataclass
class DimensionScore:
    """Score for a single impact dimension."""
    dimension: str
    score: float               # 0-100 composite score
    sub_scores: dict           # individual indicator scores
    monetized_value: float     # annualized $ value
    monetized_npv: float       # NPV over contract term
    methodology_notes: str
    data_quality_flag: str     # "high" | "medium" | "low" | "estimated"
    key_metrics: dict          # dimension-specific headline numbers


@dataclass
class ImpactAnalysis:
    """Complete impact analysis output."""
    project: ProjectProfile
    ej_data: EJScreenData
    census_data: CensusData
    grid_data: GridData
    avert_data: AVERTData

    # Scores
    public_health: DimensionScore
    economic_development: DimensionScore
    ecosystem_services: DimensionScore
    community_benefits: DimensionScore
    grid_reliability: DimensionScore

    # Synthesis
    composite_score: float
    grand_unified_npv: float
    dimension_weights: dict

    # Flags
    ej_community_flag: bool
    ira_energy_community: bool
    engagement_priority: str       # "standard" | "enhanced" | "critical"

    # Optional extras (defaulted so existing constructors keep working)
    monetised_overlap: Optional[dict] = None   # synthesize()["overlap_adjustment"]
    scope2_context: Optional[object] = None    # src.scope2.models.Scope2Context (bid-specific evidence)
