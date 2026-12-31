"""Sync the 4 GreenCheck static HTML dashboards into website/ (zero secrets).

Automatically injects:
  - Mobile-responsive CSS + smooth table horizontal scroll wrappers
  - Pure #000000 OLED Night Mode support (synced via postMessage + localStorage)
  - Global Favorite-Team Highlighter (MIN Timberwolves, BUF Bills, BUF Sabres)
  - Interactive Confidence Bell-Curve Distribution SVG inside prop drawers
  - One-tap "Copy Pick" (clean Discord text) & "Save Card" PNG exporter inside drawers
  - Real Record & Win-Rate Sparkline Strip (L10 / L25 / Season) on the ALL Hub header
  - Live sync timestamp stamp on website/index.html

Optionally run with --deploy to push straight to Vercel production using the
Vercel CLI (requires one-time `npx vercel login`).
"""
from __future__ import annotations

import csv
import html
import json
import re
import shutil
import subprocess
import sys
import time
from pathlib import Path
from typing import Dict, List, Tuple

ROOT = Path(__file__).resolve().parent
REPORTS = ROOT / "reports"
WEBSITE = ROOT / "website"

MAPPING = {
    "all_index.html": "all.html",
    "index.html": "nba.html",
    "nfl_index.html": "nfl.html",
    "nhl_index.html": "nhl.html",
    "cbb_index.html": "cbb.html",
}

SECRET_RE = re.compile(
    r"the_odds_api_key|discord\.com/api/webhooks|odds-api\.com|Bearer |127\.0\.0\.1|localhost",
    re.IGNORECASE,
)

OLD_EXPORT = (
    '<a class="btn-s" href="/api/bets/export.csv" '
    'download="greencheck_bets.csv" style="text-decoration:none">Export CSV</a>'
)
NEW_EXPORT = (
    '<button class="btn-s" type="button" onclick="exportBetsCSV()">Export CSV</button>'
)
CSV_HELPER = """function exportBetsCSV(){
  const rows = Array.isArray(betsCache) ? betsCache : [];
  const cols = ['id','date','sport','pick','odds','book','stake','status','profit'];
  const esc = v => { const s = String(v == null ? '' : v); return /[",\\n]/.test(s) ? '"' + s.replace(/"/g,'""') + '"' : s; };
  const csv = [cols.join(',')].concat(rows.map(r => cols.map(c => esc(r[c])).join(','))).join('\\n');
  const a = document.createElement('a');
  a.href = URL.createObjectURL(new Blob([csv], {type:'text/csv;charset=utf-8;'}));
  a.download = 'greencheck_bets.csv';
  a.click();
  setTimeout(() => URL.revokeObjectURL(a.href), 1000);
}
</script>"""

