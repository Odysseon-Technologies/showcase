"""Layouts P to W: number and date behind one label, headings on two lines, tax on every line, unusual titles.

They were the unseen layouts for the second version of the rules, and it got 89 of their 237 values right
(docs/evaluation-round-1.json). The current version was written with them in view, so they are development samples now.
The unseen layouts are in held_out.py.
"""

from dataclasses import replace
from decimal import Decimal

from samples_second import Cells, Column, Delivery, delivery_cells, invoice_cells, pairs, photo, table


def layout_p(fx, s, inv):
    """Number and date behind one label, headings on two lines, tax per line, a rounding line."""
    s.text(50, 52, inv.vendor, 16, bold=True, key="vendor_name")
    s.text(50, 65, inv.address, 8, color=fx.GREY)
    s.text(fx.W - 50, 52, "Tax Invoice", 12, bold=True, align="right")
    s.text(fx.W - 50, 64, "(Original for Recipient)", 7, align="right", color=fx.GREY)
    s.rule(76)
    both = f"{inv.number} dt. {inv.date_text}"
    s.text(50, 94, "Invoice No. & Date", 9)
    s.text(150, 94, both, 9, bold=True, key="invoice_number", truth=inv.number)
    s.fields["invoice_date"] = {**s.fields["invoice_number"], "value": inv.date_iso}
    s.text(320, 94, "Buyer's Ref.", 9)
    s.text(400, 94, inv.po, 9, bold=True, key="po_reference")
    s.text(50, 112, "M/s", 9)
    s.text(150, 112, inv.buyer, 9)
    for x, first, second, align in [(50, "Sl", "No", "left"), (75, "Description of", "Goods", "left"), (285, "HSN", "Code", "left"), (355, "Qty", "", "right"),
                                    (415, "Rate", "(Rs.)", "right"), (480, "Taxable", "Value", "right"), (510, "GST", "%", "right"), (fx.W - 40, "GST", "Amt", "right")]:
        s.text(x, 142, first, 8, bold=True, align=align)
        s.text(x, 152, second, 8, bold=True, align=align)
    s.rule(158)
    columns = [Column(None, "", 50), Column("description", "", 75), Column(None, "", 285, fixed="8481"), Column("quantity", "", 355, "right"),
               Column("unit_price", "", 415, "right"), Column("line_total", "", 480, "right"), Column(None, "", 510, "right", "18"), Column("_gst", "", fx.W - 40, "right")]
    rows = []
    for item in inv.lines:
        cells = invoice_cells(inv, item)
        cells.shown["_gst"] = inv.money((item.total * Decimal("0.18")).quantize(Decimal("0.01")))
        rows.append(cells)
    end = table(fx, s, columns, rows, 156, rule=False, size=8.5)
    s.rule(end - 6)
    y = fx.totals(s, replace(inv, printed_total=None), end + 12, 340, fx.W - 40,
                  {"subtotal": "Total Taxable Value", "discount": "Less: Discount", "shipping": "P&F Charges", "total": "Total"})
    del s.fields["grand_total"]
    s.text(340, y + 18, "Round Off", 9)
    s.text(fx.W - 40, y + 18, str(inv.total - inv.correct_total), 9, align="right", key="rounding", truth=str(inv.total - inv.correct_total))
    s.text(340, y + 36, "Amount Chargeable (Rs.)", 10, bold=True)
    s.text(fx.W - 40, y + 36, f"Rs. {inv.money(inv.total)}", 10, bold=True, align="right", key="grand_total", truth=str(inv.total))
    s.fields["currency"] = {**s.fields["grand_total"], "value": "INR"}
    s.footer()


def layout_q(fx, s, inv):
    """A British invoice: written-out dates, VAT per line, pounds."""
    s.text(fx.W - 50, 60, "Invoice", 22, align="right")
    s.text(50, 60, inv.vendor, 14, bold=True, key="vendor_name")
    s.text(50, 74, inv.address, 8, color=fx.GREY)
    y = 104
    for label, value, key, truth in [("Invoice number", inv.number, "invoice_number", inv.number), ("Date", inv.date_text, "invoice_date", inv.date_iso),
                                     ("Your reference", inv.po, "po_reference", inv.po), ("Please pay by", "20 January 2027", "due_date", "2027-01-20")]:
        s.text(360, y, label, 9, color=fx.GREY)
        s.text(fx.W - 50, y, value, 9, align="right", key=key, truth=truth)
        y += 14
    s.text(50, 104, "Bill to", 9, color=fx.GREY)
    s.text(50, 118, inv.buyer, 10)
    columns = [Column("description", "Description", 50), Column("quantity", "Qty", 330, "right"), Column("unit_price", "Unit price", 410, "right"),
               Column(None, "VAT", 460, "right", "20%"), Column("line_total", "Net", fx.W - 50, "right")]
    end = table(fx, s, columns, [invoice_cells(inv, x) for x in inv.lines], 190, step=20)
    fx.totals(s, inv, end + 16, 360, fx.W - 50, {"subtotal": "Net total", "discount": "Discount", "shipping": "Postage", "total": "Total to pay"}, prefix="£")
    s.fields["currency"] = {**s.fields["grand_total"], "value": "GBP"}
    s.footer()


