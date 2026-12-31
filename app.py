#!/usr/bin/env python3
"""
GreenCheck Props v9.4 — Desktop Launcher & Live Local App Server
Double-click GreenCheckProps.exe (or run `python app.py`) to open a standalone
dark-mode window that automatically fetches live Kalshi & Polymarket NBA prop
odds, runs the 10,000-trial stability ensemble model, and shows the live HUD.
"""
import argparse
import html as html_lib
import json
import os
import re
import shutil
import socket
import subprocess
import sys
import threading
import time
import urllib.request
import webbrowser
from datetime import datetime, timedelta
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Any, Dict, List, Optional, Tuple
from urllib.parse import parse_qs, urlparse
from zoneinfo import ZoneInfo

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
REPORTS_DIR = os.path.join(BASE_DIR, "reports")
DEFAULT_BOARD = os.path.join(BASE_DIR, "daily_board.json")
MODEL_SCRIPT = os.path.join(BASE_DIR, "nba_prop_model.py")
NFL_SCRIPT = os.path.join(BASE_DIR, "nfl_model.py")
NHL_SCRIPT = os.path.join(BASE_DIR, "nhl_model.py")
CBB_SCRIPT = os.path.join(BASE_DIR, "cbb_model.py")
ALL_SCRIPT = os.path.join(BASE_DIR, "cross_sport_hub.py")
FETCH_SCRIPT = os.path.join(BASE_DIR, "fetch_live_lines.py")
STATE_FILE = os.path.join(BASE_DIR, ".app_state.json")
ET_TZ = ZoneInfo("America/New_York")

os.makedirs(REPORTS_DIR, exist_ok=True)


def find_free_port() -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        s.bind(("127.0.0.1", 0))
        return int(s.getsockname()[1])


def fetch_json(url: str, timeout: int = 12) -> Any:
    req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0"})
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return json.loads(r.read().decode("utf-8"))


def detect_slate_date() -> Tuple[str, str]:
    """Return (YYYYMMDD, reason) for today's ET NBA slate, or next day with games."""
    now_et = datetime.now(ET_TZ)
    for offset in range(4):
        dt = now_et + timedelta(days=offset)
        ds = dt.strftime("%Y%m%d")
        try:
            d = fetch_json(f"https://site.api.espn.com/apis/site/v2/sports/basketball/nba/scoreboard?dates={ds}", timeout=8)
            evts = d.get("events") or []
            if evts:
                label = "Today" if offset == 0 else ("Tomorrow" if offset == 1 else dt.strftime("%a %b %d"))
                return ds, f"{label} ({len(evts)} game{'s' if len(evts) != 1 else ''})"
        except Exception:
            pass
    fallback = (now_et + timedelta(days=0)).strftime("%Y%m%d")
    return fallback, "Default (ET)"


def build_auto_board_from_kalshi(target_date: str, max_props: int = 28) -> Optional[str]:
    """
    When running on a date that doesn't match daily_board.json, automatically
    discover the most liquid balanced NBA player props from Kalshi for that slate.
    """
    if BASE_DIR not in sys.path:
        sys.path.insert(0, BASE_DIR)
    try:
        import fetch_live_lines as fl
    except Exception:
        return None

    try:
        sb = fetch_json(f"https://site.api.espn.com/apis/site/v2/sports/basketball/nba/scoreboard?dates={target_date}", timeout=10)
    except Exception:
        return None
    events = sb.get("events") or []
    if not events:
        return None

    yy = target_date[2:4]
    mm = fl.MONTH_ABBR[target_date[4:6]]
    dd = target_date[6:8]
    date_k = f"{yy}{mm}{dd}"
    date_pm = f"{target_date[:4]}-{target_date[4:6]}-{target_date[6:8]}"

    kal_games = []
    pm_slugs = []
    game_matchups: Dict[str, str] = {}
    for ev in events:
        comps = (ev.get("competitions") or [{}])[0].get("competitors") or []
        home = next((c["team"]["abbreviation"] for c in comps if c.get("homeAway") == "home"), "")
        away = next((c["team"]["abbreviation"] for c in comps if c.get("homeAway") == "away"), "")
        if not home or not away:
            continue
        ka, kh = fl.ABBR_MAP.get(away.upper(), away.upper()), fl.ABBR_MAP.get(home.upper(), home.upper())
        gk = f"{date_k}{ka}{kh}"
        kal_games.append(gk)
        pm_slugs.append(f"nba-{ka.lower()}-{kh.lower()}-{date_pm}")
        game_matchups[gk] = f"{away} @ {home}"

    snap = fl.fetch_live_markets(kal_games, pm_slugs)
    kal = snap.get("kalshi") or []
    if not kal:
        return None

    # Group by (player_name, market) and keep the single most balanced liquid strike
    best_by_pm: Dict[Tuple[str, str], Dict[str, Any]] = {}
    for m in kal:
        if m["spread"] > 0.10 or not (0.28 <= m["mid_yes"] <= 0.72):
            continue
        title = str(m.get("title") or "")
        player = title.split(":", 1)[0].strip() if ":" in title else ""
        if not player or len(player) < 4:
            continue
        key = (player, m["market"])
        score = abs(m["mid_yes"] - 0.5) + 0.8 * m["spread"] - (0.04 if m["vol"] >= 100 else 0.0) - min(m["vol"], 2000) / 40000.0
        cur = best_by_pm.get(key)
        if cur is None or score < cur["_score"]:
            m_copy = dict(m)
            m_copy["_player"] = player
            m_copy["_score"] = score
            best_by_pm[key] = m_copy

    ranked = sorted(best_by_pm.values(), key=lambda x: (-x["vol"], x["_score"]))[:max_props]
    props: Dict[str, Dict[str, Any]] = {}
    for i, m in enumerate(ranked):
        player = m["_player"]
        mkt = m["market"]
        mu = game_matchups.get(m["game"], "")
        key = re.sub(r"[^a-z0-9]+", "_", f"{player}_{mkt}").strip("_")
        if key in props:
            key = f"{key}_{i}"
        props[key] = {
            "player": player,
            "matchup": mu,
            "market": mkt,
            "line": m["strike"],
            "over_odds": fl.prob_to_american(m["yes_ask"]),
            "under_odds": fl.prob_to_american(m["no_ask"]),
            "platform": "standard",
            "line_source": "verified",
            "books": {"Kalshi": {"over": fl.fmt_am(fl.prob_to_american(m["yes_ask"])), "under": fl.fmt_am(fl.prob_to_american(m["no_ask"]))}},
            "best_over_book": "Kalshi",
            "best_under_book": "Kalshi",
            "ticker": m.get("ticker", ""),
        }

    out_board = os.path.join(REPORTS_DIR, f"board_{target_date}.json")
    board_obj = {
        "target_date": target_date,
        "notes": f"Auto-built from live Kalshi & Polymarket markets for {target_date}.",
        "props": props,
    }
    # Cross-match Polymarket prices side-by-side too
    fl.match_and_update_board(board_obj, snap)
    with open(out_board, "w", encoding="utf-8") as f:
        json.dump(board_obj, f, indent=2)
    return out_board


class RunnerState:
    def __init__(self) -> None:
        self.lock = threading.Lock()
        self.running = False
        self.stage = "Starting..."
        self.progress = 5
        self.log: List[str] = []
        self.error = ""
        self.target_date = ""
        self.slate_label = ""
        self.last_run_et = ""
        self.run_id = 0
        self.report_html = ""
        self.props_count = 0
        self.verified_count = 0
        self.ab_count = 0
        self.last_heartbeat = time.time()
        self.auto_shutdown = True
        self.stop_event = threading.Event()

    def set(self, stage: Optional[str] = None, progress: Optional[int] = None, log_line: Optional[str] = None) -> None:
        with self.lock:
            if stage is not None:
                self.stage = stage
            if progress is not None:
                self.progress = progress
            if log_line:
                ts = datetime.now(ET_TZ).strftime("%H:%M:%S")
                self.log.append(f"[{ts}] {log_line}")
                if len(self.log) > 120:
                    self.log = self.log[-120:]

    def snapshot(self) -> Dict[str, Any]:
        with self.lock:
            return {
                "running": self.running,
                "stage": self.stage,
                "progress": self.progress,
                "log": list(self.log[-25:]),
                "error": self.error,
                "target_date": self.target_date,
                "slate_label": self.slate_label,
                "last_run_et": self.last_run_et,
                "run_id": self.run_id,
                "has_report": bool(self.report_html and os.path.exists(self.report_html)),
                "props_count": self.props_count,
                "verified_count": self.verified_count,
                "ab_count": self.ab_count,
            }


STATE = RunnerState()
NFL_STATE = RunnerState()
STATE.report_html = os.path.join(REPORTS_DIR, "index.html")
NFL_STATE.report_html = os.path.join(REPORTS_DIR, "nfl_index.html")
NFL_STATE.stage = "Idle"
NFL_STATE.progress = 100
NHL_STATE = RunnerState()
NHL_STATE.report_html = os.path.join(REPORTS_DIR, "nhl_index.html")
NHL_STATE.stage = "Idle"
NHL_STATE.progress = 100
CBB_STATE = RunnerState()
CBB_STATE.report_html = os.path.join(REPORTS_DIR, "cbb_index.html")
CBB_STATE.stage = "Idle"
CBB_STATE.progress = 100


def run_subprocess_stream(cmd: List[str], on_line=None) -> int:
    creation = subprocess.CREATE_NO_WINDOW if os.name == "nt" else 0
    env = dict(os.environ)
    env["PYTHONUNBUFFERED"] = "1"
    env["PYTHONIOENCODING"] = "utf-8"
    proc = subprocess.Popen(
        cmd,
        cwd=BASE_DIR,
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        text=True,
        bufsize=1,
        encoding="utf-8",
        errors="replace",
        env=env,
        creationflags=creation,
    )
    assert proc.stdout is not None
    for raw in proc.stdout:
        line = raw.strip()
        if line and on_line:
            on_line(line)
    return proc.wait()


