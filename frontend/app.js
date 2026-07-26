let currentFile = null;
let currentSample = '';

const dropzone = document.getElementById('dropzone');
const fileInput = document.getElementById('fileInput');
const dropzoneLabel = document.getElementById('dropzoneLabel');
const sampleSelect = document.getElementById('sampleSelect');
const processBtn = document.getElementById('processBtn');
const timeline = document.getElementById('timeline');
const verdictWrap = document.getElementById('verdictWrap');

// ---------------------------------------------------------------- nav ----
document.querySelectorAll('.nav-link').forEach(btn => {
  btn.addEventListener('click', () => {
    document.querySelectorAll('.nav-link').forEach(b => b.classList.remove('active'));
    btn.classList.add('active');
    const view = btn.dataset.view;
    document.querySelectorAll('.view').forEach(v => v.classList.remove('active'));
    document.getElementById('view-' + view).classList.add('active');
    if (view === 'dashboard') loadDashboard();
  });
});

// ----------------------------------------------------------- settings ----
const settingsToggle = document.getElementById('settingsToggle');
const settingsPanel = document.getElementById('settingsPanel');
settingsToggle.addEventListener('click', (e) => {
  e.stopPropagation();
  settingsPanel.classList.toggle('open');
  settingsToggle.setAttribute('aria-expanded', settingsPanel.classList.contains('open'));
});
document.addEventListener('click', (e) => {
  if (!settingsPanel.contains(e.target) && !settingsToggle.contains(e.target)) {
    settingsPanel.classList.remove('open');
  }
});

const sourceRadios = document.querySelectorAll('input[name="source"]');
const urlInput = document.getElementById('appsScriptUrl');
const settingsStatus = document.getElementById('settingsStatus');

function saveConfig() {
  const source = document.querySelector('input[name="source"]:checked').value;
  urlInput.disabled = source !== 'appsscript';
  fetch('/api/config', {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ source, apps_script_url: urlInput.value.trim() }),
  }).then(() => flashStatus('Saved.'));
}
sourceRadios.forEach(r => r.addEventListener('change', saveConfig));
urlInput.addEventListener('change', saveConfig);

document.getElementById('resetDataBtn').addEventListener('click', () => {
  fetch('/api/reset', { method: 'POST' }).then(() => flashStatus('Local data reset.'));
});

function flashStatus(msg) {
  settingsStatus.textContent = msg;
  setTimeout(() => { settingsStatus.textContent = ''; }, 1600);
}

// ------------------------------------------------------------ samples ----
fetch('/api/samples').then(r => r.json()).then(data => {
  data.samples.forEach(name => {
    const opt = document.createElement('option');
    opt.value = name;
    opt.textContent = name;
    sampleSelect.appendChild(opt);
  });
});

sampleSelect.addEventListener('change', () => {
  currentSample = sampleSelect.value;
  if (currentSample) {
    currentFile = null;
    fileInput.value = '';
    dropzoneLabel.textContent = 'Drop a PDF, or click to browse';
  }
  updateButtonState();
});

// ----------------------------------------------------------- dropzone ----
dropzone.addEventListener('click', () => fileInput.click());
dropzone.addEventListener('keydown', (e) => {
  if (e.key === 'Enter' || e.key === ' ') { e.preventDefault(); fileInput.click(); }
});
fileInput.addEventListener('change', () => {
  if (fileInput.files.length) {
    currentFile = fileInput.files[0];
    currentSample = '';
    sampleSelect.value = '';
    dropzoneLabel.textContent = currentFile.name;
  }
  updateButtonState();
});
['dragenter', 'dragover'].forEach(evt =>
  dropzone.addEventListener(evt, (e) => { e.preventDefault(); dropzone.classList.add('drag'); }));
['dragleave', 'drop'].forEach(evt =>
  dropzone.addEventListener(evt, (e) => { e.preventDefault(); dropzone.classList.remove('drag'); }));
dropzone.addEventListener('drop', (e) => {
  const file = e.dataTransfer.files[0];
  if (file && file.type === 'application/pdf') {
    currentFile = file;
    currentSample = '';
    sampleSelect.value = '';
    dropzoneLabel.textContent = file.name;
    updateButtonState();
  }
});

function updateButtonState() {
  processBtn.disabled = !(currentFile || currentSample);
}

// ---------------------------------------------------------- processing ----
processBtn.addEventListener('click', runCheck);

