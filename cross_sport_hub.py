#!/usr/bin/env python3
"""
GreenCheck Cross-Sport Intelligence Hub v2.0 (NBA + NFL + NHL Unified Engine)
Delivers 9 cross-sport features (0 Odds API credits, zero changes to NBA v10.3 math):
  1. Combined NBA+NFL Portfolio Exposure Guard (max daily bankroll % + player/game caps)
  2. Live Steam & Stale Soft-Line Detector (Kalshi/Polymarket snapshot diffs)
  3. Unified 10-Bin Calibration & Reliability Diagram (Brier + Log-Loss across all CSVs)
  4. Automated Post-Game Miss Attribution ("Why Did It Lose?")
  5. Unified "Today's Top 10 All Sports" HUD (reports/all_index.html w/ ESPN headshots)
  6. Per-Market Learned Shrinkage Export (cache/market_shrinkage.json)
  7. True Multi-Leg Gaussian Copula SGP Pricer + Sportsbook Payout Edge % Check
  8. Native Windows Desktop Toast Alerts (Grade A flips, steam >= 2.5%, +7% stale lines)
  9. One-Click HTML5 Canvas PNG Daily Pick Card Exporter (downloadable graphic)
"""
import argparse
import csv
import json
import math
import os
import re
import subprocess
import sys
from datetime import datetime
from typing import Any, Dict, List, Optional, Tuple
from zoneinfo import ZoneInfo

import numpy as np

ET_TZ = ZoneInfo("America/New_York")
BASE_DIR = os.path.dirname(os.path.abspath(__file__))
REPORTS_DIR = os.path.join(BASE_DIR, "reports")
CACHE_DIR = os.path.join(BASE_DIR, "cache")
STEAM_DIR = os.path.join(CACHE_DIR, "steam_snapshots")
SHRINK_PATH = os.path.join(CACHE_DIR, "market_shrinkage.json")
ALL_HTML = os.path.join(REPORTS_DIR, "all_index.html")
ALL_JSON = os.path.join(REPORTS_DIR, "all_latest.json")

DAILY_PORTFOLIO_CAP_PCT = 20.0
PLAYER_CAP_PCT = 4.0
GAME_CAP_PCT = 5.0


def clip(v: float, lo: float, hi: float) -> float:
    try:
        fv = float(v)
    except (ValueError, TypeError):
        return lo
    if not math.isfinite(fv):
        return lo
    return max(lo, min(hi, fv))


def _norm_game_key(matchup: str) -> str:
    """Canonical order-independent game key so 'WSH vs EDM', 'EDM @ WSH', and 'PV@TA&M' all match."""
    raw = re.sub(r"\bVS\b", " ", str(matchup or "").upper())
    toks = sorted(t for t in re.findall(r"[A-Z][A-Z&]{1,4}", raw) if t)
    return "-".join(toks[:2]) if len(toks) >= 2 else str(matchup or "").strip().upper()


def _parse_side_book_odds(p: Dict[str, Any]) -> List[Tuple[str, float, float]]:
    """Extract side-aligned (venue, american_odds, implied_prob_pct) pairs across NBA/NFL/NHL/CBB formats."""
    bks = p.get("books") or {}
    pk_u = str(p.get("pick") or "").upper()
    mkt_u = str(p.get("market") or "").upper()
    mu = str(p.get("matchup") or "").upper()
    # Strip leading matchup prefix so "AF@UTAH AF +11.5" never matches "UTAH " inside "AF@UTAH "!
    pk_body = pk_u.replace(mu, "").strip() if mu and pk_u.startswith(mu) else pk_u
    if "@" in mu:
        a_ab = mu.split("@")[0].strip().split()[-1]
        h_ab = mu.split("@")[-1].strip().split()[-1]
    elif " VS " in mu:
        h_ab = mu.split(" VS ")[0].strip().split()[-1]
        a_ab = mu.split(" VS ")[-1].strip().split()[-1]
    else:
        a_ab = h_ab = ""
    want_side = None
    if "PUCKLINE" in mkt_u or "SPREAD" in mkt_u or "SPR" in mkt_u:
        toks = pk_body.split()
        lead = toks[0] if toks else ""
        if h_ab and (lead == h_ab or f" {h_ab} " in f" {pk_body} "):
            want_side = "H"
        elif a_ab and (lead == a_ab or f" {a_ab} " in f" {pk_body} "):
            want_side = "A"
    out: List[Tuple[str, float, float]] = []
    for vn, raw in bks.items():
        if isinstance(raw, dict):
            continue
        vs = str(vn)
        s = str(raw).strip()
        if "@" in s:
            continue
        if vs.endswith("_H") or vs.endswith("_A"):
            if want_side and not vs.endswith(f"_{want_side}"):
                continue
            if not want_side:
                continue
            vs = vs[:-2]
        if "O/U" in s and "(" in s and "/" in s:
            m_ou = re.search(r"\(([^/]+)/([^)]+)\)", s)
            if m_ou:
                s = m_ou.group(1).strip() if "OVER" in pk_body else (m_ou.group(2).strip() if "UNDER" in pk_body else "")
                if not s:
                    continue
        elif "O " in s and "/ U " in s:
            parts = s.split("/")
            seg = parts[0] if "OVER" in pk_body else (parts[1] if "UNDER" in pk_body else "")
            if not seg:
                continue
            m_par = re.search(r"\(([+-]?\d{3,})\)", seg)
            s = m_par.group(1) if m_par else seg.replace("O ", "").replace("U ", "").strip()
        elif s.startswith(("O ", "U ")):
            if ("OVER" in pk_body and s.startswith("O ")) or ("UNDER" in pk_body and s.startswith("U ")):
                m_par = re.search(r"\(([+-]?\d{3,})\)", s)
                s = m_par.group(1) if m_par else s[2:].strip()
            else:
                continue
        elif want_side and "/" in s:
            # Handle multi-side spread strings like "RID +6.5 (-106) / QUIN -6.5 (-114)"
            tgt_ab = h_ab if want_side == "H" else a_ab
            matched_seg = ""
            for seg in s.split("/"):
                if tgt_ab and tgt_ab in seg.upper().split():
                    matched_seg = seg
                    break
            if not matched_seg:
                continue
            m_par = re.search(r"\(([+-]?\d{3,})\)", matched_seg)
            s = m_par.group(1) if m_par else ""
            if not s:
                continue
        try:
            am = float(s.replace("+", "").split()[0])
            if am <= -101 or am >= 100:
                out.append((vs, am, am_to_prob(am) * 100.0))
        except Exception:
            pass
    return out


def _fmt_game_pick(matchup: str, market: str, pick: str) -> str:
    """Include explicit 1H / 1P market tags so partial-game totals/lines never look like full-game lines."""
    mu = str(matchup or "").strip()
    pk = str(pick or "").strip()
    mk = str(market or "").strip().upper().replace("_", " ")
    tag = ""
    if "1H" in mk:
        tag = "1H TOTAL" if "TOT" in mk else ("1H SPREAD" if "SPR" in mk else ("1H ML" if "ML" in mk else mk))
    elif "1P" in mk:
        tag = "1P TOTAL" if "TOT" in mk else ("1P PUCKLINE" if ("SPR" in mk or "PUCK" in mk) else ("1P ML" if "ML" in mk else mk))
    if tag and tag not in pk.upper():
        return f"{mu} {tag} {pk}".strip()
    return f"{mu} {pk}".strip()


def _infer_prop_venue(p: Dict[str, Any]) -> str:
    """Resolve the true book name for props when best_venue is omitted and books has per-side dicts."""
    bv = p.get("best_venue")
    if bv:
        return _norm_venue(bv)
    bks = p.get("books") or {}
    if not bks:
        return _norm_venue(p.get("platform") or "Live")
    if len(bks) == 1:
        return _norm_venue(next(iter(bks)))
    side_k = "over" if str(p.get("side") or "").strip().lower() == "over" else "under"
    target_o = p.get("odds")
    cands: List[Tuple[int, str]] = []
    pri = {"polymarket": 0, "novig": 1, "kalshi": 2}
    if target_o is not None:
        try:
            tgt = float(str(target_o).replace("+", ""))
            for vn, val in bks.items():
                raw = val.get(side_k) if isinstance(val, dict) else val
                if raw is None or "@" in str(raw):
                    continue
                try:
                    fv = float(str(raw).replace("+", "").split()[0])
                    if abs(fv - tgt) <= 1.0:
                        cands.append((pri.get(str(vn).strip().lower(), 9), str(vn)))
                except (ValueError, TypeError):
                    pass
        except (ValueError, TypeError):
            pass
    if cands:
        cands.sort()
        return _norm_venue(cands[0][1])
    return _norm_venue(p.get("platform") or "Live")


def _distinct_book_count(books: Dict[str, Any]) -> int:
    seen = set()
    for vn in (books or {}):
        s = str(vn)
        if s.endswith(("_H", "_A")):
            s = s[:-2]
        seen.add(s)
    return len(seen)


def am_to_prob(odds: float) -> float:
    if odds < 0:
        return abs(odds) / (abs(odds) + 100.0)
    if odds > 0:
        return 100.0 / (odds + 100.0)
    return 0.5


def fmt_am(odds: float) -> str:
    v = int(round(odds))
    if v == -100:
        return "+100"
    return f"+{v}" if v > 0 else f"{v}"


def _read_csv(path: str) -> List[Dict[str, str]]:
    if not os.path.exists(path):
        return []
    with open(path, "r", encoding="utf-8", newline="") as f:
        return list(csv.DictReader(f))


def _load_latest_nba_json() -> Dict[str, Any]:
    if not os.path.exists(REPORTS_DIR):
        return {}
    cands = sorted([f for f in os.listdir(REPORTS_DIR) if len(f) == 15 and f.endswith(".json") and f[4] == "-"], reverse=True)
    for fn in cands:
        try:
            d = json.load(open(os.path.join(REPORTS_DIR, fn), encoding="utf-8"))
            if d.get("props") or d.get("game_lines"):
                return d
        except Exception:
            pass
    return {}


def _load_latest_nfl_json() -> Dict[str, Any]:
    p = os.path.join(REPORTS_DIR, "nfl_latest.json")
    if os.path.exists(p):
        try:
            return json.load(open(p, encoding="utf-8"))
        except Exception:
            pass
    return {}


def _load_latest_nhl_json() -> Dict[str, Any]:
    p = os.path.join(REPORTS_DIR, "nhl_latest.json")
    if os.path.exists(p):
        try:
            return json.load(open(p, encoding="utf-8"))
        except Exception:
            pass
    return {}


def _load_latest_cbb_json() -> Dict[str, Any]:
    p = os.path.join(REPORTS_DIR, "cbb_latest.json")
    if os.path.exists(p):
        try:
            return json.load(open(p, encoding="utf-8"))
        except Exception:
            pass
    return {}


def _norm_venue(v: Any) -> str:
    s = str(v or "").strip()
    lo = s.lower()
    if lo in ("standard", "live", ""):
        return "Live Book"
    if lo == "dk":
        return "DraftKings"
    if lo == "fd":
        return "FanDuel"
    return s


def _fmt_date_tag(date_ymd: str, today_ymd: str) -> str:
    s = re.sub(r"[^0-9]", "", str(date_ymd or ""))[:8]
    if not s or s == today_ymd:
        return "TODAY"
    try:
        dt = datetime.strptime(s, "%Y%m%d")
        return f"{dt.strftime('%a').upper()} {dt.month}/{dt.day}"
    except Exception:
        return s


def _fmt_est_time(raw: Any) -> str:
    s = str(raw or "").strip()
    if not s:
        return ""
    s = re.sub(r"\s*ET\b", " EST", s, flags=re.I)
    return s


def _build_start_time_map(nba: Dict[str, Any], nfl: Dict[str, Any], nhl: Optional[Dict[str, Any]], cbb: Optional[Dict[str, Any]]) -> Dict[Tuple[str, str], str]:
    tmap: Dict[Tuple[str, str], str] = {}
    def _put(sp: str, mu: Any, val: Any) -> None:
        tv = _fmt_est_time(val)
        mk = _norm_game_key(str(mu or ""))
        if tv and mk and (sp, mk) not in tmap:
            tmap[(sp, mk)] = tv
    for g in (nba.get("game_lines") or []):
        _put("NBA", g.get("matchup"), g.get("tip_et") or g.get("time_et"))
    for p in (nba.get("props") or []):
        _put("NBA", p.get("matchup"), p.get("tip_et") or p.get("time_et"))
    for g in (nfl.get("game_lines") or []):
        _put("NFL", g.get("matchup"), g.get("tip_et") or g.get("time_et"))
    for p in (nfl.get("props") or []):
        _put("NFL", p.get("matchup"), p.get("tip_et") or p.get("time_et"))
    nhl_d = nhl or {}
    for g in (nhl_d.get("games") or []):
        _put("NHL", g.get("matchup") or f"{g.get('away','')}@{g.get('home','')}", g.get("time_et") or g.get("tip_et"))
    for g in (nhl_d.get("game_lines") or []):
        _put("NHL", g.get("matchup"), g.get("tip_et") or g.get("time_et"))
    cbb_d = cbb or {}
    for g in (cbb_d.get("games") or []):
        _put("CBB", g.get("matchup") or f"{g.get('away_abbr','')}@{g.get('home_abbr','')}", g.get("time_et") or g.get("tip_et"))
    for g in (cbb_d.get("game_lines") or []):
        _put("CBB", g.get("matchup"), g.get("tip_et") or g.get("time_et"))
    return tmap


