"""
Unit-level, opponent-adjusted percentiles.

For each box-score rate stat y measured on a team-game (offense = `team`,
defense = `opponent`) we fit

    y = mu + O_team + D_opponent + noise          (ridge, per season to date)

so O is "what this offense does vs an average defense" and D is "what this
defense allows vs an average offense". Each coefficient is converted to an NFL
percentile (0-100, higher = better FOR THAT SIDE):

    unit       offense stat (higher better?)        defense stat (higher better?)
    pass       yards per attempt  (yes)              YPA allowed (no)
    run        yards per carry    (yes)              YPC allowed (no)
    pressure   sack rate allowed  (no)  = protection sack rate generated (yes) = pass rush
    ball       turnovers / game   (no)  = security   takeaways / game (yes)

The four Unit-vs-Unit sliders compare offense percentile vs defense percentile.
"""
from __future__ import annotations

import numpy as np
import pandas as pd

from .config import Params, DEFAULT
from .league import TEAMS, TEAM_INDEX, N_TEAMS

UNITS = {
    #  key        stat fn                                     off higher better
    "pass":     (lambda d: d["pass_yds"] / d["pass_att"],        True),
    "run":      (lambda d: d["rush_yds"] / d["rush_att"],        True),
    "pressure": (lambda d: d["sacks_allowed"] / d["dropbacks"],  False),
    "ball":     (lambda d: d["turnovers"].astype(float),         False),
}
UNIT_TITLES = {"pass": "Pass O vs pass D", "run": "Run O vs run D",
               "pressure": "Pressure", "ball": "Ball security"}

# Who is "behind" each matchup on the depth chart (offense slots, defense slots)
UNIT_PLAYERS = {
    "pass": (["QB1", "WR1", "WR2", "WR3", "TE1"], ["CB1", "CB2", "NB", "S1", "S2"]),
    "run": (["RB1", "LT", "LG", "C", "RG", "RT"], ["DT1", "DT2", "LB1", "LB2", "EDGE1", "EDGE2"]),
    "pressure": (["LT", "LG", "C", "RG", "RT", "QB1"], ["EDGE1", "EDGE2", "DT1", "DT2"]),
    "ball": (["QB1", "RB1", "WR1"], ["CB1", "CB2", "S1", "S2", "LB1"]),
}
UNIT_GROUPS = {  # which injury groups feed which side of each unit
    "pass": (["QB", "WR", "TE"], ["DB"]),
    "run": (["RB", "OL"], ["DL", "LB"]),
    "pressure": (["OL"], ["DL"]),
    "ball": (["QB"], ["DB"]),
}


def _percentile(x: np.ndarray, higher_better: bool) -> np.ndarray:
    v = x if higher_better else -x
    ranks = v.argsort().argsort()  # 0 = worst
    return np.round(100 * (ranks + 0.5) / len(v)).astype(int)


def unit_ratings(team_games: pd.DataFrame, season: int, through_week: int | None = None,
                 ridge: float = 3.0) -> pd.DataFrame:
    tg = team_games[team_games["season"] == season]
    if through_week is not None:
        tg = tg[tg["week"] <= through_week]
    t = tg["team"].map(TEAM_INDEX).to_numpy()
    o = tg["opponent"].map(TEAM_INDEX).to_numpy()
    X = np.zeros((len(tg), 2 * N_TEAMS))
    X[np.arange(len(tg)), t] = 1
    X[np.arange(len(tg)), N_TEAMS + o] = 1
    XtX = X.T @ X + ridge * np.eye(2 * N_TEAMS)
    out = {}
    for unit, (fn, off_hi) in UNITS.items():
        y = fn(tg).to_numpy(float)
        coef = np.linalg.solve(XtX, X.T @ (y - y.mean()))
        off, de = coef[:N_TEAMS], coef[N_TEAMS:]
        out[f"{unit}_off_raw"] = off + y.mean()
        out[f"{unit}_def_raw"] = de + y.mean()
        out[f"{unit}_off_pct"] = _percentile(off, off_hi)
        # defense is good when it pushes the stat the way the OFFENSE doesn't want
        out[f"{unit}_def_pct"] = _percentile(de, not off_hi)
    return pd.DataFrame(out, index=TEAMS)


def edge_text(unit: str, off: str, de: str, off_pct: float, def_pct: float) -> tuple[str, str]:
    """Returns (edge_holder or '', micro-copy sentence) in the house style."""
    diff = def_pct - off_pct
    if abs(diff) < 10:
        return "", "Push. Neither side has a real edge here."
    big = abs(diff) >= 30
    holder = de if diff > 0 else off
    phr = {
        "pass": (f"{off} throws it better than {de} defends the pass.",
                 f"{de} defends the pass better than {off} throws it."),
        "run": (f"{off} runs it better than {de} stops the run.",
                f"{de} stops the run better than {off} runs it."),
        "pressure": (f"{off} protects better than {de} gets home.",
                     f"{de} gets home better than {off} protects."),
        "ball": (f"{off} holds onto it better than {de} takes it away.",
                 f"{de} takes it away better than {off} holds onto it."),
    }[unit][1 if diff > 0 else 0]
    return holder, f"{'Big edge' if big else 'Edge'} {holder}: {phr}"
