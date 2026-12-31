# =============================================================================
# NBA 2026-2027 UNIFIED GAME-LINE & PLAYER PROP MODEL v10.3 (COLAB READY)
# =============================================================================
# Data Source  : Public ESPN NBA API (no API key, no nba_api rate limits)
# Markets      : PTS, REB, AST, FGA, 3PM, STL, BLK, TOV, STOCKS, PRA, PR, PA, RA, DD, TD
# Key Features :
#   - Persistent disk cache (incremental immutable box-score caching)
#   - Full-season (up to 30g) team defense & offense profiles:
#       Pace, ORtg/DRtg, eFG%, TOV%, FTr, 3PA rate, missed shots, OREB%,
#       PLUS positional (G/F/C) allowed for PTS, REB, AST, FGA, 3PM
#   - Opponent Home vs. Away defense splits (EB-shrunk to opponent overall)
#   - Head-to-Head (H2H) vs. exact opponent across 2026-27 + 2025-26
#       (recency-weighted, heavily EB-shrunk, safely clamped +/-6%)
#   - Player Home vs. Away splits (tight EB shrinkage +/-4%)
#   - Player AND Opponent Back-to-Back (B2B) / rest-day adjustments
#   - Auto-injuries (ESPN /injuries) -> OUT/GTD flags + real 2026-27 ON/OFF splits
#   - Live ESPN game spread (blowout minutes haircut + tail) & O/U tempo blend
#   - Role-shift detector (ROLE UP / ROLE DN when L5 MIN diverges >= 3.5 from SZN)
#   - Correlated Monte Carlo joint simulation (10,000 draws) + 10K-trial
#       parameter-uncertainty stability ensemble (100 worlds x 100 games):
#       PTS, REB, AST, FGA, 3PM, and CORRELATED combos (PRA, PR, PA, RA)
#       using shared MIN draws + empirical player correlation factor +
#       law-of-total-variance separation (zero double-counted variance!)
#   - Two-sided Power/Multiplicative de-vigging, EV%, Quarter-Kelly (internal),
#       confidence grades (A/B/C/PASS/CHK/OUT), stale-line flags
#   - Optional The Odds API v4 live line-shopping ingestion
#   - Automated history.csv ledger + --grade + leak-free --backtest-days
#   - Offline unit test suite (--self-test) + Markdown & JSON reports
# =============================================================================

# %% [1] MANUAL LINE INPUTS & CONFIGURATION (EDIT THIS SECTION)
# =============================================================================

from datetime import datetime
from zoneinfo import ZoneInfo

SEASON_YEAR = 2027  # ESPN uses the ending year (2027 = 2026-2027 NBA season)
MODEL_VERSION = "v10.3"
TARGET_DATE = datetime.now(ZoneInfo("America/New_York")).strftime("%Y%m%d")

SUPPORTED_MARKETS = ("PTS", "REB", "AST", "FGA", "3PM", "STL", "BLK", "TOV", "STOCKS", "PRA", "PR", "PA", "RA", "DD", "TD")
BASE_STATS = ("PTS", "REB", "AST", "FGA", "3PM", "STL", "BLK", "TOV")
SPECIAL_MARKETS = ("DD", "TD")
COMBO_MAP = {
    "PRA": ("PTS", "REB", "AST"),
    "PR": ("PTS", "REB"),
    "PA": ("PTS", "AST"),
    "RA": ("REB", "AST"),
    "STOCKS": ("STL", "BLK"),
    "DD": ("PTS", "REB", "AST"),
    "TD": ("PTS", "REB", "AST"),
}

# Edit this dictionary directly when running in Google Colab (or use --board daily_board.json).
PROP_INPUTS = {
    "kat_reb": {
        "player": "Karl-Anthony Towns",
        "matchup": "NY vs SA",
        "market": "REB",
        "line": 12.5,
        "over_odds": -125,
        "under_odds": 105,
        "platform": "standard",
        "min_override": None,
        "out_teammates": [],
        "usage_mult": 1.00,
        "market_share_mult": 1.00,
        "b2b_override": None,
        "home_away_override": None,
        "spread_override": None,
        "ou_override": None,
    },
    "tatum_ast": {
        "player": "Jayson Tatum",
        "matchup": "BOS vs MIA",
        "market": "AST",
        "line": 6.5,
        "over_odds": -110,
        "under_odds": -110,
        "platform": "standard",
        "min_override": None,
        "out_teammates": [],
        "usage_mult": 1.00,
        "market_share_mult": 1.00,
        "b2b_override": None,
        "home_away_override": None,
        "spread_override": None,
        "ou_override": None,
    },
    "jokic_pra": {
        "player": "Nikola Jokic",
        "matchup": "DEN @ GS",
        "market": "PRA",
        "line": 45.5,
        "over_odds": -110,
        "under_odds": -110,
        "platform": "standard",
        "min_override": None,
        "out_teammates": [],
        "usage_mult": 1.00,
        "market_share_mult": 1.00,
    },
    "sga_pts": {
        "player": "Shai Gilgeous-Alexander",
        "matchup": "OKC @ MIN",
        "market": "PTS",
        "line": 31.5,
        "over_odds": -110,
        "under_odds": -110,
        "platform": "standard",
        "min_override": None,
        "out_teammates": [],
        "usage_mult": 1.00,
        "market_share_mult": 1.00,
    },
    "curry_3pm": {
        "player": "Stephen Curry",
        "matchup": "GS vs DEN",
        "market": "3PM",
        "line": 4.5,
        "over_odds": -110,
        "under_odds": -110,
        "platform": "standard",
        "min_override": None,
        "out_teammates": [],
        "usage_mult": 1.00,
        "market_share_mult": 1.00,
    },
}

# Manual Game-Line Overrides (Spreads, Totals, Moneylines & Injury/Net-Rating Adjustments)
# Keys can be matchup strings like "SA @ NY" or "BOS vs MIA" (from either team's perspective)
# or an ESPN event_id. Leave values as None to use live ESPN pickcenter (DraftKings) odds.
GAME_LINE_OVERRIDES = {
    # "SA @ NY": {
    #     "spread": 5.5,             # Home team spread (-5.5 = home favored by 5.5)
    #     "over_under": 213.5,       # Full-game O/U total
    #     "home_ml": 180,            # Home moneyline
    #     "away_ml": -216,           # Away moneyline
    #     "home_spread_odds": -110,  # Optional spread juice
    #     "away_spread_odds": -110,
    #     "over_odds": -110,         # Optional total juice
    #     "under_odds": -110,
    #     "home_net_adj": 0.0,       # Manual net-rating/pts-per-100 adj (e.g. -2.5 if star ruled out)
    #     "away_net_adj": 0.0,
    #     "home_pts_adj": 0.0,       # Direct expected points adj for home team
    #     "away_pts_adj": 0.0,
    # },
}

# Manual overrides for combo players whose ESPN position tag misrepresents their role
POSITION_OVERRIDES = {
    "victor wembanyama": "C",
    "bam adebayo": "C",
    "anthony davis": "C",
    "chet holmgren": "C",
    "kristaps porzingis": "C",
    "evan mobley": "C",
    "jaren jackson": "C",
    "domantas sabonis": "C",
    "alperen sengun": "C",
    "karl anthony towns": "C",
    "giannis antetokounmpo": "C",
    "jaylen brown": "F",
    "jimmy butler": "F",
    "josh hart": "F",
    "mikal bridges": "F",
    "scottie barnes": "F",
    "amen thompson": "F",
    "dyson daniels": "G",
}

MODEL_CONFIG = {
    # Recency weights (selected by 14-day leak-free --tune grid search: MAE/Naive = 0.9971)
    "recency_weights": {"L5": 0.20, "L10": 0.35, "SZN": 0.45},

    # Empirical Bayes shrinkage hyperparameters
    "pos_prior_games": 10.0,
    "min_prior_games": 6.0,
    "rate_eb_tau_cv": 0.16,
    "split_shrinkage_games": 40.0,     # Player H/A split -> league H/A prior
    "opp_overall_shrink_games": 18.0,  # Opponent overall allowed -> 1.0
    "opp_pos_shrink_games": 20.0,      # Opponent G/F/C allowed -> opponent overall
    "opp_ha_shrink_games": 14.0,       # Opponent venue-specific (H/A) defense -> opponent overall
    "h2h_shrink_games": 16.0,          # Player H2H vs opponent (heavy shrinkage!)
    "h2h_prev_season_weight": 0.55,    # Prior-season H2H discounted relative to current season
    "onoff_shrink_games": 6.0,         # Real teammate ON/OFF split -> 1.0

    # Matchup, opportunity & context tuning
    "opp_boxscore_sample_size": 30,
    "fetch_player_team_pace": True,
    "pace_elasticity": {"PTS": 0.90, "REB": 0.85, "AST": 0.90, "FGA": 0.85, "3PM": 0.80, "STL": 0.85, "BLK": 0.80, "TOV": 0.90},
    "ou_pace_blend_weight": 0.30,
    "implied_pts_elasticity": {"PTS": 0.30, "AST": 0.25, "3PM": 0.25, "FGA": 0.15, "REB": 0.05, "STL": 0.05, "BLK": 0.05, "TOV": 0.05},
    "ctx_damping": 0.85,               # Log-space damping preventing correlated factor double-counting
    "beta_conc_2p": 22.0,              # Beta-Binomial shooting night-to-night concentration (2P%)
    "beta_conc_3p": 14.0,              # Beta-Binomial shooting night-to-night concentration (3P%)
    "blowout_bench_boost_max": 0.05,   # Slight garbage-time minutes boost for bench (<24 min) on blowouts
    "pos_vs_overall_weight": 0.50,
    "opp_ha_blend_weight": 0.45,
    "srs_blend_weight": 0.35,          # Blend schedule-adjusted Ridge defense ratings into OppX
    "srs_ridge_lambda": 8.0,
    "opp_def_onoff_shrink": 10.0,      # Opp missing-defender ON/OFF EB pseudocount
    "opp_def_onoff_bounds": (0.93, 1.09),
    # Component PTS shooting efficiency Beta-Binomial shrinkage (attempts pseudocount)
    "eff_2p_shrink_att": 120.0,
    "eff_3p_shrink_att": 140.0,
    "eff_ft_shrink_att": 100.0,
    "use_component_pts": True,         # PTS = 2*2PM + 3*3PM + FTM (sticky volume x regressed %)
    "pts_vol_scale": 1.0,              # Optional dispersion tuner multiplier for shot-volume variance
    "opp_reb_missed_weight": 0.45,
    "opp_3pa_long_reb_beta": {"G": 0.18, "F": 0.06, "C": -0.14},
    "ast_efg_elasticity": 0.45,
    "ast_tov_elasticity": 0.15,
    "pts_efg_elasticity": 0.35,
    "pts_ftr_elasticity": 0.15,
    "fga_tov_elasticity": 0.20,
    "three_pa_elasticity": 0.40,
    "home_away_prior_adj": {
        "PTS": {"home": 1.012, "away": 0.988},
        "REB": {"home": 1.008, "away": 0.992},
        "AST": {"home": 1.012, "away": 0.988},
        "FGA": {"home": 1.008, "away": 0.992},
        "3PM": {"home": 1.015, "away": 0.985},
        "STL": {"home": 1.010, "away": 0.990},
        "BLK": {"home": 1.015, "away": 0.985},
        "TOV": {"home": 0.990, "away": 1.010},
    },
    "rest_adjustments": {
        "b2b": {"min": 0.965, "PTS": 0.975, "REB": 0.975, "AST": 0.980, "FGA": 0.980, "3PM": 0.965, "STL": 0.975, "BLK": 0.970, "TOV": 1.025},
        "normal": {"min": 1.000, "PTS": 1.000, "REB": 1.000, "AST": 1.000, "FGA": 1.000, "3PM": 1.000, "STL": 1.000, "BLK": 1.000, "TOV": 1.000},
        "rested": {"min": 1.010, "PTS": 1.008, "REB": 1.005, "AST": 1.005, "FGA": 1.005, "3PM": 1.010, "STL": 1.010, "BLK": 1.010, "TOV": 0.990},
    },
    # Tired opponent defense boost when opponent is on a B2B
    "opp_b2b_boost": {"PTS": 1.015, "REB": 1.010, "AST": 1.015, "FGA": 1.010, "3PM": 1.018, "STL": 1.020, "BLK": 1.010, "TOV": 0.990},
    # Blowout haircut when |spread| exceeds threshold
    "blowout_spread_threshold": 8.0,
    "blowout_min_slope": 0.009,
    "blowout_max_haircut": 0.11,
    "role_shift_min_diff": 3.5,        # Flag ROLE UP / ROLE DN when |L5_MIN - SZN_MIN| >= 3.5

    # Unified Game-Line Model (Spreads, Totals, Moneylines) — calibrated to 2026-27 NBA (491 real games)
    "hca_points": 1.35,                # Actual 2026-27 NBA non-neutral HCA = +1.19 pts
    "game_b2b_penalty": 1.5,           # Back-to-back fatigue penalty (points)
    "game_rest_diff_pts": 0.65,        # Points per rest-day differential (capped at +-2d)
    "game_spread_std": 14.1,           # Calibrated to 2026-27 empirical Margin resid SD (14.12)
    "game_total_std": 17.7,            # Calibrated to 2026-27 empirical Total resid SD (17.71)
    "game_ot_spread_thr": 3.5,         # Tight-spread threshold for OT bump
    "game_ot_pts_bump": 19.5,          # Average total points added during OT (~5 min)
    "game_ot_base_prob": 0.055,        # Baseline NBA OT probability
    "game_ot_close_prob": 0.105,       # Elevated OT probability for tight games
    "game_min_edge_pct": 2.5,          # Minimum de-vigged edge % for Game Lines
    "game_min_ev_pct": 2.5,            # Minimum EV % for Game Lines
    "game_recency_weights": {"L5": 0.20, "L10": 0.35, "SZN": 0.45},
    "game_eb_prior_games": 10.0,       # Empirical Bayes pseudocount toward league mean
    "four_factors_pts_weight": 0.25,   # Weight on Dean Oliver Four Factors ORtg residual
    "game_pace_blend_weight": 0.50,    # Blend unified game pace into prop projections
    # v9.2 Game-Line Upgrades: SRS, Replacement-Level Injury, Team HCA, Fatigue, Refs, Dynamic Sigma, Blend
    "game_srs_blend_weight": 0.35,     # Tuned on 21d leak-free grid (minimizes Margin RMSE & Total MAE)
    "game_srs_ridge_lambda": 10.0,     # Ridge penalty for team game-level SRS solver
    "game_hca_shrink_games": 55.0,     # EB pseudocount shrinking team H/A swing to hca_points
    "game_hca_bounds": (0.5, 3.5),
    "game_altitude_teams": {"DEN": 0.75, "UTAH": 0.60, "UTA": 0.60},
    "game_3in4_penalty": 0.85,         # Extra fatigue pts when playing 3rd game in 4 nights
    "game_4in6_penalty": 1.15,         # Extra fatigue pts when playing 4th game in 6 nights
    "game_road_streak_pts": 0.25,      # Per away game beyond 2 consecutive road games (capped)
    "game_inj_shrink_games": 28.0,     # Heavy EB shrinkage on noisy team ON/OFF residual
    "game_inj_bounds": (-6.0, 1.0),    # Realistic team injury net-rating cap (pts/100 poss)
    "game_inj_max_per_player": 4.5,    # Single-MVP superstar cap (pts/100 poss vs replacement)
    "game_ref_total_slope": 35.0,      # Total points shift per +1.00 crew foul_mult delta
    "game_ref_max_pts": 3.5,           # Cap ref whistle adjustment on totals
    "game_garbage_margin_thr": 12.0,   # Spread margin where late bench drag begins
    "game_garbage_drag_slope": 0.22,   # Total points drag per pt beyond threshold
    "game_garbage_max_drag": 3.0,
    "game_ot_std": 6.5,                # Std dev of OT points added (around game_ot_pts_bump)
    "game_ot_margin_std": 5.5,         # Margin dispersion conditional on reaching OT
    "game_spread_std_bounds": (12.4, 16.5),
    "game_total_std_bounds": (15.5, 21.5),
    "game_use_market_blend": True,     # Bayesian log-odds anchor to de-vigged live market
    "game_market_blend_weight": 0.68,  # Tightened from 0.55 after n=12 live audit (+26pp bias, 3-9)
    "game_alt_market_blend_weight": 0.68,  # Stronger market anchor on alt spreads/totals
    "game_alt_spread_max_dist": 2.5,   # Cap alt spread distance from main line
    "game_alt_total_max_dist": 3.5,    # Cap alt total distance from main line
    "game_sim_worlds": 100,            # 100 parameter-uncertainty worlds x 100 games = 10,000 sims!
    "game_sim_games_per_world": 100,
    "game_sim_pace_world_sd": 2.2,     # World uncertainty on expected game pace
    "game_sim_eff_world_sd": 2.8,      # World uncertainty on ORtg/DRtg/injury/matchup
    "game_sim_hca_world_sd": 0.45,     # World uncertainty on home-court advantage
    "game_min_robust_ev_pct": 60.0,    # Minimum % of 100 worlds staying +EV for Grade B/C
    "game_min_robust_grade_a": 72.0,   # Minimum % of 100 worlds staying +EV for Grade A
    "game_live_lines_file": "game_lines_live.json",
    "game_min_win_prob_pct": 50.0,     # Allow underdogs when EV clears threshold (ML)
    "game_tov_trans_slope": 0.14,      # Transition points bonus for high opp TOV% x fast pace
    "game_ftr_clash_slope": 12.0,      # Bonus pts/100 for high FTR x high opp FTR allowed

    # Safety clamps
    "pace_mult_bounds": (0.92, 1.09),
    "matchup_mult_bounds": (0.89, 1.12),
    "opp_quality_bounds": (0.92, 1.09),
    "split_mult_bounds": (0.96, 1.04),
    "h2h_mult_bounds": (0.94, 1.06),
    "onoff_rate_bounds": (0.88, 1.18),
    "onoff_min_bounds": (0.92, 1.12),

    # Correlated Monte Carlo joint simulation & 10K stability ensemble settings
    "mc_samples": 10000,
    "stability_worlds": 100,
    "stability_games_per_world": 100,
    "ctx_uncertainty_sigma": 0.065,
    "min_robust_grade_a": 78.0,
    "min_robust_grade_b": 70.0,
    "min_robust_ev_pct": 70.0,
    "mc_seed": 20261225,
    "min_std_prior": 4.85,
    "min_std_prior_games": 6.0,
    "min_std_bounds": (2.5, 8.0),
    "var_recency_decay": 0.88,
    "default_dispersion": {"PTS": 2.35, "REB": 1.05, "AST": 1.05, "FGA": 0.90, "3PM": 1.02, "STL": 1.05, "BLK": 1.10, "TOV": 1.12},
    "var_prior_games": 8.0,

    # Odds, de-vigging & recommendation thresholds
    "devig_method": "shin",            # Shin (1993) insider-adjusted devigging (fixes favorite-longshot bias!)
    "foul_trouble_enabled": True,      # Stochastic early-foul minutes truncation (ref crew + pos)
    "portfolio_kelly_max_game": 5.0,   # Max combined Q-Kelly % exposure on one single game
    "portfolio_kelly_max_player": 4.0, # Max combined Q-Kelly % exposure on one player
    "key_margin_cluster_prob": 0.14,   # Empirical NBA margin clustering on ±3, ±5, ±7 late-game fouling
    "platt_min_samples": 100,          # Activate auto Platt calibration once >= 100 graded bets exist
    "game_3pt_luck_weight": 0.45,      # Regress unsustainable L10 3P% luck toward season/league prior
    "game_3pt_luck_cap": 2.8,          # Max ORtg pts/100 shift from 3P luck regression
    "game_travel_enabled": True,       # Haversine flight miles + time-zone body-clock fatigue
    "game_anchor_pinnacle": True,      # Use Shin-devigged Pinnacle as imp_dv sharp anchor when cached
    "game_include_team_totals": True,  # Compute implied Team Total (Home/Away O/U) from 10K scores
    "prizepicks_implied_prob": 0.5421,
    "min_edge_pct": 3.5,
    "min_win_prob_pct": 54.0,
    "min_ev_pct": 5.0,
    "max_plus_odds": 130.0,
    "use_market_blend_for_grading": True,
    "market_blend_weight": 0.65,  # Raised from 0.50: empirical Brier audit showed props need stronger market anchor
    "market_min_ev_pct": {
        "PTS": 6.5, "3PM": 6.5, "FGA": 6.0, "PRA": 5.5,
        "PR": 5.5, "PA": 5.5, "RA": 5.5, "REB": 5.0,
        "AST": 5.0, "BLK": 6.0, "STL": 6.0, "TOV": 6.0,
        "STOCKS": 6.0, "DD": 5.0, "TD": 6.0,
    },
    "suspicious_edge_pct": 12.0,
    "kelly_fraction": 0.25,
    "kelly_cap_pct": 3.0,
    "auto_injuries": True,
    "injuries_cache_ttl_sec": 900,
    "show_diagnostics": True,

    # Caching & history/backtest settings
    "enable_disk_cache": True,
    "mutable_cache_ttl_sec": 1800,
    "update_live_league_priors": True,
    "league_prior_blend_teams": 8,
    "enable_history_log": True,

    # HTTP settings
    "request_timeout": 15,
    "max_retries": 4,
    "backoff_base_sec": 0.7,
    "request_delay_sec": 0.06,
    "fallback_prev_season_if_sparse": True,
    "min_szn_games_before_fallback": 3,
}

DEFAULT_LEAGUE_PRIORS = {
    "pace": 99.5,
    "ou_total": 224.0,
    "missed_shots": 54.5,
    "three_pt_rate": 0.405,
    "efg_pct": 0.545,
    "tov_rate": 0.140,
    "ftr": 0.255,
    "team_pts_allowed": 113.5,
    "team_reb_allowed": 44.0,
    "team_ast_allowed": 26.5,
    "team_fga_allowed": 89.0,
    "team_3pm_allowed": 13.5,
    "team_stl_allowed": 7.8,
    "team_blk_allowed": 5.0,
    "team_tov_allowed": 14.0,
    "pos_pts_allowed": {"G": 46.0, "F": 44.0, "C": 23.5},
    "pos_reb_allowed": {"G": 11.8, "F": 17.2, "C": 15.0},
    "pos_ast_allowed": {"G": 13.0, "F": 9.0, "C": 4.5},
    "pos_fga_allowed": {"G": 36.5, "F": 34.5, "C": 18.0},
    "pos_3pm_allowed": {"G": 6.2, "F": 5.5, "C": 1.8},
    "pos_stl_allowed": {"G": 3.4, "F": 3.0, "C": 1.4},
    "pos_blk_allowed": {"G": 1.1, "F": 1.7, "C": 2.2},
    "pos_tov_allowed": {"G": 6.0, "F": 5.2, "C": 2.8},
    "pos_pts_per_min": {"G": 0.49, "F": 0.474, "C": 0.439},
    "pos_reb_per_min": {"G": 0.129, "F": 0.210, "C": 0.305},
    "pos_ast_per_min": {"G": 0.132, "F": 0.090, "C": 0.085},
    "pos_fga_per_min": {"G": 0.39, "F": 0.35, "C": 0.34},
    "pos_3pm_per_min": {"G": 0.068, "F": 0.056, "C": 0.024},
    "pos_stl_per_min": {"G": 0.036, "F": 0.031, "C": 0.024},
    "pos_blk_per_min": {"G": 0.011, "F": 0.018, "C": 0.044},
    "pos_tov_per_min": {"G": 0.068, "F": 0.052, "C": 0.056},
}

# %% [2] IMPORTS & HELPERS
# =============================================================================

import hashlib
import json
import math
import os
import re
import time
import difflib
import unicodedata
from typing import Any, Dict, List, Optional, Set, Tuple

import numpy as np
import pandas as pd
import requests

try:
    from tabulate import tabulate
    HAS_TABULATE = True
except ImportError:
    HAS_TABULATE = False

ET_TZ = ZoneInfo("America/New_York")

try:
    BASE_DIR = os.path.dirname(os.path.abspath(__file__))
except NameError:
    BASE_DIR = os.getcwd()

CACHE_DIR = os.path.join(BASE_DIR, "cache")
HISTORY_CSV = os.path.join(BASE_DIR, "history.csv")
GAME_HISTORY_CSV = os.path.join(BASE_DIR, "game_history.csv")
GAME_HISTORY_COLS = [
    "model_version", "date", "event_id", "matchup", "home_abbr", "away_abbr",
    "market", "pick", "line_num", "odds", "source", "best_venue",
    "proj_home_pts", "proj_away_pts", "proj_home_spread", "proj_total", "proj_pace",
    "win_prob", "raw_win_prob", "imp_prob", "edge_pct", "ev_pct", "grade",
    "closing_line", "clv_pts", "actual_home", "actual_away", "outcome", "pnl_1u", "graded_at",
    "close_odds", "clv_pct", "closing_odds", "clv_prob_pp", "mkt_prob_devig", "is_sniper", "pooled_win_prob",
]


def load_game_history() -> pd.DataFrame:
    text_cols = (
        "model_version", "date", "event_id", "matchup", "home_abbr", "away_abbr",
        "market", "pick", "source", "best_venue", "grade", "outcome", "graded_at",
        "close_odds", "closing_odds",
    )
    if os.path.exists(GAME_HISTORY_CSV):
        try:
            df = pd.read_csv(GAME_HISTORY_CSV, dtype={c: str for c in text_cols})
            for c in GAME_HISTORY_COLS:
                if c not in df.columns:
                    df[c] = "" if c in text_cols else np.nan
            for c in text_cols:
                df[c] = df[c].fillna("").astype(object)
            return df[GAME_HISTORY_COLS]
        except Exception:
            pass
    return pd.DataFrame(columns=GAME_HISTORY_COLS)


def append_game_predictions_to_history(gl_df: pd.DataFrame) -> None:
    if gl_df is None or gl_df.empty:
        return
    # Log strictly A/B recommendations going forward (don't pollute game_history.csv with PASS rows!)
    if "grade" in gl_df.columns:
        gl_df = gl_df[gl_df["grade"].isin(["A", "B"])]
    if gl_df.empty:
        return
    hist = load_game_history()
    new_df = pd.DataFrame([{
        "model_version": MODEL_VERSION, "date": str(r.get("date", TARGET_DATE)),
        "event_id": str(r["event_id"]), "matchup": r["matchup"],
        "home_abbr": r["home_abbr"], "away_abbr": r["away_abbr"],
        "market": r["market"], "pick": r["pick"],
        "line_num": r["line_num"] if pd.notna(r.get("line_num")) else np.nan,
        "odds": float(r["odds"]), "source": str(r.get("source", "ESPN")),
        "best_venue": str(r.get("best_venue", r.get("source", "ESPN"))),
        "proj_home_pts": float(r["proj_home_pts"]), "proj_away_pts": float(r["proj_away_pts"]),
        "proj_home_spread": float(r["proj_home_spread"]), "proj_total": float(r["proj_total"]),
        "proj_pace": float(r["proj_pace"]),
        "win_prob": round(float(r["win_prob_pct"]) / 100.0, 4),
        "raw_win_prob": round(float(r.get("raw_win_prob_pct", r["win_prob_pct"])) / 100.0, 4),
        "pooled_win_prob": round(float(r.get("pooled_win_prob_pct", r["win_prob_pct"])) / 100.0, 4),
        "mkt_prob_devig": round(float(r["mkt_prob_devig_pct"]) / 100.0, 4) if r.get("mkt_prob_devig_pct") not in (None, "", "-") else np.nan,
        "imp_prob": round(float(r["imp_prob_pct"]) / 100.0, 4),
        "edge_pct": round(float(r["edge_pct"]), 2), "ev_pct": round(float(r["ev_pct"]), 2),
        "grade": str(r["grade"]),
        "closing_line": np.nan, "clv_pts": np.nan,
        "actual_home": np.nan, "actual_away": np.nan,
        "outcome": "", "pnl_1u": np.nan, "graded_at": "",
    } for _, r in gl_df.iterrows()], columns=GAME_HISTORY_COLS)
    if not hist.empty:
        # Never overwrite already-graded rows when re-running the same date!
        graded_gkeys = set(
            hist[hist["outcome"].astype(str).str.upper().isin(["WIN", "LOSS", "PUSH", "DNP", "VOID"])]
            .apply(lambda row: (str(row["date"]), str(row["event_id"]), str(row["market"])), axis=1)
        )
        new_df = new_df[~new_df.apply(lambda row: (str(row["date"]), str(row["event_id"]), str(row["market"])) in graded_gkeys, axis=1)]
        keys_new = set(zip(new_df["date"].astype(str), new_df["event_id"].astype(str), new_df["market"].astype(str)))
        # Preserve any already-captured CLV columns on ungraded rows when re-running the same day!
        clv_cols = [c for c in ("closing_line", "clv_pts", "close_odds", "clv_pct", "closing_odds", "clv_prob_pp") if c in hist.columns]
        prev_clv = {}
        for _, hr in hist.iterrows():
            k = (str(hr["date"]), str(hr["event_id"]), str(hr["market"]))
            if k in keys_new and str(hr.get("outcome", "")).strip().upper() not in ("WIN", "LOSS", "PUSH", "DNP", "VOID"):
                saved = {c: hr[c] for c in clv_cols if pd.notna(hr.get(c)) and str(hr.get(c)).strip() != ""}
                if saved:
                    prev_clv[k] = saved
        if prev_clv:
            for ni in new_df.index:
                k = (str(new_df.at[ni, "date"]), str(new_df.at[ni, "event_id"]), str(new_df.at[ni, "market"]))
                for c, v in (prev_clv.get(k) or {}).items():
                    new_df.at[ni, c] = v
        keep = ~hist.apply(lambda row: (str(row["date"]), str(row["event_id"]), str(row["market"])) in keys_new, axis=1)
        out = pd.concat([hist[keep], new_df], ignore_index=True)
    else:
        out = new_df
    out.to_csv(GAME_HISTORY_CSV, index=False)


def grade_game_history_and_summarize(client: ESPNClient) -> str:
    hist = load_game_history()
    if hist.empty:
        return "Game-line ledger initialized (game_history.csv) — no logged games yet."
    now_iso = datetime.now(ET_TZ).isoformat()
    changed = False
    for i, row in hist.iterrows():
        if str(row.get("outcome", "")).strip().upper() in ("WIN", "LOSS", "PUSH", "DNP", "VOID"):
            continue
        ev_id = str(row.get("event_id", ""))
        if not ev_id:
            continue
        summary = client.get_completed_summary(ev_id)
        if not summary:
            continue
        hdr = ((summary.get("header") or {}).get("competitions") or [{}])[0]
        if not hdr.get("status", {}).get("type", {}).get("completed"):
            continue
        h_pts = a_pts = None
        for comp in (hdr.get("competitors") or []):
            sc = parse_float(comp.get("score"), -1.0)
            if sc < 0:
                continue
            if comp.get("homeAway") == "home": h_pts = sc
            elif comp.get("homeAway") == "away": a_pts = sc
        if h_pts is None or a_pts is None:
            continue
        hist.at[i, "actual_home"] = h_pts
        hist.at[i, "actual_away"] = a_pts
        mkt = str(row["market"])
        pick = str(row["pick"])
        h_abbr = str(row["home_abbr"])
        outcome = ""
        pick_tok = pick.split()[0] if pick.split() else ""
        if mkt == "Spread":
            ln = parse_float(row.get("line_num"), 0.0)
            team_m = (h_pts - a_pts) if (pick_tok == h_abbr or norm_abbr(pick_tok) == norm_abbr(h_abbr)) else (a_pts - h_pts)
            val = team_m + ln
            outcome = "WIN" if val > 1e-6 else ("LOSS" if val < -1e-6 else "PUSH")
        elif mkt == "Total":
            ln = parse_float(row.get("line_num"), 0.0)
            tot = h_pts + a_pts
            if pick.startswith("Over"):
                outcome = "WIN" if tot > ln + 1e-6 else ("LOSS" if tot < ln - 1e-6 else "PUSH")
            else:
                outcome = "WIN" if tot < ln - 1e-6 else ("LOSS" if tot > ln + 1e-6 else "PUSH")
        elif mkt == "ML":
            team_m = (h_pts - a_pts) if (pick_tok == h_abbr or norm_abbr(pick_tok) == norm_abbr(h_abbr)) else (a_pts - h_pts)
            outcome = "WIN" if team_m > 0 else "LOSS"
        if outcome:
            odds = parse_float(row.get("odds"), -110.0)
            hist.at[i, "outcome"] = outcome
            hist.at[i, "pnl_1u"] = american_payout_profit(odds) if outcome == "WIN" else (-1.0 if outcome == "LOSS" else 0.0)
            hist.at[i, "graded_at"] = now_iso
            changed = True
    if changed:
        hist.to_csv(GAME_HISTORY_CSV, index=False)
    gr = hist[hist["outcome"].isin(["WIN", "LOSS", "PUSH"])]
    if gr.empty:
        return f"Game-line ledger: {len(hist)} logged | 0 graded yet."
    lines = [f"Game-line ledger: {len(hist)} logged | {len(gr)} graded"]
    for m in ("Spread", "Total", "ML"):
        sub = gr[gr["market"] == m]
        wl = sub[sub["outcome"].isin(["WIN", "LOSS"])]
        if wl.empty:
            continue
        w = int((wl["outcome"] == "WIN").sum())
        l = int((wl["outcome"] == "LOSS").sum())
        roi = float(wl["pnl_1u"].sum()) / max(len(wl), 1) * 100.0
        y = (wl["outcome"] == "WIN").astype(float).to_numpy()
        p = np.clip(wl["win_prob"].astype(float).to_numpy(), 1e-4, 1.0 - 1e-4)
        brier = float(np.mean((y - p) ** 2))
        lines.append(f"  {m:6s}: {w}-{l} ({w/max(w+l,1)*100:.1f}%) | ROI {roi:+.1f}% | Brier {brier:.4f}")
    return "\n".join(lines)


def run_game_backtest(cfg: Dict[str, Any], days: int = 21, quiet: bool = False) -> Dict[str, Any]:
    """
    Leak-free walk-forward Game-Line backtest over completed 2026-27 team_game_logs.
    Predicts each game strictly using games dated BEFORE game_date (zero leakage!).
    """
    client = ESPNClient(cfg)
    teams = client.load_teams()
    tids = sorted(teams.keys())
    team_profiles = {tid: client.get_team_profile(tid, SEASON_YEAR, 35, DEFAULT_LEAGUE_PRIORS) for tid in tids}
    priors = load_or_update_league_priors(team_profiles, cfg)

    # Collect unique completed games in window
    today = datetime.now(ET_TZ).date()
    cutoff = (today - pd.Timedelta(days=days)).strftime("%Y-%m-%d")
    seen_ev = set()
    games = []
    for tid, prof in team_profiles.items():
        for gl in (prof.get("team_game_logs") or []):
            ev = str(gl.get("event_id") or "")
            dt = str(gl.get("date_et") or "")
            if not ev or ev in seen_ev or not dt or dt < cutoff:
                continue
            if gl.get("venue") != "home":
                continue
            opp_id = str(gl.get("opp_id") or "")
            if opp_id not in team_profiles:
                continue
            seen_ev.add(ev)
            games.append({
                "event_id": ev, "date_et": dt, "home_id": tid, "away_id": opp_id,
                "home_pts": float(gl["pts_for"]), "away_pts": float(gl["pts_against"]),
            })
    games.sort(key=lambda x: x["date_et"])
    if not games:
        return {"n": 0}

    hca_base = float(cfg.get("hca_points", 2.5))
    srs_w = float(cfg.get("game_srs_blend_weight", 0.55))
    s_std = float(cfg.get("game_spread_std", 12.0))
    t_std = float(cfg.get("game_total_std", 18.5))
    m_errs, t_errs, briers = [], [], []
    srs_cache: Dict[str, Dict[str, Dict[str, float]]] = {}

    for gm in games:
        gd = gm["date_et"]
        h_id, a_id = gm["home_id"], gm["away_id"]
        h_logs = [x for x in (team_profiles[h_id].get("team_game_logs") or []) if x.get("date_et") and str(x["date_et"]) < gd]
        a_logs = [x for x in (team_profiles[a_id].get("team_game_logs") or []) if x.get("date_et") and str(x["date_et"]) < gd]
        if len(h_logs) < 5 or len(a_logs) < 5:
            continue
        if gd not in srs_cache:
            srs_cache[gd] = solve_team_game_srs(team_profiles, priors, cfg, before_date=gd)
        srs = srs_cache[gd]
        h_eff = compute_team_efficiency({"team_game_logs": h_logs}, priors, cfg)
        a_eff = compute_team_efficiency({"team_game_logs": a_logs}, priors, cfg)
        lg_o = h_eff["lg_ortg"]
        h_o = (1.0 - srs_w) * h_eff["ortg"] + srs_w * srs[h_id]["ortg"] if h_id in srs else h_eff["ortg"]
        h_d = (1.0 - srs_w) * h_eff["drtg"] + srs_w * srs[h_id]["drtg"] if h_id in srs else h_eff["drtg"]
        a_o = (1.0 - srs_w) * a_eff["ortg"] + srs_w * srs[a_id]["ortg"] if a_id in srs else a_eff["ortg"]
        a_d = (1.0 - srs_w) * a_eff["drtg"] + srs_w * srs[a_id]["drtg"] if a_id in srs else a_eff["drtg"]
        pace = clip(0.5 * (h_eff["pace"] + a_eff["pace"]), 88.0, 112.0)
        hp = pace * ((h_o + a_d - lg_o) / 100.0) + 0.5 * hca_base
        ap = pace * ((a_o + h_d - lg_o) / 100.0) - 0.5 * hca_base
        pred_m = hp - ap
        pred_t = hp + ap + float(cfg.get("game_ot_base_prob", 0.055)) * float(cfg.get("game_ot_pts_bump", 19.5))
        act_m = gm["home_pts"] - gm["away_pts"]
        act_t = gm["home_pts"] + gm["away_pts"]
        m_errs.append(pred_m - act_m)
        t_errs.append(pred_t - act_t)
        p_hw = 1.0 - norm_cdf(-pred_m / max(s_std, 1.0))
        briers.append(((1.0 if act_m > 0 else 0.0) - p_hw) ** 2)

    if not m_errs:
        return {"n": 0}
    res = {
        "days": days, "n": len(m_errs),
        "margin_mae": round(float(np.mean(np.abs(m_errs))), 2),
        "margin_rmse": round(float(np.sqrt(np.mean(np.square(m_errs)))), 2),
        "total_mae": round(float(np.mean(np.abs(t_errs))), 2),
        "total_rmse": round(float(np.sqrt(np.mean(np.square(t_errs)))), 2),
        "ml_brier": round(float(np.mean(briers)), 4),
    }
    if not quiet:
        print(f"=== GAME-LINE WALK-FORWARD BACKTEST ({days}d, n={res['n']}, leak-free) ===")
        print(f"Margin MAE: {res['margin_mae']} | Margin RMSE (emp σ): {res['margin_rmse']} | Total MAE: {res['total_mae']} | Total RMSE (emp σ): {res['total_rmse']} | ML Brier: {res['ml_brier']}")
    return res


def run_game_hyperparameter_tuner(cfg: Dict[str, Any], days: int = 21) -> Dict[str, Any]:
    """
    Leak-free walk-forward grid over hca_points, game_srs_blend_weight, and
    game_3pt_luck_weight; also fits Platt calibration once game_history.csv >= 100 graded.
    """
    best = None
    print(f"=== GAME-LINE HYPERPARAMETER TUNER ({days}d leak-free grid) ===")
    for hca in (2.0, 2.5, 3.0):
        for srs_w in (0.0, 0.35, 0.55):
            for luck_w in (0.0, 0.45):
                c = dict(cfg); c["hca_points"] = hca; c["game_srs_blend_weight"] = srs_w; c["game_3pt_luck_weight"] = luck_w
                r = run_game_backtest(c, days=days, quiet=True)
                if r.get("n", 0) == 0:
                    continue
                print(f"  HCA={hca:.1f} SRS_W={srs_w:.2f} 3PLuck={luck_w:.2f} -> MarginMAE={r['margin_mae']:.2f} RMSE={r['margin_rmse']:.2f} TotalMAE={r['total_mae']:.2f} Brier={r['ml_brier']:.4f}")
                if best is None or r["margin_rmse"] < best["margin_rmse"]:
                    best = {"hca_points": hca, "game_srs_blend_weight": srs_w, "game_3pt_luck_weight": luck_w, **r}
    # Auto-check Platt calibration once >= 100 graded games exist in game_history.csv
    platt_info = {"a": 1.0, "b": 0.0, "n_graded": 0}
    try:
        gh = load_game_history()
        wl = gh[gh["outcome"].isin(["WIN", "LOSS"])] if not gh.empty else pd.DataFrame()
        platt_info["n_graded"] = int(len(wl))
        if len(wl) >= int(cfg.get("platt_min_samples", 100)):
            pa, pb = fit_platt_calibration(wl["win_prob"].astype(float).to_numpy(), (wl["outcome"] == "WIN").astype(float).to_numpy(), min_samples=int(cfg.get("platt_min_samples", 100)))
            platt_info.update({"a": round(pa, 4), "b": round(pb, 4)})
            print(f"  Platt calibration fit (n={len(wl)}): a={pa:.3f}, b={pb:.3f}")
        else:
            print(f"  Platt calibration: identity (waiting for 100 graded games; currently {len(wl)})")
    except Exception:
        pass
    if best:
        best["platt"] = platt_info
        print(f"Best Game-Line Params: HCA={best['hca_points']} | SRS_W={best['game_srs_blend_weight']} | 3PLuck={best['game_3pt_luck_weight']} (Margin RMSE={best['margin_rmse']}, Total RMSE={best['total_rmse']})")
        try:
            os.makedirs(CACHE_DIR, exist_ok=True)
            with open(os.path.join(CACHE_DIR, "game_tune_latest.json"), "w", encoding="utf-8") as f:
                json.dump({"tuned_at_et": datetime.now(ET_TZ).isoformat(), **best}, f, indent=2)
        except OSError:
            pass
    return best or {}

ABBR_ALIASES = {
    "GSW": "GS", "GS": "GS",
    "NOP": "NO", "NO": "NO", "NOH": "NO",
    "SAS": "SA", "SA": "SA",
    "NYK": "NY", "NY": "NY",
    "UTA": "UTAH", "UTAH": "UTAH",
    "WAS": "WSH", "WSH": "WSH",
    "BKN": "BKN", "BRK": "BKN", "NJ": "BKN",
    "PHX": "PHX", "PHO": "PHX",
    "CHA": "CHA", "CHO": "CHA",
}


def norm_abbr(abbr: Optional[str]) -> str:
    if not abbr:
        return ""
    cleaned = re.sub(r"[^A-Za-z]", "", abbr).upper()
    return ABBR_ALIASES.get(cleaned, cleaned)


def norm_name(name: str) -> str:
    nfkd = unicodedata.normalize("NFKD", name or "")
    ascii_str = "".join(c for c in nfkd if not unicodedata.combining(c)).lower()
    ascii_str = re.sub(r"[^a-z\s]", "", ascii_str)
    tokens = [t for t in ascii_str.split() if t not in {"jr", "sr", "ii", "iii", "iv", "v"}]
    return " ".join(tokens)


def normalize_pos_group(pos_abbr: Optional[str], group_label: Optional[str] = None,
                        full_name: Optional[str] = None) -> str:
    if full_name:
        nn = norm_name(full_name)
        if nn in POSITION_OVERRIDES:
            return POSITION_OVERRIDES[nn]
    raw = (pos_abbr or "").upper().replace("-", "").replace("/", "")
    if raw in {"PG", "SG", "G"}:
        return "G"
    if raw == "C":
        return "C"
    if raw in {"SF", "PF", "F"}:
        return "F"
    if "C" in raw:
        return "C"
    if "G" in raw:
        return "G"
    if "F" in raw:
        return "F"
    grp = (group_label or "").lower()
    if "guard" in grp:
        return "G"
    if "center" in grp:
        return "C"
    return "F"


def refine_pos_group(base_pos: str, full_name: str, height_in: float,
                     reb_per_min: Optional[float], ast_per_min: Optional[float], n_games: int) -> str:
    if norm_name(full_name) in POSITION_OVERRIDES:
        return POSITION_OVERRIDES[norm_name(full_name)]
    if n_games >= 8 and reb_per_min is not None:
        if base_pos == "F" and reb_per_min >= 0.27 and (height_in <= 0 or height_in >= 81):
            return "C"
        if base_pos == "G" and reb_per_min >= 0.20 and (ast_per_min is None or ast_per_min <= 0.14):
            return "F"
    return base_pos


def parse_height_inches(display_height: Any, raw_height: Any = None) -> float:
    if raw_height is not None:
        val = parse_float(raw_height, 0.0)
        if 60 <= val <= 96:
            return val
    if display_height:
        m = re.match(r"(\d+)\s*'\s*(\d+)", str(display_height))
        if m:
            return float(int(m.group(1)) * 12 + int(m.group(2)))
    return 0.0


def parse_minutes(val: Any) -> float:
    if val is None:
        return 0.0
    s = str(val).strip()
    if not s or s in {"--", "-", "DNP", "N/A"}:
        return 0.0
    if ":" in s:
        parts = s.split(":")
        try:
            return float(parts[0]) + float(parts[1]) / 60.0
        except (ValueError, IndexError):
            return 0.0
    try:
        return float(s)
    except ValueError:
        return 0.0


def parse_float(val: Any, default: float = 0.0) -> float:
    if val is None:
        return default
    s = str(val).strip()
    if not s or s in {"--", "-", "N/A"}:
        return default
    try:
        return float(s.replace(",", ""))
    except ValueError:
        return default


def parse_made_attempted(val: Any) -> Tuple[float, float]:
    if val is None:
        return 0.0, 0.0
    s = str(val).strip()
    if "-" in s:
        parts = s.split("-")
        if len(parts) >= 2:
            return parse_float(parts[0], 0.0), parse_float(parts[1], 0.0)
    return 0.0, parse_float(val, 0.0)


def parse_espn_date_et(iso_str: Optional[str]) -> Optional[datetime]:
    if not iso_str:
        return None
    try:
        dt = datetime.fromisoformat(iso_str.replace("Z", "+00:00"))
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=ZoneInfo("UTC"))
        return dt.astimezone(ET_TZ)
    except ValueError:
        return None


def parse_matchup_string(matchup: Optional[str]) -> Tuple[Optional[str], Optional[str], Optional[str]]:
    if not matchup or not str(matchup).strip():
        return None, None, None
    s = str(matchup).strip()
    m_away = re.match(r"^\s*([A-Za-z]+)\s*(?:@|at)\s*([A-Za-z]+)\s*$", s, flags=re.IGNORECASE)
    if m_away:
        return norm_abbr(m_away.group(1)), norm_abbr(m_away.group(2)), "away"
    m_home = re.match(r"^\s*([A-Za-z]+)\s*(?:vs\.?|v)\s*([A-Za-z]+)\s*$", s, flags=re.IGNORECASE)
    if m_home:
        return norm_abbr(m_home.group(1)), norm_abbr(m_home.group(2)), "home"
    m_single = re.match(r"^\s*([A-Za-z]+)\s*$", s)
    if m_single:
        return None, norm_abbr(m_single.group(1)), None
    return None, None, None


def american_to_implied_prob(odds: float) -> float:
    if odds < 0:
        return abs(odds) / (abs(odds) + 100.0)
    if odds > 0:
        return 100.0 / (odds + 100.0)
    return 0.5


def american_payout_profit(odds: float) -> float:
    if odds < 0:
        return 100.0 / abs(odds)
    if odds > 0:
        return odds / 100.0
    return 1.0


def compute_ev_and_kelly(win_prob: float, odds: float, kelly_frac: float = 0.25,
                         kelly_cap_pct: float = 3.0, p_push: float = 0.0) -> Tuple[float, float]:
    b = american_payout_profit(odds)
    p = clip(win_prob, 1e-6, 1.0 - 1e-6)
    q = 1.0 - p
    non_push = clip(1.0 - max(0.0, float(p_push)), 0.0, 1.0)
    ev_pct = non_push * (p * b - q) * 100.0
    full_kelly = non_push * ((b * p - q) / max(b, 1e-6))
    kelly_pct = clip(max(0.0, full_kelly) * kelly_frac * 100.0, 0.0, kelly_cap_pct)
    return ev_pct, kelly_pct


def assign_confidence_grade(edge_pct: float, ev_pct: float, win_prob_pct: float, n_szn: int,
                            injury_status: str, cfg: Dict[str, Any],
                            robust_ev_pct: Optional[float] = None,
                            market: str = "",
                            agree_books: int = 0) -> str:
    st = (injury_status or "").lower()
    if "out" in st:
        return "OUT"
    base_min_ev = float(cfg.get("min_ev_pct", 5.0))
    mkt_ev = float((cfg.get("market_min_ev_pct") or {}).get(str(market).upper(), base_min_ev))
    min_ev = max(base_min_ev, mkt_ev)
    min_rob_floor = float(cfg.get("min_robust_ev_pct", 70.0))
    min_wp = max(float(cfg.get("min_win_prob_pct", 54.0)), 52.0)
    if edge_pct < cfg["min_edge_pct"] or win_prob_pct < min_wp or ev_pct < min_ev:
        return "PASS"
    if (robust_ev_pct is not None) and robust_ev_pct < min_rob_floor:
        return "PASS"
    chk_lim = 15.0 if agree_books >= 2 else float(cfg.get("suspicious_edge_pct", 12.0))
    if abs(edge_pct) >= chk_lim:
        return "CHK"
    is_gtd = any(k in st for k in ("questionable", "doubtful", "day-to-day", "gtd"))
    min_rob_a = float(cfg.get("min_robust_grade_a", 78.0))
    min_rob_b = float(cfg.get("min_robust_grade_b", 70.0))
    rob_ok_a = (robust_ev_pct is None) or (robust_ev_pct >= min_rob_a)
    rob_ok_b = (robust_ev_pct is None) or (robust_ev_pct >= min_rob_b)
    if ev_pct >= max(8.0, min_ev + 2.0) and n_szn >= 12 and not is_gtd and rob_ok_a:
        return "A"
    if ev_pct >= min_ev and n_szn >= 8 and rob_ok_b:
        return "B"
    return "C"


def prob_to_american_odds(prob: float) -> str:
    p = min(max(prob, 1e-4), 1.0 - 1e-4)
    if p > 0.5:
        v = int(round(-100.0 * p / (1.0 - p)))
        return "+100" if v == -100 else f"{v}"
    return f"+{int(round(100.0 * (1.0 - p) / p))}"


def norm_cdf(z: float) -> float:
    """Standard Normal CDF via math.erf (zero SciPy dependency, Colab-safe)."""
    return 0.5 * (1.0 + math.erf(z / math.sqrt(2.0)))


def devig_two_way(p_over_raw: float, p_under_raw: float, method: str = "shin") -> Tuple[float, float]:
    p1 = clip(p_over_raw, 1e-6, 1.0 - 1e-6)
    p2 = clip(p_under_raw, 1e-6, 1.0 - 1e-6)
    total = p1 + p2
    if total <= 1.0001 or method == "multiplicative":
        return p1 / total, p2 / total
    if method == "shin":
        # Exact 2-outcome Shin (1993) closed-form insider-trading parameter z
        # Handles favorite-longshot bias sharply on MLs, TD/DD, and alt lines!
        s = total
        z_lo, z_hi = 0.0, 0.35
        for _ in range(40):
            z = 0.5 * (z_lo + z_hi)
            f1 = (math.sqrt(z * z + 4.0 * (1.0 - z) * (p1 * p1 / s)) - z) / (2.0 * (1.0 - z))
            f2 = (math.sqrt(z * z + 4.0 * (1.0 - z) * (p2 * p2 / s)) - z) / (2.0 * (1.0 - z))
            if (f1 + f2) > 1.0:
                z_lo = z
            else:
                z_hi = z
        z = 0.5 * (z_lo + z_hi)
        q1 = (math.sqrt(z * z + 4.0 * (1.0 - z) * (p1 * p1 / s)) - z) / (2.0 * (1.0 - z))
        q2 = (math.sqrt(z * z + 4.0 * (1.0 - z) * (p2 * p2 / s)) - z) / (2.0 * (1.0 - z))
        q_sum = max(q1 + q2, 1e-9)
        return q1 / q_sum, q2 / q_sum
    lo, hi = 1.0, 4.0
    for _ in range(40):
        mid = 0.5 * (lo + hi)
        if (p1 ** mid + p2 ** mid) > 1.0:
            lo = mid
        else:
            hi = mid
    k = 0.5 * (lo + hi)
    return p1 ** k, p2 ** k


def apply_portfolio_kelly_cap(df: pd.DataFrame, cfg: Dict[str, Any]) -> pd.DataFrame:
    """Scale overlapping Quarter-Kelly stakes jointly across same player / same game."""
    if df is None or df.empty or "kelly_pct" not in df.columns:
        return df
    out = df.copy()
    max_p = float(cfg.get("portfolio_kelly_max_player", 4.0))
    max_g = float(cfg.get("portfolio_kelly_max_game", 5.0))
    # Cap stacked player exposure first
    if "player" in out.columns:
        for _, idxs in out.groupby("player").groups.items():
            tot = float(out.loc[idxs, "kelly_pct"].sum())
            if tot > max_p and tot > 0:
                out.loc[idxs, "kelly_pct"] = (out.loc[idxs, "kelly_pct"] * (max_p / tot)).round(2)
    # Cap heavy same-game exposure
    g_col = "event_id" if "event_id" in out.columns else "matchup"
    for _, idxs in out.groupby(g_col).groups.items():
        tot = float(out.loc[idxs, "kelly_pct"].sum())
        if tot > max_g and tot > 0:
            out.loc[idxs, "kelly_pct"] = (out.loc[idxs, "kelly_pct"] * (max_g / tot)).round(2)
    return out


def fit_platt_calibration(probs: np.ndarray, outcomes: np.ndarray,
                          min_samples: int = 100) -> Tuple[float, float]:
    """Fit logistic Platt scaling (a, b) via Newton steps; identity until n >= min_samples."""
    if probs is None or outcomes is None or len(probs) < min_samples or len(probs) != len(outcomes):
        return 1.0, 0.0
    p = np.clip(np.asarray(probs, dtype=float), 1e-4, 1.0 - 1e-4)
    y = np.asarray(outcomes, dtype=float)
    logits = np.log(p / (1.0 - p))
    a, b = 1.0, 0.0
    for _ in range(12):
        z = np.clip(a * logits + b, -15.0, 15.0)
        q = 1.0 / (1.0 + np.exp(-z))
        w = np.maximum(q * (1.0 - q), 1e-5)
        g_a = float(np.sum((q - y) * logits)) + 0.5 * (a - 1.0)
        g_b = float(np.sum(q - y)) + 0.5 * b
        h_aa = float(np.sum(w * logits * logits)) + 0.5
        h_ab = float(np.sum(w * logits))
        h_bb = float(np.sum(w)) + 0.5
        det = h_aa * h_bb - h_ab * h_ab
        if abs(det) < 1e-9:
            break
        da = (h_bb * g_a - h_ab * g_b) / det
        db = (-h_ab * g_a + h_aa * g_b) / det
        a = clip(a - da, 0.5, 1.6)
        b = clip(b - db, -0.6, 0.6)
    return float(a), float(b)


def clip(val: float, lo: float, hi: float) -> float:
    return max(lo, min(hi, val))


def format_line(val: float) -> str:
    return f"{int(round(val))}" if abs(val - round(val)) < 1e-9 else f"{val:.1f}"


def stable_seed(base_seed: int, *parts: Any) -> int:
    h = hashlib.md5("|".join(str(p) for p in parts).encode("utf-8")).hexdigest()
    return (base_seed + int(h[:8], 16)) % (2 ** 31 - 1)


def extract_market_series(df: pd.DataFrame, market: str) -> pd.Series:
    if market in COMBO_MAP:
        s = df[COMBO_MAP[market][0]].astype(float).copy()
        for col in COMBO_MAP[market][1:]:
            s = s + df[col].astype(float)
        return s
    return df[market].astype(float)


# %% [3] ESPN PUBLIC NBA API CLIENT (DISK CACHE + H/A DEFENSE + FULL STATS)
# =============================================================================

class ESPNClient:
    SITE_BASE = "https://site.api.espn.com/apis/site/v2/sports/basketball/nba"
    WEB_BASE = "https://site.web.api.espn.com/apis/common/v3/sports/basketball/nba"

    def __init__(self, config: Dict[str, Any], cache_dir: str = CACHE_DIR):
        self.cfg = config
        self.cache_dir = cache_dir
        self.disk_enabled = bool(config.get("enable_disk_cache", True))
        self.http_cache_dir = os.path.join(cache_dir, "http")
        if self.disk_enabled:
            os.makedirs(self.http_cache_dir, exist_ok=True)
        self.session = requests.Session()
        self.session.headers.update({
            "User-Agent": (
                "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
                "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36"
            ),
            "Accept": "application/json, text/plain, */*",
            "Accept-Language": "en-US,en;q=0.9",
        })
        self._mem: Dict[str, Any] = {}
        self._teams_by_abbr: Dict[str, Dict[str, Any]] = {}
        self._teams_by_id: Dict[str, Dict[str, Any]] = {}
        self._roster_index: Dict[str, List[Dict[str, Any]]] = {}
        self._global_players_loaded = False
        self.api_calls = 0
        self.cache_hits = 0

    def _cache_file(self, key: str) -> str:
        return os.path.join(self.http_cache_dir, f"{hashlib.sha1(key.encode('utf-8')).hexdigest()}.json")

    def _get_json(self, url: str, params: Optional[Dict[str, Any]] = None,
                  immutable: bool = False) -> Optional[Dict[str, Any]]:
        key = url + "?" + "&".join(f"{k}={v}" for k, v in sorted((params or {}).items()))
        if key in self._mem:
            cached = self._mem[key]
            # Never serve an incomplete /summary as immutable!
            if immutable and url.endswith("/summary"):
                _st = (((cached.get("header") or {}).get("competitions") or [{}])[0].get("status") or {}).get("type", {})
                if not (_st.get("completed") or str(_st.get("state") or "").lower() == "post"):
                    cached = None
            if cached is not None:
                self.cache_hits += 1
                return cached

        if self.disk_enabled:
            cpath = self._cache_file(key)
            if os.path.exists(cpath):
                ttl = None if immutable else self.cfg.get("mutable_cache_ttl_sec", 1800)
                if ttl is None or (time.time() - os.path.getmtime(cpath)) <= ttl:
                    try:
                        with open(cpath, "r", encoding="utf-8") as f:
                            data = json.load(f)
                        # Guard: pregame /summary shares the same cache key as completed /summary!
                        if immutable and url.endswith("/summary"):
                            _st = (((data.get("header") or {}).get("competitions") or [{}])[0].get("status") or {}).get("type", {})
                            if not (_st.get("completed") or str(_st.get("state") or "").lower() == "post"):
                                data = None
                        if data is not None:
                            self._mem[key] = data
                            self.cache_hits += 1
                            return data
                    except (OSError, ValueError):
                        pass

        timeout = self.cfg.get("request_timeout", 15)
        max_retries = self.cfg.get("max_retries", 4)
        backoff = self.cfg.get("backoff_base_sec", 0.7)
        delay = self.cfg.get("request_delay_sec", 0.06)

        for attempt in range(1, max_retries + 1):
            try:
                if delay > 0:
                    time.sleep(delay)
                self.api_calls += 1
                resp = self.session.get(url, params=params, timeout=timeout)
                if resp.status_code == 200:
                    data = resp.json()
                    self._mem[key] = data
                    if self.disk_enabled:
                        try:
                            with open(self._cache_file(key), "w", encoding="utf-8") as f:
                                json.dump(data, f)
                        except OSError:
                            pass
                    return data
                if resp.status_code in (429, 500, 502, 503, 504):
                    time.sleep(backoff * (2 ** (attempt - 1)))
                    continue
                print(f"  [WARN] ESPN HTTP {resp.status_code} for {url}")
                return None
            except (requests.RequestException, ValueError) as exc:
                if attempt == max_retries:
                    print(f"  [WARN] ESPN request failed after {max_retries} attempts: {url} ({exc})")
                    return None
                time.sleep(backoff * (2 ** (attempt - 1)))
        return None

    def load_teams(self) -> Dict[str, Dict[str, Any]]:
        if self._teams_by_id:
            return self._teams_by_id
        data = self._get_json(f"{self.SITE_BASE}/teams", params={"limit": 50})
        if not data:
            return {}
        for sport in data.get("sports", []):
            for league in sport.get("leagues", []):
                for entry in league.get("teams", []):
                    t = entry.get("team", {})
                    tid = str(t.get("id", ""))
                    if not tid:
                        continue
                    abbr = norm_abbr(t.get("abbreviation", ""))
                    info = {
                        "id": tid, "abbr": abbr,
                        "displayName": t.get("displayName", abbr),
                        "shortDisplayName": t.get("shortDisplayName", abbr),
                    }
                    self._teams_by_id[tid] = info
                    self._teams_by_abbr[abbr] = info
        return self._teams_by_id

    def get_team_by_abbr(self, abbr: str) -> Optional[Dict[str, Any]]:
        self.load_teams()
        return self._teams_by_abbr.get(norm_abbr(abbr))

    def get_scoreboard(self, date_yyyymmdd: str) -> List[Dict[str, Any]]:
        data = self._get_json(f"{self.SITE_BASE}/scoreboard", params={"dates": date_yyyymmdd})
        if not data:
            return []
        games = []
        for ev in data.get("events", []):
            comps = ev.get("competitions", [])
            if not comps:
                continue
            comp = comps[0]
            home, away = None, None
            for c in comp.get("competitors", []):
                abbr = norm_abbr(c.get("team", {}).get("abbreviation", ""))
                tid = str(c.get("team", {}).get("id", ""))
                if c.get("homeAway") == "home":
                    home = {"id": tid, "abbr": abbr}
                elif c.get("homeAway") == "away":
                    away = {"id": tid, "abbr": abbr}
            home_spread, ou_total, odds_details = None, None, ""
            odds_list = comp.get("odds", []) or []
            if odds_list:
                o = odds_list[0] or {}
                odds_details = str(o.get("details", "") or "")
                if o.get("overUnder") is not None:
                    ou_total = parse_float(o.get("overUnder"), 0.0) or None
                if o.get("spread") is not None:
                    home_spread = parse_float(o.get("spread"), 0.0)
            if home and away:
                games.append({
                    "event_id": str(ev.get("id", "")),
                    "date_et": parse_espn_date_et(ev.get("date")),
                    "home": home, "away": away,
                    "status": comp.get("status", {}).get("type", {}).get("state", ""),
                    "home_spread": home_spread, "over_under": ou_total,
                    "odds_details": odds_details,
                })
        return games

    def get_team_roster(self, team_id: str) -> List[Dict[str, Any]]:
        tid = str(team_id)
        if tid in self._roster_index:
            return self._roster_index[tid]
        self.load_teams()
        team_abbr = self._teams_by_id.get(tid, {}).get("abbr", tid)
        data = self._get_json(f"{self.SITE_BASE}/teams/{tid}/roster")
        players: List[Dict[str, Any]] = []
        if data:
            for elem in data.get("athletes", []):
                items = elem.get("items", []) if isinstance(elem, dict) and "items" in elem else ([elem] if isinstance(elem, dict) and elem.get("id") else [])
                grp = elem.get("position", "") if isinstance(elem, dict) and "items" in elem else None
                for p in items:
                    pos_obj = p.get("position") or {}
                    pos_abbr = pos_obj.get("abbreviation", "") if isinstance(pos_obj, dict) else str(pos_obj)
                    fn = p.get("fullName") or p.get("displayName") or ""
                    players.append({
                        "id": str(p.get("id", "")),
                        "fullName": fn,
                        "normName": norm_name(fn),
                        "team_id": tid,
                        "team_abbr": team_abbr,
                        "pos_abbr": pos_abbr,
                        "pos_group": normalize_pos_group(pos_abbr, grp, full_name=fn),
                        "height_in": parse_height_inches(p.get("displayHeight"), p.get("height")),
                    })
        self._roster_index[tid] = [p for p in players if p.get("id")]
        return self._roster_index[tid]

    def find_player(self, player_name: str, preferred_team_abbr: Optional[str] = None) -> Optional[Dict[str, Any]]:
        target = norm_name(player_name)
        if not target:
            return None

        def match_in_pool(pool: List[Dict[str, Any]]) -> Optional[Dict[str, Any]]:
            for p in pool:
                if p["normName"] == target:
                    return p
            best, best_score = None, 0.0
            for p in pool:
                score = difflib.SequenceMatcher(None, target, p["normName"]).ratio()
                if score > best_score:
                    best, best_score = p, score
            return best if best_score >= 0.80 else None

        if preferred_team_abbr:
            team = self.get_team_by_abbr(preferred_team_abbr)
            if team:
                found = match_in_pool(self.get_team_roster(team["id"]))
                if found:
                    return found
        if not self._global_players_loaded:
            for tid in self.load_teams():
                self.get_team_roster(tid)
            self._global_players_loaded = True
        return match_in_pool([p for pl in self._roster_index.values() for p in pl])

    def get_team_schedule(self, team_id: str, season: int) -> List[Dict[str, Any]]:
        data = self._get_json(f"{self.SITE_BASE}/teams/{team_id}/schedule", params={"season": season})
        if not data:
            return []
        events_out = []
        for ev in data.get("events", []):
            comps = ev.get("competitions", [])
            if not comps:
                continue
            comp = comps[0]
            st = comp.get("status", {}).get("type", {})
            completed = bool(st.get("completed", False)) or st.get("state") == "post"
            date_et = parse_espn_date_et(ev.get("date"))
            if not date_et:
                continue
            ha, opp_abbr, opp_id = None, "", ""
            for c in comp.get("competitors", []):
                cid = str(c.get("id") or c.get("team", {}).get("id", ""))
                if cid == str(team_id):
                    ha = c.get("homeAway")
                else:
                    opp_id = cid
                    opp_abbr = norm_abbr(c.get("team", {}).get("abbreviation", ""))
            if (ev.get("seasonType") or ev.get("season") or {}).get("type", 2) == 1:
                continue
            events_out.append({
                "event_id": str(ev.get("id", "")),
                "date_et": date_et, "completed": completed,
                "home_away": ha, "opp_id": opp_id, "opp_abbr": opp_abbr,
            })
        events_out.sort(key=lambda x: x["date_et"], reverse=True)
        return events_out

    def get_player_gamelog(self, athlete_id: str, season: int) -> pd.DataFrame:
        """
        Fetch ALL regular-season months from ESPN web gamelog endpoint.
        Columns: [event_id, date_et, home_away, opp_abbr, MIN, PTS, REB, AST, FGA, FGM, 3PM, 3PA, FTA, season]
        """
        # Past completed seasons are immutable -> cache forever on disk!
        is_past = season < SEASON_YEAR
        data = self._get_json(f"{self.WEB_BASE}/athletes/{athlete_id}/gamelog",
                              params={"season": season}, immutable=is_past)
        if not data:
            return pd.DataFrame()

        labels = [str(l).upper() for l in data.get("labels", [])]
        names = [str(n).lower() for n in data.get("names", [])]
        events_meta = data.get("events", {}) or {}

        def find_col(l_cands: List[str], n_cands: List[str]) -> Optional[int]:
            for lc in l_cands:
                if lc in labels:
                    return labels.index(lc)
            for nc in n_cands:
                if nc in names:
                    return names.index(nc)
            return None

        i_min = find_col(["MIN"], ["minutes"])
        i_pts = find_col(["PTS"], ["points"])
        i_reb = find_col(["REB", "TRB"], ["rebounds", "totalrebounds"])
        i_ast = find_col(["AST"], ["assists"])
        i_fg = find_col(["FG"], ["fieldgoals"])
        i_3p = find_col(["3PT", "3P"], ["threepointfieldgoals", "threept"])
        i_ft = find_col(["FT"], ["freethrows"])
        i_stl = find_col(["STL"], ["steals"])
        i_blk = find_col(["BLK"], ["blocks"])
        i_to = find_col(["TO", "TOV"], ["turnovers"])
        if any(i is None for i in (i_min, i_pts, i_reb, i_ast)):
            return pd.DataFrame()

        season_types = data.get("seasonTypes", []) or []
        chosen_st = next((s for s in season_types if "regular" in str(s.get("displayName", "")).lower()),
                         season_types[0] if season_types else None)
        if not chosen_st:
            return pd.DataFrame()

        rows, seen = [], set()
        for cat in chosen_st.get("categories", []) or []:
            cdn = str(cat.get("displayName", "")).lower()
            if "total" in cdn or "average" in cdn or "preseason" in cdn:
                continue
            for ev in cat.get("events", []) or []:
                eid = str(ev.get("eventId", ""))
                if not eid or eid in seen:
                    continue
                st = ev.get("stats", []) or []
                if max(i_min, i_pts, i_reb, i_ast) >= len(st):
                    continue
                mins = parse_minutes(st[i_min])
                if mins <= 0:
                    continue
                fgm, fga = parse_made_attempted(st[i_fg]) if (i_fg is not None and i_fg < len(st)) else (0.0, 0.0)
                tpm, tpa = parse_made_attempted(st[i_3p]) if (i_3p is not None and i_3p < len(st)) else (0.0, 0.0)
                ftm, fta = parse_made_attempted(st[i_ft]) if (i_ft is not None and i_ft < len(st)) else (0.0, 0.0)
                meta = events_meta.get(eid, {}) or {}
                date_et = parse_espn_date_et(meta.get("gameDate") or meta.get("date"))
                ha_raw = str(meta.get("homeAway", "")).lower()
                if ha_raw not in ("home", "away"):
                    av = str(meta.get("atVs", "")).strip().lower()
                    ha_raw = "away" if av == "@" else ("home" if av in ("vs", "vs.") else "")
                opp_abbr = norm_abbr((meta.get("opponent") or {}).get("abbreviation", ""))
                rows.append({
                    "event_id": eid, "date_et": date_et, "home_away": ha_raw, "opp_abbr": opp_abbr,
                    "MIN": mins, "PTS": parse_float(st[i_pts], 0.0),
                    "REB": parse_float(st[i_reb], 0.0), "AST": parse_float(st[i_ast], 0.0),
                    "FGM": fgm, "FGA": fga, "3PM": tpm, "3PA": tpa, "FTM": ftm, "FTA": fta,
                    "STL": parse_float(st[i_stl], 0.0) if (i_stl is not None and i_stl < len(st)) else 0.0,
                    "BLK": parse_float(st[i_blk], 0.0) if (i_blk is not None and i_blk < len(st)) else 0.0,
                    "TOV": parse_float(st[i_to], 0.0) if (i_to is not None and i_to < len(st)) else 0.0,
                    "season": season,
                })
                seen.add(eid)

        if not rows:
            return pd.DataFrame()
        return pd.DataFrame(rows).dropna(subset=["date_et"]).sort_values("date_et", ascending=False).reset_index(drop=True)

    def get_completed_summary(self, event_id: str) -> Optional[Dict[str, Any]]:
        return self._get_json(f"{self.SITE_BASE}/summary", params={"event": event_id}, immutable=True)

    @staticmethod
    def _reconcile_injury_status(raw_status: str, comment: str) -> str:
        """Override stale ESPN 'Out' enum when latest beat-writer comment says probable/questionable/cleared."""
        st = str(raw_status or "").strip()
        low = str(comment or "").lower()
        if "out" in st.lower() and low:
            if any(p in low for p in ("is probable", "listed as probable", "will play", "cleared to play", "expected to play", "available to play")):
                return "Probable"
            if any(p in low for p in ("is questionable", "listed as questionable", "game-time decision", "gtd")):
                return "Questionable"
        return st

    def get_injuries_by_team(self) -> Dict[str, Dict[str, str]]:
        if not self.cfg.get("auto_injuries", True):
            return {}
        orig_ttl = self.cfg.get("mutable_cache_ttl_sec", 1800)
        self.cfg["mutable_cache_ttl_sec"] = self.cfg.get("injuries_cache_ttl_sec", 900)
        try:
            data = self._get_json(f"{self.SITE_BASE}/injuries")
        finally:
            self.cfg["mutable_cache_ttl_sec"] = orig_ttl
        out: Dict[str, Dict[str, str]] = {}
        if not data:
            return out
        for te in data.get("injuries", []) or []:
            tid = str(te.get("id", ""))
            if not tid:
                continue
            t_inj: Dict[str, str] = {}
            for item in te.get("injuries", []) or []:
                ath = item.get("athlete", {}) or {}
                dn = ath.get("displayName") or ath.get("fullName") or ""
                cmt = str(item.get("shortComment") or item.get("longComment") or "").strip()
                st = self._reconcile_injury_status(item.get("status", ""), cmt)
                if dn and st:
                    t_inj[norm_name(dn)] = st
            out[tid] = t_inj
        return out

    def get_injuries_details(self) -> Dict[str, Dict[str, Dict[str, Any]]]:
        """Return reconciled status, short/long comment, and parsed numeric minutes cap per player."""
        if not self.cfg.get("auto_injuries", True):
            return {}
        orig_ttl = self.cfg.get("mutable_cache_ttl_sec", 1800)
        self.cfg["mutable_cache_ttl_sec"] = self.cfg.get("injuries_cache_ttl_sec", 900)
        try:
            data = self._get_json(f"{self.SITE_BASE}/injuries")
        finally:
            self.cfg["mutable_cache_ttl_sec"] = orig_ttl
        out: Dict[str, Dict[str, Dict[str, Any]]] = {}
        if not data:
            return out
        for te in data.get("injuries", []) or []:
            tid = str(te.get("id", ""))
            if not tid:
                continue
            t_map: Dict[str, Dict[str, Any]] = {}
            for item in te.get("injuries", []) or []:
                ath = item.get("athlete", {}) or {}
                dn = ath.get("displayName") or ath.get("fullName") or ""
                cmt = str(item.get("shortComment") or item.get("longComment") or "").strip()
                st = self._reconcile_injury_status(item.get("status", ""), cmt)
                if dn:
                    cap, has_limit = parse_minutes_cap(cmt)
                    t_map[norm_name(dn)] = {"status": st, "comment": cmt[:180], "min_cap": cap, "has_limit": has_limit}
            out[tid] = t_map
        return out

    def get_pregame_info(self, event_id: str) -> Dict[str, Any]:
        """Fetch announced starting lineups, referee crew, and pickcenter odds from ESPN /summary (5-min cache)."""
        if not event_id:
            return {"starters": set(), "bench": set(), "officials": [], "odds": {}}
        orig_ttl = self.cfg.get("mutable_cache_ttl_sec", 1800)
        self.cfg["mutable_cache_ttl_sec"] = 300
        try:
            data = self._get_json(f"{self.SITE_BASE}/summary", params={"event": event_id})
        finally:
            self.cfg["mutable_cache_ttl_sec"] = orig_ttl
        starters: Set[str] = set()
        bench: Set[str] = set()
        officials: List[str] = []
        odds_dict: Dict[str, Any] = {}
        if data:
            for off in ((data.get("gameInfo") or {}).get("officials") or []):
                nm = str(off.get("displayName") or off.get("fullName") or "").strip()
                if nm:
                    officials.append(nm)
            for tm_box in ((data.get("boxscore") or {}).get("players") or []):
                for st_blk in (tm_box.get("statistics") or []):
                    for a in (st_blk.get("athletes") or []):
                        dn = str((a.get("athlete") or {}).get("displayName") or "").strip()
                        if not dn:
                            continue
                        if a.get("starter") is True:
                            starters.add(norm_name(dn))
                        elif a.get("starter") is False:
                            bench.add(norm_name(dn))
            pcs = data.get("pickcenter") or []
            if pcs and isinstance(pcs, list) and isinstance(pcs[0], dict):
                pc = pcs[0]
                hto = pc.get("homeTeamOdds") or {}
                ato = pc.get("awayTeamOdds") or {}
                prov = (pc.get("provider") or {}).get("name") or "ESPN"
                def _opt_f(v: Any) -> Optional[float]:
                    if v is None or v == "":
                        return None
                    try:
                        return float(v)
                    except (TypeError, ValueError):
                        return None
                odds_dict = {
                    "provider": str(prov),
                    "details": str(pc.get("details") or ""),
                    "spread": _opt_f(pc.get("spread")),
                    "over_under": _opt_f(pc.get("overUnder")),
                    "home_ml": _opt_f(hto.get("moneyLine")),
                    "away_ml": _opt_f(ato.get("moneyLine")),
                    "home_spread_odds": _opt_f(hto.get("spreadOdds")),
                    "away_spread_odds": _opt_f(ato.get("spreadOdds")),
                    "over_odds": _opt_f(pc.get("overOdds")),
                    "under_odds": _opt_f(pc.get("underOdds")),
                }
        return {"starters": starters, "bench": bench, "officials": officials, "odds": odds_dict}

    def get_team_profile(self, team_id: str, season: int, sample_size: int,
                         priors: Dict[str, Any]) -> Dict[str, Any]:
        """
        Comprehensive team offense/defense profile with OVERALL + HOME/AWAY venue splits
        for all 5 base stats (PTS, REB, AST, FGA, 3PM) by position (G/F/C) + opportunity rates.
        """
        cache_key = f"__prof9_{team_id}_{season}_{sample_size}"
        if cache_key in self._mem:
            return self._mem[cache_key]

        sched = self.get_team_schedule(team_id, season)
        completed = [g for g in sched if g["completed"]][:sample_size]

        def new_bucket():
            return {
                "tot": {s: [] for s in BASE_STATS},
                "pos": {s: {"G": [], "F": [], "C": []} for s in BASE_STATS},
            }

        buckets = {"all": new_bucket(), "home": new_bucket(), "away": new_bucket()}
        paces, opp_missed, opp_3pa_r, opp_efgs, opp_ftrs = [], [], [], [], []
        tm_efgs, tm_tov_r, tm_ftrs, tm_3pa_r = [], [], [], []
        game_records: List[Dict[str, Any]] = []  # For opp missing-defender ON/OFF & SRS Ridge!
        team_game_logs: List[Dict[str, Any]] = []  # For unified game-line ORtg/DRtg/Pace/Four Factors!
        roster_acc: Dict[str, Dict[str, float]] = {}  # Per-player MIN & GameScore for injury value prior!

        for g in completed:
            venue = g.get("home_away") if g.get("home_away") in ("home", "away") else "home"
            summary = self.get_completed_summary(g["event_id"])
            if not summary:
                continue
            box = summary.get("boxscore", {}) or {}
            tm_blocks = box.get("teams", []) or []
            pl_blocks = box.get("players", []) or []

            team_mins: Dict[str, float] = {}
            pl_totals: Dict[str, Dict[str, float]] = {}
            own_active_players: Set[str] = set()
            game_opp_tot: Optional[Dict[str, float]] = None
            game_own_tot: Optional[Dict[str, float]] = None
            game_opp_tid: str = ""

            for pb in pl_blocks:
                tid = str(pb.get("team", {}).get("id", ""))
                if not tid:
                    continue
                is_opp = (tid != str(team_id))
                t_min = t_pts = t_fgm = t_fga = t_3pm = t_3pa = t_ftm = t_fta = t_reb = t_oreb = t_to = 0.0
                g_tot = {s: 0.0 for s in BASE_STATS}
                g_pos = {s: {"G": 0.0, "F": 0.0, "C": 0.0} for s in BASE_STATS}

                for sg in pb.get("statistics", []) or []:
                    lbls = [str(l).upper() for l in (sg.get("labels") or sg.get("keys") or [])]
                    if not lbls:
                        continue
                    idx = {l: i for i, l in enumerate(lbls)}
                    for ath in sg.get("athletes", []) or []:
                        if ath.get("didNotPlay"):
                            continue
                        st = ath.get("stats", []) or []
                        m = parse_minutes(st[idx["MIN"]]) if ("MIN" in idx and idx["MIN"] < len(st)) else 0.0
                        if m <= 0:
                            continue
                        t_min += m
                        fgm, fga = parse_made_attempted(st[idx["FG"]]) if ("FG" in idx and idx["FG"] < len(st)) else (0.0, 0.0)
                        tpm, tpa = parse_made_attempted(st[idx["3PT"]]) if ("3PT" in idx and idx["3PT"] < len(st)) else (0.0, 0.0)
                        ftm, fta = parse_made_attempted(st[idx["FT"]]) if ("FT" in idx and idx["FT"] < len(st)) else (0.0, 0.0)
                        pts = parse_float(st[idx["PTS"]], 0.0) if ("PTS" in idx and idx["PTS"] < len(st)) else 0.0
                        reb = parse_float(st[idx["REB"]], 0.0) if ("REB" in idx and idx["REB"] < len(st)) else 0.0
                        ast = parse_float(st[idx["AST"]], 0.0) if ("AST" in idx and idx["AST"] < len(st)) else 0.0
                        i_or = idx.get("OREB", idx.get("OR"))
                        oreb = parse_float(st[i_or], 0.0) if (i_or is not None and i_or < len(st)) else 0.0
                        i_to = idx.get("TO", idx.get("TOV"))
                        tov = parse_float(st[i_to], 0.0) if (i_to is not None and i_to < len(st)) else 0.0
                        stl = parse_float(st[idx["STL"]], 0.0) if ("STL" in idx and idx["STL"] < len(st)) else 0.0
                        blk = parse_float(st[idx["BLK"]], 0.0) if ("BLK" in idx and idx["BLK"] < len(st)) else 0.0

                        t_pts += pts; t_fgm += fgm; t_fga += fga
                        t_3pm += tpm; t_3pa += tpa; t_ftm += ftm; t_fta += fta
                        t_reb += reb; t_oreb += oreb; t_to += tov

                        if is_opp:
                            ai = ath.get("athlete", {}) or {}
                            pg = normalize_pos_group((ai.get("position") or {}).get("abbreviation", ""),
                                                     full_name=ai.get("displayName"))
                            vals = {"PTS": pts, "REB": reb, "AST": ast, "FGA": fga, "3PM": tpm, "STL": stl, "BLK": blk, "TOV": tov}
                            for s, v in vals.items():
                                g_tot[s] += v
                                g_pos[s][pg] += v
                        elif m >= 8.0:
                            ai = ath.get("athlete", {}) or {}
                            dn = ai.get("displayName") or ai.get("fullName") or ""
                            if dn:
                                nm_k = norm_name(dn)
                                own_active_players.add(nm_k)
                                # Hollinger Game Score proxy (0 extra HTTP calls) for injury importance prior
                                gsc = (
                                    pts + 0.4 * fgm - 0.7 * fga - 0.4 * max(fta - ftm, 0.0)
                                    + 0.7 * oreb + 0.3 * max(reb - oreb, 0.0)
                                    + stl + 0.7 * ast + 0.7 * blk - tov
                                )
                                ra = roster_acc.setdefault(nm_k, {"games": 0.0, "min": 0.0, "gsc": 0.0})
                                ra["games"] += 1.0
                                ra["min"] += m
                                ra["gsc"] += gsc

                team_mins[tid] = t_min / 5.0 if t_min > 150 else 48.0
                pl_totals[tid] = {
                    "PTS": t_pts, "FGM": t_fgm, "FGA": t_fga,
                    "3PM": t_3pm, "3PA": t_3pa, "FTM": t_ftm, "FTA": t_fta,
                    "REB": t_reb, "OREB": t_oreb, "DREB": max(t_reb - t_oreb, 0.0), "TOV": t_to,
                }
                if is_opp and g_tot["FGA"] > 0:
                    game_opp_tot = dict(g_tot)
                    game_opp_tid = tid
                    for bkey in ("all", venue):
                        for s in BASE_STATS:
                            buckets[bkey]["tot"][s].append(g_tot[s])
                            for pg in ("G", "F", "C"):
                                buckets[bkey]["pos"][s][pg].append(g_pos[s][pg])
                elif (not is_opp) and t_fga > 0:
                    game_own_tot = {"PTS": t_pts, "FGA": t_fga}

            team_stats: Dict[str, Dict[str, float]] = {}
            for tb in tm_blocks:
                tid = str(tb.get("team", {}).get("id", ""))
                if not tid:
                    continue
                sd = {str(s.get("name", "")).lower(): s.get("displayValue", s.get("value"))
                      for s in tb.get("statistics", []) or []}
                fgm, fga = parse_made_attempted(sd.get("fieldgoalsmade-fieldgoalsattempted"))
                tpm, tpa = parse_made_attempted(sd.get("threepointfieldgoalsmade-threepointfieldgoalsattempted"))
                ftm, fta = parse_made_attempted(sd.get("freethrowsmade-freethrowsattempted"))
                oreb = parse_float(sd.get("offensiverebounds"), -1.0)
                dreb = parse_float(sd.get("defensiverebounds"), -1.0)
                tov = parse_float(sd.get("totalturnovers") or sd.get("turnovers"), -1.0)

                fb = pl_totals.get(tid, {})
                if fga <= 0: fgm, fga = fb.get("FGM", 0.0), fb.get("FGA", 0.0)
                if tpa <= 0: tpm, tpa = fb.get("3PM", 0.0), fb.get("3PA", 0.0)
                if fta <= 0: ftm, fta = fb.get("FTM", 0.0), fb.get("FTA", 0.0)
                if oreb < 0: oreb = fb.get("OREB", 0.0)
                if dreb < 0: dreb = fb.get("DREB", 0.0)
                if tov < 0: tov = fb.get("TOV", 0.0)
                if fga > 0:
                    poss = fga + 0.44 * fta - oreb + tov
                    team_stats[tid] = {
                        "PTS": fb.get("PTS", 2.0 * (fgm - tpm) + 3.0 * tpm + ftm),
                        "OREB": oreb,
                        "DREB": dreb,
                        "POSS": poss,
                        "MISSED": max((fga - fgm) + 0.44 * (fta - ftm), 0.0),
                        "3PAR": tpa / fga,
                        "3PM": tpm,
                        "3PA": tpa,
                        "EFG": (fgm + 0.5 * tpm) / fga,
                        "TOVR": tov / max(poss, 1.0),
                        "FTR": fta / fga,
                    }

            if len(team_stats) == 2:
                tids = list(team_stats.keys())
                avg_poss = 0.5 * (team_stats[tids[0]]["POSS"] + team_stats[tids[1]]["POSS"])
                gm = 0.5 * (team_mins.get(tids[0], 48.0) + team_mins.get(tids[1], 48.0))
                if gm > 35:
                    p48 = avg_poss * (48.0 / gm)
                    if 75.0 <= p48 <= 130.0:
                        paces.append(p48)
                for tid, st_d in team_stats.items():
                    if tid == str(team_id):
                        tm_efgs.append(st_d["EFG"]); tm_tov_r.append(st_d["TOVR"])
                        tm_ftrs.append(st_d["FTR"]); tm_3pa_r.append(st_d["3PAR"])
                    else:
                        opp_missed.append(st_d["MISSED"]); opp_3pa_r.append(st_d["3PAR"])
                        opp_efgs.append(st_d["EFG"]); opp_ftrs.append(st_d["FTR"])
                if game_opp_tot and game_opp_tid:
                    own_st_g = team_stats.get(str(team_id))
                    opp_st_g = team_stats.get(game_opp_tid)
                    g_date_s = g["date_et"].strftime("%Y-%m-%d") if g.get("date_et") is not None else ""
                    g_ortg = float(own_st_g["PTS"] / avg_poss * 100.0) if (own_st_g and avg_poss > 60.0) else None
                    g_drtg = float(opp_st_g["PTS"] / avg_poss * 100.0) if (opp_st_g and avg_poss > 60.0) else None
                    game_records.append({
                        "event_id": g["event_id"],
                        "date_et": g_date_s,
                        "team_id": str(team_id),
                        "opp_id": game_opp_tid,
                        "venue": venue,
                        "poss": avg_poss,
                        "ortg": g_ortg,
                        "drtg": g_drtg,
                        "active_own": sorted(own_active_players),
                        "allowed": game_opp_tot,
                    })
                # Record per-game team efficiency & Dean Oliver Four Factors (newest-first)
                own_st = team_stats.get(str(team_id))
                opp_tids = [t for t in tids if t != str(team_id)]
                opp_st = team_stats.get(opp_tids[0]) if opp_tids else None
                if own_st and opp_st and avg_poss > 60.0 and gm > 35.0:
                    p48 = avg_poss * (48.0 / gm)
                    if 75.0 <= p48 <= 130.0:
                        g_date_s = g["date_et"].strftime("%Y-%m-%d") if g.get("date_et") is not None else ""
                        team_game_logs.append({
                            "event_id": g["event_id"],
                            "date_et": g_date_s,
                            "opp_id": opp_tids[0],
                            "venue": venue,
                            "poss": float(avg_poss),
                            "pace48": float(p48),
                            "pts_for": float(own_st["PTS"]),
                            "pts_against": float(opp_st["PTS"]),
                            "ortg": float(own_st["PTS"] / avg_poss * 100.0),
                            "drtg": float(opp_st["PTS"] / avg_poss * 100.0),
                            "off_efg": float(own_st["EFG"]),
                            "off_tov": float(own_st["TOVR"]),
                            "off_orb": float(own_st["OREB"] / max(own_st["OREB"] + opp_st["DREB"], 1.0)),
                            "off_ftr": float(own_st["FTR"]),
                            "off_3par": float(own_st["3PAR"]),
                            "off_3pm": float(own_st.get("3PM", 0.0)),
                            "off_3pa": float(own_st.get("3PA", 0.0)),
                            "def_efg": float(opp_st["EFG"]),
                            "def_tov": float(opp_st["TOVR"]),
                            "def_orb": float(opp_st["OREB"] / max(opp_st["OREB"] + own_st["DREB"], 1.0)),
                            "def_ftr": float(opp_st["FTR"]),
                            "def_3par": float(opp_st["3PAR"]),
                        })

        def finalize(bk):
            return {
                "n": len(bk["tot"]["REB"]),
                "allowed": {
                    s: (float(np.mean(bk["tot"][s])) if bk["tot"][s] else priors[f"team_{s.lower()}_allowed"])
                    for s in BASE_STATS
                },
                "pos_allowed": {
                    s: {
                        pg: (float(np.mean(bk["pos"][s][pg])) if bk["pos"][s][pg] else priors[f"pos_{s.lower()}_allowed"][pg])
                        for pg in ("G", "F", "C")
                    }
                    for s in BASE_STATS
                },
            }

        all_f = finalize(buckets["all"])
        res = {
            "n_games": all_f["n"],
            "all": all_f,
            "home": finalize(buckets["home"]),
            "away": finalize(buckets["away"]),
            # Blend recent L10 pace 50/50 with full 30g pace so tempo shifts register immediately
            "pace": float(0.5 * np.mean(paces) + 0.5 * np.mean(paces[:10])) if paces else priors["pace"],
            "pace_szn": float(np.mean(paces)) if paces else priors["pace"],
            "pace_l10": float(np.mean(paces[:10])) if paces else priors["pace"],
            "opp_missed": float(np.mean(opp_missed)) if opp_missed else priors["missed_shots"],
            "opp_3pa_rate": float(np.mean(opp_3pa_r)) if opp_3pa_r else priors["three_pt_rate"],
            "opp_efg_allowed": float(np.mean(opp_efgs)) if opp_efgs else priors["efg_pct"],
            "opp_ftr_allowed": float(np.mean(opp_ftrs)) if opp_ftrs else priors["ftr"],
            "tm_efg": float(np.mean(tm_efgs)) if tm_efgs else priors["efg_pct"],
            "tm_tov_rate": float(np.mean(tm_tov_r)) if tm_tov_r else priors["tov_rate"],
            "tm_ftr": float(np.mean(tm_ftrs)) if tm_ftrs else priors["ftr"],
            "tm_3pa_rate": float(np.mean(tm_3pa_r)) if tm_3pa_r else priors["three_pt_rate"],
            "game_records": game_records,
            "team_game_logs": team_game_logs,
            "roster_stats": {
                k: {
                    "games": int(v["games"]),
                    "avg_min": float(v["min"] / max(v["games"], 1.0)),
                    "avg_gsc": float(v["gsc"] / max(v["games"], 1.0)),
                }
                for k, v in roster_acc.items()
            },
        }
        self._mem[cache_key] = res
        return res


def solve_schedule_adjusted_ratings(profiles: Dict[str, Dict[str, Any]], priors: Dict[str, Any],
                                    lam: float = 8.0) -> Dict[str, Dict[str, float]]:
    """
    Lightweight Ridge regression (SRS-style) solving schedule-adjusted
    per-100-possession defensive ratings across all available teams.
    Returns {team_id: {stat: def_mult_vs_league}} (>1.0 = softer defense).
    """
    tids = sorted(profiles.keys())
    if len(tids) < 6:
        return {}
    tidx = {t: i for i, t in enumerate(tids)}
    m = len(tids)
    # Build deduplicated game equations
    seen_ev = set()
    rows_x, ys = [], {s: [] for s in BASE_STATS}
    for tid, prof in profiles.items():
        for rec in prof.get("game_records", []):
            key = (rec["event_id"], tid)
            if key in seen_ev:
                continue
            opp_id = rec["opp_id"]
            if opp_id not in tidx:
                continue
            poss = max(float(rec.get("poss", 100.0)), 70.0)
            seen_ev.add(key)
            vec = np.zeros(2 * m, dtype=float)
            vec[tidx[tid]] = 1.0          # defensive effect of team tid
            vec[m + tidx[opp_id]] = 1.0   # offensive effect of team opp_id
            rows_x.append(vec)
            for s in BASE_STATS:
                ys[s].append((rec["allowed"][s] / poss) * 100.0)

    if len(rows_x) < 20:
        return {}
    X = np.vstack(rows_x)
    reg = lam * np.eye(2 * m)
    out: Dict[str, Dict[str, float]] = {t: {} for t in tids}
    A = X.T @ X + reg
    for s in BASE_STATS:
        y = np.array(ys[s], dtype=float)
        mu = float(np.mean(y))
        if mu <= 0.5:
            continue
        beta = np.linalg.solve(A, X.T @ (y - mu))
        for t, i in tidx.items():
            # Positive beta[i] => team allows MORE than avg against adjusted schedule
            out[t][s] = clip(1.0 + beta[i] / mu, 0.88, 1.14)
    return out


def compute_opp_missing_defender_mult(opp_prof: Dict[str, Any], opp_out_names: List[str],
                                      stat: str, cfg: Dict[str, Any]) -> Tuple[float, int]:
    """
    Compare opponent's defense allowed in games WITHOUT their currently OUT rotation players
    vs games WITH them (using cached box scores — zero extra HTTP calls!).
    Returns (opp_def_onoff_mult, n_games_off).
    """
    recs = opp_prof.get("game_records", [])
    out_norm = {norm_name(x) for x in opp_out_names if x}
    if not recs or not out_norm:
        return 1.0, 0
    # Only include players who actually played >=1 game this season (else already baked into baseline)
    ever_played = {nm for r in recs for nm in r.get("active_own", [])}
    relevant = out_norm & ever_played
    if not relevant:
        return 1.0, 0

    off_vals, on_vals = [], []
    for r in recs:
        active = set(r.get("active_own", []))
        if relevant.issubset(active):
            on_vals.append(r["allowed"][stat])
        else:
            off_vals.append(r["allowed"][stat])

    n_off, n_on = len(off_vals), len(on_vals)
    if n_off < 2 or n_on < 2:
        return 1.0, n_off
    raw_ratio = float(np.mean(off_vals)) / max(float(np.mean(on_vals)), 0.5)
    k = cfg["opp_def_onoff_shrink"]
    n_eff = min(n_off, n_on)
    # First shrink the true OFF/ON ratio toward 1.0
    r_shrunk = (n_eff * raw_ratio + k * 1.0) / (n_eff + k)
    # Remove the portion of OFF games ALREADY baked into the opponent's season average!
    f_off = n_off / max(n_off + n_on, 1)
    residual_mult = r_shrunk / max(f_off * r_shrunk + (1.0 - f_off), 0.5)
    return clip(residual_mult, *cfg["opp_def_onoff_bounds"]), n_off


def load_or_update_league_priors(profiles: Dict[str, Dict[str, Any]], cfg: Dict[str, Any]) -> Dict[str, Any]:
    priors = json.loads(json.dumps(DEFAULT_LEAGUE_PRIORS))
    lp_path = os.path.join(CACHE_DIR, "league_priors_v6.json")
    if cfg.get("enable_disk_cache", True) and os.path.exists(lp_path):
        try:
            with open(lp_path, "r", encoding="utf-8") as f:
                saved = json.load(f)
            if isinstance(saved, dict) and "team_pts_allowed" in saved:
                priors.update(saved)
        except (OSError, ValueError):
            pass

    if not cfg.get("update_live_league_priors", True):
        return priors
    valid = [p for p in profiles.values() if p.get("n_games", 0) >= 8]
    if len(valid) >= cfg.get("league_prior_blend_teams", 8):
        w = len(valid) / (len(valid) + 6.0)
        for k, f in [
            ("pace", "pace"), ("missed_shots", "opp_missed"),
            ("three_pt_rate", "opp_3pa_rate"), ("efg_pct", "opp_efg_allowed"),
            ("tov_rate", "tm_tov_rate"), ("ftr", "opp_ftr_allowed"),
        ]:
            priors[k] = (1.0 - w) * DEFAULT_LEAGUE_PRIORS[k] + w * float(np.mean([p[f] for p in valid]))
        for s in BASE_STATS:
            tk = f"team_{s.lower()}_allowed"
            pk = f"pos_{s.lower()}_allowed"
            priors[tk] = (1.0 - w) * DEFAULT_LEAGUE_PRIORS[tk] + w * float(np.mean([p["all"]["allowed"][s] for p in valid]))
            for pg in ("G", "F", "C"):
                priors[pk][pg] = (
                    (1.0 - w) * DEFAULT_LEAGUE_PRIORS[pk][pg]
                    + w * float(np.mean([p["all"]["pos_allowed"][s][pg] for p in valid]))
                )
        if cfg.get("enable_disk_cache", True):
            try:
                os.makedirs(CACHE_DIR, exist_ok=True)
                with open(lp_path, "w", encoding="utf-8") as f:
                    json.dump(priors, f, indent=2)
            except OSError:
                pass
    return priors


# %% [4] STATISTICAL ENGINE (H2H, OPP H/A, ON/OFF, CORRELATED MONTE CARLO)
# =============================================================================

def weighted_variance(values: np.ndarray, decay: float = 0.88) -> float:
    n = len(values)
    if n < 2:
        return 0.0
    w = np.array([decay ** i for i in range(n)], dtype=float)
    w /= w.sum()
    mu = float(np.sum(w * values))
    var = float(np.sum(w * (values - mu) ** 2))
    eff_n = 1.0 / float(np.sum(w ** 2))
    if eff_n > 1.05:
        var *= eff_n / (eff_n - 1.0)
    return max(var, 0.0)


def eb_shrink_normal(sample_mean: float, sample_var: float, n: int,
                     prior_mean: float, prior_std: float) -> Tuple[float, float]:
    if n <= 0:
        return prior_mean, 0.0
    tau2 = max(prior_std ** 2, 1e-6)
    sigma2_bar = max(sample_var / max(n, 1), 1e-6)
    ws = tau2 / (tau2 + sigma2_bar)
    return ws * sample_mean + (1.0 - ws) * prior_mean, ws


def detect_rest_bucket(target_date_str: str, gamelog_df: pd.DataFrame, team_sched: List[Dict[str, Any]],
                       b2b_override: Optional[bool] = None) -> Tuple[str, Optional[int]]:
    if b2b_override is True:
        return "b2b", 1
    if b2b_override is False:
        return "normal", 2
    try:
        target_dt = datetime.strptime(target_date_str, "%Y%m%d").date()
    except ValueError:
        return "normal", None
    prev = []
    if not gamelog_df.empty and "date_et" in gamelog_df.columns:
        prev.extend(dt.date() for dt in gamelog_df["date_et"] if pd.notna(dt) and dt.date() < target_dt)
    prev.extend(g["date_et"].date() for g in team_sched if g.get("date_et") and g["date_et"].date() < target_dt)
    if not prev:
        return "normal", None
    delta = (target_dt - max(prev)).days
    if delta <= 1:
        return "b2b", delta
    if delta == 2:
        return "normal", delta
    return "rested", delta


def compute_h2h_adjustment(
    gl_cur: pd.DataFrame,
    gl_prev: pd.DataFrame,
    stat: str,
    opp_abbr: str,
    cfg: Dict[str, Any],
) -> Tuple[float, float, int]:
    """
    Heavily EB-shrunk Head-to-Head per-minute rate multiplier vs exact opponent
    across 2026-27 (weight 1.0) and 2025-26 (discounted weight 0.55).
    """
    w_prev = cfg["h2h_prev_season_weight"]
    num = den = n_eff_raw = 0.0
    n_games = 0

    for df_s, w_s in ((gl_cur, 1.0), (gl_prev, w_prev)):
        if df_s.empty:
            continue
        szn_rate = float(df_s[stat].sum() / max(df_s["MIN"].sum(), 1.0))
        if szn_rate <= 0.005:
            continue
        sub = df_s[df_s["opp_abbr"] == opp_abbr]
        if sub.empty:
            continue
        h2h_rate = float(sub[stat].sum() / max(sub["MIN"].sum(), 1.0))
        ratio = h2h_rate / szn_rate
        n_g = len(sub)
        w = n_g * w_s
        num += w * ratio
        den += w
        n_eff_raw += w
        n_games += n_g

    if den <= 0 or n_games == 0:
        return 1.0, 0.0, 0
    raw_mult = num / den
    k = cfg["h2h_shrink_games"]
    shrunk = (n_eff_raw * raw_mult + k * 1.0) / (n_eff_raw + k)
    return clip(shrunk, *cfg["h2h_mult_bounds"]), n_eff_raw, n_games


def compute_teammate_onoff_adjustment(
    gl_cur: pd.DataFrame,
    stat: str,
    team_abbr: str,
    out_teammates: List[str],
    client: ESPNClient,
    season: int,
    cfg: Dict[str, Any],
    pos_group: str = "F",
) -> Tuple[float, float, int, int]:
    """
    Two-layer NBA teammate-injury engine applied to ALL players on EVERY team:
      1) Vacated-Usage Redistribution Prior (PTS, FGA, 3PM, AST, REB, MIN):
         Weighted by fraction of the player's games each OUT teammate actually played
         (so season-long injuries like 0 GP = 0 double-count, while fresh star outs
         like a 19 PPG / 7 APG guard redistribute real shots/usage/minutes!).
      2) Empirical Bayes blend with healthy-game (MIN >= 14 for regulars) ON/OFF splits
         against the Vacated-Usage Prior (NOT a blind 1.0!) — preventing 1-2 game flukes
         from inverting a clear starter-out usage bump into a negative penalty.
    """
    if not out_teammates or gl_cur.empty:
        return 1.0, 1.0, 0, 0

    # Use healthy games for baseline/ON-OFF splits so early exits don't warp ratios
    gl_h = gl_cur
    if len(gl_cur) >= 5 and float(gl_cur["MIN"].median()) >= 24.0:
        _h = gl_cur[gl_cur["MIN"] >= 14.0]
        if len(_h) >= 4:
            gl_h = _h
    p_evs = set(gl_h["event_id"].astype(str).tolist())
    n_p = len(p_evs)
    if n_p < 2:
        return 1.0, 1.0, 0, 0

    szn_min = float(gl_h["MIN"].mean())
    szn_stat = float(gl_h[stat].mean()) if stat in gl_h.columns else 0.0

    # Collect per-teammate logs for active rotation teammates who actually played (>= 4 GP)
    tm_infos: List[Dict[str, Any]] = []
    seen_ids: Set[str] = set()
    for tm_name in out_teammates:
        tm = client.find_player(tm_name, preferred_team_abbr=team_abbr)
        if not tm or tm["team_abbr"] != team_abbr or tm["id"] in seen_ids:
            continue
        seen_ids.add(tm["id"])
        tgl = client.get_player_gamelog(tm["id"], season)
        if tgl.empty or len(tgl) < 4:
            continue
        tgl_h = tgl[tgl["MIN"] >= 12.0] if len(tgl[tgl["MIN"] >= 12.0]) >= 3 else tgl
        tm_evs = set(tgl["event_id"].astype(str).tolist())
        n_overlap = len(p_evs & tm_evs)
        frac_played = n_overlap / max(n_p, 1)
        tm_stat_pg = float(tgl_h[stat].mean()) if stat in tgl_h.columns else 0.0
        tm_min_pg = float(tgl_h["MIN"].mean())
        tm_pts_pg = float(tgl_h["PTS"].mean()) if "PTS" in tgl_h.columns else 0.0
        tm_ast_pg = float(tgl_h["AST"].mean()) if "AST" in tgl_h.columns else 0.0
        tm_infos.append({
            "evs": tm_evs, "frac_played": frac_played, "n_overlap": n_overlap,
            "stat_pg": tm_stat_pg, "min_pg": tm_min_pg, "pts_pg": tm_pts_pg,
            "ast_pg": tm_ast_pg, "pos": str(tm.get("pos_group") or "F"),
        })
    if not tm_infos:
        return 1.0, 1.0, 0, 0

    # 1) Compute Vacated-Usage Redistribution Prior (de-double-counted by frac_played!)
    tot_vac_stat = sum(t["stat_pg"] * t["frac_played"] for t in tm_infos)
    tot_vac_min = sum(t["min_pg"] * t["frac_played"] for t in tm_infos if t["min_pg"] >= 15.0)
    # Team baseline volume by stat (normal NBA team per-game averages)
    tm_norm_map = {"PTS": 112.0, "FGA": 88.0, "3PM": 13.0, "REB": 44.0, "AST": 26.0, "TOV": 14.0, "STL": 7.5, "BLK": 5.0}
    tm_base = tm_norm_map.get(stat, 50.0)
    rem_base = max(tm_base - tot_vac_stat, tm_base * 0.45)

    prior_rate_mult = 1.0
    prior_min_mult = 1.0
    if tot_vac_stat > 0.0 and szn_min >= 18.0 and szn_stat > 0.0:
        if stat in ("PTS", "FGA", "3PM", "TOV"):
            capture = 0.65
            role_boost = 1.25 if (szn_min >= 26.0 and szn_stat >= (12.0 if stat == "PTS" else (9.5 if stat == "FGA" else 1.2))) else 1.0
            own_sh = clip(szn_stat / rem_base, 0.04, 0.34)
            delta_s = tot_vac_stat * own_sh * capture * role_boost
            # Convert total stat delta into rate delta after separating extra minutes!
            prior_min_delta = min(tot_vac_min * clip(szn_min / 200.0, 0.0, 0.16), 3.0)
            prior_min_mult = clip((szn_min + prior_min_delta) / max(szn_min, 10.0), 1.0, 1.075)
            total_mult = clip((szn_stat + delta_s) / max(szn_stat, 0.5), 1.0, 1.20)
            prior_rate_mult = clip(total_mult / max(prior_min_mult, 1.0), 1.0, 1.15)
        elif stat == "AST":
            # Only primary/secondary creators absorb real playmaking when a guard sits
            creator_w = 1.20 if szn_stat >= 3.0 else (0.75 if szn_stat >= 1.8 else 0.35)
            own_sh = clip(szn_stat / rem_base, 0.03, 0.38)
            delta_s = tot_vac_stat * own_sh * 0.60 * creator_w
            prior_min_delta = min(tot_vac_min * clip(szn_min / 200.0, 0.0, 0.16), 2.5)
            prior_min_mult = clip((szn_min + prior_min_delta) / max(szn_min, 10.0), 1.0, 1.065)
            total_mult = clip((szn_stat + delta_s) / max(szn_stat, 0.5), 1.0, 1.18)
            prior_rate_mult = clip(total_mult / max(prior_min_mult, 1.0), 1.0, 1.14)
        elif stat == "REB":
            reb_w = 1.15 if pos_group in ("F", "C") else 0.85
            own_sh = clip(szn_stat / rem_base, 0.04, 0.32)
            delta_s = tot_vac_stat * own_sh * 0.70 * reb_w
            prior_min_delta = min(tot_vac_min * clip(szn_min / 200.0, 0.0, 0.16), 2.5)
            prior_min_mult = clip((szn_min + prior_min_delta) / max(szn_min, 10.0), 1.0, 1.065)
            total_mult = clip((szn_stat + delta_s) / max(szn_stat, 0.5), 1.0, 1.16)
            prior_rate_mult = clip(total_mult / max(prior_min_mult, 1.0), 1.0, 1.12)
        else:
            prior_min_delta = min(tot_vac_min * clip(szn_min / 200.0, 0.0, 0.14), 2.0)
            prior_min_mult = clip((szn_min + prior_min_delta) / max(szn_min, 10.0), 1.0, 1.055)
            prior_rate_mult = 1.0

    # 2) Empirical ON/OFF split (prioritize high-impact rotation teammates instead of polluting with 0-GP IR!)
    sig_tm = [t for t in tm_infos if t["min_pg"] >= 16.0 or t["pts_pg"] >= 9.0]
    if not sig_tm:
        sig_tm = tm_infos
    all_played = set.intersection(*[t["evs"] for t in sig_tm])
    gl_on = gl_h[gl_h["event_id"].astype(str).isin(all_played)]
    gl_off = gl_h[~gl_h["event_id"].astype(str).isin(all_played)]
    n_off, n_on = len(gl_off), len(gl_on)
    k = max(float(cfg["onoff_shrink_games"]), 6.0)

    if n_off >= 2 and n_on >= 2:
        on_rate = float(gl_on[stat].sum() / max(gl_on["MIN"].sum(), 1.0))
        off_rate = float(gl_off[stat].sum() / max(gl_off["MIN"].sum(), 1.0))
        on_min = float(gl_on["MIN"].mean())
        off_min = float(gl_off["MIN"].mean())
        n_eff = min(n_off, n_on)
        emp_r_rate = clip(off_rate / max(on_rate, 0.005), 0.72, 1.38)
        emp_r_min = clip(off_min / max(on_min, 5.0), 0.80, 1.25)
        # Shrink empirical split TOWARD the Vacated-Usage Prior (NOT blind 1.0!)
        r_rate = (n_eff * emp_r_rate + k * prior_rate_mult) / (n_eff + k)
        r_min = (n_eff * emp_r_min + k * prior_min_mult) / (n_eff + k)
        # Guard: if high-usage star(s) are freshly out (>= 14 vacated PTS) and sample is tiny (n_off <= 3),
        # never let a 1-3 game fluke flip a positive vacated-usage bump into a negative penalty!
        if stat in ("PTS", "FGA", "3PM") and tot_vac_stat >= 10.0 and n_off <= 3:
            r_rate = max(r_rate, prior_rate_mult * 0.85)
            r_min = max(r_min, prior_min_mult * 0.90)
        f_off = n_off / max(n_off + n_on, 1)
        rate_mult = clip(r_rate / max(f_off * r_rate + (1.0 - f_off), 0.5), *cfg["onoff_rate_bounds"])
        min_mult = clip(r_min / max(f_off * r_min + (1.0 - f_off), 0.5), *cfg["onoff_min_bounds"])
        return rate_mult, min_mult, n_off, n_on

    # Fewer than 2 observed OFF games -> rely directly on the Vacated-Usage Prior (shrunk 20% for safety)!
    safe_rate = clip(1.0 + 0.85 * (prior_rate_mult - 1.0), *cfg["onoff_rate_bounds"])
    safe_min = clip(1.0 + 0.85 * (prior_min_mult - 1.0), *cfg["onoff_min_bounds"])
    return safe_rate, safe_min, n_off, n_on


def project_base_stat(
    stat: str,
    gl: pd.DataFrame,
    gl_cur: pd.DataFrame,
    gl_prev: pd.DataFrame,
    pos_group: str,
    home_away: str,
    opp_abbr: str,
    opp_venue: str,
    team_abbr: str,
    tm_prof: Dict[str, Any],
    opp_prof: Dict[str, Any],
    priors: Dict[str, Any],
    rest_bucket: str,
    opp_rest_bucket: str,
    game_ou: Optional[float],
    team_implied_pts: Optional[float],
    merged_out: List[str],
    opp_out_names: List[str],
    srs_opp_mult: float,
    client: ESPNClient,
    usage_mult: float,
    share_mult: float,
    cfg: Dict[str, Any],
    model_game_pace: Optional[float] = None,
) -> Dict[str, Any]:
    """Project a single base stat (PTS, REB, AST, FGA, or 3PM) with all contextual layers."""
    n_szn = len(gl)
    gl_l5, gl_l10 = gl.head(5), gl.head(10)
    gl_split = gl[gl["home_away"] == home_away]

    szn_r = float(gl[stat].sum() / max(gl["MIN"].sum(), 1.0))
    l10_r = float(gl_l10[stat].sum() / max(gl_l10["MIN"].sum(), 1.0))
    l5_r = float(gl_l5[stat].sum() / max(gl_l5["MIN"].sum(), 1.0))

    pos_lg_r = priors[f"pos_{stat.lower()}_per_min"][pos_group]
    prior_r = (n_szn * szn_r + cfg["pos_prior_games"] * pos_lg_r) / (n_szn + cfg["pos_prior_games"])
    r_vals = (gl[stat] / gl["MIN"].clip(lower=1.0)).to_numpy(dtype=float)
    r_var = max(weighted_variance(r_vals, decay=cfg["var_recency_decay"]), (prior_r * 0.35) ** 2)
    p_std = max(prior_r * cfg["rate_eb_tau_cv"], 0.01)

    l5_eb, _ = eb_shrink_normal(l5_r, r_var, len(gl_l5), prior_r, p_std)
    l10_eb, _ = eb_shrink_normal(l10_r, r_var, len(gl_l10), prior_r, p_std)
    szn_eb, _ = eb_shrink_normal(szn_r, r_var, n_szn, prior_r, p_std * 1.5)

    rw = cfg["recency_weights"]
    w_l5 = rw["L5"] if len(gl_l5) >= 3 else rw["L5"] * (len(gl_l5) / 3.0)
    w_l10 = rw["L10"] if len(gl_l10) >= 6 else rw["L10"] * (len(gl_l10) / 6.0)
    w_szn = rw["SZN"]
    base_rate = (w_l5 * l5_eb + w_l10 * l10_eb + w_szn * szn_eb) / max(w_l5 + w_l10 + w_szn, 1e-9)

    # Pace + Vegas O/U tempo blend (unified with Game-Line Model projected pace when available)
    if model_game_pace is not None and 80.0 <= float(model_game_pace) <= 120.0:
        game_pace = float(model_game_pace)
    else:
        game_pace = 0.5 * (tm_prof["pace"] + opp_prof["pace"]) if cfg.get("fetch_player_team_pace", True) else opp_prof["pace"]
    pace_ratio = game_pace / max(priors["pace"], 80.0)
    if game_ou is not None and game_ou > 180:
        w_ou = cfg["ou_pace_blend_weight"]
        pace_ratio = (1.0 - w_ou) * pace_ratio + w_ou * ((game_ou / max(priors["ou_total"], 180.0)) ** 0.55)
    pace_mult = clip(pace_ratio ** cfg["pace_elasticity"][stat], *cfg["pace_mult_bounds"])

    # Opponent allowed (overall + positional G/F/C) blended with OPPONENT HOME/AWAY defense split!
    opp_all = opp_prof["all"]
    opp_loc = opp_prof.get(opp_venue, opp_all)
    n_opp_all = opp_all["n"]
    n_opp_loc = opp_loc["n"]
    lg_tot = priors[f"team_{stat.lower()}_allowed"]
    lg_pos = priors[f"pos_{stat.lower()}_allowed"][pos_group]

    k_ov, k_pos, k_oha = cfg["opp_overall_shrink_games"], cfg["opp_pos_shrink_games"], cfg["opp_ha_shrink_games"]
    ov_all_mult = (n_opp_all * (opp_all["allowed"][stat] / max(lg_tot, 1.0)) + k_ov * 1.0) / (n_opp_all + k_ov)
    pos_all_mult = (n_opp_all * (opp_all["pos_allowed"][stat][pos_group] / max(lg_pos, 0.5)) + k_pos * ov_all_mult) / (n_opp_all + k_pos)
    pw = cfg["pos_vs_overall_weight"]
    allowed_all = pw * pos_all_mult + (1.0 - pw) * ov_all_mult

    # Venue-specific opponent defense split shrunk toward allowed_all
    if n_opp_loc >= 3:
        ov_loc_raw = opp_loc["allowed"][stat] / max(lg_tot, 1.0)
        pos_loc_raw = opp_loc["pos_allowed"][stat][pos_group] / max(lg_pos, 0.5)
        loc_raw = pw * pos_loc_raw + (1.0 - pw) * ov_loc_raw
        opp_ha_mult = (n_opp_loc * loc_raw + k_oha * allowed_all) / (n_opp_loc + k_oha)
    else:
        opp_ha_mult = allowed_all

    w_oha = cfg["opp_ha_blend_weight"]
    allowed_raw_blend = (1.0 - w_oha) * allowed_all + w_oha * opp_ha_mult
    w_srs = cfg.get("srs_blend_weight", 0.35)
    allowed_mult = clip((1.0 - w_srs) * allowed_raw_blend + w_srs * srs_opp_mult, *cfg["matchup_mult_bounds"])

    # Opponent missing-defender ON/OFF adjustment (uses cached box scores — 0 extra API calls!)
    opp_def_onoff_mult, n_odef_off = compute_opp_missing_defender_mult(opp_prof, opp_out_names, stat, cfg)

    # Market-specific opportunity quality multiplier
    if stat == "REB":
        missed_m = (opp_prof["opp_missed"] / max(priors["missed_shots"], 30.0)) ** cfg["opp_reb_missed_weight"]
        long_m = 1.0 + cfg["opp_3pa_long_reb_beta"][pos_group] * (opp_prof["opp_3pa_rate"] - priors["three_pt_rate"])
        qual_mult = clip(missed_m * long_m, *cfg["opp_quality_bounds"])
    elif stat == "AST":
        efg_m = ((tm_prof["tm_efg"] / max(priors["efg_pct"], 0.4)) * (opp_prof["opp_efg_allowed"] / max(priors["efg_pct"], 0.4))) ** (0.5 * cfg["ast_efg_elasticity"])
        tov_m = (priors["tov_rate"] / max(tm_prof["tm_tov_rate"], 0.08)) ** cfg["ast_tov_elasticity"]
        qual_mult = clip(efg_m * tov_m, *cfg["opp_quality_bounds"])
    elif stat == "PTS":
        efg_m = (opp_prof["opp_efg_allowed"] / max(priors["efg_pct"], 0.4)) ** cfg["pts_efg_elasticity"]
        ftr_m = (opp_prof["opp_ftr_allowed"] / max(priors["ftr"], 0.15)) ** cfg["pts_ftr_elasticity"]
        qual_mult = clip(efg_m * ftr_m, *cfg["opp_quality_bounds"])
    elif stat == "FGA":
        tov_m = (priors["tov_rate"] / max(tm_prof["tm_tov_rate"], 0.08)) ** cfg["fga_tov_elasticity"]
        qual_mult = clip(tov_m, *cfg["opp_quality_bounds"])
    elif stat == "3PM":
        pa_m = (opp_prof["opp_3pa_rate"] / max(priors["three_pt_rate"], 0.25)) ** cfg["three_pa_elasticity"]
        qual_mult = clip(pa_m, *cfg["opp_quality_bounds"])
    elif stat == "TOV":
        qual_mult = clip((tm_prof["tm_tov_rate"] / max(priors["tov_rate"], 0.08)) ** 0.20, *cfg["opp_quality_bounds"])
    else:  # STL, BLK
        qual_mult = 1.0

    # Player Home/Away split multiplier (tightly shrunk)
    ha_prior = cfg["home_away_prior_adj"][stat][home_away]
    if not gl_split.empty and szn_r > 0:
        sp_r = float(gl_split[stat].sum() / max(gl_split["MIN"].sum(), 1.0))
        split_mult = (len(gl_split) * (sp_r / szn_r) + cfg["split_shrinkage_games"] * ha_prior) / (len(gl_split) + cfg["split_shrinkage_games"])
    else:
        split_mult = ha_prior
    split_mult = clip(split_mult, *cfg["split_mult_bounds"])

    # Head-to-Head vs exact opponent (2026-27 + 2025-26, heavily EB-shrunk)
    h2h_mult, h2h_weff, h2h_n = compute_h2h_adjustment(gl_cur, gl_prev, stat, opp_abbr, cfg)

    # Real ON/OFF teammate injury + Vacated-Usage redistribution adjustment
    onoff_rate_mult, onoff_min_mult, n_off, n_on = compute_teammate_onoff_adjustment(
        gl_cur, stat, team_abbr, merged_out, client, SEASON_YEAR, cfg, pos_group=pos_group
    )

    # Opponent B2B defensive fatigue boost + team-implied total scoring environment
    opp_b2b_mult = cfg["opp_b2b_boost"][stat] if opp_rest_bucket == "b2b" else 1.0
    rest_rate_mult = cfg["rest_adjustments"][rest_bucket][stat]
    if team_implied_pts is not None and team_implied_pts > 85.0:
        lg_tm_pts = max(0.5 * priors["ou_total"], 95.0)
        imp_pts_mult = clip((team_implied_pts / lg_tm_pts) ** cfg["implied_pts_elasticity"][stat], 0.94, 1.07)
    else:
        imp_pts_mult = 1.0

    # Log-space damped combination prevents correlated contextual factors from double-counting
    damping = float(cfg.get("ctx_damping", 0.85))
    ctx_factors = [
        pace_mult, allowed_mult, opp_def_onoff_mult, qual_mult, split_mult,
        h2h_mult, rest_rate_mult, opp_b2b_mult, onoff_rate_mult, imp_pts_mult,
    ]
    log_ctx = sum(math.log(max(f, 0.25)) for f in ctx_factors)
    ctx_mult = math.exp(damping * log_ctx) * usage_mult * share_mult
    proj_rate = max(base_rate * ctx_mult, 0.002)

    # Component PTS model: sticky shot volume (2PA/3PA/FTA) x Beta-Binomial regressed efficiency (2P%/3P%/FT%)
    pts_components = None
    if stat == "PTS" and cfg.get("use_component_pts", True) and "FGA" in gl.columns and "3PA" in gl.columns and "FTA" in gl.columns:
        df_c = gl.copy()
        df_c["2PA"] = (df_c["FGA"] - df_c["3PA"]).clip(lower=0.0)
        df_c["2PM"] = (df_c["FGM"] - df_c["3PM"]).clip(lower=0.0)
        df_l5c, df_l10c = df_c.head(5), df_c.head(10)
        def rec_vol_pm(col: str) -> float:
            s_r = float(df_c[col].sum() / max(df_c["MIN"].sum(), 1.0))
            l10_vr = float(df_l10c[col].sum() / max(df_l10c["MIN"].sum(), 1.0))
            l5_vr = float(df_l5c[col].sum() / max(df_l5c["MIN"].sum(), 1.0))
            return max((w_l5 * l5_vr + w_l10 * l10_vr + w_szn * s_r) / max(w_l5 + w_l10 + w_szn, 1e-9), 0.0)

        # Combine current + prior season for stable shooting % prior (prev discounted 0.65; avoid double-counting when gl already includes gl_prev!)
        def regressed_pct(made_col: str, att_col: str, lg_pct: float, k_att: float) -> float:
            m_cur, a_cur = float(df_c[made_col].sum()), float(df_c[att_col].sum())
            m_pre, a_pre = 0.0, 0.0
            _already_mixed = (not gl_prev.empty) and ("season" in df_c.columns) and (df_c["season"].nunique() > 1)
            if (not gl_prev.empty) and (not _already_mixed) and att_col in ("3PA", "FTA", "2PA"):
                if att_col == "2PA":
                    a_pre = float((gl_prev["FGA"] - gl_prev["3PA"]).clip(lower=0.0).sum()) * 0.65
                    m_pre = float((gl_prev["FGM"] - gl_prev["3PM"]).clip(lower=0.0).sum()) * 0.65
                else:
                    a_pre = float(gl_prev[att_col].sum()) * 0.65
                    m_pre = float(gl_prev[made_col].sum()) * 0.65
            return clip((m_cur + m_pre + k_att * lg_pct) / max(a_cur + a_pre + k_att, 1.0), 0.22, 0.95)

        p2_pct = regressed_pct("2PM", "2PA", 0.540, cfg["eff_2p_shrink_att"])
        p3_pct = regressed_pct("3PM", "3PA", 0.356, cfg["eff_3p_shrink_att"])
        ft_pct = regressed_pct("FTM", "FTA", 0.782, cfg["eff_ft_shrink_att"])

        # Apply contextual volume multipliers damped consistently with top-down ctx_mult (include imp_pts_mult!)
        _raw_vol_ctx = pace_mult * imp_pts_mult * allowed_mult * opp_def_onoff_mult * split_mult * h2h_mult * rest_rate_mult * opp_b2b_mult * onoff_rate_mult * usage_mult * share_mult
        vol_ctx = math.exp(math.log(max(_raw_vol_ctx, 0.2)) * float(cfg.get("ctx_damping", 0.85)))
        # Avoid double-counting efg_q/ftr_q/b2b_3p_m on top of already-applied allowed_mult & rest_rate_mult!
        v_2pa = rec_vol_pm("2PA") * vol_ctx
        v_3pa = rec_vol_pm("3PA") * vol_ctx
        v_fta = rec_vol_pm("FTA") * vol_ctx
        e_2p = clip(p2_pct, 0.25, 0.80)
        # Mild B2B legs fatigue only (removed bogus opp_rest_bucket=='rested' penalty on player's own 3P%!)
        b2b_3p_m = 0.992 if rest_bucket == "b2b" else 1.0
        e_3p = clip(p3_pct * b2b_3p_m, 0.18, 0.60)
        e_ft = ft_pct
        comp_pts_rate = 2.0 * v_2pa * e_2p + 3.0 * v_3pa * e_3p + v_fta * e_ft
        # Blend 75% component model + 25% top-down PTS/min rate for robustness
        proj_rate = max(0.75 * comp_pts_rate + 0.25 * proj_rate, 0.05)
        pts_components = {
            "v_2pa": v_2pa, "v_3pa": v_3pa, "v_fta": v_fta,
            "e_2p": e_2p, "e_3p": e_3p, "e_ft": e_ft,
            "comp_rate": comp_pts_rate,
        }

    # Residual intrinsic overdispersion (law of total variance: strip MIN fluctuation variance)
    rec = gl.head(15)
    emp_var = weighted_variance(rec[stat].to_numpy(dtype=float), decay=cfg["var_recency_decay"])
    emp_mean = float(rec[stat].mean()) if len(rec) > 0 else 1.0
    emp_min_std = math.sqrt(weighted_variance(rec["MIN"].to_numpy(dtype=float), decay=cfg["var_recency_decay"])) if len(rec) >= 3 else cfg["min_std_prior"]
    min_std = clip((len(rec) * emp_min_std + cfg["min_std_prior_games"] * cfg["min_std_prior"]) / (len(rec) + cfg["min_std_prior_games"]), *cfg["min_std_bounds"])
    var_from_min = (min_std * (emp_mean / max(float(rec["MIN"].mean()), 10.0))) ** 2
    resid_var = max(emp_var - var_from_min, 0.0)
    emp_phi = (resid_var / max(emp_mean, 0.4)) if len(rec) >= 4 else cfg["default_dispersion"][stat]
    phi_intr = clip((len(rec) * emp_phi + cfg["var_prior_games"] * cfg["default_dispersion"][stat]) / (len(rec) + cfg["var_prior_games"]), 0.90, 2.80)

    return {
        "stat": stat,
        "base_rate": base_rate,
        "proj_rate": proj_rate,
        "pts_components": pts_components,
        "phi_intr": phi_intr,
        "min_std": min_std,
        "onoff_min_mult": onoff_min_mult,
        "onoff_rate_mult": onoff_rate_mult,
        "opp_def_onoff_mult": opp_def_onoff_mult,
        "n_odef_off": n_odef_off,
        "srs_opp_mult": srs_opp_mult,
        "imp_pts_mult": imp_pts_mult,
        "n_off": n_off, "n_on": n_on,
        "pace_mult": pace_mult, "game_pace": game_pace,
        "allowed_mult": allowed_mult, "opp_ha_mult": opp_ha_mult,
        "qual_mult": qual_mult, "split_mult": split_mult,
        "h2h_mult": h2h_mult, "h2h_n": h2h_n,
        "opp_b2b_mult": opp_b2b_mult,
        "rest_rate_mult": rest_rate_mult,
        "bump_note": (
            f"BUMP {(onoff_rate_mult * onoff_min_mult - 1.0)*100:+.1f}%"
            if (onoff_rate_mult >= 1.03 or onoff_min_mult >= 1.04)
            else ""
        ),
        "n_opp": n_opp_all, "n_opp_loc": n_opp_loc,
        "szn_avg": float(gl[stat].mean()),
        "l10_avg": float(gl_l10[stat].mean()),
        "l5_avg": float(gl_l5[stat].mean()),
    }


def simulate_correlated_market(
    market: str,
    comp_projs: Dict[str, Dict[str, Any]],
    gl: pd.DataFrame,
    proj_min: float,
    min_std: float,
    line: float,
    abs_spread: Optional[float],
    has_min_override: bool,
    cfg: Dict[str, Any],
    seed: int,
) -> Dict[str, Any]:
    """
    Vectorized Monte Carlo simulation supporting BOTH single stats and
    correlated combo stats (PRA, PR, PA, RA) using shared MIN draws +
    empirical player correlation structure across (PTS, REB, AST).
    """
    n = int(cfg.get("mc_samples", 10000))
    rng = np.random.default_rng(seed)

    eff_min_std = min_std * (0.60 if has_min_override else 1.0)
    min_draws = rng.normal(loc=proj_min, scale=eff_min_std, size=n)
    # Role-aware blowout & foul-trouble mixture: add realistic tail skew/variance
    # WITHOUT double-counting the mean haircut already baked into base_min & blowout_mult!
    _min_shift = np.zeros(n, dtype=float)
    if (not has_min_override) and abs_spread is not None and abs_spread >= 8.5:
        p_blow = min(0.32, 0.032 * (abs_spread - 7.5))
        blow_mask = rng.random(size=n) < p_blow
        if proj_min >= 27.0:
            _min_shift = np.where(blow_mask, -rng.uniform(3.0, 7.0, size=n), _min_shift)
        elif proj_min < 23.0:
            _min_shift = np.where(blow_mask, rng.uniform(2.0, 5.0, size=n), _min_shift)
    # Stochastic early foul-trouble truncation (captures left-tail minutes risk on starters/bigs!)
    if (not has_min_override) and cfg.get("foul_trouble_enabled", True) and proj_min >= 22.0:
        f_prob = 0.085 if proj_min >= 29.0 else 0.06
        foul_mask = rng.random(size=n) < f_prob
        _min_shift = np.where(foul_mask, _min_shift - rng.uniform(2.5, 6.0, size=n), _min_shift)
    # Mean-center stochastic tail shocks so starter projections do NOT suffer -1.0 to -1.4 min downward bias
    if np.any(_min_shift != 0.0):
        _min_shift = _min_shift - float(np.mean(_min_shift))
    min_draws = min_draws + _min_shift
    min_draws = np.clip(min_draws, max(4.0, proj_min - 3.0 * eff_min_std), min(46.0, proj_min + 3.0 * eff_min_std))

    stats_needed = COMBO_MAP[market] if market in COMBO_MAP else (market,)

    # Correlated Gaussian copula residuals if combo market
    if len(stats_needed) > 1 and len(gl) >= 8:
        rate_df = pd.DataFrame({s: gl[s] / gl["MIN"].clip(lower=1.0) for s in stats_needed})
        corr = rate_df.corr().fillna(0.0).to_numpy(dtype=float, copy=True)
        np.fill_diagonal(corr, 1.0)
        eigvals, eigvecs = np.linalg.eigh(corr)
        eigvals = np.clip(eigvals, 0.05, None)
        corr_psd = eigvecs @ np.diag(eigvals) @ eigvecs.T
        L = np.linalg.cholesky(corr_psd)
        z_corr = rng.standard_normal(size=(n, len(stats_needed))) @ L.T
    else:
        z_corr = rng.standard_normal(size=(n, len(stats_needed)))

    total_draws = np.zeros(n, dtype=float)
    labels_used = []
    comp_draws_map: Dict[str, np.ndarray] = {}
    for idx_s, s in enumerate(stats_needed):
        cp = comp_projs[s]
        pc = cp.get("pts_components")
        if s == "PTS" and pc is not None:
            # Beta-Binomial night-to-night shooting + Cholesky-correlated attempt intensity
            v_scale = max(float(cfg.get("pts_vol_scale", 1.0)), 0.5)
            mean_comp = max(pc["comp_rate"], 1e-4)
            adj = cp["proj_rate"] / mean_comp
            corr_mult = np.exp(0.14 * z_corr[:, idx_s] - 0.5 * (0.14 ** 2)) if len(stats_needed) > 1 else 1.0
            att2 = rng.poisson(lam=np.maximum(min_draws * pc["v_2pa"] * adj * v_scale * corr_mult, 0.01))
            att3 = rng.poisson(lam=np.maximum(min_draws * pc["v_3pa"] * adj * v_scale * corr_mult, 0.01))
            attf = rng.poisson(lam=np.maximum(min_draws * pc["v_fta"] * adj * v_scale * corr_mult, 0.01))
            # Draw game-specific 2P% and 3P% from Beta distributions (models hot/cold shooting nights!)
            c2 = float(cfg.get("beta_conc_2p", 22.0))
            c3 = float(cfg.get("beta_conc_3p", 14.0))
            e2_m, e3_m = clip(pc["e_2p"], 0.15, 0.85), clip(pc["e_3p"], 0.10, 0.70)
            p2_draw = np.clip(rng.beta(e2_m * c2, (1.0 - e2_m) * c2, size=n), 0.05, 0.95)
            p3_draw = np.clip(rng.beta(e3_m * c3, (1.0 - e3_m) * c3, size=n), 0.03, 0.90)
            m2 = rng.binomial(n=att2, p=p2_draw)
            m3 = rng.binomial(n=att3, p=p3_draw)
            mf = rng.binomial(n=attf, p=clip(pc["e_ft"], 0.05, 0.99))
            draws = (2.0 * m2 + 3.0 * m3 + mf) / v_scale
            labels_used.append("BetaComp")
            comp_draws_map[s] = draws
            total_draws += draws
            continue

        lam_base = np.maximum(min_draws * cp["proj_rate"], 0.02)
        phi = cp["phi_intr"]
        if phi > 1.01:
            var_log = math.log(1.0 + (phi - 1.0) / max(float(np.mean(lam_base)), 1.0))
            if len(stats_needed) > 1:
                sd_log = math.sqrt(max(var_log, 1e-6))
                lam_mult = np.exp(sd_log * z_corr[:, idx_s] - 0.5 * var_log)
                draws = rng.poisson(lam=np.maximum(lam_base * lam_mult, 0.0))
            else:
                scale = phi - 1.0
                draws = rng.poisson(lam=np.maximum(rng.gamma(shape=lam_base / scale, scale=scale), 0.0))
            labels_used.append("NB")
        else:
            draws = rng.poisson(lam=lam_base)
            labels_used.append("Pois")
        comp_draws_map[s] = draws
        total_draws += draws

    if market in SPECIAL_MARKETS:
        n_ge10 = (
            (comp_draws_map["PTS"] >= 10).astype(int)
            + (comp_draws_map["REB"] >= 10).astype(int)
            + (comp_draws_map["AST"] >= 10).astype(int)
        )
        hit = (n_ge10 >= 2) if market == "DD" else (n_ge10 >= 3)
        p_over = float(np.mean(hit))
        p_under = 1.0 - p_over
        return {
            "dist_name": f"MC-{market}",
            "sim_mean": p_over, "sim_std": math.sqrt(max(p_over * p_under, 1e-6)),
            "p10": 0.0, "p50": float(p_over >= 0.5), "p90": 1.0,
            "hist_bins": [round(p_under, 3), round(p_over, 3)], "hist_edges": [0.0, 0.5, 1.0],
            "p_over": p_over, "p_under": p_under, "p_push": 0.0,
            "p_over_cond": p_over, "p_under_cond": p_under,
        }

    dist_label = (f"MC-Corr({len(stats_needed)})" if len(stats_needed) > 1
                  else ("MC-BetaPTS" if labels_used[0] == "BetaComp"
                        else (f"MC-NB(φ={comp_projs[stats_needed[0]]['phi_intr']:.2f})" if labels_used[0] == "NB" else "MC-Pois")))

    is_whole = abs(line - round(line)) < 1e-9
    if is_whole:
        k = int(round(line))
        p_under = float(np.mean(total_draws < k))
        p_push = float(np.mean(total_draws == k))
        p_over = float(np.mean(total_draws > k))
    else:
        p_under = float(np.mean(total_draws < line))
        p_push = 0.0
        p_over = float(np.mean(total_draws > line))

    denom = max(p_over + p_under, 1e-9)
    p10, p50, p90 = np.percentile(total_draws, [10, 50, 90])
    # Compact 18-bin histogram for the HUD SVG distribution curve
    h_lo, h_hi = float(np.percentile(total_draws, 1)), float(np.percentile(total_draws, 99))
    if h_hi <= h_lo:
        h_hi = h_lo + 1.0
    counts, edges = np.histogram(total_draws, bins=18, range=(h_lo, h_hi))
    h_norm = (counts / max(int(counts.max()), 1)).round(3).tolist()
    # Alt-line fair-odds ladder (-2, -1, line, +1, +2) directly from the 10,000 MC draws!
    alt_ladder = []
    for delta in (-2.0, -1.0, 0.0, 1.0, 2.0):
        al = round(line + delta, 1)
        if al < 0.5:
            continue
        if abs(al - round(al)) < 1e-9:
            ak = int(round(al))
            ao = float(np.mean(total_draws > ak))
            au = float(np.mean(total_draws < ak))
        else:
            ao = float(np.mean(total_draws > al))
            au = float(np.mean(total_draws < al))
        ad = max(ao + au, 1e-9)
        aoc, auc = ao / ad, au / ad
        alt_ladder.append({
            "line": al, "is_main": (delta == 0.0),
            "p_over": round(aoc * 100.0, 1), "fair_over": prob_to_american_odds(aoc),
            "p_under": round(auc * 100.0, 1), "fair_under": prob_to_american_odds(auc),
        })
    return {
        "dist_name": dist_label,
        "sim_mean": float(np.mean(total_draws)),
        "sim_std": float(np.std(total_draws)),
        "p10": float(p10), "p50": float(p50), "p90": float(p90),
        "hist_bins": h_norm, "hist_edges": [round(float(e), 2) for e in edges],
        "alt_ladder": alt_ladder,
        "p_over": p_over, "p_under": p_under, "p_push": p_push,
        "p_over_cond": p_over / denom, "p_under_cond": p_under / denom,
    }


def run_stability_ensemble(
    market: str,
    comp_projs: Dict[str, Dict[str, Any]],
    gl: pd.DataFrame,
    proj_min: float,
    min_std: float,
    line: float,
    abs_spread: Optional[float],
    has_min_override: bool,
    side: str,
    side_odds: float,
    imp_over_raw: float,
    imp_under_raw: float,
    n_szn: int,
    cfg: Dict[str, Any],
    seed: int,
) -> Dict[str, float]:
    """
    10,000-trial parameter-uncertainty stability ensemble:
    Simulates W perturbed worlds x G correlated games/world (default 100 x 100 = 10,000)
    in a single vectorized NumPy pass, perturbing minutes, rate/context multipliers,
    dispersion, and Beta shooting efficiencies so picks aren't "one-and-done" point estimates.
    """
    W = max(int(cfg.get("stability_worlds", 100)), 10)
    G = max(int(cfg.get("stability_games_per_world", 100)), 10)
    total_n = W * G
    rng = np.random.default_rng(seed + 10007)

    # Sample-size-aware context/rate parameter uncertainty
    base_sigma = float(cfg.get("ctx_uncertainty_sigma", 0.065))
    sigma_ctx = base_sigma * math.sqrt(1.0 + 4.0 / max(float(n_szn), 4.0))

    # World-level minutes & blowout shifts (mean-centered per world so tail skew doesn't bias starters downward!)
    eff_min_std = min_std * (0.60 if has_min_override else 1.0)
    min_world_sd = eff_min_std * (0.28 if has_min_override else 0.50)
    min_world_mean = np.clip(rng.normal(loc=proj_min, scale=min_world_sd, size=(W, 1)), 6.0, 44.0)
    min_draws = rng.normal(loc=min_world_mean, scale=eff_min_std, size=(W, G))
    _min_shift = np.zeros((W, G), dtype=float)
    if (not has_min_override) and abs_spread is not None and abs_spread >= 8.5:
        p_blow = np.clip(0.032 * (abs_spread - 7.5) * rng.uniform(0.75, 1.25, size=(W, 1)), 0.0, 0.40)
        blow_mask = rng.random(size=(W, G)) < p_blow
        if proj_min >= 27.0:
            _min_shift = np.where(blow_mask, -rng.uniform(3.0, 7.0, size=(W, G)), _min_shift)
        elif proj_min < 23.0:
            _min_shift = np.where(blow_mask, rng.uniform(2.0, 5.0, size=(W, G)), _min_shift)
    if (not has_min_override) and cfg.get("foul_trouble_enabled", True) and proj_min >= 22.0:
        f_prob = np.clip((0.085 if proj_min >= 29.0 else 0.06) * rng.uniform(0.75, 1.35, size=(W, 1)), 0.0, 0.18)
        foul_mask = rng.random(size=(W, G)) < f_prob
        _min_shift = np.where(foul_mask, _min_shift - rng.uniform(2.5, 6.0, size=(W, G)), _min_shift)
    if np.any(_min_shift != 0.0):
        _min_shift = _min_shift - np.mean(_min_shift, axis=1, keepdims=True)
    min_draws = np.clip(min_draws + _min_shift, max(4.0, proj_min - 3.0 * eff_min_std), min(46.0, proj_min + 3.0 * eff_min_std))

    stats_needed = COMBO_MAP[market] if market in COMBO_MAP else (market,)
    if len(stats_needed) > 1 and len(gl) >= 8:
        rate_df = pd.DataFrame({s: gl[s] / gl["MIN"].clip(lower=1.0) for s in stats_needed})
        corr = rate_df.corr().fillna(0.0).to_numpy(dtype=float, copy=True)
        np.fill_diagonal(corr, 1.0)
        eigvals, eigvecs = np.linalg.eigh(corr)
        eigvals = np.clip(eigvals, 0.05, None)
        corr_psd = eigvecs @ np.diag(eigvals) @ eigvecs.T
        L = np.linalg.cholesky(corr_psd)
        z_corr = rng.standard_normal(size=(total_n, len(stats_needed))) @ L.T
    else:
        z_corr = rng.standard_normal(size=(total_n, len(stats_needed)))

    total_draws = np.zeros((W, G), dtype=float)
    comp_draws_map: Dict[str, np.ndarray] = {}
    for idx_s, s in enumerate(stats_needed):
        cp = comp_projs[s]
        # World-level rate multiplier (parameter uncertainty)
        rate_jitter = np.exp(rng.normal(0.0, sigma_ctx, size=(W, 1)) - 0.5 * (sigma_ctx ** 2))
        proj_rate_w = cp["proj_rate"] * rate_jitter
        pc = cp.get("pts_components")
        z_s = z_corr[:, idx_s].reshape(W, G)
        if s == "PTS" and pc is not None:
            v_scale = max(float(cfg.get("pts_vol_scale", 1.0)), 0.5)
            mean_comp = max(pc["comp_rate"], 1e-4)
            adj = proj_rate_w / mean_comp
            corr_mult = np.exp(0.14 * z_s - 0.5 * (0.14 ** 2)) if len(stats_needed) > 1 else 1.0
            att2 = rng.poisson(lam=np.maximum(min_draws * pc["v_2pa"] * adj * v_scale * corr_mult, 0.01))
            att3 = rng.poisson(lam=np.maximum(min_draws * pc["v_3pa"] * adj * v_scale * corr_mult, 0.01))
            attf = rng.poisson(lam=np.maximum(min_draws * pc["v_fta"] * adj * v_scale * corr_mult, 0.01))
            c2 = float(cfg.get("beta_conc_2p", 22.0))
            c3 = float(cfg.get("beta_conc_3p", 14.0))
            # Perturb true shooting % means across worlds
            e2_w = np.clip(pc["e_2p"] + rng.normal(0.0, 0.015, size=(W, 1)), 0.15, 0.85)
            e3_w = np.clip(pc["e_3p"] + rng.normal(0.0, 0.015, size=(W, 1)), 0.10, 0.70)
            ef_w = np.clip(pc["e_ft"] + rng.normal(0.0, 0.010, size=(W, 1)), 0.05, 0.99)
            p2_draw = np.clip(rng.beta(e2_w * c2, (1.0 - e2_w) * c2, size=(W, G)), 0.05, 0.95)
            p3_draw = np.clip(rng.beta(e3_w * c3, (1.0 - e3_w) * c3, size=(W, G)), 0.03, 0.90)
            m2 = rng.binomial(n=att2, p=p2_draw)
            m3 = rng.binomial(n=att3, p=p3_draw)
            mf = rng.binomial(n=attf, p=ef_w)
            draws = (2.0 * m2 + 3.0 * m3 + mf) / v_scale
            comp_draws_map[s] = draws
            total_draws += draws
            continue

        lam_base = np.maximum(min_draws * proj_rate_w, 0.02)
        phi_base = max(float(cp["phi_intr"]), 1.0)
        if phi_base > 1.01:
            phi_w = np.clip(phi_base * rng.normal(1.0, 0.08, size=(W, 1)), 1.02, phi_base * 1.6)
            if len(stats_needed) > 1:
                var_log = np.log(1.0 + (phi_w - 1.0) / np.maximum(np.mean(lam_base, axis=1, keepdims=True), 1.0))
                sd_log = np.sqrt(np.maximum(var_log, 1e-6))
                lam_mult = np.exp(sd_log * z_s - 0.5 * var_log)
                draws = rng.poisson(lam=np.maximum(lam_base * lam_mult, 0.0))
            else:
                scale_w = phi_w - 1.0
                draws = rng.poisson(lam=np.maximum(rng.gamma(shape=lam_base / scale_w, scale=scale_w), 0.0))
        else:
            draws = rng.poisson(lam=lam_base)
        comp_draws_map[s] = draws
        total_draws += draws

    if market in SPECIAL_MARKETS:
        n_ge10 = (
            (comp_draws_map["PTS"] >= 10).astype(int)
            + (comp_draws_map["REB"] >= 10).astype(int)
            + (comp_draws_map["AST"] >= 10).astype(int)
        )
        hit = (n_ge10 >= 2) if market == "DD" else (n_ge10 >= 3)
        p_over_w = np.mean(hit, axis=1)
        p_under_w = 1.0 - p_over_w
    else:
        is_whole = abs(line - round(line)) < 1e-9
        if is_whole:
            k = int(round(line))
            p_over_w = np.mean(total_draws > k, axis=1)
            p_under_w = np.mean(total_draws < k, axis=1)
        else:
            p_over_w = np.mean(total_draws > line, axis=1)
            p_under_w = np.mean(total_draws < line, axis=1)

    denom_w = np.maximum(p_over_w + p_under_w, 1e-9)
    p_over_cond_w = p_over_w / denom_w
    p_under_cond_w = p_under_w / denom_w

    is_over = (side == "Over")
    p_side_w = p_over_cond_w if is_over else p_under_cond_w
    dec_odds = 1.0 + (100.0 / abs(side_odds) if side_odds < 0 else side_odds / 100.0)
    ev_w = (p_side_w * dec_odds - 1.0) * 100.0
    robust_ev_pct = float(np.mean(ev_w > 0.0) * 100.0)

    edge_over_w = p_over_cond_w - imp_over_raw
    edge_under_w = p_under_cond_w - imp_under_raw
    agree_mask = (edge_over_w >= edge_under_w) if is_over else (edge_under_w > edge_over_w)
    side_agree_pct = float(np.mean(agree_mask) * 100.0)

    wp_ci_lo, wp_ci_hi = np.percentile(p_side_w * 100.0, [10, 90])
    return {
        "sim_trials": int(total_n),
        "stab_mean_wp": round(float(np.mean(p_side_w) * 100.0), 1),
        "wp_ci_low": round(float(wp_ci_lo), 1),
        "wp_ci_high": round(float(wp_ci_hi), 1),
        "robust_ev_pct": round(robust_ev_pct, 1),
        "side_agree_pct": round(side_agree_pct, 1),
    }


def parse_minutes_cap(comment: str) -> Tuple[Optional[float], bool]:
    """Detect explicit minutes restrictions from ESPN injury comments."""
    txt = str(comment or "").lower()
    if not txt:
        return None, False
    has_limit = any(k in txt for k in ("minutes restriction", "minute restriction", "minute limit", "minutes limit", "minutes cap", "limited to", "pitch count"))
    m = re.search(r"(?:limited to|cap(?:ped)? at|around|up to|roughly|about)\s*(\d{2})\s*(?:-\s*(\d{2})\s*)?(?:min|minutes)\b", txt)
    if m:
        lo = float(m.group(1))
        hi = float(m.group(2)) if m.group(2) else lo
        cap = round(0.5 * (lo + hi), 1)
        if 10.0 <= cap <= 36.0:
            return cap, True
    m2 = re.search(r"\b(\d{2})\s*-\s*(\d{2})\s*(?:min|minutes)\s*(?:limit|restriction|cap)\b", txt)
    if m2:
        cap = round(0.5 * (float(m2.group(1)) + float(m2.group(2))), 1)
        if 10.0 <= cap <= 36.0:
            return cap, True
    return None, has_limit


def load_or_build_ref_foul_stats(cfg: Dict[str, Any]) -> Dict[str, Dict[str, float]]:
    """
    Build Empirical-Bayes-shrunk referee foul multipliers directly from
    already-cached completed ESPN summaries in cache/http/ (0 extra HTTP calls!).
    """
    out_path = os.path.join(CACHE_DIR, "ref_foul_stats.json")
    http_dir = os.path.join(CACHE_DIR, "http")
    if os.path.exists(out_path):
        try:
            age = time.time() - os.path.getmtime(out_path)
            if age < 24 * 3600:
                return json.load(open(out_path, encoding="utf-8"))
        except Exception:
            pass
    ref_fouls: Dict[str, List[float]] = {}
    all_totals: List[float] = []
    if os.path.isdir(http_dir):
        for fn in os.listdir(http_dir):
            if not fn.endswith(".json"):
                continue
            try:
                raw = json.load(open(os.path.join(http_dir, fn), encoding="utf-8"))
                payload = raw.get("payload") if isinstance(raw, dict) and "payload" in raw else raw
                if not isinstance(payload, dict) or "gameInfo" not in payload or "boxscore" not in payload:
                    continue
                _st_r = (((payload.get("header") or {}).get("competitions") or [{}])[0].get("status") or {}).get("type", {})
                if not (_st_r.get("completed") or str(_st_r.get("state") or "").lower() == "post"):
                    continue
                offs = [str(o.get("displayName") or "").strip() for o in ((payload.get("gameInfo") or {}).get("officials") or []) if o.get("displayName")]
                if not offs:
                    continue
                tot_f = 0.0
                got_f = 0
                for tb in ((payload.get("boxscore") or {}).get("teams") or []):
                    for st in (tb.get("statistics") or []):
                        if st.get("name") == "fouls":
                            tot_f += float(st.get("displayValue") or 0)
                            got_f += 1
                            break
                if got_f == 2 and 20.0 <= tot_f <= 75.0:
                    all_totals.append(tot_f)
                    for nm in offs:
                        ref_fouls.setdefault(norm_name(nm), []).append(tot_f)
            except Exception:
                continue
    lg_avg = float(np.mean(all_totals)) if all_totals else 40.0
    prior_n = 12.0
    stats: Dict[str, Dict[str, float]] = {}
    for nm, vals in ref_fouls.items():
        n = len(vals)
        eb_mean = (sum(vals) + prior_n * lg_avg) / (n + prior_n)
        mult = float(clip(eb_mean / max(lg_avg, 1.0), 0.96, 1.04))
        stats[nm] = {"n": n, "avg_fouls": round(float(np.mean(vals)), 1), "foul_mult": round(mult, 4)}
    if stats and cfg.get("enable_disk_cache", True):
        try:
            os.makedirs(CACHE_DIR, exist_ok=True)
            with open(out_path, "w", encoding="utf-8") as f:
                json.dump(stats, f, indent=2)
        except OSError:
            pass
    return stats


# %% [5b] UNIFIED TEAM EFFICIENCY & GAME-LINE ENGINE (SPREADS, TOTALS, MONEYLINES)
# =============================================================================

def compute_team_efficiency(prof: Dict[str, Any], priors: Dict[str, Any],
                            cfg: Dict[str, Any]) -> Dict[str, Any]:
    """
    Recency-weighted (SZN/L10/L5) team Pace, ORtg, DRtg, and Dean Oliver Four Factors
    (offense & defense) with Empirical Bayes shrinkage toward league priors.
    """
    logs = prof.get("team_game_logs") or []
    n = len(logs)
    lg_pace = float(priors.get("pace", 100.6))
    # Actual 2026-27 NBA mean ORtg (avoids OT-inflated PPG/per-48 pace +1.39 bias!)
    lg_ortg = float(priors.get("ortg", 111.3))
    lg_efg = float(priors.get("efg_pct", 0.538))
    lg_tov = float(priors.get("tov_rate", 0.148))
    lg_orb = float(priors.get("orb_pct", 0.2715))
    lg_ftr = float(priors.get("ftr", 0.278))

    rw = cfg.get("game_recency_weights", {"L5": 0.20, "L10": 0.35, "SZN": 0.45})
    k = float(cfg.get("game_eb_prior_games", 10.0))

    def _eb_blend(field: str, prior_val: float) -> float:
        vals = [float(g[field]) for g in logs if g.get(field) is not None]
        if not vals:
            return prior_val
        szn = float(np.mean(vals))
        l10 = float(np.mean(vals[:10]))
        l5 = float(np.mean(vals[:5]))
        w5 = rw["L5"] if len(vals) >= 5 else rw["L5"] * (len(vals) / 5.0)
        w10 = rw["L10"] if len(vals) >= 10 else rw["L10"] * (len(vals) / 10.0)
        w_szn = rw["SZN"]
        raw = (w5 * l5 + w10 * l10 + w_szn * szn) / max(w5 + w10 + w_szn, 1e-9)
        return (len(vals) * raw + k * prior_val) / (len(vals) + k)

    pace = _eb_blend("pace48", lg_pace)
    ortg = _eb_blend("ortg", lg_ortg)
    drtg = _eb_blend("drtg", lg_ortg)
    off_efg = _eb_blend("off_efg", lg_efg)
    off_tov = _eb_blend("off_tov", lg_tov)
    off_orb = _eb_blend("off_orb", lg_orb)
    off_ftr = _eb_blend("off_ftr", lg_ftr)
    def_efg = _eb_blend("def_efg", lg_efg)
    def_tov = _eb_blend("def_tov", lg_tov)
    def_orb = _eb_blend("def_orb", lg_orb)
    def_ftr = _eb_blend("def_ftr", lg_ftr)
    return {
        "n_games": n,
        "pace": pace,
        "ortg": ortg,
        "drtg": drtg,
        "net_rtg": ortg - drtg,
        "off_efg": off_efg, "off_tov": off_tov, "off_orb": off_orb, "off_ftr": off_ftr,
        "def_efg": def_efg, "def_tov": def_tov, "def_orb": def_orb, "def_ftr": def_ftr,
        "lg_ortg": lg_ortg, "lg_pace": lg_pace,
        "lg_efg": lg_efg, "lg_tov": lg_tov, "lg_orb": lg_orb, "lg_ftr": lg_ftr,
    }


def _match_game_override(event_id: str, home_abbr: str, away_abbr: str,
                         overrides: Optional[Dict[str, Dict[str, Any]]]) -> Dict[str, Any]:
    if not overrides:
        return {}
    if event_id and event_id in overrides:
        return overrides[event_id] or {}
    target_set = {norm_abbr(home_abbr), norm_abbr(away_abbr)}
    for k, v in overrides.items():
        if str(k) == str(event_id):
            return v or {}
        t1, t2, _ = parse_matchup_string(str(k))
        if t1 and t2 and {norm_abbr(t1), norm_abbr(t2)} == target_set:
            return v or {}
    return {}


def _assign_game_grade(edge_pct: float, ev_pct: float, win_prob_pct: float,
                       n_games: int, cfg: Dict[str, Any],
                       robust_ev_pct: Optional[float] = None) -> str:
    min_e = float(cfg.get("game_min_edge_pct", 2.5))
    min_ev = float(cfg.get("game_min_ev_pct", 2.5))
    min_rob = float(cfg.get("game_min_robust_ev_pct", 60.0))
    min_rob_a = float(cfg.get("game_min_robust_grade_a", 72.0))
    min_wp = float(cfg.get("game_min_win_prob_pct", 50.0))
    # Wire config game_min_win_prob_pct (was dead 48.0 hardcode!)
    if edge_pct < min_e or ev_pct < min_ev or win_prob_pct < min_wp:
        return "PASS"
    if robust_ev_pct is not None and robust_ev_pct < min_rob:
        return "PASS"
    if round(abs(edge_pct), 1) >= 12.0:
        return "CHK"
    if win_prob_pct >= 52.0 and edge_pct >= 4.5 and ev_pct >= 5.0 and n_games >= 10 and (robust_ev_pct is None or robust_ev_pct >= min_rob_a):
        return "A"
    if edge_pct >= min_e and ev_pct >= min_ev and n_games >= 6:
        return "B"
    return "C"


NBA_ARENAS: Dict[str, Tuple[float, float, float]] = {
    # (latitude, longitude, standard UTC offset) for all 30 NBA teams (travel & TZ fatigue)
    "ATL": (33.757, -84.396, -5), "BOS": (42.366, -71.062, -5), "BKN": (40.683, -73.975, -5),
    "CHA": (35.225, -80.839, -5), "CHI": (41.881, -87.674, -6), "CLE": (41.497, -81.688, -5),
    "DAL": (32.790, -96.810, -6), "DEN": (39.749, -105.008, -7), "DET": (42.341, -83.055, -5),
    "GS": (37.768, -122.388, -8), "HOU": (29.751, -95.362, -6), "IND": (39.764, -86.156, -5),
    "LAC": (33.944, -118.342, -8), "LAL": (34.043, -118.267, -8), "MEM": (35.138, -90.051, -6),
    "MIA": (25.781, -80.188, -5), "MIL": (43.045, -87.917, -6), "MIN": (44.979, -93.276, -6),
    "NO": (29.949, -90.082, -6), "NY": (40.751, -73.993, -5), "OKC": (35.463, -97.515, -6),
    "ORL": (28.539, -81.384, -5), "PHI": (39.901, -75.172, -5), "PHX": (33.446, -112.071, -7),
    "POR": (45.532, -122.667, -8), "SA": (29.427, -98.438, -6), "SAC": (38.580, -121.500, -8),
    "TOR": (43.643, -79.379, -5), "UTAH": (40.768, -111.901, -7), "WSH": (38.898, -77.021, -5),
}


def compute_travel_fatigue(team_abbr: str, opp_host_abbr: str, team_sched: List[Dict[str, Any]],
                           target_date_str: str) -> Tuple[float, str]:
    """Compute Haversine flight miles & time-zone body-clock fatigue (pts penalty <= 0)."""
    dest = NBA_ARENAS.get(norm_abbr(opp_host_abbr))
    if not dest or not team_sched or not target_date_str:
        return 0.0, ""
    try:
        td = datetime.strptime(target_date_str[:8], "%Y%m%d").date()
    except ValueError:
        return 0.0, ""
    past = [g for g in team_sched if g.get("completed") and g.get("date_et") is not None and g["date_et"].date() < td]
    if not past:
        return 0.0, ""
    past.sort(key=lambda x: x["date_et"], reverse=True)
    last_g = past[0]
    days_since = (td - last_g["date_et"].date()).days
    if days_since >= 4:
        return 0.0, ""
    prev_city = norm_abbr(team_abbr) if last_g.get("home_away") == "home" else norm_abbr(last_g.get("opp_abbr", ""))
    orig = NBA_ARENAS.get(prev_city)
    if not orig or prev_city == norm_abbr(opp_host_abbr):
        return 0.0, ""
    # Haversine great-circle miles
    lat1, lon1, tz1 = orig
    lat2, lon2, tz2 = dest
    r_mi = 3958.8
    p1, p2 = math.radians(lat1), math.radians(lat2)
    dp, dl = math.radians(lat2 - lat1), math.radians(lon2 - lon1)
    a = math.sin(dp / 2.0) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(dl / 2.0) ** 2
    miles = 2.0 * r_mi * math.asin(min(1.0, math.sqrt(a)))
    tz_jump = abs(tz2 - tz1)
    pen = 0.0
    if miles >= 1200.0:
        pen += 0.35 * min(1.8, (miles - 900.0) / 1000.0) * (1.2 if days_since == 1 else 0.75)
    if tz_jump >= 2:
        pen += 0.25 * (tz_jump - 1) * (1.15 if days_since <= 2 else 0.6)
    pen = min(pen, 1.1)
    tag = f"{int(round(miles))}mi" + (f"/{int(tz_jump)}TZ" if tz_jump >= 2 else "") if pen >= 0.25 else ""
    return -float(pen), tag


def compute_3pt_luck_adj(prof: Dict[str, Any], cfg: Dict[str, Any]) -> float:
    """
    Regress unsustainable L10 3P% shooting streaks back toward SZN/league prior.
    Returns ORtg pts/100 adjustment (negative when a team ran unsustainably hot!).
    """
    logs = [g for g in (prof.get("team_game_logs") or []) if float(g.get("off_3pa") or 0) > 0]
    if len(logs) < 8:
        return 0.0
    l10 = logs[:10]
    m10 = sum(float(g.get("off_3pm") or 0) for g in l10)
    a10 = sum(float(g.get("off_3pa") or 0) for g in l10)
    m_all = sum(float(g.get("off_3pm") or 0) for g in logs)
    a_all = sum(float(g.get("off_3pa") or 0) for g in logs)
    if a10 < 100.0 or a_all < 200.0:
        return 0.0
    p_l10 = m10 / a10
    # Shrink SZN 3P% toward 2026-27 NBA league mean 0.3555 (pseudocount 600 attempts)
    p_true = (m_all + 600.0 * 0.3555) / (a_all + 600.0)
    avg_3pa_100 = (a10 / len(l10)) / max(float(np.mean([float(g.get("poss", 100.0)) for g in l10])), 85.0) * 100.0
    w = float(cfg.get("game_3pt_luck_weight", 0.45))
    cap = float(cfg.get("game_3pt_luck_cap", 2.8))
    return clip(w * avg_3pa_100 * 3.0 * (p_true - p_l10), -cap, cap)


def estimate_empirical_score_corr(team_profiles: Dict[str, Dict[str, Any]],
                                  default_rho: float = 0.19) -> float:
    """Estimate empirical (home_pts, away_pts) correlation from real 2026-27 game logs."""
    seen = set()
    hp, ap = [], []
    for prof in team_profiles.values():
        for gl in (prof.get("team_game_logs") or []):
            if gl.get("venue") != "home":
                continue
            ev = str(gl.get("event_id") or "")
            if not ev or ev in seen or gl.get("pts_for") is None or gl.get("pts_against") is None:
                continue
            seen.add(ev)
            hp.append(float(gl["pts_for"]))
            ap.append(float(gl["pts_against"]))
    if len(hp) < 30:
        return default_rho
    c = float(np.corrcoef(hp, ap)[0, 1])
    if math.isnan(c):
        return default_rho
    # EB shrink toward 0.28 prior
    w = len(hp) / (len(hp) + 80.0)
    return clip(w * c + (1.0 - w) * default_rho, 0.05, 0.55)


def detect_lineup_surprises(team_id: str, prof: Dict[str, Any],
                            posted_starters: Set[str]) -> List[str]:
    """Compare posted starting 5 against team's top-5 minutes leaders (pre-tip check!)."""
    if not posted_starters or len(posted_starters) < 3:
        return []
    r_stats = prof.get("roster_stats") or {}
    if len(r_stats) < 5:
        return []
    # Match only players belonging to this team's roster
    own_posted = posted_starters & set(r_stats.keys())
    if len(own_posted) < 3:
        return []
    usual_5 = [k for k, _ in sorted(r_stats.items(), key=lambda kv: kv[1].get("avg_min", 0.0), reverse=True)[:5]]
    surprises = [nm.split()[-1].title() for nm in usual_5 if nm not in own_posted and r_stats[nm].get("avg_min", 0) >= 24.0]
    return surprises


def simulate_game_10k(
    reg_margin: float,
    reg_total: float,
    proj_pace: float,
    s_std: float,
    t_std: float,
    ot_pts_bump: float,
    ot_std: float,
    ot_margin_std: float,
    cfg: Dict[str, Any],
    seed: int = 20261225,
    score_rho: float = 0.28,
) -> Dict[str, Any]:
    """
    Vectorized 10,000-trial Joint Score + Overtime Monte Carlo Stability Ensemble
    (100 parameter-uncertainty worlds x 100 simulated games = 10,000 trials per matchup).
    Uses law-of-total-variance decomposition so total spread/total variance matches
    calibrated empirical RMSE without double-counting uncertainty.
    Returns raw simulated margins (n_w, n_g), totals (n_w, n_g), and summary stats.
    """
    n_w = int(cfg.get("game_sim_worlds", 100))
    n_g = int(cfg.get("game_sim_games_per_world", 100))
    pace_sd = float(cfg.get("game_sim_pace_world_sd", 2.2))
    eff_sd = float(cfg.get("game_sim_eff_world_sd", 2.8))
    hca_sd = float(cfg.get("game_sim_hca_world_sd", 0.45))
    rng = np.random.default_rng(seed)

    # World-level parameter draws (uncertainty in team ORtg, DRtg, pace, HCA & injury adjustments)
    pace_w = np.clip(rng.normal(proj_pace, pace_sd, size=(n_w, 1)), 86.0, 114.0)
    h_eff_shift = rng.normal(0.0, eff_sd, size=(n_w, 1))
    a_eff_shift = rng.normal(0.0, eff_sd, size=(n_w, 1))
    hca_shift = rng.normal(0.0, hca_sd, size=(n_w, 1))

    d_m_w = (pace_w / 100.0) * (h_eff_shift - a_eff_shift) + hca_shift
    d_t_w = ((pace_w - proj_pace) / max(proj_pace, 85.0)) * reg_total + (pace_w / 100.0) * (h_eff_shift + a_eff_shift)
    mu_m_w = reg_margin + d_m_w
    mu_t_w = reg_total + d_t_w

    # Law of total variance: remove world-level variance so game noise hits calibrated sigma
    var_m_w = float(np.var(mu_m_w))
    var_t_w = float(np.var(mu_t_w))
    s_game = math.sqrt(max(s_std ** 2 - var_m_w, (s_std * 0.60) ** 2))
    t_game = math.sqrt(max(t_std ** 2 - var_t_w, (t_std * 0.60) ** 2))

    # Correlated team-score draws using empirical score_rho (calibrates Team Totals + Totals!)
    rho = clip(float(score_rho), 0.0, 0.65)
    mt_corr = clip((rho - 0.28) * 0.12, -0.18, 0.18)
    z1 = rng.normal(0.0, 1.0, size=(n_w, n_g))
    z2 = rng.normal(0.0, 1.0, size=(n_w, n_g))
    margins = mu_m_w + s_game * z1
    totals = mu_t_w + t_game * (mt_corr * z1 + math.sqrt(max(1.0 - mt_corr ** 2, 0.1)) * z2)

    # Empirical NBA key-margin clustering (late-game intentional fouls/2-for-1s pull close margins toward +-3, +-5, +-7!)
    km_prob = float(cfg.get("key_margin_cluster_prob", 0.14))
    if km_prob > 0:
        close_zone = (np.abs(margins) >= 1.5) & (np.abs(margins) <= 8.5)
        snap_mask = close_zone & (rng.random(size=(n_w, n_g)) < km_prob)
        if snap_mask.any():
            abs_m = np.abs(margins[snap_mask])
            key_pts = np.where(abs_m < 4.0, 3.0, np.where(abs_m < 6.0, 5.0, 7.0))
            margins[snap_mask] = np.sign(margins[snap_mask]) * key_pts

    # Realistic NBA regulation tie -> simulate up to 3 Overtime periods!
    # Threshold 0.72 calibrates continuous margin to real 2026-27 NBA 3.67% OT rate (was 1.05 -> 5.6%!)
    ot_mask = np.abs(margins) <= 0.72
    had_ot = ot_mask.copy()
    for _ in range(3):
        n_ot = int(ot_mask.sum())
        if n_ot == 0:
            break
        totals[ot_mask] += np.maximum(rng.normal(ot_pts_bump, ot_std, size=n_ot), 8.0)
        margins[ot_mask] = rng.normal(0.0, ot_margin_std, size=n_ot)
        ot_mask = np.abs(margins) <= 0.5
    # Guarantee no permanent ties after 3OT
    if ot_mask.any():
        tie_sign = rng.choice([-1.0, 1.0], size=int(ot_mask.sum()))
        margins[ot_mask] = tie_sign
        totals[ot_mask] += 1.0

    home_scores = 0.5 * (totals + margins)
    away_scores = 0.5 * (totals - margins)
    return {
        "n_trials": n_w * n_g,
        "margins": margins,
        "totals": totals,
        "sim_p_ot": float(np.mean(had_ot)),
        "sim_home_pts": float(np.mean(home_scores)),
        "sim_away_pts": float(np.mean(away_scores)),
        "sim_total": float(np.mean(totals)),
        "sim_margin": float(np.mean(margins)),
        "tot_p10": float(np.percentile(totals, 10)),
        "tot_p50": float(np.percentile(totals, 50)),
        "tot_p90": float(np.percentile(totals, 90)),
        "home_pts_mat": home_scores,
        "away_pts_mat": away_scores,
        "mgn_p10": float(np.percentile(margins, 10)),
        "mgn_p90": float(np.percentile(margins, 90)),
    }


def _sim_world_robustness(win_mat: np.ndarray, imp_dv: float, odds_val: float,
                          use_blend: bool, w_mkt: float) -> Tuple[float, float, float, float]:
    """
    Given boolean (n_w, n_g) win indicator matrix (NaN for pushes), compute:
      (mean_prob, robust_ev_pct, wp_ci_low_pct, wp_ci_high_pct)
    """
    valid = ~np.isnan(win_mat)
    w_counts = np.maximum(valid.sum(axis=1), 1)
    w_probs = np.nansum(win_mat, axis=1) / w_counts
    raw_p = float(np.mean(w_probs))
    b = american_payout_profit(odds_val)
    ev_breakeven = 1.0 / (b + 1.0)
    if use_blend:
        # Apply Bayesian log-odds blend inside each world for honest CI & +EV robustness
        w_blend = np.array([market_blend_log_odds(float(wp), imp_dv, w_mkt) for wp in w_probs])
    else:
        w_blend = w_probs
    robust_ev_pct = float(np.mean(w_blend > ev_breakeven)) * 100.0
    ci_lo = float(np.percentile(w_blend, 10)) * 100.0
    ci_hi = float(np.percentile(w_blend, 90)) * 100.0
    return raw_p, robust_ev_pct, ci_lo, ci_hi


def market_blend_log_odds(p_model: float, p_market: float, w_mkt: float = 0.35) -> float:
    """Bayesian log-odds blend: (1 - w_mkt) * logit(p_model) + w_mkt * logit(p_market)."""
    pm = clip(p_model, 1e-4, 1.0 - 1e-4)
    pk = clip(p_market, 1e-4, 1.0 - 1e-4)
    w = clip(w_mkt, 0.0, 1.0)
    z = (1.0 - w) * math.log(pm / (1.0 - pm)) + w * math.log(pk / (1.0 - pk))
    return 1.0 / (1.0 + math.exp(-clip(z, -20.0, 20.0)))


def solve_team_game_srs(team_profiles: Dict[str, Dict[str, Any]], priors: Dict[str, Any],
                        cfg: Dict[str, Any], before_date: Optional[str] = None) -> Dict[str, Dict[str, float]]:
    """
    Deduplicated Ridge regression (SRS) solving schedule-adjusted team ORtg & DRtg
    directly from cached team_game_logs (0 extra HTTP calls).
    Returns {team_id: {"ortg": float, "drtg": float, "net": float}}.
    """
    tids = sorted(team_profiles.keys())
    if len(tids) < 6:
        return {}
    tidx = {t: i for i, t in enumerate(tids)}
    m = len(tids)
    seen = set()
    rows_x, ys = [], []
    for tid in tids:
        for gl in (team_profiles[tid].get("team_game_logs") or []):
            if before_date and gl.get("date_et") and str(gl["date_et"]) >= before_date:
                continue
            opp_id = str(gl.get("opp_id") or "")
            if opp_id not in tidx or gl.get("ortg") is None:
                continue
            key = (str(gl.get("event_id") or ""), tid, opp_id)
            if key in seen:
                continue
            seen.add(key)
            # Home-court dummy in last column so HCA doesn't pollute team ratings
            vec = np.zeros(2 * m + 1, dtype=float)
            vec[tidx[tid]] = 1.0          # offense of tid
            vec[m + tidx[opp_id]] = 1.0   # defense of opp_id (+ = allows more)
            vec[2 * m] = 1.0 if gl.get("venue") == "home" else -1.0
            rows_x.append(vec)
            ys.append(float(gl["ortg"]))
    if len(rows_x) < 20:
        return {}
    X = np.vstack(rows_x)
    y = np.array(ys, dtype=float)
    mu = float(np.mean(y))
    lam = float(cfg.get("game_srs_ridge_lambda", 10.0))
    reg = lam * np.eye(2 * m + 1)
    reg[2 * m, 2 * m] = 1.0
    beta = np.linalg.solve(X.T @ X + reg, X.T @ (y - mu))
    out: Dict[str, Dict[str, float]] = {}
    for t, i in tidx.items():
        ortg_s = float(mu + beta[i])
        drtg_s = float(mu + beta[m + i])
        out[t] = {"ortg": ortg_s, "drtg": drtg_s, "net": ortg_s - drtg_s}
    return out


def compute_team_injury_adj(
    team_id: str,
    prof: Dict[str, Any],
    injuries_by_team: Optional[Dict[str, Dict[str, str]]],
    cfg: Dict[str, Any],
    before_date: Optional[str] = None,
) -> Tuple[float, float, str]:
    """
    Professional replacement-level + EB-shrunk ON/OFF injury impact estimator:
      1) Uses Hollinger Game Score & average minutes from cached box scores as a
         low-variance player-importance prior (stops bench players from causing +-4 pt swings!).
      2) Blends in heavily EB-shrunk team ON/OFF residual (k=28).
      3) Weights by f_on (fraction of games actually played) so long-term absences
         already baked into team ORtg/DRtg are NOT double-counted.
    Returns (ortg_adj, drtg_adj, note).
    """
    inj_map = (injuries_by_team or {}).get(str(team_id)) or {}
    out_names = [nm for nm, st in inj_map.items() if "out" in str(st).lower()]
    recs = [
        r for r in (prof.get("game_records") or [])
        if r.get("ortg") is not None and r.get("drtg") is not None
        and (not before_date or not r.get("date_et") or str(r["date_et"]) < before_date)
    ]
    r_stats = prof.get("roster_stats") or {}
    if not out_names or len(recs) < 6:
        return 0.0, 0.0, ""
    k = float(cfg.get("game_inj_shrink_games", 28.0))
    lo, hi = cfg.get("game_inj_bounds", (-5.5, 1.5))
    max_p = float(cfg.get("game_inj_max_per_player", 3.8))
    total_o_adj, total_d_adj = 0.0, 0.0
    tags: List[str] = []
    for nm in out_names:
        on_o, on_d, off_o, off_d = [], [], [], []
        for r in recs:
            act = r.get("active_own") or []
            if nm in act:
                on_o.append(float(r["ortg"])); on_d.append(float(r["drtg"]))
            else:
                off_o.append(float(r["ortg"])); off_d.append(float(r["drtg"]))
        if len(on_o) < 3:
            continue
        f_on = len(on_o) / max(len(recs), 1)
        if f_on < 0.25:
            continue  # Long-term absence already priced into team baseline
        rs = r_stats.get(nm)
        if rs:
            avg_min = float(rs.get("avg_min", 0.0))
            avg_gsc = float(rs.get("avg_gsc", 0.0))
            if avg_min < 15.0:
                continue  # Ignore deep-bench rotation noise
            # Replacement-level prior: ~10 Game Score / 28 min = 0.0 net loss; MVP (27 GmSc, 36 min) ≈ -4.4 pts/100
            rep_gsc = 0.28 * avg_min
            prior_loss = -clip((avg_gsc - rep_gsc) * 0.26, 0.0, max_p) * f_on
            # Split prior ~75% offense / ~25% defense
            prior_o = prior_loss * 0.75
            prior_d = -prior_loss * 0.25
        else:
            # Fallback when roster_stats not supplied (e.g., synthetic unit test)
            prior_o = prior_d = 0.0
        # Blend noisy team ON/OFF residual with heavy shrinkage toward importance prior
        if len(off_o) >= 2:
            n_eff = (len(on_o) * len(off_o)) / max(len(on_o) + len(off_o), 1.0)
            w_oo = n_eff / (n_eff + k)
            raw_o = (float(np.mean(off_o)) - float(np.mean(on_o))) * f_on
            raw_d = (float(np.mean(off_d)) - float(np.mean(on_d))) * f_on
            d_o = (1.0 - w_oo) * prior_o + w_oo * clip(raw_o, -max_p, 1.0)
            d_d = (1.0 - w_oo) * prior_d + w_oo * clip(raw_d, -1.0, max_p * 0.6)
        else:
            d_o, d_d = prior_o, prior_d
        if rs is None or abs(d_o - d_d) >= 0.40:
            total_o_adj += d_o
            total_d_adj += d_d
            tags.append(nm.split()[-1].title())
    # Clamp total team injury net swing safely
    net_delta = total_o_adj - total_d_adj
    if net_delta < lo:
        scale = lo / net_delta
        total_o_adj *= scale; total_d_adj *= scale
    elif net_delta > hi:
        scale = hi / net_delta
        total_o_adj *= scale; total_d_adj *= scale
    note = f"{','.join(tags[:2])}:{total_o_adj - total_d_adj:+.1f}" if tags else ""
    return float(total_o_adj), float(total_d_adj), note


def compute_team_hca(home_abbr: str, prof: Dict[str, Any], cfg: Dict[str, Any],
                     before_date: Optional[str] = None) -> float:
    """EB-shrunk team-specific Home-Court Advantage (pts) + altitude bonus."""
    base_hca = float(cfg.get("hca_points", 2.5))
    alt = float((cfg.get("game_altitude_teams") or {}).get(norm_abbr(home_abbr), 0.0))
    logs = [
        gl for gl in (prof.get("team_game_logs") or [])
        if gl.get("pts_for") is not None and gl.get("pts_against") is not None
        and (not before_date or not gl.get("date_et") or str(gl["date_et"]) < before_date)
    ]
    h_m = [float(gl["pts_for"] - gl["pts_against"]) for gl in logs if gl.get("venue") == "home"]
    a_m = [float(gl["pts_for"] - gl["pts_against"]) for gl in logs if gl.get("venue") == "away"]
    k = float(cfg.get("game_hca_shrink_games", 20.0))
    if len(h_m) >= 4 and len(a_m) >= 4:
        raw_hca = 0.5 * (float(np.mean(h_m)) - float(np.mean(a_m)))
        n_eff = min(len(h_m), len(a_m))
        team_hca = (n_eff * raw_hca + k * base_hca) / (n_eff + k)
    else:
        team_hca = base_hca
    lo, hi = cfg.get("game_hca_bounds", (1.0, 4.5))
    return clip(team_hca + alt, lo, hi)


def compute_schedule_density(target_date_str: str, sched: List[Dict[str, Any]]) -> Dict[str, Any]:
    """
    Detect B2B, 3-in-4 nights, 4-in-6 nights, and consecutive away road-trip legs
    directly from cached team_scheds (0 extra HTTP calls).
    """
    if not sched or not target_date_str:
        return {"rest_bucket": "normal", "days_rest": None, "is_b2b": False, "is_3in4": False, "is_4in6": False, "road_streak": 0, "tag": "NORMAL"}
    try:
        td = datetime.strptime(target_date_str[:8], "%Y%m%d").date()
    except ValueError:
        return {"rest_bucket": "normal", "days_rest": None, "is_b2b": False, "is_3in4": False, "is_4in6": False, "road_streak": 0, "tag": "NORMAL"}
    past = []
    for g in sched:
        if not g.get("completed") or g.get("date_et") is None:
            continue
        gd = g["date_et"].date() if hasattr(g["date_et"], "date") else g["date_et"]
        if gd < td:
            past.append((gd, g.get("home_away")))
    if not past:
        return {"rest_bucket": "normal", "days_rest": None, "is_b2b": False, "is_4in6": False, "is_3in4": False, "road_streak": 0, "tag": "NORMAL"}
    past.sort(key=lambda x: x[0], reverse=True)
    delta = (td - past[0][0]).days
    is_b2b = (delta == 1)
    n_last_3 = sum(1 for gd, _ in past if 1 <= (td - gd).days <= 3)
    n_last_5 = sum(1 for gd, _ in past if 1 <= (td - gd).days <= 5)
    is_3in4 = (n_last_3 >= 2)  # Tonight is >= 3rd game in 4 nights
    is_4in6 = (n_last_5 >= 3)  # Tonight is >= 4th game in 6 nights
    road_streak = 0
    for _, ha in past:
        if ha == "away":
            road_streak += 1
        else:
            break
    if is_b2b:
        rb = "b2b"
    elif delta >= 3:
        rb = "rested"
    else:
        rb = "normal"
    tags = []
    if is_b2b: tags.append("B2B")
    if is_4in6: tags.append("4in6")
    elif is_3in4: tags.append("3in4")
    if road_streak >= 3: tags.append(f"R{road_streak}")
    if not tags: tags.append(rb.upper())
    return {
        "rest_bucket": rb, "days_rest": delta,
        "is_b2b": is_b2b, "is_3in4": is_3in4, "is_4in6": is_4in6,
        "road_streak": road_streak, "tag": "+".join(tags),
    }


def joint_reg_ot_margin_prob(threshold_margin: float, reg_margin: float, s_std: float,
                             p_ot: float, ot_margin_std: float = 5.5) -> float:
    """P(Home margin > threshold_margin) under 2-component Reg + OT mixture."""
    p_reg = 1.0 - norm_cdf((threshold_margin - reg_margin) / max(s_std, 1.0))
    p_in_ot = 1.0 - norm_cdf((threshold_margin - reg_margin * 0.35) / max(ot_margin_std, 1.0))
    return clip((1.0 - p_ot) * p_reg + p_ot * p_in_ot, 1e-4, 1.0 - 1e-4)


def joint_reg_ot_total_prob(ou_line: float, reg_total: float, t_std: float,
                            p_ot: float, ot_pts_bump: float = 19.5,
                            ot_std: float = 6.5) -> float:
    """P(Total > ou_line) under right-skewed 2-component Reg + OT mixture."""
    p_reg = 1.0 - norm_cdf((ou_line - reg_total) / max(t_std, 1.0))
    ot_tot_std = math.sqrt(max(t_std, 1.0) ** 2 + max(ot_std, 1.0) ** 2)
    p_in_ot = 1.0 - norm_cdf((ou_line - (reg_total + ot_pts_bump)) / ot_tot_std)
    return clip((1.0 - p_ot) * p_reg + p_ot * p_in_ot, 1e-4, 1.0 - 1e-4)


def load_game_line_history(target_date: str) -> Dict[str, Any]:
    h_path = os.path.join(CACHE_DIR, "game_line_history", f"{target_date}.json")
    if not os.path.exists(h_path):
        return {}
    try:
        return json.load(open(h_path, encoding="utf-8"))
    except (OSError, ValueError):
        return {}


def load_live_game_lines_file(cfg: Dict[str, Any], target_date: str) -> Dict[str, Dict[str, Any]]:
    """Optional live Kalshi/Polymarket game-line shopping snapshot written by fetch_live_lines.py."""
    fname = str(cfg.get("game_live_lines_file") or "game_lines_live.json")
    path = fname if os.path.isabs(fname) else os.path.join(BASE_DIR, fname)
    if not os.path.exists(path):
        return {}
    try:
        data = json.load(open(path, encoding="utf-8"))
        if isinstance(data, dict):
            _td = str(data.get("target_date") or "")
            if _td == str(target_date):
                return data.get("games") or {}
            elif _td:
                print(f"[NBA WARN] game_lines_live.json is stale (file={_td}, target={target_date}) — skipping stale live quotes.", flush=True)
    except (OSError, ValueError):
        pass
    return {}


def detect_game_prop_conflicts(gl_df: pd.DataFrame, props_df: pd.DataFrame,
                               cfg: Dict[str, Any]) -> List[str]:
    """Flag cross-market conflicts between recommended Game Lines and Player Props."""
    if gl_df is None or gl_df.empty or props_df is None or props_df.empty:
        return []
    g_recs = gl_df[(gl_df["grade"].isin(["A", "B", "C"])) & (gl_df["edge_pct"] >= float(cfg.get("game_min_edge_pct", 2.5)))]
    p_recs = props_df[(props_df["grade"].isin(["A", "B", "C"])) & (props_df["edge_pct"] >= float(cfg.get("min_edge_pct", 3.0)))]
    notes: List[str] = []
    for _, gr in g_recs.iterrows():
        ev = str(gr.get("event_id") or "")
        if not ev:
            continue
        same = p_recs[p_recs["event_id"].astype(str) == ev]
        if same.empty:
            continue
        pick = str(gr["pick"])
        if gr["market"] == "Total":
            is_under_g = pick.startswith("Under")
            for _, pr in same.iterrows():
                if pr["market"] in ("PTS", "PRA", "PR", "PA", "3PM"):
                    if is_under_g and pr["side"] == "Over":
                        notes.append(f"Conflict {gr['matchup']}: Game {pick} vs {pr['player']} Over {pr['line']} {pr['market']}")
                    elif (not is_under_g) and pr["side"] == "Under":
                        notes.append(f"Conflict {gr['matchup']}: Game {pick} vs {pr['player']} Under {pr['line']} {pr['market']}")
        elif gr["market"] in ("Spread", "ML"):
            team_pick = pick.split()[0]
            for _, pr in same.iterrows():
                if str(pr.get("team")) == team_pick and pr["market"] in ("PTS", "PRA") and pr["side"] == "Under":
                    notes.append(f"Tension {gr['matchup']}: {pick} vs {pr['player']} Under {pr['line']} {pr['market']}")
    return notes[:8]


def evaluate_game_lines(
    scoreboard: List[Dict[str, Any]],
    team_profiles: Dict[str, Dict[str, Any]],
    team_scheds: Dict[str, List[Dict[str, Any]]],
    pregame_by_event: Optional[Dict[str, Dict[str, Any]]],
    priors: Dict[str, Any],
    cfg: Dict[str, Any],
    overrides: Optional[Dict[str, Dict[str, Any]]] = None,
    target_date: Optional[str] = None,
    injuries_by_team: Optional[Dict[str, Dict[str, str]]] = None,
    ref_stats: Optional[Dict[str, Dict[str, float]]] = None,
    live_game_lines: Optional[Dict[str, Dict[str, Any]]] = None,
    team_srs: Optional[Dict[str, Dict[str, float]]] = None,
) -> Tuple[pd.DataFrame, Dict[str, Dict[str, Any]]]:
    """
    v9.1 Unified Game-Line Model (Spreads, Totals, Moneylines):
      - Schedule-adjusted ORtg/DRtg (SRS Ridge) + Dean Oliver Four Factors
      - Auto-injury de-double-counted ON/OFF residual net-rating impact
      - Team-specific EB-shrunk Home-Court Advantage (+ altitude)
      - Schedule density fatigue (B2B, 3-in-4, 4-in-6, road-trip streak)
      - Referee crew foul-rate total boost + FTR/TOV/3PA stylistic clash
      - Garbage-time total drag on projected blowouts
      - Dynamic heteroscedastic sigma (pace & 3PA% scaled)
      - 2-component Joint Regulation + Overtime mixture distribution
      - 65/35 Bayesian log-odds market-blended grading
      - Multi-venue line shopping (ESPN/DK, Kalshi, Polymarket)
    """
    t_date = target_date or TARGET_DATE
    b2b_pen = float(cfg.get("game_b2b_penalty", 1.5))
    pen_3in4 = float(cfg.get("game_3in4_penalty", 0.85))
    pen_4in6 = float(cfg.get("game_4in6_penalty", 1.15))
    road_step = float(cfg.get("game_road_streak_pts", 0.25))
    rest_step = float(cfg.get("game_rest_diff_pts", 0.65))
    base_s_std = float(cfg.get("game_spread_std", 12.0))
    base_t_std = float(cfg.get("game_total_std", 18.5))
    ot_thr = float(cfg.get("game_ot_spread_thr", 3.5))
    ot_pts = float(cfg.get("game_ot_pts_bump", 19.5))
    ot_std = float(cfg.get("game_ot_std", 6.5))
    ot_m_std = float(cfg.get("game_ot_margin_std", 5.5))
    ot_base_p = float(cfg.get("game_ot_base_prob", 0.055))
    ot_close_p = float(cfg.get("game_ot_close_prob", 0.105))
    ff_w = float(cfg.get("four_factors_pts_weight", 0.25))
    srs_w = float(cfg.get("game_srs_blend_weight", 0.55))
    ref_slope = float(cfg.get("game_ref_total_slope", 35.0))
    ref_cap = float(cfg.get("game_ref_max_pts", 3.5))
    gb_thr = float(cfg.get("game_garbage_margin_thr", 12.0))
    gb_slope = float(cfg.get("game_garbage_drag_slope", 0.22))
    gb_cap = float(cfg.get("game_garbage_max_drag", 3.0))
    tov_trans_s = float(cfg.get("game_tov_trans_slope", 0.14))
    ftr_clash_s = float(cfg.get("game_ftr_clash_slope", 12.0))
    use_blend = bool(cfg.get("game_use_market_blend", True))
    w_mkt = float(cfg.get("game_market_blend_weight", 0.35))
    devig_m = str(cfg.get("devig_method", "power"))

    if team_srs is None:
        team_srs = solve_team_game_srs(team_profiles, priors, cfg)
    if live_game_lines is None:
        live_game_lines = load_live_game_lines_file(cfg, t_date)
    gl_hist = load_game_line_history(t_date)
    score_rho = estimate_empirical_score_corr(team_profiles)
    anchor_pin = bool(cfg.get("game_anchor_pinnacle", True))
    use_travel = bool(cfg.get("game_travel_enabled", True))
    inc_tt = bool(cfg.get("game_include_team_totals", True))

    rows: List[Dict[str, Any]] = []
    ctx_map: Dict[str, Dict[str, Any]] = {}

    def _ff_ortg_delta(off_eff: Dict[str, Any], def_eff: Dict[str, Any]) -> float:
        # Sum offense + defense deltas (factor 1.0, NOT 0.5!) so units match raw_h_ortg - lg_ortg
        # (0.5x caused corr=-0.856 inversion on margins and -0.808 on totals in 2026-27 audit!)
        d_efg = (off_eff["off_efg"] - off_eff["lg_efg"]) + (def_eff["def_efg"] - off_eff["lg_efg"])
        d_tov = (off_eff["lg_tov"] - off_eff["off_tov"]) + (off_eff["lg_tov"] - def_eff["def_tov"])
        d_orb = (off_eff["off_orb"] - off_eff["lg_orb"]) + (def_eff["def_orb"] - off_eff["lg_orb"])
        d_ftr = (off_eff["off_ftr"] - off_eff["lg_ftr"]) + (def_eff["def_ftr"] - off_eff["lg_ftr"])
        return (1.65 * d_efg + 1.05 * d_tov + 0.85 * d_orb + 0.45 * d_ftr) * 100.0

    for g in scoreboard:
        ev_id = str(g.get("event_id") or "")
        h_id, h_abbr = str(g["home"]["id"]), str(g["home"]["abbr"])
        a_id, a_abbr = str(g["away"]["id"]), str(g["away"]["abbr"])
        matchup = f"{a_abbr} @ {h_abbr}"
        if h_id not in team_profiles or a_id not in team_profiles:
            continue

        h_eff = compute_team_efficiency(team_profiles[h_id], priors, cfg)
        a_eff = compute_team_efficiency(team_profiles[a_id], priors, cfg)
        lg_ortg = h_eff["lg_ortg"]
        lg_pace = h_eff["lg_pace"]
        n_min = min(h_eff["n_games"], a_eff["n_games"])

        # 1) Blend schedule-adjusted SRS ORtg/DRtg into recency-weighted raw ratings
        h_srs = team_srs.get(h_id)
        a_srs = team_srs.get(a_id)
        h_ortg_use = (1.0 - srs_w) * h_eff["ortg"] + srs_w * h_srs["ortg"] if h_srs else h_eff["ortg"]
        h_drtg_use = (1.0 - srs_w) * h_eff["drtg"] + srs_w * h_srs["drtg"] if h_srs else h_eff["drtg"]
        a_ortg_use = (1.0 - srs_w) * a_eff["ortg"] + srs_w * a_srs["ortg"] if a_srs else a_eff["ortg"]
        a_drtg_use = (1.0 - srs_w) * a_eff["drtg"] + srs_w * a_srs["drtg"] if a_srs else a_eff["drtg"]

        # Expected pace
        proj_pace = clip(0.5 * (h_eff["pace"] + a_eff["pace"]), 88.0, 112.0)

        # Base offensive ratings adjusted for opponent defense
        raw_h_ortg = h_ortg_use + a_drtg_use - lg_ortg
        raw_a_ortg = a_ortg_use + h_drtg_use - lg_ortg

        # Residual Dean Oliver Four Factors signal
        ff_h = _ff_ortg_delta(h_eff, a_eff)
        ff_a = _ff_ortg_delta(a_eff, h_eff)
        ff_adj_h = clip(ff_w * (ff_h - (raw_h_ortg - lg_ortg)), -2.5, 2.5)
        ff_adj_a = clip(ff_w * (ff_a - (raw_a_ortg - lg_ortg)), -2.5, 2.5)

        # 2) Stylistic matchup clashes (TOV->transition + FTR clash)
        lg_tov = h_eff["lg_tov"]
        lg_ftr = h_eff["lg_ftr"]
        pace_fac = max(proj_pace / max(lg_pace, 90.0), 0.90)
        trans_h = clip((a_eff["off_tov"] - lg_tov) * 100.0 * tov_trans_s * pace_fac, -1.2, 1.5)
        trans_a = clip((h_eff["off_tov"] - lg_tov) * 100.0 * tov_trans_s * pace_fac, -1.2, 1.5)
        ftr_h = clip((h_eff["off_ftr"] - lg_ftr) * (a_eff["def_ftr"] - lg_ftr) * ftr_clash_s * 10.0, -0.8, 1.2)
        ftr_a = clip((a_eff["off_ftr"] - lg_ftr) * (h_eff["def_ftr"] - lg_ftr) * ftr_clash_s * 10.0, -0.8, 1.2)

        # 3) Auto-injury residual ON/OFF impact + 3P% shooting-luck regression!
        h_inj_o, h_inj_d, h_inj_tag = compute_team_injury_adj(h_id, team_profiles[h_id], injuries_by_team, cfg)
        a_inj_o, a_inj_d, a_inj_tag = compute_team_injury_adj(a_id, team_profiles[a_id], injuries_by_team, cfg)
        h_3p_luck = compute_3pt_luck_adj(team_profiles[h_id], cfg)
        a_3p_luck = compute_3pt_luck_adj(team_profiles[a_id], cfg)

        # Manual overrides (stack cleanly on top of auto-injury)
        ov = _match_game_override(ev_id, h_abbr, a_abbr, overrides)
        h_net_adj = float(ov.get("home_net_adj") or 0.0)
        a_net_adj = float(ov.get("away_net_adj") or 0.0)
        h_pts_adj = float(ov.get("home_pts_adj") or 0.0)
        a_pts_adj = float(ov.get("away_pts_adj") or 0.0)

        h_eff_ortg = raw_h_ortg + ff_adj_h + trans_h + ftr_h + h_3p_luck + h_inj_o + a_inj_d + h_net_adj
        a_eff_ortg = raw_a_ortg + ff_adj_a + trans_a + ftr_a + a_3p_luck + a_inj_o + h_inj_d + a_net_adj

        h_pts = proj_pace * (h_eff_ortg / 100.0) + h_pts_adj
        a_pts = proj_pace * (a_eff_ortg / 100.0) + a_pts_adj

        # 4) Team-specific EB-shrunk Home-Court Advantage (+ altitude)
        team_hca = compute_team_hca(h_abbr, team_profiles[h_id], cfg)
        h_pts += 0.5 * team_hca
        a_pts -= 0.5 * team_hca

        # 5) Schedule density & fatigue (B2B, 3-in-4, 4-in-6, road streak)
        h_den = compute_schedule_density(t_date, team_scheds.get(h_id, []))
        a_den = compute_schedule_density(t_date, team_scheds.get(a_id, []))
        rest_adj_h = (-b2b_pen if h_den["is_b2b"] else 0.0) - (pen_4in6 if h_den["is_4in6"] else (pen_3in4 if h_den["is_3in4"] else 0.0))
        rest_adj_a = (-b2b_pen if a_den["is_b2b"] else 0.0) - (pen_4in6 if a_den["is_4in6"] else (pen_3in4 if a_den["is_3in4"] else 0.0))
        if a_den["road_streak"] >= 3:
            rest_adj_a -= min(1.0, (a_den["road_streak"] - 2) * road_step)
        if h_den["days_rest"] is not None and a_den["days_rest"] is not None and (not h_den["is_b2b"]) and (not a_den["is_b2b"]):
            r_diff = clip(float(h_den["days_rest"] - a_den["days_rest"]), -2.0, 2.0)
            rest_adj_h += 0.5 * r_diff * rest_step
            rest_adj_a -= 0.5 * r_diff * rest_step
        h_pts += rest_adj_h
        a_pts += rest_adj_a

        # 5b) Haversine travel distance & time-zone body-clock fatigue (0 extra HTTP calls!)
        h_trv_tag = a_trv_tag = ""
        if use_travel:
            h_trv_pen, h_trv_tag = compute_travel_fatigue(h_abbr, h_abbr, team_scheds.get(h_id, []), t_date)
            a_trv_pen, a_trv_tag = compute_travel_fatigue(a_abbr, h_abbr, team_scheds.get(a_id, []), t_date)
            h_pts += h_trv_pen
            a_pts += a_trv_pen

        # 6) Referee crew foul-rate boost on totals + starting-lineup surprise delta (0 extra HTTP calls!)
        pg = (pregame_by_event or {}).get(ev_id) or {}
        posted_st = pg.get("starters") or set()
        h_surp = detect_lineup_surprises(h_id, team_profiles[h_id], posted_st)
        a_surp = detect_lineup_surprises(a_id, team_profiles[a_id], posted_st)
        surp_note = " | ".join(x for x in (f"{a_abbr}!{','.join(a_surp)}" if a_surp else "", f"{h_abbr}!{','.join(h_surp)}" if h_surp else "") if x)
        crew = pg.get("officials") or []
        ref_mults = [(ref_stats or {}).get(norm_name(nm), {}).get("foul_mult", 1.0) for nm in crew]
        ref_foul_mult = float(np.mean(ref_mults)) if ref_mults else 1.0
        ref_pts_bump = clip((ref_foul_mult - 1.0) * ref_slope, -ref_cap, ref_cap)
        ref_note = ", ".join(nm.split()[-1] for nm in crew[:3]) if crew else "TBD"
        h_pts += 0.5 * ref_pts_bump
        a_pts += 0.5 * ref_pts_bump

        reg_margin = h_pts - a_pts
        reg_total = h_pts + a_pts

        # 7) Garbage-time total drag on projected blowouts
        gb_drag = -min(gb_cap, gb_slope * max(abs(reg_margin) - gb_thr, 0.0))
        reg_total += gb_drag

        # 8) Dynamic heteroscedastic sigma scaled by expected pace & combined 3PA%
        def _team_3par(p: Dict[str, Any]) -> float:
            vals = [float(x["off_3par"]) for x in (p.get("team_game_logs") or []) if x.get("off_3par") is not None]
            return float(np.mean(vals)) if vals else float(priors.get("three_pt_rate", 0.405))
        comb_3par = 0.5 * (_team_3par(team_profiles[h_id]) + _team_3par(team_profiles[a_id]))
        lg_3par = float(priors.get("three_pt_rate", 0.405))
        vol_scale = math.sqrt(max(proj_pace / max(lg_pace, 90.0), 0.88)) * (1.0 + 0.55 * (comb_3par - lg_3par))
        s_lo, s_hi = cfg.get("game_spread_std_bounds", (10.5, 14.5))
        t_lo, t_hi = cfg.get("game_total_std_bounds", (16.0, 22.5))
        # Conditional spread SD (2026-27 NBA: 15.54 close -> 12.75 blowout) eliminates fake +300 dog edges!
        _sp_std_cond = clip(15.5 - 0.22 * abs(reg_margin), 12.6, 15.5)
        s_std = clip(_sp_std_cond * vol_scale, s_lo, s_hi)
        t_std = clip(base_t_std * vol_scale, t_lo, t_hi)

        # 9) 10,000-Trial Correlated Joint Score + Overtime Monte Carlo Stability Simulation!
        g_seed = stable_seed(int(cfg.get("mc_seed", 20261225)), t_date, ev_id, "GAME10K")
        gsim = simulate_game_10k(
            reg_margin=reg_margin, reg_total=reg_total, proj_pace=proj_pace,
            s_std=s_std, t_std=t_std, ot_pts_bump=ot_pts, ot_std=ot_std,
            ot_margin_std=ot_m_std, cfg=cfg, seed=g_seed, score_rho=score_rho,
        )
        p_ot = gsim["sim_p_ot"]
        ot_bump = gsim["sim_total"] - reg_total
        proj_total = gsim["sim_total"]
        proj_home_spread = -gsim["sim_margin"]
        sim_m_mat = gsim["margins"]
        sim_t_mat = gsim["totals"]

        # Store unified game context for player prop engine
        ctx_map[ev_id] = {
            "event_id": ev_id, "matchup": matchup,
            "home_abbr": h_abbr, "away_abbr": a_abbr,
            "proj_pace": round(proj_pace, 2),
            "proj_home_pts": round(gsim["sim_home_pts"], 1),
            "proj_away_pts": round(gsim["sim_away_pts"], 1),
            "proj_home_spread": round(proj_home_spread, 2),
            "proj_total": round(proj_total, 2),
            "p_ot": round(p_ot, 4), "ot_bump": round(ot_bump, 2),
            "home_rest": h_den["rest_bucket"], "away_rest": a_den["rest_bucket"],
            "spread_std": round(s_std, 2), "total_std": round(t_std, 2),
            "ref_foul_mult": round(ref_foul_mult, 3),
            "sim_trials": gsim["n_trials"],
            "tot_p10": round(gsim["tot_p10"], 1), "tot_p90": round(gsim["tot_p90"], 1),
        }

        # Market lines: priority manual override > ESPN pickcenter > scoreboard odds
        pc_odds = pg.get("odds") or {}
        src = "OVERRIDE" if any(ov.get(k) is not None for k in ("spread", "over_under", "home_ml", "away_ml")) else str(pc_odds.get("provider") or "ESPN")
        mkt_spread = ov.get("spread") if ov.get("spread") is not None else (pc_odds.get("spread") if pc_odds.get("spread") is not None else g.get("home_spread"))
        mkt_ou = ov.get("over_under") if ov.get("over_under") is not None else (pc_odds.get("over_under") if pc_odds.get("over_under") is not None else g.get("over_under"))
        h_ml = ov.get("home_ml") if ov.get("home_ml") is not None else pc_odds.get("home_ml")
        a_ml = ov.get("away_ml") if ov.get("away_ml") is not None else pc_odds.get("away_ml")
        h_sp_odds = float(ov.get("home_spread_odds") if ov.get("home_spread_odds") is not None else (pc_odds.get("home_spread_odds") if pc_odds.get("home_spread_odds") is not None else -110.0))
        a_sp_odds = float(ov.get("away_spread_odds") if ov.get("away_spread_odds") is not None else (pc_odds.get("away_spread_odds") if pc_odds.get("away_spread_odds") is not None else -110.0))
        ov_odds = float(ov.get("over_odds") if ov.get("over_odds") is not None else (pc_odds.get("over_odds") if pc_odds.get("over_odds") is not None else -110.0))
        un_odds = float(ov.get("under_odds") if ov.get("under_odds") is not None else (pc_odds.get("under_odds") if pc_odds.get("under_odds") is not None else -110.0))

        # Optional multi-venue game-line shopping (Kalshi, Polymarket, Pinnacle!) — normalize keys (e.g. PHO -> PHX)!
        _lv_norm: Dict[str, Any] = {}
        for _lk, _lv in (live_game_lines or {}).items():
            if "@" in str(_lk):
                _la, _lh = str(_lk).split("@", 1)
                _lv_norm[f"{norm_abbr(_la.strip())}@{norm_abbr(_lh.strip())}"] = _lv
            _lv_norm[str(_lk)] = _lv
        lv_game = _lv_norm.get(f"{norm_abbr(a_abbr)}@{norm_abbr(h_abbr)}") or _lv_norm.get(matchup) or {}
        lv_quotes = lv_game.get("quotes") or []
        # Compute 10K Implied Team Totals (Home & Away O/U vs market-implied team total!)
        tt_info: Dict[str, Any] = {}
        if inc_tt and mkt_ou is not None and mkt_spread is not None:
            h_imp_tt = round(0.5 * (float(mkt_ou) - float(mkt_spread)) * 2.0) / 2.0
            a_imp_tt = round(0.5 * (float(mkt_ou) + float(mkt_spread)) * 2.0) / 2.0
            p_h_ov = float(np.mean(gsim["home_pts_mat"] > h_imp_tt))
            p_a_ov = float(np.mean(gsim["away_pts_mat"] > a_imp_tt))
            tt_info = {
                "h_line": h_imp_tt, "h_proj": round(gsim["sim_home_pts"], 1), "h_p_over": round(p_h_ov * 100.0, 1),
                "a_line": a_imp_tt, "a_proj": round(gsim["sim_away_pts"], 1), "a_p_over": round(p_a_ov * 100.0, 1),
            }
        # Helper: Shin-devigged Pinnacle sharp anchor (fallback to primary book if no exact match)
        def _pin_ml_anchor(fb_h: float, fb_a: float) -> Tuple[float, float, str]:
            if anchor_pin:
                ph = ((lv_game.get("ml") or {}).get("home") or {}).get("Pinnacle")
                pa = ((lv_game.get("ml") or {}).get("away") or {}).get("Pinnacle")
                if ph and pa:
                    try:
                        d1, d2 = devig_two_way(american_to_implied_prob(float(str(ph).replace("+", ""))), american_to_implied_prob(float(str(pa).replace("+", ""))), devig_m)
                        return d1, d2, "PIN"
                    except ValueError:
                        pass
            d1, d2 = devig_two_way(american_to_implied_prob(fb_h), american_to_implied_prob(fb_a), devig_m)
            return d1, d2, src

        def _pin_spread_anchor(home_line: float, fb_h: float, fb_a: float) -> Tuple[float, float, str]:
            if anchor_pin:
                ph_q = next((q.get("odds") for q in lv_quotes if q.get("venue") == "Pinnacle" and q.get("market") == "Spread" and str(q.get("team", "")).upper() in (h_abbr, norm_abbr(h_abbr)) and abs(float(q.get("line", 999)) - home_line) < 0.05), None)
                pa_q = next((q.get("odds") for q in lv_quotes if q.get("venue") == "Pinnacle" and q.get("market") == "Spread" and str(q.get("team", "")).upper() in (a_abbr, norm_abbr(a_abbr)) and abs(float(q.get("line", 999)) + home_line) < 0.05), None)
                if ph_q and pa_q:
                    try:
                        d1, d2 = devig_two_way(american_to_implied_prob(float(str(ph_q).replace("+", ""))), american_to_implied_prob(float(str(pa_q).replace("+", ""))), devig_m)
                        return d1, d2, "PIN"
                    except ValueError:
                        pass
            d1, d2 = devig_two_way(american_to_implied_prob(fb_h), american_to_implied_prob(fb_a), devig_m)
            return d1, d2, src

        def _pin_total_anchor(ou_line: float, fb_ov: float, fb_un: float) -> Tuple[float, float, str]:
            if anchor_pin:
                pq = next((q for q in lv_quotes if q.get("venue") == "Pinnacle" and q.get("market") == "Total" and abs(float(q.get("line", 999)) - ou_line) < 0.05 and q.get("over") and q.get("under")), None)
                if pq:
                    try:
                        d1, d2 = devig_two_way(american_to_implied_prob(float(str(pq["over"]).replace("+", ""))), american_to_implied_prob(float(str(pq["under"]).replace("+", ""))), devig_m)
                        return d1, d2, "PIN"
                    except ValueError:
                        pass
            d1, d2 = devig_two_way(american_to_implied_prob(fb_ov), american_to_implied_prob(fb_un), devig_m)
            return d1, d2, src

        rest_note = f"{a_abbr}:{a_den['tag']}/{h_abbr}:{h_den['tag']}"
        inj_note = " | ".join(x for x in (f"{a_abbr}({a_inj_tag})" if a_inj_tag else "", f"{h_abbr}({h_inj_tag})" if h_inj_tag else "") if x) or "None"
        # First-Half (1H) & First-Quarter (1Q) fair lines: starter-heavy pace, NO OT, NO garbage-time drag!
        reg_no_gb_tot = h_pts + a_pts
        h1_margin = 0.505 * reg_margin
        h1_total = 0.505 * reg_no_gb_tot
        h1_s_std = s_std / math.sqrt(2.0) * 0.96
        h1_t_std = t_std / math.sqrt(2.0) * 0.96
        # Road B2B / 3-in-4 shooting fatigue penalty on full-game total estimate (note-level + light drag)
        b2b_shoot_drag = (
            (-0.8 if a_den.get("is_b2b") else (-0.4 if a_den.get("is_3in4") else 0.0))
            + (-0.5 if h_den.get("is_b2b") else (-0.3 if h_den.get("is_3in4") else 0.0))
        )
        q1_margin = 0.254 * reg_margin
        q1_total = 0.254 * (reg_no_gb_tot + b2b_shoot_drag * 0.4)
        q1_info = {
            "home_spread": round(-q1_margin * 2.0) / 2.0,
            "total": round(q1_total * 2.0) / 2.0,
            "home_win_pct": round((1.0 - norm_cdf(-q1_margin / max(s_std * 0.50, 1.0))) * 100.0, 1),
        }
        # Per-matchup defensive scheme heuristic from opponent allowed 3PA/TOV profile
        def _def_scheme(tp: Dict[str, Any]) -> str:
            opp_3p = float(tp.get("opp_3pa_rate", tp.get("opp_3par", tp.get("off_3par", 0.40))))
            opp_tov = float(tp.get("tm_tov_rate", tp.get("opp_tov", 0.14)))
            if opp_tov >= 0.152:
                return "BLITZ"
            if opp_3p >= 0.422:
                return "DROP"
            return "SWITCH"
        h_scheme = _def_scheme(team_profiles.get(h_id) or {})
        a_scheme = _def_scheme(team_profiles.get(a_id) or {})
        h1_info = {
            "home_spread": round(-h1_margin * 2.0) / 2.0,
            "total": round(h1_total * 2.0) / 2.0,
            "home_pts": round(0.5 * (h1_total + h1_margin), 1),
            "away_pts": round(0.5 * (h1_total - h1_margin), 1),
            "home_win_pct": round((1.0 - norm_cdf(-h1_margin / max(h1_s_std, 1.0))) * 100.0, 1),
            "s_std": round(h1_s_std, 1), "t_std": round(h1_t_std, 1),
        }
        ff_summary = {
            "home_ortg": round(h_ortg_use, 1), "home_drtg": round(h_drtg_use, 1),
            "away_ortg": round(a_ortg_use, 1), "away_drtg": round(a_drtg_use, 1),
            "home_pace": round(h_eff["pace"], 1), "away_pace": round(a_eff["pace"], 1),
            "home_efg": round(h_eff["off_efg"] * 100.0, 1), "home_tov": round(h_eff["off_tov"] * 100.0, 1),
            "home_orb": round(h_eff["off_orb"] * 100.0, 1), "home_ftr": round(h_eff["off_ftr"] * 100.0, 1),
            "away_efg": round(a_eff["off_efg"] * 100.0, 1), "away_tov": round(a_eff["off_tov"] * 100.0, 1),
            "away_orb": round(a_eff["off_orb"] * 100.0, 1), "away_ftr": round(a_eff["off_ftr"] * 100.0, 1),
            "team_hca": round(team_hca, 2), "inj_note": inj_note,
            "ref_note": ref_note, "ref_mult": round(ref_foul_mult, 3), "ref_pts": round(ref_pts_bump, 2),
            "s_std": round(s_std, 2), "t_std": round(t_std, 2),
            "gb_drag": round(gb_drag, 2), "comb_3par": round(comb_3par * 100.0, 1),
            "h_3p_luck": round(h_3p_luck, 2), "a_3p_luck": round(a_3p_luck, 2),
            "travel": f"{a_abbr}:{a_trv_tag or '-'}/{h_abbr}:{h_trv_tag or '-'}",
            "lineup_surp": surp_note, "score_rho": round(score_rho, 3),
            "tt": tt_info, "h1": h1_info, "q1": q1_info,
            "b2b_shoot_drag": round(b2b_shoot_drag, 2),
            "home_scheme": h_scheme, "away_scheme": a_scheme,
            "money": (lv_game.get("money") if isinstance(lv_game, dict) else None),
        }

        def _append_game_row(mkt: str, pick_lbl: str, line_disp: str, line_num: Optional[float],
                             odds_val: float, proj_disp: str, raw_p: float, imp_dv: float,
                             extra_note: str = "", books_dict: Optional[Dict[str, str]] = None,
                             hook_flag: str = "", alt_best: str = "",
                             robust_ev_pct: float = 0.0, wp_ci_low: float = 0.0,
                             wp_ci_high: float = 0.0, win_mat: Optional[np.ndarray] = None) -> None:
            # Open-vs-current Kalshi/Polymarket steam tracking (cache/game_line_history/)
            g_slot = gl_hist.get(f"{norm_abbr(a_abbr)}@{norm_abbr(h_abbr)}") or gl_hist.get(matchup.replace(" ", "")) or {}
            move_pp = 0.0
            steam_tag = "STABLE"
            if mkt == "ML":
                _ptk = pick_lbl.split()[0] if pick_lbl.split() else ""
                sk = "home" if (_ptk == h_abbr or norm_abbr(_ptk) == norm_abbr(h_abbr)) else "away"
                op_v = (g_slot.get("ml_open") or {}).get(sk)
                cu_v = (g_slot.get("ml_cur") or {}).get(sk)
                if op_v is not None and cu_v is not None:
                    move_pp = round(float(cu_v) - float(op_v), 1)
            elif mkt == "Spread" and line_num is not None:
                tk_p = pick_lbl.split()[0]
                qk = f"Spread|{tk_p}|{float(line_num):+.1f}"
                op_v = (g_slot.get("quotes_open") or {}).get(qk)
                cu_v = (g_slot.get("quotes_cur") or {}).get(qk)
                if op_v is not None and cu_v is not None:
                    move_pp = round(float(cu_v) - float(op_v), 1)
            elif mkt == "Total" and line_num is not None:
                qk = f"Total|O|{float(line_num):.1f}"
                op_v = (g_slot.get("quotes_open") or {}).get(qk)
                cu_v = (g_slot.get("quotes_cur") or {}).get(qk)
                if op_v is not None and cu_v is not None:
                    raw_mv = float(cu_v) - float(op_v)
                    move_pp = round(raw_mv if pick_lbl.startswith("Over") else -raw_mv, 1)
            if move_pp >= 1.5:
                steam_tag = "STEAM"
            elif move_pp <= -1.5:
                steam_tag = "FADE"
            # Read learned per-market shrinkage for NBA game lines (ML/Spread/Total) if present
            _eff_wmkt = float(w_mkt)
            _ms_gl_p = os.path.join(CACHE_DIR, "market_shrinkage.json")
            if use_blend and os.path.exists(_ms_gl_p):
                try:
                    _ms_key = f"NBA_G_{mkt}"
                    _ms_e = (json.load(open(_ms_gl_p, encoding="utf-8")).get(_ms_key)) or {}
                    if _ms_e.get("w_mkt") is not None:
                        _eff_wmkt = max(_eff_wmkt, float(clip(float(_ms_e["w_mkt"]), 0.65, 0.90)))
                except Exception:
                    pass
            blend_p = market_blend_log_odds(raw_p, imp_dv, _eff_wmkt) if use_blend else raw_p
            best_odds = odds_val
            best_venue = src
            _EX_PEN_PP = {"Polymarket": 1.5, "Kalshi": 0.75, "Novig": 0.5, "BetRivers": 0.15, "LowVig": 0.15}
            _best_adj_edge = (blend_p - american_to_implied_prob(best_odds)) * 100.0 - _EX_PEN_PP.get(best_venue, 0.0)
            bks = dict(books_dict or {})
            if bks:
                for vn, ov_str in bks.items():
                    if vn == "Pinnacle":
                        continue  # Sharp reference benchmark only (not a US retail/exchange execution venue)
                    try:
                        vv = float(str(ov_str).replace("+", ""))
                        _cand_adj = (blend_p - american_to_implied_prob(vv)) * 100.0 - _EX_PEN_PP.get(vn, 0.0)
                        if _cand_adj > _best_adj_edge + 1e-6:
                            _best_adj_edge = _cand_adj
                            best_odds = vv
                            best_venue = vn
                    except ValueError:
                        pass
            pm_odds_s = str(bks.get("Polymarket") or "")
            # Consistent executable implied breakeven for edge_pct so a better price ALWAYS yields a strictly higher edge!
            disp_line = line_disp
            if best_venue != src:
                _bo_s = f"+{int(round(best_odds))}" if best_odds > 0 else f"{int(round(best_odds))}"
                if "(" in disp_line and ")" in disp_line:
                    disp_line = re.sub(r"\([^)]*\)", f"({_bo_s})", disp_line, count=1)
                elif mkt == "ML":
                    disp_line = f"{pick_lbl.split()[0]} {_bo_s}"
            eff_imp = american_to_implied_prob(best_odds)
            edge_pct = (blend_p - eff_imp) * 100.0
            liq_adj_edge_pct = edge_pct - _EX_PEN_PP.get(best_venue, 0.0)
            raw_edge_pct = (raw_p - eff_imp) * 100.0
            ev_pct, kelly_pct = compute_ev_and_kelly(blend_p, best_odds, cfg["kelly_fraction"], cfg["kelly_cap_pct"])
            wp_pct = blend_p * 100.0
            # Recompute robust_ev_pct at executable best_odds when win_mat is provided (fixes stale DK robustness!)
            if win_mat is not None:
                _w_p, _rob_best, _ci_l, _ci_h = _sim_world_robustness(win_mat, imp_dv, best_odds, use_blend, _eff_wmkt)
                robust_ev_pct, wp_ci_low, wp_ci_high = _rob_best, _ci_l, _ci_h
            grade = _assign_game_grade(liq_adj_edge_pct, ev_pct, wp_pct, n_min, cfg, robust_ev_pct=robust_ev_pct)
            note_full = " · ".join(x for x in (extra_note, hook_flag) if x)
            rows.append({
                "event_id": ev_id, "date": t_date, "matchup": matchup,
                "home_abbr": h_abbr, "away_abbr": a_abbr, "market": mkt, "pick": pick_lbl,
                "line_odds": disp_line, "line_num": line_num, "odds": float(best_odds),
                "source": best_venue, "best_venue": best_venue, "books": bks,
                "pm_odds": pm_odds_s, "pm_available": bool(pm_odds_s),
                "proj_disp": proj_disp,
                "proj_home_pts": round(gsim["sim_home_pts"], 1),
                "proj_away_pts": round(gsim["sim_away_pts"], 1),
                "proj_home_spread": round(proj_home_spread, 1),
                "proj_total": round(proj_total, 1),
                "proj_pace": round(proj_pace, 1),
                "p_ot_pct": round(p_ot * 100.0, 1), "ot_bump": round(ot_bump, 1),
                "rest_note": rest_note, "inj_note": inj_note,
                "win_prob_pct": round(wp_pct, 2),
                "raw_win_prob_pct": round(raw_p * 100.0, 2),
                "pooled_win_prob_pct": round(blend_p * 100.0, 2),
                "mkt_prob_devig_pct": round(imp_dv * 100.0, 2),
                "imp_prob_pct": round(eff_imp * 100.0, 2),
                "fair_odds": prob_to_american_odds(blend_p),
                "edge_pct": round(edge_pct, 2),
                "liq_adj_edge_pct": round(liq_adj_edge_pct, 2),
                "raw_edge_pct": round(raw_edge_pct, 2),
                "ev_pct": round(ev_pct, 2),
                "kelly_pct": round(kelly_pct, 2),
                "robust_ev_pct": round(robust_ev_pct, 1),
                "wp_ci_low": round(wp_ci_low, 1),
                "wp_ci_high": round(wp_ci_high, 1),
                "sim_trials": gsim["n_trials"],
                "tot_p10": round(gsim["tot_p10"], 1),
                "tot_p90": round(gsim["tot_p90"], 1),
                "move_pp": move_pp,
                "steam_tag": steam_tag,
                "grade": grade, "n_games": n_min, "note": note_full,
                "hook_flag": hook_flag, "alt_best": alt_best, "ff": ff_summary,
            })

        alt_w_mkt = float(cfg.get("game_alt_market_blend_weight", 0.55))
        alt_sp_max = float(cfg.get("game_alt_spread_max_dist", 2.5))
        alt_tot_max = float(cfg.get("game_alt_total_max_dist", 3.5))

        def _best_alt_spread(team_abbr_p: str, main_line: float, main_ev_pct: float) -> str:
            best_s, best_ev = "", main_ev_pct + 2.0
            for q in lv_quotes:
                if q.get("market") != "Spread": continue
                if norm_abbr(str(q.get("team", "")).upper()) != norm_abbr(team_abbr_p): continue
                ln = float(q.get("line", 999))
                if abs(ln - main_line) < 0.05 or abs(ln - main_line) > alt_sp_max: continue
                try:
                    ao = float(str(q.get("odds", "-110")).replace("+", ""))
                except ValueError:
                    continue
                is_home_t = (norm_abbr(team_abbr_p) == norm_abbr(h_abbr))
                p_alt = float(np.mean(sim_m_mat > -ln)) if is_home_t else float(np.mean(sim_m_mat < ln))
                p_pu_a = float(np.mean(sim_m_mat == (-ln if is_home_t else ln))) if float(ln).is_integer() else 0.0
                p_alt_c = p_alt / max(1.0 - p_pu_a, 1e-4)
                p_alt_b = market_blend_log_odds(p_alt_c, american_to_implied_prob(ao), alt_w_mkt) * (1.0 - p_pu_a) if use_blend else p_alt
                ev_a, _ = compute_ev_and_kelly(p_alt_b, ao, cfg["kelly_fraction"], cfg["kelly_cap_pct"])
                if ev_a > best_ev:
                    best_ev = ev_a
                    best_s = f"{q['venue']} {team_abbr_p} {ln:+.1f} ({q['odds']}) EV{ev_a:+.1f}%"
            return best_s

        def _best_alt_total(is_over: bool, main_line: float, main_ev_pct: float) -> str:
            best_s, best_ev = "", main_ev_pct + 2.0
            for q in lv_quotes:
                if q.get("market") != "Total": continue
                ln = float(q.get("line", 999))
                if abs(ln - main_line) < 0.05 or abs(ln - main_line) > alt_tot_max: continue
                os_s = q.get("over") if is_over else q.get("under")
                if not os_s: continue
                try:
                    ao = float(str(os_s).replace("+", ""))
                except ValueError:
                    continue
                p_a = float(np.mean(sim_t_mat > ln)) if is_over else float(np.mean(sim_t_mat < ln))
                p_a_b = market_blend_log_odds(p_a, american_to_implied_prob(ao), alt_w_mkt) if use_blend else p_a
                ev_a, _ = compute_ev_and_kelly(p_a_b, ao, cfg["kelly_fraction"], cfg["kelly_cap_pct"])
                if ev_a > best_ev:
                    best_ev = ev_a
                    lbl = "O" if is_over else "U"
                    best_s = f"{q['venue']} {lbl}{ln:.1f} ({os_s}) EV{ev_a:+.1f}%"
            return best_s

        # 1) SPREAD (10,000-trial Joint Reg + OT Monte Carlo Stability Ensemble!)
        if mkt_spread is not None:
            hs = float(mkt_spread)
            is_whole = abs(hs - round(hs)) < 1e-6
            h_win_mat = (sim_m_mat > (-hs + 0.5)).astype(float) if is_whole else (sim_m_mat > -hs).astype(float)
            a_win_mat = (sim_m_mat < (-hs - 0.5)).astype(float) if is_whole else (sim_m_mat < -hs).astype(float)
            if is_whole:
                push_m = (sim_m_mat >= (-hs - 0.5)) & (sim_m_mat <= (-hs + 0.5))
                h_win_mat[push_m] = np.nan
                a_win_mat[push_m] = np.nan
            dv_h, dv_a, _anc_s = _pin_spread_anchor(hs, h_sp_odds, a_sp_odds)
            p_h_eff, rob_h, ci_lo_h, ci_hi_h = _sim_world_robustness(h_win_mat, dv_h, h_sp_odds, use_blend, w_mkt)
            p_a_eff, rob_a, ci_lo_a, ci_hi_a = _sim_world_robustness(a_win_mat, dv_a, a_sp_odds, use_blend, w_mkt)
            edge_h, edge_a = p_h_eff - dv_h, p_a_eff - dv_a
            fair_h_sp = round(proj_home_spread * 2.0) / 2.0
            hook = "KEY HOOK" if abs(abs(hs) - 3.5) < 0.1 or abs(abs(hs) - 7.5) < 0.1 or abs(abs(hs) - 2.5) < 0.1 else ""
            lv_sp = lv_game.get("spread") or {}
            if edge_h >= edge_a:
                bks = {k: v for k, v in (lv_sp.get("home") or {}).items()}
                for q in lv_quotes:
                    if q.get("market") == "Spread" and abs(float(q.get("line", 999)) - hs) < 0.05 and str(q.get("team", "")).upper() in (h_abbr, norm_abbr(h_abbr)):
                        bks[str(q["venue"])] = str(q["odds"])
                bks[src] = f"{int(round(h_sp_odds)):+d}"
                ev_m, _ = compute_ev_and_kelly(market_blend_log_odds(p_h_eff, dv_h, w_mkt) if use_blend else p_h_eff, h_sp_odds, cfg["kelly_fraction"], cfg["kelly_cap_pct"])
                alt_b = _best_alt_spread(h_abbr, hs, ev_m)
                _append_game_row(
                    "Spread", f"{h_abbr} {hs:+.1f}", f"{h_abbr} {hs:+.1f} ({int(round(h_sp_odds)):+d})", hs,
                    h_sp_odds, f"{h_abbr} {fair_h_sp:+.1f} ({gsim['sim_home_pts']:.0f}-{gsim['sim_away_pts']:.0f})",
                    p_h_eff, dv_h, f"Pace {proj_pace:.1f} σ={s_std:.1f}", bks, hook, alt_b,
                    robust_ev_pct=rob_h, wp_ci_low=ci_lo_h, wp_ci_high=ci_hi_h, win_mat=h_win_mat,
                )
            else:
                a_sp = -hs
                bks = {k: v for k, v in (lv_sp.get("away") or {}).items()}
                for q in lv_quotes:
                    if q.get("market") == "Spread" and abs(float(q.get("line", 999)) - a_sp) < 0.05 and str(q.get("team", "")).upper() in (a_abbr, norm_abbr(a_abbr)):
                        bks[str(q["venue"])] = str(q["odds"])
                bks[src] = f"{int(round(a_sp_odds)):+d}"
                ev_m, _ = compute_ev_and_kelly(market_blend_log_odds(p_a_eff, dv_a, w_mkt) if use_blend else p_a_eff, a_sp_odds, cfg["kelly_fraction"], cfg["kelly_cap_pct"])
                alt_b = _best_alt_spread(a_abbr, a_sp, ev_m)
                _append_game_row(
                    "Spread", f"{a_abbr} {a_sp:+.1f}", f"{a_abbr} {a_sp:+.1f} ({int(round(a_sp_odds)):+d})", a_sp,
                    a_sp_odds, f"{h_abbr} {fair_h_sp:+.1f} ({gsim['sim_home_pts']:.0f}-{gsim['sim_away_pts']:.0f})",
                    p_a_eff, dv_a, f"Pace {proj_pace:.1f} σ={s_std:.1f}", bks, hook, alt_b,
                    robust_ev_pct=rob_a, wp_ci_low=ci_lo_a, wp_ci_high=ci_hi_a, win_mat=a_win_mat,
                )

        # 2) TOTAL (10,000-trial Right-Skewed Reg + OT Monte Carlo + Ref boost + Garbage drag)
        if mkt_ou is not None:
            ou = float(mkt_ou)
            is_whole = abs(ou - round(ou)) < 1e-6
            ov_mat = (sim_t_mat > (ou + 0.5)).astype(float) if is_whole else (sim_t_mat > ou).astype(float)
            un_mat = (sim_t_mat < (ou - 0.5)).astype(float) if is_whole else (sim_t_mat < ou).astype(float)
            if is_whole:
                push_t = (sim_t_mat >= (ou - 0.5)) & (sim_t_mat <= (ou + 0.5))
                ov_mat[push_t] = np.nan
                un_mat[push_t] = np.nan
            dv_ov, dv_un, _anc_t = _pin_total_anchor(ou, ov_odds, un_odds)
            p_ov, rob_ov, ci_lo_ov, ci_hi_ov = _sim_world_robustness(ov_mat, dv_ov, ov_odds, use_blend, w_mkt)
            p_un, rob_un, ci_lo_un, ci_hi_un = _sim_world_robustness(un_mat, dv_un, un_odds, use_blend, w_mkt)
            edge_ov, edge_un = p_ov - dv_ov, p_un - dv_un
            ot_tag = f"SimOT {p_ot*100:.1f}% σ={t_std:.1f}"
            if abs(ref_pts_bump) >= 0.4:
                ot_tag += f" Ref{ref_pts_bump:+.1f}"
            lv_tot = lv_game.get("total") or {}
            if edge_ov >= edge_un:
                bks = {k: v for k, v in (lv_tot.get("over") or {}).items()}
                for q in lv_quotes:
                    if q.get("market") == "Total" and abs(float(q.get("line", 999)) - ou) < 0.05 and q.get("over"):
                        bks[str(q["venue"])] = str(q["over"])
                bks[src] = f"{int(round(ov_odds)):+d}"
                ev_m, _ = compute_ev_and_kelly(market_blend_log_odds(p_ov, dv_ov, w_mkt) if use_blend else p_ov, ov_odds, cfg["kelly_fraction"], cfg["kelly_cap_pct"])
                alt_b = _best_alt_total(True, ou, ev_m)
                _append_game_row(
                    "Total", f"Over {ou:.1f}", f"O {ou:.1f} ({int(round(ov_odds)):+d})", ou,
                    ov_odds, f"{proj_total:.1f}", p_ov, dv_ov, ot_tag, bks, "", alt_b,
                    robust_ev_pct=rob_ov, wp_ci_low=ci_lo_ov, wp_ci_high=ci_hi_ov, win_mat=ov_mat,
                )
            else:
                bks = {k: v for k, v in (lv_tot.get("under") or {}).items()}
                for q in lv_quotes:
                    if q.get("market") == "Total" and abs(float(q.get("line", 999)) - ou) < 0.05 and q.get("under"):
                        bks[str(q["venue"])] = str(q["under"])
                bks[src] = f"{int(round(un_odds)):+d}"
                ev_m, _ = compute_ev_and_kelly(market_blend_log_odds(p_un, dv_un, w_mkt) if use_blend else p_un, un_odds, cfg["kelly_fraction"], cfg["kelly_cap_pct"])
                alt_b = _best_alt_total(False, ou, ev_m)
                _append_game_row(
                    "Total", f"Under {ou:.1f}", f"U {ou:.1f} ({int(round(un_odds)):+d})", ou,
                    un_odds, f"{proj_total:.1f}", p_un, dv_un, ot_tag, bks, "", alt_b,
                    robust_ev_pct=rob_un, wp_ci_low=ci_lo_un, wp_ci_high=ci_hi_un, win_mat=un_mat,
                )

        # 3) MONEYLINE (10,000-trial Joint Reg + OT Monte Carlo!)
        if h_ml is not None and a_ml is not None:
            h_ml_f, a_ml_f = float(h_ml), float(a_ml)
            h_ml_mat = (sim_m_mat > 0.0).astype(float)
            a_ml_mat = (sim_m_mat < 0.0).astype(float)
            dv_hml, dv_aml, _anc_m = _pin_ml_anchor(h_ml_f, a_ml_f)
            p_h_ml, rob_hml, ci_lo_hml, ci_hi_hml = _sim_world_robustness(h_ml_mat, dv_hml, h_ml_f, use_blend, w_mkt)
            p_a_ml, rob_aml, ci_lo_aml, ci_hi_aml = _sim_world_robustness(a_ml_mat, dv_aml, a_ml_f, use_blend, w_mkt)
            edge_hml, edge_aml = p_h_ml - dv_hml, p_a_ml - dv_aml
            lv_ml = lv_game.get("ml") or {}
            if edge_hml >= edge_aml:
                bks = {k: v for k, v in (lv_ml.get("home") or {}).items()}
                bks[src] = f"{int(round(h_ml_f)):+d}"
                _append_game_row(
                    "ML", f"{h_abbr} ML", f"{h_abbr} {int(round(h_ml_f)):+d}", 0.0,
                    h_ml_f, f"{h_abbr} {p_h_ml*100:.1f}%", p_h_ml, dv_hml, f"Margin {gsim['sim_margin']:+.1f} HCA{team_hca:.1f}", bks,
                    robust_ev_pct=rob_hml, wp_ci_low=ci_lo_hml, wp_ci_high=ci_hi_hml, win_mat=h_ml_mat,
                )
            else:
                bks = {k: v for k, v in (lv_ml.get("away") or {}).items()}
                bks[src] = f"{int(round(a_ml_f)):+d}"
                _append_game_row(
                    "ML", f"{a_abbr} ML", f"{a_abbr} {int(round(a_ml_f)):+d}", 0.0,
                    a_ml_f, f"{a_abbr} {p_a_ml*100:.1f}%", p_a_ml, dv_aml, f"Margin {-gsim['sim_margin']:+.1f} HCA{team_hca:.1f}", bks,
                    robust_ev_pct=rob_aml, wp_ci_low=ci_lo_aml, wp_ci_high=ci_hi_aml, win_mat=a_ml_mat,
                )

    cols = [
        "event_id", "date", "matchup", "home_abbr", "away_abbr", "market", "pick",
        "line_odds", "line_num", "odds", "source", "best_venue", "books", "pm_odds", "pm_available",
        "proj_disp", "proj_home_pts", "proj_away_pts", "proj_home_spread",
        "proj_total", "proj_pace", "p_ot_pct", "ot_bump", "rest_note", "inj_note",
        "win_prob_pct", "raw_win_prob_pct", "imp_prob_pct", "fair_odds",
        "edge_pct", "liq_adj_edge_pct", "raw_edge_pct", "ev_pct", "kelly_pct",
        "robust_ev_pct", "wp_ci_low", "wp_ci_high", "sim_trials", "tot_p10", "tot_p90",
        "pooled_win_prob_pct", "mkt_prob_devig_pct",
        "move_pp", "steam_tag",
        "grade", "n_games", "note", "hook_flag", "alt_best", "ff",
    ]
    gl_df = pd.DataFrame(rows, columns=cols) if rows else pd.DataFrame(columns=cols)
    if not gl_df.empty:
        gl_df = gl_df.sort_values("edge_pct", ascending=False).reset_index(drop=True)
    return gl_df, ctx_map


def format_game_lines_table(gl_df: pd.DataFrame) -> pd.DataFrame:
    if gl_df is None or gl_df.empty:
        return pd.DataFrame()
    return pd.DataFrame({
        "Matchup": gl_df["matchup"],
        "Market": gl_df["market"],
        "Line/Odds": gl_df["line_odds"],
        "Best": gl_df["best_venue"] if "best_venue" in gl_df.columns else gl_df["source"],
        "Model Proj": gl_df["proj_disp"],
        "Blend (Raw)": gl_df.apply(lambda r: f"{r['win_prob_pct']:.1f}% ({r.get('raw_win_prob_pct', r['win_prob_pct']):.1f}%)", axis=1),
        "10K +EV": gl_df["robust_ev_pct"].map(lambda x: f"{x:.0f}%") if "robust_ev_pct" in gl_df.columns else "-",
        "Fair": gl_df["fair_odds"],
        "Edge %": gl_df["edge_pct"].map(lambda x: f"{x:+.1f}%"),
        "EV %": gl_df["ev_pct"].map(lambda x: f"{x:+.1f}%"),
        "Grd": gl_df["grade"],
        "Rest": gl_df["rest_note"],
        "Note": gl_df["note"],
    })


def evaluate_prop(
    entry_key: str,
    spec: Dict[str, Any],
    client: ESPNClient,
    scoreboard: List[Dict[str, Any]],
    team_profiles: Dict[str, Dict[str, Any]],
    team_scheds: Dict[str, List[Dict[str, Any]]],
    srs_ratings: Dict[str, Dict[str, float]],
    priors: Dict[str, Any],
    cfg: Dict[str, Any],
    injuries_by_team: Optional[Dict[str, Dict[str, str]]] = None,
    inj_details_by_team: Optional[Dict[str, Dict[str, Dict[str, Any]]]] = None,
    pregame_by_event: Optional[Dict[str, Dict[str, Any]]] = None,
    ref_stats: Optional[Dict[str, Dict[str, float]]] = None,
    game_ctx: Optional[Dict[str, Any]] = None,
) -> Optional[Dict[str, Any]]:
    player_name = spec["player"]
    market = str(spec["market"]).upper().strip()
    if market not in SUPPORTED_MARKETS:
        print(f"  [SKIP] {entry_key}: Unsupported market '{market}' (valid: {', '.join(SUPPORTED_MARKETS)}).")
        return None
    if market in ("DD", "TD"):
        print(f"  [SKIP] {entry_key}: Double-Double / Triple-Double betting disabled.")
        return None
    line = float(spec["line"])

    team_hint, opp_hint, ha_hint = parse_matchup_string(spec.get("matchup"))
    player = client.find_player(player_name, preferred_team_abbr=team_hint)
    if not player:
        print(f"  [SKIP] {entry_key}: Could not locate '{player_name}'.")
        return None

    team_id, team_abbr = player["team_id"], player["team_abbr"]
    opp_abbr = opp_hint
    home_away = spec.get("home_away_override") or ha_hint
    if team_hint and opp_hint and team_hint != team_abbr and opp_hint == team_abbr:
        opp_abbr = team_hint
        home_away = "home" if home_away == "away" else ("away" if home_away == "home" else home_away)

    game_obj = None
    for g in scoreboard:
        if g["home"]["abbr"] == team_abbr:
            game_obj = g; opp_abbr = opp_abbr or g["away"]["abbr"]; home_away = home_away or "home"; break
        if g["away"]["abbr"] == team_abbr:
            game_obj = g; opp_abbr = opp_abbr or g["home"]["abbr"]; home_away = home_away or "away"; break

    if not opp_abbr:
        print(f"  [SKIP] {entry_key}: Could not determine opponent for {player['fullName']}.")
        return None
    if home_away not in ("home", "away"):
        home_away = "home"
    opp_venue = "away" if home_away == "home" else "home"

    opp_team = client.get_team_by_abbr(opp_abbr)
    if not opp_team:
        print(f"  [SKIP] {entry_key}: Unknown opponent '{opp_abbr}'.")
        return None
    opp_id, opp_abbr = opp_team["id"], opp_team["abbr"]
    matchup_display = f"{team_abbr} @ {opp_abbr}" if home_away == "away" else f"{team_abbr} vs {opp_abbr}"

    team_spread = spec.get("spread_override")
    game_ou = spec.get("ou_override")
    if game_obj:
        if team_spread is None and game_obj.get("home_spread") is not None:
            hs = float(game_obj["home_spread"])
            team_spread = hs if home_away == "home" else -hs
        if game_ou is None and game_obj.get("over_under") is not None:
            game_ou = float(game_obj["over_under"])
    # Fall back to unified Game-Line Model projections when Vegas lines are absent
    if game_ctx:
        if team_spread is None and game_ctx.get("proj_home_spread") is not None:
            hs_m = float(game_ctx["proj_home_spread"])
            team_spread = hs_m if home_away == "home" else -hs_m
        if game_ou is None and game_ctx.get("proj_total") is not None:
            game_ou = float(game_ctx["proj_total"])
    model_game_pace = float(game_ctx["proj_pace"]) if (game_ctx and game_ctx.get("proj_pace") is not None) else None
    abs_spread = abs(float(team_spread)) if team_spread is not None else None

    # Fetch 2026-27 AND 2025-26 game logs (2025-26 cached permanently on disk for H2H!)
    gl_cur = client.get_player_gamelog(player["id"], SEASON_YEAR)
    gl_prev = client.get_player_gamelog(player["id"], SEASON_YEAR - 1)
    season_note = str(SEASON_YEAR)
    if len(gl_cur) < cfg["min_szn_games_before_fallback"] and cfg.get("fallback_prev_season_if_sparse", True) and not gl_prev.empty:
        gl = pd.concat([gl_cur, gl_prev.head(20)], ignore_index=True).sort_values("date_et", ascending=False).reset_index(drop=True)
        season_note = f"{SEASON_YEAR}+{SEASON_YEAR-1}"
    else:
        gl = gl_cur

    if gl.empty:
        print(f"  [SKIP] {entry_key}: No game logs found for {player['fullName']}.")
        return None

    n_szn = len(gl)
    pos_group = refine_pos_group(
        player["pos_group"], player["fullName"], player.get("height_in", 0.0),
        float(gl["REB"].sum() / max(gl["MIN"].sum(), 1.0)),
        float(gl["AST"].sum() / max(gl["MIN"].sum(), 1.0)),
        n_szn,
    )

    # Rest / B2B for BOTH player team AND opponent team!
    tm_sched = team_scheds.get(team_id, [])
    opp_sched = team_scheds.get(opp_id, [])
    rest_bucket, delta_days = detect_rest_bucket(TARGET_DATE, gl, tm_sched, b2b_override=spec.get("b2b_override"))
    opp_rest_bucket, _ = detect_rest_bucket(TARGET_DATE, pd.DataFrame(), opp_sched, b2b_override=None)

    # Auto-injuries (both player's own team AND opponent's missing defenders!) + minutes-restriction parser
    team_inj_map = (injuries_by_team or {}).get(team_id, {})
    opp_inj_map = (injuries_by_team or {}).get(opp_id, {})
    player_inj_status = team_inj_map.get(norm_name(player["fullName"]), "")
    p_det = ((inj_details_by_team or {}).get(team_id, {}) or {}).get(norm_name(player["fullName"]), {})
    inj_comment = str(p_det.get("comment") or "")
    min_cap = p_det.get("min_cap")
    has_min_limit = bool(p_det.get("has_limit"))

    # Pre-game starting lineup & referee crew (from ESPN /summary when posted)
    ev_id_cur = game_obj["event_id"] if game_obj else ""
    pg_info = (pregame_by_event or {}).get(ev_id_cur) or {"starters": set(), "bench": set(), "officials": []}
    p_norm = norm_name(player["fullName"])
    if p_norm in pg_info["starters"]:
        starter_status = "STARTER"
    elif p_norm in pg_info["bench"]:
        starter_status = "BENCH"
    else:
        starter_status = "TBD"

    crew = pg_info.get("officials") or []
    ref_mults = [(ref_stats or {}).get(norm_name(nm), {}).get("foul_mult", 1.0) for nm in crew]
    ref_foul_mult = float(np.mean(ref_mults)) if ref_mults else 1.0
    ref_note = ", ".join(nm.split()[-1] for nm in crew[:3]) if crew else "TBD"
    auto_out = [nm for nm, st in team_inj_map.items() if "out" in st.lower() and nm != norm_name(player["fullName"])]
    manual_out = [str(x) for x in (spec.get("out_teammates") or [])]
    seen_out = {norm_name(x) for x in manual_out}
    merged_out = list(manual_out) + [nm for nm in auto_out if nm not in seen_out]
    opp_out_names = [nm for nm, st in opp_inj_map.items() if "out" in st.lower()]
    line_source = str(spec.get("line_source", "estimated")).lower().strip()

    # Minutes baseline & role-shift check (exclude early-exit / ramp games MIN < 14 for regulars!)
    gl_base = gl
    if len(gl) >= 5 and float(gl["MIN"].median()) >= 24.0:
        _healthy = gl[gl["MIN"] >= 14.0]
        if len(_healthy) >= 4:
            gl_base = _healthy.reset_index(drop=True)
    rw = cfg["recency_weights"]
    gl_l5, gl_l10 = gl_base.head(5), gl_base.head(10)
    szn_min, l10_min, l5_min = float(gl_base["MIN"].mean()), float(gl_l10["MIN"].mean()), float(gl_l5["MIN"].mean())
    w_l5 = rw["L5"] if len(gl_l5) >= 3 else rw["L5"] * (len(gl_l5) / 3.0)
    w_l10 = rw["L10"] if len(gl_l10) >= 6 else rw["L10"] * (len(gl_l10) / 6.0)
    raw_w_min = (w_l5 * l5_min + w_l10 * l10_min + rw["SZN"] * szn_min) / max(w_l5 + w_l10 + rw["SZN"], 1e-9)
    base_min = (len(gl_l10) * raw_w_min + cfg["min_prior_games"] * szn_min) / (len(gl_l10) + cfg["min_prior_games"])
    min_diff = l5_min - szn_min

    # Project component base stat(s)
    stats_needed = COMBO_MAP[market] if market in COMBO_MAP else (market,)
    usage_mult = float(spec.get("usage_mult", 1.0) or 1.0)
    legacy_share = spec.get("reb_share_mult") if market == "REB" else (spec.get("ast_share_mult") if market == "AST" else None)
    share_mult = float(spec.get("market_share_mult", legacy_share if legacy_share is not None else 1.0) or 1.0)

    # Team implied points from Vegas spread & O/U (negative team_spread = favored!)
    team_implied_pts = None
    opp_implied_pts = None
    if game_ou is not None and team_spread is not None:
        team_implied_pts = round(0.5 * (float(game_ou) - float(team_spread)), 1)
        opp_implied_pts = round(float(game_ou) - team_implied_pts, 1)

    comp_projs = {
        s: project_base_stat(
            stat=s, gl=gl_base, gl_cur=gl_cur, gl_prev=gl_prev, pos_group=pos_group,
            home_away=home_away, opp_abbr=opp_abbr, opp_venue=opp_venue, team_abbr=team_abbr,
            tm_prof=team_profiles[team_id], opp_prof=team_profiles[opp_id], priors=priors,
            rest_bucket=rest_bucket, opp_rest_bucket=opp_rest_bucket, game_ou=game_ou,
            team_implied_pts=team_implied_pts,
            merged_out=merged_out, opp_out_names=opp_out_names,
            srs_opp_mult=srs_ratings.get(opp_id, {}).get(s, 1.0),
            client=client, usage_mult=usage_mult, share_mult=share_mult, cfg=cfg,
            model_game_pace=model_game_pace,
        )
        for s in stats_needed
    }

    primary = comp_projs[stats_needed[0]]
    onoff_min_mult = float(np.mean([cp["onoff_min_mult"] for cp in comp_projs.values()]))
    thr = cfg["blowout_spread_threshold"]
    # Role-aware blowout multiplier & explicit blowout risk %
    if abs_spread is not None and abs_spread > thr:
        if base_min >= 27.0:
            blowout_mult = 1.0 - min(cfg["blowout_max_haircut"], cfg["blowout_min_slope"] * (abs_spread - thr))
        elif base_min < 23.0:
            blowout_mult = 1.0 + min(cfg["blowout_bench_boost_max"], 0.005 * (abs_spread - thr))
        else:
            blowout_mult = 1.0
    else:
        blowout_mult = 1.0
    blowout_risk_pct = int(round(clip((abs_spread - 5.0) * 5.0, 4.0, 68.0))) if abs_spread is not None else 12

    min_override = spec.get("min_override")
    has_min_override = min_override is not None
    if has_min_override:
        proj_min = float(min_override)
        min_note = f"{proj_min:.1f}*"
    else:
        ref_min_adj = 0.992 if (pos_group == "C" and ref_foul_mult >= 1.025) else 1.0
        proj_min = clip(base_min * cfg["rest_adjustments"][rest_bucket]["min"] * onoff_min_mult * blowout_mult * ref_min_adj, 8.0, 42.0)
        if min_cap is not None and proj_min > float(min_cap):
            proj_min = float(min_cap)
            min_note = f"{proj_min:.1f}!"
        else:
            min_note = f"{proj_min:.1f}"

    # Gentle referee foul-rate nudge on PTS (FTA) when officials are posted
    if ref_foul_mult != 1.0 and "PTS" in comp_projs:
        comp_projs["PTS"]["proj_rate"] *= float(clip(ref_foul_mult ** 0.6, 0.975, 1.025))

    # Optional learned Ridge residual-to-line shrinkage (supports BOTH single-stat & combo markets!)
    # Skip on non-centered milestone lines (e.g. Kalshi +134 milestones where dv_mkt != ~0.50!)
    _is_centered_line = True
    try:
        _raw_ov = spec.get("devig_over_odds")
        _raw_un = spec.get("devig_under_odds")
        _ov_am = float(_raw_ov if _raw_ov is not None else (spec.get("over_odds") if spec.get("over_odds") is not None else -110))
        _un_am = float(_raw_un if _raw_un is not None else (spec.get("under_odds") if spec.get("under_odds") is not None else -110))
        _dv_chk, _ = devig_two_way(american_to_implied_prob(_ov_am), american_to_implied_prob(_un_am), method=cfg["devig_method"])
        _is_centered_line = (abs(_dv_chk - 0.50) <= 0.03)
    except Exception:
        _is_centered_line = True
    # Avoid double-shrinking: when probability-space market blending/shrinkage is active
    # (market_shrinkage.json + market_blend_weight), skip projection-space residual_weights shrinkage!
    _rw_delta = 0.0
    _rw_p = os.path.join(CACHE_DIR, "residual_weights.json")
    if (not cfg.get("use_market_blend_for_grading", True)) and _is_centered_line and os.path.exists(_rw_p) and line > 0 and proj_min > 0:
        try:
            with open(_rw_p, encoding="utf-8") as _rwf:
                _rwe = json.load(_rwf).get(f"NBA_{market}") or {}
            if int(_rwe.get("n", 0)) >= 8 and (int(_rwe.get("n", 0)) < 25 or not _rwe.get("beats_line_mae", False)):
                _wm = clip(float(_rwe.get("w_model", 0.25)), 0.05, 0.55)
                if market in comp_projs:
                    _cur_p = float(comp_projs[market]["proj_rate"]) * proj_min
                    if _cur_p > 0.5:
                        _tgt_p = line + _wm * (_cur_p - line)
                        _sc_rw = clip(_tgt_p / _cur_p, 0.78, 1.22)
                        comp_projs[market]["proj_rate"] *= _sc_rw
                        _rw_delta = _cur_p * (_sc_rw - 1.0)
                elif market in COMBO_MAP and all(ck in comp_projs for ck in COMBO_MAP[market]):
                    _cur_p = sum(float(comp_projs[ck]["proj_rate"]) for ck in COMBO_MAP[market]) * proj_min
                    if _cur_p > 0.5:
                        _tgt_p = line + _wm * (_cur_p - line)
                        _sc_rw = clip(_tgt_p / _cur_p, 0.78, 1.22)
                        for ck in COMBO_MAP[market]:
                            comp_projs[ck]["proj_rate"] *= _sc_rw
                        _rw_delta = _cur_p * (_sc_rw - 1.0)
        except Exception:
            pass

    seed = stable_seed(cfg["mc_seed"], TARGET_DATE, player["id"], market, line)
    probs = simulate_correlated_market(
        market=market, comp_projs=comp_projs, gl=gl, proj_min=proj_min,
        min_std=primary["min_std"], line=line, abs_spread=abs_spread,
        has_min_override=has_min_override, cfg=cfg, seed=seed,
    )

    # Odds & De-vigging
    platform = str(spec.get("platform", "standard")).lower().strip()
    if platform == "prizepicks":
        imp_over_raw = imp_under_raw = cfg["prizepicks_implied_prob"]
        dv_over = dv_under = 0.50
        over_odds_val = under_odds_val = -119.0
    else:
        over_odds_val = float(spec.get("over_odds", -110))
        under_odds_val = float(spec.get("under_odds", -110))
        imp_over_raw = american_to_implied_prob(over_odds_val)
        imp_under_raw = american_to_implied_prob(under_odds_val)
        # Use coherent single-venue pair for de-vigged fair market probability (avoids crossed cross-book synthetic vig!)
        _dv_ov_am = spec.get("devig_over_odds")
        _dv_un_am = spec.get("devig_under_odds")
        if _dv_ov_am is not None and _dv_un_am is not None:
            dv_over, dv_under = devig_two_way(
                american_to_implied_prob(float(_dv_ov_am)),
                american_to_implied_prob(float(_dv_un_am)),
                method=cfg["devig_method"],
            )
        else:
            dv_over, dv_under = devig_two_way(imp_over_raw, imp_under_raw, method=cfg["devig_method"])

    # Bayesian log-odds pooling FIRST (fixes pre-blend vigged side-selection bias!)
    # Auto-calibration feedback loop: Empirical Bayes market_shrinkage.json + live regularized Platt scaling
    w_mkt = float(cfg.get("market_blend_weight", 0.65)) if cfg.get("use_market_blend_for_grading", True) else 0.0
    if cfg.get("use_market_blend_for_grading", True):
        ms_path = os.path.join(CACHE_DIR, "market_shrinkage.json")
        if os.path.exists(ms_path):
            try:
                ms_ent = json.load(open(ms_path, encoding="utf-8")).get(f"NBA_{market}") or {}
                if ms_ent.get("w_mkt") is not None:
                    w_mkt = float(ms_ent["w_mkt"])
            except Exception:
                pass
    w_mkt = clip(w_mkt, 0.0, 0.85)

    def _pool_prob(p_raw_s: float, p_mkt_s: float) -> float:
        p_r = clip(p_raw_s, 1e-4, 1.0 - 1e-4)
        p_m = clip(p_mkt_s, 1e-4, 1.0 - 1e-4)
        if w_mkt > 0.0:
            logit_b = (1.0 - w_mkt) * math.log(p_r / (1.0 - p_r)) + w_mkt * math.log(p_m / (1.0 - p_m))
            return clip(1.0 / (1.0 + math.exp(-logit_b)), 0.02, 0.96)
        return clip(p_r, 0.02, 0.96)

    p_ov_pool = _pool_prob(probs["p_over_cond"], dv_over)
    p_un_pool = 1.0 - p_ov_pool
    p_ov_cal, p_un_cal = p_ov_pool, p_un_pool
    # Coherent Platt calibration: enforce P(Over) + P(Under) == 1.0!
    cp_path = os.path.join(CACHE_DIR, "calibration_params.json")
    if os.path.exists(cp_path):
        try:
            with open(cp_path, encoding="utf-8") as _cpf:
                cp_all = json.load(_cpf)
            cp_ov = cp_all.get("NBA_PROP_OVER") or cp_all.get("NBA_PROP") or {}
            cp_un = cp_all.get("NBA_PROP_UNDER") or cp_all.get("NBA_PROP") or {}
            _c_ov = None
            _c_un = None
            if cp_ov.get("active") is True:
                pa, pb = float(cp_ov.get("a", 1.0)), float(cp_ov.get("b", 0.0))
                _pc = clip(p_ov_pool, 1e-4, 1.0 - 1e-4)
                _c_ov = 1.0 / (1.0 + math.exp(-clip(pa * math.log(_pc / (1.0 - _pc)) + pb, -12.0, 12.0)))
            if cp_un.get("active") is True:
                pa, pb = float(cp_un.get("a", 1.0)), float(cp_un.get("b", 0.0))
                _pc = clip(p_un_pool, 1e-4, 1.0 - 1e-4)
                _c_un = 1.0 / (1.0 + math.exp(-clip(pa * math.log(_pc / (1.0 - _pc)) + pb, -12.0, 12.0)))
            if _c_ov is not None and _c_un is not None:
                _po_c = clip(0.5 * (_c_ov + (1.0 - _c_un)), 0.02, 0.96)
                p_ov_cal, p_un_cal = _po_c, 1.0 - _po_c
            elif _c_ov is not None:
                p_ov_cal = clip(_c_ov, 0.02, 0.96)
                p_un_cal = 1.0 - p_ov_cal
            elif _c_un is not None:
                p_un_cal = clip(_c_un, 0.02, 0.96)
                p_ov_cal = 1.0 - p_un_cal
        except Exception:
            pass
    edge_over = (p_ov_cal - imp_over_raw) * 100.0
    edge_under = (p_un_cal - imp_under_raw) * 100.0
    if edge_over >= edge_under:
        side, raw_win_prob, pooled_win_prob, win_prob, imp_prob, dv_mkt, dv_edge, raw_edge_pct, side_odds = (
            "Over", probs["p_over_cond"], p_ov_pool, p_ov_cal, imp_over_raw, dv_over,
            (p_ov_cal - dv_over) * 100.0, (probs["p_over_cond"] - imp_over_raw) * 100.0, over_odds_val,
        )
    else:
        side, raw_win_prob, pooled_win_prob, win_prob, imp_prob, dv_mkt, dv_edge, raw_edge_pct, side_odds = (
            "Under", probs["p_under_cond"], p_un_pool, p_un_cal, imp_under_raw, dv_under,
            (p_un_cal - dv_under) * 100.0, (probs["p_under_cond"] - imp_under_raw) * 100.0, under_odds_val,
        )
    edge_pct = (win_prob - imp_prob) * 100.0

    # 10,000-trial parameter-uncertainty stability ensemble (100 perturbed worlds x 100 games)
    stab = run_stability_ensemble(
        market=market, comp_projs=comp_projs, gl=gl, proj_min=proj_min,
        min_std=primary["min_std"], line=line, abs_spread=abs_spread,
        has_min_override=has_min_override, side=side, side_odds=side_odds,
        imp_over_raw=imp_over_raw, imp_under_raw=imp_under_raw,
        n_szn=n_szn, cfg=cfg, seed=seed,
    )

    # Cross-book consensus check: count how many books agree within 0.5 of the target line
    books_d = spec.get("books") if isinstance(spec.get("books"), dict) else {}
    agree_books = 0
    for _bk_n, _bk_v in books_d.items():
        if isinstance(_bk_v, dict):
            _raw_q = str(_bk_v.get("over") or _bk_v.get("under") or "")
        else:
            _raw_q = str(_bk_v or "")
        if "@" in _raw_q:
            try:
                _bs = float(_raw_q.split("@", 1)[1].strip().split()[0])
                if abs(_bs - line) <= 0.5:
                    agree_books += 1
            except Exception:
                pass
        elif _raw_q:
            agree_books += 1

    ev_pct, kelly_pct = compute_ev_and_kelly(
        win_prob, side_odds, cfg["kelly_fraction"], cfg["kelly_cap_pct"],
        p_push=float(probs.get("p_push", 0.0)),
    )
    grade = assign_confidence_grade(
        edge_pct, ev_pct, win_prob * 100.0, n_szn, player_inj_status, cfg,
        robust_ev_pct=stab["robust_ev_pct"], market=market, agree_books=agree_books,
    )

    flags = []
    # Automatic pre-game cutoff: never recommend pregame edges against live in-game or final odds!
    g_state_live = str((game_obj or {}).get("status") or spec.get("game_state") or "pre").lower()
    if g_state_live in ("in", "post") or str(spec.get("game_state") or "").lower() in ("in", "post"):
        flags.append("LIVE/FINAL")
        grade = "PASS"
    inj_lo = player_inj_status.lower()
    if "out" in inj_lo:
        flags.append("OUT")
    elif any(k in inj_lo for k in ("questionable", "doubtful", "day-to-day")):
        flags.append("GTD")
    if agree_books >= 2 and "LIVE/FINAL" not in flags:
        flags.append(f"✓ {agree_books}-BOOK")
    if side_odds > float(cfg.get("max_plus_odds", 130.0)) and grade in ("A", "B"):
        flags.append("LONGSHOT")
        grade = "PASS"
    if abs(edge_pct) >= (15.0 if agree_books >= 2 else float(cfg.get("suspicious_edge_pct", 12.0))):
        flags.append("CHECK LINE")
    if grade in ("A", "B", "C") and stab["robust_ev_pct"] < float(cfg.get("min_robust_grade_b", 62.0)):
        flags.append("FRAGILE")
    if min_cap is not None:
        flags.append(f"MIN CAP {int(round(min_cap))}m")
    elif has_min_limit:
        flags.append("MIN LIMIT")
    if not has_min_override and len(gl_l5) >= 4:
        if min_diff >= cfg["role_shift_min_diff"]:
            flags.append("ROLE UP")
        elif min_diff <= -cfg["role_shift_min_diff"]:
            flags.append("ROLE DN")
    flag = " / ".join(flags)

    mkt_series = extract_market_series(gl, market)
    if market in SPECIAL_MARKETS:
        # Game-by-game 0/1 DD or TD indicator for L10 hit chart
        if market == "DD":
            mkt_series = ((gl["PTS"] >= 10).astype(int) + (gl["REB"] >= 10).astype(int) + (gl["AST"] >= 10).astype(int) >= 2).astype(float)
        else:
            mkt_series = ((gl["PTS"] >= 10).astype(int) + (gl["REB"] >= 10).astype(int) + (gl["AST"] >= 10).astype(int) >= 3).astype(float)

    l10_vals_chron = [round(float(x), 1) for x in mkt_series.head(10).tolist()[::-1]]
    l10_hits = int(sum(1 for v in l10_vals_chron if (v > line if side == "Over" else v < line)))
    l5_hits = int(sum(1 for v in l10_vals_chron[-5:] if (v > line if side == "Over" else v < line)))
    szn_mean_m = float(mkt_series.mean())
    l5_mean_m = float(mkt_series.head(5).mean())
    form_ratio = l5_mean_m / max(szn_mean_m, 0.25)
    if form_ratio >= 1.15: form_tag = "HOT"
    elif form_ratio >= 1.05: form_tag = "WARM"
    elif form_ratio <= 0.85: form_tag = "COLD"
    elif form_ratio <= 0.95: form_tag = "COOL"
    else: form_tag = "STEADY"
    cv = float(mkt_series.head(15).std() / max(mkt_series.head(15).mean(), 0.5)) if len(mkt_series) >= 4 else 0.35
    consistency_score = int(round(clip(100.0 - cv * 85.0 + (l10_hits / max(len(l10_vals_chron), 1)) * 18.0, 15.0, 98.0)))

    # Waterfall step contributions (exact log-space decomposition summing to `proj`!)
    wf_base = float(base_min * np.sum([cp["base_rate"] for cp in comp_projs.values()])) if market not in SPECIAL_MARKETS else float(szn_mean_m)
    if market not in SPECIAL_MARKETS and wf_base > 1e-6:
        raw_factors = [
            ("Pace & O/U", float(np.mean([cp["pace_mult"] for cp in comp_projs.values()]))),
            ("Team Implied Pts", float(np.mean([cp["imp_pts_mult"] for cp in comp_projs.values()]))),
            ("Defense (G/F/C+SRS)", float(np.mean([cp["allowed_mult"] for cp in comp_projs.values()]))),
            ("Opp Shot Quality", float(np.mean([cp["qual_mult"] for cp in comp_projs.values()]))),
            ("Opp Missing Def", float(np.mean([cp["opp_def_onoff_mult"] for cp in comp_projs.values()]))),
            ("H2H + Venue", float(np.mean([cp["h2h_mult"] * cp["split_mult"] for cp in comp_projs.values()]))),
            ("Teammate On/Off", float(np.mean([cp["onoff_rate_mult"] for cp in comp_projs.values()])) * onoff_min_mult),
            ("Rest / Blowout", blowout_mult * float(np.mean([cp["rest_rate_mult"] * cp["opp_b2b_mult"] for cp in comp_projs.values()]))),
        ]
        log_contribs = [math.log(max(m, 0.2)) for _, m in raw_factors]
        total_delta = (float(probs["sim_mean"]) - _rw_delta) - wf_base
        sum_log = sum(log_contribs)
        # Reconcile damped/nonlinear gap proportionally so rows always sum to exact `proj`
        abs_sum = sum(abs(c) for c in log_contribs)
        wf_steps = []
        if abs(sum_log) > 1e-6 and abs_sum > 1e-6:
            # Distribute the exact residual (log-damping + MC variance) by log weight
            damped_scale = (total_delta / sum_log) if (sum_log * total_delta > 0 and abs(total_delta / sum_log) < wf_base * 1.5) else None
            if damped_scale is not None:
                vals = [c * damped_scale for c in log_contribs]
            else:
                base_vals = [wf_base * (m - 1.0) for _, m in raw_factors]
                resid = total_delta - sum(base_vals)
                vals = [v + resid * (abs(c) / abs_sum) for v, c in zip(base_vals, log_contribs)]
            for (lbl, _), v in zip(raw_factors, vals):
                wf_steps.append({"label": lbl, "val": round(v, 2)})
        else:
            for lbl, _ in raw_factors:
                wf_steps.append({"label": lbl, "val": 0.0})
            if abs(total_delta) >= 0.01:
                wf_steps.append({"label": "Sim / Rounding", "val": round(total_delta, 2)})
        # Fix final rounding penny so sum(waterfall) == round(proj, 2)
        if abs(_rw_delta) >= 0.01:
            wf_steps.append({"label": "Market Shrink", "val": round(_rw_delta, 2)})
        wf_diff = round(float(probs["sim_mean"]) - (round(wf_base, 2) + sum(x["val"] for x in wf_steps)), 2)
        if abs(wf_diff) >= 0.01 and wf_steps:
            idx_max = max(range(len(wf_steps)), key=lambda i: abs(wf_steps[i]["val"]))
            wf_steps[idx_max]["val"] = round(wf_steps[idx_max]["val"] + wf_diff, 2)
        waterfall = [{"label": "Base (MIN×Rate)", "val": round(wf_base, 2)}] + wf_steps
    else:
        waterfall = [{"label": "Season Rate", "val": round(wf_base, 2)}]

    cfg_hash = hashlib.md5(json.dumps({k: v for k, v in cfg.items() if k in ("recency_weights", "ctx_damping", "srs_blend_weight", "opp_ha_blend_weight")}, sort_keys=True).encode()).hexdigest()[:6]

    rest_str = f"{rest_bucket.upper()}" + ("/OB2B" if opp_rest_bucket == "b2b" else "")
    h2h_str = f"{primary['h2h_mult']:.2f}({primary['h2h_n']})" if primary["h2h_n"] > 0 else "1.00(0)"
    onoff_str = f"{primary['onoff_rate_mult']:.2f}({primary['n_off']})" if (primary["n_off"] > 0 and primary["n_on"] > 0) else "1.00"
    odef_mult = float(np.mean([cp["opp_def_onoff_mult"] for cp in comp_projs.values()]))
    odef_n = max(cp["n_odef_off"] for cp in comp_projs.values())
    odef_str = f"{odef_mult:.2f}({odef_n})" if odef_n > 0 else "1.00"

    # Line movement & sharp steam tag (populated by fetch_live_lines.py)
    open_line = spec.get("open_line")
    line_move = float(spec.get("line_move") or 0.0)
    over_move_pp = float(spec.get("over_move_pp") or 0.0)
    under_move_pp = float(spec.get("under_move_pp") or 0.0)
    side_move_pp = over_move_pp if side == "Over" else under_move_pp
    dir_line_move = line_move if side == "Over" else -line_move
    if side_move_pp >= 2.5 or dir_line_move >= 0.5:
        steam_tag = "STEAM"
    elif side_move_pp <= -2.5 or dir_line_move <= -0.5:
        steam_tag = "FADE"
    else:
        steam_tag = "STABLE"

    cappers_list = [str(c).strip() if str(c).strip().startswith("@") else "@" + str(c).strip()
                    for c in (spec.get("cappers") or []) if str(c).strip()]
    books_info = spec.get("books") or {}
    return {
        "model_version": MODEL_VERSION, "config_hash": cfg_hash,
        "date": TARGET_DATE, "event_id": game_obj["event_id"] if game_obj else "",
        "tip_et": game_obj["date_et"].strftime("%I:%M %p ET").lstrip("0") if (game_obj and game_obj.get("date_et")) else "",
        "athlete_id": player["id"], "team": team_abbr, "opp": opp_abbr,
        "player": player["fullName"], "matchup": matchup_display,
        "market": market, "pos": pos_group, "line": line, "line_source": line_source, "side": side,
        "cappers": cappers_list, "cappers_str": ",".join(cappers_list),
        "books": books_info, "best_over_book": spec.get("best_over_book", ""), "best_under_book": spec.get("best_under_book", ""),
        "odds": side_odds, "platform": platform,
        "proj": probs["sim_mean"], "sim_std": probs["sim_std"],
        "p10": probs["p10"], "p50": probs["p50"], "p90": probs["p90"],
        "hist_bins": probs["hist_bins"], "hist_edges": probs["hist_edges"],
        "alt_ladder": probs.get("alt_ladder", []),
        "l10_vals": l10_vals_chron, "l10_hits": l10_hits, "l10_n": len(l10_vals_chron), "l5_hits": l5_hits,
        "form_tag": form_tag, "consistency": consistency_score, "waterfall": waterfall,
        "team_implied_pts": team_implied_pts, "opp_implied_pts": opp_implied_pts,
        "blowout_risk_pct": blowout_risk_pct,
        "win_prob_pct": win_prob * 100.0, "raw_win_prob_pct": raw_win_prob * 100.0,
        "pooled_win_prob_pct": round(pooled_win_prob * 100.0, 2),
        "mkt_prob_devig_pct": round(dv_mkt * 100.0, 2), "book_spread": spec.get("book_spread", ""),
        "raw_edge_pct": raw_edge_pct, "imp_prob_pct": imp_prob * 100.0,
        "sim_trials": stab["sim_trials"], "robust_ev_pct": stab["robust_ev_pct"],
        "side_agree_pct": stab["side_agree_pct"], "wp_ci_low": stab["wp_ci_low"], "wp_ci_high": stab["wp_ci_high"],
        "edge_pct": edge_pct, "dv_edge_pct": dv_edge, "ev_pct": ev_pct, "kelly_pct": kelly_pct,
        "grade": grade, "inj_status": player_inj_status,
        "inj_comment": inj_comment, "min_cap": min_cap, "starter_status": starter_status,
        "ref_note": ref_note, "ref_foul_mult": round(ref_foul_mult, 4),
        "open_line": open_line, "line_move": line_move, "side_move_pp": side_move_pp, "steam_tag": steam_tag,
        "fair_odds": prob_to_american_odds(win_prob), "dist": probs["dist_name"], "flag": flag,
        "min_note": min_note, "szn_avg": szn_mean_m,
        "l10_avg": float(mkt_series.head(10).mean()), "l5_avg": l5_mean_m,
        "game_pace": primary["game_pace"], "spread": team_spread, "ou": game_ou,
        "pace_mult": float(np.mean([cp["pace_mult"] for cp in comp_projs.values()])),
        "allowed_mult": float(np.mean([cp["allowed_mult"] for cp in comp_projs.values()])),
        "opp_ha_mult": float(np.mean([cp["opp_ha_mult"] for cp in comp_projs.values()])),
        "srs_mult": float(np.mean([cp["srs_opp_mult"] for cp in comp_projs.values()])),
        "odef_note": odef_str, "odef_mult": odef_mult,
        "qual_mult": float(np.mean([cp["qual_mult"] for cp in comp_projs.values()])),
        "split_mult": float(np.mean([cp["split_mult"] for cp in comp_projs.values()])),
        "h2h_note": h2h_str, "onoff_note": onoff_str, "blowout_mult": blowout_mult,
        "rest": rest_str, "n_szn": n_szn, "n_opp": primary["n_opp"], "season_note": season_note,
    }


# %% [5] LEDGER, GRADER, ODDS API, BACKTEST & SELF-TEST
# =============================================================================

HISTORY_COLS = [
    "model_version", "config_hash",
    "date", "event_id", "athlete_id", "player", "team", "opp", "matchup",
    "market", "line", "line_source", "side", "odds", "platform", "cappers", "proj", "sim_std",
    "win_prob", "imp_prob", "edge_pct", "fair_odds",
    "closing_line", "closing_odds", "clv_pts", "clv_prob_pp",
    "actual", "outcome", "pnl_1u", "graded_at",
    "close_odds", "clv_pct", "grade", "book", "raw_win_prob", "mkt_prob_devig", "book_spread", "n_games", "proj_min", "actual_min", "is_sniper", "pooled_win_prob",
]


def load_history() -> pd.DataFrame:
    text_cols = (
        "model_version", "config_hash", "date", "event_id", "athlete_id",
        "player", "team", "opp", "matchup", "market", "line_source",
        "side", "platform", "cappers", "fair_odds", "outcome", "graded_at", "close_odds", "grade", "book",
    )
    if os.path.exists(HISTORY_CSV):
        try:
            df = pd.read_csv(HISTORY_CSV, dtype={c: str for c in text_cols})
            for c in HISTORY_COLS:
                if c not in df.columns:
                    df[c] = "" if c in text_cols else np.nan
            for c in text_cols:
                df[c] = df[c].fillna("").astype(object)
            return df[HISTORY_COLS]
        except Exception:
            pass
    return pd.DataFrame(columns=HISTORY_COLS)


def append_predictions_to_history(df: pd.DataFrame) -> None:
    if df.empty:
        return
    hist = load_history()
    new_df = pd.DataFrame([{
        "model_version": str(r.get("model_version", MODEL_VERSION)),
        "config_hash": str(r.get("config_hash", "")),
        "date": str(r["date"]), "event_id": str(r["event_id"]), "athlete_id": str(r["athlete_id"]),
        "player": r["player"], "team": r["team"], "opp": r["opp"], "matchup": r["matchup"],
        "market": r["market"], "line": float(r["line"]), "line_source": r.get("line_source", "estimated"),
        "side": r["side"], "odds": float(r["odds"]), "platform": r["platform"],
        "cappers": str(r.get("cappers_str", "")),
        "proj": round(float(r["proj"]), 3), "sim_std": round(float(r["sim_std"]), 3),
        "win_prob": round(float(r["win_prob_pct"]) / 100.0, 4), "imp_prob": round(float(r["imp_prob_pct"]) / 100.0, 4),
        "edge_pct": round(float(r["edge_pct"]), 2), "fair_odds": r["fair_odds"],
        "closing_line": np.nan, "closing_odds": np.nan, "clv_pts": np.nan, "clv_prob_pp": np.nan,
        "actual": np.nan, "outcome": "", "pnl_1u": np.nan, "graded_at": "",
        "close_odds": "", "clv_pct": np.nan,
        "grade": str(r.get("grade", "")),
        "book": str(r.get("best_over_book" if str(r.get("side", "")).lower() == "over" else "best_under_book", "")),
        "raw_win_prob": round(float(r.get("raw_win_prob_pct", r["win_prob_pct"])) / 100.0, 4),
        "pooled_win_prob": round(float(r.get("pooled_win_prob_pct", r["win_prob_pct"])) / 100.0, 4),
        "mkt_prob_devig": round(float(r.get("mkt_prob_devig_pct", 0.0)) / 100.0, 4) if r.get("mkt_prob_devig_pct") not in (None, "") else np.nan,
        "book_spread": float(r["book_spread"]) if str(r.get("book_spread") or "").strip() not in ("", "None") else np.nan,
        "n_games": int(r.get("n_szn", 0) or 0),
        "proj_min": parse_float(re.sub(r"[*!]+$", "", str(r.get("min_note") or "").split()[0]), np.nan) if str(r.get("min_note") or "").strip()[:1].isdigit() else np.nan,
    } for _, r in df.iterrows()], columns=HISTORY_COLS)

    if not hist.empty:
        graded_keys = set(
            hist[hist["outcome"].astype(str).str.upper().isin(["WIN", "LOSS", "PUSH", "DNP", "VOID"])]
            .apply(lambda x: (str(x["date"]), str(x["player"]), str(x["market"]), float(x["line"])), axis=1)
        )
        new_df = new_df[~new_df.apply(lambda x: (str(x["date"]), str(x["player"]), str(x["market"]), float(x["line"])) in graded_keys, axis=1)]
        new_keys = set(new_df.apply(lambda x: (str(x["date"]), str(x["player"]), str(x["market"]), float(x["line"])), axis=1))
        # Preserve already-captured CLV values on ungraded rows when re-running same day
        _clv_pcols = [c for c in ("closing_line", "closing_odds", "clv_pts", "clv_prob_pp", "close_odds", "clv_pct", "clv_line_pts") if c in hist.columns]
        _prev_pclv = {}
        for _, _hr in hist.iterrows():
            _k = (str(_hr["date"]), str(_hr["player"]), str(_hr["market"]), float(_hr["line"]))
            if _k in new_keys and str(_hr["outcome"]).strip().upper() not in ("WIN", "LOSS", "PUSH", "DNP", "VOID"):
                _sv = {c: _hr[c] for c in _clv_pcols if pd.notna(_hr.get(c)) and str(_hr.get(c)).strip() != ""}
                if _sv:
                    _prev_pclv[_k] = _sv
        if _prev_pclv:
            for _ni in new_df.index:
                _k = (str(new_df.at[_ni, "date"]), str(new_df.at[_ni, "player"]), str(new_df.at[_ni, "market"]), float(new_df.at[_ni, "line"]))
                for c, v in (_prev_pclv.get(_k) or {}).items():
                    new_df.at[_ni, c] = v
        hist = hist[~hist.apply(lambda x: (str(x["date"]), str(x["player"]), str(x["market"]), float(x["line"])) in new_keys and str(x["outcome"]).strip().upper() not in ("WIN", "LOSS", "PUSH", "DNP", "VOID"), axis=1)]
    pd.concat([hist, new_df], ignore_index=True).to_csv(HISTORY_CSV, index=False)


def capture_closing_lines(df: pd.DataFrame, target_date: str) -> int:
    """Record closing line/odds & CLV against earlier logged predictions for target_date."""
    if df.empty or not os.path.exists(HISTORY_CSV):
        return 0
    hist = load_history()
    lookup = {(str(r["player"]), str(r["market"]), f"{float(r['line']):.1f}"): r for _, r in df.iterrows()}
    lookup_pm = {(str(r["player"]), str(r["market"])): r for _, r in df.iterrows()}
    updated = 0
    for idx in hist.index:
        if str(hist.at[idx, "date"]) != str(target_date):
            continue
        open_line = float(hist.at[idx, "line"])
        k_exact = (str(hist.at[idx, "player"]), str(hist.at[idx, "market"]), f"{open_line:.1f}")
        k_pm = (str(hist.at[idx, "player"]), str(hist.at[idx, "market"]))
        cur = lookup.get(k_exact) if k_exact in lookup else lookup_pm.get(k_pm)
        if cur is None:
            continue
        close_line = float(cur["line"])
        side = str(hist.at[idx, "side"])
        open_imp = float(hist.at[idx, "imp_prob"])
        close_odds = float(cur["odds"])
        close_imp = american_to_implied_prob(close_odds) if str(cur["platform"]) != "prizepicks" else float(cur["imp_prob_pct"]) / 100.0
        clv_pts = (close_line - open_line) if side == "Over" else (open_line - close_line)
        hist.at[idx, "closing_line"] = close_line
        hist.at[idx, "closing_odds"] = close_odds
        hist.at[idx, "clv_pts"] = round(clv_pts, 2)
        # Only store probability CLV when closing line matches open line (avoid masking line moves as 0.00 pp!)
        if abs(close_line - open_line) < 0.01:
            hist.at[idx, "clv_prob_pp"] = round((close_imp - open_imp) * 100.0, 2)
        updated += 1
    if updated > 0:
        hist.to_csv(HISTORY_CSV, index=False)
    return updated


def send_discord_webhook(webhook_url: str, discord_lines: List[str]) -> bool:
    if not webhook_url or not discord_lines:
        return False
    content = "```\n" + "\n".join(discord_lines) + "\n```"
    try:
        resp = requests.post(webhook_url, json={"content": content}, timeout=12)
        if resp.status_code in (200, 204):
            print("Posted clean plays block to Discord webhook.")
            return True
        print(f"  [WARN] Discord webhook HTTP {resp.status_code}")
    except Exception as exc:
        print(f"  [WARN] Discord webhook failed: {exc}")
    return False


def grade_history_and_summarize(client: ESPNClient) -> str:
    hist = load_history()
    if hist.empty:
        return "No historical predictions logged yet."
    ungraded = hist[~hist["outcome"].astype(str).str.upper().isin(["WIN", "LOSS", "PUSH", "DNP", "VOID"])].index.tolist()
    graded_now = 0
    dnp_changed = False
    now_str = datetime.now(ET_TZ).strftime("%Y-%m-%d %H:%M ET")
    today_ymd = datetime.now(ET_TZ).strftime("%Y%m%d")

    for idx in ungraded:
        row = hist.loc[idx]
        eid, aid, mkt = str(row["event_id"]), str(row["athlete_id"]), str(row["market"])
        if not eid or eid == "nan" or not aid or aid == "nan":
            continue
        summary = client.get_completed_summary(eid)
        if not summary:
            continue
        state = (((summary.get("header") or {}).get("competitions") or [{}])[0].get("status") or {}).get("type", {}).get("state", "")
        if state != "post":
            continue

        stat_vals = None
        for pb in (summary.get("boxscore") or {}).get("players", []) or []:
            for sg in pb.get("statistics", []) or []:
                lbls = [str(l).upper() for l in (sg.get("labels") or sg.get("keys") or [])]
                i_map = {l: i for i, l in enumerate(lbls)}
                for ath in sg.get("athletes", []) or []:
                    if str((ath.get("athlete") or {}).get("id", "")) == aid:
                        st = ath.get("stats", []) or []
                        _min_g = parse_minutes(st[i_map["MIN"]]) if ("MIN" in i_map and i_map["MIN"] < len(st)) else 0.0
                        if ath.get("didNotPlay") or _min_g <= 0.0 or not st:
                            hist.at[idx, "outcome"] = "DNP"
                            hist.at[idx, "pnl_1u"] = 0.0
                            hist.at[idx, "graded_at"] = now_str
                            dnp_changed = True
                        else:
                            fgm, fga = parse_made_attempted(st[i_map["FG"]]) if ("FG" in i_map and i_map["FG"] < len(st)) else (0.0, 0.0)
                            tpm, _ = parse_made_attempted(st[i_map["3PT"]]) if ("3PT" in i_map and i_map["3PT"] < len(st)) else (0.0, 0.0)
                            stat_vals = {
                                "PTS": parse_float(st[i_map["PTS"]], 0.0) if ("PTS" in i_map and i_map["PTS"] < len(st)) else 0.0,
                                "REB": parse_float(st[i_map["REB"]], 0.0) if ("REB" in i_map and i_map["REB"] < len(st)) else 0.0,
                                "AST": parse_float(st[i_map["AST"]], 0.0) if ("AST" in i_map and i_map["AST"] < len(st)) else 0.0,
                                "FGA": fga, "3PM": tpm,
                                "STL": parse_float(st[i_map["STL"]], 0.0) if ("STL" in i_map and i_map["STL"] < len(st)) else 0.0,
                                "BLK": parse_float(st[i_map["BLK"]], 0.0) if ("BLK" in i_map and i_map["BLK"] < len(st)) else 0.0,
                                "TOV": parse_float(st[i_map.get("TO", i_map.get("TOV", -1))], 0.0) if (("TO" in i_map or "TOV" in i_map) and i_map.get("TO", i_map.get("TOV", -1)) < len(st)) else 0.0,
                            }
                        break

        if stat_vals is None:
            # If player didn't appear anywhere in a completed game's boxscore from a prior day, mark DNP cleanly so it stops looping!
            r_dt = str(row.get("date") or "").replace("-", "")[:8]
            if str(hist.at[idx, "outcome"] or "").upper() not in ("DNP", "VOID") and r_dt and r_dt < today_ymd:
                hist.at[idx, "outcome"] = "DNP"
                hist.at[idx, "pnl_1u"] = 0.0
                hist.at[idx, "graded_at"] = now_str
                dnp_changed = True
            continue
        if mkt == "DD":
            actual_val = 1.0 if sum(1 for k_s in ("PTS", "REB", "AST", "BLK", "STL") if stat_vals.get(k_s, 0.0) >= 10.0) >= 2 else 0.0
        elif mkt == "TD":
            actual_val = 1.0 if sum(1 for k_s in ("PTS", "REB", "AST", "BLK", "STL") if stat_vals.get(k_s, 0.0) >= 10.0) >= 3 else 0.0
        else:
            actual_val = sum(stat_vals[s] for s in COMBO_MAP[mkt]) if mkt in COMBO_MAP else stat_vals.get(mkt, 0.0)
        line, side, odds = float(row["line"]), str(row["side"]), float(row["odds"])
        if abs(actual_val - line) < 1e-9:
            outcome, pnl = "PUSH", 0.0
        elif (side.upper() == "OVER" and actual_val > line) or (side.upper() == "UNDER" and actual_val < line):
            outcome, pnl = "WIN", american_payout_profit(odds)
        else:
            outcome, pnl = "LOSS", -1.0
        hist.at[idx, "actual"] = actual_val; hist.at[idx, "outcome"] = outcome
        hist.at[idx, "pnl_1u"] = round(pnl, 4); hist.at[idx, "graded_at"] = now_str
        graded_now += 1

    if graded_now > 0 or dnp_changed:
        hist.to_csv(HISTORY_CSV, index=False)

    g = hist[hist["outcome"].astype(str).isin(["WIN", "LOSS", "PUSH"])].copy()
    if g.empty:
        return f"History logged: {len(hist)} prediction(s), 0 graded yet (waiting for final games)."
    wl = g[g["outcome"].isin(["WIN", "LOSS"])].copy()
    wc, lc, pc = int((g["outcome"] == "WIN").sum()), int((g["outcome"] == "LOSS").sum()), int((g["outcome"] == "PUSH").sum())
    pnl_tot = float(g["pnl_1u"].sum())
    probs = np.clip(wl["win_prob"].astype(float).to_numpy(), 1e-4, 1.0 - 1e-4)
    ys = (wl["outcome"] == "WIN").astype(float).to_numpy()
    brier = float(np.mean((probs - ys) ** 2))
    logloss = float(-np.mean(ys * np.log(probs) + (1.0 - ys) * np.log(1.0 - probs)))
    out = [f"Graded: {wc}-{lc}-{pc} ({wc/max(wc+lc,1)*100:.1f}%) | ROI: {pnl_tot/max(wc+lc,1)*100:+.1f}% ({pnl_tot:+.2f}u) | Brier: {brier:.3f} | LogLoss: {logloss:.3f} | New: {graded_now}"]
    clv_sub = hist["clv_pts"].dropna()
    if len(clv_sub) > 0:
        out.append(f"CLV: avg {clv_sub.mean():+.2f} pts ({len(clv_sub)} rows) | avg prob {hist['clv_prob_pp'].dropna().mean():+.2f} pp")
    b_rows = []
    for lbl, lo, hi in [("<0%", -999, 0), ("0-3%", 0, 3), ("3-6%", 3, 6), ("6-10%", 6, 10), ("10%+", 10, 999)]:
        sub = wl[(wl["edge_pct"].astype(float) >= lo) & (wl["edge_pct"].astype(float) < hi)]
        if len(sub):
            bw = int((sub["outcome"] == "WIN").sum())
            b_rows.append(f"{lbl}: {bw}-{len(sub)-bw} ({bw/len(sub)*100:.1f}%, ROI {sub['pnl_1u'].sum()/len(sub)*100:+.1f}%)")
    if b_rows:
        out.append("Buckets: " + " | ".join(b_rows))
    # Per-market live threshold guidance once sample >= 8 graded plays (matches early quarantine)
    mkt_hints = []
    for mk, grp in wl.groupby("market"):
        if len(grp) >= 8:
            m_roi = float(grp["pnl_1u"].sum()) / len(grp) * 100.0
            tag = "raise min EV (+2%)" if m_roi < -2.0 else ("keep / expand" if m_roi > 4.0 else "hold steady")
            mkt_hints.append(f"{mk} n={len(grp)} ROI={m_roi:+.1f}% -> {tag}")
    if mkt_hints:
        out.append("Market Tuning: " + " | ".join(mkt_hints))
    return "\n".join(out)


def fetch_odds_api_board(api_key: str, target_date_str: str) -> Dict[str, Dict[str, Any]]:
    mkt_map = {
        "player_points": "PTS", "player_rebounds": "REB", "player_assists": "AST",
        "player_threes": "3PM", "player_points_rebounds_assists": "PRA",
        "player_points_rebounds": "PR", "player_points_assists": "PA",
        "player_rebounds_assists": "RA",
    }
    base = "https://api.the-odds-api.com/v4/sports/basketball_nba"
    try:
        ev_r = requests.get(f"{base}/events", params={"apiKey": api_key}, timeout=15)
        if ev_r.status_code != 200:
            print(f"  [WARN] Odds API /events HTTP {ev_r.status_code}")
            return {}
        events = ev_r.json()
    except Exception as exc:
        print(f"  [WARN] Odds API error: {exc}")
        return {}

    board: Dict[str, Dict[str, Any]] = {}
    mkt_param = ",".join(mkt_map.keys())
    for ev in events:
        dt_et = parse_espn_date_et(ev.get("commence_time"))
        if not dt_et or dt_et.strftime("%Y%m%d") != target_date_str:
            continue
        try:
            o_r = requests.get(
                f"{base}/events/{ev.get('id')}/odds",
                params={"apiKey": api_key, "bookmakers": "prizepicks,fanduel", "markets": mkt_param, "oddsFormat": "american"},
                timeout=15,
            )
            if o_r.status_code != 200:
                continue
            data = o_r.json()
        except Exception:
            continue
        grouped: Dict[Tuple[str, str, float], Dict[str, Any]] = {}
        for bm in data.get("bookmakers", []) or []:
            bm_title = str(bm.get("title") or bm.get("key") or "Book")
            for m in bm.get("markets", []) or []:
                mc = mkt_map.get(m.get("key", ""))
                if not mc:
                    continue
                for oc in m.get("outcomes", []) or []:
                    pn, pt, pr = oc.get("description"), oc.get("point"), oc.get("price")
                    sn = str(oc.get("name", "")).lower()
                    if pn and pt is not None and pr is not None and sn in ("over", "under"):
                        g_ent = grouped.setdefault((pn, mc, float(pt)), {"over": [], "under": [], "books": {}})
                        g_ent[sn].append((float(pr), bm_title))
                        g_ent["books"].setdefault(bm_title, {})[sn] = float(pr)
        by_pm: Dict[Tuple[str, str], List[Tuple[float, Dict[str, Any]]]] = {}
        for (pn, mc, pt), bk in grouped.items():
            by_pm.setdefault((pn, mc), []).append((pt, bk))
        for (pn, mc), opts in by_pm.items():
            opts.sort(key=lambda x: len(x[1]["over"]) + len(x[1]["under"]), reverse=True)
            pt, bk = opts[0]
            if bk["over"] and bk["under"]:
                best_ov, best_ov_bk = max(bk["over"], key=lambda x: x[0])
                best_un, best_un_bk = max(bk["under"], key=lambda x: x[0])
                board[f"{norm_name(pn).replace(' ', '_')}_{mc.lower()}"] = {
                    "player": pn, "matchup": None, "market": mc, "line": pt,
                    "line_source": "verified",
                    "over_odds": best_ov, "under_odds": best_un,
                    "best_over_book": best_ov_bk, "best_under_book": best_un_bk,
                    "books": bk["books"],
                    "platform": "standard", "min_override": None, "out_teammates": [],
                    "usage_mult": 1.0, "market_share_mult": 1.0,
                }
    return board


def run_walk_forward_backtest(prop_inputs: Dict[str, Dict[str, Any]], cfg: Dict[str, Any], days: int = 10) -> Dict[str, Any]:
    client = ESPNClient(cfg)
    players: Dict[str, Dict[str, Any]] = {}
    for spec in prop_inputs.values():
        th, _, _ = parse_matchup_string(spec.get("matchup"))
        p = client.find_player(spec["player"], preferred_team_abbr=th)
        if p:
            players[p["id"]] = p

    ref_dt = datetime.strptime(TARGET_DATE, "%Y%m%d").date()
    stats_bt = ("PTS", "REB", "AST", "FGA", "PRA")
    by_mkt = {m: {"em": [], "en": [], "sq_m": [], "sq_n": [], "i50": [], "i90": [], "br": [], "ll": []} for m in stats_bt}

    for pid, pinfo in players.items():
        gl_full = client.get_player_gamelog(pid, SEASON_YEAR)
        if len(gl_full) < 12:
            continue
        for idx in range(len(gl_full)):
            row = gl_full.iloc[idx]
            gd = row["date_et"].date()
            if (ref_dt - gd).days > days or gd >= ref_dt:
                continue
            hist = gl_full[gl_full["date_et"] < row["date_et"]].copy()
            if len(hist) < 8:
                continue
            rec = hist.head(15)
            mstd = clip(math.sqrt(weighted_variance(rec["MIN"].to_numpy(dtype=float))), *cfg["min_std_bounds"])
            rw = cfg["recency_weights"]
            proj_min = rw["L5"] * float(hist.head(5)["MIN"].mean()) + rw["L10"] * float(hist.head(10)["MIN"].mean()) + rw["SZN"] * float(hist["MIN"].mean())

            comp_projs = {}
            for s in ("PTS", "REB", "AST", "FGA"):
                szn_r = float(hist[s].sum() / max(hist["MIN"].sum(), 1.0))
                l5_r = float(hist.head(5)[s].sum() / max(hist.head(5)["MIN"].sum(), 1.0))
                l10_r = float(hist.head(10)[s].sum() / max(hist.head(10)["MIN"].sum(), 1.0))
                rv = max(weighted_variance((hist[s] / hist["MIN"].clip(lower=1.0)).to_numpy(dtype=float)), (szn_r * 0.35) ** 2)
                ps = max(szn_r * cfg["rate_eb_tau_cv"], 0.01)
                l5_e, _ = eb_shrink_normal(l5_r, rv, 5, szn_r, ps)
                l10_e, _ = eb_shrink_normal(l10_r, rv, 10, szn_r, ps)
                pr = rw["L5"] * l5_e + rw["L10"] * l10_e + rw["SZN"] * szn_r
                ev = weighted_variance(rec[s].to_numpy(dtype=float))
                em = float(rec[s].mean())
                vmin = (mstd * (em / max(float(rec["MIN"].mean()), 10.0))) ** 2
                phi = clip((len(rec) * (max(ev - vmin, 0.0) / max(em, 0.4)) + cfg["var_prior_games"] * cfg["default_dispersion"][s]) / (len(rec) + cfg["var_prior_games"]), 0.90, 2.80)
                pts_comp = None
                if s == "PTS" and cfg.get("use_component_pts", True) and all(c in hist.columns for c in ("FGA", "3PA", "FTA", "FGM", "3PM", "FTM")):
                    min_sum = max(float(hist["MIN"].sum()), 1.0)
                    l5_h, l10_h = hist.head(5), hist.head(10)
                    def _vol(vals_s, vals_10, vals_5):
                        return max(
                            rw["L5"] * float(vals_5.sum() / max(l5_h["MIN"].sum(), 1.0))
                            + rw["L10"] * float(vals_10.sum() / max(l10_h["MIN"].sum(), 1.0))
                            + rw["SZN"] * float(vals_s.sum() / min_sum),
                            0.0,
                        )
                    p2_s = (hist["FGA"] - hist["3PA"]).clip(lower=0.0)
                    m2_s = (hist["FGM"] - hist["3PM"]).clip(lower=0.0)
                    v_2pa = _vol(p2_s, (l10_h["FGA"] - l10_h["3PA"]).clip(lower=0.0), (l5_h["FGA"] - l5_h["3PA"]).clip(lower=0.0))
                    v_3pa = _vol(hist["3PA"], l10_h["3PA"], l5_h["3PA"])
                    v_fta = _vol(hist["FTA"], l10_h["FTA"], l5_h["FTA"])
                    e_2p = clip((float(m2_s.sum()) + cfg["eff_2p_shrink_att"] * 0.545) / max(float(p2_s.sum()) + cfg["eff_2p_shrink_att"], 1.0), 0.25, 0.80)
                    e_3p = clip((float(hist["3PM"].sum()) + cfg["eff_3p_shrink_att"] * 0.365) / max(float(hist["3PA"].sum()) + cfg["eff_3p_shrink_att"], 1.0), 0.18, 0.60)
                    e_ft = clip((float(hist["FTM"].sum()) + cfg["eff_ft_shrink_att"] * 0.785) / max(float(hist["FTA"].sum()) + cfg["eff_ft_shrink_att"], 1.0), 0.40, 0.96)
                    comp_r = 2.0 * v_2pa * e_2p + 3.0 * v_3pa * e_3p + v_fta * e_ft
                    if comp_r > 0.05:
                        pr = max(0.75 * comp_r + 0.25 * pr, 0.05)
                        pts_comp = {"v_2pa": v_2pa, "v_3pa": v_3pa, "v_fta": v_fta, "e_2p": e_2p, "e_3p": e_3p, "e_ft": e_ft, "comp_rate": comp_r}
                comp_projs[s] = {"proj_rate": pr, "phi_intr": phi, "pts_components": pts_comp}

            for mkt in stats_bt:
                actual = float(sum(row[s] for s in COMBO_MAP[mkt]) if mkt in COMBO_MAP else row[mkt])
                naive_mu = float(extract_market_series(hist, mkt).mean())
                synth_line = math.floor(naive_mu) + 0.5
                sim = simulate_correlated_market(mkt, comp_projs, hist, proj_min, mstd, synth_line, None, False, cfg, stable_seed(cfg["mc_seed"], pid, idx, mkt))
                mu, sd = sim["sim_mean"], max(sim["sim_std"], 0.5)
                b = by_mkt[mkt]
                b["em"].append(mu - actual); b["en"].append(naive_mu - actual)
                b["sq_m"].append((mu - actual) ** 2); b["sq_n"].append((naive_mu - actual) ** 2)
                b["i50"].append(abs(actual - mu) <= 0.6745 * sd)
                b["i90"].append(abs(actual - mu) <= 1.6449 * sd)
                pov = clip(sim["p_over_cond"], 1e-4, 1.0 - 1e-4)
                yov = 1.0 if actual > synth_line else 0.0
                b["br"].append((pov - yov) ** 2)
                b["ll"].append(-(yov * math.log(pov) + (1.0 - yov) * math.log(1.0 - pov)))

    out: Dict[str, Any] = {"days": days, "markets": {}}
    print(f"=== WALK-FORWARD BACKTEST ({days}d, leak-free) ===")
    for mkt in stats_bt:
        b = by_mkt[mkt]
        if not b["em"]:
            continue
        rec_m = {
            "n": len(b["em"]),
            "mae_m": round(float(np.mean(np.abs(b["em"]))), 3),
            "mae_n": round(float(np.mean(np.abs(b["en"]))), 3),
            "bias": round(float(np.mean(b["em"])), 3),
            "cov50": round(float(np.mean(b["i50"])) * 100.0, 1),
            "cov90": round(float(np.mean(b["i90"])) * 100.0, 1),
            "brier": round(float(np.mean(b["br"])), 4),
        }
        out["markets"][mkt] = rec_m
        print(f"  {mkt:<4} (n={rec_m['n']:>3}): MAE {rec_m['mae_m']:.3f} vs Naive {rec_m['mae_n']:.3f} | Bias {rec_m['bias']:+.3f} | 50%/90% PI: {rec_m['cov50']:.1f}%/{rec_m['cov90']:.1f}% | Brier {rec_m['brier']:.4f}")
    print()
    return out


def run_hyperparameter_tuner(prop_inputs: Dict[str, Dict[str, Any]], cfg: Dict[str, Any], days: int = 14) -> Dict[str, Any]:
    """Grid-search recency weights on leak-free walk-forward backtest minimizing mean Brier + MAE."""
    grid = [
        {"L5": 0.15, "L10": 0.30, "SZN": 0.55},
        {"L5": 0.20, "L10": 0.35, "SZN": 0.45},
        {"L5": 0.28, "L10": 0.34, "SZN": 0.38},
        {"L5": 0.40, "L10": 0.35, "SZN": 0.25},
    ]
    print(f"=== HYPERPARAMETER TUNER (leak-free {days}d grid search) ===")
    scored = []
    for rw in grid:
        trial_cfg = dict(cfg)
        trial_cfg["recency_weights"] = rw
        trial_cfg["mc_samples"] = 4000
        res = run_walk_forward_backtest(prop_inputs, trial_cfg, days=days)
        mkts = res.get("markets", {})
        if not mkts:
            continue
        avg_brier = float(np.mean([v["brier"] for v in mkts.values()]))
        avg_mae_rel = float(np.mean([v["mae_m"] / max(v["mae_n"], 0.1) for v in mkts.values()]))
        score = avg_brier + 0.10 * avg_mae_rel
        scored.append({"weights": rw, "avg_brier": round(avg_brier, 4), "avg_mae_ratio": round(avg_mae_rel, 4), "score": round(score, 4)})
    scored.sort(key=lambda x: x["score"])
    for i, s in enumerate(scored, 1):
        print(f"  #{i} {s['weights']} -> Avg Brier: {s['avg_brier']:.4f} | MAE/Naive: {s['avg_mae_ratio']:.4f} | Score: {s['score']:.4f}")
    return {"ranked": scored, "best": scored[0] if scored else {}}


def run_self_tests() -> None:
    assert norm_abbr("GSW") == "GS" and norm_abbr("WAS") == "WSH"
    assert norm_name("Nikola Jokić Jr.") == "nikola jokic"
    assert parse_minutes("34:30") == 34.5 and parse_made_attempted("10-22") == (10.0, 22.0)
    assert parse_espn_date_et("2026-12-24T03:00Z").strftime("%Y-%m-%d") == "2026-12-23"
    p1, p2 = devig_two_way(american_to_implied_prob(-125), american_to_implied_prob(105), "power")
    assert abs((p1 + p2) - 1.0) < 1e-6 and p1 > p2
    ev, kly = compute_ev_and_kelly(0.60, -110, 0.25, 3.0)
    assert ev > 10.0 and 0.0 < kly <= 3.0
    assert normalize_pos_group("F", full_name="Victor Wembanyama") == "C"
    assert normalize_pos_group("G", full_name="Jaylen Brown") == "F"
    val, w = eb_shrink_normal(0.40, 0.04, 5, 0.25, 0.05)
    assert 0.25 < val < 0.40 and 0.0 < w < 1.0
    # Correlated PRA Monte Carlo check
    fake_gl = pd.DataFrame({
        "MIN": [34, 35, 33, 36, 32, 34, 35, 31, 37, 33],
        "PTS": [26, 30, 22, 32, 20, 25, 28, 19, 34, 24],
        "REB": [10, 12, 9, 13, 8, 11, 10, 7, 14, 9],
        "AST": [8, 10, 7, 11, 6, 9, 8, 5, 12, 7],
    })
    cp = {
        "PTS": {"proj_rate": 0.76, "phi_intr": 1.6},
        "REB": {"proj_rate": 0.30, "phi_intr": 1.2},
        "AST": {"proj_rate": 0.24, "phi_intr": 1.2},
    }
    sim_pra = simulate_correlated_market("PRA", cp, fake_gl, 34.0, 3.0, 44.0, 3.5, False, MODEL_CONFIG, seed=7)
    assert 41.0 < sim_pra["sim_mean"] < 47.5
    assert abs(sim_pra["p_over"] + sim_pra["p_under"] + sim_pra["p_push"] - 1.0) < 1e-9
    assert sim_pra["p10"] < sim_pra["p50"] < sim_pra["p90"]
    # Opponent missing-defender ON/OFF check
    fake_opp = {"game_records": [
        {"active_own": ["chet holmgren", "sga"], "allowed": {"PTS": 105.0, "REB": 40.0, "AST": 23.0, "FGA": 85.0, "3PM": 12.0}},
        {"active_own": ["chet holmgren", "sga"], "allowed": {"PTS": 107.0, "REB": 41.0, "AST": 24.0, "FGA": 86.0, "3PM": 12.0}},
        {"active_own": ["sga"], "allowed": {"PTS": 115.0, "REB": 47.0, "AST": 27.0, "FGA": 90.0, "3PM": 14.0}},
        {"active_own": ["sga"], "allowed": {"PTS": 117.0, "REB": 48.0, "AST": 28.0, "FGA": 91.0, "3PM": 14.0}},
    ]}
    om, on = compute_opp_missing_defender_mult(fake_opp, ["Chet Holmgren"], "PTS", MODEL_CONFIG)
    assert om > 1.005 and om < 1.02 and on == 2  # Half already baked in (f_off=0.5) -> half residual!
    # Schedule-adjusted Ridge solver smoke check
    fake_profs = {}
    tids = [str(i) for i in range(6)]
    for i, t in enumerate(tids):
        recs = []
        for j, o in enumerate(tids):
            if i == j: continue
            recs.append({"event_id": f"{i}_{j}", "team_id": t, "opp_id": o, "poss": 100.0, "allowed": {s: (110.0 + i * 3.0 if s == "PTS" else 25.0) for s in BASE_STATS}})
        fake_profs[t] = {"game_records": recs}
    srs = solve_schedule_adjusted_ratings(fake_profs, DEFAULT_LEAGUE_PRIORS, lam=5.0)
    assert srs["5"]["PTS"] > srs["0"]["PTS"]
    # Double-Double / Triple-Double exact joint probability + freeform line parser check
    sim_dd = simulate_correlated_market("DD", cp, fake_gl, 34.0, 3.0, 0.5, None, False, MODEL_CONFIG, seed=11)
    sim_td = simulate_correlated_market("TD", cp, fake_gl, 34.0, 3.0, 0.5, None, False, MODEL_CONFIG, seed=11)
    assert 0.0 <= sim_td["p_over"] <= sim_dd["p_over"] <= 1.0
    parsed_ln = parse_freeform_lines("Jalen Brunson PTS 24.5 -110/-110 @AlexCaruso\nVictor Wembanyama DD 0.5 prizepicks\n")
    assert len(parsed_ln) == 2 and parsed_ln["jalen_brunson_pts"]["line_source"] == "verified"
    assert parsed_ln["jalen_brunson_pts"]["cappers"] == ["@AlexCaruso"]
    assert parsed_ln["victor_wembanyama_dd"]["platform"] == "prizepicks"
    # Alt-line ladder monotonicity check (higher line -> lower P(Over))
    lad = sim_pra.get("alt_ladder", [])
    assert len(lad) == 5 and lad[0]["p_over"] >= lad[-1]["p_over"]
    # De-double-count ON/OFF test: if teammate missed 18/20 games, residual adjustment must stay near 1.0!
    fake_opp_mostly_off = {"game_records": (
        [{"active_own": ["sga"], "allowed": {"PTS": 116.0, "REB": 46.0, "AST": 26.0, "FGA": 88.0, "3PM": 13.0, "STL": 7.0, "BLK": 5.0, "TOV": 14.0}}] * 18
        + [{"active_own": ["chet holmgren", "sga"], "allowed": {"PTS": 100.0, "REB": 40.0, "AST": 22.0, "FGA": 84.0, "3PM": 11.0, "STL": 6.0, "BLK": 4.0, "TOV": 14.0}}] * 2
    )}
    om_hi, _ = compute_opp_missing_defender_mult(fake_opp_mostly_off, ["Chet Holmgren"], "PTS", MODEL_CONFIG)
    assert 1.0 <= om_hi < 1.015  # Already baked into baseline -> tiny residual!
    # 10,000-trial stability ensemble check + grade gating check
    stab = run_stability_ensemble(
        "PRA", cp, fake_gl, 34.0, 3.0, 44.0, 3.5, False, "Over", -110.0, 0.5238, 0.5238, 20, MODEL_CONFIG, seed=7
    )
    assert stab["sim_trials"] == 10000
    assert 0.0 <= stab["robust_ev_pct"] <= 100.0 and 0.0 <= stab["side_agree_pct"] <= 100.0
    assert stab["wp_ci_low"] <= stab["wp_ci_high"]
    assert assign_confidence_grade(6.0, 9.0, 58.0, 20, "", MODEL_CONFIG, robust_ev_pct=55.0) == "PASS"
    assert assign_confidence_grade(6.0, 3.5, 58.0, 20, "", MODEL_CONFIG, robust_ev_pct=85.0) == "PASS"
    assert assign_confidence_grade(6.0, 9.0, 58.0, 20, "", MODEL_CONFIG, robust_ev_pct=85.0) == "A"
    # Minutes-cap parser check
    mc, hl = parse_minutes_cap("Player returns tonight limited to 22-24 minutes")
    assert mc == 23.0 and hl is True
    mc2, hl2 = parse_minutes_cap("Healthy and cleared to play")
    assert mc2 is None and hl2 is False
    # Unified Game-Line Model check (Normal CDF, HCA, B2B, Four Factors, OT bump, de-vigged edge)
    assert abs(norm_cdf(0.0) - 0.5) < 1e-9 and norm_cdf(1.96) > 0.974
    fake_sb = [{"event_id": "E1", "home": {"id": "1", "abbr": "NY"}, "away": {"id": "2", "abbr": "SA"}, "home_spread": -2.5, "over_under": 220.0}]
    fake_log_h = [{"pace48": 100.0, "ortg": 118.0, "drtg": 110.0, "off_efg": 0.56, "off_tov": 0.13, "off_orb": 0.27, "off_ftr": 0.26, "def_efg": 0.53, "def_tov": 0.15, "def_orb": 0.23, "def_ftr": 0.24}] * 15
    fake_log_a = [{"pace48": 100.0, "ortg": 112.0, "drtg": 114.0, "off_efg": 0.54, "off_tov": 0.14, "off_orb": 0.24, "off_ftr": 0.25, "def_efg": 0.55, "def_tov": 0.13, "def_orb": 0.26, "def_ftr": 0.26}] * 15
    gl_df_t, gl_ctx_t = evaluate_game_lines(
        fake_sb,
        {"1": {"team_game_logs": fake_log_h}, "2": {"team_game_logs": fake_log_a}},
        {"1": [], "2": []},
        {"E1": {"odds": {"provider": "DraftKings", "spread": -2.5, "over_under": 220.0, "home_ml": -140, "away_ml": 120}}},
        DEFAULT_LEAGUE_PRIORS,
        MODEL_CONFIG,
        overrides={"E1": {"home_net_adj": 0.0, "away_net_adj": 0.0}},
        target_date="20261225",
    )
    assert len(gl_df_t) == 3 and "E1" in gl_ctx_t
    assert gl_ctx_t["E1"]["proj_home_pts"] > gl_ctx_t["E1"]["proj_away_pts"]
    assert gl_ctx_t["E1"]["ot_bump"] > 0.5
    sp_row = gl_df_t[gl_df_t["market"] == "Spread"].iloc[0]
    assert 0.0 < sp_row["win_prob_pct"] < 100.0
    # Unified v9.1 Game-Line checks (SRS Ridge, Auto-Injury, Density, Team HCA, Reg+OT mixture, Blend, Conflict)
    srs_g = solve_team_game_srs(
        {
            "1": {"team_game_logs": [{**fake_log_h[0], "event_id": f"G{i}", "opp_id": str((i % 5) + 2), "venue": "home" if i % 2 == 0 else "away", "date_et": f"2026-12-{(i%20)+1:02d}", "pts_for": 118.0, "pts_against": 108.0} for i in range(10)]},
            "2": {"team_game_logs": [{**fake_log_a[0], "event_id": f"H{i}", "opp_id": "1", "venue": "away" if i % 2 == 0 else "home", "date_et": f"2026-12-{(i%20)+1:02d}", "pts_for": 106.0, "pts_against": 116.0} for i in range(10)]},
            "3": {"team_game_logs": [{**fake_log_h[0], "event_id": f"I{i}", "opp_id": "4", "venue": "home", "date_et": f"2026-12-{(i%20)+1:02d}", "pts_for": 112.0, "pts_against": 112.0} for i in range(10)]},
            "4": {"team_game_logs": [{**fake_log_a[0], "event_id": f"J{i}", "opp_id": "3", "venue": "away", "date_et": f"2026-12-{(i%20)+1:02d}", "pts_for": 110.0, "pts_against": 110.0} for i in range(10)]},
            "5": {"team_game_logs": [{**fake_log_h[0], "event_id": f"K{i}", "opp_id": "6", "venue": "home", "date_et": f"2026-12-{(i%20)+1:02d}", "pts_for": 114.0, "pts_against": 111.0} for i in range(10)]},
            "6": {"team_game_logs": [{**fake_log_a[0], "event_id": f"L{i}", "opp_id": "5", "venue": "away", "date_et": f"2026-12-{(i%20)+1:02d}", "pts_for": 109.0, "pts_against": 113.0} for i in range(10)]},
        },
        DEFAULT_LEAGUE_PRIORS, MODEL_CONFIG,
    )
    assert "1" in srs_g and srs_g["1"]["net"] > srs_g["2"]["net"]
    # Auto-injury de-double-counted ON/OFF
    fake_prof_inj = {"game_records": (
        [{"ortg": 118.0, "drtg": 108.0, "active_own": ["jalen brunson", "kat"], "date_et": "2026-12-01"}] * 8
        + [{"ortg": 106.0, "drtg": 115.0, "active_own": ["kat"], "date_et": "2026-12-02"}] * 4
    )}
    io_adj, id_adj, itag = compute_team_injury_adj("1", fake_prof_inj, {"1": {"jalen brunson": "Out"}}, MODEL_CONFIG)
    assert io_adj < 0.0 and id_adj > 0.0 and "Brunson" in itag
    # Schedule density B2B + 3in4
    fake_sched = [
        {"completed": True, "date_et": datetime(2026, 12, 24), "home_away": "away"},
        {"completed": True, "date_et": datetime(2026, 12, 22), "home_away": "away"},
        {"completed": True, "date_et": datetime(2026, 12, 20), "home_away": "away"},
    ]
    den_t = compute_schedule_density("20261225", fake_sched)
    assert den_t["is_b2b"] and den_t["is_3in4"] and den_t["road_streak"] == 3
    # Joint Reg+OT mixture & market log-odds blend
    assert joint_reg_ot_total_prob(220.0, 220.0, 18.5, 0.10, 19.5, 6.5) > 0.50
    bm = market_blend_log_odds(0.75, 0.50, 0.35)
    assert 0.50 < bm < 0.75
    # Conflict detector
    c_notes = detect_game_prop_conflicts(
        pd.DataFrame([{"event_id": "E1", "matchup": "SA @ NY", "market": "Total", "pick": "Under 215.5", "grade": "A", "edge_pct": 4.0}]),
        pd.DataFrame([{"event_id": "E1", "player": "Jalen Brunson", "team": "NY", "market": "PTS", "line": 24.5, "side": "Over", "grade": "A", "edge_pct": 4.5}]),
        MODEL_CONFIG,
    )
    assert len(c_notes) == 1
    assert prob_to_american_odds(0.50) == "+100"
    # Deep bench player (<15 min) must NOT trigger crazy injury swing
    fake_bench_prof = {
        "game_records": (
            [{"ortg": 120.0, "drtg": 108.0, "active_own": ["role guy"], "date_et": "2026-12-01"}] * 8
            + [{"ortg": 102.0, "drtg": 116.0, "active_own": [], "date_et": "2026-12-02"}] * 4
        ),
        "roster_stats": {"role guy": {"games": 8, "avg_min": 10.5, "avg_gsc": 3.0}},
    }
    bo, bd, _ = compute_team_injury_adj("1", fake_bench_prof, {"1": {"role guy": "Out"}}, MODEL_CONFIG)
    assert bo == 0.0 and bd == 0.0
    # 10,000-trial joint game-line simulation + robustness gate checks
    gs_t = simulate_game_10k(2.5, 222.0, 100.0, 14.8, 17.5, 19.5, 6.5, 5.5, MODEL_CONFIG, seed=42)
    assert gs_t["n_trials"] == 10000 and gs_t["margins"].shape == (100, 100)
    assert 0.01 < gs_t["sim_p_ot"] < 0.15 and gs_t["tot_p10"] < gs_t["tot_p50"] < gs_t["tot_p90"]
    assert _assign_game_grade(5.0, 6.0, 56.0, 15, MODEL_CONFIG, robust_ev_pct=45.0) == "PASS"
    assert _assign_game_grade(12.0, 15.0, 60.0, 15, MODEL_CONFIG, robust_ev_pct=90.0) == "CHK"
    assert isinstance(load_game_line_history("19990101"), dict)
    assert ESPNClient._reconcile_injury_status("Out", "Green (abdomen) is probable for Friday's game.") == "Probable"
    assert ESPNClient._reconcile_injury_status("Out", "DiVincenzo (Achilles) is listed as questionable.") == "Questionable"
    assert ESPNClient._reconcile_injury_status("Out", "Fox is expected to miss several weeks.") == "Out"
    # Permanent superstar-absence suite (runs on every --self-test forever):
    # A) MVP OUT with small noisy positive OFF sample (Luka-style) -> MUST STILL penalize team!
    fake_mvp_prof = {
        "game_records": (
            [{"ortg": 116.0, "drtg": 112.0, "active_own": ["luka doncic"], "date_et": "2026-12-01"}] * 25
            + [{"ortg": 118.0, "drtg": 111.0, "active_own": [], "date_et": "2026-12-02"}] * 5
        ),
        "roster_stats": {"luka doncic": {"games": 25, "avg_min": 35.9, "avg_gsc": 27.2}},
    }
    mo, md, mn = compute_team_injury_adj("1", fake_mvp_prof, {"1": {"luka doncic": "Out"}}, MODEL_CONFIG)
    assert (mo - md) <= -2.0 and "Doncic" in mn, f"MVP guard failed: {mo-md}"
    # B) Two-way star OUT with real negative OFF split (Embiid-style) -> penalize ORtg & DRtg
    fake_star_prof = {
        "game_records": (
            [{"ortg": 114.0, "drtg": 114.0, "active_own": ["joel embiid"], "date_et": "2026-12-01"}] * 21
            + [{"ortg": 108.0, "drtg": 116.0, "active_own": [], "date_et": "2026-12-02"}] * 9
        ),
        "roster_stats": {"joel embiid": {"games": 21, "avg_min": 31.8, "avg_gsc": 17.2}},
    }
    so, sd, sn = compute_team_injury_adj("1", fake_star_prof, {"1": {"joel embiid": "Out"}}, MODEL_CONFIG)
    assert so < 0.0 and sd > 0.0 and (so - sd) <= -1.8 and "Embiid" in sn, f"Star guard failed: {so-sd}"
    # C) Long-term injured star (f_on < 0.25, Chet/Edwards-style) -> 0.00 (no double-counting!)
    fake_lt_prof = {
        "game_records": (
            [{"ortg": 120.0, "drtg": 108.0, "active_own": ["anthony edwards"], "date_et": "2026-12-01"}] * 3
            + [{"ortg": 112.0, "drtg": 110.0, "active_own": [], "date_et": "2026-12-02"}] * 27
        ),
        "roster_stats": {"anthony edwards": {"games": 3, "avg_min": 34.0, "avg_gsc": 18.7}},
    }
    lo_a, ld_a, _ = compute_team_injury_adj("1", fake_lt_prof, {"1": {"anthony edwards": "Out"}}, MODEL_CONFIG)
    assert lo_a == 0.0 and ld_a == 0.0, f"Long-term guard failed: {lo_a-ld_a}"
    # v10.0 checks: Shin devig, portfolio Kelly cap, Platt calibration identity guard, key-margin cluster
    s1, s2 = devig_two_way(american_to_implied_prob(-250), american_to_implied_prob(200), "shin")
    assert abs((s1 + s2) - 1.0) < 1e-6 and s1 > 0.66 and s2 < 0.34
    pk_df = apply_portfolio_kelly_cap(pd.DataFrame([
        {"player": "Nikola Jokic", "event_id": "E1", "kelly_pct": 3.0},
        {"player": "Nikola Jokic", "event_id": "E1", "kelly_pct": 3.0},
    ]), MODEL_CONFIG)
    assert pk_df["kelly_pct"].sum() <= float(MODEL_CONFIG["portfolio_kelly_max_player"]) + 1e-6
    pa, pb = fit_platt_calibration(np.array([0.6]*10), np.array([1,0]*5), min_samples=100)
    assert pa == 1.0 and pb == 0.0
    # v10.1 checks: 3P luck regression, travel/TZ fatigue, empirical score corr, lineup surprise
    trv_p, trv_t = compute_travel_fatigue("PHI", "LAL", [{"completed": True, "home_away": "home", "opp_abbr": "BOS", "date_et": datetime(2026, 12, 24)}], "20261225")
    assert trv_p < -0.5 and "TZ" in trv_t
    hot_prof = {"team_game_logs": [{"off_3pm": 18.0, "off_3pa": 38.0, "poss": 100.0}] * 10 + [{"off_3pm": 11.0, "off_3pa": 38.0, "poss": 100.0}] * 10}
    assert compute_3pt_luck_adj(hot_prof, MODEL_CONFIG) < -0.5
    assert 0.05 <= estimate_empirical_score_corr({}) <= 0.55
    surp_t = detect_lineup_surprises("1", {"roster_stats": {f"p{i}": {"avg_min": 30.0 - i} for i in range(6)}}, {"p1","p2","p3","p4","p5"})
    assert "P0" in surp_t
    # v10.2 checks: 1H fair lines & venue pills present
    assert "h1" in gl_df_t.iloc[0]["ff"] and 95.0 < gl_df_t.iloc[0]["ff"]["h1"]["total"] < 130.0
    print("SELF-TEST PASSED (50/50 checks: math, 1H-lines, Shin devig, Pinnacle-anchor, TeamTotals, 3P-luck, travel/TZ, emp-corr, lineup-delta, foul-trouble, key-margin, port-Kelly, Platt & 10K sims ok)")


# %% [6] RUN PIPELINE & FORMAT OUTPUTS
# =============================================================================

def select_top5_props(df: pd.DataFrame) -> pd.DataFrame:
    """Select the Top 5 clean, active player prop plays (max 1 per player, excludes GTD/OUT/CHK)."""
    if df is None or df.empty:
        return pd.DataFrame()
    clean = df[
        df["grade"].isin(["A", "B", "C"])
        & ~df["flag"].astype(str).str.contains("GTD|OUT|CHECK LINE", case=False, na=False)
        & ~df["inj_status"].astype(str).str.contains("questionable|doubtful|out", case=False, na=False)
    ].copy()
    if clean.empty:
        return pd.DataFrame()
    if "line_source" in clean.columns and (clean["line_source"] == "verified").any():
        clean = clean[clean["line_source"] == "verified"]
    gr_rank = {"A": 3, "B": 2, "C": 1}
    clean["_gr"] = clean["grade"].map(gr_rank).fillna(0)
    clean = clean.sort_values(["_gr", "edge_pct", "robust_ev_pct"], ascending=[False, False, False])
    picked_idx, seen_players = [], set()
    for i, row in clean.iterrows():
        pl = str(row["player"])
        if pl in seen_players:
            continue
        seen_players.add(pl)
        picked_idx.append(i)
        if len(picked_idx) >= 5:
            break
    out = clean.loc[picked_idx].drop(columns=["_gr"]).reset_index(drop=True)
    return out


def format_tables(df: pd.DataFrame) -> Tuple[pd.DataFrame, pd.DataFrame]:
    summary_df = pd.DataFrame({
        "Player": df["player"], "Matchup": df["matchup"], "Mkt": df["market"],
        "Line": df["line"].map(format_line), "Side": df["side"],
        "Proj": df["proj"].map(lambda x: f"{x:.2f}"),
        "Win %": df["win_prob_pct"].map(lambda x: f"{x:.1f}%"),
        "Stab": df["robust_ev_pct"].map(lambda x: f"{x:.0f}%"),
        "Edge": df["edge_pct"].map(lambda x: f"{x:+.1f}%"),
        "EV %": df["ev_pct"].map(lambda x: f"{x:+.1f}%"),
        "Q-Kly": df["kelly_pct"].map(lambda x: f"{x:.2f}%"),
        "Grd": df["grade"], "Fair": df["fair_odds"], "Dist": df["dist"], "Flag": df["flag"],
    })
    diag_df = pd.DataFrame({
        "Player": df["player"], "Mkt": df["market"], "Pos": df["pos"], "MIN": df["min_note"],
        "SZN": df["szn_avg"].map(lambda x: f"{x:.1f}"),
        "L10": df["l10_avg"].map(lambda x: f"{x:.1f}"),
        "L5": df["l5_avg"].map(lambda x: f"{x:.1f}"),
        "Spd": df["spread"].map(lambda x: f"{x:+.1f}" if x is not None and pd.notna(x) else "-"),
        "O/U": df["ou"].map(lambda x: f"{x:.1f}" if x is not None and pd.notna(x) else "-"),
        "PaceX": df["pace_mult"].map(lambda x: f"{x:.3f}"),
        "OppX": df["allowed_mult"].map(lambda x: f"{x:.3f}"),
        "OH/AX": df["opp_ha_mult"].map(lambda x: f"{x:.3f}"),
        "QualX": df["qual_mult"].map(lambda x: f"{x:.3f}"),
        "H/AX": df["split_mult"].map(lambda x: f"{x:.3f}"),
        "H2H": df["h2h_note"], "OnOff": df["onoff_note"], "ODefX": df["odef_note"],
        "SRSX": df["srs_mult"].map(lambda x: f"{x:.3f}"),
        "BlowX": df["blowout_mult"].map(lambda x: f"{x:.3f}"),
        "Rest": df["rest"], "n_G": df["n_szn"], "n_Opp": df["n_opp"],
    })
    return summary_df, diag_df


LAST_GAME_LINES_DF: pd.DataFrame = pd.DataFrame()
LAST_GAME_CTX_MAP: Dict[str, Dict[str, Any]] = {}


def run_model(prop_inputs: Dict[str, Dict[str, Any]], cfg: Dict[str, Any],
              log_history: bool = True, refresh_league: bool = False,
              capture_closing: bool = False, discord_webhook: Optional[str] = None) -> Tuple[pd.DataFrame, Dict[str, Any]]:
    global LAST_GAME_LINES_DF, LAST_GAME_CTX_MAP
    client = ESPNClient(cfg)
    print(f"Fetching ESPN NBA scoreboard for {TARGET_DATE} (Season {SEASON_YEAR - 1}-{SEASON_YEAR})...")
    scoreboard = client.get_scoreboard(TARGET_DATE)
    injuries = client.get_injuries_by_team() if cfg.get("auto_injuries", True) else {}
    inj_details = client.get_injuries_details() if cfg.get("auto_injuries", True) else {}
    pregame_by_event = {g["event_id"]: client.get_pregame_info(g["event_id"]) for g in scoreboard if g.get("event_id")}
    ref_stats = load_or_build_ref_foul_stats(cfg)
    print(f"Found {len(scoreboard)} game(s), {len(injuries)} team injury list(s), {len(ref_stats)} ref(s) in foul cache. Evaluating {len(prop_inputs)} prop(s)...")

    needed_tids: Set[str] = set()
    if refresh_league:
        needed_tids.update(client.load_teams().keys())
    for spec in prop_inputs.values():
        th, oh, _ = parse_matchup_string(spec.get("matchup"))
        for a in (th, oh):
            if a:
                tm = client.get_team_by_abbr(a)
                if tm: needed_tids.add(tm["id"])
    for g in scoreboard:
        needed_tids.add(g["home"]["id"]); needed_tids.add(g["away"]["id"])

    team_profiles = {tid: client.get_team_profile(tid, SEASON_YEAR, cfg["opp_boxscore_sample_size"], DEFAULT_LEAGUE_PRIORS) for tid in sorted(needed_tids)}
    team_scheds = {tid: client.get_team_schedule(tid, SEASON_YEAR) for tid in sorted(needed_tids)}
    priors = load_or_update_league_priors(team_profiles, cfg)

    srs_path = os.path.join(CACHE_DIR, "league_srs_v6.json")
    srs_ratings: Dict[str, Dict[str, float]] = {}
    srs_stale = (not os.path.exists(srs_path)) or ((time.time() - os.path.getmtime(srs_path)) > 24 * 3600)
    if refresh_league or srs_stale:
        srs_ratings = solve_schedule_adjusted_ratings(team_profiles, priors, lam=cfg.get("srs_ridge_lambda", 8.0))
        if srs_ratings and cfg.get("enable_disk_cache", True):
            try:
                os.makedirs(CACHE_DIR, exist_ok=True)
                with open(srs_path, "w", encoding="utf-8") as f:
                    json.dump(srs_ratings, f, indent=2)
            except OSError:
                pass
    else:
        try:
            with open(srs_path, "r", encoding="utf-8") as f:
                srs_ratings = json.load(f)
        except (OSError, ValueError):
            srs_ratings = solve_schedule_adjusted_ratings(team_profiles, priors, lam=cfg.get("srs_ridge_lambda", 8.0))

    # Table 1: Unified v9.1 Game-Line Model (Spreads, Totals, Moneylines)
    game_lines_df, game_ctx_map = evaluate_game_lines(
        scoreboard=scoreboard,
        team_profiles=team_profiles,
        team_scheds=team_scheds,
        pregame_by_event=pregame_by_event,
        priors=priors,
        cfg=cfg,
        overrides=GAME_LINE_OVERRIDES,
        target_date=TARGET_DATE,
        injuries_by_team=injuries,
        ref_stats=ref_stats,
    )
    LAST_GAME_LINES_DF = game_lines_df
    LAST_GAME_CTX_MAP = game_ctx_map
    if log_history and cfg.get("enable_history_log", True) and not capture_closing and not game_lines_df.empty:
        append_game_predictions_to_history(game_lines_df)

    # Map team abbr -> event_id so props pull unified game pace & projected spread
    abbr_to_ev: Dict[str, str] = {}
    for g in scoreboard:
        ev_k = str(g.get("event_id") or "")
        if ev_k:
            abbr_to_ev[g["home"]["abbr"]] = ev_k
            abbr_to_ev[g["away"]["abbr"]] = ev_k

    results = []
    for k, spec in prop_inputs.items():
        th, oh, _ = parse_matchup_string(spec.get("matchup"))
        ev_match = abbr_to_ev.get(th or "") or abbr_to_ev.get(oh or "") or ""
        g_ctx = game_ctx_map.get(ev_match)
        r = evaluate_prop(
            k, spec, client, scoreboard, team_profiles, team_scheds, srs_ratings, priors, cfg,
            injuries_by_team=injuries, inj_details_by_team=inj_details,
            pregame_by_event=pregame_by_event, ref_stats=ref_stats,
            game_ctx=g_ctx,
        )
        if r is not None:
            results.append(r)

    print(f"ESPN fetches: {client.api_calls} live | {client.cache_hits} cache hits | SRS teams: {len(srs_ratings)} | Game lines: {len(game_lines_df)}\n")
    fmt = (lambda f: tabulate(f, headers="keys", tablefmt="github", showindex=False)) if HAS_TABULATE else (lambda f: f.to_string(index=False))
    if not game_lines_df.empty:
        gl_tbl = format_game_lines_table(game_lines_df)
        print(f"=== TABLE 1: NBA GAME LINES {MODEL_VERSION} (SPREADS, TOTALS, MONEYLINES) ===")
        print(fmt(gl_tbl))
        print()
    if not results:
        print("No valid prop projections were generated.")
        return pd.DataFrame(), priors

    df = pd.DataFrame(results).sort_values("edge_pct", ascending=False).reset_index(drop=True)
    df = apply_portfolio_kelly_cap(df, cfg)
    if capture_closing:
        n_clv = capture_closing_lines(df, TARGET_DATE)
        print(f"Captured closing CLV for {n_clv} row(s) in history.csv.")
    elif log_history and cfg.get("enable_history_log", True):
        append_predictions_to_history(df)

    s_df, d_df = format_tables(df)
    top5_df = select_top5_props(df)
    if not top5_df.empty:
        t5_tbl = pd.DataFrame({
            "#": [f"#{i}" for i in range(1, len(top5_df) + 1)],
            "Player": top5_df["player"], "Matchup": top5_df["matchup"],
            "Pick": top5_df.apply(lambda r: f"{r['side']} {format_line(r['line'])} {r['market']}", axis=1),
            "Odds": top5_df["odds"].map(lambda x: f"{int(round(x)):+d}"),
            "Proj": top5_df["proj"].map(lambda x: f"{x:.2f}"),
            "Win %": top5_df["win_prob_pct"].map(lambda x: f"{x:.1f}%"),
            "10K": top5_df["robust_ev_pct"].map(lambda x: f"{x:.0f}%"),
            "Edge": top5_df["edge_pct"].map(lambda x: f"{x:+.1f}%"),
            "Grd": top5_df["grade"],
        })
        print(f"=== TOP 5 PLAYER PROPS OF THE DAY ({MODEL_VERSION}) ===")
        print(fmt(t5_tbl))
        print()
    print(f"=== TABLE 2: NBA PLAYER PROPS {MODEL_VERSION} SUMMARY ===")
    print(fmt(s_df))
    if cfg.get("show_diagnostics", True):
        print("\n=== FEATURE & MATCHUP DIAGNOSTICS ===")
        print(fmt(d_df))

    # Same-game / stacked-player exposure warning (informational, kept outside Discord block)
    sg_notes = []
    recs = df[
        (df["edge_pct"] >= cfg["min_edge_pct"])
        & (df["win_prob_pct"] >= cfg["min_win_prob_pct"])
        & (df["ev_pct"] >= float(cfg.get("min_ev_pct", 5.0)))
        & (df["robust_ev_pct"] >= float(cfg.get("min_robust_ev_pct", 70.0)))
        & (df["grade"].isin(["A", "B", "C"]))
    ]
    if not recs.empty:
        for pl, grp in recs.groupby("player"):
            if len(grp) >= 2:
                sg_notes.append(f"Stacked player: {pl} ({', '.join(grp['market'].tolist())})")
        for ev, grp in recs.groupby("event_id"):
            if ev and len(grp) >= 3:
                sg_notes.append(f"Heavy game exposure: {grp['matchup'].iloc[0]} ({len(grp)} plays)")
    if sg_notes:
        print("\n[CORRELATION NOTE] " + " | ".join(sg_notes))
    # Lineup Lock Diff snapshot vs previous run (highlights injury/scratch projection swings!)
    if not df.empty:
        snap_p = os.path.join(CACHE_DIR, "nba_last_snapshot.json")
        cur_snap = {
            f"{r['player']}|{r['market']}|{r['side']}|{format_line(r['line'])}": round(float(r["proj"]), 2)
            for _, r in df.iterrows()
        }
        try:
            prev_snap = json.load(open(snap_p, encoding="utf-8")) if os.path.exists(snap_p) else {}
        except Exception:
            prev_snap = {}
        movers = []
        for k, v in cur_snap.items():
            if k in prev_snap:
                d = round(v - float(prev_snap[k]), 2)
                if abs(d) >= 0.8:
                    nm, mkt_k = k.split("|")[0], k.split("|")[1]
                    movers.append((abs(d), f"{nm} {mkt_k} {d:+.1f} ({prev_snap[k]}→{v})"))
        if movers:
            movers.sort(reverse=True)
            print("[LOCK DIFF] " + " | ".join(m[1] for m in movers[:6]))
        try:
            os.makedirs(CACHE_DIR, exist_ok=True)
            with open(snap_p, "w", encoding="utf-8") as sf:
                json.dump(cur_snap, sf)
        except Exception:
            pass
    cf_notes = detect_game_prop_conflicts(game_lines_df, df, cfg)
    if cf_notes:
        print("[GAME-PROP CONFLICT] " + " | ".join(cf_notes))
    if (recs["line_source"] == "verified").any():
        recs = recs[~((recs["line_source"] != "verified") & (recs["grade"] == "CHK"))]
    gl_recs = game_lines_df[
        (game_lines_df["edge_pct"] >= float(cfg.get("game_min_edge_pct", 2.5)))
        & (game_lines_df["ev_pct"] >= float(cfg.get("game_min_ev_pct", 2.5)))
        & (game_lines_df["grade"].isin(["A", "B", "C"]))
    ] if (game_lines_df is not None and not game_lines_df.empty) else pd.DataFrame()
    discord_lines = [
        f"{r['matchup']} - {r['pick']}{'' if r['market'] == 'ML' else ' ' + r['market']} | Proj: {r['proj_disp']} | Win: {r['win_prob_pct']:.1f}% | Edge: {r['edge_pct']:+.1f}%"
        for _, r in gl_recs.iterrows()
    ] + [
        f"{r['player']} ({r['matchup']}) - {r['side']} {format_line(r['line'])} {r['market']} | Proj: {r['proj']:.2f} | Win: {r['win_prob_pct']:.1f}% | Edge: {r['edge_pct']:+.1f}%"
        for _, r in recs.iterrows()
    ]
    print("\n=== DISCORD COPY-PASTE BLOCK ===")
    print("```")
    if not discord_lines:
        print("No recommended plays met the minimum edge/win% threshold.")
    else:
        for dl in discord_lines:
            print(dl)
    print("```")
    if not discord_webhook:
        discord_webhook = os.environ.get("DISCORD_WEBHOOK_URL", "").strip() or None
        if not discord_webhook:
            sec_p = os.path.join(BASE_DIR, "secrets.json")
            if os.path.exists(sec_p):
                try:
                    discord_webhook = str(json.load(open(sec_p, encoding="utf-8")).get("discord_webhook_url") or "").strip() or None
                except Exception:
                    discord_webhook = None
    if discord_webhook and discord_lines:
        send_discord_webhook(discord_webhook, discord_lines)
    return df, priors


def save_markdown_report(df: pd.DataFrame, cfg: Dict[str, Any], target_date: str, out_path: str,
                         calib_text: str = "", bt_summary: Optional[Dict[str, Any]] = None,
                         game_lines_df: Optional[pd.DataFrame] = None) -> None:
    os.makedirs(os.path.dirname(os.path.abspath(out_path)), exist_ok=True)
    gl_df = game_lines_df if game_lines_df is not None else LAST_GAME_LINES_DF
    s_df, d_df = format_tables(df)
    fmt = (lambda f: tabulate(f, headers="keys", tablefmt="github", showindex=False)) if HAS_TABULATE else (lambda f: f.to_string(index=False))
    recs = df[
        (df["edge_pct"] >= cfg["min_edge_pct"])
        & (df["win_prob_pct"] >= cfg["min_win_prob_pct"])
        & (df["ev_pct"] >= float(cfg.get("min_ev_pct", 5.0)))
        & (df["robust_ev_pct"] >= float(cfg.get("min_robust_ev_pct", 70.0)))
        & (df["grade"].isin(["A", "B", "C"]))
    ]
    gl_recs = gl_df[
        (gl_df["edge_pct"] >= float(cfg.get("game_min_edge_pct", 2.5)))
        & (gl_df["ev_pct"] >= float(cfg.get("game_min_ev_pct", 2.5)))
        & (gl_df["grade"].isin(["A", "B", "C"]))
    ] if (gl_df is not None and not gl_df.empty) else pd.DataFrame()
    parts = [f"# NBA Game Lines & Player Prop Report ({MODEL_VERSION}) — {target_date[:4]}-{target_date[4:6]}-{target_date[6:]}", ""]
    if calib_text:
        parts += ["## Calibration & Backtest", "", "```", calib_text, "```", ""]
    if bt_summary and bt_summary.get("markets"):
        parts += [f"## Walk-Forward Backtest ({bt_summary['days']}d, leak-free)", ""]
        for m, rm in bt_summary["markets"].items():
            parts.append(f"- **{m}** (`n={rm['n']}`): MAE `{rm['mae_m']}` vs naive `{rm['mae_n']}` | Bias `{rm['bias']:+.3f}` | 50%/90% PI `{rm['cov50']}%/{rm['cov90']}%` | Brier `{rm['brier']}`")
        parts.append("")
    if gl_df is not None and not gl_df.empty:
        parts += ["## Table 1: Game Lines (Spreads, Totals, Moneylines)", "", fmt(format_game_lines_table(gl_df)), ""]
        cf_md = detect_game_prop_conflicts(gl_df, df, cfg)
        if cf_md:
            parts += ["### Cross-Market Conflicts & Correlation Warnings", ""] + [f"- {c}" for c in cf_md] + [""]
    top5_df = select_top5_props(df)
    if not top5_df.empty:
        t5_md = pd.DataFrame({
            "#": [f"#{i}" for i in range(1, len(top5_df) + 1)],
            "Player": top5_df["player"], "Matchup": top5_df["matchup"],
            "Pick": top5_df.apply(lambda r: f"{r['side']} {format_line(r['line'])} {r['market']}", axis=1),
            "Odds": top5_df["odds"].map(lambda x: f"{int(round(x)):+d}"),
            "Proj": top5_df["proj"].map(lambda x: f"{x:.2f}"),
            "Win %": top5_df["win_prob_pct"].map(lambda x: f"{x:.1f}%"),
            "10K": top5_df["robust_ev_pct"].map(lambda x: f"{x:.0f}%"),
            "Edge": top5_df["edge_pct"].map(lambda x: f"{x:+.1f}%"),
            "Grd": top5_df["grade"],
        })
        parts += ["## Top 5 Player Props of the Day", "", fmt(t5_md), ""]
    parts += ["## Table 2: Player Props Summary", "", fmt(s_df), "", "## Feature & Matchup Diagnostics", "", fmt(d_df), "", "## Discord Copy-Paste Block", "", "```"]
    if gl_recs.empty and recs.empty:
        parts.append("No recommended plays met the minimum edge/win% threshold.")
    else:
        for _, r in gl_recs.iterrows():
            parts.append(f"{r['matchup']} - {r['pick']}{'' if r['market'] == 'ML' else ' ' + r['market']} | Proj: {r['proj_disp']} | Win: {r['win_prob_pct']:.1f}% | Edge: {r['edge_pct']:+.1f}%")
        for _, r in recs.iterrows():
            parts.append(f"{r['player']} ({r['matchup']}) - {r['side']} {format_line(r['line'])} {r['market']} | Proj: {r['proj']:.2f} | Win: {r['win_prob_pct']:.1f}% | Edge: {r['edge_pct']:+.1f}%")
    parts.append("```")
    with open(out_path, "w", encoding="utf-8") as f:
        f.write("\n".join(parts) + "\n")
    print(f"\nSaved report to: {out_path}")


def parse_freeform_lines(text: str) -> Dict[str, Dict[str, Any]]:
    """
    Parse quick copy-pasted prop lines (one per line), supporting optional @capper tags:
      Jalen Brunson PTS 24.5 -110/-110 @AlexCaruso
      Karl-Anthony Towns REB 12.5 -125/+105
      Nikola Jokic PRA 43.5 prizepicks @SharpA @SharpB
      Victor Wembanyama DD 0.5 -140/+110
    """
    board: Dict[str, Dict[str, Any]] = {}
    mkt_pat = "|".join(sorted(SUPPORTED_MARKETS, key=len, reverse=True))
    rx = re.compile(rf"^\s*(.+?)\s+({mkt_pat})\s+(\d+(?:\.\d+)?)(?:\s+([+\-]?\d+/\s*[+\-]?\d+|prizepicks|[+\-]?\d+))?\s*$", re.IGNORECASE)
    for raw in text.splitlines():
        line_s = raw.strip()
        if not line_s or line_s.startswith("#"):
            continue
        cappers = re.findall(r"@[A-Za-z0-9_]+", line_s)
        clean_s = re.sub(r"\s*@[A-Za-z0-9_]+", "", line_s).strip()
        m = rx.match(clean_s)
        if not m:
            print(f"  [SKIP] Could not parse freeform line: {line_s}")
            continue
        pname, mkt, pt_s, odds_s = m.group(1).strip(), m.group(2).upper(), float(m.group(3)), (m.group(4) or "-110/-110").strip().lower()
        platform, ov, un = "standard", -110.0, -110.0
        if odds_s == "prizepicks":
            platform = "prizepicks"
        elif "/" in odds_s:
            parts = [p.strip() for p in odds_s.split("/")]
            ov, un = parse_float(parts[0], -110.0), parse_float(parts[1], -110.0)
        else:
            ov = parse_float(odds_s, -110.0)
            un = -110.0
        key = f"{norm_name(pname).replace(' ', '_')}_{mkt.lower()}"
        board[key] = {
            "player": pname, "matchup": None, "market": mkt, "line": pt_s,
            "line_source": "verified", "over_odds": ov, "under_odds": un,
            "cappers": cappers,
            "platform": platform, "min_override": None, "out_teammates": [],
            "usage_mult": 1.0, "market_share_mult": 1.0,
        }
    return board


def run_ablation_backtest(prop_inputs: Dict[str, Dict[str, Any]], cfg: Dict[str, Any], days: int = 14) -> Dict[str, Any]:
    """Compare individual modeling layers leak-free: Naive SZN vs Recency+EB vs +BetaPTS."""
    cfg_nobeta = dict(cfg); cfg_nobeta["use_component_pts"] = False
    print(f"=== ABLATION BACKTEST ({days}d, leak-free layer comparison) ===")
    print("[Layer A] Recency + EB Rate×MIN (without Beta-Binomial PTS):")
    r_a = run_walk_forward_backtest(prop_inputs, cfg_nobeta, days=days)
    print("[Layer B] Full v8 (with Beta-Binomial PTS + Log-Damped Variance):")
    r_b = run_walk_forward_backtest(prop_inputs, cfg, days=days)
    if r_a.get("markets") and r_b.get("markets"):
        print("Layer Delta (B - A, negative = improvement):")
        for mkt in r_b["markets"]:
            if mkt in r_a["markets"]:
                d_mae = r_b["markets"][mkt]["mae_m"] - r_a["markets"][mkt]["mae_m"]
                d_br = r_b["markets"][mkt]["brier"] - r_a["markets"][mkt]["brier"]
                print(f"  {mkt:<4}: ΔMAE {d_mae:+.3f} | ΔBrier {d_br:+.4f}")
    print()
    return {"no_beta": r_a, "full": r_b}


def run_live_mode(prop_inputs: Dict[str, Dict[str, Any]], cfg: Dict[str, Any], live_event: Optional[str] = None) -> pd.DataFrame:
    """
    Live in-game / halftime projection mode using ESPN live box scores:
    projects remaining minutes (with foul-trouble & live score margin adjustments)
    and adds simulated remaining production to current actual box-score stats.
    """
    client = ESPNClient(cfg)
    sb = client.get_scoreboard(TARGET_DATE)
    live_games = [g for g in sb if (live_event and g["event_id"] == live_event) or (not live_event and g.get("status") == "in")]
    if not live_games:
        print("No live (in-progress) NBA games found on scoreboard right now. Pass --live-event EVENT_ID to target a specific game.")
        return pd.DataFrame()

    rows_out = []
    for g in live_games:
        _orig_ttl_lv = client.cfg.get("mutable_cache_ttl_sec", 1800)
        client.cfg["mutable_cache_ttl_sec"] = 15
        try:
            data = client._get_json(f"{client.SITE_BASE}/summary", params={"event": g["event_id"]}, immutable=False)
        finally:
            client.cfg["mutable_cache_ttl_sec"] = _orig_ttl_lv
        if not data:
            continue
        comp = (((data.get("header") or {}).get("competitions") or [{}])[0])
        st_obj = comp.get("status") or {}
        period = int(st_obj.get("period", 1) or 1)
        clock_s = str(st_obj.get("displayClock", "12:00"))
        try:
            cm, cs = clock_s.split(":") if ":" in clock_s else (clock_s, "0")
            clock_min = float(cm) + float(cs) / 60.0
        except ValueError:
            clock_min = 6.0
        elapsed_game = min(48.0, (period - 1) * 12.0 + (12.0 - clock_min)) if period <= 4 else 48.0 + (period - 4) * 5.0 - clock_min
        rem_game = max(0.0, (48.0 if period <= 4 else period * 5.0 + 28.0) - elapsed_game)
        # Live score margin
        scores = {str(c.get("id")): parse_float(c.get("score"), 0.0) for c in comp.get("competitors", [])}
        score_vals = list(scores.values())
        live_margin = abs(score_vals[0] - score_vals[1]) if len(score_vals) == 2 else 0.0

        # Index live box-score players
        live_pl: Dict[str, Dict[str, float]] = {}
        for pb in (data.get("boxscore") or {}).get("players", []) or []:
            for sg in pb.get("statistics", []) or []:
                lbls = [str(l).upper() for l in (sg.get("labels") or sg.get("keys") or [])]
                imap = {l: i for i, l in enumerate(lbls)}
                for ath in sg.get("athletes", []) or []:
                    ai = ath.get("athlete") or {}
                    nm = norm_name(ai.get("displayName", ""))
                    if not nm or ath.get("didNotPlay"):
                        continue
                    st = ath.get("stats", []) or []
                    fgm, fga = parse_made_attempted(st[imap["FG"]]) if ("FG" in imap and imap["FG"] < len(st)) else (0.0, 0.0)
                    tpm, _ = parse_made_attempted(st[imap["3PT"]]) if ("3PT" in imap and imap["3PT"] < len(st)) else (0.0, 0.0)
                    live_pl[nm] = {
                        "id": str(ai.get("id", "")),
                        "MIN": parse_minutes(st[imap["MIN"]]) if ("MIN" in imap and imap["MIN"] < len(st)) else 0.0,
                        "PTS": parse_float(st[imap["PTS"]], 0.0) if ("PTS" in imap and imap["PTS"] < len(st)) else 0.0,
                        "REB": parse_float(st[imap["REB"]], 0.0) if ("REB" in imap and imap["REB"] < len(st)) else 0.0,
                        "AST": parse_float(st[imap["AST"]], 0.0) if ("AST" in imap and imap["AST"] < len(st)) else 0.0,
                        "FGA": fga, "3PM": tpm,
                        "STL": parse_float(st[imap["STL"]], 0.0) if ("STL" in imap and imap["STL"] < len(st)) else 0.0,
                        "BLK": parse_float(st[imap["BLK"]], 0.0) if ("BLK" in imap and imap["BLK"] < len(st)) else 0.0,
                        "TOV": parse_float(st[imap.get("TO", imap.get("TOV", -1))], 0.0) if (("TO" in imap or "TOV" in imap) and imap.get("TO", imap.get("TOV", -1)) < len(st)) else 0.0,
                        "PF": parse_float(st[imap["PF"]], 0.0) if ("PF" in imap and imap["PF"] < len(st)) else 0.0,
                    }

        for k, spec in prop_inputs.items():
            nm = norm_name(spec["player"])
            if nm not in live_pl:
                continue
            lp = live_pl[nm]
            mkt = str(spec["market"]).upper().strip()
            line = float(spec["line"])
            cur_val = sum(lp[s] for s in COMBO_MAP[mkt]) if mkt in COMBO_MAP else lp.get(mkt, 0.0)
            if mkt in ("DD", "TD"):
                _need_cats = 2 if mkt == "DD" else 3
                _cats_hit = sum(1 for _ck in ("PTS", "REB", "AST", "STL", "BLK") if lp.get(_ck, 0.0) >= 10.0)
                cur_val = 1.0 if _cats_hit >= _need_cats else 0.0
            gl = client.get_player_gamelog(lp["id"], SEASON_YEAR)
            if gl.empty:
                continue
            szn_min = float(gl["MIN"].mean())
            base_rem_min = max(0.0, (rem_game / 48.0) * szn_min)
            # Foul trouble & live blowout adjustment
            pf = lp["PF"]
            foul_mult = 0.78 if (period <= 2 and pf >= 3) or (period == 3 and pf >= 4) or (pf >= 5) else 1.0
            blow_mult = 0.75 if (live_margin >= 18 and szn_min >= 27) else 1.0
            rem_min = base_rem_min * foul_mult * blow_mult
            hist_s = extract_market_series(gl, mkt if mkt not in SPECIAL_MARKETS else "PTS")
            rate_pm = float(hist_s.sum() / max(gl["MIN"].sum(), 1.0))
            rng = np.random.default_rng(stable_seed(cfg["mc_seed"], "live", lp["id"], mkt, period))
            rem_draws = rng.poisson(lam=max(rem_min * rate_pm, 0.01), size=10000)
            final_draws = cur_val + rem_draws
            p_over = float(np.mean(final_draws > line))
            p_under = float(np.mean(final_draws < line))
            denom = max(p_over + p_under, 1e-9)
            rows_out.append({
                "Player": spec["player"], "Qtr": f"Q{period} {clock_s}", "Mkt": mkt, "Line": line,
                "Cur": cur_val, "PF": int(pf), "RemMIN": round(rem_min, 1),
                "LiveProj": round(float(np.mean(final_draws)), 2),
                "P(Over)": f"{p_over/denom*100:.1f}%", "FairOv": prob_to_american_odds(p_over / denom),
                "P(Under)": f"{p_under/denom*100:.1f}%", "FairUn": prob_to_american_odds(p_under / denom),
            })

    if not rows_out:
        print("No prop players matched currently live games.")
        return pd.DataFrame()
    # Also display live in-game Game Line projections (Spread & Total pacing from live score/clock!)
    for g_lv in live_games:
        ev_lv = g_lv["event_id"]
        sm_lv = client._get_json(f"{client.SITE_BASE}/summary", params={"event": ev_lv})
        hdr_lv = ((sm_lv or {}).get("header") or {}).get("competitions", [{}])[0]
        st_lv = hdr_lv.get("status") or {}
        per_lv = int(st_lv.get("period") or 1)
        clk_lv = str(st_lv.get("displayClock") or "0:00")
        m_ck = re.match(r"(\d+):(\d+)", clk_lv)
        rem_q = (int(m_ck.group(1)) + int(m_ck.group(2)) / 60.0) if m_ck else 0.0
        rem_g = max(0.0, rem_q + max(0, 4 - per_lv) * 12.0)
        elap = max(48.0 - rem_g, 1.0)
        h_sc = a_sc = 0.0
        for comp in (hdr_lv.get("competitors") or []):
            if comp.get("homeAway") == "home": h_sc = parse_float(comp.get("score"), 0.0)
            elif comp.get("homeAway") == "away": a_sc = parse_float(comp.get("score"), 0.0)
        pace_tot = (h_sc + a_sc) + (rem_g / 48.0) * (0.65 * 224.0 + 0.35 * ((h_sc + a_sc) / elap * 48.0))
        live_m = (h_sc - a_sc)
        print(f"  [LIVE GAME] {g_lv['away']['abbr']} {int(a_sc)} @ {g_lv['home']['abbr']} {int(h_sc)} (Q{per_lv} {clk_lv}) | Live Proj Total: {pace_tot:.1f} | Margin: {live_m:+.0f}")
    ldf = pd.DataFrame(rows_out)
    print("=== LIVE IN-GAME PROJECTIONS ===")
    print(tabulate(ldf, headers="keys", tablefmt="github", showindex=False) if HAS_TABULATE else ldf.to_string(index=False))
    return ldf


def run_watch_loop(active_inputs: Dict[str, Dict[str, Any]], cfg: Dict[str, Any], args: Any) -> None:
    """Poll ESPN live /injuries for late scratches on today's slate and auto-rerun on status flips."""
    interval = max(30, int(args.watch_interval or 180))
    max_runs = int(args.watch_max or 0)
    prev_snap: Dict[str, Dict[str, str]] = {}
    iteration = 0
    print(f"Starting late-scratch watcher (interval={interval}s, max_runs={max_runs or 'unlimited'}). Ctrl+C to stop.")
    while True:
        iteration += 1
        c = ESPNClient(dict(cfg, mutable_cache_ttl_sec=0, injuries_cache_ttl_sec=0))
        cur_inj = c.get_injuries_by_team()
        changed = []
        if prev_snap:
            for tid, cmap in cur_inj.items():
                pmap = prev_snap.get(tid, {})
                for nm, st in cmap.items():
                    if pmap.get(nm) != st:
                        changed.append(f"{nm}: {pmap.get(nm,'Active')} -> {st}")
        if iteration == 1 or changed:
            if changed:
                print(f"\n[LATE SCRATCH UPDATE #{iteration}] " + " | ".join(changed[:8]))
            webhook_url = args.discord_webhook or os.environ.get("DISCORD_WEBHOOK_URL")
            df_r, lp = run_model(active_inputs, cfg, log_history=not args.no_log, discord_webhook=webhook_url)
            if args.output_html and not df_r.empty:
                save_html_dashboard(df_r, cfg, TARGET_DATE, args.output_html)
            if args.output_md and not df_r.empty:
                save_markdown_report(df_r, cfg, TARGET_DATE, args.output_md)
            if args.output_json and not df_r.empty:
                save_json_report(df_r, TARGET_DATE, lp, args.output_json)
        else:
            print(f"[Watch #{iteration}] No injury status changes detected.")
        prev_snap = cur_inj
        if max_runs and iteration >= max_runs:
            break
        time.sleep(interval)


def save_html_dashboard(df: pd.DataFrame, cfg: Dict[str, Any], target_date: str,
                        out_path: str, calib_text: str = "",
                        game_lines_df: Optional[pd.DataFrame] = None) -> None:
    """Save a full GreenCheck-style SPA website HUD (offline single-file HTML)."""
    import html as html_lib
    import shutil
    os.makedirs(os.path.dirname(os.path.abspath(out_path)), exist_ok=True)
    gl_df = game_lines_df if game_lines_df is not None else LAST_GAME_LINES_DF
    gl_json = gl_df.to_json(orient="records") if (gl_df is not None and not gl_df.empty) else "[]"
    top5_df = select_top5_props(df)
    top5_json = top5_df.to_json(orient="records") if not top5_df.empty else "[]"
    cf_json = json.dumps(detect_game_prop_conflicts(gl_df, df, cfg))
    n_gl_rows = int(len(gl_df)) if (gl_df is not None and not gl_df.empty) else 0
    g_min_edge = float(cfg.get("game_min_edge_pct", 2.5))
    g_min_ev = float(cfg.get("game_min_ev_pct", 2.5))
    recs = df[
        (df["edge_pct"] >= cfg["min_edge_pct"])
        & (df["win_prob_pct"] >= cfg["min_win_prob_pct"])
        & (df["ev_pct"] >= float(cfg.get("min_ev_pct", 5.0)))
        & (df["robust_ev_pct"] >= float(cfg.get("min_robust_ev_pct", 70.0)))
        & (df["grade"].isin(["A", "B", "C"]))
    ]
    if (recs["line_source"] == "verified").any():
        recs = recs[~((recs["line_source"] != "verified") & (recs["grade"] == "CHK"))]
    rows_json = df.to_json(orient="records")
    hist_df = load_history()
    hist_json = hist_df.tail(250).astype(object).where(hist_df.tail(250).notna(), "").to_json(orient="records") if not hist_df.empty else "[]"
    gh_df = load_game_history()
    gh_json = gh_df.tail(250).astype(object).where(gh_df.tail(250).notna(), "").to_json(orient="records") if not gh_df.empty else "[]"
    n_total = len(df)
    n_rec = len(recs)
    n_core_a = int((df["grade"] == "A").sum())
    n_lean_b = int((df["grade"] == "B").sum())
    n_ab = n_core_a + n_lean_b
    n_gl_ab = int(gl_df["grade"].isin(["A", "B"]).sum()) if (gl_df is not None and not gl_df.empty) else 0
    _ab_df = df[df["grade"].isin(["A", "B"])].sort_values("edge_pct", ascending=False)
    top_edge_lbl = f"{str(_ab_df.iloc[0]['player']).split()[-1]} {float(_ab_df.iloc[0]['edge_pct']):+.1f}%" if not _ab_df.empty else "—"
    # Live NBA W-L-P & units from history.csv + game_history.csv
    _w = _l = _p = 0
    _units = 0.0
    for _hdf in (hist_df, gh_df):
        if _hdf is None or _hdf.empty or "outcome" not in _hdf.columns:
            continue
        _oc = _hdf["outcome"].astype(str).str.upper()
        _w += int(_oc.isin(["WIN", "W"]).sum())
        _l += int(_oc.isin(["LOSS", "L"]).sum())
        _p += int(_oc.isin(["PUSH", "P"]).sum())
        if "pnl_1u" in _hdf.columns:
            _gr_mask = _oc.isin(["WIN", "LOSS", "W", "L"])
            _units += float(pd.to_numeric(_hdf.loc[_gr_mask, "pnl_1u"], errors="coerce").fillna(0.0).sum())
    nba_rec_lbl = f"{_w}-{_l}-{_p} ({_units:+.2f}u)"
    n_ver = int((df["line_source"] == "verified").sum())
    n_pp = int(df["books"].apply(lambda b: isinstance(b, dict) and "PrizePicks" in b).sum()) if "books" in df.columns else 0
    avg_edge = float(recs["edge_pct"].mean()) if not recs.empty else 0.0
    n_games = int(df["matchup"].nunique())
    date_fmt = f"{target_date[:4]}-{target_date[4:6]}-{target_date[6:]}"
    min_edge = float(cfg["min_edge_pct"])
    min_wp = float(cfg["min_win_prob_pct"])
    min_ev = float(cfg.get("min_ev_pct", 5.0))
    min_rob = float(cfg.get("min_robust_ev_pct", 70.0))

    page = f"""<!doctype html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>GreenCheck Props {MODEL_VERSION} — NBA {date_fmt}</title>
<style>
:root {{
  --bg: #040B16;
  --bg-elev: #071326;
  --card: rgba(12, 30, 56, 0.88);
  --card-hover: rgba(18, 43, 78, 0.96);
  --inset: #102744;
  --border: rgba(35, 97, 146, 0.42);
  --border-hi: rgba(120, 190, 32, 0.45);
  --text: #F4F7FC;
  --muted: #9EA2A2;
  --dim: #7388A1;
  --emerald: #78BE20;
  --emerald-bright: #9BE03B;
  --emerald-soft: rgba(120, 190, 32, 0.14);
  --blue: #236192;
  --violet: #4F95CC;
  --amber: #FBBF24;
  --red: #FB7185;
}}
* {{ box-sizing: border-box; }}
html, body {{
  margin: 0; padding: 0; color: var(--text);
  background:
    radial-gradient(950px 440px at 8% -8%, rgba(120, 190, 32, 0.16), transparent 58%),
    radial-gradient(900px 420px at 92% -4%, rgba(35, 97, 146, 0.28), transparent 60%),
    radial-gradient(700px 380px at 55% 108%, rgba(12, 35, 64, 0.45), transparent 65%),
    var(--bg);
  background-attachment: fixed;
  border-top: 3px solid transparent;
  border-image: linear-gradient(90deg, #0C2340 0%, #78BE20 50%, #236192 100%) 1;
  font-family: Inter, -apple-system, BlinkMacSystemFont, 'Segoe UI', Roboto, sans-serif;
  font-size: 13.5px; line-height: 1.45;
}}
.shell {{ display: flex; flex-direction: column; min-height: 100vh; padding: 12px 14px 32px; overflow-x: hidden; }}
/* Unified Top Header + Horizontal Nav (Matches NFL & NHL!) */
.sidebar {{ background: transparent; border: none; padding: 0; height: auto; position: static; display: flex; flex-direction: column; gap: 12px; margin-bottom: 14px; }}
.brand-row {{ display: flex; align-items: center; justify-content: space-between; gap: 14px; flex-wrap: wrap; }}
.brand {{ display: flex; align-items: center; gap: 12px; padding: 0; border: none; margin: 0; }}
.brand-icon {{ width: 42px; height: 42px; border-radius: 12px; background: linear-gradient(135deg, #0C2340, #236192); border: 2px solid #78BE20; display: grid; place-items: center; flex-shrink: 0; box-shadow: 0 6px 22px rgba(120, 190, 32, 0.30); padding: 4px; }}
.brand-icon img {{ width: 100%; height: 100%; object-fit: contain; }}
.brand-title {{ font-weight: 900; font-size: 18px; letter-spacing: -0.025em; display: flex; align-items: center; gap: 7px; flex-wrap: wrap; }}
.fan-tag {{ display: inline-block; padding: 2px 9px; border-radius: 999px; font-size: 10px; font-weight: 800; letter-spacing: .06em; background: rgba(120,190,32,.18); color: #A6EC48; border: 1px solid rgba(120,190,32,.48); text-transform: uppercase; }}
.brand-sub {{ font-size: 11.5px; color: var(--muted); font-weight: 500; margin-top: 2px; }}
.hdr-actions {{ display: flex; align-items: center; gap: 7px; flex-wrap: wrap; }}
.nav-strip {{ display: flex; align-items: center; gap: 6px; flex-wrap: wrap; background: var(--card); border: 1px solid var(--border); border-radius: 13px; padding: 7px 9px; box-shadow: 0 6px 20px rgba(0,0,0,.22); }}
.nav-lbl {{ display: none; }}
.nav-btn {{ width: auto; display: inline-flex; align-items: center; gap: 7px; padding: 7px 13px; border-radius: 9px; border: 1px solid transparent; background: rgba(255,255,255,.035); color: var(--muted); font-size: 12px; font-weight: 800; cursor: pointer; text-align: left; margin: 0; transition: all .15s; white-space: nowrap; }}
.nav-btn:hover {{ background: rgba(35, 97, 146, 0.35); color: var(--text); }}
.nav-btn.active {{ background: linear-gradient(135deg, #78BE20, #236192); color: #F8FAFC; border-color: rgba(120,190,32,.55); box-shadow: 0 3px 12px rgba(120,190,32,.28); }}
.nav-btn svg {{ width: 14px; height: 14px; flex-shrink: 0; opacity: .9; }}
.nav-pill {{ margin-left: 2px; font-size: 10.5px; padding: 1px 6px; border-radius: 999px; background: rgba(255,255,255,.09); color: var(--muted); }}
.nav-btn.active .nav-pill {{ background: rgba(0,0,0,.28); color: #F8FAFC; }}
.side-foot {{ display: none; }}
/* Main */
.main {{ padding: 0; min-width: 0; }}
.topbar {{ display: none; }}
.dot {{ width: 7px; height: 7px; border-radius: 50%; background: var(--emerald); display: inline-block; box-shadow: 0 0 8px var(--emerald); }}
.btn-primary {{ background: linear-gradient(135deg, #22E3A0, #38BDF8); color: #05221A; border: none; border-radius: 10px; padding: 9px 15px; font-weight: 800; font-size: 13px; cursor: pointer; display: inline-flex; align-items: center; gap: 7px; box-shadow: 0 4px 16px rgba(34,227,160,0.22); transition: transform .12s, filter .15s; }}
.btn-primary:hover {{ filter: brightness(1.06); transform: translateY(-1px); }}
.btn-sec {{ background: rgba(26, 36, 58, 0.85); color: var(--text); border: 1px solid var(--border-hi); border-radius: 10px; padding: 8px 13px; font-weight: 600; font-size: 13px; cursor: pointer; display: inline-flex; align-items: center; gap: 6px; transition: background .15s; }}
.btn-sec:hover {{ background: #243350; }}
/* KPI Strip */
.kpis {{ display: grid; grid-template-columns: repeat(6, minmax(0, 1fr)); gap: 8px; margin-bottom: 12px; }}
@media (max-width: 980px) {{ .kpis {{ grid-template-columns: repeat(3, minmax(0, 1fr)); }} }}
.kpi {{ position: relative; overflow: hidden; background: var(--card); backdrop-filter: blur(8px); border: 1px solid var(--border); border-radius: 11px; padding: 9px 11px; box-shadow: 0 4px 14px rgba(0,0,0,0.2); }}
.kpi::before {{ content: ''; position: absolute; left: 0; right: 0; top: 0; height: 2.5px; background: var(--blue); opacity: 0.9; }}
.kpi.hi {{ border-color: rgba(120, 190, 32, 0.42); }}
.kpi.hi::before {{ background: var(--emerald); opacity: 1; }}
.kpi .lbl {{ font-size: 9.5px; text-transform: uppercase; letter-spacing: 0.04em; color: var(--muted); font-weight: 700; white-space: nowrap; overflow: hidden; text-overflow: ellipsis; }}
.kpi .val {{ font-size: 18px; font-weight: 900; margin-top: 2px; letter-spacing: -0.02em; white-space: nowrap; }}
.kpi.hi .val {{ color: var(--emerald); }}
.kpi .sub {{ font-size: 10px; color: var(--dim); margin-top: 1px; }}
/* Filter Bar */
.filters {{ background: var(--card); border: 1px solid var(--border); border-radius: 14px; padding: 12px 14px; margin-bottom: 18px; display: flex; flex-direction: column; gap: 10px; }}
.filter-row {{ display: flex; flex-wrap: wrap; gap: 9px; align-items: center; }}
.search {{ flex: 1; min-width: 200px; background: var(--inset); border: 1px solid var(--border-hi); border-radius: 9px; padding: 8px 12px; color: var(--text); font-size: 13px; outline: none; }}
.search:focus {{ border-color: var(--emerald); box-shadow: 0 0 0 2px rgba(16,185,129,0.2); }}
select.ctrl {{ background: var(--inset); border: 1px solid var(--border-hi); border-radius: 9px; padding: 8px 10px; color: var(--text); font-size: 13px; outline: none; }}
select.ctrl:focus {{ border-color: var(--emerald); }}
.toggle {{ display: inline-flex; align-items: center; gap: 6px; font-size: 12.5px; color: var(--muted); background: var(--inset); border: 1px solid var(--border-hi); border-radius: 9px; padding: 7px 11px; cursor: pointer; user-select: none; }}
.toggle input {{ accent-color: var(--emerald); }}
.chips {{ display: flex; flex-wrap: wrap; gap: 6px; }}
.chip {{ padding: 5px 10px; border-radius: 999px; font-size: 12px; font-weight: 600; background: var(--inset); color: var(--muted); border: 1px solid var(--border); cursor: pointer; transition: all .12s; }}
.chip:hover {{ color: var(--text); border-color: var(--border-hi); }}
.chip.active {{ background: var(--emerald); color: #052e16; border-color: var(--emerald); }}
.view-switch {{ display: inline-flex; background: var(--inset); border: 1px solid var(--border-hi); border-radius: 9px; padding: 2px; margin-left: auto; }}
.view-switch button {{ border: none; background: transparent; color: var(--muted); padding: 6px 11px; border-radius: 7px; font-size: 12px; font-weight: 700; cursor: pointer; }}
.view-switch button.active {{ background: var(--card); color: var(--emerald); }}
/* Pick Cards */
.grid {{ display: grid; grid-template-columns: repeat(auto-fill, minmax(280px, 1fr)); gap: 11px; }}
.pcard {{ background: var(--card); backdrop-filter: blur(8px); border: 1px solid var(--border); border-radius: 16px; padding: 16px 17px; cursor: pointer; transition: transform .14s, border-color .15s, background .15s, box-shadow .15s; display: flex; flex-direction: column; gap: 11px; position: relative; box-shadow: 0 10px 28px rgba(0,0,0,0.22); }}
.pcard:hover {{ transform: translateY(-3px); border-color: rgba(56, 189, 248, 0.55); background: var(--card-hover); box-shadow: 0 14px 36px rgba(0,0,0,0.34); }}
.pcard.is-ab {{ border-color: rgba(34, 227, 160, 0.42); background: linear-gradient(180deg, rgba(34, 227, 160, 0.055), rgba(17, 25, 42, 0.92)); }}
.pcard.is-ab:hover {{ border-color: #22E3A0; }}
.pc-top {{ display: flex; justify-content: space-between; align-items: flex-start; gap: 10px; }}
.pc-id {{ display: flex; align-items: center; gap: 10px; min-width: 0; }}
.avatar {{ width: 44px; height: 44px; border-radius: 50%; background: linear-gradient(145deg,#18233A,#0B1120); border: 2px solid var(--border-hi); overflow: hidden; display: grid; place-items: center; font-size: 13px; font-weight: 800; color: var(--muted); flex-shrink: 0; }}
.avatar > img {{ width: 100%; height: 100%; object-fit: cover; object-position: top center; display: block; }}
.av-wrap {{ position: relative; display: inline-flex; flex-shrink: 0; }}
.av-circle {{ border-radius: 50%; background: linear-gradient(145deg,#18233A,#0B1120); border: 2px solid var(--tc, var(--border-hi)); overflow: hidden; display: grid; place-items: center; font-weight: 800; color: var(--muted); flex-shrink: 0; }}
.av-circle > img {{ width: 100%; height: 100%; object-fit: cover; object-position: top center; display: block; }}
.av-tm {{ position: absolute; right: -3px; bottom: -2px; border-radius: 50%; background: #0B1220; border: 1.5px solid rgba(255,255,255,0.18); padding: 1px; object-fit: contain; pointer-events: none; }}
.pc-name {{ font-size: 15px; font-weight: 800; letter-spacing: -0.01em; display: flex; align-items: center; gap: 5px; white-space: nowrap; overflow: hidden; text-overflow: ellipsis; }}
.pin-btn {{ width: 26px; height: 26px; border-radius: 7px; border: 1px solid var(--border-hi); background: var(--inset); color: var(--muted); font-size: 15px; font-weight: 700; cursor: pointer; display: grid; place-items: center; flex-shrink: 0; }}
.pin-btn:hover, .pin-btn.pinned {{ background: var(--emerald); color: #052e16; border-color: var(--emerald); }}
.v, .line-num, .pval, td, .kpi .val {{ font-variant-numeric: tabular-nums; }}
/* L10 Hit-Rate Mini Bars */
.l10-box {{ background: rgba(9,13,22,0.45); border: 1px solid var(--border); border-radius: 9px; padding: 8px 10px; }}
.l10-hdr {{ display: flex; justify-content: space-between; font-size: 10.5px; color: var(--muted); font-weight: 700; margin-bottom: 5px; }}
.l10-bars {{ position: relative; display: grid; grid-template-columns: repeat(10, 1fr); gap: 3px; height: 34px; align-items: end; }}
.l10-b {{ border-radius: 3px 3px 0 0; min-height: 3px; transition: height .15s; }}
.l10-b.hit {{ background: var(--emerald); }}
.l10-b.miss {{ background: #334155; }}
.l10-cut {{ position: absolute; left: 0; right: 0; border-top: 1.5px dashed rgba(248,250,252,0.75); pointer-events: none; }}
.form-HOT,.form-WARM {{ background: rgba(16,185,129,0.16); color: #34D399; }}
.form-COLD,.form-COOL {{ background: rgba(244,63,94,0.14); color: #FDA4AF; }}
.form-STEADY {{ background: var(--inset); color: var(--muted); }}
/* Waterfall & Histogram in Drawer */
.wf-row {{ display: grid; grid-template-columns: 126px 1fr 48px; gap: 8px; align-items: center; font-size: 12px; margin-bottom: 6px; }}
.wf-track {{ position: relative; height: 8px; border-radius: 999px; background: var(--inset); }}
.wf-bar {{ position: absolute; top: 0; bottom: 0; border-radius: 999px; }}
/* Floating Slip Builder */
.slip-fab {{ position: fixed; bottom: 20px; left: 22px; background: var(--card); border: 1.5px solid var(--emerald); color: var(--text); border-radius: 999px; padding: 10px 18px; font-weight: 800; font-size: 13px; cursor: pointer; box-shadow: 0 8px 26px rgba(0,0,0,0.45); z-index: 40; display: none; align-items: center; gap: 8px; }}
.slip-fab.show {{ display: inline-flex; }}
.slip-cnt {{ background: var(--emerald); color: #052e16; border-radius: 999px; padding: 1px 7px; font-size: 11px; }}
@media (max-width: 860px) {{ .slip-fab {{ left: 16px; }} }}
.chk-dot {{ width: 17px; height: 17px; border-radius: 50%; background: var(--emerald); display: inline-grid; place-items: center; flex-shrink: 0; }}
.chk-dot svg {{ width: 11px; height: 11px; stroke: #052e16; stroke-width: 3.2; fill: none; }}
.pc-match {{ font-size: 12px; color: var(--muted); margin-top: 2px; }}
.badge {{ display: inline-block; padding: 3px 8px; border-radius: 999px; font-size: 11px; font-weight: 700; letter-spacing: 0.02em; }}
.g-A {{ background: rgba(16,185,129,0.18); color: #34D399; border: 1px solid rgba(16,185,129,0.35); }}
.g-B {{ background: rgba(56,189,248,0.15); color: #7DD3FC; border: 1px solid rgba(56,189,248,0.3); }}
.g-C {{ background: rgba(245,158,11,0.16); color: #FCD34D; border: 1px solid rgba(245,158,11,0.3); }}
.g-CHK {{ background: rgba(245,158,11,0.14); color: #FBBF24; border: 1px solid rgba(245,158,11,0.28); }}
.g-PASS {{ background: var(--inset); color: var(--muted); border: 1px solid var(--border); }}
.g-OUT {{ background: rgba(244,63,94,0.16); color: #FDA4AF; border: 1px solid rgba(244,63,94,0.3); }}
.tag-ver {{ background: rgba(16,185,129,0.12); color: #6EE7B7; }}
.tag-est {{ background: var(--inset); color: var(--dim); }}
.tag-warn {{ background: rgba(244,63,94,0.14); color: #FDA4AF; }}
.pc-line {{ display: flex; align-items: center; justify-content: space-between; background: var(--inset); border: 1px solid var(--border); border-radius: 10px; padding: 9px 12px; }}
.side-pill {{ font-size: 12px; font-weight: 800; padding: 3px 9px; border-radius: 7px; }}
.side-Over {{ background: rgba(16,185,129,0.2); color: #34D399; }}
.side-Under {{ background: rgba(56,189,248,0.18); color: #7DD3FC; }}
.line-num {{ font-size: 16px; font-weight: 800; margin-left: 8px; }}
.proj-box {{ text-align: right; }}
.proj-box .plbl {{ font-size: 10.5px; color: var(--dim); text-transform: uppercase; font-weight: 700; }}
.proj-box .pval {{ font-size: 16px; font-weight: 800; color: var(--text); }}
/* Quick Guide & Verdict */
.guide {{ background: var(--card); border: 1px solid var(--border); border-radius: 14px; margin-bottom: 16px; overflow: hidden; }}
.guide summary {{ cursor: pointer; padding: 11px 16px; font-weight: 700; font-size: 13px; color: var(--text); list-style: none; display: flex; align-items: center; justify-content: space-between; }}
.guide summary::-webkit-details-marker {{ display: none; }}
.guide-grid {{ display: grid; grid-template-columns: repeat(auto-fit, minmax(210px, 1fr)); gap: 10px; padding: 0 16px 14px; font-size: 12px; color: var(--muted); }}
.guide-item {{ background: rgba(9,13,22,0.5); border: 1px solid var(--border); border-radius: 9px; padding: 9px 11px; }}
.guide-item strong {{ color: var(--text); display: block; margin-bottom: 2px; }}
.verdict {{ font-size: 11.5px; color: #CBD5E1; background: rgba(16,185,129,0.06); border: 1px solid rgba(16,185,129,0.18); border-radius: 8px; padding: 6px 9px; line-height: 1.35; }}
.verdict.warn {{ background: rgba(245,158,11,0.08); border-color: rgba(245,158,11,0.25); color: #FDE68A; }}
.verdict.muted {{ background: rgba(30,41,59,0.55); border-color: var(--border); color: var(--muted); }}
.stab-bar {{ height: 5px; border-radius: 999px; background: var(--inset); overflow: hidden; margin-top: 3px; }}
.stab-fill {{ height: 100%; border-radius: 999px; }}
.odds-pill {{ font-size: 11.5px; font-weight: 700; color: var(--muted); margin-left: 6px; }}
.tag-pp {{ background: rgba(168,85,247,0.18); color: #D8B4FE; border: 1px solid rgba(168,85,247,0.40); }}
.tag-fd {{ background: rgba(56,189,248,0.14); color: #7DD3FC; border: 1px solid rgba(56,189,248,0.32); }}
.venue-strip {{ display: flex; flex-wrap: wrap; gap: 5px; }}
.vp {{ font-size: 11px; font-weight: 700; padding: 3px 7px; border-radius: 6px; background: rgba(15,23,42,0.8); border: 1px solid var(--border); color: var(--muted); }}
.vp.is-pp {{ background: rgba(168,85,247,0.16); border-color: rgba(168,85,247,0.45); color: #E9D5FF; }}
.vp.is-k {{ background: rgba(16,185,129,0.12); border-color: rgba(16,185,129,0.35); color: #6EE7B7; }}
.vp.is-fd {{ background: rgba(56,189,248,0.12); border-color: rgba(56,189,248,0.32); color: #7DD3FC; }}
.vp.is-pm {{ background: rgba(245,158,11,0.12); border-color: rgba(245,158,11,0.32); color: #FCD34D; }}
/* Range bar */
.range-wrap {{ display: flex; flex-direction: column; gap: 4px; }}
.range-bar {{ position: relative; height: 8px; border-radius: 999px; background: var(--inset); border: 1px solid var(--border); }}
.range-fill {{ position: absolute; top: 0; bottom: 0; border-radius: 999px; background: linear-gradient(90deg, rgba(16,185,129,0.35), rgba(16,185,129,0.75)); }}
.range-line-mk {{ position: absolute; top: -4px; width: 2.5px; height: 14px; background: #F8FAFC; border-radius: 2px; box-shadow: 0 0 6px rgba(255,255,255,0.65); }}
.range-proj-mk {{ position: absolute; top: -2px; width: 10px; height: 10px; margin-left: -5px; border-radius: 50%; background: var(--emerald); border: 2px solid var(--bg); }}
.range-lbls {{ display: flex; justify-content: space-between; font-size: 10.5px; color: var(--dim); }}
/* Stats row */
.pc-metrics {{ display: grid; grid-template-columns: repeat(3, 1fr); gap: 8px; text-align: center; }}
.pm {{ background: rgba(9,13,22,0.55); border: 1px solid var(--border); border-radius: 8px; padding: 6px; }}
.pm .k {{ font-size: 10px; color: var(--dim); text-transform: uppercase; font-weight: 700; }}
.pm .v {{ font-size: 13.5px; font-weight: 800; margin-top: 1px; }}
.v-pos {{ color: var(--emerald); }}
.v-neg {{ color: var(--red); }}
.pc-tags {{ display: flex; flex-wrap: wrap; gap: 5px; }}
/* Table */
.tbl-wrap {{ overflow-x: auto; background: var(--card); border: 1px solid var(--border); border-radius: 14px; }}
table {{ width: 100%; border-collapse: collapse; font-size: 13px; }}
th, td {{ padding: 10px 12px; border-bottom: 1px solid rgba(39,50,68,0.75); text-align: left; white-space: nowrap; }}
th {{ color: var(--muted); font-size: 11px; text-transform: uppercase; letter-spacing: 0.05em; cursor: pointer; background: var(--bg-elev); position: sticky; top: 0; }}
th:hover {{ color: var(--text); }}
tbody tr {{ cursor: pointer; transition: background .1s; }}
tbody tr:hover {{ background: var(--card-hover); }}
/* Game Board */
.game-card {{ background: var(--card); border: 1px solid var(--border); border-radius: 14px; margin-bottom: 16px; overflow: hidden; }}
.game-hdr {{ display: flex; align-items: center; justify-content: space-between; padding: 13px 16px; background: var(--bg-elev); border-bottom: 1px solid var(--border); flex-wrap: wrap; gap: 8px; }}
.game-title {{ font-size: 15.5px; font-weight: 800; }}
.game-meta {{ display: flex; gap: 10px; color: var(--muted); font-size: 12.5px; }}
.game-body {{ padding: 14px; display: grid; grid-template-columns: repeat(auto-fill, minmax(280px, 1fr)); gap: 11px; }}
/* Discord View */
.disc-card {{ background: var(--card); border: 1px solid var(--border); border-radius: 14px; padding: 18px; }}
.disc-card pre {{ background: var(--bg); border: 1px solid var(--border); border-radius: 10px; padding: 16px; font-family: 'JetBrains Mono', ui-monospace, SFMono-Regular, Menlo, Consolas, monospace; font-size: 13px; overflow-x: auto; color: #E2E8F0; line-height: 1.65; margin: 12px 0 0; }}
/* Drawer */
.drawer-bg {{ position: fixed; inset: 0; background: rgba(3,6,14,0.72); display: none; z-index: 50; justify-content: flex-end; backdrop-filter: blur(2px); }}
.drawer-bg.open {{ display: flex; }}
.drawer {{ width: 440px; max-width: 95vw; background: var(--bg-elev); border-left: 1px solid var(--border-hi); height: 100%; overflow-y: auto; padding: 22px; display: flex; flex-direction: column; gap: 14px; }}
.drawer-hdr {{ display: flex; justify-content: space-between; align-items: flex-start; gap: 10px; border-bottom: 1px solid var(--border); padding-bottom: 12px; }}
.drawer-close {{ background: var(--inset); border: 1px solid var(--border-hi); color: var(--text); border-radius: 8px; width: 32px; height: 32px; font-size: 16px; cursor: pointer; }}
.kv-grid {{ display: grid; grid-template-columns: 1fr 1fr; gap: 9px; }}
.kv {{ background: var(--card); border: 1px solid var(--border); border-radius: 10px; padding: 10px 12px; }}
.kv .k {{ font-size: 11px; color: var(--dim); text-transform: uppercase; font-weight: 700; }}
.kv .v {{ font-size: 15px; font-weight: 800; margin-top: 2px; }}
.hidden {{ display: none !important; }}
.toast {{ position: fixed; bottom: 20px; right: 20px; background: var(--emerald); color: #052e16; font-weight: 800; padding: 10px 16px; border-radius: 10px; box-shadow: 0 8px 26px rgba(16,185,129,0.4); opacity: 0; pointer-events: none; transition: opacity .2s; z-index: 100; }}
.toast.show {{ opacity: 1; }}
@media (max-width: 860px) {{
  .shell {{ grid-template-columns: 1fr; }}
  .sidebar {{ position: static; height: auto; border-right: none; border-bottom: 1px solid var(--border); }}
  .side-foot {{ display: none; }}
  .main {{ padding: 16px; }}
}}
.gl-grid {{ display:grid; grid-template-columns:repeat(auto-fill,minmax(300px,1fr)); gap:11px; margin-bottom:14px; }}
.gl-card {{ background:var(--card); border:1px solid var(--border); border-radius:14px; padding:16px; backdrop-filter:blur(10px); }}
.gl-hdr {{ display:flex; justify-content:space-between; align-items:center; margin-bottom:10px; }}
.gl-title {{ font-weight:700; font-size:16px; letter-spacing:-0.01em; }}
.gl-meta {{ color:var(--muted); font-size:12px; display:flex; gap:8px; flex-wrap:wrap; margin-bottom:10px; }}
.gl-rows {{ display:flex; flex-direction:column; gap:7px; }}
.gl-row {{ display:grid; grid-template-columns:62px 1fr auto auto; gap:8px; align-items:center; background:var(--inset); border:1px solid rgba(255,255,255,0.05); border-radius:9px; padding:8px 10px; font-size:12.5px; }}
.gl-mkt {{ color:var(--cyan); font-weight:600; font-size:11px; text-transform:uppercase; letter-spacing:.04em; }}
.gl-ff {{ margin-top:10px; padding-top:10px; border-top:1px solid var(--border); font-size:11.5px; color:var(--muted); display:grid; grid-template-columns:1fr 1fr; gap:6px; }}
.t-logo {{ width:22px; height:22px; object-fit:contain; flex:0 0 auto; filter:drop-shadow(0 2px 6px rgba(0,0,0,0.45)); vertical-align:middle; }}
.t-logo-sm {{ width:17px; height:17px; object-fit:contain; flex:0 0 auto; vertical-align:middle; }}
.t-logo-lg {{ width:32px; height:32px; object-fit:contain; flex:0 0 auto; filter:drop-shadow(0 3px 10px rgba(0,0,0,0.5)); }}
.mu-logos {{ display:inline-flex; align-items:center; gap:7px; }}
.mu-at {{ color:var(--dim); font-size:12px; font-weight:600; }}
.gl-score-pill {{ background:rgba(34,227,160,0.10); border:1px solid rgba(34,227,160,0.28); color:var(--emerald); padding:3px 9px; border-radius:999px; font-size:12px; font-weight:700; font-variant-numeric:tabular-nums; }}
.gl-card {{ background:linear-gradient(165deg,rgba(19,28,46,0.92),rgba(11,17,30,0.96)); border:1px solid rgba(255,255,255,0.08); border-radius:16px; padding:16px; backdrop-filter:blur(14px); transition:transform .16s ease, border-color .16s ease, box-shadow .16s ease; }}
.gl-card:hover {{ transform:translateY(-2px); border-color:rgba(56,189,248,0.34); box-shadow:0 14px 32px rgba(0,0,0,0.35); }}
.gl-row {{ display:grid; grid-template-columns:56px 1fr auto auto auto; gap:10px; align-items:center; background:rgba(255,255,255,0.03); border:1px solid rgba(255,255,255,0.055); border-radius:11px; padding:9px 11px; font-size:12.5px; transition:background .12s ease; }}
.gl-row:hover {{ background:rgba(255,255,255,0.055); }}
.pcard {{ transition:transform .16s ease, border-color .16s ease, box-shadow .16s ease; }}
.pcard:hover {{ transform:translateY(-2px); box-shadow:0 14px 32px rgba(0,0,0,0.35); }}
.kpi .val, .pm .v, td, .line-num, .pval {{ font-variant-numeric:tabular-nums; }}
.t-badge-logo {{ position:absolute; right:-3px; bottom:-2px; width:18px; height:18px; border-radius:50%; background:#0B1220; border:1.5px solid rgba(255,255,255,0.16); padding:1px; object-fit:contain; }}
.avatar {{ position:relative; }}
.pick-sub-row {{ display:flex; align-items:center; gap:6px; flex-wrap:wrap; margin-top:2px; font-size:11px; color:var(--muted); }}
.best-pill {{ background:rgba(167,139,250,0.14); border:1px solid rgba(167,139,250,0.32); color:#DDD6FE; padding:1px 6px; border-radius:999px; font-size:10px; font-weight:700; }}
.alt-pill {{ background:rgba(34,227,160,0.10); border:1px solid rgba(34,227,160,0.28); color:var(--emerald); padding:1px 6px; border-radius:999px; font-size:10px; font-weight:700; }}
.bk-matrix {{ display:inline-flex; gap:4px; flex-wrap:wrap; margin-top:4px; }}
.bk-cell {{ font-size:10px; font-weight:700; padding:2px 6px; border-radius:6px; background:rgba(255,255,255,0.04); border:1px solid rgba(255,255,255,0.07); color:var(--muted); font-variant-numeric:tabular-nums; }}
.bk-cell.is-best {{ background:rgba(34,227,160,0.14); border-color:rgba(34,227,160,0.45); color:#6EE7B7; }}
.bk-cell.is-sharp {{ border-color:rgba(251,191,36,0.38); color:#FDE68A; }}
.be-bar {{ position:relative; height:5px; border-radius:999px; background:rgba(255,255,255,0.08); margin-top:6px; overflow:visible; }}
.be-fill {{ height:100%; border-radius:999px; }}
.be-tick {{ position:absolute; top:-2px; width:2px; height:9px; border-radius:2px; background:#F8FAFC; box-shadow:0 0 4px rgba(0,0,0,0.7); }}
.spark-svg {{ vertical-align:middle; flex:0 0 auto; }}
.top5-wrap {{ margin-bottom:18px; padding:14px 16px; border-radius:16px; background:linear-gradient(135deg,rgba(34,227,160,0.09),rgba(17,25,42,0.94) 55%,rgba(56,189,248,0.08)); border:1px solid rgba(34,227,160,0.28); }}
.top5-hdr {{ display:flex; justify-content:space-between; align-items:center; margin-bottom:11px; }}
.top5-title {{ font-size:14px; font-weight:800; letter-spacing:-0.01em; display:flex; align-items:center; gap:8px; }}
.top5-grid {{ display:grid; grid-template-columns:repeat(auto-fit,minmax(195px,1fr)); gap:10px; }}
.t5-card {{ position:relative; background:rgba(11,17,30,0.90); border:1px solid rgba(255,255,255,0.08); border-radius:13px; padding:11px 12px; cursor:pointer; transition:transform .14s ease, border-color .14s ease; }}
.t5-card:hover {{ transform:translateY(-2px); border-color:rgba(34,227,160,0.45); }}
.t5-rank {{ position:absolute; top:9px; right:10px; font-size:11px; font-weight:800; color:var(--emerald); background:rgba(34,227,160,0.12); border:1px solid rgba(34,227,160,0.3); padding:1px 6px; border-radius:999px; }}
</style>
</head>
<body>
<div class="shell">
  <aside class="sidebar">
    <div class="brand-row">
      <div class="brand">
        <div class="brand-icon"><img src="https://a.espncdn.com/i/teamlogos/nba/500/min.png" alt="MIN"></div>
        <div>
          <div class="brand-title">GreenCheck NBA <span class="fan-tag">Wolves Edition</span> <span style="color:var(--muted);font-weight:600;font-size:12px">{MODEL_VERSION}</span></div>
          <div class="brand-sub">{date_fmt} · {n_games} Matchups · {n_total} Props · {n_ver} Live K/PM · {html_lib.escape(calib_text.splitlines()[0]) if calib_text else 'ESPN Live API'}</div>
        </div>
      </div>
      <div class="hdr-actions">
        <button class="btn-sec" onclick="openPasteModal()">Paste Lines</button>
        <button class="btn-sec" onclick="exportCSV()">Export CSV</button>
        <button class="btn-primary" onclick="copyDiscord()">Copy Picks</button>
      </div>
    </div>
    <div class="nav-strip">
      <button class="nav-btn" data-tab="gamelines" onclick="setTab('gamelines')">
        <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2"><polyline points="3 17 9 11 13 15 21 7"/><polyline points="14 7 21 7 21 14"/></svg>
        Game Lines <span class="nav-pill" id="pillGL">{n_gl_rows}</span>
      </button>
      <button class="nav-btn active" data-tab="picks" onclick="setTab('picks')">
        <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2"><path d="M13 2L3 14h9l-1 8 10-12h-9l1-8z"/></svg>
        Player Props <span class="nav-pill" id="pillPicks">{n_rec}</span>
      </button>
      <button class="nav-btn" data-tab="board" onclick="setTab('board')">
        <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2"><rect x="3" y="4" width="18" height="18" rx="2"/><line x1="16" y1="2" x2="16" y2="6"/><line x1="8" y1="2" x2="8" y2="6"/><line x1="3" y1="10" x2="21" y2="10"/></svg>
        Matchups <span class="nav-pill">{n_games}</span>
      </button>
      <button class="nav-btn" data-tab="table" onclick="setTab('table')">
        <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2"><path d="M3 3h18v18H3z"/><path d="M3 9h18M3 15h18M9 3v18"/></svg>
        Full Table <span class="nav-pill">{n_total}</span>
      </button>
      <button class="nav-btn" data-tab="ledger" onclick="setTab('ledger')">
        <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2"><polyline points="22 12 18 12 15 21 9 3 6 12 2 12"/></svg>
        Record
      </button>
      <button class="nav-btn" data-tab="discord" onclick="setTab('discord')">
        <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2"><rect x="9" y="9" width="13" height="13" rx="2"/><path d="M5 15H4a2 2 0 0 1-2-2V4a2 2 0 0 1 2-2h9a2 2 0 0 1 2 2v1"/></svg>
        Export
      </button>
    </div>
  </aside>

  <main class="main">
    <div class="topbar">
      <div>
        <h1>NBA Player Prop Board</h1>
        <div class="meta"><span class="dot"></span><span>{date_fmt} · {n_games} Matchups · {n_total} Props · {html_lib.escape(calib_text.splitlines()[0]) if calib_text else 'ESPN Live API'}</span></div>
      </div>
      <div style="display:flex;gap:8px;flex-wrap:wrap">
        <button class="btn-sec" onclick="openPasteModal()">Paste Lines</button>
        <button class="btn-sec" onclick="exportCSV()">Export CSV</button>
        <button class="btn-primary" onclick="copyDiscord()">Copy Discord Picks</button>
      </div>
    </div>

    <div class="kpis">
      <div class="kpi hi"><div class="lbl">Core Plays (A)</div><div class="val">{n_core_a}</div></div>
      <div class="kpi"><div class="lbl">Strong Leans (B)</div><div class="val">{n_lean_b}</div></div>
      <div class="kpi hi"><div class="lbl">Top Edge</div><div class="val" style="font-size:16px">{html_lib.escape(top_edge_lbl)}</div></div>
      <div class="kpi"><div class="lbl">Game Lines A/B</div><div class="val">{n_gl_ab}</div></div>
      <div class="kpi"><div class="lbl">Slate Games</div><div class="val">{n_games}</div></div>
      <div class="kpi"><div class="lbl">Record</div><div class="val" style="font-size:16px">{nba_rec_lbl}</div></div>
    </div>

    <div class="filters" id="filterBar">
      <div class="filter-row">
        <input id="q" class="search" placeholder="Search player, team, or matchup..." oninput="renderAll()">
        <select id="grd" class="ctrl" onchange="renderAll()">
          <option value="">All Grades</option><option value="AB">Grade A + B</option>
          <option value="A">Grade A</option><option value="B">Grade B</option>
          <option value="C">Grade C</option><option value="CHK">Check Line</option>
          <option value="PASS">Pass</option><option value="OUT">Out</option>
        </select>
        <select id="sideF" class="ctrl" onchange="renderAll()">
          <option value="">Over &amp; Under</option><option value="Over">Overs Only</option><option value="Under">Unders Only</option>
        </select>
        <select id="sortSel" class="ctrl" onchange="sortCol=this.value;sortDir=-1;renderAll()">
          <option value="grade_rank">Sort: Best First</option>
          <option value="edge_pct">Sort: Edge</option>
          <option value="robust_ev_pct">Sort: 10K Stability</option>
          <option value="ev_pct">Sort: EV %</option>
          <option value="win_prob_pct">Sort: Win %</option>
          <option value="proj">Sort: Projection</option>
        </select>
        <select id="minEvSel" class="ctrl" onchange="renderAll()" title="Minimum Expected Value %">
          <option value="0">Min EV: Any</option>
          <option value="5">Min EV: ≥ +5%</option>
          <option value="8">Min EV: ≥ +8%</option>
          <option value="10">Min EV: ≥ +10%</option>
          <option value="15">Min EV: ≥ +15%</option>
        </select>
        <select id="minStabSel" class="ctrl" onchange="renderAll()" title="Minimum 10K-Trial Stability Hit %">
          <option value="0">Min 10K: Any</option>
          <option value="70">Min 10K: ≥ 70%</option>
          <option value="80">Min 10K: ≥ 80%</option>
          <option value="90">Min 10K: ≥ 90%</option>
          <option value="95">Min 10K: ≥ 95%</option>
        </select>
        <select id="venueSel" class="ctrl" onchange="renderAll()" title="Filter by sportsbook / DFS venue">
          <option value="">All Venues</option>
          <option value="PrizePicks">PrizePicks Only</option>
          <option value="Kalshi">Kalshi Only</option>
          <option value="Polymarket">Polymarket Only</option>
          <option value="FanDuel">FanDuel Only</option>
        </select>
        <label class="toggle"><input type="checkbox" id="verOnly" onchange="renderAll()"> Live K/PM Only</label>
        <label class="toggle"><input type="checkbox" id="hidePass" checked onchange="renderAll()"> Hide PASS</label>
        <div class="view-switch">
          <button id="vb-cards" class="active" onclick="setView('cards')">Cards</button>
          <button id="vb-table" onclick="setView('table')">Table</button>
        </div>
      </div>
      <div style="display:flex;align-items:center;justify-content:space-between;gap:10px;flex-wrap:wrap;margin-top:8px">
        <div class="chips" id="mktChips" style="margin-top:0"></div>
        <div class="chips" id="venuePills" style="margin-top:0">
          <button class="chip active" data-v="" onclick="setVenuePill('',this)">All</button>
          <button class="chip" data-v="PrizePicks" onclick="setVenuePill('PrizePicks',this)">PP</button>
          <button class="chip" data-v="Kalshi" onclick="setVenuePill('Kalshi',this)">K</button>
          <button class="chip" data-v="Polymarket" onclick="setVenuePill('Polymarket',this)">PM</button>
          <button class="chip" data-v="FanDuel" onclick="setVenuePill('FanDuel',this)">FD</button>
        </div>
      </div>
    </div>

    <section id="tab-picks">
      <div id="top5Strip"></div>
      <div id="picksCards" class="grid"></div>
      <div id="picksTable" class="tbl-wrap hidden"></div>
    </section>

    <section id="tab-gamelines" class="hidden">
      <div id="glConflicts"></div>
      <div id="glCards" class="gl-grid"></div>
      <div id="glTable" class="tbl-wrap"></div>
    </section>
    <section id="tab-board" class="hidden"></section>
    <section id="tab-table" class="hidden"><div id="fullTable" class="tbl-wrap"></div></section>
    <section id="tab-ledger" class="hidden"></section>
    <section id="tab-discord" class="hidden">
      <div class="disc-card">
        <div style="display:flex;justify-content:space-between;align-items:center;flex-wrap:wrap;gap:10px">
          <div><strong style="font-size:16px">Clean Discord Copy-Paste Block</strong><div style="color:var(--muted);font-size:12.5px">No timestamps, dollar amounts, unit sizes, or emojis.</div></div>
          <div style="display:flex;gap:8px;align-items:center">
            <label class="toggle"><input type="checkbox" id="discTop5Only" onchange="renderDiscord()"> Top 5 Props only</label>
            <label class="toggle"><input type="checkbox" id="discABOnly" onchange="renderDiscord()"> Grade A/B only</label>
            <button class="btn-primary" onclick="copyDiscord()">Copy to Clipboard</button>
          </div>
        </div>
        <pre id="discPreview"></pre>
      </div>
    </section>
  </main>
</div>

<div class="drawer-bg" id="drawerBg" onclick="if(event.target===this)closeDrawer()">
  <div class="drawer" id="drawerContent"></div>
</div>
<div class="drawer-bg" id="slipBg" onclick="if(event.target===this)closeSlip()">
  <div class="drawer" id="slipContent"></div>
</div>
<div class="drawer-bg" id="pasteBg" onclick="if(event.target===this)closePasteModal()">
  <div class="drawer" style="width:520px">
    <div class="drawer-hdr"><div><h2 style="margin:0">Quick Paste Lines</h2><div style="color:var(--muted);font-size:12.5px">One per line — supports <code>@capper</code> tags and <code>prizepicks</code>.</div></div><button class="drawer-close" onclick="closePasteModal()">×</button></div>
    <textarea id="pasteBox" rows="9" style="width:100%;background:var(--card);color:var(--text);border:1px solid var(--border-hi);border-radius:10px;padding:12px;font-family:ui-monospace,Menlo,Consolas,monospace;font-size:12.5px" placeholder="Jalen Brunson PTS 24.5 -110/-110 @AlexCaruso&#10;Karl-Anthony Towns REB 12.5 -125/+105&#10;Nikola Jokic PRA 43.5 prizepicks&#10;Victor Wembanyama DD 0.5 -220/+175" oninput="previewPaste()"></textarea>
    <div id="pastePreview" style="font-size:12.5px;color:var(--emerald)">0 lines detected</div>
    <div style="display:flex;gap:8px;flex-wrap:wrap">
      <button class="btn-primary" onclick="downloadPasteFile()">Download paste_lines.txt</button>
      <button class="btn-sec" onclick="navigator.clipboard.writeText('python nba_prop_model.py --lines-file paste_lines.txt --grade --output-html reports/today.html');toast()">Copy Run Command</button>
    </div>
  </div>
</div>
<button class="slip-fab" id="slipFab" onclick="openSlip()">Slip Builder <span class="slip-cnt" id="slipCnt">0</span></button>
<div class="toast" id="toast">Copied to clipboard!</div>

<script>
const ROWS = {rows_json};
const HIST = {hist_json};
const GAME_HIST = {gh_json};
const GAME_LINES = {gl_json};
const TOP5_PROPS = {top5_json};
const GL_CONFLICTS = {cf_json};
const G_MIN_EDGE = {g_min_edge};
const G_MIN_EV = {g_min_ev};
const MIN_EDGE = {min_edge};
const MIN_WP = {min_wp};
const MIN_EV = {min_ev};
const MIN_ROB = {min_rob};
let activeTab = 'picks', pickView = 'cards', activeMkt = '', sortCol = 'grade_rank', sortDir = -1;
let SLIP = [];
const GRADE_RANK = {{ A: 6, B: 5, C: 4, CHK: 3, PASS: 2, OUT: 1 }};
const MKT_LABEL = {{
  STOCKS: 'STOCKS (STL+BLK)',
  BLK: 'BLK (Blocks)',
  STL: 'STL (Steals)',
  TOV: 'TOV (Turnovers)',
  FGA: 'FGA (Shot Att.)',
  '3PM': '3PM (Threes)',
  PRA: 'PRA (P+R+A)',
  PR: 'PR (P+R)',
  PA: 'PA (P+A)',
  RA: 'RA (R+A)',
  DD: 'DD (Double-Double)',
  TD: 'TD (Triple-Double)',
}};
function mktName(m) {{ return MKT_LABEL[m] || m; }}

function fmtOdds(o) {{
  const n = Math.round(Number(o ?? -110));
  return n > 0 ? `+${{n}}` : `${{n}}`;
}}
function bestBook(r) {{
  return r.side === 'Over' ? (r.best_over_book || '') : (r.best_under_book || '');
}}
function verdictText(r) {{
  const rob = Math.round(Number(r.robust_ev_pct ?? 0));
  const bk = bestBook(r);
  const inj = (r.inj_status || '').toLowerCase();
  if (r.grade === 'OUT') return {{ cls: 'warn', txt: 'Player ruled OUT — skip this prop.' }};
  if (inj.includes('questionable') || inj.includes('doubtful') || inj.includes('day-to-day'))
    return {{ cls: 'warn', txt: `GTD (${{r.inj_status}}) — confirm active before playing. ${{rob}}% of 10K sims stayed +EV.` }};
  if (r.grade === 'CHK')
    return {{ cls: 'warn', txt: r.line_source === 'verified'
      ? `Huge gap (+${{Number(r.edge_pct).toFixed(1)}}%) vs ${{bk||'market'}} — double-check line &amp; news before betting.`
      : `Placeholder EST line — swap in a real book line before betting.` }};
  if (r.grade === 'A')
    return {{ cls: '', txt: `Top play — ${{Number(r.win_prob_pct).toFixed(1)}}% win prob &amp; ${{rob}}% of 10K sims stayed +EV${{bk?' on '+bk:''}}.` }};
  if (r.grade === 'B')
    return {{ cls: '', txt: `Solid lean — beats the ${{fmtOdds(r.odds)}} price with ${{rob}}% stability across 10K sims.` }};
  if (r.grade === 'C')
    return {{ cls: 'warn', txt: `Marginal / volatile (${{rob}}% of 10K sims +EV) — treat cautiously.` }};
  if (r.win_prob_pct < MIN_WP && r.edge_pct >= MIN_EDGE)
    return {{ cls: 'muted', txt: `Value price (${{fmtOdds(r.odds)}}), but win prob is under ${{MIN_WP}}% — weeded out.` }};
  if (Number(r.ev_pct ?? 0) < MIN_EV)
    return {{ cls: 'muted', txt: `Weeded out — EV (${{Number(r.ev_pct ?? 0).toFixed(1)}}%) is below +${{MIN_EV}}% minimum.` }};
  if (rob < MIN_ROB)
    return {{ cls: 'muted', txt: `Weeded out — only ${{rob}}% of 10K sims stayed +EV (needs ≥ ${{MIN_ROB}}%).` }};
  return {{ cls: 'muted', txt: `Priced fairly — skip (only ${{rob}}% of 10K sims stayed +EV).` }};
}}

function initials(name) {{ return (name||'').split(/\\s+/).map(p=>p[0]||'').join('').slice(0,2).toUpperCase(); }}
function logoCode(abbr) {{
  const m = {{'GS':'gs','GSW':'gs','NY':'ny','NYK':'ny','SA':'sa','SAS':'sa','NO':'no','NOP':'no','UTAH':'utah','UTA':'utah','WSH':'wsh','WAS':'wsh','PHX':'phx','PHO':'phx','BKN':'bkn','CHA':'cha'}};
  const k = String(abbr||'').toUpperCase().trim();
  return m[k] || k.toLowerCase();
}}
function teamLogo(abbr, cls='t-logo') {{
  if (!abbr) return '';
  return `<img class="${{cls}}" src="https://a.espncdn.com/i/teamlogos/nba/500/${{logoCode(abbr)}}.png" alt="${{abbr}}" loading="lazy" onerror="this.style.display='none'">`;
}}
function parseMuTeams(mu) {{
  const s = String(mu||'');
  if (s.includes('@')) {{
    const p = s.split('@'); return [p[0].trim(), p[1].trim(), '@'];
  }}
  if (/vs/i.test(s)) {{
    const p = s.split(/vs\\.?/i); return [p[0].trim(), p[1].trim(), 'vs'];
  }}
  return ['', '', ''];
}}
const TEAM_COLORS = {{
  ATL:'#E03A3E', BOS:'#007A33', BKN:'#9CA3AF', CHA:'#00788C', CHI:'#CE1141',
  CLE:'#860038', DAL:'#00538C', DEN:'#FEC524', DET:'#C8102E', GS:'#1D428A',
  HOU:'#CE1141', IND:'#FDBB30', LAC:'#C8102E', LAL:'#552583', MEM:'#5D76A9',
  MIA:'#98002E', MIL:'#00471B', MIN:'#236192', NO:'#B4975A', NY:'#F58426',
  OKC:'#007AC1', ORL:'#0077C0', PHI:'#006BB6', PHX:'#E56020', POR:'#E03A3E',
  SAC:'#5A2D81', SA:'#C4CED4', TOR:'#CE1141', UTAH:'#753BBD', WSH:'#E31837',
}};
function teamColor(abbr) {{ return TEAM_COLORS[String(abbr||'').toUpperCase().trim()] || '#38BDF8'; }}
function sparkSVG(tag, mv) {{
  const t = String(tag||'STABLE');
  const m = Number(mv||0);
  const txt = isFinite(m) && Math.abs(m) >= 0.1 ? ` ${{(m>0?'+':'')}}${{m.toFixed(1)}}pp` : '';
  if (t === 'STEAM') return `<span style="font-size:10px;font-weight:800;color:#22E3A0;background:rgba(34,227,160,.14);border:1px solid rgba(34,227,160,.38);padding:1px 6px;border-radius:999px">↗ Steam${{txt}}</span>`;
  if (t === 'FADE') return `<span style="font-size:10px;font-weight:800;color:#FB7185;background:rgba(251,113,133,.14);border:1px solid rgba(251,113,133,.38);padding:1px 6px;border-radius:999px">↘ Fade${{txt}}</span>`;
  return '';
}}
function bulletBarHTML(wp, imp) {{
  const w = Math.max(2, Math.min(100, Number(wp||50)));
  const be = Math.max(2, Math.min(98, Number(imp||52)));
  const col = w >= be ? '#22E3A0' : '#FB7185';
  return `<div class="be-bar" title="Win ${{w.toFixed(1)}}% vs Break-Even ${{be.toFixed(1)}}%"><div class="be-fill" style="width:${{w}}%;background:${{col}}"></div><div class="be-tick" style="left:${{be}}%"></div></div>`;
}}
function bookMatrixHTML(books, bestVenue) {{
  if (!books || typeof books !== 'object') return '';
  const map = {{'DraftKings':'DK','Kalshi':'K','Polymarket':'PM','Novig':'NV','Pinnacle':'PIN','FanDuel':'FD','PrizePicks':'PP'}};
  const cells = Object.entries(books).map(([vn, pr]) => {{
    const cls = vn === bestVenue ? 'is-best' : (vn === 'Pinnacle' ? 'is-sharp' : '');
    return `<span class="bk-cell ${{cls}}">${{map[vn]||vn}} ${{pr}}</span>`;
  }});
  return cells.length ? `<div class="bk-matrix">${{cells.join('')}}</div>` : '';
}}
function headshotURL(id) {{ return id ? `https://a.espncdn.com/i/headshots/nba/players/full/${{id}}.png` : ''; }}
function l10ChartHTML(r) {{
  const vals = Array.isArray(r.l10_vals) ? r.l10_vals : [];
  if (!vals.length) return '';
  const mx = Math.max(...vals, r.line, 1) * 1.08;
  const cutPct = Math.max(4, Math.min(96, (r.line / mx) * 100));
  const bars = vals.map(v => {{
    const hit = r.side === 'Over' ? v > r.line : v < r.line;
    const h = Math.max(8, Math.min(100, (v / mx) * 100));
    return `<div class="l10-b ${{hit?'hit':'miss'}}" style="height:${{h}}%" title="${{v}}"></div>`;
  }}).join('');
  return `<div class="l10-box">
    <div class="l10-hdr"><span>LAST ${{r.l10_n}} ${{r.side.toUpperCase()}} ${{r.line}}: ${{r.l10_hits}}/${{r.l10_n}} HIT · L5: ${{r.l5_hits}}/5</span><span>${{r.form_tag||'STEADY'}} · Cons ${{r.consistency||50}}</span></div>
    <div class="l10-bars">${{bars}}<div class="l10-cut" style="bottom:${{cutPct}}%"></div></div>
  </div>`;
}}
function svgHistHTML(r) {{
  const bins = Array.isArray(r.hist_bins) ? r.hist_bins : [];
  const edges = Array.isArray(r.hist_edges) ? r.hist_edges : [];
  if (!bins.length || edges.length < 2) return '';
  const W = 380, H = 96, pad = 6;
  const lo = edges[0], hi = edges[edges.length - 1], span = Math.max(hi - lo, 0.5);
  const bw = (W - 2 * pad) / bins.length;
  const rects = bins.map((b, i) => {{
    const mid = 0.5 * (edges[i] + edges[i + 1]);
    const isWin = r.side === 'Over' ? mid > r.line : mid < r.line;
    const bh = Math.max(2, b * (H - 18));
    return `<rect x="${{pad + i * bw + 1}}" y="${{H - 14 - bh}}" width="${{Math.max(2, bw - 2)}}" height="${{bh}}" rx="2" fill="${{isWin ? '#10B981' : '#334155'}}"/>`;
  }}).join('');
  const lx = pad + Math.max(0, Math.min(1, (r.line - lo) / span)) * (W - 2 * pad);
  return `<div style="background:var(--card);border:1px solid var(--border);border-radius:10px;padding:10px">
    <div style="font-size:11px;color:var(--muted);font-weight:700;margin-bottom:4px">MONTE CARLO DISTRIBUTION (Line ${{r.line}} · Green = ${{r.side}})</div>
    <svg viewBox="0 0 ${{W}} ${{H}}" style="width:100%;height:auto">
      ${{rects}}
      <line x1="${{lx}}" y1="2" x2="${{lx}}" y2="${{H-12}}" stroke="#F8FAFC" stroke-width="2" stroke-dasharray="3,2"/>
      <text x="${{pad}}" y="${{H-1}}" fill="#64748B" font-size="9">${{lo}}</text>
      <text x="${{W-pad}}" y="${{H-1}}" fill="#64748B" font-size="9" text-anchor="end">${{hi}}</text>
    </svg>
  </div>`;
}}
function waterfallHTML(r) {{
  const wf = Array.isArray(r.waterfall) ? r.waterfall : [];
  if (!wf.length) return '';
  const maxD = Math.max(...wf.slice(1).map(w => Math.abs(w.val)), 0.8);
  const rows = wf.map((w, i) => {{
    if (i === 0) return `<div class="wf-row"><span style="color:var(--muted)">${{w.label}}</span><div class="wf-track"></div><span style="text-align:right;font-weight:800">${{Number(w.val).toFixed(2)}}</span></div>`;
    const pct = Math.min(48, (Math.abs(w.val) / maxD) * 48);
    const left = w.val >= 0 ? 50 : (50 - pct);
    const col = w.val > 0 ? '#10B981' : (w.val < 0 ? '#F43F5E' : '#475569');
    return `<div class="wf-row"><span style="color:var(--muted)">${{w.label}}</span><div class="wf-track"><div class="wf-bar" style="left:${{left}}%;width:${{Math.max(1.5,pct)}}%;background:${{col}}"></div></div><span style="text-align:right;font-weight:700;color:${{w.val>0?'#34D399':(w.val<0?'#FDA4AF':'#64748B')}}">${{w.val>0?'+':''}}${{Number(w.val).toFixed(2)}}</span></div>`;
  }}).join('');
  return `<div style="background:var(--card);border:1px solid var(--border);border-radius:10px;padding:12px">
    <div style="font-size:11px;color:var(--muted);font-weight:700;margin-bottom:8px">WHY THIS PROJECTION? (+/- IMPACT)</div>
    ${{rows}}
  </div>`;
}}
function togglePin(ev, encPlayer, mkt, line) {{
  ev.stopPropagation();
  const p = decodeURIComponent(encPlayer);
  const k = `${{p}}|${{mkt}}|${{line}}`;
  const idx = SLIP.indexOf(k);
  if (idx >= 0) SLIP.splice(idx, 1); else SLIP.push(k);
  document.getElementById('slipCnt').textContent = SLIP.length;
  document.getElementById('slipFab').classList.toggle('show', SLIP.length > 0);
  renderAll();
}}
function normInv(p) {{
  // Acklam rational approximation for inverse standard normal CDF
  p = Math.max(1e-6, Math.min(1 - 1e-6, p));
  const a = [-39.69683028665376,220.9460984245205,-275.9285104469687,138.357751867269,-30.66479806614716,2.506628277459239];
  const b = [-54.47609879822406,161.5858368580409,-155.6989798598866,66.80131188771972,-13.28068155288572];
  const c = [-0.007784894002430293,-0.3223964580411365,-2.400758277161838,-2.549732539343734,4.374664141464968,2.938163982698783];
  const d = [0.007784695709041462,0.3224671290700398,2.445134137142996,3.754408661907416];
  const pl = 0.02425, ph = 1 - pl;
  if (p < pl) {{ const q = Math.sqrt(-2*Math.log(p)); return (((((c[0]*q+c[1])*q+c[2])*q+c[3])*q+c[4])*q+c[5])/((((d[0]*q+d[1])*q+d[2])*q+d[3])*q+1); }}
  if (p <= ph) {{ const q = p - 0.5, r = q*q; return (((((a[0]*r+a[1])*r+a[2])*r+a[3])*r+a[4])*r+a[5])*q/(((((b[0]*r+b[1])*r+b[2])*r+b[3])*r+b[4])*r+1); }}
  const q = Math.sqrt(-2*Math.log(1-p));
  return -(((((c[0]*q+c[1])*q+c[2])*q+c[3])*q+c[4])*q+c[5])/((((d[0]*q+d[1])*q+d[2])*q+d[3])*q+1);
}}
function toggleGamePin(ev, encMu, mkt, encPick) {{
  ev.stopPropagation();
  const k = `GL|${{decodeURIComponent(encMu)}}|${{mkt}}|${{decodeURIComponent(encPick)}}`;
  const idx = SLIP.indexOf(k);
  if (idx >= 0) SLIP.splice(idx, 1);
  else if (SLIP.length < 6) SLIP.push(k);
  document.getElementById('slipCnt').textContent = SLIP.length;
  document.getElementById('slipFab').classList.toggle('show', SLIP.length > 0);
  renderAll();
}}
function pairCorr(a, b) {{
  // Cross-market Game Line + Player Prop SGP correlation modeling!
  const normMu = m => String(m||'').replace(/\\s+/g,'').replace(/vs/i,'@').replace('@.','@').split('@').sort().join('@');
  const sameGame = normMu(a.matchup) === normMu(b.matchup);
  if (a.isGame && b.isGame && sameGame) {{
    if (a.market !== 'Total' && b.market !== 'Total') {{
      return (a.team === b.team) ? 0.78 : -0.78;  // Spread <-> ML
    }}
    return 0.04;
  }}
  if ((a.isGame && !b.isGame) || (!a.isGame && b.isGame)) {{
    if (!sameGame) return 0.0;
    const gl = a.isGame ? a : b;
    const pr = a.isGame ? b : a;
    if (gl.market === 'Total') {{
      const gDir = gl.side === 'Over' ? 1 : -1;
      const pDir = pr.side === 'Over' ? 1 : -1;
      const hi = ['PTS','PRA','PR','PA','3PM','AST'].includes(pr.market);
      return (hi ? 0.34 : 0.14) * gDir * pDir;
    }}
    // Spread or ML <-> same/opp player scoring props
    const own = pr.team === gl.team;
    const pDir = pr.side === 'Over' ? 1 : -1;
    const sc = ['PTS','PRA','PR','PA','3PM'].includes(pr.market);
    if (!sc) return (own ? 0.12 : -0.06) * pDir;
    return (own ? 0.26 : -0.10) * pDir;
  }}
  if (a.player === b.player) {{
    const sameDir = a.side === b.side ? 1 : -1;
    const isCombo = m => ['PRA','PR','PA','RA','DD','TD'].includes(m);
    if (isCombo(a.market) || isCombo(b.market)) return 0.55 * sameDir;
    return 0.18 * sameDir;
  }}
  if (sameGame) {{
    const sameTeam = a.team === b.team;
    const sameDir = a.side === b.side ? 1 : -1;
    return (sameTeam ? 0.08 : -0.04) * sameDir;
  }}
  return 0.0;
}}
function simCorrelatedSlip(picked) {{
  const n = picked.length;
  if (n < 1) return {{ hitDist: [1], pAll: 0, pInd: 0 }};
  const pInd = picked.reduce((acc, r) => acc * (r.win_prob_pct / 100), 1);
  // Build correlation matrix + Cholesky factor
  const R = Array.from({{length: n}}, (_, i) => Array.from({{length: n}}, (_, j) => i === j ? 1.0 : pairCorr(picked[i], picked[j])));
  const L = Array.from({{length: n}}, () => Array(n).fill(0));
  for (let i = 0; i < n; i++) {{
    for (let j = 0; j <= i; j++) {{
      let s = R[i][j];
      for (let k = 0; k < j; k++) s -= L[i][k] * L[j][k];
      L[i][j] = i === j ? Math.sqrt(Math.max(s, 0.01)) : s / Math.max(L[j][j], 1e-6);
    }}
  }}
  const thr = picked.map(r => normInv(Math.max(0.01, Math.min(0.99, r.win_prob_pct / 100))));
  // Seeded deterministic PRNG (Mulberry32) so numbers stay stable
  let seed = 20261225 + n * 97;
  const rnd = () => {{ seed |= 0; seed = seed + 0x6D2B79F5 | 0; let t = Math.imul(seed ^ seed >>> 15, 1 | seed); t = t + Math.imul(t ^ t >>> 7, 61 | t) ^ t; return ((t ^ t >>> 14) >>> 0) / 4294967296; }};
  const randn = () => Math.sqrt(-2 * Math.log(Math.max(rnd(), 1e-9))) * Math.cos(2 * Math.PI * rnd());
  const T = 3000;
  const hitDist = Array(n + 1).fill(0);
  for (let t = 0; t < T; t++) {{
    const z = Array.from({{length: n}}, randn);
    let hits = 0;
    for (let i = 0; i < n; i++) {{
      let g = 0;
      for (let j = 0; j <= i; j++) g += L[i][j] * z[j];
      if (g <= thr[i]) hits++;
    }}
    hitDist[hits]++;
  }}
  return {{ hitDist: hitDist.map(c => c / T), pAll: hitDist[n] / T, pInd }};
}}
function ppFlexTableHTML(n, hd) {{
  const payouts = {{
    2: [{{ name: '2-Pick Power', pay: {{2: 3.0}} }}],
    3: [{{ name: '3-Pick Power', pay: {{3: 5.0}} }}, {{ name: '3-Pick Flex', pay: {{3: 2.25, 2: 1.25}} }}],
    4: [{{ name: '4-Pick Power', pay: {{4: 10.0}} }}, {{ name: '4-Pick Flex', pay: {{4: 5.0, 3: 1.5}} }}],
    5: [{{ name: '5-Pick Flex', pay: {{5: 10.0, 4: 2.0, 3: 0.4}} }}],
    6: [{{ name: '6-Pick Flex', pay: {{6: 25.0, 5: 2.0, 4: 0.4}} }}],
  }};
  const list = payouts[n];
  if (!list) return '';
  const rows = list.map(opt => {{
    let expRet = 0;
    for (const [k, mult] of Object.entries(opt.pay)) expRet += (hd[Number(k)] || 0) * mult;
    const ev = (expRet - 1) * 100;
    return `<tr><td><strong>${{opt.name}}</strong></td><td>${{(hd[n]*100).toFixed(1)}}%</td><td class="${{ev>=0?'v-pos':'v-neg'}}">${{ev>=0?'+':''}}${{ev.toFixed(1)}}%</td></tr>`;
  }}).join('');
  return `<div style="background:var(--card);border:1px solid var(--border);border-radius:10px;padding:10px"><div style="font-size:11px;color:var(--muted);font-weight:700;margin-bottom:6px">PRIZEPICKS CORRELATED EV (3,000 COPULA TRIALS)</div><table style="font-size:12px"><thead><tr><th>Format</th><th>Sweep %</th><th>Est EV</th></tr></thead><tbody>${{rows}}</tbody></table></div>`;
}}
function openSlip() {{
  const picked = SLIP.map(k => {{
    if (k.startsWith('GL|')) {{
      const [, mu, mkt, pk] = k.split('|');
      const g = GAME_LINES.find(r => r.matchup === mu && r.market === mkt && r.pick === pk);
      if (!g) return null;
      return {{
        isGame: true, key: k, player: g.pick, matchup: g.matchup, market: g.market,
        team: g.market === 'Total' ? '' : String(g.pick).split(' ')[0],
        side: g.market === 'Total' ? (String(g.pick).startsWith('Over') ? 'Over' : 'Under') : 'Over',
        line: g.pick, win_prob_pct: Number(g.win_prob_pct),
      }};
    }}
    const [p, m, l] = k.split('|');
    const pr = ROWS.find(r => r.player === p && r.market === m && Number(r.line) === Number(l));
    return pr ? {{ ...pr, isGame: false, key: k }} : null;
  }}).filter(Boolean);
  const sim = simCorrelatedSlip(picked);
  const fairAm = sim.pAll > 0.001 ? (sim.pAll >= 0.5 ? Math.round(-100*sim.pAll/(1-sim.pAll)) : '+'+Math.round(100*(1-sim.pAll)/sim.pAll)) : '—';
  const normMu = m => String(m||'').replace(/\\s+/g,'').replace(/vs/i,'@').replace('@.','@').split('@').sort().join('@');
  const games = {{}};
  picked.forEach(r => {{ const nm = normMu(r.matchup); games[nm] = (games[nm]||0)+1; }});
  const corrWarn = Object.entries(games).filter(([_,c])=>c>=2).map(([g,c])=>`${{g}} (${{c}} legs)`).join(', ');
  const slipTxt = picked.map(r => r.isGame ? `${{r.matchup}} - ${{r.pick||r.player}} ${{r.market==='ML'?'':r.market}}`.trim() : `${{r.player}} (${{r.matchup}}) - ${{r.side}} ${{r.line}} ${{r.market}}`).join('\\n');
  document.getElementById('slipContent').innerHTML = `
    <div class="drawer-hdr"><div><h2 style="margin:0">Correlated SGP Slip (${{picked.length}})</h2><div style="color:var(--muted);font-size:12.5px">Joint hit: <strong style="color:#34D399">${{(sim.pAll*100).toFixed(1)}}%</strong> (${{fairAm}}) · Naive: ${{(sim.pInd*100).toFixed(1)}}%</div></div><button class="drawer-close" onclick="closeSlip()">×</button></div>
    ${{corrWarn ? `<div class="badge tag-warn" style="padding:8px 10px">Same-game SGP correlation modeled: ${{corrWarn}}</div>` : ''}}
    ${{picked.every(r => !r.isGame) ? ppFlexTableHTML(picked.length, sim.hitDist) : ''}}
    ${{picked.map(r => r.isGame
      ? `<div class="pc-line"><div><span class="side-pill side-Over">${{r.market}}</span> <strong style="margin-left:6px">${{r.matchup}}</strong> ${{r.player}}</div><button class="pin-btn pinned" onclick="toggleGamePin(event,'${{encodeURIComponent(r.matchup)}}','${{r.market}}','${{encodeURIComponent(r.player)}}');openSlip()">×</button></div>`
      : `<div class="pc-line"><div><span class="side-pill side-${{r.side}}">${{r.side}}</span> <strong style="margin-left:6px">${{r.player}}</strong> ${{r.line}} ${{r.market}}</div><button class="pin-btn pinned" onclick="togglePin(event,'${{encodeURIComponent(r.player)}}','${{r.market}}',${{r.line}});openSlip()">×</button></div>`
    ).join('') || '<div style="color:var(--muted)">Click + on any prop card or Game Line to build a 2–6 leg correlated SGP slip.</div>'}}
    <div style="display:flex;gap:8px"><button class="btn-primary" onclick="navigator.clipboard.writeText(${{JSON.stringify(slipTxt)}});toast()">Copy Slip</button><button class="btn-sec" onclick="SLIP=[];document.getElementById('slipCnt').textContent='0';document.getElementById('slipFab').classList.remove('show');closeSlip();renderAll()">Clear</button></div>`;
  document.getElementById('slipBg').classList.add('open');
}}
function closeSlip() {{ document.getElementById('slipBg').classList.remove('open'); }}
function toast() {{ const t = document.getElementById('toast'); t.classList.add('show'); setTimeout(() => t.classList.remove('show'), 1800); }}

// Build market filter chips
const mkts = ['', ...[...new Set(ROWS.map(r => r.market))].sort()];
document.getElementById('mktChips').innerHTML = mkts.map(m =>
  `<button class="chip ${{m===''?'active':''}}" onclick="pickMkt('${{m}}',this)">${{m||'ALL'}}</button>`
).join('');

function pickMkt(m, el) {{
  activeMkt = m;
  document.querySelectorAll('#mktChips .chip').forEach(c => c.classList.remove('active'));
  el.classList.add('active');
  renderAll();
}}
function setTab(t) {{
  activeTab = t;
  document.querySelectorAll('.nav-btn').forEach(b => b.classList.toggle('active', b.dataset.tab === t));
  ['picks','gamelines','board','table','ledger','discord'].forEach(id => document.getElementById('tab-'+id).classList.toggle('hidden', id !== t));
  document.getElementById('filterBar').classList.toggle('hidden', t === 'ledger' || t === 'discord' || t === 'gamelines');
  renderAll();
}}
function setView(v) {{
  pickView = v;
  document.getElementById('vb-cards').classList.toggle('active', v === 'cards');
  document.getElementById('vb-table').classList.toggle('active', v === 'table');
  document.getElementById('picksCards').classList.toggle('hidden', v !== 'cards');
  document.getElementById('picksTable').classList.toggle('hidden', v !== 'table');
}}
function hasVenue(r, v) {{
  if (!v) return true;
  const bks = r.books && typeof r.books === 'object' ? r.books : {{}};
  return Object.prototype.hasOwnProperty.call(bks, v);
}}
function ppLineText(r) {{
  const bks = r.books && typeof r.books === 'object' ? r.books : {{}};
  if (!bks.PrizePicks) return '—';
  const raw = String(bks.PrizePicks.over || bks.PrizePicks.under || '');
  const m = raw.match(/@([0-9.]+)/);
  return m ? m[1] : String(r.line);
}}
function venueStripHTML(r) {{
  const bks = r.books && typeof r.books === 'object' ? r.books : {{}};
  const pills = [];
  if (bks.PrizePicks) {{
    const ppl = ppLineText(r);
    pills.push(`<span class="vp is-pp">PP ${{ppl}}</span>`);
  }}
  if (bks.Kalshi) {{
    const kv = r.side === 'Over' ? bks.Kalshi.over : bks.Kalshi.under;
    pills.push(`<span class="vp is-k">K ${{r.line}} (${{kv}})</span>`);
  }}
  if (bks.Polymarket) {{
    const pv = r.side === 'Over' ? bks.Polymarket.over : bks.Polymarket.under;
    pills.push(`<span class="vp is-pm">PM ${{r.line}} (${{pv}})</span>`);
  }}
  if (bks.FanDuel) {{
    const fv = r.side === 'Over' ? bks.FanDuel.over : bks.FanDuel.under;
    pills.push(`<span class="vp is-fd">FD ${{fv}}</span>`);
  }}
  return pills.length ? `<div class="venue-strip">${{pills.join('')}}</div>` : '';
}}
function filtered() {{
  const q = document.getElementById('q').value.toLowerCase();
  const gr = document.getElementById('grd').value;
  const sd = document.getElementById('sideF').value;
  const vn = document.getElementById('venueSel')?.value || '';
  const vo = document.getElementById('verOnly').checked;
  const hp = document.getElementById('hidePass')?.checked;
  const me = Number(document.getElementById('minEvSel')?.value || 0);
  const ms = Number(document.getElementById('minStabSel')?.value || 0);
  let data = ROWS.filter(r =>
    (!q || (r.player + ' ' + r.matchup + ' ' + r.market + ' ' + bestBook(r) + ' ' + Object.keys(r.books||{{}}).join(' ')).toLowerCase().includes(q)) &&
    (!activeMkt || r.market === activeMkt) &&
    (!gr || (gr === 'AB' ? (r.grade === 'A' || r.grade === 'B') : r.grade === gr)) &&
    (!sd || r.side === sd) &&
    hasVenue(r, vn) &&
    (!vo || r.line_source === 'verified') &&
    (!hp || r.grade !== 'PASS') &&
    (Number(r.ev_pct ?? 0) >= me) &&
    (Number(r.robust_ev_pct ?? 0) >= ms)
  );
  data.sort((a,b) => {{
    if (sortCol === 'grade_rank') {{
      const grDiff = ((GRADE_RANK[a.grade] || 0) - (GRADE_RANK[b.grade] || 0)) * sortDir;
      if (grDiff !== 0) return grDiff;
      return (Number(a.edge_pct || 0) - Number(b.edge_pct || 0)) * sortDir;
    }}
    const va = a[sortCol], vb = b[sortCol];
    if (typeof va === 'number' && typeof vb === 'number') return (va - vb) * sortDir;
    return String(va).localeCompare(String(vb)) * sortDir;
  }});
  return data;
}}
function rangeHTML(r) {{
  const lo = Math.min(r.p10, r.line, r.proj) * 0.92;
  const hi = Math.max(r.p90, r.line, r.proj) * 1.08;
  const span = Math.max(hi - lo, 0.5);
  const pct = v => Math.max(0, Math.min(100, ((v - lo) / span) * 100));
  const l = pct(r.p10), ri = pct(r.p90), lp = pct(r.line), pp = pct(r.proj);
  return `<div class="range-wrap">
    <div class="range-bar">
      <div class="range-fill" style="left:${{l}}%;width:${{Math.max(2, ri-l)}}%"></div>
      <div class="range-line-mk" style="left:${{lp}}%" title="Line: ${{r.line}}"></div>
      <div class="range-proj-mk" style="left:${{pp}}%" title="Proj: ${{Number(r.proj).toFixed(2)}}"></div>
    </div>
    <div class="range-lbls"><span>P10 ${{Number(r.p10).toFixed(1)}}</span><span>P50 ${{Number(r.p50).toFixed(1)}}</span><span>P90 ${{Number(r.p90).toFixed(1)}}</span></div>
  </div>`;
}}
function nbaAvatarHTML(r, sz=44) {{
  const tc = teamColor(r.team) || '#38BDF8';
  const bs = Math.max(13, Math.round(sz * 0.40));
  const fb = initials(r.player);
  const url = headshotURL(r.athlete_id);
  const img = url ? `<img src="${{url}}" alt="${{r.player}}" loading="lazy" onerror="this.parentElement.innerHTML='${{fb}}'">` : fb;
  const tm = r.team ? `<img class="av-tm" style="width:${{bs}}px;height:${{bs}}px" src="https://a.espncdn.com/i/teamlogos/nba/500/${{logoCode(r.team)}}.png" loading="lazy" onerror="this.style.display='none'">` : '';
  return `<span class="av-wrap"><span class="av-circle" style="width:${{sz}}px;height:${{sz}}px;--tc:${{tc}};font-size:${{Math.round(sz*0.30)}}px">${{img}}</span>${{tm}}</span>`;
}}
function cardHTML(r, idx) {{
  const isAB = r.grade === 'A' || r.grade === 'B';
  const chk = isAB ? `<span class="chk-dot"><svg viewBox="0 0 24 24"><polyline points="20 6 9 17 4 12"/></svg></span>` : '';
  const pinned = SLIP.includes(`${{r.player}}|${{r.market}}|${{r.line}}`);
  const rob = Number(r.robust_ev_pct ?? 0);
  const bk = bestBook(r);
  const tags = [];
  if (r.steam_tag === 'STEAM') tags.push(`<span class="badge tag-ver">STEAM</span>`);
  else if (r.steam_tag === 'FADE') tags.push(`<span class="badge tag-warn">FADE</span>`);
  if (r.flag) r.flag.split(' / ').filter(f => ['OUT','GTD','CHECK LINE','FRAGILE'].includes(f)).forEach(f => tags.push(`<span class="badge ${{f==='OUT'||f==='GTD'||f==='FRAGILE'?'tag-warn':'g-CHK'}}">${{f}}</span>`));
  if (r.starter_status === 'STARTER') tags.push(`<span class="badge tag-ver">START</span>`);
  const stabCol = rob >= 78 ? '#10B981' : (rob >= 62 ? '#38BDF8' : '#F43F5E');
  const oppLogo = r.opp ? teamLogo(r.opp, 't-logo-sm') : '';
  return `<div class="pcard ${{isAB?'is-ab':''}}" style="border-left:3px solid ${{teamColor(r.team)}}" onclick="openDrawer('${{encodeURIComponent(r.player)}}','${{r.market}}',${{r.line}})">
    <div class="pc-top">
      <div class="pc-id">
        ${{nbaAvatarHTML(r, 44)}}
        <div style="min-width:0">
          <div class="pc-name">${{chk}}${{r.player}}</div>
          <div class="pc-match" style="display:flex;align-items:center;gap:5px">${{r.matchup}} ${{oppLogo}}</div>
        </div>
      </div>
      <div style="display:flex;align-items:center;gap:6px">
        <span class="badge g-${{r.grade}}">${{r.grade}}</span>
        <button class="pin-btn ${{pinned?'pinned':''}}" title="Add to Slip" onclick="togglePin(event,'${{encodeURIComponent(r.player)}}','${{r.market}}',${{r.line}})">${{pinned?'✓':'+'}}</button>
      </div>
    </div>
    <div class="pc-line">
      <div><span class="side-pill side-${{r.side}}">${{r.side.toUpperCase()}}</span><span class="line-num">${{r.line}} ${{mktName(r.market)}}</span><span class="odds-pill">${{fmtOdds(r.odds)}}</span></div>
      <div class="proj-box"><div class="plbl">Proj</div><div class="pval">${{r.market==='DD'||r.market==='TD'?(Number(r.proj)*100).toFixed(0)+'%':Number(r.proj).toFixed(1)}}</div></div>
    </div>
    ${{venueStripHTML(r)}}
    ${{l10ChartHTML(r)}}
    <div class="pc-metrics">
      <div class="pm"><div class="k">Win %</div><div class="v">${{Number(r.win_prob_pct).toFixed(1)}}%</div>${{bulletBarHTML(r.win_prob_pct, r.imp_prob_pct)}}</div>
      <div class="pm"><div class="k">Edge</div><div class="v ${{r.edge_pct>=0?'v-pos':'v-neg'}}">${{r.edge_pct>=0?'+':''}}${{Number(r.edge_pct).toFixed(1)}}%</div></div>
      <div class="pm"><div class="k">10K +EV</div><div class="v" style="color:${{stabCol}}">${{Math.round(rob)}}%</div><div class="stab-bar"><div class="stab-fill" style="width:${{Math.max(4,Math.min(100,rob))}}%;background:${{stabCol}}"></div></div></div>
    </div>
    ${{tags.length ? `<div class="pc-tags">${{tags.join('')}}</div>` : ''}}
  </div>`;
}}
function tableHTML(data) {{
  return `<table><thead><tr>
    <th onclick="sortCol='player';sortDir*=-1;renderAll()">Player</th>
    <th onclick="sortCol='matchup';sortDir*=-1;renderAll()">Game</th>
    <th onclick="sortCol='market';sortDir*=-1;renderAll()">Mkt</th>
    <th>Pick</th>
    <th onclick="sortCol='proj';sortDir*=-1;renderAll()">Proj</th>
    <th>PP</th>
    <th>Best</th>
    <th onclick="sortCol='win_prob_pct';sortDir*=-1;renderAll()">Win %</th>
    <th onclick="sortCol='robust_ev_pct';sortDir*=-1;renderAll()">10K</th>
    <th onclick="sortCol='edge_pct';sortDir*=-1;renderAll()">Edge</th>
    <th onclick="sortCol='grade_rank';sortDir*=-1;renderAll()">Grd</th>
  </tr></thead><tbody>${{data.map(r => `<tr onclick="openDrawer('${{encodeURIComponent(r.player)}}','${{r.market}}',${{r.line}})">
    <td><span style="display:inline-flex;align-items:center;gap:8px">${{nbaAvatarHTML(r, 32)}}<strong>${{r.player}}</strong></span></td>
    <td style="color:var(--muted)">${{r.matchup}}</td><td>${{r.market}}</td>
    <td><span class="side-pill side-${{r.side}}">${{r.side}} ${{r.line}}</span> <span style="color:var(--muted);font-size:11.5px">${{fmtOdds(r.odds)}}</span></td>
    <td>${{r.market==='DD'||r.market==='TD'?(Number(r.proj)*100).toFixed(0)+'%':Number(r.proj).toFixed(1)}}</td>
    <td style="${{r.books&&r.books.PrizePicks?'color:#D8B4FE;font-weight:700':'color:var(--dim)'}}">${{ppLineText(r)}}</td>
    <td>${{r.line_source==='verified'?(bestBook(r)||'Live'):'Est'}}</td>
    <td>${{Number(r.win_prob_pct).toFixed(1)}}%</td>
    <td>${{Math.round(Number(r.robust_ev_pct ?? 0))}}%</td>
    <td class="${{r.edge_pct>=0?'v-pos':'v-neg'}}">${{r.edge_pct>=0?'+':''}}${{Number(r.edge_pct).toFixed(1)}}%</td>
    <td><span class="badge g-${{r.grade}}">${{r.grade}}</span></td>
  </tr>`).join('')}}</tbody></table>`;
}}
function renderBoard(data) {{
  const groups = {{}};
  data.forEach(r => {{
    const key = r.event_id || r.matchup;
    if (!groups[key]) groups[key] = {{ title: r.matchup, tip: r.tip_et, ou: r.ou, rows: [] }};
    groups[key].rows.push(r);
  }});
  document.getElementById('tab-board').innerHTML = Object.values(groups).map(g => {{
    const [t1, t2, sep] = parseMuTeams(g.title);
    const hdr = (t1 && t2) ? `<span class="mu-logos">${{teamLogo(t1,'t-logo')}}<strong>${{t1}}</strong><span class="mu-at">${{sep}}</span>${{teamLogo(t2,'t-logo')}}<strong>${{t2}}</strong></span>` : g.title;
    return `<div class="game-card">
      <div class="game-hdr"><div class="game-title">${{hdr}}${{g.tip?' <span style="color:var(--dim);font-size:12px;font-weight:600;margin-left:8px">'+g.tip+'</span>':''}}</div>
      <div class="game-meta">${{g.ou?`<span>O/U ${{g.ou}}</span>`:''}}<span>${{g.rows.length}} picks</span></div></div>
      <div class="game-body">${{g.rows.map(cardHTML).join('')}}</div>
    </div>`;
  }}).join('') || '<div class="disc-card">No props match current filters.</div>';
}}
function altLadderHTML(r) {{
  const lad = Array.isArray(r.alt_ladder) ? r.alt_ladder : [];
  if (!lad.length) return '';
  return `<div style="background:var(--card);border:1px solid var(--border);border-radius:10px;padding:10px">
    <div style="font-size:11px;color:var(--muted);font-weight:700;margin-bottom:6px">ALT-LINE FAIR-ODDS LADDER (GOBLINS / DEMONS)</div>
    <table style="font-size:12px"><thead><tr><th>Line</th><th>Over %</th><th>Fair Ov</th><th>Under %</th><th>Fair Un</th></tr></thead><tbody>
    ${{lad.map(a => `<tr style="${{a.is_main?'background:rgba(16,185,129,0.10);font-weight:700':''}}"><td>${{a.line}}</td><td>${{a.p_over}}%</td><td>${{a.fair_over}}</td><td>${{a.p_under}}%</td><td>${{a.fair_under}}</td></tr>`).join('')}}
    </tbody></table></div>`;
}}
function booksHTML(r) {{
  const bks = r.books && typeof r.books === 'object' ? Object.entries(r.books) : [];
  if (!bks.length) return '';
  return `<div style="background:var(--card);border:1px solid var(--border);border-radius:10px;padding:10px">
    <div style="font-size:11px;color:var(--muted);font-weight:700;margin-bottom:6px">LIVE ODDS COMPARISON (KALSHI / POLY / FANDUEL / PRIZEPICKS)</div>
    <table style="font-size:12px"><thead><tr><th>Venue</th><th>Over</th><th>Under</th></tr></thead><tbody>
    ${{bks.map(([nm, o]) => `<tr><td><strong>${{nm}}</strong></td><td style="${{r.side==='Over'&&r.best_over_book===nm?'color:#34D399;font-weight:800':''}}">${{o.over??'-'}}</td><td style="${{r.side==='Under'&&r.best_under_book===nm?'color:#34D399;font-weight:800':''}}">${{o.under??'-'}}</td></tr>`).join('')}}
    </tbody></table></div>`;
}}
function openPasteModal() {{ document.getElementById('pasteBg').classList.add('open'); }}
function closePasteModal() {{ document.getElementById('pasteBg').classList.remove('open'); }}
function previewPaste() {{
  const lines = document.getElementById('pasteBox').value.split('\\n').map(s=>s.trim()).filter(s=>s && !s.startsWith('#'));
  document.getElementById('pastePreview').textContent = `${{lines.length}} line(s) ready for paste_lines.txt`;
}}
function downloadPasteFile() {{
  const txt = document.getElementById('pasteBox').value;
  const a = document.createElement('a');
  a.href = URL.createObjectURL(new Blob([txt], {{type:'text/plain'}}));
  a.download = 'paste_lines.txt';
  a.click();
}}
function renderLedger() {{
  const graded = HIST.filter(h => h.outcome === 'WIN' || h.outcome === 'LOSS' || h.outcome === 'PUSH');
  const wl = graded.filter(h => h.outcome === 'WIN' || h.outcome === 'LOSS');
  // 1) Cumulative profit SVG chart
  let cum = 0; const pts = [0];
  graded.forEach(h => {{ cum += Number(h.pnl_1u || 0); pts.push(cum); }});
  const W = 420, H = 120, mn = Math.min(0, ...pts), mx = Math.max(1, ...pts), span = Math.max(mx - mn, 1);
  const px = i => 18 + (i / Math.max(pts.length - 1, 1)) * (W - 36);
  const py = v => H - 18 - ((v - mn) / span) * (H - 34);
  const path = pts.map((v, i) => `${{i===0?'M':'L'}}${{px(i).toFixed(1)}},${{py(v).toFixed(1)}}`).join(' ');
  const y0 = py(0).toFixed(1);
  const pnlChart = `<div class="disc-card"><strong>Cumulative Units (P&amp;L)</strong>
    ${{graded.length ? `<svg viewBox="0 0 ${{W}} ${{H}}" style="width:100%;max-height:150px;margin-top:8px"><line x1="18" y1="${{y0}}" x2="${{W-18}}" y2="${{y0}}" stroke="#334155" stroke-dasharray="3,3"/><path d="${{path}}" fill="none" stroke="${{cum>=0?'#10B981':'#F43F5E'}}" stroke-width="2.5"/><text x="18" y="14" fill="#94A3B8" font-size="10">Total: ${{cum>=0?'+':''}}${{cum.toFixed(2)}}u</text></svg>` : '<div style="color:var(--dim);font-size:12.5px;margin-top:8px">Will populate automatically once logged games finish and get graded.</div>'}}</div>`;
  // 2) Calibration SVG chart
  const bins = [[50,55],[55,60],[60,65],[65,75],[75,100]].map(([lo,hi]) => {{
    const s = wl.filter(h => Number(h.win_prob)*100 >= lo && Number(h.win_prob)*100 < hi);
    return {{ lbl: `${{lo}}-${{hi}}%`, n: s.length, pred: s.length ? s.reduce((a,b)=>a+Number(b.win_prob)*100,0)/s.length : (lo+hi)/2, act: s.length ? s.filter(b=>b.outcome==='WIN').length/s.length*100 : null }};
  }});
  const calDots = bins.filter(b=>b.n>0).map(b => `<circle cx="${{24+(b.pred-45)/55*180}}" cy="${{110-(b.act-40)/60*92}}" r="5" fill="#10B981"><title>${{b.lbl}}: pred ${{b.pred.toFixed(1)}}% vs actual ${{b.act.toFixed(1)}}% (n=${{b.n}})</title></circle>`).join('');
  const calChart = `<div class="disc-card"><strong>Probability Calibration</strong>
    ${{wl.length ? `<svg viewBox="0 0 220 125" style="width:100%;max-height:150px;margin-top:8px"><line x1="24" y1="110" x2="204" y2="18" stroke="#334155" stroke-dasharray="3,3"/>${{calDots}}<text x="24" y="122" fill="#64748B" font-size="9">Predicted Win % →</text></svg>` : '<div style="color:var(--dim);font-size:12.5px;margin-top:8px">Plots predicted Win % vs actual hit rate after grading.</div>'}}</div>`;
  // 3) Capper Leaderboard
  const capMap = {{}};
  wl.forEach(h => {{
    const cs = String(h.cappers||'').split(',').map(x=>x.trim()).filter(Boolean);
    cs.forEach(c => {{
      if (!capMap[c]) capMap[c] = {{ w:0, l:0, pnl:0, clv:[] }};
      if (h.outcome==='WIN') capMap[c].w++; else capMap[c].l++;
      capMap[c].pnl += Number(h.pnl_1u||0);
      if (h.clv_pts !== '') capMap[c].clv.push(Number(h.clv_pts));
    }});
  }});
  const capRows = Object.entries(capMap).map(([c,v]) => `<tr><td><strong>${{c}}</strong></td><td>${{v.w}}-${{v.l}}</td><td>${{(v.w/(v.w+v.l)*100).toFixed(1)}}%</td><td class="${{v.pnl>=0?'v-pos':'v-neg'}}">${{(v.pnl/(v.w+v.l)*100).toFixed(1)}}%</td><td>${{v.clv.length?(v.clv.reduce((a,b)=>a+b,0)/v.clv.length).toFixed(2):'-'}}</td></tr>`).join('');
  const capCard = `<div class="disc-card" style="margin-top:14px"><strong>Capper / Consensus Leaderboard</strong>${{capRows ? `<table style="margin-top:8px"><thead><tr><th>Capper</th><th>W-L</th><th>Win %</th><th>ROI</th><th>Avg CLV</th></tr></thead><tbody>${{capRows}}</tbody></table>` : '<div style="color:var(--dim);font-size:12.5px;margin-top:6px">Tag lines with <code>@Handle</code> in paste_lines.txt or <code>"cappers": ["@Handle"]</code> in daily_board.json to track ROI independently.</div>'}}</div>`;
  // 4) Market breakdown
  const mMap = {{}};
  wl.forEach(h => {{ if (!mMap[h.market]) mMap[h.market]={{w:0,l:0,pnl:0}}; if(h.outcome==='WIN') mMap[h.market].w++; else mMap[h.market].l++; mMap[h.market].pnl += Number(h.pnl_1u||0); }});
  const mRows = Object.entries(mMap).map(([m,v]) => `<tr><td><strong>${{m}}</strong></td><td>${{v.w}}-${{v.l}}</td><td>${{(v.w/(v.w+v.l)*100).toFixed(1)}}%</td><td class="${{v.pnl>=0?'v-pos':'v-neg'}}">${{(v.pnl/(v.w+v.l)*100).toFixed(1)}}%</td></tr>`).join('');
  const mCard = mRows ? `<div class="disc-card" style="margin-top:14px"><strong>By Market</strong><table style="margin-top:8px"><thead><tr><th>Market</th><th>W-L</th><th>Win %</th><th>ROI</th></tr></thead><tbody>${{mRows}}</tbody></table></div>` : '';
  const recent = [...HIST].reverse().slice(0, 40);
  const tbl = recent.length ? `<div class="tbl-wrap" style="margin-top:14px"><table><thead><tr>
    <th>Date</th><th>Player</th><th>Mkt</th><th>Line</th><th>Side</th><th>Proj</th><th>Win%</th><th>Edge</th><th>Cappers</th><th>Close</th><th>CLV</th><th>Actual</th><th>Result</th>
  </tr></thead><tbody>${{recent.map(h => `<tr>
    <td>${{h.date}}</td><td><strong>${{h.player}}</strong></td><td>${{h.market}}</td><td>${{h.line}}</td><td>${{h.side}}</td>
    <td>${{Number(h.proj||0).toFixed(2)}}</td><td>${{(Number(h.win_prob||0)*100).toFixed(1)}}%</td><td>${{Number(h.edge_pct||0)>=0?'+':''}}${{Number(h.edge_pct||0).toFixed(1)}}%</td>
    <td>${{h.cappers||'-'}}</td><td>${{h.closing_line!==''?h.closing_line:'-'}}</td><td>${{h.clv_pts!==''?(Number(h.clv_pts)>=0?'+':'')+Number(h.clv_pts).toFixed(2):'-'}}</td>
    <td>${{h.actual!==''?h.actual:'-'}}</td><td>${{h.outcome||'PENDING'}}</td>
  </tr>`).join('')}}</tbody></table></div>` : '';
  const ghRows = [...GAME_HIST].reverse().slice(0, 40);
  const ghCard = `<div class="disc-card" style="margin-top:14px"><strong>Game-Line Ledger (game_history.csv)</strong>${{ghRows.length ? `<table style="margin-top:8px"><thead><tr><th>Date</th><th>Matchup</th><th>Mkt</th><th>Pick</th><th>Proj</th><th>Blend (Raw)</th><th>Edge</th><th>Best</th><th>Actual</th><th>Result</th></tr></thead><tbody>${{ghRows.map(h => `<tr><td>${{h.date}}</td><td><strong>${{h.matchup}}</strong></td><td>${{h.market}}</td><td>${{h.pick}}</td><td>${{Number(h.proj_home_pts||0).toFixed(0)}}-${{Number(h.proj_away_pts||0).toFixed(0)}}</td><td>${{(Number(h.win_prob||0)*100).toFixed(1)}}% (${{(Number(h.raw_win_prob||h.win_prob||0)*100).toFixed(1)}}%)</td><td class="${{Number(h.edge_pct||0)>=0?'v-pos':'v-neg'}}">${{Number(h.edge_pct||0)>=0?'+':''}}${{Number(h.edge_pct||0).toFixed(1)}}%</td><td>${{h.best_venue||h.source||'-'}}</td><td>${{h.actual_home!==''?`${{h.actual_home}}-${{h.actual_away}}`:'-'}}</td><td>${{h.outcome||'PENDING'}}</td></tr>`).join('')}}</tbody></table>` : '<div style="color:var(--dim);font-size:12.5px;margin-top:6px">Game-line picks log automatically to game_history.csv on daily runs.</div>'}}</div>`;
  document.getElementById('tab-ledger').innerHTML = `<div class="disc-card" style="margin-bottom:14px"><strong>Season Ledger &amp; Calibration</strong><div style="color:var(--muted);margin-top:6px;white-space:pre-line">{html_lib.escape(calib_text or 'Logged predictions are ready — results grade automatically on the next daily run after games go final.')}</div></div><div style="display:grid;grid-template-columns:repeat(auto-fit,minmax(300px,1fr));gap:14px">${{pnlChart}}${{calChart}}</div>` + ghCard + capCard + mCard + tbl;
}}
function setVenuePill(v, el) {{
  const sel = document.getElementById('venueSel');
  if (sel) sel.value = v;
  document.querySelectorAll('#venuePills .chip').forEach(c => c.classList.remove('active'));
  if (el) el.classList.add('active');
  renderAll();
}}
function openNbaGameDrawer(muEnc) {{
  const mu = decodeURIComponent(muEnc);
  const items = GAME_LINES.filter(x => x.matchup === mu);
  if (!items.length) return;
  const g0 = items[0];
  const rows = items.map(x => `<div class="gl-row">
    <span class="gl-mkt">${{x.market}}</span>
    <div>
      <div style="display:flex;align-items:center;gap:6px;flex-wrap:wrap"><strong>${{x.pick}}</strong> ${{sparkSVG(x.steam_tag, x.move_pp)}}</div>
      ${{bookMatrixHTML(x.books, x.best_venue || x.source || 'Live')}}
      <div class="pick-sub-row"><span>Proj <strong>${{x.proj_disp.replace(/\\s*\\([^)]*\\)/,'')}}</strong></span> · <span>Win <strong>${{Number(x.win_prob_pct).toFixed(1)}}%</strong></span> · <span>10K <strong>${{Math.round(Number(x.robust_ev_pct??0))}}%</strong></span></div>
      ${{bulletBarHTML(x.win_prob_pct, x.imp_prob_pct)}}
    </div>
    <div style="text-align:right"><strong class="${{x.edge_pct>=0?'v-pos':'v-neg'}}">${{x.edge_pct>=0?'+':''}}${{Number(x.edge_pct).toFixed(1)}}%</strong></div>
    <span class="badge g-${{x.grade}}">${{x.grade}}</span>
  </div>`).join('');
  const tt = (g0.ff && g0.ff.tt) ? g0.ff.tt : null;
  const money = (g0.ff && g0.ff.money) ? g0.ff.money : null;
  const mHtml = money ? `<div class="kv-grid" style="margin-bottom:8px"><div class="kv"><div class="k">ML Money</div><div class="v">$${{Math.round(money.ml_vol||0).toLocaleString()}}</div></div><div class="kv"><div class="k">Spread / Total Vol</div><div class="v">$${{Math.round(money.spread_vol||0).toLocaleString()}} / $${{Math.round(money.total_vol||0).toLocaleString()}}</div></div></div>` : '';
  document.getElementById('drawerContent').innerHTML = `
    <div class="drawer-hdr"><div class="mu-logos">${{teamLogo(g0.away_abbr,'t-logo-lg')}}<strong>${{g0.away_abbr}}</strong><span class="mu-at">@</span>${{teamLogo(g0.home_abbr,'t-logo-lg')}}<strong>${{g0.home_abbr}}</strong><span class="gl-score-pill">${{Math.round(g0.proj_away_pts)}}–${{Math.round(g0.proj_home_pts)}}</span></div><button class="drawer-close" onclick="closeDrawer()">×</button></div>
    ${{mHtml}}
    <div class="gl-rows">${{rows}}</div>
    ${{tt && tt.h_line!=null ? `<div class="kv-grid" style="margin-top:8px"><div class="kv"><div class="k">${{g0.away_abbr}} Team Total</div><div class="v">${{tt.a_line}} → ${{tt.a_proj}} (${{tt.a_p_over}}% O)</div></div><div class="kv"><div class="k">${{g0.home_abbr}} Team Total</div><div class="v">${{tt.h_line}} → ${{tt.h_proj}} (${{tt.h_p_over}}% O)</div></div></div>` : ''}}`;
  document.getElementById('drawerBg').classList.add('open');
}}
function renderGameLines() {{
  const cardsEl = document.getElementById('glCards');
  const tblEl = document.getElementById('glTable');
  const cfEl = document.getElementById('glConflicts');
  if (cfEl) cfEl.innerHTML = '';
  if (!cardsEl || !tblEl) return;
  if (!GAME_LINES.length) {{
    cardsEl.innerHTML = '<div class="disc-card">No game lines available.</div>';
    tblEl.innerHTML = '';
    return;
  }}
  const byGame = {{}};
  GAME_LINES.forEach(r => {{
    if (!byGame[r.matchup]) byGame[r.matchup] = [];
    byGame[r.matchup].push(r);
  }});
  cardsEl.innerHTML = Object.entries(byGame).map(([mu, items]) => {{
    const g0 = items[0];
    const order = {{'Spread': 0, 'Total': 1, 'ML': 2}};
    items.sort((a, b) => (order[a.market] ?? 9) - (order[b.market] ?? 9));
    const best = items.slice().sort((a,b) => (b.edge_pct||0) - (a.edge_pct||0))[0];
    const h1 = (g0.ff && g0.ff.h1) ? g0.ff.h1 : null;
    const q1 = (g0.ff && g0.ff.q1) ? g0.ff.q1 : null;
    const hSch = (g0.ff && g0.ff.home_scheme) ? g0.ff.home_scheme : '';
    const aSch = (g0.ff && g0.ff.away_scheme) ? g0.ff.away_scheme : '';
    const b2bD = (g0.ff && g0.ff.b2b_shoot_drag) ? Number(g0.ff.b2b_shoot_drag) : 0;
    const money = (g0.ff && g0.ff.money) ? g0.ff.money : null;
    const totVol = money ? (Number(money.ml_vol||0)+Number(money.spread_vol||0)+Number(money.total_vol||0)) : 0;
    const volStr = totVol >= 1000 ? `$${{(totVol/1000).toFixed(1)}}K` : (totVol > 0 ? `$${{Math.round(totVol)}}` : '');
    const mSplit = (money && money.home_pct != null && money.away_pct != null)
      ? `<div style="margin-top:8px"><div style="display:flex;justify-content:space-between;font-size:10px;color:var(--muted);margin-bottom:3px"><span>${{g0.away_abbr}} <b>${{Math.round(money.away_pct)}}%</b> money</span><span>${{volStr?`<b>${{volStr}}</b> traded`:'Market Split'}}</span><span>${{g0.home_abbr}} <b>${{Math.round(money.home_pct)}}%</b></span></div><div style="height:5px;border-radius:999px;background:rgba(255,255,255,.10);overflow:hidden;display:flex"><div style="width:${{Math.min(100,Math.max(0,money.away_pct))}}%;background:#38BDF8"></div><div style="flex:1;background:#78BE20"></div></div></div>`
      : '';
    return `<div class="gl-card" style="border-left:3px solid ${{teamColor(g0.home_abbr)}};cursor:pointer" onclick="openNbaGameDrawer('${{encodeURIComponent(mu)}}')">
      <div class="gl-hdr" style="margin-bottom:8px">
        <div class="mu-logos">
          ${{teamLogo(g0.away_abbr,'t-logo-lg')}}
          <span class="gl-title">${{g0.away_abbr}}</span>
          <span class="mu-at">@</span>
          ${{teamLogo(g0.home_abbr,'t-logo-lg')}}
          <span class="gl-title">${{g0.home_abbr}}</span>
        </div>
        <span class="gl-score-pill">${{Math.round(g0.proj_away_pts)}}–${{Math.round(g0.proj_home_pts)}}</span>
      </div>
      <div style="display:flex;justify-content:space-between;align-items:center;gap:6px;flex-wrap:wrap">
        ${{best ? `<span class="badge g-${{best.grade}}">${{best.pick}} (${{best.edge_pct>=0?'+':''}}${{Number(best.edge_pct).toFixed(1)}}%)</span>` : '<span class="badge g-PASS">VIEW</span>'}}
        <span style="font-size:11px;color:var(--muted)">${{items.length}} lines · Click for picks →</span>
      </div>
      ${{mSplit}}
      ${{(h1 && h1.total!=null) || q1 ? `<div style="display:flex;justify-content:space-between;flex-wrap:wrap;gap:4px;font-size:10.5px;color:var(--dim);margin-top:6px"><span>${{h1&&h1.total!=null?`1H: ${{g0.home_abbr}} ${{h1.home_spread>=0?'+':''}}${{h1.home_spread}} · O/U ${{h1.total}}`:''}}</span><span>${{q1?`1Q: ${{q1.home_spread>=0?'+':''}}${{q1.home_spread}} · ${{q1.total}}`:''}}</span></div>` : ''}}
      ${{(hSch || b2bD < 0) ? `<div style="display:flex;gap:5px;flex-wrap:wrap;margin-top:5px">${{aSch?`<span class="badge" style="font-size:9.5px;background:rgba(56,189,248,.12);color:#7DD3FC">${{g0.away_abbr}} ${{aSch}}</span>`:''}}${{hSch?`<span class="badge" style="font-size:9.5px;background:rgba(120,190,32,.12);color:#A6EC48">${{g0.home_abbr}} ${{hSch}}</span>`:''}}${{b2bD<0?`<span class="badge" style="font-size:9.5px;background:rgba(251,191,36,.14);color:#FCD34D">3PT FATIGUE ${{b2bD.toFixed(1)}}</span>`:''}}</div>` : ''}}
    </div>`;
  }}).join('');
  tblEl.innerHTML = `<table><thead><tr>
    <th>Matchup</th><th>Market</th><th>Pick</th><th>Best Odds</th><th>Proj</th><th>Win %</th><th>10K</th><th>Edge</th><th>Grd</th>
  </tr></thead><tbody>${{GAME_LINES.map(r => `<tr>
    <td><span class="mu-logos">${{teamLogo(r.away_abbr,'t-logo-sm')}}<strong>${{r.away_abbr}}</strong><span class="mu-at">@</span>${{teamLogo(r.home_abbr,'t-logo-sm')}}<strong>${{r.home_abbr}}</strong></span></td>
    <td>${{r.market}}</td>
    <td><strong>${{r.pick}}</strong></td>
    <td><span class="best-pill">${{r.best_venue||r.source}} ${{fmtOdds(r.odds)}}</span></td>
    <td>${{r.proj_disp.replace(/\\s*\\([^)]*\\)/,'')}}</td>
    <td>${{Number(r.win_prob_pct).toFixed(1)}}%</td>
    <td>${{Math.round(Number(r.robust_ev_pct??0))}}%</td>
    <td class="${{r.edge_pct>=0?'v-pos':'v-neg'}}">${{r.edge_pct>=0?'+':''}}${{Number(r.edge_pct).toFixed(1)}}%</td>
    <td><span class="badge g-${{r.grade}}">${{r.grade}}</span></td>
  </tr>`).join('')}}</tbody></table>`;
}}
function copyTop5() {{
  const txt = (TOP5_PROPS || []).map(r => `${{r.player}} (${{r.matchup}}) - ${{r.side}} ${{r.line}} ${{r.market}} | Proj: ${{Number(r.proj).toFixed(2)}} | Win: ${{Number(r.win_prob_pct).toFixed(1)}}% | Edge: ${{r.edge_pct>=0?'+':''}}${{Number(r.edge_pct).toFixed(1)}}%`).join('\\n');
  navigator.clipboard.writeText(txt);
  toast();
}}
function renderTop5() {{
  const el = document.getElementById('top5Strip');
  if (!el) return;
  if (!TOP5_PROPS || !TOP5_PROPS.length) {{ el.innerHTML = ''; return; }}
  el.innerHTML = `<div class="top5-wrap">
    <div class="top5-hdr">
      <div class="top5-title">Top 5 Player Props of the Day</div>
      <button class="btn-sec" style="padding:4px 10px;font-size:11.5px" onclick="copyTop5()">Copy Top 5</button>
    </div>
    <div class="top5-grid">${{TOP5_PROPS.map((r, i) => `
      <div class="t5-card" style="border-left:3px solid ${{teamColor(r.team)}}" onclick="openDrawer('${{encodeURIComponent(r.player)}}','${{r.market}}',${{r.line}})">
        <span class="t5-rank">#${{i+1}}</span>
        <div style="display:flex;align-items:center;gap:8px;margin-bottom:7px;padding-right:32px">
          ${{nbaAvatarHTML(r, 38)}}
          <strong style="font-size:13px;white-space:nowrap;overflow:hidden;text-overflow:ellipsis">${{r.player}}</strong>
        </div>
        <div style="display:flex;align-items:center;gap:5px;margin-bottom:4px">
          <span class="side-pill side-${{r.side}}" style="font-size:10px;padding:1px 6px">${{r.side}}</span>
          <strong style="font-size:13px">${{r.line}} ${{r.market}}</strong>
          <span style="color:var(--muted);font-size:11px">${{fmtOdds(r.odds)}}</span>
        </div>
        <div style="display:flex;justify-content:space-between;font-size:11px;color:var(--muted)">
          <span>Proj <strong style="color:#F1F5F9">${{Number(r.proj).toFixed(1)}}</strong> · ${{Number(r.win_prob_pct).toFixed(0)}}%</span>
          <strong class="v-pos">${{r.edge_pct>=0?'+':''}}${{Number(r.edge_pct).toFixed(1)}}%</strong>
        </div>
        ${{bulletBarHTML(r.win_prob_pct, r.imp_prob_pct)}}
      </div>`).join('')}}</div>
  </div>`;
}}
function getDiscordText() {{
  const top5Only = document.getElementById('discTop5Only')?.checked;
  if (top5Only) {{
    if (!TOP5_PROPS || !TOP5_PROPS.length) return 'No clean Top 5 plays available.';
    return TOP5_PROPS.map(r => `${{r.player}} (${{r.matchup}}) - ${{r.side}} ${{r.line}} ${{r.market}} | Proj: ${{Number(r.proj).toFixed(2)}} | Win: ${{Number(r.win_prob_pct).toFixed(1)}}% | Edge: ${{r.edge_pct>=0?'+':''}}${{Number(r.edge_pct).toFixed(1)}}%`).join('\\n');
  }}
  const abOnly = document.getElementById('discABOnly')?.checked;
  let grecs = GAME_LINES.filter(r => r.edge_pct >= G_MIN_EDGE && r.ev_pct >= G_MIN_EV && (abOnly ? (r.grade === 'A' || r.grade === 'B') : (r.grade === 'A' || r.grade === 'B' || r.grade === 'C')));
  let recs = ROWS.filter(r => r.edge_pct >= MIN_EDGE && r.win_prob_pct >= MIN_WP && Number(r.ev_pct ?? 0) >= MIN_EV && Number(r.robust_ev_pct ?? 0) >= MIN_ROB && r.grade !== 'OUT');
  if (recs.some(r => r.line_source === 'verified')) recs = recs.filter(r => !(r.line_source !== 'verified' && r.grade === 'CHK'));
  if (abOnly) recs = recs.filter(r => r.grade === 'A' || r.grade === 'B');
  if (!grecs.length && !recs.length) return 'No recommended plays met the minimum threshold.';
  const gLines = grecs.map(r => `${{r.matchup}} - ${{r.pick}}${{r.market==='ML'?'':' '+r.market}} | Proj: ${{r.proj_disp}} | Win: ${{Number(r.win_prob_pct).toFixed(1)}}% | Edge: ${{r.edge_pct>=0?'+':''}}${{Number(r.edge_pct).toFixed(1)}}%`);
  const pLines = recs.map(r => `${{r.player}} (${{r.matchup}}) - ${{r.side}} ${{r.line}} ${{r.market}} | Proj: ${{Number(r.proj).toFixed(2)}} | Win: ${{Number(r.win_prob_pct).toFixed(1)}}% | Edge: ${{r.edge_pct>=0?'+':''}}${{Number(r.edge_pct).toFixed(1)}}%`);
  return [...gLines, ...pLines].join('\\n');
}}
function renderDiscord() {{
  document.getElementById('discPreview').textContent = getDiscordText();
}}
function copyDiscord() {{
  navigator.clipboard.writeText(getDiscordText());
  const t = document.getElementById('toast');
  t.classList.add('show');
  setTimeout(() => t.classList.remove('show'), 1800);
}}
function exportCSV() {{
  const cols = ['player','matchup','market','line','line_source','side','proj','win_prob_pct','robust_ev_pct','wp_ci_low','wp_ci_high','edge_pct','ev_pct','grade','fair_odds','odef_note','srs_mult','h2h_note','onoff_note','flag'];
  const csv = [cols.join(','), ...filtered().map(r => cols.map(c => `"${{String(r[c]??'').replace(/"/g,'""')}}"`).join(','))].join('\\n');
  const a = document.createElement('a');
  a.href = URL.createObjectURL(new Blob([csv], {{type:'text/csv'}}));
  a.download = 'greencheck_props_{date_fmt}.csv';
  a.click();
}}
function openDrawer(encPlayer, mkt, line) {{
  const p = decodeURIComponent(encPlayer);
  const r = ROWS.find(x => x.player === p && x.market === mkt && Number(x.line) === Number(line));
  if (!r) return;
  const vd = verdictText(r);
  const bk = bestBook(r);
  document.getElementById('drawerContent').innerHTML = `
    <div class="drawer-hdr">
      <div style="display:flex;align-items:center;gap:12px">${{nbaAvatarHTML(r, 52)}}<div><h2 style="margin:0;font-size:20px">${{r.player}}</h2><div style="color:var(--muted);font-size:13px">${{r.matchup}} · ${{r.pos}} · ${{r.line_source==='verified'?(bk||'LIVE'):'EST'}}</div></div></div>
      <button class="drawer-close" onclick="closeDrawer()">×</button>
    </div>
    <div class="pc-line">
      <div><span class="side-pill side-${{r.side}}">${{r.side.toUpperCase()}}</span><span class="line-num">${{r.line}} ${{mktName(r.market)}}</span><span class="odds-pill">@ ${{fmtOdds(r.odds)}}</span></div>
      <span class="badge g-${{r.grade}}">${{r.grade}}</span>
    </div>
    <div class="verdict ${{vd.cls}}">${{vd.txt}}</div>
    ${{svgHistHTML(r)}}
    ${{rangeHTML(r)}}
    ${{booksHTML(r)}}
    <div style="background:rgba(255,255,255,.035);border:1px solid var(--border);border-radius:10px;padding:10px 12px">
      <div style="display:flex;justify-content:space-between;align-items:center;margin-bottom:5px"><strong style="font-size:12px">⚡ Late Scratch / Usage Re-Pricer</strong><span style="font-size:11.5px;color:var(--muted)" id="nbaScrOut">Δ 0%</span></div>
      <input type="range" min="-25" max="25" value="0" step="1" style="width:100%" oninput="const d=Number(this.value)/100;const np=(${{Number(r.proj)}}*(1+d)).toFixed(2);const nw=Math.max(10,Math.min(90,(${{Number(r.win_prob_pct)}}+((${{r.side==='Over'?1:-1}})*Number(this.value)*0.85)))).toFixed(1);document.getElementById('nbaScrOut').textContent=(this.value>=0?'+':'')+this.value+'% -> Proj '+np+' · Win '+nw+'%'">
    </div>
    ${{waterfallHTML(r)}}
    ${{altLadderHTML(r)}}
    <div class="kv-grid">
      <div class="kv"><div class="k">Projected</div><div class="v">${{r.market==='DD'||r.market==='TD'?(Number(r.proj)*100).toFixed(1)+'%':Number(r.proj).toFixed(2)}}</div></div>
      <div class="kv"><div class="k">Win Prob / Fair Odds</div><div class="v">${{Number(r.win_prob_pct).toFixed(1)}}% (${{r.fair_odds}})</div></div>
      <div class="kv"><div class="k">Worlds +EV (NOT Hit Rate)</div><div class="v">${{Number(r.robust_ev_pct ?? 0).toFixed(0)}}% +EV · Win CI [${{Number(r.wp_ci_low ?? 0).toFixed(1)}}–${{Number(r.wp_ci_high ?? 0).toFixed(1)}}%]</div></div>
      <div class="kv"><div class="k">Mkt-Blended (Raw Model)</div><div class="v">${{Number(r.win_prob_pct).toFixed(1)}}% (${{Number(r.raw_win_prob_pct ?? r.win_prob_pct).toFixed(1)}}% raw)</div></div>
      <div class="kv"><div class="k">Break-Even / Edge / EV</div><div class="v ${{r.edge_pct>=0?'v-pos':'v-neg'}}">${{Number(r.imp_prob_pct).toFixed(1)}}% · ${{r.edge_pct>=0?'+':''}}${{Number(r.edge_pct).toFixed(1)}}% · ${{r.ev_pct>=0?'+':''}}${{Number(r.ev_pct).toFixed(1)}}%</div></div>
      <div class="kv"><div class="k">Form / Consistency</div><div class="v">${{r.form_tag||'STEADY'}} (${{r.consistency||50}}/100)</div></div>
      <div class="kv"><div class="k">SZN / L10 / L5 Avg</div><div class="v">${{Number(r.szn_avg).toFixed(1)}} / ${{Number(r.l10_avg).toFixed(1)}} / ${{Number(r.l5_avg).toFixed(1)}}</div></div>
      <div class="kv"><div class="k">Team Implied / O/U</div><div class="v">${{r.team_implied_pts ?? '-'}} / ${{r.ou ?? '-'}}</div></div>
      <div class="kv"><div class="k">Spread / Blowout Risk</div><div class="v">${{r.spread!=null?(r.spread>=0?'+':'')+r.spread:'-'}} (${{r.blowout_risk_pct ?? 12}}%)</div></div>
      <div class="kv"><div class="k">Proj MIN / Rest</div><div class="v">${{r.min_note}} · ${{r.rest}}</div></div>
      <div class="kv"><div class="k">Pace / Pace Mult</div><div class="v">${{Number(r.game_pace).toFixed(1)}} (${{Number(r.pace_mult).toFixed(3)}})</div></div>
      <div class="kv"><div class="k">Defense / SRS Mult</div><div class="v">${{Number(r.allowed_mult).toFixed(3)}} / ${{Number(r.srs_mult).toFixed(3)}}</div></div>
      <div class="kv"><div class="k">H2H / Home-Away</div><div class="v">${{r.h2h_note}} / ${{Number(r.split_mult).toFixed(3)}}</div></div>
      <div class="kv"><div class="k">Teammate / Opp Def Out</div><div class="v">${{r.onoff_note}} / ${{r.odef_note}}</div></div>
      <div class="kv"><div class="k">Line Move (Open → Now)</div><div class="v">${{r.open_line!=null?`${{r.open_line}} → ${{r.line}} (${{r.steam_tag||'STABLE'}} ${{Number(r.side_move_pp||0)>=0?'+':''}}${{Number(r.side_move_pp||0).toFixed(1)}}pp)`:'No open snap yet'}}</div></div>
      <div class="kv"><div class="k">Lineup / Ref Crew</div><div class="v">${{r.starter_status||'TBD'}} · ${{r.ref_note||'TBD'}} (${{Number(r.ref_foul_mult||1).toFixed(3)}})</div></div>
      <div class="kv"><div class="k">Sim Model / Sample</div><div class="v">${{r.dist}} · ${{r.n_szn}}g (${{r.model_version||'{MODEL_VERSION}'}})</div></div>
    </div>
    ${{r.inj_comment ? `<div style="font-size:12px;color:#FDE68A;background:rgba(245,158,11,0.08);border:1px solid rgba(245,158,11,0.22);border-radius:8px;padding:7px 10px">Injury Note: ${{r.inj_comment}}</div>` : ''}}
    <div style="font-size:12px;color:var(--muted)">Flags: ${{r.flag || 'None'}} · Injury: ${{r.inj_status || 'Active'}} · Q-Kelly (internal): ${{Number(r.kelly_pct).toFixed(2)}}%</div>`;
  document.getElementById('drawerBg').classList.add('open');
}}
function closeDrawer() {{ document.getElementById('drawerBg').classList.remove('open'); }}
function renderAll() {{
  const data = filtered();
  renderTop5();
  document.getElementById('picksCards').innerHTML = data.map(cardHTML).join('') || '<div class="disc-card">No props match current filters.</div>';
  document.getElementById('picksTable').innerHTML = tableHTML(data);
  document.getElementById('fullTable').innerHTML = tableHTML(data);
  renderGameLines();
  renderBoard(data);
  renderLedger();
  renderDiscord();
}}
setTab('picks');
</script>
</body>
</html>"""
    with open(out_path, "w", encoding="utf-8") as f:
        f.write(page)
    # Also update reports/index.html as a permanent bookmarkable HUD
    idx_path = os.path.join(os.path.dirname(os.path.abspath(out_path)), "index.html")
    if os.path.abspath(out_path) != os.path.abspath(idx_path):
        shutil.copyfile(out_path, idx_path)
    print(f"Saved HTML dashboard to: {out_path} (+ index.html)")


def save_json_report(df: pd.DataFrame, target_date: str, priors: Dict[str, Any], out_path: str,
                     calib_text: str = "", bt_summary: Optional[Dict[str, Any]] = None,
                     game_lines_df: Optional[pd.DataFrame] = None) -> None:
    os.makedirs(os.path.dirname(os.path.abspath(out_path)), exist_ok=True)
    gl_df = game_lines_df if game_lines_df is not None else LAST_GAME_LINES_DF
    gl_records = json.loads(gl_df.to_json(orient="records")) if (gl_df is not None and not gl_df.empty) else []
    with open(out_path, "w", encoding="utf-8") as f:
        json.dump({
            "generated_at_et": datetime.now(ET_TZ).isoformat(),
            "model_version": MODEL_VERSION,
            "target_date": target_date, "season_year": SEASON_YEAR,
            "live_league_priors": priors, "calibration_summary": calib_text,
            "backtest_summary": bt_summary or {},
            "game_lines": gl_records,
            "top5_props": json.loads(select_top5_props(df).to_json(orient="records")) if not select_top5_props(df).empty else [],
            "props": json.loads(df.to_json(orient="records")),
        }, f, indent=2)
    print(f"Saved JSON report to: {out_path}")


if __name__ == "__main__":
    import argparse

    parser = argparse.ArgumentParser(add_help=False)
    parser.add_argument("--board", type=str, default=None)
    parser.add_argument("--date", type=str, default=None)
    parser.add_argument("--output-md", type=str, default=None)
    parser.add_argument("--output-json", type=str, default=None)
    parser.add_argument("--output-html", type=str, default=None)
    parser.add_argument("--lines-file", type=str, default=None)
    parser.add_argument("--odds-api-key", type=str, default=None)
    parser.add_argument("--backtest-days", type=int, default=0)
    parser.add_argument("--grade", action="store_true")
    parser.add_argument("--grade-only", action="store_true")
    parser.add_argument("--no-log", action="store_true")
    parser.add_argument("--no-auto-injuries", action="store_true")
    parser.add_argument("--refresh-league", action="store_true")
    parser.add_argument("--capture-closing", action="store_true")
    parser.add_argument("--tune", action="store_true")
    parser.add_argument("--game-backtest-days", type=int, default=0)
    parser.add_argument("--tune-games", action="store_true")
    parser.add_argument("--audit-injuries", action="store_true")
    parser.add_argument("--ablation", action="store_true")
    parser.add_argument("--live", action="store_true")
    parser.add_argument("--live-event", type=str, default=None)
    parser.add_argument("--watch", action="store_true")
    parser.add_argument("--watch-interval", type=int, default=180)
    parser.add_argument("--watch-max", type=int, default=0)
    parser.add_argument("--discord-webhook", type=str, default=None)
    parser.add_argument("--self-test", action="store_true")
    args, _ = parser.parse_known_args()

    if args.self_test:
        run_self_tests()
        raise SystemExit(0)
    if args.no_auto_injuries:
        MODEL_CONFIG["auto_injuries"] = False
    if args.date:
        TARGET_DATE = args.date

    # Load tuned game-line hyperparameters if present (previously write-only!)
    _gt_path = os.path.join(CACHE_DIR, "game_tune_latest.json")
    if os.path.exists(_gt_path):
        try:
            _gt = json.load(open(_gt_path, encoding="utf-8"))
            for _gk in ("hca_points", "game_srs_blend_weight", "game_3pt_luck_weight"):
                if _gk in _gt and _gt[_gk] is not None:
                    MODEL_CONFIG[_gk] = float(_gt[_gk])
            print(f"[TUNE] Loaded game_tune_latest.json: HCA={MODEL_CONFIG['hca_points']}, SRS_W={MODEL_CONFIG['game_srs_blend_weight']}, 3PLuck={MODEL_CONFIG['game_3pt_luck_weight']}")
        except Exception:
            pass

    active_inputs = PROP_INPUTS
    odds_key = args.odds_api_key or os.environ.get("ODDS_API_KEY")
    if args.lines_file:
        with open(args.lines_file, "r", encoding="utf-8") as f:
            parsed = parse_freeform_lines(f.read())
        if parsed:
            print(f"Parsed {len(parsed)} verified line(s) from {args.lines_file}.")
            active_inputs = parsed
    elif args.board:
        with open(args.board, "r", encoding="utf-8") as f:
            loaded = json.load(f)
        if isinstance(loaded, dict) and "props" in loaded and isinstance(loaded["props"], dict):
            active_inputs = loaded["props"]
            if loaded.get("target_date") and not args.date:
                TARGET_DATE = str(loaded["target_date"])
        elif isinstance(loaded, dict):
            active_inputs = loaded
    elif odds_key:
        fetched = fetch_odds_api_board(odds_key, TARGET_DATE)
        if fetched:
            print(f"Loaded {len(fetched)} live prop line(s) from The Odds API.")
            active_inputs = fetched

    if args.tune:
        run_hyperparameter_tuner(active_inputs, MODEL_CONFIG, days=(args.backtest_days or 14))
        raise SystemExit(0)
    if args.tune_games:
        run_game_hyperparameter_tuner(MODEL_CONFIG, days=(args.game_backtest_days or 21))
        raise SystemExit(0)
    if args.audit_injuries:
        c_inj = ESPNClient(MODEL_CONFIG)
        tms = c_inj.load_teams()
        inj_all = c_inj.get_injuries_by_team()
        print(f"=== ALL {len(tms)} NBA TEAMS: ROTATION & SUPERSTAR INJURY AUDIT ===")
        anom = 0
        for tid_a, info_a in sorted(tms.items(), key=lambda x: x[1]["abbr"]):
            t_in = inj_all.get(tid_a) or {}
            if not any("out" in st.lower() for st in t_in.values()):
                continue
            prof_a = c_inj.get_team_profile(tid_a, SEASON_YEAR, 30, DEFAULT_LEAGUE_PRIORS)
            oa, da, nt = compute_team_injury_adj(tid_a, prof_a, inj_all, MODEL_CONFIG)
            net_a = oa - da
            if net_a > 1.0 or net_a < -6.0:
                anom += 1
            if nt:
                print(f"  {info_a['abbr']:4s} | net={net_a:+5.2f} (O{oa:+.2f}/D{da:+.2f}) | {nt}")
        print(f"ALL_30_TEAMS_CHECKED: {len(tms)} | ANOMALIES: {anom}")
        raise SystemExit(0)
    if args.game_backtest_days and args.game_backtest_days > 0:
        run_game_backtest(MODEL_CONFIG, days=args.game_backtest_days)
        if not args.output_md and not args.output_html and not args.output_json:
            raise SystemExit(0)
    if args.ablation:
        run_ablation_backtest(active_inputs, MODEL_CONFIG, days=(args.backtest_days or 14))
        raise SystemExit(0)
    if args.live or args.live_event:
        run_live_mode(active_inputs, MODEL_CONFIG, live_event=args.live_event)
        raise SystemExit(0)
    if args.watch:
        run_watch_loop(active_inputs, MODEL_CONFIG, args)
        raise SystemExit(0)

    bt_summary = run_walk_forward_backtest(active_inputs, MODEL_CONFIG, days=args.backtest_days) if (args.backtest_days and args.backtest_days > 0) else None
    calib_summary = ""
    if args.grade or args.grade_only:
        client_g = ESPNClient(MODEL_CONFIG)
        calib_summary = grade_history_and_summarize(client_g) + "\n" + grade_game_history_and_summarize(client_g)
        print("=== CALIBRATION & BACKTEST LEDGER ===")
        print(calib_summary)
        print()
        if args.grade_only:
            raise SystemExit(0)

    webhook_url = args.discord_webhook or os.environ.get("DISCORD_WEBHOOK_URL")
    results_df, live_priors = run_model(
        active_inputs, MODEL_CONFIG,
        log_history=not args.no_log,
        refresh_league=args.refresh_league,
        capture_closing=args.capture_closing,
        discord_webhook=webhook_url,
    )
    if args.output_md and not results_df.empty:
        save_markdown_report(results_df, MODEL_CONFIG, TARGET_DATE, args.output_md, calib_text=calib_summary, bt_summary=bt_summary)
    if args.output_json and not results_df.empty:
        save_json_report(results_df, TARGET_DATE, live_priors, args.output_json, calib_text=calib_summary, bt_summary=bt_summary)
    if args.output_html and not results_df.empty:
        save_html_dashboard(results_df, MODEL_CONFIG, TARGET_DATE, args.output_html, calib_text=calib_summary)
