"""Unified High-Consistency Sniper Gate for NBA, NFL, and NHL Player Props.

Computes for every prop across all 3 sports:
  - consistency_score (0-100): hit-rate stability + outcome tightness + median/mean alignment
  - l10_hit_pct / l10_hit_cnt / l10_n: exact hit rate on the recommended side & line
  - uncertainty_flags: auto-detected trap scenarios (FRESH INJURY, BLOWOUT, DTD/Q, CHK QUOTE, LOW SAMPLE)
  - market_health: HOT / NEUTRAL / PAUSED from real graded CSV history (only once n >= 20)
  - is_sniper (bool): strict "no toss-up" lock gate
  - sniper_reason (str): concise 1-line summary
"""
from __future__ import annotations

import csv
import json
import math
import re
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

import numpy as np

ROOT = Path(__file__).resolve().parent
CAL_PARAMS_PATH = ROOT / "cache" / "calibration_params.json"

LOCK_MIN_ODDS = -155.0
LOCK_MAX_ODDS = 125.0
MAX_SINGLE_BOOK_EDGE = 12.0
MAX_MULTI_BOOK_EDGE = 15.0

HISTORY_FILES = {
    "NBA": "history.csv",
    "NFL": "nfl_history.csv",
    "NHL": "nhl_history.csv",
    "CBB": "cbb_history.csv",
}

GAME_HISTORY_FILES = {
    "NBA": "game_history.csv",
    "NFL": "nfl_game_history.csv",
    "NHL": "nhl_game_history.csv",
    "CBB": "cbb_game_history.csv",
}


def _load_cal_params() -> Dict[str, Any]:
    if not CAL_PARAMS_PATH.exists():
        return {}
    try:
        return json.loads(CAL_PARAMS_PATH.read_text(encoding="utf-8"))
    except Exception:
        return {}


def _apply_cal_prob(wp_pct: float, sport: str, side: str, is_game: bool, cal_map: Dict[str, Any]) -> float:
    sp = sport.upper()
    sd = str(side or "").upper()
    key = f"{sp}_GAME" if is_game else (f"{sp}_PROP_{sd}" if sd in ("OVER", "UNDER") else f"{sp}_PROP")
    ent = cal_map.get(key) or cal_map.get(f"{sp}_{'GAME' if is_game else 'PROP'}") or {}
    if not ent.get("active"):
        return round(float(wp_pct), 1)
    p = _clip(float(wp_pct) / 100.0, 1e-4, 1.0 - 1e-4)
    a, b = float(ent.get("a", 1.0)), float(ent.get("b", 0.0))
    z = _clip(a * math.log(p / (1.0 - p)) + b, -12.0, 12.0)
    return round(100.0 / (1.0 + math.exp(-z)), 1)


def _health_from_rows(rows: List[Tuple[int, float]]) -> Tuple[str, float, float, int]:
    """Early Wilson/Bayesian-aware market health so collapsing markets quarantine BEFORE n=20."""
    n = len(rows)
    if n == 0:
        return "NEUTRAL", 0.0, 0.0, 0
    wr = 100.0 * sum(w for w, _ in rows) / n
    roi = 100.0 * sum(u for _, u in rows) / n
    # Early quarantine guards (prevents NBA_PRA 1-7 / -77.2% or NHL_SOG 3-5 / -29.9% from leaking!)
    if (n >= 6 and wr <= 25.0) or (n >= 8 and roi <= -20.0) or (n >= 12 and roi <= -10.0) or (n >= 20 and roi <= -6.0):
        health = "PAUSED"
    elif n >= 30 and roi >= 4.0 and wr >= 53.0:
        health = "HOT"
    else:
        health = "NEUTRAL"
    return health, round(roi, 1), round(wr, 1), n


def _row_pnl(r: Dict[str, str], is_win: bool) -> float:
    for col in ("pnl_1u", "pnl_units"):
        raw = str(r.get(col) or "").strip()
        if raw and raw not in ("-", "—", "None", "nan"):
            try:
                return float(raw)
            except ValueError:
                pass
    try:
        odds = float(str(r.get("odds") or r.get("price") or "-110").replace("+", ""))
    except ValueError:
        odds = -110.0
    if is_win:
        return (odds / 100.0) if odds > 0 else (100.0 / max(abs(odds), 1.0))
    return -1.0


def _clip(v: float, lo: float, hi: float) -> float:
    return max(lo, min(hi, float(v)))


def _norm_market(mkt: Any) -> str:
    return re.sub(r"[^A-Z0-9]+", "_", str(mkt or "").upper()).strip("_")


def load_market_roi_stats(sport: str) -> Dict[str, Tuple[str, float, float, int]]:
    """Read real graded CSV rows per (sport, market) using exact logged PnL & early quarantine."""
    fn = HISTORY_FILES.get(sport.upper())
    if not fn:
        return {}
    p = ROOT / fn
    if not p.exists():
        return {}
    buckets: Dict[str, List[Tuple[int, float]]] = {}
    try:
        with p.open("r", encoding="utf-8", errors="ignore", newline="") as f:
            for r in csv.DictReader(f):
                out = str(r.get("outcome") or r.get("result") or "").strip().upper()
                if out not in ("WIN", "LOSS", "W", "L"):
                    continue
                mkt = _norm_market(r.get("market"))
                if not mkt:
                    continue
                is_w = out in ("WIN", "W")
                buckets.setdefault(mkt, []).append((1 if is_w else 0, _row_pnl(r, is_w)))
    except Exception:
        return {}
    out = {mkt: _health_from_rows(rows) for mkt, rows in buckets.items()}
    return out


