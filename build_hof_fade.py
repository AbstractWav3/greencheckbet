"""Build strictly sport-specific Hall of Fame (Ole Reliable) & Wall of Fade (Hall of Shame)
leaderboards for NBA and NFL using REAL full-season ESPN game logs (cached, 0 Odds API credits)
merged with settled history CSVs (`history.csv`, `nfl_history.csv`).

NHL keeps its own built-in full-season leaderboard in nhl_model.py (`cache/nhl_prop_streaks.json`).
Outputs:
  - cache/hof_fade_nba.json  (ONLY NBA player props)
  - cache/hof_fade_nfl.json  (ONLY NFL player props)
"""
from __future__ import annotations

import csv
import json
import time
from datetime import datetime
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple
from zoneinfo import ZoneInfo

import requests

ET_TZ = ZoneInfo("America/New_York")
ROOT = Path(__file__).resolve().parent
REPORTS = ROOT / "reports"
CACHE = ROOT / "cache"
LOG_CACHE = CACHE / "hof_fade_logs"

ESPN_NBA_LOG = "https://site.web.api.espn.com/apis/common/v3/sports/basketball/nba/athletes/{aid}/gamelog"
ESPN_NFL_LOG = "https://site.web.api.espn.com/apis/common/v3/sports/football/nfl/athletes/{aid}/gamelog"
HEADERS = {"User-Agent": "Mozilla/5.0"}


def _streak_label(hits_newest_first: List[bool]) -> str:
    if not hits_newest_first:
        return "—"
    first = hits_newest_first[0]
    n = 0
    for h in hits_newest_first:
        if h == first:
            n += 1
        else:
            break
    return f"{'W' if first else 'L'}{n}"


def _read_csv_hist(filename: str) -> Dict[Tuple[str, str, str, str], List[int]]:
    out: Dict[Tuple[str, str, str, str], List[int]] = {}
    p = ROOT / filename
    if not p.exists():
        return out
    try:
        with p.open("r", encoding="utf-8", errors="ignore", newline="") as f:
            for r in csv.DictReader(f):
                res = str(r.get("outcome") or r.get("result") or "").strip().upper()
                if res not in ("WIN", "LOSS", "W", "L"):
                    continue
                pl = str(r.get("player") or "").strip().lower()
                mkt = str(r.get("market") or "").strip().upper()
                sd = str(r.get("side") or "").strip().upper()
                try:
                    ln = f"{float(r.get('line') or 0):.1f}"
                except ValueError:
                    ln = "0.0"
                out.setdefault((pl, mkt, sd, ln), []).append(1 if res in ("WIN", "W") else 0)
    except Exception:
        pass
    return out


def _fetch_gamelog_cached(sport: str, athlete_id: str, ttl_sec: int = 21600) -> Optional[Dict[str, Any]]:
    if not athlete_id:
        return None
    LOG_CACHE.mkdir(parents=True, exist_ok=True)
    cp = LOG_CACHE / f"{sport}_{athlete_id}.json"
    if cp.exists() and (time.time() - cp.stat().st_mtime) < ttl_sec:
        try:
            return json.loads(cp.read_text(encoding="utf-8"))
        except Exception:
            pass
    url = (ESPN_NBA_LOG if sport == "nba" else ESPN_NFL_LOG).format(aid=athlete_id)
    try:
        r = requests.get(url, headers=HEADERS, timeout=10)
        if r.status_code == 200:
            js = r.json()
            cp.write_text(json.dumps(js), encoding="utf-8")
            return js
    except Exception:
        pass
    return None


