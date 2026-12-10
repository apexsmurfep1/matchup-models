"""Margin and total models, walk-forward backtest, win probability (NBAholic model.py, per sport).

70% Ridge + 30% gradient boosting for margin and total; P(home win) = Phi(margin / sigma) with sigma fit by
log loss on a held-out season. Recent seasons weighted higher (0.85 ** seasons_ago).
Soccer: home / draw / away from independent Poisson goals with means (total +/- margin) / 2 and a fitted
draw inflation, since a draw is a result of its own.
"""
from __future__ import annotations

import numpy as np
import pandas as pd
from scipy.stats import norm, poisson
from sklearn.ensemble import HistGradientBoostingRegressor
from sklearn.linear_model import RidgeCV
from sklearn.pipeline import make_pipeline
from sklearn.preprocessing import StandardScaler

from .config import CFG, TEST_SEASONS
from .features import margin_features, total_features

ENSEMBLE_WEIGHTS = {"ridge": 0.7, "gbm": 0.3}


def _make_models(n):
    leaf = max(20, min(80, n // 60))
    return {"ridge": make_pipeline(StandardScaler(), RidgeCV(alphas=np.logspace(-1, 4, 30))),
            "gbm": HistGradientBoostingRegressor(max_iter=400, learning_rate=0.03, max_depth=4, min_samples_leaf=leaf,
                                                 l2_regularization=1.0, random_state=0)}


def three_way(margin, total, draw_k=1.0, maxg=10):
    """P(home), P(draw), P(away) from Poisson goals; draw_k inflates the diagonal (renormalised)."""
    margin, total = np.atleast_1d(margin), np.atleast_1d(total)
    lh = np.clip((total + margin) / 2, 0.12, None)
    la = np.clip((total - margin) / 2, 0.12, None)
    g = np.arange(maxg + 1)
    ph = poisson.pmf(g[None, :], lh[:, None])
    pa = poisson.pmf(g[None, :], la[:, None])
    joint = ph[:, :, None] * pa[:, None, :]
    hw = np.tril(np.ones((maxg + 1, maxg + 1)), -1)
    pw = (joint * hw).sum((1, 2))
    pd_ = np.einsum("nii->n", joint) * draw_k
    pl = (joint * hw.T).sum((1, 2))
    s = pw + pd_ + pl
    return pw / s, pd_ / s, pl / s


def _fit_sigma(pm, won):
    a, b, st = CFG.sigma_grid
    best, bl = a, np.inf
    for s in np.arange(a, b + 1e-9, st):
        p = np.clip(norm.cdf(pm / s), 1e-4, 1 - 1e-4)
        ll = -np.mean(won * np.log(p) + (1 - won) * np.log(1 - p))
        if ll < bl:
            best, bl = float(s), ll
    return best


def _fit_draw_k(pm, pt, y):
    best, bl = 1.0, np.inf
    for k in np.arange(0.8, 1.5, 0.02):
        w, d, l = three_way(pm, pt, k)
        P = np.stack([w, d, l], 1)
        idx = np.where(y > 0, 0, np.where(y == 0, 1, 2))
        ll = -np.mean(np.log(np.clip(P[np.arange(len(y)), idx], 1e-6, 1)))
        if ll < bl:
            best, bl = float(k), ll
    return best


class GameModel:
    def __init__(self, sport, use_players=True):
        mf, tf = margin_features(sport), total_features(sport)
        if not use_players:
            mf = [f for f in mf if "miss" not in f and "lineup" not in f]
            tf = [f for f in tf if "miss" not in f and "lineup" not in f]
        self.sport = sport
        self.targets = {"margin": mf, "total": tf}
        self.models = {}
        self.sigma_margin = 10.0
        self.sigma_total = 10.0
        self.draw_k = 1.0

    def _fit_models(self, df, ref):
        w = CFG.season_weight_decay ** (ref - 1 - df["SEASON"]).clip(lower=0).values
        out = {}
        for tgt, feats in self.targets.items():
            X, y = df[feats], df[tgt].clip(-CFG.margin_cap * 1.5, None) if tgt == "margin" else df[tgt]
            if tgt == "margin":
                y = df[tgt].clip(-CFG.margin_cap * 1.5, CFG.margin_cap * 1.5)
            fitted = {}
            for name, m in _make_models(len(df)).items():
                kw = {"ridgecv__sample_weight": w} if name == "ridge" else {"sample_weight": w}
                fitted[name] = m.fit(X, y, **kw)
            out[tgt] = fitted
        return out

    def fit(self, df, ref):
        seasons = sorted(df["SEASON"].unique())
        ho = next((s for s in reversed(seasons) if (df["SEASON"] == s).sum() >= CFG.holdout_min), None)
        if ho is not None and ho != seasons[0]:
            self.models = self._fit_models(df[df["SEASON"] < ho], ref=ho)
            h = df[df["SEASON"] == ho]
            pr = self.predict(h)
            self.sigma_margin = _fit_sigma(pr["margin"].values, (h["margin"] > 0).values.astype(float))
            self.sigma_total = float(np.std(h["total"] - pr["total"]))
            if CFG.draws:
                self.draw_k = _fit_draw_k(pr["margin"].values, pr["total"].values, h["margin"].values)
        self.models = self._fit_models(df, ref=ref)
        return self

    def predict(self, df, components=False):
        out = pd.DataFrame(index=df.index)
        for tgt, feats in self.targets.items():
            preds = {n: m.predict(df[feats]) for n, m in self.models[tgt].items()}
            out[tgt] = sum(ENSEMBLE_WEIGHTS[n] * p for n, p in preds.items())
            if components:
                for n, p in preds.items():
                    out[f"{tgt}_{n}"] = p
        if CFG.draws:
            w, d, l = three_way(out["margin"].values, out["total"].values, self.draw_k)
            out["home_win_prob"], out["draw_prob"], out["away_win_prob"] = w, d, l
        else:
            out["home_win_prob"] = norm.cdf(out["margin"] / self.sigma_margin)
        return out


def training_frame(m: pd.DataFrame, sport) -> pd.DataFrame:
    df = m[(m["COMPLETED"] == 1)].copy()
    if sport == "cfb":   # FBS vs FBS only (the FCS side has too few games to rate)
        df = df[(df["h_gp"] + df["a_gp"] > 0)]
    feats = list(dict.fromkeys(margin_features(sport) + total_features(sport)))
    return df.dropna(subset=feats + ["margin", "total"])


def _metrics(ym, yt, pm, pt, pw, pdraw=None):
    if pdraw is None:
        win = (ym > 0).astype(float)
        p = np.clip(pw, 1e-4, 1 - 1e-4)
        out = {"games": int(len(ym)), "margin_mae": float(np.mean(np.abs(ym - pm))),
               "win_accuracy": float(np.mean((p > 0.5) == (win == 1))),
               "log_loss": float(-np.mean(win * np.log(p) + (1 - win) * np.log(1 - p))),
               "brier": float(np.mean((p - win) ** 2))}
    else:
        pa = 1 - pw - pdraw
        P = np.stack([pw, pdraw, pa], 1)
        idx = np.where(ym > 0, 0, np.where(ym == 0, 1, 2))
        Y = np.eye(3)[idx]
        out = {"games": int(len(ym)), "margin_mae": float(np.mean(np.abs(ym - pm))),
               "win_accuracy": float(np.mean(P.argmax(1) == idx)),
               "log_loss": float(-np.mean(np.log(np.clip(P[np.arange(len(ym)), idx], 1e-6, 1)))),
               "brier": float(np.mean(((P - Y) ** 2).sum(1)))}
    if pt is not None:
        out["total_mae"] = float(np.mean(np.abs(yt - pt)))
    return out


def walk_forward_backtest(m, sport, use_players=True):
    data = training_frame(m, sport)
    per, allp = [], []
    for s in [x for x in TEST_SEASONS if x in data["SEASON"].unique()]:
        tr, te = data[data["SEASON"] < s], data[data["SEASON"] == s]
        if len(tr) < 200 or te.empty:
            continue
        print(f"  backtest {s}: train={len(tr)} test={len(te)}", flush=True)
        gm = GameModel(sport, use_players).fit(tr, ref=s)
        p = gm.predict(te, components=True).add_prefix("pred_")
        p["sigma"] = gm.sigma_margin
        p = pd.concat([te[["GAME_ID", "GAME_DATE", "SEASON", "h_TEAM", "a_TEAM", "margin", "total", "elo_diff",
                           "lg_total"]], p], axis=1)
        allp.append(p)
        ym, yt = te["margin"].values, te["total"].values
        pdraw = p["pred_draw_prob"].values if CFG.draws else None
        row = {"season": f"{s}-{str(s + 1)[-2:]}" if sport != "cfb" else str(s), "train_games": int(len(tr)),
               "ensemble": _metrics(ym, yt, p["pred_margin"].values, p["pred_total"].values,
                                    p["pred_home_win_prob"].values, pdraw)}
        for comp in ("ridge", "gbm"):
            if CFG.draws:
                w, d, _ = three_way(p[f"pred_margin_{comp}"].values, p["pred_total"].values, gm.draw_k)
                row[comp] = _metrics(ym, yt, p[f"pred_margin_{comp}"].values, p[f"pred_total_{comp}"].values, w, d)
            else:
                row[comp] = _metrics(ym, yt, p[f"pred_margin_{comp}"].values, p[f"pred_total_{comp}"].values,
                                     norm.cdf(p[f"pred_margin_{comp}"].values / gm.sigma_margin))
        ep = 1 / (1 + 10 ** (-te["elo_diff"].values / 400))
        if CFG.draws:
            dr = float(np.mean(tr["margin"] == 0))
            row["elo_baseline"] = _metrics(ym, yt, (ep - 0.5) * 2, None, ep * (1 - dr), np.full(len(ep), dr))
        else:
            row["elo_baseline"] = _metrics(ym, yt, (ep - 0.5) * 2 * gm.sigma_margin * 0.8, None, ep)
        row["total_baseline_mae"] = float(np.mean(np.abs(yt - te["lg_total"].values)))
        row["home_win_rate"] = float(np.mean(ym > 0))
        per.append(row)
    preds = pd.concat(allp, ignore_index=True)
    pdraw = preds["pred_draw_prob"].values if CFG.draws else None
    overall = _metrics(preds["margin"].values, preds["total"].values, preds["pred_margin"].values,
                       preds["pred_total"].values, preds["pred_home_win_prob"].values, pdraw)
    bins = np.linspace(0, 1, 11)
    preds["bin"] = pd.cut(preds["pred_home_win_prob"], bins, include_lowest=True)
    cal = preds.groupby("bin", observed=True).agg(predicted=("pred_home_win_prob", "mean"),
                                                   actual=("margin", lambda x: float(np.mean(x > 0))),
                                                   games=("margin", "size")).reset_index(drop=True)
    preds = preds.drop(columns="bin")
    return {"per_season": per, "overall": overall, "calibration": cal.to_dict("records"), "predictions": preds}
