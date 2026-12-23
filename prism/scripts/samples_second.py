"""The second group of samples: layouts G to N, delivery notes, freight bills and turned pages.

They were scored with the first version of the rules before anything was changed (see docs/EVALUATION.md),
and then used to improve the rules. So they are development samples now.
"""

import io
from dataclasses import dataclass, field, replace
from decimal import Decimal


@dataclass
class Delivery:
    """What a carrier hands over: the goods, the shipment number and what was wrong at the door."""

    sender: str
    receiver: str
    number: str
    shipment: str
    date_text: str
    date_iso: str
    lines: list[tuple[str, str, str, str, str]]  # item code, description, unit, sent, arrived in good order
    remark: str = ""
    carrier: str = "Swiftmoor Carriers"


@dataclass
class Column:
    key: str | None  # None: a column PRISM does not need
    header: str
    x: float
    align: str = "left"
    fixed: str = ""


@dataclass
class Cells:
    shown: dict = field(default_factory=dict)
    truth: dict = field(default_factory=dict)


def invoice_cells(inv, item) -> Cells:
    shown = {"sku": item.sku, "description": item.description, "quantity": item.quantity, "unit": item.unit,
             "unit_price": inv.money(Decimal(item.unit_price)), "line_total": inv.money(item.total)}
    return Cells(shown, {**shown, "unit_price": item.unit_price, "line_total": str(item.total)})


def delivery_cells(line) -> Cells:
    cells = dict(zip(("sku", "description", "unit", "dispatched", "delivered"), line, strict=True))
    return Cells(cells, cells)


def table(fx, s, columns, rows, top, *, step=17, size=9, wrap=40, rule=True):
    """`wrap`: a description longer than this continues on the next printed line."""
    for c in columns:
        s.text(c.x, top, c.header, size - 0.5, bold=True, align=c.align)
    if rule:
        s.rule(top + 6)
    y = top + step + 4
    for index, cells in enumerate(rows):
        extra = 0
        for c in columns:
            if c.key is None:
                s.text(c.x, y, c.fixed or str(index + 1), size, align=c.align)
                continue
            text = cells.shown[c.key]
            if c.key.startswith("_"):  # printed, but not something PRISM is asked for
                s.text(c.x, y, text, size, align=c.align)
                continue
            if c.key == "description" and len(text) > wrap:
                cut = text.rfind(" ", 0, wrap)
                s.text(c.x, y, text[:cut], size, key=c.key, truth=cells.truth[c.key], line=index)
                s.text(c.x, y + size + 2, text[cut + 1:], size)
                extra = size + 2
            else:
                s.text(c.x, y, text, size, align=c.align, key=c.key, truth=cells.truth[c.key], line=index)
        y += step + extra
    if rule:
        s.rule(y - 8)
    return y


def pairs(s, items, dx, size=9, bold=True):
    """items: (x, y, label, value, key, truth)."""
    for x, y, label, value, key, truth in items:
        s.text(x, y, label, size)
        s.text(x + dx, y, value, size, bold=bold, key=key, truth=truth)


def layout_g(fx, s, inv):
    """Boxed details, long descriptions on two lines, a tax code column, totals with a colon."""
    s.text(50, 60, inv.vendor, 16, bold=True, key="vendor_name")
    s.text(50, 74, inv.address, 8, color=fx.GREY)
    s.text(fx.W - 50, 60, "TAX INVOICE", 11, bold=True, align="right")
    s.rule(88, weight=1.2)
    pairs(s, [(50, 106, "Invoice Ref. No.", inv.number, "invoice_number", inv.number), (320, 106, "Inv. Date", inv.date_text, "invoice_date", inv.date_iso),
              (50, 122, "Customer PO No.", inv.po, "po_reference", inv.po), (320, 122, "Curr.", inv.currency, "currency", inv.currency)], 95)
    s.text(50, 146, f"Ship To: {inv.buyer}", 9)
    columns = [Column(None, "Sl.", 50), Column("sku", "Material Code", 75), Column("description", "Item Description", 155),
               Column(None, "HSN/SAC", 318, fixed="7318"), Column("quantity", "Billed Qty", 415, "right"), Column("unit", "Units", 424),
               Column("unit_price", "Price/Unit", 500, "right"), Column("line_total", "Net Amt", fx.W - 40, "right")]
    end = table(fx, s, columns, [invoice_cells(inv, x) for x in inv.lines], 176, wrap=30)
    fx.totals(s, inv, end + 14, 360, fx.W - 40, {"subtotal": "Total Before Tax:", "discount": "Rebate:", "shipping": "Transport Charges:",
                                                 "total": "Invoice Value:"})
    s.footer()


