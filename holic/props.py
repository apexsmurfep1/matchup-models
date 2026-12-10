"""
Player props (NBAholic props.py, generalised): minutes model x per-minute rate models.

* Minutes ("TOI" in hockey, start/sub minutes in soccer, touches in college football) from recent and
  season minutes, the expected minutes over the team's last 10 games, starter share, rest and the
  projected game script.
* Per-minute rates for each stat from the player's season rate (shrunk toward last season / position),
  last 5 and last 10, and the matchup: what the opponent allows per minute to the player's position group
  (defense vs position, season to date, shrunk toward last season), plus the team's projected scoring.
* Negative binomial distribution with a dispersion fit on walk-forward residuals for P(over).
"""
from __future__ import annotations

import numpy as np
import pandas as pd
from scipy.stats import nbinom, norm
from sklearn.ensemble import HistGradientBoostingRegressor

from .config import CFG, TEST_SEASONS

STATS = {
    "nhl": {"goals": "Goals", "assists": "Assists", "points": "Points", "sog": "Shots on goal"},
    "cbb": {"pts": "Points", "reb": "Rebounds", "ast": "Assists", "fg3m": "Threes", "pra": "Pts+Reb+Ast"},
    "soccer": {"shots": "Shots", "sot": "Shots on target", "goals": "Goals", "assists": "Assists"},
    "cfb": {"pass_yds": "Passing yards", "rush_yds": "Rushing yards", "rec_yds": "Receiving yards", "rec": "Receptions",
            "pass_td": "Passing TDs"},
}
# a market is only shown / scored for players who record the stat (CFB: QBs for passing, ball carriers for rushing ...)
REL_MIN = {"cfb": {"pass_yds": 60.0, "rush_yds": 15.0, "rec_yds": 15.0, "rec": 1.0, "pass_td": 0.4}}
PRIOR_MIN = {"nhl": 200.0, "cbb": 120.0, "soccer": 360.0, "cfb": 40.0}
MIN_FLOOR = {"nhl": 8.0, "cbb": 10.0, "soccer": 20.0, "cfb": 3.0}


def pos_group(sport, df):
    p = df["POS"].fillna("").astype(str)
    if sport == "cbb":
        return np.where(p.str.startswith("C"), "C", np.where(p.str.startswith("F"), "F", "G"))
    if sport == "nhl":
        return np.where(df.get("GOALIE", 0) == 1, "G", np.where(p == "D", "D", "F"))
    if sport == "soccer":
        return np.where(p.isin(["G", "GK"]), "G", np.where(p.str.contains("D|B", regex=True), "D",
                        np.where(p.str.contains("F|W|S", regex=True), "F", "M")))
    pa = df["pass_att"].fillna(0)
    ra = df["rush_att"].fillna(0)
    rc = df["rec"].fillna(0)
    return np.where(pa >= 5, "QB", np.where(ra > rc, "RB", "WR"))


def prep(pg: pd.DataFrame, sport: str) -> pd.DataFrame:
    pg = pg.copy()
    if sport == "nhl":
        pg = pg[pg["GOALIE"] != 1]
    if sport == "cbb":
        pg["pra"] = pg["pts"] + pg["reb"] + pg["ast"]
    for s in STATS[sport]:
        if s not in pg:
            pg[s] = 0.0
        pg[s] = pg[s].fillna(0).clip(lower=0)
    pg["MIN"] = pg["MIN"].fillna(0)
    pg["PG"] = pos_group(sport, pg)
    # stable position per player: most common group this season
    pg["PG"] = pg.groupby(["PID", "SEASON"])["PG"].transform(lambda x: x.mode().iat[0] if len(x.mode()) else x.iat[0])
    return pg.sort_values(["PID", "GAME_DATE", "GAME_ID"]).reset_index(drop=True)


