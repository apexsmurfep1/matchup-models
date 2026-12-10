"""
Soccer (Premier League, LaLiga, Serie A, Bundesliga, Ligue 1) on the results-based engine.

  power rating per league (capped goal margins, decaying prior) -> Monte Carlo of the
  rest of the league season -> final table (points, GD, GF) -> paired swing sims.

Soccer-specific choices (all in `Params`):
  * Margins are goals capped at +/-3; home advantage is a fixed goal edge.
  * A simulated match is a normal goal margin; |margin| < draw_band is a draw
    (calibrated so ~25% of matches are draws, the real top-flight rate), which also
    gives a 3-way price (home / draw / away) to compare against the market.
  * Promoted clubs start from `promoted_prior` (they have no top-flight rating).
  * Stakes: title, top 4 (Champions League places; Ligue 1 gives 3 direct spots, so
    read top 4 there as "top 4"), and the relegation zone (bottom 3; in the
    Bundesliga and Ligue 1 the 16th-place playoff spot counts as in the zone).
  * No league-wide injury feed is used, so there is no injury layer for soccer.
"""
from __future__ import annotations

import datetime as dt
from dataclasses import dataclass, asdict, replace

import numpy as np
import pandas as pd

from pate.espn import ROOT, load
from pate import core
from sports.nhl import tape_rows, unit_cards

RAW = ROOT / "soccer" / "raw"
LEAGUES = {"eng.1": "Premier League", "esp.1": "LaLiga", "ita.1": "Serie A", "ger.1": "Bundesliga", "fra.1": "Ligue 1"}


@dataclass(frozen=True)
class Params:
    home_adv: float = 0.30
    margin_cap: float = 3.0
    prior_shrink: float = 0.25
    prior_games: float = 12.0
    prior_decay_games: float = 15.0
    ridge: float = 0.05
    promoted_prior: float = -0.45
    game_sd: float = 1.65
    draw_band: float = 0.55
    shock_sd: float = 0.25
    shock_halflife_games: float = 15.0
    n_sims: int = 5000
    n_pairs: int = 800
    seed: int = 20261210
    quality_win_threshold: float = 0.35
    bad_loss_threshold: float = -0.35
    close_game_margin: int = 1
    swing_labels: tuple = ((0.15, "Season-defining"), (0.08, "Big"), (0.04, "Matters"), (0.02, "Lean"), (0.0, "Wash"))

    def with_(self, **kw):
        return replace(self, **kw)

    def to_dict(self):
        return asdict(self)


DEFAULT = Params()


def _local_date(iso):
    return (dt.datetime.fromisoformat(iso.replace("Z", "+00:00"))).date().isoformat()


def load_games():
    rows, info = [], {}
    for lg in LEAGUES:
        for f in sorted((RAW / lg / "scoreboard").glob("*.json.gz")):
            for e in load(f).get("events", []):
                c = e["competitions"][0]
                comp = {x["homeAway"]: x for x in c["competitors"]}
                if "home" not in comp:
                    continue
                st = c["status"]["type"]
                if st.get("name") in ("STATUS_POSTPONED", "STATUS_CANCELED", "STATUS_ABANDONED"):
                    continue
                for k in ("home", "away"):
                    tm = comp[k]["team"]
                    info[tm["id"]] = {"abbr": tm.get("abbreviation", "")[:4], "city": "", "name": tm.get("shortDisplayName") or tm.get("displayName", ""),
                                      "display": tm.get("displayName", ""),
                                      "colors": ["#" + (tm.get("color") or "333333"), "#" + (tm.get("alternateColor") or "999999")],
                                      "logo": tm.get("logo") or f"https://a.espncdn.com/i/teamlogos/soccer/500/{tm['id']}.png", "league": lg}
                done = bool(st.get("completed"))
                d = dt.date.fromisoformat(_local_date(c["date"]))
                season = d.year if d.month >= 7 else d.year - 1
                rows.append(dict(game_id=e["id"], league=lg, season=season, kind="REG", date=d.isoformat(), tip_utc=c["date"],
                                 home=comp["home"]["team"]["id"], away=comp["away"]["team"]["id"],
                                 hs=float(comp["home"]["score"]) if done else np.nan, as_=float(comp["away"]["score"]) if done else np.nan,
                                 neutral=bool(c.get("neutralSite")), venue=(c.get("venue") or {}).get("fullName", ""),
                                 line=core.espn_line(c) if not done else None))
    g = pd.DataFrame(rows).drop_duplicates("game_id").sort_values(["date", "game_id"]).reset_index(drop=True)
    return g, info


