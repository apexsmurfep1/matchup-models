"""Add real team logos and public betting splits to every matchup page, and append the shared
redesign layer (web/plus.js + web/plus.css). Idempotent; run before theme.py.
    python enhance.py SITE_DIR
Public splits (bets % and money %) come from Action Network's public scoreboard feed."""
import datetime as dt, json, re, sys, unicodedata, urllib.request
from pathlib import Path

SITE = Path(sys.argv[1] if len(sys.argv) > 1 else "site")
WEB = Path(__file__).parent / "web"
UA = {"User-Agent": "Mozilla/5.0 (compatible; matchup-model/1.0)"}
AN = "https://api.actionnetwork.com/web/v2/scoreboard/{league}?bookIds=15,30,68,69,71,75,79&date={date}&periods=event"
LEAGUES = {"nfl": ["nfl"], "nba": ["nba"], "cbb": ["ncaab"], "cfb": ["ncaaf"], "nhl": ["nhl"], "soccer": ["soccer"]}
ESPN_LOGO = "https://a.espncdn.com/i/teamlogos/{lg}/500/{key}.png"
NBA_KEY = {"GSW": "gs", "NYK": "ny", "SAS": "sa", "NOP": "no", "UTA": "utah", "WAS": "wsh"}
NFL_KEY = {"WAS": "wsh", "LA": "lar"}

_cache = {}


def get(url):
    if url not in _cache:
        try:
            with urllib.request.urlopen(urllib.request.Request(url, headers=UA), timeout=25) as r:
                _cache[url] = json.load(r)
        except Exception as e:
            print("  splits fetch failed:", url.split("?")[0], e)
            _cache[url] = {}
    return _cache[url]


def norm(s):
    s = unicodedata.normalize("NFKD", str(s or "")).encode("ascii", "ignore").decode().lower()
    s = s.replace("&", " and ").replace("st.", "state").replace("saint", "st")
    return set(w for w in re.sub(r"[^a-z0-9 ]", " ", s).split() if w not in {"fc", "cf", "the", "of", "afc", "sc", "ac", "de", "u"})


def team_tokens(t):
    toks = set()
    for k in ("name", "city", "nick", "short", "full", "abbr"):
        toks |= norm(t.get(k))
    return toks


def an_tokens(t):
    toks = set()
    for k in ("full_name", "display_name", "short_name", "location", "abbr"):
        toks |= norm(t.get(k))
    return toks


def pick_split(markets, home_id, away_id):
    """bets/money percents for ml, total, spread from the first book that has them."""
    out = {}
    for bk in sorted(markets, key=lambda b: (b != "15", b)):
        ev = (markets[bk] or {}).get("event") or {}
        for typ, sides in (("moneyline", ("away", "home")), ("total", ("over", "under")), ("spread", ("away", "home"))):
            if typ in out:
                continue
            rows = {}
            for o in ev.get(typ) or []:
                bi = o.get("bet_info") or {}
                b, m = (bi.get("tickets") or {}).get("percent"), (bi.get("money") or {}).get("percent")
                if o.get("side") in sides and (b or m):
                    rows[o["side"]] = {"bets": b or 0, "money": m or 0, "line": o.get("value"), "odds": o.get("odds")}
            if len(rows) == 2:
                out[{"moneyline": "ml"}.get(typ, typ)] = rows
    return out


def game_dates(g):
    for k in ("tip_utc", "kickoff_utc", "kickoff"):
        v = g.get("odds", {}).get("kickoff") if k == "kickoff" else g.get(k)
        if v and re.match(r"\d{4}-\d\d-\d\dT", str(v)):
            t = dt.datetime.fromisoformat(str(v).replace("Z", "+00:00"))
            et = t - dt.timedelta(hours=5)
            return {et.date(), t.date()}
    if g.get("date"):
        d = dt.date.fromisoformat(g["date"])
        return {d, d + dt.timedelta(days=1)}
    return set()


