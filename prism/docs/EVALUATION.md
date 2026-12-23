# How accurate is it?

**Short answer.** On document designs PRISM was set up for, it read 97% of the values correctly and none wrongly. On designs it had never seen, it read 40% correctly, left 54% empty and got 7% wrong, and it sent every one of those documents to a person. So a new supplier design needs setting up first.

Everything here is **synthetic: 60 documents we made ourselves**. It says nothing yet about real documents from real companies.

Repeat it with `.\prism evaluate`. Raw results: [evaluation-results.json](evaluation-results.json) and the earlier [round 1](evaluation-round-1.json). Measured on 23 December 2026 on an AMD Ryzen 7 4800H laptop without using a graphics card.

## Results

| | Known designs | Unseen designs |
|---|---|---|
| Documents | 51 | 9 |
| Values that should be read | 1,425 | 166 |
| Read correctly | 1,389 (97%) | 66 (40%) |
| Left empty for a person | 36 | 89 |
| **Read wrongly** | **0** | **11** |
| Wrong, and the document passed every check | 0 | 0 |
| Document type recognised | 50 of 51 | 5 of 9 |
| Sent to a person | 10 (9 needed it) | 9 (1 needed it) |
| Reading time, middle and slowest 5% | 0.19 s, 3.7 s | 0.22 s, 5.7 s |

"Correct" means the same value after tidying up dates, numbers and spaces. A value that is on the page but was left empty counts against PRISM. "Needed it" means a person would have had to look even with perfect reading, for example because the printed total is wrong. In the running application each document also needs one to two seconds to start the separate reading process.

### Digital files and scans, unseen designs

| | Digital PDF (5) | Scan or photo (4) |
|---|---|---|
| Read correctly | 32 of 93 | 34 of 73 |
| Read wrongly | 4 | 7 |
| Middle time | 0.06 s | 1.8 s |

Scans did not do better because they are easier. The designs in the two groups differ, and the groups are small.

### Which type was recognised, all 60

| Really is | Recognised correctly | Not recognised | Taken for another type |
|---|---|---|---|
| Invoice (35) | 31 | 4 | 0 |
| Purchase order (8) | 8 | 0 | 0 |
| Goods receipt (8) | 7 | 1 | 0 |
| Delivery note (9) | 9 | 0 | 0 |

### Compared with a simple script

The simple method searches the text inside a PDF with patterns, the kind of script somebody writes in an afternoon ([baseline.py](../scripts/baseline.py)). It has no OCR.

| | PRISM | Simple method |
|---|---|---|
| Known designs, correct | 1,389 of 1,425 | 280, and 66 wrong |
| Unseen designs, correct | 66 of 166 | 34, and 6 wrong |

On the five unseen digital files the simple method found 34 values and PRISM 32. There, PRISM's advantage is not more values but knowing where each came from, checking the sums and stopping for a person.

### Matching

10 of 10 invoices got exactly the expected result against their orders and deliveries, using only what PRISM read itself. All ten are known designs.

## How the test was kept fair

1. Rules version 1 was scored on new designs before anything was changed: almost nothing was read on them.
2. The rules were improved with those designs, then scored on 15 documents in designs made afterwards. **Round 1: 89 of 237 correct (38%), 4 wrong.**
3. The rules were improved again and then **frozen**. Only then were the last nine documents made. They were scored once: that is the 40% above. The rules have not been changed since, not even for the faults this showed.

The round 1 designs now count as known designs.

**Limits of this method.** The same author wrote the rules and the documents, so the designs are less varied than real life. Nine documents are few: one more or one less would change the percentages visibly. The photos are simulated. The OCR engine's own letter-by-letter errors were not measured separately. Handwriting, other languages and time saved were not measured.

## What went wrong

- Titles such as "BILL", "STORES RECEIPT NOTE" or "INVOICE F-2026-…" on one line were not recognised as a type, so nothing was read.
- Unknown column headings were left empty, or put under the wrong heading. The sums caught it on invoices. On orders and receipts a missing value stopped the document.
- "Supplier Code" printed beside a name was read as a supplier called "Code".
- "$" alone does not say which dollar, so the currency stays empty on purpose.

## Should a language model be added?

**Not now. It is switched off, and no document leaves this computer.** The numbers do show where one could help:

- Known designs: nothing to gain. 97% correct, none wrong, no cost for each page.
- Unseen designs: 100 of 166 values are missing or wrong. This is the gap a language model might close.

Two rounds of better rules barely moved that number (38%, then 40%). More rules are therefore not the answer for unseen designs. The choice is between setting up each design, and a language model.

Before switching one on, these must be settled: the owner's approval of a provider and its cost, the client's consent to send documents there, and the same frozen test for the model. PRISM would keep its safeguards: a value counts only if it is found on the page, the sums are still checked, and a person still decides.
