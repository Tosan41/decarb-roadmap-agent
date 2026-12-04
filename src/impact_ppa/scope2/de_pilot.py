"""
German two-bid pilot: one Munich buyer, two illustrative bids.

ALL BID DATA IS ILLUSTRATIVE (source id ILLUSTRATIVE_BIDS) — not real projects,
developers or offers.  Generation profiles are SMARD DE-LU 2025 fleet shapes
scaled to each bid's stated annual output (FLEET_PROXY), not site yield models.

Buyer load cases
    annual_only — annual MWh only → hourly matching not quantified
    office      — synthetic weekday-daytime shape
    flat_24_7   — synthetic flat shape
"""

from datetime import date
from typing import Optional

from src.impact_ppa.models import Technology
from src.impact_ppa.scope2.models import (
    AdditionalityEvidence, AttributeEvidence, Bid, BuyerProfile, CoBenefitIndicator,
    InstrumentType, Location, MonetisedBenefit, StorageSpec,
)
from src.impact_ppa.scope2.profiles import flat_load_profile, office_load_profile, smard_proxy_profile
from src.impact_ppa.scope2.system_impact import UBA_2025

ILLUSTRATIVE = "ILLUSTRATIVE BID DATA — not a real project or offer (source: ILLUSTRATIVE_BIDS)"

GERMAN_CITIES = {
    "Munich": Location("Munich", 48.137, 11.575, "DE", "DE-LU", "Bayern"),
    "Berlin": Location("Berlin", 52.520, 13.405, "DE", "DE-LU", "Berlin"),
    "Hamburg": Location("Hamburg", 53.551, 9.994, "DE", "DE-LU", "Hamburg"),
    "Frankfurt": Location("Frankfurt am Main", 50.110, 8.682, "DE", "DE-LU", "Hessen"),
    "Stuttgart": Location("Stuttgart", 48.776, 9.183, "DE", "DE-LU", "Baden-Württemberg"),
}

LOAD_CASES = ("annual_only", "office", "flat_24_7")


def german_buyer(load_case: str = "office", city: str = "Munich",
                 annual_mwh: float = 100_000.0, qualified: bool = True) -> BuyerProfile:
    if load_case not in LOAD_CASES:
        raise ValueError(f"load_case must be one of {LOAD_CASES}")
    if city not in GERMAN_CITIES:
        raise ValueError(f"city must be one of {sorted(GERMAN_CITIES)}")
    hourly = None
    if load_case == "office":
        hourly = office_load_profile(annual_mwh, qualified=qualified)
    elif load_case == "flat_24_7":
        hourly = flat_load_profile(annual_mwh, qualified=qualified)
    return BuyerProfile(
        name=f"Pilot buyer ({city}, {load_case.replace('_', ' ')})",
        load_location=GERMAN_CITIES[city],
        annual_consumption_mwh=annual_mwh,
        reporting_year=2025,
        hourly_load=hourly,
        residual_mix_available=None,
    )


def _co2_items(dim_pairs, mwh, carbon_value):
    """Avoided CO2 valued in each listed dimension — the bid's own (overlapping) valuation."""
    if carbon_value is None:
        return []
    t = mwh * UBA_2025["co2e_t_per_mwh"]
    return [MonetisedBenefit(dim, label, t * carbon_value, "EUR", "avoided_co2_t", t,
                             basis=f"{t:,.0f} t × €{carbon_value:.0f}/t (avg-factor estimate × ASSUMED carbon value)",
                             source="UBA_CC_16_2026; UBA_CLIMATE_COST (ASSUMPTION)")
            for dim, label in dim_pairs]


