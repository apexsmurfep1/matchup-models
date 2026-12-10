"""
The shared results-based engine (the same methodology as nfl-matchup, nba-matchup
and cbb, factored out so every new sport uses identical maths):

  1. power rating   weighted ridge least squares on CAPPED final margins
                    capped_margin = r_home - r_away + HFA*(not neutral) + e
                    with a decaying per-team prior (last season's rating, shrunk)
  2. season sim     persistent per-team shocks sd_t = shock_sd / sqrt(1 + n_t / halflife),
                    plus a shared group shock (conference / league), then every
                    remaining game as a margin with game_sd noise
  3. swing          paired runs with the SAME seed, one game forced each way;
                    per-pair difference, 95% MOE = 1.96 * sd / sqrt(n)
  4. units          y = mu + O_team + D_opp (ridge), ranked into percentiles
  5. tape           record strength, schedule strength, quality wins / bad losses
"""
from __future__ import annotations

from math import erf, sqrt

import numpy as np
import pandas as pd


# ----------------------------------------------------------------------------- maths
def normal_cdf(x):
    if np.ndim(x):
        x = np.asarray(x, float) / np.sqrt(2)
        s, ax = np.sign(x), np.abs(x)
        t = 1 / (1 + 0.3275911 * ax)
        y = 1 - (((((1.061405429 * t - 1.453152027) * t) + 1.421413741) * t - 0.284496736) * t
                 + 0.254829592) * t * np.exp(-ax * ax)
        return 0.5 * (1 + s * y)
    return 0.5 * (1 + erf(x / sqrt(2)))


def prob_to_american(p: float) -> int | None:
    if p is None or not 0 < p < 1:
        return None
    return int(round(-100 * p / (1 - p))) if p >= 0.5 else int(round(100 * (1 - p) / p))


def american_to_prob(a) -> float | None:
    try:
        a = float(a)
    except (TypeError, ValueError):
        return None
    if a == 0:
        return None
    return -a / (-a + 100) if a < 0 else 100 / (a + 100)


def ordinal(n: int) -> str:
    return f"{n}{'th' if 11 <= n % 100 <= 13 else {1: 'st', 2: 'nd', 3: 'rd'}.get(n % 10, 'th')}"


# ----------------------------------------------------------------------------- ratings
def solve_ratings(games: pd.DataFrame, teams: list, prior: np.ndarray, *, hfa: float, cap: float,
                  prior_games: float, prior_decay: float, ridge: float = 0.05,
                  anchor: dict | None = None) -> np.ndarray:
    """games: completed games with home, away, hs, as_, neutral. Returns ratings (mean 0 over
    `teams` that played, unless anchored teams are given: anchor = {team: (value, weight)})."""
    idx = {t: i for i, t in enumerate(teams)}
    N = len(teams)
    h = games["home"].map(idx).to_numpy()
    a = games["away"].map(idx).to_numpy()
    ok = ~(pd.isna(h) | pd.isna(a))
    h, a = h[ok].astype(int), a[ok].astype(int)
    g = games[ok]
    neutral = g["neutral"].to_numpy(bool)
    m = np.clip((g["hs"] - g["as_"]).to_numpy(float), -cap, cap)
    y = m - hfa * (~neutral)
    w = g["w"].to_numpy(float) if "w" in g else np.ones(len(g))
    n = np.bincount(h, minlength=N) + np.bincount(a, minlength=N)
    lam = prior_games * np.exp(-n / prior_decay)
    A = np.zeros((N, N))
    b = np.zeros(N)
    np.add.at(A, (h, h), w)
    np.add.at(A, (a, a), w)
    np.add.at(A, (h, a), -w)
    np.add.at(A, (a, h), -w)
    np.add.at(b, h, w * y)
    np.add.at(b, a, -w * y)
    A[np.diag_indices(N)] += lam + ridge
    b += lam * prior
    if anchor:
        for t, (v, wt) in anchor.items():
            if t in idx:
                A[idx[t], idx[t]] += wt
                b[idx[t]] += wt * v
    r = np.linalg.solve(A, b)
    if not anchor:
        r = r - r[n > 0].mean() if (n > 0).any() else r - r.mean()
    return r


# ----------------------------------------------------------------------------- units
def pct_rank(x: np.ndarray, higher_better: bool) -> np.ndarray:
    v = np.asarray(x, float) if higher_better else -np.asarray(x, float)
    return np.round(100 * (v.argsort().argsort() + 0.5) / len(v)).astype(int)


