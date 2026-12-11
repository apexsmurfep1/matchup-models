"""
Fetch + cache men's college basketball data from ESPN's public site API.

    python -m cbb.espn            # incremental: missing days + the last 3 days + summaries
    python -m cbb.espn --full     # everything back to 2021-22 (first run)

Cache layout (cbb_data/raw):
    scoreboard/YYYYMMDD.json.gz      one per date, all Division I games (groups=50)
    summary/<event_id>.json.gz       box score (team + player) for completed games
    conferences.json                 conference id -> name

Requests are throttled (6 workers) and use a generic User-Agent. Past days are
fetched once; the last `refresh_days` and all future days are re-fetched each
run so schedules, scores and lines stay current.
"""
from __future__ import annotations

import argparse
import datetime as dt
import gzip
import json
import time
import urllib.request
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1] / "cbb_data" / "raw"
BASE = "https://site.api.espn.com/apis/site/v2/sports/basketball/mens-college-basketball"
UA = {"User-Agent": "Mozilla/5.0 (compatible; matchup-model/1.0)"}
# season start year -> (first date, last date)
SEASONS = {2021: ("2021-11-01", "2022-04-05"), 2022: ("2022-11-01", "2023-04-04"),
           2023: ("2023-11-01", "2024-04-09"), 2024: ("2024-11-01", "2025-04-08"),
           2025: ("2025-11-01", "2026-04-07"), 2026: ("2026-11-01", "2027-04-06")}


def _get(url: str, tries: int = 4):
    for k in range(tries):
        try:
            with urllib.request.urlopen(urllib.request.Request(url, headers=UA), timeout=30) as r:
                return json.load(r)
        except Exception:
            if k == tries - 1:
                raise
            time.sleep(1.5 * (k + 1))


def _save(path: Path, obj):
    path.parent.mkdir(parents=True, exist_ok=True)
    with gzip.open(path, "wt", encoding="utf-8") as f:
        json.dump(obj, f)


def load_json(path: Path):
    with gzip.open(path, "rt", encoding="utf-8") as f:
        return json.load(f)


def _dates(a: str, b: str):
    d, e = dt.date.fromisoformat(a), dt.date.fromisoformat(b)
    while d <= e:
        yield d
        d += dt.timedelta(days=1)


def fetch_scoreboards(seasons, refresh_days: int = 3, today: dt.date | None = None) -> int:
    today = today or dt.date.today()
    todo = []
    for s in seasons:
        for d in _dates(*SEASONS[s]):
            p = ROOT / "scoreboard" / f"{d:%Y%m%d}.json.gz"
            if not p.exists() or d >= today - dt.timedelta(days=refresh_days):
                todo.append((d, p))

    def one(item):
        d, p = item
        js = _get(f"{BASE}/scoreboard?dates={d:%Y%m%d}&groups=50&limit=1000")
        _save(p, js)
        return len(js.get("events", []))

    with ThreadPoolExecutor(6) as ex:
        n = sum(ex.map(one, todo))
    print(f"scoreboards: fetched {len(todo)} dates, {n} events")
    return len(todo)


def completed_event_ids(season: int) -> list[str]:
    ids = []
    for d in _dates(*SEASONS[season]):
        p = ROOT / "scoreboard" / f"{d:%Y%m%d}.json.gz"
        if not p.exists():
            continue
        for e in load_json(p).get("events", []):
            if e["competitions"][0]["status"]["type"].get("completed"):
                ids.append(e["id"])
    return ids


def fetch_summaries(season: int) -> int:
    todo = [i for i in completed_event_ids(season) if not (ROOT / "summary" / f"{i}.json.gz").exists()]

    def one(i):
        js = _get(f"{BASE}/summary?event={i}")
        keep = {"boxscore": js.get("boxscore", {}), "header": js.get("header", {})}
        _save(ROOT / "summary" / f"{i}.json.gz", keep)

    with ThreadPoolExecutor(6) as ex:
        list(ex.map(one, todo))
    print(f"summaries: fetched {len(todo)} box scores")
    return len(todo)


def fetch_conferences():
    js = _get(f"{BASE}/groups")
    out = {}

    def walk(g):
        if isinstance(g, dict):
            if "groupId" in g or "id" in g:
                gid = str(g.get("groupId") or g.get("id"))
                nm = g.get("abbreviation") or g.get("shortName") or g.get("name")
                if nm:
                    out[gid] = {"name": g.get("name"), "short": nm}
            for v in g.values():
                walk(v)
        elif isinstance(g, list):
            for v in g:
                walk(v)
    walk(js)
    (ROOT / "conferences.json").write_text(json.dumps(out, indent=1))
    print(f"conferences: {len(out)}")


def fetch_conference_members(seasons):
    """Conference membership per season from ESPN's standings endpoint (season = start year)."""
    for s in seasons:
        js = _get(f"https://site.api.espn.com/apis/v2/sports/basketball/mens-college-basketball/standings?season={s + 1}")
        out = {}
        for c in js.get("children", []):
            for e in c.get("standings", {}).get("entries", []):
                out[e["team"]["id"]] = {"conf_id": str(c.get("id")), "conf": c.get("abbreviation") or c.get("name"),
                                        "conf_name": c.get("name")}
        (ROOT / f"conferences_{s}.json").write_text(json.dumps(out))
    print(f"conference membership: {len(seasons)} seasons")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--full", action="store_true", help="all seasons since 2021-22")
    ap.add_argument("--season", type=int, default=2026)
    a = ap.parse_args()
    t = time.time()
    seasons = sorted(SEASONS) if a.full else [a.season]
    fetch_scoreboards(seasons)
    fetch_conference_members(seasons)
    fetch_summaries(a.season)
    print(f"done in {time.time() - t:.0f}s")


if __name__ == "__main__":
    main()
