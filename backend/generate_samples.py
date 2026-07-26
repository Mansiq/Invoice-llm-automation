"""
generate_samples.py
--------------------
Creates the sample invoice PDFs used to build & demo the pipeline.
Produces 3 PDF "families" as described in the assignment:
  - well-structured (clean labeled fields)      -> invoice_01, invoice_05(dup), invoice_06
  - unstructured (messy / bundled / implied PO)  -> invoice_02, invoice_03
  - scanned (image only, needs OCR)              -> invoice_04
Plus one more structured-but-unapproved-vendor case -> invoice_07

Run: python3 generate_samples.py
Outputs into ../sample_data/
"""
import os
from reportlab.lib.pagesizes import letter
from reportlab.pdfgen import canvas
from reportlab.lib.units import inch
from PIL import Image, ImageDraw, ImageFont
import img2pdf

OUT = os.path.join(os.path.dirname(__file__), "..", "sample_data")
os.makedirs(OUT, exist_ok=True)


def structured_invoice(path, vendor, invoice_no, date, po_line, items, subtotal, tax, total, tax_label="Tax (8%)"):
    """Clean, well-labeled invoice - simulates a 'good' machine-readable PDF."""
    c = canvas.Canvas(path, pagesize=letter)
    w, h = letter
    y = h - inch

    c.setFont("Helvetica-Bold", 16)
    c.drawString(inch, y, vendor)
    y -= 22
    c.setFont("Helvetica", 10)
    c.drawString(inch, y, "123 Industrial Ave, Chicago, IL 60601")
    y -= 14
    c.drawString(inch, y, "accounts@%s.com" % vendor.lower().replace(" ", "").replace("&", "and").replace(".", ""))
    y -= 30

    c.setFont("Helvetica-Bold", 13)
    c.drawString(inch, y, "INVOICE")
    y -= 20

    c.setFont("Helvetica", 10)
    if invoice_no:
        c.drawString(inch, y, f"Invoice Number: {invoice_no}")
        y -= 14
    if date:
        c.drawString(inch, y, f"Invoice Date: {date}")
        y -= 14
    if po_line:
        c.drawString(inch, y, po_line)
        y -= 14
    y -= 10

    # Table header
    c.setFont("Helvetica-Bold", 10)
    c.drawString(inch, y, "Description")
    c.drawString(4 * inch, y, "Qty")
    c.drawString(4.8 * inch, y, "Unit Price")
    c.drawString(6 * inch, y, "Line Total")
    y -= 6
    c.line(inch, y, 7.3 * inch, y)
    y -= 16

    c.setFont("Helvetica", 10)
    for desc, qty, unit, line_total in items:
        c.drawString(inch, y, desc)
        c.drawString(4 * inch, y, str(qty))
        c.drawString(4.8 * inch, y, f"${unit:,.2f}")
        c.drawString(6 * inch, y, f"${line_total:,.2f}")
        y -= 16

    y -= 10
    c.line(4.6 * inch, y, 7.3 * inch, y)
    y -= 16
    c.drawString(4.8 * inch, y, "Subtotal:")
    c.drawString(6 * inch, y, f"${subtotal:,.2f}")
    y -= 16
    c.drawString(4.8 * inch, y, f"{tax_label}:")
    c.drawString(6 * inch, y, f"${tax:,.2f}")
    y -= 16
    c.setFont("Helvetica-Bold", 11)
    c.drawString(4.8 * inch, y, "Total Due:")
    c.drawString(6 * inch, y, f"${total:,.2f}")

    c.showPage()
    c.save()
    print(f"created {path}")


def unstructured_invoice(path, vendor, invoice_no, date_sentence, po_sentence, body_paragraphs, amount_due):
    """Messy layout: prose paragraphs, bundled line items, PO mentioned inline, tax embedded."""
    c = canvas.Canvas(path, pagesize=letter)
    w, h = letter
    y = h - inch

    c.setFont("Helvetica-Bold", 14)
    c.drawString(inch, y, vendor.upper())
    y -= 26
    c.setFont("Helvetica-Oblique", 11)
    c.drawString(inch, y, "Statement of Services Rendered")
    y -= 30

    c.setFont("Helvetica", 10)
    intro = f"Invoice Ref: {invoice_no}    {date_sentence}"
    c.drawString(inch, y, intro)
    y -= 20
    c.drawString(inch, y, po_sentence)
    y -= 26

    for para in body_paragraphs:
        for line in _wrap(para, 95):
            c.drawString(inch, y, line)
            y -= 14
        y -= 8

    y -= 10
    c.setFont("Helvetica-Bold", 12)
    c.drawString(inch, y, f"Amount Due: ${amount_due:,.2f}  (all charges & applicable taxes included)")

    c.showPage()
    c.save()
    print(f"created {path}")


