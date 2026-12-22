"""
German buyer comparison: a buyer's remaining DE-LU requirement against two offers.

Two modes share one runner, so the page, the Excel workbook and the PDF all read the same
result dict:

    Enter two offers        the buyer types both offers (contracted MWh/yr, instrument and
                            delivery structure, location and bidding zone, delivery start
                            and term, price if supplied, Scope 2 / additionality evidence).
                            Volumes are used exactly as entered — never rescaled.
    Load illustrative bids  the two fixed ILLUSTRATIVE pilot bids (src/impact_ppa/scope2/
                            de_pilot.py). Only here may volumes be scaled to the buyer
                            ("demo sizing"), and every output says so.

Volumes (all MWh/yr, for the forecast year):
    original demand        the imported scenario's forecast grid imports after on-site
                           generation (or the manually entered demand)
    demand used            the value the buyer chose to compare against (may override)
    existing procurement   applicable positions (same rules as the US comparison:
                           term covers the forecast year, market DE-LU or EU-wide)
    remaining volume       demand used − CONFIRMED applicable positions (not below 0). The
                           volume if unconfirmed positions were confirmed is shown beside it
    volume in the year     an offer's contracted MWh/yr if its delivery window covers the
                           forecast year, else 0
    fit                    coverage = volume ÷ remaining; surplus (+) / shortfall (−)

Results that need missing inputs are reported as "not assessed" (price, hourly data,
co-benefit information) or "evidence missing" (Scope 2 criteria, additionality), each with
the decision it affects and the follow-up to close it.
"""

from __future__ import annotations

import json
from dataclasses import dataclass, field, replace
from datetime import date, datetime
from typing import Optional

from src import impact_ppa_ui as ui
from src import us_procurement as up
from src.impact_ppa.models import Technology
from src.impact_ppa.scope2.cobenefits import weight_sensitivity
from src.impact_ppa.scope2.comparison import compare_bids, evidence_checklist, render_markdown
from src.impact_ppa.scope2.de_pilot import GERMAN_CITIES, german_buyer
from src.impact_ppa.scope2.models import (
    AdditionalityEvidence, AttributeEvidence, Bid, BuyerProfile, CoBenefitIndicator, HourlyProfile,
    InstrumentType, Location, ProfileBasis, StorageSpec,
)
from src.impact_ppa.scope2.profiles import smard_proxy_profile

UNITS = "MWh/yr"
MARKET = ui.BIDDING_ZONE_DE
MODE_OFFERS, MODE_DEMO = "offers", "illustrative"
MODE_LABEL = {MODE_OFFERS: "Enter two offers", MODE_DEMO: "Load illustrative bids"}
DEMO_LABEL = "ILLUSTRATIVE / FICTIONAL VALUES — not a real project, developer or offer"

# Instruments offered in the German form, and how each delivers (for the fit table)
INSTRUMENT_CATEGORY = {
    InstrumentType.PHYSICAL_PPA.value: up.PHYSICAL,
    InstrumentType.SLEEVED_PPA.value: f"{up.PHYSICAL} (supplier-delivered)",
    InstrumentType.VPPA.value: "Financial (virtual) — attributes via HKN",
    InstrumentType.GO.value: "Attribute-only (HKN)",
}
DELIVERY_STRUCTURES = ["Pay-as-produced", "Baseload (firmed by the supplier)", "Shaped / profiled",
                       "Not stated"]
PRICE_BASES = ["Fixed €/MWh", "Fixed €/MWh with indexation", "Market-linked (discount to spot)",
               "Strike price (virtual PPA)", "Other — see notes"]
TECHNOLOGIES = [Technology.ONSHORE_WIND.value, Technology.OFFSHORE_WIND.value, Technology.SOLAR_UTILITY.value,
                Technology.SOLAR_DISTRIBUTED.value, Technology.SOLAR_STORAGE.value, Technology.BIOMASS.value]
# SMARD DE-LU fleet shapes available as a generation proxy, by technology
PROXY_SERIES = {Technology.ONSHORE_WIND.value: "wind_onshore_mwh",
                Technology.OFFSHORE_WIND.value: "wind_onshore_mwh",
                Technology.SOLAR_UTILITY.value: "solar_mwh",
                Technology.SOLAR_DISTRIBUTED.value: "solar_mwh",
                Technology.SOLAR_STORAGE.value: "solar_mwh"}
PROFILE_NONE, PROFILE_PROXY, PROFILE_UPLOAD = "none", "fleet_proxy", "upload"
BUNDESLAENDER = ["Baden-Württemberg", "Bayern", "Berlin", "Brandenburg", "Bremen", "Hamburg", "Hessen",
                 "Mecklenburg-Vorpommern", "Niedersachsen", "Nordrhein-Westfalen", "Rheinland-Pfalz",
                 "Saarland", "Sachsen", "Sachsen-Anhalt", "Schleswig-Holstein", "Thüringen",
                 "Luxembourg", "Offshore (AWZ)"]