def layout_r(fx, s, inv):
    """The style of common Indian accounting software: "40 NOS", "per NOS", and a total row inside the table."""
    s.text(fx.W / 2 + 35, 40, "TAX INVOICE", 11, bold=True, align="right")
    s.rule(48)
    s.text(50, 64, inv.vendor, 13, bold=True, key="vendor_name")
    s.text(50, 76, inv.address, 8)
    for x, y, label, value, key, truth in [(320, 62, "Invoice No.", inv.number, "invoice_number", inv.number), (440, 62, "Dated", inv.date_text, "invoice_date", inv.date_iso),
                                           (320, 90, "Delivery Note", "-", None, None), (440, 90, "Mode/Terms of Payment", "30 Days", None, None),
                                           (320, 118, "Buyer's Order No.", inv.po, "po_reference", inv.po), (440, 118, "Dispatch Doc No.", "LR 5521", None, None)]:
        s.text(x, y, label, 7.5, color=fx.GREY)
        s.text(x, y + 11, value, 9, bold=True, key=key, truth=truth)
    s.text(50, 104, "Buyer (Bill to)", 7.5, color=fx.GREY)
    s.text(50, 116, inv.buyer, 10, bold=True)
    columns = [Column(None, "Sl", 50), Column("description", "Description of Goods", 72), Column(None, "HSN/SAC", 300, fixed="7326"), Column("quantity", "Quantity", 400, "right"),
               Column("unit_price", "Rate", 455, "right"), Column("unit", "per", 465), Column("line_total", "Amount", fx.W - 45, "right")]
    rows = []
    for item in inv.lines:
        cells = invoice_cells(inv, item)
        cells.shown["quantity"] = f"{item.quantity} {item.unit}"
        rows.append(cells)
    y = table(fx, s, columns, rows, 156) + 4
    for label, key, amount in inv.taxes:
        s.text(290, y, label, 9, bold=True, align="right")
        s.text(fx.W - 45, y, inv.money(Decimal(amount)), 9, bold=True, align="right", key=key, truth=amount)
        y += 15
    s.rule(y - 8)
    s.text(230, y + 6, "Total", 9, align="right")
    s.text(400, y + 6, f"{sum(Decimal(x.quantity) for x in inv.lines)} {inv.lines[0].unit}", 9, bold=True, align="right")
    s.text(fx.W - 45, y + 6, f"Rs. {inv.money(inv.total)}", 10, bold=True, align="right", key="grand_total", truth=str(inv.total))
    s.fields["currency"] = {**s.fields["grand_total"], "value": "INR"}
    s.text(50, y + 30, "Amount Chargeable (in words): INR as above only", 8)
    s.footer()


def layout_t(fx, s, inv):
    """An order written like a letter."""
    s.text(50, 56, inv.buyer, 14, bold=True)
    s.text(50, 84, "PURCHASE ORDER", 12, bold=True)
    s.text(50, 102, f"PO No.: {inv.po}", 9.5, key="po_number", truth=inv.po)
    s.text(220, 102, f"Dated: {inv.date_text}", 9.5, key="po_date", truth=inv.date_iso)
    s.text(50, 124, f"Supplier: {inv.vendor}", 9.5, key="vendor_name", truth=inv.vendor)
    s.text(50, 146, "Please supply the following goods. All prices are in INR.", 9)
    columns = [Column(None, "#", 50), Column("description", "Item & Specification", 70), Column("quantity", "Qty", 350, "right"), Column("unit", "Unit", 360),
               Column("unit_price", "Rate / Unit", 450, "right"), Column("line_total", "Amount", fx.W - 50, "right")]
    end = table(fx, s, columns, [invoice_cells(inv, x) for x in inv.lines], 172)
    s.text(380, end + 14, "Total", 10, bold=True)
    s.text(fx.W - 50, end + 14, f"INR {inv.money(inv.subtotal)}", 10, bold=True, align="right", key="order_total", truth=str(inv.subtotal))
    s.fields["currency"] = {**s.fields["order_total"], "value": "INR"}
    s.footer()


