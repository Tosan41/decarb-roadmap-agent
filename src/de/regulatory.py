"""
German regulatory framing for deliverables (spec §2.1, §7 item 7):
heating-law path under the Gebäudemodernisierungsgesetz (GModG), dated
obligations used by the scheduler and the budget view, the EPBD minimum
energy performance standard (MEPS) assessment, and methodology references.

A building-level regulatory finding is stated only when the applicable rule,
its threshold and building evidence are all available. The modelled A+–H band
is a benchmark and is never used to infer an obligation.

Legal basis (primary sources read 30 Nov 2026 on gesetze-im-internet.de):
the Gebäudeenergiegesetz is now titled "Gebäudemodernisierungsgesetz – GModG",
last amended by Art. 4 of the law of 23 Jul 2026 (BGBl. 2026 I Nr. 226), title
change effective 29 Jul 2026. GEG §§71–73 (65% renewable heating, 30-year boiler
limit, 2044 fossil end date) are "(weggefallen)". New gas/oil/LPG heating in
existing buildings now carries rising green-fuel shares (§43); heat pumps and
district heating carry none (§42).
"""

from __future__ import annotations

from dataclasses import dataclass, field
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
_READ2 = " (read 2 Dec 2026)"
WPG_CITATION = ("WPG v. 20.12.2023 (BGBl. 2023 I Nr. 394), last amended by Art. 8 Abs. 10 "
                "G v. 23.7.2026 (BGBl. 2026 I Nr. 226)")