def teams_in(games, league, season):
    g = games[(games.league == league) & (games.season == season)]
    return sorted(set(g.home) | set(g.away))


def fit(games, league, season, p: Params = DEFAULT, through=None, _cache={}):
    key = (len(games), league, season, through, p.home_adv, p.margin_cap, p.prior_shrink, p.prior_games, p.prior_decay_games, p.promoted_prior)
    if key in _cache:
        return _cache[key]
    teams = teams_in(games, league, season)
    prior = np.full(len(teams), p.promoted_prior)
    if len(teams_in(games, league, season - 1)) >= 16:
        pr = fit(games, league, season - 1, p)
        prior = np.array([pr.get(t, p.promoted_prior / (1 - p.prior_shrink)) * (1 - p.prior_shrink) for t in teams])
    g = games[(games.league == league) & (games.season == season) & games.hs.notna()]
    if through:
        g = g[g.date <= through]
    r = core.solve_ratings(g, teams, prior, hfa=p.home_adv, cap=p.margin_cap, prior_games=p.prior_games,
                           prior_decay=p.prior_decay_games, ridge=p.ridge)
    out = pd.Series(r, index=teams)
    _cache[key] = out
    return out


def probs(d, p=DEFAULT):
    """d = r_h - r_a + home (goals) -> (P home, P draw, P away)."""
    ph = 1 - core.normal_cdf((p.draw_band - d) / p.game_sd)
    pa = core.normal_cdf((-p.draw_band - d) / p.game_sd)
    return float(ph), float(1 - ph - pa), float(pa)


@dataclass
class Sim:
    teams: list
    m: dict

    def metric(self, k):
        return self.m[k].astype(float)

    def summary(self):
        return pd.DataFrame({k: v.mean(0) for k, v in self.m.items()}, index=self.teams)


