"""Layouts AA to FF: written after the current rules were finished, and not used to change them.

They imitate other habits: a European invoice with the currency behind the amount, an American one with "$",
a bill for services by the day, an order with a delivery date on every line, and forms with other words.

These scores are published as they are. Improving the rules with these layouts makes them development samples,
and then new unseen ones are needed.
"""

from dataclasses import replace
from decimal import Decimal

from samples_second import Cells, Column, Delivery, delivery_cells, invoice_cells, pairs, photo, table


def layout_aa(fx, s, inv):
    """European: "excl. VAT" and "incl. VAT", and the currency behind every amount."""
    s.text(50, 54, inv.vendor, 17, bold=True, key="vendor_name")
    s.text(50, 67, inv.address, 8, color=fx.GREY)
    s.text(50, 100, f"INVOICE {inv.number}", 13, bold=True, key="invoice_number", truth=inv.number)
    for x, label, value, key, truth in [(50, "Invoice date", inv.date_text, "invoice_date", inv.date_iso), (190, "Your order", inv.po, "po_reference", inv.po),
                                        (320, "Client no.", "C-20931", None, None), (440, "VAT ID", "XX 000 000 000", None, None)]:
        s.text(x, 122, label, 8, color=fx.GREY)
        s.text(x, 134, value, 9.5, key=key, truth=truth)
    s.text(50, 158, f"Invoice to: {inv.buyer}", 9)
    columns = [Column("sku", "Ref.", 50), Column("description", "Designation", 120), Column("quantity", "Quantity", 340, "right"),
               Column("unit_price", "Price excl. VAT", 440, "right"), Column("line_total", "Total excl. VAT", fx.W - 50, "right")]
    end = table(fx, s, columns, [invoice_cells(inv, x) for x in inv.lines], 184)
    y = end + 14
    for label, key, amount in [("Total excl. VAT", "subtotal", inv.subtotal), ("VAT 19%", "tax_total", Decimal(inv.taxes[0][2])), ("Total incl. VAT", "grand_total", inv.total)]:
        s.text(350, y, label, 9.5, bold=key == "grand_total")
        s.text(fx.W - 50, y, f"{inv.money(amount)} EUR", 9.5, bold=key == "grand_total", align="right", key=key, truth=str(amount))
        y += 16
    s.fields["currency"] = {**s.fields["grand_total"], "value": "EUR"}
    s.footer()


def layout_bb(fx, s, inv):
    """American: quantity first, "$" on every amount, month first in the date written out."""
    s.text(fx.W - 50, 60, "INVOICE", 24, bold=True, align="right", color=fx.GREY)
    s.text(50, 56, inv.vendor, 14, bold=True, key="vendor_name")
    s.text(50, 69, inv.address, 8, color=fx.GREY)
    y = 90
    for label, value, key, truth in [("INVOICE #", inv.number, "invoice_number", inv.number), ("DATE", inv.date_text, "invoice_date", inv.date_iso),
                                     ("CUSTOMER ID", "MC-77", None, None), ("P.O. NUMBER", inv.po, "po_reference", inv.po)]:
        s.text(400, y, label, 8.5, bold=True, align="right")
        s.text(420, y, value, 9.5, key=key, truth=truth)
        y += 14
    s.text(50, 90, "BILL TO", 8.5, bold=True)
    s.text(50, 104, inv.buyer, 9.5)
    s.text(50, 160, "All amounts in USD.", 8.5, key="currency", truth="USD")
    columns = [Column("quantity", "QTY", 70, "right"), Column("sku", "ITEM #", 90), Column("description", "DESCRIPTION", 170),
               Column("unit_price", "UNIT PRICE", 450, "right"), Column("line_total", "LINE TOTAL", fx.W - 50, "right")]
    rows = []
    for item in inv.lines:
        cells = invoice_cells(inv, item)
        cells.shown["unit_price"] = f"${inv.money(Decimal(item.unit_price))}"
        cells.shown["line_total"] = f"${inv.money(item.total)}"
        rows.append(cells)
    y = table(fx, s, columns, rows, 184) + 14
    for label, key, amount in [("SUBTOTAL", "subtotal", inv.subtotal), ("SALES TAX", "tax_total", Decimal(inv.taxes[0][2])), ("SHIPPING", "shipping_total", Decimal(inv.shipping)),
                               ("TOTAL DUE", "grand_total", inv.total)]:
        s.text(450, y, label, 9, bold=True, align="right")
        s.text(fx.W - 50, y, f"${inv.money(amount)}", 9.5, align="right", key=key, truth=str(amount))
        y += 15
    s.footer()


