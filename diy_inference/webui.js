// SPDX-License-Identifier: AGPL-3.0-or-later
(() => {
  const csrf = document.querySelector('meta[name="csrf"]').content;
  let uiToken = sessionStorage.getItem('diy-inference-ui-token') || '';
  const $ = (id) => document.getElementById(id);
  const esc = (v) => String(v ?? '').replace(/[&<>"]/g, c => ({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;'}[c]));
  const fmt = (n) => Number(n || 0).toLocaleString();
  const bytes = (n) => {
    n = Number(n || 0);
    if (n >= 1 << 30) return (n / (1 << 30)).toFixed(1) + ' GiB';
    if (n >= 1 << 20) return (n / (1 << 20)).toFixed(0) + ' MiB';
    return fmt(n) + ' B';
  };
  const when = (s) => new Date((s || 0) * 1000).toLocaleTimeString();

  const mode = () => localStorage.getItem('diy-inference-mode') || 'auto';
  const setMode = (m) => {
    localStorage.setItem('diy-inference-mode', m);
    document.documentElement.dataset.mode = m === 'auto' ? (matchMedia('(prefers-color-scheme: dark)').matches ? 'dark' : 'light') : m;
    $('mode').textContent = m[0].toUpperCase() + m.slice(1);
  };
  $('mode').onclick = () => setMode(mode() === 'auto' ? (document.documentElement.dataset.mode === 'dark' ? 'light' : 'dark') : 'auto');
  setMode(mode());

  document.querySelectorAll('nav.tabs a').forEach(a => a.onclick = (e) => {
    e.preventDefault();
    const view = a.dataset.view;
    document.querySelectorAll('nav.tabs a').forEach(x => x.removeAttribute('aria-current'));
    a.setAttribute('aria-current', 'page');
    ['overview','activity','system'].forEach(v => $('view-' + v).hidden = v !== view);
  });

  const cards = (el, items) => {
    el.innerHTML = items.map(([k, v, cls]) => `<div class="card"><div class="k">${esc(k)}</div><div class="v ${cls || ''}">${esc(v)}</div></div>`).join('');
  };
  const feed = (el, rows) => {
    if (!rows || !rows.length) { el.innerHTML = '<li><span class="muted">No inference requests yet.</span></li>'; return; }
    el.innerHTML = rows.map(r => `<li><div><b>${r.labels.length ? r.labels.map(esc).join(', ') : (r.error ? 'error' : 'no detections')}</b>${r.error ? `<div class="watch">${esc(r.error)}</div>` : ''}</div><small>${when(r.at)} · ${r.ms} ms</small></li>`).join('');
  };

  async function refresh() {
    try {
      const r = await fetch('/api/status', {cache: 'no-store'});
      if (!r.ok) throw new Error('status ' + r.status);
      const s = await r.json();
      const inf = s.inference || {};
      $('status').innerHTML = `<span class="pill ok">online · ${esc(s.device)}</span>`;
      $('uptime').textContent = `${fmt(inf.uptime_s)} s uptime`;
      cards($('cards'), [
        ['Requests', fmt(inf.requests)],
        ['Errors', fmt(inf.errors), inf.errors ? 'bad' : ''],
        ['Average', (inf.avg_ms || 0) + ' ms'],
        ['Last', (inf.last_ms || 0) + ' ms'],
        ['CPU load', (s.host.load1 || 0) + ' / ' + s.host.cpus],
        ['Memory', bytes(s.host.used_bytes) + ' / ' + bytes(s.host.total_bytes)],
      ]);
      cards($('system'), [
        ['Model', s.model],
        ['Device', s.device],
        ['Converter', s.converter ? 'running' : 'off'],
        ['Bind', s.bind + ':' + s.port],
        ['PID', s.pid],
        ['Version', s.version],
        ['Disk used', bytes(s.host.disk_used_bytes) + ' / ' + bytes(s.host.disk_total_bytes)],
      ]);
      $('about-model').textContent = s.model;
      $('reboot').disabled = !(s.controls && s.controls.reboot);
      $('labels').innerHTML = (inf.labels || []).map(([name, n]) => `<span class="label">${esc(name)}<span>${fmt(n)}</span></span>`).join('') || '<span class="muted">None yet.</span>';
      feed($('recent'), (inf.recent || []).slice(0, 6));
      feed($('activity'), (await (await fetch('/api/activity', {cache: 'no-store'})).json()).events || []);
    } catch (e) {
      $('status').innerHTML = `<span class="pill bad">unreachable</span>`;
    }
  }

  async function act(action) {
    if (action === 'reboot' && !confirm('Reboot the host running diy-inference?')) return;
    const send = async () => fetch('/api/control', {
      method: 'POST',
      headers: {'Content-Type': 'application/json', 'X-CSRF-Token': csrf,
                ...(uiToken ? {'X-UI-Token': uiToken} : {})},
      body: JSON.stringify({action, confirm: action === 'reboot' ? 'reboot' : ''}),
    });
    let r = await send();
    if (r.status === 401) {
      const entered = prompt('Inference access token');
      if (entered) {
        uiToken = entered.trim();
        sessionStorage.setItem('diy-inference-ui-token', uiToken);
        r = await send();
      }
    }
    const body = await r.json().catch(() => ({}));
    $('result').textContent = body.message || body.error || ('HTTP ' + r.status);
  }
  $('restart').onclick = () => act('restart');
  $('reboot').onclick = () => act('reboot');

  refresh();
  setInterval(refresh, 5000);
})();
