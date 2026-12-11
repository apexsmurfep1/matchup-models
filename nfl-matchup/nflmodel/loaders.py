"""
Data loading. Everything downstream expects these frames:

games        nflverse `games.csv` schema: game_id, season, game_type, week, gameday,
             gametime, away_team, away_score, home_team, home_score, location,
             div_game, [spread_line, total_line, home_moneyline, away_moneyline],
             optional quarter scores home_q1..q4/home_ot, away_q1..q4/away_ot,
             optional network.
team_games   one row per team per game: game_id, season, week, team, opponent, home,
             points_for, points_against, pass_att, pass_yds, rush_att, rush_yds,
             sacks_allowed, dropbacks, turnovers
players      team, player_id, name, position, group, slot, jersey, starter, backup_slot
             (official/human-curated Week-1 depth chart; see README for slot names)
production   team, player_id, group, metric, value, share   (early-season shares)
injuries     season, week, team, gsis_id, full_name, position, report_status,
             practice_status, report_primary_injury        (nflverse `injuries` schema)

Real-data sources (all public, nflverse-data GitHub releases):
  games:      https://github.com/nflverse/nfldata/raw/master/data/games.csv
  team stats: https://github.com/nflverse/nflverse-data/releases/download/stats_team/stats_team_week_{season}.csv
  injuries:   https://github.com/nflverse/nflverse-data/releases/download/injuries/injuries_{season}.csv
"""
from __future__ import annotations

import json
from pathlib import Path

import pandas as pd

TEAM_FIX = {"LA": "LAR", "OAK": "LV", "SD": "LAC", "STL": "LAR", "WSH": "WAS", "JAC": "JAX"}


def _fix_teams(df: pd.DataFrame, cols) -> pd.DataFrame:
    for c in cols:
        if c in df.columns:
            df[c] = df[c].replace(TEAM_FIX)
    return df


def load_games(path: str | Path, min_season: int | None = None) -> pd.DataFrame:
    g = pd.read_csv(path)
    g = _fix_teams(g, ["home_team", "away_team"])
    if min_season:
        g = g[g["season"] >= min_season]
    if "location" not in g.columns:
        g["location"] = "Home"
    return g.reset_index(drop=True)


def team_games_from_nflverse(team_stats: pd.DataFrame, games: pd.DataFrame) -> pd.DataFrame:
    """Map nflverse `stats_team_week` columns onto the engine's team_games schema."""
    ts = _fix_teams(team_stats.copy(), ["team", "opponent_team"])
    ts = ts[ts.get("season_type", "REG") == "REG"]
    fum = sum(ts.get(c, 0) for c in ("sack_fumbles_lost", "rushing_fumbles_lost", "receiving_fumbles_lost"))
    out = pd.DataFrame({
        "season": ts["season"], "week": ts["week"], "team": ts["team"], "opponent": ts["opponent_team"],
        "pass_att": ts["attempts"], "pass_yds": ts["passing_yards"], "rush_att": ts["carries"],
        "rush_yds": ts["rushing_yards"], "sacks_allowed": ts["sacks_suffered"],
        "dropbacks": ts["attempts"] + ts["sacks_suffered"],
        "turnovers": ts["passing_interceptions"] + fum,
    })
    g = games[["game_id", "season", "week", "home_team", "away_team", "home_score", "away_score"]]
    home = out.merge(g, left_on=["season", "week", "team", "opponent"],
                     right_on=["season", "week", "home_team", "away_team"])
    home = home.assign(home=1, points_for=home.home_score, points_against=home.away_score)
    away = out.merge(g, left_on=["season", "week", "team", "opponent"],
                     right_on=["season", "week", "away_team", "home_team"])
    away = away.assign(home=0, points_for=away.away_score, points_against=away.home_score)
    cols = ["game_id", "season", "week", "team", "opponent", "home", "points_for", "points_against",
            "pass_att", "pass_yds", "rush_att", "rush_yds", "sacks_allowed", "dropbacks", "turnovers"]
    return pd.concat([home[cols], away[cols]]).dropna(subset=["points_for"]).reset_index(drop=True)


def load_injuries(path: str | Path, season: int, week: int) -> pd.DataFrame:
    inj = pd.read_csv(path)
    inj = _fix_teams(inj, ["team"])
    inj = inj[(inj["season"] == season) & (inj["week"] == week)].copy()
    inj["report_status"] = inj["report_status"].fillna("").str.upper()
    inj["practice_status"] = (inj["practice_status"].fillna("").str.upper()
                              .str.replace("DID NOT PARTICIPATE IN PRACTICE", "DNP")
                              .str.replace("LIMITED PARTICIPATION IN PRACTICE", "LIMITED")
                              .str.replace("FULL PARTICIPATION IN PRACTICE", "FULL"))
    return inj


def load_bundle(data_dir: str | Path) -> dict[str, pd.DataFrame]:
    d = Path(data_dir)
    return {
        "games": load_games(d / "games.csv"),
        "team_games": pd.read_csv(d / "team_games.csv"),
        "players": pd.read_csv(d / "players.csv"),
        "production": pd.read_csv(d / "production.csv"),
        "injuries": pd.read_csv(d / "injuries.csv").fillna(""),
        "demo": (d / "DEMO_DATA.txt").exists(),
        "game_control": (pd.read_csv(d / "game_control.csv", index_col=0)["game_control"]
                         if (d / "game_control.csv").exists() else None),
        "meta": json.loads((d / "meta.json").read_text()) if (d / "meta.json").exists() else {},
    }
