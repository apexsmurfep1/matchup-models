"""
College football (FBS) on the results-based engine - the Josh Pate-style CFB model
the NFL page was adapted from, rebuilt on the shared engine.

  power rating (capped margins, decaying prior) -> Monte Carlo of the rest of the
  season -> conference champions -> 12-team College Football Playoff -> paired
  swing sims.

CFB-specific choices (all in `Params`):
  * Team set: FBS teams (ESPN standings for that season). Every FCS / lower-division
    opponent shares one pseudo-team, softly anchored at `fcs_rating`.
  * Ratings: margins capped at +/-28 (garbage time), home field fixed, prior =
    last season's rating shrunk 35% (portal era) and worth 4 games at kickoff.
  * Regular season mode: remaining games simulated; conference champion = best
    conference record (rating tiebreak) - the title games are approximated by that;
    CFP field = the 5 best-ranked champions + 7 at-large by a committee proxy
    (resume = rating + resume_win_weight x strength of record + noise), seeded 1-12
    straight by the proxy.
  * Postseason mode (bracket set): the real 12-team bracket from ESPN's CFP games
    (seeds = the ranks ESPN lists on them). First round at the higher seed,
    quarterfinals onward neutral. Non-CFP bowls are single neutral-site games.
  * Swing labels use the swing in P(make CFP) in the regular season and P(win the
    national title) in the postseason.
"""
from __future__ import annotations

import datetime as dt
from dataclasses import dataclass, field, asdict, replace

import numpy as np
import pandas as pd

from pate.espn import ROOT, load
from pate import core
from sports.nhl import tape_rows, unit_cards

RAW = ROOT / "cfb" / "raw"
FCS = "FCS"


@dataclass(frozen=True)
class Params:
    home_field: float = 2.5
    margin_cap: float = 28.0
    prior_shrink: float = 0.35
    prior_games: float = 4.0
    prior_decay_games: float = 3.0
    ridge: float = 0.05
    fcs_rating: float = -24.0
    game_sd: float = 15.5
    shock_sd: float = 4.0
    shock_halflife_games: float = 6.0
    conference_shock_sd: float = 1.5
    n_sims: int = 5000
    n_pairs: int = 1000
    seed: int = 20261210
    resume_win_weight: float = 3.0
    committee_sd: float = 2.0
    quality_win_threshold: float = 10.0
    bad_loss_threshold: float = -5.0
    close_game_margin: int = 8
    swing_labels: tuple = ((0.20, "Season-defining"), (0.10, "Big"), (0.05, "Matters"), (0.02, "Lean"), (0.0, "Wash"))

    def with_(self, **kw):
        return replace(self, **kw)

    def to_dict(self):
        return asdict(self)


DEFAULT = Params()


# ============================================================================ data
def _local_date(iso):
    return (dt.datetime.fromisoformat(iso.replace("Z", "+00:00")) - dt.timedelta(hours=5)).date().isoformat()


def load_conferences():
    """season -> {team_id: (conf_abbr, conf_name)} for FBS."""
    out = {}
    for f in sorted(RAW.glob("standings_*.json.gz")):
        s = int(f.stem.split("_")[1].split(".")[0])
        m = {}
        for c in load(f).get("children", []):
            ents = c.get("standings", {}).get("entries", []) or [e for ch in c.get("children", []) for e in ch.get("standings", {}).get("entries", [])]
            for e in ents:
                m[e["team"]["id"]] = (c.get("abbreviation") or c.get("shortName") or c.get("name"), c.get("shortName") or c.get("name"))
        out[s] = m
    return out


