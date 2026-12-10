"""
Download + cache ESPN data for the new sports.

    python fetch.py nhl            # incremental (missing days + last 3 days + future week)
    python fetch.py cfb
    python fetch.py soccer
    python fetch.py tennis
    python fetch.py all --full     # first run: every season back to 2021
"""
from __future__ import annotations

import argparse
import datetime as dt
import time

from pate.espn import ROOT, SITE, dates, fetch_many, stale, get, save

TODAY = dt.date.today()

# ------------------------------------------------------------------ NHL (by date)
NHL_SEASONS = {s: (f"{s}-10-01", f"{s + 1}-06-30") for s in range(2021, 2027)}


def nhl(full: bool, season: int = 2026):
    raw = ROOT / "nhl" / "raw"
    items = []
    for s in (NHL_SEASONS if full else [season]):
        a, b = NHL_SEASONS[s]
        for d in dates(a, b):
            p = raw / "scoreboard" / f"{d:%Y%m%d}.json.gz"
            # past: once; last 3 days + next 3 weeks: every run; further future: once (schedule)
            if stale(p, d, TODAY, 3) and (d <= TODAY + dt.timedelta(days=21) or not p.exists()):
                items.append((d, p, f"{SITE}/hockey/nhl/scoreboard?dates={d:%Y%m%d}&limit=100"))
    n = fetch_many(items, None)
    print(f"nhl scoreboards: {n}/{len(items)}")
    # box scores for completed current-season games (units + skater production)
    from pate.espn import load
    ids = []
    a, b = NHL_SEASONS[season]
    for d in dates(a, min(TODAY, dt.date.fromisoformat(b)).isoformat()):
        p = raw / "scoreboard" / f"{d:%Y%m%d}.json.gz"
        if p.exists():
            for e in load(p).get("events", []):
                if e["competitions"][0]["status"]["type"].get("completed"):
                    ids.append(e["id"])
    todo = [(i, raw / "summary" / f"{i}.json.gz", f"{SITE}/hockey/nhl/summary?event={i}")
            for i in ids if not (raw / "summary" / f"{i}.json.gz").exists()]
    keep = lambda js: {"boxscore": js.get("boxscore", {}), "header": js.get("header", {})}
    print(f"nhl summaries: {fetch_many(todo, keep)}/{len(todo)}")
    save(raw / "injuries.json.gz", get(f"{SITE}/hockey/nhl/injuries"))


# ------------------------------------------------------------------ CFB (by week)
CFB_SEASONS = list(range(2021, 2027))


def cfb(full: bool, season: int = 2026):
    raw = ROOT / "cfb" / "raw"
    items = []
    for s in (CFB_SEASONS if full else [season]):
        for st, weeks in ((2, range(1, 17)), (3, [1])):
            for w in weeks:
                p = raw / "scoreboard" / f"{s}_{st}_{w:02d}.json.gz"
                if full and p.exists() and s < season:
                    continue
                items.append((s, p, f"{SITE}/football/college-football/scoreboard?dates={s}&week={w}"
                                    f"&seasontype={st}&groups=80&limit=400"))
    print(f"cfb scoreboards: {fetch_many(items, None)}/{len(items)}")
    # FCS opponents show up inside FBS scoreboards; conference membership per season
    for s in (CFB_SEASONS if full else [season]):
        p = raw / f"standings_{s}.json.gz"
        if p.exists() and s < season:
            continue
        try:
            save(p, get(f"https://site.api.espn.com/apis/v2/sports/football/college-football/standings?season={s}&group=80"))
        except Exception as e:
            print("standings", s, e)
    # box scores for the current season (unit stats)
    from pate.espn import load
    ids = []
    for f in sorted((raw / "scoreboard").glob(f"{season}_*.json.gz")):
        for e in load(f).get("events", []):
            if e["competitions"][0]["status"]["type"].get("completed"):
                ids.append(e["id"])
    todo = [(i, raw / "summary" / f"{i}.json.gz", f"{SITE}/football/college-football/summary?event={i}")
            for i in set(ids) if not (raw / "summary" / f"{i}.json.gz").exists()]
    keep = lambda js: {"boxscore": {"teams": js.get("boxscore", {}).get("teams", [])}, "header": js.get("header", {})}
    print(f"cfb summaries: {fetch_many(todo, keep)}/{len(todo)}")
    try:
        save(raw / "injuries.json.gz", get(f"{SITE}/football/college-football/injuries"))
    except Exception:
        pass


