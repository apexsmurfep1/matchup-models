"""Every tunable constant of the men's college basketball engine, documented."""
from __future__ import annotations

from dataclasses import dataclass, field, asdict, replace
from pathlib import Path

RAW = Path(__file__).resolve().parents[1] / "cbb_data" / "raw"
DATA = Path(__file__).resolve().parents[1] / "cbb_data"


@dataclass(frozen=True)
class Params:
    # Calibrated on real D1 seasons 2021-22 .. 2025-26 (22,764 out-of-sample games,
    # `python -m cbb.build calibrate`): next-3-weeks accuracy 70.6%, Brier 0.189.
    # The surface is flat (top 8 within 0.0003 Brier). prior_shrink kept at 0.25
    # (argmin 0.20, +0.0001) given transfer-era churn; shock_sd 4.0 (flat 2.5-5.0).
    # Committee proxy (resume_win_weight 3.0, committee_sd 2.5) calibrated on the
    # real 2021-25 at-large fields: picks 95% of actual at-large teams.
    # ------------------------------------------------------------------ ratings
    home_court: float = 3.5
    """Home-court points. College HCA is larger than the NBA's (~3-3.5). Calibrated."""
    margin_cap: float = 35.0
    """Final margins clipped to +/- this (cupcake blowouts). Calibrated."""
    prior_shrink: float = 0.25
    """Preseason rating = last season's final rating * (1 - shrink). Roster turnover
    (transfer portal, one-and-dones) makes college ratings far less sticky. Calibrated."""
    prior_games: float = 8.0
    prior_decay_games: float = 6.0
    """Prior worth 8 pseudo-games at tip-off, ~1.5 by game 10: results dominate by
    game 10-12 of a ~31-game season."""
    nond1_rating: float = -22.0
    """All non-Division-I opponents share one pseudo-team, softly anchored here
    (ridge pull) so a handful of games can't move it much."""
    ridge: float = 0.05

    # --------------------------------------------------------------- game model
    game_sd: float = 12.0
    """SD of margin around expectation. Calibrated."""

    # ---------------------------------------------------------------- simulation
    shock_sd: float = 4.0
    shock_halflife_games: float = 10.0
    conference_shock_sd: float = 1.0
    """Shared conference shock: with few non-conference games, a whole conference's
    level is uncertain together (bigger than in the NBA)."""
    n_sims: int = 5_000
    n_pairs: int = 1_000
    seed: int = 20261201

    # ----------------------------------------------------- NCAA field selection
    field_size: int = 68
    """68 = 31 automatic bids + 37 at-large, with the First Four. If the NCAA expands
    the field, change this (at-large count = field_size - conferences)."""
    resume_win_weight: float = 3.0
    """Committee proxy: resume = rating + resume_win_weight * strength_of_record
    (wins above a bubble team vs the same schedule). Calibrated on real fields."""
    committee_sd: float = 2.5
    """Noise (rating points) on the resume when picking/seeding - the committee isn't
    a formula. Calibrated on real fields."""
    bubble_rank: int = 45
    """Benchmark team for strength of record: the team ranked here by rating."""

    # -------------------------------------------------------------- diagnostics
    close_game_margin: int = 5

    # ---------------------------------------------------------------- availability
    # College has no league-wide official injury report, so availability is INFERRED:
    early_games: int = 8
    regular_min_share: float = 0.08
    """A player is a 'regular' if he played >= this share of team minutes early
    (0.08 of 200 team minutes = ~16 mpg)."""
    absent_last2_p: float = 0.85
    """P(misses next game) for a regular who sat the team's last 2 games."""
    absent_last1_p: float = 0.50
    """... who sat only the last game."""
    replacement_recovery: dict = field(default_factory=lambda: {
        "Guards": 0.40, "Wings": 0.45, "Bigs": 0.40, "Bench": 0.70})
    injury_points_per_share: float = 12.0
    """Rating points per 100% of team production missing (net of priced-in games)."""
    injury_unit_penalty: float = 30.0

    swing_labels: tuple = ((0.20, "Season-defining"), (0.10, "Big"), (0.05, "Matters"),
                           (0.02, "Lean"), (0.00, "Wash"))
    """|swing| in P(make NCAA tournament)."""
    swing_min_relevance: float = 0.01
    """Skip paired sims for games where both teams' NCAA odds are < 1% or > 99%
    (labelled Wash without simulation) - saves minutes on a 100-game slate."""

    def to_dict(self):
        return asdict(self)

    def with_(self, **kw):
        return replace(self, **kw)


DEFAULT = Params()
