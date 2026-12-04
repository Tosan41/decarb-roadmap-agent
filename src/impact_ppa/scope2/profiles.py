"""
Hourly profile builders.

* SMARD DE-LU 2025 shapes (onshore wind, PV, Netzlast) scaled to an annual volume.
  These are FLEET_PROXY profiles: the fleet-aggregate shape, not a site-specific
  yield model.  They are labelled as such in every output that uses them.
* Synthetic buyer load shapes (office, flat 24/7), labelled SYNTHETIC.

All profiles are 8,760 UTC hours of calendar year 2025.
"""

import csv
import os
from datetime import datetime, timedelta, timezone
from functools import lru_cache
from typing import Dict, List

from src.impact_ppa.scope2.models import HOURS_PER_YEAR, HourlyProfile, ProfileBasis

_DATA_FILE = os.path.join(os.path.dirname(__file__), "data", "smard_de_lu_2025_hourly.csv")
_YEAR = 2025
_SERIES = ("wind_onshore_mwh", "solar_mwh", "load_mwh")


@lru_cache(maxsize=1)
def load_smard_2025() -> Dict[str, List[float]]:
    """Return the three SMARD DE-LU 2025 hourly series (MWh per hour)."""
    out = {k: [] for k in _SERIES}
    with open(_DATA_FILE, encoding="utf-8") as fh:
        rows = (line for line in fh if not line.startswith("#"))
        for row in csv.DictReader(rows):
            for k in _SERIES:
                out[k].append(float(row[k]))
    for k, v in out.items():
        if len(v) != HOURS_PER_YEAR:
            raise ValueError(f"SMARD series {k} has {len(v)} hours, expected {HOURS_PER_YEAR}")
    return out


def scale_to_annual(shape: List[float], annual_mwh: float) -> List[float]:
    total = sum(shape)
    if total <= 0:
        raise ValueError("shape has zero total")
    return [v * annual_mwh / total for v in shape]


def smard_proxy_profile(series: str, annual_mwh: float, label: str, qualified: bool) -> HourlyProfile:
    """DE-LU fleet shape from SMARD scaled to a project's annual volume."""
    shape = load_smard_2025()[series]
    return HourlyProfile(
        values_mwh=scale_to_annual(shape, annual_mwh),
        basis=ProfileBasis.FLEET_PROXY,
        basis_label=label,
        year=_YEAR,
        source_ids=("SMARD_2025",),
        qualified=qualified,
    )


# ── Local time for German synthetic shapes ──────────────────────────────────

def _last_sunday(year: int, month: int) -> datetime:
    d = datetime(year, month + 1, 1, tzinfo=timezone.utc) - timedelta(days=1) if month < 12 \
        else datetime(year, 12, 31, tzinfo=timezone.utc)
    while d.weekday() != 6:
        d -= timedelta(days=1)
    return d


def berlin_local_hours(year: int = _YEAR) -> List[datetime]:
    """Naive local datetimes (CET/CEST) for each UTC hour of `year` (EU DST rule: 01:00 UTC switch)."""
    dst_start = _last_sunday(year, 3).replace(hour=1)
    dst_end = _last_sunday(year, 10).replace(hour=1)
    start = datetime(year, 1, 1, tzinfo=timezone.utc)
    out = []
    for h in range(HOURS_PER_YEAR):
        t = start + timedelta(hours=h)
        offset = 2 if dst_start <= t < dst_end else 1
        out.append((t + timedelta(hours=offset)).replace(tzinfo=None))
    return out


def office_load_profile(annual_mwh: float, qualified: bool = True) -> HourlyProfile:
    """Synthetic office/campus load: weekday 07-19 local at full level, base load otherwise."""
    shape = []
    for t in berlin_local_hours():
        working = t.weekday() < 5 and 7 <= t.hour < 19
        shape.append(1.0 if working else 0.3)
    return HourlyProfile(
        values_mwh=scale_to_annual(shape, annual_mwh),
        basis=ProfileBasis.SYNTHETIC,
        basis_label="SYNTHETIC office shape: Mon-Fri 07-19 CET/CEST = 1.0, other hours = 0.3; "
                    "replace with metered interval data",
        year=_YEAR,
        qualified=qualified,
    )


def flat_load_profile(annual_mwh: float, qualified: bool = True) -> HourlyProfile:
    """Synthetic flat 24/7 load (e.g. data centre)."""
    return HourlyProfile(
        values_mwh=[annual_mwh / HOURS_PER_YEAR] * HOURS_PER_YEAR,
        basis=ProfileBasis.SYNTHETIC,
        basis_label="SYNTHETIC flat 24/7 shape (annual / 8,760); replace with metered interval data",
        year=_YEAR,
        qualified=qualified,
    )
