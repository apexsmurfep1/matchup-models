"""
Paired ("swing") simulations.

To isolate what ONE game means, simulate the season twice with the SAME seed:
run A forces the home team to win, run B forces the away team to win. Because
simulate_season draws every random number in a fixed order regardless of the
forced result, simulation s in A and s in B share the same hidden shocks and
the same coin for every other game. The per-pair difference therefore cancels
almost all Monte Carlo noise, and its spread gives an honest margin of error.

Stake labels (Season-defining / Big / Matters / Lean / Wash) are assigned from
the absolute swing in the target probability; cut-offs live in Params.swing_labels.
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
                n_pairs: int | None = None, seed: int | None = None) -> tuple[SimResult, SimResult, str, str]:
    n = n_pairs or params.n_pairs
    row = schedule.loc[schedule["game_id"] == game_id].iloc[0]
    home, away = row["home_team"], row["away_team"]
    A = simulate_season(ratings, schedule, params, n, seed, forced={game_id: home})
    B = simulate_season(ratings, schedule, params, n, seed, forced={game_id: away})
    return A, B, home, away


def summarize_swing(A: SimResult, B: SimResult, home: str, away: str, target_metric: str,
                    params: Params = DEFAULT, teams: list[str] | None = None) -> dict:
    mA, mB = A.metric(target_metric), B.metric(target_metric)
    diff = mA - mB                      # [pairs, 32]  (home wins) - (away wins)
    n = diff.shape[0]
    mean = diff.mean(0)
    moe = 1.96 * diff.std(0, ddof=1) / np.sqrt(n)

    def team_view(t: str) -> dict:
        i = TEAM_INDEX[t]
        win_run, loss_run = (mA, mB) if t == home else (mB, mA)
        if_win, if_loss = float(win_run[:, i].mean()), float(loss_run[:, i].mean())
        sw = if_win - if_loss
        return {"if_win": if_win, "if_loss": if_loss, "swing": sw, "moe": float(moe[i]),
                "label": stake_label(sw, params)}

    out = {t: team_view(t) for t in (teams or [home, away])}
    order = np.argsort(-np.abs(mean))
    out["others"] = [{"team": TEAMS[i], "delta_if_home_wins": float(mean[i]), "moe": float(moe[i])}
                     for i in order if TEAMS[i] not in (home, away)][:3]
    out["n_pairs"] = n
    out["metric"] = target_metric
    return out


def compute_swing(game_id: str, target_metric: str, ratings: pd.Series, schedule: pd.DataFrame,
                  params: Params = DEFAULT, n_pairs: int | None = None, seed: int | None = None,
                  teams: list[str] | None = None) -> dict:
    """Swing of `target_metric` ('playoffs', 'division', 'bye', 'conference',
    'super_bowl', 'wins') from flipping the winner of `game_id`."""
    A, B, home, away = paired_runs(game_id, ratings, schedule, params, n_pairs, seed)
    return summarize_swing(A, B, home, away, target_metric, params, teams)
