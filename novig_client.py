"""Free Public Novig API v3 Client (0 API keys, 0 Odds API credits!).

Uses Novig's official unauthenticated read-only catalog endpoints:
  - GET https://api.novig.com/v3/public/catalog/events?league=NBA|NFL|NHL
  - GET https://api.novig.com/v3/public/catalog/markets?league=NBA|NFL|NHL&marketType=...
  - GET https://api.novig.com/v3/public/catalog/markets?event=...

Prices come directly from Novig's peer-to-peer orderbook:
  - Executable taker ask on outcome A = 1.0 - best_bid(outcome B) (or direct ask.price if present)
  - Adjusted for Novig's exact pregame fee coefficient (`fee.preGame.coefficient`, typically 0.03)
All responses are cached briefly on disk (`cache/novig/`) with polite pacing to avoid HTTP 429s.
"""
from __future__ import annotations

import json
import os
import re
import time
import urllib.request
from datetime import datetime
from typing import Any, Dict, List, Optional, Tuple
from zoneinfo import ZoneInfo

ET_TZ = ZoneInfo("America/New_York")
BASE_DIR = os.path.dirname(os.path.abspath(__file__))
NOVIG_CACHE_DIR = os.path.join(BASE_DIR, "cache", "novig")
NOVIG_PUBLIC_BASE = "https://api.novig.com/v3/public"

# Map full team name keywords -> canonical abbreviations per league
TEAM_NAME_MAP: Dict[str, Dict[str, str]] = {
    "NBA": {
        "hawks": "ATL", "celtics": "BOS", "nets": "BKN", "hornets": "CHA", "bulls": "CHI",
        "cavaliers": "CLE", "mavericks": "DAL", "nuggets": "DEN", "pistons": "DET",
        "warriors": "GS", "rockets": "HOU", "pacers": "IND", "clippers": "LAC",
        "lakers": "LAL", "grizzlies": "MEM", "heat": "MIA", "bucks": "MIL",
        "timberwolves": "MIN", "pelicans": "NO", "knicks": "NY", "thunder": "OKC",
        "magic": "ORL", "76ers": "PHI", "suns": "PHX", "trail blazers": "POR",
        "kings": "SAC", "spurs": "SA", "raptors": "TOR", "jazz": "UTAH", "wizards": "WSH",
    },
    "NFL": {
        "cardinals": "ARI", "falcons": "ATL", "ravens": "BAL", "bills": "BUF", "panthers": "CAR",
        "bears": "CHI", "bengals": "CIN", "browns": "CLE", "cowboys": "DAL", "broncos": "DEN",
        "lions": "DET", "packers": "GB", "texans": "HOU", "colts": "IND", "jaguars": "JAX",
        "chiefs": "KC", "raiders": "LV", "chargers": "LAC", "rams": "LAR", "dolphins": "MIA",
        "vikings": "MIN", "patriots": "NE", "saints": "NO", "giants": "NYG", "jets": "NYJ",
        "eagles": "PHI", "steelers": "PIT", "49ers": "SF", "seahawks": "SEA", "buccaneers": "TB",
        "titans": "TEN", "commanders": "WSH",
    },
    "NHL": {
        "ducks": "ANA", "bruins": "BOS", "sabres": "BUF", "flames": "CGY", "hurricanes": "CAR",
        "blackhawks": "CHI", "avalanche": "COL", "blue jackets": "CBJ", "stars": "DAL",
        "red wings": "DET", "oilers": "EDM", "panthers": "FLA", "kings": "LAK", "wild": "MIN",
        "canadiens": "MTL", "predators": "NSH", "devils": "NJD", "islanders": "NYI",
        "rangers": "NYR", "senators": "OTT", "flyers": "PHI", "penguins": "PIT", "sharks": "SJS",
        "kraken": "SEA", "blues": "STL", "lightning": "TBL", "maple leafs": "TOR", "mammoth": "UTA",
        "utah": "UTA", "canucks": "VAN", "golden knights": "VGK", "capitals": "WSH", "jets": "WPG",
    },
}