VINTAGE_CHECK_YEAR = 2025      # the engine's Scope 2 certificate-vintage check year (BuyerProfile.reporting_year)
DIMENSIONS = ("public_health", "economic_development", "ecosystem_services", "community_benefits",
              "grid_reliability")

NOT_ASSESSED, EVIDENCE_MISSING, CONTRADICTED = "not assessed", "evidence missing", "contradicted"
ASSESSED, PROXY, ASSUMPTION = "assessed", "assessed with a proxy", "assumption"


# ── Offers ──────────────────────────────────────────────────────────────────────

@dataclass
class DeOffer:
    name: str
    technology: str                        # Technology value
    instrument: str                        # InstrumentType value (key of INSTRUMENT_CATEGORY)
    contracted_mwh: float                  # buyer-contracted MWh/yr, as offered
    delivery_start_year: int
    term_years: int
    delivery_structure: str = "Not stated"
    developer: str = ""
    location: str = ""                     # project site (municipality / Landkreis)
    region: str = ""                       # Bundesland
    bidding_zone: str = MARKET
    latitude: Optional[float] = None
    longitude: Optional[float] = None
    capacity_mw: float = 0.0               # 0 = not stated
    project_output_mwh: float = 0.0        # whole project's expected output; 0 = not stated
    price_eur_mwh: Optional[float] = None  # None = not supplied
    price_basis: str = ""
    price_notes: str = ""
    demo: bool = False                     # fictional values: labelled everywhere
    storage_mw: float = 0.0
    storage_mwh: float = 0.0
    # Scope 2 evidence (None = not evidenced)
    registry: str = ""
    certs_transferred: Optional[bool] = None
    cancelled_for_buyer: Optional[bool] = None
    exclusive_claim: Optional[bool] = None
    eeg_market_premium: Optional[bool] = None
    supplier_not_claiming: Optional[bool] = None
    vintage_year: Optional[int] = None
    granularity: Optional[str] = None      # annual | monthly | hourly
    # Additionality evidence
    project_status: Optional[str] = None   # new_build | existing | repowering
    commissioning_date: Optional[date] = None
    ppa_signing_date: Optional[date] = None
    cited_in_financing: Optional[bool] = None
    # Hourly generation
    profile: str = PROFILE_NONE
    profile_mwh: Optional[list] = field(default=None, repr=False)
    profile_name: str = ""
    # Co-benefit information supplied with the offer (0–100 per dimension; None = not supplied)
    cobenefit_ratings: dict = field(default_factory=dict)

    @property
    def delivery_end_year(self) -> int:
        return self.delivery_start_year + self.term_years - 1

    def delivers_in(self, year: int) -> bool:
        return self.delivery_start_year <= year <= self.delivery_end_year

    @property
    def output_mwh(self) -> float:
        if self.profile == PROFILE_UPLOAD and self.profile_mwh:
            return sum(self.profile_mwh)
        return self.project_output_mwh or self.contracted_mwh

    def to_dict(self) -> dict:
        d = {k: v for k, v in vars(self).items() if k != "profile_mwh"}
        d["has_uploaded_profile"] = bool(self.profile_mwh)
        d["delivery_end_year"] = self.delivery_end_year
        for k in ("commissioning_date", "ppa_signing_date"):
            d[k] = d[k].isoformat() if d[k] else None
        return d


def offer_errors(o: DeOffer, label: str = "") -> list[str]:
    """Validation, in the US form's terms where the fields mean the same."""
    p = f"{label or o.name}: "
    err = []
    if not o.name.strip():
        err.append(f"{p}enter a name")
    if o.contracted_mwh <= 0:
        err.append(f"{p}enter the buyer-contracted volume (MWh/yr)")
    if o.instrument not in INSTRUMENT_CATEGORY:
        err.append(f"{p}choose an instrument")
    if not (1 <= o.term_years <= 30):
        err.append(f"{p}contract term must be 1–30 years")
    if not (2000 <= o.delivery_start_year <= 2060):
        err.append(f"{p}delivery start year must be 2000–2060")
    if not o.bidding_zone.strip():
        err.append(f"{p}enter the project's bidding zone")
    if o.price_eur_mwh is not None:
        if o.price_eur_mwh < 0:
            err.append(f"{p}price cannot be negative")
        if o.price_basis not in PRICE_BASES:
            err.append(f"{p}choose the price basis")
    if o.storage_mwh > 0 and o.storage_mw <= 0:
        err.append(f"{p}storage energy entered without storage power")
    for v, lo, hi, what in ((o.latitude, -90, 90, "latitude"), (o.longitude, -180, 180, "longitude")):
        if v is not None and not (lo <= v <= hi):
            err.append(f"{p}{what} out of range")
    if o.profile == PROFILE_PROXY and o.technology not in PROXY_SERIES:
        err.append(f"{p}no SMARD fleet proxy for {o.technology}; upload a profile or choose none")
    if o.profile == PROFILE_UPLOAD and not o.profile_mwh:
        err.append(f"{p}upload the hourly generation profile, or choose none")
    if o.contracted_mwh > 0 and o.output_mwh < o.contracted_mwh * (1 - 1e-9):
        err.append(f"{p}contracted volume exceeds the project's stated output "
                   f"({o.output_mwh:,.3f} MWh/yr)")
    for d, v in o.cobenefit_ratings.items():
        if v is not None and not (0 <= v <= 100):
            err.append(f"{p}{d.replace('_', ' ')} rating must be 0–100")
    return err


