const pg = document.getElementById('pg');
const app = document.getElementById('app');
const dark = document.getElementById('dark');

const savedTheme = (() => { try { return localStorage.getItem('ipam-theme'); } catch { return null; } })();
dark.checked = savedTheme !== 'light';
document.documentElement.classList.toggle('light', !dark.checked);
dark.addEventListener('change', () => {
  const light = !dark.checked;
  document.documentElement.classList.toggle('light', light);
  try { localStorage.setItem('ipam-theme', light ? 'light' : 'dark'); } catch {}
});

document.addEventListener('click', e => {
  if (!e.target.closest('.col-picker, .refresh-picker')) {
    document.querySelectorAll('.col-picker[open], .refresh-picker[open]').forEach(d => d.removeAttribute('open'));
  }
});
document.addEventListener('keydown', e => {
  if (e.key === 'Escape') {
    document.querySelectorAll('.col-picker[open], .refresh-picker[open]').forEach(d => d.removeAttribute('open'));
  }
});

const SVG_NS = 'http://www.w3.org/2000/svg';
const SVG_TAGS = new Set(['svg', 'g', 'path', 'circle', 'ellipse', 'rect', 'line', 'polyline', 'polygon', 'text']);
const h = (t, a = {}, ...k) => {
  const e = SVG_TAGS.has(t) ? document.createElementNS(SVG_NS, t) : document.createElement(t);
  for (const [x, v] of Object.entries(a)) {
    if (x.startsWith('on')) { if (v) e.addEventListener(x.slice(2), v); }
    else if (x === 'class') { if (v) e.setAttribute('class', v); }
    else if (v !== false && v != null) e.setAttribute(x, v === true ? '' : v);
  }
  for (const c of k.flat()) if (c != null && c !== false) e.append(c.nodeType ? c : document.createTextNode(c));
  return e;
};

async function api(path, opts = {}) {
  const r = await fetch('/api' + path, { headers: { 'Content-Type': 'application/json' }, ...opts, body: opts.body ? JSON.stringify(opts.body) : undefined });
  if (r.status === 401) {
    location.href = '/login';
    throw new Error('authentication required');
  }
  if (r.status === 204) return null;
  const j = await r.json().catch(() => ({}));
  if (!r.ok) throw new Error(typeof j.detail === 'string' ? j.detail : (j.detail || []).map(d => d.msg).join('; ') || r.statusText);
  return j;
}

const ago = s => {
  if (!s) return 'never';
  const m = Math.max(0, Math.round((Date.now() - new Date(s)) / 6e4));
  if (m < 1) return 'just now';
  if (m < 60) return `${m} min ago`;
  if (m < 1440) return `${Math.round(m / 60)} h ago`;
  const d = Math.round(m / 1440);
  return `${d} day${d === 1 ? '' : 's'} ago`;
};
const fmt = n => Number(n).toLocaleString('en-US');

const toast = m => {
  const t = document.getElementById('toast');
  t.textContent = m;
  t.style.display = 'block';
  clearTimeout(toast.t);
  toast.t = setTimeout(() => { t.style.display = 'none'; }, 4500);
};

