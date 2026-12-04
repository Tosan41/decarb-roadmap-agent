"""
EIA Open Data API connector — retail electricity prices (Section 3.5).

Endpoint : https://api.eia.gov/v2/electricity/retail-sales/data/
Auth     : free API key — https://www.eia.gov/opendata/register.php
Cache    : 1 day (prices change quarterly in practice; daily is safe)

Fallback behaviour
------------------
If the API call fails for any reason (bad key, network, quota) the connector
returns the most-recent published state-level annual average from EIA's
2023 Electric Power Monthly, so the pipeline never hard-stops on a missing
electricity rate.
"""

import time
import requests

from src.impact_ppa.api import cache as _cache

EIA_BASE = "https://api.eia.gov/v2"

_MAX_RETRIES  = 3
_BACKOFF_BASE = 1.5

# EIA uses 2-letter postal codes as state identifiers
STATE_NAME_TO_ABBR: dict[str, str] = {
    "Alabama": "AL", "Alaska": "AK", "Arizona": "AZ", "Arkansas": "AR",
    "California": "CA", "Colorado": "CO", "Connecticut": "CT", "Delaware": "DE",
    "Florida": "FL", "Georgia": "GA", "Hawaii": "HI", "Idaho": "ID",
    "Illinois": "IL", "Indiana": "IN", "Iowa": "IA", "Kansas": "KS",
    "Kentucky": "KY", "Louisiana": "LA", "Maine": "ME", "Maryland": "MD",
    "Massachusetts": "MA", "Michigan": "MI", "Minnesota": "MN", "Mississippi": "MS",
    "Missouri": "MO", "Montana": "MT", "Nebraska": "NE", "Nevada": "NV",
    "New Hampshire": "NH", "New Jersey": "NJ", "New Mexico": "NM", "New York": "NY",
    "North Carolina": "NC", "North Dakota": "ND", "Ohio": "OH", "Oklahoma": "OK",
    "Oregon": "OR", "Pennsylvania": "PA", "Rhode Island": "RI",
    "South Carolina": "SC", "South Dakota": "SD", "Tennessee": "TN", "Texas": "TX",
    "Utah": "UT", "Vermont": "VT", "Virginia": "VA", "Washington": "WA",
    "West Virginia": "WV", "Wisconsin": "WI", "Wyoming": "WY",
}

# EIA Electric Power Monthly 2023 annual averages (cents / kWh, all-sectors)
FALLBACK_RATES: dict[str, float] = {
    "AL": 13.2, "AK": 22.1, "AZ": 12.8, "AR": 10.8, "CA": 25.9, "CO": 13.2,
    "CT": 23.6, "DE": 13.4, "FL": 13.2, "GA": 12.3, "HI": 38.8, "ID": 10.5,
    "IL": 13.8, "IN": 12.5, "IA": 11.2, "KS": 11.8, "KY": 11.0, "LA": 10.5,
    "ME": 19.2, "MD": 14.5, "MA": 24.1, "MI": 16.9, "MN": 13.8, "MS": 11.6,
    "MO": 11.5, "MT": 11.8, "NE": 10.6, "NV": 12.9, "NH": 21.8, "NJ": 17.2,
    "NM": 12.3, "NY": 21.5, "NC": 11.9, "ND": 10.5, "OH": 13.5, "OK": 10.1,
    "OR": 11.9, "PA": 15.2, "RI": 24.8, "SC": 12.5, "SD": 11.2, "TN": 11.3,
    "TX": 12.5, "UT": 10.8, "VT": 19.5, "VA": 12.5, "WA": 10.2, "WV": 10.5,
    "WI": 15.3, "WY": 10.2,
}


def fetch_eia_rates(state: str, api_key: str) -> dict:
    """
    Fetch the most-recent annual average retail electricity rate for *state*.

    Results are cached 1 day.  On any API failure the function returns the
    hardcoded 2023 state average and marks ``source`` as ``"fallback"`` so
    callers can log or flag the degraded result.

    Parameters
    ----------
    state : str
        Full state name (e.g. ``"Texas"``).
    api_key : str
        EIA Open Data API key.

    Returns
    -------
    dict
        ``avg_retail_rate_cents_kwh`` : float
        ``period`` : str   (e.g. ``"2023"``)
        ``source``  : ``"api"`` | ``"fallback"``
    """
    abbr = STATE_NAME_TO_ABBR.get(state, "TX")
    cache_key = f"eia_retail_{abbr}"

    cached = _cache.get("eia", cache_key, ttl=_cache.TTL_EIA)
    if cached is not None:
        return cached

    url = f"{EIA_BASE}/electricity/retail-sales/data/"
    params = {
        "api_key":              api_key,
        "frequency":            "annual",
        "data[0]":              "price",
        "facets[stateid][]":    abbr,
        "facets[sectorid][]":   "ALL",
        "sort[0][column]":      "period",
        "sort[0][direction]":   "desc",
        "length":               1,
    }

    last_exc = None
    for attempt in range(_MAX_RETRIES):
        try:
            resp = requests.get(url, params=params, timeout=30)
            resp.raise_for_status()
            data   = resp.json()
            record = data["response"]["data"][0]
            result = {
                "avg_retail_rate_cents_kwh": float(record["price"]),
                "period": record["period"],
                "source": "api",
            }
            _cache.put("eia", cache_key, result)
            return result
        except Exception as exc:
            last_exc = exc
            if attempt < _MAX_RETRIES - 1:
                time.sleep(_BACKOFF_BASE ** attempt)

    # All retries exhausted — fall back to hardcoded averages
    result = {
        "avg_retail_rate_cents_kwh": FALLBACK_RATES.get(abbr, 13.0),
        "period": "2023",
        "source": "fallback",
    }
    return result
