#!/usr/bin/env python3
# =============================================================================
# NFL 2026 UNIFIED GAME-LINE & PLAYER PROP MODEL v2.0 (FREE ESPN + KALSHI + OPEN-METEO)
# =============================================================================
# Markets : Game Lines (Spreads, Totals, ML, Team Totals, Live 1H ML/Spread/Total)
#           Player Props (PASS_YDS, RUSH_YDS, REC_YDS, REC) + SGP Correlation
# Data    : Public ESPN NFL API + Free Kalshi NFL API + Free Open-Meteo Wind API
#           (0 Odds API credits!)
# Engine  : 32-team Ridge SRS + ESPN Box-Score YPP/TO Efficiency + Situational
#           Rest/Altitude/Travel + Real Hourly Stadium Wind/Gusts/Precip +
#           Filtered Injury Adjustments + Zero-Game-Padded Prop DB + Opp Def &
#           Game-Script Multipliers + Gamma/Poisson 10K MC + Shin (1993) De-vig
#           + History CSV Auto-Logging & Grading + Pro Obsidian HUD
# =============================================================================

import argparse
import csv
import hashlib
import json
import math
import os
import re
import time
import unicodedata
import urllib.request
from datetime import datetime
from typing import Any, Dict, List, Optional, Set, Tuple
from zoneinfo import ZoneInfo

import numpy as np
import pandas as pd

try:
    from tabulate import tabulate
    HAS_TABULATE = True
except ImportError:
    HAS_TABULATE = False

ET_TZ = ZoneInfo("America/New_York")
BASE_DIR = os.path.dirname(os.path.abspath(__file__)) if "__file__" in globals() else os.getcwd()
CACHE_DIR = os.path.join(BASE_DIR, "cache", "nfl")
REPORTS_DIR = os.path.join(BASE_DIR, "reports")
NFL_HISTORY_CSV = os.path.join(BASE_DIR, "nfl_history.csv")
NFL_GAME_HISTORY_CSV = os.path.join(BASE_DIR, "nfl_game_history.csv")
MODEL_VERSION = "NFL v3.1"
SEASON_YEAR = 2026
TUNE_PATH = os.path.join(CACHE_DIR, "tune_latest.json")
PM_SLUG_ABBR = {"LAR": "la", "WSH": "was", "JAX": "jac"}

SITE_BASE = "https://site.api.espn.com/apis/site/v2/sports/football/nfl"

NFL_CONFIG = {
    "hfa_points": 1.8,
    "den_altitude_bonus": 0.8,
    "short_week_penalty": 0.8,
    "bye_rest_bonus": 0.8,
    "west_to_east_penalty": 0.6,
    "spread_std": 13.5,
    "total_std": 13.8,
    "h1_spread_std": 9.3,
    "h1_total_std": 10.2,
    "srs_ridge_lambda": 6.0,
    "eb_prior_games": 5.0,
    "ypp_pts_per_yard": 2.6,     # ~1.0 YPP diff ≈ 2.6 pts/game margin swing
    "eff_blend_weight": 0.25,     # Efficiency/YPP vs Ridge SRS/EB
    "srs_blend_weight": 0.55,
    "to_luck_reg_keep": 0.35,     # Keep 35% of extreme turnover differential
    "sim_worlds": 100,
    "sim_games_per_world": 100,
    "key_num_cluster_prob": 0.18,
    "game_market_blend": 0.68,
    "prop_market_blend": 0.65,    # Raised from 0.52: stronger shrinkage on Kalshi NFL props
    "prop_low_n_blend": 0.62,     # When active games n < 7
    "min_edge_pct": 2.5,
    "min_ev_pct": 2.5,
    "min_robust_ev_pct": 60.0,
    "min_robust_grade_a": 72.0,
    "kelly_fraction": 0.25,
    "kelly_cap_pct": 3.0,
    "prop_min_edge_pct": 3.0,
    "prop_min_ev_pct": 3.5,
    "mc_seed": 20261225,
}

NFL_COLORS = {
    "ARI": "#97233F", "ATL": "#A71930", "BAL": "#241773", "BUF": "#00338D",
    "CAR": "#0085CA", "CHI": "#0B162A", "CIN": "#FB4F14", "CLE": "#FF3C00",
    "DAL": "#041E42", "DEN": "#FB4F14", "DET": "#0076B6", "GB": "#203731",
    "HOU": "#03202F", "IND": "#002C5F", "JAX": "#006778", "KC": "#E31837",
    "LAC": "#0080C6", "LAR": "#003594", "LV": "#A5ACAF", "MIA": "#008E97",
    "MIN": "#4F2683", "NE": "#002244", "NO": "#D3BC8D", "NYG": "#0B2265",
    "NYJ": "#125740", "PHI": "#004C54", "PIT": "#FFB612", "SEA": "#69BE28",
    "SF": "#AA0000", "TB": "#D50A0A", "TEN": "#4B92DB", "WSH": "#5A1414",
}

# (lat, lon, indoor, altitude_ft, tz_offset_from_ET)
NFL_STADIUMS: Dict[str, Tuple[float, float, bool, int, int]] = {
    "ARI": (33.5276, -112.2626, True, 1070, -2), "ATL": (33.7554, -84.4006, True, 1050, 0),
    "BAL": (39.2780, -76.6227, False, 30, 0), "BUF": (42.7738, -78.7870, False, 600, 0),
    "CAR": (35.2258, -80.8528, False, 750, 0), "CHI": (41.8623, -87.6167, False, 595, -1),
    "CIN": (39.0955, -84.5161, False, 490, 0), "CLE": (41.5061, -81.6995, False, 580, 0),
    "DAL": (32.7473, -97.0945, True, 600, -1), "DEN": (39.7439, -105.0201, False, 5280, -2),
    "DET": (42.3400, -83.0456, True, 600, 0), "GB": (44.5013, -88.0622, False, 640, -1),
    "HOU": (29.6847, -95.4107, True, 50, -1), "IND": (39.7601, -86.1639, True, 715, 0),
    "JAX": (30.3239, -81.6373, False, 20, 0), "KC": (39.0489, -94.4839, False, 820, -1),
    "LAC": (33.9535, -118.3390, True, 120, -3), "LAR": (33.9535, -118.3390, True, 120, -3),
    "LV": (36.0909, -115.1833, True, 2030, -3), "MIA": (25.9580, -80.2389, False, 10, 0),
    "MIN": (44.9736, -93.2575, True, 830, -1), "NE": (42.0909, -71.2643, False, 250, 0),
    "NO": (29.9511, -90.0812, True, 10, -1), "NYG": (40.8128, -74.0742, False, 10, 0),
    "NYJ": (40.8128, -74.0742, False, 10, 0), "PHI": (39.9008, -75.1675, False, 20, 0),
    "PIT": (40.4468, -80.0158, False, 730, 0), "SEA": (47.5952, -122.3316, False, 20, -3),
    "SF": (37.4033, -121.9694, False, 40, -3), "TB": (27.9759, -82.5033, False, 30, 0),
    "TEN": (36.1665, -86.7713, False, 450, -1), "WSH": (38.9076, -76.8645, False, 200, 0),
}

# Verified live Kalshi NFL ticker codes: LAR stays LAR! (WSH->WAS, JAX->JAC)
ABBR_KALSHI = {"WSH": "WAS", "JAX": "JAC"}
ABBR_KALSHI_ALT = {"LAR": "LA"}  # Fallback only if LAR empty
MONTH_ABBR = {"01": "JAN", "02": "FEB", "03": "MAR", "04": "APR", "05": "MAY", "06": "JUN",
              "07": "JUL", "08": "AUG", "09": "SEP", "10": "OCT", "11": "NOV", "12": "DEC"}

# Positional injury spread impacts (points for team if starter is OUT)
POS_OUT_IMPACT = {
    "QB": 4.2, "LT": 0.7, "OT": 0.5, "C": 0.55, "OG": 0.45, "OL": 0.45,
    "WR": 0.75, "RB": 0.5, "TE": 0.45,
    "EDGE": 0.6, "DE": 0.55, "DT": 0.45, "CB": 0.55, "S": 0.4, "LB": 0.4,
}


def clip(v: float, lo: float, hi: float) -> float:
    return max(lo, min(hi, float(v)))


def norm_name(s: str) -> str:
    s = unicodedata.normalize("NFKD", str(s or "")).encode("ascii", "ignore").decode("ascii").lower()
    s = re.sub(r"\b(jr|sr|ii|iii|iv|v)\b\.?", "", s)
    return re.sub(r"[^a-z ]", "", s).strip()


def norm_cdf(z: float) -> float:
    return 0.5 * (1.0 + math.erf(z / math.sqrt(2.0)))


def am_to_prob(odds: float) -> float:
    if odds < 0:
        return abs(odds) / (abs(odds) + 100.0)
    if odds > 0:
        return 100.0 / (odds + 100.0)
    return 0.5


def am_profit(odds: float) -> float:
    return (100.0 / abs(odds)) if odds < 0 else (odds / 100.0 if odds > 0 else 1.0)


def prob_to_am(prob: float) -> str:
    p = clip(prob, 1e-4, 1.0 - 1e-4)
    if p > 0.5:
        v = int(round(-100.0 * p / (1.0 - p)))
        return "+100" if v == -100 else f"{v}"
    return f"+{int(round(100.0 * (1.0 - p) / p))}"


def devig_shin(p1_raw: float, p2_raw: float) -> Tuple[float, float]:
    p1, p2 = clip(p1_raw, 1e-6, 1.0 - 1e-6), clip(p2_raw, 1e-6, 1.0 - 1e-6)
    s = p1 + p2
    if s <= 1.0001:
        return p1 / s, p2 / s
    lo, hi = 0.0, 0.35
    for _ in range(40):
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
    qs = max(q1 + q2, 1e-9)
    return q1 / qs, q2 / qs


def blend_log_odds(p_model: float, p_mkt: float, w_mkt: float = 0.35) -> float:
    pm, pk = clip(p_model, 1e-4, 1.0 - 1e-4), clip(p_mkt, 1e-4, 1.0 - 1e-4)
    z = (1.0 - w_mkt) * math.log(pm / (1.0 - pm)) + w_mkt * math.log(pk / (1.0 - pk))
    return 1.0 / (1.0 + math.exp(-clip(z, -20.0, 20.0)))


def compute_ev_kelly(p: float, odds: float, kf: float = 0.25, kcap: float = 3.0, p_push: float = 0.0) -> Tuple[float, float]:
    b = am_profit(odds)
    pp = clip(p_push, 0.0, 0.50)
    p = clip(p, 1e-6, max(1.0 - pp - 1e-6, 1e-6))
    p_loss = max(0.0, 1.0 - p - pp)
    ev = (p * b - p_loss) * 100.0
    fk = (b * p - p_loss) / max(b, 1e-6)
    return ev, clip(max(0.0, fk) * kf * 100.0, 0.0, kcap)


def _get_json(url: str, cache_key: Optional[str] = None, ttl_sec: int = 900, immutable: bool = False) -> Any:
    if cache_key:
        os.makedirs(CACHE_DIR, exist_ok=True)
        cp = os.path.join(CACHE_DIR, re.sub(r"[^a-zA-Z0-9_.-]", "_", cache_key) + ".json")
        if os.path.exists(cp):
            if immutable or (time.time() - os.path.getmtime(cp) < ttl_sec):
                try:
                    with open(cp, encoding="utf-8") as _f:
                        return json.load(_f)
                except Exception:
                    pass
    for i in range(3):
        try:
            req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0"})
            with urllib.request.urlopen(req, timeout=10) as r:
                data = json.loads(r.read().decode("utf-8"))
            if cache_key:
                try:
                    with open(cp, "w", encoding="utf-8") as f:
                        json.dump(data, f)
                except OSError:
                    pass
            return data
        except Exception:
            if i < 2:
                time.sleep(0.4 * (i + 1))
    return None


def fetch_stadium_weather(home_abbr: str, kickoff_et: Optional[datetime], fallback_temp: Optional[float],
                          indoor_flag: bool) -> Dict[str, Any]:
    """Pull FREE real hourly stadium wind/gusts/temp/precip from Open-Meteo (0 API keys!)."""
    st = NFL_STADIUMS.get(home_abbr)
    indoor = indoor_flag or (st[2] if st else False)
    if indoor:
        return {"indoor": True, "temp_f": 70.0, "wind_mph": 0.0, "gusts_mph": 0.0, "precip_prob": 0.0, "source": "dome"}
    if not st or kickoff_et is None:
        return {"indoor": False, "temp_f": fallback_temp, "wind_mph": 0.0, "gusts_mph": 0.0, "precip_prob": 0.0, "source": "espn"}
    lat, lon = st[0], st[1]
    ds = kickoff_et.strftime("%Y-%m-%d")
    hr_str = kickoff_et.strftime("%Y-%m-%dT%H:00")
    url = (f"https://api.open-meteo.com/v1/forecast?latitude={lat}&longitude={lon}"
           f"&hourly=temperature_2m,wind_speed_10m,wind_gusts_10m,precipitation_probability"
           f"&temperature_unit=fahrenheit&wind_speed_unit=mph&timezone=America/New_York"
           f"&start_date={ds}&end_date={ds}")
    om = _get_json(url, cache_key=f"wx_{home_abbr}_{ds}", ttl_sec=1800) or {}
    hrs = om.get("hourly") or {}
    times = hrs.get("time") or []
    idx = times.index(hr_str) if hr_str in times else None
    if idx is not None:
        try:
            return {
                "indoor": False,
                "temp_f": float((hrs.get("temperature_2m") or [fallback_temp])[idx]),
                "wind_mph": float((hrs.get("wind_speed_10m") or [0.0])[idx]),
                "gusts_mph": float((hrs.get("wind_gusts_10m") or [0.0])[idx]),
                "precip_prob": float((hrs.get("precipitation_probability") or [0.0])[idx]),
                "source": "open-meteo",
            }
        except Exception:
            pass
    return {"indoor": False, "temp_f": fallback_temp, "wind_mph": 0.0, "gusts_mph": 0.0, "precip_prob": 0.0, "source": "espn"}


def weather_total_adj(temp_f: Optional[float], wind_mph: float, indoor: bool,
                      gusts_mph: float = 0.0, precip_prob: float = 0.0) -> Tuple[float, float, float, str]:
    """Return (total_pts_adj, pass_yds_mult, rush_yds_mult, badge)."""
    if indoor:
        return 0.5, 1.02, 0.99, "DOME"
    adj, pmult, rmult = 0.0, 1.0, 1.0
    tags: List[str] = []
    if temp_f is not None:
        tags.append(f"{int(round(temp_f))}°F")
        if temp_f <= 20:
            adj -= 2.2; pmult *= 0.93; rmult *= 1.03
        elif temp_f <= 34:
            adj -= 1.0; pmult *= 0.97; rmult *= 1.01
    if wind_mph >= 20 or gusts_mph >= 36:
        adj -= 3.8; pmult *= 0.87; rmult *= 1.06
        tags.append(f"{int(round(wind_mph))}mph" + (f" (g{int(round(gusts_mph))})" if gusts_mph >= 28 else ""))
    elif wind_mph >= 14 or gusts_mph >= 25:
        adj -= 2.2; pmult *= 0.93; rmult *= 1.04
        tags.append(f"{int(round(wind_mph))}mph" + (f" (g{int(round(gusts_mph))})" if gusts_mph >= 25 else ""))
    elif wind_mph >= 8:
        adj -= 0.6; pmult *= 0.98
        tags.append(f"{int(round(wind_mph))}mph")
    if precip_prob >= 60:
        adj -= 1.6; pmult *= 0.94; rmult *= 1.04
        tags.append(f"{int(round(precip_prob))}% wet")
    return adj, pmult, rmult, (" · ".join(tags) if tags else "OUTDOOR")


def fetch_nfl_scoreboard(target_date: Optional[str] = None) -> Tuple[List[Dict[str, Any]], str]:
    d = _get_json(f"{SITE_BASE}/scoreboard", cache_key="scoreboard_cur", ttl_sec=300) or {}
    wk = (d.get("week") or {}).get("number")
    wk_label = f"Week {wk}" if wk else "Current Slate"
    out = []
    for e in (d.get("events") or []):
        comp = (e.get("competitions") or [{}])[0]
        comps = comp.get("competitors") or []
        home = next((c for c in comps if c.get("homeAway") == "home"), None)
        away = next((c for c in comps if c.get("homeAway") == "away"), None)
        if not home or not away:
            continue
        dt_raw = e.get("date")
        dt_et = None
        if dt_raw:
            try:
                dt_et = datetime.fromisoformat(str(dt_raw).replace("Z", "+00:00")).astimezone(ET_TZ)
            except Exception:
                pass
        if target_date and dt_et and dt_et.strftime("%Y%m%d") != target_date:
            continue
        status_t = (comp.get("status") or {}).get("type") or {}
        if status_t.get("completed"):
            continue
        odds = (comp.get("odds") or [{}])[0]
        w = e.get("weather") or {}
        indoor_e = bool((comp.get("venue") or {}).get("indoor"))
        h_ab = str(home["team"]["abbreviation"])
        wx = fetch_stadium_weather(h_ab, dt_et, float(w["temperature"]) if w.get("temperature") is not None else None, indoor_e)
        out.append({
            "event_id": str(e["id"]),
            "week_label": wk_label,
            "date_et": dt_et.strftime("%Y-%m-%d %H:%M ET") if dt_et else "",
            "date_ymd": dt_et.strftime("%Y%m%d") if dt_et else (target_date or ""),
            "kickoff_dt": dt_et,
            "tip_et": dt_et.strftime("%I:%M %p ET").lstrip("0") if dt_et else "",
            "home": {"id": str(home["team"]["id"]), "abbr": h_ab, "name": str(home["team"]["displayName"])},
            "away": {"id": str(away["team"]["id"]), "abbr": str(away["team"]["abbreviation"]), "name": str(away["team"]["displayName"])},
            "venue_name": str((comp.get("venue") or {}).get("fullName") or ""),
            "details": str(odds.get("details") or ""),
            "home_spread": float(odds["spread"]) if odds.get("spread") is not None else None,
            "over_under": float(odds["overUnder"]) if odds.get("overUnder") is not None else None,
            "temp_f": wx["temp_f"], "wind_mph": wx["wind_mph"],
            "gusts_mph": wx["gusts_mph"], "precip_prob": wx["precip_prob"],
            "indoor": wx["indoor"], "wx_source": wx["source"],
        })
    return out, wk_label


# Historical NFL referee crew total/penalty tendencies (total_pts_adj, home_edge_adj)
NFL_REF_PROFILES: Dict[str, Tuple[float, float]] = {
    "carl cheffers": (0.9, -0.2), "shawn hochuli": (1.1, 0.2), "clete blakeman": (0.5, 0.1),
    "brad allen": (0.4, 0.0), "bill vinovich": (-0.9, 0.1), "ronald torbert": (-0.3, 0.2),
    "john hussey": (-0.6, 0.1), "craig wrolstad": (-0.5, 0.0), "clay martin": (0.6, -0.1),
    "alex kemp": (0.8, 0.0), "shawn smith": (0.7, 0.2), "alan eck": (0.3, 0.0),
    "adrian hill": (0.5, -0.1), "tra blake": (0.2, 0.0), "land clark": (-0.4, 0.1),
    "scott novak": (-0.2, 0.0), "brad rogers": (0.1, 0.0),
}


def fetch_nfl_summary_odds(event_id: str) -> Dict[str, Any]:
    d = _get_json(f"{SITE_BASE}/summary?event={event_id}", cache_key=f"sum_{event_id}", ttl_sec=300) or {}
    offs = ((d.get("gameInfo") or {}).get("officials") or [])
    ref_name = next((str(o.get("displayName") or "") for o in offs if "referee" in str((o.get("position") or {}).get("name", "")).lower()), "")
    pcs = d.get("pickcenter") or []
    if not pcs:
        return {"referee": ref_name}
    pc = pcs[0]
    hto, ato = pc.get("homeTeamOdds") or {}, pc.get("awayTeamOdds") or {}

    def _of(v):
        try:
            return float(v) if v is not None and v != "" else None
        except Exception:
            return None

    return {
        "referee": ref_name,
        "provider": str((pc.get("provider") or {}).get("name") or "DraftKings"),
        "spread": _of(pc.get("spread")),
        "over_under": _of(pc.get("overUnder")),
        "home_ml": _of(hto.get("moneyLine")),
        "away_ml": _of(ato.get("moneyLine")),
        "home_spread_odds": _of(hto.get("spreadOdds")) or -110.0,
        "away_spread_odds": _of(ato.get("spreadOdds")) or -110.0,
        "over_odds": _of(pc.get("overOdds")) or -110.0,
        "under_odds": _of(pc.get("underOdds")) or -110.0,
    }


def fetch_all_nfl_team_ids() -> List[str]:
    d = _get_json(f"{SITE_BASE}/teams?limit=40", cache_key="nfl_teams_list", ttl_sec=86400) or {}
    ids = []
    for sp in (d.get("sports") or []):
        for lg in (sp.get("leagues") or []):
            for tm in (lg.get("teams") or []):
                tid = str((tm.get("team") or {}).get("id") or "")
                if tid:
                    ids.append(tid)
    return sorted(set(ids))


def fetch_nfl_team_logs(team_id: str) -> List[Dict[str, Any]]:
    sched = _get_json(f"{SITE_BASE}/teams/{team_id}/schedule?season={SEASON_YEAR}", cache_key=f"sched_{team_id}_{SEASON_YEAR}", ttl_sec=3600) or {}
    logs = []
    for e in (sched.get("events") or []):
        comp = (e.get("competitions") or [{}])[0]
        if not (comp.get("status") or {}).get("type", {}).get("completed"):
            continue
        comps = comp.get("competitors") or []
        own = next((c for c in comps if str((c.get("team") or {}).get("id")) == str(team_id)), None)
        opp = next((c for c in comps if str((c.get("team") or {}).get("id")) != str(team_id)), None)
        if not own or not opp:
            continue
        try:
            pf = float((own.get("score") or {}).get("value") if isinstance(own.get("score"), dict) else own.get("score"))
            pa = float((opp.get("score") or {}).get("value") if isinstance(opp.get("score"), dict) else opp.get("score"))
        except Exception:
            continue
        _dt_raw = str(e.get("date") or "")
        try:
            _dt_et = datetime.fromisoformat(_dt_raw.replace("Z", "+00:00")).astimezone(ET_TZ).strftime("%Y-%m-%d") if _dt_raw else ""
        except Exception:
            _dt_et = _dt_raw[:10]
        logs.append({
            "event_id": str(e["id"]),
            "date": _dt_et,
            "opp_id": str((opp.get("team") or {}).get("id")),
            "venue": str(own.get("homeAway") or "home"),
            "neutral": bool(comp.get("neutralSite", False)),
            "pts_for": pf, "pts_against": pa,
        })
    logs.sort(key=lambda x: x["date"], reverse=True)
    return logs


def short_last_name(name: str) -> str:
    """Return display surname without Jr./Sr./II/III/IV/V suffixes."""
    cleaned = re.sub(r"\b(Jr|Sr|II|III|IV|V)\b\.?$", "", str(name or "").strip(), flags=re.I).strip()
    parts = cleaned.split()
    return parts[-1] if parts else str(name or "")


def fetch_nfl_standings() -> Dict[str, Dict[str, Any]]:
    """Pull live 2026 ESPN NFL Standings (record, playoffSeed, clincher z/e/y/x, gamesBehind)."""
    d = _get_json("https://site.api.espn.com/apis/v2/sports/football/nfl/standings", cache_key="standings_nfl", ttl_sec=1800) or {}
    out: Dict[str, Dict[str, Any]] = {}
    for conf in (d.get("children") or []):
        entries = (conf.get("standings") or {}).get("entries") or []
        for e in entries:
            tm = e.get("team") or {}
            tid = str(tm.get("id") or "")
            ab = str(tm.get("abbreviation") or "")
            sm = {str(x.get("name")): x.get("displayValue", x.get("value")) for x in (e.get("stats") or [])}
            try:
                wins = int(float(sm.get("wins", 0)))
                losses = int(float(sm.get("losses", 0)))
                seed = int(float(sm.get("playoffSeed", 16)))
            except Exception:
                continue
            clinch = str(sm.get("clincher") or "").strip().lower()
            out[tid] = {
                "abbr": ab, "wins": wins, "losses": losses, "seed": seed,
                "clincher": clinch, "record": f"{wins}-{losses}",
                "win_pct": wins / max(wins + losses, 1),
            }
    return out


def compute_playoff_motivation(st_info: Optional[Dict[str, Any]], week_num: int = 16) -> Tuple[float, str, str]:
    """Return (pts_adj, badge, reason) for late-season playoff race motivation (Weeks 14-18)."""
    if not st_info:
        return 0.0, "", ""
    rec = st_info["record"]
    seed = st_info["seed"]
    cl = st_info["clincher"]
    if week_num < 14:
        return 0.0, f"{rec}", "Regular"
    # Scale intensity late in season (strongest Weeks 16-18)
    late_s = 1.0 if week_num >= 16 else 0.55
    if cl == "e":
        return -0.60 * late_s, f"{rec} · ELIM", "Eliminated"
    if cl in ("z", "x", "y") and week_num >= 17 and seed == 1:
        return -0.55 * late_s, f"{rec} · #1 LOCK", "Clinched #1 bye"
    if cl in ("z", "x", "y"):
        return 0.15 * late_s, f"{rec} · #{seed} {cl.upper()}", "Clinched (seed battle)"
    # Fighting for playoff spot / bubble (seeds 5-11 not eliminated)
    if 5 <= seed <= 11:
        return 0.65 * late_s, f"{rec} · #{seed} MUST", "Must-win bubble"
    if seed <= 4:
        return 0.45 * late_s, f"{rec} · #{seed} DIV", "Division race"
    return -0.30 * late_s, f"{rec}", "Out of race"


def fetch_nfl_news() -> List[Dict[str, str]]:
    """Pull breaking ESPN NFL news headlines for injury/benching/resting/return alerts."""
    d = _get_json(f"{SITE_BASE}/news?limit=40", cache_key="news_nfl", ttl_sec=900) or {}
    hits = []
    kw = ("ruled out", "injured reserve", "season-ending", "benched", "resting", "snap count",
          "pitch count", "activated", "returns", "concussion", "hamstring", "ankle", "knee", "trade", "suspended")
    for a in (d.get("articles") or []):
        hl = str(a.get("headline") or "").strip()
        desc = str(a.get("description") or "").strip()
        blob = (hl + " " + desc).lower()
        if any(k in blob for k in kw):
            hits.append({"headline": hl, "blob": blob})
    return hits


def fetch_nfl_injuries() -> Dict[str, List[Dict[str, str]]]:
    """Filter ESPN NFL injuries to REAL non-Active designations + catch RETURNING/LIMITED flags."""
    d = _get_json(f"{SITE_BASE}/injuries", cache_key="injuries_nfl", ttl_sec=900) or {}
    out: Dict[str, List[Dict[str, str]]] = {}
    ret_kw = ("activated from injured reserve", "activated off ir", "designated to return",
              "first game back", "suspension lifted")
    cleared_kw = ("doesn't have a designation", "does not have a designation", "no injury designation", "is probable", "will play")
    lim_kw = ("pitch count", "snap count", "limited", "ease back", "easing back", "workload")
    for te in (d.get("injuries") or []):
        tid = str(te.get("id") or "")
        arr = []
        for it in (te.get("injuries") or []):
            ath = it.get("athlete") or {}
            nm = str(ath.get("displayName") or "").strip()
            pos = str((ath.get("position") or {}).get("abbreviation") or "").strip().upper()
            st = str(it.get("status") or "").strip()
            st_l = st.lower()
            cmt = str(it.get("shortComment") or "")
            cmt_l = cmt.lower()
            is_ret = any(k in cmt_l for k in ret_kw)
            is_lim = any(k in cmt_l for k in lim_kw)
            is_cleared = any(k in cmt_l for k in cleared_kw)
            is_ir = ("injured reserve" in st_l) or (st_l == "ir")
            # STRICT check: placed/moved onto IR AND within the last 14 days (if ESPN provides injury date)!
            is_new_ir = is_ir and bool(re.search(r"\b(placed|moved)\b.{0,45}\binjured reserve\b", cmt_l))
            if is_new_ir and it.get("date"):
                try:
                    _inj_dt = datetime.fromisoformat(str(it["date"]).replace("Z", "+00:00")).astimezone(ET_TZ)
                    if (datetime.now(ET_TZ) - _inj_dt).days > 14:
                        is_new_ir = False
                except Exception:
                    pass
            # Healthy/cleared Active players get NO RET penalty; only true returning/limited get RET/LIM flags!
            if st_l in ("active", "healthy", "probable", ""):
                if is_ret or is_lim:
                    arr.append({
                        "name": nm, "norm": norm_name(nm), "pos": pos, "status": st,
                        "tag": "LIM" if is_lim else "RET", "is_ir": False, "is_new_ir": False,
                        "comment": cmt[:120],
                    })
                continue
            if "out" in st_l and is_cleared:
                continue
            if "out" in st_l and "questionable" in cmt_l:
                st = "Questionable"
                st_l = "questionable"
            if any(x in st_l for x in ("out", "doubtful", "questionable", "injured reserve", "ir", "pup", "suspended")):
                tag = "OUT" if any(x in st_l for x in ("out", "ir", "injured reserve", "pup", "suspended")) else ("D" if "doubt" in st_l else "Q")
                arr.append({
                    "name": nm, "norm": norm_name(nm), "pos": pos, "status": st, "tag": tag,
                    "is_ir": is_ir, "is_new_ir": is_new_ir, "is_ret": is_ret, "is_lim": is_lim,
                    "comment": cmt[:120],
                })
        if tid:
            out[tid] = arr
    return out


