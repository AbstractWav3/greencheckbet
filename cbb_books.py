#!/usr/bin/env python3
"""
Multi-Sportsbook & Prediction-Market Game-Line Aggregator for Men's CBB.
Covers EVERY venue already wired into GreenCheck (zero secrets printed):
  - Novig v3 Public API (league=NCAAB, fee-adjusted taker asks, $0 / 0 credits)
  - Polymarket Gamma API (tag_slug=ncaa-basketball, $0 / 0 credits)
  - The Odds API v4 (basketball_ncaab: FanDuel, BetMGM, Caesars, BetRivers, DraftKings, etc.)
    -> Strictly gated behind enable_odds_api=True with 6-hour disk cache!
"""
from __future__ import annotations

import json
import math
import os
import re
import time
import unicodedata
from datetime import datetime
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple
from zoneinfo import ZoneInfo

import requests

ET_TZ = ZoneInfo("America/New_York")
ROOT = Path(__file__).resolve().parent
CACHE_DIR = ROOT / "cache" / "cbb"
ODDS_CACHE_DIR = ROOT / "cache" / "odds_api"
SECRETS_FILE = ROOT / "secrets.json"

HEADERS = {"User-Agent": "GreenCheckProps/1.0", "Accept": "application/json"}
NOVIG_BASE = "https://api.novig.com/v3/public"
PM_BASE = "https://gamma-api.polymarket.com"
ODDS_API_URL = "https://api.the-odds-api.com/v4/sports/basketball_ncaab/odds/"

BOOK_TITLE_MAP = {
    "draftkings": "DraftKings",
    "fanduel": "FanDuel",
    "betmgm": "BetMGM",
    "williamhill_us": "Caesars",
    "caesars": "Caesars",
    "betrivers": "BetRivers",
    "espnbet": "ESPNBet",
    "fanatics": "Fanatics",
    "bovada": "Bovada",
    "betonlineag": "BetOnline",
    "lowvig": "LowVig",
    "mybookieag": "MyBookie",
    "pinnacle": "Pinnacle",
    "ballybet": "BallyBet",
    "hardrockbet": "HardRock",
}


def _clip(v: float, lo: float, hi: float) -> float:
    return max(lo, min(hi, float(v)))


def _safe_float(v: Any) -> Optional[float]:
    try:
        if v is None or v == "":
            return None
        fv = float(str(v).replace("+", "").strip())
        return fv if math.isfinite(fv) else None
    except Exception:
        return None


def _prob_to_am_int(p: float) -> int:
    p = _clip(p, 0.01, 0.99)
    if p >= 0.5:
        v = int(round(-100.0 * p / (1.0 - p)))
        return 100 if v == -100 else v
    return int(round(100.0 * (1.0 - p) / p))


def _norm_txt(s: Any) -> str:
    t = unicodedata.normalize("NFKD", str(s or "")).encode("ascii", "ignore").decode("ascii").lower()
    t = t.replace("&", " ").replace("'", "").replace("’", "").replace(".", " ").replace("-", " ")
    t = re.sub(r"\b(university|college|the|at|of)\b", " ", t)
    t = re.sub(r"\bstate\b", "st", t)
    t = re.sub(r"\bsaint\b", "st", t)
    t = re.sub(r"[^a-z0-9 ]+", " ", t)
    return re.sub(r"\s+", " ", t).strip()


def _team_tokens(name: Any) -> set[str]:
    s = _norm_txt(name)
    alias = {"uconn": "connecticut", "ole miss": "mississippi", "pitt": "pittsburgh", "umass": "massachusetts", "nc st": "n c st"}
    for k, v in alias.items():
        s = re.sub(rf"\b{re.escape(k)}\b", v, s)
    return {w for w in s.split() if len(w) >= 3 and w not in {"and", "for", "new"}}


def _pair_score(espn_a: str, espn_h: str, cand_a: str, cand_h: str) -> float:
    ea = _norm_txt(espn_a)
    eh = _norm_txt(espn_h)
    ca = _norm_txt(cand_a)
    ch = _norm_txt(cand_h)
    if not ea or not eh or not ca or not ch:
        return 0.0

    def _sim(x: str, y: str) -> float:
        if x == y:
            return 1.0
        if (len(x) >= 5 and x in y) or (len(y) >= 5 and y in x):
            return 0.85
        tx, ty = _team_tokens(x), _team_tokens(y)
        if not tx or not ty:
            return 0.0
        inter = len(tx & ty)
        if inter == 0:
            return 0.0
        return inter / max(len(tx), len(ty))

    sa, sh = _sim(ea, ca), _sim(eh, ch)
    if sa >= 0.5 and sh >= 0.5:
        return 0.5 * (sa + sh)
    return 0.0