def _lagged(pg, sport):
    """Pre-game player features (season-to-date shrunk, last 5 / 10), from games the player appeared in."""
    stats = list(STATS[sport])
    K = PRIOR_MIN[sport]
    played = pg["MIN"] > 0
    keys = [pg["PID"], pg["SEASON"]]
    # last-season rates as priors (50% toward the position-group league rate)
    lg = pg[played].groupby(["SEASON", "PG"])[stats + ["MIN"]].sum()
    lg_rate = lg[stats].div(lg["MIN"], axis=0)
    ps = pg[played].groupby(["PID", "SEASON"])[stats + ["MIN"]].sum()
    out = pd.DataFrame(index=pg.index)
    prev_idx = list(zip(pg["PID"], pg["SEASON"] - 1))
    lgr_idx = list(zip(pg["SEASON"], pg["PG"]))
    lgr_prev = list(zip(pg["SEASON"] - 1, pg["PG"]))
    lr = lg_rate.reindex(lgr_prev).values
    lr_now = lg_rate.reindex(lgr_idx).values
    lr = np.where(np.isnan(lr), lr_now, lr)
    prev = ps.reindex(prev_idx).fillna(0)
    prev2 = ps.reindex(list(zip(pg["PID"], pg["SEASON"] - 2))).fillna(0)
    prev = (prev.values + 0.5 * prev2.values)
    prev = pd.DataFrame(prev, columns=stats + ["MIN"]).replace({"MIN": {0: np.nan}})
    prev_rate = prev[stats].div(prev["MIN"].clip(lower=1), axis=0).values
    prev_w = np.clip(prev["MIN"].fillna(0).values / (prev["MIN"].fillna(0).values + 3 * K), 0, 1)[:, None]
    prior = np.where(np.isnan(prev_rate), lr * 0.85, prev_w * prev_rate + (1 - prev_w) * lr)
    m = pg["MIN"].where(played, 0)
    cm = m.groupby(keys).cumsum() - m
    cg = played.astype(int).groupby(keys).cumsum() - played.astype(int)
    out["s_min"] = (cm / cg.clip(lower=1)).where(cg > 0)
    out["gp_season"] = cg
    for j, s in enumerate(stats):
        v = pg[s].where(played, 0)
        cs = v.groupby(keys).cumsum() - v
        out[f"s_rate_{s}"] = (cs + K * prior[:, j]) / (cm + K)
        out[f"prior_{s}"] = prior[:, j]
        out[f"lg_rate_{s}"] = lr_now[:, j]
    # rolling over appearances (across seasons), shifted
    g = pg.groupby("PID")
    for w in (5, 10):
        mm = g["MIN"].transform(lambda x: x.where(x > 0).shift(1).rolling(w, min_periods=1).sum())
        out[f"r{w}_min"] = g["MIN"].transform(lambda x: x.where(x > 0).shift(1).rolling(w, min_periods=1).mean())
        for s in stats:
            ss = g[s].transform(lambda x, s=s: x.shift(1).rolling(w, min_periods=1).sum())
            out[f"r{w}_rate_{s}"] = (ss + 0.25 * K * out[f"s_rate_{s}"]) / (mm.fillna(0) + 0.25 * K)
    out["r5_starts"] = g["STARTER"].transform(lambda x: x.shift(1).rolling(5, min_periods=1).mean()) if "STARTER" in pg else 0
    out["days_since"] = g["GAME_DATE"].diff().dt.days.clip(upper=30)
    for s in stats:
        out[f"l10_{s}"] = g[s].transform(lambda x: x.shift(1).rolling(10, min_periods=1).mean())
        out[f"s_avg_{s}"] = (pg[s].groupby(keys).cumsum() - pg[s]) / cg.clip(lower=1)
    return out


def dvp(pg, sport):
    """What each defense allows per minute to each position group vs league, season to date, lagged."""
    stats = list(STATS[sport])
    played = pg[pg["MIN"] > 0]
    agg = played.groupby(["GAME_ID", "GAME_DATE", "SEASON", "OPP", "PG"])[stats + ["MIN"]].sum().reset_index()
    agg = agg.sort_values(["OPP", "PG", "GAME_DATE", "GAME_ID"]).reset_index(drop=True)
    lg = agg.groupby(["SEASON", "PG"])[stats + ["MIN"]].sum()
    lg_rate = lg[stats].div(lg["MIN"], axis=0)
    K = PRIOR_MIN[sport] * 8
    keys = [agg["OPP"], agg["SEASON"], agg["PG"]]
    cm = agg["MIN"].groupby(keys).cumsum() - agg["MIN"]
    lr = lg_rate.reindex(list(zip(agg["SEASON"], agg["PG"]))).values
    # last season's factor for the prior (50% carried)
    fin = agg.groupby(["OPP", "SEASON", "PG"])[stats + ["MIN"]].sum()
    fin_f = fin[stats].div(fin["MIN"], axis=0) / lg_rate.reindex(fin.index.droplevel(0)).values
    prevf = fin_f.reindex(list(zip(agg["OPP"], agg["SEASON"] - 1, agg["PG"]))).values
    prevf = np.where(np.isnan(prevf), 1.0, 0.5 + 0.5 * prevf)
    out = agg[["GAME_ID", "OPP", "PG"]].copy()
    for j, s in enumerate(stats):
        cs = agg[s].groupby(keys).cumsum() - agg[s]
        out[f"dvp_{s}"] = ((cs + K * lr[:, j] * prevf[:, j]) / (cm + K)) / lr[:, j]
    # current (post-last-game) table for upcoming games and the site
    cur_season = agg["SEASON"].max()
    c = agg[agg["SEASON"] == cur_season].groupby(["OPP", "PG"])[stats + ["MIN"]].sum()
    lrc = lg_rate.loc[cur_season]
    cur = pd.DataFrame(index=c.index)
    for s in stats:
        pf = fin_f[s].reindex([(o, cur_season - 1, p) for o, p in c.index]).values
        pf = np.where(np.isnan(pf), 1.0, 0.5 + 0.5 * pf)
        base = lrc.reindex(c.index.get_level_values(1))[s].values
        cur[f"dvp_{s}"] = ((c[s].values + K * base * pf) / (c["MIN"].values + K)) / base
    return out, cur.reset_index()


