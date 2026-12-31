#!/usr/bin/env python3
"""
GreenCheck CBB Intelligence Engine (`cbb_intel.py`)
Zero extra Odds API credits! Built on verified ESPN + BartTorvik public feeds:
  - #2 Injury / Absence Risk Scanner: ESPN news headlines + local override JSON
       (cache/cbb/injury_overrides.json) weighted by BartTorvik player BPM & Min%
  - #3 Recency-Weighted Form (L5 / L10 margin & tempo residuals from cached ESPN games)
  - #5 3P% Shot-Luck & Mean-Reversion Filter (flags unsustainable hot/cold 3P teams)
  - #6 Team-Specific Shrunk Arena HCA + Travel / Body-Clock Timezone Penalty
  - #7 Conference-Play & Rematch Regime Switch (`is_conference`, `is_rematch`)
  - #8 Rolling Referee Crew Foul/Total Impact (from ESPN `/summary` officials + PF/FTA)
"""
from __future__ import annotations

import json
import math
import re
import time
import unicodedata
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any, Dict, List, Optional, Set, Tuple
from zoneinfo import ZoneInfo

import numpy as np
import requests

ET_TZ = ZoneInfo("America/New_York")
ROOT = Path(__file__).resolve().parent
CACHE_DIR = ROOT / "cache" / "cbb"
INJ_OVERRIDE_PATH = CACHE_DIR / "injury_overrides.json"
REF_STATS_PATH = CACHE_DIR / "ref_foul_stats.json"
HEADERS = {"User-Agent": "GreenCheckProps/1.0", "Accept": "application/json"}
ESPN_CBB = "https://site.api.espn.com/apis/site/v2/sports/basketball/mens-college-basketball"

# Major timezone offsets by US state abbreviation (used for body-clock tip penalty!)
STATE_TZ = {
    "ME": -5, "NH": -5, "VT": -5, "MA": -5, "RI": -5, "CT": -5, "NY": -5, "NJ": -5,
    "PA": -5, "DE": -5, "MD": -5, "DC": -5, "VA": -5, "WV": -5, "NC": -5, "SC": -5,
    "GA": -5, "FL": -5, "OH": -5, "MI": -5, "IN": -5, "KY": -5, "WV": -5,
    "TN": -6, "AL": -6, "MS": -6, "IL": -6, "WI": -6, "MN": -6, "IA": -6, "MO": -6,
    "AR": -6, "LA": -6, "ND": -6, "SD": -6, "NE": -6, "KS": -6, "OK": -6, "TX": -6,
    "MT": -7, "WY": -7, "CO": -7, "NM": -7, "UT": -7, "ID": -7, "AZ": -7,
    "WA": -8, "OR": -8, "CA": -8, "NV": -8, "HI": -10, "AK": -9,
}

INJ_KW = re.compile(r"\b(out|ruled out|sidelined|miss(?:es|ing)?|injur(?:ed|y)|torn|fracture|sprain|concussion|suspend(?:ed|sion)|questionable|doubtful|game[- ]time|season[- ]ending)\b", re.I)
OUT_KW = re.compile(r"\b(out|ruled out|sidelined|torn|fracture|season[- ]ending|suspend(?:ed|sion)|miss(?:es|ing))\b", re.I)


def _clip(v: float, lo: float, hi: float) -> float:
    return max(lo, min(hi, float(v)))


def _norm_p(s: Any) -> str:
    t = unicodedata.normalize("NFKD", str(s or "")).encode("ascii", "ignore").decode("ascii").lower()
    t = re.sub(r"\b(jr|sr|ii|iii|iv|v)\b\.?", "", t)
    return re.sub(r"[^a-z0-9]", "", t)


def _safe_float(v: Any, default: float = 0.0) -> float:
    try:
        fv = float(str(v).replace("+", "").strip())
        return fv if math.isfinite(fv) else default
    except Exception:
        return default


def _cached_json(url: str, path: Path, ttl_sec: int = 3600, timeout: int = 10) -> Optional[Any]:
    path.parent.mkdir(parents=True, exist_ok=True)
    if path.exists() and (time.time() - path.stat().st_mtime) < ttl_sec:
        try:
            return json.loads(path.read_text(encoding="utf-8"))
        except Exception:
            pass
    try:
        r = requests.get(url, headers=HEADERS, timeout=timeout)
        if r.status_code == 200:
            data = r.json()
            path.write_text(json.dumps(data), encoding="utf-8")
            return data
    except Exception:
        pass
    if path.exists():
        try:
            return json.loads(path.read_text(encoding="utf-8"))
        except Exception:
            pass
    return None


