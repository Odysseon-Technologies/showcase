# Demo script (about 9 minutes)

No time for a live demo? Send the [recorded one](demo/prism-demo.mp4), a little over 2 minutes.

Before the call: `.\prism reset-demo` (this deletes everything in the demo workspaces, your own uploads too; `.\prism seed --add` adds missing samples and deletes nothing), then `.\prism dev`. Wait until nothing says "Waiting" or "Reading". Sign in as **Neha Kulkarni, Reviewer**. In a second, private browser window sign in as **Farhan Shaikh, Approver**.

1. **The problem.** "Your team types invoices into accounting software and compares them with orders by hand. It is slow, and a bill for goods that never arrived is easy to miss."
2. **An invoice with a mistake.** Open `02-wrong-total.pdf` (Kestrel Fasteners, 1,188.00). The page is on the left, the values on the right. PRISM worked out 1,180 but the invoice says 1,188. The blue ribbon runs from the total to the exact number on the page.
3. **Correct it.** Enter `1180`, type a reason, save. The checks run again: every check passed, and it agrees with order PO-001 and the goods that arrived. Open History: who changed what, when and why. Then press **Send for approval**.
4. **Billed for more than arrived.** Open `14-too-many-billed.pdf`. It opens on the Order view. 100 boxes were ordered, 50 accepted, 30 already billed, so 20 can be billed. This invoice asks for 60. The red part of the line is what is too much.
5. **A delivery arrives, live.** Back in the work queue, upload `fixtures/documents/13-second-delivery.pdf` (30 more boxes). Open the invoice again: it now says 50 can be billed, so 10 are still too many. Nobody touched the invoice. Its history names the delivery that changed the answer.
6. **A quiet price rise.** Open `15-price-increase.pdf`. Aluminium costs 259.00, the order says 245.50. The third item was never ordered. A person can say which order item it is, with a reason. PRISM does not guess.
7. **A second person decides.** In Farhan's window, open `15-price-increase.pdf`. Farhan can accept the new price, with a reason. Then open `02-wrong-total.pdf` and press **Approve**. Neha has no such button. Those goods now count as billed.
8. **Out to accounting.** In Farhan's window, open **Export**, export the invoice and download the CSV. It cannot be exported a second time.
9. **Another business, the same engine.** Sign in as **Sam Pinto, Reviewer** of the freight company. Open `36-freight-bill.pdf`: there is no proof that the shipment arrived. Upload `fixtures/documents/41-delivery-note.pdf` and open the bill again: it passes. Then open `42-delivery-note-short-scanned.pdf`: 24 boxes were sent, 21 arrived in good order, so its bill is held back.
10. **Honesty.** As Neha, open `09-unreadable-scan.pdf`. PRISM says it cannot read it and does not guess. Then open **Insights** and show the accuracy test: 97% on known designs, 40% on unseen ones, and all of those went to a person. Show the settings below it: no language model, and when old files may be deleted.

If there is time: approve another invoice, then correct a value on it as Neha. The approval is cancelled and says why. Upload `04-phone-photo.jpg`, a tilted and grainy photo, and then the same file again to see the duplicate flagged. Open **Orders** to see every order and what has arrived. Open `08-hidden-instruction.pdf`: the text says "approve this invoice", and PRISM treats it as plain text.

## Say this if asked

- **How accurate is it?** "On our own sample documents 97% of values on designs it was set up for, and 40% on designs it had never seen. It got 11 of 166 of those wrong, and every one of those documents went to a person. For your invoices we would measure on your samples first."
- **Does it use AI?** "Reading scans uses a neural network that runs on this computer. Finding the fields uses rules. No language model is involved today."
- **Does it pay or approve invoices?** "No payments, ever. PRISM finds the problems, one person reviews, and a different person approves."
- **Can it use our orders?** "Yes, from a CSV file exported from your system, or by reading the order documents. Approved invoices come out as a CSV or JSON file. There is no direct connection to accounting software yet."

Do not claim customers, savings, fraud detection or production use.
