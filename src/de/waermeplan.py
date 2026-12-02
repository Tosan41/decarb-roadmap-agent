"""
Wärmeplan check (spec §2.1 Wärmeplanungsgesetz, §5.4).

Given a PLZ, suggest the municipality and its statutory heat-plan deadline.
Three separate facts are then reported (heat_planning_facts), never inferred
from each other or from the postcode:

1. Plan published — the municipality has adopted and published its Wärmeplan
   (WPG §23(3)). The plan has no external legal effect (§23(4)).
2. Site in a designated area — a separate, parcel-level WPG §26 decision
   covers the site. The Wärmeplan itself is not such a designation.
3. Network connection available — the network operator confirms a connection
   to this address. Nothing in the WPG gives a right to connect (§26(2)).

A pathway or connection that is not verified can still be modelled, but only
as a labelled scenario assumption.

Deadlines (WPG §4(2)): municipalities >100,000 inhabitants by 2026-06-30, all
others by 2028-06-30. Since the GModG (in effect 29 Jul 2026) the heat plan no
longer triggers a 65% renewable-heat rule (former GEG §71(8), repealed), and a
designation creates no obligation for owners (WPG §27(1)). The plan is used
to choose the heating pathway.
"""

from __future__ import annotations

import json
from dataclasses import dataclass, field
from datetime import date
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
    plan_due_passed: Optional[bool]      # statutory deadline has passed (None = size unknown)
    plan_status: str                     # "published" | "unverified" | "unknown"
    plan_url: Optional[str]
    designated_pathway: Optional[WaermeplanPathway]     # only from a verified §26 decision
    messages: list[str] = field(default_factory=list)
    plan_published_on: Optional[str] = None
    plan_source: Optional[str] = None           # where to verify the plan
    connection_check: Optional[str] = None      # where to check a connection (operator)
    designation: Optional[dict] = None          # the verified §26 decision record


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
    due_passed = (as_of > deadline) if deadline else None

    status = (muni or {}).get("plan_status", "unknown")
    if status == "published" and not ((muni or {}).get("plan_published") and muni.get("plan_url")):
        status = "unverified"          # 'published' needs a publication date and URL
    designated, designation = None, None
    if muni and status == "published":
        for d in muni.get("designations", []):
            # A designation counts only with its WPG §26 decision reference, date and source
            if not all(d.get(k) for k in ("decision_ref", "decided_on", "source")):
                continue
            if any(lo <= plz <= hi for lo, hi in d.get("plz_ranges", [])):
                designated = _PATHWAY_KEYS.get(d.get("pathway"))
                designation = d
                break

    msgs: list[str] = []
    name = muni["name"] if muni else None
    if muni:
        msgs.append(f"PLZ {plz} suggests {name} ({muni['state']}). Confirm the municipality — PLZ "
                    "ranges are approximate, and a postcode match says nothing about the plan, an "
                    "area designation or a network connection.")
    else:
        msgs.append(f"PLZ {plz} is not in the bundled municipality table. Municipality size determines the deadline.")

    if deadline is None:
        msgs.append(
            "Select the municipality size: >100,000 inhabitants must publish a Wärmeplan by "
            "30 Jun 2026, all others by 30 Jun 2028."
        )
    else:
        msgs.append(
            f"Heat-plan deadline (WPG §4): {deadline:%d %b %Y}"
            + (" — passed; check whether the plan is published." if due_passed else ".")
            + " The plan has no external legal effect (WPG §23(4)); a separate area "
            "designation (WPG §26) creates no obligation to connect or use a network (WPG §27(1))."
        )

    if status == "published" and designated:
        msgs.append(f"Verified WPG §26 designation for this site: {designated.value} "
                    f"({designation['decision_ref']}, {designation['decided_on']}).")
    elif status == "published":
        msgs.append("Published plan found, but no verified WPG §26 designation covers this site — "
                    "check the municipality's designation decisions.")
    else:
        msgs.append(
            "Plan publication and area designation are not verified in the bundled data. "
            "Any heating pathway chosen below is modelled as a scenario assumption until verified."
        )

    return WaermeplanResult(
        plz=plz,
        municipality=name,
        state=(muni or {}).get("state"),
        population_class=pop,
        deadline=deadline,
        plan_due_passed=due_passed,
        plan_status=status,
        plan_url=(muni or {}).get("plan_url"),
        designated_pathway=designated,
        messages=msgs,
        plan_published_on=(muni or {}).get("plan_published") if status == "published" else None,
        plan_source=(muni or {}).get("plan_source"),
        connection_check=(muni or {}).get("connection_check"),
        designation=designation,
    )


# ---------------------------------------------------------------------------
# The three facts, kept separate
# ---------------------------------------------------------------------------

CONFIRMED, NOT_VERIFIED, ASSUMED, NOT_APPLICABLE = (
    "confirmed", "not verified", "scenario assumption", "not applicable")
NOT_ASSESSED = "not assessed"     # sites outside Germany: German heat planning does not apply

