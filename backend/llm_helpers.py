"""
llm_helpers.py
---------------
Optional LLM-assisted extraction and summarization, via Groq's hosted models.

Two entry points, used by extraction.py and decision_engine.py respectively:

    llm_extract_fields(raw_text) -> dict | None
    llm_summarize(extraction, decision, reasoning) -> str | None

Both degrade to None if:
  - the `groq` package isn't installed, or
  - GROQ_API_KEY isn't set in the environment, or
  - the API call errors out or times out, or
  - (extraction only) the model's JSON is missing a critical field.

This module never raises - the caller always treats None as "fall back to
the existing regex pipeline" (extraction) or "skip the summary, it's
cosmetic only" (summarization). That fallback is the whole point: the
pipeline must keep working exactly as before for anyone who hasn't set up
a Groq key at all.
"""
import os
import json

try:
    from groq import Groq
    _GROQ_SDK_AVAILABLE = True
except ImportError:
    _GROQ_SDK_AVAILABLE = False

# Extraction gets the larger model (accuracy matters more than speed here);
# summarization gets the small/fast one (it's a cosmetic one-liner).
EXTRACTION_MODEL = "llama-3.3-70b-versatile"
SUMMARY_MODEL = "llama-3.1-8b-instant"
REQUEST_TIMEOUT = 20.0  # seconds

CRITICAL_FIELDS = ["vendor_name", "invoice_number", "invoice_date", "total_amount"]

_client = None
_client_init_attempted = False


def _get_client():
    """Lazily builds one Groq client. Returns None (not an exception) if
    the SDK isn't installed or no API key is configured."""
    global _client, _client_init_attempted
    if _client_init_attempted:
        return _client
    _client_init_attempted = True

    if not _GROQ_SDK_AVAILABLE:
        return None
    api_key = os.environ.get("GROQ_API_KEY")
    if not api_key:
        return None
    try:
        _client = Groq(api_key=api_key, timeout=REQUEST_TIMEOUT)
    except Exception:
        _client = None
    return _client


_EXTRACTION_SCHEMA_HINT = """
Return ONLY a JSON object with exactly these keys - no prose, no markdown fences:
{
  "vendor_name": string or null,
  "invoice_number": string or null,
  "invoice_date": string or null,
  "po_number": string or null,
  "subtotal": number or null,
  "tax": number or null,
  "total_amount": number or null
}
Rules:
- Copy dates and text exactly as they appear in the source text.
- Numeric fields must be plain numbers with no currency symbols or commas
  (e.g. 12420.00, not "$12,420.00").
- If a field genuinely isn't present anywhere in the text, use null.
  Never guess or fabricate a value that isn't actually in the text.
"""


def llm_extract_fields(raw_text: str):
    """
    Attempts LLM-based field extraction from invoice text.
    Returns a dict with the 7 field keys on success, or None on any
    failure - including a response that's missing a critical field, which
    counts as "the model didn't give a proper extraction" just as much as
    an API error does.
    """
    client = _get_client()
    if client is None or not raw_text or not raw_text.strip():
        return None

    try:
        resp = client.chat.completions.create(
            model=EXTRACTION_MODEL,
            temperature=0,
            response_format={"type": "json_object"},
            messages=[
                {
                    "role": "system",
                    "content": (
                        "You extract structured fields from vendor invoice text. "
                        "Respond with valid JSON only." + _EXTRACTION_SCHEMA_HINT
                    ),
                },
                {"role": "user", "content": raw_text[:6000]},
            ],
        )
        data = json.loads(resp.choices[0].message.content)
    except Exception:
        return None

    if not isinstance(data, dict):
        return None

    # "Proper extraction" means every critical field actually came back
    # non-empty. Anything less and we don't trust ANY of this response -
    # the caller falls back to the deterministic regex pipeline entirely.
    for field in CRITICAL_FIELDS:
        if not data.get(field):
            return None

    for num_field in ("subtotal", "tax", "total_amount"):
        val = data.get(num_field)
        if val is not None and not isinstance(val, (int, float)):
            try:
                data[num_field] = float(str(val).replace(",", "").replace("$", ""))
            except (ValueError, TypeError):
                data[num_field] = None

    return {
        "vendor_name": data.get("vendor_name"),
        "invoice_number": data.get("invoice_number"),
        "invoice_date": data.get("invoice_date"),
        "po_number": data.get("po_number"),
        "subtotal": data.get("subtotal"),
        "tax": data.get("tax"),
        "total_amount": data.get("total_amount"),
    }


