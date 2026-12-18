"""
Players behind each CFB Unit vs Unit matchup.

For every team on the slate: ESPN's season leaders (passing, rushing, receiving,
defense incl. interceptions) plus jersey numbers from the roster. The page's Unit
vs Unit popups pick the QB / RB / WR / TE and the defenders that matter for each
unit from these lists.
"""
from __future__ import annotations

import json
import re
import urllib.request
from concurrent.futures import ThreadPoolExecutor

BASE = "https://site.api.espn.com/apis/site/v2/sports/football/college-football"
DL = {"DL", "DT", "DE", "NT", "EDGE"}
LB = {"LB", "ILB", "OLB", "MLB"}
CB = {"CB", "DB"}
SA = {"S", "FS", "SS"}


def get(url):
    req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0"})
    with urllib.request.urlopen(req, timeout=30) as r:
        return json.loads(r.read())


def _n(x):
    try:
        return float(str(x).replace(",", ""))
    except (TypeError, ValueError):
        return 0.0


def team_ids():
    d = get(f"{BASE}/teams?limit=1000")
    out = {}
    for t in d["sports"][0]["leagues"][0]["teams"]:
        t = t["team"]
        out.setdefault(t.get("abbreviation"), t["id"])
    return out


def team_players(tid, season):
    st = get(f"{BASE}/teams/{tid}/athletes/statistics?season={season}&seasontype=2")
    try:
        ro = get(f"{BASE}/teams/{tid}/roster")
        jersey = {x["id"]: x.get("jersey") for g in ro.get("athletes", []) for x in g.get("items", [])}
    except Exception:
        jersey = None
    P = {}
    for r in st.get("results", []):
        if r["name"] not in ("passing", "rushing", "receiving", "defensive"):
            continue
        for l in r.get("leaders", []):
            a = l["athlete"]
            s = {}
            for blk in l.get("statistics", []):
                for x in blk.get("stats", []):
                    s.setdefault(x["abbreviation"], x["displayValue"])
            if r["name"] == "passing":
                s["PYDS"] = s.get("NYDS") or s.get("YDS")
            p = P.setdefault(a["id"], {"name": a["displayName"], "pos": (a.get("position") or {}).get("abbreviation", ""),
                                       "no": (jersey or {}).get(a["id"]), "on": jersey is None or a["id"] in jersey})
            p[r["name"]] = s
    out = []
    for p in P.values():
        pa, ru, re_, de = (p.get(k, {}) for k in ("passing", "rushing", "receiving", "defensive"))
        out.append({"name": p["name"], "pos": p["pos"], "no": p["no"], "on": p["on"],
                    "att": _n(pa.get("ATT")), "cmp": _n(pa.get("CMP")), "pyds": _n(pa.get("PYDS")), "ptd": _n(pa.get("TD")), "int_t": _n(pa.get("INT")),
                    "car": _n(ru.get("CAR")), "ryds": _n(ru.get("YDS")), "rtd": _n(ru.get("TD")), "fum": _n(ru.get("LST")),
                    "rec": _n(re_.get("REC")), "recyds": _n(re_.get("YDS")), "rectd": _n(re_.get("TD")),
                    "tkl": _n(de.get("TOT")), "tfl": _n(de.get("TFL")), "sk": _n(de.get("SACK")), "int": _n(de.get("INT")), "pd": _n(de.get("PD"))})
    return out


def line(p, kind):
    f = lambda v: (f"{v:.1f}".rstrip("0").rstrip(".") if v % 1 else f"{int(v):,}")
    if kind == "qb":
        return f"{f(p['cmp'])}/{f(p['att'])} · {f(p['pyds'])} yds · {f(p['ptd'])} TD · {f(p['int_t'])} INT"
    if kind == "rb":
        return f"{f(p['car'])} car · {f(p['ryds'])} yds · {f(p['rtd'])} TD"
    if kind == "rec":
        return f"{f(p['rec'])} rec · {f(p['recyds'])} yds · {f(p['rectd'])} TD"
    return f"{f(p['tkl'])} tkl · {f(p['tfl'])} TFL · {f(p['sk'])} sk · {f(p['int'])} INT"


def slots(pl):
    """The named slots a popup can ask for: QB, RB1-2, WR1-3, TE, DL1-2, EDGE1, LB1-2, CB1-2, S1-2."""
    gone = sorted([p for p in pl if not p["on"] and (p["att"] >= 50 or p["car"] >= 40 or p["rec"] >= 15 or p["tkl"] >= 25)],
                  key=lambda p: -(p["att"] + p["car"] + p["rec"] * 2 + p["tkl"]))
    pl = [p for p in pl if p["on"]]
    by = lambda keep, key: sorted([p for p in pl if keep(p)], key=key, reverse=True)
    out = {"_gone": [f"{p['name']} ({p['pos']})" for p in gone]}
    def put(lbl, lst, kind):
        for i, p in enumerate(lst):
            out[f"{lbl}{i + 1}" if lbl not in ("QB",) else lbl] = {"no": p["no"], "name": p["name"], "pos": p["pos"], "line": line(p, kind)}
            if lbl == "QB":
                break
    put("QB", by(lambda p: p["att"] > 0, lambda p: p["att"]), "qb")
    put("RB", by(lambda p: p["car"] > 0 and p["pos"] != "QB", lambda p: p["car"])[:2], "rb")
    put("WR", by(lambda p: p["rec"] > 0 and p["pos"] == "WR", lambda p: p["recyds"])[:3], "rec")
    put("TE", by(lambda p: p["rec"] > 0 and p["pos"] == "TE", lambda p: p["recyds"])[:1], "rec")
    put("DL", by(lambda p: p["pos"] in DL and p["tkl"] > 0, lambda p: p["tfl"] * 2 + p["sk"] * 2 + p["tkl"] * .2)[:2], "def")
    put("RUSH", by(lambda p: (p["pos"] in DL or p["pos"] in LB) and p["sk"] > 0, lambda p: p["sk"] * 3 + p["tfl"])[:2], "def")
    put("LB", by(lambda p: p["pos"] in LB and p["tkl"] > 0, lambda p: p["tkl"])[:2], "def")
    put("CB", by(lambda p: p["pos"] in CB and p["tkl"] > 0, lambda p: p["int"] * 4 + p["pd"] * 1.5 + p["tkl"] * .2)[:2], "def")
    put("S", by(lambda p: p["pos"] in SA and p["tkl"] > 0, lambda p: p["tkl"] + p["int"] * 4)[:2], "def")
    put("BALL", by(lambda p: p["tkl"] > 0 and p["pos"] not in ("QB", "RB", "WR", "TE"), lambda p: p["int"] * 5 + p["pd"] + p["sk"] * .5)[:3], "def")
    return out


def build(data, season=2026):
    abbrs = sorted({g[s]["abbr"] for g in data["games"] for s in ("away", "home")})
    ids = {}
    for g in data["games"]:
        for s in ("away", "home"):
            m = re.search(r"/ncaa/500/(\d+)\.png", str(g[s].get("logo") or ""))
            if m:
                ids[g[s]["abbr"]] = m.group(1)
    if len(ids) < len(abbrs):
        tid = team_ids()
        for a in abbrs:
            ids.setdefault(a, tid.get(a))
    def one(a):
        try:
            return a, slots(team_players(ids[a], season)) if ids.get(a) else None
        except Exception as e:
            print("cfb players failed for", a, e)
            return a, None
    with ThreadPoolExecutor(8) as ex:
        res = dict(ex.map(one, abbrs))
    return {a: v for a, v in res.items() if v}
