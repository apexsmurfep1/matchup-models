"""
NHL on the results-based engine (same methodology as nfl-matchup / nba-matchup).

  power rating -> Monte Carlo season with persistent shocks -> NHL standings
  (points, RW, ROW, W, goal diff) -> division/wild-card bracket, best-of-7 ->
  paired swing sims.

Hockey-specific choices (all in `Params`):
  * Margins are GOALS, capped at +/-3 before fitting (empty-net goals and
    blowouts carry little extra signal). Home ice is a fixed goal edge.
  * A simulated game is a normal margin; |margin| < ot_band goes to overtime /
    shootout, where the better team wins slightly more than half (ot_edge).
    OT/SO losers get the loser point.
  * Playoffs: top 3 in each division + 2 wild cards per conference; the
    division winner with more points meets WC2. Bracket fixed within each
    division, 2-2-1-1-1, better record hosts.
  * Injury layer: ESPN's league injury list. Status -> P(miss): Injured
    Reserve / Out 1.0, Day-To-Day 0.5. Production share from this season's box
    scores (skaters: TOI 50%, points 30%, shots 20%; goalies: share of starts x
    goalie_weight). Rating adj = -goals_per_share * sum p_miss * share * (1 - priced),
    where priced = games already missed / team games (no double counting).
"""
from __future__ import annotations

import datetime as dt
from dataclasses import dataclass, field, asdict, replace
from pathlib import Path

import numpy as np
import pandas as pd

from pate.espn import ROOT, load, dates
from pate import core

RAW = ROOT / "nhl" / "raw"
ALIAS = {"ARI": "UTA", "UTAH": "UTA"}
DIVISIONS = {
    "Atlantic": ["BOS", "BUF", "DET", "FLA", "MTL", "OTT", "TB", "TOR"],
    "Metropolitan": ["CAR", "CBJ", "NJ", "NYI", "NYR", "PHI", "PIT", "WSH"],
    "Central": ["CHI", "COL", "DAL", "MIN", "NSH", "STL", "UTA", "WPG"],
    "Pacific": ["ANA", "CGY", "EDM", "LA", "SEA", "SJ", "VAN", "VGK"],
}
CONF = {"Atlantic": "East", "Metropolitan": "East", "Central": "West", "Pacific": "West"}
TEAMS = sorted(t for v in DIVISIONS.values() for t in v)
IDX = {t: i for i, t in enumerate(TEAMS)}
N = len(TEAMS)
DIV_OF = {t: d for d, v in DIVISIONS.items() for t in v}
CONF_OF = {t: CONF[DIV_OF[t]] for t in TEAMS}
CONF_IDX = np.array([0 if CONF_OF[t] == "East" else 1 for t in TEAMS])
DIV_IDX = np.array([list(DIVISIONS).index(DIV_OF[t]) for t in TEAMS])
HOME_PATTERN = np.array([1, 1, 0, 0, 1, 0, 1], bool)


@dataclass(frozen=True)
class Params:
    home_ice: float = 0.15          # goals; calibrated 2022-25 (4,500 out-of-sample games)
    margin_cap: float = 2.0         # calibrated
    prior_shrink: float = 0.20      # calibrated
    prior_games: float = 25.0       # hockey results are noisy: the prior stays worth ~10 games at n=30
    prior_decay_games: float = 35.0
    ridge: float = 0.05
    game_sd: float = 2.2            # goals; calibrated
    ot_band: float = 0.62           # |margin| below this -> OT/SO (~23% of games, the NHL rate)
    ot_edge: float = 0.5            # OT win prob = Phi(ot_edge * (r_h - r_a + hfa) / game_sd ... ) toward 50/50
    shock_sd: float = 0.30
    shock_halflife_games: float = 20.0
    conference_shock_sd: float = 0.05
    n_sims: int = 6000
    n_pairs: int = 800
    seed: int = 20261210
    quality_win_threshold: float = 0.30
    bad_loss_threshold: float = -0.30
    close_game_margin: int = 1
    injury_out_prob: dict = field(default_factory=lambda: {"injured reserve": 1.0, "out": 1.0, "day-to-day": 0.5,
                                                           "suspension": 1.0, "": 0.0})
    goals_per_share: float = 1.5     # goals per 100% of team production missing (not yet calibrated)
    goalie_weight: float = 0.22
    early_games: int = 15
    injury_unit_penalty: float = 30.0
    swing_labels: tuple = ((0.15, "Season-defining"), (0.08, "Big"), (0.04, "Matters"), (0.02, "Lean"), (0.0, "Wash"))

    def with_(self, **kw):
        return replace(self, **kw)

    def to_dict(self):
        return asdict(self)


DEFAULT = Params()


# ============================================================================ data
def _local_date(iso: str) -> str:
    t = dt.datetime.fromisoformat(iso.replace("Z", "+00:00")) - dt.timedelta(hours=5)
    return t.date().isoformat()


