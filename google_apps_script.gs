/**
 * google_apps_script.gs
 * ----------------------
 * Deploy this as a Web App (Execute as: Me, Access: Anyone with the link).
 * It turns a Google Sheet into the "system of record" for Purchase Orders
 * and processed invoices, and exposes 4 JSON actions over HTTP POST:
 *
 *    { action: "match",   vendor_name, po_number, invoice_number, invoice_amount }
 *    { action: "commit",  po_number, new_amount_invoiced, new_status }
 *    { action: "log",     run_id, extraction, decision, reasoning }
 *    { action: "history" }
 *
 * This is the exact same logic as code/matcher.py's LocalCSVMatcher -
 * kept deliberately identical so the Python side and the Sheet side never
 * disagree about what counts as a match.
 *
 * ---- ONE-TIME SETUP ----
 * 1. Create a new Google Sheet.
 * 2. Extensions -> Apps Script. Delete the placeholder code, paste this
 *    whole file in.
 * 3. In the function dropdown (top toolbar) select `setupSheet` and click
 *    Run once. This creates the "PO_Master" and "Invoice_Log" tabs with
 *    headers + the same 4 sample POs used in the Python samples, and
 *    deletes the default "Sheet1".
 * 4. Click Deploy -> New deployment -> type: Web app.
 *      Execute as: Me
 *      Who has access: Anyone with the link
 * 5. Copy the Web App URL - this goes into APPS_SCRIPT_URL in
 *    code/app_streamlit.py (or wherever AppsScriptMatcher is constructed).
 */

const TOLERANCE_PCT = 0.02;   // 2%
const TOLERANCE_MIN = 50.0;   // or $50, whichever is greater
const FUZZY_VENDOR_THRESHOLD = 85; // 0-100 similarity score

// ---------------------------------------------------------------------
// One-time setup: creates tabs + sample data
// ---------------------------------------------------------------------
function setupSheet() {
  const ss = SpreadsheetApp.getActiveSpreadsheet();

  let poSheet = ss.getSheetByName("PO_Master");
  if (!poSheet) poSheet = ss.insertSheet("PO_Master");
  poSheet.clear();
  poSheet.appendRow(["PO_Number", "Vendor_Name", "Approved_Vendor", "PO_Amount",
                      "Amount_Invoiced_To_Date", "Status", "Currency"]);
  poSheet.appendRow(["PO-1001", "Acme Industrial Supplies", "Y", 12500.00, 0.00, "Open", "USD"]);
  poSheet.appendRow(["PO-1002", "BlueSky Logistics", "Y", 20000.00, 0.00, "Open", "USD"]);
  poSheet.appendRow(["PO-1003", "Crane & Co Manufacturing", "Y", 8400.00, 0.00, "Open", "USD"]);
  poSheet.appendRow(["PO-1004", "Nova Office Interiors", "Y", 6300.00, 0.00, "Open", "USD"]);
  poSheet.setFrozenRows(1);

  let logSheet = ss.getSheetByName("Invoice_Log");
  if (!logSheet) logSheet = ss.insertSheet("Invoice_Log");
  logSheet.clear();
  logSheet.appendRow(["Run_ID", "Timestamp", "Source_File", "Vendor_Name", "Invoice_Number",
                       "Invoice_Date", "PO_Number", "Invoice_Amount", "Doc_Type",
                       "Extraction_Confidence", "Decision", "Reasoning"]);
  logSheet.setFrozenRows(1);

  const defaultSheet = ss.getSheetByName("Sheet1");
  if (defaultSheet) ss.deleteSheet(defaultSheet);

  SpreadsheetApp.flush();
  Logger.log("Setup complete: PO_Master and Invoice_Log tabs are ready.");
}

// ---------------------------------------------------------------------
// Web app entry point
// ---------------------------------------------------------------------
function doPost(e) {
  let payload;
  try {
    payload = JSON.parse(e.postData.contents);
  } catch (err) {
    return jsonResponse({ error: "Invalid JSON payload: " + err.message });
  }

  switch (payload.action) {
    case "match":
      return jsonResponse(handleMatch(payload));
    case "commit":
      return jsonResponse(handleCommit(payload));
    case "log":
      return jsonResponse(handleLog(payload));
    case "history":
      return jsonResponse(handleHistory());
    default:
      return jsonResponse({ error: "Unknown action: " + payload.action });
  }
}

function doGet(e) {
  return ContentService.createTextOutput(
    "Invoice automation Apps Script is live. POST JSON with an 'action' field."
  );
}

