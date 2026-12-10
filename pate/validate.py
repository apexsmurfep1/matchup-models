"""
Out-of-sample game-level validation and grid calibration, shared by every sport.

For each season and each checkpoint (every `step` days once `start_days` into the
season), ratings are refit on games through the checkpoint and the next `step`
days are predicted. Scores: Brier, log-loss and straight-up accuracy (draws, where
they exist, are scored as a 3-way Brier).
"""
from __future__ import annotations

import itertools

import numpy as np
import pandas as pd


def game_level(games: pd.DataFrame, seasons, fit_fn, prob_fn, start_days=28, step=14, kinds=("REG",)) -> dict:
    """fit_fn(season, through_date) -> pd.Series ratings; prob_fn(row, ratings) -> (p_home, p_draw)."""
    ys, ps, pds, ds = [], [], [], []
    for s in seasons:
        g = games[(games.season == s) & games.kind.isin(kinds) & games.hs.notna()].sort_values("date")
        if g.empty:
            continue
        d0 = pd.Timestamp(g.date.min()) + pd.Timedelta(days=start_days)
        d1 = pd.Timestamp(g.date.max())
        while d0 < d1:
            thr = d0.strftime("%Y-%m-%d")
            nxt = (d0 + pd.Timedelta(days=step)).strftime("%Y-%m-%d")
            test = g[(g.date > thr) & (g.date <= nxt)]
            if len(test):
                r = fit_fn(s, thr)
                for row in test.itertuples():
                    ph, pdr = prob_fn(row, r)
                    ys.append(1.0 if row.hs > row.as_ else 0.5 if row.hs == row.as_ else 0.0)
                    ps.append(ph)
                    pds.append(pdr)
            d0 += pd.Timedelta(days=step)
    y, p, pdr = np.array(ys), np.clip(np.array(ps), 1e-4, 1 - 1e-4), np.array(pds)
    draw = y == 0.5
    pa = np.clip(1 - p - pdr, 1e-4, 1)
    if draw.any() or pdr.any():
        yh, yd, ya = (y == 1).astype(float), draw.astype(float), (y == 0).astype(float)
        brier = float(np.mean((p - yh) ** 2 + (pdr - yd) ** 2 + (pa - ya) ** 2))
        ll = float(-np.mean(yh * np.log(p) + yd * np.log(np.clip(pdr, 1e-4, 1)) + ya * np.log(pa)))
        pick = np.argmax(np.c_[p, pdr, pa], 1)
        truth = np.where(yh == 1, 0, np.where(yd == 1, 1, 2))
        acc = float(np.mean(pick == truth))
        base = float(np.mean((yh - yh.mean()) ** 2 + (yd - yd.mean()) ** 2 + (ya - ya.mean()) ** 2))
    else:
        brier = float(np.mean((p - y) ** 2))
        ll = float(-np.mean(y * np.log(p) + (1 - y) * np.log(1 - p)))
        acc = float(np.mean((p > 0.5) == (y == 1)))
        base = float(np.mean((y - y.mean()) ** 2))
    return {"games": int(len(y)), "brier": round(brier, 4), "brier_base": round(base, 4),
            "skill": round(1 - brier / base, 4) if base else None, "log_loss": round(ll, 4), "accuracy": round(acc, 4)}


def grid(base_params, space: dict, score_fn) -> tuple:
    """score_fn(params) -> dict with log_loss. Returns (best params, table)."""
    rows = []
    keys = list(space)
    for combo in itertools.product(*[space[k] for k in keys]):
        p = base_params.with_(**dict(zip(keys, combo)))
        sc = score_fn(p)
        rows.append({**dict(zip(keys, combo)), **sc})
    tab = pd.DataFrame(rows).sort_values("log_loss")
    best = base_params.with_(**{k: tab.iloc[0][k] for k in keys})
    return best, tab