async function runCheck() {
  processBtn.disabled = true;
  const originalLabel = processBtn.textContent;
  processBtn.textContent = 'Running…';
  timeline.innerHTML = `<li class="stage loading">
    <div class="stage-num"></div>
    <div class="stage-body">
      <p>Reading the document<span class="dots"><span>.</span><span>.</span><span>.</span></span> — scanned PDFs go through OCR and can take a little longer.</p>
    </div>
  </li>`;
  verdictWrap.innerHTML = '';

  const fd = new FormData();
  if (currentFile) fd.append('file', currentFile);
  else if (currentSample) fd.append('sample', currentSample);

  try {
    const res = await fetch('/api/process', { method: 'POST', body: fd });
    const data = await res.json();
    timeline.innerHTML = '';
    if (!res.ok) {
      verdictWrap.innerHTML = errorBanner("Couldn't complete the run.", data.error || 'Unknown error');
      return;
    }
    await revealStages(data);
  } catch (err) {
    timeline.innerHTML = '';
    verdictWrap.innerHTML = errorBanner("Couldn't reach the server.", String(err));
  } finally {
    processBtn.disabled = false;
    processBtn.textContent = originalLabel;
    updateButtonState();
  }
}

function errorBanner(title, detail) {
  return `<div class="error-banner"><strong>${escapeHtml(title)}</strong><br>${escapeHtml(detail)}</div>`;
}

function escapeHtml(s) {
  const d = document.createElement('div');
  d.textContent = s == null ? '' : String(s);
  return d.innerHTML;
}

function money(n) {
  if (n === null || n === undefined || n === '') return '—';
  const num = Number(n);
  if (Number.isNaN(num)) return '—';
  return '$' + num.toLocaleString(undefined, { minimumFractionDigits: 2, maximumFractionDigits: 2 });
}

function sleep(ms) { return new Promise(r => setTimeout(r, ms)); }

async function addStage(html, pace) {
  const li = document.createElement('li');
  li.innerHTML = html;
  timeline.appendChild(li);
  await sleep(pace);
}

async function revealStages(data) {
  const { stages, decision, reasoning, run_id, summary } = data;
  const pace = 380;

  await addStage(buildExtractionStage(stages.extraction), pace);
  await addStage(buildValidationStage(stages.validation, stages.extraction), pace);

  if (stages.match) {
    await addStage(buildMatchStage(stages.match), pace);
  }

  await sleep(150);
  renderVerdict(decision, reasoning, run_id, summary);
}

// ------------------------------------------------------------- stages ----
function buildExtractionStage(ex) {
  const kind = ex.doc_type === 'scanned' ? 'Scanned — read via OCR' : 'Digital — native text layer';
  const method = ex.extraction_method === 'llm' ? ' · fields via LLM' : ' · fields via regex';
  return `
    <div class="stage ok">
      <div class="stage-num">01</div>
      <div class="stage-body">
        <h3>Reading the document</h3>
        <p>${kind}${method}</p>
        <div class="stage-detail">
          <span><b>Vendor</b> ${escapeHtml(ex.vendor_name) || '—'}</span>
          <span><b>Invoice #</b> ${escapeHtml(ex.invoice_number) || '—'}</span>
          <span><b>Date</b> ${escapeHtml(ex.invoice_date) || '—'}</span>
          <span><b>Total</b> ${money(ex.total_amount)}</span>
        </div>
      </div>
      <div class="stage-status">✓</div>
    </div>`;
}

function buildValidationStage(val, ex) {
  const ok = val ? val.can_proceed : ex.can_proceed;
  const flags = (val ? val.flags : ex.extraction_flags) || [];
  if (ok) {
    return `
      <div class="stage ok">
        <div class="stage-num">02</div>
        <div class="stage-body">
          <h3>Checking it's complete</h3>
          <p>Vendor, invoice number, date, and total are all present.</p>
        </div>
        <div class="stage-status">✓</div>
      </div>`;
  }
  return `
    <div class="stage bad">
      <div class="stage-num">02</div>
      <div class="stage-body">
        <h3>Checking it's complete</h3>
        <p>Missing something the rest of the process needs — stopping here rather than guessing.</p>
        <div class="stage-flags">${flags.map(f => `<span class="flag-pill">${escapeHtml(f)}</span>`).join('')}</div>
      </div>
      <div class="stage-status">✕</div>
    </div>`;
}