ENHANCE_CSS = """<style id="gc-mobile-css">
/* === UNIFIED 3-SPORT HUD (NBA=Wolves, NFL=Bills, NHL=Sabres — layout identical, colors only differ!) === */
body, .shell {
  font-family: Inter, -apple-system, BlinkMacSystemFont, 'Segoe UI', Roboto, sans-serif !important;
  font-variant-numeric: tabular-nums !important;
}
.shell { padding: 12px 14px 32px !important; }
h1, .brand-title { font-size: 20px !important; font-weight: 900 !important; letter-spacing: -0.025em !important; }
.nav-strip, .bar-f .tabs, html:not([data-gc-hud="unified"]) body > .tabs {
  display: flex !important;
  align-items: center !important;
  gap: 6px !important;
  background: var(--card) !important;
  border: 1px solid var(--border) !important;
  border-radius: 13px !important;
  padding: 7px 9px !important;
  box-shadow: 0 6px 20px rgba(0, 0, 0, 0.22) !important;
  margin-bottom: 12px !important;
}
.nav-btn, html:not([data-gc-hud="unified"]) .tabs .tab {
  display: inline-flex !important;
  align-items: center !important;
  justify-content: center !important;
  gap: 5px !important;
  padding: 6px 13px !important;
  min-height: 34px !important;
  border-radius: 9px !important;
  font-size: 12px !important;
  font-weight: 800 !important;
  line-height: 1.2 !important;
  white-space: nowrap !important;
}
.nav-btn svg { display: none !important; }
.nav-pill {
  font-size: 10.5px !important;
  font-weight: 700 !important;
  padding: 1px 6px !important;
  border-radius: 999px !important;
  opacity: 0.9 !important;
}
.kpis {
  display: grid !important;
  grid-template-columns: repeat(6, minmax(0, 1fr)) !important;
  gap: 8px !important;
  margin-bottom: 12px !important;
}
@media (max-width: 980px) { .kpis { grid-template-columns: repeat(3, minmax(0, 1fr)) !important; } }
.kpi {
  border-radius: 11px !important;
  padding: 9px 11px !important;
  border-top-width: 2.5px !important;
}
.kpi .kl, .kpi .lbl {
  font-size: 9.5px !important;
  text-transform: uppercase !important;
  letter-spacing: 0.04em !important;
  font-weight: 700 !important;
  white-space: nowrap !important;
  overflow: hidden !important;
  text-overflow: ellipsis !important;
}
.kpi .kv, .kpi .val {
  font-size: 18px !important;
  font-weight: 900 !important;
  margin-top: 2px !important;
  white-space: nowrap !important;
}
/* === OLED Pure Black Night Mode === */
html.gc-oled, html.gc-oled body {
  background: #000000 !important;
  background-image: none !important;
  --bg: #000000;
  --bg-elev: #050505;
  --card: #080808;
  --card-hover: #101010;
  --inset: #121212;
  --border: rgba(255, 255, 255, 0.14);
  --border-hi: rgba(255, 255, 255, 0.28);
}
html.gc-oled .card, html.gc-oled .pcard, html.gc-oled .gl-card, html.gc-oled .hero,
html.gc-oled .drawer, html.gc-oled .kpi, html.gc-oled .nav-strip,
html.gc-oled:not([data-gc-hud="unified"]) .tabs {
  background: #080808 !important;
  backdrop-filter: none !important;
}

/* === Favorite-Team Highlighter (MIN Wolves / BUF Bills / BUF Sabres) === */
.gc-fav {
  position: relative !important;
  box-shadow: 0 0 0 1.5px rgba(251, 191, 36, 0.55), 0 8px 24px rgba(251, 191, 36, 0.12) !important;
}
.gc-fav-corner {
  position: absolute;
  top: 0;
  right: 12px;
  transform: translateY(-50%);
  display: inline-flex;
  align-items: center;
  gap: 2px;
  font-size: 9px;
  font-weight: 900;
  letter-spacing: 0.04em;
  padding: 1px 6px;
  border-radius: 999px;
  background: #1C1917;
  color: #FDE68A;
  border: 1px solid rgba(251, 191, 36, 0.72);
  z-index: 4;
  pointer-events: none;
  white-space: nowrap;
}
.gc-lock-soon {
  display: inline-flex;
  align-items: center;
  font-size: 9px;
  font-weight: 800;
  padding: 1.5px 6px;
  border-radius: 999px;
  background: rgba(244, 63, 94, 0.18);
  color: #FDA4AF;
  border: 1px solid rgba(244, 63, 94, 0.45);
  margin-left: 4px;
  white-space: nowrap;
}

/* === Prevent score pills & header badges wrapping + boost dark logo contrast === */
.gl-score-pill, .h-sc, .score-pill, .h-top .pill {
  white-space: nowrap !important;
  flex-shrink: 0 !important;
}
.h-lg, .t-logo-lg {
  background: radial-gradient(circle, rgba(255,255,255,0.20) 0%, rgba(255,255,255,0.06) 72%, transparent 100%) !important;
  border-radius: 50%;
  padding: 2px;
}
.av-tm {
  background: #1B2740 !important;
}
.pcard, .gl-card, .hero, .pc, .t5-card, .card {
  overflow: visible;
}
.pc-top, .pc-id, .pc-metrics, .pc-line, .l10-box, .l10-bars, .gl-hdr, .mu-logos, .h-mid, .h-tm {
  min-width: 0 !important;
}

/* === Drawer Quick Action Bar + Confidence Curve === */
.gc-dr-actions {
  display: flex;
  gap: 8px;
  margin: 10px 0 6px;
  flex-wrap: wrap;
}
.gc-act-btn {
  flex: 1 1 120px;
  border: 1px solid rgba(34, 227, 160, 0.42);
  background: rgba(34, 227, 160, 0.12);
  color: #6EE7B7;
  font-size: 12px;
  font-weight: 800;
  padding: 8px 11px;
  border-radius: 9px;
  cursor: pointer;
  touch-action: manipulation;
}
.gc-act-btn.sec {
  border-color: rgba(56, 189, 248, 0.42);
  background: rgba(56, 189, 248, 0.12);
  color: #7DD3FC;
}
.gc-act-btn:active { transform: scale(0.98); }
.gc-curve-box {
  margin: 10px 0;
  padding: 10px 11px;
  background: rgba(5, 10, 20, 0.72);
  border: 1px solid rgba(148, 163, 184, 0.18);
  border-radius: 11px;
}

/* === ALL Hub Record & Sparkline Strip === */
.gc-rec-strip {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 12px;
  flex-wrap: wrap;
  background: rgba(15, 23, 39, 0.90);
  border: 1px solid rgba(34, 227, 160, 0.25);
  border-radius: 13px;
  padding: 10px 14px;
  margin-bottom: 12px;
}
.gc-rec-metrics {
  display: flex;
  align-items: center;
  gap: 14px;
  flex-wrap: wrap;
}
.gc-rm { display: flex; flex-direction: column; }
.gc-rm small { font-size: 9px; text-transform: uppercase; color: #94A3B8; font-weight: 700; letter-spacing: 0.05em; }
.gc-rm strong { font-size: 15px; font-weight: 900; color: #F4F7FC; }
.gc-rm strong.pos { color: #22E3A0; }
.gc-rm strong.neg { color: #FB7185; }

/* === Mobile Responsiveness === */
html, body {
  max-width: 100%;
  -webkit-text-size-adjust: 100%;
}
body {
  overflow-x: clip;
}
button, a, select, input, .pcard, .card, .gl-card, .hero, .pc, .chip, .tab, .nav-btn, .fp {
  touch-action: manipulation;
  -webkit-tap-highlight-color: transparent;
}
.gc-tbl-scroll {
  width: 100%;
  overflow-x: auto;
  -webkit-overflow-scrolling: touch;
}
@media (max-width: 768px) {
  html:not([data-gc-hud="unified"]) body { padding: 10px 10px 88px !important; background-attachment: scroll !important; }
  .shell { padding: 10px 10px 28px !important; }
  h1, .brand-title { font-size: 18px !important; line-height: 1.2 !important; }
  .brand-row, .hdr, .bar-f { gap: 8px !important; }
  .hdr-actions { width: 100%; flex-wrap: wrap; gap: 6px !important; }
  .tabs, .nav-strip, .chips {
    flex-wrap: nowrap !important;
    overflow-x: auto !important;
    -webkit-overflow-scrolling: touch !important;
    scrollbar-width: none;
    max-width: 100%;
    padding-bottom: 6px;
  }
  .tabs::-webkit-scrollbar, .nav-strip::-webkit-scrollbar, .chips::-webkit-scrollbar { display: none; }
  .tab, .nav-btn, .chip, .fp { flex-shrink: 0 !important; white-space: nowrap !important; }
  .tbl-w, .tbl-wrap, .gc-tbl-scroll { overflow-x: auto !important; -webkit-overflow-scrolling: touch !important; max-width: 100%; }
  .gc-tbl-scroll table { min-width: 420px; }
  .drawer-bg.open { align-items: flex-end !important; justify-content: center !important; }
  .drawer {
    width: 100% !important;
    max-width: 100% !important;
    max-height: 88dvh !important;
    border-left: none !important;
    border-top: 1px solid var(--border-hi, rgba(148,163,184,.35)) !important;
    border-radius: 22px 22px 0 0 !important;
    padding: 0 14px max(24px, env(safe-area-inset-bottom)) !important;
    -webkit-overflow-scrolling: touch;
  }
}
@media (max-width: 640px) {
  input, select, textarea { font-size: 16px !important; }
  input.inp, input.srch, select.srch, .search, select.ctrl { min-width: 0 !important; max-width: 100% !important; }
  .search, #allQ { width: 100% !important; flex: 1 1 100% !important; }
  .filter-row { gap: 7px !important; }
  .view-switch { margin-left: 0 !important; }
  .kpis { grid-template-columns: repeat(2, minmax(0, 1fr)) !important; gap: 7px !important; }
  .kpi { padding: 8px 10px !important; min-width: 0 !important; }
  .kpi .val, .kpi .kv { font-size: 16px !important; overflow: hidden !important; text-overflow: ellipsis !important; }
  .sgp-leg { gap: 8px !important; }
  .sgp-leg > span { min-width: 0 !important; }
  .grid, .grid2, .t10-grid, .hero-grid, .t5-grid, .gl-grid, .sgp-grid {
    grid-template-columns: 1fr !important;
    gap: 10px !important;
  }
  .card, .pcard, .gl-card, .hero, .pc { padding: 12px !important; max-width: 100% !important; box-sizing: border-box !important; }
  /* Fix NBA mobile prop cards clipping right edge at 390px */
  .pcard { width: 100% !important; }
  .pc-top { gap: 6px !important; align-items: center !important; }
  .pc-id { flex: 1 1 auto !important; min-width: 0 !important; gap: 8px !important; }
  .pc-name { font-size: 13.5px !important; }
  .pc-line { flex-wrap: wrap !important; gap: 6px !important; padding: 8px 9px !important; }
  .pc-metrics { grid-template-columns: repeat(3, minmax(0, 1fr)) !important; gap: 5px !important; }
  .pc-metrics > div { min-width: 0 !important; overflow: hidden !important; padding: 6px 4px !important; }
  .pc-metrics .pval { font-size: 13.5px !important; white-space: nowrap !important; }
  .l10-box { padding: 7px 8px !important; overflow: hidden !important; }
  .l10-hdr { flex-wrap: wrap !important; gap: 3px !important; font-size: 10px !important; }
  .l10-bars { gap: 2px !important; }
  .gl-hdr { gap: 6px !important; flex-wrap: nowrap !important; }
  .mu-logos { gap: 4px !important; overflow: hidden !important; }
  .gl-title { font-size: 14px !important; }
  .gl-score-pill, .h-sc { font-size: 12px !important; padding: 2px 8px !important; }
  .t-logo-lg { width: 26px !important; height: 26px !important; }
  .h-top { gap: 6px !important; flex-wrap: wrap !important; }
  .h-top .pill { font-size: 9.5px !important; }
  .kv-grid, .kv-g { grid-template-columns: repeat(2, minmax(0, 1fr)) !important; gap: 6px !important; }
  .banner { padding: 12px !important; }
  .tname { font-size: 14.5px !important; }
  .tlogo { width: 34px !important; height: 34px !important; }
  .score-pill { font-size: 12.5px !important; padding: 2px 9px !important; }
  .bm-wm { width: 84px !important; height: 84px !important; }
  .row { grid-template-columns: 44px minmax(0, 1fr) auto auto; gap: 6px !important; padding: 7px 8px !important; }
  .row > * { min-width: 0; }
  .btn, .btn-s, .btn-primary, .btn-sec, .tab, .nav-btn { min-height: 38px; }
  .pin-btn, .drawer-close { min-width: 36px; min-height: 36px; }
  .stack-row, .alert-row { flex-wrap: wrap !important; gap: 6px !important; }
  .bar-col, .bars { gap: 4px !important; }
}
@media (max-width: 390px) {
  .brand-icon { width: 34px !important; height: 34px !important; }
  h1, .brand-title { font-size: 16.5px !important; }
}
</style>"""

