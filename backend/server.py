"""
server.py
---------
Flask backend for the Docket UI. This does NOT reimplement any pipeline
logic - it imports extraction.py, decision_engine.py, and matcher.py
unchanged from ../code and just exposes them over a small JSON API for
the frontend in static/.

Run with:  python3 server.py
Then open: http://localhost:5000
"""
import os
import sys
import uuid

from flask import Flask, request, jsonify

CODE_DIR = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.abspath(CODE_DIR))

from extraction import extract_invoice  # noqa: E402
from decision_engine import make_decision  # noqa: E402
from matcher import LocalCSVMatcher, AppsScriptMatcher  # noqa: E402
from llm_helpers import llm_answer_question  # noqa: E402

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
SAMPLE_DIR = os.path.join(BASE_DIR, "sample_data")
PO_CSV = os.path.join(SAMPLE_DIR, "PO_Master.csv")
LOG_CSV = os.path.join(SAMPLE_DIR, "Invoice_Log.csv")
UPLOAD_DIR = os.path.join(BASE_DIR, "_uploads")
os.makedirs(UPLOAD_DIR, exist_ok=True)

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
FRONTEND_DIR = os.path.abspath(os.path.join(BASE_DIR, "..", "frontend"))
app = Flask(
    __name__,
    static_folder=FRONTEND_DIR,
    static_url_path=""
)

# Simple in-memory config - this is a single-user local demo tool, so a
# process-global dict is enough (no session/multi-tenant complexity needed).
CONFIG = {"source": "local", "apps_script_url": ""}


def get_matcher():
    if CONFIG["source"] == "appsscript" and CONFIG["apps_script_url"]:
        return AppsScriptMatcher(CONFIG["apps_script_url"])
    return LocalCSVMatcher(PO_CSV, LOG_CSV)


def clean(d):
    """Drop non-JSON-friendly / noisy fields before sending to the browser."""
    if d is None:
        return None
    return {k: v for k, v in d.items() if k != "raw_text"}


@app.route("/")
def index():
    return app.send_static_file("index.html")


@app.route("/api/samples")
def samples():
    files = sorted(f for f in os.listdir(SAMPLE_DIR) if f.endswith(".pdf"))
    return jsonify({"samples": files})


@app.route("/api/config", methods=["GET", "POST"])
def config():
    if request.method == "POST":
        data = request.get_json(force=True)
        CONFIG["source"] = data.get("source", CONFIG["source"])
        CONFIG["apps_script_url"] = data.get("apps_script_url", CONFIG["apps_script_url"])
    return jsonify(CONFIG)


@app.route("/api/reset", methods=["POST"])
def reset():
    with open(PO_CSV, "w") as f:
        f.write(SEED_PO_CSV)
    with open(LOG_CSV, "w") as f:
        f.write(SEED_LOG_CSV)
    return jsonify({"ok": True})


@app.route("/api/process", methods=["POST"])
def process():
    sample = request.form.get("sample")
    file = request.files.get("file")

    if file and file.filename:
        path = os.path.join(UPLOAD_DIR, f"{uuid.uuid4().hex}_{file.filename}")
        file.save(path)
        display_name = file.filename
    elif sample:
        path = os.path.join(SAMPLE_DIR, sample)
        if not os.path.isfile(path):
            return jsonify({"error": f"Sample not found: {sample}"}), 400
        display_name = sample
    else:
        return jsonify({"error": "No file or sample provided"}), 400

    matcher = get_matcher()
    stages = {"validation": None, "match": None}

    def on_stage(stage, payload):
        stages[stage] = payload

    try:
        extraction = extract_invoice(path)
    except Exception as e:
        return jsonify({"error": f"Extraction failed: {e}"}), 500

    stages["extraction"] = clean(extraction)
    stages["extraction"]["source_file"] = display_name

    try:
        result = make_decision(extraction, matcher, on_stage=on_stage)
    except Exception as e:
        return jsonify({"error": f"Matching/decision failed: {e}"}), 500

    stages["match"] = clean(stages.get("match"))

    return jsonify({
        "run_id": result["run_id"],
        "decision": result["decision"],
        "reasoning": result["reasoning"],
        "summary": result.get("summary"),
        "stages": {
            "extraction": stages["extraction"],
            "validation": stages["validation"],
            "match": stages["match"],
        },
    })


@app.route("/api/history")
def history():
    matcher = get_matcher()
    try:
        rows = matcher.get_history()
    except Exception as e:
        return jsonify({"error": str(e)}), 500
    return jsonify({"rows": rows})


@app.route("/api/ask", methods=["POST"])
def ask():
    data = request.get_json(force=True) or {}
    question = (data.get("question") or "").strip()
    if not question:
        return jsonify({"error": "No question provided"}), 400

    matcher = get_matcher()
    try:
        log_rows = matcher.get_history()
    except Exception as e:
        return jsonify({"error": f"Could not load invoice history: {e}"}), 500

    try:
        po_rows = matcher.get_pos()
    except Exception:
        po_rows = []  # degrade gracefully - still try to answer from the log alone

    answer = llm_answer_question(question, log_rows, po_rows)
    if answer is None:
        return jsonify({
            "answer": None,
            "error": "Q&A needs a Groq API key (GROQ_API_KEY) configured on the server.",
        })
    return jsonify({"answer": answer})


if __name__ == "__main__":
    app.run(host="0.0.0.0", port=5000, debug=True)
