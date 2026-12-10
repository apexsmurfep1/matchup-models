"""Per-sport settings for the holic game & props models (NBAholic defaults, rescaled per sport)."""
from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
CURRENT_SEASON = 2026
FIRST_SEASON = 2023          # first season with full box scores in the cache
TEST_SEASONS = [2024, 2025, 2026]


@dataclass
class Cfg:
    sport: str = "nhl"
    label: str = "NHL"
    brand: str = "NHLholic"
    unit: str = "goals"
    prior_games: int = 10
    season_carryover: float = 0.6
    newcomer_prior: dict = field(default_factory=dict)
    env_window: int = 1000
    default_hca: float = 0.2
    margin_cap: float = 99
    elo_k: float = 20
    elo_home: float = 70
    elo_carryover: float = 0.75
    elo_mov_add: float = 3
    elo_mov_div: float = 7.5
    elo_start: dict = field(default_factory=dict)
    season_games: int = 82
    season_weight_decay: float = 0.85
    sigma_grid: tuple = (8.0, 18.0, 0.1)
    holdout_min: int = 800
    lean_spread: float = 3.0
    lean_total: float = 5.0
    days_ahead: int = 7
    fringe_min: float = 12.0          # expected minutes below this are "fringe" (not counted as absences)
    minutes_label: str = "Min"
    draws: bool = False
    has_minutes: bool = True
    first_season: int = 2023


CFGS = {
    "nhl": Cfg(sport="nhl", label="NHL", brand="NHLholic", unit="goals", prior_games=12, default_hca=0.2,
               elo_k=8, elo_home=35, elo_mov_add=1, elo_mov_div=2.5, season_games=82, sigma_grid=(1.0, 4.0, 0.02),
               holdout_min=800, lean_spread=0.4, lean_total=0.5, fringe_min=10.0, minutes_label="TOI", first_season=2021),
    "cbb": Cfg(sport="cbb", label="Men's College Basketball", brand="CBBholic", unit="pts", prior_games=6,
               season_carryover=0.5, newcomer_prior={"net": -12.0, "margin": -12.0, "win": -0.25}, env_window=3000,
               default_hca=3.0, margin_cap=40, elo_k=24, elo_home=80, elo_start={"new": 1300.0}, season_games=31,
               sigma_grid=(6.0, 16.0, 0.1), holdout_min=2000, lean_spread=3.0, lean_total=5.0, fringe_min=12.0),
    "cfb": Cfg(sport="cfb", label="College Football", brand="CFBholic", unit="pts", prior_games=4,
               season_carryover=0.55, newcomer_prior={"net": -20.0, "margin": -20.0, "win": -0.3}, env_window=1200,
               default_hca=2.5, margin_cap=35, elo_k=25, elo_home=55, elo_mov_add=3, elo_mov_div=7.5,
               elo_start={"new": 1200.0}, season_games=12, sigma_grid=(10.0, 22.0, 0.1), holdout_min=500,
               lean_spread=3.0, lean_total=5.0, days_ahead=14, has_minutes=False, minutes_label="Touches", first_season=2021),
    "soccer": Cfg(sport="soccer", label="Soccer", brand="Soccerholic", unit="goals", prior_games=8,
                  season_carryover=0.65, newcomer_prior={"net": -0.45, "margin": -0.45, "win": -0.08},
                  env_window=600, default_hca=0.3, margin_cap=4, elo_k=18, elo_home=55, elo_mov_add=1,
                  elo_mov_div=2.0, elo_start={"new": 1440.0}, season_games=38, sigma_grid=(0.8, 3.0, 0.02),
                  holdout_min=1200, lean_spread=0.3, lean_total=0.35, draws=True, has_minutes=False,
                  minutes_label="Min", first_season=2021),
}

CFG = CFGS["nhl"]


def set_sport(s: str):
    global CFG
    CFG.__dict__.update(CFGS[s].__dict__)
    return CFG


def out_dir(sport):
    p = ROOT / "output" / "holic" / sport / "data"
    p.mkdir(parents=True, exist_ok=True)
    return p


def work_dir(sport):
    p = ROOT / "data" / sport / "holic"
    p.mkdir(parents=True, exist_ok=True)
    return p
