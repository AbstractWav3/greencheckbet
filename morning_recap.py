#!/usr/bin/env python3
"""
GreenCheck Daily Morning Recap Brief v2.0 (0 Odds API Credits!)
Reports BOTH Yesterday-only and Cumulative All-Time NBA + NFL + NHL ledgers,
accuracy/Brier/bias drift, matched CLV beat rate %, quarantined markets,
stale-board warnings, personal placed bet P&L, Accuracy-First top 3 spots
(or honest NO PLAY), and remaining Odds API budget (never printing the API key).
"""
import argparse
import csv
import json
import os
from datetime import datetime, timedelta
from typing import Any, Dict, List
from zoneinfo import ZoneInfo

ET_TZ = ZoneInfo("America/New_York")
BASE_DIR = os.path.dirname(os.path.abspath(__file__))
REPORTS_DIR = os.path.join(BASE_DIR, "reports")
RECAP_MD = os.path.join(REPORTS_DIR, "morning_recap.md")
BUDGET_P = os.path.join(BASE_DIR, "cache", "odds_api", "budget.json")
SHRINK_P = os.path.join(BASE_DIR, "cache", "market_shrinkage.json")
ALL_JSON = os.path.join(REPORTS_DIR, "all_latest.json")
BETS_JSON = os.path.join(BASE_DIR, "placed_bets.json")


def _read_csv(path: str) -> List[Dict[str, str]]:
    if not os.path.exists(path):
        return []
    with open(path, "r", encoding="utf-8", errors="ignore", newline="") as f:
        return list(csv.DictReader(f))


def _norm_date(s: str) -> str:
    return str(s or "").replace("-", "").strip()[:8]


