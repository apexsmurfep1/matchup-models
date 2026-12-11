"""
NFL matchup engine - command line.

  python build.py demo                      # synthesize demo data, then build the page
  python build.py build --week 14           # build from ./data (real or demo)
  python build.py odds --data data_real --out output_real   # re-price with live lines only (seconds)
  python build.py validate                  # rewind past seasons, print Brier / log-loss
  python build.py calibrate                 # grid-search tunable constants

Output: output/index.html (self-contained; open it directly in a browser)
        output/matchups.json (the same payload, for other consumers)
"""
from __future__ import annotations

import argparse
import datetime as dt
import json
import time
from pathlib import Path

import numpy as np
import pandas as pd

from nflmodel.config import DEFAULT, Params
from nflmodel import odds as oddsmod
try:
    from nflmodel import synth
except ImportError:  # demo generator not needed for real-data builds
    synth = None
from nflmodel.loaders import load_bundle
from nflmodel.ratings import fit_ratings, scoring_ratings
from nflmodel.units import unit_ratings
from nflmodel.diagnostics import tale_of_the_tape, standings_table
from nflmodel.simulate import simulate_season
from nflmodel.swing import paired_runs
from nflmodel.matchup import SeasonContext, build_game, attach_odds
from nflmodel.validate import rewind, game_level_scores, calibrate

ROOT = Path(__file__).parent


def _json_default(o):
    if isinstance(o, (np.integer,)):
        return int(o)
    if isinstance(o, (np.floating,)):
        return None if np.isnan(o) else round(float(o), 4)
    if isinstance(o, np.bool_):
        return bool(o)
    raise TypeError(type(o))


def _clean(o):
    if isinstance(o, float):
        return None if np.isnan(o) else round(o, 4)
    if isinstance(o, dict):
        return {str(k): _clean(v) for k, v in o.items()}
    if isinstance(o, (list, tuple)):
        return [_clean(v) for v in o]
    return o


def get_lines(source: str, week_games: pd.DataFrame, data_dir: Path, bookmaker: str,
              max_age: float) -> tuple[dict, dict]:
    """Market lines for the week. 'live' = The Odds API, with nflverse filling any
    missing market or game; games nobody has priced get no line (never invented)."""
    if source == "demo":
        return {}, {"source": "demo"}
    nv = oddsmod.from_nflverse(week_games) if "spread_line" in week_games.columns else {}
    if source == "nflverse":
        return nv, {"source": "nflverse", "n_live": 0, "n_fallback": len(nv)}
    try:
        live, info = oddsmod.live_lines(week_games, bookmaker, cache=data_dir / "odds_cache.json",
                                        max_age_min=max_age)
    except oddsmod.OddsAPIError as e:
        print(f"WARNING live odds unavailable - {e}\n         falling back to nflverse consensus lines")
        return nv, {"source": "nflverse", "n_live": 0, "n_fallback": len(nv), "live_error": str(e)}
    lines = {}
    for gid in week_games.game_id:
        ln = oddsmod.merge(live.get(gid), nv.get(gid))
        if ln:
            lines[gid] = ln
    info.update(source="live", n_live=len(live), n_fallback=sum(1 for g in lines if g not in live))
    q = info.get("quota") or {}
    print(f"odds: {len(live)}/{len(week_games)} games priced by {bookmaker}"
          f"{' (cached ' + str(info.get('age_min')) + ' min)' if info.get('from_cache') else ''}"
          f"{', credits remaining ' + str(q.get('remaining')) if q.get('remaining') else ''}"
          f"; {info['n_fallback']} from nflverse fallback")
    return lines, info


def write_outputs(data: dict, out_dir: Path) -> Path:
    out_dir.mkdir(exist_ok=True)
    (out_dir / "matchups.json").write_text(json.dumps(data, default=_json_default))
    html = (ROOT / "web" / "template.html").read_text(encoding="utf-8")
    html = html.replace("/*__DATA__*/null", json.dumps(data, default=_json_default).replace("</", "<\\/"))
    out = out_dir / "index.html"
    out.write_text(html, encoding="utf-8")
    return out


def refresh_odds(data_dir: Path, out_dir: Path, odds_source: str, bookmaker: str, max_age: float) -> Path:
    """Fast path: re-price an existing build with fresh lines (no re-simulation)."""
    data = json.loads((out_dir / "matchups.json").read_text())
    games = load_bundle(data_dir)["games"]
    ids = [g["game_id"] for g in data["games"]]
    lines, info = get_lines(odds_source, games[games.game_id.isin(ids)], data_dir, bookmaker, max_age)
    for g in data["games"]:
        g["odds"] = attach_odds(g["odds"]["model"], g["home"]["abbr"], g["away"]["abbr"], lines.get(g["game_id"]))
    data["meta"]["odds"] = info
    data["meta"]["odds_source"] = odds_source
    data["meta"]["odds_refreshed"] = dt.datetime.now().isoformat(timespec="minutes")
    out = write_outputs(_clean(data), out_dir)
    print(f"re-priced {len(ids)} games -> {out}")
    return out


