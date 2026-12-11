"""
Assemble everything the matchup page shows into one JSON-able dict per game.
Pure calculation lives in the other modules; this file only wires and formats.
"""
from __future__ import annotations

import datetime as dt

import numpy as np
import pandas as pd

from .config import Params, DEFAULT
from .league import TEAM_NAMES, TEAM_COLORS, DIVISION_OF, CONFERENCE_OF, TEAM_INDEX
from .ratings import normal_cdf
from .diagnostics import fmt_record, common_opponents, head_to_head
from .injuries import injury_vulnerability, GROUPS
from .units import UNIT_TITLES, UNIT_PLAYERS, UNIT_GROUPS, edge_text
from .swing import summarize_swing
from . import odds as oddsmod

ORD = {1: "1st", 2: "2nd", 3: "3rd", 4: "4th"}


class SeasonContext:
    """Season-level computations shared by every game of the week."""

    def __init__(self, bundle: dict, season: int, through_week: int, params: Params,
                 ratings, scoring, units, tape, standings, sim, last_year_wins):
        self.b, self.season, self.wk, self.p = bundle, season, through_week, params
        self.ratings, self.scoring, self.units, self.tape = ratings, scoring, units, tape
        self.standings, self.sim, self.summary = standings, sim, sim.summary(last_year_wins)
        tg = bundle["team_games"]
        self.league_ppg = float(tg[tg.season == season].points_for.mean())


def _team_block(ctx: SeasonContext, t: str) -> dict:
    s = ctx.standings.loc[t]
    return {"abbr": t, "name": TEAM_NAMES[t], "colors": TEAM_COLORS[t], "division": DIVISION_OF[t],
            "conference": CONFERENCE_OF[t], "record": fmt_record(s.w, s.l, s.t),
            "div_record": fmt_record(*s["div"]), "conf_record": fmt_record(*s["conf"]),
            "place": f"{ORD[int(s.div_place)]} in {DIVISION_OF[t]}"}


def _depth(players: pd.DataFrame, inj: dict, t: str) -> dict:
    status = {x["name"]: x for x in inj["listed"]}
    roster = players[players.team == t]
    by_slot = {r.slot: r for r in roster.itertuples()}
    out = {}
    for r in roster.itertuples():
        st = status.get(r.name)
        out[r.slot] = {"name": r.name, "jersey": int(r.jersey), "pos": r.position, "group": r.group,
                       "starter": bool(r.starter), "status": st["status"] if st else "",
                       "short": st["short"] if st else "", "injury": st["injury"] if st else "",
                       "practice": st["practice"] if st else "",
                       "backup": by_slot[r.backup_slot].name if isinstance(r.backup_slot, str) and r.backup_slot in by_slot else ""}
    return out


def _season_odds(ctx: SeasonContext, t: str) -> dict:
    row = ctx.summary.loc[t]
    return {"exp_wins": float(row.exp_wins), "playoffs": float(row.playoffs), "division": float(row.division),
            "bye": float(row.bye), "conference": float(row.conference), "super_bowl": float(row.super_bowl),
            "beat_last_year": float(row.get("beat_last_year", np.nan)),
            "seeds": [float(row[f"seed_{k}"]) for k in range(1, 8)],
            "wins_dist": ctx.sim.win_distribution(t).round(4).tolist()}


TAPE_ROWS = [
    # key, label, sub, fmt, higher_better
    ("rating", "Our rating", "pts vs avg NFL team", "signed1", True),
    ("offense", "Scoring offense", "pts above opp. avg", "signed1", True),
    ("defense", "Scoring defense", "pts vs opp. avg", "signed1", False),
    ("game_control", "Game control", "avg in-game edge", "signed2", True),
    ("record_strength_rank", "Record strength", "NFL rank", "rank", False),
    ("schedule_strength_rank", "Schedule strength", "NFL rank", "rank", False),
    ("quality_wins", "Quality wins", "count", "int", True),
    ("bad_losses", "Bad losses", "count", "int", False),
]
PCT_COL = {"record_strength_rank": "record_strength_pct", "schedule_strength_rank": "schedule_strength_pct"}