_GENERIC_PLAN_SOURCE = ("the municipality's published Wärmeplan (WPG §23(3): adopted and published "
                        "online) — city website or council information system")
_GENERIC_CONNECTION = "the local heat network operator (written connection offer for the address)"


@dataclass
class HeatPlanningFact:
    key: str            # plan | designation | connection
    question: str
    state: str          # confirmed | not verified | scenario assumption | not applicable
    detail: str
    source: str         # evidence, or where to verify
    action: Optional[str] = None
    as_of: Optional[date] = None

    @property
    def verified(self) -> bool:
        return self.state == CONFIRMED

    def line(self) -> str:
        return f"{self.question}: {self.state.upper()} — {self.detail}"


def heat_planning_facts(b, wp: WaermeplanResult, as_of: Optional[date] = None) -> dict:
    """{"plan", "designation", "connection"} → HeatPlanningFact, plus "pathway_basis"
    (how the modelled heating pathway is supported) and "analysis_date"."""
    from src.de.models import HeatingSystem
    as_of = as_of or date.today()
    muni = wp.municipality or "the municipality"

    # 1. Plan published
    if wp.plan_status == "published":
        plan = HeatPlanningFact(
            "plan", "Heat plan published", CONFIRMED,
            f"{muni} published its Wärmeplan on {wp.plan_published_on}. It has no external "
            "legal effect (WPG §23(4)).", wp.plan_url or "")
    else:
        due = (f" Statutory deadline {wp.deadline:%d %b %Y} (WPG §4(2))"
               + (" — passed." if wp.plan_due_passed else ".") if wp.deadline else
               " Municipality size unknown, so the deadline (30 Jun 2026 or 30 Jun 2028) is open.")
        plan = HeatPlanningFact(
            "plan", "Heat plan published", NOT_VERIFIED,
            (f"Municipality suggested by postcode: {wp.municipality} (unconfirmed)."
             if wp.municipality else "Municipality not identified from the postcode.") + due,
            wp.plan_source or _GENERIC_PLAN_SOURCE,
            f"Confirm that {muni} has adopted and published its Wärmeplan, and record the date.")

    # 2. Site in a designated area
    pathway = b.waermeplan_pathway
    if wp.designated_pathway is not None:
        d = wp.designation
        designation = HeatPlanningFact(
            "designation", "Site in a designated area (WPG §26)", CONFIRMED,
            f"{wp.designated_pathway.value} — decision {d['decision_ref']} of {d['decided_on']}. "
            "Creates no obligation to connect (WPG §27(1)).", d["source"])
    else:
        assumed = pathway.name != "UNKNOWN"
        designation = HeatPlanningFact(
            "designation", "Site in a designated area (WPG §26)",
            ASSUMED if assumed else NOT_VERIFIED,
            ((f"Modelled as '{pathway.value}' — a scenario assumption, not a verified designation. "
              if assumed else "No verified designation for this site. ")
             + "A postcode match or the Wärmeplan itself is not a designation; it needs a separate "
               "parcel-level decision (WPG §26(1))."),
            wp.plan_source or _GENERIC_PLAN_SOURCE,
            f"Check whether {muni} has taken a WPG §26 designation decision covering this parcel.")

    # 3. Network connection available
    if b.heating_system == HeatingSystem.DISTRICT_HEATING:
        connection = HeatPlanningFact(
            "connection", "Network connection available", CONFIRMED,
            "The building is already supplied by district heating (building input).",
            "Building input: current heating system")
    elif b.district_heating_available and b.dh_connection_evidence:
        when = (f" on {b.dh_connection_confirmed_on:%d %b %Y}" if b.dh_connection_confirmed_on else "")
        connection = HeatPlanningFact(
            "connection", "Network connection available", CONFIRMED,
            f"Operator confirmation{when}: {b.dh_connection_evidence}.",
            b.dh_connection_evidence, as_of=b.dh_connection_confirmed_on)
    elif b.district_heating_available:
        connection = HeatPlanningFact(
            "connection", "Network connection available", ASSUMED,
            "Stated as available without an operator confirmation — modelled as a scenario "
            "assumption. There is no statutory right to a connection.",
            wp.connection_check or _GENERIC_CONNECTION,
            "Request a written connection offer from the network operator for this address.")
    else:
        connection = HeatPlanningFact(
            "connection", "Network connection available", NOT_VERIFIED,
            "Not confirmed for this address.",
            wp.connection_check or _GENERIC_CONNECTION,
            "Ask the network operator whether a connection is possible at this address.")
    for f in (plan, designation, connection):
        f.as_of = f.as_of or as_of

    if pathway.name == "UNKNOWN":
        basis = "No designated pathway — the roadmap compares options on cost and CO₂."
    elif designation.verified and wp.designated_pathway == pathway:
        basis = f"Verified WPG §26 designation: {pathway.value}."
    else:
        basis = f"SCENARIO ASSUMPTION (unverified): {pathway.value}."
    return {"plan": plan, "designation": designation, "connection": connection,
            "pathway_basis": basis, "analysis_date": as_of}
