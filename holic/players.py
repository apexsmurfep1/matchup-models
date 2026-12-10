"""
Player value and availability (NBAholic players.py, generalised).

* Value per game: a Game Score-style number per sport (basketball Game Score, a hockey game score,
  a soccer attacking score). Goalkeepers / goalies get a saves-above-expected value.
* Rate = season-to-date value per minute, shrunk toward last season's rate (or league average) with a
  fixed number of prior minutes. Pre-game only.
* Expected minutes = average over the team's last 10 games, counting 0 when the player missed, so long
  absences fade out as team form absorbs them.
* Team features: miss_min / miss_val (expected minutes and value of core players who did not play),
  lineup_val (value of the expected lineup that did play).
"""
from __future__ import annotations

from collections import defaultdict, deque

import numpy as np
import pandas as pd

from .config import CFG

PRIOR_MIN = {"cbb": 150.0, "nhl": 250.0, "soccer": 450.0, "cfb": 1.0}


def add_value(pg: pd.DataFrame, sport: str) -> pd.DataFrame:
    pg = pg.copy()
    if sport == "cbb":
        pg = pg[pg["MIN"].notna()]
        pg["VAL"] = (pg["pts"] + 0.4 * pg["fgm"] - 0.7 * pg["fga"] - 0.4 * (pg["fta"] - pg["ftm"]) + 0.7 * pg["oreb"]
                     + 0.3 * (pg["reb"] - pg["oreb"]) + pg["stl"] + 0.7 * pg["ast"] + 0.7 * pg["blk"] - 0.4 * pg["pf"]
                     - pg["tov"]).fillna(0)
        pg["PLAYED"] = (pg["MIN"] > 0).astype(int)
    elif sport == "nhl":
        lg_sv = 1 - pg.loc[pg["GOALIE"] == 1, "ga"].sum() / max(pg.loc[pg["GOALIE"] == 1, "shots_against"].sum(), 1)
        sk = pg["GOALIE"] != 1
        pg["VAL"] = 0.0
        pg.loc[sk, "VAL"] = (0.75 * pg["goals"] + 0.6 * pg["assists"] + 0.075 * pg["sog"] + 0.05 * pg["blk"]
                             + 0.1 * pg["pm"]).fillna(0)[sk]
        # goals saved above an average goalie, scaled like a skater's game score
        pg.loc[~sk, "VAL"] = (0.75 * (pg["shots_against"] * (1 - lg_sv) - pg["ga"])).fillna(0)[~sk]
        pg["PLAYED"] = (pg["MIN"].fillna(0) > 0).astype(int)
    elif sport == "soccer":
        pg["MIN"] = np.where(pg["STARTER"] == 1, np.where(pg["SUB_OUT"] == 1, 70, 90), np.where(pg["SUB_IN"] == 1, 22, 0))
        pg["VAL"] = (pg["goals"] + 0.7 * pg["assists"] + 0.06 * pg["shots"] + 0.1 * pg["sot"]).astype(float)
        pg["PLAYED"] = (pg["MIN"] > 0).astype(int)
    else:  # cfb: touches as "minutes", yards-from-scrimmage based value
        for c in ("pass_att", "rush_att", "rec", "pass_yds", "rush_yds", "rec_yds", "pass_td", "rush_td", "rec_td", "pass_int"):
            if c not in pg:
                pg[c] = np.nan
        f = pg.fillna({c: 0 for c in ("pass_att", "rush_att", "rec", "pass_yds", "rush_yds", "rec_yds", "pass_td",
                                       "rush_td", "rec_td", "pass_int")})
        pg["MIN"] = f["pass_att"] + f["rush_att"] + f["rec"]
        pg["VAL"] = (0.04 * f["pass_yds"] + 0.1 * (f["rush_yds"] + f["rec_yds"]) + 4 * f["pass_td"]
                     + 6 * (f["rush_td"] + f["rec_td"]) - 2 * f["pass_int"]) / 10
        pg["PLAYED"] = (pg["MIN"] > 0).astype(int)
    return pg