NOVIG_ALIAS_CANON_BY_LG = {
    "NBA": {"GSW": "GS", "NOP": "NO", "NYK": "NY", "SAS": "SA", "WAS": "WSH", "PHO": "PHX", "UTA": "UTAH"},
    "NFL": {"WAS": "WSH", "JAC": "JAX", "LA": "LAR"},
    "NHL": {"LA": "LAK", "NJ": "NJD", "SJ": "SJS", "TB": "TBL", "WAS": "WSH", "VEG": "VGK", "MON": "MTL", "CAL": "CGY", "UTAH": "UTA"},
}


def _clip(v: float, lo: float, hi: float) -> float:
    return max(lo, min(hi, float(v)))


def _prob_to_am(p: float) -> str:
    p = _clip(p, 0.01, 0.99)
    if p > 0.5:
        v = int(round(-100.0 * p / (1.0 - p)))
        return "+100" if v == -100 else str(v)
    return f"+{int(round(100.0 * (1.0 - p) / p))}"


def _fee_adj_p(ask_p: float, fee_coeff: float = 0.03) -> float:
    p = _clip(ask_p, 0.01, 0.99)
    return _clip(p + max(0.0, fee_coeff) * p * (1.0 - p), 0.01, 0.99)


def _cached_get(path_and_query: str, cache_name: str, ttl_sec: int = 180) -> Optional[Dict[str, Any]]:
    os.makedirs(NOVIG_CACHE_DIR, exist_ok=True)
    cp = os.path.join(NOVIG_CACHE_DIR, re.sub(r"[^a-zA-Z0-9_.-]", "_", cache_name) + ".json")
    if os.path.exists(cp) and (time.time() - os.path.getmtime(cp)) < ttl_sec:
        try:
            with open(cp, "r", encoding="utf-8") as f:
                return json.load(f)
        except Exception:
            pass
    url = f"{NOVIG_PUBLIC_BASE}{path_and_query}"
    for attempt in range(2):
        try:
            time.sleep(0.35 + attempt * 0.8)
            req = urllib.request.Request(url, headers={"User-Agent": "GreenCheckProps/1.0"})
            with urllib.request.urlopen(req, timeout=10) as r:
                data = json.loads(r.read().decode("utf-8", errors="ignore"))
            with open(cp, "w", encoding="utf-8") as f:
                json.dump(data, f)
            return data
        except Exception as exc:
            if "429" in str(exc) and attempt == 0:
                continue
            return None
    return None


def _match_team_abbr(text: str, league: str) -> str:
    low = str(text or "").lower()
    tmap = TEAM_NAME_MAP.get(league.upper(), {})
    for kw, ab in sorted(tmap.items(), key=lambda x: -len(x[0])):
        if kw in low:
            return ab
    # Fallback: uppercase token
    toks = re.findall(r"[A-Z]{2,4}", str(text or "").upper())
    amap = NOVIG_ALIAS_CANON_BY_LG.get(league.upper(), {})
    for tk in toks:
        c = amap.get(tk, tk)
        if c in tmap.values():
            return c
    return ""


def _parse_event_pair(desc: str, league: str) -> Tuple[str, str]:
    """Parse 'Away Team @ Home Team' -> (away_abbr, home_abbr)."""
    if "@" not in desc:
        return "", ""
    a_part, h_part = desc.split("@", 1)
    return _match_team_abbr(a_part, league), _match_team_abbr(h_part, league)


