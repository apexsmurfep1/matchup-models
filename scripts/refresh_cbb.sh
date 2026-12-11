#!/usr/bin/env bash
# CBB matchup page (the cbb package from nba-matchup): refresh ESPN data, rebuild today's slate.
# TZ keeps "today" and the generated time on Pacific, like the PC build.
set -euo pipefail
cd "$(dirname "$0")/.."
export TZ=America/Los_Angeles PYTHONWARNINGS=ignore
mkdir -p data/cbb_data
[ -f data/cbb_data/validation.json ] || cp seed/validation/cbb_matchup.json data/cbb_data/validation.json
ln -sfn ../data/cbb_data cbb-matchup/cbb_data
cd cbb-matchup
if [ -f ../data/cbb_data/.history_done ]; then python -m cbb.espn; else python -m cbb.espn --full && touch ../data/cbb_data/.history_done; fi
if [ -n "${ODDS_API_KEY:-}" ]; then python -m cbb.build build --odds live; else python -m cbb.build build; fi
cp output/cbb.html ../static/cbb/index.html
echo "CBB page built"