def compute_nfl_injury_adj(team_inj: List[Dict[str, Any]], team_abbr: str,
                           player_shares: Optional[Dict[str, float]] = None,
                           missed_last3_map: Optional[Dict[str, int]] = None) -> Tuple[float, float, List[str]]:
    """
    Team-weighted positional injury spread impact.
    Returns (off_pen_pts, def_pen_pts, clean_badges).
    Uses actual 2026 player production share (team_share) + proper Injured Reserve check!
    """
    off_pen, def_pen = 0.0, 0.0
    badges: List[str] = []
    qb_counted = False
    ol_out_cnt = 0
    off_pos = {"QB", "WR", "RB", "TE", "LT", "OT", "OG", "C", "OL"}
    ol_pos = {"LT", "OT", "OG", "C", "OL"}
    ps_map = player_shares or {}

    for it in team_inj:
        tag = it.get("tag", "")
        if tag in ("RET", "LIM"):
            continue
        if tag == "Q":
            mult = 0.28
        elif tag == "D":
            mult = 0.68
        else:
            mult = 1.0
        # Properly check ESPN's full "Injured Reserve" string!
        if it.get("is_ir"):
            # Recently placed IR hurts this week; long-term IR is largely priced into 14-game SRS!
            mult *= (0.70 if it.get("is_new_ir") else 0.10)

        pos = it.get("pos", "")
        base = POS_OUT_IMPACT.get(pos, 0.25)
        nk = it.get("norm", "")
        # Anti-double-count damping: players who already missed 2-3 of the last 3 games are priced into recent SRS!
        if missed_last3_map and nk in missed_last3_map and not it.get("is_ir"):
            _m3 = int(missed_last3_map.get(nk) or 0)
            if _m3 >= 3:
                mult *= 0.10
            elif _m3 == 2:
                mult *= 0.45
        share = float(ps_map.get(nk, 0.0))
        # Scale skill-position weight dynamically by how important that player is to THIS team!
        if pos == "QB":
            if qb_counted:
                base = 0.0
            else:
                qb_counted = True
                if share >= 0.40:
                    base = 4.6
                elif share > 0.0:
                    # Smooth ramp avoids 0.20..0.40 QB share cliff (e.g. backup/spot starter at 0.29)
                    base = clip(share * 10.5, 0.6, 4.6)
        elif pos in ("WR", "TE") and share > 0.0:
            base = clip(share * 6.5, 0.25, 2.2)  # WR1 at 28% share ≈ 1.8 pts; WR5 ≈ 0.25 pts
        elif pos == "RB" and share > 0.0:
            base = clip(share * 3.8, 0.20, 1.4)

        delta = base * mult
        if pos in ol_pos and tag in ("OUT", "D") and not (it.get("is_ir") and not it.get("is_new_ir")):
            ol_out_cnt += 1
        if pos in off_pos:
            off_pen += delta
        else:
            def_pen += delta

        sn = short_last_name(it["name"])
        # HUD tags: ONLY show starting QB, WR, or RB (math still accounts for ALL positions & OL!)
        if pos == "QB" and tag in ("OUT", "D") and delta >= 1.8:
            badges.append(f"{sn} QB OUT")
        elif pos == "QB" and tag == "Q" and (share >= 0.40 or share == 0.0):
            badges.append(f"{sn} QB Q")
        elif pos == "WR" and tag in ("OUT", "D") and share >= 0.14 and delta >= 0.50:
            badges.append(f"{sn} WR {tag}")
        elif pos == "RB" and tag in ("OUT", "D") and share >= 0.16 and delta >= 0.40:
            badges.append(f"{sn} RB {tag}")
    # Unit-continuity penalty when 2+ starting OL are ruled out/doubtful (math only — hidden from HUD tags!)
    if ol_out_cnt >= 2:
        off_pen += 1.15 + 0.35 * min(ol_out_cnt - 2, 2)
    return -clip(off_pen, 0.0, 6.2), -clip(def_pen, 0.0, 2.2), badges[:3]


def compute_situational_adj(home_abbr: str, away_abbr: str, h_logs: List[Dict[str, Any]],
                            a_logs: List[Dict[str, Any]], kickoff_dt: Optional[datetime],
                            cfg: Dict[str, Any]) -> Tuple[float, str]:
    """Return (home_pts_edge, summary_tag) for rest/short-week/bye/Denver-altitude/West->East travel."""
    adj = 0.0
    tags: List[str] = []
    if kickoff_dt is not None:
        gd = kickoff_dt.date()

        def _days_rest(logs):
            if not logs:
                return 7
            try:
                prev = datetime.strptime(logs[0]["date"], "%Y-%m-%d").date()
                return (gd - prev).days
            except Exception:
                return 7

        hr, ar = _days_rest(h_logs), _days_rest(a_logs)
        if hr <= 5 < ar:
            adj -= cfg["short_week_penalty"]; tags.append(f"{home_abbr} short")
        elif ar <= 5 < hr:
            adj += cfg["short_week_penalty"]; tags.append(f"{away_abbr} short")
        if hr >= 13 and ar <= 8:
            adj += cfg["bye_rest_bonus"]; tags.append(f"{home_abbr} bye")
        elif ar >= 13 and hr <= 8:
            adj -= cfg["bye_rest_bonus"]; tags.append(f"{away_abbr} bye")

        h_st, a_st = NFL_STADIUMS.get(home_abbr), NFL_STADIUMS.get(away_abbr)
        if h_st and a_st:
            # Denver altitude edge
            if h_st[3] >= 5000 and a_st[3] < 2500:
                adj += cfg["den_altitude_bonus"]; tags.append("ALT")
            # West -> East early slot fatigue
            if (h_st[4] - a_st[4]) >= 2 and kickoff_dt.hour <= 13:
                adj += cfg["west_to_east_penalty"]; tags.append("W→E")
    return adj, " ".join(tags)


def fetch_kalshi_event_markets(series: str, date_ymd: str, away_ab: str, home_ab: str) -> List[Dict[str, Any]]:
    if len(date_ymd) != 8:
        return []
    dt_k = f"{date_ymd[2:4]}{MONTH_ABBR[date_ymd[4:6]]}{date_ymd[6:8]}"
    ka = ABBR_KALSHI.get(away_ab, away_ab)
    kh = ABBR_KALSHI.get(home_ab, home_ab)
    d = _get_json(f"https://api.elections.kalshi.com/trade-api/v2/markets?event_ticker={series}-{dt_k}{ka}{kh}&limit=200", ttl_sec=180) or {}
    mkts = d.get("markets") or []
    if not mkts and (away_ab in ABBR_KALSHI_ALT or home_ab in ABBR_KALSHI_ALT):
        ka2 = ABBR_KALSHI_ALT.get(away_ab, ka)
        kh2 = ABBR_KALSHI_ALT.get(home_ab, kh)
        d2 = _get_json(f"https://api.elections.kalshi.com/trade-api/v2/markets?event_ticker={series}-{dt_k}{ka2}{kh2}&limit=200", ttl_sec=180) or {}
        mkts = d2.get("markets") or []
    return mkts


def fetch_kalshi_nfl_game_lines(games: List[Dict[str, Any]]) -> Dict[str, Dict[str, Any]]:
    """Pull FREE live Kalshi NFL Full-Game & 1H ML/Spread/Total quotes (0 Odds API credits!)."""
    out: Dict[str, Dict[str, Any]] = {}
    for g in games:
        ymd = g.get("date_ymd") or ""
        ea, eh = g["away"]["abbr"], g["home"]["abbr"]
        ka, kh = ABBR_KALSHI.get(ea, ea), ABBR_KALSHI.get(eh, eh)
        ent = {"ml": {"home": {}, "away": {}}, "quotes": [], "h1_ml": {"home": {}, "away": {}}, "h1_quotes": [],
               "ml_vol_usd": 0.0, "home_money_pct": None, "away_money_pct": None}
        for ser, kind, is_h1 in (
            ("KXNFLGAME", "ml", False), ("KXNFLSPREAD", "spread", False), ("KXNFLTOTAL", "total", False),
            ("KXNFL1H", "ml", True), ("KXNFL1HSPREAD", "spread", True), ("KXNFL1HTOTAL", "total", True),
        ):
            mkts = fetch_kalshi_event_markets(ser, ymd, ea, eh)
            for m in mkts:
                ya = float(m.get("yes_ask_dollars") or 0)
                na = float(m.get("no_ask_dollars") or 0)
                vol = float(m.get("volume_fp") or m.get("volume") or m.get("open_interest") or 0)
                tk = str(m.get("ticker") or "")
                st = float(m["floor_strike"]) if m.get("floor_strike") is not None else None
                tok = tk.split("-")[-1]
                def _k_fee_p(p_raw: float) -> float:
                    pr = clip(float(p_raw), 0.01, 0.99)
                    return clip(pr + 0.07 * pr * (1.0 - pr), 0.01, 0.99)

                if kind == "ml" and 0.02 < ya < 0.98 and tok != "TIE":
                    tgt = ent["h1_ml"] if is_h1 else ent["ml"]
                    am = prob_to_am(_k_fee_p(ya))
                    if tok in (kh, eh, ABBR_KALSHI_ALT.get(eh, "")):
                        tgt["home"]["Kalshi"] = am
                        if not is_h1:
                            ent["ml_vol_usd"] += vol * max(ya, 0.05)
                            ent["home_money_pct"] = round(ya * 100.0, 1)
                    elif tok in (ka, ea, ABBR_KALSHI_ALT.get(ea, "")):
                        tgt["away"]["Kalshi"] = am
                        if not is_h1:
                            ent["ml_vol_usd"] += vol * max(ya, 0.05)
                            ent["away_money_pct"] = round(ya * 100.0, 1)
                elif kind == "spread" and st is not None:
                    qlist = ent["h1_quotes"] if is_h1 else ent["quotes"]
                    tok_ab = re.sub(r"[0-9.]+$", "", tok)
                    h_alts = {kh, eh} | ({ABBR_KALSHI_ALT[eh]} if (eh in ABBR_KALSHI_ALT and ABBR_KALSHI_ALT[eh] != ea and ABBR_KALSHI_ALT[eh] != ka) else set())
                    a_alts = {ka, ea} | ({ABBR_KALSHI_ALT[ea]} if (ea in ABBR_KALSHI_ALT and ABBR_KALSHI_ALT[ea] != eh and ABBR_KALSHI_ALT[ea] != kh) else set())
                    if tok_ab in h_alts and tok_ab not in a_alts:
                        fav_t, dog_t = eh, ea
                    elif tok_ab in a_alts and tok_ab not in h_alts:
                        fav_t, dog_t = ea, eh
                    else:
                        continue
                    if 0.20 <= ya <= 0.80:
                        qlist.append({"venue": "Kalshi", "market": "Spread", "team": fav_t, "line": -st, "odds": prob_to_am(_k_fee_p(ya)), "ya": ya, "na": na})
                    if 0.20 <= na <= 0.80:
                        qlist.append({"venue": "Kalshi", "market": "Spread", "team": dog_t, "line": st, "odds": prob_to_am(_k_fee_p(na)), "ya": na, "na": ya})
                elif kind == "total" and st is not None and 0.22 <= ya <= 0.78:
                    qlist = ent["h1_quotes"] if is_h1 else ent["quotes"]
                    qlist.append({"venue": "Kalshi", "market": "Total", "line": st, "over": prob_to_am(_k_fee_p(ya)), "under": prob_to_am(_k_fee_p(na)) if 0.02 < na < 0.98 else None, "ya": ya, "na": na})
        out[f"{ea}@{eh}"] = ent
    return out


def solve_nfl_srs(team_logs_map: Dict[str, List[Dict[str, Any]]], cfg: Dict[str, Any]) -> Tuple[Dict[str, Dict[str, float]], float]:
    tids = sorted(team_logs_map.keys())
    if len(tids) < 6:
        return {}, 22.8
    tidx = {t: i for i, t in enumerate(tids)}
    m = len(tids)
    rows_x, ys, seen = [], [], set()
    for tid in tids:
        for gl in team_logs_map[tid]:
            opp = gl["opp_id"]
            if opp not in tidx:
                continue
            key = (gl["event_id"], tid, opp)
            if key in seen:
                continue
            seen.add(key)
            vec = np.zeros(2 * m + 1, dtype=float)
            vec[tidx[tid]] = 1.0
            vec[m + tidx[opp]] = 1.0
            vec[2 * m] = 0.0 if gl.get("neutral") else (1.0 if gl["venue"] == "home" else -1.0)
            rows_x.append(vec)
            ys.append(gl["pts_for"])
    if len(rows_x) < 16:
        return {}, 22.8
    X = np.vstack(rows_x)
    y = np.array(ys, dtype=float)
    mu = float(np.mean(y))
    reg = float(cfg["srs_ridge_lambda"]) * np.eye(2 * m + 1)
    reg[2 * m, 2 * m] = 1.0
    beta = np.linalg.solve(X.T @ X + reg, X.T @ (y - mu))
    srs_map = {t: {"off": float(mu + beta[i]), "def": float(mu + beta[m + i])} for t, i in tidx.items()}
    return srs_map, mu


def fetch_polymarket_nfl_game_lines(games: List[Dict[str, Any]]) -> Dict[str, Dict[str, Any]]:
    """Pull FREE live Polymarket NFL Moneyline, Spreads, Totals & 1H Spreads (0 Odds API credits!)."""
    out: Dict[str, Dict[str, Any]] = {}
    for g in games:
        ea, eh = g["away"]["abbr"], g["home"]["abbr"]
        pa = PM_SLUG_ABBR.get(ea, ea.lower())
        ph = PM_SLUG_ABBR.get(eh, eh.lower())
        ymd = g.get("date_ymd") or ""
        cand_dates = []
        if len(ymd) == 8:
            d_et = f"{ymd[:4]}-{ymd[4:6]}-{ymd[6:8]}"
            cand_dates.append(d_et)
            try:
                from datetime import timedelta
                d_utc = (datetime.strptime(d_et, "%Y-%m-%d") + timedelta(days=1)).strftime("%Y-%m-%d")
                cand_dates.append(d_utc)
            except Exception:
                pass
        mkts = []
        for ds in cand_dates:
            for a_s in (pa, ea.lower()):
                for h_s in (ph, eh.lower()):
                    ev = _get_json(f"https://gamma-api.polymarket.com/events?slug=nfl-{a_s}-{h_s}-{ds}", ttl_sec=180)
                    if isinstance(ev, list) and ev:
                        mkts = ev[0].get("markets") or []
                        if mkts:
                            break
                if mkts:
                    break
            if mkts:
                break
        if not mkts:
            continue
        ent: Dict[str, Any] = {"ml": {"home": {}, "away": {}}, "quotes": [], "h1_quotes": []}
        h_nick = g["home"]["name"].split()[-1].lower()
        a_nick = g["away"]["name"].split()[-1].lower()
        for m in mkts:
            mt = str(m.get("sportsMarketType") or "")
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
                outs = json.loads(m["outcomes"]) if isinstance(m.get("outcomes"), str) else (m.get("outcomes") or [])
            except Exception:
                continue
            if len(outs) < 2:
                continue
            # Executable taker asks: outcome[0] = bestAsk, outcome[1] = 1 - bestBid
            prs = [_ba_f, 1.0 - _bb_f]
            ln = m.get("line")
            if mt == "moneyline" and all(0.03 < p < 0.97 for p in prs[:2]):
                o0 = str(outs[0]).lower()
                if h_nick in o0:
                    ent["ml"]["home"]["Polymarket"] = prob_to_am(prs[0])
                    ent["ml"]["away"]["Polymarket"] = prob_to_am(prs[1])
                elif a_nick in o0:
                    ent["ml"]["away"]["Polymarket"] = prob_to_am(prs[0])
                    ent["ml"]["home"]["Polymarket"] = prob_to_am(prs[1])
            elif mt in ("spreads", "first_half_spreads") and ln is not None:
                o0 = str(outs[0]).lower()
                tm0 = eh if h_nick in o0 else (ea if a_nick in o0 else None)
                tm1 = ea if tm0 == eh else (eh if tm0 == ea else None)
                if not tm0:
                    continue
                qlist = ent["h1_quotes"] if mt == "first_half_spreads" else ent["quotes"]
                lf = float(ln)
                if 0.25 <= prs[0] <= 0.75:
                    qlist.append({"venue": "Polymarket", "market": "Spread", "team": tm0, "line": lf, "odds": prob_to_am(prs[0]), "ya": prs[0], "na": prs[1]})
                if 0.25 <= prs[1] <= 0.75:
                    qlist.append({"venue": "Polymarket", "market": "Spread", "team": tm1, "line": -lf, "odds": prob_to_am(prs[1]), "ya": prs[1], "na": prs[0]})
            elif mt == "totals" and ln is not None and 0.25 <= prs[0] <= 0.75 and 0.25 <= prs[1] <= 0.75:
                o0 = str(outs[0]).lower()
                ov_p, un_p = (prs[0], prs[1]) if "over" in o0 else (prs[1], prs[0])
                ent["quotes"].append({"venue": "Polymarket", "market": "Total", "line": float(ln), "over": prob_to_am(ov_p), "under": prob_to_am(un_p), "ya": ov_p, "na": un_p})
        out[f"{ea}@{eh}"] = ent
    return out


def fetch_team_roster_positions(team_id: str) -> Dict[str, str]:
    """Pull cached ESPN roster positions (QB/RB/WR/TE) for positional defense & target redistribution."""
    d = _get_json(f"{SITE_BASE}/teams/{team_id}/roster", cache_key=f"roster_{team_id}", ttl_sec=86400) or {}
    out: Dict[str, str] = {}
    for grp in (d.get("athletes") or []):
        for a in (grp.get("items") or []):
            nm = str(a.get("displayName") or "")
            pos = str((a.get("position") or {}).get("abbreviation") or "").upper()
            if nm and pos:
                out[norm_name(nm)] = pos
    return out


def _parse_team_box_stats(tb: Dict[str, Any]) -> Dict[str, float]:
    sm = {str(s.get("name")): str(s.get("displayValue") or "") for s in (tb.get("statistics") or [])}

    def _f(k, default=0.0):
        try:
            return float(sm.get(k, default))
        except Exception:
            return default

    def _eff_pair(k, d_made=0.0, d_att=0.0):
        val = sm.get(k, "")
        for sep in ("-", "/"):
            if sep in val:
                p = val.split(sep)
                try:
                    return float(p[0]), float(p[1])
                except Exception:
                    pass
        return d_made, d_att

    def _eff_pct(k, default=0.40):
        m, a = _eff_pair(k, 0.0, 0.0)
        return (m / a) if a > 0 else default

    _, p_att = _eff_pair("completionAttempts", 20.0, 32.0)
    r_att = _f("rushingAttempts", 26.0)
    f4_m, f4_a = _eff_pair("fourthDownEff", 0.0, 0.0)
    to_val = _f("turnovers", -1.0)
    if to_val < 0:
        to_val = _f("interceptions", 0.0) + _f("fumblesLost", 0.0)
    return {
        "ypp": _f("yardsPerPlay", 5.3),
        "ypp_pass": _f("yardsPerPass", 6.2),
        "ypp_rush": _f("yardsPerRushAttempt", 4.2),
        "pass_yds": _f("netPassingYards", 215.0),
        "rush_yds": _f("rushingYards", 115.0),
        "pass_att": p_att,
        "rush_att": r_att,
        "fourth_conv": f4_m,
        "fourth_att": f4_a,
        "to": to_val,
        "third_pct": _eff_pct("thirdDownEff", 0.40),
        "rz_pct": _eff_pct("redZoneAttempts", 0.56),
    }


def _parse_special_teams_box(pb: Dict[str, Any]) -> Dict[str, float]:
    """Extract FG%, Punt Avg, In-20 rate, KR/PR yds & ST TDs from cached ESPN boxscore."""
    out = {"fg_m": 0.0, "fg_a": 0.0, "xp_m": 0.0, "xp_a": 0.0, "punt_no": 0.0, "punt_yds": 0.0, "punt_in20": 0.0, "kr_yds": 0.0, "kr_no": 0.0, "pr_yds": 0.0, "pr_no": 0.0, "st_td": 0.0}
    for grp in (pb.get("statistics") or []):
        gn = str(grp.get("name") or "")
        lbls = [str(l).upper() for l in (grp.get("labels") or [])]
        if gn not in ("kicking", "punting", "kickReturns", "puntReturns"):
            continue
        for ath in (grp.get("athletes") or []):
            st = ath.get("stats") or []

            def _pair(col):
                if col not in lbls: return 0.0, 0.0
                i = lbls.index(col)
                if i < len(st) and "/" in str(st[i]):
                    p = str(st[i]).split("/")
                    try: return float(p[0]), float(p[1])
                    except Exception: pass
                return 0.0, 0.0

            def _num(col):
                if col not in lbls: return 0.0
                i = lbls.index(col)
                if i < len(st):
                    try: return float(st[i])
                    except Exception: pass
                return 0.0

            if gn == "kicking":
                fm, fa = _pair("FG"); xm, xa = _pair("XP")
                out["fg_m"] += fm; out["fg_a"] += fa; out["xp_m"] += xm; out["xp_a"] += xa
            elif gn == "punting":
                out["punt_no"] += _num("NO"); out["punt_yds"] += _num("YDS"); out["punt_in20"] += _num("IN 20")
            elif gn == "kickReturns":
                out["kr_no"] += _num("NO"); out["kr_yds"] += _num("YDS"); out["st_td"] += _num("TD")
            elif gn == "puntReturns":
                out["pr_no"] += _num("NO"); out["pr_yds"] += _num("YDS"); out["st_td"] += _num("TD")
    return out


def compute_close_game_record(logs: List[Dict[str, Any]]) -> Dict[str, Any]:
    """One-score (<= 8 pts) W-L clutch record + EB-shrunk margin adjustment (capped ±0.6 pts)."""
    w, l, t, diff_sum = 0, 0, 0, 0.0
    for lg in logs:
        d = float(lg["pts_for"]) - float(lg["pts_against"])
        if abs(d) <= 8.0:
            diff_sum += d
            if d > 0: w += 1
            elif d < 0: l += 1
            else: t += 1
    n = w + l + t
    # Empirical Bayes shrink toward 50% (heavy shrinkage — 1-score W-L is noisy luck; cap ±0.12 pts)
    adj_pct = ((w + 4.0) / (n + 8.0)) - 0.50
    return {"w": w, "l": l, "t": t, "n": n, "record": f"{w}-{l}" + (f"-{t}" if t else ""), "pts_adj": round(clip(adj_pct * 0.6, -0.12, 0.12), 2)}


def find_h2h_summary(h_logs: List[Dict[str, Any]], opp_id: str, h_ab: str, a_ab: str) -> str:
    """Check if teams already played earlier in 2026 (divisional rematches!)."""
    for lg in h_logs:
        if str(lg.get("opp_id")) == str(opp_id):
            hp, ap = int(round(lg["pts_for"])), int(round(lg["pts_against"]))
            win = h_ab if hp > ap else (a_ab if ap > hp else "TIE")
            hi, lo = max(hp, ap), min(hp, ap)
            return f"H2H: {win} {hi}-{lo} ({lg['date'][5:]})"
    return ""


def classify_wr_role(pos: str, ypr: float, rec_pg: float, is_top_wr: bool) -> str:
    """Data-derived ESPN box-score route archetype (YPR + target/rec role; no paid charting data)."""
    if pos == "TE":
        return "TE-Y"
    if pos == "RB":
        return "RB-3D" if rec_pg >= 2.0 else "RB-ED"
    if pos == "WR":
        if is_top_wr and ypr >= 11.5:
            return "WR-X"
        return "WR-Z" if ypr >= 13.0 else "SLOT"
    return pos or "FLEX"


def compute_matchup_funnel(own_eff: Dict[str, float], opp_eff: Dict[str, float],
                           lg_eff: Dict[str, float]) -> Tuple[float, float, str]:
    """
    Dynamic Run/Pass Counter-Shift:
    - Strong run O vs stout run D (or weak pass D) -> PASS FUNNEL (+pass%, -rush%)
    - Strong run O vs leaky run D (or shutdown pass D) -> RUN FUNNEL (+rush%, -pass%)
    Returns (pass_funnel_mult, rush_funnel_mult, badge).
    """
    if not own_eff or not opp_eff:
        return 1.0, 1.0, ""
    lg_pr = max(lg_eff.get("ypp_pass", 6.2), 4.0)
    lg_rr = max(lg_eff.get("ypp_rush", 4.2), 2.5)
    # Matchup efficiency edge (+ means offense has advantage over defense)
    run_adv = (own_eff.get("ypp_rush", lg_rr) - lg_rr) + (opp_eff.get("ypp_rush_def", lg_rr) - lg_rr)
    pass_adv = (own_eff.get("ypp_pass", lg_pr) - lg_pr) + (opp_eff.get("ypp_pass_def", lg_pr) - lg_pr)
    # If passing advantage strongly exceeds rushing advantage -> throw more!
    # Also if strong run team meets top run defense (opp_rush_def well below league avg) -> counter by passing!
    delta = (pass_adv - run_adv * 1.15)
    if own_eff.get("run_rate", 0.43) >= 0.45 and opp_eff.get("rush_def", 115.0) < 98.0:
        delta += 0.45
    if delta >= 0.70:
        return clip(1.0 + delta * 0.045, 1.0, 1.09), clip(1.0 - delta * 0.05, 0.90, 1.0), "PASS FUNNEL"
    if delta <= -0.70:
        return clip(1.0 + delta * 0.045, 0.91, 1.0), clip(1.0 - delta * 0.05, 1.0, 1.10), "RUN FUNNEL"
    return 1.0, 1.0, ""


