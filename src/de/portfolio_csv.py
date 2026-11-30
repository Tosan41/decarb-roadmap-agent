"""
German portfolio CSV → list[GermanBuilding].

Accepts what German users actually export: Excel "CSV (Trennzeichen-getrennt)"
files are semicolon-delimited with decimal commas ("0,28", "165.000") and
often Windows-1252 encoded. Plain comma-delimited UTF-8 files work too.

Every problem is reported per row and column instead of skipping rows
silently, so the user can fix the file.
"""

from __future__ import annotations

import csv
import io
from dataclasses import dataclass

from src.de.climate import plz_to_din_zone
from src.de.constants import BUILDING_TYPE_DE
from src.de.models import AutomationClass, GermanBuilding, HeatingSystem, WaermeplanPathway
from src.models import BudgetTier, BuildingType

REQUIRED = ["name", "type", "plz", "area_m2", "elec_kwh", "heating_system"]
OPTIONAL = [
    "heating_kwh", "city", "din_zone", "floors", "year_built", "elec_rate", "fuel_rate",
    "dh_rate", "dh_ef", "dh_available", "flow_temp", "boiler_age", "hydraulic_balancing",
    "facade_insulated", "windows", "roof_insulated", "unheated_basement", "ventilation",
    "cooling", "cooling_age", "led", "automation", "pv", "solar_thermal", "isfp",
    "owner_occupied", "income_bonus", "hp_efficiency_bonus", "waermeplan", "population",
    "units",
]

_TYPES: dict[str, BuildingType] = {}
for _bt in BuildingType:
    _TYPES[_bt.value.lower()] = _bt
    _TYPES[_bt.name.lower()] = _bt
    if _bt in BUILDING_TYPE_DE:
        for _alias in BUILDING_TYPE_DE[_bt].lower().split(" / "):
            _TYPES[_alias.strip()] = _bt

_HEATING = {
    "gas_boiler": HeatingSystem.GAS_BOILER, "gas": HeatingSystem.GAS_BOILER,
    "gaskessel": HeatingSystem.GAS_BOILER,
    "gas_condensing": HeatingSystem.GAS_CONDENSING, "brennwert": HeatingSystem.GAS_CONDENSING,
    "gas-brennwert": HeatingSystem.GAS_CONDENSING,
    "oil": HeatingSystem.OIL_BOILER, "oil_boiler": HeatingSystem.OIL_BOILER,
    "öl": HeatingSystem.OIL_BOILER, "heizöl": HeatingSystem.OIL_BOILER,
    "ölkessel": HeatingSystem.OIL_BOILER,
    "lpg": HeatingSystem.LPG_BOILER, "flüssiggas": HeatingSystem.LPG_BOILER,
    "pellets": HeatingSystem.WOOD_PELLETS, "pellet": HeatingSystem.WOOD_PELLETS,
    "district_heating": HeatingSystem.DISTRICT_HEATING, "fernwärme": HeatingSystem.DISTRICT_HEATING,
    "heat_pump": HeatingSystem.HEAT_PUMP, "wärmepumpe": HeatingSystem.HEAT_PUMP,
}
_PATHWAY = {
    "heat_pump": WaermeplanPathway.HEAT_PUMP, "wärmepumpe": WaermeplanPathway.HEAT_PUMP,
    "district_heating": WaermeplanPathway.DISTRICT_HEATING,
    "fernwärme": WaermeplanPathway.DISTRICT_HEATING,
    "hydrogen": WaermeplanPathway.HYDROGEN, "wasserstoff": WaermeplanPathway.HYDROGEN,
    "unknown": WaermeplanPathway.UNKNOWN, "": WaermeplanPathway.UNKNOWN,
}
_VENT = {"none": (False, False), "keine": (False, False), "mechanical": (True, False),
         "heat_recovery": (True, True), "wrg": (True, True)}
_TRUE = {"true", "yes", "y", "1", "ja", "j", "x"}
_FALSE = {"false", "no", "n", "0", "nein", ""}


@dataclass
class RowError:
    row: int          # spreadsheet row number (header = 1)
    column: str
    message: str

    def __str__(self) -> str:
        return f"Row {self.row}, {self.column}: {self.message}"


@dataclass
class ParseResult:
    buildings: list[GermanBuilding]
    errors: list[RowError]
    warnings: list[str]
    decimal_comma: bool


