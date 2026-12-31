#!/usr/bin/env python3
"""
Fetch live NBA player-prop lines and executable ask odds from public
Kalshi (trade-api/v2) and Polymarket (gamma-api) endpoints, then update
daily_board.json with verified lines and side-by-side book comparisons.

Usage:
    python fetch_live_lines.py --date 20261225
    python fetch_live_lines.py --date 20261225 --from-snapshot path/to/live_mkts.json
"""
import argparse
from concurrent.futures import ThreadPoolExecutor, as_completed
import csv
import json
import os
import re
import time
import unicodedata
import urllib.request
from typing import Any, Dict, List, Optional, Tuple

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
DEFAULT_BOARD = os.path.join(BASE_DIR, "daily_board.json")
SECRETS_FILE = os.path.join(BASE_DIR, "secrets.json")
ODDS_CACHE_DIR = os.path.join(BASE_DIR, "cache", "odds_api")
ODDS_BUDGET_FILE = os.path.join(ODDS_CACHE_DIR, "budget.json")
ODDS_CACHE_TTL_SEC = 6 * 3600  # 6-hour per-game cache saves monthly credits!
ODDS_RESERVE_CREDITS = 20      # Safety buffer so monthly quota never hits 0
ODDS_CORE_MARKETS = "player_points,player_rebounds,player_assists,player_points_rebounds_assists"
ODDS_MKT_MAP = {
    "player_points": "PTS",
    "player_rebounds": "REB",
    "player_assists": "AST",
    "player_points_rebounds_assists": "PRA",
}
TEAM_NAME_TO_ABBR = {
    "atlanta hawks": "ATL", "boston celtics": "BOS", "brooklyn nets": "BKN",
    "charlotte hornets": "CHA", "chicago bulls": "CHI", "cleveland cavaliers": "CLE",
    "dallas mavericks": "DAL", "denver nuggets": "DEN", "detroit pistons": "DET",
    "golden state warriors": "GSW", "houston rockets": "HOU", "indiana pacers": "IND",
    "los angeles clippers": "LAC", "la clippers": "LAC", "los angeles lakers": "LAL",
    "memphis grizzlies": "MEM", "miami heat": "MIA", "milwaukee bucks": "MIL",
    "minnesota timberwolves": "MIN", "new orleans pelicans": "NOP", "new york knicks": "NYK",
    "oklahoma city thunder": "OKC", "orlando magic": "ORL", "philadelphia 76ers": "PHI",
    "phoenix suns": "PHX", "portland trail blazers": "POR", "sacramento kings": "SAC",
    "san antonio spurs": "SAS", "toronto raptors": "TOR", "utah jazz": "UTA",
    "washington wizards": "WAS",
}

KALSHI_SERIES = {
    "PTS": "KXNBAPTS",
    "REB": "KXNBAREB",
    "AST": "KXNBAAST",
    "3PM": "KXNBA3PT",
    "PRA": "KXNBAPRA",
    "BLK": "KXNBABLK",
    "STL": "KXNBASTL",
    "DD": "KXNBA2D",
    "TD": "KXNBA3D",
}

PM_TYPE_MAP = {
    "points": "PTS",
    "rebounds": "REB",
    "assists": "AST",
    "threes": "3PM",
    "steals": "STL",
    "blocks": "BLK",
}

# ESPN / board abbr -> Kalshi 3-letter code & Polymarket slug code
ABBR_MAP = {
    "SA": "SAS", "NY": "NYK", "GS": "GSW", "NO": "NOP", "UTAH": "UTA",
    "WSH": "WAS", "PHO": "PHX",
}

MONTH_ABBR = {
    "01": "JAN", "02": "FEB", "03": "MAR", "04": "APR", "05": "MAY", "06": "JUN",
    "07": "JUL", "08": "AUG", "09": "SEP", "10": "OCT", "11": "NOV", "12": "DEC",
}


def norm_p(s: str) -> str:
    txt = unicodedata.normalize("NFKD", str(s or "")).encode("ascii", "ignore").decode().lower()
    txt = re.sub(r"[^a-z0-9\s]", " ", txt)
    return "".join(tok for tok in txt.split() if tok not in {"jr", "sr", "ii", "iii", "iv"})


def kalshi_fee_adj(p: float) -> float:
    """Apply Kalshi taker fee (~0.07 * P * (1-P), ≈ +1.75c at 50c) to executable ask probability."""
    pr = min(max(float(p), 0.01), 0.99)
    return min(max(pr + 0.07 * pr * (1.0 - pr), 0.01), 0.99)


def prob_to_american(p: float) -> int:
    p = min(max(float(p), 0.01), 0.99)
    if p > 0.5:
        v = int(round(-100.0 * p / (1.0 - p)))
        return 100 if v == -100 else v
    return int(round(100.0 * (1.0 - p) / p))


def fmt_am(v: int) -> str:
    return f"+{v}" if v > 0 else f"{v}"


def fetch_json(url: str, retries: int = 4, timeout: int = 8) -> Any:
    for i in range(retries):
        try:
            req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0"})
            with urllib.request.urlopen(req, timeout=timeout) as r:
                return json.loads(r.read().decode("utf-8"))
        except Exception as e:
            if ("429" in str(e) or "timed out" in str(e).lower()) and i < retries - 1:
                time.sleep(0.75 * (i + 1))
                continue
            raise


def derive_games_from_board(board: Dict[str, Any], target_date: str):
    yy = target_date[2:4]
    mm = MONTH_ABBR[target_date[4:6]]
    dd = target_date[6:8]
    date_k = f"{yy}{mm}{dd}"
    date_pm = f"{target_date[:4]}-{target_date[4:6]}-{target_date[6:8]}"
    kal_games = set()
    pm_slugs = set()
    for spec in (board.get("props") or {}).values():
        mu = str(spec.get("matchup") or "")
        if "@" in mu:
            a, h = [x.strip().upper() for x in mu.split("@", 1)]
        elif "vs" in mu.lower():
            h, a = [x.strip().upper() for x in re.split(r"(?i)\bvs\.?\b", mu, maxsplit=1)]
        else:
            continue
        ka, kh = ABBR_MAP.get(a, a), ABBR_MAP.get(h, h)
        kal_games.add(f"{date_k}{ka}{kh}")
        pm_slugs.add(f"nba-{ka.lower()}-{kh.lower()}-{date_pm}")
    # Fallback: discover slate directly from free ESPN scoreboard when board is empty
    if not kal_games and target_date and len(str(target_date)) == 8:
        try:
            sb = fetch_json(f"https://site.api.espn.com/apis/site/v2/sports/basketball/nba/scoreboard?dates={target_date}") or {}
            for ev in (sb.get("events") or []):
                comps = ((ev.get("competitions") or [{}])[0].get("competitors") or [])
                hm = next((c for c in comps if c.get("homeAway") == "home"), None)
                aw = next((c for c in comps if c.get("homeAway") == "away"), None)
                if not hm or not aw:
                    continue
                a = str((aw.get("team") or {}).get("abbreviation") or "").upper()
                h = str((hm.get("team") or {}).get("abbreviation") or "").upper()
                ka, kh = ABBR_MAP.get(a, a), ABBR_MAP.get(h, h)
                if ka and kh:
                    kal_games.add(f"{date_k}{ka}{kh}")
                    pm_slugs.add(f"nba-{ka.lower()}-{kh.lower()}-{date_pm}")
        except Exception:
            pass
    return sorted(kal_games), sorted(pm_slugs)


