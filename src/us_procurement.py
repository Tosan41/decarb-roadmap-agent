"""
US buyer-demand comparison: a decarb scenario's forecast grid imports (or a manually
entered demand) against two US bids.

The German pilot compares two fixed illustrative DE-LU bids. Here the buyer enters both
bids; each is scored by the US Impact PPA pipeline (five co-benefit dimensions, AVERT
avoided emissions) and checked against the same Scope 2 criteria as the German pilot
(adopted 2015 guidance; proposed hourly matching under the eGRID-subregion option).

Volumes:
    forecast grid imports      the market's share of the scenario's annual grid imports
    existing procurement       positions the buyer already holds that cover the forecast
                               year and the market (physical supply and attribute-only /
                               financial positions are kept apart)
    remaining volume           forecast grid imports less CONFIRMED existing procurement;
                               unconfirmed positions are shown separately with the volume
                               that would remain if they were confirmed
    bid fit                    each bid's contracted MWh/yr against the remaining volume:
                               coverage % (raw, may exceed 100%; undefined at zero remaining)
                               and surplus (+) / shortfall (−)

Bid volumes are used as entered. The "synthetic demo bids" helper fills the bid forms once,
sized around the demand at that moment, and labels them SYNTHETIC; nothing rescales them later.

``run_us_comparison`` returns one result dict. The page, the Excel workbook and the PDF are
all rendered from it, so they agree within display rounding.
"""

from __future__ import annotations

import json
from dataclasses import dataclass, field, replace
from datetime import date, datetime
from typing import Optional

from src import impact_ppa_ui as ui
from src.impact_ppa.models import OfftakeStructure, ProjectProfile, Technology
from src.impact_ppa.scope2.additionality import assess_additionality
from src.impact_ppa.scope2.cobenefits import check_overlap, us_dimension_scores, us_monetised_items, weight_sensitivity
from src.impact_ppa.scope2.comparison import evidence_checklist
from src.impact_ppa.scope2.criteria import (
    PROPOSED_BANNER, adopted_view, buyer_accounting_gaps, instrument_qualification, proposed_view,
    scope2_estimates,
)
from src.impact_ppa.scope2.hourly import US_EGRID_OPTION, assess_hourly_matching
from src.impact_ppa.scope2.models import (
    AdditionalityEvidence, AttributeEvidence, BuyerProfile, HourlyProfile, Location, ProfileBasis,
    Scope2Context, StorageSpec,
)
from src.impact_ppa.scope2.sources import register_as_dicts
from src.impact_ppa.scope2.us_adapter import us_bid

UNITS = "MWh/yr"
ALL_US = "All US (national REC market)"
ALL_EU = "All EU (AIB Guarantee of Origin market)"      # German comparison: positions not tied to DE-LU
WILDCARD_MARKETS = (ALL_US, ALL_EU)
CONFIRMED, UNCONFIRMED = "Confirmed", "Unconfirmed"

PHYSICAL = "Physical supply"
ATTRIBUTE_FINANCIAL = "Attribute-only / financial"

# Existing positions the buyer may already hold, by how they cover load.
EXISTING_TYPES = {
    "Physical or sleeved PPA": PHYSICAL,
    "Utility green tariff (supply with RECs retired)": PHYSICAL,
    "Virtual PPA (financial; RECs transferred)": ATTRIBUTE_FINANCIAL,
    "Unbundled RECs": ATTRIBUTE_FINANCIAL,
    "Community solar subscription": ATTRIBUTE_FINANCIAL,
}
# The same split for positions a German buyer may hold (used by src/de_procurement.py).
DE_EXISTING_TYPES = {
    "Physical or sleeved PPA": PHYSICAL,
    "Green electricity tariff (Ökostrom; HKN cancelled for the buyer)": PHYSICAL,
    "Virtual / financial PPA (HKN transferred)": ATTRIBUTE_FINANCIAL,
    "Unbundled Guarantees of Origin (HKN)": ATTRIBUTE_FINANCIAL,
}

