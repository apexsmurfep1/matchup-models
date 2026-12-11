"""Static NFL league structure: teams, divisions, conferences, colours."""
from __future__ import annotations

DIVISIONS: dict[str, list[str]] = {
    "AFC East":  ["BUF", "MIA", "NE", "NYJ"],
    "AFC North": ["BAL", "CIN", "CLE", "PIT"],
    "AFC South": ["HOU", "IND", "JAX", "TEN"],
    "AFC West":  ["DEN", "KC", "LV", "LAC"],
    "NFC East":  ["DAL", "NYG", "PHI", "WAS"],
    "NFC North": ["CHI", "DET", "GB", "MIN"],
    "NFC South": ["ATL", "CAR", "NO", "TB"],
    "NFC West":  ["ARI", "LAR", "SF", "SEA"],
}

TEAM_NAMES = {
    "BUF": "Buffalo", "MIA": "Miami", "NE": "New England", "NYJ": "NY Jets",
    "BAL": "Baltimore", "CIN": "Cincinnati", "CLE": "Cleveland", "PIT": "Pittsburgh",
    "HOU": "Houston", "IND": "Indianapolis", "JAX": "Jacksonville", "TEN": "Tennessee",
    "DEN": "Denver", "KC": "Kansas City", "LV": "Las Vegas", "LAC": "LA Chargers",
    "DAL": "Dallas", "NYG": "NY Giants", "PHI": "Philadelphia", "WAS": "Washington",
    "CHI": "Chicago", "DET": "Detroit", "GB": "Green Bay", "MIN": "Minnesota",
    "ATL": "Atlanta", "CAR": "Carolina", "NO": "New Orleans", "TB": "Tampa Bay",
    "ARI": "Arizona", "LAR": "LA Rams", "SF": "San Francisco", "SEA": "Seattle",
}

# (primary, secondary) - used only for the generic helmet graphic.
TEAM_COLORS = {
    "BUF": ("#00338D", "#C60C30"), "MIA": ("#008E97", "#FC4C02"), "NE": ("#002244", "#C60C30"),
    "NYJ": ("#125740", "#FFFFFF"), "BAL": ("#241773", "#9E7C0C"), "CIN": ("#FB4F14", "#000000"),
    "CLE": ("#311D00", "#FF3C00"), "PIT": ("#101820", "#FFB612"), "HOU": ("#03202F", "#A71930"),
    "IND": ("#002C5F", "#A2AAAD"), "JAX": ("#006778", "#D7A22A"), "TEN": ("#0C2340", "#4B92DB"),
    "DEN": ("#FB4F14", "#002244"), "KC": ("#E31837", "#FFB81C"), "LV": ("#000000", "#A5ACAF"),
    "LAC": ("#0080C6", "#FFC20E"), "DAL": ("#003594", "#869397"), "NYG": ("#0B2265", "#A71930"),
    "PHI": ("#004C54", "#A5ACAF"), "WAS": ("#5A1414", "#FFB612"), "CHI": ("#0B162A", "#C83803"),
    "DET": ("#0076B6", "#B0B7BC"), "GB": ("#203731", "#FFB612"), "MIN": ("#4F2683", "#FFC62F"),
    "ATL": ("#A71930", "#000000"), "CAR": ("#0085CA", "#101820"), "NO": ("#101820", "#D3BC8D"),
    "TB": ("#D50A0A", "#34302B"), "ARI": ("#97233F", "#000000"), "LAR": ("#003594", "#FFA300"),
    "SF": ("#AA0000", "#B3995D"), "SEA": ("#002244", "#69BE28"),
}

TEAMS: list[str] = [t for div in DIVISIONS.values() for t in div]
TEAM_INDEX = {t: i for i, t in enumerate(TEAMS)}
N_TEAMS = len(TEAMS)
DIVISION_OF = {t: d for d, ts in DIVISIONS.items() for t in ts}
CONFERENCE_OF = {t: d.split()[0] for t, d in DIVISION_OF.items()}
CONFERENCES = ["AFC", "NFC"]
DIVISION_LIST = list(DIVISIONS)

REGULAR_SEASON_GAMES = 17
REGULAR_SEASON_WEEKS = 18
PLAYOFF_SEEDS = 7  # per conference; seed 1 gets the only bye


def same_division(a: str, b: str) -> bool:
    return DIVISION_OF[a] == DIVISION_OF[b]


def same_conference(a: str, b: str) -> bool:
    return CONFERENCE_OF[a] == CONFERENCE_OF[b]