def _cached_json(url: str, cache_path: Path, ttl_sec: int = 240, timeout: int = 12) -> Optional[Any]:
    cache_path.parent.mkdir(parents=True, exist_ok=True)
    if cache_path.exists() and (time.time() - cache_path.stat().st_mtime) < ttl_sec:
        try:
            return json.loads(cache_path.read_text(encoding="utf-8"))
        except Exception:
            pass
    try:
        r = requests.get(url, headers=HEADERS, timeout=timeout)
        if r.status_code == 200:
            data = r.json()
            cache_path.write_text(json.dumps(data), encoding="utf-8")
            return data
    except Exception:
        pass
    if cache_path.exists():
        try:
            return json.loads(cache_path.read_text(encoding="utf-8"))
        except Exception:
            pass
    return None


def _fee_adj_p(p: float, fee_c: float = 0.03) -> float:
    p = _clip(p, 0.01, 0.99)
    return _clip(p + max(0.0, fee_c) * p * (1.0 - p), 0.01, 0.99)


def _novig_asks(ocs: List[Dict[str, Any]], fee_c: float) -> Tuple[Optional[float], Optional[float]]:
    if len(ocs) != 2:
        return None, None
    bids = []
    asks = []
    for o in ocs:
        b = _safe_float((o.get("bid") or {}).get("price") if isinstance(o.get("bid"), dict) else o.get("bestBid"))
        a = _safe_float((o.get("ask") or {}).get("price") if isinstance(o.get("ask"), dict) else o.get("bestAsk"))
        bids.append(b)
        asks.append(a)
    p0 = asks[0] if (asks[0] is not None and 0.01 < asks[0] < 0.99) else ((1.0 - bids[1]) if (bids[1] is not None and 0.01 < bids[1] < 0.99) else None)
    p1 = asks[1] if (asks[1] is not None and 0.01 < asks[1] < 0.99) else ((1.0 - bids[0]) if (bids[0] is not None and 0.01 < bids[0] < 0.99) else None)
    return (
        _fee_adj_p(p0, fee_c) if p0 is not None else None,
        _fee_adj_p(p1, fee_c) if p1 is not None else None,
    )


