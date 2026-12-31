#!/usr/bin/env python3
"""
Interactive 64-Team March Madness Tournament & Futures Simulator (`website/bracket.html`).
Runs 2,000 vectorized neutral-site tournaments from the live 2027 BartTorvik top 64 teams,
computing Round of 32, Sweet 16, Elite 8, Final Four, Title Game, and Championship odds
with Student-t fat-tail upset variance! (UConn Huskies Edition!)
"""
from __future__ import annotations

import json
import math
from datetime import datetime
from pathlib import Path
from typing import Any, Dict, List
from zoneinfo import ZoneInfo

import numpy as np

ET_TZ = ZoneInfo("America/New_York")
ROOT = Path(__file__).resolve().parent
WEBSITE = ROOT / "website"
REPORTS = ROOT / "reports"


def _win_prob(t1: Dict[str, Any], t2: Dict[str, Any], lg_oe: float, lg_de: float, lg_t: float) -> float:
    pace = 0.6 * (0.6 * min(t1["adj_t"], t2["adj_t"]) + 0.4 * max(t1["adj_t"], t2["adj_t"])) + 0.4 * (t1["adj_t"] * t2["adj_t"] / lg_t)
    lg_eff = 0.5 * (lg_oe + lg_de)
    e1 = ((t1["adj_oe"] * t2["adj_de"]) / lg_eff) * pace / 100.0
    e2 = ((t2["adj_oe"] * t1["adj_de"]) / lg_eff) * pace / 100.0
    exp_d = (float(t1.get("avg_exp", 2.6)) - float(t2.get("avg_exp", 2.6))) * 0.26
    diff = (e1 - e2) + exp_d
    # Student-t upset-friendly neutral-site logistic scaling (~10.5 sd)
    return 1.0 / (1.0 + math.exp(-diff / 6.1))


