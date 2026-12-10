"""
Parse ESPN box scores into team-game and player-game tables, per sport.

team_games: one row per team per game (completed and upcoming), the NBAholic shape:
    GAME_ID, GAME_DATE, TIPOFF_UTC, SEASON, IS_PLAYOFFS, TEAM, OPP, HOME, NEUTRAL, COMPLETED, VENUE_NAME, LABEL,
    pts, opp_pts + the sport's box metrics (see SPORT_STATS)
player_games: one row per player per completed game with minutes (or a role proxy) and stat columns.
"""
from __future__ import annotations

import datetime as dt
from pathlib import Path

import numpy as np
import pandas as pd

from pate.espn import ROOT, load

SOCCER_LEAGUES = {"eng.1": "Premier League", "esp.1": "LaLiga", "ita.1": "Serie A", "ger.1": "Bundesliga",
                  "fra.1": "Ligue 1"}


def _num(x):
    try:
        return float(x)
    except (TypeError, ValueError):
        return np.nan


def _pair(s, sep="-"):
    try:
        a, b = str(s).replace("/", "-").split("-")[:2]
        return float(a), float(b)
    except Exception:
        return np.nan, np.nan


def _mmss(s):
    try:
        m, sec = str(s).split(":")
        return int(m) + int(sec) / 60
    except Exception:
        return np.nan


def season_of(sport: str, date: pd.Timestamp, header_year=None) -> int:
    """Start year of the season."""
    if sport == "cfb":
        return date.year if date.month >= 6 else date.year - 1
    if sport == "soccer":
        return date.year if date.month >= 7 else date.year - 1
    # nhl / cbb: Oct/Nov start
    return date.year if date.month >= 8 else date.year - 1


# ----------------------------------------------------------------------------- team stat extraction
def _team_stats(sport, stats: dict) -> dict:
    g = lambda k: stats.get(k)
    if sport == "cbb":
        fgm, fga = _pair(g("fieldGoalsMade-fieldGoalsAttempted"))
        f3m, f3a = _pair(g("threePointFieldGoalsMade-threePointFieldGoalsAttempted"))
        ftm, fta = _pair(g("freeThrowsMade-freeThrowsAttempted"))
        return dict(FGM=fgm, FGA=fga, FG3M=f3m, FG3A=f3a, FTM=ftm, FTA=fta, OREB=_num(g("offensiveRebounds")),
                    DREB=_num(g("defensiveRebounds")), AST=_num(g("assists")),
                    TOV=_num(g("totalTurnovers")) if g("totalTurnovers") is not None else _num(g("turnovers")),
                    STL=_num(g("steals")), BLK=_num(g("blocks")))
    if sport == "nhl":
        return dict(SOG=_num(g("shotsTotal")), PPG=_num(g("powerPlayGoals")), PPO=_num(g("powerPlayOpportunities")),
                    FOW_PCT=_num(g("faceoffPercent")), HITS=_num(g("hits")), BLK=_num(g("blockedShots")),
                    PIM=_num(g("penaltyMinutes")), GIVE=_num(g("giveaways")), TAKE=_num(g("takeaways")))
    if sport == "cfb":
        c3, a3 = _pair(g("thirdDownEff"))
        comp, att = _pair(g("completionAttempts"))
        pen_n, pen_y = _pair(g("totalPenaltiesYards"))
        return dict(YDS=_num(g("totalYards")), PASS_YDS=_num(g("netPassingYards")), PASS_ATT=att, COMP=comp,
                    RUSH_YDS=_num(g("rushingYards")), RUSH_ATT=_num(g("rushingAttempts")), TO=_num(g("turnovers")),
                    THIRD_C=c3, THIRD_A=a3, PEN_YDS=pen_y, FD=_num(g("firstDowns")),
                    TOP=_mmss(g("possessionTime")))
    if sport == "soccer":
        return dict(SH=_num(g("totalShots")), SOT=_num(g("shotsOnTarget")), POSS=_num(g("possessionPct")),
                    COR=_num(g("wonCorners")), FOULS=_num(g("foulsCommitted")), YC=_num(g("yellowCards")),
                    RC=_num(g("redCards")), PASS_PCT=_num(g("passPct")), TKL=_num(g("effectiveTackles")))
    return {}


