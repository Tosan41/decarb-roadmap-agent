"""
Data models for Scope 2 evidence, hourly matching and bid comparison.

Conventions
-----------
* `None` on an evidence field means "no evidence supplied" — never "false".
  Checks treat None as a gap and False as evidence that contradicts a criterion.
* Hourly profiles carry an explicit basis and a `qualified` flag.  Hourly matching
  is only quantified when both the buyer load and the project generation have a
  qualified profile; otherwise the conclusion is left open.
"""

from dataclasses import dataclass, field
from datetime import date
from enum import Enum
from typing import List, Optional, Tuple

from src.impact_ppa.models import Technology

HOURS_PER_YEAR = 8760


class InstrumentType(Enum):
    PHYSICAL_PPA = "Physical PPA"
    SLEEVED_PPA = "Sleeved PPA (supplier-delivered, GO transferred)"
    VPPA = "Virtual / financial PPA"
    BUNDLED_REC = "Bundled REC"
    UNBUNDLED_REC = "Unbundled REC"
    GO = "Guarantee of Origin (Herkunftsnachweis), unbundled"
    COMMUNITY_SOLAR = "Community solar subscription"


# Instruments that are themselves an attribute certificate
CERTIFICATE_INSTRUMENTS = {InstrumentType.BUNDLED_REC, InstrumentType.UNBUNDLED_REC, InstrumentType.GO}
# Instruments that involve buying from a specific generator (QC7 applies)
GENERATOR_CONTRACTS = {InstrumentType.PHYSICAL_PPA, InstrumentType.SLEEVED_PPA, InstrumentType.VPPA}


class ProfileBasis(Enum):
    METERED = "Metered hourly data"
    PROJECT_ESTIMATE = "Project-specific modelled hourly estimate"
    FLEET_PROXY = "Fleet/system-average shape scaled to annual volume"
    SYNTHETIC = "Synthetic illustrative shape"


@dataclass
class HourlyProfile:
    values_mwh: List[float]
    basis: ProfileBasis
    basis_label: str
    year: int
    source_ids: Tuple[str, ...] = ()
    qualified: bool = False   # caller attests the profile is fit for hourly matching

    def __post_init__(self):
        if len(self.values_mwh) != HOURS_PER_YEAR:
            raise ValueError(f"Hourly profile must have {HOURS_PER_YEAR} values, got {len(self.values_mwh)}")
        if any(v < 0 for v in self.values_mwh):
            raise ValueError("Hourly profile values must be non-negative")
        if not self.basis_label.strip():
            raise ValueError("Hourly profile requires a basis_label describing where it came from")

    @property
    def total_mwh(self) -> float:
        return float(sum(self.values_mwh))

    def describe(self) -> str:
        q = "qualified" if self.qualified else "NOT qualified for hourly matching"
        return f"{self.basis.value} — {self.basis_label} ({self.year}; {q})"


@dataclass
class Location:
    name: str
    latitude: float
    longitude: float
    country: str              # ISO 3166-1 alpha-2
    bidding_zone: str         # e.g. "DE-LU"
    region: str = ""          # e.g. Bundesland / US state


@dataclass
class BuyerProfile:
    name: str
    load_location: Location
    annual_consumption_mwh: float
    reporting_year: int = 2025
    hourly_load: Optional[HourlyProfile] = None
    residual_mix_available: Optional[bool] = None

    def __post_init__(self):
        if self.annual_consumption_mwh <= 0:
            raise ValueError("annual_consumption_mwh must be positive")
        if self.hourly_load is not None:
            tot = self.hourly_load.total_mwh
            if abs(tot - self.annual_consumption_mwh) > 0.01 * self.annual_consumption_mwh:
                raise ValueError(
                    f"Hourly load totals {tot:,.0f} MWh but annual consumption is "
                    f"{self.annual_consumption_mwh:,.0f} MWh (>1% difference)"
                )


@dataclass
class StorageSpec:
    power_mw: float
    energy_mwh: float
    round_trip_efficiency: float = 0.85
    co_located: bool = True
    grid_charging: bool = False
    dispatch_strategy: str = "buyer-load-following"
    dispatch_basis_label: str = "Assumed dispatch: charge from contracted surplus, discharge to buyer deficit"
    dispatch_contractually_committed: Optional[bool] = None
    attribute_tracking_for_discharge: Optional[bool] = None   # are discharged MWh tracked with certificates?

    def __post_init__(self):
        if self.power_mw <= 0 or self.energy_mwh <= 0:
            raise ValueError("storage power and energy must be positive")
        if not (0 < self.round_trip_efficiency <= 1):
            raise ValueError("round_trip_efficiency must be in (0, 1]")


