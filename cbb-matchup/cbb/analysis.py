"""
CBB unit matchups, inferred availability, and diagnostics (Tale of the Tape, quadrants).

Units: identical definitions to the NBA engine (hoopsim.units), fit on D1 team-games
with a ridge offense/defense model; percentiles over D1 teams.

Availability (college has no league-wide injury report): a regular (>= 8% of team
minutes over the first 8 games) who sat the team's last 2 games -> 85% to miss;
sat only the last game -> 50%. Same vulnerability / rating-adjustment math as the
NBA layer, crediting games already missed (priced into results).

Quadrants (NCAA team-sheet style, using OUR rating rank as the NET stand-in):
  Q1 home 1-30, neutral 1-50, away 1-75; Q2 home 31-75, neutral 51-100, away 76-135;
  Q3 home 76-160, neutral 101-200, away 136-240; Q4 the rest (and all non-D1).
"""
from __future__ import annotations

import numpy as np
import pandas as pd

from hoopsim.units import UNITS, UNIT_TITLES, edge_text, pace_text, UNIT_PLAYER_STAT, UNIT_GROUPS
from hoopsim.injuries import vuln_label
from .config import Params, DEFAULT
from .data import NONDI
from .ratings import normal_cdf

GROUPS = ["Guards", "Wings", "Bigs", "Bench"]


def _pct(x, hb):
    v = x if hb else -x
    return np.round(100 * (v.argsort().argsort() + 0.5) / len(v)).astype(int)


def unit_ratings(tg: pd.DataFrame, d1_ids: list, through: str | None = None, ridge: float = 4.0) -> pd.DataFrame:
    tg = tg[tg.team_id.isin(d1_ids) & tg.opp_id.isin(d1_ids) & tg.poss.gt(40)]
    if through:
        tg = tg[tg.date <= through]
    idx = {t: i for i, t in enumerate(d1_ids)}
    n = len(d1_ids)
    t, o = tg.team_id.map(idx).to_numpy(), tg.opp_id.map(idx).to_numpy()
    X = np.zeros((len(tg), 2 * n))
    X[np.arange(len(tg)), t] = 1
    X[np.arange(len(tg)), n + o] = 1
    XtX = X.T @ X + ridge * np.eye(2 * n)
    out = {}
    for unit, (fn, hi) in UNITS.items():
        y = fn(tg).to_numpy(float)
        c = np.linalg.solve(XtX, X.T @ (y - y.mean()))
        off, de = c[:n], c[n:]
        out[f"{unit}_off_raw"], out[f"{unit}_def_raw"] = off + y.mean(), de + y.mean()
        out[f"{unit}_off_adj"], out[f"{unit}_def_adj"] = off, de
        out[f"{unit}_off_pct"], out[f"{unit}_def_pct"] = _pct(off, hi), _pct(de, not hi)
    P = np.zeros((len(tg), n))
    P[np.arange(len(tg)), t] = 1
    P[np.arange(len(tg)), o] += 1
    y = tg.poss.to_numpy(float)
    pc = np.linalg.solve(P.T @ P + ridge * np.eye(n), P.T @ (y - y.mean()))
    out["pace_adj"], out["pace"], out["pace_pct"] = pc, y.mean() + 2 * pc, _pct(pc, True)
    out["league_pace"] = np.full(n, y.mean())
    out["league_eff"] = np.full(n, 100 * tg.PTS.sum() / tg.poss.sum())
    return pd.DataFrame(out, index=d1_ids)


def availability(team: str, production: pd.DataFrame, params: Params = DEFAULT) -> dict:
    prod = production[production.team_id == team]
    out = {"team": team, "groups": {}, "listed": []}
    pmiss = {"SAT LAST 2+": params.absent_last2_p, "SAT LAST GAME": params.absent_last1_p}
    for scen in ("now", "worst_case"):
        adj = 0.0
        for g in GROUPS:
            lost, miss = 0.0, []
            for r in prod[prod.group == g].itertuples():
                if not r.status:
                    continue
                pm = 1.0 if scen == "worst_case" else pmiss[r.status]
                priced = min(1.0, r.games_missed / max(r.team_games, 1))
                lost += pm * r.group_share
                adj -= params.injury_points_per_share * pm * r.team_share * (1 - priced)
                miss.append({"name": r.name, "pos": r.pos, "status": r.status, "reason": "inferred from box scores",
                             "group_share": float(r.group_share), "team_share": float(r.team_share), "p_miss": pm,
                             "games_missed": int(r.games_missed), "team_games": int(r.team_games)})
            score = min(100.0, 100 * lost * (1 - params.replacement_recovery[g]))
            out["groups"].setdefault(g, {})[scen] = {
                "score": round(score), "label": vuln_label(score), "lost_share": lost,
                "players": sorted(miss, key=lambda m: -m["group_share"]),
                "sentence": (f"Missing {', '.join(m['name'] for m in miss[:3])} recently; "
                             f"{round(lost * 100)}% of the {g.lower()}' early production." if miss and lost > .005 else "")}
        out[f"rating_adj_{scen}"] = adj
    for r in prod[prod.status != ""].sort_values("team_share", ascending=False).itertuples():
        out["listed"].append({"name": r.name, "status": r.status, "short": "OUT?" if r.status == "SAT LAST 2+" else "Q?",
                              "reason": f"sat {'the last 2+' if r.status == 'SAT LAST 2+' else 'the last'} game"
                                        f"{'s' if r.status == 'SAT LAST 2+' else ''}; {round(r.team_share * 100)}% of early production",
                              "team_share": float(r.team_share), "rotation": True})
    out["rotation_out"] = sum(1 for x in out["listed"] if x["status"] == "SAT LAST 2+")
    return out