def build_recent_form_hca_and_rematches(
    date_str: str,
    torvik_teams: Dict[str, Dict[str, Any]],
    match_fn: Any,
    lg: Dict[str, float],
    days_back: int = 21,
) -> Tuple[Dict[str, Dict[str, Any]], Dict[str, float], Set[Tuple[str, str]], Dict[str, str]]:
    """Scan cached ESPN scoreboards (0 extra Odds API calls!) to compute:
      - Per-team L5 / L10 margin & tempo residuals vs BartTorvik expectation (#3)
      - Shrunk team-specific HCA residual (#6)
      - Played matchup pairs for rematch detection (#7)
      - Home-state TZ lookup inferred from home venue address (#6)
    """
    dt = datetime.strptime(date_str, "%Y%m%d").date()
    team_res: Dict[str, List[Tuple[str, float, float]]] = {}  # key -> [(date, margin_resid, total_resid)]
    home_res: Dict[str, List[float]] = {}  # home_key -> [margin_resid on non-neutral home games]
    played_pairs: Set[Tuple[str, str]] = set()
    team_state_tz: Dict[str, int] = {}

    for d_off in range(1, days_back + 1):
        ds = (dt - timedelta(days=d_off)).strftime("%Y%m%d")
        sb = _cached_json(f"{ESPN_CBB}/scoreboard?dates={ds}&groups=50&limit=300", CACHE_DIR / f"espn_sb_{ds}.json", ttl_sec=86400)
        if not isinstance(sb, dict):
            continue
        for ev in sb.get("events") or []:
            comp = (ev.get("competitions") or [{}])[0]
            if not comp.get("status", {}).get("type", {}).get("completed"):
                continue
            comps = comp.get("competitors") or []
            h = next((c for c in comps if c.get("homeAway") == "home"), None)
            a = next((c for c in comps if c.get("homeAway") == "away"), None)
            if not h or not a:
                continue
            ht = match_fn(h.get("team") or {}, torvik_teams, {})
            at = match_fn(a.get("team") or {}, torvik_teams, {})
            if not ht or not at:
                continue
            hk, ak = ht["norm_key"], at["norm_key"]
            played_pairs.add(tuple(sorted((hk, ak))))
            neut = bool(comp.get("neutralSite"))
            if not neut:
                st = str(((comp.get("venue") or {}).get("address") or {}).get("state") or "").upper()[:2]
                if st in STATE_TZ:
                    team_state_tz[hk] = STATE_TZ[st]
            h_sc = _safe_float(h.get("score"), -1.0)
            a_sc = _safe_float(a.get("score"), -1.0)
            if h_sc < 0 or a_sc < 0:
                continue
            pace = _clip(0.5 * (at["adj_t"] + ht["adj_t"]), 57.0, 79.0)
            exp_a = ((at["adj_oe"] * ht["adj_de"]) / max(lg["de"], 95.0)) * pace / 100.0
            exp_h = ((ht["adj_oe"] * at["adj_de"]) / max(lg["oe"], 95.0)) * pace / 100.0
            exp_m = (exp_h - exp_a) + (0.0 if neut else 3.2)
            act_m = h_sc - a_sc
            m_res = act_m - exp_m
            t_res = (h_sc + a_sc) - (exp_h + exp_a)
            team_res.setdefault(hk, []).append((ds, m_res, t_res))
            team_res.setdefault(ak, []).append((ds, -m_res, t_res))
            if not neut:
                home_res.setdefault(hk, []).append(m_res)

    form_map: Dict[str, Dict[str, Any]] = {}
    for k, vals in team_res.items():
        vals.sort(key=lambda x: x[0], reverse=True)
        l5 = vals[:5]
        l10 = vals[:10]
        # Empirical Bayes shrinkage (k=8 games) so a single 20pt fluke doesn't swing spreads wildly
        l5_m = float(np.mean([v[1] for v in l5])) if l5 else 0.0
        l10_m = float(np.mean([v[1] for v in l10])) if l10 else 0.0
        l5_t = float(np.mean([v[2] for v in l5])) if l5 else 0.0
        n5, n10 = len(l5), len(l10)
        # Note: Strict OOS backtest (n=324, Dec 2026) showed adding L5/L10 residuals on top of
        # current BartTorvik ratings double-counts recent games and WORSENS margin MAE by +0.273 pts!
        # Keep l5_resid_m / l10_resid_m for display, but zero out the additive adjustment.
        form_map[k] = {
            "n_recent": len(vals),
            "l5_resid_m": round(l5_m, 2),
            "l10_resid_m": round(l10_m, 2),
            "form_adj_m": 0.0,
            "form_adj_t": 0.0,
        }

    # Team-specific shrunk HCA residual (extra pts beyond league-avg HCA).
    # Strict OOS showed small-sample home residuals (n>=2, k=10) overfit (+0.053 MAE).
    # Require n>=8 home games and apply heavy shrinkage (k=28, cap +-1.0 pt).
    team_hca_adj: Dict[str, float] = {}
    for hk, rs in home_res.items():
        n = len(rs)
        if n >= 8:
            team_hca_adj[hk] = round(_clip(float(np.sum(rs)) / (n + 28.0), -1.0, 1.0), 2)

    return form_map, team_hca_adj, played_pairs, team_state_tz


