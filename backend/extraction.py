"""
extraction.py
-------------
Stage 1 of the pipeline: turn a raw invoice PDF (any of the 3 types) into a
structured dict of fields, with a confidence score and a list of extraction
flags. This module never talks to the PO system - it only reads the PDF.

Public entry point:
    extract_invoice(pdf_path: str) -> dict
"""
import re
import pdfplumber
import pytesseract

from pdf2image import convert_from_path

pytesseract.pytesseract.tesseract_cmd = r"C:\Program Files\Tesseract-OCR\tesseract.exe"

try:
    from llm_helpers import llm_extract_fields
except ImportError:
    llm_extract_fields = None

# ---------------------------------------------------------------------------
# Fields we consider "critical" - if any of these can't be found, the
# document cannot safely proceed to PO matching and must be flagged for a
# human instead (this is the "flag if not possible to move forward" rule).
# ---------------------------------------------------------------------------
CRITICAL_FIELDS = ["vendor_name", "invoice_number", "invoice_date", "total_amount"]


def extract_invoice(pdf_path: str) -> dict:
    """Main entry point. Returns a fully populated extraction result dict."""
    doc_type, raw_text, per_page_conf = _get_text_and_type(pdf_path)

    # Try the LLM first (if configured); llm_extract_fields returns None on
    # ANY problem - missing API key, network error, invalid JSON, or a
    # response missing a critical field - and we fall straight back to the
    # exact same regex pipeline as before. Nothing downstream needs to know
    # or care which path produced the fields.
    llm_fields = llm_extract_fields(raw_text) if llm_extract_fields else None

    if llm_fields is not None:
        extraction_method = "llm"
        fields = {
            "source_file": pdf_path,
            "doc_type": doc_type,
            "raw_text": raw_text,
            "vendor_name": llm_fields["vendor_name"],
            "invoice_number": llm_fields["invoice_number"],
            "invoice_date": llm_fields["invoice_date"],
            "po_number": llm_fields["po_number"],
            "subtotal": llm_fields["subtotal"],
            "tax": llm_fields["tax"],
            "total_amount": llm_fields["total_amount"],
            "line_items": _find_line_items(raw_text),  # LLM isn't asked for this
        }
    else:
        extraction_method = "regex"
        fields = {
            "source_file": pdf_path,
            "doc_type": doc_type,          # "digital" or "scanned"
            "raw_text": raw_text,
            "vendor_name": _find_vendor(raw_text),
            "invoice_number": _find_invoice_number(raw_text),
            "invoice_date": _find_date(raw_text),
            "po_number": _find_po_number(raw_text),
            "subtotal": _find_labeled_amount(raw_text, r"sub[\s-]?total"),
            "tax": _find_labeled_amount(raw_text, r"\btax\b"),
            "total_amount": _find_total(raw_text),
            "line_items": _find_line_items(raw_text),
        }

    fields["extraction_method"] = extraction_method

    flags = []
    missing = [f for f in CRITICAL_FIELDS if not fields.get(f)]
    if missing:
        flags.append(f"MISSING_CRITICAL_FIELDS: {', '.join(missing)}")

    # arithmetic sanity check when we have all three numbers
    if fields["subtotal"] and fields["tax"] and fields["total_amount"]:
        expected = round(fields["subtotal"] + fields["tax"], 2)
        if abs(expected - fields["total_amount"]) > 0.02:
            flags.append(
                f"ARITHMETIC_MISMATCH: subtotal+tax={expected} but total={fields['total_amount']}"
            )

    # confidence score: fraction of critical fields found, discounted for OCR
    conf = sum(1 for f in CRITICAL_FIELDS if fields.get(f)) / len(CRITICAL_FIELDS)
    if doc_type == "scanned":
        conf *= min(1.0, per_page_conf / 100.0) if per_page_conf else 0.85
    fields["extraction_confidence"] = round(conf, 2)

    if doc_type == "scanned" and fields["extraction_confidence"] < 0.6:
        flags.append("LOW_OCR_CONFIDENCE")

    fields["extraction_flags"] = flags
    fields["can_proceed"] = len(missing) == 0
    return fields


# ---------------------------------------------------------------------------
# PDF type detection + text acquisition
# ---------------------------------------------------------------------------
def _get_text_and_type(pdf_path: str):
    """
    Tries the fast path first (native text layer via pdfplumber).
    If a page has (almost) no extractable text, treats the PDF as scanned
    and falls back to OCR via pytesseract.
    """
    with pdfplumber.open(pdf_path) as pdf:
        digital_text = "\n".join((p.extract_text() or "") for p in pdf.pages)

    if len(digital_text.strip()) >= 40:
        return "digital", digital_text, None

    # Fall back to OCR. image_to_string preserves line breaks (needed for the
    # vendor-detection heuristic); image_to_data is used separately just to
    # compute a confidence score for the LOW_OCR_CONFIDENCE flag.
    images = convert_from_path(pdf_path, dpi=300)
    ocr_text_parts = []
    confidences = []
    for img in images:
        ocr_text_parts.append(pytesseract.image_to_string(img))
        data = pytesseract.image_to_data(img, output_type=pytesseract.Output.DICT)
        confs = [int(c) for c, w in zip(data["conf"], data["text"]) if w.strip() and int(c) >= 0]
        if confs:
            confidences.append(sum(confs) / len(confs))
    avg_conf = sum(confidences) / len(confidences) if confidences else 0
    return "scanned", "\n".join(ocr_text_parts), avg_conf


