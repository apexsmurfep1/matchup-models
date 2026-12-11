"""
Supporting diagnostics for the Tale of the Tape, Common Opponents and History.

Definitions (all league-relative, percentiles over 32 teams, higher = better):

rating            fitted power rating (pts vs average team, neutral field)
scoring offense   opponent-adjusted points scored above an average offense
scoring defense   opponent-adjusted points allowed vs an average defense (negative = good)
game control      average in-game win-probability edge, 2*WP-1, sampled at the end
                  of Q1, Q2 and Q3 of every game. WP from a simple Brownian model
                  WP = Phi(lead / (game_sd * sqrt(time_left))). Range -1..+1.
                  If play-by-play WP is available it can replace this proxy.
record strength   wins minus the expected wins a benchmark team (75th percentile
                  rating) would get vs the same schedule & sites. Ranked 1-32.
schedule strength mean site-adjusted rating of opponents played. Rank 1 = hardest.
quality wins      wins vs opponents with site-adjusted rating >= quality_win_threshold
bad losses        losses vs opponents with site-adjusted rating <= bad_loss_threshold
"""
from __future__ import annotations

import numpy as np
import pandas as pd

from .config import Params, DEFAULT
from .league import TEAMS, DIVISION_OF, CONFERENCE_OF, same_division, same_conference
from .ratings import normal_cdf, completed


def team_game_log(games: pd.DataFrame, season: int, through_week: int | None = None) -> pd.DataFrame:
    g = completed(games[(games["season"] == season) & (games["game_type"] == "REG")])
    if through_week is not None:
        g = g[g["week"] <= through_week]
    rows = []
    for r in g.itertuples():
        for team, opp, pf, pa, home in ((r.home_team, r.away_team, r.home_score, r.away_score, True),
                                        (r.away_team, r.home_team, r.away_score, r.home_score, False)):
            rows.append(dict(game_id=r.game_id, week=r.week, team=team, opp=opp, home=home,
                             pf=int(pf), pa=int(pa),
                             res="W" if pf > pa else "L" if pf < pa else "T"))
    return pd.DataFrame(rows)


def standings_table(games: pd.DataFrame, season: int, through_week: int | None = None) -> pd.DataFrame:
    log = team_game_log(games, season, through_week)
    out = []
    for t in TEAMS:
        lg = log[log["team"] == t]

        def rec(df):
            return (int((df.res == "W").sum()), int((df.res == "L").sum()), int((df.res == "T").sum()))
        div = lg[lg.opp.map(lambda o: same_division(t, o))]
        conf = lg[lg.opp.map(lambda o: same_conference(t, o))]
        w, l, ti = rec(lg)
        out.append(dict(team=t, w=w, l=l, t=ti, pct=(w + 0.5 * ti) / max(1, w + l + ti),
                        div=rec(div), conf=rec(conf), pf=int(lg.pf.sum()), pa=int(lg.pa.sum())))
    df = pd.DataFrame(out).set_index("team")
    df["division"] = [DIVISION_OF[t] for t in df.index]
    df["div_place"] = df.groupby("division")["pct"].rank(ascending=False, method="min").astype(int)
    return df


def fmt_record(w, l, t=0) -> str:
    return f"{w}-{l}" + (f"-{t}" if t else "")


def _pctile(values: pd.Series, higher_better=True) -> pd.Series:
    v = values if higher_better else -values
    return (100 * (v.rank(method="average") - 0.5) / len(v)).round().astype(int)