def _decode(data: bytes) -> str:
    for enc in ("utf-8-sig", "cp1252"):
        try:
            return data.decode(enc)
        except UnicodeDecodeError:
            continue
    return data.decode("latin-1")


def _number(raw: str, decimal_comma: bool) -> float:
    v = raw.strip().replace(" ", "").replace(" ", "")
    if decimal_comma:
        v = v.replace(".", "").replace(",", ".")
    else:
        v = v.replace(",", "")
    return float(v)


class _Row:
    """Typed accessors that record errors instead of raising."""

    def __init__(self, raw: dict, rownum: int, decimal_comma: bool, errors: list[RowError]):
        self.raw = {k: (v or "").strip() for k, v in raw.items() if k}
        self.n, self.dc, self.errors = rownum, decimal_comma, errors

    def _err(self, col: str, msg: str) -> None:
        self.errors.append(RowError(self.n, col, msg))

    def text(self, col: str, default: str = "") -> str:
        return self.raw.get(col, "") or default

    def num(self, col: str, default=None, lo=None, hi=None, integer=False):
        v = self.raw.get(col, "")
        if v == "":
            if default is None:
                self._err(col, "required value is missing")
            return default
        try:
            x = _number(v, self.dc)
        except ValueError:
            self._err(col, f"'{v}' is not a number")
            return default
        if lo is not None and x < lo:
            self._err(col, f"{v} must be at least {lo:g}")
            return default
        if hi is not None and x > hi:
            self._err(col, f"{v} must be at most {hi:g}")
            return default
        return int(round(x)) if integer else x

    def flag(self, col: str, default: bool = False) -> bool:
        v = self.raw.get(col, "").lower()
        if v in _TRUE:
            return True
        if v in _FALSE:
            return default if v == "" else False
        self._err(col, f"'{self.raw[col]}' is not yes/no")
        return default

    def choice(self, col: str, mapping: dict, default=None, hint: str = ""):
        v = self.raw.get(col, "").lower()
        if v in mapping:
            return mapping[v]
        if v == "" and default is not None:
            return default
        self._err(col, f"'{self.raw.get(col, '')}' is not recognised"
                       + (f" — use one of: {hint}" if hint else ""))
        return default