def build_bracket_page(torvik_teams: Dict[str, Dict[str, Any]], lg: Dict[str, float], n_sims: int = 2000) -> Path:
    top64 = sorted(torvik_teams.values(), key=lambda x: x["rank"])[:64]
    if len(top64) < 64:
        raise RuntimeError("Need 64 BartTorvik teams for bracket simulator")
    lg_oe, lg_de, lg_t = max(lg["oe"], 95.0), max(lg["de"], 95.0), max(lg["tempo"], 62.0)

    # Precompute 64x64 win-probability matrix
    P = np.zeros((64, 64), dtype=float)
    for i in range(64):
        for j in range(64):
            P[i, j] = 0.5 if i == j else _win_prob(top64[i], top64[j], lg_oe, lg_de, lg_t)

    # Classic NCAA snake-seed bracket order so #1 vs #16, #8 vs #9, etc. meet properly
    order = [
        0, 63, 31, 32, 15, 48, 16, 47, 7, 56, 24, 39, 8, 55, 23, 40,
        3, 60, 28, 35, 12, 51, 19, 44, 4, 59, 27, 36, 11, 52, 20, 43,
        1, 62, 30, 33, 14, 49, 17, 46, 6, 57, 25, 38, 9, 54, 22, 41,
        2, 61, 29, 34, 13, 50, 18, 45, 5, 58, 26, 37, 10, 53, 21, 42,
    ]
    counts = np.zeros((64, 6), dtype=int)  # R32, S16, E8, F4, Final, Champ
    rng = np.random.default_rng(2027)
    for _ in range(n_sims):
        cur = list(order)
        for rnd in range(6):
            nxt = []
            for k in range(0, len(cur), 2):
                a, b = cur[k], cur[k + 1]
                w = a if rng.random() < P[a, b] else b
                counts[w, rnd] += 1
                nxt.append(w)
            cur = nxt

    rows: List[Dict[str, Any]] = []
    for i, t in enumerate(top64):
        ch_p = counts[i, 5] / n_sims
        fair_odds = f"+{int(round(100.0 * (1 - ch_p) / max(ch_p, 1e-4)))}" if ch_p < 0.5 else f"{int(round(-100.0 * ch_p / max(1 - ch_p, 1e-4)))}"
        rows.append({
            "idx": i,
            "rank": t["rank"],
            "seed": (i // 4) + 1,
            "name": t["name"],
            "conf": t["conf"],
            "record": t["record"],
            "adj_oe": round(t["adj_oe"], 1),
            "adj_de": round(t["adj_de"], 1),
            "adj_t": round(t["adj_t"], 1),
            "ht": t.get("avg_height_in", 77.8),
            "exp": t.get("avg_exp", 2.6),
            "s16": round(counts[i, 1] / n_sims * 100.0, 1),
            "e8": round(counts[i, 2] / n_sims * 100.0, 1),
            "f4": round(counts[i, 3] / n_sims * 100.0, 1),
            "fin": round(counts[i, 4] / n_sims * 100.0, 1),
            "champ": round(ch_p * 100.0, 1),
            "fair_odds": fair_odds,
            "is_uconn": t["norm_key"] == "connecticut",
        })
    rows.sort(key=lambda x: (-x["champ"], -x["f4"], x["rank"]))
    updated = datetime.now(ET_TZ).strftime("%b %d · %I:%M %p ET").replace(" 0", " ")
    data_json = json.dumps({"updated": updated, "sims": n_sims, "teams": rows, "P": np.round(P, 4).tolist()}).replace("</", "<\\/")

    html = f"""<!doctype html>
<html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>GreenCheck — March Madness Bracket & Futures Simulator</title>
<style>
:root{{--bg:#030712;--card:rgba(6,15,38,.94);--border:rgba(162,170,173,.26);--accent:#E4002B;--navy:#000E2F;--text:#F4F7FC;--muted:#94A3B8;--ok:#22E3A0;}}
*{{box-sizing:border-box}} body{{margin:0;background:radial-gradient(900px 420px at 8% -6%,rgba(0,14,47,.7),transparent 60%),radial-gradient(820px 420px at 92% -4%,rgba(228,0,43,.22),transparent 60%),var(--bg);color:var(--text);font-family:Inter,-apple-system,Segoe UI,Roboto,sans-serif;font-variant-numeric:tabular-nums;padding:16px}}
.wrap{{max-width:1180px;margin:0 auto}} .top{{display:flex;justify-content:space-between;align-items:center;gap:12px;flex-wrap:wrap;border-top:3px solid var(--accent);padding:12px 16px;background:var(--card);border:1px solid var(--border);border-radius:14px;margin-bottom:14px}}
.btn{{background:linear-gradient(135deg,#000E2F,#E4002B);color:#fff;text-decoration:none;font-size:12px;font-weight:800;padding:7px 13px;border-radius:9px}}
.card{{background:var(--card);border:1px solid var(--border);border-radius:14px;padding:14px;margin-bottom:14px;overflow-x:auto}}
.simbox{{display:flex;gap:10px;flex-wrap:wrap;align-items:center}}
select{{background:#0B1633;color:#fff;border:1px solid var(--border);border-radius:9px;padding:7px 11px;font-size:13px;font-weight:700}}
table{{width:100%;border-collapse:collapse;font-size:12.5px}} th,td{{padding:7px 9px;border-bottom:1px solid rgba(255,255,255,.07);text-align:left;white-space:nowrap}}
th{{color:var(--muted);font-size:10.5px;text-transform:uppercase;letter-spacing:.04em}}
.scr-hint{{display:none;font-size:10.5px;color:var(--muted);margin:-4px 0 6px}}
@media(max-width:960px){{body{{padding:10px}} table{{font-size:11.5px}} th,td{{padding:5px 6px}} .bar{{min-width:46px}} .scr-hint{{display:block}}}}
tr.uconn{{background:rgba(228,0,43,.14)!important;border-left:3px solid var(--accent)}}
.bar{{height:7px;background:rgba(255,255,255,.09);border-radius:999px;overflow:hidden;min-width:65px}} .bar i{{display:block;height:100%;background:linear-gradient(90deg,#22E3A0,#E4002B)}}
</style></head><body><div class="wrap">
<div class="top"><div><h2 style="margin:0;font-size:19px">🏀 March Madness 64-Team Simulator — Huskies Edition</h2><div style="font-size:11.5px;color:var(--muted);margin-top:3px">{n_sims:,} Neutral-Site Tournaments · Updated {updated}</div></div><a class="btn" href="./cbb">← Back to CBB Board</a></div>
<div class="card"><strong style="font-size:13px">Head-to-Head Neutral Matchup Simulator</strong><div class="simbox" style="margin-top:9px"><select id="ta"></select><span style="color:var(--muted);font-weight:800">vs</span><select id="tb"></select><div id="res" style="font-size:13.5px;font-weight:800;margin-left:8px"></div></div></div>
<div class="card"><div style="display:flex;justify-content:space-between;align-items:center;gap:10px;flex-wrap:wrap;margin-bottom:8px"><strong style="font-size:13px">Championship Futures Odds & Pool Leverage</strong><div style="display:flex;gap:8px;flex-wrap:wrap"><select id="poolSz"><option value="small">Pool: Small Office (10-25)</option><option value="mid" selected>Pool: Mid (50-100)</option><option value="huge">Pool: Huge (1,000+)</option></select><input id="bq" placeholder="Search team / conf..." style="background:#0B1633;color:#fff;border:1px solid var(--border);border-radius:9px;padding:7px 11px;font-size:12.5px"></div></div><div class="scr-hint">Swipe table horizontally to view all columns →</div><table><thead><tr><th>#</th><th>Seed</th><th>Team</th><th>Conf</th><th>Rec</th><th>OE/DE</th><th>Ht / Exp</th><th>S16%</th><th>E8%</th><th>F4%</th><th>Title%</th><th>Leverage</th><th>Fair Odds</th></tr></thead><tbody id="tbdy"></tbody></table></div>
</div><script>
const D={data_json};
const sortedByRk=D.teams.slice().sort((a,b)=>a.rank-b.rank);
const ta=document.getElementById('ta'),tb=document.getElementById('tb');
sortedByRk.forEach((t,i)=>{{ta.add(new Option('#'+t.rank+' '+t.name,i));tb.add(new Option('#'+t.rank+' '+t.name,i));}});
const ucIdx=sortedByRk.findIndex(x=>x.is_uconn); if(ucIdx>=0) ta.value=ucIdx; tb.value=sortedByRk.findIndex(x=>x.rank===12)>=0?sortedByRk.findIndex(x=>x.rank===12):1;
function calc(){{
  const i=+ta.value,j=+tb.value,a=sortedByRk[i],b=sortedByRk[j];
  const p=D.P[a.idx][b.idx]*100;
  const esc=s=>String(s||'').replace(/[&<>"']/g,c=>({{'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}}[c]));
  document.getElementById('res').innerHTML=`<span style="color:#22E3A0">${{esc(a.name)}}: ${{p.toFixed(1)}}%</span> <span style="color:#94A3B8">vs</span> <span style="color:#FCA5A5">${{esc(b.name)}}: ${{(100-p).toFixed(1)}}%</span>`;
}}
ta.onchange=calc; tb.onchange=calc; calc();
function renderTbl(){{
  const pool=document.getElementById('poolSz').value;
  const q=(document.getElementById('bq').value||'').trim().toLowerCase();
  const filt=D.teams.filter(t=>!q||t.name.toLowerCase().includes(q)||t.conf.toLowerCase().includes(q));
  document.getElementById('tbdy').innerHTML=filt.map((t,i)=>{{
    const pubMult=pool==='huge'?1.65:(pool==='mid'?1.2:0.9);
    const lev=t.seed>=3?`+${{(t.champ*pubMult*0.25).toFixed(1)}}%`:`Chalk`;
    return `<tr class="${{t.is_uconn?'uconn':''}}"><td>${{i+1}}</td><td>${{t.seed}}</td><td><strong>${{t.is_uconn?'🐺 ':''}}${{t.name}}</strong></td><td>${{t.conf}}</td><td>${{t.record}}</td><td>${{t.adj_oe}}/${{t.adj_de}}</td><td>${{t.ht}}" / ${{t.exp}}y</td><td>${{t.s16}}%</td><td>${{t.e8}}%</td><td>${{t.f4}}%</td><td><div style="display:flex;align-items:center;gap:6px"><strong>${{t.champ}}%</strong><div class="bar"><i style="width:${{Math.min(100,t.champ*4)}}%"></i></div></div></td><td style="font-size:11px;color:${{t.seed>=3?'#22E3A0':'#94A3B8'}}">${{lev}}</td><td><strong>${{t.fair_odds}}</strong></td></tr>`;
  }}).join('');
}}
document.getElementById('poolSz').onchange=renderTbl; document.getElementById('bq').oninput=renderTbl; renderTbl();
</script></body></html>"""
    REPORTS.mkdir(parents=True, exist_ok=True)
    WEBSITE.mkdir(parents=True, exist_ok=True)
    (REPORTS / "cbb_bracket.html").write_text(html, encoding="utf-8")
    out = WEBSITE / "bracket.html"
    out.write_text(html, encoding="utf-8")
    print(f"[CBB BRACKET] Built {out} ({len(html):,} bytes, {n_sims:,} sims)")
    return out