def execute_pipeline(target_date: Optional[str] = None, lines_text: str = "", do_grade: bool = True) -> None:
    with STATE.lock:
        if STATE.running:
            return
        STATE.running = True
        STATE.error = ""
        STATE.log = []

    try:
        py = sys.executable
        if py.lower().endswith("pythonw.exe"):
            cand = py[:-5] + ".exe"
            if os.path.exists(cand):
                py = cand

        STATE.set("Checking ESPN NBA schedule...", 10, "Checking today's NBA slate...")
        if not target_date:
            target_date, label = detect_slate_date()
        else:
            target_date = re.sub(r"[^0-9]", "", target_date)[:8]
            label = f"{target_date[:4]}-{target_date[4:6]}-{target_date[6:8]}"
        with STATE.lock:
            STATE.target_date = target_date
            STATE.slate_label = label
        STATE.set(f"Slate selected: {label}", 18, f"Using slate {target_date} ({label})")

        date_fmt = f"{target_date[:4]}-{target_date[4:6]}-{target_date[6:]}"
        out_md = os.path.join(REPORTS_DIR, f"{date_fmt}.md")
        out_json = os.path.join(REPORTS_DIR, f"{date_fmt}.json")
        out_html = os.path.join(REPORTS_DIR, f"{date_fmt}.html")

        # Mode A: Quick-paste custom lines
        if lines_text and lines_text.strip():
            paste_path = os.path.join(BASE_DIR, "paste_lines.txt")
            with open(paste_path, "w", encoding="utf-8") as f:
                f.write(lines_text.strip() + "\n")
            STATE.set("Running custom pasted lines + 10K sim...", 45, "Saved paste_lines.txt")
            cmd_model = [
                py, MODEL_SCRIPT,
                "--lines-file", paste_path,
                "--date", target_date,
                "--output-md", out_md,
                "--output-json", out_json,
                "--output-html", out_html,
            ]
        else:
            # Choose matching board or auto-build from live Kalshi & Polymarket
            use_board = DEFAULT_BOARD
            board_date = ""
            if os.path.exists(DEFAULT_BOARD):
                try:
                    board_date = str(json.load(open(DEFAULT_BOARD, encoding="utf-8")).get("target_date") or "")
                except Exception:
                    board_date = ""

            if board_date == target_date:
                STATE.set("Fetching live Kalshi & Polymarket odds...", 22, "Updating daily_board.json with live Kalshi & Polymarket quotes...")

                def on_fetch_line(ln: str) -> None:
                    if "[PROG] Kalshi" in ln:
                        m = re.search(r"(\d+)/(\d+)", ln)
                        if m:
                            pct = 22 + int(24 * int(m.group(1)) / max(int(m.group(2)), 1))
                            STATE.set(f"Fetching Kalshi odds ({m.group(1)}/{m.group(2)})...", pct, ln.replace("[PROG] ", ""))
                    elif "[PROG] Polymarket" in ln:
                        m = re.search(r"(\d+)/(\d+)", ln)
                        if m:
                            pct = 46 + int(12 * int(m.group(1)) / max(int(m.group(2)), 1))
                            STATE.set(f"Fetching Polymarket odds ({m.group(1)}/{m.group(2)})...", pct, ln.replace("[PROG] ", ""))
                    elif any(k in ln for k in ("[ODDS-API]", "[LIVE]", "[DROP]", "Updated", "Fetched", "[WARN]")):
                        STATE.set(log_line=ln)

                rc_f = run_subprocess_stream(
                    [py, FETCH_SCRIPT, "--board", DEFAULT_BOARD, "--date", target_date, "--drop-estimated", "--auto-discover"],
                    on_line=on_fetch_line,
                )
                if rc_f != 0:
                    STATE.set(log_line=f"Warning: live odds fetch exited {rc_f}; continuing with cached board.")
            else:
                STATE.set("Discovering live Kalshi & Polymarket slate...", 32, f"Building live board for {target_date} from Kalshi & Polymarket...")
                auto_board = build_auto_board_from_kalshi(target_date)
                if auto_board:
                    use_board = auto_board
                    STATE.set(log_line=f"Auto-built board: {os.path.basename(auto_board)}")
                else:
                    STATE.set(log_line="No live Kalshi markets found for that date — falling back to daily_board.json.")

            STATE.set("Running 10,000-trial stability simulations...", 64, "Running ESPN injuries + 10K Monte Carlo + 10K stability ensemble...")
            cmd_model = [
                py, MODEL_SCRIPT,
                "--board", use_board,
                "--date", target_date,
                "--output-md", out_md,
                "--output-json", out_json,
                "--output-html", out_html,
            ]
            if do_grade:
                cmd_model.insert(2, "--grade")

        in_tb = {"active": False}

        def on_model_line(ln: str) -> None:
            if "Traceback (most recent call last):" in ln or "Exception:" in ln or "Error:" in ln:
                in_tb["active"] = True
            if in_tb["active"] or any(k in ln for k in ("Fetching ESPN", "Found ", "ESPN fetches:", "Saved ", "Graded ", "CORRELATION", "ERROR", "Traceback", "[WARN]")):
                STATE.set(log_line=ln)
            if "Found " in ln:
                STATE.set("Evaluating props & 10K simulations...", 74)
            if "ESPN fetches:" in ln:
                STATE.set("Building interactive HUD...", 92)

        rc = run_subprocess_stream(cmd_model, on_line=on_model_line)
        if rc != 0:
            raise RuntimeError(f"Model exited with code {rc}. Check log lines above.")

        # Read summary stats from generated JSON
        p_cnt, v_cnt, ab_cnt = 0, 0, 0
        if os.path.exists(out_json):
            data = json.load(open(out_json, encoding="utf-8"))
            props = data.get("props") or []
            p_cnt = len(props)
            v_cnt = sum(1 for x in props if x.get("line_source") == "verified")
            ab_cnt = sum(1 for x in props if x.get("grade") in ("A", "B"))

        unified_nba_html = os.path.join(REPORTS_DIR, "index.html")
        try:
            run_subprocess_stream([py, "-c", "from pathlib import Path; import sys; sys.path.insert(0, r'" + BASE_DIR + "'); import build_unified_sport_hud as b; b.write_all_unified((Path(r'" + REPORTS_DIR + "'),))"])
        except Exception:
            pass
        with STATE.lock:
            STATE.report_html = unified_nba_html if os.path.exists(unified_nba_html) else out_html
            STATE.props_count = p_cnt
            STATE.verified_count = v_cnt
            STATE.ab_count = ab_cnt
            STATE.run_id += 1
            STATE.last_run_et = datetime.now(ET_TZ).strftime("%I:%M:%S %p ET").lstrip("0")
        try:
            run_subprocess_stream([py, ALL_SCRIPT])
        except Exception:
            pass
        STATE.set("Ready!", 100, f"Done — {p_cnt} props ({v_cnt} live K/PM, {ab_cnt} Grade A/B) · All-Sports Hub synced.")
    except Exception as ex:
        with STATE.lock:
            STATE.error = str(ex)
        STATE.set("Error", 100, f"ERROR: {ex}")
    finally:
        with STATE.lock:
            STATE.running = False


def execute_nfl_pipeline(target_date: Optional[str] = None) -> None:
    with NFL_STATE.lock:
        if NFL_STATE.running:
            return
        NFL_STATE.running = True
        NFL_STATE.error = ""
        NFL_STATE.log = []

    try:
        py = sys.executable
        if py.lower().endswith("pythonw.exe"):
            cand = py[:-5] + ".exe"
            if os.path.exists(cand):
                py = cand

        clean_date = re.sub(r"[^0-9]", "", target_date or "")[:8]
        label = f"{clean_date[:4]}-{clean_date[4:6]}-{clean_date[6:8]}" if len(clean_date) == 8 else "Current NFL Slate"
        with NFL_STATE.lock:
            NFL_STATE.target_date = clean_date
            NFL_STATE.slate_label = label

        NFL_STATE.set("Fetching ESPN NFL slate & free Kalshi NFL lines...", 22, f"Starting NFL v1.0 for {label} (0 Odds API credits)...")
        cmd = [py, NFL_SCRIPT]
        if len(clean_date) == 8:
            cmd += ["--date", clean_date]

        def on_nfl_line(ln: str) -> None:
            NFL_STATE.set(log_line=ln)
            if "Game" in ln or "slate" in ln.lower():
                NFL_STATE.set("Computing Ridge SRS, weather & 10K key-number sims...", 52)
            elif "Kalshi" in ln or "prop" in ln.lower():
                NFL_STATE.set("Pricing free Kalshi NFL player props...", 76)
            elif "Saved" in ln:
                NFL_STATE.set("Rendering NFL HUD...", 92)

        rc = run_subprocess_stream(cmd, on_line=on_nfl_line)
        if rc != 0:
            raise RuntimeError(f"NFL model exited with code {rc}. Check log lines above.")

        nfl_json = os.path.join(REPORTS_DIR, "nfl_latest.json")
        nfl_html = os.path.join(REPORTS_DIR, "nfl_index.html")
        g_cnt, p_cnt, ab_cnt = 0, 0, 0
        if os.path.exists(nfl_json):
            data = json.load(open(nfl_json, encoding="utf-8"))
            games = data.get("game_lines") or []
            props = data.get("props") or []
            g_cnt = len(set(x.get("event_id") for x in games if x.get("event_id"))) or len(games)
            p_cnt = len(props)
            ab_cnt = sum(1 for x in props if x.get("grade") in ("A", "B"))
            if data.get("target_date"):
                d_raw = re.sub(r"[^0-9]", "", str(data.get("target_date")))[:8]
                wk = str(data.get("week_label") or "").strip()
                if len(d_raw) == 8:
                    with NFL_STATE.lock:
                        NFL_STATE.target_date = d_raw
                        NFL_STATE.slate_label = f"{wk} ({d_raw[:4]}-{d_raw[4:6]}-{d_raw[6:8]})" if wk else f"{d_raw[:4]}-{d_raw[4:6]}-{d_raw[6:8]}"

        try:
            run_subprocess_stream([py, "-c", "from pathlib import Path; import sys; sys.path.insert(0, r'" + BASE_DIR + "'); import build_unified_sport_hud as b; b.write_all_unified((Path(r'" + REPORTS_DIR + "'),))"])
        except Exception:
            pass
        with NFL_STATE.lock:
            NFL_STATE.report_html = nfl_html
            NFL_STATE.props_count = p_cnt
            NFL_STATE.verified_count = g_cnt
            NFL_STATE.ab_count = ab_cnt
            NFL_STATE.run_id += 1
            NFL_STATE.last_run_et = datetime.now(ET_TZ).strftime("%I:%M:%S %p ET").lstrip("0")
        try:
            run_subprocess_stream([py, ALL_SCRIPT])
        except Exception:
            pass
        NFL_STATE.set("Ready!", 100, f"Done — {g_cnt} NFL games, {p_cnt} free Kalshi props ({ab_cnt} A/B) · All-Sports Hub synced.")
    except Exception as ex:
        with NFL_STATE.lock:
            NFL_STATE.error = str(ex)
        NFL_STATE.set("Error", 100, f"ERROR: {ex}")
    finally:
        with NFL_STATE.lock:
            NFL_STATE.running = False