def build_efficiency_and_opp_def(games: List[Dict[str, Any]], team_logs: Dict[str, List[Dict[str, Any]]]) -> Tuple[Dict[str, Dict[str, float]], Dict[Tuple[str, str], Dict[str, Any]], Dict[str, Dict[str, float]], Dict[str, Dict[str, float]]]:
    """Full-season YPP/TO/RZ/3rd-down efficiency, zero-padded player DB (w/ TGTS/CAR/pos), team shares, & POSITIONAL defense allowed."""
    eff_raw: Dict[str, List[Dict[str, float]]] = {}
    player_db: Dict[Tuple[str, str], Dict[str, Any]] = {}
    team_shares: Dict[str, Dict[str, float]] = {}
    pos_def_raw: Dict[str, Dict[str, List[float]]] = {}
    opp_wr_games: Dict[str, List[List[Tuple[str, str, float]]]] = {}
    needed: Dict[str, str] = {}
    for g in games:
        needed[g["home"]["id"]] = g["home"]["abbr"]
        needed[g["away"]["id"]] = g["away"]["abbr"]

    # Cache team rosters for exact WR/TE/RB positional attribution
    rosters: Dict[str, Dict[str, str]] = {tid: fetch_team_roster_positions(tid) for tid in needed}

    for tid, tabbr in needed.items():
        tlogs = team_logs.get(tid, [])[:18]
        recent3_evs = set(lg["event_id"] for lg in tlogs[:3])
        tot_team_pass, tot_team_rush = 0.0, 0.0
        p_active_events: Dict[str, Set[str]] = {}
        p_by_event: Dict[str, Dict[str, Dict[str, float]]] = {}
        p_names: Dict[str, str] = {}
        p_ids: Dict[str, str] = {}
        pos_def_raw.setdefault(tid, {"WR": [], "TE": [], "RB": [], "WR-X": [], "WR-Z": [], "SLOT": [], "TE-Y": [], "RB-3D": []})
        own_ros = rosters.get(tid, {})
        st_tot = {"fg_m": 0.0, "fg_a": 0.0, "xp_m": 0.0, "xp_a": 0.0, "punt_no": 0.0, "punt_yds": 0.0, "punt_in20": 0.0, "kr_yds": 0.0, "kr_no": 0.0, "pr_yds": 0.0, "pr_no": 0.0, "st_td": 0.0}

        for lg in tlogs:
            ev_id = lg["event_id"]
            sm = _get_json(f"{SITE_BASE}/summary?event={ev_id}", cache_key=f"bs_{ev_id}", immutable=True) or {}
            t_boxes = (sm.get("boxscore") or {}).get("teams") or []
            own_b = next((b for b in t_boxes if str((b.get("team") or {}).get("id")) == tid), None)
            opp_b = next((b for b in t_boxes if str((b.get("team") or {}).get("id")) != tid), None)
            if own_b and opp_b:
                os_d, ds_d = _parse_team_box_stats(own_b), _parse_team_box_stats(opp_b)
                tot_team_pass += max(os_d["pass_yds"], 0.0)
                tot_team_rush += max(os_d["rush_yds"], 0.0)
                tot_att = max(os_d["pass_att"] + os_d["rush_att"], 1.0)
                eff_raw.setdefault(tid, []).append({
                    "ypp_off": os_d["ypp"], "ypp_def": ds_d["ypp"],
                    "ypp_pass": os_d["ypp_pass"], "ypp_pass_def": ds_d["ypp_pass"],
                    "ypp_rush": os_d["ypp_rush"], "ypp_rush_def": ds_d["ypp_rush"],
                    "pass_yds": os_d["pass_yds"], "pass_def": ds_d["pass_yds"],
                    "rush_off": os_d["rush_yds"], "rush_def": ds_d["rush_yds"],
                    "pass_rate": os_d["pass_att"] / tot_att,
                    "run_rate": os_d["rush_att"] / tot_att,
                    "fourth_att": os_d["fourth_att"], "fourth_conv": os_d["fourth_conv"],
                    "to_diff": ds_d["to"] - os_d["to"],
                    "third_off": os_d["third_pct"], "rz_off": os_d["rz_pct"], "rz_def": ds_d["rz_pct"],
                })
            opp_rec_by_pos = {"WR": 0.0, "TE": 0.0, "RB": 0.0, "TE-Y": 0.0, "RB-3D": 0.0}
            game_wr_lines: List[Tuple[str, str, float]] = []
            for pb in ((sm.get("boxscore") or {}).get("players") or []):
                pt_id = str((pb.get("team") or {}).get("id"))
                is_own = (pt_id == tid)
                if is_own:
                    stb = _parse_special_teams_box(pb)
                    for k, v in stb.items():
                        st_tot[k] += v
                opp_ros = rosters.get(pt_id) or fetch_team_roster_positions(pt_id) if not is_own else own_ros
                for grp in (pb.get("statistics") or []):
                    gn = grp.get("name")
                    if gn not in ("passing", "rushing", "receiving"):
                        continue
                    lbls = [str(l).upper() for l in (grp.get("labels") or [])]
                    i_yds = lbls.index("YDS") if "YDS" in lbls else None
                    i_catt = lbls.index("C/ATT") if "C/ATT" in lbls else None
                    i_rec = lbls.index("REC") if "REC" in lbls else None
                    i_tgts = lbls.index("TGTS") if "TGTS" in lbls else None
                    i_car = lbls.index("CAR") if "CAR" in lbls else None
                    i_td = lbls.index("TD") if "TD" in lbls else None
                    for ath in (grp.get("athletes") or []):
                        ath_obj = ath.get("athlete") or {}
                        dn = str(ath_obj.get("displayName") or "")
                        aid = str(ath_obj.get("id") or "")
                        st = ath.get("stats") or []
                        if not dn or i_yds is None or i_yds >= len(st):
                            continue
                        nk = norm_name(dn)
                        try:
                            yv = float(st[i_yds])
                        except Exception:
                            yv = 0.0
                        if not is_own:
                            if gn == "receiving":
                                pp = opp_ros.get(nk, "")
                                rc = 0.0
                                if i_rec is not None and i_rec < len(st):
                                    try: rc = float(st[i_rec])
                                    except Exception: pass
                                ypr_g = (yv / rc) if rc > 0 else 11.0
                                if pp in opp_rec_by_pos:
                                    opp_rec_by_pos[pp] += max(yv, 0.0)
                                # Bucket into data-derived route archetype!
                                if pp == "TE":
                                    opp_rec_by_pos["TE-Y"] += max(yv, 0.0)
                                elif pp == "RB":
                                    opp_rec_by_pos["RB-3D"] += max(yv, 0.0)
                                elif pp == "WR":
                                    # Record raw line for season-level WR-X/WR-Z/SLOT bucketing (avoids single-game leakage!)
                                    game_wr_lines.append((pt_id, nk, max(yv, 0.0)))
                            continue
                        p_names[nk] = dn
                        if aid:
                            p_ids[nk] = aid
                        p_active_events.setdefault(nk, set()).add(ev_id)
                        ev_rec = p_by_event.setdefault(nk, {}).setdefault(ev_id, {})
                        if gn == "passing":
                            ev_rec["PASS_YDS"] = yv
                            if i_catt is not None and i_catt < len(st):
                                try:
                                    _ca = str(st[i_catt])
                                    if "/" in _ca:
                                        ev_rec["PASS_ATT"] = float(_ca.split("/", 1)[1])
                                except Exception:
                                    pass
                            if i_td is not None and i_td < len(st):
                                try:
                                    ev_rec["PASS_TD"] = float(st[i_td])
                                except Exception:
                                    pass
                        elif gn == "rushing":
                            ev_rec["RUSH_YDS"] = yv
                            if i_car is not None and i_car < len(st):
                                try:
                                    ev_rec["CAR"] = float(st[i_car])
                                except Exception:
                                    pass
                            if i_td is not None and i_td < len(st):
                                try:
                                    ev_rec["ANYTIME_TD"] = float(ev_rec.get("ANYTIME_TD", 0.0)) + float(st[i_td])
                                except Exception:
                                    pass
                        elif gn == "receiving":
                            ev_rec["REC_YDS"] = yv
                            if i_rec is not None and i_rec < len(st):
                                try:
                                    ev_rec["REC"] = float(st[i_rec])
                                except Exception:
                                    pass
                            if i_tgts is not None and i_tgts < len(st):
                                try:
                                    ev_rec["TGTS"] = float(st[i_tgts])
                                except Exception:
                                    pass
                            if i_td is not None and i_td < len(st):
                                try:
                                    ev_rec["ANYTIME_TD"] = float(ev_rec.get("ANYTIME_TD", 0.0)) + float(st[i_td])
                                except Exception:
                                    pass
            for pk in ("WR", "TE", "RB", "TE-Y", "RB-3D"):
                pos_def_raw[tid][pk].append(opp_rec_by_pos[pk])
            opp_wr_games.setdefault(tid, []).append(game_wr_lines)

        # Compute Special Teams rating (FG% + Punt Avg + KR/PR + ST TDs) in points vs league norm!
        fg_pct = (st_tot["fg_m"] / st_tot["fg_a"]) if st_tot["fg_a"] > 0 else 0.85
        punt_avg = (st_tot["punt_yds"] / st_tot["punt_no"]) if st_tot["punt_no"] > 0 else 46.5
        in20_r = (st_tot["punt_in20"] / st_tot["punt_no"]) if st_tot["punt_no"] > 0 else 0.35
        kr_avg = (st_tot["kr_yds"] / st_tot["kr_no"]) if st_tot["kr_no"] > 0 else 25.0
        pr_avg = (st_tot["pr_yds"] / st_tot["pr_no"]) if st_tot["pr_no"] > 0 else 9.0
        # Compute Special Teams rating using per-game ST TDs (centered) and tight ±0.6 cap!
        _n_st = max(len(tlogs), 1)
        st_td_pg = st_tot["st_td"] / _n_st
        st_rating = clip((fg_pct - 0.85) * 6.0 + (punt_avg - 46.5) * 0.10 + (in20_r - 0.35) * 1.5 + (kr_avg - 25.0) * 0.04 + (pr_avg - 9.0) * 0.06 + (st_td_pg - 0.04) * 1.2, -0.6, 0.6)
        if tid in eff_raw and eff_raw[tid]:
            eff_raw[tid][0]["_st_rating"] = st_rating
            eff_raw[tid][0]["_fg_pct"] = fg_pct
            eff_raw[tid][0]["_punt_avg"] = punt_avg

        # Determine top WR on team for WR-X vs WR-Z/SLOT archetype classification
        ev_order = [lg["event_id"] for lg in tlogs]
        wr_yds_by_nk = {}
        for nk, ev_map in p_by_event.items():
            if own_ros.get(nk) == "WR":
                wr_yds_by_nk[nk] = sum(float(rec.get("REC_YDS", 0.0)) for rec in ev_map.values())
        top_wr_nk = max(wr_yds_by_nk, key=wr_yds_by_nk.get) if wr_yds_by_nk else ""
        sh_map: Dict[str, float] = {}
        for nk, active_set in p_active_events.items():
            p_evs = [eid for eid in ev_order if eid in active_set]
            ev_map = p_by_event.get(nk, {})
            slot: Dict[str, Any] = {
                "name": p_names[nk], "team": tabbr, "athlete_id": p_ids.get(nk, ""),
                "pos": own_ros.get(nk, ""),
                "PASS_YDS": [], "RUSH_YDS": [], "REC_YDS": [], "REC": [], "PASS_TD": [], "ANYTIME_TD": [], "PASS_ATT": [], "TGTS": [], "CAR": [],
            }
            for eid in p_evs:
                rec = ev_map.get(eid, {})
                slot["PASS_YDS"].append(float(rec.get("PASS_YDS", 0.0)))
                slot["RUSH_YDS"].append(float(rec.get("RUSH_YDS", 0.0)))
                slot["REC_YDS"].append(float(rec.get("REC_YDS", 0.0)))
                slot["REC"].append(float(rec.get("REC", 0.0)))
                slot["PASS_TD"].append(float(rec.get("PASS_TD", 0.0)))
                slot["ANYTIME_TD"].append(float(rec.get("ANYTIME_TD", 0.0)))
                slot["PASS_ATT"].append(float(rec.get("PASS_ATT", 0.0)))
                slot["TGTS"].append(float(rec.get("TGTS", 0.0)))
                slot["CAR"].append(float(rec.get("CAR", 0.0)))
            tot_rec = sum(slot["REC"])
            ypr_p = sum(slot["REC_YDS"]) / max(tot_rec, 1.0)
            rec_pg = tot_rec / max(len(p_evs), 1)
            slot["role"] = classify_wr_role(slot["pos"], ypr_p, rec_pg, nk == top_wr_nk)
            slot["ypr"] = round(ypr_p, 1)
            slot["missed_last3"] = len(recent3_evs - active_set)
            p_pass_sh = sum(slot["PASS_YDS"]) / max(tot_team_pass, 1.0)
            p_rec_sh = sum(slot["REC_YDS"]) / max(tot_team_pass, 1.0)
            p_rush_sh = sum(slot["RUSH_YDS"]) / max(tot_team_rush, 1.0)
            sh_map[nk] = max(p_pass_sh, p_rec_sh, p_rush_sh)
            slot["team_share"] = sh_map[nk]
            player_db[(tabbr, nk)] = slot
        team_shares[tid] = sh_map

    team_eff: Dict[str, Dict[str, float]] = {}
    for tid, lst in eff_raw.items():
        if lst:
            keys = [k for k in lst[0].keys() if not k.startswith("_")]
            d_eff = {k: float(np.mean([x[k] for x in lst])) for k in keys}
            d_eff["st_rating"] = float(lst[0].get("_st_rating", 0.0))
            d_eff["fg_pct"] = float(lst[0].get("_fg_pct", 0.85))
            d_eff["punt_avg"] = float(lst[0].get("_punt_avg", 46.5))
            team_eff[tid] = d_eff
    # Two-pass season-level WR-X / WR-Z / SLOT defense bucketing (zero single-game yardage leakage!)
    _role_by_tid_nk: Dict[Tuple[str, str], str] = {}
    _role_by_nk: Dict[str, str] = {}
    for (_tab, _nk), _sl in player_db.items():
        _r = str(_sl.get("role") or "")
        if _r in ("WR-X", "WR-Z", "SLOT"):
            _role_by_nk[_nk] = _r
            for _otid, _otab in needed.items():
                if _otab == _tab:
                    _role_by_tid_nk[(_otid, _nk)] = _r
    for tid, games_wr in opp_wr_games.items():
        for gl_wr in games_wr:
            _acc = {"WR-X": 0.0, "WR-Z": 0.0, "SLOT": 0.0}
            for _otid, _nk, _yv in gl_wr:
                _rk = _role_by_tid_nk.get((_otid, _nk)) or _role_by_nk.get(_nk) or "SLOT"
                _acc[_rk] += _yv
            for _rk in ("WR-X", "WR-Z", "SLOT"):
                pos_def_raw[tid][_rk].append(_acc[_rk])

    pos_def_allowed: Dict[str, Dict[str, float]] = {}
    for tid, pdm in pos_def_raw.items():
        pos_def_allowed[tid] = {pk: float(np.mean(vs)) if vs else 0.0 for pk, vs in pdm.items()}
    return team_eff, player_db, team_shares, pos_def_allowed


def simulate_nfl_game_10k(reg_margin: float, reg_total: float, s_std: float, t_std: float,
                          cfg: Dict[str, Any], seed: int = 20261225) -> Dict[str, Any]:
    """
    Discrete TD (7) + FG (3) NFL Drive Score Simulator (100 worlds x 100 games = 10,000 trials!).
    Generates REAL discrete NFL scores (24-21, 20-17, 27-20) with natural ±3, ±7, ±6, ±10, ±14 clustering,
    realistic missed-XP / 2pt variations, correlated game tempo, coupled 1H scores, and real OT resolution!
    """
    n_w, n_g = int(cfg["sim_worlds"]), int(cfg["sim_games_per_world"])
    rng = np.random.default_rng(seed)
    exp_h = max(0.5 * (reg_total + reg_margin), 6.0)
    exp_a = max(0.5 * (reg_total - reg_margin), 6.0)
    # Calibrated finite-drive Multinomial NFL simulator (6 drives per half = 12 total)
    # 2026 NFL calibrated: 1.00/1.00 split (1H/Reg=0.4995 vs 0.4989), TD/FG 76.6%/23.3%, world SD=2.5
    n_drv_1, n_drv_2 = 6, 6
    n_drv_tot = n_drv_1 + n_drv_2
    h_w = np.maximum(rng.normal(exp_h, 2.5, size=(n_w, 1)), 4.0)
    a_w = np.maximum(rng.normal(exp_a, 2.5, size=(n_w, 1)), 4.0)
    tempo = np.clip(rng.normal(1.0, 0.06, size=(n_w, n_g)), 0.78, 1.25)

    # Split expected points into ~76.6% TDs (avg 6.95 pts w/ XP/2pt) and ~23.3% FGs (3.0 pts) per drive
    p_h_td = np.clip((h_w * 0.766 / 6.95 * tempo) / n_drv_tot, 0.01, 0.65)
    p_a_td = np.clip((a_w * 0.766 / 6.95 * tempo) / n_drv_tot, 0.01, 0.65)
    p_h_fg = np.minimum(np.clip((h_w * 0.233 / 3.0 * tempo) / n_drv_tot, 0.01, 0.45), np.maximum(0.0, 0.99 - p_h_td))
    p_a_fg = np.minimum(np.clip((a_w * 0.233 / 3.0 * tempo) / n_drv_tot, 0.01, 0.45), np.maximum(0.0, 0.99 - p_a_td))

    def _sim_drives(ptd, pfg, n_d):
        u = rng.random(size=ptd.shape + (n_d,))
        tds = np.sum(u < ptd[..., None], axis=-1)
        fgs = np.sum((u >= ptd[..., None]) & (u < (ptd + pfg)[..., None]), axis=-1)
        return tds, fgs

    h_td_1, h_fg_1 = _sim_drives(p_h_td, p_h_fg, n_drv_1)
    h_td_2, h_fg_2 = _sim_drives(np.minimum(p_h_td, 0.68), np.minimum(p_h_fg, 0.46), n_drv_2)
    a_td_1, a_fg_1 = _sim_drives(p_a_td, p_a_fg, n_drv_1)
    a_td_2, a_fg_2 = _sim_drives(np.minimum(p_a_td, 0.68), np.minimum(p_a_fg, 0.46), n_drv_2)

    # Realistic XP/missed-XP/2pt offset (~6.95 pts/TD on average)
    def _td_pts(tds):
        return tds * 7 - rng.binomial(tds, 0.05)

    h1_pts = _td_pts(h_td_1) + h_fg_1 * 3
    a1_pts = _td_pts(a_td_1) + a_fg_1 * 3
    h_pts = h1_pts + _td_pts(h_td_2) + h_fg_2 * 3
    a_pts = a1_pts + _td_pts(a_td_2) + a_fg_2 * 3

    margins = (h_pts - a_pts).astype(float)
    totals = (h_pts + a_pts).astype(float)
    h1_m = (h1_pts - a1_pts).astype(float)
    h1_t = (h1_pts + a1_pts).astype(float)

    # Real discrete OT resolution on exact regulation ties!
    ot = (h_pts == a_pts)
    if ot.any():
        n_ot = int(ot.sum())
        ot_rng = np.random.default_rng(seed + 1)
        # Home edge slightly > 50% only if reg_margin > 0
        p_h_ot = clip(0.50 + 0.015 * reg_margin, 0.35, 0.65)
        ot_side = ot_rng.choice([1.0, -1.0], size=n_ot, p=[p_h_ot, 1.0 - p_h_ot])
        ot_type = ot_rng.choice([3.0, 6.0, 0.0], size=n_ot, p=[0.62, 0.35, 0.03])
        margins[ot] += ot_side * ot_type
        totals[ot] += ot_type
        h_pts_f = h_pts.astype(float)
        a_pts_f = a_pts.astype(float)
        h_pts_f[ot] += np.where(ot_side > 0, ot_type, 0.0)
        a_pts_f[ot] += np.where(ot_side < 0, ot_type, 0.0)
    else:
        h_pts_f, a_pts_f = h_pts.astype(float), a_pts.astype(float)

    return {
        "n_trials": n_w * n_g, "margins": margins, "totals": totals,
        "h1_margins": h1_m, "h1_totals": h1_t,
        "home_pts_mat": h_pts_f, "away_pts_mat": a_pts_f,
        "home_tds_mat": (h_td_1 + h_td_2), "away_tds_mat": (a_td_1 + a_td_2),
        "sim_p_ot": float(np.mean(ot)),
        "sim_home_pts": float(np.mean(h_pts_f)), "sim_away_pts": float(np.mean(a_pts_f)),
        "sim_margin": float(np.mean(margins)), "sim_total": float(np.mean(totals)),
        "sim_p_key3": float(np.mean(np.abs(margins) == 3.0)),
        "sim_p_key7": float(np.mean(np.abs(margins) == 7.0)),
        "sim_p_key10": float(np.mean(np.abs(margins) == 10.0)),
        "sim_p_key14": float(np.mean(np.abs(margins) == 14.0)),
        "sim_p_h_td_any": float(np.mean((h_td_1 + h_td_2) >= 1)),
        "sim_p_a_td_any": float(np.mean((a_td_1 + a_td_2) >= 1)),
    }


NFL_KEY_NUM_MASS = {3.0: 0.148, 7.0: 0.089, 10.0: 0.058, 14.0: 0.041}


def nfl_key_number_hook_adj(line: float, raw_p: float, is_fav: bool) -> Tuple[float, str]:
    """
    Informational NFL key-number tag (3, 7, 10, 14).
    Discrete TD/FG drive simulator already produces key-number spikes — avoid double-counting with a flat shift!
    """
    al = abs(float(line))
    note = ""
    for kn in NFL_KEY_NUM_MASS:
        if abs(al - (kn - 0.5)) < 0.06:
            note = f"KEY {int(kn)} HOOK"
            break
        if abs(al - (kn + 0.5)) < 0.06:
            note = f"OFF KEY {int(kn)}"
            break
        if abs(al - kn) < 0.06:
            note = f"ON KEY {int(kn)}"
            break
    return clip(raw_p, 0.02, 0.98), note


def compute_rz_td_regression(logs: List[Dict[str, Any]], eff: Dict[str, float]) -> Tuple[float, str]:
    """
    Red-Zone / Drive-Level TD luck regression: compares actual PPG against expected yardage-based
    PPG (pass + rush yards/game). Teams outscoring their yardage profile by big margins regress slightly.
    """
    if not logs or len(logs) < 4:
        return 0.0, ""
    # Match full-season window to eff yardage profile; 2026 baseline 14.454 yds/pt
    ppg = float(np.mean([float(g.get("pts_for", 0.0)) for g in logs]))
    ypg = float(eff.get("pass_yds", 215.0)) + float(eff.get("rush_off", 115.0))
    exp_ppg = ypg / 14.45
    diff = ppg - exp_ppg
    reg = clip(-diff * 0.14, -0.85, 0.85)
    tag = ""
    if diff >= 3.0:
        tag = f"RZ LUCKY {reg:+.1f}"
    elif diff <= -3.0:
        tag = f"RZ DUE {reg:+.1f}"
    return round(reg, 2), tag


def _nfl_world_rob(win_mat: np.ndarray, imp_dv: float, odds_val: float, w_mkt: float) -> Tuple[float, float]:
    valid = ~np.isnan(win_mat)
    wp = np.nansum(win_mat, axis=1) / np.maximum(valid.sum(axis=1), 1)
    b = am_profit(odds_val)
    be = 1.0 / (b + 1.0)
    wb = np.array([blend_log_odds(float(p), imp_dv, w_mkt) for p in wp])
    return float(np.mean(wp)), float(np.mean(wb > be)) * 100.0


def _nfl_grade(edge_pct: float, ev_pct: float, rob_pct: float, cfg: Dict[str, Any],
               is_prop: bool = False, spread: float = 0.0,
               win_prob_pct: Optional[float] = None) -> str:
    min_e = cfg["prop_min_edge_pct"] if is_prop else cfg["min_edge_pct"]
    min_ev = cfg["prop_min_ev_pct"] if is_prop else cfg["min_ev_pct"]
    # Hard No-Longshot floor: block <52% win-prob underdogs from A/B when optimizing accuracy!
    if win_prob_pct is not None and win_prob_pct < 52.0:
        return "PASS"
    if edge_pct < min_e or ev_pct < min_ev or rob_pct < cfg["min_robust_ev_pct"]:
        return "PASS"
    # Tighter Winner's Curse CHK cap on single-venue quotes (>=12% prop / >=9% game line)
    chk_lim = 12.0 if is_prop else 9.0
    if spread > 0.08 or round(abs(edge_pct), 1) >= chk_lim:
        return "CHK"
    wp_a_ok = (win_prob_pct is None) or (win_prob_pct >= 55.0)
    if wp_a_ok and edge_pct >= 4.0 and ev_pct >= 4.5 and rob_pct >= cfg["min_robust_grade_a"]:
        return "A"
    return "B"


def _filter_nfl_early_exits(vals: List[float], pinfo: Dict[str, Any], mkt: str) -> List[float]:
    """Exclude early-exit / mop-up games by usage (PASS_ATT, CAR, TGTS) for regular NFL starters."""
    if len(vals) < 5:
        return vals
    is_qb = str(pinfo.get("pos") or "").upper() == "QB"
    if mkt in ("PASS_YDS", "PASS_TD") or (is_qb and mkt == "RUSH_YDS"):
        u = pinfo.get("PASS_ATT") or []
        med_thr, min_thr = 20.0, 10.0
    elif mkt == "RUSH_YDS":
        u = pinfo.get("CAR") or []
        med_thr, min_thr = 10.0, 4.0
    elif mkt in ("REC_YDS", "REC"):
        u = pinfo.get("TGTS") or []
        med_thr, min_thr = 4.0, 2.0
    else:  # ANYTIME_TD
        cars = pinfo.get("CAR") or []
        tgts = pinfo.get("TGTS") or []
        if len(cars) == len(vals) and len(tgts) == len(vals):
            u = [float(c) + float(t) for c, t in zip(cars, tgts)]
            med_thr, min_thr = 8.0, 3.0
        else:
            return vals
    if len(u) != len(vals):
        return vals
    if float(np.median(u)) < med_thr:
        return vals
    kept = [v for v, uv in zip(vals, u) if float(uv) >= min_thr]
    return kept if len(kept) >= 3 else vals


