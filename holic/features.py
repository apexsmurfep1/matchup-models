"""
Feature engineering, ported from NBAholic (nbamodel/features.py) and generalised per sport.

Every feature on a game row uses only information available before the game: stats are computed as
post-game state on completed games, then shifted one game forward within each team-season (and
forward-filled onto upcoming games).
"""
from __future__ import annotations

import numpy as np
import pandas as pd

from .box import ROLL_STATS, SPORT_STATS
from .config import CFG

ROLL_WINDOWS = [5, 10]


# --------------------------------------------------------------------------- schedule context
def add_schedule_context(tg: pd.DataFrame) -> pd.DataFrame:
    tg = tg.sort_values(["TEAM", "GAME_DATE", "GAME_ID"]).reset_index(drop=True)
    g = tg.groupby("TEAM")
    prev_date = g["GAME_DATE"].shift(1)
    prev_season = g["SEASON"].shift(1)
    new_season = prev_season.isna() | (prev_season != tg["SEASON"])
    days = (tg["GAME_DATE"] - prev_date).dt.days
    tg["rest_days"] = (days - 1).clip(lower=0, upper=10).where(~new_season, 10)
    tg["b2b"] = ((days == 1) & ~new_season).astype(int)
    g7 = np.zeros(len(tg), dtype=int)
    for _, idx in tg.groupby("TEAM").indices.items():
        d = tg.loc[idx, "GAME_DATE"].values.astype("datetime64[D]").astype(np.int64)
        left = np.searchsorted(d, d - 7, side="left")
        g7[idx] = np.arange(len(d)) - left
    tg["games_last7"] = g7
    return tg


# --------------------------------------------------------------------------- season-to-date + rolling
def _season_priors(tg, stats, carry):
    done = tg[tg["COMPLETED"] == 1]
    team_season = done.groupby(["TEAM", "SEASON"])[stats].mean()
    league = done.groupby("SEASON")[stats].mean()
    pairs = tg[["TEAM", "SEASON"]].drop_duplicates()
    out = []
    for team, season in pairs.itertuples(index=False):
        lg_prev = league.loc[season - 1] if season - 1 in league.index else league.loc[season] if season in league.index else league.iloc[-1]
        if (team, season - 1) in team_season.index:
            prior = lg_prev + carry * (team_season.loc[(team, season - 1)] - lg_prev)
        else:
            # newcomers (promoted clubs, new FBS programs) start below average on margin-type stats
            prior = lg_prev.copy()
            for k, v in CFG.newcomer_prior.items():
                if k in prior.index:
                    prior[k] = prior[k] + v
        out.append(pd.Series(prior.fillna(lg_prev).values, index=stats, name=(team, season)))
    pri = pd.DataFrame(out)
    pri.index = pd.MultiIndex.from_tuples(pri.index, names=["TEAM", "SEASON"])
    return pri


def _lag(tg, post, keys=("TEAM", "SEASON")):
    tmp = pd.concat([tg[list(keys)], post], axis=1)
    shifted = tmp.groupby(list(keys))[list(post.columns)].shift(1)
    return pd.concat([tg[list(keys)], shifted], axis=1).groupby(list(keys))[list(post.columns)].ffill()