def fetch_novig_cbb(date_str: str, ttl_sec: int = 240) -> List[Dict[str, Any]]:
    """Fetch pregame NCAAB events + ML/Spread/Total/1H quotes from Novig public v3 API."""
    CACHE_DIR.mkdir(parents=True, exist_ok=True)
    events_raw = _cached_json(f"{NOVIG_BASE}/catalog/events?league=NCAAB&limit=200", CACHE_DIR / f"novig_events_{date_str}.json", ttl_sec=ttl_sec) or {}
    items = events_raw.get("items") or []
    out: List[Dict[str, Any]] = []
    m_list: List[Dict[str, Any]] = []
    for ev in items:
        eid = str(ev.get("eventId") or "")
        st = str(ev.get("status") or "").upper()
        if not eid or "PREGAME" not in st:
            continue
        ts = _safe_float(ev.get("startsTs"))
        if ts:
            ed = datetime.fromtimestamp(ts / 1000.0, tz=ET_TZ).strftime("%Y%m%d")
            if ed != date_str:
                continue
        desc = str(ev.get("description") or "")
        if " @ " in desc:
            aw, hm = desc.split(" @ ", 1)
        elif " vs " in desc:
            aw, hm = desc.split(" vs ", 1)
        else:
            continue
        m_list.append({"eid": eid, "away": aw.strip(), "home": hm.strip()})

    # Polite batched pull (cap at 150 events so big Saturday slates are covered)
    for info in m_list[:150]:
        eid = info["eid"]
        mk_data = _cached_json(
            f"{NOVIG_BASE}/catalog/markets?event={eid}&marketType=MONEY,SPREAD,TOTAL,MONEY_1H,SPREAD_1H,TOTAL_1H&limit=60",
            CACHE_DIR / f"novig_m_{date_str}_{eid}.json",
            ttl_sec=ttl_sec,
        ) or {}
        rec: Dict[str, Any] = {
            "venue": "Novig",
            "away": info["away"],
            "home": info["home"],
            "ml_home": None, "ml_away": None,
            "spreads": [], "totals": [],
            "h1_spreads": [], "h1_totals": [],
        }
        for m in (mk_data.get("items") or []):
            if str(m.get("status") or "").upper() != "OPEN":
                continue
            mt = str(m.get("marketType") or "").upper()
            ocs = m.get("outcomes") or []
            if len(ocs) != 2:
                continue
            fc = _safe_float(((m.get("fee") or {}).get("preGame") or {}).get("coefficient"))
            p0, p1 = _novig_asks(ocs, fc if fc is not None else 0.03)
            if p0 is None or p1 is None:
                continue
            s0 = str(ocs[0].get("side") or "").upper()
            s1 = str(ocs[1].get("side") or "").upper()
            if mt == "MONEY":
                if s0 == "HOME":
                    rec["ml_home"], rec["ml_away"] = _prob_to_am_int(p0), _prob_to_am_int(p1)
                elif s1 == "HOME":
                    rec["ml_home"], rec["ml_away"] = _prob_to_am_int(p1), _prob_to_am_int(p0)
            elif mt in ("SPREAD", "SPREAD_1H"):
                # Determine home line & odds
                h_line = h_px = a_px = None
                for oc, px, sd in ((ocs[0], p0, s0), (ocs[1], p1, s1)):
                    ms = re.search(r"([+-][0-9]+(?:\.[0-9]+)?)", str(oc.get("name") or ""))
                    if sd == "HOME" and ms:
                        h_line = float(ms.group(1))
                        h_px = px
                    elif sd == "AWAY":
                        a_px = px
                if h_line is not None and h_px is not None and a_px is not None and 0.12 <= h_px <= 0.88 and (h_px + a_px) <= 1.095:
                    tgt = rec["h1_spreads"] if mt.endswith("_1H") else rec["spreads"]
                    tgt.append({"home_line": h_line, "home_odds": _prob_to_am_int(h_px), "away_odds": _prob_to_am_int(a_px)})
            elif mt in ("TOTAL", "TOTAL_1H"):
                st_v = _safe_float(m.get("strike"))
                po = p0 if s0 == "OVER" else (p1 if s1 == "OVER" else None)
                pu = p0 if s0 == "UNDER" else (p1 if s1 == "UNDER" else None)
                if st_v is not None and po is not None and pu is not None and 0.12 <= po <= 0.88 and (po + pu) <= 1.095:
                    tgt = rec["h1_totals"] if mt.endswith("_1H") else rec["totals"]
                    tgt.append({"line": st_v, "over_odds": _prob_to_am_int(po), "under_odds": _prob_to_am_int(pu)})
        if rec["ml_home"] is not None or rec["spreads"] or rec["totals"] or rec["h1_spreads"] or rec["h1_totals"]:
            out.append(rec)
    return out