def load_games() -> tuple[pd.DataFrame, dict]:
    rows, info = [], {}
    for f in sorted((RAW / "scoreboard").glob("*.json.gz")):
        for e in load(f).get("events", []):
            c = e["competitions"][0]
            comp = {x["homeAway"]: x for x in c["competitors"]}
            if "home" not in comp:
                continue
            st = c["status"]["type"]
            if st.get("name") in ("STATUS_POSTPONED", "STATUS_CANCELED"):
                continue
            h, a = (ALIAS.get(comp[k]["team"]["abbreviation"], comp[k]["team"]["abbreviation"]) for k in ("home", "away"))
            if h not in IDX or a not in IDX:
                continue
            for k, t in (("home", h), ("away", a)):
                tm = comp[k]["team"]
                info[t] = {"city": tm.get("location", ""), "name": tm.get("name", ""), "id": tm.get("id"),
                           "colors": ["#" + (tm.get("color") or "333333"), "#" + (tm.get("alternateColor") or "999999")],
                           "logo": f"https://a.espncdn.com/i/teamlogos/nhl/500/{tm['abbreviation'].lower()}.png"}
            done = bool(st.get("completed"))
            sd = st.get("shortDetail", "")
            rows.append(dict(game_id=e["id"], season=e["season"]["year"] - 1, kind={2: "REG", 3: "POST"}.get(e["season"]["type"], "PRE"),
                             date=_local_date(c["date"]), tip_utc=c["date"], home=h, away=a,
                             hs=float(comp["home"]["score"]) if done else np.nan,
                             as_=float(comp["away"]["score"]) if done else np.nan,
                             ot="SO" if "SO" in sd else "OT" if "OT" in sd else "", neutral=bool(c.get("neutralSite")),
                             venue=(c.get("venue") or {}).get("fullName", ""), line=core.espn_line(c) if not done else None,
                             time=(st.get("shortDetail") if not done else "")))
    g = pd.DataFrame(rows)
    g = g[g.kind != "PRE"].drop_duplicates("game_id").sort_values(["date", "game_id"]).reset_index(drop=True)
    return g, info


def _toi(s):
    try:
        m, sec = str(s).split(":")
        return int(m) + int(sec) / 60
    except ValueError:
        return 0.0


def load_box(game_ids) -> tuple[pd.DataFrame, pd.DataFrame]:
    tg, pl = [], []
    for gid in game_ids:
        p = RAW / "summary" / f"{gid}.json.gz"
        if not p.exists():
            continue
        b = load(p).get("boxscore", {})
        tms = b.get("teams", [])
        if len(tms) != 2:
            continue
        st = []
        for t in tms:
            s = {x["name"]: x.get("displayValue") for x in t.get("statistics", [])}
            f = lambda k: float(s.get(k) or 0)
            st.append(dict(team=ALIAS.get(t["team"]["abbreviation"], t["team"]["abbreviation"]), SOG=f("shotsTotal"),
                           PPG=f("powerPlayGoals"), PPO=f("powerPlayOpportunities"), FOW=f("faceoffsWon"),
                           FOP=f("faceoffPercent"), HIT=f("hits"), BLK=f("blockedShots"), GV=f("giveaways"),
                           TK=f("takeaways"), PIM=f("penaltyMinutes")))
        for i in (0, 1):
            me, op = st[i], st[1 - i]
            tg.append({"game_id": gid, **me, "opp": op["team"], **{"o_" + k: v for k, v in op.items() if k != "team"}})
        for team in b.get("players", []):
            ab = ALIAS.get(team["team"]["abbreviation"], team["team"]["abbreviation"])
            for grp in team.get("statistics", []):
                keys = grp.get("keys", [])
                for a in grp.get("athletes", []):
                    v = dict(zip(keys, a.get("stats", [])))
                    ath = a.get("athlete", {})
                    pos = grp.get("name", "")
                    row = dict(game_id=gid, team=ab, pid=ath.get("id"), name=ath.get("displayName"),
                               pos="G" if pos == "goalies" else "D" if pos == "defenses" else "F",
                               jersey=ath.get("jersey", ""), toi=_toi(v.get("timeOnIce")),
                               g=float(v.get("goals") or 0), a=float(v.get("assists") or 0),
                               s=float(v.get("shotsTotal") or 0), pm=v.get("plusMinus"),
                               sa=float(v.get("shotsAgainst") or 0), sv=float(v.get("saves") or 0),
                               ga=float(v.get("goalsAgainst") or 0))
                    if row["toi"] > 0:
                        pl.append(row)
    return pd.DataFrame(tg), pd.DataFrame(pl)


def load_injuries() -> pd.DataFrame:
    p = RAW / "injuries.json.gz"
    if not p.exists():
        return pd.DataFrame(columns=["team", "name", "status", "reason", "date"])
    js = load(p)
    rows = []
    name_to_abbr = {}
    for t in js.get("injuries", []):
        for inj in t.get("injuries", []):
            ath = inj.get("athlete", {})
            tm = (ath.get("team") or {}).get("abbreviation")
            rows.append(dict(team_name=t.get("displayName"), team=ALIAS.get(tm, tm), name=ath.get("displayName"),
                             status=(inj.get("status") or "").strip(), reason=(inj.get("details") or {}).get("type")
                             or inj.get("shortComment") or "", date=(inj.get("date") or "")[:10],
                             pos=((ath.get("position") or {}).get("abbreviation") or "")))
    return pd.DataFrame(rows)