def tale_of_the_tape(games: pd.DataFrame, season: int, ratings: pd.Series, scoring: pd.DataFrame,
                     params: Params = DEFAULT, through_week: int | None = None,
                     game_control_override: pd.Series | None = None) -> pd.DataFrame:
    log = team_game_log(games, season, through_week)
    p = params
    # site-adjusted opponent strength for each team-game
    log["opp_adj"] = log.opp.map(ratings) + np.where(log.home, -p.home_field, p.home_field)
    bench = float(ratings.quantile(p.record_strength_benchmark_pct))
    log["bench_wp"] = normal_cdf((bench - log.opp_adj.to_numpy()) / p.game_sd)
    log["win_val"] = log.res.map({"W": 1.0, "T": 0.5, "L": 0.0})

    gc = (game_control_override.reindex(TEAMS) if game_control_override is not None
          else game_control(games, season, p, through_week))
    agg = log.groupby("team").agg(
        sor=("win_val", "sum"), bench=("bench_wp", "sum"), sos=("opp_adj", "mean"),
        qw=("opp_adj", lambda s: int(((s >= p.quality_win_threshold) & (log.loc[s.index, "res"] == "W")).sum())),
        bl=("opp_adj", lambda s: int(((s <= p.bad_loss_threshold) & (log.loc[s.index, "res"] == "L")).sum())),
    ).reindex(TEAMS)
    df = pd.DataFrame(index=TEAMS)
    df["rating"] = ratings
    df["offense"] = scoring["offense"]
    df["defense"] = scoring["defense"]
    df["game_control"] = gc
    df["record_strength"] = agg["sor"] - agg["bench"]
    df["schedule_strength"] = agg["sos"]
    df["quality_wins"] = agg["qw"]
    df["bad_losses"] = agg["bl"]
    df["record_strength_rank"] = df.record_strength.rank(ascending=False, method="min").astype(int)
    df["schedule_strength_rank"] = df.schedule_strength.rank(ascending=False, method="min").astype(int)
    for col, hb in [("rating", True), ("offense", True), ("defense", False), ("game_control", True),
                    ("record_strength", True), ("schedule_strength", True),
                    ("quality_wins", True), ("bad_losses", False)]:
        df[f"{col}_pct"] = _pctile(df[col], hb)
    return df


def game_control(games: pd.DataFrame, season: int, params: Params = DEFAULT,
                 through_week: int | None = None) -> pd.Series:
    g = completed(games[(games["season"] == season) & (games["game_type"] == "REG")])
    if through_week is not None:
        g = g[g["week"] <= through_week]
    if "home_q1" not in g.columns:
        return pd.Series(np.nan, index=TEAMS)
    acc = {t: [] for t in TEAMS}
    for r in g.itertuples():
        lead = 0.0
        for q, left in ((1, 0.75), (2, 0.5), (3, 0.25)):
            lead += getattr(r, f"home_q{q}") - getattr(r, f"away_q{q}")
            wp = float(normal_cdf((lead + params.home_field * left) / (params.game_sd * np.sqrt(left))))
            acc[r.home_team].append(2 * wp - 1)
            acc[r.away_team].append(1 - 2 * wp)
    return pd.Series({t: float(np.mean(v)) if v else np.nan for t, v in acc.items()})


def common_opponents(games: pd.DataFrame, season: int, a: str, b: str,
                     through_week: int | None = None) -> list[dict]:
    log = team_game_log(games, season, through_week)
    la, lb = log[log.team == a], log[log.team == b]
    common = sorted(set(la.opp) & set(lb.opp) - {a, b})

    def cell(df):
        return [{"res": r.res, "score": f"{r.pf}-{r.pa}", "site": "vs" if r.home else "at",
                 "week": int(r.week)} for r in df.sort_values("week").itertuples()]
    rows = [{"opp": o, "a": cell(la[la.opp == o]), "b": cell(lb[lb.opp == o]),
             "first_week": int(min(la[la.opp == o].week.min(), lb[lb.opp == o].week.min()))}
            for o in common]
    return sorted(rows, key=lambda r: r["first_week"])


def head_to_head(games: pd.DataFrame, a: str, b: str) -> dict:
    g = completed(games[((games.home_team == a) & (games.away_team == b)) |
                        ((games.home_team == b) & (games.away_team == a))])
    g = g.sort_values(["season", "week"], ascending=False)
    rows, wa, wb, ties = [], 0, 0, 0
    for r in g.itertuples():
        winner = r.home_team if r.home_score > r.away_score else r.away_team if r.away_score > r.home_score else None
        wa += winner == a
        wb += winner == b
        ties += winner is None
        rows.append(dict(season=int(r.season), week=int(r.week), game_type=r.game_type,
                         away=r.away_team, away_score=int(r.away_score), home=r.home_team,
                         home_score=int(r.home_score), winner=winner))
    since = int(games.season.min())
    return {"since": since, "a_wins": int(wa), "b_wins": int(wb), "ties": int(ties), "games": rows}


def remaining_schedule_strength(games: pd.DataFrame, season: int, ratings: pd.Series,
                                params: Params = DEFAULT) -> pd.Series:
    g = games[(games.season == season) & games.home_score.isna()]
    vals = {t: [] for t in TEAMS}
    for r in g.itertuples():
        vals[r.home_team].append(ratings[r.away_team] - params.home_field)
        vals[r.away_team].append(ratings[r.home_team] + params.home_field)
    return pd.Series({t: float(np.mean(v)) if v else np.nan for t, v in vals.items()})
