"""
German two-bid pilot — Scope 2 evidence + co-benefits comparison.

Usage:
    .venv/bin/python de_pilot.py                       # all three buyer load cases, Munich
    .venv/bin/python de_pilot.py --load-case office --city Hamburg --annual-mwh 80000
    .venv/bin/python de_pilot.py --carbon-value none   # no monetised CO2 items
    .venv/bin/python de_pilot.py --profile client_profiles/ej_focused.json

Writes output/de_pilot/<load_case>.md and .json (output/ is git-ignored).
All bid data is ILLUSTRATIVE.
"""

import argparse
import json
import os

from src.impact_ppa.profiles import get_weights, load_profile
from src.impact_ppa.scope2.comparison import compare_bids, render_markdown
from src.impact_ppa.scope2.de_pilot import GERMAN_CITIES, LOAD_CASES, german_buyer, pilot_bids
from src.impact_ppa.scope2.hourly import DE_LU_ZONAL, EU_GO_MARKET_2015, RFNBO_STYLE

RULES = {"de_lu_zonal": DE_LU_ZONAL, "eu_go_market_2015": EU_GO_MARKET_2015, "rfnbo_style": RFNBO_STYLE}


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--load-case", choices=LOAD_CASES + ("all",), default="all")
    ap.add_argument("--city", choices=sorted(GERMAN_CITIES), default="Munich")
    ap.add_argument("--annual-mwh", type=float, default=100_000.0)
    ap.add_argument("--rule", choices=sorted(RULES), default="de_lu_zonal")
    ap.add_argument("--carbon-value", default="300",
                    help="€/tCO2 for monetised CO2 items (ASSUMPTION, unverified) or 'none'")
    ap.add_argument("--marginal-ef", type=float, default=None,
                    help="optional user-supplied marginal EF in tCO2/MWh (ASSUMPTION)")
    ap.add_argument("--profile", default=None, help="client profile JSON for co-benefit weights")
    ap.add_argument("--out", default=os.path.join("output", "de_pilot"))
    args = ap.parse_args(argv)

    carbon = None if args.carbon_value.lower() == "none" else float(args.carbon_value)
    weights = get_weights(load_profile(args.profile)) if args.profile else None
    cases = LOAD_CASES if args.load_case == "all" else (args.load_case,)
    os.makedirs(args.out, exist_ok=True)

    for case in cases:
        buyer = german_buyer(case, args.city, args.annual_mwh)
        comp = compare_bids(buyer, pilot_bids(carbon_value=carbon), weights=weights,
                            rule=RULES[args.rule], marginal_ef_t_per_mwh=args.marginal_ef)
        md = render_markdown(comp, title=f"German two-bid pilot — {buyer.name}")
        with open(os.path.join(args.out, f"{case}.md"), "w", encoding="utf-8") as fh:
            fh.write(md)
        with open(os.path.join(args.out, f"{case}.json"), "w", encoding="utf-8") as fh:
            json.dump(comp, fh, indent=2, default=str)
        for b in comp["bids"]:
            hm = b["scope2_accounting"]["proposed_view"]["hourly_matching"]
            print(f"[{case}] {b['name']}: hourly={hm['status']} "
                  f"no-storage={hm['matched_pct_no_storage']} with-storage={hm['matched_pct_with_storage']} | "
                  f"adopted: {b['scope2_accounting']['adopted_view']['instrument_qualification']['summary']} | "
                  f"co-benefits={b['cobenefits']['assessment']['composite_score']}")
    print(f"Reports written to {args.out}/")


if __name__ == "__main__":
    main()
