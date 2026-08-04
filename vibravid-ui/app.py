from flask import Flask, render_template_string, request, jsonify, Response
import subprocess, os, json, requests, re, threading, time, uuid
from urllib.parse import urlparse, urlunparse

app = Flask(__name__)
DOMAINS_FILE = "/app/Conf/domains.json"
STATUS_DIR = "/tmp/vibravid_status"
os.makedirs(STATUS_DIR, exist_ok=True)

# -------------------------------------------------------
# Job store: job_id -> dict con phase, percent, speed, eta
# -------------------------------------------------------
jobs = {}
job_procs = {}   # job_id -> subprocess.Popen (separato perché non è JSON-serializzabile)
jobs_lock = threading.Lock()

HTML = '''<!DOCTYPE html>
<html lang="it">
<head>
<meta charset="UTF-8">
<meta name="viewport" content="width=device-width, initial-scale=1, viewport-fit=cover">
<title>VibraVid</title>
<link rel="preconnect" href="https://fonts.googleapis.com">
<link href="https://fonts.googleapis.com/css2?family=Inter:wght@400;500;600;700&display=swap" rel="stylesheet">
<style>
:root {
  --bg: #eef1f8;
  --card: #ffffff;
  --surface: #f4f6fd;
  --border: #dde3f0;
  --border-focus: #4f7cff;
  --accent: #4f7cff;
  --accent-lt: #e0e9ff;
  --accent2: #06b6d4;
  --text: #1a2338;
  --text2: #5c6b88;
  --text3: #9aa5be;
  --success: #10b981;
  --error: #ef4444;
  --warn: #f59e0b;
  --tray: #0f172a;
  --tray-b: #1e293b;
  --tray-t: #94a3b8;
  --r: 18px; --r-sm: 12px; --r-xs: 8px;
  --sh: 0 4px 24px rgba(79,124,255,.08), 0 1px 4px rgba(0,0,0,.05);
  --sh-sm: 0 2px 8px rgba(0,0,0,.06);
  --tr: .16s ease;
}
*, *::before, *::after { box-sizing: border-box; margin: 0; padding: 0; }
body {
  font-family: 'Inter', -apple-system, BlinkMacSystemFont, sans-serif;
  background: var(--bg);
  color: var(--text);
  min-height: 100vh;
  padding: 32px 16px 110px;
  display: flex; flex-direction: column; align-items: center;
}
/* ─── TYPOGRAPHY ─── */
h1 { font-size: 1.55rem; font-weight: 700; letter-spacing: -.5px; margin-bottom: 24px; }
h2 { font-size: 1.1rem; font-weight: 600; margin-bottom: 4px; }
.subtitle { color: var(--text2); font-size: .875rem; margin-bottom: 20px; }
/* ─── CARD ─── */
.card {
  background: var(--card);
  border-radius: var(--r);
  box-shadow: var(--sh);
  width: 100%; max-width: 560px;
  padding: 28px 24px;
  margin-bottom: 32px;
}
/* ─── SITE SELECTOR ─── */
.site-selector {
  display: flex; gap: 6px; margin-bottom: 16px;
  background: var(--surface); padding: 4px; border-radius: var(--r-sm);
}
.site-flag {
  flex: 1; cursor: pointer; padding: 10px 12px; border-radius: 9px;
  background: transparent; color: var(--text2); font-weight: 600;
  font-size: .85rem; text-align: center; transition: var(--tr); user-select: none;
}
.site-flag.active { background: var(--card); color: var(--accent); box-shadow: var(--sh-sm); }
/* ─── INPUT ─── */
input[type="text"] {
  width: 100%; padding: 13px 15px; margin: 12px 0 14px;
  background: var(--surface); color: var(--text);
  border: 1.5px solid var(--border); border-radius: var(--r-sm);
  font-size: 1rem; font-family: inherit; outline: none;
  transition: border-color var(--tr), box-shadow var(--tr);
}
input[type="text"]:focus { border-color: var(--accent); box-shadow: 0 0 0 3px rgba(79,124,255,.13); }
input[type="text"]::placeholder { color: var(--text3); }
/* ─── LANG ─── */
.lang-selector { display: flex; justify-content: center; gap: 8px; margin-bottom: 16px; }
.lang-flag {
  cursor: pointer; padding: 6px 18px; border-radius: 20px;
  background: var(--surface); color: var(--text3); font-weight: 600;
  font-size: .83rem; border: 1.5px solid transparent; transition: var(--tr); user-select: none;
}
.lang-flag.active { color: var(--accent); border-color: var(--accent); background: var(--accent-lt); }
/* ─── TABS ─── */
.tabs { display: flex; margin-bottom: 16px; border-bottom: 2px solid var(--border); }
.tab-btn {
  flex: 1; background: transparent; border: none; padding: 11px;
  font-size: .92rem; color: var(--text3); cursor: pointer; font-weight: 600;
  font-family: inherit; border-bottom: 3px solid transparent;
  margin-bottom: -2px; transition: var(--tr);
}
.tab-btn.active { color: var(--accent); border-bottom-color: var(--accent); }
.tab-btn:hover:not(.active) { color: var(--text2); }
/* ─── BUTTONS ─── */
button {
  width: 100%; padding: 13px; font-weight: 600; cursor: pointer;
  border: none; border-radius: var(--r-sm); font-size: .92rem;
  font-family: inherit; margin-top: 10px;
  transition: transform var(--tr), box-shadow var(--tr), background var(--tr);
}
button:active { transform: scale(.98); }
.btn-primary {
  background: var(--accent); color: #fff;
  box-shadow: 0 4px 14px rgba(79,124,255,.28);
}
.btn-primary:hover { background: #3a6aec; transform: translateY(-1px); box-shadow: 0 6px 20px rgba(79,124,255,.38); }
.btn-secondary {
  background: var(--surface); color: var(--text2);
  border: 1.5px solid var(--border); margin-top: 12px;
}
.btn-secondary:hover { background: var(--border); }
.result-btn {
  background: var(--surface); color: var(--text);
  border: 1.5px solid var(--border); text-align: left;
  display: flex; justify-content: space-between; align-items: center;
  padding: 13px 15px; margin-bottom: 8px; border-radius: var(--r-sm); font-size: .9rem;
}
.result-btn:hover { border-color: var(--accent); background: var(--accent-lt); }
.result-btn::after { content: '\203A'; color: var(--text3); font-size: 1.3em; }
/* ─── ACCORDION ─── */
.accordion {
  background: var(--surface); cursor: pointer; padding: 13px 15px;
  width: 100%; text-align: left; border: 1.5px solid var(--border);
  border-radius: var(--r-sm); font-weight: 600; font-size: .9rem;
  margin-top: 8px; display: flex; justify-content: space-between; align-items: center;
  color: var(--text); transition: var(--tr); font-family: inherit;
}
.accordion:hover { border-color: var(--accent); }
.accordion.active {
  background: var(--accent-lt); border-color: var(--accent); color: var(--accent);
  border-bottom: none; border-radius: var(--r-sm) var(--r-sm) 0 0;
}
.panel {
  padding: 16px; display: none;
  background: var(--surface); border: 1.5px solid var(--accent);
  border-top: none; border-radius: 0 0 var(--r-sm) var(--r-sm); margin-bottom: 2px;
}
/* ─── SEASON TOOLS ─── */
.season-tools { display: flex; gap: 8px; margin-bottom: 13px; padding-bottom: 12px; border-bottom: 1px solid var(--border); }
.btn-tool { flex: 1; padding: 8px; font-size: .8rem; background: var(--border); color: var(--text2); border-radius: var(--r-xs); margin: 0; box-shadow: none; }
.btn-tool.all { background: var(--accent-lt); color: var(--accent); }
/* ─── EPISODE GRID ─── */
.ep-grid { display: grid; grid-template-columns: repeat(auto-fill, minmax(42px, 1fr)); gap: 6px; }
.ep-box {
  background: var(--card); border: 1.5px solid var(--border);
  border-radius: var(--r-xs); padding: 10px 0; cursor: pointer;
  font-weight: 600; font-size: .85rem; text-align: center; transition: var(--tr); user-select: none;
}
.ep-box:hover { border-color: var(--accent); color: var(--accent); }
.ep-box.selected { background: var(--accent); border-color: var(--accent); color: #fff; }
/* ─── SCROLLABLES ─── */
#results-list, #accordion-container { max-height: 430px; overflow-y: auto; margin-bottom: 12px; }
#results-list::-webkit-scrollbar, #accordion-container::-webkit-scrollbar { width: 4px; }
#results-list::-webkit-scrollbar-thumb, #accordion-container::-webkit-scrollbar-thumb { background: var(--border); border-radius: 4px; }
/* ─── LOADER ─── */
.loader {
  border: 3px solid var(--border); border-top-color: var(--accent);
  border-radius: 50%; width: 30px; height: 30px;
  animation: spin .8s linear infinite; margin: 28px auto;
}
@keyframes spin { to { transform: rotate(360deg); } }
/* ─── JOB CARD ─── */
.job-card {
  background: var(--surface); border: 1.5px solid var(--border);
  border-radius: var(--r-sm); padding: 16px; margin-bottom: 12px; text-align: left;
}
.job-title { font-weight: 600; color: var(--text); font-size: .93rem; flex: 1; min-width: 0; }
.job-meta { font-size: .78rem; color: var(--text2); margin: 8px 0 10px; display: flex; gap: 10px; flex-wrap: wrap; }
.job-meta span { display: flex; align-items: center; gap: 3px; }
/* ─── PHASE BADGE ─── */
.job-phase {
  font-size: .7rem; font-weight: 700; text-transform: uppercase; letter-spacing: .6px;
  padding: 3px 10px; border-radius: 20px; background: var(--border); color: var(--text2); white-space: nowrap;
}
.job-phase.SCARICAMENTO { background: var(--accent-lt); color: var(--accent); }
.job-phase.COMPLETATO   { background: #d1fae5; color: #065f46; }
.job-phase.ERRORE       { background: #fee2e2; color: #991b1b; }
.job-phase.CONVERSIONE  { background: #fef3c7; color: #92400e; }
.job-phase.RICERCA      { background: #ede9fe; color: #5b21b6; }
/* ─── PROGRESS BAR ─── */
.prog-bg { width: 100%; background: var(--border); border-radius: 99px; overflow: hidden; margin-top: 6px; }
.prog-fill {
  height: 7px; border-radius: 99px;
  background: linear-gradient(90deg, var(--accent), var(--accent2));
  transition: width .4s ease;
}
.prog-fill.error { background: var(--error); }
.prog-fill.done  { background: var(--success); }
.prog-pct { font-size: .76rem; color: var(--text3); text-align: right; margin-top: 4px; font-weight: 500; }
/* ─── CANCEL BTN (inline) ─── */
.btn-x {
  background: transparent; border: none; color: var(--error);
  font-size: .95rem; cursor: pointer; padding: 3px 5px; line-height: 1;
  width: auto; margin: 0; border-radius: var(--r-xs);
  transition: background var(--tr);
}
.btn-x:hover { background: #fee2e2; transform: none; }
/* ─── TRAY ─── */
#dl-tray {
  position: fixed; bottom: 0; left: 0; right: 0;
  background: var(--tray); color: var(--tray-t); z-index: 200;
  transition: transform .28s cubic-bezier(.4,0,.2,1);
  transform: translateY(100%);
  box-shadow: 0 -4px 24px rgba(0,0,0,.25);
  padding-bottom: env(safe-area-inset-bottom, 0);
}
#dl-tray.visible { transform: translateY(0); }
#tray-header {
  display: flex; justify-content: space-between; align-items: center;
  padding: 11px 20px; cursor: pointer; user-select: none;
  border-bottom: 1px solid var(--tray-b);
}
#tray-header span { font-size: .75rem; font-weight: 700; letter-spacing: 1px; }
#tray-body { max-height: 180px; overflow-y: auto; padding: 8px 20px; }
.tray-job { padding: 8px 0; border-bottom: 1px solid var(--tray-b); }
.tray-job:last-child { border-bottom: none; }
.tray-row { display: flex; justify-content: space-between; align-items: center; margin-bottom: 5px; font-size: .78rem; gap: 8px; }
.tray-name { white-space: nowrap; overflow: hidden; text-overflow: ellipsis; color: #e2e8f0; font-weight: 500; flex: 1; min-width: 0; }
.tray-right { white-space: nowrap; color: var(--tray-t); font-size: .82em; }
.tray-bar-bg { height: 3px; background: var(--tray-b); border-radius: 2px; }
.tray-bar-fill { height: 3px; border-radius: 2px; background: linear-gradient(90deg, var(--accent), var(--accent2)); transition: width .4s; }
.tray-bar-fill.done  { background: var(--success); }
.tray-bar-fill.error { background: var(--error); }
#tray-toggle-icon { transition: transform .3s; font-size: .8rem; }
#tray-toggle-icon.open { transform: rotate(180deg); }
/* ─── DOMAIN PANEL ─── */
.domain-panel { background: #fff5f5; padding: 20px; border-radius: var(--r-sm); border: 1.5px solid #fca5a5; }
.domain-btns { display: flex; gap: 8px; }
.domain-btns button { margin-top: 0; }
/* ─── RESPONSIVE ─── */
@media (max-width: 600px) {
  body { padding: 16px 12px 110px; }
  .card { padding: 20px 16px; }
  h1 { font-size: 1.35rem; }
  .site-flag { font-size: .8rem; padding: 9px 8px; }
  .job-meta { gap: 7px; }
  input[type="text"] { font-size: 16px; }
  #tray-body { max-height: 220px; }
}
@supports (padding-bottom: env(safe-area-inset-bottom)) {
  body { padding-bottom: calc(110px + env(safe-area-inset-bottom)); }
}
</style>
</head>
<body>

<div id="dl-tray">
  <div id="tray-header" onclick="toggleTray()">
    <span>&#9660; DOWNLOAD ATTIVI (<span id="tray-count">0</span>)</span>
    <span id="tray-toggle-icon">&#9650;</span>
  </div>
  <div id="tray-body"></div>
</div>

<div class="card">
<h1>VibraVid</h1>

<div id="search-box">
  <div class="site-selector">
    <span class="site-flag active" id="site-sc" onclick="setSite('streamingcommunity')">StreamingCommunity</span>
    <span class="site-flag" id="site-mi" onclick="setSite('mediasetinfinity')">Mediaset</span>
    <span class="site-flag" id="site-au" onclick="setSite('animeunity')">AnimeUnity</span>
  </div>
  <input type="text" id="ricerca" placeholder="Cerca serie o film..." autofocus onkeypress="if(event.key===\'Enter\')fetchResults()">
  <div class="lang-selector" id="lang-container">
    <span class="lang-flag active" id="lang-IT" onclick="setLang(\'IT\')">🇮🇹 Ita</span>
    <span class="lang-flag" id="lang-EN" onclick="setLang(\'EN\')">🇬🇧 Eng</span>
  </div>
  <button onclick="fetchResults()" id="btn-cerca" class="btn-primary">CERCA</button>
  <button onclick="apriPannelloDominio()" class="btn-secondary" style="font-size:.88rem;">⚙ CAMBIA DOMINIO</button>
</div>

<div id="error-container" style="display:none;margin-top:16px;">
  <div class="domain-panel">
    <p style="color:#dc2626;font-weight:700;margin-bottom:8px;font-size:1rem;" id="error-text">Aggiornamento Dominio</p>
    <p style="margin-bottom:14px;color:#7f1d1d;font-size:.87rem;">Cerca in automatico o inserisci l\'estensione per <b id="error-site-name">StreamingCommunity</b>:</p>
    <input type="text" id="new-domain-input" placeholder="Es. pet, to, network" style="margin-bottom:10px;">
    <div class="domain-btns">
      <button onclick="cercaDominioAutomatico()" id="btn-auto-update" class="btn-primary" style="background:#1e3a5f;font-size:.85rem;">AUTO</button>
      <button onclick="salvaNuovoDominio()" class="btn-primary" style="background:#dc2626;font-size:.85rem;">SALVA</button>
    </div>
    <p id="update-status" style="font-size:.9rem;margin-top:12px;font-weight:600;"></p>
    <button onclick="location.reload()" class="btn-secondary">CHIUDI</button>
  </div>
</div>

<div id="results-box" style="display:none;">
  <div class="tabs" id="type-tabs">
    <button class="tab-btn active" id="tab-tv" onclick="setTab(\'tv\')">📺 Serie TV</button>
    <button class="tab-btn" id="tab-movie" onclick="setTab(\'movie\')">🎬 Film</button>
  </div>
  <div id="results-list"></div>
  <button onclick="location.reload()" class="btn-secondary">↩ NUOVA RICERCA</button>
</div>

<div id="tv-options-box" style="display:none;">
  <h2 id="tv-title">Titolo</h2>
  <p class="subtitle">Seleziona gli episodi da scaricare</p>
  <div id="accordion-container"><div class="loader"></div></div>
  <button id="btn-start-tv" class="btn-primary" style="display:none;" onclick="startDownloadTV()">⬇ AVVIA DOWNLOAD</button>
  <button onclick="location.reload()" class="btn-secondary">ANNULLA</button>
</div>

<div id="monitor" style="display:none;">
  <h2 id="monitor-title">Download in corso</h2>
  <p class="subtitle">I download proseguono anche se torni alla ricerca</p>
  <div id="monitor-jobs"></div>
  <button onclick="goHome()" class="btn-secondary" style="margin-top:8px;">↩ NUOVA RICERCA</button>
</div>

</div>

<script>
// ---- Stato globale ----
let currentLang = 'IT';
let currentTab = 'tv';
let currentSite = 'streamingcommunity';
let allResults = [];
let globalRawTitle = '';
let globalDisplayTitle = '';
let seasonsDataMap = {};
let currentQuery = '';
let currentJobIds = [];   // job id avviati nell\'ultima sessione
let allJobs = {};         // snapshot live da SSE
let trayOpen = true;

// ---- SSE ----
function cancelJob(jobId) {
  if (!confirm('Annullare il download?')) return;
  fetch(`/api/cancel/${jobId}`, {method: 'POST'})
    .catch(err => console.error('Errore annullamento:', err));
}

function startSSE() {
  const es = new EventSource('/api/events');
  es.onmessage = (e) => {
    allJobs = JSON.parse(e.data);
    updateTray();
    updateMonitor();
  };
  es.onerror = () => setTimeout(startSSE, 3000);
}

// ---- TRAY ----
function toggleTray() {
  trayOpen = !trayOpen;
  document.getElementById('tray-body').style.display = trayOpen ? 'block' : 'none';
  document.getElementById('tray-toggle-icon').classList.toggle('open', trayOpen);
}

function phaseLabel(j) {
  if (j.phase === 'SCARICAMENTO') {
    let s = j.percent.toFixed(0) + '%';
    if (j.segments) s += ' · ' + j.segments;
    if (j.speed)    s += ' · ' + j.speed;
    if (j.eta)      s += ' · ETA ' + j.eta;
    return s;
  }
  return j.phase;
}

function updateTray() {
  const list = Object.values(allJobs);
  const tray = document.getElementById('dl-tray');
  if (list.length === 0) { tray.classList.remove('visible'); return; }

  document.getElementById('tray-count').innerText = list.filter(j => j.active).length || list.length;
  tray.classList.add('visible');

  const body = document.getElementById('tray-body');
  body.innerHTML = list.map(j => {
    const fillClass = j.phase === 'ERRORE' ? 'error' : (j.phase === 'COMPLETATO' ? 'done' : '');
    return `
      <div class="tray-job">
        <div class="tray-row">
          <span class="tray-name">${j.title}${j.episode && j.phase === 'SCARICAMENTO' ? ` · <span style="color:#64748b;">${j.episode}</span>` : ''}</span>
          <span style="display:flex;align-items:center;gap:8px;flex-shrink:0;">
            <span class="tray-right">${phaseLabel(j)}</span>
            ${j.active ? `<button onclick="cancelJob('${j.id}')" class="btn-x" title="Annulla">✕</button>` : ''}
          </span>
        </div>
        <div class="tray-bar-bg">
          <div class="tray-bar-fill ${fillClass}" style="width:${j.percent}%;"></div>
        </div>
      </div>`;
  }).join('');
}

// ---- MONITOR ----
function updateMonitor() {
  if (document.getElementById('monitor').style.display === 'none') return;
  if (currentJobIds.length === 0) return;

  const container = document.getElementById('monitor-jobs');
  const monJobs = currentJobIds.map(id => allJobs[id]).filter(Boolean);
  if (monJobs.length === 0) return;

  container.innerHTML = monJobs.map(j => {
    const fillClass = j.phase === 'ERRORE' ? 'error' : (j.phase === 'COMPLETATO' ? 'done' : '');
    const pct = j.percent || 0;
    return `
      <div class="job-card">
        <div style="display:flex;justify-content:space-between;align-items:flex-start;gap:8px;margin-bottom:6px;">
          <div class="job-title">${j.title}${j.episode && j.phase === 'SCARICAMENTO' ? `<br><span style="font-weight:500;font-size:.82rem;color:var(--text2);">↪ ${j.episode}</span>` : ''}</div>
          <div style="display:flex;align-items:center;gap:6px;flex-shrink:0;">
            <span class="job-phase ${j.phase}">${j.phase}</span>
            ${j.active ? `<button onclick="cancelJob('${j.id}')" class="btn-x" title="Annulla">✕</button>` : ''}
          </div>
        </div>
        ${j.phase === 'SCARICAMENTO' ? `
        <div class="job-meta">
          <span>📥 ${pct.toFixed(1)}%</span>
          ${j.segments  ? `<span>🎞 ${j.segments}</span>` : ''}
          ${j.speed     ? `<span>⚡ ${j.speed}</span>` : ''}
          ${j.file_size ? `<span>📦 ${j.file_size}</span>` : ''}
          ${j.eta       ? `<span>⏱ ETA ${j.eta}</span>` : ''}
        </div>` : ''}
        ${j.log && j.phase === 'ERRORE' ? `
        <details style="margin-bottom:8px;">
          <summary style="font-size:.82rem;color:var(--error);cursor:pointer;font-weight:600;">Dettagli errore ▸</summary>
          <div style="margin-top:6px;padding:8px 10px;background:#fff5f5;border:1px solid #fca5a5;border-radius:8px;font-size:.77rem;color:#991b1b;word-break:break-all;white-space:pre-wrap;max-height:150px;overflow-y:auto;">${j.log}</div>
        </details>` : ''}
        <div class="prog-bg">
          <div class="prog-fill ${fillClass}" style="width:${pct}%;"></div>
        </div>
        <div class="prog-pct">${pct.toFixed(0)}%</div>
      </div>`;
  }).join('');

  const allDone = monJobs.every(j => !j.active);
  if (allDone) {
    document.getElementById('monitor-title').innerText = 'Download terminati';
  }
}

// ---- NAVIGAZIONE ----
function goHome() {
  document.getElementById('monitor').style.display = 'none';
  document.getElementById('search-box').style.display = 'block';
  document.getElementById('ricerca').value = '';
  currentJobIds = [];
}

// ---- SITE / LANG / TAB ----
function setSite(site) {
  currentSite = site;
  document.getElementById('site-sc').classList.toggle('active', site === 'streamingcommunity');
  document.getElementById('site-mi').classList.toggle('active', site === 'mediasetinfinity');
  document.getElementById('site-au').classList.toggle('active', site === 'animeunity');
  // Lingua: solo SC la mostra (MI è sempre italiano, AU non ha selezione)
  document.getElementById('lang-container').style.display = (site === 'streamingcommunity') ? 'flex' : 'none';
  // Tab film/serie: SC e MI le mostrano, AU no
  document.getElementById('type-tabs').style.display = (site === 'animeunity') ? 'none' : 'flex';
  document.getElementById('results-box').style.display = 'none';
  document.getElementById('search-box').style.display = 'block';
  document.getElementById('error-container').style.display = 'none';
}
function setLang(lang) {
  currentLang = lang;
  document.getElementById('lang-IT').classList.toggle('active', lang === 'IT');
  document.getElementById('lang-EN').classList.toggle('active', lang === 'EN');
  if (allResults.length > 0) renderResults();
}
function setTab(tab) {
  currentTab = tab;
  document.getElementById('tab-tv').classList.toggle('active', tab === 'tv');
  document.getElementById('tab-movie').classList.toggle('active', tab === 'movie');
  if (allResults.length > 0) renderResults();
}

// ---- DOMINIO ----
function apriPannelloDominio() {
  const siteNames = {streamingcommunity: 'StreamingCommunity', mediasetinfinity: 'Mediaset Infinity', animeunity: 'AnimeUnity'};
  document.getElementById('error-container').style.display = 'block';
  document.getElementById('error-site-name').innerText = siteNames[currentSite] || currentSite;
  document.getElementById('error-text').innerText = 'Gestione Dominio';
  document.getElementById('update-status').innerText = '';
  // Mediaset Infinity non ha rotazione dominio: disabilita auto-update
  const btnAuto = document.getElementById('btn-auto-update');
  btnAuto.disabled = (currentSite === 'mediasetinfinity');
  btnAuto.style.opacity = (currentSite === 'mediasetinfinity') ? '0.4' : '1';
  document.getElementById('results-box').style.display = 'none';
  document.getElementById('search-box').style.display = 'none';
}
function cercaDominioAutomatico() {
  const statusText = document.getElementById('update-status');
  const btnAuto = document.getElementById('btn-auto-update');
  if (currentSite !== 'streamingcommunity') {
    statusText.style.color = '#721c24';
    statusText.innerText = 'La ricerca automatica è supportata solo per StreamingCommunity.';
    return;
  }
  statusText.style.color = '#334e68';
  statusText.innerText = 'Ricerca del nuovo dominio in corso...';
  btnAuto.innerText = 'ATTENDI...';
  btnAuto.disabled = true;
  fetch('/api/auto_update_domain', { method:'POST', headers:{'Content-Type':'application/json'}, body: JSON.stringify({site: currentSite}) })
    .then(r => r.json())
    .then(data => {
      btnAuto.innerText = 'CERCA IN AUTOMATICO';
      btnAuto.disabled = false;
      if (data.success) {
        statusText.style.color = 'green';
        statusText.innerText = data.message + ' La pagina si ricaricherà...';
        setTimeout(() => location.reload(), 2000);
      } else {
        statusText.style.color = '#721c24';
        statusText.innerText = 'Errore: ' + data.message;
      }
    })
    .catch(() => {
      btnAuto.innerText = 'CERCA IN AUTOMATICO';
      btnAuto.disabled = false;
      statusText.style.color = '#721c24';
      statusText.innerText = 'Errore di comunicazione col server.';
    });
}
function salvaNuovoDominio() {
  const nuovoDominio = document.getElementById('new-domain-input').value;
  const statusText = document.getElementById('update-status');
  if (!nuovoDominio) { statusText.style.color = '#721c24'; statusText.innerText = "Inserisci un'estensione valida (es. pet)!"; return; }
  statusText.style.color = '#334e68';
  statusText.innerText = 'Aggiornamento in corso...';
  fetch('/api/update_domain', { method:'POST', headers:{'Content-Type':'application/json'}, body: JSON.stringify({site: currentSite, new_domain: nuovoDominio}) })
    .then(r => r.json())
    .then(data => {
      if (data.success) {
        statusText.style.color = 'green';
        statusText.innerText = data.message + ' La pagina si ricaricherà...';
        document.getElementById('new-domain-input').value = '';
        setTimeout(() => location.reload(), 2000);
      } else {
        statusText.style.color = '#721c24';
        statusText.innerText = 'Errore: ' + data.error;
      }
    })
    .catch(() => { statusText.style.color = '#721c24'; statusText.innerText = 'Errore di comunicazione col server.'; });
}

// ---- RICERCA ----
function fetchResults() {
  const query = document.getElementById('ricerca').value;
  if (!query) return;
  currentQuery = query;
  document.getElementById('btn-cerca').innerText = 'RICERCA IN CORSO...';
  document.getElementById('error-container').style.display = 'none';

  fetch('/api/search', { method:'POST', headers:{'Content-Type':'application/x-www-form-urlencoded'}, body: new URLSearchParams({query, site: currentSite}) })
    .then(r => r.json())
    .then(data => {
      allResults = data;
      document.getElementById('search-box').style.display = 'none';
      if (allResults.length === 0 || (allResults[0] && allResults[0].error)) {
        apriPannelloDominio();
        document.getElementById('error-text').innerText = (allResults[0] && allResults[0].error) ? 'Errore Connessione!' : 'Nessun risultato. Dominio bloccato?';
        return;
      }
      document.getElementById('results-box').style.display = 'block';
      if (currentSite === 'streamingcommunity' || currentSite === 'mediasetinfinity') {
        setTab(allResults.some(i => i.type === 'tv' || i.type === 'show') ? 'tv' : 'movie');
      } else {
        renderResults();
      }
    })
    .catch(() => {
      document.getElementById('search-box').style.display = 'none';
      apriPannelloDominio();
      document.getElementById('error-text').innerText = 'Errore del server locale';
    });
}

function renderResults() {
  const list = document.getElementById('results-list');
  const siteNames = {streamingcommunity: 'StreamingCommunity', mediasetinfinity: 'Mediaset Infinity', animeunity: 'AnimeUnity'};
  const siteName = siteNames[currentSite] || currentSite;
  list.innerHTML = `<h3 style="margin-top:0;margin-bottom:20px;color:var(--text2);font-weight:normal;">Risultati per: <span style="color:var(--text);font-weight:bold;">"${currentQuery}"</span> su <span style="color:var(--accent);font-weight:bold;">${siteName}</span></h3>`;

  const filtered = allResults.filter(item => {
    if (currentSite === 'animeunity') return true;
    if (currentSite === 'mediasetinfinity') {
      // MI restituisce 'tv' o 'film', no filtro lingua
      return (currentTab === 'tv' && (item.type === 'tv' || item.type === 'show')) ||
             (currentTab === 'movie' && (item.type === 'film' || item.type === 'movie'));
    }
    // StreamingCommunity: filtra per tipo e lingua
    const typeMatch = (currentTab === 'tv' && (item.type === 'tv' || item.type === 'show')) ||
                      (currentTab === 'movie' && item.type === 'movie');
    const isIT = item.title.includes('[IT]');
    const isEN = item.title.includes('[EN]');
    const langMatch = (currentLang === 'IT' && !isEN) || (currentLang === 'EN' && !isIT);
    return typeMatch && langMatch;
  });

  if (filtered.length === 0) { list.innerHTML += "<p style='padding:20px;'>Nessun risultato per questa scheda o lingua.</p>"; return; }

  filtered.forEach(item => {
    const btn = document.createElement('button');
    btn.className = 'result-btn';
    const displayT = item.title.replace(' [IT]','').replace(' [EN]','');
    btn.innerHTML = `<span><b>${displayT}</b> (${item.year||'-'})</span>`;
    btn.onclick = () => handleSelection(displayT, displayT, item.type, item.url, item.episodes_count);
    list.appendChild(btn);
  });
}

// ---- SELEZIONE TITOLO ----
function handleSelection(rawT, dispT, type, url, epCount) {
  document.getElementById('results-box').style.display = 'none';
  globalRawTitle = rawT;
  globalDisplayTitle = dispT;

  if (currentSite === 'animeunity') {
    document.getElementById('tv-options-box').style.display = 'block';
    document.getElementById('tv-title').innerText = dispT;
    const c = parseInt(epCount) || 12;
    generateGrid([{season:1, episodes_count:c}]);

  } else if (currentSite === 'mediasetinfinity') {
    if (type === 'tv' || type === 'show') {
      document.getElementById('tv-options-box').style.display = 'block';
      document.getElementById('tv-title').innerText = dispT;
      // Passa l\'URL completo come media_id: il backend estrae il SE-id
      fetch('/api/tv_info', { method:'POST', headers:{'Content-Type':'application/x-www-form-urlencoded'},
        body: new URLSearchParams({media_id: url, slug: '', site: currentSite}) })
        .then(r => r.json()).then(data => generateGrid(data));
    } else {
      startDownloadMovie(rawT, dispT);
    }

  } else if (type === 'tv' || type === 'show') {
    document.getElementById('tv-options-box').style.display = 'block';
    document.getElementById('tv-title').innerText = dispT;
    const urlParts = url.split('/titles/')[1] || url;
    const mediaId = urlParts.split('-')[0];
    const slug = urlParts.substring(urlParts.indexOf('-')+1);
    fetch('/api/tv_info', { method:'POST', headers:{'Content-Type':'application/x-www-form-urlencoded'}, body: new URLSearchParams({media_id: mediaId, slug, site: currentSite}) })
      .then(r => r.json()).then(data => generateGrid(data));
  } else {
    startDownloadMovie(rawT, dispT);
  }
}

// ---- GRIGLIA STAGIONI/EPISODI ----
function generateGrid(data) {
  const container = document.getElementById('accordion-container');
  container.innerHTML = '';
  seasonsDataMap = {};
  if (data.length > 0 && data[0].error) { container.innerHTML = `<p style="color:#e06c75;">Errore: ${data[0].error}</p>`; return; }

  data.forEach(sd => {
    const s = sd.season;
    const eCount = sd.episodes_count;
    const epNames = Array.isArray(sd.episodes) ? sd.episodes : [];
    seasonsDataMap[s] = eCount;
    const accBtn = document.createElement('div');
    accBtn.className = 'accordion';
    accBtn.innerHTML = `<span>Stagione ${s} <span style="font-weight:normal;font-size:0.85em;">(${eCount} ep)</span></span>`;
    const panel = document.createElement('div');
    panel.className = 'panel';
    panel.innerHTML = `<div class="season-tools"><button class="btn-tool all" onclick="toggleAllGrid(${s},true)">Tutto</button><button class="btn-tool" onclick="toggleAllGrid(${s},false)">Azzera</button></div>`;
    const grid = document.createElement('div');
    grid.className = 'ep-grid';
    for (let e = 1; e <= eCount; e++) {
      const box = document.createElement('div');
      box.className = `ep-box ep-box-s${s}`;
      box.innerText = e;
      box.dataset.val = e;
      const epTitle = epNames[e - 1] || '';
      if (epTitle) {
        box.title = epTitle; // tooltip nativo al passaggio del mouse (desktop)
        box.dataset.title = epTitle;
      }
      box.onclick = function() {
        if (epLongPressFired) { epLongPressFired = false; return; }
        this.classList.toggle('selected');
      };
      // Su touch/mobile il tooltip nativo "title" non compare al tap: gestiamo
      // manualmente la pressione prolungata per mostrare il titolo dell'episodio.
      box.addEventListener('touchstart', function(ev) {
        epLongPressFired = false;
        const touch = ev.touches[0];
        clearTimeout(epLongPressTimer);
        epLongPressTimer = setTimeout(() => {
          epLongPressFired = true;
          showEpisodeTooltip(box, touch.clientX, touch.clientY);
          if (navigator.vibrate) navigator.vibrate(15);
        }, 450);
      }, { passive: true });
      box.addEventListener('touchend', function() {
        clearTimeout(epLongPressTimer);
        hideEpisodeTooltip();
      });
      box.addEventListener('touchmove', function() {
        clearTimeout(epLongPressTimer);
        hideEpisodeTooltip();
      });
      grid.appendChild(box);
    }
    panel.appendChild(grid);
    accBtn.onclick = function() {
      this.classList.toggle('active');
      const p = this.nextElementSibling;
      p.style.display = p.style.display === 'block' ? 'none' : 'block';
    };
    container.appendChild(accBtn);
    container.appendChild(panel);
  });
  document.getElementById('btn-start-tv').style.display = 'block';
}

// ---- TOOLTIP TITOLO EPISODIO (long-press touch) ----
let epLongPressTimer = null;
let epLongPressFired = false;
function showEpisodeTooltip(box, x, y) {
  const text = box.dataset.title;
  if (!text) return;
  let tip = document.getElementById('ep-tooltip');
  if (!tip) {
    tip = document.createElement('div');
    tip.id = 'ep-tooltip';
    tip.style.cssText = 'position:fixed;z-index:9999;background:#1a1a2e;color:#fff;padding:6px 10px;border-radius:6px;font-size:0.85em;max-width:220px;pointer-events:none;box-shadow:0 2px 8px rgba(0,0,0,0.35);';
    document.body.appendChild(tip);
  }
  tip.innerText = text;
  tip.style.display = 'block';
  const left = Math.min(Math.max(8, x - 100), window.innerWidth - 228);
  tip.style.left = left + 'px';
  tip.style.top = Math.max(8, y - 44) + 'px';
}
function hideEpisodeTooltip() {
  const tip = document.getElementById('ep-tooltip');
  if (tip) tip.style.display = 'none';
}

function toggleAllGrid(s, sel) {
  document.querySelectorAll(`.ep-box-s${s}`).forEach(b => sel ? b.classList.add('selected') : b.classList.remove('selected'));
}

// ---- AVVIO DOWNLOAD ----
async function startDownloadTV() {
  document.getElementById('tv-options-box').style.display = 'none';
  document.getElementById('monitor').style.display = 'block';
  document.getElementById('monitor-title').innerText = globalDisplayTitle;
  currentJobIds = [];
  document.getElementById('monitor-jobs').innerHTML = '<div class="loader"></div>';

  for (const s of Object.keys(seasonsDataMap)) {
    const boxes = document.querySelectorAll(`.ep-box-s${s}.selected`);
    if (boxes.length > 0) {
      const epList = (boxes.length === seasonsDataMap[s]) ? '*' : Array.from(boxes).map(b => b.dataset.val).join(',');
      const resp = await fetch('/api/start', { method:'POST', headers:{'Content-Type':'application/x-www-form-urlencoded'},
        body: new URLSearchParams({ricerca: globalRawTitle, stagione: s, episodio: epList, site: currentSite}) });
      const data = await resp.json();
      currentJobIds.push(data.job_id);
    }
  }
  document.getElementById('monitor-jobs').innerHTML = '';
  updateMonitor();
}

async function startDownloadMovie(rawT, dispT) {
  document.getElementById('tv-options-box').style.display = 'none';
  document.getElementById('monitor').style.display = 'block';
  document.getElementById('monitor-title').innerText = dispT;
  currentJobIds = [];
  document.getElementById('monitor-jobs').innerHTML = '<div class="loader"></div>';

  const resp = await fetch('/api/start', { method:'POST', headers:{'Content-Type':'application/x-www-form-urlencoded'},
    body: new URLSearchParams({ricerca: rawT, stagione: '*', episodio: '*', site: currentSite}) });
  const data = await resp.json();
  currentJobIds.push(data.job_id);
  document.getElementById('monitor-jobs').innerHTML = '';
  updateMonitor();
}

// ---- AVVIO ----
startSSE();
</script></body></html>'''

