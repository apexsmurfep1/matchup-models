"""Assemble everything the NBA matchup page shows into one JSON-able dict per game."""
from __future__ import annotations

import datetime as dt

import numpy as np
import pandas as pd

from .config import Params, DEFAULT
from .league import TEAM_NAMES, TEAM_COLORS, DIVISION_OF, CONFERENCE_OF
from .ratings import normal_cdf
from .diagnostics import common_opponents, head_to_head
from .injuries import injury_vulnerability, GROUPS
from .units import UNIT_TITLES, UNIT_PLAYER_STAT, UNIT_GROUPS, edge_text, pace_text
from .swing import summarize_swing
from . import odds as oddsmod


def ordinal(n: int) -> str:
    return f"{n}{'th' if 11 <= n % 100 <= 13 else {1: 'st', 2: 'nd', 3: 'rd'}.get(n % 10, 'th')}"


class SeasonContext:
    def __init__(self, bundle, season, through_date, params, ratings, units, tape, standings, sim, last_year_wins):
        self.b, self.season, self.through, self.p = bundle, season, through_date, params
        self.ratings, self.units, self.tape, self.standings = ratings, units, tape, standings
        self.sim, self.summary = sim, sim.summary(last_year_wins)
        tg = bundle["team_games"]
        cur = tg[(tg.season == season) & (tg.game_type == "REG")]
        self.league_eff = float(100 * cur.PTS.sum() / cur.poss.sum())


def _rec(t):
    return f"{t[0]}-{t[1]}"


def _team_block(ctx, t):
    s = ctx.standings.loc[t]
    return {"abbr": t, "city": TEAM_NAMES[t][0], "name": TEAM_NAMES[t][1], "colors": TEAM_COLORS[t],
            "conference": CONFERENCE_OF[t], "division": DIVISION_OF[t], "record": f"{s.w}-{s.l}",
            "conf_record": _rec(s.conf), "home_record": _rec(s.home), "away_record": _rec(s.away),
            "last10": _rec(s.last10), "streak": s.streak, "place": f"{ordinal(int(s.conf_rank))} in the {CONFERENCE_OF[t]}",
            "gb": float(s.gb)}


def _rotation(players: pd.DataFrame, inj: dict, rep: pd.DataFrame, t: str) -> list[dict]:
    status = {r.key: r for r in rep[rep.team == t].itertuples()}
    out = []
    for r in players[players.team == t].itertuples():
        st = status.get(r.key)
        out.append({"slot": r.slot, "name": r.name, "pos": r.pos, "mpg": r.mpg_last10, "gp10": r.gp_last10,
                    "ppg": r.ppg, "rpg": r.rpg, "apg": r.apg, "fg3m": r.fg3m, "fg3a": r.fg3a, "fta": r.fta,
                    "tov": r.tov, "oreb": r.oreb, "stl": r.stl, "blk": r.blk, "usage": r.usage,
                    "status": st.status if st is not None else "", "reason": st.reason if st is not None else ""})
    return out


def _season_odds(ctx, t):
    row = ctx.summary.loc[t]
    keys = ("exp_wins", "top6", "playin", "top10", "playoffs", "top_seed", "second_round", "conf_finals",
            "finals", "champion")
    out = {k: float(row[k]) for k in keys}
    out["beat_last_year"] = float(row["beat_last_year"]) if "beat_last_year" in row else None
    out["seeds"] = [float(row[f"seed_{k}"]) for k in range(1, 16)]
    out["wins_dist"] = [round(x, 4) for x in ctx.sim.win_distribution(t)]
    return out


TAPE = [
    ("rating", "Our rating", "pts vs avg NBA team", "signed1", True),
    ("offense", "Offense", "pts/100 above avg (adj.)", "signed1", True),
    ("defense", "Defense", "pts/100 allowed vs avg (adj.)", "signed1", False),
    ("net", "Net rating", "raw pts/100", "signed1", True),
    ("pace", "Pace", "possessions per 48", "f1", None),
    ("record_strength_rank", "Record strength", "NBA rank", "rank", False),
    ("schedule_strength_rank", "Schedule strength", "NBA rank", "rank", False),
    ("sov_rank", "Strength of victory", "NBA rank", "rank", False),
    ("quality_wins", "Quality wins", "count", "int", True),
    ("bad_losses", "Bad losses", "count", "int", False),
    ("close", "Close games", "record, ≤5 pts", "rec", True),
]
PCT = {"record_strength_rank": "record_strength_pct", "schedule_strength_rank": "schedule_strength_pct",
       "sov_rank": "sov_pct", "close": "close_pct"}


