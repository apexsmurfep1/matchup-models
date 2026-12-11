"""
NFL tie-breaking and playoff seeding for ONE simulated (or real) season.

Implements the published NFL procedures (2024 rulebook) for:
  * division ties (2-club and 3+-club),
  * wild-card ties (2-club and 3+-club, incl. "reduce to one club per division"),
  * seeding division winners 1-4 and wild cards 5-7.

Steps implemented, in order:
  Division:  head-to-head, division record, common games, conference record,
             strength of victory, strength of schedule, coin toss.
  Wild card: head-to-head (2 clubs) / sweep (3+ clubs), conference record,
             common games (min 4), strength of victory, strength of schedule,
             coin toss.
Omitted (documented): combined points-rank steps, net points in common/all
games and net touchdowns. These sit between SOS and the coin toss and decide
well under 1% of real ties; the coin toss stands in for them.

Whenever a step eliminates a club but leaves several tied, the procedure
restarts at step 1 with the remaining clubs (as the rulebook requires).

Input is a "win matrix" W where W[i, j] = games team i won against team j
(a tie adds 0.5 to both) and G = W + W.T = games played between i and j.
"""
from __future__ import annotations

import numpy as np

from .league import TEAMS, DIVISION_OF, CONFERENCE_OF

_DIV_ID = {d: k for k, d in enumerate(sorted(set(DIVISION_OF.values())))}
DIV_OF_IDX = np.array([_DIV_ID[DIVISION_OF[t]] for t in TEAMS])
CONF_OF_IDX = np.array([0 if CONFERENCE_OF[t] == "AFC" else 1 for t in TEAMS])
DIV_MEMBERS = [np.where(DIV_OF_IDX == d)[0] for d in range(8)]
CONF_MEMBERS = [np.where(CONF_OF_IDX == c)[0] for c in range(2)]


