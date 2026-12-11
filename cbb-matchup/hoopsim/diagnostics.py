"""
Tale of the Tape, common opponents, head-to-head (incl. playoff series), standings.

record strength    wins - expected wins of a benchmark team (75th pct rating) vs the same schedule/sites
schedule strength  mean site-adjusted rating of opponents played (rank 1 = hardest)
strength of victory mean site-adjusted rating of opponents BEATEN (rank 1 = best wins)
quality wins       wins vs site-adjusted rating >= quality_win_threshold
bad losses         losses vs site-adjusted rating <= bad_loss_threshold
close games        record in games decided by <= close_game_margin points
"""
from __future__ import annotations

import numpy as np
import pandas as pd

from .config import Params, DEFAULT
from .league import TEAMS, DIVISION_OF, CONFERENCE_OF
from .ratings import completed, normal_cdf


def game_log(games: pd.DataFrame, season: int, through_date: str | None = None) -> pd.DataFrame:
    g = completed(games[(games.season == season) & (games.game_type == "REG")])
    if through_date:
        g = g[g.date <= through_date]
    rows = []
    for r in g.itertuples():
        for t, o, pf, pa, home in ((r.home_team, r.away_team, r.home_score, r.away_score, r.location != "Neutral"),
                                   (r.away_team, r.home_team, r.away_score, r.home_score, False)):
            rows.append(dict(game_id=r.game_id, date=r.date, team=t, opp=o, home=home,
                             neutral=r.location == "Neutral", pf=int(pf), pa=int(pa), res="W" if pf > pa else "L"))
    return pd.DataFrame(rows)


def standings_table(games, season, through_date=None) -> pd.DataFrame:
    log = game_log(games, season, through_date)
    out = []
    for t in TEAMS:
        lg = log[log.team == t]
        rec = lambda d: (int((d.res == "W").sum()), int((d.res == "L").sum()))
        conf = lg[lg.opp.map(lambda o: CONFERENCE_OF[o] == CONFERENCE_OF[t])]
        home, away = lg[lg.home], lg[~lg.home & ~lg.neutral]
        last10 = lg.sort_values("date").tail(10)
        streak = ""
        if len(lg):
            s = lg.sort_values("date").res.tolist()
            k = 1
            while k < len(s) and s[-k - 1] == s[-1]:
                k += 1
            streak = f"{s[-1]}{k}"
        w, l = rec(lg)
        out.append(dict(team=t, w=w, l=l, pct=w / max(1, w + l), conf=rec(conf), home=rec(home), away=rec(away),
                        last10=rec(last10), streak=streak, pd=int(lg.pf.sum() - lg.pa.sum())))
    df = pd.DataFrame(out).set_index("team")
    df["conference"] = [CONFERENCE_OF[t] for t in df.index]
    df["conf_rank"] = df.groupby("conference").pct.rank(ascending=False, method="min").astype(int)
    df["gb"] = 0.0
    for c, d in df.groupby("conference"):
        lead = d.sort_values("pct", ascending=False).iloc[0]
        df.loc[d.index, "gb"] = ((lead.w - d.w) + (d.l - lead.l)) / 2
    return df


def _pctile(v: pd.Series, hb=True) -> pd.Series:
    x = v if hb else -v
    return (100 * (x.rank(method="average") - 0.5) / len(x)).round().astype(int)


