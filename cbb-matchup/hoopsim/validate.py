"""
Validation & calibration on real NBA history.

rewind()       For each past season and checkpoint (~20, 41, 60 games per team),
               fit ratings on games to date, simulate the rest (incl. Play-In and
               playoffs), and score P(top-6 seed), P(make playoffs), P(#1 seed),
               P(conference finals), P(title) against what happened. Actual seeds
               use the same tie-breaker code on real results; playoff teams and
               rounds come from the real playoff game logs. Brier + log-loss +
               skill vs base rate.
game_level_scores()   next-7-days out-of-sample single-game Brier/log-loss.
calibrate()    grid search: game-level params on log-loss, shock_sd on rewind Brier.
calibrate_injury_scale()   regress margin residuals on the difference in missing
               production share -> injury_points_per_share.
"""
from __future__ import annotations

import itertools

import numpy as np
import pandas as pd

from .config import Params, DEFAULT
from .league import TEAMS, TEAM_INDEX, TEAM_FIX
from .ratings import fit_ratings, normal_cdf, _prior_cache, completed
from .simulate import simulate_season, _base
from .standings import Standings


def _scores(p, y):
    p = np.clip(p, 1e-4, 1 - 1e-4)
    return float(np.mean((p - y) ** 2)), float(-np.mean(y * np.log(p) + (1 - y) * np.log(1 - p)))


def checkpoint_date(games, season, games_per_team: int) -> str:
    g = completed(games[(games.season == season) & (games.game_type == "REG")]).sort_values("date")
    k = min(len(g) - 1, games_per_team * 15)
    return g.iloc[k].date


def actual_outcomes(games, season) -> pd.DataFrame:
    reg = games[(games.season == season) & (games.game_type == "REG")]
    W, pdiff = _base(reg)
    seeds = Standings(W, pdiff).conference_seeds()
    df = pd.DataFrame(0, index=TEAMS, columns=["top6", "playoffs", "top_seed", "conf_finals", "champion"])
    for c, lst in seeds.items():
        for k, t in enumerate(lst):
            df.iloc[t, 0] = int(k < 6)
            df.iloc[t, 2] = int(k == 0)
    po = games[(games.season == season) & (games.game_type == "POST")]
    if len(po):
        teams = set(po.home_team) | set(po.away_team)
        df.loc[list(teams), "playoffs"] = 1
        wins = pd.concat([po.loc[po.home_score > po.away_score, "home_team"],
                          po.loc[po.away_score > po.home_score, "away_team"]]).value_counts()
        df.loc[[t for t in wins.index if wins[t] >= 8], "conf_finals"] = 1
        df.loc[[t for t in wins.index if wins[t] >= 16], "champion"] = 1
    return df


def rewind(games, seasons, checkpoints=(20, 41, 60), params: Params = DEFAULT, n_sims: int = 2000) -> pd.DataFrame:
    rows = []
    for season in seasons:
        act = actual_outcomes(games, season)
        full = games[(games.season == season) & (games.game_type == "REG")]
        for cp in checkpoints:
            d = checkpoint_date(games, season, cp)
            r = fit_ratings(games, season, params, through_date=d)
            sched = full.copy()
            sched.loc[sched.date > d, ["home_score", "away_score"]] = np.nan
            res = simulate_season(r, sched, params, n_sims=n_sims, seed=params.seed + season * 100 + cp)
            for m in ("top6", "playoffs", "top_seed", "conf_finals", "champion"):
                pr = res.metric(m).mean(0)
                y = act[m].to_numpy(float)
                b, ll = _scores(pr, y)
                b0, _ = _scores(np.full(30, y.mean()), y)
                rows.append(dict(season=season, games=cp, metric=m, brier=b, log_loss=ll, brier_baseline=b0,
                                 skill=1 - b / b0 if b0 > 0 else np.nan))
    return pd.DataFrame(rows)


def game_level_scores(games, seasons, params: Params = DEFAULT, step_days: int = 7) -> dict:
    ps, ys = [], []
    for season in seasons:
        g = completed(games[(games.season == season) & (games.game_type == "REG")]).sort_values("date")
        dates = pd.to_datetime(g.date)
        start = dates.min() + pd.Timedelta(days=21)
        d = start
        while d < dates.max():
            ds, de = d.strftime("%Y-%m-%d"), (d + pd.Timedelta(days=step_days)).strftime("%Y-%m-%d")
            nxt = g[(g.date > ds) & (g.date <= de)]
            if len(nxt):
                r = fit_ratings(games, season, params, through_date=ds)
                hca = np.where(nxt.location == "Neutral", 0, params.home_court)
                diff = r[nxt.home_team].to_numpy() - r[nxt.away_team].to_numpy() + hca
                ps.append(normal_cdf(diff / params.game_sd))
                ys.append((nxt.home_score > nxt.away_score).to_numpy(float))
            d += pd.Timedelta(days=step_days)
    p, y = np.concatenate(ps), np.concatenate(ys)
    b, ll = _scores(p, y)
    return {"brier": b, "log_loss": ll, "n_games": int(len(y)), "accuracy": float(((p > .5) == y).mean())}