def _extract_espn_nba_series(js: Optional[Dict[str, Any]], market: str) -> List[float]:
    """Return chronological (oldest -> newest) full-season NBA stat series for market."""
    if not js:
        return []
    labels = [str(x).upper() for x in (js.get("labels") or [])]
    idx = {lb: i for i, lb in enumerate(labels)}

    def _num(stats_row: List[Any], key: str) -> Optional[float]:
        i = idx.get(key)
        if i is None or i >= len(stats_row):
            return None
        val = str(stats_row[i]).split("-")[0].strip()
        try:
            return float(val)
        except ValueError:
            return None

    events_nf: List[List[Any]] = []
    for st in (js.get("seasonTypes") or []):
        nm = str(st.get("displayName") or "").lower()
        if "2026-27" not in nm or "regular" not in nm:
            continue
        for cat in (st.get("categories") or []):
            for ev in (cat.get("events") or []):
                row = ev.get("stats") or []
                if row:
                    events_nf.append(row)
        break

    out_nf: List[float] = []
    for row in events_nf:
        pts = _num(row, "PTS")
        reb = _num(row, "REB")
        ast = _num(row, "AST")
        blk = _num(row, "BLK")
        stl = _num(row, "STL")
        tov = _num(row, "TO")
        tpm = _num(row, "3PT")
        if market == "PTS" and pts is not None:
            out_nf.append(pts)
        elif market == "REB" and reb is not None:
            out_nf.append(reb)
        elif market == "AST" and ast is not None:
            out_nf.append(ast)
        elif market == "3PM" and tpm is not None:
            out_nf.append(tpm)
        elif market == "BLK" and blk is not None:
            out_nf.append(blk)
        elif market == "STL" and stl is not None:
            out_nf.append(stl)
        elif market == "TOV" and tov is not None:
            out_nf.append(tov)
        elif market == "PRA" and None not in (pts, reb, ast):
            out_nf.append(pts + reb + ast)
        elif market == "PR" and None not in (pts, reb):
            out_nf.append(pts + reb)
        elif market == "PA" and None not in (pts, ast):
            out_nf.append(pts + ast)
        elif market == "RA" and None not in (reb, ast):
            out_nf.append(reb + ast)
        elif market == "DD" and None not in (pts, reb, ast):
            dd = sum(1 for v in (pts, reb, ast, blk or 0.0, stl or 0.0) if v >= 10.0) >= 2
            out_nf.append(1.0 if dd else 0.0)
        elif market == "TD" and None not in (pts, reb, ast):
            td = sum(1 for v in (pts, reb, ast, blk or 0.0, stl or 0.0) if v >= 10.0) >= 3
            out_nf.append(1.0 if td else 0.0)
    return list(reversed(out_nf))


def _extract_espn_nfl_series(js: Optional[Dict[str, Any]], market: str) -> List[float]:
    """Return chronological (oldest -> newest) full-season NFL stat series for market."""
    if not js:
        return []
    labels = [str(x).upper() for x in (js.get("labels") or [])]
    # Note: NFL gamelogs sometimes duplicate labels (YDS for pass/rush/rec) — map via names[]!
    names = [str(x).lower() for x in (js.get("names") or [])]
    idx_n = {nm: i for i, nm in enumerate(names)}
    idx_l = {lb: i for i, lb in enumerate(labels)}

    events_nf: List[List[Any]] = []
    for st in (js.get("seasonTypes") or []):
        nm = str(st.get("displayName") or "").lower()
        if "2026" not in nm or "regular" not in nm:
            continue
        for cat in (st.get("categories") or []):
            for ev in (cat.get("events") or []):
                row = ev.get("stats") or []
                if row:
                    events_nf.append(row)
        break

    def _f(row: List[Any], *keys: str) -> Optional[float]:
        for k in keys:
            i = idx_n.get(k)
            if i is None:
                i = idx_l.get(k.upper())
            if i is not None and i < len(row):
                try:
                    return float(str(row[i]).replace(",", "").strip())
                except ValueError:
                    pass
        return None

    out_nf: List[float] = []
    for row in events_nf:
        v: Optional[float] = None
        if market == "PASS_YDS":
            v = _f(row, "passingyards")
        elif market == "RUSH_YDS":
            v = _f(row, "rushingyards")
        elif market == "REC_YDS":
            v = _f(row, "receivingyards")
        elif market == "REC":
            v = _f(row, "receptions", "rec")
        elif market == "PASS_TD":
            v = _f(row, "passingtouchdowns")
        elif market == "ANYTIME_TD":
            rt = _f(row, "rushingtouchdowns") or 0.0
            ct = _f(row, "receivingtouchdowns") or 0.0
            v = rt + ct
        if v is not None:
            out_nf.append(v)
    return list(reversed(out_nf))


