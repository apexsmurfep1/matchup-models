"""
Full box scores (team + player stats, DraftKings line, injuries) for the "holic" game & props models.

    python -m holic.fetch nhl|cbb|cfb|soccer|all

Stored as data/<sport>/raw/box/<event>.json.gz (slimmed). Past games are fetched once.
"""
from __future__ import annotations

import datetime as dt
import sys
import time

from pate.espn import ROOT, SITE, dates, fetch_many, get, load, save, stale

TODAY = dt.date.today()
SEASONS = [2023, 2024, 2025, 2026]
PATH = {"nhl": "hockey/nhl", "cbb": "basketball/mens-college-basketball", "cfb": "football/college-football"}


def _slim_ath(a):
    at = a.get("athlete", {})
    return {"id": at.get("id"), "name": at.get("displayName"), "short": at.get("shortName"),
            "pos": (at.get("position") or {}).get("abbreviation"), "jersey": at.get("jersey"),
            "stats": a.get("stats"), "starter": a.get("starter"), "dnp": a.get("didNotPlay"), "reason": a.get("reason")}


def slim(js):
    bx = js.get("boxscore", {})
    out = {"header": js.get("header", {}), "teams": bx.get("teams", []), "players": []}
    for t in bx.get("players", []) or []:
        out["players"].append({"team": t.get("team", {}).get("id"), "groups": [
            {"name": g.get("name"), "keys": g.get("keys"), "athletes": [_slim_ath(a) for a in g.get("athletes", [])]}
            for g in t.get("statistics", [])]})
    pc = js.get("pickcenter") or []
    if pc:
        p = pc[0]
        out["line"] = {"provider": (p.get("provider") or {}).get("name"), "spread": p.get("spread"),
                       "total": p.get("overUnder"),
                       "home_ml": (p.get("homeTeamOdds") or {}).get("moneyLine"),
                       "away_ml": (p.get("awayTeamOdds") or {}).get("moneyLine"),
                       "draw_ml": (p.get("drawOdds") or {}).get("moneyLine"),
                       "home_fav": (p.get("homeTeamOdds") or {}).get("favorite")}
    if js.get("rosters"):
        out["rosters"] = [{"team": r.get("team", {}).get("id"), "roster": [
            {"id": (x.get("athlete") or {}).get("id"), "name": (x.get("athlete") or {}).get("displayName"),
             "pos": (x.get("position") or {}).get("abbreviation"), "starter": x.get("starter"),
             "subbedIn": x.get("subbedIn"), "subbedOut": x.get("subbedOut"),
             "stats": {s["name"]: s.get("value") for s in x.get("stats", [])}}
            for x in r.get("roster", [])]} for r in js["rosters"]]
    if js.get("injuries"):
        out["injuries"] = js["injuries"]
    return out


def _completed_ids(files):
    ids = []
    for f in files:
        try:
            evs = load(f).get("events", [])
        except Exception:
            continue
        for e in evs:
            st = e["competitions"][0]["status"]["type"]
            if st.get("completed"):
                ids.append((e["id"], e["date"][:10]))
    return ids


def cbb_scoreboards():
    raw = ROOT / "cbb" / "raw"
    items = []
    for s in SEASONS:
        for d in dates(f"{s}-11-01", min(f"{s + 1}-04-10", (TODAY + dt.timedelta(days=8)).isoformat())):
            p = raw / "scoreboard" / f"{d:%Y%m%d}.json.gz"
            if stale(p, d, TODAY, 3):
                items.append((d, p, f"{SITE}/{PATH['cbb']}/scoreboard?dates={d:%Y%m%d}&groups=50&limit=400"))
    print("cbb scoreboards", fetch_many(items, None, workers=10), "/", len(items))


def box(sport):
    if sport == "cbb":
        cbb_scoreboards()
    todo = []
    if sport == "soccer":
        from fetch import LEAGUES
        for lg in LEAGUES:
            raw = ROOT / "soccer" / "raw" / lg
            files = [f for f in (raw / "scoreboard").glob("*.json.gz") if f.stem[:6] >= "202107"]
            for i, _ in _completed_ids(files):
                q = raw / "box" / f"{i}.json.gz"
                if not q.exists():
                    todo.append((i, q, f"{SITE}/soccer/{lg}/summary?event={i}"))
    else:
        raw = ROOT / sport / "raw"
        files = sorted((raw / "scoreboard").glob("*.json.gz"))
        if sport == "nhl":
            files = [f for f in files if f.stem >= "20211001"]
        if sport == "cfb":
            files = [f for f in files if int(f.stem[:4]) >= 2021]
        for i, _ in set(_completed_ids(files)):
            q = raw / "box" / f"{i}.json.gz"
            if not q.exists():
                todo.append((i, q, f"{SITE}/{PATH[sport]}/summary?event={i}"))
    t = time.time()
    print(sport, "box scores to fetch:", len(todo), flush=True)
    n = fetch_many(todo, slim, workers=12)
    print(sport, "box", n, "/", len(todo), f"{time.time() - t:.0f}s", flush=True)


if __name__ == "__main__":
    for s in (["nhl", "cfb", "soccer", "cbb"] if sys.argv[1] == "all" else sys.argv[1:]):
        box(s)
