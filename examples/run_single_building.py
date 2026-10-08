#!/usr/bin/env python3
"""Example: single-building analysis via Python API."""

import os, sys
sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from src.models import BuildingProfile, BuildingType, ClimateZone, BudgetTier, PortfolioInput
from src.orchestrator import run_decarb_analysis
from src.mac_curve import generate_mac_curve
from src.output.glide_path import generate_glide_path
from src.output.excel_workbook import generate_decarb_workbook

building = BuildingProfile(
    name="HQ Office",
    building_type=BuildingType.OFFICE,
    climate_zone=ClimateZone.CZ_4A,
    state="Pennsylvania",
    city="Philadelphia",
    zip_code="19103",
    gross_area_sf=150_000,
    electricity_kwh=2_400_000,
    natural_gas_therms=45_000,
    electricity_rate=0.12,
    gas_rate=1.15,
    demand_charge=18.0,
    peak_demand_kw=650.0,
    hvac_type="chiller",
    hvac_age_years=22,
    lighting_type="mixed",
    budget_tier=BudgetTier.MODERATE,
)

portfolio = PortfolioInput(
    client_name="Acme Corp",
    buildings=[building],
    target_reduction_pct=50.0,
    target_year=2035,
    base_year=2024,
    discount_rate=0.06,
)

print("Running analysis...")
roadmap = run_decarb_analysis(portfolio)

print(f"Baseline:       {roadmap.baseline_co2_tons:,.1f} tCO₂e/yr")
print(f"Reduction:      {roadmap.total_co2_reduction_pct:.1f}%")
print(f"Target met:     {roadmap.target_met}")
print(f"Total net cost: ${roadmap.total_net_cost:,.0f}")
print(f"Annual savings: ${roadmap.total_annual_savings:,.0f}/yr")
print()
for ph in roadmap.phases:
    print(f"Phase {ph.phase_number} ({ph.start_year}–{ph.end_year}): "
          f"{len(ph.ecms)} ECMs, net ${ph.total_net_cost:,.0f}, "
          f"payback {ph.phase_simple_payback:.1f}yr")

os.makedirs("output", exist_ok=True)
generate_mac_curve(roadmap.all_ecms, "output/example_mac_curve.png")
generate_glide_path(roadmap, "output/example_glide_path.png")
generate_decarb_workbook(roadmap, "output/example_roadmap.xlsx")
print("\nOutputs written to output/")
