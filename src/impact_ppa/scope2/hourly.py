"""
Hourly matching of a bid's contracted generation (with optional co-located
storage) against a buyer's load, plus a configurable deliverability rule.

The result is quantified ONLY when both the buyer load profile and the bid's
generation profile are present and marked `qualified`.  Otherwise the function
returns what can still be assessed (annual volume coverage, deliverability) and
lists the conclusions that stay open.
"""

from dataclasses import dataclass, field, asdict
from typing import List, Optional, Tuple

from src.impact_ppa.scope2.models import HOURS_PER_YEAR, Bid, BuyerProfile, Location, StorageSpec
from src.impact_ppa.scope2.profiles import berlin_local_hours

QUANTIFIED = "quantified"
NOT_QUANTIFIED = "not quantified — conclusion open"


# ── Deliverability rule ─────────────────────────────────────────────────────

@dataclass(frozen=True)
class DeliverabilityRule:
    name: str
    mode: str                      # "same_bidding_zone" | "listed_zones" | "same_country"
    allowed_zones: Tuple[str, ...] = ()
    source_id: str = ""
    status_label: str = ""

    def check(self, generation: Location, load: Location) -> Tuple[bool, str]:
        if self.mode == "same_bidding_zone":
            ok = generation.bidding_zone == load.bidding_zone
            why = (f"generation in {generation.bidding_zone}, load in {load.bidding_zone}: "
                   f"{'same' if ok else 'different'} bidding zone")
        elif self.mode == "listed_zones":
            ok = generation.bidding_zone in self.allowed_zones and load.bidding_zone in self.allowed_zones
            why = (f"generation zone {generation.bidding_zone}, load zone {load.bidding_zone}; "
                   f"allowed set {list(self.allowed_zones)}")
        elif self.mode == "same_country":
            ok = generation.country == load.country
            why = f"generation country {generation.country}, load country {load.country}"
        else:
            raise ValueError(f"Unknown deliverability mode {self.mode!r}")
        return ok, why


DE_LU_ZONAL = DeliverabilityRule(
    name="Same bidding zone (DE-LU)",
    mode="same_bidding_zone",
    source_id="GHGP_S2_PC_2025",
    status_label="PROPOSED — not yet adopted (draft QC5: ENTSO-E zonal pricing boundaries)",
)

EU_GO_MARKET_2015 = DeliverabilityRule(
    name="EU multi-country certificate market (2015 guidance)",
    mode="listed_zones",
    # AIB/EECS member markets relevant here; extend as needed.
    allowed_zones=("DE-LU", "AT", "FR", "NL", "BE", "DK1", "DK2", "PL", "CZ", "ES", "PT",
                   "IT-NORD", "SE3", "SE4", "NO1", "NO2", "FI", "IE-SEM", "CH"),
    source_id="GHGP_S2_2015",
    status_label="ADOPTED (2015 Ch. 7.5: 'The EU represents a multi-country market')",
)

US_EGRID_OPTION = DeliverabilityRule(
    name="Same eGRID subregion (US option a)",
    mode="same_bidding_zone",
    source_id="GHGP_S2_PC_2025",
    status_label="PROPOSED — not yet adopted; draft lists the US boundary as '[to be determined]' "
                 "(options: eGRID, DOE 45V needs-study regions, wholesale market/balancing authority)",
)

RFNBO_STYLE = DeliverabilityRule(
    name="Same bidding zone (RFNBO-style reference)",
    mode="same_bidding_zone",
    source_id="EU_RFNBO_2023_1184",
    status_label="REFERENCE ONLY — RFNBO rule, not a Scope 2 rule",
)


# ── Storage dispatch ────────────────────────────────────────────────────────

@dataclass
class StorageDispatch:
    charged_mwh: List[float]
    discharged_mwh: List[float]
    soc_mwh: List[float]

    @property
    def total_charged(self) -> float:
        return sum(self.charged_mwh)

    @property
    def total_discharged(self) -> float:
        return sum(self.discharged_mwh)