def _proxy_label(o: DeOffer, series: str) -> str:
    shape = "onshore wind" if series.startswith("wind") else "PV"
    extra = " (onshore shape used for an offshore project)" if o.technology == Technology.OFFSHORE_WIND.value else ""
    return (f"FLEET PROXY: SMARD DE-LU {shape} 2025 shape{extra} scaled to the offer's "
            f"{o.output_mwh:,.1f} MWh/yr — not a site yield model")


def offer_to_bid(o: DeOffer, idx: int) -> Bid:
    """The engine's Bid for one entered offer. Nothing is scaled."""
    output = o.output_mwh
    profile = None
    if o.profile == PROFILE_PROXY:
        series = PROXY_SERIES[o.technology]
        profile = smard_proxy_profile(series, output, _proxy_label(o, series), qualified=True)
    elif o.profile == PROFILE_UPLOAD:
        profile = HourlyProfile(values_mwh=list(o.profile_mwh), basis=ProfileBasis.PROJECT_ESTIMATE, year=2025,
                                basis_label=f"Uploaded with the offer ({o.profile_name or 'CSV'}): hourly MWh; "
                                            "not verified by this tool", qualified=True)
    zone = o.bidding_zone.strip()
    indicators = [CoBenefitIndicator(d, f"{d}_offer_rating", "Rating from information supplied with the offer",
                                     float(v), scoring_rule="0–100 analyst rating entered by the user",
                                     source="offer-supplied (entered by the user)")
                  for d, v in o.cobenefit_ratings.items() if v is not None]
    return Bid(
        bid_id=f"DE-OFFER-{idx}",
        name=o.name.strip(),
        developer=o.developer.strip() or "not stated",
        technology=Technology(o.technology),
        generation_location=Location(o.location.strip() or "not stated", o.latitude, o.longitude,
                                     "DE" if zone == MARKET else zone[:2], zone, o.region),
        capacity_mw=o.capacity_mw,
        annual_generation_mwh=output,
        instrument=InstrumentType(o.instrument),
        contracted_share=min(o.contracted_mwh / output, 1.0),
        contract_term_years=o.term_years,
        storage=StorageSpec(power_mw=o.storage_mw, energy_mwh=o.storage_mwh) if o.storage_mw > 0 else None,
        generation_profile=profile,
        attributes=AttributeEvidence(
            registry=o.registry.strip() or None, certificates_transferred_to_buyer=o.certs_transferred,
            cancellation_on_behalf_of_buyer=o.cancelled_for_buyer,
            exclusive_claim_no_double_issuance=o.exclusive_claim, receives_eeg_market_premium=o.eeg_market_premium,
            certificate_vintage_year=o.vintage_year, certificate_granularity=o.granularity,
            supplier_not_claiming_attributes=o.supplier_not_claiming),
        additionality=AdditionalityEvidence(
            project_status=o.project_status, commissioning_date=o.commissioning_date,
            ppa_signing_date=o.ppa_signing_date, ppa_cited_in_financing=o.cited_in_financing),
        indicators=indicators,
        monetised=[],
        data_label=DEMO_LABEL if o.demo else "Offer as entered by the user",
    )