# How each bid's offtake structure delivers (for the bid-fit table).
OFFTAKE_CATEGORY = {
    OfftakeStructure.PHYSICAL_PPA: PHYSICAL,
    OfftakeStructure.VPPA: "Financial (virtual) — attributes via RECs",
    OfftakeStructure.AGGREGATED_PPA: "Financial (treated as virtual) — confirm structure",
    OfftakeStructure.BUNDLED_RECS: "Attribute-only",
    OfftakeStructure.COMMUNITY_SOLAR: "Attribute / bill credit — REC ownership varies",
}

SYNTHETIC_LABEL = "SYNTHETIC DEMO VALUES — not a real project, developer or offer"


# ── Markets in an imported scenario ──────────────────────────────────────────────

def us_markets(h: dict) -> list[dict]:
    """The scenario's sites grouped by eGRID subregion, largest demand first."""
    groups: dict[str, list] = {}
    for s in h["sites"]:
        groups.setdefault(s["grid_region"] or "undetermined", []).append(s)
    out = [{"market": m, "sites": ss,
            "states": sorted({s["location"].get("region") or "" for s in ss} - {""}),
            "net_grid_demand_kwh": sum(s["net_grid_demand_kwh"] for s in ss)}
           for m, ss in groups.items()]
    return sorted(out, key=lambda g: -g["net_grid_demand_kwh"])


def market_sites(h: dict, market: str) -> list[dict]:
    return next(g["sites"] for g in us_markets(h) if g["market"] == market)


# ── Existing procurement ─────────────────────────────────────────────────────────

@dataclass
class ExistingPosition:
    kind: str                          # key of EXISTING_TYPES
    mwh_per_yr: float
    start_year: int
    end_year: int
    market: str = ALL_US               # eGRID subregion, or ALL_US
    status: str = UNCONFIRMED
    description: str = ""

    @property
    def category(self) -> str:
        return EXISTING_TYPES.get(self.kind) or DE_EXISTING_TYPES.get(self.kind, ATTRIBUTE_FINANCIAL)

    def applies(self, year: int, market: str) -> tuple[bool, str]:
        if not (self.start_year <= year <= self.end_year):
            return False, f"term {self.start_year}–{self.end_year} does not cover {year}"
        if self.market not in (*WILDCARD_MARKETS, market):
            return False, f"position is in {self.market}, not {market}"
        where = {ALL_US: "the US REC market", ALL_EU: "the EU GO market"}.get(self.market, market)
        return True, f"covers {year} in {where}"


def existing_summary(positions: list[ExistingPosition], year: int, market: str) -> dict:
    rows, applicable = [], []
    for p in positions:
        ok, why = p.applies(year, market)
        rows.append({"type": p.kind, "category": p.category, "description": p.description,
                     "mwh_per_yr": round(p.mwh_per_yr, 3), "start_year": p.start_year,
                     "end_year": p.end_year, "market": p.market, "status": p.status,
                     "applies": ok, "reason": why})
        if ok:
            applicable.append(p)
    tot = round(sum(p.mwh_per_yr for p in applicable), 3)
    unconf = round(sum(p.mwh_per_yr for p in applicable if p.status != CONFIRMED), 3)
    zero = not applicable
    if not positions:
        label = "0 MWh/yr — ASSUMPTION: no existing procurement entered"
    elif zero:
        label = f"0 MWh/yr — none of the entered positions covers {year} in {market}"
    else:
        label = f"{tot:,.3f} MWh/yr applicable to {year} in {market}: " + (
            f"{tot - unconf:,.3f} confirmed (deducted), {unconf:,.3f} UNCONFIRMED (not deducted)" if unconf
            else "all confirmed (deducted)")
    return {
        "forecast_year": year, "market": market, "positions": rows,
        "applicable_mwh": tot,
        "physical_supply_mwh": round(sum(p.mwh_per_yr for p in applicable if p.category == PHYSICAL), 3),
        "attribute_financial_mwh": round(sum(p.mwh_per_yr for p in applicable
                                             if p.category == ATTRIBUTE_FINANCIAL), 3),
        "confirmed_mwh": round(tot - unconf, 3), "unconfirmed_mwh": unconf,
        "demand_basis": ui.BASIS_CONFIRMED, "zero_assumption": zero, "none_entered": not positions,
        "label": label,
        "basis": ("Remaining volume = demand used less every confirmed, applicable position, physical "
                  "or attribute-only/financial. Unconfirmed positions are not deducted; the volume that would "
                  "remain if they were confirmed is shown separately."),
    }


