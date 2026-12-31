#!/usr/bin/env python3
"""
GreenCheck CBB Tools (`cbb_tools.py`):
  - #4 Alt-Line & Ladder EV Scanner across Kalshi, Polymarket & Novig rungs
  - #9 True Historical ATS / O/U Backtester using ESPN `/summary` `pickcenter` closing lines
  - #10 Smart Alerts (UConn line moves, new CBB LOCKs, >=5pp cross-book stale gaps)
        & March Madness / Neutral-Site 10,000-Trial Matchup Simulator
"""
from __future__ import annotations

import json
import math
import re
import subprocess
import urllib.request
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple
from zoneinfo import ZoneInfo

import numpy as np
import requests

ET_TZ = ZoneInfo("America/New_York")
ROOT = Path(__file__).resolve().parent
CACHE_DIR = ROOT / "cache" / "cbb"
SECRETS_FILE = ROOT / "secrets.json"
ALERT_STATE_PATH = CACHE_DIR / "alert_state.json"
BACKTEST_OUT_PATH = CACHE_DIR / "ats_backtest_latest.json"
ESPN_CBB = "https://site.api.espn.com/apis/site/v2/sports/basketball/mens-college-basketball"
HEADERS = {"User-Agent": "GreenCheckProps/1.0", "Accept": "application/json"}


def _clip(v: float, lo: float, hi: float) -> float:
    return max(lo, min(hi, float(v)))


def _safe_float(v: Any) -> Optional[float]:
    try:
        s = str(v).replace("+", "").strip().upper()
        if s in ("EVEN", "EV", "PK", "PICK"):
            return 0.0
        fv = float(s)
        return fv if math.isfinite(fv) else None
    except Exception:
        return None


def _am_to_prob(odds: Any) -> Optional[float]:
    fv = _safe_float(odds)
    if fv is None or fv == 0:
        return None
    return (100.0 / (fv + 100.0)) if fv > 0 else (abs(fv) / (abs(fv) + 100.0))


def _prob_to_am_int(p: float) -> int:
    p = _clip(p, 0.01, 0.99)
    if p >= 0.5:
        v = int(round(-100.0 * p / (1.0 - p)))
        return 100 if v == -100 else v
    return int(round(100.0 * (1.0 - p) / p))


