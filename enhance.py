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
