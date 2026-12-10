"""
Tennis (ATP + WTA singles) on the results-based engine.

The same layers, mapped onto an individual sport:
  * power rating   weighted ridge least squares on CAPPED game margins (games won
                   minus games lost, capped at +/-8), every match neutral. Instead of
                   a season prior, older matches fade with a recency half-life, so the
                   rating reads "games better than an average tour-level player over
                   a best-of-3 match, now".
  * match model    P(win) = Phi(d / match_sd); best-of-5 (men's Slams) scales d by
                   bo5_scale (longer matches favour the better player).
  * 'season' sim   the rest of the current tournament: persistent per-player shock,
                   remaining matches simulated round by round. ESPN doesn't publish
                   the future draw positions, so later rounds pair the survivors at
                   random (labelled as an approximation). Round-robin events (Finals)
                   aren't simulated.
  * swing          paired runs, same seed, this match forced each way -> title odds
                   if win / if loss.
Blind spots: no surface split (ESPN doesn't tag surfaces), no serve/return stats, no
injury or retirement information beyond results; walkovers are skipped.
"""
from __future__ import annotations

import datetime as dt
from dataclasses import dataclass, asdict, replace

import numpy as np
import pandas as pd

from pate.espn import ROOT, load
from pate import core
from sports.nhl import tape_rows

RAW = ROOT / "tennis" / "raw"
TOURS = {"atp": "ATP", "wta": "WTA"}
SLAMS = ("Australian Open", "Roland Garros", "French Open", "Wimbledon", "US Open")


@dataclass(frozen=True)
class Params:
    margin_cap: float = 8.0
    halflife_days: float = 150.0
    window_days: int = 400
    prior_games: float = 3.0
    prior_decay_games: float = 6.0
    ridge: float = 0.3
    match_sd: float = 5.2
    bo5_scale: float = 1.25
    shock_sd: float = 1.0
    n_sims: int = 5000
    n_pairs: int = 1500
    seed: int = 20261210
    quality_win_threshold: float = 3.0
    bad_loss_threshold: float = -1.0
    swing_labels: tuple = ((0.15, "Season-defining"), (0.08, "Big"), (0.04, "Matters"), (0.02, "Lean"), (0.0, "Wash"))

    def with_(self, **kw):
        return replace(self, **kw)

    def to_dict(self):
        return asdict(self)


DEFAULT = Params()
ROUND_ORDER = ["Round 1", "Round 2", "Round 3", "Round 4", "Round of 128", "Round of 64", "Round of 32", "Round of 16",
               "Quarterfinal", "Quarterfinals", "Semifinal", "Semifinals", "Final"]