def fictional_offers(year: int) -> list[DeOffer]:
    """Two clearly fictional offers for a walkthrough (named 'Fictional …', flagged demo).
    Small volumes, so the user sets them against their own requirement."""
    return [
        DeOffer(name="Fictional Offer A — Nordwind sleeved PPA", technology=Technology.ONSHORE_WIND.value,
                instrument=InstrumentType.SLEEVED_PPA.value, contracted_mwh=36.0,
                delivery_start_year=year - 8, term_years=10, delivery_structure="Pay-as-produced",
                developer="Fictional Developer North", location="Fictional site, Landkreis Uckermark",
                region="Brandenburg", latitude=53.32, longitude=13.86, capacity_mw=0.02,
                project_output_mwh=48.0, price_eur_mwh=72.0, price_basis="Fixed €/MWh", demo=True,
                registry="UBA HKNR", certs_transferred=True, cancelled_for_buyer=True, exclusive_claim=True,
                eeg_market_premium=False, supplier_not_claiming=True, vintage_year=VINTAGE_CHECK_YEAR,
                granularity="monthly", project_status="new_build", commissioning_date=date(year - 9, 6, 1),
                ppa_signing_date=date(year - 10, 3, 1), cited_in_financing=True, profile=PROFILE_PROXY),
        DeOffer(name="Fictional Offer B — Isarsonne physical PPA", technology=Technology.SOLAR_UTILITY.value,
                instrument=InstrumentType.PHYSICAL_PPA.value, contracted_mwh=44.0,
                delivery_start_year=year - 5, term_years=12, delivery_structure="Pay-as-produced",
                developer="Fictional Developer South", location="Fictional site, Landkreis Landshut",
                region="Bayern", latitude=48.54, longitude=12.15, capacity_mw=0.045, demo=True,
                registry="UBA HKNR", certs_transferred=True, vintage_year=VINTAGE_CHECK_YEAR, project_status="new_build",
                commissioning_date=date(year - 6, 4, 1), profile=PROFILE_NONE),
    ]


# ── Buyer ───────────────────────────────────────────────────────────────────────

def manual_buyer(name: str, city: str, annual_mwh: float, load_profile: str = ui.IMPORT_ANNUAL) -> BuyerProfile:
    case = {ui.IMPORT_ANNUAL: "annual_only", ui.IMPORT_OFFICE: "office", ui.IMPORT_FLAT: "flat_24_7"}[load_profile]
    b = german_buyer(case, city, annual_mwh)
    return replace(b, name=name.strip() or f"Buyer ({city})")


def existing(positions: list[dict], year: int, market: str = MARKET) -> dict:
    s = up.existing_summary([up.ExistingPosition(**p) for p in positions], year, market)
    s["basis"] = ("Remaining volume = buyer demand used less every confirmed, applicable position (term covers "
                  f"the forecast year; market {market} or EU-wide), physical or attribute-only/financial. "
                  "Unconfirmed positions are not deducted; the volume that would remain if they were confirmed "
                  "is shown separately.")
    return s


# ── Comparison ──────────────────────────────────────────────────────────────────

def _hourly_entry(h: dict, bid: Bid) -> dict:
    gp = bid.generation_profile
    proxy = gp is not None and gp.basis == ProfileBasis.FLEET_PROXY
    out = {**h, "generation_profile": gp.basis_label if gp else "none supplied",
           "generation_profile_is_proxy": proxy}
    if h["assessed"] and proxy:
        out["label"] = f"{h['label']} — generation is a FLEET PROXY"
    return out


def _cobenefit_basis(comp: dict, bids: list[Bid]) -> None:
    """Say what each co-benefit score rests on. The engine scores generation timing from the
    hourly shape alone: if that is an offer's only indicator, no co-benefit information was
    supplied, so there is no composite; a fleet-average shape is marked as a proxy."""
    for b, bid in zip(comp["bids"], bids):
        a = b["cobenefits"]["assessment"]
        gp = bid.generation_profile
        a["uses_fleet_proxy"] = gp is not None and gp.basis == ProfileBasis.FLEET_PROXY
        grid = a["dimensions"]["grid_reliability"]
        grid["fleet_proxy"] = a["uses_fleet_proxy"] and grid["score"] is not None
        if not bid.indicators and a["composite_score"] is not None:
            a["composite_score"] = None
            a["composite_basis"] = ("Not assessed: no co-benefit information supplied (output timing alone is not "
                                    "a co-benefit assessment)")
    comp["weight_sensitivity"] = weight_sensitivity({
        b["name"]: {d: (None if b["cobenefits"]["assessment"]["composite_score"] is None else v["score"])
                    for d, v in b["cobenefits"]["assessment"]["dimensions"].items()} for b in comp["bids"]})


