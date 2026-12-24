# Case study: a reorder decision you can check

**A first-party demonstration by Odysseon Technologies on synthetic data. There is no customer, and nothing here is a claim of savings.**

## Problem

A distributor with two warehouses and hundreds of products must decide each week what to reorder. Sales, stock, supplier terms and open orders sit in separate files. Rules of thumb hide their assumptions, and a forecast alone does not say what to buy.

## Approach

1. **Check the data first.** Files are checked row by row. A missing day is never read as zero demand, and a stockout day is not read as low demand.
2. **Measure against a simple method.** Every model is compared with "same weekday last week" on past weeks, for each SKU and location.
3. **Show the arithmetic.** An order quantity comes with its lead time, safety stock, stock position, pack size and minimum order.
4. **Respect limits.** With a budget, an exact search picks the lines that cover the most urgent need, and is compared with a simple most-urgent-first split.
5. **Keep a person in charge.** Whoever made or changed a plan cannot approve it. Approved plans cannot be changed, only revised.

## Measured results

On 28 hidden days, 120 series in each workspace ([method and full numbers](EVALUATION.md)):

| Workspace | Chosen models (WAPE) | Baseline (WAPE) | Chosen model better, of 120 | Baseline better |
|---|---:|---:|---:|---:|
| Distributor | 21.7% | 28.2% | 94 | 26 |
| Restaurant group | 20.5% | 29.0% | 98 | 22 |

## What we learned

Our first figures looked good because they were measured on the same weeks that had chosen the models. On weeks that played no part, the chosen models were worse than the baseline for the distributor (30.9% against 28.2%). The cause was a gap: no model averaged the weekly pattern over several weeks, and one complex model kept winning by chance. We developed the fix on other generated data sets, removed the complex model, and only then measured again. Details are in [ADR-008](DECISIONS.md).

In the demo plan, the exact budget search left as many units uncovered as the simple split did. It guarantees the best answer, but on this data that was no better.

## Limits

- Synthetic demand has cleaner patterns than real demand.
- The forecast leaves campaign days out. If campaigns come in the forecast weeks, it is too low, by 4% to 7% in the final test.
- A campaign that is still running and is not marked as a promotion is taken as the new level. The forecast is then far too high (ADR-020).
- Substitutes, shelf life and the effect of a planned promotion are not modelled. Past promotion days are left out. A plan can move spare stock between sites before it orders, but it does not know what a move costs.

## Adapting it

A new business needs its files mapped to six templates and an industry pack that sets units, horizon and default policy. The first step with real data is a read-only backtest.

Contact: Odysseon Technologies.
