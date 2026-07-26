"""
app_streamlit.py
-----------------
The UI. Two tabs:
  - Run:        upload/pick an invoice PDF, watch each real pipeline stage
                render live (driven by decision_engine's on_stage callback,
                not a fake progress bar), see the final reasoned decision.
  - Dashboard:  history of every run so far, pulled from the same data
                source (local CSV or the live Google Sheet), with filters
                and summary metrics.

Run with:  streamlit run app_streamlit.py
"""
import os
import sys
import time
import tempfile

import pandas as pd
import streamlit as st

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from extraction import extract_invoice  # noqa: E402
from decision_engine import run_pipeline  # noqa: E402
from matcher import LocalCSVMatcher, AppsScriptMatcher  # noqa: E402

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
SAMPLE_DIR = os.path.join(BASE_DIR, "..", "sample_data")
PO_CSV = os.path.join(SAMPLE_DIR, "PO_Master.csv")
LOG_CSV = os.path.join(SAMPLE_DIR, "Invoice_Log.csv")

DECISION_ICON = {
    "APPROVED": "🟢",
    "APPROVED_WITH_NOTE": "🟡",
    "HOLD_FOR_REVIEW": "🟠",
    "REJECTED": "🔴",
}

SEED_PO_CSV = """PO_Number,Vendor_Name,Approved_Vendor,PO_Amount,Amount_Invoiced_To_Date,Status,Currency
PO-1001,Acme Industrial Supplies,Y,12500.00,0.00,Open,USD
PO-1002,BlueSky Logistics,Y,20000.00,0.00,Open,USD
PO-1003,Crane & Co Manufacturing,Y,8400.00,0.00,Open,USD
PO-1004,Nova Office Interiors,Y,6300.00,0.00,Open,USD
"""
SEED_LOG_CSV = (
    "Run_ID,Timestamp,Source_File,Vendor_Name,Invoice_Number,Invoice_Date,"
    "PO_Number,Invoice_Amount,Doc_Type,Extraction_Confidence,Decision,Reasoning\n"
)


def reset_local_data():
    with open(PO_CSV, "w") as f:
        f.write(SEED_PO_CSV)
    with open(LOG_CSV, "w") as f:
        f.write(SEED_LOG_CSV)


st.set_page_config(page_title="Invoice -> Decision", page_icon="🧾", layout="wide")

# --------------------------------------------------------------------------
# Sidebar - data source configuration
# --------------------------------------------------------------------------
st.sidebar.title("⚙️ Configuration")
source = st.sidebar.radio(
    "Procurement system connection",
    ["Local CSV (offline / dev mode)", "Google Sheets (Apps Script)"],
    index=0,
)

matcher = None
if source.startswith("Google"):
    url = st.sidebar.text_input(
        "Apps Script Web App URL",
        placeholder="https://script.google.com/macros/s/AKfycb.../exec",
    )
    if url:
        matcher = AppsScriptMatcher(url)
    else:
        st.sidebar.warning("Paste your deployed Apps Script Web App URL above to go live.")
else:
    matcher = LocalCSVMatcher(PO_CSV, LOG_CSV)
    st.sidebar.caption(f"Reading/writing:\n`sample_data/PO_Master.csv`\n`sample_data/Invoice_Log.csv`")
    if st.sidebar.button("🔄 Reset local demo data"):
        reset_local_data()
        st.sidebar.success("Reset to the original 4 open POs / empty log.")

st.sidebar.divider()
st.sidebar.caption(
    "**Rules in effect**\n\n"
    "- Tolerance: max($50, 2% of PO amount)\n"
    "- Fuzzy vendor match threshold: 85/100\n"
    "- Critical fields: vendor, invoice #, date, total"
)

# --------------------------------------------------------------------------
# Tabs
# --------------------------------------------------------------------------
tab_run, tab_dash = st.tabs(["▶️  Run", "📊  Dashboard"])