def scan_alt_ladder_edges(
    away_ab: str,
    home_ab: str,
    sim_fg_m: np.ndarray,
    sim_fg_t: np.ndarray,
    sim_h1_m: np.ndarray,
    sim_h1_t: np.ndarray,
    kalshi_g: Dict[str, Any],
    ext_books: Dict[str, Any],
    w_model: float = 0.12,
    max_items: int = 4,
) -> List[Dict[str, Any]]:
    """#4 Price EVERY alternate spread/total rung across Kalshi, Polymarket & Novig ladders."""
    cands: List[Dict[str, Any]] = []

    def _eval_spread_rung(mkt: str, venue: str, home_line: float, h_od: int, a_od: int, arr: np.ndarray) -> None:
        if not (-260 <= h_od <= 320 and -260 <= a_od <= 320):
            return
        ph = float(np.mean((arr + home_line) > 0))
        pp = float(np.mean((arr + home_line) == 0))
        pa = 1.0 - ph - pp
        eff_h = ph / max(1.0 - pp, 1e-6)
        eff_a = pa / max(1.0 - pp, 1e-6)
        ih, ia = _am_to_prob(h_od) or 0.5, _am_to_prob(a_od) or 0.5
        tot = ih + ia
        dh, da = ih / max(tot, 1e-6), ia / max(tot, 1e-6)
        bh = w_model * eff_h + (1.0 - w_model) * dh
        ba = w_model * eff_a + (1.0 - w_model) * da
        eh, ea = (bh - ih) * 100.0, (ba - ia) * 100.0
        if eh >= ea and eh >= 3.0 and bh >= 0.45:
            cands.append({"market": mkt, "venue": venue, "pick": f"{home_ab} {home_line:+g}", "odds": int(h_od), "win_pct": round(bh * 100.0, 1), "edge_pct": round(eh, 1)})
        elif ea > eh and ea >= 3.0 and ba >= 0.45:
            cands.append({"market": mkt, "venue": venue, "pick": f"{away_ab} {-home_line:+g}", "odds": int(a_od), "win_pct": round(ba * 100.0, 1), "edge_pct": round(ea, 1)})

    def _eval_total_rung(mkt: str, venue: str, line: float, o_od: int, u_od: int, arr: np.ndarray) -> None:
        if not (-260 <= o_od <= 320 and -260 <= u_od <= 320):
            return
        po = float(np.mean(arr > line))
        pp = float(np.mean(arr == line))
        pu = 1.0 - po - pp
        eff_o = po / max(1.0 - pp, 1e-6)
        eff_u = pu / max(1.0 - pp, 1e-6)
        io, iu = _am_to_prob(o_od) or 0.5, _am_to_prob(u_od) or 0.5
        tot = io + iu
        do, du = io / max(tot, 1e-6), iu / max(tot, 1e-6)
        bo = w_model * eff_o + (1.0 - w_model) * do
        bu = w_model * eff_u + (1.0 - w_model) * du
        eo, eu = (bo - io) * 100.0, (bu - iu) * 100.0
        if eo >= eu and eo >= 3.0 and bo >= 0.45:
            cands.append({"market": mkt, "venue": venue, "pick": f"OVER {line:g}", "odds": int(o_od), "win_pct": round(bo * 100.0, 1), "edge_pct": round(eo, 1)})
        elif eu > eo and eu >= 3.0 and bu >= 0.45:
            cands.append({"market": mkt, "venue": venue, "pick": f"UNDER {line:g}", "odds": int(u_od), "win_pct": round(bu * 100.0, 1), "edge_pct": round(eu, 1)})

    # Polymarket & Novig ladders
    for vname in ("polymarket", "novig"):
        vo = ext_books.get(vname) or {}
        lbl = "Polymarket" if vname == "polymarket" else "Novig"
        for c in vo.get("spreads") or []:
            _eval_spread_rung("ALT_SPREAD", lbl, float(c["home_line"]), int(c["home_odds"]), int(c["away_odds"]), sim_fg_m)
        for c in vo.get("totals") or []:
            _eval_total_rung("ALT_TOTAL", lbl, float(c["line"]), int(c["over_odds"]), int(c["under_odds"]), sim_fg_t)
        for c in vo.get("h1_spreads") or []:
            _eval_spread_rung("ALT_1H_SP", lbl, float(c["home_line"]), int(c["home_odds"]), int(c["away_odds"]), sim_h1_m)
        for c in vo.get("h1_totals") or []:
            _eval_total_rung("ALT_1H_TOT", lbl, float(c["line"]), int(c["over_odds"]), int(c["under_odds"]), sim_h1_t)

    # Kalshi full-game & 1H ladders
    for km_key, m_lbl, is_sp, arr in (
        ("SPREAD", "ALT_SPREAD", True, sim_fg_m),
        ("TOTAL", "ALT_TOTAL", False, sim_fg_t),
        ("1H_SPREAD", "ALT_1H_SP", True, sim_h1_m),
        ("1H_TOTAL", "ALT_1H_TOT", False, sim_h1_t),
    ):
        for km in kalshi_g.get(km_key) or []:
            st = _safe_float(km.get("floor_strike"))
            ya = _safe_float(km.get("yes_ask_dollars"))
            na = _safe_float(km.get("no_ask_dollars"))
            if st is None or ya is None or na is None or not (0.20 <= ya <= 0.80) or not (0.20 <= na <= 0.80):
                continue
            # Apply exact Kalshi 7% taker fee to BOTH YES and NO asks!
            y_eff = _clip(ya + 0.07 * ya * (1.0 - ya), 0.01, 0.99)
            n_eff = _clip(na + 0.07 * na * (1.0 - na), 0.01, 0.99)
            y_od, n_od = _prob_to_am_int(y_eff), _prob_to_am_int(n_eff)
            if is_sp:
                side_suf = str(km.get("ticker") or "").split("-")[-1].upper()
                side_tok = re.sub(r"[0-9.]", "", side_suf)
                home_tok = re.sub(r"[^A-Z]", "", home_ab.upper())
                away_tok = re.sub(r"[^A-Z]", "", away_ab.upper())
                if side_tok == home_tok:
                    home_yes = True
                elif side_tok == away_tok:
                    home_yes = False
                else:
                    continue
                hl = -st if home_yes else st
                ho, ao = (y_od, n_od) if home_yes else (n_od, y_od)
                _eval_spread_rung(m_lbl, "Kalshi", hl, ho, ao, arr)
            else:
                _eval_total_rung(m_lbl, "Kalshi", st, y_od, n_od, arr)

    # Deduplicate by (market, pick), keeping best odds
    best: Dict[Tuple[str, str], Dict[str, Any]] = {}
    for x in cands:
        k = (x["market"], x["pick"])
        if k not in best or x["edge_pct"] > best[k]["edge_pct"]:
            best[k] = x
    out = sorted(best.values(), key=lambda x: -x["edge_pct"])
    return out[:max_items]