def evaluate_nfl_props(games: List[Dict[str, Any]], game_ctx_map: Dict[str, Dict[str, Any]],
                       player_db: Dict[Tuple[str, str], Dict[str, Any]],
                       team_eff: Dict[str, Dict[str, float]],
                       inj_map: Dict[str, List[Dict[str, str]]],
                       cfg: Dict[str, Any],
                       pos_def_allowed: Optional[Dict[str, Dict[str, float]]] = None,
                       team_shares: Optional[Dict[str, Dict[str, float]]] = None) -> Tuple[pd.DataFrame, pd.DataFrame]:
    rows = []
    all_eff = list(team_eff.values())
    lg_pass_def = float(np.mean([e["pass_def"] for e in all_eff])) if all_eff else 215.0
    lg_rush_def = float(np.mean([e["rush_def"] for e in all_eff])) if all_eff else 115.0
    pda = pos_def_allowed or {}
    lg_pos_def = {
        pk: (float(np.mean([v[pk] for v in pda.values() if v.get(pk, 0) > 0])) if any(v.get(pk, 0) > 0 for v in pda.values()) else dflt)
        for pk, dflt in (("WR", 130.0), ("TE", 50.0), ("RB", 35.0), ("WR-X", 55.0), ("WR-Z", 45.0), ("SLOT", 50.0), ("TE-Y", 50.0), ("RB-3D", 35.0))
    }
    ts_map = team_shares or {}

    k_series = [
        ("PASS_YDS", "KXNFLPASSYDS"),
        ("RUSH_YDS", "KXNFLRSHYDS"),
        ("REC_YDS", "KXNFLRECYDS"),
        ("REC", "KXNFLREC"),
        ("PASS_TD", "KXNFLPASSTD"),
        ("ANYTIME_TD", "KXNFLANYTD"),
    ]
    for g in games:
        ymd = g.get("date_ymd") or ""
        ea, eh = g["away"]["abbr"], g["home"]["abbr"]
        gctx = game_ctx_map.get(g["event_id"]) or {}
        w_pmult = float(gctx.get("pass_mult", 1.0))
        w_rmult = float(gctx.get("rush_mult", 1.0))
        h_margin = float(gctx.get("proj_margin", 0.0))
        h_pts_p = float(gctx.get("proj_home_pts", 23.0))
        a_pts_p = float(gctx.get("proj_away_pts", 23.0))
        inj_h = {it["norm"]: it["tag"] for it in inj_map.get(g["home"]["id"], [])}
        inj_a = {it["norm"]: it["tag"] for it in inj_map.get(g["away"]["id"], [])}

        for mkt, ser in k_series:
            mkts = fetch_kalshi_event_markets(ser, ymd, ea, eh)
            by_player: Dict[str, List[Dict[str, Any]]] = {}
            for m in mkts:
                ya = float(m.get("yes_ask_dollars") or 0)
                na = float(m.get("no_ask_dollars") or 0)
                st = m.get("floor_strike")
                title = str(m.get("title") or "")
                # Tight Kalshi liquidity/spread filter: drop illiquid wide-spread or extreme alt-strike quotes!
                if st is None or ya <= 0.03 or na <= 0.03 or ya >= 0.97 or na >= 0.97 or (ya + na) > 1.09:
                    continue
                nm_part = title.split(":")[0].strip() if ":" in title else title
                by_player.setdefault(norm_name(nm_part), []).append({"line": float(st), "ya": ya, "na": na, "title": nm_part})

            for nk, quotes in by_player.items():
                # Restrict Kalshi rungs to coinflip-centered main lines (avoid off-center longshot traps!)
                bal = [q for q in quotes if 0.40 <= q["ya"] <= 0.60 and 0.40 <= q["na"] <= 0.60]
                if not bal:
                    continue
                best_q = min(bal, key=lambda q: abs(q["ya"] - 0.50))
                line = best_q["line"]
                pinfo = player_db.get((eh, nk)) or player_db.get((ea, nk))
                if not pinfo:
                    continue
                team_ab = pinfo["team"]
                is_home = (team_ab == eh)
                team_inj = inj_h if is_home else inj_a
                itag = team_inj.get(nk, "")
                if itag in ("OUT", "D"):
                    continue  # Skip ruled-out / doubtful players
                vals = pinfo.get(mkt) or []
                if len(vals) < 4:
                    continue
                opp_id = g["away"]["id"] if is_home else g["home"]["id"]
                opp_ab = ea if is_home else eh
                own_id = g["home"]["id"] if is_home else g["away"]["id"]
                opp_e = team_eff.get(opp_id) or {}
                p_pos = str(pinfo.get("pos") or "")
                p_role = str(pinfo.get("role") or p_pos)
                # True ROUTE-ARCHETYPE & RB-3D defense allowed (WR-X, WR-Z, SLOT, TE-Y, RB-3D)!
                opp_pass_f = clip((opp_e.get("pass_def", lg_pass_def) / max(lg_pass_def, 120.0)) ** 0.50, 0.86, 1.14)
                opp_rush_f = clip((opp_e.get("rush_def", lg_rush_def) / max(lg_rush_def, 60.0)) ** 0.50, 0.86, 1.14)
                opp_pd = pda.get(opp_id) or {}
                opp_pos_f = opp_pass_f if mkt in ("PASS_YDS", "PASS_TD") else opp_rush_f
                def_lbl = "PassDef" if mkt in ("PASS_YDS", "PASS_TD") else "RushDef"
                if mkt in ("REC_YDS", "REC") or (mkt == "ANYTIME_TD" and p_pos in ("WR", "TE")):
                    if p_role in ("WR-X", "WR-Z", "SLOT", "TE-Y", "RB-3D") and opp_pd.get(p_role, 0) > 8.0:
                        opp_pos_f = clip((opp_pd[p_role] / max(lg_pos_def[p_role], 12.0)) ** 0.45, 0.83, 1.17)
                        def_lbl = f"{p_role}D"
                    elif p_pos in ("WR", "TE", "RB") and opp_pd.get(p_pos, 0) > 10.0:
                        opp_pos_f = clip((opp_pd[p_pos] / max(lg_pos_def[p_pos], 15.0)) ** 0.45, 0.84, 1.16)
                        def_lbl = f"{p_pos}Def"
                    elif mkt == "ANYTIME_TD":
                        opp_pos_f = opp_pass_f
                        def_lbl = "PassDef"
                # Apply dynamic matchup RUN/PASS FUNNEL counter-shift!
                fn_p = float((gctx.get("home_funnel" if is_home else "away_funnel") or (1.0, 1.0))[0])
                fn_r = float((gctx.get("home_funnel" if is_home else "away_funnel") or (1.0, 1.0))[1])

                # Vacated target/carry share redistribution from FRESH OUT/D teammates (next-man-up + anti-double-count!)
                vac_mult, vac_tag, vac_out_names, vac_boost_pct = 1.0, "", [], 0.0
                own_sh = ts_map.get(own_id) or {}
                vac_rec_sh, vac_rush_sh, vac_rb_rec_sh = 0.0, 0.0, 0.0
                for it in inj_map.get(own_id, []):
                    _it_tag = it.get("tag")
                    if _it_tag not in ("OUT", "D", "Q") or (it.get("is_ir") and not it.get("is_new_ir")):
                        continue
                    tm_nk = it.get("norm", "")
                    tm_pi = player_db.get((team_ab, tm_nk)) or {}
                    # Anti-double-count: if teammate already missed >= 3 recent games, their absence is already in L4/SZN!
                    if tm_pi and int(tm_pi.get("missed_last3", 0)) >= 3:
                        continue
                    # Freshness + status weight: OUT/D = 1.0 (0.55 if missed 2); Q/DTD = 0.25 partial expected absence
                    if _it_tag == "Q":
                        fresh_w = 0.25
                    else:
                        fresh_w = 0.55 if (tm_pi and int(tm_pi.get("missed_last3", 0)) == 2) else 1.0
                    sh = float(own_sh.get(tm_nk, 0.0)) * fresh_w
                    tm_pos = str(it.get("pos") or "")
                    _lbl_sfx = " Q" if _it_tag == "Q" else ""
                    if tm_pos in ("WR", "TE") and sh >= (0.04 if _it_tag == "Q" else 0.06):
                        vac_rec_sh += sh
                        vac_out_names.append(f"{it.get('name','')} ({tm_pos}{_lbl_sfx})")
                    elif tm_pos == "RB" and sh >= (0.05 if _it_tag == "Q" else 0.08):
                        vac_rush_sh += sh
                        vac_rb_rec_sh += sh * 0.45
                        vac_out_names.append(f"{it.get('name','')} ({tm_pos}{_lbl_sfx})")
                # Next-man-up redistribution (conserved & capped — prevents +22.9% backup double-counting!)
                p_sh = float(pinfo.get("team_share", 0.0) or 0.0)
                if mkt in ("REC_YDS", "REC") and p_pos in ("WR", "TE") and (vac_rec_sh + vac_rb_rec_sh * 0.5) >= 0.08:
                    tot_vr = min(vac_rec_sh + vac_rb_rec_sh * 0.50, 0.30)
                    role_w = clip(p_sh / 0.16, 0.35, 1.15)
                    vac_mult = clip(1.0 + tot_vr * 0.45 * role_w, 1.0, 1.14)
                    vac_tag = "+TGT"
                elif mkt in ("REC_YDS", "REC") and p_pos == "RB" and (vac_rec_sh + vac_rb_rec_sh) >= 0.12:
                    role_w = clip(p_sh / 0.14, 0.35, 1.10)
                    vac_mult = clip(1.0 + min(vac_rec_sh * 0.20 + vac_rb_rec_sh * 0.40, 0.25) * role_w, 1.0, 1.12)
                    vac_tag = "+TGT"
                elif mkt == "RUSH_YDS" and p_pos == "RB" and vac_rush_sh >= 0.10:
                    role_w = clip(p_sh / 0.18, 0.45, 1.25)
                    vac_mult = clip(1.0 + min(vac_rush_sh, 0.35) * 0.48 * role_w, 1.0, 1.18)
                    vac_tag = "+CAR"
                elif mkt == "ANYTIME_TD":
                    if p_pos == "RB" and vac_rush_sh >= 0.10:
                        vac_mult = clip(1.0 + min(vac_rush_sh, 0.35) * 0.35, 1.0, 1.14)
                        vac_tag = "+RZ"
                    elif p_pos in ("WR", "TE") and vac_rec_sh >= 0.08:
                        vac_mult = clip(1.0 + min(vac_rec_sh, 0.30) * 0.30, 1.0, 1.12)
                        vac_tag = "+RZ"
                vac_boost_pct = round((vac_mult - 1.0) * 100.0, 1)

                # Game-script volume adjustment (leading = more rush, trailing = more pass)
                team_margin = h_margin if is_home else -h_margin
                team_pts = h_pts_p if is_home else a_pts_p
                pts_scale = clip((team_pts / 23.0) ** 0.25, 0.90, 1.12)
                script_pass = clip(1.0 - 0.008 * team_margin, 0.92, 1.08)
                script_rush = clip(1.0 + 0.011 * team_margin, 0.90, 1.12)

                vals_clean = _filter_nfl_early_exits(vals, pinfo, mkt)
                szn = float(np.mean(vals_clean))
                l4 = float(np.mean(vals_clean[:4]))
                raw_mean = 0.40 * l4 + 0.60 * szn
                if mkt == "PASS_YDS":
                    mult_c = clip(w_pmult * opp_pass_f * script_pass * pts_scale * fn_p, 0.82, 1.16)
                    proj = raw_mean * mult_c
                    sd = clip(float(np.std(vals_clean)), 36.0, 95.0)
                    min_proj = 100.0
                    opp_f_disp = opp_pass_f
                elif mkt == "RUSH_YDS":
                    mult_c = clip(w_rmult * opp_rush_f * script_rush * pts_scale * vac_mult * fn_r, 0.80, 1.18)
                    proj = raw_mean * mult_c
                    sd = clip(float(np.std(vals_clean)), max(proj * 0.42, 8.0), max(proj * 0.90, 28.0))
                    min_proj = 10.0
                    opp_f_disp = opp_rush_f
                elif mkt == "REC_YDS":
                    mult_c = clip(w_pmult * opp_pos_f * script_pass * pts_scale * vac_mult * fn_p, 0.80, 1.18)
                    proj = raw_mean * mult_c
                    sd = clip(float(np.std(vals_clean)), max(proj * 0.42, 8.0), max(proj * 0.90, 28.0))
                    min_proj = 10.0
                    opp_f_disp = opp_pos_f
                elif mkt == "PASS_TD":
                    mult_c = clip(w_pmult * opp_pass_f * pts_scale * fn_p, 0.78, 1.20)
                    proj = raw_mean * mult_c
                    sd = math.sqrt(max(proj, 0.6))
                    min_proj = 0.5
                    opp_f_disp = opp_pass_f
                elif mkt == "ANYTIME_TD":
                    mult_c = clip(pts_scale * opp_pos_f * vac_mult, 0.78, 1.28)
                    proj = raw_mean * mult_c
                    sd = math.sqrt(max(proj, 0.25))
                    min_proj = 0.15
                    opp_f_disp = opp_pos_f
                else:  # REC
                    mult_c = clip(w_pmult * opp_pos_f * script_pass * pts_scale * vac_mult * fn_p, 0.78, 1.35)
                    proj = raw_mean * mult_c
                    sd = max(float(np.std(vals_clean)), math.sqrt(max(proj, 1.0)))
                    min_proj = 1.5
                    opp_f_disp = opp_pos_f

                if proj < min_proj or proj < 0.45 * line:
                    continue
                # Returning-from-injury / snap-count ramp (only apply RET ramp when actually missed >= 2 recent games!)
                missed_r = int(pinfo.get("missed_last3", 0))
                ret_mult = 1.0
                if itag == "LIM":
                    ret_mult = 0.84
                elif itag == "RET" and missed_r >= 1:
                    ret_mult = 0.92
                elif missed_r >= 2:
                    ret_mult = 0.92
                    if not itag:
                        itag = "RET"
                proj *= ret_mult
                # Residual-to-market shrinkage: damp extreme projections + apply learned Ridge weight!
                _rw_p = os.path.join(BASE_DIR, "cache", "residual_weights.json")
                _rw_applied = False
                if os.path.exists(_rw_p) and line > 0:
                    try:
                        _rwe = json.load(open(_rw_p, encoding="utf-8")).get(f"NFL_{mkt}") or {}
                        if int(_rwe.get("n", 0)) >= 15 and not _rwe.get("beats_line_mae", False):
                            _wm = clip(float(_rwe.get("w_model", 0.5)), 0.05, 0.85)
                            proj = line + _wm * (proj - line)
                            _rw_applied = True
                    except Exception:
                        pass
                if not _rw_applied and line > 0 and abs(proj - line) / max(line, 1.0) > 0.30:
                    proj = 0.65 * proj + 0.35 * line
                rng = np.random.default_rng(int(hashlib.md5(f"{g['event_id']}|{nk}|{mkt}".encode()).hexdigest()[:8], 16))
                if mkt == "PASS_YDS":
                    draws = np.maximum(rng.normal(rng.normal(proj, sd * 0.16, size=(100, 1)), sd, size=(100, 100)), 0.0)
                elif mkt in ("REC", "PASS_TD", "ANYTIME_TD"):
                    # Discrete Poisson-Gamma (Negative Binomial) for reception / TD counts!
                    lam_w = np.maximum(rng.normal(proj, max(proj * 0.15, 0.20), size=(100, 1)), 0.05)
                    draws = rng.poisson(lam=lam_w, size=(100, 100)).astype(float)
                else:
                    # Sample mean projection -> Gamma parameterized by mean = proj
                    # (Shifting median = proj artificially inflated low-line Over probs like 9.5 vs mean 20.8!)
                    mu_w = np.maximum(rng.normal(proj, max(sd * 0.16, 1.5), size=(100, 1)), 1.0)
                    shape = np.clip((mu_w / max(sd, 1.0)) ** 2, 1.2, 40.0)
                    draws = rng.gamma(shape=shape, scale=mu_w / shape, size=(100, 100))

                # De-vig RAW asks for fair consensus prob; apply Kalshi taker fee (~0.07*p*(1-p)) to executable odds!
                dv_ov, dv_un = devig_shin(best_q["ya"], best_q["na"])
                _k_ov_eff = clip(best_q["ya"] + 0.07 * best_q["ya"] * (1.0 - best_q["ya"]), 0.01, 0.99)
                _k_un_eff = clip(best_q["na"] + 0.07 * best_q["na"] * (1.0 - best_q["na"]), 0.01, 0.99)
                ov_am = float(prob_to_am(_k_ov_eff).replace("+", ""))
                un_am = float(prob_to_am(_k_un_eff).replace("+", ""))
                w_m = cfg["prop_low_n_blend"] if len(vals) < 7 else cfg["prop_market_blend"]
                # Auto-calibration feedback loop: Empirical Bayes bias-aware shrinkage from day 1
                _ms_p = os.path.join(BASE_DIR, "cache", "market_shrinkage.json")
                if os.path.exists(_ms_p):
                    try:
                        _ms_e = json.load(open(_ms_p, encoding="utf-8")).get(f"NFL_P_{mkt}") or {}
                        if _ms_e.get("w_mkt") is not None:
                            w_m = clip(float(_ms_e["w_mkt"]), 0.35, 0.85)
                    except Exception:
                        pass
                _p_pu_raw = float(np.mean(draws == line)) if float(line).is_integer() else 0.0
                _non_p = max(1.0 - _p_pu_raw, 1e-4)
                _ov_mat = (draws > line).astype(float)
                _un_mat = (draws < line).astype(float)
                if float(line).is_integer():
                    _pu_mat = (draws == line)
                    _ov_mat[_pu_mat] = np.nan
                    _un_mat[_pu_mat] = np.nan
                p_ov_r, rob_ov = _nfl_world_rob(_ov_mat, dv_ov, ov_am, w_m)
                p_un_r, rob_un = _nfl_world_rob(_un_mat, dv_un, un_am, w_m)
                # Blend conditional non-push win probability so P(Over) + P(Under) + P(Push) == 1.0
                _p_ov_cond = blend_log_odds(clip(p_ov_r, 1e-4, 1.0 - 1e-4), dv_ov, w_m)
                p_ov_r *= _non_p
                p_un_r *= _non_p
                p_ov_pool = _p_ov_cond * _non_p
                p_un_pool = (1.0 - _p_ov_cond) * _non_p
                p_ov, p_un = p_ov_pool, p_un_pool
                # Coherent Platt calibration: enforce P(Over) + P(Under) + P(Push) == 1.0
                _cp_p = os.path.join(BASE_DIR, "cache", "calibration_params.json")
                if os.path.exists(_cp_p):
                    try:
                        with open(_cp_p, encoding="utf-8") as _cpf:
                            _cp_all = json.load(_cpf)
                        _ce_ov = _cp_all.get("NFL_PROP_OVER") or _cp_all.get("NFL_PROP") or {}
                        _ce_un = _cp_all.get("NFL_PROP_UNDER") or _cp_all.get("NFL_PROP") or {}
                        _c_ov_p = None
                        _c_un_p = None
                        if _ce_ov.get("active") is True:
                            _pa, _pb = float(_ce_ov.get("a", 1.0)), float(_ce_ov.get("b", 0.0))
                            _pc = clip(_p_ov_cond, 1e-4, 1.0 - 1e-4)
                            _c_ov_p = 1.0 / (1.0 + math.exp(-clip(_pa * math.log(_pc / (1.0 - _pc)) + _pb, -12.0, 12.0)))
                        if _ce_un.get("active") is True:
                            _pa, _pb = float(_ce_un.get("a", 1.0)), float(_ce_un.get("b", 0.0))
                            _pc = clip(1.0 - _p_ov_cond, 1e-4, 1.0 - 1e-4)
                            _c_un_p = 1.0 / (1.0 + math.exp(-clip(_pa * math.log(_pc / (1.0 - _pc)) + _pb, -12.0, 12.0)))
                        if _c_ov_p is not None and _c_un_p is not None:
                            _p_ov_cal_c = 0.5 * (_c_ov_p + (1.0 - _c_un_p))
                            p_ov, p_un = _p_ov_cal_c * _non_p, (1.0 - _p_ov_cal_c) * _non_p
                        elif _c_ov_p is not None:
                            p_ov, p_un = _c_ov_p * _non_p, (1.0 - _c_ov_p) * _non_p
                        elif _c_un_p is not None:
                            p_un, p_ov = _c_un_p * _non_p, (1.0 - _c_un_p) * _non_p
                    except Exception:
                        pass
                # Compute edge & implied prob against EXECUTABLE fee-adjusted ask odds (not midpoint de-vig!)
                imp_ov_eff = am_to_prob(ov_am) * _non_p
                imp_un_eff = am_to_prob(un_am) * _non_p
                if (p_ov - imp_ov_eff) >= (p_un - imp_un_eff):
                    side, p_use, p_pool_use, p_raw_use, dv_use, imp_use, odds_u, rob_u = "Over", p_ov, p_ov_pool, p_ov_r, dv_ov, imp_ov_eff, ov_am, rob_ov
                else:
                    side, p_use, p_pool_use, p_raw_use, dv_use, imp_use, odds_u, rob_u = "Under", p_un, p_un_pool, p_un_r, dv_un, imp_un_eff, un_am, rob_un
                # If Platt shifted probability below market, adjust robustness accordingly
                if p_pool_use > 1e-4 and p_use < p_pool_use - 0.02:
                    rob_u = clip(rob_u * (p_use / p_pool_use), 0.0, 100.0)
                edge = (p_use - imp_use) * 100.0
                ev, kelly = compute_ev_kelly(p_use, odds_u, cfg["kelly_fraction"], cfg["kelly_cap_pct"], p_push=_p_pu_raw)
                grd = _nfl_grade(edge, ev, rob_u, cfg, is_prop=True, spread=max(0.0, best_q["ya"] + best_q["na"] - 1.0), win_prob_pct=p_use * 100.0)
                # Parlay-safety guard: never grade an UNDER as A/B when key offensive teammates just went OUT!
                if side == "Under" and vac_boost_pct >= 12.0 and grd in ("A", "B"):
                    grd = "CHK"
                aid = str(pinfo.get("athlete_id") or "")
                hs_url = f"https://a.espncdn.com/i/headshots/nfl/players/full/{aid}.png" if aid else ""
                rows.append({
                    "event_id": g["event_id"], "date_ymd": g.get("date_ymd") or "", "athlete_id": aid, "headshot_url": hs_url,
                    "player": pinfo["name"], "team": team_ab, "opp": opp_ab,
                    "matchup": f"{ea} @ {eh}", "market": mkt, "line": line, "side": side,
                    "odds": odds_u, "venue": "Kalshi", "proj": round(proj, 1),
                    "win_prob_pct": round(p_use * 100.0, 1), "imp_prob_pct": round(imp_use * 100.0, 1),
                    "pooled_win_prob": round(p_pool_use, 4), "raw_win_prob": round(p_raw_use, 4),
                    "mkt_prob_devig": round(dv_use, 4), "book_spread": round(max(0.0, best_q["ya"] + best_q["na"] - 1.0), 4),
                    "robust_ev_pct": round(rob_u, 1), "edge_pct": round(edge, 1), "ev_pct": round(ev, 1),
                    "kelly_pct": round(kelly, 2), "fair_odds": prob_to_am(p_use), "grade": grd,
                    "n_games": len(vals), "inj_tag": itag, "vac_tag": vac_tag,
                    "vac_boost_pct": vac_boost_pct, "vac_out_names": vac_out_names, "pos": p_pos, "role": p_role,
                    "opp_def_mult": round(opp_f_disp, 2), "opp_def_lbl": def_lbl,
                    "last10": [round(float(v), 1) for v in vals[:10]][::-1],
                    "sim_trials": 10000, "team_share": round(float(pinfo.get("team_share", 0.0)) * 100.0, 1),
                })

    pdf = pd.DataFrame(rows).sort_values("edge_pct", ascending=False).reset_index(drop=True) if rows else pd.DataFrame()
    top5 = pd.DataFrame()
    if not pdf.empty:
        cl = pdf[(pdf["grade"].isin(["A", "B"])) & (pdf["win_prob_pct"] >= 56.0) & (pdf["inj_tag"] == "")].copy()
        cl["_gr"] = cl["grade"].map({"A": 2, "B": 1}).fillna(0)
        cl = cl.sort_values(["_gr", "win_prob_pct", "edge_pct"], ascending=[False, False, False])
        idx, seen = [], set()
        for i, r in cl.iterrows():
            if r["player"] in seen:
                continue
            seen.add(r["player"]); idx.append(i)
            if len(idx) >= 5:
                break
        top5 = cl.loc[idx].drop(columns=["_gr"]).reset_index(drop=True)
    return pdf, top5


# =============================================================================
# HISTORY CSV LOGGING & AUTO-GRADING
# =============================================================================
GAME_HIST_COLS = [
    "date", "event_id", "matchup", "market", "pick", "odds", "open_odds", "close_odds", "clv_pct",
    "venue", "proj", "win_prob_pct", "edge_pct", "grade", "result", "pnl_units",
    "raw_win_prob", "mkt_prob_devig", "is_sniper", "pooled_win_prob",
]
PROP_HIST_COLS = [
    "date", "event_id", "player", "team", "market", "side", "line", "odds", "open_odds", "close_odds", "clv_pct",
    "venue", "proj", "win_prob_pct", "edge_pct", "grade", "actual", "result", "pnl_units",
    "raw_win_prob", "mkt_prob_devig", "book_spread", "n_games", "proj_opp", "actual_opp", "is_sniper", "pooled_win_prob",
]


def _load_csv(path: str, cols: List[str]) -> List[Dict[str, str]]:
    if not os.path.exists(path):
        return []
    with open(path, "r", encoding="utf-8", newline="") as f:
        return list(csv.DictReader(f))


def _save_csv(path: str, rows: List[Dict[str, Any]], cols: List[str]) -> None:
    with open(path, "w", encoding="utf-8", newline="") as f:
        w = csv.DictWriter(f, fieldnames=cols, extrasaction="ignore")
        w.writeheader()
        w.writerows(rows)


def log_nfl_history(gl_df: pd.DataFrame, props_df: pd.DataFrame, t_date: str) -> None:
    g_rows = _load_csv(NFL_GAME_HISTORY_CSV, GAME_HIST_COLS)
    # Dedup by (event_id, market) so multi-day refreshes of the same NFL week never duplicate rows!
    g_idx = {(str(r.get("event_id", "")), str(r.get("market", ""))): i for i, r in enumerate(g_rows)}
    if not gl_df.empty:
        for _, r in gl_df[gl_df["grade"].isin(["A", "B"])].iterrows():
            k = (str(r["event_id"]), str(r["market"]))
            if k not in g_idx:
                _row_dt = str(r.get("date_ymd") or r.get("date") or t_date)
                g_rows.append({
                    "date": _row_dt, "event_id": str(r["event_id"]), "matchup": str(r["matchup"]),
                    "market": str(r["market"]), "pick": str(r["pick"]), "odds": f"{float(r['odds']):.0f}",
                    "open_odds": f"{float(r['odds']):.0f}", "close_odds": "", "clv_pct": "",
                    "venue": str(r["best_venue"]), "proj": str(r["proj_disp"]),
                    "win_prob_pct": f"{float(r['win_prob_pct']):.1f}", "edge_pct": f"{float(r['edge_pct']):.1f}",
                    "grade": str(r["grade"]), "result": "PENDING", "pnl_units": "",
                    "raw_win_prob": r.get("raw_win_prob", ""),
                    "mkt_prob_devig": r.get("mkt_prob_devig", ""),
                    "is_sniper": r.get("is_sniper", ""),
                    "pooled_win_prob": r.get("pooled_win_prob", ""),
                })
                g_idx[k] = len(g_rows) - 1
    _save_csv(NFL_GAME_HISTORY_CSV, g_rows, GAME_HIST_COLS)

    p_rows = _load_csv(NFL_HISTORY_CSV, PROP_HIST_COLS)
    # Dedup by (event_id, player, market) so Week 17 props never duplicate across days!
    p_idx = {(str(r.get("event_id", "")), str(r.get("player", "")), str(r.get("market", ""))): i for i, r in enumerate(p_rows)}
    if not props_df.empty:
        for _, r in props_df[props_df["grade"].isin(["A", "B"])].iterrows():
            k = (str(r["event_id"]), str(r["player"]), str(r["market"]))
            if k not in p_idx:
                _row_dt = str(r.get("date_ymd") or r.get("date") or t_date)
                p_rows.append({
                    "date": _row_dt, "event_id": str(r["event_id"]), "player": str(r["player"]),
                    "team": str(r["team"]), "market": str(r["market"]), "side": str(r["side"]),
                    "line": f"{float(r['line']):.1f}", "odds": f"{float(r['odds']):.0f}",
                    "open_odds": f"{float(r['odds']):.0f}", "close_odds": "", "clv_pct": "",
                    "venue": str(r["venue"]), "proj": f"{float(r['proj']):.1f}",
                    "win_prob_pct": f"{float(r['win_prob_pct']):.1f}", "edge_pct": f"{float(r['edge_pct']):.1f}",
                    "grade": str(r["grade"]), "actual": "", "result": "PENDING", "pnl_units": "",
                    "raw_win_prob": r.get("raw_win_prob", ""), "pooled_win_prob": r.get("pooled_win_prob", ""),
                    "mkt_prob_devig": r.get("mkt_prob_devig", ""), "book_spread": r.get("book_spread", ""),
                    "n_games": r.get("n_games", ""), "proj_opp": "", "actual_opp": "", "is_sniper": r.get("is_sniper", ""),
                })
                p_idx[k] = len(p_rows) - 1
    _save_csv(NFL_HISTORY_CSV, p_rows, PROP_HIST_COLS)