def _derive(sport, df: pd.DataFrame) -> pd.DataFrame:
    """Per-game metrics from own + opponent box columns (OPP_ prefix)."""
    df["win"] = (df["pts"] > df["opp_pts"]).astype(float)
    df["margin"] = df["pts"] - df["opp_pts"]
    if sport == "cbb":
        poss = df["FGA"] - df["OREB"] + df["TOV"] + 0.475 * df["FTA"]
        opp_poss = df["OPP_FGA"] - df["OPP_OREB"] + df["OPP_TOV"] + 0.475 * df["OPP_FTA"]
        gp = (poss + opp_poss) / 2
        df["pace"] = gp
        df["ortg"] = 100 * df["pts"] / gp
        df["drtg"] = 100 * df["opp_pts"] / gp
        df["efg"] = (df["FGM"] + 0.5 * df["FG3M"]) / df["FGA"]
        df["tov_pct"] = df["TOV"] / gp
        df["orb_pct"] = df["OREB"] / (df["OREB"] + df["OPP_DREB"])
        df["ftr"] = df["FTM"] / df["FGA"]
        df["opp_efg"] = (df["OPP_FGM"] + 0.5 * df["OPP_FG3M"]) / df["OPP_FGA"]
        df["opp_tov_pct"] = df["OPP_TOV"] / gp
        df["drb_pct"] = df["DREB"] / (df["DREB"] + df["OPP_OREB"])
        df["opp_ftr"] = df["OPP_FTM"] / df["OPP_FGA"]
        df["fg3a_rate"] = df["FG3A"] / df["FGA"]
        df["fg3_pct"] = df["FG3M"] / df["FG3A"].where(df["FG3A"] > 0)
    elif sport == "nhl":
        df["pace"] = df["SOG"] + df["OPP_SOG"]
        df["ortg"] = df["pts"]
        df["drtg"] = df["opp_pts"]
        df["sog"] = df["SOG"]
        df["sog_a"] = df["OPP_SOG"]
        df["sog_share"] = df["SOG"] / (df["SOG"] + df["OPP_SOG"])
        df["sh_pct"] = df["pts"] / df["SOG"].where(df["SOG"] > 0)
        df["sv_pct"] = 1 - df["opp_pts"] / df["OPP_SOG"].where(df["OPP_SOG"] > 0)
        df["pp_pct"] = df["PPG"] / df["PPO"].where(df["PPO"] > 0)
        df["pk_pct"] = 1 - df["OPP_PPG"] / df["OPP_PPO"].where(df["OPP_PPO"] > 0)
        df["ppo"] = df["PPO"]
        df["fo_pct"] = df["FOW_PCT"] / 100
    elif sport == "cfb":
        plays = df["PASS_ATT"] + df["RUSH_ATT"]
        oplays = df["OPP_PASS_ATT"] + df["OPP_RUSH_ATT"]
        df["pace"] = plays + oplays
        df["ortg"] = df["pts"]
        df["drtg"] = df["opp_pts"]
        df["ypp"] = df["YDS"] / plays
        df["opp_ypp"] = df["OPP_YDS"] / oplays
        df["pass_ypa"] = df["PASS_YDS"] / df["PASS_ATT"].where(df["PASS_ATT"] > 0)
        df["rush_ypc"] = df["RUSH_YDS"] / df["RUSH_ATT"].where(df["RUSH_ATT"] > 0)
        df["opp_pass_ypa"] = df["OPP_PASS_YDS"] / df["OPP_PASS_ATT"].where(df["OPP_PASS_ATT"] > 0)
        df["opp_rush_ypc"] = df["OPP_RUSH_YDS"] / df["OPP_RUSH_ATT"].where(df["OPP_RUSH_ATT"] > 0)
        df["to_margin"] = df["OPP_TO"] - df["TO"]
        df["third_pct"] = df["THIRD_C"] / df["THIRD_A"].where(df["THIRD_A"] > 0)
        df["opp_third_pct"] = df["OPP_THIRD_C"] / df["OPP_THIRD_A"].where(df["OPP_THIRD_A"] > 0)
        df["pass_rate"] = df["PASS_ATT"] / plays
        df["pen_yds"] = df["PEN_YDS"]
    elif sport == "soccer":
        df["pace"] = df["SH"] + df["OPP_SH"]
        df["ortg"] = df["pts"]
        df["drtg"] = df["opp_pts"]
        df["shots"] = df["SH"]
        df["shots_a"] = df["OPP_SH"]
        df["sot"] = df["SOT"]
        df["sot_a"] = df["OPP_SOT"]
        df["sot_share"] = df["SOT"] / (df["SOT"] + df["OPP_SOT"]).where((df["SOT"] + df["OPP_SOT"]) > 0)
        df["conv"] = df["pts"] / df["SOT"].where(df["SOT"] > 0)
        df["opp_conv"] = df["opp_pts"] / df["OPP_SOT"].where(df["OPP_SOT"] > 0)
        df["poss"] = df["POSS"] / 100
        df["corners"] = df["COR"]
        df["corners_a"] = df["OPP_COR"]
        df["draw"] = (df["pts"] == df["opp_pts"]).astype(float)
        df["cards"] = df["YC"] + 2 * df["RC"]
    df["net"] = df["ortg"] - df["drtg"]
    return df