def _fmt(v, f, row):
    if f == "signed1":
        return "0.0" if abs(v) < 0.05 else f"{v:+.1f}"
    if f == "f1":
        return f"{v:.1f}"
    if f == "rank":
        return f"#{int(v)}"
    if f == "rec":
        return f"{int(row.close_w)}-{int(row.close_l)}"
    return str(int(v))


def _tape(ctx, away, home):
    rows = []
    for key, label, sub, f, hb in TAPE:
        ra, rh = ctx.tape.loc[away], ctx.tape.loc[home]
        va, vh = (ra.close_pct, rh.close_pct) if key == "close" else (ra[key], rh[key])
        better = "" if hb is None or va == vh else ("away" if (va > vh) == hb else "home")
        pc = PCT.get(key, f"{key}_pct")
        rows.append({"key": key, "label": label, "sub": sub, "better": better, "neutral": hb is None,
                     "away": {"display": _fmt(ra[key] if key != "close" else 0, f, ra), "pct": int(ra[pc])},
                     "home": {"display": _fmt(rh[key] if key != "close" else 0, f, rh), "pct": int(rh[pc])}})
    return rows


def _units(ctx, off, de, inj, rot):
    out = []
    for unit, title in UNIT_TITLES.items():
        op, dp = int(ctx.units.loc[off, f"{unit}_off_pct"]), int(ctx.units.loc[de, f"{unit}_def_pct"])
        og, dg = UNIT_GROUPS[unit]
        ov = max(inj[off]["groups"][g]["now"]["score"] for g in og)
        dv = max(inj[de]["groups"][g]["now"]["score"] for g in dg)
        # unit percentiles are season-to-date: scale the penalty by the not-yet-priced share
        def unpriced(team, groups):
            sh = [p for g in groups for p in inj[team]["groups"][g]["now"]["players"]]
            if not sh:
                return 1.0
            w = sum(p["group_share"] * p["p_miss"] for p in sh) or 1
            return sum(p["group_share"] * p["p_miss"] * (1 - p["games_missed"] / max(1, p["team_games"])) for p in sh) / w
        pen_o = ctx.p.injury_unit_penalty * ov / 100 * unpriced(off, og)
        pen_d = ctx.p.injury_unit_penalty * dv / 100 * unpriced(de, dg)
        op_adj, dp_adj = int(round(max(1, op - pen_o))), int(round(max(1, dp - pen_d)))
        holder, text = edge_text(unit, off, de, op_adj, dp_adj)
        so, sd = UNIT_PLAYER_STAT[unit]
        pick = lambda team, stat: sorted([p for p in rot[team] if p["slot"] in ("PG", "SG", "SF", "PF", "C") or p["mpg"] >= 18],
                                         key=lambda p: -(p.get(stat) or 0))[:4]
        out.append({"unit": unit, "title": title, "off": off, "def": de, "off_pct": op_adj, "def_pct": dp_adj,
                    "off_pct_raw": op, "def_pct_raw": dp, "holder": holder, "text": text,
                    "off_val": float(ctx.units.loc[off, f"{unit}_off_raw"]),
                    "def_val": float(ctx.units.loc[de, f"{unit}_def_raw"]),
                    "off_stat": so, "def_stat": sd,
                    "off_players": pick(off, so), "def_players": pick(de, sd),
                    "injury_note": ("Injury-adjusted: " + " · ".join(
                        f"{t} −{round(x)}" for t, x in ((off, pen_o), (de, pen_d)) if round(x) >= 1) + " pctl."
                        if round(pen_o) + round(pen_d) >= 1 else "")})
    return out