const render = (...n) => app.replaceChildren(...n);
const go = hash => { if (location.hash === hash) route(); else location.hash = hash; };
const ipKey = ip => ip.split('.').reduce((a, o) => a * 256 + Number(o), 0);
const isStale = s => !s || (Date.now() - new Date(s)) > 30 * 864e5;
const parseDeviceId = v => { const m = /#(\d+)\s*$/.exec((v || '').trim()); return m ? +m[1] : null; };

const sorts = {};
function sortHeader(tableKey, key, label, width) {
  const st = sorts[tableKey];
  const dir = st?.key === key ? st.dir : null;
  return {
    label, width, sort: dir,
    onSort: () => {
      if (st?.key === key) st.dir = st.dir === 'asc' ? 'desc' : 'asc';
      else sorts[tableKey] = { key, dir: 'asc' };
      route();
    },
  };
}
function sortRows(tableKey, rows, getters) {
  const st = sorts[tableKey];
  const get = st && getters[st.key];
  if (!get) return rows;
  const dir = st.dir === 'desc' ? -1 : 1;
  return rows.slice().sort((a, b) => {
    const va = get(a), vb = get(b);
    if (va == null && vb == null) return 0;
    if (va == null) return 1;
    if (vb == null) return -1;
    const cmp = typeof va === 'number' && typeof vb === 'number'
      ? va - vb
      : typeof va === 'string' || typeof vb === 'string'
        ? String(va).localeCompare(String(vb), undefined, { numeric: true, sensitivity: 'base' })
        : va < vb ? -1 : va > vb ? 1 : 0;
    return cmp * dir;
  });
}

function spaceBar(claimed, unclaimed, size, extra = '') {
  const total = Math.max(1, size);
  const free = Math.max(0, size - claimed - unclaimed);
  const seg = (cls, n) => n > 0 ? h('span', { class: 'seg ' + cls, style: `width:${(n / total * 100).toFixed(3)}%` }) : null;
  return h('div', {
    class: 'space-bar ' + extra, role: 'img',
    'aria-label': `${fmt(claimed)} claimed, ${fmt(unclaimed)} unclaimed, ${fmt(free)} free of ${fmt(size)}`,
  }, seg('claimed', claimed), seg('unclaimed', unclaimed), seg('free', free));
}

function statusFor(s) {
  if (!s.scan_enabled) return h('span', { class: 'status muted' }, h('i', { class: 'dot mu' }), 'Scan off');
  if (!s.last_run) return h('span', { class: 'status muted' }, h('i', { class: 'dot mu' }), 'No runs');
  if (!s.last_run.ok) return h('span', { class: 'status', title: s.last_run.error || '' }, h('i', { class: 'dot er' }), 'Scan failed');
  return h('span', { class: 'status' }, h('i', { class: 'dot ok' }), 'OK');
}

function table(headers, rows, opts = {}) {
  const thead = h('thead', {}, h('tr', {}, headers.map(hd => {
    const x = typeof hd === 'string' ? { label: hd } : hd;
    const attrs = { scope: 'col', style: x.width ? `width:${x.width}` : null };
    if (x.onSort) {
      attrs['aria-sort'] = x.sort === 'asc' ? 'ascending' : x.sort === 'desc' ? 'descending' : 'none';
      return h('th', attrs, h('button', {
        type: 'button', class: 'th-sort', 'data-sort': x.sort || '',
        'aria-label': `${x.ariaLabel || 'sort by ' + x.label}${x.sort ? ', ' + x.sort : ''}`,
        onclick: x.onSort,
      }, x.label, h('span', { class: 'sort-mark', 'aria-hidden': 'true' }, x.sort === 'asc' ? '↑' : x.sort === 'desc' ? '↓' : '↕')));
    }
    return h('th', attrs, x.label);
  })));
  const tbody = h('tbody', {}, rows.map((cells, i) => {
    const canClick = !!(opts.onRow && (!opts.clickable || opts.clickable(i)));
    const cls = [canClick ? 'click' : '', opts.activeIndex === i ? 'active' : ''].filter(Boolean).join(' ');
    return h('tr', {
      class: cls || null,
      onclick: canClick ? e => { if (e.target.closest('a,button')) return; opts.onRow(i, e); } : null,
    }, cells.map(c => c && (c.tagName === 'TD' || c.tagName === 'TH') ? c : h('td', {}, c)));
  }));
  return h('div', { class: 'sc' }, h('table', { class: 't' }, thead, tbody));
}

function dialog(title, body, buttons) {
  const errEl = h('div', { class: 'dlg-err', hidden: true });
  const d = h('dialog', {}, h('form', { class: 'dlg', onsubmit: e => e.preventDefault() },
    h('h2', {}, title),
    h('div', { class: 'fields' }, body),
    errEl,
    h('div', { class: 'actions' }, buttons.map(([label, fn, cls = 'btn2']) => h('button', {
      type: 'button', class: cls,
      onclick: async () => {
        errEl.hidden = true;
        try { if (fn) await fn(); d.close(); }
        catch (e) { errEl.textContent = e.message; errEl.hidden = false; }
      },
    }, label)))));
  d.addEventListener('close', () => d.remove());
  pg.append(d);
  d.showModal();
  return d;
}

/* ---------- subnet dialog ---------- */
function subnetDialog(s) {
  const cidr = h('input', { value: s?.cidr || '', placeholder: '192.168.1.0/24' });
  const name = h('input', { value: s?.name || '' });
  const iface = h('input', { value: s?.interface || '', placeholder: 'eth0' });
  const mode = h('select', {}, ['l2', 'routed'].map(m => h('option', { value: m, selected: s?.mode === m }, m === 'l2' ? 'l2 (same network, arp-scan)' : 'routed (ping sweep, no MACs)')));
  const excl = h('input', { value: (s?.exclude || []).join(', '), placeholder: '192.168.1.1, 192.168.1.2' });
  const scan = h('input', { type: 'checkbox', checked: s ? s.scan_enabled : true });
  const interval = h('input', { type: 'number', min: 1, step: 1, value: s ? (s.scan_interval_minutes ?? 5) : 5 });
  const notes = h('textarea', { rows: 2 }, s?.notes || '');
  const body = h('div', {},
    h('div', { class: 'grid2' }, h('label', {}, 'CIDR', cidr), h('label', {}, 'Name', name)),
    h('div', { class: 'grid2' }, h('label', {}, 'Interface (scanner)', iface), h('label', {}, 'Mode', mode)),
    h('label', {}, 'Excluded IPs', excl),
    h('div', { class: 'grid2' }, h('label', { class: 'chk' }, scan, 'Scan this subnet'), h('label', {}, 'Scan every (minutes)', interval)),
    h('label', {}, 'Notes', notes));
  const buttons = [];
  if (s) buttons.push(['Delete', async () => {
    if (!confirm('Delete this subnet?')) return;
    await api('/subnets/' + s.id, { method: 'DELETE' });
    location.hash = '#/';
  }, 'btn2 danger left']);
  buttons.push(['Cancel', null, 'btn2']);
  buttons.push([s ? 'Save' : 'Add subnet', async () => {
    if (!cidr.value.trim()) throw new Error('CIDR is required');
    if (!name.value.trim()) throw new Error('Name is required');
    const mins = Number(interval.value);
    if (!Number.isInteger(mins) || mins < 1) throw new Error('Scan interval must be a whole number of minutes (1 or more)');
    const payload = {
      cidr: cidr.value.trim(), name: name.value.trim(), interface: iface.value.trim(), mode: mode.value,
      notes: notes.value, scan_enabled: scan.checked, scan_interval_minutes: mins,
      exclude: excl.value.split(/[\s,]+/).filter(Boolean),
    };
    if (s) { await api('/subnets/' + s.id, { method: 'PUT', body: payload }); await route(); }
    else { const n = await api('/subnets', { method: 'POST', body: payload }); location.hash = '#/subnet/' + n.id; }
  }, 'btn']);
  dialog(s ? 'Edit subnet' : 'Add subnet', body, buttons);
}

/* ---------- subnets ---------- */
async function subnetsView() {
  const subs = await api('/subnets');
  const lists = await Promise.all(subs.map(s => api(`/subnets/${s.id}/unclaimed`).catch(() => [])));
  const enriched = subs.map((s, i) => ({ ...s, unclaimed: lists[i].length }));
  const totalSize = enriched.reduce((a, s) => a + s.size, 0);
  const totalClaimed = enriched.reduce((a, s) => a + s.claimed, 0);
  const totalUnclaimed = enriched.reduce((a, s) => a + s.unclaimed, 0);
  const totalFree = Math.max(0, totalSize - totalClaimed - totalUnclaimed);
  const lastScan = enriched.map(s => s.last_run && s.last_run.started_at).filter(Boolean).sort().pop();
  const n = enriched.length;

  const head = h('div', { class: 'page-head' },
    h('div', {},
      h('h1', {}, 'Subnets'),
      h('p', { class: 'page-sub' }, `${n} subnet${n === 1 ? '' : 's'} · ${fmt(totalClaimed)} claimed · ${fmt(totalUnclaimed)} unclaimed`)),
    h('div', { class: 'page-actions' }, h('button', { class: 'btn', onclick: () => subnetDialog() }, 'Add subnet')));

  const overview = h('div', { class: 'overview' },
    h('div', { class: 'ov-main' },
      h('div', { class: 'ov-top' },
        h('span', { class: 'ov-label' }, 'Claimed addresses'),
        h('span', { class: 'ov-meta' }, `${fmt(totalClaimed)} of ${fmt(totalSize)} usable`)),
      h('div', { class: 'ov-figure' }, fmt(totalClaimed)),
      spaceBar(totalClaimed, totalUnclaimed, totalSize),
      h('div', { class: 'ov-legend' },
        h('span', {}, h('i', { class: 'dot claimed' }), 'Claimed ', h('b', {}, fmt(totalClaimed))),
        h('span', {}, h('i', { class: 'dot unclaimed' }), 'Unclaimed ', h('b', {}, fmt(totalUnclaimed))),
        h('span', {}, h('i', { class: 'dot free' }), 'Free ', h('b', {}, fmt(totalFree))))),
    h('div', { class: 'ov-stats' },
      h('div', { class: 'stat' }, h('span', {}, 'Subnets'), h('b', {}, fmt(n))),
      h('div', { class: 'stat' }, h('span', {}, 'Unclaimed sightings'), h('b', {}, fmt(totalUnclaimed))),
      h('div', { class: 'stat' }, h('span', {}, 'Last scan'), h('b', {}, lastScan ? ago(lastScan) : 'never'))));

  const ordered = sortRows('subnets', enriched, {
    subnet: s => s.name.toLowerCase(),
    space: s => s.claimed,
    scan: s => s.last_run?.started_at || null,
    status: s => !s.scan_enabled ? 3 : !s.last_run ? 2 : !s.last_run.ok ? 1 : 0,
  });
  const rows = ordered.map(s => [
    h('td', {},
      h('a', { class: 'name-link', href: '#/subnet/' + s.id }, s.name),
      h('div', { class: 'sub-line' },
        h('span', { class: 'mono' }, s.cidr), h('span', { class: 'sep' }, '·'), s.mode,
        s.interface ? [h('span', { class: 'sep' }, '·'), h('span', { class: 'mono' }, s.interface)] : null)),
    h('td', {},
      h('div', { class: 'cell-space' },
        spaceBar(s.claimed, s.unclaimed, s.size, 'mini'),
        h('div', { class: 'space-copy' },
          h('span', {}, h('b', { class: 'mono' }, fmt(s.claimed)), ' claimed'),
          h('span', { class: 'sep' }, '·'),
          h('span', { class: s.unclaimed > 0 ? 'wa-tx' : '' }, h('b', { class: 'mono' }, fmt(s.unclaimed)), ' unclaimed')))),
    h('td', {}, h('span', { class: 'scan-time' }, s.last_run ? ago(s.last_run.started_at) : 'never')),
    h('td', {}, statusFor(s)),
  ]);
  const headers = [
    sortHeader('subnets', 'subnet', 'Subnet', '38%'),
    sortHeader('subnets', 'space', 'Address space', '32%'),
    sortHeader('subnets', 'scan', 'Last scan', '15%'),
    sortHeader('subnets', 'status', 'Status', '15%'),
  ];
  const tableEl = n
    ? table(headers, rows, { onRow: i => go('#/subnet/' + ordered[i].id) })
    : h('div', { class: 'empty' }, h('strong', {}, 'No subnets yet'), 'Add the network you want to name, for example 192.168.1.0/24.');

  render(head, overview, tableEl);
}

/* ---------- subnet detail ---------- */
let tab = 'addresses';
let sel = undefined;
let lastSubnetId = null;
let subnetQ = '';
let freeDays = 30;

function claimDialog(ip, hint, devices) {
  const sug = hint.suggested_device;
  const modeName = 'claim-mode-' + Math.random().toString(36).slice(2);
  const rNew = h('input', { type: 'radio', name: modeName, value: 'new', checked: !sug, onchange: sync });
  const rExisting = h('input', { type: 'radio', name: modeName, value: 'existing', checked: !!sug, onchange: sync });
  const rUnknown = h('input', { type: 'radio', name: modeName, value: 'unknown', onchange: sync });
  const nm = h('input', { placeholder: 'e.g. Meeting room sensor' });
  const pick = h('input', { list: 'device-list', placeholder: 'Search devices', value: sug ? `${sug.name} #${sug.id}` : '' });
  const dn = h('textarea', { rows: 2, placeholder: 'What it is, where it sits' });
  const newField = h('label', {}, 'Device name', nm);
  const existingField = h('label', {}, 'Existing device', pick);
  const notesField = h('label', {}, 'Notes', dn);
  const mode = () => rNew.checked ? 'new' : rExisting.checked ? 'existing' : 'unknown';
  function sync() {
    const m = mode();
    newField.hidden = m !== 'new';
    existingField.hidden = m !== 'existing';
  }
  sync();

  const infoParts = [];
  if (hint.last_seen) infoParts.push('Seen ' + ago(hint.last_seen));
  if (hint.vendor) infoParts.push('vendor: ' + hint.vendor);
  if (hint.freeDays) infoParts.push(`No sighting in the last ${hint.freeDays} days`);
  if (sug) infoParts.push('same MAC as ' + sug.name);

  const claim = async () => {
    const m = mode();
    const body = { ip };
    if (m === 'new') {
      if (!nm.value.trim()) throw new Error('Name the device');
      body.new_device = { name: nm.value.trim(), notes: dn.value };
    } else if (m === 'existing') {
      const did = parseDeviceId(pick.value);
      if (did == null) throw new Error('Pick a device from the list');
      body.device_id = did;
      body.notes = dn.value;
    } else {
      body.notes = dn.value;
    }
    await api('/addresses', { method: 'POST', body });
    toast('Claimed ' + ip);
    await route();
  };

  dialog('Claim ' + ip, [
    infoParts.length ? h('span', { class: 'note-meta' }, infoParts.join(' · ')) : null,
    h('label', { class: 'radio' }, rNew, 'New device'),
    newField,
    h('label', { class: 'radio' }, rExisting, 'Add to existing device'),
    existingField,
    h('label', { class: 'radio' }, rUnknown, 'Unknown for now'),
    notesField,
    h('datalist', { id: 'device-list' }, devices.map(d => h('option', { value: `${d.name} #${d.id}` }))),
  ], [
    ['Cancel', null, 'btn2'],
    ['Claim address', claim, 'btn'],
  ]);
}

function editAddressPanel(a, devices) {
  const pick = h('input', {
    list: 'device-list', placeholder: 'Search devices',
    value: a.device_id ? `${a.device_name} #${a.device_id}` : '',
  });
  const notes = h('textarea', { rows: 2 }, a.notes || '');
  const save = async () => {
    const body = { notes: notes.value };
    const raw = pick.value.trim();
    if (raw) {
      const did = parseDeviceId(raw);
      if (did == null) throw new Error('Pick a device from the list');
      body.device_id = did;
    } else {
      body.device_id = null;
    }
    await api('/addresses/' + encodeURIComponent(a.ip), { method: 'PATCH', body });
    toast('Saved ' + a.ip);
    sel = null;
    await route();
  };
  const release = async () => {
    if (!confirm(`Release ${a.ip}?`)) return;
    await api('/addresses/' + encodeURIComponent(a.ip), { method: 'DELETE' });
    toast('Released ' + a.ip);
    sel = null;
    await route();
  };
  return h('div', { class: 'pn' },
    h('h2', {}, 'Edit ' + a.ip),
    h('span', { class: 'note-meta' }, a.last_seen ? 'Last seen ' + ago(a.last_seen) : 'Never seen by the scanner'),
    h('label', {}, 'Device', pick),
    h('label', {}, 'Address notes', notes),
    h('datalist', { id: 'device-list' }, devices.map(d => h('option', { value: `${d.name} #${d.id}` }))),
    h('div', { class: 'pn-actions' },
      h('button', { class: 'btn', type: 'button', onclick: () => save().catch(e => toast(e.message)) }, 'Save'),
      h('button', { class: 'btn2 danger', type: 'button', onclick: () => release().catch(e => toast(e.message)) }, 'Release IP'),
      h('button', { class: 'btn2', type: 'button', onclick: () => { sel = null; route(); } }, 'Cancel')));
}

async function subnetView(id) {
  if (lastSubnetId !== id) { lastSubnetId = id; tab = 'addresses'; sel = undefined; subnetQ = ''; }
  const [s, unclaimedRows, devices] = await Promise.all([
    api('/subnets/' + id),
    api(`/subnets/${id}/unclaimed`),
    api('/devices'),
  ]);
  let addresses = [];
  if (tab === 'addresses') addresses = await api(`/subnets/${id}/addresses`);
  let freeData = null;
  if (tab === 'free') freeData = await api(`/subnets/${id}/free?days=${freeDays}&limit=40`);
  let runs = [];
  if (tab === 'runs') runs = await api(`/subnets/${id}/runs`);

  const unclaimedCount = unclaimedRows.length;
  const freeCount = Math.max(0, s.size - s.claimed - unclaimedCount);
  const lastText = s.last_run
    ? `${s.last_run.ok ? 'last run' : 'last attempt'} ${ago(s.last_run.started_at)}${s.last_run.host_count != null ? `, ${s.last_run.host_count} hosts` : ''}`
    : 'no runs yet';
  const meta = [s.mode, s.interface, s.scan_enabled ? `every ${s.scan_interval_minutes ?? 5} min` : 'scanning off', lastText].filter(Boolean).join(' · ');

  const head = h('div', { class: 'subnet-head' },
    h('div', { class: 'subnet-title' },
      h('div', { class: 'crumb' }, h('a', { href: '#/' }, 'Subnets'), h('span', { class: 'crumb-sep', 'aria-hidden': 'true' }, '/'), h('span', {}, s.name)),
      h('h1', {}, s.name, h('span', { class: 'cidr' }, s.cidr)),
      h('p', { class: 'subnet-meta' }, meta)),
    h('button', { class: 'btn2', onclick: () => subnetDialog(s) }, 'Edit subnet'));

  const scale = h('div', { class: 'scale' },
    h('span', { class: 'scale-label' }, 'Address space'),
    spaceBar(s.claimed, unclaimedCount, s.size),
    h('div', { class: 'scale-legend' },
      h('span', {}, h('i', { class: 'dot claimed' }), h('b', {}, fmt(s.claimed)), ' claimed'),
      h('span', {}, h('i', { class: 'dot unclaimed' }), h('b', {}, fmt(unclaimedCount)), ' unclaimed'),
      h('span', {}, h('i', { class: 'dot free' }), h('b', {}, fmt(freeCount)), ' free')));

  const searchInput = h('input', { class: 'inp search', type: 'search', placeholder: 'Search', 'aria-label': 'Search', value: subnetQ });
  const tabs = h('div', { class: 'tabs' }, [
    ...[
      ['addresses', 'Addresses'],
      ['unclaimed', `Unclaimed (${unclaimedCount})`],
      ['free', 'Free'],
      ['runs', 'Scan runs'],
    ].map(([k, label]) => h('button', {
      type: 'button', class: tab === k ? 'on' : '',
      onclick: () => { tab = k; sel = undefined; route(); },
    }, label)),
    h('div', { class: 'search-wrap tabs-search' },
      h('svg', { viewBox: '0 0 24 24', fill: 'none', stroke: 'currentColor', 'stroke-width': '1.5', 'stroke-linecap': 'round', 'stroke-linejoin': 'round', 'aria-hidden': 'true' }, h('circle', { cx: '11', cy: '11', r: '7' }), h('path', { d: 'm20 20-3.5-3.5' })),
      searchInput),
  ]);

  const buildBody = () => {
    const q = subnetQ.trim().toLowerCase();
    const hit = (...parts) => !q || parts.filter(Boolean).join(' ').toLowerCase().includes(q);
    let body;
    if (tab === 'addresses') {
      const filtered = [
        ...addresses.map(a => ({ kind: 'claimed', ip: a.ip, a, state: isStale(a.last_seen) ? 'not seen lately' : 'claimed' })),
        ...unclaimedRows.map(u => ({ kind: 'unclaimed', ip: u.ip, u, state: 'unclaimed' })),
      ].filter(it => hit(it.ip, it.state, it.a?.device_name, it.a?.macs, it.a?.notes, it.u?.mac, it.u?.vendor));
      const stateRank = { claimed: 0, unclaimed: 1, 'not seen lately': 2 };
      const items = sortRows('subnet-addresses', filtered, {
        ip: it => ipKey(it.ip),
        device: it => it.kind === 'claimed' && it.a.device_id ? it.a.device_name : null,
        mac: it => (it.kind === 'claimed' ? it.a.macs : it.u.mac) || null,
        seen: it => (it.kind === 'claimed' ? it.a.last_seen : it.u.last_seen) || null,
        state: it => stateRank[it.state] ?? 9,
      });
      const rows = items.map(it => {
        if (it.kind === 'claimed') {
          const a = it.a;
          const dev = a.device_id
            ? h('a', { class: 'name-link', href: '#/devices/' + a.device_id }, a.device_name)
            : h('span', { class: 'mu' }, 'Unknown');
          const state = it.state === 'claimed'
            ? h('span', { class: 'status' }, h('i', { class: 'dot ok' }), 'Claimed')
            : h('span', { class: 'status muted' }, h('i', { class: 'dot mu' }), 'Not seen lately');
          return [h('td', { class: 'mono' }, a.ip), dev, h('td', { class: 'mono' }, (a.macs || '').split(',').filter(Boolean).join(' ')), h('td', {}, h('span', { class: 'scan-time' }, ago(a.last_seen))), h('td', {}, state)];
        }
        const u = it.u;
        return [h('td', { class: 'mono' }, u.ip), h('td', { class: 'mu' }, 'Unknown'), h('td', { class: 'mono' }, u.mac || ''), h('td', {}, h('span', { class: 'scan-time' }, ago(u.last_seen))), h('td', {}, h('span', { class: 'status' }, h('i', { class: 'dot wa' }), 'Unclaimed'))];
      });
      const headers = [
        sortHeader('subnet-addresses', 'ip', 'IP', '20%'),
        sortHeader('subnet-addresses', 'device', 'Device', '26%'),
        sortHeader('subnet-addresses', 'mac', 'MAC', '18%'),
        sortHeader('subnet-addresses', 'seen', 'Last seen', '16%'),
        sortHeader('subnet-addresses', 'state', 'State', '20%'),
      ];
      const tableEl = items.length
        ? table(headers, rows, {
            onRow: i => { const it = items[i]; if (it.kind === 'claimed') { sel = { kind: 'edit', addr: it.a }; route(); } },
            clickable: i => items[i].kind === 'claimed',
          })
        : h('div', { class: 'empty' }, h('strong', {}, q ? 'No matches' : 'Nothing here yet'), q ? 'Try a different search.' : 'The scanner will fill this in after its next run.');
      const panel = sel?.kind === 'edit' ? editAddressPanel(sel.addr, devices) : null;
      body = panel ? h('div', { class: 'row' }, tableEl, panel) : tableEl;
    } else if (tab === 'unclaimed') {
      const filtered = unclaimedRows.filter(u => hit(u.ip, u.mac, u.vendor, u.suggested_device?.name));
      const list = sortRows('subnet-unclaimed', filtered, {
        ip: u => ipKey(u.ip),
        mac: u => u.mac || null,
        vendor: u => u.vendor || null,
        seen: u => u.last_seen || null,
      });
      const rows = list.map(u => {
        const vendor = h('div', {}, u.vendor || '—',
          u.suggested_device ? h('div', { class: 'sub-line' }, 'same MAC as ', h('a', { class: 'name-link', href: '#/devices/' + u.suggested_device.id }, u.suggested_device.name)) : null);
        return [h('td', { class: 'mono' }, u.ip), h('td', { class: 'mono' }, u.mac || ''), vendor, h('td', {}, h('span', { class: 'scan-time' }, ago(u.last_seen)))];
      });
      const headers = [
        sortHeader('subnet-unclaimed', 'ip', 'IP', '20%'),
        sortHeader('subnet-unclaimed', 'mac', 'MAC', '24%'),
        sortHeader('subnet-unclaimed', 'vendor', 'Vendor', '32%'),
        sortHeader('subnet-unclaimed', 'seen', 'Last seen', '24%'),
      ];
      body = list.length
        ? table(headers, rows, { onRow: i => claimDialog(list[i].ip, list[i], devices) })
        : h('div', { class: 'empty' }, h('strong', {}, q ? 'No matches' : 'No unclaimed addresses'), q ? 'Try a different search.' : 'Every IP the scanner has seen is already named.');
    } else if (tab === 'free') {
      const label = freeData?.label || 'probably free';
      const filtered = (freeData?.ips || []).filter(x => hit(x.ip, x.last_seen ? ago(x.last_seen) : 'never'));
      const ips = sortRows('subnet-free', filtered, {
        ip: x => ipKey(x.ip),
        seen: x => x.last_seen || null,
        state: x => 0,
      });
      const rows = ips.map(x => [
        h('td', { class: 'mono' }, x.ip),
        h('td', {}, h('span', { class: 'scan-time' }, ago(x.last_seen))),
        h('td', {}, h('span', { class: 'status' }, h('i', { class: 'dot free' }), label)),
      ]);
      const headers = [
        sortHeader('subnet-free', 'ip', 'IP', '40%'),
        sortHeader('subnet-free', 'seen', 'Last seen', '30%'),
        sortHeader('subnet-free', 'state', 'State', '30%'),
      ];
      body = ips.length
        ? table(headers, rows, { onRow: i => claimDialog(ips[i].ip, { freeDays: freeDays }, devices) })
        : h('div', { class: 'empty' }, h('strong', {}, q ? 'No matches' : 'No free IPs found'), q ? 'Try a different search.' : 'Try a wider no-sighting window.');
    } else {
      const filtered = runs.filter(r => hit(ago(r.started_at), r.started_at, r.ok ? 'ok' : 'rejected', r.error, r.host_count, r.duration_ms));
      const list = sortRows('subnet-runs', filtered, {
        started: r => r.started_at || null,
        result: r => r.ok ? 0 : 1,
        hosts: r => r.host_count ?? 0,
        duration: r => r.duration_ms ?? 0,
        error: r => r.error || null,
      });
      const rows = list.map(r => [
        h('td', {}, h('span', { class: 'scan-time' }, ago(r.started_at))),
        h('td', {}, r.ok
          ? h('span', { class: 'status' }, h('i', { class: 'dot ok' }), 'ok')
          : h('span', { class: 'status', title: r.error || '' }, h('i', { class: 'dot er' }), 'rejected')),
        h('td', { class: 'mono' }, fmt(r.host_count)),
        h('td', { class: 'mono' }, r.duration_ms + ' ms'),
        h('td', {}, r.error || ''),
      ]);
      const headers = [
        sortHeader('subnet-runs', 'started', 'Started', '20%'),
        sortHeader('subnet-runs', 'result', 'Result', '14%'),
        sortHeader('subnet-runs', 'hosts', 'Hosts', '10%'),
        sortHeader('subnet-runs', 'duration', 'Duration', '14%'),
        sortHeader('subnet-runs', 'error', 'Error', '42%'),
      ];
      body = list.length ? table(headers, rows) : h('div', { class: 'empty' }, h('strong', {}, q ? 'No matches' : 'No scan runs yet'), q ? 'Try a different search.' : 'The scanner posts here after its first pass.');
    }
    return body;
  };

  let body = buildBody();
  searchInput.addEventListener('input', () => {
    subnetQ = searchInput.value;
    clearTimeout(searchInput.t);
    searchInput.t = setTimeout(() => {
      const next = buildBody();
      body.replaceWith(next);
      body = next;
    }, 150);
  });

  render(head, scale, tabs, body);
}

/* ---------- devices ---------- */
let devicesQ = '';

function openModal(panel, extraClass = '') {
  const dlg = h('dialog', { class: 'modal' + (extraClass ? ' ' + extraClass : '') }, panel);
  dlg.addEventListener('close', () => dlg.remove());
  dlg.addEventListener('click', e => { if (e.target === dlg) dlg.close(); });
  pg.append(dlg);
  dlg.showModal();
  return dlg;
}

function openAboutModal() {
  const row = (label, value) => h('div', { class: 'rdm-row' }, h('dt', {}, label), h('dd', {}, value));
  const dlg = openModal(h('div', { class: 'rdm' },
    h('header', { class: 'rdm-head' },
      h('div', { class: 'rdm-id' },
        h('h2', { class: 'rdm-name' }, 'slashipam'),
        h('span', { class: 'rdm-version' }, 'v0.1'))),
    h('div', { class: 'rdm-about' },
      h('doggie-sticker'),
      h('dl', { class: 'rdm-rows' },
        row('Author', 'slashdekomori'),
        row('Contact', h('a', { href: 'https://t.me/slashdekomori', target: '_blank', rel: 'noopener noreferrer' }, 't.me/slashdekomori')),
        row('Website', h('a', { href: 'https://dekomori.cc', target: '_blank', rel: 'noopener noreferrer' }, 'https://dekomori.cc')))),
    h('div', { class: 'rdm-actions' },
      h('button', {
        class: 'btn2', type: 'button',
        onclick: async () => {
          try { await fetch('/logout', { method: 'POST' }); } catch {}
          location.href = '/login';
        },
      }, 'Log out'),
      h('button', { class: 'btn2', type: 'button', onclick: () => dlg.close() }, 'Close'))), 'rdm-dialog');
  return dlg;
}

function openEditDeviceModal(device) {
  const panel = h('div', { class: 'pn' });
  const dlg = openModal(panel);
  const close = () => dlg.close();

  const fill = d => {
    const nm = h('input', { value: d.name });
    const nt = h('textarea', { rows: 2 }, d.notes || '');
    const add = h('input', { placeholder: 'Add IP', 'aria-label': 'Add IP' });
    const n = d.addresses.length;

    const save = async () => {
      if (!nm.value.trim()) return toast('Name the device');
      await api('/devices/' + d.id, { method: 'PUT', body: { name: nm.value.trim(), notes: nt.value } });
      toast('Saved');
      close();
      await route();
    };
    const removeAddr = async ip => {
      if (!confirm(`Release ${ip}?`)) return;
      await api('/addresses/' + encodeURIComponent(ip), { method: 'DELETE' });
      toast('Released ' + ip);
      await refresh();
    };
    const addAddr = async () => {
      const ip = add.value.trim();
      if (!ip) return;
      await api('/addresses', { method: 'POST', body: { ip, device_id: d.id } });
      toast('Added ' + ip);
      await refresh();
    };
    const del = async () => {
      if (!confirm('Delete this device?')) return;
      await api('/devices/' + d.id, { method: 'DELETE' });
      toast('Deleted ' + d.name);
      close();
      await route();
    };

    const chips = h('div', { class: 'chips' }, n
      ? d.addresses.map(a => h('span', { class: 'tag' }, a.ip,
          h('button', { class: 'x', type: 'button', 'aria-label': 'Remove ' + a.ip, onclick: () => removeAddr(a.ip).catch(e => toast(e.message)) }, '×')))
      : h('span', { class: 'mu', style: 'font-weight:400' }, 'No addresses'));
    const hint = n
      ? `Release ${n === 1 ? 'this address' : `all ${n} addresses`} first to delete this device.`
      : 'No addresses. Safe to delete.';

    panel.replaceChildren(
      h('h2', {}, 'Edit ' + d.name),
      h('label', {}, 'Device name', nm),
      h('div', { style: 'display:flex;flex-direction:column;gap:8px' },
        h('b', { style: 'font-weight:500;font-size:13px;color:var(--tx2)' }, 'Addresses'),
        chips,
        h('div', { class: 'row-inline' }, add, h('button', { class: 'btn2', type: 'button', onclick: () => addAddr().catch(e => toast(e.message)) }, 'Add'))),
      h('label', {}, 'Notes', nt),
      h('div', { class: 'pn-actions' },
        h('button', { class: 'btn', type: 'button', onclick: () => save().catch(e => toast(e.message)) }, 'Save'),
        h('button', { class: 'btn2', type: 'button', onclick: close }, 'Cancel')),
      h('div', { style: 'border-top:1px solid var(--bd);padding-top:16px;display:flex;flex-direction:column;gap:8px' },
        h('button', { class: 'btn2', type: 'button', disabled: n > 0, onclick: () => del().catch(e => toast(e.message)) }, 'Delete device'),
        h('span', { class: 'note-meta' }, hint)));
  };

  const refresh = async () => {
    try {
      const updated = await api('/devices/' + device.id);
      await route();
      fill(updated);
    } catch (e) {
      toast(e.message);
      close();
    }
  };

  fill(device);
}

function openNewDeviceModal() {
  const nm = h('input', { placeholder: 'Device name' });
  const nt = h('textarea', { rows: 2, placeholder: 'What it is, where it sits' });
  const dlg = h('dialog', { class: 'modal' });
  const close = () => dlg.close();
  const create = async () => {
    if (!nm.value.trim()) return toast('Name the device');
    const d = await api('/devices', { method: 'POST', body: { name: nm.value.trim(), notes: nt.value } });
    toast('Created ' + d.name);
    close();
    await route();
  };
  dlg.append(h('div', { class: 'pn' },
    h('h2', {}, 'New device'),
    h('label', {}, 'Device name', nm),
    h('label', {}, 'Notes', nt),
    h('div', { class: 'pn-actions' },
      h('button', { class: 'btn', type: 'button', onclick: () => create().catch(e => toast(e.message)) }, 'Create device'),
      h('button', { class: 'btn2', type: 'button', onclick: close }, 'Cancel'))));
  dlg.addEventListener('close', () => dlg.remove());
  dlg.addEventListener('click', e => { if (e.target === dlg) dlg.close(); });
  pg.append(dlg);
  dlg.showModal();
}

async function devicesView(id) {
  const ds = await api('/devices' + (devicesQ ? '?q=' + encodeURIComponent(devicesQ) : ''));
  let target = null;
  if (id === 'new') target = 'new';
  else if (id) target = await api('/devices/' + id);
  const withAddr = ds.filter(d => d.addresses.length).length;

  const buildTable = list => {
    const ordered = sortRows('devices', list, {
      name: d => d.name.toLowerCase(),
      addr: d => d.addresses.length ? Math.min(...d.addresses.map(a => ipKey(a.ip))) : null,
      seen: d => d.last_seen || null,
      notes: d => d.notes || null,
    });
    return table(
      [
        sortHeader('devices', 'name', 'Name', '22%'),
        sortHeader('devices', 'addr', 'Addresses', '30%'),
        sortHeader('devices', 'seen', 'Last seen', '14%'),
        sortHeader('devices', 'notes', 'Notes', '22%'),
        { label: 'Actions', width: '12%' },
      ],
      ordered.map(d => [
        h('td', {}, h('a', { class: 'name-link', href: '#/devices/' + d.id }, d.name)),
        h('td', {}, d.addresses.length
          ? h('div', { class: 'chips' }, d.addresses.map(a => h('span', { class: 'tag' }, a.ip)))
          : h('span', { class: 'mu' }, 'No addresses')),
        h('td', {}, h('span', { class: 'scan-time' }, ago(d.last_seen))),
        h('td', { class: 'notes-cell' }, d.notes || ''),
        h('td', {}, h('button', { class: 'btn2 btn-sm', type: 'button', onclick: () => openEditDeviceModal(d) }, 'Edit')),
      ]),
      { onRow: i => openEditDeviceModal(ordered[i]) });
  };

  const listBox = h('div', { class: 'list-col' });
  const renderList = list => listBox.replaceChildren(list.length ? buildTable(list) : h('div', { class: 'empty' }, h('strong', {}, devicesQ ? 'No devices match' : 'No devices yet'), devicesQ ? 'Try a different name, IP, or MAC.' : 'Add a device or claim an IP from a subnet.'));

  const search = h('input', { class: 'inp search', type: 'search', placeholder: 'Search name, IP, or MAC', 'aria-label': 'Search', value: devicesQ });
  search.addEventListener('input', () => {
    clearTimeout(search.t);
    search.t = setTimeout(async () => {
      devicesQ = search.value;
      try {
        const list = await api('/devices' + (devicesQ ? '?q=' + encodeURIComponent(devicesQ) : ''));
        renderList(list);
      } catch (e) { toast(e.message); }
    }, 200);
  });

  const head = h('div', { class: 'page-head' },
    h('div', {},
      h('h1', {}, 'Devices'),
      h('p', { class: 'page-sub' }, `${ds.length} device${ds.length === 1 ? '' : 's'}${devicesQ ? ' matching' : ''} · ${withAddr} with addresses`)),
    h('div', { class: 'page-actions' },
      h('div', { class: 'search-wrap' },
        h('svg', { viewBox: '0 0 24 24', fill: 'none', stroke: 'currentColor', 'stroke-width': '1.5', 'stroke-linecap': 'round', 'stroke-linejoin': 'round', 'aria-hidden': 'true' }, h('circle', { cx: '11', cy: '11', r: '7' }), h('path', { d: 'm20 20-3.5-3.5' })),
        search),
      h('button', { class: 'btn', onclick: () => go('#/devices/new') }, 'Add device')));

  render(head, listBox);
  renderList(ds);

  if (target === 'new') {
    history.replaceState(null, '', '#/devices');
    openNewDeviceModal();
  } else if (target) {
    history.replaceState(null, '', '#/devices');
    openEditDeviceModal(target);
  }
}

/* ---------- redos ---------- */
let redosQ = '';
const redosRank = { alive: 0, online: 1, offline: 2 };
const redosState = r => r.status === 'alive' || r.status === 'online' || r.status === 'offline'
  ? r.status
  : r.alive ? 'alive' : r.online ? 'online' : 'offline';
const redosWhen = s => s ? `${ago(s)} · ${new Date(s).toLocaleString()}` : 'never';
const redosUsers = r => Array.isArray(r.current_users) ? r.current_users : [];
const redosLastUsers = r => Array.isArray(r.last_users) ? r.last_users : [];
const redosUserName = u => u.name || u.login || '—';
const redosUserFull = u => u.name && u.login && u.name.toLowerCase() !== u.login.toLowerCase()
  ? `${u.name} (${u.login})`
  : (u.name || u.login || '—');
function redosUserSummary(r) {
  const cur = redosUsers(r);
  if (cur.length) return cur.map(redosUserName).join(', ');
  const last = redosLastUsers(r)[0];
  return last ? redosUserName(last) : '';
}
const redosDiskList = r => Array.isArray(r.disk_serials) ? r.disk_serials : [];
const redosDiskText = r => redosDiskList(r).map(d => [d.name, d.serial].filter(Boolean).join(' ')).filter(Boolean).join(', ');
const redosTimeCell = s => h('span', { class: s ? 'scan-time' : 'mu', title: s ? new Date(s).toLocaleString() : null },
  s ? ago(s) : 'never');
const redosKernels = r => Array.isArray(r.kernels) ? r.kernels : [];
const redosKernelText = r => redosKernels(r).map(k => [k.name, k.version].filter(Boolean).join(' ')).filter(Boolean).join(', ');
const redosUpdateCount = (r, key) => Number.isInteger(r[key]) ? r[key] : null;
const redosUpdateAgeDays = r => {
  if (!r.last_pkg_change_at) return null;
  const t = Date.parse(r.last_pkg_change_at);
  return Number.isFinite(t) ? Math.max(0, Math.floor((Date.now() - t) / 86400000)) : null;
};
const redosAgeText = r => {
  const d = redosUpdateAgeDays(r);
  if (d === null) return '';
  return d >= 365 ? `${(d / 365).toFixed(1)} y` : `${d} d`;
};
const redosAgeCell = r => {
  const s = r.last_pkg_change_at;
  if (!s) return h('span', { class: 'mu' }, '—');
  const d = redosUpdateAgeDays(r);
  const cls = d !== null && d >= 365 ? ' wa-tx' : '';
  return h('span', { class: 'scan-time' + cls, title: new Date(s).toLocaleString() },
    d === null ? ago(s) : redosAgeText(r));
};
const redosUpdatesCell = r => {
  const pending = redosUpdateCount(r, 'pending_updates');
  const sec = redosUpdateCount(r, 'security_updates');
  if (pending === null) {
    const failed = r.updates_status === 'error';
    return h('span', { class: 'mu', title: failed ? 'Update check failed' : 'Not checked yet' },
      failed ? 'unknown' : '—');
  }
  if (pending === 0) return h('span', { class: 'mu mono' }, '0');
  const title = sec ? `${pending} pending, ${sec} security` : `${pending} pending`;
  const text = sec ? `${pending} · ${sec} sec` : String(pending);
  return h('span', { class: 'mono' + (sec ? ' er-tx' : ' wa-tx'), title }, text);
};

const REDOS_DEFAULT_COLS = ['dns_name', 'ip', 'hostname', 'user', 'status', 'os_version', 'pending_updates', 'last_pkg_change_at'];
const REDOS_COLUMNS = [
  { key: 'dns_name', label: 'DNS name', weight: 20,
    sort: r => (r.dns_name || '').toLowerCase(),
    render: r => r.dns_name },
  { key: 'ip', label: 'IP', weight: 15,
    sort: r => r.ip ? ipKey(r.ip) : null,
    render: r => [
      h('span', { class: r.ip ? 'mono' : 'mu' }, r.ip || 'not resolved'),
      r.ip_conflict ? h('div', { class: 'sub-line wa-tx' }, 'IP conflict') : null,
    ] },
  { key: 'hostname', label: 'Hostname', weight: 18,
    sort: r => (r.hostname || '').toLowerCase() || null,
    render: r => h('span', { class: r.hostname ? '' : 'mu' }, r.hostname || '—') },
  { key: 'user', label: 'User', weight: 22,
    sort: r => redosUserSummary(r).toLowerCase() || null,
    render: r => { const u = redosUserSummary(r); return h('span', { class: u ? '' : 'mu' }, u || '—'); } },
  { key: 'status', label: 'Status', weight: 11,
    sort: r => redosRank[redosState(r)],
    render: r => redosStatusEl(r) },
  { key: 'os_version', label: 'OS version', weight: 14,
    sort: r => r.os_version || null,
    render: r => h('span', { class: r.os_version ? '' : 'mu' }, r.os_version || '—') },
  { key: 'pending_updates', label: 'Updates', weight: 11,
    sort: r => redosUpdateCount(r, 'pending_updates'),
    render: r => redosUpdatesCell(r) },
  { key: 'last_pkg_change_at', label: 'Last updated', weight: 12,
    sort: r => r.last_pkg_change_at || null,
    render: r => redosAgeCell(r) },
  { key: 'agent_version', label: 'Agent version', weight: 12,
    sort: r => r.agent_version || null,
    render: r => h('span', { class: r.agent_version ? 'mono' : 'mu' }, r.agent_version || '—') },
  { key: 'last_heartbeat', label: 'Last heartbeat', weight: 14,
    sort: r => r.last_heartbeat || null,
    render: r => redosTimeCell(r.last_heartbeat) },
  { key: 'last_reachable', label: 'Last reachable', weight: 14,
    sort: r => r.last_reachable || null,
    render: r => redosTimeCell(r.last_reachable) },
  { key: 'machine_id', label: 'Machine ID', weight: 22,
    sort: r => r.machine_id || null,
    render: r => h('span', { class: r.machine_id ? 'mono' : 'mu' }, r.machine_id || '—') },
  { key: 'motherboard_serial', label: 'Motherboard serial', weight: 18,
    sort: r => r.motherboard_serial || null,
    render: r => h('span', { class: r.motherboard_serial ? 'mono' : 'mu' }, r.motherboard_serial || '—') },
  { key: 'disk_serials', label: 'Disk serials', weight: 24,
    sort: r => redosDiskText(r) || null,
    render: r => {
      const text = redosDiskText(r);
      return h('span', { class: text ? 'mono' : 'mu', title: text || null }, text || '—');
    } },
  { key: 'klnagent_status', label: 'KL agent', weight: 10,
    sort: r => r.klnagent_status || null,
    render: r => {
      const kln = (r.klnagent_status || '').trim();
      if (!kln) return h('span', { class: 'mu' }, '—');
      return kln === 'active'
        ? h('span', { class: 'status' }, h('i', { class: 'dot ok' }), 'Active')
        : h('span', { class: 'status muted', title: kln }, h('i', { class: 'dot er' }), 'Down');
    } },
  { key: 'kesl_version', label: 'KESL version', weight: 12,
    sort: r => r.kesl_version || null,
    render: r => h('span', { class: r.kesl_version ? 'mono' : 'mu' }, r.kesl_version || '—') },
  { key: 'note', label: 'Note', weight: 26,
    sort: r => r.note || null,
    render: r => h('span', { class: r.note ? 'notes-cell' : 'mu' }, r.note || '—') },
];
function loadRedosCols() {
  try {
    const saved = JSON.parse(localStorage.getItem('ipam-redos-columns') || 'null');
    if (Array.isArray(saved)) {
      const valid = saved.filter(k => REDOS_COLUMNS.some(c => c.key === k));
      if (valid.length) return new Set(valid);
    }
  } catch {}
  return new Set(REDOS_DEFAULT_COLS);
}
let redosCols = loadRedosCols();
function saveRedosCols() {
  try {
    localStorage.setItem('ipam-redos-columns', JSON.stringify(REDOS_COLUMNS.filter(c => redosCols.has(c.key)).map(c => c.key)));
  } catch {}
}
const REDOS_REFRESH_DEFAULT = 5;
const REDOS_REFRESH_MIN = 1;
const REDOS_REFRESH_MAX = 3600;
function loadRedosRefresh() {
  try {
    const saved = JSON.parse(localStorage.getItem('ipam-redos-refresh') || 'null');
    if (saved && typeof saved === 'object') {
      const seconds = Number(saved.seconds);
      return {
        enabled: saved.enabled !== false,
        seconds: Number.isInteger(seconds) && seconds >= REDOS_REFRESH_MIN && seconds <= REDOS_REFRESH_MAX
          ? seconds : REDOS_REFRESH_DEFAULT,
      };
    }
  } catch {}
  return { enabled: true, seconds: REDOS_REFRESH_DEFAULT };
}
let redosRefresh = loadRedosRefresh();
let redosRefreshTimer = null;
function saveRedosRefresh() {
  try { localStorage.setItem('ipam-redos-refresh', JSON.stringify(redosRefresh)); } catch {}
}
function clearRedosRefreshTimer() {
  if (redosRefreshTimer) {
    clearTimeout(redosRefreshTimer);
    redosRefreshTimer = null;
  }
}

function redosStatusEl(r) {
  const st = redosState(r);
  if (st === 'alive') return h('span', { class: 'status' }, h('i', { class: 'dot ok' }), 'Alive');
  if (st === 'online') return h('span', { class: 'status' }, h('i', { class: 'dot wa' }), 'Online');
  return h('span', { class: 'status muted' }, h('i', { class: 'dot mu' }), 'Offline');
}

function openRedosModal(r) {
  const close = () => dlg.close();
  const st = redosState(r);
  const dotCls = st === 'alive' ? 'dot ok' : st === 'online' ? 'dot wa' : 'dot mu';
  const statusCls = st === 'offline' ? 'status muted' : 'status';
  const statusLabel = st === 'alive' ? 'Alive' : st === 'online' ? 'Online' : 'Offline';
  const when = s => s
    ? h('span', { class: 'rdm-when' },
        h('span', {}, ago(s)),
        h('span', { class: 'rdm-abs' }, new Date(s).toLocaleString()))
    : h('span', { class: 'mu' }, 'never');
  const row = (label, value, empty = false, mono = false) => h('div', { class: 'rdm-row' },
    h('dt', {}, label),
    h('dd', { class: (empty ? 'mu ' : '') + (mono ? 'mono' : '') }, value));
  const vitals = [
    ['IP', r.ip || 'not resolved', !r.ip],
    ['OS version', r.os_version || '—', !r.os_version],
    ['Agent version', r.agent_version || '—', !r.agent_version],
  ];
  const kln = (r.klnagent_status || '').trim();
  const klnEl = !kln
    ? h('span', { class: 'mu' }, '—')
    : kln === 'active'
      ? h('span', { class: 'status' }, h('i', { class: 'dot ok' }), 'Active')
      : h('span', { class: 'status muted' }, h('i', { class: 'dot er' }), 'Down',
          h('span', { class: 'rdm-state' }, kln));
  const disks = Array.isArray(r.disk_serials) ? r.disk_serials : [];
  const disksEl = disks.length
    ? h('div', { class: 'rdm-disks' }, disks.map(d => h('div', { class: 'rdm-disk' },
        d.name ? h('span', { class: 'rdm-disk-name' }, d.name) : null,
        h('span', { class: 'mono' }, d.serial))))
    : h('span', { class: 'mu' }, '—');
  const currentUsers = redosUsers(r);
  const currentEl = currentUsers.length
    ? h('div', { class: 'rdm-logins' }, currentUsers.map(u => h('div', {}, redosUserFull(u))))
    : h('span', { class: 'mu' }, '—');
  const lastUsers = redosLastUsers(r);
  const lastEl = lastUsers.length
    ? h('div', { class: 'rdm-logins' }, lastUsers.map(u => h('div', {},
        h('span', {}, redosUserFull(u)),
        u.at ? h('span', { class: 'rdm-login-at' }, new Date(u.at).toLocaleString()) : null)))
    : h('span', { class: 'mu' }, '—');
  const pending = redosUpdateCount(r, 'pending_updates');
  const sec = redosUpdateCount(r, 'security_updates');
  const updatesEl = pending === null
    ? h('span', { class: 'mu' }, r.updates_status === 'error' ? 'unknown (check failed)' : 'not checked yet')
    : h('span', { class: pending ? (sec ? 'er-tx' : 'wa-tx') : '' },
        sec !== null ? `${pending} pending · ${sec} security` : `${pending} pending`,
        r.updates_checked_at ? h('span', { class: 'mu' }, ` · checked ${ago(r.updates_checked_at)}`) : null);
  const kernels = redosKernels(r);
  const kernelsEl = kernels.length
    ? h('div', { class: 'rdm-disks' }, kernels.map(k => h('div', { class: 'rdm-disk' },
        k.name ? h('span', { class: 'rdm-disk-name' }, k.name) : null,
        h('span', { class: 'mono' }, k.version || '—'))))
    : h('span', { class: 'mu' }, '—');
  const panel = h('div', { class: 'rdm' },
    h('header', { class: 'rdm-head' },
      h('div', { class: 'rdm-id' },
        h('h2', { class: 'rdm-name' }, r.dns_name || 'RedOS device'),
        h('span', { class: statusCls }, h('i', { class: dotCls }), statusLabel)),
      r.ip_conflict ? h('div', { class: 'rdm-warn' },
        h('i', { class: 'dot wa' }),
        'IP conflict — another machine reports this address') : null),
    h('div', { class: 'rdm-vitals' }, vitals.map(([label, value, empty]) =>
      h('div', { class: 'rdm-vital' },
        h('span', { class: 'rdm-label' }, label),
        h('span', { class: 'rdm-value' + (empty ? ' mu' : '') }, value)))),
    h('dl', { class: 'rdm-rows' },
      row('Hostname', r.hostname || '—', !r.hostname, true),
      row('DNS name', r.dns_name || '—', !r.dns_name, true),
      row('Machine ID', r.machine_id || '—', !r.machine_id, true),
      row('Last heartbeat', when(r.last_heartbeat), !r.last_heartbeat),
      row('Last reachable', when(r.last_reachable), !r.last_reachable),
      row('Current users', currentEl, !currentUsers.length),
      row('Login history', lastEl, !lastUsers.length),
      row('Motherboard serial', r.motherboard_serial || '—', !r.motherboard_serial, true),
      row('Disk serials', disksEl, !disks.length),
      row('Last updated', when(r.last_pkg_change_at), !r.last_pkg_change_at),
      row('Updates', updatesEl),
      row('Kernels', kernelsEl, !kernels.length),
      row('KL agent', klnEl),
      row('KESL version', r.kesl_version || '—', !r.kesl_version, true)),
    h('section', { class: 'rdm-note' },
      h('span', { class: 'rdm-label' }, 'Note'),
      r.note
        ? h('div', { class: 'rdm-note-body' }, r.note)
        : h('div', { class: 'rdm-note-body mu' }, 'No note on this device')),
    h('div', { class: 'rdm-actions' },
      h('button', { class: 'btn2', type: 'button', onclick: close }, 'Close')));
  const dlg = openModal(panel, 'rdm-dialog');
}

async function redosView() {
  const mySeq = routeSeq;
  let list = await api('/redos');
  const sub = h('p', { class: 'page-sub' });
  const listBox = h('div', { class: 'list-col' });
  const refreshList = async (silent = true) => {
    try {
      const next = await api('/redos');
      if (mySeq !== routeSeq) return;
      list = next;
      renderList();
    } catch (e) {
      if (!silent && mySeq === routeSeq) toast('Refresh failed: ' + e.message);
    }
  };
  const scheduleRefresh = () => {
    clearRedosRefreshTimer();
    if (!redosRefresh.enabled || mySeq !== routeSeq) return;
    redosRefreshTimer = setTimeout(async () => {
      redosRefreshTimer = null;
      await refreshList(true);
      if (mySeq === routeSeq) scheduleRefresh();
    }, redosRefresh.seconds * 1000);
  };

  const renderList = () => {
    const q = redosQ.trim().toLowerCase();
    const filtered = !q ? list : list.filter(r =>
      [r.dns_name, r.ip, r.hostname, redosState(r), r.os_version, r.agent_version, r.note, r.machine_id,
        r.motherboard_serial, r.klnagent_status, r.kesl_version, r.pending_updates, r.security_updates,
        ...redosKernels(r).flatMap(k => [k.name, k.version]),
        ...(Array.isArray(r.disk_serials) ? r.disk_serials.flatMap(d => [d.name, d.serial]) : []),
        ...redosUsers(r).flatMap(u => [u.login, u.name]),
        ...redosLastUsers(r).flatMap(u => [u.login, u.name])]
        .some(v => String(v ?? '').toLowerCase().includes(q)));
    const alive = filtered.filter(r => redosState(r) === 'alive').length;
    const online = filtered.filter(r => redosState(r) === 'online').length;
    const withUpdates = filtered.filter(r => (redosUpdateCount(r, 'pending_updates') ?? 0) > 0).length;
    const withSecurity = filtered.filter(r => (redosUpdateCount(r, 'security_updates') ?? 0) > 0).length;
    const stale = filtered.filter(r => (redosUpdateAgeDays(r) ?? 0) >= 365).length;
    const count = q ? `${filtered.length} of ${list.length}` : `${filtered.length}`;
    sub.textContent = `${count} PC${filtered.length === 1 && !q ? '' : 's'}${q ? ' matching' : ''} · ${alive} alive · ${online} online · ${withUpdates} with updates · ${withSecurity} security · ${stale} stale >1y`;

    const base = filtered.slice().sort((a, b) =>
      (redosRank[redosState(a)] - redosRank[redosState(b)]) || (a.dns_name || '').localeCompare(b.dns_name || ''));
    const visibleCols = REDOS_COLUMNS.filter(c => redosCols.has(c.key));
    const ordered = sortRows('redos', base, Object.fromEntries(visibleCols.map(c => [c.key, c.sort])));
    const totalWeight = visibleCols.reduce((sum, c) => sum + c.weight, 0);
    const rows = ordered.map(r => visibleCols.map(c => c.render(r)));
    const headers = visibleCols.map(c =>
      sortHeader('redos', c.key, c.label, `${(c.weight / totalWeight * 100).toFixed(2)}%`));
    const body = ordered.length
      ? table(headers, rows, { onRow: i => openRedosModal(ordered[i]) })
      : list.length
        ? h('div', { class: 'empty' }, h('strong', {}, 'No devices match'), 'Try a different name, IP, OS version, agent, or note.')
        : h('div', { class: 'empty' }, h('strong', {}, 'No RedOS devices yet'), 'The list is filled by the RedADM export.');
    listBox.replaceChildren(body);
  };

  const search = h('input', { class: 'inp search', type: 'search', placeholder: 'Search name, IP, user, OS, agent, kernel, or note', 'aria-label': 'Search', value: redosQ });
  search.addEventListener('input', () => {
    redosQ = search.value;
    renderList();
  });

  const autoState = h('span', { class: 'refresh-state' });
  const autoToggle = h('input', { type: 'checkbox' });
  autoToggle.addEventListener('change', () => {
    redosRefresh.enabled = autoToggle.checked;
    saveRedosRefresh();
    syncAutoPicker();
    scheduleRefresh();
  });
  const autoSeconds = h('input', { type: 'number', min: REDOS_REFRESH_MIN, max: REDOS_REFRESH_MAX, step: 1, inputmode: 'numeric' });
  autoSeconds.addEventListener('change', () => {
    const value = Number(autoSeconds.value);
    if (!Number.isInteger(value) || value < REDOS_REFRESH_MIN || value > REDOS_REFRESH_MAX) {
      autoSeconds.value = String(redosRefresh.seconds);
      return;
    }
    redosRefresh.seconds = value;
    saveRedosRefresh();
    syncAutoPicker();
    scheduleRefresh();
  });
  function syncAutoPicker() {
    autoState.textContent = redosRefresh.enabled ? `${redosRefresh.seconds}s` : 'off';
    autoToggle.checked = redosRefresh.enabled;
    autoSeconds.value = String(redosRefresh.seconds);
    autoSeconds.disabled = !redosRefresh.enabled;
  }
  const refreshPicker = h('details', { class: 'refresh-picker' },
    h('summary', { class: 'btn2 refresh-btn' },
      h('svg', { class: 'refresh-icon', viewBox: '0 0 24 24', fill: 'none', stroke: 'currentColor', 'stroke-width': '1.5', 'stroke-linecap': 'round', 'stroke-linejoin': 'round', 'aria-hidden': 'true' },
        h('path', { d: 'M21 12a9 9 0 1 1-2.64-6.36' }),
        h('path', { d: 'M21 3v6h-6' })),
      'Auto ', autoState),
    h('div', { class: 'refresh-pop' },
      h('div', { class: 'refresh-title' }, 'Auto refresh'),
      h('div', { class: 'refresh-row' },
        h('label', { class: 'refresh-toggle' },
          autoToggle, h('span', { class: 'tr' }), h('span', {}, 'Enabled'))),
      h('label', { class: 'refresh-row refresh-field' },
        h('span', { class: 'refresh-label' }, 'Every'),
        h('span', { class: 'refresh-unit' }, autoSeconds, h('span', {}, 'seconds'))),
      h('div', { class: 'refresh-foot' },
        h('button', { type: 'button', class: 'refresh-now', onclick: () => refreshList(false) }, 'Refresh now'))));
  syncAutoPicker();

  const colCount = h('span', { class: 'col-count' });
  const colRows = REDOS_COLUMNS.map(c => {
    const box = h('input', { type: 'checkbox', class: 'col-check' });
    box.addEventListener('change', () => {
      if (box.checked) {
        redosCols.add(c.key);
      } else if (redosCols.size > 1) {
        redosCols.delete(c.key);
      } else {
        box.checked = true;
        return;
      }
      saveRedosCols();
      syncColPicker();
      renderList();
    });
    const mark = h('span', { class: 'col-box', 'aria-hidden': 'true' },
      h('svg', { viewBox: '0 0 12 12', fill: 'none', stroke: 'currentColor', 'stroke-width': '1.8', 'stroke-linecap': 'round', 'stroke-linejoin': 'round' },
        h('path', { d: 'M2.5 6.2 5 8.6 9.5 3.6' })));
    const row = h('label', { class: 'col-opt' }, box, mark, h('span', { class: 'col-opt-label' }, c.label));
    return { key: c.key, box, row };
  });
  function syncColPicker() {
    colCount.textContent = String(redosCols.size);
    for (const { key, box } of colRows) {
      const on = redosCols.has(key);
      box.checked = on;
      box.disabled = on && redosCols.size === 1;
    }
  }
  const colPicker = h('details', { class: 'col-picker' },
    h('summary', { class: 'btn2 col-btn' },
      h('svg', { class: 'col-icon', viewBox: '0 0 24 24', fill: 'none', stroke: 'currentColor', 'stroke-width': '1.5', 'stroke-linecap': 'round', 'stroke-linejoin': 'round', 'aria-hidden': 'true' },
        h('rect', { x: 3, y: 3, width: 18, height: 18, rx: 2 }),
        h('path', { d: 'M9 3v18M15 3v18' })),
      'Columns ', colCount),
    h('div', { class: 'col-pop' },
      h('div', { class: 'col-pop-title' }, 'Visible columns'),
      h('div', { class: 'col-list' }, colRows.map(r => r.row)),
      h('div', { class: 'col-pop-foot' },
        h('button', {
          type: 'button', class: 'col-reset',
          onclick: () => {
            redosCols = new Set(REDOS_DEFAULT_COLS);
            saveRedosCols();
            syncColPicker();
            renderList();
          },
        }, 'Reset to defaults'))));
  syncColPicker();

  const head = h('div', { class: 'page-head' },
    h('div', {},
      h('h1', {}, 'RedOS'),
      sub),
    h('div', { class: 'page-actions' },
      h('div', { class: 'search-wrap' },
        h('svg', { viewBox: '0 0 24 24', fill: 'none', stroke: 'currentColor', 'stroke-width': '1.5', 'stroke-linecap': 'round', 'stroke-linejoin': 'round', 'aria-hidden': 'true' }, h('circle', { cx: '11', cy: '11', r: '7' }), h('path', { d: 'm20 20-3.5-3.5' })),
        search),
      refreshPicker,
      colPicker));

  render(head, listBox);
  renderList();
  scheduleRefresh();
}

/* ---------- router ---------- */
let routeSeq = 0;
async function route() {
  const seq = ++routeSeq;
  clearRedosRefreshTimer();
  const [p, id] = location.hash.slice(2).split('/');
  const active = p === 'devices' || p === 'device' ? 'devices' : p === 'redos' ? 'redos' : '';
  document.querySelectorAll('.nav a[data-nav]').forEach(a => a.classList.toggle('on', a.dataset.nav === active));
  try {
    if (p === 'subnet') await subnetView(+id);
    else if (p === 'devices') await devicesView(id);
    else if (p === 'device') await devicesView(id);
    else if (p === 'redos') await redosView();
    else await subnetsView();
  } catch (e) {
    if (seq === routeSeq) render(h('div', { class: 'empty' }, h('strong', {}, 'Something went wrong'), e.message));
  }
}

document.getElementById('about-btn').addEventListener('click', openAboutModal);
addEventListener('hashchange', route);
route();