def add_splits(sport, data):
    leagues = LEAGUES.get(sport)
    if not leagues:
        return 0
    pool, dates = [], set()
    for g in data["games"]:
        dates |= game_dates(g)
    if sport == "nfl" and not dates:
        dates = {dt.date.today()}
    for lg in leagues:
        for d in sorted(dates):
            js = get(AN.format(league=lg, date=d.strftime("%Y%m%d")))
            pool += js.get("games") or []
    seen, n = {}, 0
    for x in pool:
        seen[x["id"]] = x
    pool = list(seen.values())
    for g in data["games"]:
        g.pop("public", None)
        ta, th = team_tokens(g["away"]), team_tokens(g["home"])
        best, score = None, 0
        for x in pool:
            tm = {t["id"]: t for t in x.get("teams", [])}
            a, h = tm.get(x.get("away_team_id")), tm.get(x.get("home_team_id"))
            if not a or not h:
                continue
            s1 = min(len(ta & an_tokens(a)), len(th & an_tokens(h)))
            s2 = min(len(ta & an_tokens(h)), len(th & an_tokens(a)))   # neutral sites can flip home/away
            s = max(s1, s2)
            if s > score:
                best, score, flip = x, s, s2 > s1
        if best and score >= 1:
            sp = pick_split(best.get("markets") or {}, best["home_team_id"], best["away_team_id"])
            if flip:
                for k in ("ml", "spread"):
                    if k in sp:
                        sp[k] = {"away": sp[k]["home"], "home": sp[k]["away"]}
            if sp:
                sp["n_bets"] = best.get("num_bets")
                tm = {t["id"]: t for t in best["teams"]}
                sp["match"] = f'{tm[best["away_team_id"]].get("full_name")} @ {tm[best["home_team_id"]].get("full_name")}'
                g["public"] = sp
                n += 1
    return n


def add_logos(sport, data):
    for g in data["games"]:
        for k in ("away", "home"):
            t = g[k]
            if t.get("logo"):
                continue
            if sport == "nba":
                t["logo"] = ESPN_LOGO.format(lg="nba", key=NBA_KEY.get(t["abbr"], t["abbr"].lower()))
            elif sport == "nfl":
                t["logo"] = ESPN_LOGO.format(lg="nfl", key=NFL_KEY.get(t["abbr"], t["abbr"].lower()))
            elif sport == "cbb" and t.get("id"):
                t["logo"] = ESPN_LOGO.format(lg="ncaa", key=t["id"])


