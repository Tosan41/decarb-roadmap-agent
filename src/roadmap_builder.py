"""
Roadmap builder — Section 6.

build_roadmap:         Assemble a DecarbRoadmap from applied ECMs and normalized buildings.
generate_gap_closure:  Section 8.8 tiered gap closure recommendations split by scope and scale.
"""

from __future__ import annotations
from src.models import (
    AppliedECM, DecarbRoadmap, Locale, NormalizedEnergy, PortfolioInput, RoadmapPhase,
    SBTiCategory,
)
from src.interaction_engine import apply_interaction_effects


# ---------------------------------------------------------------------------
# SBTi V2.0 target calculator
# ---------------------------------------------------------------------------

def calculate_sbti_targets(base_year: int, target_year: int) -> dict:
    """Side-by-side SBTi V1.3.1 vs V2.0 target comparison.

    V1.3.1: 42% combined Scope 1+2 reduction anchored to the global 2020–2030 pathway.
            The 42% required total is fixed regardless of when you set your baseline.
    V2.0:   4.2%/yr linear contraction from YOUR actual baseline year.
            Targets must be separate (Scope 1 and Scope 2 independently).
    """
    years_to_target = max(target_year - base_year, 0)
    v2_annual_rate = 4.2
    v2_total_pct = round(min(v2_annual_rate * years_to_target, 100.0), 1)

    return {
        "v1": {
            "annual_rate_pct": 4.2,
            "total_required_pct": 42.0,
            "scope_treatment": "Combined Scope 1+2 (single target)",
            "valid_until": "January 31, 2028",
            "note": (
                "Anchored to the 2020–2030 global pathway. "
                "A 42% absolute reduction is required by 2030 regardless of your baseline year."
            ),
        },
        "v2": {
            "annual_rate_pct": v2_annual_rate,
            "total_required_pct": v2_total_pct,
            "scope_treatment": "Separate Scope 1 target AND separate Scope 2 target",
            "mandatory_from": "February 1, 2028",
            "note": (
                f"Linear contraction from your {base_year} baseline: "
                f"{v2_annual_rate}%/yr × {years_to_target} yrs = "
                f"{v2_total_pct:.0f}% total reduction required by {target_year}."
            ),
        },
        "base_year": base_year,
        "target_year": target_year,
    }


def sbti_required_targets(sbti_category: SBTiCategory) -> str:
    """Near-term targets SBTi V2.0 requires for a company category."""
    if sbti_category == SBTiCategory.CATEGORY_A:
        return ("Scope 1, Scope 2 AND Scope 3 near-term targets required; "
                "neutralization of residual emissions applies")
    return "Scope 1 and Scope 2 near-term targets required; Scope 3 optional"


def calculate_neutralization(
    sbti_category: SBTiCategory,
    scope123_tons: float,
    net_zero_year: int,
    footprint_is_estimate: bool = False,
) -> dict:
    """Neutralization schedule for Category A companies (SBTi V2.0).

    Category A must neutralize 1% of Scope 1-3 footprint by 2035, scaling
    linearly to 100% by the net-zero target year.
    Use permanent carbon removals only — not avoidance credits.
    """
    if sbti_category != SBTiCategory.CATEGORY_A or scope123_tons <= 0:
        return {}

    footprint_label = (
        "your building Scope 1+2 emissions (enter a Scope 1–3 footprint for the full figure)"
        if footprint_is_estimate else "your Scope 1–3 footprint"
    )
    target_2035 = round(scope123_tons * 0.01, 1)
    years_2035_to_nz = max(net_zero_year - 2035, 1)
    pct_2040 = 0.01 + 0.99 * min((2040 - 2035) / years_2035_to_nz, 1.0)
    target_2040 = round(min(scope123_tons * pct_2040, scope123_tons), 1)

    return {
        "footprint_tons": round(scope123_tons, 1),
        "target_2035_tons": target_2035,
        "target_2040_tons": target_2040,
        "target_nz_tons": round(scope123_tons, 1),
        "net_zero_year": net_zero_year,
        "method": "High-quality permanent carbon removals (CDR) only — not avoidance credits",
        "note": (
            f"Based on {footprint_label} of {scope123_tons:,.0f} tCO₂e, you need to "
            f"neutralize {target_2035:,.0f} tCO₂e by 2035 (1%), "
            f"~{target_2040:,.0f} tCO₂e by 2040, and 100% ({scope123_tons:,.0f} tCO₂e) "
            f"by your net-zero year ({net_zero_year}). "
            "Recommended instruments: biochar, DACCS, BECCS, enhanced weathering. "
            "Avoidance-based offsets do not qualify."
        ),
    }


