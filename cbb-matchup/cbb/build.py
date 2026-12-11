"""
Men's college basketball matchup pages - command line.

  python -m cbb.espn                      # refresh ESPN cache (new days + box scores)
  python -m cbb.build build               # today's D1 slate -> output/cbb.html
  python -m cbb.build build --date 2026-12-05
  python -m cbb.build odds --odds live    # re-price with live FanDuel (ODDS_API_KEY)
  python -m cbb.build validate            # rewind 2021-25 + committee check
  python -m cbb.build calibrate
"""
from __future__ import annotations

import argparse
import datetime as dt
import json
import time
from pathlib import Path

import numpy as np
import pandas as pd

from hoopsim import odds as oddsmod
from hoopsim.units import UNIT_TITLES, UNIT_PLAYER_STAT, UNIT_GROUPS, edge_text, pace_text
from .config import DEFAULT, Params, DATA
from .data import load_bundle, NONDI
from .ratings import fit_ratings, normal_cdf
from .simulate import Season, simulate_season
from .analysis import unit_ratings, availability, tape_table, team_log
from .validate import rewind, game_level_scores, calibrate, calibrate_committee

ROOT = Path(__file__).resolve().parents[1]
CBB_URL = "https://api.the-odds-api.com/v4/sports/basketball_ncaab/odds/"
CONF_SHORT = {"acc": "ACC", "big10": "Big Ten", "sec": "SEC", "big12": "Big 12", "bige": "Big East", "atl10": "A-10",
              "American": "American", "mwest": "Mountain West", "wcc": "WCC", "pac12": "Pac-12", "mvc": "MVC",
              "col": "CAA", "usa": "C-USA", "belt": "Sun Belt", "midam": "MAC", "bigw": "Big West", "south": "SoCon",
              "bsky": "Big Sky", "hor": "Horizon", "swac": "SWAC", "land": "Southland", "Metro": "MAAC", "pat": "Patriot",
              "bsou": "Big South", "neast": "NEC", "ovc": "OVC", "aeast": "America East", "UAC": "UAC", "ASUN": "ASUN",
              "meac": "MEAC", "ivy": "Ivy", "summ": "Summit", "wac": "WAC", "Independent": "Ind."}
SWING_METRICS = ("ncaa", "auto", "top4_seed", "f4")


def _clean(o):
    if isinstance(o, (np.floating, float)):
        return None if np.isnan(o) else round(float(o), 4)
    if isinstance(o, np.integer):
        return int(o)
    if isinstance(o, np.bool_):
        return bool(o)
    if isinstance(o, dict):
        return {str(k): _clean(v) for k, v in o.items()}
    if isinstance(o, (list, tuple)):
        return [_clean(v) for v in o]
    return o


def ordinal(n):
    return f"{n}{'th' if 11 <= n % 100 <= 13 else {1: 'st', 2: 'nd', 3: 'rd'}.get(n % 10, 'th')}"


def stake_label(sw, p):
    for cut, lab in p.swing_labels:
        if abs(sw) >= cut:
            return lab
    return "Wash"


def write_outputs(data, out_dir: Path) -> Path:
    out_dir.mkdir(exist_ok=True)
    js = json.dumps(data)
    (out_dir / "cbb.json").write_text(js)
    html = (ROOT / "web" / "cbb_template.html").read_text(encoding="utf-8")
    out = out_dir / "cbb.html"
    out.write_text(html.replace("/*__DATA__*/null", js.replace("</", "<\\/")), encoding="utf-8")
    return out


def espn_line(row) -> dict | None:
    if row.spread_home is None or (isinstance(row.spread_home, float) and np.isnan(row.spread_home)):
        return None
    clean = lambda v: None if v is None or (isinstance(v, float) and np.isnan(v)) else v
    return {"book": row.book or "ESPN BET", "spread_home": float(row.spread_home), "total": clean(row.total),
            "ml_home": clean(row.ml_home), "ml_away": clean(row.ml_away), "updated": None, "source": "cached"}