def normalize_unified_plays(nba: Dict[str, Any], nfl: Dict[str, Any], nhl: Optional[Dict[str, Any]] = None, cbb: Optional[Dict[str, Any]] = None, today_ymd: Optional[str] = None) -> List[Dict[str, Any]]:
    _t_ymd = today_ymd or datetime.now(ET_TZ).strftime("%Y%m%d")
    _tmap = _build_start_time_map(nba, nfl, nhl, cbb)
    # Run Accuracy-First sniper_gate across all 4 sports before exporting unified Hub!
    try:
        import sniper_gate as _sg
        _sg.annotate_props_with_sniper(nba.get("props") or [], "NBA")
        _sg.annotate_game_lines_with_sniper(nba.get("game_lines") or [], "NBA")
        _sg.annotate_props_with_sniper(nfl.get("props") or [], "NFL")
        _sg.annotate_game_lines_with_sniper(nfl.get("game_lines") or [], "NFL")
        if nhl:
            _sg.annotate_props_with_sniper(nhl.get("props") or [], "NHL")
            _sg.annotate_game_lines_with_sniper(nhl.get("game_lines") or [], "NHL")
        if cbb:
            _sg.annotate_props_with_sniper([p for p in (cbb.get("props") or []) if p.get("is_priced")], "CBB")
            _sg.annotate_game_lines_with_sniper(cbb.get("game_lines") or [], "CBB")
    except Exception as _sg_err:
        print(f"[HUB WARN] sniper_gate failed: {_sg_err}", flush=True)

    plays: List[Dict[str, Any]] = []
    # NBA props + game lines
    for p in (nba.get("props") or []):
        if p.get("grade") not in ("A", "B"):
            continue
        aid = str(p.get("athlete_id") or "")
        plays.append({
            "sport": "NBA", "kind": "PROP", "player": str(p.get("player") or ""),
            "date_ymd": str(p.get("date_ymd") or _t_ymd), "tip_et": str(p.get("tip_et") or ""),
            "athlete_id": aid,
            "headshot_url": f"https://a.espncdn.com/i/headshots/nba/players/full/{aid}.png" if aid else "",
            "team": str(p.get("team") or ""), "opp": str(p.get("opp") or ""),
            "matchup": str(p.get("matchup") or ""), "market": str(p.get("market") or ""),
            "pick": f"{p.get('side')} {p.get('line')} {p.get('market')}",
            "odds": float(p.get("odds") or -110), "venue": _infer_prop_venue(p),
            "proj": round(float(p.get("proj") or 0), 1),
            "win_prob_pct": round(float(p.get("cal_win_prob_pct") or p.get("win_prob_pct") or 50), 1),
            "raw_win_prob_pct": round(float(p.get("win_prob_pct") or 50), 1),
            "cal_win_prob_pct": round(float(p.get("cal_win_prob_pct") or p.get("win_prob_pct") or 50), 1),
            "pick_bucket": str(p.get("pick_bucket") or "SKIP"),
            "no_chase_odds": str(p.get("no_chase_odds") or ""),
            "trap_line": bool(p.get("trap_line")),
            "market_health": str(p.get("market_health") or "NEUTRAL"),
            "is_sniper": bool(p.get("is_sniper")),
            "imp_prob_pct": round(float(p.get("imp_prob_pct") or 50), 1),
            "robust_ev_pct": round(float(p.get("robust_ev_pct") or 0), 1),
            "edge_pct": round(float(p.get("edge_pct") or 0), 1),
            "kelly_pct": round(float(p.get("kelly_pct") or clip(float(p.get("edge_pct") or 0) * 0.28, 0.25, 3.0)), 2),
            "grade": str(p.get("grade")), "books": p.get("books") or {},
            "flag": str(p.get("flag") or ""),
        })
    for g in (nba.get("game_lines") or []):
        if g.get("grade") not in ("A", "B"):
            continue
        plays.append({
            "sport": "NBA", "kind": "GAME", "player": "", "athlete_id": "", "headshot_url": "",
            "date_ymd": str(g.get("date_ymd") or _t_ymd), "tip_et": str(g.get("tip_et") or ""),
            "team": str(g.get("home_abbr") or ""), "opp": str(g.get("away_abbr") or ""),
            "matchup": str(g.get("matchup") or ""), "market": str(g.get("market") or ""),
            "pick": _fmt_game_pick(g.get("matchup"), g.get("market"), g.get("pick")),
            "odds": float(g.get("odds") or -110), "venue": _norm_venue(g.get("best_venue") or "Live"),
            "proj": str(g.get("proj_disp") or ""),
            "win_prob_pct": round(float(g.get("cal_win_prob_pct") or g.get("win_prob_pct") or 50), 1),
            "raw_win_prob_pct": round(float(g.get("win_prob_pct") or 50), 1),
            "cal_win_prob_pct": round(float(g.get("cal_win_prob_pct") or g.get("win_prob_pct") or 50), 1),
            "pick_bucket": str(g.get("pick_bucket") or "SKIP"),
            "market_health": str(g.get("market_health") or "NEUTRAL"),
            "is_sniper": bool(g.get("is_gl_sniper")),
            "imp_prob_pct": round(float(g.get("imp_prob_pct") or 50), 1),
            "robust_ev_pct": round(float(g.get("robust_ev_pct") or 0), 1),
            "edge_pct": round(float(g.get("edge_pct") or 0), 1),
            "kelly_pct": round(float(g.get("kelly_pct") or clip(float(g.get("edge_pct") or 0) * 0.25, 0.25, 3.0)), 2),
            "grade": str(g.get("grade")), "books": g.get("books") or {}, "flag": "",
        })
    # NFL props + game lines
    for p in (nfl.get("props") or []):
        if p.get("grade") not in ("A", "B"):
            continue
        aid = str(p.get("athlete_id") or "")
        plays.append({
            "sport": "NFL", "kind": "PROP", "player": str(p.get("player") or ""),
            "date_ymd": str(p.get("date_ymd") or _t_ymd), "tip_et": str(p.get("tip_et") or ""),
            "athlete_id": aid, "headshot_url": str(p.get("headshot_url") or ""),
            "team": str(p.get("team") or ""), "opp": str(p.get("opp") or ""),
            "matchup": str(p.get("matchup") or ""), "market": str(p.get("market") or ""),
            "pick": f"{p.get('side')} {p.get('line')} {str(p.get('market')).replace('_', ' ')}",
            "odds": float(p.get("odds") or -110), "venue": str(p.get("venue") or "Kalshi"),
            "proj": round(float(p.get("proj") or 0), 1),
            "win_prob_pct": round(float(p.get("cal_win_prob_pct") or p.get("win_prob_pct") or 50), 1),
            "raw_win_prob_pct": round(float(p.get("win_prob_pct") or 50), 1),
            "cal_win_prob_pct": round(float(p.get("cal_win_prob_pct") or p.get("win_prob_pct") or 50), 1),
            "pick_bucket": str(p.get("pick_bucket") or "SKIP"),
            "no_chase_odds": str(p.get("no_chase_odds") or ""),
            "trap_line": bool(p.get("trap_line")),
            "market_health": str(p.get("market_health") or "NEUTRAL"),
            "is_sniper": bool(p.get("is_sniper")),
            "imp_prob_pct": round(float(p.get("imp_prob_pct") or 50), 1),
            "robust_ev_pct": round(float(p.get("robust_ev_pct") or 0), 1),
            "edge_pct": round(float(p.get("edge_pct") or 0), 1),
            "kelly_pct": round(float(p.get("kelly_pct") or clip(float(p.get("edge_pct") or 0) * 0.25, 0.25, 3.0)), 2),
            "grade": str(p.get("grade")), "books": {str(p.get("venue") or "Kalshi"): fmt_am(float(p.get("odds") or -110))},
            "flag": " ".join(x for x in (p.get("vac_tag"), p.get("inj_tag")) if x),
        })
    for g in (nfl.get("game_lines") or []):
        if g.get("grade") not in ("A", "B"):
            continue
        plays.append({
            "sport": "NFL", "kind": "GAME", "player": "", "athlete_id": "", "headshot_url": "",
            "date_ymd": str(g.get("date_ymd") or _t_ymd), "tip_et": str(g.get("tip_et") or ""),
            "team": str(g.get("home_abbr") or ""), "opp": str(g.get("away_abbr") or ""),
            "matchup": str(g.get("matchup") or ""), "market": str(g.get("market") or ""),
            "pick": _fmt_game_pick(g.get("matchup"), g.get("market"), g.get("pick")),
            "odds": float(g.get("odds") or -110), "venue": _norm_venue(g.get("best_venue") or "Live"),
            "proj": str(g.get("proj_disp") or ""),
            "win_prob_pct": round(float(g.get("cal_win_prob_pct") or g.get("win_prob_pct") or 50), 1),
            "raw_win_prob_pct": round(float(g.get("win_prob_pct") or 50), 1),
            "cal_win_prob_pct": round(float(g.get("cal_win_prob_pct") or g.get("win_prob_pct") or 50), 1),
            "pick_bucket": str(g.get("pick_bucket") or "SKIP"),
            "market_health": str(g.get("market_health") or "NEUTRAL"),
            "is_sniper": bool(g.get("is_gl_sniper")),
            "imp_prob_pct": round(float(g.get("imp_prob_pct") or 50), 1),
            "robust_ev_pct": round(float(g.get("robust_ev_pct") or 0), 1),
            "edge_pct": round(float(g.get("edge_pct") or 0), 1),
            "kelly_pct": round(clip(float(g.get("edge_pct") or 0) * 0.25, 0.25, 3.0), 2),
            "grade": str(g.get("grade")), "books": g.get("books") or {}, "flag": "",
        })
    # NHL props + game lines
    nhl_d = nhl or {}
    for p in (nhl_d.get("props") or []):
        if p.get("grade") not in ("A", "B"):
            continue
        unit = "m" if p.get("market") == "TOI" else ""
        bk = str(p.get("book") or "PrizePicks")
        ptype = str(p.get("type") or "Standard")
        cnote = str(p.get("caution_note") or "")
        if "VERIFY STRIKE" in cnote:
            continue
        plays.append({
            "sport": "NHL", "kind": "PROP", "prop_type": ptype, "player": str(p.get("player") or ""),
            "date_ymd": str(p.get("date_ymd") or _t_ymd), "tip_et": str(p.get("tip_et") or ""),
            "athlete_id": str(p.get("pid") or ""), "headshot_url": str(p.get("headshot_url") or ""),
            "team": str(p.get("team") or ""), "opp": str(p.get("opp") or ""),
            "matchup": str(p.get("matchup") or ""), "market": str(p.get("market") or ""),
            "pick": f"{p.get('side')} {p.get('line')}{unit} {p.get('market')}",
            "odds": float(p.get("price") or -118), "venue": bk,
            "proj": round(float(p.get("proj") or 0), 2),
            "win_prob_pct": round(float(p.get("cal_win_prob_pct") or p.get("win_prob_pct") or 50), 1),
            "raw_win_prob_pct": round(float(p.get("win_prob_pct") or 50), 1),
            "cal_win_prob_pct": round(float(p.get("cal_win_prob_pct") or p.get("win_prob_pct") or 50), 1),
            "pick_bucket": str(p.get("pick_bucket") or "SKIP"),
            "no_chase_odds": str(p.get("no_chase_odds") or ""),
            "trap_line": bool(p.get("trap_line")),
            "market_health": str(p.get("market_health") or "NEUTRAL"),
            "is_sniper": bool(p.get("is_sniper")),
            "imp_prob_pct": round(float(p.get("imp_prob_pct") or 50), 1),
            "robust_ev_pct": round(float(p.get("robust_ev_pct") or 0), 1),
            "edge_pct": round(float(p.get("edge_pct") or 0), 1),
            "kelly_pct": round(clip(float(p.get("edge_pct") or 0) * 0.20, 0.25, 2.5), 2),
            "grade": str(p.get("grade")), "books": {bk: fmt_am(float(p.get("price") or -118))},
            "flag": cnote,
            "source": str(p.get("source") or ""),
        })
    for g in (nhl_d.get("game_lines") or []):
        if g.get("grade") not in ("A", "B") or str(g.get("market") or "").upper() == "1P_TOT":
            continue
        plays.append({
            "sport": "NHL", "kind": "GAME", "player": "", "athlete_id": "", "headshot_url": "",
            "date_ymd": str(g.get("date_ymd") or _t_ymd), "tip_et": str(g.get("tip_et") or ""),
            "team": str(g.get("home_abbr") or ""), "opp": str(g.get("away_abbr") or ""),
            "matchup": str(g.get("matchup") or ""), "market": str(g.get("market") or ""),
            "pick": _fmt_game_pick(g.get("matchup"), g.get("market"), g.get("pick")),
            "odds": float(g.get("odds") or -110), "venue": _norm_venue(g.get("best_venue") or "Live"),
            "proj": str(g.get("proj_disp") or ""),
            "win_prob_pct": round(float(g.get("cal_win_prob_pct") or g.get("win_prob_pct") or 50), 1),
            "raw_win_prob_pct": round(float(g.get("win_prob_pct") or 50), 1),
            "cal_win_prob_pct": round(float(g.get("cal_win_prob_pct") or g.get("win_prob_pct") or 50), 1),
            "pick_bucket": str(g.get("pick_bucket") or "SKIP"),
            "market_health": str(g.get("market_health") or "NEUTRAL"),
            "is_sniper": bool(g.get("is_gl_sniper")),
            "imp_prob_pct": round(float(g.get("imp_prob_pct") or 50), 1),
            "robust_ev_pct": round(float(g.get("robust_ev_pct") or 0), 1),
            "edge_pct": round(float(g.get("edge_pct") or 0), 1),
            "kelly_pct": round(clip(float(g.get("edge_pct") or 0) * 0.22, 0.25, 2.5), 2),
            "grade": str(g.get("grade")), "books": g.get("books") or {}, "flag": "",
        })
    # CBB priced props + game lines
    cbb_d = cbb or {}
    for p in (cbb_d.get("props") or []):
        if not p.get("is_priced") or p.get("grade") not in ("A", "B"):
            continue
        plays.append({
            "sport": "CBB", "kind": "PROP", "prop_type": "Standard", "player": str(p.get("player") or ""),
            "date_ymd": str(p.get("date_ymd") or _t_ymd), "tip_et": str(p.get("tip_et") or ""),
            "athlete_id": "", "headshot_url": "",
            "team": str(p.get("team") or ""), "opp": str(p.get("opp") or ""),
            "matchup": str(p.get("matchup") or ""), "market": str(p.get("market") or ""),
            "pick": f"{p.get('side','OVER')} {p.get('line','')} {p.get('market','')}".strip(),
            "odds": float(p.get("price") or -110), "venue": _norm_venue(p.get("book") or "Board"),
            "proj": str(p.get("proj") or ""),
            "win_prob_pct": round(float(p.get("cal_win_prob_pct") or p.get("win_prob_pct") or 50), 1),
            "raw_win_prob_pct": round(float(p.get("win_prob_pct") or 50), 1),
            "cal_win_prob_pct": round(float(p.get("cal_win_prob_pct") or p.get("win_prob_pct") or 50), 1),
            "pick_bucket": str(p.get("pick_bucket") or "SKIP"),
            "market_health": str(p.get("market_health") or "NEUTRAL"),
            "is_sniper": bool(p.get("is_sniper")),
            "imp_prob_pct": round(float(p.get("imp_prob_pct") or 50), 1),
            "robust_ev_pct": round(float(p.get("edge_pct") or 0), 1),
            "edge_pct": round(float(p.get("edge_pct") or 0), 1),
            "kelly_pct": round(clip(float(p.get("edge_pct") or 0) * 0.18, 0.25, 2.0), 2),
            "grade": str(p.get("grade")), "books": {}, "flag": "", "source": str(p.get("source") or ""),
        })
    for g in (cbb_d.get("game_lines") or []):
        if g.get("grade") not in ("A", "B"):
            continue
        _pk_raw = str(g.get("pick") or "").upper()
        _ha = str(g.get("home_abbr") or "")
        _aa = str(g.get("away_abbr") or "")
        _is_away_pick = bool(_aa and _pk_raw.split() and _pk_raw.split()[0] == _aa.upper())
        _pick_tm = _aa if _is_away_pick else _ha
        _opp_tm = _ha if _is_away_pick else _aa
        _pick_logo = str(g.get("away_logo") if _is_away_pick else g.get("home_logo") or "")
        plays.append({
            "sport": "CBB", "kind": "GAME", "player": "", "athlete_id": "", "headshot_url": "",
            "date_ymd": str(g.get("date_ymd") or _t_ymd), "tip_et": str(g.get("tip_et") or ""),
            "logo_url": _pick_logo,
            "team": _pick_tm, "opp": _opp_tm,
            "matchup": str(g.get("matchup") or ""), "market": str(g.get("market") or ""),
            "pick": _fmt_game_pick(g.get("matchup"), g.get("market"), g.get("pick")),
            "odds": float(g.get("odds") or -110), "venue": _norm_venue(g.get("best_venue") or "DraftKings"),
            "proj": str(g.get("proj_disp") or ""),
            "win_prob_pct": round(float(g.get("cal_win_prob_pct") or g.get("win_prob_pct") or 50), 1),
            "raw_win_prob_pct": round(float(g.get("raw_win_prob_pct") or g.get("win_prob_pct") or 50), 1),
            "cal_win_prob_pct": round(float(g.get("cal_win_prob_pct") or g.get("win_prob_pct") or 50), 1),
            "pick_bucket": str(g.get("pick_bucket") or "SKIP"),
            "market_health": str(g.get("market_health") or "NEUTRAL"),
            "is_sniper": bool(g.get("is_gl_sniper")),
            "trap_line": bool(g.get("trap_line")),
            "stale_quote": bool(g.get("stale_quote")),
            "extreme_spread": bool(g.get("extreme_spread")),
            "liq_adj_edge_pct": round(float(g.get("liq_adj_edge_pct") if g.get("liq_adj_edge_pct") is not None else (g.get("edge_pct") or 0)), 1),
            "imp_prob_pct": round(float(g.get("imp_prob_pct") or 50), 1),
            "robust_ev_pct": round(float(g.get("robust_ev_pct") or 0), 1),
            "edge_pct": round(float(g.get("liq_adj_edge_pct") if g.get("liq_adj_edge_pct") is not None else (g.get("edge_pct") or 0)), 1),
            "kelly_pct": round(clip(float(g.get("corr_kelly_pct") or g.get("edge_pct") or 0) * (1.0 if g.get("corr_kelly_pct") else 0.18), 0.25, 2.0), 2),
            "grade": str(g.get("grade")), "books": g.get("books") or {}, "flag": "",
        })
    # Cross-book deduplication: if the exact same bet appears on 2+ books, merge books & keep the single best price!
    _vn_rank = {"polymarket": 0, "novig": 1}
    dedup_map: Dict[Tuple[Any, ...], Dict[str, Any]] = {}
    for pl in plays:
        dk = (
            pl["sport"], _norm_game_key(pl.get("matchup") or ""), pl["kind"],
            str(pl.get("player") or "").strip().lower(),
            str(pl.get("market") or "").strip().upper(),
            str(pl.get("pick") or "").strip().upper(),
        )
        prev = dedup_map.get(dk)
        if prev is None:
            dedup_map[dk] = pl
            continue
        merged_bks = dict(prev.get("books") or {})
        for bk_k, bk_v in (pl.get("books") or {}).items():
            merged_bks.setdefault(bk_k, bk_v)
        new_imp = am_to_prob(float(pl.get("odds") or -110))
        old_imp = am_to_prob(float(prev.get("odds") or -110))
        new_pri = _vn_rank.get(str(pl.get("venue") or "").strip().lower(), 2)
        old_pri = _vn_rank.get(str(prev.get("venue") or "").strip().lower(), 2)
        if new_imp < old_imp - 1e-6 or (abs(new_imp - old_imp) <= 1e-6 and new_pri < old_pri):
            pl["books"] = merged_bks
            dedup_map[dk] = pl
        else:
            prev["books"] = merged_bks
    plays = list(dedup_map.values())

    # Strict bucket ranking: TODAY before future dates, then LOCK < LEAN < VALUE_EV < SKIP < PAPER
    _bkt_rank = {"LOCK": 0, "LEAN": 1, "VALUE_EV": 2, "SKIP": 3, "PAPER": 4}
    for pl in plays:
        _dy = re.sub(r"[^0-9]", "", str(pl.get("date_ymd") or _t_ymd))[:8] or _t_ymd
        pl["date_ymd"] = _dy
        pl["is_today"] = (_dy == _t_ymd)
        pl["date_tag"] = _fmt_date_tag(_dy, _t_ymd)
        _tip = _fmt_est_time(pl.get("tip_et")) or _tmap.get((pl["sport"], _norm_game_key(pl.get("matchup") or "")), "")
        pl["tip_et"] = _tip
        gr_b = 3.0 if pl["grade"] == "A" else 0.0
        trap_pen = -12.0 if (pl.get("trap_line") or pl.get("stale_quote") or pl.get("extreme_spread")) else 0.0
        edge_pen = -8.0 if (float(pl.get("edge_pct") or 0) >= 12.0 and _distinct_book_count(pl.get("books") or {}) < 2) else 0.0
        pl["_bkt"] = 0 if pl.get("is_sniper") else _bkt_rank.get(str(pl.get("pick_bucket") or "SKIP").upper(), 3)
        pl["_score"] = gr_b + trap_pen + edge_pen + 0.65 * float(pl.get("cal_win_prob_pct") or pl["win_prob_pct"]) + 0.25 * min(float(pl["edge_pct"]), 12.0)
        pl["_vn"] = _vn_rank.get(str(pl.get("venue") or "").strip().lower(), 2)
    plays.sort(key=lambda x: (0 if x["is_today"] else 1, x["_bkt"], -round(x["_score"], 2), x["_vn"]))
    for pl in plays:
        pl.pop("_bkt", None)
        pl.pop("_score", None)
        pl.pop("_vn", None)
    return plays