def accu_hours(w):
    """Hourly AccuWeather forecast from kickoff through the 4th quarter (needs ACCUWEATHER_KEY)."""
    import os
    key = os.environ.get("ACCUWEATHER_KEY")
    if not key or not w.get("loc") or not w.get("kick"):
        return None
    url = f"https://dataservice.accuweather.com/forecasts/v1/hourly/72hour/{w['loc']}?details=true"
    try:
        if url not in _cache:
            req = urllib.request.Request(url, headers={"Authorization": f"Bearer {key}", **UA})
            with urllib.request.urlopen(req, timeout=25) as r:
                _cache[url] = json.load(r)
        data = _cache[url]
    except Exception as ex:
        print("  accuweather failed:", w.get("venue"), ex)
        return None
    k = dt.datetime.fromisoformat(w["kick"].replace("Z", "+00:00"))
    start = k.replace(minute=0, second=0, microsecond=0)
    out, tags = [], ["Kickoff", "2nd qtr", "Halftime / 3rd", "4th qtr"]
    for h in data:
        t = dt.datetime.fromtimestamp(h["EpochDateTime"], dt.timezone.utc)
        i = int((t - start).total_seconds() // 3600)
        if 0 <= i < 4:
            et = t.astimezone(dt.timezone(dt.timedelta(hours=-5)))
            out.append({"t": et.strftime("%-I %p ET"), "tag": tags[i], "temp": round(h["Temperature"]["Value"]),
                        "feel": round(h["RealFeelTemperature"]["Value"]), "wind": round(h["Wind"]["Speed"]["Value"]),
                        "dir": h["Wind"]["Direction"].get("Localized", ""), "gust": round(h["WindGust"]["Speed"]["Value"]),
                        "precip": h.get("PrecipitationProbability", 0), "phrase": h.get("IconPhrase", "")})
    return out or None


def add_nfl_extras(data):
    """Weather (ESPN forecast) and home/away splits (nflverse results) for each NFL game."""
    import pandas as pd
    path = Path(__file__).resolve().parent / "nfl-matchup" / "data_real" / "raw" / "games.csv"
    games = data.get("games") or []
    if not games:
        return 0
    season, week = games[0].get("season"), games[0].get("week")
    esp = {"WSH": "WAS", "LAR": "LA"}
    cn = lambda x: esp.get(x, x)
    wx = {}
    try:
        sb = get(f"https://site.api.espn.com/apis/site/v2/sports/football/nfl/scoreboard?dates={season}&seasontype=2&week={week}")
        for e in sb.get("events", []):
            c = e["competitions"][0]
            tm = {x["homeAway"]: esp.get(x["team"]["abbreviation"], x["team"]["abbreviation"]) for x in c["competitors"]}
            w, v = e.get("weather") or {}, c.get("venue") or {}
            href = ((w.get("link") or {}).get("href") or "")
            m = re.search(r"/(\d+(?:_poi)?)\?", href) or re.search(r"/(\d+_poi)", href)
            wx[(tm.get("away"), tm.get("home"))] = {"text": w.get("displayValue"), "temp": w.get("temperature"),
                                                     "indoor": bool(v.get("indoor")), "venue": v.get("fullName"),
                                                     "loc": m.group(1) if m else None, "kick": e.get("date")}
    except Exception as ex:
        print("nfl weather unavailable:", ex)
    ha, cold = {}, None
    if path.exists():
        g = pd.read_csv(path, low_memory=False)
        g = g[(g.game_type == "REG") & g.home_score.notna()]
        hist = g[(g.season >= 2021) & (g.roof.isin(["outdoors", "open"])) & g.temp.notna()]
        tot = hist.home_score + hist.away_score
        cold = {"cold_avg": round(float(tot[hist.temp <= 40].mean()), 1), "cold_n": int((hist.temp <= 40).sum()),
                "warm_avg": round(float(tot[hist.temp > 40].mean()), 1)}
        wh = hist[hist.wind.notna()]
        wt = wh.home_score + wh.away_score
        cold["wind_avg"], cold["wind_n"], cold["calm_avg"] = round(float(wt[wh.wind >= 15].mean()), 1), int((wh.wind >= 15).sum()), round(float(wt[wh.wind < 15].mean()), 1)
        cur = g[g.season == season]
        for side, opp in (("home", "away"), ("away", "home")):
            for t, d in cur.groupby(f"{side}_team"):
                pf, pa = d[f"{side}_score"], d[f"{opp}_score"]
                mov = pf - pa
                cover = (d.result - d.spread_line) * (1 if side == "home" else -1)
                ha.setdefault(t, {})[side] = {"w": int((mov > 0).sum()), "l": int((mov < 0).sum()), "t": int((mov == 0).sum()),
                                              "pf": round(float(pf.mean()), 1), "pa": round(float(pa.mean()), 1),
                                              "ats_w": int((cover > 0).sum()), "ats_l": int((cover < 0).sum())}
    n = 0
    for gm in games:
        a, h = cn(gm["away"]["abbr"]), cn(gm["home"]["abbr"])
        w = wx.get((a, h))
        if w:
            w = dict(w)
            hrs = accu_hours(w) if not w["indoor"] else None
            w.pop("loc", None)
            if hrs:
                w["hours"], w["source"] = hrs, "AccuWeather hourly"
                w["max_wind"], w["max_gust"] = max(h["wind"] for h in hrs), max(h["gust"] for h in hrs)
                w["temp"] = hrs[0]["temp"]; w["text"] = hrs[0]["phrase"]
                if cold and (w["max_gust"] >= 25 or w["max_wind"] >= 15):
                    w["wind_note"] = f"Games with 15+ mph wind since 2021 averaged {cold['wind_avg']} total points ({cold['wind_n']} games) vs {cold['calm_avg']} in calmer games."
            if cold and not w["indoor"] and w.get("temp") is not None and w["temp"] <= 40:
                w["note"] = f"Outdoor games at 40°F or colder since 2021 averaged {cold['cold_avg']} total points ({cold['cold_n']} games) vs {cold['warm_avg']} in warmer games."
            gm["weather"] = w
            n += 1
        if a in ha and h in ha:
            gm["ha"] = {"away": ha[a], "home": ha[h]}
    return n


def main():
    css, js = (WEB / "plus.css").read_text(), (WEB / "plus.js").read_text()
    block = f'<!--plus--><style id="plus-css">\n{css}</style><script id="plus-js">\n{js}</script><!--/plus-->'
    for sport in ("nfl", "nba", "cbb", "cfb", "nhl", "soccer", "tennis"):
        p = SITE / sport / "index.html"
        if not p.exists():
            continue
        s = p.read_text(encoding="utf-8")
        s = re.sub(r"<!--plus-->.*?<!--/plus-->", "", s, flags=re.S)
        i = s.index("const DATA = ") + len("const DATA = ")
        j = s.index(";\n", i)
        data = json.loads(s[i:j])
        add_logos(sport, data)
        n = add_splits(sport, data)
        if sport == "cfb":
            try:
                import cfb_players
                data["unit_players"] = cfb_players.build(data, int(str(data["games"][0].get("date", "2026"))[:4]) if data["games"] else 2026)
                print(f"cfb unit players for {len(data['unit_players'])} teams")
            except Exception as ex:
                print("cfb unit players failed:", ex)
        if sport in ("nba", "cbb", "cfb"):
            try:
                import deep_more
                root = Path(__file__).resolve().parent
                if sport == "cfb":
                    data["deep"] = deep_more.build_cfb(data, root)
                else:
                    rel = "nba/model/data/props.json" if sport == "nba" else "cbb/holic/data/props.json"
                    pp = next((c for c in (SITE / rel, root / "static" / rel) if c.exists()), None)
                    data["deep"] = deep_more.build_bb(data, sport, pp)
                print(f"{sport} deep analysis on {len(data['deep'])} games")
            except Exception as ex:
                import traceback; traceback.print_exc()
                print(f"{sport} deep analysis failed:", ex)
        if sport == "nfl":
            try:
                import nfl_details
                pbp = Path(__file__).resolve().parent / "nfl-matchup" / "data_real" / "raw" / f"play_by_play_{data['games'][0]['season']}.csv.gz"
                if pbp.exists():
                    data["details"] = nfl_details.build(pbp, data["games"][0]["season"])
                    print(f"nfl details: {len(data['details']['stats'])} stats for {data['details']['n_teams']} teams")
            except Exception as ex:
                print("nfl details failed:", ex)
            try:
                import nfl_playbook
                raw = Path(__file__).resolve().parent / "nfl-matchup" / "data_real" / "raw"
                gids = [g["game_id"] for g in data["games"]]
                data["playbook"] = nfl_playbook.build(raw, raw / "games.csv", data["games"][0]["season"], gids)
                print(f"nfl playbook: {len(data['playbook']['teams'])} teams, referees assigned on {len(data['playbook']['assigned'])} games")
            except Exception as ex:
                print("nfl playbook failed:", ex)
            try:
                print(f"nfl weather on {add_nfl_extras(data)} games, AccuWeather hourly on {sum(1 for g in data['games'] if (g.get('weather') or {}).get('hours'))}")
            except Exception as ex:
                print("nfl extras failed:", ex)
            try:
                import nfl_deep
                raw = Path(__file__).resolve().parent / "nfl-matchup" / "data_real" / "raw"
                pp = SITE / "nfl" / "props" / "data" / "props.json"
                data["deep"] = nfl_deep.build(data, raw / f"play_by_play_{data['games'][0]['season']}.csv.gz", pp)
                print(f"nfl deep analysis on {len(data['deep'])} games")
            except Exception as ex:
                import traceback; traceback.print_exc()
                print("nfl deep analysis failed:", ex)
        data.setdefault("meta", {})["public_fetched"] = dt.datetime.now(dt.timezone.utc).isoformat(timespec="minutes")
        s = s[:i] + json.dumps(data).replace("</", "<\\/") + s[j:]
        k = s.lower().rfind("</body>")
        s = s[:k] + block + s[k:] if k >= 0 else s + block
        p.write_text(s, encoding="utf-8")
        print(f"enhanced {p}: public splits on {n}/{len(data['games'])} games")
    add_focus()


def add_focus():
    """Today's Focus card on the Games tab of every holic / NBAholic page."""
    js = (WEB / "focus.js").read_text()
    block = f'<!--focus--><script id="focus-js">\n{js}</script><!--/focus-->'
    for rel in ("nba/model", "cbb/holic", "cfb/holic", "nhl/holic", "soccer/holic", "tennis/holic"):
        p = SITE / rel / "index.html"
        if not p.exists():
            continue
        s = re.sub(r"<!--focus-->.*?<!--/focus-->", "", p.read_text(encoding="utf-8"), flags=re.S)
        k = s.lower().rfind("</body>")
        p.write_text(s[:k] + block + s[k:] if k >= 0 else s + block, encoding="utf-8")
        print("focus card added to", p)


if __name__ == "__main__":
    main()
