"""
Monte Carlo NBA season: regular season -> standings (exact tie-breakers) ->
Play-In -> best-of-7 bracket -> Finals.

Per simulated season s:
  true[s,t] = rating_t + N(0, sd_t^2) + conf shock,  sd_t = shock_sd / sqrt(1 + n_t / shock_halflife_games)
  each remaining game: margin = true_h - true_a + HCA + game_sd * z,  z ~ N(0,1)
      (margins, not just winners, because point differential is a tie-breaker)
  Play-In (seeds 7-10): 7 hosts 8 (winner = 7 seed); 9 hosts 10 (loser out);
      loser(7v8) hosts winner(9v10) for the 8 seed.
  Playoffs: fixed bracket 1v8, 4v5, 3v6, 2v7, no re-seeding; best-of-7 in a
      2-2-1-1-1 format with games 1, 2, 5, 7 at the better seed; Finals home court
      to the better regular-season record.

Every random number is drawn up front in a fixed order and shape, independent
of any forced result -> paired swing simulations are exact.
"""
from __future__ import annotations

from dataclasses import dataclass

import numpy as np
import pandas as pd

from .config import Params, DEFAULT
from .league import TEAMS, TEAM_INDEX, N_TEAMS
from .ratings import normal_cdf
from .standings import Standings, CONF_IDX

HOME_PATTERN = np.array([1, 1, 0, 0, 1, 0, 1], bool)  # 2-2-1-1-1: True = higher seed hosts


def series_win_prob(r_high: float, r_low: float, params: Params = DEFAULT) -> dict:
    """Closed-form best-of-7 (2-2-1-1-1) for the better seed `high`.
    Returns P(high wins series) and the distribution of series length."""
    ph = float(normal_cdf((r_high - r_low + params.home_court) / params.game_sd))
    pa = float(normal_cdf((r_high - r_low - params.home_court) / params.game_sd))
    p = [ph if h else pa for h in HOME_PATTERN]
    # dynamic programme over (wins_high, wins_low)
    dist = {(0, 0): 1.0}
    win, length = 0.0, {4: 0.0, 5: 0.0, 6: 0.0, 7: 0.0}
    for g in range(7):
        nxt = {}
        for (a, b), pr in dist.items():
            for (da, db, q) in ((1, 0, p[g]), (0, 1, 1 - p[g])):
                st = (a + da, b + db)
                if st[0] == 4 or st[1] == 4:
                    length[g + 1] += pr * q
                    if st[0] == 4:
                        win += pr * q
                else:
                    nxt[st] = nxt.get(st, 0) + pr * q
        dist = nxt
    return {"p_high": win, "length": length}


def simulate_series(true_high: np.ndarray, true_low: np.ndarray, u: np.ndarray, params: Params = DEFAULT,
                    forced_high_wins: np.ndarray | None = None) -> tuple[np.ndarray, np.ndarray]:
    """Vectorised best-of-7. true_*: [S] ratings, u: [S,7] uniforms.
    Returns (high_won [S] bool, games_played [S])."""
    d = (true_high - true_low)[:, None]
    p = normal_cdf((d + np.where(HOME_PATTERN, params.home_court, -params.home_court)[None, :]) / params.game_sd)
    hw = u < p
    cw = np.cumsum(hw, 1)
    cl = np.cumsum(~hw, 1)
    done = (cw >= 4) | (cl >= 4)
    first = done.argmax(1)
    high_won = cw[np.arange(len(u)), first] >= 4
    if forced_high_wins is not None:
        high_won = forced_high_wins.copy()
    return high_won, first + 1