def _latest_nba_json() -> Dict[str, Any]:
    cands = sorted([p for p in REPORTS.glob("????-??-??.json") if p.is_file()], reverse=True)
    for p in cands:
        try:
            d = json.loads(p.read_text(encoding="utf-8"))
            if d.get("props"):
                return d
        except Exception:
            continue
    return {}


def _eval_side(vals_chrono: List[float], line: float, side: str) -> Tuple[int, int, List[int], str]:
    clean = [float(v) for v in vals_chrono if v is not None and abs(float(v) - line) > 1e-6]
    hits_c = [1 if (v > line if side == "OVER" else v < line) else 0 for v in clean]
    hits = sum(hits_c)
    gp = len(hits_c)
    streak = _streak_label([bool(h) for h in reversed(hits_c)])
    return hits, gp, hits_c, streak


def _pick_distinct_top5(
    candidates: List[Dict[str, Any]],
    reverse_rate: bool,
    exclude_players: set,
) -> List[Dict[str, Any]]:
    ordered = sorted(
        candidates,
        key=lambda x: (
            -x["hit_rate_pct"] if reverse_rate else x["hit_rate_pct"],
            -x["hits"] if reverse_rate else -x["misses"],
            -x["gp"],
        ),
    )
    picked: List[Dict[str, Any]] = []
    used = set(exclude_players)
    for c in ordered:
        pk = c["player"].strip().lower()
        if pk in used:
            continue
        used.add(pk)
        picked.append(c)
        if len(picked) >= 5:
            break
    return picked


def build_nba_hof_fade() -> Dict[str, Any]:
    d = _latest_nba_json()
    props = d.get("props") or []
    hist = _read_csv_hist("history.csv")
    cands: List[Dict[str, Any]] = []
    max_gp = 0
    for p in props:
        aid = str(p.get("athlete_id") or "")
        mkt = str(p.get("market") or "").strip().upper()
        full_vals = _extract_espn_nba_series(_fetch_gamelog_cached("nba", aid), mkt) if aid else []
        fallback = p.get("l10_vals") or []
        vals = full_vals if len(full_vals) > len(fallback) else fallback
        if len(vals) < 5:
            continue
        max_gp = max(max_gp, len(vals))
        pl = str(p.get("player") or "").strip()
        tm = str(p.get("team") or "").strip()
        ln = float(p.get("line") or 0)
        hs = f"https://a.espncdn.com/i/headshots/nba/players/full/{aid}.png" if aid else ""
        for sd in ("OVER", "UNDER"):
            hits, gp, hits_c, streak = _eval_side(vals, ln, sd)
            h_list = hist.get((pl.lower(), mkt, sd, f"{ln:.1f}")) or []
            cands.append({
                "sport": "NBA",
                "player": pl, "team": tm, "market": mkt, "side": sd, "line": ln,
                "headshot_url": hs,
                "gp": gp, "hits": hits, "misses": gp - hits,
                "hit_rate_pct": round(100.0 * hits / max(gp, 1), 1),
                "l10_hit_cnt": sum(hits_c[-10:]),
                "l10_hits": hits_c[-10:],
                "streak": streak,
                "on_slate": True,
                "hist_rec": f"{sum(h_list)}-{len(h_list) - sum(h_list)}" if h_list else "",
            })

    hof = _pick_distinct_top5(cands, reverse_rate=True, exclude_players=set())
    hof_players = {x["player"].strip().lower() for x in hof}
    fade = _pick_distinct_top5(cands, reverse_rate=False, exclude_players=hof_players)
    win_lbl = f"2026–27 ESPN game logs (up to {max_gp} GP + tracked bets)" if max_gp > 10 else "Last 10 ESPN logs + tracked bets"
    payload = {
        "sport": "NBA",
        "updated_et": datetime.now(ET_TZ).strftime("%b %d · %I:%M %p ET").lstrip("0"),
        "window_label": win_lbl,
        "hof": hof,
        "fade": fade,
    }
    CACHE.mkdir(parents=True, exist_ok=True)
    (CACHE / "hof_fade_nba.json").write_text(json.dumps(payload, indent=2), encoding="utf-8")
    return payload