def simulate(ratings, games, league, season, p: Params = DEFAULT, n=None, seed=None, forced=None) -> Sim:
    S = n or p.n_sims
    rng = np.random.default_rng(p.seed if seed is None else seed)
    teams = list(ratings.index)
    idx = {t: i for i, t in enumerate(teams)}
    N = len(teams)
    g = games[(games.league == league) & (games.season == season)]
    done, rem = g[g.hs.notna()], g[g.hs.isna()]
    npl = np.bincount(done.home.map(idx), minlength=N) + np.bincount(done.away.map(idx), minlength=N)
    sd_t = p.shock_sd / np.sqrt(1 + npl / p.shock_halflife_games)
    tr = ratings.to_numpy()[None, :] + rng.standard_normal((S, N)) * sd_t
    h, a = rem.home.map(idx).to_numpy(), rem.away.map(idx).to_numpy()
    hfa = np.where(rem.neutral.to_numpy(bool), 0, p.home_adv)
    z = rng.standard_normal((S, len(rem)))
    tie = rng.random((S, N))
    m = tr[:, h] - tr[:, a] + hfa + p.game_sd * z
    res = np.where(m > p.draw_band, 1, np.where(m < -p.draw_band, -1, 0))
    if forced:
        for k, gid in enumerate(rem.game_id):
            if gid in forced:
                res[:, k] = 1 if forced[gid] == teams[h[k]] else -1
    gd_m = np.where(res == 0, 0, np.where(res > 0, np.maximum(1, np.round(m)), np.minimum(-1, np.round(m))))
    gf_h = np.maximum(np.round(1.35 + gd_m / 2), np.maximum(gd_m, 0))
    P0, GD0, GF0 = np.zeros(N), np.zeros(N), np.zeros(N)
    for r in done.itertuples():
        hi, ai = idx[r.home], idx[r.away]
        P0[hi] += 3 if r.hs > r.as_ else 1 if r.hs == r.as_ else 0
        P0[ai] += 3 if r.as_ > r.hs else 1 if r.hs == r.as_ else 0
        GD0[hi] += r.hs - r.as_
        GD0[ai] -= r.hs - r.as_
        GF0[hi] += r.hs
        GF0[ai] += r.as_
    ph = np.where(res > 0, 3, np.where(res == 0, 1, 0))
    pa = np.where(res < 0, 3, np.where(res == 0, 1, 0))
    PTS = np.repeat(P0[None], S, 0)
    GD = np.repeat(GD0[None], S, 0)
    GF = np.repeat(GF0[None], S, 0)
    for k in range(len(rem)):
        PTS[:, h[k]] += ph[:, k]
        PTS[:, a[k]] += pa[:, k]
        GD[:, h[k]] += gd_m[:, k]
        GD[:, a[k]] -= gd_m[:, k]
        GF[:, h[k]] += gf_h[:, k]
        GF[:, a[k]] += gf_h[:, k] - gd_m[:, k]
    key = PTS * 1e6 + (GD + 500) * 1e3 + GF + tie
    pos = (-key).argsort(1).argsort(1) + 1
    zone = 3
    return Sim(teams, {"points": PTS, "title": pos == 1, "top4": pos <= 4, "releg": pos > N - zone, "pos": pos})


UNITS = {
    "shots": (lambda d: d.SH, True),
    "sot": (lambda d: d.SOT, True),
    "finishing": (lambda d: 100 * d.GF / d.SOT.clip(lower=1), True),
    "possession": (lambda d: d.POS, True),
    "corners": (lambda d: d.CK, True),
}
UNIT_TITLES = {"shots": "Shot volume", "sot": "Shots on target", "finishing": "Finishing vs goalkeeping",
               "possession": "Possession", "corners": "Set-piece pressure (corners)"}
PHRASES = {
    "shots": ("{o} creates more shots than {d} usually allows.", "{d} limits shots better than {o} creates them."),
    "sot": ("{o} hits the target more than {d} usually allows.", "{d} keeps shots off target better than {o} finds it."),
    "finishing": ("{o} finishes better than {d}'s keeper usually stops.", "{d}'s goalkeeping stops more than {o} usually finishes."),
    "possession": ("{o} keeps the ball more than {d} lets teams.", "{d} takes the ball off teams better than {o} keeps it."),
    "corners": ("{o} wins more corners than {d} concedes.", "{d} concedes fewer corners than {o} usually wins."),
}


def load_box(ids, games):
    gi = games.set_index("game_id")
    rows = []
    for gid in ids:
        lg = gi.at[gid, "league"]
        pth = RAW / lg / "summary" / f"{gid}.json.gz"
        if not pth.exists():
            continue
        tms = load(pth).get("boxscore", {}).get("teams", [])
        if len(tms) != 2:
            continue
        st = []
        for t in tms:
            s = {x["name"]: x.get("displayValue") for x in t.get("statistics", [])}
            f = lambda k: float(s.get(k) or 0)
            st.append(dict(team=t["team"]["id"], SH=f("totalShots"), SOT=f("shotsOnTarget"), POS=f("possessionPct"), CK=f("wonCorners")))
        for i in (0, 1):
            me = st[i]
            home = me["team"] == gi.at[gid, "home"]
            rows.append({"game_id": gid, **me, "opp": st[1 - i]["team"], "GF": gi.at[gid, "hs"] if home else gi.at[gid, "as_"]})
    return pd.DataFrame(rows)


