"""
Sportsbook lines.

Providers return a dict per game_id:
    {"book": str, "spread_home": float, "total": float, "ml_home": int, "ml_away": int,
     "updated": iso-str, "source": "live" | "nflverse" | "demo"}

* TheOddsAPI   - live lines (https://the-odds-api.com, needs env ODDS_API_KEY).
                 Bookmaker key e.g. "fanduel", "draftkings". One call = 3 credits;
                 responses are cached (data_dir/odds_cache.json) for --odds-max-age
                 minutes. Missing markets are filled from nflverse; games the book
                 hasn't posted fall back to nflverse, then to "no line".
* nflverse     - the spread_line / total_line / moneyline columns of games.csv
                 (consensus closing-ish lines; nflverse spread_line is from the
                 HOME team's perspective with positive = home favoured).
* demo         - synthetic lines near the model number, for offline demos only.
"""
from __future__ import annotations

import datetime as dt
import json
import os
from pathlib import Path
import urllib.error
import urllib.parse
import urllib.request
import zlib

import numpy as np
import pandas as pd

from .league import TEAM_NAMES

ODDS_API_TEAM = {  # The Odds API full names -> our abbreviations
    "Arizona Cardinals": "ARI", "Atlanta Falcons": "ATL", "Baltimore Ravens": "BAL",
    "Buffalo Bills": "BUF", "Carolina Panthers": "CAR", "Chicago Bears": "CHI",
    "Cincinnati Bengals": "CIN", "Cleveland Browns": "CLE", "Dallas Cowboys": "DAL",
    "Denver Broncos": "DEN", "Detroit Lions": "DET", "Green Bay Packers": "GB",
    "Houston Texans": "HOU", "Indianapolis Colts": "IND", "Jacksonville Jaguars": "JAX",
    "Kansas City Chiefs": "KC", "Las Vegas Raiders": "LV", "Los Angeles Chargers": "LAC",
    "Los Angeles Rams": "LAR", "Miami Dolphins": "MIA", "Minnesota Vikings": "MIN",
    "New England Patriots": "NE", "New Orleans Saints": "NO", "New York Giants": "NYG",
    "New York Jets": "NYJ", "Philadelphia Eagles": "PHI", "Pittsburgh Steelers": "PIT",
    "San Francisco 49ers": "SF", "Seattle Seahawks": "SEA", "Tampa Bay Buccaneers": "TB",
    "Tennessee Titans": "TEN", "Washington Commanders": "WAS",
}


def american_to_prob(ml: float) -> float:
    return 100 / (ml + 100) if ml > 0 else -ml / (-ml + 100)


def prob_to_american(p: float) -> int:
    p = min(max(p, 0.01), 0.99)
    v = -100 * p / (1 - p) if p >= 0.5 else 100 * (1 - p) / p
    return int(round(v / 5) * 5)


def no_vig(ml_home: float, ml_away: float) -> tuple[float, float]:
    ph, pa = american_to_prob(ml_home), american_to_prob(ml_away)
    return ph / (ph + pa), pa / (ph + pa)


ODDS_API_URL = "https://api.the-odds-api.com/v4/sports/americanfootball_nfl/odds/"
MARKETS = "h2h,spreads,totals"   # each market costs 1 request credit per region/bookmaker group


class OddsAPIError(RuntimeError):
    pass


def fetch_odds_api(bookmaker: str = "fanduel", api_key: str | None = None, timeout: int = 20) -> tuple[list, dict]:
    """One call to The Odds API v4 (3 credits: 3 markets x 1 bookmaker).

    Returns (events, quota) where quota = {"remaining", "used", "last"} from the
    response headers. The key is read from ODDS_API_KEY and is never printed or
    written to disk (error messages deliberately omit the request URL).
    """
    key = api_key or os.environ.get("ODDS_API_KEY")
    if not key:
        raise OddsAPIError("ODDS_API_KEY is not set. Get a key at https://the-odds-api.com and set it "
                           "as an environment variable (README > Live odds).")
    qs = urllib.parse.urlencode({"apiKey": key, "bookmakers": bookmaker, "markets": MARKETS,
                                 "oddsFormat": "american", "dateFormat": "iso"})
    req = urllib.request.Request(f"{ODDS_API_URL}?{qs}", headers={"User-Agent": "nfl-matchup-model"})
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            events = json.load(resp)
            hdr = resp.headers
    except urllib.error.HTTPError as e:
        detail = ""
        try:
            detail = json.load(e).get("message", "")
        except Exception:
            pass
        hint = {401: "(key rejected)", 422: "(bad parameter - check the bookmaker key)",
                429: "(quota or rate limit hit)"}.get(e.code, "")
        raise OddsAPIError(f"The Odds API returned HTTP {e.code} {hint} {detail}".strip()) from None
    except urllib.error.URLError as e:
        raise OddsAPIError(f"Could not reach The Odds API: {e.reason}") from None
    quota = {"remaining": hdr.get("x-requests-remaining"), "used": hdr.get("x-requests-used"),
             "last": hdr.get("x-requests-last")}
    return events, quota


