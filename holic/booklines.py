"""Sportsbook prop lines from The Odds API for the sports ESPN has none for (CBB, CFB player props; tennis match markets).

    ODDS_API_KEY=... python -m holic.booklines cbb cfb tennis

Reads the already-built output/holic/<sport>/data/props.json, fills each player's market "line" with the
best-available book (DraftKings first, then FanDuel, BetMGM, Caesars, others) and re-prices it with the model's
projection and dispersion, the same way NHL/soccer lines from ESPN are handled. Tennis gets book moneyline,
total games and game handicap next to the model's fair prices.

The key is read from the environment only and never written or printed. Usage cost on The Odds API is one
credit per market returned per event; games with no props posted cost nothing.
"""
from __future__ import annotations

import difflib
import json
import os
import re
import sys
import unicodedata
from datetime import datetime, timedelta, timezone
from pathlib import Path

import requests
from scipy.stats import norm

from . import props

API = "https://api.the-odds-api.com/v4"
OUT = Path(__file__).resolve().parent.parent / "output" / "holic"
BOOKS = ["draftkings", "fanduel", "betmgm", "williamhill_us", "espnbet", "betrivers", "fanatics", "bovada", "betonlineag"]
BOOK_NAME = {"draftkings": "DraftKings", "fanduel": "FanDuel", "betmgm": "BetMGM", "williamhill_us": "Caesars",
             "espnbet": "ESPN BET", "betrivers": "BetRivers", "fanatics": "Fanatics", "bovada": "Bovada",
             "betonlineag": "BetOnline"}
SPORT_KEY = {"cbb": "basketball_ncaab", "cfb": "americanfootball_ncaaf"}
MARKETS = {
    "cbb": {"player_points": "pts", "player_rebounds": "reb", "player_assists": "ast", "player_threes": "fg3m",
            "player_points_rebounds_assists": "pra"},
    "cfb": {"player_pass_yds": "pass_yds", "player_rush_yds": "rush_yds", "player_reception_yds": "rec_yds",
            "player_receptions": "rec", "player_pass_tds": "pass_td"},
}
HOURS_AHEAD = {"cbb": 48, "cfb": 120}
USAGE = {}


def _key():
    k = os.environ.get("ODDS_API_KEY", "").strip()
    if not k:
        sys.exit("ODDS_API_KEY is not set")
    return k


def _get(path, **params):
    r = requests.get(f"{API}{path}", params={"apiKey": _key(), **params}, timeout=30)
    USAGE["remaining"] = r.headers.get("x-requests-remaining")
    USAGE["used"] = r.headers.get("x-requests-used")
    if r.status_code == 422 or r.status_code == 404:
        return None
    if r.status_code == 401:
        sys.exit("The Odds API rejected the key (401)")
    r.raise_for_status()
    return r.json()


def norm_name(s):
    s = unicodedata.normalize("NFKD", s or "").encode("ascii", "ignore").decode().lower()
    s = re.sub(r"[.'`\-]", " ", s)
    s = re.sub(r"\b(jr|sr|ii|iii|iv|v)\b", " ", s)
    return " ".join(s.split())


def _sim(a, b):
    return difflib.SequenceMatcher(None, norm_name(a), norm_name(b)).ratio()


def _implied(a):
    return 100 / (a + 100) if a > 0 else -a / (-a + 100)


def _fair(p):
    if not (0.01 < p < 0.99):
        return None
    return int(round(-100 * p / (1 - p))) if p >= 0.5 else int(round(100 * (1 - p) / p))


def _r(x, n=3):
    return None if x is None else round(float(x), n)


def _load(sport, name):
    return json.loads((OUT / sport / "data" / name).read_text())


def _dump(sport, name, obj):
    (OUT / sport / "data" / name).write_text(json.dumps(obj, separators=(",", ":")))