def fetch_live_markets(kal_games: List[str], pm_slugs: List[str]) -> Dict[str, List[Dict[str, Any]]]:
    kal_all: List[Dict[str, Any]] = []
    kal_tasks = [(mkt, ser, g) for mkt, ser in KALSHI_SERIES.items() for g in kal_games]
    done_k = 0
    total_k = max(len(kal_tasks), 1)

    def _get_kal(task):
        mkt, ser, g = task
        url = f"https://api.elections.kalshi.com/trade-api/v2/markets?event_ticker={ser}-{g}&limit=200"
        out = []
        time.sleep(0.12)
        d = fetch_json(url)
        for m in (d.get("markets") or []):
            yb = float(m.get("yes_bid_dollars") or 0)
            ya = float(m.get("yes_ask_dollars") or 0)
            nb = float(m.get("no_bid_dollars") or 0)
            na = float(m.get("no_ask_dollars") or 0)
            if ya <= 0 or na <= 0 or ya >= 1.0 or na >= 1.0:
                continue
            strike = float(m["floor_strike"]) if m.get("floor_strike") is not None else 0.5
            out.append({
                "source": "Kalshi",
                "market": mkt,
                "game": g,
                "ticker": m["ticker"],
                "title": m.get("title") or m.get("no_sub_title") or "",
                "strike": strike,
                "yes_bid": yb, "yes_ask": ya,
                "no_bid": nb, "no_ask": na,
                "spread": round(ya - yb, 4),
                "mid_yes": round((yb + ya) / 2.0, 4),
                "vol": float(m.get("volume_fp") or 0),
            })
        return mkt, g, out

    with ThreadPoolExecutor(max_workers=2) as ex:
        futs = {ex.submit(_get_kal, t): t for t in kal_tasks}
        for fut in as_completed(futs):
            done_k += 1
            mkt, ser, g = futs[fut]
            try:
                _, _, rows = fut.result()
                kal_all.extend(rows)
            except Exception as ex_err:
                print(f"  [WARN] Kalshi {ser}-{g}: {ex_err}", flush=True)
            if done_k % 5 == 0 or done_k == total_k:
                print(f"  [PROG] Kalshi {done_k}/{total_k} ({len(kal_all)} contracts)", flush=True)

    pm_all: List[Dict[str, Any]] = []
    done_p = 0
    total_p = max(len(pm_slugs), 1)

    def _get_pm(s: str):
        ev = fetch_json(f"https://gamma-api.polymarket.com/events?slug={s}")
        out = []
        if ev:
            for m in (ev[0].get("markets") or []):
                t = (m.get("sportsMarketType") or "").lower()
                if t not in PM_TYPE_MAP:
                    continue
                bb, ba = m.get("bestBid"), m.get("bestAsk")
                ln = m.get("line")
                if bb is None or ba is None or ln is None:
                    continue
                bb, ba = float(bb), float(ba)
                if ba <= 0 or ba >= 1.0:
                    continue
                no_ask = round(1.0 - bb, 4) if bb > 0 else 0.99
                no_bid = round(1.0 - ba, 4)
                q = m.get("question") or ""
                out.append({
                    "source": "Polymarket",
                    "market": PM_TYPE_MAP[t],
                    "game": s,
                    "question": q,
                    "player_part": q.split(":")[0].strip(),
                    "strike": float(ln),
                    "yes_bid": bb, "yes_ask": ba,
                    "no_bid": no_bid, "no_ask": no_ask,
                    "spread": round(ba - bb, 4),
                    "mid_yes": round((bb + ba) / 2.0, 4),
                    "vol": float(m.get("volumeNum") or 0),
                })
        return s, out

    with ThreadPoolExecutor(max_workers=4) as ex:
        futs = {ex.submit(_get_pm, s): s for s in pm_slugs}
        for fut in as_completed(futs):
            done_p += 1
            s = futs[fut]
            try:
                _, rows = fut.result()
                pm_all.extend(rows)
            except Exception as ex_err:
                print(f"  [WARN] Polymarket {s}: {ex_err}", flush=True)
            print(f"  [PROG] Polymarket {done_p}/{total_p} ({len(pm_all)} markets)", flush=True)

    return {"kalshi": kal_all, "polymarket": pm_all}


import calendar
from datetime import datetime, timedelta
from zoneinfo import ZoneInfo

ET_TZ = ZoneInfo("America/New_York")


def load_odds_api_key() -> str:
    env_k = os.environ.get("ODDS_API_KEY", "").strip()
    if env_k:
        return env_k
    if os.path.exists(SECRETS_FILE):
        try:
            return str(json.load(open(SECRETS_FILE, encoding="utf-8")).get("the_odds_api_key") or "").strip()
        except Exception:
            return ""
    return ""


def _load_budget() -> Dict[str, Any]:
    os.makedirs(ODDS_CACHE_DIR, exist_ok=True)
    now_et = datetime.now(ET_TZ)
    month_key = now_et.strftime("%Y-%m")
    day_key = now_et.strftime("%Y-%m-%d")
    if os.path.exists(ODDS_BUDGET_FILE):
        try:
            b = json.load(open(ODDS_BUDGET_FILE, encoding="utf-8"))
            if b.get("month") == month_key:
                if b.get("day") != day_key:
                    b["day"] = day_key
                    b["day_used"] = 0
                return b
        except Exception:
            pass
    return {"month": month_key, "day": day_key, "day_used": 0, "remaining": 500, "used": 0}


def _save_budget(b: Dict[str, Any]) -> None:
    os.makedirs(ODDS_CACHE_DIR, exist_ok=True)
    with open(ODDS_BUDGET_FILE, "w", encoding="utf-8") as f:
        json.dump(b, f, indent=2)


