"""Layouts D (invoice), E (purchase order) and F (goods receipt).

They were the unseen layouts for the first version of the rules. The second version was written with them in view,
so they are development samples now. The unseen layouts are in held_out.py.
"""

from dataclasses import replace


def layout_d(fx, s, inv):
    """Right-hand totals box, unusual labels, serial-number column, amounts in the middle of the page."""
    s.rule(40, weight=2)
    s.text(50, 70, "INVOICE", 11, bold=True)
    s.text(50, 96, inv.vendor, 14, bold=True, key="vendor_name")
    s.text(50, 110, inv.address, 8, color=fx.GREY)
    s.text(380, 70, "Bill No.", 8)
    s.text(fx.W - 50, 70, inv.number, 10, align="right", key="invoice_number")
    s.text(380, 86, "Dated", 8)
    s.text(fx.W - 50, 86, inv.date_text, 10, align="right", key="invoice_date", truth=inv.date_iso)
    s.text(380, 102, "Your Order Ref", 8)
    s.text(fx.W - 50, 102, inv.po, 10, align="right", key="po_reference")
    s.text(50, 146, "Billed to:", 8, color=fx.GREY)
    s.text(50, 159, inv.buyer, 10)
    top = 196
    for x, header, align in [(50, "S.No", "left"), (90, "Goods / Services", "left"), (300, "HSN", "left"), (390, "Qty.", "right"),
                             (470, "Rate (INR)", "right"), (fx.W - 50, "Amount (INR)", "right")]:
        s.text(x, top, header, 8.5, bold=True, align=align)
    s.rule(top + 6)
    y = top + 22
    for i, item in enumerate(inv.lines):
        s.text(50, y, str(i + 1), 9)
        s.text(90, y, item.description, 9, key="description", line=i)
        s.text(300, y, "7318", 9)
        s.text(390, y, f"{item.quantity} {item.unit}", 9, align="right", key="quantity", truth=item.quantity, line=i)
        s.text(470, y, inv.money(fx.Decimal(item.unit_price)), 9, align="right", key="unit_price", truth=item.unit_price, line=i)
        s.text(fx.W - 50, y, inv.money(item.total), 9, align="right", key="line_total", truth=str(item.total), line=i)
        y += 16
    s.rule(y - 6)
    fx.totals(s, inv, y + 14, 360, fx.W - 50,
              {"subtotal": "Taxable Amount", "discount": "Trade Discount", "shipping": "Freight Charges", "total": "Net Payable"},
              prefix="Rs. ")
    s.fields["currency"] = {**s.fields["grand_total"], "value": "INR"}
    s.footer()


def layout_e(fx, s, inv):
    """A purchase order with short labels, a serial number and a delivery column."""
    s.text(fx.W / 2 - 50, 48, "PURCHASE ORDER", 12, bold=True)
    s.rule(56, weight=1.5)
    s.text(50, 78, inv.buyer, 13, bold=True)
    s.text(50, 104, "To, M/s", 8, color=fx.GREY)
    s.text(50, 118, inv.vendor, 11, bold=True, key="vendor_name")
    for y, label, value, key, truth in [(78, "Order Ref.", inv.po, "po_number", inv.po), (94, "Dt.", inv.date_text, "po_date", inv.date_iso)]:
        s.text(400, y, label, 9)
        s.text(fx.W - 50, y, value, 9, align="right", key=key, truth=truth)
    top = 156
    for x, header, align in [(50, "Sr", "left"), (75, "Material", "left"), (300, "Reqd Qty", "right"), (320, "UoM", "left"),
                             (420, "Basic Rate", "right"), (440, "Deliver By", "left"), (fx.W - 50, "Net Value", "right")]:
        s.text(x, top, header, 8.5, bold=True, align=align)
    s.rule(top + 6)
    y = top + 22
    for i, item in enumerate(inv.lines):
        s.text(50, y, str(i + 1), 9)
        s.text(75, y, item.description, 9, key="description", line=i)
        s.text(300, y, item.quantity, 9, align="right", key="quantity", line=i)
        s.text(320, y, item.unit, 9, key="unit", line=i)
        s.text(420, y, inv.money(fx.Decimal(item.unit_price)), 9, align="right", key="unit_price", truth=item.unit_price, line=i)
        s.text(440, y, "10/12/2026", 9)
        s.text(fx.W - 50, y, inv.money(item.total), 9, align="right", key="line_total", truth=str(item.total), line=i)
        y += 16
    s.rule(y - 6)
    s.text(360, y + 14, "Total Order Value", 9, bold=True)
    s.text(fx.W - 50, y + 14, f"INR {inv.money(inv.subtotal)}", 9, bold=True, align="right", key="order_total", truth=str(inv.subtotal))
    s.fields["currency"] = {**s.fields["order_total"], "value": "INR"}
    s.footer()