# -------------------------------------------------------
# Funzione di aggiornamento dominio (invariata)
# -------------------------------------------------------
def perform_auto_update(site_key):
    if site_key.lower() != "streamingcommunity":
        return False, f"Ricerca automatica non supportata per {site_key}."
    try:
        headers = {"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64)"}
        response = requests.get("https://www.streaming-community.school", headers=headers, timeout=15)
        if response.status_code == 200:
            match = re.search(r'href=["\'](https?://(?:www\.)?streamingcommunity[^"\'/]+)/?["\']', response.text)
            if match:
                new_full_url = match.group(1)
                new_tld = new_full_url.split('.')[-1]
                if os.path.exists(DOMAINS_FILE):
                    with open(DOMAINS_FILE, 'r') as f:
                        domains = json.load(f)
                else:
                    domains = {}
                key = "streamingcommunity"
                if key not in domains or not isinstance(domains[key], dict):
                    domains[key] = {}
                current_tld = domains[key].get("domain", "")
                if current_tld != new_tld:
                    domains[key]["domain"] = new_tld
                    domains[key]["full_url"] = new_full_url + "/"
                    with open(DOMAINS_FILE, 'w') as f:
                        json.dump(domains, f, indent=4)
                    return True, f"Trovato e aggiornato al dominio: .{new_tld}"
                else:
                    return True, f"Il dominio in uso (.{current_tld}) è già l'ultimo disponibile!"
            return False, "Nessun link funzionante trovato nella pagina di backup."
        else:
            return False, f"Il sito di backup ha risposto con errore {response.status_code}."
    except Exception as e:
        return False, f"Errore di rete durante lo scraping: {str(e)}"

