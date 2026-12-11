"""
Every tunable constant of the NBA engine, documented. Nothing else in the
package hard-codes a modelling constant: pass a `Params` around instead.
"""
from __future__ import annotations

from dataclasses import dataclass, field, asdict, replace
from pathlib import Path


@dataclass(frozen=True)
class Params:
    # Calibrated on real NBA data, 2021-22 .. 2025-26 regular seasons (5,344
    # out-of-sample games; `python build.py calibrate`). The surface is flat:
    # the top 8 settings differ by < 0.0002 Brier. prior_shrink is kept at 0.20
    # (spec range 0.15-0.25; argmin 0.10 better by 0.00001). shock_sd 4.0 sits
    # between the playoff-Brier optimum (5.5) and the title-Brier optimum (2.5).
    # ------------------------------------------------------------------ ratings
    home_court: float = 2.0
    """Points added to the home team's expected margin. Classic NBA value ~3.0;
    recent seasons sit nearer 2-2.5. Calibrated."""

    margin_cap: float = 25.0
    """Final margins clipped to +/- this before fitting (garbage time). Calibrated."""

    prior_shrink: float = 0.20
    """Preseason rating = last season's final rating * (1 - prior_shrink). Calibrated."""

    prior_games: float = 14.0
    """Prior weight in pseudo-games before any games are played."""

    prior_decay_games: float = 12.0
    """Prior weight = prior_games * exp(-n / prior_decay_games). With 14 / 12 the
    prior is worth ~2.6 games at n=20 and ~1.8 at n=25: current results dominate
    by game 20-25, as the spec asks."""

    recency_halflife_games: float | None = None
    """Optional exponential down-weighting of older games (None = equal weight)."""

    ridge: float = 0.05

    # --------------------------------------------------------------- game model
    game_sd: float = 13.0
    """SD of the final margin around the expected margin (normal model).
    NBA residual SD vs closing line is ~11.5-12.5. Calibrated."""

    # ---------------------------------------------------------------- simulation
    shock_sd: float = 4.0
    """SD (points) of the persistent per-team shock drawn once per simulated season."""

    shock_halflife_games: float = 20.0
    """sd_t = shock_sd / sqrt(1 + n_t / shock_halflife_games)."""

    conference_shock_sd: float = 0.5
    """Shared East/West shock."""

    n_sims: int = 10_000
    n_pairs: int = 1_000
    seed: int = 20261201

    # -------------------------------------------------------------- diagnostics
    quality_win_threshold: float = 4.0
    """Win vs an opponent whose site-adjusted rating >= this (roughly top 8)."""

    bad_loss_threshold: float = -4.0
    """Loss vs an opponent whose site-adjusted rating <= this (roughly bottom 8)."""

    record_strength_benchmark_pct: float = 0.75
    close_game_margin: int = 5

    # ------------------------------------------------------------------- injuries
    injury_out_prob: dict = field(default_factory=lambda: {
        "OUT": 1.0, "DOUBTFUL": 0.85, "QUESTIONABLE": 0.45, "PROBABLE": 0.08,
        "AVAILABLE": 0.0, "": 0.0,
    })
    """P(player misses) by official NBA injury-report status. NBA 'Questionable'
    players sit far more often than NFL ones; ~45% is typical."""

    early_games: int = 15
    """Early-season production window (team games) for production shares."""

    replacement_recovery: dict = field(default_factory=lambda: {
        "Guards": 0.40, "Wings": 0.45, "Bigs": 0.40, "Bench": 0.70,
    })
    """Share of a missing player's production the rotation recovers.
    vuln_g = 100 * lost_share_g * (1 - recovery_g)."""

    injury_points_per_share: float = 10.0
    """Rating points lost per 100% of TEAM production missing, after replacement.
    Rating adj = -sum_i p_miss_i * team_share_i * injury_points_per_share
    * (1 - priced_i). Calibrated by `validate.calibrate_injury_scale()` on
    2022-25 (4,910 games): 9.9 +/- 1.2. A player carrying 18% of team production
    is worth ~1.8 pts net of replacement. Likely conservative (regression dilution:
    the composite share is a noisy proxy for true impact)."""

    injury_unit_penalty: float = 30.0
    """Percentile points removed from a unit at vulnerability 100 (linear)."""

    # -------------------------------------------------------------- swing labels
    swing_labels: tuple = (
        (0.15, "Season-defining"),
        (0.08, "Big"),
        (0.04, "Matters"),
        (0.02, "Lean"),
        (0.00, "Wash"),
    )
    """|swing| in playoff probability (top-6 OR via Play-In) -> label. Scaled down
    from the NFL cut-offs because one game is 1/82 of an NBA season."""

    def to_dict(self) -> dict:
        return asdict(self)

    def with_(self, **kw) -> "Params":
        return replace(self, **kw)


DEFAULT = Params()

# Where the user's existing nba-model pipeline caches NBA Stats data (read-only).
NBA_MODEL_RAW = Path(__file__).resolve().parents[2] / "nba-model" / "data" / "raw"