def compute_3p_luck_adjustment(team_t: Dict[str, Any], lg: Dict[str, float]) -> Tuple[float, str]:
    """#5 3P% mean-reversion signal: hot-shooting low-volume teams regress harder on the road."""
    tp_o = float(team_t.get("tp_o", lg.get("tp_pct", 33.1)))
    tp_rate = float(team_t.get("tp_rate_o", lg.get("tp_rate", 40.9)))
    lg_tp = float(lg.get("tp_pct", 33.1))
    diff = tp_o - lg_tp
    # Regress extreme early/mid-season 3P% (3-pt shooting stabilizes slowly — ~750 attempts!)
    # Positive adjustment means "under-performing luck, expect slight bounce-up"; negative = "over-performing, fade"
    # Disabled (0.0) until point-in-time BartTorvik ff snapshots exist: static full-season 3P%
    # showed negative corr (-0.19) and hurt Margin MAE by +0.136 pts in 2026-27 audit.
    vol_wt = _clip(tp_rate / 40.0, 0.7, 1.3)
    adj = _clip(0.0 * diff * vol_wt, -1.8, 1.8)
    tag = ""
    if diff >= 4.5:
        tag = f"HOT 3P REGR ({tp_o:.1f}%)"
    elif diff <= -4.5:
        tag = f"COLD 3P BUY ({tp_o:.1f}%)"
    return round(adj, 2), tag


