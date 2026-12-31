#!/usr/bin/env python3
"""
GreenCheck NHL v2.0 — Pro-Grade Unified NHL Game Lines & Player Props Engine
Full feature parity with NBA v10.3 and NFL v3.1 (0 Odds API credits!):
  - Live 32-team Ridge SRS blended with MoneyPuck 5v5 xG% + Walk-Forward --tune-nhl
  - Live ESPN NHL Positional Injuries (strict active/out weighting, G/Top-6/Top-4 impact,
    vacated TOI/PP/SOG redistribution for healthy teammates)
  - Live NHL Standings (PTS%, L10, Streak, Home/Road splits, Div/WC Playoff Bubble motivation)
  - Live Game-Specific Matchup Context (/right-rail & /landing):
      * 2026-27 H2H Season Series scores
      * Special Teams PP% vs Opp PK% & Faceoff% differential
      * Starting Goalie matchup (SV%, GAA, MoneyPuck GSAx!)
      * Referee & Linesmen crew
  - Live ESPN NHL News alerts matched per game
  - 6 Live Free Kalshi NHL Markets: ML, Puckline, Total, 1P ML, 1P Puckline, 1P Total + ESPN DraftKings
  - 10,000-trial discrete goal simulator (coupled 1P, empty-net clustering, OT/SO resolution)
  - Fixed TOI, SOG (real 5on5/5on4/4on5 MoneyPuck rates + EB shrinkage), & Goalie Saves (`ongoal`/`goals`)
  - Demon strike sanity flag ("VERIFY STRIKE" when Demon OVER sits well below player projection)
  - Correlated 2-leg SGP Stack suggestions + Auto-Grading + CLV Capture + Discord ANSI + Ice-Edition HUD
"""
from __future__ import annotations

import argparse
import csv
import hashlib
import io
import json
import math
import os
import re
import sys
import time
import unicodedata
from datetime import datetime, timedelta, timezone
from typing import Any, Dict, List, Optional, Tuple
from zoneinfo import ZoneInfo

import numpy as np
import pandas as pd
import requests
from scipy import stats

ET_TZ = ZoneInfo("America/New_York")
BASE_DIR = os.path.dirname(os.path.abspath(__file__))
REPORTS_DIR = os.path.join(BASE_DIR, "reports")
CACHE_DIR = os.path.join(BASE_DIR, "cache", "nhl")
TUNE_PATH = os.path.join(CACHE_DIR, "tune_latest.json")
BOARD_PATH = os.path.join(BASE_DIR, "prizepicks_nhl_board.json")
NHL_JSON = os.path.join(REPORTS_DIR, "nhl_latest.json")
NHL_HTML = os.path.join(REPORTS_DIR, "nhl_index.html")
PROP_HIST = os.path.join(BASE_DIR, "nhl_history.csv")
GAME_HIST = os.path.join(BASE_DIR, "nhl_game_history.csv")

NHL_API = "https://api-web.nhle.com/v1"
ESPN_NHL_API = "https://site.api.espn.com/apis/site/v2/sports/hockey/nhl"
KALSHI_API = "https://api.elections.kalshi.com/trade-api/v2/markets"
MP_URL = "https://moneypuck.com/moneypuck/playerData/seasonSummary/{season}/regular/{kind}.csv"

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

TEAM_ALIAS = {
    "LA": "LAK", "LAK": "LAK", "NJ": "NJD", "NJD": "NJD",
    "SJ": "SJS", "SJS": "SJS", "TB": "TBL", "TBL": "TBL",
    "UTAH": "UTA", "UTA": "UTA", "ARI": "UTA", "MON": "MTL", "MTL": "MTL",
    "CAL": "CGY", "CGY": "CGY", "WSH": "WSH", "WAS": "WSH",
    "NAS": "NSH", "NSH": "NSH", "CLB": "CBJ", "CBJ": "CBJ",
    "VGK": "VGK", "VEG": "VGK", "WPG": "WPG", "WIN": "WPG",
}

TEAM_CITY_NAME = {
    "ANA": "Ducks", "BOS": "Bruins", "BUF": "Sabres", "CAR": "Hurricanes", "CBJ": "Blue Jackets",
    "CGY": "Flames", "CHI": "Blackhawks", "COL": "Avalanche", "DAL": "Stars", "DET": "Red Wings",
    "EDM": "Oilers", "FLA": "Panthers", "LAK": "Kings", "MIN": "Wild", "MTL": "Canadiens",
    "NJD": "Devils", "NSH": "Predators", "NYI": "Islanders", "NYR": "Rangers", "OTT": "Senators",
    "PHI": "Flyers", "PIT": "Penguins", "SEA": "Kraken", "SJS": "Sharks", "STL": "Blues",
    "TBL": "Lightning", "TOR": "Maple Leafs", "UTA": "Mammoth", "VAN": "Canucks",
    "VGK": "Golden Knights", "WPG": "Jets", "WSH": "Capitals",
}

# Exact lat/lon, standard UTC offset (winter), and elevation (ft) for all 32 NHL arenas
NHL_ARENAS = {
    "ANA": (33.8078, -117.8765, -8, 160), "BOS": (42.3662, -71.0621, -5, 20),
    "BUF": (42.8750, -78.8763, -5, 570),  "CAR": (35.8033, -78.7218, -5, 450),
    "CBJ": (39.9693, -83.0061, -5, 760),  "CGY": (51.0374, -114.0519, -7, 3440),
    "CHI": (41.8807, -87.6742, -6, 595),  "COL": (39.7487, -105.0077, -7, 5280),
    "DAL": (32.7905, -96.8103, -6, 430),  "DET": (42.3411, -83.0553, -5, 600),
    "EDM": (53.5470, -113.4979, -7, 2190),"FLA": (26.1584, -80.3256, -5, 10),
    "LAK": (34.0430, -118.2673, -8, 285), "MIN": (44.9448, -93.1011, -6, 780),
    "MTL": (45.4961, -73.5693, -5, 110),  "NJD": (40.7336, -74.1711, -5, 35),
    "NSH": (36.1592, -86.7785, -6, 460),  "NYI": (40.7229, -73.5906, -5, 60),
    "NYR": (40.7505, -73.9934, -5, 35),   "OTT": (45.2969, -75.9269, -5, 320),
    "PHI": (39.9012, -75.1720, -5, 30),   "PIT": (40.4396, -79.9892, -5, 760),
    "SEA": (47.6221, -122.3540, -8, 95),  "SJS": (37.3328, -121.9012, -8, 85),
    "STL": (38.6268, -90.2026, -6, 465),  "TBL": (27.9427, -82.4518, -5, 15),
    "TOR": (43.6435, -79.3791, -5, 250),  "UTA": (40.7683, -111.9011, -7, 4226),
    "VAN": (49.2778, -123.1089, -8, 20),  "VGK": (36.1029, -115.1783, -8, 2100),
    "WPG": (49.8926, -97.1436, -6, 760),  "WSH": (38.8981, -77.0209, -5, 45),
}


def arena_travel_metrics(prev_city_team: str, game_home_team: str) -> Dict[str, Any]:
    """Haversine distance (miles), winter TZ shift (hrs), and arena elevation (ft)."""
    p = NHL_ARENAS.get(prev_city_team)
    c = NHL_ARENAS.get(game_home_team)
    if not p or not c:
        return {"miles": 0, "tz_shift": 0, "elev_ft": 0}
    lat1, lon1, tz1, _ = p
    lat2, lon2, tz2, elev = c
    r = 3958.8
    p1, p2 = math.radians(lat1), math.radians(lat2)
    dp, dl = math.radians(lat2 - lat1), math.radians(lon2 - lon1)
    a = math.sin(dp / 2) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(dl / 2) ** 2
    miles = int(round(2 * r * math.asin(min(1.0, math.sqrt(a)))))
    return {"miles": miles, "tz_shift": abs(tz2 - tz1), "elev_ft": elev}

ESPN_TEAM_NAME_MAP = {
    "anaheim ducks": "ANA", "boston bruins": "BOS", "buffalo sabres": "BUF",
    "carolina hurricanes": "CAR", "columbus blue jackets": "CBJ", "calgary flames": "CGY",
    "chicago blackhawks": "CHI", "colorado avalanche": "COL", "dallas stars": "DAL",
    "detroit red wings": "DET", "edmonton oilers": "EDM", "florida panthers": "FLA",
    "los angeles kings": "LAK", "minnesota wild": "MIN", "montreal canadiens": "MTL",
    "new jersey devils": "NJD", "nashville predators": "NSH", "new york islanders": "NYI",
    "new york rangers": "NYR", "ottawa senators": "OTT", "philadelphia flyers": "PHI",
    "pittsburgh penguins": "PIT", "seattle kraken": "SEA", "san jose sharks": "SJS",
    "st. louis blues": "STL", "st louis blues": "STL", "tampa bay lightning": "TBL",
    "toronto maple leafs": "TOR", "utah hockey club": "UTA", "utah mammoth": "UTA",
    "vancouver canucks": "VAN", "vegas golden knights": "VGK", "winnipeg jets": "WPG",
    "washington capitals": "WSH",
}

KALSHI_TO_CANON = {
    "LA": "LAK", "NJ": "NJD", "SJ": "SJS", "TB": "TBL", "UTAH": "UTA",
    "MON": "MTL", "CAL": "CGY", "WAS": "WSH", "NAS": "NSH",
}

PP1_FALLBACK_MIN = {
    "jake guentzel": 3.4, "nikita kucherov": 3.9, "brady tkachuk": 3.6,
    "matthew tkachuk": 3.7, "sam reinhart": 3.5, "sam bennett": 3.0,
    "rasmus dahlin": 3.8, "timo meier": 3.3, "nico hischier": 3.4,
    "cole perfetti": 3.2, "gabriel vilardi": 3.4, "david pastrnak": 3.9,
    "matthew schaefer": 3.5, "tyler toffoli": 3.2, "william karlsson": 3.0,
    "quinn hughes": 3.8, "kirill kaprizov": 3.7, "macklin celebrini": 3.5,
}

GOALIE_PRIORS = {
    "woll": 0.897, "schmid": 0.891, "levi": 0.893, "dobes": 0.892,
    "vejmelka": 0.893, "wedgewood": 0.892, "lankinen": 0.894, "askarov": 0.898,
    "shesterkin": 0.906, "hellebuyck": 0.907, "vasilevskiy": 0.902,
    "sorokin": 0.902, "bobrovsky": 0.898, "ullmark": 0.901, "swayman": 0.900,
    "oettinger": 0.901, "saros": 0.901, "demko": 0.902, "gustavsson": 0.899,
    "thompson": 0.898, "hill": 0.895, "markstrom": 0.895, "luukkonen": 0.895,
    "stolarz": 0.898, "gibson": 0.891, "binnington": 0.893, "skinner": 0.891,
    "daccord": 0.897, "blackwood": 0.894, "montembeault": 0.891, "kochetkov": 0.896,
}

PP_MULT_PRESETS = {
    "power2": math.sqrt(3.0),
    "power3": 5.0 ** (1.0 / 3),
    "flex5": 1.843,
    "flex6": 1.843,
}

CORE_TOI_EV, LEAN_TOI_EV, CORE_TOI_CUSHION = 0.050, 0.020, 0.85
CORE_SAVE_EV, LEAN_SAVE_EV, CORE_SAVE_CUSHION = 0.080, 0.035, 1.50

os.makedirs(REPORTS_DIR, exist_ok=True)
os.makedirs(CACHE_DIR, exist_ok=True)


# =============================================================================
# UTILITIES & CACHED HTTP
# =============================================================================
def clip(v: float, lo: float, hi: float) -> float:
    return max(lo, min(hi, float(v)))


def norm_team(t: Any) -> str:
    clean = str(t or "").replace(".", "").upper().strip()
    return TEAM_ALIAS.get(clean, clean)


def norm_name(s: Any) -> str:
    txt = unicodedata.normalize("NFKD", str(s or "")).encode("ascii", "ignore").decode().lower()
    txt = re.sub(r"[^a-z\s]", " ", txt)
    return " ".join(tok for tok in txt.split() if tok not in {"jr", "sr", "ii", "iii", "iv"})


def parse_min(t_str: Any) -> float:
    if not t_str or ":" not in str(t_str):
        return 0.0
    parts = str(t_str).split(":")
    try:
        return float(parts[0]) + float(parts[1]) / 60.0
    except Exception:
        return 0.0


def fmt_american(dec: float) -> str:
    if not np.isfinite(dec) or dec <= 1.001:
        return "n/a"
    a = (dec - 1.0) * 100.0 if dec >= 2.0 else -100.0 / (dec - 1.0)
    v = int(round(a))
    return "+100" if v == -100 else (f"+{v}" if v > 0 else f"{v}")


def fmt_am(odds: float) -> str:
    v = int(round(float(odds)))
    return "+100" if v == -100 else (f"+{v}" if v > 0 else f"{v}")


def am_to_prob(odds: float) -> float:
    o = float(odds)
    if o < 0:
        return abs(o) / (abs(o) + 100.0)
    if o > 0:
        return 100.0 / (o + 100.0)
    return 0.5


def prob_to_am(p: float) -> int:
    p = clip(p, 0.01, 0.99)
    if p >= 0.5:
        v = -int(round(100.0 * p / (1.0 - p)))
        return 100 if v == -100 else v
    return int(round(100.0 * (1.0 - p) / p))


def devig_shin(p1_raw: float, p2_raw: float) -> Tuple[float, float]:
    """Exact Shin devig removing favorite-longshot bias cleanly on 2-way markets."""
    p1 = clip(float(p1_raw), 0.005, 0.995)
    p2 = clip(float(p2_raw), 0.005, 0.995)
    s = p1 + p2
    if s <= 1.0005:
        return p1 / s, p2 / s
    lo, hi = 0.0, 0.45
    for _ in range(28):
        z = 0.5 * (lo + hi)
        f1 = (math.sqrt(z * z + 4.0 * (1.0 - z) * (p1 * p1 / s)) - z) / (2.0 * (1.0 - z))
        f2 = (math.sqrt(z * z + 4.0 * (1.0 - z) * (p2 * p2 / s)) - z) / (2.0 * (1.0 - z))
        if (f1 + f2) > 1.0:
            lo = z
        else:
            hi = z
    z = 0.5 * (lo + hi)
    q1 = (math.sqrt(z * z + 4.0 * (1.0 - z) * (p1 * p1 / s)) - z) / (2.0 * (1.0 - z))
    q2 = (math.sqrt(z * z + 4.0 * (1.0 - z) * (p2 * p2 / s)) - z) / (2.0 * (1.0 - z))
    tot = max(q1 + q2, 1e-9)
    return clip(q1 / tot, 0.01, 0.99), clip(q2 / tot, 0.01, 0.99)


def blend_log_odds(p_model: float, p_mkt: float, w_mkt: float = 0.25) -> float:
    """Log-odds (logit) shrinkage toward market/implied probability (unbiased for Demons & Goblins!)."""
    pm = clip(float(p_model), 0.005, 0.995)
    pk = clip(float(p_mkt), 0.005, 0.995)
    w = clip(float(w_mkt), 0.0, 1.0)
    lm = math.log(pm / (1.0 - pm))
    lk = math.log(pk / (1.0 - pk))
    lb = (1.0 - w) * lm + w * lk
    return clip(1.0 / (1.0 + math.exp(-lb)), 0.01, 0.99)


def fit_nhl_eb_alpha(vals: List[float], prior_alpha: float, prior_n: float = 18.0) -> float:
    """Empirical Bayes Negative Binomial dispersion alpha shrunk toward positional prior."""
    if len(vals) < 6:
        return float(prior_alpha)
    arr = np.asarray(vals, dtype=float)
    mu = float(np.mean(arr))
    if mu < 0.4:
        return float(prior_alpha)
    var = float(np.var(arr, ddof=1))
    emp_alpha = max(0.0, (var - mu) / max(mu * mu, 1e-6))
    n = float(len(arr))
    return float(clip((n * emp_alpha + prior_n * prior_alpha) / (n + prior_n), 0.015, 0.240))


def fit_dixon_coles_rho(games_list: List[Dict[str, Any]], lg_gpg: float = 3.15) -> float:
    """Fit Dixon-Coles low-score correlation parameter rho via MLE on reconstructed 60-min REGULATION scores."""
    if len(games_list) < 60:
        return -0.09
    lam = mu = clip(lg_gpg * 0.90, 2.0, 4.0)
    # Reconstruct 60-min regulation score by stripping the 1 deciding OT/SO goal from the winner
    # (so 1-0 OT/SO -> 0-0 reg tie, 2-1 OT/SO -> 1-1 reg tie, preserving true tie frequency!).
    pairs: List[Tuple[int, int]] = []
    for g in games_list:
        hs, as_ = int(g["home_score"]), int(g["away_score"])
        if g.get("is_ot"):
            if abs(hs - as_) != 1:
                continue
            if hs > as_:
                hs -= 1
            else:
                as_ -= 1
        pairs.append((hs, as_))
    if len(pairs) < 40:
        return -0.09
    best_rho, best_ll = -0.09, -1e18
    for rho in np.linspace(-0.20, 0.04, 13):
        ll = 0.0
        for x, y in pairs:
            if x == 0 and y == 0:
                tau = 1.0 - lam * mu * rho
            elif x == 0 and y == 1:
                tau = 1.0 + lam * rho
            elif x == 1 and y == 0:
                tau = 1.0 + mu * rho
            elif x == 1 and y == 1:
                tau = 1.0 - rho
            else:
                tau = 1.0
            if tau <= 0.02:
                ll = -1e18
                break
            ll += math.log(tau)
        if ll > best_ll:
            best_ll, best_rho = ll, float(rho)
    return round(clip(best_rho, -0.18, 0.02), 3)


def compute_team_en_rates(games_list: List[Dict[str, Any]]) -> Dict[str, Dict[str, float]]:
    """Estimate shrunk team-specific empty-net (EN) conversion/concession tendencies from 1- vs 2-goal reg finishes."""
    stats_tm: Dict[str, Dict[str, int]] = {}
    for g in games_list:
        if g.get("is_ot"):
            continue
        diff = int(g["home_score"]) - int(g["away_score"])
        if abs(diff) not in (1, 2):
            continue
        win_tm, lose_tm = (g["home"], g["away"]) if diff > 0 else (g["away"], g["home"])
        ws = stats_tm.setdefault(win_tm, {"c1": 0, "c2": 0, "l1": 0, "l2": 0})
        ls = stats_tm.setdefault(lose_tm, {"c1": 0, "c2": 0, "l1": 0, "l2": 0})
        if abs(diff) == 2:
            ws["c2"] += 1
            ls["l2"] += 1
        else:
            ws["c1"] += 1
            ls["l1"] += 1
    out: Dict[str, Dict[str, float]] = {}
    for tm, st in stats_tm.items():
        n_w = st["c1"] + st["c2"]
        n_l = st["l1"] + st["l2"]
        en_for = (st["c2"] + 18.0 * 0.42) / (n_w + 18.0)
        en_ag = (st["l2"] + 18.0 * 0.42) / (n_l + 18.0)
        mult_1 = clip(0.5 * (en_for + en_ag) / 0.42, 0.72, 1.32)
        out[tm] = {"en1": round(clip(0.52 * mult_1, 0.35, 0.65), 3), "en2": round(clip(0.85 * mult_1, 0.65, 1.00), 3)}
    return out


def sim_sog_compound(
    base_lam: float, alpha: float, p_ot: float = 0.22,
    std_toi_frac: float = 0.14, n_sims: int = 6000, seed: int = 20261226,
) -> Tuple[float, float, np.ndarray]:
    """Compound Game-State -> TOI -> Negative Binomial SOG simulator (captures OT boost & TOI tail variance)."""
    rng = np.random.default_rng(seed)
    ot_mask = rng.random(n_sims) < clip(p_ot, 0.05, 0.45)
    toi_shock = np.clip(rng.normal(1.0, clip(std_toi_frac, 0.06, 0.24), size=n_sims), 0.55, 1.45)
    eff_lams = np.clip(base_lam * toi_shock * np.where(ot_mask, 1.07, 1.0), 0.15, 12.0)
    n_nb = 1.0 / max(alpha, 1e-4)
    gam = rng.gamma(shape=n_nb, scale=eff_lams / n_nb)
    draws = rng.poisson(np.clip(gam, 0.01, 20.0))
    return float(np.mean(draws)), float(np.var(draws, ddof=1)), draws


def nhl_season_codes(date_str: str) -> Tuple[int, str]:
    y, m = int(date_str[:4]), int(date_str[4:6])
    start_y = y if m >= 9 else y - 1
    return start_y, f"{start_y}{start_y + 1}"


def _cache_read_json(path: str, max_age_sec: int) -> Optional[Any]:
    if not os.path.exists(path):
        return None
    if max_age_sec > 0 and (time.time() - os.path.getmtime(path)) > max_age_sec:
        return None
    try:
        with open(path, "r", encoding="utf-8") as f:
            return json.load(f)
    except Exception:
        return None


def _cache_write_json(path: str, data: Any) -> None:
    try:
        with open(path, "w", encoding="utf-8") as f:
            json.dump(data, f)
    except OSError:
        pass


def http_get_json(url: str, cache_name: str = "", ttl: int = 3600, tries: int = 2) -> Optional[Any]:
    cpath = os.path.join(CACHE_DIR, cache_name) if cache_name else ""
    if cpath:
        cached = _cache_read_json(cpath, ttl)
        if cached is not None:
            return cached
    for _ in range(tries):
        try:
            r = requests.get(url, headers=HTTP_HEADERS, timeout=15)
            if r.status_code == 200:
                js = r.json()
                if cpath:
                    _cache_write_json(cpath, js)
                return js
        except Exception:
            time.sleep(0.2)
    return None


def fetch_mp_csv(kind: str, season_yr: int, ttl: int = 6 * 3600) -> Optional[pd.DataFrame]:
    cpath = os.path.join(CACHE_DIR, f"mp_{season_yr}_{kind}.csv")
    txt = None
    if os.path.exists(cpath) and (time.time() - os.path.getmtime(cpath)) <= ttl:
        try:
            txt = open(cpath, "r", encoding="utf-8").read()
        except OSError:
            txt = None
    if txt is None:
        try:
            r = requests.get(MP_URL.format(season=season_yr, kind=kind), headers=HTTP_HEADERS, timeout=22)
            cand = r.text.lstrip("\ufeff").strip()
            if r.status_code == 200 and cand and not cand[:24].lower().startswith(("<!doctype", "<html")):
                txt = cand
                with open(cpath, "w", encoding="utf-8") as f:
                    f.write(txt)
        except Exception:
            txt = None
    if txt is None and os.path.exists(cpath):
        try:
            txt = open(cpath, "r", encoding="utf-8").read()
        except OSError:
            return None
    if not txt:
        return None
    try:
        df = pd.read_csv(io.StringIO(txt))
    except Exception:
        return None
    df.columns = [str(c).lower().strip() for c in df.columns]
    df = df.loc[:, ~df.columns.duplicated()].copy()
    if "team" in df.columns:
        df["team"] = df["team"].map(norm_team)
    elif "playerteam" in df.columns:
        df["team"] = df["playerteam"].map(norm_team)
    if "situation" not in df.columns:
        return None
    if "name" in df.columns:
        df["key"] = df["name"].map(norm_name)
    return df


def load_tune_params() -> Dict[str, Any]:
    if os.path.exists(TUNE_PATH):
        try:
            return json.load(open(TUNE_PATH, encoding="utf-8"))
        except Exception:
            pass
    return {"ridge_lambda": 8.0, "xg_blend": 0.45, "hfa_cap_lo": 0.10, "hfa_cap_hi": 0.40}


# =============================================================================
# 1. SCHEDULE, REST, STANDINGS, INJURIES, NEWS & MATCHUP CONTEXT
# =============================================================================
def detect_active_slate_date(explicit_date: Optional[str] = None) -> Tuple[str, str]:
    if explicit_date:
        clean = re.sub(r"[^0-9]", "", str(explicit_date))[:8]
        if len(clean) == 8:
            return clean, f"{clean[:4]}-{clean[4:6]}-{clean[6:8]}"
    now_et = datetime.now(ET_TZ)
    for offset in range(4):
        dt = now_et + timedelta(days=offset)
        ds = f"{dt:%Y-%m-%d}"
        sched = http_get_json(f"{NHL_API}/schedule/{ds}", cache_name=f"sched_chk_{dt:%Y%m%d}.json", ttl=1800) or {}
        for day in sched.get("gameWeek", []):
            if day.get("date") == ds:
                gs = [g for g in day.get("games", []) if g.get("gameType") in (2, 3)]
                if gs:
                    tag = "Today" if offset == 0 else ("Tomorrow" if offset == 1 else dt.strftime("%a %b %d"))
                    return f"{dt:%Y%m%d}", f"{tag} ({len(gs)} games)"
    return f"{now_et:%Y%m%d}", "Default (ET)"


def fetch_season_schedule_summary(target_date: str) -> Dict[str, Any]:
    anchor_dt = datetime.strptime(target_date, "%Y%m%d")
    target_iso = f"{anchor_dt:%Y-%m-%d}"
    seen: Dict[int, Dict[str, Any]] = {}
    slate_games: List[Dict[str, Any]] = []
    for wk in range(10):
        dt = anchor_dt - timedelta(days=wk * 7)
        ds = f"{dt:%Y-%m-%d}"
        ttl = 1800 if wk <= 1 else 86400 * 7
        sched = http_get_json(f"{NHL_API}/schedule/{ds}", cache_name=f"sched_{dt:%Y%m%d}.json", ttl=ttl) or {}
        for day in sched.get("gameWeek", []):
            ddate = str(day.get("date") or "")
            for g in day.get("games", []):
                gid = g.get("id")
                if not gid or g.get("gameType") not in (2, 3):
                    continue
                home = norm_team(g.get("homeTeam", {}).get("abbrev"))
                away = norm_team(g.get("awayTeam", {}).get("abbrev"))
                if ddate == target_iso and not any(x["id"] == gid for x in slate_games):
                    slate_games.append({
                        "id": int(gid), "date": ddate,
                        "startTimeUTC": g.get("startTimeUTC", ""),
                        "gameState": g.get("gameState", ""),
                        "venue": str((g.get("venue") or {}).get("default") or ""),
                        "home": home, "away": away,
                    })
                if g.get("gameState") in ("OFF", "FINAL") and g.get("gameType") == 2 and ddate < target_iso:
                    hs, as_ = g.get("homeTeam", {}).get("score"), g.get("awayTeam", {}).get("score")
                    ptype = str((g.get("gameOutcome") or {}).get("lastPeriodType") or (g.get("periodDescriptor") or {}).get("periodType") or "REG")
                    if hs is not None and as_ is not None:
                        seen[int(gid)] = {
                            "gid": int(gid), "date": ddate, "home": home, "away": away,
                            "home_score": int(hs), "away_score": int(as_),
                            "is_ot": ptype in ("OT", "SO"),
                            "close_game": (ptype in ("OT", "SO")) or abs(int(hs) - int(as_)) <= 1,
                        }

    games_list = sorted(seen.values(), key=lambda x: (x["date"], x["gid"]))
    team_dates: Dict[str, List[datetime]] = {}
    team_hist: Dict[str, List[Dict[str, Any]]] = {}
    team_close: Dict[str, List[int]] = {}
    team_ot: Dict[str, List[int]] = {}
    team_gf: Dict[str, List[float]] = {}
    team_ga: Dict[str, List[float]] = {}
    team_h_gd: Dict[str, List[float]] = {}
    team_a_gd: Dict[str, List[float]] = {}
    for gm in games_list:
        gdt = datetime.strptime(gm["date"], "%Y-%m-%d")
        for tm, gf, ga, is_h in ((gm["home"], gm["home_score"], gm["away_score"], True), (gm["away"], gm["away_score"], gm["home_score"], False)):
            team_dates.setdefault(tm, []).append(gdt)
            team_hist.setdefault(tm, []).append({"dt": gdt, "gd": float(gf - ga), "city": gm["home"], "is_home": is_h})
            team_close.setdefault(tm, []).append(1 if gm["close_game"] else 0)
            team_ot.setdefault(tm, []).append(1 if gm["is_ot"] else 0)
            team_gf.setdefault(tm, []).append(float(gf))
            team_ga.setdefault(tm, []).append(float(ga))
            if is_h:
                team_h_gd.setdefault(tm, []).append(float(gf - ga))
            else:
                team_a_gd.setdefault(tm, []).append(float(gf - ga))

    team_rest_days: Dict[str, int] = {}
    team_fatigue: Dict[str, float] = {}
    team_density: Dict[str, Dict[str, Any]] = {}
    team_form: Dict[str, Dict[str, float]] = {}
    for tm, dlist in team_dates.items():
        d_rest = max(0, (anchor_dt - max(dlist)).days)
        team_rest_days[tm] = d_rest
        team_fatigue[tm] = 0.960 if d_rest <= 1 else (0.992 if d_rest == 2 else (1.005 if d_rest >= 4 else 1.012))
        hist = team_hist[tm]
        # Calendar off-by-one fix: completed_games are strictly < anchor_dt, so 3-in-4 nights = <=3 days ago, 4-in-6 = <=5 days ago!
        g_in_4 = sum(1 for h in hist if (anchor_dt - h["dt"]).days <= 3)
        g_in_6 = sum(1 for h in hist if (anchor_dt - h["dt"]).days <= 5)
        last_city = hist[-1]["city"] if hist else tm
        team_density[tm] = {"g_in_4": g_in_4, "g_in_6": g_in_6, "prev_city": last_city, "3in4": g_in_4 >= 2, "4in6": g_in_6 >= 3}
        l5 = [h["gd"] for h in hist[-5:]]
        l10 = [h["gd"] for h in hist[-10:]]
        team_form[tm] = {
            "l5_gd": round(float(np.mean(l5)) if l5 else 0.0, 2),
            "l10_gd": round(float(np.mean(l10)) if l10 else 0.0, 2),
            "home_gd": round(float(np.mean(team_h_gd.get(tm, [0.0]))), 2),
            "road_gd": round(float(np.mean(team_a_gd.get(tm, [0.0]))), 2),
        }

    # Build 2026-27 slate game start times in ET
    for sg in slate_games:
        try:
            u = datetime.fromisoformat(sg["startTimeUTC"].replace("Z", "+00:00"))
            sg["time_et"] = u.astimezone(ET_TZ).strftime("%I:%M %p ET").lstrip("0")
        except Exception:
            sg["time_et"] = ""

    def _eb_rate(vals: List[int], prior: float, k: float, lo: float, hi: float) -> float:
        n = len(vals)
        return round(float(clip((sum(vals) + k * prior) / (n + k), lo, hi)), 3)

    return {
        "completed_games": games_list, "slate_games": slate_games,
        "team_rest_days": team_rest_days, "team_fatigue": team_fatigue,
        "team_density": team_density, "team_form": team_form,
        "team_close_rate": {tm: _eb_rate(v, 0.48, 12.0, 0.30, 0.66) for tm, v in team_close.items()},
        "team_ot_rate": {tm: _eb_rate(v, 0.22, 18.0, 0.14, 0.31) for tm, v in team_ot.items()},
        "team_gf_pg": {tm: round(float(np.mean(v)), 3) for tm, v in team_gf.items()},
        "team_ga_pg": {tm: round(float(np.mean(v)), 3) for tm, v in team_ga.items()},
    }


def fetch_nhl_standings() -> Dict[str, Dict[str, Any]]:
    """Live NHL standings: PTS%, L10, Streak, Home/Road splits, Div/WC Playoff Bubble motivation."""
    js = http_get_json(f"{NHL_API}/standings/now", cache_name="standings_now.json", ttl=3600) or {}
    out: Dict[str, Dict[str, Any]] = {}
    for s in js.get("standings", []):
        tm = norm_team((s.get("teamAbbrev") or {}).get("default"))
        if not tm:
            continue
        gp = int(s.get("gamesPlayed") or 0)
        pts = int(s.get("points") or 0)
        pt_pct = float(s.get("pointPctg") or 0.5)
        div_seq = int(s.get("divisionSequence") or 9)
        wc_seq = int(s.get("wildcardSequence") or 9)
        # Bubble intensity: teams fighting for WC1-WC4 or Div 2-4 get mild late/mid-season urgency bump
        if gp >= 25 and ((1 <= wc_seq <= 4) or (2 <= div_seq <= 4)):
            motive = 0.04 if gp < 55 else 0.09
            bubble_tag = f"WC{wc_seq}" if 1 <= wc_seq <= 4 else f"D{div_seq}"
        elif gp >= 40 and pt_pct < 0.39:
            motive = -0.04
            bubble_tag = "OUT"
        else:
            motive = 0.0
            bubble_tag = f"D{div_seq}" if div_seq <= 3 else f"WC{wc_seq}"
        out[tm] = {
            "gp": gp, "pts": pts, "pt_pct": round(pt_pct, 3),
            "record": f"{s.get('wins',0)}-{s.get('losses',0)}-{s.get('otLosses',0)}",
            "l10": f"{s.get('l10Wins',0)}-{s.get('l10Losses',0)}-{s.get('l10OtLosses',0)}",
            "streak": f"{s.get('streakCode','')}{s.get('streakCount','')}",
            "home_rec": f"{s.get('homeWins',0)}-{s.get('homeLosses',0)}-{s.get('homeOtLosses',0)}",
            "road_rec": f"{s.get('roadWins',0)}-{s.get('roadLosses',0)}-{s.get('roadOtLosses',0)}",
            "div_seq": div_seq, "wc_seq": wc_seq,
            "bubble_tag": bubble_tag, "motive_goals": round(motive, 3),
        }
    return out


def _lookup_espn_team(raw_name: Any) -> str:
    clean = unicodedata.normalize("NFKD", str(raw_name or "")).encode("ascii", "ignore").decode().lower().strip()
    return ESPN_TEAM_NAME_MAP.get(clean, "")


def fetch_nhl_injuries(
    sk_idx: Dict[str, Dict[str, Any]], gl_idx: Dict[str, Dict[str, Any]],
    team_gp_map: Optional[Dict[str, int]] = None,
) -> Tuple[Dict[str, List[Dict[str, Any]]], Dict[str, Dict[str, float]]]:
    """
    Live ESPN NHL injuries cross-referenced to MoneyPuck skater TOI/SOG & goalie GSAx!
    Anti-double-count rule (matches NFL v3.1):
      - Compare injured player's GP vs team GP. If player already missed > 5 team games,
        their absence is ALREADY baked into teammates' L10 TOI/SOG & team Ridge SRS/xG%!
      - Only fresh/recent absences (<= 5 missed games) carry full vacated/lineup weight.
    """
    js = http_get_json(f"{ESPN_NHL_API}/injuries", cache_name="espn_injuries.json", ttl=1800) or {}
    inj_by_team: Dict[str, List[Dict[str, Any]]] = {}
    team_vacated: Dict[str, Dict[str, float]] = {}

    for grp in js.get("injuries", []):
        tm = _lookup_espn_team(grp.get("displayName"))
        if not tm:
            continue
        tm_gp = int((team_gp_map or {}).get(tm) or 35)
        items: List[Dict[str, Any]] = []
        off_pen = def_pen = vac_toi = vac_pp = vac_sog = 0.0
        vac_f_toi = vac_f_sog = vac_d_toi = vac_d_sog = 0.0
        for row in grp.get("injuries", []):
            ath = row.get("athlete") or {}
            pname = str(ath.get("displayName") or "").strip()
            pos = str((ath.get("position") or {}).get("abbreviation") or "").upper()
            status = str(row.get("status") or "").strip()
            comment = str(row.get("shortComment") or row.get("longComment") or "").strip()
            if not pname:
                continue
            st_l = status.lower()
            if any(k in st_l for k in ("probable", "cleared", "active")):
                continue
            sev = 1.0 if any(k in st_l for k in ("out", "ir", "injured reserve", "suspension")) else 0.55
            ltir = any(k in (st_l + " " + comment.lower()) for k in ("season-ending", "ltir", "long-term", "torn acl"))

            key = norm_name(pname)
            impact = 0.015
            note = pos
            missed_gp = 99
            if pos == "G":
                gl = gl_idx.get(f"{key}|{tm}") or gl_idx.get(key)
                if not gl:
                    _g_sk = _skel(key)
                    if len(_g_sk) >= 6:
                        gl = next((v for k_i, v in gl_idx.items() if "|" in k_i and k_i.split("|", 1)[1] == tm and _skel(k_i.split("|", 1)[0]) == _g_sk), None)
                if gl and gl.get("gp", 0) >= 5:
                    impact = clip(0.10 + max(0.0, gl.get("gsax", 0.0)) * 0.015, 0.06, 0.25)
                    missed_gp = max(0, tm_gp - int(gl["gp"]))
                    note = f"G · {gl['sv_pct']:.3f} SV%"
                else:
                    impact = 0.04
                is_fresh = (not ltir) and (missed_gp <= 15)
                eff_w = sev * (0.80 if is_fresh else 0.12)
                def_pen += impact * eff_w
            else:
                # Use _lookup_skater so MoneyPuck accent-stripped names (Sttzle, Slafkovsk, Lafrenire, etc.) match!
                sk = _lookup_skater(sk_idx, key, tm)
                if sk and sk.get("gp", 0) >= 3:
                    toi, pp, sog = sk["toi_pg"], sk["pp_toi_pg"], sk["sog_pg"]
                    missed_gp = max(0, tm_gp - int(sk["gp"]))
                    is_fresh = (not ltir) and (missed_gp <= 5)
                    eff_w = sev * (1.0 if is_fresh else 0.12)
                    if sk["pos"] == "D":
                        impact = clip((toi - 14.0) * 0.016, 0.02, 0.15)
                        def_pen += impact * eff_w * 0.70
                        off_pen += impact * eff_w * 0.30
                    else:
                        impact = clip((toi - 11.0) * 0.015 + sog * 0.022, 0.02, 0.18)
                        off_pen += impact * eff_w
                    # Only redistribute truly fresh absences (<= 5 missed games), split F vs D!
                    if is_fresh:
                        vac_toi += toi * eff_w * 0.22
                        vac_pp += pp * eff_w * 0.32
                        vac_sog += sog * eff_w * 0.18
                        if sk["pos"] == "D":
                            vac_d_toi += toi * eff_w * 0.30
                            vac_d_sog += sog * eff_w * 0.26
                        else:
                            vac_f_toi += toi * eff_w * 0.24
                            vac_f_sog += sog * eff_w * 0.22
                    tag_age = "FRESH" if is_fresh else f"baked ({missed_gp}g)"
                    note = f"{sk['pos']} · {toi:.1f}m · {tag_age}"
                else:
                    eff_w = 0.10
                    is_fresh = False
                    note = f"{pos} · baked"
            items.append({
                "player": pname, "pos": pos, "status": status,
                "ltir": (ltir or not is_fresh), "fresh": is_fresh,
                "impact_g": round(impact * eff_w, 3), "note": note, "comment": comment[:110],
            })
        items.sort(key=lambda x: (-int(x["fresh"]), -x["impact_g"]))
        inj_by_team[tm] = items[:8]
        team_vacated[tm] = {
            "off_pen": round(clip(off_pen, 0.0, 0.28), 3),
            "def_pen": round(clip(def_pen, 0.0, 0.28), 3),
            "tot_pen": round(clip(off_pen * 0.85 + def_pen * 0.90, 0.0, 0.35), 3),
            "vac_toi_boost": round(clip(vac_toi * 0.045, 0.0, 0.45), 2),
            "vac_f_toi": round(clip(vac_f_toi * 0.055, 0.0, 0.65), 2),
            "vac_d_toi": round(clip(vac_d_toi * 0.055, 0.0, 0.70), 2),
            "vac_pp_boost": round(clip(vac_pp * 0.08, 0.0, 0.35), 2),
            "vac_sog_boost": round(clip(vac_sog * 0.06, 0.0, 0.18), 2),
            "vac_f_sog": round(clip(vac_f_sog * 0.075, 0.0, 0.24), 2),
            "vac_d_sog": round(clip(vac_d_sog * 0.075, 0.0, 0.24), 2),
            "out_cnt": sum(1 for x in items if x["fresh"]),
        }
    return inj_by_team, team_vacated


def fetch_nhl_news() -> List[Dict[str, str]]:
    js = http_get_json(f"{ESPN_NHL_API}/news?limit=25", cache_name="espn_news.json", ttl=1800) or {}
    out = []
    for a in js.get("articles", []):
        hl = str(a.get("headline") or "").strip()
        ds = str(a.get("description") or "").strip()
        if hl:
            out.append({"headline": hl, "desc": ds[:160]})
    return out


# NHL Referee Crew baseline penalty-call multipliers (PP opportunities/game vs league avg ~3.1)
NHL_REF_PROFILES = {
    "wes mccauley": 1.04, "kelly sutherland": 0.96, "chris rooney": 0.98,
    "jean hebert": 1.06, "gord dwyer": 1.03, "dan o'rourke": 0.99,
    "francis charron": 1.07, "steve kozari": 1.05, "garrett rank": 1.08,
    "frederick l'ecuyer": 1.05, "eric furlatt": 1.01, "kevin pollock": 0.97,
    "tj luxmore": 1.04, "trevor hanson": 1.02, "graham skilliter": 0.96,
    "kyle rehman": 1.03, "jon mcisaac": 1.02, "kendrick nicholson": 1.06,
}


def compute_ref_whistle_mult(refs: List[str]) -> float:
    vals = [NHL_REF_PROFILES[norm_name(r)] for r in refs if norm_name(r) in NHL_REF_PROFILES]
    return round(float(np.mean(vals)), 3) if vals else 1.000


def build_pos_sog_and_period_splits(completed_games: List[Dict[str, Any]], max_sample: int = 64) -> Tuple[Dict[str, Dict[str, float]], Dict[str, Tuple[float, float, float]], Dict[str, float]]:
    """
    Parallel-cached scan of recent completed NHL games (boxscore + landing, immutable cache) to extract:
      1) Real opponent positional SOG allowed multipliers: `f_mult` (Forwards) & `d_mult` (Defensemen)
      2) Real team period scoring splits: `(p1_share, p2_share, p3_share)` (EB shrunk to 0.29/0.35/0.36)
      3) Real player blocked-shot averages (`blk_pg_by_pid`) for the expanded BLOCKS prop market!
    """
    from concurrent.futures import ThreadPoolExecutor
    sample = completed_games[-max_sample:] if completed_games else []
    if not sample:
        return {}, {}, {}

    def _pull_pair(gm: Dict[str, Any]) -> Optional[Dict[str, Any]]:
        gid = int(gm["gid"])
        bs = http_get_json(f"{NHL_API}/gamecenter/{gid}/boxscore", cache_name=f"v4_box_{gid}.json", ttl=86400 * 30) or {}
        ld = http_get_json(f"{NHL_API}/gamecenter/{gid}/landing", cache_name=f"v4_ld_{gid}.json", ttl=86400 * 30) or {}
        if not bs:
            return None
        home = norm_team((bs.get("homeTeam") or {}).get("abbrev") or gm["home"])
        away = norm_team((bs.get("awayTeam") or {}).get("abbrev") or gm["away"])
        pbs = bs.get("playerByGameStats") or {}
        pos_sog = []
        player_blks = []
        for side, atk, dfn in (("homeTeam", home, away), ("awayTeam", away, home)):
            sb = pbs.get(side) or {}
            fwds = sb.get("forwards") or []
            defs = sb.get("defense") or []
            # Guard empty playerByGameStats so 0-SOG placeholders never poison averages or n_sog_games!
            if not (fwds or defs):
                continue
            f_sog = sum(float(p.get("sog") or 0) for p in fwds)
            d_sog = sum(float(p.get("sog") or 0) for p in defs)
            pos_sog.append((dfn, f_sog, d_sog))
            for cat in (fwds, defs):
                for p in cat:
                    pid = p.get("playerId")
                    if pid:
                        player_blks.append((int(pid), float(p.get("blockedShots") or 0)))
        per_goals: List[Tuple[str, int, int, int]] = []
        h_p, a_p = [0, 0, 0], [0, 0, 0]
        for per in ((ld.get("summary") or {}).get("scoring") or []):
            pnum = int((per.get("periodDescriptor") or {}).get("number") or 0)
            if pnum not in (1, 2, 3):
                continue
            for gl in (per.get("goals") or []):
                gt = norm_team((gl.get("teamAbbrev") or {}).get("default"))
                if gt == home:
                    h_p[pnum - 1] += 1
                elif gt == away:
                    a_p[pnum - 1] += 1
        per_goals.append((home, h_p[0], h_p[1], h_p[2]))
        per_goals.append((away, a_p[0], a_p[1], a_p[2]))
        return {"pos_sog": pos_sog, "per_goals": per_goals, "blks": player_blks}

    f_allow: Dict[str, List[float]] = {}
    d_allow: Dict[str, List[float]] = {}
    per_sum: Dict[str, List[float]] = {}
    blk_acc: Dict[int, List[float]] = {}
    with ThreadPoolExecutor(max_workers=12) as ex:
        for res in ex.map(_pull_pair, sample):
            if not res:
                continue
            for dfn, fs, ds in res["pos_sog"]:
                f_allow.setdefault(dfn, []).append(fs)
                d_allow.setdefault(dfn, []).append(ds)
            for tm, g1, g2, g3 in res["per_goals"]:
                arr = per_sum.setdefault(tm, [0.0, 0.0, 0.0])
                arr[0] += g1; arr[1] += g2; arr[2] += g3
            for pid, bk in res["blks"]:
                blk_acc.setdefault(pid, []).append(bk)

    all_f = [v for vs in f_allow.values() for v in vs]
    all_d = [v for vs in d_allow.values() for v in vs]
    lg_f = float(np.mean(all_f)) if all_f else 19.8
    lg_d = float(np.mean(all_d)) if all_d else 8.2
    lg_tot_fd = max(lg_f + lg_d, 1.0)
    f_share_lg = lg_f / lg_tot_fd
    d_share_lg = lg_d / lg_tot_fd
    pos_mults: Dict[str, Dict[str, float]] = {}
    for tm in set(f_allow.keys()) | set(d_allow.keys()):
        fv, dv = f_allow.get(tm, []), d_allow.get(tm, [])
        # EB shrink strongly (k=6 games) so small boxscore batches never explode!
        f_eb = (sum(fv) + 6.0 * lg_f) / (len(fv) + 6.0)
        d_eb = (sum(dv) + 6.0 * lg_d) / (len(dv) + 6.0)
        fm = f_eb / max(lg_f, 1.0)
        dm = d_eb / max(lg_d, 1.0)
        tm_tot_eb = max(f_eb + d_eb, 1.0)
        # Residual F vs D positional tilt relative to league share (ZERO double-count of overall team suppression!)
        f_tilt = (f_eb / tm_tot_eb) / max(f_share_lg, 0.1)
        d_tilt = (d_eb / tm_tot_eb) / max(d_share_lg, 0.1)
        pos_mults[tm] = {
            "f_mult": round(clip(fm, 0.88, 1.14), 3),
            "d_mult": round(clip(dm, 0.85, 1.18), 3),
            "f_tilt": round(clip(f_tilt, 0.92, 1.08), 3),
            "d_tilt": round(clip(d_tilt, 0.86, 1.15), 3),
            "recent_sga_pg": round(tm_tot_eb, 2),
            "sum_sga_recent": round(float(sum(fv) + sum(dv)), 1),
            "n_sog_games": len(fv),
        }

    per_splits: Dict[str, Tuple[float, float, float]] = {}
    prior_tot = 12.0  # EB pseudo-goals
    for tm, (g1, g2, g3) in per_sum.items():
        # Calibrated to 2026-27 NHL pre-EN period shares (1P 0.34, 2P 0.35, 3P 0.31)
        s1 = g1 + prior_tot * 0.34
        s2 = g2 + prior_tot * 0.35
        s3 = g3 + prior_tot * 0.31
        tot = s1 + s2 + s3
        per_splits[tm] = (round(s1 / tot, 3), round(s2 / tot, 3), round(s3 / tot, 3))

    blk_pg = {str(pid): round(float(np.mean(vs)), 2) for pid, vs in blk_acc.items() if vs}
    return pos_mults, per_splits, blk_pg


def fetch_game_matchup_context(
    slate_games: List[Dict[str, Any]], gl_idx: Dict[str, Dict[str, Any]],
    news_list: Optional[List[Dict[str, str]]] = None, target_date: str = "",
    season_id: str = "20262027",
    inj_by_team: Optional[Dict[str, List[Dict[str, Any]]]] = None,
) -> Dict[int, Dict[str, Any]]:
    """
    Pull NHL official /right-rail & /landing for each slate game:
      - 2026-27 H2H Season Series scores & wins
      - Real Special Teams (PP%, PK%, Faceoff%)
      - Referee & Linesmen crew
      - Starting/Top Goalie Comparison (SV%, GAA, MoneyPuck GSAx!)
    """
    ctx: Dict[int, Dict[str, Any]] = {}
    for sg in slate_games:
        gid = int(sg["id"])
        home, away = sg["home"], sg["away"]
        rr = http_get_json(f"{NHL_API}/gamecenter/{gid}/right-rail", cache_name=f"rr_{gid}.json", ttl=1800) or {}
        ld = http_get_json(f"{NHL_API}/gamecenter/{gid}/landing", cache_name=f"ld_{gid}.json", ttl=1800) or {}

        # H2H season series
        ss = rr.get("seasonSeries") or []
        ss_done = [x for x in ss if x.get("gameState") in ("OFF", "FINAL")]
        h2h_parts = []
        for x in ss_done[-3:]:
            at = norm_team((x.get("awayTeam") or {}).get("abbrev"))
            ht = norm_team((x.get("homeTeam") or {}).get("abbrev"))
            h2h_parts.append(f"{at} {(x.get('awayTeam') or {}).get('score',0)}-{ht} {(x.get('homeTeam') or {}).get('score',0)}")
        sw = rr.get("seasonSeriesWins") or {}
        h2h_label = f"{away} {sw.get('awayTeamWins',0)}-{sw.get('homeTeamWins',0)} {home}" + (f" ({', '.join(h2h_parts)})" if h2h_parts else "")

        # Special teams & faceoffs
        tss = rr.get("teamSeasonStats") or {}
        at_s = tss.get("awayTeam") or {}
        ht_s = tss.get("homeTeam") or {}
        pp_h = float(ht_s.get("ppPctg") or 0.22)
        pk_h = float(ht_s.get("pkPctg") or 0.78)
        pp_a = float(at_s.get("ppPctg") or 0.22)
        pk_a = float(at_s.get("pkPctg") or 0.78)
        fo_h = float(ht_s.get("faceoffWinningPctg") or 0.50)
        fo_a = float(at_s.get("faceoffWinningPctg") or 0.50)
        # Expected Special Teams goal edge (home - away) using 2026-27 avg ~3.57 PP/game
        st_h_edge = (pp_h - (1.0 - pk_a)) * 3.57 * 0.45
        st_a_edge = (pp_a - (1.0 - pk_h)) * 3.57 * 0.45

        # Officials + real Referee Crew penalty multiplier!
        gi = rr.get("gameInfo") or {}
        refs = [
            str(((r.get("fullName") or {}).get("default")) if isinstance(r.get("fullName"), dict) else (r.get("default") or ""))
            for r in (gi.get("referees") or [])
        ]
        refs = [x for x in refs if x]
        ref_mult = compute_ref_whistle_mult(refs)

        # Goalie comparison (NHL API leader SV% + MoneyPuck GSAx/60, HDSV%, B2B fatigue, News confirmation!)
        gc = (ld.get("matchup") or {}).get("goalieComparison") or {}
        prev_day = ""
        if target_date and len(target_date) == 8:
            prev_day = (datetime.strptime(target_date, "%Y%m%d") - timedelta(days=1)).strftime("%Y-%m-%d")

        def _top_g(side_key: str, tm: str) -> Dict[str, Any]:
            leaders = (gc.get(side_key) or {}).get("leaders") or []
            if not leaders:
                return {"name": "TBD", "sv_pct": 0.892, "gaa": 2.95, "gp": 0, "gsax": 0.0, "gsax60": 0.0, "hd_sv_pct": 0.691, "reb_pct": 12.1, "status": "PROJECTED", "b2b": False}
            # Pick highest-GP starter (NHL /landing leaders[0] is often a backup with fewer GP!)
            leaders_sorted = sorted(leaders, key=lambda x: int(x.get("gamesPlayed") or 0), reverse=True)
            g0 = leaders_sorted[0]
            gn = str((g0.get("name") or {}).get("default") or "TBD")
            gp = int(g0.get("gamesPlayed") or 0)
            sv = float(g0.get("savePctg") or 0.892)
            gaa = float(g0.get("gaa") or 2.95)
            last = norm_name(gn).split()[-1] if norm_name(gn).split() else ""
            last_sk = _skel(last) if last else ""
            gsax = gsax60 = 0.0
            hd_sv, reb_p = 0.691, 12.1
            pid = None
            for k, v in gl_idx.items():
                if v["team"] != tm or not last:
                    continue
                v_tokens = v["key"].split()
                v_last = v_tokens[-1] if v_tokens else v["key"]
                if v_last == last or (len(last_sk) >= 3 and _skel(v_last) == last_sk):
                    gsax = float(v.get("gsax") or 0.0)
                    gsax60 = float(v.get("gsax60") or 0.0)
                    hd_sv = float(v.get("hd_sv_pct") or 0.691)
                    reb_p = float(v.get("reb_pct") or 12.1)
                    pid = int(v.get("pid"))
                    gn = v["name"]
                    break
            # Check goalie game log for B2B start yesterday (scan up to target_date so historical backfills work!)
            is_b2b = False
            if pid and prev_day:
                glogs = fetch_goalie_gamelog(pid, season_id)
                _t_iso = f"{target_date[:4]}-{target_date[4:6]}-{target_date[6:8]}" if len(target_date) == 8 else prev_day
                _elig = [gl for gl in glogs if str(gl.get("date") or "") <= _t_iso]
                is_b2b = any(gl.get("date") == prev_day and gl.get("toi", 0) >= 20.0 for gl in _elig[-3:])
            # Check ESPN headlines for goalie confirmation (word-boundary regex avoids "hart" matching "chart"!)
            g_status = "B2B RISK" if is_b2b else "PROJECTED"
            if news_list and last:
                _last_re = re.compile(rf"\b{re.escape(last)}\b")
                _neg_re = re.compile(rf"(?:\bnot\s+(?:start|starting|in\s+net)\b|\bbackup\b|\bover\s+{re.escape(last)}\b|\bbenched\b)")
                for n in news_list:
                    hl = n["headline"].lower()
                    if _last_re.search(hl) and not _neg_re.search(hl) and any(w in hl for w in ("start", "confirm", "in net", "nod", "crease")):
                        g_status = "CONFIRMED"
                        break
            # Cross-check projected starter against live ESPN injuries so OUT/IR/DTD goalies aren't assumed healthy!
            if inj_by_team and last:
                for inj in inj_by_team.get(tm) or []:
                    i_nm = norm_name(inj.get("player") or inj.get("name") or "")
                    i_last = i_nm.split()[-1] if i_nm.split() else ""
                    if i_last == last or (len(last_sk) >= 3 and _skel(i_last) == last_sk):
                        i_st = str(inj.get("status") or "").lower()
                        if any(k in i_st for k in ("out", "ir", "injured reserve", "suspension")):
                            g_status = "INJURED/BACKUP"
                            sv = min(sv, 0.880)
                            gsax60 = min(gsax60, -0.35)
                            is_b2b = False
                        elif g_status != "CONFIRMED" and any(k in i_st for k in ("day-to-day", "dtd", "questionable", "doubtful")):
                            g_status = "DTD RISK"
                        break
            return {"name": gn, "sv_pct": round(sv, 3), "gaa": round(gaa, 2), "gp": gp, "gsax": round(gsax, 2), "gsax60": round(gsax60, 2), "hd_sv_pct": round(hd_sv, 3), "reb_pct": round(reb_p, 1), "status": g_status, "b2b": is_b2b}

        gh = _top_g("homeTeam", home)
        ga = _top_g("awayTeam", away)
        b2b_g_adj = (-0.14 if gh["b2b"] else 0.0) - (-0.14 if ga["b2b"] else 0.0)
        gl_edge_home = clip(0.45 * ((gh["sv_pct"] - ga["sv_pct"]) * 28.0) + 0.55 * (gh["gsax60"] - ga["gsax60"]) * 0.42 + b2b_g_adj, -0.38, 0.38)

        ctx[gid] = {
            "h2h": h2h_label, "h2h_games": len(ss_done),
            "pp_h": round(pp_h * 100.0, 1), "pk_h": round(pk_h * 100.0, 1),
            "pp_a": round(pp_a * 100.0, 1), "pk_a": round(pk_a * 100.0, 1),
            "fo_h": round(fo_h * 100.0, 1), "fo_a": round(fo_a * 100.0, 1),
            "st_diff_home": round(clip(st_h_edge - st_a_edge, -0.35, 0.35), 3),
            # Orthogonal ref-whistle adjustment only (avoids algebraic cancellation & double-counting all-sit xGF/xGA!)
            "st_tot_adj": round(clip((ref_mult - 1.0) * 1.4, -0.25, 0.25), 3),
            "goalie_home": gh, "goalie_away": ga,
            "goalie_edge_home": round(gl_edge_home, 3),
            "refs": refs, "ref_mult": ref_mult,
        }
    return ctx


def shot_env_tier(ratio: float) -> str:
    """Human-readable label for how friendly an opponent/matchup is for shots."""
    if ratio >= 1.07:
        return "SMASH"
    if ratio >= 1.025:
        return "GOOD"
    if ratio <= 0.91:
        return "ELITE DEF"
    if ratio <= 0.965:
        return "TOUGH"
    return "AVG"


def _col_series(df: pd.DataFrame, col: str, default: float = 0.0) -> pd.Series:
    """Always return a numeric pd.Series aligned to df.index (prevents scalar .fillna/.clip crashes)."""
    if col in df.columns:
        return pd.to_numeric(df[col], errors="coerce").fillna(default)
    return pd.Series(float(default), index=df.index, dtype=float)


def _finite_or(val: Any, default: float) -> float:
    try:
        fv = float(val)
        return fv if (math.isfinite(fv) and fv != 0.0) else default
    except (TypeError, ValueError):
        return default


def _recent_sga_trend(def_tm: str, season_sga: float, pos_sog_mults: Optional[Dict[str, Dict[str, float]]], k: float = 6.0) -> float:
    """EB-shrink recent boxscore SOG allowed toward the TEAM'S OWN season SGA/g (zero league-mean bias!)."""
    pm_d = (pos_sog_mults or {}).get(def_tm) or {}
    n_g = int(pm_d.get("n_sog_games") or 0)
    if n_g < 3 or season_sga < 10.0:
        return 1.0
    if pm_d.get("sum_sga_recent") is not None:
        rec_eb = (float(pm_d["sum_sga_recent"]) + k * season_sga) / (n_g + k)
        return clip(1.0 + ((rec_eb / season_sga) - 1.0) * 0.45, 0.95, 1.05)
    return 1.0


def _situation_rate_series(
    mp_teams: pd.DataFrame, sit: str, idx: pd.Index, col: str,
    default_rate: float = 0.0, default_min_pg: float = 0.0,
) -> Tuple[pd.Series, pd.Series]:
    """Return (per-60 rate, minutes-per-game) for a MoneyPuck team situation indexed cleanly to `idx`."""
    sub = mp_teams[mp_teams["situation"] == sit].drop_duplicates("team").set_index("team")
    if sub.empty or col not in sub.columns or "icetime" not in sub.columns:
        return pd.Series(default_rate, index=idx, dtype=float), pd.Series(default_min_pg, index=idx, dtype=float)
    sub = sub.reindex(idx)
    gp_s = _col_series(sub, "games_played", 1.0).clip(lower=1.0)
    ice_raw = _col_series(sub, "icetime", 0.0)
    has_ice = ice_raw > 60.0
    ice_hr = (ice_raw / 3600.0).clip(lower=0.1)
    vals = _col_series(sub, col, 0.0)
    rate60 = (vals / ice_hr).replace([np.inf, -np.inf], default_rate).where(has_ice, default_rate).fillna(default_rate)
    min_pg = ((ice_raw / 60.0) / gp_s).where(has_ice, default_min_pg).fillna(default_min_pg)
    return rate60, min_pg


def build_team_profiles(mp_teams: Optional[pd.DataFrame]) -> Tuple[pd.DataFrame, Dict[str, float]]:
    if mp_teams is None or mp_teams.empty:
        return pd.DataFrame(), {}
    mp_teams = mp_teams.loc[:, ~mp_teams.columns.duplicated()].copy()
    t_all = mp_teams[mp_teams["situation"] == "all"].drop_duplicates("team").set_index("team")
    t_5v5 = mp_teams[mp_teams["situation"] == "5on5"].drop_duplicates("team").set_index("team")
    if t_all.empty:
        return pd.DataFrame(), {}
    gp = _col_series(t_all, "games_played", 1.0).clip(lower=1.0)
    sog_f = _col_series(t_all, "shotsongoalfor", 0.0) / gp
    sog_a = _col_series(t_all, "shotsongoalagainst", 0.0) / gp
    ca_f = _col_series(t_all, "shotattemptsfor", 0.0) / gp
    ca_a = _col_series(t_all, "shotattemptsagainst", 0.0) / gp
    sv_ca_f = (_col_series(t_all, "scoreadjustedshotsattemptsfor", 0.0) / gp) if "scoreadjustedshotsattemptsfor" in t_all.columns else ca_f
    sv_ca_a = (_col_series(t_all, "scoreadjustedshotsattemptsagainst", 0.0) / gp) if "scoreadjustedshotsattemptsagainst" in t_all.columns else ca_a
    miss_a = (_col_series(t_all, "missedshotsagainst", 0.0) / (ca_a * gp).clip(lower=1.0)).clip(0.15, 0.36) if "missedshotsagainst" in t_all.columns else pd.Series(0.252, index=t_all.index)
    sog_through_a = (sog_a / ca_a.replace(0, np.nan)).fillna(0.484).clip(0.36, 0.62)
    sog_through_f = (sog_f / ca_f.replace(0, np.nan)).fillna(0.484).clip(0.36, 0.62)
    # FIXED: MoneyPuck `blockedshotattemptsagainst` = opponent shots THIS team BLOCKS!
    blk_def_tot = _col_series(t_all, "blockedshotattemptsagainst", 0.0)
    blk_for_tot = _col_series(t_all, "blockedshotattemptsfor", 0.0)
    blk_def = blk_def_tot / gp
    blk_rate = (blk_def_tot / (ca_a * gp).clip(lower=1.0)).clip(0.15, 0.40)
    blk_off_rate = (blk_for_tot / (ca_f * gp).clip(lower=1.0)).clip(0.15, 0.40)
    pen_f = _col_series(t_all, "penaltiesfor", 0.0) / gp
    xg_pct = _col_series(t_all, "xgoalspercentage", 0.5)
    reb_a = _col_series(t_all, "reboundsagainst", 0.0) / sog_a.replace(0, np.nan)
    xga_pg = _col_series(t_all, "xgoalsagainst", 0.0) / gp
    xgf_pg = _col_series(t_all, "xgoalsfor", 0.0) / gp
    if not t_5v5.empty and "xgoalspercentage" in t_5v5.columns:
        xg5 = pd.to_numeric(t_5v5["xgoalspercentage"], errors="coerce").reindex(t_all.index).fillna(xg_pct)
        xg_pct = 0.65 * xg5 + 0.35 * xg_pct

    # Exact situation-level shot rates (5on5 EV, 5on4 PP, 4on5 PK [incl. SH shots!], other)
    ev_sf60, ev_min_pg = _situation_rate_series(mp_teams, "5on5", t_all.index, "shotsongoalfor", 25.7, 49.3)
    ev_sa60, _ = _situation_rate_series(mp_teams, "5on5", t_all.index, "shotsongoalagainst", 25.7, 49.3)
    pp_sf60, pp_min_pg = _situation_rate_series(mp_teams, "5on4", t_all.index, "shotsongoalfor", 49.4, 4.6)
    pp_sa60, _ = _situation_rate_series(mp_teams, "5on4", t_all.index, "shotsongoalagainst", 9.5, 4.6)
    pk_sa60, pk_min_pg = _situation_rate_series(mp_teams, "4on5", t_all.index, "shotsongoalagainst", 49.4, 4.6)
    pk_sf60, _ = _situation_rate_series(mp_teams, "4on5", t_all.index, "shotsongoalfor", 9.5, 4.6)
    oth_sf60, oth_min_pg = _situation_rate_series(mp_teams, "other", t_all.index, "shotsongoalfor", 28.0, 2.3)
    oth_sa60, _ = _situation_rate_series(mp_teams, "other", t_all.index, "shotsongoalagainst", 28.0, 2.3)
    oth_sf_pg = (oth_sf60 * (oth_min_pg / 60.0)).clip(0.5, 4.5)
    oth_sa_pg = (oth_sa60 * (oth_min_pg / 60.0)).clip(0.5, 4.5)
    pk_sf_pg = (pk_sf60 * (pk_min_pg / 60.0)).clip(0.1, 2.0)
    pp_sa_pg = (pp_sa60 * (pp_min_pg / 60.0)).clip(0.1, 2.0)

    # Use 5on5 flurry/score/venue-adjusted xG% for strength/margin, and ALL-SITUATION xGF/xGA for totals!
    if "flurryscorevenueadjustedxgoalsfor" in t_5v5.columns and "flurryscorevenueadjustedxgoalsagainst" in t_5v5.columns:
        sv_xgf_5 = (pd.to_numeric(t_5v5["flurryscorevenueadjustedxgoalsfor"], errors="coerce").reindex(t_all.index) / gp).fillna(xgf_pg * 0.68)
        sv_xga_5 = (pd.to_numeric(t_5v5["flurryscorevenueadjustedxgoalsagainst"], errors="coerce").reindex(t_all.index) / gp).fillna(xga_pg * 0.68)
    else:
        sv_xgf_5, sv_xga_5 = xgf_pg * 0.68, xga_pg * 0.68
    sv_xg_pct = (sv_xgf_5 / (sv_xgf_5 + sv_xga_5).replace(0, np.nan)).fillna(xg_pct)
    # Use 5on5 flurry/score/venue-adjusted xG% for strength/margin, and RAW all-situation xGF/xGA for totals!
    # (MoneyPuck flurry/score/venue-adjusted all-sit xGF runs ~3.0% / -0.19 g/gm BELOW actual 2026-27 scoring.)
    sv_xgf, sv_xga = xgf_pg, xga_pg
    lg_xgf = _finite_or(sv_xgf.mean(), 3.15)
    lg_xga = _finite_or(sv_xga.mean(), 3.15)
    if lg_xgf < 2.65:
        sv_xgf = sv_xgf * (3.15 / max(lg_xgf, 1.0))
    if lg_xga < 2.65:
        sv_xga = sv_xga * (3.15 / max(lg_xga, 1.0))
    cf_pct = pd.to_numeric(t_5v5["corsipercentage"], errors="coerce").reindex(t_all.index).fillna(0.5) if "corsipercentage" in t_5v5.columns else pd.Series(0.5, index=t_all.index)
    ff_pct = pd.to_numeric(t_5v5["fenwickpercentage"], errors="coerce").reindex(t_all.index).fillna(0.5) if "fenwickpercentage" in t_5v5.columns else pd.Series(0.5, index=t_all.index)
    hd_xgf = (pd.to_numeric(t_5v5["highdangerxgoalsfor"], errors="coerce").reindex(t_all.index).fillna(0.0) / gp) if "highdangerxgoalsfor" in t_5v5.columns else pd.Series(0.0, index=t_all.index)
    hd_xga = (pd.to_numeric(t_5v5["highdangerxgoalsagainst"], errors="coerce").reindex(t_all.index).fillna(0.0) / gp) if "highdangerxgoalsagainst" in t_5v5.columns else pd.Series(0.0, index=t_all.index)
    hd_pct = (hd_xgf / (hd_xgf + hd_xga).replace(0, np.nan)).fillna(0.5)
    gf_all = _col_series(t_all, "goalsfor", 0.0)
    ga_all = _col_series(t_all, "goalsagainst", 0.0)
    sf_all = _col_series(t_all, "shotsongoalfor", 1.0).clip(lower=1.0)
    sa_all = _col_series(t_all, "shotsongoalagainst", 1.0).clip(lower=1.0)
    sh_pct = gf_all / sf_all
    tm_sv_pct = 1.0 - (ga_all / sa_all)
    pdo = sh_pct + tm_sv_pct
    pen_drawn = _col_series(t_all, "penaltiesagainst", 0.0) / gp
    pen_diff = pen_drawn - pen_f

    lg_sf = _finite_or(sog_f.mean(), 27.5)
    lg_sga = _finite_or(sog_a.mean(), 27.5)
    lg_ca_f = _finite_or(sv_ca_f.mean(), 56.5)
    lg_ca_a = _finite_or(sv_ca_a.mean(), 56.5)
    lg_blk = _finite_or(blk_def.mean(), 14.8)
    lg_blk_rate = _finite_or(blk_rate.mean(), 0.264)
    lg_pen = _finite_or(pen_f.mean(), 3.5)
    lg_reb = _finite_or(reb_a.dropna().mean(), 0.121) if reb_a.notna().any() else 0.121
    lg_ev_sf60 = _finite_or(ev_sf60.mean(), 25.7)
    lg_ev_sa60 = _finite_or(ev_sa60.mean(), 25.7)
    lg_pp_sf60 = _finite_or(pp_sf60.mean(), 49.4)
    lg_pk_sa60 = _finite_or(pk_sa60.mean(), 49.4)
    lg_ev_min = _finite_or(ev_min_pg.mean(), 49.3)
    lg_pp_min = _finite_or(pp_min_pg.mean(), 4.6)
    lg_oth = _finite_or(0.5 * (oth_sf_pg.mean() + oth_sa_pg.mean()), 1.85)

    prof = pd.DataFrame(index=t_all.index)
    prof["gp"] = gp
    prof["sf_pg"] = sog_f.round(2)
    prof["sga_pg"] = sog_a.round(2)
    prof["ca_f_pg"] = ca_f.round(2)
    prof["ca_pg"] = ca_a.round(2)
    prof["sv_ca_f_pg"] = sv_ca_f.round(2)
    prof["sv_ca_a_pg"] = sv_ca_a.round(2)
    prof["sog_through_f"] = (sog_through_f * 100.0).round(1)
    prof["sog_through_a"] = (sog_through_a * 100.0).round(1)
    prof["miss_pct_a"] = (miss_a * 100.0).round(1)
    prof["blk_pg"] = blk_def.round(2)
    prof["blk_pct"] = (blk_rate * 100.0).round(1)
    prof["blk_off_pct"] = (blk_off_rate * 100.0).round(1)
    prof["pen_pg"] = pen_f.round(2)
    prof["pen_drawn_pg"] = pen_drawn.round(2)
    prof["pen_diff_pg"] = pen_diff.round(2)
    prof["ev_sf60"] = ev_sf60.round(2)
    prof["ev_sa60"] = ev_sa60.round(2)
    prof["pp_sf60"] = pp_sf60.round(2)
    prof["pk_sa60"] = pk_sa60.round(2)
    prof["ev_min_pg"] = ev_min_pg.round(2)
    prof["pp_min_pg"] = pp_min_pg.round(2)
    prof["pk_min_pg"] = pk_min_pg.round(2)
    prof["oth_sf_pg"] = oth_sf_pg.round(2)
    prof["oth_sa_pg"] = oth_sa_pg.round(2)
    prof["pk_sf_pg"] = pk_sf_pg.round(2)
    prof["pp_sa_pg"] = pp_sa_pg.round(2)
    prof["ev_sf_idx"] = (ev_sf60 / max(lg_ev_sf60, 1.0)).clip(0.78, 1.28).round(3)
    prof["ev_sa_idx"] = (ev_sa60 / max(lg_ev_sa60, 1.0)).clip(0.78, 1.22).round(3)
    prof["pp_sf_idx"] = (pp_sf60 / max(lg_pp_sf60, 1.0)).clip(0.76, 1.28).round(3)
    prof["pk_sa_idx"] = (pk_sa60 / max(lg_pk_sa60, 1.0)).clip(0.76, 1.28).round(3)
    prof["xgf_pg"] = xgf_pg.round(2)
    prof["xga_pg"] = xga_pg.round(2)
    prof["sv_xgf_pg"] = sv_xgf.round(2)
    prof["sv_xga_pg"] = sv_xga.round(2)
    prof["xg_pct"] = (0.55 * sv_xg_pct + 0.45 * xg_pct).round(4)
    prof["cf_pct"] = cf_pct.round(4)
    prof["ff_pct"] = ff_pct.round(4)
    prof["hd_pct"] = hd_pct.round(4)
    prof["pdo"] = pdo.round(3)
    prof["sh_pct"] = (sh_pct * 100.0).round(2)
    prof["tm_sv_pct"] = tm_sv_pct.round(3)
    prof["pdo_reg_g"] = (-(pdo - 1.000) * 6.5).clip(-0.24, 0.24).round(3)
    prof["opp_shoot_idx"] = (0.75 * (sog_f / lg_sf) + 0.25 * (sv_ca_f / lg_ca_f)).clip(0.78, 1.24).round(3)
    prof["supp_idx"] = (0.75 * (sog_a / lg_sga) + 0.25 * (sv_ca_a / lg_ca_a)).clip(0.78, 1.22).round(3)
    prof["block_mult"] = (1.0 - (blk_rate - lg_blk_rate) * 1.15).clip(0.90, 1.08).round(3)
    prof["whistle_mult"] = (pen_f / lg_pen).clip(0.80, 1.25).round(3)
    prof["reb_mult"] = (reb_a.fillna(lg_reb) / max(lg_reb, 0.02)).clip(0.88, 1.14).round(3)
    sga_ranks = sog_a.rank(ascending=False, method="min").fillna(16).astype(int).to_dict()
    sf_ranks = sog_f.rank(ascending=False, method="min").fillna(16).astype(int).to_dict()
    prof["sga_rank"] = [sga_ranks.get(tm, 16) for tm in prof.index]
    prof["sf_rank"] = [sf_ranks.get(tm, 16) for tm in prof.index]
    prof.attrs["lg_sga"] = lg_sga
    prof.attrs["lg_sf"] = lg_sf
    prof.attrs["lg_ev_sf60"] = lg_ev_sf60
    prof.attrs["lg_ev_sa60"] = lg_ev_sa60
    prof.attrs["lg_pp_sf60"] = lg_pp_sf60
    prof.attrs["lg_pk_sa60"] = lg_pk_sa60
    prof.attrs["lg_ev_min"] = lg_ev_min
    prof.attrs["lg_pp_min"] = lg_pp_min
    prof.attrs["lg_oth"] = lg_oth
    # Calibrate 5v5 + PP + SH + other split mean to lg_sf (keeps split_scale ~ 1.000!)
    _split_samples = [
        (float(prof.loc[tm, "ev_min_pg"]) / 60.0) * lg_ev_sf60 * (float(prof.loc[tm, "ev_sf_idx"]) ** 0.85)
        + (float(prof.loc[tm, "pp_min_pg"]) / 60.0) * lg_pp_sf60 * (float(prof.loc[tm, "pp_sf_idx"]) ** 0.70)
        + float(prof.loc[tm, "pk_sf_pg"])
        + float(prof.loc[tm, "oth_sf_pg"])
        for tm in prof.index
    ]
    _split_mu = float(np.mean(_split_samples)) if _split_samples else lg_sf
    prof.attrs["split_scale"] = clip(lg_sf / max(_split_mu, 10.0), 0.90, 1.15)
    return prof, prof["whistle_mult"].to_dict()


def compute_matchup_shot_env(
    atk_tm: str, def_tm: str, is_atk_home: bool, tm_prof: pd.DataFrame,
    ref_mult: float = 1.0, p_atk_win: float = 0.50,
    atk_rest: int = 2, def_rest: int = 2,
    atk_3in4: bool = False, def_3in4: bool = False,
    atk_off_pen: float = 0.0, def_def_pen: float = 0.0,
    total_goals: float = 6.0,
    pos_sog_mults: Optional[Dict[str, Dict[str, float]]] = None,
) -> Dict[str, Any]:
    """
    Single source of truth for expected SOG generated by `atk_tm` against `def_tm`!
    Backtested on 931 real 2026-27 full goalie starts:
      - 50/50 Hybrid of Damped Log-Ratio `(sf_idx * sga_idx)^0.85` + Exact 5v5/PP/PK/other Split
      - ZERO double-counting of `block_mult` (all team SOG/60 & SGA/g metrics are already post-block!)
      - Exact EV <-> PP minute swap from Referee Crew whistle multiplier (`ref_mult`)
      - Empirical H/A (`1.025 / 0.975`), score-state trailing push, B2B/3-in-4 fatigue,
        fresh D/F injuries, high-altitude drag at COL/UTA, & mild recent-boxscore shot trend!
    """
    lg_sga = float(tm_prof.attrs.get("lg_sga", 27.5)) if not tm_prof.empty else 27.5
    ha_mult = 1.025 if is_atk_home else 0.975
    if tm_prof.empty or atk_tm not in tm_prof.index or def_tm not in tm_prof.index:
        exp_s = round(lg_sga * ha_mult, 1)
        return {
            "exp_sog": exp_s, "base_sog": round(lg_sga, 2), "env_ratio": round(ha_mult, 3), "tier": "AVG",
            "ha_mult": ha_mult, "fat_mult": 1.0, "inj_mult": 1.0, "trend_mult": 1.0,
            "state_mult": 1.0, "alt_mult": 1.0, "ref_pp_mult": 1.0,
            "atk_sf_pg": round(lg_sga, 1), "def_sga_pg": round(lg_sga, 1), "def_sga_rank": 16,
            "atk_ev_sf60": 25.7, "def_ev_sa60": 25.7, "atk_pp_sf60": 49.4, "def_pk_sa60": 49.4,
            "def_blk_pct": 26.4, "def_miss_pct": 25.2,
        }
    ra, rd = tm_prof.loc[atk_tm], tm_prof.loc[def_tm]
    sf_idx = float(ra.get("opp_shoot_idx", 1.0))
    sga_idx = float(rd.get("supp_idx", 1.0))
    # 1) Damped Log-Ratio (all-situations, score-adjusted, zero block double-count)
    sog_dlr = lg_sga * ((sf_idx * sga_idx) ** 0.85)
    # 2) Exact 5v5 + PP/PK + SH + other rate split (symmetric 2*delta EV <-> PP/PK swap for ref whistle!)
    lg_ev_sf60 = float(tm_prof.attrs.get("lg_ev_sf60", 25.7))
    lg_pp_sf60 = float(tm_prof.attrs.get("lg_pp_sf60", 49.4))
    lg_ev_min = float(tm_prof.attrs.get("lg_ev_min", 49.3))
    lg_pp_min = float(tm_prof.attrs.get("lg_pp_min", 4.6))
    split_scale = float(tm_prof.attrs.get("split_scale", 1.0))
    ev_sf_i = float(ra.get("ev_sf_idx", sf_idx))
    ev_sa_i = float(rd.get("ev_sa_idx", sga_idx))
    pp_sf_i = float(ra.get("pp_sf_idx", 1.0))
    pk_sa_i = float(rd.get("pk_sa_idx", 1.0))
    ref_c = clip(ref_mult, 0.90, 1.12)
    pp_min_base = 0.5 * (float(ra.get("pp_min_pg", lg_pp_min)) + float(rd.get("pk_min_pg", lg_pp_min)))
    pp_min_exp = clip(pp_min_base * ref_c, 2.5, 8.0)
    pk_min_base = 0.5 * (float(ra.get("pk_min_pg", lg_pp_min)) + float(rd.get("pp_min_pg", lg_pp_min)))
    pk_min_exp = clip(pk_min_base * ref_c, 2.5, 8.0)
    ev_min_base = 0.5 * (float(ra.get("ev_min_pg", lg_ev_min)) + float(rd.get("ev_min_pg", lg_ev_min)))
    ev_min_exp = clip(ev_min_base - (pp_min_exp - pp_min_base) - (pk_min_exp - pk_min_base), 40.0, 56.0)
    sh_exp = 0.5 * (float(ra.get("pk_sf_pg", 0.72)) + float(rd.get("pp_sa_pg", 0.72)))
    oth_exp = 0.5 * (float(ra.get("oth_sf_pg", 1.85)) + float(rd.get("oth_sa_pg", 1.85)))
    sog_split = split_scale * (
        (ev_min_exp / 60.0) * lg_ev_sf60 * ((ev_sf_i * ev_sa_i) ** 0.85)
        + (pp_min_exp / 60.0) * lg_pp_sf60 * ((pp_sf_i * pk_sa_i) ** 0.70)
        + sh_exp
        + oth_exp
    )
    base_sog = 0.50 * sog_dlr + 0.50 * sog_split
    # Recent-boxscore shot-suppression trend shrunk toward the TEAM'S OWN season SGA/g (zero league-mean bias!)
    trend_mult = _recent_sga_trend(def_tm, float(rd.get("sga_pg", lg_sga)), pos_sog_mults, k=6.0)
    # Score-state trailing push (underdog shooting team pushes harder, big favorite plays safer)
    state_mult = clip(1.0 + (0.50 - float(p_atk_win)) * 0.12, 0.94, 1.07)
    # Rest / B2B / 3-in-4 fatigue: tired attackers shoot LESS, tired defenders allow MORE!
    atk_fat = 0.970 if atk_rest <= 1 else (0.985 if atk_3in4 else 1.000)
    def_fat = 1.030 if def_rest <= 1 else (1.015 if def_3in4 else 1.000)
    fat_mult = clip(atk_fat * def_fat, 0.95, 1.06)
    # Fresh injuries: missing top-4 D increases SA; missing top-6 F lowers SF
    inj_mult = clip(1.0 + float(def_def_pen) * 0.14 - float(atk_off_pen) * 0.12, 0.95, 1.05)
    # Arena elevation shot drag (consistent with NHL_ARENAS — sea-level visitors at >=4000ft arenas!)
    def_elev = NHL_ARENAS.get(def_tm, (0, 0, 0, 0))[3]
    atk_elev = NHL_ARENAS.get(atk_tm, (0, 0, 0, 0))[3]
    alt_mult = 0.975 if ((not is_atk_home) and def_elev >= 4000 and atk_elev < 2000) else (
        1.015 if (is_atk_home and atk_elev >= 4000 and def_elev < 2000) else 1.0
    )
    pace_mult = clip(1.0 + (float(total_goals) - 6.3) * 0.018, 0.97, 1.03)
    exp_sog = clip(base_sog * ha_mult * trend_mult * state_mult * fat_mult * inj_mult * alt_mult * pace_mult, 19.0, 41.0)
    env_ratio = exp_sog / max(lg_sga, 1.0)
    return {
        "exp_sog": round(exp_sog, 1),
        "base_sog": round(base_sog, 2),
        "env_ratio": round(env_ratio, 3),
        "tier": shot_env_tier(sga_idx),
        "ha_mult": round(ha_mult, 3),
        "fat_mult": round(fat_mult, 3),
        "inj_mult": round(inj_mult, 3),
        "trend_mult": round(trend_mult, 3),
        "state_mult": round(state_mult, 3),
        "alt_mult": round(alt_mult, 3),
        "ref_pp_mult": round(clip(ref_mult, 0.90, 1.12), 3),
        "atk_sf_pg": round(float(ra.get("sf_pg", lg_sga)), 1),
        "def_sga_pg": round(float(rd.get("sga_pg", lg_sga)), 1),
        "def_sga_rank": int(rd.get("sga_rank", 16)),
        "atk_ev_sf60": round(float(ra.get("ev_sf60", 25.7)), 1),
        "def_ev_sa60": round(float(rd.get("ev_sa60", 25.7)), 1),
        "atk_pp_sf60": round(float(ra.get("pp_sf60", 49.4)), 1),
        "def_pk_sa60": round(float(rd.get("pk_sa60", 49.4)), 1),
        "def_blk_pct": round(float(rd.get("blk_pct", 26.4)), 1),
        "def_miss_pct": round(float(rd.get("miss_pct_a", 25.2)), 1),
    }


# =============================================================================
# 2. RIDGE SRS + WALK-FORWARD AUTO-TUNER (--tune-nhl)
# =============================================================================
def compute_nhl_ridge_srs(
    games_list: List[Dict[str, Any]], mp_teams: pd.DataFrame,
    ridge_lambda: float = 8.0, xg_blend: float = 0.45,
) -> Tuple[Dict[str, float], float, float]:
    teams = sorted(set([g["home"] for g in games_list] + [g["away"] for g in games_list]))
    if len(teams) < 6 or len(games_list) < 20:
        return {}, 3.15, 0.22
    idx = {t: i for i, t in enumerate(teams)}
    n_t, n_g = len(teams), len(games_list)
    X = np.zeros((n_g, n_t + 1), dtype=float)
    y = np.zeros(n_g, dtype=float)
    totals = []
    max_dt = max(datetime.strptime(g["date"], "%Y-%m-%d") for g in games_list)
    w = np.zeros(n_g, dtype=float)
    for i, g in enumerate(games_list):
        X[i, idx[g["home"]]], X[i, idx[g["away"]]], X[i, n_t] = 1.0, -1.0, 1.0
        m = clip(g["home_score"] - g["away_score"], -4.0, 4.0)
        if g.get("is_ot"):
            m = 0.35 if m > 0 else -0.35
        y[i] = m
        totals.append(g["home_score"] + g["away_score"])
        age = (max_dt - datetime.strptime(g["date"], "%Y-%m-%d")).days
        w[i] = 0.5 ** (age / 45.0)
    sw = np.sqrt(w)
    Xw, yw = X * sw[:, None], y * sw
    reg = np.eye(n_t + 1) * ridge_lambda
    reg[n_t, n_t] = 1.0
    beta = np.linalg.solve(Xw.T @ Xw + reg, Xw.T @ yw)
    raw = {t: float(beta[idx[t]]) for t in teams}
    hfa = float(clip(beta[n_t], 0.10, 0.42))
    mu_r = float(np.mean(list(raw.values())))
    srs_goal = {t: v - mu_r for t, v in raw.items()}
    srs = dict(srs_goal)
    # Orthogonalize team strength toward 5v5 score/venue-adjusted xG% (avoids double-counting goalie SV%/PDO/PP!)
    if mp_teams is not None and not mp_teams.empty and "xg_pct" in mp_teams.columns and xg_blend > 0:
        for t in list(srs.keys()):
            if t in mp_teams.index:
                xg_edge = (float(mp_teams.loc[t]["xg_pct"]) - 0.50) * 6.5
                wb = clip(xg_blend, 0.0, 0.85)
                srs[t] = round((1.0 - wb) * srs_goal[t] + wb * xg_edge, 3)
    lg_gpg = float(clip(np.mean(totals) / 2.0 if totals else 3.15, 2.55, 3.60))
    return srs, round(lg_gpg, 3), round(hfa, 3)


def tune_nhl_hyperparams(target_date: str) -> Dict[str, Any]:
    """Multi-factor walk-forward tuner (optimizes ridge_lambda, hfa_scale, dc_rho + Brier/LogLoss/ECE)."""
    sched = fetch_season_schedule_summary(target_date)
    games = sched["completed_games"]
    if len(games) < 120:
        print("[NHL TUNE] Not enough completed games yet.")
        return load_tune_params()
    dates = sorted(set(g["date"] for g in games))
    eval_dates = dates[-18:]
    dc_rho = fit_dixon_coles_rho(games)
    best = None
    base_brier = None
    for lam in (8.0, 12.0, 18.0, 24.0):
        for hfa_s in (0.85, 1.00, 1.15):
            errs, briers, lls, tot_errs, probs_all, ys_all = [], [], [], [], [], []
            for dt in eval_dates:
                train = [g for g in games if g["date"] < dt]
                test = [g for g in games if g["date"] == dt]
                if len(train) < 80 or not test:
                    continue
                srs, lg_gpg, hfa = compute_nhl_ridge_srs(train, pd.DataFrame(), ridge_lambda=lam, xg_blend=0.0)
                for gm in test:
                    pred_m = (srs.get(gm["home"], 0.0) - srs.get(gm["away"], 0.0)) + hfa * hfa_s
                    act_m = gm["home_score"] - gm["away_score"]
                    errs.append(pred_m - act_m)
                    p_win = clip(1.0 / (1.0 + math.exp(-pred_m * 0.56)), 0.05, 0.95)
                    y = 1.0 if act_m > 0 else 0.0
                    probs_all.append(p_win)
                    ys_all.append(y)
                    briers.append((p_win - y) ** 2)
                    lls.append(-(y * math.log(p_win) + (1.0 - y) * math.log(1.0 - p_win)))
                    tot_errs.append((2.0 * lg_gpg) - (gm["home_score"] + gm["away_score"]))
            mae = float(np.mean(np.abs(errs)))
            rmse = float(np.sqrt(np.mean(np.square(errs))))
            brier = float(np.mean(briers))
            ll = float(np.mean(lls))
            tot_mae = float(np.mean(np.abs(tot_errs)))
            p_arr, y_arr = np.asarray(probs_all), np.asarray(ys_all)
            ece = 0.0
            for lo_b, hi_b in ((0.0, 0.35), (0.35, 0.45), (0.45, 0.55), (0.55, 0.65), (0.65, 1.0)):
                m_b = (p_arr >= lo_b) & (p_arr < hi_b)
                if np.any(m_b):
                    ece += float(np.mean(m_b)) * abs(float(np.mean(p_arr[m_b])) - float(np.mean(y_arr[m_b])))
            if lam == 8.0 and hfa_s == 1.00:
                base_brier = round(brier, 4)
            cand = {
                "ridge_lambda": lam, "hfa_scale": hfa_s, "xg_blend": 0.65,
                "dc_rho": dc_rho, "total_scale": 1.00, "n_eval": len(errs),
                "margin_mae": round(mae, 3), "margin_rmse": round(rmse, 3),
                "ml_brier": round(brier, 4), "ml_logloss": round(ll, 4),
                "ml_ece": round(ece, 4), "total_mae": round(tot_mae, 3),
                "tuned_et": datetime.now(ET_TZ).strftime("%Y-%m-%d %H:%M ET"),
            }
            if best is None or brier < best["ml_brier"]:
                best = cand
    assert best is not None
    if base_brier is not None:
        best["base_brier"] = base_brier
    with open(TUNE_PATH, "w", encoding="utf-8") as f:
        json.dump(best, f, indent=2)
    print(f"[NHL TUNE v5] Optimal lam={best['ridge_lambda']} hfa_s={best['hfa_scale']} rho={dc_rho} | n={best['n_eval']} | MAE={best['margin_mae']} | Brier={best['ml_brier']} (base {base_brier}) | LL={best['ml_logloss']} | ECE={best['ml_ece']} | TotMAE={best['total_mae']}")
    return best


# =============================================================================
# 3. LIVE FREE MARKETS: ESPN DRAFTKINGS + 6 KALSHI NHL SERIES
# =============================================================================
def _kalshi_price(m: Dict[str, Any], side: str = "yes") -> Tuple[Optional[float], Optional[float]]:
    bd, ak = m.get(f"{side}_bid_dollars"), m.get(f"{side}_ask_dollars")
    try:
        bid = float(bd) if bd is not None else (float(m.get(f"{side}_bid")) / 100.0 if m.get(f"{side}_bid") is not None else None)
    except Exception:
        bid = None
    try:
        ask = float(ak) if ak is not None else (float(m.get(f"{side}_ask")) / 100.0 if m.get(f"{side}_ask") is not None else None)
    except Exception:
        ask = None
    return bid, ask


def fetch_espn_nhl_odds(target_date: str) -> Dict[str, Dict[str, Any]]:
    out: Dict[str, Dict[str, Any]] = {}
    sb = http_get_json(f"{ESPN_NHL_API}/scoreboard?dates={target_date}", cache_name=f"espn_sb_{target_date}.json", ttl=300) or {}
    for ev in sb.get("events", []):
        comp = (ev.get("competitions") or [{}])[0]
        comps = comp.get("competitors") or []
        hc = next((c for c in comps if c.get("homeAway") == "home"), None)
        ac = next((c for c in comps if c.get("homeAway") == "away"), None)
        if not hc or not ac:
            continue
        home, away = norm_team(hc.get("team", {}).get("abbreviation")), norm_team(ac.get("team", {}).get("abbreviation"))
        od = (comp.get("odds") or [{}])[0]
        info: Dict[str, Any] = {
            "event_id": str(ev.get("id") or ""), "home": home, "away": away,
            "venue": str((comp.get("venue") or {}).get("fullName") or ""),
            "status_desc": str((ev.get("status") or {}).get("type", {}).get("shortDetail") or ""),
            "dk": {},
        }
        ml = od.get("moneyline") or {}
        if ml.get("home", {}).get("close", {}).get("odds") and ml.get("away", {}).get("close", {}).get("odds"):
            info["dk"]["ml_home"] = int(str(ml["home"]["close"]["odds"]).replace("+", ""))
            info["dk"]["ml_away"] = int(str(ml["away"]["close"]["odds"]).replace("+", ""))
        ps = od.get("pointSpread") or {}
        if ps.get("home", {}).get("close", {}).get("line") is not None:
            try:
                info["dk"]["spr_home_line"] = float(str(ps["home"]["close"]["line"]).replace("+", ""))
                info["dk"]["spr_home_odds"] = int(str(ps["home"]["close"]["odds"]).replace("+", ""))
                info["dk"]["spr_away_line"] = float(str(ps["away"]["close"]["line"]).replace("+", ""))
                info["dk"]["spr_away_odds"] = int(str(ps["away"]["close"]["odds"]).replace("+", ""))
            except Exception:
                pass
        tot = od.get("total") or {}
        if tot.get("over", {}).get("close", {}).get("line") is not None:
            try:
                info["dk"]["total_line"] = float(re.sub(r"[^0-9.]", "", str(tot["over"]["close"]["line"])))
                info["dk"]["total_over_odds"] = int(str(tot["over"]["close"]["odds"]).replace("+", ""))
                info["dk"]["total_under_odds"] = int(str(tot["under"]["close"]["odds"]).replace("+", ""))
            except Exception:
                pass
        out[f"{away}@{home}"] = info
    return out


def fetch_kalshi_nhl_markets(target_date: str) -> Dict[str, List[Dict[str, Any]]]:
    date_tag = f"{target_date[2:4]}{MONTH_ABBR[target_date[4:6]]}{target_date[6:8]}"
    res: Dict[str, List[Dict[str, Any]]] = {"ml": [], "spread": [], "total": [], "1p_ml": [], "1p_spread": [], "1p_total": []}
    for series, bucket in [
        ("KXNHLGAME", "ml"), ("KXNHLSPREAD", "spread"), ("KXNHLTOTAL", "total"),
        ("KXNHL1P", "1p_ml"), ("KXNHL1PSPREAD", "1p_spread"), ("KXNHL1PTOTAL", "1p_total"),
    ]:
        data = http_get_json(f"{KALSHI_API}?series_ticker={series}&status=open&limit=200", cache_name=f"kalshi_{series}_{target_date}.json", ttl=300) or {}
        for m in data.get("markets", []):
            tk = str(m.get("ticker") or "")
            if date_tag not in tk:
                continue
            ybid, yask = _kalshi_price(m, "yes")
            nbid, nask = _kalshi_price(m, "no")
            if yask is None or yask <= 0.01 or yask >= 0.99:
                continue
            if ybid is not None and (yask - ybid) > 0.16:
                continue
            res[bucket].append({
                "ticker": tk, "title": str(m.get("title") or ""),
                "yes_bid": ybid, "yes_ask": yask, "no_bid": nbid, "no_ask": nask,
                "vol": float(m.get("volume_fp") or m.get("volume") or 0.0),
            })
    return res


def _match_kalshi_game_code(ticker: str, away: str, home: str) -> bool:
    parts = ticker.split("-")
    if len(parts) < 2 or len(parts[1]) < 11:
        return False
    pair = parts[1][7:]
    ca = {"LAK": "LA", "NJD": "NJ", "SJS": "SJ", "TBL": "TB", "UTA": "UTA"}.get(away, away)
    ch = {"LAK": "LA", "NJD": "NJ", "SJS": "SJ", "TBL": "TB", "UTA": "UTA"}.get(home, home)
    return pair == f"{ca}{ch}" or pair == f"{away}{home}"


# =============================================================================
# 4. 10,000-TRIAL COUPLED GAME SIMULATOR & WATERFALL BUILDER
# =============================================================================
def sim_nhl_game_10k(
    exp_home_g: float, exp_away_g: float, n_sims: int = 10000, seed: int = 20261226,
    p_shares_h: Tuple[float, float, float] = (0.34, 0.35, 0.31),
    p_shares_a: Tuple[float, float, float] = (0.34, 0.35, 0.31),
    dc_rho: float = -0.09,
    en_h_rates: Tuple[float, float] = (0.52, 0.85),
    en_a_rates: Tuple[float, float] = (0.52, 0.85),
    ot_goalie_edge_h: float = 0.0,
) -> Dict[str, Any]:
    """
    NHL v5.2 Joint 10,000-trial discrete simulator calibrated to 2026-27 scoring:
      - Dixon-Coles low-score correlation adjustment tau(rho) on (0,0), (1,0), (0,1), (1,1)
      - 2026-27 pre-EN 1P/2P/3P splits (0.34/0.35/0.31) & real EN rates (~37% games)
      - Separate compressed 3-on-3 OT (66%) vs Shootout (34%) win resolution
    """
    rng = np.random.default_rng(seed)
    pace_shock = rng.lognormal(mean=0.0, sigma=0.14, size=n_sims)
    lam_h = np.clip(exp_home_g * pace_shock * 0.900, 0.7, 7.5)
    lam_a = np.clip(exp_away_g * pace_shock * 0.900, 0.7, 7.5)
    gh_reg = rng.poisson(lam_h)
    ga_reg = rng.poisson(lam_a)
    if abs(dc_rho) > 1e-4:
        low_00 = (gh_reg == 0) & (ga_reg == 0)
        low_11 = (gh_reg == 1) & (ga_reg == 1)
        low_10 = (gh_reg == 1) & (ga_reg == 0)
        low_01 = (gh_reg == 0) & (ga_reg == 1)
        if dc_rho < 0:
            p_flip_10 = clip(-dc_rho * 0.65, 0.0, 0.14)
            f10 = low_10 & (rng.random(n_sims) < p_flip_10)
            f01 = low_01 & (rng.random(n_sims) < p_flip_10)
            to_00_10 = f10 & (rng.random(n_sims) < 0.35)
            to_11_10 = f10 & (~to_00_10)
            to_00_01 = f01 & (rng.random(n_sims) < 0.35)
            to_11_01 = f01 & (~to_00_01)
            gh_reg[to_00_10] = 0
            ga_reg[to_11_10] = 1
            ga_reg[to_00_01] = 0
            gh_reg[to_11_01] = 1
        elif dc_rho > 0:
            p_flip_t = clip(dc_rho * 0.55, 0.0, 0.10)
            f00 = low_00 & (rng.random(n_sims) < p_flip_t)
            f11 = low_11 & (rng.random(n_sims) < p_flip_t)
            gh_reg[f00] += (rng.random(n_sims) < 0.5)[f00].astype(int)
            ga_reg[f00] += (gh_reg[f00] == 0).astype(int)
            sub_h = rng.random(n_sims) < 0.5
            gh_reg[f11 & sub_h] = 0
            ga_reg[f11 & (~sub_h)] = 0
    # Late-game 3-point-system tie compression: pull a fraction of 1-goal reg games into ties
    # across 0-0/1-1/2-2/3-3/4-4 so simulated OT% matches real NHL ~22-24% while preserving mean total.
    close1 = (np.abs(gh_reg - ga_reg) == 1) & (np.minimum(gh_reg, ga_reg) <= 4)
    flip_c = close1 & (rng.random(n_sims) < 0.17)
    to_lo = flip_c & (rng.random(n_sims) < 0.45)
    to_hi = flip_c & (~to_lo)
    h_lead = gh_reg > ga_reg
    gh_reg[to_lo & h_lead] -= 1
    ga_reg[to_lo & (~h_lead)] -= 1
    ga_reg[to_hi & h_lead] += 1
    gh_reg[to_hi & (~h_lead)] += 1

    sh1, sh2, _ = p_shares_h
    sa1, sa2, _ = p_shares_a
    gh_1p = rng.binomial(gh_reg, clip(sh1, 0.18, 0.42))
    ga_1p = rng.binomial(ga_reg, clip(sa1, 0.18, 0.42))
    gh_2p = rng.binomial(np.maximum(0, gh_reg - gh_1p), clip(sh2 / max(1.0 - sh1, 0.2), 0.25, 0.75))
    ga_2p = rng.binomial(np.maximum(0, ga_reg - ga_1p), clip(sa2 / max(1.0 - sa1, 0.2), 0.25, 0.75))
    gh_3p = np.maximum(0, gh_reg - gh_1p - gh_2p)
    ga_3p = np.maximum(0, ga_reg - ga_1p - ga_2p)
    diff = gh_reg - ga_reg
    en_h = ((diff == 1) & (rng.random(n_sims) < clip(en_h_rates[0], 0.35, 0.65))) | ((diff == 2) & (rng.random(n_sims) < clip(en_h_rates[1], 0.65, 1.00))) | ((diff == 3) & (rng.random(n_sims) < 0.25))
    en_a = ((diff == -1) & (rng.random(n_sims) < clip(en_a_rates[0], 0.35, 0.65))) | ((diff == -2) & (rng.random(n_sims) < clip(en_a_rates[1], 0.65, 1.00))) | ((diff == -3) & (rng.random(n_sims) < 0.25))
    gh_fin, ga_fin = gh_reg + en_h.astype(int), ga_reg + en_a.astype(int)
    en_prob_pct = round(100.0 * float(np.mean(en_h | en_a)), 1)
    pl_h_m15 = round(100.0 * float(np.mean((gh_fin - ga_fin) >= 2)), 1)
    pl_a_m15 = round(100.0 * float(np.mean((ga_fin - gh_fin) >= 2)), 1)
    tied = gh_fin == ga_fin
    p_h_reg = float(np.mean(gh_fin > ga_fin))
    p_a_reg = float(np.mean(ga_fin > gh_fin))
    p_tie_reg = float(np.mean(tied))
    if np.any(tied):
        base_r = exp_home_g / max(exp_home_g + exp_away_g, 0.5)
        p_h_ot = clip(0.50 + 0.55 * (base_r - 0.50) + ot_goalie_edge_h * 0.15, 0.42, 0.58)
        p_h_so = clip(0.50 + 0.28 * (base_r - 0.50) + ot_goalie_edge_h * 0.35, 0.44, 0.56)
        n_t = int(np.sum(tied))
        is_so = rng.random(n_t) < 0.34
        p_win_t = np.where(is_so, p_h_so, p_h_ot)
        hw = rng.random(n_t) < p_win_t
        gh_fin[tied] += hw.astype(int)
        ga_fin[tied] += (~hw).astype(int)
    keys = (ga_fin.astype(int) * 100) + gh_fin.astype(int)
    uniq, cnts = np.unique(keys, return_counts=True)
    top_idx = np.argsort(-cnts)[:5]
    exact_scores = [{"away": int(uniq[i] // 100), "home": int(uniq[i] % 100), "pct": round(100.0 * cnts[i] / n_sims, 1)} for i in top_idx]
    return {
        "home": gh_fin, "away": ga_fin, "margin": gh_fin - ga_fin,
        "total": gh_fin + ga_fin, "margin_1p": gh_1p - ga_1p,
        "total_1p": gh_1p + ga_1p, "ot_rate": np.array([p_tie_reg]),
        "p_home_reg": p_h_reg, "p_away_reg": p_a_reg, "p_tie_reg": p_tie_reg,
        "p1_avg": (round(float(np.mean(ga_1p)), 2), round(float(np.mean(gh_1p)), 2)),
        "p2_avg": (round(float(np.mean(ga_2p)), 2), round(float(np.mean(gh_2p)), 2)),
        "p3_avg": (round(float(np.mean(ga_3p)), 2), round(float(np.mean(gh_3p)), 2)),
        "exact_scores": exact_scores,
        "en_prob_pct": en_prob_pct,
        "pl_home_minus15_pct": pl_h_m15,
        "pl_away_minus15_pct": pl_a_m15,
        "fair_pl_home": fmt_american(100.0 / max(pl_h_m15, 1.0)),
        "fair_pl_away": fmt_american(100.0 / max(pl_a_m15, 1.0)),
    }


def fetch_polymarket_nhl_game_lines(slate_games: List[Dict[str, Any]], target_date: str) -> Dict[str, Dict[str, Any]]:
    """Pull FREE live Polymarket NHL game lines (ML, Puckline, Totals; 0 Odds API credits!)."""
    out: Dict[str, Dict[str, Any]] = {}
    if len(target_date) != 8:
        return out
    ds = f"{target_date[:4]}-{target_date[4:6]}-{target_date[6:]}"
    _PM_NHL_SLUG_CANDS = {
        "SJS": ("sj", "sjs"), "TBL": ("tb", "tbl"), "VGK": ("las", "vgk"),
        "LAK": ("la", "lak"), "NJD": ("nj", "njd"), "UTA": ("utah", "uta"),
        "CGY": ("cgy", "cal"), "MTL": ("mtl", "mon"),
    }
    for gm in (slate_games or []):
        away = norm_team(gm.get("away"))
        home = norm_team(gm.get("home"))
        a_cands = _PM_NHL_SLUG_CANDS.get(away, (away.lower(),))
        h_cands = _PM_NHL_SLUG_CANDS.get(home, (home.lower(),))
        ev = None
        for _ac in a_cands:
            for _hc in h_cands:
                slug = f"nhl-{_ac}-{_hc}-{ds}"
                _res = http_get_json(f"https://gamma-api.polymarket.com/events?slug={slug}", cache_name=f"pm_nhl_{target_date}_{_ac}_{_hc}.json", ttl=180)
                if _res and isinstance(_res, list) and len(_res) > 0:
                    ev = _res
                    break
            if ev:
                break
        if not ev or not isinstance(ev, list):
            continue
        ent: Dict[str, Any] = {"ml": {}, "spreads": [], "totals": []}
        for m in (ev[0].get("markets") or []):
            smt = str(m.get("sportsMarketType") or "").lower()
            if smt not in ("moneyline", "spreads", "totals"):
                continue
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
                ocs = json.loads(m["outcomes"]) if isinstance(m.get("outcomes"), str) else (m.get("outcomes") or [])
            except Exception:
                continue
            if len(ocs) != 2:
                continue
            # Executable taker asks: outcome[0] = bestAsk, outcome[1] = 1 - bestBid
            prs = [_ba_f, 1.0 - _bb_f]
            a_kw = TEAM_CITY_NAME.get(away, away).lower()
            h_kw = TEAM_CITY_NAME.get(home, home).lower()
            o0 = str(ocs[0] or "").lower()
            o1 = str(ocs[1] or "").lower()
            if smt == "moneyline":
                if (away.lower() in o0 or a_kw in o0) and not (home.lower() in o0 or h_kw in o0):
                    if 0.02 < prs[0] < 0.98:
                        ent["ml"][away] = prob_to_am(prs[0])
                    if 0.02 < prs[1] < 0.98:
                        ent["ml"][home] = prob_to_am(prs[1])
                elif (home.lower() in o0 or h_kw in o0) and not (away.lower() in o0 or a_kw in o0):
                    if 0.02 < prs[0] < 0.98:
                        ent["ml"][home] = prob_to_am(prs[0])
                    if 0.02 < prs[1] < 0.98:
                        ent["ml"][away] = prob_to_am(prs[1])
                elif (home.lower() in o1 or h_kw in o1):
                    if 0.02 < prs[0] < 0.98:
                        ent["ml"][away] = prob_to_am(prs[0])
                    if 0.02 < prs[1] < 0.98:
                        ent["ml"][home] = prob_to_am(prs[1])
            elif smt == "totals" and m.get("line") is not None:
                ov_p, un_p = (prs[0], prs[1]) if "over" in o0 else ((prs[1], prs[0]) if "under" in o0 else (prs[0], prs[1]))
                if 0.20 <= ov_p <= 0.80 and 0.20 <= un_p <= 0.80:
                    ent["totals"].append({"line": float(m["line"]), "over": prob_to_am(ov_p), "under": prob_to_am(un_p)})
            elif smt == "spreads" and m.get("line") is not None:
                ln0 = float(m["line"])
                if h_kw in o0 or home.lower() in o0:
                    t0, t1 = home, away
                elif a_kw in o0 or away.lower() in o0:
                    t0, t1 = away, home
                else:
                    continue
                if 0.20 <= prs[0] <= 0.80:
                    ent["spreads"].append({"team": t0, "line": ln0, "odds": prob_to_am(prs[0])})
                if 0.20 <= prs[1] <= 0.80:
                    ent["spreads"].append({"team": t1, "line": -ln0, "odds": prob_to_am(prs[1])})
        out[f"{away}@{home}"] = ent
    return out


def build_nhl_games_and_lines(
    sched_info: Dict[str, Any], tm_prof: pd.DataFrame, srs: Dict[str, float],
    lg_gpg: float, hfa: float, espn_odds: Dict[str, Dict[str, Any]],
    kalshi_mkts: Dict[str, List[Dict[str, Any]]],
    standings: Dict[str, Dict[str, Any]], inj_by_team: Dict[str, List[Dict[str, Any]]],
    team_vac: Dict[str, Dict[str, float]], game_ctx: Dict[int, Dict[str, Any]],
    news_list: List[Dict[str, str]], target_date: str,
    per_splits: Optional[Dict[str, Tuple[float, float, float]]] = None,
    dc_rho: float = -0.09,
    en_rates_map: Optional[Dict[str, Dict[str, float]]] = None,
    pm_nhl: Optional[Dict[str, Dict[str, Any]]] = None,
    pos_sog_mults: Optional[Dict[str, Dict[str, float]]] = None,
) -> Tuple[List[Dict[str, Any]], List[Dict[str, Any]]]:
    game_cards: List[Dict[str, Any]] = []
    rows: List[Dict[str, Any]] = []

    for gi, gm in enumerate(sched_info["slate_games"]):
        gid, home, away = int(gm["id"]), gm["home"], gm["away"]
        mu = f"{away}@{home}"
        e_info = espn_odds.get(mu, {})
        dk = e_info.get("dk", {})
        gc = game_ctx.get(gid, {})
        st_h, st_a = standings.get(home, {}), standings.get(away, {})
        vh, va = team_vac.get(home, {}), team_vac.get(away, {})

        rest_h = sched_info["team_rest_days"].get(home, 2)
        rest_a = sched_info["team_rest_days"].get(away, 2)
        dens_h = (sched_info.get("team_density") or {}).get(home, {})
        dens_a = (sched_info.get("team_density") or {}).get(away, {})
        form_h = (sched_info.get("team_form") or {}).get(home, {})
        form_a = (sched_info.get("team_form") or {}).get(away, {})
        tr_h = arena_travel_metrics(dens_h.get("prev_city", home), home)
        tr_a = arena_travel_metrics(dens_a.get("prev_city", away), home)

        # Rest + 3-in-4 / 4-in-6 schedule density
        b2b_adj = (-0.18 if rest_h <= 1 else 0.0) - (-0.18 if rest_a <= 1 else 0.0)
        dens_adj = (-0.09 if dens_h.get("3in4") else 0.0) + (-0.07 if dens_h.get("4in6") else 0.0) - (-0.09 if dens_a.get("3in4") else 0.0) - (-0.07 if dens_a.get("4in6") else 0.0)
        # Travel miles & TZ jet-lag (penalizes visiting team traveling >= 900mi or >= 2 TZ!)
        tr_adj = (0.04 if tr_a["miles"] >= 900 else 0.0) + (0.05 if tr_a["tz_shift"] >= 2 else 0.0) - (0.04 if tr_h["miles"] >= 900 else 0.0)
        # High-altitude home advantage (COL 5280 ft & UTA 4226 ft vs visiting sea-level teams)
        alt_adj = 0.0
        home_elev = NHL_ARENAS.get(home, (0, 0, 0, 0))[3]
        away_elev = NHL_ARENAS.get(away, (0, 0, 0, 0))[3]
        if home_elev >= 4000 and away_elev < 2000:
            alt_adj = 0.13 if rest_a <= 2 else 0.08

        srs_diff = srs.get(home, 0.0) - srs.get(away, 0.0)
        sp_diff = float(gc.get("st_diff_home", 0.0))
        gl_diff = float(gc.get("goalie_edge_home", 0.0))
        inj_diff = float(va.get("tot_pen", 0.0)) - float(vh.get("tot_pen", 0.0))
        motive_diff = float(st_h.get("motive_goals", 0.0)) - float(st_a.get("motive_goals", 0.0))

        # PDO luck regression + Corsi/High-Danger possession + Penalty discipline!
        pdo_adj = hd_adj = form_adj = pen_adj = 0.0
        exp_h_sog = exp_a_sog = 27.5
        senv_h: Dict[str, Any] = {}
        senv_a: Dict[str, Any] = {}
        # Starting-goalie GSAx/60 adjustment into expected game total (weak goalies raise total, elite lower it!)
        _ga_g = gc.get("goalie_away") or {}
        _gh_g = gc.get("goalie_home") or {}
        gl_tot_adj = clip(-0.30 * (float(_gh_g.get("gsax60") or 0.0) + float(_ga_g.get("gsax60") or 0.0)), -0.45, 0.55)
        if not tm_prof.empty and home in tm_prof.index and away in tm_prof.index:
            pdo_adj = float(tm_prof.loc[home].get("pdo_reg_g", 0.0)) - float(tm_prof.loc[away].get("pdo_reg_g", 0.0))
            hd_adj = (float(tm_prof.loc[home].get("hd_pct", 0.5)) - float(tm_prof.loc[away].get("hd_pct", 0.5))) * 1.4
            pen_adj = clip((float(tm_prof.loc[home].get("pen_diff_pg", 0.0)) - float(tm_prof.loc[away].get("pen_diff_pg", 0.0))) * 0.07, -0.14, 0.14)
            tot_raw = 0.5 * (
                (float(tm_prof.loc[home]["sv_xgf_pg"]) + float(tm_prof.loc[away]["sv_xga_pg"]))
                + (float(tm_prof.loc[away]["sv_xgf_pg"]) + float(tm_prof.loc[home]["sv_xga_pg"]))
            )
            exp_tot = clip(0.62 * tot_raw + 0.38 * (2.0 * lg_gpg) + gl_tot_adj + float(gc.get("st_tot_adj", 0.0)) - 0.3 * (float(vh.get("off_pen", 0)) + float(va.get("off_pen", 0))), 4.8, 7.8)
        else:
            exp_tot = clip(2.0 * lg_gpg + gl_tot_adj, 4.8, 7.8)

        # Orthogonalize HD/PDO against xG-anchored SRS (eliminates double-counting!)
        has_xg = (not tm_prof.empty and home in tm_prof.index and away in tm_prof.index and "xg_pct" in tm_prof.columns)
        hd_adj_eff = hd_adj * (0.35 if has_xg else 1.0)
        pdo_adj_eff = pdo_adj * (0.45 if has_xg else 1.0)
        form_adj = clip((form_h.get("l10_gd", 0.0) - form_a.get("l10_gd", 0.0)) * 0.04, -0.10, 0.10)
        exp_margin = clip(srs_diff + hfa + b2b_adj + dens_adj + tr_adj + alt_adj + sp_diff + gl_diff + inj_diff + motive_diff + pdo_adj_eff + hd_adj_eff + pen_adj + form_adj, -2.0, 2.0)
        exp_h = clip((exp_tot + exp_margin) / 2.0, 1.5, 5.2)
        exp_a = clip((exp_tot - exp_margin) / 2.0, 1.5, 5.2)

        p_sh_h = per_splits.get(home, (0.34, 0.35, 0.31)) if per_splits else (0.34, 0.35, 0.31)
        p_sh_a = per_splits.get(away, (0.34, 0.35, 0.31)) if per_splits else (0.34, 0.35, 0.31)
        en_h_d = (en_rates_map or {}).get(home) or {"en1": 0.52, "en2": 0.85}
        en_a_d = (en_rates_map or {}).get(away) or {"en1": 0.52, "en2": 0.85}
        ot_gl_edge = clip(gl_diff * 0.45, -0.18, 0.18)
        sims = sim_nhl_game_10k(
            exp_h, exp_a, n_sims=10000, seed=int(target_date) + gi * 31,
            p_shares_h=p_sh_h, p_shares_a=p_sh_a, dc_rho=dc_rho,
            en_h_rates=(en_h_d["en1"], en_h_d["en2"]),
            en_a_rates=(en_a_d["en1"], en_a_d["en2"]),
            ot_goalie_edge_h=ot_gl_edge,
        )
        p_h_win = float(np.mean(sims["margin"] > 0))
        ot_pct = float(sims["ot_rate"][0]) * 100.0
        if "ml_home" in dk and "ml_away" in dk:
            pmh_nv, _ = devig_shin(am_to_prob(dk["ml_home"]), am_to_prob(dk["ml_away"]))
            p_h_blend = blend_log_odds(p_h_win, pmh_nv, 0.42)
        else:
            p_h_blend = p_h_win
        p_a_blend = 1.0 - p_h_blend
        # Clean, non-double-counted expected team SOG using the exact same hybrid engine as Goalie Saves!
        _ref_m = float(gc.get("ref_mult") or 1.0)
        senv_h = compute_matchup_shot_env(
            home, away, True, tm_prof, ref_mult=_ref_m, p_atk_win=p_h_blend,
            atk_rest=rest_h, def_rest=rest_a,
            atk_3in4=bool(dens_h.get("3in4")), def_3in4=bool(dens_a.get("3in4")),
            atk_off_pen=float(vh.get("off_pen", 0.0)), def_def_pen=float(va.get("def_pen", 0.0)),
            total_goals=exp_tot, pos_sog_mults=pos_sog_mults,
        )
        senv_a = compute_matchup_shot_env(
            away, home, False, tm_prof, ref_mult=_ref_m, p_atk_win=p_a_blend,
            atk_rest=rest_a, def_rest=rest_h,
            atk_3in4=bool(dens_a.get("3in4")), def_3in4=bool(dens_h.get("3in4")),
            atk_off_pen=float(va.get("off_pen", 0.0)), def_def_pen=float(vh.get("def_pen", 0.0)),
            total_goals=exp_tot, pos_sog_mults=pos_sog_mults,
        )
        exp_h_sog = float(senv_h["exp_sog"])
        exp_a_sog = float(senv_a["exp_sog"])

        # Confidence tier based on win probability clarity + factor agreement
        conf_lbl = "HIGH" if abs(p_h_blend - 0.50) >= 0.14 else ("MED" if abs(p_h_blend - 0.50) >= 0.07 else "TOSS-UP")
        ctx_badges: List[str] = []
        if alt_adj > 0:
            ctx_badges.append(f"ALT {home_elev}ft")
        if dens_a.get("3in4"):
            ctx_badges.append(f"{away} 3-in-4")
        if dens_h.get("3in4"):
            ctx_badges.append(f"{home} 3-in-4")
        if tr_a["miles"] >= 900:
            ctx_badges.append(f"{away} {tr_a['miles']}mi")
        if tr_a["tz_shift"] >= 2:
            ctx_badges.append(f"TZ+{tr_a['tz_shift']}")
        if not tm_prof.empty and away in tm_prof.index and float(tm_prof.loc[away].get("pdo", 1.0)) >= 1.022:
            ctx_badges.append(f"{away} LUCKY PDO↓")
        elif not tm_prof.empty and away in tm_prof.index and float(tm_prof.loc[away].get("pdo", 1.0)) <= 0.978:
            ctx_badges.append(f"{away} PDO DUE↑")
        if not tm_prof.empty and home in tm_prof.index and float(tm_prof.loc[home].get("pdo", 1.0)) >= 1.022:
            ctx_badges.append(f"{home} LUCKY PDO↓")
        elif not tm_prof.empty and home in tm_prof.index and float(tm_prof.loc[home].get("pdo", 1.0)) <= 0.978:
            ctx_badges.append(f"{home} PDO DUE↑")
        ga_info = gc.get("goalie_away", {"name": "TBD", "sv_pct": 0.892, "gaa": 2.95, "gsax": 0.0, "gsax60": 0.0, "hd_sv_pct": 0.691})
        gh_info = gc.get("goalie_home", {"name": "TBD", "sv_pct": 0.892, "gaa": 2.95, "gsax": 0.0, "gsax60": 0.0, "hd_sv_pct": 0.691})
        # Goalie confirmation gate + exact goal delta if backup (.880 SV%) steps in!
        bk_delta_a = round(max(0.0, (float(ga_info.get("sv_pct", 0.892)) - 0.880) * exp_h_sog), 2)
        bk_delta_h = round(max(0.0, (float(gh_info.get("sv_pct", 0.892)) - 0.880) * exp_a_sog), 2)
        st_ga = str(ga_info.get("status") or "PROJECTED").upper()
        st_gh = str(gh_info.get("status") or "PROJECTED").upper()
        g_gate = "CONFIRMED" if ("CONFIRM" in st_ga and "CONFIRM" in st_gh) else ("B2B RISK" if ("B2B" in st_ga or "B2B" in st_gh) else "PROJECTED")
        if g_gate == "B2B RISK":
            ctx_badges.append("GOALIE B2B RISK")

        h_kw, a_kw = TEAM_CITY_NAME.get(home, home).lower(), TEAM_CITY_NAME.get(away, away).lower()
        rel_news = [n["headline"] for n in news_list if h_kw in n["headline"].lower() or a_kw in n["headline"].lower()][:3]

        waterfall = [
            {"label": "Ridge SRS + SV-Adj xG%", "val": round(srs_diff, 3)},
            {"label": "Home-Ice Advantage", "val": round(hfa, 3)},
            {"label": "Goalie SV% + GSAx/60", "val": round(gl_diff, 3)},
            {"label": "5v5 High-Danger xG%", "val": round(hd_adj_eff, 3)},
            {"label": "PDO Luck Regression", "val": round(pdo_adj_eff, 3)},
            {"label": "Special Teams (PP/PK)", "val": round(sp_diff, 3)},
            {"label": "Penalty Discipline", "val": round(pen_adj, 3)},
            {"label": "Rest / 3-in-4 / Travel", "val": round(b2b_adj + dens_adj + tr_adj + alt_adj, 3)},
            {"label": "Injuries (Fresh Only)", "val": round(inj_diff, 3)},
            {"label": "L10 Form & Bubble", "val": round(form_adj + motive_diff, 3)},
        ]

        game_card = {
            "gid": gid, "event_id": e_info.get("event_id") or str(gid),
            "game_state": str(gm.get("gameState") or "FUT").upper(),
            "matchup": mu, "away_abbr": away, "home_abbr": home,
            "time_et": gm.get("time_et", ""), "venue": gm.get("venue") or e_info.get("venue", ""),
            "exp_away": round(exp_a, 2), "exp_home": round(exp_h, 2),
            "exp_total": round(exp_h + exp_a, 2), "exp_margin": round(exp_h - exp_a, 2),
            "exp_away_sog": exp_a_sog, "exp_home_sog": exp_h_sog,
            "shot_env_away": senv_a.get("tier", "AVG"),
            "shot_env_home": senv_h.get("tier", "AVG"),
            "sga_pg_away": senv_h.get("def_sga_pg"),
            "sga_pg_home": senv_a.get("def_sga_pg"),
            "sga_rank_away": senv_h.get("def_sga_rank"),
            "sga_rank_home": senv_a.get("def_sga_rank"),
            "sf_pg_away": senv_a.get("atk_sf_pg"),
            "sf_pg_home": senv_h.get("atk_sf_pg"),
            "pk_sa60_away": senv_h.get("def_pk_sa60"),
            "pk_sa60_home": senv_a.get("def_pk_sa60"),
            "p_home_win": round(p_h_blend * 100.0, 1), "p_away_win": round(p_a_blend * 100.0, 1),
            "fair_ml_home": fmt_american(1.0 / max(p_h_blend, 0.01)),
            "fair_ml_away": fmt_american(1.0 / max(p_a_blend, 0.01)),
            "p_home_reg": round(sims["p_home_reg"] * 100.0, 1),
            "p_away_reg": round(sims["p_away_reg"] * 100.0, 1),
            "ot_pct": round(ot_pct, 1), "conf": conf_lbl, "ctx_badges": ctx_badges,
            "exact_scores": sims["exact_scores"],
            "en_prob_pct": sims.get("en_prob_pct", 0.0),
            "pl_home_minus15_pct": sims.get("pl_home_minus15_pct", 0.0),
            "pl_away_minus15_pct": sims.get("pl_away_minus15_pct", 0.0),
            "fair_pl_home": sims.get("fair_pl_home", "n/a"),
            "fair_pl_away": sims.get("fair_pl_away", "n/a"),
            "goalie_gate": g_gate, "backup_delta_away": bk_delta_a, "backup_delta_home": bk_delta_h,
            "elev_ft": home_elev,
            "periods": {"p1": sims["p1_avg"], "p2": sims["p2_avg"], "p3": sims["p3_avg"]},
            "rest_away": rest_a, "rest_home": rest_h,
            "travel_away_mi": tr_a["miles"], "tz_shift": tr_a["tz_shift"],
            "h2h": gc.get("h2h", "First meeting"),
            "refs": gc.get("refs", []),
            "pdo_away": float(tm_prof.loc[away]["pdo"]) if (not tm_prof.empty and away in tm_prof.index) else 1.0,
            "pdo_home": float(tm_prof.loc[home]["pdo"]) if (not tm_prof.empty and home in tm_prof.index) else 1.0,
            "blk_pg_away": float(tm_prof.loc[away]["blk_pg"]) if (not tm_prof.empty and away in tm_prof.index) else 14.8,
            "blk_pg_home": float(tm_prof.loc[home]["blk_pg"]) if (not tm_prof.empty and home in tm_prof.index) else 14.8,
            "blk_pct_away": float(tm_prof.loc[away]["blk_pct"]) if (not tm_prof.empty and away in tm_prof.index) else 26.5,
            "blk_pct_home": float(tm_prof.loc[home]["blk_pct"]) if (not tm_prof.empty and home in tm_prof.index) else 26.5,
            "cf_away": round(float(tm_prof.loc[away]["cf_pct"]) * 100.0, 1) if (not tm_prof.empty and away in tm_prof.index) else 50.0,
            "cf_home": round(float(tm_prof.loc[home]["cf_pct"]) * 100.0, 1) if (not tm_prof.empty and home in tm_prof.index) else 50.0,
            "special_teams": {
                "pp_away": gc.get("pp_a", 20.0), "pk_away": gc.get("pk_a", 80.0), "fo_away": gc.get("fo_a", 50.0),
                "pp_home": gc.get("pp_h", 20.0), "pk_home": gc.get("pk_h", 80.0), "fo_home": gc.get("fo_h", 50.0),
            },
            "goalie_away": gc.get("goalie_away", {"name": "TBD", "sv_pct": 0.892, "gaa": 2.95, "gsax": 0.0, "gsax60": 0.0, "hd_sv_pct": 0.691}),
            "goalie_home": gc.get("goalie_home", {"name": "TBD", "sv_pct": 0.892, "gaa": 2.95, "gsax": 0.0, "gsax60": 0.0, "hd_sv_pct": 0.691}),
            "standings_away": st_a, "standings_home": st_h,
            "form_away": form_a, "form_home": form_h,
            "inj_away": inj_by_team.get(away, []), "inj_home": inj_by_team.get(home, []),
            "waterfall": waterfall, "news": rel_news,
        }
        game_cards.append(game_card)

        # Skip pregame-model betting rows for LIVE / FINAL / OFF games (avoids comparing pregame sim vs live Kalshi odds!)
        if game_card["game_state"] in ("LIVE", "CRIT", "FINAL", "OFF"):
            continue

        def _base_row(mkt: str, pk: str, odds: float, vn: str, proj_d: str, wp: float, edge: float, books: Dict[str, str]) -> Dict[str, Any]:
            # Hard No-Longshot, Heavy-Juice & Grade-B accuracy floor
            if wp < 52.0 or float(odds) < -260:
                grade = "PASS"
            elif edge >= 9.5 and len(books) < 2:
                grade = "CHK"
            elif edge >= 5.0 and wp >= 53.0:
                grade = "A"
            elif edge >= 4.0 and wp >= 52.5:
                grade = "B"
            else:
                grade = "PASS"
            return {
                "gid": gid, "event_id": game_card["event_id"], "matchup": mu,
                "away_abbr": away, "home_abbr": home, "market": mkt, "pick": pk,
                "odds": int(round(odds)), "best_venue": vn, "proj_disp": proj_d,
                "win_prob_pct": round(wp, 1), "imp_prob_pct": round(am_to_prob(odds) * 100.0, 1),
                "raw_win_prob": round(wp / 100.0, 4),
                "pooled_win_prob": round(wp / 100.0, 4), "mkt_prob_devig": round(am_to_prob(odds), 4),
                "robust_ev_pct": round(clip(wp, 5.0, 95.0), 1), "edge_pct": round(edge, 1),
                "grade": grade, "ot_pct": round(ot_pct, 1),
                "rest_tag": f"{away} {rest_a}d / {home} {rest_h}d",
                "h2h": gc.get("h2h", ""), "books": books,
            }

        # 1) Full-game ML (DK + Kalshi + Polymarket — Polymarket preferred on ties!)
        pm_g = (pm_nhl or {}).get(mu) or {}
        books_ml: Dict[str, str] = {}
        bh_am = ba_am = None
        bh_vn = ba_vn = ""
        if "ml_home" in dk:
            books_ml["DK"] = f"{away} {fmt_am(dk['ml_away'])} / {home} {fmt_am(dk['ml_home'])}"
            bh_am, bh_vn, ba_am, ba_vn = float(dk["ml_home"]), "DK", float(dk["ml_away"]), "DK"
        for pm_tm, pm_am in (pm_g.get("ml") or {}).items():
            if pm_tm == home:
                books_ml["PM_H"] = fmt_am(pm_am)
                if bh_am is None or am_to_prob(pm_am) <= am_to_prob(bh_am):
                    bh_am, bh_vn = float(pm_am), "Polymarket"
            elif pm_tm == away:
                books_ml["PM_A"] = fmt_am(pm_am)
                if ba_am is None or am_to_prob(pm_am) <= am_to_prob(ba_am):
                    ba_am, ba_vn = float(pm_am), "Polymarket"
        for nv_tm, nv_am in (pm_g.get("nv_ml") or {}).items():
            if nv_tm == home:
                books_ml["NV_H"] = fmt_am(nv_am)
                if bh_am is None or am_to_prob(nv_am) < am_to_prob(bh_am) or (abs(am_to_prob(nv_am) - am_to_prob(bh_am)) < 1e-4 and bh_vn != "Polymarket"):
                    bh_am, bh_vn = float(nv_am), "Novig"
            elif nv_tm == away:
                books_ml["NV_A"] = fmt_am(nv_am)
                if ba_am is None or am_to_prob(nv_am) < am_to_prob(ba_am) or (abs(am_to_prob(nv_am) - am_to_prob(ba_am)) < 1e-4 and ba_vn != "Polymarket"):
                    ba_am, ba_vn = float(nv_am), "Novig"

        def _kalshi_fee_p(ask_p: float) -> float:
            # Kalshi taker fee ≈ 0.07 * P * (1 - P) per contract
            p = clip(float(ask_p), 0.01, 0.99)
            return clip(p + 0.07 * p * (1.0 - p), 0.01, 0.99)

        for km in kalshi_mkts["ml"]:
            if not _match_kalshi_game_code(km["ticker"], away, home):
                continue
            canon = KALSHI_TO_CANON.get(km["ticker"].split("-")[-1], norm_team(km["ticker"].split("-")[-1]))
            kam = prob_to_am(_kalshi_fee_p(km["yes_ask"]))
            if canon == home:
                books_ml["K_H"] = fmt_am(kam)
                if bh_am is None or am_to_prob(kam) < am_to_prob(bh_am):
                    bh_am, bh_vn = float(kam), "Kalshi"
            elif canon == away:
                books_ml["K_A"] = fmt_am(kam)
                if ba_am is None or am_to_prob(kam) < am_to_prob(ba_am):
                    ba_am, ba_vn = float(kam), "Kalshi"
        if bh_am is not None or ba_am is not None:
            eh = (p_h_blend - am_to_prob(bh_am)) * 100.0 if bh_am is not None else -99.0
            ea = (p_a_blend - am_to_prob(ba_am)) * 100.0 if ba_am is not None else -99.0
            if eh >= ea and bh_am is not None:
                b_pick: Dict[str, str] = {}
                if "PM_H" in books_ml:
                    b_pick["Polymarket"] = books_ml["PM_H"]
                if "NV_H" in books_ml:
                    b_pick["Novig"] = books_ml["NV_H"]
                if "ml_home" in dk:
                    b_pick["DraftKings"] = fmt_am(dk["ml_home"])
                if "K_H" in books_ml:
                    b_pick["Kalshi"] = books_ml["K_H"]
                rows.append(_base_row("ML", f"{home} ML", bh_am, bh_vn, f"{away} {exp_a:.2f} - {home} {exp_h:.2f}", p_h_blend * 100, eh, b_pick))
            elif ba_am is not None:
                b_pick = {}
                if "PM_A" in books_ml:
                    b_pick["Polymarket"] = books_ml["PM_A"]
                if "NV_A" in books_ml:
                    b_pick["Novig"] = books_ml["NV_A"]
                if "ml_away" in dk:
                    b_pick["DraftKings"] = fmt_am(dk["ml_away"])
                if "K_A" in books_ml:
                    b_pick["Kalshi"] = books_ml["K_A"]
                rows.append(_base_row("ML", f"{away} ML", ba_am, ba_vn, f"{away} {exp_a:.2f} - {home} {exp_h:.2f}", p_a_blend * 100, ea, b_pick))

        # 2) Puckline (-1.5/+1.5) DK + Polymarket + Novig + Kalshi (single-book Shin devig; Polymarket > Novig on ties!)
        _puckline_emitted = False
        if "spr_home_line" in dk:
            sh_l = float(dk["spr_home_line"])
            dv_sh_o, dv_sa_o = float(dk["spr_home_odds"]), float(dk["spr_away_odds"])
            sh_o, sa_o = dv_sh_o, dv_sa_o
            sh_vn = sa_vn = "DK"
            b_sp = {"DK": f"{home} {sh_l:+.1f} ({fmt_am(sh_o)}) / {away} {-sh_l:+.1f} ({fmt_am(sa_o)})"}
            for ps in (pm_g.get("spreads") or []):
                if ps["team"] == home and abs(ps["line"] - sh_l) < 0.05:
                    if "Polymarket_H" not in b_sp or am_to_prob(ps["odds"]) < am_to_prob(float(b_sp["Polymarket_H"].replace("+", ""))):
                        b_sp["Polymarket_H"] = fmt_am(ps["odds"])
                    if am_to_prob(ps["odds"]) < am_to_prob(sh_o) - 1e-4:
                        sh_o, sh_vn = float(ps["odds"]), "Polymarket"
                elif ps["team"] == away and abs(ps["line"] + sh_l) < 0.05:
                    if "Polymarket_A" not in b_sp or am_to_prob(ps["odds"]) < am_to_prob(float(b_sp["Polymarket_A"].replace("+", ""))):
                        b_sp["Polymarket_A"] = fmt_am(ps["odds"])
                    if am_to_prob(ps["odds"]) < am_to_prob(sa_o) - 1e-4:
                        sa_o, sa_vn = float(ps["odds"]), "Polymarket"
            for ns in (pm_g.get("nv_spreads") or []):
                if ns["team"] == home and abs(ns["line"] - sh_l) < 0.05:
                    if "Novig_H" not in b_sp or am_to_prob(ns["odds"]) < am_to_prob(float(b_sp["Novig_H"].replace("+", ""))):
                        b_sp["Novig_H"] = fmt_am(ns["odds"])
                    if am_to_prob(ns["odds"]) < am_to_prob(sh_o) or (abs(am_to_prob(ns["odds"]) - am_to_prob(sh_o)) < 1e-4 and sh_vn != "Polymarket"):
                        sh_o, sh_vn = float(ns["odds"]), "Novig"
                elif ns["team"] == away and abs(ns["line"] + sh_l) < 0.05:
                    if "Novig_A" not in b_sp or am_to_prob(ns["odds"]) < am_to_prob(float(b_sp["Novig_A"].replace("+", ""))):
                        b_sp["Novig_A"] = fmt_am(ns["odds"])
                    if am_to_prob(ns["odds"]) < am_to_prob(sa_o) or (abs(am_to_prob(ns["odds"]) - am_to_prob(sa_o)) < 1e-4 and sa_vn != "Polymarket"):
                        sa_o, sa_vn = float(ns["odds"]), "Novig"
            # Merge matching Kalshi 1.5 puckline directly into b_sp so no duplicate PUCKLINE row is emitted!
            for km in kalshi_mkts["spread"]:
                if not _match_kalshi_game_code(km["ticker"], away, home):
                    continue
                ms = re.search(r"wins by over\s+([0-9]+(?:\.[0-9]+)?)", km["title"], re.I)
                if not ms or abs(float(ms.group(1)) - abs(sh_l)) > 0.05:
                    continue
                tok = km["ticker"].split("-")[-1]
                suf = KALSHI_TO_CANON.get(re.sub(r"[0-9.]+$", "", tok), norm_team(re.sub(r"[0-9.]+$", "", tok)))
                if suf not in (home, away):
                    continue
                ko_k = float(prob_to_am(_kalshi_fee_p(km["yes_ask"])))
                ku_k = float(prob_to_am(_kalshi_fee_p(km["no_ask"]))) if km.get("no_ask") else None
                if suf == home and abs(sh_l + 1.5) < 0.05:
                    if "Kalshi_H" not in b_sp or am_to_prob(ko_k) < am_to_prob(float(b_sp["Kalshi_H"].replace("+", ""))):
                        b_sp["Kalshi_H"] = fmt_am(ko_k)
                    if am_to_prob(ko_k) < am_to_prob(sh_o):
                        sh_o, sh_vn = ko_k, "Kalshi"
                    if ku_k is not None:
                        if "Kalshi_A" not in b_sp or am_to_prob(ku_k) < am_to_prob(float(b_sp["Kalshi_A"].replace("+", ""))):
                            b_sp["Kalshi_A"] = fmt_am(ku_k)
                        if am_to_prob(ku_k) < am_to_prob(sa_o):
                            sa_o, sa_vn = ku_k, "Kalshi"
                elif suf == away and abs(sh_l - 1.5) < 0.05:
                    if "Kalshi_A" not in b_sp or am_to_prob(ko_k) < am_to_prob(float(b_sp["Kalshi_A"].replace("+", ""))):
                        b_sp["Kalshi_A"] = fmt_am(ko_k)
                    if am_to_prob(ko_k) < am_to_prob(sa_o):
                        sa_o, sa_vn = ko_k, "Kalshi"
                    if ku_k is not None:
                        if "Kalshi_H" not in b_sp or am_to_prob(ku_k) < am_to_prob(float(b_sp["Kalshi_H"].replace("+", ""))):
                            b_sp["Kalshi_H"] = fmt_am(ku_k)
                        if am_to_prob(ku_k) < am_to_prob(sh_o):
                            sh_o, sh_vn = ku_k, "Kalshi"
            # Devig on the coherent single-book DK pair (never cross-book synthetic odds!)
            p_hmkt, _ = devig_shin(am_to_prob(dv_sh_o), am_to_prob(dv_sa_o))
            p_hc = blend_log_odds(float(np.mean((sims["margin"] + sh_l) > 0)), p_hmkt, 0.35)
            p_ac = 1.0 - p_hc
            eh, ea = (p_hc - am_to_prob(sh_o)) * 100.0, (p_ac - am_to_prob(sa_o)) * 100.0
            if eh >= ea:
                rows.append(_base_row("PUCKLINE", f"{home} {sh_l:+.1f}", sh_o, sh_vn, f"Proj {home} {exp_h - exp_a:+.2f}", p_hc * 100, eh, b_sp))
            else:
                rows.append(_base_row("PUCKLINE", f"{away} {-sh_l:+.1f}", sa_o, sa_vn, f"Proj {home} {exp_h - exp_a:+.2f}", p_ac * 100, ea, b_sp))
            _puckline_emitted = True

        # 3) Full-Game Total (DK + Kalshi + Polymarket + Novig — single-book Shin devig; Polymarket > Novig on ties!)
        t_line = dk.get("total_line")
        dv_tot_pair = (float(dk["total_over_odds"]), float(dk["total_under_odds"])) if (t_line is not None and dk.get("total_over_odds") is not None and dk.get("total_under_odds") is not None) else None
        ov_o, un_o, ov_vn, un_vn = dk.get("total_over_odds"), dk.get("total_under_odds"), "DK", "DK"
        b_tot: Dict[str, str] = {}
        if t_line is not None:
            b_tot["DK"] = f"O/U {t_line:g} ({fmt_am(ov_o)}/{fmt_am(un_o)})"
        for pt in (pm_g.get("totals") or []):
            if t_line is None and abs(pt["line"] - exp_tot) <= 0.75:
                t_line = pt["line"]
            if t_line is not None and abs(pt["line"] - t_line) < 0.01:
                if dv_tot_pair is None:
                    dv_tot_pair = (float(pt["over"]), float(pt["under"]))
                b_tot["Polymarket"] = f"O {fmt_am(pt['over'])} / U {fmt_am(pt['under'])}"
                if ov_o is None or am_to_prob(pt["over"]) < am_to_prob(ov_o) - 1e-4:
                    ov_o, ov_vn = float(pt["over"]), "Polymarket"
                if un_o is None or am_to_prob(pt["under"]) < am_to_prob(un_o) - 1e-4:
                    un_o, un_vn = float(pt["under"]), "Polymarket"
        for nt in (pm_g.get("nv_totals") or []):
            if t_line is None and abs(nt["line"] - exp_tot) <= 0.75:
                t_line = nt["line"]
            if t_line is not None and abs(nt["line"] - t_line) < 0.01:
                if dv_tot_pair is None:
                    dv_tot_pair = (float(nt["over"]), float(nt["under"]))
                b_tot["Novig"] = f"O {fmt_am(nt['over'])} / U {fmt_am(nt['under'])}"
                if ov_o is None or am_to_prob(nt["over"]) < am_to_prob(ov_o) or (abs(am_to_prob(nt["over"]) - am_to_prob(ov_o)) < 1e-4 and ov_vn != "Polymarket"):
                    ov_o, ov_vn = float(nt["over"]), "Novig"
                if un_o is None or am_to_prob(nt["under"]) < am_to_prob(un_o) or (abs(am_to_prob(nt["under"]) - am_to_prob(un_o)) < 1e-4 and un_vn != "Polymarket"):
                    un_o, un_vn = float(nt["under"]), "Novig"
        for km in kalshi_mkts["total"]:
            if not _match_kalshi_game_code(km["ticker"], away, home):
                continue
            ms = re.search(r"Over\s+([0-9]+(?:\.[0-9]+)?)", km["title"], re.I)
            if not ms:
                continue
            kl = float(ms.group(1))
            if t_line is None and abs(kl - exp_tot) <= 0.75:
                t_line = kl
            if t_line is not None and abs(kl - t_line) < 0.01:
                ko = prob_to_am(_kalshi_fee_p(km["yes_ask"]))
                ku = prob_to_am(_kalshi_fee_p(km["no_ask"])) if km["no_ask"] else None
                if dv_tot_pair is None and ku is not None:
                    dv_tot_pair = (float(ko), float(ku))
                b_tot["Kalshi"] = f"O {fmt_am(ko)}" + (f" / U {fmt_am(ku)}" if ku else "")
                if ov_o is None or am_to_prob(ko) < am_to_prob(ov_o):
                    ov_o, ov_vn = ko, "Kalshi"
                if ku is not None and (un_o is None or am_to_prob(ku) < am_to_prob(un_o)):
                    un_o, un_vn = ku, "Kalshi"
        if t_line is not None and ov_o is not None and un_o is not None:
            p_ov = float(np.mean(sims["total"] > t_line))
            p_pu = float(np.mean(sims["total"] == t_line))
            non_p = max(1.0 - p_pu, 1e-4)
            _dv_o_am, _dv_u_am = dv_tot_pair if dv_tot_pair is not None else (ov_o, un_o)
            p_ov_m, _ = devig_shin(am_to_prob(_dv_o_am), am_to_prob(_dv_u_am))
            p_ov_nopush = clip(p_ov / non_p, 1e-4, 1.0 - 1e-4)
            p_ov_c = blend_log_odds(p_ov_nopush, p_ov_m, 0.30)
            p_un_c = 1.0 - p_ov_c
            p_ov_e, p_un_e = p_ov_c * non_p, p_un_c * non_p
            eo = (p_ov_e - am_to_prob(ov_o) * non_p) * 100.0
            eu = (p_un_e - am_to_prob(un_o) * non_p) * 100.0
            if eo >= eu:
                rows.append(_base_row("TOTAL", f"Over {t_line:g}", ov_o, ov_vn, f"{exp_h + exp_a:.2f} goals", p_ov_e * 100, eo, b_tot))
            else:
                rows.append(_base_row("TOTAL", f"Under {t_line:g}", un_o, un_vn, f"{exp_h + exp_a:.2f} goals", p_un_e * 100, eu, b_tot))

        # 4) Kalshi Puckline Spread (1.5), 1P ML, 1P Spread (fee-adjusted!)
        # 1P_TOT (1st-period Over/Under) disabled per user request (high variance, single-book Kalshi, 0-2 on 12/28).
        # Grading logic for 1P_TOT remains in grade_nhl_history() so historical records stay intact.

        for km in ([] if _puckline_emitted else kalshi_mkts["spread"]):
            if not _match_kalshi_game_code(km["ticker"], away, home):
                continue
            ms = re.search(r"wins by over\s+([0-9]+(?:\.[0-9]+)?)", km["title"], re.I)
            if not ms:
                continue
            thr = float(ms.group(1))
            if abs(thr - 1.5) > 0.01:
                continue
            tok = km["ticker"].split("-")[-1]
            suf = KALSHI_TO_CANON.get(re.sub(r"[0-9.]+$", "", tok), norm_team(re.sub(r"[0-9.]+$", "", tok)))
            if suf not in (home, away):
                continue
            ko_s = prob_to_am(_kalshi_fee_p(km["yes_ask"]))
            p_raw_s = float(np.mean(sims["margin"] > thr)) if suf == home else float(np.mean(sims["margin"] < -thr))
            if km.get("no_ask"):
                ku_s = prob_to_am(_kalshi_fee_p(km["no_ask"]))
                pm_s, _ = devig_shin(am_to_prob(ko_s), am_to_prob(ku_s))
                p_e_s = blend_log_odds(p_raw_s, pm_s, 0.35)
                p_no_s = 1.0 - p_e_s
                es_yes = (p_e_s - am_to_prob(ko_s)) * 100.0
                es_no = (p_no_s - am_to_prob(ku_s)) * 100.0
                opp_s = away if suf == home else home
                if es_yes >= es_no and es_yes >= 4.0 and p_e_s * 100 >= 52.0:
                    rows.append(_base_row("PUCKLINE", f"{suf} -{thr:g}", ko_s, "Kalshi", f"Proj {home} {exp_h - exp_a:+.2f}", p_e_s * 100, es_yes, {"Kalshi": fmt_am(ko_s)}))
                elif es_no > es_yes and es_no >= 4.0 and p_no_s * 100 >= 52.0:
                    rows.append(_base_row("PUCKLINE", f"{opp_s} +{thr:g}", ku_s, "Kalshi", f"Proj {home} {exp_h - exp_a:+.2f}", p_no_s * 100, es_no, {"Kalshi": fmt_am(ku_s)}))

        for km in kalshi_mkts["1p_ml"]:
            if not _match_kalshi_game_code(km["ticker"], away, home):
                continue
            suf = KALSHI_TO_CANON.get(km["ticker"].split("-")[-1], norm_team(km["ticker"].split("-")[-1]))
            if suf not in (home, away):
                continue
            ko_1m = prob_to_am(_kalshi_fee_p(km["yes_ask"]))
            p_raw_1m = float(np.mean(sims["margin_1p"] > 0)) if suf == home else float(np.mean(sims["margin_1p"] < 0))
            if km.get("no_ask"):
                ku_1m = prob_to_am(_kalshi_fee_p(km["no_ask"]))
                pm_1m, _ = devig_shin(am_to_prob(ko_1m), am_to_prob(ku_1m))
                p_e_1m = blend_log_odds(p_raw_1m, pm_1m, 0.35)
                e1m = (p_e_1m - am_to_prob(ko_1m)) * 100.0
                if e1m >= 4.0 and p_e_1m * 100 >= 52.0:
                    rows.append(_base_row("1P_ML", f"{suf} 1P ML", ko_1m, "Kalshi", f"1P {float(np.mean(sims['margin_1p'])):+.2f}", p_e_1m * 100, e1m, {"Kalshi": fmt_am(ko_1m)}))

        for km in kalshi_mkts["1p_spread"]:
            if not _match_kalshi_game_code(km["ticker"], away, home):
                continue
            ms = re.search(r"wins.*?by over\s+([0-9]+(?:\.[0-9]+)?)", km["title"], re.I)
            if not ms:
                continue
            thr1 = float(ms.group(1))
            tok = km["ticker"].split("-")[-1]
            suf = KALSHI_TO_CANON.get(re.sub(r"[0-9.]+$", "", tok), norm_team(re.sub(r"[0-9.]+$", "", tok)))
            if suf not in (home, away):
                continue
            ko_1s = prob_to_am(_kalshi_fee_p(km["yes_ask"]))
            p_raw_1s = float(np.mean(sims["margin_1p"] > thr1)) if suf == home else float(np.mean(sims["margin_1p"] < -thr1))
            if km.get("no_ask"):
                ku_1s = prob_to_am(_kalshi_fee_p(km["no_ask"]))
                pm_1s, _ = devig_shin(am_to_prob(ko_1s), am_to_prob(ku_1s))
                p_e_1s = blend_log_odds(p_raw_1s, pm_1s, 0.35)
                p_no_1s = 1.0 - p_e_1s
                e1s = (p_e_1s - am_to_prob(ko_1s)) * 100.0
                e1s_no = (p_no_1s - am_to_prob(ku_1s)) * 100.0
                opp_1s = away if suf == home else home
                if e1s >= e1s_no and e1s >= 4.0 and p_e_1s * 100 >= 52.0:
                    rows.append(_base_row("1P_SPR", f"{suf} 1P -{thr1:g}", ko_1s, "Kalshi", f"1P {float(np.mean(sims['margin_1p'])):+.2f}", p_e_1s * 100, e1s, {"Kalshi": fmt_am(ko_1s)}))
                elif e1s_no > e1s and e1s_no >= 4.0 and p_no_1s * 100 >= 52.0:
                    rows.append(_base_row("1P_SPR", f"{opp_1s} 1P +{thr1:g}", ku_1s, "Kalshi", f"1P {float(np.mean(sims['margin_1p'])):+.2f}", p_no_1s * 100, e1s_no, {"Kalshi": fmt_am(ku_1s)}))

    rows.sort(key=lambda r: (0 if r["grade"] == "A" else (1 if r["grade"] == "B" else 2), -r["edge_pct"]))
    return game_cards, rows


# =============================================================================
# 5. PLAYER ID RESOLUTION, GAME LOGS & MONEYPUCK SPLITS
# =============================================================================
def _skel(s: str) -> str:
    """Consonant skeleton for matching MoneyPuck names that strip accents (e.g. Lekkerimki <-> Lekkerimaki)."""
    return re.sub(r"[aeiouy\s]", "", norm_name(s))


def _lookup_skater(sk_idx: Dict[str, Dict[str, Any]], key: str, team: str, pos_hint: str = "") -> Optional[Dict[str, Any]]:
    tm = norm_team(team)
    ph = str(pos_hint or "").upper()[:1]
    if ph in ("F", "D"):
        prof_p = sk_idx.get(f"{key}|{tm}|{ph}")
        if prof_p:
            return prof_p
    prof = sk_idx.get(f"{key}|{tm}") or sk_idx.get(key)
    if prof:
        return prof
    sk = _skel(key)
    if len(sk) < 6:
        return None
    for k_idx, rec in sk_idx.items():
        if k_idx.count("|") != 1:
            continue
        r_key, r_tm = k_idx.split("|", 1)
        if r_tm == tm and _skel(r_key) == sk:
            return rec
    for k_idx, rec in sk_idx.items():
        if k_idx.count("|") == 1:
            r_key = k_idx.split("|", 1)[0]
            if _skel(r_key) == sk:
                return rec
    return None


def build_mp_lookup(mp_skaters: Optional[pd.DataFrame], mp_goalies: Optional[pd.DataFrame]) -> Tuple[Dict[str, Dict[str, Any]], Dict[str, Dict[str, Any]]]:
    sk_idx: Dict[str, Dict[str, Any]] = {}
    if mp_skaters is not None and not mp_skaters.empty:
        for pid, grp in mp_skaters.groupby("playerid"):
            all_r = grp[grp["situation"] == "all"]
            if all_r.empty:
                continue
            ra = all_r.iloc[0]
            name, key, team = str(ra.get("name") or ""), norm_name(ra.get("name")), norm_team(ra.get("team"))
            pos_raw = str(ra.get("position") or "F").upper()
            pos = "D" if pos_raw == "D" else "F"
            gp = max(float(ra.get("games_played") or 1.0), 1.0)
            tot_min = float(ra.get("icetime") or 0.0) / 60.0

            def _sit(sit: str) -> Tuple[float, float, float]:
                sr = grp[grp["situation"] == sit]
                if sr.empty:
                    return 0.0, 0.0, 0.0
                r0 = sr.iloc[0]
                return float(r0.get("icetime") or 0.0) / 60.0, float(r0.get("i_f_shotsongoal") or 0.0), float(r0.get("i_f_shotattempts") or 0.0)

            m_ev, sog_ev, icf_ev = _sit("5on5")
            m_pp, sog_pp, icf_pp = _sit("5on4")
            m_pk, sog_pk, _ = _sit("4on5")
            hd_sh = float(ra.get("i_f_highdangershots") or 0.0)
            md_sh = float(ra.get("i_f_mediumdangershots") or 0.0)
            ld_sh = float(ra.get("i_f_lowdangershots") or 0.0)
            zone_tot = hd_sh + md_sh + ld_sh
            hd_share = (hd_sh / zone_tot) if zone_tot >= 10.0 else (0.04 if pos == "D" else 0.076)
            ld_share = (ld_sh / zone_tot) if zone_tot >= 10.0 else (0.76 if pos == "D" else 0.567)
            shot_profile = "SLOT" if (pos == "F" and hd_share >= 0.100) else ("PERIM" if (pos == "D" or ld_share >= 0.630) else "BAL")
            all_icf = float(ra.get("i_f_shotattempts") or 0.0)
            sa_icf = float(ra.get("i_f_scoreadjustedshotsattempts") or all_icf)
            sa_ratio = clip(sa_icf / max(all_icf, 1.0), 0.90, 1.12) if all_icf >= 15.0 else 1.0
            sog_tot_all = float(ra.get("i_f_shotsongoal") or 0.0)
            sog_acc_all = (sog_tot_all / all_icf) if all_icf >= 20.0 else (0.45 if pos == "D" else 0.55)
            xreb_pg = float(ra.get("i_f_xrebounds") or 0.0) / gp
            rec = {
                "pid": int(pid), "name": name, "key": key, "team": team,
                "pos": pos, "pos_raw": pos_raw, "gp": int(gp),
                "toi_pg": tot_min / gp, "ev_toi_pg": m_ev / gp, "pp_toi_pg": m_pp / gp, "pk_toi_pg": m_pk / gp,
                "sog_pg": sog_tot_all / gp,
                "xg_pg": float(ra.get("i_f_xgoals") or 0.0) / gp,
                "goals_pg": float(ra.get("i_f_goals") or 0.0) / gp,
                "assists_pg": (float(ra.get("i_f_primaryassists") or 0.0) + float(ra.get("i_f_secondaryassists") or 0.0)) / gp,
                "pts_pg": float(ra.get("i_f_points") or 0.0) / gp,
                "ev_min_tot": m_ev, "ev_sog_tot": sog_ev, "ev_icf_tot": icf_ev,
                "pp_min_tot": m_pp, "pp_sog_tot": sog_pp, "pp_icf_tot": icf_pp, "pk_sog_tot": sog_pk,
                "hd_share": round(hd_share, 3), "ld_share": round(ld_share, 3),
                "shot_profile": shot_profile, "sa_ratio": round(sa_ratio, 3),
                "sog_acc": round(sog_acc_all, 3), "xreb_pg": round(xreb_pg, 2),
            }
            # Store position-disambiguated key (handles same-name same-team like Elias Pettersson VAN C vs D!)
            sk_idx[f"{key}|{team}|{pos}"] = rec
            prev_tm = sk_idx.get(f"{key}|{team}")
            # On same-name same-team collision, default to the higher-volume shot/TOI skater (star forward over depth D!)
            if prev_tm is None or (rec["sog_pg"] > prev_tm["sog_pg"] + 0.15) or (abs(rec["sog_pg"] - prev_tm["sog_pg"]) <= 0.15 and rec["toi_pg"] > prev_tm["toi_pg"]):
                sk_idx[f"{key}|{team}"] = rec
            prev_gl = sk_idx.get(key)
            if prev_gl is None or (rec["gp"] >= 10 and (prev_gl["gp"] < 10 or rec["sog_pg"] > prev_gl["sog_pg"] + 0.25)) or (prev_gl["gp"] < 10 and rec["gp"] > prev_gl["gp"]):
                sk_idx[key] = rec

    gl_idx: Dict[str, Dict[str, Any]] = {}
    if mp_goalies is not None and not mp_goalies.empty:
        ga = mp_goalies[mp_goalies["situation"] == "all"].drop_duplicates("playerid")
        for _, r in ga.iterrows():
            pid, name, key, team = int(r.get("playerid")), str(r.get("name") or ""), norm_name(r.get("name")), norm_team(r.get("team"))
            sa = float(r.get("ongoal") or 0.0)
            goals_ag = float(r.get("goals") or 0.0)
            saves = max(0.0, sa - goals_ag)
            xg = float(r.get("xgoals") or 0.0)
            icetime_hr = max(float(r.get("icetime") or 0.0) / 3600.0, 0.25)
            hd_sh = float(r.get("highdangershots") or 0.0)
            hd_ga = float(r.get("highdangergoals") or 0.0)
            reb = float(r.get("rebounds") or 0.0)
            rec = {
                "pid": pid, "name": name, "key": key, "team": team,
                "gp": int(float(r.get("games_played") or 0)), "sa": sa, "ga": goals_ag,
                "saves": saves, "sv_pct": (saves / sa) if sa > 0 else 0.892,
                "gsax": round(xg - goals_ag, 2),
                "gsax60": round((xg - goals_ag) / icetime_hr, 2),
                "hd_sv_pct": round(1.0 - (hd_ga / hd_sh), 3) if hd_sh >= 10 else 0.691,
                "reb_pct": round(100.0 * reb / sa, 1) if sa > 0 else 12.1,
            }
            gl_idx[f"{key}|{team}"] = rec
            if key not in gl_idx or rec["sa"] > gl_idx[key]["sa"]:
                gl_idx[key] = rec
    return sk_idx, gl_idx


def fetch_player_gamelog(pid: int, season_id: str) -> List[Dict[str, Any]]:
    js = http_get_json(f"{NHL_API}/player/{pid}/game-log/{season_id}/2", cache_name=f"glog_{season_id}_{pid}.json", ttl=4 * 3600) or {}
    out = [{
        "date": str(g.get("gameDate") or ""), "team": norm_team(g.get("teamAbbrev")),
        "opp": norm_team(g.get("opponentAbbrev")), "home": g.get("homeRoadFlag") == "H",
        "toi": round(parse_min(g.get("toi")), 2), "sog": float(g.get("shots") or 0),
        "goals": float(g.get("goals") or 0), "assists": float(g.get("assists") or 0),
        "points": float(g.get("points") or 0),
    } for g in (js.get("gameLog") or [])]
    out.sort(key=lambda x: x["date"])
    return out


def fetch_goalie_gamelog(pid: int, season_id: str) -> List[Dict[str, Any]]:
    js = http_get_json(f"{NHL_API}/player/{pid}/game-log/{season_id}/2", cache_name=f"gglog_{season_id}_{pid}.json", ttl=4 * 3600) or {}
    out = []
    for g in (js.get("gameLog") or []):
        sa, ga = float(g.get("shotsAgainst") or 0), float(g.get("goalsAgainst") or 0)
        out.append({
            "date": str(g.get("gameDate") or ""),
            "team": norm_team(g.get("teamAbbrev")),
            "opp": norm_team(g.get("opponentAbbrev")),
            "home": g.get("homeRoadFlag") == "H",
            "started": int(g.get("gamesStarted") or 0) > 0,
            "toi": round(parse_min(g.get("toi")), 2),
            "sa": sa, "ga": ga,
            "saves": max(0.0, sa - ga),
            "sv_pct": round((sa - ga) / sa, 4) if sa > 0 else None,
        })
    out.sort(key=lambda x: x["date"])
    return out


def headshot_url(pid: Optional[int], team: str, season_id: str) -> str:
    return f"https://assets.nhle.com/mugs/nhl/{season_id}/{norm_team(team)}/{pid}.png" if pid else ""


# =============================================================================
# 6. PROP MODELS (VACATED BOOSTS + DEMON STRIKE GUARD + CORRELATED SGP STACKS)
# =============================================================================
def load_board() -> Dict[str, Any]:
    if os.path.exists(BOARD_PATH):
        try:
            return json.load(open(BOARD_PATH, encoding="utf-8"))
        except Exception:
            pass
    return {"pp_mode": "power2", "toi_lines": [], "sog_lines": [], "saves_lines": []}


def eval_streak_and_hook(l5_vals: List[float], line: float, side: str, pos: str) -> Tuple[float, bool, str]:
    """Flag hot-streak & hook patterns symmetrically without distorting projections one-sidedly or double-counting D blocks."""
    if not l5_vals or side != "over":
        return 1.0, False, ""
    arr = np.array(l5_vals, dtype=float)
    notes = []
    if bool(np.all(arr > line)) and len(l5_vals) >= 4:
        notes.append(f"L{len(l5_vals)} streak ({float(np.mean(arr)):.2f} avg)")
    hk = int(np.sum(np.isclose(arr, line + 0.5, atol=0.05)))
    if hk >= 2:
        notes.append(f"{hk}x hook hits")
    return 1.0, bool(notes), " • ".join(notes)


def leg_multiplier_for_line(ltype: str, price: float, std_mult: float) -> float:
    if ltype == "Standard":
        return std_mult
    if ltype == "Demon":
        return 2.15 if float(price) >= 130 else 1.95
    return 1.28 if float(price) <= -235 else 1.35


def _nhl_player_inj_status(inj_by_team: Optional[Dict[str, List[Dict[str, Any]]]], team: str, key: str) -> str:
    """Return 'OUT', 'DTD', or '' for an NHL skater/goalie from live ESPN injuries."""
    if not inj_by_team:
        return ""
    for it in inj_by_team.get(norm_team(team), []):
        if norm_name(it.get("player")) != key:
            continue
        st = str(it.get("status") or "").lower()
        if any(k in st for k in ("out", "ir", "injured reserve", "suspension")):
            return "OUT"
        if any(k in st for k in ("day-to-day", "questionable", "doubtful", "game-time")):
            return "DTD"
    return ""


def eval_toi_props(
    items: List[Dict[str, Any]], sk_idx: Dict[str, Dict[str, Any]], sched_info: Dict[str, Any],
    whistle_map: Dict[str, float], team_vac: Dict[str, Dict[str, float]],
    season_id: str, std_mult: float, seed: int = 20261226,
    inj_by_team: Optional[Dict[str, List[Dict[str, Any]]]] = None,
) -> Tuple[List[Dict[str, Any]], Dict[str, Dict[str, float]]]:
    rng = np.random.default_rng(seed)
    results, toi_mem = [], {}
    for p in items:
        pname, key = str(p["name"]), norm_name(p["name"])
        team, opp = norm_team(p["team"]), norm_team(p["opp"])
        _ist = _nhl_player_inj_status(inj_by_team, team, key)
        if _ist == "OUT":
            continue
        line, home = float(p["line"]), bool(p.get("home", True))
        prof = sk_idx.get(f"{key}|{team}") or sk_idx.get(key)
        pos = prof["pos"] if prof else str(p.get("pos") or "F").upper()
        pid = prof["pid"] if prof else None
        logs = fetch_player_gamelog(pid, season_id) if pid else []
        has_logs = len(logs) >= 3
        l10 = [g["toi"] for g in logs[-10:]] if logs else []
        l10d = [g["date"][5:] for g in logs[-10:]] if logs else []
        if has_logs:
            min_cut = 14.0 if pos == "D" else 9.5
            active = [g for g in logs if g["toi"] >= min_cut]
            active = active if len(active) >= 3 else logs
            vals = np.array([g["toi"] for g in active[-10:]], dtype=float)
            w = np.linspace(0.65, 1.35, len(vals))
            form = 0.55 * float(np.sum(vals * w) / np.sum(w)) + 0.45 * float(np.median(vals))
            w_emp = 0.60 if len(active) >= 8 else 0.45
            raw_mean = w_emp * form + (1.0 - w_emp) * line
            prior_std = 3.25 if pos == "D" else 2.85
            emp_std = float(np.std(vals, ddof=1)) if len(vals) >= 4 else prior_std
            std_toi = clip(0.55 * emp_std + 0.45 * prior_std, 1.9, 4.8)
        else:
            raw_mean, std_toi = line, (3.35 if pos == "D" else 2.95)

        vac = team_vac.get(team, {})
        # Position- & role-scaled vacated TOI (D absorbs D injuries, F absorbs F injuries!)
        _raw_v = float(vac.get("vac_d_toi" if pos == "D" else "vac_f_toi", vac.get("vac_toi_boost", 0.0)))
        _role_sc = clip(raw_mean / (20.0 if pos == "D" else 16.5), 0.45, 1.45)
        vac_toi = round(clip(_raw_v * _role_sc, 0.0, 1.35), 2)
        pen_m = float(whistle_map.get(opp, 1.00))
        close_r = float(sched_info["team_close_rate"].get(team, 0.48))
        ot_r = float(sched_info["team_ot_rate"].get(team, 0.22))
        fat_m = float(sched_info["team_fatigue"].get(team, 1.00))
        rest_d = sched_info["team_rest_days"].get(team, 2)
        ot_boost = (1.0 + ot_r * 0.042) if (pos == "D" and line >= 23.5) else ((1.0 + ot_r * 0.025) if (pos == "F" and line >= 20.0) else 1.0)
        mean_toi = (raw_mean + vac_toi) * ot_boost * (1.0 + (close_r - 0.48) * 0.03) * (1.0 + (pen_m - 1.0) * 0.025) * fat_m
        sims = rng.normal(mean_toi, std_toi, 15000)
        toi_mem[f"{key}|{team}"] = {
            "total_proj": round(mean_toi, 2),
            "ev_ratio": clip((prof["ev_toi_pg"] / max(prof["toi_pg"], 1.0)) if prof else 0.80, 0.55, 0.96),
            "pp_ratio": clip((prof["pp_toi_pg"] / max(prof["toi_pg"], 1.0)) if prof else 0.14, 0.00, 0.35),
        }
        raw_ov = float(np.mean(sims > line))
        raw_pu = float(np.mean(np.isclose(sims, line, atol=1e-9))) if float(line).is_integer() else 0.0
        raw_un = max(0.0, 1.0 - raw_ov - raw_pu)
        p_ov = float(clip(0.50 + 0.15 * math.tanh((raw_ov - 0.50) / 0.15), 0.33, 0.67))
        p_un = float(clip(0.50 + 0.15 * math.tanh((raw_un - 0.50) / 0.15), 0.33, 0.67))
        ev_ov, ev_un = (p_ov * std_mult) + raw_pu - 1.0, (p_un * std_mult) + raw_pu - 1.0
        side, best_p, best_ev = ("OVER", p_ov, ev_ov) if ev_ov >= ev_un else ("UNDER", p_un, ev_un)
        cush = (mean_toi - line) if side == "OVER" else (line - mean_toi)
        grade = "A" if (has_logs and best_ev >= CORE_TOI_EV and cush >= CORE_TOI_CUSHION) else ("B" if (best_ev >= LEAN_TOI_EV and cush >= 0.45) else "PASS")
        ctx = ["LOGS" if has_logs else "BASE"]
        if vac_toi >= 0.25:
            ctx.append(f"+{vac_toi:.1f}m VAC")
        if ot_boost > 1.003:
            ctx.append(f"OT+{ot_r*100:.0f}%")
        if rest_d <= 1:
            ctx.append("B2B")
        elif rest_d >= 3:
            ctx.append(f"REST {rest_d}d")
        results.append({
            "market": "TOI", "type": "Standard", "board_date": str(p.get("date") or ""),
            "book": str(p.get("book") or "PrizePicks"),
            "player": pname, "pid": pid, "pos": pos, "team": team, "opp": opp,
            "matchup": f"{team} {'vs' if home else '@'} {opp}",
            "headshot_url": headshot_url(pid, team, season_id),
            "line": line, "side": side, "price": int(p.get("price") or -118),
            "proj": round(mean_toi, 2), "cushion": round(cush, 2),
            "win_prob_pct": round(best_p * 100.0, 1), "imp_prob_pct": round(100.0 / std_mult, 1),
            "pooled_win_prob": round(best_p, 4),
            "raw_win_prob": round(raw_ov if side == "OVER" else raw_un, 4),
            "mkt_prob_devig": round(clip((1.0 / max(std_mult, 1.05)) / 1.086, 0.15, 0.80), 4),
            "robust_ev_pct": round((raw_ov if side == "OVER" else raw_un) * 100.0, 1),
            "edge_pct": round(best_ev * 100.0, 1), "fair_odds": fmt_american(1.0 / max(best_p, 0.01)),
            "grade": grade, "tier": "CORE" if grade == "A" else ("LEAN" if grade == "B" else "PASS"),
            "source": " • ".join(ctx), "caution": False, "caution_note": "",
            "last10": l10, "last10_dates": l10d,
            "detail": {
                "ev_toi": round(prof["ev_toi_pg"], 2) if prof else None,
                "pp_toi": round(prof["pp_toi_pg"], 2) if prof else None,
                "vac_toi_boost": vac_toi, "std_toi": round(std_toi, 2),
                "rest_days": rest_d, "opp_whistle": round(pen_m, 3), "close_rate": close_r,
            },
        })
    results.sort(key=lambda r: (0 if r["grade"] == "A" else (1 if r["grade"] == "B" else 2), -r["edge_pct"]))
    return results, toi_mem


def eval_sog_props(
    items: List[Dict[str, Any]], sk_idx: Dict[str, Dict[str, Any]], tm_prof: pd.DataFrame,
    toi_mem: Dict[str, Dict[str, float]], team_vac: Dict[str, Dict[str, float]],
    season_id: str, std_mult: float,
    pos_sog_mults: Optional[Dict[str, Dict[str, float]]] = None,
    game_cards: Optional[List[Dict[str, Any]]] = None,
    game_ctx: Optional[Dict[int, Dict[str, Any]]] = None,
    inj_by_team: Optional[Dict[str, List[Dict[str, Any]]]] = None,
    sched_info: Optional[Dict[str, Any]] = None,
) -> List[Dict[str, Any]]:
    has_tm = not tm_prof.empty
    # Map team -> game card context (win prob, opposing goalie rebound %, referee PP factor!)
    tm_game_map: Dict[str, Dict[str, Any]] = {}
    for gc in (game_cards or []):
        gid = gc.get("gid")
        ref_pen_m = float(((game_ctx or {}).get(gid) or {}).get("ref_mult") or 1.0)
        for side_tm, p_win, opp_g in (
            (gc.get("home_abbr"), float(gc.get("p_home_win") or 50.0) / 100.0, gc.get("goalie_away") or {}),
            (gc.get("away_abbr"), float(gc.get("p_away_win") or 50.0) / 100.0, gc.get("goalie_home") or {}),
        ):
            if side_tm:
                tm_game_map[norm_team(side_tm)] = {
                    "p_win": p_win,
                    "p_ot": float(gc.get("ot_pct") or 22.0) / 100.0,
                    "opp_g_reb": float(opp_g.get("reb_pct") or 12.1),
                    "ref_pen_m": ref_pen_m,
                    "game_state": str(gc.get("gameState") or gc.get("game_state") or "FUT").upper(),
                }
    results, pcache = [], {}
    for r in items:
        line = float(r["line"])
        is_auto = bool(r.get("book") in ("PrizePicks", "FanDuel"))
        if line.is_integer() and not is_auto:
            continue
        pname, key = str(r["player"]), norm_name(r["player"])
        team, opp = norm_team(r["team"]), norm_team(r["opp"])
        _g_st = str((tm_game_map.get(team) or {}).get("game_state") or "FUT").upper()
        if _g_st in ("LIVE", "CRIT", "FINAL", "OFF"):
            continue
        _ist = _nhl_player_inj_status(inj_by_team, team, key)
        if _ist == "OUT":
            continue
        home, side, ltype, price = bool(r.get("home", True)), str(r.get("side") or "over").lower(), str(r.get("type") or "Standard"), float(r.get("price") or -118)
        book_label = str(r.get("book") or "PrizePicks")
        pk = f"{key}|{team}|{opp}|{int(home)}|{str(r.get('pos') or '').upper()[:1]}"
        if pk not in pcache:
            prof = _lookup_skater(sk_idx, key, team, pos_hint=str(r.get("pos") or ""))
            pos = prof["pos"] if prof else str(r.get("pos") or "F").upper()
            pid = prof["pid"] if prof else None
            logs = fetch_player_gamelog(pid, season_id) if pid else []
            l10 = [g["sog"] for g in logs[-10:]] if logs else []
            l10d = [g["date"][5:] for g in logs[-10:]] if logs else []
            # Exclude early-exit / injury games (TOI cutoff) from baselines & role-shift checks for regulars
            logs_base = logs
            if len(logs) >= 5:
                _med_toi = float(np.median([g["toi"] for g in logs]))
                _min_cut = 14.0 if pos == "D" else 9.5
                if _med_toi >= (17.5 if pos == "D" else 12.5):
                    _healthy = [g for g in logs if g["toi"] >= _min_cut]
                    if len(_healthy) >= 3:
                        logs_base = _healthy
            # Individual Home/Away, L5/L10/SZN & L3 TOI Role-Shift detection!
            _l10_b = [g["sog"] for g in logs_base[-10:]] if logs_base else []
            l5_avg = round(float(np.mean(_l10_b[-5:])), 2) if _l10_b else None
            l10_avg = round(float(np.mean(_l10_b)), 2) if _l10_b else None
            szn_avg_log = round(float(np.mean([g["sog"] for g in logs_base])), 2) if logs_base else None
            h_vals = [g["sog"] for g in logs_base if g.get("home")]
            a_vals = [g["sog"] for g in logs_base if not g.get("home")]
            home_sog_avg = round(float(np.mean(h_vals)), 2) if len(h_vals) >= 3 else None
            away_sog_avg = round(float(np.mean(a_vals)), 2) if len(a_vals) >= 3 else None
            role_tag, role_mult = "", 1.0
            if prof and len(logs_base) >= 5 and prof.get("toi_pg", 0) >= 8.0:
                l3_toi = float(np.mean([g["toi"] for g in logs_base[-3:]]))
                diff_toi = l3_toi - float(prof["toi_pg"])
                if diff_toi >= 1.5:
                    role_tag, role_mult = f"ROLE UP (+{diff_toi:.1f}m)", clip(1.0 + diff_toi * 0.02, 1.0, 1.06)
                elif diff_toi <= -1.5:
                    role_tag, role_mult = f"ROLE DN ({diff_toi:.1f}m)", clip(1.0 + diff_toi * 0.02, 0.94, 1.0)
            shot_profile = str((prof or {}).get("shot_profile") or ("PERIM" if pos == "D" else "BAL"))
            sa_ratio = float((prof or {}).get("sa_ratio") or 1.0)
            sog_acc_p = float((prof or {}).get("sog_acc") or (0.45 if pos == "D" else 0.55))
            pos_acc_base = 0.45 if pos == "D" else 0.55
            acc_tag = "UNLUCKY" if (prof and prof["gp"] >= 10 and sog_acc_p <= pos_acc_base - 0.07) else ("HOT ACC" if (prof and prof["gp"] >= 10 and sog_acc_p >= pos_acc_base + 0.08) else "")
            p_ev_i, p_pp_i = (12.2, 17.5) if pos == "D" else (14.5, 22.0)
            p_ev_a, p_pp_a = (0.45, 0.49) if pos == "D" else (0.56, 0.60)
            vac = team_vac.get(team, {})
            src = []
            if prof and prof["gp"] >= 3:
                ev_t, pp_t = prof["ev_toi_pg"], prof["pp_toi_pg"]
                tm_m = toi_mem.get(f"{key}|{team}")
                if tm_m:
                    ev_t = 0.55 * ev_t + 0.45 * (tm_m["total_proj"] * tm_m["ev_ratio"])
                    pp_t = 0.55 * pp_t + 0.45 * (tm_m["total_proj"] * tm_m["pp_ratio"])
                # Position- & role-scaled vacated TOI / PP / SOG (matches NBA vacated-usage logic!)
                _ev_sc = clip(ev_t / (18.0 if pos == "D" else 14.5), 0.40, 1.45)
                _pp_sc = 1.35 if pp_t >= 2.2 else (0.75 if pp_t >= 0.8 else 0.15)
                _v_toi_p = float(vac.get("vac_d_toi" if pos == "D" else "vac_f_toi", vac.get("vac_toi_boost", 0.0)))
                ev_t += clip(_v_toi_p * _ev_sc * 0.65, 0.0, 1.10)
                pp_t += clip(float(vac.get("vac_pp_boost", 0.0)) * _pp_sc * 0.60, 0.0, 0.55)
                eh = max(prof["ev_min_tot"] / 60.0, 0.01)
                ev_i = (eh / (eh + 4.5)) * (prof["ev_icf_tot"] / eh) + (4.5 / (eh + 4.5)) * p_ev_i
                ev_a = (prof["ev_icf_tot"] / (prof["ev_icf_tot"] + 60.0)) * (prof["ev_sog_tot"] / max(prof["ev_icf_tot"], 1.0)) + (60.0 / (prof["ev_icf_tot"] + 60.0)) * p_ev_a
                ph = max(prof["pp_min_tot"] / 60.0, 0.01)
                pp_i = (ph / (ph + 1.2)) * (prof["pp_icf_tot"] / ph) + (1.2 / (ph + 1.2)) * p_pp_i
                pp_a = (prof["pp_icf_tot"] / (prof["pp_icf_tot"] + 25.0)) * (prof["pp_sog_tot"] / max(prof["pp_icf_tot"], 1.0)) + (25.0 / (prof["pp_icf_tot"] + 25.0)) * p_pp_a
                src.append(f"MP {prof['gp']}GP")
                if pp_t >= 2.6:
                    src.append("PP1")
            else:
                ev_t = 16.5 if pos == "D" else 14.5
                pp_t = PP1_FALLBACK_MIN.get(key, 1.8 if pos == "F" else 1.3)
                ev_i, pp_i, ev_a, pp_a = p_ev_i, p_pp_i, p_ev_a, p_pp_a
                src.append("BASE")
            if vac.get("vac_sog_boost", 0.0) >= 0.08:
                src.append(f"+VAC")
            if len(logs) >= 5:
                src.append("L10")
            if has_tm:
                osup = float(tm_prof.loc[opp]["supp_idx"]) if opp in tm_prof.index else 1.0
                oev_sa = float(tm_prof.loc[opp].get("ev_sa_idx", osup)) if opp in tm_prof.index else 1.0
                opk_sa = float(tm_prof.loc[opp].get("pk_sa_idx", 1.0)) if opp in tm_prof.index else 1.0
                oblk = float(tm_prof.loc[opp]["block_mult"]) if opp in tm_prof.index else 1.0
                oblk_pg = float(tm_prof.loc[opp]["blk_pg"]) if opp in tm_prof.index else 14.8
                oblk_pct = float(tm_prof.loc[opp]["blk_pct"]) if opp in tm_prof.index else 26.4
                omiss_pct = float(tm_prof.loc[opp].get("miss_pct_a", 25.2)) if opp in tm_prof.index else 25.2
                oreb = float(tm_prof.loc[opp]["reb_mult"]) if opp in tm_prof.index else 1.0
                owh = float(tm_prof.loc[opp]["whistle_mult"]) if opp in tm_prof.index else 1.0
                opp_sga_pg = float(tm_prof.loc[opp].get("sga_pg", 27.5)) if opp in tm_prof.index else 27.5
                opp_sga_rk = int(tm_prof.loc[opp].get("sga_rank", 16)) if opp in tm_prof.index else 16
                opp_ev_sa60 = float(tm_prof.loc[opp].get("ev_sa60", 25.7)) if opp in tm_prof.index else 25.7
                opp_pk_sa60 = float(tm_prof.loc[opp].get("pk_sa60", 49.4)) if opp in tm_prof.index else 49.4
                opp_base_m = clip((0.60 * osup + 0.40 * oev_sa) ** 0.90, 0.80, 1.22)
                # Residual F vs D positional tilt (zero double-count of overall team suppression!)
                pm_rec = (pos_sog_mults or {}).get(opp) or {}
                if pm_rec.get("d_tilt") is not None or pm_rec.get("f_tilt") is not None:
                    _raw_t = pm_rec.get("d_tilt" if pos == "D" else "f_tilt")
                    pos_tilt = float(_raw_t) if _raw_t is not None else 1.0
                elif pm_rec.get("d_mult") is not None or pm_rec.get("f_mult") is not None:
                    fm_r = float(pm_rec.get("f_mult") if pm_rec.get("f_mult") is not None else 1.0)
                    dm_r = float(pm_rec.get("d_mult") if pm_rec.get("d_mult") is not None else 1.0)
                    tm_r = max(0.706 * fm_r + 0.294 * dm_r, 0.5)
                    pos_tilt = (dm_r if pos == "D" else fm_r) / tm_r
                else:
                    pos_tilt = 1.0
                # Residual D-man blocking tilt ONLY when boxscore pos_tilt isn't already measured!
                d_blk_tilt = (oblk ** 0.30) if (pos == "D" and int(pm_rec.get("n_sog_games") or 0) < 3) else 1.0
                # Recent boxscore shot-suppression trend shrunk toward OPPONENT'S OWN season SGA/g (zero league-mean bias!)
                opp_trend = _recent_sga_trend(opp, opp_sga_pg, pos_sog_mults, k=6.0)
                odamp = clip(opp_base_m * (pos_tilt ** 0.65) * d_blk_tilt * opp_trend, 0.78, 1.22)
                opp_tier = shot_env_tier(osup)
            else:
                osup, oev_sa, opk_sa, odamp, oreb, owh = 1.0, 1.0, 1.0, 1.0, 1.0, 1.0
                oblk_pg, oblk_pct, omiss_pct, opp_sga_pg, opp_sga_rk = 14.8, 26.4, 25.2, 27.5, 16
                opp_ev_sa60, opp_pk_sa60, pos_tilt, opp_tier = 25.7, 49.4, 1.0, "AVG"
            pk_sog = (prof["pk_sog_tot"] / max(prof["gp"], 1)) if (prof and prof["gp"] >= 5) else 0.12
            # Score-adjusted game state, Goalie rebound tendency (no double-count with team oreb!), Ref x Penalty whistle, Rest/B2B, Fresh Def Inj, H/A & Altitude!
            tg = tm_game_map.get(team) or {}
            p_win_tm = float(tg.get("p_win") or 0.50)
            trail_push = clip(1.0 + (0.50 - p_win_tm) * 0.11, 0.96, 1.055)
            opp_g_reb = float(tg.get("opp_g_reb") or 12.1)
            reb_sens = 1.4 if shot_profile == "SLOT" else (0.7 if shot_profile == "PERIM" else 1.0)
            g_reb_mult = clip(1.0 + ((opp_g_reb - 12.1) / 100.0) * 1.15 * reb_sens, 0.96, 1.045)
            # Use team-level rebound tendency gently blended with starter rebound tendency (avoids 2x double-count!)
            reb_combined = clip((oreb ** 0.15) * (g_reb_mult ** 0.55), 0.95, 1.06)
            ref_pen_m = float(tg.get("ref_pen_m") or 1.0)
            ha_mult = 1.025 if home else 0.975
            last_change = 0.990 if (not home and prof and (prof.get("ev_toi_pg", 0) >= 15.5 or prof.get("sog_pg", 0) >= 2.6)) else 1.0
            s_rest = (sched_info or {}).get("team_rest_days") or {}
            s_dens = (sched_info or {}).get("team_density") or {}
            tm_rest_d = int(s_rest.get(team) if s_rest.get(team) is not None else 2)
            opp_rest_d = int(s_rest.get(opp) if s_rest.get(opp) is not None else 2)
            tm_3in4 = bool((s_dens.get(team) or {}).get("3in4"))
            opp_3in4 = bool((s_dens.get(opp) or {}).get("3in4"))
            fat_mult = clip(
                (0.970 if tm_rest_d <= 1 else (0.985 if tm_3in4 else 1.0))
                * (1.030 if opp_rest_d <= 1 else (1.015 if opp_3in4 else 1.0)),
                0.95, 1.06,
            )
            opp_def_inj_m = clip(1.0 + float((team_vac.get(opp) or {}).get("def_pen", 0.0)) * 0.14, 1.0, 1.045)
            opp_elev = NHL_ARENAS.get(opp, (0, 0, 0, 0))[3]
            tm_elev = NHL_ARENAS.get(team, (0, 0, 0, 0))[3]
            alt_sog_m = 0.975 if ((not home) and opp_elev >= 4000 and tm_elev < 2000) else 1.0
            if alt_sog_m < 1.0:
                src.append("ALT")
            ctx_mult = clip(sa_ratio * odamp * reb_combined * trail_push * ha_mult * last_change * alt_sog_m * fat_mult * opp_def_inj_m * role_mult, 0.78, 1.24)
            pp_env_mult = clip((opk_sa ** 0.70) * (owh ** 0.75) * (ref_pen_m ** 0.80) * opp_def_inj_m * (ha_mult ** 0.5), 0.76, 1.28)
            ev_sog_est = (ev_t / 60.0) * ev_i * ev_a * ctx_mult
            pp_sog_est = (pp_t / 60.0) * pp_i * pp_env_mult * pp_a
            raw_lam = ev_sog_est + pp_sog_est + min(pk_sog, 0.15)
            # Scope ref_l to SAME player, team, opp (preferring Standard rows so Demon/Goblin/namesakes never skew!)
            _ref_cands = [
                float(x["line"]) for x in items
                if norm_name(x["player"]) == key and norm_team(x["team"]) == team and norm_team(x["opp"]) == opp
                and str(x.get("type") or "Standard") == "Standard"
            ]
            if not _ref_cands:
                _ref_cands = [
                    float(x["line"]) for x in items
                    if norm_name(x["player"]) == key and norm_team(x["team"]) == team and norm_team(x["opp"]) == opp
                ]
            ref_l = float(np.median(_ref_cands)) if _ref_cands else line
            # Opponent-adjusted observed player SOG baseline!
            # Strips past opponents' shot environments before projecting into TODAY'S matchup,
            # so grounding in real player logs NEVER dilutes playing CAR (22.7 SGA/g) vs SEA (30.7 SGA/g)!
            opp_adj_szn = None
            if len(_l10_b) >= 5:
                if has_tm:
                    _g_envs = []
                    _g_shs = []
                    for _lg in logs_base:
                        _lo = norm_team(_lg.get("opp"))
                        _lo_s = float(tm_prof.loc[_lo]["supp_idx"]) if _lo in tm_prof.index else 1.0
                        _lo_ha = 1.025 if _lg.get("home") else 0.975
                        _g_envs.append((_lo_s ** 0.85) * _lo_ha)
                        _g_shs.append(float(_lg.get("sog") or 0.0))
                    _szn_adj = float(np.sum(_g_shs) / max(np.sum(_g_envs), 1.0))
                    _l10_adj = float(np.sum(_g_shs[-10:]) / max(np.sum(_g_envs[-10:]), 1.0))
                    opp_adj_szn = round(_szn_adj, 2)
                    _today_env = clip(odamp * ha_mult * fat_mult * opp_def_inj_m * alt_sog_m * trail_push, 0.78, 1.24)
                    _obs_sog = (0.55 * _szn_adj + 0.45 * _l10_adj) * _today_env
                else:
                    _obs_sog = 0.55 * float(szn_avg_log or np.mean(_l10_b)) + 0.45 * float(np.mean(_l10_b))
                raw_lam = 0.45 * raw_lam + 0.55 * _obs_sog
            # Save unshrunk raw_lam so Demon strike sanity check never gets masked by line-anchoring!
            _raw_lam_uns = float(raw_lam)
            # Single-stage residual-to-market shrinkage (no double-shrinking!)
            # Floor at 0.45 when n < 40 so a tiny/stale sample never wipes out the opponent shot-matchup signal!
            _rw_applied = False
            _rw_p = os.path.join(BASE_DIR, "cache", "residual_weights.json")
            if os.path.exists(_rw_p) and ref_l > 0:
                try:
                    _rwe = json.load(open(_rw_p, encoding="utf-8")).get("NHL_SOG") or {}
                    _rw_n = int(_rwe.get("n", 0))
                    if _rw_n >= 8 and not _rwe.get("beats_line_mae", False):
                        _wm_floor = 0.15 if _rw_n >= 15 else 0.25
                        _wm = clip(float(_rwe.get("w_model", 0.25)), _wm_floor, 0.55)
                        _bcorr = clip(float(_rwe.get("bias_corr", 0.0)), -0.35, 0.35)
                        raw_lam = ref_l + _wm * (raw_lam - ref_l) + _bcorr
                        _rw_applied = True
                except Exception:
                    pass
            if (not _rw_applied) and abs(raw_lam - ref_l) > 0.75:
                lam = clip(0.60 * raw_lam + 0.40 * ref_l, 0.45, 7.0)
            else:
                lam = clip(raw_lam, 0.45, 7.0)
            # Empirical Bayes player-specific dispersion alpha shrunk toward positional prior!
            prior_alpha = (0.095 if lam >= 2.0 else 0.135) if pos == "D" else (0.042 if lam >= 3.0 else (0.068 if lam >= 2.0 else 0.098))
            alpha = fit_nhl_eb_alpha([g["sog"] for g in logs_base], prior_alpha, prior_n=18.0)
            p_ot_g = float(tg.get("p_ot") or 0.22)
            if role_tag:
                src.append(role_tag.split()[0] + " " + role_tag.split()[1])
            if acc_tag:
                src.append(acc_tag)
            pcache[pk] = {
                "pid": pid, "pos": pos, "lam": lam, "raw_lam": round(_raw_lam_uns, 2), "alpha": alpha, "p_ot": p_ot_g, "src": " • ".join(src),
                "has_logs": bool(prof and prof["gp"] >= 3), "l10": l10, "l10d": l10d, "l5": l10[-5:],
                "ev_toi": round(ev_t, 2), "pp_toi": round(pp_t, 2), "ev_icf60": round(ev_i, 1),
                "opp_damp": round(odamp, 3), "opp_blk_pg": round(oblk_pg, 1), "opp_blk_pct": round(oblk_pct, 1),
                "opp_miss_pct": round(omiss_pct, 1),
                "opp_sga_pg": round(opp_sga_pg, 1), "opp_sga_rank": opp_sga_rk,
                "opp_ev_sa60": round(opp_ev_sa60, 1), "opp_pk_sa60": round(opp_pk_sa60, 1),
                "opp_pos_tilt": round(pos_tilt, 3), "shot_env_tier": opp_tier,
                "ha_mult": round(ha_mult, 3), "fat_mult": round(fat_mult, 3),
                "opp_adj_szn": opp_adj_szn,
                "vac_sog": round(float(vac.get("vac_sog_boost", 0.0)), 2),
                "shot_profile": shot_profile, "hd_pct": round(float((prof or {}).get("hd_share") or 0.20) * 100.0, 1),
                "trail_mult": round(trail_push, 3), "g_reb_pct": round(opp_g_reb, 1), "ref_pen_m": round(ref_pen_m, 2),
                "last_change": round(last_change, 3), "sog_acc": round(sog_acc_p * 100.0, 1),
                "l5_avg": l5_avg, "l10_avg": l10_avg, "szn_avg": szn_avg_log,
                "home_avg": home_sog_avg, "away_avg": away_sog_avg, "role_tag": role_tag, "acc_tag": acc_tag,
            }
        pi = pcache[pk]
        sh, caution, c_note = eval_streak_and_hook(pi["l5"], line, side, pi["pos"])
        if _ist == "DTD":
            caution = True
            c_note = (c_note + " • " if c_note else "") + "DTD / Questionable"
        eff_lam = pi["lam"] * (sh if ltype == "Standard" else 1.0)
        # Demon strike sanity guard: check unshrunk raw_lam so line-anchoring never masks a mis-priced Demon!
        if ltype == "Demon" and side == "over" and max(eff_lam, float(pi.get("raw_lam") or eff_lam)) >= line + 0.45:
            caution = True
            c_note = (c_note + " • " if c_note else "") + "VERIFY STRIKE (Demon below proj)"
        # Compound Game-State -> TOI -> Negative Binomial SOG draws + deterministic seed!
        _sog_seed = int(hashlib.md5(f"{team}|{pname}|{line}|{side}".encode("utf-8")).hexdigest()[:8], 16)
        c_mu, c_var, c_draws = sim_sog_compound(
            eff_lam, pi["alpha"], p_ot=float(pi.get("p_ot") or 0.22),
            std_toi_frac=(0.13 if pi["pos"] == "D" else 0.15), n_sims=6000,
            seed=_sog_seed,
        )
        n = 1.0 / max(pi["alpha"], 1e-5)
        nb = stats.nbinom(n, n / (n + eff_lam))
        is_int = float(line).is_integer()
        k_int = int(math.floor(line))
        p_ov_raw = float(np.mean(c_draws > line))
        p_pu_raw = float(np.mean(c_draws == k_int)) if is_int else 0.0
        p_un_raw = max(0.0, 1.0 - p_ov_raw - p_pu_raw)
        raw_p = p_ov_raw if side == "over" else p_un_raw
        # Stronger market-anchored LOG-ODDS shrinkage (fixes +32.3pp NHL prop overconfidence!)
        if book_label in ("FanDuel", "DraftKings", "DK", "Kalshi", "Polymarket", "Novig") and ltype == "Standard":
            mult = 1.0 + _american_win_units(price)
        else:
            mult = leg_multiplier_for_line(ltype, price, std_mult)
        w_nhl_mkt = 0.65
        _ms_p = os.path.join(BASE_DIR, "cache", "market_shrinkage.json")
        if os.path.exists(_ms_p):
            try:
                _ms_e = json.load(open(_ms_p, encoding="utf-8")).get("NHL_P_SOG") or {}
                if _ms_e.get("w_mkt") is not None:
                    w_nhl_mkt = clip(float(_ms_e["w_mkt"]), 0.45, 0.85)
            except Exception:
                pass
        alt_o = r.get("alt_odds") or {}
        _fd_pair = alt_o.get("FanDuel") if isinstance(alt_o.get("FanDuel"), dict) else {}
        # CRITICAL: Only use FanDuel 2-way odds as anchor/second book when FanDuel's strike MATCHES this prop's line!
        _fd_ln = _fd_pair.get("line")
        _fd_line_ok = (_fd_ln is None) or (abs(float(_fd_ln) - float(line)) < 1e-6)
        _fd_ov = (_fd_pair.get("over") if _fd_pair.get("over") is not None else alt_o.get("fd_over")) if _fd_line_ok else None
        _fd_un = (_fd_pair.get("under") if _fd_pair.get("under") is not None else alt_o.get("fd_under")) if _fd_line_ok else None
        _has_fd_two_way = (_fd_ov is not None and _fd_un is not None and _fd_line_ok)
        if _has_fd_two_way:
            _pm_ov, _pm_un = devig_shin(am_to_prob(float(_fd_ov)), am_to_prob(float(_fd_un)))
            p_anchor = _pm_ov if side == "over" else _pm_un
        else:
            # De-vig single-sided DFS payout cleanly: power2 sqrt(3)=1.732 -> 1/(mult*1.1547) = exact 0.50 fair anchor!
            if ltype == "Standard" and mult <= 1.92:
                p_anchor = 0.50
            else:
                p_anchor = clip((1.0 / max(mult, 1.05)) / 1.06, 0.12, 0.80)
        # Apply side-bias & live regularized Platt calibration if active (store pre-Platt pooled_win_prob!)
        # Normalize push-exclusive raw_p -> conditional non-push before blending with 2-way market anchor (no double push discount!)
        _non_push = max(1.0 - p_pu_raw, 1e-4)
        _raw_cond = clip(raw_p / _non_push, 0.01, 0.99)
        p_pool = clip(blend_log_odds(_raw_cond, p_anchor, w_nhl_mkt) * _non_push, 0.03, 0.90)
        p_win = p_pool
        _cp_p = os.path.join(BASE_DIR, "cache", "calibration_params.json")
        if os.path.exists(_cp_p):
            try:
                _cp_all = json.load(open(_cp_p, encoding="utf-8"))
                _sd_k = "OVER" if side == "over" else "UNDER"
                _ce = _cp_all.get(f"NHL_PROP_{_sd_k}") or _cp_all.get("NHL_PROP") or {}
                if _ce.get("active") is True:
                    _pa, _pb = float(_ce.get("a", 1.0)), float(_ce.get("b", 0.0))
                    _pc = clip(p_pool, 1e-4, 1.0 - 1e-4)
                    p_win = clip(1.0 / (1.0 + math.exp(-clip(_pa * math.log(_pc / (1.0 - _pc)) + _pb, -12.0, 12.0))), 0.03, 0.90)
            except Exception:
                pass
        ev = (p_win * mult) + (p_pu_raw * 1.0) - 1.0
        cush = (eff_lam - line) if side == "over" else (line - eff_lam)
        if "VERIFY STRIKE" in c_note:
            grade = "CHK"
        elif ev >= 0.12 and not _has_fd_two_way:
            grade = "CHK"
        elif not pi["has_logs"]:
            grade = "CHK" if ev >= 0.08 else "PASS"
        elif p_win < 0.52 and ltype == "Standard":
            grade = "PASS"
        elif ltype == "Standard":
            grade = "A" if (ev >= 0.06 and cush >= 0.45 and p_win >= 0.56) else ("B" if (ev >= 0.04 and cush >= 0.25 and p_win >= 0.53) else "PASS")
        elif ltype == "Demon":
            grade = "A" if (ev >= 0.20 and cush >= 0.45 and p_win >= 0.40) else ("B" if (ev >= 0.10 and cush >= 0.25) else "PASS")
        else:
            grade = "A" if (ev >= 0.08 and cush >= 0.55 and p_win >= 0.62) else ("B" if (ev >= 0.04 and cush >= 0.35 and p_win >= 0.58) else "PASS")
        # Compound-draw alt-strike fair odds ladder (matches OT boost & TOI variance in raw_win_prob!)
        _ladder_strikes = sorted({1.5, 2.5, 3.5, 4.5, float(line)}) if (0.5 <= float(line) <= 6.5) else [1.5, 2.5, 3.5, 4.5]
        alt_ladder = []
        for s_ln in _ladder_strikes:
            if float(s_ln).is_integer():
                _sk = int(round(s_ln))
                po_s = float(np.mean(c_draws > _sk))
                pu_s = float(np.mean(c_draws < _sk))
            else:
                po_s = float(np.mean(c_draws > s_ln))
                pu_s = max(0.0, 1.0 - po_s)
            alt_ladder.append({"line": s_ln, "p_over": round(po_s * 100.0, 1), "fair_over": fmt_american(1.0 / max(po_s, 0.01)), "p_under": round(pu_s * 100.0, 1), "fair_under": fmt_american(1.0 / max(pu_s, 0.01))})
        results.append({
            "market": "SOG", "type": ltype, "board_date": str(r.get("date") or ""),
            "book": book_label, "alt_odds": r.get("alt_odds") or {},
            "alt_ladder": alt_ladder,
            "player": pname, "pid": pi["pid"], "pos": pi["pos"], "team": team, "opp": opp,
            "matchup": f"{team} {'vs' if home else '@'} {opp}",
            "headshot_url": headshot_url(pi["pid"], team, season_id),
            "line": line, "side": side.upper(), "price": int(round(price)),
            "proj": round(eff_lam, 2), "cushion": round(cush, 2),
            "win_prob_pct": round(p_win * 100.0, 1), "imp_prob_pct": round(100.0 / mult, 1),
            "pooled_win_prob": round(p_pool, 4), "raw_win_prob": round(raw_p, 4), "mkt_prob_devig": round(p_anchor, 4),
            "robust_ev_pct": round(raw_p * 100.0, 1), "edge_pct": round(ev * 100.0, 1),
            "fair_odds": fmt_american(1.0 / max(p_win, 0.01)),
            "grade": grade, "tier": "CORE" if grade == "A" else ("LEAN" if grade == "B" else "PASS"),
            "source": pi["src"], "caution": caution, "caution_note": c_note,
            "last10": pi["l10"], "last10_dates": pi["l10d"],
            "detail": {
                "ev_toi": pi["ev_toi"], "pp_toi": pi["pp_toi"], "ev_icf60": pi["ev_icf60"],
                "shot_zone": f"{pi['shot_profile']} ({pi['hd_pct']}% HD)",
                "sog_acc": f"{pi['sog_acc']}%", "opp_blk": f"{pi['opp_blk_pg']}/g ({pi['opp_blk_pct']}%)",
                "opp_miss": f"{pi['opp_miss_pct']}%",
                "opp_sga": f"{pi['opp_sga_pg']}/g (#{pi['opp_sga_rank']} · {pi['shot_env_tier']})",
                "opp_ev_sa60": f"{pi['opp_ev_sa60']}/60",
                "opp_pk_sa60": f"{pi['opp_pk_sa60']}/60",
                "opp_pos_tilt": f"{pi['opp_pos_tilt']}x",
                "opp_damp": pi["opp_damp"], "opp_g_reb": f"{pi['g_reb_pct']}%",
                "trail_push": f"{pi['trail_mult']}x", "ref_pp": f"{pi['ref_pen_m']}x",
                "h_a_mult": f"{pi['ha_mult']}x", "fatigue_mult": f"{pi['fat_mult']}x",
                "last_change": f"{pi['last_change']}x", "vac_sog": pi["vac_sog"],
                "l5_l10_szn": f"{pi['l5_avg'] or '-'} / {pi['l10_avg'] or '-'} / {pi['szn_avg'] or '-'}",
                "opp_adj_szn": pi["opp_adj_szn"] or "-",
                "raw_model_proj": round(float(pi.get("raw_lam") or eff_lam), 2),
                "shot_env_tier": pi["shot_env_tier"],
                "home_away": f"{pi['home_avg'] or '-'} / {pi['away_avg'] or '-'}",
                "alpha": pi["alpha"],
                "push_pct": round(p_pu_raw * 100.0, 1) if is_int else 0.0,
            },
        })
    results.sort(key=lambda r: (0 if r["grade"] == "A" else (1 if r["grade"] == "B" else 2), -r["edge_pct"]))
    return results


def sim_goalie_saves(
    proj_sa: float, sv_pct: float, line: float, p_pull: float = 0.035,
    n_sims: int = 25000, rng: Optional[np.random.Generator] = None,
    alpha: float = 0.040,
) -> Tuple[float, float, float, float]:
    if rng is None:
        rng = np.random.default_rng(20261226)
    exp_sv = proj_sa * sv_pct
    n = 1.0 / clip(float(alpha), 0.015, 0.160)
    n_pull = int(round(n_sims * p_pull))
    sims = np.concatenate([
        stats.nbinom.rvs(n, n / (n + max(exp_sv, 1.0)), size=n_sims - n_pull, random_state=rng),
        stats.nbinom.rvs(n, n / (n + max(2.0, exp_sv * 0.42)), size=n_pull, random_state=rng),
    ])
    p_ov = float(np.mean(sims > line))
    p_pu = float(np.mean(sims == line)) if float(line).is_integer() else 0.0
    return exp_sv, p_ov, max(0.0, 1.0 - p_ov - p_pu), p_pu


def _lookup_goalie(gl_idx: Dict[str, Dict[str, Any]], key: str, team: str) -> Optional[Dict[str, Any]]:
    """Shared goalie lookup with team match + last-name consonant-skeleton fallback."""
    tm = norm_team(team)
    gl = gl_idx.get(f"{key}|{tm}") or gl_idx.get(key)
    if gl and gl.get("team") == tm:
        return gl
    last_sk = _skel(key.split()[-1]) if key.split() else ""
    if len(last_sk) >= 3:
        cand = next((v for v in gl_idx.values() if v.get("team") == tm and v.get("key", "").split() and _skel(v["key"].split()[-1]) == last_sk), None)
        if cand:
            return cand
    return gl


def eval_goalie_saves(
    items: List[Dict[str, Any]], gl_idx: Dict[str, Dict[str, Any]], tm_prof: pd.DataFrame,
    season_id: str, std_mult: float, seed: int = 20261226,
    inj_by_team: Optional[Dict[str, List[Dict[str, Any]]]] = None,
    game_cards: Optional[List[Dict[str, Any]]] = None,
    game_ctx: Optional[Dict[int, Dict[str, Any]]] = None,
    sched_info: Optional[Dict[str, Any]] = None,
    team_vac: Optional[Dict[str, Dict[str, float]]] = None,
    pos_sog_mults: Optional[Dict[str, Dict[str, float]]] = None,
    target_date: str = "",
) -> List[Dict[str, Any]]:
    rng = np.random.default_rng(seed)
    g_ctx_by_team: Dict[str, Dict[str, Any]] = {}
    for gc in (game_cards or []):
        gid = gc.get("gid")
        ref_m = float(((game_ctx or {}).get(gid) or {}).get("ref_mult") or 1.0)
        tot_g = float(gc.get("exp_total") or 6.0)
        g_st = str(gc.get("gameState") or gc.get("game_state") or "FUT").upper()
        for tm_k, p_win, p_opp_win, exp_sa in (
            (gc.get("home_abbr"), float(gc.get("p_home_win") or 50.0) / 100.0, float(gc.get("p_away_win") or 50.0) / 100.0, gc.get("exp_away_sog")),
            (gc.get("away_abbr"), float(gc.get("p_away_win") or 50.0) / 100.0, float(gc.get("p_home_win") or 50.0) / 100.0, gc.get("exp_home_sog")),
        ):
            if tm_k:
                g_ctx_by_team[norm_team(tm_k)] = {
                    "p_win": p_win, "p_opp_win": p_opp_win,
                    "ref_mult": ref_m, "exp_total": tot_g, "exp_sa": exp_sa,
                    "game_state": g_st,
                }
    results = []
    for g in items:
        gname, key = str(g["name"]), norm_name(g["name"])
        last = key.split()[-1] if key.split() else key
        team, opp = norm_team(g["team"]), norm_team(g["opp"])
        g_card = g_ctx_by_team.get(team) or {}
        if str(g_card.get("game_state") or "FUT").upper() in ("LIVE", "CRIT", "FINAL", "OFF"):
            continue
        if _nhl_player_inj_status(inj_by_team, team, key) == "OUT":
            continue
        home, line, ltype = bool(g.get("home", True)), float(g["line"]), str(g.get("type") or "Standard")
        has_ml = (g.get("ml_team") is not None and g.get("ml_opp") is not None)
        ml_t = float(g["ml_team"]) if has_ml else -110.0
        ml_o = float(g["ml_opp"]) if has_ml else -110.0
        total = float(g_card.get("exp_total") or g.get("total") or 6.0)
        gl = _lookup_goalie(gl_idx, key, team)
        pid = gl["pid"] if gl else None
        prior_sv = GOALIE_PRIORS.get(last, 0.892)
        has_mp = bool(gl and gl["sa"] >= 120)
        true_sv = clip(min(gl["sa"] / 900.0, 0.80) * gl["sv_pct"] + (1.0 - min(gl["sa"] / 900.0, 0.80)) * prior_sv, 0.855, 0.930) if (has_mp and gl) else prior_sv
        pt, po = devig_shin(am_to_prob(ml_t), am_to_prob(ml_o))
        # Avoid double-blending DK ML when game_card already blends ML; avoid diluting game_card with fake -110/-110!
        if g_card.get("p_opp_win") is not None:
            p_opp_win = float(g_card["p_opp_win"])
        else:
            p_opp_win = po
        s_rest = (sched_info or {}).get("team_rest_days") or {}
        s_dens = (sched_info or {}).get("team_density") or {}
        tm_rest_d = int(s_rest.get(team) if s_rest.get(team) is not None else 2)
        opp_rest_d = int(s_rest.get(opp) if s_rest.get(opp) is not None else 2)
        tm_3in4 = bool((s_dens.get(team) or {}).get("3in4"))
        opp_3in4 = bool((s_dens.get(opp) or {}).get("3in4"))
        ref_mult = float(g_card.get("ref_mult") or 1.0)
        tm_def_pen = float(((team_vac or {}).get(team) or {}).get("def_pen", 0.0))
        opp_off_pen = float(((team_vac or {}).get(opp) or {}).get("off_pen", 0.0))
        senv = compute_matchup_shot_env(
            opp, team, (not home), tm_prof,
            ref_mult=ref_mult, p_atk_win=p_opp_win,
            atk_rest=opp_rest_d, def_rest=tm_rest_d,
            atk_3in4=opp_3in4, def_3in4=tm_3in4,
            atk_off_pen=opp_off_pen, def_def_pen=tm_def_pen,
            total_goals=total, pos_sog_mults=pos_sog_mults,
        )
        proj_sa = float(senv["exp_sog"])
        opp_hd_m = 0.0
        if not tm_prof.empty and opp in tm_prof.index and "hd_pct" in tm_prof.columns:
            opp_hd_m = clip((float(tm_prof.loc[opp]["hd_pct"]) - 0.50) * 0.09, -0.012, 0.012)
        true_sv = clip(true_sv - opp_hd_m, 0.850, 0.932)
        p_pull = clip(0.025 + max(0.0, p_opp_win - 0.50) * 0.08, 0.020, 0.065)
        logs = fetch_goalie_gamelog(pid, season_id) if pid else []
        healthy_sv = [x["saves"] for x in logs if x["toi"] >= 50.0]
        if len(healthy_sv) < 5:
            healthy_sv = [x["saves"] for x in logs if x["toi"] >= 30.0]
        gl_alpha = fit_nhl_eb_alpha(healthy_sv, 0.040, prior_n=14.0)
        # Flag goalie B2B start risk (accepts YYYY-MM-DD or YYYYMMDD, falls back to target_date, scans up to date!)
        g_b2b = False
        _raw_bdt = re.sub(r"[^0-9]", "", str(g.get("date") or target_date or ""))[:8]
        if logs and len(_raw_bdt) == 8:
            try:
                _b_dt_obj = datetime.strptime(_raw_bdt, "%Y%m%d")
                _b_iso = _b_dt_obj.strftime("%Y-%m-%d")
                _prev_d = (_b_dt_obj - timedelta(days=1)).strftime("%Y-%m-%d")
                _elig_g = [x for x in logs if str(x.get("date") or "") <= _b_iso]
                g_b2b = any(x.get("date") == _prev_d and x.get("toi", 0) >= 20.0 for x in _elig_g[-3:])
            except Exception:
                g_b2b = False
        exp_sv, p_ov, p_un, p_pu = sim_goalie_saves(proj_sa, true_sv, line, p_pull=p_pull, rng=rng, alpha=gl_alpha)
        _non_push_g = max(1.0 - p_pu, 1e-4)
        _p_ov_cond = clip(p_ov / _non_push_g, 0.01, 0.99)
        _p_un_cond = clip(p_un / _non_push_g, 0.01, 0.99)
        _bk_g = str(g.get("book") or "PrizePicks")
        _ov_pr_g = float(g.get("over_price") if g.get("over_price") is not None else g.get("price") or -118)
        _un_pr_g = float(g.get("under_price") if g.get("under_price") is not None else g.get("price") or -118)
        if _bk_g in ("FanDuel", "DraftKings", "DK", "Kalshi", "Polymarket", "Novig") and ltype == "Standard" and g.get("over_price") is not None and g.get("under_price") is not None:
            _anc_ov_g, _anc_un_g = devig_shin(am_to_prob(_ov_pr_g), am_to_prob(_un_pr_g))
            _mult_ov = 1.0 + _american_win_units(_ov_pr_g)
            _mult_un = 1.0 + _american_win_units(_un_pr_g)
        else:
            _anc_ov_g = _anc_un_g = clip((1.0 / max(std_mult, 1.05)) / 1.086, 0.15, 0.80)
            _mult_ov = _mult_un = std_mult
        cal_ov = clip(blend_log_odds(_p_ov_cond, _anc_ov_g, 0.45) * _non_push_g, 0.01, 0.92)
        cal_un = clip(blend_log_odds(_p_un_cond, _anc_un_g, 0.45) * _non_push_g, 0.01, 0.92)
        ev_ov, ev_un = cal_ov * _mult_ov + p_pu - 1.0, cal_un * _mult_un + p_pu - 1.0
        if ltype in ("Goblin", "Demon") or ev_ov >= ev_un:
            side, best_p, best_ev, raw_p, _use_pr, _use_mult, _use_anc = "OVER", cal_ov, ev_ov, p_ov, _ov_pr_g, _mult_ov, _anc_ov_g
        else:
            side, best_p, best_ev, raw_p, _use_pr, _use_mult, _use_anc = "UNDER", cal_un, ev_un, p_un, _un_pr_g, _mult_un, _anc_un_g
        cush = (exp_sv - line) if side == "OVER" else (line - exp_sv)
        grade = "A" if (has_mp and best_ev >= CORE_SAVE_EV and cush >= CORE_SAVE_CUSHION) else ("B" if (best_ev >= LEAN_SAVE_EV and cush >= 0.85) else "PASS")
        l10 = [x["saves"] for x in logs[-10:] if x["toi"] >= 30.0]
        l10d = [x["date"][5:] for x in logs[-10:] if x["toi"] >= 30.0]
        results.append({
            "market": "SAVES", "type": ltype, "board_date": str(g.get("date") or ""),
            "book": _bk_g,
            "player": gname, "pid": pid, "pos": "G", "team": team, "opp": opp,
            "matchup": f"{team} {'vs' if home else '@'} {opp}",
            "headshot_url": headshot_url(pid, team, season_id),
            "line": line, "side": side, "price": int(round(_use_pr)),
            "proj": round(exp_sv, 2), "cushion": round(cush, 2),
            "win_prob_pct": round(best_p * 100.0, 1), "imp_prob_pct": round(100.0 / _use_mult, 1),
            "pooled_win_prob": round(best_p, 4), "raw_win_prob": round(raw_p, 4), "mkt_prob_devig": round(_use_anc, 4),
            "robust_ev_pct": round(raw_p * 100.0, 1), "edge_pct": round(best_ev * 100.0, 1),
            "fair_odds": fmt_american(1.0 / max(best_p, 0.01)),
            "grade": grade, "tier": "CORE" if grade == "A" else ("LEAN" if grade == "B" else "PASS"),
            "source": f"MP {gl['gp']}GP" if (has_mp and gl) else "PRIOR",
            "caution": bool(g_b2b), "caution_note": "Goalie B2B start risk" if g_b2b else "", "last10": l10, "last10_dates": l10d,
            "detail": {
                "proj_sa": round(proj_sa, 1),
                "true_sv_pct": round(true_sv, 3),
                "gsax": gl["gsax"] if gl else 0.0,
                "p_pull_pct": round(p_pull * 100.0, 1),
                "opp_sf_pg": f"{senv['atk_sf_pg']}/g",
                "tm_sga_pg": f"{senv['def_sga_pg']}/g (#{senv['def_sga_rank']} · {senv['tier']})",
                "shot_env_tier": senv["tier"],
                "opp_ev_sf60": f"{senv['atk_ev_sf60']}/60",
                "tm_ev_sa60": f"{senv['def_ev_sa60']}/60",
                "opp_pp_sf60": f"{senv['atk_pp_sf60']}/60",
                "tm_pk_sa60": f"{senv['def_pk_sa60']}/60",
                "tm_blk_pct": f"{senv['def_blk_pct']}%",
                "h_a_mult": f"{senv['ha_mult']}x",
                "ref_pp": f"{senv['ref_pp_mult']}x",
                "fatigue_mult": f"{senv['fat_mult']}x",
                "tm_rest_days": tm_rest_d,
                "b2b_flag": "YES" if g_b2b else "NO",
                "trend_mult": f"{senv['trend_mult']}x",
            },
        })
    results.sort(key=lambda r: (0 if r["grade"] == "A" else (1 if r["grade"] == "B" else 2), -r["edge_pct"]))
    return results


def build_extra_prop_projections(
    slate_games: List[Dict[str, Any]], sk_idx: Dict[str, Dict[str, Any]],
    blk_pg: Dict[str, float], season_id: str,
) -> List[Dict[str, Any]]:
    """
    Expanded free NHL prop projections (POINTS, GOALS, ASSISTS, BLOCKS) using MoneyPuck
    `I_F_xGoals`, `I_F_goals`, `I_F_primaryAssists+secondaryAssists`, `I_F_points` + real NHL `blockedShots`!
    """
    teams_on_slate: Dict[str, Tuple[str, bool]] = {}
    for sg in slate_games:
        teams_on_slate[sg["home"]] = (sg["away"], True)
        teams_on_slate[sg["away"]] = (sg["home"], False)
    seen_pid = set()
    rows: List[Dict[str, Any]] = []
    for v in sk_idx.values():
        pid = v["pid"]
        tm = v["team"]
        if pid in seen_pid or tm not in teams_on_slate or v["gp"] < 10 or v["toi_pg"] < 12.5:
            continue
        seen_pid.add(pid)
        opp, is_h = teams_on_slate[tm]
        # Blend actual goals with xGoals (70/30) to tame hot/cold finishing streaks!
        proj_g = round(0.65 * v.get("goals_pg", 0.0) + 0.35 * v.get("xg_pg", 0.0), 2)
        proj_a = round(v.get("assists_pg", 0.0), 2)
        proj_pts = round(proj_g + proj_a, 2)
        p_goal = round(1.0 - math.exp(-max(proj_g, 0.01)), 3)
        p_pt = round(1.0 - math.exp(-max(proj_pts, 0.01)), 3)
        blks = round(float(blk_pg.get(str(pid), 1.4 if v["pos"] == "D" else 0.6)), 2)
        rows.append({
            "player": v["name"], "pid": pid, "team": tm, "opp": opp,
            "matchup": f"{tm} {'vs' if is_h else '@'} {opp}", "pos": v["pos"],
            "headshot_url": headshot_url(pid, tm, season_id),
            "proj_pts": proj_pts, "p_point_pct": round(p_pt * 100.0, 1),
            "proj_g": proj_g, "p_goal_pct": round(p_goal * 100.0, 1),
            "proj_a": proj_a, "proj_blk": blks,
        })
    rows.sort(key=lambda x: -x["proj_pts"])
    return rows[:45]


def build_correlated_stacks(props: List[Dict[str, Any]], games: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
    """Joint 10,000-trial Gaussian-copula NHL SGP stacks linking shared game pace, OT & PP volume!"""
    ab = [p for p in props if p["grade"] in ("A", "B") and "VERIFY STRIKE" not in p.get("caution_note", "")]
    rng = np.random.default_rng(20261226)
    stacks: List[Dict[str, Any]] = []
    for i in range(len(ab)):
        for j in range(i + 1, len(ab)):
            a, b = ab[i], ab[j]
            if a["team"] != b["team"] or a["player"] == b["player"]:
                continue
            same_dir = (a["side"] == b["side"])
            rho = 0.28 if (same_dir and a["market"] == b["market"] == "SOG") else (0.22 if same_dir else -0.16)
            if rho <= 0:
                continue
            # Joint bivariate normal copula 10,000 trials (exact probability, not naive shortcut!)
            pa, pb = clip(a["win_prob_pct"] / 100.0, 0.05, 0.95), clip(b["win_prob_pct"] / 100.0, 0.05, 0.95)
            z1 = rng.standard_normal(10000)
            z2 = rho * z1 + math.sqrt(max(1e-6, 1.0 - rho * rho)) * rng.standard_normal(10000)
            ta, tb = stats.norm.ppf(pa), stats.norm.ppf(pb)
            jp = float(np.mean((z1 <= ta) & (z2 <= tb)))
            stacks.append({
                "matchup": a["matchup"],
                "leg1": f"{a['player']} {a['side']} {a['line']} {a['market']}",
                "leg2": f"{b['player']} {b['side']} {b['line']} {b['market']}",
                "rho": round(rho, 2), "fair_prob_pct": round(jp * 100.0, 1),
                "fair_odds": fmt_american(1.0 / max(jp, 0.01)),
            })
    stacks.sort(key=lambda x: -x["fair_prob_pct"])
    return stacks[:5]


# =============================================================================
# 7. HISTORY LOGGING, AUTO-GRADING, CLV, DISCORD & LIVE
# =============================================================================
def _american_win_units(odds: float) -> float:
    o = float(odds)
    if o > 0:
        return o / 100.0
    if o < 0:
        return 100.0 / abs(o)
    return 1.0


def _nhl_pid_cache_path() -> str:
    return os.path.join(BASE_DIR, "cache", "nhl_player_pids.json")


def _load_nhl_pid_cache() -> Dict[str, int]:
    p = _nhl_pid_cache_path()
    out: Dict[str, int] = {}
    if os.path.exists(p):
        try:
            for k, v in (json.load(open(p, encoding="utf-8")) or {}).items():
                if v:
                    out[norm_name(k)] = int(v)
        except Exception:
            pass
    if os.path.exists(NHL_JSON):
        try:
            for pr in (json.load(open(NHL_JSON, encoding="utf-8")).get("props") or []):
                if pr.get("pid") and pr.get("player"):
                    out[norm_name(pr["player"])] = int(pr["pid"])
        except Exception:
            pass
    return out


def _save_nhl_pid_cache(mp: Dict[str, int]) -> None:
    try:
        os.makedirs(os.path.join(BASE_DIR, "cache"), exist_ok=True)
        with open(_nhl_pid_cache_path(), "w", encoding="utf-8") as f:
            json.dump(mp, f, indent=2)
    except OSError:
        pass


def _lookup_nhl_pid_remote(player_name: str) -> Optional[int]:
    """Fallback lookup via free NHL athlete search API when player isn't on today's slate."""
    try:
        import urllib.parse
        import urllib.request
        q = urllib.parse.quote(str(player_name or "").strip())
        if not q:
            return None
        url = f"https://search.d3.nhle.com/api/v1/search/athlete?culture=en-us&limit=5&q={q}"
        req = urllib.request.Request(url, headers={"User-Agent": "GreenCheckNHL/1.0"})
        with urllib.request.urlopen(req, timeout=8) as resp:
            items = json.loads(resp.read().decode("utf-8", errors="ignore"))
        tgt = norm_name(player_name)
        tgt_sk = _skel(tgt)
        for it in (items or []):
            nm = norm_name(it.get("name") or "")
            if nm == tgt and it.get("playerId"):
                return int(it["playerId"])
        # Only accept skeleton match (never blindly return unrelated items[0]!)
        if len(tgt_sk) >= 6:
            for it in (items or []):
                nm = norm_name(it.get("name") or "")
                if _skel(nm) == tgt_sk and it.get("playerId"):
                    return int(it["playerId"])
    except Exception:
        return None
    return None


def auto_grade_pending(season_id: str) -> int:
    """Auto-grade BOTH pending nhl_history.csv (props) AND nhl_game_history.csv (full game + 1P!)."""
    graded = 0
    # 1) Player props (TOI / SOG / SAVES) with persistent PID cache + remote fallback + ET dates!
    if os.path.exists(PROP_HIST):
        rows = list(csv.DictReader(open(PROP_HIST, "r", encoding="utf-8", newline="")))
        changed = False
        name_pid = _load_nhl_pid_cache()
        pid_dirty = False
        today_et = datetime.now(ET_TZ).strftime("%Y-%m-%d")
        for r in rows:
            if str(r.get("result") or "").upper() not in ("", "PENDING"):
                continue
            p_raw_id = str(r.get("pid") or "").strip()
            pid = int(p_raw_id) if p_raw_id.isdigit() else name_pid.get(norm_name(r.get("player")))
            if not pid:
                pid = _lookup_nhl_pid_remote(str(r.get("player") or ""))
                if pid:
                    name_pid[norm_name(r.get("player"))] = int(pid)
                    r["pid"] = str(pid)
                    pid_dirty = True
                    changed = True
            if not pid:
                continue
            if not p_raw_id:
                r["pid"] = str(pid)
                changed = True
            dt, mkt, val = str(r.get("date") or ""), str(r.get("market") or ""), None
            glogs_ok = False
            g_toi = 0.0
            if mkt == "SAVES":
                _gl_list = fetch_goalie_gamelog(pid, season_id)
                glogs_ok = len(_gl_list) > 0
                for g in _gl_list:
                    if g["date"] == dt:
                        g_toi = float(g.get("toi") or 0.0)
                        if g_toi > 0:
                            val = g["saves"]
            else:
                _pl_list = fetch_player_gamelog(pid, season_id)
                glogs_ok = len(_pl_list) > 0
                for g in _pl_list:
                    if g["date"] == dt:
                        g_toi = float(g.get("toi") or 0.0)
                        if g_toi > 0:
                            val = g["toi"] if mkt == "TOI" else g["sog"]
            if val is None:
                # Only auto-VOID if gamelog actually loaded (not a transient API outage!) and date is strictly before TODAY ET
                if glogs_ok and dt and dt < today_et:
                    r["actual"], r["result"], r["pnl_units"] = "DNP", "VOID", "0.00"
                    changed, graded = True, graded + 1
                continue
            line, side = float(r["line"]), str(r["side"]).upper()
            res = "P" if abs(val - line) < 1e-6 else ("W" if ((side == "OVER" and val > line) or (side == "UNDER" and val < line)) else "L")
            ltype = str(r.get("type") or "Standard")
            bk = str(r.get("book") or "")
            price_v = float(r.get("price") or -118)
            _pp_mode_g = str(load_board().get("pp_mode") or "power2")
            _std_m_g = float(PP_MULT_PRESETS.get(_pp_mode_g, math.sqrt(3.0)))
            mult = (1.0 + _american_win_units(price_v)) if (bk in ("FanDuel", "DraftKings", "DK", "Kalshi", "Polymarket", "Novig") and ltype == "Standard") else leg_multiplier_for_line(ltype, price_v, _std_m_g)
            r["actual"], r["result"] = f"{val:.2f}", res
            r["actual_toi"] = f"{g_toi:.2f}"
            r["pnl_units"] = "0.00" if res == "P" else (f"{mult - 1.0:.2f}" if res == "W" else "-1.00")
            changed, graded = True, graded + 1
        if pid_dirty or name_pid:
            _save_nhl_pid_cache(name_pid)
        if changed and rows:
            all_fn = list(rows[0].keys())
            for _req_col in ("pid", "actual_toi"):
                if _req_col not in all_fn:
                    all_fn.append(_req_col)
            with open(PROP_HIST, "w", encoding="utf-8", newline="") as f:
                w = csv.DictWriter(f, fieldnames=all_fn, extrasaction="ignore")
                w.writeheader()
                w.writerows(rows)

    # 2) Game lines (ML, PUCKLINE, TOTAL, 1P_TOT, 1P_ML, 1P_SPR) from official NHL schedule + landing 1P scores!
    if os.path.exists(GAME_HIST):
        grows = list(csv.DictReader(open(GAME_HIST, "r", encoding="utf-8", newline="")))
        gchanged = False
        sched_cache: Dict[str, Dict[str, Dict[str, Any]]] = {}
        for r in grows:
            if r.get("result") != "PENDING" or "@" not in r.get("matchup", ""):
                continue
            dt = str(r.get("date") or "")
            mu = r["matchup"]
            away, home = mu.split("@", 1)
            if dt not in sched_cache:
                sched_cache[dt] = {}
                sb = http_get_json(f"{NHL_API}/schedule/{dt}", cache_name=f"grade_sched_{dt}.json", ttl=900) or {}
                for day in sb.get("gameWeek", []):
                    if day.get("date") != dt:
                        continue
                    for g in day.get("games", []):
                        if g.get("gameState") in ("OFF", "FINAL"):
                            at = norm_team(g.get("awayTeam", {}).get("abbrev"))
                            ht = norm_team(g.get("homeTeam", {}).get("abbrev"))
                            hs = g.get("homeTeam", {}).get("score")
                            as_ = g.get("awayTeam", {}).get("score")
                            if hs is not None and as_ is not None:
                                sched_cache[dt][f"{at}@{ht}"] = {"gid": int(g["id"]), "home_score": int(hs), "away_score": int(as_)}
            fin = sched_cache[dt].get(mu)
            if not fin:
                continue
            hs, as_ = fin["home_score"], fin["away_score"]
            mkt, pk = str(r.get("market") or ""), str(r.get("pick") or "")
            res: Optional[str] = None
            if mkt == "ML":
                winner = home if hs > as_ else away
                res = "W" if pk.startswith(winner) else "L"
            elif mkt == "PUCKLINE":
                m_l = re.search(r"([+-]?[0-9]+(?:\.[0-9]+)?)$", pk)
                if m_l:
                    sp = float(m_l.group(1))
                    diff = (hs - as_) if pk.startswith(home) else (as_ - hs)
                    adj = diff + sp
                    res = "P" if abs(adj) < 1e-6 else ("W" if adj > 0 else "L")
            elif mkt == "TOTAL":
                m_t = re.search(r"([0-9]+(?:\.[0-9]+)?)$", pk)
                if m_t:
                    tl, tot = float(m_t.group(1)), hs + as_
                    res = "P" if abs(tot - tl) < 1e-6 else ("W" if ((pk.startswith("Over") and tot > tl) or (pk.startswith("Under") and tot < tl)) else "L")
            elif mkt in ("1P_TOT", "1P_ML", "1P_SPR"):
                ld = http_get_json(f"{NHL_API}/gamecenter/{fin['gid']}/landing", cache_name=f"grade_ld_{fin['gid']}.json", ttl=86400) or {}
                summary_blk = ld.get("summary") or {}
                scoring_list = summary_blk.get("scoring")
                if isinstance(scoring_list, list):
                    p1 = next((p for p in scoring_list if p.get("periodDescriptor", {}).get("number") == 1), None)
                    # Missing period-1 entry on a completed game means a scoreless 0-0 1st period!
                    goals_p1 = (p1.get("goals") or []) if p1 is not None else []
                    h1 = sum(1 for gl in goals_p1 if norm_team(gl.get("teamAbbrev", {}).get("default")) == home)
                    a1 = sum(1 for gl in goals_p1 if norm_team(gl.get("teamAbbrev", {}).get("default")) == away)
                    if mkt == "1P_TOT":
                        m_t = re.search(r"([0-9]+(?:\.[0-9]+)?)$", pk)
                        if m_t:
                            tl, t1 = float(m_t.group(1)), h1 + a1
                            res = "P" if abs(t1 - tl) < 1e-6 else ("W" if (("Over" in pk and t1 > tl) or ("Under" in pk and t1 < tl)) else "L")
                    elif mkt == "1P_ML":
                        if h1 == a1:
                            res = "P"
                        else:
                            res = "W" if ((home in pk and h1 > a1) or (away in pk and a1 > h1)) else "L"
                    elif mkt == "1P_SPR":
                        m_s = re.search(r"([+-][0-9]+(?:\.[0-9]+)?)$", pk)
                        if m_s:
                            sp = float(m_s.group(1))
                            diff1 = (h1 - a1) if home in pk else (a1 - h1)
                            adj1 = diff1 + sp
                            res = "P" if abs(adj1) < 1e-6 else ("W" if adj1 > 0 else "L")
            if res is not None:
                r["result"] = res
                r["pnl_units"] = "0.00" if res == "P" else (f"{_american_win_units(float(r.get('odds') or -110)):.2f}" if res == "W" else "-1.00")
                gchanged, graded = True, graded + 1
        if gchanged and grows:
            with open(GAME_HIST, "w", encoding="utf-8", newline="") as f:
                w = csv.DictWriter(f, fieldnames=list(grows[0].keys()), extrasaction="ignore")
                w.writeheader()
                w.writerows(grows)
    return graded


def _log_nhl_history(target_date: str, props: List[Dict[str, Any]], games: List[Dict[str, Any]]) -> None:
    p_fields = [
        "date", "market", "type", "player", "team", "matchup", "side", "line", "price", "proj",
        "win_prob_pct", "edge_pct", "grade", "actual", "result", "pnl_units",
        "closing_odds", "clv_pp", "book", "raw_win_prob", "mkt_prob_devig",
        "book_spread", "n_games", "proj_toi", "actual_toi", "is_sniper", "pooled_win_prob", "pid", "clv_line_pts",
    ]
    pid_cache = _load_nhl_pid_cache()
    rows_p = list(csv.DictReader(open(PROP_HIST, "r", encoding="utf-8", newline=""))) if os.path.exists(PROP_HIST) else []
    ex_p = {(x.get("date"), x.get("player"), x.get("market"), x.get("side"), x.get("line")) for x in rows_p}
    added_p = 0
    for pr in props:
        if pr.get("pid") and pr.get("player"):
            pid_cache[norm_name(pr["player"])] = int(pr["pid"])
        if pr["grade"] not in ("A", "B"):
            continue
        if str(pr.get("pick_bucket") or "").upper() in ("SKIP", "PAPER"):
            continue
        dt_k = pr.get("board_date") or f"{target_date[:4]}-{target_date[4:6]}-{target_date[6:8]}"
        sig = (dt_k, pr["player"], pr["market"], pr["side"], str(pr["line"]))
        if sig in ex_p:
            continue
        rows_p.append({
            "date": dt_k, "market": pr["market"], "type": pr["type"], "player": pr["player"],
            "team": pr["team"], "matchup": pr["matchup"], "side": pr["side"], "line": pr["line"],
            "price": pr["price"], "proj": pr["proj"], "win_prob_pct": pr["win_prob_pct"],
            "edge_pct": pr["edge_pct"], "grade": pr["grade"], "actual": "", "result": "PENDING", "pnl_units": "",
            "closing_odds": "", "clv_pp": "", "book": str(pr.get("book") or ""),
            "raw_win_prob": pr.get("raw_win_prob", ""), "pooled_win_prob": pr.get("pooled_win_prob", ""),
            "mkt_prob_devig": pr.get("mkt_prob_devig", ""), "book_spread": "", "n_games": "",
            "proj_toi": pr["proj"] if pr["market"] == "TOI" else "", "actual_toi": "", "is_sniper": pr.get("is_sniper", ""),
            "pid": str(pr.get("pid") or ""),
        })
        ex_p.add(sig)
        added_p += 1
    if pid_cache:
        _save_nhl_pid_cache(pid_cache)
    if added_p or not os.path.exists(PROP_HIST):
        with open(PROP_HIST, "w", encoding="utf-8", newline="") as f:
            w = csv.DictWriter(f, fieldnames=p_fields, extrasaction="ignore")
            w.writeheader()
            w.writerows(rows_p)

    g_fields = [
        "date", "event_id", "matchup", "market", "pick", "odds", "venue", "win_prob_pct",
        "edge_pct", "grade", "closing_odds", "clv_pp", "result", "pnl_units",
        "raw_win_prob", "mkt_prob_devig", "is_sniper", "pooled_win_prob",
    ]
    rows_g = list(csv.DictReader(open(GAME_HIST, "r", encoding="utf-8", newline=""))) if os.path.exists(GAME_HIST) else []
    ex_g = {(x.get("date"), x.get("matchup"), x.get("market"), x.get("pick")) for x in rows_g}
    dt_iso = f"{target_date[:4]}-{target_date[4:6]}-{target_date[6:8]}"
    added_g = 0
    for gm in games:
        if gm["grade"] not in ("A", "B"):
            continue
        if str(gm.get("pick_bucket") or "").upper() in ("SKIP", "PAPER"):
            continue
        sig = (dt_iso, gm["matchup"], gm["market"], gm["pick"])
        if sig in ex_g:
            continue
        rows_g.append({
            "date": dt_iso, "event_id": gm["event_id"], "matchup": gm["matchup"], "market": gm["market"],
            "pick": gm["pick"], "odds": gm["odds"], "venue": gm["best_venue"],
            "win_prob_pct": gm["win_prob_pct"], "edge_pct": gm["edge_pct"], "grade": gm["grade"],
            "closing_odds": "", "clv_pp": "", "result": "PENDING", "pnl_units": "",
            "raw_win_prob": gm.get("raw_win_prob", ""), "mkt_prob_devig": gm.get("mkt_prob_devig", ""),
            "is_sniper": gm.get("is_gl_sniper", ""), "pooled_win_prob": gm.get("pooled_win_prob", ""),
        })
        ex_g.add(sig)
        added_g += 1
    if added_g or not os.path.exists(GAME_HIST):
        with open(GAME_HIST, "w", encoding="utf-8", newline="") as f:
            w = csv.DictWriter(f, fieldnames=g_fields, extrasaction="ignore")
            w.writeheader()
            w.writerows(rows_g)


def _read_record_summary() -> Dict[str, Any]:
    w = l = p = 0
    units, cum = 0.0, []
    for path in (PROP_HIST, GAME_HIST):
        if not os.path.exists(path):
            continue
        for r in csv.DictReader(open(path, "r", encoding="utf-8", newline="")):
            res = str(r.get("result") or "").upper()
            if res == "W":
                w += 1
            elif res == "L":
                l += 1
            elif res == "P":
                p += 1
            else:
                continue
            units += float(r.get("pnl_units") or 0.0)
            cum.append(round(units, 2))
    return {"w": w, "l": l, "p": p, "units": round(units, 2), "curve": cum}


def format_discord_ansi(slate_label: str, props: List[Dict[str, Any]], rec: Dict[str, Any]) -> str:
    RST, BOLD, CYAN, GREEN, RED, YELLOW, GRAY = "\u001b[0m", "\u001b[1m", "\u001b[1;36m", "\u001b[1;32m", "\u001b[1;31m", "\u001b[1;33m", "\u001b[0;37m"
    std = [x for x in props if x["type"] == "Standard" and x["grade"] in ("A", "B")]
    rec_s = f" | REC {rec['w']}-{rec['l']}-{rec['p']} ({rec['units']:+.2f}u)" if (rec["w"] + rec["l"]) else ""
    out = ["```ansi", f"{CYAN}NHL +EV MODEL — {slate_label}{rec_s}{RST}", f"{GRAY}--------------------------------------------------{RST}"]
    core = [x for x in std if x["grade"] == "A"]
    lean = [x for x in std if x["grade"] == "B"]
    def _row(r: Dict[str, Any]) -> str:
        pc = GREEN if r["side"] == "OVER" else RED
        u = "m" if r["market"] == "TOI" else ""
        return f"{BOLD}{r['player']:<18}{RST} {GRAY}{r['matchup']:<11}{RST} {pc}{r['side']} {r['line']:g}{u:<4} {r['market']:<5}{RST} {GRAY}Proj {r['proj']:<5}{RST} {YELLOW}{r['edge_pct']:+.1f}% EV{RST}"
    if core:
        out.append(f"{GREEN}CORE PLAYS{RST}")
        out.extend(_row(x) for x in core)
        out.append("")
    if lean:
        out.append(f"{YELLOW}STRONG LEANS{RST}")
        out.extend(_row(x) for x in lean[:10])
    if not core and not lean:
        out.append(f"{GRAY}No qualifying Standard plays today.{RST}")
    out.append("```")
    return "\n".join(out)


def capture_closing_clv(target_date: str) -> None:
    """Lock closing odds & CLV (pp) across ALL 6 NHL markets (ML, Puckline, Total, 1P ML/Spr/Tot)."""
    if not os.path.exists(GAME_HIST):
        print("[NHL CLV] No nhl_game_history.csv yet.")
        return
    kal = fetch_kalshi_nhl_markets(target_date)
    espn = fetch_espn_nhl_odds(target_date)
    rows = list(csv.DictReader(open(GAME_HIST, "r", encoding="utf-8", newline="")))
    dt_iso = f"{target_date[:4]}-{target_date[4:6]}-{target_date[6:8]}"
    updated = 0
    for r in rows:
        if r.get("date") != dt_iso or r.get("closing_odds") or "@" not in r.get("matchup", ""):
            continue
        mu = r["matchup"]
        away, home = mu.split("@", 1)
        mkt, pk, c_o = str(r.get("market") or ""), str(r.get("pick") or ""), None
        logged_vn = str(r.get("venue") or "").strip().lower()
        dk = (espn.get(mu) or {}).get("dk") or {}
        if mkt == "ML":
            if logged_vn in ("dk", "draftkings"):
                c_o = dk.get("ml_home") if pk.startswith(home) else dk.get("ml_away")
            else:
                if logged_vn not in ("kalshi",):
                    c_o = dk.get("ml_home") if pk.startswith(home) else dk.get("ml_away")
                for km in kal["ml"]:
                    if _match_kalshi_game_code(km["ticker"], away, home):
                        suf = KALSHI_TO_CANON.get(km["ticker"].split("-")[-1], norm_team(km["ticker"].split("-")[-1]))
                        if (pk.startswith(home) and suf == home) or (pk.startswith(away) and suf == away):
                            c_o = prob_to_am(_kalshi_fee_p(km["yes_ask"]))
        elif mkt == "PUCKLINE":
            m_sp = re.search(r"([+-][0-9]+(?:\.[0-9]+)?)$", pk)
            pk_line = float(m_sp.group(1)) if m_sp else None
            dk_h_ln = dk.get("spr_home_line")
            if logged_vn in ("dk", "draftkings") or not logged_vn:
                if pk_line is not None and dk_h_ln is not None:
                    if pk.startswith(home) and dk.get("spr_home_odds") is not None and abs(float(dk_h_ln) - pk_line) < 0.01:
                        c_o = dk["spr_home_odds"]
                    elif pk.startswith(away) and dk.get("spr_away_odds") is not None and abs(-float(dk_h_ln) - pk_line) < 0.01:
                        c_o = dk["spr_away_odds"]
        elif mkt == "TOTAL":
            m_t = re.search(r"([0-9]+(?:\.[0-9]+)?)$", pk)
            tl = float(m_t.group(1)) if m_t else None
            if logged_vn in ("dk", "draftkings") or not logged_vn:
                if tl is not None and dk.get("total_line") is not None and abs(float(dk["total_line"]) - tl) < 0.01:
                    c_o = dk.get("total_over_odds") if pk.startswith("Over") else dk.get("total_under_odds")
            if logged_vn not in ("dk", "draftkings"):
                for km in kal["total"]:
                    if tl is None or not _match_kalshi_game_code(km["ticker"], away, home):
                        continue
                    ms = re.search(r"Over\s+([0-9]+(?:\.[0-9]+)?)", km["title"], re.I)
                    if ms and abs(float(ms.group(1)) - tl) < 0.01:
                        if pk.startswith("Over"):
                            c_o = prob_to_am(_kalshi_fee_p(km["yes_ask"]))
                        elif km.get("no_ask"):
                            c_o = prob_to_am(_kalshi_fee_p(km["no_ask"]))
        elif mkt == "1P_TOT":
            for km in kal["1p_total"]:
                if not _match_kalshi_game_code(km["ticker"], away, home):
                    continue
                ms = re.search(r"Over\s+([0-9]+(?:\.[0-9]+)?)", km["title"], re.I)
                if ms and abs(float(ms.group(1)) - 1.5) < 0.01:
                    if "Over" in pk:
                        c_o = prob_to_am(km["yes_ask"])
                    elif km.get("no_ask"):
                        c_o = prob_to_am(km["no_ask"])
        elif mkt == "1P_ML":
            for km in kal["1p_ml"]:
                if _match_kalshi_game_code(km["ticker"], away, home):
                    suf = KALSHI_TO_CANON.get(km["ticker"].split("-")[-1], norm_team(km["ticker"].split("-")[-1]))
                    if (home in pk and suf == home) or (away in pk and suf == away):
                        c_o = prob_to_am(km["yes_ask"])
        elif mkt == "1P_SPR":
            for km in kal["1p_spread"]:
                if _match_kalshi_game_code(km["ticker"], away, home):
                    sm = re.match(r"([A-Z]+)", km["ticker"].split("-")[-1])
                    if sm:
                        canon = KALSHI_TO_CANON.get(sm.group(1), norm_team(sm.group(1)))
                        if (home in pk and canon == home) or (away in pk and canon == away):
                            if "+" in pk and km.get("no_ask"):
                                c_o = prob_to_am(_kalshi_fee_p(km["no_ask"]))
                            else:
                                c_o = prob_to_am(_kalshi_fee_p(km["yes_ask"]))
                        elif (home in pk or away in pk) and "+" in pk and km.get("no_ask"):
                            c_o = prob_to_am(_kalshi_fee_p(km["no_ask"]))
        if c_o is not None:
            r["closing_odds"] = str(int(round(c_o)))
            r["clv_pp"] = f"{(am_to_prob(c_o) - am_to_prob(float(r['odds']))) * 100.0:+.2f}"
            updated += 1
    if updated:
        with open(GAME_HIST, "w", encoding="utf-8", newline="") as f:
            w = csv.DictWriter(f, fieldnames=list(rows[0].keys()))
            w.writeheader()
            w.writerows(rows)
    print(f"[NHL CLV] Locked {updated} closing line(s) for {dt_iso} across 6 markets (0 Odds API credits).")


def show_live_games() -> None:
    ds = f"{datetime.now(ET_TZ):%Y-%m-%d}"
    sb = http_get_json(f"{NHL_API}/schedule/{ds}", cache_name="", ttl=0) or {}
    live = [g for d in sb.get("gameWeek", []) if d.get("date") == ds for g in d.get("games", []) if g.get("gameState") in ("LIVE", "CRIT")]
    if not live:
        print(f"No live (in-progress) NHL games right now ({ds}).")
        return
    for g in live:
        print(f"{g['awayTeam']['abbrev']} {g['awayTeam'].get('score',0)} @ {g['homeTeam']['abbrev']} {g['homeTeam'].get('score',0)} | P{(g.get('periodDescriptor') or {}).get('number','?')} {(g.get('clock') or {}).get('timeRemaining','')}")


# =============================================================================
# 8. BROADCAST ICE-EDITION NHL HUD (NBA v10.3 & NFL v3.1 PARITY!)
# =============================================================================
def save_nhl_html(payload: Dict[str, Any], out_path: str) -> None:
    pj = json.dumps(payload)
    html = f"""<!doctype html><html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>GreenCheck NHL v2.0 — Sabres Edition</title><style>
:root{{--bg:#040A18;--card:rgba(8,22,52,.93);--inset:rgba(255,255,255,.05);--border:rgba(255,184,28,.20);--border-hi:rgba(255,184,28,.45);--text:#F8FAFC;--muted:#A3B5CE;--ice:#FFB81C;--ice2:#FFD166;--sab:#003087;--em:#22E3A0;--amber:#FFB81C;--rose:#FB7185;--violet:#A78BFA;}}
*{{box-sizing:border-box}} body{{margin:0;font-family:Inter,-apple-system,BlinkMacSystemFont,'Segoe UI',Roboto,sans-serif;font-variant-numeric:tabular-nums;
background:radial-gradient(950px 440px at 8% -8%,rgba(0,48,135,.48),transparent 60%),radial-gradient(900px 420px at 92% -4%,rgba(255,184,28,.20),transparent 58%),radial-gradient(650px 320px at 85% 108%,rgba(0,48,135,.28),transparent 62%),var(--bg);
background-attachment:fixed;color:var(--text);padding:12px 14px 32px;min-height:100vh;overflow-x:hidden;border-top:3px solid transparent;border-image:linear-gradient(90deg,#003087 0%,#FFB81C 50%,#003087 100%) 1}}
.hdr{{display:flex;justify-content:space-between;align-items:center;flex-wrap:wrap;gap:12px;margin-bottom:14px}}
h1{{margin:0;font-size:21px;font-weight:900;letter-spacing:-.02em}} .sub{{color:var(--muted);font-size:11.5px}}
.tag{{display:inline-block;padding:2px 8px;border-radius:999px;font-size:10px;font-weight:800;letter-spacing:.05em;background:rgba(255,184,28,.18);color:#FFD166;border:1px solid rgba(255,184,28,.45);vertical-align:middle;margin-left:6px}}
.btn{{border:1px solid var(--border-hi);background:rgba(0,48,135,.48);color:#FFD166;padding:6px 11px;border-radius:9px;font-size:11.5px;font-weight:800;cursor:pointer}}
.btn:hover{{background:rgba(255,184,28,.22)}} .btn-g{{border:1px solid rgba(34,227,160,.45);background:rgba(34,227,160,.14);color:var(--em)}}
.kpis{{display:grid;grid-template-columns:repeat(6,minmax(0,1fr));gap:8px;margin-bottom:12px}}
@media(max-width:980px){{.kpis{{grid-template-columns:repeat(3,minmax(0,1fr))}}}}
.kpi{{background:var(--card);border:1px solid var(--border);border-radius:13px;padding:11px 13px;border-top:2.5px solid var(--ice)}}
.kpi.hi{{border-top-color:var(--em)}} .kl{{font-size:10px;text-transform:uppercase;color:var(--muted);font-weight:700;letter-spacing:.05em}} .kv{{font-size:20px;font-weight:900;margin-top:2px}}
.kpi.hi .kv{{color:var(--em)}}
.card{{background:var(--card);border:1px solid var(--border);border-radius:15px;padding:14px 16px;margin-bottom:14px}}
.top5{{display:grid;grid-template-columns:repeat(auto-fill,minmax(225px,1fr));gap:10px;margin-top:10px}}
.pc{{background:rgba(6,13,26,.93);border:1px solid var(--border);border-radius:13px;padding:11px;cursor:pointer;transition:transform .12s,border-color .12s}}
.pc:hover{{transform:translateY(-2px);border-color:var(--ice)}}
.av-w{{position:relative;width:44px;height:44px;flex-shrink:0}}
.av{{width:44px;height:44px;border-radius:50%;border:2px solid var(--ice);overflow:hidden;background:#0F1D32;display:grid;place-items:center;font-weight:800;font-size:13px}}
.av>img{{width:100%;height:100%;object-fit:cover;object-position:top center}}
.av-tm{{position:absolute;right:-3px;bottom:-2px;width:18px;height:18px;border-radius:50%;background:#050B14;padding:1px;object-fit:contain;border:1px solid var(--border)}}
.bar-f{{display:flex;gap:8px;flex-wrap:wrap;align-items:center;justify-content:space-between;margin-bottom:11px}}
.tabs{{display:flex;gap:5px;flex-wrap:wrap}}
.tab{{background:var(--inset);color:var(--muted);border:1px solid transparent;border-radius:8px;padding:5px 11px;font-size:11.5px;font-weight:800;cursor:pointer}}
.tab.active{{background:linear-gradient(135deg,#003087,#FFB81C);color:#F8FAFC;text-shadow:0 1px 2px rgba(0,0,0,.45)}}
input.srch,select.srch{{background:#071120;border:1px solid var(--border-hi);color:var(--text);border-radius:8px;padding:5px 9px;font-size:12px}}
.tbl-w{{overflow-x:auto}} table{{width:100%;border-collapse:collapse;font-size:12px}}
th,td{{padding:8px 10px;border-bottom:1px solid rgba(148,163,184,.11);text-align:left;white-space:nowrap}}
th{{color:var(--muted);font-size:10px;text-transform:uppercase;letter-spacing:.05em}}
tr.row-clk{{cursor:pointer}} tr.row-clk:hover td{{background:rgba(56,189,248,.07)}}
.pill{{font-size:10px;font-weight:800;padding:2px 7px;border-radius:999px;display:inline-block}}
.g-A{{background:rgba(34,227,160,.16);color:var(--em);border:1px solid rgba(34,227,160,.35)}}
.g-B{{background:rgba(251,191,36,.14);color:var(--amber);border:1px solid rgba(251,191,36,.35)}}
.g-PASS{{background:rgba(148,163,184,.12);color:var(--muted)}}
.t-gob{{background:rgba(16,185,129,.22);color:#6EE7B7;margin-left:4px}} .t-dem{{background:rgba(244,63,94,.22);color:#FDA4AF;margin-left:4px}}
.caut{{background:rgba(251,191,36,.16);color:#FCD34D;border:1px solid rgba(251,191,36,.38);margin-left:4px}}
.ov{{color:var(--em);font-weight:800}} .un{{color:var(--rose);font-weight:800}}
.hero-grid{{display:grid;grid-template-columns:repeat(auto-fill,minmax(290px,1fr));gap:10px;margin-top:8px}}
.hero{{position:relative;overflow:hidden;background:linear-gradient(125deg,rgba(0,48,135,.55),rgba(4,12,28,.96) 52%,rgba(255,184,28,.16));border:1px solid var(--border);border-radius:14px;padding:13px;cursor:pointer;transition:border-color .14s,transform .14s}}
.hero:hover{{border-color:var(--ice);transform:translateY(-2px)}}
.hero-wm-l,.hero-wm-r{{position:absolute;top:50%;transform:translateY(-50%);width:104px;height:104px;opacity:.09;pointer-events:none;object-fit:contain}}
.hero-wm-l{{left:-12px}} .hero-wm-r{{right:-12px}}
.h-top{{position:relative;display:flex;justify-content:space-between;align-items:center;font-size:11px;color:var(--muted);margin-bottom:7px}}
.h-mid{{position:relative;display:flex;justify-content:space-between;align-items:center;margin-bottom:7px}}
.h-tm{{display:flex;align-items:center;gap:8px}} .h-lg{{width:32px;height:32px;object-fit:contain}}
.h-sc{{font-size:17px;font-weight:900;color:var(--ice2)}}
.h-meta{{position:relative;font-size:11px;color:var(--muted);display:flex;flex-wrap:wrap;gap:6px;margin-top:4px}}
.h-chip{{background:var(--inset);padding:2px 6px;border-radius:5px;font-size:10px;color:#CBD5E1}}
.stack-row{{display:flex;justify-content:space-between;align-items:center;gap:8px;background:var(--inset);border:1px solid var(--border);border-radius:10px;padding:8px 11px;margin-bottom:7px;font-size:12px}}
.drawer-bg{{position:fixed;inset:0;background:rgba(2,6,14,.74);display:none;justify-content:flex-end;z-index:80}}
.drawer-bg.open{{display:flex}}
.drawer{{width:480px;max-width:96vw;background:#081222;border-left:1px solid var(--border-hi);padding:20px;overflow-y:auto;height:100%}}
.kv-g{{display:grid;grid-template-columns:1fr 1fr;gap:8px;margin:10px 0}}
.kv-b{{background:var(--inset);border-radius:10px;padding:8px 10px}}
.kv-b small{{color:var(--muted);font-size:10px;text-transform:uppercase;display:block}}
.wf-row{{display:flex;align-items:center;gap:8px;margin:5px 0;font-size:12px}}
.wf-bar-w{{flex:1;height:8px;background:#0F1D32;border-radius:4px;overflow:hidden;position:relative}}
.wf-bar{{height:100%;border-radius:4px}}
.bars{{display:flex;align-items:flex-end;gap:6px;height:105px;padding:10px;background:#050B14;border:1px solid var(--border);border-radius:10px;margin-top:8px}}
.bar-col{{flex:1;display:flex;flex-direction:column;align-items:center;gap:3px;height:100%;justify-content:flex-end}}
.bar-r{{width:100%;border-radius:4px 4px 0 0;min-height:4px}} .bar-lbl{{font-size:9px;color:var(--muted)}}
.inj-r{{display:flex;justify-content:space-between;font-size:11.5px;padding:4px 0;border-bottom:1px solid rgba(148,163,184,.08)}}
</style></head><body>
<div class="hdr" style="flex-direction:column;align-items:stretch;gap:12px;margin-bottom:14px">
  <div style="display:flex;justify-content:space-between;align-items:center;flex-wrap:wrap;gap:12px">
    <div style="display:flex;align-items:center;gap:11px">
      <div style="width:42px;height:42px;border-radius:12px;background:linear-gradient(135deg,#003087,#06142F);border:2px solid #FFB81C;display:grid;place-items:center;padding:4px;box-shadow:0 6px 22px rgba(255,184,28,.25)"><img src="https://a.espncdn.com/i/teamlogos/nhl/500/buf.png" style="width:100%;height:100%;object-fit:contain" alt="BUF"></div>
      <div>
        <h1>GreenCheck NHL <span class="tag">SABRES EDITION</span> <span style="color:var(--muted);font-weight:600;font-size:12px">v5.1</span></h1>
        <div class="sub">Slate {payload['slate_label']} · Updated {payload['updated_et']} · MoneyPuck: {payload['mp_status']} · Auto PP: {(payload.get('pp_meta') or {{}}).get('pp_sog',0)} SOG (FD: {(payload.get('pp_meta') or {{}}).get('fd_sog',0)}) · 6 Kalshi Markets + DK</div>
      </div>
    </div>
    <div style="display:flex;gap:7px;align-items:center;flex-wrap:wrap">
      <button class="btn btn-g" id="abBtn" onclick="onlyAB=!onlyAB;this.textContent=onlyAB?'Showing: A/B Only':'Showing: All Rows';render()">Showing: A/B Only</button>
      <button class="btn" id="cpBtn" onclick="copyDiscord()">ANSI</button>
      <button class="btn" id="cpClean" onclick="copyClean()">Copy Picks</button>
    </div>
  </div>
  <div class="bar-f" style="margin-bottom:0;background:var(--card);border:1px solid var(--border);border-radius:13px;padding:7px 9px;box-shadow:0 6px 20px rgba(0,0,0,.22)">
    <div class="tabs" id="topTabs"></div>
    <div style="display:flex;gap:7px;align-items:center">
      <input class="srch" id="q" placeholder="Search player / team..." oninput="render()">
      <select class="srch" id="sortBy" onchange="render()">
        <option value="edge">Sort: Best EV%</option>
        <option value="win">Sort: Win %</option>
        <option value="cush">Sort: Cushion</option>
      </select>
    </div>
  </div>
</div>
<div id="kpis" class="kpis"></div>
<div id="sabresSpot"></div>
<div id="sec-gl" class="card">
  <div class="bar-f"><div class="tabs" id="glTabs"></div></div>
  <div id="glCards"></div>
  <div id="glTbl" style="margin-top:14px"></div>
</div>
<div id="sec-pr" style="display:none">
  <div class="card">
    <div style="display:flex;justify-content:space-between;align-items:center"><strong>Top 5 NHL Player Props</strong><span class="sub">PrizePicks prioritized · Click any card for L10 chart &amp; MoneyPuck splits</span></div>
    <div id="top5" class="top5"></div>
  </div>
  <div class="card">
    <div class="bar-f"><div class="tabs" id="prTabs"></div></div>
    <div id="prTbl"></div>
  </div>
</div>
<div id="sec-hof" style="display:none"><div id="hofView"></div></div>
<div id="sec-stacks" class="card" style="display:none"><div id="stacksView"></div></div>
<div id="sec-extra" class="card" style="display:none"><div id="extraView"></div></div>
<div id="sec-rec" class="card" style="display:none"><div id="recView"></div></div>
<div class="drawer-bg" id="drBg" onclick="if(event.target===this)this.classList.remove('open')">
  <div class="drawer" id="drBody"></div>
</div>
<script>
const D = {pj};
const esc = s => String((s&&typeof s==='object')?JSON.stringify(s):(s??'')).replace(/[&<>"']/g,c=>({{'&':'&amp;','<':'&lt;','>':'&gt','"':'&quot;',"'":'&#39;'}}[c]));
const fo = o => {{ const v=Math.round(Number(o)); return v===-100?'+100':(v>=0?'+'+v:''+v); }};
const lc = a => ({{LAK:'la',NJD:'nj',SJS:'sj',TBL:'tb',UTA:'utah',WSH:'wsh',CBJ:'cbj',CGY:'cgy',MTL:'mtl',NSH:'nsh',VGK:'vgk',WPG:'wpg'}}[a]||String(a||'').toLowerCase());
const logo = a => `https://a.espncdn.com/i/teamlogos/nhl/500/${{lc(a)}}.png`;
const ini = n => String(n||'').split(/\\s+/).slice(0,2).map(x=>x[0]||'').join('').toUpperCase();
const _hasAbProps = (D.props||[]).some(x=>x.grade==='A'||x.grade==='B');
const _hasAbGames = (D.game_lines||[]).some(x=>x.grade==='A'||x.grade==='B');
let mainTab=(!_hasAbProps && _hasAbGames)?'GL':'PR', glMkt='ALL', prTab='ALL', onlyAB=(_hasAbProps||_hasAbGames);
if(!onlyAB) {{ const _ab=document.getElementById('abBtn'); if(_ab) _ab.textContent='Showing: All Rows'; }}
function copyDiscord(){{ navigator.clipboard?.writeText(D.discord_ansi||''); const b=document.getElementById('cpBtn'); b.textContent='Copied!'; setTimeout(()=>b.textContent='ANSI',1400); }}
function copyClean(){{
  const gLines = D.game_lines.filter(g=>g.grade==='A'||g.grade==='B').map(g=>`${{g.matchup}} ${{g.market}}: ${{g.pick}} (${{fo(g.odds)}} ${{g.best_venue}})`);
  const pLines = D.props.filter(p=>p.grade==='A'||p.grade==='B').map(p=>`${{p.player}} ${{p.side}} ${{p.line}}${{p.market==='TOI'?'m':''}} ${{p.market}} (${{p.edge_pct>=0?'+':''}}${{p.edge_pct}}%)`);
  navigator.clipboard?.writeText(gLines.concat(pLines).join('\\n'));
  const b=document.getElementById('cpClean'); b.textContent='Copied!'; setTimeout(()=>b.textContent='Copy Picks',1400);
}}
function avatar(p){{
  const inner = p.headshot_url ? `<img src="${{p.headshot_url}}" onerror="this.onerror=null;this.src='https://assets.nhle.com/mugs/nhl/latest/${{p.pid||''}}.png';this.onerror=()=>this.parentElement.textContent='${{ini(p.player)}}'">` : ini(p.player);
  return `<div class="av-w"><div class="av">${{inner}}</div><img class="av-tm" src="${{logo(p.team)}}" onerror="this.style.display='none'"></div>`;
}}
function openPlayer(p){{
  const l10=p.last10||[], l10d=p.last10_dates||[], mx=Math.max(p.line*1.25,...l10,1);
  const bars = l10.length ? `<div class="bars">${{l10.map((v,i)=>{{const isPush=Math.abs(v-p.line)<1e-6;const hit=p.side==='OVER'?v>p.line:v<p.line;const col=isPush?'#94A3B8':(hit?'#22E3A0':'#FB7185');const h=Math.max(5,Math.round((v/mx)*100));return `<div class="bar-col"><span style="font-size:10px;font-weight:700">${{v}}</span><div class="bar-r" style="height:${{h}}%;background:${{col}}"></div><span class="bar-lbl">${{esc(l10d[i]||'')}}</span></div>`;}}).join('')}}</div>` : '<div class="sub">No game log bars available.</div>';
  const det = Object.entries(p.detail||{{}}).filter(([,v])=>v!=null).map(([k,v])=>`<div class="kv-b"><small>${{esc(k.replace(/_/g,' '))}}</small><b>${{esc(v)}}</b></div>`).join('');
  document.getElementById('drBody').innerHTML = `
    <div style="display:flex;justify-content:space-between;align-items:center"><div style="display:flex;gap:11px;align-items:center">${{avatar(p)}}<div><strong style="font-size:17px">${{esc(p.player)}}</strong><div class="sub">${{esc(p.pos)}} · ${{esc(p.matchup)}} · ${{esc(p.market)}} ${{esc(p.type)}}</div></div></div><button class="btn" onclick="document.getElementById('drBg').classList.remove('open')">×</button></div>
    <div class="kv-g">
      <div class="kv-b"><small>Pick</small><b class="${{p.side==='OVER'?'ov':'un'}}">${{p.side}} ${{p.line}}${{p.market==='TOI'?'m':''}}</b></div>
      <div class="kv-b"><small>Model Proj</small><b>${{p.proj}}${{p.market==='TOI'?'m':''}}</b></div>
      <div class="kv-b"><small>Cal Win %</small><b>${{p.win_prob_pct}}%</b></div>
      <div class="kv-b"><small>Cal EV %</small><b style="color:${{p.edge_pct>=0?'var(--em)':'var(--rose)'}}">${{p.edge_pct>=0?'+':''}}${{p.edge_pct}}%</b></div>
    </div>
    ${{p.caution?`<div class="kv-b" style="border:1px solid rgba(251,191,36,.45);margin-bottom:10px"><small style="color:var(--amber)">Caution / Strike Check</small><span>${{esc(p.caution_note)}}</span></div>`:''}}
    <strong style="font-size:12px">Last 10 Games vs Line (${{p.line}})</strong>${{bars}}
    ${{(p.alt_ladder||[]).length?`<div style="margin-top:11px"><strong style="font-size:11.5px">Exact NegBin Alt-Strike Fair Odds Ladder</strong><table style="margin-top:4px;font-size:11px"><thead><tr><th>Strike</th><th>Over %</th><th>Fair Ov</th><th>Under %</th><th>Fair Un</th></tr></thead><tbody>${{p.alt_ladder.map(a=>`<tr style="${{a.line===p.line?'background:rgba(255,184,28,.12)':''}}"><td><b>${{a.line}}</b></td><td>${{a.p_over}}%</td><td>${{a.fair_over}}</td><td>${{a.p_under}}%</td><td>${{a.fair_under}}</td></tr>`).join('')}}</tbody></table></div>`:''}}
    <div style="margin-top:11px;padding:9px 11px;background:rgba(255,255,255,.04);border:1px solid var(--border);border-radius:10px">
      <div style="display:flex;justify-content:space-between;align-items:center;margin-bottom:4px"><strong style="font-size:11.5px">⚡ Late Scratch / Lineup Re-Pricer</strong><span class="sub" id="scratchOut">Δ 0%</span></div>
      <input type="range" min="-25" max="25" value="0" step="1" style="width:100%" oninput="const d=Number(this.value)/100;const np=(${{Number(p.proj)}}*(1+d)).toFixed(2);const nw=Math.max(15,Math.min(85,(${{Number(p.win_prob_pct)}}+((${{p.side==='OVER'?1:-1}})*Number(this.value)*0.85)))).toFixed(1);document.getElementById('scratchOut').textContent=(this.value>=0?'+':'')+this.value+'% -> Proj '+np+' · Win '+nw+'%'">
    </div>
    <div style="margin-top:13px"><strong style="font-size:12px">MoneyPuck &amp; Context Breakdown</strong><div class="kv-g">${{det}}</div></div>
    <div class="sub">Source: ${{esc(p.source)}} · Fair Odds: ${{esc(p.fair_odds)}}</div>`;
  document.getElementById('drBg').classList.add('open');
}}
function openGame(g){{
  const wf = (g.waterfall||[]).map(w=>{{const col=w.val>=0?'#22E3A0':'#FB7185';const pct=Math.min(100,Math.abs(w.val)*120);return `<div class="wf-row"><span style="width:165px;color:#CBD5E1">${{esc(w.label)}}</span><div class="wf-bar-w"><div class="wf-bar" style="width:${{pct}}%;background:${{col}}"></div></div><strong style="width:52px;text-align:right;color:${{col}}">${{w.val>=0?'+':''}}${{w.val}}</strong></div>`;}}).join('');
  const st = g.special_teams||{{}};
  const injList = (arr,tm) => `<div style="margin-top:7px"><small style="color:var(--ice2);font-weight:800">${{tm}} INJURIES</small>${{(arr||[]).slice(0,5).map(i=>`<div class="inj-r"><span><b>${{esc(i.player)}}</b> <span class="sub">${{esc(i.note)}}</span></span><span style="color:${{i.ltir?'#64748B':'#FBBF24'}}">${{esc(i.status)}}</span></div>`).join('')||'<div class="sub">No key injuries reported.</div>'}}</div>`;
  const lines = D.game_lines.filter(x=>x.gid===g.gid).map(x=>`<div class="inj-r"><span><span class="pill g-${{x.grade}}">${{x.grade}}</span> <b>${{x.market}}</b>: ${{esc(x.pick)}} (${{fo(x.odds)}} ${{x.best_venue}})</span><strong style="color:${{x.edge_pct>=0?'var(--em)':'var(--rose)'}}">${{x.edge_pct>=0?'+':''}}${{x.edge_pct}}%</strong></div>`).join('');
  const nws = (g.news||[]).map(h=>`<div class="sub" style="margin:4px 0">• ${{esc(h)}}</div>`).join('');
  document.getElementById('drBody').innerHTML = `
    <div style="display:flex;justify-content:space-between;align-items:center"><strong><img src="${{logo(g.away_abbr)}}" style="width:24px;vertical-align:middle"> ${{g.away_abbr}} @ <img src="${{logo(g.home_abbr)}}" style="width:24px;vertical-align:middle"> ${{g.home_abbr}}</strong><button class="btn" onclick="document.getElementById('drBg').classList.remove('open')">×</button></div>
    <div class="sub" style="margin:4px 0 10px">${{esc(g.time_et)}} · ${{esc(g.venue)}}</div>
    <div class="kv-g">
      <div class="kv-b"><small>Projected Score</small><b>${{g.away_abbr}} ${{g.exp_away}} – ${{g.home_abbr}} ${{g.exp_home}}</b><div class="sub">Win: ${{g.away_abbr}} ${{g.p_away_win??Math.round(100-(g.p_home_win??50))}}% / ${{g.home_abbr}} ${{g.p_home_win??50}}%</div></div>
      <div class="kv-b"><small>Starting Goalies (${{esc(g.goalie_gate||'PROJECTED')}})</small><b style="font-size:12px">${{esc(g.goalie_away?.name||'TBD')}} / ${{esc(g.goalie_home?.name||'TBD')}}</b><div class="sub">H2H: ${{esc(g.h2h)}}</div></div>
    </div>
    <div style="margin:10px 0 8px"><strong style="font-size:12.5px">Picks &amp; Best Odds</strong></div>
    ${{lines||'<div class="sub">No open markets.</div>'}}
    ${{injList(g.inj_away,g.away_abbr)}}${{injList(g.inj_home,g.home_abbr)}}
    ${{nws?`<div style="margin-top:9px"><small style="color:var(--ice2);font-weight:800">HEADLINES</small>${{nws}}</div>`:''}}
    <details style="margin-top:14px;background:rgba(255,255,255,.03);border:1px solid var(--border);border-radius:11px;padding:9px 12px">
      <summary style="cursor:pointer;font-weight:800;font-size:12px;color:var(--muted);user-select:none">Advanced Model Math ▾</summary>
      <div style="margin-top:10px">
        <div class="kv-g">
          <div class="kv-b"><small>60-Min 3-Way / EN%</small><b>${{g.p_away_reg||0}}% / OT ${{g.ot_pct}}% / ${{g.p_home_reg||0}}%</b><div class="sub">Empty-Net ${{g.en_prob_pct||0}}% · SOG ${{g.exp_away_sog||28}}–${{g.exp_home_sog||28}}</div></div>
          <div class="kv-b"><small>Puckline -1.5 Fair (10K)</small><b>${{g.away_abbr}} ${{g.pl_away_minus15_pct||0}}% (${{g.fair_pl_away||'n/a'}})</b><div class="sub">${{g.home_abbr}} -1.5: ${{g.pl_home_minus15_pct||0}}% (${{g.fair_pl_home||'n/a'}})</div></div>
          <div class="kv-b"><small>${{g.away_abbr}} Goalie (${{esc(g.goalie_away?.status||'PROJECTED')}})</small><b>${{esc(g.goalie_away?.name||'TBD')}}</b><div class="sub">${{g.goalie_away?.sv_pct??'—'}} SV% · GSAx/60 ${{g.goalie_away?.gsax60??g.goalie_away?.gsax??0}} · Backup Δ +${{g.backup_delta_away??0}}g</div></div>
          <div class="kv-b"><small>${{g.home_abbr}} Goalie (${{esc(g.goalie_home?.status||'PROJECTED')}})</small><b>${{esc(g.goalie_home?.name||'TBD')}}</b><div class="sub">${{g.goalie_home?.sv_pct??'—'}} SV% · GSAx/60 ${{g.goalie_home?.gsax60??g.goalie_home?.gsax??0}} · Backup Δ +${{g.backup_delta_home??0}}g</div></div>
          <div class="kv-b"><small>${{g.away_abbr}} Adv / ST</small><b>CF ${{g.cf_away||50}}% · PDO ${{Number(g.pdo_away||1).toFixed(3)}}</b><div class="sub">BLK ${{g.blk_pg_away||14.8}}/g (${{g.blk_pct_away||26.5}}%) · PP ${{st.pp_away}}% · PK ${{st.pk_away}}%</div></div>
          <div class="kv-b"><small>${{g.home_abbr}} Adv / ST</small><b>CF ${{g.cf_home||50}}% · PDO ${{Number(g.pdo_home||1).toFixed(3)}}</b><div class="sub">BLK ${{g.blk_pg_home||14.8}}/g (${{g.blk_pct_home||26.5}}%) · PP ${{st.pp_home}}% · PK ${{st.pk_home}}%</div></div>
        </div>
        ${{g.exact_scores?.length?`<div style="margin:6px 0 11px"><small style="color:var(--ice2);font-weight:800">MOST LIKELY FINAL SCORES (10K SIM)</small><div style="display:flex;gap:5px;flex-wrap:wrap;margin-top:4px">${{g.exact_scores.map(s=>`<span class="h-chip">${{g.away_abbr}} ${{s.away}}–${{s.home}} ${{g.home_abbr}} (${{s.pct}}%)</span>`).join('')}}</div></div>`:''}}
        ${{g.periods?`<div class="sub" style="margin-bottom:9px">Period Scoring Proj: 1P ${{g.periods.p1[0]}}–${{g.periods.p1[1]}} · 2P ${{g.periods.p2[0]}}–${{g.periods.p2[1]}} · 3P ${{g.periods.p3[0]}}–${{g.periods.p3[1]}} · Travel ${{g.travel_away_mi||0}}mi (TZ+${{g.tz_shift||0}})</div>`:''}}
        <div style="margin:8px 0 12px;padding:9px 11px;background:rgba(255,255,255,.04);border:1px solid var(--border);border-radius:10px">
          <div style="display:flex;justify-content:space-between;align-items:center;margin-bottom:4px"><strong style="font-size:11.5px">Swap Goalie / Backup SV% Simulator</strong><span class="sub" id="gSwapOut">Baseline (${{g.away_abbr}} ${{g.exp_away}} – ${{g.home_abbr}} ${{g.exp_home}})</span></div>
          <div style="display:flex;gap:8px;align-items:center;font-size:11px;color:var(--muted)">
            <span>${{g.home_abbr}} G Δ</span><input type="range" min="-25" max="15" value="0" step="1" style="flex:1" oninput="const d=Number(this.value)/1000;const ea=(${{Number(g.exp_away)}}-d*${{Number(g.exp_away_sog||28)}}).toFixed(2);const eh=${{Number(g.exp_home)}}.toFixed(2);const tot=(Number(ea)+Number(eh)).toFixed(2);document.getElementById('gSwapOut').textContent=(this.value>0?'+':'')+this.value+' pts SV% -> '+ea+'–'+eh+' (Tot '+tot+')'">
          </div>
        </div>
        <strong style="font-size:12px">10-Factor Goal Margin Waterfall (${{g.home_abbr}} vs ${{g.away_abbr}})</strong><div style="margin:6px 0 8px">${{wf}}</div>
        ${{g.refs?.length?`<div class="sub" style="margin-top:6px">Officials: ${{esc(g.refs.join(', '))}}</div>`:''}}
      </div>
    </details>`;
  document.getElementById('drBg').classList.add('open');
}}
function render(){{
  const abP=D.props.filter(x=>x.grade==='A'||x.grade==='B'), coreP=D.props.filter(x=>x.grade==='A'), abG=D.game_lines.filter(x=>x.grade==='A'||x.grade==='B');
  const top=abP.slice().sort((a,b)=>b.edge_pct-a.edge_pct)[0];
  document.getElementById('kpis').innerHTML = [
    ['Core Plays (A)', coreP.length, 'hi'],
    ['Strong Leans (B)', abP.length-coreP.length, ''],
    ['Top Edge', top?`${{top.player.split(' ').slice(-1)[0]}} +${{top.edge_pct}}%`:'—', 'hi'],
    ['Game Lines A/B', abG.length, ''],
    ['Slate Games', D.games.length, ''],
    ['Record', `${{D.record.w}}-${{D.record.l}}-${{D.record.p}} (${{D.record.units>=0?'+':''}}${{D.record.units}}u)`, ''],
  ].map(([l,v,c])=>`<div class="kpi ${{c}}"><div class="kl">${{l}}</div><div class="kv" style="${{String(v).length>10?'font-size:16px':''}}">${{v}}</div></div>`).join('');

  document.getElementById('top5').innerHTML = abP.slice(0,5).map((p,i)=>`
    <div class="pc" onclick='openPlayer(D.props[${{D.props.indexOf(p)}}])'>
      <div style="display:flex;justify-content:space-between;align-items:center;margin-bottom:7px"><span class="pill" style="background:rgba(56,189,248,.16);color:var(--ice2)">${{p.market}} · ${{p.type==='Standard'?'STD':p.type.toUpperCase().slice(0,3)}}</span><span class="pill g-${{p.grade}}">#${{i+1}} ${{p.grade}}</span></div>
      <div style="display:flex;gap:9px;align-items:center">${{avatar(p)}}<div style="min-width:0"><strong style="font-size:13px;display:block;white-space:nowrap;overflow:hidden;text-overflow:ellipsis">${{esc(p.player)}}</strong><span class="sub">${{esc(p.matchup)}}</span></div></div>
      <div style="margin:8px 0 3px;font-size:12.5px"><span class="${{p.side==='OVER'?'ov':'un'}}">${{p.side}} ${{p.line}}${{p.market==='TOI'?'m':''}}</span> <span class="sub">proj ${{p.proj}}</span>${{p.caution?'<span class="pill caut">!</span>':''}}</div>
      <div style="display:flex;justify-content:space-between;font-size:11px;color:var(--muted)"><span>${{p.win_prob_pct}}% win</span><strong style="color:${{p.edge_pct>=0?'var(--em)':'var(--rose)'}}">${{p.edge_pct>=0?'+':''}}${{p.edge_pct}}%</strong></div>
    </div>`).join('') || '<div class="sub">No A/B props on this slate yet.</div>';

  // Sabres Spotlight banner pinned at top whenever BUF is on the slate!
  const bufG = D.games.find(g=>g.home_abbr==='BUF'||g.away_abbr==='BUF');
  const bufGObj = bufG ? (bufG.home_abbr==='BUF'?bufG.goalie_home:bufG.goalie_away) : null;
  document.getElementById('sabresSpot').innerHTML = bufG ? `<div class="card" style="background:linear-gradient(110deg,rgba(0,48,135,.75),rgba(4,12,28,.96) 55%,rgba(255,184,28,.22));border:1px solid rgba(255,184,28,.5);cursor:pointer;display:flex;justify-content:space-between;align-items:center;flex-wrap:wrap;gap:10px" onclick="openGame(D.games[${{D.games.indexOf(bufG)}}])"><div style="display:flex;align-items:center;gap:11px"><img src="${{logo('BUF')}}" style="width:36px;height:36px;object-fit:contain"><div><div style="font-size:10px;font-weight:800;color:#FFD166;letter-spacing:.06em">SABRES SPOTLIGHT · ${{esc(bufG.time_et)}}</div><strong style="font-size:16px">${{bufG.away_abbr}} ${{bufG.exp_away}} – ${{bufG.home_abbr}} ${{bufG.exp_home}}</strong><div class="sub">Tot ${{bufG.exp_total}}g · Win ${{bufG.p_away_win??50}}%/${{bufG.p_home_win??50}}% · G: ${{esc((bufG.goalie_away?.name||'TBD').split(' ').slice(-1)[0])}} vs ${{esc((bufG.goalie_home?.name||'TBD').split(' ').slice(-1)[0])}} (${{esc(bufGObj?.status||'PROJ')}})</div></div></div><span class="pill" style="background:rgba(255,184,28,.2);color:#FFD166;border:1px solid rgba(255,184,28,.5)">Open Matchup →</span></div>` : '';
  const topTabs=[['GL',`Game Lines (${{D.game_lines.length}})`],['PR',`Player Props (${{D.props.length}})`],['HOF','HOF / Fade'],['REC','Record'],['EXTRA',`PTS/G/A/BLK (${{(D.extra_props||[]).length}})`],['STACKS','SGP Stacks']];
  document.getElementById('topTabs').innerHTML = topTabs.map(([k,l])=>`<button class="tab ${{mainTab===k?'active':''}}" onclick="mainTab='${{k}}';render()">${{l}}</button>`).join('');
  ['gl','pr','hof','extra','stacks','rec'].forEach(k=>{{ document.getElementById('sec-'+k).style.display = (mainTab.toLowerCase()===k)?'block':'none'; }});

  const q=(document.getElementById('q').value||'').trim().toLowerCase(), sBy=document.getElementById('sortBy').value;

  // === SEPARATE SECTION 1: GAME LINES ===
  const glList=[['ALL','All Markets'],['ML','ML'],['PUCKLINE','Puckline'],['TOTAL','Total']];
  if((D.game_lines||[]).some(x=>x.market==='1P_ML')) glList.push(['1P_ML','1P ML']);
  if((D.game_lines||[]).some(x=>x.market==='1P_SPR')) glList.push(['1P_SPR','1P Spr']);
  document.getElementById('glTabs').innerHTML = glList.map(([k,l])=>`<button class="tab ${{glMkt===k?'active':''}}" onclick="glMkt='${{k}}';render()">${{l}}</button>`).join('');
  const gs = D.games.filter(g=>!q||g.matchup.toLowerCase().includes(q));
  document.getElementById('glCards').innerHTML = `<div class="hero-grid">${{gs.map(g=>{{
    const best = D.game_lines.filter(x=>x.gid===g.gid && (x.grade==='A'||x.grade==='B'))[0];
    const st=g.special_teams||{{}};
    return `<div class="hero" onclick="openGame(D.games[${{D.games.indexOf(g)}}])">
      <img class="hero-wm-l" src="${{logo(g.away_abbr)}}"><img class="hero-wm-r" src="${{logo(g.home_abbr)}}">
      <div class="h-top"><span>${{esc(g.time_et)}} · ${{esc(g.h2h.split('(')[0].trim())}}</span>${{best?`<span class="pill g-${{best.grade}}">${{best.pick}} +${{best.edge_pct}}%</span>`:'<span class="pill g-PASS">VIEW</span>'}}</div>
      <div class="h-mid">
        <div class="h-tm"><img class="h-lg" src="${{logo(g.away_abbr)}}"><div><strong>${{g.away_abbr}}</strong><div class="sub">${{g.standings_away?.record||''}} · ${{g.rest_away}}d</div></div></div>
        <div class="h-sc">${{g.exp_away}} – ${{g.exp_home}}</div>
        <div class="h-tm"><div style="text-align:right"><strong>${{g.home_abbr}}</strong><div class="sub">${{g.standings_home?.record||''}} · ${{g.rest_home}}d</div></div><img class="h-lg" src="${{logo(g.home_abbr)}}"></div>
      </div>
      <div class="h-meta">
        <span class="h-chip">SOG ${{g.exp_away_sog??27.5}}–${{g.exp_home_sog??27.5}}</span>
        <span class="h-chip">Win ${{g.p_away_win??Math.round(100-(g.p_home_win??50))}}% / ${{g.p_home_win??50}}%</span>
        <span class="h-chip">EN ${{g.en_prob_pct||0}}%</span>
        <span class="h-chip">PL -1.5: ${{g.fair_pl_away||'n/a'}} / ${{g.fair_pl_home||'n/a'}}</span>
        <span class="h-chip" style="color:${{g.goalie_gate==='CONFIRMED'?'#22E3A0':(g.goalie_gate==='B2B RISK'?'#FB7185':'#FFD166')}}">${{esc(g.goalie_gate||'PROJ G')}}</span>
        ${{(g.ctx_badges||[]).slice(0,2).map(b=>`<span class="h-chip" style="color:#FFD166">${{esc(b)}}</span>`).join('')}}
      </div></div>`;
  }}).join('')}}</div>`;
  const glRows = D.game_lines.filter(x=>(!onlyAB||x.grade!=='PASS')&&(glMkt==='ALL'||x.market===glMkt)&&(!q||x.matchup.toLowerCase().includes(q)||x.pick.toLowerCase().includes(q))).slice().sort((a,b)=>sBy==='win'?b.win_prob_pct-a.win_prob_pct:b.edge_pct-a.edge_pct);
  document.getElementById('glTbl').innerHTML = `<div class="tbl-w"><table><thead><tr><th>Tier</th><th>Matchup</th><th>Market</th><th>Pick</th><th>Odds</th><th>Venue</th><th>Proj</th><th>OT %</th><th>Win %</th><th>Edge %</th></tr></thead><tbody>${{glRows.map(x=>`<tr class="row-clk" onclick="openGame(D.games.find(g=>String(g.gid)===${{JSON.stringify(String(x.gid))}}))"><td><span class="pill g-${{x.grade}}">${{x.grade}}</span></td><td><img src="${{logo(x.away_abbr)}}" style="width:18px;vertical-align:middle"> ${{x.away_abbr}} @ <img src="${{logo(x.home_abbr)}}" style="width:18px;vertical-align:middle"> ${{x.home_abbr}}</td><td>${{esc(x.market)}}</td><td><strong>${{esc(x.pick)}}</strong></td><td>${{fo(x.odds)}}</td><td>${{esc(x.best_venue)}}</td><td>${{esc(x.proj_disp)}}</td><td>${{x.ot_pct}}%</td><td>${{x.win_prob_pct}}%</td><td style="font-weight:800;color:${{x.edge_pct>=0?'var(--em)':'var(--rose)'}}">${{x.edge_pct>=0?'+':''}}${{x.edge_pct}}%</td></tr>`).join('')||'<tr><td colspan="10" class="sub">No game lines match this filter.</td></tr>'}}</tbody></table></div>`;

  // === SEPARATE SECTION 2: PLAYER PROPS ===
  const prList=[['ALL','All Props'],['PP','PrizePicks Only'],['FD','FanDuel Fallback'],['TOI','TOI'],['SOG_STD','SOG Std'],['SOG_SPEC','Goblin/Demon'],['SAVES','Saves']];
  document.getElementById('prTabs').innerHTML = prList.map(([k,l])=>`<button class="tab ${{prTab===k?'active':''}}" onclick="prTab='${{k}}';render()">${{l}}</button>`).join('');
  let rows=D.props.map((p,i)=>({{...p,_idx:i}})).filter(p=>{{
    if(onlyAB && p.grade==='PASS') return false;
    if(prTab==='PP' && p.book==='FanDuel') return false;
    if(prTab==='FD' && p.book!=='FanDuel') return false;
    if(prTab==='TOI' && p.market!=='TOI') return false;
    if(prTab==='SOG_STD' && !(p.market==='SOG' && p.type==='Standard')) return false;
    if(prTab==='SOG_SPEC' && !(p.market==='SOG' && p.type!=='Standard')) return false;
    if(prTab==='SAVES' && p.market!=='SAVES') return false;
    if(q && !(p.player.toLowerCase().includes(q)||p.team.toLowerCase().includes(q)||p.matchup.toLowerCase().includes(q))) return false;
    return true;
  }});
  rows.sort((a,b)=>sBy==='win'?b.win_prob_pct-a.win_prob_pct:(sBy==='cush'?Math.abs(b.cushion)-Math.abs(a.cushion):b.edge_pct-a.edge_pct));
  const envPill = p => {{
    const t = String((p.detail||{{}}).shot_env_tier||'');
    if(!t) return '<span class="sub">—</span>';
    const st = t==='SMASH'?'background:rgba(34,227,160,.20);color:#22E3A0;border:1px solid rgba(34,227,160,.4)':(t==='GOOD'?'background:rgba(34,227,160,.11);color:#6EE7B7':(t==='ELITE DEF'?'background:rgba(251,113,133,.20);color:#FB7185;border:1px solid rgba(251,113,133,.4)':(t==='TOUGH'?'background:rgba(251,191,36,.14);color:#FCD34D':'background:rgba(148,163,184,.12);color:#CBD5E1')));
    return `<span class="pill" style="${{st}}">${{esc(t)}}</span>`;
  }};
  document.getElementById('prTbl').innerHTML=`<div class="tbl-w"><table><thead><tr><th>Tier</th><th>Player</th><th>Book</th><th>Mkt</th><th>Pick</th><th>Proj</th><th>Cush</th><th>Shot Env</th><th>Win %</th><th>EV %</th><th>Source</th></tr></thead><tbody>${{rows.map(p=>`<tr class="row-clk" onclick="openPlayer(D.props[${{p._idx}}])"><td><span class="pill g-${{p.grade}}">${{p.tier}}</span></td><td><div style="display:flex;gap:8px;align-items:center">${{avatar(p)}}<div><strong>${{esc(p.player)}}</strong><div class="sub">${{esc(p.matchup)}}</div></div></div></td><td><span class="pill" style="background:${{p.book==='FanDuel'?'rgba(56,189,248,.16)':'rgba(167,139,250,.20)'}};color:${{p.book==='FanDuel'?'#7DD3FC':'#DDD6FE'}}">${{esc(p.book==='FanDuel'?'FD':'PP')}}</span></td><td>${{p.market}}</td><td><span class="${{p.side==='OVER'?'ov':'un'}}">${{p.side}} ${{p.line}}${{p.market==='TOI'?'m':''}}</span>${{p.type==='Goblin'?'<span class="pill t-gob">GOB</span>':(p.type==='Demon'?'<span class="pill t-dem">DEM</span>':'')}}</td><td>${{p.proj}}${{p.market==='TOI'?'m':''}}</td><td style="color:${{p.cushion>=0?'var(--em)':'var(--rose)'}};font-weight:700">${{p.cushion>=0?'+':''}}${{p.cushion}}</td><td>${{envPill(p)}}</td><td>${{p.win_prob_pct}}%</td><td style="font-weight:800;color:${{p.edge_pct>=0?'var(--em)':'var(--rose)'}}">${{p.edge_pct>=0?'+':''}}${{p.edge_pct}}%</td><td><span class="sub">${{esc(p.source)}}</span>${{p.caution?`<span class="pill caut" title="${{esc(p.caution_note)}}">!</span>`:''}}</td></tr>`).join('')||'<tr><td colspan="11" class="sub">No props match this filter.</td></tr>'}}</tbody></table></div>`;

  // === HALL OF FAME (OLE RELIABLE) & WALL OF FADE (HALL OF SHAME) ===
  const hofData = D.hof_fade || {{hof:[], fade:[]}};
  const renderHofCard = (x, idx, isHof) => {{
    const accent = isHof ? '#22E3A0' : '#FB7185';
    const bg = isHof ? 'linear-gradient(135deg,rgba(16,185,129,.16),rgba(6,13,26,.95))' : 'linear-gradient(135deg,rgba(244,63,94,.16),rgba(6,13,26,.95))';
    const bdr = isHof ? 'rgba(34,227,160,.40)' : 'rgba(251,113,133,.40)';
    const dots = (x.l10_hits||[]).map(h=>`<span title="${{h?'HIT':'MISS'}}" style="display:inline-block;width:10px;height:10px;border-radius:3px;background:${{h?'#22E3A0':'#FB7185'}};opacity:${{h?'.95':'.72'}}"></span>`).join('');
    const tag = x.on_slate ? `<span class="pill" style="background:${{isHof?'rgba(34,227,160,.22)':'rgba(251,113,133,.22)'}};color:${{accent}};border:1px solid ${{bdr}}">${{isHof?'PLAYING TODAY':'FADE TODAY'}}</span>` : '';
    const pin = x.user_pinned ? `<span class="pill" style="background:rgba(255,184,28,.2);color:#FFD166;border:1px solid rgba(255,184,28,.45)">OLE RELIABLE</span>` : '';
    const histNote = x.hist_rec ? ` · Tracked: ${{esc(x.hist_rec)}}` : '';
    return `<div style="background:${{bg}};border:1px solid ${{bdr}};border-radius:14px;padding:12px 14px;display:flex;flex-direction:column;gap:8px">
      <div style="display:flex;justify-content:space-between;align-items:center;gap:8px;flex-wrap:wrap">
        <div style="display:flex;align-items:center;gap:9px;min-width:0">
          <div style="width:28px;height:28px;border-radius:50%;background:rgba(255,255,255,.08);display:grid;place-items:center;font-weight:900;font-size:12px;color:${{accent}};flex-shrink:0">#${{idx+1}}</div>
          ${{avatar({{player:x.player,team:x.team,headshot_url:x.headshot_url||''}})}}
          <div style="min-width:0"><strong style="font-size:14px;display:block;white-space:nowrap;overflow:hidden;text-overflow:ellipsis">${{esc(x.player)}}</strong><span class="sub">${{esc(x.team)}} · <strong style="color:${{accent}}">${{esc(x.side)}} ${{x.line}} ${{esc(x.market)}}</strong></span></div>
        </div>
        <div style="display:flex;gap:4px;flex-wrap:wrap">${{pin}}${{tag}}</div>
      </div>
      <div style="display:flex;justify-content:space-between;align-items:center;gap:10px;flex-wrap:wrap">
        <div><strong style="font-size:18px;color:${{accent}}">${{x.hits}}/${{x.gp}}</strong> <span class="sub">(${{x.hit_rate_pct}}% hit · L10 ${{x.l10_hit_cnt}}/10 · ${{esc(x.streak)}})</span><div class="sub" style="font-size:10px">${{isHof?'Season hits':'Stay away'}} (${{x.misses}} misses)${{histNote}}</div></div>
        <div style="display:flex;gap:3px;align-items:center" title="Last 10 games (oldest → newest)">${{dots}}</div>
      </div>
    </div>`;
  }};
  document.getElementById('hofView').innerHTML = `
    <div style="display:grid;grid-template-columns:repeat(auto-fit,minmax(320px,1fr));gap:14px">
      <div class="card" style="margin-bottom:0;border-color:rgba(34,227,160,.35)">
        <div style="display:flex;justify-content:space-between;align-items:center;margin-bottom:10px;flex-wrap:wrap;gap:6px">
          <div><strong style="font-size:16px;color:#22E3A0">🏆 Hall of Fame — Ole Reliable</strong><div class="sub">Top 5 NHL Player Props that hit the most (real 2026–27 game logs + tracked bets)</div></div>
          <span class="pill g-A">TOP 5</span>
        </div>
        <div style="display:grid;gap:9px">${{(hofData.hof||[]).map((x,i)=>renderHofCard(x,i,true)).join('')||'<div class="sub">Syncing game logs...</div>'}}</div>
      </div>
      <div class="card" style="margin-bottom:0;border-color:rgba(251,113,133,.35)">
        <div style="display:flex;justify-content:space-between;align-items:center;margin-bottom:10px;flex-wrap:wrap;gap:6px">
          <div><strong style="font-size:16px;color:#FB7185">💀 Wall of Fade — Hall of Shame</strong><div class="sub">Top 5 NHL Player Props that miss the most — stay away or fade</div></div>
          <span class="pill" style="background:rgba(251,113,133,.18);color:#FDA4AF;border:1px solid rgba(251,113,133,.4)">AVOID</span>
        </div>
        <div style="display:grid;gap:9px">${{(hofData.fade||[]).map((x,i)=>renderHofCard(x,i,false)).join('')||'<div class="sub">Syncing game logs...</div>'}}</div>
      </div>
    </div>`;

  // === EXTRA FREE PROPS (PTS / GOALS / ASSISTS / BLOCKS) ===
  const ep = (D.extra_props||[]).filter(x=>!q||x.player.toLowerCase().includes(q)||x.team.toLowerCase().includes(q));
  const fAm = p => {{ const x=Math.max(1,Math.min(99,Number(p||0))); return x>=50 ? Math.round(-100*x/(100-x)) : ('+'+Math.round(100*(100-x)/x)); }};
  const pPois = lam => Math.round((1 - Math.exp(-Math.max(0, Number(lam||0)))) * 100);
  document.getElementById('extraView').innerHTML = `<div style="margin-bottom:8px"><strong>Expanded MoneyPuck Prop Projections &amp; Fair Odds (0 Odds API Credits)</strong> <span class="sub">Goals blended 65/35 with xGoals · Fair 1+ Pt / AT Goal / 1+ Ast / 2+ BLK</span></div><div class="tbl-w"><table><thead><tr><th>Player</th><th>Matchup</th><th>Pos</th><th>Proj PTS (Fair 1+)</th><th>Proj G (AT Fair)</th><th>Proj A (Fair 1+)</th><th>Proj BLK (Fair 2+)</th></tr></thead><tbody>${{ep.map(x=>{{ const pa=pPois(x.proj_a); const p2b=Math.round((1 - Math.exp(-Number(x.proj_blk||0))*(1+Number(x.proj_blk||0)))*100); return `<tr><td><div style="display:flex;gap:8px;align-items:center">${{avatar(x)}}<strong>${{esc(x.player)}}</strong></div></td><td>${{esc(x.matchup)}}</td><td>${{esc(x.pos)}}</td><td><strong>${{x.proj_pts}}</strong> <span class="sub">${{x.p_point_pct}}% (${{fAm(x.p_point_pct)}})</span></td><td><strong>${{x.proj_g}}</strong> <span style="color:var(--em);font-weight:700">${{x.p_goal_pct}}% (${{fAm(x.p_goal_pct)}})</span></td><td><strong>${{x.proj_a}}</strong> <span class="sub">${{pa}}% (${{fAm(pa)}})</span></td><td><strong>${{x.proj_blk}}</strong> <span class="sub">${{p2b}}% (${{fAm(p2b)}})</span></td></tr>`; }}).join('')||'<tr><td colspan="7" class="sub">No players match search.</td></tr>'}}</tbody></table></div>`;

  // === STACKS & RECORD ===
  const st = D.stacks||[];
  document.getElementById('stacksView').innerHTML = st.length ? st.map((s,i)=>`<div class="stack-row"><div><span class="pill g-A">#${{i+1}}</span> <strong>${{esc(s.matchup)}}</strong><div class="sub">${{esc(s.leg1)}}  +  ${{esc(s.leg2)}}</div></div><div style="text-align:right"><strong>${{s.fair_prob_pct}}% (${{s.fair_odds}})</strong><div class="sub">ρ = +${{s.rho}}</div></div></div>`).join('') : '<div class="sub">No correlated same-team stacks meet A/B threshold right now.</div>';
  const cv=D.record.curve||[];
  let svg='<div class="sub" style="margin-top:8px">Cumulative units curve populates automatically as nhl_history.csv / nhl_game_history.csv picks grade.</div>';
  if(cv.length>=2){{const mn=Math.min(0,...cv),mx=Math.max(1,...cv),rg=Math.max(1,mx-mn);svg=`<svg width="100%" viewBox="0 0 400 155" style="background:#050B14;border:1px solid var(--border);border-radius:10px;margin-top:8px"><polyline fill="none" stroke="#22E3A0" stroke-width="2.5" points="${{cv.map((v,i)=>`${{20+i*(360/(cv.length-1))}},${{135-((v-mn)/rg)*115}}`).join(' ')}}"/></svg>`;}}
  document.getElementById('recView').innerHTML=`<div><strong>W-L-P: ${{D.record.w}}-${{D.record.l}}-${{D.record.p}} · Net Units: ${{D.record.units>=0?'+':''}}${{D.record.units}}u</strong>${{svg}}</div>`;
}}
render();
</script></body></html>"""
    with open(out_path, "w", encoding="utf-8") as f:
        f.write(html)
    print(f"Saved NHL v4.1 HUD to: {out_path}")


# =============================================================================
# 9. MAIN PIPELINE & SELF-TESTS (16/16)
# =============================================================================
def fetch_auto_nhl_prizepicks_props(
    target_date: str, slate_games: List[Dict[str, Any]], sk_idx: Dict[str, Dict[str, Any]],
    gl_idx: Dict[str, Dict[str, Any]], espn_odds: Dict[str, Dict[str, Any]],
    use_odds_api: bool = True, max_games: int = 11, max_daily_credits: int = 16,
    min_reserve_credits: int = 100, cache_ttl_sec: int = 12 * 3600,
    extra_markets: bool = False,
) -> Tuple[List[Dict[str, Any]], List[Dict[str, Any]], Dict[str, Any]]:
    """
    100% Automated NHL Player Props Fetcher (NO manual copy/paste required!):
      - Calls sanctioned The Odds API v4 (`bookmakers=prizepicks,fanduel`, 1 region-eq => ~1-2 credits/game!)
      - Caches every game on disk under `cache/odds_api/nhl_{YYYYMMDD}_{eid}.json` (0 credits on repeat runs!)
      - Strict PRIORITY ORDER:
          1) **PrizePicks** lines FIRST (handles integer + half-integer SOG & Saves!)
          2) **FanDuel** fallback ONLY when PrizePicks does not post that player yet
      - Protects monthly 500-credit budget (`min_reserve_credits=100`, `max_daily_credits=16`).
    """
    date_iso = f"{target_date[:4]}-{target_date[4:6]}-{target_date[6:8]}"
    odds_dir = os.path.join(BASE_DIR, "cache", "odds_api")
    os.makedirs(odds_dir, exist_ok=True)
    budget_p = os.path.join(odds_dir, "budget.json")
    sec_p = os.path.join(BASE_DIR, "secrets.json")
    api_key = ""
    if os.path.exists(sec_p):
        try:
            api_key = str(json.load(open(sec_p, encoding="utf-8")).get("the_odds_api_key") or "").strip()
        except Exception:
            api_key = ""

    def _read_budget() -> Dict[str, Any]:
        if os.path.exists(budget_p):
            try:
                return json.load(open(budget_p, encoding="utf-8"))
            except Exception:
                pass
        return {"month": target_date[:6], "day": date_iso, "day_used": 0, "remaining": 500, "used": 0}

    def _save_budget(b: Dict[str, Any]) -> None:
        try:
            with open(budget_p, "w", encoding="utf-8") as f:
                json.dump(b, f, indent=2)
        except OSError:
            pass

    budget = _read_budget()
    if budget.get("day") != date_iso:
        budget["day"] = date_iso
        budget["day_used"] = 0

    meta = {"pp_sog": 0, "fd_sog": 0, "pp_saves": 0, "fd_saves": 0, "cached_games": 0, "fetched_games": 0, "credits_spent": 0}
    if not api_key and not any(fn.startswith(f"nhl_{target_date}_") for fn in os.listdir(odds_dir)):
        return [], [], meta

    # 1) Pull FREE /events list (0 credits!) to map event_id -> home/away
    ev_cache = os.path.join(odds_dir, f"nhl_events_{target_date}.json")
    ev_list: List[Dict[str, Any]] = []
    if os.path.exists(ev_cache) and (time.time() - os.path.getmtime(ev_cache)) <= cache_ttl_sec:
        try:
            ev_list = json.load(open(ev_cache, encoding="utf-8"))
        except Exception:
            ev_list = []
    if not ev_list and api_key:
        try:
            r = requests.get("https://api.the-odds-api.com/v4/sports/icehockey_nhl/events", params={"apiKey": api_key}, timeout=12)
            if r.status_code == 200:
                ev_list = r.json()
                with open(ev_cache, "w", encoding="utf-8") as f:
                    json.dump(ev_list, f)
        except Exception:
            pass

    # Filter events matching target_date (ET)
    matched_events: List[Tuple[str, str, str]] = []
    for ev in ev_list:
        try:
            u = datetime.fromisoformat(str(ev.get("commence_time") or "").replace("Z", "+00:00"))
            ev_dt = u.astimezone(ET_TZ).strftime("%Y%m%d")
        except Exception:
            continue
        if ev_dt != target_date:
            continue
        ht = _lookup_espn_team(ev.get("home_team"))
        at = _lookup_espn_team(ev.get("away_team"))
        if ht and at:
            matched_events.append((str(ev["id"]), at, ht))

    sog_by_player: Dict[str, Dict[str, Any]] = {}
    saves_by_player: Dict[str, Dict[str, Any]] = {}

    for eid, away, home in matched_events[:max_games]:
        cpath = os.path.join(odds_dir, f"nhl_{target_date}_{eid}.json")
        js_data = None
        if os.path.exists(cpath) and (time.time() - os.path.getmtime(cpath)) <= cache_ttl_sec:
            try:
                js_data = (json.load(open(cpath, encoding="utf-8")) or {}).get("data")
                meta["cached_games"] += 1
            except Exception:
                js_data = None
        elif use_odds_api and api_key and int(budget.get("remaining") or 0) > min_reserve_credits and int(meta["credits_spent"]) < max_daily_credits:
            try:
                mkt_str = "player_shots_on_goal,player_total_saves" + (",player_points,player_goals,player_assists,player_blocked_shots" if extra_markets else "")
                r = requests.get(
                    f"https://api.the-odds-api.com/v4/sports/icehockey_nhl/events/{eid}/odds",
                    params={"apiKey": api_key, "bookmakers": "prizepicks,fanduel", "markets": mkt_str, "oddsFormat": "american"},
                    timeout=14,
                )
                last_c = int(r.headers.get("x-requests-last") or 0)
                if r.headers.get("x-requests-remaining") is not None:
                    budget["remaining"] = int(r.headers["x-requests-remaining"])
                if r.headers.get("x-requests-used") is not None:
                    budget["used"] = int(r.headers["x-requests-used"])
                budget["day_used"] = int(budget.get("day_used") or 0) + last_c
                meta["credits_spent"] += last_c
                _save_budget(budget)
                if r.status_code == 200:
                    js_data = r.json()
                    meta["fetched_games"] += 1
                    with open(cpath, "w", encoding="utf-8") as f:
                        json.dump({"ts": int(time.time()), "data": js_data}, f)
            except Exception:
                js_data = None
        if js_data is None and os.path.exists(cpath):
            try:
                js_data = (json.load(open(cpath, encoding="utf-8")) or {}).get("data")
                meta["cached_games"] += 1
            except Exception:
                js_data = None

        if not js_data:
            continue

        # Parse PrizePicks FIRST, then FanDuel as fallback (keeping side-by-side odds!)
        bms = {str(b.get("key") or "").lower(): b for b in (js_data.get("bookmakers") or [])}
        dk = (espn_odds.get(f"{away}@{home}") or {}).get("dk") or {}
        ml_h = float(dk.get("ml_home") or -110)
        ml_a = float(dk.get("ml_away") or -110)
        tot_g = float(dk.get("total_line") or 6.0)

        for bm_key, bm_label in (("prizepicks", "PrizePicks"), ("fanduel", "FanDuel")):
            bm = bms.get(bm_key)
            if not bm:
                continue
            for mkt in (bm.get("markets") or []):
                mk = str(mkt.get("key") or "")
                grouped: Dict[Tuple[str, float], Dict[str, float]] = {}
                for oc in (mkt.get("outcomes") or []):
                    pname = str(oc.get("description") or "").strip()
                    side = str(oc.get("name") or "").lower()
                    pt = oc.get("point")
                    pr = oc.get("price")
                    if not pname or pt is None or side not in ("over", "under"):
                        continue
                    grouped.setdefault((pname, float(pt)), {})[side] = float(pr if pr is not None else -118)
                # Keep single most balanced line per player/market
                best_per_p: Dict[str, Tuple[str, float, Dict[str, float]]] = {}
                for (pname, pt), sdict in grouped.items():
                    if "over" not in sdict and "under" not in sdict:
                        continue
                    pk = norm_name(pname)
                    # Balance metric: closer to even money (-110/-110) wins
                    bal = abs(am_to_prob(sdict.get("over", -118)) - 0.5)
                    if pk not in best_per_p or bal < abs(am_to_prob(best_per_p[pk][2].get("over", -118)) - 0.5):
                        best_per_p[pk] = (pname, pt, sdict)

                for pk, (pname, pt, sdict) in best_per_p.items():
                    if mk == "player_shots_on_goal":
                        # Determine player team from MoneyPuck lookup; skip unmatched players rather than inverting home/away
                        sk = _lookup_skater(sk_idx, pk, home) or _lookup_skater(sk_idx, pk, away)
                        if not sk or sk["team"] not in (home, away):
                            continue
                        tm = sk["team"]
                        op = away if tm == home else home
                        is_h = (tm == home)
                        pos = sk["pos"]
                        # Key by player|team so same-name players on different teams (e.g. Sebastian Aho CAR/NYI) never overwrite!
                        sog_k = f"{pk}|{tm}"
                        if sog_k in sog_by_player and sog_by_player[sog_k]["book"] == "PrizePicks":
                            # Already have PrizePicks! Just attach FanDuel as comparison
                            sog_by_player[sog_k]["alt_odds"][bm_label] = {"line": pt, "over": fmt_am(sdict.get("over", -110)), "under": fmt_am(sdict.get("under", -110))}
                            continue
                        if sog_k in sog_by_player and bm_label == "FanDuel":
                            continue
                        sog_by_player[sog_k] = {
                            "date": date_iso, "player": pname, "pos": pos, "team": tm, "opp": op,
                            "home": is_h, "line": pt, "book": bm_label, "type": "Standard",
                            "over_price": -137.0 if bm_label == "PrizePicks" else sdict.get("over", -118.0),
                            "under_price": -137.0 if bm_label == "PrizePicks" else sdict.get("under", -118.0),
                            "alt_odds": {bm_label: {"line": pt, "over": fmt_am(sdict.get("over", -118)), "under": fmt_am(sdict.get("under", -118))}},
                        }
                    elif mk in ("player_total_saves", "player_saves"):
                        gl = _lookup_goalie(gl_idx, pk, home)
                        if not gl or gl["team"] != home:
                            gl = _lookup_goalie(gl_idx, pk, away)
                        if not gl or gl["team"] not in (home, away):
                            continue
                        tm = gl["team"]
                        op = away if tm == home else home
                        is_h = (tm == home)
                        if pk in saves_by_player and saves_by_player[pk]["book"] == "PrizePicks":
                            continue
                        saves_by_player[pk] = {
                            "date": date_iso, "name": pname, "team": tm, "opp": op, "home": is_h,
                            "line": pt, "book": bm_label, "type": "Standard",
                            "price": int(round(sdict.get("over", -118))),
                            "over_price": float(sdict.get("over", -118)),
                            "under_price": float(sdict.get("under", -118)),
                            "ml_team": ml_h if is_h else ml_a, "ml_opp": ml_a if is_h else ml_h, "total": tot_g,
                        }

    # Expand SOG entries into Over + Under rows for eval_sog_props
    sog_rows: List[Dict[str, Any]] = []
    for item in sog_by_player.values():
        if item["book"] == "PrizePicks":
            meta["pp_sog"] += 1
        else:
            meta["fd_sog"] += 1
        for side_k, pr_k in (("over", "over_price"), ("under", "under_price")):
            sog_rows.append({
                "date": item["date"], "player": item["player"], "pos": item["pos"],
                "team": item["team"], "opp": item["opp"], "home": item["home"],
                "side": side_k, "line": item["line"], "price": item[pr_k],
                "type": item["type"], "book": item["book"], "alt_odds": item["alt_odds"],
            })
    saves_rows = list(saves_by_player.values())
    for sv in saves_rows:
        if sv["book"] == "PrizePicks":
            meta["pp_saves"] += 1
        else:
            meta["fd_saves"] += 1
    return sog_rows, saves_rows, meta


NHL_HOF_CACHE = os.path.join(BASE_DIR, "cache", "nhl_prop_streaks.json")

# User-pinned Hall of Fame ("Ole Reliable") + data-verified 2026-27 Top 5 / Wall of Fade seeds
NHL_HOF_SEEDS = [
    {"player": "John Carlson",     "pid": 8474590, "team": "TBL", "market": "SOG", "side": "OVER",  "line": 1.5, "user_pinned": True},
    {"player": "Jackson LaCombe",  "pid": 8481605, "team": "ANA", "market": "SOG", "side": "UNDER", "line": 1.5, "user_pinned": True},
    {"player": "Gavin McKenna",    "pid": 8486067, "team": "TOR", "market": "SOG", "side": "UNDER", "line": 1.5, "user_pinned": True},
    {"player": "Cutter Gauthier",  "pid": 8483445, "team": "ANA", "market": "SOG", "side": "OVER",  "line": 2.5, "user_pinned": False},
    {"player": "Matthew Schaefer", "pid": 8485366, "team": "NYI", "market": "SOG", "side": "OVER",  "line": 2.5, "user_pinned": False},
]

NHL_FADE_SEEDS = [
    {"player": "Marcus Pettersson", "pid": 8477969, "team": "NYR", "market": "SOG", "side": "OVER", "line": 1.5, "user_pinned": False},
    {"player": "Tyler Myers",       "pid": 8474574, "team": "DAL", "market": "SOG", "side": "OVER", "line": 1.5, "user_pinned": False},
    {"player": "Jayden Struble",    "pid": 8481593, "team": "NSH", "market": "SOG", "side": "OVER", "line": 1.5, "user_pinned": False},
    {"player": "Martin Fehervary",  "pid": 8480796, "team": "WSH", "market": "SOG", "side": "OVER", "line": 1.5, "user_pinned": False},
    {"player": "Alexandre Carrier", "pid": 8478851, "team": "MTL", "market": "SOG", "side": "OVER", "line": 1.5, "user_pinned": False},
]


def _nhl_streak_label(bools_newest_first: List[bool]) -> str:
    if not bools_newest_first:
        return "—"
    first = bools_newest_first[0]
    cnt = 0
    for b in bools_newest_first:
        if b == first:
            cnt += 1
        else:
            break
    return f"{'W' if first else 'L'}{cnt}"


def build_nhl_hof_and_fade(
    all_props: List[Dict[str, Any]],
    slate_games: List[Dict[str, Any]],
    season_id: str,
) -> Dict[str, List[Dict[str, Any]]]:
    """Build persistent NHL Hall of Fame (Ole Reliable) & Wall of Fade (Hall of Shame).
    Pulls REAL 2026-27 NHL player game logs (0 Odds API credits), merges graded nhl_history.csv
    records per specific bet, and persists to cache/nhl_prop_streaks.json.
    """
    slate_teams = set()
    for g in (slate_games or []):
        slate_teams.add(norm_team(g.get("home")))
        slate_teams.add(norm_team(g.get("away")))

    # Merge any settled player props from nhl_history.csv so tracked hit counts grow automatically!
    hist_counts: Dict[str, List[int]] = {}
    if os.path.exists(PROP_HIST):
        try:
            with open(PROP_HIST, "r", encoding="utf-8", errors="ignore", newline="") as f:
                for r in csv.DictReader(f):
                    res = str(r.get("result") or "").strip().upper()
                    if res not in ("W", "WIN", "L", "LOSS"):
                        continue
                    key = f"{norm_name(r.get('player'))}|{str(r.get('market')).upper()}|{str(r.get('side')).upper()}|{float(r.get('line') or 0):.1f}"
                    hist_counts.setdefault(key, []).append(1 if res in ("W", "WIN") else 0)
        except Exception:
            pass

    def _hydrate(seed_list: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
        out: List[Dict[str, Any]] = []
        for s in seed_list:
            pid, nm, tm, mkt, side, ln = int(s["pid"]), s["player"], norm_team(s["team"]), s["market"], s["side"], float(s["line"])
            js = http_get_json(f"{NHL_API}/player/{pid}/game-log/{season_id}/2", cache_name=f"sglog_{season_id}_{pid}.json", ttl=3600 * 6)
            gl = (js or {}).get("gameLog") or []
            sogs = [int(g.get("shots") or 0) for g in gl]
            hits_nf = [(x > ln if side == "OVER" else x < ln) for x in sogs]
            gp = len(hits_nf)
            hits = sum(1 for b in hits_nf if b)
            misses = gp - hits
            l10_nf = hits_nf[:10]
            l10_chrono = [1 if b else 0 for b in reversed(l10_nf)]
            hk = f"{norm_name(nm)}|{mkt.upper()}|{side.upper()}|{ln:.1f}"
            h_list = hist_counts.get(hk) or []
            hist_rec = f"{sum(h_list)}-{len(h_list) - sum(h_list)}" if h_list else ""
            out.append({
                "player": nm, "pid": pid, "team": tm, "market": mkt, "side": side, "line": ln,
                "headshot_url": headshot_url(pid, tm, season_id),
                "user_pinned": bool(s.get("user_pinned")),
                "gp": gp, "hits": hits, "misses": misses,
                "hit_rate_pct": round((100.0 * hits / gp), 1) if gp else 0.0,
                "l10_hit_cnt": sum(l10_chrono),
                "l10_hits": l10_chrono,
                "streak": _nhl_streak_label(hits_nf),
                "on_slate": tm in slate_teams,
                "hist_rec": hist_rec,
            })
        return out

    hof = _hydrate(NHL_HOF_SEEDS)
    fade = _hydrate(NHL_FADE_SEEDS)
    # Sort Wall of Fade by lowest hit rate first (worst misses at #1!)
    fade.sort(key=lambda x: (x["hit_rate_pct"], -x["misses"]))
    # Keep user-pinned Hall of Fame starters first, sorted by hit count / L10!
    hof.sort(key=lambda x: (0 if x["user_pinned"] else 1, -x["hit_rate_pct"], -x["hits"]))

    data = {
        "updated_et": datetime.now(ET_TZ).strftime("%b %d · %I:%M %p ET").lstrip("0"),
        "hof": hof[:5],
        "fade": fade[:5],
    }
    try:
        os.makedirs(os.path.dirname(NHL_HOF_CACHE), exist_ok=True)
        with open(NHL_HOF_CACHE, "w", encoding="utf-8") as cf:
            json.dump(data, cf, indent=2)
    except Exception:
        pass
    return data


def run_nhl_pipeline(
    explicit_date: Optional[str] = None, include_all_board_dates: bool = False,
    pp_mode_override: Optional[str] = None, no_log: bool = False,
    use_odds_api: bool = True, max_nhl_credits: int = 16,
    extra_markets: bool = False,
) -> Dict[str, Any]:
    target_date, slate_label = detect_active_slate_date(explicit_date)
    date_iso = f"{target_date[:4]}-{target_date[4:6]}-{target_date[6:8]}"
    mp_yr, season_id = nhl_season_codes(target_date)
    tune = load_tune_params()
    _cr_lbl = f"max {max_nhl_credits} Odds API credits" if use_odds_api else "0 Odds API credits"
    print(f"[NHL v4.0] Slate: {slate_label} ({date_iso}) | Season: {season_id} | tune lambda={tune['ridge_lambda']} | {_cr_lbl}")

    print("1. Fetching season schedule, rest days, standings & close-game rates...")
    sched_info = fetch_season_schedule_summary(target_date)
    standings = fetch_nhl_standings()
    print(f"   {len(sched_info['completed_games'])} completed | {len(sched_info['slate_games'])} slate games | {len(standings)} teams standings")

    print("2. Fetching live MoneyPuck CSVs + ESPN injuries, news & F/D positional splits...")
    mp_sk, mp_gl, mp_tm = fetch_mp_csv("skaters", mp_yr), fetch_mp_csv("goalies", mp_yr), fetch_mp_csv("teams", mp_yr)
    mp_status = "LIVE" if (mp_sk is not None and mp_gl is not None and mp_tm is not None) else "FALLBACK"
    tm_prof, whistle_map = build_team_profiles(mp_tm)
    sk_idx, gl_idx = build_mp_lookup(mp_sk, mp_gl)
    pos_sog_mults, per_splits, blk_pg = build_pos_sog_and_period_splits(sched_info["completed_games"], max_sample=64)
    team_gp_map = {tm: int(st.get("gp") or 35) for tm, st in standings.items()}
    inj_by_team, team_vac = fetch_nhl_injuries(sk_idx, gl_idx, team_gp_map)
    news_list = fetch_nhl_news()
    tot_inj = sum(len(v) for v in inj_by_team.values())
    print(f"   MoneyPuck: {mp_status} | Skaters={len(sk_idx)} Goalies={len(gl_idx)} | PosSOG={len(pos_sog_mults)}t | PeriodSplits={len(per_splits)}t | Injuries={tot_inj} | News={len(news_list)}")

    print("3. Fetching H2H, Special Teams, Goalie B2B/Confirmations, Referees & 6 Kalshi markets...")
    game_ctx = fetch_game_matchup_context(sched_info["slate_games"], gl_idx, news_list=news_list, target_date=target_date, season_id=season_id, inj_by_team=inj_by_team)
    srs, lg_gpg, hfa = compute_nhl_ridge_srs(sched_info["completed_games"], tm_prof, ridge_lambda=float(tune.get("ridge_lambda", 8.0)), xg_blend=float(tune.get("xg_blend", 0.65)))
    dc_rho = float(tune.get("dc_rho", fit_dixon_coles_rho(sched_info["completed_games"], lg_gpg)))
    en_rates_map = compute_team_en_rates(sched_info["completed_games"])
    espn_odds = fetch_espn_nhl_odds(target_date)
    kalshi_mkts = fetch_kalshi_nhl_markets(target_date)
    pm_nhl_mkts = fetch_polymarket_nhl_game_lines(sched_info["slate_games"], target_date)
    _pm_only_cnt = len(pm_nhl_mkts)
    try:
        import novig_client
        _nv_nhl = novig_client.fetch_novig_game_lines("NHL", target_date)
        for _nmu, _nent in _nv_nhl.items():
            pm_dst = pm_nhl_mkts.setdefault(_nmu, {"ml": {}, "spreads": [], "totals": []})
            pm_dst.setdefault("nv_ml", {})
            pm_dst.setdefault("nv_spreads", [])
            pm_dst.setdefault("nv_totals", [])
            if (_nent.get("ml") or {}).get("home", {}).get("Novig"):
                pm_dst["nv_ml"][_nmu.split("@")[1]] = int(str(_nent["ml"]["home"]["Novig"]).replace("+", ""))
            if (_nent.get("ml") or {}).get("away", {}).get("Novig"):
                pm_dst["nv_ml"][_nmu.split("@")[0]] = int(str(_nent["ml"]["away"]["Novig"]).replace("+", ""))
            for _ns in (_nent.get("spreads") or []):
                pm_dst["nv_spreads"].append({"team": _ns["team"], "line": _ns["line"], "odds": int(str(_ns["odds"]).replace("+", ""))})
            for _nt in (_nent.get("totals") or []):
                pm_dst["nv_totals"].append({"line": _nt["line"], "over": int(str(_nt["over"]).replace("+", "")), "under": int(str(_nt["under"]).replace("+", ""))})
    except Exception as _nv_err:
        print(f"   [WARN] Novig NHL skipped: {_nv_err}")
        _nv_nhl = {}
    print(f"   Kalshi: ML={len(kalshi_mkts['ml'])} SPR={len(kalshi_mkts['spread'])} TOT={len(kalshi_mkts['total'])} 1P_ML={len(kalshi_mkts['1p_ml'])} 1P_SPR={len(kalshi_mkts['1p_spread'])} 1P_TOT={len(kalshi_mkts['1p_total'])} | Polymarket={_pm_only_cnt}g | Novig={len(_nv_nhl)}g | DC rho={dc_rho}")
    game_cards, game_lines = build_nhl_games_and_lines(sched_info, tm_prof, srs, lg_gpg, hfa, espn_odds, kalshi_mkts, standings, inj_by_team, team_vac, game_ctx, news_list, target_date, per_splits=per_splits, dc_rho=dc_rho, en_rates_map=en_rates_map, pm_nhl=pm_nhl_mkts, pos_sog_mults=pos_sog_mults)

    board = load_board()
    pp_mode = pp_mode_override or str(board.get("pp_mode") or "power2")
    std_mult = float(PP_MULT_PRESETS.get(pp_mode, math.sqrt(3.0)))

    print("4. Fetching automated PrizePicks-first NHL props (FanDuel fallback, cached)...")
    auto_sog, auto_saves, pp_meta = fetch_auto_nhl_prizepicks_props(
        target_date, sched_info["slate_games"], sk_idx, gl_idx, espn_odds,
        use_odds_api=use_odds_api, max_daily_credits=max_nhl_credits,
        extra_markets=extra_markets,
    )
    print(f"   Auto props: PrizePicks SOG={pp_meta['pp_sog']} SAVES={pp_meta['pp_saves']} | FanDuel fallback SOG={pp_meta['fd_sog']} SAVES={pp_meta['fd_saves']} | cached={pp_meta['cached_games']} fetched={pp_meta['fetched_games']} credits={pp_meta['credits_spent']}")

    def _filt(lst: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
        return lst if include_all_board_dates else [r for r in lst if not r.get("date") or str(r.get("date")) == date_iso]

    toi_items = _filt(board.get("toi_lines") or [])
    # When live automated PrizePicks/FanDuel SOG lines load, do NOT mix stale manual fallback Demon lines!
    sog_items = auto_sog if auto_sog else _filt(board.get("sog_lines") or [])
    save_items = auto_saves if auto_saves else _filt(board.get("saves_lines") or [])

    print(f"5. Running 10K-15K prop sims (TOI={len(toi_items)}, SOG={len(sog_items)}, SAVES={len(save_items)}, mode={pp_mode})...")
    toi_rows, toi_mem = eval_toi_props(toi_items, sk_idx, sched_info, whistle_map, team_vac, season_id, std_mult, inj_by_team=inj_by_team)
    sog_rows = eval_sog_props(sog_items, sk_idx, tm_prof, toi_mem, team_vac, season_id, std_mult, pos_sog_mults=pos_sog_mults, game_cards=game_cards, game_ctx=game_ctx, inj_by_team=inj_by_team, sched_info=sched_info)
    save_rows = eval_goalie_saves(save_items, gl_idx, tm_prof, season_id, std_mult, inj_by_team=inj_by_team, game_cards=game_cards, game_ctx=game_ctx, sched_info=sched_info, team_vac=team_vac, pos_sog_mults=pos_sog_mults, target_date=target_date)
    all_props = sorted(toi_rows + sog_rows + save_rows, key=lambda r: (0 if r["grade"] == "A" else (1 if r["grade"] == "B" else 2), -r["edge_pct"]))
    try:
        import sniper_gate as _sg
        _sg.annotate_props_with_sniper(all_props, "NHL")
        _sg.annotate_game_lines_with_sniper(game_lines, "NHL")
    except Exception:
        pass
    extra_props = build_extra_prop_projections(sched_info["slate_games"], sk_idx, blk_pg, season_id)
    stacks = build_correlated_stacks(all_props, game_lines)

    bad_prob = [x for x in all_props if not (0.0 <= x["win_prob_pct"] <= 100.0) or not math.isfinite(x["proj"])]
    print(f"   Audit: {len(all_props)} props | extra_proj={len(extra_props)} | prob_flags={len(bad_prob)} | stacks={len(stacks)}")

    if not no_log:
        auto_grade_pending(season_id)
        _log_nhl_history(target_date, all_props, game_lines)
    rec = _read_record_summary()
    hof_fade = build_nhl_hof_and_fade(all_props, sched_info["slate_games"], season_id)
    # Tag live props today that match Hall of Fame / Wall of Fade!
    hof_keys = {(norm_name(x["player"]), x["market"], x["side"], float(x["line"])) for x in hof_fade["hof"]}
    fade_keys = {(norm_name(x["player"]), x["market"], x["side"], float(x["line"])) for x in hof_fade["fade"]}
    for pr in all_props:
        pk_hof = (norm_name(pr.get("player")), str(pr.get("market")), str(pr.get("side")).upper(), float(pr.get("line") or 0))
        if pk_hof in hof_keys:
            pr["hof_badge"] = "OLE RELIABLE"
            pr["source"] = (str(pr.get("source") or "") + " • 🏆 HOF").strip(" •")
        elif pk_hof in fade_keys:
            pr["hof_badge"] = "FADE ALERT"
            pr["source"] = (str(pr.get("source") or "") + " • 💀 FADE").strip(" •")
    payload = {
        "version": "5.1", "target_date": target_date, "slate_label": slate_label,
        "updated_et": datetime.now(ET_TZ).strftime("%b %d · %I:%M %p ET").lstrip("0"),
        "mp_status": mp_status, "pp_mode": pp_mode, "tune": tune,
        "slate_games_count": len(game_cards), "total_injuries": tot_inj,
        "pp_meta": pp_meta, "extra_props": extra_props,
        "games": game_cards, "game_lines": game_lines, "props": all_props,
        "hof_fade": hof_fade,
        "stacks": stacks, "record": rec, "discord_ansi": format_discord_ansi(slate_label, all_props, rec),
    }
    with open(NHL_JSON, "w", encoding="utf-8") as f:
        json.dump(payload, f, indent=2)
    save_nhl_html(payload, NHL_HTML)
    ab_p = sum(1 for x in all_props if x["grade"] in ("A", "B"))
    ab_g = sum(1 for x in game_lines if x["grade"] in ("A", "B"))
    print(f"NHL v4.0 SUMMARY: {len(game_cards)} games | {ab_g} A/B game lines | {len(all_props)} props ({ab_p} A/B) | extra={len(extra_props)} | PP={pp_meta['pp_sog']} FD={pp_meta['fd_sog']} | {tot_inj} injuries | credits={pp_meta['credits_spent']}")
    return payload


def run_self_tests() -> None:
    p = 0
    assert norm_team("LA") == "LAK" and norm_team("UTAH") == "UTA" and norm_team("TB") == "TBL"; p += 1
    assert norm_name("J.T. Miller Jr.") == "j t miller" and norm_name("Tim Stützle") == "tim stutzle"; p += 1
    mgl = pd.DataFrame([{"playerid": 8478048, "name": "Igor Shesterkin", "team": "NYR", "situation": "all", "games_played": 20, "ongoal": 600.0, "goals": 48.0, "xgoals": 54.0}])
    mgl["key"] = mgl["name"].map(norm_name)
    _, gi = build_mp_lookup(None, mgl)
    assert gi["igor shesterkin"]["saves"] == 552.0 and gi["igor shesterkin"]["gsax"] == 6.0; p += 1
    es, po, pu, ppu = sim_goalie_saves(29.0, 0.91, 25.5, n_sims=10000, rng=np.random.default_rng(7))
    assert 25.0 < es < 27.5 and abs(po + pu + ppu - 1.0) < 1e-6 and ppu == 0.0; p += 1
    _, po2, pu2, ppu2 = sim_goalie_saves(28.0, 0.91, 25.0, n_sims=10000, rng=np.random.default_rng(7))
    assert ppu2 > 0.01 and abs(po2 + pu2 + ppu2 - 1.0) < 1e-6; p += 1
    sims = sim_nhl_game_10k(3.1, 2.9, n_sims=10000, seed=42)
    assert np.all(sims["margin"] != 0) and "margin_1p" in sims and 0.14 < float(sims["ot_rate"][0]) < 0.34; p += 1
    assert fmt_am(-100) == "+100" and fmt_american(2.0) == "+100"; p += 1
    assert nhl_season_codes("20261226") == (2026, "20262027"); p += 1
    sh, fl, nt = eval_streak_and_hook([3, 3, 3, 4, 3], 2.5, "over", "D")
    assert fl and sh == 1.0 and "streak" in nt and "hook" in nt and "D block" not in nt; p += 1
    mg = [
        {"date": "2026-12-20", "home": "FLA", "away": "SJS", "home_score": 4, "away_score": 1, "is_ot": False},
        {"date": "2026-12-21", "home": "MIN", "away": "BUF", "home_score": 3, "away_score": 2, "is_ot": False},
        {"date": "2026-12-22", "home": "EDM", "away": "TBL", "home_score": 3, "away_score": 2, "is_ot": True},
        {"date": "2026-12-22", "home": "SJS", "away": "FLA", "home_score": 1, "away_score": 4, "is_ot": False},
    ] * 6
    srs, gpg, hfa = compute_nhl_ridge_srs(mg, pd.DataFrame())
    assert srs["FLA"] > srs["SJS"] and 2.5 <= gpg <= 3.6; p += 1
    # Demon strike guard check (Hartman/Bennett/Karlsson 1.5 Demon when proj ~2.2)
    mock_sk = {"ryan hartman|MIN": {"pid": 1, "name": "Ryan Hartman", "key": "ryan hartman", "team": "MIN", "pos": "F", "pos_raw": "C", "gp": 35, "toi_pg": 15.0, "ev_toi_pg": 13.0, "pp_toi_pg": 2.0, "pk_toi_pg": 0.0, "sog_pg": 2.3, "ev_min_tot": 455.0, "ev_sog_tot": 65.0, "ev_icf_tot": 120.0, "pp_min_tot": 70.0, "pp_sog_tot": 15.0, "pp_icf_tot": 28.0, "pk_sog_tot": 0.0}}
    sres = eval_sog_props([{"date": "2026-12-26", "player": "Ryan Hartman", "pos": "F", "team": "MIN", "opp": "WPG", "home": True, "side": "over", "line": 1.5, "price": 140, "type": "Demon"}], mock_sk, pd.DataFrame(), {}, {}, "20262027", math.sqrt(3))
    assert sres[0]["caution"] and "VERIFY STRIKE" in sres[0]["caution_note"] and sres[0]["grade"] == "CHK"; p += 1
    # Correlated stacks builder
    stks = build_correlated_stacks([
        {"player": "A", "team": "BUF", "matchup": "BUF vs NJD", "side": "OVER", "line": 1.5, "market": "SOG", "win_prob_pct": 65.0, "grade": "A", "caution_note": ""},
        {"player": "B", "team": "BUF", "matchup": "BUF vs NJD", "side": "OVER", "line": 1.5, "market": "SOG", "win_prob_pct": 62.0, "grade": "B", "caution_note": ""},
    ], [])
    assert len(stks) == 1 and stks[0]["rho"] > 0 and stks[0]["fair_prob_pct"] > 40.0; p += 1
    # NHL v3.0: travel miles, TZ shift, COL altitude, 3-way & exact scores
    tr = arena_travel_metrics("NYR", "LAK")
    assert tr["miles"] > 2400 and tr["tz_shift"] == 3; p += 1
    assert NHL_ARENAS["COL"][3] >= 5000 and abs(sims["p_home_reg"] + sims["p_away_reg"] + sims["p_tie_reg"] - 1.0) < 1e-6 and len(sims["exact_scores"]) == 5; p += 1
    # NHL v4.1: verify blockedShotAttemptsAgainst (NOT For!) drives block_mult
    mp_mock_tm = pd.DataFrame([
        {"team": "SEA", "situation": "all", "games_played": 30, "shotsongoalfor": 850, "shotsongoalagainst": 850, "shotattemptsagainst": 1800, "shotattemptsfor": 1600, "blockedshotattemptsagainst": 540, "blockedshotattemptsfor": 330, "penaltiesfor": 100, "penaltiesagainst": 100, "goalsfor": 90, "goalsagainst": 90, "xgoalsfor": 90, "xgoalsagainst": 90, "xgoalspercentage": 0.5, "reboundsagainst": 50},
        {"team": "FLA", "situation": "all", "games_played": 30, "shotsongoalfor": 850, "shotsongoalagainst": 850, "shotattemptsagainst": 1600, "shotattemptsfor": 1700, "blockedshotattemptsagainst": 360, "blockedshotattemptsfor": 510, "penaltiesfor": 100, "penaltiesagainst": 100, "goalsfor": 90, "goalsagainst": 90, "xgoalsfor": 90, "xgoalsagainst": 90, "xgoalspercentage": 0.5, "reboundsagainst": 50},
        {"team": "SEA", "situation": "5on5", "games_played": 30, "xgoalspercentage": 0.5},
        {"team": "FLA", "situation": "5on5", "games_played": 30, "xgoalspercentage": 0.5},
    ])
    mp_mock_tm["team"] = mp_mock_tm["team"].map(norm_team)
    tp_chk, _ = build_team_profiles(mp_mock_tm)
    assert tp_chk.loc["SEA"]["blk_pct"] > tp_chk.loc["FLA"]["blk_pct"] and tp_chk.loc["SEA"]["block_mult"] < tp_chk.loc["FLA"]["block_mult"]; p += 1
    # NHL v5.0 math upgrades checks: Shin devig, log-odds blend, EB alpha, Dixon-Coles rho, compound SOG, EN rates
    sp1, sp2 = devig_shin(0.70, 0.36)
    assert abs(sp1 + sp2 - 1.0) < 1e-6 and sp2 < 0.36 / 1.06; p += 1
    assert 0.40 < blend_log_odds(0.42, 0.42, 0.25) < 0.44 and blend_log_odds(0.42, 0.42, 0.25) < 0.45; p += 1
    a_chalk = fit_nhl_eb_alpha([2, 2, 2, 2, 2, 2, 2, 2], 0.08, prior_n=10.0)
    a_wild = fit_nhl_eb_alpha([0, 6, 0, 5, 1, 7, 0, 5], 0.08, prior_n=10.0)
    assert a_chalk < 0.08 < a_wild; p += 1
    cm, cv, cd = sim_sog_compound(2.5, 0.08, p_ot=0.25, n_sims=4000, seed=99)
    assert 2.2 < cm < 2.9 and cv > cm * 0.9; p += 1
    en_m = compute_team_en_rates(mg)
    assert "MIN" in en_m and "BUF" in en_m and 0.35 <= en_m["MIN"]["en1"] <= 0.65; p += 1
    assert -0.18 <= fit_dixon_coles_rho(mg) <= 0.02; p += 1
    # NHL v5.1 shot-environment regression checks (zero inversion, zero block double-count, PK SA/60, goalie H/A & B2B!)
    _mock_tm_shot = pd.DataFrame([
        {"team": "SEA", "situation": "all", "games_played": 36, "icetime": 129600, "shotsongoalfor": 891, "shotsongoalagainst": 1104, "shotattemptsfor": 1781, "shotattemptsagainst": 2385, "scoreadjustedshotsattemptsfor": 1793, "scoreadjustedshotsattemptsagainst": 2405, "blockedshotattemptsagainst": 629, "blockedshotattemptsfor": 436, "missedshotsagainst": 652, "penaltiesfor": 119, "penaltiesagainst": 120, "goalsfor": 120, "goalsagainst": 133, "xgoalsfor": 97, "xgoalsagainst": 123, "xgoalspercentage": 0.44, "reboundsagainst": 136},
        {"team": "CAR", "situation": "all", "games_played": 38, "icetime": 136800, "shotsongoalfor": 1285, "shotsongoalagainst": 861, "shotattemptsfor": 2500, "shotattemptsagainst": 1811, "scoreadjustedshotsattemptsfor": 2480, "scoreadjustedshotsattemptsagainst": 1825, "blockedshotattemptsagainst": 527, "blockedshotattemptsfor": 580, "missedshotsagainst": 423, "penaltiesfor": 115, "penaltiesagainst": 125, "goalsfor": 130, "goalsagainst": 98, "xgoalsfor": 132, "xgoalsagainst": 95, "xgoalspercentage": 0.58, "reboundsagainst": 100},
        {"team": "SEA", "situation": "5on5", "games_played": 36, "icetime": 108000, "shotsongoalfor": 713, "shotsongoalagainst": 875, "xgoalspercentage": 0.44},
        {"team": "CAR", "situation": "5on5", "games_played": 38, "icetime": 114000, "shotsongoalfor": 1040, "shotsongoalagainst": 680, "xgoalspercentage": 0.58},
        {"team": "SEA", "situation": "5on4", "games_played": 36, "icetime": 9300, "shotsongoalfor": 117, "shotsongoalagainst": 23},
        {"team": "CAR", "situation": "5on4", "games_played": 38, "icetime": 10500, "shotsongoalfor": 170, "shotsongoalagainst": 20},
        {"team": "SEA", "situation": "4on5", "games_played": 36, "icetime": 8900, "shotsongoalfor": 7, "shotsongoalagainst": 150},
        {"team": "CAR", "situation": "4on5", "games_played": 38, "icetime": 9000, "shotsongoalfor": 12, "shotsongoalagainst": 95},
        {"team": "SEA", "situation": "other", "games_played": 36, "icetime": 4700, "shotsongoalfor": 54, "shotsongoalagainst": 77},
        {"team": "CAR", "situation": "other", "games_played": 38, "icetime": 4500, "shotsongoalfor": 75, "shotsongoalagainst": 45},
    ])
    _mock_tm_shot["team"] = _mock_tm_shot["team"].map(norm_team)
    _tp_shot, _ = build_team_profiles(_mock_tm_shot)
    # 1) SEA (30.7 SGA/g) must have strictly higher supp_idx & pk_sa_idx than CAR (22.7 SGA/g)
    assert _tp_shot.loc["SEA"]["supp_idx"] > _tp_shot.loc["CAR"]["supp_idx"] and _tp_shot.loc["SEA"]["pk_sa_idx"] > _tp_shot.loc["CAR"]["pk_sa_idx"]; p += 1
    # 2) Same team shooting vs SEA must get strictly higher exp_sog than vs CAR
    _env_vs_sea = compute_matchup_shot_env("CAR", "SEA", True, _tp_shot)
    _env_vs_car = compute_matchup_shot_env("SEA", "CAR", True, _tp_shot)
    assert _env_vs_sea["exp_sog"] > _env_vs_car["exp_sog"] + 5.0 and _env_vs_sea["tier"] == "SMASH" and _env_vs_car["tier"] == "ELITE DEF"; p += 1
    # 3) Skater SOG prop (Forward AND D-man) must project strictly higher vs SEA than vs CAR!
    _sk_t = {
        "test f|BUF": {"pid": 9001, "name": "Test F", "key": "test f", "team": "BUF", "pos": "F", "pos_raw": "C", "gp": 35, "toi_pg": 17.5, "ev_toi_pg": 14.5, "pp_toi_pg": 3.0, "pk_toi_pg": 0.0, "sog_pg": 2.6, "ev_min_tot": 500.0, "ev_sog_tot": 70.0, "ev_icf_tot": 128.0, "pp_min_tot": 105.0, "pp_sog_tot": 20.0, "pp_icf_tot": 34.0, "pk_sog_tot": 0.0},
        "test d|BUF": {"pid": 9002, "name": "Test D", "key": "test d", "team": "BUF", "pos": "D", "pos_raw": "D", "gp": 35, "toi_pg": 22.0, "ev_toi_pg": 19.0, "pp_toi_pg": 3.0, "pk_toi_pg": 0.0, "sog_pg": 2.1, "ev_min_tot": 660.0, "ev_sog_tot": 54.0, "ev_icf_tot": 120.0, "pp_min_tot": 105.0, "pp_sog_tot": 19.0, "pp_icf_tot": 38.0, "pk_sog_tot": 0.0},
    }
    _sf_sea = eval_sog_props([{"date": "2026-12-29", "player": "Test F", "pos": "F", "team": "BUF", "opp": "SEA", "home": True, "side": "over", "line": 2.5, "price": -115, "type": "Standard"}], _sk_t, _tp_shot, {}, {}, "20262027", math.sqrt(3))
    _sf_car = eval_sog_props([{"date": "2026-12-29", "player": "Test F", "pos": "F", "team": "BUF", "opp": "CAR", "home": True, "side": "over", "line": 2.5, "price": -115, "type": "Standard"}], _sk_t, _tp_shot, {}, {}, "20262027", math.sqrt(3))
    _sd_sea = eval_sog_props([{"date": "2026-12-29", "player": "Test D", "pos": "D", "team": "BUF", "opp": "SEA", "home": True, "side": "over", "line": 2.5, "price": -115, "type": "Standard"}], _sk_t, _tp_shot, {}, {}, "20262027", math.sqrt(3))
    _sd_car = eval_sog_props([{"date": "2026-12-29", "player": "Test D", "pos": "D", "team": "BUF", "opp": "CAR", "home": True, "side": "over", "line": 2.5, "price": -115, "type": "Standard"}], _sk_t, _tp_shot, {}, {}, "20262027", math.sqrt(3))
    assert _sf_sea[0]["proj"] > _sf_car[0]["proj"] + 0.35 and _sd_sea[0]["proj"] > _sd_car[0]["proj"] + 0.25; p += 1
    # 4) Goalie Saves: road goalie faces more SA than home goalie in identical matchup, and B2B defending team allows more SA!
    _env_away_g = compute_matchup_shot_env("CAR", "SEA", True, _tp_shot, atk_rest=2, def_rest=2)
    _env_home_g = compute_matchup_shot_env("CAR", "SEA", False, _tp_shot, atk_rest=2, def_rest=2)
    _env_b2b_d = compute_matchup_shot_env("CAR", "SEA", True, _tp_shot, atk_rest=2, def_rest=1)
    assert _env_away_g["exp_sog"] > _env_home_g["exp_sog"] and _env_b2b_d["exp_sog"] > _env_away_g["exp_sog"]; p += 1
    # 5) Goalie Saves prop eval agrees with shot env (SEA goalie vs CAR faces WAY more shots than CAR goalie vs SEA!)
    _gl_t = {
        "g sea|SEA": {"pid": 9101, "name": "G Sea", "key": "g sea", "team": "SEA", "gp": 20, "sa": 600.0, "ga": 56.0, "saves": 544.0, "sv_pct": 0.907, "gsax": 1.0, "gsax60": 0.05, "hd_sv_pct": 0.830, "reb_pct": 12.0},
        "g car|CAR": {"pid": 9102, "name": "G Car", "key": "g car", "team": "CAR", "gp": 20, "sa": 460.0, "ga": 43.0, "saves": 417.0, "sv_pct": 0.907, "gsax": 1.0, "gsax60": 0.05, "hd_sv_pct": 0.830, "reb_pct": 12.0},
    }
    _gv_sea = eval_goalie_saves([{"date": "2026-12-29", "name": "G Sea", "team": "SEA", "opp": "CAR", "home": False, "line": 25.5}], _gl_t, _tp_shot, "20262027", math.sqrt(3))
    _gv_car = eval_goalie_saves([{"date": "2026-12-29", "name": "G Car", "team": "CAR", "opp": "SEA", "home": True, "line": 25.5}], _gl_t, _tp_shot, "20262027", math.sqrt(3))
    assert _gv_sea[0]["proj"] > _gv_car[0]["proj"] + 6.0 and _gv_sea[0]["detail"]["proj_sa"] > _gv_car[0]["detail"]["proj_sa"] + 6.0; p += 1
    # 6) Audit regression checks: trend neutrality, cross-line FD devig guard, pcache home/away isolation, LIVE goalie gate, missing cols
    assert abs(_recent_sga_trend("CAR", 22.66, {"CAR": {"n_sog_games": 5, "sum_sga_recent": 5 * 22.66}}) - 1.0) < 1e-6; p += 1
    assert abs(_recent_sga_trend("SEA", 30.67, {"SEA": {"n_sog_games": 5, "sum_sga_recent": 5 * 30.67}}) - 1.0) < 1e-6; p += 1
    _fd_mm = eval_sog_props([
        {"date": "2026-12-29", "player": "Test F", "pos": "F", "team": "BUF", "opp": "SEA", "home": True, "side": "under", "line": 2.0, "price": -137, "type": "Standard", "book": "PrizePicks", "alt_odds": {"FanDuel": {"line": 2.5, "over": "+150", "under": "-198"}}},
        {"date": "2026-12-29", "player": "Test F", "pos": "F", "team": "BUF", "opp": "SEA", "home": True, "side": "under", "line": 2.0, "price": -137, "type": "Standard", "book": "PrizePicks", "alt_odds": {}},
    ], _sk_t, _tp_shot, {}, {}, "20262027", math.sqrt(3))
    assert abs(_fd_mm[0]["mkt_prob_devig"] - _fd_mm[1]["mkt_prob_devig"]) < 1e-6; p += 1
    _ha_iso = eval_sog_props([
        {"date": "2026-12-29", "player": "Test F", "pos": "F", "team": "BUF", "opp": "SEA", "home": True, "side": "over", "line": 2.5, "price": -115, "type": "Standard"},
        {"date": "2026-12-29", "player": "Test F", "pos": "F", "team": "BUF", "opp": "SEA", "home": False, "side": "over", "line": 2.5, "price": -115, "type": "Standard"},
    ], _sk_t, _tp_shot, {}, {}, "20262027", math.sqrt(3))
    _ha_h = next(x for x in _ha_iso if "vs" in x["matchup"])
    _ha_a = next(x for x in _ha_iso if "@" in x["matchup"])
    assert _ha_h["proj"] > _ha_a["proj"]; p += 1
    _gv_live = eval_goalie_saves([{"date": "2026-12-29", "name": "G Sea", "team": "SEA", "opp": "CAR", "home": False, "line": 25.5}], _gl_t, _tp_shot, "20262027", math.sqrt(3), game_cards=[{"gid": 1, "home_abbr": "CAR", "away_abbr": "SEA", "game_state": "LIVE", "p_home_win": 60.0, "p_away_win": 40.0, "exp_total": 6.0}])
    assert len(_gv_live) == 0; p += 1
    print(f"NHL v5.1 SELF-TEST PASSED ({p}/31 checks)")


def main() -> None:
    ap = argparse.ArgumentParser(description="GreenCheck NHL v2.0 Model")
    ap.add_argument("--date", default=None)
    ap.add_argument("--include-all-board-dates", action="store_true")
    ap.add_argument("--pp-mode", choices=list(PP_MULT_PRESETS.keys()), default=None)
    ap.add_argument("--tune-nhl", action="store_true")
    ap.add_argument("--no-log", action="store_true")
    ap.add_argument("--no-odds-api", action="store_true", help="Use cached Odds API props only (0 credits)")
    ap.add_argument("--extra-markets", action="store_true", help="Opt-in: also pull live NHL PTS/G/A/BLK props")
    ap.add_argument("--max-credits", type=int, default=16, help="Max Odds API credits per NHL run")
    ap.add_argument("--capture-closing", action="store_true")
    ap.add_argument("--live", action="store_true")
    ap.add_argument("--self-test", action="store_true")
    args = ap.parse_args()
    if args.self_test:
        run_self_tests()
    elif args.tune_nhl:
        ds, _ = detect_active_slate_date(args.date)
        tune_nhl_hyperparams(ds)
    elif args.live:
        show_live_games()
    elif args.capture_closing:
        ds, _ = detect_active_slate_date(args.date)
        capture_closing_clv(ds)
    else:
        run_nhl_pipeline(args.date, args.include_all_board_dates, args.pp_mode, args.no_log, use_odds_api=not args.no_odds_api, max_nhl_credits=args.max_credits, extra_markets=args.extra_markets)


if __name__ == "__main__":
    main()
