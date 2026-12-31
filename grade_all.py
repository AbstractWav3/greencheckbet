#!/usr/bin/env python3
"""
GreenCheck Unified Morning Auto-Grader (0 Odds API Credits!).

Runs auto-grading across ALL 3 sports in one shot with per-sport error isolation,
reports exact counts (graded / voided / pending / STUCK >24h), and with
`--full-refresh` chains:
    grade_all -> fit_residual_weights -> cross_sport_hub -> build_unified_sport_hud -> sync_website -> morning_recap
"""
from __future__ import annotations

import argparse
import csv
import subprocess
import sys
from datetime import datetime
from pathlib import Path
from typing import Dict, List, Tuple
from zoneinfo import ZoneInfo

ROOT = Path(__file__).resolve().parent
ET_TZ = ZoneInfo("America/New_York")

CSV_SPECS = [
    ("NBA_PROP", "history.csv", "outcome", "player"),
    ("NBA_GAME", "game_history.csv", "outcome", "matchup"),
    ("NFL_PROP", "nfl_history.csv", "result", "player"),
    ("NFL_GAME", "nfl_game_history.csv", "result", "matchup"),
    ("NHL_PROP", "nhl_history.csv", "result", "player"),
    ("NHL_GAME", "nhl_game_history.csv", "result", "matchup"),
    ("CBB_GAME", "cbb_game_history.csv", "result", "matchup"),
]
TERMINAL = {"W", "WIN", "L", "LOSS", "P", "PUSH", "VOID", "DNP"}


def audit_pending() -> Tuple[Dict[str, int], List[str]]:
    """Return ({ledger: pending_count}, [stuck_rows_older_than_today_et])."""
    today_ymd = datetime.now(ET_TZ).strftime("%Y%m%d")
    counts: Dict[str, int] = {}
    stuck: List[str] = []
    for name, fn, rc, lbl_col in CSV_SPECS:
        fp = ROOT / fn
        if not fp.exists():
            continue
        pend = 0
        with fp.open("r", encoding="utf-8", errors="ignore", newline="") as f:
            for r in csv.DictReader(f):
                res = str(r.get(rc) or "").strip().upper()
                if res in TERMINAL:
                    continue
                pend += 1
                d = str(r.get("date") or "").replace("-", "").strip()[:8]
                if d and d < today_ymd:
                    stuck.append(f"[{name}] {d} {r.get(lbl_col, '')} {r.get('market', '')} {r.get('line') or r.get('pick', '')}")
        counts[name] = pend
    return counts, stuck


def run_sport_graders() -> None:
    py = sys.executable
    cmds = [
        ("NFL", [py, str(ROOT / "nfl_model.py"), "--grade-only"]),
        ("NBA", [py, str(ROOT / "nba_prop_model.py"), "--grade-only"]),
        ("NHL", [py, "-c", "import sys; sys.path.insert(0, r'" + str(ROOT) + "'); import nhl_model; ds,_=nhl_model.detect_active_slate_date(None); print('[NHL GRADED]', nhl_model.auto_grade_pending(nhl_model.nhl_season_codes(ds)[1]))"]),
        ("CBB", [py, str(ROOT / "cbb_model.py"), "--grade-only"]),
    ]
    for name, cmd in cmds:
        print(f"=== GRADING {name} ===")
        try:
            rc = subprocess.call(cmd, cwd=str(ROOT))
            if rc != 0:
                print(f"WARN: {name} grader exited with code {rc}")
        except Exception as exc:
            print(f"WARN: {name} grader failed: {exc}")


def run_full_refresh_pipeline() -> None:
    py = sys.executable
    for script in (
        "fit_residual_weights.py",
        "cross_sport_hub.py",
        "build_unified_sport_hud.py",
        "sync_website.py",
        "morning_recap.py",
    ):
        print(f"=== PIPELINE: {script} ===")
        subprocess.call([py, str(ROOT / script)], cwd=str(ROOT))


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--dry-run", action="store_true", help="Audit pending & stuck >24h rows only (offline, 0 network)")
    ap.add_argument("--full-refresh", action="store_true", help="After grading, rebuild weights, Hub, HUDs, website & recap")
    args = ap.parse_args()

    before, stuck_before = audit_pending()
    print(f"[GRADE-ALL] Pending BEFORE: {before} (stuck older than today ET: {len(stuck_before)})")
    if args.dry_run:
        for s in stuck_before[:15]:
            print("  STUCK:", s)
        if len(stuck_before) > 15:
            print(f"  ... and {len(stuck_before) - 15} more")
        return 0

    run_sport_graders()
    after, stuck_after = audit_pending()
    print(f"[GRADE-ALL] Pending AFTER:  {after} (stuck older than today ET: {len(stuck_after)})")
    for s in stuck_after[:15]:
        print("  STUCK_GRADE:", s)

    if args.full_refresh:
        run_full_refresh_pipeline()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