def _fit_rows(bids: list[Bid], offers: Optional[list[DeOffer]], remaining: float, year: int, demo: bool) -> list[dict]:
    rows = []
    for k, b in enumerate(bids):
        o = offers[k] if offers else None
        exact = o.contracted_mwh if o else b.contracted_annual_mwh
        delivers = o.delivers_in(year) if o else None          # illustrative bids state no delivery years
        vol = 0.0 if delivers is False else exact
        diff = vol - remaining
        loc = b.generation_location
        rows.append({
            "bid": b.name,
            "technology": b.technology.value,
            "instrument": b.instrument.value,
            "instrument_category": INSTRUMENT_CATEGORY.get(b.instrument.value, b.instrument.value),
            "delivery_structure": o.delivery_structure if o else "Pay-as-produced (illustrative)",
            "generation_location": f"{loc.name}, {loc.region} ({loc.bidding_zone})" if loc.region
                                   else f"{loc.name} ({loc.bidding_zone})",
            "bidding_zone": loc.bidding_zone,
            "delivery_start_year": o.delivery_start_year if o else None,
            "delivery_end_year": o.delivery_end_year if o else None,
            "term_years": b.contract_term_years,
            "delivery_window": (f"{o.delivery_start_year}–{o.delivery_end_year} ({o.term_years} yrs)" if o
                                else f"not stated (illustrative; {b.contract_term_years}-year term)"),
            "delivers_in_forecast_year": {True: "yes", False: "no", None: "not stated"}[delivers],
            "contracted_mwh_yr": round(exact, 3),
            "contracted_exact": exact,
            "volume_in_forecast_year_mwh": vol,
            "indicative_annual_coverage_pct": None,
            "coverage_of_remaining_pct": round(100 * vol / remaining, 1) if remaining > 0 else None,
            "coverage_label": ("undefined (nothing left to procure)" if remaining <= 0
                               else f"{100 * vol / remaining:,.1f}%"),
            "surplus_shortfall_mwh_yr": round(diff, 1),
            "surplus_shortfall_exact": diff,
            "fit": "surplus" if round(diff, 1) > 0 else "shortfall" if round(diff, 1) < 0 else "matches",
            "oversized": remaining > 0 and vol > ui.OVERSIZED_FACTOR * remaining,
            "demo": demo or bool(o and o.demo),
        })
    return rows


def _commercial(bids: list[Bid], offers: Optional[list[DeOffer]], fit: list[dict]) -> dict:
    out = {}
    for k, b in enumerate(bids):
        o = offers[k] if offers else None
        price = o.price_eur_mwh if o else None
        vol = fit[k]["volume_in_forecast_year_mwh"]
        virtual = b.instrument == InstrumentType.VPPA
        out[b.name] = {
            "price_eur_mwh": price,
            "price_basis": (o.price_basis if o and price is not None else "not supplied"),
            "price_notes": o.price_notes if o else "",
            "status": ASSESSED if price is not None else NOT_ASSESSED,
            "delivery_structure": fit[k]["delivery_structure"],
            "delivery_window": fit[k]["delivery_window"],
            "indicative_annual_value_eur": None if price is None else price * vol,
            "value_basis": ("not assessed — price not supplied" if price is None else
                            f"{price:,.2f} €/MWh × {vol:,.3f} MWh/yr in the forecast year"
                            + (" — strike-price notional of a financial PPA, not a supply cost" if virtual
                               else " — before balancing, sleeving and HKN fees")),
            "note": ("Illustrative pilot bids carry no price." if not o else
                     "" if price is not None else "Price not supplied with the offer."),
        }
    return out


