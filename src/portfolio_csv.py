"""
US portfolio CSV → list[BuildingProfile], with every problem reported.

The previous loader skipped bad rows with a terminal warning and passed text
fields through unchecked — so "PA" instead of "Pennsylvania" silently used a
default grid region, and "led" instead of "LED" silently disabled the LED
exclusion. This parser normalises those values and reports every row/column
error so nothing is imported until the file is clean.

Accepts comma, semicolon or tab delimiters; UTF-8 (with or without BOM) or
Windows-1252; quoted thousands separators ("2,400,000") and "$" signs.
"""

from __future__ import annotations

import csv
import io
from dataclasses import dataclass

from src.egrid import STATE_TO_SUBREGION
from src.models import BudgetTier, BuildingProfile, BuildingType, ClimateZone
from src.weather import _ZIP_PREFIX_MAP, zip_to_climate_zone

REQUIRED = ["name", "type", "state", "zip", "area_sf", "elec_kwh"]
OPTIONAL = ["city", "climate_zone", "gas_therms", "floors", "year_built", "elec_rate", "gas_rate",
            "demand_kw", "demand_charge", "hvac_type", "hvac_age", "lighting", "has_bms", "has_pond",
            # Country model (optional; blank = portfolio default, else US)
            "country", "municipality", "electricity_market"]

STATE_CODES = {
    "AL": "Alabama", "AK": "Alaska", "AZ": "Arizona", "AR": "Arkansas", "CA": "California",
    "CO": "Colorado", "CT": "Connecticut", "DE": "Delaware", "DC": "District of Columbia",
    "FL": "Florida", "GA": "Georgia", "HI": "Hawaii", "ID": "Idaho", "IL": "Illinois",
    "IN": "Indiana", "IA": "Iowa", "KS": "Kansas", "KY": "Kentucky", "LA": "Louisiana",
    "ME": "Maine", "MD": "Maryland", "MA": "Massachusetts", "MI": "Michigan", "MN": "Minnesota",
    "MS": "Mississippi", "MO": "Missouri", "MT": "Montana", "NE": "Nebraska", "NV": "Nevada",
    "NH": "New Hampshire", "NJ": "New Jersey", "NM": "New Mexico", "NY": "New York",
    "NC": "North Carolina", "ND": "North Dakota", "OH": "Ohio", "OK": "Oklahoma", "OR": "Oregon",
    "PA": "Pennsylvania", "RI": "Rhode Island", "SC": "South Carolina", "SD": "South Dakota",
    "TN": "Tennessee", "TX": "Texas", "UT": "Utah", "VT": "Vermont", "VA": "Virginia",
    "WA": "Washington", "WV": "West Virginia", "WI": "Wisconsin", "WY": "Wyoming",
}
_STATES = {n.lower(): n for n in STATE_CODES.values()} | {c.lower(): n for c, n in STATE_CODES.items()}

_TYPES: dict[str, BuildingType] = {}
for _bt in BuildingType:
    _TYPES[_bt.value.lower()] = _bt
    _TYPES[_bt.name.lower()] = _bt
    _TYPES[_bt.value.lower().replace(" ", "_")] = _bt

_CZ = {z.name[3:].lower(): z for z in ClimateZone}           # "4a" → CZ_4A
# Values the ECM applicability checks understand (src/ecm_database.py)
_HVAC = {"chiller": "chiller", "boiler": "boiler", "rtu": "RTU", "rooftop": "RTU",
         "heat pump": "heat pump", "heat_pump": "heat pump", "heatpump": "heat pump",
         "vrf": "VRF", "other": "other"}
_LIGHTING = {"fluorescent": "fluorescent", "t8": "fluorescent", "t12": "fluorescent",
             "mixed": "mixed", "led": "LED", "hid": "HID"}
_TRUE = {"true", "yes", "y", "1", "x"}
_FALSE = {"false", "no", "n", "0", ""}


@dataclass
class RowError:
    row: int
    column: str
    message: str

    def __str__(self) -> str:
        return f"Row {self.row}, {self.column}: {self.message}"


@dataclass
class ParseResult:
    buildings: list[BuildingProfile]
    errors: list[RowError]
    warnings: list[str]


def _decode(data: bytes) -> str:
    for enc in ("utf-8-sig", "cp1252"):
        try:
            return data.decode(enc)
        except UnicodeDecodeError:
            continue
    return data.decode("latin-1")


class _Row:
    def __init__(self, raw: dict, n: int, errors: list[RowError], warnings: list[str]):
        self.raw = {k: (v or "").strip() for k, v in raw.items() if k}
        self.n, self.errors, self.warnings = n, errors, warnings

    def err(self, col: str, msg: str) -> None:
        self.errors.append(RowError(self.n, col, msg))

    def text(self, col: str) -> str:
        return self.raw.get(col, "")

    def num(self, col: str, default=None, lo=None, hi=None, integer=False):
        v = self.raw.get(col, "")
        if v == "":
            if default is None:
                self.err(col, "required value is missing")
            return default
        try:
            x = float(v.replace(",", "").replace("$", "").replace(" ", ""))
        except ValueError:
            self.err(col, f"'{v}' is not a number")
            return default
        if lo is not None and x < lo:
            self.err(col, f"{v} must be at least {lo:g}")
            return default
        if hi is not None and x > hi:
            self.err(col, f"{v} must be at most {hi:g}")
            return default
        return int(round(x)) if integer else x

    def choice(self, col: str, mapping: dict, hint: str, default=None):
        v = self.raw.get(col, "").lower()
        if v in mapping:
            return mapping[v]
        if v == "":
            return default
        self.err(col, f"'{self.raw[col]}' is not recognised — use one of: {hint}")
        return default

    def flag(self, col: str) -> bool:
        v = self.raw.get(col, "").lower()
        if v in _TRUE:
            return True
        if v not in _FALSE:
            self.err(col, f"'{self.raw[col]}' is not true/false")
        return False


