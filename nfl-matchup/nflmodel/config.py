"""
Every tunable constant in the engine lives here.

Each field is documented with (a) what it controls, (b) the starting value and
why, and (c) how `validate.calibrate()` treats it. Nothing else in the package
hard-codes a modelling constant - pass a `Params` instance around instead.
"""
from __future__ import annotations

from dataclasses import dataclass, field, asdict, replace


@dataclass(frozen=True)
class Params:
    # Defaults below were calibrated on real NFL data (nflverse, 2021-25 regular
    # seasons; `python build.py calibrate --data data_real`). The loss surface is
    # flat: the top ~10 settings differ by < 0.0002 Brier, so values were picked
    # from the best region rather than the single argmin (which preferred
    # prior_shrink=0 and shock_sd=11 by margins well inside Monte Carlo noise).
    # ------------------------------------------------------------------ ratings
    home_field: float = 1.5
    """Points added to the home team's expected margin. Classic NFL value was
    ~3.0; post-2020 data sits closer to 1.5-2.0. Calibrated (grid)."""

    margin_cap: float = 17.0
    """Final margins are clipped to +/- this before fitting, so blowouts of
    garbage-time inflation don't dominate a 17-game sample. Calibrated."""

    prior_shrink: float = 0.15
    """Preseason rating = last season's final rating * (1 - prior_shrink).
    0.20-0.30 is typical for NFL year-to-year regression. Calibrated."""

    prior_games: float = 6.0
    """Weight of the preseason prior, expressed in 'pseudo-games', before any
    games are played."""

    prior_decay_games: float = 4.5
    """The prior's weight decays as prior_games * exp(-n / prior_decay_games)
    where n = games the team has played. With 6 / 4.5 the prior is worth
    ~1.0 game at n=8 and ~0.6 at n=10, so current results dominate by mid-year."""

    ridge: float = 0.05
    """Tiny L2 penalty toward 0 on every team so the system is always solvable
    (e.g. week 1 with no prior). Not calibrated."""

    # --------------------------------------------------------------- game model
    game_sd: float = 14.0
    """SD of the final margin around the expected margin (normal model).
    P(home win) = Phi((r_home - r_away + HFA) / game_sd). NFL residual SD vs
    closing line is ~13-13.5. Calibrated."""

    # ---------------------------------------------------------------- simulation
    shock_sd: float = 7.0
    """SD (points) of the persistent per-team 'hidden truth' shock drawn once
    per simulated season. Represents rating uncertainty, not game noise."""

    shock_halflife_games: float = 6.0
    """Shock SD shrinks as games are observed:
    sd_t = shock_sd / sqrt(1 + n_t / shock_halflife_games)."""

    division_shock_sd: float = 1.0
    """Shared shock for all four teams in a division (captures the fact that
    division ratings are partly estimated off each other)."""

    conference_shock_sd: float = 0.5
    """Shared shock for all 16 teams in a conference (AFC vs NFC strength)."""

    n_sims: int = 10_000
    n_pairs: int = 1_000
    seed: int = 20261201

    # -------------------------------------------------------------- diagnostics
    quality_win_threshold: float = 3.0
    """A win counts as 'quality' if the opponent's current rating, adjusted
    for site (opponent at home => + home_field), is >= this. About the top
    third of the league."""

    bad_loss_threshold: float = -3.0
    """A loss counts as 'bad' if the site-adjusted opponent rating is <= this."""

    record_strength_benchmark_pct: float = 0.75
    """Strength of record compares actual wins to the expected wins of a team
    at this league percentile (a fringe playoff team) against the same schedule."""

    # ------------------------------------------------------------------- injuries
    injury_out_prob: dict = field(default_factory=lambda: {
        "OUT": 1.0, "IR": 1.0, "PUP": 1.0, "NFI": 1.0, "SUSPENDED": 1.0,
        "DOUBTFUL": 0.85, "QUESTIONABLE": 0.25, "ACTIVE": 0.0, "": 0.0,
    })
    """Probability a listed player misses the game, by official game status."""

    practice_adjust: dict = field(default_factory=lambda: {
        "DNP": 0.25, "LIMITED": 0.0, "FULL": -0.15,
    })
    """Additive tweak to a QUESTIONABLE player's miss probability from his
    final practice participation (Friday report)."""

    replacement_recovery: dict = field(default_factory=lambda: {
        "QB": 0.05, "RB": 0.35, "WR": 0.12, "TE": 0.25,
        "OL": 0.15, "DL": 0.20, "LB": 0.25, "DB": 0.15,
    })
    """Share of a missing player's production the next man up is expected to
    recover. Vulnerability = 100 * lost_share * (1 - recovery)."""

    injury_rating_weight: dict = field(default_factory=lambda: {
        "QB": 7.0, "RB": 0.6, "WR": 1.6, "TE": 0.8,
        "OL": 2.2, "DL": 1.8, "LB": 1.0, "DB": 1.8,
    })
    """Points of team rating lost when a group's vulnerability is 100.
    Effective rating = rating - sum(vuln/100 * weight). Game-only adjustment."""

    injury_unit_penalty: float = 35.0
    """Percentile points removed from a unit at vulnerability 100 (scaled
    linearly) when the injury layer adjusts Unit-vs-Unit sliders."""

    # -------------------------------------------------------------- swing labels
    swing_labels: tuple = (
        (0.30, "Season-defining"),
        (0.15, "Big"),
        (0.07, "Matters"),
        (0.03, "Lean"),
        (0.00, "Wash"),
    )
    """Absolute swing in playoff probability -> stake label."""

    def to_dict(self) -> dict:
        return asdict(self)

    def with_(self, **kw) -> "Params":
        return replace(self, **kw)


DEFAULT = Params()
