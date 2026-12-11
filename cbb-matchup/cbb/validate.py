"""
CBB validation & calibration on real seasons.

actual_outcomes()     real automatic bids (conference-tournament finals), NCAA field
                      (every team in an NCAA game), and rounds reached (wins outside
                      the First Four: 2 = Sweet 16, 4 = Final Four, 6 = champion).
calibrate_committee() fit resume_win_weight and committee_sd so the proxy reproduces
                      the real at-large fields, using ratings and records as of
                      Selection Sunday.
rewind()              rewind to Jan 1 / Feb 1 / Mar 1, fit, simulate, and score
                      P(make NCAA), P(auto bid), P(Sweet 16), P(Final Four), P(title).
game_level_scores()   out-of-sample next-two-weeks game predictions.
calibrate()           grid search for rating/game constants on game log-loss, then
                      shock_sd on rewind Brier.
"""
from __future__ import annotations

import itertools

import numpy as np
import pandas as pd

from .config import Params, DEFAULT
from .data import NONDI
from .ratings import fit_ratings, normal_cdf, _prior_cache, season_teams
from .simulate import Season, simulate_season


def _scores(p, y):
    p = np.clip(p, 1e-4, 1 - 1e-4)
    return float(np.mean((p - y) ** 2)), float(-np.mean(y * np.log(p) + (1 - y) * np.log(1 - p)))


def actual_outcomes(games, teams, season) -> pd.DataFrame:
    ids = season_teams(teams, season)
    df = pd.DataFrame(0, index=ids, columns=["ncaa", "auto", "s16", "f4", "champion"])
    ct = games[(games.season == season) & (games.kind == "CONFT") & games.home_score.notna()]
    finals = ct[ct.note.str.contains("Final", case=False) & ~ct.note.str.contains("Semi|Quarter", case=False)]
    for r in finals.itertuples():
        w = r.home_id if r.home_score > r.away_score else r.away_id
        if w in df.index:
            df.loc[w, "auto"] = 1
    nc = games[(games.season == season) & (games.kind == "NCAA") & games.home_score.notna()]
    teams_in = set(nc.home_id) | set(nc.away_id)
    df.loc[[t for t in teams_in if t in df.index], "ncaa"] = 1
    main = nc[~nc.note.str.contains("First Four", case=False)]
    w = pd.concat([main.loc[main.home_score > main.away_score, "home_id"],
                   main.loc[main.away_score > main.home_score, "away_id"]]).value_counts()
    for t, k in w.items():
        if t in df.index:
            df.loc[t, "s16"] = int(k >= 2)
            df.loc[t, "f4"] = int(k >= 4)
            df.loc[t, "champion"] = int(k >= 6)
    df.loc[df.auto == 1, "ncaa"] = 1
    return df.drop(index=NONDI)


def selection_sunday(games, season) -> str:
    nc = games[(games.season == season) & (games.kind == "NCAA")]
    return (pd.Timestamp(nc.date.min()) - pd.Timedelta(days=1)).strftime("%Y-%m-%d")


def calibrate_committee(games, teams, seasons, params: Params = DEFAULT,
                        weights=(0.0, 0.5, 1.0, 1.5, 2.0, 3.0), sds=(0.5, 1.0, 1.5, 2.5, 3.5), n=3000) -> dict:
    rows = []
    cache = []
    for season in seasons:
        act = actual_outcomes(games, teams, season)
        d = selection_sunday(games, season)
        r = fit_ratings(games, teams, season, params, through_date=d)
        g = games[(games.season == season) & games.kind.isin(["REG", "CONFT"]) & (games.date <= d)]
        se = Season(r, teams, g.assign(kind="REG"), season, params)   # all games complete -> SOR at selection
        wins = se.base_w
        sor = wins - se.bench_w
        pool = np.array([t != NONDI and act.loc[t, "auto"] == 0 for t in se.ids])
        y = np.array([act.loc[t, "ncaa"] if t != NONDI else 0 for t in se.ids])[pool]
        n_at = int(act.ncaa.sum() - act.auto.sum())
        cache.append((se.r[pool], sor[pool], y, n_at))
    rng = np.random.default_rng(0)
    for w in weights:
        for sd in sds:
            briers, overlaps = [], []
            for rr, sor, y, n_at in cache:
                base = rr + w * sor
                picks = np.zeros(len(base))
                for _ in range(200 if sd > 0 else 1):
                    res = base + rng.standard_normal(len(base)) * sd
                    picks[np.argsort(-res)[:n_at]] += 1
                pr = picks / (200 if sd > 0 else 1)
                briers.append(_scores(pr, y)[0])
                overlaps.append(int(y[np.argsort(-base)[:n_at]].sum()) / max(n_at, 1))
            rows.append({"resume_win_weight": w, "committee_sd": sd, "brier": float(np.mean(briers)),
                         "deterministic_overlap": float(np.mean(overlaps))})
    tab = pd.DataFrame(rows).sort_values("brier")
    return {"best": tab.iloc[0].to_dict(), "table": tab}