# ── Bids ─────────────────────────────────────────────────────────────────────────

@dataclass
class UsBid:
    name: str
    technology: str                    # Technology value
    offtake: str                       # OfftakeStructure value
    state: str
    county: str
    latitude: float
    longitude: float
    capacity_mw: float
    annual_generation_mwh: float       # bid-stated expected output (P50)
    contracted_share: float = 1.0      # share of output sold to the buyer
    term_years: int = 15
    cod_year: int = 2028
    developer: str = ""
    synthetic: bool = False
    storage_mw: float = 0.0
    storage_mwh: float = 0.0
    # Scope 2 evidence supplied with the bid (None = not evidenced)
    registry: str = ""
    certs_transferred: Optional[bool] = None
    retired_for_buyer: Optional[bool] = None
    exclusive_claim: Optional[bool] = None
    supplier_not_claiming: Optional[bool] = None
    vintage_year: Optional[int] = None
    granularity: Optional[str] = None  # annual | monthly | hourly
    project_status: Optional[str] = None
    commissioning_date: Optional[date] = None
    ppa_signing_date: Optional[date] = None
    cited_in_financing: Optional[bool] = None
    generation_profile_mwh: Optional[list] = field(default=None, repr=False)
    generation_profile_name: str = ""

    @property
    def contracted_mwh(self) -> float:
        return self.annual_generation_mwh * self.contracted_share

    def to_dict(self) -> dict:
        d = {k: v for k, v in vars(self).items() if k != "generation_profile_mwh"}
        d["has_generation_profile"] = bool(self.generation_profile_mwh)
        for k in ("commissioning_date", "ppa_signing_date"):
            d[k] = d[k].isoformat() if d[k] else None
        return d


def synthetic_demo_bids(demand_mwh: float, year: int = 2035) -> list[UsBid]:
    """Two SYNTHETIC bids sized around ``demand_mwh`` (about 90% and 115%), for a demo;
    ``year`` is the forecast year (the solar bid's REC vintage). Their volumes are written
    into the bid forms; nothing rescales them afterwards."""
    d = demand_mwh if demand_mwh > 0 else 1_000.0
    a_mwh, b_mwh = round(0.90 * d, 1), round(1.15 * d, 1)
    return [
        UsBid(name="Synthetic demo — Solar PPA (PA)", developer="Synthetic demo developer A",
              technology=Technology.SOLAR_UTILITY.value, offtake=OfftakeStructure.PHYSICAL_PPA.value,
              state="Pennsylvania", county="Lancaster", latitude=40.04, longitude=-76.31,
              capacity_mw=round(a_mwh / (8760 * 0.20), 3), annual_generation_mwh=a_mwh,
              term_years=15, cod_year=2028, synthetic=True,
              registry="PJM-GATS", certs_transferred=True, retired_for_buyer=True, exclusive_claim=True,
              supplier_not_claiming=True, vintage_year=int(year), granularity="monthly",
              project_status="new_build", commissioning_date=date(2028, 6, 30),
              ppa_signing_date=date(2027, 3, 1), cited_in_financing=True),
        UsBid(name="Synthetic demo — Wind VPPA (IL)", developer="Synthetic demo developer B",
              technology=Technology.ONSHORE_WIND.value, offtake=OfftakeStructure.VPPA.value,
              state="Illinois", county="McLean", latitude=40.48, longitude=-88.99,
              capacity_mw=round(b_mwh / (8760 * 0.34), 3), annual_generation_mwh=b_mwh,
              term_years=12, cod_year=2027, synthetic=True, project_status="existing"),
    ]