def min_cushion_for(sport: str, market: str) -> float:
    sp = sport.upper()
    mk = _norm_market(market)
    if sp == "NBA":
        if mk in ("PTS", "PRA", "PR", "PA"):
            return 1.5
        if mk in ("RA", "REB", "AST"):
            return 0.7
        if mk == "3PM":
            return 0.45
        return 0.35
    if sp == "NHL":
        if mk == "SOG":
            return 0.35
        if mk == "TOI":
            return 0.80
        if mk == "SAVES":
            return 1.25
        return 0.30
    # NFL
    if mk in ("PASS_YDS",):
        return 12.0
    if mk in ("RUSH_YDS", "REC_YDS"):
        return 5.5
    if mk in ("REC", "PASS_TD", "ANYTIME_TD"):
        return 0.45
    return 1.0


def compute_consistency_score(
    vals: List[float],
    line: float,
    side: str,
    sport: str,
    proj: float,
    alpha: Optional[float] = None,
) -> Tuple[int, float, int, int, float]:
    """Return (consistency_0_100, hit_rate_pct, hit_cnt, n_eval, cv)."""
    clean = [float(v) for v in (vals or []) if v is not None and math.isfinite(float(v))]
    if not clean:
        return 45, 50.0, 0, 0, 0.50

    sd_up = str(side or "OVER").upper()
    non_push = [v for v in clean if abs(v - line) > 1e-6]
    hits = [v for v in non_push if (v > line if sd_up == "OVER" else v < line)]
    n_eval = len(non_push)
    hit_cnt = len(hits)
    hit_rate = (100.0 * hit_cnt / n_eval) if n_eval > 0 else 50.0

    arr = np.asarray(clean, dtype=float)
    mu = float(np.mean(arr))
    med = float(np.median(arr))
    std = float(np.std(arr, ddof=1)) if len(arr) >= 2 else max(abs(mu) * 0.40, 0.5)
    cv = std / max(abs(mu), 0.75)

    # 1) Hit-rate stability (0-40 pts)
    p_hit = _clip(hit_rate / 100.0, 0.0, 1.0)
    # Mild shrinkage toward 0.50 when sample is small (< 8 games)
    p_hit_s = (n_eval * p_hit + 3.0 * 0.50) / (n_eval + 3.0)
    pts_hit = 40.0 * _clip((p_hit_s - 0.30) / 0.55, 0.0, 1.0)

    # 2) Tightness / low volatility (0-35 pts)
    # Low CV (e.g. <= 0.30) scores near 35; boom-or-bust CV (>= 0.90) scores near 0
    cv_pts = 35.0 * _clip((0.95 - cv) / 0.65, 0.0, 1.0)
    if sport.upper() == "NHL" and alpha is not None and math.isfinite(float(alpha)):
        a_pts = 35.0 * _clip((0.14 - float(alpha)) / 0.12, 0.0, 1.0)
        pts_vol = 0.55 * cv_pts + 0.45 * a_pts
    else:
        pts_vol = cv_pts

    # 3) Median & Mean agreement on the picked side (0-25 pts)
    med_ok = (med > line) if sd_up == "OVER" else (med < line)
    mean_ok = (proj > line) if sd_up == "OVER" else (proj < line)
    gap_ratio = abs(med - mu) / max(std, 0.5)
    align_base = (15.0 if med_ok else 3.0) + (6.0 if mean_ok else 0.0)
    pts_align = _clip(align_base + 4.0 * _clip(1.0 - gap_ratio, 0.0, 1.0), 0.0, 25.0)

    score = int(round(_clip(pts_hit + pts_vol + pts_align, 0.0, 100.0)))
    return score, round(hit_rate, 1), hit_cnt, n_eval, round(cv, 2)


