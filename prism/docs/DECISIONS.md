# Decisions

Each entry says what was chosen, why, and when to look at it again. 23 December 2026.

**1. One application plus one background worker.** Reading a scan takes seconds and hostile files can crash a reader, so reading happens outside the web process. The job queue is a PostgreSQL table, so there is no extra queue server to run. Revisit if several workers cannot keep up.

**2. OCR: RapidOCR with PP-OCRv6 small models.** Runs on an ordinary processor, installs with pip, and includes its models, so no document leaves the computer. Apache-2.0. Tesseract was the alternative, but needs a separate system installation. Revisit for handwriting or non-Latin scripts.

**3. PDF: pdfplumber and pypdfium2.** PyMuPDF is popular but AGPL-licensed, which could oblige a client to publish their code.

**4. Rules first, no language model.** Labels, positions and table headings are enough for the current samples, cost nothing per page and are explainable. The interface says that no language model was used. An optional model may come in G4 for layouts the rules cannot read.

**5. Labels live in JSON files, not in code.** Supporting a vendor's wording should be a settings change. In an unsaved experiment, adding seven phrases for an unseen layout filled every header field on it.

**6. Every value is one row in `extracted_field`, including line-item cells.** Evidence, corrections and history then work the same everywhere.

**7. The page is shown as a picture made on the server.** Nothing active inside a PDF reaches the browser.

**8. The database enforces the important promises.** The application signs in as a limited user that cannot edit history, original readings, file identity or roles. Child rows include the workspace in their foreign key.

**9. Sign-in uses argon2-cffi and server-side sessions.** Small and reviewable. No open sign-up, password reset or single sign-on yet; use a full identity provider before a client pilot.

**10. Python packages, database and uploads live in `~/.prism-dev`.** The repository sits in a OneDrive folder, and syncing a live database can corrupt it.

**11. Docker is optional and not provided yet.** It is not installed on the development computer, so a Compose file could not be tested.

**12. Low OCR scores need a person.** Below 0.80 the reviewer must confirm the value. The score is the OCR engine's own number, not a probability of being right, and 0.80 is a starting guess that needs real data.

**13. The interface follows the company profile and proposal, not only the written design guide.** The guide names Space Grotesk and Manrope, but says approved documents come first, and those use Bricolage Grotesque and Hanken Grotesk. The brand's blue lines carry information here: in the queue, each status gets a share of the lines equal to its share of the documents, and in review a ribbon joins the chosen value to its place on the page. On phones the ribbon is hidden because the two parts are stacked.

**14. What can be billed = the smaller of ordered and accepted, minus what is already billed.** Only accepted goods count, not goods that arrived and were rejected. "Already billed" is the figure from the imported order list plus everything approved in PRISM. Other open invoices only cause a warning, because nobody has approved them.

**15. No match by similarity.** A line is tied to an order by item code, by an identical description when there is no code, or by a person who gives a reason. A near match is shown as "not on the order". Units are converted only with a conversion the customer has agreed.

**16. A price may differ only within two limits, an amount and a percentage, and the stricter one decides.** The demo uses 1.00 per unit and 1%. A higher price blocks the invoice, a lower one is a warning. These are examples to agree with each customer.

**17. Orders and receipts read from files count only while their own checks pass.** If someone finds a mistake in a receipt, it stops counting and every invoice on that order is checked again. Rows are switched off, not deleted.

**18. Changes in one workspace happen one after another.** A delivery affects several invoices, so each change takes a lock for the whole workspace first. This is simple and cannot deadlock. Revisit if a customer has many people saving at the same moment.

**19. Lists: a bad row refuses its whole order.** Half an order would give wrong answers later. The same list may be sent every day: unchanged orders are skipped, changed ones are updated, and an order that was read from a document has to be corrected there.

**20. Matching is a workspace setting.** The second demo workspace has it switched off, because not every customer uses purchase orders.

**21. A supplier name without a label must clearly stand out.** PRISM takes the largest text near the top of the page only when its letters take at least 1.3 times the room of any other text there. Otherwise the name stays empty and a person fills it in. A blank template had shown why: its payment terms were as large as everything else and were taken as the supplier. The 1.3 is a starting value that needs real documents.

**22. Sending and approving are two steps by two people.** A reviewer sends, an approver decides. Anyone who uploaded, corrected or sent the invoice, or tied one of its lines to an order, cannot decide on it, whatever their role. An approver can reject at any point before export.

**23. Approval uses up the goods, sending does not.** The quantities are stored with the approval and found again by item, so moving lines on an order changes nothing. If a billed item disappears from its order, PRISM reports a problem and does not guess.

**24. Only changes that matter cancel an approval.** These are any correction, a new problem, different order terms, or fewer accepted goods. More goods arriving, or another invoice that also fits, does not cancel it. Otherwise approvers would sign the same invoice again and again.

**25. Only a price above the order and an item that is not on the order can be accepted.** The acceptance covers those exact numbers on that reading of the document. Goods that did not arrive cannot be waved through.

**26. An invoice is exported once and is then final.** The database refuses a second export. The file can be downloaded again, always with the content of the day it was made, and each download is recorded. The CSV has one row per line item and repeats the invoice's totals on each, so do not add that column up. Text that a spreadsheet would run as a formula gets a quote in front.

**27. Exact headings first, likely headings second, and arithmetic as the judge.** An unclear column is used only when it is the only candidate, or when quantity × price = total proves it. Otherwise it stays empty.

**28. The last test designs were made after the rules were frozen.** Faults they showed are listed, not fixed, so the published numbers belong to this exact code. The next improvement needs new test designs.

**29. No language model for now.** It would gain nothing on known designs (97% correct, none wrong). It might help on unseen ones, where 100 of 166 values are missing or wrong and two rounds of better rules barely helped. But it needs an approved provider, a cost limit and the client's consent to send documents out. The numbers are in [EVALUATION.md](EVALUATION.md).

**30. A photo that lies on its side is turned until the text makes sense.** This is tried only when the normal reading finds no document type, so ordinary pages stay fast.

**31. A person can set the type, and add or remove lines.** Each needs a role, and a line change also needs a reason. All count as work on the document, so that person cannot approve it. A removed line is marked, not erased.

**32. A freight bill needs one clear delivery note with the same shipment number.** A short delivery can be accepted by an approver, with a reason. The same shipment billed twice is stopped.

**33. Deleting old files is a separate command, never automatic.** `prism cleanup` lists first and deletes only with `--yes`. It removes the original, the pictures and the page text of finished documents. Values and history stay, because they explain the decision.

**34. The browser tests use the browser that is already installed.** They run against a throwaway database and folder, so nobody's documents are touched.
