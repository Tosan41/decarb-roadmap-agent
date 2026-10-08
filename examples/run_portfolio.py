#!/usr/bin/env python3
"""Example: 5-building portfolio analysis via Python API."""

import os, sys
sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from cli_decarb import load_portfolio_csv
from src.models import BudgetTier, PortfolioInput
from src.orchestrator import run_decarb_analysis
from src.mac_curve import generate_mac_curve
from src.output.glide_path import generate_glide_path
from src.output.excel_workbook import generate_decarb_workbook

csv_path = os.path.join(os.path.dirname(__file__), "sample_portfolio.csv")
buildings = load_portfolio_csv(csv_path, BudgetTier.MODERATE)

portfolio = PortfolioInput(
    client_name="Acme Corp — Full Portfolio",
    buildings=buildings,
    target_reduction_pct=50.0,
    target_year=2035,
    base_year=2024,
    discount_rate=0.06,
)

print(f"Running analysis for {len(buildings)} buildings...")
roadmap = run_decarb_analysis(portfolio)

print(f"\nPortfolio baseline:  {roadmap.baseline_co2_tons:,.1f} tCO₂e/yr")
print(f"Total reduction:     {roadmap.total_co2_reduction_pct:.1f}%")
print(f"Target met:          {roadmap.target_met}")
if not roadmap.target_met:
    print(f"Remaining gap:       {roadmap.remaining_gap_tons:,.0f} tCO₂e/yr")
print()
for ph in roadmap.phases:
    print(f"Phase {ph.phase_number}: {len(ph.ecms):>3} ECMs | "
          f"net ${ph.total_net_cost:>12,.0f} | "
          f"CO₂ -{ph.total_co2_reduction_tons:>8,.1f} t | "
          f"payback {'%.1fyr' % ph.phase_simple_payback if ph.phase_simple_payback < 50 else '>50yr'}")

print(f"\nTotal net cost:  ${roadmap.total_net_cost:,.0f}")
print(f"Annual savings:  ${roadmap.total_annual_savings:,.0f}/yr")
print(f"Portfolio NPV:   ${roadmap.portfolio_npv:,.0f}")

os.makedirs("output", exist_ok=True)
generate_mac_curve(roadmap.all_ecms, "output/portfolio_mac_curve.png",
    title="Acme Corp — Portfolio MAC Curve")
generate_glide_path(roadmap, "output/portfolio_glide_path.png",
    title="Acme Corp — Portfolio Glide Path")
generate_decarb_workbook(roadmap, "output/portfolio_roadmap.xlsx")
print("\nOutputs written to output/")