def _build_barriers_and_levers(
    remaining_gap_pct: float,
    remaining_scope1: float,
    remaining_scope2: float,
) -> dict:
    """Template barriers-and-levers section for SBTi V2.0 best-efforts documentation.

    This becomes part of the company's annual SBTi reporting requirement.
    Pre-populated with common categories; client fills in actuals.
    """
    levers_deployed = []
    if remaining_scope2 > 0:
        levers_deployed.append("On-site renewable energy (solar PV)")
        levers_deployed.append("Energy efficiency measures (HVAC, lighting, envelope)")
    if remaining_scope1 > 0:
        levers_deployed.append("Partial electrification of combustion equipment")

    barriers = []
    if remaining_scope2 > 500:
        barriers.append("Grid constraints: insufficient renewable energy capacity in local grid region")
    if remaining_scope1 > 0:
        barriers.append("Technology availability: heat pump alternatives not yet commercially viable for all process heat applications")
    if remaining_gap_pct > 10:
        barriers.append("Capital constraints: remaining measures exceed current budget authorization")

    planned_actions = []
    if remaining_scope2 > 0:
        planned_actions.append("Procure renewable energy through PPA or green tariff by next reporting period")
    if remaining_scope1 > 0:
        planned_actions.append("Evaluate fuel switching to electrification when equipment reaches end of life")
    planned_actions.append("Engage utility on grid decarbonization programs and renewable capacity expansion")

    return {
        "levers_deployed": levers_deployed,
        "barriers": barriers,
        "planned_actions": planned_actions,
        "sbti_reporting_note": (
            "This section must be included in your annual SBTi progress report under V2.0's "
            "best-efforts framework. Document all levers deployed, explain barriers transparently, "
            "and describe concrete actions planned to close remaining gaps."
        ),
    }


# ---------------------------------------------------------------------------
# Section 8.8 — tiered gap closure
# ---------------------------------------------------------------------------

