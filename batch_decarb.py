#!/usr/bin/env python3
"""
Batch runner — processes a folder of portfolio CSV files in one pass.

Usage:
    python batch_decarb.py \\
        --input-dir client_portfolios/ \\
        --output-dir output/batch/ \\
        --target-reduction 40 \\
        --target-year 2035

Each CSV file becomes one portfolio.  The portfolio/client name is derived
from the filename (without extension).  One sub-folder is created per client
under --output-dir.  A summary table is printed and written to
<output-dir>/batch_summary.csv on completion.
"""

import argparse
import csv
import os
import sys
import time
import traceback

sys.path.insert(0, os.path.dirname(__file__))

from cli_decarb import (
    _parse_budget, load_portfolio_csv, _write_outputs, _print_summary,
)
from src.models import PortfolioInput
from src.orchestrator import run_decarb_analysis


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(
        description="Batch decarbonization roadmap runner",
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    p.add_argument("--input-dir",        required=True, help="Folder containing portfolio CSVs")
    p.add_argument("--output-dir",       default="output/batch", help="Root output folder")
    p.add_argument("--target-reduction", type=float, default=50.0, help="Target CO₂ reduction %%")
    p.add_argument("--target-year",      type=int,   default=2035)
    p.add_argument("--base-year",        type=int,   default=2024)
    p.add_argument("--discount-rate",    type=float, default=0.06)
    p.add_argument("--budget",           default="moderate")
    p.add_argument("--no-renewables",    action="store_true")
    p.add_argument("--no-electrification", action="store_true")
    p.add_argument("--continue-on-error", action="store_true",
                   help="Skip failed portfolios instead of aborting")
    return p


def main(argv=None):
    args = build_parser().parse_args(argv)

    csv_files = sorted(
        f for f in os.listdir(args.input_dir)
        if f.lower().endswith(".csv")
    )
    if not csv_files:
        print(f"No CSV files found in {args.input_dir}", file=sys.stderr)
        sys.exit(1)

    print(f"Found {len(csv_files)} portfolio CSV(s) in {args.input_dir}")
    print(f"Output dir: {args.output_dir}")
    print(f"Target: {args.target_reduction:.0f}% reduction by {args.target_year}")
    print()

    budget = _parse_budget(args.budget)
    os.makedirs(args.output_dir, exist_ok=True)

    summary_rows = []
    total_t0 = time.time()

    for i, fname in enumerate(csv_files, start=1):
        csv_path     = os.path.join(args.input_dir, fname)
        client_name  = os.path.splitext(fname)[0].replace("_", " ").title()
        client_slug  = os.path.splitext(fname)[0].lower()
        client_outdir = os.path.join(args.output_dir, client_slug)

        print(f"[{i}/{len(csv_files)}] {client_name} ({fname})")
        t0 = time.time()

        try:
            buildings = load_portfolio_csv(csv_path, budget)
            if not buildings:
                raise ValueError("No valid buildings in CSV")

            portfolio = PortfolioInput(
                client_name=client_name,
                buildings=buildings,
                target_reduction_pct=args.target_reduction,
                target_year=args.target_year,
                base_year=args.base_year,
                discount_rate=args.discount_rate,
                include_renewables=not args.no_renewables,
                include_electrification=not args.no_electrification,
            )
            roadmap = run_decarb_analysis(portfolio)
            _write_outputs(roadmap, client_outdir, client_slug)
            elapsed = time.time() - t0

            print(f"  ✓  {len(buildings)} bldgs | {len(roadmap.all_ecms)} ECMs | "
                  f"baseline {roadmap.baseline_co2_tons:,.0f} tCO₂e | "
                  f"{'targets met' if roadmap.target_met else f'gap S1 {roadmap.remaining_scope1_tons:,.0f}t / S2 {roadmap.remaining_scope2_tons:,.0f}t'} | "
                  f"{elapsed:.1f}s")

            summary_rows.append({
                "client":           client_name,
                "buildings":        len(buildings),
                "ecms_selected":    len(roadmap.all_ecms),
                "baseline_co2_t":   round(roadmap.baseline_co2_tons, 1),
                "reduction_pct":    round(roadmap.total_co2_reduction_pct, 1),
                "target_met":       roadmap.target_met,
                "remaining_gap_t":  round(roadmap.remaining_gap_tons, 1),
                "scope1_target_t":  roadmap.scope_targets["scope1"]["target_tons"],
                "scope1_gap_t":     roadmap.remaining_scope1_tons,
                "scope2_target_t":  roadmap.scope_targets["scope2"]["target_tons"],
                "scope2_gap_t":     roadmap.remaining_scope2_tons,
                "net_cost_usd":     round(roadmap.total_net_cost),
                "annual_savings_usd": round(roadmap.total_annual_savings),
                "portfolio_npv_usd": round(roadmap.portfolio_npv),
                "status":           "OK",
                "output_dir":       client_outdir,
            })

        except Exception as exc:
            elapsed = time.time() - t0
            msg = str(exc)
            print(f"  ✗  ERROR after {elapsed:.1f}s: {msg}", file=sys.stderr)
            if not args.continue_on_error:
                traceback.print_exc()
                sys.exit(1)
            summary_rows.append({
                "client": client_name, "status": f"ERROR: {msg}",
                "buildings": 0, "ecms_selected": 0,
            })

    # --- Write batch summary CSV ---
    summary_path = os.path.join(args.output_dir, "batch_summary.csv")
    if summary_rows:
        # Union of keys across rows so an ERROR first row doesn't drop metric columns
        fieldnames = list(dict.fromkeys(k for row in summary_rows for k in row))
        with open(summary_path, "w", newline="") as f:
            writer = csv.DictWriter(f, fieldnames=fieldnames, extrasaction="ignore")
            writer.writeheader()
            writer.writerows(summary_rows)

    total_elapsed = time.time() - total_t0
    ok  = sum(1 for r in summary_rows if r.get("status") == "OK")
    err = len(summary_rows) - ok
    print(f"\nBatch complete: {ok} OK, {err} errors — {total_elapsed:.1f}s total")
    print(f"Summary → {summary_path}")


if __name__ == "__main__":
    main()
