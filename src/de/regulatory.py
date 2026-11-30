"""
German regulatory framing for deliverables (spec §2.1, §7 item 7):
GEG §71 compliance path, EPBD MEPS exposure, and methodology references.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date
from typing import Optional

from src.de.models import GermanBuilding, HeatingSystem, NON_CONDENSING_BOILERS
from src.de.waermeplan import WaermeplanResult

# GEG §72(4): no fossil-fuelled boiler operation after 31 Dec 2044.
FOSSIL_HEATING_END_YEAR = 2045
# GEG §72(1)–(3): constant-temperature boilers must be replaced after 30 years.
BOILER_MAX_AGE_YEARS = 30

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


REGULATORY_RULES: dict[str, RegulatoryRule] = {
    "GEG_72": RegulatoryRule(
        key="GEG_72",
        name="GEG §72(1) — 30-year operating limit for constant-temperature boilers",
        version="GEG 2024 → Gebäudemodernisierungsgesetz (GModG)",
        jurisdiction="Germany (federal)",
        effective="Repealed 2026 (secondary sources: 29 Jul 2026)",
        status="REPEALED — marked '(weggefallen)' in the official consolidated text",
        in_force=False,
        source="https://www.gesetze-im-internet.de/geg/__72.html (read 30 Nov 2026)",
        verified=("Official text shows '§ 72 (weggefallen)' under the title GModG. Amending "
                  "BGBl citation and exact effective date NOT confirmed on a primary source."),
    ),
    "GEG_71": RegulatoryRule(
        key="GEG_71",
        name="GEG §71 — 65% renewable heating requirement",
        version="GEG 2024 → Gebäudemodernisierungsgesetz (GModG)",
        jurisdiction="Germany (federal)",
        effective="Repealed 2026 (secondary sources: 29 Jul 2026)",
        status="REPEALED — marked '(weggefallen)' in the official consolidated text",
        in_force=False,
        source="https://www.gesetze-im-internet.de/geg/__71.html (read 30 Nov 2026)",
        verified=("Official text shows '§ 71 (weggefallen)'. The roadmap's §71 compliance path "
                  "has not yet been updated — pending review."),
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
                "Gebaeudehuelle/gebaeudehuelle_node.html (read 30 Nov 2026)"),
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
                "Heizungsoptimierung/heizungsoptimierung_node.html (read 30 Nov 2026)"),
        verified=("€30,000 minimum and 'amount above' rule confirmed on BAFA pages. Multi-unit "
                  "thresholds and calendar-year aggregation are not modelled (applied per measure)."),
    ),
}


_GENERATOR_COMPLIANCE = {
    "ECM-DE-H06": ("§71c", "an electric heat pump is deemed to meet the 65% renewable "
                           "requirement on its own."),
    "ECM-DE-H07": ("§71h", "a heat pump hybrid meets §71 when the heat pump covers the "
                           "required share of annual heat demand (modelled at 70%)."),
    "ECM-DE-H08": ("§71b", "connecting to a heat network is deemed compliant; the network "
                           "operator carries the decarbonisation obligation."),
    "ECM-DE-H05": ("§71(9), §71k", "a new gas boiler is only a bridge: before §71 applies it "
                                   "must burn 15% biomethane/H₂ from 2029, 30% from 2035 and 60% "
                                   "from 2040; afterwards only in a designated hydrogen network "
                                   "area under §71k conditions."),
}

METHODOLOGY_REFERENCES = [
    ("DIN V 18599", "Energy balance of buildings — final/primary energy, end-use split, "
                    "reference climate (Potsdam) and climate zones."),
    ("EPC classes", "A+–H bands on primary energy per the locale spec. For non-residential "
                    "buildings these are for benchmarking only: German non-residential "
                    "Energieausweise do not use letter classes (GEG Anlage 10 applies to "
                    "residential buildings)."),
    ("DIN EN 15232 / ISO 52120-1", "Building automation efficiency classes A–D used for "
                                   "measures A01/A02."),
    ("DIN EN 16247-1", "Energy audit requirements. This roadmap is structured to satisfy "
                       "DIN EN 16247-1 for the Energieauditpflicht (EU EED Art. 8; companies "
                       ">250 employees or >€50M turnover, every 4 years, or ISO 50001)."),
    ("GEG 2024", "Building Energy Act: §47/§48 envelope requirements, §60b/§60c heating "
                 "optimisation, §71 65% renewable heating, §72 boiler phase-out, Anlage 4 "
                 "primary energy factors."),
    ("BEG EM", "Federal funding for individual measures (BAFA/KfW): 15% envelope & system "
               "technology, +5% iSFP bonus, heat pumps 30% base + bonuses, max 70%."),
    ("UBA emission factors", "Grid electricity 0.380, natural gas 0.201, heating oil 0.266 "
                             "kg CO₂/kWh; district heating uses the local network factor."),
    ("BEHG / ETS2", "National CO₂ price €55/t in 2026, escalated per year in the financial "
                    "model."),
    ("Wärmeplanungsgesetz", "Municipal heat plans: >100k inhabitants by 30 Jun 2026, others by "
                            "30 Jun 2028; the designated pathway drives the heating measure."),
    ("EPBD recast", "MEPS: worst-performing 16% of non-residential buildings renovated by 2030, "
                    "26% by 2033."),
]


def geg71_compliance_path(
    b: GermanBuilding,
    heat_generator: Optional[str],
    generator_year: Optional[int],
    wp: WaermeplanResult,
    as_of: Optional[date] = None,
) -> list[dict]:
    """Ordered steps: what GEG §71/§72 require of this building and how the roadmap meets it."""
    as_of = as_of or date.today()
    steps: list[dict] = []

    if wp.geg71_in_effect:
        steps.append({"year": wp.geg71_effective.year, "ref": "GEG §71(8)",
                      "text": f"65% renewable rule in force here since {wp.geg71_effective:%d %b %Y}: "
                              "any newly installed heating system must comply."})
    elif wp.geg71_effective:
        steps.append({"year": wp.geg71_effective.year, "ref": "GEG §71(8)",
                      "text": f"65% renewable rule applies from {wp.geg71_effective:%d %b %Y} "
                              "(earlier if the municipality designates the area)."})
    else:
        steps.append({"year": None, "ref": "GEG §71(8)",
                      "text": "Effective date depends on municipality size (1 Jul 2026 for "
                              ">100k inhabitants, otherwise 1 Jul 2028)."})

    if b.heating_system in NON_CONDENSING_BOILERS:
        installed = as_of.year - b.boiler_age_years
        replace_by = installed + BOILER_MAX_AGE_YEARS
        if replace_by <= as_of.year:
            steps.append({"year": as_of.year, "ref": "GEG §72(1)",
                          "text": f"Existing constant-temperature boiler (installed ~{installed}) "
                                  "exceeds 30 years — operating ban applies unless it is a "
                                  "low-temperature boiler. Replace now."})
        else:
            steps.append({"year": replace_by, "ref": "GEG §72(1)",
                          "text": f"Existing boiler reaches 30 years in {replace_by}; a "
                                  "constant-temperature boiler must be replaced by then."})

    if b.heating_system in (HeatingSystem.HEAT_PUMP, HeatingSystem.DISTRICT_HEATING,
                            HeatingSystem.WOOD_PELLETS):
        steps.append({"year": None, "ref": "GEG §71",
                      "text": f"Current system ({b.heating_system.value}) already meets the "
                              "65% renewable requirement."})
    elif heat_generator in _GENERATOR_COMPLIANCE:
        ref, why = _GENERATOR_COMPLIANCE[heat_generator]
        steps.append({"year": generator_year, "ref": f"GEG {ref}",
                      "text": f"Roadmap replaces the boiler with {heat_generator[7:]} in "
                              f"{generator_year}: {why}"})
    else:
        steps.append({"year": None, "ref": "GEG §71",
                      "text": "No heating replacement in this roadmap. When the boiler is "
                              "replaced, the new system must meet §71 — plan the heat pump or "
                              "district heating connection per the Wärmeplan."})

    if b.heating_system not in (HeatingSystem.HEAT_PUMP, HeatingSystem.DISTRICT_HEATING,
                                HeatingSystem.WOOD_PELLETS) and heat_generator in (None, "ECM-DE-H05", "ECM-DE-H07"):
        steps.append({"year": FOSSIL_HEATING_END_YEAR, "ref": "GEG §72(4)",
                      "text": "No fossil-fuelled boiler operation after 31 Dec 2044 — the "
                              "remaining gas/oil share must be replaced before then."})
    # Chronological; undated context steps keep their place at the front/back
    return sorted(steps, key=lambda s: (s["year"] is None and steps.index(s) > 0,
                                        s["year"] or 0))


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
