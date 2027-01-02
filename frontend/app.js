const byId = (id) => document.getElementById(id);
const state = { user: null, busy: false, models: [], snapshot: null, epoch: 0 };
const icons = {
  check: 'M5 12l5 5L20 6',
  clock: 'M22 12a10 10 0 1 1-20 0 10 10 0 0 1 20 0M12 6v6l4 2',
  shield: 'M12 2L3 6v5q0 7 9 11 9-4 9-11V6zM8 12l3 3 5-6',
  route: 'M3 12h4c5 0 3-7 9-7h5m-4-3 4 3-4 4M7 12c5 0 3 7 9 7h5m-4-4 4 4-4 3',
  help: 'M22 12a10 10 0 1 1-20 0 10 10 0 1 1 20 0M9 9a3 3 0 1 1 4 2.8q-1 .3-1 2M12 17h.01',
  down: 'm6 9 6 6 6-6',
  right: 'm9 6 6 6-6 6',
  arrow: 'M4 12h16m-7-7 7 7-7 7',
  out: 'M10 4H4v16h6m-1-8h12m-5-5 5 5-5 5',
  plus: 'M12 4v16M4 12h16',
  close: 'm6 6 12 12M6 18 18 6',
  calendar: 'M5 5h14q2 0 2 2v12q0 2-2 2H5q-2 0-2-2V7q0-2 2-2ZM8 3v4m8-4v4M3 10h18M8 15h3',
  layers: 'M2 7 12 2l10 5-10 5ZM2 12l10 5 10-5M2 17l10 5 10-5',
  receipt: 'M5 3h14v18l-3.5-2-3.5 2-3.5-2L5 21ZM9 8h6m-6 4h4',
  wifi: 'M2 8q10-9 20 0M5.5 12q6.5-6 13 0M9 16q3-3 6 0M12 19h.01',
  more: 'M5 12h.1m6.9 0h.1m6.9 0h.1',
  refresh: 'M20 6v5h-5M4 18v-5h5M20 11a8 8 0 0 0-15-3m-1 5a8 8 0 0 0 15 3',
  ticket: 'M3 5h18v5a2 2 0 0 0 0 4v5H3v-5a2 2 0 0 0 0-4ZM15 6v2m0 3v2m0 3v2',
  book: 'M12 6Q8 3 2 5v14q6-2 10 1 4-3 10-1V5q-6-2-10 1v14',
  lock: 'M5 10h14v11H5ZM8 10V7a4 4 0 0 1 8 0v3m-4 4v3',
  meal: 'M5 3v6q0 3 3 3t3-3V3M8 3v18M18 21V3q-4 3-4 10h4',
};
function icon(name) {
  return `<svg aria-hidden="true" class="icon" viewBox="0 0 24 24"><path d="${icons[name]}" stroke-width="${name === 'more' ? 3.5 : 1.7}"/></svg>`;
}
document.querySelectorAll('[data-icon]').forEach((el) => (el.outerHTML = icon(el.dataset.icon)));
const escapeHtml = (value) =>
  String(value ?? '').replace(
    /[&<>"']/g,
    (c) => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' })[c],
  );
const titleCase = (value) =>
  value
    .toLowerCase()
    .replaceAll('_', ' ')
    .replace(/^./, (c) => c.toUpperCase());
function renderMarkdown(text) {
  return escapeHtml(text)
    .split('\n')
    .map((line) => {
      const body = line
        .replace(/\*\*(.+?)\*\*/g, '<strong>$1</strong>')
        .replace(/`([^`]+)`/g, '<code>$1</code>');
      if (body.startsWith('### ')) return `<h3>${body.slice(4)}</h3>`;
      if (body.startsWith('&gt; ')) return `<small>${body.slice(5)}</small>`;
      return body ? `<p>${body.replace(/^- /, '• ')}</p>` : '';
    })
    .join('');
}
let toastTimer;
function showToast(message) {
  byId('toast').textContent = message;
  byId('toast').hidden = false;
  clearTimeout(toastTimer);
  toastTimer = setTimeout(() => (byId('toast').hidden = true), 3200);
}
async function apiFetch(url, options = {}) {
  const response = await fetch(url, { headers: { 'Content-Type': 'application/json' }, ...options });
  const data = await response.json();
  if (!response.ok)
    throw new Error(typeof data.detail === 'string' ? data.detail : 'Please check the form and try again.');
  return data;
}
async function initApp() {
  try {
    const cfg = await apiFetch('/api/auth/config');
    byId('google-sso-btn').hidden = !cfg.google_sso_enabled;
    const list = byId('persona-list');
    list.replaceChildren();
    for (const p of cfg.personas) {
      const button = document.createElement('button');
      button.className = 'persona-card';
      button.innerHTML = `<span class="avatar">${escapeHtml(p.avatar_initials)}</span><span>${escapeHtml(p.full_name)}<small>${escapeHtml(titleCase(p.role))} · ${escapeHtml(p.department)}</small></span>${icon('arrow')}`;
      button.onclick = () => demoLogin(p.email);
      list.append(button);
      byId('quick-persona-select').add(new Option(p.full_name + ' · ' + titleCase(p.role), p.email));
    }
    const response = await fetch('/api/auth/me');
    if (response.ok) await enterApp((await response.json()).user);
  } catch (err) {
    showToast(err.message);
  }
}
async function demoLogin(email) {
  if (state.busy) return;
  try {
    const result = await apiFetch('/api/auth/sso/demo-login', {
      method: 'POST',
      body: JSON.stringify({ email }),
    });
    await enterApp(result.user);
  } catch (err) {
    if (state.user) byId('quick-persona-select').value = state.user.email;
    showToast(err.message);
  }
}
async function logout() {
  if (state.busy) return;
  try {
    await apiFetch('/api/auth/logout', { method: 'POST' });
    location.reload();
  } catch (err) {
    showToast(err.message);
  }
}
async function enterApp(user) {
  const epoch = ++state.epoch;
  state.user = user;
  state.snapshot = null;
  state.records = [];
  state.models = [];
  startNewThread();
  for (const id of [
    'record-list',
    'recent',
    'balance',
    'service-note',
    'approvals-list',
    'kpi-grid',
    'eval-summary-box',
    'traces-table-wrap',
    'audit-table-wrap',
    'kb-results',
  ])
    byId(id).replaceChildren();
  byId('quick-persona-select').value = user.email;
  byId('user-pill').textContent = user.full_name;
  byId('initials').textContent = user.avatar_initials || user.full_name[0];
  byId('first-name').textContent = user.full_name.split(' ')[0] + '.';
  byId('today').textContent = new Date().toLocaleDateString('en-GB', {
    weekday: 'long',
    month: 'long',
    day: 'numeric',
  });
  byId('auth-screen').hidden = true;
  byId('app-shell').hidden = false;
  const employee = user.role === 'employee';
  document.querySelector('[data-tab="admin"]').hidden = employee;
  byId('upload-open').hidden = employee;
  if (!byId('tab-admin').hidden) switchTab(employee ? 'chat' : 'admin');
  syncComposer();
  await Promise.all([refreshSnapshot(), loadApprovals(), loadModels(epoch)]);
}
async function loadModels(epoch) {
  const data = await apiFetch('/api/models');
  if (state.epoch !== epoch) return;
  const select = byId('model-select');
  state.models = data.models;
  select.replaceChildren(...state.models.map((model, i) => new Option(model.label, i)));
  select.selectedIndex = state.models.findIndex(
    (m) => m.provider === data.default_provider && m.model === data.default_model,
  );
  select.onchange = () => {
    const selected = state.models[select.selectedIndex];
    state.selectedProvider = selected.provider;
    state.selectedModel = selected.model;
    byId('model-label').textContent = selected.label;
    byId('model-note').hidden = selected.provider === 'local';
  };
  select.onchange();
  syncComposer();
}
function syncComposer() {
  const disabled = state.busy || !state.models.length;
  document
    .querySelectorAll('#chat-form button,.shortcuts button,.overview button,#model-select,#new-thread-btn')
    .forEach((el) => (el.disabled = disabled));
  byId('signout').disabled = byId('quick-persona-select').disabled = state.busy;
  byId('chat-input').disabled = disabled;
}
function switchTab(name) {
  document
    .querySelectorAll('[data-tab]')
    .forEach((el) => el.setAttribute('aria-current', el.dataset.tab === name ? 'page' : 'false'));
  document.querySelectorAll('.page').forEach((page) => (page.hidden = page.id !== 'tab-' + name));
  if (name === 'approvals') loadApprovals();
  if (name === 'kb') loadKBDocs();
  if (name === 'admin') loadObservability();
  if (name === 'learn') loadMCPTools();
  if (name === 'chat' && state.snapshot) refreshSnapshot();
  window.scrollTo(0, 0);
}
document.querySelectorAll('[data-tab]').forEach((btn) => (btn.onclick = () => switchTab(btn.dataset.tab)));
document.querySelectorAll('.close').forEach((btn) => (btn.onclick = () => btn.closest('dialog').close()));
document.querySelectorAll('[data-prompt]').forEach(
  (btn) =>
    (btn.onclick = () => {
      btn.closest('dialog')?.close();
      sendPreset(btn.dataset.prompt);
    }),
);
byId('quick-persona-select').onchange = (e) => demoLogin(e.target.value);
byId('chat-input').onkeydown = (e) => {
  if (e.key === 'Enter' && !e.shiftKey && !e.isComposing) {
    e.preventDefault();
    byId('chat-form').requestSubmit();
  }
};
function startNewThread() {
  if (state.busy) return;
  byId('chat-input').value = '';
  byId('chat-feed').replaceChildren();
  byId('tab-chat').classList.remove('chatting');
  if (!byId('tab-chat').hidden) window.scrollTo(0, 0);
}
function sendPreset(text) {
  byId('chat-input').value = text;
  byId('chat-form').requestSubmit();
}
const stages = {
  guardrail: 'Privacy',
  supervisor: 'Routing',
  hr_agent: 'HR',
  it_agent: 'IT support',
  finance_agent: 'Finance',
  general_agent: 'General',
  hitl_approval: 'Approval',
  synthesizer: 'Answer',
};
const stepIcons = {
  guardrail: 'shield',
  supervisor: 'route',
  hr_agent: 'calendar',
  it_agent: 'wifi',
  finance_agent: 'receipt',
  general_agent: 'book',
  hitl_approval: 'clock',
  synthesizer: 'check',
};

function stepNote({ node, status, details = {} }) {
  const d = details || {};
  if (node === 'guardrail') {
    if (status === 'BLOCKED') return d.reason || 'Request stopped before routing.';
    if (status === 'PII_REDACTED')
      return 'Masked ' + (d.redacted_pii || []).map(titleCase).join(', ') + ' before routing.';
    return 'The request passed the privacy and safety checks.';
  }
  if (node === 'supervisor')
    return 'Sent to ' + (d.agents || []).map((a) => stages[a + '_agent'] || a).join(' and ') + '.';
  if (node === 'hitl_approval')
    return d.role === 'admin'
      ? 'Waiting for a different admin to review this request.'
      : 'Waiting for a manager or admin to review this request.';
  if (node === 'synthesizer') return 'Assembled the final answer from the completed steps.';
  const facts = [];
  if (d.mcp_tools) facts.push('Checked leave balances and previous requests.');
  if (d.services_checked != null) facts.push('Services checked · ' + d.services_checked);
  if (d.ticket_id) facts.push('Created ticket ' + d.ticket_id + '.');
  if (d.validation) facts.push('Standard limit · ' + inr.format(d.validation.standard_limit_inr));
  if (d.rag_chunks != null) facts.push('Policy sections retrieved · ' + d.rag_chunks);
  return facts.join('   ') || titleCase(status);
}

function workflow(spans, { duration, review, live = false } = {}) {
  const steps = [...spans];
  if (review)
    steps.push({
      node: 'hitl_approval',
      status: 'PENDING',
      details: { role: review.approver_role_required },
    });
  const label = live ? 'Working…' : duration + ' ms';
  const items = steps
    .map((s) => {
      const { node, status } = s;
      const name = stages[node] || node;
      const timing =
        s.latency_ms == null ? titleCase(status) : (s.latency_ms === 0 ? '<1' : Number(s.latency_ms)) + ' ms';
      const caption =
        {
          BLOCKED: 'Blocked',
          PII_REDACTED: 'Masked',
          TICKET_CREATED: 'Ticket opened',
          HITL_PROPOSED: 'Submitted',
        }[status] || timing;
      const tone = status === 'BLOCKED' ? 'blocked' : node;
      const inside = `<span class="step-icon">${icon(stepIcons[node] || 'layers')}</span>
      <strong>${escapeHtml(name)}</strong><small>${escapeHtml(caption)}</small>`;
      return `<li class="${escapeHtml(tone)}">${
        live
          ? `<div>${inside}</div>`
          : `<button type="button" aria-expanded="false" data-note="${escapeHtml(stepNote(s))}" title="Inspect ${escapeHtml(name)}">${inside}</button>`
      }</li>`;
    })
    .join('');
  return `<section class="workflow${live ? ' streaming' : ''}" aria-label="Request workflow">
    <div class="flow-heading"><strong>Workflow</strong><span>${live ? '' : 'Select a step · '}${escapeHtml(label)}</span></div>
    <ol>${items}</ol><p class="step-note" aria-live="polite" hidden></p></section>`;
}

document.addEventListener('click', (event) => {
  const selected = event.target.closest('.workflow button');
  if (!selected) return;
  const box = selected.closest('.workflow');
  const show = selected.getAttribute('aria-expanded') !== 'true';
  box
    .querySelectorAll('button')
    .forEach((button) => button.setAttribute('aria-expanded', String(show && button === selected)));
  const note = box.querySelector('.step-note');
  note.hidden = !show;
  note.textContent = show ? selected.dataset.note : '';
});

function decisionTrack(item) {
  const pending = item.status === 'PENDING';
  const declined = item.status === 'REJECTED';
  const role = item.payload.approver_role_required === 'admin' ? 'Admin' : 'Manager';
  const steps = [
    ['check', 'Submitted', 'done'],
    [
      pending ? 'clock' : declined ? 'close' : 'check',
      pending ? role + ' review' : titleCase(item.status),
      pending ? 'waiting' : declined ? 'declined' : 'done',
    ],
    [
      pending ? 'lock' : declined ? 'close' : 'check',
      pending
        ? 'On hold'
        : declined
          ? 'No changes'
          : item.payload.action_type === 'HR_LEAVE_SUBMIT'
            ? 'Balance updated'
            : 'Expense recorded',
      pending || declined ? 'held' : 'done',
    ],
  ];
  return `<ol class="review-path" aria-label="Approval progress">${steps
    .map(([symbol, label, tone]) => `<li class="${tone}">${icon(symbol)}${escapeHtml(label)}</li>`)
    .join('')}</ol>`;
}

async function streamAnswer(message, progress) {
  const resp = await fetch('/api/chat/stream', {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ message, provider: state.selectedProvider, model: state.selectedModel }),
  });
  if (!resp.ok) throw new Error('Unable to send your question. Check the selected mode or sign in again.');
  const completed = [];
  const reader = resp.body.pipeThrough(new TextDecoderStream()).getReader();
  let buffer = '',
    result;
  while (true) {
    const { value, done } = await reader.read();
    if (done) break;
    buffer += value;
    const frames = buffer.split('\n\n');
    buffer = frames.pop();
    for (const frame of frames) {
      const [event, line] = frame.split('\n');
      if (!line?.startsWith('data: ')) continue;
      const payload = JSON.parse(line.slice(6));
      if (event === 'event: error') throw new Error(payload.detail);
      if (event === 'event: result') result = payload;
      if (event === 'event: stage') {
        progress.innerHTML = workflow([{ node: payload.node, status: 'RUNNING' }], { live: true });
      }
      if (event === 'event: span') {
        completed.push(payload);
        progress.innerHTML = workflow(completed, { live: true });
      }
    }
  }
  if (!result) throw new Error('The connection closed early. Check recent activity before retrying.');
  return result;
}
function sourceArticle(doc) {
  return `<article><h3>${escapeHtml(doc.section)}</h3><small>${escapeHtml(doc.title)}</small>${renderMarkdown(doc.content.split('\n').slice(1).join('\n'))}<small>Vector rank ${Number(doc.dense_rank)} · BM25 rank ${Number(doc.bm25_rank)} · Fusion score ${Number(doc.score)}</small></article>`;
}
function requestSummary(request) {
  if (request.action_type === 'HR_LEAVE_SUBMIT') {
    return `${request.days} ${request.days === 1 ? 'day' : 'days'} of ${request.leave_type.toLowerCase()} leave from ${request.start_date}`;
  }
  if (request.action_type === 'FINANCE_EXPENSE_SUBMIT') {
    return `${request.category} · ${inr.format(request.amount_inr)} · Standard limit ${inr.format(request.standard_limit_inr)}`;
  }
  return request.summary;
}
function displayAnswer(result) {
  const { trace, hitl_interrupt: request, citations, tool_calls: tools } = result;
  const review = request
    ? `<div class="hitl-card"><h3>Waiting for ${request.approver_role_required === 'admin' ? 'admin' : 'manager'} review</h3><p>${escapeHtml(requestSummary(request))}</p><button class="link" onclick="switchTab('approvals')">View in approvals ${icon('arrow')}</button></div>`
    : '';
  const sources = citations.length
    ? `<details class="sources"><summary>Sources · ${citations.length} retrieved sections</summary>${citations.map(sourceArticle).join('')}</details>`
    : '';
  const spans = trace.spans
    .map(
      (s) =>
        `<div class="between"><span>${escapeHtml(stages[s.node] || s.node)}</span><small>${escapeHtml(s.status)} · ${Number(s.latency_ms)} ms</small></div>`,
    )
    .join('');
  return `${workflow(trace.spans, { duration: trace.total_latency_ms, review: request })}<div class="msg-body">${renderMarkdown(result.answer)}</div>${review}${sources}<details><summary>Execution details · ${trace.total_latency_ms} ms</summary><p>${escapeHtml(trace.model)} · ${trace.prompt_tokens + trace.completion_tokens} tokens</p>${spans}<p>${escapeHtml(result.routing.reasoning)}</p><pre>${escapeHtml(JSON.stringify(tools, null, 2))}</pre></details>`;
}
byId('chat-form').onsubmit = async (event) => {
  event.preventDefault();
  const message = byId('chat-input').value.trim();
  if (state.busy || !message) return;
  state.busy = true;
  syncComposer();
  byId('chat-input').value = '';
  byId('tab-chat').classList.add('chatting');
  const turn = document.createElement('article');
  turn.className = 'turn';
  turn.innerHTML = `<div class="question">${escapeHtml(message)}</div><div class="response"><img src="/static/mark.svg" alt="AskCorp"><div>Checking your request…</div></div>`;
  byId('chat-feed').append(turn);
  // Keep the newest question and its workflow together, including on small screens.
  const revealTurn = () => {
    if (byId('chat-feed').firstElementChild === turn) window.scrollTo(0, 0);
    else turn.scrollIntoView({ block: 'start' });
  };
  revealTurn();
  const answer = turn.querySelector('.response div');
  try {
    const result = await streamAnswer(message, answer);
    answer.innerHTML = displayAnswer(result);
    await Promise.all([refreshSnapshot(), loadApprovals()]);
  } catch (err) {
    answer.textContent = err.message;
  } finally {
    state.busy = false;
    syncComposer();
    if (!byId('tab-chat').hidden) revealTurn();
  }
};
function recordRows(items) {
  return (
    items
      .map(
        (
          r,
        ) => `<div class="record"><span class="tile ${r.icon}">${icon(r.icon)}</span><div><strong>${escapeHtml(r.title)}</strong>
 <small>${escapeHtml(r.id)} · ${escapeHtml(r.subtitle)}</small></div><span class="outcome">${escapeHtml(r.status)}</span></div>`,
      )
      .join('') || '<p>No recent activity.</p>'
  );
}
async function refreshSnapshot() {
  const epoch = state.epoch;
  try {
    const snap = await apiFetch('/api/workspace/snapshot');
    if (epoch !== state.epoch) return;
    state.snapshot = snap;
    state.records = [
      ...snap.it_tickets.map((t) => ({
        icon: 'ticket',
        title: t.summary,
        id: t.ticket_id,
        subtitle: 'IT support',
        status: titleCase(t.status),
        created: t.created_at,
      })),
      ...snap.expenses.map((x) => ({
        icon: x.category === 'Client Meals' ? 'meal' : 'receipt',
        title: x.description?.startsWith('Submit my ₹') ? x.category : x.description,
        id: x.expense_id,
        subtitle: inr.format(x.amount_inr),
        status: titleCase(x.status),
        created: x.created_at,
      })),
      ...snap.leave_requests.map((l) => ({
        icon: 'calendar',
        title: l.leave_type + ' leave',
        id: l.request_id,
        subtitle: l.days + (l.days === 1 ? ' day' : ' days'),
        status: titleCase(l.status),
        created: l.created_at,
      })),
    ].sort((a, b) => b.created.localeCompare(a.created));
    byId('recent').innerHTML = recordRows(state.records.slice(0, 3));
    state.leaveTypes = ['Privilege', 'Casual', 'Sick', 'Paternity'].map((name) => [
      name,
      snap.leave_balance[name.toLowerCase() + '_leave'],
    ]);
    byId('balance').innerHTML = state.leaveTypes
      .map(
        ([name, days]) =>
          `<div><span>${name}</span><strong>${days ?? '—'} <small>days</small></strong></div>`,
      )
      .join('');
    const issues = snap.it_services.filter((s) => s.status !== 'OPERATIONAL');
    byId('service-note').innerHTML = issues.length
      ? `<span class="dot"></span>${escapeHtml(issues[0].name.split(' (')[0])} · ${escapeHtml(titleCase(issues[0].status))}`
      : '<span class="dot good"></span>All services operational';
  } catch (err) {
    showToast(err.message);
  }
}
function showRecords() {
  byId('records-title').textContent = 'Recent activity';
  byId('record-list').innerHTML = recordRows(state.records || []);
  byId('records').showModal();
}
function showServices() {
  if (!state.snapshot) return;
  byId('records-title').textContent = 'Service status';
  const operational = (service) => service.status === 'OPERATIONAL';
  byId('record-list').innerHTML = [...state.snapshot.it_services]
    .sort((a, b) => Number(operational(a)) - Number(operational(b)))
    .map(
      (s) =>
        `<article><h3>${escapeHtml(s.name)}</h3><small><span class="dot ${operational(s) ? 'good' : ''}"></span> ${escapeHtml(titleCase(s.status))} · ${s.latency_ms} ms</small><p>${escapeHtml(s.incident_note)}</p></article>`,
    )
    .join('');
  byId('records').showModal();
}
function openLeave() {
  if (!state.snapshot) return;
  byId('actions').close();
  const kind = byId('leave-kind');
  kind.replaceChildren(
    ...state.leaveTypes.map(
      ([name, days]) => new Option(name + ' · ' + (days ?? 0) + ' days available', name),
    ),
  );
  const now = new Date();
  byId('leave-date').min = new Date(now - now.getTimezoneOffset() * 60000).toISOString().slice(0, 10);
  kind.onchange = () => {
    byId('leave-days').max = state.leaveTypes[kind.selectedIndex][1] || 0;
    byId('leave-days').value = 1;
  };
  kind.onchange();
  byId('leave').showModal();
}
byId('leave-form').onsubmit = (event) => {
  event.preventDefault();
  byId('leave').close();
  sendPreset(
    `Submit ${byId('leave-days').value} days of ${byId('leave-kind').value} leave starting ${byId('leave-date').value}.`,
  );
};
async function decideHITL(button, decision) {
  const epoch = state.epoch;
  const panel = button.closest('.panel-card');
  const buttons = panel.querySelectorAll('button');
  buttons.forEach((b) => (b.disabled = true));
  try {
    const res = await apiFetch('/api/hitl/decide', {
      method: 'POST',
      body: JSON.stringify({
        thread_id: button.dataset.thread,
        comment: panel.querySelector('input').value.trim(),
        decision,
      }),
    });
    if (epoch !== state.epoch) return;
    const record = res.hitl_result.db_result;
    showToast(record ? `Approved · ${record.expense_id || record.request_id}` : 'Request rejected');
    await Promise.all([refreshSnapshot(), loadApprovals()]);
  } catch (err) {
    showToast(err.message);
    buttons.forEach((b) => (b.disabled = false));
  }
}
async function loadApprovals() {
  try {
    const epoch = state.epoch;
    const data = await apiFetch('/api/hitl/pending');
    if (epoch !== state.epoch) return;
    const items = data.items || [];
    const pendingCount = items.filter((i) => i.status === 'PENDING').length;

    const badge = document.getElementById('pending-badge');
    badge.textContent = pendingCount;
    badge.hidden = pendingCount === 0;

    byId('rbac-banner').textContent = data.can_approve
      ? 'Review requests from your team. A colleague must review your own requests.'
      : 'Track your leave requests and expense claims. Switch to a manager or admin profile to review them.';
    const wrap = byId('approvals-list');
    if (!items.length) {
      wrap.innerHTML =
        '<p class="panel-card">No requests yet. New claims and leave requests will appear here.</p>';
      return;
    }
    wrap.innerHTML = items
      .map((item) => {
        const isPending = item.status === 'PENDING';
        const statusCls =
          item.status === 'APPROVED' ? 'b-pass' : item.status === 'REJECTED' ? 'b-blocked' : 'b-pii';
        return `
        <div class="panel-card">
          <div class="panel-header">
            <div>
              <strong>${escapeHtml(item.requested_by_name)}</strong>
              <small>${escapeHtml(item.employee_id)} · ${escapeHtml(item.payload.approver_role_required === 'admin' ? 'Admin review' : 'Manager review')}</small>
            </div>
            <span class="meta-badge ${statusCls}">${escapeHtml(titleCase(item.status))}</span>
          </div>
          <p>${escapeHtml(requestSummary(item.payload))}</p>
          ${decisionTrack(item)}
          ${
            isPending
              ? item.can_decide
                ? `<div class="hitl-actions">
                    <input class="review-note" maxlength="500" aria-label="Reviewer note" placeholder="Reviewer note (optional)">
                    <button class="btn-approve" data-thread="${escapeHtml(item.thread_id)}" onclick="decideHITL(this, 'approve')">Approve</button>
                    <button class="btn-reject" data-thread="${escapeHtml(item.thread_id)}" onclick="decideHITL(this, 'reject')">Reject</button>
                  </div>`
                : `<div class="hitl-note">Awaiting review by ${item.payload.approver_role_required === 'admin' ? 'an admin' : 'a manager or admin'}.</div>`
              : `<div class="app-sub">Decided by <strong>${escapeHtml(item.decided_by || '-')}</strong> at ${escapeHtml(new Date(item.decided_at).toLocaleString('en-GB', { dateStyle: 'medium', timeStyle: 'short' }))}</div>
                 <p>${escapeHtml(item.decision_comment)}</p>`
          }
        </div>`;
      })
      .join('');
  } catch (e) {
    console.error(e);
    document.getElementById('approvals-list').textContent =
      'Approvals could not be loaded. Check permissions or refresh.';
  }
}
function table(headers, rows) {
  if (!rows.length) return '<p>No records yet.</p>';
  return `<table><thead><tr>${headers.map((h) => `<th>${escapeHtml(h)}</th>`).join('')}</tr></thead><tbody>${rows.map((row) => `<tr>${row.map((v) => `<td>${escapeHtml(v)}</td>`).join('')}</tr>`).join('')}</tbody></table>`;
}
async function loadObservability() {
  const epoch = state.epoch;
  if (state.user.role === 'employee') return;
  try {
    const [obs, audit] = await Promise.all([
      apiFetch('/api/admin/observability'),
      apiFetch('/api/admin/audit-logs'),
    ]);
    if (epoch !== state.epoch) return;
    const k = obs.kpis;
    byId('kpi-grid').innerHTML = [
      ['Requests', k.total_traces],
      ['Avg. latency', k.avg_latency_ms + ' ms'],
      ['Tokens', k.total_tokens],
      ['Blocked', k.blocked_injections],
      ['Masked', k.pii_redactions],
      ['Pending', k.pending_approvals],
    ]
      .map(([label, val]) => `<div><small>${label}</small><strong>${escapeHtml(val)}</strong></div>`)
      .join('');
    const ev = obs.latest_eval;
    byId('eval-summary-box').innerHTML = !ev
      ? '<p>No checks run yet.</p>'
      : `<details><summary>${ev.passed_cases}/${ev.total_cases} cases passed · ${ev.routing_accuracy}% routing accuracy · ${escapeHtml(ev.model)}</summary><div class="table-wrap">${table(
          ['Case', 'Result', 'Teams', 'Judge', 'Notes'],
          ev.details.map((d) => [
            d.category,
            d.passed ? 'Pass' : 'Fail',
            d.actual_agents.join(', '),
            d.groundedness_score ?? '—',
            d.judge_reason,
          ]),
        )}</div></details>`;
    byId('traces-table-wrap').innerHTML =
      obs.recent_traces
        .map(
          (t) =>
            `<details class="trace"><summary>${escapeHtml(t.query || 'Blocked request')} · ${Number(t.total_latency_ms)} ms</summary>
      <small>${escapeHtml(t.user_email)} · ${escapeHtml(t.model)} · ${escapeHtml(t.guardrail_status)} · ${Number(t.prompt_tokens) + Number(t.completion_tokens)} tokens</small>
      ${workflow(t.spans, { duration: t.total_latency_ms })}
      <small>${escapeHtml(t.trace_id)}</small></details>`,
        )
        .join('') || '<p>No questions yet.</p>';
    byId('audit-table-wrap').innerHTML = table(
      ['Timestamp', 'Reviewer', 'Role', 'Action', 'Resource', 'Status'],
      audit.logs.map((a) => [a.timestamp, a.actor_email, a.actor_role, a.action, a.resource, a.status]),
    );
  } catch (err) {
    showToast(err.message);
  }
}
async function runGoldenEvals() {
  const btn = byId('run-evals-btn');
  btn.disabled = true;
  btn.textContent = 'Running checks…';
  try {
    await apiFetch('/api/evals/run?limit=15', { method: 'POST' });
    await loadObservability();
  } catch (err) {
    showToast(err.message);
  } finally {
    btn.disabled = false;
    btn.textContent = 'Run 15 local checks';
  }
}
async function loadKBDocs() {
  try {
    const { documents } = await apiFetch('/api/kb/docs');
    byId('kb-docs-list').innerHTML = documents
      .map(
        (d) =>
          `<details><summary>${escapeHtml(d.title)} · ${escapeHtml(d.department)}</summary>${d.sections.map((s) => `<button class="link" data-dept="${escapeHtml(d.department)}">${escapeHtml(s)}</button>`).join('')}</details>`,
      )
      .join('');
    byId('kb-docs-list')
      .querySelectorAll('button')
      .forEach(
        (btn) =>
          (btn.onclick = () => {
            byId('kb-query').value = btn.textContent;
            byId('kb-dept').value = btn.dataset.dept;
            runKBSearch();
          }),
      );
  } catch (err) {
    showToast(err.message);
  }
}
async function runKBSearch() {
  const params = new URLSearchParams({ q: byId('kb-query').value.trim(), department: byId('kb-dept').value });
  try {
    const data = await apiFetch('/api/kb/search?' + params);
    byId('kb-results').innerHTML =
      data.results.map(sourceArticle).join('') || '<p>No sections found in this team.</p>';
    byId('kb-query').scrollIntoView({ block: 'center' });
  } catch (err) {
    showToast(err.message);
  }
}
async function uploadKBDoc(event) {
  event.preventDefault();
  const payload = {
    filename: byId('doc-filename').value,
    title: byId('doc-title').value,
    department: byId('doc-dept').value,
    content: byId('doc-content').value,
  };
  try {
    await apiFetch('/api/kb/upload', { method: 'POST', body: JSON.stringify(payload) });
    byId('upload').close();
    event.target.reset();
    await loadKBDocs();
    showToast('Policy saved');
  } catch (err) {
    byId('upload').close();
    showToast(err.message);
  }
}
async function loadMCPTools() {
  try {
    const { tools } = await apiFetch('/api/admin/mcp-tools');
    byId('mcp-tools-wrap').innerHTML = table(
      ['Tool', 'Team', 'Access', 'Description'],
      tools.map((t) => [t.name, t.domain, t.access, t.description]),
    );
  } catch (err) {
    showToast(err.message);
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
    state.selectedProvider === 'local'
      ? 'Checked locally against the expense policy.'
      : 'Submitting sends your claim to ' + state.selectedModel + '.';
  expenseDialog.showModal();
  updateExpense();
}

function updateExpense() {
  const version = ++previewVersion;
  clearTimeout(previewTimer);
  expensePreview.classList.remove('above-limit');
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
      const ratio = Math.round((100 * amount) / limit);
      expensePreview.classList.toggle('above-limit', admin);
      expensePreview.innerHTML = `
        <div class="expense-line"><strong>${inr.format(amount)}</strong><span>Standard limit ${inr.format(limit)}</span></div>
        <meter min="0" max="${limit}" value="${Math.min(amount, limit)}" aria-label="Amount relative to standard limit"></meter>
        <div class="expense-line"><span>${ratio}% of limit</span>
        <b>${amount > limit ? inr.format(amount - limit) + ' over' : inr.format(limit - amount) + ' remaining'}</b></div>
        <p class="${admin ? 'review-admin' : 'review-manager'}">${admin ? 'Admin review required' : 'Manager approval required'}</p>
        <small>${amount > 10000 ? 'High-value claim · Itemized receipt required by policy.' : 'Preview only. No ledger entry until approval.'}</small>`;
      const ownReview = admin && state.user.role === 'admin';
      if (ownReview)
        expensePreview.querySelector('small').textContent = 'Switch to an employee to request admin review.';
      expenseSend.disabled = ownReview;
    } catch (err) {
      if (version === previewVersion) expensePreview.textContent = err.message;
    }
  }, 150);
}

expenseForm.addEventListener('input', updateExpense);
expenseForm.addEventListener('submit', (event) => {
  event.preventDefault();
  if (expenseSend.disabled || state.busy) return;
  expenseDialog.close();
  sendPreset(
    `Submit my ₹${expenseAmount.valueAsNumber.toFixed(2)} ${expenseCategory.value} expense for approval.`,
  );
});
