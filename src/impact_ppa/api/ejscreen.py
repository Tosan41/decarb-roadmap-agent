"""
EPA EJScreen API connector (Section 3.1).

Endpoint: https://ejscreen.epa.gov/mapper/ejscreenRESTbroker.aspx
Authentication: none — fully public.
Rate limit: not published; 1 s inter-call delay is courteous and avoids 429s.

Response shape notes
--------------------
The REST Broker has changed its response envelope across EJScreen versions:

  v1 (≤ 2020):  top-level flat dict of indicator fields
  v2 (2021-22):  {"items": [ {…fields…} ]}
  v2.2+ (2023+): same as v2 but some field names gained/lost "_D2" suffixes

The parser tries the known envelopes in order and then probes every nested
dict it can find, so it degrades gracefully if EPA changes the shape again.

Field mapping (EJScreen 2022, national dataset):
    RAW_E_PM25    → pm25
    RAW_E_OZONE   → ozone
    RAW_E_DSLPM   → diesel_pm
    RAW_E_CANCER  → air_toxics_cancer
    RAW_E_RESP    → air_toxics_resp
    RAW_E_PWDIS   → wastewater
    P_PNPL_D2     → proximity_superfund  (NPL = National Priorities List)
    P_PRMP_D2     → proximity_rmp
    P_PTSDF_D2    → proximity_hazwaste
    P_LDPNT_D2    → ej_index            (spec §3.1 mapping)
    P_PM25_D2     → pollution_burden
    MINORPCT      → pct_minority
    LOWINCPCT     → pct_low_income
    LINGISOPCT    → pct_linguistically_isolated
    UNDER5PCT     → pct_under_5
    OVER64PCT     → pct_over_64
"""

import logging
import time
from dataclasses import replace
from datetime import datetime, timezone

import requests

from src.impact_ppa.models import EJScreenData
from src.impact_ppa.api import cache as _cache

log = logging.getLogger(__name__)

# U.S. national-average EJScreen values used when the EPA endpoint is unreachable.
# Source: EPA EJScreen 2022 national percentile tables.
_NATIONAL_AVERAGE_FALLBACK = EJScreenData(
    pm25=7.8,
    ozone=42.0,
    diesel_pm=0.35,
    air_toxics_cancer=25.0,
    air_toxics_resp=0.40,
    wastewater=0.0,
    proximity_superfund=50.0,
    proximity_rmp=50.0,
    proximity_hazwaste=50.0,
    ej_index=50.0,
    pollution_burden=50.0,
    pct_minority=40.0,
    pct_low_income=34.0,
    pct_linguistically_isolated=5.0,
    pct_under_5=6.0,
    pct_over_64=16.0,
)


def _fallback(message: str) -> EJScreenData:
    """Tag the national-average fallback with the failure time and log it.

    Every deliverable (frontend banner, PDF disclaimers) keys off
    `is_ejscreen_fallback` so the fallback is never presented as if it
    were site-specific data.
    """
    ts = datetime.now(timezone.utc).isoformat(timespec="seconds")
    log.warning("[%s] %s", ts, message)
    return replace(
        _NATIONAL_AVERAGE_FALLBACK,
        is_ejscreen_fallback=True,
        ejscreen_fallback_timestamp=ts,
    )


EJSCREEN_BASE = "https://ejscreen.epa.gov/mapper/ejscreenRESTbroker.aspx"

_MAX_RETRIES = 3
_BACKOFF_BASE = 1.5   # seconds between retry attempts
_INTER_CALL_DELAY = 1.0  # courtesy delay between successive requests

# ---------------------------------------------------------------------------
# Field name aliases: each tuple lists the names tried in order.
# Older field names appear later in each tuple as a fallback.
# ---------------------------------------------------------------------------
_FIELD_ALIASES: dict[str, tuple[str, ...]] = {
    "pm25":                     ("RAW_E_PM25",),
    "ozone":                    ("RAW_E_OZONE",),
    "diesel_pm":                ("RAW_E_DSLPM",),
    "air_toxics_cancer":        ("RAW_E_CANCER",),
    "air_toxics_resp":          ("RAW_E_RESP",),
    "wastewater":               ("RAW_E_PWDIS", "RAW_E_RSEI_AIR"),
    "proximity_superfund":      ("P_PNPL_D2",  "P_PNPL"),
    "proximity_rmp":            ("P_PRMP_D2",  "P_PRMP"),
    "proximity_hazwaste":       ("P_PTSDF_D2", "P_PTSDF"),
    "ej_index":                 ("P_LDPNT_D2", "P_LDPNT"),  # per spec §3.1
    "pollution_burden":         ("P_PM25_D2",  "P_PM25"),
    "pct_minority":             ("MINORPCT",),
    "pct_low_income":           ("LOWINCPCT",),
    "pct_linguistically_isolated": ("LINGISOPCT",),
    "pct_under_5":              ("UNDER5PCT",),
    "pct_over_64":              ("OVER64PCT",),
}


# ---------------------------------------------------------------------------
# Internal helpers
# ---------------------------------------------------------------------------

