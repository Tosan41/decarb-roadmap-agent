"""
Planning window shared by both locales.

The baseline year is the emissions reference (the year the energy data is
from). It is not when work happens: no measure is scheduled before the
analysis date. Phase 1 starts the year after the baseline or the current
planning year, whichever is later; an analysis dated in the last quarter
plans from the following January (Veridis assumption — too little of the
year is left to tender, apply for grants/incentives before contracting, and
install). Phase lengths follow the years left to the target year.
"""

from __future__ import annotations

from datetime import date

PLANNING_NEXT_YEAR_FROM_MONTH = 10


def planning_start_year(base_year: int, as_of: date) -> int:
    """First calendar year in which the roadmap schedules work."""
    first = as_of.year + (1 if as_of.month >= PLANNING_NEXT_YEAR_FROM_MONTH else 0)
    return max(base_year + 1, first)


def planning_note(base_year: int, as_of: date, start_year: int) -> str:
    """One sentence for every output: why the schedule starts when it does."""
    return (f"Measures are scheduled from {start_year} (analysis date {as_of:%d %b %Y}); "
            f"{base_year} is the emissions baseline year only — no work is dated before the "
            "analysis.")


def phase_windows(base_year: int, target_year: int,
                  start_year: int | None = None) -> dict[int, tuple[int, int]]:
    """Calendar window of each phase. Phase 1 starts at start_year (default: the year
    after the baseline); phase lengths follow the years left to the target."""
    from src.roadmap_builder import phase_window_ends
    start = base_year + 1 if start_year is None else start_year
    p1_end, p2_end, p3_end = phase_window_ends(start - 1, target_year)
    s1 = min(start, target_year)
    e1 = max(p1_end, s1)
    s2 = min(e1 + 1, target_year)
    e2 = max(p2_end, s2)
    s3 = min(e2 + 1, target_year)
    return {1: (s1, e1), 2: (s2, e2), 3: (s3, max(p3_end, s3))}


def planning_details(base_year: int, target_year: int, as_of: date) -> dict:
    """The planning basis recorded on the roadmap (locale_details["planning"])."""
    start = planning_start_year(base_year, as_of)
    return {"analysis_date": as_of, "base_year": base_year, "start_year": start,
            "windows": phase_windows(base_year, target_year, start),
            "note": planning_note(base_year, as_of, start)}