EPBD_CITATION = "Directive (EU) 2024/1275 of 24 April 2024 (EPBD recast)"
EPBD_GUIDANCE = ("https://data.europa.eu/eli/C/2025/6438/oj — Commission Notice C/2025/6438, "
                 "OJ C 18.12.2025, Annex 1 (restates Art. 9)")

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
        version=WPG_CITATION,
        jurisdiction="Germany (federal → municipalities)",
        effective=">100k inhabitants by 30 Jun 2026; others by 30 Jun 2028",
        status="In force (since 1 Jan 2024) — duty of the municipality, not of the owner",
        in_force=True,
        source="https://www.gesetze-im-internet.de/wpg/__4.html" + _READ2,
        verified="§4(2) Nr. 1 and Nr. 2 deadlines and the Vollzitat read on the official pages.",
    ),
    "WPG_23": RegulatoryRule(
        key="WPG_23",
        name="Wärmeplanungsgesetz §23 — adoption, publication and legal effect of the Wärmeplan",
        version=WPG_CITATION,
        jurisdiction="Germany (federal → municipalities)",
        effective="In force since 1 Jan 2024",
        status=("In force — plan is adopted and published online (§23(3)); it 'hat keine "
                "rechtliche Außenwirkung und begründet keine einklagbaren Rechte oder Pflichten' "
                "(§23(4))"),
        in_force=True,
        source="https://www.gesetze-im-internet.de/wpg/__23.html" + _READ2,
        verified="§23(3) and §23(4) read verbatim on the official page.",
    ),
    "WPG_26_27": RegulatoryRule(
        key="WPG_26_27",
        name="Wärmeplanungsgesetz §§26–27 — area designation and its effect",
        version=WPG_CITATION,
        jurisdiction="Germany (federal → municipalities)",
        effective="In force since 1 Jan 2024",
        status=("In force — designation is a separate, parcel-level decision (§26(1)); no claim "
                "to be designated (§26(2)); no obligation to use a supply type or network "
                "(§27(1))"),
        in_force=True,
        source="https://www.gesetze-im-internet.de/wpg/__26.html, __27.html" + _READ2,
        verified=("§26(1)-(2) and §27(1) read verbatim. No owner right to a network connection "
                  "found in §§4, 13, 23, 26, 27; §§28–32 (network operators) not read."),
    ),
    "EPBD_ART9": RegulatoryRule(
        key="EPBD_ART9",
        name="EPBD recast Art. 9(1) — minimum energy performance standards, non-residential",
        version=EPBD_CITATION,
        jurisdiction="European Union — binds Member States; applies to owners only through national law",
        effective="In force 28 May 2024; transposition deadline 29 May 2026 (Art. 35(1))",
        status=("EU obligation on Member States — national thresholds in kWh/(m²·a) must keep all "
                "non-residential buildings below the 16% worst-performing threshold by 2030 and "
                "the 26% threshold by 2033 (stock as of 1 Jan 2020), with exemptions under "
                "Art. 9(1) and 9(6)"),
        in_force=False,      # not directly binding on a building without national thresholds
        source=EPBD_GUIDANCE + _READ2,
        verified=("Read via the Commission's interpretative notice, which restates Art. 9; the "
                  "directive text on EUR-Lex could not be retrieved (automated access blocked). "
                  "Threshold values are national and not set in the directive."),
    ),
    "DE_MEPS_NONRES": RegulatoryRule(
        key="DE_MEPS_NONRES",
        name="German national MEPS thresholds for non-residential buildings (EPBD Art. 9 transposition)",
        version=GMODG_CITATION,
        jurisdiction="Germany (federal)",
        effective="None — no national threshold found",
        status=("NOT IN FORCE — GModG contains no threshold or renovation deadline for existing "
                "non-residential buildings; Teil 3 Abschnitt 2 (§§40–41) is '(weggefallen)'"),
        in_force=False,
        source=f"{_GII}BJNR172810020.html, {_GII}__40.html" + _READ2,
        verified=("Searched the consolidated GModG for thresholds, 2030/2033, 16%/26% and "
                  "Directive (EU) 2024/1275: none found (§§32–76 and 96–114 checked from a "
                  "summary, not line by line). EU transposition tracker could not be retrieved."),
    ),
    "GMODG_86": RegulatoryRule(
        key="GMODG_86",
        name="GModG §86 / Anlage 10 — energy efficiency classes on the Energieausweis",
        version=GMODG_CITATION,
        jurisdiction="Germany (federal)",
        effective="In force",
        status=("In force — classes A+–H apply to residential buildings only; non-residential "
                "certificates state kWh/(m²·a) and comparison values (§85(3)), no class"),
        in_force=True,
        source=f"{_GII}__86.html, {_GII}anlage_10.html" + _READ2,
        verified="§86(1), Anlage 10 title and bands, §85(2)-(3) read verbatim.",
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
    ("Benchmark band (modelled)", "A+–H bands on modelled primary energy, using the residential "
                    "scale of GModG Anlage 10. For non-residential buildings this is a benchmark "
                    "only: non-residential Energieausweise have no class (§85, §86). The band "
                    "is never used to infer a legal obligation."),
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
    ("Emission factors", "Natural gas 0.1814 kg CO₂ per billed kWh (gross, Hs; EBeV 2030 Annex 2). "
                         "UBA: grid electricity 0.380, heating oil 0.266 "
                             "kg CO₂/kWh; district heating uses the local network factor."),
    ("BEHG / ETS2", "National CO₂ price: BEHG §10 corridor €55–65/t for 2026 and 2027 (all 2026 "
                    "auctions cleared at €65). From 2028 EU ETS 2, modelled as an assumed yearly rise."),
    ("Wärmeplanungsgesetz", "Municipal heat plans: >100k inhabitants by 30 Jun 2026, others by "
                            "30 Jun 2028 (§4). Three facts are reported separately: plan "
                            "published (§23; no external legal effect), site in a designated "
                            "area (separate §26 decision; no obligation to connect, §27), and "
                            "network connection available (operator confirmation). A postcode "
                            "match only suggests the municipality; anything unverified is "
                            "modelled as a labelled scenario assumption."),
    ("EPBD recast Art. 9", "Member States must set national thresholds so that non-residential "
                           "buildings are below the 16% worst-performing threshold by 2030 and "
                           "the 26% threshold by 2033. Germany has set no such threshold in the "
                           "GModG (checked 2 Dec 2026), so no building-level MEPS finding is "
                           "made; the outputs list what must be verified instead."),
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
                            HeatingSystem.WOOD_PELLETS, HeatingSystem.ELECTRIC_RESISTANCE):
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
                              + ". The plan has no external legal effect (WPG §23(4)); only a "
                                "separate §26 decision designates an area, and it creates no "
                                "obligation to connect (WPG §27(1))."})
    # Legal basis first, then undated context, then dated steps in calendar order
    head, rest = steps[0], steps[1:]
    return ([head] + [s for s in rest if not s["year"]]
            + sorted((s for s in rest if s["year"]), key=lambda s: s["year"]))


