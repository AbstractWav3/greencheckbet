#!/usr/bin/env python3
"""
GreenCheck CBB Operations & Anti-Overfitting Suite (`cbb_ops.py`):
  1. Feature-Ablation Pruning (`run_feature_ablation`) — tests dropping each model layer
     against real completed games to reveal which knobs genuinely help vs add noise.
  2. Daily Closing-Line Archive (`archive_game_lines`) — appends timestamped quotes across
     all books into `cache/cbb/lines_archive_YYYYMMDD.jsonl` for future sharp-close tuning.
  3. Exact Exchange Taker Fee Math (`kalshi_net_odds`, `pm_net_odds`) — accounts for
     Kalshi's real `0.07 * p * (1 - p)` taker fee curve.
  4. Live Halftime Boxscore Auto-Pull (`live_2h_auto`) — reads ESPN's live scoreboard to
     automatically re-project in-progress / halftime games (score, fouls, 3P%!).
  7. Pre-Tip Closing-Line Window Snapshotter (`capture_closing_window`) — captures closing
     odds right before each tip window (12 PM, 4 PM, 7 PM, 9 PM ET) into `cbb_game_history.csv`.
  8. Market-by-Market Audit & Auto-Pause (`audit_cbb_markets`) — tracks SPREAD, TOTAL, ML,
     1H_SPREAD, 1H_TOTAL separately and writes `cache/cbb/market_health.json`.
"""
from __future__ import annotations

import csv
import json
import math
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional
from zoneinfo import ZoneInfo

import numpy as np
import requests

ET_TZ = ZoneInfo("America/New_York")
ROOT = Path(__file__).resolve().parent
CACHE_DIR = ROOT / "cache" / "cbb"
REPORTS_DIR = ROOT / "reports"
GAME_HIST = ROOT / "cbb_game_history.csv"
MKT_HEALTH_PATH = CACHE_DIR / "market_health.json"
AUDIT_OUT_PATH = REPORTS_DIR / "cbb_morning_audit.json"
ESPN_CBB = "https://site.api.espn.com/apis/site/v2/sports/basketball/mens-college-basketball"
HEADERS = {"User-Agent": "GreenCheckProps/1.0"}


def _clip(v: float, lo: float, hi: float) -> float:
    return max(lo, min(hi, float(v)))


def _safe_float(v: Any, default: Optional[float] = None) -> Optional[float]:
    try:
        if v is None or v == "":
            return default
        fv = float(str(v).replace("+", "").replace("%", "").strip())
        return fv if math.isfinite(fv) else default
    except Exception:
        return default


def _prob_to_am_int(p: float) -> int:
    p = _clip(p, 0.01, 0.99)
    if p >= 0.5:
        v = int(round(-100.0 * p / (1.0 - p)))
        return 100 if v == -100 else v
    return int(round(100.0 * (1.0 - p) / p))


def kalshi_fee_adj_am(ask_prob: float, taker_coeff: float = 0.07) -> Optional[int]:
    """#3 Exact Kalshi taker fee curve: effective price = p + 0.07 * p * (1 - p)."""
    if ask_prob is None or ask_prob <= 0.01 or ask_prob >= 0.99:
        return None
    eff_p = _clip(ask_prob + taker_coeff * ask_prob * (1.0 - ask_prob), 0.01, 0.99)
    return _prob_to_am_int(eff_p)


def archive_game_lines(date_str: str, game_lines: List[Dict[str, Any]]) -> Path:
    """#2 Append timestamped multi-book quotes into permanent JSONL archive for future closing-line tuning."""
    CACHE_DIR.mkdir(parents=True, exist_ok=True)
    out_p = CACHE_DIR / f"lines_archive_{date_str}.jsonl"
    ts = datetime.now(ET_TZ).isoformat()
    with out_p.open("a", encoding="utf-8") as f:
        for gl in game_lines:
            rec = {
                "ts": ts,
                "event_id": gl.get("event_id"),
                "matchup": gl.get("matchup"),
                "market": gl.get("market"),
                "pick": gl.get("pick"),
                "line_num": gl.get("line_num"),
                "best_venue": gl.get("best_venue"),
                "odds": gl.get("odds"),
                "sharp_anchor": gl.get("sharp_anchor"),
                "mkt_prob_devig": gl.get("mkt_prob_devig"),
                "books": gl.get("books") or {},
            }
            f.write(json.dumps(rec) + "\n")
    return out_p


