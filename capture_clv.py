"""Unified Closing Line Value (CLV) Snapshotter for NBA, NFL, NHL & CBB (0 Odds API credits).

Updates `close_odds` / `closing_odds` and `clv_pct` / `clv_pp` on PENDING rows across:
  - history.csv & game_history.csv (NBA)
  - nfl_history.csv & nfl_game_history.csv (NFL)
  - nhl_history.csv & nhl_game_history.csv (NHL)
  - cbb_history.csv & cbb_game_history.csv (CBB)

Uses the latest model JSON snapshots (which pull free Kalshi/Polymarket quotes) and
optionally triggers each model's `--capture-closing` flag when `--live` is passed.
"""
from __future__ import annotations

import argparse
import csv
import glob
import json
import re
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

ROOT = Path(__file__).resolve().parent
REPORTS = ROOT / "reports"


def _norm_name(s: Any) -> str:
    return re.sub(r"[^a-z0-9]", "", str(s or "").lower())


def _norm_mkt(s: Any) -> str:
    return re.sub(r"[^A-Z0-9]+", "_", str(s or "").upper()).strip("_")


def _am_to_prob(odds: Any) -> Optional[float]:
    try:
        v = float(str(odds).replace("+", "").strip())
    except Exception:
        return None
    if v == 0:
        return None
    if v > 0:
        return 100.0 / (v + 100.0)
    return abs(v) / (abs(v) + 100.0)


def _fmt_am(odds: Any) -> str:
    try:
        v = int(round(float(str(odds).replace("+", "").strip())))
        return f"+{v}" if v > 0 else f"{v}"
    except Exception:
        return ""


def _latest_nba_json() -> Optional[Path]:
    cands = sorted(glob.glob(str(REPORTS / "20??-??-??.json")))
    return Path(cands[-1]) if cands else None


def _compute_clv_pp(open_odds: Any, close_odds: Any) -> Optional[float]:
    """Positive CLV means the bet got a better price than the closing line (in percentage points)."""
    p_open = _am_to_prob(open_odds)
    p_close = _am_to_prob(close_odds)
    if p_open is None or p_close is None:
        return None
    return round((p_close - p_open) * 100.0, 2)


def _load_csv(path: Path) -> Tuple[List[str], List[Dict[str, str]]]:
    if not path.exists():
        return [], []
    with path.open("r", encoding="utf-8", errors="ignore", newline="") as f:
        rd = csv.DictReader(f)
        fields = list(rd.fieldnames or [])
        rows = list(rd)
    return fields, rows


def _save_csv(path: Path, fields: List[str], rows: List[Dict[str, str]]) -> None:
    if not fields:
        return
    with path.open("w", encoding="utf-8", newline="") as f:
        wr = csv.DictWriter(f, fieldnames=fields, extrasaction="ignore")
        wr.writeheader()
        wr.writerows(rows)


