"""
Sequential savings stacking — shared by the US and EU-Germany engines.

Each measure's percentage saving applies to the energy that REMAINS in its
end use after every earlier measure, never to the original baseline:

    baseline 200,000 kWh; 15%, 20%, 10% in turn
    → 30,000 + 34,000 + 13,600 = 77,600 kWh (38.8%), not 45%

so stacked savings can never exceed the end use's consumption.

What lives here (pure functions, no locale knowledge):
- ``stack_sequential`` — the arithmetic above, for one end use.
- ``group_capped_pct`` — overlap caps: measures that attack the same waste
  (controls families) share one combined ceiling. Used by both engines.
- ``stacking_order`` — installation priority: phase first, then MAC
  (cheapest abatement first) within a phase, never placing a measure before
  something it must follow.
- ``DOMAIN_END_USES`` / ``end_uses_for_domain`` — which end-use pools a
  German ECM domain stacks in when a measure doesn't name one explicitly.

The engines keep their own building state (end use × carrier/fuel pools,
heat pump conversion, PV self-use caps) and call these helpers for the
stacking rules, so both locales apply the same logic.
"""

from __future__ import annotations

from typing import Callable, Hashable, Iterable, Sequence, TypeVar

T = TypeVar("T")

# ---------------------------------------------------------------------------
# Domain → end use (EU-Germany ECM database domains)
# ---------------------------------------------------------------------------
# Explicit per-effect end uses in data/ecm_database_de.json take precedence
# (e.g. H01 pumps save auxiliary electricity, V01 heat recovery saves heating).
# This map resolves measures whose effect targets "all" end uses and is the
# default for anything without an explicit end use.
DOMAIN_END_USES: dict[str, tuple[str, ...]] = {
    "Heizung":              ("heating",),
    "Gebäudehülle":         ("heating",),       # envelope reduces heating demand
    "Beleuchtung":          ("lighting",),
    "Lüftung":              ("ventilation",),
    "Trinkwarmwasser":      ("dhw",),
    # Building automation acts on heating, lighting and ventilation. The measure's
    # % applies to each of these end uses' remaining load (not to DHW, plug loads
    # or other). A fixed 60/20/20 split of absolute savings was rejected: after
    # A03 + A01 + A02 it would remove ~90% of ventilation energy in a typical office.
    "Gebäudeautomation":    ("heating", "lighting", "ventilation"),
    "Kühlung":              ("cooling",),
    "Erneuerbare Energien": ("electricity",),   # PV offsets grid purchases, not an end use
    "Stromverbraucher":     ("plug_loads",),
    "Fernwärme":            ("heating",),
}


def end_uses_for_domain(domain: str) -> tuple[str, ...]:
    """End uses for a domain label such as 'Gebäudeautomation (Building Automation)'."""
    key = domain.split(" (")[0].strip()
    if key not in DOMAIN_END_USES:
        raise KeyError(f"No end-use mapping for ECM domain {domain!r}")
    return DOMAIN_END_USES[key]


# ---------------------------------------------------------------------------
# Stacking arithmetic
# ---------------------------------------------------------------------------

def stack_sequential(baseline_kwh: float, pcts: Sequence[float]) -> tuple[list[float], float]:
    """Apply fractional savings in order to the remaining consumption.

    Returns (kWh saved by each measure, kWh remaining). pcts are fractions (0.15 = 15%).
    """
    remaining = max(baseline_kwh, 0.0)
    saved: list[float] = []
    for p in pcts:
        p = min(max(p, 0.0), 1.0)
        cut = remaining * p
        saved.append(cut)
        remaining -= cut
    return saved, remaining


def group_capped_pct(factors: dict[Hashable, float], key: Hashable, pct: float,
                     cap: float) -> float:
    """Fraction of the *current* load a group member may still cut.

    factors[key] is the share of the group's original load its members have
    left untouched (1.0 = nothing cut yet). The group's combined cut never
    exceeds ``cap``; the store is updated in place.
    """
    factor = factors.get(key, 1.0)
    floor = 1.0 - cap
    new_factor = max(factor * (1.0 - pct), floor)
    factors[key] = new_factor
    return 1.0 - new_factor / factor if factor > 0 else 0.0


# ---------------------------------------------------------------------------
# Installation order
# ---------------------------------------------------------------------------

def stacking_order(
    items: Iterable[T],
    key: Callable[[T], Hashable],
    phase: Callable[[T], int],
    mac: Callable[[T], float],
    must_follow: Callable[[T], Iterable[Hashable]] = lambda _x: (),
) -> list[T]:
    """Order measures for sequential stacking.

    Phase 1 first, then 2, then 3; within a phase, lowest MAC (€/tCO₂e) first.
    ``must_follow(x)`` lists keys x must be applied after (prerequisites,
    "envelope before heat pump" orderings). Those constraints win over MAC:
    a measure waits until everything it must follow that is present has been
    placed. Ties keep the input order.
    """
    pool = list(items)
    rank = {key(x): (phase(x), mac(x), i) for i, x in enumerate(pool)}
    remaining = sorted(pool, key=lambda x: rank[key(x)])
    placed: list[T] = []
    done: set[Hashable] = set()
    while remaining:
        for x in remaining:
            if all(d in done or d not in rank for d in must_follow(x)):
                break
        else:                       # cycle: fall back to rank order
            x = remaining[0]
        remaining.remove(x)
        placed.append(x)
        done.add(key(x))
    return placed