def domain_updater_job():
    while True:
        success, msg = perform_auto_update("streamingcommunity")
        if success and "aggiornato al dominio" in msg:
            print(f"[AUTO-UPDATE] {msg}")
        time.sleep(900)

# -------------------------------------------------------
# Parsing progress yt-dlp
# -------------------------------------------------------
_ANSI_RE = re.compile(r'\x1B(?:[@-Z\\-_]|\[[0-?]*[ -/]*[@-~])')

def strip_ansi(line):
    return _ANSI_RE.sub('', line).strip()

def parse_progress(line):
    """
    Prova a estrarre info di progresso da una riga di output.
    Supporta il formato VIBRAVID_PROGRESS emesso dal monkey-patch in manual.py,
    il formato standard yt-dlp e il formato Rich di VibraVid come fallback.
    Ritorna un dict con i campi da aggiornare, oppure None.
    """
    clean = strip_ansi(line)

    # Formato principale: VIBRAVID_PROGRESS|{"pct":45.2,"speed":"5MB/s","size":"...","segments":"24/355"}
    # Emesso dal monkey-patch in manual.py ad ogni aggiornamento di progresso.
    if 'VIBRAVID_PROGRESS|' in clean:
        try:
            payload = clean[clean.index('VIBRAVID_PROGRESS|') + len('VIBRAVID_PROGRESS|'):]
            data = json.loads(payload)
            pct = float(data.get('pct', 0))
            return {
                'phase': 'SCARICAMENTO',
                'percent': round(pct, 1),
                'speed': data.get('speed') or '',
                'file_size': data.get('size') or '',
                'segments': data.get('segments') or '',
                'eta': '',
            }
        except Exception:
            pass

    # Formato standard yt-dlp: [download]  45.3% of 1.23GiB at 2.34MiB/s ETA 00:32
    m = re.search(
        r'\[download\]\s+(\d+\.?\d*)%(?:\s+of\s+~?([\S]+))?(?:\s+at\s+([\S]+))?(?:\s+ETA\s+(\S+))?',
        clean
    )
    if m:
        return {
            'phase': 'SCARICAMENTO',
            'percent': float(m.group(1)),
            'file_size': m.group(2) or '',
            'speed': m.group(3) or '',
            'eta': m.group(4) or '',
            'segments': '',
        }

    if re.search(r'\[Merger\]|\[ffmpeg\]|Merging formats', clean):
        return {'phase': 'CONVERSIONE', 'percent': 99.0}

    return None

