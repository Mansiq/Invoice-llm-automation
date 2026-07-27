# Docket - Invoice Processing Agent (PDF to Decision)

**Problem Statement 1: Invoices Processing Agent** - a pipeline that takes a vendor invoice PDF (clean, messy, or scanned) and turns it into a clear, explainable decision by matching it against a live purchase order system.

**🔗 [Live demo - try it now, no setup needed](https://mansi-invoice-llm-agent.onrender.com/)**
**🎥 [5-minute walkthrough video](https://drive.google.com/file/d/1TEf8DVaEik5IiIkyXoTDUYGKwaUKOvP9/view?usp=sharing)**

Built by **Mansi Shah** - NIT Surat · [LinkedIn](https://www.linkedin.com/in/mansi-shah-svnit/) · [GitHub](https://github.com/Mansiq) · mansishah9865@gmail.com

---

## Table of Contents

- [What this is](#what-this-is)
- [Screenshots](#screenshots)
- [Architecture](#architecture)
- [Features](#features)
- [Decision categories](#decision-categories)
- [Edge cases handled](#edge-cases-handled)
- [LLM integration (Groq)](#llm-integration-groq)
- [Tech stack](#tech-stack)
- [Project structure](#project-structure)
- [Getting started](#getting-started)
- [Google Sheets + Apps Script setup](#google-sheets--apps-script-setup)
- [Environment variables](#environment-variables)
- [API reference](#api-reference)
- [How this was tested](#how-this-was-tested)
- [Known limitations](#known-limitations)
- [Possible extensions](#possible-extensions)
- [Author](#author)

---

## What this is

Companies receive vendor invoices as PDFs - some are clean and machine-readable, some are messy prose-style statements, some are scanned images with no text layer at all. Someone on the AP team has to open each one, find the matching purchase order, check the numbers line up, and decide what to do with it. It's repetitive and it's exactly the kind of work where a tired person on a Friday afternoon makes an expensive mistake.

**Docket automates that decision, end to end, with its reasoning fully visible:**

1. **Read** the invoice - regardless of whether it's digital, messy, or scanned.
2. **Validate** - check whether it's even possible to proceed, before touching anything else.
3. **Match** it against a live Google Sheet acting as the purchase order system.
4. **Decide** - one of four verdicts, with a plain-English reasoning trail, not a black-box score.

On top of that pipeline sits a **natural-language Q&A agent** that can answer questions about the live invoice/PO data directly.

This isn't a mockup - the matching logic really does read from and write to a live Google Sheet through a deployed Apps Script Web App, and the whole thing is hosted and testable at the link above.

---

## Screenshots

**Live run view** - each pipeline stage renders as it actually completes, not a simulated progress bar:

![Ask Agent](https://drive.google.com/uc?export=view&id=1EYtbkv48ppve3lUsXoMrLI50x47rgC0Z)

**The verdict** - a decision, stamped, with the reasoning spelled out:

![Dashboard](https://drive.google.com/uc?export=view&id=1B4XkEIrMMltriBvMC3nwmcrB0YdCF5sR)

**Dashboard** - every run logged, with summary metrics:

![Verdict](https://drive.google.com/uc?export=view&id=1MZQbKa7C-Bo9PGTurpxDWfxv7dTlruTH)

**Ask** - a natural-language agent reasoning over the live PO/invoice data:

![Run View](https://drive.google.com/uc?export=view&id=1DF3u5z6YCA7VCQ7O7Pilu6BKD9ECxlqu)

---

## Architecture

```
                    ┌──────────────────────┐
   Invoice PDF  ──▶  │   1. EXTRACTION      │   pdfplumber (digital) or
                    │   extraction.py       │   pytesseract OCR (scanned),
                    │                       │   LLM-first via Groq, regex
                    └──────────┬────────────┘   fallback if that fails
                               ▼
                    ┌──────────────────────┐
                    │   2. VALIDATION       │   4 critical fields required:
                    │   (part of the        │   vendor, invoice #, date, total.
                    │    decision engine)    │   Missing any → stop here.
                    └──────────┬────────────┘
                               ▼
                    ┌──────────────────────┐
                    │   3. PO MATCHING      │   matcher.py (local CSV) or
                    │                       │   Google Apps Script (live Sheet) -
                    │                       │   same rules, either backend
                    └──────────┬────────────┘
                               ▼
                    ┌──────────────────────┐
                    │   4. DECISION ENGINE  │   APPROVED / APPROVED_WITH_NOTE /
                    │   decision_engine.py  │   HOLD_FOR_REVIEW / REJECTED
                    └──────────┬────────────┘   + reasoning trail
                               ▼
                     Verdict + ledger write-back

              ┌─────────────────────────────────────┐
              │  Natural-language Q&A agent          │
              │  (llm_helpers.py, Groq)               │
              │  reasons over the live PO_Master +    │
              │  Invoice_Log data on request           │
              └─────────────────────────────────────┘
```

Two interchangeable backends for the PO system, sharing one interface:
- **Local CSV** (`LocalCSVMatcher`) - for offline dev/testing and as a demo fallback.
- **Google Sheets** (`AppsScriptMatcher`) - the production path, via a deployed Apps Script Web App.

Both implement identical matching rules - verified to produce byte-identical decisions and ledger math against the same test scenarios (see [How this was tested](#how-this-was-tested)).

---

## Features

- **Reads all three real-world invoice types** - clean digital PDFs (native text layer via `pdfplumber`), messy/unstructured ones (prose paragraphs, PO number mentioned mid-sentence, tax folded into a lump sum), and scanned images (OCR via `pytesseract`, with a computed confidence score).
- **Real automation, not a mock** - PO matching runs against a live Google Sheet through a deployed Apps Script API. The ledger genuinely updates after every approval.
- **Explainable decisions** - every invoice gets one of four verdicts with a plain-English reasoning trail explaining exactly why, not just a score.
- **Tolerance-aware matching** - checks the invoice against the PO's *remaining* balance (not the original amount), which is what makes split/partial invoicing across multiple invoices work correctly without extra bookkeeping.
- **Duplicate detection** - keyed on vendor + invoice number, checked before anything else, regardless of how clean the rest of the extraction is.
- **LLM-assisted extraction with a deterministic fallback** - tries an LLM (Groq) first; if it fails, times out, or returns something incomplete, falls back to regex automatically. The pipeline works with zero configuration and zero API key - the LLM only ever makes it better, never worse.
- **A natural-language Q&A agent** - ask real questions like *"which vendor has the largest open PO balance?"* and get an answer reasoned from the actual current data, not a canned response.
- **A live run view** - each pipeline stage renders on screen the instant it actually completes (driven by real callbacks from the pipeline), including genuinely *skipping* the PO-matching stage on screen when validation fails - not a fixed animation.
- **Stress-tested, not just demoed** - see [Edge cases handled](#edge-cases-handled) below for three real bugs found and fixed by deliberately trying to break the system.

---

## Decision categories

| Decision | Fires when | Ledger effect |
|---|---|---|
| `APPROVED` | Amount matches remaining PO balance within tolerance | PO marked Closed |
| `APPROVED_WITH_NOTE` | Partial draw against an open PO (installment billing) | PO stays Open, running total updated |
| `HOLD_FOR_REVIEW` | Missing data, ambiguous match, likely PO typo, exceeds tolerance, invalid amount, or PO already closed | No change - needs a human |
| `REJECTED` | Duplicate invoice, no vendor relationship at all, or vendor/PO identity mismatch | No change |

Tolerance formula: `max($50, 2% of the PO amount)`, checked against the PO's **remaining** balance.

---

## Edge cases handled

| # | Edge case | Decision | Notes |
|---|---|---|---|
| 1 | Missing critical fields (invoice #, date) | `HOLD_FOR_REVIEW` | Stops *before* PO matching even runs - the pipeline never guesses. |
| 2 | Purchase order split across multiple invoices | `APPROVED_WITH_NOTE` → `APPROVED` | Matches against remaining balance, not original PO amount. |
| 3 | Duplicate invoice submission | `REJECTED` | Checked first, before every other rule. |
| 4 | Vendor with no PO relationship at all | `REJECTED` | Distinguished from #5 below by severity. |
| 5 | Known vendor references a non-existent PO (likely a typo) | `HOLD_FOR_REVIEW` | Same symptom as #4, different - less severe - root cause. |
| 6 | No PO number given, multiple open POs fit the vendor | `HOLD_FOR_REVIEW` | Refuses to guess between ambiguous candidates. |
| 7 | Amount exceeds PO balance beyond tolerance | `HOLD_FOR_REVIEW` | Could be a legitimate change order - held, not auto-rejected. |
| 8 | **Invalid amount** (zero, negative, or missing) | `HOLD_FOR_REVIEW` | *Found by stress-testing*: a $0.00 invoice was originally getting auto-approved as a "partial draw of $0." Fixed. |
| 9 | **Vendor/PO identity mismatch** (fraud-style) | `REJECTED` | *Found by stress-testing*: a fake vendor quoting a real PO number belonging to someone else was originally slipping through as approved. Fixed. |
| 10 | **Invoice against an already-Closed PO** | `HOLD_FOR_REVIEW` | *Found by stress-testing*: a small new invoice against a fully-closed PO was originally auto-approved because the tiny leftover balance looked like a valid match. Fixed. |

Edge cases 8–10 weren't part of the original design - they were found by deliberately trying to defraud/break the system during testing, then fixed and re-verified against the full regression suite to confirm nothing else broke.

---

## LLM integration (Groq)

Two LLM-backed features, both **fully optional** and both degrading gracefully:

1. **Extraction** (`llama-3.3-70b-versatile`) - tries to extract the 7 invoice fields as JSON. "Proper extraction" requires all 4 critical fields to come back non-empty; anything less and the result is discarded entirely in favor of the deterministic regex pipeline - no partial merging, no inconsistent half-LLM-half-regex state.
2. **Q&A agent** (`llama-3.3-70b-versatile`) - reasons over the live `PO_Master` and `Invoice_Log` data to answer natural-language questions. Deliberately stuffs the whole (small, demo-scale) dataset into the prompt rather than doing retrieval - the right tradeoff for dozens of rows, not something that would hold up at real production scale with a much larger log.
3. A smaller model (`llama-3.1-8b-instant`) generates an optional one-sentence summary per decision, purely cosmetic.

**Without a `GROQ_API_KEY` configured, the entire pipeline still works exactly the same** - every decision, every edge case - just via regex instead of the LLM path, and the Q&A tab shows a clear "needs a Groq key" message instead of an answer. This was verified with a full regression test: identical decisions with and without the key configured.

---

## Tech stack

| Layer | Choice |
|---|---|
| Backend | Python, Flask |
| PDF text extraction | `pdfplumber` |
| OCR (scanned PDFs) | `pytesseract` + `pdf2image` |
| Fuzzy vendor matching | `rapidfuzz` |
| LLM | Groq (`llama-3.3-70b-versatile`, `llama-3.1-8b-instant`) |
| PO system (production) | Google Sheets, via a deployed Apps Script Web App |
| PO system (local/dev) | Plain CSV |
| Frontend | Hand-written HTML / CSS / JavaScript (no framework) |
| Hosting | Render |

---

## Project structure

```
invoice_automation/
├── code/
│   ├── extraction.py          # Stage 1 - PDF type detection, OCR, regex + LLM extraction
│   ├── matcher.py              # Stage 3 - PO matching (LocalCSVMatcher + AppsScriptMatcher)
│   ├── decision_engine.py      # Stage 2 & 4 - validation gate + final verdict/reasoning
│   ├── llm_helpers.py          # Groq wrappers: extraction, summarization, Q&A agent
│   ├── google_apps_script.gs   # Deployed as a Web App - mirrors matcher.py exactly
│   ├── app_streamlit.py        # Alternate/earlier UI (Streamlit)
│   ├── generate_samples.py     # Generates the sample invoice PDFs
│   └── requirements.txt
├── webapp/
│   ├── server.py                # Flask app - wraps the pipeline in a JSON API
│   └── static/
│       ├── index.html
│       ├── styles.css
│       └── app.js
└── sample_data/
    ├── PO_Master.csv            # Seed purchase order data
    ├── Invoice_Log.csv          # Starts empty - fills up as invoices are processed
    └── invoice_0X_*.pdf         # 7 sample invoices covering the happy path + edge cases
```

---

## Getting started

```bash
git clone https://github.com/Mansiq/mansi-invoice-llm-agent.git
cd mansi-invoice-llm-agent

# System packages (Ubuntu/Debian - adjust for your OS)
sudo apt-get update
sudo apt-get install -y poppler-utils tesseract-ocr

# Python dependencies
pip install -r code/requirements.txt

# Optional: LLM extraction + Q&A agent (without this, pipeline runs on regex only)
export GROQ_API_KEY=your-key-here

# Run
cd webapp
python3 server.py
# open http://localhost:5000
```

To regenerate the sample invoice PDFs from scratch:
```bash
cd code
python3 generate_samples.py
```

---

## Google Sheets + Apps Script setup

1. Create a new Google Sheet.
2. **Extensions → Apps Script**, delete the placeholder code, paste in the full contents of `code/google_apps_script.gs`.
3. Run the `setupSheet` function once (top toolbar → function dropdown → `setupSheet` → Run). This creates the `PO_Master` and `Invoice_Log` tabs with the same 4 seed POs used in the local CSV, and removes the default `Sheet1`.
4. **Deploy → New deployment** → type **Web app** → Execute as **Me** → Who has access **Anyone with the link** → Deploy.
5. Copy the Web App URL and paste it into the app's sidebar (**Google Sheets** mode), or set it directly when constructing `AppsScriptMatcher(url)`.

Quick sanity check before wiring it into the app:
```bash
curl -X POST "<YOUR_WEB_APP_URL>" \
  -H "Content-Type: application/json" \
  -d '{"action":"match","vendor_name":"Acme Industrial Supplies","po_number":"PO-1001","invoice_number":"INV-9999","invoice_amount":12420.00}'
```
A JSON response with `"match_status":"full"` confirms it's wired up correctly.

---

## Environment variables

| Variable | Required? | Purpose |
|---|---|---|
| `GROQ_API_KEY` | No | Enables LLM-assisted extraction, the one-line summary, and the Q&A agent. Without it, the pipeline runs on regex only - fully functional, just not LLM-assisted. |

---

## API reference

All endpoints are served by `webapp/server.py`.

| Method | Endpoint | Purpose |
|---|---|---|
| `GET` | `/` | Serves the UI |
| `GET` | `/api/samples` | Lists bundled sample invoice PDFs |
| `GET` / `POST` | `/api/config` | Reads/sets the active PO data source (`local` or `appsscript`) |
| `POST` | `/api/process` | Runs the full pipeline on an uploaded file or a named sample; returns extraction, match, and decision data |
| `GET` | `/api/history` | Returns all logged runs (Invoice_Log), for the dashboard |
| `POST` | `/api/reset` | Resets the local CSV data to its seed state |
| `POST` | `/api/ask` | Natural-language question → LLM-reasoned answer over the live data |

Example `/api/process` response shape:
```json
{
  "run_id": "e3b925bf",
  "decision": "APPROVED",
  "reasoning": ["Invoice amount $12,420.00 matches the remaining balance of PO PO-1001 ($12,500.00) within tolerance (±$250.00). PO is now fully invoiced."],
  "summary": null,
  "stages": {
    "extraction": { "vendor_name": "Acme Industrial Supplies", "...": "..." },
    "validation": { "can_proceed": true, "flags": [] },
    "match": { "match_status": "full", "...": "..." }
  }
}
```

---

## How this was tested

- Every one of the 7 bundled sample invoices was run through the actual pipeline (not just written to look plausible) before being included, with results verified end-to-end.
- The **three edge cases in the table above marked "found by stress-testing"** came from deliberately trying to break the system - a $0 invoice, a fake vendor quoting someone else's real PO number, and a new invoice against an already-closed PO. All three were bugs before they were fixed.
- After each fix, the **full original regression suite was re-run** to confirm identical decisions on every previously-working case - nothing regressed.
- The Google Apps Script logic was verified by mocking Google's `SpreadsheetApp` / `ContentService` APIs in Node.js and actually executing the real `.gs` file's functions against fake sheet data, confirming it produces byte-identical decisions and ledger math to the Python `matcher.py` implementation - not just "looks similar by eye."
- The LLM fallback paths were verified with a mocked Groq client covering: clean success, invalid JSON, a response missing a critical field, a simulated network failure, and numeric fields returned as strings.
- UI interactions (upload, run, clear chat, tab switching, mobile layout) were tested with a headless-browser (Playwright) harness, checking for console errors, layout overflow, and WCAG contrast ratios on text - two real contrast issues were found and fixed this way.

---

## Known limitations

- **Regex/LLM extraction is pattern- and prompt-based**, not a specialized document-AI model - transparent and auditable, but a genuinely novel invoice layout could defeat it.
- **Fuzzy vendor matching** (85/100 threshold) is intentionally conservative - it will refuse to guess between two similarly-named vendors rather than risk a wrong auto-match.
- **The Q&A agent stuffs the whole dataset into the prompt** rather than doing retrieval - fine for dozens of rows, not the right approach once a real invoice log grows large.
- **Line-item extraction is best-effort only** and isn't used in any decision, by design - a messy or OCR'd table should never silently corrupt a total-amount-based decision.
- **Tolerance is a single global rule** (2% or $50) - a production version would likely make this configurable per vendor or PO category.

---

## Possible extensions

- Email/inbox ingestion (Gmail API watcher) instead of manual upload.
- Retrieval-based Q&A once the invoice log grows beyond prompt-context scale.
- Per-vendor or per-category tolerance configuration.
- A specialized document-AI extraction fallback for genuinely novel layouts.

---

## Author

**Mansi Shah** - NIT Surat

- LinkedIn: [linkedin.com/in/mansi-shah-svnit](https://www.linkedin.com/in/mansi-shah-svnit/)
- GitHub: [github.com/Mansiq](https://github.com/Mansiq)
- Email: mansishah9865@gmail.com
