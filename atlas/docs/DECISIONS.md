# Architectural Decision Records

## ADR-001: Periodic-Review Order-Up-To Policy

**Status**: Accepted  
**Date**: 2025-01-15

### Context
Replenishment must translate demand forecasts and inventory position into discrete order quantities respecting supplier constraints.

### Decision
- **Policy**: Periodic review, order-up-to level (R, S) with lost-sales convention.
- **Review interval (R)**: 7 days default, configurable per SKU-location.
- **Protection period**: Lead time + review interval (covers demand until next receipt after next review).
- **Forecast demand over protection period**: Sum of daily forecast for `protection_period` days.
- **Safety stock**: `z * sigma * sqrt(protection_period)` where `z` maps to target service level (default 1.65 ≈ 95%), `sigma` = forecast RMSE from backtest. Safety stock is added to forecast demand **before** pack rounding. **Not built (corrected 2026-12-23):** the release uses a fixed buffer, `service_buffer_days` times the mean daily forecast, set per policy. The formula stays an open option that must first beat the fixed buffer in simulation on other seeds.
- **Sigma fallback (cold start / insufficient history)**: Use MAD of naive forecast errors on available history × 1.4826 (consistent estimator for sigma), or a configurable minimum safety stock days (default 7 days of mean demand) if history < 2 seasons.
- **Order-up-to level (S)**: `forecast_demand_over_protection_period + safety_stock` (not pack-rounded; S is a continuous target).
- **Order quantity calculation**:
  ```
  net_needed = max(0, S - position)
  order_qty = ceil(net_needed / pack_size) * pack_size
  ```
  - If `position >= S`, `net_needed = 0` → `order_qty = 0` (no order).
  - Pack rounding applied **after** netting against position.
- **MOQ**: Conditional — when `net_needed > 0`, order at least the MOQ, then round up to a whole number of packs (so an MOQ that is not a pack multiple still gives an orderable quantity). If `order_qty == 0`, MOQ does not force an order.
- **Lost-sales vs backorder**: **Lost sales** for projections.
  - *Rationale*: Most distributors treat unmet demand as lost (customer buys elsewhere). Backorder inflates future demand signals and overstates service level. Lost-sales is conservative for capital planning.

### Consequences
- Simple, auditable, no solver required for P0.
- Lost-sales assumption documented; can be toggled per tenant in P1.
- Safety stock preserved by inclusion before final pack rounding.
- Zero order when position already covers S; MOQ never forces unwanted order.

---

## ADR-002: Forecast Horizon and Evaluation Protocol

**Status**: Accepted  
**Date**: 2025-01-15

### Context
Forecasts must be produced at a consistent grain and evaluated honestly.

### Decision
- **Default horizon**: 28 days (4 weeks).
- **Configurable minimum**: 14 days (two review cycles).
- **Grain**: Daily, per SKU × location (site).
- **Backtest method**: Rolling-origin (walk-forward) with **at least 3 folds**.
  - Fold 1: train on days 1..T-28, test on T-27..T
  - Fold 2: train on days 1..T-56, test on T-55..T-28
  - Fold 3: train on days 1..T-84, test on T-83..T-56
  - (More folds if history permits)
- **Metrics per fold**: MAE, RMSE, MAPE (where demand > 0), bias (mean error).
- **Aggregate**: Mean across folds; report per-SKU and portfolio-level.
- **Model selection**: Candidate must beat seasonal-naive on MAE in ≥2 of 3 folds to be registered. **Not built (corrected 2026-12-23):** the release takes the lowest pooled WAPE over up to three folds, and the simpler model on a tie. A hurdle against seasonal-naive is an open option (see ADR-008).
- **Storage**: Backtest metrics are stored in `backtest_fold` and `model_metric`, linked to `forecast_run`.

### Consequences
- Prevents look-ahead leakage; matches production retrain cadence.
- 28-day horizon aligns with 7-day review + typical lead times (7–21 days).

