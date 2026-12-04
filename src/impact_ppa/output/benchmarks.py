"""
Shared benchmark constants for deliverables that compare a project site
against national/state reference points (Excel workbook, EJ risk report PDF).

Centralised here so both deliverables cite the same numbers — duplicating
these as separate magic numbers in each file risks them silently drifting
apart.

Sources
-------
National PM2.5 / ozone averages: EPA EJScreen 2022 national percentile
    tables — the same source already used for the EJScreen API fallback in
    src/api/ejscreen.py.
EPA NAAQS: EPA National Ambient Air Quality Standards (PM2.5 annual
    standard tightened to 9.0 ug/m3 in the 2024 rule; ozone 8-hr standard
    70 ppb, unchanged since 2015).
National unemployment / poverty: illustrative BLS / Census ACS national
    averages — see the Methodology tab/page in each deliverable for the
    caveat that state-level figures are not auto-sourced in this tool.
"""

NATIONAL_PM25 = 7.8           # ug/m3
NATIONAL_OZONE = 42.0         # ppb
EPA_NAAQS_PM25_ANNUAL = 9.0   # ug/m3, 2024 annual PM2.5 NAAQS
EPA_NAAQS_OZONE_8HR = 70.0    # ppb, 8-hr ozone NAAQS

NATIONAL_UNEMPLOYMENT_RATE = 3.8   # %
NATIONAL_POVERTY_RATE = 11.5       # %


def state_pm25_proxy(national_pm25: float, coal_pct: float, gas_pct: float) -> float:
    """Simplified state PM2.5 estimate: national average scaled by this
    grid region's fossil-generation share. Not an authoritative state
    monitor average — see Methodology for the caveat."""
    return national_pm25 * (0.85 + 0.003 * (coal_pct + gas_pct))


def state_ozone_proxy(national_ozone: float, coal_pct: float, gas_pct: float) -> float:
    """Simplified state ozone estimate, same method as state_pm25_proxy."""
    return national_ozone * (0.90 + 0.002 * (coal_pct + gas_pct))