@dataclass
class SimResult:
    wins: np.ndarray        # [S,30]
    seed: np.ndarray        # [S,30] 1..15 regular-season seed
    playoffs: np.ndarray    # [S,30] bool - in the 16-team bracket (after Play-In)
    round_reached: np.ndarray  # [S,30] 0 none, 1 R1, 2 R2, 3 conf finals, 4 Finals, 5 champion
    true_rating: np.ndarray
    game_ids: list

    @property
    def n(self):
        return self.wins.shape[0]

    def metric(self, name: str) -> np.ndarray:
        return {
            "playoffs": self.playoffs, "top6": self.seed <= 6, "playin": (self.seed >= 7) & (self.seed <= 10),
            "top10": self.seed <= 10, "top_seed": self.seed == 1, "second_round": self.round_reached >= 2,
            "conf_finals": self.round_reached >= 3, "finals": self.round_reached >= 4,
            "champion": self.round_reached >= 5, "wins": self.wins,
        }[name].astype(float)

    def summary(self, last_year_wins: pd.Series | None = None) -> pd.DataFrame:
        df = pd.DataFrame({m: self.metric(m).mean(0) for m in
                           ("wins", "top6", "playin", "top10", "playoffs", "top_seed", "second_round",
                            "conf_finals", "finals", "champion")}, index=TEAMS).rename(columns={"wins": "exp_wins"})
        for k in range(1, 16):
            df[f"seed_{k}"] = (self.seed == k).mean(0)
        if last_year_wins is not None:
            df["beat_last_year"] = (self.wins > last_year_wins.reindex(TEAMS).to_numpy()[None, :]).mean(0)
        return df

    def win_distribution(self, team: str, lo: int = 0, hi: int = 82) -> list[float]:
        w = np.round(self.wins[:, TEAM_INDEX[team]]).astype(int)
        return (np.bincount(w, minlength=83)[: 83] / self.n).tolist()


def _base(sched: pd.DataFrame):
    W = np.zeros((N_TEAMS, N_TEAMS))
    pdiff = np.zeros(N_TEAMS)
    done = sched[sched.home_score.notna()]
    for h, a, hs, as_ in done[["home_team", "away_team", "home_score", "away_score"]].itertuples(index=False):
        i, j = TEAM_INDEX[h], TEAM_INDEX[a]
        if hs > as_:
            W[i, j] += 1
        else:
            W[j, i] += 1
        pdiff[i] += hs - as_
        pdiff[j] -= hs - as_
    return W, pdiff