def get_lines(source, slate, teams, bookmaker, max_age):
    cached = {r.game_id: ln for r in slate.itertuples() if (ln := espn_line(r))}
    if source == "cached":
        return cached, {"source": "cached", "n_fallback": len(cached)}
    tm = teams.drop_duplicates("team_id")
    team_map = dict(zip(tm.display, tm.team_id))
    frame = slate.rename(columns={"home_id": "home_team", "away_id": "away_team"})
    try:
        live, info = oddsmod.live_lines(frame, bookmaker, cache=DATA / "odds_cache.json", max_age_min=max_age,
                                        url=CBB_URL, team_map=team_map)
    except oddsmod.OddsAPIError as e:
        print(f"WARNING live odds unavailable - {e}\n         using ESPN-listed lines")
        return cached, {"source": "cached", "n_fallback": len(cached), "live_error": str(e)}
    lines = {g: ln for g in slate.game_id if (ln := oddsmod.merge(live.get(g), cached.get(g)))}
    info.update(source="live", n_live=len(live), n_fallback=sum(1 for g in lines if g not in live))
    print(f"odds: {len(live)}/{len(slate)} games priced by {bookmaker}; {info['n_fallback']} from ESPN")
    return lines, info


def attach_odds(model, home, away, line):
    o = oddsmod.describe(home, away, line)
    model = {k: v for k, v in model.items() if k not in ("edge_pts", "edge_side", "total_edge")}
    if o.get("source") != "none":
        e = o["spread_home"] + model["margin_home"]
        model["edge_pts"], model["edge_side"] = e, home if e > 0 else away
        if o.get("total") is not None:
            model["total_edge"] = model["total"] - o["total"]
    o["model"] = model
    return o


