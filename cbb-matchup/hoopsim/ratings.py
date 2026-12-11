"""
Results-based NBA power ratings.

    capped_margin_g = r_home - r_away + HCA * (not neutral) + e_g

Weighted ridge least squares with a decaying per-team prior:

    minimise  sum_g w_g (m_g - (r_h - r_a + HCA))^2
            + sum_t lambda_t (r_t - prior_t)^2 + ridge * sum_t r_t^2
    lambda_t = prior_games * exp(-n_t / prior_decay_games)
    prior_t  = (1 - prior_shrink) * last season's final rating
    w_g      = 1, or 0.5 ** (games_since / recency_halflife_games) if set

Re-centred to mean 0: "points better than an average NBA team, neutral court".
"""
from __future__ import annotations

from math import erf, sqrt

import numpy as np
import pandas as pd

from .config import Params, DEFAULT
from .league import TEAMS, TEAM_INDEX, N_TEAMS


def completed(games: pd.DataFrame) -> pd.DataFrame:
    return games[games["home_score"].notna() & games["away_score"].notna()]


def _solve(g: pd.DataFrame, prior: np.ndarray, p: Params) -> np.ndarray:
    g = completed(g)
    h = g["home_team"].map(TEAM_INDEX).to_numpy()
    a = g["away_team"].map(TEAM_INDEX).to_numpy()
    neutral = (g["location"] == "Neutral").to_numpy()
    margin = np.clip((g["home_score"] - g["away_score"]).to_numpy(float), -p.margin_cap, p.margin_cap)
    y = margin - p.home_court * (~neutral)
    w = np.ones(len(g))
    if p.recency_halflife_games and len(g):
        order = np.arange(len(g))[::-1] / 15.0  # ~15 league games per day -> 'games ago' per team
        w = 0.5 ** (order / p.recency_halflife_games)
    n_games = np.bincount(h, minlength=N_TEAMS) + np.bincount(a, minlength=N_TEAMS)
    lam = p.prior_games * np.exp(-n_games / p.prior_decay_games)
    A = np.zeros((N_TEAMS, N_TEAMS))
    b = np.zeros(N_TEAMS)
    np.add.at(A, (h, h), w)
    np.add.at(A, (a, a), w)
    np.add.at(A, (h, a), -w)
    np.add.at(A, (a, h), -w)
    np.add.at(b, h, w * y)
    np.add.at(b, a, -w * y)
    A[np.diag_indices(N_TEAMS)] += lam + p.ridge
    b += lam * prior
    r = np.linalg.solve(A, b)
    return r - r.mean()


_prior_cache: dict = {}


def fit_ratings(games_df: pd.DataFrame, season: int, params: Params = DEFAULT,
                through_date: str | None = None, prior: pd.Series | None = None) -> pd.Series:
    """Ratings for `season` from REG games on or before `through_date` (inclusive)."""
    if prior is None:
        prior = preseason_prior(games_df, season, params)
    g = games_df[(games_df["season"] == season) & (games_df["game_type"] == "REG")]
    if through_date is not None:
        g = g[g["date"] <= through_date]
    r = _solve(g.sort_values("date"), prior.reindex(TEAMS).fillna(0).to_numpy(), params)
    return pd.Series(r, index=TEAMS, name="rating")


def preseason_prior(games_df: pd.DataFrame, season: int, params: Params = DEFAULT) -> pd.Series:
    key = (id(games_df), len(games_df), season, params.home_court, params.margin_cap, params.prior_shrink,
           params.prior_games, params.prior_decay_games, params.ridge, params.recency_halflife_games)
    if key in _prior_cache:
        return _prior_cache[key]
    if ((games_df["season"] == season - 1) & (games_df["game_type"] == "REG")).any():
        prior = fit_ratings(games_df, season - 1, params) * (1 - params.prior_shrink)
    else:
        prior = pd.Series(0.0, index=TEAMS)
    _prior_cache[key] = prior
    return prior


def normal_cdf(x):
    if np.ndim(x):
        x = np.asarray(x, float) / np.sqrt(2)
        s, ax = np.sign(x), np.abs(x)
        t = 1 / (1 + 0.3275911 * ax)
        y = 1 - (((((1.061405429 * t - 1.453152027) * t) + 1.421413741) * t - 0.284496736) * t
                 + 0.254829592) * t * np.exp(-ax * ax)
        return 0.5 * (1 + s * y)
    return 0.5 * (1 + erf(x / sqrt(2)))


def win_prob(r_home: float, r_away: float, params: Params = DEFAULT, neutral: bool = False) -> float:
    return float(normal_cdf((r_home - r_away + (0 if neutral else params.home_court)) / params.game_sd))
