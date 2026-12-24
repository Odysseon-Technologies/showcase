# Status

Version 0.8.2, 2026-12-24. "Checked" names the evidence. Everything ran on one Windows 11 computer with synthetic data, except the forecast check on two open real data sets (ADR-022).

## Built and checked

| Part | Checked by |
|---|---|
| Database, migrations up and down | Fresh database from a clean copy of the files; models and migrations match |
| Two workspaces, five roles, tenant boundary | API tests with a second tenant on each group of routes; attack tests on the database role |
| Sign-in, sign-in limits, sessions, password change | API tests, browser run |
| Members: invite, role, switch off, password reset by link | API tests, browser run over HTTPS |
| Two-step sign-in, recovery codes, rule for the workspace | API tests, page tests, browser run over HTTPS |
| Server setup: HTTPS, daily backup with a trial restore, metrics, request limit | Ran on this computer with a test certificate |
| 50 people at once | Load test: 2,560 requests in one minute, no error |
| CSV and XLSX import with row errors | API tests, browser run with a faulty file |
| Days without a row: asked for, stored as zero only on that answer, never for a refused row | API and page tests, browser run |
| Matching of other column names and separators, confirmed by a person | Unit, API and page tests; browser run with a semicolon file |
| Forecast runs in the background: progress, cancel, restart | API tests, browser run for both workspaces |
| Seven models and a rule for sudden changes, model choice by three past periods, P10 to P90 | Unit tests; [final test on hidden weeks](EVALUATION.md) |
| Inventory, late and overdue inbound orders | API tests |
| Order quantities with reasons | Hand-calculated 24-unit case, late-arrival case |
| Projected stock per day with and without the order | API tests; the day it runs out equals the plan's shortage date |
| Summary of a plan to print | Page tests; printed from the browser run on one A4 page in both workspaces |
| Stock moves between locations, planned before orders | API and page tests; both ends keep their target |
| Forecast totals by location and category | API and page tests |
| Budget limit, exact and greedy | 1,500 random small cases equal to brute force |
| Override, revision, approval by a second person, CSV export | API tests, browser run |
| Stock health: unsold, excess, late orders, supplier dependence | API tests; for the first version, 776 answers were recomputed by a second program without a difference |
| Budget comparison for a plan | API tests; curve never covers less for more money |
| Replay of two ordering policies | API tests, browser run |
| Settings: policy, calendar, supplier terms, members | API tests, page tests |
| Web app: 11 working pages, sign-in, landing page | Page tests; browser run without console errors; pages also at phone width |
| Accessibility: light and dark theme, notes on hover and focus, date fields | axe-core with the WCAG 2.0 to 2.2 A and AA rules on 22 screens in light and 10 pages in dark theme, no findings; not yet tried by a person with a screen reader |
| One-container build, security headers | Built and used for the browser runs |
| Every forecast, order, budget, chart and page figure of the test workspaces | Recalculated from the raw files by a second program, about 2 million values; the faults found are fixed, see ADR-017 and ADR-018 |
| Backup and restore | Dump restored, row counts equal |

Commands: `uv run scripts/atlas.py test` runs all API and web tests. The browser run follows [DEMO_SCRIPT.md](DEMO_SCRIPT.md) and is not part of the automated tests.

## Not verified

- The CI workflow has never run, because GitHub does not run workflows that lie in a subfolder of a repository.
- macOS and Linux are untested outside the container.
- The server setup has not run on a public server.
- No load test beyond 50 people and 120 series, 2,000 pairs in one sales file, and these imports on this computer: 98,808 sales rows took 2 seconds to check and 13 to write; storing 396,192 days without a sale in the same step took 53 seconds more.
- No screen reader or outside accessibility test.
- No outside security test.

## Left out

| Part | Why |
|---|---|
| Promotions and holidays as model inputs | Stored only. Needs evidence that they help. |
| LightGBM or other feature models | The simple models must first be beaten on real data |
| Scheduled forecast runs | Runs are started by a person |
| Shelf life, cost of moves between sites, several suppliers per SKU | Outside the first release |
| ERP and POS connections | Outside the first release |
| Emails, single sign-on | Needs a service that the owner chooses. Links are handed over by hand. |
| Public deployment | Needs the owner's approval |

Security gaps are listed in [SECURITY.md](SECURITY.md).