def build(date: str, params: Params, odds_source: str, bookmaker: str, out_dir: Path, max_age=10.0,
          season: int = 2026) -> Path:
    t0 = time.time()
    b = load_bundle(season, params=params)
    games, teams = b["games"], b["teams"]
    through = min(b["results_through"], (pd.Timestamp(date) - pd.Timedelta(days=1)).strftime("%Y-%m-%d"))
    g = games.copy()
    g.loc[(g.season == season) & (g.date > through), ["home_score", "away_score"]] = np.nan
    ratings = fit_ratings(g, teams, season, params, through_date=through)
    d1 = [t for t in ratings.index if t != NONDI]
    units = unit_ratings(b["team_games"], d1, through)
    tape = tape_table(g, teams, season, ratings, units, params, through)
    se = Season(ratings, teams, g, season, params)
    print(f"fit ({time.time() - t0:.0f}s); simulating {params.n_sims:,} seasons...")
    sim = simulate_season(se)
    summ = sim.summary()
    tm = teams[teams.season == season].drop_duplicates("team_id").set_index("team_id")
    slate = g[(g.season == season) & (g.date == date) & (g.kind == "REG")
              & g.home_id.isin(d1) & g.away_id.isin(d1)]
    if slate.empty:
        raise SystemExit(f"No D1-vs-D1 games on {date}.")
    lines, odds_info = get_lines(odds_source, slate, teams, bookmaker, max_age)
    lg_eff = float(units.league_eff.iloc[0])
    prod, rot = b["production"], b["players"]

    def team_block(t, rank_ap):
        r = tape.loc[t]
        conf = CONF_SHORT.get(r.conf, r.conf)
        cs = tape[tape.conf == r.conf]
        cpct = cs.conf_rec.map(lambda c: c[0] / max(1, sum(c)) if isinstance(c, tuple) else 0)
        place = int((cpct > cpct[t]).sum() + 1)
        color = tm.color.get(t, "#555555")
        return {"abbr": tm.abbr.get(t, ""), "id": t, "name": tm.name.get(t, ""), "nick": tm.nick.get(t, ""),
                "colors": [color if color != "#000000" or True else "#333333", tm.alt.get(t, "#999999")],
                "ap": None if rank_ap in (None, 99) else int(rank_ap), "rank": int(r["rank"]),
                "record": f"{int(r.w)}-{int(r.l)}", "conf": conf, "conf_record": f"{r.conf_rec[0]}-{r.conf_rec[1]}",
                "place": (f"{ordinal(place)} in the {conf}" if sum(r.conf_rec) else f"{conf} play not started"), "home_record": "-".join(map(str, r.home)),
                "away_record": "-".join(map(str, r.away)), "last10": "-".join(map(str, r.last10)), "streak": r.streak}

    def rotation(t, inj):
        st = {x["name"]: x for x in inj["listed"]}
        return [{**{k: v for k, v in p.items() if k != "team_id"},
                 "status": "OUT" if st.get(p["name"], {}).get("status") == "SAT LAST 2+" else
                           "QUESTIONABLE" if p["name"] in st else "",
                 "reason": st.get(p["name"], {}).get("reason", "")}
                for p in rot[rot.team_id == t].to_dict("records")]

    def season_odds(t):
        r = summ.loc[t]
        out = {k: float(r[k]) for k in ("ncaa", "auto", "at_large", "reg_champ", "top4_seed", "r32", "s16", "e8", "f4",
                                        "title_game", "champion", "exp_wins", "exp_conf_w", "exp_conf_l")}
        out["avg_seed"] = None if np.isnan(r.avg_seed) else float(r.avg_seed)
        out["seeds"] = [float(r[f"seed_{k}"]) for k in range(1, 17)]
        return out

    def tape_rows(a, h):
        ra, rh = tape.loc[a], tape.loc[h]
        rows = []
        spec = [("rating", "Our rating", lambda r: f"{r.rating:+.1f}", "rating_pct", True, lambda r: f"#{int(r['rank'])} of {len(d1)}"),
                ("offense", "Offense", lambda r: f"{r.offense:+.1f}", "offense_pct", True, "pts/100 above avg (adj.)"),
                ("defense", "Defense", lambda r: f"{r.defense:+.1f}", "defense_pct", False, "pts/100 allowed vs avg (adj.)"),
                ("pace", "Tempo", lambda r: f"{r.pace:.1f}", "pace_pct", None, "possessions per 40"),
                ("sos", "Schedule strength", lambda r: f"#{int(r.sos_rank)}", "sos_pct", True, "D1 rank"),
                ("sor", "Record strength", lambda r: f"#{int(r.sor_rank)}", "sor_pct", True, "D1 rank (vs bubble team)"),
                ("q1w", "Quad 1", lambda r: "-".join(map(str, r.q1)), "q1w_pct", True, "record (team-sheet style)"),
                ("q12w", "Quad 1+2 wins", lambda r: str(int(r.q12w)), "q12w_pct", True, "count"),
                ("q34l", "Quad 3+4 losses", lambda r: str(int(r.q34l)), "q34l_pct", False, "bad losses"),
                ("close", "Close games", lambda r: "-".join(map(str, r.close)), "close_pct_pct", True, "record, ≤5 pts")]
        for key, label, fmt, pc, hb, sub in spec:
            va = ra[key if key != "close" else "close_pct"]
            vh = rh[key if key != "close" else "close_pct"]
            better = "" if hb is None or va == vh else ("away" if (va > vh) == hb else "home")
            rows.append({"key": key, "label": label, "sub": sub if isinstance(sub, str) else "D1 rating rank",
                         "better": better, "neutral": hb is None,
                         "away": {"display": fmt(ra), "pct": int(ra[pc]), "note": sub(ra) if callable(sub) else ""},
                         "home": {"display": fmt(rh), "pct": int(rh[pc]), "note": sub(rh) if callable(sub) else ""}})
        return rows

    def units_rows(off, de, inj, rotx):
        out = []
        for unit, title in UNIT_TITLES.items():
            op, dp = int(units.loc[off, f"{unit}_off_pct"]), int(units.loc[de, f"{unit}_def_pct"])
            og, dg = UNIT_GROUPS[unit]
            pen = lambda team, grs: params.injury_unit_penalty * max(inj[team]["groups"][x]["now"]["score"] for x in grs) / 100 * (
                np.mean([1 - pl["games_missed"] / max(1, pl["team_games"]) for x in grs for pl in inj[team]["groups"][x]["now"]["players"]] or [1]))
            po, pd_ = pen(off, og), pen(de, dg)
            opa, dpa = int(round(max(1, op - po))), int(round(max(1, dp - pd_)))
            holder, text = edge_text(unit, tm.abbr[off], tm.abbr[de], opa, dpa)
            so, sd = UNIT_PLAYER_STAT[unit]
            pick = lambda team, stat: sorted([p for p in rotx[team] if p["slot"] in ("PG", "SG", "SF", "PF", "C") or p["mpg"] >= 15],
                                             key=lambda p: -(p.get(stat) or 0))[:4]
            out.append({"unit": unit, "title": title, "off": tm.abbr[off], "def": tm.abbr[de], "off_pct": opa, "def_pct": dpa,
                        "off_pct_raw": op, "def_pct_raw": dp, "holder": holder, "text": text,
                        "off_val": float(units.loc[off, f"{unit}_off_raw"]), "def_val": float(units.loc[de, f"{unit}_def_raw"]),
                        "off_stat": so, "def_stat": sd, "off_players": pick(off, so), "def_players": pick(de, sd),
                        "injury_note": ("Availability-adjusted: " + " · ".join(f"{tm.abbr[t]} −{round(x)}" for t, x in ((off, po), (de, pd_)) if round(x) >= 1) + " pctl.")
                        if round(po) + round(pd_) >= 1 else ""})
        return out

    def common(a, h):
        log = team_log(g, season, through)
        la, lh = log[log.team == a], log[log.team == h]
        cs = sorted(set(la.opp) & set(lh.opp) - {a, h})
        cell = lambda d: [{"res": r.res, "score": f"{r.pf}-{r.pa}", "site": "vs" if r.site == "home" else ("n" if r.site == "neutral" else "at"),
                           "date": r.date} for r in d.sort_values("date").itertuples()]
        rows = [{"opp": tm.abbr.get(o, "D2/NAIA") if o in tm.index else "non-D1", "a": cell(la[la.opp == o]), "b": cell(lh[lh.opp == o])} for o in cs]
        for r in rows:
            r["net"] = sum(1 if x["res"] == "W" else -1 for x in r["a"]) - sum(1 if x["res"] == "W" else -1 for x in r["b"])
        return rows

    def h2h(a, h):
        x = games[(((games.home_id == a) & (games.away_id == h)) | ((games.home_id == h) & (games.away_id == a)))
                  & games.home_score.notna() & (games.date <= through)].sort_values("date", ascending=False)
        rows, wa, wh = [], 0, 0
        for r in x.itertuples():
            w = r.home_id if r.home_score > r.away_score else r.away_id
            wa += w == a
            wh += w == h
            rows.append(dict(season=int(r.season), date=r.date, game_type=r.kind, note=r.note, away=tm.abbr.get(r.away_id, ""),
                             away_score=int(r.away_score), home=tm.abbr.get(r.home_id, ""), home_score=int(r.home_score),
                             winner=tm.abbr.get(w, ""), neutral=bool(r.neutral)))
        return {"since": int(games.season.min()), "a_wins": int(wa), "b_wins": int(wh), "games": rows}

    payload = []
    for r in slate.itertuples():
        h, a = r.home_id, r.away_id
        inj = {t: availability(t, prod, params) for t in (h, a)}
        rotx = {t: rotation(t, inj[t]) for t in (h, a)}
        hca = 0.0 if r.neutral else params.home_court
        rh, ra = float(ratings[h]), float(ratings[a])
        ah, aa = inj[h]["rating_adj_now"], inj[a]["rating_adj_now"]
        margin = (rh + ah) - (ra + aa) + hca
        ph = float(normal_cdf(margin / params.game_sd))
        pace = float(units.loc[h, "league_pace"] + units.loc[h, "pace_adj"] + units.loc[a, "pace_adj"])
        total = pace / 100 * (2 * lg_eff + units.loc[h, "efficiency_off_adj"] + units.loc[a, "efficiency_def_adj"]
                              + units.loc[a, "efficiency_off_adj"] + units.loc[h, "efficiency_def_adj"])
        model = {"margin_home": margin, "p_home": ph, "total": float(total), "pace": pace, "hca": hca,
                 "spread_home": -round(margin * 2) / 2, "ml_home": oddsmod.prob_to_american(ph),
                 "ml_away": oddsmod.prob_to_american(1 - ph), "ratings": {"home": rh, "away": ra},
                 "injury_adj": {"home": ah, "away": aa}}
        relevant = any(params.swing_min_relevance < summ.loc[t, "ncaa"] < 1 - params.swing_min_relevance for t in (h, a))
        stakes = {}
        if relevant:
            A = simulate_season(se, params.n_pairs, seed=params.seed + 7, forced={r.game_id: h})
            B = simulate_season(se, params.n_pairs, seed=params.seed + 7, forced={r.game_id: a})
        for mname in SWING_METRICS:
            st = {}
            for t in (h, a):
                i = se.idx[t]
                if relevant:
                    mA, mB = A.metric(mname)[:, i], B.metric(mname)[:, i]
                    win, loss = (mA, mB) if t == h else (mB, mA)
                    diff = win - loss
                    st[tm.abbr[t]] = {"if_win": float(win.mean()), "if_loss": float(loss.mean()), "swing": float(diff.mean()),
                                      "moe": float(1.96 * diff.std(ddof=1) / np.sqrt(len(diff))), "label": stake_label(diff.mean(), params)}
                else:
                    v = float(summ.loc[t, mname])
                    st[tm.abbr[t]] = {"if_win": v, "if_loss": v, "swing": 0.0, "moe": 0.0, "label": "Wash", "skipped": True}
            if relevant and mname == "ncaa":
                d = A.metric("ncaa").mean(0) - B.metric("ncaa").mean(0)
                order = np.argsort(-np.abs(d))
                st["others"] = [{"team": tm.abbr.get(se.ids[i], ""), "delta_if_home_wins": float(d[i])}
                                for i in order if se.ids[i] not in (h, a, NONDI)][:3]
            else:
                st["others"] = []
            st["n_pairs"] = params.n_pairs if relevant else 0
            stakes[mname] = st
        ta, th = team_block(a, r.away_rank), team_block(h, r.home_rank)
        payload.append({
            "game_id": r.game_id, "date": r.date, "when": r.time, "tip_utc": getattr(r, "tip_utc", "") or "",
            "arena": r.venue, "neutral": bool(r.neutral),
            "note": r.note, "tag": "Conference game" if r.conf_game else "Non-conference",
            "away": ta, "home": th, "injuries": {"away": inj[a], "home": inj[h]},
            "rotation": {"away": rotx[a], "home": rotx[h]},
            "odds": attach_odds(model, th["abbr"], ta["abbr"], lines.get(r.game_id)),
            "season_odds": {"away": season_odds(a), "home": season_odds(h)}, "stakes": stakes,
            "tape": tape_rows(a, h),
            "units": {"away_ball": units_rows(a, h, inj, rotx), "home_ball": units_rows(h, a, inj, rotx)},
            "pace": {"away": float(units.loc[a, "pace"]), "home": float(units.loc[h, "pace"]),
                     "away_pct": int(units.loc[a, "pace_pct"]), "home_pct": int(units.loc[h, "pace_pct"]), "projected": pace,
                     "text": pace_text(ta["abbr"], th["abbr"], int(units.loc[a, "pace_pct"]), int(units.loc[h, "pace_pct"]), pace)},
            "common": common(a, h), "h2h": h2h(a, h),
            "conferences": sorted({tape.loc[a, "conf"], tape.loc[h, "conf"]}),
            "interest": float(abs(stakes["ncaa"][th["abbr"]]["swing"]) + abs(stakes["ncaa"][ta["abbr"]]["swing"])
                              + 0.02 * (ta["ap"] is not None) + 0.02 * (th["ap"] is not None)),
        })
        print(f"  {ta['abbr']} at {th['abbr']}{'' if relevant else ' (swing skipped)'} ({time.time() - t0:.0f}s)")

    # ---- conference tables + bracketology ----
    confs = sorted({c for gm in payload for c in gm["conferences"]})
    conf_tables = {}
    for c in confs:
        mem = tape[tape.conf == c].index
        rows = [{"abbr": tm.abbr[t], "name": tm.name[t], "record": f"{int(tape.loc[t, 'w'])}-{int(tape.loc[t, 'l'])}",
                 "conf_record": f"{tape.loc[t, 'conf_rec'][0]}-{tape.loc[t, 'conf_rec'][1]}", "rank": int(tape.loc[t, "rank"]),
                 "proj_conf": f"{summ.loc[t, 'exp_conf_w']:.1f}-{summ.loc[t, 'exp_conf_l']:.1f}",
                 "reg_champ": float(summ.loc[t, "reg_champ"]), "auto": float(summ.loc[t, "auto"]),
                 "ncaa": float(summ.loc[t, "ncaa"])} for t in mem]
        conf_tables[CONF_SHORT.get(c, c)] = sorted(rows, key=lambda x: -float(x["proj_conf"].split("-")[0]))
    s = summ.copy()
    s["abbr"], s["name"], s["conf"] = tm.abbr.reindex(s.index), tm.name.reindex(s.index), tape.conf.reindex(s.index).map(lambda c: CONF_SHORT.get(c, c))
    s["exp_seed"] = (s[[f"seed_{k}" for k in range(1, 17)]] * np.arange(1, 17)).sum(1) / s.ncaa.clip(lower=1e-9)
    s["al_cond"] = s.at_large / (1 - s.auto).clip(lower=1e-9)
    top = s[s.ncaa > 0.5].sort_values(["exp_seed"]).head(16)
    # bubble = at-large picture: P(in as an at-large | didn't win the auto-bid)
    bubble = s[(s.auto < 0.5) & (s.al_cond > 0.05) & (s.al_cond < 0.95)].sort_values("al_cond", ascending=False)
    lastin = bubble[bubble.al_cond >= 0.5].tail(4)
    firstout = bubble[bubble.al_cond < 0.5].head(4)
    fmt = lambda d: [{"abbr": r.abbr, "name": r.name, "conf": r.conf, "ncaa": float(r.ncaa), "seed": float(r.exp_seed),
                      "al": float(r.al_cond),
                      "champion": float(r.champion), "f4": float(r.f4)} for r in d.itertuples()]
    titles = s.sort_values("champion", ascending=False).head(12)
    meta = {"season": season, "season_label": f"{season}-{str(season + 1)[2:]}", "date": date, "results_through": through,
            "generated": dt.datetime.now().isoformat(timespec="minutes"), "n_sims": params.n_sims, "n_pairs": params.n_pairs,
            "n_d1": len(d1), "odds": odds_info, "conf_tables": conf_tables,
            "bracket": {"top_seeds": fmt(top), "last_in": fmt(lastin), "first_out": fmt(firstout), "title": fmt(titles)},
            "params": {k: v for k, v in params.to_dict().items() if not isinstance(v, (dict, tuple))}}
    vf = DATA / "validation.json"
    if vf.exists():
        meta["validation"] = json.loads(vf.read_text())
    # schedule order: by tip-off (ESPN UTC time), ties / unknown times broken by what's at stake
    payload.sort(key=lambda x: (x["tip_utc"] or "9999", -x["interest"]))
    out = write_outputs(_clean({"meta": meta, "games": payload}), out_dir)
    print(f"wrote {out} in {time.time() - t0:.0f}s")
    return out