SPORT = {"key": "soccer", "label": "Soccer", "unit": "goals", "hfa_label": "home advantage", "draws": True, "vs": "v",
         "metrics": [["title", "Win the league"], ["top4", "Finish top 4"], ["releg", "Relegation zone"]],
         "standings_cols": [["gp", "GP"], ["w", "W"], ["d", "D"], ["l", "L"], ["gd", "GD"], ["pts", "PTS"], ["title", "Title"], ["top4", "Top 4"], ["releg", "Releg."]],
         "fair_label": "Fair goal line", "injury_source": None, "off_word": "attack", "def_word": "defense",
         "side_word": "When", "side_suffix": "attacks", "total_lean": 0.4,
         "stakes_note": "If win / if loss come from paired simulations with the same seed and only this result flipped (a draw is the third outcome, not shown)"}


def table(games, league, season):
    g = games[(games.league == league) & (games.season == season) & games.hs.notna()]
    rows = {}
    for r in g.itertuples():
        for t, gf, ga in ((r.home, r.hs, r.as_), (r.away, r.as_, r.hs)):
            x = rows.setdefault(t, dict(gp=0, w=0, d=0, l=0, gf=0, ga=0, pts=0, form=[]))
            x["gp"] += 1; x["gf"] += gf; x["ga"] += ga
            k = "w" if gf > ga else "d" if gf == ga else "l"
            x[k] += 1; x["pts"] += {"w": 3, "d": 1, "l": 0}[k]; x["form"].append(k.upper())
    for t in teams_in(games, league, season):
        rows.setdefault(t, dict(gp=0, w=0, d=0, l=0, gf=0, ga=0, pts=0, form=[]))
    df = pd.DataFrame(rows).T
    df["gd"] = df.gf - df.ga
    df = df.sort_values(["pts", "gd", "gf"], ascending=False)
    df["pos"] = range(1, len(df) + 1)
    return df


