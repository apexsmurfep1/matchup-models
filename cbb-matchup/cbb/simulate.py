"""
Monte Carlo men's college basketball season.

Per simulated season (vectorised across sims, in chunks):
 1. true rating = rating + team shock (sd shrinks with games) + conference shock.
 2. Every remaining regular-season game: margin = true_h - true_a + HCA + game_sd * z.
 3. Conference standings from conference games -> conference-tournament seeds
    (approximation: ties broken by overall win% then by the simulated true rating;
    each conference's own tie-break rules are not modelled).
 4. Conference tournaments: single elimination with byes for top seeds, neutral
    court, all members up to 16 (Ivy: top 4). Winner = automatic bid.
 5. Selection (committee proxy, calibrated on real fields in validate.py):
        resume = true rating + resume_win_weight * SOR + N(0, committee_sd)
        SOR    = wins - expected wins of the bubble-rank team vs the same schedule
    Auto bids + the best (field_size - #auto) remaining resumes.
 6. Seeding: S-curve on resume. First Four = the 4 lowest-resume at-large teams
    (two games for 11-line slots) and the 4 lowest-resume automatic qualifiers
    (two games for 16-line slots). Regions snake the S-curve; region of overall
    #1 meets region 4 in the Final Four. All tournament games neutral.

Randomness is drawn in fixed order/shape regardless of forced results, so paired
(swing) simulations with the same seed differ only in the forced game.
"""
from __future__ import annotations

from dataclasses import dataclass
from math import erf, sqrt

import numpy as np
import pandas as pd

from .config import Params, DEFAULT
from .data import NONDI
from .ratings import map_ids, normal_cdf

BRACKET16 = [1, 16, 8, 9, 5, 12, 4, 13, 6, 11, 3, 14, 7, 10, 2, 15]
ROUNDS = ["field", "R64", "R32", "S16", "E8", "F4", "title_game", "champion"]


def _phi(x):
    return 0.5 * (1 + erf(x / sqrt(2)))


def seed_positions(P: int) -> list[int]:
    """Standard bracket order of seeds 1..P (1 meets P, winners meet 2-vs-(P-1) side last)."""
    order = [1]
    while len(order) < P:
        m = len(order) * 2 + 1
        order = [x for s in order for x in (s, m - s)]
    return order


@dataclass
class SimResult:
    ids: list
    wins: np.ndarray
    conf_w: np.ndarray
    conf_l: np.ndarray
    reg_champ: np.ndarray     # conference regular-season champion (bool)
    auto: np.ndarray          # won conference tournament
    field: np.ndarray         # in the NCAA field
    seed: np.ndarray          # 0 or 1..16
    reached: np.ndarray       # index into ROUNDS (0 = field incl. First Four ... 7 = champion); -1 = not in

    @property
    def n(self):
        return self.wins.shape[0]

    def metric(self, name: str) -> np.ndarray:
        r = self.reached
        return {"ncaa": self.field, "auto": self.auto, "at_large": self.field & ~self.auto,
                "reg_champ": self.reg_champ, "top4_seed": (self.seed >= 1) & (self.seed <= 4),
                "first_four": (r == 0), "r32": r >= 2, "s16": r >= 3, "e8": r >= 4, "f4": r >= 5,
                "title_game": r >= 6, "champion": r >= 7, "wins": self.wins}[name].astype(float)

    def summary(self) -> pd.DataFrame:
        cols = ["ncaa", "auto", "at_large", "reg_champ", "top4_seed", "r32", "s16", "e8", "f4", "title_game",
                "champion"]
        df = pd.DataFrame({c: self.metric(c).mean(0) for c in cols}, index=self.ids)
        df["exp_wins"] = self.wins.mean(0)
        df["exp_conf_w"] = self.conf_w.mean(0)
        df["exp_conf_l"] = self.conf_l.mean(0)
        sd = self.seed
        for k in range(1, 17):
            df[f"seed_{k}"] = (sd == k).mean(0)
        f = self.field.mean(0)
        df["avg_seed"] = np.where(f > 0, (sd * (sd > 0)).sum(0) / np.maximum((sd > 0).sum(0), 1), np.nan)
        return df.drop(index=NONDI, errors="ignore")