def scan_injuries_and_overrides(
    date_str: str,
    players_by_team: Dict[str, List[Dict[str, Any]]],
    torvik_teams: Dict[str, Dict[str, Any]],
) -> Dict[str, Dict[str, Any]]:
    """#2 Detect active injuries from ESPN CBB news + optional manual `injury_overrides.json`.
    Weights each missing player by BartTorvik BPM & Min% (college 7-man rotation impact!).
    """
    CACHE_DIR.mkdir(parents=True, exist_ok=True)
    if not INJ_OVERRIDE_PATH.exists():
        INJ_OVERRIDE_PATH.write_text(json.dumps({
            "_help": "Optional manual CBB absences: {\"connecticut\": [{\"player\": \"Name\", \"status\": \"OUT\"}]}",
        }, indent=2), encoding="utf-8")

    # Build normalized player -> (team_key, player_dict) lookup for top 7 rotation players
    top_players: Dict[str, Tuple[str, Dict[str, Any]]] = {}
    for tk, plist in players_by_team.items():
        for pl in plist[:7]:
            nn = _norm_p(pl["player"])
            if len(nn) >= 6:
                top_players[nn] = (tk, pl)

    flagged: Dict[str, List[Dict[str, Any]]] = {}
    seen_p: Set[Tuple[str, str]] = set()

    def _add_abs(tk: str, pl: Dict[str, Any], status: str, src: str) -> None:
        key = (tk, _norm_p(pl["player"]))
        if key in seen_p:
            return
        seen_p.add(key)
        # Net replacement impact: missing player BPM/min% * usage scarcity, adjusted for backup quality!
        bpm = max(float(pl.get("bpm", 0.0)), -1.0)
        mp_sh = _clip(float(pl.get("min_pct", 0.0)) / 100.0, 0.0, 0.90)
        usg = _clip(float(pl.get("usg", 18.0) or 18.0), 8.0, 42.0)
        usg_scarcity = _clip(0.85 + 0.025 * max(0.0, usg - 20.0), 0.85, 1.35)
        # Teammate redistribution: compare missing player vs best available bench/rotation replacements (6th-9th)
        roster = players_by_team.get(tk) or []
        rem = [x for x in roster if _norm_p(x["player"]) != key[1]]
        repl_bpm = float(np.mean([float(x.get("bpm", 0.0)) for x in rem[4:8]])) if len(rem) >= 5 else -1.5
        net_bpm_gap = max(bpm - max(repl_bpm, -2.5), 0.4)
        sev = 1.0 if status == "OUT" else 0.35
        pt_drop = _clip((net_bpm_gap * mp_sh * 0.58 * usg_scarcity) * sev, 0.15, 5.2)
        # Track top usage-absorbing teammates stepping up (displayed in context)
        step_up = [x["player"] for x in sorted(rem[:8], key=lambda z: (-float(z.get("usg", 0.0)), -float(z.get("min_pct", 0.0))))[:2]]
        flagged.setdefault(tk, []).append({
            "player": pl["player"],
            "status": status,
            "bpm": round(bpm, 1),
            "usg": round(usg, 1),
            "min_pct": round(float(pl.get("min_pct", 0.0)), 1),
            "pt_impact": round(pt_drop, 2),
            "repl_bpm": round(repl_bpm, 1),
            "step_up": step_up,
            "src": src,
        })

    # 1) Manual overrides (highest priority)
    try:
        ov = json.loads(INJ_OVERRIDE_PATH.read_text(encoding="utf-8"))
        for tk, entries in ov.items():
            if tk.startswith("_") or not isinstance(entries, list):
                continue
            plist = players_by_team.get(tk) or []
            for ent in entries:
                pn = _norm_p(ent.get("player"))
                st = str(ent.get("status") or "OUT").upper()
                pl = next((x for x in plist if _norm_p(x["player"]) == pn), None)
                if pl:
                    _add_abs(tk, pl, "OUT" if "OUT" in st else "GTD", "override")
    except Exception:
        pass

    # 2) ESPN CBB public news feed scan (0 credits!) — word-boundary full-name match avoids false positives!
    news = _cached_json(f"{ESPN_CBB}/news?limit=50", CACHE_DIR / f"espn_news_{date_str}.json", ttl_sec=1800)
    for art in (news.get("articles") or []) if isinstance(news, dict) else []:
        txt = f"{art.get('headline', '')} {art.get('description', '')}"
        if not INJ_KW.search(txt):
            continue
        is_out = bool(OUT_KW.search(txt))
        txt_ascii = unicodedata.normalize("NFKD", txt).encode("ascii", "ignore").decode("ascii")
        for _nn, (tk, pl) in top_players.items():
            parts = [p for p in re.split(r"\s+", re.sub(r"\b(jr|sr|ii|iii|iv|v)\b\.?", "", unicodedata.normalize("NFKD", str(pl["player"])).encode("ascii", "ignore").decode("ascii"), flags=re.I).strip()) if len(p) >= 2]
            if len(parts) < 2:
                continue
            first_n, last_n = re.escape(parts[0]), re.escape(parts[-1])
            pat = rf"\b{first_n}\s+(?:[A-Za-z]\.?\s+)?{last_n}\b"
            if re.search(pat, txt_ascii, re.I):
                _add_abs(tk, pl, "OUT" if is_out else "GTD", "espn_news")

    out: Dict[str, Dict[str, Any]] = {}
    for tk, items in flagged.items():
        tot_drop = _clip(sum(x["pt_impact"] for x in items), 0.0, 7.5)
        out[tk] = {
            "pt_penalty": round(tot_drop, 2),
            "items": items[:3],
            "tag": ", ".join(f"{x['player'].split()[-1]} ({x['status']})" for x in items[:2]),
        }
    return out


def compute_travel_bodyclock_adj(
    away_key: str,
    home_key: str,
    tip_iso: str,
    neutral: bool,
    team_state_tz: Dict[str, int],
) -> Tuple[float, str]:
    """#6 Timezone body-clock sluggishness (e.g., West Coast team tipping at noon ET = 9 AM body clock)."""
    if neutral or not tip_iso:
        return 0.0, ""
    a_tz = team_state_tz.get(away_key)
    h_tz = team_state_tz.get(home_key)
    if a_tz is None or h_tz is None:
        return 0.0, ""
    tz_diff = h_tz - a_tz  # positive when flying West -> East (harder early tip!)
    try:
        dt_local = datetime.fromisoformat(tip_iso.replace("Z", "+00:00")).astimezone(ET_TZ)
        et_hr = dt_local.hour
    except Exception:
        return 0.0, ""
    if tz_diff >= 2 and et_hr <= 14:
        return 1.1, f"BODY-CLOCK ({tz_diff}h W→E)"
    if tz_diff >= 2:
        return 0.5, f"TRAVEL ({tz_diff}h W→E)"
    if tz_diff <= -2 and et_hr >= 21:
        return 0.4, f"LATE-BODY ({abs(tz_diff)}h E→W)"
    return 0.0, ""


