/* AskCorp Interactive SPA Controller */

const state = {
  user: null,
  personas: [],
  googleSsoEnabled: false,
  models: [],
  selectedProvider: 'gemini',
  selectedModel: 'gemini-flash-lite-latest',
  busy: false,
  providerReady: false,
};

// -------------------- Utilities --------------------

function showToast(msg) {
  const el = document.getElementById('toast');
  el.textContent = msg;
  el.classList.remove('hidden');
  clearTimeout(window._toastTimer);
  window._toastTimer = setTimeout(() => el.classList.add('hidden'), 3600);
}

function escapeHtml(str) {
  return String(str || '')
    .replace(/&/g, '&amp;')
    .replace(/</g, '&lt;')
    .replace(/>/g, '&gt;')
    .replace(/"/g, '&quot;')
    .replace(/'/g, '&#39;');
}

function renderMarkdown(md) {
  if (!md) return '';
  let html = escapeHtml(md);
  // Blockquotes
  html = html.replace(/^&gt;\s*(.+)$/gm, '<blockquote>$1</blockquote>');
  // Headings
  html = html.replace(/^###\s+(.+)$/gm, '<h3>$1</h3>');
  // Bold
  html = html.replace(/\*\*(.+?)\*\*/g, '<strong>$1</strong>');
  // Inline code
  html = html.replace(/`([^`]+)`/g, '<code>$1</code>');
  // Horizontal rule
  html = html.replace(/^---$/gm, '<hr style="border-color: var(--border); margin: 10px 0;"/>');
  // Bullets
  html = html.replace(/^(?:-|\*)\s+(.+)$/gm, '<li>$1</li>');
  html = html.replace(/(<li>.*<\/li>\n?)+/g, (m) => `<ul>${m}</ul>`);
  // Paragraphs
  html = html.replace(/\n{2,}/g, '</p><p>').replace(/\n/g, '<br/>');
  return `<p>${html}</p>`;
}

async function apiFetch(url, options = {}) {
  const resp = await fetch(url, {
    credentials: 'include',
    headers: { 'Content-Type': 'application/json', ...(options.headers || {}) },
    ...options,
  });
  if (!resp.ok) {
    let detail = `HTTP ${resp.status}`;
    try {
      const data = await resp.json();
      detail = data.detail || detail;
    } catch (_) {}
    throw new Error(detail);
  }
  return resp.json();
}

// -------------------- Auth & Bootstrap --------------------

async function initApp() {
  try {
    const cfg = await apiFetch('/api/auth/config');
    state.personas = cfg.personas || [];
    state.googleSsoEnabled = !!cfg.google_sso_enabled;
    renderAuthScreen();
  } catch (e) {
    console.error(e);
  }

  // Check if user already has a valid JWT cookie session
  try {
    const me = await apiFetch('/api/auth/me');
    if (me && me.user) {
      enterApp(me.user);
    }
  } catch (_) {
    // Stay on SSO login screen
  }
}

function renderAuthScreen() {
  const note = document.getElementById('google-sso-note');
  document.getElementById('google-sso-btn').disabled = !state.googleSsoEnabled;
  if (state.googleSsoEnabled) {
    note.textContent = '✅ Google OAuth 2.0 / OIDC is configured and ready.';
  } else {
    note.textContent = 'Google SSO is not configured. Choose a demo persona below.';
  }

  const perms = {
    employee: 'Chat · Hybrid RAG · IT Tickets · Submit Expenses/Leaves',
    manager: 'All Employee + Approve/Reject HITL · Run Evals',
    admin: 'Full RBAC · KB Ingestion · Observability · Audit Logs',
  };

  const container = document.getElementById('persona-list');
  container.innerHTML = state.personas
    .map(
      (p) => `
      <button class="persona-card" onclick="demoLogin('${p.email}')">
        <div class="persona-top">
          <div class="avatar">${escapeHtml(p.avatar_initials)}</div>
          <span class="role-tag role-${p.role}">${p.role}</span>
        </div>
        <div class="persona-name">${escapeHtml(p.full_name)}</div>
        <div class="persona-dept">${escapeHtml(p.department)} · ${escapeHtml(p.employee_id)}</div>
        <div class="persona-perm">${perms[p.role] || ''}</div>
      </button>`
    )
    .join('');
}

function loginWithGoogle() {
  if (!state.googleSsoEnabled) {
    showToast('Add GOOGLE_CLIENT_ID & GOOGLE_CLIENT_SECRET in .env for Google OAuth2 — or pick a Demo SSO Persona below!');
    return;
  }
  window.location.href = '/api/auth/google/login';
}

async function demoLogin(email) {
  try {
    const data = await apiFetch('/api/auth/sso/demo-login', {
      method: 'POST',
      body: JSON.stringify({ email }),
    });
    await enterApp(data.user);
    showToast(`Signed in via SSO as ${data.user.full_name} (${data.user.role.toUpperCase()})`);
  } catch (e) {
    showToast('Login failed: ' + e.message);
  }
}

async function quickSwitchPersona(email) {
  if (!email || state.busy) return;
  await demoLogin(email);
}

async function logout() {
  if (state.busy) return;
  await apiFetch('/api/auth/logout', { method: 'POST' });
  state.user = null;
  startNewThread();
  switchTab("chat");
  document.getElementById('app-shell').classList.add('hidden');
  document.getElementById('auth-screen').classList.remove('hidden');
}

async function enterApp(user) {
  const changingUser = state.user && state.user.email !== user.email;
  state.user = user;
  if (changingUser) startNewThread();
  state.providerReady = false;
  syncComposer('Loading workspace…');
  const employee = user.role === 'employee';
  document.querySelector('[data-tab="admin"]').classList.toggle('hidden', employee);
  if (employee) {
    if (document.getElementById('tab-admin').classList.contains('active')) switchTab('chat');
    for (const id of ['kpi-grid', 'traces-table-wrap', 'audit-table-wrap', 'eval-summary-box', 'eval-meta']) {
      document.getElementById(id).replaceChildren();
    }
  }
  if (!employee && document.getElementById('tab-admin').classList.contains('active')) loadObservability();
  document.getElementById('auth-screen').classList.add('hidden');
  document.getElementById('app-shell').classList.remove('hidden');

  document.getElementById('user-pill').innerHTML = `
    <span>${escapeHtml(user.full_name)}</span>
    <span class="role-tag role-${user.role}">${user.role}</span>
  `;

  // Populate quick persona switcher
  const sel = document.getElementById('quick-persona-select');
  sel.innerHTML = state.personas
    .map(
      (p) => `<option value="${p.email}" ${p.email === user.email ? 'selected' : ''}>Switch SSO: ${p.full_name} (${p.role})</option>`
    )
    .join('');

  await Promise.all([loadModels(), refreshSnapshot(), loadApprovals()]);
}

async function loadModels() {
  try {
    const data = await apiFetch('/api/models');
    state.models = data.models || [];
    const sel = document.getElementById('model-select');
    sel.innerHTML = state.models
      .map((m) => {
        const disabled = (m.provider === 'gemini' && !data.gemini_configured)
          || (m.provider === 'openrouter' && !data.openrouter_configured)
          || (m.provider === 'grok' && !data.grok_configured);
        const hint = ' (not configured)';
        return `<option value="${escapeHtml(m.provider)}::${escapeHtml(m.model)}" ${m.provider === data.default_provider && m.model === data.default_model && !disabled ? 'selected' : ''} ${disabled ? 'disabled' : ''}>${escapeHtml(m.label)}${disabled ? hint : ''}</option>`;
      })
      .join('');
    if (sel.selectedIndex < 0 || sel.options[sel.selectedIndex]?.disabled) {
      sel.selectedIndex = Array.from(sel.options).findIndex(o => !o.disabled);
    }
    sel.onchange = () => {
      const [prov, mod] = sel.value.split('::');
      state.selectedProvider = prov;
      state.selectedModel = mod;
      state.providerReady = Boolean(prov && mod && !sel.options[sel.selectedIndex]?.disabled);
      syncComposer();
    };
    sel.onchange();
  } catch (e) {
    console.error(e);
    state.providerReady = false;
    syncComposer('Model availability could not be loaded. Check the server and reload.');
  }
}

function syncComposer(message) {
  const enabled = state.providerReady && !state.busy;
  document.getElementById('send-btn').disabled = !enabled;
  document.getElementById('new-thread-btn').disabled = state.busy;
  document.getElementById('model-select').disabled = state.busy;
  document.getElementById('quick-persona-select').disabled = state.busy;
  document.querySelectorAll('.preset-chip').forEach(b => b.disabled = !enabled);
  document.getElementById('composer-status').textContent = message || (state.busy ? 'Working through your request…' : !state.providerReady ? 'No model configured. Set a provider key in your server environment.' : state.selectedProvider === 'local' ? 'Local mode · Policy excerpts and database tools · No model calls' : state.selectedProvider === 'grok' ? 'Grok selected · API costs may apply · estimated usage appears in traces.' : 'Model configured · trace, citations and tool calls appear after execution.');
}

// -------------------- Navigation --------------------

function switchTab(tabId) {
  document.querySelectorAll('.nav-tab').forEach((b) => { const active = b.dataset.tab === tabId; b.classList.toggle('active', active); b.setAttribute('aria-current', active ? 'page' : 'false'); });
  document.querySelectorAll('.tab-panel').forEach((p) => p.classList.toggle('active', p.id === `tab-${tabId}`));

  if (tabId === 'approvals') loadApprovals();
  if (tabId === 'admin') loadObservability();
  if (tabId === 'kb') loadKBDocs();
  if (tabId === 'learn') loadMCPTools();
}

// -------------------- Graph Visualizer --------------------

function resetGraphUI() {
  document.querySelectorAll('.g-node').forEach((n) => {
    n.classList.remove('active', 'done', 'blocked', 'paused');
  });
  ['guardrail', 'supervisor', 'hr_agent', 'it_agent', 'finance_agent', 'hitl_approval', 'synthesizer'].forEach((id) => {
    const el = document.getElementById(`ms-${id}`);
    if (el) el.textContent = '—';
  });
}

function setNodeVisual(nodeName, cls, msText) {
  const el = document.querySelector(`.g-node[data-node="${nodeName}"]`);
  if (!el) return;
  el.classList.remove('active', 'done', 'blocked', 'paused');
  if (cls) el.classList.add(cls);
  const msEl = document.getElementById(`ms-${nodeName}`);
  if (msEl && msText !== undefined) msEl.textContent = msText;
}

function applyTraceToGraph(result) {
  resetGraphUI();
  const spans = (result.trace && result.trace.spans) || [];
  spans.forEach((sp) => {
    let cls = 'done';
    if (sp.status === 'BLOCKED') cls = 'blocked';
    if (sp.status === 'HITL_PROPOSED') cls = 'done';
    setNodeVisual(sp.node, cls, `${sp.latency_ms}ms`);
  });
  if (result.status === 'AWAITING_APPROVAL') {
    setNodeVisual('hitl_approval', 'paused', 'PAUSED');
  }
}

// -------------------- Chat & SSE Streaming --------------------

function startNewThread() {
  if (state.busy) return;
  document.getElementById('chat-input').value = '';
  document.getElementById('thread-chip').textContent = 'New Thread';
  resetGraphUI();
  document.getElementById('chat-feed').innerHTML = `
    <div class="welcome-banner">
      <div class="welcome-mark" aria-hidden="true">A✳</div><span class="eyebrow">New conversation</span><h2>What can I help you with?</h2><p>Ask a question across HR, IT or Finance. Follow the execution trace and review policy citations, tool calls and approvals as they arrive.</p>
    </div>`;
}

function sendPreset(text) {
  document.getElementById('chat-input').value = text;
  handleChatSubmit(new Event('submit'));
}

async function handleChatSubmit(e) {
  e.preventDefault();
  if (state.busy || !state.providerReady) return;
  const input = document.getElementById('chat-input');
  const msg = input.value.trim();
  if (!msg) return;
  input.value = '';

  appendUserMessage(msg);
  const thinkingId = appendThinkingMessage();
  state.busy = true;
  syncComposer();

  resetGraphUI();
  setNodeVisual('guardrail', 'active', '...');

  try {
    const resp = await fetch('/api/chat/stream', {
      method: 'POST',
      credentials: 'include',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({
        message: msg,
        provider: state.selectedProvider,
        model: state.selectedModel,
      }),
    });

    if (!resp.ok) {
      const error = await resp.json().catch(() => ({}));
      throw new Error(typeof error.detail === 'string' ? error.detail : 'Check your message and try again.');
    }

    const reader = resp.body.getReader();
    const decoder = new TextDecoder();
    let buffer = '';
    let finalResult = null;

    while (true) {
      const { value, done } = await reader.read();
      if (done) break;
      buffer += decoder.decode(value, { stream: true });
      const frames = buffer.split('\n\n');
      buffer = frames.pop() || '';

      for (const frame of frames) {
        let evType = 'message';
        let dataLine = '';
        for (const line of frame.split('\n')) {
          if (line.startsWith('event:')) evType = line.slice(6).trim();
          if (line.startsWith('data:')) dataLine += line.slice(5).trim();
        }
        if (!dataLine) continue;
        const payload = JSON.parse(dataLine);

        if (evType === 'stage') {
          setNodeVisual(payload.node, 'active', '...');
        } else if (evType === 'span') {
          const cls = payload.status === 'BLOCKED' ? 'blocked' : 'done';
          setNodeVisual(payload.node, cls, `${payload.latency_ms}ms`);
        } else if (evType === 'result') {
          finalResult = payload;
        } else if (evType === 'error') {
          throw new Error(payload.detail || 'Agent execution error');
        }
      }
    }

    removeElement(thinkingId);
    if (!finalResult) throw new Error('The request ended without a response. Please try again.');
    if (finalResult) {
      document.getElementById('thread-chip').textContent = finalResult.thread_id;
      applyTraceToGraph(finalResult);
      appendAssistantResult(finalResult);
      await Promise.all([refreshSnapshot(), loadApprovals()]);
    }
  } catch (err) {
    removeElement(thinkingId);
    appendErrorMessage(err.message);
  } finally {
    state.busy = false;
    syncComposer();
  }
}

function appendUserMessage(text) {
  const feed = document.getElementById('chat-feed');
  feed.querySelector('.welcome-banner')?.remove();
  const div = document.createElement('div');
  div.className = 'msg-row user';
  div.innerHTML = `<div class="msg-bubble">${escapeHtml(text)}</div>`;
  feed.appendChild(div);
  feed.scrollTop = feed.scrollHeight;
}

function appendThinkingMessage() {
  const id = 'thinking-' + Date.now();
  const feed = document.getElementById('chat-feed');
  const div = document.createElement('div');
  div.id = id;
  div.className = 'msg-row assistant';
  div.innerHTML = `<div class="msg-bubble"><span aria-hidden="true">●</span> Processing your request…</div>`;
  feed.appendChild(div);
  feed.scrollTop = feed.scrollHeight;
  return id;
}

function removeElement(id) {
  const el = document.getElementById(id);
  if (el) el.remove();
}

function appendErrorMessage(err) {
  const feed = document.getElementById('chat-feed');
  const div = document.createElement('div');
  div.className = 'msg-row assistant';
  div.innerHTML = `<div class="msg-bubble" style="border-color: var(--danger);">❌ <strong>Error:</strong> ${escapeHtml(err)}</div>`;
  feed.appendChild(div);
  feed.scrollTop = feed.scrollHeight;
}

function appendAssistantResult(res) {
  const feed = document.getElementById('chat-feed');
  const gStatus = res.guardrail?.status || 'PASS';
  const gClass = gStatus === 'BLOCKED' ? 'b-blocked' : gStatus === 'PII_REDACTED' ? 'b-pii' : 'b-pass';
  const agents = (res.routing?.agents || []).map((a) => `<span class="meta-badge b-agent">${a.toUpperCase()} AGENT</span>`).join('');
  const trace = res.trace || {};
  const tokens = (trace.prompt_tokens || 0) + (trace.completion_tokens || 0);
  const usage = trace.provider === 'local' ? 'Local · No model call'
    : `${tokens} tok · ${escapeHtml(trace.model || '')} · $${Number(trace.estimated_cost_usd || 0).toFixed(4)} est.`;

  const citesHtml = (res.citations || []).length
    ? `<details class="sources"><summary>View ${res.citations.length} retrieved policy sections</summary>
        ${res.citations.map(c => `<article>
          <span>${escapeHtml(c.department)} · ${escapeHtml(c.source_file)}</span>
          <h4>${escapeHtml(c.section)}</h4>
          <div>${renderMarkdown(c.content.split('\n').slice(1).join('\n'))}</div>
          <small>Vector rank ${Number(c.dense_rank)} · BM25 rank ${Number(c.bm25_rank)} · Fusion score ${Number(c.score)}</small>
        </article>`).join('')}</details>`
    : '';

  const toolsHtml = (res.tool_calls || []).length
    ? `<details class="tools-details"><summary>🔧 ${res.tool_calls.length} FastMCP Tool Call(s) Executed</summary><pre>${escapeHtml(JSON.stringify(res.tool_calls, null, 2))}</pre></details>`
    : '';

  let hitlHtml = '';
  if (res.status === 'AWAITING_APPROVAL' && res.hitl_interrupt) {
    const h = res.hitl_interrupt;
    hitlHtml = `
      <div class="hitl-card">
        <div class="hitl-title">
          <span>Waiting for review</span>
          <span class="mono-chip">${escapeHtml(h.hitl_id || '')}</span>
        </div>
        <div style="font-size: 13px; color: #e2e8f0;">${escapeHtml(h.summary || h.title || '')}</div>
        <div class="hitl-grid">
          <div class="hitl-kv"><span>Action Type</span><strong>${escapeHtml(h.action_type)}</strong></div>
          <div class="hitl-kv"><span>Policy Check</span><strong>${escapeHtml(h.policy_flag || 'PENDING')}</strong></div>
          ${h.amount_inr ? `<div class="hitl-kv"><span>Amount (INR)</span><strong>₹${Number(h.amount_inr).toLocaleString()}</strong></div>` : ''}
          ${h.days ? `<div class="hitl-kv"><span>Leave Days</span><strong>${h.days} Day(s) (${escapeHtml(h.leave_type)})</strong></div>` : ''}
          <div class="hitl-kv"><span>Approver Role Required</span><strong>${escapeHtml((h.approver_role_required || 'manager').toUpperCase())}</strong></div>
        </div>
        <div class="hitl-actions">
          <button class="btn-mini" onclick="switchTab('approvals')">View in approvals →</button>
          <div class="hitl-note">Switch to a different ${h.approver_role_required === 'admin' ? 'admin' : 'manager or admin'} persona to review this request.</div>
        </div>
      </div>`;
  }

  const div = document.createElement('div');
  div.className = 'msg-row assistant';
  div.innerHTML = `
    <div class="msg-bubble">
      <div class="msg-meta">
        <span class="meta-badge ${gClass}">🛡️ ${gStatus}</span>
        ${agents}
        <span class="meta-badge b-stat">${trace.total_latency_ms || 0}ms · ${usage}</span>
      </div>
      <div class="msg-body">${renderMarkdown(res.answer)}</div>
      ${citesHtml}
      ${toolsHtml}
      ${hitlHtml}
    </div>`;
  feed.appendChild(div);
  feed.scrollTop = feed.scrollHeight;
}

async function decideHITL(button, decision) {
  const panel = button.closest('.panel-card');
  const buttons = panel.querySelectorAll('button');
  buttons.forEach(b => b.disabled = true);
  try {
    const res = await apiFetch('/api/hitl/decide', {
      method: 'POST',
      body: JSON.stringify({
        thread_id: button.dataset.thread,
        comment: panel.querySelector('input').value.trim(),
        decision,
      }),
    });
    const record = res.hitl_result.db_result;
    showToast(record ? `Approved · ${record.expense_id || record.request_id}` : 'Request rejected');
    await Promise.all([refreshSnapshot(), loadApprovals()]);
  } catch (err) {
    showToast(err.message);
    buttons.forEach(b => b.disabled = false);
  }
}

// -------------------- Live Snapshot --------------------

async function refreshSnapshot() {
  try {
    const snap = await apiFetch('/api/workspace/snapshot');
    const lb = snap.leave_balance || {};
    const svcs = snap.it_services || [];
    const tickets = (snap.it_tickets || []).slice(0, 3);
    const expenses = (snap.expenses || []).slice(0, 3);

    document.getElementById('snapshot-content').innerHTML = `
      <div class="snap-section">
        <h4>HR Leave Balance (${escapeHtml(snap.employee_id)})</h4>
        <div class="snap-grid">
          <div class="snap-stat"><span>Privilege</span><strong>${lb.privilege_leave ?? '-'} d</strong></div>
          <div class="snap-stat"><span>Sick</span><strong>${lb.sick_leave ?? '-'} d</strong></div>
          <div class="snap-stat"><span>Paternity</span><strong>${lb.paternity_leave ?? '-'} d</strong></div>
          <div class="snap-stat"><span>Casual</span><strong>${lb.casual_leave ?? '-'} d</strong></div>
        </div>
      </div>
      <div class="snap-section">
        <h4>Live IT Services</h4>
        ${svcs
          .map(
            (s) => `<div class="svc-row"><span>${escapeHtml(s.name.split('(')[0].trim())}</span><span class="${
              s.status === 'OPERATIONAL' ? 'svc-ok' : 'svc-deg'
            }">${s.status}</span></div>`
          )
          .join('')}
      </div>
      <div class="snap-section">
        <h4>Recent IT Tickets (${snap.it_tickets.length})</h4>
        ${tickets
          .map((t) => `<div class="svc-row"><code>${t.ticket_id}</code><span>${t.priority} · ${t.status}</span></div>`)
          .join('')}
      </div>
      <div class="snap-section">
        <h4>Approved Expenses (${snap.expenses.length})</h4>
        ${expenses
          .map((x) => `<div class="svc-row"><code>${x.expense_id}</code><span>₹${Number(x.amount_inr).toLocaleString()}</span></div>`)
          .join('')}
      </div>
    `;
  } catch (e) {
    console.error(e);
    document.getElementById('snapshot-content').textContent = 'Workspace state could not be loaded. Use refresh to try again.';
  }
}

// -------------------- Approvals Inbox --------------------

async function loadApprovals() {
  try {
    const data = await apiFetch('/api/hitl/pending');
    const items = data.items || [];
    const pendingCount = items.filter((i) => i.status === 'PENDING').length;

    const badge = document.getElementById('pending-badge');
    badge.textContent = pendingCount;
    badge.classList.toggle('hidden', pendingCount === 0);

    const banner = document.getElementById('rbac-banner');
    if (!data.can_approve) {
      banner.classList.remove('hidden');
      banner.innerHTML = `🔐 You are currently signed in as <strong>${escapeHtml(
        data.user_role.toUpperCase()
      )}</strong>. Switch SSO persona to <strong>Priya Deshmukh (Manager)</strong> or <strong>Arjun Mehta (Admin)</strong> in the top bar to approve or reject pending LangGraph checkpoints.`;
    } else {
      banner.classList.add('hidden');
    }

    const wrap = document.getElementById('approvals-list');
    if (!items.length) {
      wrap.innerHTML = `<div class="panel-card">No HITL requests yet. Try asking AskCorp: <em>"Submit my ₹4,500 client dinner expense for manager approval."</em></div>`;
      return;
    }

    wrap.innerHTML = items
      .map((item) => {
        const isPending = item.status === 'PENDING';
        const statusCls = item.status === 'APPROVED' ? 'b-pass' : item.status === 'REJECTED' ? 'b-blocked' : 'b-pii';
        return `
        <div class="panel-card">
          <div class="panel-header">
            <div>
              <strong>${escapeHtml(item.action_type)}</strong> · <code>${escapeHtml(item.hitl_id)}</code>
              <div class="app-sub">Requested by ${escapeHtml(item.requested_by_name)} (${escapeHtml(item.employee_id)}) · Thread: <code>${escapeHtml(item.thread_id)}</code></div>
            </div>
            <span class="meta-badge ${statusCls}">${item.status}</span>
          </div>
          <p style="font-size: 13.5px; margin-bottom: 12px;">${escapeHtml(item.summary)}</p>
          ${
            isPending
              ? item.can_decide
                ? `<div class="hitl-actions">
                    <input class="review-note" maxlength="500" aria-label="Reviewer note" placeholder="Reviewer note (optional)">
                    <button class="btn-approve" data-thread="${escapeHtml(item.thread_id)}" onclick="decideHITL(this, 'approve')">Approve</button>
                    <button class="btn-reject" data-thread="${escapeHtml(item.thread_id)}" onclick="decideHITL(this, 'reject')">Reject</button>
                  </div>`
                : `<div class="hitl-note">Waiting for another ${item.payload.approver_role_required === 'admin' ? 'admin' : 'manager or admin'} to review.</div>`
              : `<div class="app-sub">Decided by <strong>${escapeHtml(item.decided_by || '-')}</strong> at ${escapeHtml(item.decided_at || '-')}</div>
                 <p>${escapeHtml(item.decision_comment)}</p>`
          }
        </div>`;
      })
      .join('');
  } catch (e) {
    console.error(e);
    document.getElementById('approvals-list').textContent = 'Approvals could not be loaded. Check permissions or refresh.';
  }
}

// -------------------- Admin, Observability & Evals --------------------

async function loadObservability() {
  if (state.user?.role === "employee") return;
  try {
    const [obs, audit] = await Promise.all([
      apiFetch('/api/admin/observability'),
      apiFetch('/api/admin/audit-logs'),
    ]);

    if (!state.user || state.user.role === 'employee') return;
    const lf = document.getElementById('langfuse-pill');
    lf.textContent = obs.langfuse_cloud_enabled ? '🟢 Langfuse Cloud Synced' : '🟡 Local Trace Explorer (Plug Langfuse keys in .env)';

    const k = obs.kpis || {};
    document.getElementById('kpi-grid').innerHTML = `
      <div class="kpi-card"><div class="kpi-label">Total Traces</div><div class="kpi-val">${k.total_traces}</div><div class="kpi-sub">LangGraph Runs</div></div>
      <div class="kpi-card"><div class="kpi-label">Avg Latency</div><div class="kpi-val">${k.avg_latency_ms}ms</div><div class="kpi-sub">End-to-End</div></div>
      <div class="kpi-card"><div class="kpi-label">Total Tokens</div><div class="kpi-val">${Number(k.total_tokens).toLocaleString()}</div><div class="kpi-sub">Prompt + Completion</div></div>
      <div class="kpi-card"><div class="kpi-label">Blocked Attacks</div><div class="kpi-val">${k.blocked_injections}</div><div class="kpi-sub">Prompt Injections</div></div>
      <div class="kpi-card"><div class="kpi-label">PII Redactions</div><div class="kpi-val">${k.pii_redactions}</div><div class="kpi-sub">Privacy Shield</div></div>
      <div class="kpi-card"><div class="kpi-label">HITL Pauses</div><div class="kpi-val">${k.hitl_pauses}</div><div class="kpi-sub">${k.pending_approvals} pending</div></div>
      <div class="kpi-card"><div class="kpi-label">Est. API Cost</div><div class="kpi-val">$${Number(k.estimated_cost_usd || 0).toFixed(4)}</div><div class="kpi-sub">Estimated · Not invoice</div></div>
    `;

    // Eval Scorecard
    const ev = obs.latest_eval;
    const evalMeta = document.getElementById('eval-meta');
    const evalBox = document.getElementById('eval-summary-box');
    if (ev) {
      evalMeta.textContent = `${ev.run_id} · ${ev.model} · ${ev.created_at}`;
      evalBox.innerHTML = `
        <div class="kpi-grid" style="margin-bottom: 14px;">
          <div class="kpi-card"><div class="kpi-label">Overall Pass Rate</div><div class="kpi-val" style="color:#6ee7b7">${ev.pass_rate}%</div><div class="kpi-sub">${ev.passed_cases}/${ev.total_cases} cases</div></div>
          <div class="kpi-card"><div class="kpi-label">Routing Accuracy</div><div class="kpi-val">${ev.routing_accuracy}%</div><div class="kpi-sub">Supervisor Planner</div></div>
          <div class="kpi-card"><div class="kpi-label">Guardrail Accuracy</div><div class="kpi-val">${ev.guardrail_accuracy}%</div><div class="kpi-sub">Injection &amp; PII</div></div>
          <div class="kpi-card"><div class="kpi-label">LLM-as-a-Judge</div><div class="kpi-val" style="color:#67e8f9">${ev.avg_groundedness ? ev.avg_groundedness + ' / 5' : 'N/A'}</div><div class="kpi-sub">Avg Groundedness</div></div>
        </div>
        <div class="table-wrap">
          <table>
            <thead><tr><th>ID</th><th>Category</th><th>Result</th><th>Routed</th><th>Judge</th><th>Reason</th><th>Latency</th></tr></thead>
            <tbody>
              ${(ev.details || [])
                .map(
                  (d) => `<tr>
                    <td><code>${d.id}</code></td>
                    <td>${escapeHtml(d.category)}</td>
                    <td><span class="meta-badge ${d.passed ? 'b-pass' : 'b-blocked'}">${d.passed ? 'PASS' : 'FAIL'}</span></td>
                    <td><code>${escapeHtml((d.actual_agents || []).join(', ') || 'blocked')}</code></td>
                    <td><strong>${d.groundedness_score ? d.groundedness_score + '/5' : '—'}</strong></td>
                    <td>${escapeHtml(d.judge_reason || '')}</td>
                    <td>${d.latency_ms}ms</td>
                  </tr>`
                )
                .join('')}
            </tbody>
          </table>
        </div>`;
    } else {
      evalMeta.textContent = 'No eval run recorded yet';
      evalBox.innerHTML = `<p style="font-size:13px; color: var(--text-muted);">Click <strong>Run 15 local checks</strong> (as Manager or Admin) to benchmark routing accuracy, guardrail defense, approval gates and policy retrieval.</p>`;
    }

    // Traces Table
    const traces = obs.recent_traces || [];
    document.getElementById('traces-table-wrap').innerHTML = traces.length
      ? `<table>
          <thead><tr><th>Trace</th><th>User</th><th>Query</th><th>Guardrail</th><th>Agents</th><th>Node Span Waterfall</th><th>Tokens</th><th>Total</th></tr></thead>
          <tbody>
            ${traces
              .map(
                (t) => `<tr>
                  <td><code>${t.trace_id}</code><br/><span class="app-sub">${escapeHtml(t.model)}</span></td>
                  <td>${escapeHtml(t.user_email.split('@')[0])}<br/><span class="role-tag role-${t.user_role}">${t.user_role}</span></td>
                  <td style="max-width:220px;">${escapeHtml(t.query)}</td>
                  <td><span class="meta-badge ${t.guardrail_status === 'BLOCKED' ? 'b-blocked' : t.guardrail_status === 'PII_REDACTED' ? 'b-pii' : 'b-pass'}">${t.guardrail_status}</span></td>
                  <td><code>${escapeHtml(t.route_agents)}</code>${t.hitl_triggered ? '<br/><span class="meta-badge b-pii">HITL</span>' : ''}</td>
                  <td><div class="span-bar-wrap">${(t.spans || []).map((s) => `<span class="span-pill">${s.node}: ${s.latency_ms}ms</span>`).join('')}</div></td>
                  <td>${(t.prompt_tokens || 0) + (t.completion_tokens || 0)}</td>
                  <td><strong>${t.total_latency_ms}ms</strong></td>
                </tr>`
              )
              .join('')}
          </tbody>
        </table>`
      : `<p style="font-size:13px; color: var(--text-muted);">Send a message in Concierge Chat to see live LangGraph traces appear here.</p>`;

    // Audit Logs
    const logs = audit.logs || [];
    document.getElementById('audit-table-wrap').innerHTML = logs.length
      ? `<table>
          <thead><tr><th>Timestamp</th><th>Actor</th><th>Role</th><th>Action</th><th>Resource</th><th>Status</th></tr></thead>
          <tbody>
            ${logs
              .slice(0, 20)
              .map(
                (l) => `<tr>
                  <td><code>${escapeHtml(l.timestamp)}</code></td>
                  <td>${escapeHtml(l.actor_email)}</td>
                  <td><span class="role-tag role-${l.actor_role}">${escapeHtml(l.actor_role)}</span></td>
                  <td><strong>${escapeHtml(l.action)}</strong></td>
                  <td><code>${escapeHtml(l.resource)}</code></td>
                  <td><span class="meta-badge ${l.status === 'DENIED' || l.status === 'BLOCKED' ? 'b-blocked' : 'b-pass'}">${escapeHtml(l.status)}</span></td>
                </tr>`
              )
              .join('')}
          </tbody>
        </table>`
      : `<p style="font-size:13px; color: var(--text-muted);">No audit logs yet.</p>`;
  } catch (e) {
    console.error(e);
  }
}

async function runGoldenEvals() {
  const btn = document.getElementById('run-evals-btn');
  btn.disabled = true;
  btn.textContent = '⏳ Running 15 Golden Evals...';
  try {
    const report = await apiFetch('/api/evals/run?limit=15', { method: 'POST' });
    showToast(`Evals Complete: ${report.pass_rate}% Pass Rate · Local checks`);
    await loadObservability();
  } catch (err) {
    showToast('Eval Run Error: ' + err.message);
  } finally {
    btn.disabled = false;
    btn.textContent = '🧪 Run 15 local checks';
  }
}

// -------------------- Knowledge Base / Hybrid RAG Studio --------------------

async function loadKBDocs() {
  try {
    const data = await apiFetch('/api/kb/docs');
    document.getElementById('rag-backend-pill').textContent = `Embedding: ${data.embedding_backend} · ${data.total_chunks} chunks`;
    document.getElementById('kb-docs-list').innerHTML = (data.documents || [])
      .map(
        (d) => `<div class="doc-item">
          <div style="display:flex; justify-content:space-between; align-items:center;">
            <strong>${escapeHtml(d.title)}</strong>
            <span class="meta-badge b-agent">${escapeHtml(d.department)}</span>
          </div>
          <div class="app-sub"><code>${escapeHtml(d.source_file)}</code> · ${d.sections.length} section chunks</div>
        </div>`
      )
      .join('');
  } catch (e) {
    console.error(e);
  }
}

async function runKBSearch() {
  const q = document.getElementById('kb-query').value.trim();
  const dept = document.getElementById('kb-dept').value;
  if (!q) return;
  try {
    const url = `/api/kb/search?q=${encodeURIComponent(q)}&top_k=4${dept ? `&department=${encodeURIComponent(dept)}` : ''}`;
    const data = await apiFetch(url);
    document.getElementById('kb-results').innerHTML = (data.results || [])
      .map(
        (r) => `<div class="kb-chunk">
          <div class="kb-chunk-head">
            <span class="cite-chip">${escapeHtml(r.citation)}</span>
            <div>
              <span class="meta-badge b-agent">${escapeHtml(r.department)}</span>
              <span class="meta-badge b-stat">RRF: ${r.score} | FAISS #${r.dense_rank} | BM25 #${r.bm25_rank}</span>
            </div>
          </div>
          <p>${escapeHtml(r.content)}</p>
        </div>`
      )
      .join('');
  } catch (e) {
    showToast('Search failed: ' + e.message);
  }
}

async function uploadKBDoc(e) {
  e.preventDefault();
  const payload = {
    filename: document.getElementById('doc-filename').value.trim(),
    title: document.getElementById('doc-title').value.trim(),
    department: document.getElementById('doc-dept').value,
    content: document.getElementById('doc-content').value.trim(),
  };
  try {
    const res = await apiFetch('/api/kb/upload', { method: 'POST', body: JSON.stringify(payload) });
    document.getElementById('kb-upload-status').textContent = `✅ Indexed ${res.file} (${res.chunks} total chunks in FAISS + BM25)!`;
    showToast(`Policy '${res.doc_id}' hot-indexed into Hybrid RAG!`);
    e.target.reset();
    await loadKBDocs();
  } catch (err) {
    showToast('Upload Error: ' + err.message);
  }
}

// -------------------- Architecture / MCP Catalog --------------------

async function loadMCPTools() {
  try {
    const data = await apiFetch('/api/admin/mcp-tools');
    document.getElementById('mcp-tools-wrap').innerHTML = `
      <table>
        <thead><tr><th>Tool Name</th><th>Domain</th><th>Access Boundary</th><th>Description</th></tr></thead>
        <tbody>
          ${(data.tools || [])
            .map(
              (t) => `<tr>
                <td><code>${escapeHtml(t.name)}</code></td>
                <td><span class="meta-badge b-agent">${escapeHtml(t.domain)}</span></td>
                <td><span class="meta-badge ${t.access.includes('HITL') ? 'b-pii' : t.access.includes('WRITE') ? 'b-blocked' : 'b-pass'}">${escapeHtml(t.access)}</span></td>
                <td>${escapeHtml(t.description)}</td>
              </tr>`
            )
            .join('')}
        </tbody>
      </table>`;
  } catch (e) {
    console.error(e);
  }
}

window.addEventListener('DOMContentLoaded', initApp);

// The preview and the graph call the same server-side policy validator.
const expenseDialog = document.getElementById('expense-dialog');
const expenseForm = document.getElementById('expense-form');
const expenseAmount = document.getElementById('expense-amount');
const expenseCategory = document.getElementById('expense-category');
const expenseSend = document.getElementById('expense-send');
const expensePreview = document.getElementById('expense-preview');
const inr = new Intl.NumberFormat('en-IN', { style: 'currency', currency: 'INR', minimumFractionDigits: 0 });
let previewVersion = 0;
let previewTimer;

function openExpense() {
  expenseForm.reset();
  document.getElementById('expense-note').textContent =
    'Synthetic workspace · ' + (state.selectedProvider === 'local' ? 'No model call' : 'Sends a chat request to ' + state.selectedProvider);
  expenseDialog.showModal();
  updateExpense();
}

function updateExpense() {
  const version = ++previewVersion;
  clearTimeout(previewTimer);
  expenseSend.disabled = true;
  if (!expenseAmount.validity.valid) {
    expensePreview.textContent = 'Enter a positive amount with up to two decimal places.';
    return;
  }
  expensePreview.textContent = 'Checking the expense policy…';
  previewTimer = setTimeout(async () => {
    const params = new URLSearchParams({ category: expenseCategory.value, amount: expenseAmount.value });
    try {
      const policy = await apiFetch('/api/expenses/preview?' + params);
      if (version !== previewVersion) return;
      const limit = policy.standard_limit_inr;
      const amount = policy.amount_inr;
      const admin = policy.approver_role_required === 'admin';
      const ratio = Math.round(100 * amount / limit);
      expensePreview.innerHTML = `
        <div class="expense-line"><strong>${inr.format(amount)}</strong><span>Standard limit ${inr.format(limit)}</span></div>
        <meter min="0" max="${limit}" value="${Math.min(amount, limit)}" aria-label="Amount relative to standard limit"></meter>
        <div class="expense-line"><span>${ratio}% of limit</span>
        <b>${amount > limit ? inr.format(amount - limit) + ' over' : inr.format(limit - amount) + ' remaining'}</b></div>
        <p class="${admin ? 'review-admin' : 'review-manager'}">${admin ? 'Admin review required' : 'Manager approval required'}</p>
        <small>${amount > 10000 ? 'High-value claim · Itemized receipt required by policy.' : 'Preview only. No ledger entry until approval.'}</small>`;
      const ownReview = admin && state.user.role === 'admin';
      if (ownReview) expensePreview.querySelector('small').textContent = 'Switch to an employee to request admin review.';
      expenseSend.disabled = ownReview;
    } catch (err) {
      if (version === previewVersion) expensePreview.textContent = err.message;
    }
  }, 150);
}

expenseForm.addEventListener('input', updateExpense);
expenseForm.addEventListener('submit', event => {
  event.preventDefault();
  if (expenseSend.disabled || state.busy) return;
  expenseDialog.close();
  sendPreset(`Submit my ₹${expenseAmount.valueAsNumber.toFixed(2)} ${expenseCategory.value} expense for approval.`);
});