def detect_uncertainty_flags(raw: Dict[str, Any], sport: str, n_eval: int) -> List[str]:
    flags: List[str] = []
    sp = sport.upper()
    grade = str(raw.get("grade") or "").upper()
    if grade == "CHK":
        flags.append("CHK QUOTE")

    # Low sample check
    n_gp = raw.get("n_szn") if sp == "NBA" else (raw.get("n_games") if sp == "NFL" else n_eval)
    if n_gp is not None:
        try:
            if int(n_gp) < (4 if sp == "NFL" else 5):
                flags.append("LOW SAMPLE")
        except (ValueError, TypeError):
            pass

    if sp == "NBA":
        # Fresh star-out shock: big ON/OFF dollar/point swing on tiny sample (0, 1, or 2 games!)
        onoff_note = str(raw.get("onoff_note") or "")
        m_off = re.search(r"\((\d+)\)", onoff_note)
        n_off = int(m_off.group(1)) if m_off else 99
        wf = {x.get("label"): float(x.get("val") or 0.0) for x in (raw.get("waterfall") or []) if isinstance(x, dict)}
        onoff_pts = abs(float(wf.get("Teammate On/Off", 0.0)))
        if n_off <= 2 and onoff_pts >= 0.8:
            flags.append("FRESH INJURY")
        elif n_off <= 2 and str(raw.get("side") or "").upper() == "UNDER" and float(wf.get("Teammate On/Off", 0.0)) >= 0.4:
            flags.append("ROLE SHIFT")
        # Heavy blowout spread risk
        spr = raw.get("spread")
        try:
            if spr is not None and abs(float(spr)) >= 9.5:
                flags.append("BLOWOUT")
        except (ValueError, TypeError):
            pass
        inj_st = str(raw.get("inj_status") or "").lower()
        if any(k in inj_st for k in ("questionable", "doubtful", "day-to-day", "gtd")):
            flags.append("DTD/Q")

    elif sp == "NFL":
        itag = str(raw.get("inj_tag") or "").upper()
        if itag in ("Q", "LIM", "RET", "D", "OUT"):
            flags.append("DTD/Q")
        # Parlay-safety guard: flag ROLE SHIFT when star teammates are freshly OUT (esp. UNDER picks!)
        v_pct = float(raw.get("vac_boost_pct") or 0.0)
        v_tag = str(raw.get("vac_tag") or "")
        sd_up = str(raw.get("side") or "").upper()
        if sd_up == "UNDER" and (v_pct >= 8.0 or v_tag in ("+TGT", "+CAR")):
            flags.append("ROLE SHIFT")
        elif v_pct >= 18.0:
            flags.append("ROLE SHIFT")

    elif sp == "NHL":
        cn = str(raw.get("caution_note") or "")
        if "DTD" in cn.upper() or "QUESTIONABLE" in cn.upper():
            flags.append("DTD/Q")
        if "VERIFY STRIKE" in cn.upper():
            flags.append("CHK QUOTE")
        src = str(raw.get("source") or "")
        sd_up = str(raw.get("side") or "").upper()
        if sd_up == "UNDER" and ("+VAC" in src or "BUMP +" in src):
            flags.append("ROLE SHIFT")

    return flags


def build_deep_research(
    p: Dict[str, Any],
    vals: List[float],
    sport: str,
    line: float,
    proj: float,
    side: str,
    cons: int,
    h_cnt: int,
    n_eval: int,
    hr_pct: float,
    cv: float,
    flags: List[str],
    m_health: str,
    m_roi: float,
    m_n: int,
) -> Dict[str, Any]:
    """Build a concise, real data-backed research dossier for any prop."""
    sp = sport.upper()
    clean = [float(v) for v in (vals or []) if v is not None and math.isfinite(float(v))]
    sd_up = str(side or "OVER").upper()
    if clean:
        arr = np.asarray(clean, dtype=float)
        med = round(float(np.median(arr)), 1)
        p_lo = round(float(np.percentile(arr, 15)), 1)
        p_hi = round(float(np.percentile(arr, 85)), 1)
        l5 = clean[-5:] if sp != "NBA" else clean[-5:]
        l5_hits = sum(1 for v in l5 if (v > line if sd_up == "OVER" else v < line))
        l5_txt = f"{l5_hits}/{len(l5)}"
        trend = "HOT" if (len(l5) >= 3 and l5_hits / len(l5) >= 0.75) else ("COOLING" if (len(l5) >= 3 and l5_hits / len(l5) <= 0.35) else "STEADY")
    else:
        med, p_lo, p_hi, l5_txt, trend = proj, proj, proj, "—", "UNKNOWN"

    cush = (proj - line) if sd_up == "OVER" else (line - proj)
    wp = float(p.get("win_prob_pct") or 0.0)
    edge = float(p.get("edge_pct") or 0.0)
    checks: List[Dict[str, str]] = [
        {"k": "L10 / L5 Hit Rate", "v": f"{h_cnt}/{n_eval} ({hr_pct:.0f}%) · L5 {l5_txt} ({trend})"},
        {"k": "Median / Floor–Ceil", "v": f"Med {med} · Range {p_lo}–{p_hi} (CV {cv:.2f})"},
        {"k": "Cushion & Prob", "v": f"{cush:+.2f} vs line · {wp:.1f}% win · {edge:+.1f}% edge"},
    ]

    # Sport-specific matchup & context line
    if sp == "NBA":
        mt = f"{p.get('rest') or 'Normal rest'} · Blowout risk {p.get('blowout_risk_pct',0)}%"
        if p.get("onoff_note"):
            mt += f" · On/Off {p.get('onoff_note')}"
        checks.append({"k": "Matchup / Role", "v": mt})
    elif sp == "NFL":
        mt = f"Share {p.get('team_share',0)}% · {p.get('opp_def_lbl') or 'Def'} {p.get('opp_def_mult',1.0)}x"
        if p.get("vac_tag"):
            mt += f" · {p.get('vac_tag')} (+{p.get('vac_boost_pct',0)}%)"
        checks.append({"k": "Matchup / Usage", "v": mt})
        v_names = p.get("vac_out_names") or []
        if v_names:
            checks.append({"k": "Key Teammates Out", "v": ", ".join(str(n) for n in v_names[:4])})
    else:
        det = p.get("detail") if isinstance(p.get("detail"), dict) else {}
        mt = f"Opp blk {det.get('opp_blk','—')} · Trail {det.get('trail_push','—')} · {p.get('source') or '—'}"
        checks.append({"k": "Matchup / Ice", "v": mt})

    # Market track record line
    if m_n >= 10:
        checks.append({"k": "Market Track Record", "v": f"{m_health} ({m_roi:+.1f}% ROI over {m_n} graded)"})

    # Main risk note (honest, never hype!)
    if flags:
        risk = "Flags: " + ", ".join(flags)
    elif trend == "COOLING":
        risk = f"Recent L5 cooled ({l5_txt}) — verify role/lineup news before playing."
    elif cv >= 0.60:
        risk = f"Higher swing variance (CV {cv:.2f}) — avoid over-sizing."
    elif sd_up == "OVER" and p_lo < line:
        risk = f"Low-end games dip to {p_lo} (below {line:g}); relies on steady volume."
    elif sd_up == "UNDER" and p_hi > line:
        risk = f"Upside spikes reach {p_hi} (above {line:g}); watch overtime/garbage time."
    else:
        risk = "Low red flags — strong alignment across model, median, and recent form."

    # 100-point Conviction Score combining win%, edge, consistency, L5 trend, and cushion
    conv = (
        0.35 * _clip((wp - 50.0) / 22.0 * 100.0, 0.0, 100.0)
        + 0.30 * float(cons)
        + 0.20 * _clip((edge - 1.0) / 14.0 * 100.0, 0.0, 100.0)
        + 0.15 * (85.0 if trend == "HOT" else (55.0 if trend == "STEADY" else 20.0))
    )
    if flags:
        conv -= 22.0 * len(flags)
    if m_health == "PAUSED":
        conv -= 35.0
    elif m_health == "HOT":
        conv += 6.0
    conviction_score = int(round(_clip(conv, 0.0, 100.0)))

    return {
        "conviction_score": conviction_score,
        "trend": trend,
        "l5_txt": l5_txt,
        "median": med,
        "floor": p_lo,
        "ceiling": p_hi,
        "risk": risk,
        "checks": checks,
    }