def bid_wind_brandenburg(with_profile: bool = True, carbon_value: Optional[float] = 300.0) -> Bid:
    annual = 150_000.0
    share = 0.6
    return Bid(
        bid_id="DE-WIND-BB",
        name="Uckermark Wind (sleeved PPA)",
        developer="Illustrative Developer A",
        technology=Technology.ONSHORE_WIND,
        generation_location=Location("Uckermark", 53.32, 13.86, "DE", "DE-LU", "Brandenburg"),
        capacity_mw=60.0,
        annual_generation_mwh=annual,
        instrument=InstrumentType.SLEEVED_PPA,
        contracted_share=share,
        contract_term_years=10,
        generation_profile=smard_proxy_profile(
            "wind_onshore_mwh", annual,
            "FLEET PROXY: SMARD DE-LU onshore wind 2025 shape scaled to bid P50 150,000 MWh (2,500 full-load h) "
            "— not a site yield model; qualified for pilot demonstration only",
            qualified=True) if with_profile else None,
        attributes=AttributeEvidence(
            registry="UBA HKNR", registry_account_ref="HKNR-ILLUSTRATIVE-001",
            certificates_transferred_to_buyer=True, cancellation_on_behalf_of_buyer=True,
            exclusive_claim_no_double_issuance=True, receives_eeg_market_premium=False,
            certificate_vintage_year=2025, certificate_granularity="monthly",
            supplier_not_claiming_attributes=True,
        ),
        additionality=AdditionalityEvidence(
            project_status="new_build", commissioning_date=date(2024, 11, 1),
            ppa_signing_date=date(2023, 6, 15), ppa_cited_in_financing=True,
        ),
        indicators=[
            CoBenefitIndicator("public_health", "avoided_air_pollutants", "Avoided air pollutants", None,
                               source="not supplied"),
            CoBenefitIndicator("economic_development", "local_jobs", "Local jobs", 45.0, 4, "O&M FTE (local)",
                               "4 local O&M FTE + construction share; 0-100 analyst scale", "bid-supplied"),
            CoBenefitIndicator("economic_development", "municipal_revenue", "Municipal revenue", 60.0,
                               scoring_rule="analyst scale vs municipal budget", source="bid-supplied"),
            CoBenefitIndicator("ecosystem_services", "land_use", "Land use / dual use", 75.0, 0.5, "ha sealed/MW",
                               "farming continues between turbines", "bid-supplied"),
            CoBenefitIndicator("ecosystem_services", "biodiversity_measures", "Biodiversity measures", 40.0,
                               scoring_rule="compensation measures only (statutory)", source="bid-supplied"),
            CoBenefitIndicator("community_benefits", "municipal_participation", "Municipal participation", 70.0,
                               0.2, "ct/kWh", "payment modelled on §6 EEG offered", "bid-supplied"),
            CoBenefitIndicator("community_benefits", "local_engagement", "Local engagement", 50.0,
                               scoring_rule="two public meetings documented", source="bid-supplied"),
            CoBenefitIndicator("grid_reliability", "flexibility", "Flexibility", 10.0,
                               scoring_rule="no storage or flexible operation offered", source="bid-supplied"),
            CoBenefitIndicator("grid_reliability", "grid_congestion", "Grid congestion exposure", 30.0,
                               scoring_rule="north-east connection with frequent redispatch (bid-stated)",
                               source="bid-supplied"),
        ],
        monetised=_co2_items([("public_health", "Avoided CO2 climate damage"),
                              ("grid_reliability", "System decarbonisation value")],
                             annual * share, carbon_value) + [
            MonetisedBenefit("community_benefits", "Municipal participation payment", annual * 2.0, "EUR",
                             "municipal_payment", basis="0.2 ct/kWh × 150,000 MWh", valuation_kind="transfer",
                             source="bid-supplied"),
            MonetisedBenefit("economic_development", "Gewerbesteuer to host municipality", 120_000, "EUR",
                             "trade_tax", valuation_kind="transfer", source="bid-supplied"),
        ],
        data_label=ILLUSTRATIVE,
    )


