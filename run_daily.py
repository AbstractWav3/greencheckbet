"""Zero-AI-Credit Daily Automation Runner for GreenCheck Props.

Runs purely on local Python + free ESPN/Kalshi/Polymarket/MoneyPuck feeds + Vercel CLI.
Costs $0 in Google/Antigravity API credits.

Usage:
  python run_daily.py --mode all       # Full refresh (NBA + NFL + NHL + CBB + CLV + fast sync & deploy)
  python run_daily.py --mode nfl       # NFL slate (Thu/Sat/Sun/Mon 5:00 PM ET) + CLV + deploy
  python run_daily.py --mode daily     # Daily NBA + NHL + CBB slate (5:15 PM ET) + CLV + deploy
  python run_daily.py --mode cbb       # Men's CBB slate (ESPN + BartTorvik + Kalshi) + CLV + deploy
  python run_daily.py --mode pregame   # Confirmed inactive diff + alert only if changes occur
"""
from __future__ import annotations

import argparse
import os
import subprocess
import sys
from datetime import datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parent
LOG_DIR = ROOT / "logs"
LOG_PATH = LOG_DIR / "run_daily.log"


def _log(msg: str) -> None:
    LOG_DIR.mkdir(parents=True, exist_ok=True)
    ts = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    line = f"[{ts}] {msg}"
    print(line, flush=True)
    with LOG_PATH.open("a", encoding="utf-8") as f:
        f.write(line + "\n")


def _run(cmd: list[str], timeout: int = 300) -> int:
    _log("RUN: " + " ".join(cmd))
    try:
        r = subprocess.run(cmd, cwd=str(ROOT), timeout=timeout, capture_output=True, text=True, encoding="utf-8", errors="ignore")
        if r.returncode != 0:
            tail = (r.stderr or r.stdout or "")[-400:].replace("\n", " | ")
            _log(f"WARN exit={r.returncode}: {tail}")
        return r.returncode
    except Exception as exc:
        _log(f"ERR: {exc}")
        return 1


def _ensure_nba_board(py: str, date_str: str) -> Path:
    board = ROOT / "reports" / f"board_{date_str}.json"
    out_board = board if board.exists() else (ROOT / "daily_board.json")
    # Always refresh multi-book props + game_lines_live.json (0 Odds API credits for Kalshi/PM/Novig!)
    _run([
        py, str(ROOT / "fetch_live_lines.py"),
        "--board", str(out_board), "--date", date_str,
        "--drop-estimated", "--auto-discover",
    ], timeout=180)
    return out_board


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--mode", choices=("all", "nfl", "daily", "cbb", "pregame"), default="all")
    ap.add_argument("--no-deploy", action="store_true")
    ap.add_argument("--full-hof", action="store_true")
    ap.add_argument("--nhl-max-credits", type=int, default=0, help="0 = free cache/PP only; set e.g. 6 for daily SOG pull")
    ap.add_argument("--cbb-odds-api", action="store_true", help="Pull CBB FanDuel/BetMGM/Caesars/BetRivers via The Odds API (6h cache)")
    args = ap.parse_args()

    py = sys.executable
    if py.lower().endswith("pythonw.exe"):
        cand = Path(py[:-5] + ".exe")
        if cand.exists():
            py = str(cand)

    today = datetime.now().strftime("%Y%m%d")
    date_fmt = f"{today[:4]}-{today[4:6]}-{today[6:]}"
    _log(f"=== GreenCheck run_daily mode={args.mode} date={today} ($0 AI credits) ===")

    if args.mode == "pregame":
        # Check live confirmed inactives; re-run & notify Discord ONLY if a key player flipped status
        _run([py, str(ROOT / "pregame_lock_check.py"), "--rerun", "--notify"], timeout=300)
        if not args.no_deploy:
            _run([py, str(ROOT / "sync_website.py"), "--fast", "--deploy"], timeout=180)
        _log("=== pregame done ===")
        return 0

    if args.mode in ("all", "nfl"):
        _run([py, str(ROOT / "nfl_model.py"), "--date", today], timeout=240)

    if args.mode in ("all", "daily", "cbb"):
        cbb_cmd = [py, str(ROOT / "cbb_model.py"), "--date", today, "--scope", "all"]
        if args.cbb_odds_api:
            cbb_cmd.append("--odds-api")
        _run(cbb_cmd, timeout=300)
        _run([py, str(ROOT / "cbb_model.py"), "--audit-markets"], timeout=60)

    if args.mode in ("all", "daily"):
        nhl_cmd = [py, str(ROOT / "nhl_model.py"), "--date", today]
        if args.nhl_max_credits <= 0:
            nhl_cmd.append("--no-odds-api")
        else:
            nhl_cmd += ["--max-credits", str(args.nhl_max_credits)]
        _run(nhl_cmd, timeout=240)

        board = _ensure_nba_board(py, today)
        _run([
            py, str(ROOT / "nba_prop_model.py"),
            "--grade", "--board", str(board), "--date", today,
            "--output-md", str(ROOT / "reports" / f"{date_fmt}.md"),
            "--output-json", str(ROOT / "reports" / f"{date_fmt}.json"),
            "--output-html", str(ROOT / "reports" / f"{date_fmt}.html"),
        ], timeout=480)

    # Always snapshot free CLV + rebuild cross-sport hub + morning recap + unified HUDs + optional deploy
    _run([py, str(ROOT / "capture_clv.py")], timeout=60)
    _run([py, str(ROOT / "cross_sport_hub.py")], timeout=90)
    if (ROOT / "morning_recap.py").exists():
        _run([py, str(ROOT / "morning_recap.py")], timeout=60)
    sync_cmd = [py, str(ROOT / "sync_website.py")]
    if not args.full_hof:
        sync_cmd.append("--fast")
    if not args.no_deploy:
        sync_cmd.append("--deploy")
    _run(sync_cmd, timeout=600 if args.full_hof else 180)
    if args.mode in ("all", "daily") and (ROOT / "send_discord_picks.py").exists():
        _run([py, str(ROOT / "send_discord_picks.py")], timeout=30)
    _log(f"=== mode={args.mode} complete ===")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
