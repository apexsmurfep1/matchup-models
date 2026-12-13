"""NFL player props for the unified Props page.

Lines: DraftKings (via ESPN's odds feed) and FanDuel (its public sportsbook API).
Model: each player's recent + season per-game average, adjusted for what the opponent allows to that position group,
turned into P(over) with a normal (yardage / volume) or Poisson (touchdowns, interceptions, sacks) distribution.
Walk-forward backtest over this season's weeks gives calibration bins that props.py uses to recalibrate.

    python nfl_props.py SITE_DIR      -> SITE_DIR/nfl/props/data/{props,props_backtest,meta}.json
"""
from __future__ import annotations

import datetime as dt
import json
import math
import re
import sys
import unicodedata
import urllib.request
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import numpy as np
import pandas as pd

HERE = Path(__file__).resolve().parent
RAW = HERE / "nfl-matchup" / "data_real" / "raw"
UA = {"User-Agent": "Mozilla/5.0 (matchup-models)"}
FD_AK = "FhMFpcPWXMeyZxOx"   # FanDuel's public web app key (sent by its own site)

# key: (label, column(s) in nflverse weekly stats, distribution, position groups, default cv)
STATS = {
    "pass_yds": ("Passing yards", ["passing_yards"], "n", ["QB"], .30),
    "pass_att": ("Pass attempts", ["attempts"], "n", ["QB"], .22),
    "pass_cmp": ("Completions", ["completions"], "n", ["QB"], .25),
    "pass_td": ("Passing TDs", ["passing_tds"], "p", ["QB"], 0),
    "int": ("Interceptions", ["passing_interceptions"], "p", ["QB"], 0),
    "pass_rush": ("Pass + rush yards", ["passing_yards", "rushing_yards"], "n", ["QB"], .28),
    "rush_yds": ("Rushing yards", ["rushing_yards"], "n", ["QB", "RB", "WR"], .55),
    "carries": ("Carries", ["carries"], "n", ["QB", "RB"], .40),
    "rec": ("Receptions", ["receptions"], "p", ["RB", "WR", "TE"], 0),
    "rec_yds": ("Receiving yards", ["receiving_yards"], "n", ["RB", "WR", "TE"], .60),
    "rush_rec": ("Rush + rec yards", ["rushing_yards", "receiving_yards"], "n", ["RB", "WR", "TE", "QB"], .50),
    "tackles": ("Tackles + assists", ["def_tackles_solo", "def_tackle_assists"], "n", ["DL", "LB", "DB"], .45),
    "sacks": ("Sacks", ["def_sacks"], "p", ["DL", "LB", "DB"], 0),
    "anytime_td": ("Anytime TD", ["rushing_tds", "receiving_tds"], "p", ["QB", "RB", "WR", "TE"], 0),
}
DK_TYPES = {
    "Total Passing Yards (incl. overtime)": "pass_yds", "Total Pass Completions (incl. overtime)": "pass_cmp",
    "Total Passing Attempts (incl. overtime)": "pass_att", "Total Passing Touchdowns (incl. overtime)": "pass_td",
    "Total Passing Interceptions (incl. overtime)": "int", "Total Rushing Yards (incl. overtime)": "rush_yds",
    "Total Carries (incl. overtime)": "carries", "Total Receptions (incl. overtime)": "rec",
    "Total Receiving Yards (incl. overtime)": "rec_yds", "Total Rushing Plus Receiving Yards (incl. overtime)": "rush_rec",
    "Total Passing Plus Rushing Yards (incl. overtime)": "pass_rush", "Total Tackles Plus Assists (incl. overtime)": "tackles",
    "Total Sacks (incl. overtime)": "sacks",
}
FD_TYPES = [(r"PLAYER_X_PASSING_YARDS", "pass_yds"), (r"PLAYER_X_PASSING_TOUCHDOWNS", "pass_td"),
            (r"PLAYER_X_PASSING_ATTEMPTS", "pass_att"), (r"PLAYER_X_PASSING_COMPLETIONS|PLAYER_X_COMPLETIONS", "pass_cmp"),
            (r"PLAYER_X_RUSHING_\+_RECEIVING_YARDS", "rush_rec"), (r"PLAYER_X_RUSHING_YARDS", "rush_yds"),
            (r"PLAYER_X_RUSHING_ATTEMPTS|PLAYER_X_CARRIES", "carries"), (r"PLAYER_X_RECEPTIONS", "rec"),
            (r"PLAYER_X_RECEIVING_YARDS", "rec_yds"), (r"PLAYER_X_INTERCEPTIONS|PLAYER_X_PASSING_INTERCEPTIONS", "int"),
            (r"PLAYER_X_TACKLES", "tackles"), (r"PLAYER_X_SACKS", "sacks")]
FD_TABS = ["passing-props", "rushing-props", "receiving-props", "defensive-props", "td-scorer-props"]