# -------------------------------------------------------
# Thread che segue lo stdout del processo + status file
# -------------------------------------------------------
def watch_job(job_id, proc, status_file):
    """
    Legge lo stdout del sottoprocesso riga per riga
    e aggiorna jobs[job_id] in tempo reale.
    Parallelamente, un sotto-thread legge il file di stato
    scritto dallo script bash (formato FASE|messaggio).
    """
    PHASE_ORDER = ['ATTESA', 'RICERCA', 'SCARICAMENTO', 'CONVERSIONE',
                   'COPIA IN CORSO', 'COMPLETATO', 'ERRORE']

    pct_file = status_file + '.pct'

    def file_watcher():
        while True:
            with jobs_lock:
                if not jobs.get(job_id, {}).get('active', False):
                    return
            # --- Legge il file di stato (fase/messaggio) ---
            try:
                if os.path.exists(status_file):
                    txt = open(status_file, 'r').read().strip()
                    if '|' in txt:
                        phase, _, msg = txt.partition('|')
                        phase = phase.strip().upper()
                        if phase in PHASE_ORDER:
                            with jobs_lock:
                                j = jobs[job_id]
                                cur = PHASE_ORDER.index(j['phase']) if j['phase'] in PHASE_ORDER else 0
                                new = PHASE_ORDER.index(phase)
                                if new >= cur or phase == 'ERRORE':
                                    j['phase'] = phase
                                if msg:
                                    j['message'] = msg.strip()
            except Exception:
                pass
            # --- Legge il file di progresso scritto da manual.py ---
            # Formato: "pct|speed|size|segments|episode"  es. "6.8|5.2MB/s|34MB/500MB|24/355|Grimm S01E01"
            try:
                if os.path.exists(pct_file):
                    pct_txt = open(pct_file, 'r').read().strip()
                    if pct_txt:
                        parts = pct_txt.split('|', 4)
                        pct = float(parts[0])
                        with jobs_lock:
                            j = jobs[job_id]
                            if j.get('phase') not in ('COMPLETATO', 'ERRORE'):
                                j['percent'] = pct
                                j['phase'] = 'SCARICAMENTO'
                                if len(parts) > 1 and parts[1]:
                                    j['speed'] = parts[1]
                                if len(parts) > 2 and parts[2]:
                                    j['file_size'] = parts[2]
                                if len(parts) > 3 and parts[3]:
                                    j['segments'] = parts[3]
                                if len(parts) > 4 and parts[4]:
                                    j['episode'] = parts[4]
            except Exception:
                pass
            time.sleep(0.5)

    fw = threading.Thread(target=file_watcher, daemon=True)
    fw.start()

    def process_line(line):
        """Processa una singola riga di output (già privata di \r/\n)."""
        line = line.strip()
        if not line:
            return
        upd = parse_progress(line)
        if upd:
            with jobs_lock:
                jobs[job_id].update(upd)
            return
        # Formato FASE|messaggio scritto su stdout
        if '|' in line:
            parts = line.split('|', 1)
            if parts[0].strip().upper() in PHASE_ORDER:
                with jobs_lock:
                    jobs[job_id]['phase'] = parts[0].strip().upper()
                    jobs[job_id]['message'] = parts[1].strip()
                return
        with jobs_lock:
            jobs[job_id]['log'] = strip_ansi(line)[-200:]

    try:
        # Legge a chunk e divide su \r e \n così cattura le progress bar
        # che VibraVid sovrascrive con \r (carriage return) senza \n
        buf = ""
        while True:
            chunk = proc.stdout.read(512)
            if not chunk:
                if buf.strip():
                    process_line(buf)
                break
            buf += chunk
            parts = re.split(r'[\r\n]', buf)
            for part in parts[:-1]:   # tutte le righe complete
                process_line(part)
            buf = parts[-1]           # eventuale frammento incompleto
    except Exception:
        pass
    finally:
        proc.wait()
        with jobs_lock:
            j = jobs[job_id]
            j['active'] = False
            j['end_time'] = time.time()
            if j['phase'] not in ('COMPLETATO', 'ERRORE'):
                j['phase'] = 'COMPLETATO' if proc.returncode == 0 else 'ERRORE'
            if proc.returncode == 0:
                j['percent'] = 100.0