function jsonResponse(obj) {
  return ContentService.createTextOutput(JSON.stringify(obj))
    .setMimeType(ContentService.MimeType.JSON);
}

// ---------------------------------------------------------------------
// Sheet helpers
// ---------------------------------------------------------------------
function getRows(sheetName) {
  const sheet = SpreadsheetApp.getActiveSpreadsheet().getSheetByName(sheetName);
  const values = sheet.getDataRange().getValues();
  const headers = values[0];
  const rows = [];
  for (let i = 1; i < values.length; i++) {
    const row = {};
    headers.forEach((h, idx) => (row[h] = values[i][idx]));
    row.__rowIndex = i + 1; // 1-based sheet row number, for updates
    rows.push(row);
  }
  return rows;
}

// Simple normalized Levenshtein similarity, 0-100 (higher = more similar).
// Good enough for vendor-name fuzzy matching without external libraries.
function similarity(a, b) {
  a = (a || "").toLowerCase().trim();
  b = (b || "").toLowerCase().trim();
  if (a === b) return 100;
  if (!a.length || !b.length) return 0;

  const dp = [];
  for (let i = 0; i <= a.length; i++) dp.push([i]);
  for (let j = 0; j <= b.length; j++) dp[0][j] = j;
  for (let i = 1; i <= a.length; i++) {
    for (let j = 1; j <= b.length; j++) {
      const cost = a[i - 1] === b[j - 1] ? 0 : 1;
      dp[i][j] = Math.min(dp[i - 1][j] + 1, dp[i][j - 1] + 1, dp[i - 1][j - 1] + cost);
    }
  }
  const dist = dp[a.length][b.length];
  const maxLen = Math.max(a.length, b.length);
  return Math.round((1 - dist / maxLen) * 100);
}

function toleranceFor(poAmount) {
  return Math.max(TOLERANCE_MIN, TOLERANCE_PCT * poAmount);
}

// ---------------------------------------------------------------------
// Core matching logic (mirrors matcher.py LocalCSVMatcher.process)
//
// match_status values:
//   "invalid_amount"  - total is missing/zero/negative, can't be judged at all
//   "ambiguous"       - no PO number given, multiple open POs fit the vendor
//   "no_po"           - PO number given but doesn't exist / vendor has none
//   "vendor_mismatch" - PO number exists, but for a DIFFERENT vendor
//   "po_closed"       - PO exists, vendor matches, but PO is already Closed
//   "exceeds"         - amount exceeds remaining balance beyond tolerance
//   "partial"         - amount is a partial draw against an open PO
//   "full"            - amount matches remaining balance within tolerance
// ---------------------------------------------------------------------
function handleMatch(payload) {
  const { vendor_name, po_number, invoice_number, invoice_amount } = payload;
  const pos = getRows("PO_Master");
  const log = getRows("Invoice_Log");

  const isDuplicate = log.some(
    (r) =>
      String(r.Vendor_Name).trim().toLowerCase() === String(vendor_name || "").trim().toLowerCase() &&
      String(r.Invoice_Number).trim().toLowerCase() === String(invoice_number || "").trim().toLowerCase() &&
      invoice_number
  );

  const vendorKnownApproved = pos.some(
    (r) => similarity(vendor_name, r.Vendor_Name) >= FUZZY_VENDOR_THRESHOLD && String(r.Approved_Vendor).trim().toUpperCase() === "Y"
  );

  const result = {
    is_duplicate: isDuplicate,
    po_found: false,
    po_row: null,
    vendor_known_and_approved: vendorKnownApproved,
    candidates_ambiguous: false,
    vendor_matches_po: null,
    remaining_balance_before: null,
    tolerance_amount: null,
    match_status: null,
  };

  // --- Edge case: missing/zero/negative amount. Nothing downstream is
  // meaningful without a real total, so this is judged before we even
  // look at the PO system. ---------------------------------------------
  if (invoice_amount == null || invoice_amount <= 0) {
    result.match_status = "invalid_amount";
    return result;
  }

  let poRow = null;
  let candidates = [];

  if (po_number) {
    poRow = pos.find((r) => String(r.PO_Number).trim().toUpperCase() === String(po_number).trim().toUpperCase()) || null;
    candidates = poRow ? [poRow] : [];
  } else {
    candidates = pos.filter(
      (r) =>
        String(r.Status).trim().toLowerCase() === "open" &&
        similarity(vendor_name, r.Vendor_Name) >= FUZZY_VENDOR_THRESHOLD
    );
    poRow = candidates.length === 1 ? candidates[0] : null;
  }

  if (poRow === null && candidates.length > 1) {
    result.match_status = "ambiguous";
    result.candidates_ambiguous = true;
    return result;
  }
  if (poRow === null) {
    result.match_status = "no_po";
    return result;
  }

  result.po_found = true;
  result.po_row = poRow;

  // --- Edge case: PO number is real, but belongs to a DIFFERENT vendor.
  // When the PO was instead found via fuzzy vendor-name search (no PO
  // number on the invoice), the vendor was already the basis for the
  // match, so this check only applies to the explicit-PO-number path. --
  if (po_number) {
    const vendorMatches = similarity(vendor_name, poRow.Vendor_Name) >= FUZZY_VENDOR_THRESHOLD;
    result.vendor_matches_po = vendorMatches;
    if (!vendorMatches) {
      result.match_status = "vendor_mismatch";
      return result;
    }
  } else {
    result.vendor_matches_po = true;
  }

  // --- Edge case: PO already closed - nothing more should land on it,
  // regardless of how small the new invoice is. ------------------------
  if (String(poRow.Status).trim().toLowerCase() === "closed") {
    result.match_status = "po_closed";
    return result;
  }

  const poAmount = parseFloat(poRow.PO_Amount);
  const invoicedToDate = parseFloat(poRow.Amount_Invoiced_To_Date);
  const remaining = round2(poAmount - invoicedToDate);
  const tolerance = round2(toleranceFor(poAmount));
  result.remaining_balance_before = remaining;
  result.tolerance_amount = tolerance;

  const diff = remaining - invoice_amount;
  if (Math.abs(diff) <= tolerance) {
    result.match_status = "full";
  } else if (diff > tolerance) {
    result.match_status = "partial";
  } else {
    result.match_status = "exceeds";
  }

  result.new_amount_invoiced_if_approved = round2(invoicedToDate + invoice_amount);
  result.new_status_if_approved = result.match_status === "full" ? "Closed" : "Open";
  return result;
}