def quad(rank: int, site: str) -> int:
    cut = {"home": (30, 75, 160), "neutral": (50, 100, 200), "away": (75, 135, 240)}[site]
    return 1 if rank <= cut[0] else 2 if rank <= cut[1] else 3 if rank <= cut[2] else 4


def team_log(games: pd.DataFrame, season: int, through: str | None = None) -> pd.DataFrame:
    g = games[(games.season == season) & games.kind.isin(["REG", "CONFT"]) & games.home_score.notna()]
    if through:
        g = g[g.date <= through]
    rows = []
    for r in g.itertuples():
        for t, o, pf, pa, site in ((r.home_id, r.away_id, r.home_score, r.away_score, "neutral" if r.neutral else "home"),
                                   (r.away_id, r.home_id, r.away_score, r.home_score, "neutral" if r.neutral else "away")):
            rows.append(dict(game_id=r.game_id, date=r.date, team=t, opp=o, site=site, pf=int(pf), pa=int(pa),
                             res="W" if pf > pa else "L", conf=r.conf_game))
    return pd.DataFrame(rows)


def tape_table(games, teams, season, ratings: pd.Series, units: pd.DataFrame, params: Params = DEFAULT,
               through=None) -> pd.DataFrame:
    d1 = [t for t in ratings.index if t != NONDI]
    rank = ratings[d1].rank(ascending=False, method="min").astype(int)
    log = team_log(games, season, through)
    log = log[log.team.isin(d1)]
    hca = log.site.map({"home": -params.home_court, "away": params.home_court, "neutral": 0.0})
    log["opp_r"] = log.opp.map(ratings).fillna(params.nond1_rating) + hca
    log["q"] = [quad(rank.get(o, 999), s) for o, s in zip(log.opp, log.site)]
    bench = float(np.sort(ratings[d1].to_numpy())[::-1][params.bubble_rank - 1])
    log["bench_wp"] = normal_cdf((bench - log.opp_r.to_numpy()) / params.game_sd)
    log["w"] = (log.res == "W").astype(float)
    log["close"] = (log.pf - log.pa).abs() <= params.close_game_margin
    rows = {}
    for t, d in log.groupby("team"):
        rec = lambda m: (int((m & (d.res == "W")).sum()), int((m & (d.res == "L")).sum()))
        rows[t] = dict(w=int(d.w.sum()), l=int((1 - d.w).sum()), conf_rec=rec(d.conf),
                       q1=rec(d.q == 1), q2=rec(d.q == 2), q3=rec(d.q == 3), q4=rec(d.q == 4),
                       sos=d.opp_r.mean(), sor=d.w.sum() - d.bench_wp.sum(), close=rec(d.close),
                       home=rec(d.site == "home"), away=rec(d.site == "away"), neutral=rec(d.site == "neutral"),
                       last10=rec(d.sort_values("date").index.isin(d.sort_values("date").tail(10).index)),
                       streak=_streak(d))
    df = pd.DataFrame.from_dict(rows, orient="index").reindex(d1)
    df["rating"] = ratings[d1]
    df["rank"] = rank
    df["offense"] = units["efficiency_off_adj"].reindex(d1)
    df["defense"] = units["efficiency_def_adj"].reindex(d1)
    df["pace"] = units["pace"].reindex(d1)
    for c in ("sos", "sor"):
        df[f"{c}_rank"] = df[c].rank(ascending=False, method="min").fillna(999).astype(int)
    df["q1w"] = df.q1.map(lambda x: x[0] if isinstance(x, tuple) else 0)
    df["q12w"] = [(a[0] + b[0]) if isinstance(a, tuple) else 0 for a, b in zip(df.q1, df.q2)]
    df["q34l"] = [(a[1] + b[1]) if isinstance(a, tuple) else 0 for a, b in zip(df.q3, df.q4)]
    df["close_pct"] = [(c[0] + .5) / (sum(c) + 1) if isinstance(c, tuple) else .5 for c in df.close]
    n = len(df)
    pc = lambda v, hb=True: (100 * ((v if hb else -v).rank(method="average") - 0.5) / n).round().fillna(50).astype(int)
    for c, hb in (("rating", True), ("offense", True), ("defense", False), ("pace", True), ("sos", True),
                  ("sor", True), ("q1w", True), ("q12w", True), ("q34l", False), ("close_pct", True)):
        df[f"{c}_pct"] = pc(df[c], hb)
    tm = teams[(teams.season == season)].drop_duplicates("team_id").set_index("team_id")
    df["conf"] = tm.conf.reindex(d1)
    df["conf_name"] = tm.conf_name.reindex(d1)
    return df


def _streak(d):
    s = d.sort_values("date").res.tolist()
    if not s:
        return ""
    k = 1
    while k < len(s) and s[-k - 1] == s[-1]:
        k += 1
    return f"{s[-1]}{k}"
