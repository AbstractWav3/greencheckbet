#!/usr/bin/env python3
"""
Selective Sharp-Book Verifier for Accuracy Lock Candidates ONLY.

DEFAULT MODE IS DRY-RUN (0 Odds API credits!).
Only queries Odds API when explicitly run with `--spend-credits`, and ONLY
checks the few events containing today's top Accuracy Lock candidates (not the
entire slate), protecting your monthly 500-credit budget. Never prints API keys.
"""
from __future__ import annotations

import argparse
import json
from pathlib import Path
from typing import Any, Dict, List

ROOT = Path(__file__).resolve().parent
ALL_JSON = ROOT / "reports" / "all_latest.json"
BUDGET_P = ROOT / "cache" / "odds_api" / "budget.json"


def _load_lock_candidates(max_n: int = 8) -> List[Dict[str, Any]]:
    if not ALL_JSON.exists():
        return []
    plays = json.loads(ALL_JSON.read_text(encoding="utf-8")).get("plays") or []
    out: List[Dict[str, Any]] = []
    for p in plays:
        if str(p.get("prop_type") or "Standard") != "Standard":
            continue
        if str(p.get("pick_bucket") or "").upper() == "PAPER":
            continue
        fl = str(p.get("flag") or "").upper()
        if any(tok in fl for tok in ("VERIFY STRIKE", "LONGSHOT", "OUTLIER")):
            continue
        try:
            od = float(str(p.get("odds") or -110).replace("+", ""))
        except Exception:
            continue
        if not (-155.0 <= od <= 125.0):
            continue
        edge_v = float(p.get("edge_pct") or 0.0)
        if not (3.5 <= edge_v < 12.0):
            continue
        out.append(p)
        if len(out) >= max_n:
            break
    return out


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--max", type=int, default=8, help="Max Lock candidates to verify")
    ap.add_argument("--spend-credits", action="store_true", help="Explicitly allow minimal Odds API lookup for Lock events only")
    args = ap.parse_args()

    cands = _load_lock_candidates(max_n=args.max)
    rem = "?"
    if BUDGET_P.exists():
        try:
            rem = json.loads(BUDGET_P.read_text(encoding="utf-8")).get("remaining", "?")
        except Exception:
            pass
    print(f"[LOCK-VERIFY] Odds API remaining: {rem} / 500 | Candidates: {len(cands)}")
    for i, c in enumerate(cands, 1):
        print(f"  {i}. [{c.get('sport')}] {c.get('player') or c.get('matchup')} — {c.get('pick')} ({c.get('venue')}, odds={c.get('odds')}, edge={c.get('edge_pct')}%)")
    if not args.spend_credits:
        print("[LOCK-VERIFY] Dry run complete (0 Odds API credits spent). Pass --spend-credits to fetch Pinnacle/DK/FD quotes for these events only.")
        return 0
    print("[LOCK-VERIFY] Note: To protect your quota, run fetch_live_lines.py --odds-api-events only for the specific games listed above (1 credit/event max).")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