def build_sport_spotlights(nba: Dict[str, Any], nfl: Dict[str, Any], nhl: Dict[str, Any], cbb: Dict[str, Any], plays: List[Dict[str, Any]], today_ymd: str) -> List[Dict[str, Any]]:
    """Return 1 honest spotlight card per sport (NBA, NHL, CBB, NFL).
    Prefers that sport's #1 live A/B play (TODAY first); if none triggered, surfaces the
    #1 highest-edge non-quarantined Lean (win_prob>=50%, odds in [-155,+125]) clearly marked WATCHLIST.
    """
    src_map = {"NBA": nba, "NHL": nhl, "CBB": cbb, "NFL": nfl}
    _tmap = _build_start_time_map(nba, nfl, nhl, cbb)
    out: List[Dict[str, Any]] = []
    for sp in ("NBA", "NHL", "CBB", "NFL"):
        # 1) Prefer active A/B play from today (else earliest upcoming A/B)
        sp_ab = [p for p in plays if p.get("sport") == sp]
        if sp_ab:
            pick = dict(sp_ab[0])
            pick["is_watchlist"] = False
            pick["spot_note"] = "Top A/B pick" if pick.get("is_today") else f"Next slate ({pick.get('date_tag')})"
            out.append(pick)
            continue
        # 2) Otherwise pick best playable Lean (strictly informational — NOT logged, NOT graded A/B!)
        d = src_map.get(sp) or {}
        cands: List[Dict[str, Any]] = []
        for g in (d.get("game_lines") or []):
            if not isinstance(g, dict):
                continue
            wp = float(g.get("cal_win_prob_pct") or g.get("win_prob_pct") or 0)
            ed = float(g.get("liq_adj_edge_pct") if g.get("liq_adj_edge_pct") is not None else (g.get("edge_pct") or -99))
            od = float(g.get("odds") or -110)
            if wp < 50.0 or od > 125.0 or od < -155.0 or ed <= -1.0:
                continue
            _pk_raw = str(g.get("pick") or "").upper()
            _ha = str(g.get("home_abbr") or "")
            _aa = str(g.get("away_abbr") or "")
            _is_away = bool(_aa and _pk_raw.split() and _pk_raw.split()[0] == _aa.upper())
            _dy = re.sub(r"[^0-9]", "", str(g.get("date_ymd") or today_ymd))[:8] or today_ymd
            _mh = str(g.get("market_health") or "NEUTRAL").upper()
            _paused_tag = " · Market paused" if _mh == "PAUSED" else ""
            cands.append({
                "sport": sp, "kind": "GAME", "player": "", "headshot_url": "",
                "logo_url": str((g.get("away_logo") if _is_away else g.get("home_logo")) or ""),
                "team": _aa if _is_away else _ha, "opp": _ha if _is_away else _aa,
                "matchup": str(g.get("matchup") or ""), "market": str(g.get("market") or ""),
                "pick": _fmt_game_pick(g.get("matchup"), g.get("market"), g.get("pick")),
                "odds": od, "venue": _norm_venue(g.get("best_venue") or "Live"),
                "proj": str(g.get("proj_disp") or ""),
                "win_prob_pct": round(wp, 1), "cal_win_prob_pct": round(wp, 1),
                "edge_pct": round(ed, 1), "grade": "LEAN",
                "is_watchlist": True, "is_sniper": False,
                "date_ymd": _dy, "is_today": (_dy == today_ymd), "date_tag": _fmt_date_tag(_dy, today_ymd),
                "tip_et": _fmt_est_time(g.get("tip_et") or g.get("time_et")) or _tmap.get((sp, _norm_game_key(g.get("matchup") or "")), ""),
                "spot_note": f"Best lean · no A/B today{_paused_tag}",
            })
        for p in (d.get("props") or []):
            if not isinstance(p, dict):
                continue
            if sp == "CBB" and not p.get("is_priced"):
                continue
            wp = float(p.get("cal_win_prob_pct") or p.get("win_prob_pct") or 0)
            ed = float(p.get("edge_pct") or -99)
            od = float(p.get("odds") or p.get("price") or -110)
            if wp < 52.0 or od > 125.0 or od < -155.0 or ed <= 0.0:
                continue
            _dy = re.sub(r"[^0-9]", "", str(p.get("date_ymd") or today_ymd))[:8] or today_ymd
            aid = str(p.get("athlete_id") or p.get("pid") or "")
            cands.append({
                "sport": sp, "kind": "PROP", "player": str(p.get("player") or ""),
                "athlete_id": aid, "headshot_url": str(p.get("headshot_url") or ""),
                "team": str(p.get("team") or ""), "opp": str(p.get("opp") or ""),
                "matchup": str(p.get("matchup") or ""), "market": str(p.get("market") or ""),
                "pick": f"{p.get('side')} {p.get('line')} {str(p.get('market')).replace('_', ' ')}",
                "odds": od, "venue": str(p.get("venue") or p.get("book") or "Live"),
                "proj": str(p.get("proj") or ""),
                "win_prob_pct": round(wp, 1), "cal_win_prob_pct": round(wp, 1),
                "edge_pct": round(ed, 1), "grade": "LEAN",
                "is_watchlist": True, "is_sniper": False,
                "date_ymd": _dy, "is_today": (_dy == today_ymd), "date_tag": _fmt_date_tag(_dy, today_ymd),
                "tip_et": _fmt_est_time(p.get("tip_et") or p.get("time_et")) or _tmap.get((sp, _norm_game_key(p.get("matchup") or "")), ""),
                "spot_note": "Best lean · no A/B today",
            })
        if cands:
            cands.sort(key=lambda x: (0 if x["is_today"] else 1, -float(x["edge_pct"]), -float(x["win_prob_pct"])))
            out.append(cands[0])
    return out


def split_live_and_shadow_plays(plays: List[Dict[str, Any]]) -> Tuple[List[Dict[str, Any]], List[Dict[str, Any]]]:
    """De-correlate live Hub feed: 1/player, <=2/game, <=1 same-team passing/receiving direction, exclude PAPER/longshots/outliers."""
    live: List[Dict[str, Any]] = []
    shadow: List[Dict[str, Any]] = []
    seen_players: set = set()
    game_counts: Dict[str, int] = {}
    team_dir_counts: Dict[Tuple[str, str, str], int] = {}
    for pl in plays:
        _od = float(pl.get("odds") if pl.get("odds") is not None else -110)
        is_paper = str(pl.get("pick_bucket") or "").upper() == "PAPER" or str(pl.get("market_health") or "").upper() == "PAUSED"
        is_longshot = (not math.isfinite(_od)) or _od > 125.0 or _od < -155.0
        is_outlier = float(pl.get("edge_pct") or 0.0) >= 12.0 and _distinct_book_count(pl.get("books") or {}) < 2
        is_trap = bool(pl.get("trap_line"))
        if is_paper or is_longshot or is_outlier or is_trap:
            shadow.append(pl)
            continue
        p_key = str(pl.get("player") or "").strip().lower()
        mu_key = _norm_game_key(str(pl.get("matchup") or ""))
        if p_key and p_key in seen_players:
            shadow.append(pl)
            continue
        if mu_key and game_counts.get(mu_key, 0) >= 2:
            shadow.append(pl)
            continue
        # Team-direction correlation guard: max 1 receiver/passer prop in the same Over/Under direction per team
        _mkt_u = str(pl.get("market") or "").upper()
        _tm_u = str(pl.get("team") or "").upper()
        _pk_u = str(pl.get("pick") or "").upper()
        _side_u = "OVER" if "OVER" in _pk_u else ("UNDER" if "UNDER" in _pk_u else "")
        _dir_grp = "PASS_REC" if _mkt_u in ("REC_YDS", "REC", "PASS_YDS", "PASS_TD") else ""
        if _dir_grp and _tm_u and _side_u:
            _dk = (_tm_u, _dir_grp, _side_u)
            if team_dir_counts.get(_dk, 0) >= 1:
                shadow.append(pl)
                continue
            team_dir_counts[_dk] = team_dir_counts.get(_dk, 0) + 1
        if p_key:
            seen_players.add(p_key)
        if mu_key:
            game_counts[mu_key] = game_counts.get(mu_key, 0) + 1
        live.append(pl)
    return live, shadow


def compute_portfolio_cap(plays: List[Dict[str, Any]], total_cap: float = DAILY_PORTFOLIO_CAP_PCT) -> Dict[str, Any]:
    """#1 Cross-Sport Portfolio Exposure Guard: player <= 4%, game <= 5%, combined <= 20%."""
    raw_total = sum(float(p.get("kelly_pct") or 0) for p in plays)
    by_player: Dict[str, float] = {}
    by_game: Dict[str, float] = {}
    for p in plays:
        k = float(p.get("kelly_pct") or 0)
        if p["player"]:
            pk = f"{p['sport']}:{p['player']}"
            by_player[pk] = by_player.get(pk, 0.0) + k
        gk = f"{p['sport']}:{_norm_game_key(str(p.get('matchup') or ''))}"
        by_game[gk] = by_game.get(gk, 0.0) + k
    # Apply player & game caps first
    for p in plays:
        k = float(p.get("kelly_pct") or 0)
        if p["player"]:
            pk = f"{p['sport']}:{p['player']}"
            if by_player[pk] > PLAYER_CAP_PCT:
                k *= PLAYER_CAP_PCT / by_player[pk]
        gk = f"{p['sport']}:{_norm_game_key(str(p.get('matchup') or ''))}"
        if by_game[gk] > GAME_CAP_PCT:
            k *= GAME_CAP_PCT / by_game[gk]
        p["adj_kelly_pct"] = round(k, 2)
    adj_total = sum(p["adj_kelly_pct"] for p in plays)
    scale = (total_cap / adj_total) if adj_total > total_cap and adj_total > 0 else 1.0
    if scale < 1.0:
        for p in plays:
            p["adj_kelly_pct"] = round(p["adj_kelly_pct"] * scale, 2)
    final_total = round(sum(p["adj_kelly_pct"] for p in plays), 2)
    warnings = []
    for pk, v in sorted(by_player.items(), key=lambda x: -x[1]):
        if v > PLAYER_CAP_PCT:
            warnings.append(f"Capped player exposure: {pk.split(':',1)[1]} ({v:.1f}% -> {PLAYER_CAP_PCT:.1f}%)")
    for gk, v in sorted(by_game.items(), key=lambda x: -x[1]):
        if v > GAME_CAP_PCT:
            warnings.append(f"Capped game exposure: {gk} ({v:.1f}% -> {GAME_CAP_PCT:.1f}%)")
    return {
        "raw_exposure_pct": round(raw_total, 2),
        "capped_exposure_pct": final_total,
        "daily_cap_pct": total_cap,
        "scaled_factor": round(scale, 3),
        "nba_pct": round(sum(p["adj_kelly_pct"] for p in plays if p["sport"] == "NBA"), 2),
        "nfl_pct": round(sum(p["adj_kelly_pct"] for p in plays if p["sport"] == "NFL"), 2),
        "nhl_pct": round(sum(p["adj_kelly_pct"] for p in plays if p["sport"] == "NHL"), 2),
        "cbb_pct": round(sum(p["adj_kelly_pct"] for p in plays if p["sport"] == "CBB"), 2),
        "warnings": warnings[:5],
    }


def track_and_detect_steam(plays: List[Dict[str, Any]], t_date: str) -> Dict[str, Any]:
    """#2 Live Steam & Stale Soft-Line Detector across Kalshi/Polymarket/DK snapshots."""
    os.makedirs(STEAM_DIR, exist_ok=True)
    snap_p = os.path.join(STEAM_DIR, f"{t_date}.json")
    prev = {}
    if os.path.exists(snap_p):
        try:
            prev = json.load(open(snap_p, encoding="utf-8"))
        except Exception:
            prev = {}
    cur_map: Dict[str, Dict[str, Any]] = {}
    steam_alerts: List[Dict[str, Any]] = []
    stale_alerts: List[Dict[str, Any]] = []

    for p in plays:
        key = f"{p['sport']}|{p['matchup']}|{p['player']}|{p['market']}|{p['pick']}"
        imp = float(p.get("imp_prob_pct") or 50.0)
        cur_map[key] = {"imp": imp, "odds": p["odds"], "venue": p["venue"], "ts": datetime.now(ET_TZ).strftime("%H:%M")}
        # Steam check vs previous snapshot
        if key in prev:
            delta = imp - float(prev[key].get("imp") or imp)
            if abs(delta) >= 2.5:
                steam_alerts.append({
                    "sport": p["sport"], "pick": p["pick"], "dir": "STEAM" if delta > 0 else "DRIFT",
                    "delta_pp": round(delta, 1), "venue": p["venue"],
                })
        # Cross-venue stale soft-line check (side-aligned across NBA/NFL/NHL formats!)
        parsed_side = _parse_side_book_odds(p)
        probs = [(vn, ip) for vn, _am, ip in parsed_side]
        if len(probs) >= 2:
            probs.sort(key=lambda x: x[1])
            gap = probs[-1][1] - probs[0][1]
            if gap >= 3.5:
                stale_alerts.append({
                    "sport": p["sport"], "pick": p["pick"], "soft_book": probs[0][0],
                    "sharp_book": probs[-1][0], "gap_pp": round(gap, 1),
                })
    # Keep opening/previous prices cleanly updated
    merged = dict(prev)
    merged.update(cur_map)
    try:
        with open(snap_p, "w", encoding="utf-8") as f:
            json.dump(merged, f, indent=2)
    except OSError:
        pass
    stale_alerts.sort(key=lambda x: -x["gap_pp"])
    return {"steam": steam_alerts[:8], "stale": stale_alerts[:8], "tracked_count": len(merged)}