ENHANCE_JS = """<script id="gc-mobile-js">
(function(){
  // 1) OLED Night Mode synced with parent shell & localStorage
  function setOled(on){ document.documentElement.classList.toggle('gc-oled', !!on); }
  try { if(localStorage.getItem('gc_oled') === '1') setOled(true); } catch(e){}
  window.addEventListener('message', function(ev){
    if(ev && ev.data && ev.data.type === 'gc-oled') setOled(ev.data.on);
  });

  // 2) Auto-wrap wide tables in smooth horizontal scroll containers
  function wrapTables(){
    document.querySelectorAll('table').forEach(function(t){
      var p = t.parentElement;
      if(!p || p.classList.contains('gc-tbl-scroll') || p.classList.contains('tbl-w') || p.classList.contains('tbl-wrap')) return;
      var w = document.createElement('div');
      w.className = 'gc-tbl-scroll';
      p.insertBefore(w, t);
      w.appendChild(t);
    });
  }

  // 3) Global Favorite-Team Highlighter (MIN Wolves, BUF Bills, BUF Sabres)
  // Uses a top-right corner ribbon so card titles, player names, and score pills NEVER wrap or clip!
  var SPORT = (location.pathname.indexOf('nba') !== -1) ? 'NBA'
            : (location.pathname.indexOf('nfl') !== -1) ? 'NFL'
            : (location.pathname.indexOf('nhl') !== -1) ? 'NHL'
            : (location.pathname.indexOf('cbb') !== -1) ? 'CBB' : 'ALL';
  var FAV_RE = (SPORT === 'NBA') ? /\\b(MIN|Timberwolves)\\b/
             : (SPORT === 'NFL') ? /\\b(BUF|Bills)\\b/
             : (SPORT === 'NHL') ? /\\b(BUF|Sabres)\\b/
             : (SPORT === 'CBB') ? /\\b(CONN|UCONN|Connecticut|Huskies)\\b/i
             : /\\b(MIN|BUF|CONN|UCONN)\\b|\\b(Timberwolves|Bills|Sabres|Huskies)\\b/i;
  function tagFavorites(){
    document.querySelectorAll('.pcard,.gl-card,.hero,.t5-card,.pc,.mob-card,.card.clk').forEach(function(el){
      if(el.dataset.gcFavDone) return;
      var txt = (el.textContent || '') + ' ' + (el.innerHTML.match(/alt="([^"]+)"/gi) || []).join(' ');
      if(FAV_RE.test(txt)){
        el.classList.add('gc-fav');
        if(!el.querySelector('.gc-fav-corner')){
          var b = document.createElement('span');
          b.className = 'gc-fav-corner';
          b.textContent = '★ FAV';
          el.appendChild(b);
        }
      }
      el.dataset.gcFavDone = '1';
    });
  }

  // 4) "Locking Soon" (< 30 min until tip/kickoff ET) indicator on cards
  function tagLockSoon(){
    var now = new Date();
    var et = new Date(now.toLocaleString('en-US', {timeZone:'America/New_York'}));
    var nowM = et.getHours()*60 + et.getMinutes();
    document.querySelectorAll('.tip, .h-top span, .brand-sub').forEach(function(el){
      if(el.dataset.gcLockDone) return;
      var m = (el.textContent || '').match(/(\\d{1,2}):(\\d{2})\\s*(AM|PM)\\s*ET/i);
      if(m){
        var hh = parseInt(m[1], 10) % 12;
        if(m[3].toUpperCase() === 'PM') hh += 12;
        var gm = hh*60 + parseInt(m[2], 10);
        var diff = gm - nowM;
        if(diff > 0 && diff <= 30 && !el.querySelector('.gc-lock-soon')){
          var s = document.createElement('span');
          s.className = 'gc-lock-soon';
          s.textContent = 'LOCK ' + diff + 'm';
          el.appendChild(s);
        }
      }
      el.dataset.gcLockDone = '1';
    });
  }

  // 5) Shareable 1080x1350 PNG Pick Card Generator (Canvas) + Copy Discord Pick
  function extractDrawerPick(dr){
    if(dr.dataset.drawerKind === 'prop' && window.__gcActiveProp){
      var ap = window.__gcActiveProp;
      return {
        isGame: false,
        title: String(ap.player || 'GreenCheck Pick').slice(0, 42),
        pick: String((ap.side || 'OVER') + (ap.line != null ? ' ' + ap.line : '') + (ap.market ? ' ' + ap.market : '')),
        proj: (ap.proj != null && isFinite(Number(ap.proj))) ? Number(ap.proj) : null,
        line: (ap.line != null && isFinite(Number(ap.line))) ? Number(ap.line) : null,
        side: String(ap.side || 'OVER').toUpperCase(),
        win: (ap.win_prob_pct != null && isFinite(Number(ap.win_prob_pct))) ? Number(ap.win_prob_pct) : null,
        edge: (ap.edge_pct != null && isFinite(Number(ap.edge_pct))) ? String(ap.edge_pct).replace(/^\\+/, '') : null,
        grade: String(ap.is_sniper ? 'A+' : (ap.grade || 'PICK')),
        sport: SPORT === 'ALL' ? 'SPORTS' : SPORT
      };
    }
    var txt = (dr.innerText || '').replace(/\\s+/g, ' ').trim();
    var isGameDrawer = (dr.dataset.drawerKind === 'game') || /Goal Margin Waterfall|Spread Model Waterfall|Priced Markets|Picks & Best Odds|All Markets \\(DK|Swap Goalie/i.test(txt);
    var titleEl = dr.querySelector('h2, .d-hdr strong, .d-hdr div[style*="font-size:1"], strong');
    var title = titleEl ? titleEl.textContent.trim().slice(0, 42) : 'GreenCheck Pick';
    var mLine = txt.match(/\\b(Over|Under)\\s+(\\d+(?:\\.\\d+)?)\\s*([A-Z_a-z]{1,12})?/i);
    var mProj = txt.match(/(?:Model\\s+)?Proj(?:ection)?\\s*[:\\s]\\s*(\\d+(?:\\.\\d+)?)/i);
    var mWin = txt.match(/(?:Cal\\s+)?Win\\s*%?\\s*[:\\s]\\s*(\\d+(?:\\.\\d+)?)%/i);
    var mEdge = txt.match(/(?:Edge|Cal\\s+EV|EV)\\s*%?\\s*[:\\s]\\s*([+\\-]?\\d+(?:\\.\\d+)?)%/i);
    var mGrd = txt.match(/\\bGrade\\s+(A|B|CHK|PASS)\\b/i);
    var lineV = mLine ? parseFloat(mLine[2]) : null;
    var projV = mProj ? parseFloat(mProj[1]) : null;
    // Guard against bogus regex matches (e.g. "1P" or game-drawer headers)
    if(isGameDrawer || (projV != null && lineV != null && (projV <= 0 || Math.abs(projV - lineV) > Math.max(lineV * 1.5, 25)))){
      projV = null;
    }
    return {
      isGame: isGameDrawer,
      title: title,
      pick: (!isGameDrawer && mLine) ? (mLine[1].toUpperCase() + ' ' + mLine[2] + (mLine[3] ? ' ' + mLine[3] : '')) : title,
      proj: projV,
      line: isGameDrawer ? null : lineV,
      side: mLine ? mLine[1].toUpperCase() : 'OVER',
      win: mWin ? parseFloat(mWin[1]) : null,
      edge: mEdge ? mEdge[1].replace(/^\\+/, '') : null,
      grade: mGrd ? mGrd[1] : 'PICK',
      sport: SPORT === 'ALL' ? 'SPORTS' : SPORT
    };
  }

  function savePickCardPNG(info){
    var c = document.createElement('canvas');
    c.width = 1080; c.height = 1350;
    var ctx = c.getContext('2d');
    var grad = ctx.createLinearGradient(0, 0, 1080, 1350);
    if(info.sport === 'NBA'){ grad.addColorStop(0, '#0C2340'); grad.addColorStop(0.6, '#091529'); grad.addColorStop(1, '#236192'); }
    else if(info.sport === 'NFL'){ grad.addColorStop(0, '#00338D'); grad.addColorStop(0.55, '#071124'); grad.addColorStop(1, '#8C0B24'); }
    else if(info.sport === 'NHL'){ grad.addColorStop(0, '#002654'); grad.addColorStop(0.6, '#040B18'); grad.addColorStop(1, '#7C5808'); }
    else if(info.sport === 'CBB'){ grad.addColorStop(0, '#000E2F'); grad.addColorStop(0.6, '#050914'); grad.addColorStop(1, '#99001C'); }
    else { grad.addColorStop(0, '#061529'); grad.addColorStop(1, '#052A22'); }
    ctx.fillStyle = grad; ctx.fillRect(0, 0, 1080, 1350);
    // Accent bar
    ctx.fillStyle = '#22E3A0'; ctx.fillRect(0, 0, 1080, 18);
    // Card glass panel
    ctx.fillStyle = 'rgba(6,10,18,0.68)';
    ctx.strokeStyle = 'rgba(255,255,255,0.18)';
    ctx.lineWidth = 3;
    ctx.beginPath(); ctx.roundRect(70, 120, 940, 1080, 42); ctx.fill(); ctx.stroke();
    // Brand
    ctx.fillStyle = '#22E3A0'; ctx.font = 'bold 38px Inter, Segoe UI, sans-serif';
    ctx.fillText('GREENCHECK  ·  ' + info.sport, 130, 225);
    // Grade pill
    var grdLbl = info.grade === 'A+' ? 'GRADE A+' : ('GRADE ' + info.grade);
    ctx.fillStyle = (info.grade === 'A' || info.grade === 'A+') ? '#22E3A0' : (info.grade === 'B' ? '#38BDF8' : '#FBBF24');
    ctx.font = '900 34px Inter, Segoe UI, sans-serif';
    var pillW = Math.max(220, Math.ceil(ctx.measureText(grdLbl).width) + 70);
    ctx.beginPath(); ctx.roundRect(130, 285, pillW, 68, 34); ctx.fill();
    ctx.fillStyle = '#051A14';
    ctx.fillText(grdLbl, 165, 331);
    // Player / Matchup
    ctx.fillStyle = '#F8FAFC'; ctx.font = '900 66px Inter, Segoe UI, sans-serif';
    ctx.fillText(info.title.slice(0, 22), 130, 470);
    // Pick line
    ctx.fillStyle = '#22E3A0'; ctx.font = '900 84px Inter, Segoe UI, sans-serif';
    ctx.fillText(info.pick.slice(0, 20), 130, 610);
    // Metrics boxes
    var edgeStr = info.edge != null ? (((info.edge[0]==='-'||info.edge[0]==='+')?'':'+') + info.edge + '%') : '—';
    var boxes = [
      ['MODEL PROJ', info.proj != null ? String(info.proj) : '—'],
      ['WIN PROB', info.win != null ? (info.win + '%') : '—'],
      ['EDGE / EV', edgeStr]
    ];
    boxes.forEach(function(b, idx){
      var x = 130 + idx * 280;
      ctx.fillStyle = 'rgba(255,255,255,0.06)';
      ctx.strokeStyle = 'rgba(255,255,255,0.14)';
      ctx.beginPath(); ctx.roundRect(x, 710, 255, 195, 26); ctx.fill(); ctx.stroke();
      ctx.fillStyle = '#94A3B8'; ctx.font = '700 24px Inter, Segoe UI, sans-serif';
      ctx.fillText(b[0], x + 28, 765);
      ctx.fillStyle = idx === 2 ? '#22E3A0' : '#FFFFFF';
      ctx.font = '900 56px Inter, Segoe UI, sans-serif';
      ctx.fillText(b[1], x + 28, 855);
    });
    // Footer URL
    ctx.fillStyle = '#94A3B8'; ctx.font = '600 30px Inter, Segoe UI, sans-serif';
    ctx.fillText('greencheck-sports.vercel.app', 130, 1110);
    ctx.fillStyle = '#64748B'; ctx.font = '500 26px Inter, Segoe UI, sans-serif';
    ctx.fillText('Model Estimate Only · Not Financial Advice', 130, 1152);
    var a = document.createElement('a');
    a.href = c.toDataURL('image/png');
    a.download = ('greencheck_' + info.title.replace(/[^a-z0-9]+/gi,'_').toLowerCase() + '.png');
    a.click();
  }

  // 6) Interactive Confidence Bell-Curve SVG (shades Hit Zone vs Miss Zone)
  function buildBellCurveSVG(proj, line, side, winPct){
    var sigma = Math.max(Math.abs(proj - line) * 1.45, Math.max(proj * 0.22, 1.4));
    var lo = Math.min(proj, line) - sigma * 2.2;
    var hi = Math.max(proj, line) + sigma * 2.2;
    var W = 380, H = 104, pad = 14, base = 84;
    function px(v){ return pad + ((v - lo) / Math.max(hi - lo, 0.01)) * (W - pad * 2); }
    function pdf(v){ var z = (v - proj) / sigma; return Math.exp(-0.5 * z * z); }
    var vals = [];
    for(var i=0;i<=60;i++) vals.push(lo + (i/60)*(hi - lo));
    if(line >= lo && line <= hi) vals.push(line);
    vals.sort(function(a,b){ return a - b; });
    var pts = [], hitPts = [], missPts = [];
    for(var j=0;j<vals.length;j++){
      var v = vals[j];
      var pt = px(v).toFixed(1)+','+(base - pdf(v) * 56).toFixed(1);
      pts.push(pt);
      if(v === line){ hitPts.push(pt); missPts.push(pt); }
      else {
        var isHit = (side === 'UNDER') ? (v < line) : (v > line);
        if(isHit) hitPts.push(pt); else missPts.push(pt);
      }
    }
    var lx = px(line);
    var lxLbl = Math.max(30, Math.min(W-30, lx));
    var pxLbl = Math.max(30, Math.min(W-30, px(proj)));
    var hitPoly = hitPts.length >= 2 ? (hitPts[0].split(',')[0]+','+base+' '+hitPts.join(' ')+' '+hitPts[hitPts.length-1].split(',')[0]+','+base) : '';
    var missPoly = missPts.length >= 2 ? (missPts[0].split(',')[0]+','+base+' '+missPts.join(' ')+' '+missPts[missPts.length-1].split(',')[0]+','+base) : '';
    return '<div class="gc-curve-box">'
      + '<div style="display:flex;justify-content:space-between;font-size:10.5px;color:#94A3B8;margin-bottom:4px">'
      + '<strong style="color:#F4F7FC">Confidence Distribution Curve</strong>'
      + '<span style="color:#22E3A0;font-weight:800">' + (winPct!=null ? (winPct+'% Hit Zone') : '') + '</span></div>'
      + '<svg width="100%" viewBox="0 0 '+W+' '+H+'">'
      + (missPoly ? '<polygon points="'+missPoly+'" fill="rgba(100,116,139,0.28)"/>' : '')
      + (hitPoly ? '<polygon points="'+hitPoly+'" fill="rgba(34,227,160,0.34)"/>' : '')
      + '<polyline points="'+pts.join(' ')+'" fill="none" stroke="#E2E8F0" stroke-width="1.8"/>'
      + '<line x1="'+lx.toFixed(1)+'" y1="18" x2="'+lx.toFixed(1)+'" y2="'+base+'" stroke="#FBBF24" stroke-width="2" stroke-dasharray="4 3"/>'
      + '<text x="'+lxLbl.toFixed(1)+'" y="98" text-anchor="middle" fill="#FBBF24" font-size="10" font-weight="700">Line '+line+'</text>'
      + '<text x="'+pxLbl.toFixed(1)+'" y="12" text-anchor="middle" fill="#22E3A0" font-size="9.5" font-weight="700">Proj '+proj+'</text>'
      + '</svg></div>';
  }

  function enhanceDrawer(){
    var dr = document.querySelector('#drBg.open .drawer') || document.querySelector('.drawer-bg.open:not(#slipBg) .drawer');
    if(!dr || dr.dataset.drawerKind === 'slip') return;
    var ap = (dr.dataset.drawerKind === 'prop' && window.__gcActiveProp) ? window.__gcActiveProp : null;
    var sig = (dr.dataset.drawerKind || '') + ':' + (dr.querySelector('strong') ? dr.querySelector('strong').textContent : '') + ':' + (ap ? (ap.player+'|'+ap.market+'|'+ap.side+'|'+ap.line) : '');
    if(dr.dataset.gcDrSig === sig) return;
    var oldBar = dr.querySelector('.gc-dr-actions'); if(oldBar) oldBar.remove();
    var oldCurve = dr.querySelector('.gc-curve-box'); if(oldCurve) oldCurve.remove();
    // Hide native fallback Copy button to avoid duplicate Copy controls on live site
    var dupCopy = dr.querySelector('[data-gc-copy="1"]');
    if(dupCopy) dupCopy.style.display = 'none';
    var info = extractDrawerPick(dr);
    var bar = document.createElement('div');
    bar.className = 'gc-dr-actions';
    var copyBtn = document.createElement('button');
    copyBtn.className = 'gc-act-btn sec';
    copyBtn.type = 'button';
    copyBtn.textContent = 'Copy Pick';
    copyBtn.onclick = function(){
      var eTxt = info.edge!=null ? (((info.edge[0]==='-'||info.edge[0]==='+')?'':'+')+info.edge+'%') : '';
      var line = info.title + ' — ' + info.pick
        + (info.proj!=null ? (' | Proj: '+info.proj) : '')
        + (info.win!=null ? (' | Win: '+info.win+'%') : '')
        + (eTxt ? (' | Edge: '+eTxt) : '');
      if(navigator.clipboard && navigator.clipboard.writeText){
        navigator.clipboard.writeText(line).then(function(){
          copyBtn.textContent = 'Copied ✓';
          setTimeout(function(){ copyBtn.textContent = 'Copy Pick'; }, 1400);
        });
      }
    };
    var pngBtn = document.createElement('button');
    pngBtn.className = 'gc-act-btn';
    pngBtn.type = 'button';
    pngBtn.textContent = 'Save Card PNG';
    pngBtn.onclick = function(){ savePickCardPNG(info); };
    bar.appendChild(copyBtn);
    bar.appendChild(pngBtn);
    var hdr = dr.querySelector('.dr-hdr') || dr.firstElementChild;
    if(hdr && hdr.nextSibling) dr.insertBefore(bar, hdr.nextSibling);
    else dr.appendChild(bar);
    // Inject bell curve ONLY on prop drawers when numeric line + projection are valid
    if(!info.isGame && info.proj != null && info.line != null && isFinite(info.proj) && isFinite(info.line)){
      var wrap = document.createElement('div');
      wrap.innerHTML = buildBellCurveSVG(info.proj, info.line, info.side, info.win);
      bar.insertAdjacentElement('afterend', wrap.firstElementChild);
    }
    dr.dataset.gcDrSig = sig;
  }

  function tick(){ wrapTables(); tagFavorites(); tagLockSoon(); enhanceDrawer(); addFooter(); }
  function addFooter(){
    if(document.getElementById('gcDiscFoot')) return;
    var f = document.createElement('div');
    f.id = 'gcDiscFoot';
    f.style.cssText = 'margin:22px auto 6px;padding:10px 14px;text-align:center;font-size:11px;color:#64748B;border-top:1px solid rgba(148,163,184,.12)';
    f.textContent = 'GreenCheck Sports Hub · Model estimates only · Not betting advice · Gamble responsibly (1-800-GAMBLER)';
    document.body.appendChild(f);
  }
  function init(){
    tick();
    if(window.MutationObserver){
      var t = null;
      new MutationObserver(function(){
        if(t) return;
        t = setTimeout(function(){ t = null; tick(); }, 80);
      }).observe(document.body, {childList:true, subtree:true, attributes:true, attributeFilter:['class']});
    }
  }
  if(document.readyState === 'loading') document.addEventListener('DOMContentLoaded', init);
  else init();
})();
</script>"""