def execute_nhl_pipeline(target_date: Optional[str] = None, no_odds_api: bool = False) -> None:
    with NHL_STATE.lock:
        if NHL_STATE.running:
            return
        NHL_STATE.running = True
        NHL_STATE.error = ""
        NHL_STATE.log = []

    try:
        py = sys.executable
        if py.lower().endswith("pythonw.exe"):
            cand = py[:-5] + ".exe"
            if os.path.exists(cand):
                py = cand

        clean_date = re.sub(r"[^0-9]", "", target_date or "")[:8]
        label = f"{clean_date[:4]}-{clean_date[4:6]}-{clean_date[6:8]}" if len(clean_date) == 8 else "Next Active NHL Slate"
        with NHL_STATE.lock:
            NHL_STATE.target_date = clean_date
            NHL_STATE.slate_label = label

        NHL_STATE.set("Syncing NHL schedule, MoneyPuck & Kalshi...", 22, f"Starting NHL v1.0 for {label} (0 Odds API credits)...")
        cmd = [py, NHL_SCRIPT]
        if len(clean_date) == 8:
            cmd += ["--date", clean_date]
        if no_odds_api:
            cmd += ["--no-odds-api"]

        def on_nhl_line(ln: str) -> None:
            NHL_STATE.set(log_line=ln)
            if "MoneyPuck" in ln:
                NHL_STATE.set("Loading MoneyPuck 5v5/PP/Goalie rates...", 45)
            elif "Ridge SRS" in ln or "Kalshi" in ln:
                NHL_STATE.set("Simulating NHL game lines (10K trials)...", 68)
            elif "prop sims" in ln:
                NHL_STATE.set("Running 10K-15K TOI, SOG & Saves sims...", 82)
            elif "Saved" in ln:
                NHL_STATE.set("Rendering NHL HUD...", 94)

        rc = run_subprocess_stream(cmd, on_line=on_nhl_line)
        if rc != 0:
            raise RuntimeError(f"NHL model exited with code {rc}. Check log lines above.")

        nhl_json = os.path.join(REPORTS_DIR, "nhl_latest.json")
        nhl_html = os.path.join(REPORTS_DIR, "nhl_index.html")
        g_cnt, p_cnt, ab_cnt = 0, 0, 0
        if os.path.exists(nhl_json):
            data = json.load(open(nhl_json, encoding="utf-8"))
            g_cnt = int(data.get("slate_games_count") or 0)
            props = data.get("props") or []
            p_cnt = len(props)
            ab_cnt = sum(1 for x in props if x.get("grade") in ("A", "B"))
            if data.get("target_date"):
                d_raw = re.sub(r"[^0-9]", "", str(data.get("target_date")))[:8]
                if len(d_raw) == 8:
                    with NHL_STATE.lock:
                        NHL_STATE.target_date = d_raw
                        NHL_STATE.slate_label = str(data.get("slate_label") or f"{d_raw[:4]}-{d_raw[4:6]}-{d_raw[6:8]}")

        try:
            run_subprocess_stream([py, "-c", "from pathlib import Path; import sys; sys.path.insert(0, r'" + BASE_DIR + "'); import build_unified_sport_hud as b; b.write_all_unified((Path(r'" + REPORTS_DIR + "'),))"])
        except Exception:
            pass
        with NHL_STATE.lock:
            NHL_STATE.report_html = nhl_html
            NHL_STATE.props_count = p_cnt
            NHL_STATE.verified_count = g_cnt
            NHL_STATE.ab_count = ab_cnt
            NHL_STATE.run_id += 1
            NHL_STATE.last_run_et = datetime.now(ET_TZ).strftime("%I:%M:%S %p ET").lstrip("0")
        try:
            run_subprocess_stream([py, ALL_SCRIPT])
        except Exception:
            pass
        NHL_STATE.set("Ready!", 100, f"Done — {g_cnt} NHL games, {p_cnt} props ({ab_cnt} A/B) · All-Sports Hub synced.")
    except Exception as ex:
        with NHL_STATE.lock:
            NHL_STATE.error = str(ex)
        NHL_STATE.set("Error", 100, f"ERROR: {ex}")
    finally:
        with NHL_STATE.lock:
            NHL_STATE.running = False


def execute_cbb_pipeline(target_date: Optional[str] = None, use_odds_api: bool = True) -> None:
    with CBB_STATE.lock:
        if CBB_STATE.running:
            return
        CBB_STATE.running = True
        CBB_STATE.error = ""
        CBB_STATE.log = []

    try:
        py = sys.executable
        if py.lower().endswith("pythonw.exe"):
            cand = py[:-5] + ".exe"
            if os.path.exists(cand):
                py = cand

        clean_date = re.sub(r"[^0-9]", "", target_date or "")[:8]
        label = f"{clean_date[:4]}-{clean_date[4:6]}-{clean_date[6:8]}" if len(clean_date) == 8 else "Today's D1 CBB Slate"
        with CBB_STATE.lock:
            CBB_STATE.target_date = clean_date
            CBB_STATE.slate_label = label

        CBB_STATE.set("Loading BartTorvik, ESPN & live CBB books...", 24, f"Starting CBB v3.0 for {label}...")
        cmd = [py, CBB_SCRIPT, "--scope", "all"]
        if len(clean_date) == 8:
            cmd += ["--date", clean_date]
        if use_odds_api:
            cmd += ["--odds-api"]

        def on_cbb_line(ln: str) -> None:
            CBB_STATE.set(log_line=ln)
            if "BRACKET" in ln:
                CBB_STATE.set("Updating March Madness Bracket Sim...", 86)
            elif "CBB v3.0" in ln:
                CBB_STATE.set("Finalizing CBB game lines & HUD...", 93)

        rc = run_subprocess_stream(cmd, on_line=on_cbb_line)
        if rc != 0:
            raise RuntimeError(f"CBB model exited with code {rc}. Check log lines above.")

        cbb_json = os.path.join(REPORTS_DIR, "cbb_latest.json")
        cbb_html = os.path.join(REPORTS_DIR, "cbb_index.html")
        g_cnt, gl_cnt, ab_cnt = 0, 0, 0
        if os.path.exists(cbb_json):
            data = json.load(open(cbb_json, encoding="utf-8"))
            g_cnt = len(data.get("games") or [])
            gls = data.get("game_lines") or []
            gl_cnt = len(gls)
            ab_cnt = sum(1 for x in gls if x.get("grade") in ("A", "B"))
            if data.get("target_date") or data.get("date"):
                d_raw = re.sub(r"[^0-9]", "", str(data.get("target_date") or data.get("date")))[:8]
                if len(d_raw) == 8:
                    with CBB_STATE.lock:
                        CBB_STATE.target_date = d_raw
                        CBB_STATE.slate_label = str(data.get("slate_label") or f"{d_raw[:4]}-{d_raw[4:6]}-{d_raw[6:8]}")

        try:
            run_subprocess_stream([py, "-c", "from pathlib import Path; import sys; sys.path.insert(0, r'" + BASE_DIR + "'); import build_unified_sport_hud as b; b.write_all_unified((Path(r'" + REPORTS_DIR + "'),))"])
        except Exception:
            pass
        with CBB_STATE.lock:
            CBB_STATE.report_html = cbb_html
            CBB_STATE.props_count = gl_cnt
            CBB_STATE.verified_count = g_cnt
            CBB_STATE.ab_count = ab_cnt
            CBB_STATE.run_id += 1
            CBB_STATE.last_run_et = datetime.now(ET_TZ).strftime("%I:%M:%S %p ET").lstrip("0")
        try:
            run_subprocess_stream([py, ALL_SCRIPT])
        except Exception:
            pass
        CBB_STATE.set("Ready!", 100, f"Done — {g_cnt} D1 games, {gl_cnt} game lines ({ab_cnt} A/B) · All-Sports Hub synced.")
    except Exception as ex:
        with CBB_STATE.lock:
            CBB_STATE.error = str(ex)
        CBB_STATE.set("Error", 100, f"ERROR: {ex}")
    finally:
        with CBB_STATE.lock:
            CBB_STATE.running = False