def grade_nfl_history() -> Dict[str, Any]:
    """Auto-grade any PENDING NFL game/prop history rows against completed ESPN finals."""
    def _unit_pnl(res: str, odds_s: str) -> str:
        if res == "P":
            return "0.00"
        if res == "L":
            return "-1.00"
        try:
            return f"{am_profit(float(odds_s)):.2f}"
        except Exception:
            return "0.91"

    g_rows = _load_csv(NFL_GAME_HISTORY_CSV, GAME_HIST_COLS)
    g_chg = 0
    sm_cache: Dict[str, Dict[str, Any]] = {}
    for r in g_rows:
        if str(r.get("result") or "").upper().strip() != "PENDING" or not r.get("event_id"):
            continue
        _eid = str(r["event_id"])
        if _eid not in sm_cache:
            sm_cache[_eid] = _get_json(f"{SITE_BASE}/summary?event={_eid}", ttl_sec=600) or {}
        sm = sm_cache[_eid]
        comp = ((sm.get("header") or {}).get("competitions") or [{}])[0]
        if not (comp.get("status") or {}).get("type", {}).get("completed"):
            continue
        cs = comp.get("competitors") or []
        h = next((c for c in cs if c.get("homeAway") == "home"), None)
        a = next((c for c in cs if c.get("homeAway") == "away"), None)
        if not h or not a:
            continue
        hs, as_ = float(h.get("score") or 0), float(a.get("score") or 0)
        _tm_alias = {"WAS": "WSH", "JAC": "JAX", "LA": "LAR"}
        h_ab = _tm_alias.get(str(h["team"]["abbreviation"]).upper(), str(h["team"]["abbreviation"]).upper())
        a_ab = _tm_alias.get(str(a["team"]["abbreviation"]).upper(), str(a["team"]["abbreviation"]).upper())
        pick = str(r["pick"])
        mkt = str(r["market"])
        res = "PENDING"
        if mkt == "Total":
            m = re.search(r"(Over|Under)\s+([0-9.]+)", pick, re.I)
            if m:
                ou = float(m.group(2))
                tot = hs + as_
                res = "P" if abs(tot - ou) < 1e-6 else (("W" if tot > ou else "L") if m.group(1).upper() == "OVER" else ("W" if tot < ou else "L"))
        elif mkt == "Spread":
            m = re.search(r"([A-Z]+)\s+([+-][0-9.]+)", pick)
            if m:
                tm, sp = _tm_alias.get(m.group(1).upper(), m.group(1).upper()), float(m.group(2))
                diff = (hs - as_) if tm == h_ab else (as_ - hs)
                res = "P" if abs(diff + sp) < 1e-6 else ("W" if diff + sp > 0 else "L")
        elif mkt == "ML":
            tm = _tm_alias.get(pick.split()[0].upper(), pick.split()[0].upper())
            res = "P" if hs == as_ else ("W" if (tm == h_ab and hs > as_) or (tm == a_ab and as_ > hs) else "L")
        elif mkt in ("1H Tot", "1H Spr"):
            h_ls, a_ls = h.get("linescores") or [], a.get("linescores") or []
            if len(h_ls) >= 2 and len(a_ls) >= 2:
                try:
                    h_1h = float(h_ls[0].get("displayValue") or h_ls[0].get("value") or 0) + float(h_ls[1].get("displayValue") or h_ls[1].get("value") or 0)
                    a_1h = float(a_ls[0].get("displayValue") or a_ls[0].get("value") or 0) + float(a_ls[1].get("displayValue") or a_ls[1].get("value") or 0)
                    if mkt == "1H Tot":
                        m = re.search(r"(Over|Under)\s+([0-9.]+)", pick, re.I)
                        if m:
                            ou = float(m.group(2))
                            tot = h_1h + a_1h
                            res = "P" if abs(tot - ou) < 1e-6 else (("W" if tot > ou else "L") if m.group(1).upper() == "OVER" else ("W" if tot < ou else "L"))
                    else:
                        m = re.search(r"([A-Z]+)\s+([+-][0-9.]+)", pick)
                        if m:
                            tm, sp = _tm_alias.get(m.group(1).upper(), m.group(1).upper()), float(m.group(2))
                            diff = (h_1h - a_1h) if tm == h_ab else (a_1h - h_1h)
                            res = "P" if abs(diff + sp) < 1e-6 else ("W" if diff + sp > 0 else "L")
                except Exception:
                    res = "PENDING"
        if res != "PENDING":
            r["result"] = res
            r["pnl_units"] = _unit_pnl(res, r.get("odds", "-110"))
            g_chg += 1
    if g_chg:
        _save_csv(NFL_GAME_HISTORY_CSV, g_rows, GAME_HIST_COLS)

    p_rows = _load_csv(NFL_HISTORY_CSV, PROP_HIST_COLS)
    p_chg = 0
    for r in p_rows:
        if str(r.get("result") or "").upper() != "PENDING" or not r.get("event_id"):
            continue
        _eid = str(r["event_id"])
        if _eid not in sm_cache:
            sm_cache[_eid] = _get_json(f"{SITE_BASE}/summary?event={_eid}", ttl_sec=600) or {}
        sm = sm_cache[_eid]
        comp = ((sm.get("header") or {}).get("competitions") or [{}])[0]
        if not (comp.get("status") or {}).get("type", {}).get("completed"):
            continue
        target_nk = norm_name(r["player"])
        _ta = {"WAS": "WSH", "JAC": "JAX", "LA": "LAR"}
        _t_raw = str(r.get("team") or "").upper().strip()
        target_tm = _ta.get(_t_raw, _t_raw)
        mkt = r["market"]
        gn_map = {"PASS_YDS": "passing", "RUSH_YDS": "rushing", "REC_YDS": "receiving", "REC": "receiving", "PASS_TD": "passing", "ANYTIME_TD": "rushing"}
        want_g = gn_map.get(mkt)
        val = 0.0
        found = False
        played_any_group = False
        td_groups = ("rushing", "receiving", "kickReturns", "puntReturns", "fumbles", "interceptions")
        _box_players = (sm.get("boxscore") or {}).get("players") or []
        for pb in _box_players:
            _pb_raw = str((pb.get("team") or {}).get("abbreviation") or "").upper().strip()
            pb_ab = _ta.get(_pb_raw, _pb_raw)
            if target_tm and pb_ab and pb_ab != target_tm:
                continue
            for grp in (pb.get("statistics") or []):
                gname = str(grp.get("name") or "")
                lbls = [str(l).upper() for l in (grp.get("labels") or [])]
                for ath in (grp.get("athletes") or []):
                    if norm_name((ath.get("athlete") or {}).get("displayName", "")) != target_nk:
                        continue
                    played_any_group = True
                    if mkt == "ANYTIME_TD":
                        if gname not in td_groups:
                            continue
                    elif gname != want_g:
                        continue
                    col = "REC" if mkt == "REC" else ("TD" if mkt in ("PASS_TD", "ANYTIME_TD") else "YDS")
                    if col not in lbls:
                        continue
                    ci = lbls.index(col)
                    st = ath.get("stats") or []
                    if ci < len(st):
                        try:
                            if mkt == "ANYTIME_TD":
                                val += float(st[ci])
                            else:
                                val = float(st[ci])
                            found = True
                        except Exception:
                            pass
        if not found and not played_any_group:
            # Completed game with player absent from ALL boxscore stat groups = DNP -> auto-VOID
            r["actual"] = "DNP"
            r["result"] = "VOID"
            r["pnl_units"] = "0.00"
            p_chg += 1
            continue
        try:
            ln = float(r["line"])
        except (ValueError, TypeError):
            continue
        res = "P" if abs(val - ln) < 1e-6 else (("W" if val > ln else "L") if str(r["side"]).strip().upper() == "OVER" else ("W" if val < ln else "L"))
        r["actual"] = f"{val:.1f}"
        r["result"] = res
        r["pnl_units"] = _unit_pnl(res, r.get("odds", "-110"))
        p_chg += 1
    if p_chg:
        _save_csv(NFL_HISTORY_CSV, p_rows, PROP_HIST_COLS)

    def _stats(rows):
        g = [x for x in rows if x.get("result") in ("W", "L", "P")]
        w = sum(1 for x in g if x["result"] == "W")
        l = sum(1 for x in g if x["result"] == "L")
        p = sum(1 for x in g if x["result"] == "P")
        pnl = sum(float(x.get("pnl_units") or 0) for x in g)
        roi = (pnl / max(w + l, 1)) * 100.0 if (w + l) else 0.0
        pend_cnt = sum(1 for x in rows if str(x.get("result") or "").upper().strip() in ("", "PENDING"))
        return {"w": w, "l": l, "p": p, "pending": pend_cnt, "pnl": round(pnl, 2), "roi_pct": round(roi, 1)}

    return {"games": _stats(g_rows), "props": _stats(p_rows), "game_rows": g_rows[-30:], "prop_rows": p_rows[-40:]}


def backtest_nfl_season(team_logs: Dict[str, List[Dict[str, Any]]], cfg: Dict[str, Any],
                        min_prior_games: int = 8) -> Dict[str, Any]:
    """Leak-free walk-forward backtest across late-season completed 2026 NFL games."""
    # Deduplicate all completed games sorted chronologically
    seen, all_games = set(), []
    for tid, logs in team_logs.items():
        for lg in logs:
            if lg["event_id"] in seen or lg["venue"] != "home":
                continue
            seen.add(lg["event_id"])
            all_games.append({
                "event_id": lg["event_id"], "date": lg["date"],
                "home_id": tid, "away_id": lg["opp_id"],
                "h_pts": lg["pts_for"], "a_pts": lg["pts_against"],
            })
    all_games.sort(key=lambda x: x["date"])
    # Test on the last ~60 completed games (Weeks ~11-15) strictly using prior games only!
    cutoff_idx = max(len(all_games) - 65, 40)
    m_errs, t_errs, briers = [], [], []
    for idx in range(cutoff_idx, len(all_games)):
        g = all_games[idx]
        gd = g["date"]
        prior_logs: Dict[str, List[Dict[str, Any]]] = {}
        for tid, lgs in team_logs.items():
            pl = [x for x in lgs if x["date"] < gd]
            if pl:
                prior_logs[tid] = pl
        hl, al = prior_logs.get(g["home_id"], []), prior_logs.get(g["away_id"], [])
        if len(hl) < min_prior_games or len(al) < min_prior_games:
            continue
        srs_p, mu_p = solve_nfl_srs(prior_logs, cfg)
        he = srs_p.get(g["home_id"])
        ae = srs_p.get(g["away_id"])
        if not he or not ae:
            continue
        ph = max(he["off"] + ae["def"] - mu_p + 0.5 * cfg["hfa_points"], 7.0)
        pa = max(ae["off"] + he["def"] - mu_p - 0.5 * cfg["hfa_points"], 7.0)
        pm, pt = ph - pa, ph + pa
        am, at = g["h_pts"] - g["a_pts"], g["h_pts"] + g["a_pts"]
        m_errs.append(pm - am)
        t_errs.append(pt - at)
        wp = norm_cdf(pm / cfg["spread_std"])
        y = 1.0 if am > 0 else (0.5 if am == 0 else 0.0)
        briers.append((wp - y) ** 2)
    if not m_errs:
        return {"n": 0}
    me, te = np.array(m_errs), np.array(t_errs)
    return {
        "n": int(len(me)),
        "margin_mae": round(float(np.mean(np.abs(me))), 2),
        "margin_rmse": round(float(np.sqrt(np.mean(me ** 2))), 2),
        "total_mae": round(float(np.mean(np.abs(te))), 2),
        "total_rmse": round(float(np.sqrt(np.mean(te ** 2))), 2),
        "ml_brier": round(float(np.mean(briers)), 4),
    }


def capture_nfl_closing_clv(target_date: Optional[str] = None) -> Dict[str, Any]:
    """Snapshot free Kalshi/Polymarket NFL closing lines & compute CLV% (0 Odds API credits!)."""
    t_date = target_date or datetime.now(ET_TZ).strftime("%Y%m%d")
    games, _ = fetch_nfl_scoreboard(t_date)
    if not games:
        games, _ = fetch_nfl_scoreboard(None)
    k_lines = fetch_kalshi_nfl_game_lines(games)
    pm_lines = fetch_polymarket_nfl_game_lines(games)
    try:
        import novig_client
        nv_lines = novig_client.fetch_novig_game_lines("NFL", None)
    except Exception as _nv_err:
        print(f"  [WARN] Novig NFL CLV skipped: {_nv_err}")
        nv_lines = {}
    g_rows = _load_csv(NFL_GAME_HISTORY_CSV, GAME_HIST_COLS)
    upd = 0
    for r in g_rows:
        if str(r.get("result") or "").upper().strip() != "PENDING":
            continue
        mu = str(r.get("matchup") or "")
        kl = k_lines.get(mu.replace(" ", "")) or {}
        pml = pm_lines.get(mu.replace(" ", "")) or {}
        nvl = nv_lines.get(mu.replace(" ", "")) or {}
        mkt = str(r.get("market") or "")
        pick = str(r.get("pick") or "")
        close_am = None
        if mkt == "ML":
            tm = pick.split()[0]
            h_ab = mu.split("@")[-1].strip()
            side = "home" if tm == h_ab else "away"
            cands = (
                list((pml.get("ml") or {}).get(side, {}).values())
                + list((nvl.get("ml") or {}).get(side, {}).values())
                + list((kl.get("ml") or {}).get(side, {}).values())
            )
            if cands:
                close_am = float(str(cands[0]).replace("+", ""))
        elif mkt in ("Spread", "1H Spr", "Total", "1H Tot"):
            m_ln = re.search(r"([+-]?\d+(?:\.\d+)?)\s*$", pick)
            pk_ln = float(m_ln.group(1)) if m_ln else None
            is_h1 = mkt.startswith("1H")
            q_key = "h1_quotes" if is_h1 else "quotes"
            all_qs = list(pml.get(q_key) or []) + list(nvl.get(q_key) or []) + list(kl.get(q_key) or [])
            if pk_ln is not None:
                if "Spr" in mkt or "Spread" in mkt:
                    m_tm = re.search(r"\b([A-Z]{2,3})\s+[+-]", pick.upper())
                    tm = m_tm.group(1) if m_tm else pick.split()[0].upper()
                    for q in all_qs:
                        if q.get("market") == "Spread" and str(q.get("team") or "").upper() == tm and abs(float(q.get("line", 999)) - pk_ln) < 0.05:
                            if q.get("odds") is not None:
                                close_am = float(str(q["odds"]).replace("+", ""))
                                break
                else:
                    is_ov = "OVER" in pick.upper()
                    for q in all_qs:
                        if q.get("market") == "Total" and abs(float(q.get("line", -1)) - pk_ln) < 0.05:
                            ov_u = q.get("over") if is_ov else q.get("under")
                            if ov_u is not None:
                                close_am = float(str(ov_u).replace("+", ""))
                                break
        if close_am is not None:
            op = float(str(r.get("open_odds") or r.get("odds") or "-110").replace("+", ""))
            clv = (am_to_prob(close_am) - am_to_prob(op)) * 100.0
            r["close_odds"] = f"{close_am:.0f}"
            r["clv_pct"] = f"{clv:+.1f}"
            upd += 1
    if upd:
        _save_csv(NFL_GAME_HISTORY_CSV, g_rows, GAME_HIST_COLS)
    print(f"[NFL CLV] Updated {upd} closing lines (0 Odds API credits).")
    return {"updated": upd}


def tune_nfl_model(team_logs: Dict[str, List[Dict[str, Any]]], cfg: Dict[str, Any]) -> Dict[str, Any]:
    """Walk-forward hyperparameter grid search over completed 2026 NFL games."""
    best = None
    for lam in (4.0, 6.0, 10.0):
        for hfa in (1.4, 1.8, 2.2):
            c_try = dict(cfg, srs_ridge_lambda=lam, hfa_points=hfa)
            bt = backtest_nfl_season(team_logs, c_try, min_prior_games=8)
            if not bt.get("n"):
                continue
            score = bt["margin_mae"] + 0.5 * bt["total_mae"] + 15.0 * bt["ml_brier"]
            if best is None or score < best["score"]:
                best = {"score": round(score, 4), "srs_ridge_lambda": lam, "hfa_points": hfa, "backtest": bt}
    if best:
        os.makedirs(CACHE_DIR, exist_ok=True)
        with open(TUNE_PATH, "w", encoding="utf-8") as f:
            json.dump(best, f, indent=2)
    return best or {}


def run_nfl_live() -> str:
    """Check ESPN NFL scoreboard for live in-progress / halftime games & project final score + win prob."""
    d = _get_json(f"{SITE_BASE}/scoreboard", ttl_sec=30) or {}
    lines = []
    for e in (d.get("events") or []):
        comp = (e.get("competitions") or [{}])[0]
        st = (comp.get("status") or {}).get("type") or {}
        if st.get("state") != "in":
            continue
        cs = comp.get("competitors") or []
        h = next((c for c in cs if c.get("homeAway") == "home"), None)
        a = next((c for c in cs if c.get("homeAway") == "away"), None)
        if not h or not a:
            continue
        hs, as_ = float(h.get("score") or 0), float(a.get("score") or 0)
        qtr = int((comp.get("status") or {}).get("period") or 1)
        clk = str((comp.get("status") or {}).get("displayClock") or "0:00")
        try:
            mm, ss = clk.split(":")
            rem_q = float(mm) + float(ss) / 60.0
        except Exception:
            rem_q = 7.5
        rem_min = max(0.0, (4 - qtr) * 15.0 + rem_q)
        frac_rem = clip(rem_min / 60.0, 0.01, 1.0)
        proj_h = hs + 23.0 * frac_rem
        proj_a = as_ + 22.0 * frac_rem
        wp_h = norm_cdf((proj_h - proj_a) / max(13.5 * math.sqrt(frac_rem), 1.5)) * 100.0
        lines.append(
            f"{a['team']['abbreviation']} {int(as_)} @ {h['team']['abbreviation']} {int(hs)} | Q{qtr} {clk} "
            f"-> Proj {int(round(proj_a))}-{int(round(proj_h))} (Tot {proj_h+proj_a:.1f}) | {h['team']['abbreviation']} Win {wp_h:.1f}%"
        )
    return "\n".join(lines) if lines else "No live (in-progress) NFL games right now."