def build_nfl_hof_fade() -> Dict[str, Any]:
    p_file = REPORTS / "nfl_latest.json"
    d = json.loads(p_file.read_text(encoding="utf-8")) if p_file.exists() else {}
    props = d.get("props") or []
    hist = _read_csv_hist("nfl_history.csv")
    cands: List[Dict[str, Any]] = []
    max_gp = 0
    for p in props:
        aid = str(p.get("athlete_id") or "")
        mkt = str(p.get("market") or "").strip().upper()
        full_vals = _extract_espn_nfl_series(_fetch_gamelog_cached("nfl", aid), mkt) if aid else []
        fallback = p.get("last10") or []
        vals = full_vals if len(full_vals) > len(fallback) else fallback
        if len(vals) < 4:
            continue
        max_gp = max(max_gp, len(vals))
        pl = str(p.get("player") or "").strip()
        tm = str(p.get("team") or "").strip()
        ln = float(p.get("line") or 0)
        hs = str(p.get("headshot_url") or "")
        for sd in ("OVER", "UNDER"):
            hits, gp, hits_c, streak = _eval_side(vals, ln, sd)
            h_list = hist.get((pl.lower(), mkt, sd, f"{ln:.1f}")) or []
            cands.append({
                "sport": "NFL",
                "player": pl, "team": tm, "market": mkt.replace("_", " "), "side": sd, "line": ln,
                "headshot_url": hs,
                "gp": gp, "hits": hits, "misses": gp - hits,
                "hit_rate_pct": round(100.0 * hits / max(gp, 1), 1),
                "l10_hit_cnt": sum(hits_c[-10:]),
                "l10_hits": hits_c[-10:],
                "streak": streak,
                "on_slate": True,
                "hist_rec": f"{sum(h_list)}-{len(h_list) - sum(h_list)}" if h_list else "",
            })

    hof = _pick_distinct_top5(cands, reverse_rate=True, exclude_players=set())
    hof_players = {x["player"].strip().lower() for x in hof}
    fade = _pick_distinct_top5(cands, reverse_rate=False, exclude_players=hof_players)
    win_lbl = f"2026 ESPN game logs (up to {max_gp} GP + tracked bets)" if max_gp > 10 else "Last 10 ESPN logs + tracked bets"
    payload = {
        "sport": "NFL",
        "updated_et": datetime.now(ET_TZ).strftime("%b %d · %I:%M %p ET").lstrip("0"),
        "window_label": win_lbl,
        "hof": hof,
        "fade": fade,
    }
    CACHE.mkdir(parents=True, exist_ok=True)
    (CACHE / "hof_fade_nfl.json").write_text(json.dumps(payload, indent=2), encoding="utf-8")
    return payload


def build_all() -> Tuple[Dict[str, Any], Dict[str, Any]]:
    nba = build_nba_hof_fade()
    nfl = build_nfl_hof_fade()
    print(
        f"NBA HOF={len(nba['hof'])} Fade={len(nba['fade'])} ({nba['window_label']}) | "
        f"NFL HOF={len(nfl['hof'])} Fade={len(nfl['fade'])} ({nfl['window_label']})"
    )
    return nba, nfl


if __name__ == "__main__":
    build_all()
