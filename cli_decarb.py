#!/usr/bin/env python3
"""
CLI for the Decarbonization Roadmap Generator.

Single-building mode:
    python cli_decarb.py \\
        --client "Acme Corp" --building "HQ Office" \\
        --type office --climate-zone 4A --state Pennsylvania \\
        --zip 19103 --area 150000 \\
        --elec-kwh 2400000 --gas-therms 45000 \\
        --elec-rate 0.12 --gas-rate 1.15 \\
        --target-reduction 50 --target-year 2035 --budget moderate

Portfolio CSV mode:
    python cli_decarb.py \\
        --client "Acme Corp" --portfolio examples/sample_portfolio.csv \\
        --target-reduction 50 --target-year 2035 --output-dir output/acme/
"""

import argparse
import csv
import os
import sys
import time

sys.path.insert(0, os.path.dirname(__file__))

from src.models import (
    BuildingProfile, BuildingType, ClimateZone, BudgetTier, PortfolioInput,
)
from src.orchestrator import run_decarb_analysis
from src.mac_curve import generate_mac_curve
from src.output.glide_path import generate_glide_path
from src.output.excel_workbook import generate_decarb_workbook
from src.locale_profile import profile_for


# ---------------------------------------------------------------------------
# CSV / string → enum helpers
# ---------------------------------------------------------------------------

_TYPE_MAP = {
    "office": BuildingType.OFFICE,
    "retail": BuildingType.RETAIL,
    "healthcare": BuildingType.HEALTHCARE,
    "education": BuildingType.EDUCATION,
    "industrial": BuildingType.INDUSTRIAL,
    "data_center": BuildingType.DATA_CENTER,
    "warehouse": BuildingType.WAREHOUSE,
    "transit": BuildingType.TRANSIT,
    "hospitality": BuildingType.HOSPITALITY,
    "multifamily": BuildingType.MULTIFAMILY,
    "government": BuildingType.GOVERNMENT,
    "laboratory": BuildingType.LABORATORY,
    "grocery": BuildingType.GROCERY,
    "restaurant": BuildingType.RESTAURANT,
    "worship": BuildingType.WORSHIP,
    "mixed_use": BuildingType.MIXED_USE,
}

_CZ_MAP = {
    "1a": ClimateZone.CZ_1A, "2a": ClimateZone.CZ_2A, "2b": ClimateZone.CZ_2B,
    "3a": ClimateZone.CZ_3A, "3b": ClimateZone.CZ_3B, "3c": ClimateZone.CZ_3C,
    "4a": ClimateZone.CZ_4A, "4b": ClimateZone.CZ_4B, "4c": ClimateZone.CZ_4C,
    "5a": ClimateZone.CZ_5A, "5b": ClimateZone.CZ_5B, "6a": ClimateZone.CZ_6A,
    "6b": ClimateZone.CZ_6B, "7":  ClimateZone.CZ_7,  "8":  ClimateZone.CZ_8,
}

_BUDGET_MAP = {
    "low":          BudgetTier.LOW_COST,
    "low_cost":     BudgetTier.LOW_COST,
    "moderate":     BudgetTier.MODERATE,
    "aggressive":   BudgetTier.AGGRESSIVE,
    "deep":         BudgetTier.DEEP_RETROFIT,
    "deep_retrofit":BudgetTier.DEEP_RETROFIT,
}


def _parse_type(s: str) -> BuildingType:
    key = s.lower().replace("-", "_").replace(" ", "_")
    if key not in _TYPE_MAP:
        raise ValueError(f"Unknown building type '{s}'. Valid: {list(_TYPE_MAP)}")
    return _TYPE_MAP[key]


def _parse_cz(s: str) -> ClimateZone:
    key = s.lower().replace("cz_", "").replace("cz", "")
    if key not in _CZ_MAP:
        raise ValueError(f"Unknown climate zone '{s}'. Valid: {list(_CZ_MAP)}")
    return _CZ_MAP[key]


def _parse_budget(s: str) -> BudgetTier:
    key = s.lower().replace("-", "_")
    if key not in _BUDGET_MAP:
        raise ValueError(f"Unknown budget tier '{s}'. Valid: {list(_BUDGET_MAP)}")
    return _BUDGET_MAP[key]


def _bool(s: str) -> bool:
    return s.strip().lower() in ("true", "yes", "1", "y")


# ---------------------------------------------------------------------------
# CSV → list[BuildingProfile]
# ---------------------------------------------------------------------------