def _update_prop_csv(
    csv_path: Path,
    props: List[Dict[str, Any]],
    close_col: str,
    clv_col: str,
    open_col: str,
    res_col: str,
    dry_run: bool = False,
    mirror_cols: Optional[Tuple[str, str]] = None,
) -> int:
    fields, rows = _load_csv(csv_path)
    if not rows:
        return 0
    extra = [close_col, clv_col]
    if mirror_cols:
        extra.extend(mirror_cols)
    for c in extra:
        if c not in fields:
            fields.append(c)

    # STRICT exact match on (player, market, side, line) ONLY + line_clv lookup by (player, market, side)!
    idx_exact: Dict[Tuple[str, str, str, str], Dict[str, Any]] = {}
    idx_line_move: Dict[Tuple[str, str, str], List[float]] = {}
    for p in props:
        gs = str(p.get("game_state") or "").lower()
        if gs in ("in", "post"):
            continue
        nm = _norm_name(p.get("player"))
        mk = _norm_mkt(p.get("market"))
        sd = str(p.get("side") or "").upper()
        try:
            ln_f = float(p.get("line"))
            ln = f"{ln_f:.1f}"
        except Exception:
            continue
        if not nm or not mk or not sd:
            continue
        idx_line_move.setdefault((nm, mk, sd), []).append(ln_f)
        odds = p.get("odds") if p.get("odds") is not None else p.get("price")
        if odds is None:
            continue
        idx_exact[(nm, mk, sd, ln)] = p

    if "clv_line_pts" not in fields:
        fields.append("clv_line_pts")

    updated = 0
    for r in rows:
        if str(r.get(res_col) or "").strip().upper() not in ("", "PENDING"):
            continue
        nm = _norm_name(r.get("player"))
        mk = _norm_mkt(r.get("market"))
        sd = str(r.get("side") or "").upper()
        try:
            ln_f = float(r.get("line"))
            ln = f"{ln_f:.1f}"
        except Exception:
            continue
        # Track directional line CLV (positive = line moved IN our favor: higher for Under, lower? wait:
        # for Over, closing line > entry line means we beat the line (+CLV); for Under, closing < entry (+CLV)!)
        cand_lines = idx_line_move.get((nm, mk, sd)) or []
        if cand_lines:
            c_line = min(cand_lines, key=lambda x: abs(x - ln_f))
            l_clv = round((c_line - ln_f) if sd == "OVER" else (ln_f - c_line), 2)
            if abs(l_clv) >= 0.25:
                r["clv_line_pts"] = f"{l_clv:+.2f}"

        hit = idx_exact.get((nm, mk, sd, ln))
        if not hit:
            continue
        # Match same venue when available to avoid cross-book fake CLV (checks both books & line-matched alt_odds!)
        orig_book = str(r.get("book") or r.get("venue") or "").strip().lower()
        c_odds = None
        hit_books = hit.get("books") if isinstance(hit.get("books"), dict) else {}
        hit_alt = hit.get("alt_odds") if isinstance(hit.get("alt_odds"), dict) else {}
        if orig_book and hit_books:
            for bk_k, bk_v in hit_books.items():
                if str(bk_k).strip().lower() == orig_book:
                    if isinstance(bk_v, dict):
                        val_s = str(bk_v.get(sd.lower()) or "").split()[0]
                    else:
                        val_s = str(bk_v or "").split()[0]
                    if val_s and val_s not in ("-", "—"):
                        c_odds = val_s
                    break
        if c_odds is None and orig_book and hit_alt:
            for bk_k, bk_v in hit_alt.items():
                if str(bk_k).strip().lower() == orig_book and isinstance(bk_v, dict):
                    _alt_ln = bk_v.get("line")
                    if _alt_ln is not None and ln_f is not None:
                        try:
                            if abs(float(_alt_ln) - float(ln_f)) > 1e-6:
                                continue
                        except (TypeError, ValueError):
                            continue
                    val_s = str(bk_v.get(sd.lower()) or "").split()[0]
                    if val_s and val_s not in ("-", "—"):
                        c_odds = val_s
                    break
        if c_odds is None:
            hit_venue = str(hit.get("best_venue") or hit.get("venue") or hit.get("book") or "").strip().lower()
            if orig_book and hit_venue and orig_book != hit_venue:
                continue
            c_odds = hit.get("odds") if hit.get("odds") is not None else hit.get("price")
        o_odds = r.get(open_col) or r.get("odds") or r.get("price")
        # Prefer de-vigged fair market implied prob when available on both ends (NBA pct or NFL/NHL/CBB decimal)
        c_dv = hit.get("mkt_prob_devig_pct")
        if c_dv in (None, "", "-"):
            _cd_dec = hit.get("mkt_prob_devig")
            if _cd_dec not in (None, "", "-"):
                try:
                    _f = float(_cd_dec)
                    c_dv = (_f * 100.0) if _f <= 1.0 else _f
                except Exception:
                    pass
        o_dv = r.get("mkt_prob_devig")
        clv = None
        if c_dv not in (None, "", "-") and o_dv not in (None, "", "-"):
            try:
                p_c = float(c_dv) / 100.0
                p_o = float(o_dv)
                if p_o > 1.0:
                    p_o /= 100.0
                if 0.02 < p_c < 0.98 and 0.02 < p_o < 0.98:
                    clv = round((p_c - p_o) * 100.0, 2)
            except Exception:
                clv = None
        if clv is None:
            clv = _compute_clv_pp(o_odds, c_odds)
        c_str = _fmt_am(c_odds)
        # Skip self-matched 0.00 entries when odds never actually moved (prevents CLV denominator pollution!)
        if not c_str or clv is None or abs(clv) < 0.01:
            continue
        r[close_col] = c_str
        r[clv_col] = f"{clv:+.2f}"
        if mirror_cols:
            r[mirror_cols[0]] = c_str
            r[mirror_cols[1]] = f"{clv:+.2f}"
        updated += 1

    if updated and not dry_run:
        _save_csv(csv_path, fields, rows)
    return updated


