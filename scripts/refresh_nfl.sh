#!/usr/bin/env bash
# NFL matchup page: pull nflverse data, find the upcoming week, rebuild with live DraftKings lines.
set -euo pipefail
cd "$(dirname "$0")/../nfl-matchup"
SEASON=${NFL_SEASON:-2026}
RAW=data_real/raw; mkdir -p $RAW
B=https://github.com/nflverse/nflverse-data/releases/download
curl -sfL -o $RAW/games.csv https://raw.githubusercontent.com/nflverse/nfldata/master/data/games.csv
for y in $(seq 2021 $SEASON); do curl -sfL -o $RAW/stats_team_week_$y.csv $B/stats_team/stats_team_week_$y.csv; done
for f in injuries/injuries depth_charts/depth_charts rosters/roster weekly_rosters/roster_weekly stats_player/stats_player_week snap_counts/snap_counts; do
  curl -sfL -o $RAW/$(basename $f)_$SEASON.csv $B/${f}_$SEASON.csv
done
curl -sfL -o $RAW/play_by_play_$SEASON.csv.gz $B/pbp/play_by_play_$SEASON.csv.gz
# three prior seasons for referee history (Play Book officiating); fetched once
for y in $((SEASON-3)) $((SEASON-2)) $((SEASON-1)); do [ -s $RAW/play_by_play_$y.csv.gz ] || curl -sfL -o $RAW/play_by_play_$y.csv.gz $B/pbp/play_by_play_$y.csv.gz || true; done
WEEK=$(python - <<PY
import pandas as pd
g = pd.read_csv("$RAW/games.csv"); g = g[(g.season == $SEASON) & (g.game_type == "REG")]
left = g[g.home_score.isna()]
print(int(left.week.min()) if len(left) else 0)
PY
)
if [ "$WEEK" = "0" ]; then echo "NFL regular season over; keeping the last page"; exit 0; fi
[ -f data_real/validation.json ] || cp ../seed/validation/nfl.json data_real/validation.json
python prepare_real.py --raw $RAW --out data_real --season $SEASON --week $WEEK
ODDS=live; [ -n "${ODDS_API_KEY:-}" ] || ODDS=nflverse
python build.py build --data data_real --out output_real --season $SEASON --week $WEEK --odds $ODDS --book draftkings
cp output_real/index.html ../static/nfl/index.html
echo "NFL week $WEEK built"