def layout_h(fx, s, inv):
    """Labels above values in a strip, no item code, quantity last but two, totals in a left box."""
    s.text(fx.W / 2, 46, "INVOICE", 13, bold=True, align="right")
    s.text(50, 78, inv.vendor, 15, bold=True, key="vendor_name")
    s.text(50, 91, inv.address, 8, color=fx.GREY)
    for x, label, value, key, truth in [(50, "INVOICE NUM", inv.number, "invoice_number", inv.number), (175, "DATE ISSUED", inv.date_text, "invoice_date", inv.date_iso),
                                        (300, "ORDER REFERENCE", inv.po, "po_reference", inv.po), (440, "PAYMENT TERMS", "30 days", None, None)]:
        s.text(x, 118, label, 7.5, color=fx.GREY)
        s.text(x, 131, value, 10, key=key, truth=truth)
    columns = [Column("description", "Product / Service", 50), Column("unit_price", "Unit Cost", 330, "right"), Column("quantity", "No. of Units", 420, "right"),
               Column("line_total", "Extended Price", fx.W - 50, "right")]
    end = table(fx, s, columns, [invoice_cells(inv, x) for x in inv.lines], 170, wrap=48)
    fx.totals(s, inv, end + 18, 50, 300, {"subtotal": "Goods Value", "discount": "Deduction", "shipping": "Carriage", "total": "Balance Due"},
              prefix=f"{inv.currency} ")
    s.fields["currency"] = {**s.fields["grand_total"], "value": inv.currency}
    s.footer()


def layout_i(fx, s, inv):
    """A carrier's bill for moving one shipment."""
    s.text(50, 58, inv.vendor, 17, bold=True, key="vendor_name")
    s.text(50, 72, inv.address, 8, color=fx.GREY)
    s.text(fx.W - 50, 58, "FREIGHT INVOICE", 12, bold=True, align="right")
    pairs(s, [(50, 106, "Bill No:", inv.number, "invoice_number", inv.number), (50, 122, "Bill Date:", inv.date_text, "invoice_date", inv.date_iso),
              (320, 106, "Shipment Ref:", inv.po, "shipment_reference", inv.po), (320, 122, "Currency:", inv.currency, "currency", inv.currency)], 85)
    s.text(50, 146, f"Billed to: {inv.buyer}", 9)
    columns = [Column("description", "Charge Description", 50), Column("quantity", "Qty", 330, "right"), Column("unit", "Basis", 345),
               Column("unit_price", "Rate", 450, "right"), Column("line_total", "Amount", fx.W - 50, "right")]
    end = table(fx, s, columns, [invoice_cells(inv, x) for x in inv.lines], 176)
    fx.totals(s, inv, end + 14, 370, fx.W - 50, {"subtotal": "Sub-Total", "discount": "Discount", "shipping": "Other", "total": "Total Payable"})
    s.footer()