def layout_f(fx, s, grn):
    """A goods received note with the supplier's delivery quantity beside what was accepted."""
    s.text(50, 52, "GOODS RECEIVED NOTE", 15, bold=True)
    s.text(fx.W - 50, 52, grn.buyer, 10, align="right")
    s.rule(62)
    for x, label, value, key, truth in [
        (50, "GRN Ref", grn.number, "receipt_number", grn.number), (170, "Dt. of Receipt", grn.date_text, "received_date", grn.date_iso),
        (300, "P.O. Ref", grn.po, "po_reference", grn.po), (410, "Party", grn.vendor, "vendor_name", grn.vendor),
    ]:
        s.text(x, 82, label, 8, color=fx.GREY)
        s.text(x, 96, value, 10, key=key, truth=truth)
    top = 130
    columns = [("description", "Material", 50, "left"), ("unit", "UoM", 270, "left"), ("received", "Challan Qty", 370, "right"),
               ("accepted", "OK Qty", 450, "right"), ("rejected", "Rej. Qty", fx.W - 50, "right")]
    for _, header, x, align in columns:
        s.text(x, top, header, 8.5, bold=True, align=align)
    s.rule(top + 6)
    y = top + 22
    for i, line in enumerate(grn.lines):
        cells = fx.receipt_cells(line)
        for key, _, x, align in columns:
            s.text(x, y, cells[key], 9, align=align, key=key, line=i)
        y += 16
    s.rule(y - 6)
    s.text(50, y + 40, "Stores In-charge", 8, color=fx.GREY)
    s.footer()


def write_first(fx):
    base = fx.Invoice(
        vendor="Corvane Tooling", address="Bay 12, Imaginary Estate, Satara (fictional)", buyer="Meridian Castings",
        number="CT-5590", date_text="17/12/2026", date_iso="2026-12-17", po="PO-031", title="INVOICE", money=fx.indian,
        lines=[fx.Line("", "Carbide insert CNMG", "40", "NOS", "312.50"), fx.Line("", "Boring bar 20 mm", "6", "NOS", "2450.00"),
               fx.Line("", "Coolant concentrate", "3", "CAN", "1890.00")],
        taxes=[("CGST 9%", "tax_cgst", "2958.30"), ("SGST 9%", "tax_sgst", "2958.30")],
    )
    about = {"cohort": "dev", "document_type": "invoice", "layout": "D"}
    draw = lambda s, inv: layout_d(fx, s, inv)  # noqa: E731

    pdf, truth = fx.build(base, draw)
    fx.write("21-new-layout", ".pdf", pdf, truth, source="native", expected_issues=[], **about)

    pdf, truth = fx.build(replace(base, number="CT-5604", printed_total="39783.60"), draw)
    fx.write("22-new-layout-wrong-total", ".pdf", pdf, truth, source="native", expected_issues=["TOTAL_MISMATCH"], **about)

    pdf, truth = fx.build(replace(base, number="CT-5611", date_text="19 Dec 2026", date_iso="2026-12-19", shipping="850.00"), draw)
    pages, moved = fx.scan(pdf, truth, angle=-0.9, seed=5)
    fx.write("23-new-layout-scanned", ".pdf", fx.pages_to_pdf(pages), moved, source="scan", expected_issues=[], **about)

    order = replace(base, date_text="02/12/2026", date_iso="2026-12-02", taxes=[])
    pdf, truth = fx.build(order, lambda s, inv: layout_e(fx, s, inv))
    fx.write("24-new-order-layout", ".pdf", pdf, truth, source="native", cohort="dev", document_type="purchase_order", layout="E",
             expected_issues=[])

    receipt = fx.Receipt("Corvane Tooling", "GRN-130", "PO-031", "16/12/2026", "2026-12-16",
                         [("", x.description, x.unit, x.quantity, "0") for x in base.lines])
    pdf, truth = fx.build(receipt, lambda s, grn: layout_f(fx, s, grn))
    pages, moved = fx.scan(pdf, truth, angle=0.7, seed=7)
    fx.write("25-new-receipt-layout-scanned", ".pdf", fx.pages_to_pdf(pages), moved, source="scan", cohort="dev",
             document_type="goods_receipt", layout="F", expected_issues=[])
