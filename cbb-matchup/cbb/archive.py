"""
CBB archive: every finished D-I game this season, graded walk-forward.

For each game day the model is refit on results through the day before (no peeking),
then priced exactly like the live page: fair spread = rating gap + home court, fair
total = pace x efficiencies. The DraftKings line is ESPN's posted (closing) line for
that game, cached once per game. Graded three ways:
  * ATS: the model's side against the DraftKings spread (win / loss / push)
  * Total: the model's over/under against the DraftKings total
  * Straight up: did the model's favorite win
Injury adjustments are not replayed (the injury report of the day isn't kept).

    python -m cbb.archive            -> output/archive.json
"""
from __future__ import annotations

import json
import time
import urllib.request
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import numpy as np
import pandas as pd

from .config import DEFAULT
from .data import load_bundle, NONDI
from .ratings import fit_ratings
from .build import unit_ratings
from .espn import ROOT as RAW_ROOT

ODDS = "https://sports.core.api.espn.com/v2/sports/basketball/leagues/mens-college-basketball/events/{e}/competitions/{e}/odds"


def _cache_dir():
    d = Path(RAW_ROOT) / "odds_hist"
    d.mkdir(parents=True, exist_ok=True)
    return d


def fetch_line(eid):
    p = _cache_dir() / f"{eid}.json"
    if p.exists():
        return json.loads(p.read_text())
    try:
        req = urllib.request.Request(ODDS.format(e=eid), headers={"User-Agent": "Mozilla/5.0"})
        r = json.load(urllib.request.urlopen(req, timeout=20))
    except Exception:
        return None
    items = r.get("items", [])
    it = next((x for x in items if "draftkings" in str((x.get("provider") or {}).get("name", "")).lower()), items[0] if items else None)
    out = {"spread": it.get("spread"), "total": it.get("overUnder"), "details": it.get("details"),
           "book": (it.get("provider") or {}).get("name")} if it else {}
    p.write_text(json.dumps(out))
    return out


def build(season=2026, params=DEFAULT):
    t0 = time.time()
    b = load_bundle(season, params=params)
    games, teams = b["games"], b["teams"]
    tm = teams[teams.season == season].drop_duplicates("team_id").set_index("team_id")
    done = games[(games.season == season) & games.home_score.notna() & (games.home_id != NONDI) & (games.away_id != NONDI)]
    with ThreadPoolExecutor(16) as ex:
        lines = dict(zip(done.game_id, ex.map(fetch_line, done.game_id)))
    rows = []
    for d, day in done.groupby("date"):
        through = (pd.Timestamp(d) - pd.Timedelta(days=1)).strftime("%Y-%m-%d")
        g = games.copy()
        g.loc[(g.season == season) & (g.date > through), ["home_score", "away_score"]] = np.nan
        try:
            r = fit_ratings(g, teams, season, params, through_date=through)
            d1 = [t for t in r.index if t != NONDI]
            u = unit_ratings(b["team_games"], d1, through)
            lg_eff = float(u.league_eff.iloc[0])
        except Exception as e:
            print("archive: skip", d, e)
            continue
        for x in day.itertuples():
            h, a = x.home_id, x.away_id
            if h not in r.index or a not in r.index:
                continue
            hca = 0.0 if x.neutral else params.home_court
            m = float(r[h] - r[a] + hca)
            tot = None
            if h in u.index and a in u.index:
                pace = float(u.loc[h, "league_pace"] + u.loc[h, "pace_adj"] + u.loc[a, "pace_adj"])
                tot = pace / 100 * (2 * lg_eff + u.loc[h, "efficiency_off_adj"] + u.loc[a, "efficiency_def_adj"]
                                    + u.loc[a, "efficiency_off_adj"] + u.loc[h, "efficiency_def_adj"])
            hs, as_ = int(x.home_score), int(x.away_score)
            ln = lines.get(x.game_id) or {}
            sp, tl = ln.get("spread"), ln.get("total")
            row = {"id": str(x.game_id), "date": d, "away": tm.abbr.get(a, ""), "home": tm.abbr.get(h, ""),
                   "an": tm.name.get(a, ""), "hn": tm.name.get(h, ""), "neutral": bool(x.neutral),
                   "as": as_, "hs": hs, "fair": -round(m * 2) / 2, "margin": round(m, 1),
                   "fair_total": None if tot is None else round(float(tot), 1), "spread": sp, "total": tl}
            act = hs - as_
            row["su_pick"] = "home" if m > 0 else "away"
            row["su"] = "W" if (act > 0) == (m > 0) else "L"
            if sp is not None:
                edge = m + sp                         # >0: model likes home against the line
                row["edge"] = round(edge, 1)
                if abs(edge) >= 0.5:
                    row["ats_pick"] = "home" if edge > 0 else "away"
                    cov = act + sp
                    row["ats"] = "P" if cov == 0 else ("W" if (cov > 0) == (edge > 0) else "L")
                row["closer"] = "model" if abs(m - act) < abs(-sp - act) else "market" if abs(m - act) > abs(-sp - act) else "tie"
            if tl is not None and tot is not None:
                e2 = float(tot) - tl
                row["tot_edge"] = round(e2, 1)
                if abs(e2) >= 1:
                    row["ou_pick"] = "O" if e2 > 0 else "U"
                    s = hs + as_
                    row["ou"] = "P" if s == tl else ("W" if (s > tl) == (e2 > 0) else "L")
            rows.append(row)
    rows.sort(key=lambda z: (z["date"], z["home"]), reverse=True)
    print(f"archive: {len(rows)} games, {sum(1 for z in rows if z.get('spread') is not None)} with lines ({time.time() - t0:.0f}s)")
    return {"season": season, "built": pd.Timestamp.now(tz="UTC").strftime("%Y-%m-%dT%H:%M"), "games": rows}


if __name__ == "__main__":
    import sys
    data = build()
    out = Path(__file__).resolve().parents[1] / "output" / "archive.json"
    out.parent.mkdir(exist_ok=True)
    out.write_text(json.dumps(data))
    if len(sys.argv) > 1:      # render the Archive page: python -m cbb.archive <out.html>
        tpl = (Path(__file__).resolve().parents[2] / "web" / "cbb_archive.html").read_text(encoding="utf-8")
        page = Path(sys.argv[1])
        page.parent.mkdir(parents=True, exist_ok=True)
        page.write_text(tpl.replace("/*ARCHIVE*/null", json.dumps(data, separators=(",", ":")).replace("</", "<\\/")), encoding="utf-8")
        print("wrote", page)