def calibrate(games, seasons, base: Params = DEFAULT, grid: dict | None = None,
              shock_grid=(2.5, 4.0, 5.5), n_sims: int = 600, verbose=True):
    grid = grid or {"home_court": [1.5, 2.0, 2.5, 3.0], "margin_cap": [15, 20, 25, 35],
                    "prior_shrink": [0.1, 0.2, 0.3], "game_sd": [11.0, 12.0, 13.0]}
    keys, rows = list(grid), []
    for combo in itertools.product(*(grid[k] for k in keys)):
        p = base.with_(**dict(zip(keys, combo)))
        _prior_cache.clear()
        rows.append({**dict(zip(keys, combo)), **game_level_scores(games, seasons, p, step_days=14)})
    tab = pd.DataFrame(rows).sort_values("log_loss")
    best = base.with_(**{k: float(tab.iloc[0][k]) for k in keys})
    if verbose:
        print(tab.head(8).to_string(index=False))
    sh = []
    for sd in shock_grid:
        rw = rewind(games, seasons, params=best.with_(shock_sd=sd), n_sims=n_sims)
        sh.append({"shock_sd": sd, "playoffs_brier": rw[rw.metric == "playoffs"].brier.mean(),
                   "champion_brier": rw[rw.metric == "champion"].brier.mean()})
    sh = pd.DataFrame(sh).sort_values("playoffs_brier")
    if verbose:
        print(sh.to_string(index=False))
    return best.with_(shock_sd=float(sh.iloc[0].shock_sd)), tab, sh


def calibrate_injury_scale(raw, games, seasons, params: Params = DEFAULT, min_games: int = 20) -> dict:
    """Points of margin per 100% of team production missing.

    For each team-season, a player's share = his composite production share over
    the season (same weights as data.py). For each game, missing_t = sum of shares
    of that team's regulars (>= min_games for the team) who did not appear while
    on the roster (between their first and last appearance for the team).
    Regress  margin - (r_h - r_a + HCA)  on  (missing_away - missing_home).
    """
    xs, ys = [], []
    for season in seasons:
        pl = pd.read_csv(raw / f"playerlog_{season}_rs.csv", dtype={"GAME_ID": str})
        pl["TEAM_ABBREVIATION"] = pl.TEAM_ABBREVIATION.replace(TEAM_FIX)
        pl["GAME_ID"] = pl.GAME_ID.str.lstrip("0")
        pl["usage"] = pl.FGA + 0.44 * pl.FTA + pl.TOV
        pl["reb"] = pl.OREB + pl.DREB
        pl["stocks"] = pl.STL + pl.BLK
        pl["date"] = pl.GAME_DATE
        miss = {}
        for team, d in pl.groupby("TEAM_ABBREVIATION"):
            agg = d.groupby("PLAYER_ID").agg(mins=("MIN", "sum"), usage=("usage", "sum"), pts=("PTS", "sum"),
                                             reb=("reb", "sum"), ast=("AST", "sum"), stocks=("stocks", "sum"),
                                             gp=("GAME_ID", "nunique"), first=("date", "min"), last=("date", "max"))
            comp = sum(w * agg[c] / max(agg[c].sum(), 1e-9) for c, w in
                       (("mins", .35), ("usage", .25), ("pts", .15), ("reb", .10), ("ast", .10), ("stocks", .05)))
            agg["share"] = comp / comp.sum()
            reg = agg[agg.gp >= min_games]
            played = d.groupby("GAME_ID").PLAYER_ID.apply(set)
            gdate = d.groupby("GAME_ID").date.first()
            for gid, who in played.items():
                dt_ = gdate[gid]
                m = reg[(reg["first"] <= dt_) & (reg["last"] >= dt_) & ~reg.index.isin(who)].share.sum()
                miss[(gid, team)] = m
        r = fit_ratings(games, season, params)
        g = completed(games[(games.season == season) & (games.game_type == "REG")])
        for row in g.itertuples():
            mh, ma = miss.get((row.game_id, row.home_team)), miss.get((row.game_id, row.away_team))
            if mh is None or ma is None:
                continue
            hca = 0 if row.location == "Neutral" else params.home_court
            exp = r[row.home_team] - r[row.away_team] + hca
            xs.append(ma - mh)
            ys.append(np.clip(row.home_score - row.away_score, -params.margin_cap, params.margin_cap) - exp)
    x, y = np.array(xs), np.array(ys)
    beta = float((x @ y) / (x @ x))
    se = float(np.sqrt(np.sum((y - beta * x) ** 2) / (len(x) - 1) / (x @ x)))
    return {"points_per_share": beta, "se": se, "n_games": int(len(x))}