def load_games():
    confs = load_conferences()
    rows, info = [], {}
    for f in sorted((RAW / "scoreboard").glob("*.json.gz")):
        s = int(f.name.split("_")[0])
        fbs = confs.get(s, {})
        for e in load(f).get("events", []):
            c = e["competitions"][0]
            comp = {x["homeAway"]: x for x in c["competitors"]}
            if "home" not in comp:
                continue
            st = c["status"]["type"]
            if st.get("name") in ("STATUS_CANCELED", "STATUS_POSTPONED"):
                continue
            ids = {}
            for k in ("home", "away"):
                tm = comp[k]["team"]
                tid = tm.get("id")
                if tm.get("abbreviation") == "TBD" or tid in (None, "-1"):
                    ids[k] = "TBD"
                    continue
                ids[k] = tid if tid in fbs else FCS
                if tid in fbs:
                    info[(s, tid)] = {"abbr": tm.get("abbreviation", ""), "city": tm.get("location", ""), "name": tm.get("name", ""),
                                      "display": tm.get("displayName", ""), "short": tm.get("abbreviation", ""),
                                      "colors": ["#" + (tm.get("color") or "333333"), "#" + (tm.get("alternateColor") or "999999")],
                                      "logo": tm.get("logo") or f"https://a.espncdn.com/i/teamlogos/ncaa/500/{tid}.png",
                                      "conf": fbs[tid][0], "conf_name": fbs[tid][1]}
            done = bool(st.get("completed"))
            note = (c.get("notes") or [{}])[0].get("headline", "") if c.get("notes") else ""
            stype = e.get("season", {}).get("type", 2)
            rank = {k: (comp[k].get("curatedRank") or {}).get("current", 99) for k in ("home", "away")}
            rows.append(dict(game_id=e["id"], season=s, kind="POST" if stype == 3 else "REG", note=note,
                             date=_local_date(c["date"]), tip_utc=c["date"], home=ids["home"], away=ids["away"],
                             hs=float(comp["home"]["score"]) if done else np.nan, as_=float(comp["away"]["score"]) if done else np.nan,
                             neutral=bool(c.get("neutralSite")), conf_game=bool(c.get("conferenceCompetition")),
                             venue=(c.get("venue") or {}).get("fullName", ""), home_rank=rank["home"], away_rank=rank["away"],
                             line=core.espn_line(c) if not done else None))
    g = pd.DataFrame(rows).drop_duplicates("game_id").sort_values(["date", "game_id"]).reset_index(drop=True)
    g = g[~((g.home == FCS) & (g.away == FCS))]
    return g, info, confs


# ============================================================================ ratings
def teams_for(confs, season):
    return sorted(confs.get(season, {})) + [FCS]


def fit(games, confs, season, p: Params = DEFAULT, through=None, _cache={}):
    key = (len(games), season, through, p.home_field, p.margin_cap, p.prior_shrink, p.prior_games, p.prior_decay_games, p.fcs_rating)
    if key in _cache:
        return _cache[key]
    teams = teams_for(confs, season)
    prior = np.zeros(len(teams))
    if season - 1 in confs:
        pr = fit(games, confs, season - 1, p)
        prior = pr.reindex(teams).fillna(pr[pr.index != FCS].quantile(0.15)).to_numpy() * (1 - p.prior_shrink)
    prior[teams.index(FCS)] = p.fcs_rating
    g = games[(games.season == season) & games.hs.notna() & (games.home != "TBD") & (games.away != "TBD")]
    if through:
        g = g[g.date <= through]
    r = core.solve_ratings(g, teams, prior, hfa=p.home_field, cap=p.margin_cap, prior_games=p.prior_games,
                           prior_decay=p.prior_decay_games, ridge=p.ridge, anchor={FCS: (p.fcs_rating, 25.0)})
    fbs = np.array([t != FCS for t in teams])
    r = r - r[fbs].mean()
    out = pd.Series(r, index=teams)
    _cache[key] = out
    return out


def p_home(d, p=DEFAULT):
    return float(core.normal_cdf(d / p.game_sd))


# ============================================================================ simulation
QF_PAIRS = [(1, (8, 9)), (4, (5, 12)), (3, (6, 11)), (2, (7, 10))]  # bracket order: SF1 = first two, SF2 = last two


