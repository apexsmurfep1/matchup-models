"""
Monte Carlo season simulation.

For each simulated season s:
  1. Draw hidden shocks (persist for the whole season):
        team_t  ~ N(0, sd_t^2),  sd_t = shock_sd / sqrt(1 + n_t / shock_halflife_games)
        div_d   ~ N(0, division_shock_sd^2)
        conf_c  ~ N(0, conference_shock_sd^2)
     true_rating[s, t] = rating_t + team_t + div_{d(t)} + conf_{c(t)}
  2. Play every remaining regular-season game:
        P(home) = Phi((true_h - true_a + HFA) / game_sd)
  3. Apply exact NFL tie-breakers -> division winners, seeds 1-7 per conference.
  4. Play the 14-team bracket (seed 1 bye, re-seeding, higher seed hosts, SB neutral).

All randomness comes from ONE numpy Generator seeded by `seed`, and every
random number is drawn in a fixed order and shape that does NOT depend on any
forced result. That is what makes paired (swing) simulations valid: two runs
with the same seed differ only in the game(s) you force.
"""
from __future__ import annotations

from dataclasses import dataclass

import numpy as np
import pandas as pd

from .config import Params, DEFAULT
from .league import TEAMS, TEAM_INDEX, N_TEAMS
from .ratings import normal_cdf
from .tiebreak import Standings, DIV_OF_IDX, CONF_OF_IDX


@dataclass
class SimResult:
    wins: np.ndarray          # [S, 32] regular-season wins
    seed: np.ndarray          # [S, 32] 0 = missed playoffs, else 1..7
    div_win: np.ndarray       # [S, 32] bool
    conf_champ: np.ndarray    # [S, 32] bool
    sb_win: np.ndarray        # [S, 32] bool
    true_rating: np.ndarray   # [S, 32]
    game_ids: list            # remaining game ids, column order of `home_won`
    home_won: np.ndarray      # [S, n_remaining] bool

    @property
    def n(self) -> int:
        return self.wins.shape[0]

    def metric(self, name: str) -> np.ndarray:
        """[S, 32] indicator/value array for a named downstream metric."""
        return {
            "playoffs": self.seed > 0,
            "division": self.div_win,
            "bye": self.seed == 1,
            "conference": self.conf_champ,
            "super_bowl": self.sb_win,
            "wins": self.wins,
        }[name].astype(float)

    def summary(self, last_year_wins: pd.Series | None = None) -> pd.DataFrame:
        df = pd.DataFrame({
            "exp_wins": self.wins.mean(0),
            "playoffs": (self.seed > 0).mean(0),
            "division": self.div_win.mean(0),
            "bye": (self.seed == 1).mean(0),
            "conference": self.conf_champ.mean(0),
            "super_bowl": self.sb_win.mean(0),
        }, index=TEAMS)
        for k in range(1, 8):
            df[f"seed_{k}"] = (self.seed == k).mean(0)
        if last_year_wins is not None:
            lw = last_year_wins.reindex(TEAMS).to_numpy()
            df["beat_last_year"] = (self.wins > lw[None, :]).mean(0)
        return df

    def win_distribution(self, team: str) -> np.ndarray:
        w = np.floor(self.wins[:, TEAM_INDEX[team]] + 1e-9).astype(int)
        return np.bincount(w, minlength=18)[:18] / self.n


def _base_matrix(season_games: pd.DataFrame) -> np.ndarray:
    W = np.zeros((N_TEAMS, N_TEAMS))
    done = season_games[season_games["home_score"].notna()]
    for h, a, hs, as_ in done[["home_team", "away_team", "home_score", "away_score"]].itertuples(index=False):
        i, j = TEAM_INDEX[h], TEAM_INDEX[a]
        if hs > as_:
            W[i, j] += 1
        elif as_ > hs:
            W[j, i] += 1
        else:
            W[i, j] += 0.5
            W[j, i] += 0.5
    return W


def draw_shocks(rng: np.random.Generator, n_sims: int, n_played: np.ndarray, p: Params) -> np.ndarray:
    sd_t = p.shock_sd / np.sqrt(1 + n_played / p.shock_halflife_games)
    team = rng.standard_normal((n_sims, N_TEAMS)) * sd_t[None, :]
    div = rng.standard_normal((n_sims, 8)) * p.division_shock_sd
    conf = rng.standard_normal((n_sims, 2)) * p.conference_shock_sd
    return team + div[:, DIV_OF_IDX] + conf[:, CONF_OF_IDX]