# ---------------------------------------------------------------- team sports (player props)
def _match_events(sport, preds, teams):
    """Map Odds API events to our game ids by date and team-name similarity."""
    tname = {t["team"]: t["name"] for t in teams}
    evs = _get(f"/sports/{SPORT_KEY[sport]}/events", dateFormat="iso") or []
    now = datetime.now(timezone.utc)
    out = {}
    for g in preds:
        hn, an = tname.get(g["home"], ""), tname.get(g["away"], "")
        tip = g.get("tipoff_utc")
        try:
            t0 = datetime.fromisoformat(tip.replace("Z", "+00:00")) if tip else None
        except ValueError:
            t0 = None
        if t0 and (t0 < now - timedelta(hours=4) or t0 > now + timedelta(hours=HOURS_AHEAD[sport] if isinstance(HOURS_AHEAD, dict) else HOURS_AHEAD)):
            continue
        best, bs = None, 0
        for e in evs:
            ct = datetime.fromisoformat(e["commence_time"].replace("Z", "+00:00"))
            if t0 and abs((ct - t0).total_seconds()) > 18 * 3600:
                continue
            s = min(_sim(hn, e["home_team"]), _sim(an, e["away_team"]))
            s2 = min(_sim(hn, e["away_team"]), _sim(an, e["home_team"]))  # neutral-site home/away swaps
            s = max(s, s2)
            if s > bs:
                best, bs = e, s
        if best and bs >= 0.6:
            out[g["game_id"]] = best["id"]
    return out


def _event_props(sport, eid):
    js = _get(f"/sports/{SPORT_KEY[sport]}/events/{eid}/odds", regions="us,us2", oddsFormat="american",
              markets=",".join(MARKETS[sport]), bookmakers=",".join(BOOKS))
    lines = {}  # (player_norm, stat) -> {line, over, under, book}
    if not js:
        return lines
    books = sorted(js.get("bookmakers", []), key=lambda b: BOOKS.index(b["key"]) if b["key"] in BOOKS else 99)
    for b in books:
        for mk in b.get("markets", []):
            stat = MARKETS[sport].get(mk["key"])
            if not stat:
                continue
            by = {}
            for o in mk.get("outcomes", []):
                if o.get("point") is None or not o.get("description"):
                    continue
                d = by.setdefault((o["description"], o["point"]), {})
                d[o["name"].lower()] = o["price"]
            for (pname, pt), d in by.items():
                k = (pname, stat)
                if k in lines or "over" not in d:
                    continue
                lines[k] = {"line": float(pt), "over": d.get("over"), "under": d.get("under"), "book": BOOK_NAME.get(b["key"], b["title"])}
    return lines


def team_sport(sport):
    P = _load(sport, "props.json")
    preds = _load(sport, "predictions.json")
    preds = preds["games"] if isinstance(preds, dict) else preds
    teams = _load(sport, "teams.json")
    disp = {r["stat"]: r["dispersion"] for r in _load(sport, "props_backtest.json")["stats"]}
    gmap = _match_events(sport, preds, teams)
    print(f"[{sport}] matched {len(gmap)} games to book events")
    by_game = {}
    for p in P["players"]:
        by_game.setdefault(p["game_id"], []).append(p)
    n_lines, books_used, unmatched = 0, set(), 0
    for gid, eid in gmap.items():
        lines = _event_props(sport, eid)
        if not lines:
            continue
        players = by_game.get(gid, [])
        names = {norm_name(p["name"]): p for p in players}
        for (pname, stat), ln in lines.items():
            p = names.get(norm_name(pname))
            if p is None:
                cand = difflib.get_close_matches(norm_name(pname), list(names), n=1, cutoff=0.85)
                p = names[cand[0]] if cand else None
            if p is None:
                unmatched += 1
                continue
            mk = p["markets"].get(stat)
            if mk is None:
                continue
            po = props.p_over(mk["proj"], ln["line"], disp.get(stat, 20))
            o, u = ln["over"], ln["under"]
            book = None
            if u is not None:
                io, iu = _implied(o), _implied(u)
                if 0 < io + iu - 1 < 0.2:
                    book = io / (io + iu)
            mk["line"] = {"line": ln["line"], "over": o, "under": u, "p_over": _r(po), "book_over": _r(book),
                          "edge": _r(100 * (po - book), 1) if book is not None else None, "fair": _fair(po),
                          "anytime": False, "book": ln["book"]}
            mk.pop("ref", None)
            n_lines += 1
            books_used.add(ln["book"])
    P["lines_posted"] = n_lines
    P["lines_source"] = ", ".join(sorted(books_used)) if books_used else None
    P["lines_unmatched"] = unmatched
    _dump(sport, "props.json", P)
    meta = _load(sport, "meta.json")
    meta["prop_lines_from"] = "The Odds API (" + (P["lines_source"] or "no lines posted yet") + ")"
    _dump(sport, "meta.json", meta)
    print(f"[{sport}] {n_lines} player lines from {P['lines_source']}, {unmatched} unmatched names; credits left {USAGE.get('remaining')}")


