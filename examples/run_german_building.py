#!/usr/bin/env python3
"""Example: EU-Germany locale — the spec §6 sample, a 1,500 m² office in Munich (1985).

    python examples/run_german_building.py                  # full technical roadmap only
    python examples/run_german_building.py --budget 50000   # + funded package (Phase 1)
    python examples/run_german_building.py --budget 150000 --budget-phases 2
"""

import argparse, os, sys
sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from src.models import BuildingType, Locale, PortfolioInput
from src.de.models import GermanBuilding, HeatingSystem, WaermeplanPathway
from src.orchestrator import run_decarb_analysis
from src.mac_curve import generate_mac_curve
from src.output.glide_path import generate_glide_path
from src.output.excel_workbook import generate_decarb_workbook
from src.output.pdf_exec_memo import generate_exec_memo

ap = argparse.ArgumentParser()
ap.add_argument("--budget", type=float, default=None, help="gross capital budget in €")
ap.add_argument("--budget-phases", type=int, default=1, help="budget covers Phases 1..N")
args = ap.parse_args()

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
    capital_budget_eur=args.budget,
    budget_phases=args.budget_phases,
)

roadmap = run_decarb_analysis(portfolio)
details = roadmap.locale_details["buildings"][0]

print(f"Baseline: {roadmap.baseline_co2_tons:.1f} tCO₂e/yr, EPC {details['epc_before']} → {details['epc_after']}")
for ph in roadmap.phases:
    print(f"Phase {ph.phase_number} ({ph.start_year}–{ph.end_year}): {len(ph.ecms)} measures, "
          f"€{ph.total_installed_cost:,.0f} gross / €{ph.total_net_cost:,.0f} after BEG")
print(f"BEG subsidies: €{details['beg_total_eur']:,.0f}")
print("Heating law path (GModG):")
for step in details["heating_law_path"]:
    print(f"  {step['year'] or '—'} · {step['ref']}: {step['text']}")

fp = roadmap.funded_package
if fp is not None:
    print(f"\nFunded package — €{fp.budget_gross:,.0f} gross budget, {fp.budget_period}")
    print(f"  {len(fp.funded_measures)} measures, €{fp.total_gross_cost:,.0f} gross "
          f"(headroom €{fp.headroom:,.0f}); est. grants €{fp.total_estimated_grants:,.0f} (separate)")
    print(f"  {fp.funded_energy_savings_kwh:,.0f} kWh/yr, {fp.funded_co2_savings_t:.2f} tCO₂e/yr "
          f"(sequential) — {fp.target_achieved_pct:.0f}% of SBTi target, gap {fp.target_gap_t:.1f} t")
    for b in fp.bundles:
        print(f"  {'FUNDED ' if b.funded else 'DEFERRED'} {b.label:<12} €{b.gross_cost:>9,.0f}  "
              f"MAC €{b.mac:>6,.0f}/t  {b.reason}")
    for u in fp.urgent:
        print(f"  URGENT {u.measure.ecm.ecm_id[7:]} deadline {u.deadline_year}: shortfall €{u.shortfall:,.0f}")
    for n in fp.former_deadlines:
        print(f"  NOTE {n}")

out = os.path.join(os.path.dirname(__file__), "..", "output", "munich_example")
if fp is not None:
    out = os.path.join(out, f"budget_{fp.budget_gross / 1000:.0f}k")
os.makedirs(out, exist_ok=True)
generate_mac_curve(roadmap.all_ecms, os.path.join(out, "mac_curve.png"), currency="€")
generate_glide_path(roadmap, os.path.join(out, "glide_path.png"))
generate_decarb_workbook(roadmap, os.path.join(out, "roadmap.xlsx"))
generate_exec_memo(roadmap, os.path.join(out, "executive_memo.pdf"))
print(f"Outputs written to {os.path.abspath(out)}")
