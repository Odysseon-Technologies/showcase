# What PRISM is

PRISM reads business documents, checks them against each other and gives a person the evidence to decide.

**Who it is for.** Small and mid-sized businesses where someone types supplier invoices, purchase orders or delivery notes into another system and compares them by eye.

**The problem.** Typing is slow. Comparing three documents is tedious, so a bill for goods that never arrived, a quiet price rise or a repeated invoice can slip through.

## What happens to a document

1. Someone uploads a PDF or picture.
2. PRISM reads it and remembers where on the page each value was.
3. It checks the sums and looks for missing or repeated information.
4. It compares: an invoice with its order and what arrived, or a freight bill with its delivery note.
5. A reviewer settles what is open. Every change needs a reason.
6. A second person approves or rejects.
7. Approved invoices leave as a CSV or JSON file.

## Two examples, one engine

| | Manufacturing (Meridian Castings, fictional) | Logistics (Harbourline Freight, fictional) |
|---|---|---|
| Documents | Invoice, purchase order, goods receipt | Freight bill, delivery note |
| Main question | Was it ordered, did it arrive, is the price right? | Did the shipment arrive complete, and was it billed before? |
| What differs | Settings and the files in `config/schemas` | The same |

## Who may do what

| Role | Look | Upload | Correct and send | Approve | Export |
|---|---|---|---|---|---|
| Uploader | yes | yes | | | |
| Reviewer | yes | yes | yes | | |
| Approver | yes | | | yes | yes |
| Auditor | yes | | | | download only |
| Administrator | yes | yes | yes | yes | yes |

Nobody can approve a document they uploaded, corrected or sent, administrators included.

## What it is not

It does not pay anyone, detect fraud, write into accounting software or decide alone. It is a working demonstration, not a finished product for real client documents. See [STATUS.md](STATUS.md) for the gaps and [EVALUATION.md](EVALUATION.md) for the accuracy.