def _update_game_csv(
    csv_path: Path,
    game_lines: List[Dict[str, Any]],
    close_col: str,
    clv_col: str,
    open_col: str,
    res_col: str,
    dry_run: bool = False,
    mirror_cols: Optional[Tuple[str, str]] = None,
) -> int:
    fields, rows = _load_csv(csv_path)
    if not rows:
        return 0
    extra = [close_col, clv_col]
    if mirror_cols:
        extra.extend(mirror_cols)
    for c in extra:
        if c not in fields:
            fields.append(c)

    # STRICT exact match on (matchup, market, pick) ONLY — never fake CLV against opposite side!
    idx_exact: Dict[Tuple[str, str, str], Dict[str, Any]] = {}
    for g in game_lines:
        gs = str(g.get("game_state") or "").lower()
        if gs in ("in", "post"):
            continue
        mu = _norm_name(g.get("matchup"))
        mk = _norm_mkt(g.get("market"))
        pk = _norm_name(g.get("pick"))
        if not mu or not mk or not pk or g.get("odds") is None:
            continue
        idx_exact[(mu, mk, pk)] = g

    updated = 0
    for r in rows:
        if str(r.get(res_col) or "").strip().upper() not in ("", "PENDING"):
            continue
        mu = _norm_name(r.get("matchup"))
        mk = _norm_mkt(r.get("market"))
        pk = _norm_name(r.get("pick"))
        hit = idx_exact.get((mu, mk, pk))
        if not hit:
            continue
        orig_venue = str(r.get("best_venue") or r.get("venue") or "").strip().lower()
        c_odds = None
        hit_books = hit.get("books") if isinstance(hit.get("books"), dict) else {}
        if orig_venue and hit_books:
            mu_raw = str(r.get("matchup") or "")
            h_ab = mu_raw.split("@")[-1].strip().upper() if "@" in mu_raw else ""
            a_ab = mu_raw.split("@")[0].strip().upper() if "@" in mu_raw else ""
            pk_raw = str(r.get("pick") or "").strip().upper()
            mkt_u = str(r.get("market") or "").upper()
            if "TOT" in mkt_u:
                is_home_or_over = "OVER" in pk_raw
            else:
                # Match team right before line/ML (handles prefixed picks AND NHL 1P like "STL 1P +1.5")
                m_side = re.search(r"\b([A-Z]{2,4})\s+(?:[12]P\s+)?(?:[+-]\d|ML\b)", pk_raw)
                side_tok = m_side.group(1) if m_side else (pk_raw.split()[0] if pk_raw.split() else "")
                is_home_or_over = bool(h_ab and side_tok == h_ab) if side_tok in (h_ab, a_ab) else bool(h_ab and pk_raw.startswith(h_ab))
            for bk_k, bk_v in hit_books.items():
                bk_low = str(bk_k).strip().lower()
                if bk_low in (f"{orig_venue}_h", f"{orig_venue}_a"):
                    if (is_home_or_over and bk_low.endswith("_h")) or ((not is_home_or_over) and bk_low.endswith("_a")):
                        tok = str(bk_v or "").strip()
                        if re.fullmatch(r"[+-]?\d{3,}", tok):
                            c_odds = tok
                            break
                elif bk_low == orig_venue:
                    _raw_s = str(bk_v or "")
                    if "TOT" in mkt_u:
                        ms = re.findall(r"([+-]\d{3,})", _raw_s)
                        if len(ms) >= 2:
                            c_odds = ms[0] if is_home_or_over else ms[1]
                            break
                    else:
                        ms = re.findall(r"\(([+-]?\d{3,})\)", _raw_s)
                        if len(ms) >= 2:
                            c_odds = ms[0] if is_home_or_over else ms[1]
                            break
                    m_par = re.search(r"\(([+-]?\d{3,})\)", _raw_s)
                    tok = m_par.group(1) if m_par else _raw_s.split()[0] if _raw_s.split() else ""
                    if re.fullmatch(r"[+-]?\d{3,}", tok):
                        c_odds = tok
                    break
        if c_odds is None:
            hit_venue = str(hit.get("best_venue") or hit.get("venue") or "").strip().lower()
            if orig_venue and hit_venue and orig_venue != hit_venue:
                continue
            c_odds = hit.get("odds")
        o_odds = r.get(open_col) or r.get("odds")
        clv = _compute_clv_pp(o_odds, c_odds)
        c_str = _fmt_am(c_odds)
        # Skip self-matched 0.00 entries when odds never actually moved!
        if not c_str or clv is None or abs(clv) < 0.01:
            continue
        r[close_col] = c_str
        r[clv_col] = f"{clv:+.2f}"
        if mirror_cols:
            r[mirror_cols[0]] = c_str
            r[mirror_cols[1]] = f"{clv:+.2f}"
        updated += 1

    if updated and not dry_run:
        _save_csv(csv_path, fields, rows)
    return updated