# ---------------------------------------------------------------------------
# Field-level regex extractors
# All are deliberately tolerant of messy / unstructured phrasing since real
# vendor invoices don't use consistent labels.
# ---------------------------------------------------------------------------
def _find_vendor(text: str):
    # Heuristic: the vendor name is virtually always the first non-empty
    # line of the document (letterhead), before any keyword lines appear.
    for line in text.splitlines():
        line = line.strip()
        if not line:
            continue
        if re.search(r"invoice|statement|purchase order|p\.?o\.?\s*#|bill", line, re.I):
            break
        return line
    return None


def _find_invoice_number(text: str):
    patterns = [
        r"invoice\s*(?:number|no\.?|#)\s*[:\-]?\s*([A-Za-z0-9\-\/]{3,})",
        r"invoice\s*ref(?:erence)?\s*[:\-]?\s*([A-Za-z0-9\-\/]{3,})",
        r"\bINV[-\s]?([A-Za-z0-9\-]{3,})",
    ]
    for pat in patterns:
        m = re.search(pat, text, re.I)
        if m:
            val = m.group(1) if m.lastindex else m.group(0)
            return val.strip().rstrip(".,")
    return None


def _find_date(text: str):
    patterns = [
        r"(?:invoice\s*date|dated?)\s*[:\-]?\s*(the\s+)?(\d{1,2}(?:st|nd|rd|th)?\s+of\s+\w+,?\s+\d{4})",
        r"(?:invoice\s*date|date)\s*[:\-]?\s*(\d{4}-\d{2}-\d{2})",
        r"(?:invoice\s*date|date)\s*[:\-]?\s*(\d{1,2}/\d{1,2}/\d{2,4})",
        r"(?:invoice\s*date|date)\s*[:\-]?\s*(\w+\s+\d{1,2},?\s+\d{4})",
        r"\b(\d{4}-\d{2}-\d{2})\b",
    ]
    for pat in patterns:
        m = re.search(pat, text, re.I)
        if m:
            groups = [g for g in m.groups() if g and "of" not in g.lower()[:3]]
            return (groups[-1] if groups else m.group(0)).strip()
    return None


def _find_po_number(text: str):
    patterns = [
        r"p\.?o\.?\s*(?:number|no\.?|#)?\s*[:\-]?\s*(PO[-\s]?\d+)",
        r"purchase\s*order\s*(?:no\.?|number|#)?\s*[:\-]?\s*(PO[-\s]?\d+)",
        r"\b(PO-\d{3,})\b",
    ]
    for pat in patterns:
        m = re.search(pat, text, re.I)
        if m:
            return m.group(1).upper().replace(" ", "-")
    return None


def _find_labeled_amount(text: str, label_pattern: str):
    # allow things like "Tax (8%):" - anything except a newline/$ between the
    # label word and the actual dollar figure
    pat = label_pattern + r"[^\n$]{0,15}\$?\s*([\d,]+\.\d{2})"
    m = re.search(pat, text, re.I)
    if m:
        return float(m.group(1).replace(",", ""))
    return None


def _find_total(text: str):
    patterns = [
        r"(?:total\s*due|amount\s*due|total\s*amount|grand\s*total)\s*[:\-]?\s*\$?\s*([\d,]+\.\d{2})",
        r"\btotal\b\s*[:\-]?\s*\$?\s*([\d,]+\.\d{2})",
    ]
    for pat in patterns:
        m = re.search(pat, text, re.I)
        if m:
            return float(m.group(1).replace(",", ""))
    return None


def _find_line_items(text: str):
    """
    Best-effort itemization: description + qty + unit price + line total,
    when the invoice presents a clean table. Unstructured/bundled invoices
    will simply return an empty list - that's expected and fine, since the
    decision engine only relies on the total amount, not line items.
    """
    items = []
    pat = re.compile(
        r"^(?P<desc>[A-Za-z][A-Za-z0-9 ,()&\-\/]+?)\s{2,}(?P<qty>\d+)\s+\$?(?P<unit>[\d,]+\.\d{2})\s+\$?(?P<total>[\d,]+\.\d{2})\s*$",
        re.M,
    )
    header_markers = ("description", "qty", "unit price", "line total")
    for m in pat.finditer(text):
        desc = m.group("desc").strip()
        if any(h in desc.lower() for h in header_markers):
            continue  # OCR/table header row mistakenly matched as a line item
        items.append({
            "description": desc,
            "qty": int(m.group("qty")),
            "unit_price": float(m.group("unit").replace(",", "")),
            "line_total": float(m.group("total").replace(",", "")),
        })
    return items


if __name__ == "__main__":
    import sys, json
    result = extract_invoice(sys.argv[1])
    result.pop("raw_text", None)
    print(json.dumps(result, indent=2))