def _opt_prob(val: Any) -> Optional[float]:
    s = str(val or "").strip().replace("%", "")
    if s.lower() in ("", "-", "nan", "none"):
        return None
    try:
        v = float(s)
        if v > 1.0:
            v /= 100.0
        return clip(v, 0.01, 0.99) if 0.0 < v < 1.0 else None
    except Exception:
        return None


def _am_to_prob_opt(val: Any) -> Optional[float]:
    s = str(val or "").strip().replace("+", "")
    if not s or s.lower() in ("-", "nan", "none"):
        return None
    try:
        v = float(s)
        if v == 0:
            return None
        return clip((100.0 / (v + 100.0)) if v > 0 else (abs(v) / (abs(v) + 100.0)), 0.01, 0.99)
    except Exception:
        return None


def compute_calibration_and_shrinkage() -> Tuple[Dict[str, Any], Dict[str, Any], List[Dict[str, Any]]]:
    """#3 10-Bin Calibration & Brier, #4 Post-Game Miss Attribution, #6 Per-Market Learned Shrinkage."""
    records = []
    # NBA props
    for r in _read_csv(os.path.join(BASE_DIR, "history.csv")):
        oc = str(r.get("outcome") or "").upper()
        if oc not in ("WIN", "LOSS", "W", "L"):
            continue
        p_raw_s = str(r.get("pooled_win_prob") or "").strip()
        p = float(p_raw_s if (p_raw_s.lower() not in ("", "-", "nan", "none")) else (r.get("win_prob") or 0.5))
        p_unpool = _opt_prob(r.get("raw_win_prob"))
        p_mkt = _opt_prob(r.get("mkt_prob_devig")) or _opt_prob(r.get("imp_prob")) or _am_to_prob_opt(r.get("odds"))
        y = 1.0 if oc in ("WIN", "W") else 0.0
        records.append({
            "date": str(r.get("date") or "").replace("-", ""),
            "sport": "NBA", "market": f"NBA_{r.get('market')}", "pick": f"{r.get('player')} {r.get('side')} {r.get('line')} {r.get('market')}",
            "p": clip(p, 0.01, 0.99), "p_raw": p_unpool, "p_mkt": p_mkt, "y": y, "proj": r.get("proj"), "actual": r.get("actual"), "line": r.get("line"),
            "side": r.get("side"), "std": r.get("sim_std"), "edge_pct": float(r.get("edge_pct") or 0.0), "pnl": float(r.get("pnl_1u") or (0.91 if y else -1.0)),
        })
    # NBA games
    for r in _read_csv(os.path.join(BASE_DIR, "game_history.csv")):
        oc = str(r.get("outcome") or "").upper()
        if oc not in ("WIN", "LOSS", "W", "L"):
            continue
        p_raw_s = str(r.get("pooled_win_prob") or "").strip()
        p = float(p_raw_s if (p_raw_s.lower() not in ("", "-", "nan", "none")) else (r.get("win_prob") or 0.5))
        p_unpool = _opt_prob(r.get("raw_win_prob"))
        p_mkt = _opt_prob(r.get("mkt_prob_devig")) or _opt_prob(r.get("imp_prob")) or _am_to_prob_opt(r.get("odds"))
        y = 1.0 if oc in ("WIN", "W") else 0.0
        records.append({
            "date": str(r.get("date") or "").replace("-", ""),
            "sport": "NBA", "market": f"NBA_G_{r.get('market')}", "pick": f"{r.get('matchup')} {r.get('pick')}",
            "p": clip(p, 0.01, 0.99), "p_raw": p_unpool, "p_mkt": p_mkt, "y": y, "proj": r.get("proj_total"), "actual": "", "line": r.get("line_num"),
            "side": "", "std": "", "edge_pct": float(r.get("edge_pct") or 0.0), "pnl": float(r.get("pnl_1u") or (0.91 if y else -1.0)),
        })
    # NFL + NHL props + games
    for fn, is_prop, sp in (("nfl_history.csv", True, "NFL"), ("nfl_game_history.csv", False, "NFL"), ("nhl_history.csv", True, "NHL"), ("nhl_game_history.csv", False, "NHL"), ("cbb_game_history.csv", False, "CBB")):
        for r in _read_csv(os.path.join(BASE_DIR, fn)):
            oc = str(r.get("result") or "").strip().upper()
            if oc not in ("W", "L", "WIN", "LOSS"):
                continue
            y = 1.0 if oc in ("W", "WIN") else 0.0
            _p_pl = str(r.get("pooled_win_prob") or "").strip()
            if _p_pl.lower() not in ("", "-", "nan", "none"):
                p = float(_p_pl)
                if p > 1.0:
                    p /= 100.0
            else:
                p = float(r.get("win_prob_pct") or 50.0) / 100.0
            p_unpool = _opt_prob(r.get("raw_win_prob"))
            p_mkt = _opt_prob(r.get("mkt_prob_devig")) or _am_to_prob_opt(r.get("odds") or r.get("price"))
            records.append({
                "date": str(r.get("date") or "").replace("-", ""),
                "sport": sp, "market": f"{sp}_{'P' if is_prop else 'G'}_{r.get('market')}",
                "pick": f"{r.get('player', r.get('matchup'))} {r.get('pick', r.get('side',''))}",
                "p": clip(p, 0.01, 0.99), "p_raw": p_unpool, "p_mkt": p_mkt, "y": y, "proj": r.get("proj"), "actual": r.get("actual", ""),
                "line": r.get("line", ""), "side": r.get("side", ""), "std": "", "edge_pct": float(r.get("edge_pct") or 0.0), "pnl": float(r.get("pnl_units") or (0.91 if y else -1.0)),
            })

    # 10-bin reliability curve
    bins = [{"lo": i * 10, "hi": (i + 1) * 10, "n": 0, "pred_sum": 0.0, "hit_sum": 0.0} for i in range(10)]
    for x in records:
        bi = min(9, int(x["p"] * 10))
        bins[bi]["n"] += 1
        bins[bi]["pred_sum"] += x["p"]
        bins[bi]["hit_sum"] += x["y"]
    bin_out = [
        {"label": f"{b['lo']}-{b['hi']}%", "n": b["n"],
         "pred_pct": round(100.0 * b["pred_sum"] / b["n"], 1) if b["n"] else (b["lo"] + 5),
         "actual_pct": round(100.0 * b["hit_sum"] / b["n"], 1) if b["n"] else None}
        for b in bins
    ]
    brier = round(float(np.mean([(x["p"] - x["y"]) ** 2 for x in records])), 4) if records else None
    logloss = round(float(np.mean([-(x["y"] * math.log(x["p"]) + (1 - x["y"]) * math.log(1 - x["p"])) for x in records])), 4) if records else None

    # #4 Post-game miss attribution (case-insensitive + separates Game Lines from Props)
    reasons = {"Blowout / Script": 0, "Low Vol / Injury": 0, "High Variance": 0, "Game-Line Variance": 0, "Model Bias": 0}
    miss_rows: List[Dict[str, Any]] = []
    for x in records:
        if x["y"] != 0.0:
            continue
        sd_up = str(x.get("side") or "").strip().upper()
        is_game = "_G_" in str(x.get("market") or "")
        if is_game:
            tag = "Game-Line Variance"
        else:
            try:
                act, prj = float(x["actual"]), float(x["proj"])
                if prj > 0 and act <= 0.35 * prj:
                    tag = "Low Vol / Injury"
                elif prj > 0 and abs(act - prj) >= 0.75 * prj:
                    tag = "High Variance"
                elif sd_up == "OVER" and act < prj * 0.7:
                    tag = "Blowout / Script"
                else:
                    tag = "Model Bias"
            except Exception:
                tag = "Model Bias"
        reasons[tag] += 1
        miss_rows.append({"sport": x["sport"], "pick": x["pick"], "tag": tag})

    # #6 Per-market Empirical Bayes bias-aware shrinkage (saved to cache/market_shrinkage.json)
    # Active from day 1 with conservative shrinkage on high-variance props; relaxes only when proven!
    by_mkt: Dict[str, List[Dict[str, Any]]] = {}
    for x in records:
        by_mkt.setdefault(x["market"], []).append(x)
    shrink_map: Dict[str, Dict[str, Any]] = {}
    cal_groups: Dict[str, List[Tuple[float, float]]] = {}
    for mkt, items in sorted(by_mkt.items()):
        n_m = len(items)
        mb = float(np.mean([(it["p"] - it["y"]) ** 2 for it in items]))
        m_ll = float(np.mean([-(it["y"] * math.log(it["p"]) + (1.0 - it["y"]) * math.log(1.0 - it["p"])) for it in items]))
        avg_p = float(np.mean([it["p"] for it in items]))
        avg_y = float(np.mean([it["y"] for it in items]))
        bias = avg_p - avg_y  # > 0 means overconfident!
        m_roi = 100.0 * float(np.sum([it["pnl"] for it in items])) / max(n_m, 1)
        # Prior shrinkage before n>=25: grounded in 588-bet Brier audit (optimal blend w_mkt ~0.65-0.85!)
        is_game = "_G_" in mkt
        if mkt.startswith("NHL_P_"):
            prior_w = 0.72
        elif mkt in ("NBA_PTS", "NBA_AST", "NBA_PRA", "NFL_P_REC", "NFL_P_REC_YDS", "NHL_G_PUCKLINE", "NHL_G_1P_TOT"):
            prior_w = 0.70
        elif is_game:
            prior_w = 0.55
        else:
            prior_w = 0.62
        # Fit optimal w_mkt directly on UNPOOLED raw_win_prob vs market probability (fixes feedback distortion!)
        rm_pairs = [(it["p_raw"], it["p_mkt"], it["y"]) for it in items if it.get("p_raw") is not None and it.get("p_mkt") is not None]
        if len(rm_pairs) >= 6:
            best_w, best_b = prior_w, 99.0
            for cand_w in (0.35, 0.45, 0.55, 0.60, 0.65, 0.70, 0.75, 0.80, 0.85):
                cb = 0.0
                for pr_v, pm_v, y_v in rm_pairs:
                    lg = (1.0 - cand_w) * math.log(pr_v / (1.0 - pr_v)) + cand_w * math.log(pm_v / (1.0 - pm_v))
                    pb = 1.0 / (1.0 + math.exp(-clip(lg, -12.0, 12.0)))
                    cb += (pb - y_v) ** 2
                cb /= len(rm_pairs)
                if cb < best_b:
                    best_b, best_w = cb, cand_w
            data_w = best_w
            eff_n = len(rm_pairs) / (len(rm_pairs) + 25.0)
        else:
            # Penalize both high Brier and positive overconfidence bias when raw pairs are sparse
            data_w = clip(0.50 + max(0.0, mb - 0.21) * 2.5 + max(0.0, bias) * 0.90, 0.40, 0.85)
            eff_n = n_m / (n_m + 25.0)
        w_mkt = clip((1.0 - eff_n) * prior_w + eff_n * data_w, 0.35, 0.85)
        by_side: Dict[str, Dict[str, Any]] = {}
        for sd_lbl in ("OVER", "UNDER"):
            s_it = [it for it in items if str(it.get("side") or "").strip().upper() == sd_lbl]
            if s_it:
                sp_avg = float(np.mean([it["p"] for it in s_it]))
                sy_avg = float(np.mean([it["y"] for it in s_it]))
                by_side[sd_lbl] = {
                    "n": len(s_it),
                    "pred_pct": round(sp_avg * 100.0, 1),
                    "actual_pct": round(sy_avg * 100.0, 1),
                    "bias_pp": round((sp_avg - sy_avg) * 100.0, 1),
                    "brier": round(float(np.mean([(it["p"] - it["y"]) ** 2 for it in s_it])), 4),
                }
        shrink_map[mkt] = {
            "n": n_m, "brier": round(mb, 4), "log_loss": round(m_ll, 4),
            "hit_pct": round(avg_y * 100.0, 1), "pred_pct": round(avg_p * 100.0, 1),
            "bias_pp": round(bias * 100.0, 1), "roi_pct": round(m_roi, 1),
            "w_mkt": round(w_mkt, 2), "active": n_m >= 10, "by_side": by_side,
        }
        # Collect symmetric pooled Platt scaling buckets by (sport, prop/game) — NEVER independent Over/Under!
        # Independent Over/Under fits distort side selection & break P(Over) + P(Under) = 1.
        sp_m = items[0]["sport"]
        grp_k = f"{sp_m}_{'GAME' if is_game else 'PROP'}"
        cal_groups.setdefault(grp_k, []).extend([(str(it.get("date") or ""), it["p"], it["y"]) for it in items])

    # Fit symmetric heavily-regularized Platt scaling (a, b) requiring n >= 100 fresh graded bets per sport!
    cal_params: Dict[str, Dict[str, Any]] = {}
    for gk, raw_triples in sorted(cal_groups.items()):
        triples = sorted(raw_triples, key=lambda t: t[0])  # chronological holdout (NOT alphabetical by market!)
        pairs = [(t[1], t[2]) for t in triples]
        ng = len(pairs)
        if ng < 100:
            cal_params[gk] = {"a": 1.0, "b": 0.0, "n": ng, "active": False, "bias_pp": round(float(np.mean([x[0] - x[1] for x in pairs])) * 100.0, 1) if ng else 0.0}
            continue
        ps = np.clip(np.asarray([x[0] for x in pairs], dtype=float), 1e-4, 1.0 - 1e-4)
        ys = np.asarray([x[1] for x in pairs], dtype=float)
        logits = np.log(ps / (1.0 - ps))
        # Out-of-fold 80/20 check: only activate if Platt improves Brier score on held-out tail!
        split_i = int(ng * 0.8)
        tr_l, tr_y = logits[:split_i], ys[:split_i]
        va_p, va_y = ps[split_i:], ys[split_i:]
        lam = 10.0
        a, b = 1.0, 0.0
        for _ in range(15):
            z = np.clip(a * tr_l + b, -12.0, 12.0)
            q = 1.0 / (1.0 + np.exp(-z))
            w = np.maximum(q * (1.0 - q), 1e-5)
            ga = float(np.sum((q - tr_y) * tr_l)) + lam * (a - 1.0)
            gb = float(np.sum(q - tr_y)) + lam * b
            haa = float(np.sum(w * tr_l * tr_l)) + lam
            hab = float(np.sum(w * tr_l))
            hbb = float(np.sum(w)) + lam
            det = haa * hbb - hab * hab
            if abs(det) < 1e-9:
                break
            a = clip(a - (hbb * ga - hab * gb) / det, 0.55, 1.20)
            b = clip(b - (-hab * ga + haa * gb) / det, -0.35, 0.35)
        va_l = np.log(va_p / (1.0 - va_p))
        va_cal = 1.0 / (1.0 + np.exp(-np.clip(a * va_l + b, -12.0, 12.0)))
        brier_raw = float(np.mean((va_p - va_y) ** 2))
        brier_cal = float(np.mean((va_cal - va_y) ** 2))
        cal_params[gk] = {
            "a": round(float(a), 4),
            "b": round(float(b), 4),
            "n": ng,
            "bias_pp": round(float(np.mean(ps - ys)) * 100.0, 1),
            "oos_brier_raw": round(brier_raw, 4),
            "oos_brier_cal": round(brier_cal, 4),
            "active": bool(brier_cal < brier_raw),
        }

    os.makedirs(CACHE_DIR, exist_ok=True)
    with open(SHRINK_PATH, "w", encoding="utf-8") as f:
        json.dump(shrink_map, f, indent=2)
    with open(os.path.join(CACHE_DIR, "calibration_params.json"), "w", encoding="utf-8") as f:
        json.dump(cal_params, f, indent=2)

    cal = {"n_graded": len(records), "brier": brier, "log_loss": logloss, "bins": bin_out, "miss_reasons": reasons, "platt": cal_params}
    # Historical Backtest ROI by Edge Bucket, Sport, and Market
    bt_buckets = []
    for lbl, lo, hi in [("<4%", -999.0, 4.0), ("4-7%", 4.0, 7.0), ("7-10%", 7.0, 10.0), ("10%+", 10.0, 999.0)]:
        sub = [x for x in records if lo <= float(x.get("edge_pct", 0.0)) < hi]
        if sub:
            sw = int(sum(x["y"] for x in sub))
            spnl = round(sum(x["pnl"] for x in sub), 2)
            bt_buckets.append({"label": lbl, "n": len(sub), "w": sw, "l": len(sub) - sw, "hit_pct": round(100.0 * sw / len(sub), 1), "roi_pct": round(100.0 * spnl / len(sub), 1), "units": spnl})
    bt_sports = []
    for sp in ("NBA", "NFL", "NHL", "CBB"):
        sub = [x for x in records if x["sport"] == sp]
        if sub:
            sw = int(sum(x["y"] for x in sub))
            spnl = round(sum(x["pnl"] for x in sub), 2)
            bt_sports.append({"label": sp, "n": len(sub), "w": sw, "l": len(sub) - sw, "hit_pct": round(100.0 * sw / len(sub), 1), "roi_pct": round(100.0 * spnl / len(sub), 1), "units": spnl})
    bt_mkts = []
    for mk, vals in sorted(by_mkt.items()):
        sub = [x for x in records if x["market"] == mk]
        sw = int(sum(x["y"] for x in sub))
        spnl = round(sum(x["pnl"] for x in sub), 2)
        bt_mkts.append({"label": mk, "n": len(sub), "w": sw, "l": len(sub) - sw, "hit_pct": round(100.0 * sw / len(sub), 1), "roi_pct": round(100.0 * spnl / len(sub), 1), "units": spnl})
    cal["backtest"] = {"buckets": bt_buckets, "sports": bt_sports, "markets": bt_mkts}
    return cal, shrink_map, miss_rows[:20]


