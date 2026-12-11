"""Static NBA league structure."""
from __future__ import annotations

DIVISIONS: dict[str, list[str]] = {
    "Atlantic":  ["BOS", "BKN", "NYK", "PHI", "TOR"],
    "Central":   ["CHI", "CLE", "DET", "IND", "MIL"],
    "Southeast": ["ATL", "CHA", "MIA", "ORL", "WAS"],
    "Northwest": ["DEN", "MIN", "OKC", "POR", "UTA"],
    "Pacific":   ["GSW", "LAC", "LAL", "PHX", "SAC"],
    "Southwest": ["DAL", "HOU", "MEM", "NOP", "SAS"],
}
CONF_OF_DIV = {"Atlantic": "East", "Central": "East", "Southeast": "East",
               "Northwest": "West", "Pacific": "West", "Southwest": "West"}

TEAM_NAMES = {
    "ATL": ("Atlanta", "Hawks"), "BOS": ("Boston", "Celtics"), "BKN": ("Brooklyn", "Nets"),
    "CHA": ("Charlotte", "Hornets"), "CHI": ("Chicago", "Bulls"), "CLE": ("Cleveland", "Cavaliers"),
    "DAL": ("Dallas", "Mavericks"), "DEN": ("Denver", "Nuggets"), "DET": ("Detroit", "Pistons"),
    "GSW": ("Golden State", "Warriors"), "HOU": ("Houston", "Rockets"), "IND": ("Indiana", "Pacers"),
    "LAC": ("LA", "Clippers"), "LAL": ("Los Angeles", "Lakers"), "MEM": ("Memphis", "Grizzlies"),
    "MIA": ("Miami", "Heat"), "MIL": ("Milwaukee", "Bucks"), "MIN": ("Minnesota", "Timberwolves"),
    "NOP": ("New Orleans", "Pelicans"), "NYK": ("New York", "Knicks"), "OKC": ("Oklahoma City", "Thunder"),
    "ORL": ("Orlando", "Magic"), "PHI": ("Philadelphia", "76ers"), "PHX": ("Phoenix", "Suns"),
    "POR": ("Portland", "Trail Blazers"), "SAC": ("Sacramento", "Kings"), "SAS": ("San Antonio", "Spurs"),
    "TOR": ("Toronto", "Raptors"), "UTA": ("Utah", "Jazz"), "WAS": ("Washington", "Wizards"),
}

TEAM_COLORS = {  # (primary, secondary) - generic jersey graphic only
    "ATL": ("#C8102E", "#FDB927"), "BOS": ("#007A33", "#BA9653"), "BKN": ("#000000", "#AAAAAA"),
    "CHA": ("#1D1160", "#00788C"), "CHI": ("#CE1141", "#000000"), "CLE": ("#860038", "#FDBB30"),
    "DAL": ("#00538C", "#B8C4CA"), "DEN": ("#0E2240", "#FEC524"), "DET": ("#C8102E", "#1D42BA"),
    "GSW": ("#1D428A", "#FFC72C"), "HOU": ("#CE1141", "#C4CED4"), "IND": ("#002D62", "#FDBB30"),
    "LAC": ("#C8102E", "#1D428A"), "LAL": ("#552583", "#FDB927"), "MEM": ("#5D76A9", "#12173F"),
    "MIA": ("#98002E", "#F9A01B"), "MIL": ("#00471B", "#EEE1C6"), "MIN": ("#0C2340", "#78BE20"),
    "NOP": ("#0C2340", "#C8102E"), "NYK": ("#006BB6", "#F58426"), "OKC": ("#007AC1", "#EF3B24"),
    "ORL": ("#0077C0", "#C4CED4"), "PHI": ("#006BB6", "#ED174C"), "PHX": ("#1D1160", "#E56020"),
    "POR": ("#E03A3E", "#000000"), "SAC": ("#5A2D81", "#63727A"), "SAS": ("#000000", "#C4CED4"),
    "TOR": ("#CE1141", "#000000"), "UTA": ("#002B5C", "#F9A01B"), "WAS": ("#002B5C", "#E31837"),
}

TEAMS: list[str] = [t for d in DIVISIONS.values() for t in d]
TEAM_INDEX = {t: i for i, t in enumerate(TEAMS)}
N_TEAMS = len(TEAMS)
DIVISION_OF = {t: d for d, ts in DIVISIONS.items() for t in ts}
CONFERENCE_OF = {t: CONF_OF_DIV[d] for t, d in DIVISION_OF.items()}
CONFERENCES = ["East", "West"]
REGULAR_SEASON_GAMES = 82
TEAM_FIX = {"NJN": "BKN", "NOH": "NOP", "NOK": "NOP", "SEA": "OKC", "VAN": "MEM", "CHH": "CHA",
            "GOS": "GSW", "PHL": "PHI", "SAN": "SAS", "UTH": "UTA", "NO": "NOP", "NY": "NYK",
            "GS": "GSW", "SA": "SAS", "WSH": "WAS", "UTAH": "UTA", "PHO": "PHX", "BRK": "BKN"}


def full_name(t: str) -> str:
    return " ".join(TEAM_NAMES[t])