def _zip(raw: str) -> str | None:
    z = raw.split("-")[0].strip()          # ZIP+4 → ZIP
    if z.isdigit() and 3 <= len(z) <= 5:
        return z.zfill(5)                  # Excel strips leading zeros (08540 → 8540)
    return None


def parse_portfolio_csv(data: bytes | str,
                        budget_tier: BudgetTier = BudgetTier.MODERATE) -> ParseResult:
    text = data if isinstance(data, str) else _decode(data)
    first = text.splitlines()[0] if text.strip() else ""
    delim = max((",", ";", "\t"), key=first.count)
    reader = csv.DictReader(io.StringIO(text), delimiter=delim)
    errors: list[RowError] = []
    warnings: list[str] = []
    if not reader.fieldnames:
        return ParseResult([], [RowError(1, "header", "file is empty")], [])
    reader.fieldnames = [(h or "").strip().lower() for h in reader.fieldnames]
    missing = [c for c in REQUIRED if c not in reader.fieldnames]
    if missing:
        return ParseResult([], [RowError(1, "header", "missing required column(s): "
                                         + ", ".join(missing))], [])
    unknown = [c for c in reader.fieldnames if c and c not in REQUIRED + OPTIONAL]
    if unknown:
        warnings.append("Ignored unknown column(s): " + ", ".join(unknown))
    if "gas_therms" not in reader.fieldnames:
        warnings.append("No gas_therms column — all buildings treated as all-electric.")

    buildings: list[BuildingProfile] = []
    seen: set[str] = set()
    for n, raw in enumerate(reader, start=2):
        if not any((v or "").strip() for v in raw.values()):
            continue
        before = len(errors)
        r = _Row(raw, n, errors, warnings)

        name = r.text("name")
        if not name:
            r.err("name", "required value is missing")
        elif name.lower() in seen:
            r.err("name", f"duplicate building name '{name}'")
        btype = r.choice("type", _TYPES, ", ".join(bt.name.lower() for bt in BuildingType))
        if btype is None and not r.text("type"):
            r.err("type", "required value is missing")
        state = _STATES.get(r.text("state").lower())
        if state is None:
            r.err("state", f"'{r.text('state')}' is not a US state — use the full name or "
                           "two-letter code (e.g. Pennsylvania or PA)")
        z = _zip(r.text("zip"))
        if z is None:
            r.err("zip", f"'{r.text('zip')}' is not a 5-digit ZIP code")
        cz = None
        if r.text("climate_zone"):
            cz = r.choice("climate_zone", _CZ | {f"cz{k}": v for k, v in _CZ.items()},
                          "1A, 2A, 2B, 3A, 3B, 3C, 4A, 4B, 4C, 5A, 5B, 6A, 6B, 7, 8")
        elif z:
            # zip_to_climate_zone silently falls back to 4A for unknown prefixes; flag instead
            if z[:3] in _ZIP_PREFIX_MAP:
                cz = zip_to_climate_zone(z)
            else:
                r.err("zip", f"ZIP {z} is not in the climate-zone table — check it, or add a "
                             "climate_zone column")
        kw = dict(
            gross_area_sf=r.num("area_sf", lo=100),
            electricity_kwh=r.num("elec_kwh", lo=0),
            natural_gas_therms=r.num("gas_therms", 0.0, lo=0),
            num_floors=r.num("floors", 1, lo=1, hi=200, integer=True),
            year_built=r.num("year_built", 1990, lo=1800, hi=2030, integer=True),
            electricity_rate=r.num("elec_rate", 0.12, lo=0.01, hi=2),
            gas_rate=r.num("gas_rate", 1.10, lo=0.05, hi=20),
            demand_charge=r.num("demand_charge", 0.0, lo=0, hi=200),
            hvac_type=r.choice("hvac_type", _HVAC, "chiller, boiler, RTU, heat pump, VRF, other"),
            hvac_age_years=r.num("hvac_age", 0, lo=0, hi=100, integer=True) or None,
            lighting_type=r.choice("lighting", _LIGHTING, "fluorescent, mixed, LED, HID"),
            has_bms=r.flag("has_bms"),
            has_solar_pond=r.flag("has_pond"),
        )
        demand_kw = r.num("demand_kw", 0.0, lo=0)
        site_country = None
        if r.text("country"):
            from src.country import normalise_country
            try:
                site_country = normalise_country(r.text("country"))
            except ValueError as e:
                errors.append(RowError(n, "country", str(e)))
            else:
                if site_country != "US":
                    errors.append(RowError(n, "country", f"{site_country} is a European site — "
                                                         "use the European portfolio CSV"))
        if len(errors) > before:
            continue
        try:
            buildings.append(BuildingProfile(
                name=name, building_type=btype, climate_zone=cz, state=state,
                city=r.text("city") or state, zip_code=z,
                peak_demand_kw=demand_kw or None, budget_tier=budget_tier,
                country=site_country, municipality=r.text("municipality") or None,
                electricity_market=r.text("electricity_market") or None, **kw,
            ))
            seen.add(name.lower())
        except ValueError as e:
            errors.append(RowError(n, "row", str(e)))

    if not buildings and not errors:
        errors.append(RowError(2, "rows", "no buildings found below the header"))
    return ParseResult(buildings, errors, warnings)


def load_portfolio_file(path: str, budget_tier: BudgetTier = BudgetTier.MODERATE) -> ParseResult:
    with open(path, "rb") as f:
        return parse_portfolio_csv(f.read(), budget_tier)
