"""Build the combined site's hub page (site/index.html) from each sport page's embedded data."""
import json, sys, datetime as dt
from pathlib import Path
SITE = Path(sys.argv[1] if len(sys.argv) > 1 else "site")

def embedded(p):
    s = (SITE / p).read_text(encoding="utf-8"); i = s.find("const DATA = "); j = s.find("\n", i)
    return json.loads(s[i + 13:j].rstrip(";").replace("<\\/", "</"))

def gl(v):
    if not v: return None
    g = v.get("game_level", v)
    acc = g.get("accuracy") or g.get("acc") or g.get("straight_up")
    return {"games": g.get("games") or g.get("n"), "acc": acc, "brier": g.get("brier")}

cards = []
SPEC = [
  ("nfl", "NFL", [("nfl/index.html", "Matchup model", "Results-based power rating → season sims → swing, every game this week"),
                  ("nfl/holic/index.html", "Classic", "Core Match v4 card, PPR + v4 rankings, Matchup Center props")]),
  ("nba", "NBA", [("nba/index.html", "Matchup model", "Results-based rating, Play-In + bracket sims, rotation & injuries"),
                  ("nba/model/index.html", "Classic", "Game & props model: ML ensemble, market edges, player props, backtest")]),
  ("cbb", "Men's College Basketball", [("cbb/index.html", "Matchup model", "Results-based D-I rating, conference tournaments, bracketology"),
                                        ("cbb/holic/index.html", "Classic", "NBAholic method: ridge + boosting game model, player projections, backtest"),
                                        ("cbb/archive/index.html", "Archive", "Every finished game: DraftKings line, model line and pick, graded")]),
  ("cfb", "College Football", [("cfb/index.html", "Matchup model", "Results-based FBS rating, 12-team CFP sims, bowls"),
                               ("cfb/holic/index.html", "Classic", "NBAholic method: game model vs the spread, player yardage projections")]),
  ("nhl", "NHL", [("nhl/index.html", "Matchup model", "Results-based rating in goals, OT/SO, wild cards, Cup sims"),
                  ("nhl/holic/index.html", "Classic", "NBAholic method: game model, injuries, player props vs DraftKings")]),
  ("soccer", "Soccer", [("soccer/index.html", "Matchup model", "Top 5 European leagues: 3-way prices, title/top-4/relegation sims"),
                        ("soccer/holic/index.html", "Classic", "NBAholic method: 3-way game model, player shots / goals vs DraftKings")]),
  ("tennis", "Tennis", [("tennis/index.html", "Matchup model", "ATP + WTA game-margin ratings, match prices, tournament sims"),
                        ("tennis/holic/index.html", "Classic", "NBAholic method: match model, set-score / total-games / handicap prices")]),
]
for key, label, pages in SPEC:
    first = pages[0][0]
    info = {"games": None, "when": None, "val": None}
    try:
        d = embedded(first); m = d["meta"]
        info["games"] = len(d["games"])
        info["when"] = m.get("generated") or m.get("date")
        info["slate"] = (f"Week {m['week']}" if m.get("week") else m.get("date"))
        info["val"] = gl(m.get("validation"))
    except Exception as e:
        print("no data for", key, e)
    cards.append({"key": key, "label": label, "pages": [{"path": p, "name": n, "desc": ds} for p, n, ds in pages], **info})
hub = {"sports": cards, "built": dt.datetime.now(dt.timezone.utc).isoformat(timespec="minutes")}

# ---- cross-sport board (holic / NBAholic predictions vs the book) and backtest accuracy
SHORT = {"nfl": "NFL", "nba": "NBA", "cbb": "CBB", "cfb": "CFB", "nhl": "NHL", "soccer": "Soccer", "tennis": "Tennis"}
def _load(p):
    try: return json.loads((SITE / p).read_text(encoding="utf-8"))
    except Exception: return None

def board_and_acc():
    srcs = [("nba", "nba/model/data", "nba-2"), ("cbb", "cbb/holic/data", "cbb-2"), ("cfb", "cfb/holic/data", "cfb-2"),
            ("nhl", "nhl/holic/data", "nhl-2"), ("soccer", "soccer/holic/data", "soccer-2"), ("tennis", "tennis/holic/data", "tennis-2")]
    today = dt.date.today().isoformat()
    board, acc = [], []
    for key, d, link in srcs:
        bt = _load(f"{d}/backtest.json")
        if bt and bt.get("overall"):
            o = bt["overall"]; n = e = 0
            for r in bt.get("per_season", []):
                eb = r.get("elo_baseline") or {}
                if eb.get("win_accuracy") is not None:
                    k = eb.get("games") or r.get("ensemble", {}).get("games") or 1
                    n += k; e += eb["win_accuracy"] * k
            spark = [round(r.get("ensemble", {}).get("win_accuracy"), 4) for r in bt.get("per_season", []) if r.get("ensemble", {}).get("win_accuracy") is not None]
            acc.append({"key": key, "label": SHORT[key], "acc": o.get("win_accuracy"), "elo": (e / n) if n else None, "spark": spark,
                        "games": o.get("games"), "brier": o.get("brier"), "three_way": key == "soccer", "link": link})
        pr = _load(f"{d}/predictions.json"); meta = _load(f"{d}/meta.json") or {}
        if not pr: continue
        games = pr["games"] if isinstance(pr, dict) else pr
        tm = meta.get("teams", {})
        dates = sorted({g["date"] for g in games if g.get("date", "") >= today})[:2]
        rows = []
        for g in games:
            mk = g.get("market") or {}
            if g.get("date") not in dates or not mk: continue
            ab = lambda t: (tm.get(t) or {}).get("abbr", t)
            col = lambda t: (tm.get(t) or {}).get("color")
            base = {"sport": key, "label": SHORT[key], "link": link, "date": g["date"], "tip": g.get("tipoff_utc"),
                    "home": ab(g["home"]), "away": ab(g["away"]), "hc": col(g["home"]), "ac": col(g["away"])}
            if key in ("nba", "cbb", "cfb") and mk.get("home_spread") is not None and g.get("pred_margin") is not None:
                fair, book = -g["pred_margin"], mk["home_spread"]
                diff = fair - book
                home_side = diff < 0
                side = f'{base["home"] if home_side else base["away"]} {book if home_side else -book:+g}'
                rows.append({**base, "kind": "spread", "book": book, "model": round(fair, 1), "edge": round(abs(diff), 1), "side": side})
            elif key in ("nhl", "soccer") and mk.get("ml_side") and mk.get("ml_edge") is not None:
                sd = mk["ml_side"]; bp = mk.get(f"{sd}_prob")
                if bp is None: continue
                team = base["home"] if sd == "home" else base["away"] if sd == "away" else "Draw"
                price = mk.get(f"{sd}_ml")
                rows.append({**base, "kind": "prob", "book": round(bp, 3), "model": round(bp + mk["ml_edge"], 3),
                             "edge": round(100 * mk["ml_edge"], 1), "side": f"{team} {price:+d}" if isinstance(price, int) else team})
        rows.sort(key=lambda r: -r["edge"])
        board += rows[:8]
    return board, acc

hub["board"], hub["acc"] = board_and_acc()
try: hub["logos"] = json.loads((Path(__file__).parent / "web" / "league_logos.json").read_text())
except Exception: hub["logos"] = {}
tpl = (Path(__file__).parent / "web" / "hub.html").read_text(encoding="utf-8")
(SITE / "index.html").write_text(tpl.replace("/*__HUB__*/null", json.dumps(hub)), encoding="utf-8")
print("hub:", [(c["key"], c["games"]) for c in cards])