def bid_solar_battery_bavaria(with_profile: bool = True, carbon_value: Optional[float] = 300.0) -> Bid:
    annual = 95_000.0
    return Bid(
        bid_id="DE-PVBESS-BY",
        name="Isar Valley Solar + Battery (physical PPA)",
        developer="Illustrative Developer B",
        technology=Technology.SOLAR_STORAGE,
        generation_location=Location("Landkreis Landshut", 48.54, 12.15, "DE", "DE-LU", "Bayern"),
        capacity_mw=90.0,
        annual_generation_mwh=annual,
        instrument=InstrumentType.PHYSICAL_PPA,
        contracted_share=1.0,
        contract_term_years=12,
        storage=StorageSpec(
            power_mw=30.0, energy_mwh=60.0, round_trip_efficiency=0.86,
            dispatch_basis_label="ASSUMED buyer-load-following dispatch (charge from PV surplus over buyer load, "
                                 "discharge to buyer deficit, no grid charging) — bid does not specify dispatch",
            dispatch_contractually_committed=None, attribute_tracking_for_discharge=None,
        ),
        generation_profile=smard_proxy_profile(
            "solar_mwh", annual,
            "FLEET PROXY: SMARD DE-LU PV 2025 shape scaled to bid P50 95,000 MWh (~1,055 full-load h) "
            "— not a site yield model; qualified for pilot demonstration only",
            qualified=True) if with_profile else None,
        attributes=AttributeEvidence(
            registry="UBA HKNR", registry_account_ref=None,
            certificates_transferred_to_buyer=True, cancellation_on_behalf_of_buyer=None,
            exclusive_claim_no_double_issuance=None, receives_eeg_market_premium=None,
            certificate_vintage_year=2025, certificate_granularity=None,
        ),
        additionality=AdditionalityEvidence(
            project_status="new_build", commissioning_date=date(2025, 1, 15),
            ppa_signing_date=date(2024, 2, 1), ppa_cited_in_financing=None,
        ),
        indicators=[
            CoBenefitIndicator("public_health", "avoided_air_pollutants", "Avoided air pollutants", 60.0,
                               scoring_rule="bid estimate from UBA mix; not dispatch-modelled", status="estimate",
                               source="bid-supplied"),
            CoBenefitIndicator("public_health", "local_exposure_context", "Local exposure context", 55.0,
                               source="bid-supplied"),
            CoBenefitIndicator("economic_development", "local_jobs", "Local jobs", 70.0, 9, "O&M FTE (local)",
                               "analyst scale", "bid-supplied"),
            CoBenefitIndicator("economic_development", "municipal_revenue", "Municipal revenue", 75.0,
                               source="bid-supplied"),
            CoBenefitIndicator("ecosystem_services", "land_use", "Land use / dual use", 80.0, 110, "ha Agri-PV",
                               "Agri-PV: grazing and crops continue", "bid-supplied"),
            CoBenefitIndicator("ecosystem_services", "habitat_assessment", "Habitat assessment", 75.0,
                               source="bid-supplied (survey report referenced, not provided)"),
            CoBenefitIndicator("ecosystem_services", "biodiversity_measures", "Biodiversity measures", 85.0,
                               scoring_rule="flower strips, hedgerows, extensive grassland", source="bid-supplied"),
            CoBenefitIndicator("community_benefits", "municipal_participation", "Municipal participation", 90.0,
                               0.2, "ct/kWh", "payment modelled on §6 EEG + community fund", "bid-supplied"),
            CoBenefitIndicator("community_benefits", "citizen_ownership", "Citizen ownership", 80.0, 25, "%",
                               "25% Bürgerenergie cooperative stake", "bid-supplied"),
            CoBenefitIndicator("community_benefits", "local_engagement", "Local engagement", 85.0,
                               source="bid-supplied"),
            CoBenefitIndicator("grid_reliability", "flexibility", "Flexibility", 85.0, 30, "MW / 60 MWh BESS",
                               "co-located battery", "bid-supplied"),
            CoBenefitIndicator("grid_reliability", "grid_congestion", "Grid congestion exposure", 70.0,
                               source="bid-supplied"),
        ],
        monetised=_co2_items([("public_health", "Avoided CO2 climate damage")], annual, carbon_value) + [
            MonetisedBenefit("ecosystem_services", "Continued agricultural output (Agri-PV)", 40_000, "EUR",
                             "agri_output", source="bid-supplied"),
            MonetisedBenefit("economic_development", "Local O&M wages", 9 * 55_000, "EUR", "om_wages",
                             source="bid-supplied"),
            MonetisedBenefit("community_benefits", "Municipal participation payment", annual * 2.0, "EUR",
                             "municipal_payment", basis="0.2 ct/kWh × 95,000 MWh", valuation_kind="transfer",
                             source="bid-supplied"),
        ],
        data_label=ILLUSTRATIVE,
    )


def pilot_bids(with_profiles: bool = True, carbon_value: Optional[float] = 300.0):
    return [bid_wind_brandenburg(with_profiles, carbon_value),
            bid_solar_battery_bavaria(with_profiles, carbon_value)]