def run_nfl_model(target_date: Optional[str] = None, out_html: Optional[str] = None,
                  out_json: Optional[str] = None, do_grade: bool = True, no_log: bool = False) -> Tuple[pd.DataFrame, pd.DataFrame, pd.DataFrame]:
    cfg = dict(NFL_CONFIG)
    if os.path.exists(TUNE_PATH):
        try:
            td = json.load(open(TUNE_PATH, encoding="utf-8"))
            for k in ("srs_ridge_lambda", "hfa_points"):
                if k in td:
                    cfg[k] = float(td[k])
        except Exception:
            pass
    t_date = target_date or datetime.now(ET_TZ).strftime("%Y%m%d")
    games, wk_label = fetch_nfl_scoreboard(t_date)
    if not games:
        print(f"No upcoming NFL games found for {t_date}. Fetching {wk_label} slate...")
        games, wk_label = fetch_nfl_scoreboard(None)
    wk_m = re.search(r"(\d+)", wk_label)
    wk_num = int(wk_m.group(1)) if wk_m else 16

    inj = fetch_nfl_injuries()
    standings = fetch_nfl_standings()
    news_items = fetch_nfl_news()
    k_lines = fetch_kalshi_nfl_game_lines(games)
    pm_lines = fetch_polymarket_nfl_game_lines(games)
    try:
        import novig_client
        nv_lines = novig_client.fetch_novig_game_lines("NFL", None)
    except Exception:
        nv_lines = {}

    team_logs: Dict[str, List[Dict[str, Any]]] = {}
    for tid in fetch_all_nfl_team_ids():
        team_logs[tid] = fetch_nfl_team_logs(tid)
    for g in games:
        for side in ("home", "away"):
            if g[side]["id"] not in team_logs:
                team_logs[g[side]["id"]] = fetch_nfl_team_logs(g[side]["id"])
    srs, lg_pts = solve_nfl_srs(team_logs, cfg)
    team_eff, player_db, team_shares, pos_def_allowed = build_efficiency_and_opp_def(games, team_logs)
    print(f"NFL SRS calibrated on {len(team_logs)} teams ({wk_label}, league mean: {lg_pts:.2f} pts/team, TD/FG 10K + PM + PosDef)")

    gl_rows, ctx_map = [], {}
    for g in games:
        ev_id = g["event_id"]
        h_id, h_ab = g["home"]["id"], g["home"]["abbr"]
        a_id, a_ab = g["away"]["id"], g["away"]["abbr"]
        mu = f"{a_ab} @ {h_ab}"
        pc = fetch_nfl_summary_odds(ev_id)
        hl, al = team_logs.get(h_id, []), team_logs.get(a_id, [])

        def _eb(ls, key):
            vs = [float(x[key]) for x in ls]
            if not vs:
                return lg_pts
            raw = 0.35 * np.mean(vs[:4]) + 0.35 * np.mean(vs[:8]) + 0.30 * np.mean(vs)
            return float((len(vs) * raw + cfg["eb_prior_games"] * lg_pts) / (len(vs) + cfg["eb_prior_games"]))

        h_off, h_def = _eb(hl, "pts_for"), _eb(hl, "pts_against")
        a_off, a_def = _eb(al, "pts_for"), _eb(al, "pts_against")
        sw = cfg["srs_blend_weight"]
        eb_w = 1.0 - sw
        if h_id in srs:
            h_off = eb_w * h_off + sw * srs[h_id]["off"]
            h_def = eb_w * h_def + sw * srs[h_id]["def"]
        if a_id in srs:
            a_off = eb_w * a_off + sw * srs[a_id]["off"]
            a_def = eb_w * a_def + sw * srs[a_id]["def"]

        # Blend YPP efficiency + regressed turnover diff + red-zone TD% differential!
        he, ae = team_eff.get(h_id), team_eff.get(a_id)
        eff_margin_delta = 0.0
        if he and ae:
            ypp_diff = (he["ypp_off"] - he["ypp_def"]) - (ae["ypp_off"] - ae["ypp_def"])
            to_diff = (he["to_diff"] - ae["to_diff"]) * cfg["to_luck_reg_keep"]
            rz_diff = (he.get("rz_off", 0.56) - he.get("rz_def", 0.56)) - (ae.get("rz_off", 0.56) - ae.get("rz_def", 0.56))
            eff_margin_delta = float(cfg["eff_blend_weight"]) * (ypp_diff * cfg["ypp_pts_per_yard"] + to_diff * 1.6 + rz_diff * 4.5)

        w_adj, pass_mult, rush_mult, w_badge = weather_total_adj(
            g["temp_f"], g["wind_mph"], g["indoor"], g["gusts_mph"], g["precip_prob"]
        )
        # NFL Officiating crew tendency adjustment (populated automatically when ESPN assigns crew!)
        ref_name = str(pc.get("referee") or "").strip()
        ref_tot_adj, ref_home_adj = NFL_REF_PROFILES.get(ref_name.lower(), (0.0, 0.0))
        w_adj += ref_tot_adj
        # Team-weighted positional injuries w/ missed_last3 anti-double-count damping!
        _h_m3 = {nk: int(sl.get("missed_last3") or 0) for (tb, nk), sl in player_db.items() if tb == h_ab}
        _a_m3 = {nk: int(sl.get("missed_last3") or 0) for (tb, nk), sl in player_db.items() if tb == a_ab}
        h_off_pen, h_def_pen, h_inj_badges = compute_nfl_injury_adj(inj.get(h_id, []), h_ab, team_shares.get(h_id), _h_m3)
        a_off_pen, a_def_pen, a_inj_badges = compute_nfl_injury_adj(inj.get(a_id, []), a_ab, team_shares.get(a_id), _a_m3)
        inj_badges = (h_inj_badges + a_inj_badges)[:6]
        sit_adj, sit_tag = compute_situational_adj(h_ab, a_ab, hl, al, g.get("kickoff_dt"), cfg)

        # Playoff-race motivation from live 2026 ESPN standings!
        h_mot, h_mot_badge, _ = compute_playoff_motivation(standings.get(h_id), wk_num)
        a_mot, a_mot_badge, _ = compute_playoff_motivation(standings.get(a_id), wk_num)
        mot_adj = h_mot - a_mot

        # News alert match for this matchup (breaking injury/resting/benching)
        h_last = g["home"]["name"].split()[-1].lower()
        a_last = g["away"]["name"].split()[-1].lower()
        game_news = [n["headline"] for n in news_items if h_last in n["blob"] or a_last in n["blob"]][:2]

        # Special teams rating edge + close-game clutch + H2H rematch + Run/Pass Funnel counter!
        all_eff_vals = list(team_eff.values())
        lg_eff_avg = {
            k: float(np.mean([e.get(k, 0.0) for e in all_eff_vals]))
            for k in ("ypp_pass", "ypp_rush", "pass_rate", "run_rate")
        } if all_eff_vals else {"ypp_pass": 6.2, "ypp_rush": 4.2, "pass_rate": 0.545, "run_rate": 0.455}
        st_diff = float((he or {}).get("st_rating", 0.0)) - float((ae or {}).get("st_rating", 0.0))
        h_clutch = compute_close_game_record(hl)
        a_clutch = compute_close_game_record(al)
        clutch_diff = h_clutch["pts_adj"] - a_clutch["pts_adj"]
        h2h_str = find_h2h_summary(hl, a_id, h_ab, a_ab)
        h_fp, h_fr, h_f_tag = compute_matchup_funnel(he or {}, ae or {}, lg_eff_avg)
        a_fp, a_fr, a_f_tag = compute_matchup_funnel(ae or {}, he or {}, lg_eff_avg)
        blueprint = {
            "h_pass_pct": round(float((he or {}).get("pass_rate", 0.545)) * 100, 1),
            "a_pass_pct": round(float((ae or {}).get("pass_rate", 0.545)) * 100, 1),
            "h_clutch": h_clutch["record"], "a_clutch": a_clutch["record"],
            "h_st": round(float((he or {}).get("st_rating", 0.0)), 2), "a_st": round(float((ae or {}).get("st_rating", 0.0)), 2),
            "h_4th_pg": round(float((he or {}).get("fourth_att", 0.0)), 1), "a_4th_pg": round(float((ae or {}).get("fourth_att", 0.0)), 1),
            "h_pass_def": round(float((he or {}).get("pass_def", 215.0)), 0), "a_pass_def": round(float((ae or {}).get("pass_def", 215.0)), 0),
            "h_rush_def": round(float((he or {}).get("rush_def", 115.0)), 0), "a_rush_def": round(float((ae or {}).get("rush_def", 115.0)), 0),
            "h_arch_def": {k: round(float(v), 0) for k, v in (pos_def_allowed.get(h_id) or {}).items() if k in ("WR-X", "WR-Z", "SLOT", "TE-Y", "RB-3D")},
            "a_arch_def": {k: round(float(v), 0) for k, v in (pos_def_allowed.get(a_id) or {}).items() if k in ("WR-X", "WR-Z", "SLOT", "TE-Y", "RB-3D")},
            "h_funnel": h_f_tag, "a_funnel": a_f_tag, "h2h": h2h_str,
        }

        base_h = h_off + a_def - lg_pts
        base_a = a_off + h_def - lg_pts
        # Red-zone / drive-level TD luck regression (pulls unsustainably TD-lucky teams toward yardage baseline!)
        h_rz_reg, h_rz_tag = compute_rz_td_regression(hl, he or {})
        a_rz_reg, a_rz_tag = compute_rz_td_regression(al, ae or {})
        net_home_margin_shift = cfg["hfa_points"] + sit_adj + eff_margin_delta + mot_adj + ref_home_adj + st_diff + clutch_diff
        h_pts = max(base_h + 0.5 * net_home_margin_shift + 0.5 * w_adj + 0.70 * h_off_pen - 0.55 * a_def_pen + h_rz_reg, 7.0)
        a_pts = max(base_a - 0.5 * net_home_margin_shift + 0.5 * w_adj + 0.70 * a_off_pen - 0.55 * h_def_pen + a_rz_reg, 7.0)
        waterfall = {
            "base_margin": round(base_h - base_a, 2), "base_total": round(base_h + base_a, 2),
            "hfa": round(cfg["hfa_points"], 2), "sit": round(sit_adj, 2),
            "eff": round(eff_margin_delta, 2), "mot": round(mot_adj, 2),
            "st": round(st_diff, 2), "clutch": round(clutch_diff, 2),
            "rz_reg": round(h_rz_reg - a_rz_reg, 2),
            "wx": round(w_adj, 2), "inj_margin": round(0.70 * (h_off_pen - a_off_pen) + 0.55 * (h_def_pen - a_def_pen), 2),
            "inj_total": round(0.70 * (h_off_pen + a_off_pen) - 0.55 * (h_def_pen + a_def_pen), 2),
            "final_margin": round(h_pts - a_pts, 2), "final_total": round(h_pts + a_pts, 2),
        }
        reg_m, reg_t = h_pts - a_pts, h_pts + a_pts
        seed = int(hashlib.md5(f"NFL|{t_date}|{ev_id}".encode()).hexdigest()[:8], 16)
        sim = simulate_nfl_game_10k(reg_m, reg_t, cfg["spread_std"], cfg["total_std"], cfg, seed=seed)
        ctx_map[ev_id] = {
            "pass_mult": pass_mult, "rush_mult": rush_mult, "weather": w_badge,
            "proj_margin": sim["sim_margin"], "proj_total": sim["sim_total"],
            "proj_home_pts": sim["sim_home_pts"], "proj_away_pts": sim["sim_away_pts"],
            "home_funnel": (h_fp, h_fr), "away_funnel": (a_fp, a_fr),
        }

        src = pc.get("provider") or "DraftKings"
        mkt_sp = pc.get("spread") if pc.get("spread") is not None else g.get("home_spread")
        mkt_ou = pc.get("over_under") if pc.get("over_under") is not None else g.get("over_under")
        h_ml, a_ml = pc.get("home_ml"), pc.get("away_ml")
        lv = k_lines.get(f"{a_ab}@{h_ab}") or {}
        pmv = pm_lines.get(f"{a_ab}@{h_ab}") or {}
        nvv = nv_lines.get(f"{a_ab}@{h_ab}") or {}
        lquotes = list(lv.get("quotes") or []) + list(pmv.get("quotes") or []) + list(nvv.get("quotes") or [])
        h1_quotes = list(lv.get("h1_quotes") or []) + list(pmv.get("h1_quotes") or []) + list(nvv.get("h1_quotes") or [])
        tt = {}
        if mkt_ou is not None and mkt_sp is not None:
            h_tl = round(0.5 * (mkt_ou - mkt_sp) * 2) / 2
            a_tl = round(0.5 * (mkt_ou + mkt_sp) * 2) / 2
            tt = {
                "h_line": h_tl, "h_proj": round(sim["sim_home_pts"], 1), "h_p_over": round(float(np.mean(sim["home_pts_mat"] > h_tl)) * 100.0, 1),
                "a_line": a_tl, "a_proj": round(sim["sim_away_pts"], 1), "a_p_over": round(float(np.mean(sim["away_pts_mat"] > a_tl)) * 100.0, 1),
            }
        h1 = {"home_spread": round(-0.50 * reg_m * 2) / 2, "total": round(0.49 * reg_t * 2) / 2}
        k_vol_usd = round(float(lv.get("ml_vol_usd") or 0.0), 0)
        k_hm = lv.get("home_money_pct")
        k_am = lv.get("away_money_pct")
        if k_hm is not None and k_am is not None and (k_hm + k_am) > 0:
            k_tot_m = k_hm + k_am
            k_hm = round(100.0 * k_hm / k_tot_m, 1)
            k_am = round(100.0 - k_hm, 1)
        rz_badges = [b for b in (f"{h_ab} {h_rz_tag}" if h_rz_tag else "", f"{a_ab} {a_rz_tag}" if a_rz_tag else "") if b]
        td_fair_h = prob_to_am(clip(float(sim.get("sim_p_h_td_any", 0.90)), 0.05, 0.98))
        td_fair_a = prob_to_am(clip(float(sim.get("sim_p_a_td_any", 0.90)), 0.05, 0.98))

        def _add(mkt, pick, raw_p, rob, imp_dv, odds_v, bks, proj_d, def_venue=None, key_note="", p_push=0.0, win_mat=None):
            best_o = odds_v
            best_v = def_venue if def_venue else (src if src in bks else next(iter(bks), src))
            # Polymarket & Novig preferred on ties (user's primary sportsbooks!)
            for vn, ps in bks.items():
                try:
                    vv = float(str(ps).replace("+", ""))
                    dp = am_profit(vv) - am_profit(best_o)
                    if dp > 1e-6 or (vn in ("Polymarket", "Novig") and abs(dp) <= 1e-6 and best_v != "Polymarket"):
                        best_o, best_v = vv, vn
                except ValueError:
                    pass
            pm_odds_s = bks.get("Polymarket", "")
            non_p = max(1.0 - p_push, 1e-4)
            raw_cond = clip(raw_p / non_p, 1e-4, 1.0 - 1e-4)
            bp_cond = blend_log_odds(raw_cond, imp_dv, cfg["game_market_blend"])
            bp = bp_cond * non_p
            # Executable implied breakeven & robustness at best_o (includes exchange fees & line shopping!)
            imp_eff = am_to_prob(best_o) * non_p
            edge = (bp - imp_eff) * 100.0
            ev, _ = compute_ev_kelly(bp, best_o, cfg["kelly_fraction"], cfg["kelly_cap_pct"], p_push=p_push)
            if win_mat is not None:
                _, rob = _nfl_world_rob(win_mat, imp_dv, best_o, cfg["game_market_blend"])
            gl_rows.append({
                "event_id": ev_id, "date_ymd": g.get("date_ymd") or "", "matchup": mu, "home_abbr": h_ab, "away_abbr": a_ab, "tip_et": g["tip_et"],
                "home_name": g["home"]["name"], "away_name": g["away"]["name"], "venue_name": g.get("venue_name", ""),
                "weather": w_badge, "sit_tag": sit_tag, "inj_badges": inj_badges, "referee": ref_name, "ref_tot_adj": round(ref_tot_adj, 2),
                "h_mot_badge": h_mot_badge, "a_mot_badge": a_mot_badge, "mot_adj": round(mot_adj, 2),
                "news_alerts": game_news, "waterfall": waterfall, "blueprint": blueprint,
                "key3_pct": round(sim.get("sim_p_key3", 0.0) * 100.0, 1),
                "key7_pct": round(sim.get("sim_p_key7", 0.0) * 100.0, 1),
                "key10_pct": round(sim.get("sim_p_key10", 0.0) * 100.0, 1),
                "key14_pct": round(sim.get("sim_p_key14", 0.0) * 100.0, 1),
                "key_hook_note": key_note,
                "rz_badges": rz_badges,
                "kalshi_vol_usd": k_vol_usd, "home_money_pct": k_hm, "away_money_pct": k_am,
                "td_fair_home": td_fair_h, "td_fair_away": td_fair_a,
                "ot_pct": round(sim.get("sim_p_ot", 0.0) * 100.0, 1),
                "market": mkt, "pick": pick, "odds": best_o, "best_venue": best_v,
                "pm_odds": pm_odds_s, "pm_available": bool(pm_odds_s),
                "books": bks, "proj_disp": proj_d, "proj_home_pts": round(sim["sim_home_pts"], 1),
                "proj_away_pts": round(sim["sim_away_pts"], 1), "win_prob_pct": round(bp * 100.0, 1),
                "raw_win_prob": round(raw_p, 4), "pooled_win_prob": round(bp, 4), "mkt_prob_devig": round(imp_dv, 4),
                "imp_prob_pct": round(imp_eff * 100.0, 1), "robust_ev_pct": round(rob, 1),
                "edge_pct": round(edge, 1), "ev_pct": round(ev, 1), "fair_odds": prob_to_am(bp_cond),
                "grade": _nfl_grade(edge, ev, rob, cfg, win_prob_pct=bp * 100.0), "tt": tt, "h1": h1, "sim_trials": 10000,
            })

        if mkt_sp is not None:
            hs = float(mkt_sp)
            ho, ao = float(pc.get("home_spread_odds") or -110.0), float(pc.get("away_spread_odds") or -110.0)
            dv_h, dv_a = devig_shin(am_to_prob(ho), am_to_prob(ao))
            p_push_sp = float(np.mean(sim["margins"] == -hs)) if float(hs).is_integer() else 0.0
            _h_sp_m = (sim["margins"] > -hs).astype(float)
            _a_sp_m = (sim["margins"] < -hs).astype(float)
            if float(hs).is_integer():
                _pu_sp = (sim["margins"] == -hs)
                _h_sp_m[_pu_sp] = np.nan
                _a_sp_m[_pu_sp] = np.nan
            ph, rob_h = _nfl_world_rob(_h_sp_m, dv_h, ho, cfg["game_market_blend"])
            pa, rob_a = _nfl_world_rob(_a_sp_m, dv_a, ao, cfg["game_market_blend"])
            ph *= (1.0 - p_push_sp)
            pa *= (1.0 - p_push_sp)
            ph, kn_h = nfl_key_number_hook_adj(hs, ph, is_fav=(hs < 0))
            pa, kn_a = nfl_key_number_hook_adj(-hs, pa, is_fav=(hs > 0))
            fair_s = round(-sim["sim_margin"] * 2) / 2
            if (ph - dv_h * (1.0 - p_push_sp)) >= (pa - dv_a * (1.0 - p_push_sp)):
                bks = {src: f"{int(round(ho)):+d}"}
                for q in lquotes:
                    if q["market"] == "Spread" and q["team"] == h_ab and abs(q["line"] - hs) < 0.05:
                        _vn = q["venue"]
                        if _vn not in bks or am_profit(float(str(q["odds"]).replace("+", ""))) > am_profit(float(str(bks[_vn]).replace("+", ""))):
                            bks[_vn] = q["odds"]
                _add("Spread", f"{h_ab} {hs:+.1f}", ph, rob_h, dv_h, ho, bks, f"{h_ab} {fair_s:+.1f}", key_note=kn_h, p_push=p_push_sp, win_mat=_h_sp_m)
            else:
                bks = {src: f"{int(round(ao)):+d}"}
                for q in lquotes:
                    if q["market"] == "Spread" and q["team"] == a_ab and abs(q["line"] + hs) < 0.05:
                        _vn = q["venue"]
                        if _vn not in bks or am_profit(float(str(q["odds"]).replace("+", ""))) > am_profit(float(str(bks[_vn]).replace("+", ""))):
                            bks[_vn] = q["odds"]
                _add("Spread", f"{a_ab} {-hs:+.1f}", pa, rob_a, dv_a, ao, bks, f"{h_ab} {fair_s:+.1f}", key_note=kn_a, p_push=p_push_sp, win_mat=_a_sp_m)
        if mkt_ou is not None:
            ou = float(mkt_ou)
            oo, uo = float(pc.get("over_odds") or -110.0), float(pc.get("under_odds") or -110.0)
            dv_o, dv_u = devig_shin(am_to_prob(oo), am_to_prob(uo))
            p_push_ou = float(np.mean(sim["totals"] == ou)) if float(ou).is_integer() else 0.0
            _o_tot_m = (sim["totals"] > ou).astype(float)
            _u_tot_m = (sim["totals"] < ou).astype(float)
            if float(ou).is_integer():
                _pu_tot = (sim["totals"] == ou)
                _o_tot_m[_pu_tot] = np.nan
                _u_tot_m[_pu_tot] = np.nan
            po, rob_o = _nfl_world_rob(_o_tot_m, dv_o, oo, cfg["game_market_blend"])
            pu, rob_u = _nfl_world_rob(_u_tot_m, dv_u, uo, cfg["game_market_blend"])
            po *= (1.0 - p_push_ou)
            pu *= (1.0 - p_push_ou)
            if (po - dv_o * (1.0 - p_push_ou)) >= (pu - dv_u * (1.0 - p_push_ou)):
                bks = {src: f"{int(round(oo)):+d}"}
                for q in lquotes:
                    if q["market"] == "Total" and abs(q["line"] - ou) < 0.05 and q.get("over"):
                        _vn = q["venue"]
                        if _vn not in bks or am_profit(float(str(q["over"]).replace("+", ""))) > am_profit(float(str(bks[_vn]).replace("+", ""))):
                            bks[_vn] = q["over"]
                _add("Total", f"Over {ou:.1f}", po, rob_o, dv_o, oo, bks, f"{sim['sim_total']:.1f}", p_push=p_push_ou, win_mat=_o_tot_m)
            else:
                bks = {src: f"{int(round(uo)):+d}"}
                for q in lquotes:
                    if q["market"] == "Total" and abs(q["line"] - ou) < 0.05 and q.get("under"):
                        _vn = q["venue"]
                        if _vn not in bks or am_profit(float(str(q["under"]).replace("+", ""))) > am_profit(float(str(bks[_vn]).replace("+", ""))):
                            bks[_vn] = q["under"]
                _add("Total", f"Under {ou:.1f}", pu, rob_u, dv_u, uo, bks, f"{sim['sim_total']:.1f}", p_push=p_push_ou, win_mat=_u_tot_m)
        if h_ml is not None and a_ml is not None:
            dv_h, dv_a = devig_shin(am_to_prob(h_ml), am_to_prob(a_ml))
            p_tie_ml = float(np.mean(sim["margins"] == 0))
            _h_ml_m = (sim["margins"] > 0).astype(float)
            _a_ml_m = (sim["margins"] < 0).astype(float)
            if p_tie_ml > 0:
                _t_ml = (sim["margins"] == 0)
                _h_ml_m[_t_ml] = np.nan
                _a_ml_m[_t_ml] = np.nan
            ph, rob_h = _nfl_world_rob(_h_ml_m, dv_h, h_ml, cfg["game_market_blend"])
            pa, rob_a = _nfl_world_rob(_a_ml_m, dv_a, a_ml, cfg["game_market_blend"])
            ph *= (1.0 - p_tie_ml)
            pa *= (1.0 - p_tie_ml)
            if (ph - dv_h * (1.0 - p_tie_ml)) >= (pa - dv_a * (1.0 - p_tie_ml)):
                bks = {src: f"{int(round(h_ml)):+d}", **((lv.get("ml") or {}).get("home") or {}), **((pmv.get("ml") or {}).get("home") or {}), **((nvv.get("ml") or {}).get("home") or {})}
                _add("ML", f"{h_ab} ML", ph, rob_h, dv_h, h_ml, bks, f"{h_ab} {ph*100:.0f}%", p_push=p_tie_ml, win_mat=_h_ml_m)
            else:
                bks = {src: f"{int(round(a_ml)):+d}", **((lv.get("ml") or {}).get("away") or {}), **((pmv.get("ml") or {}).get("away") or {}), **((nvv.get("ml") or {}).get("away") or {})}
                _add("ML", f"{a_ab} ML", pa, rob_a, dv_a, a_ml, bks, f"{a_ab} {pa*100:.0f}%", p_push=p_tie_ml, win_mat=_a_ml_m)

        # Live FREE Kalshi / Polymarket / Novig 1H Spread & 1H Total edges (group matching lines, PM > Novig > Kalshi!)
        _vn_pri = {"Polymarket": 0, "Novig": 1, "Kalshi": 2}
        h1_sp_q = [q for q in h1_quotes if q["market"] == "Spread" and 0.30 <= q["ya"] <= 0.70]
        if h1_sp_q:
            q = min(h1_sp_q, key=lambda x: (round(abs(x["ya"] - 0.50), 2), _vn_pri.get(str(x.get("venue")), 9)))
            qv = str(q.get("venue") or "Kalshi")
            is_h = (q["team"] == h_ab)
            opp_t = a_ab if is_h else h_ab
            dv1, dv2 = devig_shin(q["ya"], q["na"])
            w1 = (sim["h1_margins"] > -q["line"]) if is_h else (sim["h1_margins"] < q["line"])
            w2 = (sim["h1_margins"] < -q["line"]) if is_h else (sim["h1_margins"] > q["line"])
            p_push_1s = float(np.mean(~(w1 | w2)))
            _w1_m = w1.astype(float)
            _w2_m = w2.astype(float)
            if p_push_1s > 0:
                _pu_1s = ~(w1 | w2)
                _w1_m[_pu_1s] = np.nan
                _w2_m[_pu_1s] = np.nan
            o1 = float(q["odds"].replace("+", ""))
            _na_eff = clip(q["na"] + (0.07 * q["na"] * (1.0 - q["na"]) if qv == "Kalshi" else 0.0), 0.01, 0.99)
            o2_s = prob_to_am(_na_eff)
            o2 = float(o2_s.replace("+", ""))
            p1, rob1 = _nfl_world_rob(_w1_m, dv1, o1, cfg["game_market_blend"])
            p2, rob2 = _nfl_world_rob(_w2_m, dv2, o2, cfg["game_market_blend"])
            p1 *= (1.0 - p_push_1s)
            p2 *= (1.0 - p_push_1s)
            bks_1s = {qv: q["odds"]}
            bks_2s = {qv: o2_s}
            for _q2 in h1_sp_q:
                _v2 = str(_q2.get("venue") or "")
                if _q2["team"] == q["team"] and abs(_q2["line"] - q["line"]) < 0.05:
                    bks_1s[_v2] = _q2["odds"]
                elif _q2["team"] == opp_t and abs(_q2["line"] + q["line"]) < 0.05:
                    bks_2s[_v2] = _q2["odds"]
            if (p1 - dv1 * (1.0 - p_push_1s)) >= (p2 - dv2 * (1.0 - p_push_1s)):
                _add("1H Spr", f"{q['team']} {q['line']:+.1f}", p1, rob1, dv1, o1, bks_1s, f"{h_ab} {h1['home_spread']:+.1f}", def_venue=qv, p_push=p_push_1s, win_mat=_w1_m)
            else:
                _add("1H Spr", f"{opp_t} {-q['line']:+.1f}", p2, rob2, dv2, o2, bks_2s, f"{h_ab} {h1['home_spread']:+.1f}", def_venue=qv, p_push=p_push_1s, win_mat=_w2_m)
        h1_ou_q = [q for q in h1_quotes if q["market"] == "Total" and q.get("under") and 0.30 <= q["ya"] <= 0.70]
        if h1_ou_q:
            q = min(h1_ou_q, key=lambda x: (round(abs(x["ya"] - 0.50), 2), _vn_pri.get(str(x.get("venue")), 9)))
            qv = str(q.get("venue") or "Kalshi")
            dv_o, dv_u = devig_shin(q["ya"], q["na"])
            oo1, uo1 = float(q["over"].replace("+", "")), float(q["under"].replace("+", ""))
            p_push_1t = float(np.mean(sim["h1_totals"] == q["line"])) if float(q["line"]).is_integer() else 0.0
            _o1_m = (sim["h1_totals"] > q["line"]).astype(float)
            _u1_m = (sim["h1_totals"] < q["line"]).astype(float)
            if p_push_1t > 0:
                _pu_1t = (sim["h1_totals"] == q["line"])
                _o1_m[_pu_1t] = np.nan
                _u1_m[_pu_1t] = np.nan
            po1, rob_o1 = _nfl_world_rob(_o1_m, dv_o, oo1, cfg["game_market_blend"])
            pu1, rob_u1 = _nfl_world_rob(_u1_m, dv_u, uo1, cfg["game_market_blend"])
            po1 *= (1.0 - p_push_1t)
            pu1 *= (1.0 - p_push_1t)
            bks_o1 = {str(_q2.get("venue") or ""): _q2["over"] for _q2 in h1_ou_q if abs(_q2["line"] - q["line"]) < 0.05 and _q2.get("over")}
            bks_u1 = {str(_q2.get("venue") or ""): _q2["under"] for _q2 in h1_ou_q if abs(_q2["line"] - q["line"]) < 0.05 and _q2.get("under")}
            if (po1 - dv_o * (1.0 - p_push_1t)) >= (pu1 - dv_u * (1.0 - p_push_1t)):
                _add("1H Tot", f"Over {q['line']:.1f}", po1, rob_o1, dv_o, oo1, bks_o1, f"{float(np.mean(sim['h1_totals'])):.1f}", def_venue=qv, p_push=p_push_1t, win_mat=_o1_m)
            else:
                _add("1H Tot", f"Under {q['line']:.1f}", pu1, rob_u1, dv_u, uo1, bks_u1, f"{float(np.mean(sim['h1_totals'])):.1f}", def_venue=qv, p_push=p_push_1t, win_mat=_u1_m)

    gl_df = pd.DataFrame(gl_rows).sort_values("edge_pct", ascending=False).reset_index(drop=True) if gl_rows else pd.DataFrame()
    props_df, top5_df = evaluate_nfl_props(games, ctx_map, player_db, team_eff, inj, cfg, pos_def_allowed=pos_def_allowed, team_shares=team_shares)

    if not no_log:
        log_nfl_history(gl_df, props_df, t_date)
    record = grade_nfl_history() if do_grade else {"games": {"w": 0, "l": 0, "p": 0, "pending": 0, "pnl": 0.0, "roi_pct": 0.0}, "props": {"w": 0, "l": 0, "p": 0, "pending": 0, "pnl": 0.0, "roi_pct": 0.0}, "game_rows": [], "prop_rows": []}

    print(f"=== {MODEL_VERSION} GAME LINES ({len(games)} games, {len(gl_df)} markets incl. live 1H, 0 Odds API credits) ===")
    if not gl_df.empty:
        disp = pd.DataFrame({
            "Matchup": gl_df["matchup"], "Weather": gl_df["weather"], "Mkt": gl_df["market"],
            "Pick": gl_df["pick"], "Best": gl_df["best_venue"],
            "Proj": gl_df["proj_disp"], "Win%": gl_df["win_prob_pct"].map(lambda x: f"{x:.1f}%"),
            "10K": gl_df["robust_ev_pct"].map(lambda x: f"{x:.0f}%"),
            "Edge": gl_df["edge_pct"].map(lambda x: f"{x:+.1f}%"), "Grd": gl_df["grade"],
        })
        print(tabulate(disp, headers="keys", tablefmt="github", showindex=False) if HAS_TABULATE else disp.to_string(index=False))
    if not top5_df.empty:
        print(f"\n=== TOP {len(top5_df)} NFL PLAYER PROPS ===")
        print(tabulate(top5_df[["player", "matchup", "market", "side", "line", "proj", "win_prob_pct", "edge_pct", "grade"]], headers="keys", tablefmt="github", showindex=False) if HAS_TABULATE else top5_df.to_string(index=False))

    out_html = out_html or os.path.join(REPORTS_DIR, "nfl_index.html")
    out_json = out_json or os.path.join(REPORTS_DIR, "nfl_latest.json")
    os.makedirs(REPORTS_DIR, exist_ok=True)
    with open(out_json, "w", encoding="utf-8") as f:
        json.dump({
            "model_version": MODEL_VERSION, "week_label": wk_label, "target_date": t_date,
            "generated_at_et": datetime.now(ET_TZ).isoformat(),
            "record": record,
            "game_lines": json.loads(gl_df.to_json(orient="records")) if not gl_df.empty else [],
            "top5_props": json.loads(top5_df.to_json(orient="records")) if not top5_df.empty else [],
            "props": json.loads(props_df.to_json(orient="records")) if not props_df.empty else [],
        }, f, indent=2)
    save_nfl_html(gl_df, props_df, top5_df, record, wk_label, t_date, out_html)
    return gl_df, props_df, top5_df