def _wrap(text, width):
    import textwrap
    return textwrap.wrap(text, width)


def scanned_invoice(path, vendor, invoice_no, date, po_line, items, subtotal, tax, total):
    """
    Renders an invoice onto a raster image (like a phone photo / scan of a paper invoice)
    then saves it as an IMAGE-ONLY pdf with NO text layer, forcing the OCR path.
    """
    img_w, img_h = 1700, 2200  # ~ letter size at 200dpi
    img = Image.new("RGB", (img_w, img_h), "white")
    draw = ImageDraw.Draw(img)

    try:
        font_big = ImageFont.truetype("/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf", 42)
        font_h = ImageFont.truetype("/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf", 30)
        font_reg = ImageFont.truetype("/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf", 26)
    except Exception:
        font_big = font_h = font_reg = ImageFont.load_default()

    y = 80
    draw.text((100, y), vendor, font=font_big, fill="black"); y += 60
    draw.text((100, y), "456 Foundry Road, Gary, IN 46402", font=font_reg, fill="black"); y += 60
    draw.text((100, y), "INVOICE", font=font_h, fill="black"); y += 55
    draw.text((100, y), f"Invoice Number: {invoice_no}", font=font_reg, fill="black"); y += 40
    draw.text((100, y), f"Invoice Date: {date}", font=font_reg, fill="black"); y += 40
    draw.text((100, y), po_line, font=font_reg, fill="black"); y += 60

    draw.text((100, y), "Description", font=font_h, fill="black")
    draw.text((900, y), "Qty", font=font_h, fill="black")
    draw.text((1050, y), "Unit Price", font=font_h, fill="black")
    draw.text((1300, y), "Line Total", font=font_h, fill="black")
    y += 45
    draw.line((100, y, 1550, y), fill="black", width=3)
    y += 20

    for desc, qty, unit, line_total in items:
        draw.text((100, y), desc, font=font_reg, fill="black")
        draw.text((900, y), str(qty), font=font_reg, fill="black")
        draw.text((1050, y), f"${unit:,.2f}", font=font_reg, fill="black")
        draw.text((1300, y), f"${line_total:,.2f}", font=font_reg, fill="black")
        y += 45

    y += 20
    draw.line((950, y, 1550, y), fill="black", width=2)
    y += 30
    draw.text((1050, y), "Subtotal:", font=font_reg, fill="black")
    draw.text((1300, y), f"${subtotal:,.2f}", font=font_reg, fill="black"); y += 40
    draw.text((1050, y), "Tax:", font=font_reg, fill="black")
    draw.text((1300, y), f"${tax:,.2f}", font=font_reg, fill="black"); y += 40
    draw.text((1050, y), "Total Due:", font=font_h, fill="black")
    draw.text((1300, y), f"${total:,.2f}", font=font_h, fill="black")

    # slight rotation + light noise to mimic a real scanned document
    img = img.rotate(0.6, expand=True, fillcolor="white")

    tmp_png = path.replace(".pdf", "_tmp.png")
    img.save(tmp_png)
    with open(path, "wb") as f:
        f.write(img2pdf.convert(tmp_png))
    os.remove(tmp_png)
    print(f"created {path} (image-only, OCR required)")


# ---------------------------------------------------------------------------
# 1. HAPPY PATH - well structured, PO explicit, amount matches PO within tolerance
# ---------------------------------------------------------------------------
structured_invoice(
    os.path.join(OUT, "invoice_01_structured_happy.pdf"),
    vendor="Acme Industrial Supplies",
    invoice_no="INV-8841",
    date="2026-03-05",
    po_line="Purchase Order No.: PO-1001",
    items=[
        ("Steel Brackets (Model SB-200)", 500, 15.00, 7500.00),
        ("Hex Bolts (10mm, box of 100)", 40, 100.00, 4000.00),
    ],
    subtotal=11500.00,
    tax=920.00,
    total=12420.00,
)

# ---------------------------------------------------------------------------
# 2. UNSTRUCTURED - split PO part A: PO referenced inline, tax embedded, partial amount
# ---------------------------------------------------------------------------
unstructured_invoice(
    os.path.join(OUT, "invoice_02_unstructured_splitPO_partA.pdf"),
    vendor="BlueSky Logistics",
    invoice_no="BSL-2026-0091",
    date_sentence="Dated the 5th of March, 2026",
    po_sentence="This statement covers freight services rendered against your Purchase Order PO-1002 (partial shipment 1 of 2).",
    body_paragraphs=[
        "BlueSky Logistics was engaged to provide freight and warehousing services for the "
        "March shipment cycle. This covers truck charter, fuel surcharge, and warehouse "
        "handling for the first consignment under the referenced order.",
        "All applicable state and federal taxes have been calculated and included in the "
        "total amount shown below. A second and final statement for the remaining balance "
        "of the order will follow upon completion of the second consignment.",
    ],
    amount_due=8000.00,
)