def generate_gap_closure(
    roadmap_or_remaining: "DecarbRoadmap | None",
    remaining_scope1: float,
    remaining_scope2: float,
    remaining_gap_pct: float = 0.0,
    locale: Locale = Locale.US,
) -> dict:
    """Tiered gap closure recommendations split by scope and scale.

    Scope 2 residual → RE procurement, tiered by annual tCO₂e:
      < 500 t   → community solar / green tariff / unbundled RECs
      500–5000 t → aggregated PPA / bundled RECs
      ≥ 5000 t  → VPPA / physical PPA (co-benefits agent)

    Scope 1 residual → electrification, RNG, green hydrogen.
    Truly residual   → carbon removals (last resort, neutralization only).

    Also populates barriers_and_levers for SBTi V2.0 best-efforts documentation.
    The EU-Germany locale uses German instruments and EUR (src/de/gap_closure.py).
    """
    if locale == Locale.DE:
        from src.de.gap_closure import german_gap_closure
        return german_gap_closure(remaining_scope1, remaining_scope2, remaining_gap_pct)

    gap_plan: dict[str, list[dict]] = {
        "scope2": [],
        "scope1": [],
        "residual": [],
        "barriers_and_levers": _build_barriers_and_levers(
            remaining_gap_pct, remaining_scope1, remaining_scope2
        ),
    }

    if remaining_scope2 > 0:
        if remaining_scope2 < 500:
            gap_plan["scope2"] = [
                {
                    "option": "Community solar subscription",
                    "annual_cost": round(remaining_scope2 * 80),
                    "quality": "Medium",
                    "note": f"~{remaining_scope2:.0f} tCO₂e/yr @ ~$80/t",
                },
                {
                    "option": "Utility green tariff",
                    "annual_cost": round(remaining_scope2 * 50),
                    "quality": "Medium",
                    "note": "Check local utility availability",
                },
                {
                    "option": "Unbundled RECs",
                    "annual_cost": round(remaining_scope2 * 20),
                    "quality": "Low",
                    "note": "Lowest cost, lowest additionality",
                },
                {
                    "option": "Expand on-site solar",
                    "annual_cost": 0,
                    "quality": "High",
                    "note": "If roof / site capacity allows",
                },
            ]
        elif remaining_scope2 < 5_000:
            gap_plan["scope2"] = [
                {
                    "option": "Aggregated PPA",
                    "annual_cost": round(remaining_scope2 * 40),
                    "quality": "High",
                    "note": f"~{remaining_scope2:.0f} tCO₂e/yr @ ~$40/t",
                },
                {
                    "option": "Bundled RECs (project-specific)",
                    "annual_cost": round(remaining_scope2 * 35),
                    "quality": "Medium-High",
                },
                {
                    "option": "Community solar at scale",
                    "annual_cost": round(remaining_scope2 * 60),
                    "quality": "Medium",
                },
            ]
        else:
            gap_plan["scope2"] = [
                {
                    "option": "Virtual PPA (VPPA)",
                    "annual_cost": None,
                    "quality": "High",
                    "note": "Launch co-benefits agent for project evaluation",
                },
                {
                    "option": "Physical PPA",
                    "annual_cost": None,
                    "quality": "High",
                    "note": "Launch co-benefits agent for project evaluation",
                },
                {
                    "option": "Sleeved PPA",
                    "annual_cost": None,
                    "quality": "High",
                    "note": "Requires willing utility",
                },
            ]

    if remaining_scope1 > 0:
        gap_plan["scope1"] = [
            {
                "option": "Fuel switching / electrification",
                "annual_cost": None,
                "quality": "High",
                "note": f"{remaining_scope1:.0f} tCO₂e/yr Scope 1 remaining — heat pumps, HPWH",
            },
            {
                "option": "Renewable natural gas (RNG)",
                "annual_cost": round(remaining_scope1 * 60),
                "quality": "Medium",
                "note": "Drop-in fuel replacement, verify supply chain",
            },
            {
                "option": "Green hydrogen",
                "annual_cost": round(remaining_scope1 * 120),
                "quality": "Medium",
                "note": "High-temp process heat applications",
            },
        ]

    total_residual = remaining_scope1 + remaining_scope2
    if total_residual > 0:
        gap_plan["residual"] = [
            {
                "option": "Carbon removal credits (CDR)",
                "annual_cost": round(total_residual * 200),
                "quality": "High",
                "note": "Permanent removal — use only after exhausting abatement",
            },
            {
                "option": "Nature-based removals (reforestation / soil carbon)",
                "annual_cost": round(total_residual * 50),
                "quality": "Medium",
                "note": "Impermanent — bridge measure only",
            },
        ]

    return gap_plan


def _gap_closure_strings(plan: dict, remaining_scope1: float, remaining_scope2: float) -> list[str]:
    """Flatten a gap_plan dict to human-readable strings (best-efforts framing per SBTi V2.0)."""
    lines = []
    if remaining_scope2 > 0:
        s2 = plan.get("scope2", [])
        if s2:
            lines.append(
                f"Scope 2 target gap: {remaining_scope2:.0f} tCO₂e/yr — "
                + s2[0]["option"]
                + (f" — {s2[0]['note']}" if s2[0].get("note") else "")
            )
    if remaining_scope1 > 0:
        s1 = plan.get("scope1", [])
        if s1:
            lines.append(
                f"Scope 1 target gap: {remaining_scope1:.0f} tCO₂e/yr — "
                + s1[0]["option"]
                + (f" — {s1[0]['note']}" if s1[0].get("note") else "")
            )
    for item in plan.get("residual", []):
        lines.append(f"Residual neutralization: {item['option']}")
    return lines


# ---------------------------------------------------------------------------
# Main roadmap builder
# ---------------------------------------------------------------------------

