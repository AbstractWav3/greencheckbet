#!/usr/bin/env python3
"""
GreenCheck CBB v1.0 — Men's College Basketball Game Lines & Player Props Engine
Zero Odds API credits by default! Powered by live public feeds:
  - BartTorvik 2027 Team Results (365 D1 teams: AdjOE, AdjDE, Barthag, AdjT, SOS)
  - BartTorvik 2027 Four Factors (eFG%, TO%, OR%, DR%, FTR, 3P%, 3pD%, 3P Rate)
  - BartTorvik 2027 Player Advanced Stats (5,200+ D1 players: GP, MPG, USG, PPG/RPG/APG/3PM)
  - ESPN Men's CBB API (full D1 slate, neutral-site flag, logos, DraftKings open/close odds, boxscores)
  - Kalshi Trade API (KXNCAAMBGAME, KXNCAAMBSPREAD, KXNCAAMBTOTAL, KXNCAAMB1HSPREAD, KXNCAAMB1HTOTAL)
  - Optional editable local player prop board (cbb_board.json) for sportsbook/DFS pricing

Features:
  - Canonical ESPN <-> BartTorvik <-> Kalshi team-ID mapper (cache/cbb/team_map.json)
  - Possession-based matchup engine w/ Four Factors deltas & neutral-site/altitude HCA
  - 10,000-trial vectorized coupled 1H/2H Monte Carlo simulator with OT resolution
  - Game Lines: Full-Game Spread, Total, Moneyline + 1H Spread, 1H Total
  - Player Props: PTS, REB, AST, 3PM, PRA (priced from cbb_board.json + model fair projections)
  - Walk-forward tuner (--tune-cbb), auto-grader (--grade-only), and exact GreenCheck JSON/CSV contracts

UConn Huskies Edition (#000E2F / #FFFFFF / #E4002B).
"""
from __future__ import annotations

import argparse
import csv
import io
import json
import math
import os
import re
import time
import unicodedata
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple
from zoneinfo import ZoneInfo

import numpy as np
import requests

ET_TZ = ZoneInfo("America/New_York")
BASE_DIR = Path(__file__).resolve().parent
REPORTS_DIR = BASE_DIR / "reports"
CACHE_DIR = BASE_DIR / "cache" / "cbb"
TUNE_PATH = CACHE_DIR / "tune_latest.json"
TEAM_MAP_PATH = CACHE_DIR / "team_map.json"
BOARD_PATH = BASE_DIR / "cbb_board.json"
CBB_JSON = REPORTS_DIR / "cbb_latest.json"
GAME_HIST = BASE_DIR / "cbb_game_history.csv"
PROP_HIST = BASE_DIR / "cbb_history.csv"

ESPN_CBB = "https://site.api.espn.com/apis/site/v2/sports/basketball/mens-college-basketball"
KALSHI_API = "https://api.elections.kalshi.com/trade-api/v2/markets"
TORVIK_TEAMS_URL = "https://barttorvik.com/{year}_team_results.json"
TORVIK_FF_URL = "https://barttorvik.com/{year}_fffinal.csv"
TORVIK_PLAYERS_URL = "https://barttorvik.com/getadvstats.php?year={year}&csv=1"

HTTP_HEADERS = {
    "User-Agent": (
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
        "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36"
    ),
    "Accept": "application/json,text/csv,text/plain,*/*",
}

MONTH_ABBR = {
    "01": "JAN", "02": "FEB", "03": "MAR", "04": "APR", "05": "MAY", "06": "JUN",
    "07": "JUL", "08": "AUG", "09": "SEP", "10": "OCT", "11": "NOV", "12": "DEC",
}

HIGH_ALTITUDE_TEAMS = {
    "air force", "byu", "colorado", "colorado st", "colorado state", "denver",
    "new mexico", "new mexico st", "new mexico state", "northern arizona",
    "northern colorado", "utah", "utah st", "utah state", "utah valley",
    "weber st", "weber state", "wyoming", "nevada", "unlv", "idaho st", "idaho state",
    "montana", "montana st", "montana state", "boise st", "boise state",
}

# Explicit aliases: normalized ESPN location/display -> normalized BartTorvik name
EXPLICIT_ALIASES = {
    "uconn": "connecticut",
    "uconn huskies": "connecticut",
    "connecticut huskies": "connecticut",
    "lsu new orleans": "new orleans",
    "new orleans privateers": "new orleans",
    "texas a m corpus christi": "texas a m corpus chris",
    "tamu corpus christi": "texas a m corpus chris",
    "ole miss": "mississippi",
    "miami": "miami fl",
    "miami fl": "miami fl",
    "miami hurricanes": "miami fl",
    "miami oh": "miami oh",
    "miami redhawks": "miami oh",
    "nc state": "n c st",
    "nc state wolfpack": "n c st",
    "north carolina state": "n c st",
    "n c state": "n c st",
    "n c st": "n c st",
    "seattle u": "seattle",
    "seattle u redhawks": "seattle",
    "uic": "illinois chicago",
    "uic flames": "illinois chicago",
    "pitt": "pittsburgh",
    "st johns": "st john s",
    "saint johns": "st john s",
    "st josephs": "saint joseph s",
    "saint josephs": "saint joseph s",
    "st marys": "saint mary s",
    "saint marys": "saint mary s",
    "st bonaventure": "st bonaventure",
    "st peters": "saint peter s",
    "saint peters": "saint peter s",
    "mount st marys": "mount st mary s",
    "mt st marys": "mount st mary s",
    "umass": "massachusetts",
    "umass lowell": "umass lowell",
    "unlv": "unlv",
    "usc": "usc",
    "ucla": "ucla",
    "lsu": "lsu",
    "smu": "smu",
    "tcu": "tcu",
    "byu": "byu",
    "vcu": "vcu",
    "ucf": "ucf",
    "utsa": "utsa",
    "utep": "utep",
    "utrgv": "ut rio grande valley",
    "texas rio grande valley": "ut rio grande valley",
    "liu": "liu",
    "long island": "liu",
    "long island university": "liu",
    "fiu": "fiu",
    "fau": "florida atlantic",
    "siu edwardsville": "siu edwardsville",
    "siue": "siu edwardsville",
    "se louisiana": "southeastern louisiana",
    "southeastern la": "southeastern louisiana",
    "se missouri st": "southeast missouri st",
    "southeast missouri state": "southeast missouri st",
    "ualbany": "albany",
    "umbc": "umbc",
    "uncg": "unc greensboro",
    "uncw": "unc wilmington",
    "unca": "unc asheville",
    "app state": "appalachian st",
    "appalachian state": "appalachian st",
    "cal": "california",
    "cal st fullerton": "cal st fullerton",
    "csun": "cal st northridge",
    "cal state northridge": "cal st northridge",
    "cal state bakersfield": "cal st bakersfield",
    "cal state fullerton": "cal st fullerton",
    "uc santa barbara": "uc santa barbara",
    "ucsb": "uc santa barbara",
    "uc irvine": "uc irvine",
    "uci": "uc irvine",
    "uc davis": "uc davis",
    "uc riverside": "uc riverside",
    "uc san diego": "uc san diego",
    "ucsd": "uc san diego",
    "loyola chicago": "loyola chicago",
    "loyola marymount": "loyola marymount",
    "lmu": "loyola marymount",
    "loyola md": "loyola md",
    "loyola maryland": "loyola md",
    "saint louis": "saint louis",
    "st louis": "saint louis",
    "san jose state": "san jose st",
    "san jose st": "san jose st",
    "sam houston": "sam houston st",
    "sam houston state": "sam houston st",
    "nicholls": "nicholls st",
    "nicholls state": "nicholls st",
    "mcneese": "mcneese st",
    "mcneese state": "mcneese st",
    "grambling": "grambling st",
    "grambling state": "grambling st",
    "mississippi valley": "mississippi valley st",
    "mississippi valley state": "mississippi valley st",
    "mvsu": "mississippi valley st",
    "south carolina upstate": "usc upstate",
    "gardner webb": "gardner webb",
    "ul monroe": "louisiana monroe",
    "ulm": "louisiana monroe",
    "louisiana": "louisiana",
    "la lafayette": "louisiana",
    "little rock": "arkansas little rock",
    "ualr": "arkansas little rock",
    "omaha": "nebraska omaha",
    "kansas city": "umkc",
    "umkc": "umkc",
    "charleston": "charleston",
    "college of charleston": "charleston",
    "central conn st": "central connecticut",
    "central connecticut state": "central connecticut",
    "ccsu": "central connecticut",
    "east tennessee state": "east tennessee st",
    "etsu": "east tennessee st",
    "middle tennessee": "middle tennessee",
    "mtsu": "middle tennessee",
    "western kentucky": "western kentucky",
    "wku": "western kentucky",
    "ut martin": "tennessee martin",
    "tennessee tech": "tennessee tech",
    "green bay": "green bay",
    "milwaukee": "milwaukee",
    "detroit mercy": "detroit mercy",
    "detroit": "detroit mercy",
    "iu indy": "iu indy",
    "iupui": "iu indy",
    "purdue fort wayne": "purdue fort wayne",
    "penn": "penn",
    "pennsylvania": "penn",
    "queens": "queens",
    "queens university": "queens",
    "st thomas": "st thomas",
    "st thomas minnesota": "st thomas",
    "tarleton": "tarleton st",
    "tarleton state": "tarleton st",
    "cal baptist": "cal baptist",
    "california baptist": "cal baptist",
    "west georgia": "west georgia",
    "stonehill": "stonehill",
    "le moyne": "le moyne",
    "mercyhurst": "mercyhurst",
    "new haven": "new haven",
    "florida g c": "florida gulf coast",
    "fgcu": "florida gulf coast",
    "njit": "njit",
    "vmi": "vmi",
    "hawai i": "hawaii",
    "hawaii": "hawaii",
    "prairie view": "prairie view a m",
    "prairie view a m": "prairie view a m",
    "texas southern": "texas southern",
    "alabama a m": "alabama a m",
    "florida a m": "florida a m",
    "north carolina a t": "north carolina a t",
    "nc a t": "north carolina a t",
    "william mary": "william mary",
    "saint francis": "saint francis",
    "st francis pa": "saint francis",
    "fairleigh dickinson": "fairleigh dickinson",
    "fdu": "fairleigh dickinson",
    "gw": "george washington",
    "gmu": "george mason",
    "army": "army",
    "army west point": "army",
    "navy": "navy",
    "stephen f austin": "stephen f austin",
    "sfa": "stephen f austin",
    "abilene christian": "abilene christian",
    "texas a m commerce": "east texas a m",
    "east texas a m": "east texas a m",
    "north carolina central": "n c central",
    "south carolina state": "south carolina st",
    "sc state": "south carolina st",
    "missouri state": "missouri st",
    "illinois state": "illinois st",
    "indiana state": "indiana st",
    "wichita state": "wichita st",
    "san diego state": "san diego st",
    "fresno state": "fresno st",
    "oregon state": "oregon st",
    "washington state": "washington st",
    "arizona state": "arizona st",
    "colorado state": "colorado st",
    "utah state": "utah st",
    "boise state": "boise st",
    "kansas state": "kansas st",
    "iowa state": "iowa st",
    "oklahoma state": "oklahoma st",
    "ohio state": "ohio st",
    "penn state": "penn st",
    "michigan state": "michigan st",
    "florida state": "florida st",
    "mississippi state": "mississippi st",
    "kent state": "kent st",
    "ball state": "ball st",
    "georgia state": "georgia st",
    "texas state": "texas st",
    "arkansas state": "arkansas st",
    "weber state": "weber st",
    "idaho state": "idaho st",
    "montana state": "montana st",
    "portland state": "portland st",
    "sacramento state": "sacramento st",
    "wright state": "wright st",
    "cleveland state": "cleveland st",
    "youngstown state": "youngstown st",
    "murray state": "murray st",
    "morehead state": "morehead st",
    "morgan state": "morgan st",
    "norfolk state": "norfolk st",
    "delaware state": "delaware st",
    "coppin state": "coppin st",
    "jackson state": "jackson st",
    "alcorn state": "alcorn st",
    "alabama state": "alabama st",
    "kennesaw state": "kennesaw st",
    "jacksonville state": "jacksonville st",
    "long beach state": "long beach st",
    "chicago state": "chicago st",
}


def cbb_season_year(date_str: Optional[str] = None) -> int:
    """Return BartTorvik season year (e.g. 20261229 -> 2027, 20270315 -> 2027)."""
    ds = (date_str or datetime.now(ET_TZ).strftime("%Y%m%d")).replace("-", "")[:8]
    y, m = int(ds[:4]), int(ds[4:6])
    return y + 1 if m >= 9 else y


def _clip(v: float, lo: float, hi: float) -> float:
    return max(lo, min(hi, float(v)))


def _safe_float(v: Any, default: Optional[float] = None) -> Optional[float]:
    try:
        if v is None or v == "":
            return default
        s = str(v).strip().replace("+", "").replace("%", "")
        if s.upper() in ("EVEN", "EV"):
            return 100.0
        fv = float(s)
        return fv if math.isfinite(fv) else default
    except Exception:
        return default


def _am_to_prob(odds: Any) -> Optional[float]:
    fv = _safe_float(odds)
    if fv is None or fv == 0:
        return None
    if fv > 0:
        return 100.0 / (fv + 100.0)
    return abs(fv) / (abs(fv) + 100.0)


def _prob_to_am(p: float) -> str:
    p = _clip(p, 0.005, 0.995)
    if p >= 0.5:
        v = int(round(-100.0 * p / (1.0 - p)))
        return "+100" if v == -100 else str(v)
    return f"+{int(round(100.0 * (1.0 - p) / p))}"


def _prob_to_am_int(p: float) -> int:
    s = _prob_to_am(p)
    return int(s.replace("+", ""))


def _devig_pair(odds_a: Any, odds_b: Any) -> Tuple[Optional[float], Optional[float]]:
    pa, pb = _am_to_prob(odds_a), _am_to_prob(odds_b)
    if pa is None and pb is None:
        return None, None
    if pa is not None and pb is None:
        return pa, 1.0 - pa
    if pb is not None and pa is None:
        return 1.0 - pb, pb
    tot = pa + pb
    if tot <= 0:
        return 0.5, 0.5
    return pa / tot, pb / tot


def _ev_pct(win_prob: float, am_odds: Any) -> float:
    fv = _safe_float(am_odds)
    if fv is None or fv == 0:
        return 0.0
    dec = (1.0 + fv / 100.0) if fv > 0 else (1.0 + 100.0 / abs(fv))
    return (win_prob * (dec - 1.0) - (1.0 - win_prob)) * 100.0


def _norm_team(name: Any) -> str:
    s = unicodedata.normalize("NFKD", str(name or "")).encode("ascii", "ignore").decode("ascii").lower()
    s = s.replace("&", " ").replace("'", "").replace("’", "").replace(".", " ").replace("-", " ")
    s = re.sub(r"\([^)]*\)", lambda m: " " + m.group(0)[1:-1] + " ", s)
    s = re.sub(r"[^a-z0-9 ]+", " ", s)
    s = re.sub(r"\s+", " ", s).strip()
    return s


def _norm_team_core(name: Any) -> str:
    s = _norm_team(name)
    s = re.sub(r"\bstate\b", "st", s)
    s = re.sub(r"\bsaint\b", "st", s)
    s = re.sub(r"\s+", " ", s).strip()
    return s


def _norm_player(name: Any) -> str:
    s = unicodedata.normalize("NFKD", str(name or "")).encode("ascii", "ignore").decode("ascii").lower()
    s = re.sub(r"\b(jr|sr|ii|iii|iv|v)\b\.?", "", s)
    return re.sub(r"[^a-z0-9]", "", s)


def _cached_fetch_text(url: str, cache_file: Path, ttl_sec: int = 3600, timeout: int = 18) -> Optional[str]:
    CACHE_DIR.mkdir(parents=True, exist_ok=True)
    if cache_file.exists() and (time.time() - cache_file.stat().st_mtime) < ttl_sec:
        try:
            return cache_file.read_text(encoding="utf-8", errors="ignore")
        except Exception:
            pass
    try:
        r = requests.get(url, headers=HTTP_HEADERS, timeout=timeout)
        if r.status_code == 200 and r.text:
            cache_file.write_text(r.text, encoding="utf-8")
            return r.text
    except Exception:
        pass
    if cache_file.exists():
        try:
            return cache_file.read_text(encoding="utf-8", errors="ignore")
        except Exception:
            return None
    return None


def _cached_fetch_json(url: str, cache_file: Path, ttl_sec: int = 3600, timeout: int = 18) -> Optional[Any]:
    txt = _cached_fetch_text(url, cache_file, ttl_sec=ttl_sec, timeout=timeout)
    if not txt:
        return None
    try:
        return json.loads(txt)
    except Exception:
        return None


def _load_tune() -> Dict[str, Any]:
    defaults = {
        "hca": 3.5,
        "altitude_bonus": 0.9,
        "road_youth_mult": 0.22,
        "w_height": 0.0,
        "w_exp": 0.26,
        "mismatch_bonus": 0.0,
        "slow_tempo_pull": 0.0,
        "ff_weight": 0.22,
        "half1_share_close": 0.473,
        "half1_share_blowout": 0.477,
        "h1_margin_scale": 0.505,
        "h1_hca": 1.85,
        "h1_mismatch_bonus": 0.0,
        "total_scale": 1.0,
        "b2b_penalty": 1.8,
        "margin_sd": 10.6,
        "total_sd": 14.0,
        "half1_margin_sd": 7.5,
        "half1_total_sd": 9.6,
        "n_eval": 0,
        "n_1h_eval": 0,
        "margin_mae": None,
        "total_mae": None,
        "ml_brier": None,
        "tuned_et": None,
    }
    if TUNE_PATH.exists():
        try:
            saved = json.loads(TUNE_PATH.read_text(encoding="utf-8"))
            if isinstance(saved, dict):
                defaults.update(saved)
        except Exception:
            pass
    return defaults