def dispatch_storage(gen: List[float], load: List[float], storage: StorageSpec) -> StorageDispatch:
    """
    Greedy buyer-load-following dispatch (the assumption stated in StorageSpec):
    charge from contracted generation above load, discharge into load above
    generation.  No grid charging.  One-way efficiency = sqrt(round-trip).
    """
    if storage.grid_charging:
        raise ValueError("Grid charging is not modelled: discharged energy could not be attributed to the project")
    eta = storage.round_trip_efficiency ** 0.5
    soc = 0.0
    ch, dis, socs = [], [], []
    for g, l in zip(gen, load):
        c = d = 0.0
        if g > l:
            c = min(g - l, storage.power_mw, (storage.energy_mwh - soc) / eta)
            soc += c * eta
        elif l > g:
            d = min(l - g, storage.power_mw, soc * eta)
            soc -= d / eta
        ch.append(c)
        dis.append(d)
        socs.append(soc)
    return StorageDispatch(ch, dis, socs)


# ── Matching result ─────────────────────────────────────────────────────────

@dataclass
class HourlyMatchResult:
    status: str
    deliverability_rule: str
    deliverability_rule_status: str
    deliverable: Optional[bool]
    deliverability_note: str
    annual_load_mwh: float
    annual_contracted_mwh: float
    annual_volume_coverage_pct: float
    load_basis: str
    generation_basis: str
    matched_mwh_no_storage: Optional[float] = None
    matched_pct_no_storage: Optional[float] = None
    matched_mwh_with_storage: Optional[float] = None
    matched_pct_with_storage: Optional[float] = None
    storage_discharged_mwh: Optional[float] = None
    storage_losses_mwh: Optional[float] = None
    storage_effect_pct_points: Optional[float] = None
    unmatched_surplus_mwh: Optional[float] = None
    hours_fully_matched: Optional[int] = None
    monthly_matched_pct: Optional[List[float]] = None
    storage_caveats: List[str] = field(default_factory=list)
    reasons_not_quantified: List[str] = field(default_factory=list)
    assessable: List[str] = field(default_factory=list)
    open_conclusions: List[str] = field(default_factory=list)

    def to_dict(self) -> dict:
        return asdict(self)


def _profile_issue(name: str, profile) -> Optional[str]:
    if profile is None:
        return f"{name}: annual data only — no hourly profile supplied"
    if not profile.qualified:
        return f"{name}: hourly profile supplied but not qualified ({profile.basis.value}: {profile.basis_label})"
    return None


