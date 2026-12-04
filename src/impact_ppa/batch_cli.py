#!/usr/bin/env python3
"""
Impact PPA Co-Benefits Agent — Batch mode (Section 13.2).

Reads a CSV of projects, runs each through the orchestrator, generates
individual outputs and a combined RFP comparison workbook.

Usage:
    .venv/bin/python batch.py --input examples/sample_projects.csv

    .venv/bin/python batch.py --input rfp_bids.csv \\
        --profile client_profiles/enterprise_tech_buyer.json \\
        --enterprise-tech-buyer-overlay --comparison-only
"""

import argparse
import csv
import json
import os
import sys
from datetime import datetime

from dotenv import load_dotenv

load_dotenv()


from src.impact_ppa._enums import OFFTAKE_MAP, TECH_MAP
from src.impact_ppa.logging_audit import log_run_complete, log_run_error, log_run_start, logger
from src.impact_ppa.models import ProjectProfile
from src.impact_ppa.orchestrator import run_impact_analysis
from src.impact_ppa.output.excel_rfp_scorer import generate_rfp_comparison
from src.impact_ppa.output.excel_workbook import generate_workbook
from src.impact_ppa.output.pdf_onepager import generate_onepager
from src.impact_ppa.profiles import get_weights, load_profile
from src.impact_ppa.serialiser import result_to_dict


# ---------------------------------------------------------------------------
# CSV loader
# ---------------------------------------------------------------------------

def load_projects_from_csv(filepath: str) -> list:
    """
    Load ProjectProfile objects from a CSV file.

    Required columns : name, lat, lng, state, capacity_mw, tech, offtake
    Optional columns : county, term, cod, developer, capacity_factor
    """
    projects = []
    with open(filepath, newline="", encoding="utf-8") as fh:
        reader = csv.DictReader(fh)
        for i, row in enumerate(reader, 1):
            try:
                cf = row.get("capacity_factor", "").strip()
                projects.append(ProjectProfile(
                    name=row["name"].strip(),
                    latitude=float(row["lat"]),
                    longitude=float(row["lng"]),
                    state=row["state"].strip(),
                    county=row.get("county", "").strip(),
                    capacity_mw=float(row["capacity_mw"]),
                    technology=TECH_MAP[row["tech"].strip()],
                    offtake_structure=OFFTAKE_MAP[row["offtake"].strip()],
                    contract_term_years=int(row.get("term", 15) or 15),
                    cod_year=int(row.get("cod", 2027) or 2027),
                    developer=row.get("developer", "").strip() or None,
                    capacity_factor=float(cf) if cf else None,
                ))
            except (KeyError, ValueError) as exc:
                print(f"  WARNING: skipping row {i} — {exc}", file=sys.stderr)
    return projects


# ---------------------------------------------------------------------------
# Argument parsing
# ---------------------------------------------------------------------------

def _parse_args(argv=None):
    parser = argparse.ArgumentParser(
        description="Batch Impact PPA Analysis — analyze multiple projects from CSV",
    )
    parser.add_argument("--input",            required=True,
                        help="Path to CSV file with projects")
    parser.add_argument("--output-dir",       default="output/batch/",
                        help="Root output directory (default: output/batch/)")
    parser.add_argument("--profile",          default=None,
                        help="Client profile JSON path")
    parser.add_argument("--enterprise-tech-buyer-overlay", action="store_true",
                        help="Enable Enterprise Tech Buyer overlay for all projects")
    parser.add_argument("--comparison-only",  action="store_true",
                        help="Skip individual PDFs; only generate comparison workbook")
    parser.add_argument("--formats",          nargs="+", default=["pdf", "excel"],
                        choices=["pdf", "excel", "json"],
                        help="Per-project output formats (default: pdf excel)")
    return parser.parse_args(argv)


# ---------------------------------------------------------------------------
# Main
# ---------------------------------------------------------------------------