SPORT_STATS = {
    "cbb": ["ortg", "drtg", "net", "pace", "efg", "tov_pct", "orb_pct", "ftr", "opp_efg", "opp_tov_pct", "drb_pct",
            "opp_ftr", "fg3a_rate", "fg3_pct", "win", "margin", "pts", "opp_pts"],
    "nhl": ["ortg", "drtg", "net", "pace", "sog", "sog_a", "sog_share", "sh_pct", "sv_pct", "pp_pct", "pk_pct", "ppo",
            "fo_pct", "win", "margin", "pts", "opp_pts"],
    "cfb": ["ortg", "drtg", "net", "pace", "ypp", "opp_ypp", "pass_ypa", "rush_ypc", "opp_pass_ypa", "opp_rush_ypc",
            "to_margin", "third_pct", "opp_third_pct", "pass_rate", "pen_yds", "win", "margin", "pts", "opp_pts"],
    "soccer": ["ortg", "drtg", "net", "pace", "shots", "shots_a", "sot", "sot_a", "sot_share", "conv", "opp_conv",
               "poss", "corners", "corners_a", "draw", "cards", "win", "margin", "pts", "opp_pts"],
}
ROLL_STATS = {
    "cbb": ["net", "ortg", "drtg", "pace", "efg", "opp_efg", "tov_pct", "orb_pct", "margin"],
    "nhl": ["net", "ortg", "drtg", "pace", "sog_share", "sv_pct", "sh_pct", "margin"],
    "cfb": ["net", "ortg", "drtg", "ypp", "opp_ypp", "to_margin", "margin"],
    "soccer": ["net", "ortg", "drtg", "sot_share", "shots", "shots_a", "margin"],
}


# ----------------------------------------------------------------------------- files
def box_files(sport):
    if sport == "soccer":
        out = []
        for lg in SOCCER_LEAGUES:
            out += [(lg, p) for p in (ROOT / "soccer" / "raw" / lg / "box").glob("*.json.gz")]
        return out
    return [(sport, p) for p in (ROOT / sport / "raw" / "box").glob("*.json.gz")]


def scoreboard_files(sport):
    if sport == "soccer":
        out = []
        for lg in SOCCER_LEAGUES:
            out += [(lg, p) for p in (ROOT / "soccer" / "raw" / lg / "scoreboard").glob("*.json.gz")]
        return out
    return [(sport, p) for p in (ROOT / sport / "raw" / "scoreboard").glob("*.json.gz")]


