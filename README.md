# Multi-sport matchup models

The results-based method from the NFL / NBA / CBB matchup pages, extended to CFB, NHL, Soccer (EPL, La Liga,
Serie A, Bundesliga, Ligue 1) and Tennis (ATP + WTA), plus a hub that puts every model on one website.

## Method (shared by every sport, `pate/core.py`)
1. **Power rating**: weighted ridge least squares on capped margins (points / goals / games) with a fixed home edge and
   last season's rating as a prior that fades over the first weeks.
2. **Season sim**: Monte Carlo with persistent per-team shocks plus the sport's real format (CFP 12-team bracket, NHL
   wild cards + best-of-7, league tables, tennis draws).
3. **Swing**: paired sims with the same seed, only this game flipped; ± is the 95% margin of error.
4. **Matchup layers**: opponent-adjusted unit percentiles, tale of the tape, head-to-head, common opponents, injuries
   (ESPN), DraftKings line via ESPN with no-vig comparison.

## Run
```
pip install numpy pandas
python fetch.py all            # ESPN public API -> data/ (gzip cache); --full re-pulls history
python build.py validate all   # out-of-sample backtests -> data/<sport>/validation.json
python build.py build all      # -> output/<sport>/index.html
python hub.py site             # hub page; copy output/<sport> and your NFL/NBA/CBB pages into site/ first
python inline_images.py site   # embeds logos so the site works where remote images are blocked
```

## Backtests (out of sample, 2022-2025)
| Sport  | Games  | Correct | Brier (vs coin flip) |
|--------|--------|---------|----------------------|
| CFB    | 2,586  | 70.0%   | 0.193 (0.245)        |
| NHL    | 4,500  | 58.0%   | 0.239 (0.249)        |
| Soccer | 6,187  | 52.2%   | 0.593 3-way (0.648)  |
| Tennis | 18,806 | 64.0%   | 0.221 (0.250)        |

Known limits: tennis has no surface adjustment; soccer has no injury layer; the static NBA game & props page is
read-only (the refresh button needs the FastAPI app in nba-model).

## The "holic" game & props models (CBBholic, CFBholic, NHLholic, Soccerholic, Tennisholic)

Same method as NBAholic (`nba-model`), ported per sport in `holic/`:

| Stage | File | What it does |
|---|---|---|
| Box scores | `holic/fetch.py`, `holic/box.py` | ESPN game summaries: team box stats, every player's line, DraftKings closing line, game-day injuries. 2021-22 on (CBB 2023-24 on). |
| Team form | `holic/features.py` | Season-to-date stats shrunk toward a prior (last season regressed toward league average), rolling 5/10, streak, home/road split, rest and schedule density, trailing league home edge and scoring level, opponent-adjusted margin and SOS, margin-of-victory Elo. Every feature is pre-game. |
| Players | `holic/players.py` | Game Score-style value per minute (hockey game score + goalie saves above average, basketball Game Score, soccer attacking score, CFB yards/TDs per touch), expected minutes = last-10 average with misses as zero, missing-regular value and lineup value as game-model inputs. |
| Game model | `holic/model.py` | 70% ridge + 30% gradient boosting for margin and total, recent seasons weighted 0.85^n; P(win) = Phi(margin / sigma) with sigma fit on a held-out season. Soccer: home/draw/away from Poisson goals with a fitted draw adjustment. Walk-forward backtest (train on earlier seasons only). |
| Injuries | `holic/pipeline.py` | ESPN injury list -> P(sits) (Out/IR 100%, Doubtful 85%, Day-to-day/Questionable 45%, Probable 5%); each player's worth = game model re-run with him out vs in. |
| Market | `holic/pipeline.py` | Model vs DraftKings closing lines in the backtest: moneyline log loss and best blend, ATS / O-U records by edge. Live: spread/total/moneyline edges per game. |
| Props | `holic/props.py`, `holic/propsrun.py`, `holic/proplines.py` | Minutes model x per-minute rate models (season rate shrunk to last season / position, last 5 / 10, defense vs position, team projected scoring, game script), negative binomial over/under with dispersion fit on walk-forward misses. DraftKings prop lines from ESPN's core API where posted (NHL two-sided totals; soccer one-sided "N+" ladders). |
| Tennis | `holic/tennis.py` | No box scores exist for tennis on ESPN, so form = game-win share, last 5/10, Elo, rest, fatigue, H2H, round, best-of-5; match markets (set scores, total games, handicaps) priced from the model. |

Run: `python -m holic.fetch all`, then `python -m holic.pipeline nhl|cbb|cfb|soccer` and `python -m holic.tennis`,
then `python -m holic.assemble site` to copy `output/holic/<sport>` into the site (`site/<sport>/holic/`).

## Site theme

After building any matchup page, run `python theme.py <site>` to inject the shared look (web/theme.css + web/theme.js) into every sport's matchup page. The hub (web/hub.html) uses the same palette.