def feature_frame(pg, tg_feats, sport):
    """Join player history features, DvP and the game environment (team / opponent projections)."""
    lag = _lagged(pg, sport)
    df = pd.concat([pg, lag], axis=1)
    opp = tg_feats.rename(columns={"TEAM": "TEAM"})
    df = df.merge(opp, on=["GAME_ID", "TEAM"], how="left")
    dv, _ = dvp(df.assign(OPP=df["OPP"]), sport)
    df = df.merge(dv, on=["GAME_ID", "OPP", "PG"], how="left")
    for s in STATS[sport]:
        df[f"dvp_{s}"] = df[f"dvp_{s}"].fillna(1.0)
    return df


def min_features(sport):
    return ["s_min", "r5_min", "r10_min", "exp_min", "gp_season", "r5_starts", "days_since", "home", "abs_margin",
            "team_total", "b2b"]


def rate_features(sport, s):
    f = [f"s_rate_{s}", f"r5_rate_{s}", f"r10_rate_{s}", f"prior_{s}", f"lg_rate_{s}", f"dvp_{s}", "team_pts",
         "opp_pts_allowed", "team_total", "home", "s_min", "exp_min", "r5_starts"]
    return f


class PropModel:
    def __init__(self, sport):
        self.sport = sport
        self.stats = list(STATS[sport])
        self.min_model = None
        self.rate_models = {}
        self.disp = {}

    def _gbm(self):
        return HistGradientBoostingRegressor(max_iter=300, learning_rate=0.05, max_depth=4, min_samples_leaf=100,
                                             l2_regularization=1.0, random_state=0)

    def fit(self, df):
        d = df[(df["MIN"] > 0) & (df["exp_min"] > 0)]
        self.min_model = self._gbm().fit(d[min_features(self.sport)], d["MIN"])
        for s in self.stats:
            y = d[s] / d["MIN"]
            self.rate_models[s] = self._gbm().fit(d[rate_features(self.sport, s)], y, sample_weight=d["MIN"])
        return self

    def predict(self, df, minutes=None):
        out = pd.DataFrame(index=df.index)
        out["pmin"] = self.min_model.predict(df[min_features(self.sport)]).clip(min=0) if minutes is None else minutes
        for s in self.stats:
            r = self.rate_models[s].predict(df[rate_features(self.sport, s)]).clip(min=0)
            out[f"proj_{s}"] = r * out["pmin"]
        return out

    def fit_dispersion(self, df, pred):
        for s in self.stats:
            if s in YARDS:
                # yardage: Normal with sd = k * sqrt(mu), fit on qualified players (stored as -k)
                rel = REL_MIN.get(self.sport, {}).get(s, 0)
                q = df[f"s_avg_{s}"].fillna(0) >= rel
                mu = np.maximum(pred.loc[q, f"proj_{s}"].values, 1.0)
                y = df.loc[q, s].values.astype(float)
                ks = np.linspace(2, 15, 53)
                nll = [np.mean(np.log(k * np.sqrt(mu)) + (y - mu) ** 2 / (2 * k * k * mu)) for k in ks]
                self.disp[s] = -float(round(ks[int(np.argmin(nll))], 2))
                continue
            mu = pred[f"proj_{s}"].clip(lower=0.02).values
            y = np.round(df[s].values).astype(int)
            best, bl = 50.0, np.inf
            for r in (0.5, 0.8, 1, 1.5, 2, 3, 4, 6, 8, 12, 20, 35, 60, 120, 500):
                ll = -nbinom.logpmf(y, r, r / (r + mu)).mean()
                if ll < bl:
                    best, bl = r, ll
            self.disp[s] = best
        return self


YARDS = {"pass_yds", "rush_yds", "rec_yds"}


