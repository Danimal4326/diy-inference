// SPDX-License-Identifier: AGPL-3.0-or-later
(() => {
  const csrf = document.querySelector('meta[name="csrf"]').content;
  let uiToken = sessionStorage.getItem('diy-inference-ui-token') || '';
  let lastStatus = null;
  let pending = false;
  let convertPending = false;
  let exporters = [];
  const $ = (id) => document.getElementById(id);
  const esc = (v) => String(v ?? '').replace(/[&<>"']/g, c => ({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));
  const fmt = (n) => Number(n || 0).toLocaleString();
  const bytes = (n) => {
    n = Number(n || 0);
    if (n >= 1 << 30) return (n / (1 << 30)).toFixed(1) + ' GiB';
    if (n >= 1 << 20) return (n / (1 << 20)).toFixed(0) + ' MiB';
    return fmt(n) + ' B';
  };
  const when = (s) => {
    const d = new Date((s || 0) * 1000);
    return Number.isNaN(d.getTime()) ? 'unknown' : d.toLocaleString();
  };

  const mode = () => {
    const saved = localStorage.getItem('diy-inference-mode');
    return ['auto', 'light', 'dark'].includes(saved) ? saved : 'auto';
  };
  const darkQuery = window.matchMedia ? window.matchMedia('(prefers-color-scheme: dark)') : null;
  const applyMode = () => {
    const m = mode();
    const resolved = m === 'auto' ? (darkQuery && darkQuery.matches ? 'dark' : 'light') : m;
    document.documentElement.dataset.mode = resolved;
    const btn = $('mode');
    const label = m[0].toUpperCase() + m.slice(1);
    btn.textContent = label;
    btn.title = 'Color theme: ' + label;
    btn.setAttribute('aria-label', 'Color theme: ' + label);
  };
  $('mode').onclick = () => {
    const next = mode() === 'auto' ? 'light' : mode() === 'light' ? 'dark' : 'auto';
    localStorage.setItem('diy-inference-mode', next);
    applyMode();
  };
  if (darkQuery) {
    if (darkQuery.addEventListener) darkQuery.addEventListener('change', applyMode);
    else if (darkQuery.addListener) darkQuery.addListener(applyMode);
  }
  applyMode();

  const views = ['overview', 'activity', 'models', 'system'];
  const viewFromHash = () => {
    const view = (location.hash || '').replace(/^#/, '');
    return views.includes(view) ? view : 'overview';
  };
  const showView = (view) => {
    views.forEach(v => { $('view-' + v).hidden = v !== view; });
    document.querySelectorAll('nav.tabs a').forEach(a => {
      const selected = a.dataset.view === view;
      if (selected) {
        a.setAttribute('aria-current', 'page');
        a.setAttribute('aria-selected', 'true');
      } else {
        a.removeAttribute('aria-current');
        a.setAttribute('aria-selected', 'false');
      }
    });
  };
  document.querySelectorAll('nav.tabs a').forEach(a => {
    a.onclick = (e) => {
      e.preventDefault();
      const view = a.dataset.view;
      if (viewFromHash() === view) showView(view);
      else location.hash = view;
    };
  });
  window.addEventListener('hashchange', () => showView(viewFromHash()));
  showView(viewFromHash());

  const cards = (el, items) => {
    el.innerHTML = items.map(([k, v, cls]) => `<div class="card"><div class="k">${esc(k)}</div><div class="v ${esc(cls || '')}">${esc(v)}</div></div>`).join('');
  };
  const kindNames = {
    infer: 'inference',
    faces: 'face detection',
    'face-embed': 'face embedding',
    plates: 'plate reading',
    'plate-fusion': 'plate fusion',
  };
  const feed = (el, rows, empty = 'No inference requests yet.') => {
    if (!Array.isArray(rows) || !rows.length) {
      el.innerHTML = `<li><span class="muted">${esc(empty)}</span></li>`;
      return;
    }
    el.innerHTML = rows.map(r => {
      const labels = Array.isArray(r.labels) ? r.labels : [];
      const kindName = kindNames[r.kind] || 'inference';
      const title = labels.length ? labels.map(esc).join(', ')
        : esc(r.error ? kindName + ' error'
          : (r.kind && r.kind !== 'infer' ? kindName : 'no detections'));
      return `<li><div><b>${title}</b>${r.error ? `<div class="watch">${esc(r.error)}</div>` : ''}</div>` +
        `<small>${esc(when(r.at))} · ${esc(r.ms)} ms</small></li>`;
    }).join('');
  };

  function baseName(path) {
    const text = String(path || '');
    return text.split(/[\\/]/).pop() || text;
  }
  function providerLabel(device) {
    const raw = String(device || '');
    const known = {
      CPUExecutionProvider: 'CPU',
      CUDAExecutionProvider: 'CUDA',
      CoreMLExecutionProvider: 'Core ML',
      DmlExecutionProvider: 'DirectML',
      TensorrtExecutionProvider: 'TensorRT',
      OpenVINOExecutionProvider: 'OpenVINO',
      RKNN: 'RKNN NPU',
    };
    return known[raw] || raw.replace(/ExecutionProvider$/, '') || 'unknown';
  }
  function bindLabel(host, port) {
    const h = String(host || '');
    const shown = h.includes(':') && !h.startsWith('[') ? '[' + h + ']' : h;
    return shown + ':' + port;
  }
  function converterLabel(ci) {
    const state = (ci && ci.state) || 'unknown';
    return state === 'running' && ci.heartbeat === false ? 'running (no heartbeat)' : state;
  }
  function converterSummary(ci) {
    const label = converterLabel(ci);
    return ci && ci.reason ? label + ': ' + ci.reason : label;
  }
  function converterClass(ci) {
    const state = (ci && ci.state) || '';
    if (state === 'running') return ci.heartbeat === false ? 'warn' : 'ok';
    if (state === 'misconfigured') return 'bad';
    if (state === 'stopped') return 'warn';
    return 'idle';
  }
  function syncControls() {
    const controls = (lastStatus && lastStatus.controls) || {};
    $('restart').disabled = pending || !controls.restart;
    $('reboot').disabled = pending || !controls.reboot;
  }

  function renderBackends(s) {
    const face = s.face || {};
    const lpr = s.lpr || {};
    const ci = s.converter_info || {};
    const faceOk = !!face.available;
    const lprOk = !!lpr.available;
    const provider = providerLabel(s.device);
    cards($('backends'), [
      ['Detector', baseName(s.model) + ' on ' + provider],
      ['Face', faceOk ? 'ready' : 'unavailable', faceOk ? 'ok' : 'bad'],
      ['LPR', lprOk ? 'ready' : 'unavailable', lprOk ? 'ok' : 'bad'],
      ['Converter', converterLabel(ci), converterClass(ci)],
    ]);
    const notes = [];
    if (face.model_dir) notes.push('Face models: ' + face.model_dir);
    if (face.error) notes.push('Face error: ' + face.error);
    if (lpr.error) notes.push('LPR error: ' + lpr.error);
    if (ci.reason) notes.push('Converter: ' + ci.reason);
    if (ci.jobs_error) notes.push('Jobs: ' + ci.jobs_error);
    $('backend-note').textContent = notes.join(' · ');
    const pill = $('converter-state');
    pill.className = 'pill ' + converterClass(ci);
    pill.textContent = converterLabel(ci);
    $('converter-reason').textContent = ci.state === 'running'
      ? (ci.heartbeat ? 'Heartbeat active.' : 'Converter process is running; no heartbeat yet.')
      : (ci.reason || 'Converter state is unknown.');
  }

  function renderJobs(jobs) {
    const rows = Array.isArray(jobs) ? jobs : [];
    $('jobs-count').textContent = rows.length ? `${rows.length} recent` : '';
    if (!rows.length) {
      $('jobs').innerHTML = '<li><span class="muted">No conversion jobs yet.</span></li>';
      return;
    }
    const stateClass = (st) => st === 'done' ? 'ok' : st === 'failed' ? 'bad'
      : st === 'running' ? 'warn' : 'idle';
    $('jobs').innerHTML = rows.map(j => {
      const state = j.state || 'queued';
      const active = state === 'queued' || state === 'running';
      const pct = Math.max(0, Math.min(100, Math.round(Number(j.progress || 0) * 100)));
      const logs = Array.isArray(j.log) && j.log.length;
      const cancel = active
        ? `<button class="btn" type="button" data-job-cancel="${esc(j.id)}"${convertPending || j.cancel_requested ? ' disabled' : ''}>${j.cancel_requested ? 'Cancelling...' : 'Cancel'}</button>`
        : '';
      const retry = (state === 'failed' || state === 'cancelled')
        ? `<button class="btn" type="button" data-job-retry="${esc(j.id)}"${convertPending ? ' disabled' : ''}>Retry</button>`
        : '';
      const model = j.model_id ? `<div class="watch">Installed as ${esc(j.model_id)}</div>` : '';
      const error = j.error ? `<div class="watch bad-text">${esc(j.error)}</div>` : '';
      const hint = j.hint ? `<p class="note">${esc(j.hint)}</p>` : '';
      const log = logs
        ? `<details><summary>Log (${j.log.length} lines)</summary><pre class="log">${esc(j.log.join('\n'))}</pre></details>`
        : '';
      return `<li class="job" data-job="${esc(j.id)}">` +
        `<div class="job-head"><div><b>${esc(j.name || j.exporter || 'conversion')}</b>` +
        `<div class="watch">${esc(j.id)}${j.step ? ' · ' + esc(j.step) : ''}</div></div>` +
        `<span class="pill ${stateClass(state)}">${esc(state)}</span></div>` +
        `<div class="progress"><span style="width:${pct}%"></span></div>` +
        `<div class="watch">${pct}% complete</div>${model}${error}${hint}${log}` +
        (cancel || retry ? `<div class="actions">${cancel}${retry}</div>` : '') +
        '</li>';
    }).join('');
    $('jobs').querySelectorAll('[data-job-cancel]').forEach(b => {
      b.onclick = () => cancelJob(b.dataset.jobCancel);
    });
    $('jobs').querySelectorAll('[data-job-retry]').forEach(b => {
      b.onclick = () => retryJob(b.dataset.jobRetry);
    });
  }

  function renderStatus(s) {
    const inf = s.inference || {};
    const host = s.host || {};
    const ci = s.converter_info || {};
    const provider = providerLabel(s.device);
    $('status').innerHTML = `<span class="pill ok">online · ${esc(provider)}</span>`;
    $('uptime').textContent = `${fmt(inf.uptime_s)} s uptime`;
    cards($('cards'), [
      ['Requests', fmt(inf.requests)],
      ['Errors', fmt(inf.errors), inf.errors ? 'bad' : ''],
      ['Average latency', (inf.avg_ms || 0) + ' ms'],
      ['Last latency', (inf.last_ms || 0) + ' ms'],
      ['CPU load (1 min)', Number(host.load1 || 0).toFixed(2) + ' on ' + fmt(host.cpus || 0) + ' CPUs'],
      ['Memory', bytes(host.used_bytes) + ' / ' + bytes(host.total_bytes)],
    ]);
    cards($('system'), [
      ['Model', baseName(s.model)],
      ['Device', provider],
      ['Converter', converterSummary(ci), converterClass(ci)],
      ['Bind', bindLabel(s.bind, s.port)],
      ['PID', s.pid],
      ['Version', s.version],
      ['Disk used', bytes(host.disk_used_bytes) + ' / ' + bytes(host.disk_total_bytes)],
    ]);
    $('about-model').textContent = baseName(s.model);
    $('about-model').title = s.model;
    renderBackends(s);
    renderJobs(ci.jobs || []);
    $('labels').innerHTML = (inf.labels || []).map(([name, n]) => `<span class="label">${esc(name)}<span>${fmt(n)}</span></span>`).join('') || '<span class="muted">None yet.</span>';
    feed($('recent'), (inf.recent || []).slice(0, 6));
  }

  async function fetchJson(url) {
    const r = await fetch(url, {cache: 'no-store'});
    let body = null;
    try { body = await r.json(); } catch (e) { body = null; }
    if (!r.ok) throw new Error((body && body.error) || ('HTTP ' + r.status));
    if (!body || typeof body !== 'object') throw new Error('invalid response');
    return body;
  }

  async function refreshStatus() {
    let s;
    try { s = await fetchJson('/api/status'); }
    catch (e) {
      lastStatus = null;
      $('status').innerHTML = '<span class="pill bad">unreachable</span>';
      syncControls();
      return;
    }
    lastStatus = s;
    renderStatus(s);
    syncControls();
  }

  async function refreshActivity() {
    try {
      const data = await fetchJson('/api/activity');
      if (!Array.isArray(data.events)) throw new Error('invalid activity response');
      feed($('activity'), data.events);
      $('activity-count').textContent = data.events.length >= 50 ? 'Last 50 requests' : `${data.events.length} recent requests`;
    } catch (e) {
      $('activity').innerHTML = `<li><span class="muted">Activity unavailable: ${esc(e.message || 'request failed')}</span></li>`;
    }
  }

  async function refresh() {
    await Promise.all([refreshStatus(), refreshActivity()]);
  }

  async function postAction(path, body) {
    const send = () => fetch(path, {
      method: 'POST',
      headers: {'Content-Type': 'application/json', 'X-CSRF-Token': csrf,
                ...(uiToken ? {'X-UI-Token': uiToken} : {})},
      body: JSON.stringify(body),
    });
    let r = await send();
    if (r.status === 401) {
      const entered = prompt('Inference access token');
      if (!entered || !entered.trim()) return {ok: false, status: 401, body: {error: 'access token required'}};
      uiToken = entered.trim();
      sessionStorage.setItem('diy-inference-ui-token', uiToken);
      r = await send();
    }
    let data = {};
    try { data = await r.json(); } catch (e) { data = {}; }
    return {ok: r.ok, status: r.status, body: data};
  }

  async function act(action) {
    if (pending) return;
    if (action === 'restart' && !confirm('Restart the diy-inference service? It exits and the service manager starts it again.')) return;
    if (action === 'reboot' && !confirm('Reboot the host running diy-inference?')) return;
    pending = true;
    syncControls();
    $('result').textContent = '';
    try {
      const res = await postAction('/api/control', {action, confirm: action === 'reboot' ? 'reboot' : ''});
      const body = res.body || {};
      $('result').textContent = body.message || body.error || ('HTTP ' + res.status);
      if (res.ok) lastStatus = null;
    } catch (e) {
      $('result').textContent = 'Control request failed: ' + (e.message || 'network error');
    } finally {
      pending = false;
      syncControls();
    }
  }

  function currentJobs() {
    return (lastStatus && lastStatus.converter_info && lastStatus.converter_info.jobs) || [];
  }

  async function convertAction(path, body, okText) {
    if (convertPending) return;
    convertPending = true;
    $('start-job').disabled = true;
    renderJobs(currentJobs());
    $('convert-result').textContent = '';
    try {
      const res = await postAction(path, body);
      const data = res.body || {};
      $('convert-result').textContent = res.ok ? (data.message || okText || 'Done')
        : (data.error || ('HTTP ' + res.status));
      if (res.ok) await refreshStatus();
    } catch (e) {
      $('convert-result').textContent = 'Conversion request failed: ' + (e.message || 'network error');
    } finally {
      convertPending = false;
      $('start-job').disabled = !exporters.length;
      renderJobs(currentJobs());
    }
  }

  function queueConversion(exporter, ack, message) {
    return convertAction('/api/convert', {exporter, ack: !!ack}, message);
  }

  function retryJob(id) {
    const job = currentJobs().find(j => j.id === id);
    if (!job) {
      $('convert-result').textContent = 'That job is no longer listed.';
      return;
    }
    queueConversion(job.exporter, !!job.ack, 'Retry queued.');
  }

  function cancelJob(id) {
    if (!confirm('Cancel this conversion job?')) return;
    convertAction('/api/convert/cancel', {id}, 'Cancellation requested.');
  }

  async function loadExporters() {
    try {
      const data = await fetchJson('/api/convert/exporters');
      exporters = Array.isArray(data.exporters) ? data.exporters : [];
    } catch (e) {
      exporters = [];
      $('convert-result').textContent = 'Exporters unavailable: ' + (e.message || 'request failed');
    }
    const select = $('exporter');
    select.innerHTML = exporters.length
      ? exporters.map(e => `<option value="${esc(e.id)}">${esc(e.name || e.id)}</option>`).join('')
      : '<option value="">No exporters</option>';
    select.disabled = !exporters.length;
    $('start-job').disabled = !exporters.length || convertPending;
  }

  $('start-job').onclick = () => {
    if (convertPending || !exporters.length) return;
    const ex = exporters.find(e => e.id === $('exporter').value);
    if (!ex) return;
    let ack = false;
    if (ex.needs_ack) {
      if (!confirm((ex.ack_text || 'This exporter has a licence note.') + '\n\nQueue this conversion?')) return;
      ack = true;
    }
    queueConversion(ex.id, ack, 'Conversion queued.');
  };
  $('restart').onclick = () => act('restart');
  $('reboot').onclick = () => act('reboot');

  syncControls();
  refresh();
  loadExporters();
  setInterval(refresh, 5000);
})();