def _load_record_reset_ymd() -> str:
    cfg_p = ROOT / "record_config.json"
    if not cfg_p.exists():
        return ""
    try:
        return re.sub(r"[^0-9]", "", str(json.loads(cfg_p.read_text(encoding="utf-8-sig")).get("reset_date_ymd") or ""))[:8]
    except Exception:
        return ""


def compute_record_strip_html() -> str:
    """Build real graded Record & SVG Sparkline strip (L10 / L25 / Season) from local CSVs.
    Zero personal bets or keys are emitted — only aggregate W-L-P and cumulative units.
    """
    rows: List[Tuple[str, int, float]] = []
    reset_ymd = _load_record_reset_ymd()
    csv_files = [
        "history.csv", "game_history.csv",
        "nfl_history.csv", "nfl_game_history.csv",
        "nhl_history.csv", "nhl_game_history.csv",
        "cbb_game_history.csv",
    ]
    for fn in csv_files:
        p = ROOT / fn
        if not p.exists():
            continue
        try:
            with p.open("r", encoding="utf-8", errors="ignore", newline="") as f:
                for r in csv.DictReader(f):
                    out = str(r.get("outcome") or r.get("result") or r.get("status") or "").strip().upper()
                    if out not in ("WIN", "LOSS", "W", "L", "PUSH", "P"):
                        continue
                    dt = str(r.get("date") or r.get("target_date") or r.get("game_date") or "")
                    dt_ymd = re.sub(r"[^0-9]", "", dt)[:8]
                    if reset_ymd and dt_ymd and dt_ymd < reset_ymd:
                        continue
                    odds_raw = str(r.get("odds") or r.get("price") or "-110").replace("+", "").strip()
                    try:
                        odds = float(odds_raw)
                    except ValueError:
                        odds = -110.0
                    logged_raw = r.get("pnl_1u") if r.get("pnl_1u") not in (None, "") else r.get("pnl_units")
                    try:
                        logged_pnl = float(logged_raw) if logged_raw not in (None, "") else None
                    except ValueError:
                        logged_pnl = None
                    win_u = logged_pnl if (logged_pnl is not None and out in ("WIN", "W")) else ((odds / 100.0) if odds > 0 else (100.0 / max(abs(odds), 1.0)))
                    loss_u = logged_pnl if (logged_pnl is not None and out in ("LOSS", "L")) else -1.0
                    if out in ("WIN", "W"):
                        rows.append((dt, 1, win_u))
                    elif out in ("LOSS", "L"):
                        rows.append((dt, -1, loss_u))
                    else:
                        rows.append((dt, 0, 0.0))
        except Exception:
            continue
    if not rows:
        flat_svg = (
            '<svg width="190" height="38" viewBox="0 0 190 38" style="flex-shrink:0">'
            '<polyline points="3,19 187,19" fill="none" stroke="#22E3A0" stroke-width="2.2" '
            'stroke-linecap="round" stroke-dasharray="4 4"/></svg>'
        )
        return (
            '<!-- GC_REC_START --><div class="gc-rec-strip" id="gcRecStrip">'
            '<div class="gc-rec-metrics">'
            '<div class="gc-rm"><small>Season Record</small><strong class="pos">0-0 (+0.00u)</strong></div>'
            '<div class="gc-rm"><small>Last 10</small><strong class="pos">0-0 (+0.0u)</strong></div>'
            '<div class="gc-rm"><small>Last 25</small><strong class="pos">0-0 (+0.0u)</strong></div>'
            '</div>'
            f'{flat_svg}'
            '</div><!-- GC_REC_END -->'
        )
    rows.sort(key=lambda x: (re.sub(r"[^0-9]", "", str(x[0]))[:8] or str(x[0])))

    def _fmt_rec(subset: List[Tuple[str, int, float]]) -> Tuple[str, float]:
        w = sum(1 for _, o, _ in subset if o == 1)
        l = sum(1 for _, o, _ in subset if o == -1)
        p = sum(1 for _, o, _ in subset if o == 0)
        u = round(sum(du for _, _, du in subset), 2)
        return (f"{w}-{l}" + (f"-{p}" if p else "")), u

    s_rec, s_u = _fmt_rec(rows)
    l10_rec, l10_u = _fmt_rec(rows[-10:])
    l25_rec, l25_u = _fmt_rec(rows[-25:])
    curve: List[float] = [0.0]
    for _, _, du in rows:
        curve.append(round(curve[-1] + du, 2))
    lo, hi = min(curve), max(curve)
    span = max(hi - lo, 1.0)
    W, H = 190, 38
    pts = [
        f"{(i / max(len(curve) - 1, 1)) * (W - 6) + 3:.1f},{(H - 5) - ((v - lo) / span) * (H - 10):.1f}"
        for i, v in enumerate(curve)
    ]
    col = "#22E3A0" if s_u >= 0 else "#FB7185"
    u_cls = "pos" if s_u >= 0 else "neg"
    l10_cls = "pos" if l10_u >= 0 else "neg"
    l25_cls = "pos" if l25_u >= 0 else "neg"
    svg = (
        f'<svg width="{W}" height="{H}" viewBox="0 0 {W} {H}" style="flex-shrink:0">'
        f'<polyline points="{" ".join(pts)}" fill="none" stroke="{col}" stroke-width="2.2" '
        f'stroke-linecap="round" stroke-linejoin="round"/></svg>'
    )
    return (
        '<!-- GC_REC_START --><div class="gc-rec-strip" id="gcRecStrip">'
        '<div class="gc-rec-metrics">'
        f'<div class="gc-rm"><small>Season Record</small><strong class="{u_cls}">{s_rec} ({s_u:+.2f}u)</strong></div>'
        f'<div class="gc-rm"><small>Last 10</small><strong class="{l10_cls}">{l10_rec} ({l10_u:+.1f}u)</strong></div>'
        f'<div class="gc-rm"><small>Last 25</small><strong class="{l25_cls}">{l25_rec} ({l25_u:+.1f}u)</strong></div>'
        '</div>'
        f'{svg}'
        '</div><!-- GC_REC_END -->'
    )