---

## ADR-003: Technology Stack

**Status**: Accepted, amended by ADR-004  
**Date**: 2025-01-15

### Context
Choose a boring, maintainable stack that runs locally on Windows and Linux without paid services.

### Decision
| Layer | Choice | Version Lock | Rationale |
|-------|--------|--------------|-----------|
| Language | Python | 3.12.x | Current LTS, typing improvements |
| API Framework | FastAPI | 0.110.x | Async, OpenAPI, Pydantic 2 native |
| Validation | Pydantic | 2.7.x | Performance, strict mode |
| ORM | SQLAlchemy | 2.0.x | 2.0 API, async support |
| Migrations | Alembic | 1.13.x | Versioned, reversible |
| Database | PostgreSQL | 16 (Docker) | ACID, JSONB, window functions |
| Queue/Worker | ARQ + Redis | 0.23.x / 7.x | Async job queue, bounded concurrency |
| DataFrame | pandas | 2.2.x | Single dataframe lib (no Polars) |
| Forecasting | StatsForecast / statsmodels | latest compatible | Naive, seasonal-naive, ARIMA/ETS |
| Optimisation | OR-Tools | 9.8.x | CP-SAT for constrained planning (P1) |
| Testing | pytest | 8.2.x | Fixtures, parametrize, async |
| Frontend (later) | React + TypeScript + Vite | 18 / 5.4 / 5.x | Standard, fast HMR |
| Container | Docker Compose | v2 | Local dev/prod parity |

### Constraints
- **No GPU**, no paid APIs, no external model endpoints.
- All dependencies licenced for commercial use (MIT, Apache-2.0, BSD-3, PSF).
- Lock file: `requirements.lock` via `pip-tools` or `uv`.
- `THIRD_PARTY_NOTICES.md` maintained per release.

### Consequences
- Modular monolith: single FastAPI process + single background worker (ARQ with Redis, concurrency=1).
- React frontend added after G2; API-first design.

---

## ADR-004: Smaller runtime than first planned

**Status**: Accepted  
**Date**: 2026-12-23

### Context
ADR-003 listed Redis with ARQ, pandas, StatsForecast or statsmodels, and OR-Tools. None was needed for the first release, and each adds install size, a licence and something to operate.

### Decision
- **Jobs:** one worker thread inside the API process, with a queue of 16. The job row in PostgreSQL is the record of progress. On restart, running jobs are marked failed with the reason "interrupted" and queued jobs run.
- **Forecast models:** naive, seasonal-naive, weekday average (since ADR-017 also with a trend), moving average, Croston-SBA and exponential smoothing are written in this repository with their own tests.
- **Budget allocation:** a search written here with an exact and a greedy mode. Tests compare the exact mode with brute force on small cases. When it reaches its search limit it says so.
- Versions are pinned by `apps/api/uv.lock` and `apps/web/package-lock.json`, not by the table in ADR-003.

### Consequences
- The API must run as **one process**. The job queue and the sign-in limit both live in memory. More processes need a database claim step for jobs and a shared store for the limit.
- A long forecast shares the processor with web requests.

---

## ADR-005: Session in an HttpOnly cookie

**Status**: Accepted  
**Date**: 2026-12-23

### Decision
The web app relies on an HttpOnly, SameSite=Lax cookie and never stores the token. The API also accepts the same signed token as a bearer header for scripts and tests. The role is read from the database on every request, so removing a membership takes effect at once.

### Consequences
- Outside dev and test the cookie is only sent over HTTPS, and the API does not start without a real secret.
- Signing out raises the session number of the user, which ends all of their sessions, including copied tokens (changed by ADR-009).

---

## ADR-006: Prediction intervals from pooled backtest errors

**Status**: Accepted  
**Date**: 2026-12-23

### Context
Three folds give three errors per forecast day, too few for a quantile of one day.