# ============================================================================ ratings
def fit(games: pd.DataFrame, season: int, p: Params = DEFAULT, through: str | None = None,
        _cache: dict = {}) -> pd.Series:
    key = (len(games), season, through, p.home_ice, p.margin_cap, p.prior_shrink, p.prior_games, p.prior_decay_games)
    if key in _cache:
        return _cache[key]
    prev = games[(games.season == season - 1) & (games.kind == "REG") & games.hs.notna()]
    if len(prev) > 200:
        prior = fit(games, season - 1, p).to_numpy() * (1 - p.prior_shrink)
    else:
        prior = np.zeros(N)
    g = games[(games.season == season) & (games.kind == "REG") & games.hs.notna()]
    if through:
        g = g[g.date <= through]
    r = core.solve_ratings(g, TEAMS, prior, hfa=p.home_ice, cap=p.margin_cap, prior_games=p.prior_games,
                           prior_decay=p.prior_decay_games, ridge=p.ridge)
    out = pd.Series(r, index=TEAMS, name="rating")
    _cache[key] = out
    return out


def p_home_win(d: float, p: Params = DEFAULT) -> tuple[float, float]:
    """d = r_h - r_a + hfa (goals). Returns (P(home wins incl OT/SO), P(goes to OT))."""
    pr_h = 1 - core.normal_cdf((p.ot_band - d) / p.game_sd)
    pr_a = core.normal_cdf((-p.ot_band - d) / p.game_sd)
    p_ot = 1 - pr_h - pr_a
    p_otw = core.normal_cdf(p.ot_edge * d / 1.0)
    return float(pr_h + p_ot * p_otw), float(p_ot)


# ============================================================================ standings
def rank_teams(teams: list[int], pts, rw, row, w, gd, rng) -> list[int]:
    key = lambda t: (-pts[t], -rw[t], -row[t], -w[t], -gd[t], rng.random())
    return sorted(teams, key=key)


def seeds_for(pts, rw, row, w, gd, rng):
    """Returns per conference the 8 playoff teams as dict with bracket, plus division ranks."""
    out = {}
    div_rank = {}
    for c, divs in (("East", ["Atlantic", "Metropolitan"]), ("West", ["Central", "Pacific"])):
        tops, rest = {}, []
        for d in divs:
            r = rank_teams([IDX[t] for t in DIVISIONS[d]], pts, rw, row, w, gd, rng)
            for k, t in enumerate(r):
                div_rank[t] = k + 1
            tops[d] = r[:3]
            rest += r[3:]
        wc = rank_teams(rest, pts, rw, row, w, gd, rng)[:2]
        d1, d2 = divs
        w1, w2 = tops[d1][0], tops[d2][0]
        best, other = (d1, d2) if rank_teams([w1, w2], pts, rw, row, w, gd, rng)[0] == w1 else (d2, d1)
        out[c] = {"pairs": [(tops[best][0], wc[1]), (tops[best][1], tops[best][2]),
                            (tops[other][0], wc[0]), (tops[other][1], tops[other][2])],
                  "wc": wc, "tops": tops}
    return out, div_rank


# ============================================================================ simulation
@dataclass
class Sim:
    pts: np.ndarray
    playoffs: np.ndarray
    div_title: np.ndarray
    presidents: np.ndarray
    reached: np.ndarray   # 1 R1, 2 R2, 3 conf final, 4 cup final, 5 champion

    def metric(self, m):
        return {"playoffs": self.playoffs, "division": self.div_title, "presidents": self.presidents,
                "second_round": self.reached >= 2, "conf_final": self.reached >= 3, "final": self.reached >= 4,
                "champion": self.reached >= 5, "points": self.pts}[m].astype(float)

    def summary(self):
        return pd.DataFrame({m: self.metric(m).mean(0) for m in
                             ("points", "playoffs", "division", "presidents", "second_round", "conf_final", "final",
                              "champion")}, index=TEAMS)


def _series(tr, hi, lo, u, p):
    d = tr[hi] - tr[lo]
    wins = 0
    for k in range(7):
        hfa = p.home_ice if HOME_PATTERN[k] else -p.home_ice
        ph, _ = p_home_win(d + hfa, p)
        wins += u[k] < ph
        if wins == 4 or (k + 1 - wins) == 4:
            break
    return hi if wins == 4 else lo