function matchDetail(m) {
  if (!m.po_row) return '';
  return `<div class="stage-detail">
    <span><b>PO</b> ${escapeHtml(m.po_row.PO_Number)}</span>
    <span><b>Remaining before</b> ${money(m.remaining_balance_before)}</span>
    <span><b>Tolerance</b> ±${money(m.tolerance_amount)}</span>
  </div>`;
}

function stageOk(title, desc, m) {
  return `<div class="stage ok"><div class="stage-num">03</div><div class="stage-body"><h3>${title}</h3><p>${desc}</p>${m ? matchDetail(m) : ''}</div><div class="stage-status">✓</div></div>`;
}
function stageWarn(title, desc, m) {
  return `<div class="stage warn"><div class="stage-num">03</div><div class="stage-body"><h3>${title}</h3><p>${desc}</p>${m ? matchDetail(m) : ''}</div><div class="stage-status">!</div></div>`;
}
function stageBad(title, desc) {
  return `<div class="stage bad"><div class="stage-num">03</div><div class="stage-body"><h3>${title}</h3><p>${desc}</p></div><div class="stage-status">✕</div></div>`;
}

function buildMatchStage(m) {
  const title = 'Matching the purchase order';
  if (m.is_duplicate) {
    return stageBad(title, 'This exact invoice has already been processed once — not proceeding again.');
  }
  if (m.match_status === 'ambiguous') {
    return stageWarn(title, "More than one open PO fits this vendor and none was named on the invoice.");
  }
  if (m.match_status === 'no_po') {
    return stageBad(title, m.vendor_known_and_approved
      ? "The PO referenced wasn't found for an otherwise-approved vendor."
      : 'No approved vendor relationship exists to match this invoice against.');
  }
  if (m.match_status === 'exceeds') {
    return stageWarn(title, `Exceeds the remaining balance of ${escapeHtml(m.po_row.PO_Number)} by more than tolerance.`, m);
  }
  const label = m.match_status === 'partial' ? 'Partial draw against an open PO.' : 'Matches the remaining PO balance within tolerance.';
  return stageOk(title, label, m);
}

// ------------------------------------------------------------- verdict ----
const DECISION_META = {
  APPROVED: { label: ['Approved'], cls: 'approved' },
  APPROVED_WITH_NOTE: { label: ['Approved', '— w/ note'], cls: 'approved_with_note' },
  HOLD_FOR_REVIEW: { label: ['Hold for', 'review'], cls: 'hold_for_review' },
  REJECTED: { label: ['Rejected'], cls: 'rejected' },
};

function renderVerdict(decision, reasoning, runId, summary) {
  const meta = DECISION_META[decision] || { label: [decision], cls: '' };
  const summaryHtml = summary
    ? `<p style="font-style:italic;margin:10px 0 0;opacity:0.8;">${escapeHtml(summary)}</p>`
    : '';
  verdictWrap.innerHTML = `
    <p class="eyebrow" style="margin-bottom:14px;">04 — Verdict</p>
    <div class="verdict">
      <div class="stamp ${meta.cls}">${meta.label.map(l => `<div>${escapeHtml(l)}</div>`).join('')}</div>
      <div class="verdict-copy">
        <h2>${escapeHtml(decision.replace(/_/g, ' '))}</h2>
        <ul>${reasoning.map(r => `<li>${escapeHtml(r)}</li>`).join('')}</ul>
        ${summaryHtml}
        <p class="run-id">Run ID ${escapeHtml(runId)}</p>
      </div>
    </div>`;
}

// ------------------------------------------------------------ dashboard ----
async function loadDashboard() {
  const res = await fetch('/api/history');
  const data = await res.json();
  if (data.error) {
    document.getElementById('kpiRow').innerHTML = errorBanner('Could not load history.', data.error);
    return;
  }
  const rows = data.rows || [];
  renderKpis(rows);
  renderLedger(rows);
}