def layout_k(fx, s, inv):
    """A purchase order with a delivery schedule and the supplier in a box."""
    s.text(50, 58, "PURCHASE ORDER", 15, bold=True)
    s.text(fx.W - 50, 58, inv.buyer, 11, align="right")
    s.rule(70, weight=1.2)
    pairs(s, [(50, 92, "Vendor Name", inv.vendor, "vendor_name", inv.vendor), (330, 92, "P.O. Number", inv.po, "po_number", inv.po),
              (50, 108, "Payment Terms", "30 days", None, None), (330, 108, "P.O. Date", inv.date_text, "po_date", inv.date_iso),
              (330, 124, "Currency", inv.currency, "currency", inv.currency)], 85)
    columns = [Column(None, "Line", 50), Column("sku", "Material No.", 85), Column("description", "Material Description", 165),
               Column("quantity", "Ordered Qty", 385, "right"), Column("unit", "UOM", 395), Column("unit_price", "Unit Rate", 475, "right"),
               Column("line_total", "Line Value", fx.W - 50, "right")]
    end = table(fx, s, columns, [invoice_cells(inv, x) for x in inv.lines], 160)
    s.text(380, end + 16, "Total PO Value", 10, bold=True)
    s.text(fx.W - 50, end + 16, inv.money(inv.subtotal), 10, bold=True, align="right", key="order_total", truth=str(inv.subtotal))
    s.footer()


def layout_l(fx, s, grn):
    """Material receipt with the quantity inspected."""
    s.text(50, 56, grn.buyer, 13, bold=True)
    s.text(fx.W - 50, 56, "MATERIAL RECEIPT NOTE", 13, bold=True, align="right")
    pairs(s, [(50, 92, "MRN No.", grn.number, "receipt_number", grn.number), (50, 108, "Receipt Dt.", grn.date_text, "received_date", grn.date_iso),
              (320, 92, "Vendor Name", grn.vendor, "vendor_name", grn.vendor), (320, 108, "P.O. Number", grn.po, "po_reference", grn.po)], 80)
    columns = [Column("sku", "Material No.", 50), Column("description", "Material Description", 130), Column("unit", "Units", 330),
               Column("received", "Recd. Qty", 420, "right"), Column("accepted", "Acc. Qty", 485, "right"), Column("rejected", "Rej. Qty", fx.W - 50, "right")]
    cells = [fx.receipt_cells(x) for x in grn.lines]
    table(fx, s, columns, [Cells(c, c) for c in cells], 146)
    s.footer()


def layout_m(fx, s, d):
    """A delivery note signed at the door."""
    s.text(50, 58, d.carrier, 11)
    s.text(fx.W - 50, 58, "DELIVERY NOTE", 14, bold=True, align="right")
    s.rule(70)
    pairs(s, [(50, 92, "Delivery Note No:", d.number, "delivery_number", d.number), (50, 108, "Shipment Ref:", d.shipment, "shipment_reference", d.shipment),
              (50, 124, "Delivery Date:", d.date_text, "delivery_date", d.date_iso), (320, 92, "Sender:", d.sender, "vendor_name", d.sender),
              (320, 108, "Deliver To:", d.receiver, "receiver_name", d.receiver)], 92)
    columns = [Column("sku", "Item Code", 50), Column("description", "Description", 125), Column("unit", "Unit", 340),
               Column("dispatched", "Dispatched", 450, "right"), Column("delivered", "Delivered", fx.W - 50, "right")]
    end = table(fx, s, columns, [delivery_cells(x) for x in d.lines], 162)
    if d.remark:
        s.text(50, end + 20, "Remarks:", 9)
        s.text(110, end + 20, d.remark, 9, key="remarks")
    s.text(50, end + 60, "Received by (signature)", 8, color=fx.GREY)
    s.footer()