def inject_enhancements(html: str, is_all: bool = False, rec_strip: str = "") -> str:
    if "viewport-fit=cover" not in html:
        html = re.sub(
            r'(<meta\s+name=["\']viewport["\']\s+content=["\'])([^"\']+)(["\'])',
            lambda m: f"{m.group(1)}{m.group(2)},viewport-fit=cover{m.group(3)}",
            html,
            count=1,
            flags=re.IGNORECASE,
        )
    html = re.sub(r'<style id="gc-mobile-css">.*?</style>\s*', "", html, flags=re.DOTALL)
    html = re.sub(r'<script id="gc-mobile-js">.*?</script>\s*', "", html, flags=re.DOTALL)
    html = re.sub(r'<!-- GC_REC_START -->.*?<!-- GC_REC_END -->\s*', "", html, flags=re.DOTALL)
    html = re.sub(r'<!-- GC_AGE_START -->.*?<!-- GC_AGE_END -->\s*', "", html, flags=re.DOTALL)
    html = re.sub(r'<!-- GC_SNIPER_START -->.*?<!-- GC_SNIPER_END -->\s*', "", html, flags=re.DOTALL)
    html = re.sub(r'<!-- GC_OLE_START -->.*?<!-- GC_OLE_END -->\s*', "", html, flags=re.DOTALL)

    head_idx = html.lower().find("</head>")
    if head_idx != -1:
        html = html[:head_idx] + ENHANCE_CSS + "\n" + html[head_idx:]
    else:
        html = ENHANCE_CSS + "\n" + html

    if is_all and rec_strip:
        marker = '<div id="kpis" class="kpis"></div>'
        pos = html.find(marker)
        if pos != -1:
            html = html[:pos] + rec_strip + "\n" + html[pos:]

    body_idx = html.lower().rfind("</body>")
    if body_idx != -1:
        html = html[:body_idx] + ENHANCE_JS + "\n" + html[body_idx:]
    else:
        html = html + "\n" + ENHANCE_JS
    return html