def decision_gaps(s: dict, comp: dict, bids: list[Bid]) -> list[dict]:
    """Each result area per offer: its status, what is missing, the decision it affects and
    the follow-up that closes it. Written from the result; nothing here changes a score."""
    rows = []
    year = s["forecast_year"]

    def add(bid, area, status, finding, decision, follow):
        rows.append({"bid": bid, "area": area, "status": status, "finding": finding,
                     "decision_affected": decision, "follow_up": follow})

    ex = s["existing_procurement"]
    if ex["none_entered"]:
        add("Buyer (all offers)", "Existing procurement", ASSUMPTION,
            "No existing positions entered: 0 MWh/yr assumed.", "The remaining volume both offers are sized against.",
            "Confirm existing PPAs, green tariffs and HKN held for the forecast year.")
    elif ex["unconfirmed_mwh"]:
        add("Buyer (all offers)", "Existing procurement", EVIDENCE_MISSING,
            f"{ex['unconfirmed_mwh']:,.3f} MWh/yr of applicable positions are unconfirmed and not deducted. If "
            f"confirmed, {s['remaining_if_unconfirmed_confirmed_mwh']:,.3f} MWh/yr remains instead of "
            f"{s['remaining_volume_to_procure_mwh_exact']:,.3f}.",
            "The remaining volume both offers are sized against.", "Confirm the unconfirmed positions.")
    for g in s["key_tradeoffs"]["buyer_side_gaps"]:
        add("Buyer (all offers)", "Scope 2 reporting (buyer side)", EVIDENCE_MISSING, g,
            "How uncovered load is reported in market-based Scope 2.",
            "Load the residual mix factor (AIB European Residual Mix) for the reporting year.")

    by_name = {b["name"]: b for b in comp["bids"]}
    for f, bid in zip(s["bid_fit"], bids):
        n = f["bid"]
        b = by_name[n]
        if f["delivers_in_forecast_year"] == "no":
            add(n, "Annual volume fit", ASSESSED,
                f"Delivery window {f['delivery_window']} does not cover {year}: 0 MWh/yr counted.",
                "Whether this offer serves the forecast year at all.", "Ask for a delivery start or term covering the year.")
        else:
            gap = abs(f["surplus_shortfall_mwh_yr"])
            msg = {"surplus": f"Surplus {gap:,.1f} MWh/yr over the remaining volume.",
                   "shortfall": f"Shortfall {gap:,.1f} MWh/yr against the remaining volume.",
                   "matches": "Matches the remaining volume."}[f["fit"]]
            dec = {"surplus": "Whether to accept over-contracting (resale, volume-reduction clause or a smaller share).",
                   "shortfall": "How much residual volume to source elsewhere (second offer, supplier tariff or HKN).",
                   "matches": "None on volume."}[f["fit"]]
            fol = {"surplus": "Negotiate the contracted share or a volume tolerance band.",
                   "shortfall": "Plan the residual volume, or ask whether the offer can be increased.",
                   "matches": "Confirm the P50 output behind the contracted volume."}[f["fit"]]
            if f["delivers_in_forecast_year"] == "not stated":
                msg += " Delivery years not stated — assumed to deliver in the forecast year."
                fol += " Confirm the delivery start year and term."
            add(n, "Annual volume fit", ASSESSED, msg, dec, fol)

        c = s["commercial_terms"][n]
        if c["status"] == NOT_ASSESSED:
            add(n, "Commercial terms", NOT_ASSESSED, c["note"] or "Price not supplied.",
                "Commercial comparison of the offers and budget approval.",
                "Request the price (€/MWh), its basis and indexation, and balancing, sleeving and HKN fees.")
        else:
            add(n, "Commercial terms", ASSESSED, f"{c['price_eur_mwh']:,.2f} €/MWh, {c['price_basis']}.",
                "Commercial comparison of the offers.", "Confirm fees and indexation in the term sheet.")

        h = s["hourly_matching"][n]
        if not h["assessed"]:
            add(n, "Hourly matching", NOT_ASSESSED, h["detail"]
                + (" (generation would be a FLEET PROXY, not a site profile)" if h.get("generation_profile_is_proxy")
                   else ""),
                "Whether the offer supports an hourly (24/7, PROPOSED) matching claim and fits the load shape.",
                "Provide buyer interval data (8,760 h) and request the offer's hourly P50 generation profile.")
        elif h.get("generation_profile_is_proxy"):
            add(n, "Hourly matching", PROXY, f"{h['label']}. Generation profile: {h['generation_profile']}.",
                "Hourly fit — indicative only, because the shape is a fleet average.",
                "Request the project's own hourly P50 profile.")
        else:
            add(n, "Hourly matching", ASSESSED, h["label"], "Hourly fit (PROPOSED view).", "—")

        q = b["scope2_accounting"]["adopted_view"]["instrument_qualification"]
        checks = {x["id"]: x for x in b["scope2_accounting"]["adopted_view"]["checks"]}
        for i in q["contradicted"]:
            add(n, "Scope 2 evidence (adopted 2015)", CONTRADICTED,
                f"{i}: " + ("; ".join(checks[i]["gaps"]) or checks[i]["finding"]),
                "Whether the contracted MWh can be reported at zero emissions in market-based Scope 2.",
                "Resolve before signing; as offered, the claim fails this criterion.")
        for i in q["gaps"]:
            add(n, "Scope 2 evidence (adopted 2015)", EVIDENCE_MISSING,
                f"{i}: " + ("; ".join(checks[i]["gaps"]) or checks[i]["criterion"]),
                "Whether the contracted MWh can be reported at zero emissions in market-based Scope 2.",
                "Request the contract clause or registry record that evidences it.")
        if not q["contradicted"] and not q["gaps"]:
            add(n, "Scope 2 evidence (adopted 2015)", ASSESSED, q["summary"],
                "Market-based Scope 2 claim.", "Verify the documents behind the entries.")

        ad = b["electricity_system"]["additionality"]
        if ad["missing_evidence"]:
            add(n, "Additionality", EVIDENCE_MISSING, "; ".join(ad["missing_evidence"]),
                "Whether the buyer may say the PPA enabled new generation (an impact claim; not Scope 2).",
                "Request commissioning and PPA signing dates and the financing reference.")
        else:
            add(n, "Additionality", ASSESSED, ad["conclusion"], "Impact claim.", "—")

        cob = b["cobenefits"]["assessment"]
        if cob["composite_score"] is None:
            add(n, "Co-benefits", NOT_ASSESSED, "No co-benefit information supplied with the offer.",
                "Co-benefit ranking between the offers.",
                "Request community participation (§6 EEG), land use, biodiversity and local-jobs information.")
        else:
            missing = [d.replace("_", " ") for d, v in cob["dimensions"].items() if v["score"] is None]
            add(n, "Co-benefits", ASSESSED if not missing else EVIDENCE_MISSING,
                f"Composite {cob['composite_score']:.1f}" + (f"; no information for {', '.join(missing)}" if missing else "")
                + ("; output timing from a FLEET PROXY" if cob["uses_fleet_proxy"] else ""),
                "Co-benefit ranking between the offers.",
                "Request the missing dimensions." if missing else "Verify the supplied information.")
    return rows