def build(data_dir: Path, season: int, week: int, params: Params, odds_source: str, bookmaker: str,
          out_dir: Path, only: str | None = None, odds_max_age: float = 10.0) -> Path:
    t0 = time.time()
    b = load_bundle(data_dir)
    games = b["games"]
    through = week - 1
    sched = games[(games.season == season) & (games.game_type == "REG")].copy()
    sched.loc[sched.week > through, ["home_score", "away_score"]] = np.nan

    ratings = fit_ratings(games, season, params, through_week=through)
    scoring = scoring_ratings(b["team_games"], season, params, through_week=through)
    units = unit_ratings(b["team_games"], season, through_week=through)
    tape = tale_of_the_tape(games, season, ratings, scoring, params, through_week=through,
                            game_control_override=b.get("game_control"))
    standings = standings_table(games, season, through_week=through)
    prev = standings_table(games, season - 1) if (games.season == season - 1).any() else None
    print(f"ratings fit in {time.time() - t0:.1f}s; simulating {params.n_sims:,} seasons...")
    sim = simulate_season(ratings, sched, params)
    ctx = SeasonContext(b, season, through, params, ratings, scoring, units, tape, standings, sim,
                        prev["w"] + 0.5 * prev["t"] if prev is not None else None)

    week_games = sched[sched.week == week]
    if only:
        week_games = week_games[(week_games.home_team == only) | (week_games.away_team == only)]

    b["lines"], odds_info = get_lines(odds_source, week_games, data_dir, bookmaker, odds_max_age)

    payload = []
    for r in week_games.itertuples():
        A, B, *_ = paired_runs(r.game_id, ratings, sched, params)
        payload.append(build_game(ctx, r, (A, B)))
        print(f"  {r.away_team} at {r.home_team}  ({time.time() - t0:.0f}s)")

    meta = {"season": season, "week": week, "through_week": through, "demo": bool(b["demo"]),
            "data": b.get("meta", {}), "odds_source": odds_source, "odds": odds_info,
            "generated": dt.datetime.now().isoformat(timespec="minutes"),
            "n_sims": params.n_sims, "n_pairs": params.n_pairs,
            "params": {k: v for k, v in params.to_dict().items() if not isinstance(v, (dict, tuple))},
            "power": [{"team": t, "rating": float(v)} for t, v in ratings.sort_values(ascending=False).items()]}
    vfile = data_dir / "validation.json"
    if vfile.exists():
        meta["validation"] = json.loads(vfile.read_text())
    data = _clean({"meta": meta, "games": payload})

    out = write_outputs(data, out_dir)
    print(f"wrote {out} in {time.time() - t0:.0f}s")
    return out


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("cmd", choices=["demo", "build", "odds", "validate", "calibrate"])
    ap.add_argument("--data", default=str(ROOT / "data"))
    ap.add_argument("--out", default=str(ROOT / "output"))
    ap.add_argument("--season", type=int, default=2026)
    ap.add_argument("--week", type=int, default=14)
    ap.add_argument("--sims", type=int, default=DEFAULT.n_sims)
    ap.add_argument("--pairs", type=int, default=DEFAULT.n_pairs)
    ap.add_argument("--seed", type=int, default=DEFAULT.seed)
    ap.add_argument("--odds", choices=["demo", "nflverse", "live"], default="demo")
    ap.add_argument("--book", default="fanduel", help="bookmaker key for --odds live")
    ap.add_argument("--odds-max-age", type=float, default=10.0,
                    help="minutes a cached Odds API response stays fresh (saves quota)")
    ap.add_argument("--team", default=None, help="only build games involving this team")
    ap.add_argument("--seasons", type=int, nargs="+", default=[2023, 2024, 2025])
    a = ap.parse_args()
    params = DEFAULT.with_(n_sims=a.sims, n_pairs=a.pairs, seed=a.seed)
    data_dir = Path(a.data)

    if a.cmd == "demo":
        synth.generate(data_dir, current_season=a.season, completed_through_week=a.week - 1)
        b = load_bundle(data_dir)
        print("validating on synthetic history...")
        v = rewind(b["games"], a.seasons, params=params, n_sims=1000)
        gl = game_level_scores(b["games"], a.seasons, params)
        _save_validation(data_dir, v, gl)
        build(data_dir, a.season, a.week, params, "demo", a.book, Path(a.out), a.team)
    elif a.cmd == "build":
        build(data_dir, a.season, a.week, params, a.odds, a.book, Path(a.out), a.team, a.odds_max_age)
    elif a.cmd == "odds":
        refresh_odds(data_dir, Path(a.out), "live" if a.odds == "demo" else a.odds, a.book, a.odds_max_age)
    elif a.cmd == "validate":
        b = load_bundle(data_dir)
        v = rewind(b["games"], a.seasons, params=params, n_sims=min(a.sims, 2000))
        gl = game_level_scores(b["games"], a.seasons, params)
        print(v.groupby(["metric", "week"])[["brier", "brier_baseline", "skill", "log_loss"]].mean().round(4))
        print("single-game, out-of-sample:", gl)
        _save_validation(data_dir, v, gl)
    elif a.cmd == "calibrate":
        b = load_bundle(data_dir)
        best, tab = calibrate(b["games"], a.seasons, params)
        print(tab.head(10).to_string(index=False))
        print("\nBest Params overrides:",
              {k: getattr(best, k) for k in ("home_field", "margin_cap", "prior_shrink", "game_sd", "shock_sd")})


def _save_validation(data_dir: Path, v: pd.DataFrame, gl: dict):
    summ = v.groupby("metric")[["brier", "brier_baseline", "skill", "log_loss"]].mean()
    out = {"seasons": sorted(v.season.unique().tolist()), "checkpoints": sorted(v.week.unique().tolist()),
           "season_level": {m: {k: round(float(x), 4) for k, x in row.items()} for m, row in summ.iterrows()},
           "game_level": {k: (round(x, 4) if isinstance(x, float) else x) for k, x in gl.items()}}
    (data_dir / "validation.json").write_text(json.dumps(out, indent=1))
    print(json.dumps(out, indent=1))


if __name__ == "__main__":
    main()