def layout_u(fx, s, grn):
    """Receipt and inspection on one form, with a long title."""
    s.text(50, 50, "GOODS RECEIPT CUM INSPECTION REPORT", 13, bold=True)
    s.text(fx.W - 50, 50, grn.buyer, 9, align="right")
    pairs(s, [(50, 80, "GRN No.", grn.number, "receipt_number", grn.number), (50, 95, "GRN Date", grn.date_text, "received_date", grn.date_iso),
              (300, 80, "Supplier", grn.vendor, "vendor_name", grn.vendor), (300, 95, "PO No.", grn.po, "po_reference", grn.po)], 75)
    columns = [Column("description", "Item Description", 50), Column("unit", "UOM", 260), Column("received", "Qty Received", 370, "right"),
               Column("accepted", "Qty Accepted", 450, "right"), Column("rejected", "Qty Rejected", fx.W - 50, "right")]
    table(fx, s, columns, [Cells(c, c) for c in (fx.receipt_cells(x) for x in grn.lines)], 130)
    s.footer()


def layout_v(fx, s, d):
    """A delivery challan with packages and a shortage column."""
    s.text(fx.W / 2 + 55, 46, "DELIVERY CHALLAN", 13, bold=True, align="right")
    s.text(50, 74, d.sender, 13, bold=True, key="vendor_name")
    pairs(s, [(50, 100, "Challan No.", d.number, "delivery_number", d.number), (50, 115, "Date", d.date_text, "delivery_date", d.date_iso),
              (300, 100, "Consignment Ref.", d.shipment, "shipment_reference", d.shipment), (300, 115, "Consignee", d.receiver, "receiver_name", d.receiver)], 90, bold=False)
    columns = [Column(None, "Sr. No.", 50), Column("description", "Nature of Goods", 95), Column("unit", "Pkg Type", 280), Column("dispatched", "Qty Despatched", 400, "right"),
               Column("delivered", "Qty Recd.", 465, "right"), Column("_short", "Shortage", fx.W - 50, "right")]
    rows = []
    for line in d.lines:
        cells = delivery_cells(line)
        cells.shown["_short"] = str(Decimal(line[3]) - Decimal(line[4]))
        rows.append(cells)
    end = table(fx, s, columns, rows, 146)
    if d.remark:
        s.text(50, end + 18, f"Remarks: {d.remark}", 9, key="remarks", truth=d.remark)
    s.footer()


def layout_w(fx, s, d):
    """A courier's receipt: labels above values, few words."""
    s.text(50, 50, d.carrier, 10)
    s.text(fx.W - 50, 50, "DELIVERY RECEIPT", 14, bold=True, align="right")
    for x, y, label, value, key, truth in [(50, 78, "Receipt ID", d.number, "delivery_number", d.number), (200, 78, "Tracking Number", d.shipment, "shipment_reference", d.shipment),
                                           (350, 78, "Delivered", d.date_text, "delivery_date", d.date_iso), (50, 108, "Shipper", d.sender, "vendor_name", d.sender),
                                           (200, 108, "Recipient", d.receiver, "receiver_name", d.receiver)]:
        s.text(x, y, label, 8, color=fx.GREY)
        s.text(x, y + 13, value, 10, key=key, truth=truth)
    columns = [Column("description", "Contents", 50), Column("dispatched", "Pieces Shipped", 380, "right"), Column("delivered", "Pieces Received", fx.W - 50, "right")]
    table(fx, s, columns, [delivery_cells(x) for x in d.lines], 152)
    s.footer()