def add_form_features(tg: pd.DataFrame, sport: str) -> pd.DataFrame:
    stats, rolls = SPORT_STATS[sport], ROLL_STATS[sport]
    tg = tg.sort_values(["TEAM", "GAME_DATE", "GAME_ID"]).reset_index(drop=True)
    pri = _season_priors(tg, stats, CFG.season_carryover)
    prior = pri.reindex(pd.MultiIndex.from_frame(tg[["TEAM", "SEASON"]])).reset_index(drop=True)
    done = tg["COMPLETED"] == 1
    keys = [tg["TEAM"], tg["SEASON"]]
    K = CFG.prior_games
    post = {"gp": done.astype(int).groupby(keys).cumsum().where(done)}
    for s in stats:
        val = tg[s].where(done)
        csum = val.fillna(0).groupby(keys).cumsum()
        cnt = val.notna().astype(int).groupby(keys).cumsum()
        post[f"s_{s}"] = ((csum + K * prior[s]) / (cnt + K)).where(done)
    for w in ROLL_WINDOWS:
        for s in rolls:
            val = tg[s].where(done)
            rsum = val.groupby(keys).transform(lambda x: x.rolling(w, min_periods=1).sum())
            rcnt = val.notna().astype(int).groupby(keys).transform(lambda x: x.rolling(w, min_periods=1).sum())
            post[f"r{w}_{s}"] = ((rsum + (w - rcnt).clip(lower=0) * prior[s]) / w).where(done)
    streak = np.full(len(tg), np.nan)
    for _, idx in tg.groupby(["TEAM", "SEASON"]).indices.items():
        cur = 0
        for i in idx:
            if tg.at[i, "COMPLETED"] == 1:
                m = tg.at[i, "margin"]
                if m > 0:
                    cur = cur + 1 if cur >= 0 else 1
                elif m < 0:
                    cur = cur - 1 if cur <= 0 else -1
                else:
                    cur = 0
                streak[i] = cur
    post["streak"] = pd.Series(streak).where(done)
    for side, flag in (("home", 1), ("road", 0)):
        val = tg["net"].where(done & (tg["HOME"] == flag))
        post[f"{side}_net_sum"] = val.fillna(0).groupby(keys).cumsum().where(done)
        post[f"{side}_n"] = val.notna().astype(int).groupby(keys).cumsum().where(done)
    post = pd.DataFrame(post)
    pre = _lag(tg, post)
    pre["gp"] = pre["gp"].fillna(0)
    pre["streak"] = pre["streak"].fillna(0)
    for s in stats:
        pre[f"s_{s}"] = pre[f"s_{s}"].fillna(prior[s])
    for w in ROLL_WINDOWS:
        for s in rolls:
            pre[f"r{w}_{s}"] = pre[f"r{w}_{s}"].fillna(prior[s])
    for c in ("home_net_sum", "home_n", "road_net_sum", "road_n"):
        pre[c] = pre[c].fillna(0)
    is_home = tg["HOME"] == 1
    ssum = np.where(is_home, pre["home_net_sum"], pre["road_net_sum"])
    sn = np.where(is_home, pre["home_n"], pre["road_n"])
    pre["split_net"] = (ssum + K * pre["s_net"]) / (sn + K) - pre["s_net"]
    pre = pre.drop(columns=["home_net_sum", "home_n", "road_net_sum", "road_n"])
    return pd.concat([tg, pre], axis=1)