SHELL_HTML = r"""<!doctype html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>GreenCheck Props — Live NBA Odds</title>
<style>
  :root { --bg:#070B14; --elev:#0C1220; --card:rgba(17,25,42,0.92); --inset:#1A243A; --border:#24324B; --text:#F4F7FC; --muted:#9AA9C2; --emerald:#22E3A0; --blue:#38BDF8; --violet:#A78BFA; --red:#FB7185; }
  * { box-sizing:border-box; }
  html, body { margin:0; height:100%; background:radial-gradient(800px 300px at 15% 0%, rgba(34,227,160,0.08), transparent 60%), radial-gradient(700px 300px at 90% 0%, rgba(167,139,250,0.10), transparent 60%), var(--bg); color:var(--text); font-family:Inter,-apple-system,Segoe UI,Roboto,sans-serif; overflow:hidden; display:flex; flex-direction:column; }
  .bar { min-height:44px; flex-shrink:0; background:rgba(12,18,32,0.95); backdrop-filter:blur(10px); border-bottom:1px solid var(--border); display:flex; align-items:center; justify-content:space-between; flex-wrap:wrap; padding:5px 10px; gap:6px; }
  .left, .right { display:flex; align-items:center; gap:5px; min-width:0; flex-wrap:wrap; }
  .logo { width:24px; height:24px; border-radius:6px; background:linear-gradient(135deg,#22E3A0,#38BDF8); display:grid; place-items:center; flex-shrink:0; box-shadow:0 3px 12px rgba(34,227,160,0.3); }
  .logo svg { width:14px; height:14px; stroke:#05221A; stroke-width:3; fill:none; }
  .title { font-weight:800; font-size:12.5px; white-space:nowrap; }
  .status { font-size:11px; color:var(--muted); white-space:nowrap; overflow:hidden; text-overflow:ellipsis; display:flex; align-items:center; gap:5px; max-width:210px; }
  .dot { width:7px; height:7px; border-radius:50%; background:var(--emerald); flex-shrink:0; }
  .dot.spin { background:#F59E0B; animation:pulse 1s infinite; }
  .dot.err { background:var(--red); }
  @keyframes pulse { 0%,100%{opacity:1} 50%{opacity:.35} }
  input[type=date] { background:var(--inset); color:var(--text); border:1px solid #334155; border-radius:6px; padding:3px 6px; font-size:11px; color-scheme:dark; }
  button { border:none; border-radius:6px; padding:4px 8px; font-size:11px; font-weight:700; cursor:pointer; white-space:nowrap; }
  .btn-p { background:linear-gradient(135deg,#22E3A0,#38BDF8); color:#05221A; }
  .btn-p:disabled { opacity:.5; cursor:default; }
  .btn-live { background:rgba(251,113,133,0.16); color:#FDA4AF; border:1px solid rgba(251,113,133,0.42); }
  .btn-live:hover { background:rgba(251,113,133,0.25); }
  .btn-s { background:var(--inset); color:var(--text); border:1px solid #334155; }
  .btn-q { background:transparent; color:var(--muted); border:1px solid var(--border); }
  .btn-q:hover { color:#FDA4AF; border-color:var(--red); }
  .btn-auto { background:var(--inset); color:var(--muted); border:1px solid #334155; font-size:10.5px; padding:4px 7px; }
  .btn-auto.on { background:rgba(34,227,160,0.16); color:#6EE7B7; border-color:rgba(34,227,160,0.48); }
  .sport-seg { display:flex; align-items:center; background:var(--inset); border:1px solid #334155; border-radius:7px; padding:2px; gap:2px; flex-shrink:0; }
  .sport-btn { background:transparent; color:var(--muted); border:none; border-radius:5px; padding:3px 8px; font-size:11px; font-weight:800; letter-spacing:.02em; cursor:pointer; }
  .sport-btn.active { background:linear-gradient(135deg,#22E3A0,#38BDF8); color:#05221A; box-shadow:0 2px 8px rgba(34,227,160,0.25); }
  body.theme-nba .bar { background:linear-gradient(90deg,rgba(12,35,64,0.97),rgba(7,19,38,0.96) 55%,rgba(35,97,146,0.45)); border-bottom:2px solid #78BE20; }
  body.theme-nba .sport-btn.active { background:linear-gradient(135deg,#78BE20,#236192); color:#F8FAFC; }
  body.theme-nba .btn-p { background:linear-gradient(135deg,#78BE20,#236192); color:#F8FAFC; }
  body.theme-nfl .bar { background:linear-gradient(90deg,rgba(0,51,141,0.96),rgba(6,13,28,0.96) 55%,rgba(198,12,48,0.45)); border-bottom:2px solid #C60C30; }
  body.theme-nfl .sport-btn.active { background:linear-gradient(135deg,#00338D,#C60C30); color:#F8FAFC; }
  body.theme-nfl .btn-p { background:linear-gradient(135deg,#00338D,#C60C30); color:#F8FAFC; }
  body.theme-nhl .bar { background:linear-gradient(90deg,rgba(0,48,135,0.97),rgba(4,12,28,0.96) 56%,rgba(255,184,28,0.34)); border-bottom:2px solid #FFB81C; }
  body.theme-nhl .sport-btn.active { background:linear-gradient(135deg,#003087,#FFB81C); color:#F8FAFC; }
  body.theme-nhl .btn-p { background:linear-gradient(135deg,#003087,#FFB81C); color:#F8FAFC; }
  body.theme-cbb .bar { background:linear-gradient(90deg,rgba(0,14,47,0.98),rgba(5,12,28,0.96) 56%,rgba(228,0,43,0.42)); border-bottom:2px solid #E4002B; }
  body.theme-cbb .sport-btn.active { background:linear-gradient(135deg,#000E2F,#E4002B); color:#F8FAFC; }
  body.theme-cbb .btn-p { background:linear-gradient(135deg,#000E2F,#E4002B); color:#F8FAFC; }
  body.theme-all .bar { background:linear-gradient(90deg,rgba(12,35,64,0.95),rgba(10,16,30,0.96) 50%,rgba(0,51,141,0.65)); border-bottom:2px solid #22E3A0; }
  .crest-sm { width:16px; height:16px; object-fit:contain; vertical-align:middle; margin-right:3px; }
  .nba-only.hide { display:none; }
  .stage { position:relative; flex:1; min-height:0; }
  iframe { width:100%; height:100%; border:none; background:var(--bg); display:none; }
  iframe.show { display:block; }
  .loader { position:absolute; inset:0; display:flex; align-items:center; justify-content:center; padding:24px; background:var(--bg); }
  .loader.hide { display:none; }
  .lcard { width:560px; max-width:95vw; background:var(--card); border:1px solid var(--border); border-radius:16px; padding:26px; box-shadow:0 20px 60px rgba(0,0,0,0.45); }
  .lcard h2 { margin:0 0 6px; font-size:20px; display:flex; align-items:center; gap:10px; }
  .sub { color:var(--muted); font-size:13px; margin-bottom:16px; }
  .ptrack { height:9px; border-radius:999px; background:var(--inset); overflow:hidden; margin-bottom:10px; }
  .pfill { height:100%; width:8%; background:linear-gradient(90deg,#10B981,#34D399); border-radius:999px; transition:width .35s ease; }
  .stxt { font-size:13px; font-weight:700; color:var(--emerald); margin-bottom:12px; }
  .log { background:var(--bg); border:1px solid var(--border); border-radius:10px; padding:10px 12px; font-family:ui-monospace,Menlo,Consolas,monospace; font-size:11.5px; color:#CBD5E1; height:150px; overflow-y:auto; line-height:1.5; white-space:pre-wrap; }
  .modal-bg { position:fixed; inset:0; background:rgba(3,6,14,.75); display:none; align-items:center; justify-content:center; z-index:50; }
  .modal-bg.open { display:flex; }
  .modal { width:520px; max-width:94vw; background:var(--card); border:1px solid #334155; border-radius:14px; padding:20px; display:flex; flex-direction:column; gap:10px; }
  textarea { width:100%; background:var(--bg); color:var(--text); border:1px solid #334155; border-radius:9px; padding:10px; font-family:ui-monospace,Menlo,Consolas,monospace; font-size:12.5px; }
</style>
</head>
<body class="theme-nba">
  <div class="bar">
    <div class="left">
      <div class="logo" id="brandLogo"><img src="https://a.espncdn.com/i/teamlogos/nba/500/min.png" style="width:20px;height:20px;object-fit:contain" alt="MIN"></div>
      <span class="title">GreenCheck Props</span>
      <div class="sport-seg" role="tablist" aria-label="Sport switcher">
        <button class="sport-btn" id="tabAll" onclick="switchSport('all')">ALL</button>
        <button class="sport-btn active" id="tabNba" onclick="switchSport('nba')"><img class="crest-sm" src="https://a.espncdn.com/i/teamlogos/nba/500/min.png" alt="">NBA</button>
        <button class="sport-btn" id="tabNfl" onclick="switchSport('nfl')"><img class="crest-sm" src="https://a.espncdn.com/i/teamlogos/nfl/500/buf.png" alt="">NFL</button>
        <button class="sport-btn" id="tabNhl" onclick="switchSport('nhl')"><img class="crest-sm" src="https://a.espncdn.com/i/teamlogos/nhl/500/buf.png" alt="">NHL</button>
        <button class="sport-btn" id="tabCbb" onclick="switchSport('cbb')"><img class="crest-sm" src="https://a.espncdn.com/i/teamlogos/ncaa/500/41.png" alt="">CBB</button>
      </div>
      <span class="status"><span class="dot spin" id="dot"></span><span id="statusTxt">Starting live odds &amp; 10K simulation...</span></span>
    </div>
    <div class="right">
      <input id="globalQ" placeholder="Search all..." style="background:var(--inset);color:var(--text);border:1px solid #334155;border-radius:6px;padding:3px 7px;font-size:11px;width:108px" oninput="runGlobalSearch()" title="Search any player or team across NBA, NFL, NHL &amp; CBB">
      <button class="btn-s" id="onlyABtn" onclick="openGlobalGradeA()" title="View all Grade A plays across NBA, NFL, NHL &amp; CBB">★ A</button>
      <input type="date" id="datePick" title="Select slate date">
      <button class="btn-live" onclick="openLiveModal()" title="Check live in-game / halftime projections">● Live</button>
      <button class="btn-s nba-only" onclick="pretipFreeSync()" title="Refresh Kalshi/Polymarket lines, starters &amp; referee crews (0 Odds API credits)">Pre-Tip</button>
      <button class="btn-s" onclick="captureClosing()" title="Snapshot free Kalshi/Polymarket closing lines &amp; CLV (0 credits)">CLV</button>
      <button class="btn-s" id="pubBtn" onclick="publishLive()" title="Sync &amp; deploy live website to Vercel (zero secrets)">Publish Live</button>
      <button class="btn-s nba-only" onclick="openRunLines()" title="Paste custom lines">Custom</button>
      <button class="btn-s" onclick="openSettings()" title="Discord webhook alerts">Alerts</button>
      <button class="btn-auto" id="autoBtn" onclick="toggleAutoRefresh()" title="Auto-refresh free odds every 15 min (0 Odds API credits)">Auto: OFF</button>
      <button class="btn-p" id="refreshBtn" onclick="triggerRefresh()">↻ Refresh</button>
      <button class="btn-q" onclick="quitApp()" title="Shut down local app server">Quit</button>
    </div>
  </div>
  <div class="stage">
    <iframe id="hud" src="about:blank"></iframe>
    <div class="loader" id="loader">
      <div class="lcard">
        <h2><div class="logo" style="width:32px;height:32px"><svg viewBox="0 0 24 24"><polyline points="20 6 9 17 4 12"/></svg></div>GreenCheckBets AI Predictions Model</h2>
        <div class="sub" style="line-height:1.5;color:#CBD5E1;font-size:12.5px">A casual betting companion built to help everyone spot high-value lines, track smart plays, and become sharper, more confident bettors. Re-priced daily by predictive probability models so you only see verified positive expected value (+EV). Welcome my friends, and good luck!</div>
        <div class="ptrack"><div class="pfill" id="pfill"></div></div>
        <div class="stxt" id="stageTxt">Initializing...</div>
        <div class="log" id="logBox"></div>
        <div style="display:flex;justify-content:flex-end;margin-top:10px">
          <button class="btn-s" id="showLastBtn" onclick="const h=document.getElementById('hud');h.src='/hud?t='+Date.now();h.classList.add('show');document.getElementById('loader').classList.add('hide');">View Last Saved Board While Loading →</button>
        </div>
      </div>
    </div>
  </div>
  <div class="modal-bg" id="searchBg" onclick="if(event.target===this)this.classList.remove('open')">
    <div class="modal" style="width:680px;max-height:82vh">
      <div style="display:flex;justify-content:space-between;align-items:center"><strong id="searchTitle">Cross-Sport Search</strong><button class="btn-q" onclick="document.getElementById('searchBg').classList.remove('open')">×</button></div>
      <div id="searchBody" style="overflow-y:auto;max-height:66vh;font-size:12.5px"></div>
    </div>
  </div>
  <div class="modal-bg" id="linesBg" onclick="if(event.target===this)this.classList.remove('open')">
    <div class="modal">
      <div style="display:flex;justify-content:space-between;align-items:center"><strong>Run Custom Lines Immediately</strong><button class="btn-q" onclick="document.getElementById('linesBg').classList.remove('open')">×</button></div>
      <div style="font-size:12px;color:var(--muted)">Paste one prop per line (supports <code>-110/-110</code>, <code>prizepicks</code>, and <code>@capper</code> tags):</div>
      <textarea id="linesArea" rows="7" placeholder="Jalen Brunson PTS 24.5 -117/+113&#10;Victor Wembanyama REB 11.5 -122/+117&#10;Nikola Jokic PRA 44.5 prizepicks"></textarea>
      <div style="display:flex;gap:8px;justify-content:flex-end">
        <button class="btn-s" onclick="document.getElementById('linesBg').classList.remove('open')">Cancel</button>
        <button class="btn-p" onclick="runCustomLines()">Run 10K Model</button>
      </div>
    </div>
  </div>
  <div class="modal-bg" id="liveBg" onclick="if(event.target===this)this.classList.remove('open')">
    <div class="modal" style="width:680px">
      <div style="display:flex;justify-content:space-between;align-items:center"><strong>Live In-Game / Halftime Projections</strong><button class="btn-q" onclick="document.getElementById('liveBg').classList.remove('open')">×</button></div>
      <div id="liveOut" class="log" style="height:260px">Checking ESPN for live in-progress NBA games...</div>
      <div style="display:flex;justify-content:flex-end;gap:8px"><button class="btn-s" onclick="document.getElementById('liveBg').classList.remove('open')">Close</button><button class="btn-live" onclick="runLiveCheck()">↻ Refresh Live</button></div>
    </div>
  </div>
  <div class="modal-bg" id="setBg" onclick="if(event.target===this)this.classList.remove('open')">
    <div class="modal">
      <div style="display:flex;justify-content:space-between;align-items:center"><strong>Discord Webhook Alerts</strong><button class="btn-q" onclick="document.getElementById('setBg').classList.remove('open')">×</button></div>
      <div style="font-size:12px;color:var(--muted)">Paste a Discord channel webhook URL to receive automatic clean pick alerts (saved locally in <code>secrets.json</code>):</div>
      <input type="text" id="whInput" placeholder="https://discord.com/api/webhooks/..." style="width:100%;background:var(--bg);color:var(--text);border:1px solid #344768;border-radius:9px;padding:9px 11px;font-size:12.5px">
      <div id="whMsg" style="font-size:12px;color:var(--emerald)"></div>
      <div style="display:flex;justify-content:flex-end;gap:8px"><button class="btn-s" onclick="document.getElementById('setBg').classList.remove('open')">Cancel</button><button class="btn-p" onclick="saveWebhook()">Save Alert URL</button></div>
    </div>
  </div>
<script>
let lastLoadedRun = 0;
let lastLoadedNflRun = -1;
let lastLoadedNhlRun = -1;
let lastLoadedCbbRun = -1;
let activeSport = 'nba';
let autoOn = localStorage.getItem('gc_auto15') === '1';
let autoSecs = 900;
function updateAutoBtn() {
  const b = document.getElementById('autoBtn');
  if (!b) return;
  b.classList.toggle('on', autoOn);
  const mm = String(Math.floor(autoSecs / 60)).padStart(2, '0');
  const ss = String(autoSecs % 60).padStart(2, '0');
  b.textContent = autoOn ? `Auto: ${mm}:${ss}` : 'Auto 15m: OFF';
}
function toggleAutoRefresh() {
  autoOn = !autoOn;
  localStorage.setItem('gc_auto15', autoOn ? '1' : '0');
  autoSecs = 900;
  updateAutoBtn();
}
setInterval(() => {
  if (!autoOn) return;
  autoSecs -= 1;
  if (autoSecs <= 0) {
    autoSecs = 900;
    if (activeSport === 'all') {
      fetch('/api/all/run', { method:'POST' }).then(() => { document.getElementById('hud').src = '/all?t=' + Date.now(); }).catch(()=>{});
    } else if (activeSport === 'nfl') {
      const dp = document.getElementById('datePick').value;
      fetch('/api/nfl/run', { method:'POST', headers:{'Content-Type':'application/json'}, body:JSON.stringify({ date: dp ? dp.replace(/-/g,'') : '' }) }).then(() => poll()).catch(()=>{});
    } else if (activeSport === 'nhl') {
      const dp = document.getElementById('datePick').value;
      fetch('/api/nhl/run', { method:'POST', headers:{'Content-Type':'application/json'}, body:JSON.stringify({ date: dp ? dp.replace(/-/g,'') : '', no_odds_api: true }) }).then(() => poll()).catch(()=>{});
    } else if (activeSport === 'cbb') {
      const dp = document.getElementById('datePick').value;
      fetch('/api/cbb/run', { method:'POST', headers:{'Content-Type':'application/json'}, body:JSON.stringify({ date: dp ? dp.replace(/-/g,'') : '', use_odds_api: true }) }).then(() => poll()).catch(()=>{});
    } else {
      const dp = document.getElementById('datePick').value.replaceAll('-', '');
      fetch('/api/pretip', { method:'POST', headers:{'Content-Type':'application/json'}, body:JSON.stringify({ date: dp }) }).then(() => poll()).catch(()=>{});
    }
  }
  updateAutoBtn();
}, 1000);
function openRunLines() { document.getElementById('linesBg').classList.add('open'); }
function switchSport(sport) {
  if (sport === activeSport) return;
  activeSport = sport;
  document.getElementById('tabAll').classList.toggle('active', sport === 'all');
  document.getElementById('tabNba').classList.toggle('active', sport === 'nba');
  document.getElementById('tabNfl').classList.toggle('active', sport === 'nfl');
  document.getElementById('tabNhl').classList.toggle('active', sport === 'nhl');
  document.getElementById('tabCbb').classList.toggle('active', sport === 'cbb');
  document.body.className = sport === 'nfl' ? 'theme-nfl' : (sport === 'nhl' ? 'theme-nhl' : (sport === 'cbb' ? 'theme-cbb' : (sport === 'all' ? 'theme-all' : 'theme-nba')));
  const bl = document.getElementById('brandLogo');
  if (bl) bl.innerHTML = sport === 'nfl'
    ? '<img src="https://a.espncdn.com/i/teamlogos/nfl/500/buf.png" style="width:20px;height:20px;object-fit:contain" alt="BUF">'
    : sport === 'nhl'
    ? '<img src="https://a.espncdn.com/i/teamlogos/nhl/500/buf.png" style="width:20px;height:20px;object-fit:contain" alt="BUF">'
    : sport === 'cbb'
    ? '<img src="https://a.espncdn.com/i/teamlogos/ncaa/500/41.png" style="width:20px;height:20px;object-fit:contain" alt="UCONN">'
    : sport === 'all'
    ? '<svg viewBox="0 0 24 24" style="width:16px;height:16px;stroke:#05221A;stroke-width:3;fill:none"><polyline points="20 6 9 17 4 12"/></svg>'
    : '<img src="https://a.espncdn.com/i/teamlogos/nba/500/min.png" style="width:20px;height:20px;object-fit:contain" alt="MIN">';
  document.querySelectorAll('.nba-only').forEach(el => el.classList.toggle('hide', sport !== 'nba'));
  document.title = sport === 'all' ? 'GreenCheck Props — All Sports Hub' : (sport === 'nfl' ? 'GreenCheck Props — Live NFL Odds' : (sport === 'nhl' ? 'GreenCheck Props — Live NHL Odds' : (sport === 'cbb' ? 'GreenCheck Props — CBB Huskies Edition' : 'GreenCheck Props — Live NBA Odds')));
  const hud = document.getElementById('hud');
  const loader = document.getElementById('loader');
  if (sport === 'all') {
    hud.src = '/all?t=' + Date.now();
    hud.classList.add('show');
    loader.classList.add('hide');
    document.getElementById('statusTxt').textContent = 'All-Sports Hub (NBA + NFL + NHL + CBB · Portfolio Guard · Steam · Copula SGP)';
  } else if (sport === 'nba') {
    hud.src = '/hud?t=' + Date.now();
    hud.classList.add('show');
    loader.classList.add('hide');
  } else if (sport === 'cbb') {
    lastLoadedCbbRun = -1;
    document.getElementById('datePick').value = '';
    hud.classList.remove('show');
    loader.classList.remove('hide');
  } else if (sport === 'nhl') {
    lastLoadedNhlRun = -1;
    document.getElementById('datePick').value = '';
    hud.classList.remove('show');
    loader.classList.remove('hide');
  } else {
    lastLoadedNflRun = -1;
    document.getElementById('datePick').value = '';
    hud.classList.remove('show');
    loader.classList.remove('hide');
  }
  poll();
}
function openLiveModal() { document.getElementById('liveBg').classList.add('open'); runLiveCheck(); }
async function runLiveCheck() {
  const box = document.getElementById('liveOut');
  box.textContent = `Checking ESPN live ${activeSport.toUpperCase()} box scores...`;
  try {
    const r = await fetch('/api/live', { method:'POST', headers:{'Content-Type':'application/json'}, body:JSON.stringify({ sport: activeSport }) });
    const d = await r.json();
    box.textContent = d.output || `No live (in-progress) ${activeSport.toUpperCase()} games right now.`;
  } catch (e) { box.textContent = 'Error checking live games.'; }
}
async function openSettings() {
  document.getElementById('setBg').classList.add('open');
  document.getElementById('whMsg').textContent = '';
  try {
    const r = await fetch('/api/settings');
    const d = await r.json();
    document.getElementById('whInput').value = d.discord_webhook_url || '';
  } catch (e) {}
}
async function saveWebhook() {
  const url = document.getElementById('whInput').value.trim();
  const r = await fetch('/api/settings', { method:'POST', headers:{'Content-Type':'application/json'}, body:JSON.stringify({ discord_webhook_url: url }) });
  const d = await r.json();
  document.getElementById('whMsg').textContent = d.ok ? 'Saved! Alerts will push automatically on runs.' : (d.error || 'Error saving.');
}
async function triggerRefresh() {
  if (activeSport === 'all') {
    document.getElementById('statusTxt').textContent = 'Refreshing All-Sports Hub (0 credits)...';
    await fetch('/api/all/run', { method:'POST' });
    document.getElementById('hud').src = '/all?t=' + Date.now();
    document.getElementById('statusTxt').textContent = 'All-Sports Hub updated (0 Odds API credits)';
    return;
  }
  const dp = document.getElementById('datePick').value;
  document.getElementById('loader').classList.remove('hide');
  document.getElementById('hud').classList.remove('show');
  const url = activeSport === 'nfl' ? '/api/nfl/run' : (activeSport === 'nhl' ? '/api/nhl/run' : (activeSport === 'cbb' ? '/api/cbb/run' : '/api/run'));
  await fetch(url, { method:'POST', headers:{'Content-Type':'application/json'}, body:JSON.stringify({ date: dp ? dp.replace(/-/g,'') : '' }) });
  poll();
}
async function runCustomLines() {
  const txt = document.getElementById('linesArea').value.trim();
  if (!txt) return;
  document.getElementById('linesBg').classList.remove('open');
  document.getElementById('loader').classList.remove('hide');
  document.getElementById('hud').classList.remove('show');
  const dp = document.getElementById('datePick').value;
  await fetch('/api/run', { method:'POST', headers:{'Content-Type':'application/json'}, body:JSON.stringify({ date: dp ? dp.replace(/-/g,'') : '', lines_text: txt }) });
  poll();
}
async function pretipFreeSync() {
  document.getElementById('loader').classList.remove('hide');
  const d = document.getElementById('datePick').value.replaceAll('-', '');
  await fetch('/api/pretip', { method: 'POST', headers: {'Content-Type':'application/json'}, body: JSON.stringify({date: d}) });
  poll();
}
async function captureClosing() {
  const dp = document.getElementById('datePick').value;
  document.getElementById('statusTxt').textContent = `Capturing ${activeSport.toUpperCase()} closing lines & CLV (0 credits)...`;
  await fetch('/api/closing', { method:'POST', headers:{'Content-Type':'application/json'}, body:JSON.stringify({ date: dp ? dp.replace(/-/g,'') : '', sport: activeSport }) });
  poll();
}
async function publishLive() {
  const b = document.getElementById('pubBtn');
  if (b) { b.disabled = true; b.textContent = 'Publishing...'; }
  document.getElementById('statusTxt').textContent = 'Syncing & deploying live website to Vercel...';
  try {
    const r = await fetch('/api/publish', { method:'POST' });
    const d = await r.json();
    document.getElementById('statusTxt').textContent = d.ok ? 'Published live to greencheck-sports.vercel.app!' : ('Publish error: ' + (d.error||'failed'));
  } catch (e) {
    document.getElementById('statusTxt').textContent = 'Publish request failed.';
  } finally {
    if (b) { b.disabled = false; b.textContent = 'Publish Live'; }
  }
}
async function quitApp() {
  try { await fetch('/api/quit', { method:'POST' }); } catch (e) {}
  document.body.innerHTML = '<div style="margin:auto;color:#94A3B8;font-size:15px">GreenCheck Props closed. You can close this window.</div>';
  setTimeout(() => window.close(), 300);
}
async function poll() {
  if (activeSport === 'all') return;
  try {
    const endpoint = activeSport === 'nfl' ? '/api/nfl/status' : (activeSport === 'nhl' ? '/api/nhl/status' : (activeSport === 'cbb' ? '/api/cbb/status' : '/api/status'));
    const r = await fetch(endpoint);
    const s = await r.json();
    const dot = document.getElementById('dot');
    const btn = document.getElementById('refreshBtn');
    const st = document.getElementById('statusTxt');
    document.getElementById('pfill').style.width = Math.max(5, s.progress || 0) + '%';
    document.getElementById('stageTxt').textContent = s.stage || '';
    const lb = document.getElementById('logBox');
    lb.textContent = (s.log || []).join('\n');
    lb.scrollTop = lb.scrollHeight;
    if (s.target_date && !document.getElementById('datePick').value) {
      const d = s.target_date;
      if (d.length === 8) document.getElementById('datePick').value = `${d.slice(0,4)}-${d.slice(4,6)}-${d.slice(6,8)}`;
    }
    btn.disabled = !!s.running;
    if (s.running) {
      dot.className = 'dot spin';
      st.textContent = s.stage || 'Running...';
      document.getElementById('stageTxt').style.color = '';
    } else if (s.error) {
      dot.className = 'dot err';
      st.textContent = 'Error: ' + s.error;
      document.getElementById('stageTxt').style.color = '#FDA4AF';
    } else if (activeSport === 'cbb') {
      dot.className = 'dot';
      document.getElementById('stageTxt').style.color = '';
      if (s.has_report) {
        st.textContent = `CBB ${s.slate_label || s.target_date || ''} · ${s.verified_count || 0} games · ${s.props_count} lines (${s.ab_count} A/B)${s.last_run_et ? ' · ' + s.last_run_et : ''}`;
        if (s.run_id !== lastLoadedCbbRun) {
          lastLoadedCbbRun = s.run_id;
          const hud = document.getElementById('hud');
          hud.src = '/cbb?t=' + Date.now();
          hud.classList.add('show');
          document.getElementById('loader').classList.add('hide');
        }
      } else {
        st.textContent = 'CBB ready — click ↻ Refresh Odds';
      }
    } else if (activeSport === 'nhl') {
      dot.className = 'dot';
      document.getElementById('stageTxt').style.color = '';
      if (s.has_report) {
        st.textContent = `NHL ${s.slate_label || s.target_date || ''} · ${s.verified_count || 0} games · ${s.props_count} props (${s.ab_count} A/B) · 0 credits${s.last_run_et ? ' · ' + s.last_run_et : ''}`;
        if (s.run_id !== lastLoadedNhlRun) {
          lastLoadedNhlRun = s.run_id;
          const hud = document.getElementById('hud');
          hud.src = '/nhl?t=' + Date.now();
          hud.classList.add('show');
          document.getElementById('loader').classList.add('hide');
        }
      } else {
        st.textContent = 'NHL ready — click ↻ Refresh Odds (0 credits)';
      }
    } else if (activeSport === 'nfl') {
      dot.className = 'dot';
      document.getElementById('stageTxt').style.color = '';
      if (s.has_report) {
        st.textContent = `NFL ${s.slate_label || s.target_date || ''} · ${s.verified_count || 'Live'} games · ${s.props_count} K props · 0 Odds API credits${s.last_run_et ? ' · ' + s.last_run_et : ''}`;
        if (s.run_id !== lastLoadedNflRun) {
          lastLoadedNflRun = s.run_id;
          const hud = document.getElementById('hud');
          hud.src = '/nfl?t=' + Date.now();
          hud.classList.add('show');
          document.getElementById('loader').classList.add('hide');
        }
      } else {
        st.textContent = 'NFL ready — click ↻ Refresh Odds (0 credits)';
      }
    } else {
      dot.className = 'dot';
      document.getElementById('stageTxt').style.color = '';
      st.textContent = `${s.slate_label || s.target_date} · ${s.props_count} props (${s.verified_count} live K/PM, ${s.ab_count} A/B) · Updated ${s.last_run_et}`;
      if (s.has_report && s.run_id && s.run_id !== lastLoadedRun) {
        lastLoadedRun = s.run_id;
        const hud = document.getElementById('hud');
        hud.src = '/hud?t=' + Date.now();
        hud.classList.add('show');
        document.getElementById('loader').classList.add('hide');
      }
    }
  } catch (e) {
    document.getElementById('statusTxt').textContent = 'Connection lost — reopen GreenCheckProps.exe';
    document.getElementById('dot').className = 'dot err';
  }
}
async function _showSearchModal(title, q, onlyA) {
  document.getElementById('searchTitle').textContent = title;
  document.getElementById('searchBody').innerHTML = '<div style="color:var(--muted);padding:12px">Searching NBA, NFL, NHL &amp; CBB...</div>';
  document.getElementById('searchBg').classList.add('open');
  try {
    const r = await fetch(`/api/search?q=${encodeURIComponent(q)}&only_a=${onlyA ? '1' : '0'}`);
    const items = await r.json();
    const esc = s => String(s ?? '').replace(/[&<>"']/g, c => ({'&':'&amp;','<':'&lt;','>':'&gt','"':'&quot;',"'":'&#39;'}[c]));
    if (!items.length) {
      document.getElementById('searchBody').innerHTML = '<div style="color:var(--muted);padding:12px">No matching plays found.</div>';
      return;
    }
    document.getElementById('searchBody').innerHTML = items.map(x => {
      const col = x.grade==='A'?'#22E3A0':(x.grade==='B'?'#38BDF8':'#94A3B8');
      const spC = x.sport==='NHL'?'#FFB81C':(x.sport==='NFL'?'#38BDF8':(x.sport==='CBB'?'#E4002B':'#78BE20'));
      return `<div style="display:flex;justify-content:space-between;align-items:center;gap:10px;padding:8px 10px;border-bottom:1px solid #1E293B;cursor:pointer" onclick="document.getElementById('searchBg').classList.remove('open');switchSport('${x.sport.toLowerCase()}')"><div><span style="color:${spC};font-weight:800;font-size:10.5px;margin-right:6px">[${x.sport}]</span><strong>${esc(x.player||x.matchup)}</strong> <span style="color:var(--muted);font-size:11.5px">${esc(x.pick)} · ${esc(x.venue||'')}</span></div><div style="white-space:nowrap"><span style="color:${col};font-weight:800;margin-right:8px">${x.grade}</span><strong>${Number(x.edge_pct)>=0?'+':''}${Number(x.edge_pct).toFixed(1)}%</strong></div></div>`;
    }).join('');
  } catch (e) {
    document.getElementById('searchBody').innerHTML = '<div style="color:#FDA4AF;padding:12px">Search failed.</div>';
  }
}
let _gTimer = null;
function runGlobalSearch() {
  clearTimeout(_gTimer);
  const q = (document.getElementById('globalQ').value || '').trim();
  if (q.length < 2) return;
  _gTimer = setTimeout(() => _showSearchModal(`Search: "${q}" (NBA + NFL + NHL + CBB)`, q, false), 220);
}
function openGlobalGradeA() { _showSearchModal('★ All Grade A Plays (NBA + NFL + NHL + CBB)', '', true); }
setInterval(poll, 900);
setInterval(() => fetch('/api/heartbeat', { method:'POST' }).catch(()=>{}), 8000);
window.addEventListener('beforeunload', () => navigator.sendBeacon('/api/heartbeat', ''));
updateAutoBtn();
poll();
</script>
</body>
</html>
"""