def tale_of_the_tape(games, season, ratings: pd.Series, units: pd.DataFrame, params: Params = DEFAULT,
                     through_date=None) -> pd.DataFrame:
    p = params
    log = game_log(games, season, through_date)
    hca = np.where(log.neutral, 0, np.where(log.home, -p.home_court, p.home_court))
    log["opp_adj"] = log.opp.map(ratings) + hca
    bench = float(ratings.quantile(p.record_strength_benchmark_pct))
    log["bench_wp"] = normal_cdf((bench - log.opp_adj.to_numpy()) / p.game_sd)
    log["win"] = (log.res == "W").astype(float)
    log["close"] = (log.pf - log.pa).abs() <= p.close_game_margin
    agg = log.groupby("team").apply(lambda d: pd.Series({
        "rs": d.win.sum() - d.bench_wp.sum(), "sos": d.opp_adj.mean(),
        "sov": d.loc[d.res == "W", "opp_adj"].mean() if (d.res == "W").any() else -10.0,
        "qw": int(((d.opp_adj >= p.quality_win_threshold) & (d.res == "W")).sum()),
        "bl": int(((d.opp_adj <= p.bad_loss_threshold) & (d.res == "L")).sum()),
        "cw": int((d.close & (d.res == "W")).sum()), "cl": int((d.close & (d.res == "L")).sum()),
    }), include_groups=False).reindex(TEAMS)
    df = pd.DataFrame(index=TEAMS)
    df["rating"] = ratings
    df["offense"] = units["efficiency_off_adj"]
    df["defense"] = units["efficiency_def_adj"]
    df["net"] = units["net_raw"]
    df["pace"] = units["pace"]
    df["record_strength"] = agg.rs
    df["schedule_strength"] = agg.sos
    df["sov"] = agg.sov
    df["quality_wins"] = agg.qw
    df["bad_losses"] = agg.bl
    df["close_w"], df["close_l"] = agg.cw, agg.cl
    df["close_pct"] = (agg.cw + 0.5) / (agg.cw + agg.cl + 1)
    for c in ("record_strength", "schedule_strength", "sov"):
        df[f"{c}_rank"] = df[c].rank(ascending=False, method="min").astype(int)
    for c, hb in (("rating", True), ("offense", True), ("defense", False), ("net", True), ("pace", True),
                  ("record_strength", True), ("schedule_strength", True), ("sov", True),
                  ("quality_wins", True), ("bad_losses", False), ("close_pct", True)):
        df[f"{c}_pct"] = _pctile(df[c], hb)
    return df


def common_opponents(games, season, a, b, through_date=None) -> list[dict]:
    log = game_log(games, season, through_date)
    la, lb = log[log.team == a], log[log.team == b]
    common = sorted(set(la.opp) & set(lb.opp) - {a, b})

    def cell(d):
        return [{"res": r.res, "score": f"{r.pf}-{r.pa}", "site": "vs" if r.home else "at", "date": r.date}
                for r in d.sort_values("date").itertuples()]
    rows = [{"opp": o, "a": cell(la[la.opp == o]), "b": cell(lb[lb.opp == o])} for o in common]
    for r in rows:
        r["net"] = sum(1 if x["res"] == "W" else -1 for x in r["a"]) - sum(1 if x["res"] == "W" else -1 for x in r["b"])
    return sorted(rows, key=lambda r: min(x["date"] for x in r["a"] + r["b"]))


def head_to_head(games, a, b) -> dict:
    g = completed(games[((games.home_team == a) & (games.away_team == b)) |
                        ((games.home_team == b) & (games.away_team == a))]).sort_values("date", ascending=False)
    rows, wa, wb = [], 0, 0
    for r in g.itertuples():
        w = r.home_team if r.home_score > r.away_score else r.away_team
        wa += w == a
        wb += w == b
        rows.append(dict(season=int(r.season), date=r.date, game_type=r.game_type, away=r.away_team,
                         away_score=int(r.away_score), home=r.home_team, home_score=int(r.home_score), winner=w))
    series = []
    for season, d in g[g.game_type == "POST"].groupby("season"):
        sa = int(((d.home_team == a) & (d.home_score > d.away_score)).sum() + ((d.away_team == a) & (d.away_score > d.home_score)).sum())
        sb = len(d) - sa
        series.append({"season": int(season), "a_wins": sa, "b_wins": sb, "winner": a if sa > sb else b})
    return {"since": int(games.season.min()), "a_wins": int(wa), "b_wins": int(wb), "games": rows,
            "series": sorted(series, key=lambda s: -s["season"])}