def rewind(games, teams, seasons, checkpoints=("01-01", "02-01", "03-01"), params: Params = DEFAULT,
           n_sims: int = 2000) -> pd.DataFrame:
    rows = []
    for season in seasons:
        act = actual_outcomes(games, teams, season)
        for cp in checkpoints:
            d = f"{season + 1}-{cp}"
            r = fit_ratings(games, teams, season, params, through_date=d)
            g = games.copy()
            mask = (g.season == season) & (g.date > d)
            g.loc[mask, ["home_score", "away_score"]] = np.nan
            se = Season(r, teams, g, season, params)
            res = simulate_season(se, n_sims=n_sims, seed=params.seed + season)
            sm = res.summary().reindex(act.index)
            for m, col in (("ncaa", "ncaa"), ("auto", "auto"), ("s16", "s16"), ("f4", "f4"), ("champion", "champion")):
                y = act[col].to_numpy(float)
                b, ll = _scores(sm[m].fillna(0).to_numpy(), y)
                b0, _ = _scores(np.full(len(y), y.mean()), y)
                rows.append(dict(season=season, checkpoint=cp, metric=m, brier=b, log_loss=ll, brier_baseline=b0,
                                 skill=1 - b / b0))
    return pd.DataFrame(rows)


def game_level_scores(games, teams, seasons, params: Params = DEFAULT, step_days: int = 14) -> dict:
    ps, ys = [], []
    for season in seasons:
        g = games[(games.season == season) & games.kind.isin(["REG", "CONFT"]) & games.home_score.notna()]
        d = pd.Timestamp(g.date.min()) + pd.Timedelta(days=21)
        end = pd.Timestamp(g.date.max())
        while d < end:
            ds, de = d.strftime("%Y-%m-%d"), (d + pd.Timedelta(days=step_days)).strftime("%Y-%m-%d")
            nxt = g[(g.date > ds) & (g.date <= de)]
            r = fit_ratings(games, teams, season, params, through_date=ds)
            nxt = nxt[nxt.home_id.isin(r.index) & nxt.away_id.isin(r.index)]
            if len(nxt):
                hca = np.where(nxt.neutral, 0, params.home_court)
                diff = r[nxt.home_id].to_numpy() - r[nxt.away_id].to_numpy() + hca
                ps.append(normal_cdf(diff / params.game_sd))
                ys.append((nxt.home_score > nxt.away_score).to_numpy(float))
            d += pd.Timedelta(days=step_days)
    p, y = np.concatenate(ps), np.concatenate(ys)
    b, ll = _scores(p, y)
    return {"brier": b, "log_loss": ll, "n_games": int(len(y)), "accuracy": float(((p > .5) == y).mean())}


def calibrate(games, teams, seasons, base: Params = DEFAULT, grid=None, shock_grid=(2.5, 3.5, 5.0),
              verbose=True):
    grid = grid or {"home_court": [2.5, 3.0, 3.5], "margin_cap": [18, 25, 35], "prior_shrink": [0.2, 0.35, 0.5],
                    "game_sd": [10.0, 11.0, 12.0]}
    keys, rows = list(grid), []
    for combo in itertools.product(*(grid[k] for k in keys)):
        p = base.with_(**dict(zip(keys, combo)))
        _prior_cache.clear()
        rows.append({**dict(zip(keys, combo)), **game_level_scores(games, teams, seasons, p, step_days=21)})
    tab = pd.DataFrame(rows).sort_values("log_loss")
    best = base.with_(**{k: float(tab.iloc[0][k]) for k in keys})
    if verbose:
        print(tab.head(8).to_string(index=False))
    sh = []
    for sd in shock_grid:
        rw = rewind(games, teams, seasons, params=best.with_(shock_sd=sd), n_sims=800)
        sh.append({"shock_sd": sd, "ncaa_brier": rw[rw.metric == "ncaa"].brier.mean(),
                   "champion_brier": rw[rw.metric == "champion"].brier.mean()})
    sh = pd.DataFrame(sh).sort_values("ncaa_brier")
    if verbose:
        print(sh.to_string(index=False))
    return best.with_(shock_sd=float(sh.iloc[0].shock_sd)), tab, sh