def p_over_v(mu, line, r):
    """Vectorised P(X > line). r > 0: negative binomial with dispersion r. r < 0: Normal, sd = |r| * sqrt(mu)
    (yardage, which is continuous-ish, can be negative and is far too spread for a count model)."""
    mu = np.asarray(mu, dtype=float)
    line = np.asarray(line, dtype=float)
    if r < 0:
        m = np.maximum(mu, 1.0)
        return 1 - norm.cdf(line, m, -r * np.sqrt(m))
    return 1 - nbinom.cdf(np.floor(line), r, r / (r + np.maximum(mu, 1e-3)))


def p_over(mu, line, r):
    """P(X > line) for one player and line (line like 0.5, 1.5, 24.5). See p_over_v."""
    return float(p_over_v(mu, line, r))


def backtest(df, sport):
    """Walk-forward by season; rotation players only. Returns metrics and the fitted model on the last fold."""
    res, folds = {}, []
    base = df[(df["MIN"] > 0) & (df["exp_min"] >= MIN_FLOOR[sport]) & (df["gp_season"] >= 3)]
    pm = None
    for s in [x for x in TEST_SEASONS if x in base["SEASON"].unique()]:
        tr, te = df[df["SEASON"] < s], base[base["SEASON"] == s]
        if tr["SEASON"].nunique() < 1 or len(te) < 100:
            continue
        print(f"  props backtest {s}: train={len(tr)} test={len(te)}", flush=True)
        pm = PropModel(sport).fit(tr)
        p = pm.predict(te)
        p["SEASON"] = s
        folds.append(pd.concat([te[["PID", "NAME", "SEASON", "MIN"] + list(STATS[sport]) +
                                   [f"s_avg_{x}" for x in STATS[sport]] + [f"l10_{x}" for x in STATS[sport]] +
                                   ["exp_min", "s_min"]], p.drop(columns="SEASON")], axis=1))
    allf = pd.concat(folds)
    pm.fit_dispersion(allf, allf)
    rows = []
    full = allf
    for s, label in STATS[sport].items():
        rel = REL_MIN.get(sport, {}).get(s)
        allf = full[full[f"s_avg_{s}"].fillna(0) >= rel] if rel else full
        y = allf[s]
        rows.append({"stat": s, "label": label, "n": int(len(allf)),
                     "mae": float(np.mean(np.abs(y - allf[f"proj_{s}"]))),
                     "mae_season": float(np.mean(np.abs(y - allf[f"s_avg_{s}"].fillna(allf[f"proj_{s}"])))),
                     "mae_last10": float(np.mean(np.abs(y - allf[f"l10_{s}"].fillna(allf[f"proj_{s}"])))),
                     "bias": float(np.mean(allf[f"proj_{s}"] - y)), "dispersion": pm.disp[s],
                     **_over_brier(allf, s, pm.disp[s]),
                     "calibration": _calib(allf, s, pm.disp[s])})
    allf = full
    mins = {"mae": float(np.mean(np.abs(allf["MIN"] - allf["pmin"]))),
            "mae_last10": float(np.mean(np.abs(allf["MIN"] - allf["exp_min"])))}
    res = {"stats": rows, "minutes": mins, "seasons": sorted(int(x) for x in allf["SEASON"].unique()),
           "player_games": int(len(allf))}
    return res, pm


def _over_brier(allf, s, r):
    """Brier score of P(over) at the season-average line: model vs the same distribution centred on the
    season average (the fair comparison for low-count stats, where MAE rewards always predicting 0)."""
    sa = allf[f"s_avg_{s}"].fillna(allf[f"proj_{s}"])
    line = np.floor(sa.values) + 0.5
    y = (allf[s].values > line).astype(float)
    pm_ = p_over_v(allf[f"proj_{s}"].values, line, r)
    pb = p_over_v(sa.values, line, r)
    return {"brier": float(np.mean((pm_ - y) ** 2)), "brier_season": float(np.mean((pb - y) ** 2))}


def _calib(allf, s, r):
    """Over% calibration at a synthetic line = the player's season average rounded to x.5."""
    line = np.floor(allf[f"s_avg_{s}"].fillna(allf[f"proj_{s}"])) + 0.5
    p = p_over_v(allf[f"proj_{s}"].values, line.values, r)
    y = (allf[s].values > line.values).astype(float)
    bins = np.linspace(0, 1, 11)
    idx = np.clip(np.digitize(p, bins) - 1, 0, 9)
    out = []
    for b in range(10):
        m = idx == b
        if m.sum() >= 30:
            out.append({"predicted": round(float(p[m].mean()), 3), "actual": round(float(y[m].mean()), 3), "n": int(m.sum())})
    return out