def load_matches(tour):
    rows, info = [], {}
    seen = set()
    for f in sorted((RAW / tour / "scoreboard").glob("*.json.gz")):
        for e in load(f).get("events", []):
            for g in e.get("groupings", []):
                if g["grouping"]["displayName"] != {"atp": "Men's Singles", "wta": "Women's Singles"}[tour]:
                    continue
                for c in g["competitions"]:
                    if c["id"] in seen:
                        continue
                    seen.add(c["id"])
                    comp = c.get("competitors", [])
                    if len(comp) != 2 or any("athlete" not in x for x in comp):
                        continue
                    st = c["status"]["type"]
                    note = (c.get("notes") or [{}])[0].get("text", "") if c.get("notes") else ""
                    ids = []
                    for x in comp:
                        a = x["athlete"]
                        pid = x.get("id")
                        ids.append(pid)
                        info[pid] = {"name": a.get("displayName", ""), "short": a.get("shortName", ""),
                                     "flag": (a.get("flag") or {}).get("href"), "country": (a.get("flag") or {}).get("alt", "")}
                    done = bool(st.get("completed"))
                    gw = [sum(float(l.get("value") or 0) for l in x.get("linescores", [])) for x in comp]
                    sets = [sum(1 for l in x.get("linescores", []) if l.get("winner")) for x in comp]
                    win = [bool(x.get("winner")) for x in comp]
                    if done and (not any(win) or sum(gw) == 0 or "w/o" in note.lower() or "walkover" in note.lower()):
                        continue
                    rnd = c.get("round", {}).get("displayName") if isinstance(c.get("round"), dict) else ""
                    rows.append(dict(match_id=c["id"], tour=tour, event=e["name"], event_id=e["id"], date=c["date"][:10], tip_utc=c["date"],
                                     round=rnd or "", p1=ids[0], p2=ids[1], g1=gw[0], g2=gw[1], s1=sets[0], s2=sets[1],
                                     w1=win[0], done=done, retired="ret" in note.lower(), note=note,
                                     court=(c.get("venue") or {}).get("court", ""), venue=(c.get("venue") or {}).get("fullName", ""),
                                     bo5=e["name"] in SLAMS and tour == "atp", seed1=(comp[0].get("curatedRank") or {}).get("current"),
                                     seed2=(comp[1].get("curatedRank") or {}).get("current"), line=core.espn_line(c) if not done else None))
    m = pd.DataFrame(rows).sort_values(["tip_utc", "match_id"]).reset_index(drop=True)
    tbd = {k for k, v in info.items() if v["name"] in ("TBD", "", "Bye") or str(k).startswith("-")}
    m = m[~m.p1.isin(tbd) & ~m.p2.isin(tbd)].reset_index(drop=True)
    return m, info


def fit(m, asof: str, p: Params = DEFAULT):
    d = m[m.done & (m.date < asof) & (m.date >= (pd.Timestamp(asof) - pd.Timedelta(days=p.window_days)).strftime("%Y-%m-%d"))]
    players = sorted(set(d.p1) | set(d.p2))
    age = (pd.Timestamp(asof) - pd.to_datetime(d.date)).dt.days.to_numpy()
    w = 0.5 ** (age / p.halflife_days) * np.where(d.retired, 0.4, 1.0)
    g = pd.DataFrame({"home": d.p1.to_numpy(), "away": d.p2.to_numpy(), "hs": d.g1.to_numpy(), "as_": d.g2.to_numpy(),
                      "neutral": True, "w": w})
    # a match winner who lost on games (e.g. 7-6 0-6 7-6) still gets a small positive margin
    g["hs"] = np.where(d.w1.to_numpy() & (g.hs <= g.as_), g.as_ + 1, g.hs)
    g["as_"] = np.where(~d.w1.to_numpy() & (g.as_ <= g.hs), g.hs + 1, g.as_)
    r = core.solve_ratings(g, players, np.zeros(len(players)), hfa=0.0, cap=p.margin_cap, prior_games=p.prior_games,
                           prior_decay=p.prior_decay_games, ridge=p.ridge)
    n = np.bincount(pd.Series(list(d.p1) + list(d.p2)).map({t: i for i, t in enumerate(players)}), minlength=len(players))
    r = r - np.average(r, weights=np.minimum(n, 30))
    return pd.Series(r, index=players), pd.Series(n, index=players)


def p_win(d, bo5=False, p=DEFAULT):
    return float(core.normal_cdf(d * (p.bo5_scale if bo5 else 1) / p.match_sd))


def _rank(rnd):
    for k, x in enumerate(ROUND_ORDER):
        if rnd == x:
            return k
    return -1