def write_third(fx):
    def on(layout):
        return lambda s, x: layout(fx, s, x)

    def save(name, thing, draw, *, scan=None, **about):
        about = {"cohort": "dev", "document_type": "invoice", "expected_issues": [], **about}
        pdf, truth = fx.build(thing, on(draw))
        if scan is None:
            fx.write(name, ".pdf", pdf, truth, source="native", **about)
        else:
            pages, moved = fx.scan(pdf, truth, angle=scan, seed=int(name[:2]))
            fx.write(name, ".pdf", fx.pages_to_pdf(pages), moved, source="scan", **about)

    Line = fx.Line
    valves = fx.Invoice(
        vendor="Thornbury Valves", address="Gala 21, Imaginary Compound, Vasai (fictional)", buyer="Meridian Castings", number="TV/26-27/882",
        date_text="21-12-2026", date_iso="2026-12-21", po="PO-071", money=fx.indian, printed_total="35677.00",
        lines=[Line("", "Ball valve 25 mm", "15", "NOS", "865.00"), Line("", "Check valve 40 mm", "8", "NOS", "1420.00"), Line("", "Pressure gauge", "12", "NOS", "491.55")],
        taxes=[("Add: CGST @ 9%", "tax_cgst", "2721.07"), ("Add: SGST @ 9%", "tax_sgst", "2721.07")])
    save("51-two-line-headings", valves, layout_p, layout="P")
    save("52-two-line-headings-scanned", replace(valves, number="TV/26-27/894", date_text="22-12-2026", date_iso="2026-12-22"), layout_p, scan=0.5, layout="P")

    british = fx.Invoice(
        vendor="Pennick & Rowe Ltd", address="4 Sample Row, Exampleton (fictional)", buyer="Meridian Castings", number="10482", date_text="21 December 2026",
        date_iso="2026-12-21", po="PO-072", currency="GBP",
        lines=[Line("", "Calibration of micrometer", "6", "", "48.00"), Line("", "Steel rule 300 mm", "10", "", "7.25")], taxes=[("VAT 20%", "tax_total", "72.10")])
    for item in british.lines:
        item.unit = ""
    save("53-british-invoice", british, layout_q, layout="Q")
    data, moved = photo(fx, replace(british, number="10497"), on(layout_q), 54)
    fx.write("54-british-invoice-photo", ".jpg", data, moved, source="scan", cohort="dev", document_type="invoice", layout="Q", expected_issues=[])

    software = fx.Invoice(
        vendor="Rosewater Engineering Works", address="Survey 18, Example Phata, Pune (fictional)", buyer="Meridian Castings", number="REW/1187",
        date_text="22-Dec-26", date_iso="2026-12-22", po="PO-073", money=fx.indian,
        lines=[Line("", "Machined flange 150 mm", "40", "NOS", "612.00"), Line("", "Foundation bolt set", "25", "NOS", "184.50")],
        taxes=[("CGST", "tax_cgst", "2618.33"), ("SGST", "tax_sgst", "2618.33")])
    save("55-accounting-software", software, layout_r, layout="R")
    save("56-accounting-software-wrong-total", replace(software, number="REW/1190", printed_total="35329.16"), layout_r, layout="R", expected_issues=["TOTAL_MISMATCH"])
    save("57-accounting-software-scanned", replace(software, number="REW/1204"), layout_r, scan=-0.8, layout="R")

    order = replace(software, date_text="10 Dec 2026", date_iso="2026-12-10", taxes=[], money=fx.western)
    save("58-letter-order", order, layout_t, layout="T", document_type="purchase_order")
    save("59-letter-order-scanned", replace(order, po="PO-074"), layout_t, scan=0.7, layout="T", document_type="purchase_order")
    receipt = fx.Receipt(software.vendor, "GRN-151", "PO-073", "21 Dec 2026", "2026-12-21", [("", x.description, x.unit, x.quantity, "0") for x in software.lines])
    save("60-inspection-report", receipt, layout_u, layout="U", document_type="goods_receipt")
    save("61-inspection-report-scanned", replace(receipt, number="GRN-152"), layout_u, scan=-0.6, layout="U", document_type="goods_receipt")

    about = {"document_type": "delivery_note"}
    drums = [("", "Hydraulic oil 200 L", "DRUM", "14", "14"), ("", "Oil filter", "BOX", "30", "28")]
    challan = Delivery("Fennimore Lubricants", "Lindmark Stores", "DC-2290", "SHP-2101", "20 Dec 2026", "2026-12-20", drums, remark="2 boxes missing")
    save("62-delivery-challan", challan, layout_v, layout="V", expected_issues=["DELIVERY_DIFFERENCE"], **about)
    save("63-delivery-challan-scanned", replace(challan, number="DC-2297", shipment="SHP-2108", lines=[drums[0], (*drums[1][:4], "30")], remark=""), layout_v,
         scan=0.9, layout="V", **about)
    parcels = [("", "Sensor modules", "", "5", "5"), ("", "Cable assemblies", "", "12", "12")]
    courier = Delivery("Quillfeather Instruments", "Lindmark Stores", "R-60177", "TRK-990412", "21 Dec 2026", "2026-12-21", parcels)
    save("64-courier-receipt", courier, layout_w, layout="W", **about)
    data, moved = photo(fx, replace(courier, number="R-60190", shipment="TRK-990455"), on(layout_w), 65)
    fx.write("65-courier-receipt-photo", ".jpg", data, moved, source="scan", cohort="dev", layout="W", expected_issues=[], **about)