def build_player_features(tg: pd.DataFrame, pg: pd.DataFrame, sport: str):
    """Returns (team-game availability features, current roster table, player-game pre-game state)."""
    pg = add_value(pg, sport)
    K = PRIOR_MIN[sport]
    pg = pg.sort_values(["GAME_DATE", "GAME_ID"])
    # last-season rate per player (prior)
    _st = pg[pg["MIN"].fillna(0) > 0].groupby(["PID", "SEASON"])[["VAL", "MIN"]].sum()
    season_tot = {k: (v[0], v[1]) for k, v in zip(_st.index, _st.values)}
    lg_rate = (pg.groupby("SEASON")["VAL"].sum() / pg.groupby("SEASON")["MIN"].sum().clip(lower=1)).to_dict()

    by_game = {gid: g for gid, g in pg.groupby("GAME_ID")}
    games = tg.sort_values(["GAME_DATE", "GAME_ID"])[["GAME_ID", "GAME_DATE", "SEASON", "TEAM", "COMPLETED"]]
    hist = defaultdict(lambda: deque(maxlen=10))      # team -> deque of {pid: min}
    cum = {}                                         # (pid, season) -> [val, min, games]
    names, pos = {}, {}
    feats, state = [], []

    def rate(pid, season):
        v, m, _ = cum.get((pid, season), (0.0, 0.0, 0))
        if (pid, season - 1) in season_tot:
            pv, pm = season_tot[(pid, season - 1)]
            prior = 0.5 * (pv / max(pm, 1)) + 0.5 * lg_rate.get(season - 1, 0) if pm > 0 else lg_rate.get(season, 0)
        else:
            prior = lg_rate.get(season, lg_rate.get(season - 1, 0)) * 0.8
        return (v + K * prior) / (m + K)

    team_season = {}
    for r in games.itertuples(index=False):
        t = r.TEAM
        if team_season.get(t) != r.SEASON:           # new season: rosters turn over, start the last-10 window fresh
            team_season[t] = r.SEASON
            hist[t].clear()
        h = hist[t]
        exp = defaultdict(float)
        for g in h:
            for pid, m in g.items():
                exp[pid] += m
        n = max(len(h), 1)
        exp = {pid: m / n for pid, m in exp.items()}
        if r.COMPLETED == 1 and r.GAME_ID in by_game:
            gp = by_game[r.GAME_ID]
            gp = gp[gp["TEAM"] == t]
            played = dict(zip(gp["PID"], gp["MIN"].fillna(0)))
        else:
            played = None
        miss_min = miss_val = lineup_val = 0.0
        for pid, em in exp.items():
            rt = rate(pid, r.SEASON)
            if played is None:
                continue
            if played.get(pid, 0) > 0:
                lineup_val += em * rt
            elif em >= CFG.fringe_min:
                miss_min += em
                miss_val += em * rt
        feats.append((r.GAME_ID, t, miss_min, miss_val, lineup_val if played is not None else np.nan))
        if played is not None:
            for p in gp.itertuples(index=False):
                state.append((r.GAME_ID, p.PID, exp.get(p.PID, 0.0), rate(p.PID, r.SEASON), n))
            for p in gp.itertuples(index=False):
                c = cum.setdefault((p.PID, r.SEASON), [0.0, 0.0, 0])
                c[0] += p.VAL if p.MIN and p.MIN > 0 else 0
                c[1] += p.MIN if p.MIN and p.MIN > 0 else 0
                c[2] += 1 if p.MIN and p.MIN > 0 else 0
                names[p.PID], pos[p.PID] = p.NAME, p.POS
            h.append({pid: m for pid, m in played.items() if m and m > 0})
    pf = pd.DataFrame(feats, columns=["GAME_ID", "TEAM", "miss_min", "miss_val", "lineup_val"])
    st = pd.DataFrame(state, columns=["GAME_ID", "PID", "exp_min", "val_rate", "n_hist"])

    # current roster: everyone with expected minutes in the team's last 10 games
    rows = []
    cur_season = int(games["SEASON"].max())
    for t, h in hist.items():
        exp = defaultdict(float)
        for g in h:
            for pid, m in g.items():
                exp[pid] += m
        n = max(len(h), 1)
        for pid, m in exp.items():
            rt = rate(pid, cur_season)
            v, mm, gpl = cum.get((pid, cur_season), (0, 0, 0))
            rows.append({"TEAM": t, "PID": pid, "NAME": names.get(pid), "POS": pos.get(pid), "exp_min": m / n,
                         "val_rate": rt, "val_game": rt * m / n, "gp": gpl, "season_min": mm / max(gpl, 1)})
    roster = pd.DataFrame(rows)
    # upcoming lineup value = sum over roster (injury report applied later in availability)
    lv = roster.groupby("TEAM")["val_game"].sum().to_dict() if len(roster) else {}
    pf.loc[pf["lineup_val"].isna(), "lineup_val"] = pf.loc[pf["lineup_val"].isna(), "TEAM"].map(lv).fillna(0)
    return pf, roster, st, pg