def _fmt(v, f):
    if f == "signed1":
        return "0.0" if abs(v) < 0.05 else f"{v:+.1f}"
    if f == "signed2":
        return "0.00" if abs(v) < 0.005 else f"{v:+.2f}"
    if f == "rank":
        return f"#{int(v)}"
    return str(int(v))


def _tape(ctx: SeasonContext, away: str, home: str) -> list[dict]:
    rows = []
    for key, label, sub, f, hb in TAPE_ROWS:
        pc = PCT_COL.get(key, f"{key}_pct")
        va, vh = ctx.tape.loc[away, key], ctx.tape.loc[home, key]
        better = "" if va == vh else ("away" if (va > vh) == hb else "home")
        rows.append({"key": key, "label": label, "sub": sub, "better": better,
                     "away": {"display": _fmt(va, f), "pct": int(ctx.tape.loc[away, pc])},
                     "home": {"display": _fmt(vh, f), "pct": int(ctx.tape.loc[home, pc])}})
    return rows


def _units(ctx: SeasonContext, off: str, de: str, inj: dict, depth: dict) -> list[dict]:
    out = []
    for unit, title in UNIT_TITLES.items():
        op, dp = int(ctx.units.loc[off, f"{unit}_off_pct"]), int(ctx.units.loc[de, f"{unit}_def_pct"])
        og, dg = UNIT_GROUPS[unit]
        # unit percentiles are season-to-date too, so use the not-yet-priced vulnerability
        ov = max(inj[off]["groups"][g]["now"]["score_unpriced"] for g in og)
        dv = max(inj[de]["groups"][g]["now"]["score_unpriced"] for g in dg)
        op_adj = int(round(max(1, op - ctx.p.injury_unit_penalty * ov / 100)))
        dp_adj = int(round(max(1, dp - ctx.p.injury_unit_penalty * dv / 100)))
        holder, text = edge_text(unit, off, de, op_adj, dp_adj)
        os, ds = UNIT_PLAYERS[unit]
        out.append({
            "unit": unit, "title": title, "off": off, "def": de,
            "off_pct": op_adj, "def_pct": dp_adj, "off_pct_raw": op, "def_pct_raw": dp,
            "off_raw": float(ctx.units.loc[off, f"{unit}_off_raw"]),
            "def_raw": float(ctx.units.loc[de, f"{unit}_def_raw"]),
            "holder": holder, "text": text,
            "off_players": [dict(slot=s, **{k: depth[off][s][k] for k in ("name", "jersey", "pos", "short", "backup")}) for s in os if s in depth[off]],
            "def_players": [dict(slot=s, **{k: depth[de][s][k] for k in ("name", "jersey", "pos", "short", "backup")}) for s in ds if s in depth[de]],
            "injury_note": _inj_note(off, de, ov, dv, og, dg, inj),
        })
    return out


def ctx_pen(v, penalty=DEFAULT.injury_unit_penalty):
    return penalty * v / 100


def _inj_note(off, de, ov, dv, og, dg, inj):
    parts = []
    if ov >= 1:
        g = max(og, key=lambda g: inj[off]["groups"][g]["now"]["score_unpriced"])
        parts.append(f"{off} {g} -{round(ctx_pen(ov))} pctl")
    if dv >= 1:
        g = max(dg, key=lambda g: inj[de]["groups"][g]["now"]["score_unpriced"])
        parts.append(f"{de} {g} -{round(ctx_pen(dv))} pctl")
    return ("Injury-adjusted: " + "; ".join(parts) + ".") if parts else ""


