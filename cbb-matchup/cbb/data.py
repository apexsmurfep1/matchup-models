"""
CBB data layer: ESPN cache -> engine frames.

games      game_id, season (start year), date (ET), home_id, away_id, home_score,
           away_score, neutral, conf_game, kind (REG | CONFT | NCAA | OTHERPOST),
           note, time, venue, + DraftKings line from ESPN (spread_home, total,
           ml_home, ml_away) when posted
teams      per season: team_id, abbr, name (school), nick, color, alt, conf_id,
           conf, d1 (True if >= 10 games vs D1 that season)
team_games box score per team-game from summaries (current season)
players / production   rotation + early-season shares + inferred availability

Classification rules (from ESPN's own markers):
  NCAA tournament   season type 3 and note contains "Men's Basketball Championship"
  OTHERPOST         season type 3 otherwise (NIT, CBI, ...)
  CONFT             conference game with a note, on/after Feb 25 (conference tournaments)
  REG               everything else (incl. November multi-team events)
"""
from __future__ import annotations

import datetime as dt
import json
from pathlib import Path

import numpy as np
import pandas as pd

from .config import RAW, Params, DEFAULT
from .espn import load_json, SEASONS, _dates

NONDI = "NONDI"


def _ml(x):
    try:
        return int(x)
    except (TypeError, ValueError):
        return None


def parse_scoreboards(seasons) -> tuple[pd.DataFrame, pd.DataFrame]:
    games, teams = [], {}
    for s in seasons:
        for d in _dates(*SEASONS[s]):
            p = RAW / "scoreboard" / f"{d:%Y%m%d}.json.gz"
            if not p.exists():
                continue
            for e in load_json(p).get("events", []):
                c = e["competitions"][0]
                comp = {x["homeAway"]: x for x in c["competitors"]}
                if "home" not in comp or "away" not in comp:
                    continue
                note = (c.get("notes") or [{}])[0].get("headline", "") if c.get("notes") else ""
                stype = e.get("season", {}).get("type", 2)
                conf = bool(c.get("conferenceCompetition"))
                if stype == 3:
                    kind = "NCAA" if "Men's Basketball Championship" in note else "OTHERPOST"
                elif conf and note and f"{d:%m%d}" >= "0225" and d.month <= 4:
                    kind = "CONFT"
                else:
                    kind = "REG"
                done = c["status"]["type"].get("completed", False)
                odds = (c.get("odds") or [{}])[0] if c.get("odds") else {}
                row = dict(game_id=e["id"], season=s, date=d.isoformat(), kind=kind, note=note,
                           neutral=bool(c.get("neutralSite")), conf_game=conf,
                           home_id=comp["home"]["team"]["id"], away_id=comp["away"]["team"]["id"],
                           home_score=float(comp["home"]["score"]) if done else np.nan,
                           away_score=float(comp["away"]["score"]) if done else np.nan,
                           time=c["status"]["type"].get("shortDetail", ""),
                           tip_utc=c.get("date") or e.get("date") or "",
                           venue=(c.get("venue") or {}).get("fullName", ""),
                           spread_home=odds.get("spread"), total=odds.get("overUnder"),
                           ml_home=_ml((odds.get("homeTeamOdds") or {}).get("moneyLine")),
                           ml_away=_ml((odds.get("awayTeamOdds") or {}).get("moneyLine")),
                           book=(odds.get("provider") or {}).get("name"),
                           home_rank=(comp["home"].get("curatedRank") or {}).get("current", 99),
                           away_rank=(comp["away"].get("curatedRank") or {}).get("current", 99))
                games.append(row)
                for side in ("home", "away"):
                    t = comp[side]["team"]
                    teams[(s, t["id"])] = dict(season=s, team_id=t["id"], abbr=t.get("abbreviation", ""),
                                               name=t.get("location") or t.get("shortDisplayName", ""),
                                               nick=t.get("name", ""), display=t.get("displayName", ""),
                                               color="#" + (t.get("color") or "555555"),
                                               alt="#" + (t.get("alternateColor") or "999999"),
                                               conf_id=str(t.get("conferenceId", "")))
    g = pd.DataFrame(games).drop_duplicates("game_id").sort_values(["date", "game_id"]).reset_index(drop=True)
    t = pd.DataFrame(teams.values())
    # D1 = 10+ games in the D1 scoreboard that season
    cnt = pd.concat([g[["season", "home_id"]].rename(columns={"home_id": "team_id"}),
                     g[["season", "away_id"]].rename(columns={"away_id": "team_id"})]).value_counts()
    t["d1"] = [cnt.get((s, i), 0) >= 10 for s, i in zip(t.season, t.team_id)]
    members = {}
    for s_ in t.season.unique():
        f = RAW / f"conferences_{s_}.json"
        if f.exists():
            for tid, v in json.loads(f.read_text()).items():
                members[(s_, tid)] = v
    t["conf_id"] = [members.get((s_, i), {}).get("conf_id", "IND") for s_, i in zip(t.season, t.team_id)]
    t["conf"] = [members.get((s_, i), {}).get("conf", "Independent") for s_, i in zip(t.season, t.team_id)]
    t["conf_name"] = [members.get((s_, i), {}).get("conf_name", "Independent") for s_, i in zip(t.season, t.team_id)]
    return g, t