def simulate(ratings: pd.Series, sched: pd.DataFrame, p: Params = DEFAULT, n: int | None = None,
             seed: int | None = None, forced: dict | None = None, playoffs: bool = True) -> Sim:
    S = n or p.n_sims
    rng = np.random.default_rng(p.seed if seed is None else seed)
    r = ratings.reindex(TEAMS).to_numpy(float)
    done = sched[sched.hs.notna()]
    rem = sched[sched.hs.isna()]
    nplayed = np.bincount(done.home.map(IDX), minlength=N) + np.bincount(done.away.map(IDX), minlength=N)
    h = rem.home.map(IDX).to_numpy()
    a = rem.away.map(IDX).to_numpy()
    hfa = np.where(rem.neutral.to_numpy(bool), 0.0, p.home_ice)
    sd_t = p.shock_sd / np.sqrt(1 + nplayed / p.shock_halflife_games)
    true_r = r[None, :] + rng.standard_normal((S, N)) * sd_t + (rng.standard_normal((S, 2)) * p.conference_shock_sd)[:, CONF_IDX]
    z = rng.standard_normal((S, len(rem)))
    u_ot = rng.random((S, len(rem)))
    u_po = rng.random((S, 15, 7))
    sub = rng.integers(0, 2**31 - 1, S)
    d = true_r[:, h] - true_r[:, a] + hfa[None, :]
    m = d + p.game_sd * z
    ot = np.abs(m) < p.ot_band
    otw_home = u_ot < core.normal_cdf(p.ot_edge * d)
    home_won = np.where(ot, otw_home, m > 0)
    if forced:
        for k, gid in enumerate(rem.game_id):
            if gid in forced:
                home_won[:, k] = forced[gid] == TEAMS[h[k]]
    gdiff = np.where(ot, np.where(home_won, 1, -1), np.round(np.clip(m, -6, 6)))
    gdiff = np.where(~ot & (gdiff == 0), np.where(home_won, 1, -1), gdiff)
    gdiff = np.where(home_won, np.abs(gdiff), -np.abs(gdiff))
    # base from completed games
    P0, RW0, ROW0, W0, GD0 = (np.zeros(N) for _ in range(5))
    for r_ in done.itertuples():
        hi, ai = IDX[r_.home], IDX[r_.away]
        hw = r_.hs > r_.as_
        win, los = (hi, ai) if hw else (ai, hi)
        P0[win] += 2
        W0[win] += 1
        if r_.ot:
            P0[los] += 1
            if r_.ot == "OT":
                ROW0[win] += 1
        else:
            RW0[win] += 1
            ROW0[win] += 1
        GD0[hi] += r_.hs - r_.as_
        GD0[ai] -= r_.hs - r_.as_
    PTS = np.zeros((S, N))
    PO = np.zeros((S, N), bool)
    DIV = np.zeros((S, N), bool)
    PRES = np.zeros((S, N), bool)
    REACH = np.zeros((S, N), np.int8)
    for s in range(S):
        hw, o, gd_ = home_won[s], ot[s], gdiff[s]
        win = np.where(hw, h, a)
        los = np.where(hw, a, h)
        pts, w, rw, row, gd = P0.copy(), W0.copy(), RW0.copy(), ROW0.copy(), GD0.copy()
        np.add.at(pts, win, 2)
        np.add.at(w, win, 1)
        np.add.at(pts, los[o], 1)
        np.add.at(rw, win[~o], 1)
        np.add.at(row, win, 1)  # simulated OT counted as ROW (shootout share is small)
        np.add.at(gd, h, gd_)
        np.add.at(gd, a, -gd_)
        PTS[s] = pts
        srng = np.random.default_rng(sub[s])
        seeds, _ = seeds_for(pts, rw, row, w, gd, srng)
        allr = rank_teams(list(range(N)), pts, rw, row, w, gd, srng)
        PRES[s, allr[0]] = True
        for c in seeds.values():
            for d_, tops in c["tops"].items():
                DIV[s, tops[0]] = True
            for x, y in c["pairs"]:
                PO[s, [x, y]] = True
        if not playoffs:
            continue
        tr = true_r[s]
        REACH[s, PO[s]] = 1
        order = {t: k for k, t in enumerate(allr)}
        champs = []
        ui = 0
        for c in ("East", "West"):
            prs = seeds[c]["pairs"]
            r1 = []
            for x, y in prs:
                hi, lo = (x, y) if order[x] < order[y] else (y, x)
                wv = _series(tr, hi, lo, u_po[s, ui], p); ui += 1
                REACH[s, wv] = 2
                r1.append(wv)
            r2 = []
            for x, y in ((r1[0], r1[1]), (r1[2], r1[3])):
                hi, lo = (x, y) if order[x] < order[y] else (y, x)
                wv = _series(tr, hi, lo, u_po[s, ui], p); ui += 1
                REACH[s, wv] = 3
                r2.append(wv)
            x, y = r2
            hi, lo = (x, y) if order[x] < order[y] else (y, x)
            wv = _series(tr, hi, lo, u_po[s, ui], p); ui += 1
            REACH[s, wv] = 4
            champs.append(wv)
        x, y = champs
        hi, lo = (x, y) if order[x] < order[y] else (y, x)
        REACH[s, _series(tr, hi, lo, u_po[s, ui], p)] = 5
    return Sim(PTS, PO, DIV, PRES, REACH)


# ============================================================================ units & players
UNITS = {
    "scoring": (lambda d: d.GF, True),
    "shots": (lambda d: d.SOG, True),
    "finishing": (lambda d: 100 * d.GF / d.SOG.clip(lower=1), True),
    "power_play": (lambda d: 100 * d.PPG / d.PPO.clip(lower=1), True),
    "faceoffs": (lambda d: d.FOP, True),
}
UNIT_TITLES = {"scoring": "Offense vs defense (goals)", "shots": "Shot volume", "finishing": "Finishing vs goaltending",
               "power_play": "Power play vs penalty kill", "faceoffs": "Faceoffs"}
PHRASES = {
    "scoring": ("{o} scores more than {d} usually allows.", "{d} keeps the puck out better than {o} scores."),
    "shots": ("{o} generates more shots than {d} usually gives up.", "{d} suppresses shots better than {o} creates them."),
    "finishing": ("{o} finishes better than {d}'s goaltending stops.", "{d}'s goaltending stops more than {o} usually finishes."),
    "power_play": ("{o}'s power play beats {d}'s penalty kill.", "{d}'s penalty kill beats {o}'s power play."),
    "faceoffs": ("{o} wins more draws than {d}.", "{d} wins more draws than {o}."),
}
UNIT_GROUPS = {"scoring": (["Forwards", "Defense"], ["Defense", "Goalies"]), "shots": (["Forwards"], ["Defense"]),
               "finishing": (["Forwards"], ["Goalies"]), "power_play": (["Forwards", "Defense"], ["Forwards", "Defense"]),
               "faceoffs": (["Forwards"], ["Forwards"])}
GROUP = {"F": "Forwards", "D": "Defense", "G": "Goalies"}