def _load_torvik_teams(year: int) -> Tuple[Dict[str, Dict[str, Any]], Dict[str, float]]:
    """Load 365 D1 teams from BartTorvik team_results.json + fffinal.csv."""
    raw = _cached_fetch_json(
        TORVIK_TEAMS_URL.format(year=year),
        CACHE_DIR / f"torvik_teams_{year}.json",
        ttl_sec=4 * 3600,
    )
    ff_txt = _cached_fetch_text(
        TORVIK_FF_URL.format(year=year),
        CACHE_DIR / f"torvik_ff_{year}.csv",
        ttl_sec=4 * 3600,
    )
    # Archive point-in-time daily BartTorvik snapshot so future tune_cbb() runs have ZERO leakage!
    try:
        snap_dir = CACHE_DIR / "snapshots"
        snap_dir.mkdir(parents=True, exist_ok=True)
        today_tag = datetime.now(ET_TZ).strftime("%Y%m%d")
        t_snap = snap_dir / f"torvik_teams_{today_tag}.json"
        if isinstance(raw, list) and raw and not t_snap.exists():
            t_snap.write_text(json.dumps(raw), encoding="utf-8")
        f_snap = snap_dir / f"torvik_ff_{today_tag}.csv"
        if ff_txt and not f_snap.exists():
            f_snap.write_text(ff_txt, encoding="utf-8")
    except Exception:
        pass
    ff_map: Dict[str, Dict[str, float]] = {}
    if ff_txt:
        rows = list(csv.reader(io.StringIO(ff_txt)))
        for r in rows[1:]:
            if len(r) < 35:
                continue
            name = r[0].strip()
            k = _norm_team_core(name)
            ff_map[k] = {
                "efg_o": _safe_float(r[1], 50.5) or 50.5,
                "efg_d": _safe_float(r[3], 50.5) or 50.5,
                "ftr_o": _safe_float(r[5], 32.0) or 32.0,
                "ftr_d": _safe_float(r[7], 32.0) or 32.0,
                "orb_o": _safe_float(r[9], 29.0) or 29.0,
                "orb_d": _safe_float(r[11], 29.0) or 29.0,
                "to_o": _safe_float(r[13], 17.5) or 17.5,
                "to_d": _safe_float(r[15], 17.5) or 17.5,
                "tp_o": _safe_float(r[17], 33.8) or 33.8,
                "tp_d": _safe_float(r[19], 33.8) or 33.8,
                "twp_o": _safe_float(r[21], 50.5) or 50.5,
                "twp_d": _safe_float(r[23], 50.5) or 50.5,
                "ft_o": _safe_float(r[25], 71.5) or 71.5,
                "tp_rate_o": _safe_float(r[29], 38.0) or 38.0,
                "tp_rate_d": _safe_float(r[31], 38.0) or 38.0,
                "ast_rate_o": _safe_float(r[33], 51.0) or 51.0,
                "ast_rate_d": _safe_float(r[35], 51.0) or 51.0,
            }

    teams: Dict[str, Dict[str, Any]] = {}
    if isinstance(raw, list):
        for r in raw:
            if not isinstance(r, list) or len(r) < 45:
                continue
            name = str(r[1]).strip()
            k = _norm_team_core(name)
            adj_oe = _safe_float(r[4], 105.0) or 105.0
            adj_de = _safe_float(r[6], 105.0) or 105.0
            adj_t = _safe_float(r[44], 68.0) or 68.0
            rec_s = str(r[3] or "0-0")
            gp = 0
            try:
                parts = rec_s.split("-")
                gp = int(parts[0]) + int(parts[1])
            except Exception:
                gp = 10
            ent = {
                "rank": int(r[0]) if str(r[0]).isdigit() else 999,
                "name": name,
                "conf": str(r[2] or "").strip(),
                "record": rec_s,
                "gp": max(gp, 1),
                "adj_oe": adj_oe,
                "adj_oe_rk": int(r[5]) if str(r[5]).isdigit() else 999,
                "adj_de": adj_de,
                "adj_de_rk": int(r[7]) if str(r[7]).isdigit() else 999,
                "barthag": _safe_float(r[8], 0.5) or 0.5,
                "conf_rec": str(r[14] or ""),
                "sos": _safe_float(r[15], 0.5) or 0.5,
                "adj_t": _clip(adj_t, 57.0, 80.0),
                "norm_key": k,
            }
            ff = ff_map.get(k) or {}
            ent.update(ff)
            teams[k] = ent

    if teams:
        vals = list(teams.values())
        lg = {
            "oe": float(np.mean([t["adj_oe"] for t in vals])),
            "de": float(np.mean([t["adj_de"] for t in vals])),
            "tempo": float(np.mean([t["adj_t"] for t in vals])),
            "efg": float(np.mean([t.get("efg_o", 50.5) for t in vals])),
            "to": float(np.mean([t.get("to_o", 17.5) for t in vals])),
            "orb": float(np.mean([t.get("orb_o", 29.0) for t in vals])),
            "ftr": float(np.mean([t.get("ftr_o", 32.0) for t in vals])),
            "tp_pct": float(np.mean([t.get("tp_o", 33.8) for t in vals])),
            "tp_rate": float(np.mean([t.get("tp_rate_o", 38.0) for t in vals])),
            "ast_rate": float(np.mean([t.get("ast_rate_o", 51.0) for t in vals])),
        }
    else:
        lg = {"oe": 106.0, "de": 106.0, "tempo": 68.5, "efg": 50.5, "to": 17.5, "orb": 29.0, "ftr": 32.0, "tp_pct": 33.8, "tp_rate": 38.0, "ast_rate": 51.0}
    return teams, lg


def _load_torvik_players(year: int) -> Dict[str, List[Dict[str, Any]]]:
    """Load 5,200+ D1 players grouped by normalized BartTorvik team key."""
    txt = _cached_fetch_text(
        TORVIK_PLAYERS_URL.format(year=year),
        CACHE_DIR / f"torvik_players_{year}.csv",
        ttl_sec=6 * 3600,
    )
    by_team: Dict[str, List[Dict[str, Any]]] = {}
    if not txt:
        return by_team
    for r in csv.reader(io.StringIO(txt)):
        if len(r) < 66:
            continue
        name = r[0].strip()
        team_raw = r[1].strip()
        gp = int(_safe_float(r[3], 0) or 0)
        if not name or gp < 2:
            continue
        min_pct = _safe_float(r[4], 0.0) or 0.0
        mpg = _safe_float(r[54], 0.0) or 0.0
        if mpg < 10.0:
            continue
        tpm = _safe_float(r[19], 0.0) or 0.0
        tpa = _safe_float(r[20], 0.0) or 0.0
        p = {
            "player": name,
            "norm_name": _norm_player(name),
            "team_name": team_raw,
            "conf": r[2].strip(),
            "gp": gp,
            "min_pct": min_pct,
            "ortg": _safe_float(r[5], 100.0) or 100.0,
            "usg": _safe_float(r[6], 18.0) or 18.0,
            "efg": _safe_float(r[7], 50.0) or 50.0,
            "ts": _safe_float(r[8], 54.0) or 54.0,
            "orb_pct": _safe_float(r[9], 5.0) or 5.0,
            "drb_pct": _safe_float(r[10], 12.0) or 12.0,
            "ast_pct": _safe_float(r[11], 12.0) or 12.0,
            "to_pct": _safe_float(r[12], 16.0) or 16.0,
            "ftm_pg": (_safe_float(r[13], 0.0) or 0.0) / gp,
            "fta_pg": (_safe_float(r[14], 0.0) or 0.0) / gp,
            "ft_pct": _safe_float(r[15], 0.72) or 0.72,
            "tpm_pg": tpm / gp,
            "tpa_pg": tpa / gp,
            "tp_pct": _safe_float(r[21], 0.34) or 0.34,
            "blk_pct": _safe_float(r[22], 1.5) or 1.5,
            "stl_pct": _safe_float(r[23], 1.5) or 1.5,
            "ftr": _safe_float(r[24], 30.0) or 30.0,
            "cls": r[25].strip(),
            "height": r[26].strip(),
            "mpg": mpg,
            "rpg": _safe_float(r[59], 0.0) or 0.0,
            "apg": _safe_float(r[60], 0.0) or 0.0,
            "spg": _safe_float(r[61], 0.0) or 0.0,
            "bpg": _safe_float(r[62], 0.0) or 0.0,
            "ppg": _safe_float(r[63], 0.0) or 0.0,
            "role": r[64].strip() if len(r) > 64 else "",
            "bpm": _safe_float(r[50], 0.0) or 0.0,
            "pid": r[32].strip() if len(r) > 32 else "",
        }
        k = _norm_team_core(team_raw)
        by_team.setdefault(k, []).append(p)
    for k in by_team:
        by_team[k].sort(key=lambda x: (x["mpg"], x["usg"]), reverse=True)
    return by_team


_CLS_VAL = {"Fr": 1.0, "So": 2.0, "Jr": 3.0, "Sr": 4.0, "R-Fr": 1.3, "R-So": 2.3, "R-Jr": 3.3, "R-Sr": 4.2, "Grad": 4.4}


def _parse_height_in(ht_str: Any) -> Optional[float]:
    m = re.match(r"(\d+)\s*-\s*(\d+)", str(ht_str or "").strip())
    if not m:
        return None
    ft, inch = int(m.group(1)), int(m.group(2))
    val = ft * 12 + inch
    return float(val) if 64 <= val <= 92 else None


def _attach_team_dna(
    torvik_teams: Dict[str, Dict[str, Any]],
    players_by_team: Dict[str, List[Dict[str, Any]]],
) -> Dict[str, float]:
    """Compute CBB roster DNA (size, experience, freshman share, bench depth, star concentration)."""
    all_ht: List[float] = []
    all_exp: List[float] = []
    for k, t in torvik_teams.items():
        ps = players_by_team.get(k) or []
        wt_h = sum(p["min_pct"] for p in ps if _parse_height_in(p.get("height")) is not None)
        avg_ht = (
            sum(p["min_pct"] * (_parse_height_in(p.get("height")) or 77.5) for p in ps if _parse_height_in(p.get("height")) is not None) / wt_h
            if wt_h > 0 else 77.8
        )
        wt_e = sum(p["min_pct"] for p in ps if p.get("cls") in _CLS_VAL)
        avg_exp = (
            sum(p["min_pct"] * _CLS_VAL[p["cls"]] for p in ps if p.get("cls") in _CLS_VAL) / wt_e
            if wt_e > 0 else 2.6
        )
        fr_wt = sum(p["min_pct"] for p in ps if str(p.get("cls") or "").startswith("Fr"))
        fr_share = (fr_wt / wt_e) if wt_e > 0 else 0.20
        tot_mp = sum(p["min_pct"] for p in ps) or 1.0
        top5_mp = sum(p["min_pct"] for p in ps[:5])
        bench_depth = _clip(1.0 - (top5_mp / tot_mp), 0.15, 0.55)
        usg_sorted = sorted((p["usg"] for p in ps[:7]), reverse=True)
        top2_usg = sum(usg_sorted[:2]) / 2.0 if usg_sorted else 22.0
        t["avg_height_in"] = round(avg_ht, 2)
        t["avg_exp"] = round(avg_exp, 2)
        t["fr_min_share"] = round(fr_share, 3)
        t["bench_depth"] = round(bench_depth, 3)
        t["top2_usg"] = round(top2_usg, 1)
        all_ht.append(avg_ht)
        all_exp.append(avg_exp)

    # Ranks (1 = tallest / oldest)
    for rk, (k, _) in enumerate(sorted(torvik_teams.items(), key=lambda kv: -kv[1]["avg_height_in"]), start=1):
        torvik_teams[k]["size_rk"] = rk
    for rk, (k, _) in enumerate(sorted(torvik_teams.items(), key=lambda kv: -kv[1]["avg_exp"]), start=1):
        torvik_teams[k]["exp_rk"] = rk
    return {
        "avg_height_in": round(float(np.mean(all_ht)) if all_ht else 77.8, 2),
        "avg_exp": round(float(np.mean(all_exp)) if all_exp else 2.6, 2),
    }


def _build_rest_days_map(date_str: str) -> Dict[str, int]:
    """Check prior 3 days of ESPN scoreboards to detect student-athlete B2B / 1d turnarounds."""
    dt = datetime.strptime(date_str, "%Y%m%d").date()
    last_played: Dict[str, int] = {}
    for d_off in (1, 2, 3):
        ds = (dt - timedelta(days=d_off)).strftime("%Y%m%d")
        for ev in _fetch_espn_scoreboard(ds, ttl_sec=86400):
            comp = (ev.get("competitions") or [{}])[0]
            for c in comp.get("competitors") or []:
                tid = str((c.get("team") or {}).get("id") or "")
                if tid and tid not in last_played:
                    last_played[tid] = d_off
    return last_played


def _load_team_map() -> Dict[str, str]:
    if TEAM_MAP_PATH.exists():
        try:
            d = json.loads(TEAM_MAP_PATH.read_text(encoding="utf-8"))
            if isinstance(d, dict):
                return d
        except Exception:
            pass
    return {}


def _save_team_map(tm: Dict[str, str]) -> None:
    CACHE_DIR.mkdir(parents=True, exist_ok=True)
    TEAM_MAP_PATH.write_text(json.dumps(tm, indent=2, sort_keys=True), encoding="utf-8")


def _match_torvik_team(
    espn_team: Dict[str, Any],
    torvik_teams: Dict[str, Dict[str, Any]],
    team_map: Dict[str, str],
) -> Optional[Dict[str, Any]]:
    tid = str(espn_team.get("id") or "")
    if tid and tid in team_map and team_map[tid] in torvik_teams:
        return torvik_teams[team_map[tid]]

    mascot = _norm_team(espn_team.get("name") or "")
    disp = _norm_team(espn_team.get("displayName") or "")
    disp_no_mascot = disp[: -len(mascot)].strip() if (mascot and disp.endswith(mascot)) else ""
    cands = [
        espn_team.get("location"),
        espn_team.get("shortDisplayName"),
        disp_no_mascot,
        espn_team.get("displayName"),
    ]
    for raw in cands:
        if not raw:
            continue
        n1 = _norm_team(raw)
        n2 = _norm_team_core(raw)
        for key in (EXPLICIT_ALIASES.get(n1), EXPLICIT_ALIASES.get(n2), n2, n1):
            if key and key in torvik_teams:
                if tid:
                    team_map[tid] = key
                return torvik_teams[key]
        # Handle BartTorvik 22-char truncation safely (only exact prefix of >=16 chars)
        if len(n2) >= 16:
            hits = [k for k in torvik_teams if len(k) >= 16 and (n2.startswith(k) or k.startswith(n2))]
            if len(hits) == 1:
                if tid:
                    team_map[tid] = hits[0]
                return torvik_teams[hits[0]]

    # Exact-location fallback only if unambiguous and never strips hyphenated campus names
    loc_core = _norm_team_core(espn_team.get("location") or "")
    if len(loc_core) >= 6:
        hits = [k for k in torvik_teams if k == loc_core]
        if len(hits) == 1:
            if tid:
                team_map[tid] = hits[0]
            return torvik_teams[hits[0]]
    return None


def _fetch_espn_scoreboard(date_str: str, ttl_sec: int = 180) -> List[Dict[str, Any]]:
    url = f"{ESPN_CBB}/scoreboard?dates={date_str}&groups=50&limit=300"
    data = _cached_fetch_json(url, CACHE_DIR / f"espn_sb_{date_str}.json", ttl_sec=ttl_sec)
    if isinstance(data, dict):
        return data.get("events") or []
    return []


def _fetch_kalshi_series(series_ticker: str) -> List[Dict[str, Any]]:
    """Fetch open Kalshi markets for a CBB series ticker."""
    cp = CACHE_DIR / f"kalshi_{series_ticker}.json"
    if cp.exists() and (time.time() - cp.stat().st_mtime) < 180:
        try:
            return json.loads(cp.read_text(encoding="utf-8"))
        except Exception:
            pass
    out: List[Dict[str, Any]] = []
    cursor = ""
    for _ in range(4):
        url = f"{KALSHI_API}?series_ticker={series_ticker}&status=open&limit=200"
        if cursor:
            url += f"&cursor={cursor}"
        try:
            r = requests.get(url, headers=HTTP_HEADERS, timeout=10)
            if r.status_code != 200:
                break
            j = r.json()
            mkts = j.get("markets") or []
            out.extend(mkts)
            cursor = j.get("cursor") or ""
            if not cursor or len(mkts) < 200:
                break
        except Exception:
            break
    try:
        CACHE_DIR.mkdir(parents=True, exist_ok=True)
        cp.write_text(json.dumps(out), encoding="utf-8")
    except Exception:
        pass
    return out


def _kalshi_price_to_am(yes_dollars: Any) -> Optional[int]:
    """Exact Kalshi taker-fee adjusted American odds: p_eff = p + 0.07 * p * (1 - p)."""
    p = _safe_float(yes_dollars)
    if p is None or p <= 0.01 or p >= 0.99:
        return None
    eff_p = _clip(p + 0.07 * p * (1.0 - p), 0.01, 0.99)
    return _prob_to_am_int(eff_p)


def _load_all_kalshi_cbb(date_str: str) -> Dict[str, List[Dict[str, Any]]]:
    """Index Kalshi CBB markets by date tag (e.g. '26DEC29')."""
    tag = f"{date_str[2:4]}{MONTH_ABBR.get(date_str[4:6], 'JAN')}{date_str[6:8]}"
    series = {
        "ML": "KXNCAAMBGAME",
        "SPREAD": "KXNCAAMBSPREAD",
        "TOTAL": "KXNCAAMBTOTAL",
        "1H_SPREAD": "KXNCAAMB1HSPREAD",
        "1H_TOTAL": "KXNCAAMB1HTOTAL",
    }
    res: Dict[str, List[Dict[str, Any]]] = {k: [] for k in series}
    for mkt_k, ticker in series.items():
        for m in _fetch_kalshi_series(ticker):
            tk = str(m.get("ticker") or "")
            if tag in tk:
                res[mkt_k].append(m)
    return res


def _match_kalshi_for_game(
    away_abbr: str,
    home_abbr: str,
    away_name: str,
    home_name: str,
    kalshi_idx: Dict[str, List[Dict[str, Any]]],
) -> Dict[str, Any]:
    """Match Kalshi ML / Spread / Total / 1H markets to an ESPN game."""
    a_tok = re.sub(r"[^A-Z]", "", away_abbr.upper())
    h_tok = re.sub(r"[^A-Z]", "", home_abbr.upper())
    a_words = {w for w in _norm_team(away_name).split() if len(w) >= 4}
    h_words = {w for w in _norm_team(home_name).split() if len(w) >= 4}

    def _game_matches(m: Dict[str, Any]) -> bool:
        ev = str(m.get("event_ticker") or m.get("ticker") or "").upper()
        parts = ev.split("-")
        pair = parts[1][7:] if len(parts) >= 2 and len(parts[1]) > 7 else ev
        if a_tok and h_tok and len(a_tok) >= 2 and len(h_tok) >= 2:
            if a_tok in pair and h_tok in pair:
                return True
        sub = _norm_team(m.get("title") or "")
        if a_words and h_words:
            if any(w in sub for w in a_words) and any(w in sub for w in h_words):
                return True
        return False

    out: Dict[str, Any] = {"ML": {}, "SPREAD": [], "TOTAL": [], "1H_SPREAD": [], "1H_TOTAL": []}
    for m in kalshi_idx.get("ML") or []:
        if not _game_matches(m):
            continue
        tk = str(m.get("ticker") or "").upper()
        side_code = tk.split("-")[-1]
        ask_p = _safe_float(m.get("yes_ask_dollars"))
        bid_p = _safe_float(m.get("yes_bid_dollars"))
        if ask_p is None or ask_p <= 0.01 or ask_p >= 0.99:
            continue
        if side_code == h_tok or (side_code in h_tok and side_code != a_tok):
            out["ML"]["home_ask"] = ask_p
            out["ML"]["home_bid"] = bid_p
        elif side_code == a_tok or (side_code in a_tok and side_code != h_tok):
            out["ML"]["away_ask"] = ask_p
            out["ML"]["away_bid"] = bid_p

    for mk in ("SPREAD", "TOTAL", "1H_SPREAD", "1H_TOTAL"):
        for m in kalshi_idx.get(mk) or []:
            if _game_matches(m):
                out[mk].append(m)
    return out


