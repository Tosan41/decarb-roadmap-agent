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
    "units", "cooling_system",
    # Country model — blank country = portfolio default, else Germany (legacy files)
    "country", "currency", "region", "municipality", "electricity_market",
    # Site-supplied local inputs (sites outside Germany), each with its source
    "tariff_source", "ef_elec", "ef_fuel", "ef_source", "export_tariff",
    "fuel_tariff_co2", "tariff_co2_price", "gas_kwh_basis",
    "carbon_price", "carbon_price_source", "pv_yield", "pv_yield_source",
    "solar_yield", "solar_yield_source", "hp_scop", "hp_scop_source", "costs", "cost_source",
]
ALIASES = {"postcode": "plz", "postal_code": "plz"}
# German-only columns: ignored (with a warning) for sites in other countries
GERMAN_ONLY = ["din_zone", "isfp", "owner_occupied", "income_bonus", "hp_efficiency_bonus",
               "waermeplan", "population", "units"]
LOCAL_ONLY = ["tariff_source", "ef_elec", "ef_fuel", "ef_source", "export_tariff", "carbon_price",
              "carbon_price_source", "pv_yield", "pv_yield_source", "solar_yield",
              "solar_yield_source", "hp_scop", "hp_scop_source", "costs", "cost_source"]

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
    "heat_pump_air": HeatingSystem.HEAT_PUMP, "luft-wärmepumpe": HeatingSystem.HEAT_PUMP,
    "heat_pump_ground": HeatingSystem.HEAT_PUMP, "sole-wärmepumpe": HeatingSystem.HEAT_PUMP,
    "electric": HeatingSystem.ELECTRIC_RESISTANCE,
    "electric_resistance": HeatingSystem.ELECTRIC_RESISTANCE,
    "elektroheizung": HeatingSystem.ELECTRIC_RESISTANCE,
    "nachtspeicher": HeatingSystem.ELECTRIC_RESISTANCE,
}
_HP_SOURCE = {"heat_pump_air": "air", "luft-wärmepumpe": "air",
              "heat_pump_ground": "ground", "sole-wärmepumpe": "ground"}
# Optional cooling_system column; blank keeps the legacy yes/no "cooling" column
_COOLING = {"none": "none", "keine": "none", "split": "split", "multi_split": "split",
            "chiller": "chiller", "kältemaschine": "chiller", "vrf": "vrf",
            "fan_coil": "fan_coil", "other": "other", "unknown": "unknown"}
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


# Does fuel_rate already contain the CO₂ charge? (optional column; blank = not recorded)
GAS_BASIS = {"gross": "gross", "hs": "gross", "brennwert": "gross", "billed": "gross",
             "net": "net", "hi": "net", "heizwert": "net"}
TARIFF_CO2 = {"excluded": "excluded", "no": "excluded", "nein": "excluded", "exkl": "excluded",
              "included": "included", "yes": "included", "ja": "included", "inkl": "included",
              "not_recorded": "not_recorded", "unknown": "not_recorded"}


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