def fetch_polymarket_cbb(date_str: str, ttl_sec: int = 240) -> List[Dict[str, Any]]:
    """Fetch open NCAA basketball game lines (ML/Spread/Total/1H) from Polymarket Gamma API."""
    CACHE_DIR.mkdir(parents=True, exist_ok=True)
    events: List[Dict[str, Any]] = []
    for offset in (0, 100):
        page = _cached_json(
            f"{PM_BASE}/events?closed=false&limit=100&offset={offset}&tag_slug=ncaa-basketball",
            CACHE_DIR / f"pm_events_{date_str}_{offset}.json",
            ttl_sec=ttl_sec,
        )
        if not isinstance(page, list) or not page:
            break
        events.extend(page)
        if len(page) < 100:
            break

    out: List[Dict[str, Any]] = []
    for ev in events:
        title = str(ev.get("title") or "")
        if " vs. " in title:
            aw, hm = title.split(" vs. ", 1)
        elif " vs " in title:
            aw, hm = title.split(" vs ", 1)
        else:
            continue
        aw, hm = aw.strip(), hm.strip()
        # Match event start/end date (UTC games tip evening ET -> may be +1 day UTC)
        end_s = str(ev.get("endDate") or "")[:10].replace("-", "")
        d_int = int(date_str)
        if end_s.isdigit():
            try:
                ed = datetime.strptime(end_s, "%Y%m%d").date()
                td = datetime.strptime(date_str, "%Y%m%d").date()
                if abs((ed - td).days) > 1:
                    continue
            except Exception:
                pass
        rec: Dict[str, Any] = {
            "venue": "Polymarket",
            "away": aw,
            "home": hm,
            "ml_home": None, "ml_away": None,
            "spreads": [], "totals": [],
            "h1_spreads": [], "h1_totals": [],
        }
        for m in (ev.get("markets") or []):
            if m.get("closed"):
                continue
            # Require real, liquid two-sided Polymarket order book — NEVER fall back to 0%-vig midpoint outcomePrices!
            _liq = _safe_float(m.get("liquidityNum") or m.get("liquidity"))
            _bb = _safe_float(m.get("bestBid"))
            _ba = _safe_float(m.get("bestAsk"))
            if _liq is None or _liq < 500.0:
                continue
            if _bb is None or _ba is None or not (0.02 < _bb < _ba < 0.98):
                continue
            if (_ba - _bb) > 0.08:
                continue
            smt = str(m.get("sportsMarketType") or "").lower()
            try:
                ocs = json.loads(m["outcomes"]) if isinstance(m.get("outcomes"), str) else (m.get("outcomes") or [])
            except Exception:
                continue
            if len(ocs) != 2:
                continue
            # Use executable taker asks only: outcome[0] ask = bestAsk, outcome[1] ask = 1 - bestBid
            p0 = _ba
            p1 = 1.0 - _bb
            if p0 <= 0.02 or p0 >= 0.98 or p1 <= 0.02 or p1 >= 0.98:
                continue
            if smt == "moneyline":
                sc_dir = _pair_score(aw, hm, ocs[0], ocs[1])
                sc_swp = _pair_score(aw, hm, ocs[1], ocs[0])
                if max(sc_dir, sc_swp) < 0.4:
                    continue
                if sc_dir >= sc_swp:
                    rec["ml_away"], rec["ml_home"] = _prob_to_am_int(p0), _prob_to_am_int(p1)
                else:
                    rec["ml_home"], rec["ml_away"] = _prob_to_am_int(p0), _prob_to_am_int(p1)
            elif smt in ("spreads", "first_half_spreads"):
                ln = _safe_float(m.get("line"))
                q = str(m.get("question") or "")
                if ln is None or not (0.15 <= p0 <= 0.85):
                    continue
                sc_home0 = _pair_score(aw, hm, ocs[1], ocs[0])
                sc_away0 = _pair_score(aw, hm, ocs[0], ocs[1])
                if max(sc_home0, sc_away0) < 0.4:
                    continue
                oc0_is_home = sc_home0 >= sc_away0
                h_line = ln if oc0_is_home else -ln
                h_od = _prob_to_am_int(p0) if oc0_is_home else _prob_to_am_int(p1)
                a_od = _prob_to_am_int(p1) if oc0_is_home else _prob_to_am_int(p0)
                if "1st half" in q.lower() or "first_half" in smt:
                    rec["h1_spreads"].append({"home_line": h_line, "home_odds": h_od, "away_odds": a_od})
                else:
                    rec["spreads"].append({"home_line": h_line, "home_odds": h_od, "away_odds": a_od})
            elif smt in ("totals", "first_half_totals"):
                ln = _safe_float(m.get("line"))
                if ln is None or not (0.15 <= p0 <= 0.85):
                    continue
                po = p0 if str(ocs[0]).lower().startswith("over") else p1
                pu = p1 if str(ocs[0]).lower().startswith("over") else p0
                q = str(m.get("question") or "")
                if "1st half" in q.lower() or "first_half" in smt:
                    rec["h1_totals"].append({"line": ln, "over_odds": _prob_to_am_int(po), "under_odds": _prob_to_am_int(pu)})
                else:
                    rec["totals"].append({"line": ln, "over_odds": _prob_to_am_int(po), "under_odds": _prob_to_am_int(pu)})
        if rec["ml_home"] is not None or rec["spreads"] or rec["totals"] or rec["h1_spreads"] or rec["h1_totals"]:
            out.append(rec)
    return out