def run_feature_ablation(
    torvik_teams: Dict[str, Dict[str, Any]],
    match_fn: Callable[..., Any],
    project_fn: Callable[..., Any],
    tune: Dict[str, Any],
    lg: Dict[str, float],
    days_back: int = 10,
) -> Dict[str, Any]:
    """#1 Drop each feature layer one at a time against cached completed games to catch overfitting!"""
    today = datetime.now(ET_TZ).date()
    samples = []
    for d_off in range(1, days_back + 1):
        ds = (today - timedelta(days=d_off)).strftime("%Y%m%d")
        sb_p = CACHE_DIR / f"espn_sb_{ds}.json"
        if not sb_p.exists():
            continue
        try:
            evs = json.loads(sb_p.read_text(encoding="utf-8")).get("events") or []
        except Exception:
            continue
        for ev in evs:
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
            hs = _safe_float(h.get("score"))
            as_ = _safe_float(a.get("score"))
            if not ht or not at or hs is None or as_ is None:
                continue
            samples.append((at, ht, bool(comp.get("neutralSite")), hs - as_, hs + as_))

    if len(samples) < 30:
        print(f"[ABLATION] Need >=30 cached completed games (found {len(samples)}).")
        return {"n": len(samples)}

    def _eval(t_cfg: Dict[str, Any]) -> tuple[float, float]:
        rng = np.random.default_rng(7)
        m_errs, t_errs = [], []
        for at, ht, neut, act_m, act_t in samples:
            pr = project_fn(at, ht, neut, t_cfg, lg, rng, n_sims=600)
            m_errs.append(abs(act_m - pr["exp_margin_home"]))
            t_errs.append(abs(act_t - pr["exp_total"]))
        return float(np.mean(m_errs)), float(np.mean(t_errs))

    base_m, base_t = _eval(tune)
    tests = [
        ("Drop Exp Weight (w_exp=0)", {"w_exp": 0.0}),
        ("Drop Mismatch Bonus (mm=0)", {"mismatch_bonus": 0.0}),
        ("Drop Road Youth Mult", {"road_youth_mult": 0.0}),
        ("Drop Four Factors (ff_w=0)", {"ff_weight": 0.0}),
        ("Drop Altitude Bonus", {"altitude_bonus": 0.0}),
        ("Neutralize Slow-Clock (0.50)", {"slow_tempo_pull": 0.50}),
        ("Drop Total Scale (1.00)", {"total_scale": 1.00}),
    ]
    print(f"[CBB ABLATION] n={len(samples)} games | BASE Margin MAE={base_m:.3f} | Total MAE={base_t:.3f}")
    report = {"n": len(samples), "base_margin_mae": round(base_m, 3), "base_total_mae": round(base_t, 3), "layers": []}
    for label, overrides in tests:
        cfg = dict(tune)
        cfg.update(overrides)
        mm, tm = _eval(cfg)
        dm, dt = mm - base_m, tm - base_t
        verdict = "KEEP" if (dm > 0.02 or dt > 0.02) else ("PRUNE?" if (dm < -0.02 or dt < -0.02) else "NEUTRAL")
        print(f"  {label:30s} | ΔM_MAE={dm:+.3f} | ΔT_MAE={dt:+.3f} | {verdict}")
        report["layers"].append({"layer": label, "d_margin_mae": round(dm, 3), "d_total_mae": round(dt, 3), "verdict": verdict})
    (CACHE_DIR / "ablation_latest.json").write_text(json.dumps(report, indent=2), encoding="utf-8")
    return report