def cleanup_jobs():
    """Rimuove i job completati/errori dopo 5 minuti."""
    while True:
        time.sleep(60)
        cutoff = time.time() - 300
        with jobs_lock:
            to_del = [jid for jid, j in jobs.items()
                      if not j['active'] and (j.get('end_time') or 0) < cutoff]
            for jid in to_del:
                del jobs[jid]
                job_procs.pop(jid, None)
                sf = os.path.join(STATUS_DIR, f"{jid}.txt")
                for path in (sf, sf + '.pct'):
                    try:
                        os.remove(path)
                    except OSError:
                        pass

# -------------------------------------------------------
# Routes Flask
# -------------------------------------------------------

@app.route('/')
def index():
    return render_template_string(HTML)

@app.route('/api/search', methods=['POST'])
def search_api():
    try:
        env = os.environ.copy()
        env['VIBRA_SITE'] = request.form.get('site', 'streamingcommunity')
        result = subprocess.run(
            ["python3", "/app/search_json.py", request.form['query']],
            env=env, capture_output=True, text=True
        )
        # The script's real output is always the last printed line (a JSON blob).
        # Any earlier stray lines (import-time warnings, fallback logs, etc.) are
        # ignored instead of breaking json.loads() on the whole stdout.
        lines = [l for l in result.stdout.strip().splitlines() if l.strip()]
        return jsonify(json.loads(lines[-1]) if lines else [{"error": "Nessun output dallo script"}])
    except Exception as e:
        return jsonify([{"error": str(e)}])