# ---------------------------------------------------------------------------
# 3. UNSTRUCTURED - split PO part B: remaining balance, closes the PO
# ---------------------------------------------------------------------------
unstructured_invoice(
    os.path.join(OUT, "invoice_03_unstructured_splitPO_partB.pdf"),
    vendor="BlueSky Logistics",
    invoice_no="BSL-2026-0114",
    date_sentence="Dated the 2nd of April, 2026",
    po_sentence="Final statement (2 of 2) against your Purchase Order PO-1002 for the completed shipment cycle.",
    body_paragraphs=[
        "This concludes freight and warehousing services rendered under the referenced "
        "order for the March-April shipment cycle, covering the second and final consignment.",
        "All applicable taxes are included in the total amount shown below. No further "
        "invoices will be issued against this order.",
    ],
    amount_due=11950.00,
)

# ---------------------------------------------------------------------------
# 4. SCANNED - image only PDF, needs OCR. Clean content, exact PO match.
# ---------------------------------------------------------------------------
scanned_invoice(
    os.path.join(OUT, "invoice_04_scanned_ocr.pdf"),
    vendor="Crane & Co Manufacturing",
    invoice_no="CC-4471",
    date="2026-03-10",
    po_line="Purchase Order No.: PO-1003",
    items=[
        ("Custom Steel Fabrication", 1, 8000.00, 8000.00),
        ("Delivery Surcharge", 1, 400.00, 400.00),
    ],
    subtotal=8400.00,
    tax=0.00,
    total=8400.00,
)

# ---------------------------------------------------------------------------
# 5. DUPLICATE of invoice 1 (same vendor + invoice number) - accidental resend
# ---------------------------------------------------------------------------
import shutil
shutil.copyfile(
    os.path.join(OUT, "invoice_01_structured_happy.pdf"),
    os.path.join(OUT, "invoice_05_duplicate_of_01.pdf"),
)
print("created invoice_05_duplicate_of_01.pdf (byte-identical resend of invoice_01)")

# ---------------------------------------------------------------------------
# 6. MISSING CRITICAL FIELDS - no invoice number, no invoice date printed anywhere
# ---------------------------------------------------------------------------
c = canvas.Canvas(os.path.join(OUT, "invoice_06_missing_fields.pdf"), pagesize=letter)
w, h = letter
y = h - inch
c.setFont("Helvetica-Bold", 16)
c.drawString(inch, y, "Nova Office Interiors"); y -= 22
c.setFont("Helvetica", 10)
c.drawString(inch, y, "88 Furniture Row, Grand Rapids, MI 49503"); y -= 30
c.setFont("Helvetica-Bold", 13)
c.drawString(inch, y, "BILLING STATEMENT"); y -= 24
c.setFont("Helvetica", 10)
c.drawString(inch, y, "Re: Office furnishing order for HQ 3rd floor renovation"); y -= 30
c.setFont("Helvetica-Bold", 10)
c.drawString(inch, y, "Description"); c.drawString(4.8*inch, y, "Amount"); y -= 6
c.line(inch, y, 7.3*inch, y); y -= 16
c.setFont("Helvetica", 10)
c.drawString(inch, y, "Executive desks, chairs & storage units (bundled)"); c.drawString(4.8*inch, y, "$5,650.00"); y -= 16
c.drawString(inch, y, "Installation & delivery"); c.drawString(4.8*inch, y, "$450.00"); y -= 24
c.setFont("Helvetica-Bold", 11)
c.drawString(4.8*inch, y, "Total Due: $6,100.00")
c.showPage()
c.save()
print("created invoice_06_missing_fields.pdf (no invoice number / date anywhere)")

# ---------------------------------------------------------------------------
# 7. UNAPPROVED VENDOR / NO MATCHING PO
# ---------------------------------------------------------------------------
structured_invoice(
    os.path.join(OUT, "invoice_07_unapproved_vendor.pdf"),
    vendor="Rapid Freight Co",
    invoice_no="RFC-3302",
    date="2026-03-12",
    po_line="Purchase Order No.: PO-9999",
    items=[
        ("Expedited Freight Services", 1, 4500.00, 4500.00),
    ],
    subtotal=4500.00,
    tax=0.00,
    total=4500.00,
)

print("\nAll sample invoices generated in:", os.path.abspath(OUT))