class Season:
    """Static structure of one season, built once and reused for every simulation."""

    def __init__(self, ratings: pd.Series, teams: pd.DataFrame, games: pd.DataFrame, season: int,
                 params: Params = DEFAULT):
        self.p = params
        self.ids = list(ratings.index)
        self.idx = {t: i for i, t in enumerate(self.ids)}
        self.N = len(self.ids)
        self.r = ratings.to_numpy(float)
        tm = teams[(teams.season == season) & teams.team_id.isin(self.ids)].drop_duplicates("team_id").set_index("team_id")
        self.conf = np.array([tm.conf.get(t, "Independent") if t != NONDI else "NONDI" for t in self.ids])
        confs = sorted(c for c in set(self.conf) if c not in ("Independent", "NONDI"))
        self.conf_members = {c: np.where(self.conf == c)[0] for c in confs if (self.conf == c).sum() >= 4}
        self.conf_list = list(self.conf_members)
        cidx = {c: k for k, c in enumerate(self.conf_list)}
        self.conf_of = np.array([cidx.get(c, -1) for c in self.conf])
        self.d1 = np.array([t != NONDI for t in self.ids])

        sched = games[(games.season == season) & (games.kind == "REG")]
        h, a = map_ids(sched.home_id, self.idx), map_ids(sched.away_id, self.idx)
        ok = h != a
        sched, h, a = sched[ok], h[ok], a[ok]
        done = sched.home_score.notna().to_numpy()
        conf_g = (sched.conf_game.to_numpy() & (self.conf_of[h] == self.conf_of[a]) & (self.conf_of[h] >= 0))
        hw = (sched.home_score > sched.away_score).to_numpy()
        # completed results
        self.base_w = np.zeros(self.N)
        self.base_cw = np.zeros(self.N)
        self.base_cl = np.zeros(self.N)
        np.add.at(self.base_w, h[done & hw], 1)
        np.add.at(self.base_w, a[done & ~hw], 1)
        np.add.at(self.base_cw, h[done & hw & conf_g], 1)
        np.add.at(self.base_cw, a[done & ~hw & conf_g], 1)
        np.add.at(self.base_cl, a[done & hw & conf_g], 1)
        np.add.at(self.base_cl, h[done & ~hw & conf_g], 1)
        self.n_played = np.bincount(h[done], minlength=self.N) + np.bincount(a[done], minlength=self.N)
        # remaining
        rem = ~done
        self.rid = sched.game_id.to_numpy()[rem].tolist()
        self.rh, self.ra = h[rem], a[rem]
        self.rconf = conf_g[rem]
        self.rhca = np.where(sched.neutral.to_numpy()[rem], 0.0, params.home_court)
        self.games_total = np.bincount(h, minlength=self.N) + np.bincount(a, minlength=self.N)
        # strength-of-record benchmark: expected wins of the bubble-rank team vs each schedule
        d1r = np.sort(self.r[self.d1])[::-1]
        bench = d1r[min(params.bubble_rank, len(d1r)) - 1]
        hca = np.where(sched.neutral.to_numpy(), 0.0, params.home_court)
        e_home = normal_cdf((bench - self.r[a] + hca) / params.game_sd)    # bench playing at home vs a
        e_away = normal_cdf((bench - self.r[h] - hca) / params.game_sd)
        self.bench_w = np.zeros(self.N)
        np.add.at(self.bench_w, h, e_home)
        np.add.at(self.bench_w, a, e_away)
        self.tourney_cap = {c: (4 if c.lower().startswith("ivy") else 16) for c in self.conf_list}