def _project(b: UsBid) -> ProjectProfile:
    cf = min(b.annual_generation_mwh / (b.capacity_mw * 8760), 1.0)
    return ProjectProfile(
        name=b.name, latitude=b.latitude, longitude=b.longitude, state=b.state, county=b.county,
        capacity_mw=b.capacity_mw, technology=Technology(b.technology),
        offtake_structure=OfftakeStructure(b.offtake), contract_term_years=int(b.term_years),
        cod_year=int(b.cod_year), developer=b.developer or None, capacity_factor=cf,
        annual_generation_mwh=b.annual_generation_mwh)


def _context(b: UsBid, buyer: BuyerProfile) -> Scope2Context:
    gp = None
    if b.generation_profile_mwh:
        gp = HourlyProfile(values_mwh=list(b.generation_profile_mwh), basis=ProfileBasis.PROJECT_ESTIMATE,
                           basis_label=f"Bid-supplied hourly generation ({b.generation_profile_name or 'CSV'}); "
                                       "not verified by this tool", year=2025, qualified=True)
    storage = (StorageSpec(power_mw=b.storage_mw, energy_mwh=b.storage_mwh)
               if b.storage_mw > 0 and b.storage_mwh > 0 else None)
    return Scope2Context(
        buyer=buyer,
        attributes=AttributeEvidence(
            registry=b.registry or None, certificates_transferred_to_buyer=b.certs_transferred,
            cancellation_on_behalf_of_buyer=b.retired_for_buyer,
            exclusive_claim_no_double_issuance=b.exclusive_claim,
            supplier_not_claiming_attributes=b.supplier_not_claiming,
            certificate_vintage_year=b.vintage_year, certificate_granularity=b.granularity),
        additionality=AdditionalityEvidence(
            project_status=b.project_status, commissioning_date=b.commissioning_date,
            ppa_signing_date=b.ppa_signing_date, ppa_cited_in_financing=b.cited_in_financing),
        generation_profile=gp, storage=storage, contracted_share=b.contracted_share)


# ── Buyer ────────────────────────────────────────────────────────────────────────

def buyer_from_import(h: dict, market: str, annual_mwh: float,
                      hourly_kwh: Optional[list] = None, hourly_name: str = "") -> BuyerProfile:
    """Buyer load in one market of an imported scenario. Buyer location = the sites'
    location and eGRID subregion (never the bids' generation location)."""
    sites = market_sites(h, market)
    loc = sites[0]["location_text"] if len(sites) == 1 else f"{len(sites)} sites in {market}"
    region = ", ".join(sorted({s["location"].get("region") or "" for s in sites} - {""}))
    who = h["client_name"]
    name = (who if len(sites) == 1 and who == sites[0]["building"] else
            f"{who} — {sites[0]['building']}" if len(sites) == 1 else f"{who} — {len(sites)} sites")
    return _buyer(name, loc, market, region, annual_mwh, h.get("target_year") or 2025, hourly_kwh, hourly_name)


def manual_buyer(name: str, location: str, market: str, state: str, annual_mwh: float, year: int,
                 hourly_kwh: Optional[list] = None, hourly_name: str = "") -> BuyerProfile:
    return _buyer(name or "Buyer", location, market, state, annual_mwh, year, hourly_kwh, hourly_name)


def _buyer(name, loc, market, region, annual_mwh, year, hourly_kwh, hourly_name) -> BuyerProfile:
    hourly = None
    if hourly_kwh:
        hourly = HourlyProfile(
            values_mwh=[v / 1000 for v in hourly_kwh], basis=ProfileBasis.METERED, year=2025,
            basis_label=(f"Uploaded by user ({hourly_name or 'CSV'}): hourly kWh, hour 1 = 1 Jan 00:00 "
                         "local; not verified by this tool"), qualified=True)
        annual_mwh = hourly.total_mwh
    return BuyerProfile(name=name, load_location=Location(loc, None, None, "US", market, region),
                        annual_consumption_mwh=annual_mwh, reporting_year=int(year), hourly_load=hourly)


