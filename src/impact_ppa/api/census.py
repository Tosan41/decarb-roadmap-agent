"""
Census Bureau API connectors — geocoding and ACS socioeconomic data (Section 3.2).

Geocoder (no key required)
    Endpoint: https://geocoding.geo.census.gov/geocoder/geographies/coordinates
    Converts a lat/lng pair to state/county/tract FIPS codes.
    Results cached 30 days — census geographies change only with the decennial.

ACS 5-Year Estimates (free API key required)
    Endpoint: https://api.census.gov/data/{year}/acs/acs5
    Register: https://api.census.gov/data/key_signup.html
    Rate limit: 500 req/day without key, unlimited with key.
    Results cached 7 days.

Variable reference
------------------
B19013_001E  median household income
B19301_001E  per capita income
B23025_005E  unemployed count (civilian labour force)
B23025_003E  civilian labour force count
B17001_002E  population count below poverty level
B01003_001E  total population
B25001_001E  total housing units
B25003_003E  renter-occupied housing units
B08141_002E  workers 16+ with no vehicle available
NAME         tract/county/state label string
"""

import time
import requests

from src.impact_ppa.models import CensusData
from src.impact_ppa.api import cache as _cache

CENSUS_BASE   = "https://api.census.gov/data"
GEOCODER_BASE = "https://geocoding.geo.census.gov/geocoder/geographies/coordinates"
ACS_YEAR      = "2023"

_MAX_RETRIES     = 3
_BACKOFF_BASE    = 1.5   # seconds between retry attempts
_INTER_CALL_DELAY = 1.0  # courtesy delay between successive requests

_ACS_VARIABLES = [
    "B19013_001E",  # median household income
    "B19301_001E",  # per capita income
    "B23025_005E",  # unemployed
    "B23025_003E",  # labour force
    "B17001_002E",  # poverty count
    "B01003_001E",  # total population
    "B25001_001E",  # housing units
    "B25003_003E",  # renter-occupied
    "B08141_002E",  # no vehicle
    "NAME",
]


# ---------------------------------------------------------------------------
# Shared HTTP helper
# ---------------------------------------------------------------------------

def _http_get(url: str, params: dict) -> object:
    """GET with exponential backoff on 5xx / network errors."""
    last_exc: Exception = RuntimeError("no attempts made")
    for attempt in range(_MAX_RETRIES):
        try:
            resp = requests.get(url, params=params, timeout=30)
            resp.raise_for_status()
            return resp.json()
        except requests.exceptions.HTTPError as exc:
            last_exc = exc
            if exc.response.status_code < 500 or attempt == _MAX_RETRIES - 1:
                raise
        except requests.exceptions.RequestException as exc:
            last_exc = exc
            if attempt == _MAX_RETRIES - 1:
                raise
        time.sleep(_BACKOFF_BASE ** attempt)
    raise last_exc  # pragma: no cover


# ---------------------------------------------------------------------------
# Geocoder
# ---------------------------------------------------------------------------

def geocode_to_fips(lat: float, lng: float) -> dict:
    """
    Convert a lat/lng coordinate pair to Census FIPS codes.

    Results are cached to data/cache/ for 30 days — FIPS boundaries change
    only with the decennial census so daily re-fetching is wasteful.

    Parameters
    ----------
    lat, lng : float
        WGS-84 decimal degrees.

    Returns
    -------
    dict with keys: state_fips, county_fips, tract, geoid

    Raises
    ------
    ValueError
        If the coordinates fall outside US census coverage or the API
        response has an unexpected structure.
    requests.HTTPError
        On a non-recoverable API error.
    """
    cache_key = f"{lat:.6f},{lng:.6f}"
    cached = _cache.get("geocoder", cache_key, ttl=_cache.TTL_GEOCODER)
    if cached is not None:
        return cached

    params = {
        "x": lng,
        "y": lat,
        "benchmark": "Public_AR_Current",
        "vintage": "Current_Current",
        "format": "json",
    }

    time.sleep(_INTER_CALL_DELAY)
    raw = _http_get(GEOCODER_BASE, params)

    try:
        tracts = raw["result"]["geographies"]["Census Tracts"]
        if not tracts:
            raise ValueError(f"No census tract found for ({lat}, {lng})")
        geo = tracts[0]
        result = {
            "state_fips":  geo["STATE"],
            "county_fips": geo["COUNTY"],
            "tract":       geo["TRACT"],
            "geoid":       geo["GEOID"],
        }
    except (KeyError, IndexError) as exc:
        raise ValueError(
            f"Census geocoder returned unexpected structure for ({lat}, {lng}): {exc}"
        ) from exc

    _cache.put("geocoder", cache_key, result)
    return result