def llm_summarize(extraction: dict, decision: str, reasoning: list):
    """
    Best-effort one-sentence, plain-English summary of a run's outcome, for
    a reviewer skimming the dashboard. Returns None on any failure - this
    is purely cosmetic and never affects the actual decision or ledger.
    """
    client = _get_client()
    if client is None:
        return None

    prompt = (
        f"Vendor: {extraction.get('vendor_name')}\n"
        f"Invoice #: {extraction.get('invoice_number')}\n"
        f"Total: {extraction.get('total_amount')}\n"
        f"Decision: {decision}\n"
        f"Reasoning: {' '.join(reasoning)}\n\n"
        "Write ONE plain-English sentence summarizing this outcome for an "
        "accounts payable reviewer skimming a dashboard. No preamble, just "
        "the sentence itself."
    )
    try:
        resp = client.chat.completions.create(
            model=SUMMARY_MODEL,
            temperature=0.3,
            messages=[{"role": "user", "content": prompt}],
        )
        summary = (resp.choices[0].message.content or "").strip()
        return summary or None
    except Exception:
        return None


# ---------------------------------------------------------------------------
# Natural-language Q&A over the invoice log + PO data.
#
# This deliberately just stuffs the whole (small, demo-scale) dataset into
# the prompt rather than doing retrieval or text-to-SQL - appropriate for
# dozens/hundreds of rows, not the right approach at real production scale
# (a real system would need retrieval or a generated-query approach once
# the log is large enough that it doesn't fit in context).
# ---------------------------------------------------------------------------
MAX_ROWS_IN_CONTEXT = 300


def _rows_to_table(rows):
    if not rows:
        return "(none)"
    rows = rows[:MAX_ROWS_IN_CONTEXT]
    headers = [k for k in rows[0].keys() if not str(k).startswith("__")]
    lines = [" | ".join(headers)]
    for r in rows:
        lines.append(" | ".join(str(r.get(h, "")) for h in headers))
    return "\n".join(lines)


def llm_answer_question(question: str, invoice_log_rows, po_rows):
    """
    Answers a natural-language question about the invoice/PO data using
    the actual current data as context. Returns a string answer, or None
    if Groq isn't configured or the call fails - there's no regex
    equivalent for open-ended Q&A, so the caller shows a clear
    "needs a Groq key" message rather than silently guessing.
    """
    client = _get_client()
    if client is None or not question or not question.strip():
        return None

    context = (
        "PURCHASE ORDERS (PO_Master):\n" + _rows_to_table(po_rows) +
        "\n\nPROCESSED INVOICES (Invoice_Log):\n" + _rows_to_table(invoice_log_rows)
    )

    try:
        resp = client.chat.completions.create(
            model=EXTRACTION_MODEL,
            temperature=0.1,
            messages=[
                {
                    "role": "system",
                    "content": (
                        "You answer questions about an accounts-payable system's data, "
                        "using ONLY the data given below. Never invent a vendor, amount, "
                        "PO, or invoice that isn't actually in the data. If the data doesn't "
                        "contain what's needed to answer, say so plainly instead of guessing. "
                        "Be concise - a sentence or a short list, not a report."
                    ),
                },
                {"role": "user", "content": f"DATA:\n{context}\n\nQUESTION: {question}"},
            ],
        )
        answer = (resp.choices[0].message.content or "").strip()
        return answer or None
    except Exception:
        return None