class AppHandler(BaseHTTPRequestHandler):
    def log_message(self, fmt: str, *args: Any) -> None:
        return  # Keep silent in desktop mode

    def _send(self, code: int, ctype: str, body: bytes) -> None:
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self) -> None:
        STATE.last_heartbeat = time.time()
        parsed = urlparse(self.path)
        if parsed.path in ("/", "/index.html"):
            self._send(200, "text/html; charset=utf-8", SHELL_HTML.encode("utf-8"))
        elif parsed.path == "/api/status":
            self._send(200, "application/json", json.dumps(STATE.snapshot()).encode("utf-8"))
        elif parsed.path == "/api/nfl/status":
            snap = NFL_STATE.snapshot()
            nfl_json = os.path.join(REPORTS_DIR, "nfl_latest.json")
            if not snap["last_run_et"] and os.path.exists(nfl_json):
                try:
                    d = json.load(open(nfl_json, encoding="utf-8"))
                    gls = d.get("game_lines") or []
                    snap["verified_count"] = len(set(x.get("event_id") for x in gls if x.get("event_id"))) or len(gls)
                    snap["props_count"] = len(d.get("props") or [])
                    td = str(d.get("target_date") or "")
                    wk = str(d.get("week_label") or "").strip()
                    dl = f"{td[:4]}-{td[4:6]}-{td[6:8]}" if len(td) == 8 else td
                    snap["slate_label"] = f"{wk} ({dl})" if wk and dl else (wk or dl)
                except Exception:
                    pass
            self._send(200, "application/json", json.dumps(snap).encode("utf-8"))
        elif parsed.path == "/api/nhl/status":
            snap = NHL_STATE.snapshot()
            nhl_json = os.path.join(REPORTS_DIR, "nhl_latest.json")
            if not snap["last_run_et"] and os.path.exists(nhl_json):
                try:
                    d = json.load(open(nhl_json, encoding="utf-8"))
                    snap["verified_count"] = int(d.get("slate_games_count") or 0)
                    ps = d.get("props") or []
                    snap["props_count"] = len(ps)
                    snap["ab_count"] = sum(1 for x in ps if x.get("grade") in ("A", "B"))
                    snap["slate_label"] = str(d.get("slate_label") or d.get("target_date") or "")
                except Exception:
                    pass
            self._send(200, "application/json", json.dumps(snap).encode("utf-8"))
        elif parsed.path == "/api/cbb/status":
            snap = CBB_STATE.snapshot()
            cbb_json = os.path.join(REPORTS_DIR, "cbb_latest.json")
            if not snap["last_run_et"] and os.path.exists(cbb_json):
                try:
                    d = json.load(open(cbb_json, encoding="utf-8"))
                    snap["verified_count"] = len(d.get("games") or [])
                    gls = d.get("game_lines") or []
                    snap["props_count"] = len(gls)
                    snap["ab_count"] = sum(1 for x in gls if x.get("grade") in ("A", "B"))
                    td = re.sub(r"[^0-9]", "", str(d.get("target_date") or d.get("date") or ""))[:8]
                    snap["slate_label"] = str(d.get("slate_label") or (f"{td[:4]}-{td[4:6]}-{td[6:8]}" if len(td) == 8 else ""))
                except Exception:
                    pass
            self._send(200, "application/json", json.dumps(snap).encode("utf-8"))
        elif parsed.path == "/api/bets":
            bp = os.path.join(BASE_DIR, "placed_bets.json")
            body = open(bp, "rb").read() if os.path.exists(bp) else b"[]"
            self._send(200, "application/json", body)
        elif parsed.path == "/api/bets/export.csv":
            import csv as _csv, io as _io
            bp = os.path.join(BASE_DIR, "placed_bets.json")
            bets = json.load(open(bp, encoding="utf-8")) if os.path.exists(bp) else []
            buf = _io.StringIO()
            cols = ["date", "sport", "pick", "book", "odds", "stake", "status", "profit"]
            w = _csv.DictWriter(buf, fieldnames=cols, extrasaction="ignore")
            w.writeheader()
            for b in bets:
                w.writerow(b)
            self.send_response(200)
            self.send_header("Content-Type", "text/csv; charset=utf-8")
            self.send_header("Content-Disposition", 'attachment; filename="greencheck_bets.csv"')
            self.send_header("Cache-Control", "no-store")
            raw_csv = buf.getvalue().encode("utf-8")
            self.send_header("Content-Length", str(len(raw_csv)))
            self.end_headers()
            self.wfile.write(raw_csv)
        elif parsed.path == "/api/search":
            qs = parse_qs(parsed.query)
            q_s = str((qs.get("q") or [""])[0]).strip().lower()
            only_a = str((qs.get("only_a") or ["0"])[0]) == "1"
            all_p = os.path.join(REPORTS_DIR, "all_latest.json")
            out_items: List[Dict[str, Any]] = []
            if os.path.exists(all_p):
                try:
                    plays = json.load(open(all_p, encoding="utf-8")).get("plays") or []
                    for x in plays:
                        if only_a and x.get("grade") != "A":
                            continue
                        hay = f"{x.get('sport','')} {x.get('player','')} {x.get('team','')} {x.get('opp','')} {x.get('matchup','')} {x.get('pick','')} {x.get('market','')}".lower()
                        if q_s and q_s not in hay:
                            continue
                        out_items.append(x)
                except Exception:
                    pass
            out_items.sort(key=lambda r: (0 if r.get("grade") == "A" else 1, -float(r.get("edge_pct") or 0)))
            self._send(200, "application/json", json.dumps(out_items[:50]).encode("utf-8"))
        elif parsed.path == "/api/board":
            body = open(DEFAULT_BOARD, "rb").read() if os.path.exists(DEFAULT_BOARD) else b"{}"
            self._send(200, "application/json", body)
        elif parsed.path == "/api/settings":
            sec_p = os.path.join(BASE_DIR, "secrets.json")
            wh = ""
            if os.path.exists(sec_p):
                try:
                    wh = str(json.load(open(sec_p, encoding="utf-8")).get("discord_webhook_url") or "")
                except Exception:
                    wh = ""
            # Never expose the Odds API key to the UI!
            self._send(200, "application/json", json.dumps({"discord_webhook_url": wh}).encode("utf-8"))
        elif parsed.path == "/hud":
            with STATE.lock:
                hp = STATE.report_html
            if not hp or not os.path.exists(hp):
                hp = os.path.join(REPORTS_DIR, "index.html")
            if os.path.exists(hp):
                self._send(200, "text/html; charset=utf-8", open(hp, "rb").read())
            else:
                self._send(404, "text/plain", b"No report generated yet.")
        elif parsed.path == "/all":
            hp = os.path.join(REPORTS_DIR, "all_index.html")
            if not os.path.exists(hp):
                py = sys.executable
                if py.lower().endswith("pythonw.exe") and os.path.exists(py[:-5] + ".exe"):
                    py = py[:-5] + ".exe"
                run_subprocess_stream([py, ALL_SCRIPT])
            if os.path.exists(hp):
                self._send(200, "text/html; charset=utf-8", open(hp, "rb").read())
            else:
                self._send(404, "text/plain", b"All-Sports Hub not generated yet.")
        elif parsed.path == "/cbb":
            hp = os.path.join(REPORTS_DIR, "cbb_index.html")
            if os.path.exists(hp):
                self._send(200, "text/html; charset=utf-8", open(hp, "rb").read())
            else:
                msg = b"<html><body style='background:#030712;color:#CBD5E1;font-family:sans-serif;padding:40px'><h2>No CBB board yet</h2><p>Click <b>Refresh</b> to build the live D1 CBB Huskies board.</p></body></html>"
                self._send(200, "text/html; charset=utf-8", msg)
        elif parsed.path == "/bracket":
            hp = os.path.join(REPORTS_DIR, "cbb_bracket.html")
            if not os.path.exists(hp):
                hp = os.path.join(BASE_DIR, "website", "bracket.html")
            if os.path.exists(hp):
                self._send(200, "text/html; charset=utf-8", open(hp, "rb").read())
            else:
                self._send(404, "text/plain", b"Bracket simulator not generated yet.")
        elif parsed.path == "/nhl":
            hp = os.path.join(REPORTS_DIR, "nhl_index.html")
            if os.path.exists(hp):
                self._send(200, "text/html; charset=utf-8", open(hp, "rb").read())
            else:
                msg = b"<html><body style='background:#050B14;color:#CBD5E1;font-family:sans-serif;padding:40px'><h2>No NHL board yet</h2><p>Click <b>Refresh Odds</b> to build the live NHL board (0 Odds API credits).</p></body></html>"
                self._send(200, "text/html; charset=utf-8", msg)
        elif parsed.path == "/nfl":
            hp = os.path.join(REPORTS_DIR, "nfl_index.html")
            if os.path.exists(hp):
                self._send(200, "text/html; charset=utf-8", open(hp, "rb").read())
            else:
                msg = b"<html><body style='background:#070B14;color:#CBD5E1;font-family:sans-serif;padding:40px'><h2>No NFL board yet</h2><p>Click <b>Refresh Odds</b> to build the live NFL board (0 Odds API credits).</p></body></html>"
                self._send(200, "text/html; charset=utf-8", msg)
        else:
            self._send(404, "text/plain", b"Not found")

    def do_POST(self) -> None:
        STATE.last_heartbeat = time.time()
        parsed = urlparse(self.path)
        length = int(self.headers.get("Content-Length") or 0)
        raw = self.rfile.read(length) if length > 0 else b""
        if parsed.path == "/api/heartbeat":
            self._send(200, "application/json", b'{"ok":true}')
        elif parsed.path == "/api/quit":
            self._send(200, "application/json", b'{"ok":true}')
            STATE.stop_event.set()
            threading.Thread(target=self.server.shutdown, daemon=True).start()
        elif parsed.path == "/api/live":
            try:
                payload = json.loads(raw.decode("utf-8")) if raw else {}
            except Exception:
                payload = {}
            sp = str(payload.get("sport") or "nba").lower()
            py = sys.executable
            if py.lower().endswith("pythonw.exe") and os.path.exists(py[:-5] + ".exe"):
                py = py[:-5] + ".exe"
            lines: List[str] = []
            if sp == "nfl":
                run_subprocess_stream([py, NFL_SCRIPT, "--live"], on_line=lambda ln: lines.append(ln))
            elif sp == "nhl":
                run_subprocess_stream([py, NHL_SCRIPT, "--live"], on_line=lambda ln: lines.append(ln))
            elif sp == "cbb":
                run_subprocess_stream([py, CBB_SCRIPT, "--live-2h-auto"], on_line=lambda ln: lines.append(ln))
            else:
                run_subprocess_stream(
                    [py, MODEL_SCRIPT, "--live", "--board", DEFAULT_BOARD, "--date", STATE.target_date or datetime.now(ET_TZ).strftime("%Y%m%d"), "--no-log"],
                    on_line=lambda ln: lines.append(ln),
                )
            self._send(200, "application/json", json.dumps({"output": "\n".join(lines[-40:])}).encode("utf-8"))
        elif parsed.path == "/api/settings":
            sec_p = os.path.join(BASE_DIR, "secrets.json")
            try:
                payload = json.loads(raw.decode("utf-8")) if raw else {}
                new_wh = str(payload.get("discord_webhook_url") or "").strip()
                if new_wh and not new_wh.startswith("https://discord.com/api/webhooks/") and not new_wh.startswith("https://discordapp.com/api/webhooks/"):
                    self._send(400, "application/json", json.dumps({"ok": False, "error": "Must be a valid https://discord.com/api/webhooks/... URL"}).encode("utf-8"))
                    return
                sec = json.load(open(sec_p, encoding="utf-8")) if os.path.exists(sec_p) else {}
                sec["discord_webhook_url"] = new_wh
                with open(sec_p, "w", encoding="utf-8") as sf:
                    json.dump(sec, sf, indent=2)
                self._send(200, "application/json", b'{"ok":true}')
            except Exception as ex:
                self._send(500, "application/json", json.dumps({"ok": False, "error": str(ex)}).encode("utf-8"))
        elif parsed.path == "/api/pretip":
            try:
                payload = json.loads(raw.decode("utf-8")) if raw else {}
            except Exception:
                payload = {}
            dt = re.sub(r"[^0-9]", "", str(payload.get("date") or ""))[:8] or STATE.target_date or datetime.now(ET_TZ).strftime("%Y%m%d")
            def _run_pretip(d_str: str) -> None:
                with STATE.lock:
                    if STATE.running:
                        return
                    STATE.running = True
                    STATE.error = ""
                try:
                    py = sys.executable
                    if py.lower().endswith("pythonw.exe") and os.path.exists(py[:-5] + ".exe"):
                        py = py[:-5] + ".exe"
                    STATE.set("Pre-tip free sync (0 Odds API credits)...", 25, f"Refreshing Kalshi/PM odds & ESPN starters/refs for {d_str}...")
                    run_subprocess_stream(
                        [py, FETCH_SCRIPT, "--board", DEFAULT_BOARD, "--date", d_str, "--no-odds-api", "--drop-estimated"],
                        on_line=lambda ln: STATE.set(log_line=ln) if any(k in ln for k in ("Fetched", "Updated", "sharp moves", "[WARN]")) else None,
                    )
                    STATE.set("Re-running 10K simulations with fresh lineups/refs...", 65, "Evaluating game lines & props...")
                    out_md = os.path.join(REPORTS_DIR, f"{d_str[:4]}-{d_str[4:6]}-{d_str[6:]}.md")
                    out_json = os.path.join(REPORTS_DIR, f"{d_str[:4]}-{d_str[4:6]}-{d_str[6:]}.json")
                    out_html = os.path.join(REPORTS_DIR, f"{d_str[:4]}-{d_str[4:6]}-{d_str[6:]}.html")
                    in_tb = {"active": False}
                    def _on_pt_line(ln: str) -> None:
                        if "Traceback (most recent call last):" in ln or "Exception:" in ln or "Error:" in ln:
                            in_tb["active"] = True
                        if in_tb["active"] or any(k in ln for k in ("Found ", "Saved ", "ESPN fetches", "[WARN]")):
                            STATE.set(log_line=ln)
                    rc = run_subprocess_stream(
                        [py, MODEL_SCRIPT, "--grade", "--board", DEFAULT_BOARD, "--date", d_str, "--output-md", out_md, "--output-json", out_json, "--output-html", out_html],
                        on_line=_on_pt_line,
                    )
                    if rc != 0:
                        raise RuntimeError(f"Pre-tip model exited with code {rc}.")
                    p_cnt, v_cnt, ab_cnt = 0, 0, 0
                    if os.path.exists(out_json):
                        data = json.load(open(out_json, encoding="utf-8"))
                        props = data.get("props") or []
                        p_cnt = len(props)
                        v_cnt = sum(1 for x in props if x.get("line_source") == "verified")
                        ab_cnt = sum(1 for x in props if x.get("grade") in ("A", "B"))
                    unified_nba_html = os.path.join(REPORTS_DIR, "index.html")
                    try:
                        run_subprocess_stream([py, "-c", "from pathlib import Path; import sys; sys.path.insert(0, r'" + BASE_DIR + "'); import build_unified_sport_hud as b; b.write_all_unified((Path(r'" + REPORTS_DIR + "'),))"])
                    except Exception:
                        pass
                    with STATE.lock:
                        STATE.report_html = unified_nba_html if os.path.exists(unified_nba_html) else out_html
                        STATE.props_count = p_cnt
                        STATE.verified_count = v_cnt
                        STATE.ab_count = ab_cnt
                        STATE.run_id += 1
                        STATE.last_run_et = datetime.now(ET_TZ).strftime("%I:%M:%S %p ET").lstrip("0")
                    STATE.set("Ready!", 100, "Pre-tip free sync complete (0 Odds API credits).")
                except Exception as ex:
                    with STATE.lock:
                        STATE.error = str(ex)
                    STATE.set("Error", 100, f"ERROR: {ex}")
                finally:
                    with STATE.lock:
                        STATE.running = False
            threading.Thread(target=_run_pretip, args=(dt,), daemon=True).start()
            self._send(200, "application/json", b'{"started":true}')
        elif parsed.path == "/api/closing":
            try:
                payload = json.loads(raw.decode("utf-8")) if raw else {}
            except Exception:
                payload = {}
            sp = str(payload.get("sport") or "nba").lower()
            dt = re.sub(r"[^0-9]", "", str(payload.get("date") or ""))[:8] or (NFL_STATE.target_date if sp == "nfl" else (NHL_STATE.target_date if sp == "nhl" else (CBB_STATE.target_date if sp == "cbb" else STATE.target_date))) or datetime.now(ET_TZ).strftime("%Y%m%d")
            def _run_clv(d_str: str, sport_id: str) -> None:
                st_obj = NFL_STATE if sport_id == "nfl" else (NHL_STATE if sport_id == "nhl" else (CBB_STATE if sport_id == "cbb" else STATE))
                with st_obj.lock:
                    if st_obj.running:
                        return
                    st_obj.running = True
                    st_obj.error = ""
                try:
                    py = sys.executable
                    if py.lower().endswith("pythonw.exe") and os.path.exists(py[:-5] + ".exe"):
                        py = py[:-5] + ".exe"
                    if sport_id == "nfl":
                        NFL_STATE.set("Capturing NFL closing CLV (0 credits)...", 60, f"Locking NFL closing lines for {d_str}...")
                        run_subprocess_stream([py, NFL_SCRIPT, "--capture-closing", "--date", d_str], on_line=lambda ln: NFL_STATE.set(log_line=ln))
                        NFL_STATE.set("Ready!", 100, "NFL CLV snapshot complete.")
                    elif sport_id == "nhl":
                        NHL_STATE.set("Capturing NHL closing CLV (0 credits)...", 60, f"Locking NHL closing lines for {d_str}...")
                        run_subprocess_stream([py, NHL_SCRIPT, "--capture-closing", "--date", d_str], on_line=lambda ln: NHL_STATE.set(log_line=ln))
                        NHL_STATE.set("Ready!", 100, "NHL CLV snapshot complete.")
                    elif sport_id == "cbb":
                        CBB_STATE.set("Capturing CBB closing CLV (0 credits)...", 60, f"Locking CBB closing lines for {d_str}...")
                        run_subprocess_stream([py, CBB_SCRIPT, "--capture-closing-window"], on_line=lambda ln: CBB_STATE.set(log_line=ln))
                        CBB_STATE.set("Ready!", 100, "CBB CLV snapshot complete.")
                    else:
                        STATE.set("Capturing closing CLV (0 credits)...", 60, f"Locking closing lines for {d_str}...")
                        run_subprocess_stream(
                            [py, FETCH_SCRIPT, "--board", DEFAULT_BOARD, "--date", d_str, "--capture-closing", "--drop-estimated"],
                            on_line=lambda ln: STATE.set(log_line=ln) if any(k in ln for k in ("[CLV]", "Updated", "[WARN]")) else None,
                        )
                        STATE.set("Ready!", 100, "CLV closing snapshot complete.")
                    try:
                        run_subprocess_stream([py, os.path.join(BASE_DIR, "capture_clv.py")], on_line=lambda ln: st_obj.set(log_line=ln))
                    except Exception:
                        pass
                except Exception as ex:
                    with st_obj.lock:
                        st_obj.error = str(ex)
                    st_obj.set("Error", 100, f"ERROR: {ex}")
                finally:
                    with st_obj.lock:
                        st_obj.running = False
            threading.Thread(target=_run_clv, args=(dt, sp), daemon=True).start()
            self._send(200, "application/json", b'{"started":true}')
        elif parsed.path == "/api/publish":
            def _do_pub() -> tuple[bool, str]:
                py = sys.executable
                if py.lower().endswith("pythonw.exe") and os.path.exists(py[:-5] + ".exe"):
                    py = py[:-5] + ".exe"
                rc = run_subprocess_stream([py, os.path.join(BASE_DIR, "sync_website.py"), "--deploy"])
                return (rc == 0, "" if rc == 0 else f"sync_website exited {rc}")
            ok_p, err_p = _do_pub()
            self._send(200 if ok_p else 500, "application/json", json.dumps({"ok": ok_p, "error": err_p}).encode("utf-8"))
        elif parsed.path in ("/api/bets/add", "/api/bets/settle", "/api/bets/delete"):
            bp = os.path.join(BASE_DIR, "placed_bets.json")
            try:
                pl = json.loads(raw.decode("utf-8")) if raw else {}
                bets = json.load(open(bp, encoding="utf-8")) if os.path.exists(bp) else []
                if parsed.path == "/api/bets/add":
                    bid = str(pl.get("id") or f"b{int(time.time()*1000)}")
                    stk = float(pl.get("stake") or 0.0)
                    od = float(pl.get("odds") or -110.0)
                    if not (stk == stk and 0 < stk < 1e9) or not (od == od and -100000 <= od <= 100000):
                        self._send(400, "application/json", json.dumps({"ok": False, "error": "Invalid stake or odds"}).encode("utf-8"))
                        return
                    pl["id"] = bid
                    pl["stake"] = stk
                    pl["odds"] = od
                    bets = [b for b in bets if b.get("id") != bid]
                    bets.insert(0, pl)
                elif parsed.path == "/api/bets/settle":
                    for b in bets:
                        if b.get("id") == pl.get("id"):
                            st = str(pl.get("status") or "PENDING").upper()
                            b["status"] = st
                            stk = float(b.get("stake") or 0.0)
                            od = float(b.get("odds") or -110)
                            b["profit"] = round(stk * (od / 100.0 if od > 0 else 100.0 / abs(od or 110.0)), 2) if st == "W" else (-stk if st == "L" else 0.0)
                elif parsed.path == "/api/bets/delete":
                    bets = [b for b in bets if b.get("id") != pl.get("id")]
                with open(bp, "w", encoding="utf-8") as bf:
                    json.dump(bets, bf, indent=2)
                self._send(200, "application/json", json.dumps({"ok": True, "count": len(bets)}).encode("utf-8"))
            except Exception as ex:
                self._send(500, "application/json", json.dumps({"ok": False, "error": str(ex)}).encode("utf-8"))
        elif parsed.path == "/api/all/run":
            py = sys.executable
            if py.lower().endswith("pythonw.exe") and os.path.exists(py[:-5] + ".exe"):
                py = py[:-5] + ".exe"
            lines_a: List[str] = []
            run_subprocess_stream([py, ALL_SCRIPT, "--alerts"], on_line=lambda ln: lines_a.append(ln))
            self._send(200, "application/json", json.dumps({"ok": True, "log": lines_a[-10:]}).encode("utf-8"))
        elif parsed.path == "/api/cbb/run":
            try:
                payload = json.loads(raw.decode("utf-8")) if raw else {}
            except Exception:
                payload = {}
            dt = str(payload.get("date") or "").strip() or None
            use_oa = bool(payload.get("use_odds_api", True))
            threading.Thread(target=execute_cbb_pipeline, args=(dt, use_oa), daemon=True).start()
            self._send(200, "application/json", b'{"started":true}')
        elif parsed.path == "/api/nhl/run":
            try:
                payload = json.loads(raw.decode("utf-8")) if raw else {}
            except Exception:
                payload = {}
            dt = str(payload.get("date") or "").strip() or None
            no_oa = bool(payload.get("no_odds_api", False))
            threading.Thread(target=execute_nhl_pipeline, args=(dt, no_oa), daemon=True).start()
            self._send(200, "application/json", b'{"started":true}')
        elif parsed.path == "/api/nfl/run":
            try:
                payload = json.loads(raw.decode("utf-8")) if raw else {}
            except Exception:
                payload = {}
            dt = str(payload.get("date") or "").strip() or None
            threading.Thread(target=execute_nfl_pipeline, args=(dt,), daemon=True).start()
            self._send(200, "application/json", b'{"started":true}')
        elif parsed.path == "/api/run":
            try:
                payload = json.loads(raw.decode("utf-8")) if raw else {}
            except Exception:
                payload = {}
            dt = str(payload.get("date") or "").strip() or None
            lt = str(payload.get("lines_text") or "")
            threading.Thread(target=execute_pipeline, args=(dt, lt, True), daemon=True).start()
            self._send(200, "application/json", b'{"started":true}')
        else:
            self._send(404, "application/json", b'{"error":"not found"}')


