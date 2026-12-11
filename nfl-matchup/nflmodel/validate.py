"""
Validation & calibration.

rewind():   for each past season and checkpoint week w, fit ratings on weeks <= w
            only, simulate the rest, and score the predicted probabilities of
            {made playoffs, won division, #1 seed} against what actually happened
            (actual outcomes computed with the same exact tie-breaker code on the
            real final results). Reports Brier score and log-loss, plus the
            baseline Brier of a 'no-skill' forecast (league base rate).

game_level_scores():  out-of-sample single-game test: predict week w+1 games
            from ratings fit through week w. Cheap, so it drives the grid search
            for home_field, margin_cap, prior_shrink, game_sd.

calibrate():  grid search. Game-level parameters are tuned on game log-loss;
            the shock SD (which only matters for season-level odds) is tuned on
            rewind() playoff Brier with a smaller sim count.
"""
from __future__ import annotations

import itertools

import numpy as np
import pandas as pd

from .config import Params, DEFAULT
from .league import TEAMS, TEAM_INDEX
from .ratings import fit_ratings, normal_cdf, _prior_cache
from .simulate import simulate_season, _base_matrix
from .tiebreak import Standings


def actual_outcomes(games: pd.DataFrame, season: int) -> pd.DataFrame:
    sched = games[(games.season == season) & (games.game_type == "REG")]
    st = Standings(_base_matrix(sched), np.random.default_rng(0))
    seeds = st.seeds()
    df = pd.DataFrame(0, index=TEAMS, columns=["playoffs", "division", "bye"])
    for c, lst in seeds.items():
        for k, t in enumerate(lst):
            df.iloc[t, 0] = 1
            df.iloc[t, 1] = int(k < 4)
            df.iloc[t, 2] = int(k == 0)
    return df


def _scores(p: np.ndarray, y: np.ndarray) -> tuple[float, float]:
    p = np.clip(p, 1e-4, 1 - 1e-4)
    return float(np.mean((p - y) ** 2)), float(-np.mean(y * np.log(p) + (1 - y) * np.log(1 - p)))


def rewind(games: pd.DataFrame, seasons, checkpoints=(6, 10, 14), params: Params = DEFAULT,
           n_sims: int = 2000) -> pd.DataFrame:
    rows = []
    for season in seasons:
        actual = actual_outcomes(games, season)
        full = games[(games.season == season) & (games.game_type == "REG")]
        for wk in checkpoints:
            r = fit_ratings(games, season, params, through_week=wk)
            sched = full.copy()
            mask = sched.week > wk
            sched.loc[mask, ["home_score", "away_score"]] = np.nan
            res = simulate_season(r, sched, params, n_sims=n_sims, seed=params.seed + season * 100 + wk)
            summ = res.summary()
            for m in ("playoffs", "division", "bye"):
                b, ll = _scores(summ[m].to_numpy(), actual[m].to_numpy())
                base = actual[m].mean()
                b0, _ = _scores(np.full(32, base), actual[m].to_numpy())
                rows.append(dict(season=season, week=wk, metric=m, brier=b, log_loss=ll,
                                 brier_baseline=b0, skill=1 - b / b0))
    return pd.DataFrame(rows)


def game_level_scores(games: pd.DataFrame, seasons, params: Params = DEFAULT,
                      weeks=range(3, 18)) -> dict:
    ps, ys = [], []
    for season in seasons:
        g = games[(games.season == season) & (games.game_type == "REG") & games.home_score.notna()]
        for wk in weeks:
            nxt = g[g.week == wk + 1]
            nxt = nxt[nxt.home_score != nxt.away_score]
            if nxt.empty:
                continue
            r = fit_ratings(games, season, params, through_week=wk)
            diff = r[nxt.home_team].to_numpy() - r[nxt.away_team].to_numpy() + params.home_field
            ps.append(normal_cdf(diff / params.game_sd))
            ys.append((nxt.home_score > nxt.away_score).to_numpy(float))
    p, y = np.concatenate(ps), np.concatenate(ys)
    b, ll = _scores(p, y)
    return {"brier": b, "log_loss": ll, "n_games": int(len(y)), "accuracy": float(((p > .5) == y).mean())}


def calibrate(games: pd.DataFrame, seasons, base: Params = DEFAULT, grid: dict | None = None,
              shock_grid=(3.0, 5.0, 7.0), n_sims: int = 800, verbose: bool = True) -> tuple[Params, pd.DataFrame]:
    grid = grid or {"home_field": [1.0, 1.5, 2.0, 2.5, 3.0], "margin_cap": [17, 21, 28, 35],
                    "prior_shrink": [0.15, 0.25, 0.35], "game_sd": [12.0, 13.0, 14.0]}
    keys = list(grid)
    rows = []
    for combo in itertools.product(*(grid[k] for k in keys)):
        p = base.with_(**dict(zip(keys, combo)))
        _prior_cache.clear()
        s = game_level_scores(games, seasons, p)
        rows.append({**dict(zip(keys, combo)), **s})
    tab = pd.DataFrame(rows).sort_values("log_loss")
    best = base.with_(**{k: tab.iloc[0][k] for k in keys})
    if verbose:
        print("best game-level params:", {k: tab.iloc[0][k] for k in keys},
              f"log-loss {tab.iloc[0].log_loss:.4f}")
    shock_rows = []
    for sd in shock_grid:
        p = best.with_(shock_sd=sd)
        rw = rewind(games, seasons, params=p, n_sims=n_sims)
        shock_rows.append({"shock_sd": sd, "playoff_brier": rw[rw.metric == "playoffs"].brier.mean()})
    sh = pd.DataFrame(shock_rows).sort_values("playoff_brier")
    best = best.with_(shock_sd=float(sh.iloc[0].shock_sd))
    if verbose:
        print(sh.to_string(index=False))
    return best, tab