def simulate_event(ev: pd.DataFrame, ratings, p=DEFAULT, n=None, seed=None, forced=None):
    """Knockout events only. Returns {player: (P title, P final)} arrays [S, players]."""
    S = n or p.n_sims
    rng = np.random.default_rng(p.seed if seed is None else seed)
    players = sorted(set(ev.p1) | set(ev.p2))
    idx = {t: i for i, t in enumerate(players)}
    N = len(players)
    r = np.array([ratings.get(t, -1.5) for t in players])
    tr = r[None] + rng.standard_normal((S, N)) * p.shock_sd
    bo5 = bool(ev.bo5.any())
    lost = set()
    for x in ev[ev.done].itertuples():
        lost.add(x.p2 if x.w1 else x.p1)
    pend = ev[~ev.done]
    if pend.empty:
        return None
    cur_round = pend["round"].map(_rank).min()
    cur = pend[pend["round"].map(_rank) == cur_round]
    alive0 = [t for t in players if t not in lost]
    u = rng.random((S, 256))
    perm = rng.random((S, N))
    title = np.zeros((S, N), bool)
    final = np.zeros((S, N), bool)
    for s in range(S):
        k = 0
        winners = []
        in_cur = set()
        for x in cur.itertuples():
            a, b = idx[x.p1], idx[x.p2]
            in_cur |= {x.p1, x.p2}
            if forced and x.match_id in forced:
                w = idx[forced[x.match_id]]
            else:
                w = a if u[s, k] < core.normal_cdf((tr[s, a] - tr[s, b]) * (p.bo5_scale if bo5 else 1) / p.match_sd) else b
            k += 1
            winners.append(w)
        # players already through to the next round (byes / earlier finishes)
        winners += [idx[t] for t in alive0 if t not in in_cur]
        field = winners
        while len(field) > 1:
            if len(field) == 2:
                final[s, field] = True
            order = sorted(field, key=lambda t: perm[s, t])
            nxt = []
            if len(order) % 2:
                nxt.append(order.pop())
            for i in range(0, len(order), 2):
                a, b = order[i], order[i + 1]
                w = a if u[s, k % 256] < core.normal_cdf((tr[s, a] - tr[s, b]) * (p.bo5_scale if bo5 else 1) / p.match_sd) else b
                k += 1
                nxt.append(w)
            field = nxt
        if field:
            title[s, field[0]] = True
    return players, {"title": title, "final": final}


SPORT = {"key": "tennis", "label": "Tennis", "unit": "games", "hfa_label": "", "draws": False, "vs": "vs",
         "metrics": [["title", "Win the tournament"], ["final", "Reach the final"]],
         "standings_cols": [["rating", "Rating"], ["n", "Matches"], ["rec", "Last 52 wks"]],
         "fair_label": "Fair game spread", "injury_source": None, "spread_name": "Game spread",
         "lineup_heading": "Recent form", "lineup_title": "last 10 matches",
         "lineup_cols": [["date", "Date"], ["event", "Event"], ["opp", "Opponent"], ["res", "Result"], ["score", "Score"]],
         "lineup_note": "Most recent completed matches in the data. Opponent rating in brackets (games vs average tour player).",
         "no_stakes": "Round-robin and exhibition events aren't simulated (the group tables decide who advances); the match price and form still apply.",
         "stakes_note": "Title odds come from simulating the rest of the event; ESPN doesn't publish later draw positions, so survivors are paired at random in later rounds. If win / if loss use the same seed with only this result flipped"}