def _local_inputs(r: "_Row", heat, warnings: list[str], name: str):
    """Site-supplied tariffs, factors, yields and costs — every value needs its source."""
    from src.de.models import HeatingSystem as HS
    from src.local_inputs import LocalInputs, Sourced
    li = LocalInputs()
    carrier = {HS.GAS_BOILER: "natural_gas", HS.GAS_CONDENSING: "natural_gas",
               HS.OIL_BOILER: "heating_oil", HS.LPG_BOILER: "lpg",
               HS.WOOD_PELLETS: "wood_pellets", HS.DISTRICT_HEATING: "district_heating"}.get(heat)

    def src(col):
        s = r.text(col)
        return s

    def put(target, key, col, src_col, lo=0, hi=None):
        if not r.text(col):
            return
        v = r.num(col, lo=lo, hi=hi)
        if v is None:
            return
        s = src(src_col)
        if not s:
            r._err(src_col, f"source required for {col} (e.g. supplier invoice, national factor database)")
            return
        if isinstance(target, dict):
            target[key] = Sourced(v, s)
        else:
            setattr(li, key, Sourced(v, s))

    put(li.tariffs, "electricity", "elec_rate", "tariff_source", hi=5)
    if carrier and carrier != "district_heating":
        put(li.tariffs, carrier, "fuel_rate", "tariff_source", hi=5)
        put(li.emission_factors, carrier, "ef_fuel", "ef_source", hi=2)
    elif r.text("fuel_rate") or r.text("ef_fuel"):
        if carrier is None:
            warnings.append(f"{name}: fuel_rate/ef_fuel ignored — heating is a heat pump")
    put(li.tariffs, "district_heating", "dh_rate", "tariff_source", hi=5)
    put(li.emission_factors, "district_heating", "dh_ef", "ef_source", hi=2)
    put(li.emission_factors, "electricity", "ef_elec", "ef_source", hi=2)
    put(None, "export_tariff", "export_tariff", "tariff_source", hi=5)
    put(None, "carbon_price", "carbon_price", "carbon_price_source", hi=2000)
    put(None, "pv_yield_kwh_per_kwp", "pv_yield", "pv_yield_source", lo=100, hi=2500)
    put(None, "solar_thermal_yield_kwh_per_m2", "solar_yield", "solar_yield_source", lo=50, hi=1500)
    put(None, "heat_pump_scop", "hp_scop", "hp_scop_source", lo=1, hi=8)
    if r.text("costs"):
        s = src("cost_source")
        if not s:
            r._err("cost_source", "source required for costs (e.g. contractor quote reference)")
        for part in r.text("costs").replace("|", ";").split(";"):
            if not part.strip():
                continue
            if "=" not in part:
                r._err("costs", f"'{part}' — use MEASURE=AMOUNT, e.g. L01=42000;H06=140000")
                continue
            k, v = (x.strip() for x in part.split("=", 1))
            k = k.upper().removeprefix("ECM-DE-")
            try:
                amt = _number(v, r.dc)
            except ValueError:
                r._err("costs", f"'{v}' is not a number ({k})")
                continue
            if s:
                li.installed_costs[k] = Sourced(amt, s)
    return li