def bracket_from_espn(games, season):
    """Seed -> team id from the real CFP games (ranks ESPN lists on them), or None."""
    cfp = games[(games.season == season) & (games.kind == "POST") & games.note.str.contains("College Football Playoff")]
    seeds = {}
    for r in cfp.itertuples():
        for t, rk in ((r.home, r.home_rank), (r.away, r.away_rank)):
            if t not in ("TBD", FCS) and 1 <= rk <= 12:
                seeds[int(rk)] = t
    return seeds if len(seeds) == 12 else None


@dataclass
class Sim:
    teams: list
    m: dict

    def metric(self, k):
        return self.m[k].astype(float)

    def summary(self):
        return pd.DataFrame({k: v.mean(0) for k, v in self.m.items()}, index=self.teams)


def _play_bracket(seeds_arr, tr, u, p, results_known, hosts_first_round=True):
    """seeds_arr: list of 12 team indices by seed (index 0 = seed 1). Returns reach dict per team."""
    reach = {}
    s = {k + 1: t for k, t in enumerate(seeds_arr)}
    ui = 0

    def game(a, b, home_a, key):
        nonlocal ui
        if key in results_known:
            w = results_known[key]
            ui += 1
            return w
        d = tr[a] - tr[b] + (p.home_field if home_a else 0)
        w = a if u[ui] < core.normal_cdf(d / p.game_sd) else b
        ui += 1
        return w
    r1 = {}
    for hi, lo in ((5, 12), (6, 11), (7, 10), (8, 9)):
        r1[(hi, lo)] = game(s[hi], s[lo], hosts_first_round, ("R1", s[hi], s[lo]))
    for k in range(1, 13):
        reach[s[k]] = 1
    qf = []
    for top, (a, b) in QF_PAIRS:
        opp = r1[(min(a, b), max(a, b))]
        reach[opp] = max(reach.get(opp, 0), 2)
        reach[s[top]] = max(reach.get(s[top], 0), 2)
        w = game(s[top], opp, False, ("QF", s[top], opp))
        reach[w] = 3
        qf.append(w)
    sf = []
    for a, b in ((qf[0], qf[1]), (qf[2], qf[3])):
        w = game(a, b, False, ("SF", a, b))
        reach[w] = 4
        sf.append(w)
    w = game(sf[0], sf[1], False, ("F", sf[0], sf[1]))
    reach[w] = 5
    return reach


