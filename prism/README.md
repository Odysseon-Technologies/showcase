# PRISM

PRISM reads invoices, orders and delivery notes, checks the arithmetic, compares them with each other, and shows a person exactly where every number came from before anyone relies on it.

![A wrong total, traced to its place on the page](docs/screenshots/review-wrong-total.png)

Watch the [2-minute demo](docs/demo/prism-demo.mp4), or read the [case study](docs/CASE_STUDY.md).

A first-party demonstration by [Odysseon Technologies](https://odysseontech.pages.dev). All companies, people and documents in this repository are fictional. PRISM never makes a payment.

## What works today

1. Upload a PDF, PNG or JPEG. Damaged, locked, oversized or disguised files are refused with a reason.
2. A background worker reads it. Digital PDFs are read directly. Scans and photos go through a real OCR engine that runs on this computer.
3. PRISM finds the vendor, numbers, dates, amounts and line items on invoices, purchase orders, goods receipts and delivery notes, and remembers where each one sits on the page.
4. It checks the sums with exact decimal arithmetic, and flags missing details and possible duplicates.
5. It compares every invoice line with the order and the accepted deliveries: too many units, a higher price, an item nobody ordered, goods that never arrived. Orders and deliveries can also be imported from a CSV file.
   In a freight workspace, a bill waits until a delivery note proves the shipment arrived.
6. A reviewer sees the page beside the values, corrects a mistake, adds or removes a line, or says what an unknown document is. The checks run again.
7. A reviewer sends the invoice for approval, and a second person approves or rejects it. Nobody can approve an invoice they worked on. Approval uses up the goods, and any later change that matters cancels it.
8. Approved invoices are exported to a CSV or JSON file, once each. PRISM records who exported what.
9. Every step is kept in a history that the application is not able to edit or delete.

How well it reads is measured and published: 97% of values on designs it was set up for, 40% on designs it had never seen, where every document went to a person. See [docs/EVALUATION.md](docs/EVALUATION.md).

An export is a file, not a payment and not an entry in anyone's accounts. For what is missing, see [docs/STATUS.md](docs/STATUS.md).

## Start it

You need Python 3.9 or newer, Node.js 22 or newer, and PostgreSQL 16 or newer installed. Docker is not needed.

| | Windows PowerShell | Linux or macOS |
|---|---|---|
| Set up, first time only | `.\prism bootstrap` | `./prism bootstrap` |
| Start | `.\prism dev` | `./prism dev` |
| Run the tests | `.\prism test` | `./prism test` |
| Score the reading accuracy | `.\prism evaluate` | `./prism evaluate` |
| Click through it in a real browser (needs Edge or Chrome) | `.\prism browser-test` | `./prism browser-test` |
| Back up everything | `.\prism backup` | `./prism backup` |
| Reset the demo. This deletes everything in the demo workspaces, your own uploads too | `.\prism reset-demo` | `./prism reset-demo` |

Then open <http://localhost:8010>. Choose a demo person on the sign-in page. Their shared password is `PRISM_DEMO_PASSWORD` in `.env`.

Setup creates a private database and Python in `~/.prism-dev`. It does not touch any other PostgreSQL database on the computer. Only Windows has been tested so far.

## How it fits together

```mermaid
flowchart LR
  P[Person in a browser] --> API[Web server]
  API --> DB[(PostgreSQL: values, evidence, history, waiting work)]
  API --> FILES[Private files]
  WORKER[Worker] -->|takes the next document| DB
  WORKER --> READ[Separate reading process: PDF text or OCR, then rules]
  READ -->|values with their place on the page| WORKER
  WORKER --> CHECK[Checks: sums, duplicates, order, delivery]
  CHECK --> DB
```

One program with a separate worker, one database, no outside services. The labels and columns PRISM looks for are settings in `config/schemas`, so a new wording needs no new code.

## Where things are

| Path | What it is |
|---|---|
| `apps/api/app/pipeline` | Reads files: safe child process, text layer, OCR, extraction rules |
| `apps/api/app/domain` | Business rules: number and date parsing, arithmetic checks, matching, list import, document states |
| `apps/api/app/services` | Upload, background processing, corrections, orders and deliveries, approval, export, history |
| `apps/api/app/api`, `security` | Web API, sign-in and roles |
| `apps/web/src` | The screens |
| `config/schemas` | What an invoice, order and receipt look like: fields and the labels vendors use for them |
| `fixtures` | Synthetic documents and their correct answers, and lists of orders and deliveries |
| `apps/api/tests`, `apps/web/e2e` | Automated tests, and tests in a real browser |
| `docs` | [Product](docs/PRODUCT.md), [status](docs/STATUS.md), [plan](docs/BUILD_PLAN.md), [decisions](docs/DECISIONS.md), [security](docs/SECURITY.md), [deployment](docs/DEPLOYMENT.md), [accuracy](docs/EVALUATION.md), [API](docs/API.md), [demo script](docs/DEMO_SCRIPT.md), [case study](docs/CASE_STUDY.md) |

The API description is served at `/api/v1/openapi.json` while PRISM is running.