def main(argv=None):
    args = _parse_args(argv)

    # Load profile
    profile = None
    weights = None
    if args.profile:
        profile = load_profile(args.profile)
        weights = get_weights(profile)
        if profile.get("enable_enterprise_tech_buyer_overlay"):
            args.enterprise_tech_buyer_overlay = True
        logger.info("Loaded profile: %s", profile.get("client_name", args.profile))

    # Load projects
    projects = load_projects_from_csv(args.input)
    if not projects:
        print("No valid projects found in CSV — exiting.", file=sys.stderr)
        sys.exit(1)

    print(f"\nLoaded {len(projects)} projects from {args.input}")
    print()

    # Create batch output directory
    timestamp = datetime.now().strftime("%Y%m%d_%H%M%S")
    out_dir   = os.path.join(args.output_dir, f"batch_{timestamp}")
    os.makedirs(out_dir, exist_ok=True)

    results  = []
    failures = []

    for i, project in enumerate(projects, 1):
        print(f"[{i}/{len(projects)}] Analyzing: {project.name} ...")
        run_id = log_run_start(project.name, project.latitude, project.longitude, project.state)

        try:
            result = run_impact_analysis(
                project=project,
                census_api_key=os.getenv("CENSUS_API_KEY", ""),
                eia_api_key=os.getenv("EIA_API_KEY", ""),
                weights=weights,
                enable_enterprise_tech_buyer_overlay=args.enterprise_tech_buyer_overlay,
            )
        except Exception as exc:
            log_run_error(run_id, project.name, exc)
            print(f"  FAILED: {exc}", file=sys.stderr)
            failures.append((project.name, str(exc)))
            continue

        results.append(result)

        ej_flag  = " [EJ]"  if result.ej_community_flag    else ""
        ira_flag = " [IRA]" if result.ira_energy_community else ""
        print(f"  Score: {result.composite_score:.1f}/100  "
              f"NPV: ${result.grand_unified_npv:,.0f}{ej_flag}{ira_flag}")

        # Per-project outputs
        proj_files = []
        if not args.comparison_only:
            slug     = project.name.lower().replace(" ", "_")
            proj_dir = os.path.join(out_dir, slug)
            os.makedirs(proj_dir, exist_ok=True)

            if "pdf" in args.formats:
                p = os.path.join(proj_dir, "impact_onepager.pdf")
                generate_onepager(result, p)
                proj_files.append(p)

            if "excel" in args.formats:
                xp = os.path.join(proj_dir, "full_analysis.xlsx")
                generate_workbook(result, xp)
                proj_files.append(xp)

            if "json" in args.formats:
                jp = os.path.join(proj_dir, "analysis_result.json")
                with open(jp, "w", encoding="utf-8") as fh:
                    json.dump(result_to_dict(result), fh, indent=2)
                proj_files.append(jp)

        log_run_complete(run_id, result, proj_files, weights)

    # RFP comparison workbook
    print()
    if results:
        comparison_path = os.path.join(out_dir, "rfp_comparison.xlsx")
        print("Generating RFP comparison workbook ...")
        generate_rfp_comparison(results, comparison_path)
        print(f"  Comparison saved → {comparison_path}")

    if failures:
        print(f"\n  {len(failures)} project(s) failed:")
        for name, err in failures:
            print(f"    - {name}: {err}")

    # Final ranking table
    if results:
        ranked = sorted(results, key=lambda r: r.composite_score, reverse=True)
        print()
        print("=" * 72)
        print("  PROJECT RANKING BY COMPOSITE SCORE")
        print("=" * 72)
        for rank, r in enumerate(ranked, 1):
            ej  = " [EJ]"  if r.ej_community_flag    else ""
            ira = " [IRA]" if r.ira_energy_community else ""
            print(f"  {rank}. {r.project.name:<36} {r.composite_score:>5.1f}/100  "
                  f"${r.grand_unified_npv:>13,.0f}{ej}{ira}")
        print()

    return results


if __name__ == "__main__":
    main()