def _project_game(
    away_t: Dict[str, Any],
    home_t: Dict[str, Any],
    neutral: bool,
    tune: Dict[str, Any],
    lg: Dict[str, float],
    rng: np.random.Generator,
    n_sims: int = 10000,
    away_rest_d: int = 4,
    home_rest_d: int = 4,
    intel_ctx: Optional[Dict[str, Any]] = None,
) -> Dict[str, Any]:
    """CBB-native engine: possession, size, exp, 30s-clock, 1H Ridge, injuries, form, 3P luck, arena HCA, conf/rematch, refs."""
    ic = intel_ctx or {}
    lg_oe = max(lg["oe"], 95.0)
    lg_de = max(lg["de"], 95.0)
    lg_t = max(lg["tempo"], 62.0)

    # 1) KenPom/BartTorvik multiplicative pace interaction: (away_t * home_t) / lg_t
    # Verified across n=2,300 2026-27 games (and n=997 Dec games): cuts Pace MAE 2.956->2.792,
    # Pace RMSE 3.752->3.530, Total MAE 11.95->11.70, and removes -2.1 poss fast-game bias!
    # Plus small opponent-adjusted L5 pace residual (in possessions, not points).
    pace_l5_adj = _clip(float(ic.get("pace_l5_adj", 0.0)), -2.0, 2.0)
    exp_pace = _clip((away_t["adj_t"] * home_t["adj_t"]) / lg_t + pace_l5_adj, 56.0, 82.0)

    # 2) Baseline efficiency interaction (smoothly blends conference-only form once both teams hit >=6 conf games!)
    a_oe, a_de = float(away_t["adj_oe"]), float(away_t["adj_de"])
    h_oe, h_de = float(home_t["adj_oe"]), float(home_t["adj_de"])
    a_cgp, h_cgp = int(away_t.get("conf_gp", 0)), int(home_t.get("conf_gp", 0))
    if ic.get("is_conf") and a_cgp >= 6 and h_cgp >= 6:
        w_conf = _clip((min(a_cgp, h_cgp) - 5.0) / 36.0, 0.0, 0.25)
        a_oe = (1.0 - w_conf) * a_oe + w_conf * float(away_t.get("conf_oe", a_oe))
        a_de = (1.0 - w_conf) * a_de + w_conf * float(away_t.get("conf_de", a_de))
        h_oe = (1.0 - w_conf) * h_oe + w_conf * float(home_t.get("conf_oe", h_oe))
        h_de = (1.0 - w_conf) * h_de + w_conf * float(home_t.get("conf_de", h_de))
    away_eff = (a_oe * h_de) / lg_de
    home_eff = (h_oe * a_de) / lg_oe

    # 3) Four Factors matchup adjustments
    def _ff_delta(off: Dict[str, Any], dfn: Dict[str, Any]) -> float:
        d_efg = ((off.get("efg_o", lg["efg"]) - lg["efg"]) + (dfn.get("efg_d", lg["efg"]) - lg["efg"])) * 0.16
        d_to = -((off.get("to_o", lg["to"]) - lg["to"]) + (dfn.get("to_d", lg["to"]) - lg["to"])) * 0.12
        d_orb = ((off.get("orb_o", lg["orb"]) - lg["orb"]) + (dfn.get("orb_d", lg["orb"]) - lg["orb"])) * 0.10
        d_ftr = ((off.get("ftr_o", lg["ftr"]) - lg["ftr"]) + (dfn.get("ftr_d", lg["ftr"]) - lg["ftr"])) * 0.04
        return _clip(d_efg + d_to + d_orb + d_ftr, -5.5, 5.5)

    ff_w = float(tune.get("ff_weight", 0.22))
    away_eff += ff_w * _ff_delta(away_t, home_t)
    home_eff += ff_w * _ff_delta(home_t, away_t)

    # 4) CBB Skill / Size / Experience (Student-Athlete) matchup adjustments
    ht_diff = float(home_t.get("avg_height_in", 77.8)) - float(away_t.get("avg_height_in", 77.8))
    exp_diff = float(home_t.get("avg_exp", 2.6)) - float(away_t.get("avg_exp", 2.6))
    size_adj = _clip(ht_diff * float(tune.get("w_height", 0.0)), -3.5, 3.5)
    exp_adj = _clip(exp_diff * float(tune.get("w_exp", 0.26)), -3.5, 3.5)

    # 5) Student-Athlete Home Court Advantage + #6 Team-Specific Shrunk Arena HCA + Youth penalty
    hca = 0.0
    youth_mult = 1.0
    arena_hca_adj = 0.0
    if not neutral:
        hca_base = float(tune.get("hca", 3.07))
        arena_hca_adj = float(ic.get("arena_hca_adj", 0.0))
        away_exp = float(away_t.get("avg_exp", 2.88))
        away_fr = float(away_t.get("fr_min_share", 0.128))
        ry_w = float(tune.get("road_youth_mult", 0.204))
        # Rebased to 2026-27 D1 avg_exp=2.88; fr_mult zeroed (r=-0.18, hurt MAE in audit)
        youth_mult = _clip(1.0 + ry_w * max(0.0, 2.88 - away_exp), 0.90, 1.45)
        hca = (hca_base + arena_hca_adj) * youth_mult
        if home_t["norm_key"] in HIGH_ALTITUDE_TEAMS and away_t["norm_key"] not in HIGH_ALTITUDE_TEAMS:
            hca += float(tune.get("altitude_bonus", 0.9))

    # 6) Rest / Turnaround fatigue + #6 Travel/Body-Clock TZ shift
    b2b_pen = float(tune.get("b2b_penalty", 1.8))
    away_fat = b2b_pen if away_rest_d <= 1 else (0.5 * b2b_pen if away_rest_d == 2 else 0.0)
    home_fat = b2b_pen if home_rest_d <= 1 else (0.5 * b2b_pen if home_rest_d == 2 else 0.0)
    travel_adj = float(ic.get("travel_adj", 0.0))
    rest_adj = (away_fat - home_fat) + travel_adj

    # #2 Injury / BPM-weighted rotation impact
    inj_adj = float(ic.get("home_inj_drop", 0.0)) * -1.0 + float(ic.get("away_inj_drop", 0.0))
    # #3 Recency-weighted L5/L10 form delta
    form_m_adj = float(ic.get("home_form_m", 0.0)) - float(ic.get("away_form_m", 0.0))
    form_t_adj = 0.5 * (float(ic.get("home_form_t", 0.0)) + float(ic.get("away_form_t", 0.0)))
    # #5 3P% mean-reversion luck delta
    luck_m_adj = float(ic.get("home_3p_luck", 0.0)) - float(ic.get("away_3p_luck", 0.0))
    # #8 Ref crew foul/total delta
    ref_t_adj = float(ic.get("ref_t_adj", 0.0))
    # Prev #4 Press havoc, #5 Late-FT closer, #7 Look-Ahead/Let-Down, New #5 FTR/Foul risk, New #10 Neutral crowd
    press_adj = float(ic.get("press_adj", 0.0))
    ft_adj = float(ic.get("ft_adj", 0.0))
    spot_adj = float(ic.get("spot_adj", 0.0))
    neut_crowd_adj = float(ic.get("neut_crowd_adj", 0.0))
    split_adj = float(ic.get("split_adj", 0.0))
    foul_tot_adj = float(ic.get("foul_tot_adj", 0.0))
    foul_sd_mult = float(ic.get("foul_sd_mult", 1.0))

    # #7 Conference & Rematch regime switch (tighter scouting, lower blowout expansion)
    is_conf = bool(ic.get("is_conf", away_t.get("conf") and away_t.get("conf") == home_t.get("conf")))
    is_rematch = bool(ic.get("is_rematch", False))
    conf_mm_mult = 0.78 if is_rematch else (0.88 if is_conf else 1.0)
    conf_sd_mult = 0.94 if is_rematch else (0.97 if is_conf else 1.0)

    # Convert efficiency per 100 poss -> base points
    t_scale = float(tune.get("total_scale", 1.0))
    base_away = (away_eff * exp_pace / 100.0) * t_scale
    base_home = (home_eff * exp_pace / 100.0) * t_scale
    raw_margin = base_home - base_away

    # Non-linear skill-gap blowout expansion disabled/heavily capped (0.0 default)
    # until validated on strict point-in-time Torvik snapshots; prior 0.20–0.32 was leaked in-sample.
    mm_w = _clip(float(tune.get("mismatch_bonus", 0.0)), 0.0, 0.08) * conf_mm_mult
    excess = max(0.0, abs(raw_margin) - 10.0)
    mismatch_adj = math.copysign(excess * mm_w, raw_margin)

    exp_margin_home = raw_margin + hca + size_adj + exp_adj + rest_adj + mismatch_adj + inj_adj + form_m_adj + luck_m_adj + press_adj + ft_adj + spot_adj + neut_crowd_adj + split_adj
    # rest_tot_adj zeroed (+0.029 Total MAE drag in 2026-27 D1vD1 audit)
    exp_total = max(92.0, (base_away + base_home) + form_t_adj + ref_t_adj + foul_tot_adj - 0.5 * (float(ic.get("home_inj_drop", 0.0)) + float(ic.get("away_inj_drop", 0.0))))
    exp_away = max(36.0, 0.5 * (exp_total - exp_margin_home))
    exp_home = max(36.0, 0.5 * (exp_total + exp_margin_home))
    exp_total = exp_away + exp_home
    exp_margin_home = exp_home - exp_away

    # #1 Dedicated 1H Ridge Model (calibrated to Dec 2026 non-OT ESPN games: n=827, OLS slope=0.508)
    h1_close = float(tune.get("half1_share_close", 0.473))
    h1_blow = float(tune.get("half1_share_blowout", 0.477))
    blow_t = _clip((abs(exp_margin_home) - 5.0) / 22.0, 0.0, 1.0)
    h1_share = h1_close + blow_t * (h1_blow - h1_close)
    h1_m_scale = _clip(float(tune.get("h1_margin_scale", 0.505)), 0.46, 0.54)
    h1_hca = 0.0 if neutral else float(tune.get("h1_hca", 1.85)) * youth_mult
    h1_mm_w = _clip(float(tune.get("h1_mismatch_bonus", 0.0)), 0.0, 0.06) * conf_mm_mult
    h1_mm = math.copysign(max(0.0, abs(raw_margin) - 10.0) * h1_mm_w, raw_margin)
    h1_margin_mu = raw_margin * h1_m_scale + h1_hca + h1_mm + 0.50 * (inj_adj + form_m_adj + luck_m_adj + rest_adj + size_adj + exp_adj + press_adj + spot_adj + neut_crowd_adj + split_adj)
    h1_total_mu = exp_total * h1_share * float(tune.get("h1_total_scale", 1.0))

    # Heteroscedastic Variance (freshmen, 3PA rate, turnover chaos, pace, blowouts, conf/rematch)
    avg_fr = 0.5 * (float(away_t.get("fr_min_share", 0.128)) + float(home_t.get("fr_min_share", 0.128)))
    avg_3pr = 0.5 * (float(away_t.get("tp_rate_o", lg["tp_rate"])) + float(home_t.get("tp_rate_o", lg["tp_rate"])))
    avg_to = 0.5 * (float(away_t.get("to_o", lg["to"])) + float(home_t.get("to_o", lg["to"])))
    sd_mult = _clip(
        (exp_pace / lg_t) ** 0.45
        * (1.0 + 0.18 * (avg_fr - 0.128))
        * (1.0 + 0.006 * (avg_3pr - lg["tp_rate"]))
        * (1.0 + 0.008 * (avg_to - lg["to"]))
        * (1.0 + 0.004 * max(0.0, abs(exp_margin_home) - 12.0))
        * conf_sd_mult
        * foul_sd_mult,
        0.82,
        1.30,
    )
    m_sd = float(tune.get("margin_sd", 10.6)) * sd_mult
    t_sd = float(tune.get("total_sd", 14.0)) * sd_mult
    h1_m_sd = float(tune.get("half1_margin_sd", 7.8)) * sd_mult
    h1_t_sd = float(tune.get("half1_total_sd", 9.6)) * sd_mult

    h2_m_sd = math.sqrt(max(m_sd * m_sd - h1_m_sd * h1_m_sd, 4.0))
    h2_t_sd = math.sqrt(max(t_sd * t_sd - h1_t_sd * h1_t_sd, 6.0))

    # Calibrated Student-t draws (df=28 matches empirical CBB excess kurtosis +0.23 vs df=10's +1.00!)
    _df_t = 28.0
    _t_scale_unit = math.sqrt((_df_t - 2.0) / _df_t)
    h1_margin = h1_margin_mu + rng.standard_t(_df_t, size=n_sims) * _t_scale_unit * h1_m_sd
    h1_total = np.clip(h1_total_mu + rng.standard_t(_df_t, size=n_sims) * _t_scale_unit * h1_t_sd, 30.0, 130.0)
    h2_margin = (exp_margin_home - h1_margin_mu) + rng.standard_t(_df_t, size=n_sims) * _t_scale_unit * h2_m_sd
    h2_total = np.clip((exp_total - h1_total_mu) + rng.standard_t(_df_t, size=n_sims) * _t_scale_unit * h2_t_sd, 32.0, 145.0)

    fg_margin_raw = h1_margin + h2_margin
    fg_total_raw = h1_total + h2_total
    reg_margin = np.rint(fg_margin_raw)

    # OT resolution calibrated to 2026-27 D1vD1 (5.57% OT rate, 21.32 avg OT pts SD 8.05, ~12% 2OT)
    close_tie_p = np.clip(0.16 * (1.0 - np.abs(fg_margin_raw) / 4.5), 0.0, 0.16)
    tie_mask = (reg_margin == 0) | ((np.abs(reg_margin) <= 4.0) & (rng.random(size=n_sims) < close_tie_p))
    ot_pct = float(np.mean(tie_mask) * 100.0)
    ot_add = np.where(tie_mask, np.maximum(rng.normal(21.0, 7.5, size=n_sims), 8.0), 0.0)
    ot2_mask = tie_mask & (rng.random(size=n_sims) < 0.12)
    ot_add += np.where(ot2_mask, np.maximum(rng.normal(20.0, 7.0, size=n_sims), 8.0), 0.0)
    fg_total = fg_total_raw + ot_add
    ot_flip = np.where(rng.random(size=n_sims) < (0.5 + 0.012 * _clip(exp_margin_home, -10, 10)), 1.0, -1.0)
    ot_mag = np.maximum(np.rint(np.abs(rng.normal(3.8, 2.5, size=n_sims))), 1.0)
    fg_margin = np.where(tie_mask, ot_flip * ot_mag, reg_margin)

    p_home_win = float(np.mean(fg_margin > 0))
    p_away_win = 1.0 - p_home_win

    return {
        "exp_pace": round(exp_pace, 1),
        "exp_away": round(exp_away, 1),
        "exp_home": round(exp_home, 1),
        "exp_total": round(exp_total, 1),
        "exp_margin_home": round(exp_margin_home, 2),
        "proj_home_spread": round(-exp_margin_home, 2),
        "h1_share": round(h1_share, 3),
        "h1_margin_home": round(h1_margin_mu, 2),
        "h1_total": round(h1_total_mu, 1),
        "hca_applied": round(hca, 2),
        "arena_hca_adj": round(arena_hca_adj, 2),
        "youth_hca_mult": round(youth_mult, 2),
        "size_adj": round(size_adj, 2),
        "exp_adj": round(exp_adj, 2),
        "rest_adj": round(rest_adj, 2),
        "travel_adj": round(travel_adj, 2),
        "inj_adj": round(inj_adj, 2),
        "form_m_adj": round(form_m_adj, 2),
        "luck_m_adj": round(luck_m_adj, 2),
        "ref_t_adj": round(ref_t_adj, 2),
        "press_adj": round(press_adj, 2),
        "ft_adj": round(ft_adj, 2),
        "spot_adj": round(spot_adj, 2),
        "neut_crowd_adj": round(neut_crowd_adj, 2),
        "split_adj": round(split_adj, 2),
        "foul_tot_adj": round(foul_tot_adj, 2),
        "is_conf": is_conf,
        "is_rematch": is_rematch,
        "mismatch_adj": round(mismatch_adj, 2),
        "margin_sd_eff": round(m_sd, 2),
        "total_sd_eff": round(t_sd, 2),
        "ot_pct": round(ot_pct, 1),
        "p_home_win": round(p_home_win * 100.0, 1),
        "p_away_win": round(p_away_win * 100.0, 1),
        "fair_ml_home": _prob_to_am(p_home_win),
        "fair_ml_away": _prob_to_am(p_away_win),
        "_sim_fg_margin": fg_margin,
        "_sim_fg_total": fg_total,
        "_sim_h1_margin": h1_margin,
        "_sim_h1_total": h1_total,
    }


def _grade_edge(edge_pct: float, win_prob_pct: float, is_game: bool = True) -> str:
    if is_game:
        if edge_pct >= 4.2 and win_prob_pct >= 53.5:
            return "A"
        if edge_pct >= 2.6 and win_prob_pct >= 52.0:
            return "B"
        if edge_pct >= 1.4:
            return "C"
        return "PASS"
    if edge_pct >= 4.5 and win_prob_pct >= 56.0:
        return "A"
    if edge_pct >= 2.8 and win_prob_pct >= 53.5:
        return "B"
    if edge_pct >= 1.6:
        return "C"
    return "PASS"


def _pool_prob(p_raw: float, p_mkt_devig: float, w_model: float = 0.12) -> float:
    """Bayesian log-odds market pooling — heavily anchored to sharp de-vigged line until CLV proves positive."""
    pr = _clip(p_raw, 1e-4, 1.0 - 1e-4)
    pm = _clip(p_mkt_devig, 1e-4, 1.0 - 1e-4)
    wm = _clip(w_model, 0.0, 1.0)
    z = wm * math.log(pr / (1.0 - pr)) + (1.0 - wm) * math.log(pm / (1.0 - pm))
    return _clip(1.0 / (1.0 + math.exp(-_clip(z, -12.0, 12.0))), 0.01, 0.99)