def stamp_wrapper_ts() -> None:
    idx_path = WEBSITE / "index.html"
    if not idx_path.exists():
        return
    txt = idx_path.read_text(encoding="utf-8")
    now_ms = str(int(time.time() * 1000))
    txt = re.sub(r'data-sync-ms="[^"]*"', f'data-sync-ms="{now_ms}"', txt, count=1)
    idx_path.write_text(txt, encoding="utf-8")


def render_hof_fade_section(data: Dict[str, Any], sport_label: str) -> str:
    """Render sport-specific Hall of Fame & Wall of Fade HTML matching NHL's design."""
    import html as _h

    def _card(x: Dict[str, Any], idx: int, is_hof: bool) -> str:
        acc = "#22E3A0" if is_hof else "#FB7185"
        bg = (
            "linear-gradient(135deg,rgba(16,185,129,.16),rgba(6,13,26,.95))"
            if is_hof
            else "linear-gradient(135deg,rgba(244,63,94,.16),rgba(6,13,26,.95))"
        )
        bdr = "rgba(34,227,160,.40)" if is_hof else "rgba(251,113,133,.40)"
        hs = _h.escape(str(x.get("headshot_url") or ""))
        pl = _h.escape(str(x.get("player") or ""))
        tm = _h.escape(str(x.get("team") or ""))
        sd = _h.escape(str(x.get("side") or ""))
        ln = x.get("line", "")
        mkt = _h.escape(str(x.get("market") or ""))
        dots = "".join(
            f'<span style="display:inline-block;width:10px;height:10px;border-radius:3px;background:{"#22E3A0" if h else "#FB7185"};opacity:{".95" if h else ".72"}"></span>'
            for h in (x.get("l10_hits") or [])
        )
        av = (
            f'<img src="{hs}" alt="{pl}" style="width:40px;height:40px;border-radius:50%;object-fit:cover;object-position:top center;border:2px solid {acc};background:#0F1D32;flex-shrink:0" onerror="this.style.display=\'none\'">'
            if hs
            else ""
        )
        tag = f'<span style="font-size:10px;font-weight:800;padding:2px 7px;border-radius:999px;background:{"rgba(34,227,160,.22)" if is_hof else "rgba(251,113,133,.22)"};color:{acc};border:1px solid {bdr}">{"OLE RELIABLE" if is_hof else "FADE"}</span>'
        hist_note = f" · Tracked: {_h.escape(str(x.get('hist_rec')))}" if x.get("hist_rec") else ""
        return (
            f'<div style="background:{bg};border:1px solid {bdr};border-radius:14px;padding:12px 14px;display:flex;flex-direction:column;gap:8px">'
            f'<div style="display:flex;justify-content:space-between;align-items:center;gap:8px;flex-wrap:wrap">'
            f'<div style="display:flex;align-items:center;gap:9px;min-width:0">'
            f'<div style="width:26px;height:26px;border-radius:50%;background:rgba(255,255,255,.08);display:grid;place-items:center;font-weight:900;font-size:12px;color:{acc};flex-shrink:0">#{idx+1}</div>'
            f'{av}'
            f'<div style="min-width:0"><strong style="font-size:14px;color:#F8FAFC;display:block;white-space:nowrap;overflow:hidden;text-overflow:ellipsis">{pl}</strong>'
            f'<span style="font-size:11.5px;color:#94A3B8">{tm} · <strong style="color:{acc}">{sd} {ln} {mkt}</strong></span></div></div>'
            f'{tag}</div>'
            f'<div style="display:flex;justify-content:space-between;align-items:center;gap:10px;flex-wrap:wrap">'
            f'<div><strong style="font-size:18px;color:{acc}">{x.get("hits",0)}/{x.get("gp",0)}</strong> '
            f'<span style="font-size:11.5px;color:#94A3B8">({x.get("hit_rate_pct",0)}% hit · L10 {x.get("l10_hit_cnt",0)}/{min(x.get("gp",0),10)} · {_h.escape(str(x.get("streak","—")))})</span>'
            f'<div style="font-size:10px;color:#94A3B8">{"Season hits" if is_hof else "Stay away"} ({x.get("misses",0)} misses){hist_note}</div></div>'
            f'<div style="display:flex;gap:3px;align-items:center">{dots}</div></div></div>'
        )

    hof_cards = "".join(_card(x, i, True) for i, x in enumerate(data.get("hof") or [])) or '<div style="color:#94A3B8;font-size:12px">Accumulating game logs...</div>'
    fade_cards = "".join(_card(x, i, False) for i, x in enumerate(data.get("fade") or [])) or '<div style="color:#94A3B8;font-size:12px">Accumulating game logs...</div>'
    win_lbl = _h.escape(str(data.get("window_label") or "Recent real game logs"))
    return (
        f'<div style="display:grid;grid-template-columns:repeat(auto-fit,minmax(300px,1fr));gap:14px;margin-top:6px">'
        f'<div style="background:rgba(10,19,38,.90);border:1px solid rgba(34,227,160,.35);border-radius:15px;padding:14px">'
        f'<div style="display:flex;justify-content:space-between;align-items:center;margin-bottom:10px;flex-wrap:wrap;gap:6px">'
        f'<div><strong style="font-size:15.5px;color:#22E3A0">🏆 {sport_label} Hall of Fame — Ole Reliable</strong>'
        f'<div style="font-size:11px;color:#94A3B8">Top 5 {sport_label} Player Props ONLY · {win_lbl}</div></div>'
        f'<span style="font-size:10px;font-weight:800;padding:2px 8px;border-radius:999px;background:rgba(34,227,160,.18);color:#22E3A0">TOP 5</span></div>'
        f'<div style="display:grid;gap:9px">{hof_cards}</div></div>'
        f'<div style="background:rgba(10,19,38,.90);border:1px solid rgba(251,113,133,.35);border-radius:15px;padding:14px">'
        f'<div style="display:flex;justify-content:space-between;align-items:center;margin-bottom:10px;flex-wrap:wrap;gap:6px">'
        f'<div><strong style="font-size:15.5px;color:#FB7185">💀 {sport_label} Wall of Fade — Hall of Shame</strong>'
        f'<div style="font-size:11px;color:#94A3B8">Top 5 {sport_label} Player Props to avoid or fade</div></div>'
        f'<span style="font-size:10px;font-weight:800;padding:2px 8px;border-radius:999px;background:rgba(251,113,133,.18);color:#FDA4AF;border:1px solid rgba(251,113,133,.4)">AVOID</span></div>'
        f'<div style="display:grid;gap:9px">{fade_cards}</div></div></div>'
    )


def inject_nba_hof(html: str, nba_hof: Dict[str, Any]) -> str:
    sec_html = f'<!-- GC_HOF_START --><section id="tab-hof" class="hidden">{render_hof_fade_section(nba_hof, "NBA")}</section><!-- GC_HOF_END -->\n'
    # Exact unified tab bar order: Game Lines | Player Props | HOF / Fade | Record | Matchups | Full Table | Export
    m = re.search(r'<div class="nav-strip">[\s\S]*?</div>', html)
    if m:
        gl_n = re.search(r'id="pillGL">([^<]*)<', m.group(0))
        pr_n = re.search(r'id="pillPicks">([^<]*)<', m.group(0))
        mt_n = re.search(r'Matchups <span class="nav-pill">([^<]*)<', m.group(0))
        tb_n = re.search(r'Full Table <span class="nav-pill">([^<]*)<', m.group(0))
        gl_s = gl_n.group(1) if gl_n else ""
        pr_s = pr_n.group(1) if pr_n else ""
        mt_s = mt_n.group(1) if mt_n else ""
        tb_s = tb_n.group(1) if tb_n else ""
        unified_nav = (
            '<div class="nav-strip">\n'
            f'      <button class="nav-btn" data-tab="gamelines" onclick="setTab(\'gamelines\')">Game Lines <span class="nav-pill" id="pillGL">{gl_s}</span></button>\n'
            f'      <button class="nav-btn active" data-tab="picks" onclick="setTab(\'picks\')">Player Props <span class="nav-pill" id="pillPicks">{pr_s}</span></button>\n'
            '      <button class="nav-btn" data-tab="hof" onclick="setTab(\'hof\')">HOF / Fade</button>\n'
            '      <button class="nav-btn" data-tab="ledger" onclick="setTab(\'ledger\')">Record</button>\n'
            f'      <button class="nav-btn" data-tab="board" onclick="setTab(\'board\')">Matchups <span class="nav-pill">{mt_s}</span></button>\n'
            f'      <button class="nav-btn" data-tab="table" onclick="setTab(\'table\')">Full Table <span class="nav-pill">{tb_s}</span></button>\n'
            '      <button class="nav-btn" data-tab="discord" onclick="setTab(\'discord\')">Export</button>\n'
            '    </div>'
        )
        html = html[:m.start()] + unified_nav + html[m.end():]
    html = html.replace(
        "['picks','gamelines','board','table','ledger','discord']",
        "['picks','gamelines','board','table','ledger','discord','hof']",
    )
    if "|| t === 'hof'" not in html:
        html = html.replace(
            "t === 'ledger' || t === 'discord' || t === 'gamelines'",
            "t === 'ledger' || t === 'discord' || t === 'gamelines' || t === 'hof'",
        )
    html = re.sub(r'<!-- GC_HOF_START -->.*?<!-- GC_HOF_END -->\s*', "", html, flags=re.DOTALL)
    html = html.replace('<section id="tab-ledger" class="hidden"></section>', sec_html + '<section id="tab-ledger" class="hidden"></section>', 1)
    return html