def fetch_odds_api_lines(target_date: str, wanted_games: set, force_refresh: bool = False) -> Tuple[List[Dict[str, Any]], str]:
    """
    Fetch FanDuel + PrizePicks props from The Odds API v4 using:
      - bookmakers=prizepicks,fanduel (1 region-eq -> 50% cheaper than regions=us,us_dfs!)
      - 4 core markets (4 credits/game)
      - 6-hour per-game disk cache (0 credits on repeat opens!)
      - Dynamic monthly budget guard (daily_cap = (remaining - reserve) // days_left)
    """
    key = load_odds_api_key()
    if not key:
        return [], "No Odds API key configured"

    import urllib.parse
    os.makedirs(ODDS_CACHE_DIR, exist_ok=True)
    budget = _load_budget()
    now_et = datetime.now(ET_TZ)
    last_day = calendar.monthrange(now_et.year, now_et.month)[1]
    days_left = max(1, last_day - now_et.day + 1)
    daily_cap = max(0, (int(budget.get("remaining", 500)) - ODDS_RESERVE_CREDITS) // days_left)

    # /events costs 0 credits!
    try:
        ev_url = f"https://api.the-odds-api.com/v4/sports/basketball_nba/events?apiKey={urllib.parse.quote(key)}"
        events = fetch_json(ev_url)
    except Exception as ex:
        return [], f"Odds API /events skipped ({ex.__class__.__name__})"

    # Filter to target_date (ET) and games present on our board
    day_events = []
    for ev in events:
        ct = ev.get("commence_time")
        if not ct:
            continue
        dt_et = datetime.fromisoformat(ct.replace("Z", "+00:00")).astimezone(ET_TZ)
        if dt_et.strftime("%Y%m%d") != target_date:
            continue
        a_ab = TEAM_NAME_TO_ABBR.get(str(ev.get("away_team") or "").lower(), "")
        h_ab = TEAM_NAME_TO_ABBR.get(str(ev.get("home_team") or "").lower(), "")
        if wanted_games and (a_ab, h_ab) not in wanted_games and (h_ab, a_ab) not in wanted_games:
            continue
        day_events.append((ev, a_ab, h_ab))

    rows: List[Dict[str, Any]] = []
    credits_spent = 0
    cache_hits = 0
    budget_skipped = 0
    now_ts = time.time()

    for ev, a_ab, h_ab in day_events:
        eid = ev.get("id")
        if not eid:
            continue
        cpath = os.path.join(ODDS_CACHE_DIR, f"{target_date}_{eid}.json")
        data = None
        if (not force_refresh) and os.path.exists(cpath):
            try:
                cached = json.load(open(cpath, encoding="utf-8"))
                # ts==0 marks freshly primed test cache — treat as fresh for this run!
                age = 0 if cached.get("ts", 0) == 0 else (now_ts - float(cached.get("ts", 0)))
                if age < ODDS_CACHE_TTL_SEC:
                    data = cached.get("data")
                    cache_hits += 1
                    # Stamp ts=now if it was primed at 0
                    if cached.get("ts", 0) == 0:
                        cached["ts"] = now_ts
                        with open(cpath, "w", encoding="utf-8") as cf:
                            json.dump(cached, cf)
            except Exception:
                data = None

        if data is None:
            est_cost = len(ODDS_MKT_MAP)  # 4 markets x 1 region-eq
            rem = int(budget.get("remaining", 0))
            day_used = int(budget.get("day_used", 0))
            if (rem - est_cost) < ODDS_RESERVE_CREDITS or (day_used + est_cost) > daily_cap:
                budget_skipped += 1
                # Fallback to stale cache if available
                if os.path.exists(cpath):
                    try:
                        data = json.load(open(cpath, encoding="utf-8")).get("data")
                        cache_hits += 1
                    except Exception:
                        pass
                if data is None:
                    continue
            else:
                try:
                    params = urllib.parse.urlencode({
                        "apiKey": key,
                        "bookmakers": "prizepicks,fanduel",
                        "markets": ODDS_CORE_MARKETS,
                        "oddsFormat": "american",
                    })
                    url = f"https://api.the-odds-api.com/v4/sports/basketball_nba/events/{eid}/odds?{params}"
                    req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0"})
                    with urllib.request.urlopen(req, timeout=12) as resp:
                        hdrs = {k.lower(): v for k, v in resp.headers.items()}
                        data = json.loads(resp.read().decode("utf-8"))
                    last_cost = int(float(hdrs.get("x-requests-last") or est_cost))
                    if hdrs.get("x-requests-remaining") is not None:
                        budget["remaining"] = int(float(hdrs["x-requests-remaining"]))
                    if hdrs.get("x-requests-used") is not None:
                        budget["used"] = int(float(hdrs["x-requests-used"]))
                    budget["day_used"] = int(budget.get("day_used", 0)) + last_cost
                    credits_spent += last_cost
                    _save_budget(budget)
                    with open(cpath, "w", encoding="utf-8") as cf:
                        json.dump({"ts": now_ts, "data": data}, cf)
                except Exception as ex:
                    print(f"  [WARN] Odds API {a_ab}@{h_ab}: {ex.__class__.__name__}", flush=True)
                    continue

        # Normalize FanDuel & PrizePicks outcomes into paired Over/Under entries
        game_tag = f"{a_ab}{h_ab}"
        for bm in (data.get("bookmakers") or []):
            bm_key = str(bm.get("key") or "").lower()
            src_name = "FanDuel" if bm_key == "fanduel" else ("PrizePicks" if bm_key == "prizepicks" else str(bm.get("title") or bm_key))
            for m in (bm.get("markets") or []):
                mkt_code = ODDS_MKT_MAP.get(str(m.get("key") or ""))
                if not mkt_code:
                    continue
                grouped: Dict[Tuple[str, float], Dict[str, Any]] = {}
                for o in (m.get("outcomes") or []):
                    pl = str(o.get("description") or "").strip()
                    pt = o.get("point")
                    side = str(o.get("name") or "").lower()
                    price = o.get("price")
                    if not pl or pt is None or price is None:
                        continue
                    gk = (pl, float(pt))
                    rec = grouped.setdefault(gk, {"over": None, "under": None})
                    if side == "over":
                        rec["over"] = float(price)
                    elif side == "under":
                        rec["under"] = float(price)
                for (pl, pt), sides in grouped.items():
                    if sides["over"] is None and sides["under"] is None:
                        continue
                    ov_am = int(round(sides["over"])) if sides["over"] is not None else -110
                    un_am = int(round(sides["under"])) if sides["under"] is not None else -110
                    # On PrizePicks, Odds API returns -137 (2-pick power). Show Flex-5/6 equivalent (-119) note separately!
                    rows.append({
                        "source": src_name,
                        "market": mkt_code,
                        "game": game_tag,
                        "player": pl,
                        "strike": pt,
                        "over_am": ov_am,
                        "under_am": un_am,
                        "yes_ask": (abs(ov_am) / (abs(ov_am) + 100.0)) if ov_am < 0 else (100.0 / (ov_am + 100.0)),
                        "no_ask": (abs(un_am) / (abs(un_am) + 100.0)) if un_am < 0 else (100.0 / (un_am + 100.0)),
                    })

    summary = (
        f"Odds API: {budget.get('remaining', '?')}/500 left | "
        f"spent {credits_spent} (day {budget.get('day_used', 0)}/{daily_cap}) | "
        f"cache hits {cache_hits}" + (f" | budget-skipped {budget_skipped}" if budget_skipped else "")
    )
    print(f"  [ODDS-API] {summary}", flush=True)
    return rows, summary


def fetch_espn_game_states(target_date: str) -> Dict[frozenset, str]:
    """Return {frozenset({AWAY, HOME}): 'pre'|'in'|'post'} for target_date (free ESPN API)."""
    states: Dict[frozenset, str] = {}
    try:
        sb_data = fetch_json(
            f"https://site.api.espn.com/apis/site/v2/sports/basketball/nba/scoreboard?dates={target_date}",
            timeout=10,
        )
        if not isinstance(sb_data, dict):
            return states
        for ev in (sb_data.get("events") or []):
            comp = (ev.get("competitions") or [{}])[0]
            st = str(((comp.get("status") or {}).get("type") or {}).get("state") or "pre").lower()
            teams = set()
            for c in (comp.get("competitors") or []):
                ab = str((c.get("team") or {}).get("abbreviation") or "").upper()
                if ab:
                    teams.add(ABBR_MAP.get(ab, ab))
            if len(teams) == 2:
                states[frozenset(teams)] = st
    except Exception:
        pass
    return states


def match_and_update_board(
    board: Dict[str, Any],
    snap: Dict[str, List[Dict[str, Any]]],
    drop_estimated: bool = False,
    game_states: Optional[Dict[frozenset, str]] = None,
    auto_discover: bool = False,
    max_discover: int = 12,
) -> int:
    kal = snap.get("kalshi") or []
    pm = snap.get("polymarket") or []
    dfs_books = snap.get("odds_api") or []
    gstates = game_states or {}
    updated = 0
    keep_props: Dict[str, Dict[str, Any]] = {}
    for k, spec in (board.get("props") or {}).items():
        player = spec["player"]
        mkt = str(spec["market"]).upper()
        last = norm_p(player.split()[-1])
        full = norm_p(player)

        # Derive expected game tokens from matchup so same-last-name players on other teams never collide
        mu = str(spec.get("matchup") or "")
        mu_teams = set()
        if "@" in mu:
            a, h = [x.strip().upper() for x in mu.split("@", 1)]
            mu_teams = {ABBR_MAP.get(a, a), ABBR_MAP.get(h, h)}
        elif "vs" in mu.lower():
            h, a = [x.strip().upper() for x in re.split(r"(?i)\bvs\.?\b", mu, maxsplit=1)]
            mu_teams = {ABBR_MAP.get(a, a), ABBR_MAP.get(h, h)}

        # Automatic pre-game cutoff: freeze lines/odds once tipoff has started!
        gst = gstates.get(frozenset(mu_teams), "pre") if len(mu_teams) == 2 else "pre"
        if gst in ("in", "post"):
            spec["game_state"] = gst
            keep_props[k] = spec
            updated += 1
            print(f"  [LOCK] {k:14s} {player:24s} {mkt:6s} {spec.get('line')}  (game {gst.upper()} — kept pre-game line)")
            continue
        spec["game_state"] = "pre"

        def in_game(m: Dict[str, Any]) -> bool:
            if not mu_teams:
                return True
            g = str(m.get("game") or "").upper()
            return all(t in g for t in mu_teams)

        km_game = [
            m for m in kal
            if m["market"] == mkt and in_game(m)
            and m["spread"] <= 0.08
            and 0.28 <= m.get("mid_yes", 0.0) <= 0.72
            and 0.15 <= m.get("yes_ask", 0.0) <= 0.88
            and 0.15 <= m.get("no_ask", 0.0) <= 0.88
        ]
        km_full = [m for m in km_game if full in norm_p(m["title"])]
        km_last = [m for m in km_game if len(last) >= 5 and (last in norm_p(m["title"]) or last in norm_p(m["ticker"]))]
        km = km_full if km_full else (km_last if len({norm_p(x["title"].split(":", 1)[0]) for x in km_last}) == 1 else [])

        pm_game = [
            m for m in pm
            if m["market"] == mkt and in_game(m)
            and m["spread"] <= 0.07
            and 0.28 <= m.get("mid_yes", 0.0) <= 0.72
            and 0.15 <= m.get("yes_ask", 0.0) <= 0.88
            and 0.15 <= m.get("no_ask", 0.0) <= 0.88
        ]
        pm_full = [m for m in pm_game if full == norm_p(m["player_part"])]
        pm_last = [m for m in pm_game if len(last) >= 5 and last in norm_p(m["player_part"])]
        pmm = pm_full if pm_full else (pm_last if len({norm_p(x["player_part"]) for x in pm_last}) == 1 else [])

        # Score candidates: closest to balanced 50/50 + tight spread + liquidity bonus
        def score_cand(m: Dict[str, Any]) -> float:
            vol_bonus = -0.02 if m.get("vol", 0) >= 100 else (0.04 if m.get("vol", 0) < 10 else 0.0)
            return abs(m["mid_yes"] - 0.5) + 0.8 * m["spread"] + vol_bonus

        chosen: Optional[Dict[str, Any]] = None
        if km:
            chosen = sorted(km, key=score_cand)[0]
        elif pmm:
            chosen = sorted(pmm, key=score_cand)[0]

        if not chosen:
            # Fallback #2: check PrizePicks directly (via Odds API) before dropping!
            pp_game = [m for m in dfs_books if m["source"] == "PrizePicks" and m["market"] == mkt and in_game(m)]
            pp_full = [m for m in pp_game if full == norm_p(m["player"])]
            pp_last = [m for m in pp_game if len(last) >= 5 and last in norm_p(m["player"])]
            pp_matches = pp_full if pp_full else (pp_last if len({norm_p(x["player"]) for x in pp_last}) == 1 else [])
            if pp_matches:
                bp = pp_matches[0]
                spec["line"] = bp["strike"]
                spec["over_odds"] = -119
                spec["under_odds"] = -119
                spec["platform"] = "prizepicks"
                spec["line_source"] = "verified"
                spec["books"] = {"PrizePicks": {"over": "-119 (Flex)", "under": "-119 (Flex)"}}
                spec["best_over_book"] = "PrizePicks"
                spec["best_under_book"] = "PrizePicks"
                spec["ticker"] = ""
                keep_props[k] = spec
                updated += 1
                print(f"  [LIVE] {k:14s} {player:24s} {mkt:6s} {bp['strike']:4g}  (PrizePicks -119 Flex)")
                continue

            if drop_estimated:
                print(f"  [DROP] {k:14s} {player:24s} {mkt:6s} -> no Kalshi/Polymarket/PrizePicks line")
                continue
            spec["line_source"] = "estimated"
            keep_props[k] = spec
            print(f"  [EST ] {k:14s} {player:24s} {mkt:6s} -> kept {spec['line']}")
            continue

        strike = chosen["strike"]
        # Match same strike across both venues for side-by-side line shopping!
        books: Dict[str, Dict[str, str]] = {}
        k_same = [m for m in km if abs(m["strike"] - strike) < 1e-6]
        p_same = [m for m in pmm if abs(m["strike"] - strike) < 1e-6]
        best_ov_book, best_ov_p = "", 1.0
        best_un_book, best_un_p = "", 1.0

        if k_same:
            bk = sorted(k_same, key=lambda x: x["spread"])[0]
            k_ov_eff = kalshi_fee_adj(bk["yes_ask"])
            k_un_eff = kalshi_fee_adj(bk["no_ask"])
            ov_a, un_a = prob_to_american(k_ov_eff), prob_to_american(k_un_eff)
            books["Kalshi"] = {"over": fmt_am(ov_a), "under": fmt_am(un_a)}
            if k_ov_eff < best_ov_p:
                best_ov_p, best_ov_book = k_ov_eff, "Kalshi"
            if k_un_eff < best_un_p:
                best_un_p, best_un_book = k_un_eff, "Kalshi"

        if p_same:
            bp = sorted(p_same, key=lambda x: x["spread"])[0]
            ov_a, un_a = prob_to_american(bp["yes_ask"]), prob_to_american(bp["no_ask"])
            books["Polymarket"] = {"over": fmt_am(ov_a), "under": fmt_am(un_a)}
            if bp["yes_ask"] < best_ov_p:
                best_ov_p, best_ov_book = bp["yes_ask"], "Polymarket"
            if bp["no_ask"] < best_un_p:
                best_un_p, best_un_book = bp["no_ask"], "Polymarket"

        # Add FanDuel & PrizePicks side-by-side (exact line labeled if different from primary strike!)
        for src_name in ("FanDuel", "PrizePicks"):
            d_game = [m for m in dfs_books if m["source"] == src_name and m["market"] == mkt and in_game(m)]
            d_full = [m for m in d_game if full == norm_p(m["player"])]
            d_last = [m for m in d_game if len(last) >= 5 and last in norm_p(m["player"])]
            dm = d_full if d_full else (d_last if len({norm_p(x["player"]) for x in d_last}) == 1 else [])
            if not dm:
                continue
            d_same = [m for m in dm if abs(m["strike"] - strike) < 1e-6]
            bd = d_same[0] if d_same else sorted(dm, key=lambda x: abs(x["strike"] - strike))[0]
            if d_same:
                if src_name == "PrizePicks":
                    books[src_name] = {"over": f"{fmt_am(bd['over_am'])} (2P)", "under": f"{fmt_am(bd['under_am'])} (2P)"}
                else:
                    books[src_name] = {"over": fmt_am(bd["over_am"]), "under": fmt_am(bd["under_am"])}
                    # Only include FanDuel in best-price comparison when exact same line!
                    if bd["yes_ask"] < best_ov_p:
                        best_ov_p, best_ov_book = bd["yes_ask"], "FanDuel"
                    if bd["no_ask"] < best_un_p:
                        best_un_p, best_un_book = bd["no_ask"], "FanDuel"
            else:
                lbl_s = f"{bd['strike']:g}"
                books[src_name] = {
                    "over": f"{fmt_am(bd['over_am'])} @{lbl_s}",
                    "under": f"{fmt_am(bd['under_am'])} @{lbl_s}",
                }

        # Sanity guard: never stamp extreme alt/stale asks (<0.18 or >0.86) as verified primary lines!
        if not (0.18 <= best_ov_p <= 0.86) or not (0.18 <= best_un_p <= 0.86):
            print(f"  [SKIP] {k:14s} {player:24s} {mkt:6s} {strike:4g}  (extreme ask {best_ov_p:.2f}/{best_un_p:.2f} rejected)")
            if not drop_estimated:
                spec["line_source"] = "estimated"
                keep_props[k] = spec
            continue

        # Use executable ask odds for best-price shopping, AND coherent single-venue pair for de-vigging!
        _dv_pair = None
        if chosen and chosen.get("yes_ask") and chosen.get("no_ask"):
            _dv_pair = (float(chosen["yes_ask"]), float(chosen["no_ask"]), str(chosen.get("source") or "Kalshi"))
        spec["line"] = strike
        spec["over_odds"] = prob_to_american(best_ov_p)
        spec["under_odds"] = prob_to_american(best_un_p)
        if _dv_pair is not None:
            spec["devig_over_odds"] = prob_to_american(_dv_pair[0])
            spec["devig_under_odds"] = prob_to_american(_dv_pair[1])
            spec["devig_venue"] = _dv_pair[2]
        spec["platform"] = "standard"
        spec["line_source"] = "verified"
        spec["books"] = books
        spec["best_over_book"] = best_ov_book
        spec["best_under_book"] = best_un_book
        spec["book_spread"] = round(float(chosen.get("spread", 0.0)), 4)
        spec["book_vol"] = int(chosen.get("vol", 0) or 0)
        spec["ticker"] = chosen.get("ticker", "")
        keep_props[k] = spec
        updated += 1
        b_str = " | ".join(f"{bn} {bv['over']}/{bv['under']}" for bn, bv in books.items())
        print(f"  [LIVE] {k:14s} {player:24s} {mkt:6s} {strike:4g}  ({b_str})")

    # Optional free full-slate NBA auto-discovery (adds liquid balanced pre-game Kalshi props, 0 Odds API credits!)
    if auto_discover and kal:
        existing_pm = {(norm_p(v["player"]), str(v["market"]).upper()) for v in keep_props.values()}
        cands_by_pm: Dict[Tuple[str, str], Dict[str, Any]] = {}
        for m in kal:
            # Restrict auto-discovery to coinflip-centered main rungs (~-140..+140); off-center longshots went 3-16 live!
            if m.get("spread", 1.0) > 0.06 or not (0.42 <= m.get("mid_yes", 0.0) <= 0.58):
                continue
            title = str(m.get("title") or "")
            p_name = title.split(":", 1)[0].strip() if ":" in title else ""
            mk = str(m.get("market") or "").upper()
            if not p_name or len(p_name) < 4 or not mk:
                continue
            if (norm_p(p_name), mk) in existing_pm:
                continue
            g_str = str(m.get("game") or "").upper()
            # Skip any live/final game
            if any(gs in ("in", "post") and all(t in g_str for t in gt) for gt, gs in gstates.items()):
                continue
            sc = abs(m["mid_yes"] - 0.5) + 0.8 * m["spread"] - min(m.get("vol", 0), 2000) / 40000.0
            ck = (norm_p(p_name), mk)
            if ck not in cands_by_pm or sc < cands_by_pm[ck]["_sc"]:
                mc = dict(m); mc["_player"] = p_name; mc["_sc"] = sc
                cands_by_pm[ck] = mc
        added = 0
        for m in sorted(cands_by_pm.values(), key=lambda x: (-x.get("vol", 0), x["_sc"]))[:max_discover]:
            pn, mk = m["_player"], str(m["market"]).upper()
            # Lowercase + NFKD ASCII-fold BEFORE stripping non-alnum (fixes 'ooper_lagg', 'ikola_oki', 'reen' collisions!)
            pn_clean = re.sub(r"[^a-z0-9]+", "_", unicodedata.normalize("NFKD", pn).encode("ascii", "ignore").decode().lower()).strip("_")
            mk_clean = re.sub(r"[^a-z0-9]+", "_", mk.lower()).strip("_")
            new_k = f"{pn_clean}_{mk_clean}"
            if new_k in keep_props:
                continue
            k_ov_eff = kalshi_fee_adj(m["yes_ask"])
            k_un_eff = kalshi_fee_adj(m["no_ask"])
            ov_a, un_a = prob_to_american(k_ov_eff), prob_to_american(k_un_eff)
            dv_ov_a, dv_un_a = prob_to_american(m["yes_ask"]), prob_to_american(m["no_ask"])
            # Derive exact Away @ Home matchup string directly from Kalshi game code (e.g. 26DEC29MIADAL -> MIA @ DAL)!
            mu_lbl = ""
            g_raw = str(m.get("game") or "").upper()
            m_gr = re.match(r"^\d{2}[A-Z]{3}\d{2}([A-Z]{3})([A-Z]{3})$", g_raw)
            if m_gr:
                ea_c = REV_ABBR_MAP.get(m_gr.group(1), m_gr.group(1))
                eh_c = REV_ABBR_MAP.get(m_gr.group(2), m_gr.group(2))
                mu_lbl = f"{ea_c} @ {eh_c}"
            else:
                for gt in gstates.keys():
                    glist = sorted(gt)
                    if len(glist) == 2 and all((t in g_raw or any(ABBR_MAP.get(k_a, k_a) == t and k_a in g_raw for k_a in ABBR_MAP)) for t in glist):
                        mu_lbl = f"{glist[0]} @ {glist[1]}"
                        break
            keep_props[new_k] = {
                "player": pn, "matchup": mu_lbl, "market": mk, "line": m["strike"],
                "over_odds": ov_a, "under_odds": un_a,
                "devig_over_odds": dv_ov_a, "devig_under_odds": dv_un_a, "devig_venue": "Kalshi",
                "platform": "standard",
                "line_source": "verified", "game_state": "pre",
                "books": {"Kalshi": {"over": fmt_am(ov_a), "under": fmt_am(un_a)}},
                "best_over_book": "Kalshi", "best_under_book": "Kalshi",
                "ticker": m.get("ticker", ""), "auto_discovered": True,
            }
            added += 1
            updated += 1
        if added:
            print(f"  [AUTO-DISCOVER] Added {added} extra liquid pre-game Kalshi NBA prop(s) (0 Odds API credits).")

    board["props"] = keep_props
    return updated


LINE_HIST_DIR = os.path.join(BASE_DIR, "cache", "line_history")
HISTORY_CSV = os.path.join(BASE_DIR, "history.csv")


def _am_to_imp(o: float) -> float:
    o = float(o)
    return (abs(o) / (abs(o) + 100.0)) if o < 0 else (100.0 / (o + 100.0))


def record_line_history(board: Dict[str, Any], target_date: str) -> int:
    """Persist open vs latest line/odds per prop in cache/line_history/YYYYMMDD.json."""
    os.makedirs(LINE_HIST_DIR, exist_ok=True)
    lpath = os.path.join(LINE_HIST_DIR, f"{target_date}.json")
    hist: Dict[str, Dict[str, Any]] = {}
    if os.path.exists(lpath):
        try:
            hist = json.load(open(lpath, encoding="utf-8"))
        except Exception:
            hist = {}
    now_str = datetime.now(ET_TZ).strftime("%I:%M %p ET").lstrip("0")
    moved = 0
    for k, spec in (board.get("props") or {}).items():
        if spec.get("line_source") != "verified":
            continue
        cur_line = float(spec["line"])
        cur_ov = float(spec.get("over_odds", -110))
        cur_un = float(spec.get("under_odds", -110))
        entry = hist.get(k)
        if not entry:
            entry = {
                "player": spec["player"],
                "market": spec["market"],
                "open_line": cur_line,
                "open_over_odds": int(round(cur_ov)),
                "open_under_odds": int(round(cur_un)),
                "open_ts": now_str,
            }
            hist[k] = entry
        entry["last_line"] = cur_line
        entry["last_over_odds"] = int(round(cur_ov))
        entry["last_under_odds"] = int(round(cur_un))
        entry["last_ts"] = now_str

        line_move = round(cur_line - float(entry["open_line"]), 2)
        ov_pp = round((_am_to_imp(cur_ov) - _am_to_imp(entry["open_over_odds"])) * 100.0, 2)
        un_pp = round((_am_to_imp(cur_un) - _am_to_imp(entry["open_under_odds"])) * 100.0, 2)
        if abs(line_move) >= 0.5 or max(abs(ov_pp), abs(un_pp)) >= 2.0:
            moved += 1
        spec["open_line"] = float(entry["open_line"])
        spec["open_over_odds"] = int(entry["open_over_odds"])
        spec["open_under_odds"] = int(entry["open_under_odds"])
        spec["open_ts"] = entry["open_ts"]
        spec["line_move"] = line_move
        spec["over_move_pp"] = ov_pp
        spec["under_move_pp"] = un_pp
    with open(lpath, "w", encoding="utf-8") as f:
        json.dump(hist, f, indent=2)
    return moved


def capture_closing_to_history(board: Dict[str, Any], target_date: str) -> int:
    """Update closing_line, closing_odds, clv_pts, and clv_prob_pp in history.csv (0 Odds API credits!)."""
    import csv
    if not os.path.exists(HISTORY_CSV):
        return 0
    lookup = {
        (str(sp["player"]), str(sp["market"]).upper()): sp
        for sp in (board.get("props") or {}).values()
        if sp.get("line_source") == "verified"
    }
    rows = list(csv.DictReader(open(HISTORY_CSV, encoding="utf-8")))
    if not rows:
        return 0
    fieldnames = list(rows[0].keys())
    updated = 0
    for r in rows:
        if str(r.get("date", "")) != str(target_date):
            continue
        k = (str(r.get("player", "")), str(r.get("market", "")).upper())
        if k not in lookup:
            continue
        cur = lookup[k]
        side = str(r.get("side", "Over"))
        open_line = float(r["line"])
        close_line = float(cur["line"])
        open_imp = float(r["imp_prob"])
        close_odds = float(cur["over_odds"] if side == "Over" else cur["under_odds"])
        close_imp = 0.5421 if str(cur.get("platform")) == "prizepicks" else _am_to_imp(close_odds)
        clv_pts = (close_line - open_line) if side.lower() == "over" else (open_line - close_line)
        clv_pp = (close_imp - open_imp) * 100.0
        r["closing_line"] = f"{close_line:g}"
        r["closing_odds"] = f"{int(round(close_odds))}"
        r["clv_pts"] = f"{clv_pts:.2f}"
        r["clv_prob_pp"] = f"{clv_pp:.2f}"
        updated += 1
    if updated > 0:
        with open(HISTORY_CSV, "w", encoding="utf-8", newline="") as f:
            w = csv.DictWriter(f, fieldnames=fieldnames)
            w.writeheader()
            w.writerows(rows)
    return updated


REV_ABBR_MAP = {"SAS": "SA", "NYK": "NY", "GSW": "GS", "NOP": "NO", "WAS": "WSH", "PHX": "PHX", "PHO": "PHX", "UTA": "UTAH"}
PM_TEAM_NICK_TO_ABBR = {
    "hawks": "ATL", "celtics": "BOS", "nets": "BKN", "hornets": "CHA",
    "bulls": "CHI", "cavaliers": "CLE", "cavs": "CLE", "mavericks": "DAL", "mavs": "DAL",
    "nuggets": "DEN", "pistons": "DET", "warriors": "GS", "rockets": "HOU",
    "pacers": "IND", "clippers": "LAC", "lakers": "LAL", "grizzlies": "MEM",
    "heat": "MIA", "bucks": "MIL", "timberwolves": "MIN", "wolves": "MIN",
    "pelicans": "NO", "knicks": "NY", "thunder": "OKC", "magic": "ORL",
    "76ers": "PHI", "sixers": "PHI", "suns": "PHX", "trail blazers": "POR", "blazers": "POR",
    "kings": "SAC", "spurs": "SA", "raptors": "TOR", "jazz": "UTAH", "wizards": "WSH",
}


def _norm_pm_team(name: str, fallback: str = "") -> str:
    low = re.sub(r"[^a-z0-9 ]", "", str(name or "").lower()).strip()
    if low in PM_TEAM_NICK_TO_ABBR:
        return PM_TEAM_NICK_TO_ABBR[low]
    for nick, ab in sorted(PM_TEAM_NICK_TO_ABBR.items(), key=lambda x: -len(x[0])):
        if re.search(rf"\b{re.escape(nick)}\b", low):
            return ab
    return fallback


def fetch_live_game_lines(kal_games: List[str], pm_slugs: List[str], target_date: str) -> Dict[str, Any]:
    """Fetch FREE live Kalshi & Polymarket NBA game lines (ML, two-sided Spreads & Totals) into game_lines_live.json."""
    games: Dict[str, Dict[str, Any]] = {}

    def _entry(a_abbr: str, h_abbr: str) -> Dict[str, Any]:
        key = f"{a_abbr}@{h_abbr}"
        if key not in games:
            games[key] = {
                "ml": {"home": {}, "away": {}},
                "spread": {"home": {}, "away": {}, "lines": {}},
                "total": {"over": {}, "under": {}, "lines": {}},
                "quotes": [],
                "money": {"ml_vol": 0.0, "spread_vol": 0.0, "total_vol": 0.0, "home_pct": None, "away_pct": None},
            }
        return games[key]

    # 1) Kalshi Game Lines (KXNBAGAME / KXNBASPREAD / KXNBATOTAL) — emit BOTH sides!
    for g in kal_games:
        m_g = re.match(r"^\d{2}[A-Z]{3}\d{2}([A-Z]{3})([A-Z]{3})$", g)
        if not m_g:
            continue
        ka, kh = m_g.group(1), m_g.group(2)
        ea, eh = REV_ABBR_MAP.get(ka, ka), REV_ABBR_MAP.get(kh, kh)
        ent = _entry(ea, eh)
        for ser, kind in (("KXNBAGAME", "ml"), ("KXNBASPREAD", "spread"), ("KXNBATOTAL", "total")):
            try:
                time.sleep(0.10)
                d = fetch_json(f"https://api.elections.kalshi.com/trade-api/v2/markets?event_ticker={ser}-{g}&limit=60")
            except Exception:
                continue
            for m in (d.get("markets") or []):
                ya = float(m.get("yes_ask_dollars") or 0)
                na = float(m.get("no_ask_dollars") or 0)
                vol = float(m.get("volume_fp") or m.get("volume") or m.get("open_interest") or 0.0)
                tk = str(m.get("ticker") or "")
                st = float(m["floor_strike"]) if m.get("floor_strike") is not None else None
                ent["money"][f"{kind}_vol"] = round(ent["money"].get(f"{kind}_vol", 0.0) + max(0.0, vol), 1)
                if kind == "ml" and 0.02 < ya < 0.98:
                    side_tok = tk.split("-")[-1]
                    am = fmt_am(prob_to_american(kalshi_fee_adj(ya)))
                    if side_tok == kh:
                        ent["ml"]["home"]["Kalshi"] = am
                        ent["money"]["home_pct"] = round(ya * 100.0, 1)
                    elif side_tok == ka:
                        ent["ml"]["away"]["Kalshi"] = am
                        ent["money"]["away_pct"] = round(ya * 100.0, 1)
                elif kind == "spread" and st is not None:
                    side_tok = tk.split("-")[-1]
                    is_h = side_tok.startswith(kh)
                    fav_t, dog_t = (eh, ea) if is_h else (ea, eh)
                    if 0.25 <= ya <= 0.75:
                        ent["quotes"].append({"venue": "Kalshi", "market": "Spread", "team": fav_t, "line": -st, "odds": fmt_am(prob_to_american(kalshi_fee_adj(ya)))})
                    if 0.25 <= na <= 0.75:
                        ent["quotes"].append({"venue": "Kalshi", "market": "Spread", "team": dog_t, "line": st, "odds": fmt_am(prob_to_american(kalshi_fee_adj(na)))})
                elif kind == "total" and st is not None and 0.25 <= ya <= 0.75:
                    ent["quotes"].append({"venue": "Kalshi", "market": "Total", "line": st, "over": fmt_am(prob_to_american(kalshi_fee_adj(ya))), "under": fmt_am(prob_to_american(kalshi_fee_adj(na))) if 0.02 < na < 0.98 else None})

    # 2) Polymarket Game Lines (moneyline / spreads / totals) — normalize nicknames & emit BOTH sides!
    for slug in pm_slugs:
        m_s = re.match(r"^nba-([a-z]{3})-([a-z]{3})-(\d{4}-\d{2}-\d{2})$", slug)
        if not m_s:
            continue
        ka, kh = m_s.group(1).upper(), m_s.group(2).upper()
        ea, eh = REV_ABBR_MAP.get(ka, ka), REV_ABBR_MAP.get(kh, kh)
        ent = _entry(ea, eh)
        try:
            ev = fetch_json(f"https://gamma-api.polymarket.com/events?slug={slug}")
        except Exception:
            continue
        if not ev or not isinstance(ev, list):
            continue
        for m in (ev[0].get("markets") or []):
            smt = m.get("sportsMarketType")
            if smt not in ("moneyline", "spreads", "totals"):
                continue
            pm_vol = float(m.get("volumeNum") or m.get("volume") or 0.0)
            pm_k = "ml_vol" if smt == "moneyline" else ("spread_vol" if smt == "spreads" else "total_vol")
            ent["money"][pm_k] = round(ent["money"].get(pm_k, 0.0) + max(0.0, pm_vol), 1)
            # Require real, liquid two-sided Polymarket order book — NEVER use 0%-vig midpoint outcomePrices!
            _bb = m.get("bestBid")
            _ba = m.get("bestAsk")
            _liq = float(m.get("liquidityNum") or m.get("liquidity") or 0.0)
            if _liq < 500.0 or _bb is None or _ba is None:
                continue
            try:
                _bb_f, _ba_f = float(_bb), float(_ba)
            except (TypeError, ValueError):
                continue
            if not (0.02 < _bb_f < _ba_f < 0.98) or (_ba_f - _bb_f) > 0.08:
                continue
            try:
                outcomes = json.loads(m["outcomes"]) if isinstance(m.get("outcomes"), str) else (m.get("outcomes") or [])
            except Exception:
                continue
            if len(outcomes) != 2:
                continue
            # Executable taker asks: outcome[0] = bestAsk, outcome[1] = 1 - bestBid
            prices = [_ba_f, 1.0 - _bb_f]
            if smt == "moneyline":
                _canon = lambda ab: "PHX" if ab == "PHO" else ab
                t0 = _canon(_norm_pm_team(outcomes[0], ea))
                t1 = _canon(_norm_pm_team(outcomes[1], eh))
                ea_c, eh_c = _canon(ea), _canon(eh)
                if t0 != t1:
                    if 0.02 < prices[0] < 0.98 and t0 in (ea_c, eh_c):
                        ent["ml"]["away" if t0 == ea_c else "home"]["Polymarket"] = fmt_am(prob_to_american(prices[0]))
                    if 0.02 < prices[1] < 0.98 and t1 in (ea_c, eh_c):
                        ent["ml"]["home" if t1 == eh_c else "away"]["Polymarket"] = fmt_am(prob_to_american(prices[1]))
            elif smt == "totals" and m.get("line") is not None:
                o0_low = str(outcomes[0] or "").lower()
                ov_p, un_p = (prices[0], prices[1]) if "over" in o0_low else ((prices[1], prices[0]) if "under" in o0_low else (prices[0], prices[1]))
                if 0.25 <= ov_p <= 0.75 and 0.02 < un_p < 0.98:
                    ent["quotes"].append({"venue": "Polymarket", "market": "Total", "line": float(m["line"]), "over": fmt_am(prob_to_american(ov_p)), "under": fmt_am(prob_to_american(un_p))})
            elif smt == "spreads" and m.get("line") is not None:
                ln0 = float(m["line"])
                # Verify sign against question/outcome text when present (e.g., "(-4.5)" vs "(+4.5)")
                _q_txt = str(m.get("question") or outcomes[0] or "")
                _m_sgn = re.search(r"\(([+-][0-9]+(?:\.[0-9]+)?)\)", _q_txt)
                if _m_sgn:
                    _q_val = float(_m_sgn.group(1))
                    if abs(abs(_q_val) - abs(ln0)) < 0.1:
                        ln0 = _q_val
                t0 = _norm_pm_team(outcomes[0], "")
                t1 = _norm_pm_team(outcomes[1], "")
                if 0.25 <= prices[0] <= 0.75 and t0:
                    ent["quotes"].append({"venue": "Polymarket", "market": "Spread", "team": t0, "line": ln0, "odds": fmt_am(prob_to_american(prices[0]))})
                if 0.25 <= prices[1] <= 0.75 and t1:
                    ent["quotes"].append({"venue": "Polymarket", "market": "Spread", "team": t1, "line": -ln0, "odds": fmt_am(prob_to_american(prices[1]))})

    # 3) FREE Public Novig v3 API (0 API key, 0 credits, ~3% fee P2P orderbook!)
    try:
        import novig_client
        nv_games = novig_client.fetch_novig_game_lines("NBA", target_date)
        for n_mu, n_ent in nv_games.items():
            if "@" not in n_mu:
                continue
            na, nh = n_mu.split("@", 1)
            ent = _entry(na, nh)
            if (n_ent.get("ml") or {}).get("home", {}).get("Novig"):
                ent["ml"]["home"]["Novig"] = n_ent["ml"]["home"]["Novig"]
            if (n_ent.get("ml") or {}).get("away", {}).get("Novig"):
                ent["ml"]["away"]["Novig"] = n_ent["ml"]["away"]["Novig"]
            for nq in (n_ent.get("quotes") or []):
                ent["quotes"].append(nq)
    except Exception as _nv_err:
        print(f"  [WARN] Novig NBA skipped: {_nv_err}", flush=True)

    out = {"target_date": target_date, "games": games}
    out_path = os.path.join(BASE_DIR, "game_lines_live.json")
    with open(out_path, "w", encoding="utf-8") as f:
        json.dump(out, f, indent=2)
    return out


def record_game_line_history(gl_snap: Dict[str, Any], target_date: str) -> int:
    """
    Persist opening vs current Kalshi/Polymarket consensus implied probability
    in cache/game_line_history/YYYYMMDD.json to flag sharp STEAM / FADE moves!
    """
    hist_dir = os.path.join(BASE_DIR, "cache", "game_line_history")
    os.makedirs(hist_dir, exist_ok=True)
    h_path = os.path.join(hist_dir, f"{target_date}.json")
    hist: Dict[str, Any] = {}
    if os.path.exists(h_path):
        try:
            hist = json.load(open(h_path, encoding="utf-8"))
        except Exception:
            hist = {}

    def _am_to_prob(s: str) -> Optional[float]:
        try:
            v = float(str(s).replace("+", ""))
            return abs(v) / (abs(v) + 100.0) if v < 0 else 100.0 / (v + 100.0)
        except Exception:
            return None

    games = (gl_snap or {}).get("games") or {}
    moved = 0
    for mu, ent in games.items():
        slot = hist.setdefault(mu, {"ml_open": {}, "ml_cur": {}, "quotes_open": {}, "quotes_cur": {}})
        for side_k in ("home", "away"):
            q = (ent.get("ml") or {}).get(side_k) or {}
            px_list = [_am_to_prob(v) for v in q.values() if _am_to_prob(v) is not None]
            if not px_list:
                continue
            avg_p = round(sum(px_list) / len(px_list) * 100.0, 2)
            slot["ml_cur"][side_k] = avg_p
            if side_k not in slot["ml_open"]:
                slot["ml_open"][side_k] = avg_p
            elif abs(avg_p - float(slot["ml_open"][side_k])) >= 1.5:
                moved += 1
        for q in (ent.get("quotes") or []):
            mkt = q.get("market")
            if mkt == "Spread" and q.get("team") and q.get("odds"):
                qk = f"Spread|{q['team']}|{float(q['line']):+.1f}"
                pv = _am_to_prob(q["odds"])
            elif mkt == "Total" and q.get("over"):
                qk = f"Total|O|{float(q['line']):.1f}"
                pv = _am_to_prob(q["over"])
            else:
                continue
            if pv is None:
                continue
            pp = round(pv * 100.0, 2)
            slot["quotes_cur"][qk] = pp
            if qk not in slot["quotes_open"]:
                slot["quotes_open"][qk] = pp
            elif abs(pp - float(slot["quotes_open"][qk])) >= 1.5:
                moved += 1

    with open(h_path, "w", encoding="utf-8") as f:
        json.dump(hist, f, indent=2)
    return moved


def capture_game_closing_to_history(gl_snap: Dict[str, Any], target_date: str) -> int:
    """Snapshot free Kalshi/Polymarket closing game lines into game_history.csv (0 Odds API credits)."""
    gh_path = os.path.join(BASE_DIR, "game_history.csv")
    if not os.path.exists(gh_path):
        return 0
    rows = list(csv.DictReader(open(gh_path, encoding="utf-8")))
    if not rows:
        return 0
    fieldnames = list(rows[0].keys())
    games = (gl_snap or {}).get("games") or {}
    updated = 0
    for row in rows:
        if str(row.get("date", "")) != str(target_date):
            continue
        if str(row.get("outcome", "")).strip().upper() in ("WIN", "LOSS", "PUSH", "W", "L", "P", "VOID", "DNP"):
            continue
        mu = str(row.get("matchup", "")).replace(" ", "")
        ent = games.get(mu)
        if not ent:
            continue
        mkt = str(row.get("market", ""))
        pick = str(row.get("pick", ""))
        h_abbr = str(row.get("home_abbr", ""))
        if mkt == "ML":
            side_k = "home" if pick.startswith(h_abbr) else "away"
            q = (ent.get("ml") or {}).get(side_k) or {}
            px = q.get("Polymarket") or q.get("Kalshi")
            if px:
                row["closing_line"] = px
                updated += 1
        elif mkt in ("Spread", "Total"):
            try:
                ln_open = float(row.get("line_num", ""))
            except ValueError:
                continue
            qs = [x for x in (ent.get("quotes") or []) if x.get("market") == mkt]
            if mkt == "Spread" and pick:
                _ptm = REV_ABBR_MAP.get(pick.split()[0].upper(), pick.split()[0].upper())
                qs = [x for x in qs if REV_ABBR_MAP.get(str(x.get("team") or "").upper(), str(x.get("team") or "").upper()) == _ptm]
            if not qs:
                continue
            best_q = min(qs, key=lambda x: abs(float(x.get("line", 999)) - ln_open))
            cl = float(best_q["line"])
            row["closing_line"] = f"{cl:.1f}"
            row["clv_pts"] = f"{(ln_open - cl):.2f}" if mkt == "Spread" else f"{(cl - ln_open) if pick.startswith('Over') else (ln_open - cl):.2f}"
            updated += 1
    if updated > 0:
        with open(gh_path, "w", encoding="utf-8", newline="") as f:
            w = csv.DictWriter(f, fieldnames=fieldnames)
            w.writeheader()
            w.writerows(rows)
    return updated


def fetch_sharp_game_odds(target_date: str, force_refresh: bool = False) -> Tuple[Dict[str, Any], str]:
    """
    Ultra-frugal Pinnacle sharp game-line reference feed via The Odds API v4:
      - 1 single HTTP call covers ALL NBA games today (regions=eu, bookmakers=pinnacle, h2h+spreads+totals = 3 credits TOTAL!)
      - 6-hour disk cache (cache/odds_api/sharp_games_YYYYMMDD.json) -> 0 credits on repeat runs!
      - Strictly respects ODDS_RESERVE_CREDITS=20 and daily_cap so 500/month lasts all month!
    """
    key = load_odds_api_key()
    if not key:
        return {}, "No Odds API key"
    import urllib.parse
    os.makedirs(ODDS_CACHE_DIR, exist_ok=True)
    cpath = os.path.join(ODDS_CACHE_DIR, f"sharp_games_{target_date}.json")
    now_ts = time.time()
    raw_data = None
    if (not force_refresh) and os.path.exists(cpath):
        try:
            age = now_ts - os.path.getmtime(cpath)
            if age < ODDS_CACHE_TTL_SEC:
                raw_data = json.load(open(cpath, encoding="utf-8"))
                note = "Pinnacle sharp cache (0 credits)"
        except Exception:
            raw_data = None

    if raw_data is None:
        budget = _load_budget()
        now_et = datetime.now(ET_TZ)
        last_day = calendar.monthrange(now_et.year, now_et.month)[1]
        days_left = max(1, last_day - now_et.day + 1)
        rem = int(budget.get("remaining", 500))
        daily_cap = max(0, (rem - ODDS_RESERVE_CREDITS) // days_left)
        day_used = int(budget.get("day_used", 0))
        est_cost = 3
        if (rem - est_cost) < ODDS_RESERVE_CREDITS or (day_used + est_cost) > daily_cap:
            return {}, f"Pinnacle skipped (budget guard: {rem} left, day {day_used}/{daily_cap})"
        url = (
            "https://api.the-odds-api.com/v4/sports/basketball_nba/odds"
            f"?apiKey={urllib.parse.quote(key)}&regions=eu&markets=h2h,spreads,totals"
            "&bookmakers=pinnacle&oddsFormat=american"
        )
        try:
            req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0"})
            with urllib.request.urlopen(req, timeout=10) as r:
                raw_data = json.loads(r.read().decode("utf-8"))
                hdr_rem = r.headers.get("x-requests-remaining")
                hdr_used = r.headers.get("x-requests-used")
                if hdr_rem is not None:
                    budget["remaining"] = int(float(hdr_rem))
                else:
                    budget["remaining"] = max(0, rem - est_cost)
                if hdr_used is not None:
                    budget["used"] = int(float(hdr_used))
                budget["day_used"] = day_used + est_cost
                _save_budget(budget)
            with open(cpath, "w", encoding="utf-8") as f:
                json.dump(raw_data, f, indent=2)
            note = f"Pinnacle live (3 credits, {budget['remaining']} left)"
        except Exception as ex:
            return {}, f"Pinnacle fetch skipped ({ex.__class__.__name__})"

    # Normalize into {AWAY@HOME: {ml, quotes}} matching game_lines_live.json schema
    out: Dict[str, Any] = {}
    for ev in (raw_data or []):
        ct = ev.get("commence_time")
        if not ct:
            continue
        dt_et = datetime.fromisoformat(ct.replace("Z", "+00:00")).astimezone(ET_TZ)
        if dt_et.strftime("%Y%m%d") != target_date:
            continue
        ka = TEAM_NAME_TO_ABBR.get(str(ev.get("away_team") or "").lower(), "")
        kh = TEAM_NAME_TO_ABBR.get(str(ev.get("home_team") or "").lower(), "")
        if not ka or not kh:
            continue
        ea, eh = REV_ABBR_MAP.get(ka, ka), REV_ABBR_MAP.get(kh, kh)
        ent = {"ml": {"home": {}, "away": {}}, "quotes": []}
        for bm in (ev.get("bookmakers") or []):
            if str(bm.get("key") or "").lower() != "pinnacle":
                continue
            for mk in (bm.get("markets") or []):
                mk_k = mk.get("key")
                ocs = mk.get("outcomes") or []
                if mk_k == "h2h":
                    for o in ocs:
                        ot = TEAM_NAME_TO_ABBR.get(str(o.get("name") or "").lower(), "")
                        oe = REV_ABBR_MAP.get(ot, ot)
                        pr = int(round(float(o.get("price", 0))))
                        if oe == eh: ent["ml"]["home"]["Pinnacle"] = fmt_am(pr)
                        elif oe == ea: ent["ml"]["away"]["Pinnacle"] = fmt_am(pr)
                elif mk_k == "spreads":
                    for o in ocs:
                        ot = TEAM_NAME_TO_ABBR.get(str(o.get("name") or "").lower(), "")
                        oe = REV_ABBR_MAP.get(ot, ot)
                        if o.get("point") is not None:
                            ent["quotes"].append({"venue": "Pinnacle", "market": "Spread", "team": oe, "line": float(o["point"]), "odds": fmt_am(int(round(float(o.get("price", -110)))))})
                elif mk_k == "totals":
                    ov_o = next((o for o in ocs if str(o.get("name", "")).lower() == "over"), None)
                    un_o = next((o for o in ocs if str(o.get("name", "")).lower() == "under"), None)
                    if ov_o and ov_o.get("point") is not None:
                        ent["quotes"].append({
                            "venue": "Pinnacle", "market": "Total", "line": float(ov_o["point"]),
                            "over": fmt_am(int(round(float(ov_o.get("price", -110))))),
                            "under": fmt_am(int(round(float(un_o.get("price", -110))))) if un_o else None,
                        })
        out[f"{ea}@{eh}"] = ent
    return out, note


def main() -> None:
    ap = argparse.ArgumentParser(description="Update daily_board.json with live Kalshi, Polymarket, FanDuel & PrizePicks odds")
    ap.add_argument("--board", default=DEFAULT_BOARD)
    ap.add_argument("--date", default=None, help="YYYYMMDD (defaults to board target_date)")
    ap.add_argument("--from-snapshot", default=None, help="Optional cached JSON snapshot path")
    ap.add_argument("--force-odds-api", action="store_true", help="Bypass 6-hour Odds API cache (uses monthly credits)")
    ap.add_argument("--no-odds-api", action="store_true", help="Skip The Odds API (Kalshi & Polymarket only)")
    ap.add_argument("--drop-estimated", action="store_true", help="Remove any prop without a live Kalshi, Polymarket, or PrizePicks line")
    ap.add_argument("--capture-closing", action="store_true", help="Snapshot free Kalshi/Polymarket closing lines & CLV into history.csv")
    ap.add_argument("--auto-discover", action="store_true", help="Add extra liquid balanced pre-game Kalshi NBA props (0 Odds API credits)")
    ap.add_argument("--out-board", default=None, help="Optional output board path (defaults to --board)")
    args = ap.parse_args()

    board = json.load(open(args.board, encoding="utf-8"))
    target_date = args.date or board.get("target_date")
    if args.from_snapshot:
        snap = json.load(open(args.from_snapshot, encoding="utf-8"))
        print(f"Loaded snapshot: {len(snap.get('kalshi', []))} Kalshi | {len(snap.get('polymarket', []))} Polymarket")
    else:
        kal_games, pm_slugs = derive_games_from_board(board, target_date)
        print(f"Fetching live Kalshi ({len(kal_games)} games) & Polymarket ({len(pm_slugs)} games) for {target_date}...")
        snap = fetch_live_markets(kal_games, pm_slugs)
        print(f"Fetched: {len(snap['kalshi'])} Kalshi | {len(snap['polymarket'])} Polymarket markets")

    if (not args.no_odds_api) and (not args.capture_closing):
        wanted_games = set()
        for spec in (board.get("props") or {}).values():
            mu = str(spec.get("matchup") or "")
            if "@" in mu:
                a, h = [x.strip().upper() for x in mu.split("@", 1)]
                wanted_games.add((ABBR_MAP.get(a, a), ABBR_MAP.get(h, h)))
            elif "vs" in mu.lower():
                h, a = [x.strip().upper() for x in re.split(r"(?i)\bvs\.?\b", mu, maxsplit=1)]
                wanted_games.add((ABBR_MAP.get(a, a), ABBR_MAP.get(h, h)))
        oa_rows, oa_summary = fetch_odds_api_lines(target_date, wanted_games, force_refresh=args.force_odds_api)
        snap["odds_api"] = oa_rows
    else:
        snap["odds_api"] = []
        oa_summary = "closing-mode (0 credits)" if args.capture_closing else "skipped"

    game_states = fetch_espn_game_states(target_date) if not args.from_snapshot else {}
    n = match_and_update_board(board, snap, drop_estimated=args.drop_estimated, game_states=game_states, auto_discover=args.auto_discover)
    gl_snap = {"games": {}}
    if not args.from_snapshot:
        kal_games_g, pm_slugs_g = derive_games_from_board(board, target_date)
        gl_snap = fetch_live_game_lines(kal_games_g, pm_slugs_g, target_date)
        # Merge ultra-frugal 3-credit Pinnacle sharp reference lines (6h disk cache!)
        if (not args.no_odds_api) and (not args.capture_closing):
            pin_map, pin_note = fetch_sharp_game_odds(target_date, force_refresh=args.force_odds_api)
            for mu_k, pin_ent in (pin_map or {}).items():
                dst = gl_snap["games"].setdefault(mu_k, {"ml": {"home": {}, "away": {}}, "spread": {"home": {}, "away": {}, "lines": {}}, "total": {"over": {}, "under": {}, "lines": {}}, "quotes": []})
                dst["ml"]["home"].update(pin_ent["ml"]["home"])
                dst["ml"]["away"].update(pin_ent["ml"]["away"])
                dst["quotes"].extend(pin_ent["quotes"])
            if pin_map:
                with open(os.path.join(BASE_DIR, "game_lines_live.json"), "w", encoding="utf-8") as f:
                    json.dump(gl_snap, f, indent=2)
            print(f"  [SHARP] {pin_note} ({len(pin_map)} games matched)")
        n_gm = record_game_line_history(gl_snap, target_date)
        print(f"Fetched live game-line shopping (Kalshi + Polymarket) for {len(gl_snap.get('games', {}))} game(s) ({n_gm} sharp moves) -> game_lines_live.json (0 extra prop credits)")
    n_moved = record_line_history(board, target_date)
    if args.capture_closing:
        n_clv = capture_closing_to_history(board, target_date)
        n_gclv = capture_game_closing_to_history(gl_snap, target_date)
        print(f"  [CLV] Captured closing lines for {n_clv} prop(s) in history.csv & {n_gclv} game line(s) in game_history.csv (0 Odds API credits).")
    mode_lbl = "LIVE ONLY (zero estimated)" if args.drop_estimated else "live + estimated"
    board["notes"] = (
        f"Slate {target_date[:4]}-{target_date[4:6]}-{target_date[6:]} — "
        f"{n} verified live lines ({mode_lbl}; {n_moved} moved vs open). {oa_summary}."
    )
    out_path = args.out_board or args.board
    with open(out_path, "w", encoding="utf-8") as f:
        json.dump(board, f, indent=2)
    print(f"\nUpdated {n}/{len(board['props'])} props ({mode_lbl}; {n_moved} moved vs open) -> {out_path}")


if __name__ == "__main__":
    main()
