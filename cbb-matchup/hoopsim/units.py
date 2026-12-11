"""
Opponent-adjusted unit percentiles for the NBA.

For each per-game rate y measured for (offense = team, defense = opponent):
    y = mu + O_team + D_opponent + noise         (ridge, season to date)
Percentiles over 30 teams, higher = better FOR THAT SIDE.

unit         offense stat (higher better?)            defense side
efficiency   points / 100 poss          (yes)          allowed (no)
three        3PT points / 100 poss      (yes)          allowed (no)
glass        OREB% = OREB/(OREB+opp DREB) (yes)        opp OREB% allowed (no)
turnovers    TOV / 100 poss             (no)           forced (yes)
free_throws  FTA / FGA                  (yes)          allowed (no)

Pace is a style row, not a matchup: poss = mu + P_team + P_opp (symmetric),
projected game pace = mu + P_a + P_b.
"""
from __future__ import annotations

import numpy as np
import pandas as pd

from .league import TEAMS, TEAM_INDEX, N_TEAMS

UNITS = {
    "efficiency":  (lambda d: 100 * d.PTS / d.poss, True),
    "three":       (lambda d: 300 * d.FG3M / d.poss, True),
    "glass":       (lambda d: 100 * d.OREB / (d.OREB + d.o_DREB).clip(lower=1), True),
    "turnovers":   (lambda d: 100 * d.TOV / d.poss, False),
    "free_throws": (lambda d: 100 * d.FTA / d.FGA.clip(lower=1), True),
}
UNIT_TITLES = {"efficiency": "Offense vs defense", "three": "Three-point shooting",
               "glass": "Offensive glass", "turnovers": "Ball security", "free_throws": "Free-throw pressure"}
# rotation stat used to list "the players behind it" (offense side, defense side)
UNIT_PLAYER_STAT = {"efficiency": ("usage", "stl"), "three": ("fg3a", "stl"), "glass": ("oreb", "rpg"),
                    "turnovers": ("apg", "stl"), "free_throws": ("fta", "blk")}
UNIT_GROUPS = {  # injury groups that feed each side
    "efficiency": (["Guards", "Wings", "Bigs"], ["Guards", "Wings", "Bigs"]),
    "three": (["Guards", "Wings"], ["Guards", "Wings"]),
    "glass": (["Bigs"], ["Bigs"]),
    "turnovers": (["Guards"], ["Guards", "Wings"]),
    "free_throws": (["Guards", "Wings"], ["Bigs"]),
}


def _pct(x: np.ndarray, higher_better: bool) -> np.ndarray:
    v = x if higher_better else -x
    return np.round(100 * (v.argsort().argsort() + 0.5) / len(v)).astype(int)


def _design(tg):
    t = tg.team.map(TEAM_INDEX).to_numpy()
    o = tg.opponent.map(TEAM_INDEX).to_numpy()
    X = np.zeros((len(tg), 2 * N_TEAMS))
    X[np.arange(len(tg)), t] = 1
    X[np.arange(len(tg)), N_TEAMS + o] = 1
    return X, t, o


def unit_ratings(team_games: pd.DataFrame, season: int, through_date: str | None = None,
                 ridge: float = 4.0) -> pd.DataFrame:
    tg = team_games[(team_games.season == season) & (team_games.game_type == "REG")]
    if through_date:
        tg = tg[tg.date <= through_date]
    X, t, o = _design(tg)
    XtX = X.T @ X + ridge * np.eye(2 * N_TEAMS)
    out = {}
    for unit, (fn, hi) in UNITS.items():
        y = fn(tg).to_numpy(float)
        c = np.linalg.solve(XtX, X.T @ (y - y.mean()))
        off, de = c[:N_TEAMS], c[N_TEAMS:]
        out[f"{unit}_off_raw"], out[f"{unit}_def_raw"] = off + y.mean(), de + y.mean()
        out[f"{unit}_off_adj"], out[f"{unit}_def_adj"] = off, de
        out[f"{unit}_off_pct"], out[f"{unit}_def_pct"] = _pct(off, hi), _pct(de, not hi)
    # pace: symmetric team effect
    P = np.zeros((len(tg), N_TEAMS))
    P[np.arange(len(tg)), t] = 1
    P[np.arange(len(tg)), o] += 1
    y = tg.poss.to_numpy(float)
    pc = np.linalg.solve(P.T @ P + ridge * np.eye(N_TEAMS), P.T @ (y - y.mean()))
    out["pace_adj"], out["pace"] = pc, y.mean() + 2 * pc
    out["pace_pct"] = _pct(pc, True)
    out["league_pace"] = np.full(N_TEAMS, y.mean())
    # raw net rating per 100
    g = tg.groupby("team").agg(pf=("PTS", "sum"), pa=("o_PTS", "sum"), poss=("poss", "sum")).reindex(TEAMS)
    out["net_raw"] = (100 * (g.pf - g.pa) / g.poss).to_numpy()
    return pd.DataFrame(out, index=TEAMS)


PHRASES = {
    "efficiency": ("{o} scores better than {d} defends.", "{d} defends better than {o} scores."),
    "three": ("{o} makes threes better than {d} takes them away.", "{d} runs teams off the line better than {o} shoots."),
    "glass": ("{o} crashes the offensive glass better than {d} closes possessions.",
              "{d} finishes possessions better than {o} crashes."),
    "turnovers": ("{o} protects the ball better than {d} forces turnovers.",
                  "{d} forces turnovers better than {o} protects the ball."),
    "free_throws": ("{o} gets to the line better than {d} defends without fouling.",
                    "{d} defends without fouling better than {o} draws contact."),
}


def edge_text(unit: str, off: str, de: str, op: float, dp: float) -> tuple[str, str]:
    diff = dp - op
    if abs(diff) < 10:
        return "", "Push. Neither side has a real edge here."
    holder = de if diff > 0 else off
    txt = PHRASES[unit][1 if diff > 0 else 0].format(o=off, d=de)
    return holder, f"{'Big edge' if abs(diff) >= 30 else 'Edge'} {holder}: {txt}"


def pace_text(a: str, b: str, pa: int, pb: int, proj: float) -> str:
    def w(p):
        return "plays fast" if p >= 67 else "grinds it out" if p < 34 else "sits mid-pace"
    if abs(pa - pb) < 20:
        return f"Similar tempos: {a} {w(pa)}, {b} {w(pb)}. Projected {proj:.1f} possessions."
    fast, slow = (a, b) if pa > pb else (b, a)
    return f"Tempo tug-of-war: {fast} wants to run, {slow} wants it slower. Projected {proj:.1f} possessions."