class Standings:
    def __init__(self, W: np.ndarray, rng: np.random.Generator | None = None):
        self.W = W
        self.G = W + W.T
        self.games = self.G.sum(1)
        self.wins = W.sum(1)
        with np.errstate(invalid="ignore", divide="ignore"):
            self.pct = np.where(self.games > 0, self.wins / self.games, 0.0)
        self.rng = rng or np.random.default_rng(0)
        self._sov = None
        self._sos = None

    # ---------------------------------------------------------------- metrics
    def record_vs(self, i: int, opps: np.ndarray) -> float:
        g = self.G[i, opps].sum()
        return self.W[i, opps].sum() / g if g > 0 else np.nan

    @property
    def sov(self):
        if self._sov is None:
            w = self.W.sum(1)
            self._sov = np.where(w > 0, (self.W @ self.pct) / np.maximum(w, 1e-9), 0.0)
        return self._sov

    @property
    def sos(self):
        if self._sos is None:
            self._sos = (self.G @ self.pct) / np.maximum(self.games, 1e-9)
        return self._sos

    def _common_opps(self, grp: list[int]) -> np.ndarray:
        mask = np.all(self.G[grp] > 0, axis=0)
        mask[grp] = False
        return np.where(mask)[0]

    # ------------------------------------------------------------- tie-breaks
    def _keep_best(self, grp, vals):
        vals = np.asarray(vals, float)
        if np.all(np.isnan(vals)):
            return grp
        best = np.nanmax(vals)
        return [t for t, v in zip(grp, vals) if v >= best - 1e-9]

    def best_in_division(self, grp: list[int]) -> int:
        while len(grp) > 1:
            n = len(grp)
            steps = [
                lambda g: [self.record_vs(t, np.array([o for o in g if o != t])) for t in g],
                lambda g: [self.record_vs(t, DIV_MEMBERS[DIV_OF_IDX[t]]) for t in g],
                lambda g: [self.record_vs(t, c) if len(c := self._common_opps(g)) else np.nan for t in g],
                lambda g: [self.record_vs(t, CONF_MEMBERS[CONF_OF_IDX[t]]) for t in g],
                lambda g: [self.sov[t] for t in g],
                lambda g: [self.sos[t] for t in g],
            ]
            for step in steps:
                new = self._keep_best(grp, step(grp))
                if len(new) < n:
                    grp = new
                    break
            else:
                return int(self.rng.choice(grp))
        return grp[0]

    def best_in_wildcard(self, grp: list[int]) -> int:
        while len(grp) > 1:
            # Reduce to the highest-ranked club in each division first.
            by_div: dict[int, list[int]] = {}
            for t in grp:
                by_div.setdefault(DIV_OF_IDX[t], []).append(t)
            grp = [self.best_in_division(v) if len(v) > 1 else v[0] for v in by_div.values()]
            if len(grp) == 1:
                break
            n = len(grp)
            new = self._wc_steps(grp)
            if new is None:
                return int(self.rng.choice(grp))
            grp = new
            if len(grp) == n:  # defensive: should not happen
                return int(self.rng.choice(grp))
        return grp[0]

    def _wc_steps(self, grp: list[int]) -> list[int] | None:
        n = len(grp)
        if n == 2:
            a, b = grp
            if self.G[a, b] > 0 and self.W[a, b] != self.W[b, a]:
                return [a] if self.W[a, b] > self.W[b, a] else [b]
        else:
            for t in grp:
                others = [o for o in grp if o != t]
                if all(self.G[t, o] > 0 and self.W[t, o] == self.G[t, o] for o in others):
                    return [t]
            losers = [t for t in grp if all(self.G[t, o] > 0 and self.W[t, o] == 0
                                            for o in grp if o != t)]
            if losers and len(losers) < n:
                return [t for t in grp if t not in losers]
        steps = [
            lambda g: [self.record_vs(t, CONF_MEMBERS[CONF_OF_IDX[t]]) for t in g],
            lambda g: ([self.record_vs(t, c) for t in g]
                       if len(c := self._common_opps(g)) and all(self.G[t, c].sum() >= 4 for t in g)
                       else [np.nan] * len(g)),
            lambda g: [self.sov[t] for t in g],
            lambda g: [self.sos[t] for t in g],
        ]
        for step in steps:
            new = self._keep_best(grp, step(grp))
            if len(new) < n:
                return new
        return None

    # ----------------------------------------------------------------- ranking
    def rank(self, teams: list[int], kind: str) -> list[int]:
        """Order `teams` best-to-worst by win pct, breaking ties with `kind`."""
        remaining = list(teams)
        out = []
        pick = self.best_in_division if kind == "div" else self.best_in_wildcard
        while remaining:
            top = max(self.pct[t] for t in remaining)
            tied = [t for t in remaining if self.pct[t] >= top - 1e-9]
            best = tied[0] if len(tied) == 1 else pick(tied)
            out.append(best)
            remaining.remove(best)
        return out

    def division_winners(self) -> dict[int, int]:
        return {d: self.rank(list(m), "div")[0] for d, m in enumerate(DIV_MEMBERS)}

    def seeds(self) -> dict[int, list[int]]:
        """conference index -> [seed1..seed7] team indices."""
        winners = self.division_winners()
        out = {}
        for c in (0, 1):
            dw = [winners[d] for d in range(8) if CONF_OF_IDX[DIV_MEMBERS[d][0]] == c]
            top4 = self.rank(dw, "wc")
            rest = [t for t in CONF_MEMBERS[c] if t not in dw]
            # Wild cards: pick one at a time; the 'wc' ranker reduces each division
            # to its top club so a division's 3rd-place team can't jump its 2nd.
            wc = []
            pool = list(rest)
            while len(wc) < 3:
                top = max(self.pct[t] for t in pool)
                tied = [t for t in pool if self.pct[t] >= top - 1e-9]
                best = tied[0] if len(tied) == 1 else self.best_in_wildcard(tied)
                wc.append(best)
                pool.remove(best)
            out[c] = top4 + wc
        return out