def simulate_season(ratings: pd.Series, schedule: pd.DataFrame, params: Params = DEFAULT,
                    n_sims: int | None = None, seed: int | None = None,
                    forced: dict[str, str] | None = None,
                    playoffs: bool = True) -> SimResult:
    """Simulate the rest of one season.

    ratings   : Series indexed by team (points vs average, neutral field)
    schedule  : that season's REG games (nflverse schema); rows with scores are
                treated as final, rows without are simulated.
    forced    : {game_id: winning_team} - force outcomes (used by swing analysis).
    """
    p = params
    S = n_sims or p.n_sims
    rng = np.random.default_rng(p.seed if seed is None else seed)
    sched = schedule[schedule["game_type"] == "REG"]
    r = ratings.reindex(TEAMS).to_numpy(float)

    played = sched[sched["home_score"].notna()]
    n_played = (np.bincount(played["home_team"].map(TEAM_INDEX), minlength=N_TEAMS)
                + np.bincount(played["away_team"].map(TEAM_INDEX), minlength=N_TEAMS))
    remaining = sched[sched["home_score"].isna()]
    rid = remaining["game_id"].tolist()
    h = remaining["home_team"].map(TEAM_INDEX).to_numpy()
    a = remaining["away_team"].map(TEAM_INDEX).to_numpy()
    neutral = (remaining.get("location", pd.Series("Home", index=remaining.index)) == "Neutral").to_numpy()

    # ---- fixed-order random draws (do not reorder: pairing depends on it) ----
    true_r = r[None, :] + draw_shocks(rng, S, n_played, p)
    u_games = rng.random((S, len(rid)))
    u_po = rng.random((S, 13))
    sim_seeds = rng.integers(0, 2**31 - 1, S)

    hfa = p.home_field * (~neutral)
    p_home = normal_cdf((true_r[:, h] - true_r[:, a] + hfa[None, :]) / p.game_sd)
    home_won = u_games < p_home
    if forced:
        for k, gid in enumerate(rid):
            if gid in forced:
                home_won[:, k] = forced[gid] == TEAMS[h[k]]

    W0 = _base_matrix(sched)
    wins = np.empty((S, N_TEAMS))
    seed_arr = np.zeros((S, N_TEAMS), dtype=np.int8)
    div_win = np.zeros((S, N_TEAMS), dtype=bool)
    conf_ch = np.zeros((S, N_TEAMS), dtype=bool)
    sb = np.zeros((S, N_TEAMS), dtype=bool)

    for s in range(S):
        W = W0.copy()
        hw = home_won[s]
        np.add.at(W, (h[hw], a[hw]), 1.0)
        np.add.at(W, (a[~hw], h[~hw]), 1.0)
        st = Standings(W, np.random.default_rng(sim_seeds[s]))
        wins[s] = st.wins
        seeds = st.seeds()
        for c, lst in seeds.items():
            for k, t in enumerate(lst):
                seed_arr[s, t] = k + 1
                if k < 4:
                    div_win[s, t] = True
        if playoffs:
            champ_a, champ_n = (_play_conference(seeds[c], true_r[s], u_po[s, 6 * c: 6 * c + 6], p)
                                for c in (0, 1))
            conf_ch[s, champ_a] = conf_ch[s, champ_n] = True
            pa = normal_cdf((true_r[s, champ_a] - true_r[s, champ_n]) / p.game_sd)
            sb[s, champ_a if u_po[s, 12] < pa else champ_n] = True

    return SimResult(wins, seed_arr, div_win, conf_ch, sb, true_r, rid, home_won)


def _play_conference(seeds: list[int], tr: np.ndarray, u: np.ndarray, p: Params) -> int:
    def game(hi, lo, uk):  # hi = better seed, hosts
        ph = normal_cdf((tr[hi] - tr[lo] + p.home_field) / p.game_sd)
        return hi if uk < ph else lo

    rank = {t: k for k, t in enumerate(seeds)}
    alive = [seeds[0]]
    for k, (x, y) in enumerate(((1, 6), (2, 5), (3, 4))):
        alive.append(game(seeds[x], seeds[y], u[k]))
    alive.sort(key=rank.get)
    w1 = game(alive[0], alive[3], u[3])
    w2 = game(alive[1], alive[2], u[4])
    hi, lo = sorted((w1, w2), key=rank.get)
    return game(hi, lo, u[5])
