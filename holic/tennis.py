"""
Tennisholic: the NBAholic game model on ATP + WTA singles.

Tennis has no public box scores on ESPN (no serve / return stats) and no posted player props, so:
  * "team" form = a player's own results: game-win share season to date (shrunk toward last season),
    last 5 / 10 game shares and margins, MOV Elo, rest days, matches in the last 7 / 14 days, sets played
    in the last 3 days (fatigue), head-to-head, round, best-of-5, seed.
  * targets: game margin and total games; 70% ridge + 30% boosting, P(win) = Phi(margin / sigma) with sigma
    fit by log loss on a held-out year; every match is used from both players' sides so order can't leak.
  * "Match markets" replace player props: set-score odds, total games and game-handicap fair prices.
"""
from __future__ import annotations

import json
import sys
from collections import defaultdict, deque
from datetime import date, datetime, timezone

import numpy as np
import pandas as pd
from scipy.stats import norm
from sklearn.ensemble import HistGradientBoostingRegressor
from sklearn.linear_model import RidgeCV
from sklearn.pipeline import make_pipeline
from sklearn.preprocessing import StandardScaler

from sports import tennis as T
from .config import out_dir

ROUNDS = {"Qualifying 1st Round": 0, "Qualifying 2nd Round": 1, "Qualifying Final": 2, "Round 1": 3, "Group Stage": 4,
          "Round 2": 4, "Round 3": 5, "Round 4": 6, "Quarterfinal": 7, "Semifinal": 8, "Bronze Medal Match": 8, "Final": 9}
FEATS = ["d_elo", "d_gs_season", "d_gs_r5", "d_gs_r10", "d_mg_r10", "d_win_r10", "d_n_season", "d_rest", "d_m7", "d_m14",
         "d_sets3", "d_h2h", "d_seed", "d_streak", "bo5", "rnd", "qual", "a_elo", "b_elo", "a_gs_season", "b_gs_season"]
TFEATS = ["bo5", "rnd", "qual", "abs_d_elo", "a_tg_r10", "b_tg_r10", "a_gs_season", "b_gs_season", "abs_d_gs", "a_sets3",
          "b_sets3"]


def _r(x, n=3):
    return None if x is None or (isinstance(x, float) and np.isnan(x)) else round(float(x), n)