def players_table(pl: pd.DataFrame, games: pd.DataFrame, p: Params = DEFAULT):
    """Lineup (last 10 games), production shares (early season), games missed."""
    gd = games.set_index("game_id").date
    pl = pl.assign(date=pl.game_id.map(gd), pts=pl.g + pl.a)
    rot, prod = [], []
    for t, d in pl.groupby("team"):
        ds = sorted(d.date.unique())
        n = len(ds)
        early = d[d.date <= ds[min(p.early_games, n) - 1]]
        sk = early[early.pos != "G"].groupby(["pid", "name", "pos"]).agg(toi=("toi", "sum"), pts=("pts", "sum"),
                                                                       s=("s", "sum")).reset_index()
        comp = (0.5 * sk.toi / max(sk.toi.sum(), 1e-9) + 0.3 * sk.pts / max(sk.pts.sum(), 1e-9)
                + 0.2 * sk.s / max(sk.s.sum(), 1e-9))
        sk["team_share"] = comp / max(comp.sum(), 1e-9) * (1 - p.goalie_weight)
        go = early[early.pos == "G"].groupby(["pid", "name", "pos"]).agg(toi=("toi", "sum")).reset_index()
        go["team_share"] = go.toi / max(go.toi.sum(), 1e-9) * p.goalie_weight
        a = pd.concat([sk, go], ignore_index=True)
        a["group"] = a.pos.map(GROUP)
        a["group_share"] = a.team_share / a.groupby("group").team_share.transform("sum")
        lastp = d.groupby("pid").date.max()
        a["games_missed"] = [sum(1 for x in ds if x > lastp.get(i, "")) for i in a.pid]
        a["team_games"] = n
        a["team"] = t
        prod.append(a)
        rec = d[d.date >= ds[max(0, n - 10)]]
        nr = rec.date.nunique()
        r = rec.groupby(["pid", "name", "pos"]).agg(gp=("game_id", "nunique"), toi=("toi", "mean"), g=("g", "sum"),
                                                     a=("a", "sum"), s=("s", "sum"), sa=("sa", "sum"), sv=("sv", "sum"),
                                                     jersey=("jersey", "last")).reset_index()
        season = d.groupby("pid").agg(sg=("g", "sum"), sa_=("a", "sum"), sgp=("game_id", "nunique"))
        r = r.join(season, on="pid")
        sk = r[r.pos != "G"].sort_values("toi", ascending=False).head(18)
        gl = r[r.pos == "G"].sort_values("gp", ascending=False).head(2)
        for k, row in enumerate(pd.concat([gl, sk]).itertuples()):
            rot.append(dict(team=t, pid=row.pid, name=row.name, pos=row.pos, jersey=row.jersey, gp10=int(row.gp),
                            toi=round(row.toi, 1), g=int(row.g), a=int(row.a), s=int(row.s),
                            season=f"{int(row.sg)}G {int(row.sa_)}A in {int(row.sgp)}" if row.pos != "G" else
                            f"{int(row.sgp)} GP", svp=(round(row.sv / row.sa, 3) if row.pos == "G" and row.sa else None),
                            starter=(k == 0 and row.pos == "G")))
    return pd.DataFrame(rot), pd.concat(prod, ignore_index=True)


def injury_vulnerability(team, inj, prod, p: Params = DEFAULT):
    rep = inj[inj.team == team]
    pr = prod[prod.team == team]
    byname = {n: r for n, r in zip(pr.name, pr.itertuples())}
    listed, groups = [], {g: {"now": {"score": 0.0, "players": []}, "all": {"score": 0.0}} for g in GROUP.values()}
    adj_now = adj_all = 0.0
    for r in rep.itertuples():
        st = r.status.lower()
        pm = p.injury_out_prob.get(st, 0.5 if st else 0.0)
        pr_ = byname.get(r.name)
        item = {"name": r.name, "status": r.status, "short": {"injured reserve": "IR", "day-to-day": "DTD", "out": "OUT"}
                .get(st, r.status[:4].upper()), "reason": r.reason, "pos": r.pos, "rotation": pr_ is not None}
        listed.append(item)
        if pr_ is None:
            continue
        priced = min(1.0, pr_.games_missed / max(1, pr_.team_games))
        g = pr_.group
        rec = {"name": r.name, "p_miss": pm, "group_share": float(pr_.group_share), "team_share": float(pr_.team_share),
               "games_missed": int(pr_.games_missed), "team_games": int(pr_.team_games)}
        groups[g]["now"]["players"].append(rec)
        groups[g]["now"]["score"] += 100 * pm * pr_.group_share * (1 - 0.4)
        groups[g]["all"]["score"] += 100 * pr_.group_share * (1 - 0.4)
        adj_now -= p.goals_per_share * pm * pr_.team_share * (1 - priced)
        adj_all -= p.goals_per_share * pr_.team_share * (1 - priced)
    for g in groups.values():
        for k in ("now", "all"):
            g[k]["score"] = round(min(100.0, g[k]["score"]), 1)
            s = g[k]["score"]
            g[k]["label"] = "Healthy" if s == 0 else "Nicked" if s < 20 else "Banged up" if s < 50 else "Depleted" if s < 75 else "Gutted"
    return {"listed": listed, "groups": groups, "rating_adj_now": adj_now, "rating_adj_all": adj_all,
            "rotation_out": sum(1 for x in listed if x["rotation"] and x["short"] in ("IR", "OUT"))}


