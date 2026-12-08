"""German gap closure options and SBTi V2.0 barriers & levers (EUR, German instruments)."""

from __future__ import annotations


def german_barriers_and_levers(
    remaining_gap_pct: float, remaining_scope1: float, remaining_scope2: float,
) -> dict:
    levers, barriers, actions = [], [], []
    if remaining_scope2 > 0:
        levers += ["Rooftop PV with self-consumption (EEG) and battery storage",
                   "Efficiency measures (LED, building automation EN 15232, plug loads)"]
        barriers.append("Grid connection capacity (Netzanschluss) for PV export and heat pump "
                        "load may require a grid operator upgrade")
        actions.append("Contract renewable electricity with Herkunftsnachweise (HKN) or a "
                       "corporate PPA for the residual Scope 2 (market-based)")
        actions.append("Ask the district heating operator for its decarbonisation plan "
                       "(Transformationsplan / BEW) if the building is on Fernwärme")
    if remaining_scope1 > 0:
        levers.append("Heating optimisation (hydraulic balancing, flow temperature reduction) "
                      "and envelope measures funded under BEG EM")
        barriers.append("Heating pathway depends on the municipal Wärmeplan designation")
        barriers.append("Installer capacity (Fachkräftemangel) for heat pump and envelope work")
        actions.append("Replace the remaining fossil heating per the Wärmeplan (heat pump or "
                       "district heating) — there is no legal end date since the GModG, but new "
                       "gas/oil boilers carry rising green-fuel shares (§43) and a supplier quota "
                       "towards climate-neutral fuels by 2045 is proposed (§42a)")
    if remaining_gap_pct > 10:
        barriers.append("Capital constraints: remaining measures exceed current budget; BEG "
                        "funding must be approved before contracts are signed")
    actions.append("Commission or update the Sanierungsfahrplan (iSFP) to secure the +5% BEG "
                   "bonus on envelope and system measures")
    return {
        "levers_deployed": levers,
        "barriers": barriers,
        "planned_actions": actions,
        "sbti_reporting_note": (
            "Use this section in your SBTi progress reporting: CNZS V2.0 requires companies to "
            "report progress and undergo an End-of-Cycle assessment at the end of each target "
            "cycle (Chapter 5). Document the levers deployed, the barriers, and the concrete "
            "actions planned to close remaining gaps."
        ),
    }


def german_gap_closure(
    remaining_scope1: float, remaining_scope2: float, remaining_gap_pct: float,
) -> dict:
    plan: dict = {
        "scope2": [], "scope1": [], "residual": [],
        "barriers_and_levers": german_barriers_and_levers(
            remaining_gap_pct, remaining_scope1, remaining_scope2),
    }
    s2, s1 = remaining_scope2, remaining_scope1
    if s2 > 0:
        if s2 < 500:
            plan["scope2"] = [
                {"option": "Expand on-site PV / Mieterstrom", "annual_cost": 0, "quality": "High",
                 "note": "If roof or facade capacity remains"},
                {"option": "Green electricity tariff with HKN", "annual_cost": round(s2 * 15),
                 "quality": "Medium", "note": f"~{s2:.0f} tCO₂e/yr @ ~€15/t; prefer "
                                              "additional (new-build) supply"},
                {"option": "Unbundled Herkunftsnachweise (HKN)", "annual_cost": round(s2 * 5),
                 "quality": "Low", "note": "Lowest cost, lowest additionality"},
            ]
        elif s2 < 5_000:
            plan["scope2"] = [
                {"option": "Aggregated corporate PPA", "annual_cost": round(s2 * 30),
                 "quality": "High", "note": f"~{s2:.0f} tCO₂e/yr @ ~€30/t"},
                {"option": "Green tariff with bundled HKN", "annual_cost": round(s2 * 20),
                 "quality": "Medium", "note": "Regional supply where available"},
            ]
        else:
            plan["scope2"] = [
                {"option": "Long-term physical or virtual PPA", "annual_cost": round(s2 * 25),
                 "quality": "High", "note": f"~{s2:.0f} tCO₂e/yr @ ~€25/t, 10–15 yr term"},
            ]
    if s1 > 0:
        plan["scope1"] = [
            {"option": "Heat pump or district heating per Wärmeplan", "annual_cost": None,
             "quality": "High", "note": f"{s1:.0f} tCO₂e/yr Scope 1 remaining — no quota on heat pumps (GModG §42)"},
            {"option": "Biomethane supply contract", "annual_cost": round(s1 * 110),
             "quality": "Medium", "note": "Counts toward GModG §43 green-fuel shares; verify "
                                          "certification"},
            {"option": "Green hydrogen", "annual_cost": round(s1 * 250), "quality": "Medium",
             "note": "Only in a designated hydrogen network area"},
        ]
    residual = s1 + s2
    if residual > 0:
        plan["residual"] = [
            {"option": "Carbon removal credits (CDR)", "annual_cost": round(residual * 180),
             "quality": "High", "note": "Permanent removal — use only after exhausting abatement"},
            {"option": "Nature-based removals (reforestation / soil carbon)",
             "annual_cost": round(residual * 45), "quality": "Medium",
             "note": "Impermanent — bridge measure only"},
        ]
    return plan