def unit_ratings(tg: pd.DataFrame, teams: list, units: dict, ridge: float = 4.0) -> pd.DataFrame:
    """tg: one row per team-game with columns team, opp and the stat columns.
    units: name -> (fn(df) -> per-game value, higher_is_better_for_offense)."""
    idx = {t: i for i, t in enumerate(teams)}
    tg = tg[tg.team.isin(idx) & tg.opp.isin(idx)]
    N = len(teams)
    t = tg.team.map(idx).to_numpy()
    o = tg.opp.map(idx).to_numpy()
    X = np.zeros((len(tg), 2 * N))
    X[np.arange(len(tg)), t] = 1
    X[np.arange(len(tg)), N + o] = 1
    XtX = X.T @ X + ridge * np.eye(2 * N)
    out = {}
    for u, (fn, hi) in units.items():
        y = np.asarray(fn(tg), float)
        y = np.where(np.isfinite(y), y, np.nanmean(y))
        c = np.linalg.solve(XtX, X.T @ (y - y.mean()))
        off, de = c[:N], c[N:]
        out[f"{u}_off_raw"], out[f"{u}_def_raw"] = off + y.mean(), de + y.mean()
        out[f"{u}_off_adj"], out[f"{u}_def_adj"] = off, de
        out[f"{u}_off_pct"], out[f"{u}_def_pct"] = pct_rank(off, hi), pct_rank(de, not hi)
    return pd.DataFrame(out, index=teams)


def edge_text(phrases: tuple, off: str, de: str, op: float, dp: float) -> tuple[str, str]:
    diff = dp - op
    if abs(diff) < 10:
        return "", "Push. Neither side has a real edge here."
    holder = de if diff > 0 else off
    txt = phrases[1 if diff > 0 else 0].format(o=off, d=de)
    return holder, f"{'Big edge' if abs(diff) >= 30 else 'Edge'} {holder}: {txt}"


# ----------------------------------------------------------------------------- tape
def tale_of_the_tape(done: pd.DataFrame, teams: list, ratings: pd.Series, hfa: float, game_sd: float,
                     q_win: float, bad_loss: float, bench_pct: float = 0.75, close: float = 5,
                     wins_of=None) -> pd.DataFrame:
    """done: completed games (home, away, hs, as_, neutral). Wins count draws as 1/2."""
    rows = {t: dict(rs=0.0, ss=[], sov=[], qw=0, bl=0, cw=0, cl=0, w=0.0, gp=0) for t in teams}
    bench = float(np.quantile(ratings.reindex(teams).to_numpy(), bench_pct))
    for h, a, hs, as_, neu in done[["home", "away", "hs", "as_", "neutral"]].itertuples(index=False):
        for me, op, mine, theirs, home in ((h, a, hs, as_, True), (a, h, as_, hs, False)):
            if me not in rows:
                continue
            r = rows[me]
            site = 0 if neu else (hfa if home else -hfa)
            op_r = float(ratings.get(op, ratings.min())) - site  # opponent's rating as faced
            w = 1.0 if mine > theirs else 0.5 if mine == theirs else 0.0
            r["w"] += w
            r["gp"] += 1
            r["rs"] += w - float(normal_cdf((bench - op_r) / game_sd))
            r["ss"].append(op_r)
            if w == 1:
                r["sov"].append(op_r)
                if op_r >= q_win:
                    r["qw"] += 1
            if w == 0 and op_r <= bad_loss:
                r["bl"] += 1
            if abs(mine - theirs) <= close and mine != theirs:
                r["cw" if w == 1 else "cl"] += 1
    df = pd.DataFrame({t: dict(record_strength=v["rs"], schedule_strength=np.mean(v["ss"]) if v["ss"] else 0,
                               sov=np.mean(v["sov"]) if v["sov"] else -9, quality_wins=v["qw"], bad_losses=v["bl"],
                               close_w=v["cw"], close_l=v["cl"], gp=v["gp"])
                       for t, v in rows.items()}).T.astype(float)
    df["rating"] = ratings.reindex(teams).to_numpy()
    for k in ("record_strength", "schedule_strength", "sov"):
        df[f"{k}_rank"] = df[k].rank(ascending=False, method="min").astype(int)
        df[f"{k}_pct"] = pct_rank(df[k].to_numpy(), True)
    df["close_pct"] = pct_rank((df.close_w - df.close_l).to_numpy(), True)
    df["rating_pct"] = pct_rank(df.rating.to_numpy(), True)
    df["quality_wins_pct"] = pct_rank(df.quality_wins.to_numpy(), True)
    df["bad_losses_pct"] = pct_rank(df.bad_losses.to_numpy(), False)
    return df


# ----------------------------------------------------------------------------- history
def common_opponents(done: pd.DataFrame, a: str, b: str, names: dict | None = None) -> list[dict]:
    def res(t):
        out = {}
        for r in done[(done.home == t) | (done.away == t)].itertuples():
            op, home = (r.away, True) if r.home == t else (r.home, False)
            mine, theirs = (r.hs, r.as_) if home else (r.as_, r.hs)
            out.setdefault(op, []).append({"date": r.date, "home": home, "for": int(mine), "against": int(theirs),
                                           "res": "W" if mine > theirs else "D" if mine == theirs else "L"})
        return out
    ra, rb = res(a), res(b)
    common = sorted(set(ra) & set(rb) - {a, b})
    return [{"opp": o, "opp_name": (names or {}).get(o, o), "away": ra[o], "home": rb[o]} for o in common]