@app.route('/api/tv_info', methods=['POST'])
def tv_info_api():
    try:
        env = os.environ.copy()
        env['VIBRA_SITE'] = request.form.get('site', 'streamingcommunity')
        result = subprocess.run(
            ["python3", "/app/get_episodes.py", request.form['media_id'], request.form['slug']],
            env=env, capture_output=True, text=True
        )
        # See /api/search: only the last stdout line is the actual JSON payload.
        lines = [l for l in result.stdout.strip().splitlines() if l.strip()]
        return jsonify(json.loads(lines[-1]) if lines else [{"error": "Nessun output dallo script"}])
    except Exception as e:
        return jsonify([{"error": str(e)}])

@app.route('/api/start', methods=['POST'])
def start_task():
    job_id = str(uuid.uuid4())[:8]
    title = request.form.get('ricerca', 'Download')
    site = request.form.get('site', 'streamingcommunity')
    stagione = request.form.get('stagione', '*')
    episodio = request.form.get('episodio', '*')

    # File di stato per questo specifico job
    # downloader.sh deve leggere la variabile d'ambiente STATUS_FILE
    status_file = os.path.join(STATUS_DIR, f"{job_id}.txt")
    with open(status_file, 'w') as f:
        f.write("RICERCA|Avvio ricerca...")

    env = os.environ.copy()
    env.update({
        "RICERCA": title,
        "STAGIONE": stagione,
        "EPISODI": episodio,
        "SITE": site,
        "STATUS_FILE": status_file,   # <-- il tuo downloader.sh deve usare questa var
    })

    proc = subprocess.Popen(
        ["/bin/bash", "/config/downloader.sh"],
        env=env,
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        text=True,
        bufsize=1,
    )

    # Costruisce etichetta leggibile
    label = title
    if stagione != '*':
        label += f" S{int(stagione):02d}"
        if episodio and episodio != '*':
            eps = episodio.split(',')
            label += (f"E{int(eps[0]):02d}" if len(eps) == 1 else f" ({len(eps)} ep)")

    with jobs_lock:
        jobs[job_id] = {
            'id': job_id,
            'title': label,
            'site': site,
            'phase': 'RICERCA',
            'percent': 0.0,
            'speed': '',
            'eta': '',
            'file_size': '',
            'segments': '',
            'episode': '',
            'message': 'Avvio...',
            'log': '',
            'active': True,
            'start_time': time.time(),
            'end_time': None,
        }

    with jobs_lock:
        job_procs[job_id] = proc

    t = threading.Thread(target=watch_job, args=(job_id, proc, status_file), daemon=True)
    t.start()

    return jsonify({"status": "started", "job_id": job_id})

