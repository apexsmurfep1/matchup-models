"""
Data layer. Reads the NBA Stats caches written by the user's existing
`nba-model` pipeline (read-only) and builds the engine's frames:

games        game_id, season (start year), game_type REG|POST, date, home_team,
             away_team, home_score, away_score, location (Home|Neutral)
             - completed games from team game logs; future games from the
               season schedule (no scores).
team_games   one row per team per game with own AND opponent box score and
             possessions: poss = FGA - OREB + TOV + 0.44*FTA (avg of both sides)
players      current-season rotation: player_id, name, team, pos, group,
             slot (PG/SG/SF/PF/C for the 5 projected starters, B1..B8 bench),
             mpg_last10, games, key (injury-report name key)
production   early-season production share per player (first `early_games`
             team games): team_share (of whole team) and group_share
injuries     latest official NBA injury report: team, key, name, status, reason

Choices (data, not model):
* Projected starters = top 5 by minutes over each team's last 10 games, ordered
  G -> G-F -> F -> F-C -> C into PG, SG, SF, PF, C. Bench = next 8.
* Position groups use the EARLY-season role (top-5 early minutes = starters,
  grouped by listed position into Guards/Wings/Bigs; everyone else = Bench),
  so a starter who is now injured still counts against his starting group.
* Composite production = 0.35 minutes + 0.25 usage (FGA+0.44FTA+TOV) + 0.15 pts
  + 0.10 reb + 0.10 ast + 0.05 stocks (shares within team).
"""
from __future__ import annotations

import re
import unicodedata
from pathlib import Path

import numpy as np
import pandas as pd

from .config import Params, DEFAULT, NBA_MODEL_RAW
from .league import TEAMS, TEAM_FIX

INTERNATIONAL = {"NBA Mexico City Game", "NBA Paris Game", "NBA Manchester Game", "NBA London Game",
                 "NBA Berlin Game", "NBA Abu Dhabi Game"}
POS_ORDER = {"G": 0, "G-F": 1, "F-G": 2, "F": 3, "F-C": 4, "C-F": 5, "C": 6}
GROUP_OF_POS = {"G": "Guards", "G-F": "Wings", "F-G": "Wings", "F": "Wings",
                "F-C": "Bigs", "C-F": "Bigs", "C": "Bigs"}
SLOTS = ["PG", "SG", "SF", "PF", "C"]


def norm(s: str) -> str:
    s = unicodedata.normalize("NFKD", str(s)).encode("ascii", "ignore").decode()
    return re.sub(r"[^a-z]", "", s.lower())


def key_from_full(full: str) -> str:
    first, _, last = str(full).strip().partition(" ")
    return norm(last) + "|" + norm(first)


def _fix(df, cols):
    for c in cols:
        df[c] = df[c].replace(TEAM_FIX)
    return df


def load_team_logs(raw: Path = NBA_MODEL_RAW) -> pd.DataFrame:
    frames = []
    for f in sorted(raw.glob("teamlog_*_*.csv")):
        _, season, kind = f.stem.split("_")
        df = pd.read_csv(f, dtype={"GAME_ID": str})
        if df.empty:
            continue
        df["season"] = int(season)
        df["game_type"] = "POST" if kind == "po" else "REG"
        frames.append(df)
    tl = pd.concat(frames, ignore_index=True)
    tl["TEAM_ABBREVIATION"] = tl["TEAM_ABBREVIATION"].replace(TEAM_FIX)
    tl["home"] = tl["MATCHUP"].str.contains(" vs. ")
    tl["GAME_ID"] = tl["GAME_ID"].str.lstrip("0")
    return tl


def build_games(tl: pd.DataFrame, schedule: pd.DataFrame | None, season: int) -> pd.DataFrame:
    h = tl[tl.home].set_index("GAME_ID")
    a = tl[~tl.home].set_index("GAME_ID")
    both = h.index.intersection(a.index)
    h, a = h.loc[both], a.loc[both]
    games = pd.DataFrame({
        "game_id": both, "season": h["season"].values, "game_type": h["game_type"].values,
        "date": pd.to_datetime(h["GAME_DATE"]).dt.strftime("%Y-%m-%d").values,
        "home_team": h["TEAM_ABBREVIATION"].values, "away_team": a["TEAM_ABBREVIATION"].values,
        "home_score": h["PTS"].values.astype(float), "away_score": a["PTS"].values.astype(float),
        "location": "Home", "time": "", "arena": "",
    })
    if schedule is not None:
        s = schedule.copy()
        s["game_id"] = s["gameId"].astype(str).str.lstrip("0")
        s = s[s.game_id.str[:1] == "2"].dropna(subset=["homeTeam_teamTricode", "awayTeam_teamTricode"])
        s = _fix(s, ["homeTeam_teamTricode", "awayTeam_teamTricode"])
        meta = s.set_index("game_id")
        loc = np.where(s.get("isNeutral", False).astype(bool) | s.get("gameLabel", "").isin(INTERNATIONAL),
                       "Neutral", "Home")
        neutral = dict(zip(s.game_id, loc))
        games["location"] = games.game_id.map(neutral).fillna(games["location"])
        games["time"] = games.game_id.map(meta.get("gameStatusText", pd.Series(dtype=str))).fillna("")
        games["arena"] = games.game_id.map(meta.get("arenaName", pd.Series(dtype=str))).fillna("")
        future = s[~s.game_id.isin(games.game_id)]
        fut = pd.DataFrame({
            "game_id": future.game_id, "season": season, "game_type": "REG",
            "date": future["gameDateEst"].str[:10], "home_team": future["homeTeam_teamTricode"],
            "away_team": future["awayTeam_teamTricode"], "home_score": np.nan, "away_score": np.nan,
            "location": [neutral[g] for g in future.game_id],
            "time": future.get("gameStatusText", ""), "arena": future.get("arenaName", ""),
        })
        games = pd.concat([games, fut], ignore_index=True)
    games = games[games.home_team.isin(TEAMS) & games.away_team.isin(TEAMS)]
    return games.sort_values(["date", "game_id"]).reset_index(drop=True)