def _build_game_lines(
    game_meta: Dict[str, Any],
    proj: Dict[str, Any],
    espn_odds: Dict[str, Any],
    kalshi_g: Dict[str, Any],
    ext_books: Optional[Dict[str, Any]] = None,
) -> List[Dict[str, Any]]:
    """Build full-game ML / Spread / Total + 1H Spread / Total rows across ALL books."""
    ext = ext_books or {}
    nv = ext.get("novig") or {}
    pm = ext.get("polymarket") or {}
    oa = ext.get("odds_api") or {}
    rows: List[Dict[str, Any]] = []
    fg_m = proj["_sim_fg_margin"]
    fg_t = proj["_sim_fg_total"]
    h1_m = proj["_sim_h1_margin"]
    h1_t = proj["_sim_h1_total"]
    away_ab = game_meta["away_abbr"]
    home_ab = game_meta["home_abbr"]
    matchup = f"{away_ab}@{home_ab}"
    gid = game_meta["event_id"]

    # #6 Sharp Benchmark Anchor: Pinnacle -> LowVig -> BetOnline -> Novig -> multi-book consensus
    def _pick_sharp_devig(q1: Dict[str, int], q2: Dict[str, int]) -> Tuple[Optional[float], str]:
        both = set(q1) & set(q2)
        for sharp_vn in ("Pinnacle", "LowVig", "BetOnline", "Novig"):
            if sharp_vn in both:
                mh, _ = _devig_pair(q1[sharp_vn], q2[sharp_vn])
                if mh is not None:
                    return mh, sharp_vn
        vals = []
        for vn in both:
            mh, _ = _devig_pair(q1[vn], q2[vn])
            if mh is not None:
                vals.append(mh)
        if vals:
            return float(np.mean(vals)), "Consensus"
        return None, ""

    # Helper: compute pre-grade friction, stale-quote & trap-line guards so fake edges never reach Grade A/B
    try:
        from cbb_advanced import VENUE_LIQ_PENALTY_PP as _VENUE_PEN_MAP
    except Exception:
        _VENUE_PEN_MAP = {"DraftKings": 0.0, "FanDuel": 0.0, "BetMGM": 0.0, "Caesars": 0.0, "BetRivers": 0.15, "LowVig": 0.15, "Novig": 0.5, "Kalshi": 0.75, "Polymarket": 1.5}

    def _quote_guards(
        market_tag: str,
        venue: str,
        best_odds: int,
        side_quotes: Dict[str, int],
        raw_wp: float,
        mkt_d: float,
        line_val: float,
        raw_edge: float,
        wp: float,
    ) -> Dict[str, Any]:
        pen = float(_VENUE_PEN_MAP.get(venue, 0.25))
        liq_edge = raw_edge - pen
        # Detect single-venue stale/outlier quote (>3.0pp cheaper than consensus of other quoting books)
        best_imp = _am_to_prob(best_odds) or 0.5
        other_imps = [_am_to_prob(v) for k, v in side_quotes.items() if k != venue]
        other_imps = [x for x in other_imps if x is not None]
        stale_quote = bool(other_imps and (float(np.mean(other_imps)) - best_imp) > 0.030)
        raw_gap_pp = abs(raw_wp - mkt_d) * 100.0
        trap_line = raw_gap_pp >= 18.0
        extreme_spread = ("SPREAD" in market_tag and abs(line_val) >= 25.0)
        grade = _grade_edge(liq_edge, wp * 100.0, is_game=True)
        # Never promote flagged lines to Grade A/B (keep visible as C/PASS with warning flags!)
        if grade in ("A", "B") and (trap_line or stale_quote or extreme_spread):
            grade = "C"
        return {
            "venue_pen_pp": round(pen, 2),
            "liq_adj_edge_pct": round(liq_edge, 1),
            "stale_quote": stale_quote,
            "trap_line": trap_line,
            "extreme_spread": extreme_spread,
            "grade": grade,
        }

    # Helper to append one picked market side with multi-book best-price routing
    def _emit_spread(
        market_tag: str,
        home_line: float,
        sim_margin: np.ndarray,
        h_quotes: Dict[str, int],
        a_quotes: Dict[str, int],
        books: Dict[str, Any],
        proj_str: str,
    ) -> None:
        if not h_quotes or not a_quotes:
            return
        p_h_cov = float(np.mean((sim_margin + home_line) > 0))
        p_h_push = float(np.mean((sim_margin + home_line) == 0))
        p_a_cov = 1.0 - p_h_cov - p_h_push
        eff_h = p_h_cov / max(1.0 - p_h_push, 1e-6)
        eff_a = p_a_cov / max(1.0 - p_h_push, 1e-6)

        best_h_venue, best_h_odds = max(h_quotes.items(), key=lambda kv: kv[1])
        best_a_venue, best_a_odds = max(a_quotes.items(), key=lambda kv: kv[1])

        mkt_h, sharp_anchor = _pick_sharp_devig(h_quotes, a_quotes)
        if mkt_h is not None:
            mkt_a = 1.0 - mkt_h
        else:
            mkt_h, mkt_a = _devig_pair(best_h_odds, best_a_odds)
            sharp_anchor = "BestQuote"
        if mkt_h is None:
            return

        imp_h = _am_to_prob(best_h_odds) or 0.5
        imp_a = _am_to_prob(best_a_odds) or 0.5
        _wm_sp = 0.10 if "1H" in market_tag else 0.12
        pool_h = _pool_prob(eff_h, mkt_h, w_model=_wm_sp)
        pool_a = _pool_prob(eff_a, mkt_a, w_model=_wm_sp)
        edge_h = (pool_h - imp_h) * 100.0
        edge_a = (pool_a - imp_a) * 100.0
        # Pick the side with higher liquidity-adjusted edge
        l_edge_h = edge_h - float(_VENUE_PEN_MAP.get(best_h_venue, 0.25))
        l_edge_a = edge_a - float(_VENUE_PEN_MAP.get(best_a_venue, 0.25))

        if l_edge_h >= l_edge_a:
            side_abbr, line_val, wp, raw_wp, imp, edge, odds, venue, mkt_d, side_q = home_ab, home_line, pool_h, eff_h, imp_h, edge_h, best_h_odds, best_h_venue, mkt_h, h_quotes
        else:
            side_abbr, line_val, wp, raw_wp, imp, edge, odds, venue, mkt_d, side_q = away_ab, -home_line, pool_a, eff_a, imp_a, edge_a, best_a_odds, best_a_venue, mkt_a, a_quotes

        ginfo = _quote_guards(market_tag, venue, int(odds), side_q, raw_wp, mkt_d, float(line_val), edge, wp)
        ev = _ev_pct(wp, odds)
        rows.append({
            "event_id": gid,
            "matchup": matchup,
            "away_abbr": away_ab,
            "home_abbr": home_ab,
            "market": market_tag,
            "pick": f"{side_abbr} {line_val:+g}",
            "line_num": round(float(line_val), 1),
            "home_line": round(float(home_line), 1),
            "odds": int(odds),
            "best_venue": venue,
            "sharp_anchor": sharp_anchor,
            "proj_disp": proj_str,
            "proj_home_spread": proj["proj_home_spread"],
            "proj_total": proj["exp_total"],
            "win_prob_pct": round(wp * 100.0, 1),
            "raw_win_prob_pct": round(raw_wp * 100.0, 1),
            "raw_vs_mkt_pp": round((raw_wp - mkt_d) * 100.0, 1),
            "imp_prob_pct": round(imp * 100.0, 1),
            "pooled_win_prob": round(wp, 4),
            "mkt_prob_devig": round(mkt_d, 4),
            "robust_ev_pct": round(ev, 2),
            "edge_pct": round(edge, 1),
            "venue_pen_pp": ginfo["venue_pen_pp"],
            "liq_adj_edge_pct": ginfo["liq_adj_edge_pct"],
            "stale_quote": ginfo["stale_quote"],
            "trap_line": ginfo["trap_line"],
            "extreme_spread": ginfo["extreme_spread"],
            "grade": ginfo["grade"],
            "ot_pct": proj["ot_pct"],
            "books": books,
            "neutral_site": bool(game_meta["neutral_site"]),
        })

    def _emit_total(
        market_tag: str,
        tot_line: float,
        sim_tot: np.ndarray,
        o_quotes: Dict[str, int],
        u_quotes: Dict[str, int],
        books: Dict[str, Any],
        proj_str: str,
    ) -> None:
        if not o_quotes or not u_quotes:
            return
        p_o = float(np.mean(sim_tot > tot_line))
        p_p = float(np.mean(sim_tot == tot_line))
        p_u = 1.0 - p_o - p_p
        eff_o = p_o / max(1.0 - p_p, 1e-6)
        eff_u = p_u / max(1.0 - p_p, 1e-6)

        best_ov, best_o = max(o_quotes.items(), key=lambda kv: kv[1])
        best_uv, best_u = max(u_quotes.items(), key=lambda kv: kv[1])

        mkt_o, sharp_anchor = _pick_sharp_devig(o_quotes, u_quotes)
        if mkt_o is not None:
            mkt_u = 1.0 - mkt_o
        else:
            mkt_o, mkt_u = _devig_pair(best_o, best_u)
            sharp_anchor = "BestQuote"
        if mkt_o is None:
            return

        imp_o = _am_to_prob(best_o) or 0.5
        imp_u = _am_to_prob(best_u) or 0.5
        _wm_tot = 0.10 if "1H" in market_tag else 0.12
        pool_o = _pool_prob(eff_o, mkt_o, w_model=_wm_tot)
        pool_u = _pool_prob(eff_u, mkt_u, w_model=_wm_tot)
        edge_o = (pool_o - imp_o) * 100.0
        edge_u = (pool_u - imp_u) * 100.0
        l_edge_o = edge_o - float(_VENUE_PEN_MAP.get(best_ov, 0.25))
        l_edge_u = edge_u - float(_VENUE_PEN_MAP.get(best_uv, 0.25))

        if l_edge_o >= l_edge_u:
            side, wp, raw_wp, imp, edge, odds, venue, mkt_d, side_q = "OVER", pool_o, eff_o, imp_o, edge_o, best_o, best_ov, mkt_o, o_quotes
        else:
            side, wp, raw_wp, imp, edge, odds, venue, mkt_d, side_q = "UNDER", pool_u, eff_u, imp_u, edge_u, best_u, best_uv, mkt_u, u_quotes

        ginfo = _quote_guards(market_tag, venue, int(odds), side_q, raw_wp, mkt_d, float(tot_line), edge, wp)
        ev = _ev_pct(wp, odds)
        rows.append({
            "event_id": gid,
            "matchup": matchup,
            "away_abbr": away_ab,
            "home_abbr": home_ab,
            "market": market_tag,
            "pick": f"{side} {tot_line:g}",
            "line_num": round(float(tot_line), 1),
            "odds": int(odds),
            "best_venue": venue,
            "sharp_anchor": sharp_anchor,
            "proj_disp": proj_str,
            "proj_home_spread": proj["proj_home_spread"],
            "proj_total": proj["exp_total"],
            "win_prob_pct": round(wp * 100.0, 1),
            "raw_win_prob_pct": round(raw_wp * 100.0, 1),
            "raw_vs_mkt_pp": round((raw_wp - mkt_d) * 100.0, 1),
            "imp_prob_pct": round(imp * 100.0, 1),
            "pooled_win_prob": round(wp, 4),
            "mkt_prob_devig": round(mkt_d, 4),
            "robust_ev_pct": round(ev, 2),
            "edge_pct": round(edge, 1),
            "venue_pen_pp": ginfo["venue_pen_pp"],
            "liq_adj_edge_pct": ginfo["liq_adj_edge_pct"],
            "stale_quote": ginfo["stale_quote"],
            "trap_line": ginfo["trap_line"],
            "extreme_spread": False,
            "grade": ginfo["grade"],
            "ot_pct": proj["ot_pct"],
            "books": books,
            "neutral_site": bool(game_meta["neutral_site"]),
        })

    # 1) Full-game Spread (DraftKings + FanDuel/BetMGM/Caesars/BetRivers + Novig + Polymarket)
    sp_h_q: Dict[str, int] = {}
    sp_a_q: Dict[str, int] = {}
    sp_books: Dict[str, Any] = {}
    anchor_hl: Optional[float] = None
    if espn_odds.get("spread_home") is not None:
        anchor_hl = float(espn_odds["spread_home"])
        h_od = int(espn_odds.get("spread_home_odds") or -110)
        a_od = int(espn_odds.get("spread_away_odds") or -110)
        sp_h_q["DraftKings"] = h_od
        sp_a_q["DraftKings"] = a_od
        sp_books["DraftKings"] = f"{home_ab} {anchor_hl:+g} ({h_od:+d}) / {away_ab} {-anchor_hl:+g} ({a_od:+d})"
    for bname, bs in (oa.get("spreads") or {}).items():
        if anchor_hl is None:
            anchor_hl = float(bs["home_line"])
        if abs(float(bs["home_line"]) - anchor_hl) <= 0.1:
            sp_h_q[bname] = int(bs["home_odds"])
            sp_a_q[bname] = int(bs["away_odds"])
            sp_books[bname] = f"{home_ab} {anchor_hl:+g} ({bs['home_odds']:+d}) / {away_ab} {-anchor_hl:+g} ({bs['away_odds']:+d})"
    for vname, vobj in (("Novig", nv), ("Polymarket", pm)):
        cands = vobj.get("spreads") or []
        if not cands:
            continue
        if anchor_hl is None:
            pick_c = min(cands, key=lambda c: abs((_am_to_prob(c["home_odds"]) or 0.5) - 0.5))
            anchor_hl = float(pick_c["home_line"])
        for c in cands:
            if abs(float(c["home_line"]) - anchor_hl) <= 0.1:
                sp_h_q[vname] = int(c["home_odds"])
                sp_a_q[vname] = int(c["away_odds"])
                sp_books[f"{vname}_H"] = f"{c['home_odds']:+d}"
                sp_books[f"{vname}_A"] = f"{c['away_odds']:+d}"
                break
    if anchor_hl is not None and sp_h_q and sp_a_q:
        _emit_spread(
            "SPREAD", anchor_hl, fg_m, sp_h_q, sp_a_q, sp_books,
            f"Proj {home_ab} {proj['exp_margin_home']:+.1f}",
        )

    # 2) Full-game Total (DraftKings + Odds API books + Kalshi + Novig + Polymarket)
    to_o_q: Dict[str, int] = {}
    to_u_q: Dict[str, int] = {}
    to_books: Dict[str, Any] = {}
    anchor_tl: Optional[float] = None
    if espn_odds.get("total") is not None:
        anchor_tl = float(espn_odds["total"])
        o_od = int(espn_odds.get("total_over_odds") or -110)
        u_od = int(espn_odds.get("total_under_odds") or -110)
        to_o_q["DraftKings"] = o_od
        to_u_q["DraftKings"] = u_od
        to_books["DraftKings"] = f"O {anchor_tl:g} ({o_od:+d}) / U {anchor_tl:g} ({u_od:+d})"
    for bname, bt in (oa.get("totals") or {}).items():
        if anchor_tl is None:
            anchor_tl = float(bt["line"])
        if abs(float(bt["line"]) - anchor_tl) <= 0.1:
            to_o_q[bname] = int(bt["over_odds"])
            to_u_q[bname] = int(bt["under_odds"])
            to_books[bname] = f"O {bt['over_odds']:+d} / U {bt['under_odds']:+d}"
    for vname, vobj in (("Novig", nv), ("Polymarket", pm)):
        cands = vobj.get("totals") or []
        if not cands:
            continue
        if anchor_tl is None:
            pick_c = min(cands, key=lambda c: abs((_am_to_prob(c["over_odds"]) or 0.5) - 0.5))
            anchor_tl = float(pick_c["line"])
        for c in cands:
            if abs(float(c["line"]) - anchor_tl) <= 0.1:
                to_o_q[vname] = int(c["over_odds"])
                to_u_q[vname] = int(c["under_odds"])
                to_books[vname] = f"O {c['over_odds']:+d} / U {c['under_odds']:+d}"
                break
    for km in kalshi_g.get("TOTAL") or []:
        ks = _safe_float(km.get("floor_strike"))
        if anchor_tl is not None and ks is not None and abs(ks - anchor_tl) <= 0.1:
            k_o = _kalshi_price_to_am(km.get("yes_ask_dollars"))
            k_u = _kalshi_price_to_am(km.get("no_ask_dollars"))
            if k_o is not None and k_u is not None:
                to_o_q["Kalshi"] = k_o
                to_u_q["Kalshi"] = k_u
                to_books["Kalshi"] = f"O {k_o:+d} / U {k_u:+d}"
            break
    if anchor_tl is not None and to_o_q and to_u_q:
        _emit_total(
            "TOTAL", anchor_tl, fg_t, to_o_q, to_u_q, to_books,
            f"Proj {proj['exp_total']:.1f} (Pace {proj['exp_pace']:.1f})",
        )

    # 3) Full-game Moneyline (DraftKings + Odds API books + Kalshi + Novig + Polymarket)
    ml_h_q: Dict[str, int] = {}
    ml_a_q: Dict[str, int] = {}
    ml_books: Dict[str, Any] = {}
    if espn_odds.get("ml_home") is not None and espn_odds.get("ml_away") is not None:
        ml_h_q["DraftKings"] = int(espn_odds["ml_home"])
        ml_a_q["DraftKings"] = int(espn_odds["ml_away"])
        ml_books["DraftKings"] = f"{home_ab} {espn_odds['ml_home']:+d} / {away_ab} {espn_odds['ml_away']:+d}"
    for bname, (ho, ao) in (oa.get("ml") or {}).items():
        ml_h_q[bname] = int(ho)
        ml_a_q[bname] = int(ao)
        ml_books[bname] = f"{home_ab} {ho:+d} / {away_ab} {ao:+d}"
    k_ml_h = _kalshi_price_to_am((kalshi_g.get("ML") or {}).get("home_ask"))
    k_ml_a = _kalshi_price_to_am((kalshi_g.get("ML") or {}).get("away_ask"))
    if k_ml_h is not None and k_ml_a is not None:
        ml_h_q["Kalshi"] = k_ml_h
        ml_a_q["Kalshi"] = k_ml_a
        ml_books["Kalshi_H"] = f"{k_ml_h:+d}"
        ml_books["Kalshi_A"] = f"{k_ml_a:+d}"
    for vname, vobj in (("Novig", nv), ("Polymarket", pm)):
        if vobj.get("ml_home") is not None and vobj.get("ml_away") is not None:
            ml_h_q[vname] = int(vobj["ml_home"])
            ml_a_q[vname] = int(vobj["ml_away"])
            ml_books[f"{vname}_H"] = f"{vobj['ml_home']:+d}"
            ml_books[f"{vname}_A"] = f"{vobj['ml_away']:+d}"

    if ml_h_q and ml_a_q:
        bh_vn, bh_od = max(ml_h_q.items(), key=lambda kv: kv[1])
        ba_vn, ba_od = max(ml_a_q.items(), key=lambda kv: kv[1])
        mkt_h, sharp_anchor = _pick_sharp_devig(ml_h_q, ml_a_q)
        if mkt_h is None:
            mkt_h = _devig_pair(bh_od, ba_od)[0] or 0.5
            sharp_anchor = "BestQuote"
        mkt_a = 1.0 - mkt_h
        p_h = proj["p_home_win"] / 100.0
        p_a = proj["p_away_win"] / 100.0
        imp_h = _am_to_prob(bh_od) or 0.5
        imp_a = _am_to_prob(ba_od) or 0.5
        pool_h = _pool_prob(p_h, mkt_h, w_model=0.12)
        pool_a = _pool_prob(p_a, mkt_a, w_model=0.12)
        eh = (pool_h - imp_h) * 100.0
        ea = (pool_a - imp_a) * 100.0
        leh = eh - float(_VENUE_PEN_MAP.get(bh_vn, 0.25))
        lea = ea - float(_VENUE_PEN_MAP.get(ba_vn, 0.25))
        if leh >= lea:
            pick_ab, wp, raw_wp, imp, edge, od, vn, md, side_q = home_ab, pool_h, p_h, imp_h, eh, bh_od, bh_vn, mkt_h, ml_h_q
        else:
            pick_ab, wp, raw_wp, imp, edge, od, vn, md, side_q = away_ab, pool_a, p_a, imp_a, ea, ba_od, ba_vn, mkt_a, ml_a_q
        if -600 <= od <= 700:
            ginfo = _quote_guards("ML", vn, int(od), side_q, raw_wp, md, 0.0, edge, wp)
            rows.append({
                "event_id": gid,
                "matchup": matchup,
                "away_abbr": away_ab,
                "home_abbr": home_ab,
                "market": "ML",
                "pick": f"{pick_ab} ML",
                "line_num": 0.0,
                "odds": int(od),
                "best_venue": vn,
                "sharp_anchor": sharp_anchor,
                "proj_disp": f"Win {wp * 100:.1f}% (Fair {_prob_to_am(wp)})",
                "proj_home_spread": proj["proj_home_spread"],
                "proj_total": proj["exp_total"],
                "win_prob_pct": round(wp * 100.0, 1),
                "raw_win_prob_pct": round(raw_wp * 100.0, 1),
                "raw_vs_mkt_pp": round((raw_wp - md) * 100.0, 1),
                "imp_prob_pct": round(imp * 100.0, 1),
                "pooled_win_prob": round(wp, 4),
                "mkt_prob_devig": round(md, 4),
                "robust_ev_pct": round(_ev_pct(wp, od), 2),
                "edge_pct": round(edge, 1),
                "venue_pen_pp": ginfo["venue_pen_pp"],
                "liq_adj_edge_pct": ginfo["liq_adj_edge_pct"],
                "stale_quote": ginfo["stale_quote"],
                "trap_line": ginfo["trap_line"],
                "extreme_spread": False,
                "grade": ginfo["grade"],
                "ot_pct": proj["ot_pct"],
                "books": ml_books,
                "neutral_site": bool(game_meta["neutral_site"]),
            })

    # 4) 1H Spread (Kalshi + Novig + Polymarket)
    h1_sp_h: Dict[str, int] = {}
    h1_sp_a: Dict[str, int] = {}
    h1_sp_b: Dict[str, Any] = {}
    h1_hl: Optional[float] = None
    k_1h_sp = kalshi_g.get("1H_SPREAD") or []
    if k_1h_sp:
        valid = [km for km in k_1h_sp if _safe_float(km.get("floor_strike")) is not None and _safe_float(km.get("yes_ask_dollars")) is not None and 0.15 <= (_safe_float(km.get("yes_ask_dollars")) or 0) <= 0.85]
        if valid:
            best_m = min(valid, key=lambda km: abs((_safe_float(km.get("yes_ask_dollars")) or 0.5) - 0.5))
            strike = float(_safe_float(best_m.get("floor_strike"), 0.5) or 0.5)
            side_suf = str(best_m.get("ticker") or "").split("-")[-1].upper()
            side_tok = re.sub(r"[0-9.]", "", side_suf)
            h_clean = re.sub(r"[^A-Z]", "", home_ab.upper())
            a_clean = re.sub(r"[^A-Z]", "", away_ab.upper())
            if side_tok == h_clean or side_tok == a_clean:
                home_yes = (side_tok == h_clean)
                h1_hl = -strike if home_yes else strike
                y_od = _kalshi_price_to_am(best_m.get("yes_ask_dollars"))
                n_od = _kalshi_price_to_am(best_m.get("no_ask_dollars"))
                if y_od is not None and n_od is not None:
                    ho, ao = (y_od, n_od) if home_yes else (n_od, y_od)
                    h1_sp_h["Kalshi"], h1_sp_a["Kalshi"] = ho, ao
                    h1_sp_b["Kalshi_H"], h1_sp_b["Kalshi_A"] = f"{ho:+d}", f"{ao:+d}"
    for vname, vobj in (("Novig", nv), ("Polymarket", pm)):
        for c in (vobj.get("h1_spreads") or []):
            if h1_hl is None:
                h1_hl = float(c["home_line"])
            if abs(float(c["home_line"]) - h1_hl) <= 0.1:
                h1_sp_h[vname], h1_sp_a[vname] = int(c["home_odds"]), int(c["away_odds"])
                h1_sp_b[f"{vname}_H"], h1_sp_b[f"{vname}_A"] = f"{c['home_odds']:+d}", f"{c['away_odds']:+d}"
                break
    if h1_hl is not None and h1_sp_h and h1_sp_a:
        _emit_spread(
            "1H_SPREAD", h1_hl, h1_m, h1_sp_h, h1_sp_a, h1_sp_b,
            f"1H Proj {home_ab} {proj['h1_margin_home']:+.1f}",
        )

    # 5) 1H Total (Kalshi + Novig + Polymarket)
    h1_to_o: Dict[str, int] = {}
    h1_to_u: Dict[str, int] = {}
    h1_to_b: Dict[str, Any] = {}
    h1_tl: Optional[float] = None
    k_1h_tot = kalshi_g.get("1H_TOTAL") or []
    if k_1h_tot:
        valid = [km for km in k_1h_tot if _safe_float(km.get("floor_strike")) is not None and _safe_float(km.get("yes_ask_dollars")) is not None and 0.15 <= (_safe_float(km.get("yes_ask_dollars")) or 0) <= 0.85]
        if valid:
            best_m = min(valid, key=lambda km: abs((_safe_float(km.get("yes_ask_dollars")) or 0.5) - 0.5))
            h1_tl = float(_safe_float(best_m.get("floor_strike"), 65.5) or 65.5)
            o_od = _kalshi_price_to_am(best_m.get("yes_ask_dollars"))
            u_od = _kalshi_price_to_am(best_m.get("no_ask_dollars"))
            if o_od is not None and u_od is not None:
                h1_to_o["Kalshi"], h1_to_u["Kalshi"] = o_od, u_od
                h1_to_b["Kalshi"] = f"O {o_od:+d} / U {u_od:+d}"
    for vname, vobj in (("Novig", nv), ("Polymarket", pm)):
        for c in (vobj.get("h1_totals") or []):
            if h1_tl is None:
                h1_tl = float(c["line"])
            if abs(float(c["line"]) - h1_tl) <= 0.1:
                h1_to_o[vname], h1_to_u[vname] = int(c["over_odds"]), int(c["under_odds"])
                h1_to_b[vname] = f"O {c['over_odds']:+d} / U {c['under_odds']:+d}"
                break
    if h1_tl is not None and h1_to_o and h1_to_u:
        _emit_total(
            "1H_TOTAL", h1_tl, h1_t, h1_to_o, h1_to_u, h1_to_b,
            f"1H Proj {proj['h1_total']:.1f}",
        )
    return rows