def annotate_props_with_sniper(props: List[Dict[str, Any]], sport: str, max_locks_per_sport: int = 5) -> Dict[str, Any]:
    """Enrich every prop dict in-place with strict Accuracy-First Lock Gate, calibration & paper quarantine."""
    sp = sport.upper()
    roi_map = load_market_roi_stats(sp)
    cal_map = _load_cal_params()
    # Stricter "fewer picks, calibrated hit rate, zero toss-ups" gates!
    wp_floor = 61.0 if sp == "NHL" else 58.0
    edge_floor = 4.0
    cons_floor = 64
    hit_floor = 60.0
    candidates: List[Dict[str, Any]] = []

    for p in props:
        vals = p.get("l10_vals") if sp == "NBA" else p.get("last10")
        line = float(p.get("line") or 0.0)
        proj = float(p.get("proj") or 0.0)
        side = str(p.get("side") or "OVER").upper()
        market = str(p.get("market") or "")
        if sp == "NBA" and _norm_market(market) in ("DD", "TD"):
            p["is_sniper"] = False
            p["sniper_reason"] = "DISABLED MARKET (DD/TD)"
            p["uncertainty_flags"] = ["DISABLED"]
            continue
        alpha = None
        if sp == "NHL" and isinstance(p.get("detail"), dict):
            alpha = p["detail"].get("alpha")

        cons, hr_pct, h_cnt, n_eval, cv = compute_consistency_score(
            vals or [], line, side, sp, proj, alpha=alpha
        )
        flags = detect_uncertainty_flags(p, sp, n_eval)
        m_key = _norm_market(market)
        m_health, m_roi, m_wr, m_n = roi_map.get(m_key, ("NEUTRAL", 0.0, 0.0, 0))

        # Calibrated win probability — avoid double-Platt calibration when model already applied Platt!
        wp_raw = float(p.get("win_prob_pct") or 0.0)
        _pool_wp = p.get("pooled_win_prob")
        if _pool_wp in (None, "", "-"):
            _pool_wp = p.get("pooled_win_prob_pct")
        if _pool_wp not in (None, "", "-"):
            try:
                _pf = float(_pool_wp)
                _pf_pct = _pf * 100.0 if _pf <= 1.0 else _pf
                wp = _apply_cal_prob(_pf_pct, sp, side, is_game=False, cal_map=cal_map)
            except (ValueError, TypeError):
                wp = round(wp_raw, 1)
        else:
            wp = _apply_cal_prob(wp_raw, sp, side, is_game=False, cal_map=cal_map)
        edge = float(p.get("edge_pct") or 0.0)
        grade = str(p.get("grade") or "PASS").upper()
        cushion = (proj - line) if side == "OVER" else (line - proj)
        req_cush = min_cushion_for(sp, market)

        # Price/odds guard (-155 to +125 for Accuracy Locks)
        try:
            odds_v = float(str(p.get("odds") if p.get("odds") is not None else p.get("price") or -110).replace("+", ""))
        except ValueError:
            odds_v = -110.0
        books_d = p.get("books") if isinstance(p.get("books"), dict) else {}
        alt_d = p.get("alt_odds") if isinstance(p.get("alt_odds"), dict) else {}
        _all_bks = {str(k).strip().lower() for k in books_d.keys()}
        for _ak, _av in alt_d.items():
            # Only count an alt_odds book as agreeing when its line matches this prop's line (prevents cross-line FD inflation!)
            if isinstance(_av, dict) and _av.get("line") is not None:
                try:
                    if abs(float(_av["line"]) - float(line)) > 1e-6:
                        continue
                except (TypeError, ValueError):
                    continue
            _all_bks.add(str(_ak).strip().lower())
        for _vk in (p.get("book"), p.get("venue")):
            if _vk and str(_vk).strip():
                _all_bks.add(str(_vk).strip().lower())
        n_books = len(_all_bks)
        edge_cap = MAX_MULTI_BOOK_EDGE if n_books >= 2 else MAX_SINGLE_BOOK_EDGE

        if abs(edge) >= edge_cap and "OUTLIER EDGE" not in flags:
            flags.append("OUTLIER EDGE")
        if odds_v > LOCK_MAX_ODDS and "LONGSHOT" not in flags:
            flags.append("LONGSHOT")

        # Trap-Line Auto-Pass: large model-vs-market gap with NO confirmed injury/vacancy/role trigger
        imp_pct = float(p.get("imp_prob_pct") or 52.4)
        has_news_trigger = bool(
            float(p.get("vac_boost_pct") or 0.0) >= 6.0
            or str(p.get("vac_tag") or "").strip()
            or "ROLE UP" in str(p.get("source") or "").upper()
            or "ROLE DN" in str(p.get("source") or "").upper()
            or "ROLE UP" in str(p.get("flag") or "").upper()
            or "ROLE DN" in str(p.get("flag") or "").upper()
            or str(p.get("inj_status") or "").strip()
        )
        is_trap_line = (wp_raw - imp_pct) >= 9.0 and not has_news_trigger and n_books < 2
        if is_trap_line and "TRAP LINE" not in flags:
            flags.append("TRAP LINE")

        # No-Chase worst acceptable American price (keeps >= +4.0% calibrated edge, max 25c worse than entry, never in (-99, +99)!)
        def _am_imp(o: float) -> float:
            return (abs(o) / (abs(o) + 100.0)) if o < 0 else (100.0 / (o + 100.0))

        def _shift_worse_am(o: float, cents: int = 25) -> int:
            iv = int(round(o))
            if iv < 0:
                return iv - cents
            nv = iv - cents
            return nv if nv >= 100 else (-100 - (100 - nv))

        p_req = _clip((wp / 100.0) - 0.04, 0.05, 0.90)
        nc_odds = int(round(-100.0 * p_req / (1.0 - p_req))) if p_req >= 0.50 else int(round(100.0 * (1.0 - p_req) / p_req))
        if -100 <= nc_odds < 100:
            nc_odds = -101 if p_req >= 0.50 else 100
        floor_nc = _shift_worse_am(odds_v, 25)
        # Keep the LESS juiced (lower implied probability) of the two bounds? Wait: worst acceptable = tighter cap!
        if _am_imp(nc_odds) > _am_imp(floor_nc):
            nc_odds = floor_nc
        no_chase_str = f"+{nc_odds}" if nc_odds > 0 else f"{nc_odds}"

        dossier = build_deep_research(
            p, vals or [], sp, line, proj, side, cons, h_cnt, n_eval, hr_pct, cv, flags, m_health, m_roi, m_n
        )

        reasons: List[str] = []
        if not (math.isfinite(wp) and math.isfinite(edge) and math.isfinite(odds_v) and math.isfinite(cushion)):
            reasons.append("NON-FINITE NUM")
        if m_health == "PAUSED":
            reasons.append(f"MKT PAUSED ({m_roi:+.1f}%, n={m_n})")
        if grade != "A":
            reasons.append(f"GRADE {grade}" + (" (LEAN)" if grade == "B" else ""))
        if wp < wp_floor:
            reasons.append(f"CAL WIN<{wp_floor:.0f}% ({wp:.1f}%)")
        if edge < edge_floor:
            reasons.append(f"EDGE<{edge_floor:.0f}%")
        if abs(edge) >= edge_cap:
            reasons.append(f"OUTLIER>{edge_cap:.0f}%")
        if not (LOCK_MIN_ODDS <= odds_v <= LOCK_MAX_ODDS):
            reasons.append(f"ODDS {odds_v:+.0f}")
        if cushion < req_cush:
            reasons.append("TIGHT LINE")
        if cons < cons_floor:
            reasons.append(f"VOLATILE ({cons})")
        if n_eval >= 4 and hr_pct < hit_floor:
            reasons.append(f"L10 {h_cnt}/{n_eval}")
        if dossier["trend"] == "COOLING":
            reasons.append(f"COOLING L5 ({dossier['l5_txt']})")
        if flags:
            reasons.extend(flags)

        # Bucket classification: LOCK (set in Stage 2) / LEAN / VALUE_EV / PAPER / SKIP
        if m_health == "PAUSED":
            pick_bucket = "PAPER"
        elif odds_v > LOCK_MAX_ODDS and grade in ("A", "B") and edge >= 4.0:
            pick_bucket = "VALUE_EV"
        elif (
            grade in ("A", "B")
            and wp >= 53.0
            and edge >= 3.0
            and abs(edge) < edge_cap
            and LOCK_MIN_ODDS <= odds_v <= LOCK_MAX_ODDS
            and not is_trap_line
            and not any(f in flags for f in ("CHK QUOTE", "OUTLIER EDGE", "FRESH INJURY"))
        ):
            pick_bucket = "LEAN"
        else:
            pick_bucket = "SKIP"

        p["cal_win_prob_pct"] = wp
        p["no_chase_odds"] = no_chase_str
        p["trap_line"] = is_trap_line
        p["n_books_agree"] = n_books
        p["consistency_score"] = cons
        p["conviction_score"] = int(round(_clip(dossier["conviction_score"] - (6 if n_books < 2 else 0) - (10 if is_trap_line else 0), 0.0, 100.0)))
        p["l10_hit_pct"] = hr_pct
        p["l10_hit_cnt"] = h_cnt
        p["l10_eval_n"] = n_eval
        p["prop_cv"] = cv
        p["uncertainty_flags"] = flags
        p["market_health"] = m_health
        p["market_roi_pct"] = m_roi
        p["market_graded_n"] = m_n
        p["research"] = dossier
        p["is_sniper"] = False
        p["pick_bucket"] = pick_bucket

        if len(reasons) == 0:
            candidates.append(p)
        else:
            p["sniper_reason"] = ("LEAN: " if pick_bucket == "LEAN" else "SKIP: ") + ", ".join(reasons[:2])

    # Stage 2: Condense & diversify — 1 best prop per player, max 2 per game; allow 0 locks ("NO PLAY")!
    candidates.sort(key=lambda x: (int(x.get("n_books_agree") or 0) < 2, -int(x.get("conviction_score") or 0), -float(x.get("cal_win_prob_pct") or 0), -float(x.get("edge_pct") or 0)))
    used_players: set = set()
    game_counts: Dict[str, int] = {}
    sniper_cnt = 0
    for p in candidates:
        pk = re.sub(r"[^a-z0-9]+", "", str(p.get("player") or "").lower())
        _mu_raw = re.sub(r"\bVS\b", " ", str(p.get("matchup") or "").upper())
        _mu_toks = sorted(t for t in re.findall(r"[A-Z]{2,4}", _mu_raw) if t)
        mu = "-".join(_mu_toks[:2]) if len(_mu_toks) >= 2 else str(p.get("matchup") or "").strip().upper()
        if sniper_cnt >= max_locks_per_sport:
            p["sniper_reason"] = f"CUT: Top-{max_locks_per_sport} cap"
            continue
        if pk in used_players:
            p["sniper_reason"] = "CUT: 1 pick/player cap"
            continue
        if mu and game_counts.get(mu, 0) >= 2:
            p["sniper_reason"] = "CUT: Max 2/game cap"
            continue
        used_players.add(pk)
        if mu:
            game_counts[mu] = game_counts.get(mu, 0) + 1
        p["is_sniper"] = True
        p["pick_bucket"] = "LOCK"
        sniper_cnt += 1
        n_ev = int(p.get("l10_eval_n") or 0)
        h_c = int(p.get("l10_hit_cnt") or 0)
        p["sniper_reason"] = (
            f"A+ PICK · Cal {p['cal_win_prob_pct']:.1f}% · Conv {p['conviction_score']} · L10 {h_c}/{n_ev}"
            if n_ev > 0 else f"A+ PICK · Cal {p['cal_win_prob_pct']:.1f}% · Conv {p['conviction_score']}"
        )

    return {
        "total": len(props),
        "candidates": len(candidates),
        "snipers": sniper_cnt,
        "no_play": sniper_cnt == 0,
        "markets_paused": [k for k, v in roi_map.items() if v[0] == "PAUSED"],
    }


