"""
Country model — site-level country, location, currency and assessment coverage.

Country is a property of each site. A portfolio may set ``default_country``, which
applies only to sites that have no country of their own. The country decides:

- the workflow (analysis engine): ``us`` (US engine), ``de`` (European engine,
  fully localised for Germany) or ``eu_screening`` (European engine, engineering
  screening with site-supplied tariffs, emission factors and installed costs);
- the default currency (a site may override it — currency is a separate field);
- what each assessment covers (COVERAGE below).

Country, municipality, currency and interface language are independent: nothing
here derives one from another except the *default* currency and electricity
market, which the user can override per site.

Location fields are defined for a later Impact PPA handoff, which needs to tell
apart three locations:
  buyer_load_location        — where the consuming site is (this model's sites);
  generation_project_location — where a PPA's generator is (not part of this
                                 phase; exported as null with a note);
  electricity_market          — the market/bidding zone the buyer load sits in.
"""

from __future__ import annotations

from dataclasses import asdict, dataclass, field
from datetime import date
from typing import Optional

# ---------------------------------------------------------------------------
# Assessments and coverage levels
# ---------------------------------------------------------------------------

ASSESSMENTS = ("engineering", "benchmarks", "tariffs_factors", "funding", "regulatory")
ASSESSMENT_LABELS = {
    "engineering": "Engineering",
    "benchmarks": "Benchmarks",
    "tariffs_factors": "Tariffs & factors",
    "funding": "Funding",
    "regulatory": "Regulatory checks",
}

FULL = "localised"            # national data, rules and sources built in
SCREENING = "screening"        # engineering models run; local data must be supplied
SITE_SUPPLIED = "site-supplied"
MISSING = "missing input"
NOT_ASSESSED = "not assessed"

FUNDING_NOT_ASSESSED = "Funding not assessed"
REGULATORY_NOT_ASSESSED = "Local regulatory checks not assessed"
BENCHMARKS_NOT_ASSESSED = "Benchmarks not assessed"


@dataclass(frozen=True)
class Coverage:
    level: str           # FULL | SCREENING | SITE_SUPPLIED | MISSING | NOT_ASSESSED
    text: str            # what the user sees
    sources: tuple = ()  # where the built-in data/rules come from


# ---------------------------------------------------------------------------
# Countries
# ---------------------------------------------------------------------------

@dataclass(frozen=True)
class CountryProfile:
    code: str                      # ISO 3166-1 alpha-2
    name: str
    currency: str                  # ISO 4217 default; a site may override
    workflow: str                  # "us" | "de" | "eu_screening"
    electricity_market: Optional[str] = None   # default only for single-zone markets
    market_note: str = ""

    @property
    def is_european(self) -> bool:
        return self.workflow in ("de", "eu_screening")

    @property
    def fully_localised(self) -> bool:
        return self.workflow in ("us", "de")


_ENTSOE = "ENTSO-E bidding zone (single-zone country)"
_MULTI = "Several bidding zones — enter the site's zone"

# Europe: Germany is localised; the others run engineering screening. Euro area
# membership as of 1 Jan 2026 (incl. Bulgaria). Bidding zones are defaults only for
# single-zone countries; IT, SE, NO and DK have several zones and need site input.
_EU = [
    ("AT", "Austria", "EUR", "AT"), ("BE", "Belgium", "EUR", "BE"),
    ("BG", "Bulgaria", "EUR", "BG"), ("HR", "Croatia", "EUR", "HR"),
    ("CY", "Cyprus", "EUR", "CY"), ("CZ", "Czechia", "CZK", "CZ"),
    ("DK", "Denmark", "DKK", None), ("EE", "Estonia", "EUR", "EE"),
    ("FI", "Finland", "EUR", "FI"), ("FR", "France", "EUR", "FR"),
    ("GR", "Greece", "EUR", "GR"), ("HU", "Hungary", "HUF", "HU"),
    ("IE", "Ireland", "EUR", "IE-SEM"), ("IT", "Italy", "EUR", None),
    ("LV", "Latvia", "EUR", "LV"), ("LT", "Lithuania", "EUR", "LT"),
    ("LU", "Luxembourg", "EUR", "DE-LU"), ("MT", "Malta", "EUR", "MT"),
    ("NL", "Netherlands", "EUR", "NL"), ("PL", "Poland", "PLN", "PL"),
    ("PT", "Portugal", "EUR", "PT"), ("RO", "Romania", "RON", "RO"),
    ("SK", "Slovakia", "EUR", "SK"), ("SI", "Slovenia", "EUR", "SI"),
    ("ES", "Spain", "EUR", "ES"), ("SE", "Sweden", "SEK", None),
    ("GB", "United Kingdom", "GBP", "GB"), ("CH", "Switzerland", "CHF", "CH"),
    ("NO", "Norway", "NOK", None),
]

COUNTRIES: dict[str, CountryProfile] = {
    "US": CountryProfile("US", "United States", "USD", "us", None,
                         "ISO/RTO or utility territory — enter if known"),
    "DE": CountryProfile("DE", "Germany", "EUR", "de", "DE-LU", _ENTSOE),
}
for _c, _n, _cur, _mkt in _EU:
    COUNTRIES[_c] = CountryProfile(_c, _n, _cur, "eu_screening", _mkt,
                                   _ENTSOE if _mkt else _MULTI)