def decision_text(s: dict) -> str:
    """'Decision at hand' — the same sentence the workbook's live formula writes."""
    parts = []
    for f in s["bid_fit"]:
        cov = ("undefined" if s["remaining_volume_to_procure_mwh_exact"] <= 0
               else f"{f['volume_in_forecast_year_mwh'] / s['remaining_volume_to_procure_mwh_exact']:.1%}")
        parts.append(f"{f['bid']} covers {cov} ({_sgn(f['surplus_shortfall_exact'])} MWh/yr, {f['fit']})")
    n_open = sum(1 for g in s["decision_gaps"] if g["status"] in (NOT_ASSESSED, EVIDENCE_MISSING, CONTRADICTED))
    return (f"Decision at hand: which offer, if either, to take forward for "
            f"{s['remaining_volume_to_procure_mwh_exact']:,.3f} MWh/yr of remaining volume to procure "
            f"({s['market']}, {s['forecast_year']}, {ui.BASIS_SHORT[ui.demand_basis(s['existing_procurement'])]}). " + "; ".join(parts) + f". Evidence still needed: "
            f"{n_open} open items, listed under evidence gaps.")


def _sgn(x: float) -> str:
    x = round(x, 1)
    return "0.0" if x == 0 else (f"+{x:,.1f}" if x > 0 else f"−{-x:,.1f}")


def run_de_comparison(buyer: BuyerProfile, mode: str, forecast_year: int, existing_summary: dict,
                      offers: Optional[list[DeOffer]] = None, rule: str = "de_lu_zonal",
                      weights: Optional[dict] = None, source: Optional[dict] = None,
                      carbon_value: Optional[float] = 300.0, marginal_ef: Optional[float] = None,
                      sizing: str = ui.SIZING_OFFERED, client_profile: Optional[str] = None) -> dict:
    """One German comparison (see module doc). Returns {"title", "comparison", "checklist",
    "markdown", "json", "generated"} — the page and both exports are rendered from it."""
    used = buyer.annual_consumption_mwh
    deducted = ui.deducted_mwh(existing_summary)
    remaining = max(used - deducted, 0.0)
    if mode == MODE_OFFERS:
        if not offers or len(offers) != 2:
            raise ValueError("Enter two offers")
        errs = [e for k, o in enumerate(offers) for e in offer_errors(o, f"Offer {'AB'[k]}")]
        if len({o.name.strip() for o in offers}) != 2:
            errs.append("The two offers need different names")
        if errs:
            raise ValueError("; ".join(errs))
        bids = [offer_to_bid(o, k + 1) for k, o in enumerate(offers)]
        sizing_rec = {"mode": "as_entered", "note": "Offer volumes as entered — not rescaled"
                      + (" — " + DEMO_LABEL + ": " + ", ".join(o.name for o in offers if o.demo)
                         if any(o.demo for o in offers) else "")}
    elif mode == MODE_DEMO:
        offers = None
        bids, sizing_rec = ui.sized_pilot_bids(remaining or used, sizing, carbon_value)
        sizing_rec["note"] = f"{DEMO_LABEL} (illustrative pilot bids). " + sizing_rec["note"]
    else:
        raise ValueError(f"Unknown mode {mode!r}")

    comp = compare_bids(buyer, bids, weights=weights, rule=ui.DE_RULES[rule], marginal_ef_t_per_mwh=marginal_ef)
    _cobenefit_basis(comp, bids)
    for k, (b, bid) in enumerate(zip(comp["bids"], bids)):
        b["demo"] = mode == MODE_DEMO or bid.data_label == DEMO_LABEL
        b["input"] = offers[k].to_dict() if offers else None
    s = ui.procurement_summary(comp, buyer, source, deducted, sizing_rec, client_profile)
    s["hourly_matching"] = {b.name: _hourly_entry(s["hourly_matching"][b.name], b) for b in bids}
    s["bid_fit"] = _fit_rows(bids, offers, remaining, forecast_year, mode == MODE_DEMO)
    for row, b in zip(s["bid_fit"], comp["bids"]):
        hm = b["scope2_accounting"]["proposed_view"]["hourly_matching"]
        row["indicative_annual_coverage_pct"] = hm["annual_volume_coverage_pct"]
    s["key_tradeoffs"] = ui._key_tradeoffs(comp, s["bid_fit"], s["hourly_matching"],
                                           sizing_rec.get("mode") == "scaled")
    original = source["imported_net_grid_demand_mwh_exact"] if source else used
    s.update({
        "mode": mode,
        "mode_label": MODE_LABEL[mode],
        "demo": any(f["demo"] for f in s["bid_fit"]),
        "demo_label": DEMO_LABEL,
        "market": buyer.load_location.bidding_zone or MARKET,
        "buyer_location": buyer.load_location.name,
        "forecast_year": forecast_year,
        "units": UNITS,
        "time_resolution": source["time_resolution"] if source else "annual",
        "original_demand_mwh": original,
        "original_demand_label": (f"{ui.LABEL_GRID_IMPORTS}, {forecast_year} (original forecast, Decarb scenario {source['scenario_id']})"
                                  if source else "Buyer demand as entered (manual)"),
        "buyer_demand_exact_mwh": used,
        "demand_overridden": bool(source) and abs(used - original) > 0.0005,
        "existing_procurement": existing_summary,
        "remaining_volume_to_procure_mwh_exact": remaining,
        "data_mode": ("Illustrative pilot bid data (ILLUSTRATIVE_BIDS); generation = SMARD DE-LU 2025 fleet proxies"
                      if mode == MODE_DEMO else "Offers as entered by the user"),
    })
    chain = ui.demand_chain({"procurement_summary": s})
    s.update({"demand_basis": chain["basis"], "demand_basis_text": chain["basis_text"],
              "remaining_if_unconfirmed_confirmed_mwh": chain["other_remaining"]})
    s["commercial_terms"] = _commercial(bids, offers, s["bid_fit"])
    s["decision_gaps"] = decision_gaps(s, comp, bids)
    s["decision_at_hand"] = decision_text(s)

    title = f"German buyer comparison — {buyer.name}"
    checklist = ui._relabel_checklist(evidence_checklist(comp), comp)
    if source:
        comp = {"source_scenario": source, **comp}
        title += f" — Decarb scenario {source['scenario_id']}"
        checklist = [{"source_scenario_id": source["scenario_id"], **row} for row in checklist]
    comp = {"procurement_summary": s, "workflow": "de_buyer_comparison", **comp}
    md = ui._relabel_markdown(render_markdown(comp, title=title), comp)
    md = md.replace("## Side-by-side", _markdown(s) + "## Side-by-side", 1)
    if source:
        head, _, rest = md.partition("\n")
        md = head + "\n\n" + ui._source_markdown(source) + rest
    return {"title": title, "comparison": comp, "checklist": checklist, "markdown": md,
            "json": json.dumps(comp, indent=2, default=str),
            "generated": datetime.now().strftime("%Y-%m-%d %H:%M")}