PV_CREDIT_LABEL = "with on-site PV credit"
NO_PV_LABEL = "without PV credit"


def epc_after_lines(d: dict) -> tuple[str, str]:
    """The two after-measures EPC statements shown wherever an EPC class appears."""
    return (
        f"Benchmark band after measures: {d['epc_after']} ({PV_CREDIT_LABEL})",
        f"Benchmark band after measures: {d['epc_after_no_pv']} ({NO_PV_LABEL})",
    )


def epc_short(d: dict) -> str:
    """Compact form for tables/titles: 'F → A+ / B' (with / without PV credit)."""
    return f"{d['epc_before']} → {d['epc_after']} / {d['epc_after_no_pv']}"


NO_PV_EXPLAINER = ("The value without PV credit shows what the envelope and building systems "
                   "achieve on their own — use it for financing and due diligence.")


# ---------------------------------------------------------------------------
# EPBD minimum energy performance standards — building-level assessment
# ---------------------------------------------------------------------------

@dataclass(frozen=True)
class MepsThreshold:
    """A verified national maximum energy performance threshold (EPBD Art. 9(1)), as
    enacted in national law. Only these can support a building-level finding."""
    rule_key: str                   # key in REGULATORY_RULES (the enacted national rule)
    jurisdiction: str
    building_types: tuple           # BuildingType values covered; () = all non-residential
    metric: str                     # "primary" | "final" (kWh/(m²·a), as on the certificate)
    max_kwh_m2: float
    comply_by: int                  # year the building must be below the threshold
    version: str
    effective: date
    source: str


# Verified national thresholds. EMPTY: Germany has not set non-residential MEPS thresholds
# in the GModG (DE_MEPS_NONRES, checked 2 Dec 2026). Add an entry only from the enacted text.
NATIONAL_MEPS_THRESHOLDS: list[MepsThreshold] = []

MEPS_VERIFY, MEPS_ABOVE, MEPS_BELOW, MEPS_NOT_IN_SCOPE = (
    "verification required", "above threshold", "below threshold", "not in scope")
MEPS_NOT_ASSESSED = "not assessed"    # sites outside Germany


@dataclass
class MepsAssessment:
    status: str                     # one of the MEPS_* values
    headline: str
    benchmark: str                  # modelled intensity + benchmark band, labelled
    finding: Optional[str]          # building-level finding — only with rule + threshold + evidence
    verify: list[str] = field(default_factory=list)   # "what to verify — source"
    rule_keys: list[str] = field(default_factory=list)
    threshold: Optional[MepsThreshold] = None
    evidence: Optional[str] = None  # the certificate the finding rests on
    evidence_date: Optional[date] = None
    analysis_date: Optional[date] = None

    @property
    def is_finding(self) -> bool:
        return self.finding is not None

    def short(self) -> str:
        if self.status == MEPS_ABOVE:
            return f"Above threshold — comply by {self.threshold.comply_by}"
        if self.status == MEPS_BELOW:
            return "Below threshold"
        if self.status == MEPS_NOT_IN_SCOPE:
            return "Not in scope"
        if self.status == MEPS_NOT_ASSESSED:
            return "Not assessed"
        return "Verify — no threshold/evidence"


def benchmark_text(norm) -> str:
    """Modelled intensity and benchmark band, clearly labelled (no legal meaning)."""
    scale = ("benchmark band on the residential A+–H scale (GModG Anlage 10) — not an "
             "Energieausweis class" if norm.epc_benchmark_only else
             "modelled band on the GModG Anlage 10 scale — the issued Energieausweis governs")
    return (f"Modelled primary energy {norm.primary_eui_kwh_m2:,.0f} kWh/(m²·a), final "
            f"{norm.final_eui_kwh_m2:,.0f} kWh/(m²·a) (from metered consumption; not a certificate "
            f"value) · {scale}: {norm.epc_class}.")