# ============================================================================ bundle + build
def team_games(games: pd.DataFrame, box: pd.DataFrame) -> pd.DataFrame:
    g = games.set_index("game_id")
    tg = box.copy()
    tg["date"] = tg.game_id.map(g.date)
    home = tg.game_id.map(g.home)
    tg["GF"] = np.where(tg.team == home, tg.game_id.map(g.hs), tg.game_id.map(g.as_))
    tg["GA"] = np.where(tg.team == home, tg.game_id.map(g.as_), tg.game_id.map(g.hs))
    return tg


def standings_table(games, season):
    g = games[(games.season == season) & (games.kind == "REG") & games.hs.notna()].sort_values("date")
    rows = {t: dict(w=0, l=0, otl=0, pts=0, rw=0, row=0, gf=0, ga=0, home=[0, 0, 0], away=[0, 0, 0], res=[]) for t in TEAMS}
    for r in g.itertuples():
        hw = r.hs > r.as_
        for t, me_home, won in ((r.home, True, hw), (r.away, False, not hw)):
            x = rows[t]
            sp = x["home" if me_home else "away"]
            if won:
                x["w"] += 1; x["pts"] += 2; sp[0] += 1
                if not r.ot:
                    x["rw"] += 1
                if r.ot != "SO":
                    x["row"] += 1
                x["res"].append("W")
            elif r.ot:
                x["otl"] += 1; x["pts"] += 1; sp[2] += 1; x["res"].append("O")
            else:
                x["l"] += 1; sp[1] += 1; x["res"].append("L")
            x["gf"] += r.hs if me_home else r.as_
            x["ga"] += r.as_ if me_home else r.hs
    df = pd.DataFrame(rows).T
    df["gp"] = df.w + df.l + df.otl
    df["gd"] = df.gf - df.ga
    df["div"] = [DIV_OF[t] for t in df.index]
    df["conf"] = [CONF_OF[t] for t in df.index]
    df["ptspct"] = df.pts / (2 * df.gp.clip(lower=1))
    key = lambda d: d.sort_values(["pts", "ptspct", "rw", "row", "gd"], ascending=False)
    df["div_rank"] = 0
    df["conf_rank"] = 0
    for d in DIVISIONS:
        s = key(df[df["div"] == d])
        df.loc[s.index, "div_rank"] = range(1, len(s) + 1)
    for c in ("East", "West"):
        s = key(df[df.conf == c])
        df.loc[s.index, "conf_rank"] = range(1, len(s) + 1)

    def streak(res):
        if not res:
            return "-"
        k, c = 0, res[-1]
        for x in reversed(res):
            if x != c:
                break
            k += 1
        return f"{'W' if c == 'W' else 'L' if c == 'L' else 'OT'}{k}"
    df["streak"] = [streak(x) for x in df.res]
    df["last10"] = ["{}-{}-{}".format(x[-10:].count("W"), x[-10:].count("L"), x[-10:].count("O")) for x in df.res]
    return df


# ============================================================================ page payload
SPORT = {"key": "nhl", "label": "NHL", "unit": "goals", "unit_short": "G", "hfa_label": "home ice",
         "metrics": [["playoffs", "Make playoffs"], ["division", "Win division"], ["presidents", "Presidents' Trophy"],
                     ["champion", "Win Stanley Cup"]],
         "standings_cols": [["gp", "GP"], ["w", "W"], ["l", "L"], ["otl", "OTL"], ["pts", "PTS"], ["gd", "GD"],
                            ["playoffs", "Playoffs"], ["champion", "Cup"]],
         "lineup_cols": [["pos", "Pos"], ["toi", "TOI"], ["g", "G"], ["a", "A"], ["s", "S"], ["season", "Season"]],
         "lineup_note": "Top skaters by average time on ice over the last 10 games, plus the two goalies with the most starts.",
         "injury_source": "ESPN NHL injury list", "draws": False}


def _tape_rows(tape, away, home):
    spec = [("rating", "Our rating", "goals vs avg NHL team", "signed2", True),
            ("gf_pg", "Goals for", "per game (adj.)", "f2", True), ("ga_pg", "Goals against", "per game (adj.)", "f2", False),
            ("record_strength_rank", "Record strength", "NHL rank", "rank", False),
            ("schedule_strength_rank", "Schedule strength", "NHL rank", "rank", False),
            ("sov_rank", "Strength of victory", "NHL rank", "rank", False),
            ("quality_wins", "Quality wins", "count", "int", True), ("bad_losses", "Bad losses", "count", "int", False),
            ("close", "One-goal games", "record", "rec", True)]
    return tape_rows(tape, away, home, spec)


def tape_rows(tape, away, home, spec):
    PCT = {"record_strength_rank": "record_strength_pct", "schedule_strength_rank": "schedule_strength_pct",
           "sov_rank": "sov_pct", "close": "close_pct"}
    rows = []
    for key, label, sub, f, hb in spec:
        ra, rh = tape.loc[away], tape.loc[home]
        if key == "close":
            va, vh = ra.close_w - ra.close_l, rh.close_w - rh.close_l
        else:
            va, vh = ra[key], rh[key]
        better = "" if hb is None or va == vh else ("away" if (va > vh) == hb else "home")

        def fmt(r, v):
            if f == "signed2":
                return f"{v:+.2f}"
            if f == "signed1":
                return "0.0" if abs(v) < 0.05 else f"{v:+.1f}"
            if f == "f2":
                return f"{v:.2f}"
            if f == "f1":
                return f"{v:.1f}"
            if f == "rank":
                return f"#{int(v)}"
            if f == "rec":
                return f"{int(r.close_w)}-{int(r.close_l)}"
            return str(int(v))
        pc = PCT.get(key, f"{key}_pct")
        rows.append({"key": key, "label": label, "sub": sub, "better": better,
                     "away": {"display": fmt(ra, va), "pct": int(ra.get(pc, 50))},
                     "home": {"display": fmt(rh, vh), "pct": int(rh.get(pc, 50))}})
    return rows