def simulate(ratings: pd.Series, games: pd.DataFrame, confs, season, info, p: Params = DEFAULT, n=None, seed=None,
             forced: dict | None = None) -> Sim:
    S = n or p.n_sims
    rng = np.random.default_rng(p.seed if seed is None else seed)
    teams = list(ratings.index)
    idx = {t: i for i, t in enumerate(teams)}
    N = len(teams)
    r = ratings.to_numpy(float)
    cur = games[games.season == season]
    reg = cur[cur.kind == "REG"]
    done = reg[reg.hs.notna()]
    rem = reg[reg.hs.isna() & (reg.home != "TBD") & (reg.away != "TBD")]
    nplayed = np.bincount(done.home.map(idx), minlength=N) + np.bincount(done.away.map(idx), minlength=N)
    conf_of = np.array([info.get((season, t), {}).get("conf", FCS) if t != FCS else FCS for t in teams])
    clist = sorted(set(conf_of) - {FCS})
    cidx = np.array([clist.index(c) if c in clist else 0 for c in conf_of])
    sd_t = p.shock_sd / np.sqrt(1 + nplayed / p.shock_halflife_games)
    sd_t[idx[FCS]] = 0
    true_r = r[None, :] + rng.standard_normal((S, N)) * sd_t + (rng.standard_normal((S, len(clist))) * p.conference_shock_sd)[:, cidx] * (conf_of != FCS)
    h = rem.home.map(idx).to_numpy()
    a = rem.away.map(idx).to_numpy()
    hfa = np.where(rem.neutral.to_numpy(bool), 0, p.home_field)
    z = rng.standard_normal((S, len(rem)))
    noise = rng.standard_normal((S, N))
    u_b = rng.random((S, 11))
    margin = true_r[:, h] - true_r[:, a] + hfa + p.game_sd * z
    home_won = margin > 0
    if forced:
        for k, gid in enumerate(rem.game_id):
            if gid in forced:
                home_won[:, k] = forced[gid] == teams[h[k]]
    seeds_known = bracket_from_espn(games, season)
    post = cur[(cur.kind == "POST") & cur.note.str.contains("College Football Playoff")]
    known = {}
    for g in post[post.hs.notna()].itertuples():
        w = g.home if g.hs > g.as_ else g.away
        rnd = "R1" if "First Round" in g.note else "QF" if "Quarterfinal" in g.note else "SF" if "Semifinal" in g.note else "F"
        for key in ((rnd, idx.get(g.home), idx.get(g.away)), (rnd, idx.get(g.away), idx.get(g.home))):
            known[key] = idx.get(w)
    forced_post = {}
    if forced:
        for g in post.itertuples():
            if g.game_id in forced:
                rnd = "R1" if "First Round" in g.note else "QF" if "Quarterfinal" in g.note else "SF" if "Semifinal" in g.note else "F"
                for key in ((rnd, idx.get(g.home), idx.get(g.away)), (rnd, idx.get(g.away), idx.get(g.home))):
                    forced_post[key] = idx.get(forced[g.game_id])
    # base wins / conf records
    W0, L0, CW0, CL0 = (np.zeros(N) for _ in range(4))
    for g in done.itertuples():
        hi, ai = idx[g.home], idx[g.away]
        hw = g.hs > g.as_
        W0[hi if hw else ai] += 1
        L0[ai if hw else hi] += 1
        if g.conf_game:
            CW0[hi if hw else ai] += 1
            CL0[ai if hw else hi] += 1
    confg = rem.conf_game.to_numpy(bool)
    out = {k: np.zeros((S, N), bool) for k in ("cfp", "conf_title", "qf", "semis", "final", "title")}
    out["wins"] = np.zeros((S, N))
    fbs = np.array([t != FCS for t in teams])
    for s_ in range(S):
        hw = home_won[s_]
        W, CW, CL = W0.copy(), CW0.copy(), CL0.copy()
        win = np.where(hw, h, a)
        los = np.where(hw, a, h)
        np.add.at(W, win, 1)
        np.add.at(CW, win[confg], 1)
        np.add.at(CL, los[confg], 1)
        out["wins"][s_] = W
        tr = true_r[s_]
        if seeds_known:
            seeds_arr = [idx[seeds_known[k]] for k in range(1, 13)]
            champs = []
        else:
            champs = []
            cpct = CW / np.maximum(CW + CL, 1)
            for ci, c in enumerate(clist):
                mem = np.where((conf_of == c) & fbs)[0]
                if c in ("ind", "IND", "FBS Independents") or len(mem) < 6:
                    continue
                best = mem[np.lexsort((-tr[mem], -cpct[mem]))][0]
                champs.append(best)
                out["conf_title"][s_, best] = True
            resume = tr + p.resume_win_weight * (W - (W + L0) * 0.5) / 3 + noise[s_] * p.committee_sd
            resume[~fbs] = -99
            order = list(np.argsort(-resume))
            top5 = sorted(champs, key=lambda t: order.index(t))[:5]
            field = list(top5)
            for t in order:
                if len(field) == 12:
                    break
                if t not in field:
                    field.append(t)
            seeds_arr = sorted(field, key=lambda t: order.index(t))
        res = dict(known)
        res.update(forced_post)
        reach = _play_bracket(seeds_arr, tr, u_b[s_], p, res)
        for t, rr in reach.items():
            out["cfp"][s_, t] = True
            out["qf"][s_, t] |= rr >= 2
            out["semis"][s_, t] |= rr >= 3
            out["final"][s_, t] |= rr >= 4
            out["title"][s_, t] |= rr >= 5
    return Sim(teams, out)


