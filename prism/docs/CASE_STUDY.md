# PRISM: checking supplier bills with the evidence in view

*A first-party demonstration by Odysseon Technologies, an engineering studio in Pune. We built it ourselves to show how we work. It is not a client project. Every company, person and document in it is made up.*

## The problem

A manufacturer receives an invoice. Someone types it into another system, looks up the purchase order, asks the store what arrived, and compares by eye. It is slow, and small mistakes hide well: a total that does not add up, a price a little higher than agreed, goods billed before they came.

## What we built

PRISM reads invoices, purchase orders, goods receipts and delivery notes, from digital PDFs, scans and photos. It checks the sums and compares the documents with each other. A person sees the page beside the values, and a line leads from each value to its exact place on the page.

![A wrong total, traced to the page](screenshots/review-wrong-total.png)

Three decisions shaped it:

- **It would rather leave a value empty than guess.** Whatever it is unsure of goes to a person, with the reason.
- **Two people decide.** One corrects and sends, another approves. Any later change that matters cancels the approval.
- **The same engine fits another business.** A freight company uses it with other documents and rules: a bill waits until the delivery note proves the shipment arrived.

![Billed for more than arrived](screenshots/review-order.png)

## What we measured

On 60 documents that we made ourselves, 23 December 2026, on one laptop:

| | Designs it was set up for (51) | Designs it had never seen (9) |
|---|---|---|
| Values read correctly | 97% | 40% |
| Values read wrongly | 0 of 1,425 | 11 of 166 |
| Wrong and not noticed by any check | 0 | 0 |
| A simple text-search script, correct | 20% | 20% |

All ten invoices in the comparison test got the expected answer. Half of the documents were read within about 0.2 seconds, and most scans took one to four seconds.

**What this means for you.** The left column shows what is possible once your suppliers' designs are set up. The right column is why we would start by measuring on your own documents, with your permission. We have no figures on time or money saved, because no business has used PRISM yet. How we tested, and what failed: [EVALUATION.md](EVALUATION.md).

## Limits

- It runs on one computer and has not had an outside security review. It is not ready for real client documents.
- New designs need setting up. It does not read handwriting, and it was tested in English only.
- It produces a CSV or JSON file. There is no direct link to accounting software.
- It never pays anyone.

## What could be adapted

Your document types and wording, your price limits and approval steps, a connection to your own system, a language model for unfamiliar designs if you agree to one, and hosting that you choose.

## Talk to us

Odysseon Technologies, <odysseontechnologies@gmail.com>, <https://odysseontech.pages.dev>