def _when(row) -> str:
    d = dt.date.fromisoformat(row.date)
    return f"{d.strftime('%a')}, {d.strftime('%b')} {d.day}" + (f" · {row.time}" if row.time else "")


def attach_odds(model: dict, home: str, away: str, line: dict | None) -> dict:
    odds = oddsmod.describe(home, away, line)
    model = {k: v for k, v in model.items() if k not in ("edge_pts", "edge_side", "total_edge")}
    if odds.get("source") != "none":
        e = odds["spread_home"] + model["margin_home"]
        model["edge_pts"], model["edge_side"] = e, home if e > 0 else away
        if odds.get("total") is not None:
            model["total_edge"] = model["total"] - odds["total"]
    odds["model"] = model
    return odds


def build_game(ctx: SeasonContext, row, swing_runs) -> dict:
    p, b = ctx.p, ctx.b
    home, away = row.home_team, row.away_team
    inj = {t: injury_vulnerability(t, b["injuries"], b["production"], b["players"], p) for t in (home, away)}
    rot = {t: _rotation(b["players"], inj[t], b["injuries"], t) for t in (home, away)}

    hca = 0.0 if row.location == "Neutral" else p.home_court
    r_h, r_a = float(ctx.ratings[home]), float(ctx.ratings[away])
    adj_h, adj_a = inj[home]["rating_adj_now"], inj[away]["rating_adj_now"]
    margin = (r_h + adj_h) - (r_a + adj_a) + hca
    p_home = float(normal_cdf(margin / p.game_sd))
    u = ctx.units
    pace = float(u.loc[home, "league_pace"] + u.loc[home, "pace_adj"] + u.loc[away, "pace_adj"])
    lg = ctx.league_eff
    total = pace / 100 * (2 * lg + u.loc[home, "efficiency_off_adj"] + u.loc[away, "efficiency_def_adj"]
                          + u.loc[away, "efficiency_off_adj"] + u.loc[home, "efficiency_def_adj"])
    model = {"margin_home": margin, "p_home": p_home, "total": float(total), "pace": pace,
             "spread_home": -round(margin * 2) / 2, "ml_home": oddsmod.prob_to_american(p_home),
             "ml_away": oddsmod.prob_to_american(1 - p_home), "hca": hca,
             "ratings": {"home": r_h, "away": r_a}, "injury_adj": {"home": adj_h, "away": adj_a}}
    odds = attach_odds(model, home, away, (b.get("odds_lines") or {}).get(row.game_id))

    A, B = swing_runs
    stakes = {m: summarize_swing(A, B, home, away, m, p) for m in ("playoffs", "top6", "top_seed", "champion")}
    same_div = DIVISION_OF[home] == DIVISION_OF[away]
    same_conf = CONFERENCE_OF[home] == CONFERENCE_OF[away]
    ua, uh = u.loc[away], u.loc[home]
    return {
        "game_id": row.game_id, "date": row.date, "when": _when(row), "arena": row.arena,
        "neutral": row.location == "Neutral",
        "tag": "Division game" if same_div else "Conference game" if same_conf else "Interconference",
        "away": _team_block(ctx, away), "home": _team_block(ctx, home),
        "injuries": {"away": inj[away], "home": inj[home]},
        "rotation": {"away": rot[away], "home": rot[home]},
        "odds": odds,
        "season_odds": {"away": _season_odds(ctx, away), "home": _season_odds(ctx, home)},
        "stakes": stakes,
        "tape": _tape(ctx, away, home),
        "units": {"away_ball": _units(ctx, away, home, inj, rot), "home_ball": _units(ctx, home, away, inj, rot)},
        "pace": {"away": float(ua.pace), "home": float(uh.pace), "away_pct": int(ua.pace_pct),
                 "home_pct": int(uh.pace_pct), "projected": pace,
                 "text": pace_text(away, home, int(ua.pace_pct), int(uh.pace_pct), pace)},
        "common": common_opponents(b["games"], ctx.season, away, home, ctx.through),
        "h2h": head_to_head(b["games"], away, home),
    }
