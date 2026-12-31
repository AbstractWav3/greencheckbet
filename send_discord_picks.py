"""Send a clean, color-coded daily GreenCheck LOCK + Grade A card to Discord.

Also tracks every play actually sent to Discord in `cache/discord_sent_plays.json`
and grades them live against the model's CSV history ledgers so EVERY daily card
shows:
  1. Yesterday's Discord sent-plays record (+ compact recap)
  2. All-time Discord sent-plays record (W-L[-P], win %, units)
  3. Today's live LOCK & Grade A plays (props + game lines, strictly same-day)

Uses `discord_webhook_url` from `secrets.json` (or `DISCORD_WEBHOOK_URL` env var).
Never logs or prints the webhook URL.

Usage:
  python send_discord_picks.py                  # Send once per ET day (auto-deduped)
  python send_discord_picks.py --dry-run        # Preview formatted embeds without posting
  python send_discord_picks.py --force          # Send immediately even if already sent today
  python send_discord_picks.py --include-paper  # Also show muted today PAPER game lines
"""
from __future__ import annotations

import argparse
import csv
import hashlib
import json
import os
import re
import time
import unicodedata
import urllib.error
import urllib.request
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple
from zoneinfo import ZoneInfo

ET_TZ = ZoneInfo("America/New_York")
ROOT = Path(__file__).resolve().parent
DATA_PATH = ROOT / "reports" / "all_latest.json"
SECRETS_PATH = ROOT / "secrets.json"
STATE_PATH = ROOT / "cache" / "discord_daily_state.json"
SENT_LOG_PATH = ROOT / "cache" / "discord_sent_plays.json"
DASHBOARD_URL = "https://greencheck-sports.vercel.app"

MAX_FIELD_CHARS = 1024
MAX_TOTAL_EMBED_CHARS = 5800  # Headroom under Discord's 6000-char combined embed limit

SPORT_EMOJI = {
    "NBA": "🏀",
    "NFL": "🏈",
    "NHL": "🏒",
    "CBB": "🎓",
    "MLB": "⚾",
}

COLOR_HEADER = 0x10B981  # Brand emerald
COLOR_RECORD = 0x6366F1  # Indigo record bar
COLOR_LOCKS = 0xF59E0B   # Gold
COLOR_PROPS = 0x22C55E   # Emerald
COLOR_GAMES = 0x38BDF8   # Sky blue
COLOR_PAPER = 0x64748B   # Muted slate

# Matches grade_all.py CSV ledgers (+ cbb_history.csv for future CBB props)
CSV_SPECS = {
    ("NBA", "PROP"): ("history.csv", "outcome", "pnl_1u"),
    ("NBA", "GAME"): ("game_history.csv", "outcome", "pnl_1u"),
    ("NFL", "PROP"): ("nfl_history.csv", "result", "pnl_units"),
    ("NFL", "GAME"): ("nfl_game_history.csv", "result", "pnl_units"),
    ("NHL", "PROP"): ("nhl_history.csv", "result", "pnl_units"),
    ("NHL", "GAME"): ("nhl_game_history.csv", "result", "pnl_units"),
    ("CBB", "PROP"): ("cbb_history.csv", "result", "pnl_units"),
    ("CBB", "GAME"): ("cbb_game_history.csv", "result", "pnl_units"),
}

OUTCOME_MAP = {
    "W": "WIN",
    "WIN": "WIN",
    "L": "LOSS",
    "LOSS": "LOSS",
    "P": "PUSH",
    "PUSH": "PUSH",
    "VOID": "VOID",
    "DNP": "VOID",
}

PICK_LINE_RE = re.compile(r"^(over|under)\s+(-?\d+(?:\.\d+)?)\b", re.IGNORECASE)


def _norm_text(s: Any) -> str:
    txt = unicodedata.normalize("NFKD", str(s or ""))
    txt = "".join(ch for ch in txt if not unicodedata.combining(ch))
    return re.sub(r"\s+", " ", txt).strip().lower()


def _norm_key(s: Any) -> str:
    return re.sub(r"[^a-z0-9]", "", _norm_text(s))


def _norm_date(s: Any) -> str:
    return re.sub(r"[^0-9]", "", str(s or ""))[:8]