def open_app_window(url: str) -> None:
    """Open URL in a frameless standalone app window (Chrome/Edge --app) or browser."""
    candidates = [
        os.path.join(os.environ.get("ProgramFiles", ""), "Google", "Chrome", "Application", "chrome.exe"),
        os.path.join(os.environ.get("ProgramFiles(x86)", ""), "Google", "Chrome", "Application", "chrome.exe"),
        os.path.join(os.environ.get("ProgramFiles(x86)", ""), "Microsoft", "Edge", "Application", "msedge.exe"),
        os.path.join(os.environ.get("ProgramFiles", ""), "Microsoft", "Edge", "Application", "msedge.exe"),
    ]
    for exe in candidates:
        if exe and os.path.exists(exe):
            try:
                subprocess.Popen(
                    [exe, f"--app={url}", "--window-size=1260,740"],
                    stdout=subprocess.DEVNULL,
                    stderr=subprocess.DEVNULL,
                )
                return
            except Exception:
                pass
    webbrowser.open(url)


def try_reuse_existing() -> bool:
    if not os.path.exists(STATE_FILE):
        return False
    try:
        st = json.load(open(STATE_FILE, encoding="utf-8"))
        port = int(st.get("port") or 0)
        if not port:
            return False
        url = f"http://127.0.0.1:{port}"
        fetch_json(f"{url}/api/status", timeout=2)
        open_app_window(url)
        return True
    except Exception:
        return False