# ================================= RUN ====================================
with tab_run:
    st.title("🧾 Invoice Processing — PDF to Decision")
    st.caption(
        "Upload a vendor invoice (well-structured, messy/unstructured, or scanned) "
        "and watch it move through extraction, validation, PO matching, and a final "
        "explainable decision."
    )

    col1, col2 = st.columns([2, 1])
    with col1:
        uploaded = st.file_uploader("Upload an invoice PDF", type=["pdf"])
    with col2:
        sample_files = sorted(f for f in os.listdir(SAMPLE_DIR) if f.endswith(".pdf"))
        sample_choice = st.selectbox("...or run a bundled sample", ["-- none --"] + sample_files)

    pdf_path = None
    if uploaded is not None:
        tmp_path = os.path.join(tempfile.gettempdir(), uploaded.name)
        with open(tmp_path, "wb") as f:
            f.write(uploaded.getbuffer())
        pdf_path = tmp_path
    elif sample_choice != "-- none --":
        pdf_path = os.path.join(SAMPLE_DIR, sample_choice)

    run_clicked = st.button(
        "▶  Process Invoice", type="primary", disabled=(pdf_path is None or matcher is None)
    )

    if run_clicked and pdf_path:
        st.divider()
        st.subheader("Live run")
        PACE = 0.25  # small pause so each stage is visibly distinct on screen

        # ---- the callback IS the live view: each branch fires the instant
        # that real pipeline stage finishes inside decision_engine.run_pipeline ----
        def on_stage(stage, payload):
            if stage == "extraction":
                with st.status("Stage 1/4 — Reading PDF & extracting fields...", expanded=True) as s:
                    time.sleep(PACE)
                    kind = "OCR (scanned/image PDF)" if payload["doc_type"] == "scanned" else "native text layer (digital PDF)"
                    st.write(f"**Detected type:** {kind}")
                    c1, c2, c3 = st.columns(3)
                    c1.metric("Vendor", payload["vendor_name"] or "— not found —")
                    c2.metric("Invoice #", payload["invoice_number"] or "— not found —")
                    total = payload["total_amount"]
                    c3.metric("Total", f"${total:,.2f}" if total else "— not found —")
                    with st.expander("Full extracted fields (JSON)"):
                        st.json({k: v for k, v in payload.items() if k != "raw_text"})
                    s.update(label="Stage 1/4 — Fields extracted ✅", state="complete")

            elif stage == "validation":
                with st.status("Stage 2/4 — Validating critical fields...", expanded=True) as s:
                    time.sleep(PACE)
                    if payload["can_proceed"]:
                        st.success("All critical fields present — proceeding to PO matching.")
                        s.update(label="Stage 2/4 — Validation passed ✅", state="complete")
                    else:
                        st.error("Cannot proceed: " + "; ".join(payload["flags"]))
                        s.update(label="Stage 2/4 — Missing critical fields 🚫", state="error")

            elif stage == "match":
                label = "Stage 3/4 — Matching against Purchase Orders"
                label += " (Google Sheets)" if source.startswith("Google") else " (local CSV)"
                with st.status(label + "...", expanded=True) as s:
                    time.sleep(PACE)
                    if payload["is_duplicate"]:
                        st.error("This exact invoice has already been processed before.")
                    elif payload["po_found"]:
                        po = payload["po_row"]
                        st.write(
                            f"Matched **{po['PO_Number']}** ({po['Vendor_Name']}) — "
                            f"remaining balance was **${payload['remaining_balance_before']:,.2f}** "
                            f"(tolerance ±${payload['tolerance_amount']:,.2f})"
                        )
                    else:
                        st.warning("No confident PO match found for this invoice.")
                    with st.expander("Full match result (JSON)"):
                        st.json(payload)
                    s.update(label="Stage 3/4 — PO matching complete ✅", state="complete")

            elif stage == "decision":
                with st.status("Stage 4/4 — Computing final decision...", expanded=True) as s:
                    time.sleep(PACE)
                    s.update(
                        label=f"Stage 4/4 — Decision: {payload['decision'].replace('_', ' ')} ✅",
                        state="complete",
                    )

        final = run_pipeline(pdf_path, matcher, on_stage=on_stage)

        st.divider()
        st.subheader("Final judgement")
        icon = DECISION_ICON.get(final["decision"], "⚪")
        st.markdown(f"## {icon} {final['decision'].replace('_', ' ')}")
        for r in final["reasoning"]:
            st.markdown(f"- {r}")
        if final.get("summary"):
            st.caption(f"_{final['summary']}_")
        st.caption(f"Run ID: `{final['run_id']}`")

# =============================== DASHBOARD =================================
with tab_dash:
    st.title("📊 Run History Dashboard")

    if matcher is None:
        st.warning("Connect a data source in the sidebar to see history.")
    else:
        try:
            history = matcher.get_history()
        except Exception as e:
            history = []
            st.error(f"Could not load history: {e}")

        if not history:
            st.info("No runs yet — process an invoice in the **Run** tab first.")
        else:
            df = pd.DataFrame(history)
            df["Invoice_Amount_Num"] = pd.to_numeric(df["Invoice_Amount"], errors="coerce")

            m1, m2, m3, m4, m5 = st.columns(5)
            m1.metric("Total runs", len(df))
            m2.metric("Approved", int(df["Decision"].isin(["APPROVED", "APPROVED_WITH_NOTE"]).sum()))
            m3.metric("Held for review", int((df["Decision"] == "HOLD_FOR_REVIEW").sum()))
            m4.metric("Rejected", int((df["Decision"] == "REJECTED").sum()))
            approved_total = df.loc[df["Decision"].isin(["APPROVED", "APPROVED_WITH_NOTE"]), "Invoice_Amount_Num"].sum()
            m5.metric("$ Approved", f"${approved_total:,.2f}")

            st.divider()
            decisions_present = sorted(df["Decision"].unique())
            chosen = st.multiselect("Filter by decision", decisions_present, default=decisions_present)
            filtered = df[df["Decision"].isin(chosen)].sort_values("Timestamp", ascending=False)
            st.dataframe(
                filtered.drop(columns=["Invoice_Amount_Num"]),
                width="stretch",
                hide_index=True,
            )
