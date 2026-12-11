# US measure selection: what it uses, and why removing the blanket credit changed it

Reproduced 11 December 2026 by running the code before and after the change on one building: a 100,000 sf Philadelphia office: 2,000,000 kWh and 45,000
therms a year, high-cost measures allowed, $1,000,000 gross budget.

## How measures are chosen

| Step | Economics used | Where |
|---|---|---|
| Keep or drop a measure | **Net of utility rebates**: simple payback must be within the measure's life. Electrification is exempt | `_worth_keeping`, `src/us_engine.py` |
| Choose between exclusive alternatives | **Net of utility rebates**: best NPV | `analyse_building_ctx` |
| Loading order | **Net of utility rebates**: shortest payback first, within efficiency, then electrification, then generation | `analyse_building_ctx` |
| Phase | **Net of utility rebates**: payback of 3 years or less, 7 or less, longer | `_compute_metrics` |
| Rank measures for a budget | **Net of utility rebates**: NPV per tonne | `_bundle_mac`, `src/budget.py` |
| Fit within the budget | **Gross capex only** | `build_funded_package` |

A federal solar credit is applied after all of these, so it changes net capex, payback and NPV
but never the measures, phases or MWh. Before 10 December 2026 the 30% credit was part of net
cost, so it affected every step except the budget test.

## When selection is rerun

Only when the user chooses **Analyze building**, or **Recalculate** on a saved scenario. Editing
an input does not rerun it. Opening a saved scenario never does. Within one run, measures that fail
the payback test once interactions are counted are dropped and the sequence is run again, up to
four times.

## What changed in this case

| | With the blanket 30% | Now |
|---|---|---|
| Measures | 26 | 25 |
| Gross capex | $2,958,567 | $2,259,086 |
| On-site generation | 765.925 MWh | 506.118 MWh |
| Electricity demand after retrofit | 1,687.059 MWh | 1,687.059 MWh |
| Forecast grid imports | 921.134 MWh | 1,180.941 MWh |
| NPV | -$283,534 | -$647,611 |

Each solar option lasts 25 years, and must pay back within that:

| Measure | Payback with the 30% | Payback now | Now |
|---|---|---|---|
| REN-001 rooftop solar | 15.6 years | 22.5 years | Kept |
| REN-016 floating solar | 20.2 years | **28.9 years** | Dropped |
| REN-002 carport solar | 22.1 years | **31.5 years** | Dropped |

**Floating solar** is the measure that left the roadmap. It costs $699,481 and saves $24,182 a year
after maintenance: $489,636 net ÷ $24,182 = 20.2 years with the credit, $699,481 ÷ $24,182 = 28.9
without. Its 259.807 MWh a year goes with it, which is the whole rise in MWh to procure. It would
stay at a 14% credit and drops at 13%.

**Carport solar** explains why nothing replaced it. It was not in the old roadmap, because floating
solar came first in the loading order and filled the on-site generation limit (half of electricity
use). With floating solar removed but the credit kept, the old code added 295.235 MWh of carport
solar and imports *fell* to 885.706 MWh. Without the credit it fails the payback test too.

The heat pump (ELC-001) stays because electrification is exempt from the payback test.

The NPV change of -$364,077 has three parts:

| Cause | Effect |
|---|---|
| Rooftop solar loses its credit | -$379,588 |
| Heat pump loses a credit it never qualified for | -$165,000 |
| Floating solar, itself NPV-negative, drops out | +$180,511 |

## Consequence

A project with a verified 30% credit shows better economics but does not bring REN-016 back.
That is conservative: an unconfirmed tax credit cannot reduce the MWh a buyer plans to procure.

## Floating solar now needs a confirmed pond

The old 921 MWh assumed floating solar at a site nobody had confirmed has a pond: the model offered
it to any office, industrial or government building and sized it at 22% of remaining grid electricity.
From 11 December 2026 it is considered only if the user confirms a suitable pond or basin, on the
building form or in the `has_pond` column of the portfolio CSV. Confirming one does not add
it here, because it still fails the payback test.

Its size is still that 22% estimate, not based on the pond's area.