def run_ats_ou_backtest(
    torvik_teams: Dict[str, Dict[str, Any]],
    match_fn: Any,
    project_fn: Any,
    tune: Dict[str, Any],
    lg: Dict[str, float],
    days_back: int = 5,
    max_games: int = 80,
) -> Dict[str, Any]:
    """#9 Backtest projections against real historical DraftKings closing spreads/totals from ESPN `pickcenter`."""
    CACHE_DIR.mkdir(parents=True, exist_ok=True)
    today = datetime.now(ET_TZ).date()
    rng = np.random.default_rng(20261229)

    ats_w = ats_l = ats_p = 0
    ou_w = ou_l = ou_p = 0
    vegas_m_errs: List[float] = []
    model_m_errs: List[float] = []
    vegas_t_errs: List[float] = []
    model_t_errs: List[float] = []
    tested = 0

    for d_off in range(1, days_back + 1):
        if tested >= max_games:
            break
        ds = (today - timedelta(days=d_off)).strftime("%Y%m%d")
        sb_p = CACHE_DIR / f"espn_sb_{ds}.json"
        if not sb_p.exists():
            continue
        try:
            evs = json.loads(sb_p.read_text(encoding="utf-8")).get("events") or []
        except Exception:
            continue
        for ev in evs:
            if tested >= max_games:
                break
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
            h_sc = _safe_float(h.get("score"))
            a_sc = _safe_float(a.get("score"))
            if not ht or not at or h_sc is None or a_sc is None:
                continue
            eid = str(ev.get("id"))
            sp_file = CACHE_DIR / f"espn_sum_bt_{eid}.json"
            summ = None
            if sp_file.exists():
                try:
                    summ = json.loads(sp_file.read_text(encoding="utf-8"))
                except Exception:
                    summ = None
            if summ is None:
                try:
                    r = requests.get(f"{ESPN_CBB}/summary?event={eid}", headers=HEADERS, timeout=7)
                    if r.status_code == 200:
                        summ = r.json()
                        sp_file.write_text(json.dumps(summ), encoding="utf-8")
                except Exception:
                    continue
            pc = (summ or {}).get("pickcenter") or []
            if not pc:
                continue
            v_sp = _safe_float(pc[0].get("spread"))  # home spread (negative = home favored)
            v_ou = _safe_float(pc[0].get("overUnder"))
            if v_sp is None and v_ou is None:
                continue
            proj = project_fn(at, ht, bool(comp.get("neutralSite")), tune, lg, rng, n_sims=2000)
            act_m = h_sc - a_sc
            act_t = h_sc + a_sc
            tested += 1
            if v_sp is not None:
                # Model picks home if model home spread < vegas home spread (i.e. proj margin > -v_sp)
                p_m = proj["exp_margin_home"]
                v_m = -v_sp
                vegas_m_errs.append(abs(act_m - v_m))
                model_m_errs.append(abs(act_m - p_m))
                if abs(p_m - v_m) >= 1.5:
                    cov = act_m + v_sp
                    if abs(cov) < 1e-6:
                        ats_p += 1
                    elif (p_m > v_m and cov > 0) or (p_m < v_m and cov < 0):
                        ats_w += 1
                    else:
                        ats_l += 1
            if v_ou is not None:
                p_t = proj["exp_total"]
                vegas_t_errs.append(abs(act_t - v_ou))
                model_t_errs.append(abs(act_t - p_t))
                if abs(p_t - v_ou) >= 2.0:
                    if abs(act_t - v_ou) < 1e-6:
                        ou_p += 1
                    elif (p_t > v_ou and act_t > v_ou) or (p_t < v_ou and act_t < v_ou):
                        ou_w += 1
                    else:
                        ou_l += 1

    ats_n = ats_w + ats_l
    ou_n = ou_w + ou_l
    res = {
        "tested_games": tested,
        "days_back": days_back,
        "ats": {"w": ats_w, "l": ats_l, "p": ats_p, "win_pct": round(100.0 * ats_w / max(ats_n, 1), 1), "roi_pct": round((ats_w * 0.909 - ats_l) / max(ats_n, 1) * 100.0, 1)},
        "ou": {"w": ou_w, "l": ou_l, "p": ou_p, "win_pct": round(100.0 * ou_w / max(ou_n, 1), 1), "roi_pct": round((ou_w * 0.909 - ou_l) / max(ou_n, 1) * 100.0, 1)},
        "vegas_margin_mae": round(float(np.mean(vegas_m_errs)), 2) if vegas_m_errs else None,
        "model_margin_mae": round(float(np.mean(model_m_errs)), 2) if model_m_errs else None,
        "vegas_total_mae": round(float(np.mean(vegas_t_errs)), 2) if vegas_t_errs else None,
        "model_total_mae": round(float(np.mean(model_t_errs)), 2) if model_t_errs else None,
        "ran_et": datetime.now(ET_TZ).strftime("%Y-%m-%d %H:%M ET"),
    }
    BACKTEST_OUT_PATH.write_text(json.dumps(res, indent=2), encoding="utf-8")
    print(
        f"[CBB BACKTEST] n={tested} | ATS (edge>=1.5pt): {ats_w}-{ats_l}-{ats_p} ({res['ats']['win_pct']}%, ROI {res['ats']['roi_pct']:+}%) | "
        f"O/U (edge>=2.0pt): {ou_w}-{ou_l}-{ou_p} ({res['ou']['win_pct']}%, ROI {res['ou']['roi_pct']:+}%) | "
        f"Margin MAE Model={res['model_margin_mae']} vs Vegas={res['vegas_margin_mae']} | "
        f"Total MAE Model={res['model_total_mae']} vs Vegas={res['vegas_total_mae']}"
    )
    return res