# ============================================================================ units
UNITS = {
    "ypp": (lambda d: d.YDS / d.PLAYS.clip(lower=1), True),
    "pass": (lambda d: d.YPA, True),
    "rush": (lambda d: d.YPC, True),
    "third": (lambda d: 100 * d.TD3 / d.TA3.clip(lower=1), True),
    "turnovers": (lambda d: d.TO, False),
}
UNIT_TITLES = {"ypp": "Offense vs defense (yards per play)", "pass": "Passing game", "rush": "Run game",
               "third": "Third downs", "turnovers": "Ball security"}
PHRASES = {
    "ypp": ("{o} moves the ball better than {d} gets stops.", "{d} gets stops better than {o} moves the ball."),
    "pass": ("{o} throws it better than {d} covers.", "{d} covers better than {o} throws it."),
    "rush": ("{o} runs it better than {d} stops the run.", "{d} stops the run better than {o} runs it."),
    "third": ("{o} converts third downs better than {d} gets off the field.", "{d} gets off the field better than {o} converts."),
    "turnovers": ("{o} protects the ball better than {d} takes it away.", "{d} takes the ball away better than {o} protects it."),
}


def _num(x):
    try:
        return float(x)
    except (TypeError, ValueError):
        return np.nan


def load_box(ids, season_teams):
    rows = []
    for gid in ids:
        pth = RAW / "summary" / f"{gid}.json.gz"
        if not pth.exists():
            continue
        tms = load(pth).get("boxscore", {}).get("teams", [])
        if len(tms) != 2:
            continue
        st = []
        for t in tms:
            s = {x["name"]: x.get("displayValue") for x in t.get("statistics", [])}
            td = str(s.get("thirdDownEff") or "0-0").split("-")
            ca = str(s.get("completionAttempts") or "0/0").replace("-", "/").split("/")
            ra = _num(s.get("rushingAttempts"))
            pa = _num(ca[1]) if len(ca) > 1 else np.nan
            tid = t["team"]["id"]
            st.append(dict(team=tid if tid in season_teams else FCS, YDS=_num(s.get("totalYards")), YPA=_num(s.get("yardsPerPass")),
                           YPC=_num(s.get("yardsPerRushAttempt")), TO=_num(s.get("turnovers")), TD3=_num(td[0]),
                           TA3=_num(td[1]) if len(td) > 1 else np.nan, PLAYS=(ra if ra == ra else 0) + (pa if pa == pa else 0)))
        for i in (0, 1):
            rows.append({"game_id": gid, **st[i], "opp": st[1 - i]["team"]})
    return pd.DataFrame(rows)


# ============================================================================ payload
SPORT_REG = {"key": "cfb", "label": "College Football", "unit": "pts", "hfa_label": "home field", "draws": False,
             "metrics": [["cfp", "Make the CFP"], ["conf_title", "Win conference"], ["semis", "Reach CFP semifinal"],
                         ["title", "Win national title"]],
             "standings_cols": [["w", "W"], ["l", "L"], ["cw", "Conf W"], ["cl", "Conf L"], ["rating", "Rating"], ["cfp", "CFP"], ["title", "Title"]],
             "spread_edge": True, "total_lean": 4, "injury_source": None, "off_word": "offense", "def_word": "defense",
             "side_word": "When", "side_suffix": "has the ball", "no_stakes": "A bowl outside the playoff: no CFP or title odds ride on it. The model line and matchup data still apply."}