def get(url, headers=None):
    with urllib.request.urlopen(urllib.request.Request(url, headers={**UA, **(headers or {})}), timeout=30) as r:
        return json.load(r)


def norm(s):
    s = unicodedata.normalize("NFKD", str(s)).encode("ascii", "ignore").decode().lower()
    s = re.sub(r"\b(jr|sr|ii|iii|iv|v)\b\.?", "", s)
    return re.sub(r"[^a-z]", "", s)


def am(x):
    try:
        return int(str(x).replace("+", ""))
    except Exception:
        return None


# ---------------- lines ----------------
def dk_lines(event_ids):
    """{(norm name, stat): {line, over, under}} from ESPN's DraftKings prop feed; anytime TD as a one-sided price."""
    items = []

    def pages(eid):
        out, page = [], 1
        while True:
            try:
                js = get(f"https://sports.core.api.espn.com/v2/sports/football/leagues/nfl/events/{eid}/competitions/{eid}/odds/100/propBets?limit=1000&page={page}")
            except Exception:
                break
            out += js.get("items", [])
            if page >= js.get("pageCount", 1):
                break
            page += 1
        return out
    with ThreadPoolExecutor(8) as ex:
        for its in ex.map(pages, event_ids):
            items += its
    refs = {(it.get("athlete") or {}).get("$ref") for it in items if (it.get("athlete") or {}).get("$ref")}

    def name(ref):
        try:
            return ref, get(ref.replace("http://", "https://")).get("displayName")
        except Exception:
            return ref, None
    with ThreadPoolExecutor(16) as ex:
        names = dict(ex.map(name, refs))
    out, seen = {}, set()
    for it in items:
        t = (it.get("type") or {}).get("name")
        nm = names.get((it.get("athlete") or {}).get("$ref"))
        if not nm:
            continue
        price = am(((it.get("odds") or {}).get("american") or {}).get("value"))
        if t == "Anytime Touchdown Scorer":
            if price is not None:
                out[(norm(nm), "anytime_td")] = {"line": 0.5, "over": price, "under": None, "name": nm}
            continue
        st = DK_TYPES.get(t)
        line = ((it.get("current") or {}).get("target") or {}).get("value")
        if not st or line is None:
            continue
        if price is None:          # ESPN's NFL feed often carries DraftKings' line without its price
            out.setdefault((norm(nm), st), {"line": float(line), "name": nm, "over": None, "under": None})
            continue
        k = (norm(nm), st)
        rec = out.setdefault(k, {"line": float(line), "name": nm})
        if rec["line"] != float(line):
            continue
        if (k, "o") not in seen:
            seen.add((k, "o")); rec["over"] = price
        else:
            rec["under"] = price
    return out


def fd_lines(matchups):
    """FanDuel main O/U lines (not alternates) for this week's games. matchups: set of 'Away @ Home' names."""
    out = {}
    try:
        page = get(f"https://sbapi.nj.sportsbook.fanduel.com/api/content-managed-page?page=CUSTOM&customPageId=nfl&_ak={FD_AK}&timezone=America/New_York")
        evs = [k for k, e in page["attachments"]["events"].items() if " @ " in e["name"] and e["name"] in matchups]
    except Exception as e:
        print("fanduel events failed:", e)
        return out

    def one(args):
        eid, tab = args
        try:
            return get(f"https://sbapi.nj.sportsbook.fanduel.com/api/event-page?_ak={FD_AK}&eventId={eid}&tab={tab}")["attachments"]["markets"].values()
        except Exception:
            return []
    with ThreadPoolExecutor(8) as ex:
        for mk in ex.map(one, [(e, t) for e in evs for t in FD_TABS]):
            for m in mk:
                mt = m.get("marketType", "")
                if "ALT" in mt or "1ST" in mt or "QUARTER" in mt or "HALF" in mt:
                    continue
                if mt == "ANY_TIME_TOUCHDOWN_SCORER":
                    for r in m.get("runners", []):
                        p = am(((r.get("winRunnerOdds") or {}).get("americanDisplayOdds") or {}).get("americanOdds"))
                        if p is not None:
                            out[(norm(r["runnerName"]), "anytime_td")] = {"line": 0.5, "over": p, "under": None, "name": r["runnerName"]}
                    continue
                st = next((s for pat, s in FD_TYPES if re.match(pat, mt)), None)
                if not st:
                    continue
                rs = m.get("runners", [])
                if len(rs) != 2:
                    continue
                o = next((r for r in rs if r["runnerName"].endswith(" Over")), None)
                u = next((r for r in rs if r["runnerName"].endswith(" Under")), None)
                if not o or not u or o.get("handicap") is None:
                    continue
                nm = o["runnerName"][:-5]
                price = lambda r: am(((r.get("winRunnerOdds") or {}).get("americanDisplayOdds") or {}).get("americanOdds"))
                out[(norm(nm), st)] = {"line": float(o["handicap"]), "over": price(o), "under": price(u), "name": nm}
    return out


