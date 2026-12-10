"""
ESPN public site API: fetch + gzip cache, shared by every sport.

Cache layout: data/<sport>/raw/<kind>/<key>.json.gz
Past keys are fetched once; keys touching the last `refresh_days` (and the
future) are re-fetched every run so scores, schedules and lines stay current.
Requests use a generic User-Agent and a small thread pool.
"""
from __future__ import annotations

import datetime as dt
import gzip
import json
import time
import urllib.request
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1] / "data"
SITE = "https://site.api.espn.com/apis/site/v2/sports"
UA = {"User-Agent": "Mozilla/5.0 (compatible; matchup-model/1.0)", "Accept-Encoding": "gzip"}


def get(url: str, tries: int = 4):
    for k in range(tries):
        try:
            with urllib.request.urlopen(urllib.request.Request(url, headers=UA), timeout=40) as r:
                b = r.read()
            if b[:2] == b"\x1f\x8b":
                b = gzip.decompress(b)
            return json.loads(b)
        except Exception:
            if k == tries - 1:
                raise
            time.sleep(1.5 * (k + 1))


def save(path: Path, obj):
    path.parent.mkdir(parents=True, exist_ok=True)
    with gzip.open(path, "wt", encoding="utf-8") as f:
        json.dump(obj, f)


def load(path: Path):
    with gzip.open(path, "rt", encoding="utf-8") as f:
        return json.load(f)


def dates(a: str, b: str, step: int = 1):
    d, e = dt.date.fromisoformat(a), dt.date.fromisoformat(b)
    while d <= e:
        yield d
        d += dt.timedelta(days=step)


def fetch_many(items, fn, workers: int = 6) -> int:
    """items: [(key, path, url)]; fn(js) -> js to store (or None to store as-is)."""
    def one(it):
        _, p, url = it
        try:
            js = get(url)
        except Exception as e:  # keep going; a missing day is re-tried next run
            print(f"  fetch failed {url}: {e}")
            return 0
        save(p, fn(js) if fn else js)
        return 1
    with ThreadPoolExecutor(workers) as ex:
        return sum(ex.map(one, items))


def stale(p: Path, d: dt.date, today: dt.date, refresh_days: int) -> bool:
    return (not p.exists()) or d >= today - dt.timedelta(days=refresh_days)