def fetch_odds_api_cbb(date_str: str, ttl_sec: int = 6 * 3600) -> Tuple[List[Dict[str, Any]], int]:
    """Fetch ALL US sportsbooks (DraftKings, FanDuel, BetMGM, Caesars, BetRivers, etc.) via The Odds API.
    Cached for 6 hours per date so a full D1 slate costs ~3 credits per refresh.
    """
    if not SECRETS_FILE.exists():
        return [], 0
    try:
        key = str(json.loads(SECRETS_FILE.read_text(encoding="utf-8")).get("the_odds_api_key") or "").strip()
    except Exception:
        return [], 0
    if not key:
        return [], 0

    ODDS_CACHE_DIR.mkdir(parents=True, exist_ok=True)
    cp = ODDS_CACHE_DIR / f"ncaab_gamelines_{date_str}.json"
    credits_spent = 0
    data: Optional[List[Dict[str, Any]]] = None
    if cp.exists() and (time.time() - cp.stat().st_mtime) < ttl_sec:
        try:
            data = json.loads(cp.read_text(encoding="utf-8"))
        except Exception:
            data = None
    if data is None:
        try:
            r = requests.get(
                ODDS_API_URL,
                params={
                    "apiKey": key,
                    "regions": "us",
                    "markets": "h2h,spreads,totals",
                    "oddsFormat": "american",
                },
                timeout=15,
            )
            if r.status_code == 200:
                data = r.json()
                credits_spent = int(r.headers.get("x-requests-last") or 3)
                cp.write_text(json.dumps(data), encoding="utf-8")
        except Exception:
            data = []

    out: List[Dict[str, Any]] = []
    for ev in (data or []):
        aw = str(ev.get("away_team") or "")
        hm = str(ev.get("home_team") or "")
        if not aw or not hm:
            continue
        comm = str(ev.get("commence_time") or "")
        if comm:
            try:
                ed = datetime.fromisoformat(comm.replace("Z", "+00:00")).astimezone(ET_TZ).strftime("%Y%m%d")
                if ed != date_str:
                    continue
            except Exception:
                pass
        books_ml: Dict[str, Tuple[int, int]] = {}
        books_sp: Dict[str, Dict[str, Any]] = {}
        books_tot: Dict[str, Dict[str, Any]] = {}
        for bm in (ev.get("bookmakers") or []):
            bkey = str(bm.get("key") or "").lower()
            bname = BOOK_TITLE_MAP.get(bkey, str(bm.get("title") or bkey))
            for mk in (bm.get("markets") or []):
                mk_k = str(mk.get("key") or "")
                ocs = mk.get("outcomes") or []
                if mk_k == "h2h" and len(ocs) == 2:
                    h_o = next((o.get("price") for o in ocs if o.get("name") == hm), None)
                    a_o = next((o.get("price") for o in ocs if o.get("name") == aw), None)
                    if h_o is not None and a_o is not None:
                        books_ml[bname] = (int(h_o), int(a_o))
                elif mk_k == "spreads" and len(ocs) == 2:
                    h_oc = next((o for o in ocs if o.get("name") == hm), None)
                    a_oc = next((o for o in ocs if o.get("name") == aw), None)
                    if h_oc and a_oc and h_oc.get("point") is not None:
                        books_sp[bname] = {
                            "home_line": float(h_oc["point"]),
                            "home_odds": int(h_oc.get("price") or -110),
                            "away_odds": int(a_oc.get("price") or -110),
                        }
                elif mk_k == "totals" and len(ocs) == 2:
                    o_oc = next((o for o in ocs if str(o.get("name")).lower() == "over"), None)
                    u_oc = next((o for o in ocs if str(o.get("name")).lower() == "under"), None)
                    if o_oc and u_oc and o_oc.get("point") is not None:
                        books_tot[bname] = {
                            "line": float(o_oc["point"]),
                            "over_odds": int(o_oc.get("price") or -110),
                            "under_odds": int(u_oc.get("price") or -110),
                        }
        if books_ml or books_sp or books_tot:
            out.append({
                "away": aw, "home": hm,
                "ml": books_ml, "spreads": books_sp, "totals": books_tot,
            })
    return out, credits_spent


def match_external_books(
    away_name: str,
    home_name: str,
    novig_list: List[Dict[str, Any]],
    pm_list: List[Dict[str, Any]],
    odds_api_list: List[Dict[str, Any]],
) -> Dict[str, Any]:
    """Match one ESPN D1 game to its Novig, Polymarket, and Odds API sportsbook quotes."""
    def _best(lst: List[Dict[str, Any]]) -> Optional[Dict[str, Any]]:
        best_sc = 0.0
        best_it = None
        for it in lst:
            sc = _pair_score(away_name, home_name, it["away"], it["home"])
            if sc > best_sc and sc >= 0.55:
                best_sc, best_it = sc, it
        return best_it

    return {
        "novig": _best(novig_list),
        "polymarket": _best(pm_list),
        "odds_api": _best(odds_api_list),
    }
