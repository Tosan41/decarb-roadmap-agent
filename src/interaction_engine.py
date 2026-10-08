"""
Interaction effects engine.

Handles three interaction types:
  exclusive   — mutually exclusive measures (keep highest NPV)
  diminishing — same end-use stacking (compound reduction)
  additive    — no adjustment needed (already independent)

Also checks prerequisite ECMs.
"""

from __future__ import annotations
from src.models import AppliedECM, ECMRecord
from src.financial_engine import recalculate_financials


def apply_interaction_effects(
    applied_ecms: list[AppliedECM],
    discount_rate: float = 0.06,
    base_year: int = 2024,
) -> list[AppliedECM]:
    """Adjust savings for interaction effects and return the pruned list.

    Processing order
    ----------------
    1. Collect ECMs into named interaction groups.
    2. Exclusive groups: drop all but the highest-NPV option.
    3. Diminishing groups: walk in sequence_priority order, compounding
       the remaining-load reduction for each successive measure on the
       same end use.
    4. Additive groups and ungrouped ECMs pass through unchanged.
    5. Re-derive financial metrics on every adjusted AppliedECM.
    """
    # --- Stage 1: Group ---
    groups: dict[str, list[AppliedECM]] = {}
    for ecm in applied_ecms:
        g = ecm.ecm.interaction_group
        if g:
            groups.setdefault(g, []).append(ecm)

    # --- Stage 2: Exclusive — keep best NPV ---
    exclude: set[int] = set()
    for group_ecms in groups.values():
        exclusive = [e for e in group_ecms if e.ecm.interaction_type == "exclusive"]
        if len(exclusive) > 1:
            best = max(exclusive, key=lambda e: e.npv)
            for e in exclusive:
                if e is not best:
                    exclude.add(id(e))

    surviving = [e for e in applied_ecms if id(e) not in exclude]

    # --- Stage 3: Diminishing returns ---
    # Track cumulative savings fraction consumed per end-use
    cumulative_by_end_use: dict[str, float] = {}

    for ecm in sorted(surviving, key=lambda e: e.ecm.sequence_priority):
        if ecm.ecm.interaction_type != "diminishing":
            end_use = ecm.ecm.affected_end_use
            cumulative_by_end_use[end_use] = (
                cumulative_by_end_use.get(end_use, 0.0)
                + ecm.annual_energy_savings_pct / 100.0
            )
            continue

        end_use = ecm.ecm.affected_end_use
        prior_fraction = cumulative_by_end_use.get(end_use, 0.0)
        remaining_load = max(0.0, 1.0 - prior_fraction)

        original_pct = ecm.annual_energy_savings_pct
        adjusted_pct = original_pct * remaining_load

        if prior_fraction > 0:
            ecm.pre_interaction_savings_pct = original_pct
            ecm.annual_energy_savings_pct = round(adjusted_pct, 3)
            ecm.interaction_adjusted = True
            ecm.interaction_note = (
                f"Diminishing: {original_pct:.2f}% → {adjusted_pct:.2f}% "
                f"(remaining {end_use} load: {remaining_load * 100:.0f}%)"
            )
            recalculate_financials(ecm, discount_rate=discount_rate, base_year=base_year)

        cumulative_by_end_use[end_use] = prior_fraction + adjusted_pct / 100.0

    return surviving


def check_prerequisites(
    applied_ecms: list[AppliedECM],
    ecm_database: list[ECMRecord],
) -> list[str]:
    """Return warning strings for any selected ECM whose prerequisites are absent."""
    selected_ids = {e.ecm.ecm_id for e in applied_ecms}
    db_by_id = {e.ecm_id: e for e in ecm_database}
    warnings: list[str] = []

    for applied in applied_ecms:
        for prereq_id in applied.ecm.prerequisite_ecms:
            if prereq_id not in selected_ids:
                prereq = db_by_id.get(prereq_id)
                prereq_name = prereq.name if prereq else prereq_id
                warnings.append(
                    f"ECM '{applied.ecm.name}' ({applied.ecm.ecm_id}) requires "
                    f"'{prereq_name}' ({prereq_id}), which is not selected."
                )

    return warnings