def layout_n(fx, s, d):
    """A proof of delivery with labels above the values."""
    s.text(50, 54, "PROOF OF DELIVERY", 15, bold=True)
    s.rule(66, weight=1.5)
    for x, label, value, key, truth in [(50, "POD No.", d.number, "delivery_number", d.number), (150, "Consignment No.", d.shipment, "shipment_reference", d.shipment),
                                        (270, "Delivered On", d.date_text, "delivery_date", d.date_iso), (370, "Consignor", d.sender, "vendor_name", d.sender),
                                        (480, "Consignee", d.receiver, "receiver_name", d.receiver)]:
        s.text(x, 86, label, 8, color=fx.GREY)
        s.text(x, 100, value, 9, key=key, truth=truth)
    columns = [Column("description", "Goods", 50), Column("unit", "Packing", 300), Column("dispatched", "Sent Qty", 430, "right"),
               Column("delivered", "Good Condition", fx.W - 50, "right")]
    end = table(fx, s, columns, [delivery_cells(x) for x in d.lines], 136)
    if d.remark:
        s.text(50, end + 18, "Delivery Remarks", 9)
        s.text(150, end + 18, d.remark, 9, key="remarks")
    s.footer()


def turned(fx, pages, quarter_turns):
    return [page.rotate(90 * quarter_turns, expand=True) for page in pages]


def turned_pdf(fx, pages) -> bytes:
    """Like pages_to_pdf, but keeps the shape of a page that was scanned sideways."""
    from reportlab.lib.utils import ImageReader
    from reportlab.pdfgen.canvas import Canvas

    buffer = io.BytesIO()
    canvas = Canvas(buffer, invariant=1)
    for page in pages:
        size = (page.width * 72 / 200, page.height * 72 / 200)
        canvas.setPageSize(size)
        packed = io.BytesIO()
        page.save(packed, "JPEG", quality=70)
        packed.seek(0)
        canvas.drawImage(ImageReader(packed), 0, 0, *size)
        canvas.showPage()
    canvas.save()
    return buffer.getvalue()


def photo(fx, inv, draw, seed):
    pdf, truth = fx.build(inv, draw)
    pages, moved = fx.scan(pdf, truth, dpi=150, angle=1.3, noise=8, blur=0.5, quality=55, seed=seed)
    buffer = io.BytesIO()
    pages[0].save(buffer, "JPEG", quality=70, dpi=(150, 150))
    return buffer.getvalue(), moved