def load_game_market_roi_stats(sport: str) -> Dict[str, Tuple[str, float, float, int]]:
    """Read real graded game-line CSV rows per (sport, market) using exact logged PnL & early quarantine."""
    fn = GAME_HISTORY_FILES.get(sport.upper())
    if not fn:
        return {}
    p = ROOT / fn
    if not p.exists():
        return {}
    buckets: Dict[str, List[Tuple[int, float]]] = {}
    try:
        with p.open("r", encoding="utf-8", errors="ignore", newline="") as f:
            for r in csv.DictReader(f):
                out = str(r.get("outcome") or r.get("result") or "").strip().upper()
                if out not in ("WIN", "LOSS", "W", "L"):
                    continue
                mkt = _norm_market(r.get("market"))
                if not mkt:
                    continue
                is_w = out in ("WIN", "W")
                buckets.setdefault(mkt, []).append((1 if is_w else 0, _row_pnl(r, is_w)))
    except Exception:
        return {}
    out = {mkt: _health_from_rows(rows) for mkt, rows in buckets.items()}
    if sport.upper() == "CBB":
        mh_p = ROOT / "cache" / "cbb" / "market_health.json"
        if mh_p.exists():
            try:
                mh = json.loads(mh_p.read_text(encoding="utf-8"))
                for mk, st in mh.items():
                    if st in ("PAUSED", "AUTO-PAUSED"):
                        k = _norm_market(mk)
                        old = out.get(k, ("NEUTRAL", 0.0, 0.0, 0))
                        out[k] = ("PAUSED", old[1], old[2], old[3])
            except Exception:
                pass
    return out