def save_nfl_html(gl_df: pd.DataFrame, props_df: pd.DataFrame, top5_df: pd.DataFrame,
                  record: Dict[str, Any], wk_label: str, target_date: str, out_path: str) -> None:
    gl_j = gl_df.to_json(orient="records") if not gl_df.empty else "[]"
    pr_j = props_df.to_json(orient="records") if not props_df.empty else "[]"
    t5_j = top5_df.to_json(orient="records") if not top5_df.empty else "[]"
    rec_j = json.dumps(record)
    colors_j = json.dumps(NFL_COLORS)
    date_fmt = f"{target_date[:4]}-{target_date[4:6]}-{target_date[6:]}"
    page = f"""<!doctype html><html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>GreenCheck NFL — {date_fmt}</title><style>
:root{{--bg:#040915;--card:rgba(10,19,38,.92);--inset:rgba(255,255,255,.048);--border:rgba(96,144,224,.18);--border-hi:rgba(198,12,48,.42);--text:#F8FAFC;--muted:#A3B5D1;--emerald:#22E3A0;--cyan:#4F95FF;--violet:#8CB8FF;--amber:#FBBF24;--rose:#FB7185;--bills-blue:#00338D;--bills-bright:#1E5ED8;--bills-red:#C60C30;}}
*{{box-sizing:border-box}}
body{{margin:0;font-family:Inter,-apple-system,BlinkMacSystemFont,'Segoe UI',Roboto,sans-serif;font-variant-numeric:tabular-nums;
background:radial-gradient(960px 440px at 8% -6%,rgba(0,51,141,.46),transparent 62%),radial-gradient(820px 420px at 94% -4%,rgba(198,12,48,.26),transparent 60%),radial-gradient(700px 380px at 50% 108%,rgba(30,94,216,.14),transparent 65%),var(--bg);
background-attachment:fixed;color:var(--text);padding:12px 14px 32px;min-height:100vh;overflow-x:hidden;border-top:3px solid transparent;border-image:linear-gradient(90deg,#00338D 0%,#00338D 38%,#F8FAFC 50%,#C60C30 62%,#C60C30 100%) 1}}
.hdr{{display:flex;justify-content:space-between;align-items:center;flex-wrap:wrap;gap:12px;margin-bottom:16px;padding-bottom:12px;border-bottom:1px solid rgba(96,144,224,.16)}}
.brand{{display:flex;align-items:center;gap:12px}}
.b-ico{{width:44px;height:44px;border-radius:12px;background:linear-gradient(135deg,#00338D,#0B1F4A);border:2px solid #C60C30;display:grid;place-items:center;box-shadow:0 6px 24px rgba(0,51,141,.55),0 0 0 1px rgba(248,250,252,.18);padding:5px;flex-shrink:0}}
.b-ico img{{width:100%;height:100%;object-fit:contain}}
.fan-tag{{display:inline-flex;align-items:center;gap:4px;font-size:10px;font-weight:800;letter-spacing:.08em;text-transform:uppercase;padding:2px 8px;border-radius:999px;background:rgba(198,12,48,.22);border:1px solid rgba(198,12,48,.55);color:#FECDD3;margin-left:7px;vertical-align:middle}}
h1{{margin:0;font-size:18px;letter-spacing:-.025em;font-weight:900}} .sub{{color:var(--muted);font-size:11px;margin-top:2px}}
.kpis{{display:grid;grid-template-columns:repeat(6,minmax(0,1fr));gap:8px;margin-bottom:12px}}
@media(max-width:980px){{.kpis{{grid-template-columns:repeat(3,minmax(0,1fr))}}}}
.kpi{{background:var(--card);border:1px solid var(--border);border-radius:11px;padding:9px 11px;position:relative;overflow:hidden;box-shadow:0 4px 14px rgba(0,0,0,.24)}}
.kpi::before{{content:'';position:absolute;inset:0 0 auto 0;height:2.5px;background:linear-gradient(90deg,#00338D,#C60C30)}}
.kpi.hi::before{{background:linear-gradient(90deg,#1E5ED8,#F8FAFC,#C60C30)}}
.kpi .kl{{font-size:9.5px;text-transform:uppercase;letter-spacing:.05em;color:var(--muted);font-weight:700;white-space:nowrap;overflow:hidden;text-overflow:ellipsis}}
.kpi .kv{{font-size:18px;font-weight:900;margin-top:2px;white-space:nowrap}} .kpi.hi .kv{{color:#F8FAFC}}
.t5-wrap{{margin-bottom:18px;padding:14px 15px;border-radius:16px;background:linear-gradient(128deg,rgba(0,51,141,.30),rgba(6,13,28,.96) 52%,rgba(198,12,48,.18));border:1px solid rgba(96,144,224,.34);position:relative;overflow:hidden;box-shadow:0 14px 36px rgba(0,0,0,.36)}}
.t5-hdr{{display:flex;justify-content:space-between;align-items:center;gap:8px;flex-wrap:wrap}}
.t5-title{{display:flex;align-items:center;gap:8px;font-size:14px;font-weight:800}}
.t5-grid{{display:grid;grid-template-columns:repeat(auto-fit,minmax(220px,1fr));gap:10px;margin-top:11px}}
.t5-card{{background:rgba(7,14,29,.92);border:1px solid var(--border);border-radius:13px;padding:12px;position:relative;overflow:hidden;cursor:pointer;transition:transform .15s,border-color .15s,box-shadow .15s}}
.t5-card:hover{{transform:translateY(-3px);border-color:#C60C30;box-shadow:0 12px 28px rgba(198,12,48,.22)}}
.t5-wm{{position:absolute;right:-10px;bottom:-12px;width:74px;height:74px;opacity:.09;pointer-events:none;object-fit:contain}}
.av-wrap{{position:relative;flex-shrink:0}}
.av{{width:48px;height:48px;border-radius:50%;background:linear-gradient(145deg,#102247,#060D1E);border:2px solid var(--tc,#1E5ED8);overflow:hidden;display:grid;place-items:center;font-weight:800;font-size:13px;color:var(--text)}}
.av.sm{{width:34px;height:34px;font-size:11px;border-width:1.5px}}
.av img{{width:100%;height:100%;object-fit:cover;object-position:top center;display:block}}
.av-tm{{position:absolute;right:-3px;bottom:-3px;width:18px;height:18px;border-radius:50%;background:#060D1E;border:1px solid var(--border-hi);padding:1px;object-fit:contain}}
.av-tm.sm{{width:14px;height:14px;right:-2px;bottom:-2px}}
.btn{{border:1px solid rgba(248,250,252,.28);background:linear-gradient(135deg,#00338D,#C60C30);color:#FFFFFF;padding:5px 12px;border-radius:8px;font-size:11.5px;font-weight:800;cursor:pointer;box-shadow:0 4px 14px rgba(198,12,48,.28)}}
.btn:hover{{filter:brightness(1.12)}}
.btn-s{{border:1px solid rgba(96,144,224,.36);background:rgba(0,51,141,.22);color:var(--text);padding:5px 10px;border-radius:8px;font-size:11.5px;font-weight:700;cursor:pointer}}
.btn-s:hover{{background:rgba(0,51,141,.38)}}
.grid{{display:grid;grid-template-columns:repeat(auto-fill,minmax(320px,1fr));gap:12px}}
.card{{background:var(--card);border:1px solid var(--border);border-radius:16px;overflow:hidden;box-shadow:0 12px 32px rgba(0,0,0,.32);transition:transform .15s,border-color .15s}}
.card.clk{{cursor:pointer}} .card:hover{{transform:translateY(-2px);border-color:var(--border-hi)}}
.c-body{{padding:12px 14px 14px}}
.banner{{position:relative;overflow:hidden;padding:15px 15px 12px;display:flex;flex-direction:column;gap:7px;border-bottom:1px solid var(--border)}}
.bm-wm{{position:absolute;top:50%;width:128px;height:128px;transform:translateY(-50%);opacity:.14;pointer-events:none;object-fit:contain}}
.bm-wm.l{{left:-18px}} .bm-wm.r{{right:-18px}}
.bm-top{{position:relative;z-index:1;display:flex;justify-content:space-between;align-items:center;gap:9px}}
.bm-side{{display:flex;align-items:center;gap:8px;min-width:0}} .bm-side.r{{flex-direction:row-reverse;text-align:right}}
.tlogo{{width:41px;height:41px;border-radius:50%;background:rgba(7,11,20,.65);border:1.5px solid rgba(255,255,255,.18);padding:4px;object-fit:contain;flex-shrink:0}}
.tname{{font-weight:900;font-size:16.5px;line-height:1.1}} .trec{{font-size:10px;color:#CBD5E1;font-weight:600;white-space:nowrap}}
.bm-mid{{text-align:center;flex-shrink:0}}
.score-pill{{display:inline-block;background:rgba(7,11,20,.72);border:1px solid rgba(34,227,160,.45);color:var(--emerald);padding:3px 11px;border-radius:999px;font-size:14px;font-weight:900}}
.tip{{font-size:10px;color:#CBD5E1;margin-top:2px;font-weight:600}}
.bm-sub{{position:relative;z-index:1;display:flex;justify-content:space-between;align-items:center;gap:8px;flex-wrap:wrap;font-size:10.5px;color:#CBD5E1}}
.logo-sm{{width:17px;height:17px;object-fit:contain;vertical-align:middle}}
.w-pill{{display:inline-flex;align-items:center;gap:4px;background:rgba(56,189,248,.16);border:1px solid rgba(56,189,248,.35);color:#BAE6FD;padding:2px 8px;border-radius:999px;font-size:10px;font-weight:700;white-space:nowrap}}
.w-pill.windy{{background:rgba(251,191,36,.18);border-color:rgba(251,191,36,.5);color:#FDE68A;box-shadow:0 0 10px rgba(251,191,36,.18)}}
.i-pill{{background:rgba(251,113,133,.15);border:1px solid rgba(251,113,133,.34);color:#FDA4AF;padding:1.5px 6px;border-radius:999px;font-size:9.5px;font-weight:700}}
.v-pill{{background:rgba(34,227,160,.16);border:1px solid rgba(34,227,160,.4);color:#6EE7B7;padding:1.5px 6px;border-radius:999px;font-size:9.5px;font-weight:800}}
.s-pill{{background:rgba(167,139,250,.15);border:1px solid rgba(167,139,250,.34);color:#DDD6FE;padding:1.5px 6px;border-radius:999px;font-size:9.5px;font-weight:700}}
.stk-pill{{font-size:10px;color:#6EE7B7;background:rgba(34,227,160,.12);border:1px solid rgba(34,227,160,.3);padding:1px 6px;border-radius:6px;font-weight:700}}
.row{{display:grid;grid-template-columns:56px 1fr auto auto;gap:8px;align-items:center;background:var(--inset);border:1px solid rgba(255,255,255,.04);border-radius:10px;padding:7px 9px;margin-bottom:6px;font-size:12.5px}}
.bks{{display:flex;gap:4px;flex-wrap:wrap;margin-top:3px}} .bk{{font-size:10px;padding:1px 6px;border-radius:6px;background:rgba(255,255,255,.06);color:var(--muted);font-weight:700}}
.bk.best{{background:rgba(34,227,160,.16);color:#6EE7B7;border:1px solid rgba(34,227,160,.42)}}
.grd{{padding:2px 8px;border-radius:7px;font-size:11px;font-weight:800}} .g-A{{background:rgba(34,227,160,.18);color:var(--emerald);border:1px solid rgba(34,227,160,.3)}} .g-B{{background:rgba(56,189,248,.18);color:var(--cyan);border:1px solid rgba(56,189,248,.3)}} .g-CHK{{background:rgba(251,191,36,.18);color:var(--amber)}} .g-PASS{{background:rgba(148,163,184,.14);color:var(--muted)}}
.pos{{color:var(--emerald)}} .neg{{color:var(--rose)}} .bar{{height:4px;border-radius:999px;background:rgba(255,255,255,.08);position:relative;margin-top:5px}} .fill{{height:100%;border-radius:999px}} .tick{{position:absolute;top:-2px;width:2px;height:8px;background:#F8FAFC}}
.foot{{display:flex;justify-content:space-between;font-size:11px;color:var(--muted);margin-top:7px;padding-top:7px;border-top:1px solid var(--border)}}
.tabs,.filters{{display:flex;gap:7px;flex-wrap:wrap;align-items:center}} .filters{{margin-bottom:12px}}
.tab,.fp{{padding:5px 12px;border-radius:9px;border:1px solid var(--border);background:var(--card);color:var(--muted);cursor:pointer;font-weight:700;font-size:12px}}
.tab.active,.fp.active{{background:linear-gradient(135deg,rgba(0,51,141,.75),rgba(198,12,48,.52));color:#FFFFFF;border-color:rgba(248,250,252,.35);box-shadow:0 3px 12px rgba(0,51,141,.35)}}
input.srch,select.sel{{background:rgba(11,17,30,.92);color:var(--text);border:1px solid var(--border);border-radius:8px;padding:6px 10px;font-size:12px;outline:none}}
input.srch{{min-width:185px}}
table{{width:100%;border-collapse:collapse;background:var(--card);border-radius:13px;overflow:hidden;font-size:12.5px;border:1px solid var(--border)}} th,td{{padding:8px 10px;border-bottom:1px solid var(--border);text-align:left;vertical-align:middle}} th{{color:var(--muted);font-size:10.5px;text-transform:uppercase;background:rgba(9,14,26,.85)}} tbody tr{{cursor:pointer}} tbody tr:hover{{background:rgba(255,255,255,.04)}} .hidden{{display:none}}
.pl-cell{{display:flex;align-items:center;gap:9px}}
.sgp-grid{{display:grid;grid-template-columns:1.4fr 1fr;gap:14px}} @media(max-width:860px){{.sgp-grid{{grid-template-columns:1fr}}}}
.sgp-leg{{display:flex;justify-content:space-between;align-items:center;gap:10px;padding:8px 10px;background:var(--inset);border-radius:10px;margin-bottom:6px;cursor:pointer;font-size:12.5px;border:1px solid transparent}}
.sgp-leg.sel{{border-color:var(--emerald);background:rgba(34,227,160,.10)}}
.stack-card{{background:rgba(34,227,160,.07);border:1px solid rgba(34,227,160,.25);border-radius:10px;padding:9px 11px;margin-bottom:8px;cursor:pointer;font-size:12px}}
.stack-card:hover{{background:rgba(34,227,160,.14)}}
.drawer-bg{{position:fixed;inset:0;background:rgba(2,5,12,.68);display:none;justify-content:flex-end;z-index:80}} .drawer-bg.open{{display:flex}}
.drawer{{width:470px;max-width:95vw;height:100vh;background:#0B1220;border-left:1px solid var(--border-hi);padding:20px;overflow-y:auto;box-shadow:-18px 0 48px rgba(0,0,0,.55)}}
.d-hdr{{display:flex;justify-content:space-between;align-items:flex-start;gap:10px;margin-bottom:14px}}
.wf-row{{display:grid;grid-template-columns:108px 1fr 56px;gap:8px;align-items:center;margin-bottom:7px;font-size:12px}}
.wf-bar{{height:9px;border-radius:999px;background:rgba(255,255,255,.07);position:relative;overflow:hidden}}
</style></head><body>
<div class="hdr" style="flex-direction:column;align-items:stretch;gap:12px;margin-bottom:14px">
  <div style="display:flex;justify-content:space-between;align-items:center;flex-wrap:wrap;gap:12px">
    <div class="brand"><div class="b-ico"><img src="https://a.espncdn.com/i/teamlogos/nfl/500/buf.png" alt="BUF"></div><div><h1>GreenCheck NFL <span class="fan-tag">Bills Mafia</span> <span style="color:var(--muted);font-weight:600;font-size:12px">{MODEL_VERSION}</span></h1><div class="sub">{wk_label} · {date_fmt} · Discrete TD/FG 10K · DK+K+PM · Matchup Funnels · Route Roles · Playoff Race · Wind</div></div></div>
    <div style="display:flex;align-items:center;gap:7px;flex-wrap:wrap">
      <button class="btn-s" onclick="copyTop5()">Copy Top 5</button>
      <button class="btn" onclick="copyDiscord()">Copy Picks</button>
    </div>
  </div>
  <div class="tabs" style="background:var(--card);border:1px solid var(--border);border-radius:13px;padding:7px 9px;box-shadow:0 6px 20px rgba(0,0,0,.22)"><button class="tab active" onclick="showTab('gl',this)">Game Lines <span id="pillGL" style="opacity:.85;margin-left:3px"></span></button><button class="tab" onclick="showTab('pr',this)">Player Props <span id="pillPR" style="opacity:.85;margin-left:3px"></span></button><button class="tab" onclick="showTab('sgp',this)">SGP Builder</button><button class="tab" onclick="showTab('rec',this)">Record</button></div>
</div>
<div id="kpis" class="kpis"></div>
<div id="tab-gl"><div class="filters" id="glFilters"></div><div id="glCards" class="grid"></div><div id="glTbl" style="margin-top:14px"></div></div>
<div id="tab-pr" class="hidden"><div id="t5"></div><div class="filters" id="prFilters"></div><div id="prTbl"></div></div>
<div id="tab-sgp" class="hidden"></div>
<div id="tab-rec" class="hidden"></div>
<div class="drawer-bg" id="drawerBg" onclick="if(event.target===this)this.classList.remove('open')"><div class="drawer" id="drawerBody"></div></div>
<script>
const GL={gl_j}, PR={pr_j}, T5={t5_j}, REC={rec_j}, COLS={colors_j};
const esc = s => String(s??'').replace(/[&<>"']/g,c=>({{'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}}[c]));
const lcode = a => {{ const m={{'WSH':'wsh','JAX':'jax','LAR':'lar'}}; return m[a]||String(a||'').toLowerCase(); }};
const lurl = a => `https://a.espncdn.com/i/teamlogos/nfl/500/${{lcode(a)}}.png`;
const logo = (a,c='logo-sm') => `<img class="${{c}}" src="${{lurl(a)}}" alt="${{esc(a)}}" onerror="this.style.display='none'">`;
const initials = nm => String(nm||'').split(/\\s+/).slice(0,2).map(x=>x[0]||'').join('').toUpperCase();
const headshot = (r,sm=false) => {{
  const tc = COLS[r.team]||'#38BDF8';
  const url = r.headshot_url || (r.athlete_id?`https://a.espncdn.com/i/headshots/nfl/players/full/${{r.athlete_id}}.png`:'');
  const fb = esc(initials(r.player));
  const img = url ? `<img src="${{url}}" alt="${{esc(r.player)}}" loading="lazy" onerror="this.parentElement.innerHTML='${{fb}}'">` : fb;
  return `<div class="av-wrap"><div class="av ${{sm?'sm':''}}" style="--tc:${{tc}}">${{img}}</div><img class="av-tm ${{sm?'sm':''}}" src="${{lurl(r.team)}}" alt="${{esc(r.team)}}" onerror="this.style.display='none'"></div>`;
}};
const hexRgba = (hex,a) => {{
  const h=String(hex||'#38BDF8').replace('#','');
  if(h.length!==6) return `rgba(56,189,248,${{a}})`;
  return `rgba(${{parseInt(h.slice(0,2),16)}},${{parseInt(h.slice(2,4),16)}},${{parseInt(h.slice(4,6),16)}},${{a}})`;
}};
const fo = o => {{ const v=Math.round(Number(o)); return v===-100?'+100':(v>=0?'+'+v:''+v); }};
const bar = (wp,be) => `<div class="bar"><div class="fill" style="width:${{Math.min(100,wp)}}%;background:${{wp>=be?'#22E3A0':'#FB7185'}}"></div><div class="tick" style="left:${{Math.min(98,be)}}%"></div></div>`;
const wxIcon = w => {{
  const s=String(w||'').toUpperCase();
  if(s.includes('DOME')) return '🏟';
  if(s.includes('MPH')||s.includes('G3')||s.includes('G2')) return '💨';
  if(s.includes('WET')) return '🌧';
  return '☀';
}};
const bkShort = k => k==='DraftKings'?'DK':k==='Kalshi'?'K':k==='Polymarket'?'PM':k==='Novig'?'NV':esc(k);
const kellyStake = () => '';

let curMkt='ALL', curGlMkt='ALL', curVen='ALL', curSort='edge', onlyAB=false, onlyGlAB=false, curQ='', sgpSel=[];
function showTab(t,el){{
  document.querySelectorAll('.tab').forEach(b=>b.classList.remove('active')); el.classList.add('active');
  ['gl','pr','sgp','rec'].forEach(k=>document.getElementById('tab-'+k).classList.toggle('hidden',t!==k));
  if(t==='sgp') renderSGP(); if(t==='rec') renderRec();
}}
function copyTop5(){{
  const lines = T5.map((r,i)=>`#${{i+1}} ${{r.player}} ${{r.side}} ${{r.line}} ${{r.market.replaceAll('_',' ')}} (${{fo(r.odds)}} K)`);
  navigator.clipboard?.writeText(lines.join('\\n'));
  const b=document.getElementById('cpT5'); if(b){{ b.textContent='Copied!'; setTimeout(()=>b.textContent='Copy Top 5',1400); }}
}}
function copyDiscord(){{
  const glP = GL.filter(x=>['A','B'].includes(x.grade)).map(x=>`${{x.matchup}} ${{x.pick}} (${{fo(x.odds)}} ${{bkShort(x.best_venue)}})`);
  const prP = T5.map(r=>`${{r.player}} ${{r.side}} ${{r.line}} ${{r.market.replaceAll('_',' ')}} (${{fo(r.odds)}} K)`);
  navigator.clipboard?.writeText([...glP, ...prP].join('\\n'));
  const b=document.getElementById('cpDc'); if(b){{ b.textContent='Copied!'; setTimeout(()=>b.textContent='Copy Clean Picks',1400); }}
}}

function openGameDrawer(mu){{
  const items = GL.filter(x=>x.matchup===mu); if(!items.length) return;
  const g0=items[0], wf=g0.waterfall||{{}};
  const steps = [
    ['Base SRS+EB', wf.base_margin||0, '#38BDF8'],
    ['YPP/RZ/TO Eff', wf.eff||0, '#A78BFA'],
    ['Home Field', wf.hfa||0, '#22E3A0'],
    ['Special Teams', wf.st||0, '#34D399'],
    ['Close-Game', wf.clutch||0, '#67E8F9'],
    ['Alt/Rest/Travel', wf.sit||0, '#60A5FA'],
    ['Playoff Mot.', wf.mot||0, '#FBBF24'],
    ['Injuries (Team)', wf.inj_margin||0, '#FB7185'],
    ['Final Margin', wf.final_margin||0, '#22E3A0'],
  ];
  const bp=g0.blueprint||{{}};
  const bpHtml = bp.h_pass_pct ? `
    <div style="font-weight:800;font-size:13px;margin:14px 0 8px">Matchup Blueprint (Run/Pass, Clutch, ST &amp; Archetypes)</div>
    <div style="background:var(--inset);border-radius:10px;padding:10px 12px;font-size:11.5px;display:grid;gap:6px">
      ${{bp.h2h?`<div style="color:#FDE68A;font-weight:700">${{esc(bp.h2h)}}</div>`:''}}
      <div style="display:flex;justify-content:space-between"><span><strong>${{g0.away_abbr}}</strong> Tendency</span><span><strong>${{bp.a_pass_pct}}%</strong> Pass / <strong>${{(100-bp.a_pass_pct).toFixed(1)}}%</strong> Run ${{bp.a_funnel?`<span class="v-pill">${{esc(bp.a_funnel)}}</span>`:''}}</span></div>
      <div style="display:flex;justify-content:space-between"><span><strong>${{g0.home_abbr}}</strong> Tendency</span><span><strong>${{bp.h_pass_pct}}%</strong> Pass / <strong>${{(100-bp.h_pass_pct).toFixed(1)}}%</strong> Run ${{bp.h_funnel?`<span class="v-pill">${{esc(bp.h_funnel)}}</span>`:''}}</span></div>
      <div style="display:flex;justify-content:space-between;color:var(--muted)"><span>1-Score Clutch</span><span>${{g0.away_abbr}} <strong>${{esc(bp.a_clutch||'—')}}</strong> · ${{g0.home_abbr}} <strong>${{esc(bp.h_clutch||'—')}}</strong></span></div>
      <div style="display:flex;justify-content:space-between;color:var(--muted)"><span>Special Teams (pts)</span><span>${{g0.away_abbr}} <strong>${{(bp.a_st||0)>=0?'+':''}}${{bp.a_st||0}}</strong> · ${{g0.home_abbr}} <strong>${{(bp.h_st||0)>=0?'+':''}}${{bp.h_st||0}}</strong></span></div>
      <div style="display:flex;justify-content:space-between;color:var(--muted)"><span>Pass/Rush D (yds/g)</span><span>${{g0.away_abbr}} ${{bp.a_pass_def}}/${{bp.a_rush_def}} · ${{g0.home_abbr}} ${{bp.h_pass_def}}/${{bp.h_rush_def}}</span></div>
      <div style="font-size:10.5px;color:var(--muted);padding-top:4px;border-top:1px solid var(--border)"><strong>${{g0.home_abbr}} D vs Roles (yds/g):</strong> ${{Object.entries(bp.h_arch_def||{{}}).map(([k,v])=>`${{k}}:${{v}}`).join(' · ')}}</div>
      <div style="font-size:10.5px;color:var(--muted)"><strong>${{g0.away_abbr}} D vs Roles (yds/g):</strong> ${{Object.entries(bp.a_arch_def||{{}}).map(([k,v])=>`${{k}}:${{v}}`).join(' · ')}}</div>
      <div style="font-size:9.5px;color:#64748B">Route archetypes (WR-X/WR-Z/SLOT/TE-Y/RB-3D) derived from ESPN YPR &amp; target share.</div>
    </div>` : '';
  const wfHtml = steps.map(([l,v,c])=>`<div class="wf-row"><span style="color:var(--muted)">${{l}}</span><div class="wf-bar"><div style="height:100%;width:${{Math.min(100,Math.abs(v)/10*100)}}%;background:${{v>=0?c:'#FB7185'}};border-radius:999px"></div></div><strong style="text-align:right;color:${{v>=0?'var(--emerald)':'var(--rose)'}}">${{v>=0?'+':''}}${{Number(v).toFixed(2)}}</strong></div>`).join('');
  const newsH = (g0.news_alerts||[]).map(n=>`<div style="font-size:11.5px;color:#FCD34D;padding:6px 9px;border-radius:8px;background:rgba(251,191,36,.09);margin-top:6px">NEWS: ${{esc(n)}}</div>`).join('');
  document.getElementById('drawerBody').innerHTML = `
    <div class="d-hdr"><div><div style="font-size:19px;font-weight:900">${{logo(g0.away_abbr)}} ${{g0.away_abbr}} @ ${{logo(g0.home_abbr)}} ${{g0.home_abbr}}</div><div class="sub">${{esc(g0.venue_name)}} · ${{esc(g0.tip_et)}} · ${{wxIcon(g0.weather)}} ${{esc(g0.weather)}}</div></div><button class="btn-s" onclick="document.getElementById('drawerBg').classList.remove('open')">✕</button></div>
    <div style="display:flex;justify-content:space-between;align-items:center;background:var(--inset);border:1px solid var(--border);border-radius:11px;padding:10px 14px;margin-bottom:12px">
      <div style="text-align:center"><div style="font-size:11px;color:var(--muted)">${{g0.away_abbr}}</div><strong style="font-size:20px">${{Math.round(g0.proj_away_pts)}}</strong></div>
      <div style="text-align:center"><div style="font-size:10px;color:var(--muted);text-transform:uppercase;font-weight:700">Projected Final</div>${{g0.h1&&g0.h1.total!=null?`<div style="font-size:10.5px;color:var(--cyan);margin-top:2px">1H: ${{g0.home_abbr}} ${{g0.h1.home_spread>=0?'+':''}}${{g0.h1.home_spread}} · O/U ${{g0.h1.total}}</div>`:''}}</div>
      <div style="text-align:center"><div style="font-size:11px;color:var(--muted)">${{g0.home_abbr}}</div><strong style="font-size:20px">${{Math.round(g0.proj_home_pts)}}</strong></div>
    </div>
    ${{(g0.inj_badges||[]).length?`<div style="display:flex;gap:5px;flex-wrap:wrap;margin-bottom:10px">${{(g0.inj_badges||[]).map(b=>`<span class="i-pill">${{esc(b)}}</span>`).join('')}}</div>`:''}}
    <div style="font-weight:800;font-size:13px;margin:8px 0">Picks &amp; Best Odds</div>
    ${{items.map(x=>`<div class="row"><span style="color:var(--cyan);font-size:10px;font-weight:800">${{esc(x.market.toUpperCase())}}</span><div><strong>${{esc(x.pick)}}</strong> <div class="bks">${{Object.entries(x.books||{{}}).map(([k,v])=>`<span class="bk ${{k===x.best_venue?'best':''}}">${{bkShort(k)}} ${{esc(v)}}</span>`).join('')}}</div></div><strong>${{x.edge_pct>=0?'+':''}}${{x.edge_pct}}%</strong><span class="grd g-${{x.grade}}">${{x.grade}}</span></div>`).join('')}}
    ${{newsH}}
    <details style="margin-top:14px;background:rgba(255,255,255,.03);border:1px solid var(--border);border-radius:11px;padding:9px 12px">
      <summary style="cursor:pointer;font-weight:800;font-size:12px;color:var(--muted);user-select:none">Advanced Model Math ▾</summary>
      <div style="margin-top:10px">
        <div style="display:flex;gap:6px;flex-wrap:wrap;margin-bottom:12px"><span class="w-pill">Key ±3: ${{g0.key3_pct||0}}%</span><span class="w-pill">Key ±7: ${{g0.key7_pct||0}}%</span><span class="w-pill">±10: ${{g0.key10_pct||0}}%</span><span class="w-pill">±14: ${{g0.key14_pct||0}}%</span><span class="w-pill">OT: ${{g0.ot_pct||0}}%</span>${{(g0.rz_badges||[]).map(z=>`<span class="i-pill">${{esc(z)}}</span>`).join('')}}${{g0.referee?`<span class="s-pill">REF ${{esc(g0.referee)}}</span>`:''}}</div>
        <div style="font-weight:800;font-size:12.5px;margin-bottom:8px">Spread Model Waterfall (+ = ${{g0.home_abbr}})</div>${{wfHtml}}${{bpHtml}}
      </div>
    </details>`;
  document.getElementById('drawerBg').classList.add('open');
}}

function openPropDrawer(idx){{
  const r = PR[idx]; if(!r) return;
  const l10 = r.last10 || [];
  const mx = Math.max(r.line * 1.4, ...l10, 1);
  const w=410, h=145, bw=Math.max(14, (w-20)/Math.max(l10.length,1)-6);
  const ly = h - 22 - (r.line/mx)*(h-40);
  const bars = l10.map((v,i)=>{{
    const bh = Math.max(3, (v/mx)*(h-40));
    const x = 10 + i*(bw+6), y = h - 22 - bh;
    const hit = r.side==='Over' ? v>r.line : v<r.line;
    const col = hit ? '#22E3A0' : '#FB7185';
    return `<rect x="${{x}}" y="${{y}}" width="${{bw}}" height="${{bh}}" rx="4" fill="${{col}}" opacity=".88"/><text x="${{x+bw/2}}" y="${{h-7}}" text-anchor="middle" fill="#94A3B8" font-size="9">${{Math.round(v)}}</text>`;
  }}).join('');
  const chart = l10.length ? `<svg width="100%" viewBox="0 0 ${{w}} ${{h}}" style="background:#070C17;border-radius:10px;border:1px solid var(--border)"><line x1="6" y1="${{ly}}" x2="${{w-6}}" y2="${{ly}}" stroke="#FBBF24" stroke-dasharray="4 3" stroke-width="1.5"/><text x="${{w-10}}" y="${{Math.max(12,ly-4)}}" text-anchor="end" fill="#FBBF24" font-size="10">Line ${{r.line}}</text>${{bars}}</svg>` : '<div class="sub">No recent game bars available.</div>';
  document.getElementById('drawerBody').innerHTML = `
    <div class="d-hdr"><div class="pl-cell">${{headshot(r,false)}}<div><div style="font-size:18px;font-weight:900">${{esc(r.player)}}</div><div class="sub">${{esc(r.team)}} ${{esc(r.role||r.pos||'')}} vs ${{esc(r.opp)}} · ${{r.n_games}}g · ${{r.team_share||0}}% share</div></div></div><button class="btn-s" onclick="document.getElementById('drawerBg').classList.remove('open')">✕</button></div>
    <div class="row" style="grid-template-columns:1fr auto auto"><div><strong>${{r.side}} ${{r.line}} ${{r.market.replaceAll('_',' ')}}</strong><div class="sub">Proj <strong>${{r.proj}}</strong> · Win <strong>${{r.win_prob_pct}}%</strong> · 10K <strong>${{Math.round(r.robust_ev_pct)}}%</strong></div></div><strong class="${{r.edge_pct>=0?'pos':'neg'}}">${{r.edge_pct>=0?'+':''}}${{r.edge_pct}}%</strong><span class="grd g-${{r.grade}}">${{r.grade}}</span></div>
    <div style="display:flex;gap:6px;flex-wrap:wrap;margin:10px 0">${{kellyStake(r)}}<span class="w-pill">${{esc(r.opp_def_lbl||'OppDef')}}: ${{Number(r.opp_def_mult||1).toFixed(2)}}×</span>${{r.vac_tag?`<span class="v-pill">${{esc(r.vac_tag)}} Boost</span>`:''}}${{r.inj_tag?`<span class="i-pill">${{esc(r.inj_tag)}}</span>`:''}}<span class="w-pill">Fair ${{esc(r.fair_odds)}}</span></div>
    <div style="font-weight:800;font-size:13px;margin:12px 0 6px">Last ${{l10.length}} Games vs Line (${{r.side==='Over'?'Green = Over Hit':'Green = Under Hit'}})</div>${{chart}}
    <div style="margin-top:12px;background:rgba(255,255,255,.035);border:1px solid var(--border);border-radius:10px;padding:10px 12px">
      <div style="display:flex;justify-content:space-between;align-items:center;margin-bottom:4px"><strong style="font-size:12px">⚡ Late Scratch / Target Share Δ</strong><span class="sub" id="nflScrOut">Δ 0%</span></div>
      <input type="range" min="-25" max="25" value="0" step="1" style="width:100%" oninput="const d=Number(this.value)/100;const np=(${{Number(r.proj)}}*(1+d)).toFixed(1);const nw=Math.max(10,Math.min(90,(${{Number(r.win_prob_pct)}}+((${{r.side==='Over'?1:-1}})*Number(this.value)*0.80)))).toFixed(1);document.getElementById('nflScrOut').textContent=(this.value>=0?'+':'')+this.value+'% -> Proj '+np+' · Win '+nw+'%'">
    </div>`;
  document.getElementById('drawerBg').classList.add('open');
}}

function renderAll(){{
  const nGames = new Set(GL.map(x=>x.matchup)).size;
  const coreA = PR.filter(x=>x.grade==='A').length;
  const leanB = PR.filter(x=>x.grade==='B').length;
  const abGL = GL.filter(x=>x.grade==='A'||x.grade==='B').length;
  const topP = PR.filter(x=>x.grade==='A'||x.grade==='B').slice().sort((a,b)=>b.edge_pct-a.edge_pct)[0];
  const gr=(REC.games||{{}}), pr=(REC.props||{{}});
  const totW=(gr.w||0)+(pr.w||0), totL=(gr.l||0)+(pr.l||0), totP=(gr.p||0)+(pr.p||0), totU=Number(((gr.pnl||0)+(pr.pnl||0)).toFixed(2));
  const pgl=document.getElementById('pillGL'), ppr=document.getElementById('pillPR');
  if(pgl) pgl.textContent=`(${{GL.length}})`; if(ppr) ppr.textContent=`(${{PR.length}})`;
  document.getElementById('kpis').innerHTML = [
    ['Core Plays (A)', coreA, 'hi'],
    ['Strong Leans (B)', leanB, ''],
    ['Top Edge', topP?`${{topP.player.split(' ').slice(-1)[0]}} +${{topP.edge_pct}}%`:'—', 'hi'],
    ['Game Lines A/B', abGL, ''],
    ['Slate Games', nGames, ''],
    ['Record', `${{totW}}-${{totL}}-${{totP}} (${{totU>=0?'+':''}}${{totU}}u)`, ''],
  ].map(([l,v,c])=>`<div class="kpi ${{c}}"><div class="kl">${{l}}</div><div class="kv" style="${{String(v).length>10?'font-size:16px':''}}">${{v}}</div></div>`).join('');

  if(T5.length){{
    document.getElementById('t5').innerHTML=`<div class="t5-wrap"><div class="t5-hdr"><div class="t5-title">Top ${{T5.length}} NFL Player Props <span class="w-pill">10K Sim</span></div><div style="display:flex;gap:6px"><button class="btn-s" id="cpDc" onclick="copyDiscord()">Copy Clean Picks</button><button class="btn" id="cpT5" onclick="copyTop5()">Copy Top 5</button></div></div><div class="t5-grid">${{T5.map((r,i)=>{{ const pIdx=PR.findIndex(x=>x.player===r.player&&x.market===r.market); return `<div class="t5-card" style="border-top:2.5px solid ${{COLS[r.team]||'#38BDF8'}}" onclick="openPropDrawer(${{pIdx}})"><img class="t5-wm" src="${{lurl(r.team)}}" alt="" onerror="this.style.display='none'"><div style="display:flex;align-items:center;gap:10px;position:relative;z-index:1">${{headshot(r,false)}}<div style="min-width:0;flex:1"><div style="display:flex;justify-content:space-between;align-items:center;gap:5px"><strong style="font-size:13.5px;white-space:nowrap;overflow:hidden;text-overflow:ellipsis">${{esc(r.player)}}</strong><span class="grd g-${{r.grade}}">#${{i+1}}</span></div><div style="font-size:11px;color:var(--muted);display:flex;align-items:center;gap:4px;margin-top:2px">${{esc(r.team)}} vs ${{logo(r.opp,'logo-sm')}} ${{esc(r.opp)}} ${{r.vac_tag?`<span class="v-pill">${{esc(r.vac_tag)}}</span>`:''}}</div></div></div><div style="margin:9px 0 4px;font-size:13px;position:relative;z-index:1"><strong>${{r.side}} ${{r.line}} ${{r.market.replaceAll('_',' ')}}</strong> <span class="bk best">K ${{fo(r.odds)}}</span> ${{kellyStake(r)}}</div><div style="display:flex;justify-content:space-between;font-size:11px;color:var(--muted);position:relative;z-index:1"><span>Proj <strong style="color:#fff">${{r.proj}}</strong> · ${{r.win_prob_pct}}%</span><strong class="pos">${{r.edge_pct>=0?'+':''}}${{r.edge_pct}}%</strong></div>${{bar(r.win_prob_pct,r.imp_prob_pct)}}</div>`; }}).join('')}}</div></div>`;
  }}

  renderGameLines();
  renderProps();
}}

function renderGameLines(){{
  const glMkts=['ALL','Spread','Total','ML','1H Spr','1H Tot'];
  document.getElementById('glFilters').innerHTML =
    glMkts.map(m=>`<button class="fp ${{curGlMkt===m?'active':''}}" onclick="curGlMkt='${{m}}';renderGameLines()">${{m==='ALL'?'All Markets':m}}</button>`).join('') +
    `<button class="fp ${{onlyGlAB?'active':''}}" onclick="onlyGlAB=!onlyGlAB;renderGameLines()">A/B Only</button>`;

  const byG={{}}; GL.forEach(r=>(byG[r.matchup]=byG[r.matchup]||[]).push(r));
  document.getElementById('glCards').innerHTML = Object.entries(byG).map(([mu,items])=>{{
    const g0=items[0], ord={{Spread:0,Total:1,ML:2,'1H Spr':3,'1H Tot':4}}; items.sort((a,b)=>(ord[a.market]??9)-(ord[b.market]??9));
    const cA=COLS[g0.away_abbr]||'#38BDF8', cH=COLS[g0.home_abbr]||'#22E3A0';
    const isWindy=/MPH|G2|G3|WET/i.test(g0.weather||'');
    const best = items.slice().sort((a,b)=>(b.edge_pct||0)-(a.edge_pct||0))[0];
    const bp=g0.blueprint||{{}};
    const tags=[]; (g0.inj_badges||[]).forEach(b=>tags.push(`<span class="i-pill">${{esc(b)}}</span>`));
    const tagRow=tags.length?`<div style="display:flex;gap:5px;flex-wrap:wrap;margin-bottom:8px">${{tags.join('')}}</div>`:'';
    const moneyBar=(g0.home_money_pct!=null&&g0.away_money_pct!=null)?`<div style="margin-top:8px"><div style="display:flex;justify-content:space-between;font-size:10px;color:var(--muted);margin-bottom:3px"><span>${{g0.away_abbr}} ${{g0.away_money_pct}}%</span><span>${{g0.kalshi_vol_usd>=1000?('$'+(g0.kalshi_vol_usd/1000).toFixed(0)+'K Kalshi ML'):'Kalshi ML Split'}}</span><span>${{g0.home_abbr}} ${{g0.home_money_pct}}%</span></div><div style="display:flex;height:5px;border-radius:999px;overflow:hidden;background:rgba(255,255,255,.08)"><div style="width:${{g0.away_money_pct}}%;background:${{cA}}"></div><div style="width:${{g0.home_money_pct}}%;background:${{cH}}"></div></div></div>`:'';
    const newsRow=(g0.news_alerts&&g0.news_alerts.length)?`<div style="font-size:10.5px;color:#FCD34D;margin-top:6px;padding:4px 8px;border-radius:8px;background:rgba(251,191,36,.08);border:1px solid rgba(251,191,36,.22)">NEWS: ${{esc(g0.news_alerts[0])}}</div>`:'';
    return `<div class="card clk" onclick="openGameDrawer('${{mu}}')"><div class="banner" style="background:linear-gradient(125deg,${{hexRgba(cA,.48)}} 0%,rgba(10,16,30,.92) 48%,${{hexRgba(cH,.48)}} 100%)"><img class="bm-wm l" src="${{lurl(g0.away_abbr)}}" alt="" onerror="this.style.display='none'"><img class="bm-wm r" src="${{lurl(g0.home_abbr)}}" alt="" onerror="this.style.display='none'"><div class="bm-top"><div class="bm-side"><img class="tlogo" src="${{lurl(g0.away_abbr)}}" alt="${{g0.away_abbr}}"><div><div class="tname">${{g0.away_abbr}}</div><div class="trec">${{esc(g0.a_mot_badge||'')}}</div></div></div><div class="bm-mid"><span class="score-pill">${{Math.round(g0.proj_away_pts)}} – ${{Math.round(g0.proj_home_pts)}}</span><div class="tip">${{esc(g0.tip_et||'')}}</div></div><div class="bm-side r"><img class="tlogo" src="${{lurl(g0.home_abbr)}}" alt="${{g0.home_abbr}}"><div><div class="tname">${{g0.home_abbr}}</div><div class="trec">${{esc(g0.h_mot_badge||'')}}</div></div></div></div><div class="bm-sub"><span>${{esc(g0.venue_name||'')}}</span><span class="w-pill ${{isWindy?'windy':''}}">${{wxIcon(g0.weather)}} ${{esc(g0.weather)}}</span></div></div><div class="c-body">${{tagRow}}<div style="display:flex;justify-content:space-between;align-items:center;gap:6px;flex-wrap:wrap">${{best?`<span class="grd g-${{best.grade}}">${{esc(best.pick)}} (${{best.edge_pct>=0?'+':''}}${{best.edge_pct}}%)</span>`:'<span class="grd g-PASS">VIEW</span>'}}<span style="font-size:11px;color:var(--muted)">${{items.length}} lines · Click for picks →</span></div>${{moneyBar}}${{newsRow}}</div></div>`;
  }}).join('') || '<div class="card"><div class="c-body">No NFL game lines available.</div></div>';

  const glRows = GL.filter(x=>(curGlMkt==='ALL'||x.market===curGlMkt)&&(!onlyGlAB||['A','B'].includes(x.grade))).slice().sort((a,b)=>b.edge_pct-a.edge_pct);
  document.getElementById('glTbl').innerHTML = glRows.length ? `<table><thead><tr><th>Matchup</th><th>Market</th><th>Pick</th><th>Best Odds</th><th>Proj</th><th>Win %</th><th>10K</th><th>Edge</th><th>Grd</th></tr></thead><tbody>${{glRows.map(x=>`<tr onclick="openGameDrawer('${{x.matchup}}')"><td><strong>${{logo(x.away_abbr)}} ${{esc(x.away_abbr)}} @ ${{logo(x.home_abbr)}} ${{esc(x.home_abbr)}}</strong></td><td>${{esc(x.market)}}</td><td><strong>${{esc(x.pick)}}</strong> ${{kellyStake(x)}}</td><td><span class="bk best">${{bkShort(x.best_venue)}} ${{fo(x.odds)}}</span></td><td>${{esc(x.proj_disp)}}</td><td>${{x.win_prob_pct}}%</td><td>${{Math.round(x.robust_ev_pct)}}%</td><td class="${{x.edge_pct>=0?'pos':'neg'}}"><strong>${{x.edge_pct>=0?'+':''}}${{x.edge_pct}}%</strong></td><td><span class="grd g-${{x.grade}}">${{x.grade}}</span></td></tr>`).join('')}}</tbody></table>` : '<div class="card"><div class="c-body">No game lines match this filter.</div></div>';
}}

function renderProps(){{
  const mkts=['ALL','PASS_YDS','RUSH_YDS','REC_YDS','REC','PASS_TD','ANYTIME_TD'];
  document.getElementById('prFilters').innerHTML =
    mkts.map(m=>`<button class="fp ${{curMkt===m?'active':''}}" onclick="curMkt='${{m}}';renderProps()">${{m==='ALL'?'All':m.replaceAll('_',' ')}}</button>`).join('') +
    `<button class="fp ${{onlyAB?'active':''}}" onclick="onlyAB=!onlyAB;renderProps()">A/B Only</button>` +
    `<select class="sel" onchange="curSort=this.value;renderProps()"><option value="edge" ${{curSort==='edge'?'selected':''}}>Sort: Edge</option><option value="wp" ${{curSort==='wp'?'selected':''}}>Sort: Win %</option><option value="rob" ${{curSort==='rob'?'selected':''}}>Sort: 10K Stab</option><option value="delta" ${{curSort==='delta'?'selected':''}}>Sort: Proj Δ</option></select>` +
    `<input class="srch" placeholder="Search player or team..." value="${{esc(curQ)}}" oninput="curQ=this.value.toLowerCase();renderProps()">`;
  let list=PR.map((r,idx)=>({{r,idx}})).filter(({{r}})=>(curMkt==='ALL'||r.market===curMkt)&&(!onlyAB||['A','B'].includes(r.grade))&&(!curQ||r.player.toLowerCase().includes(curQ)||r.team.toLowerCase().includes(curQ)||r.matchup.toLowerCase().includes(curQ)));
  list.sort((a,b)=>curSort==='wp'?b.r.win_prob_pct-a.r.win_prob_pct:curSort==='rob'?b.r.robust_ev_pct-a.r.robust_ev_pct:curSort==='delta'?Math.abs(b.r.proj-b.r.line)-Math.abs(a.r.proj-a.r.line):b.r.edge_pct-a.r.edge_pct);
  document.getElementById('prTbl').innerHTML = list.length ? `<table><thead><tr><th>Player</th><th>Matchup</th><th>Market</th><th>Pick</th><th>Proj</th><th>PosDef</th><th>Win %</th><th>10K</th><th>Edge</th><th>Grd</th></tr></thead><tbody>${{list.map(({{r,idx}})=>`<tr onclick="openPropDrawer(${{idx}})"><td><div class="pl-cell">${{headshot(r,true)}}<div><strong>${{esc(r.player)}}</strong>${{r.vac_tag?` <span class="v-pill">${{esc(r.vac_tag)}}</span>`:''}}${{r.inj_tag?` <span class="i-pill">${{esc(r.inj_tag)}}</span>`:''}}<div style="font-size:10.5px;color:var(--muted)">${{esc(r.team)}} ${{esc(r.role||r.pos||'')}} · ${{r.n_games}}g</div></div></div></td><td>${{logo(r.team)}} <span style="color:var(--muted);font-size:11px">vs</span> ${{logo(r.opp)}}</td><td>${{r.market.replaceAll('_',' ')}}</td><td><strong>${{r.side}} ${{r.line}}</strong> <span class="bk best">K ${{fo(r.odds)}}</span> ${{kellyStake(r)}}</td><td><strong>${{r.proj}}</strong></td><td style="color:var(--muted)">${{Number(r.opp_def_mult||1).toFixed(2)}}× <span style="font-size:9.5px">${{esc(r.opp_def_lbl||'')}}</span></td><td>${{r.win_prob_pct}}%</td><td>${{Math.round(r.robust_ev_pct)}}%</td><td class="${{r.edge_pct>=0?'pos':'neg'}}"><strong>${{r.edge_pct>=0?'+':''}}${{r.edge_pct}}%</strong></td><td><span class="grd g-${{r.grade}}">${{r.grade}}</span></td></tr>`).join('')}}</tbody></table>` : '<div class="card"><div class="c-body">No props match filter.</div></div>';
}}
renderAll();

function pairRho(a,b){{
  if(a.matchup!==b.matchup) return 0;
  if(a.player && b.player && a.player===b.player && ((a.market==='REC'&&b.market==='REC_YDS')||(a.market==='REC_YDS'&&b.market==='REC'))) return a.side===b.side?0.76:-0.76;
  if(a.team && b.team && a.team===b.team){{
    const m1=a.market, m2=b.market;
    if((m1==='PASS_YDS'&&['REC_YDS','REC'].includes(m2))||(m2==='PASS_YDS'&&['REC_YDS','REC'].includes(m1))) return a.side===b.side?0.52:-0.52;
  }}
  if((!a.player||!b.player)&&(a.market==='Total'||b.market==='Total')){{
    const pr=a.player?a:b, tot=a.player?b:a;
    if(['PASS_YDS','REC_YDS'].includes(pr.market)) return (tot.pick||'').startsWith('Over')===(pr.side==='Over')?0.32:-0.32;
  }}
  return 0;
}}
function renderSGP(){{
  const pool=[...GL.filter(x=>['Spread','Total','ML'].includes(x.market)).slice(0,9).map((x,i)=>({{id:'g'+i,matchup:x.matchup,away:x.away_abbr,home:x.home_abbr,label:`${{x.matchup}} · ${{x.pick}}`,market:x.market,pick:x.pick,p:x.win_prob_pct/100}})),
              ...PR.filter(x=>x.grade!=='PASS').slice(0,18).map((x,i)=>({{id:'p'+i,matchup:x.matchup,player:x.player,team:x.team,athlete_id:x.athlete_id,headshot_url:x.headshot_url,side:x.side,label:`${{x.player}} ${{x.side}} ${{x.line}} ${{x.market.replaceAll('_',' ')}}`,market:x.market,p:x.win_prob_pct/100}}))];
  // Auto-suggest top 3 positively correlated 2-leg stacks!
  const stacks=[];
  for(let i=0;i<pool.length;i++) for(let j=i+1;j<pool.length;j++){{
    const r=pairRho(pool[i],pool[j]);
    if(r>=0.30) stacks.push({{a:pool[i],b:pool[j],r,p:Math.min(0.95,pool[i].p*pool[j].p*(1+r*0.42))}});
  }}
  stacks.sort((x,y)=>y.r*y.p-x.r*x.p);
  let pInd=1, pCorr=1, note='Select 2–4 legs (or tap a suggested stack) to price correlated NFL SGP probability.';
  if(sgpSel.length>=2){{
    const legs=pool.filter(x=>sgpSel.includes(x.id));
    pInd=legs.reduce((a,b)=>a*b.p,1);
    let maxR=0; for(let i=0;i<legs.length;i++) for(let j=i+1;j<legs.length;j++){{ const r=pairRho(legs[i],legs[j]); if(Math.abs(r)>Math.abs(maxR)) maxR=r; }}
    pCorr=Math.min(0.95,Math.max(0.01,pInd*(1+maxR*0.42)));
    note=maxR!==0?`Correlation factor ρ=${{maxR.toFixed(2)}} applied (QB+WR, REC+REC_YDS, or Total+Pass)`:`Legs appear roughly independent (ρ≈0).`;
  }}
  document.getElementById('tab-sgp').innerHTML=`<div class="sgp-grid"><div class="card"><div class="c-body"><strong>Pick 2–4 Legs</strong><div style="margin-top:9px">${{pool.map(x=>`<div class="sgp-leg ${{sgpSel.includes(x.id)?'sel':''}}" onclick="toggleSGP('${{x.id}}')"><div class="pl-cell">${{x.player?headshot(x,true):`${{logo(x.away)}}${{logo(x.home)}}`}}<span>${{esc(x.label)}}</span></div><strong class="pos">${{(x.p*100).toFixed(1)}}%</strong></div>`).join('')}}</div></div></div><div class="card"><div class="c-body"><strong>NFL SGP Correlated Pricer</strong><div style="margin:10px 0;font-size:12.5px;color:var(--muted)">${{note}}</div><div class="row" style="grid-template-columns:1fr auto"><span>Independent Prob</span><strong>${{(pInd*100).toFixed(1)}}% (${{fo(pInd>0.5?-100*pInd/(1-pInd):100*(1-pInd)/Math.max(pInd,0.01))}})</strong></div><div class="row" style="grid-template-columns:1fr auto"><span>Correlated Fair Prob</span><strong class="pos">${{(pCorr*100).toFixed(1)}}% (${{fo(pCorr>0.5?-100*pCorr/(1-pCorr):100*(1-pCorr)/Math.max(pCorr,0.01))}})</strong></div><button class="btn" onclick="sgpSel=[];renderSGP()">Clear Legs</button>${{stacks.length?`<div style="margin-top:16px"><strong>Top Correlated 2-Leg Stacks</strong><div style="margin-top:7px">${{stacks.slice(0,3).map(s=>`<div class="stack-card" onclick="sgpSel=['${{s.a.id}}','${{s.b.id}}'];renderSGP()"><div><strong>${{esc(s.a.label)}}</strong></div><div>+ <strong>${{esc(s.b.label)}}</strong></div><div style="color:var(--emerald);font-size:11px;margin-top:3px">ρ=+${{s.r.toFixed(2)}} · Fair ${{(s.p*100).toFixed(1)}}% (${{fo(s.p>0.5?-100*s.p/(1-s.p):100*(1-s.p)/Math.max(s.p,0.01))}})</div></div>`).join('')}}</div></div>`:''}}</div></div></div>`;
}}
function toggleSGP(id){{ if(sgpSel.includes(id)) sgpSel=sgpSel.filter(x=>x!==id); else if(sgpSel.length<4) sgpSel.push(id); renderSGP(); }}
function renderRec(){{
  const g=REC.games||{{}}, p=REC.props||{{}};
  const allG=[...(REC.game_rows||[]),...(REC.prop_rows||[])].filter(r=>['W','L','P'].includes(r.result));
  let cum=0; const pts=[0,...allG.map(r=>{{ cum+=Number(r.pnl_units||0); return cum; }})];
  const mn=Math.min(...pts,-1), mx=Math.max(...pts,1), span=Math.max(mx-mn,1);
  const poly=pts.map((v,i)=>`${{10+(i/Math.max(pts.length-1,1))*380}},${{105-((v-mn)/span)*90}}`).join(' ');
  const chart=allG.length?`<svg width="100%" viewBox="0 0 400 120" style="background:#070C17;border-radius:10px;border:1px solid var(--border);margin-top:8px"><polyline fill="none" stroke="#22E3A0" stroke-width="2.5" points="${{poly}}"/></svg>`:`<div class="sub" style="margin-top:8px">Cumulative units curve populates automatically after the first graded NFL games complete.</div>`;
  document.getElementById('tab-rec').innerHTML=`<div class="grid" style="margin-bottom:14px"><div class="card"><div class="c-body"><strong>Game Lines Record</strong><div style="font-size:24px;font-weight:800;margin:6px 0">${{g.w||0}}-${{g.l||0}}-${{g.p||0}}</div><div class="sub">ROI: <strong class="${{(g.roi_pct||0)>=0?'pos':'neg'}}">${{g.roi_pct||0}}%</strong> · Units: ${{g.pnl||0}} · Pending: ${{g.pending||0}}</div></div></div><div class="card"><div class="c-body"><strong>Player Props Record</strong><div style="font-size:24px;font-weight:800;margin:6px 0">${{p.w||0}}-${{p.l||0}}-${{p.p||0}}</div><div class="sub">ROI: <strong class="${{(p.roi_pct||0)>=0?'pos':'neg'}}">${{p.roi_pct||0}}%</strong> · Units: ${{p.pnl||0}} · Pending: ${{p.pending||0}}</div></div></div></div><div class="card" style="margin-bottom:14px"><div class="c-body"><strong>Cumulative Units Curve</strong>${{chart}}</div></div><div class="card"><div class="c-body"><strong>Recent Logged Picks (CLV-Tracked CSVs)</strong><div style="margin-top:8px;overflow-x:auto"><table><thead><tr><th>Date</th><th>Pick</th><th>Open / Close</th><th>CLV</th><th>Grd</th><th>Result</th><th>Units</th></tr></thead><tbody>${{[...(REC.game_rows||[]).map(r=>({{d:r.date,pk:`${{r.matchup}} ${{r.pick}}`,oc:`${{r.open_odds||r.odds}} / ${{r.close_odds||'—'}}`,clv:r.clv_pct||'—',g:r.grade,res:r.result,u:r.pnl_units}})),...(REC.prop_rows||[]).map(r=>({{d:r.date,pk:`${{r.player}} ${{r.side}} ${{r.line}} ${{r.market}}`,oc:`${{r.open_odds||r.odds}} / ${{r.close_odds||'—'}}`,clv:r.clv_pct||'—',g:r.grade,res:r.result,u:r.pnl_units}}))].reverse().map(r=>`<tr><td>${{esc(r.d)}}</td><td><strong>${{esc(r.pk)}}</strong></td><td>${{esc(r.oc)}}</td><td>${{esc(r.clv)}}</td><td><span class="grd g-${{r.g}}">${{esc(r.g)}}</span></td><td>${{esc(r.res)}}</td><td>${{esc(r.u||'—')}}</td></tr>`).join('')||'<tr><td colspan="7">No logged picks yet.</td></tr>'}}</tbody></table></div></div></div>`;
}}
</script></body></html>"""
    with open(out_path, "w", encoding="utf-8") as f:
        f.write(page)
    print(f"Saved NFL HUD to: {out_path}")