def build_payload(date: str, p: Params = DEFAULT, season: int = 2026, n_sims=None, n_pairs=None, days: int = 10) -> dict:
    payload, standings, power, thr = [], {}, [], []
    end = (pd.Timestamp(date) + pd.Timedelta(days=days)).strftime("%Y-%m-%d")
    for tour, T in TOURS.items():
        m, info = load_matches(tour)
        ratings, nmat = fit(m, date, p)
        done = m[m.done]
        thr.append(done.date.max())
        yr = done[done.date >= (pd.Timestamp(date) - pd.Timedelta(days=365)).strftime("%Y-%m-%d")]
        rec = {}
        for x in yr.itertuples():
            for pid, won in ((x.p1, x.w1), (x.p2, not x.w1)):
                rec.setdefault(pid, [0, 0])[0 if won else 1] += 1
        elig = ratings[(nmat >= 15)].sort_values(ascending=False)
        rank = {t: k + 1 for k, t in enumerate(elig.index)}
        standings[f"{T} · our top 40"] = [{"team": info[t]["name"], "name": info[t]["name"], "rating": float(v), "n": int(nmat[t]),
                                           "rec": "{}-{}".format(*rec.get(t, [0, 0]))} for t, v in elig.head(40).items()]
        power += [{"team": info[t]["name"], "name": info[t]["name"], "tour": T, "rating": float(v)} for t, v in elig.head(20).items()]
        # tape stats over the last 52 weeks (opponent = the other player)
        g52 = pd.DataFrame({"home": yr.p1, "away": yr.p2, "hs": np.where(yr.w1, 1, 0), "as_": np.where(yr.w1, 0, 1), "neutral": True,
                            "date": yr.date, "season": 0})
        tape_players = set()
        slate = m[(~m.done) & (m.date >= date) & (m.date <= end)]
        for x in slate.itertuples():
            tape_players |= {x.p1, x.p2}
        if slate.empty:
            continue
        rr = ratings.reindex(sorted(set(ratings.index) | tape_players)).fillna(-1.5)
        sub = g52[g52.home.isin(rr.index) & g52.away.isin(rr.index)]
        tape = core.tale_of_the_tape(sub, list(rr.index), rr, 0.0, p.match_sd, p.quality_win_threshold, p.bad_loss_threshold, close=0)
        gwp = {}
        for x in yr.itertuples():
            for pid, a, b in ((x.p1, x.g1, x.g2), (x.p2, x.g2, x.g1)):
                q = gwp.setdefault(pid, [0, 0])
                q[0] += a
                q[1] += a + b
        tape["gw"] = [100 * gwp.get(t, [0, 1])[0] / max(1, gwp.get(t, [0, 1])[1]) for t in tape.index]
        tape["gw_pct"] = core.pct_rank(tape.gw.to_numpy(), True)
        tape["winpct"] = [100 * rec.get(t, [0, 0])[0] / max(1, sum(rec.get(t, [0, 0]))) for t in tape.index]
        tape["winpct_pct"] = core.pct_rank(tape.winpct.to_numpy(), True)
        # deciding-set record as the "close games" row
        dec = {}
        for x in yr.itertuples():
            if abs(x.s1 - x.s2) == 1 and x.s1 + x.s2 >= 3:
                for pid, won in ((x.p1, x.w1), (x.p2, not x.w1)):
                    dec.setdefault(pid, [0, 0])[0 if won else 1] += 1
        tape["close_w"] = [dec.get(t, [0, 0])[0] for t in tape.index]
        tape["close_l"] = [dec.get(t, [0, 0])[1] for t in tape.index]
        tape["close_pct"] = core.pct_rank((tape.close_w - tape.close_l).to_numpy(), True)
        sims = {}
        for x in slate.itertuples():
            a, b = x.p1, x.p2
            d = rr[a] - rr[b]
            pa = p_win(d, x.bo5, p)
            model = {"margin_home": float(-d), "p_home": 1 - pa, "spread_home": round(d * 2) / 2,
                     "ml_home": core.prob_to_american(1 - pa), "ml_away": core.prob_to_american(pa), "hca": 0,
                     "ratings": {"home": float(rr[b]), "away": float(rr[a])}, "total": None,
                     "games_line": f"{'Best of 5' if x.bo5 else 'Best of 3'} · {info[a]['short']} {pct(pa)}"}
            ln = x.line
            if ln:  # ESPN lists competitor 0 as 'away' in tennis payloads
                ln = dict(ln)
            odds = core.describe_odds(info[b]["short"], info[a]["short"], ln)
            odds["model"] = model
            ev = m[m.event_id == x.event_id]
            stakes = None
            if "Group" not in (x.round or "") and "Finals" not in x.event:
                key = x.event_id
                Ares = simulate_event(ev[ev.date < date].pipe(lambda e: pd.concat([e, ev[ev.date >= date]])), ratings, p,
                                      n_pairs or p.n_pairs, forced={x.match_id: b})
                Bres = simulate_event(ev, ratings, p, n_pairs or p.n_pairs, forced={x.match_id: a})
                if Ares and Bres:
                    pl = Ares[0]
                    stakes = {}
                    for mk, _ in SPORT["metrics"]:
                        s_ = core.summarize_swing(Ares[1][mk].astype(float), Bres[1][mk].astype(float), pl, b, a, p.swing_labels)
                        for o in s_["others"]:
                            o["team"] = info[o["team"]]["short"]
                        stakes[mk] = {**{k: v for k, v in s_.items() if k not in (a, b)}, info[a]["short"]: s_[a], info[b]["short"]: s_[b]}
                    if key not in sims:
                        full = simulate_event(ev, ratings, p, n_sims or p.n_sims)
                        sims[key] = {pl_: {mk: float(full[1][mk][:, i].mean()) for mk in ("title", "final")} for i, pl_ in enumerate(full[0])}

            def block(t, seed):
                r_ = rec.get(t, [0, 0])
                nm = info[t]["name"].split(" ")
                return {"abbr": info[t]["short"], "short": info[t]["short"], "city": info[t]["country"] + (f" · seed {seed}" if seed else ""),
                        "name": nm[-1] if len(nm) > 1 else nm[0], "colors": ["#1f2a44", "#8f7128"], "logo": info[t]["flag"],
                        "record": f"{r_[0]}-{r_[1]} last 52 wks", "line2": f"our #{rank[t]}" if t in rank else "unranked by us (few matches)",
                        "place": f"{rr[t]:+.1f} games vs avg {T} player"}

            def form(t):
                q = done[(done.p1 == t) | (done.p2 == t)].tail(10).iloc[::-1]
                out = []
                for y in q.itertuples():
                    me1 = y.p1 == t
                    opp = y.p2 if me1 else y.p1
                    won = y.w1 == me1
                    sc = y.note.split(") ", 1)[-1] if y.note else ""
                    sc = sc.split(" ", 2)[-1] if sc else ""
                    import re
                    mt = re.findall(r"\d-\d(?: \(\d+-\d+\))?", y.note or "")
                    out.append({"name": "", "date": pd.Timestamp(y.date).strftime("%b %-d"), "event": y.event[:22],
                                "opp": f"{info[opp]['short']} ({ratings.get(opp, -1.5):+.1f})", "res": "W" if won else "L",
                                "score": " ".join(mt)[:24]})
                for o in out:
                    o["name"] = o.pop("date")
                return out
            A_, B_ = info[a]["short"], info[b]["short"]
            spec = [("rating", "Our rating", "games vs avg player", "signed1", True),
                    ("winpct", "Win rate", "last 52 weeks, %", "f1", True), ("gw", "Games won", "last 52 weeks, %", "f1", True),
                    ("record_strength_rank", "Record strength", f"{T} rank", "rank", False),
                    ("schedule_strength_rank", "Schedule strength", f"{T} rank", "rank", False),
                    ("quality_wins", "Quality wins", "vs ≥ +3 games", "int", True), ("bad_losses", "Bad losses", "vs ≤ −1 games", "int", False),
                    ("close", "Deciding sets", "record", "rec", True)]
            tp = tape_rows(tape, a, b, spec)
            h2h = []
            hh = done[((done.p1 == a) & (done.p2 == b)) | ((done.p1 == b) & (done.p2 == a))].iloc[::-1].head(8)
            for y in hh.itertuples():
                h2h.append({"date": y.date, "season": int(y.date[:4]), "away": info[y.p1]["short"], "home": info[y.p2]["short"],
                            "as": int(y.s1), "hs": int(y.s2), "note": y.event})
            so = {t: {"exp": None, "exp_label": "", **(sims.get(x.event_id, {}).get(t, {"title": None, "final": None}))} for t in (a, b)}
            lineup = {"away": [{"name": r_["name"], **{k: v for k, v in r_.items() if k != "name"}} for r_ in form(a)],
                      "home": [{"name": r_["name"], **{k: v for k, v in r_.items() if k != "name"}} for r_ in form(b)]}
            payload.append({"game_id": x.match_id, "date": x.date, "tip_utc": x.tip_utc, "venue": f"{x.venue} · {x.court}".strip(" ·"),
                            "neutral": True, "tag": f"{T} · {x.event} · {x.round}", "tag2": f"{T} {x.round}",
                            "kicker": f"{x.event} · {x.round}", "away": block(a, x.seed1), "home": block(b, x.seed2),
                            "odds": odds, "season_odds": {"away": so[a], "home": so[b]}, "stakes": stakes, "tape": tp, "units": None,
                            "lineup": lineup, "common": [], "h2h": h2h})
    payload.sort(key=lambda x: x["tip_utc"])
    SPORT["lineup_cols"] = [["event", "Event"], ["opp", "Opponent"], ["res", "W/L"], ["score", "Score"]]
    meta = {"sport": SPORT, "season": season, "season_label": str(season), "date": date, "results_through": max(t for t in thr if t),
            "n_sims": n_sims or p.n_sims, "n_pairs": n_pairs or p.n_pairs,
            "params": {k: v for k, v in p.to_dict().items() if not isinstance(v, (dict, tuple))},
            "standings": standings, "standings_title": "Power ratings · games better than an average tour player (15+ matches)",
            "standings_focus": False, "power": power,
            "empty_note": "No tour-level singles matches in the next 10 days (off-season). The power ratings below are current.",
            "how": [
                "Power rating per tour: weighted ridge least squares on game margins (games won − lost, capped at ±8) from the last ~13 months, with older matches fading on a 150-day half-life and retirements down-weighted. A rating of +3 means about 3 games better than an average tour player over a best-of-3 match.",
                "Match price: P(win) = Φ(rating gap / 5.2); men's Slams are best-of-5, which stretches the gap by 25%.",
                "Tournament odds: the rest of the event is simulated with a persistent per-player shock. ESPN doesn't give future draw positions, so survivors are paired at random in later rounds. Round-robin events aren't simulated.",
                "Swing = the same simulation with this match forced each way. Blind spots: no surface split, no serve/return stats, no injury news beyond results.",
            ]}
    return {"meta": meta, "games": payload}