@app.route('/api/jobs')
def get_jobs():
    with jobs_lock:
        return jsonify({jid: dict(j) for jid, j in jobs.items()})

@app.route('/api/cancel/<job_id>', methods=['POST'])
def cancel_job(job_id):
    with jobs_lock:
        j = jobs.get(job_id)
        if not j or not j.get('active'):
            return jsonify({"success": False, "error": "Job non trovato o già terminato"}), 404
        proc = job_procs.get(job_id)
    if proc:
        try:
            proc.kill()
        except Exception:
            pass
    with jobs_lock:
        if job_id in jobs:
            jobs[job_id]['phase'] = 'ERRORE'
            jobs[job_id]['active'] = False
            jobs[job_id]['end_time'] = time.time()
            jobs[job_id]['message'] = 'Annullato dall\'utente'
    return jsonify({"success": True})

@app.route('/api/events')
def sse_events():
    """
    Server-Sent Events: invia lo stato di tutti i job ogni 300ms.
    Il client si aggiorna in tempo reale senza polling.
    """
    def generate():
        last_data = ""
        while True:
            with jobs_lock:
                data = json.dumps({jid: dict(j) for jid, j in jobs.items()})
            if data != last_data:
                yield f"data: {data}\n\n"
                last_data = data
            time.sleep(0.3)

    return Response(
        generate(),
        mimetype='text/event-stream',
        headers={
            'Cache-Control': 'no-cache',
            'X-Accel-Buffering': 'no',   # disabilita buffering nginx
        }
    )