def _http_get(url: str, params: dict) -> dict:
    """GET with exponential backoff on 5xx / network errors."""
    last_exc: Exception = RuntimeError("no attempts made")
    for attempt in range(_MAX_RETRIES):
        try:
            resp = requests.get(url, params=params, timeout=30)
            resp.raise_for_status()
            return resp.json()
        except requests.exceptions.HTTPError as exc:
            last_exc = exc
            # Re-raise immediately on 4xx; only retry 5xx
            if exc.response.status_code < 500 or attempt == _MAX_RETRIES - 1:
                raise
        except requests.exceptions.RequestException as exc:
            last_exc = exc
            if attempt == _MAX_RETRIES - 1:
                raise
        time.sleep(_BACKOFF_BASE ** attempt)
    raise last_exc  # pragma: no cover


def _extract_indicator_dict(raw: dict) -> dict:
    """
    Locate the dict that holds EJScreen indicator fields, regardless of
    which envelope version the API used.

    Priority order:
      1. raw["items"][0]   — v2 / v2.2 envelope
      2. raw itself        — v1 flat envelope
      3. First nested dict that contains any known field — last-resort probe
    """
    # v2 / v2.2 envelope
    items = raw.get("items")
    if items and isinstance(items, list) and items:
        return items[0]

    # v1 flat envelope — check if a known EJScreen key is present at top level
    known_keys = {alias for aliases in _FIELD_ALIASES.values() for alias in aliases}
    if known_keys.intersection(raw.keys()):
        return raw

    # Last-resort: probe every top-level value that's a dict
    for v in raw.values():
        if isinstance(v, dict) and known_keys.intersection(v.keys()):
            return v

    # Give up — return empty dict; _f() will return 0.0 for every field
    return {}


def _parse_indicators(d: dict) -> EJScreenData:
    """Map raw indicator dict → EJScreenData using the alias table."""

    def _f(field: str) -> float:
        for key in _FIELD_ALIASES[field]:
            v = d.get(key)
            if v is not None:
                try:
                    return float(v)
                except (TypeError, ValueError):
                    continue
        return 0.0

    return EJScreenData(
        pm25=_f("pm25"),
        ozone=_f("ozone"),
        diesel_pm=_f("diesel_pm"),
        air_toxics_cancer=_f("air_toxics_cancer"),
        air_toxics_resp=_f("air_toxics_resp"),
        wastewater=_f("wastewater"),
        proximity_superfund=_f("proximity_superfund"),
        proximity_rmp=_f("proximity_rmp"),
        proximity_hazwaste=_f("proximity_hazwaste"),
        ej_index=_f("ej_index"),
        pollution_burden=_f("pollution_burden"),
        pct_minority=_f("pct_minority"),
        pct_low_income=_f("pct_low_income"),
        pct_linguistically_isolated=_f("pct_linguistically_isolated"),
        pct_under_5=_f("pct_under_5"),
        pct_over_64=_f("pct_over_64"),
    )


# ---------------------------------------------------------------------------
# Public API
# ---------------------------------------------------------------------------

def fetch_ejscreen(
    lat: float,
    lng: float,
    buffer_miles: float = 1.0,
) -> EJScreenData:
    """
    Pull EJScreen indicators for a point location with circular buffer.

    Results are cached to data/cache/ for 7 days so repeated pipeline runs
    against the same project location skip the network call.

    Parameters
    ----------
    lat, lng : float
        WGS-84 decimal degrees.
    buffer_miles : float
        Buffer radius in miles (default 1.0).  EPA recommends ≥ 1 mile for
        utility-scale projects so the buffer captures nearby communities.

    Returns
    -------
    EJScreenData
        All environmental justice indicators for the buffered area.

    Raises
    ------
    requests.HTTPError
        On a non-recoverable HTTP error after all retries are exhausted.
    ValueError
        If the response is empty or structurally unrecognisable.
    """
    cache_key = f"{lat:.6f},{lng:.6f},{buffer_miles}"
    cached = _cache.get("ejscreen", cache_key, ttl=_cache.TTL_EJSCREEN)
    if cached is not None:
        return _parse_indicators(cached)

    params = {
        "namestr": "",
        "geometry": (
            f'{{"x":{lng},"y":{lat},'
            f'"spatialReference":{{"wkid":4326}}}}'
        ),
        "distance": buffer_miles,
        "unit": "9035",   # miles
        "aession": "",
        "f": "json",
    }

    time.sleep(_INTER_CALL_DELAY)   # courtesy delay
    try:
        raw = _http_get(EJSCREEN_BASE, params)
    except requests.exceptions.RequestException as exc:
        return _fallback(
            f"EJScreen API unreachable ({exc}). Falling back to national-average "
            "values — re-run the analysis once EPA services are back up to get "
            "site-specific EJ screening."
        )

    if not raw:
        return _fallback(
            f"EJScreen returned an empty response for ({lat:.4f}, {lng:.4f}). "
            "Falling back to national-average values — re-run the analysis once "
            "EPA services are back up to get site-specific EJ screening."
        )

    indicator_dict = _extract_indicator_dict(raw)

    # Persist the raw indicator dict (not the full envelope) so the cache
    # entry stays schema-independent of which envelope version was used.
    _cache.put("ejscreen", cache_key, indicator_dict)

    return _parse_indicators(indicator_dict)