EUROPEAN_COUNTRIES = sorted((c for c in COUNTRIES.values() if c.is_european),
                            key=lambda c: (c.code != "DE", c.name))
CURRENCY_SYMBOLS = {"EUR": "€", "USD": "$", "GBP": "£", "CHF": "CHF ", "PLN": "zł ",
                    "CZK": "Kč ", "SEK": "kr ", "DKK": "kr ", "NOK": "kr ", "HUF": "Ft ",
                    "RON": "lei "}


def country(code: Optional[str]) -> CountryProfile:
    c = (code or "").strip().upper()
    if c == "UK":
        c = "GB"
    if c not in COUNTRIES:
        raise ValueError(f"Unknown or unsupported country code {code!r} — use ISO 3166-1 "
                         "alpha-2 (e.g. DE, FR, NL, GB, US)")
    return COUNTRIES[c]


def normalise_country(code: Optional[str]) -> Optional[str]:
    """ISO code for user text ('de', 'Germany', 'UK'); None for blank."""
    if code is None or not str(code).strip():
        return None
    t = str(code).strip()
    for c in COUNTRIES.values():
        if t.lower() in (c.code.lower(), c.name.lower()):
            return c.code
    return country(t).code


def currency_symbol(code: str) -> str:
    return CURRENCY_SYMBOLS.get(code, f"{code} ")


def site_country(site, portfolio=None) -> str:
    """Site country → portfolio default (only when the site has none) → workflow of the
    site model (legacy inputs: BuildingProfile = US, GermanBuilding = DE)."""
    own = normalise_country(getattr(site, "country", None))
    if own:
        return own
    default = normalise_country(getattr(portfolio, "default_country", None)) if portfolio else None
    if default:
        return default
    from src.de.models import GermanBuilding
    return "DE" if isinstance(site, GermanBuilding) else "US"


def site_currency(site, portfolio=None) -> str:
    return (getattr(site, "currency", None) or country(site_country(site, portfolio)).currency).upper()


# ---------------------------------------------------------------------------
# Location (PPA-ready)
# ---------------------------------------------------------------------------

@dataclass
class SiteLocation:
    """Where a buyer's load is. Field names are stable for the Impact PPA handoff."""
    country: str
    region: Optional[str] = None          # state / Bundesland / region
    municipality: Optional[str] = None
    postcode: Optional[str] = None
    electricity_market: Optional[str] = None
    electricity_market_source: str = ""

    def to_dict(self) -> dict:
        return asdict(self)


def site_location(site, portfolio=None) -> SiteLocation:
    code = site_country(site, portfolio)
    prof = country(code)
    from src.de.models import GermanBuilding
    if isinstance(site, GermanBuilding):
        region, muni, post = (site.region or None), (site.municipality or site.city or None), (site.plz or None)
    else:
        region, muni, post = (getattr(site, "state", None), getattr(site, "municipality", None)
                              or getattr(site, "city", None), getattr(site, "zip_code", None))
    market = getattr(site, "electricity_market", None)
    src = "site input"
    if not market and prof.electricity_market:
        market, src = prof.electricity_market, prof.market_note
    elif not market:
        src = f"not determined — {prof.market_note}"
    return SiteLocation(code, region, muni, post, market, src)


def ppa_location_context(site, portfolio=None) -> dict:
    """The three locations a PPA assessment must not conflate."""
    loc = site_location(site, portfolio)
    return {
        "buyer_load_location": loc.to_dict(),
        "electricity_market": {"zone": loc.electricity_market, "source": loc.electricity_market_source},
        "generation_project_location": None,
        "note": ("Generation project location is set in the PPA phase; it may differ from "
                 "the buyer load location and from the buyer's electricity market."),
    }


# ---------------------------------------------------------------------------
# Exchange rates for mixed-currency rollups
# ---------------------------------------------------------------------------

@dataclass(frozen=True)
class FxRate:
    """1 unit of ``currency`` = ``rate`` units of the reporting currency."""
    currency: str
    rate: float
    basis: str            # e.g. "ECB euro reference rate"
    as_of: date

    def label(self, reporting: str) -> str:
        return f"1 {self.currency} = {self.rate:g} {reporting} ({self.basis}, {self.as_of:%d %b %Y})"


class MissingExchangeRate(ValueError):
    pass


def fx_rate(portfolio, currency: str) -> Optional[FxRate]:
    """Rate into the reporting currency; None when no conversion is needed.
    Raises MissingExchangeRate when a rollup would mix currencies without a basis."""
    reporting = portfolio_currency(portfolio)
    if currency == reporting:
        return None
    for fx in getattr(portfolio, "fx_rates", None) or []:
        if fx.currency.upper() == currency:
            if fx.rate <= 0 or not fx.basis or not fx.as_of:
                raise MissingExchangeRate(f"Exchange rate for {currency} needs a positive rate, "
                                          "a basis and a date.")
            return fx
    raise MissingExchangeRate(
        f"Portfolio mixes {currency} and {reporting}: financial rollups need an explicit "
        f"exchange-rate basis for {currency}→{reporting} (rate, basis and date).")