def _load_webhook_url() -> str:
    env_wh = (os.environ.get("DISCORD_WEBHOOK_URL") or "").strip()
    if env_wh:
        return env_wh
    if SECRETS_PATH.exists():
        try:
            data = json.loads(SECRETS_PATH.read_text(encoding="utf-8-sig"))
            return str(data.get("discord_webhook_url") or "").strip()
        except Exception:
            return ""
    return ""


def _fmt_odds(odds: Any) -> str:
    try:
        n = int(round(float(odds)))
    except (TypeError, ValueError):
        return str(odds or "—")
    return f"+{n}" if n > 0 else str(n)


def _american_pnl_1u(outcome: str, odds: Any, fallback_pnl: Any = None) -> float:
    if outcome == "LOSS":
        return -1.0
    if outcome in ("PUSH", "VOID"):
        return 0.0
    if outcome == "WIN":
        try:
            o = float(odds)
            if o >= 100:
                return round(o / 100.0, 2)
            if o <= -100:
                return round(100.0 / abs(o), 2)
        except (TypeError, ValueError):
            pass
        try:
            return round(float(fallback_pnl), 2)
        except (TypeError, ValueError):
            return 0.91
    return 0.0


def _fmt_units(u: float) -> str:
    sign = "+" if u > 0 else ""
    return f"{sign}{u:.2f}u"


def _fmt_tip(tip_et: Any) -> str:
    s = str(tip_et or "").strip()
    return s.replace(" EST", "").replace(" EDT", "").strip()


def _is_same_day(p: Dict[str, Any], today_ymd: str) -> bool:
    ymd = _norm_date(p.get("date_ymd"))
    if ymd:
        return ymd == today_ymd
    return bool(p.get("is_today"))


def _qualifies_live(p: Dict[str, Any]) -> bool:
    if p.get("trap_line"):
        return False
    bucket = str(p.get("pick_bucket") or "").upper()
    grade = str(p.get("grade") or "").upper()
    if bucket in ("SKIP", "PAPER"):
        return False
    return bucket == "LOCK" or grade == "A"


def _sort_key(p: Dict[str, Any]) -> Tuple[int, float, float]:
    is_lock = 0 if str(p.get("pick_bucket") or "").upper() == "LOCK" else 1
    try:
        edge = -float(p.get("edge_pct") or 0.0)
    except (TypeError, ValueError):
        edge = 0.0
    try:
        wp = -float(p.get("win_prob_pct") or 0.0)
    except (TypeError, ValueError):
        wp = 0.0
    return (is_lock, edge, wp)