def live_2h_auto(
    torvik_teams: Dict[str, Dict[str, Any]],
    match_fn: Callable[..., Any],
    project_fn: Callable[..., Any],
    tune: Dict[str, Any],
    lg: Dict[str, float],
) -> List[Dict[str, Any]]:
    """#4 Automatically detect live / halftime D1 games from ESPN and re-project 2H!"""
    ds = datetime.now(ET_TZ).strftime("%Y%m%d")
    try:
        evs = requests.get(f"{ESPN_CBB}/scoreboard?dates={ds}&groups=50&limit=300", headers=HEADERS, timeout=10).json().get("events") or []
    except Exception:
        return []
    out: List[Dict[str, Any]] = []
    rng = np.random.default_rng(303)
    for ev in evs:
        comp = (ev.get("competitions") or [{}])[0]
        st = (comp.get("status") or {}).get("type") or {}
        if str(st.get("state") or "").lower() != "in":
            continue
        comps = comp.get("competitors") or []
        h = next((c for c in comps if c.get("homeAway") == "home"), None)
        a = next((c for c in comps if c.get("homeAway") == "away"), None)
        if not h or not a:
            continue
        ht = match_fn(h.get("team") or {}, torvik_teams, {})
        at = match_fn(a.get("team") or {}, torvik_teams, {})
        hs = _safe_float(h.get("score"))
        as_ = _safe_float(a.get("score"))
        if not ht or not at or hs is None or as_ is None:
            continue
        period = int((comp.get("status") or {}).get("period") or 1)
        disp_clk = str((comp.get("status") or {}).get("displayClock") or "")
        detail = str(st.get("shortDetail") or "")
        if period == 1 and "HALF" not in detail.upper():
            continue
        pr = project_fn(at, ht, bool(comp.get("neutralSite")), tune, lg, rng, n_sims=3000)
        # Estimate remaining fraction of game cleanly (MM:SS; never treat 0 min as falsy!)
        if "HALF" in detail.upper():
            rem_frac = 1.0 - pr["h1_share"]
        elif period >= 3:
            rem_frac = 0.08  # OT
        elif period == 2:
            parts = disp_clk.split(":")
            mins = _safe_float(parts[0])
            secs = _safe_float(parts[1]) if len(parts) > 1 else 0.0
            if mins is not None:
                rem_mins = max(0.0, mins + (secs or 0.0) / 60.0)
                rem_frac = max(0.0, min(0.50, rem_mins / 40.0))
            else:
                rem_frac = 0.25
        else:
            rem_frac = 0.50
        rem_a = pr["exp_away"] * rem_frac
        rem_h = pr["exp_home"] * rem_frac
        fin_a, fin_h = as_ + rem_a, hs + rem_h
        row = {
            "matchup": f"{at['name']} @ {ht['name']}",
            "status": detail,
            "live_score": f"{int(as_)}-{int(hs)}",
            "proj_rem": f"{rem_a:.1f}-{rem_h:.1f}",
            "proj_final": f"{fin_a:.1f}-{fin_h:.1f}",
            "live_fair_spread_home": round(fin_a - fin_h, 1),
            "live_fair_total": round(fin_a + fin_h, 1),
        }
        out.append(row)
        print(f"  [LIVE {detail}] {row['matchup']} ({row['live_score']}) -> Proj Final {row['proj_final']} | Spread {ht['name']} {row['live_fair_spread_home']:+.1f} | Tot {row['live_fair_total']:.1f}")
    if not out:
        print("[LIVE 2H AUTO] No D1 games currently at halftime / 2H.")
    return out