def _outcome_taker_asks(outcomes: List[Dict[str, Any]], fee_coeff: float) -> Tuple[Optional[float], Optional[float]]:
    """Compute fee-adjusted taker ask probabilities (p0, p1) for a 2-outcome peer-to-peer Novig market."""
    if len(outcomes) != 2:
        return None, None
    def _bid(o: Dict[str, Any]) -> Optional[float]:
        b = o.get("bid")
        if isinstance(b, dict) and b.get("price") not in (None, ""):
            try:
                v = float(b["price"])
                return v if 0.01 <= v <= 0.99 else None
            except ValueError:
                return None
        return None

    def _ask(o: Dict[str, Any]) -> Optional[float]:
        a = o.get("ask")
        if isinstance(a, dict) and a.get("price") not in (None, ""):
            try:
                v = float(a["price"])
                return v if 0.01 <= v <= 0.99 else None
            except ValueError:
                return None
        return None

    b0, b1 = _bid(outcomes[0]), _bid(outcomes[1])
    a0 = _ask(outcomes[0])
    a1 = _ask(outcomes[1])
    # Liquidity / spread guard: skip thin/stale books where combined bids < 0.88 (>12c spread!)
    if a0 is None and a1 is None:
        if b0 is None or b1 is None or (b0 + b1) < 0.88:
            return None, None
    # In a binary P2P exchange orderbook, resting bid on outcome 1 IS taker ask on outcome 0 (1 - bid1)
    p0_raw = a0 if a0 is not None else ((1.0 - b1) if b1 is not None else None)
    p1_raw = a1 if a1 is not None else ((1.0 - b0) if b0 is not None else None)
    p0 = _fee_adj_p(p0_raw, fee_coeff) if p0_raw is not None else None
    p1 = _fee_adj_p(p1_raw, fee_coeff) if p1_raw is not None else None
    return p0, p1


def _event_date_et(starts_ts_ms: Any) -> str:
    try:
        ms = float(starts_ts_ms)
        return datetime.fromtimestamp(ms / 1000.0, tz=ET_TZ).strftime("%Y%m%d")
    except Exception:
        return ""


def fetch_novig_events(league: str, target_date: Optional[str] = None, ttl_sec: int = 180) -> Dict[str, Dict[str, Any]]:
    """Return {eventId: {'away': ..., 'home': ..., 'matchup': 'A@H', 'date': 'YYYYMMDD', 'status': ...}}."""
    lg = league.upper()
    data = _cached_get(f"/catalog/events?league={lg}&limit=100", f"events_{lg}", ttl_sec=ttl_sec) or {}
    out: Dict[str, Dict[str, Any]] = {}
    for ev in (data.get("items") or []):
        eid = str(ev.get("eventId") or "")
        st = str(ev.get("status") or "").upper()
        if not eid or "PREGAME" not in st:
            continue
        ed = _event_date_et(ev.get("startsTs"))
        if target_date and ed and ed != target_date:
            continue
        aw, hm = _parse_event_pair(str(ev.get("description") or ""), lg)
        if not aw or not hm:
            continue
        out[eid] = {"event_id": eid, "away": aw, "home": hm, "matchup": f"{aw}@{hm}", "date": ed, "status": st}
    return out