@dataclass
class AttributeEvidence:
    registry: Optional[str] = None                        # e.g. "UBA HKNR"
    registry_account_ref: Optional[str] = None
    certificates_transferred_to_buyer: Optional[bool] = None
    cancellation_on_behalf_of_buyer: Optional[bool] = None
    exclusive_claim_no_double_issuance: Optional[bool] = None
    receives_eeg_market_premium: Optional[bool] = None
    certificate_vintage_year: Optional[int] = None
    certificate_granularity: Optional[str] = None         # "hourly" | "monthly" | "annual"
    supplier_not_claiming_attributes: Optional[bool] = None
    notes: str = ""


@dataclass
class AdditionalityEvidence:
    project_status: Optional[str] = None                  # "new_build" | "existing" | "repowering"
    commissioning_date: Optional[date] = None
    ppa_signing_date: Optional[date] = None
    ppa_cited_in_financing: Optional[bool] = None
    notes: str = ""


DIMENSIONS = (
    "public_health", "economic_development", "ecosystem_services",
    "community_benefits", "grid_reliability",
)


@dataclass
class CoBenefitIndicator:
    dimension: str
    key: str
    label: str
    score_0_100: Optional[float]          # None = no data
    value: Optional[float] = None
    unit: str = ""
    scoring_rule: str = ""
    source: str = ""
    status: str = "bid-supplied"          # "measured" | "bid-supplied" | "estimate" | "computed"

    def __post_init__(self):
        if self.dimension not in DIMENSIONS:
            raise ValueError(f"Unknown dimension {self.dimension!r}")
        if self.score_0_100 is not None and not (0 <= self.score_0_100 <= 100):
            raise ValueError(f"{self.key}: score must be 0-100")


@dataclass
class MonetisedBenefit:
    dimension: str
    label: str
    annual_value: float
    currency: str
    physical_quantity: str          # what is being valued, e.g. "avoided_co2_t" — overlap key
    quantity_value: Optional[float] = None
    valuation_kind: str = "societal_benefit"   # "societal_benefit" | "transfer"
    basis: str = ""
    source: str = ""


@dataclass
class Bid:
    bid_id: str
    name: str
    developer: str
    technology: Technology
    generation_location: Location
    capacity_mw: float
    annual_generation_mwh: float                 # bid-stated expected (e.g. P50) output
    instrument: InstrumentType
    contracted_share: float = 1.0                # pay-as-produced share of output sold to buyer
    contract_term_years: int = 10
    storage: Optional[StorageSpec] = None
    generation_profile: Optional[HourlyProfile] = None
    attributes: AttributeEvidence = field(default_factory=AttributeEvidence)
    additionality: AdditionalityEvidence = field(default_factory=AdditionalityEvidence)
    indicators: List[CoBenefitIndicator] = field(default_factory=list)
    monetised: List[MonetisedBenefit] = field(default_factory=list)
    data_label: str = ""

    def __post_init__(self):
        if not (0 < self.contracted_share <= 1):
            raise ValueError("contracted_share must be in (0, 1]")
        if self.annual_generation_mwh <= 0:
            raise ValueError("annual_generation_mwh must be positive")
        if self.generation_profile is not None:
            tot = self.generation_profile.total_mwh
            if abs(tot - self.annual_generation_mwh) > 0.01 * self.annual_generation_mwh:
                raise ValueError(
                    f"{self.bid_id}: generation profile totals {tot:,.0f} MWh, bid states "
                    f"{self.annual_generation_mwh:,.0f} MWh (>1% difference)"
                )

    @property
    def contracted_annual_mwh(self) -> float:
        return self.annual_generation_mwh * self.contracted_share


@dataclass
class Scope2Context:
    """
    Bid-specific Scope 2 evidence for a project analysed by the US pipeline
    (attach via run_impact_analysis(..., scope2_context=...)).  Every field is
    optional; whatever is missing is reported as a gap.
    """
    buyer: Optional[BuyerProfile] = None
    attributes: AttributeEvidence = field(default_factory=AttributeEvidence)
    additionality: AdditionalityEvidence = field(default_factory=AdditionalityEvidence)
    generation_profile: Optional[HourlyProfile] = None
    storage: Optional[StorageSpec] = None
    contracted_share: float = 1.0