def parse_german_portfolio_csv(data: bytes | str, budget_tier: BudgetTier = BudgetTier.MODERATE,
                               default_country: str | None = None) -> ParseResult:
    """European portfolio CSV. Rows without ``country`` use ``default_country``, else
    Germany — existing German files load unchanged. Rows in other European countries
    take no German defaults: tariffs, factors, yields and costs come from the row."""
    text = data if isinstance(data, str) else _decode(data)
    first = text.splitlines()[0] if text.strip() else ""
    delimiter = ";" if first.count(";") > first.count(",") else ","
    decimal_comma = delimiter == ";"

    reader = csv.DictReader(io.StringIO(text), delimiter=delimiter)
    if not reader.fieldnames:
        return ParseResult([], [RowError(1, "header", "file is empty")], [], decimal_comma)
    reader.fieldnames = [ALIASES.get(h, h) for h in ((h or "").strip().lower() for h in reader.fieldnames)]
    from src.country import country as _country, normalise_country
    try:
        default_country = normalise_country(default_country)
    except ValueError as e:
        return ParseResult([], [RowError(1, "default_country", str(e))], [], decimal_comma)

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
        site_code = None
        if r.text("country"):
            try:
                site_code = normalise_country(r.text("country"))
                if not _country(site_code).is_european:
                    r._err("country", f"{site_code} sites use the US portfolio CSV")
                    site_code = None
            except ValueError as e:
                r._err("country", str(e))
        code = site_code or default_country or "DE"
        germany = code == "DE"
        plz = r.text("plz").zfill(5) if (germany and r.text("plz").isdigit()) else r.text("plz")
        zone = None
        if not germany:
            used = [c for c in GERMAN_ONLY if r.text(c)]
            if used:
                warnings.append(f"{name or 'Row ' + str(rownum)} ({code}): German-only column(s) "
                                f"ignored — {', '.join(used)}")
        elif any(r.text(c) for c in LOCAL_ONLY):
            warnings.append(f"{name or 'Row ' + str(rownum)} (DE): site-supplied local-input columns "
                            "are used only outside Germany — German data applies")
        if not germany:
            pass                                   # no DIN climate zone outside Germany
        elif r.text("din_zone"):
            zone = r.num("din_zone", lo=1, hi=15, integer=True)
        else:
            try:
                zone = plz_to_din_zone(plz)[0]
            except ValueError as e:
                r._err("plz", str(e))
        heat = r.choice("heating_system", _HEATING,
                        hint="gas_boiler, gas_condensing, oil, lpg, pellets, district_heating, "
                             "heat_pump, heat_pump_air, heat_pump_ground, electric")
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
            **(dict(
                electricity_rate=r.num("elec_rate", 0.28, lo=0.01, hi=2),
                gas_input_basis=r.choice("gas_kwh_basis", GAS_BASIS, "gross", "gross, net"),
                fuel_tariff_co2=r.choice("fuel_tariff_co2", TARIFF_CO2, "not_recorded",
                                         "excluded, included"),
                tariff_co2_price=(r.num("tariff_co2_price", lo=0, hi=500)
                                  if r.text("tariff_co2_price") else None),
                heating_fuel_rate=r.num("fuel_rate", 0.115 if heat == HeatingSystem.DISTRICT_HEATING else 0.085,
                                        lo=0.005, hi=2),
                district_heating_rate=r.num("dh_rate", 0.115, lo=0.005, hi=2),
                district_heating_ef=r.num("dh_ef", 0.150, lo=0, hi=1),
            ) if germany else {}),
            district_heating_available=r.flag("dh_available"),
            flow_temp_c=r.num("flow_temp", 70, lo=25, hi=95, integer=True),
            boiler_age_years=r.num("boiler_age", 20, lo=0, hi=80, integer=True),
            # Wohnungen / Nutzungseinheiten — GModG §60b/§60c apply from 6; blank = unknown
            num_units=(None if not germany or (u := r.num("units", -1, lo=1, hi=100_000, integer=True)) == -1
                       else u),
            hydraulic_balancing_done=r.flag("hydraulic_balancing"),
            facade_insulated=r.flag("facade_insulated"),
            roof_insulated=r.flag("roof_insulated"),
            has_unheated_basement=r.flag("unheated_basement", True),
            has_mechanical_cooling=r.flag("cooling"),
            cooling_system=(r.choice("cooling_system", _COOLING,
                                     hint="none, split, chiller, vrf, fan_coil, other, unknown")
                            if r.text("cooling_system") else None),
            heat_pump_source=_HP_SOURCE.get(r.text("heating_system").strip().lower()),
            cooling_system_age_years=r.num("cooling_age", 0, lo=0, hi=60, integer=True),
            lighting_led=r.flag("led"),
            has_pv=r.flag("pv"),
            has_solar_thermal=r.flag("solar_thermal"),
            has_isfp=r.flag("isfp") and germany,
            owner_occupied_residential=r.flag("owner_occupied") and germany,
            income_bonus_eligible=r.flag("income_bonus") and germany,
            heat_pump_efficiency_bonus=r.flag("hp_efficiency_bonus", True) if germany else False,
            waermeplan_pathway=(r.choice("waermeplan", _PATHWAY, default=WaermeplanPathway.UNKNOWN,
                                         hint="heat_pump, district_heating, hydrogen, unknown")
                                if germany else WaermeplanPathway.UNKNOWN),
        )
        local = None if germany else _local_inputs(r, heat, warnings, name)
        if not germany and r.text("currency"):
            cur = r.text("currency").upper()
            if len(cur) != 3 or not cur.isalpha():
                r._err("currency", f"'{r.text('currency')}' — use an ISO 4217 code, e.g. EUR, PLN, GBP")
        elif germany and r.text("currency") and r.text("currency").upper() != "EUR":
            r._err("currency", "German sites use EUR")
        if len(errors) > before:
            continue
        if population is not None and not germany:
            population = None
        loc = dict(country=site_code, currency=(r.text("currency").upper() or None),
                   municipality=r.text("municipality"), region=r.text("region"),
                   electricity_market=r.text("electricity_market") or None)
        if local is not None:
            loc["local_inputs"] = local
        try:
            b = GermanBuilding(
                name=name, building_type=btype, plz=plz, city=r.text("city"), din_zone=zone,
                heating_system=heat, heating_fuel_kwh=fuel_kwh, window_type=windows,
                has_mechanical_ventilation=vent[0], ventilation_heat_recovery=vent[1],
                automation_class=automation, municipality_population_class=population,
                budget_tier=budget_tier, **loc, **kwargs,
            )
        except ValueError as e:
            errors.append(RowError(rownum, "row", str(e)))
            continue
        seen.add(name.lower())
        buildings.append(b)

    if not buildings and not errors:
        errors.append(RowError(2, "rows", "no buildings found below the header"))
    return ParseResult(buildings, errors, warnings, decimal_comma)


def load_german_portfolio_csv(path: str, budget_tier: BudgetTier = BudgetTier.MODERATE,
                              default_country: str | None = None) -> ParseResult:
    with open(path, "rb") as f:
        return parse_german_portfolio_csv(f.read(), budget_tier, default_country)