def _kickoff(row) -> str:
    d = dt.date.fromisoformat(row.gameday)
    hh, mm = map(int, row.gametime.split(":"))
    t = f"{(hh - 1) % 12 + 1}:{mm:02d} {'PM' if hh >= 12 else 'AM'} ET"
    return f"{d.strftime('%a')}, {d.strftime('%b')} {d.day} · {t}"


def attach_odds(model: dict, home: str, away: str, line: dict | None) -> dict:
    """Combine a market line with the model number. Also used by the fast
    odds-only refresh (`build.py odds`), so it must depend only on its inputs."""
    odds = oddsmod.describe(home, away, line)
    model = {k: v for k, v in model.items() if k not in ("edge_pts", "edge_side", "total_edge")}
    if odds.get("source") != "none":
        edge = odds["spread_home"] + model["margin_home"]  # >0: model likes home vs the number
        model["edge_pts"], model["edge_side"] = edge, home if edge > 0 else away
        if odds.get("total") is not None:
            model["total_edge"] = model["total"] - odds["total"]
    odds["model"] = model
    return odds


def build_game(ctx: SeasonContext, game_row, swing_runs) -> dict:
    p, b = ctx.p, ctx.b
    home, away = game_row.home_team, game_row.away_team
    inj = {t: injury_vulnerability(t, b["injuries"], b["production"], b["players"], p) for t in (home, away)}
    depth = {t: _depth(b["players"], inj[t], t) for t in (home, away)}

    r_h, r_a = float(ctx.ratings[home]), float(ctx.ratings[away])
    adj_h, adj_a = inj[home]["rating_adj_now"], inj[away]["rating_adj_now"]
    margin = (r_h + adj_h) - (r_a + adj_a) + p.home_field
    p_home = float(normal_cdf(margin / p.game_sd))
    sc = ctx.scoring
    exp_home_pts = ctx.league_ppg + p.home_field / 2 + sc.loc[home, "offense"] + sc.loc[away, "defense"] + adj_h / 2 - adj_a / 2
    exp_away_pts = ctx.league_ppg - p.home_field / 2 + sc.loc[away, "offense"] + sc.loc[home, "defense"] + adj_a / 2 - adj_h / 2
    total = exp_home_pts + exp_away_pts

    if game_row.game_id in (b.get("lines") or {}):
        line = b["lines"][game_row.game_id]
    elif b.get("demo"):
        line = oddsmod.demo_lines(game_row.game_id, margin, total)
    else:
        line = None  # real data: never invent a price
    model = {"margin_home": margin, "p_home": p_home, "total": total,
             "spread_home": -round(margin * 2) / 2, "ml_home": oddsmod.prob_to_american(p_home),
             "ml_away": oddsmod.prob_to_american(1 - p_home),
             "ratings": {"home": r_h, "away": r_a}, "injury_adj": {"home": adj_h, "away": adj_a}}
    odds = attach_odds(model, home, away, line)

    A, B = swing_runs
    stakes = {m: summarize_swing(A, B, home, away, m, p) for m in ("playoffs", "division", "bye", "super_bowl")}

    return {
        "game_id": game_row.game_id, "week": int(game_row.week), "season": int(game_row.season),
        "kickoff": _kickoff(game_row), "network": getattr(game_row, "network", "") or "",
        "div_game": bool(game_row.div_game), "conf_game": CONFERENCE_OF[home] == CONFERENCE_OF[away],
        "away": _team_block(ctx, away), "home": _team_block(ctx, home),
        "injuries": {"away": inj[away], "home": inj[home]},
        "depth": {"away": depth[away], "home": depth[home]},
        "odds": odds,
        "season_odds": {"away": _season_odds(ctx, away), "home": _season_odds(ctx, home)},
        "stakes": stakes,
        "tape": _tape(ctx, away, home),
        "units": {"away_ball": _units(ctx, away, home, inj, depth),
                  "home_ball": _units(ctx, home, away, inj, depth)},
        "common": common_opponents(b["games"], ctx.season, away, home),
        "h2h": head_to_head(b["games"], away, home),
    }