def simulate_season(ratings: pd.Series, schedule: pd.DataFrame, params: Params = DEFAULT,
                    n_sims: int | None = None, seed: int | None = None,
                    forced: dict[str, str] | None = None, playoffs: bool = True) -> SimResult:
    p = params
    S = n_sims or p.n_sims
    rng = np.random.default_rng(p.seed if seed is None else seed)
    sched = schedule[schedule.game_type == "REG"]
    r = ratings.reindex(TEAMS).to_numpy(float)
    played = sched[sched.home_score.notna()]
    n_played = (np.bincount(played.home_team.map(TEAM_INDEX), minlength=N_TEAMS)
                + np.bincount(played.away_team.map(TEAM_INDEX), minlength=N_TEAMS))
    rem = sched[sched.home_score.isna()]
    rid = rem.game_id.tolist()
    h = rem.home_team.map(TEAM_INDEX).to_numpy()
    a = rem.away_team.map(TEAM_INDEX).to_numpy()
    hca = np.where(rem.location.to_numpy() == "Neutral", 0.0, p.home_court)

    # ---- fixed-order random draws ----
    sd_t = p.shock_sd / np.sqrt(1 + n_played / p.shock_halflife_games)
    true_r = (r[None, :] + rng.standard_normal((S, N_TEAMS)) * sd_t[None, :]
              + (rng.standard_normal((S, 2)) * p.conference_shock_sd)[:, CONF_IDX])
    z = rng.standard_normal((S, len(rid)))
    u_playin = rng.random((S, 6))
    u_series = rng.random((S, 15, 7))
    sub_seeds = rng.integers(0, 2**31 - 1, S)

    margin = true_r[:, h] - true_r[:, a] + hca[None, :] + p.game_sd * z
    margin = np.where(np.abs(margin) < 0.5, np.sign(margin + 1e-9) * 1.0, margin)  # no ties in basketball
    if forced:
        for k, gid in enumerate(rid):
            if gid in forced:
                want_home = forced[gid] == TEAMS[h[k]]
                margin[:, k] = np.abs(margin[:, k]) * (1 if want_home else -1)
    home_won = margin > 0

    W0, pd0 = _base(sched)
    wins = np.empty((S, N_TEAMS))
    seed_arr = np.zeros((S, N_TEAMS), np.int8)
    in_po = np.zeros((S, N_TEAMS), bool)
    reached = np.zeros((S, N_TEAMS), np.int8)
    pd_sim = pd0[None, :] + (np.zeros((S, N_TEAMS)))
    np.add.at(pd_sim.T, h, margin.T)
    np.add.at(pd_sim.T, a, -margin.T)

    for s in range(S):
        W = W0.copy()
        hw = home_won[s]
        np.add.at(W, (h[hw], a[hw]), 1.0)
        np.add.at(W, (a[~hw], h[~hw]), 1.0)
        st = Standings(W, pd_sim[s], np.random.default_rng(sub_seeds[s]))
        wins[s] = st.wins
        seeds = st.conference_seeds()
        if not playoffs:
            for c, lst in seeds.items():
                for k, t in enumerate(lst):
                    seed_arr[s, t] = k + 1
            continue
        tr = true_r[s]
        brackets = {}
        for c, lst in seeds.items():
            for k, t in enumerate(lst):
                seed_arr[s, t] = k + 1
            brackets[c] = _play_in(lst, tr, u_playin[s, 3 * c: 3 * c + 3], p)
            for t in brackets[c]:
                in_po[s, t] = True
                reached[s, t] = 1
        champs = []
        for c in (0, 1):
            champs.append(_bracket(brackets[c], tr, u_series[s, 7 * c: 7 * c + 7], reached[s], p))
        a_, b_ = champs
        hi, lo = (a_, b_) if (st.wins[a_], -st.pdiff[a_]) >= (st.wins[b_], -st.pdiff[b_]) else (b_, a_)
        hw_, _ = simulate_series(tr[[hi]], tr[[lo]], u_series[s, 14][None, :], p)
        reached[s, hi if hw_[0] else lo] = 5

    return SimResult(wins, seed_arr, in_po, reached, true_r, rid)


def _game(hi: int, lo: int, tr, uk, p) -> tuple[int, int]:
    ph = normal_cdf((tr[hi] - tr[lo] + p.home_court) / p.game_sd)
    return (hi, lo) if uk < ph else (lo, hi)


def _play_in(order: list[int], tr, u, p) -> list[int]:
    """Returns the 8 playoff teams in seed order 1..8."""
    s7, s8, s9, s10 = order[6:10]
    w78, l78 = _game(s7, s8, tr, u[0], p)
    w910, _ = _game(s9, s10, tr, u[1], p)
    w_last, _ = _game(l78, w910, tr, u[2], p)
    return order[:6] + [w78, w_last]


def _bracket(eight: list[int], tr, u, reached, p) -> int:
    """eight = seeds 1..8. u: [7 series, 7 games]. Updates `reached` in place."""
    def series(x, y, uk, rnd):
        hi, lo = (x, y) if eight.index(x) < eight.index(y) else (y, x)
        won, _ = simulate_series(tr[[hi]], tr[[lo]], uk[None, :], p)
        w = hi if won[0] else lo
        reached[w] = max(reached[w], rnd)
        return w
    s = eight
    r1 = [series(s[0], s[7], u[0], 2), series(s[3], s[4], u[1], 2),
          series(s[2], s[5], u[2], 2), series(s[1], s[6], u[3], 2)]
    r2 = [series(r1[0], r1[1], u[4], 3), series(r1[2], r1[3], u[5], 3)]
    return series(r2[0], r2[1], u[6], 4)
