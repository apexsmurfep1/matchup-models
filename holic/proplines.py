"""DraftKings player prop lines from ESPN's core API (the same source NBAholic uses), for upcoming games."""
from __future__ import annotations

import re
from concurrent.futures import ThreadPoolExecutor

from pate.espn import ROOT, get, save

CORE = "https://sports.core.api.espn.com/v2/sports"
PATHS = {"nhl": "hockey/leagues/nhl", "cbb": "basketball/leagues/mens-college-basketball",
         "cfb": "football/leagues/college-football"}
# ESPN prop type -> our stat key (over/under markets come as two items per player, over first)
TYPES = {
    "nhl": {"Total Points": "points", "Total Assists": "assists", "Total Shots on Goal": "sog", "Total Goals": "goals"},
    "soccer": {"Total Shots": "shots", "Total Shots on Target": "sot", "Total Assists": "assists"},
    "cbb": {"Total Points": "pts", "Total Rebounds": "reb", "Total Assists": "ast", "Total 3-Point Field Goals": "fg3m",
            "Total Points, Rebounds, and Assists": "pra"},
    "cfb": {"Total Passing Yards": "pass_yds", "Total Rushing Yards": "rush_yds", "Total Receiving Yards": "rec_yds",
            "Total Receptions": "rec"},
}
ANYTIME = {"Anytime Goalscorer": "goals"}
# one-sided "N+" ladders: keep every rung, the site shows the one nearest the projection
MILESTONES = {"soccer": {"Shots Milestones": "shots", "Shots on Target Milestones": "sot", "Assists Milestones": "assists"},
              "nhl": {}, "cbb": {}, "cfb": {}}


def _am(x):
    try:
        return int(str(x).replace("+", ""))
    except Exception:
        return None


def fetch(sport, games):
    """games: [(event_id, league)] -> {pid: {stat: {line, over, under}}} (+ anytime scorer odds as line 0.5)."""
    def one(g):
        eid, lg = g
        path = f"soccer/leagues/{lg}" if sport == "soccer" else PATHS[sport]
        try:
            js = get(f"{CORE}/{path}/events/{eid}/competitions/{eid}/odds/100/propBets?limit=1000", tries=2)
        except Exception:
            return eid, []
        return eid, js.get("items", [])
    out, raw = {}, {}
    with ThreadPoolExecutor(8) as ex:
        for eid, items in ex.map(one, games):
            raw[eid] = len(items)
            seen = {}
            for it in items:
                t = (it.get("type") or {}).get("name")
                m = re.search(r"/athletes/(\d+)", (it.get("athlete") or {}).get("$ref", ""))
                if not m:
                    continue
                pid = m.group(1)
                price = _am(((it.get("odds") or {}).get("american") or {}).get("value"))
                if price is None:
                    price = _am((((it.get("current") or {}).get("over") or {}).get("american")))
                if t in TYPES.get(sport, {}):
                    stat = TYPES[sport][t]
                    line = ((it.get("current") or {}).get("target") or {}).get("value")
                    if line is None:
                        continue
                    k = (pid, stat, line)
                    rec = out.setdefault(pid, {}).setdefault(stat, {"line": float(line)})
                    if rec.get("line") != float(line):
                        continue
                    if k not in seen:
                        seen[k] = 1
                        rec["over"] = price
                    else:
                        rec["under"] = price
                elif t in ANYTIME:
                    out.setdefault(pid, {}).setdefault("_ladder", {}).setdefault("goals", []).append({"line": 0.5, "over": price})
                elif t in MILESTONES.get(sport, {}):
                    tgt = ((it.get("current") or {}).get("target") or {}).get("value")
                    if tgt is None or price is None:
                        continue
                    out.setdefault(pid, {}).setdefault("_ladder", {}).setdefault(MILESTONES[sport][t], []).append(
                        {"line": float(tgt) - 0.5, "over": price})
    save(ROOT / sport / "holic" / "proplines.json.gz", {"lines": out, "events": raw})
    return out