def _load_ledger_stats(files: List[tuple], yest_ymd: str) -> Dict[str, Any]:
    w = l = p = pending = old_pending = clv_n = clv_pos = 0
    yw = yl = yp = 0
    y_units = 0.0
    units = 0.0
    clv_sum = 0.0
    sq_err_sum = 0.0
    p_sum = 0.0
    y_sum = 0.0
    n_prob = 0
    by_sport: Dict[str, Dict[str, Any]] = {
        "NBA": {"w": 0, "l": 0, "u": 0.0, "yw": 0, "yl": 0, "yu": 0.0},
        "NFL": {"w": 0, "l": 0, "u": 0.0, "yw": 0, "yl": 0, "yu": 0.0},
        "NHL": {"w": 0, "l": 0, "u": 0.0, "yw": 0, "yl": 0, "yu": 0.0},
        "CBB": {"w": 0, "l": 0, "u": 0.0, "yw": 0, "yl": 0, "yu": 0.0},
    }
    wins_list, loss_list = [], []
    stuck_rows: List[str] = []
    today_ymd = datetime.now(ET_TZ).strftime("%Y%m%d")
    for sport, fn, res_col, u_col, clv_cols, prob_col in files:
        for r in _read_csv(os.path.join(BASE_DIR, fn)):
            res = str(r.get(res_col) or "").upper()
            d_ymd = _norm_date(r.get("date") or "")
            is_yest = d_ymd == yest_ymd
            # Read unified CLV columns — skip 0.00 self-matches from denominator!
            for cc in clv_cols:
                clv_raw = str(r.get(cc) or "").replace("%", "").replace("+", "").strip()
                if clv_raw and clv_raw not in ("-", "—", "None", "nan"):
                    try:
                        cv = float(clv_raw)
                        if abs(cv) < 0.01:
                            break
                        clv_n += 1
                        clv_sum += cv
                        if cv > 0:
                            clv_pos += 1
                        break
                    except ValueError:
                        pass
            if res in ("WIN", "W"):
                w += 1
                by_sport[sport]["w"] += 1
                try:
                    u = float(r.get(u_col))
                except (ValueError, TypeError):
                    u = 0.91
                units += u
                by_sport[sport]["u"] += u
                if is_yest:
                    yw += 1
                    y_units += u
                    by_sport[sport]["yw"] += 1
                    by_sport[sport]["yu"] += u
                wins_list.append((u, f"[{sport}] {r.get('player') or r.get('matchup')} {r.get('pick') or r.get('side','')}"))
                pv_raw = r.get(prob_col)
                if pv_raw not in (None, "", "-"):
                    try:
                        pv = float(str(pv_raw).replace("%", ""))
                        if pv > 1.0:
                            pv /= 100.0
                        sq_err_sum += (pv - 1.0) ** 2
                        p_sum += pv
                        y_sum += 1.0
                        n_prob += 1
                    except ValueError:
                        pass
            elif res in ("LOSS", "L"):
                l += 1
                by_sport[sport]["l"] += 1
                try:
                    u = float(r.get(u_col))
                except (ValueError, TypeError):
                    u = -1.0
                units += u
                by_sport[sport]["u"] += u
                if is_yest:
                    yl += 1
                    y_units += u
                    by_sport[sport]["yl"] += 1
                    by_sport[sport]["yu"] += u
                loss_list.append((u, f"[{sport}] {r.get('player') or r.get('matchup')} {r.get('pick') or r.get('side','')}"))
                pv_raw = r.get(prob_col)
                if pv_raw not in (None, "", "-"):
                    try:
                        pv = float(str(pv_raw).replace("%", ""))
                        if pv > 1.0:
                            pv /= 100.0
                        sq_err_sum += pv ** 2
                        p_sum += pv
                        n_prob += 1
                    except ValueError:
                        pass
            elif res in ("PUSH", "P"):
                p += 1
                if is_yest:
                    yp += 1
            elif res in ("VOID", "DNP"):
                pass
            else:
                pending += 1
                if d_ymd and d_ymd < today_ymd:
                    old_pending += 1
                    if len(stuck_rows) < 8:
                        stuck_rows.append(f"[{sport}] {d_ymd} {r.get('player') or r.get('matchup')} {r.get('market','')}")
    wins_list.sort(reverse=True)
    loss_list.sort()
    brier = round(sq_err_sum / n_prob, 4) if n_prob else None
    bias_pp = round((p_sum - y_sum) / n_prob * 100.0, 1) if n_prob else None
    hit_pct = round(100.0 * w / (w + l), 1) if (w + l) else None
    y_hit_pct = round(100.0 * yw / (yw + yl), 1) if (yw + yl) else None
    return {
        "w": w, "l": l, "p": p, "pending": pending, "old_pending": old_pending, "stuck_rows": stuck_rows,
        "units": round(units, 2), "hit_pct": hit_pct,
        "yw": yw, "yl": yl, "yp": yp, "y_units": round(y_units, 2), "y_hit_pct": y_hit_pct,
        "by_sport": by_sport, "brier": brier, "bias_pp": bias_pp,
        "clv_n": clv_n, "clv_beat_pct": round(100.0 * clv_pos / clv_n, 1) if clv_n else None,
        "clv_avg": round(clv_sum / clv_n, 2) if clv_n else None,
        "best": wins_list[:3], "worst": loss_list[:3],
    }


def _stale_board_warnings(now_et: datetime) -> List[str]:
    warns: List[str] = []
    for label, fn in (("all_latest.json", "all_latest.json"), ("nfl_latest.json", "nfl_latest.json"), ("nhl_latest.json", "nhl_latest.json"), ("cbb_latest.json", "cbb_latest.json")):
        fp = os.path.join(REPORTS_DIR, fn)
        if not os.path.exists(fp):
            warns.append(f"{label} missing")
            continue
        age_h = (datetime.now().timestamp() - os.path.getmtime(fp)) / 3600.0
        if age_h >= 4.0:
            ts = datetime.fromtimestamp(os.path.getmtime(fp), tz=ET_TZ).strftime("%b %d %I:%M %p ET")
            warns.append(f"{label} is stale ({age_h:.1f}h old, {ts})")
    return warns


def _personal_bets_summary() -> Dict[str, Any]:
    if not os.path.exists(BETS_JSON):
        return {"count": 0, "w": 0, "l": 0, "pending": 0, "profit": 0.0}
    try:
        bets = json.load(open(BETS_JSON, encoding="utf-8"))
    except Exception:
        return {"count": 0, "w": 0, "l": 0, "pending": 0, "profit": 0.0}
    w = sum(1 for b in bets if b.get("status") == "W")
    l = sum(1 for b in bets if b.get("status") == "L")
    pend = sum(1 for b in bets if b.get("status") == "PENDING")
    prof = sum(float(b.get("profit") or 0.0) for b in bets if b.get("status") in ("W", "L"))
    return {"count": len(bets), "w": w, "l": l, "pending": pend, "profit": round(prof, 2)}