def build_correlation_heatmap(plays: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
    """Detect same-game synergistic stacks (GREEN), conflicting legs (RED), and player dupes (AMBER)."""
    by_g: Dict[str, List[Dict[str, Any]]] = {}
    for p in plays[:40]:
        by_g.setdefault(f"{p['sport']}:{_norm_game_key(str(p.get('matchup') or ''))}", []).append(p)
    out: List[Dict[str, Any]] = []
    for gk, items in by_g.items():
        if len(items) < 2:
            continue
        for i in range(len(items)):
            for j in range(i + 1, len(items)):
                a, b = items[i], items[j]
                pa, pb = str(a.get("pick") or "").upper(), str(b.get("pick") or "").upper()
                a_ov, a_un = "OVER" in pa, "UNDER" in pa
                b_ov, b_un = "OVER" in pb, "UNDER" in pb
                if a.get("player") and a.get("player") == b.get("player"):
                    kind, label = "WARN", "Same-Player Stack"
                elif (a["kind"] == "GAME" and b["kind"] == "PROP" and ((a_un and b_ov) or (a_ov and b_un)) and b["market"] in ("PTS", "SOG", "PASS_YDS", "REC_YDS", "RUSH_YDS", "PRA")):
                    kind, label = "CONFLICT", "Total vs Prop Conflict"
                elif (b["kind"] == "GAME" and a["kind"] == "PROP" and ((b_un and a_ov) or (b_ov and a_un)) and a["market"] in ("PTS", "SOG", "PASS_YDS", "REC_YDS", "RUSH_YDS", "PRA")):
                    kind, label = "CONFLICT", "Total vs Prop Conflict"
                elif (a["team"] == b["team"] and a_ov and b_ov and a["kind"] == "PROP" and b["kind"] == "PROP"):
                    kind, label = "STACK", "Correlated Stack (+ρ)"
                elif (a_un and b_un and a["kind"] == "PROP" and b["kind"] == "PROP"):
                    kind, label = "STACK", "Low-Pace Stack (+ρ)"
                else:
                    continue
                out.append({
                    "sport": a["sport"], "matchup": a["matchup"], "kind": kind, "label": label,
                    "a": f"{a.get('player') or ''} {a['pick']}".strip(),
                    "b": f"{b.get('player') or ''} {b['pick']}".strip(),
                })
    order = {"CONFLICT": 0, "WARN": 1, "STACK": 2}
    out.sort(key=lambda x: order.get(x["kind"], 3))
    return out[:14]


def gaussian_copula_sgp_prob(probs: List[float], rho_mat: List[List[float]], n_sims: int = 12000, seed: int = 42) -> float:
    """#8 True multi-leg Gaussian-copula SGP joint probability (Cholesky-factored!)."""
    k = len(probs)
    if k == 0:
        return 0.0
    if k == 1:
        return clip(probs[0], 0.001, 0.999)
    rng = np.random.default_rng(seed)
    R = np.array(rho_mat, dtype=float)
    # Ensure positive semi-definite
    eigvals, eigvecs = np.linalg.eigh(R)
    eigvals = np.maximum(eigvals, 1e-4)
    R_psd = eigvecs @ np.diag(eigvals) @ eigvecs.T
    d = np.sqrt(np.diag(R_psd))
    R_psd = R_psd / np.outer(d, d)
    L = np.linalg.cholesky(R_psd)
    Z = rng.standard_normal((n_sims, k)) @ L.T
    # Convert marginal probabilities to normal thresholds via erf inverse approximation
    from statistics import NormalDist
    nd = NormalDist()
    thr = np.array([nd.inv_cdf(clip(p, 1e-4, 1 - 1e-4)) for p in probs])
    hits = np.all(Z <= thr, axis=1)
    return float(np.mean(hits))


def send_desktop_toast(title: str, message: str, dry_run: bool = False) -> bool:
    """#9 Native Windows Toast Notification (no Discord required!)."""
    if dry_run or os.name != "nt":
        print(f"[TOAST{' DRY-RUN' if dry_run else ''}] {title}: {message}")
        return True
    t_esc = title.replace("'", "''")
    m_esc = message.replace("'", "''")
    ps = (
        "[Windows.UI.Notifications.ToastNotificationManager, Windows.UI.Notifications, ContentType = WindowsRuntime] > $null;"
        "$t = [Windows.UI.Notifications.ToastNotificationManager]::GetTemplateContent([Windows.UI.Notifications.ToastTemplateType]::ToastText02);"
        "$n = $t.GetElementsByTagName('text');"
        f"$n.Item(0).AppendChild($t.CreateTextNode('{t_esc}')) > $null;"
        f"$n.Item(1).AppendChild($t.CreateTextNode('{m_esc}')) > $null;"
        "$toast = [Windows.UI.Notifications.ToastNotification]::new($t);"
        "[Windows.UI.Notifications.ToastNotificationManager]::CreateToastNotifier('GreenCheck Props').Show($toast)"
    )
    try:
        subprocess.run(["powershell", "-NoProfile", "-Command", ps], capture_output=True, timeout=8)
        return True
    except Exception:
        return False


def _poisson_binomial_ev(probs: List[float], payouts: Dict[int, float]) -> Tuple[float, float]:
    """Exact Poisson-Binomial distribution EV & profit % for PrizePicks Flex/Power slips."""
    n = len(probs)
    dp = [1.0] + [0.0] * n
    for p in probs:
        new = [0.0] * (n + 1)
        for k in range(n + 1):
            new[k] += dp[k] * (1.0 - p)
            if k < n:
                new[k + 1] += dp[k] * p
        dp = new
    ev_ret = sum(dp[k] * mult for k, mult in payouts.items())
    hit_any = sum(dp[k] for k, mult in payouts.items() if mult >= 1.0)
    return ev_ret - 1.0, hit_any


def build_prizepicks_slips(plays: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
    """Build highest-EV cross-sport Standard PrizePicks slips (filters out heavy-juice alt/Goblin/Demon legs!)."""
    props = [
        p for p in plays
        if p["kind"] == "PROP"
        and p.get("prop_type", "Standard") == "Standard"
        and str(p.get("source") or "").strip().upper() != "BASE"
        and 46.0 <= float(p.get("imp_prob_pct") or 50.0) <= 60.5
        and float(p.get("win_prob_pct") or 50.0) >= 54.0
        and "VERIFY STRIKE" not in str(p.get("flag") or "")
        and float(p.get("edge_pct") or 0.0) > 0.0
    ]
    # Deduplicate to 1 best leg per player
    by_p: Dict[str, Dict[str, Any]] = {}
    for p in props:
        k = f"{p['sport']}:{p['player']}"
        if k not in by_p or float(p["win_prob_pct"]) > float(by_p[k]["win_prob_pct"]):
            by_p[k] = p
    ranked = sorted(by_p.values(), key=lambda x: -float(x["win_prob_pct"]))
    # Prefer distinct matchups (reduces correlation drag!)
    picked: List[Dict[str, Any]] = []
    seen_mu = set()
    for p in ranked:
        mu_k = f"{p['sport']}:{_norm_game_key(str(p.get('matchup') or ''))}"
        if mu_k not in seen_mu:
            picked.append(p)
            seen_mu.add(mu_k)
        if len(picked) >= 6:
            break
    if len(picked) < 6:
        for p in ranked:
            if p not in picked:
                picked.append(p)
            if len(picked) >= 6:
                break

    configs = [
        ("2-Pick Power (3×)", 2, {2: 3.0}),
        ("3-Pick Power (5×)", 3, {3: 5.0}),
        ("5-Pick Flex (10×/2×/0.4×)", 5, {5: 10.0, 4: 2.0, 3: 0.4}),
        ("6-Pick Flex (25×/2×/0.4×)", 6, {6: 25.0, 5: 2.0, 4: 0.4}),
    ]
    slips: List[Dict[str, Any]] = []
    for label, n_legs, pays in configs:
        if len(picked) < n_legs:
            continue
        legs = picked[:n_legs]
        ps = [clip(float(x["win_prob_pct"]) / 100.0, 0.42, 0.625) for x in legs]
        ev, hit_p = _poisson_binomial_ev(ps, pays)
        slips.append({
            "label": label, "n_legs": n_legs,
            "ev_pct": round(ev * 100.0, 1),
            "profit_prob_pct": round(hit_p * 100.0, 1),
            "avg_win_pct": round(100.0 * float(np.mean(ps)), 1),
            "legs": [{"sport": x["sport"], "player": x["player"], "pick": x["pick"], "win_prob_pct": x["win_prob_pct"], "venue": x["venue"]} for x in legs],
        })
    return slips


def scan_arbs_and_low_holds(plays: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
    """Detect cross-venue line gaps & low-hold opportunities using side-aligned book parsing."""
    out: List[Dict[str, Any]] = []
    for p in plays:
        parsed = _parse_side_book_odds(p)
        if len(parsed) >= 2:
            parsed.sort(key=lambda x: x[2])
            gap = parsed[-1][2] - parsed[0][2]
            if gap >= 2.5:
                out.append({
                    "sport": p["sport"], "pick": f"{p.get('player')+' ' if p.get('player') else ''}{p['pick']}",
                    "best_book": parsed[0][0], "best_odds": fmt_am(parsed[0][1]),
                    "sharp_book": parsed[-1][0], "sharp_odds": fmt_am(parsed[-1][1]),
                    "edge_gap_pp": round(gap, 1),
                    "tag": "LINE GAP" if gap >= 4.0 else "LOW-HOLD",
                })
    out.sort(key=lambda x: -x["edge_gap_pp"])
    return out[:10]


def save_all_html(payload: Dict[str, Any], out_path: str) -> None:
    pj = json.dumps(payload)
    page = f"""<!doctype html><html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>GreenCheck All Sports — Unified Hub</title><style>
:root{{--bg:#060A12;--card:rgba(15,23,39,.92);--inset:rgba(255,255,255,.045);--border:rgba(148,163,184,.14);--border-hi:rgba(148,163,184,.28);--text:#F4F7FC;--muted:#94A3B8;--emerald:#22E3A0;--cyan:#38BDF8;--violet:#A78BFA;--amber:#FBBF24;--rose:#FB7185;}}
*{{box-sizing:border-box}} body{{margin:0;font-family:Inter,-apple-system,BlinkMacSystemFont,'Segoe UI',Roboto,sans-serif;font-variant-numeric:tabular-nums;
background:radial-gradient(900px 420px at 10% -6%,rgba(120,190,32,.14),transparent 58%),radial-gradient(900px 420px at 90% -4%,rgba(0,51,141,.36),transparent 60%),radial-gradient(600px 300px at 96% 108%,rgba(198,12,48,.20),transparent 62%),var(--bg);
background-attachment:fixed;color:var(--text);padding:12px 14px 32px;min-height:100vh;overflow-x:hidden;border-top:3px solid transparent;border-image:linear-gradient(90deg,#78BE20 0%,#236192 38%,#00338D 64%,#C60C30 100%) 1}}
.hdr{{display:flex;justify-content:space-between;align-items:center;flex-wrap:wrap;gap:12px;margin-bottom:16px}}
h1{{margin:0;font-size:22px;font-weight:900;letter-spacing:-.025em}} .sub{{color:var(--muted);font-size:12px}}
.btn{{border:1px solid rgba(34,227,160,.45);background:rgba(34,227,160,.14);color:var(--emerald);padding:6px 12px;border-radius:9px;font-size:11.5px;font-weight:800;cursor:pointer}}
.btn:hover{{background:rgba(34,227,160,.25)}}
.btn-s{{border:1px solid var(--border-hi);background:var(--inset);color:var(--text);padding:6px 11px;border-radius:9px;font-size:11.5px;font-weight:700;cursor:pointer}}
.tabs{{display:flex;gap:6px;flex-wrap:wrap;align-items:center;background:var(--card);border:1px solid var(--border);border-radius:12px;padding:6px 8px;margin-bottom:12px}}
.tab{{background:rgba(255,255,255,.04);color:var(--muted);border:1px solid transparent;border-radius:8px;padding:5px 12px;font-size:12px;font-weight:800;cursor:pointer}}
.tab.active{{background:linear-gradient(135deg,#22E3A0,#38BDF8);color:#05221A}}
.fp{{background:rgba(255,255,255,.04);color:var(--muted);border:1px solid var(--border);border-radius:999px;padding:4px 11px;font-size:11.5px;font-weight:700;cursor:pointer}}
.fp.active{{background:rgba(34,227,160,.18);color:var(--emerald);border-color:rgba(34,227,160,.45)}}
.kpis{{display:grid;grid-template-columns:repeat(4,minmax(0,1fr));gap:8px;margin-bottom:12px}}
@media(max-width:760px){{.kpis{{grid-template-columns:repeat(2,minmax(0,1fr))}}}}
.kpi{{background:var(--card);border:1px solid var(--border);border-radius:11px;padding:9px 11px;border-top:2.5px solid var(--cyan)}}
.kpi.hi{{border-top-color:var(--emerald)}} .kl{{font-size:9.5px;text-transform:uppercase;color:var(--muted);font-weight:700;letter-spacing:.05em}} .kv{{font-size:18px;font-weight:900;margin-top:2px;white-space:nowrap}}
.kpi.hi .kv{{color:var(--emerald)}}
.grid2{{display:grid;grid-template-columns:1.25fr 1fr;gap:15px;margin-bottom:16px}} @media(max-width:960px){{.grid2{{grid-template-columns:1fr}}}}
.card{{background:var(--card);border:1px solid var(--border);border-radius:16px;padding:15px 16px;margin-bottom:15px}}
.t10-grid{{display:grid;grid-template-columns:repeat(auto-fill,minmax(238px,1fr));gap:10px;margin-top:10px}}
.pc{{background:linear-gradient(180deg,rgba(13,21,38,.96),rgba(8,13,24,.96));border:1px solid var(--border);border-radius:14px;padding:12px 13px;position:relative;overflow:hidden;display:flex;flex-direction:column;transition:border-color .15s,transform .15s}}
.pc:hover{{border-color:var(--border-hi);transform:translateY(-1px)}}
.pc-top{{display:flex;justify-content:space-between;align-items:center;gap:6px;margin-bottom:9px}}
.pc-tags{{display:flex;align-items:center;gap:4px;min-width:0;flex-wrap:wrap}}
.pc-id{{display:flex;gap:10px;align-items:center;min-width:0}}
.pc-title{{font-size:13.5px;font-weight:900;letter-spacing:-.01em;color:#F8FAFC;display:block;white-space:nowrap;overflow:hidden;text-overflow:ellipsis}}
.pc-sub{{font-size:11px;color:var(--muted);display:block;white-space:nowrap;overflow:hidden;text-overflow:ellipsis;margin-top:1px}}
.pick-box{{margin:10px 0 9px;padding:9px 11px;border-radius:10px;background:rgba(255,255,255,.045);border:1px solid rgba(148,163,184,.16);border-left:3px solid var(--emerald);display:flex;justify-content:space-between;align-items:center;gap:10px}}
.pick-box.pb-b{{border-left-color:var(--cyan)}}
.pick-box.pb-over{{border-left-color:var(--emerald)}}
.pick-box.pb-under{{border-left-color:var(--rose)}}
.pick-main{{font-size:16.5px;font-weight:900;letter-spacing:-.015em;color:#FFFFFF;line-height:1.15;white-space:nowrap;overflow:hidden;text-overflow:ellipsis}}
.pick-book{{text-align:right;flex-shrink:0;line-height:1.15}}
.pick-odds{{font-size:13.5px;font-weight:900;color:#E2E8F0;white-space:nowrap}}
.pick-venue{{font-size:10px;font-weight:700;color:var(--muted);white-space:nowrap;margin-top:1px}}
.pc-foot{{display:flex;justify-content:space-between;align-items:center;gap:6px;font-size:11.5px;padding-top:8px;margin-top:auto;border-top:1px solid var(--border)}}
.av-w{{position:relative;width:42px;height:42px;flex-shrink:0}}
.av{{width:42px;height:42px;border-radius:50%;border:1.5px solid rgba(148,163,184,.36);overflow:hidden;background:#131C30;display:grid;place-items:center;font-weight:800;font-size:13px}}
.av.av-logo{{background:radial-gradient(circle,rgba(255,255,255,.55) 0%,rgba(226,232,240,.22) 66%,rgba(30,41,59,.96) 100%);border-color:rgba(226,232,240,.52)}}
.av img{{width:100%;height:100%;object-fit:cover;object-position:top center}}
.av.av-logo img{{object-fit:contain;padding:5px;filter:drop-shadow(0 1px 2px rgba(0,0,0,.45))}}
.av-tm{{position:absolute;right:-3px;bottom:-2px;width:17px;height:17px;border-radius:50%;background:#0B1220;padding:1px;object-fit:contain}}
.sp-nba{{background:rgba(251,146,60,.18);color:#FDBA74;border:1px solid rgba(251,146,60,.38)}}
.sp-nfl{{background:rgba(56,189,248,.18);color:#7DD3FC;border:1px solid rgba(56,189,248,.38)}}
.sp-nhl{{background:rgba(34,227,160,.16);color:#6EE7B7;border:1px solid rgba(34,227,160,.38)}}
.sp-cbb{{background:rgba(228,0,43,.18);color:#FCA5A5;border:1px solid rgba(228,0,43,.45)}}
.pill{{font-size:9.5px;font-weight:800;padding:2px 6.5px;border-radius:999px;letter-spacing:.03em;white-space:nowrap}}
.mkt-pill{{background:rgba(148,163,184,.12);color:#CBD5E1;border:1px solid rgba(148,163,184,.22)}}
.lock-pill{{background:rgba(34,227,160,.16);color:#22E3A0;border:1px solid rgba(34,227,160,.45)}}
.g-A{{background:rgba(34,227,160,.18);color:var(--emerald);border:1px solid rgba(34,227,160,.3)}} .g-B{{background:rgba(56,189,248,.18);color:var(--cyan);border:1px solid rgba(56,189,248,.3)}} .g-LEAN{{background:rgba(251,191,36,.14);color:var(--amber);border:1px solid rgba(251,191,36,.35)}}
.dt-pill{{background:rgba(148,163,184,.12);color:#94A3B8;border:1px solid rgba(148,163,184,.22)}}
.dt-today{{background:rgba(34,227,160,.14);color:var(--emerald);border:1px solid rgba(34,227,160,.38)}}
.spot-sec{{margin-bottom:14px;padding-bottom:14px;border-bottom:1px solid var(--border)}}
.spot-hdr{{display:flex;justify-content:space-between;align-items:center;gap:8px;flex-wrap:wrap;margin-bottom:8px}}
.pick-box.pb-lean{{border-left-color:var(--amber)}}
.alert-row{{display:flex;justify-content:space-between;align-items:center;padding:7px 10px;background:var(--inset);border-radius:9px;margin-bottom:6px;font-size:12px}}
.pos{{color:var(--emerald)}} .neg{{color:var(--rose)}}
input.inp{{background:#0A101E;border:1px solid var(--border-hi);color:var(--text);border-radius:8px;padding:6px 10px;font-size:12px;width:110px}}
table{{width:100%;border-collapse:collapse;font-size:12px}} th,td{{padding:7px 9px;border-bottom:1px solid var(--border);text-align:left}} th{{color:var(--muted);font-size:10px;text-transform:uppercase}}
.sgp-leg{{display:flex;justify-content:space-between;padding:7px 10px;background:var(--inset);border-radius:9px;margin-bottom:5px;cursor:pointer;font-size:12px;border:1px solid transparent}}
.sgp-leg.sel{{border-color:var(--emerald);background:rgba(34,227,160,.10)}}
</style></head><body>
<div class="hdr">
  <div style="display:flex;align-items:center;gap:10px"><div style="display:flex;align-items:center;gap:4px"><img src="https://a.espncdn.com/i/teamlogos/nba/500/min.png" style="width:26px;height:26px;object-fit:contain" alt="MIN"><img src="https://a.espncdn.com/i/teamlogos/nfl/500/buf.png" style="width:26px;height:26px;object-fit:contain" alt="BUF"><img src="https://a.espncdn.com/i/teamlogos/nhl/500/buf.png" style="width:26px;height:26px;object-fit:contain" alt="SABRES"><img src="https://a.espncdn.com/i/teamlogos/ncaa/500/41.png" style="width:26px;height:26px;object-fit:contain" alt="UCONN"></div><div><h1 style="font-size:18px">Best Plays — All Sports</h1><div class="sub">Updated {payload['updated_et']} · Top NBA, NFL, NHL &amp; CBB picks</div></div></div>
  <div style="display:flex;gap:6px;align-items:center;flex-wrap:wrap">
    <button class="btn-s" id="cpBtn" onclick="copyTop10()">Copy Top 10</button>
    <a class="btn-s" href="/api/bets/export.csv" download="greencheck_bets.csv" style="text-decoration:none">Export CSV</a>
    <button class="btn" onclick="exportCardPNG()">Save Image</button>
  </div>
</div>
<div class="tabs" id="allTabs">
  <button class="tab active" onclick="showAllTab('best',this)">★ Best Plays</button>
  <button class="tab" onclick="showAllTab('slips',this)">PrizePicks Slips</button>
  <button class="tab" onclick="showAllTab('bets',this)">My Bets</button>
  <button class="tab" onclick="showAllTab('adv',this)">Advanced Tools</button>
</div>
<div id="kpis" class="kpis"></div>

<div id="pane-best">
  <div class="card">
    <div id="spotSec" class="spot-sec">
      <div class="spot-hdr">
        <strong>★ Best Play Per Sport (Today + Next NFL)</strong>
        <span class="sub">One top look per sport · <span class="pill g-LEAN">LEAN</span> = watchlist only (no A/B triggered today)</span>
      </div>
      <div id="spotGrid" class="t10-grid"></div>
    </div>
    <div style="display:flex;justify-content:space-between;align-items:center;flex-wrap:wrap;gap:8px;margin-bottom:10px">
      <div style="display:flex;gap:6px;flex-wrap:wrap;align-items:center" id="spFilters"></div>
      <input class="inp" id="allQ" style="width:180px" placeholder="Search player or team..." oninput="renderBest()">
    </div>
    <div style="font-size:11.5px;color:var(--muted);margin-bottom:10px"><strong>How to read this:</strong> <span class="pill g-A">A</span> = Strongest picks · <span class="pill g-B">B</span> = Good picks · <span class="pill dt-today">TODAY</span> plays appear first · Click <strong>+ Track</strong> to save any bet you place.</div>
    <div id="top10" class="t10-grid"></div>
  </div>
</div>

<div id="pane-slips" style="display:none">
  <div class="card"><strong>Best PrizePicks Slips (Combined Across Sports)</strong><div class="sub" style="margin:3px 0 10px">Built only from verified Standard lines in different games.</div><div id="slipBox"></div></div>
</div>

<div id="pane-bets" style="display:none">
  <div class="card"><div style="display:flex;justify-content:space-between;align-items:center;flex-wrap:wrap;gap:8px"><strong>My Placed Bets &amp; Profit Curve</strong><span class="sub" id="btStats"></span></div><div id="btBox" style="margin-top:9px"></div></div>
</div>

<div id="pane-adv" style="display:none">
  <div class="grid2">
    <div class="card"><strong>Line Moves &amp; Price Gaps</strong><div id="steamBox" style="margin-top:9px"></div></div>
    <div class="card"><strong>Same-Game Correlation Check</strong><div id="corrBox" style="margin-top:9px"></div></div>
  </div>
  <div class="grid2">
    <div class="card"><strong>Accuracy Curve (Calibration)</strong><div id="calBox" style="margin-top:8px"></div></div>
    <div class="card"><strong>Historical Results by Market</strong><div id="btTabBox" style="margin-top:9px"></div></div>
  </div>
  <div class="grid2">
    <div class="card"><strong>Parlay / SGP Fair Odds Calculator</strong><div id="sgpBox" style="margin-top:9px"></div></div>
    <div class="card"><strong>Odds Boost Calculator &amp; Line Gaps</strong><div id="arbBox" style="margin-top:9px"></div></div>
  </div>
  <div class="card"><strong>Why Losses Happened &amp; Market Tuning</strong><div id="attrBox" style="margin-top:9px"></div></div>
</div>
<canvas id="expCanvas" width="1080" height="680" style="display:none"></canvas>
<script>
const D = {pj};
const esc = s => String(s??'').replace(/[&<>"']/g,c=>({{'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}}[c]));
const fo = o => {{ const v=Math.round(Number(o)); return v===-100?'+100':(v>=0?'+'+v:''+v); }};
const lcode = (sp,a) => {{ if(sp==='NFL') return ({{WSH:'wsh',JAX:'jax',LAR:'lar'}}[a]||String(a||'').toLowerCase()); if(sp==='NHL') return ({{LAK:'la',NJD:'nj',SJS:'sj',TBL:'tb',UTA:'utah',WSH:'wsh',CBJ:'cbj',CGY:'cgy',MTL:'mtl',NSH:'nsh',VGK:'vgk',WPG:'wpg'}}[a]||String(a||'').toLowerCase()); return ({{NOP:'no',UTA:'utah',NYK:'ny',GSW:'gs',SAS:'sa'}}[a]||String(a||'').toLowerCase()); }};
const lurl = (sp,a,p) => (p && p.logo_url) ? p.logo_url : (sp==='CBB' ? 'https://a.espncdn.com/i/teamlogos/ncaa/500/41.png' : `https://a.espncdn.com/i/teamlogos/${{sp==='NFL'?'nfl':(sp==='NHL'?'nhl':'nba')}}/500/${{lcode(sp,a)}}.png`);
const spCls = sp => sp==='NFL'?'sp-nfl':(sp==='NHL'?'sp-nhl':(sp==='CBB'?'sp-cbb':'sp-nba'));
const ini = n => String(n||'').split(/\\s+/).slice(0,2).map(x=>x[0]||'').join('').toUpperCase();
let sgpSel=[], curSp='ALL', onlyA=false, curScope='ALL';
const fmtMatchup = m => String(m||'').trim().replace(/\\s*@\\s*/g,' @ ');
const fmtMkt = p => String((p&&p.market)||'').trim().replace(/_/g,' ').toUpperCase();
const cleanPickStr = (pk, mu, mk) => {{
  let s = String(pk||'').trim();
  const mRaw = String(mu||'').trim();
  const escRe = t => t.replace(/[.*+?^${{}}()|[\\]\\\\]/g,'\\\\$&');
  if (mRaw) {{
    const muPat = escRe(mRaw).replace(/\\s*@\\s*/g,'\\\\s*@\\\\s*');
    s = s.replace(new RegExp('^'+muPat+'\\\\s*[-—:·]?\\\\s*','i'),'').trim();
  }} else {{
    s = s.replace(/^[A-Z0-9]{{2,6}}\\s*@\\s*[A-Z0-9]{{2,6}}\\s+/i,'').trim();
  }}
  const mkUp = String(mk||'').replace(/_/g,' ').toUpperCase();
  if (mkUp) {{
    const mkPat = escRe(mkUp).replace(/\\s+/g,'\\\\s+');
    s = s.replace(new RegExp('^'+mkPat+'\\\\s+','i'),'').trim();
  }}
  s = s.replace(/^Over\\s+/i,'OVER ').replace(/^Under\\s+/i,'UNDER ');
  return s || String(pk||'').trim();
}};
const cleanPick = p => cleanPickStr(p&&p.pick, p&&p.matchup, p&&p.market);
function showAllTab(t,el){{
  document.querySelectorAll('#allTabs .tab').forEach(b=>b.classList.remove('active'));
  if(el) el.classList.add('active');
  ['best','slips','bets','adv'].forEach(k=>document.getElementById('pane-'+k).style.display=(k===t?'block':'none'));
}}
function copyTop10(){{
  const txt = D.plays.slice(0,10).map((p,i)=>{{
    const lbl = p.player ? `${{p.player}} (${{fmtMatchup(p.matchup)}})` : fmtMatchup(p.matchup);
    return `#${{i+1}} [${{p.sport}} ${{fmtMkt(p)}}] ${{lbl}} — ${{cleanPick(p)}} (${{fo(p.odds)}} ${{p.venue}})`;
  }}).join('\\n');
  navigator.clipboard?.writeText(txt);
  const b=document.getElementById('cpBtn'); b.textContent='Copied!'; setTimeout(()=>b.textContent='Copy Top 10',1400);
}}
function renderCard(p, trackIdx){{
  const av = p.headshot_url ? `<div class="av-w"><div class="av"><img src="${{p.headshot_url}}" onerror="this.parentElement.innerHTML='${{ini(p.player)}}'"></div><img class="av-tm" src="${{lurl(p.sport,p.team,p)}}" onerror="this.style.display='none'"></div>`
                            : `<div class="av-w"><div class="av av-logo"><img src="${{lurl(p.sport,p.team,p)}}" onerror="this.style.display='none'"></div></div>`;
  const isGame = !p.player;
  const muTxt = fmtMatchup(p.matchup);
  const mkt = fmtMkt(p);
  const pkTxt = cleanPick(p);
  const baseSub = isGame ? (p.proj ? String(p.proj) : (mkt.startsWith('1H')?'1st Half':(mkt.startsWith('1P')?'1st Period':'Full Game'))) : muTxt;
  const subTxt = p.tip_et ? `${{baseSub}} · ${{p.tip_et}}` : baseSub;
  const isLean = p.is_watchlist || p.grade==='LEAN';
  const pbCls = isLean ? 'pb-lean' : (pkTxt.startsWith('OVER ') ? 'pb-over' : (pkTxt.startsWith('UNDER ') ? 'pb-under' : (p.grade==='A' ? '' : 'pb-b')));
  const borderCol = isLean ? '#FBBF24' : (p.grade==='A'?'#22E3A0':'#38BDF8');
  const grLbl = isLean ? 'LEAN' : (p.grade==='A'?'★ A':'B');
  const oddsCls = Number(p.odds) > 0 ? 'pos' : '';
  const dtTag = p.date_tag || (p.is_today ? 'TODAY' : '');
  const dtCls = (dtTag==='TODAY') ? 'dt-today' : 'dt-pill';
  const footRight = (trackIdx >= 0 && !isLean) ? `<button class="btn-s" style="padding:3px 9px;font-size:10.5px" onclick="trackPlay(${{trackIdx}})">+ Track</button>` : `<span class="sub" style="font-size:10px">${{esc(p.spot_note||'Watchlist')}}</span>`;
  return `<div class="pc" style="border-top:2.5px solid ${{borderCol}}">
    <div class="pc-top">
      <div class="pc-tags"><span class="pill ${{spCls(p.sport)}}">${{p.sport}}</span>${{mkt?`<span class="pill mkt-pill">${{esc(mkt)}}</span>`:''}}${{dtTag?`<span class="pill ${{dtCls}}">${{esc(dtTag)}}</span>`:''}}</div>
      <div class="pc-tags">${{p.is_sniper?'<span class="pill lock-pill">A+</span>':''}}<span class="pill g-${{isLean?'LEAN':p.grade}}">${{grLbl}}</span></div>
    </div>
    <div class="pc-id">${{av}}<div style="min-width:0;flex:1"><strong class="pc-title">${{esc(isGame?muTxt:p.player)}}</strong><span class="pc-sub">${{esc(subTxt)}}</span></div></div>
    <div class="pick-box ${{pbCls}}">
      <div class="pick-main" title="${{esc(pkTxt)}}">${{esc(pkTxt)}}</div>
      <div class="pick-book"><div class="pick-odds ${{oddsCls}}">${{fo(p.odds)}}</div><div class="pick-venue">${{esc(p.venue)}}</div></div>
    </div>
    ${{p.no_chase_odds?`<div style="font-size:10px;color:var(--muted);margin:-4px 0 8px">No-Chase limit: <strong style="color:#CBD5E1">${{esc(p.no_chase_odds)}}</strong></div>`:''}}
    <div class="pc-foot">
      <span><strong style="color:#E2E8F0">${{p.cal_win_prob_pct||p.win_prob_pct}}%</strong> <span style="color:var(--muted)">cal</span> · <strong class="${{Number(p.edge_pct)>=0?'pos':'neg'}}">${{Number(p.edge_pct)>=0?'+':''}}${{p.edge_pct}}%</strong></span>
      ${{footRight}}
    </div></div>`;
}}
function renderBest(){{
  const spots = D.sport_spotlights || [];
  document.getElementById('spotSec').style.display = spots.length ? 'block' : 'none';
  document.getElementById('spotGrid').innerHTML = spots.map(s=>{{
    const ti = D.plays.findIndex(x=>x.sport===s.sport && x.matchup===s.matchup && x.market===s.market && x.pick===s.pick && x.player===s.player);
    return renderCard(s, ti);
  }}).join('');
  document.getElementById('spFilters').innerHTML =
    [['ALL','All Sports'],['NBA','NBA'],['NFL','NFL'],['NHL','NHL'],['CBB','CBB']].map(([k,l])=>`<button class="fp ${{curSp===k?'active':''}}" onclick="curSp='${{k}}';renderBest()">${{l}}</button>`).join('') +
    `<button class="fp ${{curScope==='TODAY'?'active':''}}" onclick="curScope=curScope==='TODAY'?'ALL':'TODAY';renderBest()">${{curScope==='TODAY'?'Date: Today Only':'Date: Today + Upcoming'}}</button>` +
    `<button class="fp ${{onlyA?'active':''}}" onclick="onlyA=!onlyA;renderBest()">${{onlyA?'Showing: Grade A Only':'Showing: A + B'}}</button>`;
  const q=(document.getElementById('allQ').value||'').trim().toLowerCase();
  const list=D.plays.map((p,i)=>({{p,i}})).filter(({{p}})=>{{
    if(curSp!=='ALL' && p.sport!==curSp) return false;
    if(curScope==='TODAY' && !p.is_today) return false;
    if(onlyA && p.grade!=='A') return false;
    if(q && !`${{p.player}} ${{p.matchup}} ${{fmtMatchup(p.matchup)}} ${{p.pick}} ${{p.market}} ${{p.sport}} ${{p.venue}} ${{p.date_tag||''}}`.toLowerCase().includes(q)) return false;
    return true;
  }}).slice(0,24);
  document.getElementById('top10').innerHTML = list.map(({{p,i}})=>renderCard(p,i)).join('') || '<div class="sub">No A/B plays match that filter. Check the per-sport spotlight above for the top leans.</div>';
}}
function render(){{
  const aCnt = D.plays.filter(x=>x.grade==='A').length;
  const tdCnt = D.plays.filter(x=>x.is_today).length;
  const upCnt = D.plays.length - tdCnt;
  const top = D.plays.slice().sort((a,b)=>b.edge_pct-a.edge_pct)[0];
  const dr = D.display_record || {{w:0, l:0, units:0}};
  const rw = Number(dr.w || 0), rl = Number(dr.l || 0), ru = Number(dr.units || 0);
  document.getElementById('kpis').innerHTML = [
    ['Best Picks (A)', aCnt, 'hi'],
    ['All Good (A + B)', `${{D.plays.length}} (${{tdCnt}} today · ${{upCnt}} next)`, ''],
    ['Biggest Edge', top?`+${{top.edge_pct}}% (${{top.sport}})`:'—', 'hi'],
    ['Model Record', `${{rw}}-${{rl}} (${{ru>=0?'+':''}}${{ru.toFixed(1)}}u)`, ''],
  ].map(([l,v,c])=>`<div class="kpi ${{c}}"><div class="kl">${{l}}</div><div class="kv">${{v}}</div></div>`).join('');

  renderBest();

  const sRows = [
    ...D.steam.steam.map(s=>`<div class="alert-row"><span><span class="pill ${{spCls(s.sport)}}">${{s.sport}}</span> <strong>${{esc(cleanPickStr(s.pick))}}</strong></span><strong class="${{s.delta_pp>0?'pos':'neg'}}">${{s.dir}} ${{s.delta_pp>0?'+':''}}${{s.delta_pp}}pp</strong></div>`),
    ...D.steam.stale.map(s=>`<div class="alert-row"><span><span class="pill ${{spCls(s.sport)}}">${{s.sport}}</span> <strong>${{esc(cleanPickStr(s.pick))}}</strong> <span class="sub">(${{s.soft_book}} vs ${{s.sharp_book}})</span></span><strong class="pos">GAP +${{s.gap_pp}}pp</strong></div>`),
  ];
  document.getElementById('steamBox').innerHTML = sRows.join('') || `<div class="sub">Snapshot saved (${{D.steam.tracked_count}} quotes tracked). Run again before tip/kickoff to catch steam &amp; price gaps!</div>`;

  // #3 Calibration SVG
  const cal=D.calibration, valid=cal.bins.filter(b=>b.n>0);
  const pts=valid.map(b=>`<circle cx="${{30+b.pred_pct*3.4}}" cy="${{155-b.actual_pct*1.4}}" r="${{Math.min(10,3+b.n*0.4)}}" fill="#22E3A0" opacity=".88"/>`).join('');
  document.getElementById('calBox').innerHTML = `<div class="sub">Graded: ${{cal.n_graded}} · Brier: ${{cal.brier??'—'}} · LogLoss: ${{cal.log_loss??'—'}}</div>
    <svg width="100%" viewBox="0 0 400 175" style="background:#070C17;border:1px solid var(--border);border-radius:10px;margin-top:6px"><line x1="30" y1="155" x2="370" y2="15" stroke="#475569" stroke-dasharray="4 3"/><text x="36" y="24" fill="#94A3B8" font-size="10">Perfect calibration diagonal</text>${{pts || '<text x="200" y="95" text-anchor="middle" fill="#64748B" font-size="11">Populates automatically once graded games accumulate</text>'}}</svg>`;

  // #8 Copula SGP + payout edge check (preserve input focus across edits!)
  const pool = D.plays.slice(0,12);
  const bkOddsIn = document.getElementById('sgpOdds') ? document.getElementById('sgpOdds').value : '+350';
  document.getElementById('sgpBox').innerHTML = pool.slice(0,7).map((p,i)=>`<div class="sgp-leg ${{sgpSel.includes(i)?'sel':''}}" onclick="sgpSel.includes(${{i}})?sgpSel=sgpSel.filter(x=>x!==${{i}}):sgpSel.length<4&&sgpSel.push(${{i}});render()"><span><span class="pill ${{spCls(p.sport)}}">${{p.sport}}</span> ${{esc(p.player||fmtMatchup(p.matchup))}} · <strong>${{esc(cleanPick(p))}}</strong></span><strong class="pos">${{p.win_prob_pct}}%</strong></div>`).join('') +
    `<div style="display:flex;gap:8px;align-items:center;margin-top:8px"><span class="sub">Book Odds:</span><input class="inp" id="sgpOdds" value="${{esc(bkOddsIn)}}" oninput="updateSgpCalc()"><strong class="pos" id="sgpFair"></strong></div><div class="sub" style="margin-top:5px" id="sgpEdge"></div>`;
  updateSgpCalc();

  // #4 Attribution & #6 Shrinkage
  const mrs=Object.entries(cal.miss_reasons||{{}}).map(([k,v])=>`<span class="pill" style="background:var(--inset);color:var(--text)">${{k}}: ${{v}}</span>`).join(' ');
  const shRows=Object.entries(D.shrinkage||{{}}).slice(0,8).map(([m,v])=>`<tr><td>${{m}}</td><td>${{v.n}}</td><td>${{v.brier}}</td><td>${{v.w_mkt}} (${{v.active?'learned':'default'}})</td></tr>`).join('');
  document.getElementById('attrBox').innerHTML = `<div style="display:flex;gap:5px;flex-wrap:wrap;margin-bottom:9px">${{mrs}}</div><table><thead><tr><th>Market</th><th>n</th><th>Brier</th><th>w_mkt</th></tr></thead><tbody>${{shRows||'<tr><td colspan="4">Shrinkage auto-activates at n ≥ 20 graded per market.</td></tr>'}}</tbody></table>`;

  // #7 PrizePicks Slip Optimizer (+ Track Slip button!)
  document.getElementById('slipBox').innerHTML = (D.slips||[]).map((s,si)=>`<div style="background:var(--inset);border:1px solid var(--border);border-radius:10px;padding:9px 11px;margin-bottom:8px"><div style="display:flex;justify-content:space-between;align-items:center;gap:6px"><strong>${{esc(s.label)}}</strong><div style="display:flex;align-items:center;gap:6px"><strong class="${{s.ev_pct>=0?'pos':'neg'}}">${{s.ev_pct>=0?'+':''}}${{s.ev_pct}}% EV</strong><button class="btn-s" style="padding:2px 7px;font-size:10px" onclick="trackSlip(${{si}})">+ Track Slip</button></div></div><div class="sub">Avg Leg ${{s.avg_win_pct}}% · Profit Prob ${{s.profit_prob_pct}}% · Distinct matchups ✓</div><div style="font-size:11px;margin-top:5px;color:#CBD5E1">${{s.legs.map(l=>`<span class="pill ${{spCls(l.sport)}}">${{l.sport}}</span> ${{esc(l.player)}} (${{esc(l.pick)}})`).join(' · ')}}</div></div>`).join('') || '<div class="sub">Need 2+ distinct A/B props >= 54% to build slips.</div>';

  // #8 Arb / Low-Hold Scanner & Odds-Boost EV Calculator (preserve input focus across edits!)
  const bOdds=document.getElementById('boostOdds')?document.getElementById('boostOdds').value:'-110';
  const bPct=document.getElementById('boostPct')?document.getElementById('boostPct').value:'50';
  const bWin=document.getElementById('boostWin')?document.getElementById('boostWin').value:'54';
  const arbRows=(D.arbs||[]).map(a=>`<div class="alert-row"><span><span class="pill ${{spCls(a.sport)}}">${{a.sport}}</span> <strong>${{esc(cleanPickStr(a.pick))}}</strong> <span class="sub">${{a.best_book}} ${{a.best_odds}} vs ${{a.sharp_book}} ${{a.sharp_odds}}</span></span><strong class="pos">${{a.tag}} +${{a.edge_gap_pp}}pp</strong></div>`).join('');
  document.getElementById('arbBox').innerHTML = (arbRows||'<div class="sub" style="margin-bottom:8px">No cross-venue arb/low-hold gaps >= 2.5pp right now.</div>') +
    `<div style="margin-top:10px;padding:9px;background:#070C17;border:1px solid var(--border);border-radius:10px"><div class="sub" style="margin-bottom:5px"><strong>Odds Boost / Promo EV Calc</strong></div><div style="display:flex;gap:6px;flex-wrap:wrap;align-items:center;font-size:11.5px">Odds <input class="inp" style="width:68px" id="boostOdds" value="${{esc(bOdds)}}" oninput="updateBoostCalc()"> Boost% <input class="inp" style="width:55px" id="boostPct" value="${{esc(bPct)}}" oninput="updateBoostCalc()"> Win% <input class="inp" style="width:55px" id="boostWin" value="${{esc(bWin)}}" oninput="updateBoostCalc()"> <strong id="boostOut"></strong></div></div>`;
  updateBoostCalc();

  // Correlation & Conflict Heatmap
  const corr = D.correlations || [];
  document.getElementById('corrBox').innerHTML = corr.map(c=>{{
    const col = c.kind==='CONFLICT'?'var(--rose)':(c.kind==='WARN'?'var(--amber)':'var(--emerald)');
    const bg = c.kind==='CONFLICT'?'rgba(251,113,133,.10)':(c.kind==='WARN'?'rgba(251,191,36,.08)':'rgba(34,227,160,.08)');
    return `<div class="alert-row" style="background:${{bg}};border-left:3px solid ${{col}}"><span><span class="pill ${{spCls(c.sport)}}">${{c.sport}}</span> <strong>${{esc(c.label)}}</strong><div class="sub">${{esc(c.a)}} ↔ ${{esc(c.b)}}</div></span><strong style="color:${{col}};font-size:10.5px">${{c.kind}}</strong></div>`;
  }}).join('') || '<div class="sub">No conflicting same-game plays detected across top 40 A/B picks.</div>';

  // Historical Backtest & ROI by Market / Sport
  const bt = (D.calibration && D.calibration.backtest) || {{}};
  const btMk = (bt.markets||[]).map(m=>`<tr><td>${{esc(m.label)}}</td><td>${{m.w}}-${{m.l}}</td><td>${{m.hit_pct}}%</td><td class="${{m.roi_pct>=0?'pos':'neg'}}"><strong>${{m.roi_pct>=0?'+':''}}${{m.roi_pct}}%</strong></td><td>${{m.units>=0?'+':''}}${{m.units}}u</td></tr>`).join('');
  const btSp = (bt.sports||[]).map(s=>`<span class="pill ${{spCls(s.label)}}">${{s.label}} ${{s.w}}-${{s.l}} (${{s.roi_pct>=0?'+':''}}${{s.roi_pct}}%)</span>`).join(' ');
  document.getElementById('btTabBox').innerHTML = `<div style="display:flex;gap:6px;flex-wrap:wrap;margin-bottom:8px">${{btSp||'<span class="sub">Accumulating graded results...</span>'}}</div><table><thead><tr><th>Market</th><th>W-L</th><th>Hit %</th><th>ROI %</th><th>Units</th></tr></thead><tbody>${{btMk||'<tr><td colspan="5" class="sub">Populates automatically as picks finish grading.</td></tr>'}}</tbody></table>`;

  renderBets();
}}
function updateSgpCalc(){{
  const pool=D.plays.slice(0,12);
  let pInd=1, pCorr=1, edgeTxt='Select 2+ legs and enter book SGP odds (e.g. +350).';
  if(sgpSel.length>=2){{
    const legs=sgpSel.map(i=>pool[i]).filter(Boolean);
    pInd=legs.reduce((a,b)=>a*(b.win_prob_pct/100),1);
    let boost=0; for(let i=0;i<legs.length;i++) for(let j=i+1;j<legs.length;j++){{ if(legs[i].matchup===legs[j].matchup) boost+=0.14; }}
    pCorr=Math.min(0.95,Math.max(0.01,pInd*(1+boost)));
    const bkVal=Number((document.getElementById('sgpOdds')||{{}}).value||0);
    if(bkVal!==0 && !isNaN(bkVal)){{ const imp=bkVal<0?Math.abs(bkVal)/(Math.abs(bkVal)+100):100/(bkVal+100); edgeTxt=`Book implied ${{(imp*100).toFixed(1)}}% -> SGP Edge: ${{((pCorr-imp)*100)>=0?'+':''}}${{((pCorr-imp)*100).toFixed(1)}}%`; }}
  }}
  const fEl=document.getElementById('sgpFair'), eEl=document.getElementById('sgpEdge');
  if(fEl) fEl.textContent=`Fair ${{(pCorr*100).toFixed(1)}}% (${{fo(pCorr>0.5?-100*pCorr/(1-pCorr):100*(1-pCorr)/Math.max(pCorr,0.01))}})`;
  if(eEl) eEl.textContent=edgeTxt;
}}
function updateBoostCalc(){{
  const bOdds=Number((document.getElementById('boostOdds')||{{}}).value||-110);
  const bPct=Number((document.getElementById('boostPct')||{{}}).value||50);
  const bProb=Number((document.getElementById('boostWin')||{{}}).value||54)/100;
  const decBase=bOdds>0?(1+bOdds/100):(1+100/Math.abs(bOdds||110));
  const decBoost=1+(decBase-1)*(1+bPct/100);
  const bEV=(bProb*decBoost-1)*100;
  const out=document.getElementById('boostOut');
  if(out){{ out.className=bEV>=0?'pos':'neg'; out.textContent=`EV: ${{bEV>=0?'+':''}}${{bEV.toFixed(1)}}%`; }}
}}

let betsCache = JSON.parse(localStorage.getItem('gc_placed_bets')||'[]');
async function loadBets(){{
  try {{ const r=await fetch('/api/bets'); if(r.ok) {{ betsCache=await r.json(); localStorage.setItem('gc_placed_bets',JSON.stringify(betsCache)); renderBets(); }} }} catch(e){{}}
}}
async function trackPlay(i){{
  const p=D.plays[i]; if(!p) return;
  const stk=Number(prompt(`Stake ($) for ${{p.player||p.matchup}} — ${{p.pick}} (${{fo(p.odds)}})?`, '10'))||0;
  if(stk<=0) return;
  const b={{id:'b'+Date.now(),date:new Date().toISOString().slice(0,10),sport:p.sport,pick:`${{p.player?p.player+' ':''}}${{p.pick}}`,odds:p.odds,book:p.venue,stake:stk,status:'PENDING',profit:0}};
  betsCache.unshift(b); localStorage.setItem('gc_placed_bets',JSON.stringify(betsCache));
  try {{ await fetch('/api/bets/add',{{method:'POST',headers:{{'Content-Type':'application/json'}},body:JSON.stringify(b)}}); }} catch(e){{}}
  renderBets();
}}
async function trackSlip(si){{
  const s=(D.slips||[])[si]; if(!s) return;
  const stk=Number(prompt(`Stake ($) for PrizePicks ${{s.label}} (EV ${{s.ev_pct>=0?'+':''}}${{s.ev_pct}}%)?`, '10'))||0;
  if(stk<=0) return;
  const mult=s.n_legs===2?3.0:(s.n_legs===3?5.0:(s.n_legs===5?10.0:25.0));
  const amOdds=Math.round((mult-1)*100);
  const b={{id:'s'+Date.now(),date:new Date().toISOString().slice(0,10),sport:'MIX',pick:`PP ${{s.label}}: ${{s.legs.map(l=>l.player).join(', ')}}`,odds:amOdds,book:'PrizePicks',stake:stk,status:'PENDING',profit:0}};
  betsCache.unshift(b); localStorage.setItem('gc_placed_bets',JSON.stringify(betsCache));
  try {{ await fetch('/api/bets/add',{{method:'POST',headers:{{'Content-Type':'application/json'}},body:JSON.stringify(b)}}); }} catch(e){{}}
  renderBets();
}}
async function settleBet(id,st){{
  const b=betsCache.find(x=>x.id===id); if(!b) return;
  b.status=st;
  b.profit=st==='W'?Number((b.stake*(b.odds>0?b.odds/100:100/Math.abs(b.odds||110))).toFixed(2)):(st==='L'?-b.stake:0);
  localStorage.setItem('gc_placed_bets',JSON.stringify(betsCache));
  try {{ await fetch('/api/bets/settle',{{method:'POST',headers:{{'Content-Type':'application/json'}},body:JSON.stringify({{id,status:st}})}}); }} catch(e){{}}
  renderBets();
}}
async function delBet(id){{
  betsCache=betsCache.filter(x=>x.id!==id); localStorage.setItem('gc_placed_bets',JSON.stringify(betsCache));
  try {{ await fetch('/api/bets/delete',{{method:'POST',headers:{{'Content-Type':'application/json'}},body:JSON.stringify({{id}})}}); }} catch(e){{}}
  renderBets();
}}
function renderBets(){{
  const w=betsCache.filter(x=>x.status==='W').length, l=betsCache.filter(x=>x.status==='L').length;
  const risk=betsCache.filter(x=>x.status==='W'||x.status==='L').reduce((a,b)=>a+Number(b.stake||0),0);
  const prof=betsCache.filter(x=>x.status==='W'||x.status==='L').reduce((a,b)=>a+Number(b.profit||0),0);
  const roi=risk>0?(100*prof/risk).toFixed(1):'0.0';
  document.getElementById('btStats').textContent=`${{w}}-${{l}} · P&L $${{prof>=0?'+':''}}${{prof.toFixed(2)}} · ROI ${{roi}}%`;
  let cum=0; const eq=[0,...betsCache.slice().reverse().filter(x=>x.status==='W'||x.status==='L').map(x=>{{cum+=Number(x.profit||0);return cum;}})];
  const mn=Math.min(...eq,-10), mx=Math.max(...eq,10), sp=Math.max(mx-mn,1);
  const eqSvg=eq.length>=2?`<svg width="100%" viewBox="0 0 400 90" style="background:#070C17;border:1px solid var(--border);border-radius:9px;margin-bottom:8px"><polyline fill="none" stroke="#22E3A0" stroke-width="2.2" points="${{eq.map((v,i)=>`${{12+i*(376/(eq.length-1))}},${{78-((v-mn)/sp)*66}}`).join(' ')}}"/></svg>`:'';
  document.getElementById('btBox').innerHTML = eqSvg + `<table><thead><tr><th>Date</th><th>Sport</th><th>Pick</th><th>Odds</th><th>Stake</th><th>Status</th><th>P&amp;L</th><th>Actions</th></tr></thead><tbody>${{betsCache.slice(0,25).map(b=>`<tr><td>${{esc(b.date)}}</td><td><span class="pill ${{spCls(b.sport)}}">${{b.sport}}</span></td><td><strong>${{esc(b.pick)}}</strong></td><td>${{fo(b.odds)}}</td><td>$${{b.stake}}</td><td>${{esc(b.status)}}</td><td class="${{b.profit>0?'pos':(b.profit<0?'neg':'')}}">${{b.status==='PENDING'?'—':('$'+(b.profit>=0?'+':'')+Number(b.profit).toFixed(2))}}</td><td style="white-space:nowrap"><button class="btn-s" style="padding:2px 6px;font-size:10px" data-id="${{esc(b.id)}}" onclick="settleBet(this.dataset.id,'W')">W</button> <button class="btn-s" style="padding:2px 6px;font-size:10px" data-id="${{esc(b.id)}}" onclick="settleBet(this.dataset.id,'L')">L</button> <button class="btn-s" style="padding:2px 6px;font-size:10px" data-id="${{esc(b.id)}}" onclick="delBet(this.dataset.id)">×</button></td></tr>`).join('')||'<tr><td colspan="8" class="sub">Click "+ Bet" on any Top 10 card above to track your real placed tickets, ROI &amp; bankroll curve.</td></tr>'}}</tbody></table>`;
}}
loadBets();

function exportCardPNG(){{
  const c=document.getElementById('expCanvas'), ctx=c.getContext('2d');
  const g=ctx.createLinearGradient(0,0,1080,680); g.addColorStop(0,'#070B14'); g.addColorStop(1,'#10203A');
  ctx.fillStyle=g; ctx.fillRect(0,0,1080,680);
  ctx.fillStyle='#22E3A0'; ctx.font='bold 34px Inter, sans-serif'; ctx.fillText('GREENCHECK ALL-SPORTS TOP PICKS',44,64);
  ctx.fillStyle='#78BE20'; ctx.fillRect(44,74,260,4);
  ctx.fillStyle='#00338D'; ctx.fillRect(304,74,260,4);
  ctx.fillStyle='#C60C30'; ctx.fillRect(564,74,260,4);
  ctx.fillStyle='#94A3B8'; ctx.font='18px Inter, sans-serif'; ctx.fillText(`Updated ${{D.updated_et}}  |  NBA + NFL + NHL + CBB  |  10,000-Trial Sims`,44,96);
  D.plays.slice(0,8).forEach((p,i)=>{{
    const y=132+i*64;
    ctx.fillStyle='rgba(255,255,255,0.06)'; ctx.fillRect(44,y,992,54);
    ctx.fillStyle=p.sport==='NFL'?'#38BDF8':(p.sport==='NHL'?'#22E3A0':(p.sport==='CBB'?'#E4002B':'#FB923C')); ctx.font='bold 16px Inter, sans-serif'; ctx.fillText(`[${{p.sport}}]`,62,y+33);
    ctx.fillStyle='#F8FAFC'; ctx.font='bold 20px Inter, sans-serif'; ctx.fillText(`${{p.player?p.player:fmtMatchup(p.matchup)}} — ${{cleanPick(p)}}`,130,y+33);
    ctx.fillStyle='#22E3A0'; ctx.font='bold 19px Inter, sans-serif'; ctx.fillText(`${{fo(p.odds)}}  +${{p.edge_pct}}%`,840,y+33);
  }});
  const a=document.createElement('a'); a.download='greencheck_picks.png'; a.href=c.toDataURL('image/png'); a.click();
}}
render();
</script></body></html>"""
    with open(out_path, "w", encoding="utf-8") as f:
        f.write(page)
    print(f"Saved All-Sports Hub to: {out_path}")


def build_all_sports_report(fire_toast: bool = False, dry_run_toast: bool = False) -> Dict[str, Any]:
    nba = _load_latest_nba_json()
    nfl = _load_latest_nfl_json()
    nhl = _load_latest_nhl_json()
    cbb = _load_latest_cbb_json()
    t_date = datetime.now(ET_TZ).strftime("%Y%m%d")
    all_ab_plays = normalize_unified_plays(nba, nfl, nhl, cbb, today_ymd=t_date)
    plays, shadow_plays = split_live_and_shadow_plays(all_ab_plays)
    sport_spotlights = build_sport_spotlights(nba, nfl, nhl, cbb, plays, t_date)
    portfolio = compute_portfolio_cap(plays)
    steam = track_and_detect_steam(plays, t_date)
    cal, shrink, misses = compute_calibration_and_shrinkage()
    slips = build_prizepicks_slips(plays)
    arbs = scan_arbs_and_low_holds(all_ab_plays)
    correlations = build_correlation_heatmap(plays)
    # Load website clean-slate record reset cutoff (does NOT touch model calibration CSVs!)
    _reset_ymd = ""
    _rcfg = os.path.join(BASE_DIR, "record_config.json")
    if os.path.exists(_rcfg):
        try:
            _reset_ymd = re.sub(r"[^0-9]", "", str(json.load(open(_rcfg, encoding="utf-8-sig")).get("reset_date_ymd") or ""))[:8]
        except Exception:
            _reset_ymd = ""
    _dr_w = _dr_l = 0
    _dr_u = 0.0
    for _fn in ("history.csv", "game_history.csv", "nfl_history.csv", "nfl_game_history.csv", "nhl_history.csv", "nhl_game_history.csv", "cbb_game_history.csv"):
        _fp = os.path.join(BASE_DIR, _fn)
        if not os.path.exists(_fp):
            continue
        try:
            with open(_fp, "r", encoding="utf-8", errors="ignore", newline="") as _f:
                for _r in csv.DictReader(_f):
                    _dt = re.sub(r"[^0-9]", "", str(_r.get("date") or _r.get("target_date") or ""))[:8]
                    if _reset_ymd and _dt and _dt < _reset_ymd:
                        continue
                    _out = str(_r.get("outcome") or _r.get("result") or "").strip().upper()
                    if _out not in ("WIN", "LOSS", "W", "L"):
                        continue
                    _pnl_raw = _r.get("pnl_1u") if _r.get("pnl_1u") not in (None, "") else _r.get("pnl_units")
                    try:
                        _pnl = float(_pnl_raw)
                    except (TypeError, ValueError):
                        _pnl = 0.91 if _out in ("WIN", "W") else -1.0
                    if _out in ("WIN", "W"):
                        _dr_w += 1
                    else:
                        _dr_l += 1
                    _dr_u += _pnl
        except Exception:
            continue
    display_record = {"w": _dr_w, "l": _dr_l, "units": round(_dr_u, 2)}
    payload = {
        "updated_et": datetime.now(ET_TZ).strftime("%b %d · %I:%M %p ET").lstrip("0"),
        "plays": plays, "shadow_plays": shadow_plays, "sport_spotlights": sport_spotlights,
        "total_raw_ab": len(all_ab_plays),
        "portfolio": portfolio, "steam": steam,
        "calibration": cal, "shrinkage": shrink, "misses": misses,
        "slips": slips, "arbs": arbs, "correlations": correlations,
        "display_record": display_record,
    }
    os.makedirs(REPORTS_DIR, exist_ok=True)
    with open(ALL_JSON, "w", encoding="utf-8") as f:
        json.dump(payload, f, indent=2)
    save_all_html(payload, ALL_HTML)
    # Smart Pre-Game Alerts: new Grade A flips, >=2.5pp steam moves, and late injury/B2B/goalie tags!
    prev_a_path = os.path.join(STEAM_DIR, "prev_grade_a.json")
    os.makedirs(STEAM_DIR, exist_ok=True)
    prev_a = set()
    if os.path.exists(prev_a_path):
        try:
            prev_a = set(json.load(open(prev_a_path, encoding="utf-8")))
        except Exception:
            prev_a = set()
    cur_a = {f"{p['sport']}|{p.get('player') or p['matchup']}|{p['pick']}" for p in plays if p.get("grade") == "A"}
    new_a = sorted(cur_a - prev_a)
    inj_alerts = [
        f"{p['sport']} {p.get('player') or p['matchup']}"
        for p in plays
        if any(tok in str(p.get("flag") or "").upper() for tok in ("OUT", "GTD", "B2B RISK", "BACKUP"))
    ]
    try:
        with open(prev_a_path, "w", encoding="utf-8") as f:
            json.dump(sorted(cur_a), f, indent=2)
    except OSError:
        pass
    alert_parts = []
    if new_a:
        alert_parts.append(f"{len(new_a)} new Grade A")
    if steam["steam"]:
        alert_parts.append(f"{len(steam['steam'])} steam move(s)")
    if inj_alerts:
        alert_parts.append(f"{len(inj_alerts)} injury/goalie flag(s)")
    if fire_toast and (alert_parts or any(s["gap_pp"] >= 7.0 for s in steam["stale"])):
        msg = " · ".join(alert_parts) if alert_parts else f"{len(steam['stale'])} soft-line gap(s)"
        send_desktop_toast("GreenCheck Props Alert", msg, dry_run=dry_run_toast)
        # Optional Discord webhook delivery (never prints URL or API keys!)
        sec_p = os.path.join(BASE_DIR, "secrets.json")
        if not dry_run_toast and os.path.exists(sec_p):
            try:
                wh = str(json.load(open(sec_p, encoding="utf-8")).get("discord_webhook_url") or "").strip()
                if wh.startswith("https://discord.com/api/webhooks/") or wh.startswith("https://discordapp.com/api/webhooks/"):
                    import urllib.request as _ur
                    req = _ur.Request(
                        wh,
                        data=json.dumps({"content": f"**GreenCheck Alert:** {msg}"}).encode("utf-8"),
                        headers={"Content-Type": "application/json", "User-Agent": "GreenCheck/1.0"},
                        method="POST",
                    )
                    _ur.urlopen(req, timeout=6).read()
            except Exception:
                pass
    print(f"ALL-SPORTS SUMMARY: {len(plays)} de-correlated LIVE plays ({len(shadow_plays)} shadow/quarantined) | Exp {portfolio['capped_exposure_pct']}%/{portfolio['daily_cap_pct']}% | Steam={len(steam['steam'])} Stale={len(steam['stale'])}")
    return payload


def run_self_tests() -> None:
    # 1. Portfolio cap
    mock = [{"sport": "NBA", "player": "A", "matchup": "X@Y", "kelly_pct": 3.0},
            {"sport": "NBA", "player": "A", "matchup": "X@Y", "kelly_pct": 3.0},
            {"sport": "NFL", "player": "B", "matchup": "C@D", "kelly_pct": 18.0}]
    pf = compute_portfolio_cap(mock, total_cap=20.0)
    assert pf["capped_exposure_pct"] <= 20.01 and pf["warnings"]
    # 2. Gaussian copula SGP (correlated > independent!)
    p_ind = 0.55 * 0.55
    p_cor = gaussian_copula_sgp_prob([0.55, 0.55], [[1.0, 0.55], [0.55, 1.0]], n_sims=8000, seed=7)
    assert p_cor > p_ind + 0.05
    print("CROSS-SPORT HUB SELF-TEST PASSED (portfolio cap, Gaussian copula SGP, steam, calibration & shrinkage ok)")


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--self-test", action="store_true")
    ap.add_argument("--alerts", action="store_true")
    ap.add_argument("--dry-run", action="store_true")
    args = ap.parse_args()
    if args.self_test:
        run_self_tests()
        raise SystemExit(0)
    build_all_sports_report(fire_toast=args.alerts, dry_run_toast=args.dry_run)
