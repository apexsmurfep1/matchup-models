"""
CBB power ratings (same model as the NFL/NBA engines, dynamic team set).

All non-Division-I opponents collapse into one pseudo-team "NONDI" whose rating is
anchored near `nond1_rating` with a heavy prior (it plays ~300 games against very
different D1 teams; one number is enough for cupcake games).
Teams new to D1 (no prior season) start from a prior of -8.
"""
from __future__ import annotations

from math import erf, sqrt

import numpy as np
import pandas as pd

from .config import Params, DEFAULT
from .data import NONDI


def season_teams(teams: pd.DataFrame, season: int) -> list[str]:
    return sorted(teams[(teams.season == season) & teams.d1].team_id.unique().tolist()) + [NONDI]


def map_ids(s: pd.Series, index: dict) -> np.ndarray:
    return s.map(lambda x: index.get(x, index[NONDI])).to_numpy()


_prior_cache: dict = {}


def fit_ratings(games: pd.DataFrame, teams: pd.DataFrame, season: int, params: Params = DEFAULT,
                through_date: str | None = None, include=("REG", "CONFT")) -> pd.Series:
    ids = season_teams(teams, season)
    idx = {t: i for i, t in enumerate(ids)}
    n = len(ids)
    g = games[(games.season == season) & games.kind.isin(include) & games.home_score.notna()]
    if through_date:
        g = g[g.date <= through_date]
    h, a = map_ids(g.home_id, idx), map_ids(g.away_id, idx)
    keep = h != a
    g, h, a = g[keep], h[keep], a[keep]
    neutral = g.neutral.to_numpy()
    y = np.clip((g.home_score - g.away_score).to_numpy(float), -params.margin_cap, params.margin_cap)
    y = y - params.home_court * (~neutral)
    prior = preseason_prior(games, teams, season, params).reindex(ids).fillna(-8.0).to_numpy().copy()
    prior[idx[NONDI]] = params.nond1_rating
    ng = np.bincount(h, minlength=n) + np.bincount(a, minlength=n)
    lam = params.prior_games * np.exp(-ng / params.prior_decay_games)
    lam[idx[NONDI]] = 400.0
    A = np.zeros((n, n))
    b = np.zeros(n)
    np.add.at(A, (h, h), 1.0)
    np.add.at(A, (a, a), 1.0)
    np.add.at(A, (h, a), -1.0)
    np.add.at(A, (a, h), -1.0)
    np.add.at(b, h, y)
    np.add.at(b, a, -y)
    A[np.diag_indices(n)] += lam + params.ridge
    b += lam * prior
    r = np.linalg.solve(A, b)
    d1 = np.arange(n) != idx[NONDI]
    r = r - r[d1].mean()          # mean D1 team = 0
    return pd.Series(r, index=ids, name="rating")


def preseason_prior(games, teams, season, params: Params = DEFAULT) -> pd.Series:
    key = (id(games), len(games), season, params.home_court, params.margin_cap, params.prior_shrink,
           params.prior_games, params.prior_decay_games, params.nond1_rating)
    if key in _prior_cache:
        return _prior_cache[key]
    if (games.season == season - 1).any():
        last = fit_ratings(games, teams, season - 1, params, include=("REG", "CONFT", "NCAA", "OTHERPOST"))
        prior = last.drop(NONDI, errors="ignore") * (1 - params.prior_shrink)
    else:
        prior = pd.Series(dtype=float)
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