def layout_cc(fx, s, inv):
    """A bill for work by the day."""
    s.text(fx.W / 2 + 15, 48, "BILL", 15, bold=True, align="right")
    s.text(50, 76, inv.vendor, 13, bold=True, key="vendor_name")
    s.text(50, 88, inv.address, 8, color=fx.GREY)
    s.text(50, 112, f"Bill No: {inv.number}", 9.5, key="invoice_number", truth=inv.number)
    s.text(220, 112, f"Date: {inv.date_text}", 9.5, key="invoice_date", truth=inv.date_iso)
    s.text(390, 112, f"W.O. No: {inv.po}", 9.5, key="po_reference", truth=inv.po)
    s.text(50, 128, f"To: {inv.buyer}", 9.5)
    columns = [Column(None, "Sr", 50), Column("description", "Nature of Work", 80), Column("quantity", "Days", 350, "right"),
               Column("unit_price", "Rate per Day", 440, "right"), Column("line_total", "Amount (INR)", fx.W - 50, "right")]
    end = table(fx, s, columns, [invoice_cells(inv, x) for x in inv.lines], 154)
    s.text(350, end + 14, "Total", 10, bold=True)
    s.text(fx.W - 50, end + 14, f"INR {inv.money(inv.total)}", 10, bold=True, align="right", key="grand_total", truth=str(inv.total))
    s.fields["currency"] = {**s.fields["grand_total"], "value": "INR"}
    s.footer()


def layout_dd(fx, s, inv):
    """An order with a delivery date on every line."""
    s.text(50, 52, inv.buyer, 11)
    s.text(fx.W - 50, 52, "Purchase Order", 17, bold=True, align="right")
    s.rule(62)
    pairs(s, [(50, 84, "Order No", inv.po, "po_number", inv.po), (50, 98, "Order Date", inv.date_text, "po_date", inv.date_iso),
              (300, 84, "Supplier", inv.vendor, "vendor_name", inv.vendor), (300, 98, "Supplier Code", "V-0093", None, None)], 80)
    columns = [Column(None, "Pos", 50), Column("sku", "Material", 80), Column("description", "Short Text", 150), Column(None, "Del. Date", 320, fixed="08-01-2027"),
               Column("quantity", "PO Qty", 415, "right"), Column("unit", "UoM", 422), Column("unit_price", "Net Price", 490, "right"), Column("line_total", "Net Value", fx.W - 45, "right")]
    end = table(fx, s, columns, [invoice_cells(inv, x) for x in inv.lines], 130)
    s.text(350, end + 14, "Total net value (INR)", 9.5, bold=True)
    s.text(fx.W - 45, end + 14, f"INR {inv.money(inv.subtotal)}", 9.5, bold=True, align="right", key="order_total", truth=str(inv.subtotal))
    s.fields["currency"] = {**s.fields["order_total"], "value": "INR"}
    s.footer()


def layout_ee(fx, s, grn):
    """A stores form that also shows what was ordered and what is short."""
    s.text(fx.W / 2 + 70, 48, "STORES RECEIPT NOTE", 13, bold=True, align="right")
    pairs(s, [(50, 78, "SRN No.", grn.number, "receipt_number", grn.number), (50, 93, "Received On", grn.date_text, "received_date", grn.date_iso),
              (300, 78, "Received From", grn.vendor, "vendor_name", grn.vendor), (300, 93, "Order Ref.", grn.po, "po_reference", grn.po)], 85)
    columns = [Column("description", "Stores Item", 50), Column("unit", "Unit", 230), Column("_ordered", "Ordered", 310, "right"), Column("received", "Received", 380, "right"),
               Column("accepted", "Accepted", 460, "right"), Column("rejected", "Rejected", fx.W - 50, "right")]
    rows = []
    for line in grn.lines:
        cells = fx.receipt_cells(line)
        rows.append(Cells({**cells, "_ordered": str(Decimal(cells["received"]) + 10)}, cells))
    table(fx, s, columns, rows, 124)
    s.footer()


def layout_ff(fx, s, d):
    """A haulier's delivery note with its own words."""
    s.text(50, 52, "Delivery Note", 18, bold=True)
    s.text(fx.W - 50, 52, d.carrier, 10, align="right")
    pairs(s, [(50, 82, "Note Number", d.number, "delivery_number", d.number), (50, 97, "Shipment ID", d.shipment, "shipment_reference", d.shipment),
              (50, 112, "Delivered On", d.date_text, "delivery_date", d.date_iso), (300, 82, "Collected From", d.sender, "vendor_name", d.sender),
              (300, 97, "Delivered To", d.receiver, "receiver_name", d.receiver)], 90, bold=False)
    columns = [Column("description", "Goods", 50), Column("unit", "Packing", 260), Column("dispatched", "Loaded", 400, "right"), Column("delivered", "Unloaded", fx.W - 50, "right")]
    table(fx, s, columns, [delivery_cells(x) for x in d.lines], 146)
    s.footer()