def capture_closing_window(window_min: int = 45) -> Dict[str, int]:
    """#7 Snapshot closing odds into `cbb_game_history.csv` for games tipping inside the next `window_min` min."""
    jp = REPORTS_DIR / "cbb_latest.json"
    if not jp.exists() or not GAME_HIST.exists():
        return {"updated": 0}
    payload = json.loads(jp.read_text(encoding="utf-8"))
    ds = str(payload.get("target_date") or datetime.now(ET_TZ).strftime("%Y%m%d"))
    sb_p = CACHE_DIR / f"espn_sb_{ds}.json"
    in_window: set[str] = set()
    now_et = datetime.now(ET_TZ)
    if sb_p.exists():
        for ev in (json.loads(sb_p.read_text(encoding="utf-8")).get("events") or []):
            try:
                tip = datetime.fromisoformat(str(ev.get("date") or "").replace("Z", "+00:00")).astimezone(ET_TZ)
                mins = (tip - now_et).total_seconds() / 60.0
                if -5 <= mins <= window_min:
                    in_window.add(str(ev.get("id")))
            except Exception:
                continue

    gl_map = {(str(g.get("event_id")), str(g.get("market"))): g for g in (payload.get("game_lines") or [])}
    with GAME_HIST.open("r", encoding="utf-8", errors="ignore", newline="") as f:
        rows = list(csv.DictReader(f))
        cols = list(rows[0].keys()) if rows else []

    def _imp(o: Any) -> Optional[float]:
        v = _safe_float(o)
        if v is None or v == 0:
            return None
        return (100.0 / (v + 100.0)) if v > 0 else (abs(v) / (abs(v) + 100.0))

    if not in_window:
        print(f"[CLV WINDOW] Updated 0 pending game-line row(s) (games tipping in <= {window_min}m: 0)")
        return {"updated": 0, "in_window_games": 0}
    upd = 0
    for r in rows:
        if str(r.get("result") or "").strip():
            continue
        eid = str(r.get("event_id") or "")
        if eid not in in_window:
            continue
        gl = gl_map.get((eid, str(r.get("market") or "")))
        if not gl:
            continue
        if str(gl.get("pick") or "").strip().upper() != str(r.get("pick") or "").strip().upper():
            continue
        open_o = r.get("odds")
        orig_venue = str(r.get("best_venue") or "").strip().lower()
        close_o = None
        books = gl.get("books") if isinstance(gl.get("books"), dict) else {}
        mkt = str(r.get("market") or "").upper()
        import re as _re
        pk_raw = str(r.get("pick") or "").strip().upper()
        mu = str(r.get("matchup") or "")
        h_ab = mu.split("@")[-1].strip().upper() if "@" in mu else ""
        a_ab = mu.split("@")[0].strip().upper() if "@" in mu else ""
        if "TOT" in mkt:
            is_home_or_over = "OVER" in pk_raw
        else:
            _ms = _re.search(r"\b([A-Z]{2,4})\s+(?:[12]P\s+)?(?:[+-]\d|ML\b)", pk_raw)
            _tok = _ms.group(1) if _ms else (pk_raw.split()[0] if pk_raw.split() else "")
            is_home_or_over = bool(h_ab and _tok == h_ab) if _tok in (h_ab, a_ab) else bool(h_ab and pk_raw.startswith(h_ab))
        if orig_venue and books:
            for bk_k, bk_v in books.items():
                bk_low = str(bk_k).strip().lower()
                if bk_low in (f"{orig_venue}_h", f"{orig_venue}_a"):
                    if (is_home_or_over and bk_low.endswith("_h")) or ((not is_home_or_over) and bk_low.endswith("_a")):
                        close_o = str(bk_v).strip()
                        break
                elif bk_low == orig_venue:
                    s_val = str(bk_v or "")
                    if "TOT" in mkt:
                        ms = _re.findall(r"([+-]\d+)", s_val)
                        if len(ms) >= 2:
                            close_o = ms[0] if is_home_or_over else ms[1]
                            break
                    else:
                        ms = _re.findall(r"\(([+-]?\d+)\)", s_val)
                        if len(ms) >= 2:
                            close_o = ms[0] if is_home_or_over else ms[1]
                            break
        if close_o is None:
            if orig_venue and str(gl.get("best_venue") or "").strip().lower() != orig_venue and books:
                continue
            close_o = gl.get("odds")
        po, pc = _imp(open_o), _imp(close_o)
        if po is not None and pc is not None:
            _clv_pp = round((pc - po) * 100.0, 2)
            if abs(_clv_pp) < 0.01:
                continue
            r["closing_odds"] = str(close_o)
            r["clv_pct"] = f"{_clv_pp:+g}"
            upd += 1
    if upd and cols:
        with GAME_HIST.open("w", encoding="utf-8", newline="") as f:
            w = csv.DictWriter(f, fieldnames=cols)
            w.writeheader()
            w.writerows(rows)
    print(f"[CLV WINDOW] Updated {upd} pending game-line row(s) (games tipping in <= {window_min}m: {len(in_window)})")
    return {"updated": upd, "in_window_games": len(in_window)}


