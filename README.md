# NBA 2026–2027 Full Player Prop Model (v8 — GreenCheck Props HUD)

Single-file, Google Colab–compatible NBA prop engine powered by the public ESPN NBA API (no `nba_api` rate limits).

**Supported Markets (15):** `PTS`, `REB`, `AST`, `FGA`, `3PM`, `STL`, `BLK`, `TOV`, `STOCKS` (`STL+BLK`), `PRA`, `PR`, `PA`, `RA`, `DD` (Double-Double), `TD` (Triple-Double)

## Files
- `nba_prop_model.py` — Complete single-file v6 engine (Colab or CLI)
- `daily_board.json` — Editable slate of matchups, lines, odds, and overrides
- `paste_lines.txt` — Quick copy-paste input file (`--lines-file paste_lines.txt`)
- `history.csv` — Daily prediction ledger, CLV tracker & auto-grader (`WIN`/`LOSS`/`PUSH`/`DNP`)
- `cache/` — Permanent disk cache for completed box scores, past-season gamelogs & 30-team SRS ratings
- `reports/` — Daily Markdown (`YYYY-MM-DD.md`), JSON (`YYYY-MM-DD.json`), and interactive HTML dashboard (`YYYY-MM-DD.html`)
- `requirements.txt` — Python dependencies

## Key Modeling Layers
1. **Recency + Empirical Bayes:** `L5 (28%)`, `L10 (34%)`, `SZN (38%)` per-minute rates shrunk toward live positional (`G`/`F`/`C`) priors (with combo-role overrides for players like Victor Wembanyama → `C`, Giannis → `C`, Jaylen Brown → `F`).
2. **Head-to-Head (H2H) vs. Exact Opponent:** Pulls 2026–27 (weight `1.0`) and 2025–26 (weight `0.55`) games against the exact opponent, heavily EB-shrunk (`k=16`) and clamped `0.94–1.06`.
3. **Opponent `G`/`F`/`C` Defense + Home/Away Venue Splits:** Uses up to 30 cached games per team, blending overall defense, positional (`G`/`F`/`C`) allowed stats, **opponent venue-specific (Home vs. Away) defense**, and market-specific opportunity metrics (missed shots & 3PA long-rebounds for `REB`; team/opp eFG% & TOV% for `AST`; opp eFG% & FTr for `PTS`; TOV% for `FGA`; opp 3PA rate for `3PM`).
4. **Player Home/Away Splits + Dual B2B Rest:** Tight EB shrinkage (`k=40`, `0.96–1.04`) on player H/A splits, plus **both player AND opponent B2B fatigue** adjustments.
5. **Auto-Injuries & Real On/Off Splits:** Pulls ESPN's live `/injuries` feed to flag `OUT`/`GTD`, exclude `OUT` players from the Discord block, and compute real 2026–27 teammate `ON/OFF` rate & minutes splits.
6. **Spread Blowout, Role Shifts & Correlated Monte Carlo:** Pulls live ESPN spread & O/U, flags `ROLE UP`/`ROLE DN` (`|L5 MIN - SZN MIN| >= 3.5`), and runs 20,000 vectorized draws—using an empirical **Gaussian copula correlation structure** + shared `MIN` draws for combo props (`PRA`, `PR`, `PA`, `RA`).
7. **Odds, De-Vigging, Grading & Backtesting:** Power/Multiplicative de-vigging, `EV %`, fractional Quarter-Kelly (table/JSON only—never in Discord block), `CHECK LINE` flags (`>=12%`), letter grades (`A`/`B`/`C`/`PASS`/`CHK`/`OUT`), optional The Odds API v4 live line ingestion (`--odds-api-key`), offline unit tests (`--self-test`), `history.csv` auto-grader (`--grade`), and leak-free walk-forward backtester (`--backtest-days N`).

## CLI Examples
```bash
python nba_prop_model.py --self-test
python nba_prop_model.py --refresh-league --grade --backtest-days 14 --board daily_board.json --date 20261225 --output-md reports/2026-12-25.md --output-json reports/2026-12-25.json
python nba_prop_model.py --tune --board daily_board.json --date 20261225 --backtest-days 14
python nba_prop_model.py --capture-closing --board daily_board.json --date 20261225
python nba_prop_model.py --odds-api-key YOUR_KEY --discord-webhook YOUR_WEBHOOK --grade --output-md reports/today.md
```