### Decision
Pool the errors of all forecast days (first version: of each week, which gave ranges that were too narrow). Quantile positions use (n + 1) * q, as in split conformal prediction. Show P10 to P90 only when there are at least 20 errors; otherwise show no interval.

### Consequences
- Every forecast day has the same width around its forecast, although real error may grow with time. Changed by ADR-011.
- The errors come from the folds that also chose the model, so the interval can be too narrow. On separate synthetic data it held about 75% of days instead of 80%. ADR-011 replaces this rule.

---

## ADR-007: Uploaded files are kept on the batch, not in a staging table

**Status**: Accepted  
**Date**: 2026-12-23

### Decision
`import_batch.payload` holds the uploaded text and `validation_error` holds the refused rows. There is no table with one record per staged row. A commit checks the stored file again and writes valid rows in one transaction.

### Consequences
- A check that became stale between upload and commit is caught. The stored text is removed after the commit; the checksum stays.
- Files are limited in size, because each one is read whole.

---

## ADR-008: Weekday average in, Holt-Winters out

**Status**: Accepted  
**Date**: 2026-12-23

### Context
The first final test hid 28 days that had played no part in choosing models. The chosen models scored 30.9% WAPE against 28.2% for seasonal-naive in one workspace, and 28.7% against 29.0% in the other. Scores on the selection weeks had looked much better (25.6%), because the best of six models on few weeks is partly lucky.

Each model had similar error on both periods, so nothing leaked. The set had a gap: no model averaged the weekly pattern over several weeks. Holt-Winters had the highest error of all models except naive, but won on some series by chance.

### Decision
Add the mean of the same weekday over the last 8 weeks. Remove Holt-Winters. Both choices, and the interval change in ADR-006, were made on four other generated data sets (seeds 101 to 104, 960 series). There the error fell from 28.1% to 23.8%, with the baseline at 27.8%.

### Consequences
- On the final test the error is now 24.4% and 23.2%, against 28.2% and 29.0%.
- The final test period was looked at once before this change, so it is not perfectly untouched. The change itself was not tuned on it.
- Further model changes should be developed on other seeds in the same way.

---

## ADR-009: Tenant policies in PostgreSQL and a restricted role

**Status**: Accepted  
**Date**: 2026-12-23

### Context
The API connected as the database superuser, and only filters in the code kept tenants apart. One forgotten filter would have shown data of another tenant.

### Decision
- The API and its worker act as `atlas_app`. Row-level security limits it to the tenant that the signed session names, set for each transaction.
- Migrations, seeding and tests connect as the owner. The API container does not get the owner's password.
- Approvals, exports and audit events are append-only for `atlas_app`.
- Each user has a session number. Signing out or changing the password raises it, which ends all sessions.

### Consequences
- A new table needs a policy in `app/rls.py` and a call to `apply` in its migration. A test fails otherwise.
- Signing out on one device signs the user out everywhere.
- The code still filters by tenant. The policies are the second wall, not the first.

---

## ADR-010: Fixes after the external review

**Status**: Accepted  
**Date**: 2026-12-23

### Context
Three reviews examined the release. Each finding was checked against the code before a change.

### Decision
- Demand is rounded on the running total, not on each day. A slow item no longer runs out on paper weeks too early.
- A delivery counts as supply only up to the last day whose demand is in the target. It was one day too generous.
- A supplier priced in the currency of the workspace is preferred. Totals never add other currencies; such lines are counted separately.
- An approval names the version of the draft.
- The database shows the sign-in page only the workspace it names, never the list.

### Consequences
- Plans made before this change can show other shortage dates and quantities than new ones. Forecasts are unchanged.
- A client of the API must send `version` when it approves.

---

## ADR-011: Ranges that grow with the forecast

**Status**: Accepted, replaces the width rule of ADR-006
**Date**: 2026-12-23

### Context
The ranges of ADR-006 held 75% of days instead of 80%. They also had the same width on a quiet Monday and a busy Saturday, although errors are larger when more is sold.