def annotate_game_lines_with_sniper(
    game_lines: List[Dict[str, Any]],
    sport: str,
    max_locks_per_sport: int = 4,
) -> Dict[str, Any]:
    """Apply strict Accuracy-First LOCK gate (Grade A only, 57%+ wp, 5%+ edge, 1/game) & LEAN bucket to Game Lines."""
    sp = sport.upper()
    roi_map = load_game_market_roi_stats(sp)
    cal_map = _load_cal_params()
    wp_floor = 57.0
    edge_floor = 5.0
    candidates: List[Dict[str, Any]] = []

    for g in game_lines:
        grade = str(g.get("grade") or "PASS").upper()
        wp_raw = float(g.get("win_prob_pct") or 0.0)
        raw_unpooled = g.get("raw_win_prob_pct")
        imp_v = float(g.get("imp_prob_pct") or 50.0)
        wp = _apply_cal_prob(wp_raw, sp, "", is_game=True, cal_map=cal_map)
        edge = float(g.get("liq_adj_edge_pct") if g.get("liq_adj_edge_pct") is not None else (g.get("edge_pct") or 0.0))
        is_stale_q = bool(g.get("stale_quote"))
        is_trap_flag = bool(g.get("trap_line"))
        m_key = _norm_market(g.get("market"))
        m_health, m_roi, _m_wr, m_n = roi_map.get(m_key, ("NEUTRAL", 0.0, 0.0, 0))
        try:
            odds_v = float(str(g.get("odds") or -110).replace("+", ""))
        except ValueError:
            odds_v = -110.0

        # Distinct sportsbooks quoting this line (strip _H/_A suffixes so Novig_H/Novig_A counts as 1 book)
        _b_keys = {re.sub(r"_[HA]$", "", str(bk), flags=re.I).strip().lower() for bk in (g.get("books") or {}).keys()}
        n_gl_books = len([k for k in _b_keys if k])

        # Unexplained raw-model vs market disagreement guard (prevents stale/blind rating gaps from becoming LOCKs!)
        raw_gap_pp = abs(float(raw_unpooled) - imp_v) if (raw_unpooled is not None and str(raw_unpooled) != "") else 0.0
        is_raw_gap = raw_gap_pp >= 18.0

        # Extreme college blowout spread guard (garbage-time variance on >=25pt spreads is too noisy for LOCK!)
        _ln_raw = g.get("line_num")
        try:
            _abs_ln = abs(float(_ln_raw)) if _ln_raw is not None else 0.0
        except (ValueError, TypeError):
            _abs_ln = 0.0
        is_extreme_blowout = (sp == "CBB" and "SPREAD" in m_key and _abs_ln >= 25.0)

        conv = (
            0.48 * _clip((wp - 48.0) / 18.0 * 100.0, 0.0, 100.0)
            + 0.42 * _clip((edge - 1.0) / 10.0 * 100.0, 0.0, 100.0)
            + (10.0 if grade == "A" else (4.0 if grade == "B" else 0.0))
        )
        if m_health == "PAUSED":
            conv -= 35.0
        elif m_health == "HOT":
            conv += 6.0
        if is_raw_gap or is_trap_flag:
            conv -= 14.0
        if is_stale_q:
            conv -= 14.0
        if is_extreme_blowout:
            conv -= 8.0
        if n_gl_books < 2:
            conv -= 6.0
        g["cal_win_prob_pct"] = wp
        g["gl_conviction"] = int(round(_clip(conv, 0.0, 100.0)))
        g["n_books_agree"] = n_gl_books
        g["market_health"] = m_health
        g["market_roi_pct"] = m_roi
        g["market_graded_n"] = m_n
        g["is_gl_sniper"] = False
        if m_health == "PAUSED":
            g["pick_bucket"] = "PAPER"
        elif (
            grade in ("A", "B")
            and not (sp == "NHL" and grade == "B")
            and not is_stale_q
            and not is_trap_flag
            and not is_raw_gap
            and not is_extreme_blowout
            and wp >= 54.0
            and edge >= 3.5
            and abs(edge) < 12.0
            and LOCK_MIN_ODDS <= odds_v <= LOCK_MAX_ODDS
        ):
            g["pick_bucket"] = "LEAN"
        else:
            g["pick_bucket"] = "SKIP"

        reasons: List[str] = []
        if sp == "NHL" and grade == "B":
            reasons.append("NHL B-GRADE PAUSED")
        elif grade != "A":
            reasons.append(f"GRADE {grade}" + (" (LEAN)" if grade == "B" else ""))
        if wp < wp_floor:
            reasons.append(f"CAL WIN<{wp_floor:.0f}% ({wp:.1f}%)")
        if edge < edge_floor:
            reasons.append(f"EDGE<{edge_floor:.0f}%")
        if abs(edge) >= 12.0:
            reasons.append("OUTLIER EDGE")
        if is_stale_q:
            reasons.append("STALE QUOTE")
        if is_raw_gap or is_trap_flag:
            reasons.append(f"MODEL/MKT GAP ({raw_gap_pp:.0f}pp)")
        if is_extreme_blowout:
            reasons.append(f"EXTREME SPREAD ({_abs_ln:g})")
        if n_gl_books < 2:
            reasons.append("SINGLE BOOK")
        if not (LOCK_MIN_ODDS <= odds_v <= LOCK_MAX_ODDS):
            reasons.append(f"ODDS {odds_v:+.0f}")
        if m_health == "PAUSED":
            reasons.append(f"MKT PAUSED ({m_roi:+.1f}%)")

        if not reasons:
            candidates.append(g)
        else:
            g["gl_sniper_reason"] = ("LEAN: " if g["pick_bucket"] == "LEAN" else "SKIP: ") + ", ".join(reasons[:2])

    candidates.sort(key=lambda x: (-int(x.get("gl_conviction") or 0), -float(x.get("cal_win_prob_pct") or 0), -float(x.get("edge_pct") or 0)))
    game_counts: Dict[str, int] = {}
    locked = 0
    for g in candidates:
        _mu_raw = re.sub(r"\bVS\b", " ", str(g.get("matchup") or "").upper())
        _mu_toks = sorted(t for t in re.findall(r"[A-Z]{2,4}", _mu_raw) if t)
        mu = "-".join(_mu_toks[:2]) if len(_mu_toks) >= 2 else str(g.get("matchup") or "").strip().upper()
        if locked >= max_locks_per_sport:
            g["gl_sniper_reason"] = f"CUT: Top-{max_locks_per_sport} cap"
            continue
        if mu and game_counts.get(mu, 0) >= 1:
            g["gl_sniper_reason"] = "LEAN: 1 A+/game cap"
            g["pick_bucket"] = "LEAN"
            continue
        if mu:
            game_counts[mu] = game_counts.get(mu, 0) + 1
        g["is_gl_sniper"] = True
        g["pick_bucket"] = "LOCK"
        g["gl_sniper_reason"] = f"A+ GAME · Cal {g['cal_win_prob_pct']:.1f}% · Conv {g['gl_conviction']}"
        locked += 1

    return {
        "total": len(game_lines),
        "candidates": len(candidates),
        "snipers": locked,
        "no_play": locked == 0,
        "markets_paused": [k for k, v in roi_map.items() if v[0] == "PAUSED"],
    }