def source_from_import(h: dict, market: str, buyer: BuyerProfile) -> dict:
    """What the comparison carries about its source scenario (same keys as the German pilot)."""
    sites = market_sites(h, market)
    imported = sum(s["net_grid_demand_kwh"] for s in sites) / 1000
    used = buyer.annual_consumption_mwh
    return {
        "scenario_id": h["scenario_id"],
        "scenario_name": h.get("scenario_name"),        # None = not saved by the user
        "scenario": h["scenario_label"],
        "scenario_view": h["scenario_view"],
        "client": h["client_name"],
        "analysis_date": h["analysis_date"],
        "time_resolution": h["time_resolution"],
        "market": market,
        "sites": [{k: s[k] for k in ("building", "building_type", "location_text", "grid_region",
                                     "baseline_grid_kwh", "post_retrofit_grid_demand_kwh",
                                     "onsite_generation_kwh", "net_grid_demand_kwh")} for s in sites],
        "sites_in_other_markets": [s["building"] for s in h["sites"] if s not in sites],
        "imported_net_grid_demand_mwh": round(imported, 3),
        "imported_net_grid_demand_kwh": sum(s["net_grid_demand_kwh"] for s in sites),
        "imported_post_retrofit_electricity_demand_mwh": round(
            sum(s["post_retrofit_grid_demand_kwh"] for s in sites) / 1000, 3),
        "imported_onsite_generation_mwh": round(sum(s["onsite_generation_kwh"] for s in sites) / 1000, 3),
        "base_year": h.get("base_year"),
        "target_year": h.get("target_year"),
        "forecast_basis": ui.scenario_basis(h),
        "annual_consumption_used_mwh": round(used, 3),
        "consumption_overridden": abs(used - imported) > 0.0005,
        "imported_location": "; ".join(s["location_text"] for s in sites),
        "location_used": f"{buyer.load_location.name} ({market})",
        "hourly_profile": (buyer.hourly_load.describe() if buyer.hourly_load
                           else "none — annual only (hourly matching not assessed)"),
        "measures": len(h["measures"]),
    }


# ── Comparison ───────────────────────────────────────────────────────────────────

def _cobenefits(r, weights: dict, demo: bool) -> dict:
    dims = {}
    for d in weights:
        ds = getattr(r, d)
        gaps = []
        if demo:
            gaps.append("Demo fixture data (EJScreen/Census/EIA) — not site-specific")
        if ds.data_quality_flag in ("low", "estimated"):
            gaps.append(f"Data quality: {ds.data_quality_flag}")
        dims[d] = {"weight": weights[d], "score": round(ds.score, 1),
                   "indicator_coverage": f"{len(ds.sub_scores)} sub-scores",
                   "indicators": [{"key": k, "label": k.replace("_", " "), "score": round(v, 1)}
                                  for k, v in ds.sub_scores.items()],
                   "gaps": gaps, "data_quality": ds.data_quality_flag,
                   "monetized_value_usd_yr": round(ds.monetized_value)}
    return {"weights": dict(weights), "dimensions": dims, "composite_score": round(r.composite_score, 1),
            "composite_basis": "US Impact PPA five-dimension composite under the applied weights",
            "total_gaps": sum(len(v["gaps"]) for v in dims.values()),
            "societal_npv_usd": round(r.grand_unified_npv), "ej_community": bool(r.ej_community_flag)}


