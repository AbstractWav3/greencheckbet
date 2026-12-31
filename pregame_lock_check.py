"""Pre-Game Confirmed Inactive & Goalie Change Watcher (0 Odds API credits).

Checks live ESPN injury feeds for NFL, NBA, and NHL against the last saved state
in `cache/pregame_inactives_state.json`. When a key player newly flips to
OUT / IR / DOUBTFUL (or returns active):
  - Logs the exact change
  - With `--rerun`, refreshes that sport's model (--no-log), rebuilds reports/ &
    website/ unified HUDs, and sends ONLY changed lock / ROLE SHIFT alerts to
    Discord (if `discord_webhook_url` exists in `secrets.json`).
"""
from __future__ import annotations

import argparse
import json
import subprocess
import sys
import urllib.request
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List, Tuple
from zoneinfo import ZoneInfo

ET_TZ = ZoneInfo("America/New_York")

ROOT = Path(__file__).resolve().parent
STATE_PATH = ROOT / "cache" / "pregame_inactives_state.json"
SECRETS_PATH = ROOT / "secrets.json"

INJ_URLS = {
    "NFL": "https://site.api.espn.com/apis/site/v2/sports/football/nfl/injuries",
    "NBA": "https://site.api.espn.com/apis/site/v2/sports/basketball/nba/injuries",
    "NHL": "https://site.api.espn.com/apis/site/v2/sports/hockey/nhl/injuries",
}
OUT_STATUSES = {"OUT", "IR", "INJURED RESERVE", "DOUBTFUL", "SUSPENDED", "LTIR"}


def _fetch_json(url: str, timeout: int = 12) -> Dict[str, Any]:
    req = urllib.request.Request(url, headers={"User-Agent": "GreenCheckProps/1.0"})
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return json.loads(r.read().decode("utf-8", errors="ignore"))


def fetch_current_inactives() -> Tuple[Dict[str, Dict[str, str]], set]:
    """Return ({sport: {team_player_pos: status}}, failed_sports) for OUT/IR/DOUBTFUL players."""
    snap: Dict[str, Dict[str, str]] = {"NFL": {}, "NBA": {}, "NHL": {}}
    failed: set = set()
    for sp, url in INJ_URLS.items():
        try:
            data = _fetch_json(url)
        except Exception:
            failed.add(sp)
            continue
        for tm_blk in (data.get("injuries") or []):
            tm = str(tm_blk.get("displayName") or tm_blk.get("team", {}).get("displayName") or "").strip()
            for inj in (tm_blk.get("injuries") or []):
                st = str(inj.get("status") or "").strip().upper()
                if st not in OUT_STATUSES:
                    continue
                ath = inj.get("athlete") or {}
                nm = str(ath.get("displayName") or "").strip()
                pos = str((ath.get("position") or {}).get("abbreviation") or "").strip()
                if nm:
                    key = f"{nm} ({tm}{' · ' + pos if pos else ''})"
                    snap[sp][key] = st
    return snap, failed


def diff_inactives(prev: Dict[str, Dict[str, str]], curr: Dict[str, Dict[str, str]]) -> Dict[str, List[Tuple[str, str]]]:
    """Return {sport: [(event_type, player_label), ...]} where event_type in ('NEW_OUT', 'RETURNED')."""
    changes: Dict[str, List[Tuple[str, str]]] = {}
    for sp in ("NFL", "NBA", "NHL"):
        p_map = prev.get(sp) or {}
        c_map = curr.get(sp) or {}
        lst: List[Tuple[str, str]] = []
        for k, st in sorted(c_map.items()):
            if k not in p_map:
                lst.append(("NEW_OUT", f"{k} → {st}"))
        for k in sorted(p_map.keys()):
            if k not in c_map:
                lst.append(("RETURNED", f"{k} cleared/upgraded"))
        if lst:
            changes[sp] = lst
    return changes