def parse_german_portfolio_csv(data: bytes | str, budget_tier: BudgetTier = BudgetTier.MODERATE) -> ParseResult:
    text = data if isinstance(data, str) else _decode(data)
    first = text.splitlines()[0] if text.strip() else ""
    delimiter = ";" if first.count(";") > first.count(",") else ","
    decimal_comma = delimiter == ";"

    reader = csv.DictReader(io.StringIO(text), delimiter=delimiter)
    if not reader.fieldnames:
        return ParseResult([], [RowError(1, "header", "file is empty")], [], decimal_comma)
    reader.fieldnames = [(h or "").strip().lower() for h in reader.fieldnames]

    errors: list[RowError] = []
    warnings: list[str] = []
    missing = [c for c in REQUIRED if c not in reader.fieldnames]
    if missing:
        errors.append(RowError(1, "header", "missing required column(s): " + ", ".join(missing)))
        return ParseResult([], errors, warnings, decimal_comma)
    unknown = [c for c in reader.fieldnames if c and c not in REQUIRED + OPTIONAL]
    if unknown:
        warnings.append("Ignored unknown column(s): " + ", ".join(unknown))

    buildings: list[GermanBuilding] = []
    seen: set[str] = set()
    for rownum, raw in enumerate(reader, start=2):
        if not any((v or "").strip() for v in raw.values()):
            continue                                   # blank line
        before = len(errors)
        r = _Row(raw, rownum, decimal_comma, errors)

        name = r.text("name")
        if not name:
            r._err("name", "required value is missing")
        elif name.lower() in seen:
            r._err("name", f"duplicate building name '{name}'")
        btype = r.choice("type", _TYPES, hint=", ".join(bt.name.lower() for bt in BuildingType))
        plz = r.text("plz").zfill(5) if r.text("plz").isdigit() else r.text("plz")
        zone = None
        if r.text("din_zone"):
            zone = r.num("din_zone", lo=1, hi=15, integer=True)
        else:
            try:
                zone = plz_to_din_zone(plz)[0]
            except ValueError as e:
                r._err("plz", str(e))
        heat = r.choice("heating_system", _HEATING,
                        hint="gas_boiler, gas_condensing, oil, lpg, pellets, district_heating, heat_pump")
        fuel_kwh = 0.0
        if heat is not None and heat != HeatingSystem.HEAT_PUMP:
            fuel_kwh = r.num("heating_kwh", lo=0)
        vent = r.choice("ventilation", _VENT, default=(False, False),
                        hint="none, mechanical, heat_recovery")
        windows = r.choice("windows", {"single": "single", "double": "double", "triple": "triple",
                                       "einfach": "single", "zweifach": "double",
                                       "dreifach": "triple"}, default="double",
                           hint="single, double, triple")
        automation = r.choice("automation", {c.name.lower(): c for c in AutomationClass},
                              default=AutomationClass.D, hint="A, B, C, D")
        population = r.choice("population", {"over_100k": "over_100k", "up_to_100k": "up_to_100k"},
                              hint="over_100k, up_to_100k") if r.text("population") else None

        kwargs = dict(
            area_m2=r.num("area_m2", lo=10),
            electricity_kwh=r.num("elec_kwh", lo=0),
            num_floors=r.num("floors", 3, lo=1, hi=100, integer=True),
            year_built=r.num("year_built", 1985, lo=1800, hi=2030, integer=True),
            electricity_rate=r.num("elec_rate", 0.28, lo=0.01, hi=2),
            heating_fuel_rate=r.num("fuel_rate", 0.115 if heat == HeatingSystem.DISTRICT_HEATING else 0.085,
                                    lo=0.005, hi=2),
            district_heating_rate=r.num("dh_rate", 0.115, lo=0.005, hi=2),
            district_heating_ef=r.num("dh_ef", 0.150, lo=0, hi=1),
            district_heating_available=r.flag("dh_available"),
            flow_temp_c=r.num("flow_temp", 70, lo=25, hi=95, integer=True),
            boiler_age_years=r.num("boiler_age", 20, lo=0, hi=80, integer=True),
            # Wohnungen / Nutzungseinheiten — GModG §60b/§60c apply from 6; blank = unknown
            num_units=(None if (u := r.num("units", -1, lo=1, hi=100_000, integer=True)) == -1
                       else u),
            hydraulic_balancing_done=r.flag("hydraulic_balancing"),
            facade_insulated=r.flag("facade_insulated"),
            roof_insulated=r.flag("roof_insulated"),
            has_unheated_basement=r.flag("unheated_basement", True),
            has_mechanical_cooling=r.flag("cooling"),
            cooling_system_age_years=r.num("cooling_age", 0, lo=0, hi=60, integer=True),
            lighting_led=r.flag("led"),
            has_pv=r.flag("pv"),
            has_solar_thermal=r.flag("solar_thermal"),
            has_isfp=r.flag("isfp"),
            owner_occupied_residential=r.flag("owner_occupied"),
            income_bonus_eligible=r.flag("income_bonus"),
            heat_pump_efficiency_bonus=r.flag("hp_efficiency_bonus", True),
            waermeplan_pathway=r.choice("waermeplan", _PATHWAY, default=WaermeplanPathway.UNKNOWN,
                                        hint="heat_pump, district_heating, hydrogen, unknown"),
        )
        if len(errors) > before:
            continue
        try:
            b = GermanBuilding(
                name=name, building_type=btype, plz=plz, city=r.text("city"), din_zone=zone,
                heating_system=heat, heating_fuel_kwh=fuel_kwh, window_type=windows,
                has_mechanical_ventilation=vent[0], ventilation_heat_recovery=vent[1],
                automation_class=automation, municipality_population_class=population,
                budget_tier=budget_tier, **kwargs,
            )
        except ValueError as e:
            errors.append(RowError(rownum, "row", str(e)))
            continue
        seen.add(name.lower())
        buildings.append(b)

    if not buildings and not errors:
        errors.append(RowError(2, "rows", "no buildings found below the header"))
    return ParseResult(buildings, errors, warnings, decimal_comma)


def load_german_portfolio_csv(path: str, budget_tier: BudgetTier = BudgetTier.MODERATE) -> ParseResult:
    with open(path, "rb") as f:
        return parse_german_portfolio_csv(f.read(), budget_tier)