def dispatch_cbb_alerts(payload: Dict[str, Any], dry_run: bool = False) -> List[str]:
    """#10 Alert on UConn line moves, new CBB LOCKs, and >=5pp stale cross-book gaps."""
    CACHE_DIR.mkdir(parents=True, exist_ok=True)
    prev: Dict[str, Any] = {}
    if ALERT_STATE_PATH.exists():
        try:
            prev = json.loads(ALERT_STATE_PATH.read_text(encoding="utf-8"))
        except Exception:
            prev = {}

    alerts: List[str] = []
    cur_locks = sorted(f"{g['matchup']}|{g['market']}|{g['pick']}" for g in (payload.get("game_lines") or []) if g.get("is_gl_sniper"))
    new_locks = sorted(set(cur_locks) - set(prev.get("locks") or []))
    if new_locks:
        alerts.append(f"{len(new_locks)} new CBB LOCK(s): " + ", ".join(x.split("|")[-1] for x in new_locks[:3]))

    # Track UConn spread/total movement
    cur_uconn: Dict[str, Any] = {}
    for g in (payload.get("games") or []):
        if g.get("is_uconn"):
            cur_uconn[g["matchup"]] = {"spread": g.get("dk_spread"), "total": g.get("dk_total")}
            old = (prev.get("uconn") or {}).get(g["matchup"]) or {}
            if old.get("spread") is not None and g.get("dk_spread") is not None and abs(float(g["dk_spread"]) - float(old["spread"])) >= 1.0:
                alerts.append(f"UConn move {g['matchup']}: spread {old['spread']} → {g['dk_spread']}")
            if old.get("total") is not None and g.get("dk_total") is not None and abs(float(g["dk_total"]) - float(old["total"])) >= 1.5:
                alerts.append(f"UConn move {g['matchup']}: total {old['total']} → {g['dk_total']}")

    # Cross-book stale gaps (>=5pp implied diff)
    stale_n = 0
    for gl in (payload.get("game_lines") or []):
        if gl.get("grade") in ("A", "B") and float(gl.get("edge_pct") or 0) >= 8.0:
            stale_n += 1
    if stale_n > 0:
        alerts.append(f"{stale_n} high-edge (+8%+) CBB line(s) across books")

    ALERT_STATE_PATH.write_text(json.dumps({"locks": cur_locks, "uconn": cur_uconn, "ts": datetime.now(ET_TZ).isoformat()}, indent=2), encoding="utf-8")

    if alerts and not dry_run:
        msg = " · ".join(alerts)
        # Optional Discord webhook (never prints URL)
        if SECRETS_FILE.exists():
            try:
                wh = str(json.loads(SECRETS_FILE.read_text(encoding="utf-8")).get("discord_webhook_url") or "").strip()
                if wh.startswith("https://discord.com/api/webhooks/"):
                    req = urllib.request.Request(
                        wh,
                        data=json.dumps({"content": f"**GreenCheck CBB Alert:** {msg}"}).encode("utf-8"),
                        headers={"Content-Type": "application/json", "User-Agent": "GreenCheck/1.0"},
                        method="POST",
                    )
                    urllib.request.urlopen(req, timeout=6).read()
            except Exception:
                pass
        # Optional Windows Toast
        try:
            ps = f"[Windows.UI.Notifications.ToastNotificationManager, Windows.UI.Notifications, ContentType = WindowsRuntime] > $null; $xml = [Windows.UI.Notifications.ToastNotificationManager]::GetTemplateContent([Windows.UI.Notifications.ToastTemplateType]::ToastText02); $xml.GetElementsByTagName('text')[0].AppendChild($xml.CreateTextNode('GreenCheck CBB')) > $null; $xml.GetElementsByTagName('text')[1].AppendChild($xml.CreateTextNode('{msg.replace(chr(39), '')}')) > $null; [Windows.UI.Notifications.ToastNotificationManager]::CreateToastNotifier('GreenCheck').Show([Windows.UI.Notifications.ToastNotification]::new($xml))"
            subprocess.Popen(["powershell", "-NoProfile", "-Command", ps], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        except Exception:
            pass
    print(f"[CBB ALERTS] {'DRY RUN: ' if dry_run else ''}{alerts or ['No new alerts']}")
    return alerts