def build_team_games(tl: pd.DataFrame) -> pd.DataFrame:
    cols = ["PTS", "FGA", "FGM", "FG3A", "FG3M", "FTA", "FTM", "OREB", "DREB", "TOV", "AST", "STL", "BLK"]
    t = tl[["GAME_ID", "season", "game_type", "GAME_DATE", "TEAM_ABBREVIATION", "home"] + cols].copy()
    o = t[["GAME_ID", "TEAM_ABBREVIATION"] + cols].rename(columns={c: "o_" + c for c in cols})
    o = o.rename(columns={"TEAM_ABBREVIATION": "opponent"})
    m = t.merge(o, on="GAME_ID")
    m = m[m.TEAM_ABBREVIATION != m.opponent]
    poss_t = m.FGA - m.OREB + m.TOV + 0.44 * m.FTA
    poss_o = m.o_FGA - m.o_OREB + m.o_TOV + 0.44 * m.o_FTA
    m["poss"] = (poss_t + poss_o) / 2
    m = m.rename(columns={"GAME_ID": "game_id", "TEAM_ABBREVIATION": "team", "GAME_DATE": "date"})
    m["date"] = pd.to_datetime(m["date"]).dt.strftime("%Y-%m-%d")
    m["home"] = m["home"].astype(int)
    return m[m.team.isin(TEAMS) & m.opponent.isin(TEAMS)].reset_index(drop=True)


