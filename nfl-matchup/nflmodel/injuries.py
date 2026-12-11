"""
Injury / vulnerability layer.

For each position group g:
    p_miss_i   = P(player i misses), from official game status
                 (+ practice participation tweak for QUESTIONABLE players)
    lost_g     = sum_i p_miss_i * share_i      (share = early-season production share)
    vuln_g     = 100 * lost_g * (1 - replacement_recovery_g), capped at 100

`share` comes from production.csv (first ~4 weeks: dropbacks for QB, touches
for RB, targets for WR/TE, snaps for OL, pressures for DL, tackles for LB,
coverage snaps for DB). Two scenarios are produced:
    'now'        - probabilistic (QUESTIONABLE counts at its miss probability)
    'worst_case' - every listed player sits
The game-only rating adjustment is  -sum_g vuln_new_g/100 * injury_rating_weight_g, where
vuln_new_g counts each absence only for the share of this season's games the team
played WITH the player (1 - games_missed / team_games). A starter who has already
missed 8 of 11 games is mostly baked into the results-based rating; adjusting for
him in full would double-count. (games_missed/team_games are optional injury-report
columns; when absent the absence is treated as brand new.)
"""
from __future__ import annotations

import pandas as pd

from .config import Params, DEFAULT
from .league import TEAM_NAMES

GROUPS = ["QB", "RB", "WR", "TE", "OL", "DL", "LB", "DB"]
GROUP_NOUN = {"QB": "quarterback room", "RB": "backfield", "WR": "receivers", "TE": "tight ends",
              "OL": "offensive line", "DL": "defensive front", "LB": "linebackers", "DB": "secondary"}
STATUS_SHORT = {"OUT": "OUT", "IR": "IR", "PUP": "PUP", "NFI": "NFI", "SUSPENDED": "SUSP",
                "DOUBTFUL": "DOUBTFUL", "QUESTIONABLE": "QUES"}


def vuln_label(score: float) -> str:
    if score < 0.5:
        return "Healthy"
    if score < 20:
        return "Nicked"
    if score < 50:
        return "Banged up"
    if score < 75:
        return "Depleted"
    return "Gutted"


def miss_prob(status: str, practice: str, p: Params) -> float:
    status = (status or "").upper()
    base = p.injury_out_prob.get(status, 0.0)
    if status == "QUESTIONABLE":
        base += p.practice_adjust.get((practice or "").upper(), 0.0)
    return min(1.0, max(0.0, base))


def injury_vulnerability(team: str, injury_report: pd.DataFrame, production_df: pd.DataFrame,
                         players_df: pd.DataFrame, params: Params = DEFAULT) -> dict:
    rep = injury_report[injury_report["team"] == team]
    prod = production_df[production_df["team"] == team].merge(
        players_df[["player_id", "name", "slot", "starter", "position"]], on="player_id", how="left")
    rep_by_id = {r.gsis_id: r for r in rep.itertuples()}
    out = {"team": team, "groups": {}, "listed": []}

    for scen in ("now", "worst_case"):
        rating_adj = 0.0
        for g in GROUPS:
            rows = prod[prod["group"] == g]
            lost, unpriced, missing = 0.0, 0.0, []
            for r in rows.itertuples():
                ir = rep_by_id.get(r.player_id)
                if ir is None:
                    continue
                pm = 1.0 if scen == "worst_case" else miss_prob(ir.report_status, ir.practice_status, params)
                gm, tg = float(getattr(ir, "games_missed", 0) or 0), float(getattr(ir, "team_games", 0) or 0)
                priced = min(1.0, gm / tg) if tg > 0 else 0.0
                lost += pm * r.share
                unpriced += pm * r.share * (1 - priced)
                missing.append({"name": r.name, "slot": r.slot, "starter": bool(r.starter),
                                "status": ir.report_status, "practice": ir.practice_status,
                                "injury": getattr(ir, "report_primary_injury", ""),
                                "share": float(r.share), "p_miss": pm,
                                "games_missed": int(gm), "team_games": int(tg), "priced": priced})
            keep = 1 - params.replacement_recovery[g]
            score = min(100.0, 100 * lost * keep)
            score_new = min(100.0, 100 * unpriced * keep)
            rating_adj -= score_new / 100 * params.injury_rating_weight[g]
            out["groups"].setdefault(g, {})[scen] = {
                "score": round(score), "label": vuln_label(score), "lost_share": lost,
                "score_unpriced": round(score_new),
                "players": sorted(missing, key=lambda m: -m["share"]),
                "sentence": _sentence(team, g, missing, lost, scen),
            }
        out[f"rating_adj_{scen}"] = rating_adj

    for r in rep.itertuples():
        pl = players_df[players_df["player_id"] == r.gsis_id]
        starter = bool(pl["starter"].iloc[0]) if len(pl) else False
        out["listed"].append({"name": r.full_name, "position": r.position, "status": r.report_status,
                              "short": STATUS_SHORT.get(r.report_status, r.report_status),
                              "practice": r.practice_status, "starter": starter,
                              "slot": pl["slot"].iloc[0] if len(pl) else "",
                              "injury": getattr(r, "report_primary_injury", "")})
    sev = {"IR": 0, "OUT": 0, "PUP": 0, "NFI": 0, "SUSPENDED": 0, "DOUBTFUL": 1, "QUESTIONABLE": 2}
    out["listed"].sort(key=lambda x: (not x["starter"], sev.get(x["status"], 3)))
    out["starters_out"] = sum(1 for x in out["listed"] if x["starter"] and sev.get(x["status"], 3) <= 1)
    out["starters_questionable"] = sum(1 for x in out["listed"] if x["starter"] and x["status"] == "QUESTIONABLE")
    return out


def _sentence(team: str, g: str, missing: list[dict], lost: float, scen: str) -> str:
    if not missing or lost < 0.005:
        return ""
    name = TEAM_NAMES[team]
    starters = [m for m in missing if m["starter"]]
    who = starters or missing
    names = ", ".join(m["name"] for m in who[:3])
    if starters:
        n = len(starters)
        lead = f"down {'a Week 1 starter' if n == 1 else f'{n} Week 1 starters'} ({names})"
    else:
        lead = f"missing depth ({names})"
    if scen == "now" and any(m["status"] == "QUESTIONABLE" for m in missing):
        tail = f"Expect about {round(lost * 100)}% of the group's early production to be unavailable."
    else:
        tail = f"{round(lost * 100)}% of the group's early production is gone."
    return f"{name}'s {GROUP_NOUN[g]} {'are' if g not in ('OL', 'DL', 'QB', 'DB', 'RB') else 'is'} {lead}. {tail}"