# ---------------- model ----------------
def value(df, cols):
    return df[cols].fillna(0).sum(axis=1)


def p_over(dist, mu, sd, line):
    if dist == "p":
        lam = max(mu, 0.01)
        k = int(math.floor(line))
        cdf = sum(math.exp(-lam) * lam ** i / math.factorial(i) for i in range(k + 1))
        return 1 - cdf
    sd = max(sd, 1e-6)
    return 1 - 0.5 * (1 + math.erf((line - mu) / (sd * math.sqrt(2))))


def opp_factors(w, upto_week):
    """What each defense allows per game to each position group, relative to league average, shrunk 50% to 1."""
    d = w[w.week < upto_week]
    f = {}
    for st, (_, cols, _, groups, _) in STATS.items():
        x = d.assign(v=value(d, cols))
        g = x.groupby(["opponent_team", "position_group", "game_id"]).v.sum().reset_index()
        per = g.groupby(["opponent_team", "position_group"]).v.mean()
        lg = g.groupby("position_group").v.mean()
        for (opp, pg), v in per.items():
            if lg.get(pg, 0) > 0:
                f[(st, opp, pg)] = float(np.clip(1 + 0.5 * (v / lg[pg] - 1), 0.8, 1.2))
    return f


def project(hist, st, opp, pg, fac):
    """hist: this player's per-game values (oldest first)."""
    _, _, dist, _, cv = STATS[st]
    n = len(hist)
    season = float(np.mean(hist))
    l4 = float(np.mean(hist[-4:]))
    mu = (0.4 * l4 + 0.6 * season) * fac.get((st, opp, pg), 1.0)
    if dist == "n":
        s = float(np.std(hist, ddof=1)) if n > 2 else cv * mu
        k = 4
        sd = math.sqrt((n * s ** 2 + k * (cv * max(mu, 1)) ** 2) / (n + k))
    else:
        sd = None
    return mu, sd, season