def _project_player_stats(
    p: Dict[str, Any],
    team_t: Dict[str, Any],
    opp_t: Dict[str, Any],
    exp_pace: float,
    proj_margin_team: float,
    lg: Dict[str, float],
) -> Dict[str, float]:
    """CBB student-athlete projection: pace, physical size mismatch, 5-foul/youth blowout pull."""
    pace_mult = _clip(exp_pace / max(team_t["adj_t"], 58.0), 0.85, 1.15)
    def_mult = _clip(opp_t["adj_de"] / max(lg["de"], 95.0), 0.82, 1.22)
    efg_mult = _clip(opp_t.get("efg_d", lg["efg"]) / max(lg["efg"], 45.0), 0.88, 1.14)
    # Physical size mismatch vs opponent frontcourt (matters heavily in CBB!)
    ht_edge = float(team_t.get("avg_height_in", 77.8)) - float(opp_t.get("avg_height_in", 77.8))
    size_reb_mult = _clip(1.0 + 0.025 * ht_edge, 0.90, 1.12)
    size_pts_mult = _clip(1.0 + 0.012 * ht_edge, 0.94, 1.07)
    score_mult = _clip((0.65 * def_mult + 0.35 * efg_mult) * size_pts_mult, 0.82, 1.22)

    # CBB coach blowout pull (40-min game + deeper buy-game benches!)
    blowout_mult = 1.0
    if abs(proj_margin_team) >= 28.0:
        blowout_mult = 0.82
    elif abs(proj_margin_team) >= 22.0:
        blowout_mult = 0.87
    elif abs(proj_margin_team) >= 16.0:
        blowout_mult = 0.93

    # Rebound multiplier from opponent misses + physical size gap
    reb_mult = _clip(pace_mult * ((opp_t.get("orb_d", lg["orb"]) / max(lg["orb"], 20.0)) ** 0.35) * size_reb_mult, 0.82, 1.24)
    tp_mult = _clip(
        pace_mult
        * ((opp_t.get("tp_d", lg["tp_pct"]) / max(lg["tp_pct"], 28.0)) ** 0.5)
        * ((opp_t.get("tp_rate_d", lg["tp_rate"]) / max(lg["tp_rate"], 28.0)) ** 0.35),
        0.82, 1.22,
    )
    ast_mult = _clip(pace_mult * score_mult * ((lg["to"] / max(opp_t.get("to_d", lg["to"]), 12.0)) ** 0.2), 0.84, 1.18)

    pts = max(p["ppg"] * pace_mult * score_mult * blowout_mult, 0.5)
    reb = max(p["rpg"] * reb_mult * blowout_mult, 0.3)
    ast = max(p["apg"] * ast_mult * blowout_mult, 0.2)
    tpm = max(p["tpm_pg"] * tp_mult * blowout_mult, 0.05)
    pra = pts + reb + ast
    exp_yr = _CLS_VAL.get(str(p.get("cls") or ""), 2.5)
    youth_sd_mult = _clip(1.0 + 0.06 * (2.6 - exp_yr), 0.90, 1.14)
    return {
        "PTS": round(pts, 2),
        "REB": round(reb, 2),
        "AST": round(ast, 2),
        "3PM": round(tpm, 2),
        "PRA": round(pra, 2),
        "mpg_adj": round(p["mpg"] * blowout_mult, 1),
        "pace_mult": round(pace_mult, 3),
        "def_mult": round(score_mult, 3),
        "size_edge_in": round(ht_edge, 2),
        "blowout_mult": round(blowout_mult, 2),
        "youth_sd_mult": round(youth_sd_mult, 2),
        "cls": str(p.get("cls") or ""),
    }


def _player_market_sd(mkt: str, proj: float, youth_sd_mult: float = 1.0) -> float:
    if mkt == "PTS":
        base = max(3.6, proj * 0.40)
    elif mkt == "REB":
        base = max(1.9, proj * 0.43)
    elif mkt == "AST":
        base = max(1.5, proj * 0.49)
    elif mkt == "3PM":
        base = max(1.0, math.sqrt(max(proj, 0.3) * 1.18))
    else:
        base = max(5.2, proj * 0.35)
    return base * youth_sd_mult


def _build_player_props(
    games_ctx: List[Dict[str, Any]],
    players_by_team: Dict[str, List[Dict[str, Any]]],
    lg: Dict[str, float],
    rng: np.random.Generator,
) -> Tuple[List[Dict[str, Any]], List[Dict[str, Any]]]:
    """Price user-supplied lines in cbb_board.json + emit fair-line projections for key players."""
    board_entries: List[Dict[str, Any]] = []
    if BOARD_PATH.exists():
        try:
            raw = json.loads(BOARD_PATH.read_text(encoding="utf-8"))
            if isinstance(raw, list):
                board_entries = raw
            elif isinstance(raw, dict):
                board_entries = raw.get("props") or raw.get("lines") or []
        except Exception:
            board_entries = []

    # Build fast player lookup across today's teams
    lookup: Dict[str, Tuple[Dict[str, Any], Dict[str, Any], str]] = {}
    for g in games_ctx:
        for side_k, opp_k, is_home in (("away", "home", False), ("home", "away", True)):
            tk = g[f"{side_k}_torvik"]["norm_key"]
            for pl in players_by_team.get(tk, [])[:8]:
                lookup[pl["norm_name"]] = (pl, g, side_k)

    priced_props: List[Dict[str, Any]] = []
    for ent in board_entries:
        p_name = str(ent.get("player") or "").strip()
        mkt = str(ent.get("market") or "PTS").upper().replace("3PT", "3PM")
        line = _safe_float(ent.get("line"))
        if not p_name or line is None or mkt not in ("PTS", "REB", "AST", "3PM", "PRA"):
            continue
        hit = lookup.get(_norm_player(p_name))
        if not hit:
            continue
        pl, g, side_k = hit
        opp_k = "home" if side_k == "away" else "away"
        pm = g["proj"]["exp_margin_home"] if side_k == "home" else -g["proj"]["exp_margin_home"]
        st = _project_player_stats(pl, g[f"{side_k}_torvik"], g[f"{opp_k}_torvik"], g["proj"]["exp_pace"], pm, lg)
        proj_val = st[mkt]
        sd = _player_market_sd(mkt, proj_val, float(st.get("youth_sd_mult", 1.0)))
        if mkt == "3PM":
            draws = rng.poisson(max(proj_val, 0.1), size=10000)
        else:
            draws = np.maximum(rng.normal(proj_val, sd, size=10000), 0.0)
        p_over = float(np.mean(draws > line))
        p_under = float(np.mean(draws < line))
        denom = max(p_over + p_under, 1e-6)
        p_over, p_under = p_over / denom, p_under / denom

        ov_od = int(_safe_float(ent.get("over_odds") or ent.get("odds"), -110) or -110)
        un_od = int(_safe_float(ent.get("under_odds") or ent.get("odds"), -110) or -110)
        imp_o = _am_to_prob(ov_od) or 0.5238
        imp_u = _am_to_prob(un_od) or 0.5238
        eo = (p_over - imp_o) * 100.0
        eu = (p_under - imp_u) * 100.0
        if eo >= eu:
            sd_pick, wp, imp, edge, od = "OVER", p_over, imp_o, eo, ov_od
        else:
            sd_pick, wp, imp, edge, od = "UNDER", p_under, imp_u, eu, un_od

        priced_props.append({
            "event_id": g["event_id"],
            "player": pl["player"],
            "team": g[f"{side_k}_abbr"],
            "opp": g[f"{opp_k}_abbr"],
            "matchup": f"{g['away_abbr']}@{g['home_abbr']}",
            "market": mkt,
            "side": sd_pick,
            "line": round(float(line), 1),
            "price": od,
            "book": str(ent.get("book") or "Board"),
            "proj": round(proj_val, 2),
            "cushion": round((proj_val - line) if sd_pick == "OVER" else (line - proj_val), 2),
            "win_prob_pct": round(wp * 100.0, 1),
            "imp_prob_pct": round(imp * 100.0, 1),
            "edge_pct": round(edge, 1),
            "fair_odds": _prob_to_am(wp),
            "grade": _grade_edge(edge, wp * 100.0, is_game=False),
            "headshot_url": "",
            "last10": [],
            "source": f"Torvik {pl['gp']}GP • {pl['mpg']:.1f}mpg • USG {pl['usg']:.1f}%",
            "is_priced": True,
            "detail": st,
        })

    # Also build rich model fair-line cards for top rotation players on every game (prioritizing UConn + Top-50!)
    extra_props: List[Dict[str, Any]] = []
    sorted_games = sorted(
        games_ctx,
        key=lambda x: (
            0 if (x["away_torvik"]["norm_key"] == "connecticut" or x["home_torvik"]["norm_key"] == "connecticut") else 1,
            min(x["away_torvik"]["rank"], x["home_torvik"]["rank"]),
        ),
    )
    for g in sorted_games[:30]:
        for side_k, opp_k in (("away", "home"), ("home", "away")):
            tk = g[f"{side_k}_torvik"]["norm_key"]
            pm = g["proj"]["exp_margin_home"] if side_k == "home" else -g["proj"]["exp_margin_home"]
            for pl in players_by_team.get(tk, [])[:3]:
                st = _project_player_stats(pl, g[f"{side_k}_torvik"], g[f"{opp_k}_torvik"], g["proj"]["exp_pace"], pm, lg)
                extra_props.append({
                    "event_id": g["event_id"],
                    "player": pl["player"],
                    "team": g[f"{side_k}_abbr"],
                    "opp": g[f"{opp_k}_abbr"],
                    "matchup": f"{g['away_abbr']}@{g['home_abbr']}",
                    "pos": pl["role"] or "G/F",
                    "proj_pts": st["PTS"],
                    "proj_reb": st["REB"],
                    "proj_ast": st["AST"],
                    "proj_3pm": st["3PM"],
                    "proj_pra": st["PRA"],
                    "mpg": st["mpg_adj"],
                    "usg": round(pl["usg"], 1),
                    "gp": pl["gp"],
                    "fair_pts_line": math.floor(st["PTS"]) + 0.5,
                    "fair_pra_line": math.floor(st["PRA"]) + 0.5,
                })
    return priced_props, extra_props


def _extract_espn_odds(comp: Dict[str, Any], home_ab: str) -> Dict[str, Any]:
    out: Dict[str, Any] = {}
    odds_list = comp.get("odds") or []
    if not odds_list:
        return out
    o = odds_list[0]
    sp = o.get("spread")
    if sp is not None:
        out["spread_home"] = _safe_float(sp)
    ou = o.get("overUnder")
    if ou is not None:
        out["total"] = _safe_float(ou)

    ml = o.get("moneyline") or {}
    out["ml_home"] = int(_safe_float((ml.get("home") or {}).get("close", {}).get("odds"))) if _safe_float((ml.get("home") or {}).get("close", {}).get("odds")) is not None else None
    out["ml_away"] = int(_safe_float((ml.get("away") or {}).get("close", {}).get("odds"))) if _safe_float((ml.get("away") or {}).get("close", {}).get("odds")) is not None else None

    ps = o.get("pointSpread") or {}
    h_sp_ln = _safe_float((ps.get("home") or {}).get("close", {}).get("line"))
    if h_sp_ln is not None:
        out["spread_home"] = h_sp_ln
    h_sp_od = _safe_float((ps.get("home") or {}).get("close", {}).get("odds"))
    a_sp_od = _safe_float((ps.get("away") or {}).get("close", {}).get("odds"))
    out["spread_home_odds"] = int(h_sp_od) if h_sp_od is not None else -110
    out["spread_away_odds"] = int(a_sp_od) if a_sp_od is not None else -110

    tot = o.get("total") or {}
    o_od = _safe_float((tot.get("over") or {}).get("close", {}).get("odds"))
    u_od = _safe_float((tot.get("under") or {}).get("close", {}).get("odds"))
    out["total_over_odds"] = int(o_od) if o_od is not None else -110
    out["total_under_odds"] = int(u_od) if u_od is not None else -110
    return out