def head_to_head(all_done: pd.DataFrame, a: str, b: str, n: int = 8) -> list[dict]:
    g = all_done[((all_done.home == a) & (all_done.away == b)) | ((all_done.home == b) & (all_done.away == a))]
    g = g.sort_values("date", ascending=False).head(n)
    return [{"date": r.date, "season": int(r.season), "home": r.home, "away": r.away, "hs": int(r.hs), "as": int(r.as_),
             "kind": getattr(r, "kind", "REG")} for r in g.itertuples()]


# ----------------------------------------------------------------------------- swing
def stake_label(swing: float, labels) -> str:
    for cut, lab in labels:
        if abs(swing) >= cut:
            return lab
    return labels[-1][1]


def summarize_swing(mA: np.ndarray, mB: np.ndarray, teams: list, home: str, away: str, labels) -> dict:
    """mA/mB: [S, N] metric arrays from paired runs (A = home forced to win, B = away)."""
    idx = {t: i for i, t in enumerate(teams)}
    diff = mA - mB
    n = diff.shape[0]
    mean = diff.mean(0)
    moe = 1.96 * diff.std(0, ddof=1) / np.sqrt(n)
    out = {}
    for t in (home, away):
        i = idx[t]
        wr, lr = (mA, mB) if t == home else (mB, mA)
        iw, il = float(wr[:, i].mean()), float(lr[:, i].mean())
        out[t] = {"if_win": iw, "if_loss": il, "swing": iw - il, "moe": float(moe[i]), "label": stake_label(iw - il, labels)}
    order = np.argsort(-np.abs(mean))
    out["others"] = [{"team": teams[i], "delta_if_home_wins": float(mean[i]), "moe": float(moe[i])}
                     for i in order if teams[i] not in (home, away)][:3]
    out["n_pairs"] = n
    return out


# ----------------------------------------------------------------------------- odds
def describe_odds(home: str, away: str, line: dict | None, book_default: str = "DraftKings") -> dict:
    """line: spread_home, total, ml_home, ml_away (+ ml_draw for soccer). Never invents a price."""
    if not line or all(line.get(k) is None for k in ("spread_home", "ml_home", "total")):
        return {"source": "none"}
    o = {"source": "espn", "book": line.get("book") or book_default, **{k: line.get(k) for k in
         ("spread_home", "total", "ml_home", "ml_away", "ml_draw", "updated")}}
    s = o.get("spread_home")
    if s is not None:
        o["favorite"] = home if s < 0 else away
        o["spread_pts"] = abs(s)
    ph, pa, pd_ = american_to_prob(o.get("ml_home")), american_to_prob(o.get("ml_away")), american_to_prob(o.get("ml_draw"))
    if ph and pa:
        tot = ph + pa + (pd_ or 0)
        o["implied_home"], o["implied_away"] = ph / tot, pa / tot
        if pd_:
            o["implied_draw"] = pd_ / tot
    fav = o.get("favorite")
    o["headline"] = (f"{fav} −{o['spread_pts']}" if s else "Pick'em" if s == 0 else
                     f"{home} {o.get('ml_home')} / {away} {o.get('ml_away')}") + (f" · O/U {o['total']}" if o.get("total") else "")
    return o


def espn_line(comp: dict) -> dict | None:
    """DraftKings line ESPN embeds in a scoreboard competition."""
    od = (comp.get("odds") or [None])[0]
    if not od:
        return None

    def ml(x):
        try:
            return int(str(x).replace("+", ""))
        except (TypeError, ValueError):
            return None
    hm, aw = od.get("homeTeamOdds") or {}, od.get("awayTeamOdds") or {}
    mlh, mla = ml(hm.get("moneyLine")), ml(aw.get("moneyLine"))
    # newer payloads: moneyline.home.close.odds
    mlo = od.get("moneyline") or {}
    if mlh is None and mlo:
        mlh = ml(((mlo.get("home") or {}).get("close") or {}).get("odds"))
        mla = ml(((mlo.get("away") or {}).get("close") or {}).get("odds"))
    drw = ml(((od.get("drawOdds") or {}).get("moneyLine")) or (((mlo.get("draw") or {}).get("close") or {}).get("odds")))
    spread = od.get("spread")
    try:
        spread = float(spread) if spread is not None else None
    except ValueError:
        spread = None
    if spread is not None and od.get("details"):
        # ESPN's spread is from the home side; sanity-check against "details" (e.g. "BOS -1.5")
        pass
    tot = od.get("overUnder")
    return {"spread_home": spread, "total": float(tot) if tot not in (None, "") else None, "ml_home": mlh,
            "ml_away": mla, "ml_draw": drw, "book": (od.get("provider") or {}).get("name") or "DraftKings"}
