# ATLAS

**Know what to reorder, and why.** ATLAS turns sales history into a forecast, the forecast into a stock position, and the position into a purchase plan that fits suppliers and budget. A person approves every plan. ATLAS never contacts a supplier.

A first-party demonstration by Odysseon Technologies. All companies, products and numbers in it are synthetic.

![Replenishment planner](docs/images/planner.png)

Watch the [1-minute demo](docs/demo/atlas-demo.mp4), or read the [case study](docs/CASE_STUDY.md).

## What it does

| Step | What you get |
|---|---|
| Import | CSV and XLSX files, checked row by row. Files with other column names or separators are matched on screen. Nothing is written until you confirm. |
| Forecast | A model for each SKU and location, chosen by backtests on past weeks, with a P10 to P90 range. |
| Inventory | What is on hand, what is on its way, and how old the count is. |
| Plan | Order quantities with every step of the arithmetic, including pack size, minimum order, supplier capacity and budget, and a chart of the stock per day with and without the order. |
| Override | Change a quantity with a reason. The original suggestion is kept. |
| Approve and export | A second person approves. The export is a CSV draft with a recorded checksum. |
| Scenarios | Replay past demand under a fixed policy and a forecast-driven policy, side by side. |
| Evaluation | Accuracy against a simple baseline, by kind of demand, including where the baseline wins. |
| Stock health | Stock that does not sell, too much stock, late orders, days without stock, and goods that only one supplier can deliver. |
| Budget comparison | What a plan would cover with less money. |
| Summary to print | One page for the person who decides: cost, budget, shortages, forecast error, largest lines. |

Two workspaces ship with it: a wholesale distributor and a restaurant group. They share the code and differ only in their industry pack.

## Measured results

On 28 hidden days of synthetic data that were not used to choose the models:

| Workspace | Forecast | Error of single days (WAPE) | Error of the 28-day total |
|---|---|---:|---:|
| northwind-distribution | Chosen models | 21.7% | 10.6% |
| northwind-distribution | Seasonal-naive baseline | 28.2% | 12.8% |
| saffron-kitchens | Chosen models | 20.5% | 9.2% |
| saffron-kitchens | Seasonal-naive baseline | 29.0% | 13.0% |

The chosen models are better on single days and on the total of the period. They leave campaigns out, so the totals are 4% to 7% too low here. For slow sellers the total is much closer: 40.9% against 68.2%, and 43.6% against 91.9%. The P10 to P90 range contained 81% and 83% of days, with a target of 80%; for steady items alone it was 77% and 79%. Method, limits and how to reproduce: [docs/EVALUATION.md](docs/EVALUATION.md). These numbers say nothing about accuracy for a real business.

On two open sets of real sales the forecasts were much less exact, and about as good as a plain average of the last 28 days: the error in the total was 43% to 69% for a UK online shop and 24% to 29% for fresh food shops. See ADR-022 in [docs/DECISIONS.md](docs/DECISIONS.md).

## Run it

You need [uv](https://docs.astral.sh/uv/), Node.js 22.22 or newer, and Docker. The commands are the same in PowerShell, macOS and Linux, from this folder:

```
uv run scripts/atlas.py bootstrap   # install locked dependencies
uv run scripts/atlas.py db          # start PostgreSQL on port 5433
uv run scripts/atlas.py migrate
uv run scripts/atlas.py seed        # generate and load the synthetic data
uv run scripts/atlas.py users       # create demo users; you choose the password
uv run scripts/atlas.py dev         # API on port 8000, web app on port 5173
```

Open http://localhost:5173. Sign in with workspace `northwind-distribution` and email `planner@northwind-distribution.demo`, or use `approver`, `admin` or `viewer` in place of `planner`. The second workspace is `saffron-kitchens`.

Without Docker, install PostgreSQL 16, create a database, and set `ATLAS_DATABASE_URL` (see [.env.example](.env.example)).

Other commands: `test`, `evaluate`, and `reset-demo`, which only works on a local database with `ATLAS_ENV` set to `demo` or `test`.

To run the finished product as one container, see [docs/DEPLOYMENT.md](docs/DEPLOYMENT.md). For a guided tour, see [docs/DEMO_SCRIPT.md](docs/DEMO_SCRIPT.md).

## How it is built

```mermaid
flowchart LR
  B[Browser: React] -->|session cookie| A[FastAPI]
  A --> D[(PostgreSQL)]
  A -->|queue| W[Worker thread]
  W --> F[Forecast models]
  W --> D
  A --> P[Planning and budget allocation]
  P --> D
```

- `apps/api/app/domain`: forecasting, inventory, planning, allocation and simulation. Plain functions without a database.
- `apps/api/app/services`: load records, call the domain, store results.
- `apps/api/app/api`: HTTP routes. Every route checks the role, and every query is limited to the signed-in tenant.
- `apps/web`: the React app. Every number on screen comes from an API response.

API reference while it runs: http://localhost:8000/api/v1/docs

## Limits

- It is tested on synthetic data only.
- One API process with one worker. The job queue and the sign-in limit live in that process.
- Days marked as a promotion are left out of the forecast. Planned promotions and calendar events are stored, but they do not raise it.
- No connection to ERP or POS systems. Data comes in and goes out as files.

The full list is in [docs/STATUS.md](docs/STATUS.md).

## Documents

[Product](docs/PRODUCT.md) · [Status](docs/STATUS.md) · [Decisions](docs/DECISIONS.md) · [Security](docs/SECURITY.md) · [Deployment](docs/DEPLOYMENT.md) · [Demo script](docs/DEMO_SCRIPT.md) · [Evaluation](docs/EVALUATION.md) · [Case study](docs/CASE_STUDY.md) · [Third-party notices](THIRD_PARTY_NOTICES.md)

## Licence

No licence has been chosen yet, so all rights are reserved.