def write_held_out(fx):
    def save(name, thing, draw, *, scan=None, **about):
        about = {"cohort": "held_out", "document_type": "invoice", "expected_issues": [], **about}
        pdf, truth = fx.build(thing, lambda s, x: draw(fx, s, x))
        if scan is None:
            fx.write(name, ".pdf", pdf, truth, source="native", **about)
        else:
            pages, moved = fx.scan(pdf, truth, angle=scan, seed=int(name[:2]))
            fx.write(name, ".pdf", fx.pages_to_pdf(pages), moved, source="scan", **about)

    Line = fx.Line
    european = fx.Invoice(
        vendor="Lindqvist Optik", address="Exempelgatan 5, Example City (fictional)", buyer="Meridian Castings", number="F-2026-3381", date_text="22.12.2026", date_iso="2026-12-22",
        po="PO-081", currency="EUR", lines=[Line("LO-14", "Borescope 6 mm", "2", "", "1240.00"), Line("LO-52", "Mirror tip", "4", "", "38.50")], taxes=[("VAT 19%", "tax_total", "500.46")])
    for item in european.lines:
        item.unit = ""
    save("71-european-invoice", european, layout_aa, layout="AA")
    save("72-european-invoice-scanned", replace(european, number="F-2026-3390"), layout_aa, scan=0.6, layout="AA")

    american = fx.Invoice(
        vendor="Copperfield Tooling Inc", address="900 Placeholder Ave, Sampletown (fictional)", buyer="Meridian Castings", number="20418", date_text="December 21, 2026",
        date_iso="2026-12-21", po="PO-082", currency="USD", shipping="45.00",
        lines=[Line("CT-900", "Carbide insert", "50", "", "11.20"), Line("CT-114", "Tool holder", "3", "", "189.00")], taxes=[("Sales tax", "tax_total", "90.16")])
    for item in american.lines:
        item.unit = ""
    save("73-american-invoice", american, layout_bb, layout="BB")
    data, moved = photo(fx, replace(american, number="20433"), lambda s, x: layout_bb(fx, s, x), 74)
    fx.write("74-american-invoice-photo", ".jpg", data, moved, source="scan", cohort="held_out", document_type="invoice", layout="BB", expected_issues=[])

    works = fx.Invoice(
        vendor="Greystone Maintenance", address="Shed 7, Sample Estate, Pune (fictional)", buyer="Meridian Castings", number="GM-118", date_text="21/12/2026", date_iso="2026-12-21",
        po="WO-083", money=fx.indian, taxes=[], lines=[Line("", "Fitter for furnace repair", "6", "", "1450.00"), Line("", "Helper", "6", "", "780.00")])
    for item in works.lines:
        item.unit = ""
    save("75-bill-for-work", works, layout_cc, layout="CC")

    order = fx.Invoice(
        vendor="Copperfield Tooling Inc", address="", buyer="Meridian Castings", number="", date_text="15-12-2026", date_iso="2026-12-15", po="PO-4500081", money=fx.indian, taxes=[],
        lines=[Line("M-20031", "Hex bolt M12", "400", "NOS", "14.75"), Line("M-20044", "Spring washer", "400", "NOS", "2.10"), Line("M-31007", "Grease 1 kg", "12", "TIN", "385.00")])
    save("76-order-with-dates", order, layout_dd, layout="DD", document_type="purchase_order")
    save("77-order-with-dates-scanned", replace(order, po="PO-4500094"), layout_dd, scan=-0.7, layout="DD", document_type="purchase_order")
    receipt = fx.Receipt(order.vendor, "SRN-771", "PO-4500081", "22 Dec 2026", "2026-12-22", [("", x.description, x.unit, x.quantity, "0") for x in order.lines])
    save("78-stores-receipt", receipt, layout_ee, layout="EE", document_type="goods_receipt")
    haul = Delivery("Tamarind Foods", "Lindmark Stores", "44019", "SHP-2140", "22 Dec 2026", "2026-12-22",
                    [("", "Rice 25 kg", "BAG", "120", "118"), ("", "Lentils 10 kg", "BAG", "60", "60")])
    save("79-haulier-note-scanned", haul, layout_ff, scan=0.8, layout="FF", document_type="delivery_note", expected_issues=["DELIVERY_DIFFERENCE"])