def capture_all_clv(dry_run: bool = False) -> Dict[str, int]:
    """Snapshot current/closing odds & CLV across all 8 tracking CSVs (0 Odds API credits)."""
    counts = {"nba_props": 0, "nba_games": 0, "nfl_props": 0, "nfl_games": 0, "nhl_props": 0, "nhl_games": 0, "cbb_games": 0}

    nba_jp = _latest_nba_json()
    if nba_jp and nba_jp.exists():
        nba = json.load(nba_jp.open(encoding="utf-8"))
        counts["nba_props"] = _update_prop_csv(
            ROOT / "history.csv", nba.get("props") or [], "close_odds", "clv_pct", "odds", "outcome",
            dry_run, mirror_cols=("closing_odds", "clv_prob_pp"),
        )
        counts["nba_games"] = _update_game_csv(
            ROOT / "game_history.csv", nba.get("game_lines") or [], "close_odds", "clv_pct", "odds", "outcome",
            dry_run, mirror_cols=("closing_odds", "clv_prob_pp"),
        )

    nfl_jp = REPORTS / "nfl_latest.json"
    if nfl_jp.exists():
        nfl = json.load(nfl_jp.open(encoding="utf-8"))
        counts["nfl_props"] = _update_prop_csv(ROOT / "nfl_history.csv", nfl.get("props") or [], "close_odds", "clv_pct", "open_odds", "result", dry_run)
        counts["nfl_games"] = _update_game_csv(ROOT / "nfl_game_history.csv", nfl.get("game_lines") or [], "close_odds", "clv_pct", "open_odds", "result", dry_run)

    nhl_jp = REPORTS / "nhl_latest.json"
    if nhl_jp.exists():
        nhl = json.load(nhl_jp.open(encoding="utf-8"))
        counts["nhl_props"] = _update_prop_csv(ROOT / "nhl_history.csv", nhl.get("props") or [], "closing_odds", "clv_pp", "price", "result", dry_run)
        counts["nhl_games"] = _update_game_csv(ROOT / "nhl_game_history.csv", nhl.get("game_lines") or [], "closing_odds", "clv_pp", "odds", "result", dry_run)

    cbb_jp = REPORTS / "cbb_latest.json"
    if cbb_jp.exists():
        cbb = json.load(cbb_jp.open(encoding="utf-8"))
        counts["cbb_games"] = _update_game_csv(ROOT / "cbb_game_history.csv", cbb.get("game_lines") or [], "closing_odds", "clv_pct", "odds", "result", dry_run)

    return counts


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--dry-run", action="store_true")
    args = ap.parse_args()
    res = capture_all_clv(dry_run=args.dry_run)
    tot = sum(res.values())
    print(f"[CLV] Updated {tot} pending rows ({'DRY RUN' if args.dry_run else 'SAVED'}): {res}")