def phase_window_ends(base_year: int, target_year: int) -> tuple[int, int, int]:
    """Last calendar year of phases 1, 2, 3 (phase 1 starts at base_year)."""
    years_to_target = target_year - base_year
    p1_end = base_year + min(2, years_to_target // 3)
    p2_end = base_year + min(5, 2 * years_to_target // 3)
    return p1_end, p2_end, target_year


def build_roadmap(
    portfolio: PortfolioInput,
    all_applied_ecms: list[AppliedECM],
    normalized_buildings: list[NormalizedEnergy],
    apply_interactions: bool = True,
    phase_windows: dict[int, tuple[int, int]] | None = None,
) -> DecarbRoadmap:
    """Build the phased decarbonization roadmap.

    Steps:
      1. Calculate portfolio baseline metrics (total + Scope 1/2 split).
      2. Apply interaction effects.
      3. Group adjusted ECMs into phases 1/2/3.
      4. Build year-by-year emissions glide path with Scope 1/2 stacks.
      5. Check target achievement; generate tiered scope-split gap closure.
    """
    # --- Step 1: Baseline ---
    baseline_co2    = sum(n.total_co2_tons    for n in normalized_buildings)
    baseline_scope1 = sum(n.scope1_tons for n in normalized_buildings)
    baseline_scope2 = sum(n.scope2_tons for n in normalized_buildings)
    baseline_kbtu   = sum(n.total_kbtu        for n in normalized_buildings)
    baseline_cost   = sum(n.total_energy_cost for n in normalized_buildings)

    # --- Step 2: Interaction effects ---
    # Engines that already account for interactions (US and DE) pass False
    adjusted = (apply_interaction_effects(all_applied_ecms, discount_rate=portfolio.discount_rate,
                                          base_year=portfolio.base_year)
                if apply_interactions else list(all_applied_ecms))

    # --- Step 3: Group into phases ---
    phase_ecms: dict[int, list[AppliedECM]] = {1: [], 2: [], 3: []}
    for e in adjusted:
        phase_ecms.setdefault(e.recommended_phase, []).append(e)

    p1_end, p2_end, p3_end = phase_window_ends(portfolio.base_year, portfolio.target_year)
    # Default (US): phase 1 from the baseline year. Engines that schedule from a planning
    # start year (DE) pass their own windows so labels match implementation years.
    windows = phase_windows or {1: (portfolio.base_year, p1_end), 2: (p1_end + 1, p2_end),
                                3: (p2_end + 1, p3_end)}

    def _make_phase(
        num: int, name: str, start: int, end: int, ecms: list[AppliedECM]
    ) -> RoadmapPhase:
        total_cost    = sum(e.installed_cost             for e in ecms)
        total_net     = sum(e.net_cost_after_incentives  for e in ecms)
        total_savings = sum(e.annual_cost_savings        for e in ecms)
        total_co2     = sum(e.annual_co2_savings_tons    for e in ecms)
        cum_pct       = (total_co2 / max(baseline_co2, 1)) * 100
        payback       = total_net / max(total_savings, 1)
        npv           = sum(e.npv                        for e in ecms)
        return RoadmapPhase(
            phase_number=num,
            phase_name=name,
            start_year=start,
            end_year=end,
            ecms=ecms,
            total_installed_cost=round(total_cost),
            total_net_cost=round(total_net),
            total_annual_savings=round(total_savings),
            total_co2_reduction_tons=round(total_co2, 1),
            cumulative_co2_reduction_pct=round(cum_pct, 1),
            phase_simple_payback=round(payback, 1),
            phase_npv=round(npv),
        )

    phases = [
        _make_phase(1, "Quick wins",              *windows[1], phase_ecms.get(1, [])),
        _make_phase(2, "Medium-term investments", *windows[2], phase_ecms.get(2, [])),
        _make_phase(3, "Deep decarbonization",    *windows[3], phase_ecms.get(3, [])),
    ]

    # --- Step 4: Glide path (total + Scope 1/2 stacks) ---
    annual_emissions: dict[int, float]  = {}
    annual_scope1:    dict[int, float]  = {}
    annual_scope2:    dict[int, float]  = {}
    annual_costs:     dict[int, float]  = {}
    cumulative_inv:   dict[int, float]  = {}

    running_capex = 0.0
    for year in range(portfolio.base_year, portfolio.target_year + 1):
        active     = [e for e in adjusted if e.implementation_year <= year]
        s1_red     = sum(e.scope1_co2_savings_tons for e in active)
        s2_red     = sum(e.scope2_co2_savings_tons for e in active)
        cost_red   = sum(e.annual_cost_savings      for e in active)
        yr_capex   = sum(
            e.net_cost_after_incentives
            for e in adjusted if e.implementation_year == year
        )
        s1_emit = max(0.0, round(baseline_scope1 - s1_red, 1))
        s2_emit = max(0.0, round(baseline_scope2 - s2_red, 1))
        annual_scope1[year]    = s1_emit
        annual_scope2[year]    = s2_emit
        annual_emissions[year] = round(s1_emit + s2_emit, 1)
        annual_costs[year]     = max(0.0, round(baseline_cost - cost_red))
        running_capex         += yr_capex
        cumulative_inv[year]   = round(running_capex)

    # --- Step 5: Target check + tiered gap closure ---
    total_reduction     = sum(e.annual_co2_savings_tons   for e in adjusted)
    total_s1_reduction  = sum(e.scope1_co2_savings_tons   for e in adjusted)
    total_s2_reduction  = sum(e.scope2_co2_savings_tons   for e in adjusted)

    effective_reduction = min(total_reduction, baseline_co2)
    total_reduction_pct = min((total_reduction / max(baseline_co2, 1)) * 100, 100.0)
    target_frac         = portfolio.target_reduction_pct / 100

    # SBTi V2.0: Scope 1 and Scope 2 are separate targets — an overshoot in one
    # scope cannot offset a shortfall in the other.
    scope_targets = {}
    for scope, base, red in (
        ("scope1", baseline_scope1, total_s1_reduction),
        ("scope2", baseline_scope2, total_s2_reduction),
    ):
        target_tons   = base * target_frac
        achieved_tons = min(red, base)
        scope_targets[scope] = {
            "baseline_tons": round(base, 1),
            "target_pct":    round(portfolio.target_reduction_pct, 1),
            "target_tons":   round(target_tons, 1),
            "target_tons_exact": target_tons,     # unrounded, for derived calculations
            "achieved_tons": round(achieved_tons, 1),
            "achieved_pct":  round(achieved_tons / base * 100, 1) if base > 0 else 0.0,
            "gap_tons":      round(max(0.0, target_tons - achieved_tons), 1),
        }

    remaining_scope1_gap = scope_targets["scope1"]["gap_tons"]
    remaining_scope2_gap = scope_targets["scope2"]["gap_tons"]
    remaining_gap       = remaining_scope1_gap + remaining_scope2_gap
    remaining_gap_pct   = (remaining_gap / max(baseline_co2, 1)) * 100
    target_met          = remaining_gap == 0

    gap_plan    = generate_gap_closure(None, remaining_scope1_gap, remaining_scope2_gap,
                                       remaining_gap_pct, locale=portfolio.locale)
    gap_options = _gap_closure_strings(gap_plan, remaining_scope1_gap, remaining_scope2_gap)

    # --- SBTi V2.0 calculations ---
    sbti_comparison = calculate_sbti_targets(portfolio.base_year, portfolio.target_year)
    scope123_tons = (
        portfolio.scope3_footprint_tons
        if portfolio.scope3_footprint_tons > 0
        else baseline_co2  # fall back to Scope 1+2 if Scope 3 not provided
    )
    neutralization = calculate_neutralization(
        portfolio.sbti_category, scope123_tons, portfolio.sbti_net_zero_year,
        footprint_is_estimate=portfolio.scope3_footprint_tons <= 0,
    )
    barriers_levers = gap_plan.get("barriers_and_levers", {})

    # --- Totals ---
    total_cost    = sum(p.total_installed_cost for p in phases)
    total_net     = sum(p.total_net_cost       for p in phases)
    total_savings = sum(p.total_annual_savings for p in phases)
    portfolio_npv = sum(p.phase_npv            for p in phases)

    return DecarbRoadmap(
        portfolio=portfolio,
        normalized_buildings=normalized_buildings,
        baseline_co2_tons=round(baseline_co2, 1),
        baseline_scope1_tons=round(baseline_scope1, 1),
        baseline_scope2_tons=round(baseline_scope2, 1),
        baseline_energy_kbtu=round(baseline_kbtu),
        baseline_cost=round(baseline_cost),
        phases=phases,
        all_ecms=sorted(adjusted, key=lambda e: e.mac),
        annual_emissions=annual_emissions,
        annual_scope1_emissions=annual_scope1,
        annual_scope2_emissions=annual_scope2,
        annual_costs=annual_costs,
        cumulative_investment=cumulative_inv,
        total_co2_reduction_tons=round(effective_reduction, 1),
        total_co2_reduction_pct=round(total_reduction_pct, 1),
        total_installed_cost=round(total_cost),
        total_net_cost=round(total_net),
        total_annual_savings=round(total_savings),
        portfolio_npv=round(portfolio_npv),
        portfolio_irr=None,
        target_met=target_met,
        remaining_gap_tons=round(remaining_gap, 1),
        remaining_gap_pct=round(remaining_gap_pct, 1),
        remaining_scope1_tons=remaining_scope1_gap,
        remaining_scope2_tons=remaining_scope2_gap,
        scope_targets=scope_targets,
        gap_closure_options=gap_options,
        gap_closure_plan=gap_plan,
        sbti_target_comparison=sbti_comparison,
        neutralization_schedule=neutralization,
        barriers_and_levers=barriers_levers,
    )