def build_payload(date: str, p: Params = DEFAULT, season: int = 2026, n_sims=None, n_pairs=None, days: int = 6) -> dict:
    games, info = load_games()
    end = (pd.Timestamp(date) + pd.Timedelta(days=days)).strftime("%Y-%m-%d")
    payload, standings, power = [], {}, []
    through_all = []
    vals = {}
    for lg, lname in LEAGUES.items():
        g = games[(games.league == lg) & (games.season == season)]
        if g.empty:
            continue
        ratings = fit(games, lg, season, p)
        teams = list(ratings.index)
        done = g[g.hs.notna()]
        through_all.append(done.date.max())
        sim = simulate(ratings, games, lg, season, p, n_sims)
        summ = sim.summary()
        tb = table(games, lg, season)
        nm = lambda t: info[t]["abbr"]
        standings[lname] = [{"team": nm(t), "name": info[t]["display"], **{k: int(tb.loc[t, k]) for k in ("gp", "w", "d", "l", "gd", "pts")},
                             "rating": float(ratings[t]), "title": float(summ.loc[t, "title"]), "top4": float(summ.loc[t, "top4"]),
                             "releg": float(summ.loc[t, "releg"])} for t in tb.index]
        power += [{"team": nm(t), "name": info[t]["display"], "league": lname, "rating": float(v)} for t, v in ratings.items()]
        box = load_box(done.game_id.tolist(), games)
        units = core.unit_ratings(box, teams, UNITS) if len(box) > 40 else None
        tape = core.tale_of_the_tape(done, teams, ratings, p.home_adv, p.game_sd, p.quality_win_threshold, p.bad_loss_threshold,
                                     close=p.close_game_margin)
        gl = core.unit_ratings(pd.concat([done.assign(team=done.home, opp=done.away, F=done.hs), done.assign(team=done.away, opp=done.home, F=done.as_)]),
                               teams, {"g": (lambda d: d.F, True)})
        tape["gf_pg"], tape["ga_pg"], tape["gf_pg_pct"], tape["ga_pg_pct"] = gl.g_off_raw, gl.g_def_raw, gl.g_off_pct, gl.g_def_pct
        tape = tape.rename(index=nm)
        lg_gpg = float(done[["hs", "as_"]].stack().mean()) if len(done) else 1.4
        allg = games[(games.league == lg) & games.hs.notna()]
        slate = g[g.hs.isna() & (g.date >= date) & (g.date <= end)]
        for r in slate.itertuples():
            home, away = r.home, r.away
            hfa = 0 if r.neutral else p.home_adv
            d = ratings[home] - ratings[away] + hfa
            ph, pdw, pa = probs(d, p)
            tot = 2 * lg_gpg + gl.loc[home, "g_off_adj"] + gl.loc[away, "g_def_adj"] + gl.loc[away, "g_off_adj"] + gl.loc[home, "g_def_adj"]
            model = {"margin_home": float(d), "p_home": ph, "p_draw": pdw, "total": float(tot), "ml_home": core.prob_to_american(ph),
                     "ml_away": core.prob_to_american(pa), "ml_draw": core.prob_to_american(pdw), "hca": hfa,
                     "ratings": {"home": float(ratings[home]), "away": float(ratings[away])}}
            odds = core.describe_odds(nm(home), nm(away), r.line)
            if odds.get("source") != "none":
                odds["headline"] = f"{nm(home)} {_ml(odds.get('ml_home'))} · Draw {_ml(odds.get('ml_draw'))} · {nm(away)} {_ml(odds.get('ml_away'))}" + (f" · O/U {odds['total']}" if odds.get("total") else "")
                odds.pop("spread_pts", None)
            odds["model"] = model
            A = simulate(ratings, games, lg, season, p, n_pairs or p.n_pairs, forced={r.game_id: home})
            B = simulate(ratings, games, lg, season, p, n_pairs or p.n_pairs, forced={r.game_id: away})
            stakes = {}
            for m_, _ in SPORT["metrics"]:
                s_ = core.summarize_swing(A.metric(m_), B.metric(m_), teams, home, away, p.swing_labels)
                for o in s_["others"]:
                    o["team"] = nm(o["team"])
                stakes[m_] = {**{k: v for k, v in s_.items() if k not in (home, away)}, nm(home): s_[home], nm(away): s_[away]}
            # stake label = the bigger of title / top-4 / relegation swing
            for t in (home, away):
                big = max((abs(stakes[m_][nm(t)]["swing"]) for m_, _ in SPORT["metrics"]))
                stakes["title"][nm(t)]["label"] = core.stake_label(big, p.swing_labels)

            def block(t):
                x = tb.loc[t]
                return {"abbr": nm(t), "short": info[t]["name"], "city": lname, "name": info[t]["name"], "colors": info[t]["colors"],
                        "logo": info[t]["logo"], "record": f"{x.w}-{x.d}-{x.l}", "line2": f"{x.pts} pts · form {''.join(x.form[-5:])}",
                        "place": f"{core.ordinal(int(x.pos))} in the {lname} · GD {int(x.gd):+d}"}

            def so(t):
                x = summ.loc[t]
                return {"exp": float(x.points), "exp_label": "exp. points", **{k: float(x[k]) for k in ("title", "top4", "releg")}}
            spec = [("rating", "Our rating", "goals vs league avg", "signed2", True),
                    ("gf_pg", "Goals for", "per match (adj.)", "f2", True), ("ga_pg", "Goals against", "per match (adj.)", "f2", False),
                    ("record_strength_rank", "Record strength", "league rank", "rank", False),
                    ("schedule_strength_rank", "Schedule strength", "league rank", "rank", False),
                    ("sov_rank", "Strength of victory", "league rank", "rank", False),
                    ("quality_wins", "Quality wins", "vs top sides", "int", True), ("bad_losses", "Bad losses", "vs bottom sides", "int", False),
                    ("close", "One-goal games", "record", "rec", True)]
            un = None
            if units is not None:
                uu = units.rename(index=nm)
                fmt = lambda u, v: {"shots": f"{v:.1f} shots", "sot": f"{v:.1f} on target", "finishing": f"{v:.0f}% of SOT",
                                    "possession": f"{v:.1f}%", "corners": f"{v:.1f} corners"}[u]
                un = {"away_ball": unit_cards(uu, nm(away), nm(home), None, UNIT_TITLES, PHRASES, None, 0, fmt),
                      "home_ball": unit_cards(uu, nm(home), nm(away), None, UNIT_TITLES, PHRASES, None, 0, fmt)}
            h2h = core.head_to_head(allg, away, home)
            for x in h2h:
                x["home"], x["away"] = info[x["home"]]["abbr"], info[x["away"]]["abbr"]
            payload.append({"game_id": r.game_id, "date": r.date, "tip_utc": r.tip_utc, "venue": r.venue, "neutral": bool(r.neutral),
                            "tag": lname, "tag2": lname, "kicker": f"{lname} · {pd.Timestamp(r.date).strftime('%A, %B %-d')}",
                            "away": block(away), "home": block(home), "odds": odds, "season_odds": {"away": so(away), "home": so(home)},
                            "stakes": stakes, "tape": tape_rows(tape, nm(away), nm(home), spec), "units": un,
                            "common": core.common_opponents(done, away, home, {t: info[t]["abbr"] for t in teams}), "h2h": h2h})
    payload.sort(key=lambda x: x["tip_utc"])
    meta = {"sport": SPORT, "season": season, "season_label": f"{season}-{str(season + 1)[2:]}", "date": date,
            "results_through": max(through_all) if through_all else None, "n_sims": n_sims or p.n_sims, "n_pairs": n_pairs or p.n_pairs,
            "params": {k: v for k, v in p.to_dict().items() if not isinstance(v, (dict, tuple))},
            "standings": standings, "standings_title": "League tables · title, top-4 and relegation odds",
            "power": sorted(power, key=lambda x: -x["rating"])[:30],
            "empty_note": "No top-five-league matches in the next week.",
            "how": [
                "One power rating per league: weighted ridge least squares on goal margins capped at ±3, home advantage +0.30 goals, prior = last season's rating shrunk 25% (promoted clubs start at −0.45) worth 12 matches and decaying as exp(−n/15).",
                "Each remaining match is simulated as a goal margin (SD 1.65); inside ±0.55 it's a draw (about 25% of matches, the real top-flight rate). That gives a 3-way fair price to set against the market.",
                "Table order: points, goal difference, goals for. Stakes: title, top 4, and the bottom-3 relegation zone (in the Bundesliga and Ligue 1 the 16th-place playoff spot counts as in the zone).",
                "Swing = paired simulations with the same seed and this match forced to a home or away win. No injury layer: there's no league-wide injury feed for these leagues in the data.",
            ]}
    return {"meta": meta, "games": payload}


def _ml(v):
    return "–" if v is None else (f"+{v}" if v > 0 else str(v))


def validate(seasons=(2022, 2023, 2024, 2025), p: Params = DEFAULT):
    from pate.validate import game_level
    games, info = load_games()
    tot = {"games": 0}
    agg = []
    for lg in LEAGUES:
        g = games[games.league == lg]
        def prob(row, r):
            ph, pd_, pa = probs(r.get(row.home, p.promoted_prior) - r.get(row.away, p.promoted_prior) + p.home_adv, p)
            return ph, pd_
        v = game_level(g, list(seasons), lambda s, thr: fit(games, lg, s, p, thr), prob, start_days=35, step=14)
        agg.append(v)
    n = sum(v["games"] for v in agg)
    out = {k: round(sum(v[k] * v["games"] for v in agg) / n, 4) for k in ("brier", "brier_base", "log_loss", "accuracy")}
    out["games"] = n
    out["skill"] = round(1 - out["brier"] / out["brier_base"], 4)
    out["seasons"] = f"{seasons[0]}-{str(seasons[0] + 1)[2:]} to {seasons[-1]}-{str(seasons[-1] + 1)[2:]}, top 5 leagues, 3-way"
    return out
