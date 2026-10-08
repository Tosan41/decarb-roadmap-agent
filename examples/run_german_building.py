#!/usr/bin/env python3
"""Example: EU-Germany locale — the spec §6 sample, a 1,500 m² office in Munich (1985)."""

import os, sys
sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from src.models import BuildingType, Locale, PortfolioInput
from src.de.models import GermanBuilding, HeatingSystem, WaermeplanPathway
from src.orchestrator import run_decarb_analysis
from src.mac_curve import generate_mac_curve
from src.output.glide_path import generate_glide_path
from src.output.excel_workbook import generate_decarb_workbook

building = GermanBuilding(
    name="Bürogebäude München",
    building_type=BuildingType.OFFICE,
    plz="80331",
    city="München",
    din_zone=13,
    area_m2=1_500,
    num_floors=3,
    year_built=1985,
    electricity_kwh=60_000,
    heating_system=HeatingSystem.GAS_BOILER,
    heating_fuel_kwh=165_000,
    boiler_age_years=25,
    waermeplan_pathway=WaermeplanPathway.HEAT_PUMP,
)

portfolio = PortfolioInput(
    client_name="Bürogebäude München",
    buildings=[building],
    target_reduction_pct=50.0,
    base_year=2025,
    target_year=2035,
    locale=Locale.DE,
)

roadmap = run_decarb_analysis(portfolio)
details = roadmap.locale_details["buildings"][0]

print(f"Baseline: {roadmap.baseline_co2_tons:.1f} tCO₂e/yr, EPC {details['epc_before']} → {details['epc_after']}")
for ph in roadmap.phases:
    print(f"Phase {ph.phase_number} ({ph.start_year}–{ph.end_year}): {len(ph.ecms)} measures, "
          f"€{ph.total_installed_cost:,.0f} gross / €{ph.total_net_cost:,.0f} after BEG")
print(f"BEG subsidies: €{details['beg_total_eur']:,.0f}")
print("GEG §71 path:")
for step in details["geg71_path"]:
    print(f"  {step['year'] or '—'} · {step['ref']}: {step['text']}")

out = os.path.join(os.path.dirname(__file__), "..", "output", "munich_example")
os.makedirs(out, exist_ok=True)
generate_mac_curve(roadmap.all_ecms, os.path.join(out, "mac_curve.png"), currency="€")
generate_glide_path(roadmap, os.path.join(out, "glide_path.png"))
generate_decarb_workbook(roadmap, os.path.join(out, "roadmap.xlsx"))
print(f"Outputs written to {os.path.abspath(out)}")