# ------------------------------------------------------------------ Soccer (monthly ranges)
LEAGUES = {"eng.1": "Premier League", "esp.1": "LaLiga", "ita.1": "Serie A", "ger.1": "Bundesliga", "fra.1": "Ligue 1"}
SOCCER_SEASONS = list(range(2021, 2027))


def _months(s):
    d = dt.date(s, 7, 1)
    while d < dt.date(s + 1, 7, 1):
        nxt = (d.replace(day=28) + dt.timedelta(days=4)).replace(day=1)
        yield d, nxt - dt.timedelta(days=1)
        d = nxt


def soccer(full: bool, season: int = 2026):
    items = []
    for lg in LEAGUES:
        raw = ROOT / "soccer" / "raw" / lg
        for s in (SOCCER_SEASONS if full else [season]):
            for a, b in _months(s):
                p = raw / "scoreboard" / f"{a:%Y%m}.json.gz"
                if p.exists() and b < TODAY - dt.timedelta(days=3):
                    continue
                items.append((a, p, f"{SITE}/soccer/{lg}/scoreboard?dates={a:%Y%m}&limit=500"))
    print(f"soccer scoreboards: {fetch_many(items, None)}/{len(items)}")
    from pate.espn import load
    todo = []
    for lg in LEAGUES:
        raw = ROOT / "soccer" / "raw" / lg
        for f in (raw / "scoreboard").glob("*.json.gz"):
            if f.stem[:6] < f"{season}07":
                continue
            for e in load(f).get("events", []):
                if e["competitions"][0]["status"]["type"].get("completed"):
                    q = raw / "summary" / f"{e['id']}.json.gz"
                    if not q.exists():
                        todo.append((e["id"], q, f"{SITE}/soccer/{lg}/summary?event={e['id']}"))
    keep = lambda js: {"boxscore": {"teams": js.get("boxscore", {}).get("teams", [])}, "header": js.get("header", {})}
    print(f"soccer summaries: {fetch_many(todo, keep)}/{len(todo)}")


# ------------------------------------------------------------------ Tennis (every 3 days)
def tennis(full: bool, season: int = 2026):
    items = []
    start = "2023-12-25" if full else (TODAY - dt.timedelta(days=21)).isoformat()
    end = (TODAY + dt.timedelta(days=14)).isoformat()
    for tour in ("atp", "wta"):
        raw = ROOT / "tennis" / "raw" / tour
        for d in dates(start, end, 3):
            p = raw / "scoreboard" / f"{d:%Y%m%d}.json.gz"
            if stale(p, d, TODAY, 6):
                items.append((d, p, f"{SITE}/tennis/{tour}/scoreboard?dates={d:%Y%m%d}"))

    def slim(js):  # singles only, drop the heavy link/broadcast blobs
        for e in js.get("events", []):
            e["groupings"] = [g for g in e.get("groupings", []) if "Singles" in g["grouping"]["displayName"]]
            for g in e["groupings"]:
                for c in g["competitions"]:
                    for k in ("geoBroadcasts", "broadcasts", "highlights"):
                        c.pop(k, None)
                    for x in c.get("competitors", []):
                        (x.get("athlete") or {}).pop("links", None)
            e.pop("links", None)
        return js
    print(f"tennis scoreboards: {fetch_many(items, slim, workers=4)}/{len(items)}")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("sport", choices=["nhl", "cfb", "soccer", "tennis", "all"])
    ap.add_argument("--full", action="store_true")
    a = ap.parse_args()
    t = time.time()
    for s in (["nhl", "cfb", "soccer", "tennis"] if a.sport == "all" else [a.sport]):
        globals()[s](a.full)
    print(f"done in {time.time() - t:.0f}s")


if __name__ == "__main__":
    main()