def build_players(raw: Path, season: int, params: Params = DEFAULT) -> tuple[pd.DataFrame, pd.DataFrame]:
    pl = pd.read_csv(raw / f"playerlog_{season}_rs.csv", dtype={"GAME_ID": str})
    pl["TEAM_ABBREVIATION"] = pl["TEAM_ABBREVIATION"].replace(TEAM_FIX)
    pl = pl[pl.TEAM_ABBREVIATION.isin(TEAMS)].copy()
    pl["date"] = pd.to_datetime(pl.GAME_DATE)
    pos = pd.read_csv(raw / f"positions_{season}.csv").drop_duplicates("PLAYER_ID").set_index("PLAYER_ID").POSITION
    pl["pos"] = pl.PLAYER_ID.map(pos).fillna("F")
    pl["usage"] = pl.FGA + 0.44 * pl.FTA + pl.TOV
    pl["reb"] = pl.OREB + pl.DREB
    pl["stocks"] = pl.STL + pl.BLK

    prod_rows, roster_rows = [], []
    for team, d in pl.groupby("TEAM_ABBREVIATION"):
        gdates = sorted(d.date.unique())
        early = d[d.date <= gdates[min(params.early_games, len(gdates)) - 1]]
        last10 = d[d.date >= gdates[max(0, len(gdates) - 10)]]
        # ---- early-season production shares
        agg = early.groupby(["PLAYER_ID", "PLAYER_NAME", "pos"]).agg(
            mins=("MIN", "sum"), usage=("usage", "sum"), pts=("PTS", "sum"), reb=("reb", "sum"),
            ast=("AST", "sum"), stocks=("stocks", "sum"), gp=("GAME_ID", "nunique")).reset_index()
        comp = sum(w * agg[c] / max(agg[c].sum(), 1e-9) for c, w in
                   (("mins", .35), ("usage", .25), ("pts", .15), ("reb", .10), ("ast", .10), ("stocks", .05)))
        agg["team_share"] = comp / comp.sum()
        early_starters = set(agg.nlargest(5, "mins").PLAYER_ID)
        agg["group"] = [GROUP_OF_POS.get(p, "Wings") if pid in early_starters else "Bench"
                        for pid, p in zip(agg.PLAYER_ID, agg.pos)]
        agg["group_share"] = agg.team_share / agg.groupby("group").team_share.transform("sum")
        agg["team"] = team
        agg["mpg_early"] = agg.mins / agg.gp.clip(lower=1)
        prod_rows.append(agg)
        # ---- current rotation (last 10 team games)
        n10 = last10.date.nunique()
        r = last10.groupby(["PLAYER_ID", "PLAYER_NAME", "pos"]).agg(
            mins=("MIN", "sum"), gp=("GAME_ID", "nunique"), pts=("PTS", "mean"), reb=("reb", "mean"),
            ast=("AST", "mean"), fg3a=("FG3A", "mean"), fg3m=("FG3M", "mean"), fta=("FTA", "mean"),
            tov=("TOV", "mean"), oreb=("OREB", "mean"), stl=("STL", "mean"), blk=("BLK", "mean"),
            usage=("usage", "mean")).reset_index()
        r["mpg_last10"] = r.mins / n10
        r = r.sort_values("mpg_last10", ascending=False).head(13).reset_index(drop=True)
        starters = r.head(5).copy()
        starters["o"] = starters.pos.map(POS_ORDER).fillna(3)
        starters = starters.sort_values(["o", "mpg_last10"], ascending=[True, False])
        slot = {pid: s for pid, s in zip(starters.PLAYER_ID, SLOTS)}
        k = 0
        for row in r.itertuples():
            if row.PLAYER_ID in slot:
                sl = slot[row.PLAYER_ID]
            else:
                k += 1
                sl = f"B{k}"
            roster_rows.append(dict(team=team, player_id=int(row.PLAYER_ID), name=row.PLAYER_NAME, pos=row.pos,
                                    slot=sl, mpg_last10=round(row.mpg_last10, 1), gp_last10=int(row.gp),
                                    ppg=round(row.pts, 1), rpg=round(row.reb, 1), apg=round(row.ast, 1),
                                    fg3a=round(row.fg3a, 1), fg3m=round(row.fg3m, 1), fta=round(row.fta, 1),
                                    tov=round(row.tov, 1), oreb=round(row.oreb, 1), stl=round(row.stl, 1),
                                    blk=round(row.blk, 1), usage=round(row.usage, 1)))
    production = pd.concat(prod_rows, ignore_index=True).rename(columns={"PLAYER_ID": "player_id",
                                                                          "PLAYER_NAME": "name"})
    production["key"] = production.name.map(key_from_full)
    players = pd.DataFrame(roster_rows)
    players["key"] = players.name.map(key_from_full)
    # team games played & each player's last appearance (for "already priced" absences)
    last_game = pl.groupby(["TEAM_ABBREVIATION", "PLAYER_ID"]).date.max()
    team_dates = pl.groupby("TEAM_ABBREVIATION").date.unique()
    production["team_games"] = production.team.map(lambda t: len(team_dates[t]))
    production["games_missed"] = [
        int(sum(1 for x in team_dates[t] if x > last_game.get((t, pid), pd.Timestamp.min)))
        for t, pid in zip(production.team, production.player_id)]
    return players, production


def load_injuries(raw: Path) -> pd.DataFrame:
    f = raw / "injury_report_latest.csv"
    if not f.exists():
        return pd.DataFrame(columns=["team", "key", "name", "status", "reason", "game_date", "source"])
    i = pd.read_csv(f)
    out = pd.DataFrame({
        "team": i["TEAM"].replace(TEAM_FIX), "key": i["NAME_KEY"],
        "name": i["PlayerName"].map(lambda s: " ".join(reversed(str(s).split(",", 1))).strip()),
        "status": i["Status"].str.upper().fillna(""), "reason": i["Reason"].fillna(""),
        "game_date": pd.to_datetime(i["GAME_DATE"]).dt.strftime("%Y-%m-%d"), "source": i.get("SOURCE", ""),
    })
    out["reason"] = out.reason.str.replace("Injury/Illness - ", "", regex=False)
    return out


def load_lines(raw: Path) -> pd.DataFrame:
    f = raw / "lines_upcoming.csv"
    return pd.read_csv(f) if f.exists() else pd.DataFrame()


def load_bundle(raw: Path = NBA_MODEL_RAW, season: int = 2026, params: Params = DEFAULT) -> dict:
    tl = load_team_logs(raw)
    sched_f = raw / f"schedule_{season}.csv"
    schedule = pd.read_csv(sched_f, dtype={"gameId": str}) if sched_f.exists() else None
    games = build_games(tl, schedule, season)
    team_games = build_team_games(tl)
    players, production = build_players(raw, season, params)
    return {"games": games, "team_games": team_games, "players": players, "production": production,
            "injuries": load_injuries(raw), "lines": load_lines(raw), "season": season,
            "results_through": str(tl[tl.season == season].GAME_DATE.max())[:10]}