def unit_cards(units, off, de, inj, unit_titles, phrases, groups_map, penalty, fmt_val):
    out = []
    for u, title in unit_titles.items():
        op, dp = int(units.loc[off, f"{u}_off_pct"]), int(units.loc[de, f"{u}_def_pct"])
        pen_o = pen_d = 0.0
        if inj and groups_map:
            og, dg = groups_map[u]
            ov = max([inj[off]["groups"][g]["now"]["score"] for g in og if g in inj[off]["groups"]] or [0])
            dv = max([inj[de]["groups"][g]["now"]["score"] for g in dg if g in inj[de]["groups"]] or [0])
            pen_o, pen_d = penalty * ov / 100, penalty * dv / 100
        opa, dpa = int(round(max(1, op - pen_o))), int(round(max(1, dp - pen_d)))
        holder, text = core.edge_text(phrases[u], off, de, opa, dpa)
        out.append({"unit": u, "title": title, "off": off, "def": de, "off_pct": opa, "def_pct": dpa,
                    "holder": holder, "text": text, "off_val": fmt_val(u, float(units.loc[off, f"{u}_off_raw"])),
                    "def_val": fmt_val(u, float(units.loc[de, f"{u}_def_raw"])),
                    "injury_note": ("Injury-adjusted: " + " · ".join(f"{t} −{round(x)}" for t, x in ((off, pen_o), (de, pen_d))
                                    if round(x) >= 1) + " pctl.") if round(pen_o) + round(pen_d) >= 1 else ""})
    return out


