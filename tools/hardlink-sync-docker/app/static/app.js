async function getJSON(url) {
  const res = await fetch(url);
  if (!res.ok) throw new Error('HTTP ' + res.status);
  return res.json();
}

function nlJoin(arr) {
  return (arr || []).join('\n');
}

function splitLines(text) {
  return (text || '').split('\n').map(s => s.trim()).filter(Boolean);
}

async function refreshStatus() {
  try {
    const port = await getJSON('/api/port');
    document.getElementById('port').textContent = port.port;
  } catch {}

  try {
    const s = await getJSON('/api/status');
    document.getElementById('running').textContent = s.running ? 'yes' : 'no';
    document.getElementById('last_start').textContent = s.last_run_start || '-';
    document.getElementById('last_end').textContent = s.last_run_end || '-';
    document.getElementById('last_rc').textContent = (s.last_return_code === null || s.last_return_code === undefined) ? '-' : s.last_return_code;
  } catch {}

  try {
    const l = await getJSON('/api/logs');
    const pre = document.getElementById('logs');
    pre.textContent = (l.log || []).join('\n');
  } catch {}
}

async function loadConfig() {
  try {
    const c = await getJSON('/api/config');
    const cfg = c.config || {};
    document.getElementById('sources').value = nlJoin(cfg.sources || []);
    document.getElementById('destination').value = cfg.destination || '';
    document.getElementById('method').value = cfg.method || 'hardlink';
    document.getElementById('cross_device').checked = !!cfg.cross_device;
    document.getElementById('delay_seconds').value = cfg.delay_seconds || 0;
    document.getElementById('exclude_patterns').value = (cfg.exclude_patterns || []).join(',');
    document.getElementById('schedule_interval_minutes').value = cfg.schedule_interval_minutes || 60;
    document.getElementById('log_retention_days').value = cfg.log_retention_days || 7;
  } catch (e) {
    console.error('load config', e);
  }
}

async function saveConfig(ev) {
  ev.preventDefault();
  const cfg = {
    sources: splitLines(document.getElementById('sources').value),
    destination: document.getElementById('destination').value,
    method: document.getElementById('method').value,
    cross_device: document.getElementById('cross_device').checked,
    delay_seconds: parseInt(document.getElementById('delay_seconds').value || '0', 10),
    exclude_patterns: (document.getElementById('exclude_patterns').value || '').split(',').map(s => s.trim()).filter(Boolean),
    schedule_interval_minutes: parseInt(document.getElementById('schedule_interval_minutes').value || '60', 10),
    log_retention_days: parseInt(document.getElementById('log_retention_days').value || '7', 10)
  };
  const msg = document.getElementById('cfgMsg');
  msg.textContent = '';
  try {
    const res = await fetch('/api/config', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(cfg)
    });
    const data = await res.json();
    if (!res.ok || !data.ok) throw new Error(data.error || ('HTTP ' + res.status));
    msg.textContent = 'Saved';
    msg.className = 'msg ok';
  } catch (e) {
    msg.textContent = 'Error: ' + (e.message || e);
    msg.className = 'msg err';
  }
}

async function runNow() {
  try {
    const res = await fetch('/api/run', { method: 'POST' });
    await res.json();
    setTimeout(refreshStatus, 500);
  } catch (e) {}
}

function init() {
  document.getElementById('cfgForm').addEventListener('submit', saveConfig);
  document.getElementById('runNow').addEventListener('click', runNow);
  loadConfig();
  refreshStatus();
  setInterval(refreshStatus, 2000);
}

window.addEventListener('DOMContentLoaded', init);
