"""Build the feature tables for one sport (NBAholic features.build_all, generalised)."""
from __future__ import annotations

import pandas as pd

from . import box, features, players
from .config import CFG, work_dir


def build_all(sport: str, today=None):
    tg, pg, fut, teams, lines = box.parse(sport, first_season=CFG.first_season, days_ahead=CFG.days_ahead, today=today)
    if not fut.empty:
        tg = pd.concat([tg, fut], ignore_index=True)
    if sport == "cfb":
        # keep FBS teams (and FCS opponents only as opponents of record)
        fbs = _fbs_ids()
        tg = tg[tg["TEAM"].isin(fbs) | tg["OPP"].isin(fbs)]
    if sport == "cbb":
        # D-I only: drop non-D-I visitors that appear once or twice a season
        cnt = tg[tg["COMPLETED"] == 1].groupby(["TEAM", "SEASON"]).size()
        ok = set(t for (t, s), n in cnt.items() if n >= 10)
        tg = tg[tg["TEAM"].isin(ok) & tg["OPP"].isin(ok) | (tg["COMPLETED"] == 0)]
    pf, roster, pstate, pgv = players.build_player_features(tg, pg, sport)
    tg = tg.merge(pf, on=["GAME_ID", "TEAM"], how="left")
    tg[["miss_min", "miss_val", "lineup_val"]] = tg[["miss_min", "miss_val", "lineup_val"]].fillna(0)
    tg = features.add_schedule_context(tg)
    tg = features.add_form_features(tg, sport)
    env = features.league_environment(tg)
    tg = features.add_opponent_adjustment(tg, env)
    tg, elo_now = features.compute_elo(tg)
    m = features.build_matchups(tg, env, sport)
    if sport == "cfb":
        fbs = _fbs_ids()
        m = m[m["h_TEAM"].isin(fbs) & m["a_TEAM"].isin(fbs)].reset_index(drop=True)
    wd = work_dir(sport)
    for name, obj in (("tg", tg), ("matchups", m), ("roster", roster), ("pstate", pstate), ("pg", pgv)):
        obj.to_pickle(wd / f"{name}.pkl")
    pd.to_pickle({"teams": teams, "lines": lines, "elo": elo_now}, wd / "meta.pkl")
    return tg, m, roster, pstate, pgv, teams, lines, elo_now


def _fbs_ids():
    from pate.espn import ROOT, load
    ids = set()
    for f in (ROOT / "cfb" / "raw").glob("standings_*.json.gz"):
        js = load(f)
        for ch in js.get("children", []):
            for e in ch.get("standings", {}).get("entries", []):
                ids.add(str(e["team"]["id"]))
            for c2 in ch.get("children", []):
                for e in c2.get("standings", {}).get("entries", []):
                    ids.add(str(e["team"]["id"]))
    return ids