# ----------------------------------------------------------------------------- teams + games
def parse(sport: str, first_season: int = 2023, days_ahead: int = 7, today: dt.date | None = None):
    today = today or dt.date.today()
    teams, rows, players, lines, game_injuries = {}, [], [], {}, {}
    for lg, f in box_files(sport):
        try:
            js = load(f)
        except Exception:
            continue
        h = js.get("header") or {}
        comp = (h.get("competitions") or [{}])[0]
        if not comp.get("competitors") or not (comp.get("status") or {}).get("type", {}).get("completed"):
            continue
        date = pd.Timestamp(comp["date"]).tz_localize(None)
        local_date = (date - pd.Timedelta(hours=5)).normalize()
        season = season_of(sport, local_date)
        if season < first_season:
            continue
        gid = str(h.get("id") or comp.get("id"))
        cs = {c["homeAway"]: c for c in comp["competitors"]}
        if "home" not in cs or "away" not in cs:
            continue
        stats = {}
        for t in js.get("teams", []):
            tid = t["team"]["id"]
            stats[tid] = {s["name"]: s.get("displayValue") for s in t.get("statistics", [])}
            teams.setdefault(tid, _team_meta(t["team"], lg))
        neutral = bool(comp.get("neutralSite"))
        stype = (h.get("season") or {}).get("type")
        playoffs = int(stype == 3)
        for side, opp_side in (("home", "away"), ("away", "home")):
            c, o = cs[side], cs[opp_side]
            tid, oid = c["team"]["id"], o["team"]["id"]
            teams.setdefault(tid, _team_meta(c["team"], lg))
            r = dict(GAME_ID=gid, GAME_DATE=local_date, TIPOFF_UTC=comp["date"], SEASON=season, IS_PLAYOFFS=playoffs,
                     TEAM=tid, OPP=oid, HOME=int(side == "home"), NEUTRAL=int(neutral), COMPLETED=1, LEAGUE=lg,
                     pts=_num(c.get("score")), opp_pts=_num(o.get("score")),
                     OT=int(len(c.get("linescores") or []) > (3 if sport == "nhl" else 99)))
            r.update(_team_stats(sport, stats.get(tid, {})))
            ro = _team_stats(sport, stats.get(oid, {}))
            r.update({f"OPP_{k}": v for k, v in ro.items()})
            rows.append(r)
        if js.get("line"):
            lines[gid] = js["line"]
        players += _players(sport, js, gid, local_date, season, lg)
    tg = pd.DataFrame(rows)
    tg = _derive(sport, tg)
    pg = pd.DataFrame(players)
    fut = upcoming(sport, set(tg["GAME_ID"]), teams, today, days_ahead)
    return tg, pg, fut, teams, lines


def _team_meta(t, lg):
    return {"id": t.get("id"), "abbr": t.get("abbreviation") or t.get("shortDisplayName", "")[:4].upper(),
            "name": t.get("displayName"), "short": t.get("shortDisplayName") or t.get("name"),
            "color": "#" + (t.get("color") or "666666"), "alt": "#" + (t.get("alternateColor") or "999999"),
            "logo": t.get("logo") or ((t.get("logos") or [{}])[0].get("href")), "league": lg}


def upcoming(sport, done_ids, teams, today, days_ahead):
    end = today + dt.timedelta(days=days_ahead)
    rows, seen = [], set()
    for lg, f in scoreboard_files(sport):
        try:
            evs = load(f).get("events", [])
        except Exception:
            continue
        for e in evs:
            comp = e["competitions"][0]
            if comp["status"]["type"].get("completed") or e["id"] in done_ids or e["id"] in seen:
                continue
            if comp["status"]["type"].get("name") in ("STATUS_POSTPONED", "STATUS_CANCELED"):
                continue
            date = pd.Timestamp(e["date"]).tz_localize(None)
            local = (date - pd.Timedelta(hours=5)).normalize()
            if not (pd.Timestamp(today) <= local <= pd.Timestamp(end)):
                continue
            cs = {c["homeAway"]: c for c in comp["competitors"]}
            if "home" not in cs or "away" not in cs:
                continue
            seen.add(e["id"])
            for c in cs.values():
                teams.setdefault(c["team"]["id"], _team_meta(c["team"], lg))
            label = ""
            notes = comp.get("notes") or []
            if notes:
                label = notes[0].get("headline", "")
            line = None
            for od in comp.get("odds") or []:
                line = _scoreboard_line(od)
                break
            venue = (comp.get("venue") or {}).get("fullName")
            for side, opp in (("home", "away"), ("away", "home")):
                rows.append(dict(GAME_ID=e["id"], GAME_DATE=local, TIPOFF_UTC=e["date"],
                                 SEASON=season_of(sport, local), IS_PLAYOFFS=int((e.get("season") or {}).get("type") == 3),
                                 TEAM=cs[side]["team"]["id"], OPP=cs[opp]["team"]["id"], HOME=int(side == "home"),
                                 NEUTRAL=int(bool(comp.get("neutralSite"))), COMPLETED=0, LEAGUE=lg,
                                 ARENA=venue, LABEL=label, LINE=line))
    return pd.DataFrame(rows)