def standings_rows(games, season, info, ratings, summ, confs):
    g = games[(games.season == season) & (games.kind == "REG") & games.hs.notna()]
    rec = {t: [0, 0, 0, 0] for t in ratings.index}
    for r in g.itertuples():
        hw = r.hs > r.as_
        for t, won in ((r.home, hw), (r.away, not hw)):
            if t in rec:
                rec[t][0 if won else 1] += 1
                if r.conf_game:
                    rec[t][2 if won else 3] += 1
    out = {}
    for t in ratings.index:
        if t == FCS:
            continue
        c = info[(season, t)]["conf_name"]
        out.setdefault(c, []).append({"team": t, "name": info[(season, t)]["display"], "w": rec[t][0], "l": rec[t][1],
                                      "cw": rec[t][2], "cl": rec[t][3], "rating": float(ratings[t]),
                                      "cfp": float(summ.loc[t, "cfp"]), "title": float(summ.loc[t, "title"])})
    for c in out:
        out[c].sort(key=lambda x: (-(x["cw"] / max(1, x["cw"] + x["cl"])), -x["w"], -x["rating"]))
    return dict(sorted(out.items(), key=lambda kv: -np.mean([x["rating"] for x in kv[1]])))


def build_payload(date: str, p: Params = DEFAULT, season: int = 2026, n_sims=None, n_pairs=None, days: int = 50) -> dict:
    games, info, confs = load_games()
    ratings = fit(games, confs, season, p)
    teams = list(ratings.index)
    cur = games[games.season == season]
    end = (pd.Timestamp(date) + pd.Timedelta(days=days)).strftime("%Y-%m-%d")
    slate = cur[cur.hs.isna() & (cur.date >= date) & (cur.date <= end) & (cur.home != "TBD") & (cur.away != "TBD")
                & (cur.home != FCS) & (cur.away != FCS)].copy()
    post_mode = bracket_from_espn(games, season) is not None
    sport = dict(SPORT_REG)
    if post_mode:
        sport["metrics"] = [["title", "Win national title"], ["final", "Reach title game"], ["semis", "Reach semifinal"], ["qf", "Reach quarterfinal"]]
        sport["standings_cols"] = [["w", "W"], ["l", "L"], ["rating", "Rating"], ["cfp", "CFP"], ["title", "Title"]]
    sim = simulate(ratings, games, confs, season, info, p, n_sims)
    summ = sim.summary()
    done_cur = cur[cur.hs.notna()]
    box = load_box(done_cur.game_id.tolist(), set(teams))
    units = core.unit_ratings(box, teams, UNITS) if len(box) else None
    tape = core.tale_of_the_tape(done_cur[(done_cur.home != "TBD")], teams, ratings, p.home_field, p.game_sd,
                                 p.quality_win_threshold, p.bad_loss_threshold, close=p.close_game_margin)
    pts = core.unit_ratings(done_cur.assign(team=done_cur.home, opp=done_cur.away, PF=done_cur.hs).pipe(
        lambda d: pd.concat([d, done_cur.assign(team=done_cur.away, opp=done_cur.home, PF=done_cur.as_)])), teams,
        {"pts": (lambda d: d.PF, True)})
    tape["ppg_off"], tape["ppg_def"] = pts.pts_off_raw, pts.pts_def_raw
    tape["ppg_off_pct"], tape["ppg_def_pct"] = pts.pts_off_pct, pts.pts_def_pct
    fbs_rank = ratings.drop(FCS).rank(ascending=False, method="min")
    allg = games[games.hs.notna()]
    rec = {}
    for r in done_cur[done_cur.kind == "REG"].itertuples():
        for t, won in ((r.home, r.hs > r.as_), (r.away, r.as_ > r.hs)):
            rec.setdefault(t, [0, 0])[0 if won else 1] += 1
    inj_rep = None
    payload = []
    for r in slate.itertuples():
        home, away = r.home, r.away
        hfa = 0 if r.neutral else p.home_field
        d = ratings[home] - ratings[away] + hfa
        ph = p_home(d, p)
        lg = float(done_cur[["hs", "as_"]].stack().mean())
        tot = 2 * lg + pts.loc[home, "pts_off_adj"] + pts.loc[away, "pts_def_adj"] + pts.loc[away, "pts_off_adj"] + pts.loc[home, "pts_def_adj"]
        model = {"margin_home": float(d), "p_home": ph, "total": float(tot), "spread_home": -round(d * 2) / 2,
                 "ml_home": core.prob_to_american(ph), "ml_away": core.prob_to_american(1 - ph), "hca": hfa,
                 "ratings": {"home": float(ratings[home]), "away": float(ratings[away])}}
        odds = core.describe_odds(info[(season, home)]["abbr"], info[(season, away)]["abbr"], r.line)
        odds["model"] = model
        is_cfp = "College Football Playoff" in (r.note or "")
        if post_mode and not is_cfp:
            stakes = None
        else:
            A = simulate(ratings, games, confs, season, info, p, n_pairs or p.n_pairs, forced={r.game_id: home})
            B = simulate(ratings, games, confs, season, info, p, n_pairs or p.n_pairs, forced={r.game_id: away})
            stakes = {m: core.summarize_swing(A.metric(m), B.metric(m), teams, home, away, p.swing_labels) for m, _ in sport["metrics"]}
            for m in stakes:  # display abbreviations
                for o in stakes[m]["others"]:
                    o["team"] = info.get((season, o["team"]), {}).get("abbr", o["team"])

        def block(t, rank):
            i = info[(season, t)]
            w, l = rec.get(t, [0, 0])
            return {"abbr": i["abbr"], "short": (f"#{rank} " if rank < 26 else "") + i["abbr"], "city": i["city"], "name": i["name"],
                    "colors": i["colors"], "logo": i["logo"], "record": f"{w}-{l}",
                    "line2": f"our #{int(fbs_rank[t])}" + (f" · CFP seed {rank}" if is_cfp and rank < 13 else f" · AP/CFP #{rank}" if rank < 26 else ""),
                    "place": i["conf_name"]}

        def so(t):
            x = summ.loc[t]
            return {"exp": float(x.wins), "exp_label": "exp. wins", **{m: float(x[m]) for m in summ.columns if m != "wins"}}
        A_, H_ = info[(season, away)]["abbr"], info[(season, home)]["abbr"]
        if stakes:  # re-key by display abbreviation
            stakes = {m: {**{k: v for k, v in s_.items() if k not in (home, away)}, A_: s_[away], H_: s_[home]} for m, s_ in stakes.items()}
        tape_spec = [("rating", "Our rating", "pts vs avg FBS team", "signed1", True),
                     ("ppg_off", "Scoring offense", "pts/game (adj.)", "f1", True), ("ppg_def", "Scoring defense", "pts/game allowed (adj.)", "f1", False),
                     ("record_strength_rank", "Record strength", "FBS rank", "rank", False),
                     ("schedule_strength_rank", "Schedule strength", "FBS rank", "rank", False),
                     ("sov_rank", "Strength of victory", "FBS rank", "rank", False),
                     ("quality_wins", "Quality wins", "vs top-25ish (≥ +10)", "int", True), ("bad_losses", "Bad losses", "vs ≤ −5", "int", False),
                     ("close", "One-score games", "record, ≤8 pts", "rec", True)]
        tp = tape_rows(tape.rename(index=lambda t: info.get((season, t), {}).get("abbr", t)), A_, H_, tape_spec)
        un = None
        if units is not None:
            uu = units.rename(index=lambda t: info.get((season, t), {}).get("abbr", t))
            fmt = lambda u, v: {"ypp": f"{v:.2f} yds/play", "pass": f"{v:.1f} yds/att", "rush": f"{v:.1f} yds/carry",
                                "third": f"{v:.0f}% 3rd", "turnovers": f"{v:.2f} TO/gm"}[u]
            un = {"away_ball": unit_cards(uu, A_, H_, None, UNIT_TITLES, PHRASES, None, 0, fmt),
                  "home_ball": unit_cards(uu, H_, A_, None, UNIT_TITLES, PHRASES, None, 0, fmt)}
        names = {t: info.get((season, t), {}).get("abbr", t) for t in teams}
        com = core.common_opponents(done_cur[(done_cur.home != FCS) & (done_cur.away != FCS)], away, home, names)
        h2h = core.head_to_head(allg, away, home)
        for x in h2h:
            x["home"], x["away"] = info.get((x["season"], x["home"]), {}).get("abbr", x["home"]), info.get((x["season"], x["away"]), {}).get("abbr", x["away"])
        payload.append({"game_id": r.game_id, "date": r.date, "tip_utc": r.tip_utc, "venue": r.venue, "neutral": bool(r.neutral),
                        "tag": (r.note or ("Conference game" if r.conf_game else "Non-conference"))[:60], "tag2": (r.note or "")[:40],
                        "kicker": (r.note or "Regular season"),
                        "away": block(away, r.away_rank), "home": block(home, r.home_rank), "odds": odds,
                        "season_odds": {"away": so(away), "home": so(home)}, "stakes": stakes, "tape": tp, "units": un,
                        "common": com, "h2h": h2h})
    payload.sort(key=lambda x: (0 if "Playoff" in x["tag"] else 1, x["tip_utc"]))
    meta = {"sport": sport, "season": season, "season_label": str(season), "date": date,
            "results_through": done_cur.date.max(), "n_sims": n_sims or p.n_sims, "n_pairs": n_pairs or p.n_pairs,
            "params": {k: v for k, v in p.to_dict().items() if not isinstance(v, (dict, tuple))},
            "standings": standings_rows(games, season, info, ratings, summ, confs),
            "standings_title": "Conferences · our rating, CFP and title odds", "standings_focus": True,
            "power": [{"team": info[(season, t)]["abbr"], "name": info[(season, t)]["display"], "rating": float(v)}
                      for t, v in ratings.drop(FCS).sort_values(ascending=False).head(25).items()],
            "mode": "postseason" if post_mode else "regular",
            "how": [
                "Power rating: weighted ridge least squares on final margins capped at ±28, home field +2.5, prior = last season's rating shrunk 35% (transfer portal) worth 4 games at kickoff and fading fast (exp(−n/3)). FCS opponents share one anchored pseudo-team.",
                ("Postseason mode: the real 12-team bracket from ESPN (seeds as listed). First round at the higher seed, quarterfinals on are neutral. Every remaining playoff game is simulated from the ratings, game SD 15.5 pts. Non-playoff bowls are neutral one-offs with no playoff stakes."
                 if post_mode else
                 "Regular season: every remaining game is simulated (game SD 15.5). Conference champion = best conference record, rating as the tiebreak. CFP field = the 5 best-ranked champions + 7 at-large by a committee proxy (rating + 3 × strength of record + noise), seeded 1–12."),
                "Swing = paired simulations with the same seed and this game forced each way; ± is the 95% margin of error.",
                "Blind spots: results only. Opt-outs, coaching changes and bowl motivation are not modelled; college has no league-wide injury report.",
            ]}
    return {"meta": meta, "games": payload}


def validate(seasons=(2022, 2023, 2024, 2025), p: Params = DEFAULT):
    from pate.validate import game_level
    games, info, confs = load_games()
    g = games[(games.home != FCS) & (games.away != FCS) & (games.home != "TBD") & (games.away != "TBD")]
    def prob(row, r):
        return p_home(r.get(row.home, 0) - r.get(row.away, 0) + (0 if row.neutral else p.home_field), p), 0.0
    v = game_level(g, list(seasons), lambda s, thr: fit(games, confs, s, p, thr), prob, start_days=21, step=7, kinds=("REG", "POST"))
    v["seasons"] = f"{seasons[0]}–{seasons[-1]} FBS vs FBS, refit weekly"
    return v