def _dedupe_plays(plays: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
    seen = set()
    out: List[Dict[str, Any]] = []
    for p in plays:
        key = (
            str(p.get("sport") or "").upper(),
            str(p.get("kind") or "PROP").upper(),
            _norm_text(p.get("player")),
            _norm_text(p.get("pick")),
            _norm_date(p.get("date_ymd")),
        )
        if key in seen:
            continue
        seen.add(key)
        out.append(p)
    return out


# ---------------------------------------------------------------------------
# Persistent Discord sent-plays ledger & CSV auto-grading
# ---------------------------------------------------------------------------

def _load_sent_log() -> List[Dict[str, Any]]:
    if not SENT_LOG_PATH.exists():
        return []
    try:
        raw = json.loads(SENT_LOG_PATH.read_text(encoding="utf-8-sig"))
        return raw if isinstance(raw, list) else []
    except Exception:
        return []


def _record_sent_plays(plays: List[Dict[str, Any]], today_ymd: str) -> int:
    existing = _load_sent_log()
    seen = {
        (
            _norm_date(r.get("date_ymd")),
            str(r.get("sport") or "").upper(),
            str(r.get("kind") or "PROP").upper(),
            _norm_text(r.get("player")),
            _norm_text(r.get("pick")),
        )
        for r in existing
    }
    added = 0
    now_iso = datetime.now(ET_TZ).isoformat()
    for p in plays:
        rec_date = _norm_date(p.get("date_ymd")) or today_ymd
        entry = {
            "date_ymd": rec_date,
            "sport": str(p.get("sport") or "").upper(),
            "kind": str(p.get("kind") or "PROP").upper(),
            "player": str(p.get("player") or "").strip(),
            "matchup": str(p.get("matchup") or "").strip(),
            "market": str(p.get("market") or "").strip(),
            "pick": str(p.get("pick") or "").strip(),
            "odds": p.get("odds"),
            "venue": str(p.get("venue") or "").strip(),
            "pick_bucket": str(p.get("pick_bucket") or "").upper(),
            "grade": str(p.get("grade") or "").upper(),
            "sent_at_et": now_iso,
        }
        key = (
            entry["date_ymd"],
            entry["sport"],
            entry["kind"],
            _norm_text(entry["player"]),
            _norm_text(entry["pick"]),
        )
        if key in seen:
            continue
        seen.add(key)
        existing.append(entry)
        added += 1

    if added > 0:
        SENT_LOG_PATH.parent.mkdir(parents=True, exist_ok=True)
        SENT_LOG_PATH.write_text(json.dumps(existing, indent=2), encoding="utf-8")
    return added


def _load_csv_ledgers() -> Dict[Tuple[str, str], List[Dict[str, str]]]:
    cache: Dict[Tuple[str, str], List[Dict[str, str]]] = {}
    for spec_key, (filename, _res_col, _pnl_col) in CSV_SPECS.items():
        path = ROOT / filename
        rows: List[Dict[str, str]] = []
        if path.exists():
            try:
                with path.open("r", encoding="utf-8-sig", errors="ignore", newline="") as f:
                    rows = list(csv.DictReader(f))
            except Exception:
                rows = []
        cache[spec_key] = rows
    return cache


def _match_outcome(
    entry: Dict[str, Any],
    ledgers: Dict[Tuple[str, str], List[Dict[str, str]]],
) -> Tuple[str, float]:
    sport = str(entry.get("sport") or "").upper()
    kind = str(entry.get("kind") or "PROP").upper()
    spec = CSV_SPECS.get((sport, kind))
    if not spec:
        return "PENDING", 0.0
    _fn, res_col, pnl_col = spec
    rows = ledgers.get((sport, kind)) or []

    target_date = _norm_date(entry.get("date_ymd"))
    target_pick = _norm_text(entry.get("pick"))
    target_matchup = _norm_key(entry.get("matchup"))
    target_market = _norm_key(entry.get("market"))

    best_row: Optional[Dict[str, str]] = None

    if kind == "PROP":
        target_player = _norm_key(entry.get("player"))
        m = PICK_LINE_RE.match(target_pick)
        target_side = m.group(1).lower() if m else ""
        target_line: Optional[float] = float(m.group(2)) if m else None
        # Prefer exact line match; remember fallback without line
        fallback_row: Optional[Dict[str, str]] = None
        for r in rows:
            if _norm_date(r.get("date")) != target_date:
                continue
            if _norm_key(r.get("player")) != target_player:
                continue
            if target_market and _norm_key(r.get("market")) != target_market:
                continue
            if target_side and _norm_text(r.get("side")) != target_side:
                continue
            raw_res = str(r.get(res_col) or "").strip().upper()
            if raw_res not in OUTCOME_MAP:
                continue
            try:
                row_line = float(r.get("line")) if r.get("line") not in (None, "") else None
            except (TypeError, ValueError):
                row_line = None
            if target_line is not None and row_line is not None and abs(row_line - target_line) <= 0.01:
                best_row = r
                break
            fallback_row = r
        if best_row is None:
            best_row = fallback_row
    else:
        # GAME line: strip leading matchup from pick for comparison
        raw_matchup = _norm_text(entry.get("matchup"))
        pick_clean = target_pick
        if raw_matchup and pick_clean.startswith(raw_matchup):
            pick_clean = pick_clean[len(raw_matchup):].strip()
        target_pick_key = _norm_key(pick_clean)
        for r in rows:
            if _norm_date(r.get("date")) != target_date:
                continue
            if target_matchup and _norm_key(r.get("matchup")) != target_matchup:
                continue
            row_pick_key = _norm_key(r.get("pick"))
            if target_pick_key and row_pick_key != target_pick_key:
                continue
            raw_res = str(r.get(res_col) or "").strip().upper()
            if raw_res in OUTCOME_MAP:
                best_row = r
                break

    if best_row is None:
        return "PENDING", 0.0

    outcome = OUTCOME_MAP[str(best_row.get(res_col) or "").strip().upper()]
    pnl = _american_pnl_1u(outcome, entry.get("odds"), best_row.get(pnl_col))
    return outcome, pnl


def _summarize_entries(items: List[Tuple[Dict[str, Any], str, float]]) -> Dict[str, Any]:
    wins = sum(1 for _, o, _ in items if o == "WIN")
    losses = sum(1 for _, o, _ in items if o == "LOSS")
    pushes = sum(1 for _, o, _ in items if o == "PUSH")
    voids = sum(1 for _, o, _ in items if o == "VOID")
    pending = sum(1 for _, o, _ in items if o == "PENDING")
    units = round(sum(u for _, o, u in items if o in ("WIN", "LOSS", "PUSH")), 2)
    decided = wins + losses
    win_pct = (wins / decided * 100.0) if decided > 0 else None
    return {
        "total": len(items),
        "wins": wins,
        "losses": losses,
        "pushes": pushes,
        "voids": voids,
        "pending": pending,
        "units": units,
        "decided": decided,
        "win_pct": win_pct,
    }


def _fmt_record_short(s: Dict[str, Any]) -> str:
    if s["total"] == 0:
        return "No plays sent"
    wl = f"{s['wins']}-{s['losses']}" + (f"-{s['pushes']}" if s["pushes"] else "")
    if s["decided"] == 0:
        return f"`{wl}` · {s['pending']} pending"
    parts = [f"**{wl}**", f"`{_fmt_units(s['units'])}`"]
    if s["win_pct"] is not None:
        parts.append(f"`{s['win_pct']:.1f}%`")
    if s["pending"]:
        parts.append(f"({s['pending']} pend.)")
    return " · ".join(parts)


def _build_record_embed(today_et: datetime) -> Optional[Dict[str, Any]]:
    sent_log = _load_sent_log()
    if not sent_log:
        return {
            "title": "📈  Discord Tracked Record",
            "color": COLOR_RECORD,
            "fields": [
                {"name": "⏪ Yesterday", "value": "No plays sent yet", "inline": True},
                {"name": "🏆 All-Time Sent", "value": "Tracking starts today", "inline": True},
            ],
        }

    ledgers = _load_csv_ledgers()
    graded = [(entry, *_match_outcome(entry, ledgers)) for entry in sent_log]

    yest_dt = today_et - timedelta(days=1)
    yest_ymd = yest_dt.strftime("%Y%m%d")
    yest_label = yest_dt.strftime("%b %d")

    yest_items = [g for g in graded if _norm_date(g[0].get("date_ymd")) == yest_ymd]
    yest_stats = _summarize_entries(yest_items)
    all_stats = _summarize_entries(graded)

    fields: List[Dict[str, Any]] = [
        {"name": f"⏪ Yesterday ({yest_label})", "value": _fmt_record_short(yest_stats), "inline": True},
        {"name": "🏆 All-Time Sent", "value": _fmt_record_short(all_stats), "inline": True},
    ]

    if yest_items:
        icon_map = {"WIN": "✅", "LOSS": "❌", "PUSH": "➖", "VOID": "⚪", "PENDING": "⏳"}
        lines: List[str] = []
        for entry, outcome, pnl in yest_items[:8]:
            icon = icon_map.get(outcome, "⏳")
            sport = str(entry.get("sport") or "").upper()
            who = entry.get("player") or entry.get("matchup") or ""
            pick = str(entry.get("pick") or "").strip()
            if who and who.lower() in pick.lower():
                desc = f"**{sport} · {pick}**"
            else:
                desc = f"**{sport} · {who}** {pick}".strip()
            tail = _fmt_units(pnl) if outcome in ("WIN", "LOSS", "PUSH") else outcome.title()
            lines.append(f"{icon} {desc}  `{tail}`")
        if len(yest_items) > 8:
            lines.append(f"*+ {len(yest_items) - 8} more sent yesterday*")
        recap_text = "\n".join(lines)[:MAX_FIELD_CHARS]
        fields.append({
            "name": f"Yesterday's Plays Recap ({yest_label})",
            "value": recap_text,
            "inline": False,
        })

    return {
        "title": "📈  Discord Tracked Record",
        "color": COLOR_RECORD,
        "fields": fields,
    }


# ---------------------------------------------------------------------------
# Embed builder
# ---------------------------------------------------------------------------

def _build_play_field(p: Dict[str, Any]) -> Dict[str, Any]:
    sport = str(p.get("sport") or "").upper()
    emoji = SPORT_EMOJI.get(sport, "🎯")
    kind = str(p.get("kind") or "PROP").upper()
    player = str(p.get("player") or "").strip()
    matchup = str(p.get("matchup") or "").strip()
    pick = str(p.get("pick") or "").strip()
    tip = _fmt_tip(p.get("tip_et"))
    venue = str(p.get("venue") or "").strip()
    odds = _fmt_odds(p.get("odds"))
    is_lock = str(p.get("pick_bucket") or "").upper() == "LOCK"
    badge = "⭐ " if is_lock else ""

    meta_parts = [x for x in (matchup, tip) if x]
    meta = f"  ({ ' · '.join(meta_parts) })" if meta_parts else ""

    if kind == "PROP" and player:
        name = f"{badge}{emoji} {sport} • {player}{meta}"
    else:
        name = f"{badge}{emoji} {sport} • {matchup or 'Game Line'}" + (f"  ({tip})" if tip else "")
        if matchup and pick.startswith(matchup):
            pick = pick[len(matchup):].strip()

    line1 = f"**{pick}**"
    proj = p.get("proj")
    if proj not in (None, ""):
        line1 += f"  ·  Proj `{proj}`"

    row2 = [f"`{odds}` {venue}".strip()]
    wp = p.get("win_prob_pct")
    if wp is not None:
        try:
            row2.append(f"Win `{float(wp):.1f}%`")
        except (TypeError, ValueError):
            pass
    edge = p.get("edge_pct")
    if edge is not None:
        try:
            row2.append(f"Edge `{float(edge):+.1f}%`")
        except (TypeError, ValueError):
            pass

    row3: List[str] = []
    no_chase = str(p.get("no_chase_odds") or "").strip()
    if no_chase:
        row3.append(f"Max `{no_chase}`")
    kelly = p.get("adj_kelly_pct") if p.get("adj_kelly_pct") is not None else p.get("kelly_pct")
    if kelly is not None:
        try:
            if float(kelly) > 0:
                row3.append(f"Kelly `{float(kelly):.1f}%`")
        except (TypeError, ValueError):
            pass
    if p.get("is_sniper"):
        row3.append("`SNIPER`")

    value_lines = [line1, " · ".join(row2)]
    if row3:
        value_lines.append(" · ".join(row3))

    return {
        "name": name[:256],
        "value": "\n".join(value_lines)[:MAX_FIELD_CHARS],
        "inline": False,
    }


def _section_embed(
    title: str,
    color: int,
    plays: List[Dict[str, Any]],
    max_items: int,
    subtitle: str = "",
) -> Dict[str, Any]:
    shown = plays[:max_items]
    extra = len(plays) - len(shown)
    fields = [_build_play_field(p) for p in shown]
    if extra > 0:
        fields.append({
            "name": f"+ {extra} more on dashboard",
            "value": f"[View full board on GreenCheck →]({DASHBOARD_URL})",
            "inline": False,
        })
    embed: Dict[str, Any] = {
        "title": title,
        "color": color,
        "fields": fields,
    }
    if subtitle:
        embed["description"] = subtitle
    if len(shown) == 1 and str(shown[0].get("kind") or "").upper() == "PROP":
        hs = str(shown[0].get("headshot_url") or "").strip()
        if hs.startswith("https://"):
            embed["thumbnail"] = {"url": hs}
    return embed


def _total_embed_chars(embeds: List[Dict[str, Any]]) -> int:
    total = 0
    for e in embeds:
        total += len(e.get("title", "")) + len(e.get("description", ""))
        total += len((e.get("footer") or {}).get("text", ""))
        for f in (e.get("fields") or []):
            total += len(f.get("name", "")) + len(f.get("value", ""))
    return total


def build_payload(
    data: Dict[str, Any],
    max_per_section: int = 8,
    include_paper: bool = False,
) -> Tuple[Dict[str, Any], List[Dict[str, Any]], str]:
    now_et = datetime.now(ET_TZ)
    today_ymd = now_et.strftime("%Y%m%d")
    date_label = now_et.strftime("%a, %b %d, %Y")
    updated_et = str(data.get("updated_et") or now_et.strftime("%b %d · %I:%M %p ET"))

    today_live = _dedupe_plays([
        p for p in (data.get("plays") or [])
        if _is_same_day(p, today_ymd) and _qualifies_live(p)
    ])

    locks = sorted(
        [p for p in today_live if str(p.get("pick_bucket") or "").upper() == "LOCK"],
        key=_sort_key,
    )
    grade_a_props = sorted(
        [
            p for p in today_live
            if str(p.get("pick_bucket") or "").upper() != "LOCK"
            and str(p.get("kind") or "PROP").upper() == "PROP"
        ],
        key=_sort_key,
    )
    grade_a_games = sorted(
        [
            p for p in today_live
            if str(p.get("pick_bucket") or "").upper() != "LOCK"
            and str(p.get("kind") or "PROP").upper() != "PROP"
        ],
        key=_sort_key,
    )

    paper_games: List[Dict[str, Any]] = []
    if include_paper:
        paper_games = sorted(
            _dedupe_plays([
                p for p in (data.get("shadow_plays") or [])
                if _is_same_day(p, today_ymd)
                and str(p.get("kind") or "").upper() != "PROP"
                and str(p.get("pick_bucket") or "").upper() == "PAPER"
                and str(p.get("grade") or "").upper() == "A"
            ]),
            key=_sort_key,
        )

    n_props = sum(1 for p in today_live if str(p.get("kind") or "PROP").upper() == "PROP")
    n_games = len(today_live) - n_props
    n_locks = len(locks)
    n_grade_a = len(today_live) - n_locks

    header: Dict[str, Any] = {
        "title": f"🟢 GreenCheck Daily Card  •  {date_label}",
        "url": DASHBOARD_URL,
        "description": "Same-day live **A+** & **Grade A** plays · ranked by edge",
        "color": COLOR_HEADER,
        "fields": [
            {"name": "⭐ A+", "value": f"**{n_locks}**", "inline": True},
            {"name": "🅰️ Grade A", "value": f"**{n_grade_a}**", "inline": True},
            {"name": "📊 Mix", "value": f"**{n_props}** Props · **{n_games}** Games", "inline": True},
        ],
    }

    embeds: List[Dict[str, Any]] = [header]

    rec_embed = _build_record_embed(now_et)
    if rec_embed:
        embeds.append(rec_embed)

    if locks:
        embeds.append(_section_embed(
            f"⭐  A+ PICKS ({len(locks)})",
            COLOR_LOCKS,
            locks,
            max_per_section,
        ))
    if grade_a_props:
        embeds.append(_section_embed(
            f"🅰️  GRADE A — PLAYER PROPS ({len(grade_a_props)})",
            COLOR_PROPS,
            grade_a_props,
            max_per_section,
        ))
    if grade_a_games:
        embeds.append(_section_embed(
            f"🏟️  GRADE A — GAME LINES ({len(grade_a_games)})",
            COLOR_GAMES,
            grade_a_games,
            max_per_section,
        ))
    if paper_games:
        embeds.append(_section_embed(
            f"📝  PAPER WATCH — GAME LINES ({len(paper_games)})",
            COLOR_PAPER,
            paper_games,
            max_per_section,
            subtitle="Quarantined by the model (shadow/paper only — not live bets).",
        ))
    if not today_live:
        embeds.append({
            "title": "No qualifying plays today",
            "description": f"No live non-trap A+ or Grade A bets are on today's slate yet.\n[Open dashboard →]({DASHBOARD_URL})",
            "color": COLOR_PAPER,
        })

    footer_text = f"Updated {updated_et}  •  Same-day live plays only  •  1u flat record"
    embeds[-1]["footer"] = {"text": footer_text}

    while _total_embed_chars(embeds) > MAX_TOTAL_EMBED_CHARS and len(embeds) > 1:
        last = embeds[-1]
        if len(last.get("fields") or []) > 1:
            last["fields"].pop()
        else:
            embeds.pop()
        embeds[-1]["footer"] = {"text": footer_text}

    # Exact list of live plays actually displayed (capped to max_per_section per group)
    posted_plays = locks[:max_per_section] + grade_a_props[:max_per_section] + grade_a_games[:max_per_section]

    payload = {
        "username": "Model Picks",
        "embeds": embeds[:10],
    }
    digest = hashlib.sha256(json.dumps(payload, sort_keys=True).encode("utf-8")).hexdigest()
    return payload, posted_plays, digest


def _post_webhook(webhook_url: str, payload: Dict[str, Any]) -> Tuple[bool, str]:
    body = json.dumps(payload).encode("utf-8")
    for attempt in range(2):
        req = urllib.request.Request(
            webhook_url,
            data=body,
            headers={
                "Content-Type": "application/json",
                "User-Agent": "GreenCheckProps/1.0",
            },
            method="POST",
        )
        try:
            with urllib.request.urlopen(req, timeout=12) as resp:
                if 200 <= resp.status < 300:
                    return True, f"HTTP {resp.status}"
                return False, f"HTTP {resp.status}"
        except urllib.error.HTTPError as exc:
            if exc.code == 429 and attempt == 0:
                try:
                    info = json.loads(exc.read().decode("utf-8", errors="ignore"))
                    wait = min(float(info.get("retry_after", 1.5)), 5.0)
                except Exception:
                    wait = 1.5
                time.sleep(wait)
                continue
            return False, f"HTTP {exc.code}"
        except Exception as exc:
            return False, str(exc)
    return False, "rate-limited"


def main() -> int:
    ap = argparse.ArgumentParser(description="Send daily same-day GreenCheck LOCK + Grade A card to Discord.")
    ap.add_argument("--dry-run", action="store_true", help="Print preview without sending to Discord")
    ap.add_argument("--force", action="store_true", help="Send even if a summary card was already posted today")
    ap.add_argument("--include-paper", action="store_true", help="Also include today's Grade A PAPER game lines")
    ap.add_argument("--max-per-section", type=int, default=8, help="Max plays shown per section to avoid clutter")
    args = ap.parse_args()

    if not DATA_PATH.exists():
        print(f"[DISCORD] Missing {DATA_PATH}")
        return 1

    data = json.loads(DATA_PATH.read_text(encoding="utf-8-sig"))
    payload, posted_plays, digest = build_payload(
        data,
        max_per_section=args.max_per_section,
        include_paper=args.include_paper,
    )

    if args.dry_run:
        for i, e in enumerate(payload["embeds"], 1):
            print(f"--- EMBED {i} (color=#{e['color']:06X}) ---")
            print(e.get("title", ""))
            if e.get("url"):
                print(f"URL: {e['url']}")
            if e.get("description"):
                print(e["description"])
            if e.get("thumbnail"):
                print(f"Thumbnail: {e['thumbnail']['url']}")
            for f in e.get("fields", []):
                print(f"\n  [{f['name']}]\n  " + f["value"].replace("\n", "\n  "))
            if e.get("footer"):
                print(f"\n  -- {e['footer']['text']}")
            print()
        return 0

    now_et = datetime.now(ET_TZ)
    today_et = now_et.strftime("%Y-%m-%d")
    today_ymd = now_et.strftime("%Y%m%d")

    state: Dict[str, Any] = {}
    if STATE_PATH.exists():
        try:
            state = json.loads(STATE_PATH.read_text(encoding="utf-8"))
        except Exception:
            state = {}

    if not args.force and state.get("last_sent_date") == today_et:
        print(f"[DISCORD] Daily summary already sent for {today_et}; skipping (use --force to resend).")
        return 0

    webhook_url = _load_webhook_url()
    if not (
        webhook_url.startswith("https://discord.com/api/webhooks/")
        or webhook_url.startswith("https://discordapp.com/api/webhooks/")
    ):
        print("[DISCORD] No valid discord_webhook_url configured in secrets.json or DISCORD_WEBHOOK_URL.")
        return 1

    ok, detail = _post_webhook(webhook_url, payload)
    if not ok:
        print(f"[DISCORD] Failed to send daily picks card: {detail}")
        return 1

    added = _record_sent_plays(posted_plays, today_ymd)

    STATE_PATH.parent.mkdir(parents=True, exist_ok=True)
    STATE_PATH.write_text(
        json.dumps(
            {
                "last_sent_date": today_et,
                "last_payload_hash": digest,
                "sent_at_et": now_et.isoformat(),
                "plays_logged": added,
            },
            indent=2,
        ),
        encoding="utf-8",
    )
    print(f"[DISCORD] Daily picks card sent ({detail}); logged {added} new sent play(s).")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