def _grid_impact(r, b: UsBid) -> dict:
    """EPA AVERT avoided emissions for the bid's whole output and for its contracted share."""
    av = r.avert_data
    return {
        "status": "ESTIMATE",
        "method": "EPA AVERT simplified regional marginal rates × bid-stated annual output",
        "avert_marginal_co2_t_per_mwh": round(av.marginal_emission_rate, 3),
        "avoided_co2_t_yr_project": round(av.avoided_co2_tons, 1),
        "avoided_co2_t_yr_contracted": round(av.avoided_co2_tons * b.contracted_share, 1),
        "egrid_subregion": r.grid_data.egrid_subregion,
        "egrid_average_ef_t_per_mwh": round(r.grid_data.grid_emission_factor, 3),
        "note": "Displaced-generation estimate for the project, not a Scope 2 figure for the buyer.",
    }


def _estimates(buyer: BuyerProfile, bid, checks, r) -> dict:
    est = scope2_estimates(buyer, bid, checks, r.grid_data.grid_emission_factor)
    ef = r.grid_data.grid_emission_factor
    est["location_based_basis"] = (f"{buyer.annual_consumption_mwh:,.1f} MWh × {ef:.3f} tCO2e/MWh "
                                   f"(eGRID {r.grid_data.egrid_subregion} total output rate)")
    est["market_based_total_note"] = "Open — residual mix factor for uncovered load not loaded (Green-e residual mix)"
    return est


