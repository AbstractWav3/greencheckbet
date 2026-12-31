"""Unified 3-Sport GreenCheck HUD Renderer (NBA = Wolves, NFL = Bills, NHL = Sabres).

Renders ONE exact identical layout, navigation bar, KPI row, filter bar, Game Cards,
Top 5 Props, Props Table, HOF / Fade, Record, and collapsible-math Drawer for ALL 3 sports.
The ONLY differences are team colors/theme and sport-specific markets.

Zero model math changed, zero Odds API credits spent.
"""
from __future__ import annotations

import csv
import glob
import json
import re
from datetime import datetime
from pathlib import Path
from typing import Any, Dict, List, Tuple


def _fmt_updated_et(raw: str) -> str:
    s = str(raw or "").strip()
    if not s:
        return "Live"
    if "T" in s and len(s) >= 16:
        try:
            dt = datetime.fromisoformat(s.replace("Z", "+00:00"))
            h12 = dt.strftime("%I").lstrip("0") or "12"
            return f"{dt.strftime('%b')} {dt.day} · {h12}:{dt.strftime('%M %p')} ET"
        except Exception:
            pass
    return s

from sniper_gate import annotate_game_lines_with_sniper, annotate_props_with_sniper

ROOT = Path(__file__).resolve().parent
REPORTS = ROOT / "reports"
CACHE = ROOT / "cache"

THEMES: Dict[str, Dict[str, str]] = {
    "NBA": {
        "edition": "WOLVES EDITION",
        "logo": "https://a.espncdn.com/i/teamlogos/nba/500/min.png",
        "logo_tpl": "https://a.espncdn.com/i/teamlogos/nba/500/{abbr}.png",
        "fav_abbr": "MIN",
        "bg": "#040B16",
        "card": "rgba(10, 24, 46, 0.93)",
        "border": "rgba(35, 97, 146, 0.40)",
        "border_hi": "rgba(120, 190, 32, 0.55)",
        "accent": "#78BE20",
        "accent2": "#236192",
        "accent_text": "#A6EC48",
        "grad_top": "linear-gradient(90deg, #0C2340 0%, #78BE20 50%, #236192 100%)",
        "bg_rad": "radial-gradient(900px 420px at 8% -6%, rgba(120,190,32,.18), transparent 58%), radial-gradient(900px 420px at 92% -4%, rgba(35,97,146,.32), transparent 60%)",
        "btn_grad": "linear-gradient(135deg, #78BE20, #236192)",
    },
    "NFL": {
        "edition": "BILLS MAFIA",
        "logo": "https://a.espncdn.com/i/teamlogos/nfl/500/buf.png",
        "logo_tpl": "https://a.espncdn.com/i/teamlogos/nfl/500/{abbr}.png",
        "fav_abbr": "BUF",
        "bg": "#040915",
        "card": "rgba(10, 19, 38, 0.93)",
        "border": "rgba(96, 144, 224, 0.28)",
        "border_hi": "rgba(198, 12, 48, 0.52)",
        "accent": "#4F95FF",
        "accent2": "#C60C30",
        "accent_text": "#93C5FD",
        "grad_top": "linear-gradient(90deg, #00338D 0%, #FFFFFF 50%, #C60C30 100%)",
        "bg_rad": "radial-gradient(900px 420px at 8% -6%, rgba(0,51,141,.46), transparent 60%), radial-gradient(820px 420px at 92% -4%, rgba(198,12,48,.22), transparent 60%)",
        "btn_grad": "linear-gradient(135deg, #00338D, #C60C30)",
    },
    "NHL": {
        "edition": "SABRES EDITION",
        "logo": "https://a.espncdn.com/i/teamlogos/nhl/500/buf.png",
        "logo_tpl": "https://a.espncdn.com/i/teamlogos/nhl/500/{abbr}.png",
        "fav_abbr": "BUF",
        "bg": "#040A18",
        "card": "rgba(8, 22, 52, 0.93)",
        "border": "rgba(255, 184, 28, 0.24)",
        "border_hi": "rgba(255, 184, 28, 0.55)",
        "accent": "#FFB81C",
        "accent2": "#003087",
        "accent_text": "#FFD166",
        "grad_top": "linear-gradient(90deg, #003087 0%, #FFB81C 50%, #003087 100%)",
        "bg_rad": "radial-gradient(900px 420px at 8% -6%, rgba(0,48,135,.48), transparent 60%), radial-gradient(820px 420px at 92% -4%, rgba(255,184,28,.16), transparent 60%)",
        "btn_grad": "linear-gradient(135deg, #003087, #FFB81C)",
    },
    "CBB": {
        "edition": "HUSKIES EDITION",
        "logo": "https://a.espncdn.com/i/teamlogos/ncaa/500/41.png",
        "logo_tpl": "https://a.espncdn.com/i/teamlogos/ncaa/500/{abbr}.png",
        "fav_abbr": "CONN",
        "bg": "#030712",
        "card": "rgba(6, 15, 38, 0.94)",
        "border": "rgba(162, 170, 173, 0.26)",
        "border_hi": "rgba(228, 0, 43, 0.58)",
        "accent": "#E4002B",
        "accent2": "#000E2F",
        "accent_text": "#FFFFFF",
        "grad_top": "linear-gradient(90deg, #000E2F 0%, #FFFFFF 48%, #E4002B 100%)",
        "bg_rad": "radial-gradient(900px 420px at 8% -6%, rgba(0,14,47,.62), transparent 60%), radial-gradient(820px 420px at 92% -4%, rgba(228,0,43,.20), transparent 60%)",
        "btn_grad": "linear-gradient(135deg, #000E2F, #E4002B)",
    },
}

ESPN_LOGO_ALIAS = {"GS": "gs", "NO": "no", "NY": "ny", "SA": "sa", "UTA": "utah", "WSH": "wsh", "LAR": "lar", "TBL": "tb", "NJD": "nj", "SJS": "sj", "LAK": "la"}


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


def _load_record_reset_ymd() -> str:
    cfg_p = ROOT / "record_config.json"
    if not cfg_p.exists():
        return ""
    try:
        return re.sub(r"[^0-9]", "", str(json.loads(cfg_p.read_text(encoding="utf-8-sig")).get("reset_date_ymd") or ""))[:8]
    except Exception:
        return ""


def _read_csv_record(filenames: List[str]) -> Dict[str, Any]:
    rows: List[Tuple[str, int, float]] = []
    clvs: List[float] = []
    reset_ymd = _load_record_reset_ymd()
    for fn in filenames:
        p = ROOT / fn
        if not p.exists():
            continue
        try:
            with p.open("r", encoding="utf-8", errors="ignore", newline="") as f:
                for r in csv.DictReader(f):
                    dt = str(r.get("date") or r.get("target_date") or "")
                    dt_ymd = re.sub(r"[^0-9]", "", dt)[:8]
                    if reset_ymd and dt_ymd and dt_ymd < reset_ymd:
                        continue
                    cv_s = str(r.get("clv_pct") if r.get("clv_pct") not in (None, "") else (r.get("clv_pp") or "")).strip().replace("+", "")
                    if cv_s:
                        try:
                            fv = float(cv_s)
                            if fv == fv and abs(fv) < 50.0:
                                clvs.append(fv)
                        except ValueError:
                            pass
                    out = str(r.get("outcome") or r.get("result") or "").strip().upper()
                    if out not in ("WIN", "LOSS", "PUSH", "W", "L", "P"):
                        continue
                    try:
                        odds = float(str(r.get("odds") or r.get("price") or "-110").replace("+", ""))
                    except ValueError:
                        odds = -110.0
                    logged_pnl = _safe_float(r.get("pnl_1u") if r.get("pnl_1u") not in (None, "") else r.get("pnl_units"))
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
    rows.sort(key=lambda x: (re.sub(r"[^0-9]", "", str(x[0]))[:8] or str(x[0])))
    w = sum(1 for _, o, _ in rows if o == 1)
    l = sum(1 for _, o, _ in rows if o == -1)
    p = sum(1 for _, o, _ in rows if o == 0)
    units = round(sum(du for _, _, du in rows), 2)
    curve = [0.0]
    for _, _, du in rows:
        curve.append(round(curve[-1] + du, 2))
    avg_clv = round(sum(clvs) / len(clvs), 2) if clvs else None
    return {"w": w, "l": l, "p": p, "units": units, "curve": curve, "avg_clv": avg_clv, "clv_n": len(clvs)}


def _norm_recap_date(raw: Any) -> str:
    s = str(raw or "").strip()
    digits = "".join(ch for ch in s if ch.isdigit())
    if len(digits) >= 8:
        return f"{digits[:4]}-{digits[4:6]}-{digits[6:8]}"
    return s


def _safe_float(v: Any, default: Optional[float] = None) -> Optional[float]:
    try:
        s = str(v if v is not None else "").strip().replace("+", "")
        if not s:
            return default
        fv = float(s)
        return fv if (fv == fv and abs(fv) != float("inf")) else default
    except Exception:
        return default


def _read_daily_recap(prop_csv: str, game_csv: str, sport: str) -> Dict[str, Any]:
    """Load all graded Player Props + Game Lines grouped by YYYY-MM-DD for the Daily Recap tab."""
    entries: List[Dict[str, Any]] = []
    seen: set = set()
    for kind, fn in (("PROP", prop_csv), ("GAME", game_csv)):
        p = ROOT / fn
        if not p.exists():
            continue
        try:
            with p.open("r", encoding="utf-8", errors="ignore", newline="") as f:
                for r in csv.DictReader(f):
                    out = str(r.get("outcome") or r.get("result") or "").strip().upper()
                    if out in ("WIN", "W"):
                        res = "WIN"
                    elif out in ("LOSS", "L"):
                        res = "LOSS"
                    elif out in ("PUSH", "P"):
                        res = "PUSH"
                    else:
                        continue
                    dt = _norm_recap_date(r.get("date") or r.get("target_date"))
                    if not dt:
                        continue
                    odds = _safe_float(r.get("odds") or r.get("price"), -110.0) or -110.0
                    pnl = _safe_float(r.get("pnl_1u") if r.get("pnl_1u") not in (None, "") else r.get("pnl_units"))
                    if pnl is None:
                        pnl = ((odds / 100.0) if odds > 0 else (100.0 / max(abs(odds), 1.0))) if res == "WIN" else (-1.0 if res == "LOSS" else 0.0)
                    mkt = str(r.get("market") or "").replace("_", " ").upper()
                    wp = _safe_float(r.get("win_prob_pct"))
                    if wp is None:
                        wp_raw = _safe_float(r.get("win_prob"))
                        wp = (wp_raw * 100.0 if (wp_raw is not None and wp_raw <= 1.0) else wp_raw)
                    grade = str(r.get("grade") or "").strip().upper() or "—"
                    if kind == "PROP":
                        player = str(r.get("player") or "").strip()
                        side = str(r.get("side") or "").strip().upper()
                        line = _safe_float(r.get("line"))
                        proj = _safe_float(r.get("proj"))
                        actual = _safe_float(r.get("actual"))
                        pick_txt = f"{side} {line:g} {mkt}" if line is not None else f"{side} {mkt}"
                        label = player or str(r.get("matchup") or "")
                        sub = str(r.get("matchup") or r.get("team") or "")
                        dedup_k = (dt, kind, label.lower(), mkt, side, line)
                    else:
                        label = str(r.get("matchup") or "").strip()
                        pick_txt = str(r.get("pick") or mkt).strip()
                        side = "OVER" if "over" in pick_txt.lower() else ("UNDER" if "under" in pick_txt.lower() else "")
                        line = _safe_float(r.get("line_num"))
                        if "TOT" in mkt:
                            proj_raw = r.get("proj_total") or r.get("proj")
                        elif "SPR" in mkt:
                            proj_raw = r.get("proj_home_spread") or r.get("proj")
                        else:
                            proj_raw = r.get("proj")
                        proj = _safe_float(proj_raw)
                        ah, aa = _safe_float(r.get("actual_home")), _safe_float(r.get("actual_away"))
                        actual = None
                        if ah is not None and aa is not None:
                            if "TOT" in mkt:
                                actual = round(ah + aa, 1)
                            else:
                                # Spread sign: proj_home_spread is negative for home favored; flip to home margin to match ah - aa
                                if "SPR" in mkt and proj is not None and r.get("proj_home_spread") not in (None, ""):
                                    proj = round(-proj, 1)
                                actual = round(ah - aa, 1)
                        sub = str(r.get("best_venue") or r.get("venue") or "")
                        dedup_k = (dt, kind, label.lower(), mkt, pick_txt.lower())
                    if dedup_k in seen:
                        continue
                    seen.add(dedup_k)
                    miss_gap = None
                    if res == "LOSS" and actual is not None:
                        if kind == "PROP" and line is not None:
                            miss_gap = round(abs(actual - line), 2)
                        elif proj is not None:
                            miss_gap = round(abs(actual - proj), 2)
                    proj_err = round(actual - proj, 2) if (actual is not None and proj is not None and kind == "PROP") else None
                    entries.append({
                        "date": dt,
                        "kind": kind,
                        "label": label,
                        "sub": sub,
                        "market": mkt,
                        "side": side,
                        "pick": pick_txt,
                        "odds": round(odds),
                        "proj": round(proj, 1) if proj is not None else None,
                        "actual": round(actual, 1) if actual is not None else None,
                        "miss_gap": miss_gap,
                        "proj_err": proj_err,
                        "wp": round(wp, 1) if wp is not None else None,
                        "grade": grade,
                        "result": res,
                        "pnl": round(float(pnl), 2),
                    })
        except Exception:
            continue
    dates = sorted({e["date"] for e in entries}, reverse=True)
    return {"sport": sport, "dates": dates, "entries": entries}


def _load_json(path: Path) -> Dict[str, Any]:
    try:
        return json.loads(path.read_text(encoding="utf-8")) if path.exists() else {}
    except Exception:
        return {}