def refresh_odds(out_dir, source, bookmaker, max_age, season=2026):
    data = json.loads((out_dir / "cbb.json").read_text())
    b = load_bundle(season)
    slate = b["games"][b["games"].game_id.isin([g["game_id"] for g in data["games"]])]
    lines, info = get_lines(source, slate, b["teams"], bookmaker, max_age)
    for g in data["games"]:
        g["odds"] = attach_odds(g["odds"]["model"], g["home"]["abbr"], g["away"]["abbr"], lines.get(g["game_id"]))
    data["meta"]["odds"] = info
    out = write_outputs(_clean(data), out_dir)
    print(f"re-priced {len(data['games'])} games -> {out}")


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("cmd", choices=["build", "odds", "validate", "calibrate"])
    ap.add_argument("--date", default=dt.date.today().isoformat())
    ap.add_argument("--out", default=str(ROOT / "output"))
    ap.add_argument("--sims", type=int, default=DEFAULT.n_sims)
    ap.add_argument("--pairs", type=int, default=DEFAULT.n_pairs)
    ap.add_argument("--odds", choices=["cached", "live"], default="cached")
    ap.add_argument("--book", default="fanduel")
    ap.add_argument("--odds-max-age", type=float, default=10.0)
    ap.add_argument("--seasons", type=int, nargs="+", default=[2021, 2022, 2023, 2024, 2025])
    a = ap.parse_args()
    p = DEFAULT.with_(n_sims=a.sims, n_pairs=a.pairs)
    if a.cmd == "build":
        build(a.date, p, a.odds, a.book, Path(a.out), a.odds_max_age)
    elif a.cmd == "odds":
        refresh_odds(Path(a.out), a.odds, a.book, a.odds_max_age)
    elif a.cmd in ("validate", "calibrate"):
        from .data import parse_scoreboards
        games, teams = parse_scoreboards(range(2021, 2027))
        if a.cmd == "calibrate":
            best, tab, sh = calibrate(games, teams, a.seasons, p)
            print({k: getattr(best, k) for k in ("home_court", "margin_cap", "prior_shrink", "game_sd", "shock_sd")})
            print(calibrate_committee(games, teams, a.seasons, best)["table"].head(5).to_string(index=False))
            return
        v = rewind(games, teams, a.seasons, params=p, n_sims=min(a.sims, 2000))
        gl = game_level_scores(games, teams, a.seasons, p)
        cc = calibrate_committee(games, teams, a.seasons, p, weights=(p.resume_win_weight,), sds=(p.committee_sd,))
        summ = v.groupby("metric")[["brier", "brier_baseline", "skill", "log_loss"]].mean()
        out = {"seasons": a.seasons, "checkpoints": sorted(v.checkpoint.unique().tolist()),
               "season_level": {m: {k: round(float(x), 4) for k, x in r.items()} for m, r in summ.iterrows()},
               "ncaa_skill_by_checkpoint": {k: round(float(x), 3) for k, x in v[v.metric == "ncaa"].groupby("checkpoint").skill.mean().items()},
               "game_level": {k: (round(x, 4) if isinstance(x, float) else x) for k, x in gl.items()},
               "committee": {k: round(float(x), 4) for k, x in cc["best"].items()}}
        DATA.mkdir(exist_ok=True)
        (DATA / "validation.json").write_text(json.dumps(out, indent=1))
        print(json.dumps(out, indent=1))


if __name__ == "__main__":
    main()