def _ensure_csv_header(path: Path, cols: List[str]) -> None:
    if not path.exists() or path.stat().st_size == 0:
        with path.open("w", encoding="utf-8", newline="") as f:
            csv.writer(f).writerow(cols)


GAME_COLS = [
    "date", "event_id", "matchup", "market", "pick", "line_num", "home_line",
    "odds", "best_venue", "proj_home_spread", "proj_total", "win_prob_pct",
    "edge_pct", "grade", "closing_odds", "clv_pct", "actual_home", "actual_away",
    "result", "pnl_units",
]

PROP_COLS = [
    "date", "event_id", "player", "team", "opp", "matchup", "market", "side",
    "line", "proj", "odds", "book", "win_prob_pct", "edge_pct", "grade",
    "closing_odds", "clv_pct", "actual", "result", "pnl_units",
]


def _log_rows(date_str: str, game_lines: List[Dict[str, Any]], priced_props: List[Dict[str, Any]]) -> None:
    _ensure_csv_header(GAME_HIST, GAME_COLS)
    _ensure_csv_header(PROP_HIST, PROP_COLS)
    d_fmt = f"{date_str[:4]}-{date_str[4:6]}-{date_str[6:8]}"

    existing_g = set()
    with GAME_HIST.open("r", encoding="utf-8", errors="ignore", newline="") as f:
        for r in csv.DictReader(f):
            existing_g.add((r.get("date", ""), r.get("event_id", ""), r.get("market", "")))

    # Load per-market health so PAUSED markets shadow-log to paper CSV instead of live PnL
    mh_path = CACHE_DIR / "market_health.json"
    market_health: Dict[str, str] = {}
    if mh_path.exists():
        try:
            market_health = json.loads(mh_path.read_text(encoding="utf-8"))
        except Exception:
            market_health = {}

    paper_hist = CACHE_DIR / "cbb_paper_history.csv"
    _ensure_csv_header(paper_hist, GAME_COLS)
    existing_paper = set()
    with paper_hist.open("r", encoding="utf-8", errors="ignore", newline="") as f:
        for r in csv.DictReader(f):
            existing_paper.add((r.get("date", ""), r.get("event_id", ""), r.get("market", "")))

    # Strict live selection: Grade A/B only, no TRAP/STALE/EXTREME, non-PAUSED market, max 1 pick/game!
    live_cands = []
    paper_cands = []
    for gl in game_lines:
        if gl.get("grade") not in ("A", "B"):
            continue
        if gl.get("trap_line") or gl.get("stale_quote") or gl.get("extreme_spread"):
            paper_cands.append(gl)
            continue
        mk = str(gl.get("market") or "").upper()
        if str(market_health.get(mk) or "").upper() in ("PAUSED", "AUTO-PAUSED"):
            paper_cands.append(gl)
            continue
        live_cands.append(gl)

    live_cands.sort(key=lambda x: (0 if x.get("grade") == "A" else 1, -float(x.get("liq_adj_edge_pct", x.get("edge_pct", 0.0)))))
    games_logged_today = {eid for (dt_s, eid, _mk) in existing_g if dt_s == d_fmt}

    new_g = 0
    with GAME_HIST.open("a", encoding="utf-8", newline="") as f:
        w = csv.DictWriter(f, fieldnames=GAME_COLS)
        for gl in live_cands:
            eid = str(gl["event_id"])
            if eid in games_logged_today:
                continue
            key = (d_fmt, eid, str(gl["market"]))
            if key in existing_g:
                continue
            existing_g.add(key)
            games_logged_today.add(eid)
            w.writerow({
                "date": d_fmt,
                "event_id": gl["event_id"],
                "matchup": gl["matchup"],
                "market": gl["market"],
                "pick": gl["pick"],
                "line_num": gl.get("line_num", ""),
                "home_line": gl.get("home_line", ""),
                "odds": gl["odds"],
                "best_venue": gl["best_venue"],
                "proj_home_spread": gl["proj_home_spread"],
                "proj_total": gl["proj_total"],
                "win_prob_pct": gl["win_prob_pct"],
                "edge_pct": gl.get("liq_adj_edge_pct", gl["edge_pct"]),
                "grade": gl["grade"],
                "closing_odds": "",
                "clv_pct": "",
                "actual_home": "",
                "actual_away": "",
                "result": "",
                "pnl_units": "",
            })
            new_g += 1

    new_paper = 0
    with paper_hist.open("a", encoding="utf-8", newline="") as f:
        wp_csv = csv.DictWriter(f, fieldnames=GAME_COLS)
        for gl in paper_cands:
            key = (d_fmt, str(gl["event_id"]), str(gl["market"]))
            if key in existing_paper:
                continue
            existing_paper.add(key)
            wp_csv.writerow({
                "date": d_fmt,
                "event_id": gl["event_id"],
                "matchup": gl["matchup"],
                "market": gl["market"],
                "pick": gl["pick"],
                "line_num": gl.get("line_num", ""),
                "home_line": gl.get("home_line", ""),
                "odds": gl["odds"],
                "best_venue": gl["best_venue"],
                "proj_home_spread": gl["proj_home_spread"],
                "proj_total": gl["proj_total"],
                "win_prob_pct": gl["win_prob_pct"],
                "edge_pct": gl.get("liq_adj_edge_pct", gl["edge_pct"]),
                "grade": gl["grade"],
                "closing_odds": "",
                "clv_pct": "",
                "actual_home": "",
                "actual_away": "",
                "result": "",
                "pnl_units": "",
            })
            new_paper += 1

    existing_p = set()
    with PROP_HIST.open("r", encoding="utf-8", errors="ignore", newline="") as f:
        for r in csv.DictReader(f):
            existing_p.add((r.get("date", ""), _norm_player(r.get("player", "")), r.get("market", ""), r.get("side", "")))

    new_p = 0
    with PROP_HIST.open("a", encoding="utf-8", newline="") as f:
        w = csv.DictWriter(f, fieldnames=PROP_COLS)
        for pp in priced_props:
            if not pp.get("is_priced") or pp.get("grade") not in ("A", "B", "C"):
                continue
            key = (d_fmt, _norm_player(pp["player"]), pp["market"], pp["side"])
            if key in existing_p:
                continue
            existing_p.add(key)
            w.writerow({
                "date": d_fmt,
                "event_id": pp["event_id"],
                "player": pp["player"],
                "team": pp["team"],
                "opp": pp["opp"],
                "matchup": pp["matchup"],
                "market": pp["market"],
                "side": pp["side"],
                "line": pp["line"],
                "proj": pp["proj"],
                "odds": pp["price"],
                "book": pp["book"],
                "win_prob_pct": pp["win_prob_pct"],
                "edge_pct": pp["edge_pct"],
                "grade": pp["grade"],
                "closing_odds": "",
                "clv_pct": "",
                "actual": "",
                "result": "",
                "pnl_units": "",
            })
            new_p += 1
    print(f"[CBB LOG] Logged +{new_g} live A/B game lines (max 1/game), +{new_paper} paper/shadow, +{new_p} priced props for {d_fmt}")


def _pnl_from_result(res: str, odds: Any) -> float:
    if res == "WIN":
        fv = _safe_float(odds, -110.0) or -110.0
        return round((fv / 100.0) if fv > 0 else (100.0 / max(abs(fv), 1.0)), 3)
    if res == "LOSS":
        return -1.0
    return 0.0


def auto_grade_pending() -> Dict[str, int]:
    """Grade pending rows in cbb_game_history.csv and cbb_history.csv from ESPN final scores/boxscores."""
    counts = {"games_graded": 0, "props_graded": 0}
    terminal = {"WIN", "LOSS", "PUSH", "W", "L", "P", "VOID", "DNP"}

    # --- 1. Grade game lines ---
    if GAME_HIST.exists():
        with GAME_HIST.open("r", encoding="utf-8", errors="ignore", newline="") as f:
            rows = list(csv.DictReader(f))
        dates_needed = sorted({
            str(r.get("date") or "").replace("-", "")[:8]
            for r in rows
            if str(r.get("result") or "").strip().upper() not in terminal and len(str(r.get("date") or "").replace("-", "")) >= 8
        })
        scores_by_eid: Dict[str, Dict[str, float]] = {}
        for d in dates_needed:
            for ev in _fetch_espn_scoreboard(d, ttl_sec=600):
                comp = (ev.get("competitions") or [{}])[0]
                if not comp.get("status", {}).get("type", {}).get("completed"):
                    continue
                comps = comp.get("competitors") or []
                h = next((c for c in comps if c.get("homeAway") == "home"), None)
                a = next((c for c in comps if c.get("homeAway") == "away"), None)
                if not h or not a:
                    continue
                h_sc = _safe_float(h.get("score"))
                a_sc = _safe_float(a.get("score"))
                if h_sc is None or a_sc is None:
                    continue
                h_ls = h.get("linescores") or []
                a_ls = a.get("linescores") or []
                h1 = _safe_float(h_ls[0].get("value")) if h_ls else None
                a1 = _safe_float(a_ls[0].get("value")) if a_ls else None
                scores_by_eid[str(ev.get("id"))] = {"h": h_sc, "a": a_sc, "h1": h1, "a1": a1}

        changed = False
        for r in rows:
            if str(r.get("result") or "").strip().upper() in terminal:
                continue
            sc = scores_by_eid.get(str(r.get("event_id") or ""))
            if not sc:
                continue
            mkt = str(r.get("market") or "").upper()
            pk = str(r.get("pick") or "").upper()
            h_sc, a_sc = sc["h"], sc["a"]
            if mkt.startswith("1H_"):
                if sc["h1"] is None or sc["a1"] is None:
                    continue
                h_sc, a_sc = sc["h1"], sc["a1"]
            margin = h_sc - a_sc
            total = h_sc + a_sc
            res = None
            if "TOT" in mkt:
                ln = _safe_float(r.get("line_num"))
                if ln is not None:
                    if total == ln:
                        res = "PUSH"
                    elif ("OVER" in pk and total > ln) or ("UNDER" in pk and total < ln):
                        res = "WIN"
                    else:
                        res = "LOSS"
            elif "SPR" in mkt:
                hl = _safe_float(r.get("home_line"))
                if hl is None:
                    ln = _safe_float(r.get("line_num"))
                    mu = str(r.get("matchup") or "")
                    h_ab = mu.split("@")[-1].strip().upper() if "@" in mu else ""
                    if ln is not None and h_ab:
                        hl = ln if (pk.split()[0] == h_ab if pk.split() else False) else -ln
                if hl is not None:
                    mu = str(r.get("matchup") or "")
                    h_ab = mu.split("@")[-1].strip().upper() if "@" in mu else ""
                    picked_home = bool(h_ab and pk.split() and pk.split()[0] == h_ab)
                    adj = margin + hl
                    if abs(adj) < 1e-6:
                        res = "PUSH"
                    elif (picked_home and adj > 0) or ((not picked_home) and adj < 0):
                        res = "WIN"
                    else:
                        res = "LOSS"
            elif "ML" in mkt:
                mu = str(r.get("matchup") or "")
                h_ab = mu.split("@")[-1].strip().upper() if "@" in mu else ""
                picked_home = bool(h_ab and pk.split() and pk.split()[0] == h_ab)
                if margin == 0:
                    res = "PUSH"
                elif (picked_home and margin > 0) or ((not picked_home) and margin < 0):
                    res = "WIN"
                else:
                    res = "LOSS"
            if res:
                r["actual_home"] = int(h_sc)
                r["actual_away"] = int(a_sc)
                r["result"] = res
                r["pnl_units"] = _pnl_from_result(res, r.get("odds"))
                counts["games_graded"] += 1
                changed = True
        if changed:
            with GAME_HIST.open("w", encoding="utf-8", newline="") as f:
                w = csv.DictWriter(f, fieldnames=GAME_COLS)
                w.writeheader()
                w.writerows(rows)

    # --- 2. Grade player props ---
    if PROP_HIST.exists():
        with PROP_HIST.open("r", encoding="utf-8", errors="ignore", newline="") as f:
            rows = list(csv.DictReader(f))
        eids = sorted({
            str(r.get("event_id") or "")
            for r in rows
            if str(r.get("result") or "").strip().upper() not in terminal and r.get("event_id")
        })
        stats_by_eid: Dict[str, Dict[str, Dict[str, float]]] = {}
        for eid in eids:
            summ = _cached_fetch_json(f"{ESPN_CBB}/summary?event={eid}", CACHE_DIR / f"espn_sum_{eid}.json", ttl_sec=1800)
            if not isinstance(summ, dict):
                continue
            done = bool((summ.get("header") or {}).get("competitions", [{}])[0].get("status", {}).get("type", {}).get("completed"))
            if not done:
                continue
            pmap: Dict[str, Dict[str, float]] = {}
            for team_blk in (summ.get("boxscore") or {}).get("players") or []:
                for grp in team_blk.get("statistics") or []:
                    names = [str(n).upper() for n in grp.get("names") or []]
                    for ath in grp.get("athletes") or []:
                        an = _norm_player((ath.get("athlete") or {}).get("displayName"))
                        vals = ath.get("stats") or []
                        if not an or len(vals) != len(names):
                            continue
                        kv = dict(zip(names, vals))
                        pts = _safe_float(kv.get("PTS"), 0.0) or 0.0
                        reb = _safe_float(kv.get("REB"), 0.0) or 0.0
                        ast = _safe_float(kv.get("AST"), 0.0) or 0.0
                        tp_s = str(kv.get("3PT") or "0-0").split("-")[0]
                        tpm = _safe_float(tp_s, 0.0) or 0.0
                        pmap[an] = {"PTS": pts, "REB": reb, "AST": ast, "3PM": tpm, "PRA": pts + reb + ast}
            stats_by_eid[eid] = pmap

        changed = False
        for r in rows:
            if str(r.get("result") or "").strip().upper() in terminal:
                continue
            pmap = stats_by_eid.get(str(r.get("event_id") or ""))
            if not pmap:
                continue
            st = pmap.get(_norm_player(r.get("player")))
            mkt = str(r.get("market") or "").upper()
            ln = _safe_float(r.get("line"))
            if not st or mkt not in st or ln is None:
                continue
            act = st[mkt]
            side = str(r.get("side") or "OVER").upper()
            if abs(act - ln) < 1e-6:
                res = "PUSH"
            elif (side == "OVER" and act > ln) or (side == "UNDER" and act < ln):
                res = "WIN"
            else:
                res = "LOSS"
            r["actual"] = round(act, 1)
            r["result"] = res
            r["pnl_units"] = _pnl_from_result(res, r.get("odds"))
            counts["props_graded"] += 1
            changed = True
        if changed:
            with PROP_HIST.open("w", encoding="utf-8", newline="") as f:
                w = csv.DictWriter(f, fieldnames=PROP_COLS)
                w.writeheader()
                w.writerows(rows)

    return counts


def _load_torvik_snapshot(snap_path: Path) -> Tuple[Dict[str, Dict[str, Any]], Dict[str, float]]:
    """Load a specific historical BartTorvik team snapshot for strict point-in-time tuning (ZERO leakage!)."""
    raw = json.loads(snap_path.read_text(encoding="utf-8"))
    teams: Dict[str, Dict[str, Any]] = {}
    for r in (raw if isinstance(raw, list) else []):
        if not isinstance(r, list) or len(r) < 45:
            continue
        name = str(r[1]).strip()
        k = _norm_team_core(name)
        teams[k] = {
            "rank": int(r[0]) if str(r[0]).isdigit() else 999,
            "name": name,
            "conf": str(r[2] or "").strip(),
            "adj_oe": _safe_float(r[4], 105.0) or 105.0,
            "adj_de": _safe_float(r[6], 105.0) or 105.0,
            "adj_t": _clip(_safe_float(r[44], 68.0) or 68.0, 56.0, 82.0),
            "norm_key": k,
        }
    vals = list(teams.values())
    lg = {
        "oe": float(np.mean([t["adj_oe"] for t in vals])) if vals else 107.4,
        "de": float(np.mean([t["adj_de"] for t in vals])) if vals else 107.4,
        "tempo": float(np.mean([t["adj_t"] for t in vals])) if vals else 68.6,
    }
    return teams, lg