def run_us_comparison(buyer: BuyerProfile, bids: list[UsBid], weights: dict, existing: dict,
                      source: Optional[dict] = None, demo: bool = False, ms_overlay: bool = False,
                      client_profile: Optional[str] = None) -> dict:
    """Score both bids and size them against the remaining volume (see module doc)."""
    if len(bids) != 2:
        raise ValueError("Enter two bids")
    if len({b.name.strip() for b in bids}) != 2:
        raise ValueError("The two bids need different names")
    results, out_bids = [], []
    for ub in bids:
        if ub.capacity_mw <= 0 or ub.annual_generation_mwh <= 0:
            raise ValueError(f"{ub.name}: capacity and annual generation must be positive")
        if ub.generation_profile_mwh:
            ub = replace(ub, annual_generation_mwh=sum(ub.generation_profile_mwh))
        r = ui.run_us(_project(ub), weights, ms_overlay, demo=demo, demo_avert=False)
        bid = us_bid(r, _context(ub, buyer))
        bid = replace(bid, data_label=SYNTHETIC_LABEL if ub.synthetic else "Bid as entered by the user")
        adopted = adopted_view(buyer, bid)
        match = assess_hourly_matching(buyer, bid, US_EGRID_OPTION)
        proposed = proposed_view(buyer, bid, match)
        results.append(r)
        out_bids.append({
            "bid_id": bid.bid_id, "name": bid.name, "data_label": bid.data_label,
            "synthetic": ub.synthetic, "input": ub.to_dict(),
            "summary": {
                "developer": bid.developer, "technology": bid.technology.value,
                "instrument": bid.instrument.value, "offtake": ub.offtake,
                "instrument_category": OFFTAKE_CATEGORY[OfftakeStructure(ub.offtake)],
                "generation_location": vars(bid.generation_location),
                "capacity_mw": bid.capacity_mw,
                "storage": vars(bid.storage) if bid.storage else None,
                "annual_generation_mwh": round(bid.annual_generation_mwh, 3),
                "contracted_share": bid.contracted_share,
                "contracted_annual_mwh": round(bid.contracted_annual_mwh, 3),
                "contract_term_years": bid.contract_term_years,
                "cod_year": ub.cod_year,
            },
            "scope2_accounting": {
                "adopted_view": {
                    "label": "ADOPTED — GHG Protocol Scope 2 Guidance (2015)",
                    "checks": [c.to_dict() for c in adopted],
                    "instrument_qualification": instrument_qualification(adopted),
                    "buyer_accounting_gaps": buyer_accounting_gaps(adopted),
                    "estimates": _estimates(buyer, bid, adopted, r),
                },
                "proposed_view": {
                    "label": PROPOSED_BANNER,
                    "basis": "GHG Protocol Scope 2 public consultation draft (Oct 2025) and TWG direction (Nov 2026)",
                    "checks": [c.to_dict() for c in proposed],
                    "hourly_matching": match.to_dict(),
                },
            },
            "electricity_system": {"system_impact": _grid_impact(r, ub),
                                   "additionality": assess_additionality(bid)},
            "cobenefits": {"assessment": _cobenefits(r, weights, demo),
                           "overlap_check": check_overlap(us_monetised_items(r))},
        })

    comp = {
        "workflow": "us_buyer_comparison",
        "buyer": {"name": buyer.name, "load_location": vars(buyer.load_location),
                  "annual_consumption_mwh": buyer.annual_consumption_mwh,
                  "reporting_year": buyer.reporting_year,
                  "load_profile": buyer.hourly_load.describe() if buyer.hourly_load else "annual total only"},
        "deliverability_rule": {"name": US_EGRID_OPTION.name, "mode": US_EGRID_OPTION.mode,
                                "status": US_EGRID_OPTION.status_label, "source_id": US_EGRID_OPTION.source_id},
        "bids": out_bids,
        "weight_sensitivity": weight_sensitivity(us_dimension_scores(results)),
        "sources": register_as_dicts(),
    }
    sizing = {"mode": "as_entered",
              "note": "Bid volumes as entered" + (" — SYNTHETIC DEMO VALUES for: " + ", ".join(
                  b.name for b in bids if b.synthetic) if any(b.synthetic for b in bids) else "")}
    s = ui.procurement_summary(comp, buyer, source, ui.deducted_mwh(existing), sizing, client_profile)
    if source is None:
        s["forecast_grid_imports_after_onsite_generation_mwh"] = None
    s.update({
        "market": buyer.load_location.bidding_zone,
        "buyer_location": buyer.load_location.name,
        "forecast_year": existing["forecast_year"],
        "units": UNITS,
        "time_resolution": source["time_resolution"] if source else "annual",
        "existing_procurement": existing,
        "data_mode": "Demo fixtures (EJScreen/Census/EIA); AVERT computed" if demo else "Live public APIs",
        "buyer_demand_exact_mwh": buyer.annual_consumption_mwh,
    })
    chain = ui.demand_chain({"procurement_summary": s, "source_scenario": source})
    s.update({
        "original_demand_mwh": chain["original"], "original_demand_label": chain["original_label"],
        "demand_overridden": chain["overridden"], "remaining_volume_to_procure_mwh_exact": chain["remaining"],
        "demand_basis": chain["basis"], "demand_basis_text": chain["basis_text"],
        "remaining_if_unconfirmed_confirmed_mwh": chain["other_remaining"],
    })
    remaining = s["remaining_volume_to_procure_mwh"]
    for row, b in zip(s["bid_fit"], out_bids):
        hm = b["scope2_accounting"]["proposed_view"]["hourly_matching"]
        row.update({
            "synthetic": b["synthetic"],
            "instrument_category": b["summary"]["instrument_category"],
            "generation_location": f"{b['summary']['generation_location']['name']} County, "
                                   f"{b['summary']['generation_location']['region']} "
                                   f"({b['summary']['generation_location']['bidding_zone']})",
            "deliverable_same_subregion": hm["deliverable"],
            "coverage_label": ("undefined (nothing left to procure)" if remaining <= 0
                               else f"{row['coverage_of_remaining_pct']:,.1f}%"),
        })
        s["hourly_matching"][b["name"]]["generation_profile"] = hm["generation_basis"]
    head = f"US buyer comparison — {buyer.name}"
    if source:
        comp = {"source_scenario": source, **comp}
        head += f" — Decarb scenario {source['scenario_id']}"
    comp = {"procurement_summary": s, **comp}
    checklist = ui._relabel_checklist(evidence_checklist(comp), comp)
    if source:
        checklist = [{"source_scenario_id": source["scenario_id"], **row} for row in checklist]
    return {"title": head, "comparison": comp, "checklist": checklist,
            "generated": datetime.now().strftime("%Y-%m-%d %H:%M"),
            "json": json.dumps(comp, indent=2, default=str)}
