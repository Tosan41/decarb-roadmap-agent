"""
Wärmeplan check (spec §2.1 Wärmeplanungsgesetz, §5.4).

Given a PLZ, find the municipality, its statutory heat-plan deadline, whether
the GEG §71 65%-renewable rule already applies there, and — when the
bundled data holds a verified designation — the heating pathway.

Deadlines (WPG §4): municipalities >100,000 inhabitants by 2026-06-30, all
others by 2028-06-30. For existing buildings GEG §71(8) makes the 65% rule
binding the day after that deadline, or one month after the municipality
formally designates an area, whichever is earlier.
"""

from __future__ import annotations

import json
from dataclasses import dataclass, field
from datetime import date, timedelta
from functools import lru_cache
from pathlib import Path
from typing import Optional

from src.de.models import WaermeplanPathway

_DATA = Path(__file__).parent.parent.parent / "data" / "de" / "waermeplan.json"

_PATHWAY_KEYS = {
    "heat_pump":        WaermeplanPathway.HEAT_PUMP,
    "district_heating": WaermeplanPathway.DISTRICT_HEATING,
    "hydrogen":         WaermeplanPathway.HYDROGEN,
}


@dataclass
class WaermeplanResult:
    plz: str
    municipality: Optional[str]
    state: Optional[str]
    population_class: Optional[str]      # "over_100k" | "up_to_100k" | None (unknown)
    deadline: Optional[date]
    geg71_effective: Optional[date]
    geg71_in_effect: Optional[bool]
    plan_status: str                     # "published" | "unverified" | "unknown"
    plan_url: Optional[str]
    designated_pathway: Optional[WaermeplanPathway]
    messages: list[str] = field(default_factory=list)


@lru_cache(maxsize=1)
def _load() -> dict:
    with open(_DATA) as f:
        return json.load(f)


def _find_municipality(plz: str) -> Optional[dict]:
    for m in _load()["municipalities"]:
        for lo, hi in m["plz_ranges"]:
            if lo <= plz <= hi:
                return m
    return None


def check_waermeplan(
    plz: str,
    population_class: Optional[str] = None,
    as_of: Optional[date] = None,
) -> WaermeplanResult:
    """Run the Wärmeplan check for a PLZ.

    population_class overrides/supplies the municipality size when the PLZ is
    not in the bundled table ("over_100k" or "up_to_100k").
    """
    as_of = as_of or date.today()
    plz = (plz or "").strip()
    data = _load()
    muni = _find_municipality(plz) if len(plz) == 5 and plz.isdigit() else None

    pop = population_class or (muni or {}).get("population_class")
    deadline = date.fromisoformat(data["deadlines"][pop]) if pop in data["deadlines"] else None
    effective = deadline + timedelta(days=1) if deadline else None
    in_effect = (as_of >= effective) if effective else None

    status = (muni or {}).get("plan_status", "unknown")
    designated = None
    if muni and status == "published":
        for d in muni.get("designations", []):
            if any(lo <= plz <= hi for lo, hi in d.get("plz_ranges", [])):
                designated = _PATHWAY_KEYS.get(d.get("pathway"))
                break

    msgs: list[str] = []
    name = muni["name"] if muni else None
    if muni:
        msgs.append(f"PLZ {plz} matched {name} ({muni['state']}). Confirm the municipality — PLZ ranges are approximate.")
    else:
        msgs.append(f"PLZ {plz} is not in the bundled municipality table. Municipality size determines the deadline.")

    if deadline is None:
        msgs.append(
            "Select the municipality size: >100,000 inhabitants must publish a Wärmeplan by "
            "30 Jun 2026, all others by 30 Jun 2028."
        )
    elif in_effect:
        msgs.append(
            f"The statutory heat-plan deadline ({deadline:%d %b %Y}) has passed: GEG §71 "
            f"(≥65% renewable heat) applies to new heating systems here since {effective:%d %b %Y}."
        )
    else:
        msgs.append(
            f"Heat-plan deadline: {deadline:%d %b %Y}. Until GEG §71 takes effect here "
            f"({effective:%d %b %Y}, or earlier if the municipality designates the area), "
            "newly installed gas/oil boilers must still meet the rising biomethane/hydrogen "
            "shares of GEG §71(9) (15% from 2029, 30% from 2035, 60% from 2040)."
        )

    if status == "published" and designated:
        msgs.append(f"Published plan designates this area: {designated.value}.")
    elif status == "published":
        msgs.append("A published plan exists but this PLZ has no area designation in the data — check the plan map.")
    else:
        msgs.append(
            "Plan publication and area designation are not verified in the bundled data. "
            "Look up the municipality's Wärmeplan and select the designated pathway — it "
            "determines whether the roadmap recommends a heat pump, district heating, or an "
            "H₂-ready bridge boiler."
        )

    return WaermeplanResult(
        plz=plz,
        municipality=name,
        state=(muni or {}).get("state"),
        population_class=pop,
        deadline=deadline,
        geg71_effective=effective,
        geg71_in_effect=in_effect,
        plan_status=status,
        plan_url=(muni or {}).get("plan_url"),
        designated_pathway=designated,
        messages=msgs,
    )