def assess_hourly_matching(
    buyer: BuyerProfile,
    bid: Bid,
    rule: DeliverabilityRule = DE_LU_ZONAL,
) -> HourlyMatchResult:
    deliverable, why = rule.check(bid.generation_location, buyer.load_location)
    contracted = bid.contracted_annual_mwh
    res = HourlyMatchResult(
        status=NOT_QUANTIFIED,
        deliverability_rule=rule.name,
        deliverability_rule_status=rule.status_label,
        deliverable=deliverable,
        deliverability_note=why,
        annual_load_mwh=buyer.annual_consumption_mwh,
        annual_contracted_mwh=round(contracted, 1),
        annual_volume_coverage_pct=round(100 * contracted / buyer.annual_consumption_mwh, 1),
        load_basis=buyer.hourly_load.describe() if buyer.hourly_load else "annual total only",
        generation_basis=bid.generation_profile.describe() if bid.generation_profile else "annual total only",
    )
    res.assessable = [
        f"Annual volume coverage: {res.annual_volume_coverage_pct}% of buyer consumption "
        f"(contracted {contracted:,.0f} MWh vs load {buyer.annual_consumption_mwh:,.0f} MWh)",
        f"Deliverability under '{rule.name}': {'yes' if deliverable else 'no'} — {why}",
    ]

    issues = [i for i in (_profile_issue("Buyer load", buyer.hourly_load),
                          _profile_issue("Project generation", bid.generation_profile)) if i]
    if issues:
        res.reasons_not_quantified = issues
        res.open_conclusions = [
            "Share of buyer load matched hour-by-hour",
            "Effect of storage dispatch on temporal matching" if bid.storage else
            "Hours with unmatched load and surplus generation",
            "Proposed-QC4 (hourly) position of this bid for this buyer",
        ]
        return res

    load = buyer.hourly_load.values_mwh
    gen = [v * bid.contracted_share for v in bid.generation_profile.values_mwh]
    total_load = sum(load)

    direct = [min(g, l) for g, l in zip(gen, load)]
    matched0 = sum(direct)
    res.status = QUANTIFIED
    res.matched_mwh_no_storage = round(matched0, 1)
    res.matched_pct_no_storage = round(100 * matched0 / total_load, 1)

    discharged = [0.0] * HOURS_PER_YEAR
    charged = 0.0
    if bid.storage:
        disp = dispatch_storage(gen, load, bid.storage)
        discharged = disp.discharged_mwh
        charged = disp.total_charged
        res.storage_discharged_mwh = round(disp.total_discharged, 1)
        res.storage_losses_mwh = round(disp.total_charged - disp.total_discharged - disp.soc_mwh[-1], 1)
        res.storage_caveats.append(f"Dispatch basis: {bid.storage.dispatch_basis_label}")
        if bid.storage.dispatch_contractually_committed is not True:
            res.storage_caveats.append("Evidence missing: dispatch for the buyer's load is not contractually committed")
        if bid.storage.attribute_tracking_for_discharge is not True:
            res.storage_caveats.append(
                "Evidence missing: certificates for discharged energy are not shown to be re-timed to the "
                "discharge hour (HKN are issued on production); with-storage figure depends on this")

    matched = [d + s for d, s in zip(direct, discharged)]
    total_matched = sum(matched)
    if bid.storage:
        res.matched_mwh_with_storage = round(total_matched, 1)
        res.matched_pct_with_storage = round(100 * total_matched / total_load, 1)
        res.storage_effect_pct_points = round(res.matched_pct_with_storage - res.matched_pct_no_storage, 1)
    res.unmatched_surplus_mwh = round(sum(max(g - l, 0.0) for g, l in zip(gen, load)) - charged, 1)
    res.hours_fully_matched = sum(1 for m, l in zip(matched, load) if l > 0 and m >= l - 1e-9)

    months = [t.month for t in berlin_local_hours()]
    monthly = []
    for m in range(1, 13):
        lm = sum(l for l, mo in zip(load, months) if mo == m)
        mm = sum(x for x, mo in zip(matched, months) if mo == m)
        monthly.append(round(100 * mm / lm, 1) if lm else 0.0)
    res.monthly_matched_pct = monthly

    if not deliverable:
        res.open_conclusions.append(
            f"Matched volumes would not count under '{rule.name}' — generation is outside the deliverable boundary")
    return res


def no_buyer_match(bid: Bid, rule: DeliverabilityRule) -> HourlyMatchResult:
    """Result when no buyer is defined: deliverability and hourly matching stay open."""
    res = HourlyMatchResult(
        status=NOT_QUANTIFIED,
        deliverability_rule=rule.name,
        deliverability_rule_status=rule.status_label,
        deliverable=None,
        deliverability_note="Buyer load location not supplied",
        annual_load_mwh=0.0,
        annual_contracted_mwh=round(bid.contracted_annual_mwh, 1),
        annual_volume_coverage_pct=0.0,
        load_basis="no buyer defined",
        generation_basis=bid.generation_profile.describe() if bid.generation_profile else "annual total only",
    )
    res.reasons_not_quantified = ["Buyer not defined: no load location, consumption or hourly load"]
    res.assessable = [f"Contracted generation: {bid.contracted_annual_mwh:,.0f} MWh/yr"]
    res.open_conclusions = ["Annual volume coverage", "Deliverability to the buyer's load",
                            "Share of buyer load matched hour-by-hour"]
    return res