function round2(n) {
  return Math.round(n * 100) / 100;
}

// ---------------------------------------------------------------------
// Commit: update the PO row's running ledger. Only ever called by the
// Python side AFTER it has decided on an APPROVED / APPROVED_WITH_NOTE
// verdict, so a HOLD/REJECT never touches the sheet.
// ---------------------------------------------------------------------
function handleCommit(payload) {
  const { po_number, new_amount_invoiced, new_status } = payload;
  const sheet = SpreadsheetApp.getActiveSpreadsheet().getSheetByName("PO_Master");
  const values = sheet.getDataRange().getValues();
  const headers = values[0];
  const poCol = headers.indexOf("PO_Number");
  const amtCol = headers.indexOf("Amount_Invoiced_To_Date");
  const statusCol = headers.indexOf("Status");

  for (let i = 1; i < values.length; i++) {
    if (String(values[i][poCol]).trim().toUpperCase() === String(po_number).trim().toUpperCase()) {
      sheet.getRange(i + 1, amtCol + 1).setValue(new_amount_invoiced);
      sheet.getRange(i + 1, statusCol + 1).setValue(new_status);
      return { updated: true, po_number: po_number };
    }
  }
  return { updated: false, error: "PO not found: " + po_number };
}

// ---------------------------------------------------------------------
// Log: append one row to Invoice_Log for every run (approved or not) -
// this is what powers duplicate detection and the dashboard history.
// ---------------------------------------------------------------------
function handleLog(payload) {
  const { run_id, extraction, decision, reasoning } = payload;
  const sheet = SpreadsheetApp.getActiveSpreadsheet().getSheetByName("Invoice_Log");
  sheet.appendRow([
    run_id,
    new Date().toISOString(),
    extraction.source_file || "",
    extraction.vendor_name || "",
    extraction.invoice_number || "",
    extraction.invoice_date || "",
    extraction.po_number || "",
    extraction.total_amount || "",
    extraction.doc_type || "",
    extraction.extraction_confidence || "",
    decision,
    (reasoning || []).join(" | "),
  ]);
  return { logged: true, run_id: run_id };
}

// ---------------------------------------------------------------------
// History: full Invoice_Log contents, for the dashboard tab in the UI.
// ---------------------------------------------------------------------
function handleHistory() {
  return { rows: getRows("Invoice_Log") };
}