def tune_cbb(days_back: int = 14, allow_insample: bool = False) -> Dict[str, Any]:
    """Ridge-regularized walk-forward learner — uses prior-day point-in-time BartTorvik snapshots!"""
    today = datetime.now(ET_TZ).date()
    year = cbb_season_year(today.strftime("%Y%m%d"))
    snap_dir = CACHE_DIR / "snapshots"
    avail_snaps = sorted(snap_dir.glob("torvik_teams_*.json")) if snap_dir.exists() else []
    snap_by_date: Dict[str, Path] = {}
    for sp in avail_snaps:
        m = re.search(r"(\d{8})", sp.name)
        if m:
            snap_by_date[m.group(1)] = sp
    if len(snap_by_date) < 5 and not allow_insample:
        print(
            f"[CBB TUNE] GUARDED: Only {len(snap_by_date)} point-in-time snapshot(s) in {snap_dir}. "
            f"Refusing to refit on today's BartTorvik ratings against past games (causes in-sample leakage & blowout overfitting). "
            f"Keep running daily to accumulate snapshots, or pass --allow-insample to override."
        )
        return _load_tune()

    # Fallback ratings only used if allow_insample=True; strict mode uses strictly prior-day snapshots!
    torvik_cur, lg_cur = _load_torvik_teams(year) if allow_insample else ({}, {"oe": 107.4, "de": 107.4, "tempo": 68.6})
    players = _load_torvik_players(year)
    if torvik_cur:
        _attach_team_dna(torvik_cur, players)
    snap_dates_sorted = sorted(snap_by_date.keys())
    snap_cache: Dict[str, Tuple[Dict[str, Dict[str, Any]], Dict[str, float]]] = {}
    tm = _load_team_map()
    rows: List[Tuple[float, float, float, float, float, float, float, float, float]] = []
    h1_rows: List[Tuple[float, float]] = []  # (abs_margin, h1_share_actual)
    h1_fit_rows: List[Tuple[float, float, float, float, float, float]] = []  # (raw_m, raw_t, is_home, mm_feat, act_h1_m, act_h1_t)

    for d_off in range(1, days_back + 1):
        ds = (today - timedelta(days=d_off)).strftime("%Y%m%d")
        if allow_insample:
            torvik, lg = torvik_cur, lg_cur
        else:
            # Strict point-in-time: pick latest snapshot STRICTLY BEFORE game date `ds`
            prior = [sd for sd in snap_dates_sorted if sd < ds]
            if not prior:
                continue
            sd_use = prior[-1]
            if sd_use not in snap_cache:
                t_s, lg_s = _load_torvik_snapshot(snap_by_date[sd_use])
                _attach_team_dna(t_s, players)
                snap_cache[sd_use] = (t_s, lg_s)
            torvik, lg = snap_cache[sd_use]
        evs = _fetch_espn_scoreboard(ds, ttl_sec=86400)
        for ev in evs:
            comp = (ev.get("competitions") or [{}])[0]
            if not comp.get("status", {}).get("type", {}).get("completed"):
                continue
            comps = comp.get("competitors") or []
            h = next((c for c in comps if c.get("homeAway") == "home"), None)
            a = next((c for c in comps if c.get("homeAway") == "away"), None)
            if not h or not a:
                continue
            ht = _match_torvik_team(h.get("team") or {}, torvik, tm)
            at = _match_torvik_team(a.get("team") or {}, torvik, tm)
            h_sc = _safe_float(h.get("score"))
            a_sc = _safe_float(a.get("score"))
            if not ht or not at or h_sc is None or a_sc is None:
                continue
            neut = 1.0 if comp.get("neutralSite") else 0.0
            pace = _clip((at["adj_t"] * ht["adj_t"]) / lg["tempo"], 56.0, 82.0)
            ae = (at["adj_oe"] * ht["adj_de"]) / lg["de"]
            he = (ht["adj_oe"] * at["adj_de"]) / lg["oe"]
            ea = ae * pace / 100.0
            eh = he * pace / 100.0
            raw_m = eh - ea
            ht_diff = float(ht.get("avg_height_in", 77.8)) - float(at.get("avg_height_in", 77.8))
            exp_diff = float(ht.get("avg_exp", 2.6)) - float(at.get("avg_exp", 2.6))
            mm_feat = math.copysign(max(0.0, abs(raw_m) - 10.0), raw_m)
            youth_feat = (1.0 - neut) * max(0.0, 2.7 - float(at.get("avg_exp", 2.6)))
            rows.append((raw_m, eh + ea, h_sc - a_sc, h_sc + a_sc, 1.0 - neut, ht_diff, exp_diff, mm_feat, youth_feat))
            # Track real 1H scoring share from ESPN linescores (close vs blowout!)
            hls = h.get("linescores") or []
            als = a.get("linescores") or []
            if hls and als and (h_sc + a_sc) >= 90:
                h1 = _safe_float(hls[0].get("value"))
                a1 = _safe_float(als[0].get("value"))
                if h1 is not None and a1 is not None and (h1 + a1) >= 35:
                    sh = (h1 + a1) / (h_sc + a_sc)
                    if 0.34 <= sh <= 0.62:
                        h1_rows.append((abs(h_sc - a_sc), sh))
                        h1_fit_rows.append((raw_m, eh + ea, 1.0 - neut, mm_feat, h1 - a1, h1 + a1))
    _save_team_map(tm)

    tune = _load_tune()
    if len(rows) < 40:
        print(f"[CBB TUNE] Only {len(rows)} samples — keeping defaults.")
        return tune

    arr = np.array(rows, dtype=float)
    raw_m, raw_t, act_m, act_t = arr[:, 0], arr[:, 1], arr[:, 2], arr[:, 3]
    is_home, ht_d, exp_d, mm_f, y_f = arr[:, 4], arr[:, 5], arr[:, 6], arr[:, 7], arr[:, 8]

    # Ridge regression predicting residual = actual_margin - raw_margin
    # Features: [home_ind, ht_diff, exp_diff, mismatch_excess, home*youth_gap]
    y_res = act_m - raw_m
    X = np.column_stack([is_home, ht_d, exp_d, mm_f, y_f])
    lam = np.diag([25.0, 60.0, 50.0, 80.0, 55.0])
    prior = np.array([3.5, 0.65, 1.15, 0.14, 0.75])
    XtX = X.T @ X + lam
    Xty = X.T @ y_res + lam @ prior
    w = np.linalg.solve(XtX, Xty)

    hca_learned = float(_clip(w[0], 2.5, 4.6))
    w_ht_learned = float(_clip(w[1], 0.0, 1.5))
    w_exp_learned = float(_clip(w[2], 0.0, 2.5))
    mm_learned = float(_clip(w[3], 0.0, 0.08))
    ry_mult = float(_clip(w[4] / max(hca_learned, 2.0), 0.0, 0.45))

    pred_m = raw_m + X @ np.array([hca_learned, w_ht_learned, w_exp_learned, mm_learned, hca_learned * ry_mult])
    mae_raw = float(np.mean(np.abs(act_m - raw_m - is_home * 3.5)))
    mae_new = float(np.mean(np.abs(act_m - pred_m)))
    margin_sd = float(_clip(np.std(act_m - pred_m), 8.5, 13.8))

    t_scale = float(_clip(np.sum(act_t) / max(np.sum(raw_t), 1.0), 0.94, 1.06))
    pred_t = raw_t * t_scale
    total_mae = float(np.mean(np.abs(act_t - pred_t)))
    total_sd = float(_clip(np.std(act_t - pred_t), 11.5, 18.0))

    # Learn real 1H scoring share AND dedicated 1H Ridge margin model (#1!)
    h1_close = tune["half1_share_close"]
    h1_blow = tune["half1_share_blowout"]
    h1_m_scale = float(tune.get("h1_margin_scale", 0.50))
    h1_hca = float(tune.get("h1_hca", 1.85))
    h1_mm = float(tune.get("h1_mismatch_bonus", 0.16))
    h1_m_sd = float(tune.get("half1_margin_sd", 7.8))
    h1_t_sd = float(tune.get("half1_total_sd", 9.6))
    h1_m_mae = None
    if len(h1_rows) >= 30:
        close_sh = [s for m, s in h1_rows if m <= 8.0]
        blow_sh = [s for m, s in h1_rows if m >= 16.0]
        if len(close_sh) >= 10:
            h1_close = round(float(_clip(np.mean(close_sh), 0.445, 0.485)), 3)
        if len(blow_sh) >= 10:
            h1_blow = round(float(_clip(np.mean(blow_sh), 0.475, 0.520)), 3)
    if len(h1_fit_rows) >= 50:
        ha = np.array(h1_fit_rows, dtype=float)
        hX = np.column_stack([ha[:, 0], ha[:, 2], ha[:, 3]])
        hy = ha[:, 4]
        hlam = np.diag([40.0, 25.0, 60.0])
        hpri = np.array([0.50, 1.80, 0.16])
        hw = np.linalg.solve(hX.T @ hX + hlam, hX.T @ hy + hlam @ hpri)
        h1_m_scale = round(float(_clip(hw[0], 0.45, 0.54)), 3)
        h1_hca = round(float(_clip(hw[1], 1.0, 3.0)), 2)
        h1_mm = round(float(_clip(hw[2], 0.0, 0.06)), 3)
        hp_m = hX @ np.array([h1_m_scale, h1_hca, h1_mm])
        h1_m_mae = round(float(np.mean(np.abs(hy - hp_m))), 3)
        h1_m_sd = round(float(_clip(np.std(hy - hp_m), 6.2, 10.5)), 2)
        h1_t_pred = ha[:, 1] * ((h1_close + h1_blow) * 0.5)
        h1_t_sd = round(float(_clip(np.std(ha[:, 5] - h1_t_pred), 7.8, 12.5)), 2)

    p_win = 1.0 / (1.0 + np.exp(-pred_m / (margin_sd * 0.59)))
    y_win = (act_m > 0).astype(float)
    brier = float(np.mean((p_win - y_win) ** 2))

    tune.update({
        "hca": round(hca_learned, 2),
        "w_height": round(w_ht_learned, 2),
        "w_exp": round(w_exp_learned, 2),
        "mismatch_bonus": round(mm_learned, 3),
        "road_youth_mult": round(ry_mult, 3),
        "half1_share_close": h1_close,
        "half1_share_blowout": h1_blow,
        "h1_margin_scale": h1_m_scale,
        "h1_hca": h1_hca,
        "h1_mismatch_bonus": h1_mm,
        "h1_margin_mae": h1_m_mae,
        "half1_margin_sd": h1_m_sd,
        "half1_total_sd": h1_t_sd,
        "total_scale": round(t_scale, 4),
        "margin_sd": round(margin_sd, 2),
        "total_sd": round(total_sd, 2),
        "n_eval": int(len(rows)),
        "n_1h_eval": int(len(h1_rows)),
        "base_margin_mae": round(mae_raw, 3),
        "margin_mae": round(mae_new, 3),
        "total_mae": round(total_mae, 3),
        "ml_brier": round(brier, 4),
        "tuned_et": datetime.now(ET_TZ).strftime("%Y-%m-%d %H:%M ET"),
    })
    TUNE_PATH.write_text(json.dumps(tune, indent=2), encoding="utf-8")
    print(
        f"[CBB TUNE] n={len(rows)} (1H={len(h1_rows)}) | HCA={tune['hca']} | w_ht={tune['w_height']} | "
        f"w_exp={tune['w_exp']} | mm={tune['mismatch_bonus']} | youth_road={tune['road_youth_mult']} | "
        f"1H_Ridge=(sc={h1_m_scale}, hca={h1_hca}, mm={h1_mm}, sd={h1_m_sd}, MAE={h1_m_mae}) | "
        f"MAE {mae_raw:.3f}->{mae_new:.3f} | T_MAE={tune['total_mae']} | Brier={tune['ml_brier']}"
    )
    return tune


def _read_record_summary() -> Dict[str, Any]:
    out = {}
    for key, fp in (("games", GAME_HIST), ("props", PROP_HIST)):
        w = l = p = pend = 0
        pnl = 0.0
        if fp.exists():
            with fp.open("r", encoding="utf-8", errors="ignore", newline="") as f:
                for r in csv.DictReader(f):
                    res = str(r.get("result") or "").strip().upper()
                    if res in ("WIN", "W"):
                        w += 1
                        pnl += _safe_float(r.get("pnl_units"), 0.0) or 0.0
                    elif res in ("LOSS", "L"):
                        l += 1
                        pnl += _safe_float(r.get("pnl_units"), -1.0) or -1.0
                    elif res in ("PUSH", "P"):
                        p += 1
                    else:
                        pend += 1
        denom = w + l
        out[key] = {
            "w": w, "l": l, "p": p, "pending": pend,
            "pnl": round(pnl, 2),
            "roi_pct": round((pnl / denom) * 100.0, 1) if denom > 0 else 0.0,
        }
    return out


def _fmt_tip_et(iso_str: str) -> str:
    try:
        dt = datetime.fromisoformat(iso_str.replace("Z", "+00:00")).astimezone(ET_TZ)
        return dt.strftime("%I:%M %p ET").lstrip("0")
    except Exception:
        return ""


