"""Glue: training frame for props + live projections for upcoming games."""
from __future__ import annotations

import numpy as np
import pandas as pd

from . import props
from .config import CFG


def game_env(m: pd.DataFrame) -> pd.DataFrame:
    """Per (game, team): pre-game projections the prop models use (home, script, team scoring)."""
    rows = []
    for side, o in (("h", "a"), ("a", "h")):
        rows.append(pd.DataFrame({
            "GAME_ID": m["GAME_ID"], "TEAM": m[f"{side}_TEAM"], "OPP": m[f"{o}_TEAM"], "home": int(side == "h"),
            "abs_margin": m["exp_margin_s"].abs(), "team_total": m["exp_total_s"],
            "team_pts": m[f"exp_{side}_s"], "opp_pts_allowed": m[f"{o}_s_drtg"], "b2b": m[f"{side}_b2b"]}))
    return pd.concat(rows, ignore_index=True)


def training(pg, pstate, m, sport):
    pg = pg.merge(pstate[["GAME_ID", "PID", "exp_min"]], on=["GAME_ID", "PID"], how="left")
    pg["exp_min"] = pg["exp_min"].fillna(0)
    env = game_env(m)
    pg = pg.merge(env[["GAME_ID", "TEAM", "OPP"]], on=["GAME_ID", "TEAM"], how="inner")
    pg = props.prep(pg, sport)
    df = props.feature_frame(pg, env.drop(columns="OPP"), sport)
    return df
