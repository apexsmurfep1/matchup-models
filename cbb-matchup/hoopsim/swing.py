"""
Paired ("swing") simulations - identical seeds, one game's result forced each way.
simulate_season draws all randomness in a fixed order, so pair s in run A and B
share every shock and every other game; the per-pair difference isolates this
game, and its SD / sqrt(n) is the 95% margin of error (x1.96).
"""
from __future__ import annotations

import numpy as np
import pandas as pd

from .config import Params, DEFAULT
from .league import TEAMS, TEAM_INDEX
from .simulate import simulate_season, SimResult


def stake_label(swing: float, params: Params = DEFAULT) -> str:
    for cut, label in params.swing_labels:
        if abs(swing) >= cut:
            return label
    return params.swing_labels[-1][1]


def paired_runs(game_id: str, ratings: pd.Series, schedule: pd.DataFrame, params: Params = DEFAULT,
                n_pairs: int | None = None, seed: int | None = None):
    n = n_pairs or params.n_pairs
    row = schedule.loc[schedule.game_id == game_id].iloc[0]
    home, away = row.home_team, row.away_team
    A = simulate_season(ratings, schedule, params, n, seed, forced={game_id: home})
    B = simulate_season(ratings, schedule, params, n, seed, forced={game_id: away})
    return A, B, home, away


def summarize_swing(A: SimResult, B: SimResult, home: str, away: str, metric: str,
                    params: Params = DEFAULT) -> dict:
    mA, mB = A.metric(metric), B.metric(metric)
    diff = mA - mB
    n = diff.shape[0]
    mean = diff.mean(0)
    moe = 1.96 * diff.std(0, ddof=1) / np.sqrt(n)
    out = {}
    for t in (home, away):
        i = TEAM_INDEX[t]
        wr, lr = (mA, mB) if t == home else (mB, mA)
        iw, il = float(wr[:, i].mean()), float(lr[:, i].mean())
        out[t] = {"if_win": iw, "if_loss": il, "swing": iw - il, "moe": float(moe[i]),
                  "label": stake_label(iw - il, params)}
    order = np.argsort(-np.abs(mean))
    out["others"] = [{"team": TEAMS[i], "delta_if_home_wins": float(mean[i]), "moe": float(moe[i])}
                     for i in order if TEAMS[i] not in (home, away)][:3]
    out["n_pairs"], out["metric"] = n, metric
    return out


def compute_swing(game_id: str, target_metric: str, ratings: pd.Series, schedule: pd.DataFrame,
                  params: Params = DEFAULT, n_pairs: int | None = None, seed: int | None = None) -> dict:
    """target_metric: playoffs | top6 | top10 | top_seed | conf_finals | finals | champion | wins"""
    A, B, home, away = paired_runs(game_id, ratings, schedule, params, n_pairs, seed)
    return summarize_swing(A, B, home, away, target_metric, params)