# ---------------------------------------------------------------------------
# ACS fetch
# ---------------------------------------------------------------------------

def fetch_census(
    state_fips: str,
    county_fips: str,
    tract: str,
    api_key: str,
) -> CensusData:
    """
    Pull ACS 5-year estimates for a census tract.

    Results are cached to data/cache/ for 7 days keyed on the 11-digit GEOID
    (state + county + tract), so pipeline re-runs skip the network.

    Parameters
    ----------
    state_fips : str
        2-digit state FIPS (e.g. ``"48"`` for Texas).
    county_fips : str
        3-digit county FIPS.
    tract : str
        6-digit census tract code.
    api_key : str
        Census Bureau API key.

    Returns
    -------
    CensusData

    Raises
    ------
    ValueError
        If the API returns no data row for the requested tract.
    requests.HTTPError
        On a non-recoverable API error.
    """
    geoid = f"{state_fips}{county_fips}{tract}"
    cached = _cache.get("acs", geoid, ttl=_cache.TTL_ACS)
    if cached is not None:
        return _parse_acs_rows(cached, geoid)

    url = f"{CENSUS_BASE}/{ACS_YEAR}/acs/acs5"
    params = {
        "get":  ",".join(_ACS_VARIABLES),
        "for":  f"tract:{tract}",
        "in":   f"state:{state_fips}+county:{county_fips}",
        "key":  api_key,
    }

    time.sleep(_INTER_CALL_DELAY)
    rows = _http_get(url, params)

    if not isinstance(rows, list) or len(rows) < 2:
        raise ValueError(
            f"No ACS data returned for tract {tract} "
            f"(state={state_fips}, county={county_fips}). "
            "Check that the FIPS codes are valid for the requested ACS year."
        )

    _cache.put("acs", geoid, rows)
    return _parse_acs_rows(rows, geoid)


def _parse_acs_rows(rows: list, geoid: str) -> CensusData:
    """Convert the ACS API [headers, values] pair into a CensusData object."""
    raw = dict(zip(rows[0], rows[1]))

    def _f(key: str) -> float:
        """Return float value or 0.0 for missing / suppressed cells."""
        try:
            v = float(raw[key])
            return v if v >= 0 else 0.0   # Census uses -666666666 for N/A
        except (KeyError, TypeError, ValueError):
            return 0.0

    def _i(key: str) -> int:
        return int(_f(key))

    population    = _i("B01003_001E")
    labour_force  = _i("B23025_003E")
    unemployed    = _i("B23025_005E")
    poverty_count = _i("B17001_002E")
    housing_units = _i("B25001_001E")
    renter_occ    = _i("B25003_003E")
    no_vehicle    = _i("B08141_002E")

    return CensusData(
        median_household_income = _f("B19013_001E"),
        per_capita_income       = _f("B19301_001E"),
        unemployment_rate = round(
            (unemployed / labour_force * 100) if labour_force > 0 else 0.0, 2
        ),
        poverty_rate = round(
            (poverty_count / population * 100) if population > 0 else 0.0, 2
        ),
        population          = population,
        total_housing_units = housing_units,
        pct_renter_occupied = round(
            (renter_occ / housing_units * 100) if housing_units > 0 else 0.0, 2
        ),
        pct_no_vehicle = round(
            (no_vehicle / housing_units * 100) if housing_units > 0 else 0.0, 2
        ),
        pct_no_health_insurance = 0.0,   # needs additional subtable; reserved
        county_name = raw.get("NAME", ""),
        tract_id    = geoid,
    )