def load_portfolio_csv(path: str, default_budget: BudgetTier) -> list[BuildingProfile]:
    buildings = []
    with open(path, newline="") as f:
        reader = csv.DictReader(f)
        for i, row in enumerate(reader, start=2):
            try:
                buildings.append(BuildingProfile(
                    name=row["name"],
                    building_type=_parse_type(row["type"]),
                    climate_zone=_parse_cz(row["climate_zone"]),
                    state=row["state"],
                    city=row.get("city", row["state"]),
                    zip_code=row["zip"],
                    gross_area_sf=float(row["area_sf"]),
                    num_floors=int(row["floors"]) if row.get("floors") else 1,
                    year_built=int(row["year_built"]) if row.get("year_built") else 1990,
                    electricity_kwh=float(row["elec_kwh"]) if row.get("elec_kwh") else 0,
                    natural_gas_therms=float(row["gas_therms"]) if row.get("gas_therms") else 0,
                    electricity_rate=float(row["elec_rate"]) if row.get("elec_rate") else 0.12,
                    gas_rate=float(row["gas_rate"]) if row.get("gas_rate") else 1.10,
                    peak_demand_kw=float(row["demand_kw"]) if row.get("demand_kw") else None,
                    demand_charge=float(row["demand_charge"]) if row.get("demand_charge") else 0,
                    hvac_type=row.get("hvac_type"),
                    hvac_age_years=int(row["hvac_age"]) if row.get("hvac_age") else None,
                    lighting_type=row.get("lighting"),
                    has_bms=_bool(row.get("has_bms", "false")),
                    budget_tier=default_budget,
                ))
            except Exception as e:
                print(f"  [WARN] Row {i} skipped: {e}", file=sys.stderr)
    return buildings


# ---------------------------------------------------------------------------
# Output helpers
# ---------------------------------------------------------------------------

def _print_summary(roadmap, verbose: bool = False) -> None:
    n = roadmap.normalized_buildings[0] if roadmap.normalized_buildings else None
    print("\n" + "=" * 66)
    print(f"  DECARBONIZATION ROADMAP — {roadmap.portfolio.client_name}")
    print("=" * 66)
    print(f"  Buildings:      {len(roadmap.portfolio.buildings)}")
    print(f"  Baseline CO₂:   {roadmap.baseline_co2_tons:,.1f} tCO₂e/yr")
    print(f"  Target:         {roadmap.portfolio.target_reduction_pct:.0f}% by {roadmap.portfolio.target_year}")
    for label, key in (("Scope 1", "scope1"), ("Scope 2", "scope2")):
        t = roadmap.scope_targets[key]
        status = "✓ achieved" if t["gap_tons"] <= 0 else f"gap {t['gap_tons']:,.0f} tCO₂e/yr"
        print(f"  {label} target: -{t['target_pct']:.0f}% ({t['target_tons']:,.0f} t) | "
              f"achieved {t['achieved_pct']:.1f}% | {status}")
    print(f"  SBTi category:  {roadmap.portfolio.sbti_category.value}")
    print()
    for ph in roadmap.phases:
        pb = f"{ph.phase_simple_payback:.1f} yr" if ph.phase_simple_payback < 50 else ">50 yr"
        print(f"  Phase {ph.phase_number} ({ph.start_year}–{ph.end_year}): "
              f"{len(ph.ecms):>3} ECMs  |  net ${ph.total_net_cost:>12,.0f}  |  "
              f"CO₂ -{ph.total_co2_reduction_tons:>7,.1f} t  |  payback {pb}")
    print()
    print(f"  Total net cost:    ${roadmap.total_net_cost:,.0f}")
    print(f"  Annual $ savings:  ${roadmap.total_annual_savings:,.0f}/yr")
    print(f"  Portfolio NPV:     ${roadmap.portfolio_npv:,.0f}")
    if not roadmap.target_met:
        print()
        print(f"  Target gap: {roadmap.remaining_gap_pct:.1f}% — implementation barriers and recommended actions")
        bl = roadmap.barriers_and_levers
        for heading, key in (("Levers deployed", "levers_deployed"), ("Barriers", "barriers"),
                             ("Planned actions", "planned_actions")):
            if bl.get(key):
                print(f"  {heading}:")
                for item in bl[key]:
                    print(f"    • {item}")
        print("  Gap closure options:")
        for opt in roadmap.gap_closure_options:
            print(f"    • {opt}")
    if roadmap.neutralization_schedule:
        print()
        print(f"  Neutralization: {roadmap.neutralization_schedule['note']}")


def _write_outputs(roadmap, out_dir: str, client_slug: str) -> dict[str, str]:
    os.makedirs(out_dir, exist_ok=True)
    paths = {}

    mac_path = os.path.join(out_dir, f"{client_slug}_mac_curve.png")
    generate_mac_curve(
        roadmap.all_ecms, mac_path,
        title=f"{roadmap.portfolio.client_name} — MAC Curve",
        currency=profile_for(roadmap.portfolio.locale).currency,
    )
    paths["mac_curve"] = mac_path

    glide_path = os.path.join(out_dir, f"{client_slug}_glide_path.png")
    generate_glide_path(roadmap, glide_path,
        title=f"{roadmap.portfolio.client_name} — Decarbonization Glide Path")
    paths["glide_path"] = glide_path

    xl_path = os.path.join(out_dir, f"{client_slug}_roadmap.xlsx")
    generate_decarb_workbook(roadmap, xl_path)
    paths["excel"] = xl_path

    return paths