# Compat con vecchio codice (non più usato dal frontend nuovo)
@app.route('/api/status')
def get_status():
    with jobs_lock:
        active = [j for j in jobs.values() if j['active']]
        if active:
            j = active[-1]
            return jsonify({"phase": j['phase'], "message": j.get('message', '')})
    return jsonify({"phase": "ATTESA", "message": "In attesa..."})

@app.route('/api/auto_update_domain', methods=['POST'])
def auto_update_domain_api():
    data = request.json
    sito = data.get('site')
    success, message = perform_auto_update(sito)
    return jsonify({"success": success, "message": message})

@app.route('/api/update_domain', methods=['POST'])
def update_domain():
    data = request.json
    sito = data.get('site')
    nuovo_tld = data.get('new_domain')
    if not sito or not nuovo_tld:
        return jsonify({"success": False, "error": "Dati mancanti"}), 400
    try:
        if os.path.exists(DOMAINS_FILE):
            with open(DOMAINS_FILE, 'r') as f:
                domains = json.load(f)
        else:
            return jsonify({"success": False, "error": "File domains.json non trovato"}), 404

        nuovo_tld = nuovo_tld.replace(".", "").replace("/", "").strip()
        key = sito.lower()
        if key not in domains or not isinstance(domains[key], dict):
            return jsonify({"success": False, "error": "Sito non trovato nel file JSON"}), 404

        vecchio_url = domains[key].get("full_url", "")
        domains[key]["domain"] = nuovo_tld
        if vecchio_url:
            # Ricava il vecchio TLD direttamente dall'URL corrente (non da un campo
            # "domain" separato, che spesso manca in domains.json e faceva fallire
            # silenziosamente questo replace, lasciando full_url invariato).
            parsed = urlparse(vecchio_url)
            host_parts = (parsed.hostname or "").split(".")
            if host_parts:
                host_parts[-1] = nuovo_tld
                new_host = ".".join(host_parts)
                new_netloc = f"{new_host}:{parsed.port}" if parsed.port else new_host
                new_path = parsed.path if parsed.path else "/"
                domains[key]["full_url"] = urlunparse(parsed._replace(netloc=new_netloc, path=new_path))
                if not domains[key]["full_url"].endswith("/"):
                    domains[key]["full_url"] += "/"

        with open(DOMAINS_FILE, 'w') as f:
            json.dump(domains, f, indent=4)

        return jsonify({"success": True, "message": f"Estensione manuale salvata: .{nuovo_tld}"})
    except Exception as e:
        return jsonify({"success": False, "error": str(e)}), 500

if __name__ == '__main__':
    threading.Thread(target=domain_updater_job, daemon=True).start()
    threading.Thread(target=cleanup_jobs, daemon=True).start()
    app.run(host='0.0.0.0', port=1337, threaded=True)