def main() -> None:
    # Under pythonw.exe stdout/stderr are None — redirect safely so prints never crash
    if sys.stdout is None:
        sys.stdout = open(os.devnull, "w", encoding="utf-8")
    if sys.stderr is None:
        sys.stderr = open(os.path.join(BASE_DIR, ".app_error.log"), "a", encoding="utf-8")

    ap = argparse.ArgumentParser(description="GreenCheck Props desktop launcher")
    ap.add_argument("--no-browser", action="store_true", help="Do not launch app window (for testing)")
    ap.add_argument("--date", default=None, help="Initial YYYYMMDD slate date")
    ap.add_argument("--no-auto-shutdown", action="store_true")
    args = ap.parse_args()

    if not args.no_browser and try_reuse_existing():
        return

    port = find_free_port()
    STATE.auto_shutdown = not args.no_auto_shutdown
    server = ThreadingHTTPServer(("127.0.0.1", port), AppHandler)
    url = f"http://127.0.0.1:{port}"

    with open(STATE_FILE, "w", encoding="utf-8") as f:
        json.dump({"port": port, "pid": os.getpid(), "started": time.time()}, f)

    # Start initial live odds fetch + 10K simulation immediately on open!
    threading.Thread(target=execute_pipeline, args=(args.date, "", True), daemon=True).start()

    # Open standalone window
    if not args.no_browser:
        threading.Timer(0.35, open_app_window, args=(url,)).start()

    # Auto-shutdown watchdog if user closes the window and heartbeat stops
    def watchdog() -> None:
        while not STATE.stop_event.is_set():
            time.sleep(5)
            if not STATE.auto_shutdown:
                continue
            with STATE.lock:
                busy_nba = STATE.running
            with NFL_STATE.lock:
                busy_nfl = NFL_STATE.running
            with NHL_STATE.lock:
                busy_nhl = NHL_STATE.running
            busy = busy_nba or busy_nfl or busy_nhl
            if not busy and (time.time() - STATE.last_heartbeat) > 120:
                server.shutdown()
                break

    threading.Thread(target=watchdog, daemon=True).start()

    try:
        server.serve_forever()
    finally:
        try:
            if os.path.exists(STATE_FILE):
                os.remove(STATE_FILE)
        except Exception:
            pass


if __name__ == "__main__":
    main()