def portfolio_currency(portfolio) -> str:
    if getattr(portfolio, "reporting_currency", None):
        return portfolio.reporting_currency.upper()
    codes = [site_country(b, portfolio) for b in portfolio.buildings]
    return "USD" if all(c == "US" for c in codes) else "EUR"


# ---------------------------------------------------------------------------
# Coverage by country and by assessment
# ---------------------------------------------------------------------------

_DE_SOURCES = {
    "engineering": ("Veridis German Locale Spec v1.0 measure models",),
    "benchmarks": ("GModG Anlage 10 bands (benchmark only)", "DIN V 18599 climate zones"),
    "tariffs_factors": ("UBA emission factors", "Spec §2.5 tariff defaults (overridable)",
                        "BEHG CO₂ price"),
    "funding": ("BEG EM (BAFA/KfW) — estimates, verify eligibility",),
    "regulatory": ("GModG (BGBl. 2026 I Nr. 226)", "WPG", "EPBD Art. 9"),
}
_US_SOURCES = {
    "engineering": ("Veridis US measure database",),
    "benchmarks": ("CBECS 2018", "ENERGY STAR"),
    "tariffs_factors": ("eGRID subregion factors", "site tariffs"),
    "funding": ("Utility rebate estimates; federal solar credit only where eligibility is established",),
    "regulatory": (),
}


def country_coverage(code: str) -> dict[str, Coverage]:
    """What the tool covers for a country, before any site inputs are known."""
    wf = country(code).workflow
    if wf == "de":
        return {
            "engineering": Coverage(FULL, "German measure models, costs and sequencing", _DE_SOURCES["engineering"]),
            "benchmarks": Coverage(FULL, "Modelled benchmark band and GModG reference (benchmark only)", _DE_SOURCES["benchmarks"]),
            "tariffs_factors": Coverage(FULL, "German defaults, overridable per site", _DE_SOURCES["tariffs_factors"]),
            "funding": Coverage(FULL, "BEG/iSFP grant estimates (verify eligibility)", _DE_SOURCES["funding"]),
            "regulatory": Coverage(FULL, "GModG heating law, heat planning (WPG), EPBD MEPS check", _DE_SOURCES["regulatory"]),
        }
    if wf == "us":
        return {
            "engineering": Coverage(FULL, "US measure models and costs", _US_SOURCES["engineering"]),
            "benchmarks": Coverage(FULL, "CBECS / ENERGY STAR", _US_SOURCES["benchmarks"]),
            "tariffs_factors": Coverage(FULL, "eGRID factors; site tariffs", _US_SOURCES["tariffs_factors"]),
            "funding": Coverage(FULL, "Utility rebate estimates; §48E solar credit eligibility test", _US_SOURCES["funding"]),
            "regulatory": Coverage(NOT_ASSESSED, REGULATORY_NOT_ASSESSED),
        }
    return {
        "engineering": Coverage(SCREENING, "Measure physics only; installed costs, PV/solar "
                                           "yields and SCOP are site inputs"),
        "benchmarks": Coverage(NOT_ASSESSED, BENCHMARKS_NOT_ASSESSED),
        "tariffs_factors": Coverage(SITE_SUPPLIED, "Tariffs and emission factors must be supplied "
                                                   "with their sources"),
        "funding": Coverage(NOT_ASSESSED, FUNDING_NOT_ASSESSED),
        "regulatory": Coverage(NOT_ASSESSED, REGULATORY_NOT_ASSESSED),
    }


@dataclass
class SiteCoverage:
    """Coverage for one site after its inputs are known."""
    site: str
    country: str
    workflow: str
    assessments: dict[str, Coverage]
    missing_inputs: list[str] = field(default_factory=list)
    in_rollup: bool = True               # site's baseline and measures are in the totals
    rollup_note: str = ""

    @property
    def complete(self) -> bool:
        return all(c.level in (FULL,) for c in self.assessments.values()) and not self.missing_inputs

    def to_dict(self) -> dict:
        return {"site": self.site, "country": self.country, "workflow": self.workflow,
                "assessments": {k: {"level": v.level, "text": v.text, "sources": list(v.sources)}
                                for k, v in self.assessments.items()},
                "missing_inputs": list(self.missing_inputs), "in_rollup": self.in_rollup,
                "rollup_note": self.rollup_note}


def coverage_matrix(site_coverages: list[SiteCoverage]) -> list[dict]:
    """Rows for app/workbook/memo: one per site, one column per assessment."""
    return [{"Site": s.site, "Country": country(s.country).name, "Workflow": s.workflow,
             **{ASSESSMENT_LABELS[a]: s.assessments[a].level for a in ASSESSMENTS},
             "Missing inputs": "; ".join(s.missing_inputs) or "—",
             "In rollup": "yes" if s.in_rollup else "no"}
            for s in site_coverages]