### Decision
- Divide each past error by the square root of its forecast, take the quantiles, and multiply by the square root of the new forecast.
- Take the quantiles at 8% and 92%. The errors come from the periods that also chose the model, so they are a little too small. The wider quantiles make up for that.
- When more than one test day in ten had no sale, the range starts at zero.
- Fewer than 20 past errors still give no range.

### Evidence
Developed on seeds 201 to 204. Checked on seeds that played no part, before the published test ran: 80.2% of days inside for 28 days and 80.4% for 14 days (seeds 301 to 304), 80.0% and 79.9% (seeds 901 to 908). The score that rewards narrow and right ranges improved slightly as well.

### Consequences
- Slow sellers contain more than 90% of days, because a day without a sale is always inside a range that starts at zero.
- The 8% was measured on synthetic data. Real data needs the same check.

---

## ADR-012: Slow sellers are forecast at their average

**Status**: Accepted
**Date**: 2026-12-23

### Context
A review found that 124 of 240 slow series were forecast at zero although they kept selling. The model with the lowest WAPE was chosen, and for an item that sells on few days a forecast of zero has the lowest daily error. An item that is forecast at zero is never ordered again.

### Decision
- Items with intermittent or lumpy demand take the averaging model with the lowest squared error. That error is lowest for the average, which is what an order has to cover.
- An item counts as stopped, and is forecast at zero, only after at least 28 recorded days without a sale, and only when chance would explain that gap in fewer than 1 case in 100.
- A model that repeats the last day or week cannot forecast zero before that point.
- With too little history for a test, the average of the recent days is used instead of the last day. With almost no history there is no forecast.
- Days without a record and stockout days count neither as a sale nor as a day without one.
- The period error, the error in the total of a test period, is stored, shown, and decides the confidence of an order.

### Evidence
Period error of slow sellers on seeds 201 to 204: from 119% to 40% for 28 days, and from 116% to 53% for 14 days. Steady items did not change. Seeds 401 to 408 and 501 to 508, which played no part, gave 41% for 28 days and 53% to 54% for 14 days.

### Consequences
- The daily WAPE of slow sellers looks worse than before, because zero scored best there. The evaluation page therefore shows the period error first and separates the kinds of demand.
- Always using Croston was slightly better on this data (37.6%) but misses items that sell on certain weekdays only.
- The synthetic data marks a stockout only when a customer was turned away. For slow sellers those days are therefore days with demand, so leaving them out hides some of it (3% of days, about 13% of demand). Real stock records do not have this effect.

---

## ADR-013: The person who imports says what a day without a row means

**Status**: Accepted
**Date**: 2026-12-23

### Context
A day without a record is treated as missing (ADR-012). Many sales exports hold only the days with a sale. An item that sold 5 units every Monday was then forecast at 140 units for 28 days instead of 20, without any warning. Reading every gap as zero would be as wrong for a file with real gaps.

### Decision
- When a sales file has days without a row for an item that sells at its locations, the import page shows about how many and asks. Nothing is preselected, and the file cannot be imported from the page without an answer.
- "Nothing was sold" stores a zero for each of these days between the first and the last day of the file, also for items that are not in the file but sold at its locations before. Recorded days are never changed. The number is kept in the audit trail.
- "I do not know" leaves the days missing. The same file can be uploaded again later to change that answer.
- The first answer is refused while rows of the file were refused for their values, because the days of these rows had a sale. Rows of unknown SKUs or locations do not matter here.
- A caller of the API that sends no answer gets "unknown", as before.

### Consequences
- An item that was out of stock looks less popular when its days are stored as zero. The page warns when the file has no stockout column.
- One file can add at most 500,000 such days, so that the import ends in about a minute.

---

## ADR-014: Sales rows are added up, returns do not lower demand, supplier limits stay per location

**Status**: Accepted
**Date**: 2026-12-23

### Context
The owner asked for the usual practice in three open questions. Published guidance of planning vendors was read.