def parse_odds_api(events: list, bookmaker: str = "fanduel") -> list[dict]:
    """Flatten Odds API events into line dicts (one per event the book has priced)."""
    out = []
    for ev in events:
        h, a = ODDS_API_TEAM.get(ev.get("home_team")), ODDS_API_TEAM.get(ev.get("away_team"))
        if not h or not a:
            continue
        bk = next((b for b in ev.get("bookmakers", []) if b.get("key") == bookmaker), None)
        if bk is None:
            continue
        rec = {"home": h, "away": a, "kickoff": ev.get("commence_time"), "book": bk.get("title", bookmaker),
               "updated": bk.get("last_update"), "source": "live", "event_id": ev.get("id")}
        for m in bk.get("markets", []):
            oc = {o["name"]: o for o in m.get("outcomes", [])}
            try:
                if m["key"] == "h2h":
                    rec["ml_home"] = int(oc[ev["home_team"]]["price"])
                    rec["ml_away"] = int(oc[ev["away_team"]]["price"])
                elif m["key"] == "spreads":
                    rec["spread_home"] = float(oc[ev["home_team"]]["point"])
                    rec["spread_price_home"] = int(oc[ev["home_team"]]["price"])
                    rec["spread_price_away"] = int(oc[ev["away_team"]]["price"])
                elif m["key"] == "totals":
                    rec["total"] = float(oc["Over"]["point"])
                    rec["over_price"] = int(oc["Over"]["price"])
                    rec["under_price"] = int(oc["Under"]["price"])
            except (KeyError, TypeError, ValueError):
                continue  # market posted without a usable price - skip it
        out.append(rec)
    return out


def match_to_games(lines: list[dict], games: pd.DataFrame, max_days: float = 2.0) -> dict:
    """Map line dicts to game_ids by home/away team AND kickoff date, so a pairing
    that appears again later in the season can't be matched to the wrong game."""
    out = {}
    for r in games.itertuples():
        day = pd.Timestamp(r.gameday)
        for ln in lines:
            if ln["home"] != r.home_team or ln["away"] != r.away_team:
                continue
            k = pd.Timestamp(ln["kickoff"]).tz_convert(None) if ln.get("kickoff") else day
            if abs((k.normalize() - day).days) <= max_days:
                out[r.game_id] = ln
                break
    return out


def live_lines(games: pd.DataFrame, bookmaker: str = "fanduel", cache: Path | None = None,
               max_age_min: float = 10.0, api_key: str | None = None) -> tuple[dict, dict]:
    """Live lines for `games`, cached on disk so repeated builds don't burn quota.

    Returns ({game_id: line}, info) with info = fetched_at, quota, from_cache, n_events.
    """
    now = dt.datetime.now(dt.timezone.utc)
    raw, info = None, {"bookmaker": bookmaker}
    if cache and cache.exists():
        c = json.loads(cache.read_text())
        age = (now - dt.datetime.fromisoformat(c["fetched_at"])).total_seconds() / 60
        if c.get("bookmaker") == bookmaker and age <= max_age_min:
            raw = c["events"]
            info = {**info, **c.get("info", {}), "from_cache": True, "age_min": round(age, 1)}
    if raw is None:
        raw, quota = fetch_odds_api(bookmaker, api_key)
        info = {**info, "quota": quota, "from_cache": False, "fetched_at": now.isoformat(timespec="seconds")}
        if cache:
            cache.parent.mkdir(parents=True, exist_ok=True)
            cache.write_text(json.dumps({"fetched_at": info["fetched_at"], "bookmaker": bookmaker,
                                         "info": info, "events": raw}))
    lines = parse_odds_api(raw, bookmaker)
    info["n_events"] = len(lines)
    return match_to_games(lines, games), info


def from_nflverse(games: pd.DataFrame) -> dict:
    out = {}
    for r in games.dropna(subset=["spread_line", "total_line", "home_moneyline", "away_moneyline"]).itertuples():
        out[r.game_id] = {"book": "Consensus (nflverse)", "spread_home": -float(r.spread_line),
                          "total": float(r.total_line), "ml_home": int(r.home_moneyline),
                          "ml_away": int(r.away_moneyline), "updated": None, "source": "nflverse"}
    return out


def demo_lines(game_id: str, model_margin_home: float, exp_total: float, seed: int = 0) -> dict:
    rng = np.random.default_rng(zlib.crc32(game_id.encode()) + seed)
    spread_home = -round((model_margin_home + rng.normal(0, 1.6)) * 2) / 2
    total = round((exp_total + rng.normal(0, 2.0)) * 2) / 2
    from .ratings import normal_cdf
    p_home = float(normal_cdf(-spread_home / 13.0))
    vig = 0.0225
    return {"book": "Demo book", "spread_home": spread_home, "total": total,
            "ml_home": prob_to_american(p_home + vig), "ml_away": prob_to_american(1 - p_home + vig),
            "updated": dt.datetime.now().isoformat(timespec="minutes"), "source": "demo"}


def merge(primary: dict | None, fallback: dict | None) -> dict | None:
    """Fill any market the primary source lacks (e.g. a FanDuel total not posted yet)."""
    if not primary:
        return fallback
    if not fallback:
        return primary
    out = dict(primary)
    for k in ("spread_home", "total", "ml_home", "ml_away"):
        if out.get(k) is None and fallback.get(k) is not None:
            out[k] = fallback[k]
            out.setdefault("filled_from", []).append(k)
    return out


def describe(home: str, away: str, line: dict | None) -> dict:
    """Add display fields. Returns {"source": "none"} when there is no usable line."""
    if not line or line.get("spread_home") is None:
        return {"source": "none"}
    s = line["spread_home"]
    fav = home if s < 0 else away
    pts = abs(s)
    out = {**line, "favorite": fav, "spread_pts": pts}
    tot = line.get("total")
    out["headline"] = f"{fav} {'-' + format(pts, 'g') if pts else 'PK'}" + (
        f" · O/U {format(tot, 'g')}" if tot is not None else "")
    if line.get("ml_home") is not None and line.get("ml_away") is not None:
        out["implied_home"], out["implied_away"] = no_vig(line["ml_home"], line["ml_away"])
    return out
