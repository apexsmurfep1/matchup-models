"""
NBA standings and tie-breaking for ONE (simulated or real) regular season.

Implements the NBA procedure (NBA tie-break rules, 2023-24 onward):

Two teams tied:                     Three or more teams tied:
 1. Head-to-head                     1. Division leader (beats non-leaders)
 2. Division leader (if exactly one) 2. Head-to-head among all tied teams
 3. Division record (same division)  3. Division record (only if all in one division)
 4. Conference record                4. Conference record
 5. Record vs playoff-eligible teams in own conference
 6. Record vs playoff-eligible teams in other conference
 7. Point differential (all games)
 8. Random draw

Whenever a step separates at least one team but leaves several tied, those
teams restart the procedure (two-team or multi-team as appropriate).

Approximation (documented): "playoff-eligible" is taken as the teams whose win%
places them in their conference's top 10 (Play-In range), with all teams tied
at the 10th spot included, rather than resolving it recursively.
"""
from __future__ import annotations

import numpy as np

from .league import TEAMS, DIVISION_OF, CONFERENCE_OF

DIV_LIST = sorted(set(DIVISION_OF.values()))
DIV_IDX = np.array([DIV_LIST.index(DIVISION_OF[t]) for t in TEAMS])
CONF_IDX = np.array([0 if CONFERENCE_OF[t] == "East" else 1 for t in TEAMS])
DIV_MEMBERS = [np.where(DIV_IDX == d)[0] for d in range(6)]
CONF_MEMBERS = [np.where(CONF_IDX == c)[0] for c in range(2)]


class Standings:
    def __init__(self, W: np.ndarray, pdiff: np.ndarray, rng: np.random.Generator | None = None):
        self.W = W
        self.G = W + W.T
        self.games = self.G.sum(1)
        self.wins = W.sum(1)
        self.pct = np.where(self.games > 0, self.wins / np.maximum(self.games, 1), 0.0)
        self.pdiff = pdiff
        self.rng = rng or np.random.default_rng(0)
        self.div_leader = np.zeros(len(TEAMS), bool)
        pe = np.zeros(len(TEAMS), bool)
        for c in (0, 1):
            m = CONF_MEMBERS[c]
            cut = np.sort(self.pct[m])[::-1][9]
            pe[m[self.pct[m] >= cut - 1e-9]] = True
        self.playoff_eligible = pe

    def rec(self, i: int, opps) -> float:
        opps = np.asarray(opps)
        if len(opps) == 0:
            return np.nan
        g = self.G[i, opps].sum()
        return self.W[i, opps].sum() / g if g > 0 else np.nan

    @staticmethod
    def _keep(grp, vals):
        v = np.asarray(vals, float)
        if np.all(np.isnan(v)) or np.nanmax(v) - np.nanmin(v) < 1e-12:
            return grp
        best = np.nanmax(v)
        return [t for t, x in zip(grp, v) if x >= best - 1e-9]

    def _steps(self, grp: list[int], within_division: bool):
        two = len(grp) == 2
        same_div = len({DIV_IDX[t] for t in grp}) == 1
        h2h = lambda g: [self.rec(t, [o for o in g if o != t]) for t in g]
        leader = lambda g: ([float(self.div_leader[t]) for t in g] if not within_division else [np.nan] * len(g))
        divrec = lambda g: ([self.rec(t, DIV_MEMBERS[DIV_IDX[t]]) for t in g] if same_div else [np.nan] * len(g))
        confrec = lambda g: [self.rec(t, CONF_MEMBERS[CONF_IDX[t]]) for t in g]
        pe_own = lambda g: [self.rec(t, [o for o in CONF_MEMBERS[CONF_IDX[t]] if self.playoff_eligible[o] and o != t]) for t in g]
        pe_oth = lambda g: [self.rec(t, [o for o in CONF_MEMBERS[1 - CONF_IDX[t]] if self.playoff_eligible[o]]) for t in g]
        pdiff = lambda g: [self.pdiff[t] for t in g]
        if two:
            return [h2h, leader, divrec, confrec, pe_own, pe_oth, pdiff]
        return [leader, h2h, divrec, confrec, pe_own, pe_oth, pdiff]

    def best(self, grp: list[int], within_division: bool = False) -> int:
        while len(grp) > 1:
            n = len(grp)
            for step in self._steps(grp, within_division):
                new = self._keep(grp, step(grp))
                if len(new) < n:
                    grp = new
                    break
            else:
                return int(self.rng.choice(grp))
        return grp[0]

    def rank(self, teams, within_division: bool = False) -> list[int]:
        remaining, out = list(teams), []
        while remaining:
            top = max(self.pct[t] for t in remaining)
            tied = [t for t in remaining if self.pct[t] >= top - 1e-9]
            b = tied[0] if len(tied) == 1 else self.best(tied, within_division)
            out.append(b)
            remaining.remove(b)
        return out

    def conference_seeds(self) -> dict[int, list[int]]:
        """conference index -> teams ordered seed 1..15 (before the Play-In)."""
        for d in range(6):
            self.div_leader[self.rank(DIV_MEMBERS[d], within_division=True)[0]] = True
        return {c: self.rank(CONF_MEMBERS[c]) for c in (0, 1)}