# ---------------------------------------------------------------------------
# Main
# ---------------------------------------------------------------------------

def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(
        description="Decarbonization Roadmap Generator",
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    p.add_argument("--client",            default="Client",  help="Client / portfolio name")
    p.add_argument("--output-dir",        default="output",  help="Output directory")
    p.add_argument("--target-reduction",  type=float, default=50.0,
                   help="Target CO₂ reduction %% (default: 50)")
    p.add_argument("--target-year",       type=int,   default=2035,
                   help="Target year (default: 2035)")
    p.add_argument("--base-year",         type=int,   default=2024,
                   help="Base year (default: 2024)")
    p.add_argument("--discount-rate",     type=float, default=0.06,
                   help="Discount rate for NPV (default: 0.06)")
    p.add_argument("--budget",            default="moderate",
                   help="Budget tier: low | moderate | aggressive | deep (default: moderate)")
    p.add_argument("--no-renewables",     action="store_true",
                   help="Exclude renewable energy ECMs")
    p.add_argument("--no-electrification",action="store_true",
                   help="Exclude electrification ECMs")

    # Portfolio CSV mode
    p.add_argument("--portfolio", metavar="CSV",
                   help="Path to portfolio CSV file (see examples/sample_portfolio.csv)")

    # Single-building flags
    sb = p.add_argument_group("Single-building options (ignored if --portfolio is set)")
    sb.add_argument("--building",       default="Building 1", help="Building name")
    sb.add_argument("--type",           default="office",     help="Building type")
    sb.add_argument("--climate-zone",   default="4A",         help="ASHRAE climate zone (e.g. 4A)")
    sb.add_argument("--state",          default="Pennsylvania")
    sb.add_argument("--city",           default="")
    sb.add_argument("--zip",            default="19103")
    sb.add_argument("--area",           type=float, default=50_000, help="Gross area (sf)")
    sb.add_argument("--elec-kwh",       type=float, default=0)
    sb.add_argument("--gas-therms",     type=float, default=0)
    sb.add_argument("--elec-rate",      type=float, default=0.12, help="$/kWh")
    sb.add_argument("--gas-rate",       type=float, default=1.10, help="$/therm")
    sb.add_argument("--demand-kw",      type=float, default=None)
    sb.add_argument("--demand-charge",  type=float, default=0.0, help="$/kW/month")
    sb.add_argument("--hvac-type",      default=None)
    sb.add_argument("--hvac-age",       type=int,   default=None)
    sb.add_argument("--lighting",       default=None)

    return p


def main(argv=None):
    args = build_parser().parse_args(argv)

    budget = _parse_budget(args.budget)

    # --- Build buildings list ---
    if args.portfolio:
        print(f"Loading portfolio from {args.portfolio}...")
        buildings = load_portfolio_csv(args.portfolio, budget)
        if not buildings:
            print("ERROR: no valid buildings loaded from CSV.", file=sys.stderr)
            sys.exit(1)
        print(f"Loaded {len(buildings)} building(s).")
    else:
        buildings = [BuildingProfile(
            name=args.building,
            building_type=_parse_type(args.type),
            climate_zone=_parse_cz(args.climate_zone),
            state=args.state,
            city=args.city or args.state,
            zip_code=args.zip,
            gross_area_sf=args.area,
            electricity_kwh=args.elec_kwh,
            natural_gas_therms=args.gas_therms,
            electricity_rate=args.elec_rate,
            gas_rate=args.gas_rate,
            peak_demand_kw=args.demand_kw,
            demand_charge=args.demand_charge,
            hvac_type=args.hvac_type,
            hvac_age_years=args.hvac_age,
            lighting_type=args.lighting,
            budget_tier=budget,
        )]

    portfolio = PortfolioInput(
        client_name=args.client,
        buildings=buildings,
        target_reduction_pct=args.target_reduction,
        target_year=args.target_year,
        base_year=args.base_year,
        discount_rate=args.discount_rate,
        include_renewables=not args.no_renewables,
        include_electrification=not args.no_electrification,
    )

    print(f"Running analysis for {len(buildings)} building(s)...")
    t0 = time.time()
    roadmap = run_decarb_analysis(portfolio)
    print(f"Done in {time.time() - t0:.1f}s  ({len(roadmap.all_ecms)} ECMs selected).")

    _print_summary(roadmap)

    client_slug = args.client.lower().replace(" ", "_").replace("/", "-")
    out_dir = os.path.join(args.output_dir, client_slug)
    paths = _write_outputs(roadmap, out_dir, client_slug)
    print("\n  Output files:")
    for label, path in paths.items():
        print(f"    {label:<12} → {path}")
    print()


if __name__ == "__main__":
    main()
