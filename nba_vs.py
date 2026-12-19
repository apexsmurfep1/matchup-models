"""
Season stat lines for the NBA Classic "Vs" comparison: own + opponent box totals per team
from ESPN box scores (cached per game), written to <site>/nba/model/data/vs.json.

    python nba_vs.py site
"""
from __future__ import annotations

import datetime as dt
import gzip
import json
import sys
import urllib.request
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

SB = "https://site.api.espn.com/apis/site/v2/sports/basketball/nba/scoreboard?dates={d}"
SUM = "https://site.api.espn.com/apis/site/v2/sports/basketball/nba/summary?event={e}"
CACHE = Path(__file__).resolve().parent / "data" / "nba_box"
ABBR = {"SA": "SAS", "GS": "GSW", "NY": "NYK", "NO": "NOP", "UTAH": "UTA", "WSH": "WAS"}


def get(url):
    req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0"})
    with urllib.request.urlopen(req, timeout=30) as r:
        return json.loads(r.read())


def season_start(today):
    y = today.year if today.month >= 9 else today.year - 1
    return dt.date(y, 10, 15)


def finals(today):
    days = [season_start(today) + dt.timedelta(n) for n in range((today - season_start(today)).days)]
    def one(d):
        try:
            return [e for e in get(SB.format(d=d.strftime("%Y%m%d"))).get("events", [])
                    if e["status"]["type"].get("completed") and e.get("season", {}).get("type") == 2]
        except Exception:
            return []
    with ThreadPoolExecutor(12) as ex:
        return [e for evs in ex.map(one, days) for e in evs]


def box(eid):
    CACHE.mkdir(parents=True, exist_ok=True)
    p = CACHE / f"{eid}.json.gz"
    if p.exists():
        return json.loads(gzip.decompress(p.read_bytes()))
    try:
        d = get(SUM.format(e=eid))
    except Exception:
        return None
    teams = []
    for t in d.get("boxscore", {}).get("teams", []):
        teams.append({"abbr": ABBR.get(t["team"]["abbreviation"], t["team"]["abbreviation"]), "home": t.get("homeAway") == "home",
                      "s": {x["name"]: x.get("displayValue") for x in t.get("statistics", [])}})
    for c in d.get("header", {}).get("competitions", [{}])[0].get("competitors", []):
        for t in teams:
            if ABBR.get(c["team"]["abbreviation"], c["team"]["abbreviation"]) == t["abbr"]:
                t["pts"] = float(c.get("score") or 0)
    out = {"id": eid, "teams": teams}
    if len(teams) == 2 and all("pts" in t for t in teams):
        p.write_bytes(gzip.compress(json.dumps(out).encode()))
    return out


def _n(x):
    try:
        return float(x)
    except (TypeError, ValueError):
        return 0.0


def _pair(x):
    try:
        a, b = str(x).split("-")
        return float(a), float(b)
    except Exception:
        return 0.0, 0.0


def line(t):
    s = t["s"]
    fgm, fga = _pair(s.get("fieldGoalsMade-fieldGoalsAttempted"))
    tpm, tpa = _pair(s.get("threePointFieldGoalsMade-threePointFieldGoalsAttempted"))
    ftm, fta = _pair(s.get("freeThrowsMade-freeThrowsAttempted"))
    return {"PTS": t.get("pts", 0), "FGM": fgm, "FGA": fga, "TPM": tpm, "TPA": tpa, "FTM": ftm, "FTA": fta,
            "OREB": _n(s.get("offensiveRebounds")), "DREB": _n(s.get("defensiveRebounds")), "AST": _n(s.get("assists")),
            "STL": _n(s.get("steals")), "BLK": _n(s.get("blocks")), "TOV": _n(s.get("totalTurnovers") or s.get("turnovers")),
            "PAINT": _n(s.get("pointsInPaint")), "FB": _n(s.get("fastBreakPoints")), "PTO": _n(s.get("turnoverPoints"))}


def build(today=None):
    today = today or dt.date.today()
    evs = finals(today)
    with ThreadPoolExecutor(12) as ex:
        boxes = [b for b in ex.map(box, [e["id"] for e in evs]) if b and len(b["teams"]) == 2]
    agg = {}
    for b in boxes:
        for i in (0, 1):
            t, o = b["teams"][i], b["teams"][1 - i]
            me, op = line(t), line(o)
            A = agg.setdefault(t["abbr"], {"n": 0, "hw": 0, "hl": 0, "aw": 0, "al": 0, "cw": 0, "cl": 0, **{k: 0.0 for k in me}, **{"O_" + k: 0.0 for k in op}})
            A["n"] += 1
            for k, v in me.items():
                A[k] += v
            for k, v in op.items():
                A["O_" + k] += v
            win, m = me["PTS"] > op["PTS"], me["PTS"] - op["PTS"]
            A["hw" if t["home"] and win else "hl" if t["home"] else "aw" if win else "al"] += 1
            if abs(m) <= 5:
                A["cw" if win else "cl"] += 1
    div = lambda a, b: a / b if b else None
    r1 = lambda x: None if x is None else round(x, 1)
    out = {}
    for t, A in agg.items():
        n = A["n"]
        poss = A["FGA"] - A["OREB"] + A["TOV"] + 0.44 * A["FTA"]
        oposs = A["O_FGA"] - A["O_OREB"] + A["O_TOV"] + 0.44 * A["O_FTA"]
        out[t] = {k: r1(v) for k, v in {
            "ppg": A["PTS"] / n, "opp_ppg": A["O_PTS"] / n, "margin": (A["PTS"] - A["O_PTS"]) / n,
            "fg_pct": 100 * div(A["FGM"], A["FGA"]), "fg3_pct": 100 * div(A["TPM"], A["TPA"]), "ft_pct": 100 * div(A["FTM"], A["FTA"]),
            "fg3m": A["TPM"] / n, "fg3a_rate": 100 * div(A["TPA"], A["FGA"]), "fta": A["FTA"] / n,
            "reb": (A["OREB"] + A["DREB"]) / n, "ast": A["AST"] / n, "ast_rate": 100 * div(A["AST"], A["FGM"]), "tov": A["TOV"] / n,
            "stl": A["STL"] / n, "blk": A["BLK"] / n, "paint": A["PAINT"] / n, "fastbreak": A["FB"] / n, "pts_off_to": A["PTO"] / n,
            "opp_fg_pct": 100 * div(A["O_FGM"], A["O_FGA"]), "opp_fg3_pct": 100 * div(A["O_TPM"], A["O_TPA"]),
            "opp_tov_pct": 100 * div(A["O_TOV"], oposs), "opp_ftr": 100 * div(A["O_FTM"], A["O_FGA"]), "opp_reb": (A["O_OREB"] + A["O_DREB"]) / n,
            "opp_paint": A["O_PAINT"] / n, "opp_fg3m": A["O_TPM"] / n, "opp_pts_off_to": A["O_PTO"] / n}.items()}
        out[t].update({"home": f"{A['hw']}-{A['hl']}", "away": f"{A['aw']}-{A['al']}", "close": f"{A['cw']}-{A['cl']}"})
    print(f"nba vs: {len(boxes)} games, {len(out)} teams")
    return {"built": dt.datetime.now(dt.timezone.utc).isoformat(timespec="minutes"), "teams": out}


if __name__ == "__main__":
    site = Path(sys.argv[1] if len(sys.argv) > 1 else "site")
    p = site / "nba" / "model" / "data" / "vs.json"
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(json.dumps(build()))
    print("wrote", p)
