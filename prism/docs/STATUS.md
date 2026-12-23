# Status

Updated 24 December 2026. "Verified" means an automated test or a check in the running application, on Windows 11.

## Done and verified

| Part | Evidence |
|---|---|
| Sign-in, five roles, two separate workspaces | `test_safety.py`, `test_review.py` |
| Safe upload of PDF, PNG and JPEG, with clear refusals | `test_safety.py` |
| Background worker with retries, time limit and recovery after a crash | `test_safety.py` |
| Digital PDF reading and real OCR for scans and photos | `test_extraction.py`, [EVALUATION.md](EVALUATION.md) |
| Invoices, with each value's place on the page | `test_extraction.py` |
| Purchase orders and goods receipts read from files, digital and scanned | `test_extraction.py`, [EVALUATION.md](EVALUATION.md) |
| Orders and deliveries imported from CSV. A bad row refuses its whole order, a repeated list updates what changed | `test_matching.py`, `test_procurement_changes.py` |
| Matching with exact arithmetic: the 100 ordered, 80 accepted, 30 billed, 60 asked example, partial deliveries, price limits, units, wrong supplier, wrong currency | `test_matching.py`, `test_procurement.py` |
| Invoices are checked again when an order, a delivery or another invoice changes, and the history names the cause | `test_procurement.py`, `test_procurement_changes.py` |
| A person can tie an unknown item to an order line, with a reason. PRISM never picks a line because it looks similar | `test_procurement.py` |
| Approval by a second person. Nobody can approve an invoice they uploaded, corrected or sent, not even an administrator | `test_approval.py` |
| Approval uses up the goods. With two approvals at the same moment for the same goods, one succeeds and the other is refused | `test_approval.py` |
| A correction, a changed order or fewer accepted goods cancels an approval and names the cause. An exported invoice is marked instead | `test_approval_changes.py` |
| A known price rise or extra item can be accepted, with a reason, for those exact numbers only | `test_approval_changes.py` |
| Export to CSV and JSON, each invoice once, also with two exports at the same moment or a repeated click | `test_approval_changes.py` |
| Exact arithmetic checks, including the 1,180 and 1,188 example from the brief | `test_domain.py` |
| Duplicate file and duplicate invoice flags | `test_review.py` |
| Corrections with a reason, automatic re-check, protection against two people saving at once | `test_review.py` |
| History that the application cannot edit or delete | `test_safety.py` |
| Screens: sign-in, work queue, evidence review, comparison with the order, approval, export, orders, order details, history. Usable on a phone | `apps/web/e2e`, in a real browser |
| Freight bills checked against delivery notes: missing proof, short delivery, billed twice | `test_changes.py`, `logistics.spec.ts` |
| A person can set the document type, and add or remove lines | `test_changes.py`, `walkthrough.spec.ts` |
| Photos lying on their side or upside down are turned | `test_extraction.py` |
| Files of old finished documents can be deleted, values and history stay | `test_changes.py` |
| Insights: figures from real records, and the accuracy test | `test_changes.py` |
| Automatic accessibility check and no sideways scrolling, at 1440 and 390 pixels | `walkthrough.spec.ts` |
| Backup and restore | By hand, in a separate copy |

## Milestones

| Milestone | State |
|---|---|
| G0 Foundation | Done |
| G1 Reading | Done |
| G2 Matching | Done |
| G3 Approval and export | Done. "Checks passed" is still not an approval: a person decides |
| G4 Proof | Done. No language model: none is approved, and the numbers for that decision are in [EVALUATION.md](EVALUATION.md) |
| G5 Release | Done for a local demo. The clean setup was tried on the same computer, not yet by a teammate on another one |

## Known gaps

