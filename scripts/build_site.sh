#!/usr/bin/env bash
# Daily build: refresh ESPN data, rebuild every model, assemble the site into ./site
set -euo pipefail
cd "$(dirname "$0")/.."
SPORTS="cfb nhl soccer tennis"
# seed backtest results the first time (validation is slow; rerun weekly via the workflow input)
for s in $SPORTS; do mkdir -p data/$s; [ -f data/$s/validation.json ] || cp seed/validation/$s.json data/$s/validation.json; done
# first run (empty cache): pull every season back to 2021; afterwards only the current season refreshes
if [ ! -f data/.history_done ]; then python fetch.py all --full && touch data/.history_done; else python fetch.py all; fi
python -m holic.fetch all
if [ "${VALIDATE:-0}" = "1" ]; then python build.py validate all; fi
python build.py build all
for s in nhl cfb soccer cbb; do python -W ignore -m holic.pipeline $s; done
python -W ignore -m holic.tennis
./scripts/refresh_nfl.sh || echo "NFL refresh failed; keeping the last NFL page"
./scripts/refresh_cbb.sh || echo "CBB refresh failed; keeping the last CBB page"
rm -rf site && mkdir -p site
cp -r static/. site/
for s in $SPORTS; do mkdir -p site/$s && cp output/$s/index.html site/$s/index.html; done
python -m holic.assemble site nhl cbb cfb soccer tennis
python -W ignore nba_vs.py site || echo "NBA Vs stats step failed"
python -W ignore nfl_props.py site || echo "NFL props step failed"
python enhance.py site || echo "enhance step failed; pages ship without public splits"
python theme.py site
python props.py site || echo "props step failed; hub ships without the Props page"
python hub.py site
touch site/.nojekyll
echo "site built: $(du -sh site | cut -f1)"
