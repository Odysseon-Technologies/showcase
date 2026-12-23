# Demo script

About ten minutes. Set up as in the [README](../README.md) first. Say at the start: **all data here is synthetic, and the companies do not exist.**

Save this as `sales-december.csv` for step 1. It has two sales on one day, a return, and a row with two mistakes:

```
date,sku_code,location_code,quantity_sold,stockout_flag,promotion,unit_price
2026-12-01,SKU-001,WH-01,5,False,False,1
2026-12-01,SKU-001,WH-01,3,False,False,1
2026-12-01,SKU-001,WH-01,-1,False,False,1
2026-12-01,SKU-999,WH-01,four,False,False,1
```

| # | Do this | Point out |
|---|---|---|
| 1 | Sign in to `northwind-distribution` as `planner`. **Import**: choose "Sales history" and check the file. | Sales of one day are added up and returns are left out. Each problem names its row and column. Nothing was written. Do not import other files now: a plan made before new data cannot be approved. |
| 2 | **Forecasts**: press "New forecast", then "Run forecast". Choose a SKU and location. | It takes seconds. The page says why the model was chosen and how often its range was right in tests. |
| 3 | **Evaluation**. Open "What the measures mean" if asked. | The chosen models against a simple baseline. Filter by "Simple baseline chosen" to show where a simple method was best. |
| 4 | **Planner**: "New plan", name it, budget `6000000`. | The notice compares the limited plan with the unlimited one, and says how much need is left uncovered. |
| 5 | Open the first line. | The chart shows the stock per day with and without the order. Below it is the full arithmetic: lead time, review interval, safety stock, position, pack size. "Late inbound" means an open order arrives after the shortage starts. |
| 6 | Change the quantity and give a reason. | The original suggestion is kept. |
| 7 | "Open in approvals". | The planner has no approve button. |
| 8 | Sign in as `approver`. **Approvals**: approve, then "Export CSV". | The history names every person and change. The CSV is a draft order list. ATLAS sends nothing to suppliers. In **Planner**, "Summary to print" gives one page for a manager. |
| 9 | Sign in to `saffron-kitchens` as `planner`. **Settings**, then **Planner**. | A restaurant group with other units, a shorter horizon and perishable goods. The code is the same; only the industry pack differs. |
| 10 | **Scenarios**: compare policies with 5 days of extra supplier delay. | Both policies face the same past sales. It replays the past and does not predict savings. |

## Questions to expect

- **Will it be this accurate for us?** Nobody can say before testing on your data. The first step is a read-only backtest on your history.
- **Can it order automatically?** No, by design.
- **What if there is little history?** With less than about three months, ATLAS cannot compare models. It uses a plain average of the recent days and marks the result as low confidence. With only a few recorded days there is no forecast. An item without sales gets no order suggestion.
- **Does it use promotions?** They are stored but the models do not use them yet.

## A real pilot

1. Export files from your ERP or POS, match their columns on the import page, and agree what stockouts and returns mean.
2. Backtest on your history, read-only.
3. Run beside your current process and compare suggestions.
4. Start with plans that a person approves.