def _load_sport_payload(sport: str) -> Dict[str, Any]:
    if sport == "NBA":
        cands = sorted(REPORTS.glob("????-??-??.json"), reverse=True)
        raw = next((_load_json(p) for p in cands if _load_json(p).get("props") or _load_json(p).get("game_lines")), {})
        annotate_props_with_sniper(raw.get("props") or [], "NBA")
        hof = _load_json(CACHE / "hof_fade_nba.json")
        rec = _read_csv_record(["history.csv", "game_history.csv"])
        props = []
        for p in (raw.get("props") or []):
            if str(p.get("market") or "").upper() in ("DD", "TD"):
                continue
            aid = str(p.get("athlete_id") or "")
            side = str(p.get("side") or "Over").upper()
            bk = _norm_venue(p.get("best_over_book" if side == "OVER" else "best_under_book") or p.get("platform") or "Live")
            _bdg = [b for b in (str(p.get("flag") or ""), str(p.get("form_tag") or "")) if b]
            if p.get("is_sniper"):
                _bdg.insert(0, "SNIPER")
            props.append({
                "player": str(p.get("player") or ""),
                "team": str(p.get("team") or ""),
                "opp": str(p.get("opp") or ""),
                "matchup": str(p.get("matchup") or ""),
                "market": str(p.get("market") or "").upper(),
                "side": side,
                "line": p.get("line"),
                "odds": round(float(p.get("odds") or -110)),
                "venue": bk,
                "proj": round(float(p.get("proj") or 0), 1),
                "win_prob_pct": round(float(p.get("cal_win_prob_pct") or p.get("win_prob_pct") or 50), 1),
                "raw_win_prob_pct": round(float(p.get("win_prob_pct") or 50), 1),
                "cal_win_prob_pct": round(float(p.get("cal_win_prob_pct") or p.get("win_prob_pct") or 50), 1),
                "pick_bucket": str(p.get("pick_bucket") or "SKIP"),
                "no_chase_odds": str(p.get("no_chase_odds") or ""),
                "trap_line": bool(p.get("trap_line")),
                "market_health": str(p.get("market_health") or "NEUTRAL"),
                "edge_pct": round(float(p.get("edge_pct") or 0), 1),
                "grade": str(p.get("grade") or "PASS"),
                "headshot": f"https://a.espncdn.com/i/headshots/nba/players/full/{aid}.png" if aid else "",
                "last10": p.get("l10_vals") or [],
                "badges": _bdg,
                "is_sniper": bool(p.get("is_sniper")),
                "consistency_score": int(p.get("consistency_score") or 0),
                "conviction_score": int(p.get("conviction_score") or 0),
                "research": p.get("research") or {},
                "l10_hit_cnt": int(p.get("l10_hit_cnt") or 0),
                "l10_eval_n": int(p.get("l10_eval_n") or 0),
                "uncertainty_flags": list(p.get("uncertainty_flags") or []),
                "sniper_reason": str(p.get("sniper_reason") or ""),
                "math": [
                    {"k": "Sim 10K +EV%", "v": f"{round(float(p.get('robust_ev_pct') or 0))}%"},
                    {"k": "No-Chase Limit", "v": str(p.get("no_chase_odds") or "—")},
                    {"k": "Fair Odds", "v": str(p.get("fair_odds") or "—")},
                    {"k": "SZN / L10 / L5", "v": f"{p.get('szn_avg','—')} / {p.get('l10_avg','—')} / {p.get('l5_avg','—')}"},
                    {"k": "Blowout Risk", "v": f"{p.get('blowout_risk_pct',0)}%"},
                    {"k": "Rest", "v": str(p.get("rest") or "NORMAL")},
                    {"k": "H2H", "v": str(p.get("h2h_note") or "—")},
                ],
                "waterfall": p.get("waterfall") or [],
            })
        games_map: Dict[str, Dict[str, Any]] = {}
        gl_rows = []
        for g in (raw.get("game_lines") or []):
            mu = str(g.get("matchup") or "")
            ff = g.get("ff") or {}
            money = ff.get("money") or {}
            h1 = ff.get("h1") or {}
            q1 = ff.get("q1") or {}
            row = {
                "matchup": mu,
                "home": str(g.get("home_abbr") or ""),
                "away": str(g.get("away_abbr") or ""),
                "market": str(g.get("market") or ""),
                "pick": str(g.get("pick") or ""),
                "odds": round(float(g.get("odds") or -110)),
                "venue": _norm_venue(g.get("best_venue") or g.get("source") or "Live"),
                "proj": str(g.get("proj_disp") or ""),
                "win_prob_pct": round(float(g.get("win_prob_pct") or 50), 1),
                "edge_pct": round(float(g.get("edge_pct") or 0), 1),
                "grade": str(g.get("grade") or "PASS"),
                "books": g.get("books") or {},
                "liq_adj_edge_pct": round(float(g.get("liq_adj_edge_pct") if g.get("liq_adj_edge_pct") is not None else (g.get("edge_pct") or 0)), 1),
                "raw_win_prob_pct": round(float(g["raw_win_prob_pct"]) if g.get("raw_win_prob_pct") is not None else (float(g["raw_win_prob"]) * 100.0 if g.get("raw_win_prob") is not None else float(g.get("win_prob_pct") or 50)), 1),
                "imp_prob_pct": round(float(g.get("imp_prob_pct") or 50), 1),
                "line_num": g.get("line_num"),
                "stale_quote": bool(g.get("stale_quote")),
                "trap_line": bool(g.get("trap_line")),
                "extreme_spread": bool(g.get("extreme_spread")),
            }
            gl_rows.append(row)
            if mu not in games_map:
                tot_v = float(money.get("ml_vol") or 0) + float(money.get("spread_vol") or 0) + float(money.get("total_vol") or 0)
                chips = []
                if h1.get("total") is not None:
                    chips.append(f"1H {row['home']} {h1.get('home_spread',0):+} · O/U {h1.get('total')}")
                if q1.get("total") is not None:
                    chips.append(f"1Q {q1.get('home_spread',0):+} · {q1.get('total')}")
                math_items = [
                    {"k": "ORtg / DRtg", "v": f"{ff.get('home_ortg','—')} / {ff.get('home_drtg','—')}"},
                    {"k": "Pace", "v": f"{ff.get('home_pace','—')} / {ff.get('away_pace','—')}"},
                    {"k": "Scheme", "v": f"{row['away']} {ff.get('away_scheme','—')} · {row['home']} {ff.get('home_scheme','—')}"},
                    {"k": "3PT Fatigue", "v": str(ff.get("b2b_shoot_drag", 0))},
                    {"k": "OT Prob", "v": f"{g.get('p_ot_pct',0)}%"},
                    {"k": "Injuries", "v": str(ff.get("inj_note") or "None")},
                ]
                games_map[mu] = {
                    "matchup": mu, "home": row["home"], "away": row["away"],
                    "score_a": round(float(g.get("proj_away_pts") or 0)),
                    "score_h": round(float(g.get("proj_home_pts") or 0)),
                    "tip": str(g.get("tip_et") or ""),
                    "sub": f"Pace {g.get('proj_pace','—')} · {g.get('rest_note','')}",
                    "chips": chips,
                    "inj_badges": [],
                    "money_a": money.get("away_pct"),
                    "money_h": money.get("home_pct"),
                    "vol_usd": tot_v,
                    "math": math_items,
                    "waterfall": [],
                }
        annotate_game_lines_with_sniper(gl_rows, "NBA")
        updated = str(raw.get("generated_at_et") or "")
        recap = _read_daily_recap("history.csv", "game_history.csv", "NBA")
        return {"sport": "NBA", "updated": updated, "props": props, "game_lines": gl_rows, "games": list(games_map.values()), "hof_fade": hof, "record": rec, "recap": recap}

    if sport == "NFL":
        raw = _load_json(REPORTS / "nfl_latest.json")
        annotate_props_with_sniper(raw.get("props") or [], "NFL")
        hof = _load_json(CACHE / "hof_fade_nfl.json")
        rec = _read_csv_record(["nfl_history.csv", "nfl_game_history.csv"])
        props = []
        for p in (raw.get("props") or []):
            if str(p.get("market") or "").upper() in ("DD", "TD"):
                continue
            _bdg = [b for b in (str(p.get("role") or ""), str(p.get("vac_tag") or "")) if b]
            if p.get("is_sniper"):
                _bdg.insert(0, "SNIPER")
            props.append({
                "player": str(p.get("player") or ""),
                "team": str(p.get("team") or ""),
                "opp": str(p.get("opp") or ""),
                "matchup": str(p.get("matchup") or ""),
                "market": str(p.get("market") or "").replace("_", " ").upper(),
                "side": str(p.get("side") or "OVER").upper(),
                "line": p.get("line"),
                "odds": round(float(p.get("odds") or -110)),
                "venue": _norm_venue(p.get("venue") or "Kalshi"),
                "proj": round(float(p.get("proj") or 0), 1),
                "win_prob_pct": round(float(p.get("cal_win_prob_pct") or p.get("win_prob_pct") or 50), 1),
                "raw_win_prob_pct": round(float(p.get("win_prob_pct") or 50), 1),
                "cal_win_prob_pct": round(float(p.get("cal_win_prob_pct") or p.get("win_prob_pct") or 50), 1),
                "pick_bucket": str(p.get("pick_bucket") or "SKIP"),
                "no_chase_odds": str(p.get("no_chase_odds") or ""),
                "trap_line": bool(p.get("trap_line")),
                "market_health": str(p.get("market_health") or "NEUTRAL"),
                "edge_pct": round(float(p.get("edge_pct") or 0), 1),
                "grade": str(p.get("grade") or "PASS"),
                "headshot": str(p.get("headshot_url") or ""),
                "last10": p.get("last10") or [],
                "badges": _bdg,
                "is_sniper": bool(p.get("is_sniper")),
                "consistency_score": int(p.get("consistency_score") or 0),
                "conviction_score": int(p.get("conviction_score") or 0),
                "research": p.get("research") or {},
                "l10_hit_cnt": int(p.get("l10_hit_cnt") or 0),
                "l10_eval_n": int(p.get("l10_eval_n") or 0),
                "uncertainty_flags": list(p.get("uncertainty_flags") or []),
                "sniper_reason": str(p.get("sniper_reason") or ""),
                "math": [
                    {"k": "Sim 10K +EV%", "v": f"{round(float(p.get('robust_ev_pct') or 0))}%"},
                    {"k": "No-Chase Limit", "v": str(p.get("no_chase_odds") or "—")},
                    {"k": "Fair Odds", "v": str(p.get("fair_odds") or "—")},
                    {"k": "Games", "v": str(p.get("n_games") or 0)},
                    {"k": "Team Share", "v": f"{p.get('team_share',0)}%"},
                    {"k": str(p.get("opp_def_lbl") or "Opp Def"), "v": f"{p.get('opp_def_mult',1.0)}x"},
                ],
                "waterfall": [],
            })
        games_map = {}
        gl_rows = []
        for g in (raw.get("game_lines") or []):
            mu = str(g.get("matchup") or "")
            wf = g.get("waterfall") or {}
            h1 = g.get("h1") or {}
            row = {
                "matchup": mu, "home": str(g.get("home_abbr") or ""), "away": str(g.get("away_abbr") or ""),
                "market": str(g.get("market") or ""), "pick": str(g.get("pick") or ""),
                "odds": round(float(g.get("odds") or -110)), "venue": _norm_venue(g.get("best_venue") or "Kalshi"),
                "proj": str(g.get("proj_disp") or ""),
                "win_prob_pct": round(float(g.get("win_prob_pct") or 50), 1),
                "edge_pct": round(float(g.get("edge_pct") or 0), 1),
                "grade": str(g.get("grade") or "PASS"),
                "books": g.get("books") or {},
                "liq_adj_edge_pct": round(float(g.get("liq_adj_edge_pct") if g.get("liq_adj_edge_pct") is not None else (g.get("edge_pct") or 0)), 1),
                "raw_win_prob_pct": round(float(g["raw_win_prob_pct"]) if g.get("raw_win_prob_pct") is not None else (float(g["raw_win_prob"]) * 100.0 if g.get("raw_win_prob") is not None else float(g.get("win_prob_pct") or 50)), 1),
                "imp_prob_pct": round(float(g.get("imp_prob_pct") or 50), 1),
                "line_num": g.get("line_num"),
                "stale_quote": bool(g.get("stale_quote")),
                "trap_line": bool(g.get("trap_line")),
                "extreme_spread": bool(g.get("extreme_spread")),
            }
            gl_rows.append(row)
            if mu not in games_map:
                chips = []
                if h1.get("total") is not None:
                    chips.append(f"1H {row['home']} {h1.get('home_spread',0):+} · O/U {h1.get('total')}")
                wf_list = [
                    {"label": "Base SRS+EB", "val": round(float(wf.get("base_margin") or 0), 2)},
                    {"label": "Home Field", "val": round(float(wf.get("hfa") or 0), 2)},
                    {"label": "Special Teams", "val": round(float(wf.get("st") or 0), 2)},
                    {"label": "RZ Regression", "val": round(float(wf.get("rz_reg") or 0), 2)},
                    {"label": "Injuries (All)", "val": round(float(wf.get("inj_margin") or 0), 2)},
                    {"label": "Final Margin", "val": round(float(wf.get("final_margin") or 0), 2)},
                ]
                games_map[mu] = {
                    "matchup": mu, "home": row["home"], "away": row["away"],
                    "score_a": round(float(g.get("proj_away_pts") or 0)),
                    "score_h": round(float(g.get("proj_home_pts") or 0)),
                    "tip": str(g.get("tip_et") or ""),
                    "sub": f"{g.get('venue_name','')} · {g.get('weather','')}",
                    "chips": chips,
                    "inj_badges": list(g.get("inj_badges") or []),
                    "money_a": g.get("away_money_pct"),
                    "money_h": g.get("home_money_pct"),
                    "vol_usd": float(g.get("kalshi_vol_usd") or 0),
                    "math": [
                        {"k": "Key ±3 / ±7", "v": f"{g.get('key3_pct',0)}% / {g.get('key7_pct',0)}%"},
                        {"k": "Key ±10 / ±14", "v": f"{g.get('key10_pct',0)}% / {g.get('key14_pct',0)}%"},
                        {"k": "OT Prob", "v": f"{g.get('ot_pct',0)}%"},
                        {"k": "Weather", "v": str(g.get("weather") or "—")},
                        {"k": "Referee", "v": str(g.get("referee") or "—")},
                        {"k": "TD Fair H/A", "v": f"{g.get('td_fair_home','—')} / {g.get('td_fair_away','—')}"},
                    ],
                    "waterfall": wf_list,
                }
        annotate_game_lines_with_sniper(gl_rows, "NFL")
        updated = str(raw.get("generated_at_et") or "")
        recap = _read_daily_recap("nfl_history.csv", "nfl_game_history.csv", "NFL")
        return {"sport": "NFL", "updated": updated, "props": props, "game_lines": gl_rows, "games": list(games_map.values()), "hof_fade": hof, "record": rec, "recap": recap}

    if sport == "CBB":
        raw = _load_json(REPORTS / "cbb_latest.json")
        rec = _read_csv_record(["cbb_game_history.csv"])
        logo_map: Dict[str, str] = {}
        for gc in (raw.get("games") or []):
            if gc.get("away_abbr") and gc.get("away_logo"):
                logo_map[str(gc["away_abbr"])] = str(gc["away_logo"])
            if gc.get("home_abbr") and gc.get("home_logo"):
                logo_map[str(gc["home_abbr"])] = str(gc["home_logo"])
        gl_rows = []
        for g in (raw.get("game_lines") or []):
            gl_rows.append({
                "matchup": str(g.get("matchup") or ""), "home": str(g.get("home_abbr") or ""), "away": str(g.get("away_abbr") or ""),
                "market": str(g.get("market") or ""), "pick": str(g.get("pick") or ""),
                "odds": round(float(g.get("odds") or -110)), "venue": _norm_venue(g.get("best_venue") or "DraftKings"),
                "proj": str(g.get("proj_disp") or ""),
                "win_prob_pct": round(float(g.get("win_prob_pct") or 50), 1),
                "edge_pct": round(float(g.get("edge_pct") or 0), 1),
                "liq_adj_edge_pct": round(float(g.get("liq_adj_edge_pct") if g.get("liq_adj_edge_pct") is not None else (g.get("edge_pct") or 0)), 1),
                "raw_win_prob_pct": round(float(g.get("raw_win_prob_pct") or g.get("win_prob_pct") or 50), 1),
                "imp_prob_pct": round(float(g.get("imp_prob_pct") or 50), 1),
                "line_num": g.get("line_num"),
                "stale_quote": bool(g.get("stale_quote")),
                "trap_line": bool(g.get("trap_line")),
                "extreme_spread": bool(g.get("extreme_spread")),
                "grade": str(g.get("grade") or "PASS"),
                "books": g.get("books") or {},
            })
        annotate_game_lines_with_sniper(gl_rows, "CBB")
        games_list = []
        for gc in (raw.get("games") or []):
            chips = [f"Pace {gc.get('exp_pace', 68)}", f"OT {gc.get('ot_pct', 4.5)}%"]
            if gc.get("neutral_site"):
                chips.append("NEUTRAL")
            if gc.get("is_rematch"):
                chips.append("REMATCH")
            elif gc.get("is_conf"):
                chips.append("CONF")
            if gc.get("travel_tag"):
                chips.append(str(gc["travel_tag"]))
            if gc.get("is_uconn"):
                chips.insert(0, "HUSKIES")
            alts = gc.get("alt_edges") or []
            alt_str = " · ".join(f"{a['pick']} ({a['odds']:+d} {a['venue']} +{a['edge_pct']}%)" for a in alts[:2]) if alts else "None >= +3%"
            luck_str = ", ".join(gc.get("luck_tags") or []) or "Neutral"
            games_list.append({
                "matchup": str(gc.get("matchup") or ""), "home": str(gc.get("home_abbr") or ""), "away": str(gc.get("away_abbr") or ""),
                "score_a": round(float(gc.get("exp_away") or 0), 1),
                "score_h": round(float(gc.get("exp_home") or 0), 1),
                "tip": str(gc.get("time_et") or gc.get("status") or ""),
                "sub": f"#{gc.get('away_rank','?')} {gc.get('away_name','')} ({gc.get('away_conf','')}) @ #{gc.get('home_rank','?')} {gc.get('home_name','')} ({gc.get('home_conf','')})",
                "chips": chips,
                "inj_badges": list(gc.get("inj_badges") or []),
                "money_a": None, "money_h": None, "vol_usd": 0,
                "math": [
                    {"k": "Win Prob A/H", "v": f"{gc.get('p_away_win', 50)}% / {gc.get('p_home_win', 50)}%"},
                    {"k": "Fair ML A/H", "v": f"{gc.get('fair_ml_away', '—')} / {gc.get('fair_ml_home', '—')}"},
                    {"k": "AdjOE / AdjDE", "v": f"{gc.get('away_adj_oe', '—')}/{gc.get('away_adj_de', '—')} vs {gc.get('home_adj_oe', '—')}/{gc.get('home_adj_de', '—')}"},
                    {"k": "Size A/H (rk)", "v": f"{gc.get('away_height_in', '—')}\" (#{gc.get('away_size_rk','?')}) / {gc.get('home_height_in', '—')}\" (#{gc.get('home_size_rk','?')})"},
                    {"k": "Exp A/H (Fr%)", "v": f"{gc.get('away_exp', '—')}y ({gc.get('away_fr_pct',0)}%) / {gc.get('home_exp', '—')}y ({gc.get('home_fr_pct',0)}%)"},
                    {"k": "Δ Form / Inj / 3P", "v": f"{gc.get('form_m_adj',0):+} / {gc.get('inj_adj',0):+} / {gc.get('luck_m_adj',0):+} pts"},
                    {"k": "HCA (Arena/Youth)", "v": f"{gc.get('hca_applied',0):+} (A{gc.get('arena_hca_adj',0):+} · {gc.get('youth_hca_mult',1):.2f}x) · {gc.get('away_rest_d',4)}d/{gc.get('home_rest_d',4)}d"},
                    {"k": "3P Luck / Refs", "v": f"{luck_str} · {gc.get('ref_lbl') or 'TBD'}"},
                    {"k": "Steam / Elo", "v": f"{gc.get('steam_tag') or 'Steady'} · Elo {gc.get('elo_margin',0):+} ({'✓ AGREE' if gc.get('ensemble_agree') else 'SPLIT'})"},
                    {"k": "Press / FT / Foul", "v": f"{gc.get('press_adj',0):+} / {gc.get('ft_adj',0):+} / {gc.get('foul_tot_adj',0):+}t"},
                    {"k": "Cont A/H · Spot", "v": f"{gc.get('away_cont',0)}/{gc.get('home_cont',0)} · {', '.join(gc.get('spot_tags') or []) or gc.get('bubble_tag') or 'Clean'}"},
                    {"k": "Alt Ladder +EV", "v": alt_str},
                ],
                "waterfall": [],
            })
        updated = str(raw.get("updated_et") or "")
        recap = _read_daily_recap("", "cbb_game_history.csv", "CBB")
        return {"sport": "CBB", "updated": updated, "props": [], "game_lines": gl_rows, "games": games_list, "hof_fade": {"hof": [], "fade": []}, "record": rec, "recap": recap, "logo_map": logo_map, "uconn_tracker": raw.get("uconn_tracker") or {}, "arbs_middles": raw.get("arbs_middles") or [], "staking_cmp": raw.get("staking_cmp") or {}}

    # NHL
    raw = _load_json(REPORTS / "nhl_latest.json")
    annotate_props_with_sniper(raw.get("props") or [], "NHL")
    hof = _load_json(CACHE / "nhl_prop_streaks.json")
    rec = _read_csv_record(["nhl_history.csv", "nhl_game_history.csv"])
    props = []
    for p in (raw.get("props") or []):
        badges = []
        if p.get("is_sniper"):
            badges.append("SNIPER")
        if p.get("type") in ("Goblin", "Demon"):
            badges.append(str(p.get("type")))
        if p.get("hof_badge"):
            badges.append(str(p.get("hof_badge")))
        _det = p.get("detail") if isinstance(p.get("detail"), dict) else {}
        _senv_tier = str(_det.get("shot_env_tier") or "")
        if _senv_tier in ("SMASH", "ELITE DEF"):
            badges.append(_senv_tier)
        _math_rows = [
            {"k": "No-Chase Limit", "v": str(p.get("no_chase_odds") or "—")},
            {"k": "Fair Odds", "v": str(p.get("fair_odds") or "—")},
            {"k": "Cushion", "v": f"{p.get('cushion',0):+}"},
            {"k": "Shot Env", "v": _senv_tier or "—"},
            {"k": "Source", "v": str(p.get("source") or "—")},
            {"k": "Caution", "v": str(p.get("caution_note") or "None")},
        ]
        if p.get("market") == "SOG":
            if _det.get("opp_sga"):
                _math_rows.append({"k": "Opp SGA/g", "v": str(_det["opp_sga"])})
            if _det.get("opp_ev_sa60"):
                _math_rows.append({"k": "Opp 5v5 SA/60", "v": str(_det["opp_ev_sa60"])})
            if _det.get("opp_pk_sa60"):
                _math_rows.append({"k": "Opp PK SA/60", "v": str(_det["opp_pk_sa60"])})
            if _det.get("raw_model_proj") is not None:
                _math_rows.append({"k": "Raw Model Proj", "v": str(_det["raw_model_proj"])})
            if _det.get("opp_adj_szn") not in (None, "-"):
                _math_rows.append({"k": "Opp-Adj SZN", "v": str(_det["opp_adj_szn"])})
        elif p.get("market") == "SAVES":
            if _det.get("proj_sa") is not None:
                _math_rows.append({"k": "Proj SA", "v": str(_det["proj_sa"])})
            if _det.get("tm_sga_pg"):
                _math_rows.append({"k": "Team SGA/g", "v": str(_det["tm_sga_pg"])})
            if _det.get("opp_sf_pg"):
                _math_rows.append({"k": "Opp SF/g", "v": str(_det["opp_sf_pg"])})
            if _det.get("opp_pp_sf60"):
                _math_rows.append({"k": "Opp PP SF/60", "v": str(_det["opp_pp_sf60"])})
            if _det.get("b2b_flag"):
                _math_rows.append({"k": "Goalie B2B", "v": str(_det["b2b_flag"])})
        props.append({
            "player": str(p.get("player") or ""),
            "team": str(p.get("team") or ""),
            "opp": str(p.get("opp") or ""),
            "matchup": str(p.get("matchup") or ""),
            "market": str(p.get("market") or "").upper(),
            "side": str(p.get("side") or "OVER").upper(),
            "line": p.get("line"),
            "odds": round(float(p.get("price") or -118)),
            "venue": _norm_venue(p.get("book") or "PrizePicks"),
            "proj": round(float(p.get("proj") or 0), 2),
            "win_prob_pct": round(float(p.get("cal_win_prob_pct") or p.get("win_prob_pct") or 50), 1),
            "raw_win_prob_pct": round(float(p.get("win_prob_pct") or 50), 1),
            "cal_win_prob_pct": round(float(p.get("cal_win_prob_pct") or p.get("win_prob_pct") or 50), 1),
            "push_pct": round(float(_det.get("push_pct") or p.get("push_pct") or 0), 1),
            "pick_bucket": str(p.get("pick_bucket") or "SKIP"),
            "no_chase_odds": str(p.get("no_chase_odds") or ""),
            "trap_line": bool(p.get("trap_line")),
            "market_health": str(p.get("market_health") or "NEUTRAL"),
            "edge_pct": round(float(p.get("edge_pct") or 0), 1),
            "grade": str(p.get("grade") or "PASS"),
            "headshot": str(p.get("headshot_url") or ""),
            "last10": p.get("last10") or [],
            "badges": badges,
            "is_sniper": bool(p.get("is_sniper")),
            "consistency_score": int(p.get("consistency_score") or 0),
            "conviction_score": int(p.get("conviction_score") or 0),
            "research": p.get("research") or {},
            "l10_hit_cnt": int(p.get("l10_hit_cnt") or 0),
            "l10_eval_n": int(p.get("l10_eval_n") or 0),
            "uncertainty_flags": list(p.get("uncertainty_flags") or []),
            "sniper_reason": str(p.get("sniper_reason") or ""),
            "math": _math_rows,
            "waterfall": [],
        })
    gl_rows = []
    for g in (raw.get("game_lines") or []):
        gl_rows.append({
            "matchup": str(g.get("matchup") or ""), "home": str(g.get("home_abbr") or ""), "away": str(g.get("away_abbr") or ""),
            "market": str(g.get("market") or ""), "pick": str(g.get("pick") or ""),
            "odds": round(float(g.get("odds") or -110)), "venue": _norm_venue(g.get("best_venue") or "Kalshi"),
            "proj": str(g.get("proj_disp") or ""),
            "win_prob_pct": round(float(g.get("win_prob_pct") or 50), 1),
            "edge_pct": round(float(g.get("edge_pct") or 0), 1),
            "grade": str(g.get("grade") or "PASS"),
            "books": g.get("books") or {},
            "liq_adj_edge_pct": round(float(g.get("liq_adj_edge_pct") if g.get("liq_adj_edge_pct") is not None else (g.get("edge_pct") or 0)), 1),
            "raw_win_prob_pct": round(float(g["raw_win_prob_pct"]) if g.get("raw_win_prob_pct") is not None else (float(g["raw_win_prob"]) * 100.0 if g.get("raw_win_prob") is not None else float(g.get("win_prob_pct") or 50)), 1),
            "imp_prob_pct": round(float(g.get("imp_prob_pct") or 50), 1),
            "line_num": g.get("line_num"),
            "stale_quote": bool(g.get("stale_quote")),
            "trap_line": bool(g.get("trap_line")),
            "extreme_spread": bool(g.get("extreme_spread")),
        })
    annotate_game_lines_with_sniper(gl_rows, "NHL")
    games_list = []
    for gc in (raw.get("games") or []):
        ga, gh = gc.get("goalie_away") or {}, gc.get("goalie_home") or {}
        games_list.append({
            "matchup": str(gc.get("matchup") or ""), "home": str(gc.get("home_abbr") or ""), "away": str(gc.get("away_abbr") or ""),
            "score_a": round(float(gc.get("exp_away") or 0), 2),
            "score_h": round(float(gc.get("exp_home") or 0), 2),
            "tip": str(gc.get("time_et") or ""),
            "sub": f"{gc.get('venue','')} · Goalies: {ga.get('name','TBD')} / {gh.get('name','TBD')}",
            "chips": [f"SOG {gc.get('exp_away_sog',27.5)}–{gc.get('exp_home_sog',27.5)}", f"EN {gc.get('en_prob_pct',0)}%", str(gc.get("goalie_gate") or "PROJECTED")],
            "inj_badges": [],
            "money_a": None, "money_h": None, "vol_usd": 0,
            "math": [
                {"k": "Proj SOG A/H", "v": f"{gc.get('exp_away_sog',27.5)} ({gc.get('shot_env_away','AVG')}) / {gc.get('exp_home_sog',27.5)} ({gc.get('shot_env_home','AVG')})"},
                {"k": "SGA/g A/H", "v": f"{gc.get('sga_pg_away','—')} (#{gc.get('sga_rank_away','—')}) / {gc.get('sga_pg_home','—')} (#{gc.get('sga_rank_home','—')})"},
                {"k": "PK SA/60 A/H", "v": f"{gc.get('pk_sa60_away','—')} / {gc.get('pk_sa60_home','—')}"},
                {"k": "Win Prob A/H", "v": f"{gc.get('p_away_win',50)}% / {gc.get('p_home_win',50)}%"},
                {"k": "OT / EN %", "v": f"{gc.get('ot_pct',0)}% / {gc.get('en_prob_pct',0)}%"},
                {"k": "PL -1.5 Fair", "v": f"{gc.get('fair_pl_away','—')} / {gc.get('fair_pl_home','—')}"},
                {"k": "Backup Δ", "v": f"+{gc.get('backup_delta_away',0)}g / +{gc.get('backup_delta_home',0)}g"},
                {"k": "PDO A/H", "v": f"{gc.get('pdo_away',1):.3f} / {gc.get('pdo_home',1):.3f}"},
                {"k": "CF% A/H", "v": f"{gc.get('cf_away',50)}% / {gc.get('cf_home',50)}%"},
            ],
            "waterfall": gc.get("waterfall") or [],
        })
    updated = str(raw.get("updated_et") or "")
    recap = _read_daily_recap("nhl_history.csv", "nhl_game_history.csv", "NHL")
    return {"sport": "NHL", "updated": updated, "props": props, "game_lines": gl_rows, "games": games_list, "hof_fade": hof, "record": rec, "recap": recap}