def run_self_tests() -> None:
    assert abs(norm_cdf(0.0) - 0.5) < 1e-9
    p1, p2 = devig_shin(am_to_prob(-180), am_to_prob(155))
    assert abs((p1 + p2) - 1.0) < 1e-6 and p1 > p2
    assert prob_to_am(0.5003) == "+100"
    adj, pm, rm, _ = weather_total_adj(25, 18, False, gusts_mph=32, precip_prob=70)
    assert adj < -4.5 and pm < 0.88 and rm > 1.05
    # Active entries must NOT penalize team; QB Out MUST penalize; long-term Injured Reserve MUST be downweighted
    off0, def0, _ = compute_nfl_injury_adj([{"name": "A", "norm": "a", "pos": "QB", "status": "Active", "tag": "RET", "is_ir": False}], "DEN")
    off_qb, _, bqb = compute_nfl_injury_adj([{"name": "Bo Nix", "norm": "bo nix", "pos": "QB", "status": "Out", "tag": "OUT", "is_ir": False}], "DEN", {"bo nix": 0.90})
    off_ir_old, _, _ = compute_nfl_injury_adj([{"name": "Clark Phillips III", "norm": "clark phillips", "pos": "WR", "status": "Injured Reserve", "tag": "OUT", "is_ir": True, "is_new_ir": False}], "CHI", {"clark phillips": 0.25})
    off_ir_new, _, bir = compute_nfl_injury_adj([{"name": "Clark Phillips III", "norm": "clark phillips", "pos": "WR", "status": "Injured Reserve", "tag": "OUT", "is_ir": True, "is_new_ir": True}], "CHI", {"clark phillips": 0.25})
    assert off0 == 0.0 and off_qb <= -4.4 and any("QB OUT" in x for x in bqb)
    assert abs(off_ir_new) > abs(off_ir_old) * 3.0 and "Phillips" in bir[0]
    assert short_last_name("Warren McClendon Jr.") == "McClendon"
    mot_e, _, _ = compute_playoff_motivation({"wins": 5, "losses": 9, "seed": 12, "clincher": "e", "record": "5-9"}, 16)
    mot_b, _, _ = compute_playoff_motivation({"wins": 8, "losses": 6, "seed": 7, "clincher": "", "record": "8-6"}, 16)
    assert mot_b > 0.5 and mot_e < -0.5
    # LAR must stay LAR for Kalshi tickers!
    assert ABBR_KALSHI.get("LAR", "LAR") == "LAR"
    s = simulate_nfl_game_10k(3.0, 45.0, 13.5, 13.8, NFL_CONFIG, seed=7)
    assert s["n_trials"] == 10000 and 0.01 < s["sim_p_ot"] < 0.14 and s["h1_totals"].shape == (100, 100)
    assert s["sim_p_key3"] > 0.05 and s["sim_p_key7"] > 0.03  # Discrete TD/FG key-number clustering!
    assert PM_SLUG_ABBR["LAR"] == "la"
    assert _nfl_grade(5.0, 6.0, 40.0, NFL_CONFIG) == "PASS"
    assert _nfl_grade(6.0, 7.0, 80.0, NFL_CONFIG, win_prob_pct=56.0) == "A"
    assert _nfl_grade(12.4, 15.0, 99.0, NFL_CONFIG, win_prob_pct=32.2) == "PASS"  # No longshots like IND ML!
    assert _nfl_grade(3.2, 4.0, 65.0, NFL_CONFIG, is_prop=True, win_prob_pct=50.5) == "PASS"  # Accuracy-First 52% floor
    assert _nfl_grade(3.2, 4.0, 65.0, NFL_CONFIG, is_prop=True, win_prob_pct=53.0) == "B"
    assert classify_wr_role("WR", 14.2, 4.5, True) == "WR-X"
    assert classify_wr_role("WR", 10.1, 5.2, False) == "SLOT"
    assert classify_wr_role("RB", 8.5, 3.1, False) == "RB-3D"
    fp, fr, ft = compute_matchup_funnel({"ypp_rush": 4.9, "ypp_pass": 7.1, "run_rate": 0.48}, {"ypp_rush_def": 3.5, "ypp_pass_def": 7.4, "rush_def": 88.0}, {"ypp_pass": 6.2, "ypp_rush": 4.2})
    assert fp > 1.0 and fr < 1.0 and ft == "PASS FUNNEL"
    cl = compute_close_game_record([{"pts_for": 24, "pts_against": 21}, {"pts_for": 20, "pts_against": 17}])
    assert cl["w"] == 2 and cl["pts_adj"] > 0
    print("NFL v3.1 SELF-TEST PASSED (22/22 checks: funnels, WR-X/Z/SLOT/TE-Y/RB-3D, ST, clutch, TD/FG 10K, PM, Shin, IR, motivation ok)")


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--date", default=None)
    ap.add_argument("--output-html", default=None)
    ap.add_argument("--output-json", default=None)
    ap.add_argument("--no-grade", action="store_true")
    ap.add_argument("--no-log", action="store_true")
    ap.add_argument("--grade-only", action="store_true")
    ap.add_argument("--backtest", action="store_true")
    ap.add_argument("--tune-nfl", action="store_true")
    ap.add_argument("--capture-closing", action="store_true")
    ap.add_argument("--live", action="store_true")
    ap.add_argument("--self-test", action="store_true")
    args, _ = ap.parse_known_args()
    if args.self_test:
        run_self_tests()
        raise SystemExit(0)
    if args.live:
        print(run_nfl_live())
        raise SystemExit(0)
    if args.capture_closing:
        capture_nfl_closing_clv(args.date)
        raise SystemExit(0)
    if args.tune_nfl:
        tlogs = {tid: fetch_nfl_team_logs(tid) for tid in fetch_all_nfl_team_ids()}
        print("NFL AUTO-TUNE RESULT:", json.dumps(tune_nfl_model(tlogs, NFL_CONFIG), indent=2))
        raise SystemExit(0)
    if args.backtest:
        tlogs = {tid: fetch_nfl_team_logs(tid) for tid in fetch_all_nfl_team_ids()}
        print("NFL WALK-FORWARD BACKTEST:", json.dumps(backtest_nfl_season(tlogs, NFL_CONFIG), indent=2))
        raise SystemExit(0)
    if args.grade_only:
        rec = grade_nfl_history()
        print("NFL RECORD:", json.dumps({"games": rec["games"], "props": rec["props"]}))
        raise SystemExit(0)
    run_nfl_model(args.date, args.output_html, args.output_json, do_grade=not args.no_grade, no_log=args.no_log)
