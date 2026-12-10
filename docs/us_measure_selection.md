# US measure selection: what it uses, and why removing the blanket credit changed it

Reproduced 10 December 2026 with a 100,000 sf Philadelphia office: 2,000,000 kWh and 45,000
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
| Forecast grid imports | 921.134 MWh | 1,180.941 MWh |
| NPV | -$283,539 | -$647,618 |

One measure dropped out: **REN-016, floating solar**. It costs $699,481 and saves $24,182 a year
after maintenance, over a 25-year life.

- With the credit: $489,637 net ÷ $24,182 = **20.2 years**, so it was kept.
- Without it: $699,481 ÷ $24,182 = **28.9 years**, longer than its life, so it is dropped.

Its 259.807 MWh a year of generation goes with it, which is the whole rise in MWh to procure.

Rooftop solar (REN-001) stays at 22.5 years. The heat pump (ELC-001) stays because
electrification is exempt from the payback test.

The NPV change of -$364,079 has three parts:

| Cause | Effect |
|---|---|
| Rooftop solar loses its credit | -$379,588 |
| Heat pump loses a credit it never qualified for | -$165,000 |
| Floating solar, itself NPV-negative, drops out | +$180,512 |

(The parts differ from the total by $3 because each is rounded.)

## Consequence

A project with a verified 30% credit shows better economics but does not bring REN-016 back.
That is conservative: an unconfirmed tax credit cannot reduce the MWh a buyer plans to procure.