def inject_nfl_hof(html: str, nfl_hof: Dict[str, Any]) -> str:
    sec_html = f'<!-- GC_HOF_START --><div id="tab-hof" class="hidden">{render_hof_fade_section(nfl_hof, "NFL")}</div><!-- GC_HOF_END -->\n'
    # Exact unified tab bar order: Game Lines | Player Props | HOF / Fade | Record | SGP Builder (starts on Player Props!)
    m = re.search(r'<div class="tabs"[^>]*>[\s\S]*?</div>', html)
    if m:
        unified_tabs = (
            '<div class="tabs" style="background:var(--card);border:1px solid var(--border);border-radius:13px;padding:7px 9px;box-shadow:0 6px 20px rgba(0,0,0,.22)">'
            '<button class="tab" onclick="showTab(\'gl\',this)">Game Lines <span id="pillGL" style="opacity:.85;margin-left:3px"></span></button>'
            '<button class="tab active" onclick="showTab(\'pr\',this)">Player Props <span id="pillPR" style="opacity:.85;margin-left:3px"></span></button>'
            '<button class="tab" onclick="showTab(\'hof\',this)">HOF / Fade</button>'
            '<button class="tab" onclick="showTab(\'rec\',this)">Record</button>'
            '<button class="tab" onclick="showTab(\'sgp\',this)">SGP Builder</button>'
            '</div>'
        )
        html = html[:m.start()] + unified_tabs + html[m.end():]
    # Make NFL land on Player Props (matching NBA & NHL!)
    html = html.replace('<div id="tab-gl">', '<div id="tab-gl" class="hidden">', 1) if '<div id="tab-gl">' in html else html
    html = html.replace('<div id="tab-pr" class="hidden">', '<div id="tab-pr">', 1)
    html = html.replace(
        "['gl','pr','sgp','rec']",
        "['gl','pr','sgp','rec','hof']",
    )
    html = re.sub(r'<!-- GC_HOF_START -->.*?<!-- GC_HOF_END -->\s*', "", html, flags=re.DOTALL)
    html = html.replace('<div id="tab-rec" class="hidden"></div>', sec_html + '<div id="tab-rec" class="hidden"></div>', 1)
    return html


def build_ole_reliable_strip(nba_hof: Dict[str, Any], nfl_hof: Dict[str, Any]) -> str:
    """Compact 1-row '#1 Ole Reliable' strip for ALL tab (strictly labeled by sport!)."""
    import html as _h

    nhl_p = ROOT / "cache" / "nhl_prop_streaks.json"
    try:
        nhl_hof = json.loads(nhl_p.read_text(encoding="utf-8")) if nhl_p.exists() else {}
    except Exception:
        nhl_hof = {}

    items = [
        ("NBA", "#78BE20", "nba", (nba_hof.get("hof") or [None])[0]),
        ("NFL", "#4F95FF", "nfl", (nfl_hof.get("hof") or [None])[0]),
        ("NHL", "#FFB81C", "nhl", (nhl_hof.get("hof") or [None])[0]),
    ]
    chips = []
    for label, col, slug, top in items:
        if not top:
            continue
        pl = _h.escape(str(top.get("player") or ""))
        pk = f"{_h.escape(str(top.get('side','')))} {top.get('line','')} {_h.escape(str(top.get('market','')))}"
        rec = f"{top.get('hits',0)}/{top.get('gp',0)}"
        chips.append(
            f'<a href="#" onclick="if(window.parent)window.parent.location.hash=\'#{slug}\';return false;" '
            f'style="flex:1 1 200px;min-width:0;text-decoration:none;display:flex;align-items:center;justify-content:space-between;gap:8px;'
            f'background:rgba(255,255,255,.04);border:1px solid rgba(148,163,184,.18);border-left:3px solid {col};border-radius:10px;padding:7px 10px;color:#F4F7FC">'
            f'<div style="min-width:0"><span style="font-size:9px;font-weight:900;color:{col};letter-spacing:.05em">{label} #1 OLE RELIABLE</span>'
            f'<div style="font-size:12px;font-weight:800;white-space:nowrap;overflow:hidden;text-overflow:ellipsis">{pl}</div>'
            f'<div style="font-size:10.5px;color:#94A3B8">{pk}</div></div>'
            f'<strong style="font-size:13px;color:#22E3A0;white-space:nowrap">{rec}</strong></a>'
        )
    if not chips:
        return ""
    return (
        '<!-- GC_OLE_START --><div id="gcOleStrip" style="display:flex;gap:8px;flex-wrap:wrap;margin:-4px 0 12px">'
        + "".join(chips)
        + '</div><!-- GC_OLE_END -->'
    )


def build_sniper_locks_strip() -> str:
    """Compact mobile-friendly strip showing today's top Sniper Locks across NBA, NFL, and NHL."""
    try:
        from sniper_gate import annotate_game_lines_with_sniper, annotate_props_with_sniper
    except Exception:
        return ""
    picks: List[Dict[str, Any]] = []
    specs = [
        ("NBA", sorted(REPORTS.glob("????-??-??.json"), reverse=True), "#78BE20"),
        ("NFL", [REPORTS / "nfl_latest.json"], "#4F95FF"),
        ("NHL", [REPORTS / "nhl_latest.json"], "#FFB81C"),
        ("CBB", [REPORTS / "cbb_latest.json"], "#E4002B"),
    ]
    for sp, paths, col in specs:
        raw = {}
        for p in paths:
            if p.exists():
                try:
                    raw = json.loads(p.read_text(encoding="utf-8-sig"))
                    if raw.get("props") or raw.get("game_lines"):
                        break
                except Exception:
                    continue
        pr = list(raw.get("props") or [])
        annotate_props_with_sniper(pr, sp)
        for x in pr:
            if x.get("is_sniper"):
                picks.append({
                    "sport": sp, "color": col,
                    "player": str(x.get("player") or ""),
                    "side": str(x.get("side") or "").upper(),
                    "line": x.get("line"),
                    "market": str(x.get("market") or "").replace("_", " ").upper(),
                    "win": round(float(x.get("cal_win_prob_pct") or x.get("win_prob_pct") or 0), 1),
                    "edge": round(float(x.get("edge_pct") or 0), 1),
                    "cons": int(x.get("consistency_score") or 0),
                    "l10": f"{x.get('l10_hit_cnt',0)}/{x.get('l10_eval_n',0)}" if x.get("l10_eval_n") else "",
                })
        gls = list(raw.get("game_lines") or [])
        annotate_game_lines_with_sniper(gls, sp)
        for g in gls:
            if g.get("is_gl_sniper"):
                picks.append({
                    "sport": sp, "color": col,
                    "player": str(g.get("matchup") or ""),
                    "side": str(g.get("pick") or "").upper(),
                    "line": "",
                    "market": str(g.get("market") or "").replace("_", " ").upper(),
                    "win": round(float(g.get("cal_win_prob_pct") or g.get("win_prob_pct") or 0), 1),
                    "edge": round(float(g.get("edge_pct") or 0), 1),
                    "cons": int(g.get("gl_conviction") or 0),
                    "l10": "GAME",
                })
    if not picks:
        return ""
    picks.sort(key=lambda r: (-r["cons"], -r["edge"]))
    items = []
    for r in picks:
        _is_gl = (r["l10"] == "GAME")
        _pk_up = str(r["side"]).upper()
        _mu_clean = re.sub(r"\s*@\s*", " @ ", str(r["player"]).strip()) if _is_gl else str(r["player"]).strip()
        _mk_txt = html.escape(str(r["market"]), quote=True)
        if _is_gl:
            sc = "#6EE7B7" if _pk_up.startswith("OVER ") else ("#FDA4AF" if _pk_up.startswith("UNDER ") else "#E2E8F0")
            _ln_txt = ""
            _s_txt = html.escape(_pk_up, quote=True)
            _mk_short = str(r["market"]).replace("PUCKLINE", "PUCK").replace("SPREAD", "SPR").replace("TOTAL", "TOT")
            _l10_txt = f" · {html.escape(_mk_short, quote=True)}" if _mk_short else ""
            _sub_html = f'<div style="font-size:13px;font-weight:900;color:{sc};margin-top:2px">{_s_txt}</div>'
        else:
            sc = "#22E3A0" if _pk_up == "OVER" else "#FB7185"
            _s_txt = html.escape(_pk_up, quote=True)
            _ln_txt = html.escape(str(r["line"]), quote=True)
            _l10_txt = f" · L10 {html.escape(str(r['l10']), quote=True)}" if r["l10"] else ""
            _sub_html = f'<div style="font-size:11.5px;font-weight:800;color:{sc};margin-top:2px">{_s_txt} {_ln_txt} {_mk_txt}</div>'
        _p_txt = html.escape(_mu_clean, quote=True)
        items.append(
            f'<div style="flex:1 1 205px;background:rgba(10,20,38,.92);border:1px solid rgba(34,227,160,.35);'
            f'border-radius:10px;padding:8px 10px;display:flex;justify-content:space-between;align-items:center;gap:8px">'
            f'<div style="min-width:0">'
            f'<div style="font-size:9.5px;font-weight:800;color:{r["color"]};letter-spacing:.4px">{html.escape(str(r["sport"]), quote=True)} · A+ · CONS {r["cons"]}'
            f'{_l10_txt}</div>'
            f'<div style="font-size:12px;font-weight:800;color:#CBD5E1;white-space:nowrap;overflow:hidden;text-overflow:ellipsis;margin-top:1px">{_p_txt}</div>'
            f'{_sub_html}'
            f'</div>'
            f'<div style="text-align:right;white-space:nowrap">'
            f'<div style="font-size:12.5px;font-weight:900;color:#22E3A0">+{r["edge"]}%</div>'
            f'<div style="font-size:10px;color:#94A3B8">{r["win"]}% win</div>'
            f'</div></div>'
        )
    return (
        '<!-- GC_SNIPER_START --><div id="gcSniperStrip" style="margin:0 0 12px;padding:10px 12px;'
        'border-radius:12px;background:linear-gradient(135deg,rgba(16,185,129,.12),rgba(6,13,26,.94));'
        'border:1px solid rgba(34,227,160,.38)">'
        f'<div style="display:flex;justify-content:space-between;align-items:center;margin-bottom:8px;flex-wrap:wrap;gap:6px">'
        f'<strong style="font-size:13px;color:#22E3A0">Today\'s A+ Picks ({len(picks)}) — All 4 Sports</strong>'
        f'<span style="font-size:10.5px;color:#94A3B8">High win% · Low volatility · NBA · NFL · NHL · CBB</span></div>'
        f'<div style="display:flex;flex-wrap:wrap;gap:7px">{"".join(items)}</div>'
        '</div><!-- GC_SNIPER_END -->'
    )


