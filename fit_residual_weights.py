#!/usr/bin/env python3
"""
Residual-to-Line Regularized Ridge Weight Learner (0 Odds API credits!).

Instead of trusting hand-picked multipliers or standalone raw projections, fits
exact closed-form Ridge weights predicting:
    y = actual - market_line
from:
    x = model_proj - market_line

Outputs optimal market-blending weight `w_model` in [0, 1] per (sport, market):
    proj_resid = line + w_model * (proj_raw - line) + intercept

Uses time-ordered walk-forward evaluation (no leakage!) so any market where
the model loses to the line gets shrunk heavily toward `w_model ≈ 0.0–0.25`.
Saves learned parameters to `cache/residual_weights.json`.
"""
from __future__ import annotations

import argparse
import csv
import json
import re
from collections import defaultdict
from pathlib import Path
from typing import Any, Dict, List, Tuple

import numpy as np

ROOT = Path(__file__).resolve().parent
BACKUP = ROOT / "cache" / "records_backup_20261228"
OUT_PATH = ROOT / "cache" / "residual_weights.json"


def _fit_ridge_1d(dx: np.ndarray, dy: np.ndarray, lam: float = 35.0) -> Tuple[float, float]:
    """Fit dy ≈ w * dx + b with strong non-collapsing L2 shrinkage on w toward 0.20 and b toward 0."""
    n = max(len(dx), 1)
    scale = max(float(np.var(dx)), 0.50)
    lam_w = lam * scale
    lam_b = lam
    w_prior = 0.20
    num = float(np.sum(dx * dy)) + lam_w * w_prior
    den = float(np.sum(dx * dx)) + lam_w
    w = float(np.clip(num / max(den, 1e-6), 0.0, 0.55))
    b = float(np.sum(dy - w * dx) / (n + lam_b))
    return w, b


def run_residual_fit(include_backup: bool = False) -> Dict[str, Any]:
    specs = [
        ("NBA", "history.csv", "outcome"),
        ("NFL", "nfl_history.csv", "result"),
        ("NHL", "nhl_history.csv", "result"),
    ]
    roots = [BACKUP, ROOT] if include_backup and BACKUP.exists() else [ROOT]
    groups: Dict[str, List[Tuple[str, float, float, float]]] = defaultdict(list)
    for base in roots:
        for sp, fn, rc in specs:
            fp = base / fn
            if not fp.exists():
                continue
            with fp.open("r", encoding="utf-8", errors="ignore", newline="") as f:
                for r in csv.DictReader(f):
                    res = str(r.get(rc) or "").upper()
                    if res not in ("W", "WIN", "L", "LOSS"):
                        continue
                    try:
                        ln = float(r["line"])
                        prj = float(r["proj"])
                        act = float(r["actual"])
                    except Exception:
                        continue
                    d = str(r.get("date") or "").replace("-", "")[:8]
                    mk_norm = re.sub(r"[^A-Z0-9]+", "_", str(r.get("market") or "").upper()).strip("_")
                    mk = f"{sp}_{mk_norm}"
                    groups[mk].append((d, ln, prj, act))

    out: Dict[str, Any] = {}
    print(f"=== RESIDUAL-TO-LINE RIDGE WEIGHTS (y = actual - line, include_backup={include_backup}) ===")
    for mk, rows in sorted(groups.items()):
        rows.sort(key=lambda x: x[0])
        n = len(rows)
        lns = np.array([x[1] for x in rows], dtype=float)
        prjs = np.array([x[2] for x in rows], dtype=float)
        acts = np.array([x[3] for x in rows], dtype=float)
        dx = prjs - lns
        dy = acts - lns
        line_mae = float(np.mean(np.abs(dy)))
        mod_mae = float(np.mean(np.abs(acts - prjs)))
        # Stronger shrinkage at small n so noisy slices never jump to w_model=0.85!
        w_fit, b_fit = _fit_ridge_1d(dx, dy, lam=25.0)
        # Walk-forward OOS check when n >= 10
        oos_mae = None
        if n >= 10:
            preds_oos = []
            trues_oos = []
            split = max(5, n // 2)
            for i in range(split, n):
                wi, bi = _fit_ridge_1d(dx[:i], dy[:i], lam=25.0)
                preds_oos.append(lns[i] + wi * dx[i] + bi)
                trues_oos.append(acts[i])
            oos_mae = round(float(np.mean(np.abs(np.array(trues_oos) - np.array(preds_oos)))), 3)
        beats = mod_mae < line_mae
        out[mk] = {
            "n": n,
            "w_model": round(w_fit, 3),
            "bias_corr": round(b_fit, 3),
            "model_mae": round(mod_mae, 3),
            "line_mae": round(line_mae, 3),
            "oos_resid_mae": oos_mae,
            "beats_line_mae": bool(beats),
            "proj_bias": round(float(np.mean(prjs - acts)), 3),
        }
        print(f"  {mk:14s} | n={n:2d} | ModelMAE={mod_mae:5.2f} vs LineMAE={line_mae:5.2f} ({'BEAT' if beats else 'LOSE'}) | w_model={w_fit:.2f} bias_corr={b_fit:+.2f} | OOS_ResidMAE={oos_mae}")

    OUT_PATH.parent.mkdir(parents=True, exist_ok=True)
    OUT_PATH.write_text(json.dumps(out, indent=2), encoding="utf-8")
    print(f"Saved residual weights to: {OUT_PATH}")
    return out


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--include-backup", action="store_true", help="Include cache/records_backup_20261228 in fit")
    args = ap.parse_args()
    run_residual_fit(include_backup=args.include_backup)