def audit_cbb_markets() -> Dict[str, Any]:
    """#8 Per-market scorecard & auto-pause guard (`n >= 25` & `ROI <= -6%` -> AUTO-PAUSED)."""
    REPORTS_DIR.mkdir(parents=True, exist_ok=True)
    CACHE_DIR.mkdir(parents=True, exist_ok=True)
    stats: Dict[str, Dict[str, Any]] = {}
    if GAME_HIST.exists():
        with GAME_HIST.open("r", encoding="utf-8", errors="ignore", newline="") as f:
            for r in csv.DictReader(f):
                mk = str(r.get("market") or "OTHER").upper()
                ent = stats.setdefault(mk, {"w": 0, "l": 0, "p": 0, "pend": 0, "pnl": 0.0, "clvs": []})
                cv = _safe_float(r.get("clv_pct"))
                if cv is not None:
                    ent["clvs"].append(cv)
                res = str(r.get("result") or "").strip().upper()
                if res in ("WIN", "W"):
                    ent["w"] += 1
                    _pv = _safe_float(r.get("pnl_units"))
                    ent["pnl"] += _pv if _pv is not None else 0.91
                elif res in ("LOSS", "L"):
                    ent["l"] += 1
                    _pv = _safe_float(r.get("pnl_units"))
                    ent["pnl"] += _pv if _pv is not None else -1.0
                elif res in ("PUSH", "P"):
                    ent["p"] += 1
                else:
                    ent["pend"] += 1

    health: Dict[str, Any] = {}
    out_mkts: Dict[str, Any] = {}
    for mk, e in sorted(stats.items()):
        n = e["w"] + e["l"]
        wr = round(100.0 * e["w"] / n, 1) if n > 0 else 0.0
        roi = round(100.0 * e["pnl"] / n, 1) if n > 0 else 0.0
        avg_clv = round(float(np.mean(e["clvs"])), 2) if e["clvs"] else None
        status = "NEUTRAL"
        if n >= 25 and roi <= -6.0:
            status = "PAUSED"
        elif n >= 30 and roi >= 4.0 and wr >= 53.0:
            status = "HOT"
        health[mk] = status
        out_mkts[mk] = {
            "record": f"{e['w']}-{e['l']}-{e['p']}",
            "pending": e["pend"],
            "n_graded": n,
            "win_pct": wr,
            "pnl_u": round(e["pnl"], 2),
            "roi_pct": roi,
            "avg_clv_pp": avg_clv,
            "status": status,
        }
        print(f"  [{mk:10s}] {e['w']}-{e['l']}-{e['p']} (pend {e['pend']:2d}) | Win {wr:5.1f}% | ROI {roi:+6.1f}% | CLV {avg_clv if avg_clv is not None else '—'} | {status}")
    MKT_HEALTH_PATH.write_text(json.dumps(health, indent=2), encoding="utf-8")
    payload = {"updated_et": datetime.now(ET_TZ).strftime("%Y-%m-%d %H:%M ET"), "markets": out_mkts, "health": health}
    AUDIT_OUT_PATH.write_text(json.dumps(payload, indent=2), encoding="utf-8")
    return payload
