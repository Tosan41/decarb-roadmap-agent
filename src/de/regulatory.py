"""
German regulatory framing for deliverables (spec §2.1, §7 item 7):
heating-law path under the Gebäudemodernisierungsgesetz (GModG), dated
obligations used by the scheduler and the budget view, EPBD MEPS exposure,
and methodology references.

Legal basis (primary sources read 30 Nov 2026 on gesetze-im-internet.de):
the Gebäudeenergiegesetz is now titled "Gebäudemodernisierungsgesetz – GModG",
last amended by Art. 4 of the law of 23 Jul 2026 (BGBl. 2026 I Nr. 226), title
change effective 29 Jul 2026. GEG §§71–73 (65% renewable heating, 30-year boiler
limit, 2044 fossil end date) are "(weggefallen)". New gas/oil/LPG heating in
existing buildings now carries rising green-fuel shares (§43); heat pumps and
district heating carry none (§42).
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date
from typing import Optional

from src.de.models import FOSSIL_BOILERS, GermanBuilding, HeatingSystem
from src.de.waermeplan import WaermeplanResult

GMODG_CITATION = "GModG, last amended by Art. 4 G v. 23.7.2026 (BGBl. 2026 I Nr. 226)"
GMODG_EFFECTIVE = date(2026, 7, 29)
# §43(1): minimum share of heat from biomethane / bio-oil / biogenic LPG / hydrogen for
# gas-, oil- or LPG-fired systems newly installed in existing buildings after 29 Jul 2026
GREEN_FUEL_SHARES = {2029: 10, 2030: 15, 2035: 30, 2040: 60}
# §60b(1): inspection + optimisation of water-based heating (not heat pumps) in buildings
# with ≥6 dwellings / independent units; pre-Oct-2009 systems by 30 Sep 2027, later
# systems within one year after 15 years of operation.
INSPECTION_MIN_UNITS = 6
INSPECTION_LEGACY_DEADLINE = date(2027, 9, 30)
INSPECTION_AFTER_YEARS = 15
# Not a legal limit: typical service life of a gas/oil boiler (VDI 2067 order of
# magnitude, Veridis assumption) — used only to flag breakdown risk.
BOILER_TYPICAL_LIFE_YEARS = 20

INSPECTION_ECM = "ECM-DE-H04"     # Heizungsprüfung und -optimierung


@dataclass(frozen=True)
class RegulatoryRule:
    """Provenance of a rule the outputs rely on. ``in_force`` decides whether a
    deadline derived from it is treated as binding (e.g. 'Urgent — Outside Budget')."""
    key: str
    name: str
    version: str
    jurisdiction: str
    effective: str
    status: str
    in_force: bool
    source: str
    verified: str        # what was confirmed on the primary source, and what was not


_GII = "https://www.gesetze-im-internet.de/geg/"
_READ = " (read 30 Nov 2026)"

REGULATORY_RULES: dict[str, RegulatoryRule] = {
    "GEG_72": RegulatoryRule(
        key="GEG_72",
        name="Former GEG §72 — 30-year boiler limit and 2044 fossil end date",
        version=GMODG_CITATION,
        jurisdiction="Germany (federal)",
        effective="Repealed with effect from 29 Jul 2026",
        status="REPEALED — '§ 72 (weggefallen)'",
        in_force=False,
        source=f"{_GII}__72.html{_READ}",
        verified=("§72 shown as '(weggefallen)'; amending law G v. 23.7.2026, BGBl. 2026 I Nr. 226 "
                  "(Stand line of the consolidated text). No age limit or fixed end year for "
                  "existing boilers found in §§42–46, 60b, 60c. §§110–111 (transitional rules) "
                  "not read."),
    ),
    "GEG_71": RegulatoryRule(
        key="GEG_71",
        name="Former GEG §71–§71p — 65% renewable heating requirement",
        version=GMODG_CITATION,
        jurisdiction="Germany (federal)",
        effective="Repealed with effect from 29 Jul 2026",
        status="REPEALED — '§ 71 (weggefallen)'; §71a–§71k no longer published",
        in_force=False,
        source=f"{_GII}__71.html{_READ}",
        verified=("§71 '(weggefallen)'; §71a/b/e/h/k pages return 404 and are absent from the "
                  "table of contents (inferred repealed)."),
    ),
    "GMODG_43": RegulatoryRule(
        key="GMODG_43",
        name="GModG §43 — green-fuel shares for new gas/oil/LPG heating in existing buildings",
        version=GMODG_CITATION,
        jurisdiction="Germany (federal)",
        effective="Installations after 29 Jul 2026; shares from 1 Jan 2029",
        status="In force — 10% from 2029, 15% 2030, 30% 2035, 60% 2040",
        in_force=True,
        source=f"{_GII}__43.html{_READ}",
        verified=("Shares, eligible fuels (biomethane, bio-oil, biogenic LPG, hydrogen and "
                  "derivatives), solar/heat-recovery alternatives 2029–2034 and the hybrid rule "
                  "(§43(5): heat pump ≥30% of peak boiler output, 40% bivalent-alternative) read "
                  "on the official page."),
    ),
    "GMODG_42A": RegulatoryRule(
        key="GMODG_42A",
        name="GModG §42a — green gas / green heating oil quota for fuel suppliers",
        version=GMODG_CITATION,
        jurisdiction="Germany (federal)",
        effective="Separate law to be submitted by 1 Dec 2026",
        status="PROPOSAL — quota law not yet confirmed; target fully climate-neutral fuels from 2045",
        in_force=False,
        source=f"{_GII}__42a.html{_READ}",
        verified="§42a text read; the implementing quota law and its percentages are not known.",
    ),
    "GMODG_60B": RegulatoryRule(
        key="GMODG_60B",
        name="GModG §60b — inspection and optimisation of older heating systems",
        version=GMODG_CITATION,
        jurisdiction="Germany (federal)",
        effective="In force since 1 Oct 2024",
        status=("In force — water-based heating (not heat pumps) in buildings with ≥6 dwellings/"
                "units; systems installed before 1 Oct 2009 by 30 Sep 2027"),
        in_force=True,
        source=f"{_GII}__60b.html{_READ}",
        verified=("Scope, deadlines, content and §60b(7) exemptions (e.g. building automation "
                  "under §56, energy-performance contracts) read on the official page. The "
                  "exemptions are not modelled."),
    ),
    "WPG_4": RegulatoryRule(
        key="WPG_4",
        name="Wärmeplanungsgesetz §4 — municipal heat-plan deadlines",
        version="WPG (consolidated text; last amendment date not confirmed)",
        jurisdiction="Germany (federal → municipalities)",
        effective=">100k inhabitants by 30 Jun 2026; others by 30 Jun 2028",
        status=("In force — a designation creates no obligation for owners to use a heat "
                "supply type (WPG §27(1))"),
        in_force=True,
        source="https://www.gesetze-im-internet.de/wpg/__4.html, __27.html" + _READ,
        verified="Deadlines (§4(2)) and §27(1) read on the official pages.",
    ),
    "BEG_EM": RegulatoryRule(
        key="BEG_EM",
        name="BEG EM — envelope / heating optimisation base rate 15%",
        version="BEG EM regime for applications from 21 Jul 2026",
        jurisdiction="Germany (federal funding programme, BAFA/KfW)",
        effective="21 Jul 2026 (applications up to 20 Jul 2026: Richtlinie of 21 Dec 2023)",
        status="In force — grant estimates only, eligibility to be verified",
        in_force=True,
        source=("https://www.bafa.de/DE/Energie/Effiziente_Gebaeude/Sanierung_Wohngebaeude/"
                "Gebaeudehuelle/gebaeudehuelle_node.html" + _READ),
        verified=("15% base rate for envelope and heating optimisation confirmed on BAFA pages. "
                  "Heat pump 30% base read on BAFA page; a cut to 15% (+15% EU-origin bonus) is "
                  "announced for ~Q1 2027 (PROPOSAL, not modelled). Name/date of the current "
                  "Richtlinie NOT confirmed. Eligible-cost caps not modelled."),
    ),
    "ISFP_BONUS": RegulatoryRule(
        key="ISFP_BONUS",
        name="BEG EM iSFP bonus (+5 percentage points)",
        version="BEG EM regime for applications from 21 Jul 2026",
        jurisdiction="Germany (federal funding programme, BAFA)",
        effective="21 Jul 2026",
        status="In force — only on eligible cost above €30,000 (single-unit building)",
        in_force=True,
        source=("https://www.bafa.de/DE/Energie/Effiziente_Gebaeude/Sanierung_Wohngebaeude/"
                "Heizungsoptimierung/heizungsoptimierung_node.html" + _READ),
        verified=("€30,000 minimum and 'amount above' rule confirmed on BAFA pages. Multi-unit "
                  "thresholds and calendar-year aggregation are not modelled (applied per measure)."),
    ),
}


def _green_fuel_text() -> str:
    return ", ".join(f"{p}% from {y}" for y, p in GREEN_FUEL_SHARES.items())


_GENERATOR_COMPLIANCE = {
    "ECM-DE-H06": ("§42(2)", "an electric heat pump is a permitted option and carries no "
                             "green-fuel quota."),
    "ECM-DE-H07": ("§43(5)", "a heat pump hybrid is deemed compliant when the heat pump delivers "
                             "at least 30% of the peak boiler's output at part-load point A (40% "
                             "for bivalent-alternative operation) — verify the sizing; the model "
                             "assumes the heat pump covers 70% of annual heat."),
    "ECM-DE-H08": ("§42(2)", "a district heating connection (Hausübergabestation) is a permitted "
                             "option; no green-fuel quota applies to the owner."),
    "ECM-DE-H05": ("§43(1)", "a new gas boiler installed after 29 Jul 2026 must draw a rising "
                             f"share of its heat from biomethane, bio-oil or hydrogen "
                             f"({_green_fuel_text()}) — a fuel-cost risk to price in."),
}

METHODOLOGY_REFERENCES = [
    ("DIN V 18599", "Energy balance of buildings — final/primary energy, end-use split, "
                    "reference climate (Potsdam) and climate zones."),
    ("EPC classes", "A+–H bands on primary energy per the locale spec. For non-residential "
                    "buildings these are for benchmarking only: German non-residential "
                    "Energieausweise do not use letter classes."),
    ("DIN EN 15232 / ISO 52120-1", "Building automation efficiency classes A–D used for "
                                   "measures A01/A02."),
    ("DIN EN 16247-1", "Energy audit requirements. This roadmap is structured to satisfy "
                       "DIN EN 16247-1 for the Energieauditpflicht (EU EED Art. 8; companies "
                       ">250 employees or >€50M turnover, every 4 years, or ISO 50001)."),
    ("GModG (formerly GEG)", "Gebäudemodernisierungsgesetz, last amended 23 Jul 2026 (BGBl. 2026 "
                             "I Nr. 226; in effect 29 Jul 2026): §§71–73 GEG (65% rule, 30-year "
                             "boiler limit, 2044 end date) repealed; §43 green-fuel shares for new "
                             "gas/oil heating (10% 2029 → 60% 2040); §60b/§60c heating inspection "
                             "and hydraulic balancing (≥6 units)."),
    ("BEG EM", "Federal funding for individual measures (BAFA/KfW), applications from 21 Jul "
               "2026: 15% envelope & heating optimisation, +5% iSFP bonus only above €30,000 "
               "eligible cost, heat pumps 30% base + bonuses, max 70%."),
    ("UBA emission factors", "Grid electricity 0.380, natural gas 0.201, heating oil 0.266 "
                             "kg CO₂/kWh; district heating uses the local network factor."),
    ("BEHG / ETS2", "National CO₂ price €55/t in 2026, escalated per year in the financial "
                    "model."),
    ("Wärmeplanungsgesetz", "Municipal heat plans: >100k inhabitants by 30 Jun 2026, others by "
                            "30 Jun 2028. A designation creates no obligation for owners (WPG "
                            "§27); the roadmap uses it to choose the heating pathway."),
    ("EPBD recast", "MEPS: worst-performing 16% of non-residential buildings renovated by 2030, "
                    "26% by 2033."),
]


# ---------------------------------------------------------------------------
# Dated obligations (used for scheduling and the budget view's urgency flag)
# ---------------------------------------------------------------------------

def boiler_install_year(b: GermanBuilding, as_of: date) -> int:
    return as_of.year - b.boiler_age_years


def inspection_applies(b: GermanBuilding) -> Optional[bool]:
    """GModG §60b scope: water-based (non-heat-pump) heating, ≥6 dwellings/units.
    None when the number of units is unknown."""
    if b.heating_system not in FOSSIL_BOILERS | {HeatingSystem.WOOD_PELLETS}:
        return False
    if b.num_units is None:
        return None
    return b.num_units >= INSPECTION_MIN_UNITS


def inspection_deadline(b: GermanBuilding, as_of: date) -> Optional[int]:
    """Calendar year by which §60b inspection + optimisation is due (None if not applicable)."""
    if not inspection_applies(b):
        return None
    installed = boiler_install_year(b, as_of)
    if installed <= 2009:            # installed before 1 Oct 2009 (age-based, approximate)
        due = INSPECTION_LEGACY_DEADLINE.year
    else:
        due = installed + INSPECTION_AFTER_YEARS + 1
    return max(due, as_of.year)


def legal_deadlines(b: GermanBuilding, selected: set[str], as_of: date) -> dict[str, dict]:
    """ecm_id → {"year", "rule"} for measures with a dated legal obligation."""
    out = {}
    due = inspection_deadline(b, as_of)
    if due is not None and INSPECTION_ECM in selected:
        out[INSPECTION_ECM] = {"year": due, "rule": "GMODG_60B"}
    return out


# ---------------------------------------------------------------------------
# Heating-law path
# ---------------------------------------------------------------------------

def heating_law_path(
    b: GermanBuilding,
    heat_generator: Optional[str],
    generator_year: Optional[int],
    wp: WaermeplanResult,
    as_of: Optional[date] = None,
) -> list[dict]:
    """Ordered steps: what the GModG requires of this building and how the roadmap meets it."""
    as_of = as_of or date.today()
    steps: list[dict] = [{
        "year": GMODG_EFFECTIVE.year, "ref": "GModG (BGBl. 2026 I Nr. 226)",
        "text": "Since 29 Jul 2026 the former GEG §§71–73 are repealed: no 65% renewable-heat "
                "requirement, no 30-year boiler operating limit and no 2044 end date for fossil "
                "boilers. The existing system may keep operating.",
    }]
    fossil = b.heating_system in FOSSIL_BOILERS

    if fossil:
        installed = boiler_install_year(b, as_of)
        if b.boiler_age_years >= BOILER_TYPICAL_LIFE_YEARS:
            steps.append({"year": None, "ref": "Boiler age",
                          "text": f"Boiler installed ~{installed} ({b.boiler_age_years} years) — "
                                  f"beyond a typical {BOILER_TYPICAL_LIFE_YEARS}-year service life "
                                  "(Veridis assumption, not a legal limit). Failure risk rises; "
                                  "plan the replacement rather than wait for a breakdown."})

    due = inspection_deadline(b, as_of)
    applies = inspection_applies(b)
    if due is not None:
        steps.append({"year": due, "ref": "GModG §60b",
                      "text": f"Heating inspection and optimisation due by {due} "
                              + ("(30 Sep 2027 for systems installed before Oct 2009)"
                                 if due == INSPECTION_LEGACY_DEADLINE.year else
                                 "(within a year after 15 years of operation)")
                              + "; the roadmap covers it with H04. Exemptions under §60b(7) "
                                "(e.g. building automation per §56) are not checked."})
    elif applies is None:
        steps.append({"year": None, "ref": "GModG §60b",
                      "text": "Inspection and optimisation duty applies if the building has 6 or "
                              "more dwellings/units — enter the number of units to check."})

    if b.heating_system in (HeatingSystem.HEAT_PUMP, HeatingSystem.DISTRICT_HEATING,
                            HeatingSystem.WOOD_PELLETS):
        steps.append({"year": None, "ref": "GModG §42",
                      "text": f"Current system ({b.heating_system.value}) carries no green-fuel "
                              "quota."})
    elif heat_generator in _GENERATOR_COMPLIANCE:
        ref, why = _GENERATOR_COMPLIANCE[heat_generator]
        steps.append({"year": generator_year, "ref": f"GModG {ref}",
                      "text": f"Roadmap replaces the boiler with {heat_generator[7:]} in "
                              f"{generator_year}: {why}"})
    else:
        steps.append({"year": None, "ref": "GModG §43",
                      "text": "No heating replacement in this roadmap. If the boiler is replaced "
                              "with gas, oil or LPG, the new system must draw "
                              f"{_green_fuel_text()} of its heat from green fuels; a heat pump or "
                              "district heating carries no quota."})

    if fossil and heat_generator in (None, "ECM-DE-H05", "ECM-DE-H07"):
        steps.append({"year": None, "ref": "GModG §42a (proposal)",
                      "text": "A green-gas / green-heating-oil quota for fuel suppliers is to be "
                              "legislated (bill due by 1 Dec 2026), aiming at fully "
                              "climate-neutral gas and oil from 2045 — expect rising fuel costs "
                              "for the remaining fossil share."})

    if wp.deadline:
        steps.append({"year": wp.deadline.year, "ref": "WPG §4",
                      "text": f"Municipal heat plan due {wp.deadline:%d %b %Y}"
                              + (" (deadline passed)" if wp.plan_due_passed else "")
                              + ". A designation creates no obligation to connect (WPG §27) — "
                                "use it to choose the heating pathway."})
    # Legal basis first, then undated context, then dated steps in calendar order
    head, rest = steps[0], steps[1:]
    return ([head] + [s for s in rest if not s["year"]]
            + sorted((s for s in rest if s["year"]), key=lambda s: s["year"]))


PV_CREDIT_LABEL = "with on-site PV credit"
NO_PV_LABEL = "without PV credit"


def epc_after_lines(d: dict) -> tuple[str, str]:
    """The two after-measures EPC statements shown wherever an EPC class appears."""
    return (
        f"EPC after measures: {d['epc_after']} ({PV_CREDIT_LABEL})",
        f"EPC after measures: {d['epc_after_no_pv']} ({NO_PV_LABEL})",
    )


def epc_short(d: dict) -> str:
    """Compact form for tables/titles: 'F → A+ / B' (with / without PV credit)."""
    return f"{d['epc_before']} → {d['epc_after']} / {d['epc_after_no_pv']}"


NO_PV_EXPLAINER = ("The value without PV credit shows what the envelope and building systems "
                   "achieve on their own — use it for financing and due diligence.")


def meps_exposure(epc_class: str) -> str:
    """Plain-language EPBD MEPS exposure from the EPC class."""
    if epc_class in ("G", "H"):
        return ("Likely within the worst-performing 16% of non-residential stock — EPBD MEPS "
                "renovation required by 2030.")
    if epc_class == "F":
        return ("Likely within the worst-performing 26% — EPBD MEPS renovation required by "
                "2033.")
    return "Outside the MEPS worst-performing bands at current performance."
