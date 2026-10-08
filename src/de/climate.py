"""
PLZ → DIN V 18599 climate zone lookup.

The spec calls for the full ~8,200-PLZ table (DIN V 18599 Beiblatt 1 / BBSR).
That table is not bundled. If data/de/plz_din_zone.csv exists (columns
`plz,zone`) it is used for exact 5-digit matches; otherwise the lookup falls
back to an approximate mapping by 2-digit postal region (Leitregion), which
is right for most of each region but can miss mountain/valley sub-areas.
Callers should let the user override the zone.
"""

from __future__ import annotations

import csv
from functools import lru_cache
from pathlib import Path

from src.de.constants import DIN_ZONES

_PLZ_TABLE = Path(__file__).parent.parent.parent / "data" / "de" / "plz_din_zone.csv"

# Leitregion (first two PLZ digits) → DIN/TRY zone. Approximate.
_LEITREGION_ZONE: dict[str, int] = {
    "01": 9,  "02": 9,  "03": 4,  "04": 9,  "06": 9,  "07": 9,  "08": 10, "09": 9,
    "10": 4,  "12": 4,  "13": 4,  "14": 4,  "15": 4,  "16": 4,  "17": 4,  "18": 2,
    "19": 3,  "20": 3,  "21": 3,  "22": 3,  "23": 2,  "24": 2,  "25": 1,  "26": 1,
    "27": 1,  "28": 3,  "29": 3,  "30": 3,  "31": 3,  "32": 5,  "33": 5,  "34": 7,
    "35": 7,  "36": 7,  "37": 7,  "38": 3,  "39": 4,  "40": 5,  "41": 5,  "42": 5,
    "44": 5,  "45": 5,  "46": 5,  "47": 5,  "48": 5,  "49": 5,  "50": 5,  "51": 5,
    "52": 5,  "53": 5,  "54": 6,  "55": 12, "56": 6,  "57": 6,  "58": 6,  "59": 5,
    "60": 12, "61": 12, "63": 12, "64": 12, "65": 12, "66": 6,  "67": 12, "68": 12,
    "69": 12, "70": 13, "71": 13, "72": 13, "73": 13, "74": 13, "75": 13, "76": 12,
    "77": 12, "78": 14, "79": 12, "80": 13, "81": 13, "82": 13, "83": 13, "84": 13,
    "85": 13, "86": 13, "87": 15, "88": 13, "89": 13, "90": 13, "91": 13, "92": 10,
    "93": 13, "94": 13, "95": 10, "96": 10, "97": 13, "98": 10, "99": 9,
}


@lru_cache(maxsize=1)
def _exact_table() -> dict[str, int]:
    if not _PLZ_TABLE.exists():
        return {}
    with open(_PLZ_TABLE, newline="") as f:
        return {row["plz"].zfill(5): int(row["zone"]) for row in csv.DictReader(f)}


def plz_to_din_zone(plz: str) -> tuple[int, bool]:
    """Return (zone, exact). exact=False means the Leitregion approximation was used.

    Raises ValueError for malformed or unknown PLZ.
    """
    plz = (plz or "").strip()
    if len(plz) != 5 or not plz.isdigit():
        raise ValueError(f"PLZ must be 5 digits, got {plz!r}")
    exact = _exact_table().get(plz)
    if exact is not None:
        return exact, True
    zone = _LEITREGION_ZONE.get(plz[:2])
    if zone is None:
        raise ValueError(f"Unknown postal region {plz[:2]!r}")
    return zone, False


def zone_hdd(zone: int) -> int:
    return DIN_ZONES[zone]["hdd"]


def zone_label(zone: int) -> str:
    z = DIN_ZONES[zone]
    return f"Zone {zone} — {z['city']} ({z['character']})"