function renderKpis(rows) {
  const total = rows.length;
  const approved = rows.filter(r => r.Decision === 'APPROVED' || r.Decision === 'APPROVED_WITH_NOTE').length;
  const held = rows.filter(r => r.Decision === 'HOLD_FOR_REVIEW').length;
  const rejected = rows.filter(r => r.Decision === 'REJECTED').length;
  const dollars = rows
    .filter(r => r.Decision === 'APPROVED' || r.Decision === 'APPROVED_WITH_NOTE')
    .reduce((s, r) => s + (parseFloat(r.Invoice_Amount) || 0), 0);

  document.getElementById('kpiRow').innerHTML = `
    <div class="kpi"><p class="kpi-label">Total runs</p><p class="kpi-value">${total}</p></div>
    <div class="kpi c-approved"><p class="kpi-label">Approved</p><p class="kpi-value">${approved}</p></div>
    <div class="kpi c-hold"><p class="kpi-label">Held</p><p class="kpi-value">${held}</p></div>
    <div class="kpi c-rejected"><p class="kpi-label">Rejected</p><p class="kpi-value">${rejected}</p></div>
    <div class="kpi"><p class="kpi-label">$ Approved</p><p class="kpi-value">${money(dollars)}</p></div>
  `;
}

function renderLedger(rows) {
  const body = document.getElementById('ledgerBody');
  const empty = document.getElementById('emptyState');
  if (!rows.length) {
    body.innerHTML = '';
    empty.hidden = false;
    return;
  }
  empty.hidden = true;
  const sorted = [...rows].sort((a, b) => (b.Timestamp || '').localeCompare(a.Timestamp || ''));
  body.innerHTML = sorted.map(r => `
    <tr>
      <td class="mono">${escapeHtml(r.Run_ID)}</td>
      <td>${escapeHtml(r.Vendor_Name)}</td>
      <td class="mono">${escapeHtml(r.Invoice_Number)}</td>
      <td class="mono">${escapeHtml(r.PO_Number)}</td>
      <td class="mono">${money(r.Invoice_Amount)}</td>
      <td>${escapeHtml(r.Doc_Type)}</td>
      <td><span class="badge ${escapeHtml(r.Decision)}">${escapeHtml((r.Decision || '').replace(/_/g, ' '))}</span></td>
      <td class="mono">${escapeHtml((r.Timestamp || '').replace('T', ' ').replace('Z', ''))}</td>
    </tr>`).join('');
}

// ==================================================================== ASK ==
const chatLog = document.getElementById('chatLog');
const askInput = document.getElementById('askInput');
const askBtn = document.getElementById('askBtn');
const clearChatBtn = document.getElementById('clearChatBtn');

document.querySelectorAll('#askExamples .chip').forEach(chip => {
  chip.addEventListener('click', () => {
    askInput.value = chip.dataset.q;
    askQuestion();
  });
});

askBtn.addEventListener('click', askQuestion);
askInput.addEventListener('keydown', (e) => {
  if (e.key === 'Enter') askQuestion();
});
clearChatBtn.addEventListener('click', clearChat);

function appendChatMessage(role, text, extraClass) {
  const empty = chatLog.querySelector('.chat-empty');
  if (empty) empty.remove();
  const div = document.createElement('div');
  div.className = `chat-msg ${role}${extraClass ? ' ' + extraClass : ''}`;
  div.textContent = text;
  chatLog.appendChild(div);
  chatLog.scrollTop = chatLog.scrollHeight;
  clearChatBtn.disabled = false;
  return div;
}

function clearChat() {
  if (clearChatBtn.disabled) return;
  chatLog.classList.add('clearing');
  setTimeout(() => {
    chatLog.innerHTML = '<div class="chat-empty">Ask anything about the POs or processed invoices below.</div>';
    chatLog.classList.remove('clearing');
    clearChatBtn.disabled = true;
  }, 150); // swap the content at the fade's midpoint so the reset itself is invisible
}

async function askQuestion() {
  const question = askInput.value.trim();
  if (!question) return;

  appendChatMessage('user', question);
  askInput.value = '';
  askInput.disabled = true;
  askBtn.disabled = true;
  const pending = appendChatMessage('assistant', 'Thinking…', 'pending');

  try {
    const res = await fetch('/api/ask', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ question }),
    });
    const data = await res.json();
    pending.remove();
    if (data.answer) {
      appendChatMessage('assistant', data.answer);
    } else {
      appendChatMessage('assistant', data.error || "Couldn't get an answer.", 'error');
    }
  } catch (err) {
    pending.remove();
    appendChatMessage('assistant', "Couldn't reach the server: " + String(err), 'error');
  } finally {
    askInput.disabled = false;
    askBtn.disabled = false;
    askInput.focus();
  }
}