def fetch_novig_game_lines(league: str, target_date: str, ttl_sec: int = 180) -> Dict[str, Dict[str, Any]]:
    """Fetch live Novig game lines (`MONEY`, `SPREAD`, `TOTAL`) keyed by 'AWAY@HOME'."""
    lg = league.upper()
    events = fetch_novig_events(lg, target_date=target_date, ttl_sec=ttl_sec)
    if not events:
        return {}
    out: Dict[str, Dict[str, Any]] = {}
    for eid, einfo in events.items():
        mu, aw, hm = einfo["matchup"], einfo["away"], einfo["home"]
        ent: Dict[str, Any] = {"ml": {"home": {}, "away": {}}, "quotes": [], "spreads": [], "totals": []}
        # Filter directly by game-line marketType (avoids player props filling the page!)
        _mtypes = "MONEY,SPREAD,TOTAL,MONEY_1H,SPREAD_1H,TOTAL_1H" if lg == "NFL" else "MONEY,SPREAD,TOTAL"
        data = _cached_get(f"/catalog/markets?event={eid}&marketType={_mtypes}&limit=100", f"gl_mkts_{lg}_{target_date}_{eid}", ttl_sec=ttl_sec) or {}
        for m in (data.get("items") or []):
            mt = str(m.get("marketType") or "").upper()
            if mt not in ("MONEY", "SPREAD", "TOTAL", "MONEY_1H", "SPREAD_1H", "TOTAL_1H"):
                continue
            is_h1 = mt.endswith("_1H")
            base_mt = mt[:-3] if is_h1 else mt
            if str(m.get("status") or "").upper() != "OPEN":
                continue
            ocs = m.get("outcomes") or []
            if len(ocs) != 2:
                continue
            fee_c = 0.03
            try:
                _fc = ((m.get("fee") or {}).get("preGame") or {}).get("coefficient")
                fee_c = float(_fc) if _fc is not None and _fc != "" else 0.03
            except Exception:
                fee_c = 0.03
            p0, p1 = _outcome_taker_asks(ocs, fee_c)
            if p0 is None and p1 is None:
                continue
            s0 = str(ocs[0].get("side") or "").upper()
            s1 = str(ocs[1].get("side") or "").upper()
            ent.setdefault("h1_ml", {"home": {}, "away": {}})
            ent.setdefault("h1_quotes", [])
            q_tgt = ent["h1_quotes"] if is_h1 else ent["quotes"]
            ml_tgt = ent["h1_ml"] if is_h1 else ent["ml"]
            if base_mt == "MONEY":
                if s0 == "HOME" and p0 is not None and 0.02 < p0 < 0.98:
                    ml_tgt["home"]["Novig"] = _prob_to_am(p0)
                elif s0 == "AWAY" and p0 is not None and 0.02 < p0 < 0.98:
                    ml_tgt["away"]["Novig"] = _prob_to_am(p0)
                if s1 == "HOME" and p1 is not None and 0.02 < p1 < 0.98:
                    ml_tgt["home"]["Novig"] = _prob_to_am(p1)
                elif s1 == "AWAY" and p1 is not None and 0.02 < p1 < 0.98:
                    ml_tgt["away"]["Novig"] = _prob_to_am(p1)
            elif base_mt == "SPREAD" and m.get("strike") is not None:
                try:
                    st_val = float(m["strike"])
                except Exception:
                    continue
                for o, px, sd in ((ocs[0], p0, s0), (ocs[1], p1, s1)):
                    if px is None or not (0.20 <= px <= 0.80):
                        continue
                    tm = hm if sd == "HOME" else (aw if sd == "AWAY" else _match_team_abbr(o.get("name", ""), lg))
                    ms = re.search(r"([+-][0-9]+(?:\.[0-9]+)?)", str(o.get("name") or ""))
                    if not ms:
                        continue
                    ln = float(ms.group(1))
                    if tm:
                        am_s = _prob_to_am(px)
                        q_tgt.append({"venue": "Novig", "market": "Spread", "team": tm, "line": ln, "odds": am_s, "ya": px, "na": (p1 if o is ocs[0] else p0) or (1.0 - px)})
                        if not is_h1:
                            ent["spreads"].append({"team": tm, "line": ln, "odds": am_s})
            elif base_mt == "TOTAL" and m.get("strike") is not None:
                try:
                    st_val = float(m["strike"])
                except Exception:
                    continue
                po = p0 if s0 == "OVER" else (p1 if s1 == "OVER" else None)
                pu = p0 if s0 == "UNDER" else (p1 if s1 == "UNDER" else None)
                if po is not None and pu is not None and 0.20 <= po <= 0.80 and 0.20 <= pu <= 0.80:
                    ov_s, un_s = _prob_to_am(po), _prob_to_am(pu)
                    q_tgt.append({"venue": "Novig", "market": "Total", "line": st_val, "over": ov_s, "under": un_s, "ya": po, "na": pu})
                    if not is_h1:
                        ent["totals"].append({"line": st_val, "over": ov_s, "under": un_s})
        if ent["ml"]["home"] or ent["ml"]["away"] or ent["quotes"] or ent.get("h1_quotes") or (ent.get("h1_ml") or {}).get("home") or (ent.get("h1_ml") or {}).get("away"):
            out[mu] = ent
    return out


if __name__ == "__main__":
    today = datetime.now(ET_TZ).strftime("%Y%m%d")
    for lg in ("NBA", "NFL", "NHL"):
        res = fetch_novig_game_lines(lg, today)
        print(f"[NOVIG {lg}] {len(res)} game(s) with live quotes on {today}:")
        for mu, d in list(res.items())[:4]:
            print(f"  {mu}: ML={d['ml']} | spreads={len(d['spreads'])} | totals={len(d['totals'])}")