def features(m: pd.DataFrame):
    """Pre-match state for each match, sequentially (both players)."""
    m = m.sort_values(["tip_utc", "match_id"]).reset_index(drop=True)
    elo = defaultdict(lambda: 1500.0)
    hist = defaultdict(lambda: deque(maxlen=10))      # (date, gw, gl, won, sets)
    season = defaultdict(lambda: [0.0, 0.0, 0])        # (pid, year) -> games won, lost, matches
    h2h = defaultdict(int)
    streak = defaultdict(int)
    rows = []
    for r in m.itertuples(index=False):
        d = pd.Timestamp(r.date)
        yr = d.year
        f = {}
        for side, pid in (("a", r.p1), ("b", r.p2)):
            h = hist[pid]
            sw, sl, sn = season[(pid, yr)]
            pw, pl, pn = season[(pid, yr - 1)]
            prior = (pw + 1) / (pw + pl + 2) if pn else 0.47
            f[f"{side}_gs_season"] = (sw + 24 * prior) / (sw + sl + 24)
            f[f"{side}_n_season"] = sn
            last = list(h)
            for w in (5, 10):
                t = last[-w:]
                gw_ = sum(x[1] for x in t)
                gl_ = sum(x[2] for x in t)
                f[f"{side}_gs_r{w}"] = (gw_ + 12 * f[f"{side}_gs_season"]) / (gw_ + gl_ + 12)
            t = last[-10:]
            f[f"{side}_mg_r10"] = np.mean([x[1] - x[2] for x in t]) if t else 0.0
            f[f"{side}_win_r10"] = (sum(x[3] for x in t) + 2.5) / (len(t) + 5)
            f[f"{side}_tg_r10"] = np.mean([x[1] + x[2] for x in t]) if t else 21.0
            f[f"{side}_rest"] = min(30, (d - last[-1][0]).days) if last else 30
            f[f"{side}_m7"] = sum(1 for x in last if (d - x[0]).days <= 7)
            f[f"{side}_m14"] = sum(1 for x in last if (d - x[0]).days <= 14)
            f[f"{side}_sets3"] = sum(x[4] for x in last if (d - x[0]).days <= 3)
            f[f"{side}_elo"] = elo[pid]
            sd_ = r.seed1 if side == "a" else r.seed2
            f[f"{side}_seed"] = float(sd_) if sd_ is not None and not pd.isna(sd_) and float(sd_) > 0 else 64.0
            f[f"{side}_streak"] = streak[pid]
        f["h2h"] = h2h[(r.p1, r.p2)] - h2h[(r.p2, r.p1)]
        rows.append(f)
        if not r.done:
            continue
        gm = r.g1 - r.g2
        w1 = bool(r.w1)
        if w1 and gm <= 0:
            gm = 1
        if not w1 and gm >= 0:
            gm = -1
        e = 1 / (1 + 10 ** (-(elo[r.p1] - elo[r.p2]) / 400))
        k = 32 * (0.5 if r.retired else 1.0) * (1 + min(abs(gm), 10) / 10)
        elo[r.p1] += k * ((1.0 if w1 else 0.0) - e)
        elo[r.p2] -= k * ((1.0 if w1 else 0.0) - e)
        sets = r.s1 + r.s2
        hist[r.p1].append((d, r.g1, r.g2, int(w1), sets))
        hist[r.p2].append((d, r.g2, r.g1, int(not w1), sets))
        season[(r.p1, yr)][0] += r.g1; season[(r.p1, yr)][1] += r.g2; season[(r.p1, yr)][2] += 1
        season[(r.p2, yr)][0] += r.g2; season[(r.p2, yr)][1] += r.g1; season[(r.p2, yr)][2] += 1
        h2h[(r.p1, r.p2) if w1 else (r.p2, r.p1)] += 1
        streak[r.p1] = (max(streak[r.p1], 0) + 1) if w1 else (min(streak[r.p1], 0) - 1)
        streak[r.p2] = (max(streak[r.p2], 0) + 1) if not w1 else (min(streak[r.p2], 0) - 1)
    F = pd.DataFrame(rows)
    df = pd.concat([m, F], axis=1)
    for k in ("elo", "gs_season", "gs_r5", "gs_r10", "mg_r10", "win_r10", "n_season", "rest", "m7", "m14", "sets3",
              "seed", "streak"):
        df[f"d_{k}"] = df[f"a_{k}"] - df[f"b_{k}"]
    df["d_seed"] = -df["d_seed"]
    df["d_h2h"] = df["h2h"]
    df["bo5"] = df["bo5"].astype(int)
    df["rnd"] = df["round"].map(ROUNDS).fillna(3)
    df["qual"] = df["round"].str.startswith("Qual").astype(int)
    df["abs_d_elo"] = df["d_elo"].abs()
    df["abs_d_gs"] = df["d_gs_season"].abs()
    df["margin"] = np.where(df["w1"] & (df["g1"] <= df["g2"]), 1, np.where(~df["w1"] & (df["g1"] >= df["g2"]), -1, df["g1"] - df["g2"]))
    df["total"] = df["g1"] + df["g2"]
    df["year"] = pd.to_datetime(df["date"]).dt.year
    cols = list(dict.fromkeys(FEATS + TFEATS))
    df[cols] = df[cols].astype(float).fillna(0.0)
    return df, dict(elo)


def flip(df):
    f = df.copy()
    for c in [c for c in df.columns if c.startswith("d_")]:
        f[c] = -df[c]
    for k in ("elo", "gs_season", "tg_r10", "sets3"):
        f[f"a_{k}"], f[f"b_{k}"] = df[f"b_{k}"], df[f"a_{k}"]
    f["margin"] = -df["margin"]
    return f