def _ml(x):
    try:
        return int(str(x).replace("+", ""))
    except Exception:
        return None


def _scoreboard_line(od):
    """ESPN scoreboard odds block -> spread/total/moneylines (current, with open where given)."""
    prov = (od.get("provider") or {}).get("name")
    sp = od.get("spread")
    tot = od.get("overUnder")
    hm = am = dm = None
    o_sp = o_tot = None
    ml = od.get("moneyline") or {}
    if ml:
        hm = _ml(((ml.get("home") or {}).get("close") or {}).get("odds"))
        am = _ml(((ml.get("away") or {}).get("close") or {}).get("odds"))
        hm_o = _ml(((ml.get("home") or {}).get("open") or {}).get("odds"))
    if hm is None:
        hm = _ml((od.get("homeTeamOdds") or {}).get("moneyLine"))
        am = _ml((od.get("awayTeamOdds") or {}).get("moneyLine"))
    dr = od.get("drawOdds") or {}
    dm = _ml(dr.get("moneyLine"))
    ps = od.get("pointSpread") or {}
    try:
        o_sp = float((((ps.get("home") or {}).get("open") or {}).get("line")))
    except Exception:
        o_sp = None
    tt = od.get("total") or {}
    try:
        o_tot = float(str((((tt.get("over") or {}).get("open") or {}).get("line"))).lstrip("ou"))
    except Exception:
        o_tot = None
    return {"provider": prov, "spread": sp, "total": tot, "home_ml": hm, "away_ml": am, "draw_ml": dm,
            "open_spread": o_sp, "open_total": o_tot}


# ----------------------------------------------------------------------------- players
NHL_KEYS = None