def meps_assessment(b: GermanBuilding, norm, as_of: Optional[date] = None,
                    thresholds: Optional[list[MepsThreshold]] = None) -> MepsAssessment:
    """Building-level EPBD MEPS position. States a finding only when a verified national
    threshold covers the building AND its Energieausweis gives the value to compare."""
    from src.de.constants import RESIDENTIAL_TYPES
    as_of = as_of or date.today()
    thresholds = NATIONAL_MEPS_THRESHOLDS if thresholds is None else thresholds
    bench = benchmark_text(norm)
    common = dict(benchmark=bench, analysis_date=as_of)

    if b.building_type in RESIDENTIAL_TYPES:
        return MepsAssessment(
            MEPS_NOT_IN_SCOPE,
            "EPBD Art. 9(1) MEPS cover non-residential buildings; residential buildings follow a "
            "national stock-average trajectory (Art. 9(2)) with no building-level threshold.",
            finding=None, rule_keys=["EPBD_ART9"],
            verify=["Whether national law sets any building-level requirement for this residential "
                    "building — consult gesetze-im-internet.de/geg (GModG)."], **common)

    applicable = [t for t in thresholds
                  if not t.building_types or b.building_type in t.building_types]
    ev = b.epc_evidence
    actions = []
    if not applicable:
        actions.append("Whether Germany has enacted non-residential MEPS thresholds transposing "
                       "EPBD Art. 9(1) — none in the GModG as last amended 23 Jul 2026 (§§40–41 "
                       "repealed). Consult gesetze-im-internet.de/geg and the Bundesgesetzblatt.")
    if ev is None:
        actions.append("The building's Energieausweis (registration number, issue date, "
                       "primary and final energy in kWh/(m²·a)) — the certified value, not this "
                       "model, is what a threshold is checked against.")
    actions.append("Whether an exemption applies (EPBD Art. 9(6), e.g. protected buildings, "
                   "places of worship, temporary use) once national rules exist.")

    if not applicable or ev is None:
        why = ("No national threshold is in force for this building"
               if not applicable else "A national threshold exists, but the building's "
               "Energieausweis has not been provided")
        return MepsAssessment(
            MEPS_VERIFY,
            f"EPBD MEPS: no building-level finding. {why}; the modelled benchmark band does not "
            "show whether the building falls in the worst-performing 16% / 26% of the national "
            "stock.",
            finding=None, verify=actions,
            rule_keys=["EPBD_ART9", "DE_MEPS_NONRES", "GMODG_86"],
            threshold=applicable[0] if applicable else None, **common)

    t = applicable[0]
    value = ev.value(t.metric)
    evidence = (f"Energieausweis {ev.certificate_id} ({ev.kind}, issued {ev.issued:%d %b %Y}): "
                + (f"{t.metric} energy {value:,.0f} kWh/(m²·a)" if value is not None
                   else f"no {t.metric}-energy value"))
    if value is None:
        return MepsAssessment(
            MEPS_VERIFY, f"EPBD MEPS: the certificate does not state the {t.metric}-energy value "
            "the national threshold uses.", finding=None,
            verify=[f"The {t.metric}-energy value in kWh/(m²·a) from the Energieausweis."],
            rule_keys=[t.rule_key], threshold=t, evidence=evidence, evidence_date=ev.issued,
            **common)
    above = value > t.max_kwh_m2
    finding = (f"{evidence} is {'above' if above else 'at or below'} the national threshold of "
               f"{t.max_kwh_m2:,.0f} kWh/(m²·a) ({t.version}, effective {t.effective:%d %b %Y}; "
               f"{t.source})"
               + (f" — the building must be brought below it by {t.comply_by}, unless exempt."
                  if above else "."))
    return MepsAssessment(
        MEPS_ABOVE if above else MEPS_BELOW,
        f"EPBD MEPS ({t.jurisdiction}): {'above' if above else 'below'} the {t.comply_by} "
        "threshold on the building's certificate.",
        finding=finding, verify=[] if not above else [
            "Whether an exemption applies (EPBD Art. 9(6) categories as transposed)."],
        rule_keys=[t.rule_key], threshold=t, evidence=evidence, evidence_date=ev.issued, **common)
