"""
decision_engine.py
-------------------
Stage 3 (final stage) of the pipeline. Takes the extraction result (stage 1)
and a matcher (stage 2, either LocalCSVMatcher or AppsScriptMatcher) and
produces one of four possible final judgements, each with a plain-English
reasoning trace so a human can see exactly why the system decided what it
decided.

    APPROVED             -> auto-approve for payment
    APPROVED_WITH_NOTE   -> approved, but flagged for FYI (e.g. partial/split PO)
    HOLD_FOR_REVIEW      -> ambiguous / missing data / needs a human (includes:
                            invalid amount, PO already closed, likely PO typo)
    REJECTED             -> duplicate, unapproved vendor, no valid PO relationship,
                            or a PO number that belongs to a different vendor

Public entry point:
    run_pipeline(pdf_path, matcher) -> dict   (stages + final decision, all visible)
"""
import uuid
from extraction import extract_invoice

try:
    from llm_helpers import llm_summarize
except ImportError:
    llm_summarize = None


def _noop(stage, payload):
    pass


def make_decision(extraction: dict, matcher, on_stage=None) -> dict:
    """
    on_stage(stage_key, payload) is an optional callback invoked at each
    pipeline checkpoint, in real time, so a UI can render a genuine live
    run view (not a simulated progress bar) - "validation", "match",
    "decision" are each fired the instant that step actually finishes.
    """
    on_stage = on_stage or _noop
    reasoning = []
    stages = {"extraction": extraction, "match": None}

    # --- Gate 1: can we even proceed? -------------------------------------
    can_proceed = extraction["can_proceed"]
    on_stage("validation", {"can_proceed": can_proceed, "flags": extraction["extraction_flags"]})

    if not can_proceed:
        reasoning.append(
            "Cannot proceed to PO matching - " + "; ".join(extraction["extraction_flags"])
        )
        decision = "HOLD_FOR_REVIEW"
        on_stage("decision", {"decision": decision, "reasoning": reasoning})
        return _log_and_return(matcher, extraction, decision, reasoning, stages, match=None)

    # non-blocking notes (arithmetic mismatch, low OCR confidence) still get surfaced
    for flag in extraction["extraction_flags"]:
        reasoning.append(f"Note: {flag}")

    # --- Gate 2: PO matching -----------------------------------------------
    match = matcher.process(
        vendor_name=extraction["vendor_name"],
        po_number=extraction["po_number"],
        invoice_number=extraction["invoice_number"],
        invoice_amount=extraction["total_amount"],
    )
    stages["match"] = match
    on_stage("match", match)

    if match["is_duplicate"]:
        decision = "REJECTED"
        reasoning.append(
            f"Duplicate invoice: '{extraction['invoice_number']}' from "
            f"'{extraction['vendor_name']}' has already been processed before."
        )

    elif match["match_status"] == "invalid_amount":
        decision = "HOLD_FOR_REVIEW"
        amt = extraction["total_amount"]
        amt_display = f"${amt:,.2f}" if amt is not None else "missing"
        reasoning.append(
            f"Invoice total ({amt_display}) is not a valid positive amount - it "
            "can't be matched against a PO balance without a human check."
        )

    elif match["match_status"] == "ambiguous":
        decision = "HOLD_FOR_REVIEW"
        reasoning.append(
            "No PO number was found on the invoice and more than one open PO "
            "matches this vendor - cannot safely auto-select one."
        )

    elif match["match_status"] == "no_po":
        if match["vendor_known_and_approved"]:
            decision = "HOLD_FOR_REVIEW"
            reasoning.append(
                f"Referenced PO '{extraction['po_number']}' was not found, although "
                f"'{extraction['vendor_name']}' is an approved vendor - likely a typo, "
                f"needs a human to locate the correct PO."
            )
        else:
            decision = "REJECTED"
            reasoning.append(
                f"'{extraction['vendor_name']}' is not on the approved vendor list and "
                f"no matching purchase order exists in the system."
            )

    elif match["match_status"] == "vendor_mismatch":
        decision = "REJECTED"
        reasoning.append(
            f"PO '{extraction['po_number']}' exists, but its vendor of record is "
            f"'{match['po_row']['Vendor_Name']}', not '{extraction['vendor_name']}' - "
            "this invoice does not belong to that purchase order."
        )

    elif match["match_status"] == "po_closed":
        decision = "HOLD_FOR_REVIEW"
        reasoning.append(
            f"PO {match['po_row']['PO_Number']} is already marked Closed (fully "
            "invoiced) - a new invoice against it needs a human to confirm before "
            "anything is paid."
        )

    elif match["match_status"] == "exceeds":
        decision = "HOLD_FOR_REVIEW"
        reasoning.append(
            f"Invoice amount ${extraction['total_amount']:,.2f} exceeds the remaining "
            f"balance of PO {match['po_row']['PO_Number']} "
            f"(${match['remaining_balance_before']:,.2f}) by more than the allowed "
            f"tolerance (±${match['tolerance_amount']:,.2f})."
        )

    elif match["match_status"] == "partial":
        decision = "APPROVED_WITH_NOTE"
        remaining_after = match["remaining_balance_before"] - extraction["total_amount"]
        reasoning.append(
            f"Invoice amount ${extraction['total_amount']:,.2f} is a partial draw "
            f"against PO {match['po_row']['PO_Number']} "
            f"(remaining balance was ${match['remaining_balance_before']:,.2f}). "
            f"Approved as an installment; ${remaining_after:,.2f} remains open on the PO."
        )

    else:  # "full"
        decision = "APPROVED"
        reasoning.append(
            f"Invoice amount ${extraction['total_amount']:,.2f} matches the remaining "
            f"balance of PO {match['po_row']['PO_Number']} "
            f"(${match['remaining_balance_before']:,.2f}) within tolerance "
            f"(±${match['tolerance_amount']:,.2f}). PO is now fully invoiced."
        )

    on_stage("decision", {"decision": decision, "reasoning": reasoning})

    # --- Commit ledger update ONLY on an approval ---------------------------
    if decision in ("APPROVED", "APPROVED_WITH_NOTE"):
        matcher.commit(
            match["po_row"]["PO_Number"],
            match["new_amount_invoiced_if_approved"],
            match["new_status_if_approved"],
        )

    return _log_and_return(matcher, extraction, decision, reasoning, stages, match=match)