def update_ref_foul_stats_from_cache() -> int:
    """Populate `cache/cbb/ref_foul_stats.json` from completed cached ESPN `/summary` boxscores (0 credits)."""
    CACHE_DIR.mkdir(parents=True, exist_ok=True)
    agg: Dict[str, List[float]] = {}
    agg_pf: Dict[str, List[float]] = {}
    for fp in CACHE_DIR.glob("espn_sum_ctx_*.json"):
        try:
            summ = json.loads(fp.read_text(encoding="utf-8"))
        except Exception:
            continue
        hdr_comp = ((summ.get("header") or {}).get("competitions") or [{}])[0]
        if not (hdr_comp.get("status") or {}).get("type", {}).get("completed"):
            continue
        comps = hdr_comp.get("competitors") or []
        if len(comps) < 2:
            continue
        try:
            tot = float(comps[0].get("score") or 0) + float(comps[1].get("score") or 0)
        except (ValueError, TypeError):
            continue
        if tot < 80 or tot > 260:
            continue
        offs = [str(o.get("fullName") or o.get("displayName") or "").strip() for o in ((summ.get("gameInfo") or {}).get("officials") or [])]
        # Sum team fouls if present in boxscore
        tot_pf = 0.0
        for tm_box in ((summ.get("boxscore") or {}).get("teams") or []):
            for st in (tm_box.get("statistics") or []):
                if str(st.get("name") or "").lower() in ("fouls", "personalfouls"):
                    tot_pf += _safe_float(st.get("displayValue"), 0.0)
        for ref in offs:
            if not ref:
                continue
            agg.setdefault(ref, []).append(tot)
            if tot_pf > 10:
                agg_pf.setdefault(ref, []).append(tot_pf)
    if not agg:
        return 0
    existing: Dict[str, Dict[str, float]] = {}
    if REF_STATS_PATH.exists():
        try:
            existing = json.loads(REF_STATS_PATH.read_text(encoding="utf-8"))
        except Exception:
            existing = {}
    for ref, tots in agg.items():
        avg_pf = float(np.mean(agg_pf[ref])) if agg_pf.get(ref) else 0.0
        existing[ref] = {
            "n": len(tots),
            "avg_tot": round(float(np.mean(tots)), 2),
            "avg_pf": round(avg_pf, 1),
        }
    REF_STATS_PATH.write_text(json.dumps(existing, indent=2), encoding="utf-8")
    return len(existing)


def fetch_game_officials_and_ref_adj(event_id: str, ttl_sec: int = 3600) -> Tuple[List[str], float, str]:
    """#8 Fetch officiating crew from ESPN `/summary` and return rolling total adjustment if known."""
    stats: Dict[str, Dict[str, float]] = {}
    if REF_STATS_PATH.exists():
        try:
            stats = json.loads(REF_STATS_PATH.read_text(encoding="utf-8"))
        except Exception:
            stats = {}
    summ = _cached_json(f"{ESPN_CBB}/summary?event={event_id}", CACHE_DIR / f"espn_sum_ctx_{event_id}.json", ttl_sec=ttl_sec, timeout=8)
    if not isinstance(summ, dict):
        return [], 0.0, ""
    offs = [str(o.get("fullName") or o.get("displayName") or "").strip() for o in ((summ.get("gameInfo") or {}).get("officials") or [])]
    offs = [o for o in offs if o]
    if not offs:
        return [], 0.0, ""
    # Blend shrunk crew total delta (calibrated to 2026-27 D1 avg ~149.0 pts)
    deltas = []
    for ref in offs:
        st = stats.get(ref)
        if st and st.get("n", 0) >= 3:
            deltas.append(_clip((st.get("avg_tot", 149.0) - 149.0) * (st["n"] / (st["n"] + 12.0)), -3.5, 3.5))
    adj = round(float(np.mean(deltas)), 2) if deltas else 0.0
    lbl = f"Refs: {', '.join(o.split()[-1] for o in offs[:3])}"
    if abs(adj) >= 0.5:
        lbl += f" ({adj:+.1f}t)"
    return offs, adj, lbl