# ---------------------------------------------------------------- tennis (match markets)
def tennis():
    P = _load("tennis", "props.json")
    ms = P.get("markets", [])
    teams = {k: v["name"] for k, v in _load("tennis", "meta.json")["teams"].items()}
    sports = [s for s in (_get("/sports") or []) if s.get("group") == "Tennis" and s.get("active")]
    evs = []
    for s in sports:
        js = _get(f"/sports/{s['key']}/odds", regions="us,us2", oddsFormat="american", markets="h2h,spreads,totals",
                  bookmakers=",".join(BOOKS)) or []
        evs += js
    print(f"[tennis] {len(sports)} active tennis sports, {len(evs)} priced matches")
    n = 0
    for m in ms:
        n1, n2 = teams.get(m["p1"], m["p1"]), teams.get(m["p2"], m["p2"])
        best, bs, flip = None, 0, False
        for e in evs:
            a = min(_sim(n1, e["home_team"]), _sim(n2, e["away_team"]))
            b = min(_sim(n1, e["away_team"]), _sim(n2, e["home_team"]))
            if max(a, b) > bs:
                best, bs, flip = e, max(a, b), b > a
        if not best or bs < 0.75:
            continue
        p1n = best["away_team"] if flip else best["home_team"]
        bk = sorted(best.get("bookmakers", []), key=lambda b: BOOKS.index(b["key"]) if b["key"] in BOOKS else 99)
        out = {}
        for b in bk:
            for mk in b.get("markets", []):
                if mk["key"] in out:
                    continue
                oc = {o["name"]: o for o in mk.get("outcomes", [])}
                bn = BOOK_NAME.get(b["key"], b["title"])
                if mk["key"] == "h2h" and len(oc) == 2:
                    o1 = oc.get(p1n, {}).get("price")
                    o2 = next((o["price"] for k, o in oc.items() if k != p1n), None)
                    if o1 is None or o2 is None:
                        continue
                    i1, i2 = _implied(o1), _implied(o2)
                    nv = i1 / (i1 + i2)
                    out["h2h"] = {"p1": o1, "p2": o2, "book_p1": _r(nv), "edge_p1": _r(100 * (m["p1_win"] - nv), 1), "book": bn}
                elif mk["key"] == "totals" and "Over" in oc and "Under" in oc:
                    ln = float(oc["Over"]["point"])
                    sd = m.get("sd_total") or 4.5
                    po = 1 - norm.cdf(ln, m["total"], sd)
                    io, iu = _implied(oc["Over"]["price"]), _implied(oc["Under"]["price"])
                    nv = io / (io + iu)
                    out["totals"] = {"line": ln, "over": oc["Over"]["price"], "under": oc["Under"]["price"], "p_over": _r(po),
                                     "book_over": _r(nv), "edge": _r(100 * (po - nv), 1), "book": bn}
                elif mk["key"] == "spreads" and p1n in oc:
                    o1 = oc[p1n]
                    o2 = next((o for k, o in oc.items() if k != p1n), None)
                    if o2 is None or o1.get("point") is None:
                        continue
                    ln = float(o1["point"])
                    sd = m.get("sd_margin") or 5.0
                    pc = 1 - norm.cdf(-ln, m["margin"], sd)
                    i1, i2 = _implied(o1["price"]), _implied(o2["price"])
                    nv = i1 / (i1 + i2)
                    out["spreads"] = {"line": ln, "p1": o1["price"], "p2": o2["price"], "p_cover": _r(pc), "book_cover": _r(nv),
                                      "edge": _r(100 * (pc - nv), 1), "book": bn}
        if out:
            m["book"] = out
            n += 1
    P["lines_posted"] = n
    _dump("tennis", "props.json", P)
    print(f"[tennis] book prices on {n} of {len(ms)} matches; credits left {USAGE.get('remaining')}")


if __name__ == "__main__":
    for s in sys.argv[1:] or ["cbb", "cfb", "tennis"]:
        tennis() if s == "tennis" else team_sport(s)