def _split(v):
    try:
        a, b = str(v).split("-")
        return float(a), float(b)
    except ValueError:
        return np.nan, np.nan


def parse_summaries(game_ids) -> tuple[pd.DataFrame, pd.DataFrame]:
    tg_rows, pl_rows = [], []
    for gid in game_ids:
        p = RAW / "summary" / f"{gid}.json.gz"
        if not p.exists():
            continue
        b = load_json(p).get("boxscore", {})
        tms = b.get("teams", [])
        if len(tms) != 2:
            continue
        stat = []
        for t in tms:
            s = {x["name"]: x.get("displayValue") for x in t.get("statistics", [])}
            fgm, fga = _split(s.get("fieldGoalsMade-fieldGoalsAttempted"))
            tpm, tpa = _split(s.get("threePointFieldGoalsMade-threePointFieldGoalsAttempted"))
            ftm, fta = _split(s.get("freeThrowsMade-freeThrowsAttempted"))
            num = lambda k: float(s.get(k) or 0)
            stat.append(dict(team_id=t["team"]["id"], FGM=fgm, FGA=fga, FG3M=tpm, FG3A=tpa, FTM=ftm, FTA=fta,
                             OREB=num("offensiveRebounds"), DREB=num("defensiveRebounds"),
                             TOV=num("totalTurnovers") or num("turnovers"), AST=num("assists"),
                             PTS=2 * fgm + tpm + ftm))
        for i in (0, 1):
            me, op = stat[i], stat[1 - i]
            row = {"game_id": gid, "team_id": me["team_id"], "opp_id": op["team_id"], **me}
            row.update({"o_" + k: v for k, v in op.items() if k != "team_id"})
            pm = me["FGA"] - me["OREB"] + me["TOV"] + 0.44 * me["FTA"]
            po = op["FGA"] - op["OREB"] + op["TOV"] + 0.44 * op["FTA"]
            row["poss"] = (pm + po) / 2
            tg_rows.append(row)
        for team in b.get("players", []):
            tid = team["team"]["id"]
            st = team["statistics"][0]
            keys = st.get("keys", [])
            for a in st.get("athletes", []):
                if a.get("didNotPlay") or not a.get("stats"):
                    continue
                v = dict(zip(keys, a["stats"]))
                try:
                    mins = float(v.get("minutes") or 0)
                except ValueError:
                    mins = 0.0
                if mins <= 0:
                    continue
                fgm, fga = _split(v.get("fieldGoalsMade-fieldGoalsAttempted"))
                tpm, tpa = _split(v.get("threePointFieldGoalsMade-threePointFieldGoalsAttempted"))
                ftm, fta = _split(v.get("freeThrowsMade-freeThrowsAttempted"))
                f = lambda k: float(v.get(k) or 0)
                ath = a.get("athlete", {})
                pl_rows.append(dict(game_id=gid, team_id=tid, player_id=ath.get("id"), name=ath.get("displayName"),
                                    pos=(ath.get("position") or {}).get("abbreviation", "F"),
                                    jersey=ath.get("jersey", ""), starter=bool(a.get("starter")), MIN=mins,
                                    PTS=f("points"), FGA=fga, FG3A=tpa, FG3M=tpm, FTA=fta, REB=f("rebounds"),
                                    AST=f("assists"), TOV=f("turnovers"), STL=f("steals"), BLK=f("blocks"),
                                    OREB=f("offensiveRebounds")))
    return pd.DataFrame(tg_rows), pd.DataFrame(pl_rows)


GROUP = {"G": "Guards", "F": "Wings", "C": "Bigs"}
SLOTS = ["PG", "SG", "SF", "PF", "C"]
PORDER = {"G": 0, "F": 1, "C": 2}