def send_discord_changes(changes: Dict[str, List[Tuple[str, str]]]) -> bool:
    if not SECRETS_PATH.exists():
        return False
    try:
        wh = str(json.load(SECRETS_PATH.open(encoding="utf-8")).get("discord_webhook_url") or "").strip()
    except Exception:
        return False
    if not wh.startswith("https://discord.com/api/webhooks/") and not wh.startswith("https://discordapp.com/api/webhooks/"):
        return False
    lines = ["**GreenCheck Pre-Game Inactive Alert**"]
    for sp, items in changes.items():
        lines.append(f"\n**{sp}** ({len(items)} update{'s' if len(items)!=1 else ''})")
        for ev, desc in items[:10]:
            tag = "OUT" if ev == "NEW_OUT" else "BACK"
            lines.append(f"• [{tag}] {desc}")
    payload = json.dumps({"content": "\n".join(lines)[:1950]}).encode("utf-8")
    try:
        req = urllib.request.Request(wh, data=payload, headers={"Content-Type": "application/json", "User-Agent": "GreenCheckProps/1.0"})
        with urllib.request.urlopen(req, timeout=10) as r:
            return 200 <= r.status < 300
    except Exception:
        return False


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--rerun", action="store_true", help="Re-run affected sport models (--no-log) and rebuild unified HUDs")
    ap.add_argument("--lock-window", action="store_true", help="Pre-tip lock-window sweep: capture CLV + check inactives + rebuild Accuracy Lock gate (0 Odds API credits)")
    ap.add_argument("--notify", action="store_true", help="Send changed-only alert to configured Discord webhook")
    args = ap.parse_args()

    prev: Dict[str, Dict[str, str]] = {}
    if STATE_PATH.exists():
        try:
            prev = json.load(STATE_PATH.open(encoding="utf-8")).get("inactives") or {}
        except Exception:
            prev = {}

    curr, failed_sports = fetch_current_inactives()
    for fsp in failed_sports:
        # Preserve prior baseline on transient ESPN error so we never spam false RETURNED/NEW_OUT alerts
        curr[fsp] = dict(prev.get(fsp) or {})
    first_seed = not STATE_PATH.exists()
    changes = {} if first_seed else diff_inactives(prev, curr)

    STATE_PATH.parent.mkdir(parents=True, exist_ok=True)
    STATE_PATH.write_text(
        json.dumps({"updated_utc": datetime.now(timezone.utc).isoformat(), "inactives": curr}, indent=2),
        encoding="utf-8",
    )

    if first_seed:
        print(f"[PREGAME] Seeded baseline inactives: NFL={len(curr['NFL'])}, NBA={len(curr['NBA'])}, NHL={len(curr['NHL'])}")
        if not args.lock_window:
            return 0
    elif not changes:
        print("[PREGAME] No new confirmed OUT/IR/return changes across NFL, NBA, NHL.")
        if not args.lock_window:
            return 0
    else:
        print(f"[PREGAME] Changes detected: {', '.join(f'{sp}={len(v)}' for sp, v in changes.items())}")
        for sp, items in changes.items():
            for ev, desc in items[:8]:
                print(f"  [{sp}] {ev}: {desc}")

    if (args.rerun and changes) or args.lock_window:
        py = sys.executable
        now_et = datetime.now(ET_TZ)
        today_str = now_et.strftime("%Y%m%d")
        date_fmt = now_et.strftime("%Y-%m-%d")
        # Under --lock-window, refresh models with --no-log so CLV captures FRESH live quotes (not stale disk JSON!)
        if args.lock_window or "NFL" in changes:
            subprocess.call([py, str(ROOT / "nfl_model.py"), "--date", today_str, "--no-log", "--no-grade"], cwd=str(ROOT))
        if args.lock_window or "NHL" in changes:
            subprocess.call([py, str(ROOT / "nhl_model.py"), "--date", today_str, "--no-odds-api", "--no-log"], cwd=str(ROOT))
        if args.lock_window:
            subprocess.call([py, str(ROOT / "cbb_model.py"), "--date", today_str, "--scope", "all", "--no-log"], cwd=str(ROOT))
        if args.lock_window or "NBA" in changes:
            board_p = ROOT / "reports" / f"board_{today_str}.json"
            if not board_p.exists():
                board_p = ROOT / "daily_board.json"
            subprocess.call([
                py, str(ROOT / "nba_prop_model.py"), "--date", today_str, "--no-log",
                "--board", str(board_p),
                "--output-md", str(ROOT / "reports" / f"{date_fmt}.md"),
                "--output-json", str(ROOT / "reports" / f"{date_fmt}.json"),
                "--output-html", str(ROOT / "reports" / f"{date_fmt}.html"),
            ], cwd=str(ROOT))
        if args.lock_window:
            print("[PREGAME] Lock-window: capturing pre-tip CLV snapshot from refreshed live lines...")
            subprocess.call([py, str(ROOT / "capture_clv.py")], cwd=str(ROOT))
        subprocess.call([py, str(ROOT / "cross_sport_hub.py")], cwd=str(ROOT))
        subprocess.call([py, str(ROOT / "build_unified_sport_hud.py")], cwd=str(ROOT))
        if args.lock_window:
            subprocess.call([py, str(ROOT / "sync_website.py"), "--fast", "--deploy"], cwd=str(ROOT))

    if args.notify and changes:
        sent = send_discord_changes(changes)
        print(f"[PREGAME] Discord alert sent: {sent}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