def run_slate(date_str: str, scope: str = "all", log_bets: bool = True, enable_odds_api: bool = False, fire_alerts: bool = False) -> Dict[str, Any]:
    import cbb_advanced, cbb_books, cbb_intel, cbb_tools
    REPORTS_DIR.mkdir(parents=True, exist_ok=True)
    CACHE_DIR.mkdir(parents=True, exist_ok=True)
    year = cbb_season_year(date_str)
    tune = _load_tune()
    torvik, lg = _load_torvik_teams(year)
    players_by_team = _load_torvik_players(year)
    dna_lg = _attach_team_dna(torvik, players_by_team)
    lg.update(dna_lg)
    rest_map = _build_rest_days_map(date_str)
    # Build CBB intel + advanced BartTorvik super_sked caches (6,074 games!)
    form_map, team_hca_map, played_pairs, team_tz_map = cbb_intel.build_recent_form_hca_and_rematches(
        date_str, torvik, _match_torvik_team, lg, days_back=21
    )
    adv_sked = cbb_advanced.load_super_sked_intel(year=year, target_date=date_str)
    # Attach conference-only efficiency stats (auto-activates in _project_game once both teams have >=6 conf games!)
    for _tk, _blk in (adv_sked.get("conf_eff_raw") or {}).items():
        _t_obj = torvik.get(_tk)
        if not _t_obj:
            continue
        _t_conf = _t_obj.get("conf")
        if not _t_conf:
            continue
        _cg = [
            _g for _g in (_blk.get("games") or [])
            if torvik.get(_g["opp"], {}).get("conf") == _t_conf and _g["tempo"] > 45.0
        ]
        _t_obj["conf_gp"] = len(_cg)
        if len(_cg) >= 6:
            _t_obj["conf_oe"] = round(float(np.mean([100.0 * _g["pts_for"] / _g["tempo"] for _g in _cg])), 2)
            _t_obj["conf_de"] = round(float(np.mean([100.0 * _g["pts_ag"] / _g["tempo"] for _g in _cg])), 2)
    cbb_intel.update_ref_foul_stats_from_cache()
    inj_map = cbb_intel.scan_injuries_and_overrides(date_str, players_by_team, torvik)
    tm = _load_team_map()
    kalshi_idx = _load_all_kalshi_cbb(date_str)
    novig_list = cbb_books.fetch_novig_cbb(date_str)
    pm_list = cbb_books.fetch_polymarket_cbb(date_str)
    odds_api_list, odds_credits = cbb_books.fetch_odds_api_cbb(date_str) if enable_odds_api else ([], 0)
    events = _fetch_espn_scoreboard(date_str, ttl_sec=180)
    rng = np.random.default_rng(int(date_str))
    all_arbs_middles: List[Dict[str, Any]] = []

    games_ctx: List[Dict[str, Any]] = []
    games_out: List[Dict[str, Any]] = []
    game_lines: List[Dict[str, Any]] = []
    unmatched: List[str] = []

    for ev in events:
        comp = (ev.get("competitions") or [{}])[0]
        comps = comp.get("competitors") or []
        home_c = next((c for c in comps if c.get("homeAway") == "home"), None)
        away_c = next((c for c in comps if c.get("homeAway") == "away"), None)
        if not home_c or not away_c:
            continue
        ht_raw = home_c.get("team") or {}
        at_raw = away_c.get("team") or {}
        ht = _match_torvik_team(ht_raw, torvik, tm)
        at = _match_torvik_team(at_raw, torvik, tm)
        if not ht:
            unmatched.append(str(ht_raw.get("displayName") or ht_raw.get("location") or ""))
        if not at:
            unmatched.append(str(at_raw.get("displayName") or at_raw.get("location") or ""))
        if not ht or not at:
            continue

        home_ab = str(ht_raw.get("abbreviation") or ht["name"][:4]).upper()
        away_ab = str(at_raw.get("abbreviation") or at["name"][:4]).upper()
        neutral = bool(comp.get("neutralSite"))
        espn_odds = _extract_espn_odds(comp, home_ab)
        has_posted_line = bool(espn_odds.get("spread_home") is not None or espn_odds.get("total") is not None or espn_odds.get("ml_home") is not None)

        if scope == "power":
            if ht["rank"] > 100 and at["rank"] > 100 and ht["norm_key"] != "connecticut" and at["norm_key"] != "connecticut":
                continue
        elif scope == "lines" and not has_posted_line:
            continue

        a_rest = rest_map.get(str(at_raw.get("id") or ""), 4)
        h_rest = rest_map.get(str(ht_raw.get("id") or ""), 4)
        ak, hk = at["norm_key"], ht["norm_key"]
        a_3p, a_3p_tag = cbb_intel.compute_3p_luck_adjustment(at, lg)
        h_3p, h_3p_tag = cbb_intel.compute_3p_luck_adjustment(ht, lg)
        trav_adj, trav_tag = cbb_intel.compute_travel_bodyclock_adj(ak, hk, str(ev.get("date") or ""), neutral, team_tz_map)
        a_inj = inj_map.get(ak) or {}
        h_inj = inj_map.get(hk) or {}
        a_fm = form_map.get(ak) or {}
        h_fm = form_map.get(hk) or {}
        is_conf = bool(at.get("conf") and at.get("conf") == ht.get("conf"))
        is_rematch = tuple(sorted((ak, hk))) in played_pairs
        # #8 Fetch ref crew lazily for marquee/UConn games (keeps slate snappy!)
        is_uconn_chk = (ak == "connecticut" or hk == "connecticut")
        ref_names, ref_t_adj, ref_lbl = ([], 0.0, "")
        if is_uconn_chk or min(at["rank"], ht["rank"]) <= 35:
            ref_names, ref_t_adj, ref_lbl = cbb_intel.fetch_game_officials_and_ref_adj(str(ev.get("id")))
        # Advanced situational / matchup analytics from cbb_advanced.py
        steam_info = cbb_advanced.extract_open_close_steam(comp)
        venue_nm = str((comp.get("venue") or {}).get("fullName") or "")
        prelim_m = (((ht["adj_oe"] * at["adj_de"]) / lg["oe"]) - ((at["adj_oe"] * ht["adj_de"]) / lg["de"])) * 0.68 + (0.0 if neutral else 3.1)
        adv_ctx = cbb_advanced.compute_matchup_cbb_edges(at, ht, prelim_m, neutral, venue_nm, adv_sked.get("elo") or {}, lg)
        a_sp = (adv_sked.get("spots") or {}).get(ak) or {}
        h_sp = (adv_sked.get("spots") or {}).get(hk) or {}
        spot_adj = round(float(h_sp.get("adj", 0.0)) - float(a_sp.get("adj", 0.0)), 2)
        spot_tags = [f"{away_ab}: {'/'.join(a_sp['tags'])}" for _ in (1,) if a_sp.get("tags")] + [f"{home_ab}: {'/'.join(h_sp['tags'])}" for _ in (1,) if h_sp.get("tags")]
        # Zeroed out to avoid double-counting home-court residual alongside shrunk arena_hca_adj
        split_adj = 0.0
        a_tf = (adv_sked.get("tempo_form") or {}).get(ak) or {}
        h_tf = (adv_sked.get("tempo_form") or {}).get(hk) or {}
        # Opponent-adjusted rolling L5 pace residual (in possessions, applied directly to exp_pace!)
        pace_l5_adj = round(0.25 * (float(a_tf.get("tempo_opp_adj_l5", 0.0)) + float(h_tf.get("tempo_opp_adj_l5", 0.0))), 2)
        intel_ctx = {
            "arena_hca_adj": team_hca_map.get(hk, 0.0),
            "travel_adj": trav_adj,
            "home_inj_drop": float(h_inj.get("pt_penalty", 0.0)),
            "away_inj_drop": float(a_inj.get("pt_penalty", 0.0)),
            "home_form_m": float(h_fm.get("form_adj_m", 0.0)),
            "away_form_m": float(a_fm.get("form_adj_m", 0.0)),
            "home_form_t": float(h_fm.get("form_adj_t", 0.0)),
            "away_form_t": float(a_fm.get("form_adj_t", 0.0)),
            "pace_l5_adj": pace_l5_adj,
            "home_3p_luck": h_3p,
            "away_3p_luck": a_3p,
            "is_conf": is_conf,
            "is_rematch": is_rematch,
            "ref_t_adj": ref_t_adj,
            "press_adj": adv_ctx["press_adj"],
            "ft_adj": adv_ctx["ft_adj"],
            "spot_adj": spot_adj,
            "neut_crowd_adj": adv_ctx["neut_crowd_adj"],
            "split_adj": split_adj,
            "foul_tot_adj": adv_ctx["foul_tot_adj"],
            "foul_sd_mult": adv_ctx["foul_sd_mult"],
        }
        proj = _project_game(at, ht, neutral, tune, lg, rng, n_sims=10000, away_rest_d=a_rest, home_rest_d=h_rest, intel_ctx=intel_ctx)
        kalshi_g = _match_kalshi_for_game(away_ab, home_ab, at["name"], ht["name"], kalshi_idx)
        g_meta = {
            "event_id": str(ev.get("id")),
            "away_abbr": away_ab,
            "home_abbr": home_ab,
            "away_id": str(at_raw.get("id") or ""),
            "home_id": str(ht_raw.get("id") or ""),
            "away_logo": str(at_raw.get("logo") or f"https://a.espncdn.com/i/teamlogos/ncaa/500/{at_raw.get('id','')}.png"),
            "home_logo": str(ht_raw.get("logo") or f"https://a.espncdn.com/i/teamlogos/ncaa/500/{ht_raw.get('id','')}.png"),
            "neutral_site": neutral,
            "time_et": _fmt_tip_et(str(ev.get("date") or "")),
            "venue": str((comp.get("venue") or {}).get("fullName") or ""),
            "away_torvik": at,
            "home_torvik": ht,
            "proj": proj,
        }
        games_ctx.append(g_meta)
        ev_state = str(((comp.get("status") or {}).get("type") or {}).get("state") or "pre").lower()
        alt_edges: List[Dict[str, Any]] = []
        # Only emit bettable pregame game lines (never price pregame projections vs live in-game lines!)
        if ev_state == "pre":
            ext_b = cbb_books.match_external_books(
                str(at_raw.get("displayName") or at["name"]),
                str(ht_raw.get("displayName") or ht["name"]),
                novig_list, pm_list, odds_api_list,
            )
            gl_rows = _build_game_lines(g_meta, proj, espn_odds, kalshi_g, ext_books=ext_b)
            for gl in gl_rows:
                gl["away_logo"] = g_meta["away_logo"]
                gl["home_logo"] = g_meta["home_logo"]
            game_lines.extend(gl_rows)
            # #4 Scan EVERY alt spread/total rung across Kalshi, Polymarket & Novig ladders
            alt_edges = cbb_tools.scan_alt_ladder_edges(
                away_ab, home_ab,
                proj["_sim_fg_margin"], proj["_sim_fg_total"],
                proj["_sim_h1_margin"], proj["_sim_h1_total"],
                kalshi_g, ext_b, w_model=0.12, max_items=4,
            )
            # Prev #11 Cross-book Arbitrage & Middle scan across all venues
            all_arbs_middles.extend(cbb_advanced.detect_arbs_and_middles(f"{away_ab}@{home_ab}", kalshi_g, ext_b, home_ab, away_ab))

        status_txt = str(((comp.get("status") or {}).get("type") or {}).get("shortDetail") or "")
        is_uconn = (at["norm_key"] == "connecticut" or ht["norm_key"] == "connecticut")
        games_out.append({
            "event_id": g_meta["event_id"],
            "matchup": f"{away_ab}@{home_ab}",
            "away_abbr": away_ab,
            "home_abbr": home_ab,
            "away_name": at["name"],
            "home_name": ht["name"],
            "away_rank": at["rank"],
            "home_rank": ht["rank"],
            "away_conf": at["conf"],
            "home_conf": ht["conf"],
            "away_logo": g_meta["away_logo"],
            "home_logo": g_meta["home_logo"],
            "neutral_site": neutral,
            "is_uconn": is_uconn,
            "exp_away": proj["exp_away"],
            "exp_home": proj["exp_home"],
            "exp_total": proj["exp_total"],
            "exp_pace": proj["exp_pace"],
            "proj_home_spread": proj["proj_home_spread"],
            "h1_margin_home": proj["h1_margin_home"],
            "h1_total": proj["h1_total"],
            "hca_applied": proj["hca_applied"],
            "ot_pct": proj["ot_pct"],
            "p_away_win": proj["p_away_win"],
            "p_home_win": proj["p_home_win"],
            "fair_ml_away": proj["fair_ml_away"],
            "fair_ml_home": proj["fair_ml_home"],
            "dk_spread": espn_odds.get("spread_home"),
            "dk_total": espn_odds.get("total"),
            "time_et": g_meta["time_et"],
            "venue": g_meta["venue"],
            "status": status_txt,
            "away_adj_oe": round(at["adj_oe"], 1),
            "away_adj_de": round(at["adj_de"], 1),
            "away_adj_t": round(at["adj_t"], 1),
            "home_adj_oe": round(ht["adj_oe"], 1),
            "home_adj_de": round(ht["adj_de"], 1),
            "home_adj_t": round(ht["adj_t"], 1),
            "away_height_in": at.get("avg_height_in", 77.8),
            "home_height_in": ht.get("avg_height_in", 77.8),
            "away_size_rk": at.get("size_rk", 180),
            "home_size_rk": ht.get("size_rk", 180),
            "away_exp": at.get("avg_exp", 2.6),
            "home_exp": ht.get("avg_exp", 2.6),
            "away_exp_rk": at.get("exp_rk", 180),
            "home_exp_rk": ht.get("exp_rk", 180),
            "away_fr_pct": round(float(at.get("fr_min_share", 0.2)) * 100.0, 1),
            "home_fr_pct": round(float(ht.get("fr_min_share", 0.2)) * 100.0, 1),
            "away_rest_d": a_rest,
            "home_rest_d": h_rest,
            "h1_share": proj["h1_share"],
            "size_adj": proj["size_adj"],
            "exp_adj": proj["exp_adj"],
            "rest_adj": proj["rest_adj"],
            "mismatch_adj": proj["mismatch_adj"],
            "youth_hca_mult": proj["youth_hca_mult"],
            "arena_hca_adj": proj["arena_hca_adj"],
            "travel_adj": proj["travel_adj"],
            "travel_tag": trav_tag,
            "inj_adj": proj["inj_adj"],
            "inj_badges": [x for x in (f"{away_ab}: {a_inj['tag']}" if a_inj.get("tag") else "", f"{home_ab}: {h_inj['tag']}" if h_inj.get("tag") else "") if x],
            "form_m_adj": proj["form_m_adj"],
            "luck_m_adj": proj["luck_m_adj"],
            "luck_tags": [x for x in (f"{away_ab} {a_3p_tag}" if a_3p_tag else "", f"{home_ab} {h_3p_tag}" if h_3p_tag else "") if x],
            "is_conf": is_conf,
            "is_rematch": is_rematch,
            "ref_lbl": ref_lbl,
            "ref_t_adj": proj["ref_t_adj"],
            "alt_edges": alt_edges,
            "steam_tag": steam_info["steam_tag"],
            "spread_move": steam_info["spread_move"],
            "total_move": steam_info["total_move"],
            "press_adj": adv_ctx["press_adj"],
            "ft_adj": adv_ctx["ft_adj"],
            "spot_tags": spot_tags,
            "bubble_tag": adv_ctx["bubble_tag"],
            "neut_crowd_tag": adv_ctx["neut_crowd_tag"],
            "elo_home": adv_ctx["elo_home"],
            "elo_away": adv_ctx["elo_away"],
            "elo_margin": adv_ctx["elo_margin"],
            "ensemble_agree": adv_ctx["ensemble_agree"],
            "away_cont": adv_ctx["away_cont"],
            "home_cont": adv_ctx["home_cont"],
            "foul_tot_adj": adv_ctx["foul_tot_adj"],
            "away_mercy": (adv_sked.get("mercy") or {}).get(ak),
            "home_mercy": (adv_sked.get("mercy") or {}).get(hk),
            "margin_sd_eff": proj["margin_sd_eff"],
        })

    _save_team_map(tm)
    # Game-lines only for CBB (player CSV is used internally for roster DNA: size, exp, freshman%)
    priced_props: List[Dict[str, Any]] = []
    extra_props: List[Dict[str, Any]] = []

    # Sort games: UConn first, then best-ranked matchup
    games_out.sort(key=lambda g: (0 if g["is_uconn"] else 1, min(g["away_rank"], g["home_rank"])))
    grade_ord = {"A": 0, "B": 1, "C": 2, "PASS": 3}
    game_lines.sort(key=lambda x: (grade_ord.get(x["grade"], 9), -float(x["edge_pct"])))
    # Prev #6 Liquidity/fee weighting + Prev #12 Correlation-aware Kelly sizing
    cbb_advanced.apply_correlated_kelly_and_liq(game_lines, total_cap_pct=18.0)
    all_arbs_middles.sort(key=lambda x: (0 if x["kind"] == "ARB" else 1, -float(x.get("edge_pp", x.get("window", 0)))))
    staking_cmp = cbb_advanced.compute_staking_comparison()

    # Build interactive 64-team March Madness Bracket HTML page (Prev #14)
    try:
        import cbb_bracket
        cbb_bracket.build_bracket_page(torvik, lg, n_sims=2000)
    except Exception:
        pass

    venue_counts: Dict[str, int] = {}
    for gl in game_lines:
        vn = str(gl.get("best_venue") or "")
        if vn:
            venue_counts[vn] = venue_counts.get(vn, 0) + 1

    d_fmt = f"{date_str[:4]}-{date_str[4:6]}-{date_str[6:8]}"
    payload = {
        "version": "3.1",
        "sport": "CBB",
        "mode": "GAME_LINES_ONLY",
        "target_date": date_str,
        "slate_label": d_fmt,
        "updated_et": datetime.now(ET_TZ).strftime("%b %d · %I:%M %p ET").replace(" 0", " "),
        "scope": scope,
        "torvik_teams": len(torvik),
        "slate_games_count": len(games_out),
        "unmatched_teams": sorted(set(x for x in unmatched if x))[:25],
        "kalshi_counts": {k: len(v) for k, v in kalshi_idx.items()},
        "novig_events": len(novig_list),
        "polymarket_events": len(pm_list),
        "odds_api_events": len(odds_api_list),
        "odds_api_credits": odds_credits,
        "best_venue_counts": venue_counts,
        "arbs_middles": all_arbs_middles[:12],
        "key_pmf": adv_sked.get("key_pmf") or {},
        "uconn_tracker": adv_sked.get("uconn_tracker") or {},
        "staking_cmp": staking_cmp,
        "tune": tune,
        "lg_avg": {k: round(v, 2) for k, v in lg.items()},
        "games": games_out,
        "game_lines": game_lines,
        "props": [],
        "extra_props": [],
        "record": _read_record_summary(),
    }
    # Always run strict sniper_gate + market_health annotation so UI, JSON, alerts & CLV stay consistent!
    try:
        import sniper_gate as _sg
        _sg.annotate_game_lines_with_sniper(game_lines, "CBB")
    except Exception:
        pass
    CBB_JSON.write_text(json.dumps(payload, indent=2), encoding="utf-8")

    if log_bets:
        _log_rows(date_str, game_lines, [])
    # #2 Always archive multi-book quotes into permanent JSONL database for sharp-close tuning!
    try:
        import cbb_ops
        cbb_ops.archive_game_lines(date_str, game_lines)
    except Exception:
        pass

    g_a = sum(1 for x in game_lines if x["grade"] == "A")
    g_b = sum(1 for x in game_lines if x["grade"] == "B")
    g_c = sum(1 for x in game_lines if x["grade"] == "C")
    g_lk = sum(1 for x in game_lines if x.get("is_gl_sniper"))
    if fire_alerts:
        cbb_tools.dispatch_cbb_alerts(payload, dry_run=False)
    print(f"[CBB v3.1] {d_fmt} | {len(games_out)} D1 games | {len(game_lines)} game lines (A={g_a}, B={g_b}, C={g_c}, LOCK={g_lk}) | Arbs/Middles={len(all_arbs_middles)} | Books: NV={len(novig_list)} PM={len(pm_list)} OA={len(odds_api_list)} ({odds_credits}cr) | AltEdges={sum(len(g.get('alt_edges') or []) for g in games_out)}")
    return payload


def _live_2h_cli(team_a: str, team_b: str, h1_a: float, h1_b: float) -> None:
    """Prev #10: Halftime live 2H re-projection engine."""
    yr = cbb_season_year()
    tune = _load_tune()
    tv, lg = _load_torvik_teams(yr)
    pls = _load_torvik_players(yr)
    _attach_team_dna(tv, pls)

    def _find(q: str) -> Optional[Dict[str, Any]]:
        nq = _norm_team_core(EXPLICIT_ALIASES.get(_norm_team(q), q))
        if nq in tv:
            return tv[nq]
        hits = [t for k, t in tv.items() if nq in k or k in nq]
        return min(hits, key=lambda x: x["rank"]) if hits else None

    ta, tb = _find(team_a), _find(team_b)
    if not ta or not tb:
        print("Teams not found.")
        return
    rng = np.random.default_rng(102)
    pr = _project_game(ta, tb, False, tune, lg, rng, n_sims=10000)
    # 2H expected baseline + gentle halftime regression for extreme 1H shooting variance
    h2_a_mu = pr["exp_away"] * (1.0 - pr["h1_share"])
    h2_b_mu = pr["exp_home"] * (1.0 - pr["h1_share"])
    fin_a = h1_a + h2_a_mu
    fin_b = h1_b + h2_b_mu
    fin_m = fin_b - fin_a
    fin_t = fin_a + fin_b
    print(
        f"[LIVE 2H] {ta['name']} ({h1_a:g}) @ {tb['name']} ({h1_b:g}) | "
        f"Proj 2H: {h2_a_mu:.1f}–{h2_b_mu:.1f} (2H Spread {tb['name']} {h2_a_mu-h2_b_mu:+.1f}, 2H Tot {h2_a_mu+h2_b_mu:.1f}) | "
        f"Proj Final: {fin_a:.1f}–{fin_b:.1f} (Spread {tb['name']} {-fin_m:+.1f}, Tot {fin_t:.1f})"
    )


def main() -> int:
    ap = argparse.ArgumentParser(description="GreenCheck CBB v3.0 — Full 35-Feature Syndicate Engine (UConn Huskies Edition)")
    ap.add_argument("--date", default=datetime.now(ET_TZ).strftime("%Y%m%d"), help="Target date YYYYMMDD")
    ap.add_argument("--tomorrow", action="store_true", help="Scan tomorrow's overnight soft openers")
    ap.add_argument("--scope", choices=("all", "lines", "power"), default="all", help="Slate filter (default: all D1)")
    ap.add_argument("--odds-api", action="store_true", help="Also pull FanDuel/BetMGM/Caesars/BetRivers via The Odds API (6h cached)")
    ap.add_argument("--alerts", action="store_true", help="Send Discord/toast alerts for UConn moves & new LOCKs")
    ap.add_argument("--grade-only", action="store_true", help="Auto-grade pending game-line CSV rows only")
    ap.add_argument("--tune-cbb", action="store_true", help="Run walk-forward FG + dedicated 1H Ridge calibration")
    ap.add_argument("--allow-insample", action="store_true", help="Allow tune_cbb even without point-in-time snapshots (leaked)")
    ap.add_argument("--tune-days", type=int, default=14, help="Days back for --tune-cbb")
    ap.add_argument("--backtest-cbb", action="store_true", help="Run historical ATS & O/U backtest vs ESPN DraftKings closing lines")
    ap.add_argument("--backtest-days", type=int, default=5, help="Days back for --backtest-cbb")
    ap.add_argument("--sim-matchup", nargs=2, metavar=("AWAY", "HOME"), help="10,000-trial March Madness matchup sim")
    ap.add_argument("--neutral", action="store_true", help="Use neutral site for --sim-matchup")
    ap.add_argument("--live-2h", nargs=4, metavar=("AWAY", "HOME", "H1_A", "H1_H"), help="Halftime 2H live re-projection")
    ap.add_argument("--live-2h-auto", action="store_true", help="Auto-detect live/halftime ESPN games and re-project 2H")
    ap.add_argument("--ablate-cbb", action="store_true", help="Run feature-ablation pruning audit against completed games")
    ap.add_argument("--capture-closing-window", action="store_true", help="Snapshot closing odds for games tipping within 45 min")
    ap.add_argument("--audit-markets", action="store_true", help="Audit per-market ROI/CLV and update auto-pause statuses")
    ap.add_argument("--no-log", action="store_true", help="Do not append bets to cbb_game_history.csv")
    args = ap.parse_args()

    if args.audit_markets:
        import cbb_ops
        cbb_ops.audit_cbb_markets()
        return 0
    if args.capture_closing_window:
        import cbb_ops
        cbb_ops.capture_closing_window(window_min=45)
        return 0
    if args.ablate_cbb:
        import cbb_ops
        yr = cbb_season_year(args.date)
        tv, lg = _load_torvik_teams(yr)
        pls = _load_torvik_players(yr)
        lg.update(_attach_team_dna(tv, pls))
        cbb_ops.run_feature_ablation(tv, _match_torvik_team, _project_game, _load_tune(), lg, days_back=14)
        return 0
    if args.live_2h_auto:
        import cbb_ops
        yr = cbb_season_year(args.date)
        tv, lg = _load_torvik_teams(yr)
        pls = _load_torvik_players(yr)
        lg.update(_attach_team_dna(tv, pls))
        cbb_ops.live_2h_auto(tv, _match_torvik_team, _project_game, _load_tune(), lg)
        return 0
    if args.live_2h:
        _live_2h_cli(args.live_2h[0], args.live_2h[1], float(args.live_2h[2]), float(args.live_2h[3]))
        return 0
    if args.sim_matchup:
        _sim_matchup_cli(args.sim_matchup[0], args.sim_matchup[1], neutral=args.neutral)
        return 0
    if args.grade_only:
        res = auto_grade_pending()
        print(f"[CBB GRADED] {res}")
        return 0
    if args.tune_cbb:
        tune_cbb(days_back=args.tune_days, allow_insample=args.allow_insample)
        return 0
    if args.backtest_cbb:
        import cbb_tools
        yr = cbb_season_year(args.date)
        tv, lg = _load_torvik_teams(yr)
        pls = _load_torvik_players(yr)
        lg.update(_attach_team_dna(tv, pls))
        cbb_tools.run_ats_ou_backtest(tv, _match_torvik_team, _project_game, _load_tune(), lg, days_back=args.backtest_days)
        return 0

    auto_grade_pending()
    ds = (datetime.now(ET_TZ) + timedelta(days=1)).strftime("%Y%m%d") if args.tomorrow else args.date.replace("-", "")[:8]
    run_slate(ds, scope=args.scope, log_bets=(not args.no_log), enable_odds_api=args.odds_api, fire_alerts=args.alerts)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