if __name__ == "__main__":
    import json
    _nba_cands = sorted(ROOT.glob("reports/20??-??-??.json"))
    _nba_rel = str(_nba_cands[-1].relative_to(ROOT)) if _nba_cands else "reports/2026-12-28.json"
    for sp, fn in (("NBA", _nba_rel), ("NFL", "reports/nfl_latest.json"), ("NHL", "reports/nhl_latest.json"), ("CBB", "reports/cbb_latest.json")):
        fp = ROOT / fn
        if not fp.exists():
            continue
        data = json.loads(fp.read_text(encoding="utf-8-sig"))
        summ = annotate_props_with_sniper(data.get("props") or [], sp)
        gsumm = annotate_game_lines_with_sniper(data.get("game_lines") or [], sp)
        print(f"[{sp}] PROPS: total={summ['total']} qual={summ['candidates']} locks={summ['snipers']} paused={summ['markets_paused']} | GAMES: total={gsumm['total']} qual={gsumm['candidates']} locks={gsumm['snipers']} paused={gsumm['markets_paused']}")
        for p in sorted(data.get("props") or [], key=lambda x: (not x.get("is_sniper"), -x.get("conviction_score", 0)))[:6]:
            tag = "LOCK  " if p.get("is_sniper") else "SKIP  "
            r = p.get("research") or {}
            print(f"  {tag} | Conv {p.get('conviction_score',0):2d} | {p.get('player',''):20s} | {p.get('market',''):7s} {str(p.get('side','')).upper():5s} {p.get('line')} | win={p.get('win_prob_pct'):.1f}% edge={p.get('edge_pct'):+.1f}% | L10={p.get('l10_hit_cnt')}/{p.get('l10_eval_n')} L5={r.get('l5_txt')} ({r.get('trend')}) | {p.get('sniper_reason')}")