def _players(sport, js, gid, date, season, lg):
    out = []
    if sport == "soccer":
        for r in js.get("rosters") or []:
            tid = r["team"]
            for x in r["roster"]:
                st = x.get("stats") or {}
                app = (st.get("appearances") or 0) > 0 or x.get("starter")
                out.append(dict(GAME_ID=gid, GAME_DATE=date, SEASON=season, TEAM=tid, PID=x["id"], NAME=x["name"],
                                POS=x.get("pos"), STARTER=int(bool(x.get("starter"))), PLAYED=int(bool(app)),
                                SUB_IN=int(bool(x.get("subbedIn"))), SUB_OUT=int(bool(x.get("subbedOut"))),
                                goals=st.get("totalGoals") or 0, assists=st.get("goalAssists") or 0,
                                shots=st.get("totalShots") or 0, sot=st.get("shotsOnTarget") or 0,
                                saves=st.get("saves") or 0, fouls=st.get("foulsCommitted") or 0,
                                cards=(st.get("yellowCards") or 0) + 2 * (st.get("redCards") or 0)))
        return out
    for t in js.get("players") or []:
        tid = t["team"]
        rec = {}
        for gr in t["groups"]:
            keys = gr.get("keys") or []
            for a in gr["athletes"]:
                if not a.get("id"):
                    continue
                s = dict(zip(keys, a.get("stats") or []))
                d = rec.setdefault(a["id"], dict(GAME_ID=gid, GAME_DATE=date, SEASON=season, TEAM=tid, PID=a["id"],
                                                 NAME=a.get("name"), POS=a.get("pos"), STARTER=int(bool(a.get("starter"))),
                                                 DNP=int(bool(a.get("dnp")))))
                if sport == "cbb":
                    fgm, fga = _pair(s.get("fieldGoalsMade-fieldGoalsAttempted"))
                    f3m, f3a = _pair(s.get("threePointFieldGoalsMade-threePointFieldGoalsAttempted"))
                    ftm, fta = _pair(s.get("freeThrowsMade-freeThrowsAttempted"))
                    d.update(MIN=_num(s.get("minutes")), pts=_num(s.get("points")), reb=_num(s.get("rebounds")),
                             ast=_num(s.get("assists")), fg3m=f3m, fg3a=f3a, fgm=fgm, fga=fga, ftm=ftm, fta=fta,
                             stl=_num(s.get("steals")), blk=_num(s.get("blocks")), tov=_num(s.get("turnovers")),
                             oreb=_num(s.get("offensiveRebounds")), pf=_num(s.get("fouls")))
                elif sport == "nhl":
                    if gr["name"] == "goalies":
                        d.update(GOALIE=1, MIN=_mmss(s.get("timeOnIce")), saves=_num(s.get("saves")),
                                 shots_against=_num(s.get("shotsAgainst")), ga=_num(s.get("goalsAgainst")))
                    else:
                        d.update(GOALIE=0, MIN=_mmss(s.get("timeOnIce")), goals=_num(s.get("goals")),
                                 assists=_num(s.get("assists")), sog=_num(s.get("shotsTotal")),
                                 blk=_num(s.get("blockedShots")), hits=_num(s.get("hits")),
                                 pm=_num(s.get("plusMinus")), pptoi=_mmss(s.get("powerPlayTimeOnIce")))
                        d["points"] = (d.get("goals") or 0) + (d.get("assists") or 0)
                elif sport == "cfb":
                    n = gr["name"]
                    if n == "passing":
                        c, at = _pair(s.get("completions/passingAttempts"))
                        d.update(pass_cmp=c, pass_att=at, pass_yds=_num(s.get("passingYards")),
                                 pass_td=_num(s.get("passingTouchdowns")), pass_int=_num(s.get("interceptions")))
                    elif n == "rushing":
                        d.update(rush_att=_num(s.get("rushingAttempts")), rush_yds=_num(s.get("rushingYards")),
                                 rush_td=_num(s.get("rushingTouchdowns")))
                    elif n == "receiving":
                        d.update(rec=_num(s.get("receptions")), rec_yds=_num(s.get("receivingYards")),
                                 rec_td=_num(s.get("receivingTouchdowns")))
                    elif n == "defensive":
                        d.update(tackles=_num(s.get("totalTackles")), sacks=_num(s.get("sacks")))
        out += list(rec.values())
    return out


# ----------------------------------------------------------------------------- injuries (ESPN list)
STATUS_P = {"out": 1.0, "injured reserve": 1.0, "ir": 1.0, "suspension": 1.0, "doubtful": 0.85,
            "questionable": 0.45, "day-to-day": 0.45, "probable": 0.05, "game time decision": 0.5}


def injury_list(sport):
    p = ROOT / sport / "raw" / "injuries.json.gz"
    out = []
    if not p.exists():
        return out
    js = load(p)
    for t in js.get("injuries", []):
        tid = str(t.get("id") or (t.get("team") or {}).get("id"))
        for x in t.get("injuries", []):
            a = x.get("athlete") or {}
            pid = str(a.get("id") or "")
            if not pid:
                import re
                for l in a.get("links") or []:
                    m = re.search(r"/id/(\d+)", l.get("href", ""))
                    if m:
                        pid = m.group(1)
                        break
            st = (x.get("status") or (x.get("type") or {}).get("description") or "").strip()
            det = x.get("details") or {}
            reason = det.get("type") or x.get("shortComment", "")[:60]
            out.append({"team": tid, "pid": pid, "player": a.get("displayName"), "status": st,
                        "reason": reason, "date": x.get("date", "")[:10],
                        "p_out": STATUS_P.get(st.lower(), 0.45 if st else 0.0),
                        "comment": (x.get("shortComment") or "")[:220]})
    return out