def simulate_season(season: Season, n_sims: int | None = None, seed: int | None = None,
                    forced: dict | None = None, chunk: int = 1000) -> SimResult:
    p, S0 = season.p, (n_sims or season.p.n_sims)
    rng = np.random.default_rng(p.seed if seed is None else seed)
    N, G = season.N, len(season.rid)
    sd_t = p.shock_sd / np.sqrt(1 + season.n_played / p.shock_halflife_games)
    sd_t[~season.d1] = 0.0
    forced_cols = []
    if forced:
        for k, gid in enumerate(season.rid):
            if gid in forced:
                forced_cols.append((k, season.idx.get(forced[gid]) == season.rh[k]))
    outs = []
    for start in range(0, S0, chunk):
        S = min(chunk, S0 - start)
        # ---- fixed-order random draws ----
        shock = rng.standard_normal((S, N)) * sd_t
        cshock = rng.standard_normal((S, len(season.conf_list) + 1)) * p.conference_shock_sd
        z = rng.standard_normal((S, G)).astype(np.float32)
        u_ct = rng.random((S, len(season.conf_list), 16))
        noise = rng.standard_normal((S, N)) * p.committee_sd
        u_tb = rng.random((S, N)) * 1e-6
        u_nc = rng.random((S, 70))

        cs = np.concatenate([cshock[:, :-1], np.zeros((S, 1))], 1)
        true = season.r[None, :] + shock + cs[:, season.conf_of]
        m = true[:, season.rh] - true[:, season.ra] + season.rhca[None, :] + p.game_sd * z
        for k, home_wins in forced_cols:
            m[:, k] = np.abs(m[:, k]) * (1 if home_wins else -1) + (1 if home_wins else -1) * 0.5
        hw = m > 0
        wins = np.tile(season.base_w, (S, 1))
        cw = np.tile(season.base_cw, (S, 1))
        cl = np.tile(season.base_cl, (S, 1))
        H = np.zeros((G, N), np.float32)
        A = np.zeros((G, N), np.float32)
        H[np.arange(G), season.rh] = 1
        A[np.arange(G), season.ra] = 1
        hwf = hw.astype(np.float32)
        wins += hwf @ H + (1 - hwf) @ A
        Hc, Ac = H * season.rconf[:, None], A * season.rconf[:, None]
        cw += hwf @ Hc + (1 - hwf) @ Ac
        cl += (1 - hwf) @ Hc + hwf @ Ac

        reg_champ = np.zeros((S, N), bool)
        auto = np.zeros((S, N), bool)
        cpct = cw / np.maximum(cw + cl, 1)
        opct = wins / np.maximum(season.games_total, 1)
        key = cpct + 1e-3 * opct + 1e-5 * (true / 40) + u_tb
        for ci, c in enumerate(season.conf_list):
            mem = season.conf_members[c]
            order = mem[np.argsort(-key[:, mem], axis=1)]          # [S, n] seeds 1..n
            reg_champ[np.arange(S), order[:, 0]] = True
            n = min(len(mem), season.tourney_cap[c])
            P = 1 << (n - 1).bit_length()
            slots = np.full((S, P), -1)
            for pos, sd in enumerate(seed_positions(P)):
                if sd <= n:
                    slots[:, pos] = order[:, sd - 1]
            g = 0
            while slots.shape[1] > 1:
                x, y = slots[:, 0::2], slots[:, 1::2]
                both = (x >= 0) & (y >= 0)
                tx = np.take_along_axis(true, np.maximum(x, 0), 1)
                ty = np.take_along_axis(true, np.maximum(y, 0), 1)
                px = normal_cdf((tx - ty) / p.game_sd)
                u = u_ct[:, ci, g:g + x.shape[1]] if g + x.shape[1] <= 16 else np.random.default_rng(g).random(x.shape)
                g = (g + x.shape[1]) % 16
                winx = np.where(both, u < px, y < 0)
                slots = np.where(winx, x, y)
            auto[np.arange(S), slots[:, 0]] = True

        sor = wins - season.bench_w[None, :]
        resume = true + p.resume_win_weight * sor + noise
        resume[:, ~season.d1] = -1e9
        field = np.zeros((S, N), bool)
        seed_arr = np.zeros((S, N), np.int8)
        reached = np.full((S, N), -1, np.int8)
        n_at = p.field_size - len(season.conf_list)
        for s in range(S):
            a_idx = np.where(auto[s])[0]
            pool = np.where(~auto[s] & season.d1)[0]
            at = pool[np.argsort(-resume[s, pool])[:n_at]]
            _bracket(s, a_idx, at, resume[s], true[s], u_nc[s], field, seed_arr, reached, p)
        outs.append((wins, cw, cl, reg_champ, auto, field, seed_arr, reached))
    cat = [np.concatenate([o[k] for o in outs]) for k in range(8)]
    return SimResult(season.ids, *cat)


def _bracket(s, autos, atl, res, tr, u, field, seed_arr, reached, p):
    field[s, autos] = True
    field[s, atl] = True
    reached[s, autos] = 0
    reached[s, atl] = 0
    ff_at = atl[np.argsort(res[atl])[:4]]          # 4 lowest at-large
    ff_au = autos[np.argsort(res[autos])[:4]]      # 4 lowest automatic qualifiers
    main = np.setdiff1d(np.concatenate([autos, atl]), np.concatenate([ff_at, ff_au]))
    main = main[np.argsort(-res[main])]            # 60 teams, S-curve order
    k = 0

    def game(a, b):
        nonlocal k
        w = a if u[k % 70] < _phi((tr[a] - tr[b]) / p.game_sd) else b
        k += 1
        return w
    ff = [game(ff_at[0], ff_at[3]), game(ff_at[1], ff_at[2]), game(ff_au[0], ff_au[3]), game(ff_au[1], ff_au[2])]
    curve = list(main[:42]) + ff[:2] + list(main[42:60]) + ff[2:]   # 11-line and 16-line First Four slots
    for t in np.concatenate([ff_at, ff_au]):
        seed_arr[s, t] = 11 if t in ff_at else 16
    regions = [[None] * 17 for _ in range(4)]
    for rank, t in enumerate(curve[:64]):
        line, pos = divmod(rank, 4)
        reg = pos if line % 2 == 0 else 3 - pos
        regions[reg][line + 1] = t
        seed_arr[s, t] = line + 1
        reached[s, t] = 1
    champs = []
    for reg in regions:
        cur = [reg[sd] for sd in BRACKET16]
        rnd = 2
        while len(cur) > 1:
            cur = [game(cur[i], cur[i + 1]) for i in range(0, len(cur), 2)]
            for t in cur:
                reached[s, t] = rnd
            rnd += 1
        champs.append(cur[0])                       # region winner reached = 5 (Final Four)
    f1, f2 = game(champs[0], champs[3]), game(champs[1], champs[2])
    reached[s, f1] = reached[s, f2] = 6
    reached[s, game(f1, f2)] = 7