def pct(x):
    return f"{round(x * 100)}%"


def validate(p: Params = DEFAULT):
    out = []
    for tour in TOURS:
        m, info = load_matches(tour)
        d = m[m.done]
        months = pd.date_range("2025-01-01", d.date.max(), freq="14D")
        ys, ps = [], []
        for t0 in months:
            a, b = t0.strftime("%Y-%m-%d"), (t0 + pd.Timedelta(days=14)).strftime("%Y-%m-%d")
            test = d[(d.date >= a) & (d.date < b)]
            if test.empty:
                continue
            r, n = fit(m, a, p)
            for x in test.itertuples():
                if x.p1 in r.index and x.p2 in r.index:
                    ys.append(1.0 if x.w1 else 0.0)
                    ps.append(p_win(r[x.p1] - r[x.p2], x.bo5, p))
        out.append((np.array(ys), np.clip(np.array(ps), 1e-4, 1 - 1e-4)))
    y = np.concatenate([o[0] for o in out])
    q = np.concatenate([o[1] for o in out])
    brier = float(np.mean((q - y) ** 2))
    base = float(np.mean((y - y.mean()) ** 2))
    return {"games": int(len(y)), "brier": round(brier, 4), "brier_base": round(base, 4), "skill": round(1 - brier / base, 4),
            "log_loss": round(float(-np.mean(y * np.log(q) + (1 - y) * np.log(1 - q))), 4),
            "accuracy": round(float(np.mean((q > 0.5) == (y == 1))), 4),
            "seasons": "Jan 2025 – now, ATP + WTA, both players rated beforehand, refit every 2 weeks"}
