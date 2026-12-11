"""
NBA injury / vulnerability layer.

Groups: Guards, Wings, Bigs (early-season starters by listed position) and Bench.

    p_miss_i = injury_out_prob[official status]
    vuln_g   = 100 * sum_i p_miss_i * group_share_i * (1 - replacement_recovery_g)

Rating adjustment (this game only), counting only the part of an absence not
already in the results-based rating:

    priced_i = games_missed_i / team_games       (games the team already played without him)
    adj      = - injury_points_per_share * sum_i p_miss_i * team_share_i * (1 - priced_i)

Two scenarios: 'now' (probabilistic) and 'worst_case' (everyone listed sits).
"""
from __future__ import annotations

import pandas as pd

from .config import Params, DEFAULT
from .league import TEAM_NAMES

GROUPS = ["Guards", "Wings", "Bigs", "Bench"]
STATUS_SHORT = {"OUT": "OUT", "DOUBTFUL": "DOUBT", "QUESTIONABLE": "QUES", "PROBABLE": "PROB", "AVAILABLE": "AVAIL"}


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


def injury_vulnerability(team: str, injury_report: pd.DataFrame, production_df: pd.DataFrame,
                         players_df: pd.DataFrame, params: Params = DEFAULT) -> dict:
    rep = injury_report[injury_report.team == team]
    prod = production_df[production_df.team == team]
    by_key = {r.key: r for r in rep.itertuples()}
    out = {"team": team, "groups": {}, "listed": []}
    for scen in ("now", "worst_case"):
        adj = 0.0
        for g in GROUPS:
            rows = prod[prod.group == g]
            lost, missing = 0.0, []
            for r in rows.itertuples():
                ir = by_key.get(r.key)
                if ir is None or ir.status == "AVAILABLE":
                    continue
                pm = 1.0 if scen == "worst_case" else params.injury_out_prob.get(ir.status, 0.0)
                priced = min(1.0, r.games_missed / r.team_games) if r.team_games else 0.0
                lost += pm * r.group_share
                adj -= params.injury_points_per_share * pm * r.team_share * (1 - priced)
                missing.append({"name": r.name, "pos": r.pos, "status": ir.status, "reason": ir.reason,
                                "group_share": float(r.group_share), "team_share": float(r.team_share),
                                "p_miss": pm, "games_missed": int(r.games_missed), "team_games": int(r.team_games),
                                "mpg_early": round(float(r.mpg_early), 1)})
            score = min(100.0, 100 * lost * (1 - params.replacement_recovery[g]))
            out["groups"].setdefault(g, {})[scen] = {
                "score": round(score), "label": vuln_label(score), "lost_share": lost,
                "players": sorted(missing, key=lambda m: -m["group_share"]),
                "sentence": _sentence(team, g, missing, lost, scen)}
        out[f"rating_adj_{scen}"] = adj

    prod_keys = set(prod.key)
    rot = players_df[players_df.team == team].set_index("key")
    for r in rep.itertuples():
        share = float(prod.loc[prod.key == r.key, "team_share"].sum()) if r.key in prod_keys else 0.0
        out["listed"].append({"name": r.name, "status": r.status, "short": STATUS_SHORT.get(r.status, r.status),
                              "reason": r.reason, "team_share": share,
                              "rotation": bool(r.key in rot.index) or share >= 0.04})
    sev = {"OUT": 0, "DOUBTFUL": 1, "QUESTIONABLE": 2, "PROBABLE": 3, "AVAILABLE": 4}
    out["listed"].sort(key=lambda x: (sev.get(x["status"], 5), -x["team_share"]))
    out["rotation_out"] = sum(1 for x in out["listed"] if x["rotation"] and x["status"] in ("OUT", "DOUBTFUL"))
    out["report_date"] = rep.game_date.iloc[0] if len(rep) else None
    return out


def _sentence(team, g, missing, lost, scen):
    if not missing or lost < 0.005:
        return ""
    names = ", ".join(m["name"] for m in missing[:3])
    nick = TEAM_NAMES[team][1]
    noun = {"Guards": "backcourt", "Wings": "wings", "Bigs": "frontcourt", "Bench": "bench"}[g]
    verb = "are" if g == "Wings" else "is"
    lead = f"The {nick}' {noun}" if nick.endswith("s") else f"The {nick} {noun}"
    if scen == "now" and any(m["status"] in ("QUESTIONABLE", "PROBABLE", "DOUBTFUL") for m in missing):
        tail = f"Expect about {round(lost * 100)}% of the group's early production to be unavailable."
    else:
        tail = f"{round(lost * 100)}% of the group's early production is gone."
    return f"{lead} {verb} missing {names}. {tail}"