class TModel:
    def fit(self, df, ref_year):
        both = pd.concat([df, flip(df)], ignore_index=True)
        w = 0.85 ** (ref_year - 1 - both["year"]).clip(lower=0)
        self.m = {}
        for tgt, feats, sym in (("margin", FEATS, True), ("total", TFEATS, False)):
            data = both if sym else df
            ww = w if sym else 0.85 ** (ref_year - 1 - df["year"]).clip(lower=0)
            r = make_pipeline(StandardScaler(), RidgeCV(alphas=np.logspace(-1, 4, 30))).fit(data[feats], data[tgt], ridgecv__sample_weight=ww)
            g = HistGradientBoostingRegressor(max_iter=300, learning_rate=0.04, max_depth=4, min_samples_leaf=80,
                                              l2_regularization=1.0, random_state=0).fit(data[feats], data[tgt], sample_weight=ww)
            self.m[tgt] = (r, g, feats)
        res = df["margin"] - self.pred(df)["margin"]
        self.sd_total = float(np.std(df["total"] - self.pred(df)["total"]))
        self.sd_margin = float(np.std(res))
        return self

    def pred(self, df):
        out = pd.DataFrame(index=df.index)
        for tgt, (r, g, feats) in self.m.items():
            out[tgt] = 0.7 * r.predict(df[feats]) + 0.3 * g.predict(df[feats])
        if "sigma" in self.__dict__:
            out["p1"] = norm.cdf(out["margin"] / np.where(df["bo5"] == 1, self.sigma5, self.sigma))
        return out

    def fit_sigma(self, df):
        p = self.pred(df)["margin"].values
        y = (df["margin"] > 0).astype(float).values
        best = {}
        for b in (0, 1):
            msk = df["bo5"].values == b
            if msk.sum() < 30:
                continue
            bl, bs = np.inf, 5.0
            for s in np.arange(2.0, 12.0, 0.05):
                q = np.clip(norm.cdf(p[msk] / s), 1e-4, 1 - 1e-4)
                ll = -np.mean(y[msk] * np.log(q) + (1 - y[msk]) * np.log(1 - q))
                if ll < bl:
                    bl, bs = ll, s
            best[b] = bs
        self.sigma = best.get(0, 5.0)
        self.sigma5 = best.get(1, self.sigma * 1.2)
        return self


def fit_full(train, ref_year):
    yrs = sorted(train["year"].unique())
    ho = yrs[-1] if len(yrs) > 1 else None
    tm = TModel()
    if ho is not None:
        tm.fit(train[train["year"] < ho], ho)
        tm.fit_sigma(train[train["year"] == ho])
        s, s5 = tm.sigma, tm.sigma5
    else:
        s, s5 = 5.0, 6.0
    tm = TModel().fit(train, ref_year)
    tm.sigma, tm.sigma5 = s, s5
    return tm


def metrics(y, p, ym, pm, yt, pt):
    p = np.clip(p, 1e-4, 1 - 1e-4)
    return {"games": int(len(y)), "win_accuracy": float(np.mean((p > 0.5) == (y == 1))),
            "log_loss": float(-np.mean(y * np.log(p) + (1 - y) * np.log(1 - p))), "brier": float(np.mean((p - y) ** 2)),
            "margin_mae": float(np.mean(np.abs(ym - pm))), "total_mae": float(np.mean(np.abs(yt - pt)))}


def set_probs(p, bo5):
    """Per-set win probability q from match probability p (independent sets), then set-score odds."""
    lo, hi = 1e-4, 1 - 1e-4
    for _ in range(60):
        q = (lo + hi) / 2
        pm = q ** 3 * (1 + 3 * (1 - q) + 6 * (1 - q) ** 2) if bo5 else q * q * (3 - 2 * q)
        lo, hi = (q, hi) if pm < p else (lo, q)
    q = (lo + hi) / 2
    if bo5:
        return {"3-0": q ** 3, "3-1": 3 * q ** 3 * (1 - q), "3-2": 6 * q ** 3 * (1 - q) ** 2,
                "2-3": 6 * (1 - q) ** 3 * q ** 2, "1-3": 3 * (1 - q) ** 3 * q, "0-3": (1 - q) ** 3}
    return {"2-0": q * q, "2-1": 2 * q * q * (1 - q), "1-2": 2 * (1 - q) ** 2 * q, "0-2": (1 - q) ** 2}


def fair(p):
    if not (0.01 < p < 0.99):
        return None
    return int(round(-100 * p / (1 - p))) if p >= 0.5 else int(round(100 * (1 - p) / p))