# --------------------------------------------------------------------------- league environment + opponent adjustment
def league_environment(tg: pd.DataFrame) -> pd.DataFrame:
    games = tg[tg["HOME"] == 1][["GAME_ID", "GAME_DATE", "SEASON", "NEUTRAL", "COMPLETED", "margin", "pace", "ortg",
                                 "drtg", "pts", "opp_pts", "LEAGUE"]]
    games = games.sort_values(["GAME_DATE", "GAME_ID"]).reset_index(drop=True)
    out = []
    for _, g in games.groupby("LEAGUE"):
        g = g.copy()
        done = g["COMPLETED"] == 1
        hm = g["margin"].where(done & (g["NEUTRAL"] == 0))
        w = CFG.env_window
        g["lg_hca"] = hm.shift(1).rolling(w, min_periods=w // 5).mean().ffill().fillna(CFG.default_hca)
        g["lg_pace"] = g["pace"].where(done).shift(1).rolling(w, min_periods=w // 5).mean().ffill().bfill()
        lo = ((g["ortg"] + g["drtg"]) / 2).where(done)
        g["lg_ortg"] = lo.shift(1).rolling(w, min_periods=w // 5).mean().ffill().bfill()
        total = (g["pts"] + g["opp_pts"]).where(done)
        g["lg_total"] = total.shift(1).rolling(w // 4, min_periods=20).mean().ffill().bfill()
        sm = total.groupby(g["SEASON"]).mean()
        g["lg_total_drift"] = g["lg_total"] - g["SEASON"].map(lambda s: sm.get(s - 1, sm.get(s)))
        out.append(g)
    games = pd.concat(out)
    return games[["GAME_ID", "lg_hca", "lg_pace", "lg_ortg", "lg_total", "lg_total_drift"]]


def add_opponent_adjustment(tg: pd.DataFrame, env: pd.DataFrame) -> pd.DataFrame:
    tg = tg.merge(env[["GAME_ID", "lg_hca"]], on="GAME_ID", how="left")
    opp_pre = tg[["GAME_ID", "TEAM", "s_net"]].rename(columns={"TEAM": "OPP", "s_net": "opp_pre_net"})
    tg = tg.merge(opp_pre, on=["GAME_ID", "OPP"], how="left")
    tg["opp_pre_net"] = tg["opp_pre_net"].fillna(CFG.newcomer_prior.get("net", 0))
    tg = tg.sort_values(["TEAM", "GAME_DATE", "GAME_ID"]).reset_index(drop=True)
    sign = np.where(tg["NEUTRAL"] == 1, 0, np.where(tg["HOME"] == 1, 1, -1))
    done = tg["COMPLETED"] == 1
    adj_game = (tg["net"].clip(-CFG.margin_cap, CFG.margin_cap) - sign * tg["lg_hca"] + tg["opp_pre_net"]).where(done)
    tg["adj_game"] = adj_game
    keys = [tg["TEAM"], tg["SEASON"]]
    K = CFG.prior_games
    cnt = adj_game.notna().astype(int).groupby(keys).cumsum()
    prior_net = tg.groupby(["TEAM", "SEASON"])["s_net"].transform("first")
    post = pd.DataFrame({
        "s_adj_net": ((adj_game.fillna(0).groupby(keys).cumsum() + K * prior_net) / (cnt + K)).where(done),
        "s_sos": (tg["opp_pre_net"].where(done).fillna(0).groupby(keys).cumsum() / (cnt + K)).where(done),
    })
    pre = _lag(tg, post)
    tg["s_adj_net"] = pre["s_adj_net"].fillna(prior_net)
    tg["s_sos"] = pre["s_sos"].fillna(0)
    return tg.drop(columns=["lg_hca"])


# --------------------------------------------------------------------------- Elo (margin of victory)
def compute_elo(tg: pd.DataFrame):
    games = tg[tg["HOME"] == 1].sort_values(["GAME_DATE", "GAME_ID"])
    elo, last, out = {}, {}, []
    start = CFG.elo_start
    for r in games.itertuples(index=False):
        h, a = r.TEAM, r.OPP
        for t in (h, a):
            if t not in elo:
                elo[t] = start.get("new", 1500.0)
            elif last.get(t) != r.SEASON:
                elo[t] = 1500 + CFG.elo_carryover * (elo[t] - 1500)
            last[t] = r.SEASON
        out.append((r.GAME_ID, h, elo[h]))
        out.append((r.GAME_ID, a, elo[a]))
        if r.COMPLETED != 1:
            continue
        hadv = 0 if r.NEUTRAL else CFG.elo_home
        diff = elo[h] + hadv - elo[a]
        exp_h = 1 / (1 + 10 ** (-diff / 400))
        mov = r.margin
        res = 1.0 if mov > 0 else 0.0 if mov < 0 else 0.5
        wd = diff if mov > 0 else -diff
        mult = ((abs(mov) + CFG.elo_mov_add) ** 0.8) / (CFG.elo_mov_div + 0.006 * wd) if mov != 0 else 1.0
        d = CFG.elo_k * mult * (res - exp_h)
        elo[h] += d
        elo[a] -= d
    e = pd.DataFrame(out, columns=["GAME_ID", "TEAM", "elo"])
    cur = pd.DataFrame(sorted(elo.items()), columns=["TEAM", "elo_now"])
    return tg.merge(e, on=["GAME_ID", "TEAM"], how="left"), cur


# --------------------------------------------------------------------------- matchup rows (home perspective)
def team_features(sport):
    return (["miss_min", "miss_val", "lineup_val", "gp", "streak", "split_net", "s_adj_net", "s_sos", "elo",
             "rest_days", "b2b", "games_last7"]
            + [f"s_{s}" for s in SPORT_STATS[sport]]
            + [f"r{w}_{s}" for w in ROLL_WINDOWS for s in ROLL_STATS[sport]])


def build_matchups(tg: pd.DataFrame, env: pd.DataFrame, sport: str) -> pd.DataFrame:
    TF = team_features(sport)
    base = ["GAME_ID", "GAME_DATE", "SEASON", "IS_PLAYOFFS", "NEUTRAL", "COMPLETED", "LEAGUE"]
    extra = [c for c in ("TIPOFF_UTC", "ARENA", "LABEL", "LINE") if c in tg.columns]
    home = tg[tg["HOME"] == 1][base + extra + ["TEAM", "pts"] + TF].rename(columns={c: f"h_{c}" for c in ["TEAM", "pts"] + TF})
    away = tg[tg["HOME"] == 0][["GAME_ID", "TEAM", "pts"] + TF].rename(columns={c: f"a_{c}" for c in ["TEAM", "pts"] + TF})
    m = home.merge(away, on="GAME_ID").merge(env, on="GAME_ID", how="left")
    diffs = pd.DataFrame({f"d_{f}": m[f"h_{f}"] - m[f"a_{f}"] for f in TF}, index=m.index)
    m = pd.concat([m, diffs], axis=1).copy()
    hca = m["lg_hca"] * (1 - m["NEUTRAL"])
    for tag, o, d, p in (("s", "s_ortg", "s_drtg", "s_pace"), ("r10", "r10_ortg", "r10_drtg", None)):
        if sport == "cbb":
            pace_col = p or "s_pace"
            exp_pace = m[f"h_{pace_col}"] * m[f"a_{pace_col}"] / m["lg_pace"]
            eh = m[f"h_{o}"] * m[f"a_{d}"] / m["lg_ortg"] * exp_pace / 100
            ea = m[f"a_{o}"] * m[f"h_{d}"] / m["lg_ortg"] * exp_pace / 100
            m[f"exp_pace_{tag}"] = exp_pace
        else:
            eh = m[f"h_{o}"] * m[f"a_{d}"] / m["lg_ortg"]
            ea = m[f"a_{o}"] * m[f"h_{d}"] / m["lg_ortg"]
        m[f"exp_margin_{tag}"] = eh - ea + hca
        m[f"exp_total_{tag}"] = eh + ea
        m[f"exp_h_{tag}"] = eh + hca / 2
        m[f"exp_a_{tag}"] = ea - hca / 2
    m["hca_eff"] = hca
    m["elo_diff"] = m["d_elo"] + CFG.elo_home * (1 - m["NEUTRAL"])
    m["season_progress"] = (m["h_gp"] + m["a_gp"]) / (2 * CFG.season_games)
    m["month"] = m["GAME_DATE"].dt.month
    m["margin"] = m["h_pts"] - m["a_pts"]
    m["total"] = m["h_pts"] + m["a_pts"]
    return m.sort_values(["GAME_DATE", "GAME_ID"]).reset_index(drop=True)


def margin_features(sport):
    s = SPORT_STATS[sport]
    f = ["d_s_net", "d_s_adj_net", "d_s_ortg", "d_s_drtg", "d_s_win", "d_s_sos", "d_r5_net", "d_r10_net", "elo_diff",
         "d_rest_days", "h_b2b", "a_b2b", "d_games_last7", "h_split_net", "a_split_net", "d_streak",
         "exp_margin_s", "exp_margin_r10", "hca_eff", "NEUTRAL", "IS_PLAYOFFS", "season_progress",
         "d_miss_min", "d_miss_val", "d_lineup_val", "h_miss_val", "a_miss_val"]
    f += [f"d_s_{x}" for x in s if x not in ("net", "ortg", "drtg", "win", "margin", "pts", "opp_pts", "pace")]
    f += [f"d_r10_{x}" for x in ROLL_STATS[sport] if x not in ("net", "ortg", "drtg", "margin", "pace")]
    return list(dict.fromkeys(f))


def total_features(sport):
    s = SPORT_STATS[sport]
    f = ["exp_total_s", "exp_total_r10", "lg_total", "lg_total_drift", "lg_ortg", "lg_pace",
         "h_s_ortg", "h_s_drtg", "a_s_ortg", "a_s_drtg", "h_s_pace", "a_s_pace", "h_r10_ortg", "a_r10_ortg",
         "h_r10_drtg", "a_r10_drtg", "h_rest_days", "a_rest_days", "h_b2b", "a_b2b", "IS_PLAYOFFS", "season_progress",
         "month", "NEUTRAL", "h_miss_val", "a_miss_val", "h_lineup_val", "a_lineup_val"]
    if sport == "cbb":
        # the trailing league level is near-collinear across the few CBB seasons in the cache and made ridge
        # extrapolate wildly; the matchup formula (exp_total_*) already carries the league scoring level
        f = [x for x in f if x not in ("lg_total", "lg_total_drift")]
        f += ["exp_pace_s", "exp_pace_r10", "h_s_fg3a_rate", "a_s_fg3a_rate", "h_s_ftr", "a_s_ftr", "h_r5_pace", "a_r5_pace"]
    if sport == "nhl":
        f += ["h_s_sog", "a_s_sog", "h_s_sog_a", "a_s_sog_a", "h_s_sv_pct", "a_s_sv_pct", "h_s_pp_pct", "a_s_pp_pct", "h_s_ppo", "a_s_ppo"]
    if sport == "cfb":
        f += ["h_s_ypp", "a_s_ypp", "h_s_opp_ypp", "a_s_opp_ypp", "h_s_pass_rate", "a_s_pass_rate"]
    if sport == "soccer":
        f += ["h_s_shots", "a_s_shots", "h_s_shots_a", "a_s_shots_a", "h_s_sot", "a_s_sot", "h_s_conv", "a_s_conv"]
    return [x for x in dict.fromkeys(f)]