def build_players(pl: pd.DataFrame, games: pd.DataFrame, season: int, params: Params = DEFAULT):
    """Rotation (last 5 games), early-season production shares and inferred availability."""
    gd = games.set_index("game_id").date
    pl = pl.assign(date=pl.game_id.map(gd), usage=pl.FGA + 0.44 * pl.FTA + pl.TOV, stocks=pl.STL + pl.BLK)
    rot_rows, prod_rows = [], []
    for tid, d in pl.groupby("team_id"):
        dates = sorted(d.date.unique())
        n = len(dates)
        early = d[d.date <= dates[min(params.early_games, n) - 1]]
        recent = d[d.date >= dates[max(0, n - 5)]]
        last1, last2 = set(d[d.date == dates[-1]].player_id), set(d[d.date >= dates[max(0, n - 2)]].player_id)
        agg = early.groupby(["player_id", "name", "pos"]).agg(
            mins=("MIN", "sum"), usage=("usage", "sum"), pts=("PTS", "sum"), reb=("REB", "sum"),
            ast=("AST", "sum"), stocks=("stocks", "sum")).reset_index()
        comp = sum(w * agg[c] / max(agg[c].sum(), 1e-9) for c, w in
                   (("mins", .35), ("usage", .25), ("pts", .15), ("reb", .10), ("ast", .10), ("stocks", .05)))
        agg["team_share"] = comp / comp.sum()
        starters5 = set(agg.nlargest(5, "mins").player_id)
        agg["group"] = [GROUP.get(p, "Wings") if pid in starters5 else "Bench" for pid, p in zip(agg.player_id, agg.pos)]
        agg["group_share"] = agg.team_share / agg.groupby("group").team_share.transform("sum")
        last_play = d.groupby("player_id").date.max()
        agg["games_missed"] = [sum(1 for x in dates if x > last_play.get(pid, "")) for pid in agg.player_id]
        agg["team_games"] = n
        regular = agg.mins / max(agg.mins.sum(), 1e-9) >= params.regular_min_share  # share of team minutes
        status = []
        for pid, reg in zip(agg.player_id, regular):
            if not reg or n < 3:
                status.append("")
            elif pid not in last2:
                status.append("SAT LAST 2+")
            elif pid not in last1:
                status.append("SAT LAST GAME")
            else:
                status.append("")
        agg["status"] = status
        agg["team_id"] = tid
        prod_rows.append(agg)
        r = recent.groupby(["player_id", "name", "pos"]).agg(
            mins=("MIN", "sum"), gp=("game_id", "nunique"), ppg=("PTS", "mean"), rpg=("REB", "mean"),
            apg=("AST", "mean"), fg3a=("FG3A", "mean"), fg3m=("FG3M", "mean"), fta=("FTA", "mean"),
            tov=("TOV", "mean"), oreb=("OREB", "mean"), stl=("STL", "mean"), blk=("BLK", "mean"),
            usage=("usage", "mean"), jersey=("jersey", "last")).reset_index()
        nr = recent.date.nunique()
        r["mpg"] = r.mins / max(nr, 1)
        r = r.sort_values("mpg", ascending=False).head(11).reset_index(drop=True)
        st5 = r.head(5).assign(o=lambda x: x.pos.map(PORDER).fillna(1)).sort_values(["o", "mpg"], ascending=[True, False])
        slot = dict(zip(st5.player_id, SLOTS))
        k = 0
        for row in r.itertuples():
            if row.player_id in slot:
                sl = slot[row.player_id]
            else:
                k += 1
                sl = f"B{k}"
            rot_rows.append(dict(team_id=tid, player_id=row.player_id, name=row.name, pos=row.pos, slot=sl,
                                 jersey=row.jersey, mpg=round(row.mpg, 1), gp10=int(row.gp),
                                 **{c: round(float(getattr(row, c)), 1) for c in
                                    ("ppg", "rpg", "apg", "fg3a", "fg3m", "fta", "tov", "oreb", "stl", "blk", "usage")}))
    return pd.DataFrame(rot_rows), pd.concat(prod_rows, ignore_index=True)


def load_bundle(season: int = 2026, history=range(2021, 2027), params: Params = DEFAULT) -> dict:
    games, teams = parse_scoreboards([s for s in history if s in SEASONS])
    cur = games[(games.season == season) & games.home_score.notna()]
    tg, pl = parse_summaries(cur.game_id.tolist())
    rot, prod = build_players(pl, games, season, params) if len(pl) else (pd.DataFrame(), pd.DataFrame())
    tg = tg.merge(games[["game_id", "season", "date", "kind", "home_id", "neutral"]], on="game_id", how="left")
    tg["home"] = ((tg.team_id == tg.home_id) & ~tg.neutral).astype(int)
    return {"games": games, "teams": teams, "team_games": tg, "players": rot, "production": prod,
            "season": season, "results_through": cur.date.max() if len(cur) else None}