def write_second(fx):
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
    brass = fx.Invoice(
        vendor="Aldermoor Brassware", address="Plot 9, Sample Nagar, Kolhapur (fictional)", buyer="Meridian Castings", number="AB-3310", currency="INR",
        date_text="14 Dec 2026", date_iso="2026-12-14", po="PO-061", money=fx.indian,
        lines=[Line("BR-101", "Brass bush for pump shaft with flange", "24", "PCS", "318.50"), Line("BR-204", "Brass elbow", "60", "PCS", "92.00"),
               Line("BR-377", "Threaded brass reducer 25 mm to 15 mm", "16", "PCS", "147.25")],
        taxes=[("CGST 9%", "tax_cgst", "1396.62"), ("SGST 9%", "tax_sgst", "1396.62")], shipping="450.00")
    save("31-boxed-details", brass, layout_g, layout="G")
    save("32-boxed-details-scanned", replace(brass, number="AB-3322", date_text="15 Dec 2026", date_iso="2026-12-15"), layout_g, scan=0.6, layout="G")
    save("33-boxed-details-wrong-total", replace(brass, number="AB-3341", printed_total="19761.24"), layout_g, layout="G", expected_issues=["TOTAL_MISMATCH"])

    paint = fx.Invoice(
        vendor="Tidewell Coatings", address="Unit 40, Placeholder Lane, Surat (fictional)", buyer="Meridian Castings", number="2026/0884", title="INVOICE",
        date_text="11/12/2026", date_iso="2026-12-11", po="PO-066",
        lines=[Line("", "Epoxy primer grey 20 L", "8", "", "2150.00"), Line("", "Thinner 5 L", "12", "", "640.00"), Line("", "Surface preparation, one day", "2", "", "3800.00")],
        taxes=[("IGST 18%", "tax_igst", "5785.20")], discount="340.00")
    for item in paint.lines:
        item.unit = ""
    save("34-label-strip", paint, layout_h, layout="H")
    data, moved = photo(fx, replace(paint, number="2026/0891"), on(layout_h), 35)
    fx.write("35-label-strip-photo", ".jpg", data, moved, source="scan", cohort="dev", document_type="invoice", layout="H", expected_issues=[])

    freight = fx.Invoice(
        vendor="Swiftmoor Carriers", address="Dock 3, Example Port Road, Mumbai (fictional)", buyer="Harbourline Freight", number="SC-70412",
        date_text="16 Dec 2026", date_iso="2026-12-16", po="SHP-2041",
        lines=[Line("", "Line haul Mumbai to Pune", "1", "TRIP", "14500.00"), Line("", "Loading and unloading", "18", "PALLET", "120.00"),
               Line("", "Waiting time", "2", "HOUR", "350.00")],
        taxes=[("GST 5%", "tax_total", "868.00")])
    save("36-freight-bill", freight, layout_i, layout="I")
    save("37-freight-bill-scanned", replace(freight, number="SC-70455", po="SHP-2057", date_text="19 Dec 2026", date_iso="2026-12-19"), layout_i, scan=-0.7, layout="I")

    order = replace(brass, date_text="03 Dec 2026", date_iso="2026-12-03", taxes=[], shipping=None, money=fx.western)
    save("38-order-with-lines", order, layout_k, layout="K", document_type="purchase_order")
    save("39-order-with-lines-scanned", replace(order, po="PO-067"), layout_k, scan=0.9, layout="K", document_type="purchase_order")
    receipt = fx.Receipt(brass.vendor, "MRN-0415", "PO-061", "13 Dec 2026", "2026-12-13", [(x.sku, x.description, x.unit, x.quantity, "0") for x in brass.lines])
    save("40-material-receipt", receipt, layout_l, layout="L", document_type="goods_receipt")

    parts = [("PMP-20", "Centrifugal pump", "CRATE", "6", "6"), ("VLV-08", "Gate valve 80 mm", "BOX", "24", "24"), ("GSK-11", "Gasket set", "CARTON", "40", "40")]
    note = Delivery("Oakhaven Pumps", "Lindmark Stores", "DN-88120", "SHP-2041", "15 Dec 2026", "2026-12-15", parts)
    about = {"document_type": "delivery_note"}
    save("41-delivery-note", note, layout_m, layout="M", **about)
    short = replace(note, number="DN-88163", shipment="SHP-2057", date_text="18 Dec 2026", date_iso="2026-12-18",
                    lines=[parts[0], (*parts[1][:4], "21"), parts[2]], remark="3 boxes of gate valves damaged by water")
    save("42-delivery-note-short-scanned", short, layout_m, scan=0.8, layout="M", expected_issues=["DELIVERY_DIFFERENCE"], **about)
    save("43-proof-of-delivery", replace(note, number="POD-5512", shipment="SHP-2063"), layout_n, layout="N", **about)
    data, moved = photo(fx, replace(note, number="POD-5530", shipment="SHP-2070", remark="Left at gate 2"), on(layout_n), 44)
    fx.write("44-proof-of-delivery-photo", ".jpg", data, moved, source="scan", cohort="dev", layout="N", expected_issues=[], **about)

    # Known layouts, scanned the wrong way round. Positions are not scored for these.
    for name, turns, number in [("45-scanned-sideways", 1, "NA/26-27/0502"), ("46-scanned-upside-down", 2, "NA/26-27/0511")]:
        pdf, truth = fx.build(replace(fx.ALLOYS, number=number), fx.layout_b)
        pages, moved = fx.scan(pdf, truth, angle=0.4, seed=int(name[:2]))
        fx.write(name, ".pdf", turned_pdf(fx, turned(fx, pages, turns)), moved, source="scan", cohort="dev", document_type="invoice", layout="B",
                 expected_issues=[])