def build_payload(date: str, p: Params = DEFAULT, season: int = 2026, n_sims=None, n_pairs=None) -> dict:
    games, info = load_games()
    sched = games[(games.season == season) & (games.kind == "REG")].copy()
    through = (pd.Timestamp(date) - pd.Timedelta(days=1)).strftime("%Y-%m-%d")
    sched.loc[sched.date > through, ["hs", "as_"]] = np.nan
    slate = sched[sched.date == date]
    if slate.empty:
        nxt = sched[sched.date >= date].date.min()
        slate = sched[sched.date == nxt]
        date = nxt
    ratings = fit(games, season, p, through)
    done_cur = sched[sched.hs.notna()]
    box, pl = load_box(done_cur.game_id.tolist())
    tg = team_games(games, box)
    units = core.unit_ratings(tg, TEAMS, UNITS)
    gfa = core.unit_ratings(tg, TEAMS, {"g": (lambda d: d.GF, True)})
    tape = core.tale_of_the_tape(done_cur, TEAMS, ratings, p.home_ice, p.game_sd, p.quality_win_threshold,
                                 p.bad_loss_threshold, close=p.close_game_margin)
    tape["gf_pg"] = gfa["g_off_raw"]
    tape["ga_pg"] = gfa["g_def_raw"]
    tape["gf_pg_pct"] = gfa["g_off_pct"]
    tape["ga_pg_pct"] = gfa["g_def_pct"]
    st = standings_table(games, season)
    sim = simulate(ratings, sched, p, n_sims)
    summ = sim.summary()
    inj_rep = load_injuries()
    rot, prod = players_table(pl, games, p)
    allg = games[games.hs.notna()]
    out = []
    for r in slate.itertuples():
        home, away = r.home, r.away
        inj = {t: injury_vulnerability(t, inj_rep, prod, p) for t in (home, away)}
        hfa = 0 if r.neutral else p.home_ice
        adj = {t: inj[t]["rating_adj_now"] for t in (home, away)}
        d = (ratings[home] + adj[home]) - (ratings[away] + adj[away]) + hfa
        ph, pot = p_home_win(d, p)
        lg_gf = float(tg.GF.mean()) if len(tg) else 3.0
        tot = 2 * lg_gf + units.loc[home, "scoring_off_adj"] + units.loc[away, "scoring_def_adj"] + units.loc[away, "scoring_off_adj"] + units.loc[home, "scoring_def_adj"]
        model = {"margin_home": float(d), "p_home": ph, "p_ot": pot, "total": float(tot),
                 "spread_home": -round(d * 2) / 2, "ml_home": core.prob_to_american(ph), "ml_away": core.prob_to_american(1 - ph),
                 "hca": hfa, "ratings": {"home": float(ratings[home]), "away": float(ratings[away])},
                 "injury_adj": {"home": adj[home], "away": adj[away]}}
        odds = core.describe_odds(home, away, r.line)
        if odds["source"] != "none" and odds.get("implied_home") is not None:
            model["edge_prob"] = ph - odds["implied_home"]
        if odds.get("total"):
            model["total_edge"] = model["total"] - odds["total"]
        odds["model"] = model
        A = simulate(ratings, sched, p, n_pairs or p.n_pairs, forced={r.game_id: home})
        B = simulate(ratings, sched, p, n_pairs or p.n_pairs, forced={r.game_id: away})
        stakes = {m: core.summarize_swing(A.metric(m), B.metric(m), TEAMS, home, away, p.swing_labels)
                  for m, _ in SPORT["metrics"]}

        def team_block(t):
            s = st.loc[t]
            return {"abbr": t, "city": info[t]["city"], "name": info[t]["name"], "colors": info[t]["colors"],
                    "logo": info[t]["logo"], "record": f"{s.w}-{s.l}-{s.otl}", "pts": int(s.pts),
                    "line2": f"{s.pts} PTS · L10 {s.last10} · {s.streak}",
                    "place": f"{core.ordinal(int(s.div_rank))} in the {DIV_OF[t]} · home {'-'.join(map(str, s.home))} · road {'-'.join(map(str, s.away))}"}

        def lineup(t):
            rr = rot[rot.team == t]
            stt = {x["name"]: x for x in inj[t]["listed"]}
            return [{**{k: (None if (isinstance(v, float) and np.isnan(v)) else v) for k, v in row.items() if k != "team"},
                     "status": stt.get(row["name"], {}).get("short", "")} for row in rr.to_dict("records")]

        def season_odds(t):
            x = summ.loc[t]
            return {"exp": float(x.points), "exp_label": "exp. points", **{m: float(x[m]) for m in summ.columns if m != "points"}}
        same_div = DIV_OF[home] == DIV_OF[away]
        out.append({
            "game_id": r.game_id, "date": r.date, "tip_utc": r.tip_utc, "venue": r.venue, "neutral": bool(r.neutral),
            "tag": "Division game" if same_div else "Conference game" if CONF_OF[home] == CONF_OF[away] else "Interconference",
            "away": team_block(away), "home": team_block(home), "injuries": {"away": inj[away], "home": inj[home]},
            "lineup": {"away": lineup(away), "home": lineup(home)}, "odds": odds,
            "season_odds": {"away": season_odds(away), "home": season_odds(home)}, "stakes": stakes,
            "tape": _tape_rows(tape, away, home),
            "units": {"away_ball": unit_cards(units, away, home, inj, UNIT_TITLES, PHRASES, UNIT_GROUPS, p.injury_unit_penalty, _fmt_unit),
                      "home_ball": unit_cards(units, home, away, inj, UNIT_TITLES, PHRASES, UNIT_GROUPS, p.injury_unit_penalty, _fmt_unit)},
            "common": core.common_opponents(done_cur, away, home),
            "h2h": core.head_to_head(allg, away, home),
        })
    standings = {}
    for c, divs in (("East", ["Atlantic", "Metropolitan"]), ("West", ["Central", "Pacific"])):
        for dv in divs:
            standings[dv] = [{"team": t, **{k: (int(st.loc[t, k]) if k in st.columns else None) for k in ("gp", "w", "l", "otl", "pts", "gd")},
                              "rating": float(ratings[t]), "playoffs": float(summ.loc[t, "playoffs"]),
                              "champion": float(summ.loc[t, "champion"])}
                             for t in st[st["div"] == dv].sort_values("div_rank").index]
    meta = {"sport": SPORT, "season": season, "season_label": f"{season}-{str(season + 1)[2:]}", "date": date,
            "results_through": done_cur.date.max(), "n_sims": n_sims or p.n_sims, "n_pairs": n_pairs or p.n_pairs,
            "params": {k: v for k, v in p.to_dict().items() if not isinstance(v, (dict, tuple))},
            "power": [{"team": t, "rating": float(v), "name": f"{info[t]['city']} {info[t]['name']}"}
                      for t, v in ratings.sort_values(ascending=False).items()],
            "standings": standings, "standings_title": "Standings by division · playoff and Cup odds",
            "injury_report_date": inj_rep.date.max() if len(inj_rep) else None,
            "how": [
                "Power rating: weighted ridge least squares on goal margins capped at ±2, home ice +0.15 goals, prior = last season's rating shrunk 20% and worth 25 games at puck drop, decaying as exp(−n/35).",
                "Every remaining game is simulated as a goal margin (SD 2.2). Margins inside ±0.62 go to OT/shootout (about 22% of games, the real NHL rate), where the better team wins slightly more than half and the loser gets a point.",
                "Standings use the NHL order: points, regulation wins, regulation + OT wins, wins, goal differential. Playoffs: top 3 per division + 2 wild cards; best-of-7, 2-2-1-1-1.",
                "Swing = paired simulations with the same seed and this game forced each way. Injuries move only this game's line, never the season ratings, and absences already in the results are not double-counted.",
            ]}
    return {"meta": meta, "games": out}


def _fmt_unit(u, v):
    return {"scoring": f"{v:.2f} G/gm", "shots": f"{v:.1f} SOG/gm", "finishing": f"{v:.1f}% sh",
            "power_play": f"{v:.1f}% PP", "faceoffs": f"{v:.1f}% FO"}[u]


def validate(seasons=(2022, 2023, 2024, 2025), p: Params = DEFAULT) -> dict:
    from pate.validate import game_level
    g, _ = load_games()
    def prob(row, r):
        return p_home_win(r[row.home] - r[row.away] + (0 if row.neutral else p.home_ice), p)[0], 0.0
    v = game_level(g, list(seasons), lambda s, thr: fit(g, s, p, thr), prob)
    v["seasons"] = f"{seasons[0]}-{str(seasons[0] + 1)[2:]} to {seasons[-1]}-{str(seasons[-1] + 1)[2:]}, refit every 2 weeks"
    return v