def render_unified_html(sport: str) -> str:
    th = THEMES[sport]
    payload = _load_sport_payload(sport)
    data_json = json.dumps(payload, ensure_ascii=False).replace("</", "<\\/")
    alias_json = json.dumps(ESPN_LOGO_ALIAS)
    updated_fmt = _fmt_updated_et(payload.get("updated") or "")
    return f"""<!doctype html>
<html lang="en" data-gc-hud="unified">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1,viewport-fit=cover">
<title>GreenCheck {sport} — {th['edition']}</title>
<style>
:root {{
  --bg: {th['bg']};
  --card: {th['card']};
  --card-solid: #091426;
  --inset: rgba(255,255,255,.05);
  --border: {th['border']};
  --border-hi: {th['border_hi']};
  --text: #F8FAFC;
  --muted: #9DB0C8;
  --accent: {th['accent']};
  --accent2: {th['accent2']};
  --accent-text: {th['accent_text']};
  --em: #22E3A0;
  --rose: #FB7185;
  --amber: #FBBF24;
  --btn-grad: {th['btn_grad']};
}}
html.gc-oled, html.gc-oled body {{
  --bg: #000000;
  --card: #080808;
  --card-solid: #0A0A0A;
  --inset: rgba(255,255,255,.06);
  --border: rgba(255,255,255,.14);
  --border-hi: rgba(255,255,255,.28);
  background: #000000 !important;
  background-image: none !important;
}}
* {{ box-sizing: border-box; -webkit-tap-highlight-color: transparent; }}
html {{ -webkit-text-size-adjust: 100%; color-scheme: dark; scrollbar-width: thin; scrollbar-color: rgba(148,163,184,.28) transparent; }}
html::-webkit-scrollbar, body::-webkit-scrollbar, .drawer::-webkit-scrollbar {{ width: 5px; height: 5px; }}
html::-webkit-scrollbar-track, body::-webkit-scrollbar-track, .drawer::-webkit-scrollbar-track {{ background: transparent; }}
html::-webkit-scrollbar-thumb, body::-webkit-scrollbar-thumb, .drawer::-webkit-scrollbar-thumb {{ background: rgba(148,163,184,.28); border-radius: 999px; }}
body {{
  margin: 0;
  font-family: Inter, -apple-system, BlinkMacSystemFont, 'Segoe UI', Roboto, sans-serif;
  font-variant-numeric: tabular-nums;
  color: var(--text);
  background: {th['bg_rad']}, var(--bg);
  background-attachment: fixed;
  border-top: 3px solid transparent;
  border-image: {th['grad_top']} 1;
  padding: 12px 14px 48px;
  min-height: 100vh;
  overflow-x: clip;
  scrollbar-width: thin;
  scrollbar-color: rgba(148,163,184,.28) transparent;
}}
button, a, select, input, .pc, .hero, .mob-card, .tab, .fp, .slip-btn, .btn {{
  touch-action: manipulation;
}}
.hdr {{ display:flex; justify-content:space-between; align-items:center; flex-wrap:wrap; gap:10px; margin-bottom:12px; }}
.brand {{ display:flex; align-items:center; gap:10px; min-width:0; flex:1 1 auto; }}
.brand-ic {{ width:40px; height:40px; border-radius:12px; background:var(--btn-grad); border:2px solid var(--accent); display:grid; place-items:center; padding:4px; flex-shrink:0; box-shadow:0 4px 16px rgba(0,0,0,.35); }}
.brand-ic img {{ width:100%; height:100%; object-fit:contain; }}
h1 {{ margin:0; font-size:20px; font-weight:900; letter-spacing:-.025em; display:flex; align-items:center; gap:7px; flex-wrap:wrap; }}
.tag {{ font-size:9.5px; font-weight:800; padding:2px 8px; border-radius:999px; background:rgba(255,255,255,.08); color:var(--accent-text); border:1px solid var(--border-hi); letter-spacing:.05em; }}
.sub {{ color:var(--muted); font-size:11.5px; }}
.btn {{ border:1px solid var(--border-hi); background:var(--inset); color:var(--text); border-radius:9px; padding:6px 12px; font-size:11.5px; font-weight:800; cursor:pointer; transition:transform .12s ease, background .15s ease; flex-shrink:0; }}
.btn:active, .tab:active, .fp:active, .slip-btn:active {{ transform:scale(.96); }}
.btn.on {{ background:var(--btn-grad); color:#fff; border-color:transparent; }}
.tabs {{ display:flex; gap:6px; align-items:center; background:var(--card); border:1px solid var(--border); border-radius:13px; padding:7px 9px; margin-bottom:12px; overflow-x:auto; scrollbar-width:none; -webkit-overflow-scrolling:touch; }}
.tabs::-webkit-scrollbar, .chips::-webkit-scrollbar, .top5::-webkit-scrollbar {{ display:none; }}
.tab {{ background:var(--inset); color:var(--muted); border:1px solid transparent; border-radius:9px; padding:6px 13px; font-size:12px; font-weight:800; cursor:pointer; white-space:nowrap; flex-shrink:0; transition:transform .12s ease, background .15s ease, color .15s ease; }}
.tab.active {{ background:var(--btn-grad); color:#fff; border-color:var(--border-hi); box-shadow:0 3px 12px rgba(0,0,0,.28); }}
.kpis {{ display:grid; grid-template-columns:repeat(6,minmax(0,1fr)); gap:8px; margin-bottom:12px; }}
@media(max-width:980px){{ .kpis {{ grid-template-columns:repeat(3,minmax(0,1fr)); }} }}
.kpi {{ background:var(--card); border:1px solid var(--border); border-radius:12px; padding:9px 11px; border-top:2.5px solid var(--accent); min-width:0; }}
.kpi.hi {{ border-top-color:var(--em); background:linear-gradient(180deg,rgba(34,227,160,.06),transparent 70%),var(--card); }}
.kl {{ font-size:9.5px; text-transform:uppercase; color:var(--muted); font-weight:700; letter-spacing:.04em; white-space:nowrap; overflow:hidden; text-overflow:ellipsis; }}
.kv {{ font-size:18px; font-weight:900; margin-top:2px; white-space:nowrap; overflow:hidden; text-overflow:ellipsis; }}
.kpi.hi .kv {{ color:var(--em); }}
.card {{ background:var(--card); border:1px solid var(--border); border-radius:15px; padding:13px 15px; margin-bottom:12px; }}
.fbar {{ display:flex; gap:8px; flex-wrap:wrap; align-items:center; justify-content:space-between; margin-bottom:12px; }}
.chips {{ display:flex; gap:5px; flex-wrap:wrap; align-items:center; min-width:0; }}
.pr-controls {{ display:flex; gap:7px; align-items:center; flex-wrap:wrap; }}
.fp {{ background:var(--inset); color:var(--muted); border:1px solid var(--border); border-radius:999px; padding:5px 11px; font-size:11.5px; font-weight:700; cursor:pointer; white-space:nowrap; transition:transform .12s ease, background .15s ease; }}
.fp.active {{ background:var(--btn-grad); color:#fff; border-color:rgba(255,255,255,.28); text-shadow:0 1px 2px rgba(0,0,0,.45); box-shadow:0 2px 10px rgba(0,0,0,.28); }}
input.srch, select.srch {{ background:#071120; border:1px solid var(--border-hi); color:var(--text); border-radius:9px; padding:7px 10px; font-size:12px; outline:none; }}
html.gc-oled input.srch, html.gc-oled select.srch {{ background:#0B0B0B; border-color:rgba(255,255,255,.24); }}
input.srch:focus, select.srch:focus {{ border-color:var(--em); }}
.grid {{ display:grid; grid-template-columns:repeat(auto-fill,minmax(260px,1fr)); gap:10px; }}
.top5 {{ display:grid; grid-template-columns:repeat(auto-fill,minmax(215px,1fr)); gap:10px; margin-top:10px; }}
.pc {{ background:rgba(6,13,26,.92); border:1px solid var(--border); border-radius:14px; padding:12px; cursor:pointer; transition:border-color .14s, transform .12s ease; }}
.pc:hover {{ border-color:var(--border-hi); }}
.pc:active, .hero:active, .mob-card:active {{ transform:scale(.985); }}
.av-w {{ position:relative; width:42px; height:42px; flex-shrink:0; }}
.av {{ width:42px; height:42px; border-radius:50%; border:2px solid var(--accent); overflow:hidden; background:#0F1D32; display:grid; place-items:center; font-weight:800; font-size:12px; }}
.av img {{ width:100%; height:100%; object-fit:cover; object-position:top center; display:block; }}
.av-tm {{ position:absolute; right:-3px; bottom:-2px; width:17px; height:17px; border-radius:50%; background:#1B2740; padding:1px; object-fit:contain; }}
.hero {{ position:relative; background:rgba(6,13,26,.92); border:1px solid var(--border); border-left:3px solid var(--accent); border-radius:14px; padding:12px 13px; cursor:pointer; transition:border-color .14s, transform .12s ease; }}
.hero:hover {{ border-color:var(--border-hi); }}
.h-hdr {{ display:flex; justify-content:space-between; align-items:center; gap:8px; margin-bottom:8px; }}
.h-teams {{ display:flex; align-items:center; gap:6px; min-width:0; font-weight:900; font-size:15px; }}
.tlg {{ width:28px; height:28px; object-fit:contain; background:radial-gradient(circle,rgba(255,255,255,.18) 0%,transparent 72%); border-radius:50%; padding:2px; flex-shrink:0; }}
.sc-pill {{ background:rgba(34,227,160,.12); border:1px solid rgba(34,227,160,.35); color:var(--em); padding:3px 9px; border-radius:999px; font-size:12px; font-weight:800; white-space:nowrap; flex-shrink:0; }}
.pill {{ font-size:10px; font-weight:800; padding:2px 7px; border-radius:999px; display:inline-flex; align-items:center; white-space:nowrap; }}
.g-A {{ background:rgba(34,227,160,.18); color:var(--em); border:1px solid rgba(34,227,160,.38); }}
.g-B {{ background:rgba(56,189,248,.18); color:#7DD3FC; border:1px solid rgba(56,189,248,.38); }}
.g-C {{ background:rgba(251,191,36,.15); color:#FDE68A; border:1px solid rgba(251,191,36,.35); }}
.g-CHK {{ background:rgba(251,191,36,.18); color:#FDE68A; border:1px solid rgba(251,191,36,.38); }}
.g-HOT {{ background:linear-gradient(135deg,rgba(249,115,22,.22),rgba(251,191,36,.20)); color:#FDBA74; border:1px solid rgba(249,115,22,.52); }}
.g-PASS {{ background:rgba(148,163,184,.14); color:#CBD5E1; border:1px solid rgba(148,163,184,.25); }}
.mob-card.is-hot {{ border-color:rgba(249,115,22,.42); background:linear-gradient(135deg,rgba(249,115,22,.08),rgba(6,13,26,.96) 58%); }}
.empty-smart {{ padding:16px 14px; border-radius:14px; background:rgba(255,255,255,.03); border:1px dashed var(--border-hi); text-align:center; }}
.empty-smart-acts {{ display:flex; gap:7px; flex-wrap:wrap; justify-content:center; margin-top:11px; }}
.inj-p {{ background:rgba(251,113,133,.16); color:#FDA4AF; border:1px solid rgba(251,113,133,.36); font-size:10px; font-weight:700; padding:2px 6px; border-radius:999px; }}
.tbl-w {{ overflow-x:auto; -webkit-overflow-scrolling:touch; }}
.mob-cards {{ display:none; flex-direction:column; gap:9px; }}
.mob-card {{
  position:relative;
  background:rgba(6,13,26,.94);
  border:1px solid var(--border);
  border-radius:14px;
  padding:11px 12px;
  cursor:pointer;
  transition:border-color .14s ease, transform .12s ease;
}}
.mob-card.is-lock {{ border-color:rgba(34,227,160,.45); background:linear-gradient(135deg,rgba(16,185,129,.09),rgba(6,13,26,.96) 55%); }}
.mob-card.is-lean {{ border-color:rgba(56,189,248,.35); }}
.mob-card.is-miss {{ border-left:3px solid #FB7185; }}
.mob-card.is-hit {{ border-left:3px solid #22E3A0; }}
.mc-top {{ display:flex; justify-content:space-between; align-items:center; gap:6px; margin-bottom:7px; flex-wrap:wrap; }}
.mc-tags {{ display:flex; align-items:center; gap:5px; flex-wrap:wrap; min-width:0; }}
.mc-mid {{ display:flex; align-items:center; justify-content:space-between; gap:10px; margin-bottom:8px; }}
.mc-id {{ display:flex; align-items:center; gap:9px; min-width:0; flex:1 1 auto; }}
.mc-title {{ font-size:14px; font-weight:900; color:var(--text); line-height:1.2; white-space:nowrap; overflow:hidden; text-overflow:ellipsis; }}
.mc-sub {{ font-size:11px; color:var(--muted); margin-top:2px; white-space:nowrap; overflow:hidden; text-overflow:ellipsis; }}
.mc-edge {{ text-align:right; flex-shrink:0; }}
.mc-edge strong {{ display:block; font-size:16px; font-weight:900; line-height:1.1; }}
.mc-edge small {{ font-size:9.5px; color:var(--muted); font-weight:700; text-transform:uppercase; }}
.mc-bot {{ display:flex; align-items:center; justify-content:space-between; gap:8px; padding-top:8px; border-top:1px solid rgba(148,163,184,.11); }}
.mc-pick {{ min-width:0; flex:1 1 auto; }}
.mc-pick-main {{ font-size:13.5px; font-weight:900; line-height:1.2; }}
.mc-pick-meta {{ font-size:11px; color:var(--muted); margin-top:2px; }}
table {{ width:100%; border-collapse:collapse; font-size:12px; }}
th, td {{ padding:8px 10px; border-bottom:1px solid rgba(148,163,184,.12); text-align:left; white-space:nowrap; }}
th {{ color:var(--muted); font-size:10px; text-transform:uppercase; }}
tr.clk {{ cursor:pointer; }}
tr.clk:hover td {{ background:rgba(255,255,255,.04); }}
.pos {{ color:var(--em); }} .neg {{ color:var(--rose); }}
.hidden {{ display:none !important; }}
.hof-grid {{ display:grid; grid-template-columns:repeat(auto-fit,minmax(300px,1fr)); gap:14px; }}
.hof-c {{ border-radius:14px; padding:12px 14px; display:flex; flex-direction:column; gap:8px; }}
.drawer-bg {{ position:fixed; inset:0; background:rgba(2,6,14,.76); backdrop-filter:blur(6px); -webkit-backdrop-filter:blur(6px); display:none; justify-content:flex-end; z-index:80; }}
.drawer-bg.open {{ display:flex; }}
.drawer {{ width:460px; max-width:96vw; background:#081222; border-left:1px solid var(--border-hi); padding:18px; overflow-y:auto; height:100%; -webkit-overflow-scrolling:touch; scrollbar-width:thin; scrollbar-color:rgba(148,163,184,.28) transparent; }}
.dr-grip {{ display:none; }}
details.gc-math > summary {{ cursor:pointer; font-weight:800; font-size:12px; color:var(--muted); list-style:none; display:flex; align-items:center; justify-content:space-between; }}
details.gc-math > summary::-webkit-details-marker {{ display:none; }}
details.gc-math > summary::after {{ content:"▾"; font-size:12px; transition:transform .16s ease; }}
details.gc-math[open] > summary::after {{ transform:rotate(180deg); }}
.dr-hdr {{ display:flex; justify-content:space-between; align-items:flex-start; gap:10px; margin-bottom:10px; }}
.dr-id {{ display:flex; align-items:center; gap:10px; min-width:0; flex:1 1 auto; }}
.dr-acts {{ display:flex; gap:6px; align-items:center; flex-shrink:0; }}
.kv-g {{ display:grid; grid-template-columns:1fr 1fr; gap:8px; margin:10px 0; }}
.kv-b {{ background:var(--inset); border-radius:11px; padding:9px 11px; min-width:0; }}
.kv-b small {{ display:block; font-size:9.5px; color:var(--muted); text-transform:uppercase; font-weight:700; letter-spacing:.03em; }}
.wf-row {{ display:flex; align-items:center; gap:8px; font-size:11.5px; margin:5px 0; }}
.wf-row span {{ flex-shrink:0; }}
.wf-bw {{ flex:1; height:7px; background:#0F1D32; border-radius:4px; overflow:hidden; min-width:30px; }}
.row-m {{ display:flex; justify-content:space-between; align-items:center; gap:8px; padding:8px 10px; background:var(--inset); border-radius:10px; margin-bottom:6px; font-size:12px; flex-wrap:wrap; }}
.row-m > div:first-child {{ min-width:0; flex:1 1 160px; }}
.bars {{ position:relative; display:flex; align-items:flex-end; gap:4px; height:96px; padding:12px 8px 8px; background:#050B14; border:1px solid var(--border); border-radius:11px; margin-top:6px; }}
.bar-c {{ position:relative; z-index:2; flex:1; display:flex; flex-direction:column; align-items:center; justify-content:flex-end; height:100%; }}
.bar-line {{ position:absolute; left:6px; right:6px; border-top:1.5px dashed rgba(250,204,21,.75); z-index:3; pointer-events:none; }}
.bar-line span {{ position:absolute; right:0; top:-13px; font-size:8.5px; font-weight:800; color:#FDE047; background:#050B14; padding:0 3px; border-radius:3px; }}
.slip-fab {{ position:fixed; right:16px; bottom:max(16px, env(safe-area-inset-bottom)); z-index:90; display:inline-flex; align-items:center; gap:7px; padding:11px 16px; border-radius:999px; border:1px solid rgba(34,227,160,.58); background:linear-gradient(135deg,rgba(12,35,64,.96),rgba(7,20,38,.96)); backdrop-filter:blur(12px); -webkit-backdrop-filter:blur(12px); color:#F8FAFC; font-weight:900; font-size:12.5px; cursor:pointer; box-shadow:0 12px 30px rgba(0,0,0,.58), 0 0 0 1px rgba(34,227,160,.12); transition:transform .12s ease; }}
.slip-fab:active {{ transform:scale(.95); }}
.slip-fab .sc {{ background:#22E3A0; color:#041219; border-radius:999px; padding:2px 7.5px; font-size:11px; font-weight:900; }}
.slip-fab.warn {{ border-color:rgba(251,191,36,.85); }}
.slip-fab.warn .sc {{ background:#FBBF24; }}
body:has(.drawer-bg.open) .slip-fab {{ display:none; }}
.slip-btn {{ border:1px solid var(--border-hi); background:rgba(255,255,255,.07); color:#E2E8F0; font-size:11px; font-weight:800; padding:5px 9px; border-radius:8px; cursor:pointer; white-space:nowrap; transition:transform .12s ease, background .15s ease; }}
.slip-btn.on {{ background:rgba(34,227,160,.18); border-color:rgba(34,227,160,.65); color:#6EE7B7; }}
.st-pill {{ font-size:9px; font-weight:800; padding:1.5px 6px; border-radius:999px; white-space:nowrap; display:inline-flex; align-items:center; }}
.st-ok {{ background:rgba(34,227,160,.14); color:#6EE7B7; border:1px solid rgba(34,227,160,.34); }}
.st-warn {{ background:rgba(251,191,36,.15); color:#FDE68A; border:1px solid rgba(251,191,36,.38); }}
.st-bad {{ background:rgba(251,113,133,.16); color:#FDA4AF; border:1px solid rgba(251,113,133,.4); }}
.st-hot {{ background:linear-gradient(135deg,rgba(249,115,22,.22),rgba(251,191,36,.18)); color:#FDBA74; border:1px solid rgba(249,115,22,.48); }}
.gc-toast {{
  position:fixed; left:50%; bottom:max(74px, calc(64px + env(safe-area-inset-bottom)));
  transform:translate(-50%, 14px);
  background:rgba(12,24,42,.96); border:1px solid rgba(34,227,160,.55);
  color:#6EE7B7; font-size:12px; font-weight:800;
  padding:8px 16px; border-radius:999px;
  box-shadow:0 12px 30px rgba(0,0,0,.55);
  opacity:0; pointer-events:none; z-index:120;
  transition:opacity .2s ease, transform .2s ease;
}}
.gc-toast.show {{ opacity:1; transform:translate(-50%, 0); }}
.swipe-hint {{ display:none; font-size:10px; color:var(--muted); font-weight:700; letter-spacing:.03em; }}
.rec-kpis {{ display:grid; grid-template-columns:repeat(auto-fit,minmax(120px,1fr)); gap:8px; margin:10px 0; }}
.rcp-kpis {{ display:grid; grid-template-columns:repeat(auto-fit,minmax(130px,1fr)); gap:8px; margin:10px 0; }}
@keyframes gcSheetUp {{ from {{ transform:translateY(36px); opacity:.5; }} to {{ transform:translateY(0); opacity:1; }} }}
html.gc-oled .mob-card, html.gc-oled .pc, html.gc-oled .hero, html.gc-oled .drawer {{ background:#080808 !important; }}
@media(max-width:680px){{
  body {{
    padding: 10px max(10px, env(safe-area-inset-right)) max(96px, calc(84px + env(safe-area-inset-bottom))) max(10px, env(safe-area-inset-left));
    background-attachment: scroll;
  }}
  .hdr {{ gap:8px; margin-bottom:10px; flex-wrap:nowrap; }}
  .brand-ic {{ width:34px; height:34px; border-radius:10px; padding:3px; }}
  h1 {{ font-size:16.5px; gap:5px; line-height:1.15; }}
  .tag {{ font-size:8.5px; padding:1.5px 6px; }}
  .sub {{ font-size:11px; }}
  .btn {{ min-height:38px; padding:6px 11px; font-size:11.5px; border-radius:10px; }}
  .tabs {{
    position: sticky; top: 0; z-index: 45;
    margin: 0 -2px 10px;
    padding: 6px 8px;
    border-radius: 14px;
    background: rgba(8, 16, 30, .84);
    backdrop-filter: blur(16px);
    -webkit-backdrop-filter: blur(16px);
    box-shadow: 0 8px 24px rgba(0,0,0,.38);
    flex-wrap: nowrap;
  }}
  html.gc-oled .tabs {{ background: rgba(6,6,6,.88); border-color: rgba(255,255,255,.16); }}
  .tab {{ min-height: 40px; padding: 7px 13px; font-size: 12px; border-radius: 10px; }}
  .kpis {{ grid-template-columns: repeat(2, minmax(0, 1fr)); gap: 7px; margin-bottom: 10px; }}
  .kpi {{ padding: 9px 11px; border-radius: 12px; }}
  .kv {{ font-size: 17px; }}
  .card {{ padding: 12px; border-radius: 16px; margin-bottom: 10px; }}
  .swipe-hint {{ display: inline-flex; align-items: center; gap: 3px; }}
  .top5 {{
    display: flex !important;
    overflow-x: auto;
    scroll-snap-type: x mandatory;
    -webkit-overflow-scrolling: touch;
    scrollbar-width: none;
    gap: 10px;
    margin: 6px -4px -2px;
    padding: 12px 4px 10px;
  }}
  .top5 .pc {{
    flex: 0 0 82%;
    max-width: 300px;
    scroll-snap-align: start;
    border-radius: 15px;
    padding: 13px;
  }}
  .fbar {{ flex-direction: column; align-items: stretch; gap: 8px; margin-bottom: 10px; }}
  .chips {{
    flex-wrap: nowrap;
    overflow-x: auto;
    -webkit-overflow-scrolling: touch;
    scrollbar-width: none;
    padding-bottom: 3px;
    padding-right: 18px;
    -webkit-mask-image: linear-gradient(to right, #000 88%, transparent 100%);
    mask-image: linear-gradient(to right, #000 88%, transparent 100%);
  }}
  .fp {{ min-height: 36px; padding: 6px 12px; font-size: 11.5px; flex-shrink: 0; }}
  .pr-controls {{ display: grid; grid-template-columns: 1fr 1fr; gap: 7px; width: 100%; }}
  .pr-controls input.srch {{ grid-column: 1 / -1; width: 100%; }}
  .pr-controls select.srch {{ width: 100%; min-width: 0; }}
  input.srch, select.srch {{ font-size: 16px; min-height: 42px; padding: 8px 11px; border-radius: 10px; }}
  #glQ {{ width: 100%; }}
  .grid {{ grid-template-columns: 1fr; gap: 9px; }}
  .hof-grid {{ grid-template-columns: 1fr; gap: 10px; }}
  .rec-kpis, .rcp-kpis {{ grid-template-columns: repeat(2, minmax(0, 1fr)); gap: 7px; }}
  .desk-only {{ display: none !important; }}
  .mob-cards {{ display: flex; }}
  .slip-btn {{ min-height: 36px; padding: 6px 12px; font-size: 11.5px; border-radius: 9px; }}
  .drawer-bg {{ align-items: flex-end; justify-content: center; }}
  .drawer {{
    position: relative;
    width: 100%;
    max-width: 100%;
    height: auto;
    max-height: 88dvh;
    border-left: none;
    border-top: 1px solid var(--border-hi);
    border-radius: 22px 22px 0 0;
    padding: 0 14px max(24px, env(safe-area-inset-bottom));
    box-shadow: 0 -16px 48px rgba(0,0,0,.65);
    animation: gcSheetUp .22s cubic-bezier(.2,.9,.3,1);
  }}
  .dr-grip {{
    display: flex;
    justify-content: center;
    align-items: center;
    position: sticky;
    top: 0;
    z-index: 6;
    background: inherit;
    padding: 10px 0 8px;
    margin: 0 -14px 4px;
    border-radius: 22px 22px 0 0;
  }}
  .dr-grip::after {{
    content: "";
    width: 40px;
    height: 4px;
    border-radius: 999px;
    background: rgba(148,163,184,.45);
  }}
  .dr-hdr {{ flex-wrap: nowrap; align-items: center; }}
  .dr-acts .btn {{ min-width: 38px; min-height: 38px; padding: 6px 10px; }}
  .wf-row span {{ width: 110px !important; font-size: 11px; }}
  .slip-fab {{
    left: 12px; right: 12px;
    bottom: max(10px, env(safe-area-inset-bottom));
    justify-content: space-between;
    padding: 11px 16px;
    font-size: 13px;
    border-radius: 14px;
  }}
  .slip-fab.is-empty {{
    left: auto; right: 12px;
    padding: 8px 13px;
    font-size: 11.5px;
    opacity: .92;
    border-radius: 999px;
  }}
}}
@media(max-width:390px){{
  h1 {{ font-size: 15.5px; }}
  .top5 .pc {{ flex: 0 0 86%; }}
  .kv {{ font-size: 16px; }}
}}
</style>
</head>
<body>
<div class="hdr">
  <div class="brand">
    <div class="brand-ic"><img src="{th['logo']}" alt="{sport}"></div>
    <div>
      <h1>GreenCheck {sport} <span class="tag">{th['edition']}</span></h1>
      <div class="sub">Updated {updated_fmt} · Unified HUD</div>
    </div>
  </div>
  <button class="btn" id="abBtn" onclick="onlyAB=!onlyAB;this.classList.toggle('on',onlyAB);this.textContent=onlyAB?'A/B Only':'All Grades';render()">All Grades</button>
</div>

<div class="tabs" id="topTabs">
  <button class="tab{' active' if sport == 'CBB' else ''}" data-tab="gl" onclick="setTab('gl')">Game Lines</button>
  {'<button class="tab active" data-tab="pr" onclick="setTab(\'pr\')">Player Props</button>' if sport != 'CBB' else ''}
  {'<button class="tab" data-tab="hof" onclick="setTab(\'hof\')">HOF / Fade</button>' if sport != 'CBB' else ''}
  <button class="tab" data-tab="rcp" onclick="setTab('rcp')">Daily Recap</button>
  <button class="tab" data-tab="rec" onclick="setTab('rec')">Record</button>
  {'<a class="tab" href="./bracket" style="text-decoration:none;margin-left:auto;background:linear-gradient(135deg,#000E2F,#E4002B);color:#fff">🏀 Bracket Sim →</a>' if sport == 'CBB' else ''}
</div>

<div class="kpis" id="kpis"></div>

<section id="sec-gl"{'' if sport == 'CBB' else ' class="hidden"'}>
  <div id="cbbExtras"></div>
  <div class="card">
    <div class="fbar"><div class="chips" id="glChips"></div><input class="srch" id="glQ" placeholder="Search team / pick / book..." oninput="render()"></div>
    <div class="grid" id="glCards"></div>
  </div>
  <div class="card" id="glTblWrap"><div id="glTbl"></div></div>
</section>

<section id="sec-pr"{' class="hidden"' if sport == 'CBB' else ''}>
  <div class="card">
    <div style="display:flex;justify-content:space-between;align-items:center;gap:8px;flex-wrap:wrap">
      <strong id="topHdr">Top {sport} Player Props</strong>
      <span class="swipe-hint">Swipe →</span>
      <span class="sub desk-only">Click any card for L10 chart &amp; details · + Slip checks parlay safety</span>
    </div>
    <div class="top5" id="top5"></div>
  </div>
  <div class="card">
    <div class="fbar">
      <div class="chips" id="prChips"></div>
      <div class="pr-controls">
        <input class="srch" id="q" placeholder="Search player or team..." oninput="render()">
        <select class="srch" id="betMode" onchange="setBetMode(this.value)" title="Switch between straight sportsbook odds and flat-payout pick'em apps">
          <option value="straight">Straight Odds</option>
          <option value="flex">Pick'em Flex</option>
          <option value="p2">Pick'em 2-Pick</option>
        </select>
        <select class="srch" id="sBy" onchange="render()">
          <option value="conv">Sort: Conv</option>
          <option value="edge">Sort: Edge %</option>
          <option value="cons">Sort: Consist</option>
          <option value="win">Sort: Win %</option>
          <option value="delta">Sort: Proj Δ</option>
        </select>
      </div>
    </div>
    <div id="prTbl"></div>
  </div>
</section>

<section id="sec-hof" class="hidden"><div id="hofView"></div></section>
<section id="sec-rcp" class="hidden"><div id="rcpView"></div></section>
<section id="sec-rec" class="hidden"><div class="card" id="recView"></div></section>

<div class="drawer-bg" id="drBg" onclick="if(event.target===this)this.classList.remove('open')">
  <div class="drawer" id="drBody"></div>
</div>

<button class="slip-fab" id="slipFab" onclick="openSlip()">Parlay Slip <span class="sc" id="slipCnt">0</span></button>

<div class="drawer-bg" id="slipBg" onclick="if(event.target===this)this.classList.remove('open')">
  <div class="drawer" id="slipBody"></div>
</div>
<div class="gc-toast" id="gcToast" role="status" aria-live="polite"></div>

<script>
const D = {data_json};
const ALIAS = {alias_json};
const LOGO_TPL = "{th['logo_tpl']}";
let _toastT = null;
function showToast(msg) {{
  const el = document.getElementById('gcToast');
  if (!el) return;
  el.textContent = msg;
  el.classList.add('show');
  if (_toastT) clearTimeout(_toastT);
  _toastT = setTimeout(() => el.classList.remove('show'), 1800);
}}
(() => {{
  const setOled = on => document.documentElement.classList.toggle('gc-oled', !!on);
  try {{ if (localStorage.getItem('gc_oled') === '1') setOled(true); }} catch(e) {{}}
  window.addEventListener('message', ev => {{
    if (ev && ev.data && ev.data.type === 'gc-oled') setOled(ev.data.on);
  }});
}})();
let curTab = '{"gl" if sport == "CBB" else "pr"}', curMkt = 'ALL', curGlMkt = 'ALL', onlyAB = false, sniperOnly = false;
let betMode = (() => {{ try {{ return localStorage.getItem('gc_bet_mode') || 'straight'; }} catch(e) {{ return 'straight'; }} }})();
const effEdge = p => betMode==='flex' ? +(Number(p.win_prob_pct||0) - 54.2).toFixed(1) : (betMode==='p2' ? +(Number(p.win_prob_pct||0) - 57.7).toFixed(1) : Number(p.edge_pct||0));
const effEdgeLbl = p => betMode==='straight' ? `${{effEdge(p)>=0?'+':''}}${{effEdge(p)}}%` : `${{effEdge(p)>=0?'+':''}}${{effEdge(p)}}pp`;
const impliedPct = o => {{ const v = Number(o||-110); return v < 0 ? (-v / (-v + 100)) * 100 : (100 / (v + 100)) * 100; }};
const isHotL10 = p => Number(p.l10_eval_n||0) >= 7 && (Number(p.l10_hit_cnt||0) / Number(p.l10_eval_n||1)) >= 0.80;
const isPosEv = p => Number(p.edge_pct||0) > 0 && Number(p.win_prob_pct||0) >= 50;
const isEffPosEv = p => betMode === 'straight' ? isPosEv(p) : (effEdge(p) > 0 && Number(p.win_prob_pct||0) >= 54.2);
const hasHardFlag = p => {{
  const fl = p.uncertainty_flags || [];
  return !!p.trap_line || p.market_health === 'PAUSED' || fl.includes('FRESH INJURY') || fl.includes('ROLE SHIFT') || fl.includes('CHK QUOTE');
}};
const isBestBet = p => {{
  if (p.is_sniper) return betMode === 'straight' || effEdge(p) >= 0;
  if (p.grade === 'A' || p.grade === 'B') return betMode === 'straight' || effEdge(p) >= 0;
  if (betMode !== 'straight') return !hasHardFlag(p) && effEdge(p) >= 2.0 && Number(p.win_prob_pct||0) >= 56;
  return false;
}};
const isLeanProp = p => !isBestBet(p) && (betMode !== 'straight' ? (!hasHardFlag(p) && effEdge(p) >= 0) : (isPosEv(p) || (Number(p.win_prob_pct||0) >= 54 && Number(p.l10_eval_n||0) >= 5 && (Number(p.l10_hit_cnt||0)/Number(p.l10_eval_n||1)) >= 0.6)));
const propTierBadge = p => {{
  if (p.is_sniper) return {{lbl:'A+', cls:'g-A'}};
  if (p.grade === 'A' && (betMode==='straight' || effEdge(p)>=0)) return {{lbl:'A', cls:'g-A'}};
  if (p.grade === 'B' && (betMode==='straight' || effEdge(p)>=0)) return {{lbl:'B', cls:'g-B'}};
  if (betMode !== 'straight' && effEdge(p) >= 0) return {{lbl:'PKM+', cls:'g-A'}};
  if (betMode === 'straight' && isPosEv(p)) return {{lbl:'EV+', cls:'g-A'}};
  if (isHotL10(p)) return {{lbl:`HOT ${{p.l10_hit_cnt}}/${{p.l10_eval_n}}`, cls:'g-HOT'}};
  if (isLeanProp(p)) return {{lbl:'LEAN', cls:'g-B'}};
  if (betMode === 'straight' && Number(p.win_prob_pct||0) >= 53 && Number(p.edge_pct||0) < 0) return {{lbl:'JUICED', cls:'g-CHK'}};
  return {{lbl:p.grade||'PASS', cls:'g-'+(p.grade||'PASS')}};
}};
const modeBadge = p => {{
  const isEv = isPosEv(p);
  const isHit = Number(p.win_prob_pct||0) >= 54.2;
  const hot = isHotL10(p);
  const tags = [];
  if (betMode !== 'straight') {{
    if (effEdge(p) >= 0) tags.push(`<span class="st-pill st-ok">PICK'EM+</span>`);
    else if (hot) tags.push(`<span class="st-pill st-hot">HOT L10</span>`);
    return tags.join(' ');
  }}
  if (isEv) tags.push(`<span class="st-pill st-ok">EV+</span>`);
  else if (hot && Number(p.edge_pct||0) < 0) tags.push(`<span class="st-pill st-warn">${{isHit?'JUICED':'BAD PRICE'}}</span>`);
  else if (isHit) tags.push(`<span class="st-pill st-warn">HIT%</span>`);
  return tags.join(' ');
}};
function setBetMode(m) {{
  betMode = (m==='flex'||m==='p2') ? m : 'straight';
  try {{ localStorage.setItem('gc_bet_mode', betMode); }} catch(e) {{}}
  render();
}}
let viewMode = 'elite'; // 'elite' = condensed locks/best bets first, 'all' = full board
let glViewMode = (D.game_lines||[]).some(x => x.is_gl_sniper) ? 'elite' : 'all';
let rcpDate = (D.recap && D.recap.dates && D.recap.dates[0]) || 'ALL';
let rcpFilt = 'ALL';
const SLIP_KEY = 'gc_slip_{sport}';
let slip = (() => {{ try {{ return JSON.parse(localStorage.getItem(SLIP_KEY)||'[]') || []; }} catch(e) {{ return []; }} }})();
const saveSlip = () => {{ try {{ localStorage.setItem(SLIP_KEY, JSON.stringify(slip)); }} catch(e) {{}} updateSlipBadge(); }};
const legId = leg => `${{leg.kind}}|${{leg.matchup}}|${{leg.player||''}}|${{leg.market}}|${{leg.pick}}`;
const inSlip = id => slip.some(x => x.id === id);
function toggleSlipLeg(ev, leg) {{
  if (ev) ev.stopPropagation();
  const id = legId(leg);
  const idx = slip.findIndex(x => x.id === id);
  if (idx >= 0) slip.splice(idx, 1);
  else slip.push({{...leg, id}});
  saveSlip();
  render();
  if (document.getElementById('slipBg').classList.contains('open')) openSlip();
}}
function propLegObj(p) {{
  return {{
    kind: 'PROP', sport: '{sport}', matchup: p.matchup, team: p.team, player: p.player,
    market: p.market, side: p.side, line: p.line, pick: `${{p.side}} ${{p.line}} ${{p.market}}`,
    odds: p.odds, win_prob_pct: p.win_prob_pct, flags: p.uncertainty_flags||[],
    is_sniper: !!p.is_sniper, conv: p.conviction_score||0
  }};
}}
function gameLegObj(g) {{
  return {{
    kind: 'GAME', sport: '{sport}', matchup: g.matchup, team: '', player: '',
    market: g.market, side: /under/i.test(g.pick)?'UNDER':(/over/i.test(g.pick)?'OVER':'SIDE'),
    line: '', pick: g.pick, odds: g.odds, win_prob_pct: g.win_prob_pct,
    flags: g.market_health==='PAUSED'?['MKT PAUSED']:[], is_sniper: !!g.is_gl_sniper, conv: g.gl_conviction||0
  }};
}}
function analyzeSlip(legs) {{
  const warnings = [];
  let corrMult = 1.0;
  // Per-leg risk warnings
  legs.forEach(l => {{
    if ((l.flags||[]).includes('ROLE SHIFT')) warnings.push({{lvl:'bad', t:`ROLE SHIFT on ${{l.player||l.matchup}} (${{l.pick}}) — star teammate OUT.`}});
    if ((l.flags||[]).includes('DTD/Q')) warnings.push({{lvl:'warn', t:`DTD/Q on ${{l.player}} — confirm active before locking.`}});
    if ((l.flags||[]).includes('CHK QUOTE')) warnings.push({{lvl:'warn', t:`Verify live price on ${{l.player||l.matchup}} (${{l.pick}}).`}});
    if ((l.flags||[]).includes('BLOWOUT')) warnings.push({{lvl:'warn', t:`Blowout risk on ${{l.player}} (${{l.matchup}}).`}});
    if ((l.flags||[]).includes('MKT PAUSED')) warnings.push({{lvl:'bad', t:`Cold/paused market on ${{l.pick}}.`}});
  }});
  // Pairwise correlation & conflict checks
  for (let i=0; i<legs.length; i++) {{
    for (let j=i+1; j<legs.length; j++) {{
      const a = legs[i], b = legs[j];
      if (a.matchup !== b.matchup) continue;
      if (a.kind==='PROP' && b.kind==='PROP' && a.player && a.player===b.player) {{
        warnings.push({{lvl:'bad', t:`Duplicate player stack: ${{a.player}} (${{a.market}} + ${{b.market}}) — highly correlated.`}});
        corrMult *= 0.88;
        continue;
      }}
      if (a.kind==='GAME' && b.kind==='GAME' && a.market !== b.market) {{
        const aM = String(a.market).toUpperCase(), bM = String(b.market).toUpperCase();
        if ((aM==='ML' && (bM==='SPREAD' || bM==='PUCKLINE')) || ((aM==='SPREAD' || aM==='PUCKLINE') && bM==='ML')) {{
          const tA = String(a.pick).split(' ')[0], tB = String(b.pick).split(' ')[0];
          if (tA !== tB) {{
            warnings.push({{lvl:'bad', t:`Opposite-side conflict in ${{a.matchup}}: ${{a.pick}} vs ${{b.pick}}.`}});
            corrMult *= 0.72;
          }}
        }}
      }}
      const aOver = a.side==='OVER', bOver = b.side==='OVER', aUnd = a.side==='UNDER', bUnd = b.side==='UNDER';
      const prop = a.kind==='PROP' ? a : (b.kind==='PROP' ? b : null);
      const gm = a.kind==='GAME' ? a : (b.kind==='GAME' ? b : null);
      if (prop && gm && /TOT/i.test(gm.market)) {{
        const pOver = prop.side==='OVER', gUnder = gm.side==='UNDER', gOver = gm.side==='OVER';
        if (pOver && gUnder) {{
          warnings.push({{lvl:'bad', t:`Conflict: ${{prop.player}} ${{prop.pick}} fights game ${{gm.pick}}.`}});
          corrMult *= 0.82;
        }} else if (pOver && gOver) {{
          warnings.push({{lvl:'ok', t:`Positive game-script stack: ${{prop.player}} Over + ${{gm.pick}}.`}});
          corrMult *= 1.04;
        }}
      }}
      if (a.kind==='PROP' && b.kind==='PROP' && a.team && a.team===b.team && aOver && bOver) {{
        if (/REC/i.test(a.market) && /REC/i.test(b.market)) {{
          warnings.push({{lvl:'warn', t:`Target-pool overlap: ${{a.player}} + ${{b.player}} both ${{a.team}} REC Overs.`}});
          corrMult *= 0.93;
        }} else if ((/PASS/i.test(a.market) && /REC/i.test(b.market)) || (/PASS/i.test(b.market) && /REC/i.test(a.market))) {{
          warnings.push({{lvl:'ok', t:`Positive QB+WR stack: ${{a.player}} + ${{b.player}}.`}});
          corrMult *= 1.05;
        }}
      }}
      if (a.kind==='PROP' && b.kind==='PROP' && a.team && a.team!==b.team && aUnd && bUnd) {{
        corrMult *= 1.02;
      }}
    }}
  }}
  const uLegs = legs.filter(l => l.side==='UNDER').length;
  const oLegs = legs.filter(l => l.side==='OVER').length;
  if (legs.length >= 3 && uLegs === legs.length) warnings.push({{lvl:'warn', t:`All ${{uLegs}} legs are UNDERS — high skew / pace-environment exposure.`}});
  if (legs.length >= 3 && oLegs === legs.length) warnings.push({{lvl:'warn', t:`All ${{oLegs}} legs are OVERS — one slow game script can sink the slip.`}});
  const rawProb = legs.length ? legs.reduce((acc,l) => acc * Math.max(0.05, Math.min(0.95, Number(l.win_prob_pct||50)/100)), 1.0) : 0;
  const adjProb = Math.max(0, Math.min(0.95, rawProb * corrMult));
  const decOdds = legs.reduce((acc,l) => {{
    const o = Number(l.odds||-110);
    const d = o > 0 ? (1 + o/100) : (1 + 100/Math.max(Math.abs(o),1));
    return acc * d;
  }}, 1.0);
  const amParlay = decOdds >= 2 ? Math.round((decOdds-1)*100) : (decOdds > 1 ? Math.round(-100/(decOdds-1)) : -100);
  return {{ warnings, rawProb, adjProb, decOdds, amParlay }};
}}
function updateSlipBadge() {{
  const fab = document.getElementById('slipFab'), cnt = document.getElementById('slipCnt');
  if (!fab || !cnt) return;
  cnt.textContent = slip.length;
  fab.classList.toggle('is-empty', slip.length === 0);
  const hasBad = analyzeSlip(slip).warnings.some(w => w.lvl==='bad');
  fab.classList.toggle('warn', hasBad);
}}
function copySlip() {{
  const res = analyzeSlip(slip);
  const lines = [`GreenCheck {sport} Parlay (${{slip.length}} legs · est ${{fo(res.amParlay)}} · adj hit ${{(res.adjProb*100).toFixed(1)}}%)`];
  slip.forEach((l,i) => lines.push(`${{i+1}}. ${{l.player?l.player+' — ':l.matchup+' — '}}${{l.pick}} (${{fo(l.odds)}})`));
  if (res.warnings.some(w => w.lvl==='bad')) lines.push('⚠ Warning: contains flagged conflict / ROLE SHIFT leg.');
  try {{ navigator.clipboard.writeText(lines.join('\\n')); showToast('Parlay slip copied ✓'); }} catch(e) {{ prompt('Copy slip:', lines.join('\\n')); }}
}}
function openSlip() {{
  const res = analyzeSlip(slip);
  const wHtml = res.warnings.map(w => {{
    const col = w.lvl==='bad'?'#FB7185':(w.lvl==='warn'?'#FDE68A':'#6EE7B7');
    const bg = w.lvl==='bad'?'rgba(251,113,133,.12)':(w.lvl==='warn'?'rgba(251,191,36,.10)':'rgba(34,227,160,.10)');
    return `<div style="padding:7px 9px;border-radius:8px;background:${{bg}};border-left:3px solid ${{col}};font-size:11.5px;color:${{col}};margin-bottom:6px">${{esc(w.t)}}</div>`;
  }}).join('');
  const legsHtml = slip.map((l,i) => `<div class="row-m">
    <div style="min-width:0">
      <div style="display:flex;gap:5px;align-items:center;flex-wrap:wrap">
        <span class="pill ${{l.is_sniper?'g-A':'g-PASS'}}">${{l.is_sniper?'A+':l.kind}}</span>
        <strong>${{esc(l.player||l.matchup)}}</strong>
      </div>
      <div class="sub">${{esc(l.pick)}} · ${{fo(l.odds)}} · ${{l.win_prob_pct}}% win</div>
    </div>
    <button class="slip-btn" onclick="slip.splice(${{i}},1);saveSlip();render();openSlip()">Remove</button>
  </div>`).join('') || '<div class="sub">No legs added yet. Click <strong>+ Slip</strong> on any prop or game line to check correlation &amp; parlay safety.</div>';
  const _sBody = document.getElementById('slipBody');
  _sBody.dataset.drawerKind = 'slip';
  _sBody.innerHTML = `
    <div class="dr-grip"></div>
    <div style="display:flex;justify-content:space-between;align-items:center;margin-bottom:10px">
      <strong style="font-size:17px">{sport} Parlay Safety Checker</strong>
      <button class="btn" onclick="document.getElementById('slipBg').classList.remove('open')">✕</button>
    </div>
    ${{slip.length ? `<div class="kv-g">
      <div class="kv-b"><small>Correlation-Adj Hit %</small><strong style="font-size:18px;color:${{res.warnings.some(w=>w.lvl==='bad')?'#FB7185':'#22E3A0'}}">${{(res.adjProb*100).toFixed(1)}}%</strong><div class="sub">Naive: ${{(res.rawProb*100).toFixed(1)}}%</div></div>
      <div class="kv-b"><small>Est. Payout Odds</small><strong style="font-size:18px">${{fo(res.amParlay)}}</strong><div class="sub">${{res.decOdds.toFixed(2)}}x payout</div></div>
    </div>` : ''}}
    ${{wHtml ? `<div style="margin:8px 0">${{wHtml}}</div>` : (slip.length>=2?'<div style="padding:7px 9px;border-radius:8px;background:rgba(34,227,160,.1);border-left:3px solid #22E3A0;font-size:11.5px;color:#6EE7B7;margin-bottom:8px">Clean correlation check — no conflicts or trap flags detected.</div>':'')}}
    <div style="margin:10px 0">${{legsHtml}}</div>
    ${{slip.length ? `<div style="display:flex;gap:8px;flex-wrap:wrap"><button class="btn on" style="flex:1" onclick="copySlip()">Copy Slip</button><button class="btn" onclick="slip=[];saveSlip();render();openSlip()">Clear All</button></div>` : ''}}`;
  document.getElementById('slipBg').classList.add('open');
}}
function propStatusPills(p) {{
  const fl = p.uncertainty_flags || [];
  const out = [];
  if (p.is_sniper) out.push(`<span class="st-pill st-ok">A+</span>`);
  if (isHotL10(p)) out.push(`<span class="st-pill st-hot">HOT ${{p.l10_hit_cnt}}/${{p.l10_eval_n}}</span>`);
  if (fl.includes('ROLE SHIFT')) out.push(`<span class="st-pill st-bad">ROLE SHIFT</span>`);
  if (fl.includes('DTD/Q')) out.push(`<span class="st-pill st-warn">GTD/Q</span>`);
  if (fl.includes('CHK QUOTE')) out.push(`<span class="st-pill st-warn">CHK LINE</span>`);
  if (fl.includes('FRESH INJURY')) out.push(`<span class="st-pill st-bad">FRESH INJ</span>`);
  if (fl.includes('BLOWOUT')) out.push(`<span class="st-pill st-warn">BLOWOUT</span>`);
  if (!out.length && (p.grade==='A' || p.grade==='B')) out.push(`<span class="st-pill st-ok">CLEAN</span>`);
  return out.join(' ');
}}

const esc = s => String(s??'').replace(/[&<>"']/g, c => ({{'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}}[c]));
const fo = o => {{ const v = Math.round(Number(o||-110)); return v === -100 ? '+100' : (v > 0 ? '+'+v : ''+v); }};
const logoUrl = ab => {{ if (D.logo_map && D.logo_map[ab]) return D.logo_map[ab]; const k = ALIAS[ab] || String(ab||'').toLowerCase(); return LOGO_TPL.replace('{{abbr}}', k).replace('{{ABBR}}', k); }};
const avatar = p => {{
  const ini = String(p.player||'?').split(' ').map(w=>w[0]||'').join('').slice(0,2).toUpperCase();
  const img = p.headshot ? `<img src="${{esc(p.headshot)}}" alt="${{esc(p.player)}}" onerror="this.remove()">` : '';
  return `<div class="av-w"><div class="av">${{img||ini}}</div><img class="av-tm" src="${{logoUrl(p.team)}}" alt="${{esc(p.team)}}" onerror="this.style.display='none'"></div>`;
}};

function setTab(t) {{
  curTab = t;
  document.querySelectorAll('#topTabs .tab').forEach(b => b.classList.toggle('active', b.dataset.tab === t));
  ['gl','pr','hof','rcp','rec'].forEach(k => document.getElementById('sec-'+k).classList.toggle('hidden', k !== t));
}}

function copyPick(i) {{
  const p = D.props[i]; if (!p) return;
  const eLbl = betMode === 'straight' ? `${{p.edge_pct>=0?'+':''}}${{p.edge_pct}}% edge` : `${{effEdgeLbl(p)}} ${{betMode==='flex'?'Flex':'2-Pick'}}`;
  const txt = `GreenCheck {sport}: ${{p.player}} (${{p.matchup}}) — ${{p.side}} ${{p.line}} ${{p.market}} (${{fo(p.odds)}} · proj ${{p.proj}} · ${{p.win_prob_pct}}% win · ${{eLbl}})`;
  try {{ navigator.clipboard.writeText(txt); showToast('Pick copied ✓'); }} catch(e) {{ prompt('Copy pick:', txt); }}
}}
function openProp(i) {{
  const p = D.props[i]; if (!p) return;
  const l10 = (p.last10 || []).filter(v => v !== null && v !== undefined && Number.isFinite(Number(v))).map(Number);
  const lnNum = Number(p.line);
  const mx = Math.max((Number.isFinite(lnNum) ? lnNum : 1) * 1.3, ...l10, 1);
  const linePct = Math.max(8, Math.min(86, Math.round((Number.isFinite(lnNum) ? lnNum : 0) / mx * 74 + 14)));
  const bars = l10.length ? `<div class="bars"><div class="bar-line" style="bottom:${{linePct}}%"><span>Line ${{p.line}}</span></div>${{l10.map(v => {{
    const isPush = Number.isFinite(lnNum) && v === lnNum;
    const hit = p.side === 'OVER' ? v > lnNum : v < lnNum;
    const bCol = isPush ? '#64748B' : (hit ? '#22E3A0' : '#FB7185');
    const h = Math.max(8, Math.round(v / mx * 100));
    return `<div class="bar-c"><div style="width:100%;height:${{h}}%;background:${{bCol}};border-radius:3px 3px 0 0"></div><span style="font-size:9px;color:#94A3B8;margin-top:2px">${{Math.round(v)}}</span></div>`;
  }}).join('')}}</div>` : '<div class="sub">No recent game bars available.</div>';
  const mathGrid = (p.math||[]).map(m => `<div class="kv-b"><small>${{esc(m.k)}}</small><strong>${{esc(m.v)}}</strong></div>`).join('');
  const wf = (p.waterfall||[]).map(w => `<div class="wf-row"><span style="width:140px;color:#CBD5E1">${{esc(w.label)}}</span><div class="wf-bw"><div style="height:100%;width:${{Math.min(100,Math.abs(Number(w.val||0))*12)}}%;background:${{Number(w.val)>=0?'#22E3A0':'#FB7185'}}"></div></div><strong>${{Number(w.val)>=0?'+':''}}${{Number(w.val||0).toFixed(2)}}</strong></div>`).join('');
  const rs = p.research || {{}};
  const rsChecks = (rs.checks||[]).map(c => `<div class="row-m"><span class="sub">${{esc(c.k)}}</span><strong style="font-size:11.5px;text-align:right">${{esc(c.v)}}</strong></div>`).join('');
  const rsHtml = rsChecks ? `<div style="margin:10px 0;padding:10px 12px;border-radius:11px;background:rgba(255,255,255,.03);border:1px solid var(--border)">
      <div style="display:flex;justify-content:space-between;align-items:center;margin-bottom:7px">
        <strong style="font-size:12.5px;color:${{p.is_sniper?'#22E3A0':'#E2E8F0'}}">Deep Research Dossier</strong>
        <span class="pill ${{p.is_sniper?'g-A':'g-PASS'}}">Conv ${{p.conviction_score||0}}/100</span>
      </div>
      ${{rsChecks}}
      <div style="margin-top:7px;padding:7px 9px;border-radius:8px;background:rgba(251,191,36,.08);border-left:3px solid #FBBF24;font-size:11.5px;color:#FDE68A"><strong>Watch / Risk:</strong> ${{esc(rs.risk||'')}}</div>
    </div>` : '';
  const pId = legId(propLegObj(p));
  window.__gcActiveProp = p;
  const _drBody = document.getElementById('drBody');
  _drBody.dataset.drawerKind = 'prop';
  _drBody.innerHTML = `
    <div class="dr-grip"></div>
    <div class="dr-hdr">
      <div class="dr-id">${{avatar(p)}}<div style="min-width:0"><strong style="font-size:17px;display:block;white-space:nowrap;overflow:hidden;text-overflow:ellipsis">${{esc(p.player)}}</strong><div class="sub">${{esc(p.matchup)}} · ${{esc(p.market)}}</div></div></div>
      <div class="dr-acts"><button class="slip-btn" data-gc-copy="1" onclick="copyPick(${{i}})">Copy</button><button class="slip-btn ${{inSlip(pId)?'on':''}}" onclick="toggleSlipLeg(event, propLegObj(D.props[${{i}}]))">${{inSlip(pId)?'✓ In Slip':'+ Slip'}}</button><button class="btn" onclick="document.getElementById('drBg').classList.remove('open')">✕</button></div>
    </div>
    <div class="kv-g">
      <div class="kv-b"><small>Pick</small><strong style="color:${{p.side==='OVER'?'#22E3A0':'#FB7185'}}">${{p.side}} ${{p.line}} ${{esc(p.market)}}</strong></div>
      <div class="kv-b"><small>Model Proj · Med</small><strong>${{p.proj}}${{p.research && p.research.median!=null ? ` <span class="sub">· Med ${{p.research.median}}</span>` : ''}}</strong></div>
      <div class="kv-b"><small>Win Prob</small><strong>${{p.win_prob_pct}}%</strong></div>
      <div class="kv-b"><small>${{betMode==='straight'?'Edge %':(betMode==='flex'?'vs Flex (54.2%)':'vs 2-Pick (57.7%)')}}</small><strong class="${{effEdge(p)>=0?'pos':'neg'}}">${{effEdgeLbl(p)}}</strong></div>
    </div>
    <div style="margin:8px 0;padding:8px 10px;border-radius:9px;background:${{p.is_sniper?'rgba(16,185,129,.12)':'rgba(255,255,255,.04)'}};border:1px solid ${{p.is_sniper?'rgba(34,227,160,.4)':'var(--border)'}};display:flex;justify-content:space-between;align-items:center;gap:8px;flex-wrap:wrap">
      <strong style="font-size:12px;color:${{p.is_sniper?'#22E3A0':'#CBD5E1'}}">${{esc(p.sniper_reason || (p.is_sniper?'ELITE A+':(isHotL10(p)?'HOT L10 TREND':'Standard')))}}</strong>
      <span class="sub">Conv ${{p.conviction_score||0}} · Cons ${{p.consistency_score||0}}${{p.l10_eval_n?` · L10 ${{p.l10_hit_cnt}}/${{p.l10_eval_n}}`:''}}</span>
    </div>
    ${{(isHotL10(p) && Number(p.edge_pct||0) < 0) ? (() => {{
      const pushPct = Number(p.push_pct || 0);
      const be = (impliedPct(p.odds) * (1 - pushPct / 100)).toFixed(1);
      const pushNote = pushPct > 0.5 ? ` (excl. ${{pushPct.toFixed(1)}}% push)` : '';
      const fairRow = (p.math||[]).find(m => /fair odds/i.test(m.k));
      const flexD = +(Number(p.win_prob_pct||0) - 54.2).toFixed(1);
      const envRow = (p.math||[]).find(m => /opp sga/i.test(m.k)) || (p.math||[]).find(m => /matchup|shot env/i.test(m.k));
      const why = Number(p.win_prob_pct||0) >= 54.2
        ? `Model agrees it's likely to hit (<strong>${{p.win_prob_pct}}%</strong>${{fairRow?`, fair <strong>${{esc(fairRow.v)}}</strong>`:''}}), but <strong>${{fo(p.odds)}}</strong> taxes breakeven to <strong>${{be}}%</strong>${{pushNote}}. Better on <strong>Pick'em Flex (${{flexD>=0?'+':''}}${{flexD}}pp)</strong>.`
        : `Recent streak is hot (<strong>L10 ${{p.l10_hit_cnt}}/${{p.l10_eval_n}}</strong>), but <strong>${{fo(p.odds)}}</strong> needs <strong>${{be}}%</strong>${{pushNote}} to break even while the model projects <strong>${{p.win_prob_pct}}%</strong>${{fairRow?` (fair <strong>${{esc(fairRow.v)}}</strong>)`:''}} after matchup &amp; regression${{envRow?` (${{esc(envRow.v)}})`:''}}.`;
      return `<div style="margin:8px 0;padding:8px 11px;border-radius:10px;background:rgba(249,115,22,.10);border-left:3px solid #F97316;font-size:11.5px;color:#FED7AA;line-height:1.45"><strong>Why negative EV despite L10 ${{p.l10_hit_cnt}}/${{p.l10_eval_n}}?</strong> ${{why}}</div>`;
    }})() : ''}}
    ${{rsHtml}}
    <div style="margin:10px 0"><strong style="font-size:12px">Last ${{l10.length}} Games vs Line (${{p.line}})</strong>${{bars}}</div>
    <details class="gc-math" style="margin-top:12px;background:rgba(255,255,255,.03);border:1px solid var(--border);border-radius:11px;padding:9px 12px">
      <summary>Advanced Model Math</summary>
      <div class="kv-g" style="margin-top:8px">${{mathGrid}}</div>
      ${{wf ? `<div style="margin-top:8px">${{wf}}</div>` : ''}}
    </details>`;
  document.getElementById('drBg').classList.add('open');
}}

function openGame(mu) {{
  const g = D.games.find(x => x.matchup === mu); if (!g) return;
  const items = D.game_lines.filter(x => x.matchup === mu);
  const inj = (g.inj_badges||[]).map(b => `<span class="inj-p">${{esc(b)}}</span>`).join(' ');
  const rows = items.map(x => {{
    const gi = D.game_lines.indexOf(x);
    const gid = legId(gameLegObj(x));
    return `<div class="row-m"><div><span class="pill ${{x.is_gl_sniper?'g-A':'g-'+x.grade}}">${{x.is_gl_sniper?'A+':x.grade}}</span> <strong>${{esc(x.market)}}</strong>: ${{esc(x.pick)}} <span class="sub">(${{fo(x.odds)}} ${{esc(x.venue)}})</span></div><div style="display:flex;gap:7px;align-items:center"><strong class="${{x.edge_pct>=0?'pos':'neg'}}">${{x.edge_pct>=0?'+':''}}${{x.edge_pct}}%</strong><button class="slip-btn ${{inSlip(gid)?'on':''}}" onclick="toggleSlipLeg(event, gameLegObj(D.game_lines[${{gi}}]))">${{inSlip(gid)?'✓':'+ Slip'}}</button></div></div>`;
  }}).join('');
  const mathGrid = (g.math||[]).map(m => `<div class="kv-b"><small>${{esc(m.k)}}</small><strong>${{esc(m.v)}}</strong></div>`).join('');
  const wf = (g.waterfall||[]).map(w => `<div class="wf-row"><span style="width:140px;color:#CBD5E1">${{esc(w.label)}}</span><div class="wf-bw"><div style="height:100%;width:${{Math.min(100,Math.abs(Number(w.val||0))*15)}}%;background:${{Number(w.val)>=0?'#22E3A0':'#FB7185'}}"></div></div><strong>${{Number(w.val)>=0?'+':''}}${{Number(w.val||0).toFixed(2)}}</strong></div>`).join('');
  window.__gcActiveProp = null;
  const _drBody = document.getElementById('drBody');
  _drBody.dataset.drawerKind = 'game';
  _drBody.innerHTML = `
    <div class="dr-grip"></div>
    <div class="dr-hdr" style="margin-bottom:8px">
      <div class="h-teams"><img class="tlg" src="${{logoUrl(g.away)}}">${{esc(g.away)}} <span class="sub">@</span> <img class="tlg" src="${{logoUrl(g.home)}}">${{esc(g.home)}}</div>
      <button class="btn" onclick="document.getElementById('drBg').classList.remove('open')">✕</button>
    </div>
    <div class="sub" style="margin-bottom:10px">${{esc(g.tip)}} · ${{esc(g.sub)}}</div>
    <div class="kv-g"><div class="kv-b"><small>${{esc(g.away)}} Proj</small><strong style="font-size:19px">${{g.score_a}}</strong></div><div class="kv-b"><small>${{esc(g.home)}} Proj</small><strong style="font-size:19px">${{g.score_h}}</strong></div></div>
    ${{inj ? `<div style="display:flex;gap:5px;flex-wrap:wrap;margin-bottom:10px">${{inj}}</div>` : ''}}
    <strong style="font-size:12.5px;display:block;margin:8px 0 6px">Picks &amp; Best Odds</strong>
    ${{rows || '<div class="sub">No open lines.</div>'}}
    <details class="gc-math" style="margin-top:12px;background:rgba(255,255,255,.03);border:1px solid var(--border);border-radius:11px;padding:9px 12px">
      <summary>Advanced Model Math</summary>
      <div class="kv-g" style="margin-top:8px">${{mathGrid}}</div>
      ${{wf ? `<div style="margin-top:8px">${{wf}}</div>` : ''}}
    </details>`;
  document.getElementById('drBg').classList.add('open');
}}

function renderHof() {{
  const hd = D.hof_fade || {{hof:[], fade:[]}};
  const mkCard = (x, i, isHof) => {{
    const acc = isHof ? '#22E3A0' : '#FB7185';
    const bg = isHof ? 'linear-gradient(135deg,rgba(16,185,129,.16),rgba(6,13,26,.95))' : 'linear-gradient(135deg,rgba(244,63,94,.16),rgba(6,13,26,.95))';
    const bdr = isHof ? 'rgba(34,227,160,.40)' : 'rgba(251,113,133,.40)';
    const dots = (x.l10_hits||[]).map(h => `<span style="display:inline-block;width:10px;height:10px;border-radius:3px;background:${{h?'#22E3A0':'#FB7185'}}"></span>`).join('');
    return `<div class="hof-c" style="background:${{bg}};border:1px solid ${{bdr}}">
      <div style="display:flex;justify-content:space-between;align-items:center;gap:8px;flex-wrap:wrap">
        <div style="display:flex;align-items:center;gap:9px;min-width:0">
          <strong style="color:${{acc}};font-size:13px">#${{i+1}}</strong>
          ${{avatar({{player:x.player,team:x.team,headshot:x.headshot_url||''}})}}
          <div style="min-width:0"><strong style="font-size:14px;display:block;white-space:nowrap;overflow:hidden;text-overflow:ellipsis">${{esc(x.player)}}</strong><span class="sub">${{esc(x.team)}} · <strong style="color:${{acc}}">${{esc(x.side)}} ${{x.line}} ${{esc(x.market)}}</strong></span></div>
        </div>
        <span class="pill" style="color:${{acc}};border:1px solid ${{bdr}}">${{isHof?'OLE RELIABLE':'FADE'}}</span>
      </div>
      <div style="display:flex;justify-content:space-between;align-items:center;gap:8px;flex-wrap:wrap">
        <div><strong style="font-size:17px;color:${{acc}}">${{x.hits}}/${{x.gp}}</strong> <span class="sub">(${{x.hit_rate_pct}}% · L10 ${{x.l10_hit_cnt}}/${{Math.min(x.gp,10)}} · ${{esc(x.streak)}})</span></div>
        <div style="display:flex;gap:3px">${{dots}}</div>
      </div>
    </div>`;
  }};
  document.getElementById('hofView').innerHTML = `<div class="hof-grid">
    <div class="card" style="border-color:rgba(34,227,160,.35)"><div style="margin-bottom:10px"><strong style="font-size:16px;color:#22E3A0">🏆 {sport} Hall of Fame — Ole Reliable</strong><div class="sub">Top 5 {sport} Player Props · ${{esc(hd.window_label||'Real 2026–27 game logs')}}</div></div><div style="display:grid;gap:9px">${{(hd.hof||[]).map((x,i)=>mkCard(x,i,true)).join('')||'<div class="sub">Loading...</div>'}}</div></div>
    <div class="card" style="border-color:rgba(251,113,133,.35)"><div style="margin-bottom:10px"><strong style="font-size:16px;color:#FB7185">💀 {sport} Wall of Fade — Hall of Shame</strong><div class="sub">Top 5 {sport} Player Props to avoid or fade</div></div><div style="display:grid;gap:9px">${{(hd.fade||[]).map((x,i)=>mkCard(x,i,false)).join('')||'<div class="sub">Loading...</div>'}}</div></div>
  </div>`;
}}

function renderRecap() {{
  const el = document.getElementById('rcpView');
  if (!el) return;
  const rc = D.recap || {{dates:[], entries:[]}};
  const dates = rc.dates || [];
  const allE = rc.entries || [];
  if (!allE.length) {{
    el.innerHTML = `<div class="card"><strong style="font-size:16px">{sport} Daily Recap</strong><div class="sub" style="margin-top:8px">No graded bets yet for {sport}. Recap populates automatically once games finish and grade.</div></div>`;
    return;
  }}
  if (rcpDate !== 'ALL' && !dates.includes(rcpDate)) rcpDate = dates[0] || 'ALL';
  const dayE = rcpDate === 'ALL' ? allE : allE.filter(x => x.date === rcpDate);
  const w = dayE.filter(x => x.result==='WIN').length;
  const l = dayE.filter(x => x.result==='LOSS').length;
  const pu = dayE.filter(x => x.result==='PUSH').length;
  const dec = w + l;
  const wr = dec ? (w / dec * 100) : 0;
  const pnl = dayE.reduce((s, x) => s + Number(x.pnl || 0), 0);
  const uCol = pnl >= 0 ? '#22E3A0' : '#FB7185';
  const gA = dayE.filter(x => x.grade==='A' && (x.result==='WIN'||x.result==='LOSS'));
  const gB = dayE.filter(x => x.grade==='B' && (x.result==='WIN'||x.result==='LOSS'));
  const gAW = gA.filter(x=>x.result==='WIN').length, gAL = gA.length - gAW;
  const gBW = gB.filter(x=>x.result==='WIN').length, gBL = gB.length - gBW;
  const pMiss = dayE.filter(x => x.kind==='PROP' && x.result==='LOSS' && x.miss_gap!=null);
  const avgMiss = pMiss.length ? (pMiss.reduce((s,x)=>s+x.miss_gap,0)/pMiss.length) : null;
  const hookThr = '{sport}'==='NHL' ? 1.0 : ('{sport}'==='NFL' ? 5.0 : 1.5);
  const closeMiss = pMiss.filter(x => x.miss_gap <= hookThr).length;

  // Market breakdown
  const mktMap = {{}};
  dayE.forEach(x => {{
    if (!mktMap[x.market]) mktMap[x.market] = {{mkt:x.market, w:0, l:0, p:0, pnl:0}};
    if (x.result==='WIN') mktMap[x.market].w++;
    else if (x.result==='LOSS') mktMap[x.market].l++;
    else mktMap[x.market].p++;
    mktMap[x.market].pnl += Number(x.pnl||0);
  }});
  const mktRows = Object.values(mktMap).sort((a,b) => (b.w+b.l) - (a.w+a.l));
  const mktBars = mktRows.map(m => {{
    const tot = Math.max(1, m.w + m.l);
    const wp = (m.w / tot * 100);
    const col = m.pnl >= 0 ? '#22E3A0' : '#FB7185';
    return `<div style="margin:8px 0">
      <div style="display:flex;justify-content:space-between;font-size:12px;margin-bottom:3px">
        <span><strong>${{esc(m.mkt)}}</strong> <span class="sub">${{m.w}}-${{m.l}}${{m.p?'-'+m.p:''}} (${{wp.toFixed(0)}}%)</span></span>
        <strong style="color:${{col}}">${{m.pnl>=0?'+':''}}${{m.pnl.toFixed(2)}}u</strong>
      </div>
      <div style="height:8px;border-radius:999px;background:rgba(251,113,133,.35);overflow:hidden;display:flex">
        <div style="width:${{wp.toFixed(1)}}%;background:#22E3A0"></div>
      </div>
    </div>`;
  }}).join('');

  // Diagnostic "What Went Wrong / Model Health" alerts
  const alerts = [];
  const worstM = mktRows.filter(m => (m.w+m.l) >= 3 && m.pnl < -1.0).sort((a,b)=>a.pnl-b.pnl)[0];
  if (worstM) alerts.push({{c:'#FB7185', t:`Watch ${{worstM.mkt}} (${{worstM.w}}-${{worstM.l}}, ${{worstM.pnl.toFixed(2)}}u)`, d:`Biggest drag on this slate. Sniper Gate auto-pauses any market that hits ≤ -8% ROI over 20+ bets.`}});
  const bestM = mktRows.filter(m => (m.w+m.l) >= 2 && m.pnl > 0.8).sort((a,b)=>b.pnl-a.pnl)[0];
  if (bestM) alerts.push({{c:'#22E3A0', t:`Strongest: ${{bestM.mkt}} (${{bestM.w}}-${{bestM.l}}, +${{bestM.pnl.toFixed(2)}}u)`, d:`Consistent edge right now — prioritize A-grade / Sniper Locks here.`}});
  const overs = dayE.filter(x => x.side==='OVER' && (x.result==='WIN'||x.result==='LOSS'));
  const unders = dayE.filter(x => x.side==='UNDER' && (x.result==='WIN'||x.result==='LOSS'));
  if (overs.length >= 3 && unders.length >= 3) {{
    const oR = overs.filter(x=>x.result==='WIN').length / overs.length * 100;
    const uR = unders.filter(x=>x.result==='WIN').length / unders.length * 100;
    if (Math.abs(oR - uR) >= 22) {{
      alerts.push({{c:'#FBBF24', t:`Over/Under Skew: O ${{oR.toFixed(0)}}% vs U ${{uR.toFixed(0)}}%`, d: oR > uR ? `Overs outperformed — check if pace/usage projections ran slightly conservative.` : `Unders outperformed — watch out for inflated volume/scoring projections.`}});
    }}
  }}
  const lsMiss = dayE.filter(x => x.wp!=null && x.wp < 48 && x.result==='LOSS').length;
  if (lsMiss > 0) alerts.push({{c:'#FBBF24', t:`${{lsMiss}} legacy longshot (<48%) miss${{lsMiss>1?'es':''}}`, d:`Good news: the new No-Longshot floor already blocks <48% plays from A/B going forward.`}});
  if (pMiss.length >= 3 && (closeMiss / pMiss.length) >= 0.45) {{
    alerts.push({{c:'#7DD3FC', t:`Mostly tight hooks (${{closeMiss}}/${{pMiss.length}} misses ≤ ${{hookThr}})`, d:`Normal variance — projections were close, no major math change needed from this slate alone.`}});
  }}
  const pErrs = dayE.filter(x => x.proj_err != null);
  if (pErrs.length >= 5) {{
    const bias = pErrs.reduce((s,x)=>s+x.proj_err,0) / pErrs.length;
    if (Math.abs(bias) >= ('{sport}'==='NHL'?0.45:('{sport}'==='NFL'?10.0:2.2))) {{
      alerts.push({{c:'#FBBF24', t:`Avg Actual−Proj bias: ${{bias>=0?'+':''}}${{bias.toFixed(2)}}`, d: bias > 0 ? `Players outperformed projections on average.` : `Players came in below projections on average.`}});
    }}
  }}
  if (!alerts.length) alerts.push({{c:'#22E3A0', t:`Clean slate — no red flags`, d:`Keep tracking 20+ bets per market before tuning weights so you don't overfit one night.`}});
  const alertHtml = alerts.map(a => `<div style="padding:9px 11px;border-radius:10px;background:rgba(255,255,255,.04);border-left:3px solid ${{a.c}};margin-bottom:7px"><strong style="font-size:12.5px;color:${{a.c}}">${{esc(a.t)}}</strong><div class="sub" style="margin-top:2px">${{esc(a.d)}}</div></div>`).join('');

  // Filtered rows
  const filtE = dayE.filter(x => {{
    if (rcpFilt==='WIN') return x.result==='WIN';
    if (rcpFilt==='LOSS') return x.result==='LOSS';
    if (rcpFilt==='PROP') return x.kind==='PROP';
    if (rcpFilt==='GAME') return x.kind==='GAME';
    return true;
  }}).sort((a,b) => (a.result==='LOSS'?-1:1)-(b.result==='LOSS'?-1:1) || a.pnl-b.pnl);

  const dateOpts = [`<option value="ALL"${{rcpDate==='ALL'?' selected':''}}>All Dates (${{allE.length}} bets)</option>`]
    .concat(dates.map(d => `<option value="${{d}}"${{rcpDate===d?' selected':''}}>${{d}} (${{allE.filter(x=>x.date===d).length}} bets)</option>`)).join('');

  el.innerHTML = `
    <div class="card">
      <div style="display:flex;justify-content:space-between;align-items:center;gap:10px;flex-wrap:wrap;margin-bottom:10px">
        <div>
          <strong style="font-size:17px">{sport} Daily Recap — What Hit &amp; What Went Wrong</strong>
          <div class="sub">Auto-graded results, market breakdown &amp; model health checks</div>
        </div>
        <select class="srch" onchange="rcpDate=this.value;renderRecap()">${{dateOpts}}</select>
      </div>
      <div class="rcp-kpis">
        <div class="kv-b"><small>Hits / Misses</small><strong style="font-size:18px">${{w}}-${{l}}${{pu?'-'+pu:''}} <span class="sub">(${{wr.toFixed(1)}}%)</span></strong></div>
        <div class="kv-b"><small>Net Units (1u)</small><strong style="font-size:18px;color:${{uCol}}">${{pnl>=0?'+':''}}${{pnl.toFixed(2)}}u</strong></div>
        <div class="kv-b"><small>Grade A / B</small><strong style="font-size:15px">A ${{gAW}}-${{gAL}} · B ${{gBW}}-${{gBL}}</strong></div>
        <div class="kv-b"><small>Avg Prop Miss</small><strong style="font-size:18px">${{avgMiss!=null?avgMiss.toFixed(1):'—'}}</strong><span class="sub"> (${{closeMiss}} tight)</span></div>
      </div>
    </div>
    <div class="hof-grid" style="margin-bottom:12px">
      <div class="card" style="margin:0"><strong style="font-size:14px;display:block;margin-bottom:6px">Hit Rate by Market</strong>${{mktBars}}</div>
      <div class="card" style="margin:0"><strong style="font-size:14px;display:block;margin-bottom:8px">What Went Wrong &amp; Model Checks</strong>${{alertHtml}}</div>
    </div>
    <div class="card">
      <div class="fbar">
        <div class="chips">${{[['ALL','All ('+dayE.length+')'],['WIN','Hits ('+w+')'],['LOSS','Misses ('+l+')'],['PROP','Props'],['GAME','Game Lines']].map(([k,lb])=>`<button class="fp ${{rcpFilt===k?'active':''}}" onclick="rcpFilt='${{k}}';renderRecap()">${{lb}}</button>`).join('')}}</div>
      </div>
      <div class="tbl-w desk-only">
        <table><thead><tr><th>Result</th><th>Tier</th><th>Play</th><th>Pick</th><th>Odds</th><th>Proj</th><th>Actual</th><th>Gap</th><th>Units</th></tr></thead>
        <tbody>${{filtE.map(x => {{
          const rCls = x.result==='WIN'?'g-A':(x.result==='LOSS'?'g-CHK':'g-PASS');
          const rTxt = x.result==='WIN'?'HIT':(x.result==='LOSS'?'MISS':'PUSH');
          const rSty = x.result==='LOSS'?'background:rgba(251,113,133,.18);color:#FB7185;border-color:rgba(251,113,133,.4)':'';
          return `<tr>
            <td><span class="pill ${{rCls}}" style="${{rSty}}">${{rTxt}}</span></td>
            <td><span class="pill g-${{x.grade==='A'||x.grade==='B'||x.grade==='CHK'?x.grade:'PASS'}}">${{esc(x.grade)}}</span></td>
            <td><strong>${{esc(x.label)}}</strong><div class="sub">${{esc(x.sub)}} · ${{x.date}}</div></td>
            <td>${{esc(x.pick)}}</td>
            <td>${{fo(x.odds)}}</td>
            <td>${{x.proj!=null?x.proj:'—'}}</td>
            <td><strong>${{x.actual!=null?x.actual:'—'}}</strong></td>
            <td class="${{x.result==='LOSS'?'neg':'sub'}}">${{x.miss_gap!=null?x.miss_gap.toFixed(1):'—'}}</td>
            <td class="${{x.pnl>0?'pos':(x.pnl<0?'neg':'sub')}}"><strong>${{x.pnl>=0?'+':''}}${{Number(x.pnl).toFixed(2)}}u</strong></td>
          </tr>`;
        }}).join('') || '<tr><td colspan="9" class="sub">No bets match this filter.</td></tr>'}}</tbody></table>
      </div>
      <div class="mob-cards">${{filtE.map(x => {{
        const rCls = x.result==='WIN'?'g-A':(x.result==='LOSS'?'g-CHK':'g-PASS');
        const rTxt = x.result==='WIN'?'HIT':(x.result==='LOSS'?'MISS':'PUSH');
        const rSty = x.result==='LOSS'?'background:rgba(251,113,133,.18);color:#FB7185;border-color:rgba(251,113,133,.4)':'';
        const cCls = x.result==='WIN'?'is-hit':(x.result==='LOSS'?'is-miss':'');
        return `<div class="mob-card ${{cCls}}" style="cursor:default">
          <div class="mc-top">
            <div class="mc-tags"><span class="pill ${{rCls}}" style="${{rSty}}">${{rTxt}}</span><span class="pill g-${{x.grade==='A'||x.grade==='B'||x.grade==='CHK'?x.grade:'PASS'}}">${{esc(x.grade)}}</span><span class="sub">${{esc(x.date)}}</span></div>
            <strong class="${{x.pnl>0?'pos':(x.pnl<0?'neg':'sub')}}" style="font-size:14.5px">${{x.pnl>=0?'+':''}}${{Number(x.pnl).toFixed(2)}}u</strong>
          </div>
          <div class="mc-title">${{esc(x.label)}}</div>
          <div class="mc-sub">${{esc(x.pick)}} · ${{fo(x.odds)}} · ${{esc(x.sub)}}</div>
          <div class="mc-bot">
            <span class="sub">Proj <strong style="color:var(--text)">${{x.proj!=null?x.proj:'—'}}</strong></span>
            <span class="sub">Actual <strong style="color:var(--text)">${{x.actual!=null?x.actual:'—'}}</strong></span>
            <span class="${{x.result==='LOSS'?'neg':'sub'}}" style="font-size:11.5px;font-weight:700">Gap ${{x.miss_gap!=null?x.miss_gap.toFixed(1):'—'}}</span>
          </div>
        </div>`;
      }}).join('') || '<div class="sub">No bets match this filter.</div>'}}</div>
    </div>`;
}}

function render() {{
  const abP = D.props.filter(x => x.grade==='A' || x.grade==='B');
  const coreA = D.props.filter(x => x.grade==='A').length;
  const abG = D.game_lines.filter(x => x.grade==='A' || x.grade==='B').length;
  const coreAG = D.game_lines.filter(x => x.grade==='A').length;
  const glLocks = D.game_lines.filter(x => x.is_gl_sniper).length;
  const glLeans = D.game_lines.filter(x => x.pick_bucket==='LEAN').length;
  const top = (abP.length ? abP : D.props).slice().sort((a,b) => b.edge_pct - a.edge_pct)[0];
  const topG = D.game_lines.slice().sort((a,b) => (b.is_gl_sniper?1:0)-(a.is_gl_sniper?1:0) || (b.gl_conviction||0)-(a.gl_conviction||0) || b.edge_pct - a.edge_pct)[0];
  const r = D.record || {{w:0,l:0,p:0,units:0,curve:[]}};
  document.getElementById('kpis').innerHTML = (D.props.length === 0 ? [
    ['A+ Game Lines', glLocks, 'hi'],
    ['Grade A Lines', coreAG, 'hi'],
    ['Strong Leans (B)', Math.max(0, abG - coreAG), ''],
    ['Top Edge', topG ? `${{topG.pick}} ${{topG.edge_pct>=0?'+':''}}${{topG.edge_pct}}%` : '—', 'hi'],
    ['Slate Games', D.games.length, ''],
    ['Record', `${{r.w}}-${{r.l}}-${{r.p}} (${{r.units>=0?'+':''}}${{r.units}}u)`, ''],
  ] : [
    ['Core Plays (A)', coreA, 'hi'],
    ['Strong Leans (B)', Math.max(0, abP.length - coreA), ''],
    ['Top Edge', top ? `${{top.player.split(' ').slice(-1)[0]}} ${{top.edge_pct>=0?'+':''}}${{top.edge_pct}}%` : '—', 'hi'],
    ['Game Lines A/B', abG, ''],
    ['Slate Games', D.games.length, ''],
    ['Record', `${{r.w}}-${{r.l}}-${{r.p}} (${{r.units>=0?'+':''}}${{r.units}}u)`, ''],
  ]).map(([l,v,c]) => `<div class="kpi ${{c}}"><div class="kl">${{l}}</div><div class="kv" style="${{String(v).length>10?'font-size:15px':''}}">${{v}}</div></div>`).join('');

  const bmEl = document.getElementById('betMode');
  if (bmEl && bmEl.value !== betMode) bmEl.value = betMode;
  const qEl = (curTab === 'gl' ? document.getElementById('glQ') : document.getElementById('q')) || document.getElementById('q');
  const q = ((qEl && qEl.value) || '').trim().toLowerCase();
  const sBy = document.getElementById('sBy').value;

  // Render CBB Extras (UConn Huskies Season Tracker + Cross-Book Arbs & Middles)
  const cx = document.getElementById('cbbExtras');
  if (cx && D.uconn_tracker && D.uconn_tracker.record) {{
    const ut = D.uconn_tracker;
    const arbs = (D.arbs_middles || []).slice(0, 6);
    const arbHtml = arbs.length ? arbs.map(a => `<div style="display:inline-flex;align-items:center;gap:6px;background:rgba(34,227,160,.10);border:1px solid rgba(34,227,160,.35);border-radius:9px;padding:4px 9px;font-size:11px"><strong>${{esc(a.kind)}}</strong> <span>${{esc(a.matchup)}}</span> <span class="sub">${{esc(a.leg1)}} / ${{esc(a.leg2)}}</span> <strong class="pos">${{a.edge_pp!=null?'+'+a.edge_pp+'%':a.window+'pt'}}</strong></div>`).join('') : '<span class="sub">No active arbs/middles right now.</span>';
    cx.innerHTML = `<div class="card" style="border-color:rgba(228,0,43,.45);display:flex;justify-content:space-between;align-items:center;gap:12px;flex-wrap:wrap">
      <div><strong style="font-size:13.5px">🐺 UConn Huskies Tracker</strong><div class="sub" style="margin-top:2px">Record <strong>${{esc(ut.record)}}</strong> · Elo <strong>${{esc(ut.elo)}}</strong> · L5 <strong>${{esc(ut.l5_record)}}</strong> · Last: ${{esc(ut.last_game)}} · Next: <strong>${{esc(ut.next_game)}}</strong></div></div>
      <span class="pill g-A">Mercy Cover ${{esc(ut.mercy_cover_pct)}}%</span>
    </div>
    <div class="card" style="border-color:rgba(34,227,160,.28)"><strong style="font-size:12.5px;display:block;margin-bottom:7px">Live Cross-Book Arbs &amp; Middles (${{(D.arbs_middles||[]).length}})</strong><div style="display:flex;gap:6px;flex-wrap:wrap">${{arbHtml}}</div></div>`;
  }}

  // Game Lines (with Best Locks / Leans / Grade A/B / All Lines & search filter matching Player Props!)
  const glSnCnt = glLocks;
  const glMkts = ['ALL', ...new Set(D.game_lines.map(x => x.market))];
  const glBestBtn = glSnCnt > 0 ? `<button class="fp ${{glViewMode==='elite'?'active':''}}" onclick="glViewMode='elite';curGlMkt='ALL';render()">A+ Picks (${{glSnCnt}})</button>` : '';
  const glLeanBtn = glLeans > 0 ? `<button class="fp ${{glViewMode==='leans'?'active':''}}" onclick="glViewMode='leans';curGlMkt='ALL';render()">Leans (${{glLeans}})</button>` : '';
  const glAbBtn = `<button class="fp ${{glViewMode==='ab'?'active':''}}" onclick="glViewMode='ab';curGlMkt='ALL';render()">Grade A/B (${{abG}})</button>`;
  const glAllBtn = `<button class="fp ${{glViewMode==='all' && curGlMkt==='ALL'?'active':''}}" onclick="glViewMode='all';curGlMkt='ALL';render()">All Lines (${{D.game_lines.length}})</button>`;
  document.getElementById('glChips').innerHTML = glBestBtn + glLeanBtn + glAbBtn + glAllBtn + glMkts.filter(m=>m!=='ALL').map(m => `<button class="fp ${{curGlMkt===m?'active':''}}" data-mkt="${{esc(m)}}" onclick="const m=this.dataset.mkt;curGlMkt=(curGlMkt===m?'ALL':m);glViewMode='all';render()">${{esc(m)}}</button>`).join('');
  document.getElementById('glCards').innerHTML = D.games.filter(g => !q || `${{g.matchup}} ${{g.sub}}`.toLowerCase().includes(q)).map(g => {{
    const gLines = D.game_lines.filter(x => x.matchup === g.matchup).sort((a,b) => Number(b.edge_pct||0) - Number(a.edge_pct||0));
    const best = gLines[0];
    const inj = (g.inj_badges||[]).map(b => `<span class="inj-p">${{esc(b)}}</span>`).join(' ');
    const split = (g.money_a!=null && g.money_h!=null) ? `<div style="margin-top:8px"><div style="display:flex;justify-content:space-between;font-size:10px;color:var(--muted);margin-bottom:3px"><span>${{g.away}} ${{Math.round(g.money_a)}}%</span><span>${{g.vol_usd>=1000?'$'+(g.vol_usd/1000).toFixed(0)+'K':'Market Split'}}</span><span>${{g.home}} ${{Math.round(g.money_h)}}%</span></div><div style="height:5px;border-radius:999px;overflow:hidden;display:flex;background:rgba(255,255,255,.1)"><div style="width:${{g.money_a}}%;background:var(--accent2)"></div><div style="flex:1;background:var(--accent)"></div></div></div>` : '';
    const chips = (g.chips||[]).map(c => `<span class="pill g-PASS">${{esc(c)}}</span>`).join(' ');
    return `<div class="hero" data-mu="${{esc(g.matchup)}}" onclick="openGame(this.dataset.mu)">
      <div class="h-hdr"><div class="h-teams"><img class="tlg" src="${{logoUrl(g.away)}}">${{esc(g.away)}} <span class="sub">@</span> <img class="tlg" src="${{logoUrl(g.home)}}">${{esc(g.home)}}</div><span class="sc-pill">${{g.score_a}}–${{g.score_h}}</span></div>
      ${{inj ? `<div style="display:flex;gap:4px;flex-wrap:wrap;margin-bottom:6px">${{inj}}</div>` : ''}}
      <div style="display:flex;justify-content:space-between;align-items:center;gap:6px;flex-wrap:wrap">${{best?`<span class="pill g-${{best.grade}}">${{esc(best.pick)}} (${{best.edge_pct>=0?'+':''}}${{best.edge_pct}}%)</span>`:'<span class="pill g-PASS">VIEW</span>'}}<span class="sub">${{gLines.length}} lines · Click →</span></div>
      ${{split}}
      ${{chips ? `<div style="display:flex;gap:4px;flex-wrap:wrap;margin-top:7px">${{chips}}</div>` : ''}}
    </div>`;
  }}).join('') || '<div class="sub">No games on slate.</div>';

  const glFilt = D.game_lines.filter(x => {{
    if (q && !`${{x.matchup}} ${{x.pick}} ${{x.market}} ${{x.venue}}`.toLowerCase().includes(q)) return false;
    if (curGlMkt !== 'ALL' && x.market !== curGlMkt) return false;
    if (onlyAB && x.grade !== 'A' && x.grade !== 'B') return false;
    if (glViewMode === 'elite' && curGlMkt === 'ALL' && !q) return !!x.is_gl_sniper;
    if (glViewMode === 'leans' && curGlMkt === 'ALL' && !q) return x.pick_bucket === 'LEAN';
    if (glViewMode === 'ab' && curGlMkt === 'ALL' && !q) return x.grade === 'A' || x.grade === 'B';
    return true;
  }}).slice().sort((a,b) => (b.is_gl_sniper?1:0)-(a.is_gl_sniper?1:0) || (b.gl_conviction||0)-(a.gl_conviction||0) || b.edge_pct - a.edge_pct);
  const glDesk = `<div class="tbl-w desk-only"><table><thead><tr><th>Tier</th><th>Matchup</th><th>Market</th><th>Pick</th><th>Conv</th><th>Odds</th><th>Book</th><th>Proj</th><th>Win %</th><th>Edge %</th><th>Slip</th></tr></thead><tbody>${{glFilt.map(x => {{
    const gi = D.game_lines.indexOf(x), gid = legId(gameLegObj(x));
    return `<tr class="clk" data-mu="${{esc(x.matchup)}}" onclick="openGame(this.dataset.mu)"><td><span class="pill ${{x.is_gl_sniper?'g-A':(x.pick_bucket==='LEAN'?'g-B':'g-'+x.grade)}}">${{x.is_gl_sniper?'A+':(x.pick_bucket==='LEAN'?'LEAN':x.grade)}}</span></td><td><strong>${{esc(String(x.matchup||'').replace(/\\s*@\\s*/g,' @ '))}}</strong></td><td>${{esc(String(x.market||'').replace(/_/g,' '))}}</td><td><strong>${{esc(x.pick)}}</strong></td><td><strong>${{x.gl_conviction||0}}</strong></td><td>${{fo(x.odds)}}</td><td>${{esc(x.venue)}}</td><td>${{esc(x.proj)}}</td><td>${{x.win_prob_pct}}%</td><td class="${{x.edge_pct>=0?'pos':'neg'}}"><strong>${{x.edge_pct>=0?'+':''}}${{x.edge_pct}}%</strong></td><td><button class="slip-btn ${{inSlip(gid)?'on':''}}" onclick="toggleSlipLeg(event, gameLegObj(D.game_lines[${{gi}}]))">${{inSlip(gid)?'✓':'+ Slip'}}</button></td></tr>`;
  }}).join('')||'<tr><td colspan="11" class="sub">No game lines match filter.</td></tr>'}}</tbody></table></div>`;
  const glMob = `<div class="mob-cards">${{glFilt.map(x => {{
    const gi = D.game_lines.indexOf(x), gid = legId(gameLegObj(x));
    const tLabel = x.is_gl_sniper ? 'A+' : (x.pick_bucket==='LEAN' ? 'LEAN' : x.grade);
    const tCls = x.is_gl_sniper ? 'g-A' : (x.pick_bucket==='LEAN' ? 'g-B' : 'g-'+x.grade);
    const cCls = x.is_gl_sniper ? 'is-lock' : (x.pick_bucket==='LEAN' ? 'is-lean' : '');
    return `<div class="mob-card ${{cCls}}" data-mu="${{esc(x.matchup)}}" onclick="openGame(this.dataset.mu)">
      <div class="mc-top">
        <div class="mc-tags"><span class="pill ${{tCls}}">${{tLabel}}</span><span class="pill g-PASS">${{esc(String(x.market||'').replace(/_/g,' '))}}</span><span class="pill g-PASS">${{esc(x.venue)}}</span></div>
        <span class="sub">Conv <strong style="color:var(--text)">${{x.gl_conviction||0}}</strong></span>
      </div>
      <div class="mc-mid">
        <div class="mc-id" style="flex-direction:column;align-items:flex-start;gap:2px">
          <div class="mc-title">${{esc(x.pick)}}</div>
          <div class="mc-sub">${{esc(String(x.matchup||'').replace(/\\s*@\\s*/g,' @ '))}} · ${{fo(x.odds)}}</div>
        </div>
        <div class="mc-edge">
          <strong class="${{x.edge_pct>=0?'pos':'neg'}}">${{x.edge_pct>=0?'+':''}}${{x.edge_pct}}%</strong>
          <small>Edge</small>
        </div>
      </div>
      <div class="mc-bot">
        <div class="mc-pick"><div class="mc-pick-meta">${{/^proj/i.test(String(x.proj||''))?'':'Proj '}}<strong style="color:var(--text)">${{esc(x.proj)}}</strong> · <strong style="color:var(--text)">${{x.win_prob_pct}}%</strong> win</div></div>
        <button class="slip-btn ${{inSlip(gid)?'on':''}}" onclick="toggleSlipLeg(event, gameLegObj(D.game_lines[${{gi}}]))">${{inSlip(gid)?'✓ In Slip':'+ Slip'}}</button>
      </div>
    </div>`;
  }}).join('')||'<div class="sub">No game lines match filter.</div>'}}</div>`;
  document.getElementById('glTbl').innerHTML = glDesk + glMob;

  // Player Props Top Carousel: strictly Best Bets first; if 0 today, show +EV & Hot L10 (win% >= 54%) — NEVER negative-EV PASS traps!
  const bestList = D.props.filter(isBestBet);
  const posEvList = D.props.filter(isEffPosEv);
  const hotList = D.props.filter(isHotL10);
  const leanList = D.props.filter(isLeanProp);
  const topSort = (a,b) => (b.is_sniper?1:0)-(a.is_sniper?1:0) || (isEffPosEv(b)?1:0)-(isEffPosEv(a)?1:0) || (betMode!=='straight' ? effEdge(b)-effEdge(a) : ((b.conviction_score||0)-(a.conviction_score||0) || Number(b.edge_pct||0)-Number(a.edge_pct||0)));
  const fallbackPool = [...posEvList, ...hotList.filter(p => !isEffPosEv(p) && Number(p.win_prob_pct||0) >= 54)];
  const top5Src = (bestList.length ? bestList : fallbackPool).slice().sort(topSort).slice(0, 6);
  const topHdrEl = document.getElementById('topHdr');
  if (topHdrEl) topHdrEl.textContent = bestList.length
    ? `Top ${{top5Src.length}} Best {sport} Props`
    : (top5Src.length ? `Top Value & Hot L10 (No A+ Today)` : `Top {sport} Player Props`);
  document.getElementById('top5').innerHTML = top5Src.map((p,i) => {{
    const idx = D.props.indexOf(p);
    const pid = legId(propLegObj(p));
    const rs = p.research || {{}};
    const medStr = rs.median != null ? ` · med ${{rs.median}}` : '';
    const eVal = effEdge(p);
    const bdr = p.is_sniper ? 'border-color:rgba(34,227,160,.45)' : (isHotL10(p) ? 'border-color:rgba(249,115,22,.42)' : '');
    return `<div class="pc" onclick="openProp(${{idx}})" style="${{bdr}}">
      <div style="display:flex;justify-content:space-between;align-items:center;gap:6px;margin-bottom:6px"><span class="pill g-PASS">${{esc(p.market)}} · Conv ${{p.conviction_score||0}}</span><button class="slip-btn ${{inSlip(pid)?'on':''}}" onclick="toggleSlipLeg(event, propLegObj(D.props[${{idx}}]))">${{inSlip(pid)?'✓ In Slip':'+ Slip'}}</button></div>
      <div style="display:flex;gap:4px;flex-wrap:wrap;margin-bottom:7px">${{propStatusPills(p)}} ${{modeBadge(p)}}</div>
      <div style="display:flex;align-items:center;gap:9px">${{avatar(p)}}<div style="min-width:0"><strong style="font-size:13.5px;display:block;white-space:nowrap;overflow:hidden;text-overflow:ellipsis">${{esc(p.player)}}</strong><span class="sub">${{esc(p.matchup)}}${{rs.l5_txt?` · L5 ${{rs.l5_txt}}`:''}}</span></div></div>
      <div style="margin:8px 0 3px;font-size:12.5px"><strong style="color:${{p.side==='OVER'?'#22E3A0':'#FB7185'}}">${{p.side}} ${{p.line}}</strong> <span class="sub">proj ${{p.proj}}${{medStr}}</span></div>
      <div style="display:flex;justify-content:space-between;font-size:11px"><span class="sub">${{p.win_prob_pct}}% win · L10 ${{p.l10_hit_cnt||0}}/${{p.l10_eval_n||0}}</span><strong class="${{eVal>=0?'pos':'neg'}}">${{effEdgeLbl(p)}}</strong></div>
      ${{rs.risk ? `<div class="sub" style="margin-top:5px;font-size:10px;white-space:nowrap;overflow:hidden;text-overflow:ellipsis">${{esc(rs.risk)}}</div>` : ''}}
    </div>`;
  }}).join('') || `<div class="sub">No qualified +EV or Hot L10 props right now — check All Props or switch to Pick'em Flex.</div>`;

  const bestCnt = bestList.length;
  const evCnt = posEvList.length;
  const hotCnt = hotList.length;
  const leanCnt = leanList.length;
  const snCnt = D.props.filter(x => x.is_sniper).length;
  const prMkts = ['ALL', ...new Set(D.props.map(x => x.market))];
  const eliteBtn = `<button class="fp ${{viewMode==='elite' && !sniperOnly?'active':''}}" onclick="sniperOnly=false;viewMode='elite';render()">Best Bets (${{bestCnt}})</button>`;
  const evBtn = evCnt > 0 ? `<button class="fp ${{viewMode==='ev' && !sniperOnly?'active':''}}" onclick="sniperOnly=false;viewMode='ev';render()">+EV (${{evCnt}})</button>` : '';
  const hotBtn = hotCnt > 0 ? `<button class="fp ${{viewMode==='hot' && !sniperOnly?'active':''}}" onclick="sniperOnly=false;viewMode='hot';render()">Hot L10 (${{hotCnt}})</button>` : '';
  const leanBtn = leanCnt > 0 ? `<button class="fp ${{viewMode==='leans' && !sniperOnly?'active':''}}" onclick="sniperOnly=false;viewMode='leans';render()">Leans (${{leanCnt}})</button>` : '';
  const allBtn = `<button class="fp ${{viewMode==='all' && !sniperOnly?'active':''}}" onclick="sniperOnly=false;viewMode='all';render()">All Props (${{D.props.length}})</button>`;
  const snBtn = snCnt > 0 ? `<button class="fp ${{sniperOnly?'active':''}}" onclick="sniperOnly=!sniperOnly;render()">A+ Only (${{snCnt}})</button>` : '';
  document.getElementById('prChips').innerHTML = eliteBtn + evBtn + hotBtn + leanBtn + snBtn + allBtn + prMkts.filter(m=>m!=='ALL').map(m => `<button class="fp ${{curMkt===m?'active':''}}" data-mkt="${{esc(m)}}" onclick="const m=this.dataset.mkt;curMkt=(curMkt===m?'ALL':m);viewMode='all';render()">${{esc(m)}}</button>`).join('');
  let rows = D.props.map((p, idx) => ({{...p, _idx: idx}})).filter(p => {{
    if (sniperOnly && !p.is_sniper) return false;
    if (viewMode === 'elite' && !sniperOnly && !q && curMkt === 'ALL' && !isBestBet(p)) return false;
    if (viewMode === 'ev' && !sniperOnly && !isEffPosEv(p)) return false;
    if (viewMode === 'hot' && !sniperOnly && !isHotL10(p)) return false;
    if (viewMode === 'leans' && !sniperOnly && !isLeanProp(p)) return false;
    if (onlyAB && p.grade!=='A' && p.grade!=='B') return false;
    if (curMkt !== 'ALL' && p.market !== curMkt) return false;
    if (q && !(p.player.toLowerCase().includes(q) || p.team.toLowerCase().includes(q) || p.matchup.toLowerCase().includes(q))) return false;
    return true;
  }});
  rows.sort((a,b) => {{
    if (viewMode === 'hot') return (b.l10_hit_cnt/Math.max(1,b.l10_eval_n))-(a.l10_hit_cnt/Math.max(1,a.l10_eval_n)) || b.win_prob_pct-a.win_prob_pct || effEdge(b)-effEdge(a);
    if (sBy === 'conv') return (b.is_sniper?1:0)-(a.is_sniper?1:0) || (betMode!=='straight' ? effEdge(b)-effEdge(a) : ((b.conviction_score||0)-(a.conviction_score||0) || Number(b.edge_pct||0)-Number(a.edge_pct||0)));
    if (sBy === 'cons') return (b.is_sniper?1:0)-(a.is_sniper?1:0) || b.consistency_score-a.consistency_score || effEdge(b)-effEdge(a);
    if (sBy === 'win') return Number(b.win_prob_pct||0)-Number(a.win_prob_pct||0);
    if (sBy === 'delta') {{
      const d = x => (x.proj!=null && x.line!=null && Number.isFinite(Number(x.proj)) && Number.isFinite(Number(x.line))) ? Math.abs(Number(x.proj)-Number(x.line)) : -1;
      return d(b)-d(a);
    }}
    return effEdge(b)-effEdge(a);
  }});
  const edgeColHdr = betMode === 'straight' ? 'Edge %' : (betMode === 'flex' ? 'vs 54.2%' : 'vs 57.7%');
  const emptyMsg = (viewMode === 'elite' && !sniperOnly && !q && curMkt === 'ALL')
    ? `<div class="empty-smart"><strong style="font-size:14px;color:var(--text)">No Best Bets (A+/A/B) right now</strong><div class="sub" style="margin-top:5px;max-width:440px;margin-left:auto;margin-right:auto">PASS props are strictly hidden from Best Bets to protect your bankroll. Check positive-edge value plays, hot L10 streaks (80%+ hit rate), or flat-payout Pick'em Flex.</div><div class="empty-smart-acts">${{evCnt>0?`<button class="fp active" onclick="viewMode='ev';render()">View +EV (${{evCnt}})</button>`:''}}${{hotCnt>0?`<button class="fp" style="border-color:rgba(249,115,22,.5);color:#FDBA74" onclick="viewMode='hot';render()">View Hot L10 (${{hotCnt}})</button>`:''}}${{betMode==='straight'?`<button class="fp" onclick="setBetMode('flex');viewMode='leans';render()">Switch to Pick'em Flex</button>`:''}}<button class="fp" onclick="viewMode='all';render()">All Props (${{D.props.length}})</button></div></div>`
    : `<div class="sub">No props match filter.</div>`;
  const prDesk = `<div class="tbl-w desk-only">${{rows.length ? `<table><thead><tr><th>Tier</th><th>Player</th><th>Market</th><th>Pick</th><th>Conv</th><th>Odds</th><th>Proj / Med</th><th>Win %</th><th>${{edgeColHdr}}</th><th>Slip</th></tr></thead><tbody>${{rows.map(p => {{
    const pid = legId(propLegObj(p));
    const tb = propTierBadge(p);
    const eVal = effEdge(p);
    const medCell = (p.research && p.research.median!=null) ? `<span class="sub"> / ${{p.research.median}}</span>` : '';
    return `<tr class="clk" onclick="openProp(${{p._idx}})"><td><span class="pill ${{tb.cls}}">${{tb.lbl}}</span></td><td><div style="display:flex;align-items:center;gap:8px">${{avatar(p)}}<div><strong>${{esc(p.player)}}</strong><div class="sub">${{esc(p.matchup)}}${{p.l10_eval_n?` · L10 ${{p.l10_hit_cnt}}/${{p.l10_eval_n}}`:''}} ${{modeBadge(p)}}</div></div></div></td><td>${{esc(p.market)}}</td><td><strong style="color:${{p.side==='OVER'?'#22E3A0':'#FB7185'}}">${{p.side}} ${{p.line}}</strong></td><td><strong>${{p.conviction_score||0}}</strong></td><td>${{fo(p.odds)}}</td><td>${{p.proj}}${{medCell}}</td><td>${{p.win_prob_pct}}%</td><td class="${{eVal>=0?'pos':'neg'}}"><strong>${{effEdgeLbl(p)}}</strong></td><td><button class="slip-btn ${{inSlip(pid)?'on':''}}" onclick="toggleSlipLeg(event, propLegObj(D.props[${{p._idx}}]))">${{inSlip(pid)?'✓':'+ Slip'}}</button></td></tr>`;
  }}).join('')}}</tbody></table>` : emptyMsg}}</div>`;
  const prMob = `<div class="mob-cards">${{rows.length ? rows.map(p => {{
    const pid = legId(propLegObj(p));
    const tb = propTierBadge(p);
    const cCls = p.is_sniper ? 'is-lock' : (isHotL10(p) ? 'is-hot' : (tb.lbl==='LEAN' ? 'is-lean' : ''));
    const eVal = effEdge(p);
    const medStr = (p.research && p.research.median!=null) ? ` · med ${{p.research.median}}` : '';
    const l10Str = p.l10_eval_n ? ` · L10 ${{p.l10_hit_cnt}}/${{p.l10_eval_n}}` : '';
    const sideCol = p.side === 'OVER' ? '#22E3A0' : '#FB7185';
    return `<div class="mob-card ${{cCls}}" onclick="openProp(${{p._idx}})">
      <div class="mc-top">
        <div class="mc-tags"><span class="pill ${{tb.cls}}">${{tb.lbl}}</span><span class="pill g-PASS">${{esc(p.market)}}</span>${{modeBadge(p)}}</div>
        <span class="sub">Conv <strong style="color:var(--text)">${{p.conviction_score||0}}</strong></span>
      </div>
      <div class="mc-mid">
        <div class="mc-id">
          ${{avatar(p)}}
          <div style="min-width:0">
            <div class="mc-title">${{esc(p.player)}}</div>
            <div class="mc-sub">${{esc(p.matchup)}}${{l10Str}}</div>
          </div>
        </div>
        <div class="mc-edge">
          <strong class="${{eVal>=0?'pos':'neg'}}">${{effEdgeLbl(p)}}</strong>
          <small>${{edgeColHdr}}</small>
        </div>
      </div>
      <div class="mc-bot">
        <div class="mc-pick">
          <div class="mc-pick-main" style="color:${{sideCol}}">${{p.side}} ${{p.line}} <span style="color:var(--muted);font-weight:700;font-size:11.5px">${{fo(p.odds)}}</span></div>
          <div class="mc-pick-meta">Proj <strong style="color:var(--text)">${{p.proj}}</strong>${{medStr}} · <strong style="color:var(--text)">${{p.win_prob_pct}}%</strong> win</div>
        </div>
        <button class="slip-btn ${{inSlip(pid)?'on':''}}" onclick="toggleSlipLeg(event, propLegObj(D.props[${{p._idx}}]))">${{inSlip(pid)?'✓ In Slip':'+ Slip'}}</button>
      </div>
    </div>`;
  }}).join('') : emptyMsg}}</div>`;
  document.getElementById('prTbl').innerHTML = prDesk + prMob;
  updateSlipBadge();

  renderHof();
  renderRecap();

  // Pro Profit Chart (gradient fill + Y-axis units + 0u baseline + Peak & Live callout badges + KPI cards)
  const cv = r.curve || [];
  const decN = Math.max(0, (r.w||0) + (r.l||0));
  const wrPct = decN > 0 ? ((r.w / decN) * 100).toFixed(1) + '%' : '—';
  const roiPct = decN > 0 ? (((r.units / decN) * 100 >= 0 ? '+' : '') + ((r.units / decN) * 100).toFixed(1) + '%') : '—';
  const uColor = (r.units||0) >= 0 ? '#22E3A0' : '#FB7185';
  const uGlow = (r.units||0) >= 0 ? 'rgba(34,227,160,.28)' : 'rgba(251,113,133,.28)';
  const uSign = (r.units||0) >= 0 ? '+' : '';
  const peakV = cv.length ? Math.max(...cv) : 0;
  const peakI = cv.length ? cv.indexOf(peakV) : 0;
  let maxDd = 0, runPk = 0;
  cv.forEach(v => {{ if (v > runPk) runPk = v; const dd = runPk - v; if (dd > maxDd) maxDd = dd; }});
  const fmtU = v => `${{v>=0?'+':''}}${{Number(v).toFixed(Math.abs(v)>=10?1:2)}}u`;

  let svg = '<div class="sub" style="margin-top:10px">Profit chart builds automatically as picks settle.</div>';
  if (cv.length >= 2) {{
    const W = 720, H = 260, pL = 58, pR = 76, pT = 30, pB = 30;
    const cW = W - pL - pR, cH = H - pT - pB;
    const rawMn = Math.min(0, ...cv), rawMx = Math.max(1, ...cv);
    const pad = Math.max(0.8, (rawMx - rawMn) * 0.14);
    const mn = rawMn - pad * 0.45, mx = rawMx + pad;
    const rg = Math.max(1, mx - mn);
    const sx = i => pL + (i / (cv.length - 1)) * cW;
    const sy = v => pT + (1 - (v - mn) / rg) * cH;
    const linePts = cv.map((v,i) => `${{sx(i).toFixed(1)}},${{sy(v).toFixed(1)}}`).join(' ');
    const areaPts = `${{sx(0).toFixed(1)}},${{sy(0).toFixed(1)}} ${{linePts}} ${{sx(cv.length-1).toFixed(1)}},${{sy(0).toFixed(1)}}`;
    // Clean Y-axis ticks (5 evenly spaced)
    const ticks = [];
    for (let k = 0; k <= 4; k++) {{
      const tv = mn + (rg * k) / 4;
      const ty = sy(tv);
      ticks.push(`<line x1="${{pL}}" y1="${{ty.toFixed(1)}}" x2="${{W-pR}}" y2="${{ty.toFixed(1)}}" stroke="rgba(148,163,184,.12)" stroke-width="1"/><text x="${{pL-8}}" y="${{(ty+3.5).toFixed(1)}}" text-anchor="end" fill="#94A3B8" font-size="10.5" font-weight="600">${{tv>=0?'+':''}}${{tv.toFixed(1)}}u</text>`);
    }}
    const y0 = sy(0);
    const ex = sx(cv.length - 1), ey = sy(cv[cv.length - 1]);
    const px = sx(peakI), py = sy(peakV);
    const endLabel = fmtU(r.units);
    const endPillW = Math.max(60, endLabel.length * 7.6 + 14);
    const endPillY = Math.max(6, Math.min(H - pB - 20, ey - 11));
    const peakTag = (peakI > 0 && peakI < cv.length - 1 && peakV > 0.25)
      ? `<circle cx="${{px.toFixed(1)}}" cy="${{py.toFixed(1)}}" r="4" fill="#FACC15" stroke="#050B14" stroke-width="1.5"/><text x="${{Math.min(W-pR-36, Math.max(pL+36, px)).toFixed(1)}}" y="${{Math.max(14, py-10).toFixed(1)}}" text-anchor="middle" fill="#FACC15" font-size="10" font-weight="800">Peak ${{fmtU(peakV)}}</text>`
      : '';
    const midI = Math.round((cv.length - 1) / 2);
    svg = `<svg width="100%" viewBox="0 0 ${{W}} ${{H}}" style="display:block;background:linear-gradient(180deg,#071224 0%,#040A14 100%);border:1px solid var(--border);border-radius:12px;margin-top:12px">
      <defs>
        <linearGradient id="gcArea{sport}" x1="0" y1="0" x2="0" y2="1">
          <stop offset="0%" stop-color="${{uColor}}" stop-opacity="0.30"/>
          <stop offset="100%" stop-color="${{uColor}}" stop-opacity="0.01"/>
        </linearGradient>
      </defs>
      ${{ticks.join('')}}
      <line x1="${{pL}}" y1="${{y0.toFixed(1)}}" x2="${{W-pR}}" y2="${{y0.toFixed(1)}}" stroke="rgba(226,232,240,.38)" stroke-width="1.2" stroke-dasharray="4 4"/>
      <polygon points="${{areaPts}}" fill="url(#gcArea{sport})"/>
      <polyline fill="none" stroke="${{uColor}}" stroke-width="3" stroke-linejoin="round" stroke-linecap="round" points="${{linePts}}"/>
      ${{peakTag}}
      <circle cx="${{ex.toFixed(1)}}" cy="${{ey.toFixed(1)}}" r="8" fill="${{uGlow}}"/>
      <circle cx="${{ex.toFixed(1)}}" cy="${{ey.toFixed(1)}}" r="4.5" fill="${{uColor}}" stroke="#040A14" stroke-width="2"/>
      <rect x="${{(W-pR+6).toFixed(1)}}" y="${{endPillY.toFixed(1)}}" width="${{endPillW.toFixed(1)}}" height="22" rx="6" fill="${{uColor}}"/>
      <text x="${{(W-pR+6+endPillW/2).toFixed(1)}}" y="${{(endPillY+14.5).toFixed(1)}}" text-anchor="middle" fill="#04101A" font-size="11" font-weight="900">${{endLabel}}</text>
      <text x="${{pL}}" y="${{H-9}}" fill="#64748B" font-size="10" font-weight="600">Start (0u)</text>
      <text x="${{sx(midI).toFixed(1)}}" y="${{H-9}}" text-anchor="middle" fill="#64748B" font-size="10" font-weight="600">Bet #${{midI}}</text>
      <text x="${{W-pR}}" y="${{H-9}}" text-anchor="end" fill="#64748B" font-size="10" font-weight="600">Bet #${{cv.length-1}}</text>
      <text x="${{pL}}" y="17" fill="#E2E8F0" font-size="12" font-weight="800">{sport} Cumulative Profit</text>
      <text x="${{W-pR}}" y="17" text-anchor="end" fill="${{uColor}}" font-size="13" font-weight="900">${{uSign}}${{Number(r.units||0).toFixed(2)}}u (${{roiPct}} ROI)</text>
    </svg>`;
  }}
  document.getElementById('recView').innerHTML = `
    <div style="display:flex;justify-content:space-between;align-items:center;gap:8px;flex-wrap:wrap;margin-bottom:10px">
      <div>
        <strong style="font-size:17px">{sport} Verified Track Record</strong>
        <div class="sub">Flat 1u stakes · Auto-graded from official box scores</div>
      </div>
      <span class="pill" style="font-size:12.5px;padding:5px 11px;color:${{uColor}};border:1px solid ${{uGlow}};background:${{uGlow}}">${{uSign}}${{Number(r.units||0).toFixed(2)}}u Net</span>
    </div>
    <div class="rec-kpis">
      <div class="kv-b"><small>Record (W-L-P)</small><strong style="font-size:18px">${{r.w}}-${{r.l}}-${{r.p}}</strong></div>
      <div class="kv-b"><small>Net Profit</small><strong style="font-size:18px;color:${{uColor}}">${{uSign}}${{Number(r.units||0).toFixed(2)}}u</strong></div>
      <div class="kv-b"><small>Win Rate</small><strong style="font-size:18px">${{wrPct}}</strong></div>
      <div class="kv-b"><small>ROI (Flat 1u)</small><strong style="font-size:18px;color:${{uColor}}">${{roiPct}}</strong></div>
      <div class="kv-b"><small>Peak / Max DD</small><strong style="font-size:15px">${{fmtU(peakV)}} <span class="sub">/ -${{maxDd.toFixed(1)}}u</span></strong></div>
      <div class="kv-b"><small>Avg CLV (${{r.clv_n||0}})</small><strong style="font-size:16px;color:${{(r.avg_clv||0)>=0?'#22E3A0':'#FB7185'}}">${{r.avg_clv!=null?((r.avg_clv>=0?'+':'')+r.avg_clv.toFixed(2)+'%'):'—'}}</strong></div>
    </div>
    ${{svg}}`;
  const sc = D.staking_cmp;
  if (sc && sc.n > 0) {{
    document.getElementById('recView').innerHTML += `<div style="margin-top:12px;display:flex;gap:10px;flex-wrap:wrap;font-size:12px"><span class="pill g-PASS">Flat 1u: ${{sc.flat_u>=0?'+':''}}${{sc.flat_u}}u</span><span class="pill g-A">¼-Kelly: ${{sc.kelly_u>=0?'+':''}}${{sc.kelly_u}}u</span><span class="pill g-B">Grade A Only: ${{sc.grade_a_u>=0?'+':''}}${{sc.grade_a_u}}u</span></div>`;
  }}
}}
setTab(curTab);
render();
</script>
</body>
</html>"""


def write_all_unified(targets: Tuple[Path, ...] = (REPORTS, ROOT / "website")) -> None:
    file_map = {"NBA": ("index.html", "nba.html"), "NFL": ("nfl_index.html", "nfl.html"), "NHL": ("nhl_index.html", "nhl.html"), "CBB": ("cbb_index.html", "cbb.html")}
    for sport, (rep_name, web_name) in file_map.items():
        html = render_unified_html(sport)
        if REPORTS in targets:
            (REPORTS / rep_name).write_text(html, encoding="utf-8")
        web_dir = ROOT / "website"
        if web_dir in targets:
            web_dir.mkdir(parents=True, exist_ok=True)
            (web_dir / web_name).write_text(html, encoding="utf-8")
        print(f"UNIFIED {sport}: {len(html):,} bytes")


if __name__ == "__main__":
    write_all_unified()