def _markdown(s: dict) -> str:
    L = ["## Decision summary", "", s["decision_at_hand"], ""]
    if s["demo"]:
        L += [f"> **{s['demo_label']}**", ""]
    chain = ui.demand_chain({"procurement_summary": s})
    L += [f"- **Mode:** {s['mode_label']}",
          f"- **{s['original_demand_label']}:** {s['original_demand_mwh']:,.3f} MWh/yr",
          f"- **{ui.LABEL_USED}:** {s['buyer_demand_exact_mwh']:,.3f} MWh/yr"
          + (" (overridden by the user)" if s["demand_overridden"] else ""),
          *[f"- **{lab}:** {v:,.3f} MWh/yr" for lab, v in ui.procurement_lines(chain)],
          f"- **{ui.LABEL_BASIS}:** {chain['basis_text']} ({s['market']}, forecast year {s['forecast_year']})",
          f"- **Existing procurement:** {s['existing_procurement']['label']}",
          f"- **Volumes:** {s['bid_sizing']['note']}", "",
          f"| Offer | Delivers in forecast year | Volume in year, MWh/yr | Coverage ({chain['basis_short']}) | Surplus (+) / shortfall (−) | "
          "Price | Hourly matching |", "|---|---|---|---|---|---|---|"]
    for f in s["bid_fit"]:
        c = s["commercial_terms"][f["bid"]]
        price = "not supplied" if c["price_eur_mwh"] is None else f"{c['price_eur_mwh']:,.2f} €/MWh ({c['price_basis']})"
        L.append(f"| {f['bid']} | {f['delivers_in_forecast_year']} | {f['volume_in_forecast_year_mwh']:,.3f} | "
                 f"{f['coverage_label']} | {f['surplus_shortfall_mwh_yr']:+,.1f} ({f['fit']}) | {price} | "
                 f"{s['hourly_matching'][f['bid']]['label']} |")
    L += ["", "## Gaps and the decisions they affect", "",
          "| Offer | Result | Status | Finding | Decision affected | Follow-up |", "|---|---|---|---|---|---|"]
    for g in s["decision_gaps"]:
        L.append(f"| {g['bid']} | {g['area']} | {g['status']} | {g['finding']} | {g['decision_affected']} | "
                 f"{g['follow_up']} |")
    return "\n".join(L) + "\n\n"


__all__ = ["DeOffer", "offer_errors", "offer_to_bid", "fictional_offers", "manual_buyer", "existing",
           "run_de_comparison", "decision_gaps", "decision_text", "GERMAN_CITIES"]
