"""
Results-based power ratings.

Model (per season, fit on games completed so far):

    capped_margin_g = r_home - r_away + HFA * (not neutral) + e_g

Solved as weighted ridge least squares with a per-team prior:

    minimise  sum_g (m_g - (r_h - r_a + HFA))^2
            + sum_t  lambda_t * (r_t - prior_t)^2
            + ridge  * sum_t r_t^2

    lambda_t = prior_games * exp(-n_t / prior_decay_games)
    prior_t  = (1 - prior_shrink) * last_season_final_rating_t

Ratings are then re-centred to mean 0 so 'rating' always reads as
"points better than an average NFL team on a neutral field".
"""
from __future__ import annotations

import numpy as np
import pandas as pd

from .config import Params, DEFAULT
from .league import TEAMS, TEAM_INDEX, N_TEAMS


def completed(games: pd.DataFrame) -> pd.DataFrame:
    return games[games["home_score"].notna() & games["away_score"].notna()]


def _solve(games: pd.DataFrame, prior: np.ndarray, p: Params) -> np.ndarray:
    g = completed(games)
    h = g["home_team"].map(TEAM_INDEX).to_numpy()
    a = g["away_team"].map(TEAM_INDEX).to_numpy()
    neutral = (g.get("location", pd.Series("Home", index=g.index)) == "Neutral").to_numpy()
    margin = np.clip((g["home_score"] - g["away_score"]).to_numpy(float), -p.margin_cap, p.margin_cap)
    y = margin - p.home_field * (~neutral)

    n_games = np.bincount(h, minlength=N_TEAMS) + np.bincount(a, minlength=N_TEAMS)
    lam = p.prior_games * np.exp(-n_games / p.prior_decay_games)

    A = np.zeros((N_TEAMS, N_TEAMS))
    b = np.zeros(N_TEAMS)
    np.add.at(A, (h, h), 1.0)
    np.add.at(A, (a, a), 1.0)
    np.add.at(A, (h, a), -1.0)
    np.add.at(A, (a, h), -1.0)
    np.add.at(b, h, y)
    np.add.at(b, a, -y)
    A[np.diag_indices(N_TEAMS)] += lam + p.ridge
    b += lam * prior
    r = np.linalg.solve(A, b)
    return r - r.mean()


def fit_ratings(games_df: pd.DataFrame, season: int, params: Params = DEFAULT,
                through_week: int | None = None,
                prior: pd.Series | None = None) -> pd.Series:
    """Fit ratings for `season` using games up to and including `through_week`.

    If `prior` is None it is built recursively from the previous season's final
    ratings (if that season exists in `games_df`), shrunk toward 0.
    """
    if prior is None:
        prior = preseason_prior(games_df, season, params)
    g = games_df[(games_df["season"] == season) & (games_df["game_type"] == "REG")]
    if through_week is not None:
        g = g[g["week"] <= through_week]
    r = _solve(g, prior.reindex(TEAMS).fillna(0).to_numpy(), params)
    return pd.Series(r, index=TEAMS, name="rating")


_prior_cache: dict = {}


def preseason_prior(games_df: pd.DataFrame, season: int, params: Params = DEFAULT) -> pd.Series:
    key = (id(games_df), len(games_df), season, params.home_field, params.margin_cap,
           params.prior_shrink, params.prior_games, params.prior_decay_games, params.ridge)
    if key in _prior_cache:
        return _prior_cache[key]
    if (games_df["season"] == season - 1).any():
        last = fit_ratings(games_df, season - 1, params)
        prior = last * (1 - params.prior_shrink)
    else:
        prior = pd.Series(0.0, index=TEAMS)
    _prior_cache[key] = prior
    return prior


def games_played(games_df: pd.DataFrame, season: int, through_week: int | None = None) -> pd.Series:
    g = completed(games_df[games_df["season"] == season])
    if through_week is not None:
        g = g[g["week"] <= through_week]
    n = pd.concat([g["home_team"], g["away_team"]]).value_counts()
    return n.reindex(TEAMS).fillna(0).astype(int)


def scoring_ratings(team_games: pd.DataFrame, season: int, params: Params = DEFAULT,
                    through_week: int | None = None, ridge: float = 2.0) -> pd.DataFrame:
    """Opponent-adjusted scoring offense/defense.

    points_for(team vs opp) = mu + O_team + D_opp + hfa/2 * (home ? 1 : -1)
    `offense` = O (points above what an average defense allows),
    `defense` = D (points the defense allows vs an average offense; negative is good).
    """
    tg = team_games[team_games["season"] == season]
    if through_week is not None:
        tg = tg[tg["week"] <= through_week]
    t = tg["team"].map(TEAM_INDEX).to_numpy()
    o = tg["opponent"].map(TEAM_INDEX).to_numpy()
    y = tg["points_for"].to_numpy(float) - params.home_field / 2 * np.where(tg["home"] == 1, 1, -1)
    mu = y.mean()
    X = np.zeros((len(tg), 2 * N_TEAMS))
    X[np.arange(len(tg)), t] = 1
    X[np.arange(len(tg)), N_TEAMS + o] = 1
    coef = np.linalg.solve(X.T @ X + ridge * np.eye(2 * N_TEAMS), X.T @ (y - mu))
    off, de = coef[:N_TEAMS], coef[N_TEAMS:]
    return pd.DataFrame({"offense": off - off.mean(), "defense": de - de.mean()}, index=TEAMS)


def normal_cdf(x):
    from math import erf, sqrt
    if np.ndim(x):
        return 0.5 * (1 + _erf_vec(np.asarray(x) / np.sqrt(2)))
    return 0.5 * (1 + erf(x / sqrt(2)))


def _erf_vec(x):
    # Abramowitz-Stegun 7.1.26 (max error 1.5e-7) - avoids a scipy dependency.
    s = np.sign(x)
    x = np.abs(x)
    t = 1 / (1 + 0.3275911 * x)
    y = 1 - (((((1.061405429 * t - 1.453152027) * t) + 1.421413741) * t - 0.284496736) * t
             + 0.254829592) * t * np.exp(-x * x)
    return s * y


def win_prob(r_home: float, r_away: float, params: Params = DEFAULT, neutral: bool = False) -> float:
    return float(normal_cdf((r_home - r_away + (0 if neutral else params.home_field)) / params.game_sd))