def build_board_age_strip() -> str:
    """Compact live board-age badge bar so stale lines are immediately visible on /all."""
    now = time.time()
    nba_cands = sorted(REPORTS.glob("????-??-??.json"), reverse=True)
    items = [
        ("NBA", nba_cands[0] if nba_cands else REPORTS / "missing.json", "#78BE20"),
        ("NFL", REPORTS / "nfl_latest.json", "#4F95FF"),
        ("NHL", REPORTS / "nhl_latest.json", "#FFB81C"),
        ("CBB", REPORTS / "cbb_latest.json", "#E4002B"),
    ]
    pills = []
    for lbl, fp, col in items:
        if not fp.exists():
            pills.append(f'<span style="font-size:10px;font-weight:800;padding:2px 8px;border-radius:999px;background:rgba(244,63,94,.16);color:#FDA4AF">{lbl}: MISSING</span>')
            continue
        age_m = max(0.0, (now - fp.stat().st_mtime) / 60.0)
        age_s = f"{int(round(age_m))}m ago" if age_m < 120 else f"{age_m / 60.0:.1f}h ago"
        fg = "#6EE7B7" if age_m < 120 else ("#FDE68A" if age_m < 360 else "#FDA4AF")
        bg = "rgba(16,185,129,.12)" if age_m < 120 else ("rgba(245,158,11,.15)" if age_m < 360 else "rgba(244,63,94,.16)")
        pills.append(f'<span style="font-size:10px;font-weight:800;padding:2px 8px;border-radius:999px;background:{bg};color:{fg};border:1px solid {col}44">{lbl}: {age_s}</span>')
    pills.append('<span style="font-size:10px;font-weight:800;padding:2px 8px;border-radius:999px;background:rgba(56,189,248,.14);color:#7DD3FC;border:1px solid rgba(56,189,248,.35)">★ Polymarket &amp; Novig Primary</span>')
    return '<!-- GC_AGE_START --><div id="gcAgeStrip" style="display:flex;align-items:center;gap:6px;flex-wrap:wrap;margin:-4px 0 10px">' + "".join(pills) + '</div><!-- GC_AGE_END -->'


def sync_files(fast: bool = False) -> None:
    WEBSITE.mkdir(parents=True, exist_ok=True)
    rec_strip = compute_record_strip_html()
    age_strip = build_board_age_strip()
    if fast and (ROOT / "cache" / "hof_fade_nba.json").exists() and (ROOT / "cache" / "hof_fade_nfl.json").exists():
        nba_hof = json.loads((ROOT / "cache" / "hof_fade_nba.json").read_text(encoding="utf-8"))
        nfl_hof = json.loads((ROOT / "cache" / "hof_fade_nfl.json").read_text(encoding="utf-8"))
    else:
        try:
            import build_hof_fade
            nba_hof, nfl_hof = build_hof_fade.build_all()
        except Exception as exc:
            print(f"WARN: build_hof_fade skipped ({exc})")
            nba_hof, nfl_hof = {"hof": [], "fade": []}, {"hof": [], "fade": []}
    ole_strip = build_ole_reliable_strip(nba_hof, nfl_hof)
    sniper_strip = build_sniper_locks_strip()

    # Mirror NHL streaks leaderboard into cache/hof_fade_nhl.json so all 3 sports have uniform HOF/Fade caches
    nhl_st = ROOT / "cache" / "nhl_prop_streaks.json"
    if nhl_st.exists():
        try:
            shutil.copyfile(nhl_st, ROOT / "cache" / "hof_fade_nhl.json")
        except Exception:
            pass
    # Render ONE pixel-for-pixel identical HUD template for NBA, NFL, and NHL (only colors & markets differ!)
    import build_unified_sport_hud
    build_unified_sport_hud.write_all_unified(targets=(REPORTS, WEBSITE))

    for src_name, dst_name in MAPPING.items():
        if dst_name == "all.html":
            src = REPORTS / src_name
            if not src.exists():
                raise FileNotFoundError(f"Missing report: {src}")
            txt = src.read_text(encoding="utf-8")
            if OLD_EXPORT in txt:
                txt = txt.replace(OLD_EXPORT, NEW_EXPORT, 1)
                idx = txt.rfind("</script>")
                if idx != -1:
                    txt = txt[:idx] + CSV_HELPER + txt[idx + len("</script>") :]
            # Static Vercel hosting has no /api/bets server; keep bets in each visitor's localStorage with 0 console 404s!
            txt = txt.replace("const r=await fetch('/api/bets');", "const r={ok:false};")
            txt = re.sub(r"await\s+fetch\('/api/bets/[^']+'[^;]*\);", "void 0;", txt)
            txt = inject_enhancements(txt, is_all=True, rec_strip=(age_strip + rec_strip + sniper_strip + ole_strip))
            (WEBSITE / dst_name).write_text(txt, encoding="utf-8")
        else:
            # Apply shared mobile / OLED / Fav / Bell Curve / PNG Pick Card / Disclaimer layer
            dst = WEBSITE / dst_name
            txt = dst.read_text(encoding="utf-8")
            txt = inject_enhancements(txt, is_all=False, rec_strip="")
            dst.write_text(txt, encoding="utf-8")

    stamp_wrapper_ts()

    # Safety scan: refuse to deploy if anything sensitive appears in public files
    for f in sorted(WEBSITE.iterdir()):
        if not f.is_file() or f.name.startswith("."):
            continue
        content = f.read_text(encoding="utf-8", errors="ignore")
        if SECRET_RE.search(content):
            raise RuntimeError(f"ABORT: sensitive/local reference found in {f.name}")
        print(f"OK  {f.name:<12} {f.stat().st_size:>8,} bytes")


def deploy_vercel() -> int:
    npx = shutil.which("npx.cmd") or shutil.which("npx") or "npx.cmd"
    cmd = [npx, "--yes", "vercel", "deploy", "--prod", "--yes"]
    print("Running:", " ".join(cmd))
    return subprocess.call(cmd, cwd=str(WEBSITE))


if __name__ == "__main__":
    sync_files(fast=("--fast" in sys.argv))
    if "--deploy" in sys.argv:
        raise SystemExit(deploy_vercel())