def _log_and_return(matcher, extraction, decision, reasoning, stages, match):
    run_id = str(uuid.uuid4())[:8]
    matcher.log_run(run_id, extraction, decision, reasoning)

    # Cosmetic only: a one-sentence human-readable summary for a reviewer
    # skimming the dashboard. None (silently) if no Groq key is configured
    # or the call fails - never affects the decision itself.
    summary = llm_summarize(extraction, decision, reasoning) if llm_summarize else None

    return {
        "run_id": run_id,
        "decision": decision,
        "reasoning": reasoning,
        "summary": summary,
        "stages": stages,
    }


def run_pipeline(pdf_path: str, matcher, on_stage=None) -> dict:
    """Full end-to-end: PDF in -> decision out. This is what the UI calls."""
    on_stage = on_stage or _noop
    extraction = extract_invoice(pdf_path)
    on_stage("extraction", extraction)
    return make_decision(extraction, matcher, on_stage=on_stage)


if __name__ == "__main__":
    import sys
    import json
    import os
    from matcher import LocalCSVMatcher

    base = os.path.join(os.path.dirname(__file__), "..", "sample_data")
    matcher = LocalCSVMatcher(
        po_csv=os.path.join(base, "PO_Master.csv"),
        log_csv=os.path.join(base, "Invoice_Log.csv"),
    )
    result = run_pipeline(sys.argv[1], matcher)
    result["stages"]["extraction"].pop("raw_text", None)
    print(json.dumps(result, indent=2, default=str))