- **A new design has to be set up before PRISM reads it well.** On unseen designs it read 40% of the values, and 11 of 166 were wrong. The checks stopped all of those documents, but that is a small test.
- "Supplier Code" printed beside a name is read as a supplier called "Code". Titles such as "BILL" are not recognised. Both were found by the last test and left as they are, so that the published score belongs to this exact code.
- **"already_billed" in an order list must leave out what was approved in PRISM.** If the accounting system counts exported invoices in that column, they would be counted twice and good invoices would be blocked. This has to be settled with each customer.
- An exported invoice is final. If something changes afterwards, PRISM says so on the invoice, but the correction happens in the accounting system.
- An invoice cannot be taken back after it was sent for approval, except by correcting it or by a rejection. PRISM sends no e-mail when something waits.
- The export has PRISM's own columns. Nobody has imported it into real accounting software yet.
- One approver is enough. There are no limits by amount.
- Bills for goods that did not arrive can never be accepted as a known difference, only corrected or rejected.
- Lists are CSV only, not Excel files. The price limits and unit conversions are workspace settings without a screen.
- One order per invoice. An invoice that covers several orders goes to a person.
- New layouts need their wording added to `config/schemas`. There is no screen for that yet.
- When a delivery note arrives, an open page of its freight bill does not update by itself. Open it again.
- Credit notes, returns and cancelled orders are not supported and are not detected as such.
- The automatic test run for GitHub (`.github/workflows/test.yml`) is written but has never run. It does not start by itself while PRISM is a folder inside this repository.
- Linux and macOS commands exist but have not been tried.

## Test ledger

Windows 11, AMD Ryzen 7 4800H, Python 3.13.18, PostgreSQL 18.1, Node.js 24.11.

| Date | Command | Result |
|---|---|---|
| 23 Dec 2026 | `prism bootstrap` in an empty folder, from the project files only | Finished in 79 s, exit 0 |
| 23 Dec 2026 | `prism test` in that folder | 83 passed |
| 23 Dec 2026 | `prism test` after adding three tests | 86 passed in 51 s |
| 23 Dec 2026 | `prism evaluate --write` | 13 documents, see [EVALUATION.md](EVALUATION.md) |
| 23 Dec 2026 | `alembic check` | No new upgrade operations detected |
| 23 Dec 2026 | Upload, read, correct, re-check and history in a browser | Worked, at desktop and phone width |
| 23 Dec 2026 | `prism test` after the interface redesign | 86 passed |
| 23 Dec 2026 | Redesigned screens in a separate test copy, driven by a throwaway script | Sign-in, queue, live upload, correction, history, read-only role and empty queue worked without script errors. Looked at from 390 to 1920 pixels wide |
| 23 Dec 2026 | `prism test` with matching | 144 passed in about 60 s |
| 23 Dec 2026 | `prism evaluate --write` with orders and receipts | 20 documents, see [EVALUATION.md](EVALUATION.md) |
| 23 Dec 2026 | `alembic check`, and the new database change applied, undone and applied again | No new upgrade operations detected |
| 23 Dec 2026 | The whole demo script in a separate test copy, driven by a throwaway script | Worked. It exposed 38 repeated warnings on a duplicate invoice, now one message with its own test. Looked at from 390 to 1920 pixels wide |
| 23 Dec 2026 | A blank invoice template uploaded by a founder | **A wrong value**: the payment terms "Net 30 Days" were taken as the vendor. Fixed: a name without a label must clearly stand out, or it stays empty. It has its own test |
| 23 Dec 2026 | Update and `prism reset-demo` on a copy of the first version's database | Worked. 11 samples loaded and read, with the expected results |
| 23 Dec 2026 | `prism test` with approval and export | 179 passed |
| 23 Dec 2026 | `alembic check`, and the approval database change applied, undone and applied again | No new upgrade operations detected |
| 23 Dec 2026 | Review, approval, rejection form, accepted price, export and a cancelled approval in a separate test copy, driven by a throwaway script | Worked without script errors, at 1440 and 390 pixels wide |
| 23 Dec 2026 | Demo reset with approvals and exports in the database | Worked |
| 23 Dec 2026 | `prism evaluate --write`, 60 documents, rules frozen before the last nine were made | See [EVALUATION.md](EVALUATION.md) |
| 24 Dec 2026 | `prism test` | 202 passed |
| 24 Dec 2026 | `prism browser-test` | 9 passed. It first exposed a menu too wide for a phone and a page jump after adding a line, both fixed |
| 24 Dec 2026 | All database changes applied, undone to the start and applied again, `alembic check` | No new upgrade operations detected |
| 24 Dec 2026 | `prism bootstrap` in an empty folder with its own data folder and port, then `prism dev` | Finished in 2.5 minutes, all 15 samples read |
| 24 Dec 2026 | Backup, deliberate damage, restore, in that folder | All counts as before. The first try exposed a crash with Python 3.10, fixed. A damaged backup was refused |