### Decision
- **Several rows for one SKU, location and day are added up.** Summing is the default of [Amazon Forecast](https://docs.aws.amazon.com/forecast/latest/dg/how-aggregation-works.html). Flags count when any row has them, and the price is the average per unit. Exact copies are added too, with a warning, because two equal invoices look the same as a repeated row. When one row of a day is refused, the whole day is, because its total would be too low.
- **Returns are left out of demand.** [Microsoft](https://learn.microsoft.com/en-us/dynamics365/supply-chain/demand-planning/tables) also reads a negative quantity as a return. [Lokad](https://www.lokad.com/blog/2010/10/25/reverse-supply-chain-gotcha-for-demand-forecasting/) and [Arkieva](https://arkieva.com/blog/forecasting-with-returns/) advise against subtracting them: a return arrives later than the sale and would make the forecast too low.
- **Supplier limits stay per SKU and location.** No common rule was found. Oracle ties them to item and supplier, Microsoft to the item and optionally the site, and none of the sources read says how several locations share them. The rule is therefore unchanged.

### Consequences
- Returned goods that can be sold again appear only through the next stock count.
- Orders of several locations can together exceed a supplier's limit. The buyer has to check this.

---

## ADR-015: Accounts, two-step sign-in and the server setup

**Status**: Accepted
**Date**: 2026-12-23

### Context
Before a pilot, people must be added and removed without a script, a lost password must be solvable, and a stolen password alone should not open an account. ATLAS has no email service, and none may be bought or connected without the owner.

### Decision
- **Links instead of emails.** An admin invites a person or resets a password and gets a link that works once, for 72 hours. The admin hands it over. Only a fingerprint of the link is stored, and the secret part stands after `#`, so it reaches no server log.
- **One workspace per person.** An address belongs to one workspace. Otherwise the admin of one workspace could reset a password that also opens another.
- **Two-step sign-in** with the usual six-digit codes of an authenticator app (RFC 6238) and one-time recovery codes. A code works once. An admin can require it for everybody in the workspace.
- **The secret of the second step is encrypted** in the database with `ATLAS_DATA_KEY`, which is kept outside the database. A stolen backup alone does not contain working secrets.
- **The operator creates the first admin** with `scripts/workspace.py`, and can let a locked-out admin in again. No page does this.
- **Requests wait for a database connection outside the threads.** In a load test with 50 people, waiting requests had filled all threads and the app stood still for 30 seconds. Now at most 20 requests use the database at once and the others queue; after 20 seconds they get a clear 503.
- **The server runs with a Compose overlay:** Caddy for HTTPS, and a daily backup that is restored into a scratch database and counted before it is kept.

### Consequences
- Whoever is admin can take over the accounts of their own workspace by resetting them. The audit trail shows it.
- Losing or changing `ATLAS_DATA_KEY` breaks two-step sign-in for everybody who uses it, until an admin or the operator resets it.
- The sign-in and request limits stay in the memory of the one API process. A restart clears them.

## ADR-016: The interface explains itself, and its linework is a gauge

### Decision
- **The lines in the page header show a figure.** All lines together are the whole. Solid blue lines are in order, dashed amber lines need work, and the figure stands beside them in words. A drawing that says nothing does not belong on a working page.
- **Every term has a short note,** in one glossary (`apps/web/src/notes.ts`). It appears on hover and on keyboard focus, closes with Escape, and "Explain this page" lists all notes of a page for people on a phone.
- **Each theme sets its own `color-scheme`.** With `light dark`, Windows in dark mode drew a white calendar icon on the light page, so date fields looked as if they could not be used.
- **A click on an empty date field starts at the day and opens the calendar.** Dates outside the allowed range cannot be picked, and the field says which days are allowed.
- **Motion is small and can be stopped.** It follows the system setting for reduced motion, and pages with constant motion have a pause button.

### Consequences
- A new label should get a note in the glossary, and a new page a figure for its lines.
- A moment is shown in the local time of the person, a plain date never moves.

---

## ADR-017: A model that follows slow changes

**Status**: Accepted
**Date**: 2026-12-24

### Context
All forecasts, orders and charts were recalculated from the raw files by a second program. The forecasts matched. But on demand that rises or falls slowly, the totals of 28 days were worse than those of the simple baseline. The weekday average uses eight weeks, so it lies about four weeks behind. It still won the model choice, because averaging lowers the error of single days.

### Decision
Add a seventh model: the weekday average, moved along half the slope of the last 56 days. The choice between the models stays as it was. Choosing by the error in totals was tried and rejected: it helped slow changes and made ordinary data worse.

The idea was developed on one set of data and then measured on data that had played no part (seeds 7001 to 7006 and seven artificial patterns). Error in the total of 28 days:

| Demand | Six models | Seven models | Baseline |
|---|---:|---:|---:|
| Synthetic workspaces, steady items | 12.1% | 11.4% | 12.7% |
| Synthetic workspaces, slow sellers | 38.2% | 38.2% | 72.1% |
| Wave over the year | 12.2% | 9.7% | 9.6% |
| Doubles in a year | 6.6% | 4.8% | 5.6% |
| Halves in a year | 10.4% | 8.7% | 10.3% |
| Flat | 4.2% | 4.5% | 7.2% |
| Jump of 50% three weeks before the end | 19.9% | 13.9% | 5.8% |
| One peak of three weeks | 29.0% | 29.2% | 5.8% |

### Consequences
- After a sudden jump or a short peak, "same as last week" is still better in the total. ATLAS shows both errors, and a person should look at such items. (Changed by ADR-020.)
- Flat demand is forecast slightly worse.
- Since 0.7.0 the model is left out for an item that sells less than a tenth of its usual amount on some weekday, because one sale on that day would look like a large jump. The published evaluation did not change.
- On the test period of EVALUATION.md, the error in the total of 28 days fell from 11.6% to 11.0% for the restaurants and rose from 13.0% to 13.3% for the distributor.

---

## ADR-018: Corrections after recalculating every figure

**Status**: Accepted
**Date**: 2026-12-24

### Decision
- **Sales after the stock count are taken off.** With a count from the 23rd and a plan for the 25th, the sales of the 24th no longer count as stock. Recorded sales are used where there are any, else the forecast.
- **Units owed to customers leave with the first delivery,** in the plan and in the chart of daily stock. Before, they looked like free stock.
- **Quantities are rounded to three decimals before they are rounded up to units.** Noise of the arithmetic could add a unit, and with it a pack.
- **A change of demand in the Scenario Lab is rounded on the running total,** as in plans since ADR-010.
- **Orders in another currency stay outside the budget** instead of blocking it.
- **An order that only the supplier's minimum makes large is pointed out** when the stock would last more than 180 days. The quantity stays, because a person decides.
- **Ages are counted from today on every page.** The pages for inventory and stock health counted from the newest count, so an old count looked fresh.
- **Import says what it did not read or would replace:** other sheets of a workbook, the rest of a cut-off file, days that are stored already, open orders missing from a newer file. Rows have the numbers that a spreadsheet shows.
- **The headline of the evaluation compares totals of a period,** not single days, because an order has to cover the total.

### Consequences
- Plans made before version 0.6.0 keep their figures.
- Two files for the same day still replace each other. Adding them up would count a corrected file twice.

---

## ADR-019: Spare stock elsewhere, and dates as people write them

**Status**: Accepted
**Date**: 2026-12-24

### Decision
- **A line that needs stock names other locations with more than their own target.** Spare is what is on the shelf, not reserved, above that target. Goods on their way do not count, and neither do locations whose need could not be judged. The line that runs short first is served first, so no unit is offered twice.
- **It stays a hint.** The order does not change, because the cost and the time of a move are unknown. (ADR-021 adds planned moves.)
- **Import accepts dates such as 23/12/2026,** also with dots or hyphens. One date with a number above 12 shows for the whole file whether the day or the month comes first. If no date shows it, or two disagree, these dates are refused. A guess could store months of sales on wrong days.
- **Flags may be yes or no, or 1 or 0.**

### Consequences
- A stock count written only as 05/12/2026 is refused with the advice to write 2026-12-05.

---

## ADR-020: Forecasts after sudden changes and campaigns

**Status**: Accepted
**Date**: 2026-12-24

### Context
ADR-017 left one weakness open. After a sudden jump or a short peak, the average of eight weeks still holds the old level. The model choice cannot correct this, because its test periods lie before the change. The promotion mark in the sales file was stored but not used.

### Decision
Three rules come before the model choice:

1. **Days marked as a promotion are left out,** like days without stock. The marks are ignored if fewer than 21 other days would remain in the last eight weeks, or none for some weekday. Then promotions are the usual sales.
2. **A peak or gap that is over is left out, also without a mark.** It must last 5 to 35 days, differ by at least 30% and seven standard errors, and the days on both sides of it must agree with each other. This also covers an empty shelf that nobody recorded.
3. **After a change that has not come back, the average since the change is used.** At least 14 days must have passed, and they must differ from the 21 days before by 30% and five standard errors.

Rules 2 and 3 do not apply to items that sell on few days. The reason beside the forecast says which rule was used and how many days were left out.

A model is also no longer chosen if it passed the test on past weeks but lacks the days it needs now. Such an item had no forecast before, although other models could give one.

The limits were chosen on development data and then measured once on data that had played no part (six new seeds, and 150 artificial series for each pattern). Error in the total of 28 days:

| Demand | Version 0.7.0 | Now | Same as last week |
|---|---:|---:|---:|
| Synthetic workspaces, steady items | 11.8% | 10.3% | 13.5% |
| Synthetic workspaces, slow sellers | 38.3% | 38.3% | 70.4% |
| Flat | 3.8% | 3.8% | 6.8% |
| Doubles or halves within a year | 4.4% and 8.8% | 4.4% and 8.8% | 5.9% and 10.6% |
| Yearly wave | 9.0% | 9.2% | 8.7% |
| Jump of 50% three weeks ago | 13.3% | 4.8% | 5.5% |
| Doubled two weeks ago | 29.3% | 4.1% | 4.9% |
| Fell by 40% three weeks ago | 27.1% | 7.8% | 8.5% |
| Jump of 30% five weeks ago | 4.8% | 3.5% | 5.5% |
| Ten days of empty shelf, not recorded | 16.8% | 4.5% | 6.9% |
| Peak of three weeks that ended three days ago | 44.8% | 7.5% | 40.3% |
| Peak of three weeks that ended two weeks ago | 31.1% | 5.2% | 6.5% |
| Campaign still running at the forecast, marked | 45.1% | 5.6% | 80.9% |
| **Campaign still running at the forecast, not marked** | **45.1%** | **80.2%** | **80.9%** |

### Consequences
- **A rise that is still going on and is not marked as a promotion is taken as lasting. If it then ends, the forecast is far too high.** Sales alone cannot tell a campaign from a new level. The reason in the forecast and in the plan says so, names the level before, and asks for the mark. The plan line carries the note "sudden change".
- The forecast is for days without a campaign. For a planned campaign the user enters a demand change in the plan.
- A campaign that did become the new level is noticed late if it stays marked.
- The errors shown for past weeks in the app also leave these days out, so they describe usual days. The published evaluation keeps the campaign days in the hidden weeks. There the error in the total fell from 13.3% to 10.7% and from 11.0% to 9.2%.
- In that evaluation the forecasts are 4% to 7% too low, because they leave campaigns out. For steady items the P10 to P90 range now holds 77% and 80% of the days, below the 80% it aims at in one workspace.

---

## ADR-021: Stock moves before orders

**Status**: Accepted
**Date**: 2026-12-24

### Decision
- **A new plan can take the number of days a stock move takes.** Without it, spare stock stays a hint (ADR-019). ATLAS does not assume a time.
- With it, spare stock goes to the locations that run short first. Both ends are then calculated again: the sender without the units, the receiver with them as an arrival. A sender always keeps its own target stock.
- **A move is kept only if it makes the order smaller,** or covers part of a need that no order covers. A move that comes too late, or that leaves the supplier's minimum order as large as before, is dropped, and its units are offered to the next location that is short.
- Moves are planned before the budget is applied. They are part of the approved plan and have their own export.

### Consequences
- The cost of a move is not known and not shown. The plan says so.
- ATLAS assumes that every location can send to every other one.
- Changing an order by hand does not change the moves.

---

## ADR-022: Check on real sales, no forecast that repeats one week, and huge days

**Status**: Accepted
**Date**: 2026-12-24

### Context
All earlier measurements used generated data. Two open sets of real sales (both CC BY 4.0) were used to check them: [Online Retail II](https://archive.ics.uci.edu/dataset/502/online+retail+ii), a UK online shop, and [FreshRetailNet-50K](https://huggingface.co/datasets/Dingdong-Inc/FreshRetailNet-50K), fresh food shops with stockouts and promotions. The rules of the test were written down before the first result.

### Decision
- **A model that repeats the last day or the last week is no longer chosen** while another model can forecast. It is still measured, as the comparison. One unusual day in that week would set the whole forecast.
- **Up to three huge days are left out.** A model averages the last weeks, so a rare large order was spread over all days as if it were usual sales. Now days that each sold more than three times as much as every other of the last 77 recorded days are left out. More than three stay, because then they are part of the business. This does not apply to items that sell on few days. Leaving out only one day was tried first. It failed with two or three, and on periods of 2010 that nobody had looked at it was slightly worse (45.8% against 45.6%, average of three tests).
- Two other ideas were rejected. Reading frequent promotions as usual sales made the forecast after a real campaign worse (13.9% to between 16.5% and 26.2%). A fixed model for short histories helped only in the fresh food data, where sales happened to rise.

Error in the total of the period. The changes were developed on some products and periods. This table shows others that nobody had looked at:

| Data | Days | Version 0.8.1 | Now | Average of the last 28 days |
|---|---:|---:|---:|---:|
| Online shop, 500 products, 4 periods | 28 | 69.2% | 69.2% | 75.0% |
| The same with a history of 83 days | 14 | 74.7% | 74.5% | 72.8% |
| Fresh food, 5000 products in shops | 14 | 26.4% | 26.2% | 26.4% |
| Fresh food, 5000 products in shops | 28 | 28.6% | 28.6% | 26.3% |
| Generated data | 28 | 10.2% | 10.2% | 11.5% |
| Generated data with a history of 83 days | 14 | 11.1% | 10.9% | 12.9% |
| Generated data with one huge day | 28 | 49.6% | 9.6% | 72.6% |

In the online shop these are products that sell less often. For the 500 that sell most often, used to develop the changes, the error fell from 45.2% to 43.1%, against 43.8% for the average.

### Consequences
- **On real sales ATLAS is about as good as a plain average, not better.** The advantage in EVALUATION.md comes from data with clear weekly patterns. In the online shop, the total of a product typically changed by half from one period to the next, and past sales did not announce it.
- On most items nothing changes. The gain is in single forecasts that were far off.
- On generated steady sales with two or three days of ten times the usual amount, the error is 3% to 4%, against 32% and 38% in version 0.8.1. Days of about four times the usual amount are below the limit and still raise the forecast by 5% to 15%.
- A real jump to more than three times the usual sales is noticed up to three days later, because its first days look like huge orders.
- **A large order that returns once a month is left out too.** The reason beside the forecast says that days were left out. A person has to add such an order.
- The data sets are not part of this repository. The forecasts were calculated with the code of ATLAS, not through its import.