def run():
    out = out_dir("tennis")
    allm, info, preds, teams_rows, bt_rows, results, markets = [], {}, [], [], [], [], []
    cal_all = []
    per = []
    today = date.today().isoformat()
    for tour in ("atp", "wta"):
        m, inf = T.load_matches(tour)
        info.update(inf)
        df, elo = features(m)
        done = df[df["done"]].copy()
        # walk-forward by year
        for yr in (2025, 2026):
            tr, te = done[done["year"] < yr], done[done["year"] == yr]
            if len(tr) < 500 or te.empty:
                continue
            tm = fit_full(tr, yr)
            p = tm.pred(te)
            y = (te["margin"] > 0).astype(float).values
            met = metrics(y, p["p1"].values, te["margin"].values, p["margin"].values, te["total"].values, p["total"].values)
            ep = 1 / (1 + 10 ** (-te["d_elo"].values / 400))
            base = metrics(y, ep, te["margin"].values, np.zeros(len(te)), te["total"].values, np.full(len(te), tr["total"].mean()))
            rd = te["rnd"].values
            per.append({"season": f"{tour.upper()} {yr}", "train_games": int(len(tr)), "ensemble": met,
                        "ridge": met, "gbm": met, "elo_baseline": base, "total_baseline_mae": base["total_mae"],
                        "home_win_rate": float(np.mean(y))})
            cal_all.append(pd.DataFrame({"p": p["p1"].values, "y": y, "d": te["date"].values}))
        # live model
        tm = fit_full(done, 2027)
        fut = df[~df["done"] & (df["date"] >= (pd.Timestamp(today) - pd.Timedelta(days=1)).strftime("%Y-%m-%d"))]
        if len(fut):
            pr = tm.pred(fut)
            for i, r in fut.iterrows():
                pm_, pt_, p1 = float(pr.at[i, "margin"]), float(pr.at[i, "total"]), float(pr.at[i, "p1"])
                bo5 = bool(r["bo5"])
                sp = set_probs(p1, bo5)
                lines = [l + 0.5 for l in (range(33, 42) if bo5 else range(18, 26))]
                tot = [{"line": l, "p_over": _r(1 - norm.cdf(l, pt_, tm.sd_total)), "fair_over": fair(1 - norm.cdf(l, pt_, tm.sd_total))} for l in lines]
                hcap = [{"line": l, "p_cover": _r(1 - norm.cdf(-l, pm_, tm.sd_margin)), "fair": fair(1 - norm.cdf(-l, pm_, tm.sd_margin))}
                        for l in (-5.5, -4.5, -3.5, -2.5, -1.5, 1.5, 2.5, 3.5, 4.5, 5.5)]
                g = {"game_id": r["match_id"], "date": r["date"], "tipoff_utc": r["tip_utc"], "arena": r["court"] or r["venue"],
                     "label": f'{r["event"]} · {r["round"]}', "league": tour, "home": r["p1"], "away": r["p2"], "neutral": True,
                     "pred_margin": _r(pm_, 2), "pred_total": _r(pt_, 2), "home_win_prob": _r(p1),
                     "proj_home_pts": _r((pt_ + pm_) / 2, 1), "proj_away_pts": _r((pt_ - pm_) / 2, 1),
                     "injuries": {"home": [], "away": []}, "bo5": bo5,
                     "factors": {"net_diff": _r(r["d_gs_season"] * 100, 1), "adj_net_diff": _r(r["d_gs_r10"] * 100, 1),
                                 "net_last10_diff": _r(r["d_mg_r10"], 2), "elo_diff": _r(r["d_elo"], 0), "hca": 0,
                                 "home_rest": int(r["a_rest"]), "away_rest": int(r["b_rest"]), "home_b2b": False, "away_b2b": False,
                                 "exp_margin": None, "exp_total": None, "home_gp": int(r["a_n_season"]), "away_gp": int(r["b_n_season"]),
                                 "injury_swing": 0, "stats": [
                                     {"label": "Matches last 14 days", "home": int(r["a_m14"]), "away": int(r["b_m14"])},
                                     {"label": "Sets in last 3 days", "home": int(r["a_sets3"]), "away": int(r["b_sets3"])},
                                     {"label": "Head-to-head edge", "home": int(r["h2h"]), "away": -int(r["h2h"])}]},
                     "market": None}
                preds.append(g)
                markets.append({"game_id": g["game_id"], "date": g["date"], "tour": tour, "event": r["event"], "round": r["round"],
                                "p1": r["p1"], "p2": r["p2"], "p1_win": _r(p1), "fair_p1": fair(p1), "fair_p2": fair(1 - p1),
                                "sets": {k: _r(v) for k, v in sp.items()}, "total": _r(pt_, 1), "margin": _r(pm_, 2),
                                "totals": tot, "handicap": hcap, "bo5": bo5,
                                "sd_total": _r(tm.sd_total, 2), "sd_margin": _r(tm.sd_margin, 2)})
        # player table: recent form
        recent = done[pd.to_datetime(done["date"]) >= pd.Timestamp(today) - pd.Timedelta(days=365)]
        stats = defaultdict(lambda: {"w": 0, "l": 0, "gw": 0, "gl": 0, "form": []})
        for r in recent.itertuples():
            for pid, gw, gl, won, opp in ((r.p1, r.g1, r.g2, r.w1, r.p2), (r.p2, r.g2, r.g1, not r.w1, r.p1)):
                s = stats[pid]
                s["w" if won else "l"] += 1
                s["gw"] += gw
                s["gl"] += gl
                s["form"].append({"d": pd.Timestamp(r.date).strftime("%m/%d"), "opp": inf.get(opp, {}).get("short", opp), "h": 1,
                                  "adj": float(gw - gl), "pm": float(gw - gl)})
        for pid, s in stats.items():
            n = s["w"] + s["l"]
            if n < 15:
                continue
            teams_rows.append({"team": pid, "abbr": inf.get(pid, {}).get("short"), "name": inf.get(pid, {}).get("name"),
                               "league": tour, "gp": n, "w": s["w"], "l": s["l"], "d": 0,
                               "adj_net": _r((s["gw"] - s["gl"]) / n, 2), "net_last10": _r(np.mean([x["pm"] for x in s["form"][-10:]]), 2),
                               "sos": None, "elo": _r(elo.get(pid), 0), "streak": 0, "form": s["form"][-10:],
                               "gs": _r(100 * s["gw"] / max(s["gw"] + s["gl"], 1), 1), "winp": _r(100 * s["w"] / n, 1),
                               "tg": _r((s["gw"] + s["gl"]) / n, 1)})
    cal = pd.concat(cal_all)
    y, p = cal["y"].values, cal["p"].values
    o = metrics(y, p, np.zeros(1), np.zeros(1), np.zeros(1), np.zeros(1))
    o["margin_mae"] = float(np.mean([r["ensemble"]["margin_mae"] for r in per]))
    o["total_mae"] = float(np.mean([r["ensemble"]["total_mae"] for r in per]))
    bins = np.linspace(0, 1, 11)
    cal["b"] = pd.cut(cal["p"], bins, include_lowest=True)
    calib = cal.groupby("b", observed=True).agg(predicted=("p", "mean"), actual=("y", "mean"), games=("y", "size")).reset_index(drop=True)
    res = [{"d": str(d), "p": round(float(pp), 3), "y": int(yy), "dr": 0} for d, pp, yy in sorted(zip(cal["d"], p, y))]
    write = lambda n, o_: (out / n).write_text(json.dumps(o_, default=str, separators=(",", ":")))
    write("backtest.json", {"per_season": per, "overall": o, "overall_no_players": None,
                            "calibration": calib.to_dict("records"), "results": res[-1500:]})
    write("market.json", {})
    write("predictions.json", sorted(preds, key=lambda g: g["tipoff_utc"] or ""))
    write("teams.json", sorted(teams_rows, key=lambda r: -(r["elo"] or 0)))
    write("props.json", {"players": [], "dates": sorted(set(m_["date"] for m_ in markets)), "markets": markets})
    write("props_backtest.json", {})
    write("injuries.json", [])
    ids = set(g["home"] for g in preds) | set(g["away"] for g in preds) | set(r["team"] for r in teams_rows)
    tmeta = {}
    for pid in ids:
        i = info.get(pid, {})
        nmx = i.get("name", "")
        ini = "".join(w[0] for w in nmx.split()[:2]) if nmx else "?"
        tmeta[pid] = {"abbr": i.get("short") or nmx, "name": nmx, "short": nmx, "ini": ini, "country": i.get("country")}
    meta = {"sport": "tennis", "brand": "Tennisholic", "label": "Tennis", "unit": "games", "draws": False,
            "season": "2026", "data_through": str(max(r["d"] for r in res)),
            "updated_utc": datetime.now(timezone.utc).isoformat(timespec="seconds"), "minutes_label": "Matches",
            "has_minutes": False, "lean_spread": 99, "lean_total": 99, "sigma": None,
            "team_cols": [{"key": "winp", "label": "Win %"}, {"key": "gs", "label": "Games won %"}, {"key": "tg", "label": "Games / match"}],
            "prop_stats": {}, "teams": tmeta, "logo_files": [], "injury_source": None, "hide_injuries": True,
            "training_games": int(sum(r["train_games"] for r in per[-2:])), "leagues": {"atp": "ATP", "wta": "WTA"},
            "read_only": True}
    write("meta.json", meta)
    print("tennis", len(preds), "upcoming;", o)


if __name__ == "__main__":
    run()
    import os
    if os.environ.get("ODDS_API_KEY"):
        from . import booklines
        booklines.tennis()