def backtest(w, last_week):
    res = {}
    for st, (label, cols, dist, groups, _) in STATS.items():
        rows = []
        for wk in range(4, last_week + 1):
            fac = opp_factors(w, wk)
            prev = w[w.week < wk]
            cur = w[w.week == wk]
            pv = prev.assign(v=value(prev, cols)).sort_values("week").groupby("player_id").v.apply(list)
            for r in cur[cur.position_group.isin(groups)].itertuples():
                h = pv.get(r.player_id)
                if h is None or len(h) < 3 or np.mean(h) <= (0.05 if dist == "p" else 1):
                    continue
                mu, sd, season = project(h, st, r.opponent_team, r.position_group, fac)
                actual = float(sum(getattr(r, c) if not pd.isna(getattr(r, c)) else 0 for c in cols))
                # several proxy lines around the season average so calibration covers the tails too
                lines = [0.5] if st == "anytime_td" else sorted({math.floor(season * m) + 0.5 for m in (0.6, 0.8, 1.0, 1.25, 1.5)})
                for line in lines:
                    rows.append((mu, season, actual, p_over(dist, mu, sd, line), actual > line, line == lines[len(lines) // 2]))
        if not rows:
            continue
        a = np.array(rows, dtype=float)
        bins = []
        edges = np.linspace(0, 1, 11)
        for lo, hi in zip(edges[:-1], edges[1:]):
            m = (a[:, 3] >= lo) & (a[:, 3] < hi)
            if m.sum() >= 30:
                bins.append({"predicted": round(float(a[m, 3].mean()), 3), "actual": round(float(a[m, 4].mean()), 3), "n": int(m.sum())})
        base_p = a[:, 4].mean()
        c = a[a[:, 5] == 1]
        res[st] = {"stat": st, "label": label, "n": len(c), "mae": float(np.abs(c[:, 0] - c[:, 2]).mean()),
                   "mae_season": float(np.abs(c[:, 1] - c[:, 2]).mean()),
                   "brier": float(((a[:, 3] - a[:, 4]) ** 2).mean()), "brier_season": float(((base_p - a[:, 4]) ** 2).mean()),
                   "calibration": bins}
    return list(res.values())


def build(site, season=2026):
    w = pd.read_csv(RAW / f"stats_player_week_{season}.csv", low_memory=False)
    w = w[w.season_type == "REG"]
    games = pd.read_csv(RAW / "games.csv", low_memory=False)
    g = games[(games.season == season) & (games.game_type == "REG")]
    left = g[g.home_score.isna()]
    if left.empty:
        print("nfl props: season over"); return
    week = int(left.week.min())
    slate = g[g.week == week]
    last_done = int(w.week.max())
    fac = opp_factors(w, week)
    inj = pd.read_csv(RAW / f"injuries_{season}.csv", low_memory=False) if (RAW / f"injuries_{season}.csv").exists() else pd.DataFrame()
    out_ids = set()
    if len(inj):
        ij = inj[(inj.week == week) & (inj.report_status.isin(["Out", "Doubtful"]))]
        out_ids = set(ij.gsis_id.dropna())
    # ESPN event ids + full team names for line feeds
    sb = get(f"https://site.api.espn.com/apis/site/v2/sports/football/nfl/scoreboard?dates={season}&seasontype=2&week={week}")
    eids, names, kick = [], set(), {}
    esp = {"WSH": "WAS", "LAR": "LA"}
    for e in sb.get("events", []):
        c = e["competitions"][0]
        if c.get("status", {}).get("type", {}).get("completed"):
            continue
        eids.append(e["id"])
        t = {x["homeAway"]: x["team"] for x in c["competitors"]}
        names.add(f"{t['away']['displayName']} @ {t['home']['displayName']}")
        kick[(esp.get(t["away"]["abbreviation"], t["away"]["abbreviation"]), esp.get(t["home"]["abbreviation"], t["home"]["abbreviation"]))] = e["date"]
    books = {"DraftKings": dk_lines(eids), "FanDuel": fd_lines(names)}
    print("nfl props lines:", {b: (len(v), sum(1 for x in v.values() if x.get("over") is not None)) for b, v in books.items()})
    # players on this week's teams
    teams = {}
    for r in slate.itertuples():
        if (r.away_team, r.home_team) not in kick:
            continue
        date = dt.datetime.fromisoformat(kick[(r.away_team, r.home_team)].replace("Z", "+00:00")).astimezone(
            dt.timezone(dt.timedelta(hours=-8))).date().isoformat()
        teams[r.away_team] = (r.home_team, False, date)
        teams[r.home_team] = (r.away_team, True, date)
    w = w.sort_values("week")
    players = []
    for pid, d in w[w.team.isin(list(teams))].groupby("player_id"):
        last = d.iloc[-1]
        if last.team not in teams or pid in out_ids:
            continue
        # must have played in one of the team's last two games
        tw = sorted(w[w.team == last.team].week.unique())[-2:]
        if last.week not in tw:
            continue
        opp, home, date = teams[last.team]
        key = norm(last.player_display_name)
        mk = {}
        for st, (label, cols, dist, groups, _) in STATS.items():
            if last.position_group not in groups:
                continue
            h = value(d, cols).tolist()
            if len(h) < 3:
                continue
            mu, sd, season_avg = project(h, st, opp, last.position_group, fac)
            dk = books["DraftKings"].get((key, st))
            for book, L in books.items():
                ln = L.get((key, st))
                if not ln or ln.get("over") is None:
                    continue
                ratio = ln["line"] / max(mu, 0.1) if st != "anytime_td" else 1
                mk[f"{st}@{book}"] = {"proj": round(mu, 1), "flag": bool(ratio > 1.6 or ratio < 0.6), "season": round(season_avg, 1), "l10": round(float(np.mean(h[-10:])), 1),
                                      "last10": [round(x, 1) for x in h[-10:]],
                                      "dvp": round(fac.get((st, opp, last.position_group), 1.0), 3),
                                      "alt": ({"book": "DraftKings", "line": dk["line"], "over": dk.get("over"), "under": dk.get("under")} if dk and book != "DraftKings" else None),
                                      "line": {"line": ln["line"], "over": ln["over"], "under": ln.get("under"), "book": book,
                                               "p_over": round(p_over(dist, mu, sd, ln["line"]), 4)}}
        if mk:
            players.append({"name": last.player_display_name, "team": last.team, "opp": opp, "home": home, "date": date,
                            "pos": last.position, "gp": int(len(d)), "markets": mk})
    stats = {f"{st}@{b}": v[0] for st, v in STATS.items() for b in books}
    bt = backtest(w, last_done)
    bt_all = bt
    od = Path(site) / "nfl" / "props" / "data"
    od.mkdir(parents=True, exist_ok=True)
    (od / "props.json").write_text(json.dumps({"players": players, "stats": stats, "updated_utc": dt.datetime.now(dt.timezone.utc).isoformat(timespec="minutes")}))
    (od / "props_backtest.json").write_text(json.dumps({"stats": bt_all}))
    (od / "meta.json").write_text(json.dumps({"updated_utc": dt.datetime.now(dt.timezone.utc).isoformat(timespec="minutes"), "week": week}))
    print(f"nfl props: week {week}, {len(players)} players, {sum(len(p['markets']) for p in players)} lined props; backtest {len(bt)} stats")


if __name__ == "__main__":
    build(sys.argv[1] if len(sys.argv) > 1 else "site")