def generate_recap() -> str:
    now_et = datetime.now(ET_TZ)
    yest_et = now_et - timedelta(days=1)
    yest_ymd = yest_et.strftime("%Y%m%d")
    files = [
        ("NBA", "history.csv", "outcome", "pnl_1u", ("clv_prob_pp", "clv_pct"), "win_prob"),
        ("NBA", "game_history.csv", "outcome", "pnl_1u", ("clv_prob_pp", "clv_pct"), "win_prob"),
        ("NFL", "nfl_history.csv", "result", "pnl_units", ("clv_pct",), "win_prob_pct"),
        ("NFL", "nfl_game_history.csv", "result", "pnl_units", ("clv_pct",), "win_prob_pct"),
        ("NHL", "nhl_history.csv", "result", "pnl_units", ("clv_pp",), "win_prob_pct"),
        ("NHL", "nhl_game_history.csv", "result", "pnl_units", ("clv_pp",), "win_prob_pct"),
        ("CBB", "cbb_game_history.csv", "result", "pnl_units", ("clv_pp", "clv_pct"), "win_prob_pct"),
    ]
    st = _load_ledger_stats(files, yest_ymd)
    pb = _personal_bets_summary()
    rem = "?"
    if os.path.exists(BUDGET_P):
        try:
            bd = json.load(open(BUDGET_P, encoding="utf-8"))
            rem = f"{bd.get('remaining', '?')} / 500 (today: {bd.get('day_used', 0)})"
        except Exception:
            pass

    paused_mkts: List[str] = []
    try:
        import sniper_gate as sg
        for sp in ("NBA", "NFL", "NHL", "CBB"):
            for mk, info in sg.load_market_roi_stats(sp).items():
                if info[0] == "PAUSED":
                    paused_mkts.append(f"{sp}_{mk} ({info[2]:.0f}% hit, {info[1]:+.1f}% ROI, n={info[3]})")
            for mk, info in sg.load_game_market_roi_stats(sp).items():
                if info[0] == "PAUSED":
                    paused_mkts.append(f"{sp}_G_{mk} ({info[2]:.0f}% hit, {info[1]:+.1f}% ROI, n={info[3]})")
    except Exception:
        pass

    top3 = []
    if os.path.exists(ALL_JSON):
        try:
            all_plays = json.load(open(ALL_JSON, encoding="utf-8")).get("plays") or []
            filtered = []
            for p in all_plays:
                fl = str(p.get("flag") or "").upper()
                if "VERIFY STRIKE" in fl or "LONGSHOT" in fl or "OUTLIER" in fl:
                    continue
                if str(p.get("prop_type") or "Standard") != "Standard":
                    continue
                if str(p.get("pick_bucket") or "").upper() == "PAPER":
                    continue
                try:
                    _od_v = float(str(p.get("odds") or -110).replace("+", ""))
                    if _od_v > 125.0 or _od_v < -155.0:
                        continue
                except Exception:
                    pass
                edge_v = float(p.get("edge_pct") or 0.0)
                if edge_v >= 12.0 and int(p.get("n_books_agree") or 0) < 2:
                    continue
                filtered.append(p)
            top3 = filtered[:3]
        except Exception:
            pass

    stale_warns = _stale_board_warnings(now_et)
    clv_str = f"{st['clv_beat_pct']}% (avg {st['clv_avg']:+.2f}pp, n={st['clv_n']})" if st["clv_beat_pct"] is not None else "Pending closing snapshots"
    cal_str = f"Brier `{st['brier']}` · Bias `{st['bias_pp']:+}pp`" if st["brier"] is not None else "Pending"
    y_str = f"`{st['yw']}-{st['yl']}-{st['yp']}` ({st['y_hit_pct']}% hit, `{st['y_units']:+.2f}u`)" if (st["yw"] + st["yl"] + st["yp"]) > 0 else "`0-0-0` (no graded games)"
    _cum_hit = f"{st['hit_pct']}% hit" if st["hit_pct"] is not None else "n/a"
    lines = [
        f"# GreenCheck Morning Recap — {now_et.strftime('%a, %b %d, %Y · %I:%M %p ET')}",
        "",
        f"- **Yesterday ({yest_et.strftime('%b %d')}):** {y_str}",
        f"  - NBA: `{st['by_sport']['NBA']['yw']}-{st['by_sport']['NBA']['yl']}` (`{st['by_sport']['NBA']['yu']:+.2f}u`) | NFL: `{st['by_sport']['NFL']['yw']}-{st['by_sport']['NFL']['yl']}` (`{st['by_sport']['NFL']['yu']:+.2f}u`) | NHL: `{st['by_sport']['NHL']['yw']}-{st['by_sport']['NHL']['yl']}` (`{st['by_sport']['NHL']['yu']:+.2f}u`) | CBB: `{st['by_sport']['CBB']['yw']}-{st['by_sport']['CBB']['yl']}` (`{st['by_sport']['CBB']['yu']:+.2f}u`)",
        f"- **Cumulative Ledger (All 4 Sports):** `{st['w']}-{st['l']}-{st['p']}` ({_cum_hit}, `{st['units']:+.2f}u`) · Pending: `{st['pending']}` (older backlog: `{st['old_pending']}`)",
        f"  - NBA: `{st['by_sport']['NBA']['w']}-{st['by_sport']['NBA']['l']}` (`{st['by_sport']['NBA']['u']:+.2f}u`) | NFL: `{st['by_sport']['NFL']['w']}-{st['by_sport']['NFL']['l']}` (`{st['by_sport']['NFL']['u']:+.2f}u`) | NHL: `{st['by_sport']['NHL']['w']}-{st['by_sport']['NHL']['l']}` (`{st['by_sport']['NHL']['u']:+.2f}u`) | CBB: `{st['by_sport']['CBB']['w']}-{st['by_sport']['CBB']['l']}` (`{st['by_sport']['CBB']['u']:+.2f}u`)",
        f"- **Calibration:** {cal_str}",
        f"- **CLV Beat Rate:** `{clv_str}`",
        f"- **Personal Placed Bets:** `{pb['w']}-{pb['l']}` (`${pb['profit']:+.2f}`) · Open: `{pb['pending']}`",
        f"- **Odds API Credits Remaining:** **`{rem}`**",
    ]
    if stale_warns:
        lines += ["", "## Stale Board Warnings"] + [f"- {w}" for w in stale_warns]
    if st["old_pending"] > 0:
        lines += ["", f"## STUCK_GRADE Alert ({st['old_pending']} older than today ET)"] + [f"- `{s}`" for s in st["stuck_rows"]]
        if st["old_pending"] > len(st["stuck_rows"]):
            lines.append(f"- *...and {st['old_pending'] - len(st['stuck_rows'])} more — run `grade_all.py --full-refresh`*")
    if paused_mkts:
        lines += ["", "## Quarantined / Paper-Only Markets"] + [f"- `{m}`" for m in paused_mkts]
    lines += ["", "## Top 3 Accuracy-First Spots Today"]
    for i, p in enumerate(top3, 1):
        lines.append(f"{i}. **[{p['sport']}] {p.get('player') or p['matchup']}** — `{p['pick']}` ({p['venue']}, Edge **`+{p['edge_pct']}%`**, Grade **`{p['grade']}`**)")
    if not top3:
        lines.append("- **NO PLAY** — no unflagged standard plays currently clear the accuracy-first gate (price `-155`..`+125`, edge cap `<12%` single-book, non-quarantined market).")
    if st["best"]:
        lines += ["", "## Biggest Graded Wins"] + [f"- `{u:+.2f}u` {lbl}" for u, lbl in st["best"]]
    if st["worst"]:
        lines += ["", "## Biggest Graded Misses"] + [f"- `{u:+.2f}u` {lbl}" for u, lbl in st["worst"]]

    txt = "\n".join(lines) + "\n"
    os.makedirs(REPORTS_DIR, exist_ok=True)
    with open(RECAP_MD, "w", encoding="utf-8") as f:
        f.write(txt)
    print(txt)
    print(f"Saved Morning Recap to: {RECAP_MD}")
    return txt


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--self-test", action="store_true")
    args = ap.parse_args()
    if args.self_test:
        out = generate_recap()
        assert "GreenCheck Morning Recap" in out and "Odds API Credits Remaining" in out
    else:
        generate_recap()
